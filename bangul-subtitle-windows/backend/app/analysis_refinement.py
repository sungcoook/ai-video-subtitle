"""
analysis_refinement.py - 전역 DP 가 고른 거친 목차 경계를 "기존 자막 시작점" 중 더 알맞은 곳으로 옮긴다.

전체 흐름에서의 위치:
  analysis_boundaries.detect_boundaries → segment_dp(문맥 단위 경계) → refine_boundaries(이 모듈)
    → 자막 인덱스 경계 → chapters 의 owned_segment_ids·start_ms 가 된다.
  화면의 목차 이동 시각과 목차 다운로드 시각이 여기서 정해진 자막 시작 시각이다.
  analysis_generation.title_chapters 도 이 모듈의 discourse·title_scope 를 쓴다.

원칙 (근거: docs/CHAPTER_BOUNDARY_ALIGNMENT_20261027.md "5. 현재 구현 P0"):
  1. 목차 수는 바꾸지 않는다. 새 시각·단어 경계를 만들지 않고 기존 자막 시작점으로만 옮긴다.
  2. 경계마다 ±30초 안의 자막 시작점을 어휘 점수로 줄 세워 최대 8개 후보를 고른다(원래 경계는 항상 포함).
  3. 후보 양쪽 각 180자 문맥을 같은 Harrier 로 한 번에 추가 임베딩해 좌우 의미 차이(contrast)를 더한다.
  4. 최소 30초·600자와 이웃 경계 순서를 지키는(legal) 후보 중, 이동할 근거가 있는(supported) 후보만 본다.
  5. 최고 후보의 점수가 원래 경계보다 refine_min_gain(.30) 이상 높을 때만 옮긴다.
     옮기지 못했는데 원래 경계가 마무리·파편·이어지는 말이면 "검토 필요"로 표시한다.
  점수 계수는 초기 휴리스틱이며 최적값을 실측한 것은 아니다(같은 문서).

의존:
    numpy               - 임베딩 내적
    analysis_validation - fail(코드가 붙은 DomainError)
"""
from bisect import bisect_right
import re
import time

import numpy as np

from .analysis_validation import fail

POLICY = 'cue-boundary-refinement-v1'   # 결과 진단에 남는 보정 정책 이름

# ---------------------------------------------------------------------------
# 담화 정규식 (자막 한 개의 문장을 본다)
# ---------------------------------------------------------------------------

# 문장 앞 군말. 예: "자, 네 그럼 " → 지운 뒤 나머지를 본다
_FILLER = re.compile(r'^(?:(?:자|네|예|음|어|그럼|그러면|일단)[,，.]*\s+)+')
# 순번. 예: "제 3 장", "네 번째", "2." , "1)"
_ORDINAL = re.compile(r'^(?:제\s*\d+\s*[장절부]|[첫두세네다섯여섯일곱여덟아홉열]+\s*번째|\d+\s*[.)번])')
# 다음 주제로 넘어가는 첫머리. 예: "그 다음으로 …", "이제부터 …", "마지막으로 …"
_NEXT = re.compile(r'^(?:(?:그\s*)?다음(?:으로|은)?\s*|이제\s*(?:부터|본격)|지금부터|본격적으로|마지막으로|끝으로)')
# 주제를 소개하는 서술. 예: "… 관절입니다", "알아보겠습니다", "살펴볼"
_INTRO = re.compile(r'입니다|이겠습니다|있습니다|알아보|살펴보|설명하|다루|소개하|배워|살펴볼|알아볼')
# 설명을 마무리하는 서술. 예: "이렇게 살펴봤고요", "이상입니다", "생각하시면 되겠습니다"
_CLOSING = re.compile(r'살펴봤|알아봤|설명했|정리했|배웠|마치겠|이상입니다|감사합니다|생각하시면\s*되겠습니다')
# 앞 말을 잇는 첫머리. 예: "그래서 …", "이처럼 …", "즉 …"
_CONTINUATION = re.compile(r'^(?:그래서|따라서|이처럼|이를|이는|이것|그것|이러한|그리고|하지만|그러나|즉)')
# 말줄임으로 끝나는 파편. 예: "그러니까…", "이게.."
_TRAILING_ELLIPSIS = re.compile(r'(?:\.{2,}|…)$')
# 제목·본문 문자 대조 때 남기는 글자(한글·영문·숫자)
_NOT_LETTER = re.compile(r'[^가-힣A-Za-z0-9]')

