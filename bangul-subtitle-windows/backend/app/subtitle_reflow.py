"""
subtitle_reflow.py - 잘게 쪼개졌거나 너무 긴 자막을, 원문 문자와 실제 발화 시각만으로 읽기 좋게 다시 묶는다.

전체 흐름에서의 위치:
  STT 직후: segmentation.segment_subtitles(mode='auto'|'adaptive') → readable_regroup → 표시·편집용 자막
            (인식 원본 recognition_originals 는 그대로 두고, audit 은 outputs/segmentation_metadata 에 저장)
  검토 화면: '자막 자동 정리' → subtitle_reflow_preview.preview_reflow → readable_regroup (미리보기만)
  store: quality·fragmented_indices 로 현재 저장본의 분할 품질을 계산해 '분할 검토 필요'를 표시한다.

원칙 (SEGMENTATION_REPAIR_20261026):
  1. 모델 구간은 인식 단위일 뿐 읽기 좋은 자막이라는 약속이 아니다.
  2. 원문 문자 span 을 빠짐·중복·변형 없이 쓴다. 다른 원본 구간 사이에 공백 한 칸만 넣는다.
  3. 시각은 원본 구간·단어의 실제 경계만 쓴다. 비례 보간하지 않는다.
  4. 화자 정보가 없다는 것을 같은 화자라는 증거로 쓰지 않는다. 알려진 화자 전환·대화 표시·
     1.2초 이상 휴지·단답·숫자 세기는 강한 경계로 지킨다.
  5. 안전한 후보가 없으면 원래 구간을 유지하고 '검토 필요'로 표시한다.

알고리즘:
  1. 재구성 대상 고르기: 반복되는 짧은 1~2어절 구간(fragmented_indices), 8초·48자 초과 구간,
     (adaptive 모드) 짧고 빠른 구간, 그리고 그 이웃 중 강한 경계가 아닌 것.
  2. 대상이 연속된 묶음(최대 1,200자)마다 단어를 원자(atom)로 나누고,
     Kiwi 문장 끝·어미·수식 관계와 휴지로 경계 비용을 매긴다(_boundaries).
  3. 동적 계획법(_partition)으로 원자 열을 자막들로 나누는 최소 비용 분할을 찾는다.
  4. 후보가 원문 계약(validate_candidate)과 품질 한도(읽기 속도·긴 자막 수·최대 길이)를
     악화시키지 않을 때만 채택하고, 아니면 원본을 유지하며 이유를 audit 에 남긴다.
  5. 그래도 홀로 남은 짧은 자막을 앞뒤 자막에 붙인다(_absorb_short_cues).

의존:
    adaptive_segmentation - metrics, source_digest, validate_candidate, validate_timeline,
                            _dialogue_marker, _language (테스트가 subtitle_reflow._language 를 patch)
    sentence_segmentation - timed_units, is_protected_pair
    diagnostics           - exception_frames (후보 거부 위치 기록)
"""
import bisect
import logging
import math
import re
from copy import deepcopy

from . import sentence_segmentation as language
from .adaptive_segmentation import (_dialogue_marker, _language, metrics, source_digest,
                                    validate_candidate, validate_timeline)
from .diagnostics import describe, exception_frames

# ---------------------------------------------------------------------------
# 정책과 한도 (근거: docs/SEGMENTATION_REPAIR_20261026.md)
# ---------------------------------------------------------------------------

POLICY = 'readable-cues-v3'   # 체크포인트 identity·audit 에 들어간다. 규칙을 바꾸면 이름도 바꾼다
AUDIT_VERSION = 2
MAX_SECONDS = 8.0             # 자막 최대 길이(초)
MAX_CHARS = 48                # 자막 최대 글자 수(24자×2줄 대리 지표, 실제 두 줄 보증 아님)
MAX_BLOCK_CHARS = 1200        # 한 번에 재구성하는 연속 묶음의 최대 글자 수(분석 비용 제한)
LONG_PAUSE = 1.2              # 이 이상 쉬면 강한 경계(초)
READING_CPS = 18              # 검토 화면이 '읽기 속도 높음'으로 보는 값. 새 후보의 상한
PREFERRED_CPS = 12            # 비용상 선호하는 읽기 속도(자/초). 엄격한 상한으로 쓰면 블록 전체가 거절됨이 관측됨
PREFERRED_SECONDS = 4         # 비용상 선호하는 자막 길이(초)
CPS_SLACK = .5                # 원래 최대 읽기 속도가 상한보다 높으면 그 값+0.5 까지 허용
STRONG_PAUSE = .35            # 이 이상 쉬면 경계 비용을 크게 낮추고, 이웃 끌어오기를 막는다(초)
LIGHT_PAUSE = .15             # 이 이상 쉬면 경계 비용을 조금 낮춘다(초)
TIME_TOLERANCE = .001         # 길이 비교 허용 오차(초)
MAX_CUE_ATOMS = 128           # DP 에서 자막 하나가 품을 수 있는 최대 원자 수(계산량 제한)
MIN_CPS_CHECK_CHARS = 10      # 이보다 짧은 자막은 읽기 속도 높음으로 세지 않는다

