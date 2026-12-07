/*
 * whole-summary.js - 영상 한 개의 "전체 요약" 패널: 요약 상태를 확인하고, 요약 생성·취소를 요청하고, 요약 글을 보여 준다.
 *
 * 화면에서 맡는 부분: #whole-summary 패널(#whole-summary-state, #whole-summary-status, #whole-summary-content),
 *   #summary-generate, #summary-cancel 버튼.
 *   #whole-summary는 목차/요약 패널(#overview)의 위쪽 칸이다. 패널 열기·닫기(#overview-toggle)는 analysis.js가 맡는다.
 * API (backend/app/analysis_routes.py → summary_service.py status·request·cancel):
 *   GET  /api/videos/{id}/summary → {status, phase, progress, available, result: {summary, tags}, source_revision, freshness,
 *        resource, blocked_reason, request_config_current, error, …}
 *        progress는 숫자가 아니라 단계 정보 사전({chapter_index, chapter_count, chunk_index, chunk_count, group_index, group_count})이다.
 *   POST /api/videos/{id}/summary (생성),  POST /api/videos/{id}/summary/cancel (취소)
 *   skip_summary 묶음이나 자막만 만드는 묶음의 생성 요청은 서버가 409로 막는다.
 * 원칙: 요약은 목차 준비·자막 편집과 독립이다. 요약을 작성하는 중에도 목차와 자막을 계속 볼 수 있다.
 *   요약 글은 textContent로만 넣는다(HTML로 해석되지 않게, CSS pre-wrap으로 문단 유지).
 * 폴링: analysis.js의 statusPoller를 목차와 함께 쓴다(refresh → paint → schedule, 2.5초).
 * 다른 파일과의 연결 (window.WholeSummaryUI, app.js·analysis.js 뒤에 로드):
 *   sync() - analysis.js paint가 끝에 부른다(선택 영상·revision이 바뀌면 상태를 비우고 다시 불러옴).
 *   refresh() - 즉시 다시 불러오기. transcript.js(자막 저장 뒤), generation-controls.js commitOutputStage,
 *     브라우저 테스트(tests/whitebox-frontend.spec.cjs)가 부른다.
 *   current() - 지금 보여 주는 요약 결과({summary, tags}) 또는 null. analysis.js beginEdit이 수정 초안을 만들 때 쓴다.
 *   쓰는 전역: state, $, api, node, dirty, overviewField(app.js), statusPoller(analysis.js), window.SegmentEditor.
 * 목차까지만 만드는 묶음(state.batch.skip_summary)에서는 #whole-summary를 숨기고 폴링하지 않는다.
 * 수정 모드(state.overviewDraft.summary가 있을 때)에는 요약 글 대신 전체 요약·태그(쉼표 구분) 입력칸을 그린다.
 */
