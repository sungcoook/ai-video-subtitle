"""
waveforms.py - 처리 현황의 현재 영상에 그릴 실제 오디오 파형(구간별 음량)을 만든다. 읽기 전용.

전체 흐름에서의 위치:
  GET /api/videos/{id}/waveform (video_routes) → Waveforms.response() → get()
  → 화면 file-waveforms.js 가 WaveSurfer 로 peaks 를 그린다. 실패(422·429)하면 화면은 일반 진행 막대를 쓴다.
  음성 인식·체크포인트와는 독립이다(같은 파일을 읽기만 한다).
  디코딩은 자식 프로세스(python -m backend.app.waveforms <경로> <길이>)가 하고, 칸별 음량을 stdout 으로 돌려준다.
  만든 칸별 음량은 data/checkpoints/<작업 ID>/waveform-<원본 해시>.npy 로 저장해, 서버를 다시 켜도 다시 디코딩하지 않는다.
  음성 인식의 16kHz 오디오로는 만들지 않는다. 8kHz 리샘플과 고주파 성분이 달라 화면 파형 모양이 바뀌었다(ENGINEERING 6).

제한 (ENGINEERING 6):
  1. 8kHz mono 로 스트리밍 디코딩해 영상 전체를 8,192개 버킷으로 나누고 버킷마다 RMS(평균 음량)를 남긴다.
     가장 큰 버킷 RMS 를 1로 맞춰 [-v, v] 쌍으로 보낸다. 최소·최대 봉우리를 쓰면 크게 녹음돼 잘린(클리핑)
     영상은 말소리 칸마다 봉우리가 최대치에 닿아 파형이 사각형으로 보였다(ENGINEERING 6).
     짧은 딸깍 소리 하나는 칸의 평균 음량을 거의 올리지 않으므로 최대값으로 맞춰도 전체가 납작해지지 않는다.
  2. 동시 추출은 1개, 메모리 결과는 LRU 캐시 16개(디스크 파일은 작업 폴더와 함께 옮겨지고 지워진다). 다른 영상 요청은 429(화면이 1.5초 뒤 다시 묻는다),
     같은 영상 요청은 돌고 있는 추출을 기다려 그 결과를 받는다(새로고침·두 번째 탭).
  3. 영상 길이 5시간 이하만 지원한다(2026-11-02 사용자 지시, 4시간 강의 대비). 디코딩한 샘플이 길이+60초를 넘으면 중단한다.
  4. 브라우저가 연결을 끊으면 response() 가 알아채고 추출(자식 프로세스)을 멈춘다(499).
     main.SecurityGuard 가 순수 ASGI 라서 끊김 신호가 여기까지 온다(BaseHTTPMiddleware 로 바꾸면 보지 못한다).
  5. 작업 초기화가 옮길 영상은 추출을 멈추고 새로 시작하지 않는다(release). 추출이 영상을 연 동안
     Windows 는 그 폴더를 옮기지 못해 '작업 중단' 첫 시도가 실패했다(WinError 5).
  6. 디코딩은 자식 프로세스에서 한다. 서버 스레드로 돌리면 같은 프로세스의 음성 인식 스레드와 GIL 을 다퉈
     27분 영상이 16초 대신 4분 넘게 걸렸고, 그동안 화면은 '오디오 추출 중'에 머물렀다(ENGINEERING 6).
     취소·release·서버 종료는 자식을 끝내 파일을 놓게 한다.
  7. 저장본이 없는 영상은 start_backfill 스레드가 하나씩 미리 만들어 둔다. 영상을 열 때 기다리지 않게 하려는 것이다(ENGINEERING 6).
     자식은 낮은 우선순위로 돌려 음성 인식을 늦추지 않고, 화면 요청이 오면 멈춰 자리를 내주며 나중에 다시 만든다.

의존:
    av(PyAV)    - 디코딩(자식 프로세스 안). 테스트는 subprocess.Popen·child_command 를 patch 한다.
    subprocess  - 자식 프로세스 실행·종료
    numpy       - 버킷 음량 계산
    file_safety - regular_media_file, safe_directory, atomic_write_bytes, is_link, media_probe - LOCAL_FILE_ONLY, NO_AUDIO_MESSAGE
"""
import asyncio
import logging
import math
import os
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from pathlib import Path

