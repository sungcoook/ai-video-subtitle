"""Installer failures, streaming output, and repeated launches without downloads."""
import importlib.metadata
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import windows_environment as environment


class WindowsEnvironmentTests(unittest.TestCase):
    def test_missing_and_outdated_packages_use_requirements_file(self):
        with tempfile.TemporaryDirectory() as directory:
            requirements = Path(directory) / 'requirements.txt'
            requirements.write_text('# pins\nfirst==1.0\nsecond==2.0\n', encoding='utf-8')
            def version(name):
                if name == 'first':
                    return '0.9'
                raise importlib.metadata.PackageNotFoundError(name)
            with patch.object(importlib.metadata, 'version', side_effect=version):
                issues = environment.environment_issues(requirements)
            self.assertEqual(len(issues), 2)
            self.assertTrue(issues[0].startswith('first: 0.9'))
            self.assertTrue(issues[1].startswith('second:'))

    def test_linux_cpu_torch_local_label_satisfies_pin(self):
        with tempfile.TemporaryDirectory() as directory:
            requirements = Path(directory) / 'requirements.txt'
            requirements.write_text('torch==2.8.0\n', encoding='utf-8')
            with patch.object(importlib.metadata, 'version', return_value='2.8.0+cpu'):
                self.assertEqual(environment.environment_issues(requirements), [])

    def test_linux_install_uses_cpu_torch_index_and_windows_does_not(self):
        for os_name, expected in (('posix', True), ('nt', False)):
            with patch.object(environment, 'environment_issues', return_value=['missing']), \
                    patch.object(environment.os, 'name', os_name), \
                    patch.object(environment, 'stream_command', return_value=3) as run, \
                    patch('sys.stdout', io.StringIO()):
                self.assertEqual(environment.install(), 3)
            command = run.call_args[0][0]
            self.assertEqual('https://download.pytorch.org/whl/cpu' in command, expected)

    def test_ready_environment_does_not_call_pip_on_next_launch(self):
        with patch.object(environment, 'environment_issues', return_value=[]):
            with patch.object(environment, 'stream_command') as run, patch('sys.stdout', io.StringIO()):
                self.assertEqual(environment.install(), 0)
                run.assert_not_called()

    def test_failed_install_preserves_exit_code_and_stops_validation(self):
        with patch.object(environment, 'environment_issues', return_value=['missing']):
            with patch.object(environment, 'stream_command', return_value=7) as run:
                with patch('sys.stdout', io.StringIO()):
                    self.assertEqual(environment.install(), 7)
                self.assertEqual(run.call_count, 1)

    def test_dependency_failure_is_not_reported_as_success(self):
        with patch.object(environment, 'environment_issues', return_value=['missing']):
            with patch.object(environment, 'stream_command', side_effect=[0, 9]) as run:
                with patch('sys.stdout', io.StringIO()):
                    self.assertEqual(environment.install(), 9)
                self.assertEqual(run.call_count, 2)

    def test_child_stdout_stderr_are_logged_and_failure_is_preserved(self):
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
        # Child waits for the output consumer, so buffering until completion fails.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ack = root / 'ack'
            class Console(io.StringIO):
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
