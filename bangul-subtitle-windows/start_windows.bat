@echo off
setlocal
chcp 65001 >nul
REM =====================================================================
REM start_windows.bat - 방울자막 시작 순서. 방울자막 실행.bat 이 이 파일을 부른다.
REM 순서: 1. 배너 출력(/banner-only 이면 여기서 끝, 검사용)
REM       2. 패키지까지 갖춘 Python 찾기, 없으면 setup_windows.bat /auto 로 .venv 설치
REM       3. 음성 인식 모델 확인, 없으면 download_models.py 로 받기(약 3.6GB)
REM       4. 요약과 목차 모델 확인, 없으면 prepare_analysis.bat /auto 로 받기
REM       5. NVIDIA GPU 가 있으면 GPU 가속 구성 요소 확인, 없으면 prepare_gpu.py 로 받기(약 4GB, 실패해도 계속)
REM       6. 자막 입힌 MP4용 FFmpeg 확인, 없으면 prepare_ffmpeg.py 로 받기(약 115MB, 실패해도 계속)
REM       7. run_windows.py 실행(서버 시작 후 Chrome 열기)
REM 처음 한 번은 인터넷이 필요하고, 그 뒤로는 확인만 하고 바로 시작한다.
REM =====================================================================
set "PYTHONIOENCODING=utf-8"
set "PYTHONUNBUFFERED=1"
cd /d "%~dp0"

if exist "bangwooli-banner.txt" type "bangwooli-banner.txt"
if /i "%~1"=="/banner-only" exit /b 0

REM -- 2. 바로 쓸 수 있는 Python 찾기 --
REM 후보마다 use_ready_python 이 windows_environment.py --check 로 고정 버전 패키지를 확인한다.
REM 후보 목록은 setup_windows.bat 과 거의 같다(차이와 그대로 둔 이유는 그 파일 설명 참고).
echo 방울자막 실행 환경을 확인합니다... 업데이트 직후 처음 한 번은 1분쯤 걸릴 수 있습니다.
set "BANGUL_PYTHON="
if exist ".venv\Scripts\python.exe" call :use_ready_python ".venv\Scripts\python.exe"
if not defined BANGUL_PYTHON if defined CONDA_PREFIX call :use_ready_python "%CONDA_PREFIX%\python.exe"
if not defined BANGUL_PYTHON if defined USERPROFILE if exist "%USERPROFILE%\.conda\envs\subtitle-ai\python.exe" call :use_ready_python "%USERPROFILE%\.conda\envs\subtitle-ai\python.exe"
if not defined BANGUL_PYTHON if defined USERPROFILE if exist "%USERPROFILE%\miniconda3\envs\subtitle-ai\python.exe" call :use_ready_python "%USERPROFILE%\miniconda3\envs\subtitle-ai\python.exe"
if not defined BANGUL_PYTHON if defined USERPROFILE if exist "%USERPROFILE%\anaconda3\envs\subtitle-ai\python.exe" call :use_ready_python "%USERPROFILE%\anaconda3\envs\subtitle-ai\python.exe"
if not defined BANGUL_PYTHON if defined USERPROFILE if exist "%USERPROFILE%\miniforge3\envs\subtitle-ai\python.exe" call :use_ready_python "%USERPROFILE%\miniforge3\envs\subtitle-ai\python.exe"
if not defined BANGUL_PYTHON if defined LOCALAPPDATA if exist "%LOCALAPPDATA%\miniconda3\envs\subtitle-ai\python.exe" call :use_ready_python "%LOCALAPPDATA%\miniconda3\envs\subtitle-ai\python.exe"
if not defined BANGUL_PYTHON if defined LOCALAPPDATA if exist "%LOCALAPPDATA%\anaconda3\envs\subtitle-ai\python.exe" call :use_ready_python "%LOCALAPPDATA%\anaconda3\envs\subtitle-ai\python.exe"
if not defined BANGUL_PYTHON if defined LOCALAPPDATA if exist "%LOCALAPPDATA%\miniforge3\envs\subtitle-ai\python.exe" call :use_ready_python "%LOCALAPPDATA%\miniforge3\envs\subtitle-ai\python.exe"
if not defined BANGUL_PYTHON if exist "C:\ProgramData\miniconda3\envs\subtitle-ai\python.exe" call :use_ready_python "C:\ProgramData\miniconda3\envs\subtitle-ai\python.exe"
if not defined BANGUL_PYTHON if exist "C:\ProgramData\anaconda3\envs\subtitle-ai\python.exe" call :use_ready_python "C:\ProgramData\anaconda3\envs\subtitle-ai\python.exe"
if not defined BANGUL_PYTHON if exist "C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe" call :use_ready_python "C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe"

if not defined BANGUL_PYTHON (
  for /f "delims=" %%P in ('where.exe python.exe 2^>nul') do if not defined BANGUL_PYTHON call :use_ready_python "%%P"
)

if not defined BANGUL_PYTHON (
  echo 방울자막 실행 환경을 준비합니다. 처음 실행할 때는 인터넷 연결이 필요할 수 있습니다.
  call setup_windows.bat /auto
  if errorlevel 1 goto :failed
  set "BANGUL_PYTHON=%CD%\.venv\Scripts\python.exe"
)

REM -- 3. 음성 인식 모델(Small, Medium, Large) --
echo 패키지 확인 완료. 방울자막을 시작합니다...
"%BANGUL_PYTHON%" -B download_models.py --check >nul
if errorlevel 1 (
  echo 음성 인식 모델^(Small, Medium, Large^)을 처음 준비합니다. 인터넷 연결이 필요하며 약 3.6GB를 내려받습니다...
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
if defined BANGUL_PREPARE_ANALYSIS call prepare_analysis.bat /auto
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
"%BANGUL_PYTHON%" -B run_windows.py
if errorlevel 1 goto :failed
exit /b 0

REM ---------------------------------------------------------------------
REM use_ready_python 경로: 경로가 있고 패키지 확인을 통과하면 BANGUL_PYTHON 에 기록한다.
REM 맞지 않아도 다음 후보로 넘어가도록 항상 0을 돌려준다.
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
