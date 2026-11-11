"""Store 의 화이트박스 경로 검사: 입력 검증, 상태 기계, 리비전, 렌더 기록.

- 상대 경로·수정 내용 검증, 등록·시작·재시도·중지·재시작·완료의 모든 전이.
- 모델 기록 해석: 현재 모델, 지원을 끝낸 과거 모델('unsupported'), 이력 파일 불일치 409.
- 저장·미리보기, 렌더 재사용·교체, 재시작 복구.
임시 폴더의 실제 SQLite 만 쓴다. 추론·영상 디코딩·사용자 데이터는 쓰지 않는다.
"""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend.app.config import MODEL_REPOS
from backend.app.errors import DomainError, JobStopped
from backend.app.store import Store, safe_relative, normalize_changes, natural_key

TURBO = MODEL_REPOS['turbo']


class StoreBase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'source.mp4'
        self.source.write_bytes(b'synthetic')
        self.store = Store(self.root / 'data/workspace.sqlite3')
        self.metadata = self.root / 'outputs/model_metadata'

    def entry(self, jid, name=None, duration=10):
        return dict(id=jid, name=name or f'{jid}.mp4', relative_path=name or f'{jid}.mp4', path=self.source,
                    digest='a' * 64, duration=duration)

    def batch(self, *ids, start=True, **options):
        bid = self.store.register([self.entry(i) for i in ids])
        if start:
            self.store.start(bid, 'turbo', **options)
        return bid

    def completed(self, jid='job', interval=1, segments=None):
        bid = self.batch(jid, interval_seconds=interval) if interval else self.batch(jid)
        self.assertTrue(self.store.claim_job(jid))
        self.store.complete(jid, segments or [dict(start=0, end=1, text='하나'), dict(start=1, end=2, text='둘')])
        self.store.finish_batch(bid)
        return bid

    def assertDomain(self, status, call, *args, **kwargs):
        with self.assertRaises(DomainError) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.status, status)
        return caught.exception


class ValidationTests(unittest.TestCase):
    def test_safe_relative_conditions(self):
        self.assertEqual(safe_relative('a\\b/c.mp4'), 'a/b/c.mp4')
        for value in ('', 'x' * 501, 'a//b', './a', 'a/..', 'a\x01b', 'C:a', '/a'):
            with self.assertRaises(DomainError, msg=value):
                safe_relative(value)

    def test_normalize_changes_conditions(self):
        rows = [dict(id='a'), dict(id='b')]
        self.assertEqual(normalize_changes(rows, [dict(id='a', text='x\r\ny\rz')]), {'a': 'x\ny\nz'})
        for changes in ([dict(id='a', text='1'), dict(id='a', text='2')], [dict(id='c', text='1')]):
            with self.assertRaisesRegex(DomainError, 'ID'):
                normalize_changes(rows, changes)
        for text in (' ', 'a\n\nb', 'a\x00', 'x' * 10001, 'a\r\n\r\nb'):
            with self.assertRaisesRegex(DomainError, '최대 10,000자'):
                normalize_changes(rows, [dict(id='a', text=text)])

    def test_natural_key(self):
        self.assertLess(natural_key('a2'), natural_key('a10'))
        self.assertLess(natural_key('B'), natural_key('c'))
        self.assertLess(natural_key('①1강'), natural_key('①2강'))   # ①·² 는 글자로 비교(예전에는 ValueError)
        self.assertEqual(natural_key('10²3'), ((0, ''), (1, 10), (0, '²'), (1, 3), (0, '')))


