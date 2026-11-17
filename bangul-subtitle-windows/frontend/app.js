// app.js - 작업 화면의 공용 상태와 핵심 도구, 서버 연결(SSE), 작업 열기 흐름.
//
// 화면에서 맡는 부분:
//   - 머리말의 서버 연결 표시, 작업 기록 선택(#batch-select), 새 작업 버튼, 이전/다음 영상 버튼
//   - 모든 화면 조각이 함께 쓰는 전역 `state`와 도구(`$`, `api`, `appURL`, `node`, `toast`, `timecode`, `dirty` …)
//
// 부르는 API:
//   GET /api/config, GET /api/batches, GET /api/batches/{id}, GET /api/videos/{id}/subtitles,
//   SSE /api/batches/{id}/events (작업 상태가 바뀔 때마다 작업 전체 JSON이 온다)
//
// 다른 파일과 주고받는 것:
//   - 이 파일의 최상위 이름은 classic script 전역이라 다른 파일이 이름으로 부른다.
//     `api`는 테스트(tests/*.spec.cjs 등)가 `api=async(...)=>...`로 바꿔 끼우므로
//     반드시 재할당 가능한 `function api` 선언으로 두고, 다른 파일도 호출할 때마다 전역 `api`를 불러야 한다.
//   - 로드 순서(index.html): progress-status·video-review 등 → app.js → queue-view.js → generation-controls.js
//     → upload.js → transcript.js → downloads.js → 나머지 모듈. 이 파일들의 함수는 서로를 실행 시점에만 부르고,
//     첫 실행 `init()`은 마지막 조각(downloads.js) 끝에서 호출한다.
//   - 쓰는 다른 모듈: window.ProgressStatus, ReviewPlayer(이 파일보다 먼저 로드), window.ServerControl,
//     window.SegmentEditor, window.HistoryUI, window.BangulStorage.
'use strict';

// ─── 공용 도구 ───

const $ = id => document.getElementById(id);

/**
 * 화면 전체가 공유하는 상태. 다른 파일과 테스트가 `state.xxx`로 직접 읽고 쓴다.
 */
const state = {
  config: null,          // GET /api/config 응답(토큰·모델 목록·업로드 한도·ffmpeg·capabilities). 받기 전에는 null
  model: 'turbo',        // 선택한 음성 인식 모델 id(small·medium·turbo). 서버에 없는 모델이면 null
  batches: [],           // 작업 기록 목록(GET /api/batches)
  batch: null,           // 지금 열린 작업(영상 묶음) 전체. SSE 메시지가 올 때마다 통째로 바뀐다
  selected: null,        // 검토 화면에 띄운 영상(job) id
  result: null,          // 선택 영상의 자막 응답(GET /api/videos/{id}/subtitles). 불러오는 중이면 null
  reviewedJob: null,     // 검토 화면을 마지막으로 그릴 때의 영상 {id, state}. SSE가 상태 변화를 알아채는 기준
  draft: new Map(),      // 편집 초안: 구간 id → 입력 중인 문구(저장 전)
  editing: false,        // 편집 모드인지
  overviewDraft: null,   // 수정 모드의 목차·전체 요약 초안(analysis.js beginEdit이 채움). 고칠 목차가 없으면 null
  source: null,          // 열린 EventSource(SSE). 작업을 바꾸면 닫고 새로 연다
  busy: false,           // 서버 요청(업로드·시작·저장 등) 진행 중. 겹치는 요청을 막고 버튼을 끈다
  loading: false,        // 자막 결과를 불러오는 중
  version: 0,            // 결과 요청 번호. 늦게 도착한 옛 응답을 버리는 데 쓴다(loadResult)
  render: null,          // MP4 렌더 요청 {id, job, pending, state, revision}. 새로고침 후에도 이어 보려고 저장소에 둔다
  changed: [],           // 원본 비교 대화상자에서 바뀐 행 DOM 목록
  diffIndex: -1,         // 원본 비교에서 지금 강조한 바뀐 행 위치
  remoteRevision: null,  // 편집 중 다른 화면이 저장한 revision. 같은 알림을 두 번 띄우지 않으려고 기억한다
};

