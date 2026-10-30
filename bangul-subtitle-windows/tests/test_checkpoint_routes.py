"""Retry/restart persistence contracts using real SQLite and checkpoint files.

Only queue submission is replaced: no inference or user workspace is used.
"""
from contextlib import contextmanager
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from backend.app.checkpoints import Checkpoints
from backend.app.file_safety import sha256_file as digest_file
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.store import DomainError
from backend.app.worker import Worker


class CheckpointRouteTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings = Settings(root=Path(self.temp.name))
        self.client = TestClient(create_app(self.settings, model_factory=lambda _: None))
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))
        self.store = self.client.app.state.store
        self.headers = {'X-Workspace-Token': self.client.get('/api/config').json()['token']}
        submit = patch.object(self.client.app.state.worker, 'submit_batch')
        self.submit = submit.start()
        self.addCleanup(submit.stop)

    def batch(self, mode, specs, unstarted=()):
        """Create failed/stopped/interrupted jobs with real resumable audio."""
        entries = []
        for index, (jid, _) in enumerate(specs):
            source = self.settings.root / f'{index:02}-{jid}.mp4'
            source.write_bytes(b'synthetic source; never decoded')
            entries.append(dict(id=jid, name=source.name, relative_path=source.name,
                                path=source, digest=digest_file(source), duration=1))
        bid = self.store.register(entries)
        self.store.start(bid, 'turbo')
        for jid, kind in specs:
            if jid in unstarted:
                continue
            self.assertTrue(self.store.claim_job(jid))
            if kind is not None:
                job = self.store.job(jid)
                manager = Checkpoints(self.store, self.settings)
                payload = manager.open(job, Worker.inference_options(job), create=True)
                folder = manager.root / jid
                folder.mkdir(parents=True)
                audio = folder / 'audio.npy'
                np.save(audio, np.zeros(4, dtype=np.float32), allow_pickle=False)
                payload.update(status='prepared', samples=4, chunks=[dict(start=0, end=4)],
                               audio_sha256=digest_file(audio))
                manager.write(jid, payload)
                if kind == 'corrupt':
                    with self.store.connection() as db:
                        db.execute("UPDATE inference_checkpoints SET digest='corrupt' WHERE job_id=?", (jid,))
            if mode == 'retry':
                self.store.fail_job(jid, 'synthetic failure')
        if mode == 'restart':
            self.store.request_stop(bid)
            for jid, _ in specs:
                self.store.acknowledge_stop(jid)
        if mode != 'active':
            self.store.finish_batch(bid)
        return bid

    def database(self):
        with self.store.connection() as db:
            return tuple(db.iterdump())

    def checkpoints(self):
        with self.store.connection() as db:
            return {row['job_id']: (row['content'], row['digest'])
                    for row in db.execute('SELECT * FROM inference_checkpoints ORDER BY job_id')}

    def files(self):
        root = self.settings.data / 'checkpoints'
        return {str(path.relative_to(root)): path.read_bytes()
                for path in root.rglob('*') if path.is_file()}

    @contextmanager
    def reads(self):
        opened = []
        original = Checkpoints.open

        def tracked(manager, job, options, create=False):
            opened.append(job['id'])
            return original(manager, job, options, create=create)

        with patch.object(Checkpoints, 'open', new=tracked):
            with patch('backend.app.checkpoints.sha256_file', wraps=digest_file) as hashed:
                yield opened, hashed

    def post(self, path, confirm=False):
        return self.client.post(path, headers=self.headers,
                                json={'allow_from_beginning': True} if confirm else {})

    def test_retry_valid_checkpoint_preserves_bytes_and_plain_batch_response(self):
        bid = self.batch('retry', [('target', 'valid')])
        before = self.checkpoints(), self.files()
        with self.reads() as (opened, hashed):
            response = self.post('/api/videos/target/retry')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), self.store.batch(bid))
        self.assertNotIn('worker', response.json())
        self.assertEqual(opened, ['target'])
        self.assertEqual([Path(c.args[0]) for c in hashed.call_args_list],
                         [Path(self.store.job('target')['path']), self.settings.data / 'checkpoints/target/audio.npy'])
        self.assertEqual((self.checkpoints(), self.files()), before)
        self.submit.assert_called_once_with(bid)

    def test_retry_missing_checkpoint_needs_no_confirmation_or_file_read(self):
        bid = self.batch('retry', [('target', None)])
        with self.reads() as (opened, hashed):
            response = self.post('/api/videos/target/retry')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(opened, [])
        hashed.assert_not_called()
        self.assertEqual(self.checkpoints(), {})
        self.submit.assert_called_once_with(bid)

    def test_retry_corrupt_checkpoint_requires_confirmation_and_preserves_data(self):
        self.batch('retry', [('target', 'corrupt')])
        before = self.database(), self.files()
        with self.reads() as (opened, hashed):
            response = self.post('/api/videos/target/retry')
        self.assertEqual((response.status_code, response.json()), (409, {'detail':
            '체크포인트를 사용할 수 없습니다. 처음부터 재시작하려면 확인이 필요합니다.'}))
        self.assertEqual(opened, ['target'])
        self.assertEqual(hashed.call_count, 1)
        self.assertEqual((self.database(), self.files()), before)
        self.submit.assert_not_called()

    def test_retry_confirmation_deletes_only_selected_row_and_keeps_files(self):
        bid = self.batch('retry', [('target', 'corrupt'), ('peer', 'valid')])
        rows, files = self.checkpoints(), self.files()
        with self.reads() as (opened, _):
            response = self.post('/api/videos/target/retry', confirm=True)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(opened, ['target'])
        self.assertEqual(self.checkpoints(), {'peer': rows['peer']})
        self.assertEqual(self.files(), files)
        self.assertEqual(self.store.job('peer')['state'], 'failed')
        self.assertEqual(self.store.job('target')['state'], 'queued')
        self.submit.assert_called_once_with(bid)

    def test_restart_valid_skips_unstarted_and_repeated_request_does_not_enqueue(self):
        bid = self.batch('restart', [('ready', 'valid'), ('waiting', None)], unstarted=('waiting',))
        before = self.checkpoints(), self.files()
        with self.reads() as (opened, hashed):
            response = self.post(f'/api/batches/{bid}/restart')
            repeated = self.post(f'/api/batches/{bid}/restart')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(repeated.status_code, 200, repeated.text)
        self.assertIn('worker', response.json())
        self.assertIn('processing_phase', response.json()['jobs'][0])
        self.assertEqual(opened, ['ready'])
        self.assertEqual(hashed.call_count, 2)
        self.assertEqual((self.checkpoints(), self.files()), before)
        self.submit.assert_called_once_with(bid)

    def test_restart_missing_started_checkpoint_requires_confirmation(self):
        bid = self.batch('restart', [('target', None)])
        before = self.database(), self.files()
        with self.reads() as (opened, _):
            response = self.post(f'/api/batches/{bid}/restart')
        self.assertEqual((response.status_code, response.json()), (409, {'detail':
            '이어하기 체크포인트가 없습니다. 처음부터 재시작하려면 명시적으로 확인해주세요.'}))
        self.assertEqual(opened, ['target'])
        self.assertEqual((self.database(), self.files()), before)
        self.submit.assert_not_called()
        response = self.post(f'/api/batches/{bid}/restart', confirm=True)
        self.assertEqual(response.status_code, 200, response.text)
        self.submit.assert_called_once_with(bid)

    def test_restart_corruption_preserves_data_and_stops_before_later_jobs(self):
        bid = self.batch('restart', [('bad', 'corrupt'), ('later', 'valid')])
        before = self.database(), self.files()
        with self.reads() as (opened, hashed):
            response = self.post(f'/api/batches/{bid}/restart')
        self.assertEqual((response.status_code, response.json()), (409, {'detail':
            '체크포인트가 손상되었습니다. 처음부터 재시작하려면 명시적으로 확인해주세요.'}))
        self.assertEqual(opened, ['bad'])
        self.assertEqual(hashed.call_count, 1)
        self.assertEqual((self.database(), self.files()), before)
        self.submit.assert_not_called()

    def test_restart_confirmation_keeps_valid_row_and_read_order(self):
        bid = self.batch('restart', [('valid', 'valid'), ('bad', 'corrupt'),
                                    ('missing', None), ('waiting', None)], unstarted=('waiting',))
        rows, files = self.checkpoints(), self.files()
        with self.reads() as (opened, hashed):
            response = self.post(f'/api/batches/{bid}/restart', confirm=True)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(opened, ['valid', 'bad', 'missing'])
        expected = [Path(self.store.job('valid')['path']), self.settings.data / 'checkpoints/valid/audio.npy',
                    Path(self.store.job('bad')['path']), Path(self.store.job('missing')['path'])]
        self.assertEqual([Path(c.args[0]) for c in hashed.call_args_list], expected)
        self.assertEqual(self.checkpoints(), {'valid': rows['valid']})
        self.assertEqual(self.files(), files)
        self.assertEqual([j['state'] for j in response.json()['jobs']], ['queued'] * 4)
        self.submit.assert_called_once_with(bid)

    def test_store_restart_rolls_back_prior_delete_when_discard_target_is_invalid(self):
        bid = self.batch('restart', [('target', 'valid')])
        before = self.database(), self.files()
        with self.assertRaisesRegex(DomainError, '체크포인트 초기화 대상이 다릅니다.'):
            self.store.restart(bid, ('target', 'outside-batch'))
        self.assertEqual((self.database(), self.files()), before)

    def test_store_retry_preserves_original_and_checkpoint_when_discard_is_requested(self):
        self.batch('retry', [('target', 'valid')])
        with self.store.connection() as db:
            db.execute('INSERT INTO recognition_originals VALUES (?,?)', ('target', '[]'))
        before = self.database(), self.files()
        with self.assertRaisesRegex(DomainError, '보존된 인식 원본'):
            self.store.retry('target', discard_checkpoint=True)
        self.assertEqual((self.database(), self.files()), before)

    def test_store_recover_preserves_checkpoint_then_restart_preserves_unstarted_peer(self):
        bid = self.batch('active', [('target', 'valid'), ('waiting', None)], unstarted=('waiting',))
        before = self.checkpoints(), self.files()
        self.store.recover()
        self.assertEqual(self.store.batch(bid)['state'], 'stopped')
        self.assertEqual([j['state'] for j in self.store.batch(bid)['jobs']], ['stopped', 'stopped'])
        self.assertIsNone(self.store.job('waiting')['started'])
        self.assertEqual((self.checkpoints(), self.files()), before)
        self.assertTrue(self.store.restart(bid))
        self.assertEqual((self.checkpoints(), self.files()), before)
        self.assertFalse(self.store.restart(bid))

    def test_store_recover_without_checkpoint_marks_jobs_failed(self):
        bid = self.batch('active', [('target', None), ('waiting', None)], unstarted=('waiting',))
        self.store.recover()
        self.assertEqual(self.store.batch(bid)['state'], 'interrupted')
        self.assertEqual([j['state'] for j in self.store.batch(bid)['jobs']], ['failed', 'failed'])
        self.assertEqual(self.checkpoints(), {})
        self.assertEqual(self.files(), {})


if __name__ == '__main__':
    unittest.main()