# ---------------------------------------------------------------------------
# 점수 계수 (docs/CHAPTER_BOUNDARY_ALIGNMENT_20261027.md 의 점수식, 초기 휴리스틱)
# ---------------------------------------------------------------------------

INTRO_STRENGTH = 1.0            # "다음 + 소개 서술"
TRANSITION_STRENGTH = .65       # "다음 …"만 있음
NUMBERED_INTRO_STRENGTH = .8    # "두 번째 … 입니다"
FRAGMENT_CHARS = 6              # 군말을 뺀 뒤 이보다 짧으면 파편

TRANSITION_WEIGHT = 1.3         # 도입 1.3 × 강도
PAUSE_WEIGHT = .25              # 휴지 0.25 × min(간격 / 1500ms, 1)
PAUSE_FULL_MS = 1500
PREVIOUS_CLOSING_WEIGHT = .20   # 직전 자막이 마무리면 가산
CLOSING_WEIGHT = .8             # 이 자막이 마무리면 감산
CONTINUATION_WEIGHT = .25       # 이어지는 말이면 감산
FRAGMENT_WEIGHT = .5            # 파편이면 감산
SHIFT_WEIGHT = .15              # 이동량 / 탐색 반경 에 대한 감산
CONTRAST_WEIGHT = .35           # 좌우 의미 차이 0.35 × (1 − cosine)

# 이동 근거(supported) 조건
STRONG_INTRO = .8               # 이 강도 이상 도입이면 그 자체로 근거
WEAK_INTRO = .65                # 이 강도 이상이면 휴지·직전 마무리·원경계 파편 중 하나로 보강
SEMANTIC_GAIN = .25             # 의미 차이 증가가 이 이상이고
PAUSE_MS = 750                  # 휴지가 이 이상이면(그리고 파편·마무리·이어짐이 아니면) 근거

# 제목 대표성 검사: 제목 문자의 첫 출현이 max(45초, 구간 길이 18%)보다 늦으면 검토 대상
TITLE_LAG_MIN_MS = 45000
TITLE_LAG_RATIO = .18

_UNCERTAIN_KEYS = ('closing', 'fragment', 'continuation')


# ---------------------------------------------------------------------------
# 어휘 신호
# ---------------------------------------------------------------------------

def discourse(text):
    """자막 한 개 문장의 담화 신호.

    호출: _signals, refine_boundaries, analysis_generation(제목 발췌의 도입 지점 고르기)
    출력: {'transition': 0 | .65 | .8 | 1.0, 'closing': bool, 'continuation': bool,
           'fragment': bool, 'reasons': [근거 문자열]}
    """
    text = _FILLER.sub('', text.strip())
    transition = 0.0
    reasons = []
    if _NEXT.match(text):
        transition = INTRO_STRENGTH if _INTRO.search(text) else TRANSITION_STRENGTH
        reasons.append('topic_introduction' if transition == 1 else 'transition_phrase')
    elif _ORDINAL.match(text) and _INTRO.search(text):
        transition = NUMBERED_INTRO_STRENGTH
        reasons.append('numbered_introduction')
    closing = bool(_CLOSING.search(text))
    continuation = bool(_CONTINUATION.match(text)) and not transition
    fragment = len(text) < FRAGMENT_CHARS or bool(_TRAILING_ELLIPSIS.search(text))
    return dict(transition=transition, closing=closing, continuation=continuation,
                fragment=fragment, reasons=reasons)


def _context(rows, begin, direction, limit):
    """자막 begin 의 왼쪽(direction<0, begin 미포함) 또는 오른쪽(begin 포함) limit 자 문맥.

    자막을 공백 하나로 잇고, 넘치는 끝 자막은 경계에 가까운 쪽만 남도록 자른다.
    """
    parts, size = [], 0
    indexes = range(begin - 1, -1, -1) if direction < 0 else range(begin, len(rows))
    for index in indexes:
        text = rows[index].text.strip()
        separator = int(bool(parts))
        remaining = limit - size - separator
        if remaining <= 0:
            break
        text = text[-remaining:] if direction < 0 else text[:remaining]
        parts.append(text)
        size += len(text) + separator
        if size >= limit:
            break
    if direction < 0:
        parts.reverse()
    return ' '.join(parts)


