/*
 * quality-analysis.js - 저장된 자막을 읽기만 하는 규칙 기반 품질 검사(공백·짧은/긴 표시·읽기 속도·반복·시간·깨진 문자).
 *
 * 화면 렌더링 없음. 오디오·모델 호출·자막 수정 없음. 결과는 "확인해 볼 후보"이지 오류 판정이 아니다.
 * 테스트 계약: tests/test_quality_garbled.cjs가 이 파일을 {window:{}}만 주고 실행한다.
 *   그래서 로드할 때 DOM이나 다른 전역에 접근하면 안 된다.
 * 다른 파일과의 연결 (window.SubtitleQuality):
 *   analyze(segments, videoDuration) - segment-editor.js가 편집 화면의 공백 행·경고 표시에 쓴다.
 *   LIMITS.gapSeconds - segment-editor.js가 공백 행을 넣는 기준으로 쓴다.
 *   suspicious(text) - 깨진 문자 판정. 호출처는 analyze와 transcript.js garbledWarning이다(테스트도 직접 부른다).
 *   whitebox-frontend.spec.cjs도 analyze 결과(후보 id·이유·개수)를 고정한다.
 * 왜 따로 있는가: 순수 계산이라 DOM 없이 Node vm에서 검사할 수 있게 화면 코드(segment-editor.js)와 분리했다.
 *   서버 API를 부르지 않고, 다른 파일의 함수도 부르지 않는다.
 * 전체 흐름에서의 위치: 처리(STT·분할)가 끝나 저장된 자막을 사람이 검토할 때 화면에서만 쓰는 보조 판정.
 * 시간 단위는 모두 초(소수)다.
 */
