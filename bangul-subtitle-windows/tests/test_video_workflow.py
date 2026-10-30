"""Real service/SQLite workflow with deterministic models; no user media touched."""
from pathlib import Path
import queue
import tempfile
import unittest
from unittest.mock import patch

from backend.app.analysis_service import Analyses
from backend.app.config import Settings
from backend.app.errors import DomainError
from backend.app.store import Store
from backend.app.summary_service import Summaries
from backend.app.worker import Worker
from test_summary import Model


class VideoWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.settings=Settings(root=Path(self.temp.name))
        self.store=Store(self.settings.data/'workspace.sqlite3')
        self.worker=Worker(self.store,self.settings)
        self.analyses=Analyses(self.store,self.settings,self.worker,Model)
        self.summaries=Summaries(self.store,self.worker,Model(self.settings),auto_enabled=True)
        self.worker.analyses,self.worker.summaries=self.analyses,self.summaries
        self.events=[];self.snapshots=[];self.current=None;self.hook=lambda phase:None
        source=Path(self.temp.name)/'fixture.mp4';source.write_bytes(b'never decoded')
        self.bid=self.store.register([dict(id=jid,name=jid+'.mp4',relative_path=jid+'.mp4',path=source,digest=jid*64,duration=60) for jid in ('a','b')])
        self.store.start(self.bid,'turbo')
        self.resident=set()
        for label,model in (('titles',self.analyses.model),('summary',self.summaries.model)):
            generate=model.generate
            def model_generate(prompt,schema,check,original=generate):
                phase='titles' if 'titles' in schema['properties'] else 'chapter_note' if 'note' in schema['properties'] else 'summary'
                self.events.append((self.current,phase));self.snapshots.append(self.snapshot())
                self.hook(phase)
                return original(prompt,schema,check)
            model.generate=model_generate
            def start(check,key=label):
                check();self.resident.add(key);self.assertEqual(len(self.resident),1)
            def close(key=label):self.resident.discard(key)
            model.start=start;model.close=close
        encode=self.analyses.model.embedding.encode
        def embed(texts,check):
            self.events.append((self.current,'boundaries'));self.snapshots.append(self.snapshot())
            return encode(texts,check)
        self.analyses.model.embedding.encode=embed
        def stt(job):
            self.assertFalse(self.resident,'A text model must be released before the next STT')
            self.current=job['id'];self.events.append((self.current,'stt'))
            self.store.complete(job['id'],[dict(start=0,end=20,text='작업 전에 안전 점검을 합니다.'),dict(start=25,end=50,text='작업 후 도구를 정리합니다.')])
            self.snapshots.append(self.snapshot())
        self.stub=patch.object(self.worker,'_process_job',side_effect=stt)
        self.stub.start();self.addCleanup(self.stub.stop)

    def snapshot(self):return self.worker.progress_snapshot(self.store.batch(self.bid))

    def test_every_video_finishes_all_stages_before_next_stt(self):
        self.worker.batch(self.bid)
        self.assertEqual(self.events,[(j,p) for j in ('a','b') for p in ('stt','boundaries','titles','chapter_note','summary')])
        self.assertEqual(self.snapshot()['workflow_completed'],2)
        self.assertFalse(self.resident)
        self.assertTrue(self.worker.queue.empty(),'Inline execution must not enqueue duplicate work')
        self.assertEqual(self.snapshots[0]['completed'],1) # subtitle contract preserved
        self.assertEqual(self.snapshots[0]['workflow_completed'],0)
        self.assertEqual([s['jobs'][0]['workflow_phase'] for s in self.snapshots[:5]],
                         ['chapter_waiting','chapter_boundaries','chapter_titles','summary_generation','summary_generation'])
        self.assertTrue(all(s['workflow_completed']==0 for s in self.snapshots[:5]))
        self.assertEqual(self.snapshots[5]['workflow_completed'],1)
        self.assertTrue(all(j['workflow_finished']>=j['finished'] for j in self.snapshot()['jobs']))

    def test_model_missing_holds_next_video_and_resumes_without_repeating_stt(self):
        self.analyses.model.readiness=lambda:dict(available=False,reason='fixture missing')
        self.worker.batch(self.bid)
        self.assertEqual(self.events,[('a','stt')])
        value=self.snapshot();self.assertEqual(value['state'],'running')
        self.assertEqual(value['jobs'][0]['workflow_phase'],'chapter_blocked')
        self.assertEqual(value['workflow_completed'],0)
        self.analyses.model.readiness=lambda:dict(available=True,reason=None)
        self.worker.batch(self.bid)
        self.assertEqual(sum(p=='stt' for _,p in self.events),2)
        self.assertEqual(self.snapshot()['workflow_completed'],2)

    def test_pause_during_last_video_titles_resumes_only_remaining_summary(self):
        def pause(phase):
            if self.current=='b' and phase=='titles':self.store.request_stop(self.bid)
        self.hook=pause
        self.worker.batch(self.bid)
        self.assertEqual(self.store.batch(self.bid)['state'],'stopped')
        self.assertNotIn(('b','summary'),self.events)
        self.assertEqual(self.snapshot()['workflow_completed'],1)
        self.assertTrue(self.store.restart(self.bid))
        self.hook=lambda phase:None
        self.worker.batch(self.bid)
        self.assertEqual(self.events.count(('b','stt')),1)
        self.assertEqual(self.events.count(('b','titles')),1)
        self.assertEqual(self.events.count(('b','summary')),1)
        self.assertEqual(self.snapshot()['workflow_completed'],2)

    def test_pause_resource_wait_cannot_be_bypassed_by_recovery(self):
        self.analyses.model.readiness=lambda:dict(available=False,reason='missing')
        self.worker.batch(self.bid);self.store.request_stop(self.bid)
        self.analyses.model.readiness=lambda:dict(available=True,reason=None)
        self.assertEqual(self.analyses.recover(),[])
        self.assertEqual(self.summaries.recover(),[])
        self.assertEqual(self.store.batch(self.bid)['state'],'stopped')
        self.store.restart(self.bid);self.worker.batch(self.bid)
        self.assertEqual(self.snapshot()['workflow_completed'],2)

    def test_summary_failure_keeps_subtitles_and_does_not_report_completion(self):
        def fail(phase):
            if self.current=='a' and phase=='summary':raise DomainError('fixture summary failed')
        self.hook=fail;self.worker.batch(self.bid)
        self.assertEqual(self.snapshot()['workflow_completed'],1)
        self.assertEqual(self.snapshot()['workflow_failed'],1)
        self.assertEqual(self.snapshot()['jobs'][0]['workflow_phase'],'summary_failed')
        self.assertEqual(self.store.job('a')['state'],'completed')
        self.assertTrue(self.store.result('a')['recognition_original'])
        self.assertTrue(self.analyses.status('a')['available'])
        self.assertEqual(self.events[-1],('b','summary'))

    def test_saved_edit_removes_completion_until_results_are_refreshed(self):
        self.worker.batch(self.bid)
        row=self.store.result('a')['segments'][0]
        self.store.save('a',0,[dict(id=row['id'],text='작업 전에 안전 점검 결과를 기록합니다.')])
        value=self.snapshot()
        self.assertEqual(value['workflow_completed'],1)
        self.assertEqual(value['jobs'][0]['workflow_phase'],'chapter_stale')

    def test_progress_storage_failure_does_not_invent_completion(self):
        self.worker.batch(self.bid)
        with patch('backend.app.workflow_status.snapshot',side_effect=OSError('fixture DB failure')):
            value=self.snapshot()
        self.assertEqual(value['completed'],2)
        self.assertEqual(value['workflow_completed'],0)
        self.assertTrue(value['storage_error'])

    def test_title_failure_preserves_boundary_completion_and_continues(self):
        def fail(phase):
            if self.current=='a' and phase=='titles':raise DomainError('fixture title failed')
        self.hook=fail;self.worker.batch(self.bid)
        self.assertEqual(self.snapshot()['jobs'][0]['workflow_phase'],'chapter_titles_failed')
        self.assertEqual(self.snapshot()['workflow_completed'],1)

    def test_idle_resume_failure_uses_same_batch_recovery(self):
        self.worker.queue.put(None)
        original=self.worker.queue.get
        first=True
        def get(*args,**kwargs):
            nonlocal first
            if first:first=False;raise queue.Empty()
            return original(*args,**kwargs)
        with patch.object(self.worker.queue,'get',side_effect=get),patch.object(self.worker,'batch',side_effect=OSError('fixture resume failure')):
            self.worker.run()
        self.assertEqual(self.store.batch(self.bid)['state'],'failed')
        self.assertFalse(self.worker.fault)

    def test_inline_summary_storage_failure_is_recovered_as_summary_and_batch(self):
        def broken(rid):
            with self.store.connection() as db:
                db.execute("UPDATE summary_runs SET state='running' WHERE id=?",(rid,))
            raise OSError('fixture summary write failure')
        with patch.object(self.summaries,'execute',side_effect=broken):
            with self.assertRaises(OSError):self.worker.batch(self.bid)
        self.worker._recover_safely(('batch',self.bid),OSError())
        self.assertIsNone(self.worker.inline_operation)
        self.assertEqual(self.summaries.status('a')['status'],'failed')
        self.assertEqual(self.store.job('a')['state'],'completed')
        self.assertEqual(self.store.job('b')['state'],'failed')
        self.assertFalse(self.worker.fault)


if __name__=='__main__':unittest.main()
