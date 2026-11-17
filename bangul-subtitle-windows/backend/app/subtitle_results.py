"""
subtitle_results.py - 음성 인식이 끝난 자막을 저장하기 전에 분할하고 검증한다(저장은 하지 않음).

전체 흐름에서의 위치:
  store.complete (한 트랜잭션 안) → prepare_generated_segments() → validate_generated_segments() → segments 행 저장
  저장 자체는 호출자(store)의 트랜잭션에 남겨, 검증에 실패하면 아무것도 쓰지 않는다.

의존:
    errors - DomainError (화면용 한글 오류)
"""
import math

from .adaptive_segmentation import TIME_TOLERANCE
from .errors import DomainError


def validate_generated_segments(rows, duration):
    """분할된 자막이 저장해도 안전한지 검사한다. 하나라도 어기면 DomainError(저장하지 않음).

    조건: 시작·끝이 bool 이 아닌 유한한 수, 0 ≤ 시작 < 끝, 앞 자막 끝보다 이르지 않음,
          영상 길이(duration, 0 이면 생략) 이내, 문구가 비어 있지 않은 문자열.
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
    """
    try:
        canonical, timing, note = segmenter(
            segments, interval_seconds, mode, duration=duration or None, report=report)
        return canonical, timing, note
    except ValueError:
        raise DomainError('Whisper 원본의 시간·영상 길이 정합성을 확인할 수 없어 새 결과를 저장하지 않았습니다. 원본 파일은 보존됩니다.') from None
