"""
test_analysis_execution.py - 목차 실행(Analyses.execute)의 단계 표시·지표 증가분·게시(publication) 취소 경계.

무엇을 고정하나:
  1. 화면 단계(phase)는 loading → chunking → chapters → … → validating 순서로 기록된다.
  2. 결과 지표(metrics)는 모델 누적값이 아니라 이번 실행에서 늘어난 만큼(델타)만 저장하고,
     최대 메모리(peak_bytes)는 그대로 둔다. 결과는 한 번만 게시된다.
  3. 결과를 조립한 뒤라도 서버 종료가 걸리면 게시하지 않고 queued(waiting_worker)로 되돌린다.
  4. 고정 입력(source_snapshot)이 실행 중 바뀌면 게시하지 않고 cancelled 로 끝낸다.
  5. snapshot_hash 가 맞지 않으면 생성을 시작조차 하지 않는다.
왜: 게시 직전에 검사하지 않으면 종료·변경된 입력으로 만든 결과가 최신 결과로 화면에 나타난다.

가짜 객체:
  analysis_service.analyze·assemble 을 patch 해 테스트 메서드(self.analyze·self.assemble)로 바꾼다.
  self.policy 로 조립 중 끼어들 사건('shutdown', 'changed_request')을 고른다.
  Analyses._update 를 감싸 단계 기록을 self.phases 에 모은다.
  실제 Store(임시 SQLite)와 test_analysis_requests 의 TextModel·Worker 대역을 쓴다.
실행(bangul-subtitle-windows 에서 .venv 의 Python 으로):
  python -B -m unittest discover -s tests -p "test_analysis_execution.py"   또는 전체 검사 scripts/test.ps1
"""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from backend.app.analysis_service import Analyses   # 검사 대상: 목차 실행·게시
from backend.app.store import Store
from test_analysis_requests import TextModel, Worker   # 가짜 텍스트 모델, id 만 쌓는 Worker 대역


