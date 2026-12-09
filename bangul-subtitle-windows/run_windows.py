"""
run_windows.py - 방울자막 Windows 실행기. 서버 프로세스를 띄우고 Chrome 으로 화면을 연다.

전체 흐름에서의 위치:
  방울자막 실행.bat → start_windows.bat(환경·모델 확인) → `python run_windows.py`(이 파일, 실행기)
    → 자식 프로세스 `python run_windows.py --serve PORT`(uvicorn + backend.app.main.create_app)
    → Chrome 이 http://127.0.0.1:PORT/ 를 연다.

실행기의 순서(main):
  1. configure_environment: .state·workspace 폴더, 용어 사전 시드, 오프라인 환경 변수, 모델 경로.
  2. launcher_lock: .state/launcher.lock 을 잡는다. 압축을 푼 폴더 하나에 실행기는 하나만 돈다.
     못 잡으면 다른 실행기가 서버를 띄우는 중이거나 띄워 둔 서버가 돌고 있다. 최대 30초 기다렸다가 그 서버를
     Chrome 으로 연다. 그 서버가 낡았으면(3번) 종료시키고, 그 실행기가 잠금을 놓으면 잡아서 새로 띄운다.
  3. 이미 떠 있는 방울자막(8000~8020 중 /api/config 가 응답하는 포트)이 있으면 그 주소를 연다. 빈 포트는 묻지 않는다.
     단 이 폴더의 서버(server.json 의 포트)인데 코드 지문(code_version)이 디스크와 다르면(업데이트 뒤 다시 실행)
     처리 중이 아닐 때 그 서버를 종료하고 새로 띄운다(replace_stale_app). 처리 중이면 그대로 열고 안내만 남긴다.
  4. 없으면 8000~8020 중 비어 있는 첫 포트로 자식 서버를 띄운다(서버 기록: .state/server.log).
  5. .state/server.json 에 {실행기 pid, 서버 pid, 포트}를 쓴다.
  6. /api/config 가 응답할 때까지 최대 120초 기다린 뒤 Chrome 을 연다.
     Chrome 은 전용 프로필 .state/chrome-profile 로 열어 사용자의 평소 Chrome 설정과 섞이지 않게 한다.
  7. 서버가 끝날 때까지 기다린다. Ctrl+C 나 화면의 서버 종료로 끝나면 stop_server 가 서버를
     정상 종료(CTRL_BREAK → 15초 → terminate → 5초 → kill)시키고, 내가 쓴 server.json 만 지운다.
  서버 프로세스는 시작할 때 자기를 Job Object 에 넣는다(kill_children_with_server). 서버가 어떻게 끝나든
  llama-server·FFmpeg·파형 디코딩 같은 자식이 함께 끝난다. POSIX(Rocky)는 stop_server 가 끝으로 서버의
  프로세스 그룹 전체를 SIGKILL 한다.

왜 따로 있는가:
  bat 파일만으로는 포트 선택·중복 실행 방지·서버 준비 대기·정상 종료(lifespan 정리)를 안전하게 다룰 수 없다.
  이 파일이 없으면 uvicorn 을 직접 띄워야 하고, 창을 닫을 때 llama-server 같은 자식이 남거나 두 번째 실행이
  같은 DB 를 쓰는 서버를 하나 더 띄운다.

이 파일을 부르는 곳:
  start_windows.bat·start_linux.sh(마지막 단계, 인자 없음 → main), 자기 자신(start_server 가 `--serve PORT` 로),
  tests/integration_real.cjs(`--serve PORT` 로 실제 서버를 띄움), tests/test_launcher_*·test_stale_server·
  test_server_shutdown·test_cpu_configuration·test_prepare_gpu(함수를 import 하거나 소스를 읽어 확인).
  주의: tests/test_prepare_gpu.py 가 이 파일 소스에 'compute_device.detect()' 문자열이 있는지 검사한다.

의존: 표준 라이브러리, 실행기에서 backend.app.code_version(stale_app, 코드 지문 비교),
      (자식에서만) uvicorn·backend.app.main·backend.app.compute_device
"""

from __future__ import annotations

# 표준 라이브러리만 쓴다. 실행기는 무거운 패키지(torch 등)를 불러오지 않아야 바로 뜬다.
import csv                      # 용어 사전 시드 CSV 형식 확인
import io                       # 바이트 → 문자열 스트림(csv.reader 입력)
import json                     # server.json 기록, /api/config 응답 해석
import os                       # 환경 변수, pid, OS 판별
import signal                   # 서버 정상 종료 신호(CTRL_BREAK·SIGTERM·SIGKILL)
import shutil                   # PATH 에서 Chrome 찾기
import socket                   # 포트가 비었는지 bind 로 확인
import subprocess               # 자식 서버·Chrome 프로세스 실행
import sys                      # 현재 Python 경로(자식 서버를 같은 인터프리터로 띄움)
import time                     # 대기·제한 시간·로그 시각
import urllib.error             # 서버 응답 실패 처리
import urllib.request           # 이 PC 서버의 /api/config·/api/history·/api/server/shutdown 호출
from contextlib import contextmanager   # launcher_lock 을 with 문으로 쓰기 위해
from pathlib import Path                # 경로 다루기


