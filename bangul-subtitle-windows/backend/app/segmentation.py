"""
segmentation.py - 자막 분할 방식(자동·가독성·문장·시간)을 골라 원본 인식 결과를 표시용 자막으로 바꾼다.

전체 흐름에서의 위치:
  store.complete → store.segment_subtitles → segment_subtitles() → segments 테이블(표시·편집용 자막)
  원본 인식 결과는 recognition_originals 에 따로 저장되며 여기서 바꾸지 않는다.

분할 방식 (ENGINEERING 5.3):
  auto     → subtitle_reflow.readable_regroup(mode='auto')    과분할·긴 구간만 재구성
  adaptive → adaptive_segmentation.adaptive_regroup          짧고 빠른 구간까지 재구성
  sentence → sentence_segmentation.sentence_regroup          문장 단위로 다시 묶음
  time     → regroup(seconds)                                N초 창 단위로 단어를 묶음

주의:
  세 재구성 함수는 호출 시점에 지연 import 한다. 테스트가 각 원래 모듈의 이름을 patch 하므로
  (tests/test_basis_segmentation.py) 여기 모듈 수준에서 import 하면 patch 가 먹지 않는다.

의존:
    adaptive_segmentation, sentence_segmentation, subtitle_reflow (지연 import)
"""
import math
import re
from copy import deepcopy

MIN_INTERVAL = 1              # 시간 분할 간격의 허용 범위(초)
MAX_INTERVAL = 60
WINDOW_EPSILON = 1e-8         # 창 경계 바로 위 시각이 부동소수 오차로 앞 창에 들어가지 않게 더하는 값


# ---------------------------------------------------------------------------
# 입력 검증과 방식 선택
# ---------------------------------------------------------------------------

def validate_interval(seconds):
    """시간 분할 간격(초)이 None 이거나 1~60 사이의 유한한 수인지 검사한다. 아니면 ValueError."""
    if seconds is None:
        return
    if (isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds)
            or not MIN_INTERVAL <= seconds <= MAX_INTERVAL):
        raise ValueError('interval_seconds must be between 1 and 60, or null')


def validate_mode(seconds, mode=None):
    """방식과 간격이 맞는지 검사하고 방식을 돌려준다.

    mode 가 없으면 간격이 있을 때 'time', 없을 때 'auto'. 'time' 은 간격이 꼭 있어야 하고
    다른 방식은 간격이 없어야 한다.
    """
    validate_interval(seconds)
    if not mode:
        mode = 'auto' if seconds is None else 'time'
    if mode not in ('adaptive', 'sentence', 'auto', 'time') or ((mode == 'time') != (seconds is not None)):
        raise ValueError('segmentation mode and interval do not match')
    return mode


def segment_subtitles(segments, seconds, mode=None, duration=None, report=None):
    """방식에 맞는 분할 함수를 불러 (자막 목록, timing 출처, 안내 문구)를 돌려준다.

    입력: segments - 원본 인식 결과, seconds - 시간 분할 간격(초) 또는 None,
          duration - 영상 길이(초), report - 재구성 audit 을 채워 받을 사전(auto·adaptive)
    """
    mode = validate_mode(seconds, mode)
    if mode == 'adaptive':
        from .adaptive_segmentation import adaptive_regroup
        return adaptive_regroup(segments, duration, report)
    if mode == 'sentence':
        from .sentence_segmentation import sentence_regroup
        return sentence_regroup(segments)
    if mode == 'auto':
        from .subtitle_reflow import readable_regroup
        return readable_regroup(segments, duration, report, mode='auto')
    result, timing = regroup(segments, seconds)
    return result, timing, None


# ---------------------------------------------------------------------------
# 시간 분할
# ---------------------------------------------------------------------------

