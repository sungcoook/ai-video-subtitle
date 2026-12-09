"""
compute_device.py - NVIDIA GPU 를 쓸 수 있는지 한 번 정하고, 엔진별로 GPU 를 쓸지 알려 준다.

전체 흐름에서의 위치:
  run_windows.serve() 가 서버를 띄우기 직전에 detect() 를 한 번 부른다.
  Worker.load_model(음성 인식: turbo 는 'whisper', Cohere 는 'cohere')·HarrierEmbedding.start(임베딩)이 use() 로 묻고,
  LlamaTextModel.start(목차·요약·문제)는 runtime() 으로 GPU 실행기 경로를 받는다(None 이면 CPU 실행기).
  GPU 로딩·연산이 실패하면 disable() 로 그 엔진만 이 프로세스에서 CPU 로 고정한다.
  결과는 Worker.health() → /api/config 의 worker.device 에 보인다(화면에는 표시하지 않는다).
  config(Settings.model_identity)도 묶음을 시작할 때 적는 모델 메타데이터의 device·compute_type 을 use('whisper'·'cohere') 로 정한다.

상태 형식(_state, _lock 으로만 읽고 쓴다):
  gpu     - gpu_info() 결과 사전 또는 None
  runtime - GPU 용 llama-server 경로(Path) 또는 None
  engines - {엔진: {'device': 'cuda'|'cpu', 'reason': CPU 인 이유 문자열 또는 None}}

핵심 원칙 (ENGINEERING 5.5):
  1. detect() 를 부르지 않으면 전부 CPU 다. 테스트와 측정 스크립트가 실행 PC 의 GPU 유무에 좌우되지 않는다.
  2. GPU 가 없거나 SUBTITLE_DEVICE=cpu 면 예전과 완전히 같은 CPU 경로다(새 import·새 인자 없음).
  3. 탐지는 어떤 경우에도 앱을 멈추지 않는다. 읽지 못한 것은 모두 "CPU 사용"으로 끝난다.
  4. 엔진마다 필요한 것이 다르므로 따로 정한다.
       whisper   - CTranslate2 는 cuBLAS 12 만 쓴다(설치된 ctranslate2.dll 은 cuDNN 을 참조하지 않는다).
                   CUDA torch 휠에 들어 있는 cuBLAS 를 전체 경로로 미리 열어 둔다(preload_cublas).
       embedding - CUDA 빌드 torch. torch.cuda.is_available() 은 모델을 올릴 때 확인한다.
       cohere    - Cohere Transcribe 음성 인식(torch). 조건은 embedding 과 같다(CUDA 빌드 torch).
       llama     - tools/llama-cuda 의 CUDA llama-server 가 --list-devices 로 장치를 보여야 한다.
  5. 여기서 정하는 것은 "GPU 를 시도해 볼 수 있다"까지다. 실제 로딩·연산의 성공은 각 엔진이 확인하고,
     실패하면 disable 로 끈다. 한 번 끈 엔진은 서버를 다시 시작할 때까지 CPU 다.
  6. 장치는 결과 지문·체크포인트 신원에 넣지 않는다. 그래서 GPU 실패 뒤 CPU 로 이어 할 수 있다.
  7. GPU 는 첫 번째 것(0번)만 본다. nvidia-smi 가 없는 PC, AMD·Intel GPU 는 CPU 로 돈다.

주요 공개 함수:
    detect()            - 서버 시작 때 한 번. 엔진별 GPU 사용 여부를 정한다
    use(engine)         - 그 엔진을 지금 GPU 로 시도해도 되는가
    runtime()           - GPU 용 llama-server 경로 또는 None
    disable(engine, reason) - 그 엔진을 프로세스가 끝날 때까지 CPU 로 고정
    state()             - 진단용 사본(gpu·engines)
    reset(reason)       - 전부 CPU 로 되돌린다(import 시점, 테스트 정리, GPU 검증 스크립트의 CPU 비교 실행)
    gpu_info / torch_cuda_build / cublas_libraries / preload_cublas / llama_gpu_runtime - 탐지 재료

의존: 표준 라이브러리만(torch·ctranslate2 를 import 하지 않는다).
  이 파일을 쓰는 모듈: run_windows(detect), worker·analysis_embedding·analysis_model(use·runtime·disable),
    config(use·WHISPER_COMPUTE_TYPE), 설치 스크립트 prepare_gpu.py(DEVICE_ENV·gpu_info·torch_cuda_build),
    tests/run_gpu_check.py(detect·state·reset·gpu_info).
"""
# 표준 라이브러리만 쓴다(torch·ctranslate2 를 import 하면 수 초·수 GB 가 들어 탐지가 무거워진다).
#   copy(state 의 깊은 사본), ctypes(cuBLAS 라이브러리를 전체 경로로 열기),
#   importlib.metadata(torch 배포 버전 문자열 읽기), importlib.util(torch 설치 폴더 찾기, import 없이),
#   logging(GPU 끔 경고), os(환경 변수·OS 판별), pathlib(경로), subprocess(nvidia-smi·llama-server 실행),
#   threading(Worker·API 스레드가 함께 쓰는 _state 잠금)
import copy
import ctypes
import importlib.metadata
import importlib.util
import logging
import os
from pathlib import Path
import subprocess
import threading

