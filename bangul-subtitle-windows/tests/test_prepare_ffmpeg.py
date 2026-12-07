"""prepare_ffmpeg.py(설치 단계 FFmpeg 받기)와 Linux 렌더 글꼴 설정(worker.render_environment)을 검사한다.

진짜 FFmpeg 를 받지 않는다. 고정 정보(BUILDS·FONT)를 가짜 압축본의 크기·SHA256 으로 바꾸고,
fetch_verified 대신 로컬 파일을 복사하며 같은 크기·해시 검사를 하는 함수를 쓴다.

왜: start_windows.bat·start_linux.sh 가 앱을 띄우기 전에 prepare_ffmpeg.py --check 로 MP4 렌더용 FFmpeg 를 준비한다.
  덜 받은 파일·해시가 틀린 파일이 실행 파일로 남거나, 고정 빌드를 올렸는데 옛 파일을 계속 쓰면 렌더가 깨진다.
  Rocky(오프라인) 반입용 Linux 빌드와 한글 글꼴(Noto Sans CJK)도 같은 함수가 준비한다.
가짜 객체·fixture:
  PrepareFfmpegTests.setUp - 임시 폴더에 실제 항목 이름을 가진 가짜 zip·tar.xz·글꼴을 만들고,
    prepare_ffmpeg 의 ROOT·BUILDS·FONT·fetch_verified 를 mock.patch.object 로 바꾼다(tools/ffmpeg 는 임시 폴더 아래).
  RenderFontTests - 임시 폴더와 config.ROOT·sys.platform patch 만 쓴다.
실행(bangul-subtitle-windows 에서): .venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_prepare_ffmpeg.py"
  전체 검사는 scripts/test.ps1.
"""
import hashlib
import io
import json
import os
import re
import shutil
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import prepare_ffmpeg
from backend.app import config
from backend.app.worker import render_environment

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    """파일의 SHA256 16진 문자열. 가짜 압축본의 고정 해시(BUILDS·FONT 의 sha256)를 만드는 데 쓴다."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class PrepareFfmpegTests(unittest.TestCase):
    """prepare·ready·main 의 받기·꺼내기·준비 판정·종료 코드를 가짜 압축본으로 검사한다."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.app = self.tmp / 'app'
        self.app.mkdir()
        source = self.tmp / 'source'
        source.mkdir()
        # Windows 압축본(zip)·Linux 압축본(tar.xz)·글꼴을 실제 항목 이름 그대로 만든다.
        win = source / 'win.zip'
        with zipfile.ZipFile(win, 'w') as bundle:
            bundle.writestr('ffmpeg-9.0.2-essentials_build/bin/ffmpeg.exe', b'WIN-FFMPEG' * 100)
            bundle.writestr('ffmpeg-9.0.2-essentials_build/bin/ffplay.exe', b'not extracted')
            bundle.writestr('ffmpeg-9.0.2-essentials_build/LICENSE', b'GPL text')
        linux = source / 'linux.tar.xz'
        with tarfile.open(linux, 'w:xz') as bundle:
            for name, data in (('ffmpeg-6.0.1-amd64-static/ffmpeg', b'\x7fELF' * 50),
                               ('ffmpeg-6.0.1-amd64-static/ffprobe', b'not extracted'),
                               ('ffmpeg-6.0.1-amd64-static/GPLv3.txt', b'GPLv3 text')):
                info = tarfile.TarInfo(name)
                info.size, info.mode = len(data), 0o755
                bundle.addfile(info, io.BytesIO(data))
        font = source / 'font.otf'
        font.write_bytes(b'OTTO' + b'\0' * 200)
        # 고정 정보는 복사본을 만들어 url(로컬 경로)·크기·해시만 가짜 파일 값으로 바꾼다.
        # archive·member·license 이름은 실제 값 그대로라 위 항목 이름과 맞아야 한다.
        builds = {key: dict(value) for key, value in prepare_ffmpeg.BUILDS.items()}
        for key, path in (('windows', win), ('linux', linux)):
            builds[key].update(url=str(path), bytes=path.stat().st_size, sha256=digest(path))
        fonts = dict(prepare_ffmpeg.FONT, url=str(font), bytes=font.stat().st_size, sha256=digest(font))
        self.fetched = []

        def fake_fetch(url, target, size, expected):
            # download_models.fetch_verified 와 같은 약속: 크기·해시가 맞을 때만 target 을 만든다.
            self.fetched.append(Path(url).name)
            data = Path(url).read_bytes()
            if len(data) != size or hashlib.sha256(data).hexdigest() != expected:
                raise RuntimeError('Downloaded file failed size/SHA256 verification.')
            target.write_bytes(data)

        for patcher in (mock.patch.object(prepare_ffmpeg, 'ROOT', self.app),
                        mock.patch.object(prepare_ffmpeg, 'BUILDS', builds),
                        mock.patch.object(prepare_ffmpeg, 'FONT', fonts),
                        mock.patch.object(prepare_ffmpeg, 'fetch_verified', fake_fetch)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.base = self.app / 'tools' / 'ffmpeg'

    def test_windows_extracts_only_ffmpeg_and_license_then_is_ready(self):
        """Windows 는 ffmpeg.exe 와 LICENSE 만 꺼내고 압축본·*.part 를 남기지 않으며, 준비된 뒤에는 다시 받지 않는다."""
        self.assertFalse(prepare_ffmpeg.ready('windows'))
        prepare_ffmpeg.prepare('windows')
        self.assertEqual((self.base / 'bin/ffmpeg.exe').read_bytes(), b'WIN-FFMPEG' * 100)
        self.assertEqual((self.base / 'LICENSE-windows.txt').read_bytes(), b'GPL text')
        self.assertFalse((self.base / 'bin/ffplay.exe').exists())
        self.assertFalse((self.base / prepare_ffmpeg.BUILDS['windows']['archive']).exists())  # 압축본은 지운다
        self.assertFalse(list(self.base.rglob('*.part')))
        record = json.loads((self.base / 'resource-windows.json').read_text(encoding='utf-8'))
        self.assertEqual(record['executable_bytes'], 1000)   # b'WIN-FFMPEG' 10바이트 × 100
        self.assertTrue(prepare_ffmpeg.ready('windows'))
        self.assertFalse(prepare_ffmpeg.ready('linux'))
        self.assertEqual(self.fetched, ['win.zip'])
        prepare_ffmpeg.prepare('windows')            # 이미 준비됨: 다시 받지 않는다
        self.assertEqual(self.fetched, ['win.zip'])

    def test_linux_carry_in_gets_executable_and_korean_font(self):
        """Linux 빌드는 실행 권한 있는 ffmpeg·라이선스·한글 글꼴을 준비하고, 글꼴이 빠지면 준비 안 됨으로 본다."""
        # Windows PC 에서 --platform linux 로 받아 반입하는 경우도 같은 함수다.
        prepare_ffmpeg.prepare('linux')
        executable = self.base / 'bin/ffmpeg'
        self.assertEqual(executable.read_bytes(), b'\x7fELF' * 50)
        if os.name != 'nt':
            self.assertTrue(os.access(executable, os.X_OK))
        self.assertTrue((self.base / 'fonts' / prepare_ffmpeg.FONT['name']).is_file())
        self.assertEqual((self.base / 'LICENSE-linux.txt').read_bytes(), b'GPLv3 text')
        self.assertTrue(prepare_ffmpeg.ready('linux'))
        self.assertEqual(self.fetched, ['linux.tar.xz', 'font.otf'])
        (self.base / 'fonts' / prepare_ffmpeg.FONT['name']).unlink()   # 글꼴이 빠지면 다시 준비한다
        self.assertFalse(prepare_ffmpeg.ready('linux'))
        prepare_ffmpeg.prepare('linux')
        self.assertTrue(prepare_ffmpeg.ready('linux'))

    def test_damaged_or_outdated_install_is_not_ready(self):
        """실행 파일 크기가 기록과 다르거나 고정 해시가 바뀌면 ready 가 False 라 다음 실행이 다시 준비한다."""
        prepare_ffmpeg.prepare('windows')
        executable = self.base / 'bin/ffmpeg.exe'
        executable.write_bytes(b'cut')                           # 덜 복사된 실행 파일
        self.assertFalse(prepare_ffmpeg.ready('windows'))
        prepare_ffmpeg.prepare('windows')
        self.assertTrue(prepare_ffmpeg.ready('windows'))
        prepare_ffmpeg.BUILDS['windows']['sha256'] = '0' * 64      # 고정 버전을 올리면 다시 받는다
        self.assertFalse(prepare_ffmpeg.ready('windows'))

    def test_bad_download_leaves_no_executable(self):
        """해시 검사에 실패한 내려받기는 실행 파일을 남기지 않고 RuntimeError 로 끝난다."""
        prepare_ffmpeg.BUILDS['windows']['sha256'] = '0' * 64
        with self.assertRaisesRegex(RuntimeError, 'SHA256'):
            prepare_ffmpeg.prepare('windows')
        self.assertFalse((self.base / 'bin/ffmpeg.exe').exists())
        self.assertFalse(prepare_ffmpeg.ready('windows'))

    def test_check_exit_codes_and_configured_ffmpeg(self):
        """--check 는 준비 안 됨 1·준비됨 0 이고, SUBTITLE_FFMPEG 를 직접 지정하면 이 PC 용 준비를 건너뛴다(0).

        시작 스크립트가 이 종료 코드로 FFmpeg 받기 여부를 정하므로 값이 바뀌면 안 된다.
        """
        target = prepare_ffmpeg.current_platform()
        with mock.patch.dict(os.environ, {'SUBTITLE_FFMPEG': ''}):
            self.assertEqual(prepare_ffmpeg.main(['--check']), 1)
            self.assertEqual(prepare_ffmpeg.main(['--check', '--platform', 'linux']), 1)
            prepare_ffmpeg.main(['--platform', target])
            self.assertEqual(prepare_ffmpeg.main(['--check']), 0)
        with mock.patch.dict(os.environ, {'SUBTITLE_FFMPEG': str(self.tmp / 'my-ffmpeg')}):
            self.assertEqual(prepare_ffmpeg.main(['--check', '--platform', 'linux']), 1)  # 반입 준비는 따로 본다
        shutil.rmtree(self.base)
        with mock.patch.dict(os.environ, {'SUBTITLE_FFMPEG': str(self.tmp / 'my-ffmpeg')}):
            self.assertEqual(prepare_ffmpeg.main(['--check']), 0)          # 직접 지정했으면 받지 않는다


class PinnedBuildTests(unittest.TestCase):
    """실제 고정 정보(BUILDS·FONT)와 시작 스크립트 순서를 파일 내용만으로 검사한다(내려받지 않음)."""

    def test_pins_are_https_hashes_and_members_inside_archive(self):
        """고정 주소는 https, 해시는 64자리, 크기는 10MB 초과이고 꺼낼 항목은 압축본 최상위 폴더 아래에 있다."""
        for build in prepare_ffmpeg.BUILDS.values():
            self.assertTrue(build['url'].startswith('https://') and build['url'].endswith(build['archive']))
            self.assertRegex(build['sha256'], r'^[0-9a-f]{64}$')
            self.assertGreater(build['bytes'], 10_000_000)
            stem = re.sub(r'\.(zip|tar\.xz)$', '', build['archive'])
            self.assertTrue(build['member'].startswith(stem + '/') and build['license'].startswith(stem + '/'))
        self.assertTrue(prepare_ffmpeg.FONT['url'].startswith('https://'))
        self.assertRegex(prepare_ffmpeg.FONT['sha256'], r'^[0-9a-f]{64}$')

    def test_launchers_prepare_ffmpeg_before_starting_the_app(self):
        """두 시작 스크립트 모두 run_windows.py 를 마지막으로 부르기 전에 FFmpeg 준비 검사를 한다."""
        for name in ('start_windows.bat', 'start_linux.sh'):
            text = (ROOT / name).read_text(encoding='utf-8')
            self.assertLess(text.index('prepare_ffmpeg.py --check'), text.rindex('run_windows.py'), name)


class RenderFontTests(unittest.TestCase):
    """MP4 렌더 때 받은 글꼴 폴더를 fontconfig 에 더하는 규칙(worker.render_environment, Settings.ffmpeg_fonts)."""

    def test_without_downloaded_fonts_ffmpeg_inherits_environment(self):
        """글꼴 폴더가 없으면 환경을 바꾸지 않고(None) fonts.conf 도 쓰지 않는다."""
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(render_environment(Path(folder), None))
            self.assertFalse((Path(folder) / 'fonts.conf').exists())

    def test_downloaded_fonts_are_added_with_system_config(self):
        """fonts.conf 는 시스템 설정을 include 하고 받은 글꼴 폴더를 XML 이스케이프해 더하며, PATH 는 그대로 넘긴다."""
        with tempfile.TemporaryDirectory() as folder:
            fonts = Path(folder) / 'a&b fonts'   # '&'·공백이 든 경로로 XML 이스케이프를 확인한다
            fonts.mkdir()
            env = render_environment(Path(folder), fonts)
            conf = Path(env['FONTCONFIG_FILE'])
            self.assertEqual(conf.parent, Path(folder).resolve())
            text = conf.read_text(encoding='utf-8')
            self.assertIn('<include ignore_missing="yes">/etc/fonts/fonts.conf</include>', text)
            self.assertIn(f"<dir>{str(fonts.resolve()).replace('&', '&amp;')}</dir>", text)
            self.assertEqual(env['PATH'], os.environ['PATH'])

    def test_font_folder_is_used_only_on_linux(self):
        """글꼴 폴더는 Linux 이고 폴더가 있을 때만 쓴다. Windows 는 시스템 글꼴을 쓰므로 언제나 None 이다."""
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'tools/ffmpeg/fonts').mkdir(parents=True)
            settings = config.Settings(root=Path(folder) / 'workspace')
            with mock.patch.object(config, 'ROOT', Path(folder)):
                with mock.patch.object(config.sys, 'platform', 'linux'):
                    self.assertEqual(settings.ffmpeg_fonts(), Path(folder) / 'tools/ffmpeg/fonts')
                with mock.patch.object(config.sys, 'platform', 'win32'):
                    self.assertIsNone(settings.ffmpeg_fonts())
            with mock.patch.object(config, 'ROOT', Path(folder) / 'empty'), \
                    mock.patch.object(config.sys, 'platform', 'linux'):
                self.assertIsNone(settings.ffmpeg_fonts())


if __name__ == '__main__':
    unittest.main()
