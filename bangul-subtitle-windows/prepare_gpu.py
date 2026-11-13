"""
prepare_gpu.py - NVIDIA GPU 가 있는 PC 에서만 GPU 가속 구성 요소(CUDA torch, CUDA llama.cpp 실행기)를 준비한다.

전체 흐름에서의 위치:
  방울자막 실행.bat → start_windows.bat(Rocky 는 start_linux.sh)이 필수 준비를 끝낸 뒤 앱 실행 전에 부른다.
    1. `prepare_gpu.py --check` : 받지 않고 할 일이 있는지만 본다. 종료 코드 0=할 일 없음, 1=받아야 함.
       GPU 가 없거나 SUBTITLE_DEVICE=cpu 면 언제나 0 이다(아무것도 받지 않는다).
    2. 1 이면 `prepare_gpu.py` 로 받는다. 실패해도 앱은 CPU 로 시작하고 다음 실행 때 다시 시도한다(FFmpeg 단계와 같다).
  결과 위치: 이 Python 환경의 torch(2.8.0+cu128), tools/llama-cuda/(llama-server·CUDA DLL·resource.json)
  앱(backend.app.compute_device.detect)이 서버를 시작할 때 이 둘이 있는지 보고 GPU 사용 여부를 정한다.

원칙 (ENGINEERING 5.5):
  - 필수 설치 흐름(windows_environment.py 의 버전 검사, prepare_analysis.py)은 건드리지 않는다.
    GPU 준비가 어떻게 실패해도 CPU 실행은 그대로 된다.
  - requirements-windows.txt 의 `torch==2.8.0` 고정은 그대로다. `2.8.0+cu128` 은 이 고정을 만족하며,
    일반 고정만으로는 pip 가 이미 설치된 CPU 빌드를 바꾸지 않으므로 여기서 `+cu128` 을 명시해 설치한다.
  - torch 를 바꾼 뒤 import 가 안 되면 CPU 빌드로 되돌리고 환경 검사 표시를 지운다(다음 실행이 다시 검사한다).
  - CUDA 압축본의 주소·크기·SHA256 은 analysis_model_spec.CUDA_RUNTIME_FILES 에 고정되어 있다.
    다 풀면 압축본을 지우고 resource.json 에 해시를 적어 다시 받지 않는다.

한계: 실제 NVIDIA GPU PC 에서는 아직 실행해 보지 않았다(ENGINEERING 8.4). Linux 는 torch 단계만 하고
      llama.cpp CUDA 실행기는 직접 빌드해 SUBTITLE_ANALYSIS_GPU_RUNTIME 으로 지정한다(README_DEPLOYMENT.md).

의존: backend.app.compute_device(gpu_info·torch_cuda_build), analysis_model_spec, prepare_analysis(fetch·extract_runtime),
      windows_environment(stream_command·VERIFIED_FILE). 테스트가 ROOT·stream_command·fetch·extract_runtime 을 바꾼다.
"""
import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from backend.app import compute_device
from backend.app.analysis_model_spec import CUDA_RUNTIME_FILES, RUNTIME_TAG
from prepare_analysis import extract_runtime, fetch
from windows_environment import VERIFIED_FILE, stream_command

ROOT = Path(__file__).resolve().parent
# RTX 50 계열은 CUDA 12.8 이상 빌드가 필요하다(PyTorch 2.8.0 릴리스 노트). Windows 휠은 약 3.46GB 다.
CUDA_TORCH = 'torch==2.8.0+cu128'
CUDA_TORCH_INDEX = 'https://download.pytorch.org/whl/cu128'
# 되돌릴 CPU 빌드. Windows 는 PyPI 의 2.8.0 이 CPU 빌드이고, Linux 는 CPU 색인의 2.8.0+cpu 다(windows_environment.install).
CPU_TORCH = ['torch==2.8.0'] if os.name == 'nt' else [
    '--extra-index-url', 'https://download.pytorch.org/whl/cpu', 'torch==2.8.0+cpu']
# 받는 휠 3.46GB + 풀린 torch 약 6GB + CUDA 실행기 약 1.4GB(압축본 포함). 경험적 값(GPU PC 검증 스크립트로 확인).
FREE_BYTES_REQUIRED = 12 * 1024 ** 3
TORCH_IMPORT_CHECK = 'import torch; print("torch", torch.__version__, "cuda", torch.cuda.is_available())'
PIP_INSTALL = [sys.executable, '-u', '-m', 'pip', 'install', '--disable-pip-version-check', '--progress-bar', 'on',
               '--no-cache-dir']   # --no-cache-dir: 3.46GB 휠이 pip 캐시에 한 벌 더 남지 않게 한다


def runtime_folder():
    return ROOT / 'tools/llama-cuda'


def runtime_ready():
    """CUDA llama.cpp 실행기가 고정한 압축본 그대로 풀려 있는가(resource.json 의 해시 목록으로 본다)."""
    try:
        record = json.loads((runtime_folder() / 'resource.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return False
    return record.get('sha256') == [digest for _, _, digest in CUDA_RUNTIME_FILES]


def needed():
    """받아야 할 것의 목록('llama'·'torch'). 빈 목록이면 할 일이 없다.

    GPU 가 없거나(nvidia-smi 응답 없음) SUBTITLE_DEVICE=cpu 면 언제나 빈 목록이다.
    """
    if os.getenv(compute_device.DEVICE_ENV, 'auto').strip().lower() == 'cpu':
        return []
    if compute_device.gpu_info() is None:
        return []
    items = []
    if os.name == 'nt' and not runtime_ready():
        items.append('llama')
    if not compute_device.torch_cuda_build():
        items.append('torch')
    return items


def install_runtime():
    """CUDA llama.cpp 실행기와 CUDA 런타임 DLL 을 받아 tools/llama-cuda 에 푼다(Windows 전용)."""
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


def install_torch(log):
    """torch 를 CUDA 빌드로 바꾼다. 바뀌었으면 True.

    실패 처리:
      - pip 가 받는 도중 실패하면 예전 torch 가 그대로 남는다(import 검사 통과) → False 만 돌려준다.
      - 설치 도중 깨져 import 가 안 되면 CPU 빌드로 되돌리고 환경 검사 표시를 지운다.
    """
    free = shutil.disk_usage(ROOT).free
    if free < FREE_BYTES_REQUIRED:
        print(f'디스크 여유 공간이 부족해 GPU용 torch 를 받지 않습니다 '
              f'(여유 {free / 1024 ** 3:.1f}GB, 필요 {FREE_BYTES_REQUIRED / 1024 ** 3:.0f}GB).', flush=True)
        return False
    code = stream_command([*PIP_INSTALL, '--extra-index-url', CUDA_TORCH_INDEX, CUDA_TORCH], log, 'GPU용 torch 설치')
    if stream_command([sys.executable, '-B', '-c', TORCH_IMPORT_CHECK], log, 'torch 로딩 확인') == 0:
        return code == 0
    VERIFIED_FILE.unlink(missing_ok=True)
    stream_command([*PIP_INSTALL, '--force-reinstall', '--no-deps', *CPU_TORCH], log, 'CPU용 torch 복구')
    return False


def main(argv=None):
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
