// generation-controls.js - 자막 생성 설정(모델·분할 방식)과 시작·일시중지·재시작·초기화 버튼, 화면 버튼 상태 갱신.
//
// 화면에서 맡는 부분: #models(모델 라디오 버튼)와 #model-help 도움말 카드, #interval-select·#interval-help, #output-stage(생성 범위 슬라이더),
//   #start·#start-label·#start-reason, #generation-control(일시중지/작업 중단. 중단은 서버의 작업 초기화를 부른다).
//   updateControls는 화면 전체 버튼(업로드·이전/다음·편집·다운로드 등)의 사용 가능 여부를 한곳에서 정한다.
// 부르는 API(모두 backend/app/upload_routes.py): POST /api/batches/{id}/start, /restart, /stop, /output-stage,
//   GET /api/batches/{id}/reset-plan, POST /api/batches/{id}/reset
// 다른 파일과 주고받는 것:
//   - app.js의 state·$·api·toast·node·dirty·runBusy·postAllowingRestart·clearDraft·closeEvents·openBatch·refreshHistory,
//     queue-view.js의 renderQueue·renderProgress·updateQueueControls, upload.js의 setUploadChooser,
//     downloads.js의 DOWNLOAD_FORMATS·setDownloadMenu·updateRenderLabel, transcript.js의 renderResult를 부른다.
//   - setModelChoice·setIntervalChoice·setOutputStage·batchOutputLevel은 app.js openBatch가, intervalLabel은 transcript.js가 부른다.
//   - updateControls는 거의 모든 파일이 상태를 바꾼 뒤 부르고, 안에서 window.HistoryUI·FindReplace·BatchDownloadUI·AnalysisUI에 알린다.
//   - 이 파일은 app 조각이지만 upload.js·transcript.js·downloads.js보다 먼저 로드된다. 그 파일들의 함수는
//     실행 시점(첫 init 이후)에만 부르므로 로드 순서와 무관하다.
// 전체 흐름에서의 위치: 업로드 뒤 '시작'으로 서버 Worker 처리를 시작하고, 일시중지·재시작·초기화로 처리 흐름을 바꾸는 단계.
'use strict';

// ─── 모델 선택 ───

/**
 * 작업에 기록된 모델(id 또는 저장소 이름)을 선택 모델로 정한다.
 * 모델이 없으면(새 작업) 서버 기본 모델, 서버가 모르는 모델이면 null(시작 불가)로 둔다.
 * 입력: model - 'cohere'·'turbo' 같은 id, 저장소 이름(repo_id), 또는 null('unsupported' 같은 모르는 값은 선택 없음)
 * 호출: app.js openBatch(작업을 열 때), 모델 버튼 클릭. 부수효과: state.model을 바꾼다(화면 반영은 updateControls).
 * 주의: 설정(state.config)을 받기 전에는 match가 없다. 이때 model이 없으면 'cohere', 있으면 null이 된다.
 */
function setModelChoice(model) {
  const match = state.config?.models.find(item => item.id === model || item.repo_id === model);
  state.model = match?.id || (model ? null : state.config?.default_model || 'cohere');
}

/**
 * 모델 버튼의 선택·사용 가능 여부와 설명을 고친다.
 * 입력: draft - 설정을 바꿀 수 있는 상태인가(시작 전이고 자막 파일만 있는 작업이 아님). 거짓이면 모두 끈다.
 * 호출: updateControls. 서버가 모르는 모델(#models에 있지만 config.models에 없음)의 버튼도 끈다.
 * 접근성: 라디오 그룹처럼 선택된 버튼 하나만 tabIndex 0이고, 그 버튼이 꺼져 있으면 첫 사용 가능 버튼이 받는다.
 */
function updateModelControls(draft) {
  const buttons = [...$('models').querySelectorAll('[data-model]')];
  for (const button of buttons) {
    const model = state.config?.models.find(item => item.id === button.dataset.model);
    const checked = button.dataset.model === state.model;
    button.disabled = !draft || state.busy || !model;
    button.setAttribute('aria-checked', String(checked));
    button.tabIndex = checked ? 0 : -1;
    button.title = model ? model.description + (model.available ? '' : ' · 로컬 모델 파일을 준비해주세요.') : '모델 선택을 적용하려면 서버를 다시 시작해주세요.';
  }
  if (!buttons.some(button => button.tabIndex === 0 && !button.disabled)) {
    const first = buttons.find(button => !button.disabled);
    if (first) first.tabIndex = 0;
  }
}

// ─── 생성 범위(4단계 슬라이더 #output-stage) ───

const OUTPUT_STAGES = ['subtitles', 'chapters', 'summary', 'questions']; // 1~4단계가 서버 StartBody·OutputStageBody의 output_stage 로 가는 값
const OUTPUT_STAGE_NAMES = ['자막 생성', '목차 구성', '내용 요약', '문제 생성']; // 처리 현황(#workflow-stages)의 단계 이름과 같다
const STAGE_DRAG_THRESHOLD_PX = 3; // 이보다 덜 움직인 누름은 끌기가 아니라 클릭으로 본다(경험적 값)

