"""
test_video_workflow.py - 실제 Worker·서비스·SQLite 로 영상별 전체 흐름(STT → 목차 경계 → 제목 → 요약)을 고정한다.
  (예전의 목차별 메모 단계는 없어졌다. 생성 요청 단계는 ALL_STAGES 의 stt·plan·titles·summary 넷이다.)

무엇을 고정하나:
  1. 영상 하나가 모든 단계를 끝낸 뒤에야 다음 영상의 STT 가 시작된다. 텍스트 모델은 동시에 하나만 올라와 있고,
     다음 STT 전에 반드시 내려간다. 인라인 실행이라 큐에 중복 작업을 넣지 않는다.
  2. 화면 진행 표시(workflow_phase)는 chapter_waiting → chapter_titles → summary_generation
     순서이며, 자막 완료(completed)와 전체 완료(workflow_completed)를 따로 센다.
  3. 목차 모델이 없으면 다음 영상을 기다리게 하고, 다시 시작해도 STT 를 반복하지 않는다.
     요청 뒤 설정이 바뀐(CONFIG_CHANGED) 목차 요청은 기다리지 않고 다음 영상으로 넘어간다.
  4. 마지막 영상 제목 단계에서 일시정지하면 재시작 후 남은 요약만 한다. 일시정지 중에는 복구가 대기를 우회하지 못한다.
  5. 요약·제목 실패는 자막·목차를 지우지 않고 다음 영상으로 넘어가며 완료로 세지 않는다.
  6. 자막 시각을 바꿔 저장하면 그 영상은 결과를 다시 만들 때까지 완료에서 빠진다(chapter_stale). 문구만 고치면 완료를 유지한다.
  7. 진행 상태를 읽다 DB 오류가 나면 완료를 지어내지 않고 storage_error 를 알린다.
  8. 유휴 재개 실패·인라인 요약 저장 실패는 같은 묶음 복구 경로로 처리되고 Worker 는 고장(fault) 상태가 아니다.
  9. 일시정지 뒤 생성 범위 바꾸기(Store.change_output_stage): 늘리면 끝난 영상의 새 단계부터, 줄이면 시작 전 단계만 취소한다.
 10. 여러 묶음은 시작 순서(queued_at)대로 처리하고, 재시도한 영상은 남은 영상·앞 묶음 뒤에 줄을 선다.
왜: 사용자가 확정한 처리 순서다(영상 단위 완결, ENGINEERING.md 의 Worker 순서). 메모리 한도 때문에 모델을 동시에 올리지 않는다.

가짜 객체:
  test_summary.Model - 목차·요약 응답을 결정적으로 돌려주는 텍스트 모델 대역.
  Worker._process_job 를 stt() 로 바꿔 실제 디코딩·Whisper 없이 두 줄 자막을 저장한다.
  각 텍스트 모델의 generate·start·close 를 감싸 단계 순서(self.events),
  그 시점의 진행 상태(self.snapshots), 메모리에 올라온 모델(self.resident)을 기록한다.
  self.hook(phase) 로 특정 단계에서 일시정지·실패를 끼워 넣는다.
실행(bangul-subtitle-windows 에서): .venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_video_workflow.py"
  test_summary(와 그것이 부르는 test_analysis 등)를 import 하므로 discover 형식으로 돌린다. 전체 검사는 scripts/test.ps1.
"""
from pathlib import Path
import queue
import tempfile
import unittest
from unittest.mock import patch

from backend.app.analysis_service import Analyses
from backend.app.config import Settings
from backend.app.errors import DomainError
from backend.app.store import Store
from backend.app.summary_service import Summaries
from backend.app.worker import JOB_BATCH, Worker
from test_summary import Model


ALL_STAGES = ('stt', 'plan', 'titles', 'summary')  # 영상 하나의 단계 순서(plan=anchor 인용, titles=LABEL)


def phase_of(schema):
    """응답 스키마로 어느 단계의 생성 요청인지 판별한다."""
    properties = schema['properties']
    if 'segments' in properties:
        return 'plan'
    if 'title' in properties:
        return 'titles'
    return 'summary'


