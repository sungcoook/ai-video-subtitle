"""
subtitle_results.py - 음성 인식이 끝난 자막을 저장하기 전에 분할하고 검증한다(저장은 하지 않음).

전체 흐름에서의 위치:
  Worker 가 인식(또는 자막 파일 읽기)을 끝내면 Store.complete 가 이 순서로 부른다.
    1. validate_generated_segments(원본 줄)      트랜잭션 밖. 원본이 깨졌으면 분할 계산 전에 멈춘다.
    2. prepare_generated_segments(...)          트랜잭션 밖(분할이 오래 걸려 쓰기 잠금을 잡지 않는다).
                                                자막 파일 작업은 다시 나누지 않으므로 이 단계를 건너뛴다.
    3. validate_generated_segments(분할 결과)   BEGIN IMMEDIATE 안에서 다시 검사한 뒤 segments 행을 저장한다.
  저장 자체는 호출자(store)의 트랜잭션에 남겨, 검증에 실패하면 아무것도 쓰지 않는다.
  왜 따로 있나: 저장 조건 검사를 store.py 의 긴 트랜잭션 코드와 떼어 따로 시험한다
  (tests/test_whitebox_core_store.py·test_subtitle_import.py·test_whitebox_text.py).

의존:
    errors                - DomainError (화면용 한글 오류)
    adaptive_segmentation - TIME_TOLERANCE (밀리초 반올림까지 봐주는 시각 비교 오차 0.001초)
  이 모듈을 쓰는 곳: store(Store.complete). store 는 prepare_generated_segments 를 모듈 전역 이름으로 import 해
    테스트가 patch 할 수 있게 둔다.
"""
# 표준 라이브러리: 시각이 유한한 수인지 검사(math.isfinite)
import math

# 시각·길이 비교 허용 오차(초). 저장·편집·재구성이 같은 값을 쓴다.
from .adaptive_segmentation import TIME_TOLERANCE
# 화면·작업 오류 문구로 전달되는 업무 오류
from .errors import DomainError


def validate_generated_segments(rows, duration):
    """분할된 자막이 저장해도 안전한지 검사한다. 하나라도 어기면 DomainError(저장하지 않음).

    조건: 시작·끝이 bool 이 아닌 유한한 수, 0 ≤ 시작 < 끝, 앞 자막 끝보다 이르지 않음,
          영상 길이(duration, 0 이면 생략) 이내, 문구가 비어 있지 않은 문자열.
          '앞 끝보다 이르지 않음'과 '길이 이내'는 TIME_TOLERANCE(0.001초)만큼 봐준다.
    호출: Store.complete(분할 전 원본 줄, 분할 뒤 저장할 줄 두 번)
    입력: rows - start·end(초)·text 를 가진 사전 목록, duration - 영상 길이(초, jobs.duration)
    출력: 없음. 통과하면 조용히 끝난다.
    왜 bool 을 따로 거르나: Python 에서 True 는 int 1 이라 isinstance 검사만으로는 시각으로 통과한다.
    """
    previous = 0.0
    for row in rows:
        start, end = row.get('start'), row.get('end')
        if (isinstance(start, bool) or isinstance(end, bool)
                or not isinstance(start, (int, float)) or not isinstance(end, (int, float))
                or not math.isfinite(start) or not math.isfinite(end)
                or start < 0 or start >= end or start < previous - TIME_TOLERANCE
                or (duration and end > duration + TIME_TOLERANCE)
                or not isinstance(row.get('text'), str) or not row['text'].strip()):
            raise DomainError('생성 자막의 텍스트·시간 정합성이 올바르지 않아 저장하지 않았습니다.')
        previous = end


def prepare_generated_segments(segments, interval_seconds, mode, *, duration, report, segmenter):
    """segmenter(store.segment_subtitles)로 원본을 표시용 자막으로 나눠 (자막, timing, 안내)를 돌려준다.

    segmenter 를 인자로 받는 이유: 테스트가 store.segment_subtitles 를 patch 하므로 store 가 넘겨 준다.
    원본 시각·영상 길이 검증(ValueError)에 실패하면 화면용 DomainError 로 바꾼다. 원본 파일은 그대로 둔다.
    호출: Store.complete(자막 파일 작업이 아닐 때만)
    입력: segments - 인식 원본 줄, interval_seconds - 시간 간격 분할 초(없으면 None),
          mode - 'time'·'auto'·'adaptive', duration - 영상 길이(초, 0 이면 None 으로 넘겨 길이 검사를 생략),
          report - 분할 판단 근거를 채워 받을 빈 사전(store 가 파일로 남긴다), segmenter - 분할 함수
    출력: (canonical 화면용 자막 줄, timing 분할 결과 출처 표시, note 화면 안내 문구 또는 None)
    """
    try:
        canonical, timing, note = segmenter(
            segments, interval_seconds, mode, duration=duration or None, report=report)
        return canonical, timing, note
    except ValueError:
        raise DomainError('Whisper 원본의 시간·영상 길이 정합성을 확인할 수 없어 새 결과를 저장하지 않았습니다. 원본 파일은 보존됩니다.') from None
