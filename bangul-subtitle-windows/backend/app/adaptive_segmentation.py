"""
adaptive_segmentation.py - 자막 재구성의 공용 계약: 원문 보존 검증·시간표 검증·자막 지표·Kiwi 호출.

이름과 달리 이 모듈은 '가독성(adaptive)' 분할 알고리즘이 아니라, 재구성 결과가 지켜야 할
공용 계약을 모아 둔 곳이다. 실제 재구성은 subtitle_reflow.readable_regroup 이 하며,
adaptive_regroup 은 그것을 mode='adaptive' 로 부르는 얇은 입구다.
(파일 이름은 segmentation 의 지연 import·테스트 patch 대상 adaptive_segmentation.adaptive_regroup 때문에 유지한다.)

전체 흐름에서의 위치 (누가 쓰는가):
  subtitle_reflow  - metrics, source_digest, validate_candidate, validate_timeline, _dialogue_marker, _language,
                     TIME_TOLERANCE
  store            - source_digest (segmentation audit 의 원본 해시 비교. 다르면 화면에 판단 기록을 보여 주지 않는다)
  segmentation     - adaptive_regroup (mode='adaptive')
  segment_edits    - TIME_EPSILON (구조 편집 저장의 영상 길이·겹침 검사)
  subtitle_results - TIME_TOLERANCE (생성 자막 저장 전 검사)
  검증에 실패하면 ValueError 를 던진다. 재구성 쪽(subtitle_reflow._repair_run)은 그것을 '후보 거부'로 받아
  원본 구간을 유지하므로, 화면에는 오류 대신 '분할 검토 필요' 표시로 나타난다.
  처리 순서에서는 2단계(자막 분할)에 속한다. 결과는 store.complete 가 segments 테이블과
  outputs/segmentation_metadata/<영상 ID>.json(audit)에 저장한다.

왜 따로 있나:
  재구성 알고리즘(subtitle_reflow)과 저장·편집 쪽(store·segment_edits·subtitle_results)이 같은 허용 오차와
  같은 검증 규칙을 써야 '재구성 때는 통과했는데 저장 때 거부'되는 어긋남이 생기지 않는다.
  이 모듈은 subtitle_reflow 를 모듈 수준에서 import 하지 않으므로, 저장 쪽이 무거운 재구성 코드 없이 상수만 가져갈 수 있다.

주요 공개 함수:
  source_digest      - 원본 자막 목록의 SHA-256
  metrics            - 자막 하나의 길이·글자 수·읽기 속도
  validate_timeline  - 계약 1 검사
  validate_candidate - 계약 1~3 검사
  adaptive_regroup   - '가독성' 방식 입구

단위: 시각·길이는 모두 초(float)다. 문자 위치(char_start·char_end)는 원본 문구 안의 0 기준 위치이고 끝은 포함하지 않는다.

계약:
  1. 시간표: 각 자막은 비어 있지 않은 문구, 유한한 시각, 시작 < 끝, 앞 자막 끝 이후 시작, 영상 길이 이내.
  2. 원문 보존: 후보 자막의 문구는 source_spans 가 가리키는 원본 문자 구간을 그대로 이은 것이어야 한다.
     다른 원본 구간끼리 이을 때 넣는 공백 한 칸만 새 문자로 허용한다. 공백 정규화 비교가 아니라 정확 비교다.
  3. 원본 문자는 빠짐·중복 없이 순서대로 한 번씩만 덮여야 하고, 바깥 발화 시각(처음 시작·마지막 끝)은 그대로다.

의존:
    sentence_segmentation - kiwi_lock, kiwi_analyzer
    subtitle_reflow       - readable_regroup (adaptive_regroup 안에서 지연 import: 두 모듈이 서로를 import 한다)
    이 파일을 쓰는 모듈: subtitle_reflow, store, segmentation(지연 import), segment_edits, subtitle_results
    테스트: tests/test_basis_segmentation.py, tests/test_readable_cues.py, tests/test_whitebox_text.py
"""
# 표준 라이브러리: hashlib·json - 원본 목록 해시(source_digest), math - 유한 값·줄 수 올림, re - 대화 표시 정규식
import hashlib
import json
import math
import re

