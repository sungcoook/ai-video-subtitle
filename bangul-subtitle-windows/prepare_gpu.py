# prepare_gpu.py - 선택 단계인 GPU 가속 구성 요소 준비 도구.
# 아래 모듈 docstring 은 `--help` 출력(argparse description=__doc__)이므로 바꾸지 않고, 보충은 이 주석에 쓴다.
#
# 왜 따로 있나: requirements-windows.txt 로 설치되는 torch 는 CPU 빌드라 GPU 가 있어도 임베딩·음성 인식이 CPU 로 돈다.
#   GPU 용 구성 요소는 수 GB 이고 GPU 가 있는 PC 에만 필요하므로, 필수 설치(windows_environment.py)와 떼어 두어
#   실패해도 CPU 실행이 그대로 되게 한다.
# 이 파일을 부르는 곳: start_windows.bat·start_linux.sh(`--check` 뒤 1 이면 인자 없이 실행, 실패해도 앱은 시작),
#   tests/test_prepare_gpu.py(ROOT·stream_command·VERIFIED_FILE·compute_device 함수를 바꿔 흐름을 확인하고,
#   CPU_TORCH·CUDA_TORCH 가 requirements-windows.txt 의 `torch==` 고정과 맞는지 검사한다).
# 이 파일이 부르는 것: compute_device(gpu_info·torch_cuda_build·DEVICE_ENV), analysis_model_spec(CUDA_RUNTIME_FILES·RUNTIME_TAG),
#   prepare_analysis(fetch·extract_runtime), windows_environment(stream_command·PIP_INSTALL·CPU_TORCH_INDEX·VERIFIED_FILE), pip.
# 결과를 쓰는 쪽: 서버 시작 때 run_windows.serve 가 부르는 compute_device.detect.
"""
prepare_gpu.py - NVIDIA GPU 가 있는 PC 에서만 GPU 가속 구성 요소(CUDA torch, CUDA llama.cpp 실행기)를 준비한다.

전체 흐름에서의 위치:
  방울자막 실행.bat → start_windows.bat(Rocky 는 start_linux.sh)이 필수 준비를 끝낸 뒤 앱 실행 전에 부른다.
    1. `prepare_gpu.py --check` : 받지 않고 할 일이 있는지만 본다. 종료 코드 0=할 일 없음, 1=받아야 함.
       GPU 가 없거나 SUBTITLE_DEVICE=cpu 면 언제나 0 이다(아무것도 받지 않는다).
    2. 1 이면 `prepare_gpu.py` 로 받는다. 실패해도 앱은 CPU 로 시작하고 다음 실행 때 다시 시도한다(FFmpeg 단계와 같다).
  결과 위치: 이 Python 환경의 torch·torchaudio(2.8.0+cu128), tools/llama-cuda/(llama-server·CUDA DLL·resource.json)
  앱(backend.app.compute_device.detect)이 서버를 시작할 때 이 둘이 있는지 보고 GPU 사용 여부를 정한다.

원칙 (ENGINEERING 5.5):
  - 필수 설치 흐름(windows_environment.py 의 버전 검사, prepare_analysis.py)은 건드리지 않는다.
    GPU 준비가 어떻게 실패해도 CPU 실행은 그대로 된다.
  - requirements-windows.txt 의 `torch==2.8.0` 고정은 그대로다. `2.8.0+cu128` 은 이 고정을 만족하며,
    일반 고정만으로는 pip 가 이미 설치된 CPU 빌드를 바꾸지 않으므로 여기서 `+cu128` 을 명시해 설치한다.
  - torchaudio(Cohere 단어 시각 정렬)는 torch 와 같은 빌드여야 하므로 같은 pip 명령으로 함께 바꾸고 함께 되돌린다.
  - torch 를 바꾼 뒤 import 가 안 되면 CPU 빌드로 되돌리고 환경 검사 표시를 지운다(다음 실행이 다시 검사한다).
  - CUDA 압축본의 주소·크기·SHA256 은 analysis_model_spec.CUDA_RUNTIME_FILES 에 고정되어 있다.
    다 풀면 압축본을 지우고 resource.json 에 해시를 적어 다시 받지 않는다.

한계: 실제 NVIDIA GPU PC 에서는 아직 실행해 보지 않았다(ENGINEERING 8.4). Linux 는 torch 단계만 하고
      llama.cpp CUDA 실행기는 직접 빌드해 SUBTITLE_ANALYSIS_GPU_RUNTIME 으로 지정한다(README_DEPLOYMENT.md).

의존: backend.app.compute_device(gpu_info·torch_cuda_build), analysis_model_spec, prepare_analysis(fetch·extract_runtime),
      windows_environment(stream_command·VERIFIED_FILE). 테스트가 ROOT·stream_command·fetch·extract_runtime 을 바꾼다.
"""
import argparse      # --check 인자
import importlib.metadata   # 설치된 torchaudio 버전(빌드 표지)
import json          # tools/llama-cuda/resource.json 읽기·쓰기
import os            # OS 판별, SUBTITLE_DEVICE 읽기
import shutil        # 디스크 여유 공간
import sys           # 현재 Python(pip·import 검사 대상), 종료 코드
import sysconfig     # site-packages 경로(torch 가 풀리는 곳)
import tempfile      # pip 임시 폴더 경로(휠이 받아지는 곳)
from pathlib import Path

