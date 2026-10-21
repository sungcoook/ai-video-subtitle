@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".state" mkdir ".state"
if not exist ".venv\Scripts\python.exe" (
  call setup_windows.bat /auto
  if errorlevel 1 goto :failed
)
echo 모델을 다운로드하고 확인합니다. 최초 준비에는 인터넷 연결이 필요합니다.
".venv\Scripts\python.exe" -B download_models.py >".state\model-download.log" 2>&1
if errorlevel 1 goto :failed
call prepare_analysis.bat /auto
if errorlevel 1 goto :failed
echo 모델 준비가 완료됐습니다. 방울자막 실행.bat으로 실행하세요.
pause
exit /b 0
:failed
type ".state\model-download.log"
echo 모델 준비에 실패했습니다. .state\model-download.log와 .state\setup.log를 확인하세요.
pause
exit /b 1
