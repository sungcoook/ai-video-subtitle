"""
waveforms.py - 검토 영역에서 선택한 영상 한 개의 실제 오디오 파형(구간별 음량)을 만든다. 원본 영상은 읽기만 한다.

전체 흐름에서의 위치:
  GET /api/videos/{id}/waveform (video_routes) → Waveforms.response() → get()
  → 화면 file-waveforms.js 가 WaveSurfer 로 peaks 를 #review-waveform 에 그린다. 처리 중이면 인식 진행률을,
    끝난 영상이면 재생 위치를 그 위에 칠한다. 429 는 화면이 1.5초 간격으로 계속 다시 묻고,
    그 밖의 실패(422·499 등)는 화면이 '파형을 표시할 수 없습니다'로 알린다.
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

응답 (get 의 출력, 화면은 duration·peaks 만 읽는다):
    {'version': 2, 'duration': 영상 길이(초), 'sample_rate': 8000,
     'peaks': [-v0, v0, -v1, v1, ...]}   v 는 0~1 의 칸별 음량, 칸 8,192개라 숫자 16,384개(소수 5자리)
  칸 하나의 길이는 duration / 8192 초다(1시간 영상이면 약 0.44초).

실패 상태 코드 (DomainError):
    422 파형을 만들 수 없음(5시간 초과·오디오 없음·디코딩 실패·초기화 중인 영상)  → 다시 물어도 같다
    429 다른 영상의 추출이 돌고 있음                                         → 잠시 뒤 다시 묻는다
    499 요청이 취소됨(브라우저 끊김·서버 종료·작업 초기화·미리 만들기 양보)

주요 공개 이름:
    Waveforms              - 추출기 서비스(main.build_services 가 app.state.waveforms 로 하나 만든다)
      .response(job, req)  - 라우트용 비동기 진입점(연결 끊김 감시)
      .get(job, ...)       - 캐시 → 저장본 → 디코딩 순으로 파형을 구한다
      .release(paths)      - 작업 초기화가 옮길 경로의 추출을 멈춘다
      .start_backfill(jobs)·close() - 미리 만들기 스레드 시작·서버 종료 정리
    decode_levels          - 자식 프로세스에서 도는 디코딩 본체
    saved_levels·save_levels - 저장본 읽기·쓰기
    child_command          - 자식 프로세스 명령(테스트 이음새)

스레드: 요청 스레드 여러 개(response 가 asyncio.to_thread 로 get 을 돌린다) + 미리 만들기 스레드 하나
  + 작업 초기화 스레드(release). 디코딩 자체는 언제나 자식 프로세스 하나다(lock).

의존:
    av(PyAV)    - 디코딩(decode_levels. 실제로 디코딩하는 것은 자식 프로세스지만 모듈 머리에서 import 하므로
                  부모 서버도 이 모듈을 불러올 때 함께 불러온다). 테스트는 subprocess.Popen·child_command 를 patch 한다.
    subprocess  - 자식 프로세스 실행·종료
    numpy       - 버킷 음량 계산, 저장본(.npy) 읽기·쓰기
    file_safety - regular_media_file, safe_directory, atomic_write_bytes, is_link, SAFE_IDENTIFIER
    media_probe - LOCAL_FILE_ONLY(로컬 파일만 열기), NO_AUDIO_MESSAGE(오디오 없음 문구, 여기서는 422)
    diagnostics - describe (예상 밖 실패를 경로 없이 로그에 남긴다), errors - DomainError
  이 모듈을 쓰는 곳: main(build_services 가 생성, lifespan 이 start_backfill(store.waveform_jobs), 종료·서버 종료 라우트가 close),
      video_routes(response), reset_jobs(ResetJobs.finish 가 release. main 이 resetter.waveforms 로 연결),
      store.waveform_jobs(미리 만들기 대상 목록을 주는 쪽), run_windows.py(create_app(waveform_backfill=True) 로 미리 만들기를 켠다)
"""
# 표준 라이브러리: asyncio(연결 끊김 감시 코루틴), logging(실패 로그), math(길이 유한성 검사), os(OS 판별),
# subprocess(디코딩 자식 프로세스), sys(자식의 Python 경로·argv·바이트 stdout), threading(잠금·취소 신호·미리 만들기 스레드),
# time(release 대기 마감 시각), OrderedDict(LRU 캐시), Path(경로 비교·패키지 위치)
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

