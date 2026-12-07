# 전체 검사 한 번에: Python unittest → JS node:test → ruff. 앱 폴더 어디서 불러도 된다.
# 실행: powershell -ExecutionPolicy Bypass -File scripts\test.ps1 처럼 부른다. Playwright 브라우저 테스트(*.spec.cjs)와
#   tests\run_*.py 수동 도구는 여기서 돌리지 않는다. 단계 하나라도 실패하면 throw 로 멈추고 종료 코드가 0 이 아니다.
# 'Stop': cmdlet 오류를 바로 멈춤으로 바꾼다. 네이티브 명령(python·npm)의 실패는 $LASTEXITCODE 로 따로 본다.
$ErrorActionPreference = 'Stop'
# 이 스크립트(scripts\)의 부모 폴더가 앱 폴더다. 테스트는 앱 폴더를 작업 폴더로 삼아야 한다.
$app = Split-Path -Parent $PSScriptRoot
Set-Location $app
$python = Join-Path $app '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw ".venv 가 없습니다. setup_windows.bat 을 먼저 실행하세요." }

& $python -B -m unittest discover -s tests -p 'test_*.py'
if ($LASTEXITCODE -ne 0) { throw 'unittest 실패' }

# JS 단위 검사 목록은 tests\package.json 의 test 스크립트 한 곳에 있다(CI 도 같은 것을 쓴다).
Push-Location tests
try {
    npm test
    if ($LASTEXITCODE -ne 0) { throw 'node --test 실패' }
} finally { Pop-Location }

# PowerShell 5.1 은 'Stop' 에서 네이티브 명령의 stderr 를 오류로 바꿔, ruff 가 없으면 건너뛰지 못하고 멈췄다.
$ErrorActionPreference = 'Continue'
& $python -m ruff --version *> $null
$hasRuff = $LASTEXITCODE -eq 0
$ErrorActionPreference = 'Stop'
if ($hasRuff) {
    & $python -m ruff check .
    if ($LASTEXITCODE -ne 0) { throw 'ruff 실패' }
} else {
    Write-Host 'ruff 가 없어 정적 검사는 건너뜁니다 (pip install ruff==0.17.3).'
}
Write-Host '모든 검사 통과'
