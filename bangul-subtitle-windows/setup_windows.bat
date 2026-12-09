@echo off
setlocal
chcp 65001 >nul
REM =====================================================================
REM setup_windows.bat - 방울자막 실행 환경(전용 Python, .venv, 고정 버전 패키지)을 준비한다.
REM 호출: start_windows.bat, download_models.bat, prepare_analysis.bat 이 /auto 로 부른다.
REM       /auto 이면 끝나도 pause 하지 않고 종료 코드만 돌려준다(0 성공, 1 실패).
REM 순서: 1. 전용 Python 3.12(tools\python) 준비, 없으면 python-runtime.txt 의 주소에서 받기(약 22MB)
REM       2. .venv 확인, 없거나 쓸 수 없으면 전용 Python 으로 새로 만들기
REM       3. windows_environment.py 로 패키지 확인과 설치(기록: .state 폴더의 setup.log)
REM 사용자 PC 에 깔린 Python(버전 무관, 없어도 됨)은 쓰지 않는다(2026-11-16 사용자 결정).
REM 위 chcp 65001 은 한글 출력용이다. 이 주석도 그 뒤에 두어야 깨지지 않는다.
REM 왜 따로 있나: 사용자 PC 에 Python 이 없거나 버전이 달라도 같은 환경을 만들기 위해서다. 이 파일이 없으면
REM   PC 마다 다른 Python 으로 패키지를 깔게 되어 torch 같은 휠이 맞지 않는다.
REM 이 파일이 부르는 것: curl.exe·tar.exe·certutil, tools\python\python.exe -m venv, windows_environment.py.
REM 결과: tools\python 전용 Python, .venv 가상환경과 고정 버전 패키지, .state 폴더의 setup.log·environment-verified.
REM 테스트 주의: tests\test_python_runtime.py 가 이 파일 글에서 python-runtime.txt 와 venv 만드는 줄을 찾고,
REM   conda 경로 변수를 쓰지 않는지 검사한다.
REM =====================================================================
set "PYTHONIOENCODING=utf-8"
set "PYTHONUNBUFFERED=1"
cd /d "%~dp0"
if not exist ".state" mkdir ".state"

REM -- 1. 전용 Python. tools\python\python.exe 가 있으면 받지 않는다 --
if not exist "tools\python\python.exe" (
  call :get_python
  if errorlevel 1 goto :failed
)

REM -- 2. 가상환경. 예전 실행기가 PC 의 Python 3.12 로 만든 .venv 도 쓸 수 있으면 그대로 둔다(패키지 다시 받기를 피함) --
REM 만든 Python 이 지워졌거나 앱 폴더를 옮겨 쓸 수 없게 된 .venv 는 지우고 전용 Python 으로 다시 만든다.
if exist ".venv\Scripts\python.exe" call :check_venv
if not exist ".venv\Scripts\python.exe" (
  echo Python 가상환경을 만듭니다...
  "tools\python\python.exe" -m venv .venv
  if errorlevel 1 goto :failed
)

REM -- 3. 패키지 확인과 설치. 이미 맞으면 pip 를 부르지 않는다 --
REM windows_environment.py 가 pip 출력을 이 창과 .state 폴더의 setup.log 에 함께 쓰고, pip 의 종료 코드를 그대로 돌려준다.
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
REM check_venv: .venv 의 Python 이 실행되고 3.12 64비트가 아니면 .venv 를 지운다(다음 줄에서 새로 만듦).
REM ---------------------------------------------------------------------
:check_venv
".venv\Scripts\python.exe" -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3,12) and sys.maxsize > 2**32 else 1)" >nul 2>nul
if not errorlevel 1 exit /b 0
echo 기존 .venv를 쓸 수 없어^(만든 Python이 없거나 3.12가 아님^) 전용 Python으로 다시 만듭니다...
rmdir /s /q ".venv"
exit /b 0

