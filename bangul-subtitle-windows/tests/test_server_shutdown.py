"""앱 종료 API(/api/server/shutdown)의 인증·로컬 제한과 실제 Uvicorn·SSE 정리를 고정한다. 추론은 하지 않는다.

- 종료는 POST + 작업 공간 토큰 + 같은 출처 + 로컬 주소에서만 받는다(원격·다른 사이트의 종료 요청 차단).
- 종료 요청은 작업 중지·파형 생성 중지를 걸고 종료 콜백을 한 번만 부른다. 이후 새 작업 시작은 503.
- 실행기가 관리하지 않는 서버(콜백 없음)는 종료 기능이 있다고 알리지 않는다.
- 실제 run_windows.py 서버가 진행 상황 SSE 스트림이 열린 채로도 종료 이벤트를 보내고 정상 종료(0)한다.
가짜 객체: shutdown_callback 은 Mock, 모델은 None 을 돌려주는 model_factory.
  마지막 검사만 실제 자식 프로세스(run_windows.py --serve)를 임시 작업 폴더(SUBTITLE_WORKSPACE_ROOT)로 띄운다.
대상: main.create_app 의 종료 라우트, run_windows.py 의 --serve 경로. 화면의 '서버 종료' 버튼이 이 API 를 쓴다.
실행(bangul-subtitle-windows 에서): .venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_server_shutdown.py"
  전체 검사는 scripts/test.ps1. 실제 서버를 띄우는 검사는 수 초~15초 걸린다.
"""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from unittest.mock import Mock

from fastapi.testclient import TestClient
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.store import Store

ROOT = Path(__file__).resolve().parents[1]


