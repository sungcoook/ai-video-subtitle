/*
 * whole-summary.js - 영상 한 개의 "전체 요약" 패널: 요약 상태를 확인하고, 요약 생성·취소를 요청하고, 요약 글을 보여 준다.
 *
 * 화면에서 맡는 부분: #whole-summary 패널(#whole-summary-state, #whole-summary-status, #whole-summary-content),
 *   #summary-generate, #summary-cancel 버튼.
 *   #whole-summary는 목차/요약 패널(#overview)의 위쪽 칸이다. 패널 열기·닫기(#overview-toggle)는 analysis.js가 맡는다.
 * API:
 *   GET  /api/videos/{id}/summary → {status, phase, progress, available, result: {summary}, source_revision, freshness, …}
 *   POST /api/videos/{id}/summary (생성),  POST /api/videos/{id}/summary/cancel (취소)
 * 원칙: 요약은 목차 준비·자막 편집과 독립이다. 요약을 작성하는 중에도 목차와 자막을 계속 볼 수 있다.
 *   요약 글은 textContent로만 넣는다(HTML로 해석되지 않게, CSS pre-wrap으로 문단 유지).
 * 폴링: analysis.js와 같은 순서·방식이다(refresh → paint → schedule, 2.5초). 상호 참조: analysis.js.
 * 다른 파일과의 연결 (window.WholeSummaryUI, app.js·analysis.js 뒤에 로드):
 *   sync() - analysis.js paint가 끝에 부른다(선택 영상·revision이 바뀌면 상태를 비우고 다시 불러옴).
 *   refresh() - 즉시 다시 불러오기(브라우저 테스트가 직접 부른다).
 *   current() - 지금 보여 주는 요약 결과({summary, tags}) 또는 null. analysis.js beginEdit이 수정 초안을 만들 때 쓴다.
 * 목차까지만 만드는 묶음(state.batch.skip_summary)에서는 #whole-summary를 숨기고 폴링하지 않는다.
 * 수정 모드(state.overviewDraft.summary가 있을 때)에는 요약 글 대신 전체 요약·태그(쉼표 구분) 입력칸을 그린다.
 */