import av
import numpy as np

from .diagnostics import describe
from .errors import DomainError
from .file_safety import SAFE_IDENTIFIER, atomic_write_bytes, is_link, regular_media_file, safe_directory
from .media_probe import LOCAL_FILE_ONLY, NO_AUDIO_MESSAGE

RATE = 8000                   # 파형용 디코딩 샘플레이트(Hz). 모양만 그리면 되므로 낮게 둔다
BINS = 8192                   # 영상 전체를 나누는 버킷 수
CACHE_SIZE = 16               # LRU 캐시 항목 수
MAX_DURATION = 5 * 3600       # 지원하는 최대 영상 길이(초)
DECODE_SLACK_SECONDS = 60     # 디코딩 샘플이 영상 길이보다 이만큼 길어지면 중단(초)
DISCONNECT_POLL_SECONDS = .15 # 브라우저 연결 끊김 확인 간격(초)
PEAK_DECIMALS = 5             # 응답 JSON 크기를 줄이려고 반올림하는 자릿수
RELEASE_TIMEOUT_SECONDS = 5   # release 가 추출이 파일을 놓기를 기다리는 최대 시간(초). 취소는 프레임마다 확인해 보통 즉시다
RELEASE_POLL_SECONDS = .05    # release 가 추출 종료를 확인하는 간격(초)
CHILD_POLL_SECONDS = .1       # 자식 프로세스 추출 중 취소·release·종료를 확인하는 간격(초)
CHILD_DOMAIN_ERROR = 3        # 자식이 화면에 보일 문구(stderr)와 함께 끝날 때의 종료 코드
PACKAGE_ROOT = Path(__file__).resolve().parents[2]   # python -m backend.app.waveforms 가 패키지를 찾는 위치
SAVED_FILE = 'waveform-{}.npy'   # 작업 체크포인트 폴더 안 저장 이름. 원본 해시를 넣어 다른 파일의 파형을 쓰지 않는다
BACKFILL_SCAN_SECONDS = 30    # 저장본 없는 영상을 다시 찾는 간격(초). 서버가 막 켜졌을 때도 이만큼 쉬고 시작한다
BACKFILL_RETRY_SECONDS = 5    # 화면 요청에 자리를 내준 뒤 다음 영상을 시도하기까지 쉬는 시간(초)


def child_command(path, duration):
    """파형 자식 프로세스 명령. 테스트가 파일을 연 채 기다리는 명령으로 바꿔 끼운다."""
    return [sys.executable, '-B', '-m', 'backend.app.waveforms', str(path), repr(duration)]


def saved_levels(folder, digest):
    """save_levels 가 저장한 칸별 음량. 없거나 형식이 어긋나면 None(다시 만든다)."""
    path = folder / SAVED_FILE.format(digest)
    if not SAFE_IDENTIFIER.fullmatch(digest) or is_link(path) or not path.is_file():
        return None
    try:
        levels = np.load(path, allow_pickle=False).astype(np.float64)
    except (OSError, ValueError):
        return None
    if levels.shape != (BINS,) or not np.isfinite(levels).all() or levels.min() < 0 or levels.max() > 1:
        return None
    return levels


def save_levels(folder, digest, levels):
    """칸별 음량을 작업 체크포인트 폴더에 원자적으로 저장한다(float64 그대로, 약 64KB). 작업 초기화가 폴더째 옮긴다.

    float64 로 두어야 저장본으로 만든 응답이 새로 추출한 응답과 똑같다(파형 모양을 바꾸지 않는다).
    """
    if not SAFE_IDENTIFIER.fullmatch(digest):
        return
    folder.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(folder / SAVED_FILE.format(digest),
                       lambda file: np.save(file, levels.astype('<f8'), allow_pickle=False))


