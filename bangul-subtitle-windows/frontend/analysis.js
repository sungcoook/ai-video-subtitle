/*
 * analysis.js - 영상 한 개의 "목차" 기능: 저장된 목차 상태를 보여 주고, 목차 생성·취소·다운로드를 하고,
 *   자막 목록 사이에 목차 제목을 끼워 넣어 누르면 그 위치로 이동한다. 목차/요약 곁 패널을 열고 닫는다.
 *
 * 화면에서 맡는 부분:
 *   #analysis-panel(상태 #analysis-status, 진행 #analysis-progress, #analysis-generate, #analysis-cancel, #analysis-resource),
 *   목차/요약 패널 #overview와 열기 버튼 #overview-toggle(패널 위쪽 #whole-summary는 whole-summary.js가 그린다),
 *   #chapter-navigation(목차 목록 #chapter-list: 목차마다 시각·제목 이동 버튼과 그 아래 목차별 요약, #chapter-count, #analysis-version),
 *   #subtitle-rows 안의 .transcript-chapter 제목(자막 행 사이), 목차 다운로드 버튼(#download-analysis-txt / -zip / -km101 / -csv).
 * API (backend/app/analysis_routes.py, 상태 사전은 analysis_status.py current + analysis_service.status):
 *   GET  /api/videos/{id}/analysis → {status, phase, progress, available, result: {chapters, diagnostics, analysis_id},
 *        source_revision, freshness, km101_ready, resource, blocked_reason, error}
 *        source_revision은 결과가 아니라 지금 저장된 자막 revision(jobs.revision)이다.
 *        km101_ready는 지금 서버 코드에서 available과 늘 같고, km101_reason은 null 또는 'analysis_unavailable'뿐이다.
 *        목차 하나: {id, start_ms, end_ms, title, subtitle, summary(목차별 요약), owned_segment_ids, …}
 *   POST /api/videos/{id}/analysis (생성),  POST …/analysis/cancel (취소),
 *   GET  …/analysis/download?format=txt|zip|km101|csv (triggerDownload로 받음)
 *   GET  …/analysis/download?format=km101|table - sidePanel이 곁 패널 보기(JSON·문제·표)용으로 받는다.
 *        현재 목차가 없거나 낡았으면 409다.
 * 원칙: 저장된 결과만 보여 준다. 화면 이동이나 다운로드는 모델 추론을 부르지 않는다(생성 버튼만 요청).
 *   목차는 현재 저장 revision과 같을 때만 '준비됨'으로 본다. 구간 나누기·시간 수정 중에는 목차 이동을 막는다
 *   (시간이 바뀐 자막에 옛 목차 위치를 붙이지 않기 위해).
 * 이 파일 맨 위의 공용 함수(classic script 최상위 function 선언이라 전역이고, 뒤에 로드되는 파일이 함께 쓴다):
 *   statusPoller - 목차·전체 요약의 상태 폴링(refresh → paint → schedule, 2.5초). whole-summary.js도 쓴다.
 *   sidePanel - 곁 패널 보기(JSON·표·문제)의 공통 뼈대. json-view.js·result-table.js·question-view.js가 쓴다.
 *   closeSidePanels - 곁 패널을 하나만 남기고 닫는다. sidePanel과 이 파일의 목차/요약 패널이 쓴다.
 *   그래서 index.html에서 이 파일은 whole-summary.js·json-view.js·question-view.js·result-table.js보다 먼저 와야 한다.
 * 다른 파일과의 연결 (window.AnalysisUI, app.js·transcript.js·downloads.js 뒤에 로드):
 *   sync() - generation-controls.js updateControls가 끝에 부른다(선택 영상·결과가 바뀌었는지 확인).
 *   refresh() - 즉시 다시 불러오기. transcript.js(자막 저장 뒤), generation-controls.js commitOutputStage(생성 범위 변경 뒤),
 *     브라우저 테스트(tests/whitebox-frontend.spec.cjs)가 부른다.
 *   rendered() - transcript.js renderResult가 자막 목록을 다시 그린 뒤 부른다(목차 제목을 다시 끼워 넣음).
 *   beginEdit() - 수정 버튼(transcript.js)이 부른다. 목차·전체 요약 초안(state.overviewDraft)을 채우고 패널을 연다(1100px 이하는 자막 입력칸이 보이도록 열지 않는다).
 *     수정 중에는 목차마다 제목·소제목·구간 요약 입력칸을 그린다(저장은 transcript.js save가 PUT …/overview로).
 *   paint 끝에서 window.WholeSummaryUI.sync()를 부른다.
 *   쓰는 전역: state, $, api, node, timecode, dirty, toast, selectedJob, overviewField, overviewPayload(app.js),
 *     segmentRows(transcript.js), triggerDownload, setDownloadMenu(downloads.js),
 *     ReviewPlayer.seek(video-review.js), window.SegmentEditor.structureChanged(), window.ServerControl(server-control.js).
 */