# PyAV: FFmpeg 라이브러리 바인딩(오디오 디코딩·리샘플). numpy: 칸별 제곱합·RMS 계산과 .npy 저장
import av
import numpy as np

from .diagnostics import describe       # 예외 종류·위치 한 줄 요약(로그용)
from .errors import DomainError         # 화면용 오류(문구 + HTTP 상태 422·429·499)
# 안전한 이름 검사·원자적 쓰기·링크 검사·일반 파일 확인·작업 ID 하위 폴더 경로
from .file_safety import SAFE_IDENTIFIER, atomic_write_bytes, is_link, regular_media_file, safe_directory
from .media_probe import LOCAL_FILE_ONLY, NO_AUDIO_MESSAGE   # 로컬 파일만 여는 옵션, 오디오 없음 문구

# ── 상수 ──
# 모양·한도(ENGINEERING 6 에 적힌 값): RATE, BINS, CACHE_SIZE, MAX_DURATION, BACKFILL_SCAN_SECONDS
# 확인 간격·여유·자릿수(경험적 값): DECODE_SLACK_SECONDS, *_POLL_SECONDS, PEAK_DECIMALS,
#   RELEASE_TIMEOUT_SECONDS, BACKFILL_RETRY_SECONDS
# 테스트(tests/test_waveforms.py)가 BACKFILL_SCAN_SECONDS 를 patch 해 미리 만들기를 바로 돌린다.
RATE = 8000                  # 파형용 디코딩 샘플레이트(Hz). 모양만 그리면 되므로 낮게 둔다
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
    """파형 자식 프로세스 명령. 테스트가 파일을 연 채 기다리는 명령으로 바꿔 끼운다.

    호출: Waveforms._extract (cwd=PACKAGE_ROOT 로 실행해 backend 패키지를 찾게 한다)
    입력: path - 원본 영상 경로, duration - 영상 길이(초, float)
    출력: argv 목록. 이 파일 맨 아래 __main__ 블록이 argv[1]·argv[2] 로 받는다.
    주의: -B 는 자식이 __pycache__ 를 쓰지 않게 한다. 길이는 repr 로 넘긴다(float(repr(x)) == x 라
          자식이 부모와 똑같은 길이로 칸을 나눈다).
    """
    return [sys.executable, '-B', '-m', 'backend.app.waveforms', str(path), repr(duration)]


def saved_levels(folder, digest):
    """save_levels 가 저장한 칸별 음량. 없거나 형식이 어긋나면 None(다시 만든다).

    호출: Waveforms.get (메모리 캐시에 없을 때, 디코딩하기 전에)
    입력: folder - data/checkpoints/<작업 ID>(Path), digest - 원본 영상의 SHA256 hex(jobs.digest)
    출력: 길이 BINS 의 float64 배열(0~1) 또는 None. 예외를 올리지 않는다.
    왜 엄격히 검사하나: 저장본은 디스크에서 온 값이다. 손상됐거나 남이 바꿔 놓은 파일을 그대로 화면에
        보내지 않고, 조금이라도 어긋나면 버리고 원본에서 다시 만든다.
    """
    path = folder / SAVED_FILE.format(digest)
    # 1) 해시가 파일 이름으로 써도 되는 글자인지, 링크가 아닌 일반 파일인지 본다.
    if not SAFE_IDENTIFIER.fullmatch(digest) or is_link(path) or not path.is_file():
        return None
    # 2) allow_pickle=False: npy 안의 pickle 객체를 풀지 않는다(파일을 읽는 것만으로 코드가 실행되지 않게).
    try:
        levels = np.load(path, allow_pickle=False).astype(np.float64)
    except (OSError, ValueError):
        return None
    # 3) 모양(칸 수)과 값 범위가 decode_levels 의 출력과 같아야 한다.
    if levels.shape != (BINS,) or not np.isfinite(levels).all() or levels.min() < 0 or levels.max() > 1:
        return None
    return levels