# GPU 탐지(nvidia-smi)·CUDA torch 여부 판단. 서버의 compute_device.detect 와 같은 기준을 쓰려고 가져온다
from backend.app import compute_device
# CUDA llama.cpp 압축본 목록 (파일 이름, 바이트, SHA-256)과 llama.cpp 릴리스 태그
from backend.app.analysis_model_spec import CUDA_RUNTIME_FILES, RUNTIME_TAG
# 이어 받기·해시 확인 내려받기와 경로 탈출을 막는 ZIP 풀기
from prepare_analysis import extract_runtime, fetch
# pip 실행·출력 기록, 설치 명령 앞부분, CPU torch 색인, 환경 검사 표시 파일
from windows_environment import CPU_TORCH_INDEX, PIP_INSTALL, VERIFIED_FILE, stream_command

ROOT = Path(__file__).resolve().parent   # 앱 폴더(테스트가 임시 폴더로 바꾼다)
# RTX 50 계열은 CUDA 12.8 이상 빌드가 필요하다(PyTorch 2.8.0 릴리스 노트). Windows 휠은 약 3.46GB 다.
CUDA_TORCH = ['torch==2.8.0+cu128', 'torchaudio==2.8.0+cu128']
CUDA_TORCH_INDEX = 'https://download.pytorch.org/whl/cu128'
# 되돌릴 CPU 빌드. Windows 는 PyPI 의 2.8.0 이 CPU 빌드이고, Linux 는 CPU 색인의 2.8.0+cpu 다(windows_environment.install).
CPU_TORCH = ['torch==2.8.0', 'torchaudio==2.8.0'] if os.name == 'nt' else [
    '--extra-index-url', CPU_TORCH_INDEX, 'torch==2.8.0+cpu', 'torchaudio==2.8.0+cpu']
# GPU용 torch 가 디스크에 놓이는 몫. 받는 휠(Windows 3.46GB)은 임시 폴더에, 풀린 torch 는 site-packages 에 놓인다.
# 풀린 크기는 Linux 실측(2026-11-17, CPU torch 를 바꾼 뒤 .venv 가 5.6GiB 늘어남, ENGINEERING 8.2)에 여유를 더한 값이다.
TORCH_WHEEL_BYTES = 4 * 1024 ** 3
TORCH_INSTALLED_BYTES = 7 * 1024 ** 3
# 설치 뒤 torch 가 실제로 불러와지는지 보는 한 줄 검사(CUDA 사용 가능 여부는 출력만 하고 판정에 쓰지 않는다)
TORCH_IMPORT_CHECK = ('import torch, torchaudio; print("torch", torch.__version__, "torchaudio", torchaudio.__version__, '
                      '"cuda", torch.cuda.is_available())')
