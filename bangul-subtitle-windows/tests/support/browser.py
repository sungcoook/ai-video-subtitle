"""CDP 브라우저 검사 스크립트(run_*_browser.py)가 함께 쓰는 서버·Chrome 실행 도우미.

각 스크립트는 자기 자신을 `--serve <폴더> <포트>` 로 다시 띄워 격리된 임시 작업 공간의 서버를 만들고,
헤드리스 Chrome 을 원격 디버깅 포트로 띄워 CDP 로 조작한다. 그 공통 절차만 여기 모았다.
"""
import base64
import json
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from .cdp import CDP

CHROME = r'C:\Program Files\Google\Chrome\Application\chrome.exe'
# 검사 중 콘솔 창이 뜨지 않게 한다(Windows 외에서는 0).
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def free_port():
    """빈 로컬 포트 번호를 하나 얻는다(바로 닫으므로 서버가 이어서 쓸 수 있다)."""
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def start_server(script, folder, port, log, root):
    """script 를 `--serve folder port` 로 띄운다. 출력은 log 파일로 보낸다."""
    command = [sys.executable, '-B', str(Path(script).resolve()), '--serve', str(folder), str(port)]
    return subprocess.Popen(command, cwd=root, stdout=log, stderr=log, creationflags=NO_WINDOW)


def launch_chrome(profile):
    """헤드리스 Chrome 을 profile 폴더로 띄우고 첫 페이지 탭에 연결한 (프로세스, CDP) 를 돌려준다."""
    browser = subprocess.Popen([CHROME, '--headless=new', '--disable-gpu', '--no-first-run',
                                '--autoplay-policy=no-user-gesture-required', '--remote-debugging-port=0',
                                '--user-data-dir=' + str(profile), 'about:blank'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
    # Chrome 이 실제로 연 디버깅 포트는 DevToolsActivePort 파일 첫 줄에 적힌다.
    port_file = Path(profile) / 'DevToolsActivePort'
    for _ in range(100):
        if port_file.exists():
            break
        time.sleep(.1)
    debug = int(port_file.read_text().splitlines()[0])
    tabs = json.load(urllib.request.urlopen(f'http://127.0.0.1:{debug}/json'))
    page = next(tab for tab in tabs if tab['type'] == 'page')
    return browser, CDP(page['webSocketDebuggerUrl'])


def save_screenshot(cdp, path):
    """현재 보이는 화면을 PNG 로 저장한다."""
    data = cdp.call('Page.captureScreenshot', {'format': 'png', 'captureBeyondViewport': False})
    Path(path).write_bytes(base64.b64decode(data['data']))


def wait_for_file(folder, pattern, message):
    """다운로드 등으로 folder 에 pattern 파일이 생길 때까지 최대 약 10초 기다린다."""
    for _ in range(100):
        files = list(Path(folder).glob(pattern))
        if files:
            return files
        time.sleep(.1)
    raise AssertionError(message)


def javascript_exceptions(cdp):
    """지금까지 받은 CDP 이벤트 중 페이지에서 잡히지 않은 JavaScript 예외."""
    return [event for event in cdp.events if event.get('method') == 'Runtime.exceptionThrown']
