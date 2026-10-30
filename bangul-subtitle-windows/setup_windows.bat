@echo off
setlocal
chcp 65001 >nul
REM =====================================================================
REM setup_windows.bat - 방울자막 실행 환경(.venv와 고정 버전 패키지)을 준비한다.
REM 호출: start_windows.bat, download_models.bat, prepare_analysis.bat 이 /auto 로 부른다.
REM       /auto 이면 끝나도 pause 하지 않고 종료 코드만 돌려준다(0 성공, 1 실패).
REM 순서: 1. 3.12 x64 Python 찾기  2. .venv 만들기(없을 때만)
REM       3. windows_environment.py 로 패키지 확인과 설치(기록: .state 폴더의 setup.log)
REM 위 chcp 65001 은 한글 출력용이다. 이 주석도 그 뒤에 두어야 깨지지 않는다.
REM =====================================================================
set "PYTHONIOENCODING=utf-8"
set "PYTHONUNBUFFERED=1"
cd /d "%~dp0"
if not exist ".state" mkdir ".state"

REM -- 1. .venv 를 만들 Python 3.12 x64 찾기 --
REM 아래 후보를 위에서부터 차례로 보고 처음 맞는 것을 쓴다(use_python 이 버전을 확인).
REM 후보: .venv, 사용자 설치 Python312, 지금 켜진 conda, subtitle-ai 이름의 conda 환경들.
REM start_windows.bat 에도 비슷한 후보 목록이 있지만 그쪽은 패키지까지 갖춘 환경만 고르고
REM Python312 사용자 설치 경로가 없다. 한곳으로 모으려면 공용 bat 파일을 새로 두고 setlocal 밖으로
REM 변수를 넘겨야 해서 그대로 둔다. 후보를 바꿀 때는 두 파일을 함께 고친다.
set "BANGUL_BOOTSTRAP_PYTHON="
if exist ".venv\Scripts\python.exe" call :use_python ".venv\Scripts\python.exe"
if not defined BANGUL_BOOTSTRAP_PYTHON if defined LOCALAPPDATA if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" call :use_python "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined BANGUL_BOOTSTRAP_PYTHON if defined CONDA_PREFIX call :use_python "%CONDA_PREFIX%\python.exe"
if not defined BANGUL_BOOTSTRAP_PYTHON if defined USERPROFILE if exist "%USERPROFILE%\.conda\envs\subtitle-ai\python.exe" call :use_python "%USERPROFILE%\.conda\envs\subtitle-ai\python.exe"
if not defined BANGUL_BOOTSTRAP_PYTHON if defined USERPROFILE if exist "%USERPROFILE%\miniconda3\envs\subtitle-ai\python.exe" call :use_python "%USERPROFILE%\miniconda3\envs\subtitle-ai\python.exe"
if not defined BANGUL_BOOTSTRAP_PYTHON if defined USERPROFILE if exist "%USERPROFILE%\anaconda3\envs\subtitle-ai\python.exe" call :use_python "%USERPROFILE%\anaconda3\envs\subtitle-ai\python.exe"
if not defined BANGUL_BOOTSTRAP_PYTHON if defined USERPROFILE if exist "%USERPROFILE%\miniforge3\envs\subtitle-ai\python.exe" call :use_python "%USERPROFILE%\miniforge3\envs\subtitle-ai\python.exe"
if not defined BANGUL_BOOTSTRAP_PYTHON if defined LOCALAPPDATA if exist "%LOCALAPPDATA%\miniconda3\envs\subtitle-ai\python.exe" call :use_python "%LOCALAPPDATA%\miniconda3\envs\subtitle-ai\python.exe"
if not defined BANGUL_BOOTSTRAP_PYTHON if defined LOCALAPPDATA if exist "%LOCALAPPDATA%\anaconda3\envs\subtitle-ai\python.exe" call :use_python "%LOCALAPPDATA%\anaconda3\envs\subtitle-ai\python.exe"
if not defined BANGUL_BOOTSTRAP_PYTHON if defined LOCALAPPDATA if exist "%LOCALAPPDATA%\miniforge3\envs\subtitle-ai\python.exe" call :use_python "%LOCALAPPDATA%\miniforge3\envs\subtitle-ai\python.exe"
if not defined BANGUL_BOOTSTRAP_PYTHON if exist "C:\ProgramData\miniconda3\envs\subtitle-ai\python.exe" call :use_python "C:\ProgramData\miniconda3\envs\subtitle-ai\python.exe"
if not defined BANGUL_BOOTSTRAP_PYTHON if exist "C:\ProgramData\anaconda3\envs\subtitle-ai\python.exe" call :use_python "C:\ProgramData\anaconda3\envs\subtitle-ai\python.exe"
if not defined BANGUL_BOOTSTRAP_PYTHON if exist "C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe" call :use_python "C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe"