/**
 * 슬라이더를 level(1~4) 단계에 둔다.
 * 입력: ratio - 손잡이 위치(0~1). 끄는 중에만 주고, 생략하면 단계 자리에 맞춘다(CSS가 탄성 있게 옮긴다).
 * 주의: 끄는 중에도 data-value·aria 값은 가장 가까운 단계로 바꿔 단계 이름 강조가 손잡이를 따라간다.
 *       서버에는 보내지 않는다. 시작 전에는 start가, 일시중지 중에는 commitOutputStage가 이 값을 읽어 보낸다.
 * 호출: app.js openBatch, 슬라이더 조작(아래 즉시 실행 함수), commitOutputStage(결과 반영·되돌리기), updateControls(최소 단계 맞춤).
 */
function setOutputStage(level, ratio = (level - 1) / (OUTPUT_STAGES.length - 1)) {
  const slider = $('output-stage');
  const changed = slider.dataset.value !== String(level);
  slider.dataset.value = String(level);
  slider.style.setProperty('--stage-ratio', String(ratio));
  slider.setAttribute('aria-valuenow', String(level));
  slider.setAttribute('aria-valuetext', `${OUTPUT_STAGE_NAMES[level - 1]}까지`);
  // 시작 전 처리 현황은 슬라이더 값만큼 단계를 보이므로 단계가 바뀌면 다시 그린다.
  if (changed && (!state.batch || state.batch.state === 'draft')) renderProgress();
}

/**
 * 묶음의 영상이 모두 자막 파일(job.subtitle_source)인가. 이때는 음성 인식을 하지 않으므로
 * 모델·분할 방식이 필요 없고, 생성 범위는 목차 구성(2단계)부터 고른다.
 */
function subtitleOnlyBatch() {
  const jobs = state.batch?.jobs || [];
  return jobs.length > 0 && jobs.every(job => job.subtitle_source);
}

/** 슬라이더로 고를 수 있는 가장 낮은 단계. 자막 파일만 있는 작업은 '자막 생성'을 고를 수 없다. */
function minimumOutputLevel() {
  return subtitleOnlyBatch() ? 2 : 1;
}

/** 서버에 보낼 output_stage: 'subtitles' | 'chapters' | 'summary' | 'questions'. 슬라이더 data-value(1~4)에서 읽는다. */
function outputStage() {
  return OUTPUT_STAGES[Number($('output-stage').dataset.value) - 1];
}

/**
 * 묶음에 저장된 범위(subtitles_only·skip_summary·make_questions)를 슬라이더 단계(1~4)로 바꾼다.
 * 새 작업(묶음 없음)과 시작 전 묶음(draft)은 범위가 아직 저장되지 않았으므로 기본값 4(문제 생성까지)다.
 * 세 열은 서버 start 라우트가 output_stage로 정한다: subtitles → subtitles_only, chapters → skip_summary,
 * questions → make_questions, summary → 세 열 모두 거짓.
 * 호출: app.js openBatch, commitOutputStage. progress-status.js hiddenFromIndex도 같은 규칙으로 숨길 단계를 정한다.
 */
function batchOutputLevel(batch) {
  if (!batch || batch.state === 'draft') return 4;
  if (batch.subtitles_only) return 1;
  if (batch.make_questions) return 4;
  return batch.skip_summary ? 2 : 3;
}

/**
 * 일시중지된 작업에서 슬라이더로 고른 범위를 서버에 저장한다(POST /api/batches/{id}/output-stage).
 * 시작 전(draft)에는 저장하지 않고 시작 요청에 함께 보낸다. 고른 값이 묶음 값과 같으면 아무것도 하지 않는다.
 * 서버가 거절하면(이미 시작한 단계를 빼려는 경우 409) 알림을 띄우고 슬라이더를 묶음 값으로 되돌린다.
 * 주의: 응답이 오기 전에 다른 작업으로 옮겼으면 화면에 반영하지 않는다.
 */
async function commitOutputStage() {
  const id = state.batch?.id;
  if (!id || state.busy || state.batch.state !== 'stopped') return;
  const level = Number($('output-stage').dataset.value);
  if (level === batchOutputLevel(state.batch)) return;
  state.busy = true;
  updateControls();
  try {
    const result = await api(`/api/batches/${id}/output-stage`, {method: 'POST', body: JSON.stringify({output_stage: outputStage()})});
    if (state.batch?.id === id) {
      state.batch = result;
      renderQueue();
      renderProgress();
      renderResult();
      window.AnalysisUI?.refresh();
      window.WholeSummaryUI?.refresh();
      refreshHistory().catch(() => {});
      const name = OUTPUT_STAGE_NAMES[level - 1];
      toast(result.state === 'stopped' ? `생성 범위를 ${name}까지로 바꿨습니다. 재시작하면 바뀐 범위로 이어서 처리합니다.` : `생성 범위를 ${name}까지로 바꿨습니다. 남은 단계가 없어 작업을 마쳤습니다.`);
    }
  } catch (error) {
    toast(error.message, true);
  } finally {
    state.busy = false;
    setOutputStage(batchOutputLevel(state.batch));
    updateControls();
  }
}

