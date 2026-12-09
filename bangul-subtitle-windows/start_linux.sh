#!/usr/bin/env bash
# =====================================================================
# start_linux.sh - Rocky Linux 용 방울자막 시작 순서(start_windows.bat + setup_windows.bat 과 같은 단계).
# 순서: 1. 배너 출력(--banner-only 이면 여기서 끝, 검사용)
#       2. 전용 Python 3.12(tools/python) 준비 → .venv 생성 → windows_environment.py 로 패키지 설치
#          PC 에 깔린 Python(버전 무관)은 쓰지 않는다(2026-11-16). 폐쇄망은 python-runtime.txt 의 압축 파일을 tools/ 에 반입한다.
#       3. 지원을 끝낸 Whisper Small·Medium 폴더 정리, 음성 인식 모델 확인, 없으면 download_models.py 로 받기(약 5.9GB)
#       4. 요약과 목차 모델 확인, 없으면 windows_environment.py --prepare-analysis 로 받기
#       5. NVIDIA GPU 가 있으면 GPU용 torch 확인, 없으면 prepare_gpu.py 로 설치(실패해도 계속)
#       6. 자막 입힌 MP4용 FFmpeg·한국어 글꼴 확인, 없으면 prepare_ffmpeg.py 로 받기(인터넷이 될 때만, 실패해도 계속)
#       7. run_windows.py 실행(서버 시작 후 Chrome 열기)
# 실행: bash start_linux.sh   (또는 ./start_linux.sh)
# 실제 Rocky Linux 실행은 아직 검증하지 않았다(README_DEPLOYMENT.md 참고).
# 이 파일이 부르는 것: windows_environment.py, download_models.py, prepare_analysis.py, prepare_gpu.py, prepare_ffmpeg.py,
#   run_windows.py(이름에 windows 가 있지만 Rocky 에서도 같은 파일을 쓴다), curl·sha256sum·tar(전용 Python 받기).
# Windows 판과 다른 점: 요약·목차 모델은 prepare_analysis.bat 없이 windows_environment.py --prepare-analysis 를 바로 부르고,
#   llama.cpp 실행기는 받지 않으므로 tools/llama/llama-server 를 미리 빌드해 둬야 한다. PIP_NO_INDEX 가 있으면 폐쇄망으로 본다.
# 테스트 주의: tests/test_python_runtime.py 가 python-runtime.txt 와 venv 만드는 줄을, tests/test_prepare_ffmpeg.py 가
#   FFmpeg 확인이 마지막 run_windows.py 실행보다 앞에 있는지 이 파일 글에서 검사한다.
# =====================================================================
# set -u: 정의하지 않은 변수를 쓰면 바로 멈춘다(오타로 빈 경로를 지우는 일을 막는다). -e 는 쓰지 않는다.
#   선택 단계(GPU·FFmpeg)의 실패를 계속 진행해야 하므로 실패 처리는 줄마다 || fail 로 직접 한다.
set -u
# 링크를 따라간 실제 스크립트 폴더(앱 폴더)로 옮긴다. 아래 상대 경로가 모두 이 폴더 기준이다.
cd "$(dirname "$(readlink -f "$0")")" || exit 1
export PYTHONIOENCODING=utf-8 PYTHONUNBUFFERED=1
# POSIX·EUC-KR 로캘에서도 한글 경로·로그를 UTF-8 로 유지한다.
export PYTHONUTF8=1
mkdir -p .state

# -- 1. 배너. --banner-only 는 배너 표시만 확인하는 검사용 인자다 --
[ -f bangwooli-banner.txt ] && cat bangwooli-banner.txt
[ "${1:-}" = "--banner-only" ] && exit 0

# 필수 단계가 실패했을 때 기록 위치를 안내하고 종료 코드 1 로 끝낸다.
fail() {
  echo
  echo "방울자막을 시작하지 못했습니다. .state/setup.log, .state/analysis-setup.log, .state/launcher.log를 확인하세요."
  echo "서버 기록은 .state/server.log에 저장됩니다."
  exit 1
}

