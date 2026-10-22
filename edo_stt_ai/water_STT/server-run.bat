@echo off
setlocal

cd /d "%~dp0"

:: -------------------------------------------------------
:: 1. venv check
:: -------------------------------------------------------
if not exist "venv\Scripts\python.exe" (
    echo [ERROR] venv not found. Run setup.bat first.
    pause
    exit /b 1
)

:: -------------------------------------------------------
:: 2. Start server
:: -------------------------------------------------------
set PORT=8080
set URL=http://127.0.0.1:%PORT%

echo [start] water_STT Manager: %URL%

:: Open browser after 2s delay
start /b cmd /c "timeout /t 2 /nobreak > nul && start %URL%"

venv\Scripts\python.exe manager.py --port %PORT%

endlocal
pause