/**
 * 슬라이더 조작을 연결한다: 트랙·단계 이름 클릭(그 단계로 이동), 손잡이 끌기(놓으면 가까운 단계로), 키보드.
 * 잠금(aria-disabled=true)에는 아무 조작도 받지 않는다. 잠금은 updateControls가 정한다(시작 전·일시중지 중에만 풀림).
 * 일시중지된 작업에서는 손을 떼거나 키를 누른 뒤 commitOutputStage로 바로 저장한다.
 */
(() => {
  const slider = $('output-stage');
  const track = slider.querySelector('.stage-slider-track');
  const last = OUTPUT_STAGES.length;
  const locked = () => slider.getAttribute('aria-disabled') === 'true';
  let pressX = null; // 누른 지점의 x(px). 누르고 있지 않으면 null

  /** 화면 x 좌표 → 손잡이 중심이 움직이는 구간 안의 비율(0~1). 구간 양 끝은 트랙 높이의 절반만큼 안쪽이다. */
  function ratioAt(clientX) {
    const box = track.getBoundingClientRect();
    const edge = box.height / 2;
    return Math.min(1, Math.max(0, (clientX - box.left - edge) / (box.width - edge * 2)));
  }
  // 비율(0~1) → 가장 가까운 단계(1~4). 자막 파일만 있는 작업은 2단계 아래로 내려가지 않는다.
  const nearest = ratio => Math.max(minimumOutputLevel(), Math.round(ratio * (last - 1)) + 1);

  slider.addEventListener('pointerdown', event => {
    if (locked() || event.button !== 0) return;
    event.preventDefault();
    // preventDefault로 마우스 기본 포커스가 막혀 script focus()가 되는데, Chrome은 이때 직전 입력 이력(새로고침 키·Tab 등)에 따라
    // :focus-visible을 켜기도 한다. 마우스로 받은 포커스라고 표시해 CSS가 포커스 링을 그리지 않게 하고, 키를 누르면 다시 보이게 한다.
    slider.dataset.pointerFocus = 'true';
    slider.focus();
    slider.setPointerCapture(event.pointerId);
    pressX = event.clientX;
    setOutputStage(nearest(ratioAt(event.clientX)));
  });
  slider.addEventListener('pointermove', event => {
    if (pressX === null) return;
    if (slider.dataset.dragging !== 'true' && Math.abs(event.clientX - pressX) < STAGE_DRAG_THRESHOLD_PX) return;
    slider.dataset.dragging = 'true';
    const ratio = ratioAt(event.clientX);
    setOutputStage(nearest(ratio), ratio);
  });
  // 누름이 끝났다(손 뗌·취소·포인터 캡처 잃음). 세 이벤트가 겹쳐 와도 pressX로 한 번만 처리한다.
  function release() {
    if (pressX === null) return;
    pressX = null;
    delete slider.dataset.dragging;
    setOutputStage(Number(slider.dataset.value));
    commitOutputStage();
  }
  slider.addEventListener('pointerup', release);
  slider.addEventListener('pointercancel', release);
  slider.addEventListener('lostpointercapture', release);
  slider.addEventListener('blur', () => delete slider.dataset.pointerFocus);
  slider.addEventListener('keydown', event => {
    delete slider.dataset.pointerFocus;
    if (locked()) return;
    const level = Number(slider.dataset.value);
    // 방향키는 한 단계씩, Home·End는 양 끝으로. 그 밖의 키는 기본 동작(Tab 등)을 그대로 둔다.
    const target = {ArrowLeft: level - 1, ArrowDown: level - 1, ArrowRight: level + 1, ArrowUp: level + 1, Home: 1, End: last}[event.key];
    if (target === undefined) return;
    event.preventDefault();
    setOutputStage(Math.min(last, Math.max(minimumOutputLevel(), target)));
    commitOutputStage();
  });
})();

// ─── 자막 분할 방식 ───

const INTERVAL_MIN_SECONDS = 1;   // 시간 단위 분할 목표의 허용 범위(서버 api_models.py StartBody.interval_seconds ge=1·le=60과 같은 범위)
const INTERVAL_MAX_SECONDS = 60;

/**
 * 분할 선택값(#interval-select)의 목표 초. 자동·적응형이면 null, 범위를 벗어나면 NaN(시작 불가).
 * 호출: intervalMode, updateIntervalHelp, updateControls, start. NaN은 Number.isNaN으로 가려 시작 버튼을 끈다.
 */
function intervalValue() {
  if (['auto', 'adaptive'].includes($('interval-select').value)) return null;
  const value = Number($('interval-select').value);
  return Number.isFinite(value) && value >= INTERVAL_MIN_SECONDS && value <= INTERVAL_MAX_SECONDS ? value : NaN;
}

/** 서버에 보낼 segmentation_mode: 'adaptive' | 'auto' | 'time'. 숫자 선택(범위 밖 NaN 포함)은 'time'이다. */
function intervalMode() {
  const selected = $('interval-select').value;
  if (selected === 'adaptive') return selected;
  return intervalValue() === null ? 'auto' : 'time';
}

