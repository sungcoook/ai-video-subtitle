#!/usr/bin/env bash
# =====================================================================
# start_linux.sh - Rocky Linux 용 방울자막 시작 순서(start_windows.bat + setup_windows.bat 과 같은 단계).
# 순서: 1. 배너 출력(--banner-only 이면 여기서 끝, 검사용)
#       2. Python 3.12 x64 찾기, 없으면 .venv 생성 → windows_environment.py 로 패키지 설치
#       3. 음성 인식 모델 확인, 없으면 download_models.py 로 받기(약 3.6GB)
#       4. 요약과 목차 모델 확인, 없으면 windows_environment.py --prepare-analysis 로 받기
#       5. NVIDIA GPU 가 있으면 GPU용 torch 확인, 없으면 prepare_gpu.py 로 설치(실패해도 계속)
#       6. 자막 입힌 MP4용 FFmpeg·한국어 글꼴 확인, 없으면 prepare_ffmpeg.py 로 받기(인터넷이 될 때만, 실패해도 계속)
#       7. run_windows.py 실행(서버 시작 후 Chrome 열기)
# 실행: bash start_linux.sh   (또는 ./start_linux.sh)
# 실제 Rocky Linux 실행은 아직 검증하지 않았다(README_DEPLOYMENT.md 참고).
# =====================================================================
set -u
cd "$(dirname "$(readlink -f "$0")")" || exit 1
export PYTHONIOENCODING=utf-8 PYTHONUNBUFFERED=1
# POSIX·EUC-KR 로캘에서도 한글 경로·로그를 UTF-8 로 유지한다.
export PYTHONUTF8=1
mkdir -p .state

[ -f bangwooli-banner.txt ] && cat bangwooli-banner.txt
[ "${1:-}" = "--banner-only" ] && exit 0

fail() {
  echo
  echo "방울자막을 시작하지 못했습니다. .state/setup.log, .state/analysis-setup.log, .state/launcher.log를 확인하세요."
  echo "서버 기록은 .state/server.log에 저장됩니다."
  exit 1
}

# 인자로 받은 Python 이 3.12 이고 64비트이면 0.
is_py312() { "$1" -c 'import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32 else 1)' 2>/dev/null; }

# -- 2. Python 과 패키지 --
echo "방울자막 실행 환경을 확인합니다..."
if [ -n "${BANGUL_PYTHON:-}" ]; then
  PY="$BANGUL_PYTHON"   # 이미 있는 인터프리터(conda 환경 등)를 그대로 쓴다
else
  PY=.venv/bin/python
  if [ ! -x "$PY" ]; then
    BOOT="$(command -v python3.12 || true)"
    if [ -z "$BOOT" ] || ! is_py312 "$BOOT"; then
      echo "Python 3.12 x64를 찾지 못했습니다. 'sudo dnf install python3.12'로 설치한 뒤 다시 실행하세요."
      fail
    fi
    echo "Python 가상환경을 만듭니다..."
    "$BOOT" -m venv .venv || fail
  fi
fi
is_py312 "$PY" || { echo "Python 3.12 x64가 아닙니다: $PY"; fail; }

if ! "$PY" -B windows_environment.py --check >/dev/null 2>&1; then
  echo "방울자막에 필요한 패키지를 설치합니다. 오프라인이면 PIP_NO_INDEX=1 PIP_FIND_LINKS=<wheelhouse>를 지정하세요."
  "$PY" -u -B windows_environment.py || fail
fi

# -- 3. 음성 인식 모델(Small, Medium, Large) --
if ! "$PY" -B download_models.py --check >/dev/null; then
  echo "음성 인식 모델(Small, Medium, Large)을 처음 준비합니다. 인터넷 연결이 필요하며 약 3.6GB를 내려받습니다..."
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
if [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
  echo "그래픽 화면(DISPLAY)이 없어 Chrome을 열 수 없을 수 있습니다. 서버 준비 후 표시되는 주소를 같은 PC의 Chrome에서 여세요."
fi
"$PY" -B run_windows.py || fail