def decode_levels(path, duration):
    """영상 오디오를 BINS 칸의 RMS 음량(가장 큰 칸 = 1)으로 만든다. 자식 프로세스에서 돈다.

    실패: 오디오 없음·길이 초과·샘플 없음 → DomainError(422). 그 밖의 디코딩 오류는 그대로 올린다.
    """
    # ── 1. 스트리밍 디코딩하며 버킷별 제곱합·샘플 수 ──
    energy, counts = np.zeros(BINS), np.zeros(BINS)
    decoded = 0
    with av.open(str(path), options=LOCAL_FILE_ONLY) as container:
        if not container.streams.audio:
            raise DomainError(NO_AUDIO_MESSAGE, 422)
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format='fltp', layout='mono', rate=RATE)
        origin = (container.start_time or 0) / av.time_base

        def collect(frame):
            """프레임 샘플을 시각으로 버킷 번호에 대응시켜 제곱합·샘플 수를 더한다."""
            nonlocal decoded, energy, counts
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
            for output in resampler.resample(frame):
                collect(output)
        for output in resampler.resample(None):   # 리샘플러에 남은 샘플까지 비운다
            collect(output)
    if not decoded:
        raise DomainError('파형을 만들 오디오 샘플이 없습니다.', 422)

    # ── 2. 가장 큰 음량을 1로 맞추기 ──
    rms = np.sqrt(energy / np.maximum(counts, 1))
    loudest = rms.max()
    # 완전한 무음이면 0 으로 나누지 않고 평평한 0 을 보낸다.
    return rms / loudest if loudest > 0 else rms