'use strict';
window.SubtitleQuality = (() => {
  // 검사 기준값. 경험적으로 정한 값이며 근거 문서가 따로 없다(검증: test_quality_garbled.cjs는 깨진 문자만 고정).
  const LIMITS = Object.freeze({
    gapSeconds: 10, // 이 이상 자막이 없으면 공백 후보
    shortSeconds: 1, // 표시 시간이 이보다 짧으면 후보
    longSeconds: 7, // 표시 시간이 이보다 길면 후보
    cps: 18, // 초당 글자 수(Characters Per Second) 상한
    minCpsCharacters: 10, // 공백 뺀 글자가 이보다 적으면 CPS 검사를 하지 않는다
    minRepeatCharacters: 8, // 반복 검사 최소 글자 수
    unspacedRepeatCharacters: 16, // 띄어쓰기 없는 문구는 이만큼 길어야 반복으로 본다
    repeatGapSeconds: 2, // 앞 자막과 이 간격 안에 같은 문구가 오면 반복 후보
    overlapToleranceSeconds: .1, // 시간 겹침·영상 길이 초과 허용 오차
    gapLeadSeconds: .5 // 공백 후보로 이동할 때 공백 시작보다 이만큼 앞에서 재생
  });
  // 후보 유형 → 화면 문구. 키는 analyze 결과의 reasons[].type과 counts 키가 된다(segment-editor.js가 그대로 표시).
  const TYPES = Object.freeze({
    gap: '자막 공백 확인 필요',
    short: '표시 시간이 짧은 자막',
    long: '표시 시간이 긴 자막',
    cps: '읽기 부담이 높은 자막',
    repeat: '동일 문구 반복 확인 필요',
    time: '시간 정보 확인 필요',
    garbled: '문자 확인 필요'
  });

  /** 비교용으로 유니코드 정규화(NFC)하고 연속 공백을 하나로 줄인다. */
  function normalized(text) {
    return String(text ?? '').normalize('NFC').replace(/\s+/gu, ' ').trim();
  }

  /**
   * 깨진 문자로 의심되는 부분이 있으면 안내 문구를, 없으면 ''을 돌려준다.
   * 기준: 대체 문자(U+FFFD) 또는 히브리·아랍·키릴 문자가 2자 이상 연속.
   *   한글·영문·수학 기호는 표시하지 않는다(테스트 고정).
   */
  function suspicious(text) {
    const value = String(text ?? '');
    if (value.includes('\uFFFD')) return '표시할 수 없는 문자가 있습니다. 원문과 음성을 확인해주세요.';
    // 히브리(0590-05FF)·아랍(0600-06FF)·키릴(0400-04FF) 범위 글자가 두 개 이어지면 STT가 다른 언어로 잘못 들었을 수 있다.
    if (/[\u0590-\u05ff\u0600-\u06ff\u0400-\u04ff]{2}/u.test(value)) return '다른 문자 체계가 포함되어 있습니다. 정상 외국어일 수도 있습니다.';
    return '';
  }

  /**
   * 자막 목록 전체를 검사한다.
   * 입력: segments - [{id, start: 초, end: 초, saved_text}] (시간 순서), videoDuration - 영상 길이(초)
   * 출력: {total, candidates, counts}
   *   candidates - [{id: 'gap:n'|'cue:n', segmentId, start, end, targetTime: 이동할 재생 위치(초), reasons: [{type, label, detail}]}]
   *   counts - 유형별 후보 수
   * frontier: 지금까지 본 유효 자막 중 가장 늦게 끝나는 것. 겹침·공백은 바로 앞 자막이 아니라 이것과 비교한다
   *   (긴 자막 안에 짧은 자막이 들어 있는 경우도 잡기 위해).
   */
  function analyze(segments, videoDuration) {
    const candidates = [];
    const counts = Object.fromEntries(Object.keys(TYPES).map(type => [type, 0]));
    let previous = null, frontier = null; // previous: 바로 앞 자막 {start, end, text, valid}, frontier: {end, id}
    for (let index = 0; index < segments.length; index++) {
      const segment = segments[index];
      const start = segment.start, end = segment.end, text = normalized(segment.saved_text);
      // Array.from으로 세야 서로게이트 쌍(이모지 등)을 한 글자로 센다.
      const characters = Array.from(text).length; // 공백 포함 글자 수(CPS 계산용)
      const visible = Array.from(text.replace(/\s/gu, '')).length; // 공백 뺀 글자 수(검사 대상 여부 판단용)
      const finite = Number.isFinite(start) && Number.isFinite(end);
      const duration = finite ? end - start : NaN;
      const valid = finite && start >= 0 && duration > 0;
      const reasons = [];
      // 같은 유형 이유는 자막 하나에 한 번만 넣는다(겹침·순서 오류가 동시에 나도 'time' 하나).
      const add = (type, detail) => {
        if (!reasons.some(reason => reason.type === type)) reasons.push({ type, label: TYPES[type], detail });
      };
      const issue = suspicious(text);
      if (issue) add('garbled', issue);
      if (!valid) add('time', '시작·종료 시각 또는 0초 이하 구간을 확인해주세요.');
      if (valid) {
        if (Number.isFinite(videoDuration) && videoDuration > 0 && end > videoDuration + LIMITS.overlapToleranceSeconds) add('time', '영상 길이를 초과하는 종료 시각입니다.');
        if (previous?.valid && start < previous.start) add('time', '앞선 자막보다 시작 시각이 이릅니다.');
        if (frontier && start < frontier.end - LIMITS.overlapToleranceSeconds) add('time', `앞선 자막과 ${LIMITS.overlapToleranceSeconds}초를 초과하여 시간이 겹칩니다.`);
        // 공백은 자막 하나에 붙는 이유가 아니라 별도 후보로 넣는다.
        if (frontier && start - frontier.end >= LIMITS.gapSeconds) {
          candidates.push({
            id: 'gap:' + index,
            segmentId: frontier.id,
            start: frontier.end,
            end: start,
            targetTime: Math.max(0, frontier.end - LIMITS.gapLeadSeconds),
            reasons: [{
              type: 'gap',
              label: TYPES.gap,
              detail: `${(start-frontier.end).toFixed(1)}초 동안 자막이 없습니다. 무음·화면 전환·인식 누락을 구별할 수 없습니다.`
            }]
          });
          counts.gap++;
        }
        if (duration < LIMITS.shortSeconds) add('short', `표시 시간 ${duration.toFixed(2)}초 · 짧은 발화일 수도 있습니다.`);
        if (duration > LIMITS.longSeconds) add('long', `표시 시간 ${duration.toFixed(2)}초 · 긴 설명은 정상일 수도 있습니다.`);
        if (visible >= LIMITS.minCpsCharacters && characters / duration > LIMITS.cps) add('cps', `공백 포함 ${characters}자 / ${duration.toFixed(2)}초 = ${(characters/duration).toFixed(1)} CPS`);
        // 반복: 앞 자막과 시간 순서가 맞고 간격이 짧으며 전체 문구가 같을 때. 짧은 맞장구를 빼려고 글자 수 하한을 두고,
        // 띄어쓰기가 없는 문구는 우연히 같을 수 있어 더 긴 길이를 요구한다.
        if (previous?.valid && start >= previous.start && start - previous.end <= LIMITS.repeatGapSeconds && text === previous.text && visible >= LIMITS.minRepeatCharacters && (text.includes(' ') || visible >= LIMITS.unspacedRepeatCharacters)) add('repeat', '인접 자막의 전체 문구가 같습니다. 의도적인 반복인지 영상과 대조해주세요.');
      }
      if (reasons.length) {
        candidates.push({
          id: 'cue:' + index,
          segmentId: segment.id,
          start: finite ? start : null,
          end: finite ? end : null,
          targetTime: Number.isFinite(start) && start >= 0 ? start : frontier?.end || 0, // 시작 시각이 잘못됐으면 앞 유효 자막 끝(없으면 0)으로 이동
          reasons
        });
        for (const reason of reasons) counts[reason.type]++;
      }
      // 시간이 잘못된 자막은 frontier에 넣지 않아 뒤 자막의 겹침·공백 판정을 흐리지 않게 한다.
      if (valid && (!frontier || end > frontier.end)) frontier = { end, id: segment.id };
      previous = { start, end, text, valid };
    }
    return { total: segments.length, candidates, counts };
  }

  return { LIMITS, analyze, suspicious };
})();
