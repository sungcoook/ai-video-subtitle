"""실행기의 포트 찾기와 POSIX 서버 정리를 고정한다.

- find_running_app 은 빈 포트에 /api/config 를 묻지 않는다. Windows 는 듣는 쪽이 없는 포트 연결을 약 2초 기다려,
  예전에는 서버가 없을 때 21개 포트를 묻는 데만 약 17초가 걸렸다.
  (PORTS 는 8000~8020 의 21개다.)
- POSIX 의 stop_server 는 서버가 이미 죽었어도 그 프로세스 그룹 전체를 SIGKILL 한다(Windows Job Object 대신).
- rotate_log 는 상한(LOG_MAX_BYTES, 기본 8MiB)을 넘은 로그만 '.1' 로 돌리고, 없는 파일은 무시한다.
가짜 객체: app_config·os.killpg 를 patch 로 바꾸고, 서버 대신 poll 만 있는 객체를 쓴다. 로그 상한은 5바이트로 줄인다.
대상: run_windows.py(실행기)의 find_running_app·find_port·stop_server·rotate_log.
실행(bangul-subtitle-windows 에서 .venv 의 Python 으로):
  python -B -m unittest discover -s tests -p "test_launcher_ports.py"   또는 전체 검사 scripts/test.ps1
"""
# 표준 라이브러리: signal - SIGKILL 값(Windows 에는 없어 patch 로 만든다), socket - 듣는 포트·빈 포트 만들기
import os
import signal
import socket
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import run_windows   # 검사 대상: 실행기(앱 폴더 최상위)


class LauncherPortTests(unittest.TestCase):
    """실행기의 포트 탐색·POSIX 서버 정리·로그 돌리기를 본다."""

    def test_free_ports_are_not_probed(self):
        """듣는 포트 하나와 빈 포트 하나 중 듣는 포트만 /api/config 로 묻는다."""
        # 실제로 듣는 포트(busy) 하나와, 잠깐 잡았다 놓아 비어 있는 포트(free) 하나를 만든다.
        listener = socket.socket()
        self.addCleanup(listener.close)
        listener.bind((run_windows.HOST, 0))
        listener.listen()
        with socket.socket() as probe:
            probe.bind((run_windows.HOST, 0))
            free = probe.getsockname()[1]
        busy = listener.getsockname()[1]
        with patch.object(run_windows, 'PORTS', [free, busy]),                 patch.object(run_windows, 'app_config', return_value=None) as config:
            self.assertIsNone(run_windows.find_running_app())
            self.assertEqual(run_windows.find_port(), free)
        self.assertEqual([call.args[0] for call in config.call_args_list], [busy])

    def test_posix_stop_kills_the_server_group_even_after_a_crash(self):
        """OOM 등으로 이미 끝난 서버여도 남은 자식(llama-server)을 그룹째 끝낸다."""
        server = SimpleNamespace(pid=4321, poll=lambda: -9)
        with patch.object(run_windows.os, 'name', 'posix'),                 patch.object(signal, 'SIGKILL', 9, create=True),                 patch.object(os, 'killpg', create=True) as killpg:
            run_windows.stop_server(server)
            killpg.side_effect = ProcessLookupError   # 그룹에 남은 프로세스가 없어도 오류가 아니다
            run_windows.stop_server(server)
        self.assertEqual([call.args for call in killpg.call_args_list], [(4321, 9), (4321, 9)])

    def test_oversized_log_is_rotated_once(self):
        """없는 로그는 무시하고, 상한을 넘은 로그는 '.1' 로 옮겨 원래 이름은 비운다."""
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / 'server.log'
            run_windows.rotate_log(log)   # 없는 파일은 무시
            log.write_bytes(b'x' * 10)
            with patch.object(run_windows, 'LOG_MAX_BYTES', 5):
                run_windows.rotate_log(log)
            self.assertFalse(log.exists())
            self.assertEqual((Path(folder) / 'server.log.1').read_bytes(), b'x' * 10)


if __name__ == '__main__':
    unittest.main()