/** 작업·영상 상태 코드 → 화면 문구. history.js도 쓴다. */
const statusLabels = {
  waiting: '대기',
  queued: '대기',
  processing: '처리 중',
  completed: '완료',
  failed: '실패',
  draft: '등록됨',
  running: '처리 중',
  partial: '일부 실패',
  interrupted: '중단됨',
  rendering: '렌더링 중',
  stop_requested: '일시중지 처리 중',
  stopped: '일시중지됨',
  resetting: '작업 초기화 중',
  reset_failed: '초기화 재시도 필요',
};

/** 작업 기록 상태 문구. 앞 작업이 끝나기를 기다리는 작업(서버 waiting_turn)은 '처리 중' 대신 '대기 중'. history.js도 쓴다. */
function batchStatusLabel(batch) {
  return batch.waiting_turn ? '대기 중' : statusLabels[batch.state] || batch.state;
}

// 일시중지·초기화 계열 작업 상태. 이 상태에서는 영상이 '진행 중'으로 보이지 않는다.
// progress-status.js와 file-waveforms.js는 이 파일보다 먼저 로드되어 같은 목록을 따로 갖고 있다.
const PAUSED_STATES = ['stopped', 'stop_requested', 'resetting', 'reset_failed'];
// 작업 기록 선택칸 맨 위 '작업 기록 편집' 항목 값. 작업 id와 겹치지 않는다.
const MANAGE_HISTORY = '__manage_history__';

const TOAST_MS = 5000;         // 일반 알림 표시 시간
const ERROR_TOAST_MS = 10000;  // 오류 알림은 읽을 시간을 더 준다
const TICK_MS = 1000;          // 진행 표시 갱신·MP4 상태 확인 주기
const SSE_RETRY_MS = 3000;     // 닫힌 실시간 연결을 다시 확인하는 간격(경험적 값)
// SSE 가 이보다 오래 조용하면 일반 요청으로 상태를 받는다. 서버는 1초마다 보내므로 로컬에서는 일어나지 않는다.
// 왜: Cloudflare 터널(trycloudflare)은 SSE 연결 첫머리를 약 1분 붙잡아, 그동안 진행 중 빛이 꺼졌다(ENGINEERING 6장).
const SSE_QUIET_MS = 2500;
const SSE_QUIET_CHECK_MS = 1000;  // SSE 가 조용한지 살피는 주기

// 서버에 닿지 못했을 때(서버 꺼짐·연결 끊김) 보이는 문구. downloads.js 도 쓴다.
const OFFLINE_MESSAGE = '서버에 연결하지 못했습니다. 서버 실행 상태를 확인해주세요.';

let toastTimer;

/** 화면 아래 알림(#toast)을 띄운다. error면 빨간 모양으로 더 오래 보인다. */
function toast(message, error = false) {
  $('toast').textContent = message;
  $('toast').classList.toggle('error', error);
  $('toast').hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    $('toast').hidden = true;
  }, error ? ERROR_TOAST_MS : TOAST_MS);
}

/**
 * 앱 안의 경로를 절대 URL로 바꾼다.
 * 주의: 다른 origin을 가리키면 예외를 던진다(토큰이 붙은 요청이 밖으로 나가지 않게 하는 보안 검사).
 */
function appURL(path) {
  const url = new URL(path.replace(/^\/+/, ''), document.baseURI);
  if (url.origin !== location.origin) throw new Error('Only same-origin application URLs are allowed');
  return url.href;
}

