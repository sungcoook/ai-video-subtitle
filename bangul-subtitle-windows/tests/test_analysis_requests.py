"""
test_analysis_requests.py - 목차 요청(analysis_requests)의 충돌 구간(crash window)·revision·재시작 계약.

무엇을 고정하나:
  1. STT 완료 커밋 안에 이미 목차 요청(pending)이 들어 있다. 메모리 큐에 넣기 전에 앱이 죽어도 요청은 남는다.
  2. 요청을 실행 행(analysis_runs)으로 바꾼 뒤 죽거나 같은 알림이 여러 번 와도 모델은 한 번만 돈다.
  3. 모델이 없으면 요청을 pending 으로 두고(blocked_reason=MODEL_MISSING) 자막 상태는 건드리지 않는다.
  4. 사용자가 취소한 요청은 재시작해도 되살아나지 않는다. 서버 종료로 끊긴 실행은 queued 로 돌아가 이어 한다.
  5. revision 0 요청은 사용자가 문구를 저장해도 끝까지 돌고, 결과는 revision 0 으로 완료되어 현재 결과(current)로 남으며
     저장한 자막도 잃지 않는다. 다른 revision 의 실행이 진행 중일 때 새 요청은 ACTIVE_SOURCE_CONFLICT 로 거부한다.
     일시중지로 끊긴 실행도 서버 종료처럼 queued 로 돌아가고, 일시중지(stopped) 묶음에서는 시작하지 않는다.
  6. 설정 지문이 바뀌면 사용자가 다시 요청할 때까지 막고(CONFIG_CHANGED), 초기화 중인 묶음은 실행하지 않는다.
왜: 목차는 STT 뒤에 자동으로 이어지므로, 앱이 어느 순간 꺼져도 요청이 사라지거나 두 번 돌면 안 된다.

가짜 객체:
  TextModel - test_analysis_topics.Model 에 identity·readiness(available 토글)를 더한 텍스트 모델.
  Worker    - Analyses 가 실행 행 id 를 넘기는 Worker 대역. submit_analysis 로 받은 id 를 ids 에 쌓기만 한다.

다른 테스트가 import 하는 이름이라 바꾸면 안 된다: TextModel, Worker (test_analysis_default, test_analysis_execution)
실제 Store(임시 폴더 SQLite)와 Analyses 를 쓰고, 앱(create_app)·실제 Worker 스레드는 띄우지 않는다.
실행(bangul-subtitle-windows 에서 .venv 의 Python 으로):
  python -B -m unittest discover -s tests -p "test_analysis_requests.py"   또는 전체 검사 scripts/test.ps1
"""
# 표준 라이브러리: json - 저장된 결과 읽기, tempfile - 테스트마다 새 DB, threading - Worker 대역의 stop_event,
# SimpleNamespace - Analyses 가 읽는 settings(cpu_threads) 대역
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest

from backend.app.analysis_service import Analyses   # 검사 대상: 목차 요청·실행·복구 관리
from backend.app.errors import DomainError
from backend.app.store import Store   # 실제 SQLite 저장소(요청 행은 STT 완료 커밋에서 생긴다)
from test_analysis_topics import Model   # 공용 가짜 목차 모델(PLAN·LABEL 응답)


class TextModel(Model):
    """목차 텍스트 모델 대역. available 을 False 로 두면 '모델 파일 없음'을 흉내 낸다."""

    identity = {'model': 'synthetic', 'revision': '1'}

    def __init__(self, settings):
        # Analyses 가 model_factory(settings) 로 부른다. settings 는 쓰지 않는다.
        super().__init__()
        self.available = True

    def readiness(self):
        # Analyses.recover·request 가 묻는다. 준비 안 됨이면 요청을 pending(MODEL_MISSING) 으로 둔다.
        reason = None if self.available else 'fixture unavailable'
        return dict(available=self.available, reason=reason)

    def close(self):
        pass


class Worker:
    """Worker 대역. 실행 행 id 를 받아 쌓기만 하고 실제로 실행하지 않는다."""

    def __init__(self):
        self.ids = []
        self.stop_event = threading.Event()

    def ensure_available(self):
        # 실제 Worker 는 멈추는 중이면 503 을 낸다. 대역은 항상 받는다.
        pass

    def submit_analysis(self, run_id):
        # 실행하지 않고 id 만 쌓는다. 테스트가 manager.execute(run_id) 로 직접 실행한다.
        self.ids.append(run_id)