/**
 * 분할 방식의 짧은 이름(시작 안내 startReason, transcript.js 원본 비교 기준 문구에 쓴다).
 * 입력: value - 목표 초 또는 null, mode - 'adaptive' | 'auto' | 'time'
 * 주의: tests/test_frontend_values.cjs가 이 함수만 잘라 Node에서 실행한다.
 *       본문에 문자열·정규식·주석으로 중괄호를 넣지 말고, 다른 전역을 쓰지 않는다.
 */
function intervalLabel(value, mode) {
  if (mode === 'adaptive') return '가독성 최적화';
  if (value == null) return '자동';
  return `${value}초 목표`;
}

/**
 * 열린 작업의 분할 설정을 선택 상자에 반영한다.
 * 지금 목록에 없는 과거 설정(목록에 없는 초)은 '과거 작업 설정' 항목을 임시로 붙여 보인다.
 * 그 임시 항목(data-legacy)은 다음 호출 때 지운다.
 * 입력: value - 묶음의 interval_seconds(초 또는 null), mode - 묶음의 segmentation_mode
 * 호출: app.js openBatch(작업 열기·새 작업)
 */
function setIntervalChoice(value, mode) {
  for (const option of [...$('interval-select').options]) {
    if (option.dataset.legacy) option.remove();
  }
  let preset;
  if (mode === 'adaptive') preset = mode;
  else preset = value == null ? 'auto' : String(value);
  const exists = [...$('interval-select').options].some(item => item.value === preset);
  if (!exists) {
    const option = new Option(`${value}초 · 과거 작업 설정`, preset);
    option.dataset.legacy = 'true';
    $('interval-select').add(option);
  }
  $('interval-select').value = preset;
  updateIntervalHelp();
}

/** 선택한 분할 방식의 설명 문구(#interval-help). 입력은 intervalValue·intervalMode의 결과다. */
function intervalHelpText(value, mode) {
  if (mode === 'adaptive') return '연속된 짧은 자막과 긴 자막을 문장·구절 단위로 정리합니다. 대화·긴 공백을 구분하며 확인이 필요한 구간은 표시합니다.';
  if (Number.isNaN(value)) return '분할 방식을 선택해주세요.';
  if (value === null) return '모델의 인식 구간을 바탕으로 과도하게 짧거나 긴 자막을 원문과 시각을 유지하며 정리합니다.';
  return `약 ${value}초로 단어를 묶습니다. 단어·무음 경계에 따라 길이가 달라질 수 있습니다.`;
}

// 분할 설명 문구를 지금 선택에 맞춘다. 호출: setIntervalChoice, updateControls.
function updateIntervalHelp() {
  $('interval-help').textContent = intervalHelpText(intervalValue(), intervalMode());
}

// ─── 버튼 상태 계산 ───

/**
 * 화면 버튼을 켜고 끌 때 쓰는 판단값을 state에서 계산한다(DOM을 읽지 않는 순수 계산).
 * 출력:
 *   resetting     - 작업 초기화 중이거나 초기화가 실패해 재시도가 필요하다
 *   active        - 작업이 돌고 있다(처리 중·일시중지 처리 중·초기화 중) → 이 작업은 다시 시작할 수 없다(다른 작업은 뒤에 줄을 선다)
 *   draft         - 아직 시작하지 않은 작업(또는 작업 없음) → 영상 등록·설정 변경이 가능하다
 *   selectedModel - 선택 모델의 서버 정보(없으면 undefined)
 *   available     - 선택 모델의 로컬 파일이 준비되어 있다
 *   ready         - 선택 영상의 자막이 완료되어 편집·비교·다운로드를 할 수 있다
 *   blocked       - 요청 중·불러오는 중·초기화 중이라 검토 화면 버튼을 잠시 막는다
 * 주의: tests/test_frontend_values.cjs가 이 함수만 잘라 Node에서 실행한다(fixtures/frontend_values_baseline.json).
 *       인자 `state`만 읽고, 본문에 문자열·정규식·주석으로 중괄호를 넣지 않는다.
 */
function controlState(state) {
  const resetting = ['resetting', 'reset_failed'].includes(state.batch?.state);
  const active = ['running', 'stop_requested', 'resetting'].includes(state.batch?.state);
  const draft = !state.batch || state.batch.state === 'draft';
  const selectedModel = state.config?.models.find(model => model.id === state.model);
  const available = selectedModel?.available;
  const ready = state.result?.job.state === 'completed' && !state.loading && !resetting;
  const blocked = state.busy || state.loading || resetting;
  return {resetting, active, draft, selectedModel, available, ready, blocked};
}

/**
 * 시작 버튼 아래 안내(#start-reason) 문구. 시작할 수 없는 이유를 먼저 찾은 순서대로 하나만 보인다:
 * 작업 스레드 오류 → 작업 진행 중 → 이미 시작한 작업 → (자막 파일만 있는 작업이면 그 안내로 끝) → 모델 없음
 * → 모델 파일 없음 → 분할 값 오류 → 영상 없음 → (모두 통과하면) 처리 요약.
 * 입력: workerError - 저장소·작업 스레드 오류 문구 또는 null, flags - controlState 결과, interval - intervalValue 결과
 * 호출: updateControls. 일시중지·초기화 상태의 문구는 updateGenerationControls가 이 문구를 덮어쓴다.
 */
