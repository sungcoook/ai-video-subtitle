#!/usr/bin/env bash
# Rocky Linux launcher: the same steps as start_windows.bat + setup_windows.bat
# (Python env -> speech models -> analysis models -> server + Chrome).
# Run: bash start_linux.sh   (or ./start_linux.sh; --banner-only prints the banner)
set -u
cd "$(dirname "$(readlink -f "$0")")" || exit 1
export PYTHONIOENCODING=utf-8 PYTHONUNBUFFERED=1
# Korean paths/logs stay UTF-8 even under a POSIX or EUC-KR locale.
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

is_py312() { "$1" -c 'import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32 else 1)' 2>/dev/null; }

echo "방울자막 실행 환경을 확인합니다..."
if [ -n "${BANGUL_PYTHON:-}" ]; then
  PY="$BANGUL_PYTHON"   # an existing interpreter (e.g. conda env) used as-is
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

if ! "$PY" -B download_models.py --check >/dev/null; then
  echo "음성 인식 모델(Small, Medium, Large)을 처음 준비합니다. 인터넷 연결이 필요하며 약 3.6GB를 내려받습니다..."
  "$PY" -u -B download_models.py || fail
fi

"$PY" -B prepare_analysis.py --check
code=$?
[ "$code" -ge 2 ] && fail
if [ "$code" -eq 1 ]; then
  echo "목차·제목·요약 모델을 준비합니다. tools/llama/llama-server가 먼저 있어야 합니다(README_DEPLOYMENT.md)."
  "$PY" -u -B windows_environment.py --prepare-analysis || fail
fi

if [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
  echo "그래픽 화면(DISPLAY)이 없어 Chrome을 열 수 없을 수 있습니다. 서버 준비 후 표시되는 주소를 같은 PC의 Chrome에서 여세요."
fi
"$PY" -B run_windows.py || fail
