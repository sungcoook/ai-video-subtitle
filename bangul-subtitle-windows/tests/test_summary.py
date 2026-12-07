"""
test_summary.py - 영상 한 개의 전체 요약(summary_generation·summary_service) 계약. 격리 SQLite·모델 대역만 쓴다.

무엇을 고정하나(생성, SummaryGenerationTests):
  1. 목차별 제목·구간 요약 목록 하나로 요청 한 번에 전체 요약과 태그를 만든다(reference cascade).
     단계 표시는 loading → summary 순서이고 결과에는 summary·tags·diagnostics 만 있다.
  2. 입력이 바뀐 체크포인트는 거부한다(지문·자막·목차 해시).
  3. 내용 검사는 비지 않은 응답을 거부하거나 재시도하지 않는다(품질은 사람이 본다, 무한 보완 루프 금지).
  4. 취소 검사는 첫 단계에서도 동작한다.
무엇을 고정하나(서비스, SummaryServiceTests):
  5. STT 완료 트랜잭션에서 요약 요청이 함께 등록되고, 요약 모델은 목차 모델과 다른 객체다.
  6. 제목 변경·소유 구간 변경은 요약을 stale 로 만들고 묶음의 workflow_completed 도 0 이 된다.
     문구만 고친 자막 저장은 요약을 그대로 둔다. 수정 모드의 목차·요약 저장(PUT overview)은 요약을 새 목차에 다시 묶는다.
  7. 요약 실패·취소는 목차·자막·JSON 내보내기를 건드리지 않는다. 종료로 끊기면 queued 로 돌아가 이어 한다.
  8. 취소·게시 실패 뒤 재시도는 요청 한 번으로 다시 완료된다(요약 요청이 하나뿐이라 캐시가 없다).
  9. 요청 시점의 목차 제목을 고정(freeze)하며, 상태 조회·화면 이동은 절대 생성을 시작하지 않는다.
 10. 진행 중 요약이 있으면 파괴적 초기화를 막고, 동시 요청은 실행 하나를 공유한다.
 11. 목차가 없으면 SUMMARY_CHAPTERS_REQUIRED 로 실패하고, 목차 실패 시 대기 사유를 풀어 준다.
왜: 요약은 목차(제목·소유 구간)와 자막 revision 둘 다에 묶인 결과다. 어느 하나가 바뀌면 최신이 아니다.

가짜 객체:
  Model         - test_analysis.Model(앱용 목차 대역)에 요약 스키마('summary'+'tags') 응답을
                  summary_fixtures.answer 로 돌려주는 기능을 더했다. 앱의 목차·요약 모델로 함께 쓴다.
  PipelineModel - test_analysis_topics.Model 기반, 모든 생성 요청에 answer 로 답한다(생성 함수 직접 시험용).

  SummaryServiceTests.setUp 은 analysis_factory·summary_factory 로 Model 을 따로 만든다(그래서 5번의 '다른 객체').
  앱 기본 구성은 두 역할이 모델 하나를 공유한다(test_summary_roles.test_app_default_shares_one_pinned_model_without_loading).

다른 테스트가 import 하는 이름이라 바꾸면 안 된다:
  Model (test_video_workflow, test_questions 의 AppModel, test_whitebox_core_summary),
  PipelineModel (test_whitebox_core_summary), SummaryServiceTests (test_summary_roles)
실행(bangul-subtitle-windows 에서): .venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_summary.py"
  summary_fixtures·test_analysis·test_analysis_topics 를 import 하므로 discover 형식으로 돌린다. 전체 검사는 scripts/test.ps1.
"""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.errors import DomainError
from backend.app.main import create_app
from backend.app.summary_generation import generate, sentence_count
from backend.app.summary_service import Summaries
from summary_fixtures import answer
from test_analysis import Model as OriginalModel
from test_analysis_topics import Model as OriginalPipelineModel, source


SUMMARY_SCHEMA_KEYS = ('tags',)  # 요약 단계의 응답 스키마 표지(목차 LABEL 스키마에는 tags 가 없다)


class Model(OriginalModel):
    """앱용 모델 대역: 요약 스키마면 answer 로, 목차 스키마면 부모(목차 대역)로 답한다."""

    def generate(self, prompt, schema, check):
        """schema 의 properties 에 'tags' 가 있으면 요약 요청으로 보고 취소 검사·호출 기록 뒤 answer 를, 아니면 부모(목차 대역)로 답한다."""
        if any(key in schema['properties'] for key in SUMMARY_SCHEMA_KEYS):
            check()
            self.calls.append(prompt)
            return answer(prompt, schema)
        return super().generate(prompt, schema, check)


class PipelineModel(OriginalPipelineModel):
    """생성 함수 직접 시험용 대역: 모든 요청에 answer 로 답한다."""

    def generate(self, prompt, schema, check):
        """취소 검사(check)를 부르고 프롬프트를 calls 에 남긴 뒤 summary_fixtures.answer 로 답한다."""
        check()
        self.calls.append(prompt)
        return answer(prompt, schema)


