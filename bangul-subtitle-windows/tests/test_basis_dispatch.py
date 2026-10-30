"""Basis paths for worker options, checkpoint selection and audio gate."""
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch, sentinel

from backend.app.checkpoints import checkpoint_manager
from backend.app.clip_retry import ClipRetries
from backend.app.errors import DomainError
from backend.app.media_probe import NO_AUDIO_MESSAGE, _require_audio
from backend.app.worker import Worker


class BasisDispatchTests(unittest.TestCase):
    def test_worker_whisper_options(self):
        self.assertEqual(Worker.inference_options({'model': 'turbo'}), {
            'language': 'ko', 'task': 'transcribe', 'beam_size': 5,
            'vad_filter': True, 'word_timestamps': True})

    def test_worker_historical_qwen_options(self):
        self.assertEqual(Worker.inference_options({'model': 'qwen3-asr'}), {
            'language': 'Korean', 'chunk_seconds': 20, 'max_new_tokens': 512,
            'engine': 'transformers-qwen3-asr-v1', 'compute_type': 'dynamic-int8'})

    def test_checkpoint_whisper_dispatch(self):
        with patch('backend.app.checkpoints.Checkpoints', return_value=sentinel.manager) as factory:
            self.assertIs(checkpoint_manager(sentinel.store, sentinel.settings, {'model': 'turbo'}), sentinel.manager)
            factory.assert_called_once_with(sentinel.store, sentinel.settings)

    def test_checkpoint_historical_qwen_dispatch(self):
        with patch('backend.app.qwen_asr.QwenCheckpoints', return_value=sentinel.manager) as factory:
            self.assertIs(checkpoint_manager(sentinel.store, sentinel.settings, {'model': 'qwen3-asr'}), sentinel.manager)
            factory.assert_called_once_with(sentinel.store, sentinel.settings)

    def test_audio_gate_available(self):
        self.assertIsNone(_require_audio(SimpleNamespace(streams=SimpleNamespace(audio=[object()]))))

    def test_audio_gate_absent(self):
        with self.assertRaises(DomainError) as caught:
            _require_audio(SimpleNamespace(streams=SimpleNamespace(audio=[])))
        self.assertEqual(str(caught.exception), NO_AUDIO_MESSAGE)

    def test_saved_structural_id_is_accepted_for_retry_by_backend(self):
        segment_id = 'draft:' + 'a' * 32
        data = {'job': {'state': 'completed', 'revision': 1, 'duration': 60},
                'segments': [{'id': segment_id, 'start': 1, 'end': 2}]}
        store = SimpleNamespace(result=lambda _job_id: data)
        worker = MagicMock()
        result = ClipRetries(store, worker).request('job', 1, segment_id)
        self.assertEqual((result['segment_id'], result['status']), (segment_id, 'queued'))
        worker.submit_clip_retry.assert_called_once_with(result['id'])


if __name__ == '__main__':
    unittest.main()
