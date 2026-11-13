"""
compute_device.py - NVIDIA GPU 를 쓸 수 있는지 한 번 정하고, 엔진별로 GPU 를 쓸지 알려 준다.

전체 흐름에서의 위치:
  run_windows.serve() 가 서버를 띄우기 직전에 detect() 를 한 번 부른다.
  Worker.load_model(음성 인식)·HarrierEmbedding.start(임베딩)·LlamaTextModel.start(목차·요약)가 use() 로 묻고,
  GPU 로딩·연산이 실패하면 disable() 로 그 엔진만 이 프로세스에서 CPU 로 고정한다.
  결과는 Worker.health() → /api/config 의 worker.device 에 보인다.

핵심 원칙 (ENGINEERING 5.5):
  1. detect() 를 부르지 않으면 전부 CPU 다. 테스트와 측정 스크립트가 실행 PC 의 GPU 유무에 좌우되지 않는다.
  2. GPU 가 없거나 SUBTITLE_DEVICE=cpu 면 예전과 완전히 같은 CPU 경로다(새 import·새 인자 없음).
  3. 탐지는 어떤 경우에도 앱을 멈추지 않는다. 읽지 못한 것은 모두 "CPU 사용"으로 끝난다.
  4. 엔진마다 필요한 것이 다르므로 따로 정한다.
       whisper   - CTranslate2 는 cuBLAS 12 만 쓴다(설치된 ctranslate2.dll 은 cuDNN 을 참조하지 않는다).
                   CUDA torch 휠에 들어 있는 cuBLAS 를 전체 경로로 미리 열어 둔다(preload_cublas).
       embedding - CUDA 빌드 torch. torch.cuda.is_available() 은 모델을 올릴 때 확인한다.
       llama     - tools/llama-cuda 의 CUDA llama-server 가 --list-devices 로 장치를 보여야 한다.

의존: 표준 라이브러리만. 설치 스크립트 prepare_gpu.py 도 gpu_info·torch_cuda_build 를 쓴다.
"""
import copy
import ctypes
import importlib.metadata
import importlib.util
import logging
import os
from pathlib import Path
import subprocess
import threading

ROOT = Path(__file__).resolve().parents[2]

ENGINES = ('whisper', 'embedding', 'llama')
DEVICE_ENV = 'SUBTITLE_DEVICE'                      # auto(기본) 또는 cpu
GPU_RUNTIME_ENV = 'SUBTITLE_ANALYSIS_GPU_RUNTIME'   # CUDA llama-server 경로(Linux 는 직접 빌드해 지정)
QUERY_TIMEOUT_SECONDS = 15    # nvidia-smi·--list-devices 응답 한도. 경험적 값(GPU PC 검증 스크립트로 확인)
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
DEVICE_HEADER = 'available devices:'   # llama-server --list-devices 출력의 목록 머리말(소문자로 비교)
# GPU 음성 인식의 compute_type. 가중치가 float16 변환본이라 GPU 에서는 양자화 없이 그대로 쓴다.
# float16 을 효율적으로 못 쓰는 GPU 에서는 CTranslate2 가 스스로 float32 로 바꾼다. (CPU 는 지금처럼 int8)
WHISPER_COMPUTE_TYPE = 'float16'

NOT_DETECTED = '탐지 전(서버가 아닌 실행은 CPU 를 쓴다)'
NO_GPU = 'NVIDIA GPU 없음(nvidia-smi 응답 없음)'
FORCED_CPU = f'{DEVICE_ENV}=cpu 설정'
NO_CUDA_TORCH = 'GPU용 torch(CUDA 빌드) 미설치'
NO_CUBLAS = 'cuBLAS 12 라이브러리를 열지 못함'

_lock = threading.Lock()
_state = {}
_loaded = []   # preload_cublas 가 연 라이브러리 핸들(프로세스가 끝날 때까지 붙잡아 둔다)


