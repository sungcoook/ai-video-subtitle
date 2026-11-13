"""Worker 의 화이트박스 경로 검사: 복구, 실행 루프, 묶음 처리, 체크포인트 없는 직접 인식, MP4 렌더.

- 사용 불가 상태의 제출 거부, 실패 기록 재시도, 진행 현황, 모델 적재 캐시.
- 대기열이 빌 때의 재개 검사, 작업 종류별 분기, 묶음 일시 정지·종료.
- 렌더: OS별 자막 글꼴(Windows 맑은 고딕, Linux Noto Sans CJK KR), 취소·용량·디스크 한도, 멈춘 FFmpeg 종료.
임시 폴더의 실제 SQLite 만 쓴다. 모델·FFmpeg 프로세스·사용자 작업 폴더는 쓰지 않는다.
"""
from pathlib import Path
import queue
import subprocess
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch, MagicMock

from backend.app import worker as worker_module
from backend.app.config import Settings
from backend.app.errors import DomainError
from backend.app.store import Store
from backend.app.worker import Worker


class WorkerFixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'source.mp4'
        self.source.write_bytes(b'synthetic')
        self.settings = Settings(root=self.root)
        self.store = Store(self.settings.data / 'workspace.sqlite3')
        self.worker = Worker(self.store, self.settings)

    def batch(self, *ids, duration=10):
        bid = self.store.register([dict(id=i, name=f'{i}.mp4', relative_path=f'{i}.mp4', path=self.source,
                                        digest='a' * 64, duration=duration) for i in ids])
        self.store.start(bid, 'turbo')
        return bid

    def completed(self):
        bid = self.batch('job')
        self.store.claim_job('job')
        self.store.complete('job', [dict(start=0, end=1, text='자막')])
        self.store.finish_batch(bid)
        return bid


