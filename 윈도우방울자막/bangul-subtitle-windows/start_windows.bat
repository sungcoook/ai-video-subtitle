@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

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

set "BANGUL_PREPARE_ANALYSIS="
if not exist "models\text-analysis\Qwen3.5-4B-Q4_K_M.gguf" set "BANGUL_PREPARE_ANALYSIS=1"
if not exist "tools\llama\llama-server.exe" set "BANGUL_PREPARE_ANALYSIS=1"
if defined BANGUL_PREPARE_ANALYSIS call prepare_analysis.bat /auto
"%BANGUL_PYTHON%" -B run_windows.py
if errorlevel 1 goto :failed
exit /b 0

:use_ready_python
if not exist "%~1" exit /b 0
"%~1" -c "import sys,importlib.metadata as m; required={'fastapi':'0.143.0','uvicorn':'0.54.0','faster-whisper':'1.2.1','av':'18.1.0','python-multipart':'0.0.32','kiwipiepy':'0.24.0','torch':'2.8.0','transformers':'5.20.2','soynlp':'0.0.493','librosa':'0.11.0','ctranslate2':'4.8.3','huggingface-hub':'2.2.0'}; raise SystemExit(0 if sys.version_info >= (3,10) and sys.maxsize > 2**32 and all(m.version(k)==v for k,v in required.items()) else 1)" >nul 2>nul
if errorlevel 1 exit /b 0
set "BANGUL_PYTHON=%~1"
exit /b 0

:failed
echo.
echo 방울자막을 시작하지 못했습니다. .state\setup.log와 .state\launcher.log를 확인하세요.
echo 서버 기록은 .state\server.log에 저장됩니다.
pause
exit /b 1
