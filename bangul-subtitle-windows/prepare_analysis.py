# prepare_analysis.py - 목차·요약·문제 생성에 쓰는 텍스트 모델과 실행기를 설치 단계에서 준비한다.
# 아래 모듈 docstring 은 `--help` 출력(argparse description=__doc__)이므로 바꾸지 않고, 보충·정정은 이 주석에 쓴다.
#
# 왜 따로 있나: 목차(analysis_service)·전체 요약(summary_service)·문제(question_service)는 llama.cpp `llama-server` 와
#   Qwen3.5-4B GGUF 한 벌, 목차 창 신호용 Harrier 임베딩을 쓴다. 앱은 실행 중에 아무것도 내려받지 않으므로
#   (폐쇄망 대상), 이 파일이 없으면 이 기능들이 '모델 없음'으로 꺼진다.
# 이 파일을 부르는 곳(현재 코드 기준):
#   - start_windows.bat: `prepare_analysis.py --check`(0 준비됨 / 1 받아야 함 / 2 설정 오류).
#   - prepare_analysis.bat → windows_environment.py --prepare-analysis → 이 파일(인자 없음, 내려받기).
#   - start_linux.sh: `--check` 뒤 1 이면 windows_environment.py --prepare-analysis 로 같은 내려받기.
#   - prepare_gpu.py: fetch·extract_runtime 을 가져다 CUDA 런타임을 받는다.
#   - tests/test_analysis_default.py: ROOT·fetch·zipfile.ZipFile·prepare_embedding 을 바꿔 prepare·check 를 확인한다.
# 이 파일이 부르는 것: download_models.fetch_verified·sha256(받기·검증), backend.app.analysis_model_spec(고정 사양),
#   analysis_embedding(Harrier 고정값), analysis_model(TEXT_MODEL_ENV, --check 의 LlamaTextModel.readiness), huggingface_hub.
# 정정: docstring 의 "목차·요약용 CPU 텍스트 모델"은 지금은 목차 제목·전체 요약·문제 생성이 함께 쓰는 4B 한 벌이다.
#   문제 생성 LoRA(models/text-analysis/question-lora.gguf)는 Git 으로 배포되므로 여기서 받지 않는다.
#   GPU 용 CUDA 실행기는 prepare_gpu.py 가 따로 받는다.
"""
prepare_analysis.py - 목차·요약용 CPU 텍스트 모델, llama.cpp 런타임, Harrier 임베딩을 고정 버전으로 준비한다.

전체 흐름에서의 위치:
  방울자막 실행.bat → start_windows.bat 이 앱 실행 전에 이 스크립트를 부른다.
    1. `prepare_analysis.py --check` : 받지 않고 준비 상태만 본다.
       종료 코드 0=준비됨, 1=받아야 함(→ prepare_analysis.bat /auto), 2=설정 오류(실행 중단).
    2. prepare_analysis.bat → windows_environment.py --prepare-analysis → 이 스크립트(인자 없음)로 내려받기.
  결과 위치: tools/llama/(llama-server), models/text-analysis/<GGUF>·resource.json, models/harrier/·resource.json
  앱(analysis_model.LlamaTextModel)이 이 파일들을 읽는다. 추론 중에는 절대 내려받지 않는다.

원칙:
  - 저장소·revision·크기·SHA256 이 analysis_model_spec·analysis_embedding 에 고정되어 있다.
  - 파일은 *.part 로 받은 뒤 크기·SHA256 을 확인하고서야 정식 이름으로 바꾼다.
  - 런타임 ZIP 은 압축을 풀기 전에 모든 항목이 tools/llama 안에 있고 500MiB 이하인지 확인한다.

의존: download_models.fetch_verified·sha256, backend.app.analysis_model_spec·analysis_embedding·analysis_model,
      huggingface_hub(임베딩), 테스트가 ROOT·fetch·zipfile·prepare_embedding 이름을 patch 한다.
"""
import argparse          # --check / --profile 인자
import json              # resource.json 쓰기
import os                # OS 판별, SUBTITLE_ANALYSIS_RUNTIME 읽기
import sys               # 설정 오류를 stderr 로
import zipfile           # llama.cpp 런타임 ZIP 검사·풀기(테스트가 ZipFile 을 바꿔 끼운다)
from pathlib import Path

# Harrier 임베딩의 저장소·revision·파일별 SHA-256 고정값
from backend.app.analysis_embedding import HARRIER_HASHES, HARRIER_REPO, HARRIER_REVISION
# 텍스트 모델 GGUF 경로를 바꾸는 환경 변수 이름(SUBTITLE_TEXT_MODEL). --check 가 앱과 같은 경로를 보게 넘긴다
from backend.app.analysis_model import TEXT_MODEL_ENV
# 텍스트 모델 사양(저장소·revision·파일·크기·SHA-256)과 llama.cpp CPU 런타임 압축본 고정값
from backend.app.analysis_model_spec import (DEFAULT_SPEC, MODEL_SPECS, RUNTIME_BYTES, RUNTIME_FILE,
                                             RUNTIME_SHA, RUNTIME_TAG)
