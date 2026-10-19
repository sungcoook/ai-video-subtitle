"""Actual worker transition order with a controlled model; no real inference."""
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import patch
from fastapi.testclient import TestClient

from backend.app.config import ROOT, Settings
from backend.app.main import create_app
from backend.app.store import Store
from backend.app.worker import Worker


class ProgressPhaseTests(unittest.TestCase):
    def setUp(self):
        self.settings=Settings(root=ROOT/'test_runs'/('progress-phase-'+uuid.uuid4().hex[:10]))
        self.store=Store(self.settings.data/'workspace.sqlite3')
        self.bid=self.register(self.store)

    def register(self,store):
        # Checkpoint identity validation requires a real isolated input file,
        # even though this controlled model never decodes its contents.
        (self.settings.root/'unused.mp4').write_bytes(b'progress-phase-fixture')
        return store.register([{'id':'sample','name':'sample.mp4','relative_path':'sample.mp4',
            'path':self.settings.root/'unused.mp4','duration':2,'digest':'sample'}])

    def test_phases_match_execution_order_without_schema_changes(self):
        self.store.start(self.bid,'turbo')
        observed=[]
        def observe():
            snapshot=worker.progress_snapshot(self.store.batch(self.bid))
            observed.append(snapshot['jobs'][0]['processing_phase'])
        class Model:
            def transcribe(model,path,**kwargs):
                observe()
                def segments():
                    observe()
                    yield SimpleNamespace(start=.1,end=1.8,text='진행 단계 시험 자막')
                return segments(),SimpleNamespace(duration=2)
        def factory(name):
            observe();return Model()
        worker=Worker(self.store,self.settings,model_factory=factory)
        complete=self.store.complete
        def saved(*args):observe();return complete(*args)
        with patch.object(self.store,'complete',side_effect=saved):worker.batch(self.bid)
        observe()
        self.assertEqual(observed,['model_loading','audio_analysis','transcription','saving','completed'])
        snapshot=worker.progress_snapshot(self.store.batch(self.bid))
        self.assertEqual(snapshot['jobs'][0]['progress'],1)
        self.assertIn('progress_updated',snapshot['jobs'][0])
        self.assertNotIn('processing_phase',self.store.batch(self.bid)['jobs'][0])
        with self.store.connection() as db:
            self.assertNotIn('processing_phase',[r['name'] for r in db.execute('PRAGMA table_info(jobs)')])

    def test_failed_loading_is_not_completed(self):
        self.store.start(self.bid,'turbo')
        def fail(name):raise RuntimeError('controlled load failure')
        worker=Worker(self.store,self.settings,model_factory=fail)
        worker.batch(self.bid)
        job=worker.progress_snapshot(self.store.batch(self.bid))['jobs'][0]
        self.assertEqual(job['processing_phase'],'failed')
        self.assertEqual(job['progress'],0)
        self.assertEqual(job['state'],'failed')

    def test_api_exposes_phase_with_canonical_progress_unchanged(self):
        class Model:
            def transcribe(model,path,**kwargs):
                return iter([SimpleNamespace(start=.1,end=1.8,text='자막 시험')]),SimpleNamespace(duration=2)
        with TestClient(create_app(self.settings,model_factory=lambda _:Model())) as client:
            token=client.get('/api/config').json()['token']
            client.post(f'/api/batches/{self.bid}/start',headers={'X-Workspace-Token':token},json={'model':'turbo'})
            client.app.state.worker.queue.join()
            response=client.get(f'/api/batches/{self.bid}')
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json()['jobs'][0]['processing_phase'],'completed')
            self.assertEqual(response.json()['progress'],1)


if __name__=='__main__':unittest.main()