# 과분할 패턴 감지 (ENGINEERING 5.3: 4개 창에서 75% 이상이 짧은 1~2어절, 중앙 길이 1.8초 미만)
FRAGMENT_WINDOW = 4
FRAGMENT_SHARE = .75
FRAGMENT_MEDIAN_SECONDS = 1.8
FRAGMENT_MAX_GAP = .6         # 창 안 이웃 간 휴지가 이보다 길면 과분할로 보지 않는다(경험값)
FRAGMENT_SMALL_CHARS = 16     # '짧은 구간'의 글자 수 한도(경험값)
COUNTDOWN_MIN_RUN = 3         # 숫자 세기가 이만큼 이어지면 보호한다
FAST_SHORT_SECONDS = 2        # adaptive: 이보다 짧고 PREFERRED_CPS 보다 빠르면 재구성 대상

# 홀로 남은 짧은 자막 붙이기(_absorb_short_cues). 실측 근거: ENGINEERING 8.2
SHORT_CUE_CHARS = 10          # 공백을 뺀 글자 수가 이 이하면 짧은 자막. 5자는 줄어드는 양이 너무 적었다
SHORT_CUE_SECONDS = 1.0       # 이보다 짧게 표시되면 짧은 자막
SHORT_CUE_MAX_GAP = STRONG_PAUSE   # 이 이상 쉬면 따로 한 말로 보고 붙이지 않는다

# 예: "하나", "3!", "십…" — 숫자 세기 첫 어절
COUNT = re.compile(r'^(?:하나|둘|셋|넷|다섯|여섯|일|이|삼|사|오|육|칠|팔|구|십|\d+)[.!?,…]*$')
# 예: "네.", "감사합니다!" — 단독 응답은 이웃과 합치지 않는다
RESPONSE = re.compile(r'^(?:네|예|아니요|아뇨|맞아요|그렇죠|그렇군요|감사합니다|고맙습니다)[.!?。！？…]*$')
# 예: "끝났습니다.", "정말요?”" — 문장 부호로 끝남
TERMINAL = re.compile(r'[.!?。！？]["\'”’)]*\s*$')
# 예: "것이", "수 있다", "있습니다" — 앞말에 기대는 의존 명사·보조 용언으로 시작함
DEPENDENT = re.compile(r'^(?:것|수|줄|바|때|데|듯|만큼|뿐|중|있습니다|없습니다|않습니다)(?:\s|[.!?,]|$)')
_COUNTDOWN_TAIL = re.compile(r'(?:시작|출발|끝)[.!?…]*')   # "셋 시작!" 의 뒷말
_NEGATION_LEFT = re.compile(r'(?:지|수)\s*$')              # "하지 | 않다", "할 수 | 없다"
_NEGATION_RIGHT = re.compile(r'^(?:않|못하|있|없)')
INTENSIFIERS = ('바로', '아주', '매우', '상당히')           # 뒤 말과 붙여 두는 부사
PUNCTUATION_TAGS = ('SF', 'SP', 'SS', 'SE', 'SO', 'SW', 'W_')

FAILURE_CODES = {'Reading speed would worsen': 'READING_SPEED_REGRESSION',
                 'Long subtitle limits would worsen': 'READABLE_LIMIT_REGRESSION'}


# ---------------------------------------------------------------------------
# 품질 지표와 과분할 감지 (store 도 쓴다)
# ---------------------------------------------------------------------------

def quality(cues):
    """자막 목록의 분할 품질 지표. audit 의 before/after 와 검토 화면 '분할 검토 필요' 표시에 쓰인다."""
    durations = [float(cue['end'] - cue['start']) for cue in cues]
    return dict(count=len(cues), short_under_1s=sum(duration < 1 for duration in durations),
                at_most_two_words=sum(len(cue['text'].split()) <= 2 for cue in cues),
                long_over_8s=sum(duration > MAX_SECONDS + TIME_TOLERANCE for duration in durations),
                long_over_48chars=sum(len(cue['text']) > MAX_CHARS for cue in cues),
                high_reading_speed=sum(metrics(cue)['cps'] > READING_CPS
                                       and len(cue['text']) >= MIN_CPS_CHECK_CHARS for cue in cues),
                peak_cps=max((metrics(cue)['cps'] for cue in cues), default=0))


