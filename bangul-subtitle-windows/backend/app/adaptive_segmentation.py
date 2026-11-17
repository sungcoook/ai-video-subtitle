"""
adaptive_segmentation.py - 자막 재구성의 공용 계약: 원문 보존 검증·시간표 검증·자막 지표·Kiwi 호출.

이름과 달리 이 모듈은 '가독성(adaptive)' 분할 알고리즘이 아니라, 재구성 결과가 지켜야 할
공용 계약을 모아 둔 곳이다. 실제 재구성은 subtitle_reflow.readable_regroup 이 하며,
adaptive_regroup 은 그것을 mode='adaptive' 로 부르는 얇은 입구다.
(파일 이름은 segmentation 의 지연 import·테스트 patch 대상 adaptive_segmentation.adaptive_regroup 때문에 유지한다.)

누가 쓰는가:
  subtitle_reflow - metrics, source_digest, validate_candidate, validate_timeline, _dialogue_marker, _language
  store           - source_digest (segmentation audit 의 원본 해시 비교)
  segmentation    - adaptive_regroup (mode='adaptive')

계약:
  1. 시간표: 각 자막은 비어 있지 않은 문구, 유한한 시각, 시작 < 끝, 앞 자막 끝 이후 시작, 영상 길이 이내.
  2. 원문 보존: 후보 자막의 문구는 source_spans 가 가리키는 원본 문자 구간을 그대로 이은 것이어야 한다.
     다른 원본 구간끼리 이을 때 넣는 공백 한 칸만 새 문자로 허용한다. 공백 정규화 비교가 아니라 정확 비교다.
  3. 원본 문자는 빠짐·중복 없이 순서대로 한 번씩만 덮여야 하고, 바깥 발화 시각(처음 시작·마지막 끝)은 그대로다.

의존:
    sentence_segmentation - kiwi_lock, kiwi_analyzer
"""
import hashlib
import json
import math
import re

from . import sentence_segmentation as language

TIME_EPSILON = 1e-6           # 시각 비교 부동소수 허용 오차(초)
TIME_TOLERANCE = .001         # 밀리초 반올림까지 허용하는 시각·길이 비교 오차(초)
LINE_CHARS = 24               # 한 줄 글자 수 대리 지표. 48자 = 24자×2줄(SEGMENTATION_REPAIR 문서)

# 예: "- 네", "— 그래요", "[웃음]" — 대화 표시·효과음 표시가 있는 자막은 이웃과 합치지 않는다
_DIALOGUE_MARKER = re.compile(r'(?:^|\n)\s*[-–—]|\[[^\]\n]{1,30}\]')


# ---------------------------------------------------------------------------
# 지표·해시
# ---------------------------------------------------------------------------

def source_digest(segments):
    """원본 자막 목록의 SHA-256. audit 에 넣어 '어떤 원본으로 만든 재구성인가'를 확인한다."""
    return hashlib.sha256(json.dumps(segments, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':')).encode('utf-8')).hexdigest()


def metrics(cue):
    """자막 하나의 길이(초)·글자 수·초당 글자 수(cps)·줄 수 대리 지표·명시 줄 수."""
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
    """계약 1(시간표)을 검사한다. 어기면 ValueError."""
    previous = 0.0
    if duration is not None and (not math.isfinite(duration) or duration <= 0):
        raise ValueError('Invalid video duration')
    for cue in cues:
        start, end = cue['start'], cue['end']
        if (not isinstance(cue['text'], str) or not cue['text'].strip()
                or not math.isfinite(start) or not math.isfinite(end)
                or start < previous - TIME_EPSILON or end <= start
                or (duration is not None and end > duration + TIME_EPSILON)):
            raise ValueError('Original or candidate subtitle timeline is unsafe')
        previous = end


def validate_candidate(sources, indices, cues, duration=None):
    """후보 자막 cues 가 원본 sources[indices] 를 정확히 덮는지 검사한다(계약 1~3). 어기면 ValueError.

    입력: cues - [{'start','end','text','source_spans': [{'source_index','char_start','char_end'}]}]
    """
    validate_timeline(cues, duration)
    coverage = {index: [] for index in indices}
    order = []
    for cue in cues:
        parts = []
        for span in cue['source_spans']:
            index, char_start, char_end = span['source_index'], span['char_start'], span['char_end']
            if index not in coverage or not 0 <= char_start < char_end <= len(sources[index]['text']):
                raise ValueError('Unsafe source range')
            coverage[index].append((char_start, char_end))
            order.append((index, char_start))
            parts.append(sources[index]['text'][char_start:char_end])
        # 서로 다른 원본 조각 사이에 넣는 공백 한 칸만 새 문자로 허용한다.
        if cue['text'] != ' '.join(parts):
            raise ValueError('Candidate text does not match exact source spans')
    if order != sorted(order):
        raise ValueError('Source order changed')
    for index, ranges in coverage.items():
        cursor = 0
        for char_start, char_end in ranges:
            if char_start != cursor:
                raise ValueError('Missing or duplicated source characters')
            cursor = char_end
        if cursor != len(sources[index]['text']):
            raise ValueError('Incomplete source coverage')
    if cues[0]['start'] != sources[indices[0]]['start'] or cues[-1]['end'] != sources[indices[-1]]['end']:
        raise ValueError('Outer speech bounds changed')


# ---------------------------------------------------------------------------
# 언어 분석 보조 (subtitle_reflow 가 가져다 쓴다)
# ---------------------------------------------------------------------------

def _language(text, analyzer=None):
    """text 의 문장 끝 위치 집합과 Kiwi 토큰 목록. subtitle_reflow 가 import 해 쓰고,
    테스트는 backend.app.subtitle_reflow._language 를 patch 한다."""
    with language.kiwi_lock:
        kiwi = analyzer if analyzer is not None else language.kiwi_analyzer()
        sentences = kiwi.split_into_sents(text, return_tokens=True)
    tokens = [token for sentence in sentences for token in (sentence.tokens or [])]
    return {sentence.end for sentence in sentences}, tokens


def _dialogue_marker(text):
    return bool(_DIALOGUE_MARKER.search(text))


# ---------------------------------------------------------------------------
# 입구
# ---------------------------------------------------------------------------

def adaptive_regroup(segments, duration=None, report=None, analyzer=None):
    """'가독성' 분할 방식의 입구. segmentation 이 지연 import 로 부르고 테스트가 이 이름을 patch 한다."""
    from .subtitle_reflow import readable_regroup
    return readable_regroup(segments, duration, report, mode='adaptive', analyzer=analyzer)
