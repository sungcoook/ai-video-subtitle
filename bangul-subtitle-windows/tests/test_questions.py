"""
test_questions.py - 목차별 문제 생성(question_generation·question_service)과 km101 문항 계약. 격리 SQLite·모델 대역만 쓴다.

무엇을 고정하나:
  1. 목차마다 요청 1회로 상·중·하 3문항을 받아 AIHub question_answer 항목(필드 순서·HH:MM:SS.mmm·answer 배열·
     fib_info 문자열·answer_level 4)으로 바꾼다. question_script 는 근거 줄의 원문 자막이다.
  2. 형식이 틀린 응답은 그 목차만 1회 다시 요청하고, 그래도 틀리면 그 목차는 빈 목록·실패 코드로 남는다.
     모든 목차가 실패하면 QUESTION_ALL_FAILED 다.
  3. 체크포인트에 끝난 목차가 있으면 그 목차는 다시 요청하지 않는다. 입력 해시가 다르면 처음부터 만든다.
  4. 내용 검증: 보기를 고정 시드로 섞고(번호를 가리키는 글이 있으면 안 섞음), 앞머리 금지어를 떼고, 중복·근거 불일치·
     다시 풀기 불일치를 verification='review'와 사유 코드로 표시한다. 걸린 문항은 지우지 않고 목차는 1회만 다시 만든다.
  5. 생성 범위 '문제 생성'(make_questions) 묶음은 STT 뒤 문제 요청이 등록되고, km101 timeline_text[i].question_answer
     가 상·중·하 3문항이다. 그보다 낮은 범위는 문제 요청이 없고 question_answer 가 빈 목록이다.
  6. 부정형 질문('옳지 않은 것' 등)은 다시 만들고 그래도 남으면 그 문항만 뺀다(셋 다면 QUESTION_NEGATIVE_ONLY).
     LoRA 어댑터(question_lora)가 두 번 다 부정형·중복을 내면 그 목차만 원래 모델로 한 번 더 만든다.
     문맥 한도를 넘는 목차는 요청하지 않고 QUESTION_INPUT_TOO_LONG 으로 비운다. 모델 해설은 묻지 않는다.
왜: 문항 JSON 은 나중에 AIHub 데이터와 비교하거나 LoRA 학습에 그대로 쓰므로 형식이 바뀌면 안 된다.

가짜 객체:
  question_answer·verdict·reply - 문항 응답과 다시 풀기 판정을 프롬프트에서 결정적으로 만드는 함수 대역.
  QuestionGenerationTests 의 모델 - test_analysis_topics.Model 의 generate 를 reply 로 바꾼 것(생성 함수 직접 시험).
  QuestionModel - test_summary.Model(목차·요약 대역)에 문제·다시 풀기 응답을 더한 앱용 대역(create_app 의 factory).
  어댑터 경로 시험은 model.question_lora 에 가짜 파일 이름을 넣어 '어댑터가 있는 모델'로 보이게만 한다.
실행(bangul-subtitle-windows 에서): .venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_questions.py"
  test_analysis_topics·test_summary 를 import 하므로 discover 형식으로 돌린다. 전체 검사는 scripts/test.ps1.
"""
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from backend.app.analysis_schema import QuestionAnswerEntry
from backend.app.config import Settings
from backend.app.errors import DomainError
from backend.app.main import create_app
from backend.app import question_generation
from backend.app.question_generation import SCHEMA, generate, rule_reasons, shuffle_choices, solve_reason
from test_analysis_topics import Model as PipelineModel, source
from test_summary import Model as AppModel

AIHUB_KEYS = ['question_script', 'image_description', 'audio_start_time', 'audio_end_time', 'question',
              'answer_1', 'answer_2', 'answer_3', 'answer_4', 'answer_5', 'answer', 'fib_info',
              'answer_level', 'question_level',
              'verification', 'verification_reasons']   # 뒤의 둘은 AIHub 에 없는 방울 추가 필드


