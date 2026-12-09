"""Worker 의 화이트박스 경로 검사: 복구, 실행 루프, 묶음 처리, 체크포인트 없는 직접 인식, MP4 렌더.

- 사용 불가 상태의 제출 거부, 실패 기록 재시도, 진행 현황, 모델 적재 캐시.
- 대기열이 빌 때의 재개 검사, 작업 종류별 분기, 묶음 일시 정지·종료.
- 렌더: OS별 자막 글꼴(Windows 맑은 고딕, Linux Noto Sans CJK KR), 취소·용량·디스크 한도, 멈춘 FFmpeg 종료.
임시 폴더의 실제 SQLite 만 쓴다. 모델·FFmpeg 프로세스·사용자 작업 폴더는 쓰지 않는다.

대상: backend.app.worker.Worker 의 ensure_available·health·_recover_operation·_recover_safely·progress_snapshot·
    set_phase·close·release_text_models·load_model·run·_dispatch·batch·_finish_video·_process_job·render.
왜: Worker 는 한 스레드에서 큐를 돌며 상태를 DB 에 적는다. 예외·종료·일시중지가 어느 지점에서 끼어들어도
    스레드가 죽지 않고 묶음이 재시작 가능한 상태로 남는지를 실제 모델 없이 분기별로 확인한다.
가짜 객체·fixture: WorkerFixture(임시 폴더 Settings·Store·Worker), ScriptedQueue(정해진 get 결과를 내는 큐),
    FakeProcess(FFmpeg Popen 대역), MagicMock 텍스트 서비스, SimpleNamespace 체크포인트 관리자·STT 모델.
    support.store_fixtures.register_videos 가 묶음을 등록하고 시작한다.
실행: bangul-subtitle-windows 에서 `.venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_whitebox_core_worker.py"`
"""
# 표준 라이브러리
from pathlib import Path
import queue
import subprocess
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch, MagicMock

# 검사 대상(앱 백엔드)과 테스트 공용 도우미
from backend.app import worker as worker_module
from backend.app.config import Settings
from backend.app.errors import DomainError
from backend.app.store import Store
from backend.app.worker import Worker
from support.store_fixtures import register_videos


class WorkerFixture(unittest.TestCase):
    """임시 폴더 설정으로 실제 Store·Worker 를 만든다. 스레드는 띄우지 않고 메서드를 직접 부른다."""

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
        """영상 ID 들로 묶음을 등록·시작(running)한다."""
        return register_videos(self.store, self.source, {i: f'{i}.mp4' for i in ids}, duration=duration)

    def completed(self):
        """자막 한 구간을 저장하고 묶음을 닫은 완료 영상 'job' 을 만든다(렌더 검사용)."""
        bid = self.batch('job')
        self.store.claim_job('job')
        self.store.complete('job', [dict(start=0, end=1, text='자막')])
        self.store.finish_batch(bid)
        return bid


class HealthAndRecoveryTests(WorkerFixture):
    """사용 가능 여부·실패 기록 복구·진행 현황·자원 해제."""

    def test_unavailable_worker_rejects_submissions(self):
        """스레드를 띄우지 않은 Worker 는 모든 제출을 503 으로 거절한다. recovering 이면 health 가 'recovering',
        fault 가 있으면 ensure_available 이 그 문구로 거절한다."""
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
        """항목 종류별로 서비스의 실패 기록 함수를 부르고, 렌더는 Store 에 failed 로 적는다."""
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
        """묶음 복구: 진행 중이던 인라인 요약을 먼저 실패로 적고, 처리 중 영상은 failed, 일시중지 처리 중 영상은
        stopped 로 바꾼다. 완료 영상은 그대로이고 묶음은 멈춘 영상이 있어 stopped 다."""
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
        """기록이 한 번 실패하면 기다렸다 한 번 더 시도한다. 두 번 다 실패하면 fault 로 Worker 를 막는다."""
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
        self.worker.stop_event.set()  # 종료 중이면 기다렸다 다시 시도하지 않고 바로 fault 다
        with patch.object(self.worker, '_recover_operation', side_effect=OSError('disk')) as op:
            self.worker._recover_safely(('render', 'r'), RuntimeError())
        self.assertEqual(op.call_count, 1)
        self.assertIsNotNone(self.worker.fault)

    def test_progress_snapshot_paths(self):
        """처리 중 영상은 set_phase 로 정한 단계, 대기 영상은 'queued' 다. storage_error 가 있으면 모든 영상이 'unavailable' 이다."""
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
        """close 는 텍스트 서비스를 닫고, 아직 도는(poll 이 None) FFmpeg 만 terminate 한다."""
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
        """모델 닫기가 실패하면 fault 를 세우고 503 이다. keep 으로 넘긴 모델은 닫지 않아 예외가 없다."""
        model = MagicMock()
        model.close.side_effect = OSError('busy')
        self.worker.analyses = SimpleNamespace(model=model)
        self.worker.summaries = SimpleNamespace(model=model)  # 같은 모델 객체를 공유하면 한 번만 닫는다
        with self.assertRaises(DomainError) as caught:
            self.worker.release_text_models()
        self.assertEqual(caught.exception.status, 503)
        self.assertIsNotNone(self.worker.fault)
        self.worker.release_text_models(keep=model)


