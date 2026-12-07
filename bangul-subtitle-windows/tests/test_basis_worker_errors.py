"""Worker 의 오류·정리 경로를 격리된 SQLite 와 모델 대역으로 고정한다.

작업이 실패할 때 사용자에게 보이는 오류 문구가 원인별로 구분되는지
(모델 로드 실패는 '로컬 모델', 추론 실패는 일반 문구, 앱 종료는 '중단') 본다.
가짜 객체: self.checkpoints 가 체크포인트 관리자(open·transcribe·cleanup_completed)를,
load_model 대역이 feature_extractor 만 가진 Whisper 모델을 흉내 낸다. require_audio_track 은 patch 로 통과시킨다.
대상: backend/app/worker.py 의 Worker._process_job 실패 처리. 실제 Store(임시 SQLite)를 쓴다. Worker 스레드는 띄우지 않는다.
실행(bangul-subtitle-windows 에서 .venv 의 Python 으로):
  python -B -m unittest discover -s tests -p "test_basis_worker_errors.py"   또는 전체 검사 scripts/test.ps1
  (tests/support 를 import 하므로 discover -s tests 형식을 쓴다.)
"""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from backend.app.config import Settings
from backend.app.store import Store
from backend.app.worker import Worker   # 검사 대상: 단일 직렬 Worker
from support.store_fixtures import register_videos   # 가짜 영상 등록 + 묶음 시작 공용 도우미


class WorkerErrorBasisTests(unittest.TestCase):
    """Worker 가 실패 원인별(모델 로드·추론·앱 종료)로 다른 오류 문구를 영상에 남기는지 본다."""

    def setUp(self):
        # 영상 하나를 등록·시작하고 claim_job 으로 실행 중 상태로 만든 뒤 _process_job 에 직접 넘긴다.
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        source = root / 'fixture.mp4'
        source.write_bytes(b'fixture')
        self.settings = Settings(root=root)
        self.store = Store(root / 'data/workspace.sqlite3')
        self.batch_id = register_videos(self.store, source, {'job': 'fixture.mp4'}, duration=10)
        self.store.claim_job('job')
        self.worker = Worker(self.store, self.settings)
        self.job = self.store.job('job')
        self.checkpoints = SimpleNamespace(
            open=lambda *args, **kwargs: None,
            transcribe=lambda *args, **kwargs: [dict(start=1, end=2, text='합성 자막')],
            cleanup_completed=lambda *args: None)

    def process(self, load=None):
        """load 에 예외를 주면 모델 로드에서 그 예외를 던지게 하고 작업을 한 번 처리한다."""
        def load_model(*_):
            if load is not None:
                raise load
            self.worker.model_name = 'turbo'
            return SimpleNamespace(feature_extractor=object())
        with patch('backend.app.worker.require_audio_track'), \
             patch('backend.app.checkpoints.checkpoint_manager', return_value=self.checkpoints), \
             patch.object(self.worker, 'load_model', side_effect=load_model):
            self.worker._process_job(self.job)
        return self.store.job('job')

    def test_model_load_error_is_specific(self):
        """모델 로드에서 OSError 가 나면 '로컬 모델을 불러올 수 없습니다' 로 실패한다."""
        job = self.process(load=OSError('fixture'))
        self.assertEqual(job['state'], 'failed')
        self.assertIn('로컬 모델을 불러올 수 없습니다', job['error'])

    def test_inference_error_is_generic(self):
        """추론(transcribe) 중 OSError 는 일반 실패 문구다."""
        def fail(*_args, **_kwargs):
            raise OSError('fixture')
        self.checkpoints.transcribe = fail
        job = self.process()
        self.assertEqual(job['state'], 'failed')
        self.assertIn('영상 처리에 실패했습니다', job['error'])

    def test_shutdown_marks_interrupted_job_failed(self):
        """Worker 의 stop_event 가 켜진 채 처리하면 '앱 종료로 작업이 중단' 으로 실패한다."""
        self.worker.stop_event.set()
        job = self.process()
        self.assertEqual(job['state'], 'failed')
        self.assertIn('앱 종료로 작업이 중단', job['error'])


if __name__ == '__main__':
    unittest.main()