REM ---------------------------------------------------------------------
REM get_python: python-runtime.txt 의 windows 줄(파일이름, SHA-256, 주소)대로 받아 확인하고 tools\python 에 푼다.
REM   Windows 10 1803 이후 기본으로 있는 curl.exe·tar.exe·certutil 을 쓴다(아직 Python 이 없으므로).
REM   tools 폴더 안에서 ASCII 상대 이름만 넘긴다. 앱 경로의 한글을 이 도구들에 넘기지 않기 위해서다.
REM   같은 이름의 압축 파일을 미리 tools 에 넣어 두면(오프라인) 받지 않고 해시만 확인한다.
REM   풀기는 tools\python-new 에 한 뒤 옮긴다. 도중에 끊겨도 반쯤 풀린 tools\python 이 남지 않는다.
REM   주의: 주소의 %2B 가 다시 풀리지 않도록 주소를 쓰는 줄에서는 call 을 쓰지 않는다.
REM ---------------------------------------------------------------------
:get_python
REM python-runtime.txt 에서 windows 로 시작하는 줄의 둘째·셋째·넷째 칸을 읽는다. # 로 시작하는 줄은 건너뛴다.
set "BANGUL_PY_FILE="
set "BANGUL_PY_SHA="
set "BANGUL_PY_URL="
for /f "usebackq eol=# tokens=1-4" %%a in ("python-runtime.txt") do if /i "%%a"=="windows" (
  set "BANGUL_PY_FILE=%%b"
  set "BANGUL_PY_SHA=%%c"
  set "BANGUL_PY_URL=%%d"
)
if not defined BANGUL_PY_URL (
  echo python-runtime.txt에서 Windows용 Python 항목을 찾지 못했습니다.
  exit /b 1
)
if not exist "%SystemRoot%\System32\curl.exe" goto :no_tools
if not exist "%SystemRoot%\System32\tar.exe" goto :no_tools
if not exist "tools" mkdir "tools"
REM 여기부터 작업 폴더는 tools 다. 아래에서 끝날 때마다 popd 로 앱 폴더로 돌아간다.
pushd "tools"
REM 반입해 둔 압축 파일이 있고 해시가 맞으면 받지 않는다. 없거나 틀리면 지우고 새로 받은 뒤 다시 확인한다.
call :python_hash_ok
if errorlevel 1 (
  if exist "%BANGUL_PY_FILE%" del /q "%BANGUL_PY_FILE%"
  echo 방울자막 전용 Python 3.12를 처음 준비합니다. 인터넷 연결이 필요하며 약 22MB를 내려받습니다...
  "%SystemRoot%\System32\curl.exe" -L --fail --retry 3 --retry-delay 2 -o "%BANGUL_PY_FILE%" "%BANGUL_PY_URL%"
  REM 회사·학교망 등에서 인증서 폐기 목록 서버에 닿지 못하면 Windows curl(schannel)이 오류 35(CRYPT_E_NO_REVOCATION_CHECK)로 멈춘다.
  REM 그때만 폐기 확인을 빼고 한 번 더 받는다. 받은 파일은 아래 SHA-256 확인을 통과해야 쓰므로 변조된 파일은 쓰지 않는다.
  if errorlevel 1 (
    if exist "%BANGUL_PY_FILE%" del /q "%BANGUL_PY_FILE%"
    echo 인증서 폐기 확인 없이 한 번 더 받습니다^(받은 뒤 SHA-256으로 확인^)...
    "%SystemRoot%\System32\curl.exe" -L --fail --ssl-no-revoke --retry 3 --retry-delay 2 -o "%BANGUL_PY_FILE%" "%BANGUL_PY_URL%"
  )
  if errorlevel 1 (
    popd
    echo 전용 Python을 내려받지 못했습니다. 인터넷 연결을 확인한 뒤 다시 실행하세요.
    exit /b 1
  )
  call :python_hash_ok
  if errorlevel 1 (
    del /q "%BANGUL_PY_FILE%"
    popd
    echo 내려받은 전용 Python의 SHA-256이 맞지 않아 지웠습니다. 다시 실행하세요.
    exit /b 1
  )
)
REM 이전에 끊긴 풀기 흔적과 python.exe 가 빠진 불완전한 tools\python 을 지우고 새로 푼다.
if exist "python-new" rmdir /s /q "python-new"
if exist "python" rmdir /s /q "python"
mkdir "python-new"
"%SystemRoot%\System32\tar.exe" -xzf "%BANGUL_PY_FILE%" -C "python-new"
if errorlevel 1 goto :python_unpack_failed
if not exist "python-new\python\python.exe" goto :python_unpack_failed
move "python-new\python" "python" >nul
if errorlevel 1 goto :python_unpack_failed
rmdir "python-new"
del /q "%BANGUL_PY_FILE%"
popd
REM 풀린 Python 이 실행되고 venv·ensurepip 를 쓸 수 있는지 확인한다. 그 종료 코드가 이 서브루틴의 결과다.
"tools\python\python.exe" -c "import sys, venv, ensurepip; print('전용 Python', sys.version.split()[0], '준비 완료')"
exit /b %errorlevel%

REM python_unpack_failed: 풀기·옮기기 실패. 반쯤 풀린 폴더를 지우고 앱 폴더로 돌아가 1 을 돌려준다.
:python_unpack_failed
if exist "python-new" rmdir /s /q "python-new"
popd
echo 전용 Python 압축을 풀지 못했습니다. 디스크 여유와 백신 차단 여부를 확인한 뒤 다시 실행하세요.
exit /b 1

REM python_hash_ok: tools 안의 압축 파일이 있고 SHA-256 이 맞으면 0. certutil 의 둘째 줄이 해시다(옛 Windows 는 바이트 사이에 공백).
:python_hash_ok
if not exist "%BANGUL_PY_FILE%" exit /b 1
set "BANGUL_PY_GOT="
for /f "skip=1 delims=" %%h in ('certutil -hashfile "%BANGUL_PY_FILE%" SHA256') do if not defined BANGUL_PY_GOT set "BANGUL_PY_GOT=%%h"
if not defined BANGUL_PY_GOT exit /b 1
set "BANGUL_PY_GOT=%BANGUL_PY_GOT: =%"
if /i "%BANGUL_PY_GOT%"=="%BANGUL_PY_SHA%" exit /b 0
exit /b 1

REM no_tools: curl.exe·tar.exe 가 없는 옛 Windows(10 1803 이전) 안내
:no_tools
echo 이 Windows에는 전용 Python을 받는 데 쓰는 curl.exe 또는 tar.exe가 없습니다^(Windows 10 1803 이후 기본 포함^).
echo Windows를 업데이트한 뒤 다시 실행하세요.
exit /b 1

REM failed: 실패 안내. /auto 가 아니면 창이 바로 닫히지 않게 pause 한다.
:failed
echo.
echo 설치 또는 환경 확인에 실패했습니다. .state\setup.log를 확인하세요.
if /i not "%~1"=="/auto" pause
exit /b 1