def reset(reason=NOT_DETECTED):
    """모든 엔진을 CPU 로 되돌린다. 모듈을 처음 읽을 때와 테스트 정리에서 부른다."""
    with _lock:
        _state.clear()
        _state.update(gpu=None, runtime=None,
                      engines={engine: {'device': 'cpu', 'reason': reason} for engine in ENGINES})


reset()


# ---------------------------------------------------------------------------
# 탐지 재료
# ---------------------------------------------------------------------------

def gpu_info():
    """첫 번째 NVIDIA GPU 의 {'name', 'total_mib', 'free_mib', 'driver'}. 없거나 읽지 못하면 None.

    호출: detect, prepare_gpu.py(설치할지 판단), tests/run_gpu_check.py
    왜 nvidia-smi: torch 를 import 하지 않고(설치 전에도) NVIDIA 드라이버와 GPU 유무를 알 수 있다.
    주의: 어떤 오류도 None 이다(명령 없음, 시간 초과, 드라이버 오류, 뜻밖의 출력).
    """
    try:
        result = subprocess.run(
            ['nvidia-smi', '--query-gpu=name,memory.total,memory.free,driver_version',
             '--format=csv,noheader,nounits', '-i', '0'],
            capture_output=True, text=True, timeout=QUERY_TIMEOUT_SECONDS, creationflags=NO_WINDOW)
        if result.returncode != 0:
            return None
        name, total, free, driver = [part.strip() for part in result.stdout.splitlines()[0].rsplit(',', 3)]
        return {'name': name, 'total_mib': int(total), 'free_mib': int(free), 'driver': driver}
    except Exception:
        return None


def torch_cuda_build():
    """설치된 torch 가 CUDA 빌드인가. import 하지 않고 배포 정보의 버전(예: 2.8.0+cu128)으로 본다."""
    try:
        return '+cu' in importlib.metadata.version('torch')
    except importlib.metadata.PackageNotFoundError:
        return False


def cublas_libraries():
    """CUDA torch 휠과 함께 설치된 cuBLAS 12 라이브러리 경로 목록(cublasLt 가 먼저). 없으면 빈 목록.

    Windows 는 torch/lib 안의 DLL, Linux 는 torch 가 의존하는 nvidia-cublas-cu12 패키지의 .so 다.
    """
    try:
        spec = importlib.util.find_spec('torch')
    except (ImportError, ValueError):
        return []
    if spec is None or not spec.submodule_search_locations:
        return []
    package = Path(next(iter(spec.submodule_search_locations)))
    if os.name == 'nt':
        found = (package / 'lib').glob('cublas*64_12.dll')
    else:
        found = (package.parent / 'nvidia/cublas/lib').glob('libcublas*.so.12')
    # 이름 역순이면 cublasLt 가 cublas 보다 앞선다(cublas 가 cublasLt 에 의존한다).
    return sorted(found, reverse=True)


def preload_cublas():
    """cuBLAS 12 를 전체 경로로 미리 연다. 모두 열면 True.

    왜: ctranslate2 는 'cublas64_12.dll'(Linux: libcublas.so.12)을 경로 없이 이름만으로 연다. 이 파일은 PATH 에 없고
        torch 폴더 안에만 있다. 같은 이름의 라이브러리가 이미 프로세스에 떠 있으면 운영체제가 그것을 쓰므로,
        음성 인식 모델을 올리기 전에 한 번 열어 둔다. torch 전체를 import 하는 것보다 가볍다.
    한계: 실제 GPU 에서는 검증하지 않았다(ENGINEERING 8.4). 실패하면 음성 인식만 CPU 로 돈다.
    """
    libraries = cublas_libraries()
    if not libraries:
        return False
    try:
        for library in libraries:
            _loaded.append(ctypes.CDLL(str(library), mode=ctypes.RTLD_GLOBAL))
    except OSError:
        return False
    return True