def _signals(rows, index, original, settings):
    """자막 index 를 경계 후보로 볼 때의 어휘 점수(임베딩 전)와 근거."""
    current, previous = rows[index], rows[index - 1]
    cue = discourse(current.text)
    gap = max(0, current.start_ms - previous.end_ms)
    score = TRANSITION_WEIGHT * cue['transition'] + PAUSE_WEIGHT * min(gap / PAUSE_FULL_MS, 1)
    score += PREVIOUS_CLOSING_WEIGHT * discourse(previous.text)['closing']
    score -= (CLOSING_WEIGHT * cue['closing'] + CONTINUATION_WEIGHT * cue['continuation']
              + FRAGMENT_WEIGHT * cue['fragment'])
    shift = current.start_ms - rows[original].start_ms
    score -= SHIFT_WEIGHT * abs(shift) / max(settings.refine_radius_ms, 1)
    reasons = list(cue['reasons'])
    if gap >= PAUSE_MS:
        reasons.append('speech_pause')
    if cue['closing']:
        reasons.append('closing_utterance')
    if cue['continuation']:
        reasons.append('continuation')
    if cue['fragment']:
        reasons.append('fragment')
    return dict(index=index, lexical_score=score, gap_ms=gap, shift_ms=shift, reasons=reasons)


# ---------------------------------------------------------------------------
# 경계 보정
# ---------------------------------------------------------------------------

def _candidate_groups(rows, original, settings, check, intern):
    """내부 경계마다 후보(최대 refine_max_candidates 개, 원래 경계 포함)와 좌우 문맥 번호를 만든다."""
    groups = []
    for number, at in enumerate(original[1:-1], 1):
        check()
        candidates = [_signals(rows, index, at, settings)
                      for index in range(original[number - 1] + 1, original[number + 1])
                      if abs(rows[index].start_ms - rows[at].start_ms) <= settings.refine_radius_ms]
        candidates.sort(key=lambda candidate: (-candidate['lexical_score'], abs(candidate['shift_ms']),
                                               candidate['index']))
        candidates = candidates[:settings.refine_max_candidates]
        # 원래 경계가 상위 후보에 없으면 마지막 자리를 원래 경계로 바꾼다(비교 기준이 필요하다).
        if not any(candidate['index'] == at for candidate in candidates):
            candidates[-1:] = [_signals(rows, at, at, settings)]
        for candidate in candidates:
            index = candidate['index']
            candidate['left'] = intern(_context(rows, index, -1, settings.refine_context_chars))
            candidate['right'] = intern(_context(rows, index, 1, settings.refine_context_chars))
        groups.append(candidates)
    return groups


def _context_vectors(embedding, texts, check):
    """보정 문맥 임베딩을 받아 검사하고 L2 정규화한다. 잘못되면 EMBEDDING_INVALID 로 실패."""
    raw = embedding.encode(texts, check)
    try:
        vectors = np.asarray(raw, dtype=np.float64)
    except (TypeError, ValueError):
        fail('EMBEDDING_INVALID', '목차 경계 보정 임베딩의 구조를 확인하지 못했습니다.')
    if (vectors.ndim != 2 or len(vectors) != len(texts) or vectors.shape[1] < 1
            or not np.isfinite(vectors).all()):
        fail('EMBEDDING_INVALID', '목차 경계 보정 임베딩의 구조·수치가 유효하지 않습니다.')
    norms = np.linalg.norm(vectors, axis=1)
    if np.any(norms < 1e-12):
        fail('EMBEDDING_INVALID', '목차 경계 보정에 영벡터를 사용할 수 없습니다.')
    vectors /= norms[:, None]
    return vectors


