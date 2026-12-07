"""
segmentation.py - 자막 분할 방식(자동·가독성·시간)을 골라 원본 인식 결과를 표시용 자막으로 바꾼다.

전체 흐름에서의 위치:
  Worker 가 음성 인식을 끝내면 store.complete 가 subtitle_results.prepare_generated_segments 에
  segmenter=segment_subtitles(store 모듈 전역 이름)를 넘긴다. 거기서 segment_subtitles() 가 불리고,
  결과는 store.complete 가 segments 테이블(표시·편집용 자막)에 쓴다.
  원본 인식 결과는 recognition_originals 에 따로 저장되며 여기서 바꾸지 않는다.
  그 밖에 store 가 묶음 시작 때 validate_mode 로 방식·간격 짝을 검사하고,
  download_names 가 파일 이름에 간격을 넣을지 is_valid_interval 로 판단한다.
  처리 순서에서는 2단계(자막 분할)의 입구다. 자막 파일(.srt·.smi·.vtt)로 등록한 작업은 이 모듈을 거치지 않는다
  (store.complete 가 올린 자막 줄을 그대로 쓴다, segmentation_timing='imported').

왜 따로 있나:
  방식 선택·간격 검증을 한곳에 두어 store(묶음 시작 검사)와 저장 경로(segment_subtitles)가 같은 규칙을 쓰게 한다.
  무거운 재구성 모듈(Kiwi 를 쓰는 subtitle_reflow)은 auto·adaptive 를 실제로 쓸 때만 불러온다.

분할 방식 (ENGINEERING 5.3):
  auto     → subtitle_reflow.readable_regroup(mode='auto')    과분할·긴 구간만 재구성
  adaptive → adaptive_segmentation.adaptive_regroup          짧고 빠른 구간까지 재구성(화면 이름 '가독성')
  time     → regroup(seconds)                                N초 창 단위로 단어를 묶음

핵심 원칙:
  1. 시각은 모두 초(float)다. 이 모듈은 ms 정수를 다루지 않는다.
  2. 입력 segments(원본 인식 결과)를 바꾸지 않는다. 새 목록을 만들어 돌려준다.
  3. 시간 분할은 단어를 쪼개지 않고, 길이 0 인 자막을 만들지 않는다(W1).

주요 공개 함수:
  is_valid_interval / validate_interval / validate_mode - 간격·방식 검증
  segment_subtitles - 방식에 맞는 분할 함수로 넘기는 입구
  regroup           - 시간 분할 본체

주의:
  두 재구성 함수(readable_regroup·adaptive_regroup)는 호출 시점에 지연 import 한다. 테스트가 각 원래 모듈의 이름을 patch 하므로
  (tests/test_basis_segmentation.py) 여기 모듈 수준에서 import 하면 patch 가 먹지 않는다.
  같은 테스트가 backend.app.segmentation.regroup 도 patch 하므로 regroup 이름을 유지한다.

의존:
    adaptive_segmentation, subtitle_reflow (지연 import)
    이 파일을 쓰는 모듈: store(segment_subtitles·validate_mode), download_names(is_valid_interval),
                         subtitle_results(store 가 segmenter 인자로 넘긴 segment_subtitles 를 부른다)
    테스트: tests/test_basis_segmentation.py, tests/test_whitebox_text.py
"""
# 표준 라이브러리: math - 유한 값 검사·창 번호(floor), re - 추정 경로의 어절 나누기, deepcopy - 원본을 바꾸지 않는 사본
import math
import re
from copy import deepcopy

# 시간 분할 간격은 양 끝을 포함해 1~60초다.
# validate_interval 의 오류 문구 'interval_seconds must be between 1 and 60' 과 짝이다.
MIN_INTERVAL = 1              # 시간 분할 간격의 허용 범위(초)
MAX_INTERVAL = 60
# 창 번호를 계산할 때 시작 시각에 더하는 아주 작은 값(초).
# 왜: 10.0 초에 시작한 단어가 부동소수 오차로 9.999999999 가 되어 앞 창(0~10초)에 들어가는 것을 막는다.
# 경험적 값. 크게 키우면 창 경계 바로 앞(경계 − 값 이내)에 시작한 단어가 다음 창으로 넘어가 자막 경계가 앞당겨진다.
WINDOW_EPSILON = 1e-8         # 창 경계 바로 위 시각이 부동소수 오차로 앞 창에 들어가지 않게 더하는 값


# ---------------------------------------------------------------------------
# 입력 검증과 방식 선택
# ---------------------------------------------------------------------------

