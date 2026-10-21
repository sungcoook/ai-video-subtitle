"""Model selection, timestamp integrity, resume, and subtitle API regressions."""
import copy
import tempfile
import unittest
import wave
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from backend.app.config import Settings, MODEL_REPOS
from backend.app.main import create_app
from backend.app.qwen_asr import aligned_cues, QwenCheckpoints
from backend.app.store import Store, DomainError, JobStopped
from backend.app.worker import Worker


class QwenTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings = Settings(root=Path(self.temp.name))
        self.source = self.settings.root / 'fixture.mp4'
        with wave.open(str(self.source), 'wb') as wav:
            wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(16000)
            wav.writeframes(b'\0\0' * 16000)

    def register(self, store):
        return store.register([dict(id=uuid.uuid4().hex, name='fixture.mp4', relative_path='fixture.mp4',
            path=str(self.source), digest='fixture', duration=1.0)])

    def test_exact_text_and_punctuation_are_preserved(self):
        text = '안녕하세요. 오늘 2026년 교육입니다!'
        tokens = ['안녕하세요', '오늘', '2026년', '교육입니다']
        timestamps = [dict(text=t, start_time=i, end_time=i + .8) for i, t in enumerate(tokens)]
        cues = aligned_cues(text, timestamps, 20, 5)
        self.assertEqual(' '.join(c['text'] for c in cues), text)
        self.assertEqual(cues[0]['start'], 20)
        self.assertEqual(cues[-1]['end'], 23.8)
        self.assertTrue(all(w['start'] < w['end'] for c in cues for w in c['words']))
        for bad in ([dict(text='다른문장', start_time=0, end_time=1)],
                    [dict(text=text, start_time=2, end_time=1)]):
            with self.assertRaises(DomainError): aligned_cues(text, bad, 0, 5)

    def test_zero_duration_tokens_keep_text_without_inventing_bounds(self):
        stamps = [dict(text='안녕', start_time=0, end_time=0),
                  dict(text='하세요', start_time=.1, end_time=.8)]
        cues = aligned_cues('안녕하세요.', stamps, 0, 1)
        self.assertEqual(cues[0]['text'], '안녕하세요.')
        self.assertEqual((cues[0]['start'], cues[0]['end']), (.1, .8))

    def test_qwen_is_unavailable_without_the_timestamp_model(self):
        with patch.object(self.settings, 'aligner_path', return_value=None):
            self.assertIsNone(self.settings.model_path('qwen3-asr'))

    def test_resume_reuses_only_confirmed_source_windows(self):
        store = Store(self.settings.data / 'workspace.sqlite3')
        bid = self.register(store); store.start(bid, 'qwen3-asr')
        job = store.batch(bid)['jobs'][0]; store.claim_job(job['id']); job = store.job(job['id'])
        options = Worker.inference_options(job)
        windows = [dict(start=0, end=80000), dict(start=400000, end=480000)]
        calls = []
        class Model:
            def recognize(self, audio, offset, check, phase):
                calls.append(offset)
                return [dict(start=offset + .1, end=offset + .8, text='확정 자막')]
        manager = QwenCheckpoints(store, self.settings)
        def interrupted():
            if calls: raise JobStopped()
        with patch('faster_whisper.audio.decode_audio', return_value=np.zeros(480000, dtype=np.float32)), \
             patch('faster_whisper.vad.get_speech_timestamps', return_value=windows):
            # The fixture's media duration is extended only for the controlled audio.
            with store.connection() as db: db.execute('UPDATE jobs SET duration=30 WHERE id=?', (job['id'],))
            job = store.job(job['id'])
            with self.assertRaises(JobStopped):
                manager.transcribe(Model(), job, options, interrupted, lambda *a, **k: None)
        saved = manager.read(job['id'])
        self.assertEqual(saved['cursor'], 80000)
        self.assertEqual(saved['raw'][0]['text'], '확정 자막')
        calls.clear()
        restored = QwenCheckpoints(Store(store.path), self.settings)
        raw = restored.transcribe(Model(), job, options, lambda: None, lambda *a, **k: None)
        self.assertEqual(calls, [25.0])
        self.assertEqual(len(raw), 2)
        altered = copy.deepcopy(options); altered['chunk_seconds'] = 10
        with self.assertRaises(DomainError): restored.open(job, altered)

    def test_default_models_pipeline_exports_and_legacy_history(self):
        class Model:
            feature_extractor = SimpleNamespace(time_per_frame=.01)
            max_length = 448
            def transcribe(self, audio, **options):
                segment = SimpleNamespace(seek=0, start=.1, end=.8, text='테스트 자막입니다.',
                    words=None, tokens=[10], temperature=0)
                return iter([segment]), SimpleNamespace(duration=1.0)
        with TestClient(create_app(self.settings, model_factory=lambda _: Model())) as client:
            config = client.get('/api/config').json()
            self.assertEqual([m['id'] for m in config['models']], ['turbo'])
            self.assertEqual(config['default_model'], 'turbo')
            self.assertEqual(config['models'][0]['repo_id'], MODEL_REPOS['turbo'])
            self.assertIsNone(self.settings.model_path('small'))
            self.assertIsNone(self.settings.model_path('medium'))
            self.assertIsNone(self.settings.model_path('large-v3'))
            store = client.app.state.store; bid = self.register(store)
            headers = {'X-Workspace-Token': config['token']}
            removed = client.post(f'/api/batches/{bid}/start', headers=headers, json={'model': 'small'})
            self.assertEqual(removed.status_code, 422)
            with patch('faster_whisper.vad.get_speech_timestamps', return_value=[dict(start=0, end=16000)]):
                response = client.post(f'/api/batches/{bid}/start', headers=headers,
                    json={'model': 'turbo', 'segmentation_mode': 'auto'})
                self.assertEqual(response.status_code, 200, response.text)
                client.app.state.worker.queue.join()
            job = store.batch(bid)['jobs'][0]
            self.assertEqual(job['state'], 'completed', job.get('error'))
            self.assertEqual(job['model_repo'], MODEL_REPOS['turbo'])
            result = client.get(f"/api/videos/{job['id']}/subtitles").json()
            self.assertEqual(result['recognition_original'][0]['text'], '테스트 자막입니다.')
            for fmt in ('txt', 'srt', 'vtt', 'smi'):
                response = client.get(f"/api/videos/{job['id']}/download?format={fmt}")
                self.assertEqual(response.status_code, 200)
                self.assertIn('테스트'.encode(), response.content)
            saved = client.put(f"/api/videos/{job['id']}/subtitles", headers=headers, json={
                'revision': result['job']['revision'],
                'changes': [{'id': result['segments'][0]['id'], 'text': '수정 자막'}]})
            self.assertEqual(saved.status_code, 200, saved.text)
            self.assertEqual(store.result(job['id'])['recognition_original'][0]['text'], '테스트 자막입니다.')
            # Old model identities remain readable even though their weights were removed.
            legacy = self.register(store); store.start(legacy, 'small')
            old = store.batch(legacy)['jobs'][0]
            store.complete(old['id'], [dict(start=.1, end=.8, text='과거 자막')])
            self.assertEqual(client.get(f"/api/videos/{old['id']}/subtitles").status_code, 200)


if __name__ == '__main__': unittest.main()
