/*
 * analysis.js - 영상 한 개의 "목차" 기능: 저장된 목차 상태를 보여 주고, 목차 생성·취소·다운로드를 하고,
 *   자막 목록 사이에 목차 제목을 끼워 넣어 누르면 그 위치로 이동한다.
 *
 * 화면에서 맡는 부분:
 *   #analysis-panel(상태 #analysis-status, 진행 #analysis-progress, #analysis-generate, #analysis-cancel, #analysis-resource),
 *   #chapter-navigation(목차 목록 #chapter-list, #chapter-count, #analysis-version),
 *   #subtitle-rows 안의 .transcript-chapter 제목(자막 행 사이), 목차·요약 패널 열기 버튼(#chapters-toggle, #summary-toggle),
 *   목차 다운로드 버튼(#download-analysis-txt / -zip / -km101).
 * API:
 *   GET  /api/videos/{id}/analysis → {status, phase, progress, available, result: {chapters, diagnostics, analysis_id},
 *        source_revision, freshness, km101_ready, resource, blocked_reason, error}
 *   POST /api/videos/{id}/analysis (생성),  POST …/analysis/cancel (취소),
 *   GET  …/analysis/download?format=txt|zip|km101 (triggerDownload로 받음)
 * 원칙: 저장된 결과만 보여 준다. 화면 이동이나 다운로드는 모델 추론을 부르지 않는다(생성 버튼만 요청).
 *   목차는 현재 저장 revision과 같을 때만 '준비됨'으로 본다. 구간 나누기·시간 수정 중에는 목차 이동을 막는다
 *   (시간이 바뀐 자막에 옛 목차 위치를 붙이지 않기 위해).
 * 폴링: whole-summary.js와 같은 순서·방식이다(refresh → paint → schedule, 2.5초). 상호 참조: whole-summary.js.
 * 다른 파일과의 연결 (window.AnalysisUI, app.js 뒤에 로드):
 *   sync() - generation-controls.js updateControls가 끝에 부른다(선택 영상·결과가 바뀌었는지 확인).
 *   refresh() - 즉시 다시 불러오기(브라우저 테스트가 직접 부른다).
 *   rendered() - transcript.js renderResult가 자막 목록을 다시 그린 뒤 부른다(목차 제목을 다시 끼워 넣음).
 *   legacySummary() - whole-summary.js가 부른다(아래 설명 참고).
 *   paint 끝에서 window.WholeSummaryUI.sync()를 부른다.
 *   쓰는 전역: state, api, node, timecode, dirty, toast, triggerDownload, setDownloadMenu,
 *     ReviewPlayer.seek(video-review.js), window.SegmentEditor.structureChanged(), window.ServerControl.
 */