def question_answer(prompt):
    """문제 스키마 응답 대역: 자막 줄 수 안에서 근거를 고르고 보기 5개가 다른 3문항을 돌려준다.

    보기는 '첫 자막 줄 + 난이도 + ?n개'다(근거 자막의 명사를 담아 근거 대조를 통과한다). 정답은 2번('??')이다.
    """
    lines = re.findall(r'^\[\d+\] (.*)$', prompt, re.M)
    return {key: dict(question=f'{key} 문제', choices=[f'{lines[0]} {key}' + '?' * n for n in range(1, 6)], answer=2,
                      kind='incorrect' if key == 'mid' else 'correct', evidence_start=1, evidence_end=len(lines))
            for key in ('high', 'mid', 'low')}


def verdict(prompt):
    """다시 풀기 응답 대역: 정답 보기('??'로 끝남)만 유형에 맞게 답한다(mid 는 옳지 않은 것 고르기라 정답만 false)."""
    choices = re.findall(r'^\d\. (.*)$', prompt.split('[보기]')[-1], re.M)
    return dict(fits=[(text.count('?') == 2) != ('mid 문제' in prompt) for text in choices])


def reply(prompt, schema, calls):
    """스키마를 보고 문항 또는 다시 풀기 판정을 돌려준다. calls 에는 문제 생성 요청만 남긴다."""
    if 'fits' in schema['properties']:
        return verdict(prompt)
    calls.append(prompt)
    return question_answer(prompt)


def answer_text(item):
    """AIHub 항목의 정답 보기 글."""
    return item[f"answer_{item['answer'][0]}"]


class QuestionModel(AppModel):
    """앱용 대역: 문제 스키마(high·mid·low)면 문항을, 그 밖은 요약·목차 대역으로 답한다."""

    def generate(self, prompt, schema, check):
        """문제 스키마(high) 또는 다시 풀기 스키마(fits)면 취소 검사 뒤 reply 로 답하고, 그 밖은 test_summary.Model 에 넘긴다."""
        if 'high' in schema['properties'] or 'fits' in schema['properties']:
            check()
            return reply(prompt, schema, self.calls)
        return super().generate(prompt, schema, check)


def chapters(sample):
    """자막 하나씩 소유하는 목차 목록."""
    return [dict(id=f'chapter-{index:03}', title=f'목차 {index}', subtitle=[], summary='',
                 owned_segment_ids=[row.id], start_ms=row.start_ms, end_ms=row.end_ms)
            for index, row in enumerate(sample.segments, 1)]