class RegisterAndMetadataTests(StoreBase):
    def test_register_guards(self):
        for kwargs in (dict(batch_id='x', new_batch_id='a' * 32), dict(new_batch_id='XYZ')):
            with self.assertRaises(ValueError):
                self.store.register([], **kwargs)
        bid = self.store.register([self.entry('b', 'b10.mp4')], new_batch_id='c' * 32)
        self.assertEqual(bid, 'c' * 32)
        self.store.register([self.entry('a', 'b2.mp4')], bid)
        self.assertEqual([j['id'] for j in self.store.batch(bid)['jobs']], ['a', 'b'])  # natural order
        self.assertDomain(400, self.store.register, [self.entry('c')], bid, max_files=2)
        self.assertDomain(404, self.store.register, [self.entry('c')], 'missing')
        self.store.start(bid, 'turbo')
        self.assertDomain(409, self.store.register, [self.entry('c')], bid)

    def test_model_metadata_variants(self):
        bid = self.batch('job', interval_seconds=3)
        self.assertEqual(self.store.batch(bid)['segmentation_mode'], 'time')
        with self.store.connection() as db:
            db.execute("UPDATE batches SET model='large-v3'")
            db.execute('UPDATE jobs SET model=?', (TURBO,))
        # 지원을 끝낸 모델의 과거 기록은 'unsupported' 로 보이고 저장된 이름을 그대로 둔다(R-02).
        batch = self.store.batch(bid)
        self.assertEqual((batch['model'], batch['model_repo']), ('unsupported', 'large-v3'))
        job = self.store.job('job')
        self.assertEqual((job['model'], job['model_repo']), ('turbo', TURBO))
        with self.store.connection() as db:
            db.execute("UPDATE jobs SET model='someone/else'")
        job = self.store.job('job')
        self.assertEqual((job['model'], job['model_repo']), ('unsupported', 'someone/else'))
        # 이력 파일의 저장소가 DB 와 다르면 다른 모델로 바꿔 끼우지 않고 409 다.
        self.metadata.mkdir(parents=True, exist_ok=True)
        (self.metadata / 'job.json').write_text(json.dumps({'model_repo': TURBO}), encoding='utf-8')
        self.assertDomain(409, self.store.job, 'job')

    def test_model_metadata_file_checks(self):
        self.batch('job', interval_seconds=3)
        with self.store.connection() as db:
            db.execute('UPDATE jobs SET model=?', (TURBO,))
        self.metadata.mkdir(parents=True)
        target = self.metadata / 'job.json'
        target.write_text(json.dumps({'model_repo': TURBO, 'model_revision': 'r9'}), encoding='utf-8')
        self.assertEqual(self.store.job('job')['model_revision'], 'r9')
        for content in (json.dumps({'model_repo': 'other'}), 'not json', '[]', '{}'):
            target.write_text(content, encoding='utf-8')
            self.assertDomain(409, self.store.job, 'job')

    def test_damaged_batch_metadata_does_not_hide_other_batches(self):
        """정전 등으로 한 묶음의 모델 이력 파일이 비면 그 묶음만 열 때 409 이고, 목록은 모든 묶음을 보여 준다.
        예전에는 목록 전체가 409 라 지난 작업을 하나도 열 수 없었고 Worker 의 유휴 재개도 멈췄다."""
        damaged = self.batch('a')
        self.store.request_stop(damaged)   # 한 번에 한 묶음만 실행할 수 있다
        healthy = self.batch('b')
        self.metadata.mkdir(parents=True, exist_ok=True)
        (self.metadata / (damaged + '.json')).write_text('', encoding='utf-8')   # 정전으로 빈 파일
        listed = {batch['id']: batch for batch in self.store.batches()}
        self.assertEqual(set(listed), {damaged, healthy})
        self.assertEqual(listed[damaged]['model'], 'turbo')
        self.assertIsNone(listed[damaged]['model_revision'])
        self.assertDomain(409, self.store.batch, damaged)
        self.assertEqual(self.store.batch(healthy)['id'], healthy)

    def test_lookups_missing(self):
        self.assertDomain(404, self.store.job, 'missing')
        self.assertDomain(404, self.store.result, 'missing')
        self.assertDomain(404, self.store.download_name, 'missing', 'srt')
        self.assertDomain(404, self.store.render, 'missing')
        self.assertDomain(404, self.store.batch, 'missing')
        self.assertDomain(404, self.store.preview, 'missing', 0, [])
        self.assertEqual(self.store.segments('missing'), [])
        self.assertEqual(self.store.batches(), [])