def is_valid_interval(seconds):
    """시간 분할 간격(초)이 1~60 사이의 유한한 수인가(bool·None 은 아니다).

    호출: validate_interval, download_names(파일 이름에 간격을 넣을지 판단)
    왜 bool 을 따로 거르나: Python 에서 True 는 int 1 이라 그냥 두면 '1초 간격'으로 통과한다.
    """
    return (isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and math.isfinite(seconds)
            and MIN_INTERVAL <= seconds <= MAX_INTERVAL)


def validate_interval(seconds):
    """시간 분할 간격(초)이 None 이거나 is_valid_interval 인지 검사한다. 아니면 ValueError."""
    if seconds is not None and not is_valid_interval(seconds):
        raise ValueError('interval_seconds must be between 1 and 60, or null')


def validate_mode(seconds, mode=None):
    """방식과 간격이 맞는지 검사하고 방식을 돌려준다.

    mode 가 없으면 간격이 있을 때 'time', 없을 때 'auto'. 'time' 은 간격이 꼭 있어야 하고
    다른 방식은 간격이 없어야 한다.

    호출: segment_subtitles, store(묶음을 시작할 때. ValueError 를 화면용 DomainError 로 바꾼다)
    입력: seconds - 시간 분할 간격(초) 또는 None, mode - 'auto'·'adaptive'·'time' 또는 빈 값
    출력: 확정된 방식 문자열. 맞지 않으면 ValueError.
    """
    validate_interval(seconds)
    # 방식을 주지 않은 호출은 간격 유무만으로 방식을 정한다.
    if not mode:
        mode = 'auto' if seconds is None else 'time'
    # 모르는 방식이거나, 'time' 인데 간격이 없거나, 다른 방식인데 간격이 있으면 거부한다.
    if mode not in ('adaptive', 'auto', 'time') or ((mode == 'time') != (seconds is not None)):
        raise ValueError('segmentation mode and interval do not match')
    return mode


def segment_subtitles(segments, seconds, mode=None, duration=None, report=None):
    """방식에 맞는 분할 함수를 불러 (자막 목록, timing 출처, 안내 문구)를 돌려준다.

    호출: subtitle_results.prepare_generated_segments (store.complete 가 segmenter 로 넘긴다)
    입력: segments - 원본 인식 결과 [{'start': 초, 'end': 초, 'text', 'words'?}],
          seconds - 시간 분할 간격(초) 또는 None,
          duration - 영상 길이(초), report - 재구성 audit 을 채워 받을 사전(auto·adaptive)
    출력: (자막 목록, timing, 안내 문구 또는 None)
          timing 은 jobs.segmentation_timing 에, 안내 문구는 jobs.segmentation_note 에 저장된다.
          auto·adaptive 의 timing 값은 subtitle_reflow.readable_regroup, time 의 값은 regroup 을 본다.
    주의: time 방식은 duration·report 를 쓰지 않고 안내 문구도 없다(None).
          방식·간격이 맞지 않거나 원본 시각이 잘못되면 ValueError 가 그대로 올라간다.
    """
    mode = validate_mode(seconds, mode)
    # 가독성: 얇은 입구 adaptive_regroup 을 거친다(테스트가 그 이름을 patch 한다).
    if mode == 'adaptive':
        from .adaptive_segmentation import adaptive_regroup
        return adaptive_regroup(segments, duration, report)
    # 자동: 과분할·긴 구간만 고친다.
    if mode == 'auto':
        from .subtitle_reflow import readable_regroup
        return readable_regroup(segments, duration, report, mode='auto')
    # 시간: 이 파일의 regroup 이 처리한다.
    result, timing = regroup(segments, seconds)
    return result, timing, None


# ---------------------------------------------------------------------------
# 시간 분할
# ---------------------------------------------------------------------------

