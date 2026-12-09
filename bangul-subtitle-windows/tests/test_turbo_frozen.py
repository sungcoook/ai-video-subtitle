"""test_turbo_frozen.py - OpenAI Whisper(turbo) 작업의 체크포인트 재료가 Cohere 도입 전과 같은지 고정한다.

왜: Cohere Transcribe 를 추가하면서 turbo 의 모델 id·저장소·추론 옵션·체크포인트 identity 가 바뀌면
    멈춰 둔 turbo 작업이 '처음부터 다시'로 바뀐다. 아래 값은 2026-12-09 도입 전 트리에서 뽑은 것이다.
    바뀌어도 되는 것은 화면 이름(MODEL_LABELS)뿐이다.
실행(bangul-subtitle-windows 에서): .venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_turbo_frozen.py"
"""
import tempfile
import unittest
from pathlib import Path

from backend.app.checkpoints import MODEL_FILES, Checkpoints
from backend.app.config import MODEL_REPOS, Settings
from backend.app.store import Store
from backend.app.worker import Worker
from support.store_fixtures import register_videos

TURBO_REPO = 'mobiuslabsgmbh/faster-whisper-large-v3-turbo'
TURBO_OPTIONS = {'language': 'ko', 'task': 'transcribe', 'beam_size': 5, 'vad_filter': True, 'word_timestamps': True}
# identity 의 키 전체. 영상·묶음마다 달라지는 값(job_id·batch_id·source_*·model_files)은 키만 비교한다.
TURBO_KEYS = ['batch_id', 'ctranslate2', 'faster_whisper', 'job_id', 'model', 'model_files', 'model_revision',
              'options', 'prompt_policy', 'segmentation', 'segmentation_policy', 'source_sha256', 'source_size']
TURBO_STABLE = dict(model=TURBO_REPO, model_revision=None, faster_whisper='1.2.1', ctranslate2='4.8.3',
                    options=TURBO_OPTIONS, segmentation=['auto', None], prompt_policy='text-context-v2',
                    segmentation_policy='readable-cues-v3')


class TurboFrozenTests(unittest.TestCase):
    """turbo 의 저장소·추론 옵션·identity·identity 에 넣는 모델 파일 목록."""

    def test_turbo_checkpoint_identity_unchanged(self):
        self.assertEqual(MODEL_REPOS['turbo'], TURBO_REPO)
        self.assertEqual(MODEL_FILES, ('model.bin', 'config.json', 'tokenizer.json', 'vocabulary.json', 'vocabulary.txt'))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            settings = Settings(root=root)
            store = Store(settings.data / 'workspace.sqlite3')
            (root / 'source.mp4').write_bytes(b'synthetic source')
            register_videos(store, root / 'source.mp4', {'job': 'source.mp4'}, model='turbo', duration=10)
            self.assertTrue(store.claim_job('job'))
            job = store.job('job')
            options = Worker.inference_options(job)
            self.assertEqual(options, TURBO_OPTIONS)
            identity = Checkpoints(store, settings).identity(job, options)
        self.assertEqual(sorted(identity), TURBO_KEYS)
        self.assertEqual({key: identity[key] for key in TURBO_STABLE}, TURBO_STABLE)


if __name__ == '__main__':
    unittest.main()