# 모든 경로는 이 파일이 있는 앱 폴더(bangul-subtitle-windows) 기준이다. 압축을 푼 폴더마다 상태가 따로 있다.
ROOT = Path(__file__).resolve().parent
STATE = ROOT / ".state"                     # 실행기 잠금·로그·server.json·Chrome 전용 프로필(Git 제외)
WORKSPACE = ROOT / "workspace"              # 앱 데이터(SQLite·업로드·결과). SUBTITLE_WORKSPACE_ROOT 로 앱에 알린다
LOG_PATH = STATE / "launcher.log"           # 실행기 자신의 기록(write_log)
SERVER_LOG_PATH = STATE / "server.log"      # 자식 서버(uvicorn·앱)의 표준 출력·오류
LOG_MAX_BYTES = 8 * 1024 * 1024             # 실행기·서버 로그 하나의 상한(경험적 값). 넘으면 서버를 띄울 때 .1 로 돌린다
SERVER_INFO_PATH = STATE / "server.json"   # 이 폴더 서버의 {실행기 pid, 서버 pid, 포트}. stale_app 이 '이 폴더 서버'를 가린다
HOST = "127.0.0.1"                         # 이 PC 안에서만 접속한다
PORTS = range(8000, 8021)                   # 8000~8020 중 첫 빈 포트를 쓴다
STARTUP_TIMEOUT = 120                       # 서버가 /api/config 에 응답할 때까지 기다리는 초
OTHER_LAUNCHER_TIMEOUT = 30                 # 다른 실행기가 띄우는 서버를 기다리는 초
REPLACE_TIMEOUT = 45                        # 낡은 서버가 끝나고 그 실행기가 잠금을 놓기까지(stop_server 최대 20초 + 여유)
DICTIONARY_SEED_MAX_BYTES = 1024 * 1024     # term_dictionary 의 1MiB 제한과 같다


# ---------------------------------------------------------------------------
# 환경 준비
# ---------------------------------------------------------------------------

def write_log(message: str) -> None:
    """CMD 창에 보여 주고 .state/launcher.log 에 시각과 함께 남긴다.

    호출: 이 파일의 거의 모든 단계(용어 사전 준비, Chrome 열기, 서버 교체·종료 안내, main 의 오류 기록)
    주의: STATE 폴더가 있어야 한다(configure_environment 가 먼저 만든다). 쓰기 실패 OSError 는 잡지 않는다.
    """
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{stamp}] {message}"
    print(message, flush=True)
    with LOG_PATH.open("a", encoding="utf-8") as log:
        log.write(line + "\n")


def rotate_log(path: Path) -> None:
    """로그가 LOG_MAX_BYTES 를 넘으면 <이름>.1 로 돌린다(이전 .1 은 덮어쓴다). 실패는 무시한다(로그 때문에 실행을 막지 않는다).

    호출: start_server(새 서버를 띄우기 직전, launcher.log·server.log 둘 다). 파일이 없으면 stat 이 OSError 라 그냥 넘어간다.
    """
    try:
        if path.stat().st_size > LOG_MAX_BYTES:
            path.replace(path.with_name(path.name + ".1"))
    except OSError:
        pass


def _valid_dictionary_seed(raw: bytes) -> bool:
    """시드 CSV 가 'incorrect,correct' 머리 행과 2열 행으로만 되어 있는지(자세한 검증은 앱이 한다).

    호출: prepare_term_dictionary(후보 파일마다)
    입력: raw - 후보 파일의 바이트 전체. 출력: 시드로 써도 되면 True.
    왜: 깨진 시드를 복사하면 앱(term_dictionary)이 사전을 읽지 못해 용어 교정이 꺼지므로, 복사 전에 걸러 다음 후보로 넘어간다.
    """
    if not raw or len(raw) > DICTIONARY_SEED_MAX_BYTES:
        return False
    try:
        # utf-8-sig: 엑셀이 붙이는 BOM 을 떼고 읽는다. strict=True: 따옴표가 어긋난 줄을 csv.Error 로 잡는다.
        reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        if next(reader, None) != ["incorrect", "correct"]:
            return False
        return all(not row or len(row) == 2 for row in reader)
    except (csv.Error, UnicodeError):
        return False


def prepare_term_dictionary() -> Path:
    """설치본마다 쓰는 용어 사전 workspace/dictionaries/korean_terms.csv 를 처음 한 번만 만든다.

    순서: 이미 있으면 그대로(사용자 데이터는 덮어쓰지 않음) → backend/dictionaries 의
          korean_terms.csv, korean_terms.example.csv 중 올바른 첫 파일을 복사 → 둘 다 없으면 머리 행만.
    출력: 사전 경로. configure_environment 가 SUBTITLE_TERM_DICTIONARY 로 앱에 알려 준다.
    왜: backend/dictionaries/korean_terms.csv 는 Git 에서 제외된 개발자용 파일이고, 앱이 쓰는 사전은 workspace 쪽에
        두어 git pull 이 사용자가 고친 사전을 덮어쓰지 않게 한다.
    부수효과: workspace/dictionaries 폴더와 사전 파일을 만든다. 만들지 못하면 RuntimeError(main 이 잡아 실행 오류로 기록).
    """
    dictionary = WORKSPACE / "dictionaries" / "korean_terms.csv"
    dictionary.parent.mkdir(parents=True, exist_ok=True)
    if dictionary.exists():
        return dictionary

    candidates = (
        ROOT / "backend" / "dictionaries" / "korean_terms.csv",
        ROOT / "backend" / "dictionaries" / "korean_terms.example.csv",
    )
    seed = None
    for candidate in candidates:
        try:
            raw = candidate.read_bytes()
        except OSError:
            continue
        if _valid_dictionary_seed(raw):
            seed = raw
            break
    if seed is None:
        seed = b"incorrect,correct\r\n"

    try:
        # "xb": 없을 때만 만든다. 위 exists 확인 뒤 다른 실행기가 먼저 만들었어도 덮어쓰지 않는다.
        with dictionary.open("xb") as destination:
            destination.write(seed)
    except FileExistsError:
        pass
    except OSError as exc:
        write_log(f"용어 사전 초기화에 실패했습니다 ({exc}): {dictionary}")
        raise RuntimeError(f"용어 사전을 준비할 수 없습니다: {dictionary}") from exc
    write_log(f"용어 사전을 준비했습니다: {dictionary}")
    return dictionary


