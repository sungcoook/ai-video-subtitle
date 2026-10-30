"""Crash-window and revision tests using isolated SQLite, no native process."""
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest

from backend.app.analysis_service import Analyses
from backend.app.store import Store,DomainError
from test_analysis_topics import Model


class TextModel(Model):
    identity={'model':'synthetic','revision':'1'}
    def __init__(self,settings):
        super().__init__();self.available=True
    def readiness(self):return dict(available=self.available,reason=None if self.available else 'fixture unavailable')
    def close(self):pass


class Worker:
    def __init__(self):self.ids=[];self.stop_event=threading.Event()
    def ensure_available(self):pass
    def submit_analysis(self,rid):self.ids.append(rid)


class RequestTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=Store(Path(self.temp.name)/'workspace.sqlite3')
        self.worker=Worker();self.manager=Analyses(self.store,SimpleNamespace(cpu_threads=2),self.worker,TextModel)
        self.bid=self.store.register([dict(id='a',name='합성.mp4',relative_path='합성.mp4',path=Path(self.temp.name)/'not-read.mp4',digest='a'*64,duration=30)])
        self.store.start(self.bid,'turbo')
        self.store.complete('a',[dict(start=0,end=10,text='점검한다.'),dict(start=15,end=25,text='이상 시 작업하지 않는다.')])
        self.store.finish_batch(self.bid)
    def rows(self,table):
        with self.store.connection() as db:return [dict(r) for r in db.execute('SELECT * FROM '+table)]
    def restart(self):
        self.worker=Worker();self.manager=Analyses(self.store,SimpleNamespace(cpu_threads=2),self.worker,TextModel)
        self.manager.recover()
    def execute(self):
        self.manager.recover()
        for rid in self.worker.ids[:]:self.manager.execute(rid)

    def test_stt_commit_already_contains_request_before_memory_queue(self):
        rows=self.rows('analysis_requests')
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['state'],'pending')
        self.assertEqual(self.worker.ids,[])
        self.restart();self.execute()
        self.assertTrue(self.manager.status('a')['available'])
        self.assertEqual(len(self.rows('analysis_runs')),1)

    def test_materialization_then_crash_and_duplicate_notifications_execute_once(self):
        self.manager.recover();rid=self.worker.ids[0]
        self.restart();self.assertEqual(self.worker.ids,[rid])
        self.manager.execute(rid);calls=len(self.manager.model.calls)
        self.manager.execute(rid);self.manager.recover()
        self.assertEqual(len(self.manager.model.calls),calls)
        self.assertEqual(len(self.rows('analysis_runs')),1)

    def test_model_missing_preserves_pending_then_same_resource_resumes(self):
        self.manager.model.available=False;self.manager.recover();self.manager.recover()
        self.assertEqual(self.worker.ids,[])
        self.assertEqual(self.rows('analysis_requests')[0]['blocked_reason'],'MODEL_MISSING')
        self.assertEqual(self.store.job('a')['state'],'completed')
        self.manager.model.available=True;self.execute()
        self.assertTrue(self.manager.status('a')['available'])

    def test_cancel_pending_and_queued_do_not_revive_after_restart(self):
        self.manager.cancel('a');self.restart()
        self.assertEqual(self.worker.ids,[])
        self.assertEqual(self.rows('analysis_requests')[0]['state'],'cancelled')
        self.manager.request('a');self.manager.cancel('a');self.restart()
        self.assertEqual(self.worker.ids,[])
        self.assertEqual(self.rows('analysis_runs')[0]['state'],'cancelled')

    def test_pending_r0_survives_save_and_finishes_stale_without_text_loss(self):
        row=self.store.result('a')['segments'][0]
        self.store.save('a',0,[dict(id=row['id'],text='사용자 수정이다.')])
        self.execute();status=self.manager.status('a')
        self.assertEqual(status['execution_status'],'completed')
        self.assertEqual(status['freshness'],'stale')
        run=self.rows('analysis_runs')[0]
        self.assertEqual(json.loads(run['result'])['source_revision'],0)
        self.assertEqual(self.store.result('a')['segments'][0]['saved_text'],'사용자 수정이다.')

    def test_conflicting_active_source_requires_cancel(self):
        self.manager.recover()
        row=self.store.result('a')['segments'][0]
        self.store.save('a',0,[dict(id=row['id'],text='사용자 수정이다.')])
        with self.assertRaises(DomainError) as error:self.manager.request('a')
        self.assertEqual(error.exception.code,'ACTIVE_SOURCE_CONFLICT')

    def test_shutdown_interruption_resumes_instead_of_user_cancel(self):
        self.manager.recover();rid=self.worker.ids[0]
        def stop(*args):self.manager.stopping.set();raise InterruptedError()
        self.manager.model.generate=stop;self.manager.execute(rid)
        self.assertEqual(self.rows('analysis_runs')[0]['state'],'queued')
        self.restart();self.execute()
        self.assertTrue(self.manager.status('a')['available'])

    def test_configuration_change_is_blocked_until_explicit_refresh(self):
        self.manager.model.fingerprint='different';self.manager.recover()
        self.assertEqual(self.rows('analysis_requests')[0]['blocked_reason'],'CONFIG_CHANGED')
        self.manager.request('a');self.execute()
        self.assertTrue(self.manager.status('a')['available'])
        self.assertEqual(self.rows('analysis_requests')[0]['state'],'cancelled')

    def test_reset_in_progress_never_materializes_pending_request(self):
        with self.store.connection() as db:db.execute("UPDATE batches SET state='resetting' WHERE id=?",(self.bid,))
        self.manager.recover()
        self.assertEqual(self.worker.ids,[])
        self.assertEqual(self.rows('analysis_requests')[0]['state'],'pending')


if __name__=='__main__':unittest.main()