class SummaryGenerationTests(unittest.TestCase):
    """summary_generation.generate 를 앱·DB 없이 PipelineModel 로 직접 불러 요청 구성·결과 형식·체크포인트·오류 코드를 검사한다."""

    def chapters(self, sample, summaries):
        """자막 하나씩 소유하는 목차 목록(제목·구간 요약 포함)."""
        return [dict(id=f'chapter-{index:03}', title=f'목차 {index}', subtitle=[], summary=summary,
                     owned_segment_ids=[row.id], start_ms=row.start_ms, end_ms=row.end_ms)
                for index, (row, summary) in enumerate(zip(sample.segments, summaries), 1)]

    def test_one_request_builds_summary_and_tags_from_chapter_lines(self):
        """목차 제목·구간 요약을 한 번에 넣어 요약(3문장)과 태그를 받고, 단계는 loading → summary 다."""
        sample = source(['장비를 점검합니다.', '작업 후 도구 3개를 정리합니다.'])
        model = PipelineModel()
        phases = []
        value = generate(sample, model, lambda: None, phase=phases.append,
                         chapters=self.chapters(sample, ['장비 점검 요약.', '도구 3개 정리 요약.']))
        self.assertIn('3개', value['summary'])
        self.assertGreaterEqual(sentence_count(value['summary']), 3)
        self.assertEqual(value['tags'], ['목차', '1', '2'])
        self.assertEqual(value['diagnostics']['generation_calls'], 1)
        self.assertEqual(set(value), {'summary', 'tags', 'diagnostics'})
        self.assertEqual(phases, ['loading', 'summary'])
        self.assertEqual(len(model.calls), 1)
        self.assertIn('1. [00:00:00 ~ 00:00:09] 목차 1\n   장비 점검 요약.', model.calls[0])
        self.assertNotIn('장비를 점검합니다', model.calls[0])   # 전문은 넣지 않는다

    def test_too_many_chapters_are_summarized_in_two_stages_without_cutting(self):
        """목차가 많아 한 번에 들어가지 않으면(4시간 이상 영상 등) 실패하거나 구간 요약을 자르지 않고,
        시간 순서 묶음마다 부분 요약을 받은 뒤 합친다. 모든 구간 요약이 어느 묶음 프롬프트엔가 그대로 들어간다."""
        import re
        sample = source([f'{index}번째 주제를 설명합니다.' for index in range(4)])
        summaries = [f'{index}번 구간의 긴 요약 문장입니다.' for index in range(4)]
        model = PipelineModel()
        # 목록 한 줄('n. [..')마다 3,000 토큰: 한도(약 6,400)에 두 줄까지만 들어간다.
        model.summary_prompt_tokens = lambda prompt: 3000 * len(re.findall(r'^\d+\. \[', prompt, re.M))
        partial = model.generate

        def answer_merge(prompt, schema, check):   # 합치기 프롬프트는 대역이 모르는 형식이라 여기서 답한다
            """부분 요약을 합치는 2단계 프롬프트에만 직접 답하고, 1단계 묶음 프롬프트는 원래 대역(partial)에 넘긴다."""
            if '[부분 요약 (시간 순서)]' not in prompt:
                return partial(prompt, schema, check)
            model.calls.append(prompt)
            return dict(summary='네 구간의 내용을 합친 요약이다.', tags=['주제'])
        model.generate = answer_merge
        value = generate(sample, model, lambda: None, chapters=self.chapters(sample, summaries))
        self.assertEqual(value['diagnostics']['mode'], 'reference_cascade_two_stage')
        self.assertEqual((value['diagnostics']['group_count'], value['diagnostics']['generation_calls']), (2, 3))
        self.assertEqual(len(model.calls), 3)
        for text in summaries:
            self.assertTrue(any(text in prompt for prompt in model.calls[:2]), text)
        self.assertIn('[부분 요약 (시간 순서)]', model.calls[2])
        self.assertIn('3. [', model.calls[1])   # 두 번째 묶음도 전체 번호를 잇는다
        self.assertTrue(value['summary'] and value['tags'])

    def test_checkpoint_rejects_changed_input(self):
        """다른 입력에 옛 체크포인트를 쓰면 거부하고, 같은 입력이면 그대로 요청한다."""
        sample = source(['장비를 점검합니다.', '도구를 정리합니다.'])
        saved = []
        model = PipelineModel()
        value = generate(sample, model, lambda: None, save=lambda state: saved.append(deepcopy(state)))
        resumed = generate(sample, model, lambda: None, checkpoint=saved[-1])
        self.assertEqual(resumed['summary'], value['summary'])
        with self.assertRaises(DomainError) as error:
            generate(source(['바뀐 자막입니다.']), model, lambda: None, checkpoint=saved[-1])
        self.assertEqual(error.exception.code, 'CHECKPOINT_INCOMPATIBLE')

    def test_content_checks_never_reject_a_nonempty_response_or_retry_it(self):
        """틀린 숫자·영어·조건 누락이 있어도 비지 않은 응답은 그대로 쓰고 다시 묻지 않는다(문체가 맞을 때)."""
        sample = source(['장비를 점검합니다.', '전원 차단 확인 전에는 작업을 시작하면 안 됩니다.', '원본 파일을 보관합니다.'])
        wrong_answers = (
            '장비 99개를 점검한다. 전원을 켜면 안 된다. 원본 파일을 보관한다.',
            'Check equipment. Keep the original file. Do not start work.',
            '장비를 점검한다. 원본 파일을 보관한다.',
        )
        for wrong in wrong_answers:
            model = PipelineModel()

            def invalid(prompt, schema, check):
                """지금 반복의 틀린 응답(wrong)을 그대로 돌려주는 대역. 호출 횟수를 세려고 calls 에 남긴다."""
                model.calls.append(prompt)
                return dict(summary=wrong, tags=['장비'])

            model.generate = invalid
            result = generate(sample, model, lambda: None)
            self.assertEqual(result['summary'], wrong)
            self.assertEqual(len(model.calls), 1)

    def test_polite_or_lead_in_summary_is_made_plain_without_another_call(self):
        """'~합니다'는 '~한다'로, '본 영상은' 시작은 떼어 돌려준다(2026-11-13 사용자 지시). 모델을 다시 부르지 않는다."""
        sample = source(['장비를 점검합니다.', '원본 파일을 보관합니다.'])
        model = PipelineModel()

        def reply(prompt, schema, check):
            """존댓말·'본 영상은' 시작이 섞인 요약을 돌려주는 대역. 호출 횟수를 세려고 calls 에 남긴다."""
            model.calls.append(prompt)
            return dict(summary='본 영상은 장비를 점검합니다. 원본 파일은 중요합니다. 보관했습니다.', tags=['장비'])

        model.generate = reply
        self.assertEqual(generate(sample, model, lambda: None)['summary'],
                         '장비를 점검한다. 원본 파일은 중요하다. 보관했다.')
        self.assertEqual(len(model.calls), 1)

    def test_cancel_check_before_any_request(self):
        """첫 단계(loading)의 취소 검사에서 InterruptedError 가 그대로 올라온다."""
        def cancel():
            """Worker 의 취소 검사 대역. 부르는 즉시 InterruptedError 를 낸다."""
            raise InterruptedError()

        with self.assertRaises(InterruptedError):
            generate(source(['자막 원문입니다.']), PipelineModel(), cancel)

    def test_empty_or_malformed_output_is_a_coded_failure(self):
        """빈 요약은 OUTPUT_EMPTY, 키가 다른 응답은 OUTPUT_INVALID 이고 재시도하지 않는다."""
        sample = source(['장비를 점검합니다.'])
        for answer_value, code in ((dict(summary='  ', tags=['x']), 'OUTPUT_EMPTY'), (dict(note='x'), 'OUTPUT_INVALID')):
            model = PipelineModel()
            model.generate = lambda prompt, schema, check, value=answer_value: value
            with self.assertRaises(DomainError) as error:
                generate(sample, model, lambda: None)
            self.assertEqual(error.exception.code, code)