def configure_environment() -> None:
    """자식 서버가 물려받을 환경 변수를 정한다.

    - 작업 폴더·용어 사전 경로, 허용 Host(이 PC 주소만)
    - HF_HUB_OFFLINE 등: 실행 중에는 인터넷에서 모델을 받지 않는다(설치 단계에서만 받는다).
    - SUBTITLE_MODEL_COHERE/TURBO: 사용자가 정하지 않았으면 models/<이름> 폴더(config.ACTIVE_MODELS 와 같은 목록)
    - SUBTITLE_CPU_THREADS: 사용자가 정하지 않았으면 CPU 논리 코어 수
    호출: main(잠금보다 먼저, 한 번). 바꾼 os.environ 은 start_server 가 복사해 자식 서버에 넘긴다.
    읽는 쪽: backend.app.config.Settings(SUBTITLE_*), huggingface_hub·transformers(HF_*·TRANSFORMERS_OFFLINE).
    부수효과: .state·workspace 폴더 생성, 용어 사전 파일 생성(prepare_term_dictionary).
    """
    STATE.mkdir(parents=True, exist_ok=True)
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    os.environ["SUBTITLE_WORKSPACE_ROOT"] = str(WORKSPACE)
    os.environ["SUBTITLE_TERM_DICTIONARY"] = str(prepare_term_dictionary())
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    # 기본은 이 PC 주소만. nginx 같은 역방향 프록시 뒤에 둘 때 운영자가 준 값은 덮어쓰지 않는다
    os.environ.setdefault("SUBTITLE_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]")
    for model in ("cohere", "turbo"):
        env_name = "SUBTITLE_MODEL_" + model.upper()
        # 모델 없음 오류가 이 변수를 확인하라고 안내하므로 사용자 값을 덮어쓰지 않는다
        os.environ.setdefault(env_name, str(ROOT / "models" / model))
    os.environ.setdefault(
        "SUBTITLE_CPU_THREADS", str(os.cpu_count() or 1)
    )


# ---------------------------------------------------------------------------
# 실행기 잠금과 포트 선택
# ---------------------------------------------------------------------------

@contextmanager
def launcher_lock():
    """앱 폴더 하나에 실행기 하나만. 잠금을 잡았으면 True, 다른 실행기가 잡고 있으면 False 를 내준다.

    .state/launcher.lock 의 첫 1바이트를 OS 잠금(Windows msvcrt, 그 밖 fcntl)으로 잡는다.
    프로세스가 비정상 종료돼도 OS 가 잠금을 풀어 준다.
    호출: main 의 반복문(`with launcher_lock() as acquired`). 기다리지 않고(LK_NBLCK·LOCK_NB) 바로 결과를 낸다.
    주의: 잠금은 with 블록 안에서만 유지된다. run_locked 가 서버를 끝까지 지키는 동안 잠금도 계속 잡혀 있다.
    """
    lock_path = STATE / "launcher.lock"
    # "a+b": 파일이 없으면 만들고, 있으면 내용을 지우지 않고 연다.
    with lock_path.open("a+b") as lock_file:
        lock_file.seek(0, os.SEEK_END)
        # msvcrt.locking 은 실제 바이트 범위를 잠그므로 빈 파일이면 1바이트를 먼저 써 둔다.
        if lock_file.tell() == 0:
            lock_file.write(b"0")
            lock_file.flush()
        lock_file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            lock_file.seek(0)
            if os.name == "nt":
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def app_json(port: int, path: str, timeout: float = 0.8, headers: dict | None = None,
             method: str = "GET") -> object | None:
    """port 의 path 에 요청해 200·202 JSON 이면 그 값, 아니면 None. 시스템 프록시를 거치지 않는다(ProxyHandler({})).

    호출: app_config(/api/config), app_busy(/api/history), replace_stale_app(POST /api/server/shutdown, 202 응답)
    입력: port - 8000~8020 포트, path - '/api/...', timeout - 초, headers - 추가 헤더(작업 토큰), method - HTTP 방법
    왜 프록시를 끄나: 회사 PC 의 시스템 프록시가 127.0.0.1 요청까지 가로채면 떠 있는 서버를 못 찾는다.
    실패: 연결 거부·시간 초과·JSON 아님·그 밖 상태 코드는 모두 None(예외를 올리지 않는다).
    """
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(f"http://{HOST}:{port}{path}", headers=headers or {}, method=method)
    try:
        with opener.open(request, timeout=timeout) as response:
            if response.status in (200, 202):
                return json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError, urllib.error.URLError):
        pass
    return None


