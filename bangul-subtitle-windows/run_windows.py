"""Windows launcher for the offline Bangul Subtitle application."""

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
SERVER_INFO_PATH = STATE / "server.json"
HOST = "127.0.0.1"
PORTS = range(8000, 8021)
STARTUP_TIMEOUT = 120


def write_log(message: str) -> None:
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{stamp}] {message}"
    print(message, flush=True)
    with LOG_PATH.open("a", encoding="utf-8") as log:
        log.write(line + "\n")


def _valid_dictionary_seed(raw: bytes) -> bool:
    if not raw or len(raw) > 1024 * 1024:
        return False
    try:
        reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        if next(reader, None) != ["incorrect", "correct"]:
            return False
        return all(not row or len(row) == 2 for row in reader)
    except (csv.Error, UnicodeError):
        return False


def prepare_term_dictionary() -> Path:
    """Seed the ignored per-install dictionary without replacing user data."""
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
    STATE.mkdir(parents=True, exist_ok=True)
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    os.environ["SUBTITLE_WORKSPACE_ROOT"] = str(WORKSPACE)
    os.environ["SUBTITLE_TERM_DICTIONARY"] = str(prepare_term_dictionary())
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["SUBTITLE_ALLOWED_HOSTS"] = "localhost,127.0.0.1,[::1]"
    for model in ("small", "medium", "turbo"):
        env_name = "SUBTITLE_MODEL_" + model.upper().replace("-", "_")
        os.environ[env_name] = str(ROOT / "models" / model)
    os.environ.setdefault(
        "SUBTITLE_CPU_THREADS", str(os.cpu_count() or 1)
    )


@contextmanager
def launcher_lock():
    """Keep one launcher process per extracted application directory."""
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


def app_config(port: int, timeout: float = 0.8) -> dict | None:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://{HOST}:{port}/api/config", timeout=timeout) as response:
            if response.status != 200:
                return None
            value = json.loads(response.read().decode("utf-8"))
            if isinstance(value, dict) and "capabilities" in value and "models" in value:
                return value
    except (OSError, ValueError, urllib.error.URLError):
        pass
    return None


def find_running_app() -> tuple[int, dict] | None:
    for port in PORTS:
        config = app_config(port)
        if config is not None:
            return port, config
    return None


def find_port() -> int:
    for port in PORTS:
        with socket.socket() as sock:
            try:
                sock.bind((HOST, port))
                return port
            except OSError:
                continue
    raise RuntimeError("8000~8020 포트를 사용할 수 없습니다. 다른 프로그램을 종료한 뒤 다시 실행하세요.")


def chrome_path() -> str | None:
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
            # Linux (Rocky: google-chrome RPM, EPEL chromium-browser)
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
            # POSIX: keep terminal Ctrl+C from closing the browser too.
            start_new_session=os.name != "nt",
        )
    except OSError as exc:
        write_log(f"Chrome 실행에 실패했습니다 ({exc}). 브라우저에서 주소를 여세요: {url}")
        return False
    write_log(f"Chrome에서 방울자막을 엽니다: {url}")
    return True


def write_server_info(port: int, server_pid: int) -> None:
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
    try:
        info = json.loads(SERVER_INFO_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if info.get("pid") == os.getpid():
        SERVER_INFO_PATH.unlink(missing_ok=True)


def start_server(port: int) -> subprocess.Popen:
    env = os.environ.copy()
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
            # POSIX equivalent of the separate process group: a terminal Ctrl+C
            # reaches only the launcher, which then sends a single SIGTERM.
            # Two signals would make Uvicorn force-exit and skip lifespan cleanup.
            start_new_session=os.name != "nt",
        )
    finally:
        log.close()
    return server


def stop_server(server: subprocess.Popen) -> None:
    if server.poll() is not None:
        return
    if os.name == "nt":
        try:
            # The child has its own process group, so Ctrl+C in the launcher
            # does not interrupt Uvicorn before its lifespan cleanup runs.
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


def use_existing_app(port: int) -> int:
    url = f"http://{HOST}:{port}/"
    write_log(f"방울자막 서버가 이미 실행 중입니다: {url}")
    open_chrome(url)
    return 0


def run_locked() -> int:
    existing = find_running_app()
    if existing:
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


def wait_for_existing_app(timeout: float = 30) -> tuple[int, dict] | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app = find_running_app()
        if app:
            return app
        time.sleep(0.5)
    return None


def _interrupt_once(signum, frame) -> None:
    signal.signal(signum, signal.SIG_IGN)
    raise KeyboardInterrupt


def main() -> int:
    if os.name != "nt":
        # Closing the terminal or `kill` stops the detached server like Ctrl+C.
        for name in ("SIGTERM", "SIGHUP"):
            signal.signal(getattr(signal, name), _interrupt_once)
    configure_environment()
    try:
        with launcher_lock() as acquired:
            if acquired:
                return run_locked()
        existing = wait_for_existing_app()
        if existing:
            return use_existing_app(existing[0])
        raise RuntimeError(
            "다른 실행 창이 방울자막을 시작 중이지만 서버가 준비되지 않았습니다. "
            f"잠시 후 다시 실행하고 {LOG_PATH}를 확인하세요."
        )
    except Exception as exc:
        write_log(f"실행 오류: {exc}")
        write_log(f"자세한 서버 기록: {SERVER_LOG_PATH}")
        return 1


def serve(port: int) -> int:
    import uvicorn
    from backend.app.main import create_app

    def shutdown():
        server.should_exit = True

    application = create_app(shutdown_callback=shutdown)
    server = uvicorn.Server(uvicorn.Config(application, host=HOST, port=port,
                                          access_log=False, timeout_graceful_shutdown=5))
    server.run()
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--serve":
        raise SystemExit(serve(int(sys.argv[2])))
    raise SystemExit(main())
