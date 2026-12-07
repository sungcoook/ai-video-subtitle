"""체크포인트 관리자 선택과 구간 재인식 요청의 기초 경로를 고정한다.

대상: backend/app/checkpoints.py 의 checkpoint_manager, backend/app/clip_retry.py 의 ClipRetries.request.
- checkpoint_manager 는 store·settings 를 그대로 넘겨 Checkpoints 를 만든다.
  worker·upload_routes 가 이 이름을 호출 시점에 찾고 다른 테스트가 이 이름을 patch 하므로, 호출 형식이 바뀌면 안 된다.
- 저장된 구조적 자막 id('draft:' + 32자리)로도 구간 재인식을 요청할 수 있어야 한다(과거 결함 방지).
가짜 객체: SimpleNamespace 로 Store.result 를, MagicMock 으로 Worker 를 흉내 낸다. 모델·DB·영상은 쓰지 않는다.
실행(bangul-subtitle-windows 에서 .venv 의 Python 으로):
  python -B -m unittest discover -s tests -p "test_basis_dispatch.py"   또는 전체 검사 scripts/test.ps1
"""
# 표준 라이브러리: SimpleNamespace - 속성만 있는 가짜 Store, unittest.mock - Worker·Checkpoints 바꿔 끼우기
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch, sentinel

from backend.app.checkpoints import checkpoint_manager   # 검사 대상: 체크포인트 관리자 생성 함수
from backend.app.clip_retry import ClipRetries   # 검사 대상: 구간 다시 인식 요청 관리


class BasisDispatchTests(unittest.TestCase):
    """체크포인트 관리자 생성과 구간 재인식 요청이 다른 테스트가 전제하는 기본 경로를 따르는지 본다."""

    def test_checkpoint_whisper_dispatch(self):
        """checkpoint_manager 가 Checkpoints(store, settings) 를 한 번 만들어 그대로 돌려준다(job 인자는 쓰지 않는다)."""
        with patch('backend.app.checkpoints.Checkpoints', return_value=sentinel.manager) as factory:
            manager = checkpoint_manager(sentinel.store, sentinel.settings, {'model': 'turbo'})
            self.assertIs(manager, sentinel.manager)
            factory.assert_called_once_with(sentinel.store, sentinel.settings)

    def test_saved_structural_id_is_accepted_for_retry_by_backend(self):
        """저장된 'draft:' 모양 id 의 자막 줄도 구간 재인식 요청이 받아들여져 Worker 큐에 들어간다."""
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