class SummaryServiceTests(unittest.TestCase):
    """Summaries 서비스·요약 API·Worker 큐를 실제 앱(TestClient)과 격리 SQLite 로 검사한다. 목차·요약 모델은 Model 대역이다.

    test_summary_roles.SummaryUpgradeTests 가 이 클래스의 setUp 을 빌려 쓰므로 setUp 이 만드는 속성 이름을 바꾸지 않는다.
    """

    def setUp(self):
        """자막 두 줄 영상의 STT 와 목차를 끝내 두고, 요약 모델 호출 기록을 비운다."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings = Settings(root=Path(self.temp.name))
        self.client = TestClient(create_app(self.settings, model_factory=lambda _: None,
                                            analysis_factory=Model, summary_factory=Model,
                                            summary_auto_enabled=True))
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))
        self.store = self.client.app.state.store
        self.worker = self.client.app.state.worker
        self.summaries = self.client.app.state.summaries
        self.headers = {'X-Workspace-Token': self.client.get('/api/config').json()['token']}
        path = self.settings.root / 'synthetic.mp4'
        path.write_bytes(b'fixture')
        self.bid = self.store.register([dict(
            id='summary-a', name='합성.mp4', relative_path='합성.mp4', path=path, digest='a' * 64, duration=60)])
        self.store.start(self.bid, 'turbo')
        self.store.complete('summary-a', [
            dict(start=0, end=20, text='작업 전에 장비를 점검합니다.'),
            dict(start=25, end=50, text='작업 후에는 도구 3개를 정리합니다.'),
        ])
        self.store.finish_batch(self.bid)
        analyses = self.client.app.state.analyses
        for run_id in analyses.recover('summary-a', enqueue=False):
            analyses.execute(run_id)
        self.assertTrue(analyses.status('summary-a')['available'])
        self.summaries.model.calls.clear()
        self.summaries.model.embedding.calls = 0

    # ---------------------------------------------------------------------------
    # 도우미
    # ---------------------------------------------------------------------------

    def finish(self):
        """요약 요청을 복구·실행하고 끝날 때까지 기다린 뒤, 결과가 있는지 확인해 상태를 돌려준다."""
        self.summaries.recover()
        self.worker.queue.join()
        value = self.summaries.status('summary-a')
        self.assertTrue(value['available'], value)
        return value

    def run_and_wait(self):
        """결과를 검사하지 않고 요약을 복구·실행해 끝까지 기다린다(실패·취소 경로용)."""
        self.summaries.recover()
        self.worker.queue.join()

    def save_first_row(self, text):
        """영상 'summary-a' 의 첫 자막 문구를 text 로 바꿔 저장한다(revision 0 기준, 저장하면 자막 revision 이 오른다)."""
        row = self.store.result('summary-a')['segments'][0]
        self.store.save('summary-a', 0, [dict(id=row['id'], text=text)])

    def held_generation(self, timeout=3):
        """생성 호출을 release 신호까지 붙잡는 side_effect 와 (entered, release) 이벤트를 만든다."""
        entered = threading.Event()
        release = threading.Event()
        original = self.summaries.model.generate

        def held(*args):
            """entered 를 켠 뒤 release 가 켜질 때까지(최대 timeout 초) 기다렸다가 원래 generate 를 부른다."""
            entered.set()
            release.wait(timeout)
            return original(*args)

        return held, entered, release

    def replace_summaries(self):
        """앱 재시작처럼 같은 저장소·모델로 Summaries 를 새로 만들어 앱 전역에 끼운다."""
        resumed = Summaries(self.store, self.worker, self.summaries.model, auto_enabled=False)
        self.summaries = self.worker.summaries = self.client.app.state.summaries = resumed

    def rewrite_latest_chapters(self, mutate):
        """가장 최근 완료된 목차 결과를 mutate(value) 로 고쳐 DB 에 다시 쓴다. mutate 의 반환값을 돌려준다."""
        with self.store.connection() as db:
            row = db.execute(
                "SELECT id,result FROM analysis_runs WHERE job_id='summary-a' AND state='completed' "
                "ORDER BY analysis_revision DESC LIMIT 1").fetchone()
            value = json.loads(row['result'])
            returned = mutate(value)
            db.execute('UPDATE analysis_runs SET result=? WHERE id=?',
                       (json.dumps(value, ensure_ascii=False), row['id']))
        return returned

    # ---------------------------------------------------------------------------
    # 테스트
    # ---------------------------------------------------------------------------

    def test_stt_registers_atomically_and_uses_distinct_summary_model(self):
        """STT 완료와 함께 요약 행 하나(revision 0)가 있고, 요약 모델은 목차 모델과 다르다."""
        with self.store.connection() as db:
            rows = db.execute('SELECT * FROM summary_runs').fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['source_revision'], 0)
        self.assertIsNot(self.summaries.model, self.client.app.state.analyses.model)
        result = self.finish()['result']
        self.assertIn('정리', result['summary'])
        self.assertTrue(result['tags'])
        self.assertEqual(result['source_revision'], 0)
        self.assertNotIn('chapter_notes', json.dumps(result))

    def test_subtitles_only_batch_refuses_chapter_and_summary_requests(self):
        """자막만 생성한 영상은 요청 행이 생기지 않고, 직접 온 POST 도 409 로 막힌다."""
        bid = self.store.register([dict(id='subs-only', name='자막만.mp4', relative_path='자막만.mp4',
                                        path=self.settings.root / 'synthetic.mp4', digest='b' * 64, duration=60)])
        self.store.start(bid, 'turbo', subtitles_only=True)
        self.store.complete('subs-only', [dict(start=0, end=20, text='자막만 만듭니다.')])
        self.store.finish_batch(bid)
        for route in ('analysis', 'summary'):
            response = self.client.post(f'/api/videos/subs-only/{route}', headers=self.headers)
            self.assertEqual(response.status_code, 409, route)
        with self.store.connection() as db:
            for table in ('analysis_requests', 'summary_runs'):
                count = db.execute(f"SELECT COUNT(*) FROM {table} WHERE job_id='subs-only'").fetchone()[0]
                self.assertEqual(count, 0, table)
        self.assertEqual(self.client.post('/api/videos/summary-a/summary', headers=self.headers).status_code, 200)

    def test_chapters_only_batch_registers_chapters_but_refuses_summary(self):
        """목차까지만 생성(skip_summary)한 영상은 목차 요청만 생기고, 요약 POST 는 409 로 막힌다."""
        bid = self.store.register([dict(id='chapters-only', name='목차만.mp4', relative_path='목차만.mp4',
                                        path=self.settings.root / 'synthetic.mp4', digest='c' * 64, duration=60)])
        self.store.start(bid, 'turbo', skip_summary=True)
        self.store.complete('chapters-only', [dict(start=0, end=20, text='목차까지만 만듭니다.')])
        self.store.finish_batch(bid)
        response = self.client.post('/api/videos/chapters-only/summary', headers=self.headers)
        self.assertEqual(response.status_code, 409)
        self.assertNotEqual(self.client.post('/api/videos/chapters-only/analysis', headers=self.headers).status_code, 409)
        with self.store.connection() as db:
            counts = {table: db.execute(f"SELECT COUNT(*) FROM {table} WHERE job_id='chapters-only'").fetchone()[0]
                      for table in ('analysis_requests', 'summary_runs')}
        self.assertGreaterEqual(counts['analysis_requests'], 1)
        self.assertEqual(counts['summary_runs'], 0)

    def test_output_stage_route_changes_paused_batch_and_validates_body(self):
        """POST .../output-stage: 일시중지된 묶음만 바꾸고(그 밖 409), 모르는 값·필드는 422, 토큰이 없으면 403 이다."""
        path = self.settings.root / 'second.mp4'
        path.write_bytes(b'fixture')
        bid = self.store.register([dict(id='scope-a', name='범위.mp4', relative_path='범위.mp4', path=path,
                                        digest='d' * 64, duration=60)])
        url = f'/api/batches/{bid}/output-stage'
        self.assertEqual(self.client.post(url, headers=self.headers, json={'output_stage': 'chapters'}).status_code, 409)
        self.store.start(bid, 'turbo', subtitles_only=True)
        self.assertEqual(self.client.post(url, headers=self.headers, json={'output_stage': 'chapters'}).status_code, 409)
        self.store.complete('scope-a', [dict(start=0, end=20, text='범위를 바꿉니다.')])
        self.store.request_stop(bid)
        self.assertEqual(self.store.batch(bid)['state'], 'completed')  # 남은 일이 없으면 일시중지가 아니라 끝난다
        with self.store.connection() as db:
            db.execute("UPDATE batches SET state='stopped' WHERE id=?", (bid,))
        self.assertEqual(self.client.post(url, json={'output_stage': 'chapters'}).status_code, 403)
        for body in ({'output_stage': 'all'}, {}, {'output_stage': 'chapters', 'extra': 1}):
            self.assertEqual(self.client.post(url, headers=self.headers, json=body).status_code, 422, body)
        self.assertEqual(self.client.post('/api/videos/scope-a/analysis', headers=self.headers).status_code, 409)
        response = self.client.post(url, headers=self.headers, json={'output_stage': 'chapters'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual((response.json()['subtitles_only'], response.json()['skip_summary']), (0, 1))
        # 늘린 단계의 요청이 생겨 묶음은 재시작을 기다린다. 목차는 직접 요청할 수 있고 요약은 여전히 막힌다.
        self.assertEqual(response.json()['state'], 'stopped')
        with self.store.connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM analysis_requests WHERE job_id='scope-a' "
                                        "AND state='pending'").fetchone()[0], 1)
        self.assertEqual(self.client.post('/api/videos/scope-a/summary', headers=self.headers).status_code, 409)

    def test_auth_missing_video_and_idempotent_request(self):
        """토큰 없음 403, 없는 영상 404, 완료 뒤 같은 요청은 같은 summary_id 이고 모델 호출이 없다."""
        self.assertEqual(self.client.post('/api/videos/summary-a/summary').status_code, 403)
        self.assertEqual(self.client.get('/api/videos/missing/summary').status_code, 404)
        first = self.finish()['result']
        calls = list(self.summaries.model.calls)
        response = self.client.post('/api/videos/summary-a/summary', headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.worker.queue.join()
        self.assertEqual(response.json()['result']['summary_id'], first['summary_id'])
        self.assertEqual(self.summaries.model.calls, calls)

    def test_text_only_save_keeps_summary_current(self):
        """문구만 고친 저장은 요약을 낡게 하지 않는다(고친 문구는 사용자가 요약을 직접 고쳐 반영한다)."""
        old = self.finish()['result']
        row = self.store.result('summary-a')['segments'][-1]
        self.store.save('summary-a', 0, [dict(id=row['id'], text='마지막에는 보호구 2개를 정리합니다.')])
        value = self.summaries.status('summary-a')
        self.assertEqual((value['status'], value['freshness']), ('completed', 'current'))
        self.assertEqual(value['result']['summary_id'], old['summary_id'])
        self.assertEqual(self.client.get('/api/batches/' + self.bid).json()['workflow_completed'], 1)

    def test_failure_does_not_invalidate_chapters_subtitles_or_json(self):
        """요약이 실패해도 목차 JSON·영상 상태·자막 TXT 다운로드는 그대로이고, 다시 요청하면 끝난다."""
        self.client.app.state.analyses.request('summary-a')
        self.worker.queue.join()
        before = self.client.get('/api/videos/summary-a/analysis/download?format=json').content
        with patch.object(self.summaries.model, 'generate', side_effect=DomainError('격리 요약 실패', 503)):
            self.run_and_wait()
        self.assertEqual(self.summaries.status('summary-a')['status'], 'failed')
        self.assertEqual(self.client.get('/api/videos/summary-a/analysis/download?format=json').content, before)
        self.assertEqual(self.store.job('summary-a')['state'], 'completed')
        self.assertEqual(self.client.get('/api/videos/summary-a/download?format=txt').status_code, 200)
        self.summaries.request('summary-a')
        self.finish()

    def test_cancel_running_summary_cannot_publish_or_cancel_chapters(self):
        """실행 중 취소하면 결과 없이 cancelled 이고 영상 상태는 그대로다."""
        held, entered, release = self.held_generation()
        with patch.object(self.summaries.model, 'generate', side_effect=held):
            self.summaries.recover()
            self.assertTrue(entered.wait(3))
            self.client.post('/api/videos/summary-a/summary/cancel', headers=self.headers)
            release.set()
            self.worker.queue.join()
        self.assertEqual(self.summaries.status('summary-a')['status'], 'cancelled')
        self.assertFalse(self.summaries.status('summary-a')['available'])
        self.assertEqual(self.store.job('summary-a')['state'], 'completed')

    def test_text_save_during_generation_keeps_summary_current(self):
        """생성 도중 문구만 저장되면 결과는 그대로 현재 요약이고 저장한 자막도 그대로다."""
        original = self.summaries.model.generate

        def changed(*args):
            """원래 generate 로 답을 만든 직후 자막 문구를 저장해, 생성 도중 저장이 일어난 상황을 만든다."""
            value = original(*args)
            self.save_first_row('저장된 새로운 원문입니다.')
            return value

        with patch.object(self.summaries.model, 'generate', side_effect=changed):
            self.run_and_wait()
        value = self.summaries.status('summary-a')
        self.assertTrue(value['available'])
        self.assertEqual(value['freshness'], 'current')
        self.assertEqual(self.store.result('summary-a')['segments'][0]['saved_text'], '저장된 새로운 원문입니다.')

    def test_cancelled_request_is_regenerated_with_one_call_on_retry(self):
        """요약 요청 중 취소한 뒤 다시 하면 요청 한 번으로 완료된다(캐시 없음)."""
        held, entered, release = self.held_generation()
        with patch.object(self.summaries.model, 'generate', side_effect=held):
            self.summaries.recover()
            self.assertTrue(entered.wait(3))
            self.summaries.cancel('summary-a')
            release.set()
            self.worker.queue.join()
        self.assertEqual(self.summaries.status('summary-a')['status'], 'cancelled')
        self.summaries.model.calls.clear()
        self.summaries.request('summary-a')
        value = self.finish()['result']
        self.assertEqual(value['diagnostics']['generation_calls'], 1)
        self.assertEqual(len(self.summaries.model.calls), 1)

    def test_missing_resources_keep_request_pending_without_touching_stt(self):
        """모델이 없으면 MODEL_MISSING 으로 기다리고 영상 상태는 그대로, 모델이 생기면 끝난다."""
        unavailable = dict(available=False, reason='모델 없음')
        with patch.object(self.summaries.model, 'readiness', return_value=unavailable):
            self.summaries.recover()
            self.assertEqual(self.summaries.status('summary-a')['blocked_reason'], 'MODEL_MISSING')
        self.assertEqual(self.store.job('summary-a')['state'], 'completed')
        self.finish()

    def test_pending_request_for_old_revision_waits_and_is_superseded(self):
        """문구만 고친 뒤에도 옛 revision 의 pending 요청은 그대로 대기로 보이고, 새 요청이 오면 cancelled 로 대체된다."""
        unavailable = dict(available=False, reason='모델 없음')
        with patch.object(self.summaries.model, 'readiness', return_value=unavailable):
            self.summaries.recover()
            self.save_first_row('저장된 새로운 원문입니다.')
            value = self.summaries.status('summary-a')
            self.assertEqual(value['status'], 'queued')
            self.assertEqual(value['requested_source_revision'], 0)
            self.assertEqual(value['blocked_reason'], 'MODEL_MISSING')
            self.summaries.request('summary-a')
        with self.store.connection() as db:
            states = [(row['state'], row['source_revision']) for row in db.execute(
                "SELECT state,source_revision FROM summary_runs WHERE job_id='summary-a' ORDER BY summary_revision")]
        self.assertEqual(states, [('cancelled', 0), ('pending', 1)])
        value = self.finish()
        self.assertTrue(value['available'])
        self.assertEqual(value['source_revision'], 1)

    def test_running_summary_blocks_destructive_reset(self):
        """실행 중인 요약만 초기화를 '전체 요약' 사유로 막는다. 일시중지가 남긴 대기 요약은 막지 않는다."""
        with self.store.connection() as db:
            db.execute("UPDATE batches SET state='stopped' WHERE id=?", (self.bid,))
        with self.assertRaises(DomainError) as error:
            self.client.app.state.resetter.manifest(self.bid)
        self.assertNotIn('전체 요약', str(error.exception))  # 대기 요약은 통과, 테스트 업로드 경로에서 멈춘다
        with self.store.connection() as db:
            db.execute("UPDATE summary_runs SET state='running' WHERE state='pending'")
        with self.assertRaises(DomainError) as error:
            self.client.app.state.resetter.manifest(self.bid)
        self.assertIn('전체 요약', str(error.exception))

    def test_status_and_navigation_never_generate(self):
        """상태 조회를 여러 번 해도 모델 호출이 생기지 않는다."""
        before = list(self.summaries.model.calls)
        for _ in range(3):
            self.client.get('/api/videos/summary-a/summary')
        self.assertEqual(self.summaries.model.calls, before)

    def test_shutdown_recovery_resumes_running_snapshot(self):
        """running 으로 남은 요약은 재시작한 Summaries 가 이어서 끝낸다."""
        with self.store.connection() as db:
            db.execute("UPDATE summary_runs SET state='running'")
        self.replace_summaries()
        self.finish()

    def test_native_io_error_during_shutdown_is_queued_and_resumable(self):
        """종료 중 모델 프로세스 OSError 는 실패가 아니라 queued 이고, 재시작 뒤 끝난다."""
        def interrupted(check):
            """모델 시작(start) 대역. 종료 신호(stopping)를 켠 뒤 모델 프로세스가 끊긴 것처럼 OSError 를 낸다."""
            self.summaries.stopping.set()
            raise OSError('owned model stopped')

        with patch.object(self.summaries.model, 'start', side_effect=interrupted):
            self.run_and_wait()
        self.assertEqual(self.summaries.status('summary-a')['status'], 'queued')
        self.replace_summaries()
        self.finish()

    def test_pause_interrupts_running_summary_and_restart_resumes(self):
        """일시중지는 실행 중인 요약을 바로 끊어 queued 로 남기고 묶음을 stopped 로 확정한다. 재시작하면 끝난다."""
        with self.store.connection() as db:
            db.execute("UPDATE batches SET state='running' WHERE id=?", (self.bid,))

        def paused(check):
            """모델 시작(start) 대역. 묶음 일시중지를 요청·적용한 뒤 llama-server 가 닫힌 것처럼 OSError 를 낸다."""
            self.store.request_stop(self.bid)
            self.summaries.pause(self.bid)
            raise OSError('llama-server closed')   # 닫힌 서버로 보낸 요청이 실패하는 것과 같다

        with patch.object(self.summaries.model, 'start', side_effect=paused):
            self.run_and_wait()
        self.assertEqual(self.summaries.status('summary-a')['status'], 'queued')
        self.assertEqual(self.store.batch(self.bid)['state'], 'stopped')
        self.assertEqual(self.summaries.paused, set())
        with self.store.connection() as db:
            db.execute("UPDATE batches SET state='running' WHERE id=?", (self.bid,))   # 재시작
        self.finish()

    def test_stop_route_pauses_running_text_work(self):
        """일시중지 API 는 목차·요약 서비스의 pause 를 그 묶음 ID 로 부른다."""
        with self.store.connection() as db:
            db.execute("UPDATE batches SET state='running' WHERE id=?", (self.bid,))
        analyses = self.client.app.state.analyses
        with patch.object(self.summaries, 'pause') as summary_pause, \
                patch.object(analyses, 'pause') as analysis_pause:
            response = self.client.post(f'/api/batches/{self.bid}/stop', headers=self.headers)
        self.assertEqual(response.status_code, 200)
        summary_pause.assert_called_once_with(self.bid)
        analysis_pause.assert_called_once_with(self.bid)

    def test_failed_publication_is_retried_with_a_new_request(self):
        """게시 저장이 실패하면 STORAGE_FAILED, 다시 요청하면 요약을 다시 만들어 끝난다."""
        original = self.summaries._update

        def fail_publish(run_id, **values):
            """Summaries._update 대역. 완료(state='completed')로 게시하는 저장만 503 으로 실패시키고 나머지는 원래대로 저장한다."""
            if values.get('state') == 'completed':
                raise DomainError('격리된 저장 실패', 503)
            return original(run_id, **values)

        with patch.object(self.summaries, '_update', side_effect=fail_publish):
            self.run_and_wait()
        self.assertEqual(self.summaries.status('summary-a')['status'], 'failed')
        self.assertEqual(self.summaries.status('summary-a')['error_code'], 'STORAGE_FAILED')
        self.summaries.request('summary-a')
        self.finish()

    def test_other_stt_work_precedes_summary_and_embedding_is_not_required(self):
        """영상이 STT 대기 중이면 요약을 시작하지 않고, 요약에는 임베딩 모델이 필요 없다."""
        with self.store.connection() as db:
            db.execute("UPDATE jobs SET state='queued' WHERE id='summary-a'")
        self.run_and_wait()
        self.assertEqual(self.summaries.model.calls, [])
        with self.store.connection() as db:
            db.execute("UPDATE jobs SET state='completed' WHERE id='summary-a'")
        without_embedding = dict(available=True, embedding=dict(available=False))
        with patch.object(self.summaries.model, 'readiness', return_value=without_embedding):
            self.finish()
        self.assertEqual(self.summaries.model.embedding.calls, 0)

    def test_running_source_conflict_can_be_cancelled_and_refreshed(self):
        """생성 중인 요청만 갱신을 막는다. 취소한 뒤에는 저장한 revision 1 로 다시 만든다."""
        # 아직 시작하지 않은 요청은 새 요청에 대체되고, 이미 생성 중인 요청만 갱신을 막는다.
        held, entered, release = self.held_generation()
        with patch.object(self.summaries.model, 'generate', side_effect=held):
            self.summaries.recover()
            self.assertTrue(entered.wait(3))
            self.save_first_row('갱신한 원문입니다.')
            with self.assertRaises(DomainError):
                self.summaries.request('summary-a')
            self.summaries.cancel('summary-a')
            release.set()
            self.worker.queue.join()
        self.summaries.request('summary-a')
        self.assertEqual(self.finish()['result']['source_revision'], 1)

    def test_model_loading_failure_and_storage_recovery_preserve_stt(self):
        """모델 로딩 실패는 요약만 failed 로 만들고, storage_failed 는 STORAGE_FAILED 를 기록한다."""
        with patch.object(self.summaries.model, 'start', side_effect=DomainError('모델 로딩 실패', 503)):
            self.run_and_wait()
        self.assertEqual(self.summaries.status('summary-a')['status'], 'failed')
        self.assertEqual(self.store.job('summary-a')['state'], 'completed')
        with self.store.connection() as db:
            db.execute("UPDATE summary_runs SET state='queued'")
            run_id = db.execute('SELECT id FROM summary_runs').fetchone()['id']
        self.summaries.storage_failed(run_id)
        self.assertEqual(self.summaries.status('summary-a')['error_code'], 'STORAGE_FAILED')

    def test_concurrent_requests_share_one_active_run(self):
        """생성 중 동시에 온 두 요청은 같은 run_id 를 받고 모델 호출은 한 번뿐이다."""
        held, entered, release = self.held_generation(timeout=5)
        responses = []

        def post_request():
            """요약 POST 를 보내고 응답을 responses 에 모은다(스레드 두 개가 동시에 부른다)."""
            responses.append(self.client.post('/api/videos/summary-a/summary', headers=self.headers))

        with patch.object(self.summaries.model, 'generate', side_effect=held):
            self.summaries.recover()
            self.assertTrue(entered.wait(3))
            threads = [threading.Thread(target=post_request) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(3)
            release.set()
            self.worker.queue.join()
        self.assertEqual(len(responses), 2)
        self.assertTrue(all(response.status_code == 200 for response in responses))
        self.assertEqual(len({response.json()['run_id'] for response in responses}), 1)
        self.assertEqual(len(self.summaries.model.calls), 1)

    def test_title_only_change_marks_summary_and_workflow_stale(self):
        """목차 제목만 바뀌어도 요약은 stale, 묶음 workflow_completed 는 0, 새 요약의 chapter_hash 가 다르다."""
        old = self.finish()['result']

        def retitle(value):
            """최근 목차 결과의 첫 목차 제목만 바꾼다(소유 구간은 그대로)."""
            value['chapters'][0]['title'] = '장비 점검과 도구 정리'

        self.rewrite_latest_chapters(retitle)
        self.assertEqual(self.summaries.status('summary-a')['status'], 'stale')
        batch = self.client.get('/api/batches/' + self.bid).json()
        self.assertEqual(batch['workflow_completed'], 0)
        self.summaries.request('summary-a')
        fresh = self.finish()['result']
        self.assertNotEqual(old['diagnostics']['chapter_hash'], fresh['diagnostics']['chapter_hash'])

    def test_request_freezes_titles_before_execution_and_detects_later_changes(self):
        """요청 시점의 제목으로 프롬프트를 만들고, 그 뒤 바뀐 제목 때문에 결과는 최신이 아니다."""
        self.summaries.cancel('summary-a')
        with patch.object(self.worker, 'submit_summary'):
            requested = self.summaries.request('summary-a')

        def retitle(value):
            """첫 목차 제목을 바꾸고 바꾸기 전 제목을 돌려준다(프롬프트에 옛 제목이 들어갔는지 확인용)."""
            old_title = value['chapters'][0]['title']
            value['chapters'][0]['title'] = '새로 바뀐 목차 제목'
            return old_title

        old_title = self.rewrite_latest_chapters(retitle)
        self.summaries.execute(requested['run_id'])
        self.assertIn(old_title, self.summaries.model.calls[0])
        self.assertNotIn('새로 바뀐 목차 제목', self.summaries.model.calls[0])
        self.assertFalse(self.summaries.status('summary-a')['available'])

    def test_changed_chapter_ownership_marks_completed_summary_stale(self):
        """목차 하나를 둘로 나누면(소유 구간 변경) 요약은 stale, 새 요약은 같은 revision·다른 chapter_hash."""
        old = self.finish()['result']

        def split_first_chapter(value):
            """자막 두 줄을 소유한 첫 목차를 한 줄씩 가진 두 목차(0~20초, 25초~)로 나눈다. 제목은 그대로 둔다."""
            original = value['chapters'][0]
            ids = original['owned_segment_ids']
            self.assertEqual(len(ids), 2)
            value['chapters'] = [
                dict(original, owned_segment_ids=ids[:1], source_segment_ids=ids[:1], end_ms=20000),
                dict(original, id='chapter-002', owned_segment_ids=ids[1:], source_segment_ids=ids[1:],
                     start_ms=25000),
            ]

        self.rewrite_latest_chapters(split_first_chapter)
        self.assertEqual(self.summaries.status('summary-a')['status'], 'stale')
        self.assertEqual(self.client.get('/api/batches/' + self.bid).json()['workflow_completed'], 0)
        self.summaries.request('summary-a')
        fresh = self.finish()['result']
        self.assertNotEqual(old['diagnostics']['chapter_hash'], fresh['diagnostics']['chapter_hash'])
        self.assertEqual(fresh['source_revision'], old['source_revision'])

    def test_status_exposes_summary_progress_without_internal_notes(self):
        """진행 중 상태는 summary 단계와 목차 개수를 보여 주되 내부 자료는 숨긴다."""
        original = self.summaries.model.generate
        seen = []

        def observe(*args):
            """generate 가 불린 순간(생성 진행 중)의 요약 상태를 seen 에 남긴 뒤 원래 generate 를 부른다."""
            seen.append(self.summaries.status('summary-a'))
            return original(*args)

        with patch.object(self.summaries.model, 'generate', side_effect=observe):
            self.finish()
        first = seen[0]
        self.assertEqual(first['phase'], 'summary')
        self.assertGreater(first['progress']['chapter_count'], 0)
        self.assertNotIn('chapter_notes', json.dumps(first))

    def test_missing_chapters_fails_summary_without_removing_subtitles(self):
        """목차 결과가 없으면 SUMMARY_CHAPTERS_REQUIRED 로 실패하고 자막은 그대로다."""
        before = self.store.result('summary-a')
        with self.store.connection() as db:
            db.execute("DELETE FROM analysis_runs WHERE job_id='summary-a'")
        self.run_and_wait()
        self.assertEqual(self.summaries.status('summary-a')['error_code'], 'SUMMARY_CHAPTERS_REQUIRED')
        self.assertEqual(self.store.result('summary-a'), before)

    def test_failed_chapters_release_summary_wait_reason(self):
        """목차 대기 중이면 CHAPTERS_REQUIRED, 목차가 실패하면 요약도 failed 이고 대기 사유는 지운다."""
        with self.store.connection() as db:
            db.execute("UPDATE analysis_runs SET state='queued' WHERE job_id='summary-a'")
        self.summaries.recover(enqueue=False)
        self.assertEqual(self.summaries.status('summary-a')['blocked_reason'], 'CHAPTERS_REQUIRED')
        with self.store.connection() as db:
            db.execute("UPDATE analysis_runs SET state='failed' WHERE job_id='summary-a'")
        self.summaries.recover(enqueue=False)
        result = self.summaries.status('summary-a')
        self.assertEqual(result['status'], 'failed')
        self.assertIsNone(result['blocked_reason'])


    # ---------------------------------------------------------------------------
    # 목차·전체 요약 수동 수정 (PUT /api/videos/{id}/overview)
    # ---------------------------------------------------------------------------

    def overview_body(self, **summary):
        """현재 목차 결과를 그대로 담은 수정 본문. summary 를 주면 전체 요약도 함께 보낸다."""
        result = self.client.get('/api/videos/summary-a/analysis').json()['result']
        body = dict(analysis_run_id=result['analysis_id'],
                    chapters=[dict(id=c['id'], title=c['title'], subtitle=c['subtitle'], summary=c['summary'])
                              for c in result['chapters']])
        if summary:
            body['summary'] = summary
        return body

    def put_overview(self, body):
        """PUT /api/videos/summary-a/overview 로 목차·요약 수정 본문을 보내고 응답을 돌려준다."""
        return self.client.put('/api/videos/summary-a/overview', json=body, headers=self.headers)

    def test_overview_edit_after_text_save_is_current_and_exported(self):
        """문구 저장 뒤 목차·요약을 고치면 둘 다 현재 결과이고, km101 에 고친 값과 지금 저장본 대본이 들어간다."""
        self.finish()
        self.save_first_row('저장된 새로운 원문입니다.')
        body = self.overview_body(summary='사람이 고친 전체 요약입니다.', tags=[' 안전 ', '안전', '보호구', ''])
        # 사람이 쓴 숫자·한자는 자막에 없어도 허용한다(생성 제목의 근거 검사는 하지 않는다).
        body['chapters'][0].update(title='2026년 安全 점검', subtitle=['첫 소제목', ' '], summary='고친 구간 요약')
        response = self.put_overview(body)
        self.assertEqual(response.status_code, 200, response.text)
        analysis = self.client.get('/api/videos/summary-a/analysis').json()
        self.assertEqual(analysis['freshness'], 'current')
        chapter = analysis['result']['chapters'][0]
        self.assertEqual((chapter['title'], chapter['subtitle'], chapter['summary']),
                         ('2026년 安全 점검', ['첫 소제목'], '고친 구간 요약'))
        self.assertEqual(analysis['result']['review_status'], 'user_edited')
        summary = self.summaries.status('summary-a')
        self.assertTrue(summary['available'])
        self.assertEqual((summary['result']['summary'], summary['result']['tags']),
                         ('사람이 고친 전체 요약입니다.', ['안전', '보호구']))
        self.assertEqual(self.client.get('/api/batches/' + self.bid).json()['workflow_completed'], 1)
        km101 = self.client.get('/api/videos/summary-a/analysis/download?format=km101').json()
        self.assertEqual(km101['summary_all_text'], '사람이 고친 전체 요약입니다.')
        self.assertEqual(km101['local'][0]['timeline_text'][0]['timeline_title'], '2026년 安全 점검')
        self.assertIn('저장된 새로운 원문입니다.', km101['local'][0]['full_script_correction'])

    def test_overview_edit_rejects_mismatch_blank_and_busy(self):
        """다른 결과 ID·목차 순서·빈 제목·생성 중 요청은 거절하고 저장된 값은 그대로다."""
        self.finish()
        body = self.overview_body()
        self.assertEqual(self.put_overview(dict(body, analysis_run_id='other')).status_code, 409)
        self.assertEqual(self.put_overview(dict(body, chapters=body['chapters'][:-1] + [
            dict(body['chapters'][-1], id='chapter-999')])).status_code, 409)
        blank = deepcopy(body)
        blank['chapters'][0]['title'] = '  '
        self.assertEqual(self.put_overview(blank).status_code, 400)
        self.summaries.request('summary-a')   # 이미 완료 → 새 요청이 생기지 않는다
        with self.store.connection() as db:
            db.execute("UPDATE summary_runs SET state='running' WHERE job_id='summary-a'")
        self.assertEqual(self.put_overview(body).status_code, 409)
        with self.store.connection() as db:
            titles = json.loads(db.execute("SELECT result FROM analysis_runs WHERE job_id='summary-a'").fetchone()[0])
        self.assertEqual(titles['review_status'], 'automatic_draft')

if __name__ == '__main__':
    unittest.main()