def app_config(port: int, timeout: float = 0.8) -> dict | None:
    """port 의 /api/config 가 방울자막 응답(capabilities·models 포함)이면 그 dict, 아니면 None.

    같은 포트의 다른 프로그램과 구별하려고 내용을 본다.
    호출: find_running_app, wait_until_ready(준비 확인), replace_stale_app(종료 확인)
    출력 dict 에서 쓰는 키: code_version(stale_app), busy(app_busy), token(replace_stale_app 의 종료 요청).
    """
    value = app_json(port, "/api/config", timeout)
    if isinstance(value, dict) and "capabilities" in value and "models" in value:
        return value
    return None


def port_free(port: int) -> bool:
    """지금 port 에 bind 할 수 있는가(듣고 있는 프로그램이 없는가).

    호출: find_running_app(빈 포트 건너뛰기), find_port, replace_stale_app(예전 서버가 포트를 놓았는지)
    주의: 확인 뒤 소켓을 바로 닫으므로, 자식 서버가 bind 하기 전에 다른 프로그램이 먼저 잡을 수 있다(그러면 서버 시작 실패).
    """
    with socket.socket() as sock:
        try:
            sock.bind((HOST, port))
            return True
        except OSError:
            return False


def find_running_app() -> tuple[int, dict] | None:
    """8000~8020 에서 이미 떠 있는 방울자막의 (포트, 설정)을 찾는다.

    빈 포트는 묻지 않는다. Windows 는 듣는 쪽이 없는 포트 연결을 약 2초 기다려 0.8초 제한을 다 쓰므로,
    예전에는 서버가 없을 때 21개 포트를 묻는 데만 약 17초가 걸렸다.
    호출: run_locked(잠금을 잡은 뒤), wait_for_existing_app·main(잠금을 못 잡았을 때)
    출력: 가장 낮은 포트의 방울자막 (포트, /api/config dict). 다른 폴더의 방울자막도 찾는다(포트를 가리지 않음).
    """
    for port in PORTS:
        if port_free(port):
            continue
        config = app_config(port)
        if config is not None:
            return port, config
    return None


def find_port() -> int:
    """8000~8020 중 지금 bind 할 수 있는 첫 포트. 호출: run_locked. 모두 막혔으면 RuntimeError(main 이 기록)."""
    for port in PORTS:
        if port_free(port):
            return port
    raise RuntimeError("8000~8020 포트를 사용할 수 없습니다. 다른 프로그램을 종료한 뒤 다시 실행하세요.")


# ---------------------------------------------------------------------------
# Chrome
# ---------------------------------------------------------------------------