/**
 * 서버 JSON API를 부른다. 작업 공간 토큰을 붙이고, 실패하면 서버의 detail 문구로 Error를 던진다(status에 HTTP 상태).
 * 입력: path - '/api/...', options - fetch 옵션(body가 FormData가 아니면 JSON으로 보낸다)
 * 출력: 응답 JSON
 * 주의: 연결 자체가 실패하면 OFFLINE_MESSAGE 로 바꾼다. 단 AbortError 는 그대로 던진다(취소 무시 로직이 이름으로 가린다).
 *       서버를 다시 켜면 토큰이 바뀐다. 403 이면 새 토큰을 받아 한 번만 다시 보낸다(retried).
 *       새로고침을 안내하면 저장하지 않은 편집이 사라지기 때문이다.
 *       테스트가 전역 `api`를 바꿔 끼우므로 `function` 선언을 유지한다(const 금지).
 */
async function api(path, options = {}, retried = false) {
  const headers = {'X-Workspace-Token': state.config?.token || '', ...options.headers};
  if (options.body && !(options.body instanceof FormData)) headers['Content-Type'] = 'application/json';
  let response;
  try {
    response = await fetch(appURL(path), {...options, headers});
  } catch (error) {
    // F1: 연결 실패는 영어 'Failed to fetch' 대신 한국어 안내로
    if (error.name === 'AbortError') throw error;
    throw new Error(OFFLINE_MESSAGE);
  }
  if (!response.ok) {
    if (response.status === 403 && !retried && await refreshToken()) return api(path, options, true);
    let message = '요청에 실패했습니다.';
    let code;   // 서버 DomainError.code(있을 때만). 문구가 아니라 이 값으로 분기한다.
    try {
      const data = await response.json();
      message = typeof data.detail === 'string' ? data.detail : '요청 형식을 확인해주세요.';
      code = data.code;
    } catch {}
    throw Object.assign(new Error(message), {status: response.status, code});
  }
  return response.json();
}

/** 서버가 다시 시작돼 토큰이 바뀌었으면 state.config.token 을 새 값으로 바꾸고 true 를 돌려준다. */
async function refreshToken() {
  try {
    const response = await fetch(appURL('/api/config'));
    const token = response.ok && (await response.json()).token;
    if (!token || token === state.config?.token) return false;
    state.config = {...state.config, token};
    return true;
  } catch {
    return false;
  }
}

/** DOM 요소를 만든다. 글자는 textContent로만 넣는다(HTML 문자열 대입 금지 — 자막 문구가 HTML로 해석되지 않게). */
function node(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

/** index.html 의 심볼을 가리키는 아이콘: <svg aria-hidden="true"><use href="#…"/></svg>. segment-editor.js도 쓴다. */
function icon(href) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('aria-hidden', 'true');
  const use = document.createElementNS(svg.namespaceURI, 'use');
  use.setAttribute('href', href);
  svg.append(use);
  return svg;
}

/** "HH:MM:SS,mmm" 형식(SRT 시각). 음수는 0으로 본다. */
function timecode(seconds) {
  let ms = Math.round(Math.max(0, seconds) * 1000);
  const hours = Math.floor(ms / 3600000);
  ms %= 3600000;
  const minutes = Math.floor(ms / 60000);
  ms %= 60000;
  const wholeSeconds = Math.floor(ms / 1000);
  ms %= 1000;
  return `${String(hours).padStart(2,'0')}:${String(minutes).padStart(2,'0')}:${String(wholeSeconds).padStart(2,'0')},${String(ms).padStart(3,'0')}`;
}

// ─── 편집 초안 ───

/**
 * 저장하지 않은 자막 편집이 있는지.
 * 구간 나누기·합치기 편집기(SegmentEditor)가 켜져 있으면 그쪽 판단을, 아니면 문구 초안을 마지막 저장본과 비교한다.
 */
function subtitleDirty() {
  return window.SegmentEditor?.active() ? SegmentEditor.dirty() : state.result && state.result.segments.some(segment => state.draft.get(segment.id) !== segment.saved_text);
}

/** 저장하지 않은 편집(자막 또는 목차·전체 요약)이 있는지. */
function dirty() {
  return Boolean(subtitleDirty() || overviewDirty());
}