function startReason(workerError, flags, interval) {
  const {active, draft, selectedModel, available} = flags;
  if (workerError) return workerError;
  // 다른 작업은 + 새 작업에서 지금 시작해도 된다. 서버가 이 작업 뒤에 줄을 세운다(waiting_turn).
  if (active) return state.batch?.waiting_turn ? '앞 작업이 끝나면 자동으로 시작합니다.' : '처리 중입니다. 새 작업을 만들어 시작하면 이 작업 뒤에 이어서 처리합니다.';
  // 이미 시작한 작업은 안내 문구 없이 둔다(사용자 지시로 '새 작업을 만들어주세요' 안내 삭제).
  if (!draft) return '';
  if (subtitleOnlyBatch()) return `${state.batch.jobs.length}개 · 자막 파일 · 음성 인식 없이 목차 구성부터 처리합니다.`;
  if (!selectedModel) return '모델을 선택해주세요.';
  if (!available) return `${selectedModel.label} 모델의 로컬 파일이 없습니다. download_models.bat으로 준비해주세요.`;
  if (Number.isNaN(interval)) return '자막 구간 단위를 1~60초로 입력해주세요.';
  if (!state.batch?.jobs.length) return '동영상을 먼저 등록해주세요.';
  return `${state.batch.jobs.length}개 · ${selectedModel.label} · ${intervalLabel(interval,intervalMode())} · 이름순으로 한 번에 하나씩 처리합니다.`;
}

/**
 * 화면 전체 버튼의 사용 가능 여부와 안내 문구를 지금 state에 맞춘다.
 * 호출: 상태를 바꾼 거의 모든 곳(요청 시작·끝, SSE 메시지, 입력, 결과 그리기). 여러 번 불러도 안전하다.
 * 출력: 업로드·기록·모델·분할·시작·이전/다음·편집/비교/저장/취소·다운로드·MP4 버튼, 다운로드 기준 문구,
 *       열린 메뉴 닫기. 마지막에 기록·일괄 다운로드·목차 모듈에 갱신을 알린다.
 * 주의: 서버 요청을 보내지 않는 동기 함수다. DOM만 고치므로 SSE 메시지마다(1초) 불려도 된다.
 *       index.html에 여기서 찾는 id(#start·#edit·#download-* 등)가 모두 있어야 한다(없으면 예외로 화면 갱신이 멈춘다).
 */
function updateControls() {
  const flags = controlState(state);
  const {draft, available, ready, blocked} = flags;
  const uploadLocked = !draft || state.busy;
  for (const id of ['pick-video', 'pick-folder']) $(id).disabled = uploadLocked;
  $('drop-zone').setAttribute('aria-disabled', String(uploadLocked));
  if (uploadLocked) setUploadChooser(false);
  $('batch-select').disabled = state.busy;
  $('new-batch').disabled = state.busy;
  window.HistoryUI?.update();
  updateQueueControls();
  // 자막 파일만 있는 작업은 음성 인식을 하지 않으므로 모델·분할 방식을 끄고, 모델 파일이 없어도 시작한다.
  const subtitleOnly = subtitleOnlyBatch();
  updateModelControls(draft && !subtitleOnly);
  $('interval-select').disabled = !draft || state.busy || subtitleOnly;
  $('interval-select').title = subtitleOnly ? '자막 파일은 음성 인식을 하지 않습니다.' : '';
  if (draft && Number($('output-stage').dataset.value) < minimumOutputLevel()) setOutputStage(minimumOutputLevel());
  // 생성 범위는 시작 전과 일시중지 중에만 바꾼다. 처리 중·일시중지 요청 중·완료 묶음은 잠근다.
  const paused = state.batch?.state === 'stopped';
  const stageLocked = !(draft || paused) || state.busy;
  $('output-stage').setAttribute('aria-disabled', String(stageLocked));
  $('output-stage').tabIndex = stageLocked ? -1 : 0;
  $('output-stage').title = ['running', 'stop_requested'].includes(state.batch?.state) ? '일시중지하면 생성 범위를 바꿀 수 있습니다.' : '';
  const interval = intervalValue();
  updateIntervalHelp();

  // ── 시작 버튼: 작업 스레드·저장소 오류가 있으면 시작하지 못한다 ──
  // worker는 Worker.health() 결과다. 묶음 응답(progress_snapshot)에 있으면 그것을, 없으면 /api/config 값을 쓴다.
  const worker = state.batch?.worker || state.config?.worker;
  let workerError = state.batch?.storage_error;
  if (!workerError) workerError = worker && !worker.accepting ? (worker.error || '작업 스레드가 중단되었습니다. 서버 상태를 확인해주세요.') : null;
  $('start').disabled = Boolean(workerError) || state.busy || !draft || !state.batch?.jobs.length || !(available || subtitleOnly) || Number.isNaN(interval);
  $('start-reason').textContent = startReason(workerError, flags, interval);
  updateGenerationControls(workerError);

  // ── 검토 화면 버튼 ──
  const index = state.batch?.jobs.findIndex(job => job.id === state.selected) ?? -1;
  $('previous').disabled = blocked || index <= 0;
  $('next').disabled = blocked || index < 0 || index >= state.batch.jobs.length - 1;
  $('edit').hidden = state.editing;
  $('compare').hidden = state.editing;
  $('save').hidden = !state.editing;
  $('cancel').hidden = !state.editing;
  $('edit').disabled = !ready || blocked;
  $('compare').disabled = !ready || blocked;
  $('save').disabled = !dirty() || state.busy;
  $('cancel').disabled = state.busy;
  window.FindReplace?.sync();   // 찾아 바꾸기 버튼·막대(수정 모드가 끝나면 닫는다)

  // ── 다운로드 ──
  $('download-toggle').disabled = !ready || blocked;
  // 음성 파일·자막 파일은 화면이 없어 MP4를 만들지 않는다(서버 store.create_render 도 409로 막는다).
  const audioOnly = Boolean(state.batch?.jobs[index]?.audio_only);
  const subtitleSource = Boolean(state.batch?.jobs[index]?.subtitle_source);
  $('download-mp4').disabled = !state.config?.ffmpeg.available || audioOnly || subtitleSource || state.render?.pending || state.editing;
  if (state.config) {
    $('ffmpeg-help').textContent = subtitleSource ? '자막 파일은 영상이 없어 자막 입힌 MP4를 만들 수 없습니다.'
      : audioOnly ? '음성 파일은 화면이 없어 자막 입힌 MP4를 만들 수 없습니다.'
      : state.config.ffmpeg.available ? '마지막 저장본을 영상에 삽입합니다.' : state.config.ffmpeg.reason;
  }
  $('download-version').textContent = dirty() ? '미저장 변경은 제외 · 마지막 저장본 다운로드' : '모든 형식은 마지막 저장본 기준';
  for (const format of DOWNLOAD_FORMATS) $('download-' + format).disabled = !ready || blocked;
  $('smi-encoding').disabled = !ready || blocked;
  if (!ready || blocked) setDownloadMenu(false);
  updateRenderLabel();
  window.BatchDownloadUI?.update();
  window.AnalysisUI?.sync();
}

