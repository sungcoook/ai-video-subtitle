@echo off
setlocal

cd /d "%~dp0"

echo =========================================================
echo  water_STT Setup
echo =========================================================
echo.

:: -------------------------------------------------------
:: 1. Python check
:: -------------------------------------------------------
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found. Install Python 3.10+ first.
    echo         https://www.python.org/downloads/
    pause
    exit /b 1
)

for /f "tokens=2 delims= " %%v in ('python --version 2^>^&1') do (
    echo [OK] Python %%v
)

:: -------------------------------------------------------
:: 2. venv create
:: -------------------------------------------------------
if exist "venv\Scripts\python.exe" (
    echo [OK] venv already exists.
) else (
    echo [setup] Creating venv...
    python -m venv venv
    if errorlevel 1 (
        echo [ERROR] Failed to create venv.
        pause
        exit /b 1
    )
    echo [OK] venv created.
)

:: -------------------------------------------------------
:: 3. pip install
:: -------------------------------------------------------
echo [setup] Installing / updating packages...
venv\Scripts\python.exe -m pip install --upgrade pip --quiet
venv\Scripts\pip.exe install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] pip install failed. Check requirements.txt.
    pause
    exit /b 1
)
echo [OK] Packages installed.

:: -------------------------------------------------------
:: 4. ffmpeg check
:: -------------------------------------------------------
set FFMPEG_OK=0
if exist "ffmpeg\win\ffmpeg.exe"  set FFMPEG_OK=1
if exist "ffmpeg\bin\ffmpeg.exe"  set FFMPEG_OK=1
where ffmpeg >nul 2>&1 && set FFMPEG_OK=1

if "%FFMPEG_OK%"=="1" (
    echo [OK] ffmpeg found.
) else (
    echo [WARN] ffmpeg not found.
    echo        Place ffmpeg.exe in ffmpeg\win\ or add to system PATH.
    echo        Download: https://ffmpeg.org/download.html
)

:: -------------------------------------------------------
:: 5. Done
:: -------------------------------------------------------
echo.
echo =========================================================
echo  Setup complete.
echo  Run server-run.bat to start.
echo =========================================================
echo.
pause
endlocal
