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

의존: 표준 라이브러리, (자식에서만) uvicorn·backend.app.main
"""

from __future__ import annotations

import csv
import io
import json
import os
import signal
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path


ROOT = Path(__file__).resolve().parent
STATE = ROOT / ".state"
WORKSPACE = ROOT / "workspace"
LOG_PATH = STATE / "launcher.log"
SERVER_LOG_PATH = STATE / "server.log"
LOG_MAX_BYTES = 8 * 1024 * 1024             # 실행기·서버 로그 하나의 상한(경험적 값). 넘으면 서버를 띄울 때 .1 로 돌린다
SERVER_INFO_PATH = STATE / "server.json"
HOST = "127.0.0.1"                          # 이 PC 안에서만 접속한다
PORTS = range(8000, 8021)                   # 8000~8020 중 첫 빈 포트를 쓴다
STARTUP_TIMEOUT = 120                       # 서버가 /api/config 에 응답할 때까지 기다리는 초
OTHER_LAUNCHER_TIMEOUT = 30                 # 다른 실행기가 띄우는 서버를 기다리는 초
REPLACE_TIMEOUT = 45                        # 낡은 서버가 끝나고 그 실행기가 잠금을 놓기까지(stop_server 최대 20초 + 여유)
DICTIONARY_SEED_MAX_BYTES = 1024 * 1024     # term_dictionary 의 1MiB 제한과 같다


# ---------------------------------------------------------------------------
# 환경 준비
# ---------------------------------------------------------------------------

def write_log(message: str) -> None:
    """CMD 창에 보여 주고 .state/launcher.log 에 시각과 함께 남긴다."""
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{stamp}] {message}"
    print(message, flush=True)
    with LOG_PATH.open("a", encoding="utf-8") as log:
        log.write(line + "\n")


def rotate_log(path: Path) -> None:
    """로그가 LOG_MAX_BYTES 를 넘으면 <이름>.1 로 돌린다(이전 .1 은 덮어쓴다). 실패는 무시한다(로그 때문에 실행을 막지 않는다)."""
    try:
        if path.stat().st_size > LOG_MAX_BYTES:
            path.replace(path.with_name(path.name + ".1"))
    except OSError:
        pass


def _valid_dictionary_seed(raw: bytes) -> bool:
    """시드 CSV 가 'incorrect,correct' 머리 행과 2열 행으로만 되어 있는지(자세한 검증은 앱이 한다)."""
    if not raw or len(raw) > DICTIONARY_SEED_MAX_BYTES:
        return False
    try:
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
    - SUBTITLE_MODEL_SMALL/MEDIUM/TURBO: 사용자가 정하지 않았으면 models/<이름> 폴더
    - SUBTITLE_CPU_THREADS: 사용자가 정하지 않았으면 CPU 논리 코어 수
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
    for model in ("small", "medium", "turbo"):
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
    """
    lock_path = STATE / "launcher.lock"
    with lock_path.open("a+b") as lock_file:
        lock_file.seek(0, os.SEEK_END)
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
    """port 의 path 에 요청해 200·202 JSON 이면 그 값, 아니면 None. 시스템 프록시를 거치지 않는다(ProxyHandler({}))."""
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
    """
    value = app_json(port, "/api/config", timeout)
    if isinstance(value, dict) and "capabilities" in value and "models" in value:
        return value
    return None


def port_free(port: int) -> bool:
    """지금 port 에 bind 할 수 있는가(듣고 있는 프로그램이 없는가)."""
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
    """
    for port in PORTS:
        if port_free(port):
            continue
        config = app_config(port)
        if config is not None:
            return port, config
    return None


def find_port() -> int:
    """8000~8020 중 지금 bind 할 수 있는 첫 포트."""
    for port in PORTS:
        if port_free(port):
            return port
    raise RuntimeError("8000~8020 포트를 사용할 수 없습니다. 다른 프로그램을 종료한 뒤 다시 실행하세요.")


# ---------------------------------------------------------------------------
# Chrome
# ---------------------------------------------------------------------------

def chrome_path() -> str | None:
    """Chrome 실행 파일 경로. 순서: BANGUL_CHROME_BIN → Program Files·LocalAppData → PATH → 레지스트리 App Paths."""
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
        if candidate:
            path = Path(candidate.strip('"')).expanduser()
            if path.is_file():
                return str(path)
    return None


