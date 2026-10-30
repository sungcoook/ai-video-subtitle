"""Observable analysis phases, metrics and publication cancellation boundaries."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from backend.app.analysis_service import Analyses
from backend.app.store import Store
from test_analysis_requests import TextModel, Worker

class AnalysisExecutionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=Store(Path(self.temp.name)/'workspace.sqlite3');self.worker=Worker()
        self.manager=Analyses(self.store,SimpleNamespace(cpu_threads=2),self.worker,TextModel)
        self.addCleanup(self.manager.close)
        bid=self.store.register([dict(id='analysis',name='합성.mp4',relative_path='합성.mp4',path=Path(self.temp.name)/'not-read.mp4',digest='a'*64,duration=30)])
        self.store.start(bid,'turbo');self.store.complete('analysis',[dict(start=0,end=10,text='점검한다.'),dict(start=15,end=25,text='이상 시 작업하지 않는다.')]);self.store.finish_batch(bid)
        self.manager.recover();self.rid=self.worker.ids[0];self.phases=[];self.policy=None
        self.manager.model.metrics=dict(calls=10,prompt_tokens=100,completion_tokens=50,generation_seconds=5,peak_bytes=8192)

    def row(self):
        with self.store.connection() as db:return dict(db.execute('SELECT * FROM analysis_runs WHERE id=?',(self.rid,)).fetchone())

    def analyze(self,source,model,check,**options):
        check()
        for phase in ('loading','chunking','chapters'):options['phase'](phase)
        options['save']({'synthetic':True},.5);options['phase']('summary')
        for key,amount in dict(calls=2,prompt_tokens=20,completion_tokens=5,generation_seconds=1.5).items():model.metrics[key]+=amount
        return {'synthetic':'payload'}

    def assemble(self,source,payload,run,identity,metrics):
        self.assertEqual(source.source_revision,0)
        self.assertEqual(self.phases[-1],'validating')
        if self.policy=='shutdown':self.worker.stop_event.set()
        if self.policy=='changed_request':
            with self.store.connection() as db:db.execute("UPDATE analysis_requests SET source_snapshot=source_snapshot || ' ' WHERE id=?",(run['request_id'],))
        return dict(synthetic=True,metrics=metrics)

    def execute(self):
        actual=self.manager._update
        def update(rid,**values):
            if 'phase' in values:self.phases.append(values['phase'])
            return actual(rid,**values)
        with patch('backend.app.analysis_service.analyze',side_effect=self.analyze) as generate,patch('backend.app.analysis_service.assemble',side_effect=self.assemble):
            with patch.object(self.manager,'_update',side_effect=update):self.manager.execute(self.rid)
        return generate

    def test_phase_order_metrics_delta_and_single_publication(self):
        generate=self.execute();row=self.row()
        self.assertEqual(self.phases,['loading','chunking','chapters','chapters','summary','validating'])
        self.assertEqual((row['state'],row['phase'],row['progress']),('completed','completed',1))
        self.assertEqual(json.loads(row['result'])['metrics'],dict(calls=2,prompt_tokens=20,completion_tokens=5,generation_seconds=1.5,peak_bytes=8192))
        self.assertEqual(generate.call_count,1);self.assertIsNone(self.manager.active);self.assertNotIn(self.rid,self.manager.notified)

    def test_shutdown_after_assembly_requeues_before_publication(self):
        self.policy='shutdown';self.execute();row=self.row()
        self.assertEqual((row['state'],row['phase'],row['result']),('queued','waiting_worker',None))

    def test_changed_fixed_request_is_not_published(self):
        self.policy='changed_request';self.execute();row=self.row()
        self.assertEqual((row['state'],row['phase'],row['result']),('cancelled','cancelled',None))

    def test_invalid_snapshot_hash_never_starts_generation(self):
        with self.store.connection() as db:db.execute('UPDATE analysis_requests SET snapshot_hash=?',('0'*64,))
        generate=self.execute();row=self.row()
        generate.assert_not_called()
        self.assertEqual((row['state'],row['error_code']),('failed','ANALYSIS_FAILED'))
        self.assertEqual(row['error'],'고정 입력 또는 분석 설정이 변경되었습니다. 다시 요청해주세요.')

if __name__=='__main__':unittest.main()