# 인자로 받은 Python 이 3.12 이고 64비트이면 0.
is_py312() { "$1" -c 'import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32 else 1)' 2>/dev/null; }

# 전용 Python 을 tools/python 에 푼다. python-runtime.txt 의 linux 줄: 파일이름 SHA-256 주소.
# tools/<파일이름> 이 이미 있고 해시가 맞으면(폐쇄망 반입) 받지 않는다. 풀기는 tools/python-new 에 한 뒤 옮긴다.
# 폐쇄망 설치(PIP_NO_INDEX 지정)에서는 받지 않고 반입 안내만 한다. 실패하면 1 을 돌려 호출한 쪽이 fail 한다.
get_python() {
  local _ file sha url
  read -r _ file sha url < <(grep -E '^linux ' python-runtime.txt)
  [ -n "${url:-}" ] || { echo "python-runtime.txt에서 Linux용 Python 항목을 찾지 못했습니다."; return 1; }
  mkdir -p tools
  if ! echo "$sha  tools/$file" | sha256sum -c --status 2>/dev/null; then
    if [ -n "${PIP_NO_INDEX:-}" ]; then
      echo "전용 Python이 없습니다. 인터넷이 되는 PC에서 python-runtime.txt의 linux 주소로 받은 $file 을 tools/ 에 넣은 뒤 다시 실행하세요."
      return 1
    fi
    rm -f "tools/$file"
    echo "방울자막 전용 Python 3.12를 처음 준비합니다. 인터넷 연결이 필요하며 약 35MB를 내려받습니다..."
    curl -L --fail --retry 3 --retry-delay 2 -o "tools/$file" "$url" || { echo "전용 Python을 내려받지 못했습니다."; return 1; }
    echo "$sha  tools/$file" | sha256sum -c --status || { rm -f "tools/$file"; echo "내려받은 전용 Python의 SHA-256이 맞지 않아 지웠습니다."; return 1; }
  fi
  # 아래 세 줄은 && 와 || 로 이어진 한 명령이다. 어느 단계든 실패하면 반쯤 푼 폴더를 지우고 1 을 돌려준다.
  rm -rf tools/python tools/python-new && mkdir tools/python-new &&
    tar -xzf "tools/$file" -C tools/python-new && mv tools/python-new/python tools/python && rmdir tools/python-new ||
    { rm -rf tools/python-new; echo "전용 Python 압축을 풀지 못했습니다."; return 1; }
  rm -f "tools/$file"
  tools/python/bin/python3.12 -c "import sys, venv, ensurepip; print('전용 Python', sys.version.split()[0], '준비 완료')"
}

# -- 2. Python 과 패키지 --
echo "방울자막 실행 환경을 확인합니다..."
if [ -n "${BANGUL_PYTHON:-}" ]; then
  PY="$BANGUL_PYTHON"   # 개발·점검용으로 직접 지정한 인터프리터(3.12)를 그대로 쓴다
else
  PY=.venv/bin/python
  # 만든 Python 이 지워졌거나 앱 폴더를 옮겨 쓸 수 없게 된 .venv 는 지우고 전용 Python 으로 다시 만든다.
  if [ -e "$PY" ] && ! is_py312 "$PY"; then
    echo "기존 .venv를 쓸 수 없어(만든 Python이 없거나 3.12가 아님) 전용 Python으로 다시 만듭니다..."
    rm -rf .venv
  fi
  if [ ! -x "$PY" ]; then
    [ -x tools/python/bin/python3.12 ] || get_python || fail
    echo "Python 가상환경을 만듭니다..."
    tools/python/bin/python3.12 -m venv .venv || fail
  fi
fi
is_py312 "$PY" || { echo "Python 3.12 x64가 아닙니다: $PY"; fail; }