class VideoWorkflowTests(unittest.TestCase):
    """실제 Worker·Analyses·Summaries·Store 로 묶음 처리 순서, 생성 범위 변경, 일시정지·실패·복구 흐름을 검사한다."""

    def setUp(self):
        """임시 작업 폴더에 영상 a·b 묶음을 등록·시작하고, 텍스트 모델과 STT 를 기록용 대역으로 바꾼다.

        목차·요약 모델의 generate·start·close 를 감싸 self.events·self.snapshots·self.resident 에 남기고,
        Worker._process_job 은 stt() 로 바꿔 디코딩 없이 두 줄 자막을 저장한다. 테스트는 self.hook 으로 단계에 끼어든다.
        """
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings = Settings(root=Path(self.temp.name))
        self.store = Store(self.settings.data / 'workspace.sqlite3')
        self.worker = Worker(self.store, self.settings)
        self.analyses = Analyses(self.store, self.settings, self.worker, Model)
        self.summaries = Summaries(self.store, self.worker, Model(self.settings), auto_enabled=True)
        self.worker.analyses = self.analyses
        self.worker.summaries = self.summaries
        self.events = []
        self.snapshots = []
        self.current = None
        self.hook = lambda phase: None
        source = Path(self.temp.name) / 'fixture.mp4'
        source.write_bytes(b'never decoded')
        self.bid = self.store.register([
            dict(id=job_id, name=job_id + '.mp4', relative_path=job_id + '.mp4',
                 path=source, digest=job_id * 64, duration=60)
            for job_id in ('a', 'b')
        ])
        self.store.start(self.bid, 'turbo')
        self.resident = set()

        # ── 1. 텍스트 모델: 단계 기록 + 동시에 하나만 올라오는지 검사 ──
        for label, model in (('titles', self.analyses.model), ('summary', self.summaries.model)):
            generate = model.generate

            # 기본 인자로 반복 변수를 묶는다(늦은 바인딩 방지).
            def model_generate(prompt, schema, check, original=generate):
                """생성 요청을 (영상, 단계)로 기록하고 그 순간의 진행 상태를 남긴 뒤 hook 을 부르고 원래 generate 로 답한다."""
                phase = phase_of(schema)
                self.events.append((self.current, phase))
                self.snapshots.append(self.snapshot())
                self.hook(phase)
                return original(prompt, schema, check)

            def start(check, key=label):
                """모델 시작 대역. 취소 검사 뒤 이 모델을 '메모리에 올라옴'으로 표시하고, 동시에 둘이 올라오면 실패시킨다."""
                check()
                self.resident.add(key)
                self.assertEqual(len(self.resident), 1)

            def close(key=label):
                """모델 닫기 대역. '메모리에 올라옴' 표시를 지운다."""
                self.resident.discard(key)

            model.generate = model_generate
            model.start = start
            model.close = close

        # ── 2. STT: 디코딩 없이 두 줄 자막 저장 ──
        def stt(job):
            """Worker._process_job 대역. 텍스트 모델이 모두 내려갔는지 확인한 뒤 두 줄 자막으로 STT 완료를 저장하고 진행 상태를 남긴다."""
            self.assertFalse(self.resident, 'A text model must be released before the next STT')
            self.current = job['id']
            self.events.append((self.current, 'stt'))
            self.store.complete(job['id'], [
                dict(start=0, end=20, text='작업 전에 안전 점검을 합니다.'),
                dict(start=25, end=50, text='작업 후 도구를 정리합니다.'),
            ])
            self.snapshots.append(self.snapshot())

        self.stub = patch.object(self.worker, '_process_job', side_effect=stt)
        self.stub.start()
        self.addCleanup(self.stub.stop)

    def snapshot(self):
        """지금 묶음(self.bid)의 화면용 진행 상태(Worker.progress_snapshot)를 돌려준다."""
        return self.worker.progress_snapshot(self.store.batch(self.bid))

    def fail_at(self, job_id, phase, message):
        """job_id 영상의 phase 단계에서 DomainError 를 내도록 hook 을 건다."""
        def fail(current_phase):
            """지금 영상·단계가 지정한 것과 같으면 DomainError 를 내는 hook."""
            if self.current == job_id and current_phase == phase:
                raise DomainError(message)
        self.hook = fail

    def test_every_video_finishes_all_stages_before_next_stt(self):
        """a 의 네 단계가 끝난 뒤 b 가 시작되고, 진행 표시 순서와 완료 집계가 맞는다."""
        self.worker.batch(self.bid)
        self.assertEqual(self.events, [(job_id, phase) for job_id in ('a', 'b') for phase in ALL_STAGES])
        self.assertEqual(self.snapshot()['workflow_completed'], 2)
        self.assertFalse(self.resident)
        self.assertTrue(self.worker.queue.empty(), 'Inline execution must not enqueue duplicate work')
        self.assertEqual(self.snapshots[0]['completed'], 1)  # 자막 완료 집계 계약은 그대로다.
        self.assertEqual(self.snapshots[0]['workflow_completed'], 0)
        self.assertEqual([snapshot['jobs'][0]['workflow_phase'] for snapshot in self.snapshots[:4]],
                         ['chapter_waiting', 'chapter_titles', 'chapter_titles', 'summary_generation'])
        self.assertTrue(all(snapshot['workflow_completed'] == 0 for snapshot in self.snapshots[:4]))
        self.assertEqual(self.snapshots[4]['workflow_completed'], 1)
        self.assertTrue(all(job['workflow_finished'] >= job['finished'] for job in self.snapshot()['jobs']))
        # 단계별 소요 시간: 목차·제목·요약이 기록되고 끝난 뒤 열린 구간이 남지 않는다(STT 는 대역이라 기록 없음).
        for job in self.snapshot()['jobs']:
            self.assertEqual(sorted(job['stage_times']), ['chapter', 'summary', 'titles'])
            self.assertTrue(all(item['started'] is None for item in job['stage_times'].values()))

    def test_subtitles_only_batch_moves_on_after_each_stt(self):
        """자막만 생성: 영상마다 STT 만 돌고, 텍스트 모델·목차·요약 요청 없이 묶음이 완료된다."""
        with self.store.connection() as db:
            db.execute('UPDATE batches SET subtitles_only=1 WHERE id=?', (self.bid,))
        self.worker.batch(self.bid)
        self.assertEqual(self.events, [('a', 'stt'), ('b', 'stt')])
        self.assertFalse(self.resident)
        with self.store.connection() as db:
            for table in ('analysis_requests', 'summary_runs'):
                self.assertEqual(db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0], 0, table)
        snapshot = self.snapshot()
        self.assertEqual(snapshot['state'], 'completed')
        self.assertEqual(snapshot['workflow_completed'], 2)
        for job in snapshot['jobs']:
            self.assertEqual((job['workflow_state'], job['workflow_phase']), ('completed', 'completed'))
            self.assertEqual(job['workflow_finished'], job['finished'])

    def test_chapters_only_batch_skips_summary(self):
        """목차까지만 생성: 영상마다 STT·목차·제목만 돌고, 요약 없이 목차가 끝나면 영상이 완료된다."""
        with self.store.connection() as db:
            db.execute('UPDATE batches SET skip_summary=1 WHERE id=?', (self.bid,))
        self.worker.batch(self.bid)
        self.assertEqual(self.events, [(job_id, phase) for job_id in ('a', 'b') for phase in ALL_STAGES[:3]])
        with self.store.connection() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM summary_runs').fetchone()[0], 0)
        snapshot = self.snapshot()
        self.assertEqual(snapshot['state'], 'completed')
        self.assertEqual(snapshot['workflow_completed'], 2)
        for job in snapshot['jobs']:
            self.assertEqual((job['workflow_state'], job['workflow_phase']), ('completed', 'completed'))

    # ── 일시중지 뒤 생성 범위 바꾸기 ──

    def pause_at(self, job_id, phase):
        """job_id 영상의 phase 단계 생성 중에 일시중지를 요청한다(그 단계는 끝까지 마친다)."""
        def pause(current_phase):
            """지금 영상·단계가 지정한 것과 같으면 묶음 일시중지를 요청하는 hook."""
            if self.current == job_id and current_phase == phase:
                self.store.request_stop(self.bid)
        self.hook = pause

    def derived_rows(self, table, job_id, state):
        """table(analysis_requests·summary_runs 등)에서 job_id·state 가 맞는 행 수를 센다."""
        with self.store.connection() as db:
            return db.execute(f'SELECT COUNT(*) FROM {table} WHERE job_id=? AND state=?', (job_id, state)).fetchone()[0]

    def set_scope(self, subtitles_only, skip_summary):
        """묶음의 생성 범위 표시(subtitles_only·skip_summary)를 DB 에 직접 쓴다(시작 전 범위를 바꾸는 준비용)."""
        with self.store.connection() as db:
            db.execute('UPDATE batches SET subtitles_only=?,skip_summary=? WHERE id=?',
                       (subtitles_only, skip_summary, self.bid))

    def test_raise_scope_after_pause_runs_added_stage_for_finished_video_first(self):
        """목차까지(2단계)로 시작해 a 제목 단계에서 멈춘 뒤 요약까지(3단계)로 늘리면, 재시작 때 a 요약 → b 전체 순서다."""
        self.set_scope(0, 1)
        self.pause_at('a', 'titles')
        self.worker.batch(self.bid)
        self.assertEqual(self.store.batch(self.bid)['state'], 'stopped')
        self.assertEqual(self.derived_rows('summary_runs', 'a', 'pending'), 0)
        self.store.change_output_stage(self.bid, 'summary')
        self.assertEqual(self.derived_rows('summary_runs', 'a', 'pending'), 1)
        before = len(self.events)
        self.hook = lambda phase: None
        self.assertTrue(self.store.restart(self.bid))
        self.worker.batch(self.bid)
        self.assertEqual(self.events[before:], [('a', 'summary')] + [('b', phase) for phase in ALL_STAGES])
        snapshot = self.snapshot()
        self.assertEqual((snapshot['state'], snapshot['workflow_completed']), ('completed', 2))
        self.assertEqual((snapshot['subtitles_only'], snapshot['skip_summary']), (0, 0))

    def test_raise_from_subtitles_registers_chapters_and_summary_once(self):
        """자막만(1단계)으로 a 를 끝낸 뒤 멈추고 요약까지로 늘리면 a 에 목차·요약 요청이 한 번씩 생긴다."""
        self.set_scope(1, 0)
        # a STT 저장 직후 일시중지: b 는 stopped 로 남는다.
        original = self.worker._process_job.side_effect
        def stt_then_pause(job):
            """원래 STT 대역을 부른 뒤 a 였으면 바로 일시중지를 요청한다(b 는 시작하지 않은 채 남는다)."""
            original(job)
            if job['id'] == 'a':
                self.store.request_stop(self.bid)
        self.worker._process_job.side_effect = stt_then_pause
        self.worker.batch(self.bid)
        self.assertEqual(self.store.batch(self.bid)['state'], 'stopped')
        self.assertEqual(self.events, [('a', 'stt')])
        self.store.change_output_stage(self.bid, 'summary')
        self.store.change_output_stage(self.bid, 'summary')  # 같은 값은 요청을 다시 만들지 않는다
        self.assertEqual(self.derived_rows('analysis_requests', 'a', 'pending'), 1)
        self.assertEqual(self.derived_rows('summary_runs', 'a', 'pending'), 1)
        self.worker._process_job.side_effect = original
        self.store.restart(self.bid)
        self.worker.batch(self.bid)
        self.assertEqual(self.events[1:], [('a', 'plan'), ('a', 'titles'), ('a', 'summary')]
                         + [('b', phase) for phase in ALL_STAGES])
        self.assertEqual(self.snapshot()['workflow_completed'], 2)

    def test_lower_scope_after_pause_cancels_only_unstarted_stage(self):
        """요약까지로 시작해 a 제목 단계에서 멈추면 a 요약은 시작 전이다. 목차까지로 줄이면 a·b 모두 요약 없이 끝난다."""
        self.pause_at('a', 'titles')
        self.worker.batch(self.bid)
        self.assertEqual(self.derived_rows('summary_runs', 'a', 'pending'), 1)
        self.store.change_output_stage(self.bid, 'chapters')
        self.assertEqual(self.derived_rows('summary_runs', 'a', 'pending'), 0)
        self.assertEqual(self.derived_rows('summary_runs', 'a', 'cancelled'), 1)
        before = len(self.events)
        self.hook = lambda phase: None
        self.store.restart(self.bid)
        self.worker.batch(self.bid)
        self.assertEqual(self.events[before:], [('b', 'stt'), ('b', 'plan'), ('b', 'titles')])
        snapshot = self.snapshot()
        self.assertEqual((snapshot['state'], snapshot['workflow_completed']), ('completed', 2))
        with self.store.connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM summary_runs WHERE state IN "
                                        "('pending','queued','running','completed')").fetchone()[0], 0)

    def test_lower_scope_is_refused_once_the_stage_has_started_or_finished(self):
        """a 요약이 끝난 뒤(b 제목에서 멈춤)에는 목차까지·자막만으로 줄일 수 없고 아무것도 바뀌지 않는다."""
        self.pause_at('b', 'titles')
        self.worker.batch(self.bid)
        self.assertEqual(self.store.batch(self.bid)['state'], 'stopped')
        for stage in ('chapters', 'subtitles'):
            with self.assertRaises(DomainError) as caught:
                self.store.change_output_stage(self.bid, stage)
            self.assertEqual(caught.exception.status, 409)
        batch = self.store.batch(self.bid)
        self.assertEqual((batch['subtitles_only'], batch['skip_summary'], batch['state']), (0, 0, 'stopped'))
        self.assertEqual(self.derived_rows('summary_runs', 'b', 'pending'), 1)
        self.hook = lambda phase: None
        self.store.restart(self.bid)
        self.worker.batch(self.bid)
        self.assertEqual(self.snapshot()['workflow_completed'], 2)

    def test_lower_scope_is_refused_for_a_stage_paused_midway(self):
        """시작 전 행이라도 진행 기록(체크포인트·진행률)이 있으면 그 단계는 시작한 것으로 보고 줄이기를 거절한다."""
        self.analyses.model.readiness = lambda: dict(available=False, reason='missing')
        self.worker.batch(self.bid)   # a 자막만 끝나고 목차는 모델 대기(pending)
        self.store.request_stop(self.bid)
        self.assertEqual(self.store.batch(self.bid)['state'], 'stopped')
        with self.store.connection() as db:
            db.execute("UPDATE summary_runs SET state='queued',checkpoint='{\"cache\":1}' WHERE job_id='a'")
        with self.assertRaises(DomainError):
            self.store.change_output_stage(self.bid, 'chapters')
        with self.store.connection() as db:
            db.execute("UPDATE summary_runs SET checkpoint='{}' WHERE job_id='a'")
            db.execute("""INSERT INTO analysis_runs(id,job_id,analysis_revision,source_revision,input_hash,pipeline,
                identity,state,progress,created) VALUES ('paused-run','a',1,0,'x','p','{}','queued',0.4,1)""")
        with self.assertRaises(DomainError):
            self.store.change_output_stage(self.bid, 'subtitles')
        self.store.change_output_stage(self.bid, 'chapters')   # 요약은 시작 전이라 줄일 수 있다
        self.assertEqual(self.store.batch(self.bid)['skip_summary'], 1)

    def test_lower_to_subtitles_then_raise_again_reregisters_cancelled_requests(self):
        """모델 대기로 멈춘 a 의 목차·요약 요청을 자막만으로 줄여 취소한 뒤 다시 늘리면 새 요청으로 끝까지 처리된다."""
        self.analyses.model.readiness = lambda: dict(available=False, reason='missing')
        self.worker.batch(self.bid)
        self.store.request_stop(self.bid)
        self.store.change_output_stage(self.bid, 'subtitles')
        self.assertEqual(self.derived_rows('analysis_requests', 'a', 'pending'), 0)
        self.assertEqual(self.derived_rows('analysis_requests', 'a', 'cancelled'), 1)
        self.assertEqual(self.derived_rows('summary_runs', 'a', 'cancelled'), 1)
        self.assertEqual(self.store.batch(self.bid)['state'], 'stopped')   # b 가 멈춰 있어 재시작을 기다린다
        self.store.change_output_stage(self.bid, 'summary')
        self.assertEqual(self.derived_rows('analysis_requests', 'a', 'pending'), 1)
        self.assertEqual(self.derived_rows('summary_runs', 'a', 'pending'), 1)
        self.analyses.model.readiness = lambda: dict(available=True, reason=None)
        self.store.restart(self.bid)
        self.worker.batch(self.bid)
        self.assertEqual([event for event in self.events if event[0] == 'a'],
                         [('a', 'stt'), ('a', 'plan'), ('a', 'titles'), ('a', 'summary')])
        self.assertEqual(self.snapshot()['workflow_completed'], 2)

    def test_lowering_that_leaves_no_work_finishes_the_paused_batch(self):
        """모든 영상의 자막이 끝나고 시작 전 목차·요약만 남은 일시중지 묶음을 자막만으로 줄이면 묶음이 완료된다."""
        self.analyses.model.readiness = lambda: dict(available=False, reason='missing')
        with self.store.connection() as db:
            db.execute("DELETE FROM jobs WHERE id='b'")
        self.worker.batch(self.bid)
        self.store.request_stop(self.bid)
        self.assertEqual(self.store.batch(self.bid)['state'], 'stopped')
        self.store.change_output_stage(self.bid, 'subtitles')
        snapshot = self.snapshot()
        self.assertEqual((snapshot['state'], snapshot['workflow_completed']), ('completed', 1))
        self.assertEqual(snapshot['jobs'][0]['workflow_state'], 'completed')

    def test_failed_stage_does_not_block_lowering(self):
        """a 요약이 실패한 뒤 b 제목에서 멈추면, 실패는 시작한 결과로 보지 않아 목차까지로 줄일 수 있다."""
        def hook(phase):
            """a 요약 단계에서는 실패를 내고, b 제목 단계에서는 일시중지를 요청한다."""
            if self.current == 'a' and phase == 'summary':
                raise DomainError('fixture summary failed')
            if self.current == 'b' and phase == 'titles':
                self.store.request_stop(self.bid)
        self.hook = hook
        self.worker.batch(self.bid)
        self.assertEqual(self.derived_rows('summary_runs', 'a', 'failed'), 1)
        self.store.change_output_stage(self.bid, 'chapters')
        # b 요약(시작 전)만 남아 있었으므로 줄이고 나면 할 일이 없어 묶음이 바로 끝난다.
        self.assertNotIn(('b', 'summary'), self.events)
        snapshot = self.snapshot()
        self.assertEqual(snapshot['state'], 'completed')
        self.assertEqual((snapshot['workflow_completed'], snapshot['workflow_failed']), (2, 0))

    def test_second_batch_started_meanwhile_runs_after_the_first(self):
        """처리 중에 시작한 두 번째 묶음은 기다렸다가(waiting_turn) 앞 묶음의 모든 단계가 끝난 뒤 처리된다.

        유휴 재개는 목록(만든 시각 역순)이 아니라 시작 순서(queued_at)대로 돈다.
        """
        source = Path(self.temp.name) / 'fixture.mp4'
        second = self.store.register([dict(id=job_id, name=job_id + '.mp4', relative_path='폴더/' + job_id + '.mp4',
                                           path=source, digest=job_id * 64, duration=60) for job_id in ('c', 'd')])
        self.store.start(second, 'turbo')
        with self.store.connection() as db:   # 시각 해상도와 무관하게 '나중에 만들고 나중에 시작'을 고정한다
            db.execute('UPDATE batches SET created=1, queued_at=1 WHERE id=?', (self.bid,))
            db.execute('UPDATE batches SET created=2, queued_at=2 WHERE id=?', (second,))
        waiting = self.store.batch(second)
        self.assertTrue(waiting['waiting_turn'])
        self.assertEqual({job['state'] for job in waiting['jobs']}, {'queued'})
        self.assertFalse(self.store.batch(self.bid)['waiting_turn'])
        self.worker._resume_idle_work()
        self.assertEqual(self.events, [(job_id, phase) for job_id in ('a', 'b', 'c', 'd') for phase in ALL_STAGES])
        for batch_id in (self.bid, second):
            value = self.worker.progress_snapshot(self.store.batch(batch_id))
            self.assertEqual((value['state'], value['workflow_completed'], value['waiting_turn']), ('completed', 2, False))

    def later_batch(self, *job_ids):
        """처리 중 묶음(self.bid) 뒤에 시작한 묶음."""
        source = Path(self.temp.name) / 'fixture.mp4'
        batch_id = self.store.register([dict(id=job_id, name=job_id + '.mp4', relative_path=job_id + '.mp4',
                                             path=source, digest=job_id * 64, duration=60) for job_id in job_ids])
        self.store.start(batch_id, 'turbo')
        return batch_id

    def test_batch_queue_items_follow_start_order_not_queue_order(self):
        """일시중지했다 재시작한 묶음(second)의 옛 큐 항목이 먼저 꺼내져도 시작 순서(queued_at)대로 처리한다."""
        second, third = self.later_batch('c'), self.later_batch('e')
        with self.store.connection() as db:   # second 가 third 뒤에 다시 시작한 상태
            for batch_id, at in ((self.bid, 1), (third, 2), (second, 3)):
                db.execute('UPDATE batches SET queued_at=? WHERE id=?', (at, batch_id))
        self.worker._dispatch((JOB_BATCH, second))
        self.assertEqual([job for job, phase in self.events if phase == 'stt'], ['a', 'b', 'e', 'c'])
        self.worker._dispatch((JOB_BATCH, second))   # 남은 옛 항목은 할 일이 없다
        self.assertEqual(sum(phase == 'stt' for _, phase in self.events), 4)

    def test_trashed_waiting_batch_does_not_stop_the_worker(self):
        """차례를 기다리다 일시중지한 뒤 휴지통에 넣은 묶음의 옛 큐 항목이 Worker 를 fault 로 멈추지 않는다.
        예전에는 batch() 가 410 을 내고 복구도 같은 410 으로 실패해, 뒤에 시작한 묶음이 영원히 처리되지 않았다."""
        second = self.later_batch('c')
        self.store.request_stop(second)
        with self.store.connection() as db:
            db.execute('UPDATE batches SET history_deleted_at=1 WHERE id=?', (second,))
        third = self.later_batch('e')
        self.worker.batch(second)
        self.worker._recover_operation((JOB_BATCH, second))
        self.worker._dispatch((JOB_BATCH, second))
        self.assertIsNone(self.worker.fault)
        self.assertEqual([job for job, phase in self.events if phase == 'stt'], ['a', 'b', 'e'])
        self.assertEqual((self.store.batch(third)['state'], self.store.job('c')['state']), ('completed', 'stopped'))

    def failing_first_stt(self, job_id, during=None):
        """job_id 의 첫 STT 는 실패로 끝내고, during 이 있으면 그 영상 STT 중에 during() 을 부른다."""
        original, calls = self.worker._process_job.side_effect, []

        def stt(job):
            """STT 대역. job_id 의 첫 호출은 실패로 저장하고, 다른 영상의 첫 호출 때 during() 을 부른 뒤 원래 STT 를 한다."""
            calls.append(job['id'])
            if job['id'] == job_id and calls.count(job_id) == 1:
                self.store.fail_job(job_id, '합성 실패')
                return
            if during and job['id'] != job_id and calls.count(job['id']) == 1:
                during()
            original(job)
        self.worker._process_job.side_effect = stt
        return calls

    def test_retry_during_the_same_batch_runs_after_its_remaining_videos(self):
        """처리 중인 묶음에서 앞 영상을 재시도하면 남은 영상 뒤에 처리되고 묶음은 completed 로 끝난다.
        예전에는 Worker 가 지나간 자리라 처리되지 않고 묶음이 interrupted 로 끝났다."""
        calls = self.failing_first_stt('a', during=lambda: self.store.retry('a'))
        self.worker.batch(self.bid)
        self.assertEqual(calls, ['a', 'b', 'a'])
        value = self.snapshot()
        self.assertEqual((value['state'], value['workflow_completed']), ('completed', 2))

    def test_retry_of_a_finished_batch_waits_behind_the_running_one(self):
        """끝난 묶음의 실패 영상을 다른 묶음 처리 중에 재시도하면 맨 뒤에 줄을 서고 앞 묶음이 끝난 뒤 처리된다."""
        calls = self.failing_first_stt('a')
        self.worker.batch(self.bid)
        self.assertEqual(self.store.batch(self.bid)['state'], 'partial')
        second = self.later_batch('c')
        with self.store.connection() as db:
            db.execute('UPDATE batches SET queued_at=1 WHERE id=?', (second,))
        self.store.retry('a')
        self.assertTrue(self.store.batch(self.bid)['waiting_turn'])
        self.worker._dispatch((JOB_BATCH, self.bid))
        self.assertEqual(calls, ['a', 'b', 'c', 'a'])
        self.assertEqual((self.store.batch(self.bid)['state'], self.store.batch(second)['state']),
                         ('completed', 'completed'))

    def test_chapter_run_starts_as_boundaries_not_titles(self):
        """목차 작업을 집어 든 직후도 경계 계산이다. 제목 단계로 읽히면 처리 현황이 '내용 요약'으로 튀었다 돌아온다."""
        seen = []
        validated = self.analyses._validated_source

        def spy(request, run):
            """목차 입력 검증(_validated_source)이 불린 순간의 첫 영상 화면 단계를 남기고 원래 함수를 부른다."""
            seen.append(self.snapshot()['jobs'][0]['workflow_phase'])
            return validated(request, run)

        with patch.object(self.analyses, '_validated_source', side_effect=spy):
            self.worker.batch(self.bid)
        self.assertEqual(seen[0], 'chapter_boundaries')

    def test_model_missing_holds_next_video_and_resumes_without_repeating_stt(self):
        """목차 모델이 없으면 a 의 STT 뒤에서 멈추고(chapter_blocked), 모델이 생기면 STT 반복 없이 끝난다."""
        self.analyses.model.readiness = lambda: dict(available=False, reason='fixture missing')
        self.worker.batch(self.bid)
        self.assertEqual(self.events, [('a', 'stt')])
        value = self.snapshot()
        self.assertEqual(value['state'], 'running')
        self.assertEqual(value['jobs'][0]['workflow_phase'], 'chapter_blocked')
        self.assertEqual(value['workflow_completed'], 0)
        self.analyses.model.readiness = lambda: dict(available=True, reason=None)
        self.worker.batch(self.bid)
        self.assertEqual(sum(phase == 'stt' for _, phase in self.events), 2)
        self.assertEqual(self.snapshot()['workflow_completed'], 2)

    def test_config_changed_chapter_request_does_not_hold_the_batch(self):
        """a 의 목차 요청 뒤 설정 지문이 바뀌면(업데이트 뒤 재시작 등) a 는 사용자 재요청을 기다리게 두고 b 로 넘어간다.
        예전에는 a 에서 영원히 기다려 묶음이 '실행 중'에 머물고 다른 시작·재시도도 409 였다."""
        import backend.app.analysis_service as service_module
        original = service_module.fingerprint
        changed = {'on': False}
        self.stub.stop()

        def stt_then_change(job):
            """STT 대역. 자막을 저장한 뒤 a 일 때만 설정 지문이 바뀐 것으로 표시해 a 의 목차 요청을 CONFIG_CHANGED 로 만든다."""
            changed['on'] = False
            self.current = job['id']
            self.events.append((job['id'], 'stt'))
            self.store.complete(job['id'], [dict(start=0, end=20, text='작업 전에 안전 점검을 합니다.'),
                                            dict(start=25, end=50, text='작업 후 도구를 정리합니다.')])
            changed['on'] = job['id'] == 'a'   # a 의 요청이 등록된 뒤 설정이 달라진 상황

        with patch.object(service_module, 'fingerprint', lambda model: original(model) + ('-new' if changed['on'] else '')), \
                patch.object(self.worker, '_process_job', side_effect=stt_then_change):
            self.worker.batch(self.bid)
        self.assertEqual([event for event in self.events if event[1] == 'stt'], [('a', 'stt'), ('b', 'stt')])
        self.assertEqual(self.analyses.status('a').get('blocked_reason'), 'CONFIG_CHANGED')
        self.assertEqual(self.store.batch(self.bid)['state'], 'completed')
        self.assertEqual(self.snapshot()['workflow_completed'], 1)   # b 는 모든 단계를 끝냈다

    def test_pause_during_last_video_titles_resumes_only_remaining_summary(self):
        """b 제목 단계에서 일시정지하면 b 요약 전에 멈추고, 재시작 뒤 b 의 각 단계는 한 번씩만 돈다."""
        def pause(phase):
            """b 제목 단계에서 일시중지를 요청하는 hook."""
            if self.current == 'b' and phase == 'titles':
                self.store.request_stop(self.bid)

        self.hook = pause
        self.worker.batch(self.bid)
        self.assertEqual(self.store.batch(self.bid)['state'], 'stopped')
        self.assertNotIn(('b', 'summary'), self.events)
        self.assertEqual(self.snapshot()['workflow_completed'], 1)
        self.assertTrue(self.store.restart(self.bid))
        self.hook = lambda phase: None
        self.worker.batch(self.bid)
        self.assertEqual(self.events.count(('b', 'stt')), 1)
        self.assertEqual(self.events.count(('b', 'titles')), 1)
        self.assertEqual(self.events.count(('b', 'summary')), 1)
        self.assertEqual(self.snapshot()['workflow_completed'], 2)

    def test_pause_resource_wait_cannot_be_bypassed_by_recovery(self):
        """자원 대기 중 일시정지하면 모델이 생겨도 recover() 가 아무것도 실행하지 않는다."""
        self.analyses.model.readiness = lambda: dict(available=False, reason='missing')
        self.worker.batch(self.bid)
        self.store.request_stop(self.bid)
        self.analyses.model.readiness = lambda: dict(available=True, reason=None)
        self.assertEqual(self.analyses.recover(), [])
        self.assertEqual(self.summaries.recover(), [])
        self.assertEqual(self.store.batch(self.bid)['state'], 'stopped')
        self.store.restart(self.bid)
        self.worker.batch(self.bid)
        self.assertEqual(self.snapshot()['workflow_completed'], 2)

    def test_summary_failure_keeps_subtitles_and_does_not_report_completion(self):
        """a 요약 실패 시 자막·원본·목차는 남고 a 는 summary_failed, b 는 끝까지 간다."""
        self.fail_at('a', 'summary', 'fixture summary failed')
        self.worker.batch(self.bid)
        self.assertEqual(self.snapshot()['workflow_completed'], 1)
        self.assertEqual(self.snapshot()['workflow_failed'], 1)
        self.assertEqual(self.snapshot()['jobs'][0]['workflow_phase'], 'summary_failed')
        self.assertEqual(self.store.job('a')['state'], 'completed')
        self.assertTrue(self.store.result('a')['recognition_original'])
        self.assertTrue(self.analyses.status('a')['available'])
        self.assertEqual(self.events[-1], ('b', 'summary'))

    def test_text_only_save_keeps_completion(self):
        """문구만 고친 저장은 a 의 완료를 유지하고, 시각을 바꾸면 chapter_stale 로 바뀌어 완료 집계에서 빠진다."""
        self.worker.batch(self.bid)
        row = self.store.result('a')['segments'][0]
        self.store.save('a', 0, [dict(id=row['id'], text='작업 전에 안전 점검 결과를 기록합니다.')])
        value = self.snapshot()
        self.assertEqual(value['workflow_completed'], 2)
        self.assertEqual(value['jobs'][0]['workflow_phase'], 'completed')
        rows = self.store.result('a')['segments']
        edits = [dict(id=item['id'], start=item['start'], end=item['end'], text=item['saved_text'],
                      source_ids=[item['id']]) for item in rows]
        edits[0]['end'] = round(rows[0]['start'] + (rows[0]['end'] - rows[0]['start']) / 2, 3)
        self.store.save('a', 1, [], edits)
        value = self.snapshot()
        self.assertEqual(value['workflow_completed'], 1)
        self.assertEqual(value['jobs'][0]['workflow_phase'], 'chapter_stale')

    def test_progress_storage_failure_does_not_invent_completion(self):
        """workflow_status.snapshot 이 실패하면 workflow_completed 는 0, storage_error 는 참이다."""
        self.worker.batch(self.bid)
        with patch('backend.app.workflow_status.snapshot', side_effect=OSError('fixture DB failure')):
            value = self.snapshot()
        self.assertEqual(value['completed'], 2)
        self.assertEqual(value['workflow_completed'], 0)
        self.assertTrue(value['storage_error'])

    def test_title_failure_preserves_boundary_completion_and_continues(self):
        """a 제목 실패는 chapter_titles_failed 로 표시되고 b 는 끝까지 간다."""
        self.fail_at('a', 'titles', 'fixture title failed')
        self.worker.batch(self.bid)
        self.assertEqual(self.snapshot()['jobs'][0]['workflow_phase'], 'chapter_titles_failed')
        self.assertEqual(self.snapshot()['workflow_completed'], 1)

    def test_idle_resume_failure_uses_same_batch_recovery(self):
        """유휴 상태에서 묶음 재개가 실패하면 묶음이 failed 가 되고 Worker 는 fault 가 아니다."""
        self.worker.queue.put(None)
        original = self.worker.queue.get
        first = True

        def get(*args, **kwargs):
            """큐 get 대역. 첫 호출만 queue.Empty 를 내 유휴 재개 경로로 보내고, 그 뒤는 원래 get(종료 신호 None)을 쓴다."""
            nonlocal first
            if first:
                first = False
                raise queue.Empty()  # 첫 대기는 비어 있어 유휴 재개 경로로 간다.
            return original(*args, **kwargs)

        with patch.object(self.worker.queue, 'get', side_effect=get), \
                patch.object(self.worker, 'batch', side_effect=OSError('fixture resume failure')):
            self.worker.run()
        self.assertEqual(self.store.batch(self.bid)['state'], 'failed')
        self.assertFalse(self.worker.fault)

    def test_inline_summary_storage_failure_is_recovered_as_summary_and_batch(self):
        """인라인 요약 저장 실패를 복구하면 a 요약은 failed, 남은 b 는 failed, a 자막은 completed 다."""
        def broken(run_id):
            """Summaries.execute 대역. 요약 행을 running 으로 바꾼 뒤 저장 실패(OSError)를 낸다."""
            with self.store.connection() as db:
                db.execute("UPDATE summary_runs SET state='running' WHERE id=?", (run_id,))
            raise OSError('fixture summary write failure')

        with patch.object(self.summaries, 'execute', side_effect=broken):
            with self.assertRaises(OSError):
                self.worker.batch(self.bid)
        self.worker._recover_safely(('batch', self.bid), OSError())
        self.assertIsNone(self.worker.inline_operation)
        self.assertEqual(self.summaries.status('a')['status'], 'failed')
        self.assertEqual(self.store.job('a')['state'], 'completed')
        self.assertEqual(self.store.job('b')['state'], 'failed')
        self.assertFalse(self.worker.fault)


if __name__ == '__main__':
    unittest.main()
