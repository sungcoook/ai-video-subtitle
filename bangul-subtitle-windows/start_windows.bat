@echo off
setlocal
chcp 65001 >nul
set "PYTHONIOENCODING=utf-8"
set "PYTHONUNBUFFERED=1"
cd /d "%~dp0"

if exist "bangwooli-banner.txt" type "bangwooli-banner.txt"
if /i "%~1"=="/banner-only" exit /b 0

echo 방울자막 실행 환경을 확인합니다...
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

echo 패키지 확인 완료. 방울자막을 시작합니다...
"%BANGUL_PYTHON%" -B download_models.py --check >nul
if errorlevel 1 (
  echo 음성 인식 모델^(Small, Medium, Large^)을 처음 준비합니다. 인터넷 연결이 필요하며 약 3.6GB를 내려받습니다...
  "%BANGUL_PYTHON%" -u -B download_models.py
  if errorlevel 1 goto :failed
)
set "BANGUL_PREPARE_ANALYSIS="
"%BANGUL_PYTHON%" -B prepare_analysis.py --check
if errorlevel 2 goto :failed
if errorlevel 1 set "BANGUL_PREPARE_ANALYSIS=1"
if defined BANGUL_PREPARE_ANALYSIS call prepare_analysis.bat /auto
if errorlevel 1 goto :failed
"%BANGUL_PYTHON%" -B run_windows.py
if errorlevel 1 goto :failed
exit /b 0

:use_ready_python
if not exist "%~1" exit /b 0
"%~1" -B windows_environment.py --check >nul 2>nul
if errorlevel 1 exit /b 0
set "BANGUL_PYTHON=%~1"
exit /b 0

:failed
echo.
echo 방울자막을 시작하지 못했습니다. .state\setup.log와 .state\launcher.log를 확인하세요.
echo 서버 기록은 .state\server.log에 저장됩니다.
pause
exit /b 1