class LoadModelTests(WorkerFixture):
    """음성 인식 모델 적재: 지원하지 않는 이름·로컬 파일 없음·적재 캐시."""

    def test_inactive_model_rejected(self):
        """새 추론에 쓰지 않는 모델 이름(qwen3-asr)은 DomainError 다."""
        with self.assertRaises(DomainError):
            self.worker.load_model('qwen3-asr')

    def test_missing_local_model(self):
        """settings.model_path 가 None 이면 다운로드하지 않고 '로컬 모델 파일이 없습니다'로 거절한다."""
        with patch.object(self.settings, 'model_path', return_value=None):
            with self.assertRaisesRegex(DomainError, '로컬 모델 파일이 없습니다'):
                self.worker.load_model('turbo')

    def test_real_loader_is_cached_by_signature(self):
        """같은 모델 파일이면 적재 결과를 재사용하고, 파일 내용이 바뀌면 다시 만든다. CPU 에서는 compute_type=int8 이다."""
        folder = self.root / 'model'
        folder.mkdir()
        (folder / 'model.bin').write_bytes(b'w')
        with patch.object(self.settings, 'model_path', return_value=folder), \
             patch('backend.app.recognition_model.create_whisper_model', side_effect=lambda *a, **k: object()) as create:
            first = self.worker.load_model('turbo')
            self.assertIs(self.worker.load_model('turbo'), first)
            (folder / 'model.bin').write_bytes(b'changed')
            self.assertIsNot(self.worker.load_model('turbo'), first)
        self.assertEqual(create.call_count, 2)
        self.assertEqual(create.call_args.kwargs['compute_type'], 'int8')
        self.assertEqual(self.worker.health()['cpu']['loaded_model_threads'], self.settings.cpu_threads)