class StartRetryStopTests(StoreBase):
    def test_subtitles_only_is_saved_with_the_batch(self):
        self.assertEqual(self.store.batch(self.batch('a', start=False))['subtitles_only'], 0)
        bid = self.batch('b', subtitles_only=True)
        self.assertEqual(self.store.batch(bid)['subtitles_only'], 1)

    def test_skip_summary_is_saved_with_the_batch(self):
        self.assertEqual(self.store.batch(self.batch('a', start=False))['skip_summary'], 0)
        bid = self.batch('b', skip_summary=True)
        self.assertEqual(self.store.batch(bid)['skip_summary'], 1)
        self.assertEqual(self.store.batch(bid)['subtitles_only'], 0)

    def test_output_stage_change_only_for_paused_batches(self):
        """생성 범위는 일시중지된(stopped) 묶음에서만 바꾼다. 다른 상태·휴지통·없는 묶음은 거절하고 값이 그대로다."""
        draft = self.batch('a', start=False)
        self.assertDomain(409, self.store.change_output_stage, draft, 'subtitles')
        running = self.batch('b')
        self.assertDomain(409, self.store.change_output_stage, running, 'subtitles')
        self.assertEqual(self.store.batch(running)['subtitles_only'], 0)
        self.assertDomain(404, self.store.change_output_stage, 'missing', 'chapters')
        self.store.request_stop(running)
        self.assertEqual(self.store.batch(running)['state'], 'stopped')
        with self.store.connection() as db:
            db.execute('UPDATE batches SET history_deleted_at=1 WHERE id=?', (running,))
        self.assertDomain(410, self.store.change_output_stage, running, 'subtitles')
        with self.store.connection() as db:
            db.execute('UPDATE batches SET history_deleted_at=NULL WHERE id=?', (running,))
        for state in ('stop_requested', 'completed', 'partial', 'failed', 'interrupted', 'resetting', 'reset_failed'):
            with self.store.connection() as db:
                db.execute('UPDATE batches SET state=? WHERE id=?', (state, running))
            self.assertDomain(409, self.store.change_output_stage, running, 'subtitles')
        with self.store.connection() as db:
            db.execute("UPDATE batches SET state='stopped' WHERE id=?", (running,))
        with self.assertRaises(ValueError):
            self.store.change_output_stage(running, 'everything')

    def test_output_stage_change_on_paused_batch_without_text_services(self):
        """목차·요약 서비스가 없으면 표시만 바뀐다. 같은 값은 아무것도 바꾸지 않는다. 멈춘 영상이 있으면 계속 stopped 다."""
        bid = self.batch('a', 'b')
        self.store.request_stop(bid)
        for stage, flags in (('chapters', (0, 1)), ('chapters', (0, 1)), ('subtitles', (1, 0)), ('summary', (0, 0))):
            self.store.change_output_stage(bid, stage)
            batch = self.store.batch(bid)
            self.assertEqual((batch['subtitles_only'], batch['skip_summary']), flags, stage)
            self.assertEqual(batch['state'], 'stopped')

    def test_start_guards(self):
        draft = self.batch('a', start=False)
        self.assertDomain(400, self.store.start, draft, 'turbo', 2, segmentation_mode='auto')
        self.assertDomain(400, self.store.start, draft, 'turbo', model_identity={'model_repo': 'other'})
        self.assertDomain(400, self.store.start, draft, 'qwen3-asr', model_identity={'model_repo': TURBO})
        empty = self.store.register([])
        self.assertDomain(400, self.store.start, empty, 'turbo')
        self.store.start(draft, 'turbo', model_identity={'model_repo': TURBO, 'model_revision': 'r'})
        self.assertTrue((self.metadata / f'{draft}.json').is_file() and (self.metadata / 'a.json').is_file())
        self.assertEqual(self.store.batch(draft)['model'], 'turbo')
        other = self.batch('b', start=False)
        self.store.start(other, 'turbo')                             # another batch running: queues behind it
        self.assertEqual(self.store.batch(other)['state'], 'running')
        self.store.request_stop(draft)
        self.assertDomain(409, self.store.start, draft, 'turbo')    # not draft
        self.assertDomain(404, self.store.start, 'missing', 'turbo')

    def test_started_batches_wait_in_start_order(self):
        """처리 중 묶음이 있어도 시작되고, 시작 순서(queued_at)로 뒤 묶음만 '대기 중'(waiting_turn)이다."""
        first, second = self.batch('a'), self.batch('b')
        with self.store.connection() as db:   # 같은 시각 해상도에 걸리지 않게 순서를 못 박는다
            db.execute('UPDATE batches SET queued_at=? WHERE id=?', (1, first))
            db.execute('UPDATE batches SET queued_at=? WHERE id=?', (2, second))
        def waiting():
            return {item['id']: item['waiting_turn'] for item in self.store.batches()}
        self.assertEqual(waiting(), {first: False, second: True})
        self.assertEqual((self.store.batch(first)['waiting_turn'], self.store.batch(second)['waiting_turn']),
                         (False, True))
        from backend.app.history import History
        self.assertEqual({item['id']: item['waiting_turn'] for item in History(self.store).items()['items']},
                         {first: False, second: True})
        # 뒤 묶음 영상을 처리하는 중이면(앞 묶음이 목차 모델 대기 등) 대기가 아니다
        self.assertTrue(self.store.claim_job('b'))
        self.assertFalse(self.store.batch(second)['waiting_turn'])
        self.store.fail_job('b', 'x')
        self.store.finish_batch(second)
        # 앞 묶음이 끝나면 대기도 없다
        self.store.request_stop(first)
        self.assertEqual(waiting(), {first: False, second: False})

    def test_recover_keeps_a_waiting_batch_restartable(self):
        """서버가 비정상 종료되면 차례를 기다리던 묶음은 실패가 아니라 일시중지로 남아 재시작할 수 있다."""
        first, second = self.batch('a'), self.batch('b')
        self.assertTrue(self.store.claim_job('a'))
        self.store.recover()
        self.assertEqual((self.store.batch(first)['state'], self.store.job('a')['state']), ('interrupted', 'failed'))
        self.assertEqual((self.store.batch(second)['state'], self.store.job('b')['state']), ('stopped', 'stopped'))
        self.assertTrue(self.store.restart(second))

    def test_retry_queues_behind_other_batches(self):
        """다른 묶음이 처리 중이어도 재시도를 받는다(사용자 지시). 끝난 묶음은 맨 뒤에 줄을 서고,
        처리 중인 같은 묶음의 영상은 자리를 바꾸지 않은 채 queued 로 돌아간다."""
        done, other = self.batch('a'), self.batch('b')
        self.store.claim_job('a')
        self.store.fail_job('a', 'boom')
        self.store.finish_batch(done)
        self.assertTrue(self.store.claim_job('b'))
        with self.store.connection() as db:
            db.execute('UPDATE batches SET queued_at=1 WHERE id=?', (other,))
        self.store.retry('a')
        value = self.store.batch(done)
        self.assertEqual((value['state'], value['waiting_turn'], self.store.job('a')['state']),
                         ('running', True, 'queued'))
        self.assertGreater(value['queued_at'], 1)
        # 처리 중인 같은 묶음: 순서(queued_at)는 그대로다
        same = self.batch('c', 'd')
        self.store.claim_job('c')
        self.store.fail_job('c', 'boom')
        with self.store.connection() as db:
            db.execute('UPDATE batches SET queued_at=5 WHERE id=?', (same,))
        self.store.retry('c')
        self.assertEqual((self.store.batch(same)['queued_at'], self.store.job('c')['state']), (5, 'queued'))

    def test_finish_batch_keeps_a_batch_with_a_retried_video(self):
        """Worker 가 영상을 끝까지 돈 뒤 재시도로 되돌린 영상이 있으면 묶음을 닫지 않는다(interrupted 방지)."""
        bid = self.batch('a', 'b')
        self.store.claim_job('a')
        self.store.fail_job('a', 'boom')
        self.store.claim_job('b')
        self.store.complete('b', [dict(start=0, end=1, text='자막')])
        self.store.retry('a')
        self.assertFalse(self.store.finish_batch(bid, keep_queued=True))
        self.assertEqual(self.store.batch(bid)['state'], 'running')
        self.store.claim_job('a')
        self.store.complete('a', [dict(start=0, end=1, text='자막')])
        self.assertTrue(self.store.finish_batch(bid, keep_queued=True))
        self.assertEqual(self.store.batch(bid)['state'], 'completed')

    def test_update_job_rejects_unknown_fields(self):
        with self.assertRaises(ValueError):
            self.store.update_job('x', revision=3)

    def test_retry_guards(self):
        bid = self.batch('a', 'b')
        self.store.claim_job('a')
        self.store.fail_job('a', 'boom')
        self.store.claim_job('b')
        self.store.request_stop(bid)
        self.assertDomain(409, self.store.retry, 'a')                # pause still settling
        with self.store.connection() as db:   # 일시중지 요청을 무른 상태로 되돌린다(b 는 아직 처리 중)
            db.execute("UPDATE jobs SET state='processing' WHERE id='b'")
            db.execute("UPDATE batches SET state='running' WHERE id=?", (bid,))
        self.store.complete('b', [dict(start=0, end=1, text='자막')])
        self.store.finish_batch(bid)
        self.assertEqual(self.store.batch(bid)['state'], 'partial')
        self.assertDomain(409, self.store.retry, 'b')                # not failed
        with self.store.connection() as db:
            db.execute("INSERT INTO inference_checkpoints VALUES ('a','{}','d')")
        self.store.retry('a', discard_checkpoint=True)
        with self.store.connection() as db:
            self.assertIsNone(db.execute('SELECT 1 FROM inference_checkpoints').fetchone())
        self.assertEqual((self.store.job('a')['state'], self.store.batch(bid)['state']), ('queued', 'running'))
        self.store.claim_job('a')
        self.store.fail_job('a', 'boom')
        self.store.finish_batch(bid)
        with self.store.connection() as db:
            db.execute("INSERT INTO recognition_originals VALUES ('a','[]')")
        self.assertDomain(409, self.store.retry, 'a')                # preserved original
        reset = self.batch('c')
        self.store.claim_job('c')
        self.store.fail_job('c', 'boom')
        self.store.finish_batch(reset)
        with self.store.connection() as db:
            db.execute("UPDATE batches SET state='reset_failed' WHERE id=?", (reset,))
        self.assertDomain(409, self.store.retry, 'c')                # reset in progress/failed
        self.assertEqual(self.store.batch(reset)['state'], 'reset_failed')

    def test_request_stop_paths(self):
        self.assertDomain(404, self.store.request_stop, 'missing')
        draft = self.batch('d', start=False)
        self.assertDomain(409, self.store.request_stop, draft)
        for outcomes, expected in ((('completed',), 'completed'), (('failed',), 'failed'),
                                   (('completed', 'failed'), 'partial')):
            ids = [f'{expected}{i}' for i in range(len(outcomes))]
            bid = self.batch(*ids)
            for jid, outcome in zip(ids, outcomes):
                self.store.update_job(jid, state=outcome)
            self.assertTrue(self.store.request_stop(bid))
            self.assertEqual(self.store.batch(bid)['state'], expected)
            self.assertFalse(self.store.request_stop(bid))           # already terminal
            with self.store.connection() as db:
                db.execute("UPDATE batches SET state='completed' WHERE id=?", (bid,))

    def test_request_stop_waits_for_running_derived_stage(self):
        bid = self.batch('a')
        self.store.update_job('a', state='completed')
        with self.store.connection() as db:
            db.execute('CREATE TABLE summary_runs (job_id TEXT, state TEXT)')
            db.execute("INSERT INTO summary_runs VALUES ('a','running')")
        self.store.request_stop(bid)
        self.assertEqual(self.store.batch(bid)['state'], 'stop_requested')
        with self.store.connection() as db:
            db.execute("UPDATE summary_runs SET state='queued'")
            db.execute("UPDATE batches SET state='running'")
        self.store.request_stop(bid)
        self.assertEqual(self.store.batch(bid)['state'], 'stopped')
        # finish_batch keeps a paused batch with unstarted derived stages stopped.
        self.store.finish_batch(bid)
        self.assertEqual(self.store.batch(bid)['state'], 'stopped')
        # Restart is allowed for derived work alone.
        self.assertTrue(self.store.restart(bid))
        self.assertEqual(self.store.batch(bid)['state'], 'running')
        self.assertFalse(self.store.restart(bid))


