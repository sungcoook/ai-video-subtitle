"""체크포인트 관리자 선택과 구간 재인식 요청의 기초 경로를 고정한다.

- checkpoint_manager 는 store·settings 를 그대로 넘겨 Checkpoints 를 만든다.
- 저장된 구조적 자막 id('draft:' + 32자리)로도 구간 재인식을 요청할 수 있어야 한다(과거 결함 방지).
가짜 객체: SimpleNamespace 로 Store.result 를, MagicMock 으로 Worker 를 흉내 낸다.
"""
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch, sentinel

from backend.app.checkpoints import checkpoint_manager
from backend.app.clip_retry import ClipRetries


class BasisDispatchTests(unittest.TestCase):

    def test_checkpoint_whisper_dispatch(self):
        with patch('backend.app.checkpoints.Checkpoints', return_value=sentinel.manager) as factory:
            manager = checkpoint_manager(sentinel.store, sentinel.settings, {'model': 'turbo'})
            self.assertIs(manager, sentinel.manager)
            factory.assert_called_once_with(sentinel.store, sentinel.settings)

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
