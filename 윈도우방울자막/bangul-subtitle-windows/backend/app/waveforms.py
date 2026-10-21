"""Bounded, read-only waveform envelopes. Independent of recognition/checkpoints."""
import asyncio
from collections import OrderedDict
import math
import threading
import time

import av
import numpy as np

from .file_safety import regular_media_file
from .media_probe import NO_AUDIO_MESSAGE
from .store import DomainError

RATE, BINS, CACHE_SIZE = 8000, 8192, 16
MAX_DURATION, MAX_SECONDS = 3 * 3600, 25


class Waveforms:
    def __init__(self):
        self.lock = threading.Lock()
        self.cache_lock = threading.Lock()
        self.cache = OrderedDict()
        self.closing = threading.Event()

    def close(self):
        self.closing.set()
        with self.cache_lock:
            self.cache.clear()

    async def response(self, job, request):
        cancelled = threading.Event()
        task = asyncio.create_task(asyncio.to_thread(self.get, job, cancelled))
        # Retrieve an exception even when a disconnected request stops awaiting.
        task.add_done_callback(lambda done: done.exception() if not done.cancelled() else None)
        try:
            while not task.done():
                await asyncio.wait({task}, timeout=.15)
                if await request.is_disconnected():
                    raise DomainError('파형 요청이 취소되었습니다.', 499)
            return await task
        finally:
            cancelled.set()

    def get(self, job, cancelled=None):
        path = regular_media_file(job['path'])
        info = path.stat()
        duration = float(job['duration'])
        if not math.isfinite(duration) or not 0 < duration <= MAX_DURATION:
            raise DomainError('긴 영상은 파형 대신 기본 진행률을 표시합니다.', 422)
        key = (job['id'], job['digest'], str(path), info.st_size, info.st_mtime_ns)
        with self.cache_lock:
            if key in self.cache:
                self.cache.move_to_end(key)
                return self.cache[key]
        if not self.lock.acquire(blocking=False):
            raise DomainError('다른 파형을 준비 중입니다. 잠시 후 다시 요청해주세요.', 429)
        started = time.monotonic()
        def check():
            if self.closing.is_set() or (cancelled and cancelled.is_set()):
                raise DomainError('파형 요청이 취소되었습니다.', 499)
            if time.monotonic() - started > MAX_SECONDS:
                raise DomainError('파형 준비 시간이 길어 기본 진행률을 표시합니다.', 422)
        try:
            lows, highs = np.zeros(BINS, np.float32), np.zeros(BINS, np.float32)
            decoded = 0
            check()
            with av.open(str(path), options={'protocol_whitelist': 'file'}) as container:
                if not container.streams.audio:
                    raise DomainError(NO_AUDIO_MESSAGE, 422)
                stream = container.streams.audio[0]
                stream.codec_context.thread_count = 1
                resampler = av.AudioResampler(format='fltp', layout='mono', rate=RATE)
                origin = (container.start_time or 0) / av.time_base
                def collect(frame):
                    nonlocal decoded
                    check()
                    values = frame.to_ndarray().reshape(-1)
                    count = len(values)
                    position = float(frame.time) - origin if frame.time is not None else decoded / RATE
                    indices = np.floor((position + np.arange(len(values)) / RATE) * BINS / duration).astype(np.int64)
                    valid = (indices >= 0) & (indices < BINS)
                    values = np.clip(np.nan_to_num(values[valid], nan=0, posinf=0, neginf=0), -1, 1)
                    np.minimum.at(lows, indices[valid], values)
                    np.maximum.at(highs, indices[valid], values)
                    decoded += count
                    if decoded > (min(duration, MAX_DURATION) + 60) * RATE:
                        raise DomainError('오디오 길이 제한으로 기본 진행률을 표시합니다.', 422)
                for frame in container.decode(stream):
                    check()
                    for output in resampler.resample(frame): collect(output)
                for output in resampler.resample(None): collect(output)
            if not decoded:
                raise DomainError('파형을 만들 오디오 샘플이 없습니다.', 422)
            check()
            peaks = np.column_stack((lows, highs)).reshape(-1)
            result = {'version': 1, 'duration': duration, 'sample_rate': RATE,
                      'peaks': np.round(peaks, 5).tolist()}
            with self.cache_lock:
                self.cache[key] = result
                while len(self.cache) > CACHE_SIZE: self.cache.popitem(last=False)
            return result
        except DomainError:
            raise
        except Exception:
            raise DomainError('이 파일의 파형을 만들 수 없어 기본 진행률을 표시합니다.', 422) from None
        finally:
            self.lock.release()