def chrome_path() -> str | None:
    """Chrome 실행 파일 경로. 순서: BANGUL_CHROME_BIN → Program Files·LocalAppData → PATH → 레지스트리 App Paths.

    호출: open_chrome. 출력: 실제로 있는 첫 후보의 경로 문자열, 없으면 None.
    왜 여러 곳: 사용자별 설치(LocalAppData)·32비트 설치·회사 배포본마다 위치가 달라 한 곳만 보면 못 찾는다.
    """
    override = os.environ.get("BANGUL_CHROME_BIN")
    candidates = [override] if override else []
    for base in (
        os.environ.get("PROGRAMFILES"),
        os.environ.get("PROGRAMFILES(X86)"),
        os.environ.get("LOCALAPPDATA"),
    ):
        if base:
            candidates.append(
                str(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe")
            )
    candidates.extend(
        shutil.which(name)
        for name in (
            "chrome.exe",
            "chrome",
            # Linux(Rocky): google-chrome RPM, EPEL chromium-browser
            "google-chrome",
            "google-chrome-stable",
            "chromium-browser",
            "chromium",
        )
    )

    if os.name == "nt":
        # 레지스트리 App Paths: 설치 프로그램이 chrome.exe 의 실제 경로를 기록하는 곳. 64·32비트 보기를 모두 본다.
        try:
            import winreg

            for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
                    try:
                        with winreg.OpenKey(
                            hive,
                            r"Software\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe",
                            0,
                            winreg.KEY_READ | view,
                        ) as key:
                            candidates.append(winreg.QueryValue(key, None))
                    except OSError:
                        continue
        except ImportError:
            pass

    for candidate in candidates:
        # shutil.which 가 못 찾은 이름은 None 이다. 레지스트리 값은 따옴표로 감싸여 있을 수 있다.
        if candidate:
            path = Path(candidate.strip('"')).expanduser()
            if path.is_file():
                return str(path)
    return None


def open_chrome(url: str) -> bool:
    """전용 프로필(.state/chrome-profile)로 새 Chrome 창을 연다. 실패하면 주소를 로그로 안내하고 False.

    호출: run_locked(새 서버 준비 뒤), use_existing_app(이미 떠 있는 서버)
    입력: url - 'http://127.0.0.1:PORT/'. 출력: Chrome 프로세스를 띄웠으면 True(창이 실제로 떴는지는 모른다).
    주의: Chrome 을 기다리지 않는다. Chrome 을 닫아도 서버는 계속 돈다(끄려면 화면의 서버 종료나 Ctrl+C).
    """
    chrome = chrome_path()
    if not chrome:
        write_log("Chrome을 찾지 못했습니다. Chrome 설치를 확인한 뒤 주소를 직접 여세요: " + url)
        return False
    profile = STATE / "chrome-profile"
    profile.mkdir(parents=True, exist_ok=True)
    try:
        # CREATE_NO_WINDOW: Windows 에서 Chrome 실행에 따로 콘솔 창이 생기지 않게 한다(다른 OS 는 0)
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(
            [
                chrome,
                # --no-first-run: 전용 프로필이라 처음마다 뜨는 환영 화면을 건너뛴다
                "--new-window",
                "--no-first-run",
                f"--user-data-dir={profile}",
                url,
            ],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            # POSIX: 터미널의 Ctrl+C 가 브라우저까지 닫지 않도록 세션을 분리한다
            start_new_session=os.name != "nt",
        )
    except OSError as exc:
        write_log(f"Chrome 실행에 실패했습니다 ({exc}). 브라우저에서 주소를 여세요: {url}")
        return False
    write_log(f"Chrome에서 방울자막을 엽니다: {url}")
    return True


# ---------------------------------------------------------------------------
# 서버 프로세스
# ---------------------------------------------------------------------------

def write_server_info(port: int, server_pid: int) -> None:
    """.state/server.json 에 {실행기 pid, 서버 pid, 포트}를 임시 파일 → 바꿔치기로 쓴다.

    호출: run_locked(서버를 띄운 직후). 읽는 쪽: own_server_port(stale_app), remove_own_server_info.
    왜 바꿔치기: 다른 실행기가 읽는 도중에 반쯤 쓴 JSON 을 보지 않게 한다.
    """
    temporary = SERVER_INFO_PATH.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(
            {"pid": os.getpid(), "server_pid": server_pid, "port": port},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    temporary.replace(SERVER_INFO_PATH)


def remove_own_server_info() -> None:
    """server.json 이 이 실행기가 쓴 것일 때만 지운다(다른 실행기의 기록은 남긴다). 호출: run_locked 의 finally."""
    try:
        info = json.loads(SERVER_INFO_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if info.get("pid") == os.getpid():
        SERVER_INFO_PATH.unlink(missing_ok=True)


def start_server(port: int) -> subprocess.Popen:
    """자식 프로세스 `run_windows.py --serve PORT` 를 새 프로세스 그룹으로 띄운다. 출력은 server.log.

    호출: run_locked. 입력: port - find_port 가 고른 빈 포트. 출력: 자식 Popen(기다리지 않고 바로 돌려준다).
    환경: configure_environment 가 정한 os.environ 을 그대로 물려준다.
    """
    env = os.environ.copy()
    for path in (LOG_PATH, SERVER_LOG_PATH):
        rotate_log(path)
    log = SERVER_LOG_PATH.open("ab")
    try:
        server = subprocess.Popen(
            [
                sys.executable,
                # -B: .pyc 를 쓰지 않는다(앱 폴더에 __pycache__ 를 남기지 않음)
                "-B",
                str(Path(__file__).resolve()),
                "--serve",
                str(port),
            ],
            cwd=ROOT,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
            # POSIX 판 별도 프로세스 그룹: Ctrl+C 는 실행기만 받고, 실행기가 SIGTERM 을 한 번만 보낸다.
            # 신호가 두 번 가면 Uvicorn 이 강제 종료해 lifespan 정리를 건너뛴다.
            start_new_session=os.name != "nt",
        )
    finally:
        # 자식이 파일 핸들을 물려받았으므로 실행기 쪽 핸들은 바로 닫아도 기록은 계속된다.
        log.close()
    return server


def stop_server(server: subprocess.Popen) -> None:
    """서버를 정상 종료시킨다: CTRL_BREAK(Windows) 또는 terminate → 15초 → terminate → 5초 → kill.

    POSIX 는 끝으로 서버의 프로세스 그룹 전체를 SIGKILL 한다(서버가 이미 죽었어도).
    호출: run_locked 의 finally(정상 종료·Ctrl+C·오류 모두). 이미 끝난 서버면 기다리는 단계는 건너뛴다.
    최대 대기: 15초 + 5초 = 20초(REPLACE_TIMEOUT 이 이 값에 여유를 더한 것).
    """
    if server.poll() is None:
        _stop_running_server(server)
    if os.name != "nt":
        # Windows 의 Job Object 대신. 서버가 OOM·kill 로 lifespan 정리 없이 끝나면 llama-server(약 3GB)·FFmpeg 가
        # 남아 다음 실행이 또 띄웠다. 서버는 새 세션으로 떠서(start_server) 자식이 모두 이 그룹에 있다.
        try:
            os.killpg(server.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass   # 그룹에 남은 프로세스가 없다


def _stop_running_server(server: subprocess.Popen) -> None:
    """아직 도는 서버에 종료 신호를 보내고 단계적으로 기다린다. 호출: stop_server.

    순서: CTRL_BREAK(Windows, 실패하면 terminate) 또는 SIGTERM → 15초 → terminate → 5초 → kill.
    15초는 Uvicorn 의 timeout_graceful_shutdown(5초, serve) 뒤 lifespan 정리(Worker·llama-server 종료)에 주는 시간이다.
    """
    if os.name == "nt":
        try:
            # 자식은 별도 프로세스 그룹이라 실행기의 Ctrl+C 가 닿지 않는다. 그래서 Uvicorn 이
            # lifespan 정리를 끝내기 전에 끊기지 않도록, CTRL_BREAK 를 따로 보내 정상 종료시킨다.
            server.send_signal(signal.CTRL_BREAK_EVENT)
        except OSError:
            server.terminate()
    else:
        server.terminate()
    try:
        server.wait(timeout=15)
    except subprocess.TimeoutExpired:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()


def wait_until_ready(server: subprocess.Popen, port: int) -> None:
    """서버가 /api/config 에 응답할 때까지 0.25초 간격으로 기다린다. 먼저 죽거나 시간이 지나면 RuntimeError.

    호출: run_locked. 제한: STARTUP_TIMEOUT(120초). 서버 시작은 DB 열기·Worker 준비까지라 보통 몇 초다.
    주의: RuntimeError 를 내면 run_locked 의 finally 가 서버를 끄고, main 이 오류를 기록해 1 을 돌려준다.
    """
    deadline = time.monotonic() + STARTUP_TIMEOUT
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError(
                f"서버 시작에 실패했습니다 (종료 코드 {server.returncode}). "
                f"{SERVER_LOG_PATH}를 확인하세요."
            )
        if app_config(port):
            return
        time.sleep(0.25)
    raise RuntimeError(f"서버 준비 시간이 초과됐습니다. {SERVER_LOG_PATH}를 확인하세요.")


# ---------------------------------------------------------------------------
# 실행 순서
# ---------------------------------------------------------------------------

def own_server_port() -> int | None:
    """이 폴더의 실행기가 띄운 서버의 포트(.state/server.json). 없으면 None.

    호출: stale_app. 파일이 없거나 JSON 이 깨졌거나 dict 가 아니면(AttributeError) None.
    """
    try:
        return json.loads(SERVER_INFO_PATH.read_text(encoding="utf-8")).get("port")
    except (OSError, ValueError, AttributeError):
        return None


def stale_app(port: int, config: dict) -> bool:
    """이 폴더의 서버인데 실행 중인 코드가 디스크와 다른가(지문이 없는 2026-11-13 이전 서버 포함).

    다른 폴더의 서버는 낡았다고 보지 않는다(그 폴더의 작업을 끄지 않는다).
    호출: replace_stale_app, main(교체 대기 중 새로 뜬 서버 확인)
    비교 기준: backend.app.code_version.code_version() — backend/app 아래 .py 파일만으로 만든 지문이다.
              frontend 파일만 바뀐 업데이트는 낡았다고 보지 않는다.
    실패: 디스크 지문을 계산하지 못하면(OSError) False(그대로 연다).
    """
    # 실행기에서 이 함수가 처음 불릴 때만 backend 패키지를 불러온다(code_version 은 표준 라이브러리만 쓴다).
    from backend.app.code_version import code_version

    if own_server_port() != port:
        return False
    try:
        return config.get("code_version") != code_version()
    except OSError:
        return False


def app_busy(port: int, config: dict) -> bool:
    """처리·생성·다운로드가 진행·대기 중인가. 알 수 없으면 True(끄지 않는다).

    호출: replace_stale_app. 입력: config - 그 서버의 /api/config 응답(busy 는 main.py 의 /api/config 가 낸다).
    """
    if "busy" in config:
        return bool(config["busy"])
    # busy 를 내지 않는 예전 서버: 작업 기록에서 지울 수 없는(진행·대기 중) 묶음이 있으면 처리 중이다.
    history = app_json(port, "/api/history", timeout=10)
    if not isinstance(history, dict) or not isinstance(history.get("items"), list):
        return True
    return any(not item.get("can_delete", False) for item in history["items"])


def replace_stale_app(port: int, config: dict) -> bool:
    """낡은 서버가 한가하면 화면의 서버 종료와 같은 요청으로 끄고, 응답이 멈출 때까지 기다린다.

    출력: 껐으면 True(호출자가 새로 띄운다). 낡지 않았거나, 처리 중이거나, 끄지 못했으면 False(그대로 연다).
    왜: 서버를 켠 채 git pull 하고 다시 실행하면 화면 파일만 새것이 되어, 새 화면이 예전 서버와 엇갈렸다
        (실시간 미리보기 칸만 생기고 커서만 깜빡임, 2026-11-13).
    호출: run_locked(잠금을 잡은 실행기), main(잠금을 못 잡은 실행기)
    부수효과: 낡은 서버에 POST /api/server/shutdown 을 보낸다(작업 토큰 X-Workspace-Token 은 /api/config 응답의 token).
              그 서버의 실행기는 서버가 끝나면 잠금을 놓고 server.json 을 지운다.
    """
    if not stale_app(port, config):
        return False
    if app_busy(port, config):
        write_log("업데이트된 코드가 있지만 처리 중이라 실행 중인 서버를 그대로 엽니다. "
                  "처리가 끝난 뒤 화면의 '서버 종료' 후 다시 실행하면 새 버전이 적용됩니다.")
        return False
    write_log("업데이트된 코드가 있어 실행 중인 예전 서버를 종료하고 새로 시작합니다...")
    stopping = app_json(port, "/api/server/shutdown", timeout=10, method="POST",
                        headers={"X-Workspace-Token": str(config.get("token", ""))})
    if not stopping:
        write_log("예전 서버를 종료하지 못해 그대로 엽니다. 화면의 '서버 종료' 후 다시 실행해주세요.")
        return False
    deadline = time.monotonic() + REPLACE_TIMEOUT
    # 포트가 비었거나 더는 방울자막으로 응답하지 않으면 끝난 것으로 본다.
    while time.monotonic() < deadline:
        if port_free(port) or app_config(port) is None:
            return True
        time.sleep(0.5)
    write_log("예전 서버가 제때 종료되지 않아 그대로 엽니다.")
    return False


def use_existing_app(port: int) -> int:
    """이미 떠 있는 서버를 Chrome 으로 열고 0(정상)을 돌려준다. 서버는 그 서버의 실행기가 계속 지킨다.

    호출: run_locked, main. 이 실행기는 바로 끝나므로 start_windows.bat 창도 닫힌다.
    """
    url = f"http://{HOST}:{port}/"
    write_log(f"방울자막 서버가 이미 실행 중입니다: {url}")
    open_chrome(url)
    return 0


def run_locked() -> int:
    """잠금을 잡은 실행기의 본체: 기존 서버 재사용 또는 새 서버 → 준비 대기 → Chrome → 종료 대기.

    호출: main(launcher_lock 을 잡았을 때). 출력: 종료 코드(0 정상·Ctrl+C). 서버가 0 이 아닌 코드로 끝나면 RuntimeError.
    주의: 서버가 도는 동안 이 함수는 0.5초마다 상태만 확인하며 돌아오지 않는다. 어떻게 끝나든 finally 가
          서버를 끄고(stop_server) 이 실행기가 쓴 server.json 을 지운다.
    """
    # 다른 폴더의 서버이거나, 이 폴더 서버지만 최신이거나 처리 중이면 그 서버를 연다.
    existing = find_running_app()
    if existing and not replace_stale_app(*existing):
        return use_existing_app(existing[0])

    port = find_port()
    url = f"http://{HOST}:{port}/"
    server = start_server(port)
    try:
        write_server_info(port, server.pid)
        write_log("방울자막 서버가 시작될 때까지 기다립니다...")
        wait_until_ready(server, port)
        write_log(f"서버 준비 완료: {url}")
        open_chrome(url)
        write_log(f"종료하려면 이 창에서 Ctrl+C를 누르세요. 서버 로그: {SERVER_LOG_PATH}")
        while server.poll() is None:
            time.sleep(0.5)
        if server.returncode == 0:
            write_log("방울자막 서버가 정상 종료되었습니다.")
            return 0
        raise RuntimeError(
            f"서버가 종료됐습니다 (종료 코드 {server.returncode}). {SERVER_LOG_PATH}를 확인하세요."
        )
    except KeyboardInterrupt:
        write_log("서버를 종료합니다...")
        return 0
    finally:
        stop_server(server)
        remove_own_server_info()


def wait_for_existing_app(timeout: float = OTHER_LAUNCHER_TIMEOUT) -> tuple[int, dict] | None:
    """잠금을 못 잡은 실행기: 다른 실행기가 띄우는 서버가 응답할 때까지 기다린다.

    호출: main. 입력: timeout - 초(기본 OTHER_LAUNCHER_TIMEOUT 30초). 출력: (포트, 설정) 또는 시간이 지나면 None.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app = find_running_app()
        if app:
            return app
        time.sleep(0.5)
    return None


def _interrupt_once(signum, frame) -> None:
    """SIGTERM·SIGHUP 을 Ctrl+C 처럼 처리한다. 같은 신호가 또 와도 정리를 끊지 않게 무시로 바꾼다.

    호출: 신호 처리기(main 이 POSIX 에서만 등록). KeyboardInterrupt 는 run_locked 가 잡아 서버를 정상 종료한다.
    """
    signal.signal(signum, signal.SIG_IGN)
    raise KeyboardInterrupt


def main() -> int:
    """실행기 진입점. 오류는 launcher.log 에 남기고 1을 돌려준다(start_windows.bat 이 안내 후 pause).

    호출: `python run_windows.py`(start_windows.bat·start_linux.sh). 순서는 모듈 머리 설명의 1~7.
    반복문의 두 상태:
      replaced_until 이 None  - 잠금을 못 잡았다. 다른 실행기의 서버를 기다렸다가 열거나, 낡았으면 끈다.
      replaced_until 이 시각   - 낡은 서버를 껐다. 그 실행기가 잠금을 놓을 때까지(REPLACE_TIMEOUT) 다시 잠금을 시도한다.
    """
    if os.name != "nt":
        # 터미널을 닫거나 kill 해도 Ctrl+C 와 같이 분리된 서버를 정상 종료한다
        for name in ("SIGTERM", "SIGHUP"):
            signal.signal(getattr(signal, name), _interrupt_once)
    configure_environment()
    try:
        replaced_until = None
        while True:
            with launcher_lock() as acquired:
                if acquired:
                    return run_locked()
            if replaced_until is None:
                existing = wait_for_existing_app()
                if not existing:
                    raise RuntimeError(
                        "다른 실행 창이 방울자막을 시작 중이지만 서버가 준비되지 않았습니다. "
                        f"잠시 후 다시 실행하고 {LOG_PATH}를 확인하세요."
                    )
                if not replace_stale_app(*existing):
                    return use_existing_app(existing[0])
                replaced_until = time.monotonic() + REPLACE_TIMEOUT
                continue
            # 낡은 서버를 껐다: 그 실행기가 정리를 마치고 잠금을 놓기를 기다린다.
            # 그사이 다른 실행기가 새 서버를 먼저 띄웠으면 그것을 연다.
            fresh = find_running_app()
            if fresh and not stale_app(*fresh):
                return use_existing_app(fresh[0])
            if time.monotonic() > replaced_until:
                raise RuntimeError(f"예전 서버의 실행 창이 끝나지 않았습니다. 그 창을 닫고 다시 실행하세요. {LOG_PATH}")
            time.sleep(0.5)
    except Exception as exc:
        write_log(f"실행 오류: {exc}")
        write_log(f"자세한 서버 기록: {SERVER_LOG_PATH}")
        return 1


def kill_children_with_server() -> bool:
    """Windows: 이 프로세스를 KILL_ON_JOB_CLOSE Job Object 에 넣는다. 뒤에 띄우는 자식도 같은 Job 에 들어간다.

    왜: 정리는 lifespan(정상 종료)에서만 했다. 작업 관리자 종료·충돌·15초 강제 종료면 llama-server(약 3GB)·FFmpeg 가
        남았고, 다음 실행이 llama-server 를 또 띄워 재부팅 전까지 메모리를 두 배로 썼다.
    방법: Job 핸들은 닫지 않고 상속하지도 않는다. 이 프로세스가 끝나면 OS 가 마지막 핸들을 닫으며 Job 안의 자식을 끝낸다.
    출력: 넣었으면 True. Windows 가 아니거나 실패하면 False(서버는 그대로 시작한다).
    """
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes

    class BasicLimit(ctypes.Structure):   # JOBOBJECT_BASIC_LIMIT_INFORMATION
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class ExtendedLimit(ctypes.Structure):   # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [("BasicLimitInformation", BasicLimit), ("IoInfo", ctypes.c_uint64 * 6),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    # Win32 함수의 인자·반환 형식을 밝힌다. 64비트에서 HANDLE 이 int 로 잘리지 않게 하려는 것이다.
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    info = ExtendedLimit()
    info.BasicLimitInformation.LimitFlags = 0x2000   # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    job = kernel32.CreateJobObjectW(None, None)
    if (job and kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))   # 9: ExtendedLimit
            and kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess())):
        return True
    print(f"자식 프로세스 정리용 Job Object 를 만들지 못했습니다(오류 {ctypes.get_last_error()}). "
          "서버가 비정상 종료되면 llama-server 가 남을 수 있습니다.", file=sys.stderr, flush=True)
    return False


def serve(port: int) -> int:
    """자식 프로세스: uvicorn 으로 앱을 띄운다. 화면의 서버 종료는 shutdown_callback 으로 should_exit 를 켠다.

    호출: `run_windows.py --serve PORT`(start_server, tests/integration_real.cjs). 입력: port - 들을 포트(HOST 127.0.0.1).
    출력: uvicorn 이 끝나면 0. 서버 로그는 표준 출력으로 나가 실행기가 연 .state/server.log 에 쌓인다.
    순서: Job Object 가입 → GPU 사용 여부 결정(compute_device.detect) → create_app → uvicorn 실행(lifespan 이 DB·Worker 생성).
    주의: tests/test_prepare_gpu.py 가 이 파일에 'compute_device.detect()' 호출 문자열이 있는지 확인한다.
    """
    kill_children_with_server()
    # 무거운 패키지는 자식에서만 불러온다. 실행기 프로세스는 표준 라이브러리만으로 빠르게 뜬다.
    import uvicorn
    from backend.app import compute_device
    from backend.app.main import create_app

    # 어떤 모델도 올리기 전에 GPU 사용 여부를 한 번 정한다. 부르지 않으면 전부 CPU 다(compute_device 원칙 1).
    # uvicorn 이 로그를 설정하기 전이라 print 로 server.log 에 남긴다(엔진별 장치와 CPU 로 도는 이유).
    print(f'Compute device: {compute_device.detect()}', flush=True)

    # 화면의 '서버 종료'(POST /api/server/shutdown)가 부른다. should_exit 를 켜면 uvicorn 이 정상 종료 절차를 밟는다.
    # server 는 아래에서 만들어지며, 이 함수가 불릴 때(요청 처리 뒤)에는 이미 있다.
    def shutdown():
        server.should_exit = True

    # waveform_backfill=True: 저장본 없는 영상의 파형을 미리 만든다(실제 실행에서만 켠다. 테스트 서버는 끈다).
    # timeout_graceful_shutdown=5: 열린 SSE 연결 등을 5초까지만 기다린 뒤 lifespan 정리로 넘어간다.
    application = create_app(shutdown_callback=shutdown, waveform_backfill=True)
    server = uvicorn.Server(uvicorn.Config(application, host=HOST, port=port,
                                          access_log=False, timeout_graceful_shutdown=5))
    server.run()
    return 0


# 인자 `--serve PORT` 이면 자식 서버(serve), 그 밖에는 실행기(main)로 동작한다. 한 파일이 두 역할을 맡는다.
if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--serve":
        raise SystemExit(serve(int(sys.argv[2])))
    raise SystemExit(main())
