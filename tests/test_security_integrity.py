"""Synthetic regression cases; never touch the operating database or dictionary."""
import json
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend.app.config import Settings
from backend.app.main import create_app, probe
from backend.app.store import Store, DomainError
from backend.app.checkpoints import Checkpoints
from backend.app.worker import Worker
from tests.test_app import video_bytes


class SecurityIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.settings=Settings(root=self.root)
        self.app=create_app(self.settings,model_factory=lambda _:None)
        self.client=TestClient(self.app,raise_server_exceptions=False);self.client.__enter__()
        self.addCleanup(self.client.__exit__,None,None,None)
        self.headers={'X-Workspace-Token':self.client.get('/api/config').json()['token']}
        self.store=self.app.state.store;self.source=self.root/'synthetic.mp4';self.source.write_bytes(video_bytes(1))
        self.bid=self.store.register([dict(id='job',name='synthetic.mp4',relative_path='synthetic.mp4',path=self.source,digest='synthetic',duration=1)])
        self.store.start(self.bid,'small')

    def complete(self):
        self.store.complete('job',[dict(start=0,end=.8,text='original')]);self.store.finish_batch(self.bid)
        return self.store.result('job')['segments'][0]['id']

    def test_invalid_generated_bounds_are_not_saved(self):
        for segments in [[dict(start=0,end=2,text='outside')],[dict(start=.8,end=.5,text='reverse')],
                         [dict(start=0,end=.7,text='first'),dict(start=.5,end=.8,text='overlap')]]:
            with self.subTest(segments=segments),self.assertRaises(DomainError):self.store.complete('job',segments)
            with self.store.connection() as db:
                self.assertEqual(db.execute('SELECT count(*) FROM recognition_originals').fetchone()[0],0)
                self.assertEqual(db.execute('SELECT count(*) FROM segments').fetchone()[0],0)

    def test_save_does_not_read_after_commit(self):
        sid=self.complete()
        with patch.object(self.store,'result',side_effect=OSError('postcommit read unavailable')):
            response=self.client.put('/api/videos/job/subtitles',headers=self.headers,json={'revision':0,'changes':[{'id':sid,'text':'updated'}]})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['job']['revision'],1)
        self.assertEqual(response.json()['segments'][0]['saved_text'],'updated')

    def test_response_snapshot_error_rolls_back(self):
        sid=self.complete()
        with patch.object(self.store,'_result',side_effect=OSError('snapshot failed')):
            response=self.client.put('/api/videos/job/subtitles',headers=self.headers,json={'revision':0,'changes':[{'id':sid,'text':'must rollback'}]})
        self.assertEqual(response.status_code,500)
        result=self.store.result('job');self.assertEqual(result['job']['revision'],0)
        self.assertEqual(result['segments'][0]['saved_text'],'original')

    def test_failed_corrupt_checkpoint_requires_explicit_retry_confirmation(self):
        self.store.claim_job('job')
        cp=Checkpoints(self.store,self.settings)
        cp.open(self.store.job('job'),Worker.inference_options(self.store.job('job')),create=True)
        with self.store.connection() as db:db.execute("UPDATE inference_checkpoints SET digest='broken'")
        self.store.fail_job('job','synthetic failure');self.store.finish_batch(self.bid)
        rejected=self.client.post('/api/videos/job/retry',headers=self.headers)
        self.assertEqual(rejected.status_code,409,rejected.text)
        self.assertEqual(self.store.job('job')['state'],'failed')
        # Observe a single actual queue submission without running ASR.
        with patch.object(self.app.state.worker,'submit_batch') as submit:
            accepted=self.client.post('/api/videos/job/retry',headers=self.headers,json={'allow_from_beginning':True})
            duplicate=self.client.post('/api/videos/job/retry',headers=self.headers,json={'allow_from_beginning':True})
        self.assertEqual(accepted.status_code,200,accepted.text);self.assertEqual(duplicate.status_code,409)
        submit.assert_called_once_with(self.bid)
        with self.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM inference_checkpoints').fetchone()[0],0)
        self.assertTrue(self.source.is_file())

    def test_zip_secondary_cleanup_failure_keeps_thread_and_followup_work(self):
        self.complete();manager=self.app.state.batch_downloads
        task={'id':'injected','state':'queued','_folder':manager.root/uuid.uuid4().hex,'_leases':0,
              'current_name':'synthetic','_cancel':threading.Event()}
        with patch.object(manager,'_check',side_effect=RuntimeError('first failure')),patch.object(manager,'_delete_folder',side_effect=OSError('cleanup failure')):
            manager.tasks['injected']=task;manager.queue.put('injected')
            deadline=time.monotonic()+3
            while task['state']!='failed' and time.monotonic()<deadline:time.sleep(.01)
            self.assertEqual(task['state'],'failed');self.assertTrue(manager.thread.is_alive())
        plan=manager.plan(self.bid,'txt');following=manager.start(self.bid,'txt','utf-8',plan['plan_key'],False,True)
        deadline=time.monotonic()+3
        while manager.status(following['id'])['state'] not in ('ready','failed') and time.monotonic()<deadline:time.sleep(.02)
        self.assertEqual(manager.status(following['id'])['state'],'ready')

    def test_malformed_origin_is_rejected_without_server_error(self):
        response=self.client.put('/api/videos/job/subtitles',headers={**self.headers,'Origin':'https://['},json={'revision':0,'changes':[]})
        self.assertEqual(response.status_code,403)

    def test_media_symlink_cannot_be_read_or_checkpointed(self):
        from backend.app.file_safety import regular_media_file
        # Real symlink creation may need Windows privileges; use the same guard
        # with a deterministic mock plus a separate hardlink test below.
        with patch.object(Path,'is_symlink',return_value=True):
            with self.assertRaises(DomainError):regular_media_file(self.source)
            response=self.client.get('/api/videos/job/source')
        self.assertEqual(response.status_code,409)

    def test_media_hardlink_is_rejected(self):
        from backend.app.file_safety import regular_media_file
        link=self.root/'shared.mp4';link.hardlink_to(self.source)
        with self.assertRaises(DomainError):regular_media_file(link)

    def test_plain_valid_mp4_ignores_untrusted_content_type(self):
        response=self.client.post('/api/uploads',headers=self.headers,files={'files':('safe.mp4',self.source.read_bytes(),'text/plain')})
        self.assertEqual(response.status_code,200);self.assertEqual(response.json()['accepted'],1)

    def test_actual_container_must_match_supported_family(self):
        class Container:
            streams=type('Streams',(),{'video':[object()]})();duration=1000000
            format=type('Format',(),{'name':'hls'})()
            def __enter__(self):return self
            def __exit__(self,*args):pass
        with patch('backend.app.main.av.open',return_value=Container()):
            with self.assertRaises(DomainError):probe(self.source)

    def test_playlist_disguised_as_mp4_is_rejected(self):
        disguised = self.root/'playlist.mp4'
        disguised.write_text('#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nmissing.ts\n#EXT-X-ENDLIST\n')
        with self.assertRaises(DomainError): probe(disguised)

    def test_cross_job_segment_id_and_stale_revision_do_not_change_data(self):
        sid=self.complete()
        for revision,identifier in [(1,sid),(0,'different-job-id')]:
            response=self.client.put('/api/videos/job/subtitles',headers=self.headers,json={'revision':revision,'changes':[{'id':identifier,'text':'blocked'}]})
            self.assertIn(response.status_code,(400,409))
        self.assertEqual(self.store.result('job')['segments'][0]['saved_text'],'original')

    def test_online_backup_restore_and_overwrite_protection(self):
        from scripts.backup_workspace import backup_database, inspect_database
        sid = self.complete()
        self.store.save('job', 0, [{'id':sid, 'text':'saved snapshot'}])
        backup = self.root/'backup.sqlite3'
        restored = self.root/'restored.sqlite3'
        report = backup_database(self.store.path, backup)
        self.assertEqual(report['integrity'], ['ok'])
        backup_database(backup, restored)
        self.assertEqual(inspect_database(restored), report)
        other = Store(restored).result('job')
        self.assertEqual(other['job']['revision'], 1)
        self.assertEqual(other['segments'][0]['saved_text'], 'saved snapshot')
        self.assertEqual(other['recognition_original'][0]['text'], 'original')
        before = backup.read_bytes()
        with self.assertRaises(FileExistsError): backup_database(self.store.path, backup)
        self.assertEqual(backup.read_bytes(), before)

    def test_concurrent_revision_saves_only_one_commits(self):
        sid = self.complete()
        barrier = threading.Barrier(2)
        outcomes = []
        def save(text):
            barrier.wait()
            try:
                self.store.save('job', 0, [{'id':sid, 'text':text}])
                outcomes.append(200)
            except DomainError as exc: outcomes.append(exc.status)
        threads = [threading.Thread(target=save, args=(text,)) for text in ('first','second')]
        for thread in threads: thread.start()
        for thread in threads: thread.join(5); self.assertFalse(thread.is_alive())
        self.assertEqual(sorted(outcomes), [200,409])
        self.assertEqual(self.store.result('job')['job']['revision'], 1)


if __name__=='__main__':unittest.main()
