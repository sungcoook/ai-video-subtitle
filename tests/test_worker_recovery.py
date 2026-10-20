"""Fault injection only; no operational DB, media, or model access."""
import threading
import unittest
from unittest.mock import Mock,AsyncMock,patch

from backend.app.worker import Worker
from backend.app.store import DomainError


class WorkerRecoveryTests(unittest.TestCase):
    def make_worker(self):
        store=Mock()
        store.batch.return_value={'jobs':[{'id':'test','state':'processing'}]}
        worker=Worker(store,Mock())
        worker.start()
        self.addCleanup(worker.close)
        return worker,store

    def test_normal_success_and_following_operation(self):
        worker,store=self.make_worker()
        worker.batch=Mock()
        worker.submit_batch('one');worker.submit_batch('two');worker.queue.join()
        self.assertEqual(worker.batch.call_count,2)
        self.assertTrue(worker.health()['accepting'])

    def test_terminal_batch_activity_is_released_and_status_comes_from_store(self):
        worker,_=self.make_worker()
        def complete(job_id):
            worker.set_phase(job_id,'model_loading')
            worker.set_phase(job_id,'completed',progress=True)
        worker.batch=complete
        worker.submit_batch('terminal');worker.queue.join()
        self.assertEqual(worker.activity,{})
        snapshot=worker.progress_snapshot({'jobs':[{'id':'terminal','state':'completed'}]})
        self.assertEqual(snapshot['jobs'][0]['processing_phase'],'completed')

    def test_operation_failure_records_state_and_keeps_processing(self):
        worker,store=self.make_worker()
        worker.batch=Mock(side_effect=[RuntimeError('inference'),None])
        worker.submit_batch('one');worker.submit_batch('two');worker.queue.join()
        store.fail_job.assert_called_once()
        self.assertEqual(worker.batch.call_count,2)
        self.assertTrue(worker.health()['alive'])
        self.assertTrue(worker.health()['accepting'])

    def test_transient_recovery_write_failure_retries_only_recording(self):
        worker,store=self.make_worker()
        worker.batch=Mock(side_effect=[RuntimeError('inference'),None])
        store.fail_job.side_effect=[OSError('temporary DB write'),None]
        worker.submit_batch('one');worker.queue.join()
        self.assertEqual(store.fail_job.call_count,2)
        self.assertEqual(worker.batch.call_count,1)
        worker.submit_batch('two');worker.queue.join()
        self.assertTrue(worker.health()['accepting'])

    def test_persistent_recovery_failure_blocks_without_killing_thread(self):
        worker,store=self.make_worker()
        entered=threading.Event();release=threading.Event()
        def operation(_):
            entered.set();release.wait(2);raise OSError('original DB write failure')
        worker.batch=Mock(side_effect=operation)
        store.fail_job.side_effect=OSError('persistent failure-state write')
        worker.submit_batch('one');self.assertTrue(entered.wait(2))
        worker.submit_batch('already queued');release.set();worker.queue.join()
        self.assertEqual(store.fail_job.call_count,2)
        self.assertEqual(worker.batch.call_count,1)
        self.assertTrue(worker.health()['alive'])
        self.assertFalse(worker.health()['accepting'])
        self.assertEqual(worker.progress_snapshot({'jobs':[]})['worker']['state'],'blocked')
        with self.assertRaises(DomainError):worker.submit_batch('new')

    def test_recovery_read_failure_is_also_bounded(self):
        worker,store=self.make_worker()
        worker.batch=Mock(side_effect=RuntimeError('original'))
        store.batch.side_effect=OSError('DB read')
        worker.submit_batch('one');worker.queue.join()
        self.assertEqual(store.batch.call_count,2)
        self.assertTrue(worker.health()['alive'])
        self.assertFalse(worker.health()['accepting'])


class ProgressReadRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_sse_storage_errors_are_visible_and_reads_are_bounded(self):
        from backend.app.main import create_app
        from backend.app.config import Settings
        app=create_app(Settings())
        app.state.store=Mock()
        app.state.store.batch.side_effect=[{'jobs':[]},OSError('read'),OSError('read'),OSError('read')]
        app.state.worker=Worker(app.state.store,Settings())
        request=Mock();request.is_disconnected=AsyncMock(return_value=False)
        endpoint=next(r.endpoint for r in app.routes if getattr(r,'path','')=='/api/batches/{batch_id}/events')
        response=await endpoint('qa',request)
        with patch('backend.app.main.asyncio.sleep',new=AsyncMock()):
            messages=[await anext(response.body_iterator) for _ in range(5)]
        await response.body_iterator.aclose()
        self.assertEqual(app.state.store.batch.call_count,4)
        self.assertTrue(all('storage_error' in message and 'worker' in message for message in messages))
        self.assertIn('조회를 중단',messages[-1])


if __name__=='__main__':unittest.main()
