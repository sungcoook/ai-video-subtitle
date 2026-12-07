// transcript.js - 오른쪽 검토 화면: 자막 목록 그리기, 문구 편집과 저장, 원본 비교·인식 원본 대화상자.
//
// 화면에서 맡는 부분: #file-name·#file-position·#segment-count, #subtitle-body/#subtitle-rows(자막 행 또는 빈 화면 안내),
//   #edit·#save·#cancel·#compare 버튼, #compare-dialog(원본 비교), #recognition-dialog(인식 원본).
// 부르는 API: PUT /api/videos/{id}/subtitles (video_routes.py, 저장. revision으로 다른 화면 저장과의 충돌을 서버가 확인한다)
//   PUT /api/videos/{id}/overview (analysis_routes.py, 목차·전체 요약 초안 저장)
// 다른 파일과 주고받는 것:
//   - app.js의 state·$·api·appURL·node·toast·timecode·dirty·subtitleDirty·overviewDirty·overviewPayload·draftText·
//     draftChanges·editPayload·selectedJob, generation-controls.js의 updateControls·intervalLabel.
//   - 행마다 ReviewPlayer.jumpButton(영상 위치로 이동), 편집 입력은 window.KoreanReview.attach(맞춤법 검토),
//     구간 나누기·합치기는 window.SegmentEditor가 덧붙인다. 처리 중 빈 화면에는 window.LiveTyping.panel을 붙인다.
//     그린 뒤 AnalysisUI·JsonView·QuestionView·ResultTable·KoreanReview·DictionaryLearning·SegmentEditor·FindReplace·
//     SubtitleInputSize에 알린다. 깨진 문자 판정은 window.SubtitleQuality(quality-analysis.js)를 쓴다.
//   - renderResult는 app.js(작업 열기·영상 선택·결과 도착·SSE), generation-controls.js(시작·생성 범위 변경),
//     segment-editor.js가 부르고, 테스트도 직접 부른다.
//   - inlineDiff는 segment-editor.js도 부른다. segmentRows는 analysis.js·video-review.js·segment-editor.js·find-replace.js가 부른다.
// 전체 흐름에서의 위치: 서버 처리가 끝난 영상의 자막을 사람이 검토·수정해 다시 서버에 저장하는 단계.
'use strict';

// ─── 자막 목록 그리기 ───

// 히브리·아랍·키릴 문자가 2자 이상 이어지면 "다른 문자 체계" 징후로 본다.
// quality-analysis.js의 suspicious()와 같은 패턴이지만, 여기서는 겹치는 인식 원본에 "같은 종류"의 징후가 있는지만 본다
// (원본에 U+FFFD와 이 문자가 함께 있으면 suspicious()와 판정이 갈리므로 그 함수로 대신하지 않는다).
const OTHER_SCRIPT_PATTERN = /[\u0590-\u05ff\u0600-\u06ff\u0400-\u04ff]{2}/u;
const MAX_CAPTION_LENGTH = 10000;  // 편집 입력 한 칸의 최대 글자 수(textarea maxLength). 서버 api_models.py Change.text max_length=10000과 같다

/**
 * 읽기 화면용 자막 문구 요소. 줄 앞 공백은 숨긴 span으로 감싸 보이지 않게만 하고,
 * DOM 글자(textContent)는 원문과 똑같이 유지한다(복사·검사 결과가 원문과 같도록).
 */
function reviewCaptionText(value) {
  const content = node('div', 'segment-text');
  let cursor = 0;
  // \uc815\uaddc\uc2dd: \uac01 \uc904(m \ud50c\ub798\uadf8) \ub9e8 \uc55e\uc758 \uc904\ubc14\uafc8\uc774 \uc544\ub2cc \uacf5\ubc31 \ubb38\uc790 \ubb36\uc74c. \uadf8 \uc55e\uae4c\uc9c0\ub294 \uae00\uc790 \ub178\ub4dc, \uacf5\ubc31\uc740 \uc228\uae34 span\uc73c\ub85c \ub123\ub294\ub2e4.
  for (const match of value.matchAll(/^[^\S\r\n\u2028\u2029]+/gm)) {
    content.append(document.createTextNode(value.slice(cursor, match.index)));
    const space = node('span', 'review-leading-space', match[0]);
    space.hidden = true;
    space.setAttribute('aria-hidden', 'true');
    content.append(space);
    cursor = match.index + match[0].length;
  }
  content.append(document.createTextNode(value.slice(cursor)));
  return content;
}