def save_levels(folder, digest, levels):
    """칸별 음량을 작업 체크포인트 폴더에 원자적으로 저장한다(float64 그대로, 약 64KB). 작업 초기화가 폴더째 옮긴다.

    float64 로 두어야 저장본으로 만든 응답이 새로 추출한 응답과 똑같다(파형 모양을 바꾸지 않는다).
    호출: Waveforms.get (디코딩이 끝난 직후. 화면 요청과 미리 만들기 모두)
    입력: folder - data/checkpoints/<작업 ID>(없으면 만든다), digest - 원본 SHA256 hex, levels - 길이 BINS 배열
    출력: 없음. 파일 waveform-<digest>.npy 가 생긴다(리틀 엔디언 float64, pickle 없음).
    실패: OSError 를 그대로 올린다(get 이 삼키고 이번 응답은 보낸다). 해시 모양이 틀리면 조용히 저장하지 않는다.
    주의: 임시 파일에 쓰고 바꿔치기하므로(atomic_write_bytes) 쓰다가 꺼져도 반쯤 쓰인 저장본이 남지 않는다.
    """
    if not SAFE_IDENTIFIER.fullmatch(digest):
        return
    folder.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(folder / SAVED_FILE.format(digest),
                       lambda file: np.save(file, levels.astype('<f8'), allow_pickle=False))