'use strict';

const STATUS_POLL_MS = 2500; // 목차·전체 요약 상태 확인 간격(ms). 줄이면 진행 표시가 빨라지는 대신 서버 요청이 늘어난다

/**
 * 영상 한 개의 생성 상태(GET /api/videos/{id}/{kind})를 선택 영상에 맞춰 받아 오는 폴링.
 * 입력: kind - 'analysis' 또는 'summary', shouldPoll(common) - 다시 물을지(common은 두 화면 공통 조건),
 *   reset(otherVideo) - 선택 영상·revision이 바뀌어 상태를 비울 때 화면 쪽 정리, paint() - 다시 그리기
 * 출력 poll: selected(패널이 보고 있는 영상 ID)·revision(그 영상의 저장 자막 revision)·data(마지막 GET 응답)·
 *   error(요청 실패 문구. 서버 상태의 error와 별개)는 화면 쪽도 읽고 쓴다. 함수는 job·busy·queuedWhilePaused·schedule·refresh·sync.
 * 주의: 응답이 오는 사이 다른 영상을 골랐거나 더 새 요청이 나갔으면(version) 응답을 버린다. 서버 종료 중이면 요청하지 않는다.
 *   페이지를 떠나거나 서버가 종료되면 폴링을 멈추고 진행 중 응답을 무시한다.
 */
function statusPoller(kind, shouldPoll, reset, paint) {
  const poll = {selected: null, revision: null, data: null, error: ''};
  let version = 0; // 상태 요청마다 증가. 늦게 온 응답을 버린다.
  let timer = null; // 다음 refresh 예약(setTimeout id). 다시 예약하거나 영상을 바꿀 때 지운다
  /** 열린 묶음(state.batch.jobs)에서 패널이 보고 있는 영상 항목. 없으면 undefined. */
  poll.job = () => state.batch?.jobs.find(job => job.id === poll.selected);
  /** 서버에서 생성이 대기 중이거나 실행 중인지(진행 막대·취소 버튼을 보이고 생성 버튼을 끈다). */
  poll.busy = () => ['queued', 'running'].includes(poll.data?.status);
  /** 일시중지된 작업에서 차례를 기다리는 중인지(안내 문구를 '쉬는 중'으로 바꾼다). */
  poll.queuedWhilePaused = () => poll.data?.status === 'queued' && ['stopped', 'stop_requested'].includes(state.batch?.state);

  /**
   * 자막이 아직 안 끝났거나, 생성이 진행 중이거나, 아직 만들 수 없거나, 상태 요청이 실패했으면 STATUS_POLL_MS 뒤 다시 확인한다.
   * 실패도 다시 묻는다. 예전에는 첫 요청이 한 번 실패하면 '확인하고 있습니다'에 멈추고 목차 버튼도 꺼져 있었다.
   */
  poll.schedule = () => {
    clearTimeout(timer);
    const common = poll.selected && (poll.job()?.state !== 'completed' || poll.busy() || (!poll.data?.available && poll.data?.status === 'unavailable') || poll.error);
    if (shouldPoll(Boolean(common))) timer = setTimeout(poll.refresh, STATUS_POLL_MS);
  };

  /** 선택 영상의 상태를 불러와 다시 그린다. */
  poll.refresh = async () => {
    if (window.ServerControl?.stoppingRequested()) return;
    const id = poll.selected;
    // 영상이 없어도 번호는 올린다: 앞서 나간 요청의 응답이 도착해도 버려지게 한다.
    const request = ++version;
    if (!id) return;
    try {
      const value = await api(`/api/videos/${encodeURIComponent(id)}/${kind}`);
      if (request !== version || id !== poll.selected) return;
      poll.data = value;
      poll.error = '';
      paint();
    } catch (requestError) {
      if (request === version && id === poll.selected) {
        poll.error = requestError.message;
        paint();
      }
    } finally {
      if (request === version && id === poll.selected) poll.schedule();
    }
  };

  /** 선택 영상이나 revision이 바뀌었으면 상태를 비우고 다시 불러온다. 그다음 다시 그린다. */
  poll.sync = () => {
    const id = state.selected || null;
    const currentRevision = state.result?.job.id === id ? state.result.job.revision : null;
    if (id !== poll.selected || currentRevision !== poll.revision) {
      reset(id !== poll.selected);
      poll.selected = id;
      poll.revision = currentRevision;
      poll.data = null;
      poll.error = '';
      version++;
      clearTimeout(timer);
      if (id) poll.refresh();
    }
    paint();
  };

  // 'server-shutdown'은 server-control.js가 종료가 받아들여졌을 때 window에 보내는 이벤트다.
  for (const eventName of ['pagehide', 'server-shutdown']) window.addEventListener(eventName, () => {
    clearTimeout(timer);
    version++;
  });
  return poll;
}