class HealthAndRecoveryTests(WorkerFixture):
    def test_unavailable_worker_rejects_submissions(self):
        for submit in (self.worker.submit_batch, self.worker.submit_analysis, self.worker.submit_summary,
                       self.worker.submit_clip_retry):
            with self.assertRaises(DomainError) as caught:
                submit('x')
            self.assertEqual(caught.exception.status, 503)
        self.worker.recovering = True
        self.assertEqual(self.worker.health()['state'], 'recovering')
        self.worker.fault = {'message': 'blocked'}
        with self.assertRaisesRegex(DomainError, 'blocked'):
            self.worker.ensure_available()

    def test_recover_operation_dispatch(self):
        self.worker.clip_retries, self.worker.analyses, self.worker.summaries = MagicMock(), MagicMock(), MagicMock()
        self.worker._recover_operation(('clip_retry', 'c'))
        self.worker.clip_retries.failed.assert_called_once_with('c')
        self.worker._recover_operation(('analysis', 'a'))
        self.worker.analyses.storage_failed.assert_called_once_with('a')
        self.worker._recover_operation(('summary', 's'), cause='x', recovery_attempt=1)
        self.worker.summaries.storage_failed.assert_called_once_with('s', cause='x', recovery_attempt=1)
        self.completed()
        render, _ = self.store.create_render('job', 0)
        self.worker._recover_operation(('render', render['id']))
        self.assertEqual(self.store.render(render['id'])['state'], 'failed')

    def test_batch_recovery_fails_active_jobs_and_inline_stage(self):
        self.worker.summaries = MagicMock()
        bid = self.batch('a', 'b', 'c')
        self.store.claim_job('a')
        self.store.update_job('b', state='stop_requested')
        self.store.update_job('c', state='completed')
        self.worker.inline_operation = ('summary', 'run')
        self.worker._recover_operation(('batch', bid))
        self.assertIsNone(self.worker.inline_operation)
        self.worker.summaries.storage_failed.assert_called_once()
        states = {j['id']: j['state'] for j in self.store.batch(bid)['jobs']}
        self.assertEqual(states, {'a': 'failed', 'b': 'stopped', 'c': 'completed'})
        self.assertEqual(self.store.batch(bid)['state'], 'stopped')

    def test_recover_safely_retries_once_then_blocks(self):
        calls = []
        def flaky(item, **kwargs):
            calls.append(kwargs['recovery_attempt'])
            if len(calls) == 1:
                raise OSError('disk')
        with patch.object(self.worker, '_recover_operation', side_effect=flaky):
            self.worker._recover_safely(('render', 'r'), RuntimeError())
        self.assertEqual((calls, self.worker.fault, self.worker.recovering), ([1, 2], None, False))
        with patch.object(self.worker, '_recover_operation', side_effect=OSError('disk')):
            self.worker._recover_safely(('render', 'r'), RuntimeError())
        self.assertIn('저장하지 못해', self.worker.fault['message'])
        self.worker.fault = None
        self.worker.stop_event.set()  # shutting down: no second attempt
        with patch.object(self.worker, '_recover_operation', side_effect=OSError('disk')) as op:
            self.worker._recover_safely(('render', 'r'), RuntimeError())
        self.assertEqual(op.call_count, 1)
        self.assertIsNotNone(self.worker.fault)

    def test_progress_snapshot_paths(self):
        bid = self.batch('a', 'b')
        self.store.claim_job('a')
        self.worker.set_phase('a', 'model_loading', progress=True)
        self.worker.set_phase('a', 'model_loading')
        self.worker.set_phase('a', 'transcription', progress=True)
        batch = self.store.batch(bid)
        result = self.worker.progress_snapshot(batch)
        jobs = {j['id']: j for j in result['jobs']}
        self.assertEqual((jobs['a']['processing_phase'], jobs['b']['processing_phase']), ('transcription', 'queued'))
        failed = self.worker.progress_snapshot({**batch, 'storage_error': 'disk'})
        self.assertEqual(failed['storage_error'], 'disk')
        self.assertEqual({j['workflow_state'] for j in failed['jobs']}, {'unavailable'})

    def test_live_preview_tail_is_sent_only_while_processing(self):
        """처리 중 화면의 실시간 미리보기: 최근 HEARD_TAIL 줄과 전체 줄 수를 싣고, 새 실행이면 비운다."""
        from backend.app.worker import HEARD_TAIL
        bid = self.batch('a', 'b')
        self.store.claim_job('a')
        self.worker.set_phase('a', 'model_loading')
        first_epoch = self.worker.activity['a']['heard_epoch']
        self.worker.set_phase('a', 'transcription', progress=True, heard='')    # 빈 글은 세지 않는다
        for index in range(HEARD_TAIL + 5):
            self.worker.set_phase('a', 'transcription', progress=True, heard=f'줄{index}')
        self.worker.set_phase('b', 'transcription', heard='대기 영상 글')
        jobs = {j['id']: j for j in self.worker.progress_snapshot(self.store.batch(bid))['jobs']}
        self.assertEqual(jobs['a']['heard_count'], HEARD_TAIL + 5)
        self.assertEqual(jobs['a']['heard'][0], '줄5')
        self.assertEqual(jobs['a']['heard'][-1], f'줄{HEARD_TAIL + 4}')
        self.assertIsInstance(jobs['a']['heard'], list)                         # deque 를 그대로 내보내지 않는다
        self.assertFalse({'heard', 'heard_count', 'heard_epoch'} & set(jobs['b']))   # 처리 중이 아니면 뺀다
        time.sleep(.01)
        self.worker.set_phase('a', 'model_loading')                              # 다시 시작: 비우고 epoch 를 바꾼다
        jobs = {j['id']: j for j in self.worker.progress_snapshot(self.store.batch(bid))['jobs']}
        self.assertEqual((jobs['a']['heard'], jobs['a']['heard_count']), ([], 0))
        self.assertNotEqual(jobs['a']['heard_epoch'], first_epoch)

    def test_close_releases_services_and_process(self):
        self.worker.summaries, self.worker.analyses = MagicMock(), MagicMock()
        self.worker.process = MagicMock()
        self.worker.process.poll.return_value = None
        self.worker.close()
        self.worker.summaries.close.assert_called_once()
        self.worker.analyses.close.assert_called_once()
        self.worker.process.terminate.assert_called_once()
        finished = Worker(self.store, self.settings)
        finished.process = MagicMock()
        finished.process.poll.return_value = 0
        finished.close()
        finished.process.terminate.assert_not_called()

    def test_release_text_models_failure_blocks_worker(self):
        model = MagicMock()
        model.close.side_effect = OSError('busy')
        self.worker.analyses = SimpleNamespace(model=model)
        self.worker.summaries = SimpleNamespace(model=model)  # shared instance closed once
        with self.assertRaises(DomainError) as caught:
            self.worker.release_text_models()
        self.assertEqual(caught.exception.status, 503)
        self.assertIsNotNone(self.worker.fault)
        self.worker.release_text_models(keep=model)