def decode_levels(path, duration):
    """영상 오디오를 BINS 칸의 RMS 음량(가장 큰 칸 = 1)으로 만든다. 자식 프로세스에서 돈다.

    실패: 오디오 없음·길이 초과·샘플 없음 → DomainError(422). 그 밖의 디코딩 오류는 그대로 올린다.
    호출: 이 파일의 __main__ 블록(자식 프로세스 안에서만 돈다)
    입력: path - 원본 영상 경로, duration - 영상 길이(초). 칸 번호 = floor(시각 × BINS / duration).
    출력: 길이 BINS 의 float64 배열. 값은 0~1, 가장 큰 칸이 1(완전한 무음이면 모두 0).
    왜 RMS: 칸 안의 최대 봉우리 대신 평균 음량(제곱 평균의 제곱근)을 쓴다. 이유는 파일 머리 '제한 1'.
    주의: 전체 샘플을 메모리에 올리지 않는다. 프레임마다 칸별 제곱합(energy)과 샘플 수(counts)만 누적한다.
          길이 밖(음수 시각·duration 이후)의 샘플은 어느 칸에도 넣지 않고 버린다.
    """
    # ── 1. 스트리밍 디코딩하며 버킷별 제곱합·샘플 수 ──
    energy, counts = np.zeros(BINS), np.zeros(BINS)
    # 지금까지 리샘플해 받은 샘플 수(8kHz 기준). 길이 한도 검사와 시각 없는 프레임의 위치 계산에 쓴다.
    decoded = 0
    with av.open(str(path), options=LOCAL_FILE_ONLY) as container:
        if not container.streams.audio:
            raise DomainError(NO_AUDIO_MESSAGE, 422)
        # 오디오 트랙이 여러 개여도 첫 트랙만 쓴다.
        stream = container.streams.audio[0]
        # fltp = float32 평면 형식(-1~1). mono·8kHz 로 맞추면 프레임이 1차원 배열 하나가 된다.
        resampler = av.AudioResampler(format='fltp', layout='mono', rate=RATE)
        # 컨테이너 시작 시각(초). 0 이 아닌 파일도 화면의 재생 시각(0 부터)과 칸이 맞도록 뺀다.
        origin = (container.start_time or 0) / av.time_base

        def collect(frame):
            """프레임 샘플을 시각으로 버킷 번호에 대응시켜 제곱합·샘플 수를 더한다."""
            nonlocal decoded, energy, counts
            values = frame.to_ndarray().reshape(-1)
            count = len(values)
            # 프레임 시각이 없으면 지금까지 디코딩한 샘플 수로 위치를 잇는다.
            position = float(frame.time) - origin if frame.time is not None else decoded / RATE
            # 샘플마다의 시각(초) → 칸 번호. 한 프레임이 칸 경계를 넘으면 두 칸에 나뉘어 들어간다.
            times = position + np.arange(len(values)) / RATE
            indices = np.floor(times * BINS / duration).astype(np.int64)
            # 영상 길이 밖으로 떨어지는 샘플(머리의 음수 시각, 적힌 길이보다 긴 오디오)은 뺀다.
            valid = (indices >= 0) & (indices < BINS)
            # 깨진 프레임의 NaN·무한대는 0 으로, 범위를 넘는 값은 -1~1 로 자른다(한 샘플이 전체 정규화를 망치지 않게).
            values = np.clip(np.nan_to_num(values[valid], nan=0, posinf=0, neginf=0), -1, 1)
            # bincount: 같은 칸 번호끼리 합친다. weights 를 주면 제곱합, 안 주면 개수다. float64 로 올려 누적 오차를 줄인다.
            energy += np.bincount(indices[valid], weights=values.astype(np.float64) ** 2, minlength=BINS)
            counts += np.bincount(indices[valid], minlength=BINS)
            # 한도 검사는 버린 샘플까지 포함한 전체 수(count)로 한다. 머리의 길이가 틀려 끝없이 디코딩되는 파일을 끊는다.
            decoded += count
            if decoded > (min(duration, MAX_DURATION) + DECODE_SLACK_SECONDS) * RATE:
                raise DomainError('오디오 길이 제한으로 기본 진행률을 표시합니다.', 422)

        # 디코딩한 프레임을 리샘플러에 넣으면 8kHz mono 프레임이 0개 이상 나온다(내부에 일부가 남을 수 있다).
        for frame in container.decode(stream):
            for output in resampler.resample(frame):
                collect(output)
        for output in resampler.resample(None):   # 리샘플러에 남은 샘플까지 비운다
            collect(output)
    if not decoded:
        raise DomainError('파형을 만들 오디오 샘플이 없습니다.', 422)

    # ── 2. 가장 큰 음량을 1로 맞추기 ──
    # 칸별 RMS = sqrt(제곱합 / 샘플 수). 샘플이 하나도 없는 칸은 1 로 나눠 0 이 된다(0 으로 나누지 않는다).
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
    cache - 메모리 LRU(OrderedDict: 키 → 응답 사전, 끝이 가장 최근), thread - 미리 만들기 스레드(없으면 None)

    호출: main.build_services 가 Waveforms(settings.data / 'checkpoints') 로 만들어 app.state.waveforms 에 둔다.
    잠금 규칙: lock 은 "추출 한 건"의 시작부터 끝(자식 종료)까지 잡는다. cache_lock 은 캐시 읽기·쓰기 순간에만 잡는다.
              lock 을 잡은 채 cache_lock 을 잡는 일은 있어도 그 반대는 없다(교착이 생기지 않는다).
    주의: active·background_active·released 는 잠금 없이 읽고 쓴다. 값을 통째로 바꿔 끼우는 대입만 하므로
          읽는 쪽은 바꾸기 전이나 후의 온전한 값을 본다. release 는 그래서 폴링으로 추출 종료를 기다린다.
    """

    def __init__(self, root=None):
        """호출: main.build_services(root = settings.data / 'checkpoints'), 테스트(root 없이 만들면 저장본을 쓰지 않는다)."""
        self.root = root
        self.lock = threading.Lock()
        self.cache_lock = threading.Lock()
        self.cache = OrderedDict()
        # 서버 종료 신호. 켜지면 돌던 추출은 499 로 끝나고 미리 만들기 스레드는 루프를 나간다.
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
        동작: 1) 경로를 released 에 더한다 → 돌고 있는 추출의 check() 가 다음 확인(CHILD_POLL_SECONDS 이내)에서
                 499 를 내고 자식 프로세스를 끝낸다. 새 요청은 get 머리에서 422 로 거절된다.
              2) active 가 그 경로가 아니게 될 때까지 RELEASE_POLL_SECONDS 간격으로 기다린다.
        주의: 한 번 더한 경로는 서버가 꺼질 때까지 released 에 남는다(초기화가 실패해도 그 영상의 파형은 다시 만들지 않는다).
              False 를 받은 호출자는 파일 이동을 시도하다 실패할 수 있다(reset_jobs 가 재시도·실패 처리를 한다).
        """
        # 기존 튜플에 덧붙인 새 튜플로 통째로 바꾼다. 추출 스레드는 바꾸기 전이나 후의 온전한 튜플을 본다.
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
        """path 가 작업 초기화가 옮길 경로(또는 그 아래)인가.

        호출: release(돌던 추출이 대상인지), get(새 요청 거절·기다리는 동안·추출 중 check)
        주의: 경로 문자열 비교다(absolute 는 링크를 풀지 않는다). released 에는 영상 폴더가 들어오므로
              그 안의 영상 파일은 is_relative_to 로 걸린다.
        """
        path = Path(path).absolute()
        return any(path == root or path.is_relative_to(root) for root in self.released)

    def close(self):
        """서버 종료 정리. 돌던 추출을 멈추게 하고 미리 만들기 스레드가 끝나기를 잠깐 기다린다.

        호출: main 의 shutdown_server 라우트(화면의 서버 종료)와 lifespan 의 종료 단계. 두 번 불려도 된다.
        주의: 요청 스레드의 추출은 기다리지 않는다. closing 을 본 check() 가 499 를 내며 스스로 자식을 끝낸다.
              스레드 join 은 RELEASE_TIMEOUT_SECONDS 까지만 기다린다(데몬 스레드라 넘겨도 종료를 막지 않는다).
        """
        self.closing.set()
        with self.cache_lock:
            self.cache.clear()
        if self.thread:
            self.thread.join(RELEASE_TIMEOUT_SECONDS)   # 자식이 끝나 영상 파일을 놓고, DB 를 닫기 전에 스레드가 멈춘다

    def start_backfill(self, jobs):
        """저장본 없는 영상의 파형을 미리 만드는 스레드를 켠다. jobs() 는 영상 행(id·path·digest·duration)을 앞설 순서로 준다.

        호출: main.lifespan (create_app(waveform_backfill=True) 일 때만. 테스트 서버는 기본값 False 로 끈다)
        입력: jobs - 인자 없는 함수. main 은 Store.waveform_jobs(모든 영상, 최근에 끝난 것부터)를 넘긴다.
              검사할 때마다 다시 불러 그사이 새로 등록된 영상도 대상에 넣는다.
        주의: root 가 있어야 한다(_is_saved 가 저장 폴더를 본다). 데몬 스레드라 서버 종료를 막지 않는다.
        """
        self.thread = threading.Thread(target=self._backfill, args=(jobs,), name='waveform-backfill', daemon=True)
        self.thread.start()

    def _backfill(self, jobs):
        """BACKFILL_SCAN_SECONDS 마다 저장본 없는 영상을 찾아 하나씩 만든다. 서버가 닫힐 때까지 돈다.

        호출: start_backfill 이 만든 스레드('waveform-backfill')의 본체
        결과 처리(영상마다): 저장 성공·다시 해도 같은 실패(422, 404 등)·예상 밖 예외 → finished 에 넣어 다시 안 한다.
              429(화면 요청이 추출 중)·499(화면 요청에 양보) → finished 에 넣지 않고 BACKFILL_RETRY_SECONDS 쉰 뒤
              다음 영상으로 간다. 그 영상은 다음 검사 때 다시 대상이 된다.
        주의: 예외로 스레드가 죽지 않게 한 영상의 실패는 로그만 남긴다. closing.wait 가 True 면(서버 종료) 바로 나간다.
        """
        finished = set()   # 이번 서버 실행에서 다시 시도하지 않을 영상(저장했거나 만들 수 없는 영상)
        while not self.closing.wait(BACKFILL_SCAN_SECONDS):
            # 1) 대상 찾기: 목록을 다시 읽어, 끝낸 적 없고 저장본 파일도 없는 영상만 남긴다. DB 를 못 읽으면 다음 주기로 미룬다.
            try:
                pending = [job for job in jobs() if job['id'] not in finished and not self._is_saved(job)]
            except Exception as exc:
                logging.error('Waveform backfill scan failed (%s)', describe(exc))
                continue
            # 2) 하나씩 만든다. get(background=True) 는 저장까지만 하고 메모리 캐시에는 넣지 않는다.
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
        """이 영상의 저장본이 있는가. 내용 검사는 실제로 읽을 때(saved_levels) 한다.

        호출: _backfill (대상 고르기). 입력: job - id·digest 가 든 영상 행.
        주의: 파일이 있는지만 본다. 손상된 저장본이 있으면 미리 만들기 대상에서 빠지고,
              화면 요청이 왔을 때 saved_levels 가 버린 뒤 그때 다시 디코딩해 덮어쓴다.
        """
        return (safe_directory(self.root, job['id']) / SAVED_FILE.format(job['digest'])).is_file()

    async def response(self, job, request):
        """get() 을 스레드에서 돌리면서 브라우저 연결이 끊기면 취소 신호를 보낸다.

        호출: video_routes 의 GET /api/videos/{id}/waveform (비동기 라우트)
        입력: job - Store.job() 결과(id·path·digest·duration), request - Starlette Request(연결 끊김 확인용)
        출력: get() 의 응답 사전. FastAPI 가 JSON 으로 보낸다.
        실패: get() 의 DomainError 그대로, 연결이 끊기면 DomainError(499).
        흐름: DISCONNECT_POLL_SECONDS 마다 깨어나 끊김을 확인한다. 어떤 경로로 나가든 finally 가 cancelled 를
              켜서, 아직 돌고 있는 get() 의 check() 가 자식 프로세스를 끝내게 한다(끝난 뒤라면 아무 일도 없다).
        """
        # get() 과 이 코루틴이 함께 보는 취소 신호. 스레드 쪽은 Event 만 읽으므로 이벤트 루프와 엇갈려도 안전하다.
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
        호출: response(요청 스레드), _backfill(미리 만들기 스레드, background=True), 테스트(직접)
        입력: job - id·path·digest·duration(초)이 든 영상 행, cancelled - 브라우저 끊김 신호(threading.Event 또는 None)
        부작용: 자식 프로세스 실행, data/checkpoints/<작업 ID>/waveform-<해시>.npy 저장, 메모리 캐시 갱신.
              원본 영상과 DB 는 바꾸지 않는다.
        흐름: 1) 입력 검사 → 2) 메모리 캐시 → 3) 저장본 → 4) 추출 자리 잡기(다른 추출이 돌면 429 또는 기다림)
              → 5) 자식 프로세스 추출 → 6) 저장·캐시
        """
        # ── 1. 입력 검사: 링크·특수 파일 거부, 길이 한도, 초기화 중인 영상 ──
        path = regular_media_file(job['path'])
        info = path.stat()
        duration = float(job['duration'])
        if not math.isfinite(duration) or not 0 < duration <= MAX_DURATION:
            raise DomainError('긴 영상은 파형 대신 기본 진행률을 표시합니다.', 422)
        if self.is_released(path):
            raise DomainError('작업 초기화 중인 영상이라 파형 대신 기본 진행률을 표시합니다.', 422)
        # ── 2. 메모리 캐시: 크기·수정 시각까지 키에 넣어 파일이 바뀌면 옛 파형을 쓰지 않는다 ──
        key = (job['id'], job['digest'], str(path), info.st_size, info.st_mtime_ns)
        with self.cache_lock:
            if key in self.cache:
                self.cache.move_to_end(key)
                return self.cache[key]
        # ── 3. 저장본: 있으면 디코딩 없이 응답을 만들고 메모리 캐시에도 넣는다(추출 잠금을 잡지 않는다) ──
        # 미리 만들기(background)도 여기로 온다. 그사이 저장본이 생긴 영상은 다시 만들지 않는다.
        folder = safe_directory(self.root, job['id']) if self.root else None
        levels = saved_levels(folder, job['digest']) if folder else None
        if levels is not None:
            return self.remember(key, levels, duration)
        # ── 4. 추출 자리 잡기: 동시에 한 건만 디코딩한다 ──
        if not self.lock.acquire(blocking=False):
            # 바로 429 로 돌려보내는 경우: 미리 만들기는 언제나 양보한다. 화면 요청은 "다른 영상의 화면 요청"이
            # 돌고 있을 때만 양보한다(화면이 1.5초 뒤 다시 묻는다).
            if background or (self.active != path and not self.background_active):
                raise DomainError('다른 파형을 준비 중입니다. 잠시 후 다시 요청해주세요.', 429)
            # 같은 영상의 추출이 이미 돈다(다른 탭·새로고침 직후의 요청). 끝나기를 기다렸다가 그 결과를 쓴다.
            # 막는 결함: 같은 영상인데도 429 를 받은 화면이 재시도를 금방 다 쓰고 '파형을 표시할 수 없습니다'로 굳었다.
            # 미리 만들기가 돌고 있으면 영상이 같아도 멈추게 한다. 낮은 우선순위라 인식 중에는 한없이 느릴 수 있다.
            # 기다리는 동안에도 CHILD_POLL_SECONDS 마다 깨어나 취소·종료·초기화를 확인한다(잠금 대기에 갇히지 않게).
            while not self.lock.acquire(timeout=CHILD_POLL_SECONDS):
                # preempt 는 미리 만들기의 check() 만 읽는다. 켜 두면 그 추출이 499 로 끝나 잠금을 놓는다.
                if self.background_active:
                    self.preempt.set()
                if self.closing.is_set() or (cancelled and cancelled.is_set()) or self.is_released(path):
                    raise DomainError('파형 요청이 취소되었습니다.', 499)
            # 여기부터는 이 스레드가 lock 을 잡고 있다. 앞선 화면 요청이 성공했다면 결과가 메모리 캐시에 있다.
            # 없으면(앞선 추출이 실패·취소됐거나 미리 만들기였다) 아래에서 이 요청이 직접 추출한다.
            with self.cache_lock:
                cached = self.cache.get(key)
            if cached is not None:
                self.lock.release()
                return cached
        # 첫 check() 전에 기록한다. 그래야 release 가 이 추출을 놓치지 않는다(파일을 열기 전에 멈추거나, 연 뒤면 기다린다).
        self.active = path
        self.background_active = background
        # 앞선 추출을 멈추려고 켰던 양보 신호를 지운다. 지우지 않으면 다음 미리 만들기가 시작하자마자 멈춘다.
        self.preempt.clear()

        def check():
            """이 추출을 그만둬야 하면 DomainError(499)를 낸다. 추출 전·후와 자식을 기다리는 동안 불린다.

            멈추는 경우: 서버 종료(closing), 브라우저 끊김(cancelled), 작업 초기화 대상(released),
                        미리 만들기 중에 화면 요청이 옴(preempt, background 일 때만).
            """
            if self.closing.is_set() or (cancelled and cancelled.is_set()) or self.is_released(path) \
                    or (background and self.preempt.is_set()):
                raise DomainError('파형 요청이 취소되었습니다.', 499)

        # ── 5. 추출 → 6. 저장·캐시. 어떤 경로로 끝나든 finally 가 active 를 비우고 lock 을 놓는다 ──
        try:
            check()
            levels = self._extract(path, duration, check, background)
            # 추출이 끝난 직후에도 한 번 더 본다. 그사이 초기화가 시작됐다면 체크포인트 폴더에 새 파일을 쓰지 않는다.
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
            # 자식 실행 실패(OSError)·출력 해석 오류 등 예상 밖 예외. 내부 문구는 로그에만 남기고 화면에는 422 안내를 보낸다.
            logging.error('Waveform extraction failed (%s)', describe(exc))
            raise DomainError('이 파일의 파형을 만들 수 없어 기본 진행률을 표시합니다.', 422) from None
        finally:
            self.active = None   # _extract 가 자식 프로세스를 끝낸(파일을 닫은) 뒤다
            self.background_active = False
            self.lock.release()

    def remember(self, key, levels, duration):
        """칸별 음량을 화면 응답 모양([-v, v] 쌍)으로 바꿔 메모리 캐시에 넣고 돌려준다.

        호출: get (저장본을 읽었을 때, 화면 요청의 추출이 끝났을 때)
        입력: key - get 이 만든 캐시 키, levels - 길이 BINS 배열(0~1), duration - 영상 길이(초)
        출력: {'version': 2, 'duration', 'sample_rate', 'peaks'} 사전. 같은 객체를 캐시에 두고 여러 요청이 함께 읽는다
              (돌려준 뒤 고치지 않는다).
        주의: 화면(file-waveforms.js)은 peaks 가 -1~1 범위의 숫자 2개 이상 16,384개 이하일 때만 그린다.
              BINS 를 늘리면 화면의 MAX_PEAKS 도 함께 늘려야 한다.
        """
        # column_stack 으로 (-v, v) 를 나란히 놓고 한 줄로 편다: [-v0, v0, -v1, v1, ...]
        peaks = np.column_stack((-levels, levels)).reshape(-1)
        result = {'version': 2, 'duration': duration, 'sample_rate': RATE,
                  'peaks': np.round(peaks, PEAK_DECIMALS).tolist()}
        # 새 항목은 맨 뒤(가장 최근)에 들어간다. 한도를 넘으면 맨 앞(가장 오래 안 쓴 것)부터 버린다.
        with self.cache_lock:
            self.cache[key] = result
            while len(self.cache) > CACHE_SIZE:
                self.cache.popitem(last=False)
        return result

    @staticmethod
    def _extract(path, duration, check, background=False):
        """자식 프로세스로 decode_levels 를 돌려 BINS 칸 음량을 받는다. check() 가 예외를 내면 자식을 끝낸다.

        호출: get (lock 을 잡은 상태에서만)
        입력: path - 원본 영상 경로, duration - 길이(초), check - 그만둬야 하면 DomainError(499)를 내는 함수,
              background - 미리 만들기면 True(낮은 우선순위로 실행)
        출력: 길이 BINS 의 float64 배열(numpy, 읽기 전용 버퍼)
        자식과의 약속: stdout = 리틀 엔디언 float64 BINS 개의 원시 바이트(65,536바이트).
              종료 코드 0 = 성공, CHILD_DOMAIN_ERROR(3) = 화면에 보일 한글 문구를 stderr(UTF-8)로 냄, 그 밖 = 실패.
        실패: DomainError(422). check() 가 낸 499 는 그대로 올라간다. Popen 자체의 OSError 는 get 이 422 로 바꾼다.
        """
        command = child_command(path, duration)
        # Windows 에서 콘솔 창이 뜨지 않게 한다(다른 운영체제에는 이 상수가 없어 0).
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        # 미리 만들기는 음성 인식에 CPU 를 양보한다: Windows 는 우선순위 클래스, 그 밖은 nice 로 낮춘다.
        if background and os.name == 'nt':
            flags |= subprocess.BELOW_NORMAL_PRIORITY_CLASS
        elif background:
            command = ['nice', '-n', '10', *command]
        # stdin 은 닫아 두고(자식이 입력을 기다리지 않게) stdout·stderr 는 파이프로 받는다.
        process = subprocess.Popen(command, cwd=PACKAGE_ROOT, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags)
        try:
            # communicate 가 파이프를 계속 비워 주므로 자식이 출력에 막히지 않는다. 시간 제한으로 깨어날 때마다
            # check() 를 불러, 취소됐으면 예외로 빠져나가 finally 에서 자식을 끝낸다.
            while True:
                try:
                    output, error = process.communicate(timeout=CHILD_POLL_SECONDS)
                    break
                except subprocess.TimeoutExpired:
                    check()
        finally:
            # 정상 종료면 poll() 이 종료 코드를 준다. 아직 살아 있다면 취소·예외로 나온 것이므로 강제로 끝낸다.
            if process.poll() is None:
                process.kill()
                process.communicate()   # 자식이 끝나야 영상 파일 핸들이 닫힌다
        # 자식이 알려 준 사유(오디오 없음·길이 한도·샘플 없음)는 그 문구 그대로 422 로 올린다.
        if process.returncode == CHILD_DOMAIN_ERROR:
            raise DomainError(error.decode('utf-8', 'replace').strip(), 422)
        # 그 밖의 비정상 종료(디코딩 예외의 traceback 등)나 길이가 맞지 않는 출력은 한 가지 안내로 바꾼다.
        # 주의: 출력 바이트 수가 8의 배수가 아니면 frombuffer 가 ValueError 를 낸다(get 의 except Exception 이 422 로 바꾼다).
        levels = np.frombuffer(output, dtype='<f8')
        if process.returncode or len(levels) != BINS:
            raise DomainError('이 파일의 파형을 만들 수 없어 기본 진행률을 표시합니다.', 422)
        return levels


if __name__ == '__main__':
    # 자식 프로세스: 인자는 영상 경로·길이(초). 음량은 stdout 으로, 화면에 보일 실패 문구는 stderr 로 보낸다.
    # 실행: python -B -m backend.app.waveforms <경로> <길이>  (child_command 가 만들고 Waveforms._extract 가 띄운다)
    # stdout 은 텍스트가 아니라 바이트로 쓴다(sys.stdout.buffer). 줄바꿈 변환이 끼면 float64 바이트가 깨진다.
    # DomainError 가 아닌 예외는 잡지 않는다. Python 이 traceback 을 stderr 에 쓰고 종료 코드 1 로 끝나며,
    # 부모는 그것을 '파형을 만들 수 없음'(422)으로 처리한다.
    try:
        sys.stdout.buffer.write(decode_levels(sys.argv[1], float(sys.argv[2])).astype('<f8').tobytes())
    except DomainError as exc:
        sys.stderr.buffer.write(str(exc).encode('utf-8'))
        sys.exit(CHILD_DOMAIN_ERROR)
