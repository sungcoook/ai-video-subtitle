"""
waveforms.py - 처리 현황의 현재 영상에 그릴 실제 오디오 파형(구간별 음량)을 만든다. 읽기 전용.

전체 흐름에서의 위치:
  GET /api/videos/{id}/waveform (video_routes) → Waveforms.response() → get()
  → 화면 file-waveforms.js 가 WaveSurfer 로 peaks 를 그린다. 실패(422·429)하면 화면은 일반 진행 막대를 쓴다.
  음성 인식·체크포인트와는 독립이다(같은 파일을 읽기만 한다).

제한 (ENGINEERING 6):
  1. 8kHz mono 로 스트리밍 디코딩해 영상 전체를 8,192개 버킷으로 나누고 버킷마다 RMS(평균 음량)를 남긴다.
     RMS 상위 0.5% 값을 1로 맞추고 제곱근을 씌워 [-v, v] 쌍으로 보낸다. 최소·최대 봉우리를 쓰면 크게 녹음돼
     잘린(클리핑) 영상은 말소리 칸마다 봉우리가 최대치에 닿아 파형이 사각형으로 보였다(ENGINEERING 6).
  2. 동시 추출은 1개(다른 요청은 429), 결과는 LRU 캐시 16개.
  3. 영상 길이 3시간 이하만 지원한다. 디코딩한 샘플이 길이+60초를 넘으면 중단한다.
  4. 브라우저가 연결을 끊으면 추출을 멈춘다(499).

의존:
    av(PyAV)    - 디코딩. 테스트가 backend.app.waveforms.av.open 을 patch 한다.
    numpy       - 버킷 음량 계산
    file_safety - regular_media_file, media_probe - NO_AUDIO_MESSAGE
"""
import asyncio
import math
import threading
from collections import OrderedDict

import av
import numpy as np

from .errors import DomainError
from .file_safety import regular_media_file
from .media_probe import NO_AUDIO_MESSAGE

RATE = 8000                   # 파형용 디코딩 샘플레이트(Hz). 모양만 그리면 되므로 낮게 둔다
BINS = 8192                   # 영상 전체를 나누는 버킷 수
CACHE_SIZE = 16               # LRU 캐시 항목 수
MAX_DURATION = 3 * 3600       # 지원하는 최대 영상 길이(초)
DECODE_SLACK_SECONDS = 60     # 디코딩 샘플이 영상 길이보다 이만큼 길어지면 중단(초)
DISCONNECT_POLL_SECONDS = .15 # 브라우저 연결 끊김 확인 간격(초)
PEAK_DECIMALS = 5             # 응답 JSON 크기를 줄이려고 반올림하는 자릿수
# 소리가 있는 버킷 RMS 의 이 백분위를 1(꽉 찬 높이)로 맞춘다. 순간적인 큰 소리 하나가 전체를 납작하게 만들지 않게 한다.
# 경험적 값(평가 영상 4개 측정, ENGINEERING 6 파형): 클리핑 영상도 80% 이상 높이 칸이 61% → 9%.
REFERENCE_PERCENTILE = 99.5
DISPLAY_EXPONENT = .5         # 작은 소리도 보이게 하는 지수(제곱근). 경험적 값(위와 같은 측정)


