"""summary_generation·summary_service 의 화이트박스 경로 검사.

- 텍스트 모델은 대역(double)만 쓴다. 실제 추론·사용자 데이터는 없다.
- 결함 회귀: W21(소유 구간이 빈 목차는 IndexError 대신 TIME_MISMATCH).

덮는 분기:
  - summary_generation.generate: 목차 하나도 문맥 한도에 들지 않을 때의 SUMMARY_INPUT_TOO_LONG,
    모델 DomainError 의 code 전달, 태그 공백 제거·중복 제거(validate_output).
  - analysis_validation.validate_coverage: 소유 자막이 빈 목차(W21 회귀).
  - summary_service.Summaries: status 의 404·available=False 경로(목차 실패, 자막 원본 삭제),
    request 의 자막 없음·목차 없음·실행 중 다른 입력 409, recover 의 종료 중·큐 제출 실패,
    execute 의 없는 실행·설정 지문 변경 실패.
왜: 요약은 목차·자막·설정 지문이 모두 맞아야 보이므로, 어느 하나가 어긋날 때 조용히 옛 요약을 보여 주거나
    500 이 되지 않는지 조건마다 확인해야 한다. 정상 경로는 test_summary.py 가 덮는다.
가짜 객체·fixture:
  - test_summary.PipelineModel: 모든 요청에 summary_fixtures.answer 로 답하는 생성 함수 직접 시험용 대역.
  - test_summary.Model: 목차 스키마면 목차 대역, 요약 스키마면 answer 로 답하는 앱용 대역(create_app 의 factory).
  - test_analysis_topics.source: 문장 목록을 10초 간격 자막의 검증된 고정 입력으로 만든다.
  - SummaryServiceBasisTests 는 임시 폴더의 Settings 로 실제 create_app 을 띄우고(TestClient), Worker.submit_summary 만
    patch 해 큐에 넣지 않고 execute 를 테스트가 직접 부른다.
실행: bangul-subtitle-windows 에서 `.venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_whitebox_core_summary.py"`
"""
# 표준 라이브러리: 경로, import 경로 조정, 임시 폴더, 테스트 틀, 대역 교체
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

# tests 폴더를 import 경로에 넣어 test_summary·test_analysis_topics 의 대역을 가져온다.
sys.path.insert(0, str(Path(__file__).resolve().parent))

# fastapi.testclient.TestClient: 서버 없이 앱의 lifespan(Store·Worker·서비스 생성)을 돌리는 httpx 기반 클라이언트
from fastapi.testclient import TestClient

from backend.app.analysis_validation import validate_coverage  # 목차가 자막을 빈틈없이 소유하는지 검사
from backend.app.config import Settings                        # 작업 폴더·모델 경로 설정(root 만 임시 폴더로)
from backend.app.errors import DomainError                     # 화면에 보일 오류(status·code)
from backend.app.main import create_app                        # FastAPI 앱 조립(모델 factory 주입 가능)
from backend.app.summary_generation import generate            # 영상 하나의 전체 요약·태그 생성
from test_analysis_topics import source                        # 문장 목록 → 검증된 고정 입력
from test_summary import Model, PipelineModel                  # 텍스트 모델 대역(위 머리 설명 참고)


class SummaryGenerationBasisTests(unittest.TestCase):
    """summary_generation.generate 의 실패·후처리 분기를 대역 모델로 직접 부른다."""

    def setUp(self):
        self.source = source(['장비를 점검합니다.', '도구를 정리합니다.'])

    def assertCode(self, code, call):
        """call() 이 DomainError 를 내고 그 code 가 기대값인지 확인한다."""
        with self.assertRaises(DomainError) as caught:
            call()
        self.assertEqual(caught.exception.code, code)

    def test_input_cannot_fit(self):
        """토큰 수가 늘 한도를 넘으면 2단계 묶음 나누기에서 목차 하나도 들지 않아 SUMMARY_INPUT_TOO_LONG 이다."""
        model = PipelineModel()
        # summary_prompt_tokens 가 있으면 generate 가 이것으로 길이를 잰다. 10억 토큰은 어떤 문맥 창보다 크다.
        model.summary_prompt_tokens = lambda _prompt: 10 ** 9
        self.assertCode('SUMMARY_INPUT_TOO_LONG', lambda: generate(self.source, model, lambda: None))

    def test_model_error_is_propagated_with_its_code(self):
        """모델이 낸 DomainError 는 감싸지 않고 그 code 그대로 올라간다(재시도 없음)."""
        model = PipelineModel()
        def broken(*_args):
            error = DomainError('모델 오류', 503)
            error.code = 'MODEL_DOWN'
            raise error
        model.generate = broken
        self.assertCode('MODEL_DOWN', lambda: generate(self.source, model, lambda: None))

    def test_tags_are_deduplicated_and_stripped(self):
        """validate_output 이 태그 앞뒤 공백을 지우고 빈 태그·중복 태그를 빼며 처음 나온 순서를 지킨다."""
        model = PipelineModel()
        model.generate = lambda prompt, schema, check: dict(summary='요약.', tags=[' 안전 ', '안전', '', '점검'])
        self.assertEqual(generate(self.source, model, lambda: None)['tags'], ['안전', '점검'])


