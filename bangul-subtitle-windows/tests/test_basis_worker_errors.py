"""Worker 의 오류·정리 경로를 격리된 SQLite 와 모델 대역으로 고정한다.

작업이 실패할 때 사용자에게 보이는 오류 문구가 원인별로 구분되는지(오디오 검사 DomainError 는 그대로,
모델 로드 실패는 '로컬 모델', 추론 실패는 일반 문구, 앱 종료는 '중단'),
그리고 완료 뒤 체크포인트 정리가 실패해도 이미 만든 자막을 잃지 않는지 본다.
가짜 객체: self.checkpoints 가 체크포인트 관리자(open·transcribe·cleanup_completed)를,
load_model 대역이 feature_extractor 만 가진 Whisper 모델을 흉내 낸다.
"""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from backend.app.config import Settings
from backend.app.errors import DomainError
from backend.app.store import Store
from backend.app.worker import Worker


class WorkerErrorBasisTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        source = root / 'fixture.mp4'
        source.write_bytes(b'fixture')
        self.settings = Settings(root=root)
        self.store = Store(root / 'data/workspace.sqlite3')
        self.batch_id = self.store.register([dict(id='job', name='fixture.mp4', relative_path='fixture.mp4',
                                                  path=source, digest='a' * 64, duration=10)])
        self.store.start(self.batch_id, 'turbo')
        self.store.claim_job('job')
        self.worker = Worker(self.store, self.settings)
        self.job = self.store.job('job')
        self.checkpoints = SimpleNamespace(
            open=lambda *args, **kwargs: None,
            transcribe=lambda *args, **kwargs: [dict(start=1, end=2, text='합성 자막')],
            cleanup_completed=lambda *args: None)

    def process(self, audio=None, load=None):
        """audio·load 에 예외를 주면 오디오 검사·모델 로드에서 그 예외를 던지게 하고 작업을 한 번 처리한다."""
        def load_model(*_):
            if load is not None:
                raise load
            self.worker.model_name = 'turbo'
            return SimpleNamespace(feature_extractor=object())
        with patch('backend.app.worker.require_audio_track', side_effect=audio), \
             patch('backend.app.checkpoints.checkpoint_manager', return_value=self.checkpoints), \
             patch.object(self.worker, 'load_model', side_effect=load_model):
            self.worker._process_job(self.job)
        return self.store.job('job')

    def test_audio_domain_error_preserved(self):
        job = self.process(audio=DomainError('오디오 검사 실패'))
        self.assertEqual((job['state'], job['error']), ('failed', '오디오 검사 실패'))

    def test_model_load_error_is_specific(self):
        job = self.process(load=OSError('fixture'))
        self.assertEqual(job['state'], 'failed')
        self.assertIn('로컬 모델을 불러올 수 없습니다', job['error'])

    def test_inference_error_is_generic(self):
        def fail(*_args, **_kwargs):
            raise OSError('fixture')
        self.checkpoints.transcribe = fail
        job = self.process()
        self.assertEqual(job['state'], 'failed')
        self.assertIn('영상 처리에 실패했습니다', job['error'])

    def test_shutdown_marks_interrupted_job_failed(self):
        self.worker.stop_event.set()
        job = self.process()
        self.assertEqual(job['state'], 'failed')
        self.assertIn('앱 종료로 작업이 중단', job['error'])

    def test_cleanup_error_keeps_completed_subtitles(self):
        def fail(*_args):
            raise OSError('fixture cleanup')
        self.checkpoints.cleanup_completed = fail
        job = self.process()
        self.assertEqual(job['state'], 'completed')
        self.assertEqual(self.store.result('job')['recognition_original'][0]['text'], '합성 자막')


if __name__ == '__main__':
    unittest.main()