class QuestionGenerationTests(unittest.TestCase):
    """question_generation 의 생성(generate)·검증 함수(shuffle_choices·rule_reasons·solve_reason)를 앱·DB 없이 직접 검사한다."""

    def setUp(self):
        """자막 두 줄 합성 원문(source)과 목차 대역(test_analysis_topics.Model)을 만들고, 모든 요청에 reply 로 답하게 한다.

        calls 에는 문제 생성 요청만 쌓이므로 len(self.model.calls) 가 곧 문제 요청 횟수다(다시 풀기 요청은 세지 않음).
        """
        self.sample = source(['장비를 점검합니다.', '작업 후 도구 3개를 정리합니다.'])
        self.model = PipelineModel()
        self.model.generate = lambda prompt, schema, check: (check(), reply(prompt, schema, self.model.calls))[1]

    def answer_with(self, change):
        """문항 응답을 change(value, prompt) 로 고쳐 돌려주는 대역을 단다. 다시 풀기 요청은 기본 판정으로 답한다."""
        def respond(prompt, schema, check):
            """reply 로 기본 답을 만든 뒤 문항 요청일 때만 change(value, prompt) 로 고쳐 돌려준다."""
            value = reply(prompt, schema, self.model.calls)
            if 'high' in schema['properties']:
                change(value, prompt)
            return value
        self.model.generate = respond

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
        self.assertEqual((answer_text(first[0]), first[0]['answer_level'], first[0]['image_description']),
                         ('장비를 점검합니다. high??', 4, ''))
        self.assertEqual([(item['verification'], item['verification_reasons']) for item in first], [('passed', [])] * 3)
        self.assertEqual(value['diagnostics']['review_count'], 0)
        self.assertEqual([item['fib_info'] for item in first], ['false', 'true', 'false'])
        self.assertEqual(first[0]['question_script'], '장비를 점검합니다.')
        for item in first:
            QuestionAnswerEntry.model_validate_json(json.dumps(item))   # km101 처럼 JSON 으로 검증
        self.assertEqual(value['diagnostics']['question_count'], 6)
        self.assertEqual(value['diagnostics']['failed_chapters'], {})

    def test_fewer_choices_follow_aihub_and_answer_must_be_in_range(self):
        """AIHub 처럼 보기 2~5개: 하 2지는 answer_3~5 가 '' 이고 answer_level 1, 중 3지는 2. 보기 밖 정답은 형식 오류다."""
        def change(value, prompt):
            """중은 보기 3개, 하는 보기 2개로 줄이고, 둘째 목차('도구')의 하 정답만 보기 밖 번호(3)로 바꾼다."""
            value['mid']['choices'] = value['mid']['choices'][:3]
            value['low']['choices'] = value['low']['choices'][:2]
            if '도구' in prompt:
                value['low']['answer'] = 3   # 보기 2개인데 3번
        self.answer_with(change)
        value = generate(self.sample, self.model, lambda: None, chapters=chapters(self.sample))
        first = value['chapters'][0]['question_answer']
        self.assertEqual([item['answer_level'] for item in first], [4, 2, 1])
        self.assertEqual([first[2][f'answer_{n}'] for n in (3, 4, 5)], ['', '', ''])
        self.assertTrue(all(first[2][f'answer_{n}'] for n in (1, 2)))
        for item in first:
            QuestionAnswerEntry.model_validate_json(json.dumps(item))
        self.assertEqual(value['chapters'][1]['question_answer'], [])
        self.assertEqual(value['diagnostics']['failed_chapters'], {'chapter-002': 'OUTPUT_INVALID'})

    def test_invalid_output_retries_once_then_leaves_chapter_empty(self):
        """첫 목차만 늘 형식 오류면 그 목차는 2회 요청 뒤 빈 목록·OUTPUT_INVALID, 다음 목차는 정상이다."""
        def change(value, prompt):
            """첫 목차('장비')의 하 문항 보기 두 개를 같게 만들어 늘 형식 오류가 나게 한다."""
            if '장비' in prompt:
                value['low']['choices'][1] = value['low']['choices'][0]   # 같은 보기 두 개
        self.answer_with(change)
        value = generate(self.sample, self.model, lambda: None, chapters=chapters(self.sample))
        self.assertEqual(len(self.model.calls), 3)
        self.assertEqual(value['chapters'][0]['question_answer'], [])
        self.assertEqual(len(value['chapters'][1]['question_answer']), 3)
        self.assertEqual(value['diagnostics']['failed_chapters'], {'chapter-001': 'OUTPUT_INVALID'})

    def test_choice_numbers_are_stripped_before_duplicate_check(self):
        """보기 앞 자기 번호('1. ', '2번: ')는 떼고 본문 숫자는 남긴다. 번호만 다른 같은 보기는 형식 오류다(실측 2026-11-13)."""
        def change(value, prompt):
            """상 문항 보기에 여러 번호 형식을 붙이고, 첫 목차의 하 문항은 번호만 다른 같은 보기 5개로 만든다."""
            value['high']['choices'] = ['1. 109 번호', '2번: 둘', '3) 셋', '④ 넷', '5 다섯']
            if '장비' in prompt:
                value['low']['choices'] = [f'{n}. 같은 보기' for n in range(1, 6)]
        self.answer_with(change)
        value = generate(self.sample, self.model, lambda: None, chapters=chapters(self.sample))
        self.assertEqual(value['diagnostics']['failed_chapters'], {'chapter-001': 'OUTPUT_INVALID'})
        high = value['chapters'][1]['question_answer'][0]
        self.assertEqual(sorted(high[f'answer_{n}'] for n in range(1, 6)), sorted(['109 번호', '둘', '셋', '넷', '5 다섯']))
        self.assertEqual(answer_text(high), '둘')   # 섞어도 정답 번호는 같은 보기를 가리킨다

    def test_no_model_explanation_is_requested(self):
        """모델 해설은 묻지 않는다(2026-11-16 사용자 지시). 스키마·프롬프트에 해설이 없고, 질문이 보기 번호를 가리키면 섞지 않는다."""
        self.answer_with(lambda value, prompt: value['high'].update(question='2번과 같은 뜻은?'))
        value = generate(self.sample, self.model, lambda: None, chapters=chapters(self.sample))
        self.assertNotIn('explanation', SCHEMA['properties']['high']['properties'])
        self.assertNotIn('해설', self.model.calls[0])
        high = value['chapters'][0]['question_answer'][0]
        self.assertEqual(high['answer'], [2])
        self.assertEqual(value['diagnostics']['unshuffled_count'], 2)   # 목차 2개의 high 문항

    def test_shuffle_is_seeded_and_reaches_every_position(self):
        """같은 시드는 같은 순서, 시드가 달라지면 정답이 1~5번 모두에 놓인다. 정답 글은 그대로다."""
        item = dict(question='질문', choices=['가', '나', '다', '라', '마'], answer=1)
        self.assertEqual(shuffle_choices(item, 'seed'), shuffle_choices(item, 'seed'))
        positions = set()
        for seed in range(60):
            mixed, changed = shuffle_choices(item, f'seed-{seed}')
            self.assertTrue(changed)
            self.assertEqual(mixed['choices'][mixed['answer'] - 1], '가')
            positions.add(mixed['answer'])
        self.assertEqual(positions, {1, 2, 3, 4, 5})
        self.assertEqual(shuffle_choices(dict(item, choices=['가', '나', '①과 같다', '라', '마']), 'seed'),
                         (dict(item, choices=['가', '나', '①과 같다', '라', '마']), False))

    def test_leading_banned_phrase_is_stripped_and_inner_one_is_flagged(self):
        """문장 앞 금지어는 떼어 통과시키고, 문장 중간에 남은 금지어는 지우지 않고 '확인 필요'로 표시한다."""
        def change(value, prompt):
            """상·중 질문 앞에 금지어('강의에서'·'강의자가')를, 하 질문 중간에 금지어('자막에 따르면')를 넣는다."""
            value['high']['question'] = '강의에서 high 문제'
            value['mid']['question'] = '강의자가 mid 문제'
            value['low']['question'] = 'low 문제는 자막에 따르면 무엇인가'
        self.answer_with(change)
        first = generate(self.sample, self.model, lambda: None, chapters=chapters(self.sample))['chapters'][0]['question_answer']
        self.assertEqual((first[0]['question'], first[0]['verification']), ('high 문제', 'passed'))
        self.assertEqual((first[1]['question'], first[1]['verification']), ('mid 문제', 'passed'))
        self.assertEqual((first[2]['verification'], first[2]['verification_reasons']), ('review', ['banned_phrase']))

    def test_rule_checks_flag_duplicates_and_answers_missing_from_evidence(self):
        """질문이 거의 같은 두 문항은 둘 다 중복이다. 정답 명사가 근거에 없으면 표시하고, 옳지 않은 것 고르기는 나머지 보기를 본다.
        부정형 질문 문구는 negative_question 이다(v6 부터 만들지 않는다)."""
        lines = self.sample.segments[:1]   # '장비를 점검합니다.'
        base = dict(evidence_start=1, evidence_end=1, answer=1, kind='correct')
        aligned = ['장비 점검', '장비 점검 방법', '점검 장비', '장비의 점검', '점검할 장비']
        items = [dict(base, question='작업 전에 무엇을 점검합니까?', choices=aligned),
                 dict(base, question='작업 전에 무엇을 점검합니까', choices=['도구 정리', *aligned[1:]]),
                 dict(base, question='옳지 않은 것은 어느 것인가', kind='incorrect', choices=['도구 보관', *aligned[1:]]),
                 dict(base, question='장비와 무관한 보기 고르기', kind='incorrect', choices=['장비', '도구', '청소', '정리', '보관'])]
        self.assertEqual(rule_reasons(items, lines),
                         [['duplicate_question'], ['duplicate_question', 'evidence_mismatch'], ['negative_question'],
                          ['evidence_mismatch']])

    def test_solving_again_names_mismatch_multiple_and_missing_answers(self):
        """다시 풀기: 유형에 맞는 보기가 하나이고 정답과 같으면 통과, 아니면 사유 코드. 읽지 못한 응답은 verify_failed 다."""
        lines = self.sample.segments[:1]
        item = dict(question='질문', choices=['가', '나', '다', '라', '마'], answer=2, kind='correct',
                    evidence_start=1, evidence_end=1)

        def solve(flags, **change):
            """item 을 change 로 고쳐 solve_reason 에 넘기고, 모델 대역은 flags 를 fits 로 답한다. 다시 풀기 프롬프트 형식도 함께 확인한다."""
            prompts = []
            result = solve_reason(dict(item, **change), lines,
                                  lambda prompt: (prompts.append(prompt), dict(fits=flags))[1])
            self.assertIn('[자막]\n장비를 점검합니다.', prompts[0])
            self.assertNotIn('정답', prompts[0])   # 기록된 정답은 알려 주지 않는다
            return result
        self.assertIsNone(solve([False, True, False, False, False]))
        self.assertEqual(solve([True, False, False, False, False]), 'answer_mismatch')
        self.assertEqual(solve([True, True, False, False, False]), 'multiple_answers')
        self.assertEqual(solve([False] * 5), 'no_answer')
        self.assertIsNone(solve([True, False, True, True, True], kind='incorrect'))
        self.assertEqual(solve([True] * 5, kind='incorrect'), 'no_answer')
        self.assertEqual(solve_reason(item, lines, lambda prompt: dict(fits=[True, 'yes'])), 'verify_failed')

    def test_failed_solve_regenerates_once_and_keeps_flagged_items(self):
        """다시 풀기에서 늘 복수 정답이 나오는 목차는 1회만 다시 만들고, 문항 3개를 지우지 않고 사유와 함께 남긴다."""
        def respond(prompt, schema, check):
            """첫 목차 하 문항의 다시 풀기에만 보기 5개 모두 맞다고 답해(복수 정답) 검증에 걸리게 한다."""
            value = reply(prompt, schema, self.model.calls)
            if 'fits' in schema['properties'] and '장비' in prompt and 'low 문제' in prompt:
                return dict(fits=[True] * 5)
            return value
        self.model.generate = respond
        value = generate(self.sample, self.model, lambda: None, chapters=chapters(self.sample))
        self.assertEqual(len(self.model.calls), 3)   # 첫 목차 2회 + 둘째 목차 1회
        first = value['chapters'][0]['question_answer']
        self.assertEqual([(item['verification'], item['verification_reasons']) for item in first],
                         [('passed', []), ('passed', []), ('review', ['multiple_answers'])])
        diagnostics = value['diagnostics']
        self.assertEqual((diagnostics['review_count'], diagnostics['review_reasons'], diagnostics['regenerated_chapters'],
                          diagnostics['failed_chapters']), (1, {'multiple_answers': 1}, ['chapter-001'], {}))
        self.assertEqual(sum(diagnostics['answer_positions'].values()), 6)

    def test_negative_questions_are_regenerated_then_dropped(self):
        """'포함되지 않는 것' 같은 부정형 질문은 다시 만들고, 그래도 남으면 그 문항만 뺀다(2026-11-17 사용자 지시).
        세 문항 모두 부정형이면 목차는 비고 사유 코드가 남는다. 스키마는 kind 를 correct 로만 받는다."""
        self.assertEqual(SCHEMA['properties']['mid']['properties']['kind']['enum'], ['correct'])
        negative = '정수장에서 발생하는 배출수에 포함되지 않는 것은 무엇인가요?'

        def change(value, prompt):
            """첫 목차의 중 문항을 부정형 질문으로 바꾼다(kind 는 correct 로 둬 스키마는 통과한다)."""
            if '장비' in prompt:
                value['mid'].update(question=negative, kind='correct')
        self.answer_with(change)
        value = generate(self.sample, self.model, lambda: None, chapters=chapters(self.sample))
        self.assertEqual(len(self.model.calls), 3)   # 첫 목차 2회(부정형이라 다시 만듦) + 둘째 목차 1회
        first = value['chapters'][0]['question_answer']
        self.assertEqual([item['question_level'] for item in first], ['상', '하'])
        self.assertEqual(value['diagnostics']['negative_dropped'], 1)
        self.assertEqual(value['diagnostics']['failed_chapters'], {})

        def all_negative(value, prompt):
            """첫 목차의 세 문항을 모두 부정형 질문으로 바꾼다."""
            if '장비' in prompt:
                for key in ('high', 'mid', 'low'):
                    value[key].update(question=f'{key} 중 옳지 않은 설명은 무엇인가요?', kind='correct')
        self.model.calls.clear()
        self.answer_with(all_negative)
        value = generate(self.sample, self.model, lambda: None, chapters=chapters(self.sample))
        self.assertEqual(value['chapters'][0]['question_answer'], [])
        self.assertEqual(value['diagnostics']['failed_chapters'], {'chapter-001': 'QUESTION_NEGATIVE_ONLY'})

    def test_adapter_negative_questions_fall_back_to_base_model_once(self):
        """어댑터가 두 번 다 부정형을 내면 원래 모델로 한 번 더 만들어 세 문항을 채운다(GPU 실측 2026-11-17)."""
        def respond(prompt, schema, check):
            """첫 목차의 처음 두 문항 요청(어댑터 1회 + 재시도 1회)에만 중 문항을 부정형으로 바꾼다. 세 번째(원래 모델)는 정상이다."""
            value = reply(prompt, schema, self.model.calls)
            if 'high' in schema['properties'] and '장비' in prompt and len(self.model.calls) <= 2:
                value['mid'].update(question='장비 점검에 포함되지 않는 것은?', kind='correct')
            return value
        self.model.generate = respond
        self.model.question_lora = 'question-lora.gguf'
        value = generate(self.sample, self.model, lambda: None, chapters=chapters(self.sample))
        self.assertEqual(len(self.model.calls), 4)   # 첫 목차 어댑터 2회 + 원래 모델 1회 + 둘째 목차 1회
        self.assertEqual(len(value['chapters'][0]['question_answer']), 3)
        self.assertEqual((value['diagnostics']['fallback_chapters'], value['diagnostics']['negative_dropped']),
                         (['chapter-001'], 0))

    def test_negative_wording_is_recognized(self):
        """NEGATIVE 정규식은 부정어 뒤에 '것·설명' 등이 오는 고르기 질문만 잡고, 이유·방법을 묻는 질문 속 부정어는 잡지 않는다."""
        for text in ('옳지 않은 것은?', '전문 분야가 아닌 것은 무엇인가요?', '포함되지 않는 것은?', '틀린 설명은?',
                     '가장 거리가 먼 것은?'):
            self.assertTrue(question_generation.NEGATIVE.search(text), text)
        for text in ('다음 중 옳은 것은?', '점검하지 않는 이유는 무엇인가요?', '잘못된 습관을 고치는 방법은?'):
            self.assertIsNone(question_generation.NEGATIVE.search(text), text)

    def test_adapter_duplicates_fall_back_to_base_model_once(self):
        """어댑터가 두 번 다 같은 질문을 되풀이하면 그 목차만 원래 모델로 한 번 더 만든다. 어댑터가 없으면 2회로 끝난다."""
        def respond(prompt, schema, check):
            """첫 목차의 처음 두 문항 요청에만 중·하 질문을 상 질문과 같게 만들어 중복이 나게 한다."""
            value = reply(prompt, schema, self.model.calls)
            if 'high' in schema['properties'] and '장비' in prompt and len(self.model.calls) <= 2:
                for key in ('mid', 'low'):
                    value[key]['question'] = value['high']['question']
            return value
        self.model.generate = respond
        self.model.question_lora = 'question-lora.gguf'
        value = generate(self.sample, self.model, lambda: None, chapters=chapters(self.sample))
        self.assertEqual(len(self.model.calls), 4)   # 첫 목차 어댑터 2회 + 원래 모델 1회 + 둘째 목차 1회
        first = value['chapters'][0]['question_answer']
        self.assertFalse(any('duplicate_question' in item['verification_reasons'] for item in first))
        self.assertEqual(value['diagnostics']['fallback_chapters'], ['chapter-001'])
        self.model.calls.clear()
        self.model.question_lora = None
        value = generate(self.sample, self.model, lambda: None, chapters=chapters(self.sample))
        self.assertEqual(len(self.model.calls), 3)
        self.assertEqual(value['diagnostics']['fallback_chapters'], [])

    def test_items_made_before_verification_still_validate(self):
        """검증 도입 전에 저장된 문항(verification 없음)도 km101 계약을 통과하고 빈 검증 값으로 나간다."""
        old = dict(question_script='장비를 점검합니다.', image_description='', audio_start_time='00:00:00.000',
                   audio_end_time='00:00:09.000', question='질문', answer_1='가', answer_2='나', answer_3='다',
                   answer_4='라', answer_5='마', answer=[2], fib_info='false', answer_level=4, question_level='상')
        entry = QuestionAnswerEntry.model_validate_json(json.dumps(old)).model_dump()
        self.assertEqual((entry['verification'], entry['verification_reasons']), ('', ()))

    def test_all_chapters_failing_is_a_coded_failure(self):
        """근거 줄 번호가 범위를 벗어나는 응답만 오면 QUESTION_ALL_FAILED 다."""
        self.answer_with(lambda value, prompt: value['high'].update(evidence_end=99))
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
    """문제 생성 범위(make_questions)에 따른 요청 등록과 km101 JSON 의 question_answer 를 실제 앱(TestClient)으로 검사한다."""

    def setUp(self):
        """목차·요약·문제 모델을 QuestionModel 로 둔 실제 앱을 임시 작업 폴더로 띄우고, 디코딩하지 않는 가짜 영상 파일을 둔다."""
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
            self.assertEqual({item['verification'] for item in chapter['question_answer']}, {'passed'})
        status = self.client.app.state.questions.status('ask-a')
        self.assertTrue(status['available'], status)

    def test_old_results_lose_the_dropped_explanation_in_json(self):
        """2026-11-14~16 에 만든 문항(explanation 저장됨)도 km101 JSON 에는 해설 없이 근거 자막만 나간다."""
        made = question_generation.to_aihub
        with mock.patch.object(question_generation, 'to_aihub',
                               lambda *args, **kwargs: dict(made(*args, **kwargs), explanation='옛 해설이다.')):
            data = self.process('ask-old', 'c', make_questions=True)
        items = [item for chapter in data['local'][0]['timeline_text'] for item in chapter['question_answer']]
        self.assertTrue(items)
        self.assertTrue(all(list(item) == AIHUB_KEYS and item['question_script'] for item in items))

    def test_lower_scope_has_no_question_request_and_empty_lists(self):
        """기본 범위(내용 요약) 묶음은 문제 요청이 없고 question_answer 는 빈 목록이다."""
        data = self.process('plain-a', 'b')
        self.assertTrue(all(chapter['question_answer'] == [] for chapter in data['local'][0]['timeline_text']))
        with self.store.connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM question_runs").fetchone()[0], 0)


if __name__ == '__main__':
    unittest.main()