# 공용 Kiwi 인스턴스와 그 락(kiwi_analyzer·kiwi_lock)을 빌려 쓴다. _language 가 쓴다.
from . import sentence_segmentation as language

# 두 허용 오차의 쓰임이 다르다.
#   TIME_EPSILON   - 계산 과정의 부동소수 오차만 봐준다(0.000001초). 시간표 순서·영상 길이 검사에 쓴다.
#   TIME_TOLERANCE - 1ms. 시각을 밀리초로 반올림해 저장·표시하는 경로에서 생기는 차이까지 봐준다.
# 둘 다 경험적 값이다. 키우면 겹치거나 길이를 넘는 시간표를 더 많이 받아들이고, 줄이면(특히 TIME_TOLERANCE)
# ms 반올림을 거친 정상 자막까지 '8초 초과'·'겹침'으로 거부할 수 있다.
TIME_EPSILON = 1e-6           # 시각 비교 부동소수 허용 오차(초)
TIME_TOLERANCE = .001         # 밀리초 반올림까지 허용하는 시각·길이 비교 오차(초)
# metrics 의 line_proxy 계산에만 쓴다. 실제 화면 줄바꿈을 재는 값이 아니다.
LINE_CHARS = 24               # 한 줄 글자 수 대리 지표. 48자 = 24자×2줄(SEGMENTATION_REPAIR 문서)

# 두 가지 중 하나와 일치한다.
#   (?:^|\n)\s*[-–—]    줄 맨 앞(공백 허용)의 하이픈·엔 대시·엠 대시: 대화 표시
#   \[[^\]\n]{1,30}\]   대괄호 안 1~30자(줄바꿈 없음): 효과음·상황 표시
# 예: "- 네", "— 그래요", "[웃음]" — 대화 표시·효과음 표시가 있는 자막은 이웃과 합치지 않는다
# 일치하면 subtitle_reflow._hard_boundary 가 강한 경계로 본다. 그래서 이 패턴을 넓히면 합치지 않는 자막이 늘고
# (과분할이 덜 고쳐짐), 좁히면 화자가 바뀐 대사가 한 자막으로 합쳐질 수 있다.
_DIALOGUE_MARKER = re.compile(r'(?:^|\n)\s*[-–—]|\[[^\]\n]{1,30}\]')


# ---------------------------------------------------------------------------
# 지표·해시
# ---------------------------------------------------------------------------

def source_digest(segments):
    """원본 자막 목록의 SHA-256. audit 에 넣어 '어떤 원본으로 만든 재구성인가'를 확인한다.

    호출: subtitle_reflow.readable_regroup(audit 의 source_digest), store(저장된 audit 과 인식 원본 대조)
    입력: segments - JSON 으로 바꿀 수 있는 자막 목록(단어 시각 포함 전체)
    출력: 16진수 64자 문자열
    주의: 키를 정렬하고 공백 없는 구분자로 직렬화하므로 사전 키 순서가 달라도 같은 해시가 나온다.
          한 글자·한 시각만 달라도 해시가 달라진다(그러면 store 는 판단 기록을 '사용 불가'로 본다).
    """
    return hashlib.sha256(json.dumps(segments, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':')).encode('utf-8')).hexdigest()


def metrics(cue):
    """자막 하나의 길이(초)·글자 수·초당 글자 수(cps)·줄 수 대리 지표·명시 줄 수.

    호출: subtitle_reflow (대상 고르기, 붙이기 판단, audit 의 before/after)
    입력: cue - {'start': 초, 'end': 초, 'text'}
    출력: {'duration': 초, 'characters': 공백 포함 글자 수, 'cps': 자/초,
           'line_proxy': 24자를 한 줄로 본 줄 수(올림), 'explicit_lines': 문구 안 줄바꿈 수 + 1}
    주의: 길이가 0 이하면 cps 는 무한대다(0 으로 나누지 않는다). 글자 수는 공백을 포함한다.
    """
    duration = float(cue['end'] - cue['start'])
    chars = len(cue['text'])
    return {'duration': duration, 'characters': chars,
            'cps': chars / duration if duration > 0 else float('inf'),
            'line_proxy': math.ceil(chars / LINE_CHARS),
            'explicit_lines': cue['text'].count('\n') + 1}


