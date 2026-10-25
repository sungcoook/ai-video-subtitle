"""Default model selection, installer consistency and stored-result compatibility."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import prepare_analysis
from backend.app.analysis import Analyses
from backend.app.analysis_model import LlamaTextModel
from backend.app.analysis_model_spec import BASELINE, DEFAULT_SPEC, SUMMARY_SPEC, QWEN06, QWEN08
from backend.app.store import Store
import test_analysis_model as model_fixture
import test_analysis_requests as request_fixture


class AnalysisDefaultTests(unittest.TestCase):
    def test_automatic_preparation_matches_default_model_and_launcher(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            (root/'models/text-analysis').mkdir(parents=True)
            with patch.object(prepare_analysis,'ROOT',root), patch.object(prepare_analysis,'fetch') as fetch, patch.object(prepare_analysis.zipfile,'ZipFile'), patch.object(prepare_analysis,'prepare_embedding'):
                prepare_analysis.prepare()
            resource=json.loads((root/'models/text-analysis/resource.json').read_text())
            self.assertEqual(resource['model_file'],QWEN08.filename)
            self.assertEqual(resource['model_sha256'],QWEN08.sha256)
            self.assertEqual(resource['base_model'],'Qwen/Qwen3.5-0.8B')
            urls=[call.args[0] for call in fetch.call_args_list]
            self.assertTrue(any(QWEN08.revision in url for url in urls))
            self.assertTrue(any(SUMMARY_SPEC.revision in url for url in urls))
            summary=json.loads((root/'models/text-analysis/resource-summary.json').read_text())
            self.assertEqual(summary['model_sha256'],SUMMARY_SPEC.sha256)
            self.assertEqual(prepare_analysis.MODEL_FILE,DEFAULT_SPEC.filename)
        root=Path(__file__).resolve().parents[1]
        launcher=(root/'start_windows.bat').read_text(encoding='utf-8')
        self.assertIn('prepare_analysis.py --check',launcher)
        self.assertNotIn(BASELINE.filename,launcher)
        model=LlamaTextModel(SimpleNamespace(cpu_threads=2))
        self.assertEqual(model.identity,QWEN08.identity)
        self.assertEqual(model.model.name,resource['model_file'])

    def test_generation_uses_the_selected_profile_sampling(self):
        for spec in (QWEN06,QWEN08,BASELINE):
            with self.subTest(profile=spec.spec_id):
                model=model_fixture.FakeModel(SimpleNamespace(cpu_threads=2),spec=spec)
                model.generate('합성 자막',model_fixture.SCHEMA,lambda:None)
                body=model.requests[-1][1]
                self.assertEqual(body['temperature'],spec.temperature)
                self.assertEqual(body['top_p'],spec.top_p)
                self.assertEqual(body.get('top_k'),spec.top_k)
                self.assertEqual(body.get('presence_penalty'),spec.presence_penalty)
                self.assertFalse(body['chat_template_kwargs']['enable_thinking'])

    def setup_store(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        store=Store(Path(temp.name)/'workspace.sqlite3')
        settings=SimpleNamespace(cpu_threads=2)
        def manager(spec):
            def factory(settings):
                model=request_fixture.TextModel(settings)
                model.spec=spec;model.identity=spec.identity;model.fingerprint=spec.fingerprint(2)
                return model
            worker=request_fixture.Worker()
            return Analyses(store,settings,worker,factory),worker
        old,worker=manager(BASELINE)
        bid=store.register([dict(id='a',name='합성.mp4',relative_path='합성.mp4',path=Path(temp.name)/'unused.mp4',digest='a'*64,duration=30)])
        store.start(bid,'turbo')
        store.complete('a',[dict(start=0,end=10,text='작업 전 장비를 점검한다.'),dict(start=15,end=25,text='이상 시 작업하지 않는다.')])
        store.finish_batch(bid)
        return store,manager,old,worker

    def test_4b_result_is_preserved_and_new_request_uses_08b(self):
        store,manager,old,worker=self.setup_store()
        old.recover();old.execute(worker.ids[0])
        self.assertTrue(old.status('a')['available'])
        with store.connection() as db:
            saved=dict(db.execute('SELECT * FROM analysis_runs').fetchone())
        active,new_worker=manager(DEFAULT_SPEC)
        status=active.status('a')
        self.assertEqual(status['freshness'],'stale')
        self.assertFalse(status['available'])
        active.request('a');active.execute(new_worker.ids[0])
        self.assertTrue(active.status('a')['available'])
        with store.connection() as db:
            previous=dict(db.execute('SELECT * FROM analysis_runs WHERE id=?',(saved['id'],)).fetchone())
            current=dict(db.execute('SELECT * FROM analysis_runs ORDER BY analysis_revision DESC LIMIT 1').fetchone())
        self.assertEqual(previous,saved)
        self.assertEqual(json.loads(current['identity']),QWEN08.identity)
        self.assertNotEqual(current['config_fingerprint'],saved['config_fingerprint'])
        self.assertEqual(current['analysis_revision'],saved['analysis_revision']+1)
        self.assertEqual(store.job('a')['model'],'turbo')

    def test_old_pending_request_requires_explicit_refresh(self):
        store,manager,old,worker=self.setup_store()
        active,new_worker=manager(DEFAULT_SPEC)
        active.recover()
        self.assertEqual(new_worker.ids,[])
        with store.connection() as db:
            previous=dict(db.execute('SELECT * FROM analysis_requests').fetchone())
        self.assertEqual(previous['blocked_reason'],'CONFIG_CHANGED')
        active.request('a')
        with store.connection() as db:
            state=db.execute('SELECT state FROM analysis_requests WHERE id=?',(previous['id'],)).fetchone()['state']
        self.assertEqual(state,'cancelled')
        self.assertEqual(len(new_worker.ids),1)
        self.assertEqual(store.job('a')['state'],'completed')


if __name__=='__main__':unittest.main()
