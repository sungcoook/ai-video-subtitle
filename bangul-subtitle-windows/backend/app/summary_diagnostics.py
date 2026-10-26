"""Bounded, content-minimal diagnostics for whole-summary failures."""
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import threading
import traceback


def exception_frames(exc, limit=8):
    """Return call sites without source paths, locals, or exception payloads."""
    frames = traceback.extract_tb(exc.__traceback__)[-limit:]
    return [dict(file=Path(frame.filename).name, line=frame.lineno, function=frame.name)
            for frame in frames]


class SummaryErrorLog:
    """Append structured JSONL records and retain only a small local history."""

    MAX_BYTES = 4 * 1024 * 1024
    BACKUPS = 3

    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.Lock()

    def _rotate(self):
        if not self.path.exists() or self.path.stat().st_size < self.MAX_BYTES:
            return
        for index in range(self.BACKUPS, 0, -1):
            old = self.path.with_name(self.path.name + f'.{index}')
            if not old.exists():
                continue
            if index == self.BACKUPS:
                old.unlink()
            else:
                old.replace(self.path.with_name(self.path.name + f'.{index+1}'))
        self.path.replace(self.path.with_name(self.path.name + '.1'))

    def write(self, record):
        item = dict(record)
        item['timestamp'] = datetime.now(timezone.utc).isoformat(timespec='milliseconds')
        try:
            line = (json.dumps(item, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n').encode('utf-8')
            if len(line) > 64 * 1024:
                raise ValueError('diagnostic record exceeds size limit')
            with self.lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self._rotate()
                with self.path.open('ab') as stream:
                    stream.write(line)
        except (OSError, TypeError, ValueError, OverflowError) as exc:
            logging.getLogger('uvicorn.error').warning('summary_diagnostic_write_failed %s', type(exc).__name__)
