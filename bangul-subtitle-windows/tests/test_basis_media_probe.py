"""영상 검사(media_probe.probe)의 분기를 통제된 컨테이너 메타데이터로 고정한다. 사용자 파일은 쓰지 않는다.

업로드 단계에서 확장자·컨테이너 형식 불일치·영상/오디오 스트림 없음·길이 없음/음수/NaN·열기 실패를
각각 알맞은 한국어 오류로 거부하고, 컨테이너 길이가 없으면 영상 스트림(음성 파일은 오디오 스트림) 길이로 대신하는지 본다.
가짜 객체: container() 가 PyAV 컨테이너(format.name, duration[마이크로초], streams.video/audio)를 흉내 내고,
av.open 은 그 값을 그대로 돌려주는 nullcontext 로 바꾼다.
"""
from contextlib import nullcontext
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from backend.app.errors import DomainError
from backend.app.media_probe import probe


def container(*, format_name='mov,mp4', video=True, audio=True, duration=2_000_000,
              video_duration=50, time_base=.1):
    """PyAV 컨테이너 흉내. 기본값은 컨테이너 길이 2초, 영상 스트림 길이 50×0.1=5초."""
    stream = SimpleNamespace(duration=video_duration, time_base=time_base)
    return SimpleNamespace(format=SimpleNamespace(name=format_name), duration=duration,
                           streams=SimpleNamespace(video=[stream] if video else [],
                                                   audio=[object()] if audio else []))


class MediaProbeBasisTests(unittest.TestCase):
    def read(self, value, name='fixture.mp4'):
        with patch('backend.app.media_probe.av.open', return_value=nullcontext(value)):
            return probe(name)

    def test_unsupported_suffix(self):
        with self.assertRaisesRegex(DomainError, '확장자'):
            self.read(container(), 'fixture.invalid')

    def test_container_extension_mismatch(self):
        with self.assertRaisesRegex(DomainError, '일치하지 않습니다'):
            self.read(container(format_name='avi'))

    def test_missing_or_negative_container_duration_uses_video(self):
        for duration in (None, -1):
            with self.subTest(duration=duration):
                self.assertEqual(self.read(container(duration=duration)), 5)

    def test_audio_file_needs_no_video_and_measures_packets(self):
        packets = [SimpleNamespace(pts=2, duration=10), SimpleNamespace(pts=None, duration=0),
                   SimpleNamespace(pts=12, duration=20)]
        value = container(format_name='mp3', video=False, duration=2_000_000)
        value.streams.audio = [SimpleNamespace(duration=None, time_base=.1, start_time=2)]
        value.demux = lambda stream: iter(packets)
        # 머리의 2초(추정일 수 있음) 대신 패킷 끝(32) - 시작(2) = 30 × 0.1 = 3초
        self.assertAlmostEqual(self.read(value, 'lecture.mp3'), 3)
        # 패킷 시각이 없으면 컨테이너 길이, 그것도 없으면 오디오 스트림 길이를 쓴다
        value.demux = lambda stream: iter([])
        self.assertEqual(self.read(value, 'lecture.mp3'), 2)
        value.duration, value.streams.audio[0].duration = None, 40
        self.assertEqual(self.read(value, 'lecture.mp3'), 4)
        # 영상 확장자는 여전히 영상 스트림이 있어야 한다
        with self.assertRaisesRegex(DomainError, '영상 스트림이 없는'):
            self.read(container(video=False))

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


if __name__ == '__main__':
    unittest.main()
