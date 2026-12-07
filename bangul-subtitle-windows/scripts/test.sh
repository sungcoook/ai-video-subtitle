#!/usr/bin/env bash
# 전체 검사 한 번에: Python unittest → JS node:test → ruff. 앱 폴더 어디서 불러도 된다.
# Rocky Linux 용(test.ps1 과 같은 순서). 어느 단계든 실패하면 set -e 로 바로 멈추고 종료 코드가 0 이 아니다.
# Playwright 브라우저 테스트(*.spec.cjs)와 tests/run_*.py 수동 도구는 여기서 돌리지 않는다.
set -euo pipefail
# 이 스크립트(scripts/)의 부모 폴더가 앱 폴더다.
app="$(cd "$(dirname "$0")/.." && pwd)"
cd "$app"
python="$app/.venv/bin/python"
[ -x "$python" ] || { echo ".venv 가 없습니다. start_linux.sh 를 먼저 실행하세요."; exit 1; }

"$python" -B -m unittest discover -s tests -p 'test_*.py'
(cd tests && npm test)
# ruff 는 고정 패키지 목록에 없다. 설치돼 있을 때만 정적 검사를 한다(CI 는 ruff==0.17.3 을 따로 설치한다).
if "$python" -m ruff --version >/dev/null 2>&1; then
    "$python" -m ruff check .
else
    echo 'ruff 가 없어 정적 검사는 건너뜁니다 (pip install ruff==0.17.3).'
fi
echo '모든 검사 통과'
