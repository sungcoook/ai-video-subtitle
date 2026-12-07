/*
 * segment-editor.js - 수정 모드의 "구간 편집": 자막 병합·분할·시간 수정·직접 추가·구간 다시 인식·자동 정리를
 *   미리보기로 확인한 뒤 초안에만 적용하고, 실행 취소와 원본 비교(구조 편집본)를 제공한다.
 *
 * 화면에서 맡는 부분: 자막 행마다 붙는 .segment-actions(경고·추천 버튼·'구간 편집' 메뉴),
 *   행 사이 .segment-gap(긴 공백 안내), 편집 대화상자 dialog.segment-dialog(미리보기 .edit-preview),
 *   도구 막대의 '구간 편집 실행 취소'·'자막 자동 정리', 원본 비교 대화상자(#compare-dialog)의 구조 편집 비교.
 * API (backend/app/video_routes.py):
 *   POST /api/videos/{id}/clip-retry {revision, segment_id} → 재인식 요청 {id, job_id, segment_id, status, result, error}
 *     GET /api/clip-retries/{id} - 상태 확인(status: queued·running·completed·cancelled·failed, result: {candidate, context})
 *     POST /api/clip-retries/{id}/cancel - 대화상자를 닫으면 취소. 요청·결과는 서버 메모리에만 있고 DB에 쓰지 않는다.
 *   POST /api/videos/{id}/reflow {revision, mode: 'adaptive', segments} → {revision, segments, note, report}
 *     (subtitle_reflow_preview.preview_reflow. 저장하지 않는 미리보기다)
 *   저장 자체는 이 파일이 하지 않는다. payload()가 만든 본문을 app.js editPayload를 거쳐 transcript.js save가 PUT /api/videos/{id}/subtitles로 보낸다.
 * 원칙: 자동 저장하지 않는다. 모든 편집은 미리보기 → '확인하고 초안에 적용' → 사용자가 '변경 저장'을 눌러야 저장된다.
 *   원문 글자는 잃지 않는다(분할 시 앞+뒤 = 원문 검사). 시각 추천은 하지 않는다(사용자가 음성과 대조해 직접 지정).
 * 상태: baseline - 수정 모드를 시작할 때(또는 저장 직후) 결과의 복사본. 이것과 비교해 구조 변경·미저장 여부를 판단한다.
 *   서버 기능 structural_editing === 1 일 때만 켜진다.
 * 로드 순서: app.js·transcript.js보다 먼저 로드된다. 쓰는 전역은
 *   app.js의 $·state·node·icon·api·toast·timecode·draftChanges·draftText와
 *   transcript.js의 renderResult·segmentRows·inlineDiff이며, 모두 함수 안에서, 즉 전부 로드된 뒤 사용자 조작 시점에만 부른다.
 * 다른 파일과의 연결 (window.SegmentEditor, 테스트도 직접 부르는 이름이라 바꾸지 않는다):
 *   begin / cancel / accepted(result) / payload() / active() / dirty() / structureChanged() - 편집 시작·취소·저장
 *     (transcript.js의 수정 모드 시작·취소·save, app.js의 subtitleDirty·저장 본문 만들기·취소.
 *      structureChanged는 analysis.js·whole-summary.js도 부른다. 저장 전 구조가 바뀐 동안 목차 이동·자막 사이 목차 제목을 끄고
 *      요약 초안 대신 저장본을 보인다)
 *   serialize()는 내보내지 않는 내부 함수다(payload가 쓴다).
 *   attach(content, segment, index) / toolbar(root) / refresh() / changed() - 자막 목록을 그릴 때(transcript.js)
 *   merge / split / timeEdit / add / undo - 편집 작업(브라우저 테스트 compare-structure·whitebox-*.spec.cjs가 직접 부름)
 *   compare(root) - 원본 비교 대화상자(transcript.js showCompare가 먼저 부른다). 구조 편집본이면 true를 돌려주고 직접 그린다.
 *   이 파일이 쓰는 모듈: window.SubtitleQuality(quality-analysis.js, 이 파일보다 먼저 로드) - 경고·공백 판정.
 * 왜 따로 있는가: 구간 구조(ID·시각·출처)를 바꾸는 편집은 문구 초안(state.draft)만 다루는 transcript.js와 검사·되돌리기 규칙이
 *   달라 별도 모듈로 묶었다. 이 모듈이 없으면 수정 모드에서 문구만 고칠 수 있다.
 * 전체 흐름에서의 위치: 처리가 끝난 영상의 검토·수정 단계. 저장하면 서버가 새 구간 구조를 출처(source_ids)와 함께 기록하고,
 *   원본 비교는 그 출처로 AI 원본 구간과 짝을 맞춘다(compare).
 * 시간 단위는 모두 초(소수)다.
 */