REM 그래도 없으면 PATH 의 python.exe, 마지막으로 Windows Python 런처 py -3.12 를 시도한다.
if not defined BANGUL_BOOTSTRAP_PYTHON (
  for /f "delims=" %%P in ('where.exe python.exe 2^>nul') do if not defined BANGUL_BOOTSTRAP_PYTHON call :use_python "%%P"
)
if not defined BANGUL_BOOTSTRAP_PYTHON (
  py -3.12 -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3,12) and sys.maxsize > 2**32 else 1)" >nul 2>nul
  if not errorlevel 1 set "BANGUL_BOOTSTRAP_PYTHON=py -3.12"
)
if not defined BANGUL_BOOTSTRAP_PYTHON goto :no_python

REM -- 2. 가상환경 만들기(이미 있으면 건너뜀) --
if not exist ".venv\Scripts\python.exe" (
  echo Python 가상환경을 만듭니다...
  call :make_venv
  if errorlevel 1 goto :failed
)

REM -- 3. 패키지 확인과 설치. 이미 맞으면 pip 를 부르지 않는다 --
echo 방울자막에 필요한 패키지를 확인하고 설치합니다...
echo 다운로드와 설치 내역이 아래에 실시간으로 표시됩니다.
".venv\Scripts\python.exe" -u -B windows_environment.py
if errorlevel 1 goto :failed
echo.
echo 실행 환경 준비가 끝났습니다.
if /i "%~1"=="/auto" exit /b 0
pause
exit /b 0

REM ---------------------------------------------------------------------
REM use_python 경로: 경로가 있고 Python 3.12 64비트이면 BANGUL_BOOTSTRAP_PYTHON 에 기록한다.
REM 맞지 않아도 오류로 끝내지 않고 다음 후보로 넘어가도록 항상 0을 돌려준다.
REM ---------------------------------------------------------------------
:use_python
if not exist "%~1" exit /b 0
"%~1" -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3,12) and sys.maxsize > 2**32 else 1)" >nul 2>nul
if errorlevel 1 exit /b 0
set "BANGUL_BOOTSTRAP_PYTHON=%~1"
exit /b 0

REM make_venv: 찾은 Python 으로 .venv 를 만든다. py 런처는 따옴표 없이 불러야 한다.
:make_venv
if /i "%BANGUL_BOOTSTRAP_PYTHON%"=="py -3.12" (
  py -3.12 -m venv .venv
) else (
  "%BANGUL_BOOTSTRAP_PYTHON%" -m venv .venv
)
exit /b %errorlevel%

REM no_python: Python 을 못 찾았을 때의 안내
:no_python
echo Python 3.12 x64를 찾지 못했습니다. Python을 설치한 뒤 다시 실행하세요.
echo Python 설치 프로그램: https://www.python.org/downloads/windows/
echo 기존 Python 환경은 찾지 못했으며, 'py -3.12'와 'python.exe' 경로를 확인했습니다.
goto :failed

REM failed: 실패 안내. /auto 가 아니면 창이 바로 닫히지 않게 pause 한다.
:failed
echo.
echo 설치 또는 환경 확인에 실패했습니다. .state\setup.log를 확인하세요.
if /i not "%~1"=="/auto" pause
exit /b 1
