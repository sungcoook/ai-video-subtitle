@echo off
setlocal
chcp 65001 >nul
REM =====================================================================
REM start_windows.bat - 방울자막 시작 순서. 방울자막 실행.bat 이 이 파일을 부른다.
REM 순서: 1. 배너 출력(/banner-only 이면 여기서 끝, 검사용)
REM       2. 앱 폴더 .venv 확인, 없거나 맞지 않으면 setup_windows.bat /auto 로 전용 Python·.venv·패키지 준비
REM       3. 지원을 끝낸 Whisper Small·Medium 폴더 정리, 음성 인식 모델 확인, 없으면 download_models.py 로 받기(약 5.9GB)
REM       4. 요약과 목차 모델 확인, 없으면 prepare_analysis.bat /auto 로 받기
REM       5. NVIDIA GPU 가 있으면 GPU 가속 구성 요소 확인, 없으면 prepare_gpu.py 로 받기(약 4GB, 실패해도 계속)
REM       6. 자막 입힌 MP4용 FFmpeg 확인, 없으면 prepare_ffmpeg.py 로 받기(약 115MB, 실패해도 계속)
REM       7. run_windows.py 실행(서버 시작 후 Chrome 열기)
REM 처음 한 번은 인터넷이 필요하고, 그 뒤로는 확인만 하고 바로 시작한다.
REM 이 파일이 부르는 것: windows_environment.py, setup_windows.bat, download_models.py, prepare_analysis.py,
REM   prepare_analysis.bat, prepare_gpu.py, prepare_ffmpeg.py, run_windows.py. 모두 이 앱 폴더의 .venv Python 으로 실행한다.
REM 단계 2~4 는 필수라 실패하면 failed 로 가서 멈추고, 5·6 은 선택이라 실패해도 안내만 하고 계속한다.
REM 테스트 주의: tests 의 test_analysis_default·test_prepare_gpu·test_prepare_ffmpeg·test_python_runtime 이 이 파일 글을 읽어
REM   각 단계의 --check 호출 글자, FFmpeg 확인이 run_windows.py 실행보다 앞에 있는지, conda 경로 변수를 쓰지 않는지 검사한다.
REM =====================================================================
REM 자식 Python 출력을 UTF-8 로, 버퍼 없이 바로 보이게 한다. 한글 안내가 깨지거나 늦게 나오지 않게 하려는 것이다.
set "PYTHONIOENCODING=utf-8"
set "PYTHONUNBUFFERED=1"
REM 어디서 실행해도 이 파일이 있는 앱 폴더를 작업 폴더로 삼는다. 아래 상대 경로가 모두 이 폴더 기준이다.
cd /d "%~dp0"

REM -- 1. 배너. /banner-only 는 배너 표시만 확인하는 검사용 인자다 --
if exist "bangwooli-banner.txt" type "bangwooli-banner.txt"
if /i "%~1"=="/banner-only" exit /b 0

REM -- 2. 실행 환경: 앱 폴더의 .venv 만 쓴다(PC 에 깔린 Python 은 버전과 무관하게 쓰지 않는다, 2026-11-16) --
REM use_ready_python 이 windows_environment.py --check 로 고정 버전 패키지를 확인한다.
REM 맞지 않으면 setup_windows.bat /auto 가 전용 Python(tools\python)을 받고 .venv 를 만들어 패키지를 설치한다.
echo 방울자막 실행 환경을 확인합니다... 업데이트 직후 처음 한 번은 1분쯤 걸릴 수 있습니다.
REM BANGUL_PYTHON 은 아래 단계와 prepare_analysis.bat 이 함께 쓰는 Python 경로다. 바깥에서 물려받은 값은 먼저 비운다.
set "BANGUL_PYTHON="
if exist ".venv\Scripts\python.exe" call :use_ready_python ".venv\Scripts\python.exe"

if not defined BANGUL_PYTHON (
  echo 방울자막 실행 환경을 준비합니다. 처음 실행할 때는 인터넷 연결이 필요합니다.
  call "%~dp0setup_windows.bat" /auto
  if errorlevel 1 goto :failed
  set "BANGUL_PYTHON=%CD%\.venv\Scripts\python.exe"
)