/**
 * 결과가 없을 때 보일 빈 화면 제목·설명. 일시중지 계열 상태가 영상 상태 문구보다 우선한다.
 * 제목과 설명 모두 끝에 마침표를 두지 않는다(사용자 지시). 두 문장은 줄바꿈(\n)으로 나눈다.
 * 입력: job - 선택 영상(없으면 undefined). 출력: 제목(title)과 설명(text) 두 문자열. 영상 오류(job.error)가 있으면 설명으로 쓴다.
 */
function emptyStateText(job) {
  let title = '아직 검토할 자막이 없어요';
  let text = '왼쪽에서 영상을 등록하고 시작 버튼을 눌러주세요\n처리가 끝난 영상부터 바로 검토할 수 있습니다';
  // 완료 영상의 자막을 아직 받지 못했으면 '자막 없음'이 아니라 불러오는 중이다(예전에는 긴 영상을 열 때마다 무음 안내가 보였다).
  const loading = job?.state === 'completed' && state.result?.job.id !== job.id;
  if (job) {
    if (loading) title = '자막을 불러오고 있습니다';
    else if (job.state === 'completed') title = '인식된 자막이 없습니다';
    else if (job.state === 'failed') title = '영상 처리에 실패했습니다';
    else if (job.state === 'processing') title = '방울이가 영상을 보면서 열심히 작업하고 있어요';
    else title = '처리 순서를 기다리고 있습니다';
    let detail = '시작 버튼을 누르면 이름순으로 처리합니다';
    if (loading) detail = '영상이 길수록 조금 더 걸립니다';
    else if (job.state === 'completed') detail = '무음이거나 인식 가능한 음성이 없는 영상일 수 있습니다';
    else if (job.state === 'processing') detail = '진행 상황은 왼쪽 처리 현황에서 확인할 수 있습니다';
    text = job.error || detail;
  }
  // 일시중지 문구는 어느 처리 단계에서 멈췄든 같다. 제목은 방울이 말투(해요체), 아래 설명은 합니다체로 쓴다.
  if (job?.state === 'stop_requested') {
    title = '방울이가 하던 일을 정리하고 있어요';
    text = '현재 단계를 마무리한 뒤 일시중지합니다';
  }
  if (job?.state === 'stopped') {
    title = '일시중지되어 방울이가 쉬고 있어요';
    text = '재시작을 누르면 마무리한 부분부터 이어서 처리합니다';
  }
  return {title, text};
}

/**
 * 빈 화면 방울이 그림. 처리 중이면 타이핑 애니메이션, 일시중지 계열이면 쉬는 모습, 그 밖에는 그리지 않는다.
 * 처리 중 그림은 <picture> 안의 WebP다. 동작 줄이기 설정에서도 움직인다(사용자 결정, 2026-11-11).
 * 그림 주소의 ?v= 값은 그림을 바꿨을 때 브라우저 캐시를 피하려는 판 표시다. 그림 파일을 바꾸면 함께 바꾼다.
 */
