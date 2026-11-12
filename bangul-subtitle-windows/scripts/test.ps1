# 전체 검사 한 번에: Python unittest → JS node:test → ruff. 앱 폴더 어디서 불러도 된다.
$ErrorActionPreference = 'Stop'
$app = Split-Path -Parent $PSScriptRoot
Set-Location $app
$python = Join-Path $app '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw ".venv 가 없습니다. setup_windows.bat 을 먼저 실행하세요." }

& $python -B -m unittest discover -s tests -p 'test_*.py'
if ($LASTEXITCODE -ne 0) { throw 'unittest 실패' }

Push-Location tests
try {
    node --test test_find_replace.cjs test_frontend_values.cjs test_quality_garbled.cjs test_waveform_timing.cjs
    if ($LASTEXITCODE -ne 0) { throw 'node --test 실패' }
} finally { Pop-Location }

# PowerShell 5.1 은 'Stop' 에서 네이티브 명령의 stderr 를 오류로 바꿔, ruff 가 없으면 건너뛰지 못하고 멈췄다.
$ErrorActionPreference = 'Continue'
& $python -m ruff --version *> $null
$hasRuff = $LASTEXITCODE -eq 0
$ErrorActionPreference = 'Stop'
if ($hasRuff) {
    & $python -m ruff check backend tests run_windows.py prepare_analysis.py download_models.py windows_environment.py
    if ($LASTEXITCODE -ne 0) { throw 'ruff 실패' }
} else {
    Write-Host 'ruff 가 없어 정적 검사는 건너뜁니다 (pip install ruff==0.17.3).'
}
Write-Host '모든 검사 통과'