REM -- 3. 음성 인식 모델(Cohere Transcribe, OpenAI Whisper) --
echo 패키지 확인 완료. 방울자막을 시작합니다...
REM 예전 models\small·models\medium 폴더를 지운다(링크·지울 수 없는 폴더는 안내만 하고 계속한다).
"%BANGUL_PYTHON%" -B download_models.py --prune-retired
"%BANGUL_PYTHON%" -B download_models.py --check >nul
if errorlevel 1 (
  echo 음성 인식 모델^(Cohere Transcribe, OpenAI Whisper^)을 준비합니다. 인터넷 연결이 필요하며 처음에는 약 5.9GB를 내려받습니다...
  "%BANGUL_PYTHON%" -u -B download_models.py
  if errorlevel 1 goto :failed
)
REM -- 4. 요약과 목차 모델 --
REM prepare_analysis.py --check 종료 코드: 0 준비됨, 1 받아야 함, 2 설정 오류(중단)
REM errorlevel N 은 N 이상이라는 뜻이라 2 를 먼저 검사한다.
set "BANGUL_PREPARE_ANALYSIS="
"%BANGUL_PYTHON%" -B prepare_analysis.py --check
if errorlevel 2 goto :failed
if errorlevel 1 set "BANGUL_PREPARE_ANALYSIS=1"
if defined BANGUL_PREPARE_ANALYSIS call "%~dp0prepare_analysis.bat" /auto
REM 받지 않았으면 errorlevel 은 위 --check 의 0 그대로라 통과하고, 받았으면 prepare_analysis.bat 의 결과를 본다.
if errorlevel 1 goto :failed
REM -- 5. GPU 가속. NVIDIA GPU 가 있을 때만 받는다. 받지 못해도 앱은 CPU 로 시작한다(다음 실행 때 다시 시도) --
REM prepare_gpu.py --check 종료 코드: 0 할 일 없음(GPU 없음 포함), 1 받아야 함. 끄려면 SUBTITLE_DEVICE=cpu
"%BANGUL_PYTHON%" -B prepare_gpu.py --check
if errorlevel 1 (
  echo NVIDIA GPU를 찾았습니다. GPU 가속 구성 요소를 준비합니다. 처음 한 번 약 4GB를 내려받으며 시간이 걸립니다...
  "%BANGUL_PYTHON%" -u -B prepare_gpu.py
  if errorlevel 1 echo GPU 가속 구성 요소를 다 준비하지 못했습니다. 준비되지 않은 부분은 CPU로 실행합니다. 인터넷 연결과 디스크 여유를 확인한 뒤 다시 실행하면 다시 시도합니다.
)
REM -- 6. 자막 입힌 MP4용 FFmpeg. 받지 못해도 앱은 시작한다(MP4 내보내기만 꺼지고 다음 실행 때 이어 받음) --
"%BANGUL_PYTHON%" -B prepare_ffmpeg.py --check
if errorlevel 1 (
  echo 자막을 입힌 MP4를 만드는 FFmpeg를 준비합니다. 처음 한 번 약 115MB를 내려받습니다...
  "%BANGUL_PYTHON%" -u -B prepare_ffmpeg.py
  if errorlevel 1 echo FFmpeg를 받지 못했습니다. 자막 삽입 MP4만 빼고 시작합니다. 인터넷 연결을 확인한 뒤 다시 실행하면 이어서 받습니다.
)
REM -- 7. 서버 시작과 Chrome. 창을 닫거나 Ctrl+C 로 끝낼 때까지 여기서 기다린다 --
REM run_windows.py 는 실행 오류일 때 1 을 돌려준다. 이미 떠 있는 서버를 열었으면 바로 0 으로 끝나 창이 닫힌다.
"%BANGUL_PYTHON%" -B run_windows.py
if errorlevel 1 goto :failed
exit /b 0

REM ---------------------------------------------------------------------
REM use_ready_python 경로: 경로가 있고 패키지 확인을 통과하면 BANGUL_PYTHON 에 기록한다.
REM 맞지 않아도 항상 0을 돌려준다. 지금 후보는 .venv 하나뿐이라, 맞지 않으면 BANGUL_PYTHON 이 빈 채로 남고
REM 2단계가 setup_windows.bat /auto 로 넘어간다. 예전에는 PC 의 Python 후보를 차례로 시험했다.
REM windows_environment.py --check 는 버전이 맞아도 검사 표시가 없으면 import 검사까지 하므로 1분쯤 걸릴 수 있다.
REM ---------------------------------------------------------------------
:use_ready_python
if not exist "%~1" exit /b 0
"%~1" -B windows_environment.py --check >nul 2>nul
if errorlevel 1 exit /b 0
set "BANGUL_PYTHON=%~1"
exit /b 0

REM failed: 실패 안내와 기록 위치. 창이 바로 닫히지 않게 pause 한다.
:failed
echo.
echo 방울자막을 시작하지 못했습니다. .state\setup.log와 .state\launcher.log를 확인하세요.
echo 서버 기록은 .state\server.log에 저장됩니다.
pause
exit /b 1
