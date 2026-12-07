"""파형(Waveforms)이 실제 음성 세기를 반영하고, 자원 사용이 제한되며, 파형 API 가 읽기 전용인지 고정한다.

- 구간별 세기가 다른 실제 WAV 의 파형 봉우리가 그 세기를 따라가고, 원본 파일은 바뀌지 않는다.
- 같은 파일은 다시 디코딩하지 않고(캐시), 수정 시각이 바뀌면 새로 만든다. 캐시 개수는 CACHE_SIZE 로 제한한다.
- 만든 파형은 체크포인트 폴더에 저장해 서버를 다시 켜도 디코딩 없이 쓴다.
- 동시에 하나만 추출하며(바쁘면 429), 너무 긴 영상은 디코딩 전에 422, 취소는 499, 닫은 뒤에는 거부한다.
- 디코딩은 자식 프로세스가 한다. release·취소는 자식을 끝내 영상 파일을 놓게 한다.
- 오디오 없음·손상 파일은 안전한 오류로 끝나고, 파형 API 는 작업 상태·체크포인트를 바꾸지 않는다.
- 파형 스타일 nonce 가 엄격한 CSP 와 맞고 페이지마다 바뀐다. FFmpeg 없이도 자막 내보내기·편집은 된다.
가짜 객체: 실제 WAV·MP4 를 만들어 쓴다. 디코딩이 일어나면 안 되는 곳은 subprocess.Popen 을 AssertionError 로 막고,
  release 검사는 child_command 를 '영상 파일을 연 채 기다리는 자식'으로 바꿔 끼운다.
- 같은 영상의 두 번째 요청은 진행 중인 추출 결과를 함께 받는다. 저장본 없는 영상은 낮은 우선순위로 미리 만들고(backfill),
  화면 요청이 오면 미리 만들기를 멈추고(499) 화면 요청을 먼저 처리한다.
fixture: signal_file·write_wav(합성 WAV), test_media_probe.media_bytes(합성 MP4), support.store_fixtures.register_videos.
  미리 만들기 검사는 BACKFILL_SCAN_SECONDS·BACKFILL_RETRY_SECONDS 를 0.01초로 줄여 기다림을 없앤다.
실행(bangul-subtitle-windows 에서): .venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_waveforms.py"
  support·test_media_probe 를 import 하므로 discover 형식으로 돌린다. 자식 프로세스를 띄우므로 수십 초 걸릴 수 있다.
  MP4 렌더 검사는 FFmpeg 가 없으면 건너뛴다. 전체 검사는 scripts/test.ps1.
"""
from contextlib import contextmanager
import hashlib
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from backend.app import waveforms
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.errors import DomainError
from backend.app.waveforms import Waveforms, BINS, CACHE_SIZE
from support.store_fixtures import register_videos
from test_media_probe import media_bytes