class Waveforms:
    """파형 추출기. 앱에 하나만 두고 여러 요청 스레드가 함께 쓴다.

    lock - 동시 추출 1개 제한(기다리지 않고 바로 429), cache_lock - 캐시 보호, closing - 서버 종료 신호
    released - 작업 초기화가 옮길 경로(폴더·파일) 묶음, active - 지금 추출 중인 영상 경로
    root - 칸별 음량을 저장·재사용할 체크포인트 폴더(data/checkpoints). None 이면 저장하지 않는다(단위 테스트)
    background_active - 지금 추출이 미리 만들기인가, preempt - 미리 만들기를 멈추라는 화면 요청 신호
    """

    def __init__(self, root=None):
        self.root = root
        self.lock = threading.Lock()
        self.cache_lock = threading.Lock()
        self.cache = OrderedDict()
        self.closing = threading.Event()
        self.released = ()   # 통째로 바꿔 끼운다(추출 스레드가 잠금 없이 읽는다)
        self.active = None
        self.background_active = False
        self.preempt = threading.Event()
        self.thread = None

    def release(self, paths, timeout=RELEASE_TIMEOUT_SECONDS):
        """작업 초기화가 옮길 경로 아래 영상의 파형 추출을 멈추고 새 추출을 막는다. 추출이 파일을 놓을 때까지 기다린다.

        호출: ResetJobs.finish (파일을 옮기기 직전)
        입력: paths - 옮길 폴더·파일 경로들
        출력: 제한 시간 안에 그 경로의 추출이 끝났으면 True
        왜: 추출(PyAV 디코딩)이 영상 파일을 여는 동안 Windows 는 그 폴더를 옮기지 못한다(WinError 5).
        """
        self.released = self.released + tuple(Path(path).absolute() for path in paths)
        deadline = time.monotonic() + timeout
        while True:
            active = self.active   # 추출 스레드가 바꿀 수 있어 한 번만 읽는다
            if active is None or not self.is_released(active):
                return True
            if time.monotonic() > deadline:
                return False
            time.sleep(RELEASE_POLL_SECONDS)

    def is_released(self, path):
        """path 가 작업 초기화가 옮길 경로(또는 그 아래)인가."""
        path = Path(path).absolute()
        return any(path == root or path.is_relative_to(root) for root in self.released)

    def close(self):
        self.closing.set()
        with self.cache_lock:
            self.cache.clear()
        if self.thread:
            self.thread.join(RELEASE_TIMEOUT_SECONDS)   # 자식이 끝나 영상 파일을 놓고, DB 를 닫기 전에 스레드가 멈춘다

    def start_backfill(self, jobs):
        """저장본 없는 영상의 파형을 미리 만드는 스레드를 켠다. jobs() 는 영상 행(id·path·digest·duration)을 앞설 순서로 준다."""
        self.thread = threading.Thread(target=self._backfill, args=(jobs,), name='waveform-backfill', daemon=True)
        self.thread.start()

    def _backfill(self, jobs):
        """BACKFILL_SCAN_SECONDS 마다 저장본 없는 영상을 찾아 하나씩 만든다. 서버가 닫힐 때까지 돈다."""
        finished = set()   # 이번 서버 실행에서 다시 시도하지 않을 영상(저장했거나 만들 수 없는 영상)
        while not self.closing.wait(BACKFILL_SCAN_SECONDS):
            try:
                pending = [job for job in jobs() if job['id'] not in finished and not self._is_saved(job)]
            except Exception as exc:
                logging.error('Waveform backfill scan failed (%s)', describe(exc))
                continue
            for job in pending:
                if self.closing.is_set():
                    return
                try:
                    self.get(job, background=True)
                except DomainError as exc:
                    if exc.status not in (429, 499):   # 오디오 없음·파일 없음 등은 다시 해도 같다
                        finished.add(job['id'])
                    elif self.closing.wait(BACKFILL_RETRY_SECONDS):   # 화면 요청 중이다. 멈춘 영상은 다음 검사에서 다시 만든다
                        return
                except Exception as exc:
                    logging.error('Waveform backfill failed (%s)', describe(exc))
                    finished.add(job['id'])
                else:
                    finished.add(job['id'])

    def _is_saved(self, job):
        """이 영상의 저장본이 있는가. 내용 검사는 실제로 읽을 때(saved_levels) 한다."""
        return (safe_directory(self.root, job['id']) / SAVED_FILE.format(job['digest'])).is_file()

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

    def get(self, job, cancelled=None, background=False):
        """영상 하나의 파형 {'version': 2, 'duration': 초, 'sample_rate', 'peaks': [-음량, 음량, ...]}.

        캐시 키: 작업 ID·파일 해시·경로·크기·수정 시각(파일이 바뀌면 다시 만든다).
        메모리에 없으면 저장된 파일(saved_levels)을 먼저 쓰고, 그것도 없을 때만 디코딩한 뒤 저장한다.
        실패: 길이 초과·오디오 없음·디코딩 오류 → 422, 다른 추출 중 → 429, 취소·종료 → 499.
        background=True(미리 만들기): 낮은 우선순위로 저장까지만 하고 None 을 돌려준다. 화면 요청이 오면 499 로 멈춘다.
        """
        path = regular_media_file(job['path'])
        info = path.stat()
        duration = float(job['duration'])
        if not math.isfinite(duration) or not 0 < duration <= MAX_DURATION:
            raise DomainError('긴 영상은 파형 대신 기본 진행률을 표시합니다.', 422)
        if self.is_released(path):
            raise DomainError('작업 초기화 중인 영상이라 파형 대신 기본 진행률을 표시합니다.', 422)
        key = (job['id'], job['digest'], str(path), info.st_size, info.st_mtime_ns)
        with self.cache_lock:
            if key in self.cache:
                self.cache.move_to_end(key)
                return self.cache[key]
        folder = safe_directory(self.root, job['id']) if self.root else None
        levels = saved_levels(folder, job['digest']) if folder else None
        if levels is not None:
            return self.remember(key, levels, duration)
        if not self.lock.acquire(blocking=False):
            if background or (self.active != path and not self.background_active):
                raise DomainError('다른 파형을 준비 중입니다. 잠시 후 다시 요청해주세요.', 429)
            # 같은 영상의 추출이 이미 돈다(다른 탭·새로고침 직후의 요청). 끝나기를 기다렸다가 그 결과를 쓴다.
            # 예전에는 429 를 받은 화면이 재시도를 금방 다 쓰고 '파형을 표시할 수 없습니다'로 굳었다.
            # 미리 만들기가 돌고 있으면 영상이 같아도 멈추게 한다. 낮은 우선순위라 인식 중에는 한없이 느릴 수 있다.
            while not self.lock.acquire(timeout=CHILD_POLL_SECONDS):
                if self.background_active:
                    self.preempt.set()
                if self.closing.is_set() or (cancelled and cancelled.is_set()) or self.is_released(path):
                    raise DomainError('파형 요청이 취소되었습니다.', 499)
            with self.cache_lock:
                cached = self.cache.get(key)
            if cached is not None:
                self.lock.release()
                return cached
        # 첫 check() 전에 기록한다. 그래야 release 가 이 추출을 놓치지 않는다(파일을 열기 전에 멈추거나, 연 뒤면 기다린다).
        self.active = path
        self.background_active = background
        self.preempt.clear()

        def check():
            if self.closing.is_set() or (cancelled and cancelled.is_set()) or self.is_released(path) \
                    or (background and self.preempt.is_set()):
                raise DomainError('파형 요청이 취소되었습니다.', 499)

        try:
            check()
            levels = self._extract(path, duration, check, background)
            check()
            if folder:
                try:
                    save_levels(folder, job['digest'], levels)
                except OSError:
                    pass   # 저장하지 못해도 이번 파형은 보낸다. 다음 서버 실행에서 한 번 더 디코딩할 뿐이다
            return None if background else self.remember(key, levels, duration)   # 미리 만들기가 메모리 캐시를 밀어내지 않게 한다
        except DomainError:
            raise
        except Exception as exc:
            logging.error('Waveform extraction failed (%s)', describe(exc))
            raise DomainError('이 파일의 파형을 만들 수 없어 기본 진행률을 표시합니다.', 422) from None
        finally:
            self.active = None   # _extract 가 자식 프로세스를 끝낸(파일을 닫은) 뒤다
            self.background_active = False
            self.lock.release()

    def remember(self, key, levels, duration):
        """칸별 음량을 화면 응답 모양([-v, v] 쌍)으로 바꿔 메모리 캐시에 넣고 돌려준다."""
        peaks = np.column_stack((-levels, levels)).reshape(-1)
        result = {'version': 2, 'duration': duration, 'sample_rate': RATE,
                  'peaks': np.round(peaks, PEAK_DECIMALS).tolist()}
        with self.cache_lock:
            self.cache[key] = result
            while len(self.cache) > CACHE_SIZE:
                self.cache.popitem(last=False)
        return result

    @staticmethod
    def _extract(path, duration, check, background=False):
        """자식 프로세스로 decode_levels 를 돌려 BINS 칸 음량을 받는다. check() 가 예외를 내면 자식을 끝낸다."""
        command = child_command(path, duration)
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        if background and os.name == 'nt':
            flags |= subprocess.BELOW_NORMAL_PRIORITY_CLASS
        elif background:
            command = ['nice', '-n', '10', *command]
        process = subprocess.Popen(command, cwd=PACKAGE_ROOT, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags)
        try:
            while True:
                try:
                    output, error = process.communicate(timeout=CHILD_POLL_SECONDS)
                    break
                except subprocess.TimeoutExpired:
                    check()
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()   # 자식이 끝나야 영상 파일 핸들이 닫힌다
        if process.returncode == CHILD_DOMAIN_ERROR:
            raise DomainError(error.decode('utf-8', 'replace').strip(), 422)
        levels = np.frombuffer(output, dtype='<f8')
        if process.returncode or len(levels) != BINS:
            raise DomainError('이 파일의 파형을 만들 수 없어 기본 진행률을 표시합니다.', 422)
        return levels


if __name__ == '__main__':
    # 자식 프로세스: 인자는 영상 경로·길이(초). 음량은 stdout 으로, 화면에 보일 실패 문구는 stderr 로 보낸다.
    try:
        sys.stdout.buffer.write(decode_levels(sys.argv[1], float(sys.argv[2])).astype('<f8').tobytes())
    except DomainError as exc:
        sys.stderr.buffer.write(str(exc).encode('utf-8'))
        sys.exit(CHILD_DOMAIN_ERROR)