class LoadModelTests(WorkerFixture):
    def test_inactive_model_rejected(self):
        with self.assertRaises(DomainError):
            self.worker.load_model('qwen3-asr')

    def test_missing_local_model(self):
        with patch.object(self.settings, 'model_path', return_value=None):
            with self.assertRaisesRegex(DomainError, '로컬 모델 파일이 없습니다'):
                self.worker.load_model('small')

    def test_real_loader_is_cached_by_signature(self):
        folder = self.root / 'model'
        folder.mkdir()
        (folder / 'model.bin').write_bytes(b'w')
        with patch.object(self.settings, 'model_path', return_value=folder), \
             patch('backend.app.recognition_model.create_whisper_model', side_effect=lambda *a, **k: object()) as create:
            first = self.worker.load_model('small')
            self.assertIs(self.worker.load_model('small'), first)
            (folder / 'model.bin').write_bytes(b'changed')
            self.assertIsNot(self.worker.load_model('small'), first)
        self.assertEqual(create.call_count, 2)
        self.assertEqual(create.call_args.kwargs['compute_type'], 'int8')
        self.assertEqual(self.worker.health()['cpu']['loaded_model_threads'], self.settings.cpu_threads)


class ScriptedQueue:
    """queue.Queue double: scripted get() results; Empty raises."""
    def __init__(self, *items):
        self.items, self.done = list(items), 0
    def get(self, timeout=None):
        item = self.items.pop(0)
        if item is queue.Empty:
            raise queue.Empty
        return item
    def empty(self): return not self.items
    def task_done(self): self.done += 1
    def put(self, item): self.items.append(item)