# 고정 버전 패키지 확인. 맞지 않거나 검사 표시가 없으면 설치·검사한다(기록: .state/setup.log).
if ! "$PY" -B windows_environment.py --check >/dev/null 2>&1; then
  echo "방울자막에 필요한 패키지를 설치합니다. 오프라인이면 PIP_NO_INDEX=1 PIP_FIND_LINKS=<wheelhouse>를 지정하세요."
  "$PY" -u -B windows_environment.py || fail
fi

# -- 3. 음성 인식 모델(Cohere Transcribe, OpenAI Whisper) --
# 예전 models/small·models/medium 폴더를 지운다(링크·읽기 전용 마운트는 안내만 하고 계속한다).
"$PY" -B download_models.py --prune-retired
if ! "$PY" -B download_models.py --check >/dev/null; then
  echo "음성 인식 모델(Cohere Transcribe, OpenAI Whisper)을 준비합니다. 인터넷 연결이 필요하며 처음에는 약 5.9GB를 내려받습니다..."
  "$PY" -u -B download_models.py || fail
fi

# -- 4. 요약과 목차 모델 --
# prepare_analysis.py --check 종료 코드: 0 준비됨, 1 받아야 함, 2 설정 오류(중단)
"$PY" -B prepare_analysis.py --check
code=$?
[ "$code" -ge 2 ] && fail
if [ "$code" -eq 1 ]; then
  echo "목차·제목·요약 모델을 준비합니다. tools/llama/llama-server가 먼저 있어야 합니다(README_DEPLOYMENT.md)."
  "$PY" -u -B windows_environment.py --prepare-analysis || fail
fi

# -- 5. GPU 가속. NVIDIA GPU 가 있을 때만 torch 를 CUDA 빌드로 바꾼다. 실패해도 CPU 로 시작한다 --
# 폐쇄망은 wheelhouse 에 CUDA 휠이 있어야 한다. llama.cpp CUDA 실행기는 직접 빌드한다(README_DEPLOYMENT.md).
if ! "$PY" -B prepare_gpu.py --check; then
  echo "NVIDIA GPU를 찾았습니다. GPU용 torch를 설치합니다..."
  "$PY" -u -B prepare_gpu.py || echo "GPU용 torch를 설치하지 못했습니다. CPU로 시작합니다. 끄려면 SUBTITLE_DEVICE=cpu 를 지정하세요."
fi

# -- 6. 자막 입힌 MP4용 FFmpeg. 폐쇄망은 tools/ffmpeg 를 반입해 두면 받지 않는다(README_DEPLOYMENT.md) --
if ! "$PY" -B prepare_ffmpeg.py --check; then
  if [ -n "${PIP_NO_INDEX:-}" ]; then
    # 폐쇄망 설치(PIP_NO_INDEX)에서는 받기를 시도하지 않는다(재시도 대기만 길어짐).
    echo "FFmpeg가 없어 자막 삽입 MP4만 빼고 시작합니다. tools/ffmpeg를 반입하면 켜집니다(README_DEPLOYMENT.md)."
  else
    echo "자막을 입힌 MP4를 만드는 FFmpeg와 한국어 글꼴을 준비합니다. 처음 한 번 약 57MB를 내려받습니다..."
    "$PY" -u -B prepare_ffmpeg.py || echo "FFmpeg를 받지 못했습니다. 자막 삽입 MP4만 빼고 시작합니다. 인터넷 연결을 확인한 뒤 다시 실행하면 이어서 받습니다."
  fi
fi
chmod +x tools/ffmpeg/bin/ffmpeg 2>/dev/null   # Windows 에서 받아 반입하면 실행 권한이 빠질 수 있다

# -- 7. 서버 시작과 Chrome. Ctrl+C 또는 터미널을 닫을 때까지 여기서 기다린다 --
# 터미널을 닫으면(SIGHUP) run_windows.py 가 Ctrl+C 와 같이 서버를 정상 종료한다.
if [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
  echo "그래픽 화면(DISPLAY)이 없어 Chrome을 열 수 없을 수 있습니다. 서버 준비 후 표시되는 주소를 같은 PC의 Chrome에서 여세요."
fi
"$PY" -B run_windows.py || fail