def _supported(candidate, rows, old, previous_contrast, old_cue):
    """이 후보로 옮길 근거가 있는가(원래 경계 자신은 항상 True).

    - 강한 도입(≥ .8), 또는
    - 약한 전환(≥ .65) + (750ms 이상 휴지 | 직전 자막 마무리 | 원래 경계가 파편), 또는
    - 의미 차이 증가 ≥ .25 + 750ms 이상 휴지 + 이 자막이 파편·마무리·이어짐이 아님
    """
    index = candidate['index']
    if index == old:
        return True
    cue = discourse(rows[index].text)
    transition = cue['transition']
    if transition >= STRONG_INTRO:
        return True
    if transition >= WEAK_INTRO and (candidate['gap_ms'] >= PAUSE_MS
                                     or discourse(rows[index - 1].text)['closing']
                                     or old_cue['fragment']):
        return True
    semantic_gain = candidate['contrast'] - previous_contrast
    return (semantic_gain >= SEMANTIC_GAIN and candidate['gap_ms'] >= PAUSE_MS
            and not any(cue[key] for key in ('fragment', 'closing', 'continuation')))


def refine_boundaries(rows, units, bounds, embedding, check, settings):
    """목차 수는 그대로 두고, 각 내부 경계를 ±반경 안의 더 알맞은 자막 시작점으로 옮긴다.

    호출: analysis_boundaries.detect_boundaries (Harrier 를 닫기 전, 같은 모델로 추가 임베딩)
    입력: rows   - 비어 있지 않은 자막 튜플(원래 순서)
          units  - 문맥 단위(자막 튜플의 목록), bounds - segment_dp 의 단위 경계 [0, …, len(units)]
          check  - 취소 확인 콜백
          settings.refine_radius_ms(±30초)·refine_max_candidates(8)·refine_context_chars(180)·
          refine_min_gain(.30)·min_chapter_ms·min_chapter_chars
    출력: (자막 인덱스 경계 [0, …, len(rows)], report)
          report 는 결과 JSON semantic_boundaries.refinement 로 저장된다(경계별 후보·점수·채택 여부·
          검토 필요). 후보 원문(left/right 문맥)은 넣지 않는다.
    생략: 목차가 하나, 반경 0, 모든 단위가 자막 한 개면 추가 임베딩 없이 status='not_needed'.
    실패: 임베딩 이상 → EMBEDDING_INVALID, 결과 순서·범위 이상 → PARTITION_INVALID.
    """
    began = time.perf_counter()
    # ── 1. 단위 경계 → 자막 인덱스 경계 ──
    unit_offsets = [0]
    for unit in units:
        unit_offsets.append(unit_offsets[-1] + len(unit))
    original = [unit_offsets[at] for at in bounds]
    report = dict(policy=POLICY, radius_ms=settings.refine_radius_ms,
                  max_candidates=settings.refine_max_candidates, embedding_inputs=0,
                  adjustments=[], needs_review=False)
    if (len(bounds) <= 2 or settings.refine_radius_ms == 0
            or all(len(unit) == 1 for unit in units)):
        report.update(status='not_needed', seconds=time.perf_counter() - began)
        return original, report

    # ── 2. 후보와 좌우 문맥(같은 문자열은 한 번만 인코딩) ──
    texts, text_index = [], {}

    def intern(text):
        if text not in text_index:
            text_index[text] = len(texts)
            texts.append(text)
        return text_index[text]

    groups = _candidate_groups(rows, original, settings, check, intern)

    # ── 3. 추가 임베딩 ──
    vectors = _context_vectors(embedding, texts, check)
    report['embedding_inputs'] = len(texts)
    chosen = list(original)
    # 자막 사이 공백 1자를 포함한 누적 글자 수(마지막 공백은 legal 에서 1을 빼서 맞춘다)
    char_prefix = [0]
    for row in rows:
        char_prefix.append(char_prefix[-1] + len(row.text.strip()) + 1)

    def legal(begin, end):
        """자막 begin..end-1 이 최소 길이·글자를 채우는 목차가 되는가."""
        return (begin < end
                and rows[end - 1].end_ms - rows[begin].start_ms >= settings.min_chapter_ms
                and char_prefix[end] - char_prefix[begin] - 1 >= settings.min_chapter_chars)

    # ── 4. 경계마다 최종 점수·합법성·근거를 매기고 채택 여부를 정한다 ──
    for number, candidates in enumerate(groups, 1):
        check()
        old = original[number]
        for candidate in candidates:
            contrast = 1 - float(np.dot(vectors[candidate['left']], vectors[candidate['right']]))
            candidate['contrast'] = float(np.clip(contrast, 0, 2))
            candidate['score'] = candidate['lexical_score'] + CONTRAST_WEIGHT * candidate['contrast']
            index = candidate['index']
            # 왼쪽 경계는 이미 보정된 값(chosen), 오른쪽은 아직 원래 값으로 검사한다.
            candidate['legal'] = index == old or (legal(chosen[number - 1], index)
                                                  and legal(index, chosen[number + 1]))
        previous = next(candidate for candidate in candidates if candidate['index'] == old)
        old_cue = discourse(rows[old].text)
        for candidate in candidates:
            candidate['supported'] = _supported(candidate, rows, old, previous['contrast'], old_cue)
        best = max((candidate for candidate in candidates if candidate['legal'] and candidate['supported']),
                   key=lambda candidate: (candidate['score'], -abs(candidate['shift_ms']),
                                          -candidate['index']))
        gain = best['score'] - previous['score']
        accepted = best['index'] != old and gain >= settings.refine_min_gain
        if accepted:
            chosen[number] = best['index']
        new = chosen[number]
        uncertain = not accepted and any(old_cue[key] for key in _UNCERTAIN_KEYS)
        report['needs_review'] |= bool(uncertain)
        if accepted:
            status = 'adjusted'
        elif uncertain:
            status = 'needs_review'
        else:
            status = 'kept'
        report['adjustments'].append(dict(
            boundary=number, original_cue_id=rows[old].id, original_start_ms=rows[old].start_ms,
            cue_id=rows[new].id, start_ms=rows[new].start_ms,
            shift_ms=rows[new].start_ms - rows[old].start_ms, gain=float(gain),
            needs_review=bool(uncertain),
            status=status,
            candidates=[{key: value for key, value in candidate.items() if key not in ('left', 'right')}
                        for candidate in candidates]))

    # ── 5. 결과 검사와 요약 상태 ──
    if chosen != sorted(set(chosen)) or chosen[0] != 0 or chosen[-1] != len(rows):
        fail('PARTITION_INVALID', '보정한 목차 경계의 순서·범위를 확인할 수 없습니다.')
    if report['needs_review']:
        status = 'needs_review'
    elif chosen != original:
        status = 'adjusted'
    else:
        status = 'kept'
    report.update(status=status, seconds=time.perf_counter() - began)
    return chosen, report


