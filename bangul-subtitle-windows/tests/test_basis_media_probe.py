"""Media probe paths with controlled container metadata, no user files."""
from contextlib import nullcontext
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from backend.app.errors import DomainError
from backend.app.media_probe import NO_AUDIO_MESSAGE, probe


def container(*, format_name='mov,mp4', video=True, audio=True, duration=2_000_000,
              video_duration=50, time_base=.1):
    stream = SimpleNamespace(duration=video_duration, time_base=time_base)
    return SimpleNamespace(format=SimpleNamespace(name=format_name), duration=duration,
                           streams=SimpleNamespace(video=[stream] if video else [],
                                                   audio=[object()] if audio else []))


class MediaProbeBasisTests(unittest.TestCase):
    def read(self, value, name='fixture.mp4'):
        with patch('backend.app.media_probe.av.open', return_value=nullcontext(value)):
            return probe(name)

    def test_valid_container_duration(self):
        self.assertEqual(self.read(container()), 2)

    def test_unsupported_suffix(self):
        with self.assertRaisesRegex(DomainError, '확장자'):
            self.read(container(), 'fixture.invalid')

    def test_container_extension_mismatch(self):
        with self.assertRaisesRegex(DomainError, '일치하지 않습니다'):
            self.read(container(format_name='avi'))

    def test_missing_video(self):
        with self.assertRaisesRegex(DomainError, '영상 스트림'):
            self.read(container(video=False))

    def test_missing_audio(self):
        with self.assertRaises(DomainError) as caught:
            self.read(container(audio=False))
        self.assertEqual(str(caught.exception), NO_AUDIO_MESSAGE)

    def test_missing_or_negative_container_duration_uses_video(self):
        for duration in (None, -1):
            with self.subTest(duration=duration):
                self.assertEqual(self.read(container(duration=duration)), 5)

    def test_missing_both_durations(self):
        with self.assertRaisesRegex(DomainError, '영상 길이'):
            self.read(container(duration=None, video_duration=None))

    def test_negative_video_duration(self):
        with self.assertRaisesRegex(DomainError, '영상 길이'):
            self.read(container(duration=None, video_duration=-1))

    def test_nonfinite_duration(self):
        for duration in (float('nan'), float('inf')):
            with self.subTest(duration=duration), self.assertRaisesRegex(DomainError, '영상 길이'):
                self.read(container(duration=duration))

    def test_open_error_has_media_error(self):
        with patch('backend.app.media_probe.av.open', side_effect=OSError('fixture')):
            with self.assertRaisesRegex(DomainError, '손상된 영상'):
                probe('fixture.mp4')


if __name__ == '__main__':
    unittest.main()
