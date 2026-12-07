@echo off
setlocal
chcp 65001 >nul
REM =====================================================================
REM 방울자막 실행.bat - 사용자가 두 번 눌러 여는 시작 파일. 저장소 루트에 두어 찾기 쉽게 한다.
REM 하는 일: 앱 폴더 bangul-subtitle-windows 의 start_windows.bat 을 불러 설치 확인부터 서버 실행·Chrome 열기까지 맡긴다.
REM 왜 따로 있나: 실제 순서는 앱 폴더 안에 있고, 사용자가 폴더 안의 여러 bat 중 무엇을 눌러야 하는지 몰라도 되게 한다.
REM 이 파일의 위치를 기준으로 경로를 만들므로 어느 폴더에서 실행해도 된다. 끝나면 start_windows.bat 의 종료 코드를 돌려준다.
REM =====================================================================
call "%~dp0bangul-subtitle-windows\start_windows.bat"
exit /b %errorlevel%