# ---------------------------------------------------------------------------
# 제목 대표성 검사
# ---------------------------------------------------------------------------

def _compact(text):
    return _NOT_LETTER.sub('', text).casefold()


def title_scope(title, rows):
    """제목 글자가 구간 안에서 처음 나오는 시각이 너무 늦은지 본다(경고일 뿐, 의미 판정이 아니다).

    호출: analysis_generation.title_chapters (제목 생성 직후)
    입력: title - 생성된 제목, rows - 그 목차가 소유한 자막(원래 순서)
    출력: {'status': 'unverified' | 'no_literal_anchor' | 'anchored' | 'late_title_anchor',
           'needs_review': bool, 'first_mention_ms', 'lag_ms', 'threshold_ms'}
          late_title_anchor 이면 제목 생성기가 더 넓은 제목을 한 번 다시 요청한다.
    주의: 공백·문장부호를 지우고 이어 붙여 찾으므로 자막 사이에 나뉜 단어도 찾는다.
          위치는 그 글자가 들어 있는 자막의 시작 시각이다. 동의어·넓은 제목은 확인하지 못한다.
    """
    needle = _compact(title)
    if not rows or len(needle) < 2:
        return dict(status='unverified', needs_review=False)
    parts, ends, size = [], [], 0
    for row in rows:
        value = _compact(row.text)
        parts.append(value)
        size += len(value)
        ends.append(size)
    at = ''.join(parts).find(needle)
    if at < 0:
        return dict(status='no_literal_anchor', needs_review=False)
    first = rows[bisect_right(ends, at)].start_ms
    lag = first - rows[0].start_ms
    threshold = max(TITLE_LAG_MIN_MS, round((rows[-1].end_ms - rows[0].start_ms) * TITLE_LAG_RATIO))
    late = lag > threshold
    return dict(status='late_title_anchor' if late else 'anchored', needs_review=late,
                first_mention_ms=first, lag_ms=lag, threshold_ms=threshold)
