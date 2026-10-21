@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".state" mkdir ".state"
if not exist ".venv\Scripts\python.exe" (
  call setup_windows.bat /auto
  if errorlevel 1 exit /b 1
)
echo 요약·목차 CPU 모델과 실행기를 준비합니다. 최초 준비에는 인터넷과 약 3GB의 여유 공간이 필요합니다.
".venv\Scripts\python.exe" -B prepare_analysis.py >".state\analysis-setup.log" 2>&1
if errorlevel 1 (
  type ".state\analysis-setup.log"
  echo 요약 모델 준비에 실패했습니다. 인터넷과 디스크 여유 공간을 확인해주세요.
  if /i not "%~1"=="/auto" pause
  exit /b 1
)
echo 요약·목차 모델 준비가 완료됐습니다.
if /i not "%~1"=="/auto" pause
exit /b 0