function emptyStateMascot(job) {
  if (job?.state === 'processing') {
    const still = appURL('/assets/images/bangwooli-typing-still.png?v=aedbd20ff838');
    const picture = node('picture', 'processing-mascot');
    const image = node('img');
    picture.append(image);
    // WebP를 불러오거나 디코딩하지 못하면 정지 PNG로 한 번만 바꾼다(once라 PNG까지 실패해도 다시 바꾸지 않는다).
    image.addEventListener('error', () => { image.src = still; }, {once: true});
    image.src = appURL('/assets/images/bangwooli-typing.webp?v=64d87014b127');
    image.alt = '노트북으로 일하는 방울이';
    image.width = 180;
    image.height = 180;
    return picture;
  }
  if (job?.state !== 'stop_requested' && job?.state !== 'stopped') return null;
  const image = node('img', 'processing-mascot');
  image.src = appURL('/assets/images/bangwooli_resting.png?v=20261031');
  image.alt = '노트북과 커피로 쉬고 있는 방울이';
  image.width = 180;
  image.height = 180;
  return image;
}

/**
 * 저장 자막에 깨진 문자 징후가 있으면 '문자 확인 필요' 표시를 만든다(없으면 null).
 * 같은 시간대의 인식 원본에도 같은 종류의 징후(U+FFFD 또는 다른 문자 체계)가 있는지 함께 알려,
 * 인식 단계에서 생긴 것인지 편집에서 생긴 것인지 가늠하게 한다.
 * 호출: renderResult(읽기 화면 행마다). quality-analysis.js가 로드되지 않았으면 표시하지 않는다.
 */
function garbledWarning(segment) {
  const issue = window.SubtitleQuality?.suspicious(segment.saved_text);
  if (!issue) return null;
  const replacement = segment.saved_text.includes('\uFFFD');
  const overlaps = original => original.start < segment.end && original.end > segment.start;
  const sameKind = original => replacement ? original.text.includes('\uFFFD') : OTHER_SCRIPT_PATTERN.test(original.text);
  const matches = (state.result.recognition_original || []).some(original => overlaps(original) && sameKind(original));
  const note = node('p', 'segment-warning', '문자 확인 필요');
  note.title = issue + ' ' + (matches ? '겹치는 인식 원본에도 같은 종류의 문자가 있습니다.' : '겹치는 인식 원본과 저장 자막을 비교해주세요.');
  return note;
}

/**
 * 편집 모드의 구간 한 칸: 입력창(맞춤법 검토 연결), 시각, 구간 편집 도구.
 * 입력: content - 채울 .segment-content 요소, segment - 결과 구간, index - 구간 순번(SegmentEditor가 쓴다)
 * 입력할 때마다 state.draft에 쓰고, 맞춤법 검토·구간 편집기·버튼·영상 미리보기 자막·찾아 바꾸기에 알린다.
 */
function editableSegment(content, segment, index) {
  const input = node('textarea');
  input.rows = 1;
  input.value = draftText(segment);
  input.maxLength = MAX_CAPTION_LENGTH;
  input.setAttribute('aria-label', `${segment.sequence}번 자막 문구`);
  input.oninput = () => {
    state.draft.set(segment.id, input.value);
    window.KoreanReview?.changed(segment.id);
    window.SegmentEditor?.changed();
    updateControls();
    ReviewPlayer.draftChanged();
    window.FindReplace?.refresh();
  };
  content.append(window.KoreanReview ? KoreanReview.attach(input, segment) : input);
  content.append(node('div', 'edit-segment-time', `${timecode(segment.start).replace(',','.')} ~ ${timecode(segment.end).replace(',','.')}`));
  window.SegmentEditor?.attach(content, segment, index);
}

/**
 * 선택 영상의 검토 화면을 처음부터 다시 그린다.
 * 호출: 결과를 불러온 뒤, 영상·작업을 바꿀 때, 편집 시작·취소·저장 뒤, SSE에서 영상 상태가 바뀌었을 때,
 *       시작·생성 범위 변경 뒤(generation-controls.js), 구간 구조 편집 뒤(segment-editor.js)
 * 출력:
 *   - 머리: 파일 이름·순번, 구간 수(분할 검토 필요 여부와 품질 지표는 title로)
 *   - 결과가 없으면 빈 화면 안내(처리 중이면 방울이 그림), 있으면 구간 행(읽기 또는 편집 입력)
 *   - state.reviewedJob에 그린 시점의 영상 상태를 적어 SSE가 다시 그릴지 판단하게 한다.
 * 주의: 다시 그려도 스크롤 위치는 유지한다. 분할 진단값은 응답에만 두고 별도 화면을 만들지 않는다.
 */
