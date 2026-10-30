"""앱 종료 API(/api/server/shutdown)의 인증·로컬 제한과 실제 Uvicorn·SSE 정리를 고정한다. 추론은 하지 않는다.

- 종료는 POST + 작업 공간 토큰 + 같은 출처 + 로컬 주소에서만 받는다(원격·다른 사이트의 종료 요청 차단).
- 종료 요청은 작업 중지·파형 생성 중지를 걸고 종료 콜백을 한 번만 부른다. 이후 새 작업 시작은 503.
- 실행기가 관리하지 않는 서버(콜백 없음)는 종료 기능이 있다고 알리지 않는다.
- 실제 run_windows.py 서버가 진행 상황 SSE 스트림이 열린 채로도 종료 이벤트를 보내고 정상 종료(0)한다.
가짜 객체: shutdown_callback 은 Mock, 모델은 None 을 돌려주는 model_factory.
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
    def client(self, host='127.0.0.1', supported=True):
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
        client, headers, callback = self.client()
        self.assertEqual(client.get('/api/server/shutdown').status_code, 405)
        self.assertEqual(client.post('/api/server/shutdown').status_code, 403)
        other_origin = {**headers, 'Origin': 'https://other.example'}
        self.assertEqual(client.post('/api/server/shutdown', headers=other_origin).status_code, 403)
        callback.assert_not_called()
        self.assertFalse(client.app.state.worker.stop_event.is_set())

    def test_rejects_remote_client_with_valid_token(self):
        client, headers, callback = self.client(host='192.0.2.8')
        self.assertEqual(client.post('/api/server/shutdown', headers=headers).status_code, 403)
        callback.assert_not_called()

    def test_stops_work_and_calls_shutdown_once(self):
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
        client, headers, _ = self.client(supported=False)
        self.assertEqual(client.get('/api/config').json()['capabilities']['server_shutdown'], 0)
        self.assertEqual(client.post('/api/server/shutdown', headers=headers).status_code, 503)
        self.assertFalse(client.app.state.shutdown_requested.is_set())

    def test_real_server_exits_with_open_progress_stream(self):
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
                    batch_id = batch['id'] if isinstance(batch, dict) else batch
                    with opener.open(base + f'/api/batches/{batch_id}/events', timeout=10) as stream:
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
