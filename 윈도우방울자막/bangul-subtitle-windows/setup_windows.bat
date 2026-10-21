@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".state" mkdir ".state"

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

if not defined BANGUL_BOOTSTRAP_PYTHON (
  for /f "delims=" %%P in ('where.exe python.exe 2^>nul') do if not defined BANGUL_BOOTSTRAP_PYTHON call :use_python "%%P"
)
if not defined BANGUL_BOOTSTRAP_PYTHON (
  py -3.12 -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3,12) and sys.maxsize > 2**32 else 1)" >nul 2>nul
  if not errorlevel 1 set "BANGUL_BOOTSTRAP_PYTHON=py -3.12"
)
if not defined BANGUL_BOOTSTRAP_PYTHON goto :no_python

if not exist ".venv\Scripts\python.exe" (
  echo Python 가상환경을 만듭니다...
  call :make_venv
  if errorlevel 1 goto :failed
)

echo 방울자막에 필요한 패키지를 확인하고 설치합니다...
".venv\Scripts\python.exe" -m pip install --no-cache-dir --disable-pip-version-check -r requirements-windows.txt >".state\setup.log" 2>&1
if errorlevel 1 goto :failed
".venv\Scripts\python.exe" -m pip check >>".state\setup.log" 2>&1
if errorlevel 1 goto :failed
".venv\Scripts\python.exe" -c "import importlib.metadata as m; required={'fastapi':'0.143.0','uvicorn':'0.54.0','faster-whisper':'1.2.1','av':'18.1.0','python-multipart':'0.0.32','kiwipiepy':'0.24.0','torch':'2.8.0','transformers':'5.20.2','soynlp':'0.0.493','librosa':'0.11.0','ctranslate2':'4.8.3','huggingface-hub':'2.2.0'}; assert all(m.version(k)==v for k,v in required.items())" >>".state\setup.log" 2>&1
if errorlevel 1 goto :failed
type ".state\setup.log"
echo.
echo 실행 환경 준비가 끝났습니다.
if /i "%~1"=="/auto" exit /b 0
pause
exit /b 0

:use_python
if not exist "%~1" exit /b 0
"%~1" -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3,12) and sys.maxsize > 2**32 else 1)" >nul 2>nul
if errorlevel 1 exit /b 0
set "BANGUL_BOOTSTRAP_PYTHON=%~1"
exit /b 0

:make_venv
if /i "%BANGUL_BOOTSTRAP_PYTHON%"=="py -3.12" (
  py -3.12 -m venv .venv
) else (
  "%BANGUL_BOOTSTRAP_PYTHON%" -m venv .venv
)
exit /b %errorlevel%

:no_python
echo Python 3.12 x64를 찾지 못했습니다. Python을 설치한 뒤 다시 실행하세요.
echo Python 설치 프로그램: https://www.python.org/downloads/windows/
echo 기존 Python 환경은 찾지 못했으며, 'py -3.12'와 'python.exe' 경로를 확인했습니다.
goto :failed

:failed
echo.
echo 설치 또는 환경 확인에 실패했습니다. .state\setup.log를 확인하세요.
if /i not "%~1"=="/auto" pause
exit /b 1