class ScriptedQueue:
    """queue.Queue 대역. get() 이 정해 둔 항목을 차례로 내고, queue.Empty 자리에서는 Empty 를 던진다.
    run() 은 마지막 None 을 받으면 끝나므로 유휴 분기(Empty)를 한 번만 정확히 지나게 할 수 있다."""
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
    """run 루프의 유휴 재개·항목 분기·예외 복구·모델 정리."""

    def run_items(self, *items):
        """items 뒤에 종료 신호 None 을 붙여 run() 을 이 스레드에서 끝까지 돌린다."""
        self.worker.queue = ScriptedQueue(*items, None)
        self.worker.run()
        return self.worker.queue

    def test_idle_scan_resumes_running_batch_then_derived_recovery(self):
        """큐가 비면 running 묶음을 이어 처리하고, 목차·요약 서비스의 recover 를 부른다."""
        bid = self.batch('job')
        self.worker.analyses, self.worker.summaries = MagicMock(model=None), MagicMock(model=None)
        with patch.object(self.worker, 'batch') as batch:
            self.run_items(queue.Empty)
        batch.assert_called_once_with(bid)
        self.worker.analyses.recover.assert_called_once()
        self.worker.summaries.recover.assert_called_once()

    def test_idle_scan_ignores_finished_batches(self):
        """running 이 아닌(일시중지한) 묶음은 유휴 재개 대상이 아니다. 목차 recover 는 그대로 부른다."""
        bid = self.batch('job')
        self.store.request_stop(bid)
        self.worker.analyses = MagicMock(model=None)
        with patch.object(self.worker, 'batch') as batch:
            self.run_items(queue.Empty)
        batch.assert_not_called()
        self.worker.analyses.recover.assert_called_once()

    def test_idle_scan_failure_blocks_after_recovery_fault(self):
        """유휴 재개 중 묶음 처리가 예외로 끝나 복구가 fault 를 세우면 뒤의 목차 recover 를 부르지 않는다."""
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
        """유휴 재개의 recover 예외는 ERROR 로그만 남기고 루프를 계속한다."""
        self.worker.analyses = MagicMock(model=None)
        self.worker.analyses.recover.side_effect = OSError('db')
        with self.assertLogs(level='ERROR'):
            self.run_items(queue.Empty)
        # 목차 서비스가 없으면(analyses=None) 유휴 재개를 건너뛴다(run 의 `if self.analyses` 조건).
        self.worker.analyses = None
        self.run_items(queue.Empty)

    def test_items_dispatch_and_fault_skips(self):
        """종류별 항목을 각 서비스·batch·render 로 보내고 항목마다 task_done 한다(None 포함 6번).
        fault 가 있으면 항목을 실행하지 않고 꺼내기만 한다."""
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
        """묶음 처리 예외는 실패한 running 묶음 ID 로 복구를 부르고, 모델 정리 실패는 로그만 남긴다."""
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
        """stop_event 가 켜져 있으면 큐를 보지 않고 바로 끝난다."""
        self.worker.stop_event.set()
        self.worker.queue = ScriptedQueue()
        self.worker.run()


class BatchTests(WorkerFixture):
    """batch 의 끝나는 길(삭제·running 아님·종료·일시중지·텍스트 단계 대기)과 _finish_video."""

    def test_missing_batch_after_reset_is_ignored(self):
        """초기화 기록(reset_intents)이 있는 404 묶음은 조용히 끝나고, 기록 없는 404 는 DomainError 로 올린다."""
        with self.store.connection() as db:
            db.execute("INSERT INTO reset_intents VALUES ('gone','deleting','{}',NULL)")
        self.assertIsNone(self.worker.batch('gone'))
        with self.assertRaises(DomainError):
            self.worker.batch('never-existed')

    def test_non_running_batch_and_stop_event(self):
        """draft 묶음과, stop_event 만 켜진(Worker.stop 으로 일시중지하지 않은) running 묶음은 영상을 처리하지 않는다.
        뒤의 묶음은 대기 영상이 남은 채 finish_batch 를 거쳐 interrupted 가 된다."""
        bid = self.store.register([dict(id='d', name='d.mp4', relative_path='d.mp4', path=self.source,
                                        digest='a' * 64, duration=1)])
        with patch.object(self.worker, '_process_job') as process:
            self.worker.batch(bid)  # draft 묶음은 running 이 아니라 아무것도 하지 않는다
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
        """첫 영상의 요약이 실행 뒤에도 queued 면 그 영상에서 기다리며 묶음을 running 으로 둔다."""
        bid = self.batch('a', 'b')
        def process(job):
            self.store.complete(job['id'], [dict(start=0, end=1, text='자막')])
        self.worker.summaries = MagicMock(model=None)
        self.worker.summaries.recover.return_value = ['run']
        self.worker.summaries.status.return_value = {'status': 'queued'}
        with patch.object(self.worker, '_process_job', side_effect=process):
            self.worker.batch(bid)
        self.worker.summaries.execute.assert_called_once_with('run')
        self.assertEqual(self.store.job('b')['state'], 'queued')  # 앞 영상의 요약을 기다리며 뒤 영상을 먼저 하지 않는다
        self.assertEqual(self.store.batch(bid)['state'], 'running')

    def test_finish_video_stops_when_paused_or_shutting_down(self):
        """일시중지된 묶음이나 종료 중에는 텍스트 단계를 시작하지 않고 다음으로 넘어가도 된다(True)."""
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
        """model_factory 로 가짜 STT 모델을 넣고 오디오 트랙 검사를 건너뛴 채 _process_job 을 한 번 부른다."""
        self.worker.model_factory = lambda _name: model
        with patch('backend.app.worker.require_audio_track'), \
             patch('backend.app.checkpoints.checkpoint_manager', return_value=self.manager):
            self.worker._process_job(self.store.job('job'))
        return self.store.job('job')

    def test_direct_generator_skips_blank_and_keeps_words(self):
        """빈 글 구간은 버리고 단어 시각을 인식 원본에 남긴다. 생성기를 닫고, 체크포인트 정리 실패는 WARNING 로그만 남긴다."""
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
        """인식 시작 전에 일시중지된 영상은 모델을 쓰지 않고 stopped 로 확정한다."""
        self.store.request_stop(self.bid)
        job = self.process(SimpleNamespace())
        self.assertEqual(job['state'], 'stopped')
        self.assertEqual(self.worker.activity['job']['processing_phase'], 'stopped')