class RestartTests(StoreBase):
    def stopped(self, *ids):
        bid = self.batch(*ids)
        self.store.request_stop(bid)
        return bid

    def test_restart_guards(self):
        self.assertDomain(404, self.store.restart, 'missing')
        draft = self.batch('d', start=False)
        self.assertDomain(409, self.store.restart, draft)
        bid = self.stopped('a')
        other = self.batch('b')
        self.assertTrue(self.store.restart(bid))                     # another batch running: queues behind it
        self.store.request_stop(bid)
        self.store.request_stop(other)
        with self.store.connection() as db:
            db.execute("UPDATE batches SET state='completed' WHERE id=?", (other,))
            db.execute("UPDATE jobs SET state='completed' WHERE batch_id=?", (bid,))
        self.assertDomain(409, self.store.restart, bid)              # nothing stopped
        with self.store.connection() as db:
            db.execute("UPDATE jobs SET state='stopped' WHERE batch_id=?", (bid,))
        self.assertDomain(409, self.store.restart, bid, ('other',))  # foreign checkpoint target
        with self.store.connection() as db:
            db.execute("INSERT INTO recognition_originals VALUES ('a','[]')")
        self.assertDomain(409, self.store.restart, bid)              # existing original
        with self.store.connection() as db:
            db.execute("UPDATE jobs SET path=? WHERE id='a'", (str(self.root / 'gone.mp4'),))
        self.assertDomain(409, self.store.restart, bid)              # source missing

    def test_restart_discards_named_checkpoint(self):
        bid = self.stopped('a')
        with self.store.connection() as db:
            db.execute("INSERT INTO inference_checkpoints VALUES ('a','{}','d')")
        self.assertTrue(self.store.restart(bid, ('a',)))
        with self.store.connection() as db:
            self.assertIsNone(db.execute('SELECT 1 FROM inference_checkpoints').fetchone())


