"""Windows 설치 단계(windows_environment)의 실패 처리·실시간 출력·재실행 동작을 고정한다.

배포 요구사항: git pull 뒤 bat 을 한 번 실행하면 필요한 패키지를 스스로 설치해야 하고,
이미 준비된 환경에서는 다시 내려받지 않아야 한다. 설치 실패는 종료 코드를 그대로 보존해
성공으로 보고하지 않아야 하고, 내려받는 동안의 출력은 끝날 때까지 모아 두지 않고 바로 보여야 한다.
가짜 객체: importlib.metadata.version 으로 설치된 패키지 버전을, stream_command patch 로 pip 실행을 흉내 낸다.
출력 검사는 실제 자식 파이썬 프로세스를 띄워 확인한다.
검사 표시 파일(VERIFIED_FILE, 원래 .state/environment-verified)은 setUp 이 임시 경로로 바꾼다.
대상: windows_environment.py(start_windows.bat·setup_windows.bat·start_linux.sh 가 --check·설치로 부른다).
실행(bangul-subtitle-windows 에서): .venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_windows_environment.py"
  전체 검사는 scripts/test.ps1.
"""
import importlib.metadata
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import windows_environment as environment


class WindowsEnvironmentTests(unittest.TestCase):
    """windows_environment 의 버전 검사(environment_issues), 설치 흐름(install·main), 출력 중계(stream_command)를 검사한다."""

    def setUp(self):
        # 실제 .state 의 검사 표시를 건드리지 않게 임시 경로로 바꾼다.
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        patcher = patch.object(environment, 'VERIFIED_FILE', Path(directory.name) / 'environment-verified')
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_missing_and_outdated_packages_use_requirements_file(self):
        """요구 파일의 고정 버전과 설치 버전을 비교해 버전이 다른 것과 없는 것을 모두 문제로 보고한다(주석 줄은 무시)."""
        with tempfile.TemporaryDirectory() as directory:
            requirements = Path(directory) / 'requirements.txt'
            requirements.write_text('# pins\nfirst==1.0\nsecond==2.0\n', encoding='utf-8')

            def version(name):
                """importlib.metadata.version 대역. first 는 옛 버전 0.9, 나머지는 설치되지 않은 것으로 답한다."""
                if name == 'first':
                    return '0.9'
                raise importlib.metadata.PackageNotFoundError(name)

            with patch.object(importlib.metadata, 'version', side_effect=version):
                issues = environment.environment_issues(requirements)
            self.assertEqual(len(issues), 2)
            self.assertTrue(issues[0].startswith('first: 0.9'))
            self.assertTrue(issues[1].startswith('second:'))

    def test_linux_cpu_torch_local_label_satisfies_pin(self):
        """Linux CPU torch 의 로컬 꼬리표(2.8.0+cpu)는 torch==2.8.0 고정을 만족한다고 본다(매 실행 재설치 방지)."""
        with tempfile.TemporaryDirectory() as directory:
            requirements = Path(directory) / 'requirements.txt'
            requirements.write_text('torch==2.8.0\n', encoding='utf-8')
            with patch.object(importlib.metadata, 'version', return_value='2.8.0+cpu'):
                self.assertEqual(environment.environment_issues(requirements), [])

    def test_linux_install_uses_cpu_torch_index_and_windows_does_not(self):
        """Linux 설치만 CPU torch 색인을 더한다(PyPI 의 Linux torch 는 약 3GB CUDA 휠을 함께 받기 때문)."""
        for os_name, expected in (('posix', True), ('nt', False)):
            with patch.object(environment, 'environment_issues', return_value=['missing']), \
                    patch.object(environment.os, 'name', os_name), \
                    patch.object(environment, 'stream_command', return_value=3) as run, \
                    patch('sys.stdout', io.StringIO()):
                self.assertEqual(environment.install(), 3)
            command = run.call_args[0][0]
            self.assertEqual('https://download.pytorch.org/whl/cpu' in command, expected)

    def test_ready_environment_does_not_call_pip_on_next_launch(self):
        """버전이 맞고 검사 표시 지문도 맞으면 pip 를 전혀 부르지 않고 0 을 돌려준다."""
        environment.VERIFIED_FILE.write_text(environment.fingerprint(), encoding='utf-8')
        with patch.object(environment, 'environment_issues', return_value=[]):
            with patch.object(environment, 'stream_command') as run, patch('sys.stdout', io.StringIO()):
                self.assertEqual(environment.install(), 0)
                run.assert_not_called()

    def test_unverified_environment_is_checked_again_before_use(self):
        """첫 설치가 import 검사에서 실패했으면, 버전이 맞아도 다음 실행이 '준비 완료'로 넘어가지 않는다."""
        with patch.object(environment, 'environment_issues', return_value=[]), patch('sys.stdout', io.StringIO()):
            with patch.object(environment, 'stream_command', side_effect=[0, 5]) as run:   # pip check 통과, import 실패
                self.assertEqual(environment.install(), 5)
            self.assertNotIn('install', run.call_args_list[0][0][0])   # 패키지를 다시 받지는 않는다
            self.assertFalse(environment.verified())
            with patch.object(environment, 'stream_command', side_effect=[0, 5]), \
                    patch('sys.argv', ['windows_environment.py', '--check']):
                self.assertEqual(environment.main(), 5)   # 실행기의 후보 확인도 통과시키지 않는다
            with patch.object(environment, 'stream_command', return_value=0):
                self.assertEqual(environment.install(), 0)
            self.assertTrue(environment.verified())
            with patch.object(environment, 'stream_command') as run, \
                    patch('sys.argv', ['windows_environment.py', '--check']):
                self.assertEqual(environment.install(), 0)
                self.assertEqual(environment.main(), 0)
                run.assert_not_called()

    def test_failed_install_preserves_exit_code_and_stops_validation(self):
        """pip install 이 실패하면 그 종료 코드(7)를 그대로 돌려주고 뒤 검사(pip check·import)를 하지 않는다."""
        with patch.object(environment, 'environment_issues', return_value=['missing']):
            with patch.object(environment, 'stream_command', return_value=7) as run:
                with patch('sys.stdout', io.StringIO()):
                    self.assertEqual(environment.install(), 7)
                self.assertEqual(run.call_count, 1)

    def test_dependency_failure_is_not_reported_as_success(self):
        """설치는 성공했지만 다음 검사(pip check)가 실패하면 그 종료 코드(9)를 돌려준다."""
        with patch.object(environment, 'environment_issues', return_value=['missing']):
            with patch.object(environment, 'stream_command', side_effect=[0, 9]) as run:
                with patch('sys.stdout', io.StringIO()):
                    self.assertEqual(environment.install(), 9)
                self.assertEqual(run.call_count, 2)

    def test_child_stdout_stderr_are_logged_and_failure_is_preserved(self):
        """자식 프로세스의 stdout·stderr 를 화면과 로그에 같은 내용으로 남기고 종료 코드(6)를 그대로 돌려준다."""
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / 'setup.log'
            console = io.StringIO()
            with patch('sys.stdout', console):
                code = environment.stream_command(
                    [sys.executable, '-u', '-c',
                     'import sys; print("download"); print("failure", file=sys.stderr); sys.exit(6)'],
                    log, 'test')
            self.assertEqual(code, 6)
            self.assertIn('download', console.getvalue())
            self.assertIn('failure', console.getvalue())
            self.assertEqual(console.getvalue(), log.read_text(encoding='utf-8'))

    def test_output_is_visible_before_child_finishes(self):
        """자식이 끝나기 전에 출력 한 줄이 화면에 전달되는지 본다(내려받는 동안 창이 멈춘 듯 보이지 않게)."""
        # 자식 프로세스는 출력을 받은 쪽이 ack 파일을 만들 때까지 기다린다.
        # 끝날 때까지 출력을 모아 두는 구현이면 ack 가 생기지 않아 종료 코드 8 로 실패한다.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ack = root / 'ack'

            class Console(io.StringIO):
                """'ready-to-download' 를 받는 순간 ack 파일을 만드는 화면 대역. 자식은 이 파일이 생겨야 0 으로 끝난다."""

                def write(self, value):
                    if 'ready-to-download' in value:
                        ack.touch()
                    return super().write(value)

            child = ('import pathlib,time,sys; '
                     'p=pathlib.Path(sys.argv[1]); print("ready-to-download", flush=True); '
                     'deadline=time.monotonic()+5\n'
                     'while not p.exists() and time.monotonic()<deadline: time.sleep(.02)\n'
                     'sys.exit(0 if p.exists() else 8)')
            with patch('sys.stdout', Console()):
                code = environment.stream_command([sys.executable, '-u', '-c', child, str(ack)],
                                                  root / 'setup.log', 'test')
            self.assertEqual(code, 0)


if __name__ == '__main__':
    unittest.main()