'use strict';
window.SegmentEditor = (() => {
  const TIME_EPSILON = .000001; // 초 단위 비교 오차(부동소수점)
  const MAX_TEXT_LENGTH = 10000; // 자막 한 구간 최대 글자 수
  const MAX_CONFLICT_MESSAGES = 5; // 시간 겹침 안내를 최대 몇 건까지 보여 줄지
  const UNDO_LIMIT = 30; // 실행 취소 기록 최대 개수
  const UNDO_MEMORY_BYTES = 8 * 1024 * 1024; // 실행 취소 기록 메모리 상한(JSON 길이 × 2바이트로 어림)
  const MERGE_LONG_SECONDS = 7; // 병합 결과가 이보다 길면 가독성 경고
  const MERGE_LONG_CHARS = 84; // 병합 결과 글자가 이보다 많으면 가독성 경고
  const CLIP_POLL_MS = 1200; // 구간 다시 인식 상태 확인 간격
  const REFRESH_DELAY_MS = 350; // 입력이 멈춘 뒤 경고를 다시 계산할 때까지

  let baseline = null; // 편집 시작 시점의 결과 복사본(위 '상태' 참고). null이면 구간 편집 꺼짐.
  let history = []; // 실행 취소용 이전 구간 목록 스냅숏
  let dialog = null; // 열려 있는 편집 대화상자
  let revision = 0; // 초안 세대 번호. 편집을 적용·취소할 때마다 증가해 오래된 대화상자의 적용을 막는다.
  let timer; // changed()가 건 경고 재계산 setTimeout ID
  let analysisKey = null; // 마지막 품질 검사 입력 키(같으면 다시 검사하지 않음)
  let analysis = null; // 마지막 SubtitleQuality.analyze 결과

  const clone = value => JSON.parse(JSON.stringify(value));
  /** 이 구간이 어느 원본 구간에서 왔는지(병합하면 여럿). 기록이 없으면 자기 자신. */
  const sources = segment => segment.source_ids || [segment.id];
  /** 새 구간 ID: 'draft:' + 무작위 UUID v4 16진수(저장 뒤에도 이 ID를 그대로 쓴다). */
  const uid = () => {
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    // RFC 4122 형식 맞추기: 7번째 바이트 상위 4비트 = 버전 4, 9번째 바이트 상위 2비트 = 변형 10.
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    return 'draft:' + Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
  };
  // 지금 화면에 그려진 구간 목록(구조 편집을 적용하면 state.result.segments 자체가 바뀐다).
  const rows = () => state.result?.segments || [];
  /** 저장 요청에 보낼 전체 구간 목록(구조가 바뀌었을 때 payload로 쓴다). */
  const serialize = () => rows().map(segment => ({
    id: segment.id,
    start: segment.start,
    end: segment.end,
    text: draftText(segment),
    source_ids: sources(segment)
  }));

  // ─── 편집 상태 ───

  /** 수정 모드 시작. 서버가 구조 편집을 지원하면 지금 결과를 baseline으로 복사한다. */
  function begin() {
    baseline = state.config?.capabilities?.structural_editing === 1 ? clone(state.result) : null;
    history = [];
    revision++;
  }

  /** 구간 편집이 켜져 있는지: baseline이 있고, 수정 모드이며, baseline을 만든 영상이 지금 선택한 영상일 때. */
  function active() {
    return Boolean(baseline && state.editing && baseline.job.id === state.selected);
  }

  /** 구간 ID·시각·출처가 baseline과 달라졌는지(문구만 바뀐 것은 구조 변경이 아님). */
  function structureChanged() {
    return active() && JSON.stringify(rows().map(segment => [segment.id, segment.start, segment.end, sources(segment)])) !== JSON.stringify(baseline.segments.map(segment => [segment.id, segment.start, segment.end, sources(segment)]));
  }

  /** 구조나 문구가 baseline과 하나라도 다른지(저장 안 한 수정이 있는지). */
  function dirty() {
    return active() && JSON.stringify(serialize()) !== JSON.stringify(baseline.segments.map(segment => ({
      id: segment.id,
      start: segment.start,
      end: segment.end,
      text: segment.saved_text,
      source_ids: sources(segment)
    })));
  }

  /** 수정 취소: 같은 영상이면 결과를 baseline으로 되돌린다. */
  function cancel() {
    if (baseline && baseline.job.id === state.selected) state.result = clone(baseline);
    baseline = null;
    history = [];
    revision++;
  }

  /**
   * 저장이 성공했을 때 부른다(입력: 서버가 돌려준 새 결과).
   * 저장 요청 뒤에 사용자가 계속 고친 내용(시각 포함)은 남기고, 저장된 값만 새 결과로 바꾼다.
   * 주의: 저장 응답이 한글 조합 시작(compositionstart) 뒤, 첫 input 이벤트 전에 올 수 있다.
   *   그래서 남은 수정이 없고 조합 중인 입력칸도 없을 때만 구조 편집 상태를 끝낸다.
   */
  function accepted(result) {
    if (!active()) return;
    const live = rows();
    const saved = new Map(result.segments.map(segment => [segment.id, segment]));
    baseline = clone(result);
    history = [];
    state.result = {
      ...result,
      segments: live.map(segment => ({ ...segment, ...(saved.get(segment.id) || {}), start: segment.start, end: segment.end }))
    };
    revision++;
    if (!dirty() && !$('subtitle-body').querySelector('textarea[data-composing]')) {
      state.result = result;
      baseline = null;
      history = [];
    }
  }

  /**
   * 저장 요청 본문: 구조가 바뀌었으면 전체 구간, 아니면 문구 변경 목록만.
   * 문구는 baseline(마지막 저장본)과 비교한다. 구조 편집은 행의 saved_text 를 그때의 초안으로 바꿔 두므로
   * 실행 취소로 구조가 처음과 같아지면 draftChanges()는 고친 줄을 놓쳐 빈 수정이 저장됐다.
   */
  function payload() {
    if (structureChanged()) return { changes: [], segments: serialize() };
    if (!active()) return { changes: draftChanges() };
    const saved = new Map(baseline.segments.map(segment => [segment.id, segment.saved_text]));
    return { changes: rows().filter(segment => draftText(segment) !== saved.get(segment.id)).map(segment => ({ id: segment.id, text: draftText(segment) })) };
  }

  // ─── 검증 ───

  /**
   * 적용하려는 구간 목록을 검사하고, 문제가 있으면 사용자에게 보일 문구로 Error를 던진다.
   * 검사: 최소 1개, ID 중복, 시각(0 이상·시작<끝·영상 길이 이내), 문구(비어 있지 않음·빈 줄 없음·길이·NUL),
   *   시간 겹침, 시작 순서.
   * 겹침 검사: 바뀐 행(_changed)은 모든 행과, 나머지는 지금까지 가장 늦게 끝난 행(frontier)과 비교한다.
   *   수동 작업은 몇 행만 바꾸므로 양쪽 이웃과 긴 구간 안에 완전히 들어간 구간까지 모두 알린다.
   */
  function valid(items) {
    const ids = new Set(), duration = state.result.job.duration;
    if (!items.length) throw Error('자막은 최소 1개가 필요합니다.');
    for (const segment of items) {
      if (ids.has(segment.id) || !Number.isFinite(segment.start) || !Number.isFinite(segment.end) || segment.start < 0 || segment.start >= segment.end || (duration > 0 && segment.end > duration + TIME_EPSILON)) throw Error('시간 역전·0초 구간 또는 영상 길이 초과를 확인해주세요.');
      const value = segment.saved_text;
      if (!value.trim() || value.includes('\n\n') || value.length > MAX_TEXT_LENGTH || value.includes('\0')) throw Error('문구가 비었거나 빈 줄·최대 길이를 확인해주세요.');
      ids.add(segment.id);
    }
    const conflicts = [], pairs = new Set(); // pairs: 이미 알린 행 쌍('작은번호:큰번호'), 같은 겹침을 두 번 알리지 않는다
    // 두 행이 TIME_EPSILON보다 길게 겹치면 안내 문구를 모은다(최대 MAX_CONFLICT_MESSAGES건, 번호는 1부터 세 자리).
    function compare(first, firstIndex, second, secondIndex) {
      const start = Math.max(first.start, second.start), end = Math.min(first.end, second.end), key = [firstIndex, secondIndex].sort((a, b) => a - b).join(':');
      if (end - start <= TIME_EPSILON || pairs.has(key)) return;
      pairs.add(key);
      if (conflicts.length < MAX_CONFLICT_MESSAGES) conflicts.push(`${String(firstIndex+1).padStart(3,'0')}번 자막 (${stamp(first.start)} ~ ${stamp(first.end)})과 ${String(secondIndex+1).padStart(3,'0')}번 자막 (${stamp(second.start)} ~ ${stamp(second.end)})이 ${stamp(start)} ~ ${stamp(end)} 구간에서 ${(end-start).toFixed(3)}초 겹칩니다.`);
    }
    // 1단계: 바뀐 행은 모든 행과 비교한다.
    for (const [index, segment] of items.entries()) if (segment._changed) for (const [otherIndex, other] of items.entries()) if (index !== otherIndex) compare(segment, index, other, otherIndex);
    // 2단계: 나머지는 frontier(지금까지 가장 늦게 끝난 행)와 비교하고, 시작 순서가 뒤집혔는지 본다.
    //   순서 오류는 겹침 안내가 하나도 없을 때만 던진다(겹침이 있으면 그 안내가 더 구체적이다).
    let frontier = null, previous = null;
    for (const [index, segment] of items.entries()) {
      if (frontier) compare(segment, index, frontier.segment, frontier.index);
      if (!frontier || segment.end > frontier.segment.end) frontier = { segment, index };
      if (previous && segment.start < previous.start && !conflicts.length) throw Error(`${String(index+1).padStart(3,'0')}번 자막의 시작 시각이 앞선 자막보다 이릅니다. 자막 순서를 확인해주세요.`);
      previous = segment;
    }
    // F9: 병합·분할·자동 정리도 이 검사를 쓰므로 '시간 수정' 전용 문구가 아닌 공용 문구로
    if (conflicts.length) throw Error('겹치는 자막이 있어 변경은 적용되지 않았습니다.\n' + conflicts.join('\n') + '\n겹치지 않도록 시작·종료 시각을 수정한 뒤 다시 미리보기를 눌러주세요.');
  }

  /** 편집 작업의 출발점: 지금 구간 목록 복사본에 초안 문구와 출처를 넣은 것. */
  function draftRows() {
    return rows().map(segment => ({ ...clone(segment), saved_text: draftText(segment), source_ids: sources(segment) }));
  }

  /** 편집 작업을 시작해도 되는지. 저장 중이거나 한글 조합 중이면 막는다(조합 중인 글자가 사라지지 않게). */
  function ensure() {
    if (!active() || state.busy) throw Error('수정 모드에서 저장이 끝난 후 사용해주세요.');
    if ($('subtitle-body').querySelector('[data-composing]')) throw Error('한글 입력을 완료한 뒤 사용해주세요.');
  }

  // ─── 대화상자와 미리보기 ───

  /** 아이콘(#i-edit-{kind}) 버튼. handler가 던진 오류(동기·비동기 모두)는 오류 알림으로 보여 준다. */
  function button(label, kind, handler) {
    const element = node('button', 'segment-action');
    element.type = 'button';
    element.setAttribute('aria-label', label);
    element.append(icon('#i-edit-' + kind), document.createTextNode(label));
    element.onclick = () => {
      try {
        Promise.resolve(handler()).catch(error => toast(error.message, true));
      } catch (error) {
        toast(error.message, true);
      }
    };
    return element;
  }

  /** 새 편집 대화상자를 연다(이전 것은 없앤다). 안의 값이 바뀌면 낡은 미리보기를 지운다. */
  function show(title) {
    ensure();
    dialog?.remove();
    dialog = node('dialog', 'segment-dialog');
    dialog.setAttribute('aria-label', title);
    dialog.append(node('h3', '', title));
    const close = node('button', '', '닫기');
    close.type = 'button';
    close.onclick = () => dialog.close();
    dialog.append(close);
    dialog.addEventListener('input', () => dialog.querySelector('.edit-preview')?.remove());
    document.body.append(dialog);
    dialog.showModal();
    return dialog;
  }

  /** 구간마다 '시작 ~ 끝' 줄과 문구를 <p>로 root에 붙인다(대화상자의 변경 전·미리보기 표시). */
  function describe(root, items) {
    for (const segment of items) root.append(node('p', '', `${stamp(segment.start)} ~ ${stamp(segment.end)}\n${segment.saved_text}`));
  }

  /**
   * 편집 결과(items)를 검사해 바뀐 구간을 보여 주고 '확인하고 초안에 적용' 버튼을 단다. 검사에 실패하면 이유만 보인다.
   * 적용 버튼은 미리보기를 만든 순간의 초안(before·token)을 기억한다. 그사이 초안이 바뀌었으면
   *   적용하지 않는다(오래된 대화상자가 새 입력을 덮어쓰지 않게).
   * 적용: 실행 취소 기록에 지금 상태를 넣고(UNDO_LIMIT·UNDO_MEMORY_BYTES 초과분은 오래된 것부터 버림),
   *   구간 목록과 초안을 바꾸고 자막 목록을 다시 그린다. 저장은 하지 않는다.
   */
  function preview(root, items, warning = '') {
    root.querySelector('.edit-preview')?.remove();
    const area = node('section', 'edit-preview');
    try {
      valid(items);
    } catch (error) {
      area.setAttribute('role', 'alert');
      area.append(node('p', 'segment-warning', error.message));
      root.append(area);
      return;
    }
    area.append(node('h4', '', '적용 후 미리보기'));
    if (warning) area.append(node('p', 'segment-warning', warning));
    describe(area, items.filter(item => item._changed));
    const before = JSON.stringify(serialize()), token = revision;
    area.append(button('확인하고 초안에 적용', 'check', () => {
      ensure();
      if (before !== JSON.stringify(serialize()) || token !== revision) throw Error('편집 내용이 바뀌었습니다. 미리보기를 다시 확인해주세요.');
      valid(items);
      const snapshot = draftRows();
      const bytes = JSON.stringify(snapshot).length * 2; // JS 문자열은 UTF-16이라 글자당 약 2바이트로 어림한다
      if (bytes > UNDO_MEMORY_BYTES) throw Error('안전한 실행 취소 메모리 한도를 초과합니다. 현재 작업은 적용하지 않았습니다.');
      history.push(snapshot);
      while (history.length > UNDO_LIMIT || history.reduce((total, saved) => total + JSON.stringify(saved).length * 2, 0) > UNDO_MEMORY_BYTES) history.shift();
      // 미리보기 표시용 _changed는 떼고, 화면 번호(sequence)를 1부터 다시 매긴다.
      state.result.segments = items.map(({ _changed, ...item }, index) => ({ ...item, sequence: index + 1 }));
      // 구조를 바꾼 뒤에는 각 행의 saved_text가 곧 초안이므로 초안 지도를 새 목록으로 다시 만든다.
      state.draft = new Map(rows().map(segment => [segment.id, segment.saved_text]));
      revision++;
      dialog.close();
      renderResult();
      toast('초안에 적용했습니다. 변경 저장 전까지는 저장되지 않습니다.');
      // F5: 대화상자를 연 버튼은 다시 그려져 사라졌다 — 초점이 <body> 로 빠지지 않게 바뀐 첫 자막 입력칸으로
      const edited = items.find(item => item._changed);
      if (edited) segmentRows().get(edited.id)?.querySelector('textarea')?.focus({ preventScroll: true });
    }));
    root.append(area);
  }

  // ─── 편집 작업 ───

  /** id 구간을 이전(direction -1) 또는 다음(+1) 구간과 합친다. 출처(source_ids)는 둘 다 이어받는다. */
  function merge(id, direction) {
    const items = draftRows(), index = items.findIndex(segment => segment.id === id), other = index + direction;
    if (index < 0 || other < 0 || other >= items.length) throw Error('해당 방향에 인접 자막이 없습니다.');
    const left = Math.min(index, other), first = items[left], second = items[left + 1], root = show('인접 자막 병합');
    root.append(node('h4', '', '변경 전'));
    describe(root, [first, second]);
    // 이미 경계에 공백이 있으면 공백을 더하지 않는다.
    const join = /\s$/.test(first.saved_text) || /^\s/.test(second.saved_text) ? '' : ' ';
    const combined = {
      ...first,
      id: uid(),
      start: Math.min(first.start, second.start),
      end: Math.max(first.end, second.end),
      saved_text: first.saved_text + join + second.saved_text,
      source_ids: [...new Set([...sources(first), ...sources(second)])],
      _changed: true
    };
    items.splice(left, 2, combined);
    // 경고 문구: 두 구간 사이 공백이 1초 이상이면 공백 포함 안내, 결과가 MERGE_LONG_SECONDS·MERGE_LONG_CHARS를 넘으면 가독성 안내.
    preview(root, items, `화자 정보가 없어 같은 화자인지 확인이 필요합니다.${second.start-first.end>=1?' 발화 사이 공백을 포함합니다.':''}${combined.end-combined.start>MERGE_LONG_SECONDS||combined.saved_text.length>MERGE_LONG_CHARS?' 병합 결과가 길어 가독성 확인이 필요합니다.':''}`);
  }

  /** 초 → 'HH:MM:SS.mmm' (편집 입력칸 형식) */
  function stamp(value) {
    return timecode(value).replace(',', '.');
  }

  /** 'HH:MM:SS.mmm' → 초. 형식이 틀리면 Error. */
  function parse(value) {
    // 시는 두 자리 이상, 분·초는 00~59, 밀리초는 정확히 세 자리.
    const match = /^(\d{2,}):([0-5]\d):([0-5]\d)\.(\d{3})$/.exec(value.trim());
    if (!match) throw Error('HH:MM:SS.mmm 형식으로 입력해주세요.');
    return Number(match[1]) * 3600 + Number(match[2]) * 60 + Number(match[3]) + Number(match[4]) / 1000;
  }

  /** 시각 입력칸 + '현재 영상 시각 사용' 버튼을 root에 붙이고 입력칸을 돌려준다. */
  function timeField(root, label, value) {
    const line = node('label', 'edit-field', label), input = node('input');
    input.value = stamp(value);
    input.setAttribute('aria-label', label);
    line.append(input);
    // 'review-video'는 video-review.js가 다루는 검토 영상 요소다.
    // 자막 파일 작업은 재생할 영상이 없어 '현재 영상 시각 사용'을 두지 않는다.
    if (!state.result?.job?.subtitle_source) line.append(button('현재 영상 시각 사용', 'time', () => {
      const player = $('review-video');
      if (player.readyState < 1 || !Number.isFinite(player.currentTime)) throw Error('영상을 먼저 불러와주세요.');
      input.value = stamp(player.currentTime);
      input.dispatchEvent(new Event('input', { bubbles: true }));
    }));
    root.append(line);
    return input;
  }

  /**
   * id 구간을 둘로 나눈다. 글자 위치는 읽기 전용 입력칸의 커서로, 시각은 사용자가 직접 정한다.
   * 주의: 문자 중간(UTF-16 대리 쌍 사이)은 나눌 수 없고, 앞+뒤가 원문과 같은지 다시 확인한다.
   */
  function split(id) {
    const items = draftRows(), index = items.findIndex(item => item.id === id);
    if (index < 0) return;
    const segment = items[index], root = show('자막 분할');
    root.append(node('p', '', '텍스트에서 분할할 위치에 커서를 두세요. 시간은 별도로 지정합니다.'));
    const input = node('textarea');
    input.value = segment.saved_text;
    input.readOnly = true;
    input.setAttribute('aria-label', '텍스트 분할 위치');
    root.append(input);
    let point = 0; // 분할할 글자 위치(UTF-16 인덱스). 커서가 움직이면 낡은 미리보기를 지운다
    for (const eventName of ['click', 'keyup', 'select']) input.addEventListener(eventName, () => {
      if (point !== input.selectionStart) root.querySelector('.edit-preview')?.remove();
      point = input.selectionStart;
    });
    const boundary = timeField(root, '분할 시각', segment.start);
    root.append(node('p', '', '시각 추천은 제공하지 않습니다. 음성과 대조하여 직접 지정해주세요.'));
    root.append(button('분할 미리보기', 'split', () => {
      const splitTime = parse(boundary.value);
      if (point <= 0 || point >= segment.saved_text.length || splitTime <= segment.start || splitTime >= segment.end) throw Error('문구 내부와 시작·종료 사이의 시각을 선택해주세요.');
      if (/[\uD800-\uDBFF]/.test(segment.saved_text[point - 1]) && /[\uDC00-\uDFFF]/.test(segment.saved_text[point])) throw Error('문자 중간은 선택할 수 없습니다.');
      const head = segment.saved_text.slice(0, point), tail = segment.saved_text.slice(point);
      if (head + tail !== segment.saved_text) throw Error('원문 보존 검사에 실패했습니다.');
      const next = clone(items);
      next.splice(index, 1, { ...segment, id: uid(), end: splitTime, saved_text: head, _changed: true }, { ...segment, id: uid(), start: splitTime, saved_text: tail, _changed: true });
      preview(root, next);
    }));
  }

  /** id 구간의 시작·종료 시각을 고친다. 이전 구간 끝과 다음 구간 시작을 참고로 보여 준다. */
  function timeEdit(id) {
    const items = draftRows(), index = items.findIndex(item => item.id === id);
    if (index < 0) return;
    const segment = items[index], root = show('자막 시간 수정');
    describe(root, [segment]);
    root.append(node('p', '', `${index?`이전 ${String(index).padStart(3,'0')}번 종료: ${stamp(items[index-1].end)}`:'첫 자막 · 시작은 00:00:00.000 이상'} / ${index+1<items.length?`다음 ${String(index+2).padStart(3,'0')}번 시작: ${stamp(items[index+1].start)}`:`마지막 자막 · 영상 종료: ${stamp(state.result.job.duration)}`}`));
    const start = timeField(root, '시작 시각', segment.start), end = timeField(root, '종료 시각', segment.end);
    root.append(button('시간 수정 미리보기', 'time', () => {
      const next = clone(items);
      next[index] = { ...segment, start: parse(start.value), end: parse(end.value), _changed: true };
      preview(root, next);
    }));
  }

  /** start~end(초) 공백 안에 사용자가 직접 입력한 자막을 추가한다. 출처가 없는 새 구간이 된다. */
  function add(start, end) {
    const items = draftRows(), root = show('자막 직접 추가');
    root.append(node('p', '', `인접 범위 ${stamp(start)} ~ ${stamp(end)} · 무음일 수도 있습니다. 직접 확인한 문구만 입력하세요.`));
    const begin = timeField(root, '시작 시각', start), finish = timeField(root, '종료 시각', end), input = node('textarea');
    input.setAttribute('aria-label', '추가할 자막 문구');
    root.append(input);
    root.append(button('추가 미리보기', 'add', () => {
      const startTime = parse(begin.value), endTime = parse(finish.value);
      if (startTime < start || endTime > end) throw Error('선택한 인접 공백 범위 안으로 입력해주세요.');
      const next = clone(items);
      next.push({
        id: uid(),
        start: startTime,
        end: endTime,
        saved_text: input.value,
        original_text: '',
        source_ids: [],
        _changed: true
      });
      next.sort((left, right) => left.start - right.start);
      preview(root, next);
    }));
  }

  /** 마지막 구간 편집을 되돌린다. 문구는 그 편집 직전 상태로 돌아간다. */
  function undo() {
    ensure();
    if (!history.length) return;
    state.result.segments = history.pop();
    state.draft = new Map(rows().map(segment => [segment.id, segment.saved_text]));
    revision++;
    renderResult();
    toast('구간 편집을 실행 취소했습니다. 직전 구조 작업 당시 문구로 복원됩니다.');
    // F6: 다시 그린 실행 취소 버튼으로, 더 취소할 것이 없으면 첫 입력칸으로 초점을 옮긴다
    const list = $('subtitle-rows');
    (list.querySelector('[aria-label="구간 편집 실행 취소"]:not(:disabled)') || list.querySelector('.segment textarea'))
      ?.focus({ preventScroll: true });
  }

  // ─── 자막 행 메뉴와 도구 막대 ───

  /** 자막 행(content)에 경고·추천 버튼 자리와 '구간 편집' 메뉴를 붙인다. 맞춤법 제안(.review-hints)보다 앞에 둔다. */
  function attach(content, segment, index) {
    if (!active()) return;
    const actions = node('div', 'segment-actions'), menu = node('details', 'segment-menu'), summary = node('summary', '', '구간 편집');
    menu.append(summary);
    const list = rows();
    // '앞에 추가'는 이전 구간 끝(첫 구간이면 0)~이 구간 시작, '뒤에 추가'는 이 구간 끝~다음 구간 시작(마지막이면 영상 끝) 범위다.
    menu.append(button('이전과 병합', 'merge', () => merge(segment.id, -1)), button('다음과 병합', 'merge', () => merge(segment.id, 1)), button('자막 분할', 'split', () => split(segment.id)), button('시간 수정', 'time', () => timeEdit(segment.id)), button('앞에 추가', 'add', () => add(index ? list[index - 1].end : 0, segment.start)), button('뒤에 추가', 'add', () => add(segment.end, list[index + 1]?.start ?? state.result.job.duration)));
    // 구간 다시 인식은 음성이 필요하다. 자막 파일 작업에는 두지 않는다(서버도 409).
    if (state.config?.capabilities?.clip_retry === 1 && !state.result.job.subtitle_source) menu.append(button('구간 다시 인식', 'time', () => retryClip(segment.id)));
    const warning = node('p', 'segment-warning');
    warning.hidden = true;
    const suggested = node('div', 'segment-suggested');
    actions.dataset.editId = segment.id;
    actions.append(warning, suggested, menu);
    const hints = content.querySelector('.review-hints');
    if (hints) hints.before(actions);
    else content.append(actions);
  }

  /**
   * 한 구간을 앞뒤 음성과 함께 다시 인식해 후보를 보여 준다. 후보는 미리보기를 거쳐야 초안에 들어간다.
   * 흐름: POST clip-retry → CLIP_POLL_MS마다 상태 확인 → 완료되면 후보·앞뒤 인식 내용 표시.
   * 주의:
   *   - 저장한 분할·병합 구간은 'draft:' ID를 계속 쓰므로, 구조 변경을 저장하기 전에는 막는다(저장 revision 기준).
   *   - 대화상자를 닫으면 진행 중인 재인식을 취소한다.
   *   - 기다리는 사이 영상·초안(token·before)이 바뀌었으면 후보를 쓰지 않는다.
   */
  async function retryClip(segmentId) {
    ensure();
    if (structureChanged() || !state.result?.segments?.some(segment => segment.id === segmentId)) throw Error('구간 구조 변경을 저장한 뒤 다시 인식해주세요.');
    const root = show('구간 다시 인식'), id = state.selected, before = JSON.stringify(serialize()), token = revision;
    const current = rows().find(segment => segment.id === segmentId);
    if (!current) throw Error('자막 구간을 찾지 못했습니다.');
    root.append(node('p', '', '앞뒤 음성을 함께 다시 인식합니다. 후보는 틀릴 수 있으므로 음성과 대조한 뒤 적용해주세요.'));
    root.append(node('h4', '', '현재 자막'));
    describe(root, [{ ...current, saved_text: draftText(current) }]);
    const status = node('p', '', '다른 작업이 끝나면 다시 인식합니다.');
    status.setAttribute('role', 'status');
    root.append(status);
    let retryId = null, finished = false; // retryId: 서버 요청 id, finished: 대기·실행이 끝나 취소할 필요가 없음
    root.addEventListener('close', () => {
      if (retryId && !finished) api(`/api/clip-retries/${encodeURIComponent(retryId)}/cancel`, { method: 'POST' }).catch(() => {});
    }, { once: true });
    try {
      let result = await api(`/api/videos/${encodeURIComponent(id)}/clip-retry`, {
        method: 'POST',
        body: JSON.stringify({ revision: state.result.job.revision, segment_id: segmentId })
      });
      retryId = result.id;
      // 요청하는 사이 대화상자를 닫았으면 바로 취소한다.
      if (!root.open) {
        await api(`/api/clip-retries/${encodeURIComponent(retryId)}/cancel`, { method: 'POST' });
        return;
      }
      while (root.open && ['queued', 'running'].includes(result.status)) {
        status.textContent = result.status === 'queued' ? '다른 작업이 끝나면 다시 인식합니다.' : '선택 구간과 앞뒤 음성을 다시 인식하고 있습니다.';
        await new Promise(resolve => setTimeout(resolve, CLIP_POLL_MS));
        if (!root.open) return;
        result = await api(`/api/clip-retries/${encodeURIComponent(retryId)}`);
      }
      finished = true;
      if (!root.open) return;
      if (result.status !== 'completed') throw Error(result.error || '구간 다시 인식이 취소되었습니다.');
      if (!active() || id !== state.selected || token !== revision || before !== JSON.stringify(serialize())) throw Error('편집 내용이 바뀌었습니다. 다시 선택해주세요.');
      status.textContent = '후보를 확인하거나 수정한 뒤 초안에 적용할 수 있습니다.';
      const label = node('label', 'edit-field', '다시 인식한 후보'), input = node('textarea');
      input.setAttribute('aria-label', '다시 인식한 후보');
      input.value = result.result.candidate;
      label.append(input);
      root.append(label);
      if (!input.value) root.append(node('p', 'segment-warning', '선택한 시간 안에 정렬된 단어가 없습니다. 앞뒤 인식 내용을 참고해 직접 입력해주세요.'));
      root.append(node('h4', '', '앞뒤 음성의 인식 내용'), node('p', '', result.result.context || '인식된 문구가 없습니다.'));
      root.append(button('후보 미리보기', 'check', () => {
        ensure();
        if (id !== state.selected || token !== revision || before !== JSON.stringify(serialize())) throw Error('편집 내용이 바뀌었습니다. 다시 선택해주세요.');
        const items = draftRows(), row = items.find(segment => segment.id === segmentId);
        if (!row) throw Error('자막 구간을 찾지 못했습니다.');
        row.saved_text = input.value;
        row._changed = true;
        preview(root, items, '후보가 음성과 일치하는지 확인해주세요.');
      }));
    } catch (error) {
      if (root.open) status.textContent = error.message;
    }
  }

  /**
   * '자막 자동 정리': 서버가 문구·시각을 보존하면서 짧게 끊긴 자막과 긴 자막을 다시 나눈 결과를 미리보기로 보여 준다.
   * 영상은 다시 인식하지 않는다. 응답 사이 초안이 바뀌었거나 대화상자를 닫았으면 결과를 버린다.
   */
  async function reflow() {
    const root = show('자막 자동 정리'), before = JSON.stringify(serialize()), token = revision, id = state.selected;
    root.append(node('p', '', '현재 문구와 시각을 보존하면서 짧게 끊긴 자막과 긴 자막을 정리합니다. 영상은 다시 인식하지 않습니다.'));
    const message = node('p', '', '자막 구간을 정리하고 있습니다.');
    message.setAttribute('role', 'status');
    root.append(message);
    try {
      const result = await api(`/api/videos/${encodeURIComponent(id)}/reflow`, {
        method: 'POST',
        body: JSON.stringify({ revision: state.result.job.revision, mode: 'adaptive', segments: serialize() })
      });
      if (!active() || id !== state.selected || token !== revision || before !== JSON.stringify(serialize()) || !root.isConnected || !root.open) return;
      message.textContent = result.note;
      // report.applied(정리를 적용한 수)가 0이면 바꿀 것이 없다는 뜻이라 note만 보이고 미리보기는 만들지 않는다.
      if (!result.report.applied) return;
      preview(root, result.segments, result.report.needs_review ? '일부 구간은 정리가 어려워 원래 시각을 유지했습니다. 적용 전 내용을 확인해주세요.' : '적용 후에도 문구·화자 경계를 원문과 대조해주세요.');
    } catch (error) {
      if (root.isConnected && root.open) message.textContent = error.message;
    }
  }

  /** 자막 도구 막대에 '자막 자동 정리'(서버 기능이 있을 때)와 '구간 편집 실행 취소'를 붙인다. */
  function toolbar(root) {
    if (!active()) return;
    const undoButton = button('구간 편집 실행 취소', 'undo', undo);
    undoButton.disabled = !history.length || state.busy;
    if (state.config?.capabilities?.subtitle_reflow === 1) {
      const tidy = button('자막 자동 정리', 'merge', () => reflow());
      tidy.disabled = state.busy || !rows().length;
      root.append(tidy);
    }
    root.append(undoButton);
  }

  // ─── 품질 경고와 공백 행 ───

  /**
   * 행마다 품질 경고와 추천 버튼(짧음 → 병합, 김·읽기 속도 → 분할, 시간·반복 → 시간 수정)을 갱신하고,
   * 긴 공백(SubtitleQuality.LIMITS.gapSeconds 이상) 자리에 '자막 추가' 행을 넣는다.
   * 주의: 공백 행은 구간 시각이 바뀔 때만 다시 만든다. 문구 입력칸은 절대 다시 만들지 않는다(초안·커서 보존).
   */
  function refresh() {
    clearTimeout(timer);
    if (!active()) return;
    const items = draftRows(), key = JSON.stringify([state.selected, items.map(segment => [segment.id, segment.start, segment.end, segment.saved_text])]);
    if (key !== analysisKey) {
      analysis = SubtitleQuality.analyze(items, state.result.job.duration);
      analysisKey = key;
    }
    const byId = new Map(analysis.candidates.filter(candidate => !candidate.reasons.some(reason => reason.type === 'gap')).map(candidate => [candidate.segmentId, candidate]));
    for (const actions of $('subtitle-body').querySelectorAll('.segment-actions')) {
      const id = actions.dataset.editId, candidate = byId.get(id), warning = actions.querySelector('.segment-warning'), suggested = actions.querySelector('.segment-suggested');
      warning.hidden = !candidate;
      warning.textContent = candidate ? '검토 필요 · ' + candidate.reasons.map(reason => reason.detail).join(' · ') : '';
      const signature = JSON.stringify(candidate?.reasons.map(reason => reason.type) || []);
      if (suggested.dataset.signature === signature) continue;
      suggested.dataset.signature = signature;
      suggested.replaceChildren();
      if (candidate?.reasons.some(reason => reason.type === 'short')) suggested.append(button('이전과 병합', 'merge', () => merge(id, -1)), button('다음과 병합', 'merge', () => merge(id, 1)));
      if (candidate?.reasons.some(reason => reason.type === 'long' || reason.type === 'cps')) suggested.append(button('자막 분할', 'split', () => split(id)));
      if (candidate?.reasons.some(reason => reason.type === 'time' || reason.type === 'repeat')) suggested.append(button('시간 수정', 'time', () => timeEdit(id)));
    }
    // 공백 행은 구조(시각) 변경에만 의존한다. 문구 입력칸을 초기화하지 않는다.
    const body = $('subtitle-body'), gapKey = JSON.stringify([state.selected, items.map(segment => [segment.id, segment.start, segment.end])]);
    if (body.dataset.gapKey !== gapKey) {
      body.dataset.gapKey = gapKey;
      body.querySelectorAll('.segment-gap').forEach(gap => gap.remove());
      const targets = segmentRows();
      let previous = 0;
      for (const segment of items) {
        if (segment.start - previous >= SubtitleQuality.LIMITS.gapSeconds) gapRow(previous, segment.start, targets.get(segment.id));
        previous = Math.max(previous, segment.end);
      }
      if (state.result.job.duration - previous >= SubtitleQuality.LIMITS.gapSeconds) gapRow(previous, state.result.job.duration, null);
    }
  }

  /** start~end(초) 공백을 알리는 행과 '자막 추가' 버튼을 target 행 앞(없으면 목록 끝)에 넣는다. */
  function gapRow(start, end, target) {
    const row = node('div', 'segment-gap');
    row.append(node('p', 'segment-warning', `${stamp(start)} ~ ${stamp(end)} · ${(end-start).toFixed(1)}초 동안 자막 없음 · 무음일 수 있습니다.`), button('자막 추가', 'add', () => add(start, end)));
    if (target) target.before(row);
    else $('subtitle-rows').append(row);
  }

  /** 문구가 바뀌었다: REFRESH_DELAY_MS 뒤 경고를 다시 계산한다. */
  function changed() {
    clearTimeout(timer);
    timer = setTimeout(refresh, REFRESH_DELAY_MS);
  }

  // ─── 구조 편집본의 원본 비교 ───

  /**
   * 원본 구간과 저장 구간을 출처(source_ids)로 이어진 묶음으로 나눈다(합집합-찾기, union-find).
   * 여러 개 → 하나(병합), 하나 → 여러 개(분할), 그 조합도 순번이나 시각을 맞춰 보지 않고 처리한다.
   * 출처가 없는 추가·삭제 구간은 짐작해서 짝짓지 않고 따로 남긴다.
   * 출력: [{original: [...], saved: [...]}] 시작 시각 순
   */
  function comparisonGroups(original, saved) {
    // parent: 원본은 0..n-1, 저장본은 n..n+m-1 번호를 쓰는 union-find 부모 배열. byId: 원본 구간 id → 번호.
    const parent = Array.from({ length: original.length + saved.length }, (_, index) => index), byId = new Map(original.map((segment, index) => [segment.id, index]));
    // 대표 번호를 찾는다. 지나가며 부모를 한 단계씩 건너뛰게 바꿔(경로 절반화) 다음 찾기를 빠르게 한다.
    function find(index) {
      while (parent[index] !== index) {
        parent[index] = parent[parent[index]];
        index = parent[index];
      }
      return index;
    }
    saved.forEach((segment, index) => {
      for (const id of sources(segment)) {
        const originalIndex = byId.get(id);
        if (originalIndex !== undefined) parent[find(original.length + index)] = find(originalIndex);
      }
    });
    const groups = new Map();
    for (const [list, side, offset] of [[original, 'original', 0], [saved, 'saved', original.length]]) list.forEach((segment, index) => {
      const key = find(offset + index);
      if (!groups.has(key)) groups.set(key, { original: [], saved: [] });
      groups.get(key)[side].push(segment);
    });
    return [...groups.values()].sort((a, b) => (a.saved[0]?.start ?? a.original[0].start) - (b.saved[0]?.start ?? b.original[0].start));
  }

  /**
   * 비교 표의 한쪽 칸. 묶음 전체에 대한 글자 차이(parts)를 구간별로 잘라 각 구간 아래에 나눠 그린다.
   * side: 0 = 원본(바뀐 글자 <del>), 1 = 저장본(<ins>). 구간 사이 구분자 한 글자는 묶음 차이에 속하므로 건너뛴다.
   */
  function comparisonCell(list, side, parts) {
    const cell = node('div', 'diff-cell structural-comparison');
    let part = 0, offset = 0;
    function consume(length, target) {
      while (length > 0 && part < parts.length) {
        const piece = parts[part], size = Math.min(length, piece.text.length - offset);
        if (target) target.append(node(piece.changed ? (side ? 'ins' : 'del') : 'span', '', piece.text.slice(offset, offset + size)));
        length -= size;
        offset += size;
        if (offset === piece.text.length) {
          part++;
          offset = 0;
        }
      }
    }
    for (const [index, segment] of list.entries()) {
      if (index) consume(1);
      const cue = node('div');
      cue.dataset.segment = segment.id;
      cue.append(node('div', 'diff-meta', `${segment.sequence} · ${stamp(segment.start)} → ${stamp(segment.end)}`));
      consume((side ? segment.saved_text : segment.original_text).length, cue);
      cell.append(cue);
    }
    if (!list.length) cell.append(node('p', 'diff-meta', side ? '저장본 구간 없음' : '원본 구간 없음'));
    return cell;
  }

  /**
   * 원본 비교 대화상자를 구조 편집본 방식으로 그린다(AI 원본 ↔ 마지막 저장본, 출처 묶음끼리).
   * 출력: 구조 편집한 결과가 아니면 false(호출한 쪽이 기본 비교를 그림), 그렸으면 true.
   *   바뀐 묶음 행은 state.changed에 모아 '이전/다음 변경' 이동에 쓴다.
   */
  function compare(root) {
    const data = active() ? baseline : state.result;
    if (!data?.structure_edited) return false;
    state.changed = [];
    state.diffIndex = -1;
    $('diff-basis').textContent = 'AI 원본 ↔ 마지막 저장본 · 병합·분할은 원본 출처가 연결된 구간끼리 비교';
    const groups = comparisonGroups(data.original_segments || [], data.segments);
    for (const group of groups) {
      // 원본 쪽은 original_text, 저장본 쪽은 saved_text로 시각·문구 서명을 만들어 묶음이 바뀌었는지 판단한다.
      const signature = (list, side) => JSON.stringify(list.map(segment => [segment.start, segment.end, side ? segment.saved_text : segment.original_text]));
      const changed = signature(group.original, 0) !== signature(group.saved, 1), row = node('div', `diff-row${changed?' changed':''}`);
      row.dataset.originalIds = JSON.stringify(group.original.map(segment => segment.id));
      row.dataset.savedIds = JSON.stringify(group.saved.map(segment => segment.id));
      // 묶음 안 구간 문구를 '\n'으로 이어 한 번에 비교한다. comparisonCell이 이 구분자 한 글자를 건너뛴다.
      const parts = inlineDiff(group.original.map(segment => segment.original_text).join('\n'), group.saved.map(segment => segment.saved_text).join('\n'));
      row.append(comparisonCell(group.original, 0, parts[0]), comparisonCell(group.saved, 1, parts[1]));
      root.append(row);
      if (changed) state.changed.push(row);
    }
    if (!groups.length) root.append(node('p', 'diff-empty', '인식된 자막 구간이 없습니다.'));
    $('diff-count').textContent = `원본 ${(data.original_segments||[]).length}개 · 저장본 ${data.segments.length}개 · 비교 ${groups.length}개 묶음 · 변경 ${state.changed.length}개`;
    $('diff-prev').disabled = $('diff-next').disabled = !state.changed.length;
    $('compare-dialog').showModal();
    return true;
  }

  // 공개 이름. 테스트와 다른 파일이 이 이름으로 부르므로 바꾸지 않는다.
  return {
    begin,
    active,
    dirty,
    cancel,
    accepted,
    payload,
    structureChanged,
    attach,
    toolbar,
    merge,
    split,
    add,
    timeEdit,
    undo,
    refresh,
    changed,
    compare
  };
})();