class RunLoopTests(WorkerFixture):
    def run_items(self, *items):
        self.worker.queue = ScriptedQueue(*items, None)
        self.worker.run()
        return self.worker.queue

    def test_idle_scan_resumes_running_batch_then_derived_recovery(self):
        bid = self.batch('job')
        self.worker.analyses, self.worker.summaries = MagicMock(model=None), MagicMock(model=None)
        with patch.object(self.worker, 'batch') as batch:
            self.run_items(queue.Empty)
        batch.assert_called_once_with(bid)
        self.worker.analyses.recover.assert_called_once()
        self.worker.summaries.recover.assert_called_once()

    def test_idle_scan_ignores_finished_batches(self):
        bid = self.batch('job')
        self.store.request_stop(bid)
        self.worker.analyses = MagicMock(model=None)
        with patch.object(self.worker, 'batch') as batch:
            self.run_items(queue.Empty)
        batch.assert_not_called()
        self.worker.analyses.recover.assert_called_once()

    def test_idle_scan_failure_blocks_after_recovery_fault(self):
        self.batch('job')
        self.worker.analyses = MagicMock(model=None)
        def fault(*_):
            self.worker.fault = {'message': 'x'}
        with patch.object(self.worker, 'batch', side_effect=RuntimeError()), \
             patch.object(self.worker, '_recover_safely', side_effect=fault) as recover:
            self.run_items(queue.Empty)
        recover.assert_called_once()
        self.worker.analyses.recover.assert_not_called()

    def test_idle_scan_errors_are_logged(self):
        self.worker.analyses = MagicMock(model=None)
        self.worker.analyses.recover.side_effect = OSError('db')
        with self.assertLogs(level='ERROR'):
            self.run_items(queue.Empty)
        # Without derived services or after stop, idle is a no-op.
        self.worker.analyses = None
        self.run_items(queue.Empty)

    def test_items_dispatch_and_fault_skips(self):
        self.worker.analyses, self.worker.summaries = MagicMock(model=None), MagicMock(model=None)
        self.worker.clip_retries = MagicMock()
        bid = self.batch('job')
        with patch.object(self.worker, 'batch') as batch, patch.object(self.worker, 'render') as render:
            # 묶음 항목은 신호일 뿐이다. 항목의 ID('stale')가 아니라 running 묶음을 시작 순서대로 처리한다.
            q = self.run_items(('analysis', 'a'), ('summary', 's'), ('clip_retry', 'c'), ('batch', 'stale'),
                               ('render', 'r', b'srt', None, None, 0))
        self.worker.analyses.execute.assert_called_once_with('a')
        self.worker.summaries.execute.assert_called_once_with('s')
        self.worker.clip_retries.execute.assert_called_once_with('c')
        batch.assert_called_once_with(bid)
        render.assert_called_once_with('r', b'srt', None, None, 0)
        self.assertEqual(q.done, 6)
        self.worker.fault = {'message': 'x'}
        with patch.object(self.worker, 'batch') as batch:
            self.run_items(('batch', 'b'))
        batch.assert_not_called()

    def test_operation_failure_recovers_and_cleanup_failure_is_logged(self):
        bid = self.batch('job')
        with patch.object(self.worker, 'batch', side_effect=RuntimeError()), \
             patch.object(self.worker, '_recover_safely') as recover, \
             patch.object(self.worker, 'release_text_models', side_effect=[None, OSError('close')]):
            with self.assertLogs(level='ERROR') as logs:
                self.run_items(('batch', 'b'))
        # 실패한 묶음(bid)만 복구한다. 항목의 ID 로 복구하면 엉뚱한 묶음을 실패로 적는다.
        recover.assert_called_once()
        self.assertEqual(recover.call_args.args[0], ('batch', bid))
        self.assertTrue(any('cleanup failed' in line for line in logs.output))

    def test_speech_model_is_dropped_when_queue_empties(self):
        """큐가 비면 텍스트 모델과 함께 STT 모델도 내린다(목차 단계를 거치지 않고 끝난 묶음 뒤에도)."""
        self.worker.model, self.worker.model_name = object(), 'turbo'
        with patch.object(self.worker, 'batch'):
            self.run_items(('batch', 'b'))
        self.assertIsNone(self.worker.model)
        self.assertIsNone(self.worker.model_name)

    def test_stop_event_ends_loop(self):
        self.worker.stop_event.set()
        self.worker.queue = ScriptedQueue()
        self.worker.run()