/**
 * PUT /api/videos/{id}/overview 본문. 소제목은 빈 줄을 빼고, 태그는 쉼표로 나눈다.
 * 전체 요약 초안이 없으면(요약이 준비되지 않았으면) summary를 보내지 않는다.
 */
function overviewPayload() {
  const draft = state.overviewDraft;
  const body = {analysis_run_id: draft.analysisId, chapters: draft.chapters.map(chapter => ({id: chapter.id, title: chapter.title.trim(), subtitle: chapter.subtitle.map(line => line.trim()).filter(Boolean), summary: chapter.summary.trim()}))};
  if (draft.summary) body.summary = {summary: draft.summary.summary.trim(), tags: draft.summary.tags.split(',').map(tag => tag.trim()).filter(Boolean)};
  return body;
}

/** 목차·전체 요약 초안이 처음 불러온 값과 다른지. 구간 구조를 바꾼 중에는 목차가 낡으므로 보내지 않는다(거짓). */
function overviewDirty() {
  return Boolean(state.overviewDraft) && !window.SegmentEditor?.structureChanged() && JSON.stringify(overviewPayload()) !== state.overviewDraft.original;
}

/** 수정 모드의 목차·요약 입력칸 하나(label 안에 input·textarea). 입력하면 write(값)로 초안에 쓰고 버튼 상태를 갱신한다. */
function overviewField(label, tag, value, write) {
  const wrapper = node('label', 'overview-field', label);
  const control = document.createElement(tag);
  control.value = value;
  control.oninput = () => {
    write(control.value);
    updateControls();
  };
  wrapper.append(control);
  return wrapper;
}

/** 구간의 지금 문구: 입력칸 초안이 있으면 초안, 없으면 저장본. segment-editor.js·find-replace.js·korean-review.js도 부른다. */
function draftText(segment) {
  return state.draft.get(segment.id) ?? segment.saved_text;
}

/** 문구만 바뀐 구간 목록 [{id, text}]. segment-editor.js·video-review.js도 부른다. */
function draftChanges() {
  return (state.result?.segments || []).filter(segment => state.draft.get(segment.id) !== segment.saved_text).map(segment => ({id: segment.id, text: state.draft.get(segment.id)}));
}

/** 저장 요청 본문의 편집 부분. 구조 편집 중이면 SegmentEditor가 만든 본문을 쓴다. video-review.js도 부른다. */
function editPayload() {
  return window.SegmentEditor?.active() ? SegmentEditor.payload() : {changes: draftChanges()};
}

/** 묻지 않고 초안을 비우고 편집 모드를 끈다. generation-controls.js·history.js도 부른다(이미 확인받은 뒤). */
function clearDraft() {
  window.SegmentEditor?.cancel();
  state.editing = false;
  state.overviewDraft = null;
  state.draft.clear();
}

/**
 * 다른 작업·영상으로 옮기기 전에 초안을 버린다.
 * 출력: 저장 안 한 변경이 있는데 사용자가 취소하면 false(이동하지 않는다).
 */
function discard() {
  if (dirty() && !confirm('저장되지 않은 변경사항을 취소하고 이동할까요?')) return false;
  clearDraft();
  return true;
}

// ─── 요청 뼈대 ───

/**
 * 요청 하나를 state.busy 로 감싼다: 버튼을 끄고, 실패는 오류 알림으로 보이고, 끝나면 다시 켠다.
 * 호출: retryJob(queue-view.js), start·restartGeneration(generation-controls.js). 이미 요청 중인지는 부르는 쪽이 먼저 본다.
 */
async function runBusy(task) {
  state.busy = true;
  updateControls();
  try {
    await task();
  } catch (error) {
    toast(error.message, true);
  } finally {
    state.busy = false;
    updateControls();
  }
}

/**
 * POST 를 보내고, 서버가 "확정 구간을 재사용할 수 없어 처음부터"(CHECKPOINT_RESTART_REQUIRED)라고 답하면
 * question 으로 확인받은 뒤 allow_from_beginning 으로 다시 보낸다. 사용자가 취소하면 원래 오류를 던진다.
 */