'use strict';
window.WholeSummaryUI = (() => {
  let selectionVersion = 0; // 선택 영상이 바뀔 때마다 증가. 생성·취소 요청의 늦은 응답을 버린다.
  let loading = false; // 생성·취소 요청 중
  /** 요약이 있고, 지금 선택·표시 중인 영상의 현재 저장 revision으로 확인한 것일 때만 참. */
  const ready = () => Boolean(poll.data?.available && poll.selected === state.selected && state.result?.job.id === poll.selected && poll.data.source_revision === poll.revision && poll.job()?.revision === poll.revision);
  let editor = null; // 수정 모드의 요약 입력칸 묶음(.summary-edit). 수정이 끝나면 지운다.

  // ─── 화면 그리기 ───

  /** 수정 모드의 전체 요약·태그 입력칸. 입력은 state.overviewDraft.summary에 바로 쓴다. */
  function summaryEditor(draft) {
    const box = node('div', 'summary-edit');
    box.append(overviewField('전체 요약', 'textarea', draft.summary, value => { draft.summary = value; }),
      overviewField('태그 (쉼표로 구분)', 'input', draft.tags, value => { draft.tags = value; }));
    return box;
  }

  /**
   * 요약 패널 전체(상태 배지·안내 문구·요약 글 또는 입력칸·버튼)를 지금 상태로 다시 그린다.
   * 호출: statusPoller(응답·선택 변경마다), action, analysis.js paint 끝의 sync.
   */
  function paint() {
    const job = poll.job();
    const summary = ready() ? poll.data.result.summary : null;
    // 서버가 낡았다고 했거나, 결과는 있는데 화면이 보는 revision과 맞지 않으면 '갱신 필요'로 본다.
    const stale = poll.data?.freshness === 'stale' || Boolean(poll.data?.available && !ready());
    // 목차까지만 만드는 묶음(skip_summary)에는 전체 요약이 없으므로 칸을 숨긴다(서버도 생성 요청을 409로 막는다).
    $('whole-summary').hidden = Boolean(state.batch?.skip_summary);
    $('whole-summary').dataset.ready = String(ready() && !stale && !dirty() && !poll.error && !poll.data?.error && poll.data?.status === 'completed' && !poll.data?.blocked_reason);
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
    const progress = poll.data?.progress || {};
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
    $('whole-summary-state').textContent = poll.data?.status === 'queued' ? '대기 중' : poll.busy() ? '작성 중' : stale ? '갱신 필요' : summary ? '준비 완료' : poll.data?.status === 'failed' ? '작성 실패' : poll.data?.status === 'cancelled' ? '취소됨' : '준비 전';
    let status = poll.error || poll.data?.error || (poll.busy() ? phases[poll.data?.phase] : null) || labels[poll.data?.status] || '전체 요약 상태를 확인하고 있습니다.';
    // 아래 줄들은 순서가 우선순위다: 뒤에 오는 보류 사유(CONFIG_CHANGED·CHAPTERS_REQUIRED)가 앞의 문구를 덮어쓴다.
    // 일시중지된 작업의 차례 대기는 '기다림'이 아니라 '쉬는 중'으로 알린다(재시작하면 이어서 작성).
    if (poll.queuedWhilePaused()) status = '일시중지되어 방울이가 쉬고 있어요. 재시작하면 전체 요약을 이어서 작성합니다.';
    if (poll.data?.status === 'failed' && poll.data?.request_config_current === false && !poll.error) status = '이전 요약 방식에서 실패했습니다. 새 전체 요약 방식으로 다시 생성해주세요.';
    if (stale) status += ' · 현재 저장본으로 갱신이 필요합니다.';
    if (poll.data?.blocked_reason === 'CONFIG_CHANGED') status = '요약 설정이 바뀌었습니다. 진행 중인 요약을 취소한 뒤 다시 요청해주세요.';
    if (poll.data?.blocked_reason === 'CHAPTERS_REQUIRED') status = '목차와 제목이 준비되면 전체 요약을 작성합니다.';
    // F10: 요청 오류일 때는 이전 응답의 자원 사유를 덧붙이지 않는다
    if (!poll.error && poll.data?.resource && !poll.data.resource.available) status += ' · ' + poll.data.resource.reason;
    $('whole-summary-status').textContent = status;
    $('whole-summary-status').classList.toggle('error', Boolean(poll.error || poll.data?.error));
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
    // 생성 버튼: 진행 중·요청 중·자막 미완료·다른 영상 표시 중·모델 없음·이미 최신 요약이면 끈다.
    const generate = $('summary-generate');
    generate.disabled = loading || poll.busy() || job?.state !== 'completed' || state.result?.job.id !== poll.selected || state.busy || Boolean(poll.data?.resource && !poll.data.resource.available) || (ready() && poll.data?.status === 'completed');
    generate.textContent = stale ? '전체 요약 갱신' : poll.data?.status === 'failed' || poll.data?.status === 'cancelled' ? '전체 요약 다시 시도' : ready() ? '전체 요약 준비됨' : '전체 요약 생성';
    $('summary-cancel').hidden = !poll.busy();
    $('summary-cancel').disabled = loading;
  }

  // ─── 폴링 (statusPoller) ───

  // 목차까지만 만드는 묶음(skip_summary)은 묻지 않는다. 요약 모델을 기다리는 동안에도 계속 묻는다.
  // 선택 영상이나 revision이 바뀌면 생성·취소 요청의 늦은 응답도 버린다.
  const poll = statusPoller('summary', common => !state.batch?.skip_summary && (common || poll.data?.resource?.available === false), () => {
    selectionVersion++;
    loading = false;
  }, paint);

  // ─── 생성·취소 ───

  /**
   * 요약 생성(cancel=false) 또는 취소(cancel=true)를 요청한다.
   * 주의: 응답이 오기 전에 영상·revision·선택이 바뀌었으면 응답을 버린다(다른 영상 패널에 섞이지 않게).
   */
  async function action(cancel = false) {
    if (!poll.selected || loading) return;
    const id = poll.selected, requestRevision = poll.revision, context = selectionVersion;
    loading = true;
    poll.error = '';
    paint();
    try {
      const value = await api(`/api/videos/${encodeURIComponent(id)}/summary${cancel?'/cancel':''}`, { method: 'POST' });
      if (id !== poll.selected || requestRevision !== poll.revision || context !== selectionVersion) return;
      poll.data = value;
      paint();
      poll.schedule();
    } catch (requestError) {
      if (id === poll.selected && requestRevision === poll.revision && context === selectionVersion) {
        poll.error = requestError.message;
        paint();
      }
    } finally {
      if (id === poll.selected && requestRevision === poll.revision && context === selectionVersion) {
        loading = false;
        paint();
      }
    }
  }

  $('summary-generate').onclick = () => action();
  $('summary-cancel').onclick = () => action(true);

  return { sync: poll.sync, refresh: poll.refresh, current: () => ready() ? poll.data.result : null };
})();