# 앱 폴더(bangul-subtitle-windows/). 이 파일이 backend/app/ 아래라 두 단계 위다. tools/llama-cuda 의 기준 경로.
ROOT = Path(__file__).resolve().parents[2]

# 따로 정하는 엔진 이름. whisper=turbo 음성 인식(CTranslate2), cohere=Cohere 음성 인식(torch),
# embedding=목차 창 임베딩(torch), llama=목차·요약·문제(llama.cpp)
ENGINES = ('whisper', 'cohere', 'embedding', 'llama')
DEVICE_ENV = 'SUBTITLE_DEVICE'                      # auto(기본) 또는 cpu
GPU_RUNTIME_ENV = 'SUBTITLE_ANALYSIS_GPU_RUNTIME'   # CUDA llama-server 경로(Linux 는 직접 빌드해 지정)
QUERY_TIMEOUT_SECONDS = 15    # nvidia-smi·--list-devices 응답 한도. 경험적 값(GPU PC 검증 스크립트로 확인)
# Windows 에서 nvidia-smi·llama-server 를 부를 때 콘솔 창이 뜨지 않게 한다. 다른 OS 에는 이 상수가 없어 0 이다.
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
DEVICE_HEADER = 'available devices:'   # llama-server --list-devices 출력의 목록 머리말(소문자로 비교)
# GPU 음성 인식의 compute_type. 가중치가 float16 변환본이라 GPU 에서는 양자화 없이 그대로 쓴다.
# float16 을 효율적으로 못 쓰는 GPU 에서는 CTranslate2 가 스스로 float32 로 바꾼다. (CPU 는 지금처럼 int8)
WHISPER_COMPUTE_TYPE = 'float16'

# 엔진이 CPU 로 도는 이유 문구. state()['engines'][엔진]['reason'] 으로 /api/config 와 server.log 에 그대로 나간다.
# 테스트(test_compute_device)가 NO_GPU·FORCED_CPU·NO_CUDA_TORCH 이름으로 비교한다.
NOT_DETECTED = '탐지 전(서버가 아닌 실행은 CPU 를 쓴다)'
NO_GPU = 'NVIDIA GPU 없음(nvidia-smi 응답 없음)'
FORCED_CPU = f'{DEVICE_ENV}=cpu 설정'
NO_CUDA_TORCH = 'GPU용 torch(CUDA 빌드) 미설치'
NO_CUBLAS = 'cuBLAS 12 라이브러리를 열지 못함'

# Worker 스레드(use·disable)와 API 스레드(state)가 함께 읽고 쓰므로 _state 는 이 락 안에서만 만진다.
_lock = threading.Lock()
# 결정 상태. 형식은 모듈 머리의 '상태 형식'. 테스트(test_compute_device)가 직접 채우므로 이름과 형식을 유지한다.
_state = {}
_loaded = []   # preload_cublas 가 연 라이브러리 핸들(프로세스가 끝날 때까지 붙잡아 둔다)


def reset(reason=NOT_DETECTED):
    """모든 엔진을 CPU 로 되돌린다.

    호출: 이 모듈을 처음 읽을 때(바로 아래), detect 의 CPU 분기(FORCED_CPU·NO_GPU),
          테스트 정리, tests/run_gpu_check.py(같은 입력의 CPU 비교 실행)
    입력: reason - 각 엔진의 'reason' 에 적을 문구
    주의: gpu·runtime 도 None 으로 지운다. _loaded 의 cuBLAS 핸들은 놓지 않는다(이미 연 라이브러리는 그대로 둔다).
    """
    with _lock:
        _state.clear()
        _state.update(gpu=None, runtime=None,
                      engines={engine: {'device': 'cpu', 'reason': reason} for engine in ENGINES})