class AnalysisExecutionTests(unittest.TestCase):
    """analyze·assemble 을 대역으로 바꿔 Analyses.execute 의 단계 기록·지표·게시 직전 검사만 본다."""

    def setUp(self):
        # 자막 두 줄 영상 하나를 완료하고 recover 로 실행 행을 만들어 둔다(self.run_id).
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name) / 'workspace.sqlite3')
        self.worker = Worker()
        self.manager = Analyses(self.store, SimpleNamespace(cpu_threads=2), self.worker, TextModel)
        self.addCleanup(self.manager.close)
        batch_id = self.store.register([dict(
            id='analysis', name='합성.mp4', relative_path='합성.mp4',
            path=Path(self.temp.name) / 'not-read.mp4', digest='a' * 64, duration=30)])
        self.store.start(batch_id, 'turbo')
        self.store.complete('analysis', [
            dict(start=0, end=10, text='점검한다.'),
            dict(start=15, end=25, text='이상 시 작업하지 않는다.'),
        ])
        self.store.finish_batch(batch_id)
        self.manager.recover()
        self.run_id = self.worker.ids[0]
        self.phases = []
        self.policy = None
        # 이전 실행들이 남긴 누적 지표. 결과에는 이번 실행의 증가분만 들어가야 한다.
        self.manager.model.metrics = dict(calls=10, prompt_tokens=100, completion_tokens=50,
                                          generation_seconds=5, peak_bytes=8192)

    def row(self):
        """이 실행 행(analysis_runs)을 사전으로 읽는다."""
        with self.store.connection() as db:
            return dict(db.execute('SELECT * FROM analysis_runs WHERE id=?', (self.run_id,)).fetchone())

    def analyze(self, source, model, check, **options):
        """analysis_topics.analyze 대역: 단계를 알리고 체크포인트를 한 번 저장하며 지표를 늘린다."""
        check()
        for phase in ('loading', 'chunking', 'chapters'):
            options['phase'](phase)
        options['save']({'synthetic': True}, .5)   # 체크포인트 저장 콜백도 phase 를 'chapters' 로 한 번 더 기록한다
        options['phase']('summary')
        # 이번 실행의 증가분. peak_bytes 는 누적이 아니라 최댓값이라 늘리지 않는다.
        increments = dict(calls=2, prompt_tokens=20, completion_tokens=5, generation_seconds=1.5)
        for key, amount in increments.items():
            model.metrics[key] += amount
        return {'synthetic': 'payload'}

    def assemble(self, source, payload, run, identity, metrics):
        """analysis_compat.assemble 대역: self.policy 에 따라 조립 도중 종료·입력 변경을 일으킨다."""
        self.assertEqual(source.source_revision, 0)
        self.assertEqual(self.phases[-1], 'validating')
        if self.policy == 'shutdown':
            self.worker.stop_event.set()
        if self.policy == 'changed_request':
            with self.store.connection() as db:
                # 고정 입력 JSON 끝에 공백 하나를 붙여 내용(해시)만 바뀐 상황을 만든다.
                db.execute("UPDATE analysis_requests SET source_snapshot=source_snapshot || ' ' WHERE id=?",
                           (run['request_id'],))
        return dict(synthetic=True, metrics=metrics)

    def execute(self):
        """대역을 끼운 채 실행 행 하나를 실행하고, analyze patch 객체를 돌려준다."""
        actual = self.manager._update

        def update(run_id, **values):
            if 'phase' in values:
                self.phases.append(values['phase'])
            return actual(run_id, **values)

        with patch('backend.app.analysis_service.analyze', side_effect=self.analyze) as generate, \
                patch('backend.app.analysis_service.assemble', side_effect=self.assemble):
            with patch.object(self.manager, '_update', side_effect=update):
                self.manager.execute(self.run_id)
        return generate

    def test_phase_order_metrics_delta_and_single_publication(self):
        """단계 순서, 지표 증가분, 한 번의 게시와 활성 상태 해제를 확인한다."""
        generate = self.execute()
        row = self.row()
        self.assertEqual(self.phases, ['loading', 'chunking', 'chapters', 'chapters', 'summary', 'validating'])
        self.assertEqual((row['state'], row['phase'], row['progress']), ('completed', 'completed', 1))
        self.assertEqual(json.loads(row['result'])['metrics'],
                         dict(calls=2, prompt_tokens=20, completion_tokens=5,
                              generation_seconds=1.5, peak_bytes=8192))
        self.assertEqual(generate.call_count, 1)
        self.assertIsNone(self.manager.active)
        self.assertNotIn(self.run_id, self.manager.notified)

    def test_shutdown_after_assembly_requeues_before_publication(self):
        """조립 뒤 종료가 걸리면 결과 없이 queued·waiting_worker 로 돌아간다."""
        self.policy = 'shutdown'
        self.execute()
        row = self.row()
        self.assertEqual((row['state'], row['phase'], row['result']), ('queued', 'waiting_worker', None))

    def test_changed_fixed_request_is_not_published(self):
        """실행 중 고정 입력이 바뀌면 결과 없이 cancelled 로 끝난다."""
        self.policy = 'changed_request'
        self.execute()
        row = self.row()
        self.assertEqual((row['state'], row['phase'], row['result']), ('cancelled', 'cancelled', None))

    def test_invalid_snapshot_hash_never_starts_generation(self):
        """입력 해시가 틀리면 analyze 를 부르지 않고 사용자에게 다시 요청하라는 오류를 남긴다."""
        with self.store.connection() as db:
            db.execute('UPDATE analysis_requests SET snapshot_hash=?', ('0' * 64,))
        generate = self.execute()
        row = self.row()
        generate.assert_not_called()
        self.assertEqual((row['state'], row['error_code']), ('failed', 'ANALYSIS_FAILED'))
        self.assertEqual(row['error'], '고정 입력 또는 분석 설정이 변경되었습니다. 다시 요청해주세요.')


if __name__ == '__main__':
    unittest.main()