function renderResult() {
  ReviewPlayer.sync();
  const job = selectedJob();
  state.reviewedJob = job ? {id: job.id, state: job.state} : null;
  $('file-name').textContent = job?.name || '선택된 영상 없음';
  $('file-name').title = job?.relative_path || '';
  $('file-position').textContent = job ? `${job.position+1} / ${state.batch.jobs.length}` : '0 / 0';
  const body = $('subtitle-body');
  const rows = $('subtitle-rows');
  const scroll = body.scrollTop;
  rows.replaceChildren();
  // 다른 모듈이 붙인 표시의 기준 키를 비워, 다음 갱신에서 다시 그리게 한다.
  // chaptersKey - analysis.js가 목차 제목을 행 사이에 끼울 때, gapKey - segment-editor.js가 구간 사이 간격을 그릴 때 쓴다.
  rows.dataset.chaptersKey = '';
  body.dataset.gapKey = '';
  const segments = state.result?.segments || [];
  const quality = state.result?.segmentation_quality;
  $('segment-count').textContent = `${segments.length}개 구간${quality?.needs_review?' · 분할 검토 필요':''}`;
  $('segment-count').title = quality ? `현재 저장본 · ${quality.fragmented_cues}개 구간의 과분할 징후 · 1초 미만 ${quality.short_under_1s}개 · 긴 구간 ${Math.max(quality.long_over_8s,quality.long_over_48chars)}개 · 읽기 부담 ${quality.high_reading_speed}개` : job?.segmentation_note || '';
  const emptyResult = !job || !state.result || job.state !== 'completed' || !segments.length;
  body.classList.toggle('has-empty-state', emptyResult);
  // 미리보기 글(heard)을 보내는 서버에서만 칸을 연다. 예전 서버면 칸만 생기고 커서만 깜빡였다(2026-11-13).
  const livePreview = Boolean(job?.state === 'processing' && window.LiveTyping && state.config?.capabilities?.live_preview === 1);
  body.classList.toggle('has-live-preview', emptyResult && livePreview);
  if (emptyResult) {
    const empty = node('div', 'empty-state');
    const {title, text} = emptyStateText(job);
    const mascot = emptyStateMascot(job);
    if (mascot) empty.append(mascot);
    empty.append(node('h3', '', title), node('p', '', text));
    if (livePreview) {
      // 처리 중: 왼쪽은 인식된 글이 한 글자씩 적히는 미리보기(live-typing.js), 오른쪽은 방울이.
      const split = node('div', 'processing-live');
      split.append(LiveTyping.panel(job), empty);
      rows.append(split);
    } else {
      rows.append(empty);
    }
  } else {
    const fragment = document.createDocumentFragment();
    if (state.editing) window.SegmentEditor?.toolbar(fragment);
    for (const [index, segment] of segments.entries()) {
      const row = node('div', 'segment');
      row.dataset.segment = segment.id;
      row.append(node('span', 'segment-number', String(segment.sequence).padStart(3, '0')));
      row.append(ReviewPlayer.jumpButton(segment));
      const content = node('div', 'segment-content');
      if (state.editing) {
        editableSegment(content, segment, index);
      } else {
        content.append(reviewCaptionText(segment.saved_text));
        const warning = garbledWarning(segment);
        if (warning) content.append(warning);
      }
      row.append(content);
      fragment.append(row);
    }
    rows.append(fragment);
  }
  updateControls();
  window.AnalysisUI?.rendered();
  window.JsonView?.sync();
  window.QuestionView?.sync();
  window.ResultTable?.sync();
  body.scrollTop = scroll;
  ReviewPlayer.rendered();
  window.KoreanReview?.sync();
  window.DictionaryLearning?.sync();
  window.SegmentEditor?.refresh();
  window.FindReplace?.refresh();
  window.SubtitleInputSize?.fitAll();
}

