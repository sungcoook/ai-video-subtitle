"""Original-name uploads, isolated batches, failures and legacy compatibility."""
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.checkpoints import Checkpoints
from backend.app.main import create_app
from backend.app.store import DomainError, Store
from backend.app.upload_storage import UploadStorage, validate_upload_name
from backend.app.worker import Worker
from tests.test_app import video_bytes


class UploadStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.settings = Settings(root=self.root)
        self.client = TestClient(create_app(self.settings, model_factory=lambda _: None),
                                 raise_server_exceptions=False)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.headers = {'X-Workspace-Token': self.client.get('/api/config').json()['token']}
        self.store = self.client.app.state.store
        self.video = video_bytes(1)

    def upload(self, files, batch_id='', paths=None):
        data = {'batch_id': batch_id}
        if paths is not None:
            data['relative_paths'] = json.dumps(paths)
        return self.client.post('/api/uploads', headers=self.headers, data=data,
            files=[('files', (name, content, 'video/mp4')) for name, content in files])

    def path(self, batch, job):
        path = Path(self.store.job(job['id'])['path'])
        self.assertEqual(path, self.settings.uploads / batch['id'] / job['id'] / job['name'])
        return path

    def test_original_unicode_name_case_bytes_digest_and_source_response(self):
        name = "한글 영상 (원본) #1's.MP4"
        result = self.upload([(name, self.video)]).json()
        self.assertEqual(result['accepted'], 1)
        batch = result['batch']; job = batch['jobs'][0]
        path = self.path(batch, job)
        self.assertEqual(path.name, name)
        self.assertEqual(path.read_bytes(), self.video)
        self.assertEqual(self.store.job(job['id'])['digest'], hashlib.sha256(self.video).hexdigest())
        url = f"/api/videos/{job['id']}/source"
        self.assertEqual(self.client.get(url).content, self.video)
        self.assertEqual(self.client.head(url).status_code, 200)
        ranged = self.client.get(url, headers={'Range': 'bytes=0-31'})
        self.assertEqual(ranged.status_code, 206)
        self.assertEqual(ranged.content, self.video[:32])

    def test_same_name_different_batches_never_changes_previous_video_or_subtitles(self):
        first = self.upload([('수업.mp4', self.video)]).json()['batch']
        job = first['jobs'][0]; before = self.path(first, job)
        self.store.start(first['id'], 'small')
        self.store.complete(job['id'], [dict(start=0, end=.8, text='첫 작업 자막')])
        self.store.finish_batch(first['id'])
        second_video = video_bytes(2)
        second = self.upload([('수업.mp4', second_video)]).json()['batch']
        after = self.path(second, second['jobs'][0])
        self.assertNotEqual(before, after)
        self.assertEqual(before.name, after.name)
        self.assertEqual(before.read_bytes(), self.video)
        self.assertEqual(after.read_bytes(), second_video)
        self.assertEqual(self.client.get(f"/api/videos/{job['id']}/source").content, self.video)
        self.assertIn('첫 작업 자막', self.client.get(f"/api/videos/{job['id']}/download?format=srt").text)

    def test_same_name_in_folder_upload_and_later_append_keep_all_original_names(self):
        response = self.upload([('수업.mp4', self.video)] * 2,
                               paths=['폴더A/수업.mp4', '폴더B/수업.mp4'])
        self.assertEqual(response.status_code, 200, response.text)
        batch = response.json()['batch']
        first_paths = [self.path(batch, job) for job in batch['jobs']]
        more = self.upload([('수업.mp4', video_bytes(2))], batch_id=batch['id'],
                           paths=['폴더A/수업.mp4']).json()['batch']
        self.assertEqual(more['id'], batch['id'])
        paths = [self.path(more, job) for job in more['jobs']]
        self.assertEqual(len(set(paths)), 3)
        self.assertTrue(all(p.name == '수업.mp4' for p in paths))
        self.assertTrue(all(p.read_bytes() == self.video for p in first_paths))
        self.assertEqual(len(list(self.settings.uploads.iterdir())), 1)

    def test_legacy_flat_upload_can_append_without_moving_existing_media(self):
        legacy = self.settings.uploads / 'legacy.mp4'
        legacy.write_bytes(self.video)
        bid = self.store.register([dict(id='legacy', name='old-name.mp4', relative_path='old-name.mp4',
                                       path=legacy, digest='fixture', duration=1)])
        result = self.upload([('new-name.mp4', self.video)], batch_id=bid).json()
        self.assertEqual(result['accepted'], 1)
        self.assertEqual(result['batch']['id'], bid)
        new_job = next(j for j in result['batch']['jobs'] if j['id'] != 'legacy')
        self.assertEqual(self.path(result['batch'], new_job).name, 'new-name.mp4')
        self.assertEqual(Path(self.store.job('legacy')['path']), legacy)
        self.assertEqual(self.client.get('/api/videos/legacy/source').content, self.video)
        reopened = Store(self.store.path)
        self.assertEqual(reopened.job('legacy')['path'], str(legacy))
        self.assertTrue(Path(reopened.job(new_job['id'])['path']).is_file())

    def test_checkpoint_identity_and_restart_keep_original_named_input_path(self):
        batch = self.upload([('재개할 원본.mp4', self.video)]).json()['batch']
        jid = batch['jobs'][0]['id']
        path = self.path(batch, batch['jobs'][0])
        self.store.start(batch['id'], 'small')
        self.assertTrue(self.store.claim_job(jid))
        job = self.store.job(jid); options = Worker.inference_options(job)
        Checkpoints(self.store, self.settings).open(job, options, create=True)
        reopened = Store(self.store.path)
        reopened.recover()
        self.assertEqual(reopened.batch(batch['id'])['state'], 'stopped')
        payload = Checkpoints(reopened, self.settings).open(reopened.job(jid), options)
        self.assertEqual(payload['identity']['source_path'], str(path.resolve()))
        self.assertEqual(payload['identity']['source_sha256'], hashlib.sha256(self.video).hexdigest())
        self.assertTrue(reopened.restart(batch['id']))
        self.assertEqual(reopened.job(jid)['path'], str(path))
        self.assertEqual(Checkpoints(reopened, self.settings).open(reopened.job(jid), options), payload)

    def test_failed_registration_rolls_back_new_files_without_touching_previous_batch(self):
        first = self.upload([('수업.mp4', self.video)]).json()['batch']
        path = self.path(first, first['jobs'][0])
        with patch.object(self.store, 'register', side_effect=OSError('injected registration failure')):
            response = self.upload([('수업.mp4', video_bytes(2))])
        self.assertEqual(response.status_code, 503)  # UploadGuard maps storage OSError.
        self.assertEqual(list(self.settings.uploads.iterdir()), [path.parent.parent])
        self.assertEqual(path.read_bytes(), self.video)
        self.assertEqual(len(self.store.batches()), 1)

    def test_failed_append_removes_only_new_request_directories(self):
        batch = self.upload([('수업.mp4', self.video)]).json()['batch']
        original = self.path(batch, batch['jobs'][0])
        with patch.object(self.store, 'register', side_effect=OSError('injected append failure')):
            response = self.upload([('수업.mp4', video_bytes(2))], batch_id=batch['id'])
        self.assertEqual(response.status_code, 503)
        self.assertEqual(list(original.parent.parent.iterdir()), [original.parent])
        self.assertEqual(original.read_bytes(), self.video)
        self.assertEqual(len(self.store.batch(batch['id'])['jobs']), 1)

    def test_partial_rejection_and_all_invalid_uploads_leave_no_empty_folders(self):
        result = self.upload([('good.mp4', self.video), ('bad.mp4', b'broken')]).json()
        self.assertEqual((result['accepted'], len(result['rejected'])), (1, 1))
        batch = result['batch']; path = self.path(batch, batch['jobs'][0])
        self.assertEqual(list(path.parent.parent.iterdir()), [path.parent])
        invalid = self.upload([('another.mp4', b'broken')]).json()
        self.assertEqual(invalid['accepted'], 0)
        self.assertEqual(list(self.settings.uploads.iterdir()), [path.parent.parent])

    def test_unsafe_or_mismatched_names_are_rejected_without_sanitizing(self):
        for name in ('CON.mp4', 'bad?.mp4', 'bad*.mp4', 'NUL.MP4', 'folder/original.mp4'):
            with self.subTest(name=name):
                result = self.upload([(name, self.video)]).json()
                self.assertEqual(result['accepted'], 0)
        mismatch = self.upload([('original.mp4', self.video)], paths=['folder/renamed.mp4']).json()
        self.assertEqual(mismatch['accepted'], 0)
        self.assertEqual(list(self.settings.uploads.iterdir()), [])
        for name in ('../outside.mp4', 'a\\b.mp4', 'name.mp4 ', 'name.mp4.', 'x\x00.mp4'):
            with self.subTest(name=name), self.assertRaises(DomainError):
                validate_upload_name(name)

    def test_exclusive_folder_collisions_do_not_remove_or_overwrite_existing_files(self):
        first = UploadStorage(self.settings.uploads, 'batch')
        path = first.create('video', 'original.mp4')
        path.write_bytes(b'protected')
        first.cleanup(keep_files=True)
        second = UploadStorage(self.settings.uploads, 'batch', existing_batch=True)
        with self.assertRaises(DomainError):
            second.create('video', 'original.mp4')
        second.cleanup()
        third = UploadStorage(self.settings.uploads, 'batch')
        with self.assertRaises(DomainError):
            third.create('new-video', 'original.mp4')
        third.cleanup()
        self.assertEqual(path.read_bytes(), b'protected')

    def test_linked_parent_is_rejected_before_creating_files(self):
        storage = UploadStorage(self.settings.uploads, 'batch')
        original = Path.is_symlink
        with patch.object(Path, 'is_symlink', new=lambda p: p == self.settings.uploads or original(p)):
            with self.assertRaises(DomainError):
                storage.create('video', 'original.mp4')
        self.assertEqual(list(self.settings.uploads.iterdir()), [])

    def test_existing_new_batch_id_cannot_attach_to_another_batch(self):
        first = self.upload([('original.mp4', self.video)]).json()['batch']
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.register([], new_batch_id=first['id'])
        with self.assertRaises(ValueError):
            self.store.register([], new_batch_id='../outside')
        self.assertEqual(len(self.store.batch(first['id'])['jobs']), 1)


if __name__ == '__main__':
    unittest.main()
