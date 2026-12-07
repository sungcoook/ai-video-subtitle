"""전용 Python 고정 파일(python-runtime.txt)과 실행기 연결을 고정한다(2026-11-16 사용자 결정: PC 의 Python 과 무관하게 실행).

- windows·linux 줄이 하나씩 있고, SHA-256 은 64자리 16진수, 주소는 https 이고 파일 이름(+ → %2B)으로 끝난다.
- 실행기는 이 파일을 읽어 tools/python 에 풀고, 거기서 .venv 를 만든다(PC 의 conda·PATH Python 을 찾지 않는다).
실제 받기·풀기는 단위 테스트에서 하지 않는다(ENGINEERING 3.1 의 실측 기록 참고).
왜: 배포는 git pull 뒤 실행 파일 한 번으로 모든 것이 설치되어야 한다. 고정 줄 형식이 깨지거나 설치 스크립트가
  PC 의 다른 Python 을 쓰면 다른 PC 에서 .venv 를 만들지 못하거나 버전이 달라진다.
가짜 객체: 없다. 저장소의 python-runtime.txt·setup_windows.bat·start_windows.bat·start_linux.sh 내용을 읽기만 한다.
실행(bangul-subtitle-windows 에서): .venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_python_runtime.py"
  전체 검사는 scripts/test.ps1.
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class PythonRuntimeTests(unittest.TestCase):
    """python-runtime.txt 형식과 설치 스크립트가 그 파일의 전용 Python 으로 .venv 를 만드는지 파일 내용만으로 본다."""

    def test_pinned_archives_are_well_formed(self):
        """고정 줄마다 '플랫폼 파일이름 SHA256 주소' 4칸이고, CPython 3.12 tar.gz 를 https 로 받으며 주소 끝이 파일 이름과 같다."""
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
        """setup_windows.bat·start_linux.sh 는 tools/python 의 Python 으로 .venv 를 만들고, Windows 스크립트는 conda 를 찾지 않는다."""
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
