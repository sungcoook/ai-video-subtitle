from contextlib import contextmanager
"""Actual audio envelopes, bounded resources and read-only waveform API."""
import hashlib
import tempfile
import threading
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.store import DomainError
from backend.app.waveforms import Waveforms, BINS, CACHE_SIZE
from test_media_probe import media_bytes


def signal_file(path):
    rate = 16000
    t = np.arange(rate * 2) / rate
    envelope = np.repeat([.1, .85, .35, .6], rate // 2)
    samples = (np.sin(2 * np.pi * 440 * t) * envelope * 32767).astype('<i2')
    with wave.open(str(path), 'wb') as wav:
        wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(rate)
        wav.writeframes(samples.tobytes())


class WaveformTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'actual-audio.wav'
        signal_file(self.path)
        self.job = {'id': 'audio', 'path': str(self.path), 'digest': 'fixture', 'duration': 2}
        self.service = Waveforms(); self.addCleanup(self.service.close)

    def test_actual_nonuniform_signal_and_source_preserved(self):
        before = hashlib.sha256(self.path.read_bytes()).hexdigest()
        data = self.service.get(self.job)
        peaks = np.array(data['peaks']).reshape(BINS, 2)
        self.assertEqual(data['duration'], 2)
        self.assertEqual(len(data['peaks']), 16384)
        self.assertTrue(np.isfinite(peaks).all())
        levels = [np.max(np.abs(part)) for part in np.array_split(peaks, 4)]
        for actual, expected in zip(levels, [.1, .85, .35, .6]): self.assertAlmostEqual(actual, expected, delta=.025)
        self.assertGreater(len(np.unique(peaks)), 100)
        self.assertEqual(before, hashlib.sha256(self.path.read_bytes()).hexdigest())

    def test_cache_does_not_decode_again_and_mtime_invalidates(self):
        first = self.service.get(self.job)
        with patch('backend.app.waveforms.av.open', side_effect=AssertionError('decoded again')):
            self.assertIs(self.service.get(self.job), first)
        import os
        stat = self.path.stat(); os.utime(self.path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1000000))
        self.assertIsNot(self.service.get(self.job), first)

    def test_memory_cache_is_bounded(self):
        for i in range(CACHE_SIZE + 2): self.service.get({**self.job, 'id': str(i)})
        self.assertEqual(len(self.service.cache), CACHE_SIZE)

    def test_busy_extractor_returns_429(self):
        self.service.lock.acquire()
        try:
            with self.assertRaises(DomainError) as error: self.service.get(self.job)
            self.assertEqual(error.exception.status, 429)
        finally: self.service.lock.release()

    def test_overlong_file_returns_fallback_error(self):
        with patch('backend.app.waveforms.av.open', side_effect=AssertionError('unbounded decode')):
            with self.assertRaises(DomainError) as error: self.service.get({**self.job, 'duration': 10801})
            self.assertEqual(error.exception.status, 422)
        self.assertFalse(self.service.lock.locked())

    def test_cancel_and_close_release_resources(self):
        cancelled = threading.Event(); cancelled.set()
        with self.assertRaises(DomainError) as error: self.service.get(self.job, cancelled)
        self.assertEqual(error.exception.status, 499)
        self.assertFalse(self.service.lock.locked())
        self.service.close()
        with self.assertRaises(DomainError): self.service.get(self.job)

    def test_video_only_and_corrupt_audio_fail_safely(self):
        path = Path(self.temp.name) / 'no-audio.mp4'; path.write_bytes(media_bytes(audio=False))
        with self.assertRaises(DomainError) as error: self.service.get({**self.job, 'path': str(path)})
        self.assertIn('오디오 트랙이 없는', str(error.exception))
        path.write_bytes(b'broken container')
        with self.assertRaises(DomainError) as error: self.service.get({**self.job, 'path': str(path)})
        self.assertEqual(error.exception.status, 422)

    def test_api_does_not_mutate_job_or_create_checkpoints(self):
        settings = Settings(root=Path(self.temp.name))
        with TestClient(create_app(settings, model_factory=lambda _: None)) as client:
            store = client.app.state.store
            store.register([dict(id='audio', path=self.path, name='audio.mp4', relative_path='audio.mp4', duration=2, digest='fixture')])
            before = store.job('audio')
            response = client.get('/api/videos/audio/waveform')
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(len(response.json()['peaks']), 16384)
            self.assertEqual(store.job('audio'), before)
            with store.connection() as db:
                self.assertEqual(db.execute('SELECT count(*) FROM inference_checkpoints').fetchone()[0], 0)
            self.assertEqual(client.get('/api/videos/missing/waveform').status_code, 404)

    def test_waveform_style_nonce_matches_strict_csp_and_changes_per_page(self):
        import re
        with TestClient(create_app(Settings(root=Path(self.temp.name)), model_factory=lambda _: None)) as client:
            first, second = client.get('/'), client.get('/')
            nonce = re.search(r'name="wave-style-nonce" content="([^"]+)"', first.text).group(1)
            self.assertIn("'nonce-" + nonce + "'", first.headers['Content-Security-Policy'])
            self.assertNotIn('unsafe-inline', first.headers['Content-Security-Policy'])
            self.assertNotIn(nonce, second.text)

    @contextmanager
    def export_client(self):
        settings = Settings(root=Path(self.temp.name))
        path = settings.root / 'fixture.mp4'; path.write_bytes(media_bytes())
        with TestClient(create_app(settings, model_factory=lambda _: None)) as client:
            store = client.app.state.store
            bid = store.register([dict(id='render', path=path, name=path.name, relative_path=path.name, duration=1.064, digest='fixture')])
            store.start(bid, 'turbo'); store.claim_job('render')
            store.complete('render', [dict(start=.1, end=.8, text='합성 자막입니다.')]); store.finish_batch(bid)
            headers = {'X-Workspace-Token': client.get('/api/config').json()['token']}
            row = store.result('render')['segments'][0]
            saved = client.put('/api/videos/render/subtitles', headers=headers,
                json={'revision': 0, 'changes': [{'id': row['id'], 'text': '저장한 자막입니다.'}]})
            self.assertEqual(saved.status_code, 200, saved.text)
            yield client, headers

    def test_existing_exports_and_editing_without_ffmpeg(self):
        with self.export_client() as (client, headers):
            self.assertEqual(client.get('/api/videos/render/waveform').status_code, 200)
            for fmt in ('txt', 'srt', 'vtt', 'smi'):
                response = client.get('/api/videos/render/download?format=' + fmt)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertIn('저장한 자막'.encode(), response.content)

    def test_existing_mp4_render(self):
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


if __name__ == '__main__': unittest.main()