class RequestTests(unittest.TestCase):
    """목차 요청 행·실행 행이 재시작·중복 알림·취소·일시중지·설정 변경에서 한 번만, 올바른 상태로 도는지 본다."""

    def setUp(self):
        # 자막 두 줄로 완료된 영상 'a'. Store.complete 커밋이 analysis_requests 에 pending 행을 함께 남긴다.
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name) / 'workspace.sqlite3')
        self.new_manager()
        self.batch_id = self.store.register([dict(
            id='a', name='합성.mp4', relative_path='합성.mp4',
            path=Path(self.temp.name) / 'not-read.mp4', digest='a' * 64, duration=30)])
        self.store.start(self.batch_id, 'turbo')
        self.store.complete('a', [
            dict(start=0, end=10, text='점검한다.'),
            dict(start=15, end=25, text='이상 시 작업하지 않는다.'),
        ])
        self.store.finish_batch(self.batch_id)

    def new_manager(self):
        """새 Worker 대역과 Analyses 를 만든다(앱을 새로 띄운 것과 같다)."""
        self.worker = Worker()
        self.manager = Analyses(self.store, SimpleNamespace(cpu_threads=2), self.worker, TextModel)

    def rows(self, table):
        """테이블의 모든 행을 사전 목록으로 읽는다(analysis_requests·analysis_runs 상태 확인용)."""
        with self.store.connection() as db:
            return [dict(row) for row in db.execute('SELECT * FROM ' + table)]

    def restart(self):
        """앱 재시작: 메모리 상태를 버리고 DB 에서 요청을 복구한다."""
        self.new_manager()
        self.manager.recover()

    def execute(self):
        """복구한 뒤 Worker 대역에 쌓인 실행 행을 모두 실행한다."""
        self.manager.recover()
        for run_id in self.worker.ids[:]:
            self.manager.execute(run_id)

    def save_first_row(self):
        """첫 자막 줄의 문구만 고쳐 revision 0 → 1 로 저장한다(사용자 저장 흉내)."""
        row = self.store.result('a')['segments'][0]
        self.store.save('a', 0, [dict(id=row['id'], text='사용자 수정이다.')])

    def test_stt_commit_already_contains_request_before_memory_queue(self):
        """STT 완료 직후 요청은 DB 에 pending 으로 있고, 재시작 후 복구로 실행된다."""
        rows = self.rows('analysis_requests')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['state'], 'pending')
        self.assertEqual(self.worker.ids, [])
        self.restart()
        self.execute()
        self.assertTrue(self.manager.status('a')['available'])
        self.assertEqual(len(self.rows('analysis_runs')), 1)

    def test_materialization_then_crash_and_duplicate_notifications_execute_once(self):
        """실행 행을 만든 뒤 재시작·중복 실행·중복 복구가 있어도 모델 호출은 늘지 않는다."""
        self.manager.recover()
        run_id = self.worker.ids[0]
        self.restart()
        self.assertEqual(self.worker.ids, [run_id])
        self.manager.execute(run_id)
        calls = len(self.manager.model.calls)
        self.manager.execute(run_id)
        self.manager.recover()
        self.assertEqual(len(self.manager.model.calls), calls)
        self.assertEqual(len(self.rows('analysis_runs')), 1)

    def test_model_missing_preserves_pending_then_same_resource_resumes(self):
        """모델이 없으면 pending 으로 남기고, 모델이 생기면 같은 요청이 이어 실행된다."""
        self.manager.model.available = False
        self.manager.recover()
        self.manager.recover()
        self.assertEqual(self.worker.ids, [])
        self.assertEqual(self.rows('analysis_requests')[0]['blocked_reason'], 'MODEL_MISSING')
        self.assertEqual(self.store.job('a')['state'], 'completed')
        self.manager.model.available = True
        self.execute()
        self.assertTrue(self.manager.status('a')['available'])

    def test_cancel_pending_and_queued_do_not_revive_after_restart(self):
        """pending 취소와 queued 취소 모두 재시작 뒤에 되살아나지 않는다."""
        self.manager.cancel('a')
        self.restart()
        self.assertEqual(self.worker.ids, [])
        self.assertEqual(self.rows('analysis_requests')[0]['state'], 'cancelled')

        self.manager.request('a')
        self.manager.cancel('a')
        self.restart()
        self.assertEqual(self.worker.ids, [])
        self.assertEqual(self.rows('analysis_runs')[0]['state'], 'cancelled')

    def test_pending_r0_survives_text_save_and_stays_current(self):
        """revision 0 요청은 문구 저장 뒤에도 완료되며, 결과는 현재 결과이고 저장한 자막은 그대로다."""
        self.save_first_row()
        self.execute()
        status = self.manager.status('a')
        self.assertEqual(status['execution_status'], 'completed')
        self.assertEqual(status['freshness'], 'current')
        run = self.rows('analysis_runs')[0]
        self.assertEqual(json.loads(run['result'])['source_revision'], 0)
        self.assertEqual(self.store.result('a')['segments'][0]['saved_text'], '사용자 수정이다.')

    def test_conflicting_active_source_requires_cancel(self):
        """다른 revision 의 실행이 진행 중이면 새 요청은 ACTIVE_SOURCE_CONFLICT 로 거부된다."""
        self.manager.recover()
        self.save_first_row()
        with self.assertRaises(DomainError) as error:
            self.manager.request('a')
        self.assertEqual(error.exception.code, 'ACTIVE_SOURCE_CONFLICT')

    def test_shutdown_interruption_resumes_instead_of_user_cancel(self):
        """서버 종료로 끊긴 실행은 cancelled 가 아니라 queued 로 돌아가 재시작 뒤 끝난다."""
        self.manager.recover()
        run_id = self.worker.ids[0]

        def stop(*args):
            # 모델 호출 도중 서버 종료 신호가 켜지고 취소 예외가 난 상황을 만든다.
            self.manager.stopping.set()
            raise InterruptedError()

        self.manager.model.generate = stop
        self.manager.execute(run_id)
        self.assertEqual(self.rows('analysis_runs')[0]['state'], 'queued')
        self.restart()
        self.execute()
        self.assertTrue(self.manager.status('a')['available'])

    def test_pause_interrupts_running_titles_and_resumes(self):
        """일시중지로 끊긴 실행은 연결 오류여도 failed·cancelled 가 아니라 queued 이고,
        일시중지 묶음에서는 시작하지 않으며, 다시 실행하면 끝난다."""
        self.manager.recover()
        run_id = self.worker.ids[0]
        original = self.manager.model.generate

        def paused(*args, **kwargs):
            # 첫 호출에서만 일시중지를 걸고 llama-server 연결이 끊긴 것처럼 OSError 를 낸다. 다음부터는 정상 응답.
            self.manager.model.generate = original
            self.manager.pause(self.batch_id)
            raise OSError('llama-server closed')

        self.manager.model.generate = paused
        self.manager.execute(run_id)
        self.assertEqual(self.rows('analysis_runs')[0]['state'], 'queued')
        self.assertEqual(self.manager.paused, set())
        with self.store.connection() as db:
            db.execute("UPDATE batches SET state='stopped'")
        self.manager.execute(run_id)
        self.assertEqual(self.rows('analysis_runs')[0]['state'], 'queued')
        with self.store.connection() as db:
            db.execute("UPDATE batches SET state='completed'")
        self.execute()
        self.assertTrue(self.manager.status('a')['available'])

    def test_configuration_change_is_blocked_until_explicit_refresh(self):
        """설정 지문이 바뀌면 CONFIG_CHANGED 로 막고, 사용자가 다시 요청하면 새 요청으로 실행한다."""
        self.manager.model.fingerprint = 'different'
        self.manager.recover()
        self.assertEqual(self.rows('analysis_requests')[0]['blocked_reason'], 'CONFIG_CHANGED')
        self.manager.request('a')
        self.execute()
        self.assertTrue(self.manager.status('a')['available'])
        self.assertEqual(self.rows('analysis_requests')[0]['state'], 'cancelled')

    def test_reset_in_progress_never_materializes_pending_request(self):
        """초기화 중(resetting)인 묶음의 pending 요청은 실행 행으로 바꾸지 않는다."""
        with self.store.connection() as db:
            db.execute("UPDATE batches SET state='resetting' WHERE id=?", (self.batch_id,))
        self.manager.recover()
        self.assertEqual(self.worker.ids, [])
        self.assertEqual(self.rows('analysis_requests')[0]['state'], 'pending')


if __name__ == '__main__':
    unittest.main()