class CompleteTests(StoreBase):
    def test_stop_before_and_during_completion(self):
        bid = self.batch('a')
        self.store.claim_job('a')
        self.store.request_stop(bid)
        with self.assertRaises(JobStopped):
            self.store.complete('a', [dict(start=0, end=1, text='자막')])
        bid = self.batch('b', start=False)
        with self.store.connection() as db:
            db.execute("UPDATE batches SET state='completed' WHERE state='stop_requested'")
        self.store.start(bid, 'turbo')
        self.store.claim_job('b')
        from backend.app import subtitle_results
        real = subtitle_results.prepare_generated_segments
        def racing(*args, **kwargs):
            self.store.update_job('b', state='stop_requested')
            return real(*args, **kwargs)
        with patch('backend.app.store.prepare_generated_segments', side_effect=racing):
            with self.assertRaises(JobStopped):
                self.store.complete('b', [dict(start=0, end=1, text='자막')])
        self.assertEqual(self.store.segments('b'), [])

    def test_original_is_never_overwritten(self):
        self.completed()
        self.assertDomain(409, self.store.complete, 'job', [dict(start=0, end=1, text='새')])

    def test_leftover_audit_from_failed_save_is_replaced(self):
        """저장 트랜잭션이 실패해 롤백되면 분할 기록 파일만 남는다. 다시 저장할 때 그 기록을 덮어쓰고 자동 분할을 쓴다.
        예전에는 '이미 있는 기록은 덮어쓰지 않는다' 규칙 때문에 그 영상은 다시 해도 계속 원구간(auto-original)이었다."""
        bid = self.store.register([self.entry('a', duration=60)])
        self.store.start(bid, 'turbo')
        self.store.claim_job('a')
        text = '오늘은 자막 분할 검사를 합니다 그리고 다음 문장으로 넘어갑니다 여기서 조금 더 길게 이야기를 이어 가겠습니다 마지막 문장입니다'
        words = [dict(start=i * .4, end=i * .4 + .35, word=' ' + word) for i, word in enumerate(text.split())]
        segments = [dict(start=0, end=20, text=text, words=words)]

        def fail_once():
            self.store.analysis_registration = None
            raise OSError('synthetic disk full at commit')

        self.store.analysis_registration = fail_once
        with self.assertRaises(OSError):
            self.store.complete('a', segments)
        target = self.root / 'outputs/segmentation_metadata/a.json'
        self.assertTrue(target.exists())
        self.assertEqual(self.store.segments('a'), [])
        self.store.complete('a', segments)
        job = self.store.job('a')
        self.assertEqual(job['segmentation_timing'], 'auto-reflow')
        self.assertNotIn('원구간을 유지', job['segmentation_note'] or '')
        self.assertGreater(len(self.store.segments('a')), 1)
        self.assertNotEqual(self.store.result('a')['segmentation_report'].get('status'), 'unavailable')

    def test_audit_rename_failure_cleans_partial_even_if_unlink_fails(self):
        self.batch('a')
        self.store.claim_job('a')
        with patch.object(Path, 'replace', side_effect=OSError('locked')), \
             patch.object(Path, 'unlink', side_effect=OSError('locked')):
            self.store.complete('a', [dict(start=0, end=1, text='하나')])
        self.assertEqual(self.store.job('a')['segmentation_timing'], 'auto-original')

    def test_auto_audit_report_validation(self):
        self.batch('a')
        self.store.claim_job('a')
        self.store.complete('a', [dict(start=0, end=1, text='하나'), dict(start=1, end=2, text='둘')])
        result = self.store.result('a')
        self.assertEqual(result['segmentation_report']['scope'], 'initial_generation')
        self.assertIn('needs_review', result['segmentation_quality'])
        audit = self.root / 'outputs/segmentation_metadata/a.json'
        for content in ('[]', json.dumps({'version': 3}), 'bad'):
            audit.write_text(content, encoding='utf-8')
            self.assertEqual(self.store.result('a')['segmentation_report']['status'], 'unavailable')

    def test_time_mode_and_legacy_rows_without_recognition_original(self):
        self.completed(interval=1)
        result = self.store.result('job')
        self.assertNotIn('segmentation_report', result)
        with self.store.connection() as db:
            db.execute('DROP TRIGGER recognition_no_delete')
            db.execute('DELETE FROM recognition_originals')
        self.assertEqual([r['text'] for r in self.store.result('job')['recognition_original']], ['하나', '둘'])

    def test_registration_hooks(self):
        calls = []
        self.store.analysis_registration = lambda: 'analysis-config'
        self.store.summary_registration = lambda: 'summary-config'
        with patch('backend.app.analysis_requests.register_source', side_effect=lambda *a: calls.append(a[2])), \
             patch('backend.app.summary_service.register', side_effect=lambda *a: calls.append(a[2])):
            self.completed()
        self.assertEqual(calls, ['analysis-config', 'summary-config'])


