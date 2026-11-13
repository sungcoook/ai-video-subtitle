"""켜 둔 채 업데이트된 서버(낡은 서버)를 가리고 바꾸는 규칙을 고정한다(2026-11-13).

- 서버를 켠 채 git pull 하고 다시 실행하면, 화면 파일은 디스크에서 바로 읽혀 새것인데 서버는 예전 코드였다.
  그래서 실시간 미리보기 칸만 생기고 글이 오지 않아 커서만 깜빡였다.
- code_version 은 backend/app 의 .py 내용 지문이다. 줄바꿈(CRLF·LF)은 같게 본다.
- /api/config 는 code_version·restart_required·busy 와 live_preview 기능 표시를 낸다.
- 실행기는 이 폴더의 서버(server.json 의 포트)가 낡았고 한가할 때만 끄고 새로 띄운다. 처리 중이거나,
  다른 폴더의 서버이거나, 알 수 없으면 그대로 연다.
가짜 객체: 실행기의 HTTP 요청(app_json)·포트 검사·잠금은 patch 로 바꾼다. 실제 서버를 끄지 않는다.
"""
from contextlib import contextmanager
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import code_version as fingerprint
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.store import Store
import run_windows


class CodeVersionTests(unittest.TestCase):
    def test_content_changes_the_fingerprint_but_line_endings_do_not(self):
        with tempfile.TemporaryDirectory() as folder:
            package = Path(folder)
            (package / 'a.py').write_bytes(b'x = 1\n')
            with patch.object(fingerprint, 'PACKAGE', package):
                first = fingerprint.code_version()
                (package / 'a.py').write_bytes(b'x = 1\r\n')
                self.assertEqual(fingerprint.code_version(), first)
                (package / 'a.py').write_bytes(b'x = 2\n')
                self.assertNotEqual(fingerprint.code_version(), first)


class ConfigTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.client = TestClient(create_app(Settings(root=self.root), model_factory=lambda _: None))
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))

    def test_config_reports_version_restart_and_busy(self):
        config = self.client.get('/api/config').json()
        self.assertEqual(config['capabilities']['live_preview'], 1)
        self.assertEqual(config['code_version'], fingerprint.code_version())
        self.assertFalse(config['restart_required'])
        self.assertFalse(config['busy'])
        # 디스크 코드가 바뀌면 다시 시작해야 한다고 알린다
        with patch('backend.app.main.code_version', return_value='changed'):
            self.assertTrue(self.client.get('/api/config').json()['restart_required'])
        # 처리 중인 묶음이 있으면 busy
        store: Store = self.client.app.state.store
        source = self.root / 'clip.mp4'
        source.write_bytes(b'synthetic')
        batch_id = store.register([dict(id='j1', name='clip.mp4', relative_path='clip.mp4',
                                        path=source, digest='a' * 64, duration=2)])
        store.start(batch_id, 'turbo')
        self.assertTrue(self.client.get('/api/config').json()['busy'])


class LauncherReplaceTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        for name, value in (('own_server_port', lambda: 8000), ('port_free', lambda port: True),
                            ('app_config', lambda port, timeout=0.8: None), ('write_log', lambda message: None)):
            patcher = patch.object(run_windows, name, side_effect=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch('backend.app.code_version.code_version', return_value='disk')
        patcher.start()
        self.addCleanup(patcher.stop)
        self.history = {'items': [{'can_delete': True}]}

    def app_json(self, port, path, timeout=0.8, headers=None, method='GET'):
        self.calls.append((method, path, headers))
        return self.history if path == '/api/history' else {'stopping': True}

    def replace(self, config, port=8000):
        with patch.object(run_windows, 'app_json', side_effect=self.app_json):
            return run_windows.replace_stale_app(port, config)

    def shutdowns(self):
        return [call for call in self.calls if call[1] == '/api/server/shutdown']

    def test_idle_old_server_of_this_folder_is_shut_down_with_its_token(self):
        # code_version 이 없는 예전 서버: busy 도 없으니 작업 기록으로 처리 중인지 본다
        self.assertTrue(self.replace({'token': 't'}))
        self.assertEqual(self.shutdowns(), [('POST', '/api/server/shutdown', {'X-Workspace-Token': 't'})])

    def test_current_busy_foreign_or_unknown_servers_are_kept(self):
        self.assertFalse(self.replace({'code_version': 'disk', 'busy': False}))           # 같은 버전
        self.assertFalse(self.replace({'code_version': 'old', 'busy': True}))             # 처리 중
        self.assertFalse(self.replace({'code_version': 'old', 'busy': False}, port=8001))  # 다른 폴더의 서버
        self.history = {'items': [{'can_delete': False}]}                                   # 예전 서버, 처리 중
        self.assertFalse(self.replace({}))
        self.history = None                                                                 # 알 수 없음
        self.assertFalse(self.replace({}))
        self.assertEqual(self.shutdowns(), [])

    def test_waiting_launcher_takes_the_lock_after_replacing(self):
        """서버를 띄운 실행기가 잠금을 쥐고 있다. 낡은 서버를 끈 뒤 그 실행기가 잠금을 놓으면 잡아서 새로 띄운다."""
        held = iter([False, False, True])

        @contextmanager
        def lock():
            yield next(held)

        with patch.object(run_windows, 'configure_environment'), \
                patch.object(run_windows, 'launcher_lock', lock), \
                patch.object(run_windows, 'wait_for_existing_app', return_value=(8000, {})), \
                patch.object(run_windows, 'find_running_app', return_value=None), \
                patch.object(run_windows, 'replace_stale_app', return_value=True), \
                patch.object(run_windows.time, 'sleep'), \
                patch.object(run_windows, 'run_locked', return_value=0) as run_locked, \
                patch.object(run_windows, 'use_existing_app') as use_existing:
            self.assertEqual(run_windows.main(), 0)
        run_locked.assert_called_once()
        use_existing.assert_not_called()


if __name__ == '__main__':
    unittest.main()
