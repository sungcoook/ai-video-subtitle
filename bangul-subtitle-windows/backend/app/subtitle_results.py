"""Validation and preparation only; persistence stays in the caller transaction."""
import math

from .errors import DomainError


def validate_generated_segments(rows, duration):
    previous = 0.0
    for row in rows:
        start, end = row.get('start'), row.get('end')
        if (isinstance(start, bool) or isinstance(end, bool)
                or not isinstance(start, (int, float)) or not isinstance(end, (int, float))
                or not math.isfinite(start) or not math.isfinite(end)
                or start < 0 or start >= end or start < previous - .001
                or (duration and end > duration + .001)
                or not isinstance(row.get('text'), str) or not row['text'].strip()):
            raise DomainError('생성 자막의 텍스트·시간 정합성이 올바르지 않아 저장하지 않았습니다.')
        previous = end


def prepare_generated_segments(segments, interval_seconds, mode, *, duration, report, segmenter):
    try:
        canonical, timing, note = segmenter(
            segments, interval_seconds, mode, duration=duration or None, report=report)
        return canonical, timing, note
    except ValueError:
        raise DomainError('Whisper 원본의 시간·영상 길이 정합성을 확인할 수 없어 새 결과를 저장하지 않았습니다. 원본 파일은 보존됩니다.') from None