def regroup(segments, seconds):
    """단어를 쪼개지 않고 절대 시각 창(0~N초, N~2N초, ...)에 따라 묶는다. 무음만 있는 빈 자막은 만들지 않는다.

    자막 시각은 실제 발화 경계를 따른다. 창 경계에 걸친 단어는 시작 시각이 속한 창에 둔다.
    그래서 요청한 간격은 목표일 뿐 정확한 자르기 위치가 아니다.
    호출: segment_subtitles(mode='time')
    입력: segments - 원본 인식 결과, seconds - 창 길이(초, 1~60) 또는 None
    출력: (cues, timing) — timing 은 'word'(모두 단어 시각) / 'estimated'(글자 비례 추정) / 'mixed' / 'original'
          cues 는 {'start','end','text','source_indices'} (시각은 초, source_indices 는 합쳐진 원본 번호)
          seconds 가 None 이면 원본 사본과 'original' 을 돌려준다. 원본이 비어 있으면 ([], 'word') 다.
    막는 결함: 시점만 있는 단어(start=end)나 앞 자막과 겹친 단어로 새 자막을 열어 길이 0 자막이 생기고,
          그 자막 때문에 영상 전체 생성이 실패했다(ENGINEERING 5.3 시간 분할).
    """
    validate_interval(seconds)
    if seconds is None:
        return deepcopy(segments), 'original'
    # current: 지금 채우는 자막, bucket: 그 자막이 속한 창 번호, modes: 구간마다 쓴 시각 출처
    result, current, bucket, modes = [], None, None, set()
    for source_index, segment in enumerate(segments):
        atoms, mode = _atoms(segment)
        modes.add(mode)
        for atom in atoms:
            # 이 단어의 창 번호(시작 시각 기준)와, 앞 자막 끝에 맞춰 당긴 실제 시작 시각
            window = math.floor((max(0, atom['start']) + WINDOW_EPSILON) / seconds)
            start = max(0, atom['start'], current['end'] if current else 0)
            # W1: 길이 0 자막을 만들지 않는다 — 시점만 있거나 겹친 단어, 아직 길이 0인 자막 뒤의 단어는 현재 자막에 붙인다
            # 새 자막을 여는 조건: 첫 단어이거나, 창이 바뀌었고 이 단어가 길이를 가지며 현재 자막도 길이를 가진다.
            if current is None or (window != bucket and atom['end'] > start
                                   and current['end'] > current['start']):
                # 채우던 자막을 닫는다. 공백뿐이면 버린다(무음만 있는 빈 자막을 만들지 않는다).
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
    # 마지막으로 채우던 자막을 닫는다.
    if current:
        current['text'] = current['text'].strip()
        if current['text']:
            result.append(current)
    # timing: 모든 구간이 단어 시각이면 'word', 모두 추정이면 'estimated', 섞였으면 'mixed'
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

    호출: regroup
    출력: 조각은 {'start': 초, 'end': 초, 'text'}. 단어 조각의 text 는 앞 공백을 포함한 인식 단어 그대로다.
    주의: 비례 추정은 시간 분할에서만 쓴다. 자동·가독성 재구성(subtitle_reflow)은 비례 시각을 만들지 않는다.
    """
    text = segment['text']
    words = segment.get('words') or []
    # ── 1. 단어 시각 경로: 단어를 이은 문자열이 원문과 같을 때만 ──
    if words and ''.join(word['word'] for word in words).strip() == text.strip():
        previous = float(segment['start'])
        result = []
        for word in words:
            start, end = float(word['start']), float(word['end'])
            # 시각이 NaN·무한이거나 뒤집혔으면 단어 시각을 믿지 않고 추정 경로로 간다.
            if not (math.isfinite(start) and math.isfinite(end) and end >= start):
                break
            # 앞 단어 끝과 구간 시작보다 이르지 않게, 구간 끝을 넘지 않게 자른다.
            start = max(previous, start, float(segment['start']))
            end = min(float(segment['end']), max(start, end))
            # 구간 끝 뒤에서 시작하는 단어면 잘라도 순서가 맞지 않는다. 추정 경로로 간다.
            if end < start:
                break
            result.append({'start': start, 'end': end, 'text': word['word']})
            previous = end
        else:
            # for-else: break 없이 모든 단어를 받아들였을 때만 여기 온다(break 했으면 아래 추정 경로로 간다).
            # W1: 단어 시각이 모두 시점(start=end)이면 자막 경계로 못 쓰므로 구간 추정 시각으로 넘어간다
            if result[-1]['end'] > result[0]['start']:
                return result, 'word'
    # ── 2. 추정 경로 ──
    # 안전한 대체: 기존 공백에서만 나누고 시각은 비례로 추정한다.
    # 정규식 \s*\S+ : 앞 공백을 포함한 어절 하나. 예: "안녕 하세요" → ['안녕', ' 하세요']
    # 조각 글자 수(앞 공백 포함)의 누적 비율로 구간 길이를 나눠 각 조각의 시작·끝을 정한다.
    # 문구에 공백이 아닌 글자가 없으면 pieces 가 비어 반복을 돌지 않는다(total 0 으로 나누는 일이 없다).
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