/** 지금 그려진 자막 행: 구간 id(문자열) → .segment 요소. analysis.js·video-review.js·segment-editor.js·find-replace.js도 부른다. */
function segmentRows() {
  return new Map([...$('subtitle-rows').querySelectorAll('.segment')].map(row => [row.dataset.segment, row]));
}

// ─── 저장 ───

/** 한글 조합(IME) 중인 입력창이 있는지. korean-review.js가 조합 중 입력창에 data-composing을 붙인다. */
function composingInput() {
  return $('subtitle-body').querySelector('textarea[data-composing]');
}

/**
 * 편집 초안을 저장한다. 자막이 바뀌었으면 PUT /api/videos/{id}/subtitles(들고 있는 revision과 함께),
 * 그다음 목차·전체 요약이 바뀌었으면 PUT /api/videos/{id}/overview 순서다.
 * 문구만 고친 자막 저장은 목차를 낡게 하지 않으므로, 자막 저장으로 revision이 올라도 목차 저장이 받아들여진다.
 * 목차 저장이 실패하면 자막은 이미 저장된 채로 편집 모드와 목차 초안을 남기고 오류를 알린다.
 * 호출: #save 버튼
 * 주의:
 *   - 한글 조합 중이면 저장하지 않는다. 조합 중 요청을 보내거나 응답으로 입력창을 바꾸면 조합이 깨진다.
 *   - 요청을 보낸 뒤에도 사용자는 계속 입력하고, 맞춤법 교정이 초안을 고칠 수 있다.
 *     그래서 응답이 오면 "마지막 저장본"만 응답으로 바꾸고 화면의 초안은 그대로 둔다.
 *     그 사이 바뀐 것이 있거나(dirty) 조합 중이면 편집 모드를 유지하고 다시 저장하라고 알린다.
 *     바뀐 것이 없을 때만 초안을 저장본으로 맞추고 읽기 화면으로 돌아간다.
 *   - 다른 화면이 먼저 저장했으면 서버가 revision 충돌로 거절하고, 그 문구를 알림으로 보인다.
 *   - 문구가 바뀐 구간이 있었으면 사전 학습(DictionaryLearning)에 저장 결과를 넘긴다(학습 제외 항목 포함).
 */
async function save() {
  if (state.busy || !state.editing || !dirty()) return;
  if (composingInput()) {
    toast('한글 입력을 완료한 후 변경 저장을 눌러주세요.');
    return;
  }
  // 자막을 바꾸지 않았으면 자막 저장을 보내지 않는다(빈 변경도 revision을 올린다).
  const body = subtitleDirty() ? editPayload() : null;
  // 사전 학습에 넘길 문구 변경. 구조 편집 본문은 changes 가 비어 있어 초안 비교로 가린다.
  const changes = !body ? [] : body.changes.length ? body.changes : draftChanges();
  const overview = overviewDirty() ? overviewPayload() : null;
  const excluded = window.KoreanReview?.learningExclusions() || [];
  const jobId = state.selected;
  state.busy = true;
  updateControls();
  try {
    let result = state.result;
    if (body) {
      // 구조 편집 중이면 SegmentEditor가 응답으로 자기 상태를 맞추고 state.result도 바꾼다.
      result = await api(`/api/videos/${jobId}/subtitles`, {method: 'PUT', body: JSON.stringify({revision: state.result.job.revision, ...body})});
      if (window.SegmentEditor?.active()) SegmentEditor.accepted(result);
      else state.result = result;
    }
    if (overview) {
      await api(`/api/videos/${encodeURIComponent(jobId)}/overview`, {method: 'PUT', body: JSON.stringify(overview)});
      // 보낸 값이 새 기준이다. 요청 중에 더 고친 내용은 초안으로 남는다.
      state.overviewDraft.original = JSON.stringify(overview);
      window.AnalysisUI?.refresh();
      window.WholeSummaryUI?.refresh();
    }
    const composing = Boolean(composingInput());
    if (dirty() || composing) {
      state.editing = true;
      ReviewPlayer.draftChanged();
      window.KoreanReview?.sync();
      toast('요청한 내용은 저장했습니다. 이후 입력은 초안으로 유지됩니다. 입력 완료 후 다시 저장해주세요.');
    } else {
      state.draft = new Map(result.segments.map(segment => [segment.id, segment.saved_text]));
      state.editing = false;
      state.overviewDraft = null;
      renderResult();
      toast('변경사항을 저장했습니다.');
    }
    // 사전 학습 후보는 저장된 revision 기준으로 서버가 계산한다(POST /api/videos/{id}/dictionary-candidates).
    if (changes.length) window.DictionaryLearning?.afterSave(jobId, result.job.revision, excluded);
  } catch (error) {
    toast(error.message, true);
  } finally {
    state.busy = false;
    updateControls();
  }
}

