"""켜 둔 채 업데이트된 서버(낡은 서버)를 가리고 바꾸는 규칙을 고정한다(2026-11-13).

- 서버를 켠 채 git pull 하고 다시 실행하면, 화면 파일은 디스크에서 바로 읽혀 새것인데 서버는 예전 코드였다.
  그래서 실시간 미리보기 칸만 생기고 글이 오지 않아 커서만 깜빡였다.
- code_version 은 backend/app 의 .py 내용 지문이다. 줄바꿈(CRLF·LF)은 같게 본다.
- /api/config 는 code_version·restart_required·busy 와 live_preview 기능 표시를 낸다.
- 실행기는 이 폴더의 서버(server.json 의 포트)가 낡았고 한가할 때만 끄고 새로 띄운다. 처리 중이거나,
  다른 폴더의 서버이거나, 알 수 없으면 그대로 연다.
가짜 객체: 실행기의 HTTP 요청(app_json)·포트 검사·잠금은 patch 로 바꾼다. 실제 서버를 끄지 않는다.
  ConfigTests 는 임시 작업 폴더의 실제 앱(TestClient)과 support.store_fixtures.register_videos 를 쓴다.
대상: backend.app.code_version, main 의 /api/config, run_windows.stale_app·app_busy·replace_stale_app·main.
실행(bangul-subtitle-windows 에서): .venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_stale_server.py"
  support 패키지를 쓰므로 tests 가 sys.path 에 들어가는 discover 형식으로 돌린다. 전체 검사는 scripts/test.ps1.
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
from support.store_fixtures import register_videos
import run_windows


class CodeVersionTests(unittest.TestCase):
    """code_version.code_version 의 지문 규칙(내용만 반영, 줄바꿈 무시)을 검사한다."""

    def test_content_changes_the_fingerprint_but_line_endings_do_not(self):
        """PACKAGE 를 임시 폴더로 바꿔, CRLF·LF 차이는 같은 지문이고 내용이 바뀌면 다른 지문인지 본다(git 줄바꿈 변환으로 오판하지 않게)."""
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
    """/api/config 의 code_version·restart_required·busy·live_preview 값을 실제 앱(TestClient)으로 검사한다."""

    def setUp(self):
        """임시 작업 폴더로 앱을 띄우고 TestClient 를 직접 __enter__ 해 lifespan 을 돌린다(정리는 addCleanup)."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.client = TestClient(create_app(Settings(root=self.root), model_factory=lambda _: None))
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))

    def test_config_reports_version_restart_and_busy(self):
        """처음에는 재시작 불필요·한가함이고, 디스크 지문이 달라지면 restart_required, 처리 중 묶음이 생기면 busy 가 된다."""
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
        register_videos(store, source, {'j1': 'clip.mp4'}, duration=2)
        self.assertTrue(self.client.get('/api/config').json()['busy'])


class LauncherReplaceTests(unittest.TestCase):
    """실행기(run_windows)의 낡은 서버 교체 판단(replace_stale_app)과 교체 뒤 잠금 재시도(main)를 patch 로 검사한다."""

    def setUp(self):
        """이 폴더의 서버 포트를 8000, 디스크 지문을 'disk' 로 고정하고, 포트 검사·설정 조회·로그를 바로 끝나는 대역으로 바꾼다.

        port_free 가 True 라 종료 요청 뒤 기다리지 않고 바로 '꺼짐'으로 본다. self.history 는 예전 서버의 /api/history 응답이다.
        code_version 은 stale_app 이 함수 안에서 import 하므로 backend.app.code_version 모듈 쪽을 patch 한다.
        """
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
        """run_windows.app_json 대역. 호출을 self.calls 에 남기고 /api/history 면 self.history, 그 밖(종료 요청)은 성공 응답을 준다."""
        self.calls.append((method, path, headers))
        return self.history if path == '/api/history' else {'stopping': True}

    def replace(self, config, port=8000):
        """app_json 을 대역으로 바꾼 채 replace_stale_app(port, config) 을 불러 결과(껐으면 True)를 돌려준다."""
        with patch.object(run_windows, 'app_json', side_effect=self.app_json):
            return run_windows.replace_stale_app(port, config)

    def shutdowns(self):
        """기록된 호출 중 종료 요청(/api/server/shutdown)만 골라 돌려준다."""
        return [call for call in self.calls if call[1] == '/api/server/shutdown']

    def test_idle_old_server_of_this_folder_is_shut_down_with_its_token(self):
        """지문이 없는 예전 서버가 한가하면(작업 기록이 모두 지울 수 있음) 그 서버의 토큰으로 종료 요청을 보낸다."""
        # code_version 이 없는 예전 서버: busy 도 없으니 작업 기록으로 처리 중인지 본다
        self.assertTrue(self.replace({'token': 't'}))
        self.assertEqual(self.shutdowns(), [('POST', '/api/server/shutdown', {'X-Workspace-Token': 't'})])

    def test_current_busy_foreign_or_unknown_servers_are_kept(self):
        """같은 버전·처리 중·다른 폴더(포트 8001)·처리 여부를 알 수 없는 서버는 끄지 않는다(사용자 작업을 끊지 않게)."""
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
        # 잠금 시도 결과: 1회차 실패 → 낡은 서버 교체, 2회차 실패 → 대기, 3회차 성공 → run_locked 로 새 서버를 띄운다.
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