# ---------------------------------------------------------------------------
# 검증
# ---------------------------------------------------------------------------

def validate_timeline(cues, duration=None):
    """계약 1(시간표)을 검사한다. 어기면 ValueError.

    호출: validate_candidate, subtitle_reflow(원본 입력, 후보와 앞뒤 자막의 이음매, 최종 출력)
    입력: cues - 시간순 자막 [{'start': 초, 'end': 초, 'text'}], duration - 영상 길이(초) 또는 None(길이 검사 생략)
    주의: 앞 자막과 맞닿는 것(시작 = 앞 끝)은 허용하고, TIME_EPSILON 넘게 겹치면 거부한다.
          duration 이 0 이하이거나 유한하지 않으면 자막을 보기 전에 거부한다.
    """
    previous = 0.0
    if duration is not None and (not math.isfinite(duration) or duration <= 0):
        raise ValueError('Invalid video duration')
    for cue in cues:
        start, end = cue['start'], cue['end']
        # 빈 문구, 유한하지 않은 시각, 앞 자막과 겹침, 길이 0 이하, 영상 길이 초과 중 하나라도 있으면 거부한다.
        if (not isinstance(cue['text'], str) or not cue['text'].strip()
                or not math.isfinite(start) or not math.isfinite(end)
                or start < previous - TIME_EPSILON or end <= start
                or (duration is not None and end > duration + TIME_EPSILON)):
            raise ValueError('Original or candidate subtitle timeline is unsafe')
        previous = end


def validate_candidate(sources, indices, cues, duration=None):
    """후보 자막 cues 가 원본 sources[indices] 를 정확히 덮는지 검사한다(계약 1~3). 어기면 ValueError.

    호출: subtitle_reflow._repair_run(묶음 하나의 후보), readable_regroup(전체 출력의 마지막 재검증)
    입력: sources - 원본 자막 전체, indices - 이번에 덮어야 하는 원본 번호 목록(오름차순),
          cues - [{'start','end','text','source_spans': [{'source_index','char_start','char_end'}]}]
    왜: 재구성이 원문을 한 글자도 빼거나 겹쳐 쓰거나 바꾸지 않았음을 저장 전에 기계적으로 증명한다.
    주의: 바깥 발화 시각은 허용 오차 없이 정확히 같아야 한다(첫 자막 시작 = 첫 원본 시작, 마지막 끝 = 마지막 원본 끝).
          빈 목록은 다루지 않는다(마지막 검사가 cues[0]·indices[0] 을 읽는다). 호출자는 원본이 있을 때만 부른다.
    """
    validate_timeline(cues, duration)
    # coverage: 원본 번호 → 후보가 덮은 문자 구간 목록(나온 순서대로)
    # order: 후보가 원본을 쓴 순서 (원본 번호, 시작 위치). 정렬된 상태여야 순서가 바뀌지 않은 것이다.
    coverage = {index: [] for index in indices}
    order = []
    # ── 1. 자막마다: span 이 유효한 범위인지, 문구가 span 문자를 그대로 이은 것인지 ──
    for cue in cues:
        parts = []
        for span in cue['source_spans']:
            index, char_start, char_end = span['source_index'], span['char_start'], span['char_end']
            # 이번 묶음 밖의 원본을 가리키거나, 빈 구간이거나, 문구 길이를 벗어나면 거부한다.
            if index not in coverage or not 0 <= char_start < char_end <= len(sources[index]['text']):
                raise ValueError('Unsafe source range')
            coverage[index].append((char_start, char_end))
            order.append((index, char_start))
            parts.append(sources[index]['text'][char_start:char_end])
        # 서로 다른 원본 조각 사이에 넣는 공백 한 칸만 새 문자로 허용한다.
        if cue['text'] != ' '.join(parts):
            raise ValueError('Candidate text does not match exact source spans')
    # ── 2. 원본을 쓴 순서가 바뀌지 않았는지 ──
    if order != sorted(order):
        raise ValueError('Source order changed')
    # ── 3. 원본마다: 구간들이 0 부터 빈틈·겹침 없이 이어져 문구 끝까지 닿는지 ──
    for index, ranges in coverage.items():
        cursor = 0
        for char_start, char_end in ranges:
            # 앞 구간 끝과 다르면 문자가 빠졌거나(더 큼) 두 번 쓰였다(더 작음).
            if char_start != cursor:
                raise ValueError('Missing or duplicated source characters')
            cursor = char_end
        if cursor != len(sources[index]['text']):
            raise ValueError('Incomplete source coverage')
    # ── 4. 묶음의 바깥 발화 시각이 그대로인지 ──
    if cues[0]['start'] != sources[indices[0]]['start'] or cues[-1]['end'] != sources[indices[-1]]['end']:
        raise ValueError('Outer speech bounds changed')