// ─── 원본 비교 ───

// 이 칸 수(앞뒤 공통 부분을 뺀 두 문구 길이의 곱)를 넘으면 LCS 표를 만들지 않는다.
// 표는 칸마다 4바이트(Uint32)라 25만 칸이면 약 1MB. 아주 긴 구간에서 화면이 멈추지 않게 하는 상한이다.
const INLINE_DIFF_MAX_CELLS = 250000;

/**
 * 두 문구의 글자 단위 차이를 [왼쪽 조각들, 오른쪽 조각들]로 돌려준다. 조각은 {text, changed}.
 * 호출: 원본 비교(showCompare), segment-editor.js의 구조 편집 비교
 * 알고리즘:
 *   1. 같으면 바로 돌려준다.
 *   2. 앞뒤 공통 부분(prefix·suffix)을 떼어 내 비교할 가운데만 남긴다.
 *   3. 가운데 부분의 최장 공통 부분열(LCS) 표를 뒤에서부터 채우고, 앞에서부터 따라가며
 *      같은 글자는 바뀌지 않음, 한쪽에만 있는 글자는 바뀜으로 붙인다.
 *   4. 가운데가 너무 크면(INLINE_DIFF_MAX_CELLS 초과) 가운데 전체를 바뀜으로 표시한다.
 * 주의: Array.from으로 나눠 이모지 같은 서로게이트 쌍을 한 글자로 다룬다. 붙어 있는 같은 종류 조각은 합친다.
 */
