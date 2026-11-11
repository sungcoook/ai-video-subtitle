"""prepare_ffmpeg.py(설치 단계 FFmpeg 받기)와 Linux 렌더 글꼴 설정(worker.render_environment)을 검사한다.

진짜 FFmpeg 를 받지 않는다. 고정 정보(BUILDS·FONT)를 가짜 압축본의 크기·SHA256 으로 바꾸고,
fetch_verified 대신 로컬 파일을 복사하며 같은 크기·해시 검사를 하는 함수를 쓴다.
"""
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import prepare_ffmpeg  # noqa: E402
from backend.app import config  # noqa: E402
from backend.app.worker import render_environment  # noqa: E402


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class PrepareFfmpegTests(unittest.TestCase):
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
        self.assertFalse(prepare_ffmpeg.ready('windows'))
        prepare_ffmpeg.prepare('windows')
        self.assertEqual((self.base / 'bin/ffmpeg.exe').read_bytes(), b'WIN-FFMPEG' * 100)
        self.assertEqual((self.base / 'LICENSE-windows.txt').read_bytes(), b'GPL text')
        self.assertFalse((self.base / 'bin/ffplay.exe').exists())
        self.assertFalse((self.base / prepare_ffmpeg.BUILDS['windows']['archive']).exists())  # 압축본은 지운다
        self.assertFalse(list(self.base.rglob('*.part')))
        record = json.loads((self.base / 'resource-windows.json').read_text(encoding='utf-8'))
        self.assertEqual(record['executable_bytes'], 1000)
        self.assertTrue(prepare_ffmpeg.ready('windows'))
        self.assertFalse(prepare_ffmpeg.ready('linux'))
        self.assertEqual(self.fetched, ['win.zip'])
        prepare_ffmpeg.prepare('windows')            # 이미 준비됨: 다시 받지 않는다
        self.assertEqual(self.fetched, ['win.zip'])

    def test_linux_carry_in_gets_executable_and_korean_font(self):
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
        prepare_ffmpeg.prepare('windows')
        executable = self.base / 'bin/ffmpeg.exe'
        executable.write_bytes(b'cut')                           # 덜 복사된 실행 파일
        self.assertFalse(prepare_ffmpeg.ready('windows'))
        prepare_ffmpeg.prepare('windows')
        self.assertTrue(prepare_ffmpeg.ready('windows'))
        prepare_ffmpeg.BUILDS['windows']['sha256'] = '0' * 64      # 고정 버전을 올리면 다시 받는다
        self.assertFalse(prepare_ffmpeg.ready('windows'))

    def test_bad_download_leaves_no_executable(self):
        prepare_ffmpeg.BUILDS['windows']['sha256'] = '0' * 64
        with self.assertRaisesRegex(RuntimeError, 'SHA256'):
            prepare_ffmpeg.prepare('windows')
        self.assertFalse((self.base / 'bin/ffmpeg.exe').exists())
        self.assertFalse(prepare_ffmpeg.ready('windows'))

    def test_check_exit_codes_and_configured_ffmpeg(self):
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
    def test_pins_are_https_hashes_and_members_inside_archive(self):
        for build in prepare_ffmpeg.BUILDS.values():
            self.assertTrue(build['url'].startswith('https://') and build['url'].endswith(build['archive']))
            self.assertRegex(build['sha256'], r'^[0-9a-f]{64}$')
            self.assertGreater(build['bytes'], 10_000_000)
            stem = re.sub(r'\.(zip|tar\.xz)$', '', build['archive'])
            self.assertTrue(build['member'].startswith(stem + '/') and build['license'].startswith(stem + '/'))
        self.assertTrue(prepare_ffmpeg.FONT['url'].startswith('https://'))
        self.assertRegex(prepare_ffmpeg.FONT['sha256'], r'^[0-9a-f]{64}$')

    def test_launchers_prepare_ffmpeg_before_starting_the_app(self):
        for name in ('start_windows.bat', 'start_linux.sh'):
            text = (ROOT / name).read_text(encoding='utf-8')
            self.assertLess(text.index('prepare_ffmpeg.py --check'), text.rindex('run_windows.py'), name)


class RenderFontTests(unittest.TestCase):
    def test_without_downloaded_fonts_ffmpeg_inherits_environment(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(render_environment(Path(folder), None))
            self.assertFalse((Path(folder) / 'fonts.conf').exists())

    def test_downloaded_fonts_are_added_with_system_config(self):
        with tempfile.TemporaryDirectory() as folder:
            fonts = Path(folder) / 'a&b fonts'
            fonts.mkdir()
            env = render_environment(Path(folder), fonts)
            conf = Path(env['FONTCONFIG_FILE'])
            self.assertEqual(conf.parent, Path(folder).resolve())
            text = conf.read_text(encoding='utf-8')
            self.assertIn('<include ignore_missing="yes">/etc/fonts/fonts.conf</include>', text)
            self.assertIn(f"<dir>{str(fonts.resolve()).replace('&', '&amp;')}</dir>", text)
            self.assertEqual(env['PATH'], os.environ['PATH'])

    def test_font_folder_is_used_only_on_linux(self):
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