def open_chrome(url: str) -> bool:
    """전용 프로필(.state/chrome-profile)로 새 Chrome 창을 연다. 실패하면 주소를 로그로 안내하고 False."""
    chrome = chrome_path()
    if not chrome:
        write_log("Chrome을 찾지 못했습니다. Chrome 설치를 확인한 뒤 주소를 직접 여세요: " + url)
        return False
    profile = STATE / "chrome-profile"
    profile.mkdir(parents=True, exist_ok=True)
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(
            [
                chrome,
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
    """.state/server.json 에 {실행기 pid, 서버 pid, 포트}를 임시 파일 → 바꿔치기로 쓴다."""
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
    """server.json 이 이 실행기가 쓴 것일 때만 지운다(다른 실행기의 기록은 남긴다)."""
    try:
        info = json.loads(SERVER_INFO_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if info.get("pid") == os.getpid():
        SERVER_INFO_PATH.unlink(missing_ok=True)


def start_server(port: int) -> subprocess.Popen:
    """자식 프로세스 `run_windows.py --serve PORT` 를 새 프로세스 그룹으로 띄운다. 출력은 server.log."""
    env = os.environ.copy()
    for path in (LOG_PATH, SERVER_LOG_PATH):
        rotate_log(path)
    log = SERVER_LOG_PATH.open("ab")
    try:
        server = subprocess.Popen(
            [
                sys.executable,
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
        log.close()
    return server


def stop_server(server: subprocess.Popen) -> None:
    """서버를 정상 종료시킨다: CTRL_BREAK(Windows) 또는 terminate → 15초 → terminate → 5초 → kill.

    POSIX 는 끝으로 서버의 프로세스 그룹 전체를 SIGKILL 한다(서버가 이미 죽었어도).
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
    """서버가 /api/config 에 응답할 때까지 0.25초 간격으로 기다린다. 먼저 죽거나 시간이 지나면 RuntimeError."""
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
    """이 폴더의 실행기가 띄운 서버의 포트(.state/server.json). 없으면 None."""
    try:
        return json.loads(SERVER_INFO_PATH.read_text(encoding="utf-8")).get("port")
    except (OSError, ValueError, AttributeError):
        return None


def stale_app(port: int, config: dict) -> bool:
    """이 폴더의 서버인데 실행 중인 코드가 디스크와 다른가(지문이 없는 2026-11-13 이전 서버 포함).

    다른 폴더의 서버는 낡았다고 보지 않는다(그 폴더의 작업을 끄지 않는다).
    """
    from backend.app.code_version import code_version

    if own_server_port() != port:
        return False
    try:
        return config.get("code_version") != code_version()
    except OSError:
        return False


def app_busy(port: int, config: dict) -> bool:
    """처리·생성·다운로드가 진행·대기 중인가. 알 수 없으면 True(끄지 않는다)."""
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
    while time.monotonic() < deadline:
        if port_free(port) or app_config(port) is None:
            return True
        time.sleep(0.5)
    write_log("예전 서버가 제때 종료되지 않아 그대로 엽니다.")
    return False


def use_existing_app(port: int) -> int:
    url = f"http://{HOST}:{port}/"
    write_log(f"방울자막 서버가 이미 실행 중입니다: {url}")
    open_chrome(url)
    return 0


def run_locked() -> int:
    """잠금을 잡은 실행기의 본체: 기존 서버 재사용 또는 새 서버 → 준비 대기 → Chrome → 종료 대기."""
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
    """잠금을 못 잡은 실행기: 다른 실행기가 띄우는 서버가 응답할 때까지 기다린다."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app = find_running_app()
        if app:
            return app
        time.sleep(0.5)
    return None


def _interrupt_once(signum, frame) -> None:
    """SIGTERM·SIGHUP 을 Ctrl+C 처럼 처리한다. 같은 신호가 또 와도 정리를 끊지 않게 무시로 바꾼다."""
    signal.signal(signum, signal.SIG_IGN)
    raise KeyboardInterrupt


def main() -> int:
    """실행기 진입점. 오류는 launcher.log 에 남기고 1을 돌려준다(start_windows.bat 이 안내 후 pause)."""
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
    """자식 프로세스: uvicorn 으로 앱을 띄운다. 화면의 서버 종료는 shutdown_callback 으로 should_exit 를 켠다."""
    kill_children_with_server()
    import uvicorn
    from backend.app import compute_device
    from backend.app.main import create_app

    # 어떤 모델도 올리기 전에 GPU 사용 여부를 한 번 정한다. 부르지 않으면 전부 CPU 다(compute_device 원칙 1).
    # uvicorn 이 로그를 설정하기 전이라 print 로 server.log 에 남긴다(엔진별 장치와 CPU 로 도는 이유).
    print(f'Compute device: {compute_device.detect()}', flush=True)

    def shutdown():
        server.should_exit = True

    application = create_app(shutdown_callback=shutdown, waveform_backfill=True)
    server = uvicorn.Server(uvicorn.Config(application, host=HOST, port=port,
                                          access_log=False, timeout_graceful_shutdown=5))
    server.run()
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--serve":
        raise SystemExit(serve(int(sys.argv[2])))
    raise SystemExit(main())
