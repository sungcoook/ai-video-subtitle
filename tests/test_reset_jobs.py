import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.reset_jobs import ResetJobs
from backend.app.store import Store, DomainError
from backend.app.worker import Worker
from backend.app.upload_storage import UploadStorage


class ResetTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.settings=Settings(root=self.root)
        self.settings.uploads.mkdir(); self.settings.outputs.mkdir()
        self.store=Store(self.settings.data/'db.sqlite')
        def make(name,count):
            entries=[]
            for i in range(count):
                identifier=f'{name}{i}'; path=self.settings.uploads/(identifier+'.mp4');path.write_bytes(identifier.encode())
                entries.append(dict(id=identifier,name=identifier+'.mp4',relative_path=identifier+'.mp4',path=path,digest='fixture',duration=4))
            return self.store.register(entries)
        self.bid=make('a',2); self.other=make('b',1)
        self.store.start(self.bid,'small');self.store.claim_job('a0')
        self.store.complete('a0',[dict(start=0,end=1,text='Original.')])
        row=self.store.segments('a0')[0]
        self.store.save('a0',0,[dict(id=row['id'],text='Saved.')])
        self.store.request_stop(self.bid)
        self.reset=ResetJobs(self.store,self.settings)
        self.protected={}
        for path in (self.root/'models/model.bin',self.root/'backups/backup.zip',self.root/'terms.csv'):
            path.parent.mkdir(exist_ok=True,parents=True); path.write_bytes(b'PROTECTED'); self.protected[path]=path.read_bytes()

    def plan(self): return self.reset.plan(self.bid)['plan_key']

    def group_uploads(self, identifiers=('a0','a1')):
        storage=UploadStorage(self.settings.uploads,self.bid)
        paths=[]
        for identifier in identifiers:
            job=self.store.job(identifier)
            path=storage.create(identifier,'수업.mp4')
            Path(job['path']).replace(path)
            with self.store.connection() as db:
                db.execute('UPDATE jobs SET path=?,name=? WHERE id=?',(str(path),path.name,identifier))
            paths.append(path)
        storage.cleanup(keep_files=True)
        return paths

    def test_grouped_reset_removes_only_selected_batch_and_empty_container(self):
        paths=self.group_uploads()
        other=self.store.batch(self.other)
        self.assertTrue(self.reset.reset(self.bid,self.plan())['reset_complete'])
        self.assertTrue(all(not p.exists() for p in paths))
        self.assertFalse((self.settings.uploads/self.bid).exists())
        self.assertEqual(self.store.batch(self.other),other)
        self.assertTrue((self.settings.uploads/'b0.mp4').is_file())

    def test_mixed_legacy_and_grouped_batch_can_be_reset(self):
        self.group_uploads(('a0',))
        self.assertTrue((self.settings.uploads/'a1.mp4').is_file())
        self.assertTrue(self.reset.reset(self.bid,self.plan())['reset_complete'])
        self.assertFalse((self.settings.uploads/'a1.mp4').exists())
        self.assertFalse((self.settings.uploads/self.bid).exists())
        self.assertTrue((self.settings.uploads/'b0.mp4').is_file())

    def test_grouped_reset_recovers_after_partial_directory_move(self):
        paths=self.group_uploads(); key=self.plan(); original=Path.rename; count=0
        def fail_second(path,target):
            nonlocal count
            if path.parent==self.settings.uploads/self.bid:
                count+=1
                if count==2:raise OSError('injected grouped move failure')
            return original(path,target)
        with patch.object(Path,'rename',new=fail_second),self.assertRaises(DomainError):
            self.reset.reset(self.bid,key)
        self.assertEqual(self.store.batch(self.bid)['state'],'reset_failed')
        reopened=ResetJobs(Store(self.store.path),self.settings)
        reopened.recover()
        self.assertEqual(reopened.intent(self.bid)['state'],'done')
        self.assertTrue(all(not p.exists() for p in paths))
        self.assertFalse((self.settings.uploads/self.bid).exists())

    def test_grouped_reset_refuses_unknown_video_folder_files_and_shared_paths(self):
        paths=self.group_uploads()
        unexpected=paths[0].parent/'unrelated.txt'; unexpected.write_bytes(b'protected')
        with self.assertRaises(DomainError):self.plan()
        self.assertEqual(unexpected.read_bytes(),b'protected')
        unexpected.unlink()
        with self.store.connection() as db:
            db.execute("UPDATE jobs SET path=? WHERE id='b0'",(str(paths[0]),))
        with self.assertRaises(DomainError):self.plan()
        self.assertTrue(all(p.is_file() for p in paths))

    def test_grouped_reset_keeps_unknown_batch_folder_files(self):
        self.group_uploads()
        extra=self.settings.uploads/self.bid/'unrelated.txt';extra.write_bytes(b'protected')
        self.assertTrue(self.reset.reset(self.bid,self.plan())['reset_complete'])
        self.assertEqual(extra.read_bytes(),b'protected')
        self.assertEqual(list(extra.parent.iterdir()),[extra])

    def test_scoped_reset_removes_result_and_uploads_and_is_idempotent(self):
        before=self.store.batch(self.other)
        cp=self.settings.data/'checkpoints/a1';cp.mkdir(parents=True);(cp/'audio.npy').write_bytes(b'partial')
        with self.assertRaises(Exception):
            with self.store.connection() as db: db.execute("DELETE FROM recognition_originals WHERE job_id='a0'")
        key=self.plan(); result=self.reset.reset(self.bid,key)
        self.assertTrue(result['reset_complete'])
        self.assertEqual(self.reset.reset(self.bid,key),result)
        self.assertFalse((self.settings.uploads/'a0.mp4').exists())
        self.assertFalse(cp.exists())
        self.assertEqual(self.store.batch(self.other),before)
        self.assertTrue((self.settings.uploads/'b0.mp4').exists())
        for path,data in self.protected.items():self.assertEqual(path.read_bytes(),data)
        with self.store.connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM recognition_originals').fetchone()[0],0)
        # stale queued batch token must not fault the shared worker
        worker=Worker(self.store,self.settings)
        worker.batch(self.bid)
        self.assertIsNone(worker.fault)

    def test_rename_failure_and_reopen_recover(self):
        key=self.plan(); original=Path.rename; count=[0]
        def fail_second(path,target):
            count[0]+=1
            if count[0]==2: raise OSError('injected move failure')
            return original(path,target)
        with patch('pathlib.Path.rename',new=fail_second):
            with self.assertRaises(DomainError): self.reset.reset(self.bid,key)
        self.assertEqual(self.store.batch(self.bid)['state'],'reset_failed')
        with self.assertRaises(DomainError): self.store.restart(self.bid)
        self.assertEqual(len(self.store.result('a0')['segments']),1)
        self.reset=ResetJobs(Store(self.store.path),self.settings)
        self.reset.recover()
        self.assertEqual(self.reset.intent(self.bid)['state'],'done')

    def test_db_failure_rolls_back_scoped_deletion_and_can_retry(self):
        key=self.plan()
        with self.store.connection() as db:
            db.execute("CREATE TRIGGER fail_reset BEFORE DELETE ON jobs BEGIN SELECT RAISE(ABORT,'injected'); END")
        with self.assertRaises(DomainError):self.reset.reset(self.bid,key)
        self.assertEqual(len(self.store.result('a0')['segments']),1)
        with self.store.connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM recognition_originals').fetchone()[0],1)
            db.execute('DROP TRIGGER fail_reset')
        self.assertTrue(self.reset.reset(self.bid,key)['reset_complete'])

    def test_purge_failure_keeps_tombstone_and_recover_finishes(self):
        key=self.plan()
        with patch('backend.app.reset_jobs.shutil.rmtree',side_effect=PermissionError('injected')):
            with self.assertRaises(DomainError):self.reset.reset(self.bid,key)
        self.assertEqual(self.reset.intent(self.bid)['state'],'purging')
        self.assertEqual(self.store.batch(self.bid)['state'],'reset_failed')
        self.reset.recover();self.assertEqual(self.reset.intent(self.bid)['state'],'done')

    def test_unsafe_shared_and_symlink_sources_are_rejected(self):
        source=self.settings.uploads/'a1.mp4'
        with self.store.connection() as db:db.execute("UPDATE jobs SET path=? WHERE id='b0'",(str(source),))
        with self.assertRaises(DomainError):self.plan()
        with self.store.connection() as db:db.execute("UPDATE jobs SET path=? WHERE id='b0'",(str(self.settings.uploads/'b0.mp4'),))
        hardlink=self.root/'other-link'
        os.link(source,hardlink)
        with self.assertRaises(DomainError):self.plan()
        hardlink.unlink()
        outside=self.root/'outside.mp4';outside.write_bytes(b'protected')
        with self.store.connection() as db:db.execute("UPDATE jobs SET path=? WHERE id='a1'",(str(outside),))
        with self.assertRaises(DomainError):self.plan()
        self.assertEqual(outside.read_bytes(),b'protected')

    def test_active_render_and_stale_confirmation_block_reset(self):
        key=self.plan()
        render,_=self.store.create_render('a0',1)
        with self.assertRaises(DomainError):self.reset.reset(self.bid,key)
        self.store.update_render(render['id'],'failed',error='test')
        with self.assertRaises(DomainError):self.reset.reset(self.bid,key)

    def test_api_requires_confirmation_and_stopped_state(self):
        # A separate application storage, never the fixtures above or production.
        settings=Settings(root=self.root/'api')
        with TestClient(create_app(settings,model_factory=lambda _:None)) as client:
            store=client.app.state.store; source=settings.uploads/'api.mp4'; source.write_bytes(b'fixture')
            bid=store.register([dict(id='api',name='api.mp4',relative_path='api.mp4',path=source,digest='x',duration=4)])
            headers={'X-Workspace-Token':client.get('/api/config').json()['token']}
            self.assertEqual(client.get(f'/api/batches/{bid}/reset-plan').status_code,409)
            store.start(bid,'small');store.request_stop(bid)
            plan=client.get(f'/api/batches/{bid}/reset-plan').json()
            self.assertEqual(client.post(f'/api/batches/{bid}/reset',headers=headers,json={'plan_key':plan['plan_key']}).status_code,422)
            response=client.post(f'/api/batches/{bid}/reset',headers=headers,json={'plan_key':plan['plan_key'],'confirm':True})
            self.assertEqual(response.status_code,200)
            self.assertTrue(response.json()['reset_complete'])

    def test_owned_mp4_zip_and_metadata_are_removed_not_other_outputs(self):
        render,_=self.store.create_render('a0',1)
        folder=self.settings.outputs/render['id'];folder.mkdir()
        (folder/'captions.srt').write_bytes(b'caption'); video=folder/'subtitled.mp4';video.write_bytes(b'mp4')
        self.store.update_render(render['id'],'completed',path=video)
        zid='1'*32;zipfolder=self.settings.outputs/'batch_downloads'/zid;zipfolder.mkdir(parents=True)
        (zipfolder/'.batch-export').touch();(zipfolder/'download.zip').write_bytes(b'zip')
        other=self.settings.outputs/'other-output';other.mkdir();(other/'file').write_bytes(b'protected')
        manager=SimpleNamespace(lock=threading.RLock(),tasks={zid:dict(batch_id=self.bid,state='ready',_leases=0,_folder=zipfolder)})
        self.reset.downloads=manager
        self.assertTrue(self.reset.reset(self.bid,self.plan())['reset_complete'])
        self.assertFalse(folder.exists());self.assertFalse(zipfolder.exists())
        self.assertEqual((other/'file').read_bytes(),b'protected');self.assertEqual(manager.tasks,{})

    def test_zip_lease_and_symlink_detection_block_plan(self):
        self.reset.downloads=SimpleNamespace(lock=threading.RLock(),tasks={'zip':dict(batch_id=self.bid,state='ready',_leases=1)})
        with self.assertRaises(DomainError):self.plan()
        self.reset.downloads=None
        source=self.settings.uploads/'a1.mp4'
        original=Path.is_symlink
        with patch('pathlib.Path.is_symlink',new=lambda p:p==source or original(p)):
            with self.assertRaises(DomainError):self.plan()

    def test_unsafe_quarantine_enters_retryable_failure_without_moving_input(self):
        key=self.plan()
        from backend.app.checkpoints import safe_directory
        def guard(root,identifier):
            if root==self.reset.trash: raise DomainError('unsafe quarantine',409)
            return safe_directory(root,identifier)
        with patch('backend.app.reset_jobs.safe_directory',side_effect=guard):
            with self.assertRaises(DomainError):self.reset.reset(self.bid,key)
        self.assertEqual(self.store.batch(self.bid)['state'],'reset_failed')
        self.assertTrue((self.settings.uploads/'a0.mp4').exists())
        self.assertTrue(self.reset.reset(self.bid,key)['reset_complete'])