class SaveAndPreviewTests(StoreBase):
    def setUp(self):
        super().setUp()
        self.completed()
        self.rows = self.store.segments('job')

    def structure(self, text_a='하나', text_b='둘'):
        return [dict(id=self.rows[0]['id'], start=0, end=1, text=text_a, source_ids=[self.rows[0]['id']]),
                dict(id=self.rows[1]['id'], start=1, end=2, text=text_b, source_ids=[self.rows[1]['id']])]

    def test_save_guards(self):
        self.assertDomain(404, self.store.save, 'missing', 0, [])
        self.assertDomain(409, self.store.save, 'job', 5, [])
        self.assertDomain(400, self.store.save, 'job', 0, [dict(id=self.rows[0]['id'], text='x')], self.structure())
        with self.store.connection() as db:
            db.execute("UPDATE batches SET state='resetting'")
        self.assertDomain(409, self.store.save, 'job', 0, [])
        with self.store.connection() as db:
            db.execute("UPDATE batches SET state='completed'")
            db.execute("UPDATE jobs SET state='failed'")
        self.assertDomain(409, self.store.save, 'job', 0, [])

    def test_text_then_structure_then_text_on_structure(self):
        first = self.store.save('job', 0, [dict(id=self.rows[0]['id'], text='수정')])
        self.assertEqual(first['segments'][0]['saved_text'], '수정')
        self.assertFalse(first['structure_edited'])
        second = self.store.save('job', 1, [], self.structure(text_b='구조'))
        self.assertTrue(second['structure_edited'])
        third = self.store.save('job', 2, [dict(id=self.rows[0]['id'], text='다시')])
        self.assertEqual([s['saved_text'] for s in third['segments']], ['다시', '구조'])
        self.assertEqual(third['job']['revision'], 3)

    def test_preview_paths(self):
        changed = self.store.preview('job', 0, [dict(id=self.rows[1]['id'], text='미리')])
        self.assertEqual([r['saved_text'] for r in changed], ['하나', '미리'])
        self.assertEqual(self.store.segments('job')[1]['saved_text'], '둘')  # never persisted
        self.assertEqual(len(self.store.preview('job', 0, [], self.structure())), 2)
        self.assertDomain(400, self.store.preview, 'job', 0, [dict(id=self.rows[0]['id'], text='x')], self.structure())
        self.assertDomain(409, self.store.preview, 'job', 4, [])
        with self.store.connection() as db:
            db.execute("UPDATE jobs SET state='failed'")
        self.assertDomain(409, self.store.preview, 'job', 0, [])


