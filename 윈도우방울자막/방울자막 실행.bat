@echo off
setlocal
chcp 65001 >nul
call "%~dp0bangul-subtitle-windows\start_windows.bat"
exit /b %errorlevel%
