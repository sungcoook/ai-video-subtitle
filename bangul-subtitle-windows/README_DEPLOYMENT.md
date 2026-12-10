# Windows 배포

이 폴더의 Windows 실행 방법, 오프라인 모델 설정, FFmpeg 요구 사항과 로그 위치는 [README_WINDOWS.md](README_WINDOWS.md)를 따릅니다.

실행 아이콘은 `start_windows.bat`입니다. Python 환경 준비와 서버 시작을 자동으로 진행하며, 첫 패키지 설치에는 인터넷 연결이 필요할 수 있습니다.

# Rocky Linux 배포 (x86_64, Chrome 94, 폐쇄망)

**도커로 옮기려면 [DOCKER_ROCKY.md](DOCKER_ROCKY.md)를 따르세요.** Windows에서 모델 없는 앱 이미지를 만들고 모델 폴더는 따로 반입해 읽기 전용으로 연결하는 방법입니다. 아래는 도커 없이 `start_linux.sh`로 직접 설치하는 방법입니다.

**상태: 실제 Rocky Linux 실행은 아직 검증하지 않았습니다.** 아래 절차는 소스 정적 검토, 패키지 휠 메타데이터 확인, Windows에서의 단위 테스트로 만든 것입니다. 앱 코드는 같은 소스(`run_windows.py`, `backend/`, `frontend/`)를 그대로 사용합니다.

## 준비물

| 항목 | Rocky 8 (glibc 2.28) / Rocky 9 (glibc 2.34) |
|---|---|
| Python | 설치할 필요가 없습니다. `start_linux.sh`가 전용 Python 3.12(`python-runtime.txt`의 linux 줄, 35MB)를 `tools/python`에 받아 씁니다. 폐쇄망은 그 압축 파일을 `tools/`에 반입합니다 |
| Python 패키지 | `requirements-windows.txt`의 고정 버전. `kiwipiepy_model`만 소스 배포(sdist)입니다. 2026-12-09에 Cohere Transcribe용으로 바꾸거나 더한 transformers 5.27.0·huggingface-hub 2.6.0(순수 Python)과 torchaudio 2.8.0·kernels 0.19.1·hf-xet(네이티브 휠)는 Rocky에서 아직 설치해 보지 않았습니다. 휠을 모을 때 glibc 2.28 이하용이 받아지는지 확인하세요 |
| torch | Linux에서는 CPU 전용 `2.8.0+cpu`를 `https://download.pytorch.org/whl/cpu`에서 설치합니다(PyPI 기본 빌드는 약 3GB의 CUDA 패키지를 함께 받음). 설치기가 자동으로 이 색인을 추가합니다. torchaudio도 같은 색인의 `2.8.0+cpu`입니다. NVIDIA GPU가 있으면 `start_linux.sh`의 GPU 단계(`prepare_gpu.py`)가 둘 다 `2.8.0+cu128`로 바꿉니다(아래 "NVIDIA GPU" 절, 미검증) |
| llama.cpp | b11789 `llama-server`를 **소스에서 빌드**해 `tools/llama/`에 둡니다. 공식 `ubuntu-x64` 빌드는 Ubuntu 22.04(glibc 2.35)용이라 Rocky에서 실행을 보장하지 않습니다 |
| 모델 | Windows와 같은 파일입니다. 준비된 PC의 `models/` 폴더를 그대로 복사해도 됩니다. 음성 인식은 `models/cohere`(Cohere Transcribe, 약 4.3GB)와 `models/turbo`(OpenAI Whisper, 약 1.6GB)입니다 |
| 메모리 | RAM 16GB 이상을 권장합니다. Cohere Transcribe를 CPU로 열 때 최대 커밋 메모리가 약 14GB까지 오르고, 이 메모리는 별도 프로세스가 쓰고 자막 인식이 끝나면 프로세스째 닫아 돌려줍니다(개발 PC 실측). 12GB 이하 VM에서는 OpenAI Whisper를 고르거나 메모리를 늘리세요 |
| Chrome | `google-chrome`, `google-chrome-stable`, `chromium-browser`, `chromium` 순서로 PATH에서 찾습니다. `BANGUL_CHROME_BIN`으로 직접 지정할 수 있습니다. 그래픽 세션에서 일반 사용자로 실행하세요(root는 Chrome 샌드박스 때문에 열리지 않음) |
| FFmpeg·한국어 글꼴 (자막 삽입 MP4) | `prepare_ffmpeg.py --platform linux`가 FFmpeg 6.0.1 정적 빌드(libass 포함, 동적 링크 없음)와 Noto Sans CJK KR 글꼴을 `tools/ffmpeg`에 받습니다. 인터넷이 되면 `start_linux.sh`가 자동으로 받고, 폐쇄망은 아래 '폐쇄망 설치'처럼 반입합니다. 다른 FFmpeg는 `SUBTITLE_FFMPEG=/절대/경로/ffmpeg`로 지정합니다. 음성 인식·파형은 PyAV에 포함된 라이브러리를 쓰므로 FFmpeg가 필요 없습니다 |

