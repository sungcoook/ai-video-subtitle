"""Cooperative cancellation with isolated SQLite and gated fake inference."""
import json
import asyncio
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, AsyncMock, Mock

from fastapi.testclient import TestClient
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.store import Store, DomainError, JobStopped
from backend.app.worker import Worker


SEGMENTS = [{'start': 0, 'end': 1, 'text': 'Test caption.'}]


class BatchControlTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'source.mp4'
        self.source.write_bytes(b'fake input: never decoded')
        self.store = Store(self.root / 'data/jobs.db')
        self.settings = Settings(root=self.root)

    def register(self, prefix='a', count=2):
        return self.store.register([dict(id=f'{prefix}{i}', name=f'{i}.mp4', relative_path=f'{i}.mp4',
            path=self.source, digest='fixture', duration=4) for i in range(count)])

    def start(self, bid):
        self.store.start(bid, 'small')

    def wait(self, predicate):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            if predicate(): return
            time.sleep(.01)
        self.fail('Timed out waiting for controlled worker state')

    def worker(self, gate_call=1):
        entered, release, closed = threading.Event(), threading.Event(), threading.Event()
        calls = []
        def transcribe(path, **options):
            calls.append((path, options))
            call = len(calls)
            def generate():
                try:
                    if call == gate_call:
                        entered.set()
                        if not release.wait(5): raise RuntimeError('test gate timeout')
                    yield SimpleNamespace(start=0, end=1, text='Test caption.', words=None)
                finally:
                    closed.set()
            return generate(), SimpleNamespace(duration=4)
        model = SimpleNamespace(transcribe=transcribe)
        worker = Worker(self.store, self.settings, lambda _: model)
        worker.start()
        self.addCleanup(worker.close)
        self.addCleanup(release.set)
        return worker, entered, release, closed, calls

    def test_running_stop_is_pending_until_native_checkpoint_and_restart(self):
        bid = self.register()
        self.start(bid)
        worker, entered, release, closed, calls = self.worker()
        worker.submit_batch(bid)
        self.assertTrue(entered.wait(2))
        self.assertTrue(self.store.request_stop(bid))
        self.assertFalse(self.store.request_stop(bid))
        pending = worker.progress_snapshot(self.store.batch(bid))
        self.assertEqual(pending['state'], 'stop_requested')
        self.assertEqual([j['state'] for j in pending['jobs']], ['stop_requested', 'stopped'])
        self.assertFalse(closed.is_set())
        with self.assertRaises(DomainError): self.store.restart(bid)
        release.set()
        self.wait(lambda: self.store.batch(bid)['state'] == 'stopped')
        self.assertTrue(closed.is_set())
        self.assertEqual(self.store.segments('a0'), [])
        self.assertTrue(worker.health()['accepting'])
        self.assertTrue(self.store.restart(bid))
        self.assertFalse(self.store.restart(bid))
        worker.submit_batch(bid)
        self.wait(lambda: self.store.batch(bid)['state'] == 'completed')
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[0][1], {'language':'ko', 'task':'transcribe', 'beam_size':5, 'vad_filter':True})
        self.assertEqual(self.store.batch(bid)['completed'], 2)

    def test_queued_stop_and_stale_queue_claim(self):
        bid = self.register()
        self.start(bid)
        self.store.request_stop(bid)
        self.assertFalse(self.store.claim_job('a0'))
        self.assertEqual(self.store.batch(bid)['state'], 'stopped')
        self.assertTrue(self.store.restart(bid))
        worker, _, release, _, calls = self.worker(gate_call=99)
        release.set()
        worker.submit_batch(bid); worker.submit_batch(bid)
        self.wait(lambda: self.store.batch(bid)['state'] == 'completed')
        self.wait(lambda: worker.queue.unfinished_tasks == 0)
        self.assertEqual(len(calls), 2)

    def test_completion_stop_transaction_order_and_no_partial_original(self):
        bid = self.register(count=1); self.start(bid)
        self.assertTrue(self.store.claim_job('a0'))
        original = __import__('backend.app.store', fromlist=['segment_subtitles']).segment_subtitles
        def racing(*args, **kwargs):
            result = original(*args, **kwargs)
            self.store.request_stop(bid)
            return result
        with patch('backend.app.store.segment_subtitles', side_effect=racing):
            with self.assertRaises(JobStopped): self.store.complete('a0', SEGMENTS)
        self.assertEqual(self.store.result('a0')['recognition_original'], [])
        self.store.acknowledge_stop('a0'); self.store.finish_batch(bid)
        self.assertTrue(self.store.restart(bid))
        self.store.claim_job('a0'); self.store.complete('a0', SEGMENTS)
        self.store.request_stop(bid); self.store.finish_batch(bid)
        self.assertEqual(self.store.job('a0')['state'], 'completed')
        self.assertEqual(len(self.store.segments('a0')), 1)

    def test_completed_saved_result_preserved_and_independent_batch(self):
        bid = self.register(count=3); other = self.register('b', 1); self.start(bid)
        worker, entered, release, _, calls = self.worker(gate_call=2)
        worker.submit_batch(bid); self.assertTrue(entered.wait(2))
        result = self.store.result('a0')
        self.store.save('a0', 0, [{'id':result['segments'][0]['id'], 'text':'User saved caption.'}])
        before = self.store.result('a0')
        self.store.request_stop(bid); release.set()
        self.wait(lambda: self.store.batch(bid)['state'] == 'stopped')
        self.assertEqual(self.store.batch(other)['state'], 'draft')
        self.start(other); worker.submit_batch(other)
        self.wait(lambda: self.store.batch(other)['state'] == 'completed')
        self.assertTrue(self.store.restart(bid)); worker.submit_batch(bid)
        self.wait(lambda: self.store.batch(bid)['state'] == 'completed')
        self.assertEqual(self.store.result('a0'), before)
        self.assertEqual(len(calls), 5)

    def test_recover_stop_request_and_missing_input_atomic_restart(self):
        bid = self.register(); self.start(bid); self.store.claim_job('a0')
        self.store.request_stop(bid)
        reopened = Store(self.store.path); reopened.recover()
        self.assertEqual(reopened.batch(bid)['state'], 'stopped')
        self.assertTrue(all(j['state']=='stopped' for j in reopened.batch(bid)['jobs']))
        # Simulate a missing source without removing any file.
        with patch('backend.app.store.Path.is_file', return_value=False):
            with self.assertRaises(DomainError): reopened.restart(bid)
        self.assertTrue(all(j['state']=='stopped' for j in reopened.batch(bid)['jobs']))
        self.assertTrue(reopened.batch(bid)['resume_from_checkpoint'])

    def test_api_idempotence_and_input_validation(self):
        app = create_app(self.settings, model_factory=lambda _: None)
        with TestClient(app) as client:
            store = app.state.store
            bid = store.register([dict(id='api0', name='a.mp4', relative_path='a.mp4', path=self.source, digest='x', duration=4)])
            headers = {'X-Workspace-Token':client.get('/api/config').json()['token']}
            self.assertEqual(client.post(f'/api/batches/{bid}/stop', headers=headers).status_code, 409)
            store.start(bid, 'small')
            self.assertEqual(client.post(f'/api/batches/{bid}/stop').status_code, 403)
            for _ in range(2):
                response = client.post(f'/api/batches/{bid}/stop', headers=headers)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()['state'], 'stopped')
            with patch.object(app.state.worker, 'submit_batch') as submit:
                for _ in range(2):
                    self.assertEqual(client.post(f'/api/batches/{bid}/restart', headers=headers).status_code, 200)
                self.assertEqual(submit.call_count, 1)
            self.assertEqual(client.post('/api/batches/missing/stop', headers=headers).status_code, 404)

    def test_concurrent_restart_has_one_winner(self):
        bid = self.register(); self.start(bid); self.store.request_stop(bid)
        barrier = threading.Barrier(3)
        results = []
        def restart():
            barrier.wait()
            results.append(self.store.restart(bid))
        threads = [threading.Thread(target=restart) for _ in range(2)]
        for t in threads: t.start()
        barrier.wait()
        for t in threads: t.join(5)
        self.assertEqual(sorted(results), [False, True])

    def test_stop_during_model_loading_skips_transcribe(self):
        bid = self.register(); self.start(bid)
        entered, release = threading.Event(), threading.Event()
        model = Mock()
        def load(_):
            entered.set(); release.wait(5); return model
        worker = Worker(self.store, self.settings, load)
        worker.start(); self.addCleanup(worker.close); self.addCleanup(release.set)
        worker.submit_batch(bid); self.assertTrue(entered.wait(2))
        self.store.request_stop(bid); release.set()
        self.wait(lambda: self.store.batch(bid)['state'] == 'stopped')
        model.transcribe.assert_not_called()

    def test_stop_during_audio_analysis_closes_returned_generator(self):
        bid = self.register(count=1); self.start(bid)
        entered, release = threading.Event(), threading.Event()
        generator = Mock()
        def transcribe(*args, **kwargs):
            entered.set(); release.wait(5); return generator, SimpleNamespace(duration=4)
        worker = Worker(self.store, self.settings, lambda _: SimpleNamespace(transcribe=transcribe))
        worker.start(); self.addCleanup(worker.close); self.addCleanup(release.set)
        worker.submit_batch(bid); self.assertTrue(entered.wait(2))
        self.store.request_stop(bid)
        self.assertEqual(self.store.job('a0')['state'], 'stop_requested')
        release.set(); self.wait(lambda: self.store.batch(bid)['state'] == 'stopped')
        generator.close.assert_called_once()

    def test_sse_exposes_stopped_state_and_restart_policy(self):
        bid = self.register(); self.start(bid); self.store.request_stop(bid)
        app = create_app(self.settings, model_factory=lambda _: None)
        app.state.store = self.store
        app.state.worker = Worker(self.store, self.settings)
        endpoint = next(r.endpoint for r in app.routes if getattr(r, 'path', '') == '/api/batches/{batch_id}/events')
        async def read():
            response = await endpoint(bid, SimpleNamespace(is_disconnected=AsyncMock(return_value=False)))
            message = await anext(response.body_iterator)
            await response.body_iterator.aclose()
            return json.loads(message.removeprefix('data: '))
        data = asyncio.run(read())
        self.assertEqual(data['state'], 'stopped')
        self.assertEqual(data['stopped'], 2)
        self.assertTrue(data['resume_from_checkpoint'])

    def test_partial_segments_are_discarded_not_published(self):
        bid = self.register(count=1); self.start(bid)
        entered, release, closed = threading.Event(), threading.Event(), threading.Event()
        def generate():
            try:
                yield SimpleNamespace(start=0, end=1, text='Partial.', words=None)
                entered.set(); release.wait(5)
                yield SimpleNamespace(start=2, end=3, text='Later.', words=None)
            finally:
                closed.set()
        model = SimpleNamespace(transcribe=lambda *a, **k: (generate(), SimpleNamespace(duration=4)))
        worker = Worker(self.store, self.settings, lambda _: model)
        worker.start(); self.addCleanup(worker.close); self.addCleanup(release.set)
        worker.submit_batch(bid); self.assertTrue(entered.wait(2))
        self.assertEqual(self.store.job('a0')['processed'], 1)
        self.store.request_stop(bid); release.set()
        self.wait(lambda: self.store.batch(bid)['state'] == 'stopped')
        self.assertTrue(closed.is_set())
        result = self.store.result('a0')
        self.assertEqual(result['segments'], [])
        self.assertEqual(result['recognition_original'], [])
        self.assertEqual(result['job']['revision'], 0)

    def test_recovery_snapshot_racing_stop_cannot_erase_stopped_state(self):
        bid = self.register(); self.start(bid); self.store.claim_job('a0')
        snapshot = self.store.batch(bid)
        self.store.request_stop(bid)
        worker = Worker(self.store, self.settings)
        with patch.object(self.store, 'batch', return_value=snapshot):
            worker._recover_operation(('batch', bid))
        self.assertEqual(self.store.batch(bid)['state'], 'stopped')
        self.assertEqual([j['state'] for j in self.store.batch(bid)['jobs']], ['stopped', 'stopped'])