class Waveforms:
    """파형 추출기. 앱에 하나만 두고 여러 요청 스레드가 함께 쓴다.

    lock - 동시 추출 1개 제한(기다리지 않고 바로 429), cache_lock - 캐시 보호, closing - 서버 종료 신호
    """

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
        """get() 을 스레드에서 돌리면서 브라우저 연결이 끊기면 취소 신호를 보낸다."""
        cancelled = threading.Event()
        task = asyncio.create_task(asyncio.to_thread(self.get, job, cancelled))
        # 끊긴 요청이 더 이상 기다리지 않아도 예외를 꺼내 'never retrieved' 경고를 막는다.
        task.add_done_callback(lambda done: done.exception() if not done.cancelled() else None)
        try:
            while not task.done():
                await asyncio.wait({task}, timeout=DISCONNECT_POLL_SECONDS)
                if await request.is_disconnected():
                    raise DomainError('파형 요청이 취소되었습니다.', 499)
            return await task
        finally:
            cancelled.set()

    def get(self, job, cancelled=None):
        """영상 하나의 파형 {'version': 2, 'duration': 초, 'sample_rate', 'peaks': [-음량, 음량, ...]}.

        캐시 키: 작업 ID·파일 해시·경로·크기·수정 시각(파일이 바뀌면 다시 만든다).
        실패: 길이 초과·오디오 없음·디코딩 오류 → 422, 다른 추출 중 → 429, 취소·종료 → 499.
        """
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

        def check():
            if self.closing.is_set() or (cancelled and cancelled.is_set()):
                raise DomainError('파형 요청이 취소되었습니다.', 499)

        try:
            # ── 1. 스트리밍 디코딩하며 버킷별 제곱합·샘플 수 ──
            energy, counts = np.zeros(BINS), np.zeros(BINS)
            decoded = 0
            check()
            with av.open(str(path), options={'protocol_whitelist': 'file'}) as container:
                if not container.streams.audio:
                    raise DomainError(NO_AUDIO_MESSAGE, 422)
                stream = container.streams.audio[0]
                resampler = av.AudioResampler(format='fltp', layout='mono', rate=RATE)
                origin = (container.start_time or 0) / av.time_base

                def collect(frame):
                    """프레임 샘플을 시각으로 버킷 번호에 대응시켜 제곱합·샘플 수를 더한다."""
                    nonlocal decoded, energy, counts
                    check()
                    values = frame.to_ndarray().reshape(-1)
                    count = len(values)
                    # 프레임 시각이 없으면 지금까지 디코딩한 샘플 수로 위치를 잇는다.
                    position = float(frame.time) - origin if frame.time is not None else decoded / RATE
                    times = position + np.arange(len(values)) / RATE
                    indices = np.floor(times * BINS / duration).astype(np.int64)
                    valid = (indices >= 0) & (indices < BINS)
                    values = np.clip(np.nan_to_num(values[valid], nan=0, posinf=0, neginf=0), -1, 1)
                    energy += np.bincount(indices[valid], weights=values.astype(np.float64) ** 2, minlength=BINS)
                    counts += np.bincount(indices[valid], minlength=BINS)
                    decoded += count
                    if decoded > (min(duration, MAX_DURATION) + DECODE_SLACK_SECONDS) * RATE:
                        raise DomainError('오디오 길이 제한으로 기본 진행률을 표시합니다.', 422)

                for frame in container.decode(stream):
                    check()
                    for output in resampler.resample(frame):
                        collect(output)
                for output in resampler.resample(None):   # 리샘플러에 남은 샘플까지 비운다
                    collect(output)
            if not decoded:
                raise DomainError('파형을 만들 오디오 샘플이 없습니다.', 422)
            check()

            # ── 2. 음량을 기준값에 맞춰 [-v, v] 쌍으로 펼쳐 캐시에 넣기 ──
            rms = np.sqrt(energy / np.maximum(counts, 1))
            audible = rms[rms > 0]
            reference = np.percentile(audible, REFERENCE_PERCENTILE) if audible.size else 0
            # 완전한 무음이면 기준이 0 이라 나누지 않고 평평한 0 을 보낸다.
            levels = np.clip(rms / reference, 0, 1) ** DISPLAY_EXPONENT if reference > 0 else np.zeros(BINS)
            peaks = np.column_stack((-levels, levels)).reshape(-1)
            result = {'version': 2, 'duration': duration, 'sample_rate': RATE,
                      'peaks': np.round(peaks, PEAK_DECIMALS).tolist()}
            with self.cache_lock:
                self.cache[key] = result
                while len(self.cache) > CACHE_SIZE:
                    self.cache.popitem(last=False)
            return result
        except DomainError:
            raise
        except Exception:
            raise DomainError('이 파일의 파형을 만들 수 없어 기본 진행률을 표시합니다.', 422) from None
        finally:
            self.lock.release()