class BatchTests(WorkerFixture):
    def test_missing_batch_after_reset_is_ignored(self):
        with self.store.connection() as db:
            db.execute("INSERT INTO reset_intents VALUES ('gone','deleting','{}',NULL)")
        self.assertIsNone(self.worker.batch('gone'))
        with self.assertRaises(DomainError):
            self.worker.batch('never-existed')

    def test_non_running_batch_and_stop_event(self):
        bid = self.store.register([dict(id='d', name='d.mp4', relative_path='d.mp4', path=self.source,
                                        digest='a' * 64, duration=1)])
        with patch.object(self.worker, '_process_job') as process:
            self.worker.batch(bid)  # draft
            running = self.batch('job')
            self.worker.stop_event.set()
            self.worker.batch(running)
        process.assert_not_called()
        self.assertEqual(self.store.batch(running)['state'], 'interrupted')

    def test_shutdown_mid_video_leaves_batch_restartable(self):
        """인식 도중 '서버 종료'(stop)하면 지금 영상·대기 영상이 멈춤으로 남고, 다음 실행에서 묶음째 재시작된다.
        예전에는 failed·interrupted 가 되어 재시작·작업 초기화가 막히고 영상마다 재시도해야 했다."""
        bid = self.batch('v1', 'v2', 'v3')

        def transcribe(model, job, options, check, phase, payload=None):
            self.worker.stop()   # 사용자가 인식 도중 '서버 종료'를 누른 순간
            check()              # 다음 인식 창 경계의 확인
            return []

        def load_model(*_):
            self.worker.model_name = 'turbo'
            return SimpleNamespace(feature_extractor=object())

        checkpoints = SimpleNamespace(open=lambda *a, **k: None, transcribe=transcribe,
                                      cleanup_completed=lambda *a: None)
        with patch('backend.app.worker.require_audio_track'),              patch('backend.app.checkpoints.checkpoint_manager', return_value=checkpoints),              patch.object(self.worker, 'load_model', side_effect=load_model):
            self.worker.batch(bid)
        self.assertTrue(self.worker.stop_event.is_set())
        Store(self.settings.data / 'workspace.sqlite3').recover()   # 다음 실행의 시작 정리
        batch = self.store.batch(bid)
        self.assertEqual((batch['state'], [job['state'] for job in batch['jobs']]), ('stopped', ['stopped'] * 3))
        self.assertTrue(self.store.restart(bid))

    def test_pending_derived_stage_keeps_batch_active(self):
        bid = self.batch('a', 'b')
        def process(job):
            self.store.complete(job['id'], [dict(start=0, end=1, text='자막')])
        self.worker.summaries = MagicMock(model=None)
        self.worker.summaries.recover.return_value = ['run']
        self.worker.summaries.status.return_value = {'status': 'queued'}
        with patch.object(self.worker, '_process_job', side_effect=process):
            self.worker.batch(bid)
        self.worker.summaries.execute.assert_called_once_with('run')
        self.assertEqual(self.store.job('b')['state'], 'queued')  # never skipped ahead
        self.assertEqual(self.store.batch(bid)['state'], 'running')

    def test_finish_video_stops_when_paused_or_shutting_down(self):
        bid = self.batch('a')
        self.worker.analyses = MagicMock(model=None)
        self.store.request_stop(bid)
        self.assertTrue(self.worker._finish_video('a', bid))
        self.worker.analyses.recover.assert_not_called()
        self.worker.stop_event.set()
        self.assertTrue(self.worker._finish_video('a', bid))

    def test_finished_video_is_skipped_without_waiting_requests(self):
        """남은 목차·요약 요청이 없는 영상은 recover·status 를 부르지 않는다(모델 대기 중 5초마다 재검사하던 비용)."""
        bid = self.batch('a')
        self.worker.analyses = MagicMock(model=None)
        self.worker.analyses.recover.return_value = []
        self.worker.analyses.status.return_value = {'status': 'completed'}
        with self.store.connection() as db:
            for table in ('analysis_requests', 'analysis_runs', 'summary_runs', 'question_runs'):
                db.execute(f'CREATE TABLE {table} (id TEXT, job_id TEXT, state TEXT)')
            db.execute("INSERT INTO analysis_runs VALUES ('old','a','completed')")
        self.assertTrue(self.worker._finish_video('a', bid))
        self.worker.analyses.recover.assert_not_called()
        with self.store.connection() as db:   # 다시 요청한 영상은 이어서 처리한다
            db.execute("INSERT INTO analysis_requests VALUES ('new','a','pending')")
        self.assertTrue(self.worker._finish_video('a', bid))
        self.worker.analyses.recover.assert_called_once_with('a', enqueue=False)

    def pause_during_summary(self, bid):
        """요약 실행 도중 일시중지되어 pause 로 끊긴 것처럼 summary_runs 를 running → queued 로 바꾸는 execute 대역."""
        def execute(run_id):
            with self.store.connection() as db:
                db.execute("INSERT INTO summary_runs VALUES ('a','running')")
            self.store.request_stop(bid)
            with self.store.connection() as db:
                db.execute("UPDATE summary_runs SET state='queued'")
        with self.store.connection() as db:
            db.execute('CREATE TABLE summary_runs (job_id TEXT, state TEXT)')
        self.worker.summaries = MagicMock(model=None)
        self.worker.summaries.recover.return_value = ['run']
        self.worker.summaries.status.return_value = {'status': 'queued'}
        self.worker.summaries.execute.side_effect = execute

    def test_pause_during_inline_text_stage_settles_stopped(self):
        """묶음 처리 중 요약이 일시중지로 끊기면 queued 실행을 기다리지 않고 묶음을 stopped 로 확정한다."""
        bid = self.batch('a', 'b')
        self.pause_during_summary(bid)
        def process(job):
            self.store.complete(job['id'], [dict(start=0, end=1, text='자막')])
        with patch.object(self.worker, '_process_job', side_effect=process):
            self.worker.batch(bid)
        self.assertEqual((self.store.batch(bid)['state'], self.store.job('b')['state']), ('stopped', 'stopped'))

    def test_pause_during_queued_text_run_settles_stopped(self):
        """큐로 들어온 단독 요약이 일시중지로 끊겨도 _dispatch 가 stop_requested 묶음을 stopped 로 확정한다."""
        bid = self.batch('a', 'b')
        self.store.claim_job('a')
        self.store.complete('a', [dict(start=0, end=1, text='자막')])
        self.pause_during_summary(bid)
        with patch.object(self.worker, 'prepare_text_model'):
            self.worker._dispatch((worker_module.JOB_SUMMARY, 'run'))
        self.assertEqual(self.store.batch(bid)['state'], 'stopped')