class RenderStoreTests(StoreBase):
    def setUp(self):
        super().setUp()
        self.bid = self.completed()

    def test_render_guards(self):
        self.assertDomain(409, self.store.create_render, 'job', 3)
        with self.store.connection() as db:
            db.execute("UPDATE batches SET state='reset_failed'")
        self.assertDomain(409, self.store.create_render, 'job', 0)

    def test_render_reuse_and_replacement(self):
        render, srt = self.store.create_render('job', 0)
        self.assertIsNotNone(srt)
        self.assertEqual(self.store.create_render('job', 0), (render, None))  # queued: reuse
        output = self.root / 'out.mp4'
        output.write_bytes(b'mp4')
        self.store.update_render(render['id'], 'completed', path=output)
        reused, srt = self.store.create_render('job', 0)
        self.assertEqual((reused['id'], srt), (render['id'], None))
        output.unlink()
        fresh, srt = self.store.create_render('job', 0)
        self.assertNotEqual(fresh['id'], render['id'])
        self.assertEqual(self.store.render(render['id'])['state'], 'failed')
        self.store.update_render(fresh['id'], 'completed', path=None)  # completed without a path
        third, srt = self.store.create_render('job', 0)
        self.assertIsNotNone(srt)
        output.write_bytes(b'mp4')
        self.store.update_render(third['id'], 'completed', path=output)
        with patch.object(Path, 'stat', side_effect=PermissionError('denied')):
            again, srt = self.store.create_render('job', 0)
        self.assertIsNotNone(srt)  # unreadable output is regenerated, not served
        self.assertEqual(self.store.render(third['id'])['state'], 'failed')


