"""Real SQLite/API history cleanup; no inference or user data."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.errors import DomainError
from backend.app.history import History
from backend.app.main import create_app
from backend.app.store import Store


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.settings = Settings(root=self.root)
        self.client = TestClient(create_app(self.settings, model_factory=lambda _: None))
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))
        self.store = self.client.app.state.store
        self.history = History(self.store)
        self.headers = {'X-Workspace-Token': self.client.get('/api/config').json()['token']}

    def batch(self, name='合成.mp4'):
        source = self.root / name
        source.write_bytes(b'synthetic source retained verbatim')
        import uuid
        jid = uuid.uuid4().hex
        bid = self.store.register([dict(id=jid, name=name, relative_path=name,
            path=source, digest='a' * 64, duration=2)])
        return bid, jid, source

    def completed(self):
        bid, jid, source = self.batch()
        self.store.start(bid, 'turbo')
        self.store.complete(jid, [dict(start=0, end=2, text='보존할 합성 자막')])
        self.store.finish_batch(bid)
        return bid, jid, source

    def change(self, ids, action='delete', **headers):
        return self.client.post('/api/history', headers={**self.headers, **headers},
            json=dict(action=action, batch_ids=ids, confirm=True))

    def test_delete_restore_keeps_sources_results_and_original_immutability(self):
        bid, jid, source = self.completed()
        original = self.store.result(jid)
        contents = source.read_bytes()
        self.assertEqual(self.change([bid]).status_code, 200)
        self.assertEqual(self.store.batches(), [])
        self.assertEqual(self.client.get('/api/batches/' + bid).status_code, 410)
        self.assertEqual(self.client.get('/api/history?trash=true').json()['items'][0]['id'], bid)
        self.assertEqual(self.store.result(jid), original)
        self.assertEqual(source.read_bytes(), contents)
        with self.store.connection() as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute('DELETE FROM recognition_originals WHERE job_id=?', (jid,))
        self.assertEqual(self.change([bid], 'restore').status_code, 200)
        self.assertEqual(self.store.batch(bid)['jobs'][0]['id'], jid)
        self.assertEqual(self.store.result(jid), original)

    def test_bulk_is_atomic_when_one_target_is_busy_or_missing(self):
        a, _, _ = self.batch('one.mp4')
        b, _, _ = self.batch('two.mp4')
        self.store.start(b, 'turbo')
        for ids in ([a, b], [a, 'missing']):
            self.assertEqual(self.change(ids).status_code, 409)
            self.assertEqual(len(self.store.batches()), 2)
        items = self.client.get('/api/history').json()['items']
        self.assertFalse(next(r for r in items if r['id'] == b)['can_delete'])
        self.assertEqual(self.change([a]).status_code, 200)
        self.assertEqual(self.store.batch(b)['state'], 'running')

    def test_active_derived_requests_and_renders_block_cleanup(self):
        bid, jid, _ = self.completed()
        with patch.object(self.client.app.state.analyses.model, 'readiness', return_value={'available': False, 'reason': 'synthetic model disabled'}):
            # Real service registration commits a pending request when the local analysis model is unavailable.
            self.client.app.state.analyses.request(jid)
            self.assertEqual(self.change([bid]).status_code, 409)
        with self.store.connection() as db:
            db.execute("UPDATE analysis_requests SET state='cancelled' WHERE job_id=?", (jid,))
            db.execute("INSERT INTO renders(id,job_id,revision,state,created) VALUES ('test-render',?,0,'queued',0)", (jid,))
        self.assertEqual(self.change([bid]).status_code, 409)
        with self.store.connection() as db:
            db.execute("UPDATE renders SET state='failed' WHERE id='test-render'")
        self.assertEqual(self.change([bid]).status_code, 200)

    def test_runtime_zip_and_clip_operations_block_cleanup(self):
        bid, jid, _ = self.completed()
        for kwargs in (dict(batches={bid}), dict(jobs={jid})):
            with self.assertRaises(DomainError) as error:
                self.history.change('delete', [bid], **kwargs)
            self.assertEqual(error.exception.status, 409)
        manager = self.client.app.state.batch_downloads
        with manager.lock:
            manager.tasks['history-probe'] = dict(state='ready', batch_id=bid, _leases=1)
        try:
            self.assertEqual(self.change([bid]).status_code, 409)
        finally:
            with manager.lock:
                manager.tasks.pop('history-probe')

    def test_archived_records_cannot_be_started_saved_or_requeued(self):
        bid, jid, _ = self.completed()
        self.assertEqual(self.change([bid]).status_code, 200)
        for operation in (lambda: self.store.save(jid, 0, []),
                lambda: self.store.create_render(jid, 0),
                lambda: self.client.app.state.analyses.request(jid),
                lambda: self.client.app.state.summaries.request(jid)):
            with self.assertRaises(DomainError) as error:
                operation()
            self.assertEqual(error.exception.status, 410)
        self.assertEqual(self.client.post(f'/api/videos/{jid}/clip-retry', headers=self.headers,
            json=dict(revision=0, segment_id='anything')).status_code, 410)
        self.assertEqual(self.client.get(f'/api/batches/{bid}/download-plan?format=srt').status_code, 410)
        draft, _, _ = self.batch('draft.mp4')
        self.history.change('delete', [draft])
        with self.assertRaises(DomainError) as error:
            self.store.start(draft, 'turbo')
        self.assertEqual(error.exception.status, 410)

    def test_security_validation_and_stale_restore(self):
        bid, _, _ = self.batch()
        payload = dict(action='delete', batch_ids=[bid], confirm=True)
        self.assertEqual(self.client.post('/api/history', json=payload).status_code, 403)
        self.assertEqual(self.change([bid], origin='https://other.example').status_code, 403)
        for invalid in (dict(action='delete', batch_ids=[], confirm=True),
                        dict(action='delete', batch_ids=[bid], confirm=False),
                        dict(action='purge', batch_ids=[bid], confirm=True),
                        dict(action='delete', batch_ids=[bid], confirm=True, path='anything')):
            self.assertEqual(self.client.post('/api/history', json=invalid, headers=self.headers).status_code, 422)
        self.assertEqual(self.change([bid, bid]).status_code, 400)
        self.assertEqual(self.change([bid], 'restore').status_code, 409)
        self.assertEqual(self.change([bid]).status_code, 200)
        self.assertEqual(self.change([bid]).status_code, 409)
        self.assertEqual(self.change([bid], 'restore').status_code, 200)

    def test_start_and_delete_are_serialized_by_sqlite(self):
        for _ in range(5):
            bid, _, _ = self.batch()
            barrier = threading.Barrier(2)
            def run(kind):
                barrier.wait()
                try:
                    self.store.start(bid, 'turbo') if kind == 'start' else self.history.change('delete', [bid])
                    return kind
                except DomainError:
                    return 'blocked'
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(run, ['start', 'delete']))
            self.assertEqual(results.count('blocked'), 1, results)
            with self.store.connection() as db:
                row = db.execute('SELECT state,history_deleted_at FROM batches WHERE id=?', (bid,)).fetchone()
                self.assertFalse(row['state'] == 'running' and row['history_deleted_at'] is not None)
                # End this synthetic attempt before the next race.
                db.execute("UPDATE jobs SET state='failed' WHERE batch_id=?", (bid,))
                db.execute("UPDATE batches SET state='failed' WHERE id=?", (bid,))


class HistoryMigrationTests(unittest.TestCase):
    def test_existing_batch_rows_are_visible_after_idempotent_migration(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'old.sqlite3'
            with sqlite3.connect(path) as db:
                db.execute('CREATE TABLE batches(id TEXT PRIMARY KEY,created REAL NOT NULL,model TEXT,state TEXT NOT NULL)')
                db.execute("INSERT INTO batches VALUES ('legacy',10,NULL,'draft')")
            db.close()
            Store(path)
            store = Store(path)
            self.assertEqual(store.batches()[0]['id'], 'legacy')
            with store.connection() as db:
                self.assertIsNone(db.execute("SELECT history_deleted_at FROM batches WHERE id='legacy'").fetchone()[0])