async function postAllowingRestart(path, body, question) {
  try {
    return await api(path, {method: 'POST', body});
  } catch (error) {
    if (error.code !== 'CHECKPOINT_RESTART_REQUIRED' || !confirm(`${error.message}\n${question}`)) throw error;
    return api(path, {method: 'POST', body: JSON.stringify({allow_from_beginning: true})});
  }
}

// ─── 서버 연결과 작업 기록 ───

/** 지금 선택한 영상(state.selected)의 묶음 안 항목. 묶음이 없거나 선택이 없으면 undefined. */
function selectedJob() {
  return state.batch?.jobs.find(job => job.id === state.selected);
}

/** 머리말 연결 표시를 바꾼다. 서버 종료 중이면 ServerControl이 표시를 맡는다. */
function setConnected(yes) {
  if (window.ServerControl?.connection(yes)) return;
  ProgressStatus.connection(yes);
  $('connection-dot').classList.toggle('connected', yes);
  $('connection-text').textContent = yes ? '서버 연결됨' : '연결 재시도 중';
}

/** 작업 기록 목록을 다시 받아 #batch-select를 채운다. 지금 열린 작업을 선택 상태로 둔다. */
async function refreshHistory() {
  state.batches = await api('/api/batches');
  const select = $('batch-select');
  // 펼친 목록 맨 위: '작업 기록' 머리와 [편집] 버튼 모양의 항목(고르면 관리 대화상자를 연다. history.js가 사용 가능 여부를 맞춘다).
  const manage = new Option('', MANAGE_HISTORY);
  manage.id = 'manage-history';
  const edit = node('span', 'picker-edit');
  edit.append(icon('#i-pencil'), '편집');
  manage.append(node('span', 'picker-title', '작업 기록'), ' ', edit);
  // 선택칸 글자 상자(button > selectedcontent)는 남기고 항목만 다시 만든다.
  const trigger = select.querySelector(':scope > .select-trigger');
  select.replaceChildren(...(trigger ? [trigger] : []), manage, document.createElement('hr'), new Option('새 작업', ''));
  for (const batch of state.batches) {
    const date = new Date(batch.created * 1000).toLocaleString('ko-KR', {month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit'});
    select.add(new Option(`${date} · ${batchStatusLabel(batch)}`, batch.id));
  }
  select.value = state.batch?.id || '';
  window.HistoryUI?.update();
}

/** 실시간 연결을 닫고 비운다. state.source 가 비면 connectEvents 의 조용함 확인 타이머가 다음 번에 스스로 멈춘다. */
function closeEvents() {
  state.source?.close();
  state.source = null;
}

/**
 * 열린 작업의 SSE(/api/batches/{id}/events)를 연다. 이전 연결은 닫는다.
 *
 * 호출: openBatch(작업 열기), uploadFiles(새 작업이 만들어졌을 때)
 * 입력: 메시지마다 작업 전체 JSON. 받으면 state.batch를 통째로 바꾸고 목록·진행·버튼을 다시 그린다.
 * 검토 화면(선택 영상)을 다시 그릴지는 세 가지로 판단한다:
 *   - reviewStale: 검토 화면을 그릴 때 본 영상 상태(state.reviewedJob)와 지금 상태가 다르다
 *       → 편집 중이 아니고 곧 결과를 새로 불러올 것도 아니면 빈 화면 문구만 다시 그린다.
 *   - resultStale: 들고 있는 자막 결과(state.result)의 상태나 revision이 서버와 다르다
 *       → 편집 중이 아니면 결과를 다시 불러온다.
 *       → 편집 중이면 초안을 지키려고 불러오지 않고, 그 revision을 state.remoteRevision에 적어
 *         "다른 화면에서 저장됨" 알림을 revision마다 한 번만 띄운다(저장할 때 서버가 충돌을 확인한다).
 *   - needsCompletedResult: 영상이 방금 완료됐는데 결과가 없거나 낡았다 → 결과를 불러온다.
 *   이미 불러오는 중(state.loading)이면 새로 부르지 않는다.
 * 주의: 다른 작업으로 바꾼 뒤 늦게 온 옛 연결의 메시지는 batchId 비교로 버린다.
 *       서버 종료를 요청한 뒤에는 메시지를 무시한다.
 *       'history-deleted'(다른 화면에서 휴지통으로 이동)는 초안이 있으면 그대로 두고 알리기만 한다.
 */
function connectEvents() {
  closeEvents();
  if (!state.batch) return;
  const batchId = state.batch.id;
  const source = new EventSource(appURL(`/api/batches/${batchId}/events`));
  state.source = source;
  source.addEventListener('history-deleted', () => {
    source.close();
    refreshHistory().catch(() => {});
    if (dirty()) toast('다른 화면에서 이 기록을 휴지통으로 이동했습니다. 초안은 유지됩니다. 기록 관리에서 복원한 뒤 저장해주세요.', true);
    else openBatch('').catch(error => toast(error.message, true));
  });
  source.addEventListener('server-shutdown', () => window.ServerControl?.accepted());
  // SSE 가 조용한 동안 같은 상태를 GET 으로 받는다(SSE_QUIET_MS). 연결을 바꾸면 state.source 가 달라져 스스로 멈춘다.
  let lastMessage = Date.now(), polling = false;
  const quietPoll = setInterval(async () => {
    if (state.source !== source) return clearInterval(quietPoll);
    if (polling || source.readyState === EventSource.CLOSED || Date.now() - lastMessage < SSE_QUIET_MS) return;
    polling = true;
    try {
      const batch = await api(`/api/batches/${batchId}`);
      // 기다리는 사이 SSE 가 왔으면 그것이 더 새것이다.
      if (state.source === source && Date.now() - lastMessage >= SSE_QUIET_MS) applyBatch(batchId, batch);
    } catch {
      // 연결 문제는 SSE onerror 가 표시한다.
    } finally {
      polling = false;
    }
  }, SSE_QUIET_CHECK_MS);
  source.onmessage = event => {
    lastMessage = Date.now();
    applyBatch(batchId, JSON.parse(event.data));
  };
  source.onerror = () => {
    setConnected(false);
    // 재연결 응답이 404·5xx면 EventSource는 닫힌 채 다시 붙지 않는다. 묶음이 남아 있으면 다시 연결하고, 없으면 화면을 닫는다.
    if (source.readyState !== EventSource.CLOSED) return;
    setTimeout(async () => {
      if (state.source !== source || state.batch?.id !== batchId || window.ServerControl?.stoppingRequested()) return;
      try {
        await api(`/api/batches/${batchId}`);
        connectEvents();
      } catch (error) {
        if (error.status !== 404 && error.status !== 410) return source.onerror();
        refreshHistory().catch(() => {});
        if (!dirty()) openBatch('').catch(failure => toast(failure.message, true));
      }
    }, SSE_RETRY_MS);
  };
}

/**
 * 묶음 상태 하나(SSE 메시지 또는 SSE 가 조용할 때의 GET 응답)를 화면에 반영한다. 호출: connectEvents
 * 주의: 다른 작업으로 바꾼 뒤 늦게 온 옛 연결의 응답은 batchId 비교로 버린다. 서버 종료를 요청한 뒤에는 무시한다.
 */
function applyBatch(batchId, batch) {
  if (window.ServerControl?.stoppingRequested()) return;
  if (state.batch?.id !== batchId) return;
  const oldState = state.batch.state, oldWaiting = state.batch.waiting_turn;
  state.batch = batch;
  setConnected(true);
  renderQueue();
  renderProgress();
  updateControls();
  const selected = selectedJob();
  const reviewStale = selected && (state.reviewedJob?.id !== selected.id || state.reviewedJob?.state !== selected.state);
  const resultStale = selected && state.result && (state.result.job.state !== selected.state || state.result.job.revision !== selected.revision);
  const needsCompletedResult = selected?.state === 'completed' && (!state.result || resultStale);
  if (reviewStale && !state.editing && !needsCompletedResult) renderResult();
  window.LiveTyping?.feed(selected);   // 처리 중이면 새로 인식된 글을 미리보기 대기열에 넣는다
  if (resultStale && !state.loading) {
    if (state.editing) {
      if (state.remoteRevision !== selected.revision) {
        state.remoteRevision = selected.revision;
        toast('다른 화면에서 자막이 저장되었습니다. 현재 초안은 유지되며 저장하면 충돌을 확인합니다.', true);
      }
    } else {
      loadResult(selected.id);
    }
  } else if (needsCompletedResult && !state.loading) {
    loadResult(selected.id);
  }
  // 작업 기록 선택칸의 상태 문구(처리 중·대기 중 등)를 맞춘다.
  if (oldState !== state.batch.state || oldWaiting !== state.batch.waiting_turn) refreshHistory().catch(() => {});
  // 열려 있는 JSON·표 패널이 목차·요약 완료를 따라가게 한다(상태 키가 같으면 아무것도 받지 않는다).
  window.JsonView?.sync();
  window.QuestionView?.sync();
  window.ResultTable?.sync();
}

// ─── 작업 열기와 영상 선택 ───

/**
 * 작업 하나를 연다. id가 빈 문자열이면 새 작업(빈 화면)으로 돌아간다.
 * 호출: 기록 선택, 새 작업 버튼, init, 초기화 완료 후, 다른 화면에서 기록이 지워졌을 때
 * 출력: 화면 전체를 비운 뒤 작업·첫 영상 결과를 불러와 다시 그리고, 마지막 작업 id를 저장소에 남긴다.
 * 주의: 저장 안 한 초안이 있고 사용자가 취소하면 선택 상자를 원래 작업으로 되돌리고 멈춘다.
 *       state.version을 올려 이전 작업의 늦은 결과 응답을 버린다.
 */
async function openBatch(id) {
  if (state.busy) return;
  if (!discard()) {
    $('batch-select').value = state.batch?.id || '';
    return;
  }
  closeEvents();
  state.batch = null;
  state.result = null;
  state.selected = null;
  state.remoteRevision = null;
  state.version++;
  state.loading = false;
  state.busy = true;
  renderQueue();
  renderProgress();
  renderResult();
  updateControls();
  try {
    if (id) {
      state.batch = await api(`/api/batches/${id}`);
      setModelChoice(state.batch.model);
      state.selected = state.batch.jobs[0]?.id || null;
      window.BangulStorage.setItem('subtitle-batch', id);
      setIntervalChoice(state.batch.interval_seconds, state.batch.segmentation_mode);
      setOutputStage(batchOutputLevel(state.batch));
      connectEvents();
    } else {
      window.BangulStorage.removeItem('subtitle-batch');
      setModelChoice(null);
      setIntervalChoice(null, 'auto');
      setOutputStage(batchOutputLevel(null));
    }
    renderQueue();
    renderProgress();
    renderResult();
    if (state.selected) await loadResult(state.selected);
  } finally {
    // 선택칸을 연 작업에 맞춘다(첫 실행은 목록을 먼저 채우므로 안 하면 '새 작업'에 체크가 남는다).
    // 열지 못했으면(다른 창에서 지운 작업) '새 작업'으로 돌아간다.
    $('batch-select').value = state.batch?.id || '';
    state.busy = false;
    updateControls();
  }
}

/** 처리 현황 목록에서 영상을 골랐을 때. 초안이 있으면 먼저 확인한다. */
async function selectJob(id) {
  if (state.busy || id === state.selected) return;
  if (!discard()) return;
  state.selected = id;
  state.result = null;
  state.remoteRevision = null;
  renderQueue();
  renderProgress();
  renderResult();
  await loadResult(id);
}

/**
 * 영상 하나의 자막 결과를 불러와 검토 화면에 그린다.
 * 주의: 요청마다 state.version 번호를 받아, 응답이 왔을 때 번호나 선택 영상이 바뀌었으면 버린다
 *       (영상을 빠르게 바꿀 때 늦게 온 옛 응답이 화면을 덮지 않게).
 *       불러오면 초안을 저장본으로 되돌리고 편집 모드를 끈다.
 */
async function loadResult(id) {
  const version = ++state.version;
  state.loading = true;
  updateControls();
  try {
    const result = await api(`/api/videos/${id}/subtitles`);
    if (version !== state.version || id !== state.selected) return;
    state.result = result;
    state.remoteRevision = null;
    state.draft = new Map(result.segments.map(segment => [segment.id, segment.saved_text]));
    state.editing = false;
    state.overviewDraft = null;
    renderResult();
  } catch (error) {
    if (version === state.version) toast(error.message, true);
  } finally {
    if (version === state.version) {
      state.loading = false;
      updateControls();
    }
  }
}

// ─── 첫 실행 ───

/**
 * 설정을 받고, 마지막으로 연 작업(없으면 가장 최근 작업)을 연다. 끝나지 않은 MP4 렌더가 있으면 이어서 확인한다.
 * 호출: downloads.js 맨 끝(모든 app 조각이 로드된 뒤) 한 번.
 */
async function init() {
  try {
    state.config = await api('/api/config');
    setConnected(true);
    // 서버가 디스크의 코드보다 예전 것이면(켜 둔 채 업데이트) 새 화면 기능이 맞지 않는다. 실행기가 한가한 서버는 바꾸지만
    // 처리 중이던 서버는 그대로 두므로 여기서 알린다. code_version 이 없으면 그 기능 이전의 서버다.
    if (state.config.restart_required || !('code_version' in state.config)) {
      toast('서버가 이전 버전으로 실행 중입니다. 처리가 끝난 뒤 서버 종료 후 방울자막을 다시 실행하면 새 기능이 적용됩니다.', true);
    }
    await refreshHistory();
    let batchId = window.BangulStorage.getItem('subtitle-batch');
    if (!state.batches.some(batch => batch.id === batchId)) batchId = state.batches[0]?.id;
    await openBatch(batchId || '');
    try {
      state.render = JSON.parse(window.BangulStorage.getItem('subtitle-render'));
    } catch {
      window.BangulStorage.removeItem('subtitle-render');
    }
    if (state.render?.pending) pollRender();
  } catch (error) {
    setConnected(false);
    toast(error.message, true);
  }
}

// ─── 이벤트 연결 ───

$('batch-select').onchange = event => {
  // '작업 기록 편집'은 작업이 아니다. 선택을 지금 작업으로 되돌리고 관리 대화상자만 연다.
  if (event.target.value === MANAGE_HISTORY) {
    event.target.value = state.batch?.id || '';
    window.HistoryUI?.open();
    return;
  }
  openBatch(event.target.value).catch(error => toast(error.message, true));
};
$('new-batch').onclick = () => openBatch('').then(() => refreshHistory()).catch(error => toast(error.message, true));
/** 이전(-1)·다음(+1) 영상을 고른다. 목록 끝에서는 아무 일도 없다. */
function stepJob(step) {
  const job = state.batch.jobs[state.batch.jobs.findIndex(item => item.id === state.selected) + step];
  if (job) selectJob(job.id);
}
$('previous').onclick = () => stepJob(-1);
$('next').onclick = () => stepJob(1);
// 저장 안 한 초안이 있으면 창을 닫기 전에 브라우저가 확인을 묻게 한다.
window.addEventListener('beforeunload', event => {
  if (dirty()) {
    event.preventDefault();
    event.returnValue = '';
  }
});
// 진행 시간 표시는 SSE가 없어도 흐르게 1초마다 다시 그리고, MP4 렌더가 남아 있으면 상태를 확인한다.
setInterval(() => {
  if (window.ServerControl?.stoppingRequested()) return;
  renderProgress();
  if (state.render?.pending) pollRender();
}, TICK_MS);