class DirectTranscribeTests(WorkerFixture):
    """체크포인트 관리자가 None 을 돌려줄 때의 직접 인식 경로."""
    def setUp(self):
        super().setUp()
        self.bid = self.batch('job', duration=0)
        self.store.claim_job('job')
        self.manager = SimpleNamespace(open=lambda *a, **k: None, cleanup_completed=lambda *a: None)

    def process(self, model):
        self.worker.model_factory = lambda _name: model
        with patch('backend.app.worker.require_audio_track'), \
             patch('backend.app.checkpoints.checkpoint_manager', return_value=self.manager):
            self.worker._process_job(self.store.job('job'))
        return self.store.job('job')

    def test_direct_generator_skips_blank_and_keeps_words(self):
        word = SimpleNamespace(start=.1, end=.2, word='말')
        segments = [SimpleNamespace(start=0, end=.5, text='  ', words=None),
                    SimpleNamespace(start=.1, end=.9, text=' 말 ', words=[word])]
        class Gen:
            closed = False
            def __iter__(self): return iter(segments)
            def close(self): Gen.closed = True
        model = SimpleNamespace(transcribe=lambda path, **o: (Gen(), SimpleNamespace(duration=0)))
        def cleanup(*_): raise OSError('busy')
        self.manager.cleanup_completed = cleanup
        with self.assertLogs(level='WARNING'):
            job = self.process(model)
        self.assertEqual((job['state'], job['progress']), ('completed', 1))
        self.assertTrue(Gen.closed)
        result = self.store.result('job')
        self.assertEqual(result['recognition_original'][0]['words'], [dict(start=.1, end=.2, word='말')])
        self.assertEqual(len(result['recognition_original']), 1)
        self.assertEqual(list(self.worker.activity['job']['heard']), ['말'])   # 가짜 모델 경로도 미리보기를 채운다

    def test_stop_requested_before_start_is_acknowledged(self):
        self.store.request_stop(self.bid)
        job = self.process(SimpleNamespace())
        self.assertEqual(job['state'], 'stopped')
        self.assertEqual(self.worker.activity['job']['processing_phase'], 'stopped')


