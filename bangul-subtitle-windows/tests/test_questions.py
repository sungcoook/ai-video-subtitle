"""
test_questions.py - 목차별 문제 생성(question_generation·question_service)과 km101 문항 계약. 격리 SQLite·모델 대역만 쓴다.

무엇을 고정하나:
  1. 목차마다 요청 1회로 상·중·하 3문항을 받아 AIHub question_answer 항목(필드 순서·HH:MM:SS.mmm·answer 배열·
     fib_info 문자열·answer_level 4)으로 바꾼다. question_script 는 근거 줄의 원문 자막이다.
  2. 형식이 틀린 응답은 그 목차만 1회 다시 요청하고, 그래도 틀리면 그 목차는 빈 목록·실패 코드로 남는다.
     모든 목차가 실패하면 QUESTION_ALL_FAILED 다.
  3. 체크포인트에 끝난 목차가 있으면 그 목차는 다시 요청하지 않는다. 입력 해시가 다르면 처음부터 만든다.
  4. 생성 범위 '문제 생성'(make_questions) 묶음은 STT 뒤 문제 요청이 등록되고, km101 timeline_text[i].question_answer
     가 상·중·하 3문항이다. 그보다 낮은 범위는 문제 요청이 없고 question_answer 가 빈 목록이다.
왜: 문항 JSON 은 나중에 AIHub 데이터와 비교하거나 LoRA 학습에 그대로 쓰므로 형식이 바뀌면 안 된다.
"""
import json
from pathlib import Path
import re
import tempfile
import unittest

from fastapi.testclient import TestClient

from backend.app.analysis_schema import QuestionAnswerEntry
from backend.app.config import Settings
from backend.app.errors import DomainError
from backend.app.main import create_app
from backend.app.question_generation import generate
from test_analysis_topics import Model as PipelineModel, source
from test_summary import Model as AppModel

AIHUB_KEYS = ['question_script', 'image_description', 'audio_start_time', 'audio_end_time', 'question',
              'answer_1', 'answer_2', 'answer_3', 'answer_4', 'answer_5', 'answer', 'fib_info',
              'answer_level', 'question_level', 'explanation']   # explanation(해설)만 AIHub 에 없는 방울 추가 필드


def question_answer(prompt):
    """문제 스키마 응답 대역: 자막 줄 수 안에서 근거를 고르고 보기 5개가 다른 3문항을 돌려준다."""
    count = len(re.findall(r'^\[\d+\] ', prompt, re.M))
    return {key: dict(question=f'{key} 문제', choices=[f'{key} 보기 {n}' for n in range(1, 6)], answer=2,
                      kind='incorrect' if key == 'mid' else 'correct', evidence_start=1, evidence_end=count,
                      explanation=f'{key} 해설이다.')
            for key in ('high', 'mid', 'low')}


class QuestionModel(AppModel):
    """앱용 대역: 문제 스키마(high·mid·low)면 문항을, 그 밖은 요약·목차 대역으로 답한다."""

    def generate(self, prompt, schema, check):
        if 'high' in schema['properties']:
            check()
            self.calls.append(prompt)
            return question_answer(prompt)
        return super().generate(prompt, schema, check)


def chapters(sample):
    """자막 하나씩 소유하는 목차 목록."""
    return [dict(id=f'chapter-{index:03}', title=f'목차 {index}', subtitle=[], summary='',
                 owned_segment_ids=[row.id], start_ms=row.start_ms, end_ms=row.end_ms)
            for index, row in enumerate(sample.segments, 1)]