// ─── 시작·일시중지·재시작·초기화 ───

/**
 * 시작 버튼 글자. 처리 단계(자막·목차·요약 등)와 관계없이 '시작'이고, 일시중지된 작업에서만 '재시작'이다(사용자 지시).
 * 처리 중·정리 중 같은 진행 표시는 처리 현황이 맡는다.
 */
function startLabel(status) {
  return status === 'stopped' ? '재시작' : '시작';
}

/**
 * 일시중지/작업 초기화 버튼(#generation-control)과, 일시중지 계열 상태의 시작 버튼을 고친다.
 * 상태 흐름: running →(일시중지)→ stop_requested → stopped →(재시작)→ running
 *            stopped·reset_failed →(작업 초기화)→ resetting → 새 작업 화면
 * 주의: 서버 capabilities의 checkpoint_control·batch_reset이 1이 아니면(이전 서버) 버튼을 끈다.
 *       updateControls가 정한 시작 버튼 상태·안내를 이 상태들에서만 덮어쓴다.
 */
function updateGenerationControls(workerError) {
  const status = state.batch?.state;
  const supported = state.config?.capabilities?.checkpoint_control === 1;
  $('start-label').textContent = startLabel(status);
  const reset = status === 'stopped' || status === 'reset_failed';
  let controlLabel = '일시중지';
  if (status === 'stop_requested') controlLabel = '일시중지 중';
  else if (status === 'resetting') controlLabel = '중단 중';
  else if (reset) controlLabel = '작업 중단';
  $('generation-control-label').textContent = controlLabel;
  $('generation-control-icon').setAttribute('href', reset ? '#i-stop-circle' : '#i-pause-circle');
  $('generation-control').disabled = state.busy || !supported || !(status === 'running' || reset) || Boolean(reset && state.config?.capabilities?.batch_reset !== 1);
  if (status === 'stopped') $('start').disabled = state.busy || !supported || Boolean(workerError);
  if (status === 'stop_requested' || status === 'resetting' || status === 'reset_failed') $('start').disabled = true;
  if (status === 'stop_requested') $('start-reason').textContent = state.batch.stop_notice || '현재 처리 단계를 정리한 뒤 일시중지합니다.';
  if (status === 'stopped') $('start-reason').textContent = workerError || state.batch.restart_notice || '확정된 체크포인트부터 재개합니다.';
  if (status === 'reset_failed') $('start-reason').textContent = '작업 중단이 완료되지 않았습니다. 디스크·권한을 확인한 뒤 작업 중단을 다시 눌러주세요.';
  // 강조는 위에서 정한 사용 가능 여부를 따르고, 작업 초기화는 보조 버튼으로 둔다.
  $('generation-control').classList.toggle('primary', status === 'running' && !$('generation-control').disabled);
}