class FakeProcess:
    def __init__(self, polls, code=0, output=None, size=4, hang=False, on_poll=None):
        self.polls, self.returncode, self.output, self.size, self.hang = list(polls), code, output, size, hang
        self.terminated = self.killed = False
        self.on_poll = on_poll
    def poll(self):
        if self.on_poll:
            self.on_poll()
            self.on_poll = None
        if self.terminated and not self.hang:
            return -1
        value = self.polls.pop(0) if self.polls else self.returncode
        if value is not None and self.output:
            self.output.write_bytes(b'x' * self.size)
        return value
    def wait(self, timeout=None):
        if self.hang and not self.killed:
            raise subprocess.TimeoutExpired('ffmpeg', timeout)
        if not self.terminated and timeout and timeout < 1:
            raise subprocess.TimeoutExpired('ffmpeg', timeout)
    def terminate(self): self.terminated = True
    def kill(self): self.killed = True


class RenderTests(WorkerFixture):
    def setUp(self):
        super().setUp()
        self.completed()
        self.render_row, self.srt = self.store.create_render('job', 0)
        self.rid = self.render_row['id']
        self.partial = self.settings.outputs / self.rid / 'partial.mp4'

    def render(self, process=None, ffmpeg='ffmpeg', **kwargs):
        with patch.object(self.settings, 'ffmpeg', return_value=ffmpeg), \
             patch('backend.app.file_safety.regular_media_file'), \
             patch.object(worker_module.subprocess, 'Popen', return_value=process) as popen:
            self.worker.render(self.rid, self.srt, **kwargs)
        self.assertIsNone(self.worker.process)
        return self.store.render(self.rid), popen

    def test_missing_ffmpeg_and_pre_cancel(self):
        state, _ = self.render(ffmpeg=None)
        self.assertEqual(state['error'], 'FFmpeg 실행 파일이 없습니다.')
        cancel = threading.Event()
        cancel.set()
        state, popen = self.render(cancel_event=cancel)
        self.assertIn('취소', state['error'])
        popen.assert_not_called()

    def test_success_and_platform_font(self):
        for name, font in (('nt', 'Malgun Gothic'), ('posix', 'Noto Sans CJK KR')):
            with patch.object(worker_module.os, 'name', name):
                state, popen = self.render(FakeProcess([None, 0], output=self.partial))
            self.assertEqual(state['state'], 'completed')
            self.assertIn(f'FontName={font},', popen.call_args.args[0][popen.call_args.args[0].index('-vf') + 1])
            (self.settings.outputs / self.rid / 'subtitled.mp4').unlink()

    def test_running_limits_terminate_and_remove_partial(self):
        cancel = threading.Event()
        cases = [
            (dict(cancel_event=cancel), lambda: cancel.set(), '취소'),
            (dict(max_bytes=1), lambda: self.partial.write_bytes(b'xx'), '용량 제한'),
            (dict(reserve_bytes=10 ** 18), lambda: None, '디스크 여유 공간'),
        ]
        for kwargs, prepare, message in cases:
            with self.subTest(message=message):
                cancel.clear()
                process = FakeProcess([None] * 3, on_poll=prepare)
                state, _ = self.render(process, **kwargs)
                self.assertIn(message, state['error'])
                self.assertTrue(process.terminated)
                self.assertFalse(self.partial.exists())

    def test_shutdown_during_render(self):
        self.worker.stop_event.set()
        state, _ = self.render(FakeProcess([None] * 3))
        self.assertIn('취소', state['error'])

    def test_ffmpeg_failure_and_hung_process_is_killed(self):
        state, _ = self.render(FakeProcess([None, 1], code=1, output=self.partial))
        self.assertIn('MP4 생성에 실패했습니다', state['error'])
        self.assertFalse(self.partial.exists())
        state, _ = self.render(FakeProcess([0], size=0, output=self.partial))
        self.assertIn('MP4 생성에 실패했습니다', state['error'])
        hung = FakeProcess([None] * 10, hang=True)
        self.worker.stop_event.set()
        state, _ = self.render(hung)
        self.assertTrue(hung.killed)


if __name__ == '__main__':
    unittest.main()