PIP_INSTALL = [*PIP_INSTALL, '--no-cache-dir']   # --no-cache-dir: 3.46GB 휠이 pip 캐시에 한 벌 더 남지 않게 한다


def runtime_folder():
    """CUDA llama.cpp 실행기 폴더 tools/llama-cuda(compute_device.llama_gpu_runtime 이 찾는 곳). 테스트가 ROOT 를 바꾸면 따라간다."""
    return ROOT / 'tools/llama-cuda'


def runtime_ready():
    """CUDA llama.cpp 실행기가 고정한 압축본 그대로 풀려 있는가(resource.json 의 해시 목록으로 본다).

    호출: needed(Windows 에서만). 실행 파일 자체는 확인하지 않는다(파일을 지우면 resource.json 도 지워야 다시 받는다).
    """
    try:
        record = json.loads((runtime_folder() / 'resource.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return False
    return record.get('sha256') == [digest for _, _, digest in CUDA_RUNTIME_FILES]


def needed():
    """받아야 할 것의 목록('llama'·'torch'). 빈 목록이면 할 일이 없다.

    GPU 가 없거나(nvidia-smi 응답 없음) SUBTITLE_DEVICE=cpu 면 언제나 빈 목록이다.
    호출: main(--check 와 설치 모두). 'llama' 는 Windows 에서만 넣는다(Linux 는 직접 빌드해 지정).
    """
    if os.getenv(compute_device.DEVICE_ENV, 'auto').strip().lower() == 'cpu':
        return []
    if compute_device.gpu_info() is None:
        return []
    items = []
    if os.name == 'nt' and not runtime_ready():
        items.append('llama')
    if not compute_device.torch_cuda_build() or not torchaudio_cuda_build():
        items.append('torch')
    return items


def torchaudio_cuda_build():
    """설치된 torchaudio 가 CUDA 빌드인가(버전에 '+cu'). 없으면 False.

    왜: 예전에 torch 만 CUDA 로 바꾼 PC 는 requirements 설치가 CPU 빌드 torchaudio 를 넣는다. 그대로 두면 torch 와
        빌드가 어긋나므로 needed 가 'torch' 단계를 다시 하게 한다.
    """
    try:
        return '+cu' in importlib.metadata.version('torchaudio')
    except importlib.metadata.PackageNotFoundError:
        return False


def install_runtime():
    """CUDA llama.cpp 실행기와 CUDA 런타임 DLL 을 받아 tools/llama-cuda 에 푼다(Windows 전용).

    호출: main('llama' 가 필요할 때). 압축본은 하나씩 받아 풀고 바로 지운다(디스크를 덜 쓴다).
    주의: resource.json 은 모든 압축본을 푼 뒤 마지막에 쓴다. 중간에 실패하면 runtime_ready 가 False 라 다음 실행이 다시 한다.
    실패: 받기·풀기 예외를 그대로 올린다(main 이 잡아 안내하고 torch 단계는 계속한다).
    """
    folder = runtime_folder()
    for name, size, digest in CUDA_RUNTIME_FILES:
        archive = ROOT / 'tools' / name
        fetch(f'https://github.com/ggml-org/llama.cpp/releases/download/{RUNTIME_TAG}/{name}', archive, size, digest)
        extract_runtime(archive, folder)
        archive.unlink()
    (folder / 'resource.json').write_text(json.dumps(dict(
        runtime_tag=RUNTIME_TAG, files=[name for name, _, _ in CUDA_RUNTIME_FILES],
        sha256=[digest for _, _, digest in CUDA_RUNTIME_FILES]), indent=2), encoding='utf-8')
    print('CUDA llama.cpp runtime verified.', flush=True)


def disk_shortage():
    """GPU용 torch 를 받기에 여유가 모자란 디스크의 (폴더, 여유, 필요) 목록. 비면 충분하다.

    왜 두 곳: 앱 폴더가 아니라 torch 가 실제로 놓이는 site-packages 와 pip 임시 폴더를 잰다.
              둘이 같은 디스크면 필요량을 더한다. 예전 고정 12GB 는 Linux 에서 받지 않는 llama 실행기 몫까지 넣고
              앱 폴더 디스크를 재서, 여유 10.9GB 인 GPU 서버에서 설치를 거부했다(ENGINEERING 8.2).
    호출: install_torch(설치 전). 출력: [(폴더, 여유 바이트, 필요 바이트)].
    """
    # 장치 번호(st_dev)로 같은 디스크를 묶는다. 같은 디스크면 처음 본 폴더 이름으로 필요량을 더한다.
    needs = {}
    for folder, size in ((Path(sysconfig.get_paths()['purelib']), TORCH_INSTALLED_BYTES),
                         (Path(tempfile.gettempdir()), TORCH_WHEEL_BYTES)):
        first, total = needs.get(folder.stat().st_dev, (folder, 0))
        needs[folder.stat().st_dev] = (first, total + size)
    return [(folder, free, need) for folder, need in needs.values()
            if (free := shutil.disk_usage(folder).free) < need]


def install_torch(log):
    """torch·torchaudio 를 CUDA 빌드로 바꾼다. 바뀌었으면 True.

    실패 처리:
      - pip 가 받는 도중 실패하면 예전 torch 가 그대로 남는다(import 검사 통과) → False 만 돌려준다.
      - 설치 도중 깨져 import 가 안 되면 CPU 빌드로 되돌리고 환경 검사 표시를 지운다.
    호출: main('torch' 가 필요할 때). 입력: log - 출력을 덧붙일 로그(.state/gpu-setup.log).
    주의: 디스크가 모자라면 받지 않고 바로 False. 되돌리기(--force-reinstall --no-deps)의 성공 여부는 확인하지 않는다.
    """
    for folder, free, need in disk_shortage():
        print(f'디스크 여유 공간이 부족해 GPU용 torch 를 받지 않습니다 '
              f'({folder}: 여유 {free / 1024 ** 3:.1f}GB, 필요 {need / 1024 ** 3:.0f}GB).', flush=True)
        return False
    code = stream_command([*PIP_INSTALL, '--extra-index-url', CUDA_TORCH_INDEX, *CUDA_TORCH], log, 'GPU용 torch 설치')
    if stream_command([sys.executable, '-B', '-c', TORCH_IMPORT_CHECK], log, 'torch 로딩 확인') == 0:
        return code == 0
    VERIFIED_FILE.unlink(missing_ok=True)
    stream_command([*PIP_INSTALL, '--force-reinstall', '--no-deps', *CPU_TORCH], log, 'CPU용 torch 복구')
    return False


def main(argv=None):
    """명령줄 진입점. 출력: --check 는 0 할 일 없음·1 받아야 함, 설치는 모두 준비되면 0·하나라도 실패하면 1.

    호출: 아래 __main__(시작 스크립트), tests/test_prepare_gpu.py. 종료 코드 1 이어도 시작 스크립트는 앱을 CPU 로 띄운다.
    """
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--check', action='store_true', help='Check without downloading (exit 0 nothing to do, 1 needed).')
    args = parser.parse_args(argv)
    items = needed()
    if args.check:
        return 1 if items else 0
    if not items:
        print('GPU 가속 구성 요소: 준비할 것이 없습니다.', flush=True)
        return 0
    complete = True
    # 작은 것부터 받는다. 하나가 실패해도 다른 하나는 준비한다(엔진별로 따로 GPU 를 쓴다).
    if 'llama' in items:
        try:
            install_runtime()
        except Exception as exc:
            print(f'CUDA llama.cpp 실행기를 준비하지 못했습니다: {type(exc).__name__}: {exc}', flush=True)
            complete = False
    if 'torch' in items and not install_torch(ROOT / '.state/gpu-setup.log'):
        complete = False
    return 0 if complete else 1


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        print(f'GPU preparation failed: {type(exc).__name__}: {exc}', file=sys.stderr, flush=True)
        sys.exit(1)