/**
 * 시작 버튼. 일시중지된 작업이면 재시작으로 넘긴다.
 * 입력: 선택 모델, 분할 목표 초·방식, 생성 범위 → POST /api/batches/{id}/start (본문 StartBody)
 * 출력: 받은 작업으로 목록·진행·검토 화면을 다시 그린다. 이후 진행은 SSE로 들어온다.
 * 호출: #start 버튼. 시작 가능 여부는 updateControls가 버튼을 끄는 것으로 먼저 거른다.
 */
async function start() {
  if (state.busy) return;
  if (state.batch?.state === 'stopped') return restartGeneration();
  const interval = intervalValue();
  if (Number.isNaN(interval)) {
    toast('자막 구간 단위를 1~60초로 입력해주세요.', true);
    return;
  }
  await runBusy(async () => {
    const body = {model: state.model, interval_seconds: interval, segmentation_mode: intervalMode(), output_stage: outputStage()};
    state.batch = await api(`/api/batches/${state.batch.id}/start`, {method: 'POST', body: JSON.stringify(body)});
    renderQueue();
    renderProgress();
    renderResult();
    // SSE 는 상태가 바뀔 때만 기록 목록을 고치므로, 시작 응답으로 바뀐 상태(처리 중·대기 중)를 여기서 맞춘다.
    refreshHistory().catch(() => {});
    toast(state.batch.waiting_turn ? '앞 작업이 끝나면 바로 시작합니다. 그동안 영상은 대기로 표시됩니다.' : '시작했습니다. 진행 상황은 처리 현황에서 확인할 수 있습니다.');
  });
}

/**
 * 일시중지된 작업을 마지막 확정 체크포인트부터 다시 생성한다.
 * 서버가 체크포인트를 쓸 수 없어 "처음부터"라고 답하면 사용자에게 물은 뒤 해당 영상만 처음부터 다시 요청한다.
 * 호출: start(일시중지된 작업에서 시작 버튼을 누르면 이쪽으로 넘어온다). 서버: POST /api/batches/{id}/restart
 * 주의: 응답이 오기 전에 다른 작업으로 옮겼으면 화면에 반영하지 않는다.
 */
async function restartGeneration() {
  const id = state.batch?.id;
  if (!id || state.busy) return;
  await runBusy(async () => {
    const result = await postAllowingRestart(`/api/batches/${id}/restart`, '{}', '완료 영상은 보존합니다. 해당 영상만 처음부터 다시 추론할까요?');
    if (state.batch?.id === id) {
      state.batch = result;
      renderQueue();
      renderProgress();
      refreshHistory().catch(() => {});
      toast(result.waiting_turn ? '앞 작업이 끝나면 멈춘 곳부터 이어서 시작합니다.' : '멈춘 곳부터 다시 시작했습니다.');
    }
  });
}

/** 일시중지 결과 알림 문구. result는 POST /api/batches/{id}/stop 응답(묶음)이다. */
function stopResultText(result) {
  if (result.state === 'stop_requested') return '방울이가 지금 단계만 마무리하고 쉴게요.';
  if (result.state === 'stopped') return '일시중지되어 방울이가 쉬고 있어요.';
  return '현재 작업은 이미 종료되었습니다.';
}

/**
 * 일시중지/작업 초기화 버튼.
 *   - 처리 중이면 일시중지를 요청한다.
 *   - 일시중지·초기화 실패 상태면 서버의 초기화 계획(대상 영상·경고)을 보여 확인을 받은 뒤 초기화한다.
 *     초기화가 끝나면 SSE를 닫고 새 작업 화면으로 돌아간다.
 * 호출: #generation-control 버튼. 서버: POST .../stop, GET .../reset-plan → POST .../reset(본문 plan_key·confirm)
 * 주의: reset 은 계획을 본 뒤 상태가 바뀌었으면 plan_key 불일치로 거절된다(reset_jobs.py). 그 문구는 오류 알림으로 보인다.
 *       reset_complete 가 거짓이면(정리가 끝나지 않음) 화면을 그대로 두고, 묶음 상태(reset_failed 등)는 SSE가 알린다.
 */
async function controlGeneration() {
  const id = state.batch?.id;
  const status = state.batch?.state;
  if (!id || state.busy) return;
  state.busy = true;
  updateControls();
  try {
    if (status === 'running') {
      const result = await api(`/api/batches/${id}/stop`, {method: 'POST'});
      if (state.batch?.id === id) {
        state.batch = result;
        renderQueue();
        renderProgress();
        toast(stopResultText(result));
      }
    } else if (status === 'stopped' || status === 'reset_failed') {
      const plan = await api(`/api/batches/${id}/reset-plan`);
      // 초기화가 끝난 뒤에 초안을 물으면 취소해도 되돌릴 수 없다. 지우기 전에 함께 묻는다.
      const unsaved = dirty() ? '\n\n저장되지 않은 변경사항도 함께 사라집니다.' : '';
      if (!confirm(plan.warning + unsaved + '\n\n대상 영상:\n' + plan.names.join('\n'))) return;
      const result = await api(`/api/batches/${id}/reset`, {method: 'POST', body: JSON.stringify({plan_key: plan.plan_key, confirm: true})});
      if (result.reset_complete) {
        closeEvents();
        // 위에서 이미 확인받았으므로 openBatch가 다시 묻지 않게 초안을 비운다.
        clearDraft();
        state.busy = false;  // openBatch는 busy이면 아무것도 하지 않으므로 먼저 푼다
        await openBatch('');
        await refreshHistory();
        toast('작업을 중단했습니다.');
      }
    }
  } catch (error) {
    toast(error.message, true);
  } finally {
    state.busy = false;
    updateControls();
  }
}