# ---------------------------------------------------------------------------
# 언어 분석 보조 (subtitle_reflow 가 가져다 쓴다)
# ---------------------------------------------------------------------------

def _language(text, analyzer=None):
    """text 의 문장 끝 위치 집합과 Kiwi 토큰 목록. subtitle_reflow 가 import 해 쓰고,
    테스트는 backend.app.subtitle_reflow._language 를 patch 한다.

    호출: subtitle_reflow._boundaries (묶음 하나마다 한 번)
    입력: text - 묶음의 원자 문구를 이은 문자열, analyzer - 테스트용 Kiwi 대체물(None 이면 공용 Kiwi)
    출력: ({문장 끝 문자 위치}, [토큰]) — 위치는 text 안의 0 기준이고 문장 끝은 포함하지 않는 쪽 끝이다.
          토큰은 start·end·tag 를 가진 Kiwi 토큰이며 문장 순서대로 이어 붙인다.
    주의: 분석은 kiwi_lock 안에서만 한다(Worker 와 API 스레드가 같은 Kiwi 를 쓴다).
          대체 analyzer 를 줘도 같은 락을 잡는다.
    """
    with language.kiwi_lock:
        kiwi = analyzer if analyzer is not None else language.kiwi_analyzer()
        # split_into_sents(return_tokens=True): 문장마다 start·end(문자 위치)와 그 문장의 형태소 토큰 목록을 준다.
        sentences = kiwi.split_into_sents(text, return_tokens=True)
    # 토큰이 없는 문장(sentence.tokens 가 None)도 있을 수 있어 빈 목록으로 다룬다.
    tokens = [token for sentence in sentences for token in (sentence.tokens or [])]
    return {sentence.end for sentence in sentences}, tokens


def _dialogue_marker(text):
    """문구에 대화 표시(줄 앞 대시)나 대괄호 표시가 있는지. subtitle_reflow._hard_boundary 가 강한 경계 판단에 쓴다."""
    return bool(_DIALOGUE_MARKER.search(text))


# ---------------------------------------------------------------------------
# 입구
# ---------------------------------------------------------------------------

def adaptive_regroup(segments, duration=None, report=None, analyzer=None):
    """'가독성' 분할 방식의 입구. segmentation 이 지연 import 로 부르고 테스트가 이 이름을 patch 한다.

    입력·출력은 subtitle_reflow.readable_regroup 과 같다(시각은 초, 결과는 (자막, timing, 안내 문구)).
    자동 방식과의 차이는 mode='adaptive' 하나다: 2초 미만이면서 읽기 속도가 빠른 구간도 재구성 대상이 된다.
    """
    from .subtitle_reflow import readable_regroup
    return readable_regroup(segments, duration, report, mode='adaptive', analyzer=analyzer)