class ShutdownTests(unittest.TestCase):
    """종료 API 의 접근 제한·부수효과(TestClient)와 실제 서버 프로세스의 종료(Popen)를 검사한다."""

    def client(self, host='127.0.0.1', supported=True):
        """임시 작업 폴더로 앱을 띄운 TestClient, 토큰 헤더, 종료 콜백(Mock 또는 None)을 돌려준다.

        입력: host - 요청을 보낸 것으로 보일 클라이언트 주소(원격 차단 검사용), supported - False 면 콜백 없이 만든다.
        TestClient 를 직접 __enter__ 해 lifespan(Store·Worker 생성)을 돌리고, 정리는 addCleanup 에 맡긴다.
        """
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        callback = Mock() if supported else None
        app = create_app(Settings(root=Path(temp.name)), model_factory=lambda _: None,
                         shutdown_callback=callback)
        client = TestClient(app, client=(host, 50000))
        client.__enter__()
        self.addCleanup(lambda: client.__exit__(None, None, None))
        config = client.get('/api/config').json()
        return client, {'X-Workspace-Token': config['token']}, callback

    def test_requires_post_token_and_same_origin(self):
        """GET 은 405, 토큰 없는 POST 와 다른 출처(Origin) POST 는 403 이며 이때 작업 중지·종료 콜백이 일어나지 않는다."""
        client, headers, callback = self.client()
        self.assertEqual(client.get('/api/server/shutdown').status_code, 405)
        self.assertEqual(client.post('/api/server/shutdown').status_code, 403)
        other_origin = {**headers, 'Origin': 'https://other.example'}
        self.assertEqual(client.post('/api/server/shutdown', headers=other_origin).status_code, 403)
        callback.assert_not_called()
        self.assertFalse(client.app.state.worker.stop_event.is_set())

    def test_rejects_remote_client_with_valid_token(self):
        """토큰이 맞아도 로컬이 아닌 주소(192.0.2.8, 문서용 예시 대역)에서 온 종료 요청은 403 이다."""
        client, headers, callback = self.client(host='192.0.2.8')
        self.assertEqual(client.post('/api/server/shutdown', headers=headers).status_code, 403)
        callback.assert_not_called()

    def test_stops_work_and_calls_shutdown_once(self):
        """첫 요청은 202 로 작업·파형을 멈추고 콜백을 부르며, 두 번째 요청은 200 으로 콜백을 다시 부르지 않는다. 이후 시작은 503."""
        client, headers, callback = self.client()
        self.assertEqual(client.get('/api/config').json()['capabilities']['server_shutdown'], 1)
        self.assertEqual(client.post('/api/server/shutdown', headers=headers).status_code, 202)
        self.assertTrue(client.app.state.worker.stop_event.is_set())
        self.assertTrue(client.app.state.waveforms.closing.is_set())
        self.assertTrue(client.get('/api/config').json()['shutdown_requested'])
        self.assertEqual(client.post('/api/server/shutdown', headers=headers).status_code, 200)
        callback.assert_called_once_with()
        self.assertEqual(client.post('/api/batches/missing/start', headers=headers).status_code, 503)

    def test_unmanaged_server_does_not_claim_to_support_shutdown(self):
        """콜백이 없는 서버는 server_shutdown 기능을 0 으로 알리고 종료 요청에 503 을 돌려준다(화면 server-control.js 는 이 값이 0 이면 종료 버튼을 끈다)."""
        client, headers, _ = self.client(supported=False)
        self.assertEqual(client.get('/api/config').json()['capabilities']['server_shutdown'], 0)
        self.assertEqual(client.post('/api/server/shutdown', headers=headers).status_code, 503)
        self.assertFalse(client.app.state.shutdown_requested.is_set())

    def test_real_server_exits_with_open_progress_stream(self):
        """실제 run_windows.py --serve 프로세스가 열린 SSE 스트림에 server-shutdown 이벤트를 보내고 12초 안에 종료 코드 0 으로 끝난다.

        SSE 연결이 남아 있으면 Uvicorn 이 종료를 기다리며 멈출 수 있어 실제 프로세스로 확인한다.
        작업 폴더는 SUBTITLE_WORKSPACE_ROOT 로 임시 폴더를 가리키고, 서버 출력은 server.log 에 모아 실패 메시지로 쓴다.
        """
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'data').mkdir()
            source = root / 'unprocessed.mp4'
            source.write_bytes(b'not processed in this test')
            store = Store(root / 'data/workspace.sqlite3')
            batch = store.register([dict(id='shutdown-fixture', name='fixture.mp4', relative_path='fixture.mp4',
                                         path=source, digest='a' * 64, duration=1)])
            # 빈 포트를 하나 얻고 바로 닫아 서버에 넘긴다.
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0))
                port = sock.getsockname()[1]
            env = dict(os.environ, SUBTITLE_WORKSPACE_ROOT=str(root), PYTHONIOENCODING='utf-8')
            with (root / 'server.log').open('wb') as log:
                process = subprocess.Popen([sys.executable, '-B', str(ROOT / 'run_windows.py'), '--serve', str(port)],
                                           cwd=ROOT, env=env, stdout=log, stderr=log,
                                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                try:
                    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                    base = f'http://127.0.0.1:{port}'
                    # 서버가 뜰 때까지 최대 약 15초 기다린다.
                    for _ in range(150):
                        try:
                            with opener.open(base + '/api/config', timeout=1) as response:
                                config = json.load(response)
                            break
                        except OSError:
                            if process.poll() is not None:
                                self.fail((root / 'server.log').read_text(encoding='utf-8'))
                            time.sleep(.1)
                    else:
                        self.fail('Server startup timed out')
                    with opener.open(base + f'/api/batches/{batch}/events', timeout=10) as stream:
                        self.assertTrue(stream.readline().startswith(b'data: '))
                        request = urllib.request.Request(base + '/api/server/shutdown', method='POST',
                                                         headers={'X-Workspace-Token': config['token']})
                        with opener.open(request, timeout=5) as response:
                            self.assertEqual(response.status, 202)
                        self.assertIn(b'event: server-shutdown', stream.read())
                    self.assertEqual(process.wait(timeout=12), 0)
                finally:
                    if process.poll() is None:
                        process.terminate()
                        process.wait(timeout=10)


if __name__ == '__main__':
    unittest.main()