# import 하는 순간 "전부 CPU" 상태를 만든다. detect() 를 부르지 않는 실행(테스트·측정 스크립트)이 이 상태로 돈다.
reset()


# ---------------------------------------------------------------------------
# 탐지 재료
# ---------------------------------------------------------------------------

def gpu_info():
    """첫 번째 NVIDIA GPU 의 {'name', 'total_mib', 'free_mib', 'driver'}. 없거나 읽지 못하면 None.

    호출: detect, prepare_gpu.py(설치할지 판단), tests/run_gpu_check.py
    왜 nvidia-smi: torch 를 import 하지 않고(설치 전에도) NVIDIA 드라이버와 GPU 유무를 알 수 있다.
    주의: 어떤 오류도 None 이다(명령 없음, 시간 초과, 드라이버 오류, 뜻밖의 출력).
          total_mib·free_mib 단위는 MiB(nounits 로 숫자만 받는다). free_mib 는 부른 순간의 값이다.
    """
    try:
        # '-i 0' 으로 첫 번째 GPU 만 묻는다. 출력 예(머리말·단위 없음): "<GPU 이름>, 16376, 15000, 580.88"
        result = subprocess.run(
            ['nvidia-smi', '--query-gpu=name,memory.total,memory.free,driver_version',
             '--format=csv,noheader,nounits', '-i', '0'],
            capture_output=True, text=True, timeout=QUERY_TIMEOUT_SECONDS, creationflags=NO_WINDOW)
        if result.returncode != 0:
            return None
        # 뒤에서부터 세 번만 자른다. GPU 이름에 쉼표가 들어 있어도 이름 칸이 쪼개지지 않는다.
        # 출력이 비었거나 칸 수·숫자 형식이 다르면 여기서 예외가 나고 아래에서 None 이 된다.
        name, total, free, driver = [part.strip() for part in result.stdout.splitlines()[0].rsplit(',', 3)]
        return {'name': name, 'total_mib': int(total), 'free_mib': int(free), 'driver': driver}
    except Exception:
        return None


def torch_cuda_build():
    """설치된 torch 가 CUDA 빌드인가. import 하지 않고 배포 정보의 버전(예: 2.8.0+cu128)으로 본다.

    호출: detect, prepare_gpu.py(CUDA torch 를 설치할지 판단)
    출력: 버전 문자열에 '+cu' 가 있으면 True. torch 가 설치되지 않았으면 False.
    왜 import 하지 않는가: torch import 는 수 초와 수 GB 메모리가 든다. 탐지는 음성 인식만 하는 실행에서도 돈다.
    주의: CUDA 빌드라는 것만 본다. 실제로 GPU 를 쓸 수 있는지(torch.cuda.is_available)는 임베딩 모델을 올릴 때 확인한다.
    """
    try:
        return '+cu' in importlib.metadata.version('torch')
    except importlib.metadata.PackageNotFoundError:
        return False


def cublas_libraries():
    """CUDA torch 휠과 함께 설치된 cuBLAS 12 라이브러리 경로 목록(cublasLt 가 먼저). 없으면 빈 목록.

    Windows 는 torch/lib 안의 DLL, Linux 는 torch 가 의존하는 nvidia-cublas-cu12 패키지의 .so 다.
    호출: preload_cublas
    주의: torch 를 import 하지 않고 find_spec 으로 설치 폴더만 찾는다.
    """
    try:
        spec = importlib.util.find_spec('torch')
    except (ImportError, ValueError):
        return []
    if spec is None or not spec.submodule_search_locations:
        return []
    # torch 패키지 폴더(site-packages/torch).
    package = Path(next(iter(spec.submodule_search_locations)))
    if os.name == 'nt':
        # 일치 예: cublas64_12.dll, cublasLt64_12.dll
        found = (package / 'lib').glob('cublas*64_12.dll')
    else:
        # site-packages/nvidia/cublas/lib 아래. 일치 예: libcublas.so.12, libcublasLt.so.12
        found = (package.parent / 'nvidia/cublas/lib').glob('libcublas*.so.12')
    # 이름 역순이면 cublasLt 가 cublas 보다 앞선다(cublas 가 cublasLt 에 의존한다).
    return sorted(found, reverse=True)


