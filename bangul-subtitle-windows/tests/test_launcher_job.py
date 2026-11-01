"""서버 프로세스가 lifespan 정리 없이 끝나도(작업 관리자 종료·충돌·강제 종료) 자식 프로세스가 함께 끝나는지 고정한다.

run_windows.kill_children_with_server 가 서버를 KILL_ON_JOB_CLOSE Job Object 에 넣는다. 예전에는 llama-server·FFmpeg 가
남아 다음 실행이 llama-server 를 또 띄웠다(재부팅 전까지 메모리 약 3GB 를 두 배로 씀).
가짜 객체: 서버 대신 작은 파이썬 프로세스가 같은 함수를 부르고, llama-server 대신 60초 자는 자식을 띄운다.
"""
import ctypes
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
STILL_ACTIVE = 259


def alive(pid):
    """Windows 프로세스가 아직 실행 중인가."""
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    code = ctypes.c_ulong()
    ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(handle)
    return code.value == STILL_ACTIVE


@unittest.skipUnless(os.name == 'nt', 'Windows Job Object')
class LauncherJobTests(unittest.TestCase):
    def test_children_die_when_server_is_killed(self):
        server_code = (
            'import subprocess, sys, time\n'
            f'sys.path.insert(0, {str(ROOT)!r})\n'
            'import run_windows\n'
            'print(run_windows.kill_children_with_server(), flush=True)\n'
            "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'],"
            ' creationflags=subprocess.CREATE_NO_WINDOW)\n'
            'print(child.pid, flush=True)\n'
            'time.sleep(60)\n')
        server = subprocess.Popen([sys.executable, '-B', '-c', server_code], stdout=subprocess.PIPE, text=True,
                                  creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)   # start_server 와 같은 그룹
        self.addCleanup(server.kill)
        self.assertEqual(server.stdout.readline().strip(), 'True')
        child = int(server.stdout.readline())
        self.addCleanup(lambda: alive(child) and subprocess.run(['taskkill', '/F', '/PID', str(child)],
                                                                capture_output=True))
        self.assertTrue(alive(child))
        server.kill()   # TerminateProcess: lifespan 정리 없이 끝남
        server.wait()
        deadline = time.monotonic() + 5
        while alive(child) and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertFalse(alive(child))


if __name__ == '__main__':
    unittest.main()