## 실행

```bash
sudo dnf install gcc-toolset-13 cmake git   # llama.cpp 빌드에만 필요
cd 방울자막/bangul-subtitle-windows
bash start_linux.sh
```

`start_linux.sh`는 `start_windows.bat`과 같은 순서로 `.venv` 생성·패키지 설치 → 음성 모델 확인 → 목차·요약 모델 확인 → 서버 시작과 Chrome 열기를 진행합니다. 로그는 Windows와 같은 `.state/` 아래에 남습니다. 터미널에서 `Ctrl+C`를 누르거나 터미널을 닫으면 서버를 정상 종료합니다(Chrome 창은 닫지 않음). 이미 Python 3.12 환경이 있으면 `BANGUL_PYTHON=/경로/python bash start_linux.sh`로 사용할 수 있습니다.

## llama.cpp b11789 빌드

배포할 PC에서 직접 빌드하면 그 CPU에 맞춘 단일 실행 파일이 만들어집니다.

```bash
source /opt/rh/gcc-toolset-13/enable
# 인터넷이 되는 곳에서 https://github.com/ggml-org/llama.cpp/archive/refs/tags/b11789.tar.gz 를 받아 반입
tar xf b11789.tar.gz && cd llama.cpp-b11789
cmake -B build -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DGGML_NATIVE=ON \
  -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_OPENSSL=OFF -DLLAMA_USE_PREBUILT_UI=OFF
cmake --build build --config Release -j"$(nproc)" --target llama-server
install -m 755 build/bin/llama-server <앱 폴더>/tools/llama/llama-server
```

다른 PC에서 빌드해 복사할 때는 `GGML_NATIVE=ON` 대신 공식 배포와 같은 `-DBUILD_SHARED_LIBS=ON -DGGML_BACKEND_DL=ON -DGGML_NATIVE=OFF -DGGML_CPU_ALL_VARIANTS=ON -DCMAKE_INSTALL_RPATH='$ORIGIN' -DCMAKE_BUILD_WITH_INSTALL_RPATH=ON`으로 전체를 빌드하고(`--target` 생략) `build/bin/`의 모든 파일을 `tools/llama/`에 복사합니다. 다른 위치의 실행 파일은 `SUBTITLE_ANALYSIS_RUNTIME`으로 지정합니다.

## NVIDIA GPU (미검증)

**이 절은 실제 장비에서 한 번도 실행하지 않았습니다.** 코드는 Windows와 같습니다: 서버가 뜰 때 `nvidia-smi`, CUDA 빌드 torch, GPU용 `llama-server`를 확인해 되는 엔진만 GPU로 돌리고, 실패하면 CPU로 넘어갑니다. 끄려면 `SUBTITLE_DEVICE=cpu`를 지정합니다.