class RecoverTests(StoreBase):
    def test_restart_recovery_state_machine(self):
        self.completed('e')
        render, _ = self.store.create_render('e', 0)
        checkpointed = self.batch('a', 'b')                      # processing with checkpoint -> stopped
        self.store.claim_job('a')
        with self.store.connection() as db:
            db.execute("INSERT INTO inference_checkpoints VALUES ('a','{}','d')")
        with self.store.connection() as db:
            db.execute("UPDATE batches SET state='completed' WHERE id=?", (checkpointed,))
        plain = self.batch('c', 'd')                             # processing without checkpoint -> failed
        self.store.claim_job('c')
        with self.store.connection() as db:
            db.execute("UPDATE batches SET state='running' WHERE id=?", (checkpointed,))
        self.store.recover()
        states = {j['id']: j['state'] for b in (checkpointed, plain) for j in self.store.batch(b)['jobs']}
        self.assertEqual(states, {'a': 'stopped', 'b': 'stopped', 'c': 'failed', 'd': 'failed'})
        self.assertEqual((self.store.batch(checkpointed)['state'], self.store.batch(plain)['state']),
                         ('stopped', 'interrupted'))
        self.assertEqual(self.store.render(render['id'])['state'], 'failed')

    def test_stop_requested_recovery(self):
        bid = self.batch('a')
        self.store.claim_job('a')
        self.store.request_stop(bid)
        self.store.recover()
        self.assertEqual((self.store.job('a')['state'], self.store.batch(bid)['state']), ('stopped', 'stopped'))

    def test_relocate_media_after_workspace_move(self):
        """작업 폴더를 옮긴 DB: 정해진 새 위치에 파일이 있는 영상·렌더 경로만 고친다."""
        uploads, outputs = self.root / 'uploads', self.root / 'outputs'
        old = self.root / 'old-workspace'
        bid = self.batch('a', 'b', 'c', start=False)
        paths = dict(a=old / 'uploads' / bid / 'a' / 'a.mp4',   # 묶음 업로드
                     b=old / 'uploads' / 'b.mp4',               # 옛 평면 업로드 → 더 옮기지 않는다
                     c=old / 'uploads' / bid / 'c' / 'c.mp4')   # 새 위치에도 없음 → 그대로
        with self.store.connection() as db:
            for jid, path in paths.items():
                db.execute('UPDATE jobs SET path=? WHERE id=?', (str(path), jid))
        (uploads / bid / 'a').mkdir(parents=True)
        (uploads / bid / 'a' / 'a.mp4').write_bytes(b'a')
        (uploads / 'b.mp4').write_bytes(b'b')
        self.completed('e')
        render, _ = self.store.create_render('e', 0)
        self.store.update_render(render['id'], 'completed', path=old / 'outputs' / render['id'] / 'subtitled.mp4')
        (outputs / render['id']).mkdir(parents=True)
        (outputs / render['id'] / 'subtitled.mp4').write_bytes(b'mp4')
        with patch('backend.app.store.is_link', return_value=True):
            self.assertEqual(self.store.relocate_media(uploads, outputs), 0)   # 링크는 연결하지 않는다
        self.assertEqual(self.store.relocate_media(uploads, outputs), 2)
        self.assertEqual(self.store.job('a')['path'], str((uploads / bid / 'a' / 'a.mp4').absolute()))
        self.assertEqual(self.store.job('b')['path'], str(paths['b']))
        self.assertEqual(self.store.job('c')['path'], str(paths['c']))
        self.assertEqual(self.store.job('e')['path'], str(self.source))         # 있는 파일은 그대로
        self.assertEqual(self.store.render(render['id'])['path'],
                         str((outputs / render['id'] / 'subtitled.mp4').absolute()))
        self.assertEqual(self.store.relocate_media(uploads, outputs), 0)       # 다시 불러도 안전

    def test_schema_reopen_is_idempotent(self):
        self.completed()
        again = Store(self.store.path)
        self.assertEqual(again.result('job')['job']['revision'], 0)


if __name__ == '__main__':
    unittest.main()
