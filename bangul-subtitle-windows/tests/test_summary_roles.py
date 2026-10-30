"""
test_summary_roles.py - 요약 모델의 역할·소유권, 설정 변경(업그레이드) 복구, 운영체제별 경로 계약.

무엇을 고정하나(역할, SummaryRoleTests):
  1. 목차 모델 close 가 실패하면 새 모델을 띄우지 않고(worker.fault), 큐의 작업 계산은 0 으로 맞는다.
  2. 앱 기본값은 제목·요약이 고정된 모델 객체 하나를 공유하며, 앱 시작만으로 모델 프로세스를 띄우지 않는다.
  3. 예전 환경 변수(SUBTITLE_ANALYSIS_MODEL·SUBTITLE_SUMMARY_MODEL)는 같은 파일을 가리킬 때만 받아들인다.
  4. Linux 에서는 llama-server 실행 파일과 같은 Qwen3.5-4B 파일 이름을 쓴다.
무엇을 고정하나(업그레이드, SummaryUpgradeTests):
  5. 옛 설정의 pending 요청은 한 번에 cancelled + 새 pending 으로 바뀌며, 고정 입력·이력·옛 체크포인트를 보존한다.
  6. 옛 설정의 완료 결과는 지우지 않고 stale 로 보인다. 옛 실패도 지우거나 자동 재생성하지 않는다.
  7. 종료 시 쉬고 있는 요약 모델을 닫는다.
왜: 모델은 수 GB 라 두 개를 동시에 띄우면 메모리가 모자란다. 배포로 설정이 바뀌어도 사용자 기록이 사라지면 안 된다.

가짜 객체:
  SummaryUpgradeTests 는 test_summary.SummaryServiceTests 의 setUp 을 그대로 빌려 실제 SQLite·서비스 환경을 만든다
  (같은 준비 코드를 복사하지 않기 위해서다).
  Worker 역할 시험은 SimpleNamespace·Mock 으로 목차·요약 서비스를 흉내 낸다.
"""
import json
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch, Mock

from fastapi.testclient import TestClient
from backend.app.analysis_model import LlamaTextModel
from backend.app.analysis_model_spec import DEFAULT_SPEC, SUMMARY_SPEC
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.summary_generation import fingerprint, PIPELINE
from backend.app.summary_service import Summaries
from backend.app.worker import Worker
import test_summary as summary_fixture


class SummaryRoleTests(unittest.TestCase):
    def test_close_failure_blocks_new_model_and_keeps_queue_accounting_alive(self):
        """목차 모델 close 실패 시 요약을 실행하지 않고 복구를 한 번 부르며, 큐는 모두 처리됨으로 센다."""
        worker = Worker(None, SimpleNamespace(cpu_threads=2))
        failing_close = Mock(side_effect=OSError('owned close failed'))
        worker.analyses = SimpleNamespace(model=SimpleNamespace(close=failing_close))
        worker.summaries = SimpleNamespace(model=SimpleNamespace(close=Mock()), execute=Mock())
        worker.queue.put(('summary', 'isolated'))
        worker.queue.put(None)  # Worker 종료 신호
        with patch.object(worker, '_recover_safely') as recover:
            worker.run()
        worker.summaries.execute.assert_not_called()
        recover.assert_called_once()
        self.assertTrue(worker.fault)
        self.assertEqual(worker.queue.unfinished_tasks, 0)

    def test_app_default_shares_one_pinned_model_without_loading(self):
        """앱 기본 구성은 제목·요약 모델이 같은 객체이고 프로세스가 없으며, 요약 샘플링은 top_k 20·0.2 다."""
        with tempfile.TemporaryDirectory() as folder:
            with TestClient(create_app(Settings(root=Path(folder)), model_factory=lambda _: None)) as client:
                titles = client.app.state.analyses.model
                summaries = client.app.state.summaries.model
                self.assertIs(titles, summaries)
                self.assertIs(titles.spec, DEFAULT_SPEC)
                self.assertIs(summaries.spec, SUMMARY_SPEC)
                self.assertIsNone(titles.process)
                self.assertIsNone(summaries.process)
                self.assertEqual((summaries.spec.top_k, summaries.spec.presence_penalty), (20, .2))

    def test_shared_model_path_accepts_legacy_aliases_only_when_they_match(self):
        """두 예전 환경 변수가 같은 파일이면 그 파일을 쓰고, 다르면 ValueError 다."""
        same = {'SUBTITLE_ANALYSIS_MODEL': 'custom-shared.gguf', 'SUBTITLE_SUMMARY_MODEL': 'custom-shared.gguf'}
        with patch.dict(os.environ, same, clear=True):
            model = LlamaTextModel(SimpleNamespace(cpu_threads=2))
            self.assertEqual(model.model.name, 'custom-shared.gguf')
        different = {'SUBTITLE_ANALYSIS_MODEL': 'custom-title.gguf', 'SUBTITLE_SUMMARY_MODEL': 'custom-summary.gguf'}
        with patch.dict(os.environ, different, clear=True):
            with self.assertRaises(ValueError):
                LlamaTextModel(SimpleNamespace(cpu_threads=2))

    def test_linux_runtime_and_korean_summary_paths(self):
        """os.name 이 posix 면 실행 파일은 llama-server, 모델 파일은 Qwen3.5-4B-Q4_K_M.gguf 다."""
        posix = SimpleNamespace(name='posix', getenv=lambda key, default=None: default)
        with patch('backend.app.analysis_model.os', posix):
            model = LlamaTextModel(SimpleNamespace(cpu_threads=2), spec=SUMMARY_SPEC,
                                   model_env='SUBTITLE_SUMMARY_MODEL')
        self.assertEqual(model.binary.name, 'llama-server')
        self.assertEqual(model.model.name, 'Qwen3.5-4B-Q4_K_M.gguf')