function inlineDiff(before, after) {
  if (before === after) return [[{text: before, changed: false}], [{text: after, changed: false}]];
  const beforeChars = Array.from(before);
  const afterChars = Array.from(after);
  let prefix = 0;  // 앞에서부터 같은 글자 수
  let suffix = 0;  // 뒤에서부터 같은 글자 수(앞 공통 부분과 겹치지 않게 센다)
  while (prefix < beforeChars.length && prefix < afterChars.length && beforeChars[prefix] === afterChars[prefix]) prefix++;
  while (
    suffix < beforeChars.length - prefix
    && suffix < afterChars.length - prefix
    && beforeChars[beforeChars.length - 1 - suffix] === afterChars[afterChars.length - 1 - suffix]
  ) suffix++;
  const x = beforeChars.slice(prefix, beforeChars.length - suffix);
  const y = afterChars.slice(prefix, afterChars.length - suffix);
  const left = [];
  const right = [];
  // 조각 하나를 붙인다. 빈 글자는 버리고, 마지막 조각과 changed가 같으면 그 조각에 이어 붙인다.
  function append(parts, text, changed) {
    if (!text) return;
    if (parts.length && parts[parts.length - 1].changed === changed) parts[parts.length - 1].text += text;
    else parts.push({text, changed});
  }
  append(left, beforeChars.slice(0, prefix).join(''), false);
  append(right, afterChars.slice(0, prefix).join(''), false);
  if (x.length * y.length > INLINE_DIFF_MAX_CELLS) {
    append(left, x.join(''), true);
    append(right, y.join(''), true);
  } else {
    // lcs[i][j] = x[i..]와 y[j..]의 최장 공통 부분열 길이
    const lcs = Array.from({length: x.length + 1}, () => new Uint32Array(y.length + 1));
    for (let i = x.length - 1; i >= 0; i--) {
      for (let j = y.length - 1; j >= 0; j--) {
        lcs[i][j] = x[i] === y[j] ? lcs[i + 1][j + 1] + 1 : Math.max(lcs[i + 1][j], lcs[i][j + 1]);
      }
    }
    // 표를 앞에서부터 따라간다. 같은 글자면 함께 진행, 다르면 LCS가 덜 줄어드는 쪽(왼쪽 우선)을 바뀜으로 넘긴다.
    let i = 0;
    let j = 0;
    while (i < x.length || j < y.length) {
      if (i < x.length && j < y.length && x[i] === y[j]) {
        append(left, x[i], false);
        append(right, y[j], false);
        i++;
        j++;
      } else if (i < x.length && (j === y.length || lcs[i + 1][j] >= lcs[i][j + 1])) {
        append(left, x[i++], true);
      } else {
        append(right, y[j++], true);
      }
    }
  }
  append(left, suffix ? beforeChars.slice(-suffix).join('') : '', false);
  append(right, suffix ? afterChars.slice(-suffix).join('') : '', false);
  return [left, right];
}

/**
 * 원본 비교 대화상자: 구간마다 AI 생성 원본(original_text)과 마지막 저장본(saved_text)을 나란히, 차이를 del/ins로 보인다.
 * 구조 편집(나누기·합치기)이 있으면 SegmentEditor.compare가 대신 그린다.
 * 바뀐 행은 state.changed에 모아 이전/다음 변경 버튼(moveDiff)이 오간다.
 * 호출: #compare 버튼(편집 모드가 아니고 결과가 완료됐을 때만 켜진다). 서버 요청 없이 state.result만 쓴다.
 */
function showCompare() {
  const root = $('diff-body');
  root.replaceChildren();
  if (window.SegmentEditor?.compare(root)) return;
  state.changed = [];
  state.diffIndex = -1;
  const job = state.result.job;
  // 비교 기준 문구(#diff-basis): 자막 파일 작업 → 업로드한 자막, 그 밖에는 아래 plainOriginal로 고른다.
  // 자동 분할이고 재구성(reflow)도 안 했으면 원본이 곧 인식 결과다. 아니면 분할 방식으로 재구성한 원본과 비교한다.
  const plainOriginal = job.interval_seconds == null && job.segmentation_mode !== 'adaptive' && !job.segmentation_timing?.includes('reflow');
  // 조사: 라벨 끝 글자에 받침이 있으면(ㄹ 제외) '으로', 없으면 '로'('자동으로', '5초 목표로', '가독성 최적화로').
  const basis = intervalLabel(job.interval_seconds, job.segmentation_mode);
  const final = (basis.charCodeAt(basis.length - 1) - 0xAC00) % 28;
  const particle = basis.at(-1) >= '가' && basis.at(-1) <= '힣' && final !== 0 && final !== 8 ? '으로' : '로';
  if (job.subtitle_source) $('diff-basis').textContent = '업로드한 자막 원본과 마지막 저장본 · 변경 없는 구간도 모두 표시';
  else $('diff-basis').textContent = plainOriginal ? 'AI 생성 원본과 마지막 저장본 · 변경 없는 구간도 모두 표시' : `${basis}${particle} 재구성한 AI 원본 ↔ 마지막 저장본 · AI 인식 원본은 별도 보존`;
  for (const segment of state.result.segments) {
    const changed = segment.original_text !== segment.saved_text;
    const row = node('div', `diff-row${changed?' changed':''}`);
    row.dataset.segment = segment.id;
    if (changed) state.changed.push(row);
    const parts = inlineDiff(segment.original_text, segment.saved_text);
    for (let side = 0; side < 2; side++) {
      const cell = node('div', 'diff-cell');
      cell.append(node('div', 'diff-meta', `${segment.sequence} · ${timecode(segment.start)} → ${timecode(segment.end)}${changed?(side?' · ＋ 수정':' · − 원본'):''}`));
      for (const part of parts[side]) cell.append(node(part.changed ? (side ? 'ins' : 'del') : 'span', '', part.text));
      row.append(cell);
    }
    root.append(row);
  }
  if (!state.result.segments.length) root.append(node('p', 'diff-empty', '인식된 자막 구간이 없습니다.'));
  $('diff-count').textContent = `전체 ${state.result.segments.length}개 구간 · 변경 ${state.changed.length}개`;
  $('diff-prev').disabled = $('diff-next').disabled = !state.changed.length;
  $('compare-dialog').showModal();
}