def fragmented_indices(sources):
    """과분할 패턴에 속한 자막 번호 집합. 홀로 있는 정상적인 한 단어 응답은 고르지 않는다.

    FRAGMENT_WINDOW 개씩 미끄러지는 창마다: 강한 경계·긴 휴지가 없고, 짧은 구간이 75% 이상이며,
    중앙 길이가 1.8초 미만이면 창 전체를 고른다. 숫자 세기 구간은 제외한다.
    """
    result = set()
    protected = _countdown_indices(sources)
    for begin in range(max(0, len(sources) - FRAGMENT_WINDOW + 1)):
        items = sources[begin:begin + FRAGMENT_WINDOW]
        if any(index in protected for index in range(begin, begin + FRAGMENT_WINDOW)):
            continue
        if any(_hard_boundary(left, right) or right['start'] - left['end'] > FRAGMENT_MAX_GAP
               for left, right in zip(items, items[1:])):
            continue
        small = sum(len(cue['text'].split()) <= 2 and len(cue['text']) <= FRAGMENT_SMALL_CHARS
                    for cue in items)
        durations = sorted(cue['end'] - cue['start'] for cue in items)
        required = math.ceil(FRAGMENT_WINDOW * FRAGMENT_SHARE)
        if small >= required and durations[len(durations) // 2] < FRAGMENT_MEDIAN_SECONDS:
            result.update(range(begin, begin + FRAGMENT_WINDOW))
    return result


# ---------------------------------------------------------------------------
# 재구성 입구
# ---------------------------------------------------------------------------

def readable_regroup(sources, duration=None, report=None, *, mode='adaptive', analyzer=None):
    """자동·가독성 방식의 표시용 자막을 만든다.

    호출: segmentation(mode='auto'·'adaptive', 지연 import), adaptive_regroup, preview_reflow
    입력: sources - 원본 자막 [{'start': 초, 'end': 초, 'text', 'words'?, 'speaker_id'?}]
          duration - 영상 길이(초, None 이면 길이 검사 생략), report - audit 을 채워 받을 사전
          mode - 'auto' 또는 'adaptive'(짧고 빠른 구간도 대상), analyzer - 테스트용 Kiwi 대체물
    출력: (cues, timing, note)
          cues   - 바뀐 묶음은 source_spans 를 가진 새 자막, 나머지는 원본 사본
          timing - '<mode>-reflow' / 'adaptive-original' / 'original'
          note   - 화면 안내 문구 또는 None
          report - audit v2 (정책·원본 해시·before/after 지표·묶음별 결정과 거부 이유)
    주의: 입력 sources 는 바꾸지 않는다. 마지막에 전체 출력을 원본 계약으로 다시 검증한다.
    """
    validate_timeline(sources, duration)
    fragments = fragmented_indices(sources)
    countdown = _countdown_indices(sources)
    selected = _select_sources(sources, mode, fragments, countdown)

    # ── 1. 대상 묶음마다 후보를 만들고 채택 여부를 결정 ──
    outputs, coverage, decisions = [], [], []
    keep_apart = set(countdown)   # 붙이지 않을 원본 번호: 숫자 세기, 분석에 실패해 원본을 유지한 묶음
    index = 0
    while index < len(sources):
        if index not in selected:
            outputs.append(deepcopy(sources[index]))
            coverage.append(_whole_source(sources, index))
            index += 1
            continue
        indices = _damaged_run(sources, index, selected, fragments)
        stop = indices[-1] + 1
        original = sources[index:stop]
        candidate, reason, failure = _repair_run(sources, indices, original, outputs[-1:],
                                                 sources[stop:stop + 1], duration, analyzer)
        changed = bool(candidate and [(cue['start'], cue['end'], cue['text']) for cue in candidate]
                       != [(cue['start'], cue['end'], cue['text']) for cue in original])
        if not changed:
            if candidate and (quality(original)['long_over_8s'] or quality(original)['long_over_48chars']):
                reason = 'reliable_word_times_or_safe_boundary_unavailable'
            outputs.extend(deepcopy(original))
            for source_index in indices:
                coverage.append(_whole_source(sources, source_index))
        else:
            outputs.extend(candidate)
            coverage.extend(candidate)
        decisions.append(_decision(indices, original, candidate, changed, reason, failure))
        if failure:
            keep_apart.update(indices)
        index = stop
    _absorb_short_cues(sources, outputs, coverage, decisions, keep_apart)

    # ── 2. 전체 출력 재검증과 audit ──
    validate_timeline(outputs, duration)
    if sources:
        validate_candidate(sources, list(range(len(sources))), coverage, duration)
    remaining = fragmented_indices(outputs)
    before, after = quality(sources), quality(outputs)
    applied = sum(decision['action'] != 'keep' for decision in decisions)
    needs_review = bool(remaining or after['long_over_8s'] or after['long_over_48chars']
                        or after['high_reading_speed']
                        or any(decision['reason'].startswith('kept_') for decision in decisions))
    if needs_review:
        status = 'needs_review'
    elif applied:
        status = 'adjusted'
    else:
        status = 'unchanged'
    audit = dict(version=AUDIT_VERSION, policy=POLICY, mode=mode, source_digest=source_digest(sources),
                 source_count=len(sources), viewing_quality='human_review_pending',
                 text_integrity='exact_source_spans', duration_checked=duration is not None,
                 point_word_times=sum(1 for source in sources for word in source.get('words', [])
                                      if word['start'] == word['end']),
                 applied=applied, reviewed=len(decisions), status=status, needs_review=needs_review,
                 fragmented_source_count=len(fragments), fragmented_output_count=len(remaining),
                 before=before, after=after, decisions=decisions)
    if report is not None:
        report.update(audit)

    # ── 3. 화면 표시용 timing·안내 ──
    if applied:
        timing = mode + '-reflow'
    elif mode == 'adaptive':
        timing = mode + '-original'
    else:
        timing = 'original'
    note = f'자막 구간 {len(sources)}개 → {len(outputs)}개 · {applied}곳 재구성.' if applied else ''
    if needs_review:
        note += ' 안전하게 정리하지 못한 구간이 있어 원문과 시각을 확인해주세요.'
    return outputs, timing, note.strip() or None


# ---------------------------------------------------------------------------
# 대상 고르기
# ---------------------------------------------------------------------------

def _speaker_boundary(left, right):
    left_speaker, right_speaker = left.get('speaker_id'), right.get('speaker_id')
    return bool((left_speaker or right_speaker) and left_speaker != right_speaker)


def _hard_boundary(left, right):
    """두 자막 사이가 강한 경계인지: 긴 휴지·화자 전환·대화 표시·단독 응답."""
    return (right['start'] - left['end'] >= LONG_PAUSE or _speaker_boundary(left, right)
            or _dialogue_marker(left['text']) or _dialogue_marker(right['text'])
            or bool(RESPONSE.fullmatch(left['text'].strip()) or RESPONSE.fullmatch(right['text'].strip())))


def _countdown_indices(sources):
    """'하나 / 둘 / 셋 시작' 처럼 숫자 세기가 3개 이상 이어진 자막 번호. 재구성하지 않고 그대로 둔다."""
    protected = set()
    run = []
    for index, source in enumerate(sources):
        parts = source['text'].strip().split(maxsplit=1)
        matches = bool(parts and COUNT.fullmatch(parts[0])
                       and (len(parts) == 1 or _COUNTDOWN_TAIL.fullmatch(parts[1])))
        if not matches or (run and (source['start'] - sources[run[-1]]['end'] >= LONG_PAUSE
                                    or _speaker_boundary(sources[run[-1]], source))):
            if len(run) >= COUNTDOWN_MIN_RUN:
                protected.update(run)
            run = []
        if matches:
            run.append(index)
    if len(run) >= COUNTDOWN_MIN_RUN:
        protected.update(run)
    return protected


def _select_sources(sources, mode, fragments, countdown):
    """재구성 대상 번호 집합: 과분할 + 너무 긴 구간 + (adaptive) 짧고 빠른 구간 + 붙일 이웃 − 숫자 세기."""
    selected = set(fragments)
    for index, source in enumerate(sources):
        measure = metrics(source)
        if measure['characters'] > MAX_CHARS or measure['duration'] > MAX_SECONDS:
            selected.add(index)
        if (mode == 'adaptive' and measure['cps'] > PREFERRED_CPS and measure['duration'] < FAST_SHORT_SECONDS
                and index not in countdown):
            selected.add(index)
    # 맺음말이 홀로 남지 않도록, 강한 경계가 아니고 가까운 이웃 구간을 함께 묶는다.
    for index in sorted(selected.copy()):
        for neighbor in (index - 1, index + 1):
            if 0 <= neighbor < len(sources) and neighbor not in countdown:
                first, second = sorted((index, neighbor))
                if (not _hard_boundary(sources[first], sources[second])
                        and sources[second]['start'] - sources[first]['end'] < STRONG_PAUSE):
                    selected.add(neighbor)
    selected -= countdown
    return selected


def _oversized(source):
    return source['end'] - source['start'] > MAX_SECONDS or len(source['text']) > MAX_CHARS


def _damaged_run(sources, begin, selected, fragments):
    """begin 부터 이어지는 재구성 묶음의 원본 번호 목록. 강한 경계·1,200자에서 멈춘다.

    단어 시각이 있는 긴 구간은 혼자서도 고칠 수 있다. 그 안의 위험한 단어 하나 때문에 이웃 문장
    여러 개가 함께 거절되지 않도록, 과분할이 아닌 긴 구간과는 묶지 않는다.
    """
    indices = [begin]
    size = len(sources[begin]['text'])
    index = begin + 1
    while (index < len(sources) and index in selected
           and not _hard_boundary(sources[index - 1], sources[index])
           and size + len(sources[index]['text']) + 1 <= MAX_BLOCK_CHARS):
        if (index - 1 not in fragments and index not in fragments
                and (_oversized(sources[index - 1]) or _oversized(sources[index]))):
            break
        indices.append(index)
        size += len(sources[index]['text']) + 1
        index += 1
    return indices


# ---------------------------------------------------------------------------
# 후보 만들기와 채택 판단
# ---------------------------------------------------------------------------

def _repair_run(sources, indices, original, previous_output, next_source, duration, analyzer):
    """묶음 하나의 재구성 후보를 만들고 검증한다. 실패하면 (None, 'kept_<예외>', 오류 기록).

    채택 조건: 원문 계약 통과, 앞뒤 자막과 시간표가 이어짐, 최대 읽기 속도가 상한을 넘지 않음,
              긴 자막 수와 최대 길이·글자 수가 원본보다 나빠지지 않음.
    """
    reason = 'measured_boundaries_and_language'
    try:
        atoms = [atom for source_index in indices for atom in _atoms(sources[source_index], source_index)]
        # 단독 응답·대화 표시는 _boundaries 에서 강한 경계가 되어 이웃 발화와 합쳐지지 않는다.
        reading_limit = max(READING_CPS, quality(original)['peak_cps'] + CPS_SLACK)
        candidate = _partition(atoms, sources, analyzer, reading_limit)
        validate_candidate(sources, indices, candidate, duration)
        validate_timeline(previous_output + candidate + next_source, duration)
        before, after = quality(original), quality(candidate)
        if after['peak_cps'] > max(READING_CPS, before['peak_cps'] + CPS_SLACK):
            raise ValueError('Reading speed would worsen')
        longest = max(MAX_SECONDS, max(cue['end'] - cue['start'] for cue in original)) + TIME_TOLERANCE
        widest = max(MAX_CHARS, max(len(cue['text']) for cue in original))
        if (after['long_over_8s'] > before['long_over_8s']
                or after['long_over_48chars'] > before['long_over_48chars']
                or max(cue['end'] - cue['start'] for cue in candidate) > longest
                or max(len(cue['text']) for cue in candidate) > widest):
            raise ValueError('Long subtitle limits would worsen')
        return candidate, reason, None
    except Exception as exc:
        if not isinstance(exc, ValueError):
            # 후보 거부(ValueError)가 아닌 실패는 버그일 수 있다. 원본을 유지하되 흔적을 남긴다.
            logging.warning('Subtitle reflow candidate failed (%s)', describe(exc))
        failure = dict(type=type(exc).__name__, code=FAILURE_CODES.get(str(exc), 'CANDIDATE_REJECTED'),
                       frames=exception_frames(exc))
        return None, 'kept_' + type(exc).__name__, failure


def _decision(indices, original, candidate, changed, reason, failure):
    """audit decisions 항목 하나: 어떤 원본을 어떻게(merge·split·reflow·keep) 바꿨고 왜 그랬는지."""
    if not changed:
        action = 'keep'
    elif len(candidate) < len(original):
        action = 'merge'
    elif len(candidate) > len(original):
        action = 'split'
    else:
        action = 'reflow'
    shown = candidate if changed else original
    decision = dict(source_indices=indices, action=action, reason=reason,
                    before=[metrics(cue) for cue in original], after=[metrics(cue) for cue in shown],
                    outputs=[{key: cue[key] for key in ('start', 'end', 'source_spans')} for cue in candidate]
                    if changed else [])
    if failure:
        decision['error'] = failure
    return decision


def _whole_source(sources, index):
    """바꾸지 않은 원본 하나가 자기 문자 전체를 덮는다는 coverage 항목."""
    return {**sources[index],
            'source_spans': [dict(source_index=index, char_start=0, char_end=len(sources[index]['text']))]}


# ---------------------------------------------------------------------------
# 홀로 남은 짧은 자막 붙이기
# ---------------------------------------------------------------------------

def _joined_cue(left, right, sources, keep_apart):
    """이웃한 두 자막을 합친 자막. 합치면 안 되면 None.

    막는 경우: 숫자 세기·분석 실패 묶음, 강한 경계, SHORT_CUE_MAX_GAP 이상 휴지, 8초·48자 초과, 읽기 속도 악화.
    """
    atoms = [dict(start=cue['start'], end=cue['end'], source=span['source_index'],
                  lo=span['char_start'], hi=span['char_end'])
             for cue in (left, right) for span in cue['source_spans']]
    if any(atom['source'] in keep_apart for atom in atoms) or right['start'] - left['end'] >= SHORT_CUE_MAX_GAP:
        return None
    # 재구성 자막에는 speaker_id 가 없어 원본에서 찾아 강한 경계를 판단한다.
    left_source = sources[left['source_spans'][-1]['source_index']]
    right_source = sources[right['source_spans'][0]['source_index']]
    if _hard_boundary({**left, 'speaker_id': left_source.get('speaker_id')},
                      {**right, 'speaker_id': right_source.get('speaker_id')}):
        return None
    joined = _cue(atoms, sources)
    measure = metrics(joined)
    if (measure['duration'] > MAX_SECONDS + TIME_TOLERANCE or measure['characters'] > MAX_CHARS
            or measure['cps'] > max(READING_CPS, metrics(left)['cps'], metrics(right)['cps'])):
        return None
    return joined


def _absorb_short_cues(sources, outputs, coverage, decisions, keep_apart):
    """짧은 자막을 앞이나 뒤 자막에 붙여 outputs·coverage(서로 1:1)를 고치고 decisions 에 남긴다.

    방향: 문장 끝을 넘지 않는 쪽을 먼저 고르고, 둘 다 같으면 더 가까운 쪽에 붙인다. 문장 끝을 넘는 쪽밖에 없어도
          휴지 없이 이어 말한 경우('…입니다. 자')에는 붙인다. 앞뒤로 쉬는 단독 발화는 _joined_cue 가 막아 그대로 남는다.
    """
    index = 0
    while index < len(coverage):
        cue = coverage[index]
        if len(''.join(cue['text'].split())) > SHORT_CUE_CHARS and cue['end'] - cue['start'] >= SHORT_CUE_SECONDS:
            index += 1
            continue
        options = []
        if index:
            options.append((bool(TERMINAL.search(coverage[index - 1]['text'])),
                            cue['start'] - coverage[index - 1]['end'], index - 1))
        if index + 1 < len(coverage):
            options.append((bool(TERMINAL.search(cue['text'])), coverage[index + 1]['start'] - cue['end'], index))
        for _, _, first in sorted(options):
            pair = coverage[first:first + 2]
            joined = _joined_cue(*pair, sources, keep_apart)
            if joined:
                indices = list(dict.fromkeys(span['source_index'] for span in joined['source_spans']))
                decisions.append(_decision(indices, pair, [joined], True, 'isolated_short_cue', None))
                coverage[first:first + 2] = outputs[first:first + 2] = [joined]
                index = first
                break
        else:
            index += 1


# ---------------------------------------------------------------------------
# 원자·경계·동적 계획법
# ---------------------------------------------------------------------------

def _atoms(source, index):
    """원본 구간 하나를 실제 시각이 있는 원자 목록으로 나눈다. 믿을 단어 시각이 없으면 통째로 한 원자.

    원자: {'start','end': 초, 'text': 원문 조각, 'source': 원본 번호, 'lo','hi': 원문 안 문자 위치}
    시작·끝이 같은 점(point) 단어는 혼자 설 수 없으므로 정확한 문자를 이웃 원자에 붙인다
    (앞 원자와 가까우면 앞에, 아니면 다음 원자 앞에).
    """
    measured, pending, last, valid = [], [], source['start'], True
    for word in source.get('words') or []:
        word_start, word_end = word['start'], word['end']
        if not (math.isfinite(word_start) and math.isfinite(word_end)
                and source['start'] <= word_start <= word_end <= source['end'] and word_start >= last):
            valid = False
            break
        last = word_end
        if word_start == word_end:
            if measured and not pending and word_start - measured[-1]['end'] < LONG_PAUSE:
                measured[-1]['word'] += word['word']
                measured[-1]['end'] = word_end
            else:
                pending.append(word)
        else:
            item = dict(word)
            if pending:
                item['word'] = ''.join(point['word'] for point in pending) + item['word']
                item['start'] = pending[0]['start']
                pending = []
            measured.append(item)
    aligned = {**source, 'words': measured if valid and not pending else []}
    text, units, modes = language.timed_units([aligned])
    # timed_units 는 바깥 공백을 지울 수 있다. 그것을 원문 수정으로 받아들이지 않는다.
    if modes != {'word'} or text != source['text']:
        return [dict(start=source['start'], end=source['end'], text=source['text'],
                     source=index, lo=0, hi=len(source['text']))]
    result, lo = [], 0
    for unit in units:
        hi = unit['hi']
        result.append(dict(start=unit['start'], end=unit['end'], text=text[lo:hi],
                           source=index, lo=lo, hi=hi))
        lo = hi
    result[0]['start'] = source['start']
    result[-1]['end'] = source['end']
    return result


def _cue(atoms, sources):
    """원자 연속 구간을 자막 하나로 만든다. 같은 원본의 이어진 원자는 span 하나로 합친다."""
    spans = []
    for atom in atoms:
        if spans and spans[-1]['source_index'] == atom['source'] and spans[-1]['char_end'] == atom['lo']:
            spans[-1]['char_end'] = atom['hi']
        else:
            spans.append(dict(source_index=atom['source'], char_start=atom['lo'], char_end=atom['hi']))
    text = ' '.join(sources[span['source_index']]['text'][span['char_start']:span['char_end']]
                    for span in spans)
    return dict(start=atoms[0]['start'], end=atoms[-1]['end'], text=text, source_spans=spans)


def _boundaries(atoms, analyzer):
    """이웃 원자 사이마다 경계 정보를 매긴다.

    cost(낮을수록 끊기 좋음, 경험값 — 검증: tests/test_readable_cues.py):
      종결(문장 부호·EF 어미) −5, 연결 어미(EC) −2,
      관형형(ETM)·관형사(MM)·관형격 조사(JKG) 뒤 +4, 다음이 의존 명사·보조 용언 +4,
      휴지 0.35초 이상 −2 / 0.15초 이상 −0.5, Kiwi 문장 끝과 종결이 겹치면 −1 더.
    protected: 끊지 않는다(숫자·서수·시각 표현, 관형 수식, 강조 부사, '하지 않다'류 부정).
    hard: 1.2초 이상 휴지. 이 경계를 넘는 자막은 만들지 않는다(protected 보다 우선).
    """
    text = ''
    ends = []
    for index, atom in enumerate(atoms):
        if index and atom['source'] != atoms[index - 1]['source']:
            text += ' '
        text += atom['text']
        ends.append(len(text))
    sentence_ends, tokens = _language(text, analyzer)
    tokens = sorted(tokens, key=lambda token: token.end)
    token_ends = [token.end for token in tokens]
    boundaries = []
    for index, left in enumerate(atoms[:-1]):
        right = atoms[index + 1]
        position = bisect.bisect_right(token_ends, ends[index]) - 1
        while position >= 0 and tokens[position].tag.startswith(PUNCTUATION_TAGS):
            position -= 1
        tag = tokens[position].tag if position >= 0 else ''
        terminal = bool(TERMINAL.search(left['text']) or tag.startswith('EF'))
        if terminal:
            score = -5.0
        elif tag.startswith('EC'):
            score = -2.0
        else:
            score = 0.0
        if tag.startswith(('ETM', 'MM', 'JKG')):
            score += 4
        if DEPENDENT.match(right['text'].strip()):
            score += 4
        gap = right['start'] - left['end']
        if gap >= STRONG_PAUSE:
            score -= 2
        elif gap >= LIGHT_PAUSE:
            score -= .5
        if ends[index] in sentence_ends and terminal:
            score -= 1
        protected = language.is_protected_pair(left['text'], right['text'])
        # 수식어와 '하지 않다'류 보조 부정은 꾸미는 말과 붙여 둔다.
        if tag.startswith(('MM', 'ETM')) or left['text'].strip() in INTENSIFIERS:
            protected = True
        if _NEGATION_LEFT.search(left['text']) and _NEGATION_RIGHT.match(right['text'].strip()):
            protected = True
        hard = gap >= LONG_PAUSE
        boundaries.append(dict(cost=score, terminal=terminal, protected=protected and not hard, hard=hard))
    return boundaries


def _cue_shape_cost(text, chars, duration, cps):
    """자막 하나의 모양 비용(경험적 계수, 검증: tests/test_readable_cues.py). 낮을수록 좋다.

    1.5 + 0.1·(길이−4초)²          약 4초를 선호
    1초 미만 +12+8·(1−길이), 2초 미만 +2·(2−길이)   너무 짧은 자막 벌점
    2어절 이하이면서 12자 미만 +5   과분할 재발 방지
    +0.2·max(0, 12−글자) + max(0, (글자−36)/12)²   너무 적거나 많은 글자
    +3·max(0, (cps−12)/4)²          12자/초보다 빠르면 벌점
    8초·48자 초과 +20               단어 시각이 없어 쪼갤 수 없는 원본만 허용되는 경우
    덧셈 순서는 부동소수 결과를 유지하려고 원래 순서 그대로 둔다.
    """
    value = 1.5 + .1 * (duration - PREFERRED_SECONDS) ** 2
    if duration < 1:
        value += 12 + 8 * (1 - duration)
    elif duration < 2:
        value += 2 * (2 - duration)
    if len(text.split()) <= 2 and chars < 12:
        value += 5
    value += max(0, 12 - chars) * .2 + max(0, (chars - 36) / 12) ** 2
    value += max(0, (cps - PREFERRED_CPS) / 4) ** 2 * 3
    # 믿을 단어 시각이 없는 원본은 쪼갤 수 없는 원자다.
    if duration > MAX_SECONDS or chars > MAX_CHARS:
        value += 20
    return value


def _partition(atoms, sources, analyzer, reading_limit):
    """원자 열을 자막들로 나누는 최소 비용 분할(동적 계획법).

    cost[end] = 원자 0..end-1 을 자막들로 나눈 최소 비용, previous[end] = 마지막 자막의 시작 원자.
    자막 [begin, end) 후보는 다음이면 건너뛴다:
      안에 hard 경계가 있음 / 길이·글자 한도를 넘는데 안 경계가 모두 protected 는 아님 /
      바깥 경계(begin-1, end-1)가 protected / 읽기 속도가 reading_limit 초과
    비용 = 모양 비용 + 끝 경계 cost + 안에 들어간 종결 경계마다 +4(문장 두 개를 한 자막에 넣지 않게).
    실패: 가능한 분할이 없으면 ValueError (호출자가 원본을 유지한다).
    """
    if len(atoms) == 1:
        return [_cue(atoms, sources)]
    boundaries = _boundaries(atoms, analyzer)
    n = len(atoms)
    cost = [float('inf')] * (n + 1)
    previous = [None] * (n + 1)
    cost[0] = 0
    for end in range(1, n + 1):
        for begin in range(end - 1, max(-1, end - MAX_CUE_ATOMS - 1), -1):
            inner = boundaries[begin:end - 1]
            if end - begin > 1 and any(boundary['hard'] for boundary in inner):
                break
            cue = _cue(atoms[begin:end], sources)
            duration = cue['end'] - cue['start']
            chars = len(cue['text'])
            if end - begin > 1 and (duration > MAX_SECONDS + TIME_TOLERANCE or chars > MAX_CHARS):
                if not all(boundary['protected'] for boundary in inner):
                    break
            if begin and boundaries[begin - 1]['protected']:
                continue
            if end < n and boundaries[end - 1]['protected']:
                continue
            if not math.isfinite(cost[begin]):
                continue
            cps = chars / duration
            if cps > reading_limit:
                continue
            value = _cue_shape_cost(cue['text'], chars, duration, cps)
            if end < n:
                value += boundaries[end - 1]['cost']
            value += sum(4 for boundary in inner if boundary['terminal'])
            candidate = cost[begin] + value
            if candidate < cost[end]:
                cost[end] = candidate
                previous[end] = begin
    if previous[n] is None:
        raise ValueError('No protected timed partition')

    # ── 역추적 ──
    ranges = []
    end = n
    while end:
        begin = previous[end]
        ranges.append((begin, end))
        end = begin
    return [_cue(atoms[begin:end], sources) for begin, end in reversed(ranges)]