class SummaryUpgradeTests(unittest.TestCase):
    def setUp(self):
        # 같은 준비 코드를 복사하지 않고, 실제 SQLite·서비스를 만드는 test_summary 의 setUp 을 빌려 쓴다.
        self.fixture = summary_fixture.SummaryServiceTests('test_status_and_navigation_never_generate')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def only_summary_row(self, db):
        return dict(db.execute('SELECT * FROM summary_runs').fetchone())

    def test_old_pending_request_replaced_atomically_preserving_snapshot_and_history(self):
        """옛 설정 pending 요청은 cancelled(옛 체크포인트 보존) + 같은 입력의 새 pending(빈 체크포인트)이 된다."""
        fixture = self.fixture
        with fixture.store.connection() as db:
            db.execute("UPDATE summary_runs SET config_fingerprint='old-pipeline',checkpoint=?",
                       (json.dumps({'old': 'cache'}),))
            old = self.only_summary_row(db)
        service = Summaries(fixture.store, fixture.worker, fixture.summaries.model, auto_enabled=False)
        with fixture.store.connection() as db:
            rows = [dict(row) for row in db.execute('SELECT * FROM summary_runs ORDER BY summary_revision')]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['state'], 'cancelled')
        self.assertEqual(rows[0]['checkpoint'], old['checkpoint'])
        self.assertEqual(rows[1]['source_snapshot'], old['source_snapshot'])
        self.assertEqual(rows[1]['snapshot_hash'], old['snapshot_hash'])
        self.assertEqual(rows[1]['checkpoint'], '{}')
        self.assertEqual(rows[1]['config_fingerprint'], fingerprint(service.model))
        fixture.worker.summaries = fixture.client.app.state.summaries = fixture.summaries = service
        fixture.finish()

    def test_completed_old_result_is_preserved_and_marked_stale(self):
        """옛 설정 완료 결과는 행이 그대로 남고 상태는 stale, 표시 파이프라인은 현재 PIPELINE 이다."""
        fixture = self.fixture
        fixture.finish()
        with fixture.store.connection() as db:
            db.execute("UPDATE summary_runs SET config_fingerprint='old-pipeline'")
            old = self.only_summary_row(db)
        service = Summaries(fixture.store, fixture.worker, fixture.summaries.model, auto_enabled=False)
        self.assertEqual(service.status('summary-a')['status'], 'stale')
        self.assertEqual(service.status('summary-a')['pipeline'], PIPELINE)
        with fixture.store.connection() as db:
            self.assertEqual(self.only_summary_row(db), old)

    def test_shutdown_closes_idle_summary_model(self):
        """Summaries.close 는 쉬고 있는 요약 모델의 close 를 한 번 부른다."""
        fixture = self.fixture
        with patch.object(fixture.summaries.model, 'close') as close:
            fixture.summaries.close()
            close.assert_called_once()

    def test_old_failure_is_identified_without_deleting_it_or_automatic_regeneration(self):
        """옛 설정 실패는 request_config_current=False 로 알리되 행을 지우거나 다시 만들지 않는다."""
        fixture = self.fixture
        with fixture.store.connection() as db:
            db.execute("UPDATE summary_runs SET state='failed',config_fingerprint='old',error='old failure'")
            old = self.only_summary_row(db)
        value = fixture.summaries.status('summary-a')
        self.assertFalse(value['request_config_current'])
        self.assertEqual(value['error'], 'old failure')
        with fixture.store.connection() as db:
            self.assertEqual(self.only_summary_row(db), old)


if __name__ == '__main__':
    unittest.main()