'use strict';
window.WholeSummaryUI = (() => {
  const POLL_MS = 2500; // 요약 상태 확인 간격(analysis.js와 같음)
  let selected = null; // 패널이 보고 있는 영상 ID
  let revision = null; // 그 영상의 저장 자막 revision
  let data = null; // 마지막 GET /summary 응답
  let version = 0; // 상태 요청마다 증가. 늦게 온 응답을 버린다.
  let selectionVersion = 0; // 선택 영상이 바뀔 때마다 증가. 생성·취소 요청의 늦은 응답을 버린다.
  let timer = null;
  let loading = false; // 생성·취소 요청 중
  let error = ''; // 요청 실패 문구(서버 상태의 error와 별개)
  const busy = () => ['queued', 'running'].includes(data?.status);
  /** 요약이 있고, 지금 선택·표시 중인 영상의 현재 저장 revision으로 확인한 것일 때만 참. */
  const ready = () => Boolean(data?.available && selected === state.selected && state.result?.job.id === selected && data.source_revision === revision && state.batch?.jobs.find(item => item.id === selected)?.revision === revision);
  let editor = null; // 수정 모드의 요약 입력칸 묶음(.summary-edit). 수정이 끝나면 지운다.

  // ─── 화면 그리기 ───

  /** 수정 모드의 전체 요약·태그 입력칸. 입력은 state.overviewDraft.summary에 바로 쓴다. */
  function summaryEditor(draft) {
    const box = node('div', 'summary-edit');
    box.append(overviewField('전체 요약', 'textarea', draft.summary, value => { draft.summary = value; }),
      overviewField('태그 (쉼표로 구분)', 'input', draft.tags, value => { draft.tags = value; }));
    return box;
  }

  /** 요약 패널 전체를 지금 상태로 다시 그린다. */
  function paint() {
    const job = state.batch?.jobs.find(item => item.id === selected);
    const summary = ready() ? data.result.summary : null;
    const stale = data?.freshness === 'stale' || Boolean(data?.available && !ready());
    // 목차까지만 만드는 묶음(skip_summary)에는 전체 요약이 없으므로 칸을 숨긴다(서버도 생성 요청을 409로 막는다).
    $('whole-summary').hidden = Boolean(state.batch?.skip_summary);
    $('whole-summary').dataset.ready = String(ready() && !stale && !dirty() && !error && !data?.error && data?.status === 'completed' && !data?.blocked_reason);
    const labels = {
      unavailable: '아직 작성된 전체 요약이 없습니다.',
      queued: '전체 요약을 작성할 차례를 기다리고 있습니다.',
      running: '전체 요약을 작성하고 있습니다.',
      completed: '전체 요약이 준비됐습니다.',
      failed: '전체 요약을 작성하지 못했습니다. 다시 시도해주세요.',
      cancelled: '전체 요약 생성을 취소했습니다.',
      stale: '저장 자막이나 목차가 바뀌었습니다. 전체 요약을 갱신해주세요.'
    };
    // 진행 문구: 목차별 요약(chapter_summary) → 목차 안 구간 합치기(chapter_reducing) → 모으기(reducing) → 최종(summary)
    const progress = data?.progress || {};
    const chapter = Number.isInteger(progress.chapter_index) && Number.isInteger(progress.chapter_count) ? `${progress.chapter_index}/${progress.chapter_count}번째 목차` : '목차';
    const chunk = Number.isInteger(progress.chunk_count) && progress.chunk_count > 1 ? ` (${progress.chunk_index}/${progress.chunk_count} 구간)` : '';
    const group = Number.isInteger(progress.group_count) ? ` (${progress.group_index}/${progress.group_count} 묶음)` : '';
    const phases = {
      waiting_resource: '전체 요약 모델을 준비하면 자동으로 이어서 작성합니다.',
      loading: '전체 요약 모델을 불러오고 있습니다.',
      chunking: '목차와 자막을 읽고 있습니다.',
      chapter_summary: `${chapter}를 요약하고 있습니다.${chunk}`,
      chapter_reducing: `${chapter}의 구간 요약을 합치고 있습니다.${group}`,
      reducing: `목차별 요약을 모으고 있습니다.${group}`,
      summary: '모든 목차의 내용을 종합해 전체 요약을 작성하고 있습니다.',
      saving: '전체 요약을 저장하고 있습니다.'
    };
    $('whole-summary-state').textContent = data?.status === 'queued' ? '대기 중' : busy() ? '작성 중' : stale ? '갱신 필요' : summary ? '준비 완료' : data?.status === 'failed' ? '작성 실패' : data?.status === 'cancelled' ? '취소됨' : '준비 전';
    let status = error || data?.error || (busy() ? phases[data?.phase] : null) || labels[data?.status] || '전체 요약 상태를 확인하고 있습니다.';
    // 일시중지된 작업의 차례 대기는 '기다림'이 아니라 '쉬는 중'으로 알린다(재시작하면 이어서 작성).
    if (data?.status === 'queued' && ['stopped', 'stop_requested'].includes(state.batch?.state)) status = '일시중지되어 방울이가 쉬고 있어요. 재시작하면 전체 요약을 이어서 작성합니다.';
    if (data?.status === 'failed' && data?.request_config_current === false && !error) status = '이전 요약 방식에서 실패했습니다. 새 전체 요약 방식으로 다시 생성해주세요.';
    if (stale) status += ' · 현재 저장본으로 갱신이 필요합니다.';
    if (data?.blocked_reason === 'CONFIG_CHANGED') status = '요약 설정이 바뀌었습니다. 진행 중인 요약을 취소한 뒤 다시 요청해주세요.';
    if (data?.blocked_reason === 'CHAPTERS_REQUIRED') status = '목차와 제목이 준비되면 전체 요약을 작성합니다.';
    // F10: 요청 오류일 때는 이전 응답의 자원 사유를 덧붙이지 않는다
    if (!error && data?.resource && !data.resource.available) status += ' · ' + data.resource.reason;
    $('whole-summary-status').textContent = status;
    $('whole-summary-status').classList.toggle('error', Boolean(error || data?.error));
    const content = summary || '전체 자막을 바탕으로 요약하며, 작성 중에도 목차와 자막을 확인할 수 있습니다.';
    // 같은 글이면 다시 넣지 않는다(읽던 위치·선택 영역 유지).
    if ($('whole-summary-content').textContent !== content) $('whole-summary-content').textContent = content;
    // 수정 모드: 요약 글을 숨기고 입력칸을 둔다(한 번만 만들어 입력 중 다시 그리지 않는다).
    const draft = state.editing && summary !== null && !window.SegmentEditor?.structureChanged() ? state.overviewDraft?.summary : null;
    if (draft && !editor) {
      editor = summaryEditor(draft);
      $('whole-summary-content').after(editor);
    } else if (!draft && editor) {
      editor.remove();
      editor = null;
    }
    $('whole-summary-content').hidden = Boolean(editor);
    const generate = $('summary-generate');
    generate.disabled = loading || busy() || job?.state !== 'completed' || state.result?.job.id !== selected || state.busy || Boolean(data?.resource && !data.resource.available) || (ready() && data?.status === 'completed');
    generate.textContent = stale ? '전체 요약 갱신' : data?.status === 'failed' || data?.status === 'cancelled' ? '전체 요약 다시 시도' : ready() ? '전체 요약 준비됨' : '전체 요약 생성';
    $('summary-cancel').hidden = !busy();
    $('summary-cancel').disabled = loading;
  }

  // ─── 폴링 (analysis.js와 같은 구조) ───

  /** 자막이 아직 안 끝났거나, 요약이 진행 중·미작성·모델 대기·오류면 POLL_MS 뒤 다시 확인한다. */
  function schedule() {
    clearTimeout(timer);
    if (state.batch?.skip_summary) return;
    const waiting = state.batch?.jobs.find(item => item.id === selected)?.state !== 'completed';
    if (selected && (waiting || busy() || (!data?.available && data?.status === 'unavailable') || data?.resource?.available === false || error)) timer = setTimeout(refresh, POLL_MS);
  }

  /**
   * 선택 영상의 요약 상태를 불러와 다시 그린다.
   * 주의: 응답이 오는 사이 다른 영상을 골랐거나 더 새 요청이 나갔으면(version) 응답을 버린다.
   *   서버 종료 중이면 요청하지 않는다.
   */
  async function refresh() {
    if (window.ServerControl?.stoppingRequested()) return;
    const id = selected;
    const request = ++version;
    if (!id) return;
    try {
      const value = await api(`/api/videos/${encodeURIComponent(id)}/summary`);
      if (request !== version || id !== selected) return;
      data = value;
      error = '';
      paint();
    } catch (requestError) {
      if (request === version && id === selected) {
        error = requestError.message;
        paint();
      }
    } finally {
      if (request === version && id === selected) schedule();
    }
  }

  /** 선택 영상이나 revision이 바뀌었으면 상태를 비우고 다시 불러온다. 그다음 다시 그린다. */
  function sync() {
    const id = state.selected || null;
    const currentRevision = state.result?.job.id === id ? state.result.job.revision : null;
    if (id !== selected || currentRevision !== revision) {
      selected = id;
      revision = currentRevision;
      data = null;
      error = '';
      version++;
      selectionVersion++;
      loading = false;
      clearTimeout(timer);
      if (id) refresh();
    }
    paint();
  }

  // ─── 생성·취소 ───

  /**
   * 요약 생성(cancel=false) 또는 취소(cancel=true)를 요청한다.
   * 주의: 응답이 오기 전에 영상·revision·선택이 바뀌었으면 응답을 버린다(다른 영상 패널에 섞이지 않게).
   */
  async function action(cancel = false) {
    if (!selected || loading) return;
    const id = selected, requestRevision = revision, context = selectionVersion;
    loading = true;
    error = '';
    paint();
    try {
      const value = await api(`/api/videos/${encodeURIComponent(id)}/summary${cancel?'/cancel':''}`, { method: 'POST' });
      if (id !== selected || requestRevision !== revision || context !== selectionVersion) return;
      data = value;
      paint();
      schedule();
    } catch (requestError) {
      if (id === selected && requestRevision === revision && context === selectionVersion) {
        error = requestError.message;
        paint();
      }
    } finally {
      if (id === selected && requestRevision === revision && context === selectionVersion) {
        loading = false;
        paint();
      }
    }
  }

  $('summary-generate').onclick = () => action();
  $('summary-cancel').onclick = () => action(true);
  // 페이지를 떠나거나 서버가 종료되면 폴링을 멈추고 진행 중 응답을 무시한다.
  for (const eventName of ['pagehide', 'server-shutdown']) window.addEventListener(eventName, () => {
    clearTimeout(timer);
    version++;
  });

  return { sync, refresh, current: () => ready() ? data.result : null };
})();