def preload_cublas():
    """cuBLAS 12 를 전체 경로로 미리 연다. 모두 열면 True.

    왜: ctranslate2 는 'cublas64_12.dll'(Linux: libcublas.so.12)을 경로 없이 이름만으로 연다. 이 파일은 PATH 에 없고
        torch 폴더 안에만 있다. 같은 이름의 라이브러리가 이미 프로세스에 떠 있으면 운영체제가 그것을 쓰므로,
        음성 인식 모델을 올리기 전에 한 번 열어 둔다. torch 전체를 import 하는 것보다 가볍다.
    한계: 실제 GPU 실행은 Linux RTX 4080 한 번만 관측했다. Windows·RTX 50 계열은 미확인이다(ENGINEERING 5.5 한계, 8.4).
          실패하면 음성 인식만 CPU 로 돈다.
    호출: detect (CUDA torch 가 있을 때만)
    출력: 라이브러리가 하나도 없거나 하나라도 열지 못하면 False. 그 전에 연 핸들은 _loaded 에 남는다.
    """
    libraries = cublas_libraries()
    if not libraries:
        return False
    try:
        # cublasLt → cublas 순서로 연다(cublas 가 cublasLt 에 의존). RTLD_GLOBAL 은 Linux 에서 뒤에 여는
        # 라이브러리가 이 심벌을 찾게 한다. 핸들을 _loaded 에 붙잡아 두어 GC 로 닫히지 않게 한다.
        for library in libraries:
            _loaded.append(ctypes.CDLL(str(library), mode=ctypes.RTLD_GLOBAL))
    except OSError:
        return False
    return True


