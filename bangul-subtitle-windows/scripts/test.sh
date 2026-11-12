#!/usr/bin/env bash
# 전체 검사 한 번에: Python unittest → JS node:test → ruff. 앱 폴더 어디서 불러도 된다.
set -euo pipefail
app="$(cd "$(dirname "$0")/.." && pwd)"
cd "$app"
python="$app/.venv/bin/python"
[ -x "$python" ] || { echo ".venv 가 없습니다. start_linux.sh 를 먼저 실행하세요."; exit 1; }

"$python" -B -m unittest discover -s tests -p 'test_*.py'
(cd tests && node --test test_find_replace.cjs test_frontend_values.cjs test_quality_garbled.cjs test_waveform_timing.cjs)
if "$python" -m ruff --version >/dev/null 2>&1; then
    "$python" -m ruff check backend tests run_windows.py prepare_analysis.py download_models.py windows_environment.py
else
    echo 'ruff 가 없어 정적 검사는 건너뜁니다 (pip install ruff==0.17.3).'
fi
echo '모든 검사 통과'
