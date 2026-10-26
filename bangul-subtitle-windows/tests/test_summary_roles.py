"""Summary role, model ownership, upgrade recovery and cross-platform paths."""
from dataclasses import replace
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
        worker=Worker(None,SimpleNamespace(cpu_threads=2))
        worker.analyses=SimpleNamespace(model=SimpleNamespace(close=Mock(side_effect=OSError('owned close failed'))))
        worker.summaries=SimpleNamespace(model=SimpleNamespace(close=Mock()),execute=Mock())
        worker.queue.put(('summary','isolated'));worker.queue.put(None)
        with patch.object(worker,'_recover_safely') as recover:
            worker.run()
        worker.summaries.execute.assert_not_called();recover.assert_called_once()
        self.assertTrue(worker.fault);self.assertEqual(worker.queue.unfinished_tasks,0)

    def test_app_default_shares_one_pinned_model_without_loading(self):
        with tempfile.TemporaryDirectory() as folder:
            with TestClient(create_app(Settings(root=Path(folder)),model_factory=lambda _:None)) as client:
                titles=client.app.state.analyses.model;summaries=client.app.state.summaries.model
                self.assertIs(titles,summaries)
                self.assertIs(titles.spec,DEFAULT_SPEC);self.assertIs(summaries.spec,SUMMARY_SPEC)
                self.assertIsNone(titles.process);self.assertIsNone(summaries.process)
                self.assertEqual((summaries.spec.top_k,summaries.spec.presence_penalty),(20,.2))

    def test_shared_model_path_accepts_legacy_aliases_only_when_they_match(self):
        with patch.dict(os.environ,{'SUBTITLE_ANALYSIS_MODEL':'custom-shared.gguf','SUBTITLE_SUMMARY_MODEL':'custom-shared.gguf'},clear=True):
            settings=SimpleNamespace(cpu_threads=2)
            model=LlamaTextModel(settings)
            self.assertEqual(model.model.name,'custom-shared.gguf')
        with patch.dict(os.environ,{'SUBTITLE_ANALYSIS_MODEL':'custom-title.gguf','SUBTITLE_SUMMARY_MODEL':'custom-summary.gguf'},clear=True):
            with self.assertRaises(ValueError):LlamaTextModel(SimpleNamespace(cpu_threads=2))

    def test_linux_runtime_and_korean_summary_paths(self):
        env=SimpleNamespace(name='posix',getenv=lambda k,default=None:default)
        with patch('backend.app.analysis_model.os',env):
            model=LlamaTextModel(SimpleNamespace(cpu_threads=2),spec=SUMMARY_SPEC,model_env='SUBTITLE_SUMMARY_MODEL')
        self.assertEqual(model.binary.name,'llama-server')
        self.assertEqual(model.model.name,'Qwen3.5-4B-Q4_K_M.gguf')


class SummaryUpgradeTests(unittest.TestCase):
    def setUp(self):
        # Reuse the existing real SQLite/service setup, not duplicated fixtures.
        self.fixture=summary_fixture.SummaryServiceTests('test_status_and_navigation_never_generate')
        self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)

    def test_old_pending_request_replaced_atomically_preserving_snapshot_and_history(self):
        f=self.fixture
        with f.store.connection() as db:
            db.execute("UPDATE summary_runs SET config_fingerprint='old-pipeline',checkpoint=?",(json.dumps({'old':'cache'}),))
            old=dict(db.execute('SELECT * FROM summary_runs').fetchone())
        service=Summaries(f.store,f.worker,f.summaries.model,auto_enabled=False)
        with f.store.connection() as db:
            rows=[dict(r) for r in db.execute('SELECT * FROM summary_runs ORDER BY summary_revision')]
        self.assertEqual(len(rows),2);self.assertEqual(rows[0]['state'],'cancelled')
        self.assertEqual(rows[0]['checkpoint'],old['checkpoint'])
        self.assertEqual(rows[1]['source_snapshot'],old['source_snapshot'])
        self.assertEqual(rows[1]['snapshot_hash'],old['snapshot_hash'])
        self.assertEqual(rows[1]['checkpoint'],'{}')
        self.assertEqual(rows[1]['config_fingerprint'],fingerprint(service.model))
        f.worker.summaries=f.client.app.state.summaries=f.summaries=service
        f.finish()

    def test_completed_old_result_is_preserved_and_marked_stale(self):
        f=self.fixture;result=f.finish()['result']
        with f.store.connection() as db:
            db.execute("UPDATE summary_runs SET config_fingerprint='old-pipeline'")
            old=dict(db.execute('SELECT * FROM summary_runs').fetchone())
        service=Summaries(f.store,f.worker,f.summaries.model,auto_enabled=False)
        self.assertEqual(service.status('summary-a')['status'],'stale')
        self.assertEqual(service.status('summary-a')['pipeline'],PIPELINE)
        with f.store.connection() as db:self.assertEqual(dict(db.execute('SELECT * FROM summary_runs').fetchone()),old)

    def test_shutdown_closes_idle_summary_model(self):
        f=self.fixture
        with patch.object(f.summaries.model,'close') as close:
            f.summaries.close();close.assert_called_once()

    def test_old_failure_is_identified_without_deleting_it_or_automatic_regeneration(self):
        f=self.fixture
        with f.store.connection() as db:
            db.execute("UPDATE summary_runs SET state='failed',config_fingerprint='old',error='old failure'")
            old=dict(db.execute('SELECT * FROM summary_runs').fetchone())
        value=f.summaries.status('summary-a')
        self.assertFalse(value['request_config_current']);self.assertEqual(value['error'],'old failure')
        with f.store.connection() as db:self.assertEqual(dict(db.execute('SELECT * FROM summary_runs').fetchone()),old)


if __name__=='__main__':unittest.main()