def llama_gpu_runtime(root=ROOT):
    """(GPU 로 돌릴 수 있는 llama-server 경로 또는 None, 못 쓰는 이유 또는 None).

    실행기가 있고 `--list-devices` 가 장치를 하나라도 보여야 쓴다. CPU 빌드는 '(none)' 을 찍는다.
    드라이버가 낮아 CUDA 를 못 여는 경우도 장치 없음으로 나온다.
    호출: detect
    입력: root - 앱 폴더(테스트가 임시 폴더를 넘긴다). SUBTITLE_ANALYSIS_GPU_RUNTIME 이 있으면 그 경로가 우선한다.
    주의: 실행기를 실제로 한 번 띄운다(QUERY_TIMEOUT_SECONDS 한도). 종료 코드는 보지 않고 출력만 본다.
    """
    executable = 'llama-server.exe' if os.name == 'nt' else 'llama-server'
    binary = Path(os.getenv(GPU_RUNTIME_ENV, str(root / 'tools/llama-cuda' / executable)))
    # 1) 실행기 파일이 있어야 한다.
    if not binary.is_file():
        return None, 'GPU용 llama.cpp 실행기 없음'
    try:
        # 2) 장치 목록을 묻는다. cwd 를 실행기 폴더로 두어 옆의 CUDA 라이브러리를 찾게 하고,
        #    stdin 을 닫아 입력을 기다리며 멈추지 않게 한다. 목록이 stdout·stderr 어느 쪽에 나와도 읽도록 합친다.
        result = subprocess.run([str(binary), '--list-devices'], cwd=binary.parent, capture_output=True, text=True,
                                timeout=QUERY_TIMEOUT_SECONDS, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        text = f'{result.stdout}\n{result.stderr}'.lower()
    except Exception:
        return None, 'GPU용 llama.cpp 실행기를 실행하지 못함'
    # 3) 'available devices:' 뒤의 줄만 본다. 머리말이 없으면 빈 목록이 되어 장치 없음으로 끝난다.
    #    빈 줄과 '(none)' 이 아닌 줄이 하나라도 있어야 장치가 있는 것이다.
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
    입력: root - 앱 폴더(llama_gpu_runtime 에 넘긴다. 테스트가 임시 폴더를 넘긴다)
    출력: state() 와 같은 사전. run_windows 가 그대로 콘솔(server.log)에 찍는다.
    """
    # 1) 사용자가 CPU 로 고정했으면 찾아보지 않는다. 앞뒤 공백·대소문자는 무시한다(' CPU ' 도 cpu).
    if os.getenv(DEVICE_ENV, 'auto').strip().lower() == 'cpu':
        reset(FORCED_CPU)
        return state()
    # 2) NVIDIA GPU 가 안 보이면 모든 엔진이 CPU 다.
    gpu = gpu_info()
    if gpu is None:
        reset(NO_GPU)
        return state()

    # 3) 엔진별로 못 쓰는 이유를 모은다. 이유가 없는 엔진만 GPU 다.
    reasons = {}
    if not torch_cuda_build():
        # CPU 빌드 torch: 임베딩·Cohere 는 GPU 를 못 쓰고, turbo 음성 인식도 cuBLAS 를 가져올 곳이 없다.
        reasons['whisper'] = reasons['cohere'] = reasons['embedding'] = NO_CUDA_TORCH
    elif not preload_cublas():
        # CUDA torch 는 있는데 cuBLAS 를 못 열었다: turbo 음성 인식만 CPU, Cohere·임베딩은 GPU 를 시도한다.
        reasons['whisper'] = NO_CUBLAS
    # llama 는 torch 와 무관하게 CUDA llama-server 실행기만 본다. 쓸 수 있으면 이유는 None 이다.
    runtime, reasons['llama'] = llama_gpu_runtime(root)
    # 4) 한 번에 바꿔 쓴다. 다른 스레드는 바뀌기 전이나 후의 상태만 본다.
    with _lock:
        _state.update(gpu=gpu, runtime=runtime, engines={})
        for engine in ENGINES:
            reason = reasons.get(engine)
            _state['engines'][engine] = {'device': 'cpu' if reason else 'cuda', 'reason': reason}
    return state()


def use(engine):
    """engine('whisper'·'cohere'·'embedding'·'llama')을 지금 GPU 로 시도해도 되는가.

    호출: Worker.load_model('whisper'·'cohere'), HarrierEmbedding.start('embedding'), config(모델 메타데이터의 device)
    주의: detect 를 부르지 않았거나 disable 된 엔진은 False 다. ENGINES 에 없는 이름은 KeyError 다.
    """
    with _lock:
        return _state['engines'][engine]['device'] == 'cuda'


def runtime():
    """GPU 용 llama-server 경로. llama 를 GPU 로 쓰지 않으면 None.

    호출: LlamaTextModel.start (None 이면 CPU 실행기를 쓴다)
    주의: disable('llama', ...) 뒤에는 _state['runtime'] 이 남아 있어도 None 을 돌려준다.
    """
    with _lock:
        if _state['engines']['llama']['device'] != 'cuda':
            return None
        return _state['runtime']


def disable(engine, reason):
    """engine 을 이 프로세스가 끝날 때까지 CPU 로 고정한다. GPU 로딩·연산이 실패했을 때 부른다.

    왜 고정: 같은 오류를 영상마다 되풀이하지 않는다. 서버를 다시 시작하면 다시 GPU 를 시도한다.
    호출: Worker(_load_on_gpu·speech_gpu_failed), analysis_embedding, analysis_model
    입력: reason - 실패 요약. worker·analysis_embedding 은 diagnostics.describe(예외 종류·위치),
                   analysis_model 은 GPU 실행기 시작 실패의 DomainError 문구(str(exc)) 또는 llama-server 종료 코드를 넘긴다.
                   'GPU 실패로 CPU 전환: ' 뒤에 붙어 state()(/api/config 의 worker.device)와 로그에 그대로 남는다.
    주의: 부르는 쪽이 정지·취소를 먼저 확인한 뒤 부른다(사용자가 멈춘 것을 GPU 실패로 기록하지 않기 위해).
    """
    with _lock:
        _state['engines'][engine] = {'device': 'cpu', 'reason': f'GPU 실패로 CPU 전환: {reason}'}
    logging.getLogger('uvicorn.error').warning('GPU disabled for %s, using CPU (%s)', engine, reason)


def state():
    """지금 결정 상태의 사본: {'gpu': {...}|None, 'engines': {engine: {'device', 'reason'}}}. 진단용.

    호출: Worker.health (/api/config 의 worker.device), detect 의 반환값, tests/run_gpu_check.py
    주의: runtime(실행기 경로)은 싣지 않는다. 깊은 사본이라 받은 쪽이 고쳐도 모듈 상태는 바뀌지 않는다.
    """
    with _lock:
        return {'gpu': copy.deepcopy(_state['gpu']), 'engines': copy.deepcopy(_state['engines'])}