const sidePanelClosers = []; // 곁 패널(목차/요약·JSON·문제·표)마다 닫기 함수. 곁 패널에는 하나만 보인다.

/** except 를 뺀 곁 패널을 모두 닫는다(except 없이 부르면 전부). */
function closeSidePanels(except) {
  for (const close of sidePanelClosers) if (close !== except) close();
}

/**
 * 곁 패널 보기 하나(JSON·표·문제)의 공통 뼈대: 보기 버튼으로 켜고 끄고, 선택 영상의 결과를 받아 그린다.
 * 입력 view: toggle·panel - 버튼·결과 칸 id, format - GET /api/videos/{id}/analysis/download?format= 값,
 *   eligible() - 이 작업에서 버튼을 켤지, loading(job)·loaded(job, data)·failed(job, error) - 그리기,
 *   watchPhase - 처리 단계(workflow_phase)가 바뀔 때도 다시 받을지, toggled(on) - 켜기 직전·끈 직후 알림(없어도 됨)
 * 출력: {sync, close}. sync는 선택 영상이나 처리 상태가 바뀌었을 때만 다시 받는다. close는 다른 곁 패널이 열릴 때 불린다.
 */
function sidePanel(view) {
  let active = false; // 보기가 켜져 있는지
  let shown = ''; // 지금 칸에 그린 영상·상태 키(같으면 다시 받지 않음)
  let request = 0; // 요청마다 증가. 영상을 바꾼 뒤 늦게 온 응답을 버린다.
  const close = () => active && setActive(false);

  /**
   * 보기를 켜거나 끈다. 켜면 버튼 aria-pressed·패널 hidden을 바꾸고 다른 곁 패널을 닫은 뒤 바로 받아 온다.
   * shown을 비워, 같은 영상으로 다시 켜도 최신 결과를 새로 받게 한다.
   */
  function setActive(on) {
    if (on) view.toggled?.(true);
    active = on;
    $(view.toggle).setAttribute('aria-pressed', String(on));
    $(view.panel).hidden = !on;
    if (on) closeSidePanels(close);
    shown = '';
    if (on) sync();
    else view.toggled?.(false);
  }

  /**
   * 버튼 사용 가능 여부를 맞추고, 켜져 있으면 선택 영상의 결과를 받아 그린다.
   * 호출: 이 보기의 window.XxxView.sync()를 transcript.js renderResult·app.js(SSE 메시지 처리 끝)가 부른다.
   */
  async function sync() {
    // 대상이 아닌 작업에서는 선택 영상이 없는 것처럼 칩을 끄고 패널을 닫는다.
    const job = view.eligible() && selectedJob();
    $(view.toggle).disabled = !job;
    if (!job && active) setActive(false);
    if (!active || !job) return;
    // 영상·처리 상태·revision(필요하면 처리 단계)이 같으면 SSE가 자주 와도 다시 받지 않는다.
    const key = [job.id, job.state, job.workflow_state, job.revision, view.watchPhase && job.workflow_phase].join(':');
    if (key === shown) return;
    shown = key;
    const token = ++request;
    view.loading(job);
    try {
      const data = await api(`/api/videos/${encodeURIComponent(job.id)}/analysis/download?format=${view.format}`);
      if (token === request) view.loaded(job, data);
    } catch (error) {
      // 목차가 아직 없거나 낡았으면 서버가 409로 이유를 알려 준다.
      if (token === request) view.failed(job, error);
    }
  }

  $(view.toggle).addEventListener('click', () => setActive(!active));
  sidePanelClosers.push(close);
  return { sync, close };
}