- NVIDIA 드라이버와 `nvidia-smi`가 있어야 합니다.
- torch: `start_linux.sh`가 `torch==2.8.0+cu128`·`torchaudio==2.8.0+cu128`을 `https://download.pytorch.org/whl/cu128`에서 설치합니다. Cohere Transcribe는 이 torch로 GPU(bfloat16)에서 돕니다. 음성 인식(CTranslate2)은 이때 함께 설치되는 `nvidia-cublas-cu12`의 `libcublas.so.12`를 씁니다. 폐쇄망은 휠을 모을 때 `--extra-index-url https://download.pytorch.org/whl/cu128 torch==2.8.0+cu128 torchaudio==2.8.0+cu128`을 더해 wheelhouse에 넣습니다.
- llama.cpp: 받지 않습니다. CUDA 툴킷이 있는 곳에서 위 빌드 명령에 `-DGGML_CUDA=ON`을 더해 빌드하고, 결과를 `tools/llama-cuda/llama-server`에 두거나 `SUBTITLE_ANALYSIS_GPU_RUNTIME`으로 지정합니다. `llama-server --list-devices`가 장치를 보여야 GPU로 씁니다. CPU용 `tools/llama/llama-server`는 그대로 둡니다(GPU 실패 때 씁니다).
- 확인: `python tests/run_gpu_check.py --audio <한국어 영상>`이 엔진별 실제 장치와 CPU 대비 시간·결과를 `.state/gpu-check.json`에 남깁니다.

## 폐쇄망 설치

1. 인터넷이 되는 **같은 주 버전의 Rocky x86_64** PC에서 휠을 모읍니다(`kiwipiepy_model`이 이때 휠로 빌드됨). 먼저 `bash start_linux.sh`를 한 번 실행하거나 `python-runtime.txt`의 linux 주소에서 받아 `tools/python`을 만들어 둡니다.
   ```bash
   tools/python/bin/python3.12 -m venv /tmp/stage && /tmp/stage/bin/pip install -U pip
   /tmp/stage/bin/pip wheel -w wheelhouse --extra-index-url https://download.pytorch.org/whl/cpu -r requirements-windows.txt
   ```
2. 인터넷이 되는 PC(Windows도 됨)의 앱 폴더에서 `python prepare_ffmpeg.py --platform linux`로 Linux용 FFmpeg와 한국어 글꼴을 받습니다(약 57MB, `tools/ffmpeg`).
3. `wheelhouse/`, 준비된 `models/{cohere,turbo,harrier,text-analysis}`, 빌드한 `tools/llama/`, `tools/ffmpeg/`, 전용 Python 압축 파일(`python-runtime.txt`의 linux 파일 이름 그대로 `tools/`에)을 앱 폴더와 함께 반입합니다. Windows에서 받은 `tools/ffmpeg/bin/ffmpeg`의 실행 권한은 `start_linux.sh`가 다시 붙입니다.
4. 대상 PC에서 색인 없이 설치·실행합니다.
   ```bash
   PIP_NO_INDEX=1 PIP_FIND_LINKS=/경로/wheelhouse bash start_linux.sh
   ```
   모델이 모두 있으면 다운로드 단계는 건너뛰고, 서버 실행 중에는 `HF_HUB_OFFLINE=1`로 외부 접속을 하지 않습니다.

## 주의

- `workspace/`와 그 상위 폴더는 심볼릭 링크가 아니어야 합니다(영상 경로 안전 검사가 링크를 거부). 큰 디스크를 쓰려면 앱 폴더 자체를 그 디스크에 두거나 bind mount를 사용하세요. SQLite WAL을 쓰므로 NFS 같은 네트워크 파일시스템은 피하세요.
- 업로드 중 임시 파일은 `TMPDIR`(기본 `/tmp`)에 먼저 저장됩니다. `/tmp`가 작거나 tmpfs이면 `TMPDIR`을 디스크 경로로 지정하세요.
- CPU 스레드는 기본적으로 `os.cpu_count()`입니다. `taskset`·컨테이너로 CPU를 제한했다면 `SUBTITLE_CPU_THREADS`를 함께 지정하세요.