def llama_gpu_runtime(root=ROOT):
    """(GPU 로 돌릴 수 있는 llama-server 경로 또는 None, 못 쓰는 이유 또는 None).

    실행기가 있고 `--list-devices` 가 장치를 하나라도 보여야 쓴다. CPU 빌드는 '(none)' 을 찍는다.
    드라이버가 낮아 CUDA 를 못 여는 경우도 장치 없음으로 나온다.
    """
    executable = 'llama-server.exe' if os.name == 'nt' else 'llama-server'
    binary = Path(os.getenv(GPU_RUNTIME_ENV, str(root / 'tools/llama-cuda' / executable)))
    if not binary.is_file():
        return None, 'GPU용 llama.cpp 실행기 없음'
    try:
        result = subprocess.run([str(binary), '--list-devices'], cwd=binary.parent, capture_output=True, text=True,
                                timeout=QUERY_TIMEOUT_SECONDS, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        text = f'{result.stdout}\n{result.stderr}'.lower()
    except Exception:
        return None, 'GPU용 llama.cpp 실행기를 실행하지 못함'
    listed = [line.strip() for line in text.partition(DEVICE_HEADER)[2].splitlines()]
    if not any(line and line != '(none)' for line in listed):
        return None, 'GPU용 llama.cpp 가 장치를 찾지 못함(NVIDIA 드라이버를 최신으로 갱신)'
    return binary, None


# ---------------------------------------------------------------------------
# 결정과 조회
# ---------------------------------------------------------------------------

def detect(root=ROOT):
    """엔진별 GPU 사용 여부를 정해 모듈 상태에 두고 그 사본을 돌려준다.

    호출: run_windows.serve (서버 프로세스 시작 때 한 번, 어떤 모델도 올리기 전)
    순서: SUBTITLE_DEVICE=cpu → nvidia-smi → CUDA torch·cuBLAS → CUDA llama-server
    주의: 여기서 정한 것은 "시도해 볼 수 있다"이다. 실제 로딩·연산이 실패하면 각 엔진이 disable 로 끈다.
    """
    if os.getenv(DEVICE_ENV, 'auto').strip().lower() == 'cpu':
        reset(FORCED_CPU)
        return state()
    gpu = gpu_info()
    if gpu is None:
        reset(NO_GPU)
        return state()

    reasons = {}
    if not torch_cuda_build():
        reasons['whisper'] = reasons['embedding'] = NO_CUDA_TORCH
    elif not preload_cublas():
        reasons['whisper'] = NO_CUBLAS
    runtime, reasons['llama'] = llama_gpu_runtime(root)
    with _lock:
        _state.update(gpu=gpu, runtime=runtime, engines={})
        for engine in ENGINES:
            reason = reasons.get(engine)
            _state['engines'][engine] = {'device': 'cpu' if reason else 'cuda', 'reason': reason}
    return state()


def use(engine):
    """engine('whisper'·'embedding'·'llama')을 지금 GPU 로 시도해도 되는가."""
    with _lock:
        return _state['engines'][engine]['device'] == 'cuda'


def runtime():
    """GPU 용 llama-server 경로. llama 를 GPU 로 쓰지 않으면 None."""
    with _lock:
        if _state['engines']['llama']['device'] != 'cuda':
            return None
        return _state['runtime']


def disable(engine, reason):
    """engine 을 이 프로세스가 끝날 때까지 CPU 로 고정한다. GPU 로딩·연산이 실패했을 때 부른다.

    왜 고정: 같은 오류를 영상마다 되풀이하지 않는다. 서버를 다시 시작하면 다시 GPU 를 시도한다.
    """
    with _lock:
        _state['engines'][engine] = {'device': 'cpu', 'reason': f'GPU 실패로 CPU 전환: {reason}'}
    logging.getLogger('uvicorn.error').warning('GPU disabled for %s, using CPU (%s)', engine, reason)


def state():
    """지금 결정 상태의 사본: {'gpu': {...}|None, 'engines': {engine: {'device', 'reason'}}}. 화면·진단용."""
    with _lock:
        return {'gpu': copy.deepcopy(_state['gpu']), 'engines': copy.deepcopy(_state['engines'])}
