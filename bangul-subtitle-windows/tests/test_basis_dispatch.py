"""Worker 추론 옵션, 체크포인트 관리자 선택, 오디오 트랙 검사, 구간 재인식 요청의 기초 경로를 고정한다.

- Whisper 추론 옵션(한국어·beam 5·VAD·단어 타임스탬프)이 바뀌면 인식 품질이 달라지므로 값 자체를 고정한다.
- 오디오 트랙이 없는 영상은 정해진 안내 문구(NO_AUDIO_MESSAGE)로 거부해야 한다.
- 저장된 구조적 자막 id('draft:' + 32자리)로도 구간 재인식을 요청할 수 있어야 한다(과거 결함 방지).
가짜 객체: SimpleNamespace 로 PyAV 컨테이너의 streams.audio 와 Store.result 를, MagicMock 으로 Worker 를 흉내 낸다.
"""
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

    def test_checkpoint_whisper_dispatch(self):
        with patch('backend.app.checkpoints.Checkpoints', return_value=sentinel.manager) as factory:
            manager = checkpoint_manager(sentinel.store, sentinel.settings, {'model': 'turbo'})
            self.assertIs(manager, sentinel.manager)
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