class CoverageRegressionTests(unittest.TestCase):
    """analysis_validation.validate_coverage 의 W21 회귀 검사."""

    def test_empty_owned_chapter_is_a_domain_error(self):
        """owned_segment_ids 가 빈 목차가 섞이면 IndexError 대신 TIME_MISMATCH DomainError 가 된다."""
        # Regression: an empty chapter raised IndexError (generic failure) instead of a partition error.
        s = source(['장비를 점검합니다.'])
        chapters = [dict(id='c1', owned_segment_ids=['s0'], start_ms=0, end_ms=9000),
                    dict(id='c2', owned_segment_ids=[], start_ms=0, end_ms=0)]
        with self.assertRaises(DomainError) as caught:
            validate_coverage(chapters, s.segments)
        self.assertEqual(caught.exception.code, 'TIME_MISMATCH')


class SummaryServiceBasisTests(unittest.TestCase):
    """summary_service.Summaries 의 status·request·recover·execute 분기를 실제 앱(임시 DB)에서 검사한다.

    setUp 이 영상 'a' 를 STT 완료 상태로 만들고 목차까지 실행해 두므로, 각 테스트는 DB 를 직접 고쳐
    목차·자막·설정 조건 하나만 어긋나게 만든 뒤 결과를 본다.
    """

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.settings = Settings(root=Path(temp.name))
        # model_factory=None: STT 모델은 쓰지 않는다. 목차·요약은 같은 Model 대역, 자동 요약은 켠다.
        self.client = TestClient(create_app(self.settings, model_factory=lambda _: None, analysis_factory=Model,
                                            summary_factory=Model, summary_auto_enabled=True))
        # with 문 대신 __enter__/__exit__ 를 직접 불러 lifespan 을 setUp~cleanup 동안 유지한다.
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))
        self.store, self.worker = self.client.app.state.store, self.client.app.state.worker
        self.summaries = self.client.app.state.summaries
        # Worker 큐에 실제로 넣지 않는다. 실행은 테스트가 recover(enqueue=False) → execute 로 같은 스레드에서 한다.
        submit = patch.object(self.worker, 'submit_summary')
        self.submit = submit.start()
        self.addCleanup(submit.stop)
        self.make('a')
        # 요약은 완료 목차가 있어야 만들 수 있으므로 목차를 먼저 끝까지 실행해 둔다.
        analyses = self.client.app.state.analyses
        for rid in analyses.recover('a', enqueue=False):
            analyses.execute(rid)

    def make(self, jid, complete=True):
        """영상 jid 를 등록한다. complete=True 면 묶음을 시작해 자막 두 줄로 STT 완료까지 기록한다.

        complete=False 면 등록만 해 자막이 없는 영상(고정 입력을 만들 수 없는 상태)이 된다.
        digest 는 64자 hex 형식만 맞춘 가짜 해시다.
        """
        media = self.settings.root / f'{jid}.mp4'
        media.write_bytes(b'x')
        bid = self.store.register([dict(id=jid, name=f'{jid}.mp4', relative_path=f'{jid}.mp4', path=media,
                                        digest=jid * 64, duration=60)])
        if complete:
            self.store.start(bid, 'turbo')
            self.store.complete(jid, [dict(start=0, end=20, text='작업 전에 장비를 점검합니다.'),
                                      dict(start=25, end=50, text='작업 후에는 도구 3개를 정리합니다.')])
            self.store.finish_batch(bid)

    def runs(self):
        """영상 'a' 의 summary_runs 행 전체(요청 순서)."""
        with self.store.connection() as db:
            return [dict(r) for r in db.execute("SELECT * FROM summary_runs WHERE job_id='a' ORDER BY summary_revision")]

    def completed(self):
        """자동 요약으로 등록된 'a' 의 요약을 실행해 끝내고, 지금 입력과 맞는 요약(available)인지 확인한다."""
        for rid in self.summaries.recover('a', enqueue=False):
            self.summaries.execute(rid)
        self.assertTrue(self.summaries.status('a')['available'])

    def test_status_paths(self):
        """status: 없는 영상은 404, 완료 요약도 목차가 실패하거나 자막 원본을 읽지 못하면 available=False 다.

        saved_is_current 가 목차·고정 입력을 읽다 난 예외를 False 로 바꾸는지 두 갈래로 확인한다.
        """
        with self.assertRaises(DomainError) as caught:
            self.summaries.status('missing')
        self.assertEqual(caught.exception.status, 404)
        self.completed()
        with self.store.connection() as db:
            db.execute("UPDATE analysis_runs SET state='failed'")   # chapters no longer available
        self.assertFalse(self.summaries.status('a')['available'])
        with self.store.connection() as db:
            db.execute("UPDATE analysis_runs SET state='completed'")
            # recognition_originals 는 삭제 금지 트리거로 보호된다. 손상 상황을 만들려고 트리거부터 지운다.
            db.execute('DROP TRIGGER recognition_no_delete')
            db.execute('DELETE FROM recognition_originals')          # source no longer capturable
        self.assertFalse(self.summaries.status('a')['available'])

    def test_request_paths(self):
        """request: 자막 없는 영상은 DomainError, 목차가 없어도 행은 만들고, 실행 중 입력이 바뀌면 409 다."""
        # 1) 자막이 없는 영상은 capture_source 가 실패해 SourceContractError 의 status 로 DomainError 가 된다.
        self.make('b', complete=False)
        with self.assertRaises(DomainError):
            self.summaries.request('b')
        # 2) 이전 요청이 없고 목차도 실패 상태: binding=None 이어도 행 하나는 등록된다
        #    (뒤이은 recover 가 목차 작업이 없으면 그 행을 SUMMARY_CHAPTERS_REQUIRED 실패로 닫을 수 있다).
        with self.store.connection() as db:
            db.execute('DELETE FROM summary_runs')
            db.execute("UPDATE analysis_runs SET state='failed'")    # no chapter binding
        self.summaries.request('a')
        self.assertEqual(len(self.runs()), 1)
        # 3) 그 행을 running 으로 두고 자막 문구를 저장해 snapshot_hash 를 바꾸면 "다른 입력으로 진행 중"이라 409 다.
        with self.store.connection() as db:
            db.execute("UPDATE summary_runs SET state='running'")
        row = self.store.segments('a')[0]
        self.store.save('a', 0, [dict(id=row['id'], text='작업 전에 보호구를 점검합니다.')])
        with self.assertRaises(DomainError) as caught:
            self.summaries.request('a')
        self.assertEqual(caught.exception.status, 409)

    def test_recover_and_execute_guards(self):
        """recover 의 종료 중 None·큐 제출 실패 시 notified 되돌림, execute 의 없는 실행·설정 지문 변경 실패."""
        # 서버 종료 중(stopping)이면 recover 는 아무것도 하지 않고 None 을 돌려준다.
        self.summaries.stopping.set()
        self.assertIsNone(self.summaries.recover())
        self.summaries.stopping.clear()
        # 큐 제출이 실패하면 예외는 그대로 올라가고, RunService._enqueue 가 그 실행을 notified 에서 빼
        # 다음 스캔이 다시 알릴 수 있게 한다.
        self.submit.side_effect = RuntimeError('queue closed')
        with self.assertRaises(RuntimeError):
            self.summaries.recover()
        self.assertEqual(self.summaries.notified, set())
        self.submit.side_effect = None
        # queued 행이 없는 ID 는 _claim 이 None 을 돌려 조용히 끝난다.
        self.assertIsNone(self.summaries.execute('missing'))
        # 요청 때의 설정 지문을 바꿔 두면 execute 가 "고정 입력이나 모델 설정이 변경됐습니다" 로 실패 기록한다.
        rid = self.summaries.recover('a', enqueue=False)[0]
        with self.store.connection() as db:
            db.execute("UPDATE summary_runs SET config_fingerprint='changed' WHERE id=?", (rid,))
        self.summaries.execute(rid)
        run = self.runs()[-1]
        self.assertEqual(run['state'], 'failed')
        self.assertIn('변경됐습니다', run['error'])


if __name__ == '__main__':
    unittest.main()