'use strict';
window.AnalysisUI = (() => {
  const POLL_MS = 2500; // 목차 상태 확인 간격(whole-summary.js와 같음)
  const video = $('review-video');
  let selected = null; // 패널이 보고 있는 영상 ID
  let revision = null; // 그 영상의 저장 자막 revision
  let data = null; // 마지막 GET /analysis 응답
  let error = ''; // 상태 요청 실패 문구(서버 상태의 error와 별개). 있으면 계속 다시 묻는다(whole-summary.js와 같음)
  let requestVersion = 0; // 상태 요청마다 증가. 늦게 온 응답을 버린다.
  let timer = null;
  let loading = false; // 생성 요청 중
  let pending = null; // 영상이 아직 로드되지 않아 미뤄 둔 목차 이동 {ms, id, chapterId}
  const returns = new Map(); // 패널 ID → 패널을 열기 전 검토 위치(닫을 때 되돌림)
  const panels = [['summary-toggle', 'whole-summary'], ['chapters-toggle', 'chapter-navigation']]; // [열기 버튼, 패널]

  // ─── 요약·목차 패널 열고 닫기 (검토 위치 보존) ───

  /**
   * 지금 검토 화면에서 보이는 첫 자막 행과 그 위치, 포커스된 입력칸을 기억한다.
   * 패널을 닫을 때 같은 자리로 돌아가고, 쓰던 입력칸(저장 안 한 초안)에 포커스를 되돌리기 위해서다.
   */
  function anchor() {
    const body = $('subtitle-body');
    const bounds = body.getBoundingClientRect();
    const top = bounds.top;
    const row = [...$('subtitle-rows').querySelectorAll('.segment')].find(segmentRow => {
      const rect = segmentRow.getBoundingClientRect();
      return rect.bottom > top && rect.top < bounds.bottom;
    });
    const input = document.activeElement;
    return {
      id: row?.dataset.segment,
      offset: row ? row.getBoundingClientRect().top - top : 0,
      scroll: body.scrollTop,
      input: body.contains(input) && input.matches('textarea') ? input : null
    };
  }

  /** anchor()로 기억한 위치로 스크롤을 되돌린다. 그 행이 사라졌으면 기억한 scrollTop을 쓴다. */
  function restore(id) {
    const value = returns.get(id);
    returns.delete(id);
    if (!value) return;
    const body = $('subtitle-body');
    const row = [...$('subtitle-rows').querySelectorAll('.segment')].find(segmentRow => segmentRow.dataset.segment === value.id);
    body.scrollTop = row ? body.scrollTop + row.getBoundingClientRect().top - body.getBoundingClientRect().top - value.offset : value.scroll;
    if (value.input?.isConnected) value.input.focus({ preventScroll: true });
  }

  function overviewState() {
    for (const [button, id] of panels) {
      const open = !$(id).hidden;
      $(button).setAttribute('aria-expanded', String(open));
      $(button).classList.toggle('overview-active', open);
    }
  }

  function closeOverview(id) {
    if ($(id).hidden) return;
    const focused = $(id).contains(document.activeElement);
    const retainInput = returns.get(id)?.input?.isConnected;
    $(id).hidden = true;
    overviewState();
    restore(id);
    // 패널 안에 포커스가 있었고 돌아갈 입력칸이 없으면 열기 버튼으로 포커스를 돌려준다.
    if (focused && !retainInput) $(panels.find(([, panel]) => panel === id)[0]).focus({ preventScroll: true });
  }

  /**
   * 패널을 열거나 닫는다. 열 때는 패널이 검토 화면 맨 위에 오게 스크롤한다.
   * 다른 패널이 이미 열려 있으면 그 패널이 기억한 원래 위치를 이어받는다(두 번 열어도 처음 위치로 돌아감).
   */
  function toggleOverview(id) {
    const panel = $(id);
    const body = $('subtitle-body');
    if (!panel.hidden) {
      closeOverview(id);
      return;
    }
    const previous = panels.find(([, other]) => !$(other).hidden)?.[1];
    returns.set(id, (previous && returns.get(previous)) || anchor());
    panel.hidden = false;
    overviewState();
    body.scrollTop += panel.getBoundingClientRect().top - body.getBoundingClientRect().top;
  }

  // ─── 준비 상태 판단 ───

  const busy = () => ['queued', 'running'].includes(data?.status);
  /** 목차가 있고, 지금 선택·표시 중인 영상의 현재 저장 revision으로 만든 결과일 때만 참. */
  const ready = () => Boolean(data?.available && data.result && selected === state.selected && state.result?.job.id === selected && data.source_revision === state.result.job.revision && data.source_revision === state.batch?.jobs.find(job => job.id === selected)?.revision);

  /**
   * 목차 하나에 대한 검토 안내 문구 목록. 서버 진단(diagnostics)에서 찾는다.
   *   semantic_boundaries: 목차 시작 경계 보정이 '검토 필요'(boundary 번호 = 목차 번호 - 1, ID 끝 3자리가 번호)
   *   title_scope: 제목이 구간 전체를 대표하는지 '검토 필요'
   */
  function reviewNotes(chapterId) {
    const notes = [];
    for (const diagnostic of data?.result?.diagnostics || []) {
      if (diagnostic.code === 'semantic_boundaries' && (diagnostic.refinement?.adjustments || []).some(adjustment => adjustment.boundary === Number(chapterId.slice(-3)) - 1 && adjustment.status === 'needs_review')) notes.push('목차 시작 지점을 원문과 확인해주세요.');
      if (diagnostic.code === 'title_scope' && (diagnostic.chapters || []).some(chapter => chapter.chapter_id === chapterId && chapter.needs_review)) notes.push('제목이 구간 전체를 대표하는지 확인해주세요.');
    }
    return notes;
  }

  // ─── 목차 그리기 ───

  /** 목차 이동 버튼(시각 + 제목). 검토 안내가 있으면 title·aria-label에 붙인다. 구간 구조를 바꾼 중에는 막는다. */
  function chapterButton(chapter) {
    const button = node('button', 'chapter-jump');
    button.type = 'button';
    button.dataset.chapter = chapter.id;
    button.dataset.ms = String(chapter.start_ms);
    button.disabled = Boolean(window.SegmentEditor?.structureChanged());
    const notes = reviewNotes(chapter.id);
    if (notes.length) {
      button.title = notes.join(' ');
      button.setAttribute('aria-label', `${chapter.title} · ${notes.join(' ')}`);
    }
    button.append(node('span', 'chapter-time', timecode(chapter.start_ms / 1000).slice(0, 8)), node('span', '', chapter.title));
    return button;
  }

  /**
   * 자막 행 사이에 목차 제목(h3.transcript-chapter)을 끼워 넣는다.
   * 호출: 자막 목록을 다시 그린 뒤(rendered), paint 끝.
   * 같은 내용이면(signature가 같으면) 다시 만들지 않는다. 입력칸 노드는 건드리지 않는다.
   * 목차 위치는 저장된 소유 구간(owned_segment_ids)의 첫 자막으로 정한다.
   *   시각이나 제목으로 자막 ID를 짐작해 만들지 않는다.
   */
  function rendered() {
    const rows = $('subtitle-rows');
    const valid = ready() && !window.SegmentEditor?.structureChanged();
    const chapters = valid ? data.result.chapters : [];
    const signature = valid ? JSON.stringify([selected, revision, data.result.analysis_id, chapters]) : '';
    if (rows.dataset.chaptersKey !== signature) {
      rows.dataset.chaptersKey = signature;
      rows.querySelectorAll('.transcript-chapter').forEach(row => row.remove());
      const cues = new Map([...rows.querySelectorAll('.segment')].map(row => [row.dataset.segment, row]));
      for (const chapter of chapters) {
        // 저장된 소유 정보만 쓴다. 시각이나 제목으로 자막 ID를 만들어 내지 않는다.
        const first = (chapter.owned_segment_ids || chapter.source_segment_ids || [])[0];
        const cue = cues.get(first);
        if (!cue) continue;
        const heading = node('h3', 'transcript-chapter');
        heading.dataset.firstCue = first;
        heading.append(chapterButton(chapter));
        cue.before(heading);
      }
    }
    highlight();
  }

  const labels = {
    unavailable: '자막 생성 후 목차를 준비할 수 있습니다.',
    queued: '목차 생성 대기 중 · 다른 영상의 앞 단계를 먼저 마칩니다.',
    running: '영상 내용을 분석하고 있습니다.',
    completed: '목차 준비 완료',
    failed: '목차 생성 실패',
    cancelled: '목차 생성이 취소됐습니다.',
    stale: '자막이나 분석 설정이 변경됐습니다. 목차를 갱신해주세요.'
  };

  /**
   * 목차 패널 전체(상태 문구·버튼·목록·다운로드)를 지금 상태로 다시 그린다.
   * 끝에서 WholeSummaryUI.sync()와 rendered()를 부른다.
   * 다운로드 버튼은 현재 저장 자막의 목차가 준비됐을 때만 켠다(km101은 형식 업그레이드도 필요).
   */
  function paint() {
    const job = state.batch?.jobs.find(item => item.id === selected);
    const available = ready();
    const structureChanged = Boolean(window.SegmentEditor?.structureChanged());
    $('chapter-navigation').dataset.ready = String(available && data?.status === 'completed' && data?.km101_ready && !dirty() && !structureChanged && !data?.error && data?.freshness !== 'stale');
    $('analysis-panel').hidden = job?.state !== 'completed' || state.result?.job.id !== selected;
    for (const [button] of panels) $(button).disabled = $('analysis-panel').hidden;

    // ── 1. 상태 문구 ──
    const phases = {
      waiting_resource: '목차 제목 모델 준비를 기다리고 있습니다. 요청한 자막은 보존됩니다.',
      embedding: '의미 임베딩으로 목차 경계를 찾고 있습니다.',
      loading: '목차 제목 모델을 불러오고 있습니다.',
      chunking: '자막의 분석 범위를 나누고 있습니다.',
      chapters: '각 목차의 제목을 작성하고 있습니다.',
      validating: '분석 결과를 검증하고 있습니다.'
    };
    $('analysis-status').textContent = (error || data?.error || phases[data?.phase] || labels[data?.status] || '목차 상태를 확인하고 있습니다.') + (data?.freshness === 'stale' ? ' · 저장 자막이 바뀌어 갱신이 필요합니다.' : '') + (structureChanged ? ' · 구간이나 시간을 수정했습니다. 저장 후 목차를 갱신해주세요.' : dirty() ? ' · 저장되지 않은 자막 수정은 반영되지 않습니다.' : '');
    // 일시중지된 작업의 차례 대기는 '쉬는 중'으로 알린다(재시작하면 이어서 생성).
    if (data?.status === 'queued' && ['stopped', 'stop_requested'].includes(state.batch?.state)) $('analysis-status').textContent = '일시중지되어 방울이가 쉬고 있어요. 재시작하면 목차를 이어서 만듭니다.';
    $('analysis-status').classList.toggle('error', Boolean(error || data?.error));
    $('analysis-progress').hidden = !busy();
    $('analysis-progress').value = data?.progress || 0;

    // ── 2. 생성·취소 버튼 ──
    $('analysis-generate').disabled = loading || busy() || job?.state !== 'completed' || !data?.resource?.available || state.busy;
    $('analysis-generate').textContent = data?.status === 'stale' ? '목차 갱신' : data?.available ? '목차 준비됨' : '목차 생성';
    if (data?.available && data?.km101_ready) $('analysis-generate').disabled = true;
    if (data?.available && !data?.km101_ready) $('analysis-generate').textContent = 'AI 분석 형식으로 갱신';
    if (data?.blocked_reason === 'CONFIG_CHANGED') {
      $('analysis-generate').disabled = loading || job?.state !== 'completed' || state.busy;
      $('analysis-generate').textContent = '현재 설정으로 갱신';
    }
    $('analysis-generate').title = data?.resource?.reason || '';
    $('analysis-cancel').hidden = !busy();

    // ── 3. 다운로드 버튼 ──
    for (const id of ['download-analysis-txt', 'download-analysis-zip']) {
      $(id).disabled = !available;
      $(id).title = available ? '현재 저장 자막의 목차를 받습니다.' : '현재 저장 자막의 목차가 필요합니다.';
    }
    $('download-analysis-km101').disabled = !available || !data?.km101_ready;
    $('download-analysis-km101').title = data?.km101_reason === 'schema_upgrade_required' ? 'AI 분석 JSON을 받으려면 목차를 갱신해주세요.' : '';
    $('analysis-resource').textContent = data?.resource && !data.resource.available ? data.resource.reason : '';

    // ── 4. 목차 목록 (내용이 같으면 다시 만들지 않음) ──
    const list = $('chapter-list');
    const signature = available ? JSON.stringify([data.result.analysis_id, data.result.chapters, structureChanged]) : '';
    if (list.dataset.analysis !== signature) {
      list.dataset.analysis = signature;
      list.replaceChildren();
      for (const chapter of available ? data.result.chapters : []) {
        const row = node('li', 'chapter-item');
        row.append(chapterButton(chapter));
        list.append(row);
      }
    }
    const reviewCount = available ? data.result.chapters.filter(chapter => reviewNotes(chapter.id).length).length : 0;
    // '자동 생성 초안' 안내문은 두지 않는다(사용자 지시). 검토가 필요한 목차가 있을 때만 알린다.
    $('analysis-version').textContent = available && reviewCount ? `${reviewCount}개 목차 시작·제목 검토 필요` : '';
    $('chapter-count').textContent = available ? `${data.result.chapters.length}개 · ${structureChanged?'저장 후 갱신 필요':'준비 완료'}` : busy() ? '준비 중' : data?.status === 'stale' ? '갱신 필요' : data?.status === 'failed' ? '생성 실패' : '준비 전';
    window.WholeSummaryUI?.sync();
    rendered();
  }

  /** 재생 위치가 속한 목차 버튼에 active·aria-current를 단다(영상 timeupdate·seeked 등에서 호출). */
  function highlight() {
    const valid = ready() && !window.SegmentEditor?.structureChanged();
    const time = video.currentTime * 1000;
    const active = valid && !video.ended ? data.result.chapters.find(chapter => time >= chapter.start_ms && time < chapter.end_ms)?.id : null;
    for (const button of $('subtitle-body').querySelectorAll('.chapter-jump')) {
      button.classList.toggle('active', button.dataset.chapter === active);
      if (button.dataset.chapter === active) button.setAttribute('aria-current', 'true');
      else button.removeAttribute('aria-current');
    }
  }

  // ─── 폴링 (whole-summary.js와 같은 구조) ───

  /**
   * 자막이 아직 안 끝났거나, 목차가 진행 중이거나, 아직 만들 수 없거나, 상태 요청이 실패했으면 POLL_MS 뒤 다시 확인한다.
   * 실패도 다시 묻는다. 예전에는 첫 요청이 한 번 실패하면 '확인하고 있습니다'에 멈추고 목차 버튼도 꺼져 있었다.
   */
  function schedule() {
    clearTimeout(timer);
    const waiting = state.batch?.jobs.find(job => job.id === selected)?.state !== 'completed';
    if (selected && (waiting || busy() || (!data?.available && data?.status === 'unavailable') || error)) timer = setTimeout(refresh, POLL_MS);
  }

  /**
   * 선택 영상의 목차 상태를 불러와 다시 그린다.
   * 주의: 응답이 오는 사이 다른 영상을 골랐거나 더 새 요청이 나갔으면(requestVersion) 응답을 버린다.
   *   서버 종료 중이면 요청하지 않는다.
   */
  async function refresh() {
    if (window.ServerControl?.stoppingRequested()) return;
    const id = selected;
    const version = ++requestVersion;
    if (!id) return;
    try {
      const value = await api(`/api/videos/${encodeURIComponent(id)}/analysis`);
      if (version !== requestVersion || id !== selected) return;
      data = value;
      error = '';
      paint();
    } catch (requestError) {
      if (id === selected && version === requestVersion) {
        error = requestError.message;
        paint();
      }
    } finally {
      if (id === selected && version === requestVersion) schedule();
    }
  }

  /**
   * 선택 영상이나 revision이 바뀌었으면 상태·미뤄 둔 이동·패널을 모두 비우고 다시 불러온다. 그다음 다시 그린다.
   * 다른 영상으로 바꾸면 열려 있던 요약·목차 패널을 닫는다.
   */
  function sync() {
    const id = state.selected || null;
    const currentRevision = state.result?.job.id === id ? state.result.job.revision : null;
    if (id !== selected || currentRevision !== revision) {
      selected = id;
      revision = currentRevision;
      data = null;
      error = '';
      pending = null;
      requestVersion++;
      clearTimeout(timer);
      returns.clear();
      for (const [, panel] of panels) $(panel).hidden = true;
      overviewState();
      $('chapter-list').replaceChildren();
      $('chapter-list').dataset.analysis = '';
      if (id) refresh();
    }
    paint();
  }

  // ─── 생성과 목차 이동 ───

  /** 목차 생성을 요청한다(사용자가 '목차 생성/갱신'을 눌렀을 때만 모델을 쓴다). */
  async function generate() {
    if (!selected || loading) return;
    const id = selected;
    loading = true;
    paint();
    try {
      const value = await api(`/api/videos/${encodeURIComponent(id)}/analysis`, { method: 'POST' });
      if (id === selected) {
        data = value;
        paint();
        schedule();
      }
    } catch (error) {
      toast(error.message, true);
    } finally {
      loading = false;
      if (id === selected) paint();
    }
  }

  /**
   * 목차 시작 위치로 자막 목록을 스크롤하고 영상을 그 시각으로 옮긴다(자동 재생은 하지 않음).
   * 주의: 영상 메타데이터가 아직 없으면 이동을 pending에 미뤘다가 loadedmetadata에서 이어서 한다.
   *   영상이 이미 다른 영상으로 바뀌었으면 ReviewPlayer.seek가 expectedJob 검사로 이동하지 않는다.
   */
  async function jump(ms, id, chapterId) {
    if (id !== selected || id !== state.selected || !ready() || window.SegmentEditor?.structureChanged()) return;
    const chapter = data.result.chapters.find(item => item.id === chapterId);
    if (!chapter) return;
    const cueId = (chapter.owned_segment_ids || chapter.source_segment_ids || [])[0];
    const row = [...$('subtitle-rows').querySelectorAll('.segment')].find(segmentRow => segmentRow.dataset.segment === cueId);
    const scrollToCue = () => {
      if (id === selected && row?.isConnected) {
        const body = $('subtitle-body');
        body.scrollTop += row.getBoundingClientRect().top - body.getBoundingClientRect().top;
      }
    };
    returns.clear();
    scrollToCue();
    if (video.readyState < 1 && !video.error) {
      pending = { ms, id, chapterId };
      $('analysis-status').textContent = '영상을 불러온 뒤 선택한 목차로 이동합니다.';
      return;
    }
    pending = null;
    await ReviewPlayer.seek(ms / 1000, { autoplay: false, expectedJob: id, strict: true });
    // seek가 접힌 영상 영역을 펼치면 레이아웃이 바뀌므로 한 번 더 맞춘다.
    scrollToCue();
  }

  // ─── 이벤트 연결 ───

  for (const [button, id] of panels) {
    $(button).onclick = () => toggleOverview(id);
    $(id).querySelector('.overview-close').onclick = () => closeOverview(id);
    $(id).addEventListener('keydown', event => {
      if (event.key === 'Escape') {
        event.preventDefault();
        closeOverview(id);
        $(button).focus({ preventScroll: true });
      }
    });
  }
  $('analysis-generate').onclick = generate;
  $('analysis-cancel').onclick = async () => {
    if (!selected) return;
    const id = selected;
    try {
      const value = await api(`/api/videos/${encodeURIComponent(id)}/analysis/cancel`, { method: 'POST' });
      if (id === selected) {
        data = value;
        paint();
      }
    } catch (error) {
      toast(error.message, true);
    }
  };
  // 자막 목록 안 목차 제목 버튼은 다시 그려질 수 있어 부모(#subtitle-body)에서 한 번에 받는다.
  $('subtitle-body').addEventListener('click', event => {
    const button = event.target.closest('.chapter-jump');
    if (button && !button.disabled) jump(Number(button.dataset.ms), selected, button.dataset.chapter);
  });
  video.addEventListener('loadedmetadata', () => {
    if (pending) {
      const value = pending;
      pending = null;
      jump(value.ms, value.id, value.chapterId);
    }
  });
  video.addEventListener('error', () => {
    pending = null;
  });
  for (const name of ['timeupdate', 'seeked', 'loadedmetadata', 'ended']) video.addEventListener(name, highlight);
  // 다운로드 직전에 상태를 다시 확인한다(그사이 자막이 저장돼 목차가 낡았으면 받지 않음).
  for (const [id, format] of [['download-analysis-txt', 'txt'], ['download-analysis-zip', 'zip'], ['download-analysis-km101', 'km101']]) $(id).onclick = async () => {
    if (!selected) return;
    const jobId = selected;
    try {
      const value = await api(`/api/videos/${encodeURIComponent(jobId)}/analysis`);
      if (jobId !== selected) return;
      data = value;
      paint();
      if (!value.available) throw new Error('목차 갱신 후 다시 내려받아주세요.');
      triggerDownload(`/api/videos/${encodeURIComponent(jobId)}/analysis/download?format=${format}`);
      setDownloadMenu(false);
    } catch (error) {
      toast(error.message, true);
    }
  };
  // 페이지를 떠나거나 서버가 종료되면 폴링을 멈추고 진행 중 응답·미뤄 둔 이동을 무시한다.
  window.addEventListener('pagehide', () => {
    clearTimeout(timer);
    requestVersion++;
    pending = null;
  });
  window.addEventListener('server-shutdown', () => {
    clearTimeout(timer);
    requestVersion++;
    pending = null;
  });

  return {
    sync,
    refresh,
    rendered,
    // 과거 목차 결과(schema v1~v3)에 들어 있던 전체 요약 글. 지금 백엔드는 목차 결과에 summary를 넣지 않으므로
    // (analysis_compat.validate_result가 거절) 실제 서버 응답에서는 늘 null이다.
    // tests/run_analysis_browser.py(184~186행)가 summary를 주입해 '요약 글이 HTML로 해석되지 않는지'를
    // 이 경로로 검사하므로 남겨 둔다. 지우려면 그 검사를 /summary 응답 주입으로 옮겨야 한다.
    legacySummary: () => ready() && typeof data.result.summary === 'string' ? data.result.summary : null
  };
})();
