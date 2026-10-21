"""Real container fixtures for missing-audio uploads and historical retries."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import av
import numpy as np
from fastapi.testclient import TestClient

from backend.app.checkpoints import Checkpoints
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.media_probe import NO_AUDIO_MESSAGE, probe
from backend.app.worker import Worker


def media_bytes(*, video=True, audio=True):
    buffer = io.BytesIO()
    with av.open(buffer, 'w', format='mp4') as output:
        audio_stream = output.add_stream('aac', rate=16000) if audio else None
        if audio_stream is not None:
            audio_stream.layout = 'mono'
        if video:
            stream = output.add_stream('mpeg4', rate=10)
            stream.width, stream.height, stream.pix_fmt = 160, 90, 'yuv420p'
            for _ in range(10):
                frame = av.VideoFrame.from_ndarray(np.zeros((90, 160, 3), dtype=np.uint8), format='rgb24')
                for packet in stream.encode(frame): output.mux(packet)
            for packet in stream.encode(): output.mux(packet)
        if audio:
            frame = av.AudioFrame.from_ndarray(np.zeros((1, 16000), dtype=np.float32), format='fltp', layout='mono')
            frame.sample_rate = 16000
            for packet in audio_stream.encode(frame): output.mux(packet)
            for packet in audio_stream.encode(): output.mux(packet)
    return buffer.getvalue()


class MediaProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.video_only = media_bytes(audio=False)
        cls.with_audio = media_bytes()
        cls.audio_only = media_bytes(video=False)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings = Settings(root=Path(self.temp.name))
        self.model_loads = 0
        class Model:
            feature_extractor = SimpleNamespace(time_per_frame=.01)
            max_length = 448
            def transcribe(self, audio, **options):
                assert audio.ndim == 1 and len(audio) > 0
                segment = SimpleNamespace(seek=0, start=.1, end=.8, text='합성 자막',
                    words=None, tokens=[10], temperature=0)
                return iter([segment]), SimpleNamespace(duration=1)
        def factory(_):
            self.model_loads += 1
            return Model()
        self.client = TestClient(create_app(self.settings, model_factory=factory))
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))
        self.store = self.client.app.state.store
        self.headers = {'X-Workspace-Token': self.client.get('/api/config').json()['token']}

    def upload(self, files):
        response = self.client.post('/api/uploads', headers=self.headers,
            files=[('files', (name, content, 'video/mp4')) for name, content in files])
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def register_historical(self):
        path = self.settings.root / 'historical.mp4'
        path.write_bytes(self.video_only)
        bid = self.store.register([dict(id='historical', name=path.name, relative_path=path.name,
            path=path, digest='fixture', duration=1)])
        return bid

    def assert_no_audio_failure(self, bid):
        self.client.app.state.worker.queue.join()
        job = self.store.batch(bid)['jobs'][0]
        self.assertEqual((job['state'], job['error']), ('failed', NO_AUDIO_MESSAGE))
        self.assertEqual(self.model_loads, 0)
        self.assertEqual(job['processed'], 0)

    def test_video_only_is_rejected_without_job_or_leftover_upload(self):
        result = self.upload([('영상 [AI].mp4', self.video_only)])
        self.assertEqual(result['accepted'], 0)
        self.assertIsNone(result['batch'])
        self.assertEqual(result['rejected'], [{'name': '영상 [AI].mp4', 'reason': NO_AUDIO_MESSAGE}])
        self.assertEqual(self.store.batches(), [])
        self.assertEqual(list(self.settings.uploads.iterdir()), [])
        self.assertEqual(self.model_loads, 0)

    def test_mixed_upload_preserves_valid_file_and_rejects_only_video_only(self):
        result = self.upload([('good.mp4', self.with_audio), ('bad.mp4', self.video_only)])
        self.assertEqual(result['accepted'], 1)
        self.assertEqual(result['rejected'], [{'name': 'bad.mp4', 'reason': NO_AUDIO_MESSAGE}])
        self.assertEqual([j['name'] for j in result['batch']['jobs']], ['good.mp4'])
        paths = [p for p in self.settings.uploads.rglob('*') if p.is_file()]
        self.assertEqual([p.name for p in paths], ['good.mp4'])
        self.assertEqual(paths[0].read_bytes(), self.with_audio)
        # AAC priming can extend the one-second fixture's container duration.
        self.assertGreaterEqual(probe(paths[0]), 1)
        self.assertLess(probe(paths[0]), 1.2)

    def test_audio_only_retains_missing_video_error(self):
        result = self.upload([('audio.mp4', self.audio_only)])
        self.assertEqual(result['accepted'], 0)
        self.assertEqual(result['rejected'][0]['reason'], '영상 스트림이 없는 파일입니다.')

    def test_folder_upload_preserves_independent_relative_paths(self):
        response = self.client.post('/api/uploads', headers=self.headers,
            files=[('files', (name, self.with_audio, 'video/mp4')) for name in ('a.mp4', 'b.mp4')],
            data={'relative_paths': json.dumps(['교육/첫째/a.mp4', '교육/둘째/b.mp4'])})
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result['accepted'], 2)
        self.assertEqual({j['relative_path'] for j in result['batch']['jobs']}, {'교육/첫째/a.mp4', '교육/둘째/b.mp4'})
        self.assertEqual(len({j['id'] for j in result['batch']['jobs']}), 2)

    def test_corrupt_container_retains_actionable_error(self):
        result = self.upload([('broken.mp4', b'not a container')])
        self.assertEqual(result['accepted'], 0)
        self.assertEqual(result['rejected'][0]['reason'], '지원하지 않는 컨테이너이거나 손상된 영상입니다.')

    def test_historical_start_and_retry_fail_before_model_or_checkpoint(self):
        bid = self.register_historical()
        response = self.client.post(f'/api/batches/{bid}/start', headers=self.headers, json={})
        self.assertEqual(response.status_code, 200, response.text)
        self.assert_no_audio_failure(bid)
        response = self.client.post('/api/videos/historical/retry', headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assert_no_audio_failure(bid)
        with self.store.connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM inference_checkpoints').fetchone()[0], 0)

    def test_historical_initialized_checkpoint_still_reports_no_audio(self):
        bid = self.register_historical()
        self.store.start(bid, 'turbo')
        self.store.claim_job('historical')
        job = self.store.job('historical')
        Checkpoints(self.store, self.settings).open(job, Worker.inference_options(job), create=True)
        self.store.fail_job('historical', 'old generic error')
        self.store.finish_batch(bid)
        response = self.client.post('/api/videos/historical/retry', headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assert_no_audio_failure(bid)

    def test_valid_audio_reaches_decoder_and_saves_subtitles(self):
        result = self.upload([('normal.mp4', self.with_audio)])
        bid = result['batch']['id']
        # Controlled speech boundaries isolate container validation from VAD quality.
        with patch('faster_whisper.vad.get_speech_timestamps', return_value=[dict(start=0, end=16000)]):
            response = self.client.post(f'/api/batches/{bid}/start', headers=self.headers, json={})
            self.assertEqual(response.status_code, 200, response.text)
            self.client.app.state.worker.queue.join()
        job = self.store.batch(bid)['jobs'][0]
        self.assertEqual(job['state'], 'completed', job['error'])
        self.assertEqual(self.model_loads, 1)
        self.assertEqual(self.store.result(job['id'])['recognition_original'][0]['text'], '합성 자막')


if __name__ == '__main__': unittest.main()