# 이어 받기·재시도·해시 확인을 하는 공용 내려받기 함수
from download_models import fetch_verified, sha256

ROOT = Path(__file__).resolve().parent   # 앱 폴더. tools/·models/ 기준(테스트가 임시 폴더로 바꾼다)
MAX_RUNTIME_ENTRY_BYTES = 500 * 1024 * 1024  # 런타임 ZIP 항목 하나의 상한(압축 폭탄 방지, 경험적으로 정한 값)


# ---------------------------------------------------------------------------
# 내려받기와 검증
# ---------------------------------------------------------------------------

def fetch(url, target, size, expected_sha):
    """url 을 target 으로 받는다. 이미 크기·SHA256 이 맞는 파일이 있으면 건너뛴다.

    받기는 download_models.fetch_verified 가 한다: 끊기면 받은 구간부터 이어 받고 재시도하며,
    크기·SHA256 이 맞을 때만 정식 이름으로 바꾼다(예전에는 재시도 없이 2.7GB 를 처음부터 다시 받았다).
    실패: target·partial 이 링크이거나, 모든 시도가 실패하면 RuntimeError 등 마지막 예외.
    호출: prepare(런타임 ZIP·GGUF), prepare_gpu.install_runtime(CUDA 압축본)
    입력: url - 주소, target - 저장 경로, size - 바이트 수, expected_sha - SHA-256 16진 문자열
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        raise RuntimeError('Resource path must not be a link.')
    if target.is_file() and target.stat().st_size == size and sha256(target) == expected_sha:
        print(f'Verified existing {target.name}', flush=True)
        return
    print(f'Downloading {target.name} ({size / 1e6:.1f} MB)', flush=True)
    fetch_verified(url, target, size, expected_sha)


def extract_runtime(archive, folder):
    """런타임 ZIP 을 folder 에 푼다. 풀기 전에 모든 항목이 folder 안에 있고 상한 이하인지 확인한다.

    호출: prepare(CPU 런타임), prepare_gpu.install_runtime(CUDA 런타임)
    입력: archive - ZIP 경로, folder - 풀 폴더(tools/llama 또는 tools/llama-cuda). 같은 이름 파일은 덮어쓴다.
    실패: 폴더 밖을 가리키는 항목(../ 등 경로 탈출)이나 MAX_RUNTIME_ENTRY_BYTES 를 넘는 항목이 하나라도 있으면
          아무것도 풀지 않고 RuntimeError.
    """
    folder.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as bundle:
        # 먼저 전체 항목을 검사하고, 모두 통과해야 extractall 로 푼다.
        for item in bundle.infolist():
            target = (folder / item.filename).resolve()
            if not target.is_relative_to(folder.resolve()) or item.file_size > MAX_RUNTIME_ENTRY_BYTES:
                raise RuntimeError('Invalid runtime archive entry.')
        bundle.extractall(folder)


def prepare_embedding():
    """Harrier 임베딩 파일을 고정 revision 으로 받아 SHA256 을 확인하고 resource.json 을 쓴다.

    호출: prepare(마지막 단계). 결과: models/harrier/<파일들>·resource.json. 앱(analysis_embedding)이 이 폴더를 읽는다.
    왜 huggingface_hub: 파일 목록·크기가 아니라 해시만 고정해 두었으므로 저장소 구조를 아는 hf_hub_download 로 받는다.
    실패: 받은 파일의 해시가 다르면 RuntimeError.
    """
    # 필요할 때만 불러온다. --check 는 이 패키지를 쓰지 않고, 테스트는 sys.modules 의 huggingface_hub 를 대역으로 바꾼다.
    from huggingface_hub import hf_hub_download
    folder = ROOT / 'models/harrier'
    for name, expected_sha in HARRIER_HASHES.items():
        target = folder / name
        if not target.is_file() or sha256(target) != expected_sha:
            # force_download: 없으면 local_dir 에 이미 있는(손상된) 파일을 그대로 돌려줘 해시 불일치가 영원히 반복된다.
            downloaded = Path(hf_hub_download(HARRIER_REPO, name, revision=HARRIER_REVISION, local_dir=folder,
                                              force_download=True))
            if sha256(downloaded) != expected_sha:
                raise RuntimeError('Harrier resource SHA256 mismatch.')
    (folder / 'resource.json').write_text(json.dumps(dict(revision=HARRIER_REVISION, sha256=HARRIER_HASHES),
                                                     indent=2), encoding='utf-8')
    print('Harrier CPU embedding snapshot verified.', flush=True)


def prepare(profile=DEFAULT_SPEC.spec_id):
    """런타임 → 텍스트 모델 → resource.json → 임베딩 순서로 준비한다.

    입력: profile - MODEL_SPECS 의 키. 지금은 기본 프로필 하나뿐이다.
    주의: Windows 가 아니면 런타임을 받지 않는다. SUBTITLE_ANALYSIS_RUNTIME 에 llama-server 를 직접 둔다.
    호출: 명령줄(인자 없음, windows_environment.py --prepare-analysis 가 실행), tests/test_analysis_default.py
    결과: tools/llama/(CPU llama-server), models/text-analysis/<GGUF>·resource.json, models/harrier/·resource.json
    주의: 런타임 ZIP(tools/<RUNTIME_FILE>)은 풀고 나서도 지우지 않는다. 다음 실행의 fetch 가 해시만 확인하고 건너뛴다.
    """
    spec = MODEL_SPECS[profile]

    # ── 1. llama.cpp CPU 런타임 ──
    runtime = ROOT / 'tools/llama'
    archive = ROOT / 'tools' / RUNTIME_FILE
    if os.name == 'nt':
        fetch(f'https://github.com/ggml-org/llama.cpp/releases/download/{RUNTIME_TAG}/{RUNTIME_FILE}',
              archive, RUNTIME_BYTES, RUNTIME_SHA)
        extract_runtime(archive, runtime)
    elif not Path(os.getenv('SUBTITLE_ANALYSIS_RUNTIME', str(runtime / 'llama-server'))).is_file():
        # 공식 ubuntu-x64 빌드는 Ubuntu 22.04 glibc 용이라 Rocky 에서는 소스에서 빌드한다
        raise RuntimeError('Linux: build llama.cpp b11789 llama-server from source into tools/llama/llama-server '
                           '(see README_DEPLOYMENT.md) or set SUBTITLE_ANALYSIS_RUNTIME.')

    # ── 2. 텍스트 모델(GGUF)과 출처 기록 ──
    folder = ROOT / 'models/text-analysis'
    fetch(f'https://huggingface.co/{spec.artifact_repo}/resolve/{spec.revision}/{spec.filename}?download=true',
          folder / spec.filename, spec.expected_bytes, spec.sha256)
    metadata = dict(model_repo=spec.artifact_repo, model_revision=spec.revision,
                    model_file=spec.filename, model_bytes=spec.expected_bytes, model_sha256=spec.sha256,
                    quantization=spec.quantization, runtime_tag=RUNTIME_TAG,
                    # RUNTIME_SHA 는 Windows 압축본의 해시다. Linux 에서는 쓰지 않은 파일을 가리키게 된다.
                    runtime_sha256=RUNTIME_SHA if os.name == 'nt' else None,
                    base_model=spec.base_model, license=spec.license)
    (folder / 'resource.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')

    # ── 3. 임베딩 ──
    prepare_embedding()
    print('CPU text-analysis model and runtime verified.', flush=True)


def check(profile):
    """받지 않고 준비 상태만 본다. 종료 코드 0=준비됨, 1=받아야 함, 2=설정 오류.

    검사 중 예외는 2 다. 예전에는 처리하지 않은 예외가 1(받아야 함)로 끝나, bat 가 3GB 를 다시 해시하고
    같은 오류로 실패한 뒤 인터넷·디스크를 확인하라고 엉뚱하게 안내했다.
    호출: 명령줄 --check(start_windows.bat·start_linux.sh), tests/test_analysis_default.py
    방법: 앱과 같은 LlamaTextModel.readiness() 로 본다(GGUF 크기·실행기 파일 존재, Harrier 준비). 해시는 계산하지 않는다.
    """
    from types import SimpleNamespace
    try:
        # 준비 확인에는 서버 설정 전체가 필요 없어 cpu_threads 만 가진 가짜 settings 를 넘긴다.
        from backend.app.analysis_model import LlamaTextModel
        model = LlamaTextModel(SimpleNamespace(cpu_threads=1), spec=MODEL_SPECS[profile], model_env=TEXT_MODEL_ENV)
        ready = model.readiness()
    except Exception as exc:
        print(f'Text-analysis configuration error: {type(exc).__name__}: {exc}', file=sys.stderr, flush=True)
        return 2
    return 0 if ready['available'] and ready['embedding']['available'] else 1


# 명령줄 처리: --check 는 종료 코드만, 그 밖에는 prepare. prepare 의 예외는 잡지 않아 Python 이 종료 코드 1 로 끝난다.
if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', choices=tuple(MODEL_SPECS), default=DEFAULT_SPEC.spec_id)
    parser.add_argument('--check', action='store_true', help='Check local resources without downloading.')
    args = parser.parse_args()
    if args.check:
        raise SystemExit(check(args.profile))
    prepare(args.profile)