window.AnalysisUI = (() => {
  const SIDE_PANEL_REPLACES_SUBTITLES = '(max-width: 1100px)'; // workspace-shell.css의 같은 폭 규칙: 곁 패널을 열면 자막을 숨긴다
  const video = $('review-video');
  let loading = false; // 생성 요청 중
  let pending = null; // 영상이 아직 로드되지 않아 미뤄 둔 목차 이동 {ms, id, chapterId}
  const toggle = $('overview-toggle'), overview = $('overview'); // 목차/요약 열기 버튼과 패널(위 전체 요약, 아래 목차)

  // ─── 목차/요약 패널 열고 닫기 (자막 옆 곁 패널, 결과 표·JSON과 번갈아 하나만) ───

  /** 열기 버튼의 aria-expanded와 눌림 모양(overview-active)을 패널 hidden 상태에 맞춘다. */
  function overviewState() {
    toggle.setAttribute('aria-expanded', String(!overview.hidden));
    toggle.classList.toggle('overview-active', !overview.hidden);
  }

  let editingInput = null; // 패널을 열 때 쓰던 자막 입력칸(닫으면 초안을 쓰던 자리로 포커스를 돌려줌)

  /** 패널을 닫는다. 패널 안에 포커스가 있었으면 쓰던 자막 입력칸, 없으면 열기 버튼으로 돌려준다. */
  function closeOverview() {
    if (overview.hidden) return;
    const focused = overview.contains(document.activeElement);
    overview.hidden = true;
    overviewState();
    if (focused) (editingInput?.isConnected ? editingInput : toggle).focus({ preventScroll: true });
  }

  /**
   * 패널을 열거나 닫는다. 곁 패널에는 하나만 보이므로 열 때 문제·결과 표·JSON 보기를 닫는다.
   * 자막 칸과 따로 있으므로 열고 닫아도 자막 스크롤 위치는 바뀌지 않는다.
   */
  function toggleOverview() {
    if (!overview.hidden) {
      closeOverview();
      return;
    }
    if (document.activeElement?.matches('#subtitle-rows textarea')) editingInput = document.activeElement;
    closeSidePanels(closeOverview);
    overview.hidden = false;
    overviewState();
  }

  /**
   * 수정 모드 시작: 지금 목차(와 준비된 전체 요약)로 초안을 만들고 패널을 연다.
   * 목차가 준비되지 않았으면 초안 없이 패널만 연다(상태 문구만 보이고 고칠 칸은 없다).
   * 주의: 패널이 자막 자리를 모두 쓰는 좁은 화면(SIDE_PANEL_REPLACES_SUBTITLES)에서는 열지 않고 열린 곁 패널도 닫는다.
   *   열면 자막 입력칸이 숨어 수정 모드에서 자막을 고칠 수 없다. 목차·요약 칸은 초안이 있으니 목차/요약 버튼으로 열어 고친다.
   */
  function beginEdit() {
    const summary = window.WholeSummaryUI?.current();
    state.overviewDraft = ready() ? {
      analysisId: poll.data.result.analysis_id,
      chapters: poll.data.result.chapters.map(chapter => ({id: chapter.id, title: chapter.title, subtitle: [...(chapter.subtitle || [])], summary: chapter.summary || ''})),
      summary: summary ? {summary: summary.summary, tags: (summary.tags || []).join(', ')} : null
    } : null;
    if (state.overviewDraft) state.overviewDraft.original = JSON.stringify(overviewPayload());
    if (matchMedia(SIDE_PANEL_REPLACES_SUBTITLES).matches) {
      closeSidePanels();
      return;
    }
    if (overview.hidden && !toggle.disabled) toggleOverview();
  }

  // ─── 준비 상태 판단 ───

  /**
   * 목차가 있고, 지금 선택·표시 중인 영상의 현재 저장 revision으로 만든 결과일 때만 참.
   * available은 서버가 "결과가 지금 자막과 맞다"고 판정한 값이고, source_revision(서버의 jobs.revision)을
   * 화면이 들고 있는 자막(state.result)과 묶음 항목의 revision에 다시 맞춰 본다(응답 뒤 저장된 경우를 거른다).
   */
  const ready = () => Boolean(poll.data?.available && poll.data.result && poll.selected === state.selected && state.result?.job.id === poll.selected && poll.data.source_revision === state.result.job.revision && poll.data.source_revision === poll.job()?.revision);

  /**
   * 목차 하나에 대한 검토 안내 문구 목록. 서버 진단(diagnostics)에서 찾는다.
   *   semantic_boundaries: 목차 시작 경계 보정이 '검토 필요'(boundary 번호 = 목차 번호 - 1, ID 끝 3자리가 번호)
   *   title_scope: 제목이 구간 전체를 대표하는지 '검토 필요'
   */
  function reviewNotes(chapterId) {
    const notes = [];
    for (const diagnostic of poll.data?.result?.diagnostics || []) {
      if (diagnostic.code === 'semantic_boundaries' && (diagnostic.refinement?.adjustments || []).some(adjustment => adjustment.boundary === Number(chapterId.slice(-3)) - 1 && adjustment.status === 'needs_review')) notes.push('목차 시작 지점을 원문과 확인해주세요.');
      if (diagnostic.code === 'title_scope' && (diagnostic.chapters || []).some(chapter => chapter.chapter_id === chapterId && chapter.needs_review)) notes.push('제목이 구간 전체를 대표하는지 확인해주세요.');
    }
    return notes;
  }

  // ─── 목차 그리기 ───

  /** 수정 모드에서 목차 하나의 제목·소제목(한 줄에 하나)·구간 요약 입력칸. 입력은 초안(draft)에 바로 쓴다. */
  function chapterEditor(draft) {
    const box = node('div', 'chapter-edit');
    const title = overviewField('제목', 'input', draft.title, value => { draft.title = value; });
    title.querySelector('input').maxLength = 80;
    box.append(title,
      overviewField('소제목 (한 줄에 하나)', 'textarea', draft.subtitle.join('\n'), value => { draft.subtitle = value.split('\n'); }),
      overviewField('구간 요약', 'textarea', draft.summary, value => { draft.summary = value; }));
    return box;
  }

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
    const chapters = valid ? poll.data.result.chapters : [];
    const signature = valid ? JSON.stringify([poll.selected, poll.revision, poll.data.result.analysis_id, chapters]) : '';
    if (rows.dataset.chaptersKey !== signature) {
      rows.dataset.chaptersKey = signature;
      rows.querySelectorAll('.transcript-chapter').forEach(row => row.remove());
      const cues = segmentRows();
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
   * 다운로드 버튼은 현재 저장 자막의 목차가 준비됐을 때만 켠다(km101·CSV는 형식 업그레이드도 필요).
   */
  function paint() {
    const job = poll.job();
    const available = ready();
    const structureChanged = Boolean(window.SegmentEditor?.structureChanged());
    $('chapter-navigation').dataset.ready = String(available && poll.data?.status === 'completed' && poll.data?.km101_ready && !dirty() && !structureChanged && !poll.data?.error && poll.data?.freshness !== 'stale');
    $('analysis-panel').hidden = job?.state !== 'completed' || state.result?.job.id !== poll.selected || Boolean(state.batch?.subtitles_only);
    toggle.disabled = $('analysis-panel').hidden;

    // ── 1. 상태 문구 ──
    const phases = {
      waiting_resource: '목차 제목 모델 준비를 기다리고 있습니다. 요청한 자막은 보존됩니다.',
      embedding: '의미 임베딩으로 목차 경계를 찾고 있습니다.',
      loading: '목차 제목 모델을 불러오고 있습니다.',
      chunking: '자막의 분석 범위를 나누고 있습니다.',
      chapters: '각 목차의 제목을 작성하고 있습니다.',
      validating: '분석 결과를 검증하고 있습니다.'
    };
    $('analysis-status').textContent = (poll.error || poll.data?.error || phases[poll.data?.phase] || labels[poll.data?.status] || '목차 상태를 확인하고 있습니다.') + (poll.data?.freshness === 'stale' ? ' · 저장 자막이 바뀌어 갱신이 필요합니다.' : '') + (structureChanged ? ' · 구간이나 시간을 수정했습니다. 저장 후 목차를 갱신해주세요.' : '');
    // 일시중지된 작업의 차례 대기는 '쉬는 중'으로 알린다(재시작하면 이어서 생성).
    if (poll.queuedWhilePaused()) $('analysis-status').textContent = '일시중지되어 방울이가 쉬고 있어요. 재시작하면 목차를 이어서 만듭니다.';
    $('analysis-status').classList.toggle('error', Boolean(poll.error || poll.data?.error));
    $('analysis-progress').hidden = !poll.busy();
    $('analysis-progress').value = poll.data?.progress || 0;

    // ── 2. 생성·취소 버튼 ──
    $('analysis-generate').disabled = loading || poll.busy() || job?.state !== 'completed' || !poll.data?.resource?.available || state.busy;
    $('analysis-generate').textContent = poll.data?.status === 'stale' ? '목차 갱신' : poll.data?.available ? '목차 준비됨' : '목차 생성';
    // 아래 km101_ready가 거짓인 분기('AI 분석 형식으로 갱신', schema_upgrade_required 안내)는 옛 결과 형식용이다.
    // 지금 서버(analysis_status.py)는 km101_ready를 available과 같게 내므로 실제로는 나타나지 않는다.
    if (poll.data?.available && poll.data?.km101_ready) $('analysis-generate').disabled = true;
    if (poll.data?.available && !poll.data?.km101_ready) $('analysis-generate').textContent = 'AI 분석 형식으로 갱신';
    if (poll.data?.blocked_reason === 'CONFIG_CHANGED') {
      $('analysis-generate').disabled = loading || job?.state !== 'completed' || state.busy;
      $('analysis-generate').textContent = '현재 설정으로 갱신';
    }
    $('analysis-generate').title = poll.data?.resource?.reason || '';
    $('analysis-cancel').hidden = !poll.busy();

    // ── 3. 다운로드 버튼 ──
    for (const id of ['download-analysis-txt', 'download-analysis-zip']) {
      $(id).disabled = !available;
      $(id).title = available ? '현재 저장 자막의 목차를 받습니다.' : '현재 저장 자막의 목차가 필요합니다.';
    }
    for (const [id, name] of [['download-analysis-km101', 'JSON'], ['download-analysis-csv', 'CSV']]) {
      $(id).disabled = !available || !poll.data?.km101_ready;
      $(id).title = poll.data?.km101_reason === 'schema_upgrade_required' ? `${name}을 받으려면 목차를 갱신해주세요.` : '';
    }
    $('analysis-resource').textContent = poll.data?.resource && !poll.data.resource.available ? poll.data.resource.reason : '';

    // ── 4. 목차 목록: 시각·제목 이동 버튼 아래에 목차별 요약 (내용이 같으면 다시 만들지 않음) ──
    //   수정 모드에서는 요약 글 대신 입력칸을 그린다. 입력 중 다시 그리지 않도록 초안 내용은 signature에 넣지 않는다.
    const list = $('chapter-list');
    const draft = state.editing && available && !structureChanged && state.overviewDraft?.analysisId === poll.data.result.analysis_id ? state.overviewDraft : null;
    const signature = available ? JSON.stringify([poll.data.result.analysis_id, poll.data.result.chapters, structureChanged, Boolean(draft)]) : '';
    if (list.dataset.analysis !== signature) {
      list.dataset.analysis = signature;
      list.replaceChildren();
      for (const [index, chapter] of (available ? poll.data.result.chapters : []).entries()) {
        const row = node('li', 'chapter-item');
        row.append(chapterButton(chapter));
        // 요약은 이동 버튼 밖의 글로 둔다(버튼 이름이 길어지지 않고, 글을 골라 복사할 수 있게).
        if (draft) row.append(chapterEditor(draft.chapters[index]));
        else if (chapter.summary) row.append(node('p', 'chapter-summary', chapter.summary));
        list.append(row);
      }
    }
    const reviewCount = available ? poll.data.result.chapters.filter(chapter => reviewNotes(chapter.id).length).length : 0;
    // '자동 생성 초안' 안내문은 두지 않는다(사용자 지시). 검토가 필요한 목차가 있을 때만 알린다.
    $('analysis-version').textContent = available && reviewCount ? `${reviewCount}개 목차 시작·제목 검토 필요` : '';
    $('chapter-count').textContent = available ? `${poll.data.result.chapters.length}개 · ${structureChanged?'저장 후 갱신 필요':'준비 완료'}` : poll.busy() ? '준비 중' : poll.data?.status === 'stale' ? '갱신 필요' : poll.data?.status === 'failed' ? '생성 실패' : '준비 전';
    window.WholeSummaryUI?.sync();
    rendered();
  }

  /** 재생 위치가 속한 목차 버튼에 active·aria-current를 단다(영상 timeupdate·seeked 등에서 호출). */
  function highlight() {
    const valid = ready() && !window.SegmentEditor?.structureChanged();
    const time = video.currentTime * 1000;
    const active = valid && !video.ended ? poll.data.result.chapters.find(chapter => time >= chapter.start_ms && time < chapter.end_ms)?.id : null;
    // 자막 사이 목차 제목과 곁 패널 목차 목록을 함께 표시한다.
    for (const button of document.querySelector('.review-main').querySelectorAll('.chapter-jump')) {
      button.classList.toggle('active', button.dataset.chapter === active);
      // 목차 목록의 줄 전체 강조용(:has() 없이 고르도록 줄에도 표시한다).
      button.closest('.chapter-item')?.classList.toggle('active', button.dataset.chapter === active);
      if (button.dataset.chapter === active) button.setAttribute('aria-current', 'true');
      else button.removeAttribute('aria-current');
    }
  }

  // ─── 폴링 (statusPoller) ───

  /**
   * 선택 영상이나 revision이 바뀌면 미뤄 둔 이동과 목차 목록을 비운다.
   * 다른 영상으로 바꾸면 열려 있던 목차/요약 패널을 닫는다. 같은 영상의 저장(revision 변경)은 패널을 열어 둔다
   *   (자막과 목차를 함께 고쳐 저장하는 중에 패널이 닫히지 않게).
   */
  const poll = statusPoller('analysis', common => common, otherVideo => {
    if (otherVideo) {
      overview.hidden = true;
      overviewState();
    }
    pending = null;
    $('chapter-list').replaceChildren();
    $('chapter-list').dataset.analysis = '';
  }, paint);

  // ─── 생성과 목차 이동 ───

  /** 목차 생성을 요청한다(사용자가 '목차 생성/갱신'을 눌렀을 때만 모델을 쓴다). */
  async function generate() {
    if (!poll.selected || loading) return;
    const id = poll.selected;
    loading = true;
    paint();
    try {
      const value = await api(`/api/videos/${encodeURIComponent(id)}/analysis`, { method: 'POST' });
      if (id === poll.selected) {
        poll.data = value;
        paint();
        poll.schedule();
      }
    } catch (error) {
      toast(error.message, true);
    } finally {
      loading = false;
      if (id === poll.selected) paint();
    }
  }

  /**
   * 목차 시작 위치로 자막 목록을 스크롤하고 영상을 그 시각으로 옮긴다(자동 재생은 하지 않음).
   * 주의: 영상 메타데이터가 아직 없으면 이동을 pending에 미뤘다가 loadedmetadata에서 이어서 한다.
   *   영상이 이미 다른 영상으로 바뀌었으면 ReviewPlayer.seek가 expectedJob 검사로 이동하지 않는다.
   */
  async function jump(ms, id, chapterId) {
    if (id !== poll.selected || id !== state.selected || !ready() || window.SegmentEditor?.structureChanged()) return;
    const chapter = poll.data.result.chapters.find(item => item.id === chapterId);
    if (!chapter) return;
    const cueId = (chapter.owned_segment_ids || chapter.source_segment_ids || [])[0];
    const row = segmentRows().get(cueId);
    const scrollToCue = () => {
      if (id === poll.selected && row?.isConnected) {
        const body = $('subtitle-body');
        body.scrollTop += row.getBoundingClientRect().top - body.getBoundingClientRect().top;
      }
    };
    scrollToCue();
    // 자막 파일 작업은 재생할 영상이 없어 자막 목록만 옮긴다.
    if (state.result?.job?.subtitle_source) return;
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

  toggle.onclick = toggleOverview;
  overview.querySelector('.overview-close').onclick = closeOverview;
  overview.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
      event.preventDefault();
      closeOverview();
      toggle.focus({ preventScroll: true });
    }
  });
  $('analysis-generate').onclick = generate;
  $('analysis-cancel').onclick = async () => {
    if (!poll.selected) return;
    const id = poll.selected;
    try {
      const value = await api(`/api/videos/${encodeURIComponent(id)}/analysis/cancel`, { method: 'POST' });
      if (id === poll.selected) {
        poll.data = value;
        paint();
      }
    } catch (error) {
      toast(error.message, true);
    }
  };
  // 목차 버튼은 다시 그려질 수 있어 버튼마다 달지 않고 부모에서 한 번에 받는다(이벤트 위임).
  // 버튼이 자막 사이 제목(#subtitle-body 안)과 곁 패널 목록(#review-side 안) 두 곳에 있어 둘을 감싼 .review-main에서 받는다.
  document.querySelector('.review-main').addEventListener('click', event => {
    const button = event.target.closest('.chapter-jump');
    if (button && !button.disabled) jump(Number(button.dataset.ms), poll.selected, button.dataset.chapter);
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
  for (const [id, format] of [['download-analysis-txt', 'txt'], ['download-analysis-zip', 'zip'], ['download-analysis-km101', 'km101'], ['download-analysis-csv', 'csv']]) $(id).onclick = async () => {
    if (!poll.selected) return;
    const jobId = poll.selected;
    try {
      const value = await api(`/api/videos/${encodeURIComponent(jobId)}/analysis`);
      if (jobId !== poll.selected) return;
      poll.data = value;
      paint();
      if (!value.available) throw new Error('목차 갱신 후 다시 내려받아주세요.');
      triggerDownload(`/api/videos/${encodeURIComponent(jobId)}/analysis/download?format=${format}`);
      setDownloadMenu(false);
    } catch (error) {
      toast(error.message, true);
    }
  };
  // 페이지를 떠나거나 서버가 종료되면 미뤄 둔 이동을 무시한다(폴링은 statusPoller가 멈춘다).
  for (const eventName of ['pagehide', 'server-shutdown']) window.addEventListener(eventName, () => {
    pending = null;
  });
  sidePanelClosers.push(closeOverview);

  /**
   * 곁 패널에 지금 무엇이 열렸는지 .review-main[data-side]에 적는다('overview'·'questions'·'json'·'table'·'').
   * 왜: workspace-shell.css가 자막 칸·곁 패널 배치를 이 속성으로 고른다. Chrome 94는 :has()가 든 규칙을 통째로 버린다.
   * 패널을 여닫는 곳(analysis.js·json-view.js·result-table.js·question-view.js)마다 부르지 않고 hidden 변화를 한곳에서 지켜본다.
   * 여러 패널이 동시에 보이는 순간이 있으면 표 → JSON → 문제 → 목차/요약 순으로 앞의 것을 고른다.
   */
  function markSide() {
    let side = '';
    if (!$('result-table').hidden) side = 'table';
    else if (!$('json-view').hidden) side = 'json';
    else if (!$('question-view').hidden) side = 'questions';
    else if (!$('analysis-panel').hidden && !$('overview').hidden) side = 'overview';
    reviewMain.dataset.side = side;
  }
  const reviewMain = document.querySelector('.review-main');
  new MutationObserver(markSide).observe(reviewMain, {subtree: true, attributes: true, attributeFilter: ['hidden']});
  markSide();

  return { sync: poll.sync, refresh: poll.refresh, rendered, beginEdit };
})();
