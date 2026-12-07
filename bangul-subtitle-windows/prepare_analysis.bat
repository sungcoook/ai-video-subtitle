@echo off
setlocal
chcp 65001 >nul
REM =====================================================================
REM prepare_analysis.bat - 요약과 목차용 CPU 모델, llama.cpp 런타임, 임베딩을 받는다.
REM 호출: start_windows.bat, download_models.bat 이 /auto 로 부른다. 직접 실행해도 된다.
REM 순서: 1. Python 정하기(부른 쪽의 BANGUL_PYTHON, 없으면 .venv, 그것도 없으면 설치)
REM       2. windows_environment.py --prepare-analysis 가 prepare_analysis.py 를 실행
REM          (기록: .state 폴더의 analysis-setup.log)
REM 인자 /auto: 부른 쪽이 이어서 진행하도록 끝에 pause 하지 않고 종료 코드만 돌려준다. 0 성공, 1 실패.
REM 받는 것: tools\llama 의 llama-server, models\text-analysis 의 Qwen3.5-4B GGUF, models\harrier 의 임베딩.
REM   지금은 목차 제목·전체 요약·문제 생성이 4B 모델 한 벌을 함께 쓴다. 아래 echo 안내 문구의 0.8B 는 예전 구성이다.
REM =====================================================================
set "PYTHONIOENCODING=utf-8"
set "PYTHONUNBUFFERED=1"
cd /d "%~dp0"
if not exist ".state" mkdir ".state"
REM -- 1. Python 정하기. start_windows.bat 이 정한 BANGUL_PYTHON 을 먼저 쓴다 --
set "BANGUL_ANALYSIS_PYTHON=%BANGUL_PYTHON%"
if not defined BANGUL_ANALYSIS_PYTHON if exist ".venv\Scripts\python.exe" set "BANGUL_ANALYSIS_PYTHON=%CD%\.venv\Scripts\python.exe"
if not defined BANGUL_ANALYSIS_PYTHON (
  call setup_windows.bat /auto
  if errorlevel 1 exit /b 1
  set "BANGUL_ANALYSIS_PYTHON=%CD%\.venv\Scripts\python.exe"
)
REM -- 2. 모델 받기와 검증 --
REM windows_environment.py 를 거치는 것은 출력을 이 창과 analysis-setup.log 에 함께 쓰고 종료 코드를 지키기 위해서다.
echo 목차 제목 0.8B·전체 요약 4B·임베딩 CPU 모델을 준비합니다. 최초 준비에는 인터넷과 모델·다운로드 캐시를 위한 약 8GB의 여유 공간이 필요합니다.
"%BANGUL_ANALYSIS_PYTHON%" -u -B windows_environment.py --prepare-analysis
if errorlevel 1 (
  echo 요약 모델 준비에 실패했습니다. 인터넷과 디스크 여유 공간을 확인해주세요.
  if /i not "%~1"=="/auto" pause
  exit /b 1
)
echo 요약·목차 모델 준비가 완료됐습니다.
if /i not "%~1"=="/auto" pause
exit /b 0