/** 인식 원본 대화상자: 분할·편집 전 음성 인식 결과(recognition_original)를 그대로 보인다. */
function showRecognition() {
  const body = $('recognition-body');
  body.replaceChildren();
  const original = state.result?.recognition_original || [];
  for (const [index, segment] of original.entries()) {
    const row = node('div', 'segment');
    row.append(node('span', 'segment-number', String(index + 1)));
    const content = node('div');
    content.append(node('div', 'segment-time', `${timecode(segment.start)} --> ${timecode(segment.end)}`), node('div', 'segment-text', segment.text));
    row.append(content);
    body.append(row);
  }
  if (!original.length) body.append(node('p', 'diff-empty', '원본 인식 구간이 없습니다.'));
  // 자막 파일 작업의 원본은 음성 인식 결과가 아니라 업로드한 자막이다.
  $('recognition-dialog').querySelector('h2').textContent = state.result?.job?.subtitle_source ? '업로드한 자막 원본' : 'AI 인식 원본 인식 결과';
  $('recognition-dialog').showModal();
}

/** 원본 비교에서 이전(-1)·다음(+1) 바뀐 행으로 강조를 옮기고 가운데로 스크롤한다. 끝에서는 반대편으로 돈다. */
function moveDiff(step) {
  if (!state.changed.length) return;
  state.changed[state.diffIndex]?.classList.remove('target');
  state.diffIndex = (state.diffIndex + step + state.changed.length) % state.changed.length;
  const row = state.changed[state.diffIndex];
  row.classList.add('target');
  row.scrollIntoView({block: 'center'});
}

// ─── 이벤트 연결 ───

$('view-recognition').onclick = showRecognition;
$('close-recognition').onclick = () => $('recognition-dialog').close();
// 편집 시작: 구조 편집기를 준비하고 목차/요약 수정 칸도 연 뒤 입력창으로 다시 그린다.
$('edit').onclick = () => {
  state.editing = true;
  window.SegmentEditor?.begin();
  // 목차/요약 패널도 열어 함께 고친다(패널이 열리면 '목차/요약' 버튼이 눌린 모양이 된다).
  window.AnalysisUI?.beginEdit();
  renderResult();
  $('subtitle-body').querySelector('textarea')?.focus();
};
$('save').onclick = save;
// 편집 취소: 확인받은 뒤 초안을 저장본으로 되돌리고 읽기 화면으로 돌아간다(서버 요청 없음).
$('cancel').onclick = () => {
  if (dirty() && !confirm('저장되지 않은 변경사항을 취소할까요?')) return;
  window.SegmentEditor?.cancel();
  state.draft = new Map(state.result.segments.map(segment => [segment.id, segment.saved_text]));
  state.editing = false;
  state.overviewDraft = null;
  renderResult();
};
$('compare').onclick = showCompare;
$('close-compare').onclick = () => $('compare-dialog').close();
$('diff-prev').onclick = () => moveDiff(-1);
$('diff-next').onclick = () => moveDiff(1);