class QuestionGenerationTests(unittest.TestCase):
    def setUp(self):
        self.sample = source(['장비를 점검합니다.', '작업 후 도구 3개를 정리합니다.'])
        self.model = PipelineModel()
        self.model.generate = lambda prompt, schema, check: (check(), self.model.calls.append(prompt),
                                                             question_answer(prompt))[2]

    def test_each_chapter_becomes_three_aihub_items_in_level_order(self):
        """목차당 요청 1회, 문항 3개(상·중·하)이고 필드 순서·값 형식이 AIHub 와 같다."""
        value = generate(self.sample, self.model, lambda: None, chapters=chapters(self.sample))
        self.assertEqual(len(self.model.calls), 2)
        self.assertIn('[1] 장비를 점검합니다.', self.model.calls[0])
        first = value['chapters'][0]['question_answer']
        self.assertEqual([item['question_level'] for item in first], ['상', '중', '하'])
        self.assertEqual(list(first[0]), AIHUB_KEYS)
        self.assertEqual((first[0]['audio_start_time'], first[0]['audio_end_time']), ('00:00:00.000', '00:00:09.000'))
        self.assertEqual(value['chapters'][1]['question_answer'][0]['audio_start_time'], '00:00:10.000')
        self.assertEqual((first[0]['answer'], first[0]['answer_level'], first[0]['image_description']), ([2], 4, ''))
        self.assertEqual([item['fib_info'] for item in first], ['false', 'true', 'false'])
        self.assertEqual(first[0]['question_script'], '장비를 점검합니다.')
        self.assertEqual(first[0]['explanation'], 'high 해설이다.')
        for item in first:
            QuestionAnswerEntry.model_validate_json(json.dumps(item))   # km101 처럼 JSON 으로 검증
        self.assertEqual(value['diagnostics']['question_count'], 6)
        self.assertEqual(value['diagnostics']['failed_chapters'], {})

    def test_invalid_output_retries_once_then_leaves_chapter_empty(self):
        """첫 목차만 늘 형식 오류면 그 목차는 2회 요청 뒤 빈 목록·OUTPUT_INVALID, 다음 목차는 정상이다."""
        def reply(prompt, schema, check):
            self.model.calls.append(prompt)
            value = question_answer(prompt)
            if '장비' in prompt:
                value['low']['choices'][1] = value['low']['choices'][0]   # 같은 보기 두 개
            return value
        self.model.generate = reply
        value = generate(self.sample, self.model, lambda: None, chapters=chapters(self.sample))
        self.assertEqual(len(self.model.calls), 3)
        self.assertEqual(value['chapters'][0]['question_answer'], [])
        self.assertEqual(len(value['chapters'][1]['question_answer']), 3)
        self.assertEqual(value['diagnostics']['failed_chapters'], {'chapter-001': 'OUTPUT_INVALID'})

    def test_choice_numbers_are_stripped_before_duplicate_check(self):
        """보기 앞 자기 번호('1. ', '2번: ')는 떼고 본문 숫자는 남긴다. 번호만 다른 같은 보기는 형식 오류다(실측 2026-11-13)."""
        def reply(prompt, schema, check):
            self.model.calls.append(prompt)
            value = question_answer(prompt)
            value['high']['choices'] = ['1. 109 번호', '2번: 둘', '3) 셋', '④ 넷', '5 다섯']
            if '장비' in prompt:
                value['low']['choices'] = [f'{n}. 같은 보기' for n in range(1, 6)]
            return value
        self.model.generate = reply
        value = generate(self.sample, self.model, lambda: None, chapters=chapters(self.sample))
        self.assertEqual(value['diagnostics']['failed_chapters'], {'chapter-001': 'OUTPUT_INVALID'})
        high = value['chapters'][1]['question_answer'][0]
        self.assertEqual([high[f'answer_{n}'] for n in range(1, 6)], ['109 번호', '둘', '셋', '넷', '5 다섯'])

    def test_explanation_is_tidied_and_required(self):
        """해설은 요약과 같은 해라체로 맞추고 지칭어 시작을 뗀다. 빈 해설(공백뿐)은 형식 오류로 그 목차를 비운다."""
        def reply(prompt, schema, check):
            value = question_answer(prompt)
            value['high']['explanation'] = '본 강의에서는 장비를 먼저 점검합니다. 그래서 2번이 정답입니다.'
            if '장비' in prompt:
                value['low']['explanation'] = '  '
            return value
        self.model.generate = reply
        value = generate(self.sample, self.model, lambda: None, chapters=chapters(self.sample))
        self.assertEqual(value['diagnostics']['failed_chapters'], {'chapter-001': 'OUTPUT_INVALID'})
        self.assertEqual(value['chapters'][1]['question_answer'][0]['explanation'],
                         '장비를 먼저 점검한다. 그래서 2번이 정답이다.')

    def test_items_made_before_explanations_still_validate(self):
        """해설 도입 전에 저장된 문항(explanation 없음)도 km101 계약을 통과하고 빈 해설로 나간다."""
        old = dict(question_script='장비를 점검합니다.', image_description='', audio_start_time='00:00:00.000',
                   audio_end_time='00:00:09.000', question='질문', answer_1='가', answer_2='나', answer_3='다',
                   answer_4='라', answer_5='마', answer=[2], fib_info='false', answer_level=4, question_level='상')
        self.assertEqual(QuestionAnswerEntry.model_validate_json(json.dumps(old)).model_dump()['explanation'], '')

    def test_all_chapters_failing_is_a_coded_failure(self):
        """근거 줄 번호가 범위를 벗어나는 응답만 오면 QUESTION_ALL_FAILED 다."""
        def reply(prompt, schema, check):
            value = question_answer(prompt)
            value['high']['evidence_end'] = 99
            return value
        self.model.generate = reply
        with self.assertRaises(DomainError) as error:
            generate(self.sample, self.model, lambda: None, chapters=chapters(self.sample))
        self.assertEqual(error.exception.code, 'QUESTION_ALL_FAILED')

    def test_too_long_chapter_is_skipped_without_request(self):
        """문맥 한도를 넘는 목차는 요청하지 않고 QUESTION_INPUT_TOO_LONG 으로 비운다."""
        self.model.token_count = lambda text: 10 ** 6 if '장비' in text else 10
        value = generate(self.sample, self.model, lambda: None, chapters=chapters(self.sample))
        self.assertEqual(len(self.model.calls), 1)
        self.assertEqual(value['diagnostics']['failed_chapters'], {'chapter-001': 'QUESTION_INPUT_TOO_LONG'})

    def test_checkpoint_resumes_finished_chapters_only_when_inputs_match(self):
        """저장된 체크포인트로 이어 하면 남은 목차만 요청하고, 목차가 바뀐 체크포인트는 버린다."""
        saved = []
        generate(self.sample, self.model, lambda: None, chapters=chapters(self.sample),
                 save=lambda value: saved.append(json.loads(json.dumps(value))))   # 서비스처럼 저장 시점 값을 고정
        partial = saved[0]   # 첫 목차만 끝난 상태
        self.model.calls.clear()
        value = generate(self.sample, self.model, lambda: None, chapters=chapters(self.sample), checkpoint=partial)
        self.assertEqual(len(self.model.calls), 1)
        self.assertEqual(len(value['chapters'][0]['question_answer']), 3)
        self.model.calls.clear()
        generate(self.sample, self.model, lambda: None, chapters=chapters(self.sample),
                 checkpoint=dict(partial, chapter_hash='other'))
        self.assertEqual(len(self.model.calls), 2)


class QuestionServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings = Settings(root=Path(self.temp.name))
        self.client = TestClient(create_app(self.settings, model_factory=lambda _: None,
                                            analysis_factory=QuestionModel, summary_factory=QuestionModel,
                                            summary_auto_enabled=True))
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))
        self.store = self.client.app.state.store
        self.worker = self.client.app.state.worker
        self.headers = {'X-Workspace-Token': self.client.get('/api/config').json()['token']}
        self.path = self.settings.root / 'synthetic.mp4'
        self.path.write_bytes(b'fixture')

    def process(self, job_id, digest, **scope):
        """영상 하나를 주어진 범위로 STT 완료 → 목차 → 요약 → 문제까지 실행하고 km101 JSON 을 돌려준다."""
        bid = self.store.register([dict(id=job_id, name=f'{job_id}.mp4', relative_path=f'{job_id}.mp4',
                                        path=self.path, digest=digest * 64, duration=60)])
        self.store.start(bid, 'turbo', **scope)
        self.store.complete(job_id, [dict(start=0, end=20, text='작업 전에 장비를 점검합니다.'),
                                     dict(start=25, end=50, text='작업 후에는 도구 3개를 정리합니다.')])
        self.store.finish_batch(bid)
        analyses = self.client.app.state.analyses
        for run_id in analyses.recover(job_id, enqueue=False):
            analyses.execute(run_id)
        self.client.app.state.summaries.recover()
        self.client.app.state.questions.recover()
        self.worker.queue.join()
        response = self.client.get(f'/api/videos/{job_id}/analysis/download?format=km101', headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_question_scope_fills_every_timeline_with_three_items(self):
        """make_questions 묶음은 문제 요청이 생기고, 모든 목차의 question_answer 가 상·중·하 3문항이다."""
        data = self.process('ask-a', 'a', make_questions=True)
        timeline = data['local'][0]['timeline_text']
        self.assertTrue(timeline)
        for chapter in timeline:
            self.assertEqual([item['question_level'] for item in chapter['question_answer']], ['상', '중', '하'])
            self.assertTrue(all(item['explanation'] for item in chapter['question_answer']))   # JSON 에 해설이 실린다
        status = self.client.app.state.questions.status('ask-a')
        self.assertTrue(status['available'], status)

    def test_lower_scope_has_no_question_request_and_empty_lists(self):
        """기본 범위(내용 요약) 묶음은 문제 요청이 없고 question_answer 는 빈 목록이다."""
        data = self.process('plain-a', 'b')
        self.assertTrue(all(chapter['question_answer'] == [] for chapter in data['local'][0]['timeline_text']))
        with self.store.connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM question_runs").fetchone()[0], 0)


if __name__ == '__main__':
    unittest.main()