class FakeProcess:
    """FFmpeg Popen 대역. polls 를 차례로 돌려주고, 끝(값이 None 아님)을 알릴 때 output 에 size 바이트를 쓴다.
    terminate 뒤에는 -1, hang=True 면 kill 전까지 wait 가 TimeoutExpired 를 던진다(멈춘 FFmpeg).
    on_poll 은 첫 poll 때 한 번 불러 실행 도중의 취소·용량 초과를 만든다."""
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
    """자막 입힌 MP4 렌더의 실패·취소·한도·글꼴 분기."""

    def setUp(self):
        super().setUp()
        self.completed()
        self.render_row, self.srt = self.store.create_render('job', 0)
        self.rid = self.render_row['id']
        self.partial = self.settings.outputs / self.rid / 'partial.mp4'

    def render(self, process=None, ffmpeg='ffmpeg', **kwargs):
        """FFmpeg 경로·미디어 파일 검사·Popen 을 바꿔 render 를 부르고 렌더 행과 Popen mock 을 돌려준다."""
        with patch.object(self.settings, 'ffmpeg', return_value=ffmpeg), \
             patch('backend.app.file_safety.regular_media_file'), \
             patch.object(worker_module.subprocess, 'Popen', return_value=process) as popen:
            self.worker.render(self.rid, self.srt, **kwargs)
        self.assertIsNone(self.worker.process)
        return self.store.render(self.rid), popen

    def test_missing_ffmpeg_and_pre_cancel(self):
        """FFmpeg 이 없으면 그 문구로 실패하고, 시작 전에 취소됐으면 Popen 을 부르지 않는다."""
        state, _ = self.render(ffmpeg=None)
        self.assertEqual(state['error'], 'FFmpeg 실행 파일이 없습니다.')
        cancel = threading.Event()
        cancel.set()
        state, popen = self.render(cancel_event=cancel)
        self.assertIn('취소', state['error'])
        popen.assert_not_called()

    def test_success_and_platform_font(self):
        """os.name 이 nt 면 Malgun Gothic, posix 면 Noto Sans CJK KR 을 -vf 자막 필터의 FontName 으로 쓴다."""
        for name, font in (('nt', 'Malgun Gothic'), ('posix', 'Noto Sans CJK KR')):
            with patch.object(worker_module.os, 'name', name):
                state, popen = self.render(FakeProcess([None, 0], output=self.partial))
            self.assertEqual(state['state'], 'completed')
            self.assertIn(f'FontName={font},', popen.call_args.args[0][popen.call_args.args[0].index('-vf') + 1])
            (self.settings.outputs / self.rid / 'subtitled.mp4').unlink()

    def test_running_limits_terminate_and_remove_partial(self):
        """실행 도중 취소·출력 용량 초과·디스크 여유 부족이면 FFmpeg 을 끝내고 partial.mp4 를 지운다."""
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
        """앱 종료(stop_event) 중의 렌더는 취소로 끝난다."""
        self.worker.stop_event.set()
        state, _ = self.render(FakeProcess([None] * 3))
        self.assertIn('취소', state['error'])

    def test_ffmpeg_failure_and_hung_process_is_killed(self):
        """종료 코드 1·빈 출력 파일은 생성 실패다. terminate 뒤에도 끝나지 않는 FFmpeg 은 kill 한다."""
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