def signal_file(path, levels=(.1, .85, .35, .6)):
    """2초 440Hz 사인파 WAV. 0.5초마다 세기가 levels 순서로 바뀐다(기본 .1 → .85 → .35 → .6)."""
    rate = 16000
    seconds = np.arange(rate * 2) / rate
    envelope = np.repeat(levels, rate // 2)
    write_wav(path, np.sin(2 * np.pi * 440 * seconds) * envelope, rate)


def write_wav(path, values, rate):
    """-1~1 실수 샘플을 16비트 mono WAV 로 쓴다(범위 밖은 잘라 클리핑을 흉내 낸다)."""
    samples = (np.clip(values, -1, 1) * 32767).astype('<i2')
    with wave.open(str(path), 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(samples.tobytes())


class WaveformTests(unittest.TestCase):
    """waveforms.Waveforms 의 파형 계산·캐시·저장본·동시 실행 제한·미리 만들기와 파형 API·CSP·내보내기를 검사한다."""

    def setUp(self):
        """세기가 0.5초마다 바뀌는 2초 WAV 를 임시 폴더에 만들고, 저장 폴더 없는 Waveforms 서비스를 준비한다(정리 때 close)."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'actual-audio.wav'
        signal_file(self.path)
        self.job = {'id': 'audio', 'path': str(self.path), 'digest': 'fixture', 'duration': 2}
        self.service = Waveforms()
        self.addCleanup(self.service.close)

    def test_actual_nonuniform_signal_and_source_preserved(self):
        """파형은 BINS(8192)개 [-v, v] 쌍(16384개 값, version 2)이고, 네 구간의 높이가 실제 세기 비율을 따르며 원본 파일은 그대로다."""
        before = hashlib.sha256(self.path.read_bytes()).hexdigest()
        data = self.service.get(self.job)
        peaks = np.array(data['peaks']).reshape(BINS, 2)
        self.assertEqual(data['duration'], 2)
        self.assertEqual(len(data['peaks']), 16384)
        self.assertEqual(data['version'], 2)
        self.assertTrue(np.isfinite(peaks).all())
        np.testing.assert_allclose(peaks[:, 0], -peaks[:, 1])   # 음량 [-v, v] 쌍
        levels = [np.max(np.abs(part)) for part in np.array_split(peaks, 4)]
        # 가장 큰 구간(.85)을 1 로 맞춘 비율: 세기 / .85
        for actual, expected in zip(levels, np.array([.1, .85, .35, .6]) / .85):
            self.assertAlmostEqual(actual, expected, delta=.025)
        self.assertGreater(len(np.unique(peaks)), 100)
        self.assertEqual(before, hashlib.sha256(self.path.read_bytes()).hexdigest())

    def test_brief_full_scale_peaks_do_not_fill_the_height(self):
        """크게 녹음돼 잘린 강의처럼 칸마다 짧은 최대치 봉우리가 있어도, 높이는 칸의 평균 음량을 따른다(사각형 방지).

        1kHz 소리를 4배로 키워 잘랐다. 앞 절반은 4ms 마다 0.5ms 짧은 소리(칸 하나 ≈ 3.9ms), 뒤 절반은 계속 큰 소리.
        최소·최대 봉우리 방식이었다면 앞·뒤 모두 높이 1.0(전부 꽉 찬 사각형)이었다.
        """
        rate, seconds = 16000, 32
        tone = 4 * np.sin(2 * np.pi * 1000 * np.arange(rate * seconds) / rate)
        half = len(tone) // 2
        tone[:half] *= (np.arange(half) % 64) < 8
        write_wav(self.path, tone, rate)
        peaks = np.array(self.service.get({**self.job, 'duration': seconds})['peaks']).reshape(BINS, 2)
        front, back = np.array_split(peaks[:, 1], 2)
        self.assertGreater(np.median(back), .9)
        self.assertLess(np.median(front), .75)
        self.assertLess((peaks[:, 1] >= .8).mean(), .6)

    def test_release_stops_running_extraction_and_blocks_new_ones(self):
        """작업 초기화 전 release: 그 폴더 영상의 추출을 멈춰 파일을 놓게 하고(499), 새 추출은 막는다(422).
        다른 폴더 영상은 그대로 추출된다. 추출이 파일을 연 채면 Windows 가 폴더를 옮기지 못했다."""
        opened = Path(self.temp.name) / 'child-opened'
        # 영상 파일을 연 뒤 표시 파일을 만들고 오래 기다리는 자식(실제 디코딩 대신)
        holding = [sys.executable, '-c', 'import sys, time; handle = open(sys.argv[1], "rb"); '
                   'open(sys.argv[2], "w").close(); time.sleep(60)', str(self.path), str(opened)]
        outcome = {}

        def extract():
            """다른 스레드에서 파형을 요청하고, DomainError 가 나면 그 상태 코드를 outcome 에 남긴다."""
            try:
                self.service.get(self.job)
            except DomainError as exc:
                outcome['status'] = exc.status

        with patch('backend.app.waveforms.child_command', return_value=holding):
            worker = threading.Thread(target=extract)
            worker.start()
            deadline = time.monotonic() + 10
            while not opened.exists() and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertTrue(opened.exists())
            self.assertTrue(self.service.release([self.path]))
            worker.join(5)
        self.assertEqual(outcome['status'], 499)
        # 자식이 끝나 파일 핸들이 닫혔으므로 옮길 수 있다(Windows 는 열린 파일 이름을 못 바꾼다).
        self.path.rename(self.path.with_suffix('.moved'))
        self.path.with_suffix('.moved').rename(self.path)
        self.assertIsNone(self.service.active)
        self.assertFalse(self.service.lock.locked())
        with self.assertRaises(DomainError) as blocked:
            self.service.get(self.job)
        self.assertEqual(blocked.exception.status, 422)
        other = Path(self.temp.name) / 'other' / 'audio.wav'
        other.parent.mkdir()
        signal_file(other)
        self.assertEqual(len(self.service.get({**self.job, 'id': 'other', 'path': str(other)})['peaks']), 16384)

    def test_same_video_request_waits_for_the_running_extraction(self):
        """새로고침·두 번째 탭: 같은 영상을 이미 추출 중이면 429 대신 그 결과를 받는다. 다른 영상은 여전히 429."""
        slow = [sys.executable, '-c', f'import sys, time; time.sleep(1); sys.stdout.buffer.write(bytes({8 * BINS}))']
        results = {}
        with patch('backend.app.waveforms.child_command', return_value=slow):
            first = threading.Thread(target=lambda: results.setdefault('first', self.service.get(self.job)))
            first.start()
            deadline = time.monotonic() + 5
            while self.service.active is None and time.monotonic() < deadline:
                time.sleep(.01)
            other = Path(self.temp.name) / 'other.wav'
            signal_file(other)
            with self.assertRaises(DomainError) as busy:
                self.service.get({**self.job, 'id': 'other', 'path': str(other)})
            self.assertEqual(busy.exception.status, 429)
            second = self.service.get(self.job)
            first.join(5)
        self.assertIs(second, results['first'])
        self.assertFalse(self.service.lock.locked())

    def test_silent_audio_is_flat_and_finite(self):
        """무음은 NaN·무한대 없이 모두 0 인 평평한 파형이 된다."""
        signal_file(self.path, levels=(0, 0, 0, 0))
        peaks = np.array(self.service.get(self.job)['peaks'])
        self.assertTrue(np.isfinite(peaks).all())
        self.assertEqual(np.abs(peaks).max(), 0)

    def test_cache_does_not_decode_again_and_mtime_invalidates(self):
        """같은 파일의 두 번째 요청은 디코딩 자식을 띄우지 않고 같은 객체를 주며, 수정 시각이 바뀌면 새로 만든다."""
        first = self.service.get(self.job)
        with patch('backend.app.waveforms.subprocess.Popen', side_effect=AssertionError('decoded again')):
            self.assertIs(self.service.get(self.job), first)
        stat = self.path.stat()
        os.utime(self.path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1000000))
        self.assertIsNot(self.service.get(self.job), first)

    def test_saved_waveform_is_reused_after_restart_without_decoding(self):
        """서버를 다시 켜도(새 Waveforms) 저장한 파형을 바로 쓴다. 예전에는 메모리 캐시뿐이라 '오디오 추출 중'에서
        다시 디코딩을 기다렸다. 원본 해시가 다르거나 파일이 손상됐으면 저장본을 쓰지 않고 다시 만든다."""
        root = Path(self.temp.name) / 'checkpoints'
        job = {**self.job, 'digest': 'b' * 64}
        first = Waveforms(root).get(job)
        saved = root / 'audio' / f'waveform-{"b" * 64}.npy'
        self.assertTrue(saved.is_file())
        restarted = Waveforms(root)
        with patch('backend.app.waveforms.subprocess.Popen', side_effect=AssertionError('decoded again')):
            again = restarted.get(job)
        self.assertEqual(again['peaks'], first['peaks'])   # 저장본도 모양이 똑같다
        self.assertEqual(again['duration'], first['duration'])
        with patch('backend.app.waveforms.subprocess.Popen', side_effect=OSError('decoded')) as decode:
            with self.assertRaises(DomainError):   # 다른 원본(해시)이면 저장본을 쓰지 않고 디코딩한다
                Waveforms(root).get({**job, 'digest': 'c' * 64})
        self.assertTrue(decode.called)
        saved.write_bytes(b'broken')
        self.assertEqual(len(Waveforms(root).get(job)['peaks']), 16384)   # 손상본은 버리고 다시 만들어 저장
        self.assertEqual(np.load(saved).shape, (BINS,))

    def test_backfill_saves_missing_waveforms_once_and_skips_unusable_files(self):
        """저장본 없는 영상만 낮은 우선순위로 만들어 저장한다. 만들 수 없는 영상은 다시 시도하지 않고, 멈출 때 스레드도 끝난다."""
        root = Path(self.temp.name) / 'checkpoints'
        done = {**self.job, 'digest': 'b' * 64}
        already = {**self.job, 'id': 'already', 'digest': 'c' * 64}
        Waveforms(root).get(already)
        missing = {**self.job, 'id': 'missing', 'path': str(Path(self.temp.name) / 'none.wav')}
        service = Waveforms(root)
        spawned, scans = [], []

        def jobs():
            """미리 만들기 대상 목록 대역. 저장본 있는 영상·없는 파일·저장본 없는 영상을 돌려주고 검사 횟수를 센다."""
            scans.append(1)
            return [already, missing, done]

        real = subprocess.Popen

        def popen(command, **options):
            """subprocess.Popen 을 감싸 자식 생성 옵션(creationflags, 낮은 우선순위 확인용)을 남기고 실제로 띄운다."""
            spawned.append(options['creationflags'])
            return real(command, **options)

        saved = root / 'audio' / f'waveform-{"b" * 64}.npy'
        with patch('backend.app.waveforms.BACKFILL_SCAN_SECONDS', .01),                 patch('backend.app.waveforms.subprocess.Popen', side_effect=popen):
            service.start_backfill(jobs)
            deadline = time.monotonic() + 30
            while not saved.is_file() and time.monotonic() < deadline:
                time.sleep(.01)
            count = len(scans)
            while len(scans) < count + 3 and time.monotonic() < deadline:   # 몇 번 더 검사해도 다시 만들지 않는다
                time.sleep(.01)
            service.close()
        self.assertFalse(service.thread.is_alive())
        self.assertEqual(np.load(saved).shape, (BINS,))
        self.assertEqual(len(spawned), 1)
        self.assertTrue(spawned[0] & getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)
                        or not hasattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS'))
        self.assertFalse(service.cache)   # 미리 만들기는 메모리 캐시를 밀어내지 않는다

    def test_backfill_survives_errors_and_retries_only_busy_videos(self):
        """목록 조회 실패·예상 못 한 오류에도 스레드가 죽지 않는다. 바빴던 영상(429)만 다음 검사에서 다시 만든다."""
        service = Waveforms(Path(self.temp.name) / 'checkpoints')
        scans, attempts = [], []
        videos = [{**self.job, 'id': 'busy'}, {**self.job, 'id': 'broken'}]

        def jobs():
            """미리 만들기 대상 목록 대역. 첫 검사만 OSError 를 내고 그 뒤는 busy·broken 두 영상을 돌려준다."""
            scans.append(1)
            if len(scans) == 1:
                raise OSError('목록 조회 실패')
            return videos

        def get(job, background=False):
            """Waveforms.get 대역. broken 은 늘 RuntimeError, busy 는 첫 시도만 429 를 내고 그 뒤 성공한다."""
            attempts.append(job['id'])
            if job['id'] == 'broken':
                raise RuntimeError('예상 못 한 오류')
            if attempts.count('busy') == 1:
                raise DomainError('다른 파형을 준비 중', 429)

        with patch('backend.app.waveforms.BACKFILL_SCAN_SECONDS', .01), \
                patch('backend.app.waveforms.BACKFILL_RETRY_SECONDS', .01), \
                patch.object(service, 'get', side_effect=get), self.assertLogs(level='ERROR'):
            service.start_backfill(jobs)
            deadline = time.monotonic() + 10
            while (attempts.count('busy') < 2 or len(scans) < 5) and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertTrue(service.thread.is_alive())
            service.close()
        self.assertFalse(service.thread.is_alive())
        self.assertEqual(attempts.count('busy'), 2)     # 성공한 뒤로는 다시 만들지 않는다
        self.assertEqual(attempts.count('broken'), 1)   # 예상 못 한 오류도 반복하지 않는다

    def test_screen_request_stops_backfill_and_is_answered_first(self):
        """미리 만들기가 돌아도 화면 요청은 429 없이 바로 처리된다(같은 영상이어도). 멈춘 미리 만들기는 499 로 끝난다."""
        other = Path(self.temp.name) / 'other.wav'
        signal_file(other)
        slow = [sys.executable, '-c', 'import time; time.sleep(60)']
        real = waveforms.child_command
        for request in ({**self.job, 'id': 'other', 'path': str(other)}, self.job):
            service = Waveforms()
            self.addCleanup(service.close)
            outcome = []

            def backfill():
                """미리 만들기(background=True)로 self.job 파형을 요청하고, 멈춰서 난 오류 상태 코드를 outcome 에 남긴다."""
                try:
                    service.get(self.job, background=True)
                except DomainError as exc:
                    outcome.append(exc.status)

            started = threading.Event()

            def command(path, duration):
                """child_command 대역. 첫 호출(미리 만들기)에는 60초 기다리는 자식을, 그 뒤(화면 요청)에는 실제 디코딩 명령을 준다."""
                if not started.is_set():
                    started.set()
                    return slow
                return real(path, duration)

            with patch('backend.app.waveforms.child_command', side_effect=command):
                thread = threading.Thread(target=backfill)
                thread.start()
                deadline = time.monotonic() + 5
                while not service.background_active and time.monotonic() < deadline:
                    time.sleep(.01)
                began = time.monotonic()
                result = service.get(request)
                thread.join(5)
            self.assertLess(time.monotonic() - began, 30)
            self.assertEqual(len(result['peaks']), 2 * BINS)
            self.assertEqual(outcome, [499])
            self.assertFalse(service.lock.locked())
            with self.assertRaises(DomainError) as busy:   # 미리 만들기는 다른 추출을 멈추게 하지 않는다
                with service.lock:
                    service.get({**self.job, 'id': 'third'}, background=True)
            self.assertEqual(busy.exception.status, 429)

    def test_memory_cache_is_bounded(self):
        """서로 다른 영상 CACHE_SIZE + 2 개를 요청해도 메모리 캐시는 CACHE_SIZE 개를 넘지 않는다."""
        for index in range(CACHE_SIZE + 2):
            self.service.get({**self.job, 'id': str(index)})
        self.assertEqual(len(self.service.cache), CACHE_SIZE)

    def test_busy_extractor_returns_429(self):
        """다른 추출이 잠금을 쥐고 있으면 기다리지 않고 429 로 거절한다(요청 스레드가 쌓이지 않게)."""
        self.service.lock.acquire()
        try:
            with self.assertRaises(DomainError) as error:
                self.service.get(self.job)
            self.assertEqual(error.exception.status, 429)
        finally:
            self.service.lock.release()

    def test_overlong_file_returns_fallback_error(self):
        """5시간(MAX_DURATION)을 넘는 영상은 디코딩을 시작하지 않고 422 로 거절하며 잠금을 남기지 않는다."""
        with patch('backend.app.waveforms.subprocess.Popen', side_effect=AssertionError('unbounded decode')):
            with self.assertRaises(DomainError) as error:
                self.service.get({**self.job, 'duration': 5 * 3600 + 1})
            self.assertEqual(error.exception.status, 422)
        self.assertFalse(self.service.lock.locked())

    def test_cancel_and_close_release_resources(self):
        """이미 취소된 요청은 499 이고 잠금을 놓으며, close 한 서비스는 새 요청을 거부한다."""
        cancelled = threading.Event()
        cancelled.set()
        with self.assertRaises(DomainError) as error:
            self.service.get(self.job, cancelled)
        self.assertEqual(error.exception.status, 499)
        self.assertFalse(self.service.lock.locked())
        self.service.close()
        with self.assertRaises(DomainError):
            self.service.get(self.job)

    def test_video_only_and_corrupt_audio_fail_safely(self):
        """오디오 트랙 없는 MP4 는 안내 문구가 있는 오류, 손상 파일은 422 로 끝난다(서버 오류 500 이 아님)."""
        path = Path(self.temp.name) / 'no-audio.mp4'
        path.write_bytes(media_bytes(audio=False))
        with self.assertRaises(DomainError) as error:
            self.service.get({**self.job, 'path': str(path)})
        self.assertIn('오디오 트랙이 없는', str(error.exception))
        path.write_bytes(b'broken container')
        with self.assertRaises(DomainError) as error:
            self.service.get({**self.job, 'path': str(path)})
        self.assertEqual(error.exception.status, 422)

    def test_api_does_not_mutate_job_or_create_checkpoints(self):
        """GET /api/videos/{id}/waveform 은 작업 행을 바꾸지 않고 인식 체크포인트도 만들지 않으며, 없는 영상은 404 다."""
        settings = Settings(root=Path(self.temp.name))
        with TestClient(create_app(settings, model_factory=lambda _: None)) as client:
            store = client.app.state.store
            store.register([dict(id='audio', path=self.path, name='audio.mp4', relative_path='audio.mp4',
                                 duration=2, digest='fixture')])
            before = store.job('audio')
            response = client.get('/api/videos/audio/waveform')
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(len(response.json()['peaks']), 16384)
            self.assertEqual(store.job('audio'), before)
            with store.connection() as db:
                self.assertEqual(db.execute('SELECT count(*) FROM inference_checkpoints').fetchone()[0], 0)
            self.assertEqual(client.get('/api/videos/missing/waveform').status_code, 404)

    def test_waveform_style_nonce_matches_strict_csp_and_changes_per_page(self):
        """화면의 wave-style-nonce 가 CSP style nonce 와 같고 unsafe-inline 이 없으며, 페이지를 열 때마다 바뀐다."""
        with TestClient(create_app(Settings(root=Path(self.temp.name)), model_factory=lambda _: None)) as client:
            first, second = client.get('/'), client.get('/')
            nonce = re.search(r'name="wave-style-nonce" content="([^"]+)"', first.text).group(1)
            self.assertIn("'nonce-" + nonce + "'", first.headers['Content-Security-Policy'])
            self.assertNotIn('unsafe-inline', first.headers['Content-Security-Policy'])
            self.assertNotIn(nonce, second.text)

    @contextmanager
    def export_client(self):
        """완료된 작업 하나에 수정본(revision 1)을 저장한 상태의 클라이언트와 인증 헤더를 준다."""
        settings = Settings(root=Path(self.temp.name))
        path = settings.root / 'fixture.mp4'
        path.write_bytes(media_bytes())
        with TestClient(create_app(settings, model_factory=lambda _: None)) as client:
            store = client.app.state.store
            batch_id = register_videos(store, path, {'render': path.name}, digest='fixture', duration=1.064)
            store.claim_job('render')
            store.complete('render', [dict(start=.1, end=.8, text='합성 자막입니다.')])
            store.finish_batch(batch_id)
            headers = {'X-Workspace-Token': client.get('/api/config').json()['token']}
            row = store.result('render')['segments'][0]
            saved = client.put('/api/videos/render/subtitles', headers=headers,
                               json={'revision': 0, 'changes': [{'id': row['id'], 'text': '저장한 자막입니다.'}]})
            self.assertEqual(saved.status_code, 200, saved.text)
            yield client, headers

    def test_existing_exports_and_editing_without_ffmpeg(self):
        """FFmpeg 없이도 파형과 저장한 수정본의 자막 내보내기(txt·srt·vtt·smi)가 된다."""
        with self.export_client() as (client, headers):
            self.assertEqual(client.get('/api/videos/render/waveform').status_code, 200)
            for subtitle_format in ('txt', 'srt', 'vtt', 'smi'):
                response = client.get('/api/videos/render/download?format=' + subtitle_format)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertIn('저장한 자막'.encode(), response.content)

    def test_existing_mp4_render(self):
        """FFmpeg 가 있을 때만 수정본(revision 1)으로 MP4 렌더를 만들어 내려받을 수 있는지 본다(없으면 건너뜀)."""
        if not Settings(root=Path(self.temp.name)).ffmpeg():
            self.skipTest('FFmpeg runtime unavailable')
        with self.export_client() as (client, headers):
            response = client.post('/api/videos/render/render', headers=headers, json={'revision': 1})
            self.assertEqual(response.status_code, 200, response.text)
            client.app.state.worker.queue.join()
            render = client.get('/api/renders/' + response.json()['id']).json()
            self.assertEqual(render['state'], 'completed', render)
            result = client.get('/api/renders/' + render['id'] + '/download')
            self.assertEqual(result.status_code, 200)
            self.assertIn(b'ftyp', result.content[:32])


if __name__ == '__main__':
    unittest.main()