// ─── 이벤트 연결 ───

$('generation-control').onclick = controlGeneration;
$('start').onclick = start;
$('interval-select').onchange = updateControls;
for (const button of $('models').querySelectorAll('[data-model]')) {
  button.onclick = () => {
    setModelChoice(button.dataset.model);
    updateControls();
  };
}

const MODEL_KEYS = ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End'];  // 모델 버튼 그룹이 받는 이동 키

// 모델 버튼 그룹의 방향키 이동(라디오 그룹 방식: 옮기면 바로 선택된다). 꺼진 버튼은 건너뛴다.
$('models').onkeydown = event => {
  if (!MODEL_KEYS.includes(event.key)) return;
  const buttons = [...$('models').querySelectorAll('[data-model]')].filter(button => !button.disabled);
  const index = buttons.indexOf(document.activeElement);
  if (index < 0 || !buttons.length) return;
  event.preventDefault();
  let target;
  if (event.key === 'Home') target = 0;
  else if (event.key === 'End') target = buttons.length - 1;
  else target = (index + (['ArrowLeft', 'ArrowUp'].includes(event.key) ? -1 : 1) + buttons.length) % buttons.length;
  const next = buttons[target];
  next.click();
  next.focus();
};

// ─── 모델 도움말 카드 ───

/**
 * 모델 안내(#model-hint)에 마우스·포커스를 올리면 도움말 카드(#model-help)를 화면 안쪽에 띄운다.
 * 카드는 설정 영역의 스크롤 상자 밖에 고정 위치로 그려 잘리지 않게 한다.
 *
 * 위치 지정 방식: CSP(style-src)는 서버가 준 nonce가 붙은 <style>만 허용한다.
 *   그래서 index.html의 meta[name=wave-style-nonce] 값을 붙인 <style>을 하나 만들고,
 *   그 첫 규칙(#model-help)의 left·top만 바꿔 카드를 옮긴다. 시트를 얻지 못하면 위치 조정을 하지 않는다.
 * 배치: 안내 아래(간격 8px)에 두고, 아래 공간이 모자라면 위로 올린다. 화면 가장자리에서 12px 안쪽으로 맞춘다.
 * 닫기: 안내와 카드 밖으로 나가고 80ms 뒤, Esc, 스크롤, 창 크기 변경, 창 포커스 잃음.
 */
(() => {
  const trigger = $('model-hint');
  const tooltip = $('model-help');
  const positionStyle = node('style');
  positionStyle.nonce = document.querySelector('meta[name=wave-style-nonce]')?.content || '';
  positionStyle.textContent = '#model-help { left: 12px; top: 12px; }';
  document.head.append(positionStyle);
  const position = positionStyle.sheet?.cssRules[0]?.style;
  if (!position) return;
  const MARGIN = 12;       // 화면 가장자리와의 최소 거리(px)
  const GAP = 8;           // 안내와 카드 사이 간격(px)
  const HIDE_DELAY_MS = 80;  // 안내에서 카드로 마우스를 옮기는 동안 닫히지 않게 기다리는 시간
  let hideTimer;
  function close() {
    clearTimeout(hideTimer);
    tooltip.classList.remove('is-visible');
  }
  function show() {
    clearTimeout(hideTimer);
    const rect = trigger.getBoundingClientRect();
    const width = tooltip.offsetWidth;
    const height = tooltip.offsetHeight;
    const viewport = document.documentElement;
    const left = Math.max(MARGIN, Math.min(rect.left - 8, viewport.clientWidth - width - MARGIN));
    const below = rect.bottom + GAP;
    const top = below + height <= viewport.clientHeight - MARGIN ? below : rect.top - height - GAP;
    position.left = `${Math.round(left)}px`;
    position.top = `${Math.round(Math.max(MARGIN,Math.min(top,viewport.clientHeight-height-MARGIN)))}px`;
    tooltip.classList.add('is-visible');
  }
  function leave() {
    clearTimeout(hideTimer);
    hideTimer = setTimeout(() => {
      if (!trigger.matches(':hover, :focus') && !tooltip.matches(':hover')) close();
    }, HIDE_DELAY_MS);
  }
  trigger.addEventListener('mouseenter', show);
  trigger.addEventListener('focus', show);
  trigger.addEventListener('mouseleave', leave);
  trigger.addEventListener('blur', leave);
  tooltip.addEventListener('mouseenter', () => clearTimeout(hideTimer));
  tooltip.addEventListener('mouseleave', leave);
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape') close();
  });
  document.addEventListener('scroll', close, true);
  window.addEventListener('resize', close);
  window.addEventListener('blur', close);
})();
