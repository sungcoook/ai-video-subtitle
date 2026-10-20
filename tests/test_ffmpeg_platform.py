import unittest
from unittest.mock import patch
from backend.app.config import Settings, ROOT


class FFmpegPlatformTests(unittest.TestCase):
    def test_windows_bundle_is_never_selected_on_linux(self):
        with patch.dict('os.environ', {}, clear=True), patch('backend.app.config.sys.platform', 'linux'), \
                patch('pathlib.Path.is_file', return_value=True), \
                patch('backend.app.config.shutil.which', return_value='/usr/bin/ffmpeg'):
            self.assertEqual(Settings().ffmpeg(), '/usr/bin/ffmpeg')

    def test_windows_keeps_existing_bundle_priority(self):
        with patch.dict('os.environ', {}, clear=True), patch('backend.app.config.sys.platform', 'win32'), patch('pathlib.Path.is_file', return_value=True), \
                patch('backend.app.config.shutil.which', return_value='path-ffmpeg'):
            self.assertEqual(Settings().ffmpeg(), str(ROOT / 'tools/ffmpeg/bin/ffmpeg.exe'))

    def test_missing_explicit_override_does_not_fall_back(self):
        with patch.dict('os.environ', {'SUBTITLE_FFMPEG':'missing-ffmpeg'}), \
                patch('pathlib.Path.is_file', return_value=False):
            self.assertIsNone(Settings().ffmpeg())
