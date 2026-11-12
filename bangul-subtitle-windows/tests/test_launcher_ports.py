"""실행기의 포트 찾기와 POSIX 서버 정리를 고정한다.

- find_running_app 은 빈 포트에 /api/config 를 묻지 않는다. Windows 는 듣는 쪽이 없는 포트 연결을 약 2초 기다려,
  예전에는 서버가 없을 때 21개 포트를 묻는 데만 약 17초가 걸렸다.
- POSIX 의 stop_server 는 서버가 이미 죽었어도 그 프로세스 그룹 전체를 SIGKILL 한다(Windows Job Object 대신).
가짜 객체: app_config·os.killpg 를 patch 로 바꾸고, 서버 대신 poll 만 있는 객체를 쓴다.
"""
import os
import signal
import socket
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import run_windows


class LauncherPortTests(unittest.TestCase):
    def test_free_ports_are_not_probed(self):
        """듣는 포트 하나와 빈 포트 하나 중 듣는 포트만 /api/config 로 묻는다."""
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