def regroup(segments, seconds):
    """단어를 쪼개지 않고 절대 시각 창(0~N초, N~2N초, ...)에 따라 묶는다. 무음만 있는 빈 자막은 만들지 않는다.

    자막 시각은 실제 발화 경계를 따른다. 창 경계에 걸친 단어는 시작 시각이 속한 창에 둔다.
    그래서 요청한 간격은 목표일 뿐 정확한 자르기 위치가 아니다.
    출력: (cues, timing) — timing 은 'word'(모두 단어 시각) / 'estimated'(글자 비례 추정) / 'mixed' / 'original'
          cues 는 {'start','end','text','source_indices'}
    """
    validate_interval(seconds)
    if seconds is None:
        return deepcopy(segments), 'original'
    result, current, bucket, modes = [], None, None, set()
    for source_index, segment in enumerate(segments):
        atoms, mode = _atoms(segment)
        modes.add(mode)
        for atom in atoms:
            window = math.floor((max(0, atom['start']) + WINDOW_EPSILON) / seconds)
            start = max(0, atom['start'], current['end'] if current else 0)
            # W1: 길이 0 자막을 만들지 않는다 — 시점만 있거나 겹친 단어, 아직 길이 0인 자막 뒤의 단어는 현재 자막에 붙인다
            if current is None or (window != bucket and atom['end'] > start
                                   and current['end'] > current['start']):
                if current:
                    current['text'] = current['text'].strip()
                    if current['text']:
                        result.append(current)
                bucket = window
                current = {'start': start, 'end': max(start, atom['end']), 'text': atom['text'],
                           'source_indices': [source_index]}
            else:
                # 이웃 원본 구간은 앞 공백 없이 시작하는 경우가 많다.
                # 같은 구간 안의 띄어쓰기는 그대로 두고, 다른 구간 사이에만 공백을 넣는다.
                if source_index != current['source_indices'][-1]:
                    if (current['text'] and not current['text'][-1].isspace()
                            and not atom['text'][:1].isspace()):
                        current['text'] += ' '
                    current['source_indices'].append(source_index)
                current['text'] += atom['text']
                current['end'] = max(current['end'], atom['end'])
    if current:
        current['text'] = current['text'].strip()
        if current['text']:
            result.append(current)
    if not segments:
        return result, 'word'
    if modes == {'word'}:
        return result, 'word'
    if modes == {'estimated'}:
        return result, 'estimated'
    return result, 'mixed'


def _atoms(segment):
    """원본 구간 하나를 (단어 조각 목록, 'word'|'estimated') 로 나눈다.

    단어를 이어 붙인 문자열이 원문과 같으면 단어 시각을 쓴다(구간 범위 안으로 잘라 시간 순서를 맞춤).
    다르면(인식기에 따라 토큰 문자열이 최종 문구와 다를 수 있음) 원문을 잃지 않도록
    기존 공백 위치에서만 나누고 시각은 글자 수에 비례해 추정한다. 공백 없는 한 단어는 글자로 쪼개지 않는다.
    """
    text = segment['text']
    words = segment.get('words') or []
    if words and ''.join(word['word'] for word in words).strip() == text.strip():
        previous = float(segment['start'])
        result = []
        for word in words:
            start, end = float(word['start']), float(word['end'])
            if not (math.isfinite(start) and math.isfinite(end) and end >= start):
                break
            start = max(previous, start, float(segment['start']))
            end = min(float(segment['end']), max(start, end))
            if end < start:
                break
            result.append({'start': start, 'end': end, 'text': word['word']})
            previous = end
        else:
            # W1: 단어 시각이 모두 시점(start=end)이면 자막 경계로 못 쓰므로 구간 추정 시각으로 넘어간다
            if result[-1]['end'] > result[0]['start']:
                return result, 'word'
    # 안전한 대체: 기존 공백에서만 나누고 시각은 비례로 추정한다.
    pieces = re.findall(r'\s*\S+', text)
    total = sum(len(piece) for piece in pieces)
    duration = max(0, segment['end'] - segment['start'])
    offset, result = 0, []
    for piece in pieces:
        start = segment['start'] + duration * offset / total
        offset += len(piece)
        end = segment['start'] + duration * offset / total
        result.append({'start': start, 'end': end, 'text': piece})
    return result, 'estimated'
