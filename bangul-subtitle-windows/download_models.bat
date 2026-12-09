@echo off
setlocal
chcp 65001 >nul
REM =====================================================================
REM download_models.bat - 모델만 따로 받는 수동 실행용. 방울자막 실행.bat 은 이 파일을 쓰지 않는다.
REM 순서: 1. .venv 가 없으면 setup_windows.bat /auto
REM       2. 음성 인식 모델 받기(기록: .state 폴더의 model-download.log)
REM       3. prepare_analysis.bat /auto 로 요약과 목차 모델 받기
REM 이 파일이 부르는 것: setup_windows.bat, .venv 의 Python 으로 download_models.py, prepare_analysis.bat.
REM start_windows.bat 과 달리 --check 없이 바로 받는다. 이미 맞는 파일은 download_models.py 가 해시만 확인하고 건너뛴다.
REM =====================================================================
cd /d "%~dp0"
if not exist ".state" mkdir ".state"
if not exist ".venv\Scripts\python.exe" (
  call "%~dp0setup_windows.bat" /auto
  if errorlevel 1 goto :failed
)
echo 모델을 다운로드하고 확인합니다. 최초 준비에는 인터넷 연결이 필요합니다.
REM 음성 인식 모델 받기의 출력은 화면 대신 model-download.log 에만 쓴다. 실패하면 failed 가 그 기록을 화면에 보여 준다.
REM prepare_analysis.bat 은 BANGUL_PYTHON 이 없으므로 .venv 의 Python 을 쓴다.
".venv\Scripts\python.exe" -B download_models.py >".state\model-download.log" 2>&1
if errorlevel 1 goto :failed
call "%~dp0prepare_analysis.bat" /auto
if errorlevel 1 goto :failed
echo 모델 준비가 완료됐습니다. 방울자막 실행.bat으로 실행하세요.
pause
exit /b 0
REM failed: 음성 인식 모델 받기 기록이 있으면 화면에 보여 주고, 단계별 기록 파일 세 개를 안내한다.
REM   setup 단계에서 실패하면 model-download.log 가 아직 없으므로 있을 때만 보여 준다.
:failed
if exist ".state\model-download.log" type ".state\model-download.log"
echo 모델 준비에 실패했습니다. .state 폴더의 setup.log, model-download.log, analysis-setup.log를 확인하세요.
pause
exit /b 1
