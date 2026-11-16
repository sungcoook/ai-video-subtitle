"""전용 Python 고정 파일(python-runtime.txt)과 실행기 연결을 고정한다(2026-11-16 사용자 결정: PC 의 Python 과 무관하게 실행).

- windows·linux 줄이 하나씩 있고, SHA-256 은 64자리 16진수, 주소는 https 이고 파일 이름(+ → %2B)으로 끝난다.
- 실행기는 이 파일을 읽어 tools/python 에 풀고, 거기서 .venv 를 만든다(PC 의 conda·PATH Python 을 찾지 않는다).
실제 받기·풀기는 단위 테스트에서 하지 않는다(ENGINEERING 3.1 의 실측 기록 참고).
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class PythonRuntimeTests(unittest.TestCase):
    def test_pinned_archives_are_well_formed(self):
        rows = [line.split() for line in (ROOT / 'python-runtime.txt').read_text(encoding='utf-8').splitlines()
                if line.strip() and not line.startswith('#')]
        self.assertEqual(sorted(row[0] for row in rows), ['linux', 'windows'])
        for platform, name, sha, url in rows:
            self.assertRegex(sha, r'^[0-9a-f]{64}$', platform)
            self.assertTrue(url.startswith('https://'), platform)
            self.assertTrue(url.endswith('/' + name.replace('+', '%2B')), platform)
            self.assertIn('cpython-3.12.', name)
            self.assertTrue(name.endswith('.tar.gz'))

    def test_launchers_build_the_venv_from_the_private_python(self):
        setup = (ROOT / 'setup_windows.bat').read_text(encoding='utf-8')
        self.assertIn('python-runtime.txt', setup)
        self.assertIn('"tools\\python\\python.exe" -m venv .venv', setup)
        linux = (ROOT / 'start_linux.sh').read_text(encoding='utf-8')
        self.assertIn('python-runtime.txt', linux)
        self.assertIn('tools/python/bin/python3.12 -m venv .venv', linux)
        for name in ('setup_windows.bat', 'start_windows.bat'):
            self.assertNotIn('CONDA_PREFIX', (ROOT / name).read_text(encoding='utf-8'), name)


if __name__ == '__main__':
    unittest.main()
