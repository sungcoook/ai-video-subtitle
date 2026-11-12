"""
diagnostics.py - 실패 원인을 남기는 작은 JSONL 진단 로그.

쓰는 곳:
  .state/summary-errors.jsonl     전체 요약 실패 (summary_service, summary_generation)
  .state/clip-retry-errors.jsonl  구간 다시 인식 실패 (clip_retry)

원칙:
  - 자막 본문·모델 응답·파일 경로는 기록하지 않는다(일반 로그의 describe() 도 같다). 단계·오류 코드·호출 위치(파일명:줄)·시간만 남긴다.
  - 한 줄은 64KiB 이하, 파일은 4MiB 를 넘으면 회전하고 이전 파일 3개(.1 .2 .3)만 남긴다.
  - 로그 쓰기에 실패해도 본 작업은 실패시키지 않는다(경고만 남긴다).
"""
import json
import logging
import threading
import traceback
from datetime import datetime, timezone
from pathlib import Path


def exception_frames(exc, limit=8):
    """예외가 지나온 호출 위치 목록(마지막 limit 개). 경로·지역 변수·예외 문구는 넣지 않는다."""
    frames = traceback.extract_tb(exc.__traceback__)[-limit:]
    return [dict(file=Path(frame.filename).name, line=frame.lineno, function=frame.name)
            for frame in frames]


def describe(exc, limit=3):
    """로그 한 줄용 실패 요약: 예외 종류와 마지막 호출 위치들. 예) KeyError at store.py:412 batch < worker.py:520 batch

    왜: 예외 종류만 남기면 어디서 났는지 찾을 수 없다. 경로·예외 문구(자막·파일 이름이 섞일 수 있다)는 넣지 않는다.
    """
    frames = reversed(exception_frames(exc, limit))
    where = ' < '.join(f"{frame['file']}:{frame['line']} {frame['function']}" for frame in frames)
    return f'{type(exc).__name__} at {where}' if where else type(exc).__name__


class ErrorLog:
    """구조화된 레코드(dict)를 한 줄 JSON 으로 덧붙이는 진단 로그. 여러 스레드에서 써도 된다."""

    MAX_BYTES = 4 * 1024 * 1024    # 이 크기를 넘으면 회전
    BACKUPS = 3                    # 남겨 둘 이전 파일 수
    MAX_LINE_BYTES = 64 * 1024     # 레코드 하나의 최대 크기

    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.Lock()

    def _rotate(self):
        """log → log.1 → log.2 → log.3 순으로 밀고, 가장 오래된 것은 지운다."""
        if not self.path.exists() or self.path.stat().st_size < self.MAX_BYTES:
            return
        for index in range(self.BACKUPS, 0, -1):
            old = self.path.with_name(self.path.name + f'.{index}')
            if not old.exists():
                continue
            if index == self.BACKUPS:
                old.unlink()
            else:
                old.replace(self.path.with_name(self.path.name + f'.{index + 1}'))
        self.path.replace(self.path.with_name(self.path.name + '.1'))

    def write(self, record):
        """record 에 UTC 시각을 붙여 기록한다. 실패해도 예외를 밖으로 내보내지 않는다."""
        item = dict(record)
        item['timestamp'] = datetime.now(timezone.utc).isoformat(timespec='milliseconds')
        try:
            line = (json.dumps(item, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n').encode('utf-8')
            if len(line) > self.MAX_LINE_BYTES:
                raise ValueError('diagnostic record exceeds size limit')
            with self.lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self._rotate()
                with self.path.open('ab') as stream:
                    stream.write(line)
        except (OSError, TypeError, ValueError, OverflowError) as exc:
            logging.getLogger('uvicorn.error').warning('summary_diagnostic_write_failed %s', type(exc).__name__)
