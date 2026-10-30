"""
test_summary_titles.py - 목차 계층을 따르는 요약 생성(목차별 메모 → 계층 축약 → 최종 종합)과 기술적 실패 계약.

무엇을 고정하나:
  1. 모든 목차의 메모를 원래 순서대로 먼저 만들고 마지막에 한 번 종합한다. 메모 입력은 그 목차가 소유한 자막 전부다.
     내부 메모(chapter_notes)는 체크포인트에만 있고 결과에는 없으며, 입력 객체는 바뀌지 않는다.
  2. 문맥보다 긴 목차는 모든 글자를 나눠 읽은 뒤 조각 메모를 합친다(CHAPTER_INSTRUCTION).
  3. 메모가 많으면 순서를 지킨 계층 묶음(REDUCE_INSTRUCTION)으로 줄인다.
  4. 응답 구조 오류·빈 출력은 보완 재시도 없이 OUTPUT_INVALID/OUTPUT_EMPTY 로 멈춘다.
  5. 입출력 오류 진단은 어느 목차인지 알려 주되 원문·내부 문구를 담지 않는다. 체크포인트 저장 실패는 STORAGE_FAILED.
  6. 취소 후 재개하면 끝난 목차 메모를 재사용한다. 제목·입력·모델·파이프라인이 바뀌면 캐시를 쓰지 않는다.
  7. 소유 구간 중복·누락·역순·시간 불일치는 기술적 실패다. 호출 상한과 축약 정체는 반드시 끝난다.
왜: 긴 강의를 한 번에 넣으면 문맥을 넘는다. 계층 요약이 순서를 섞거나 끝나지 않으면 결과를 믿을 수 없다.

가짜 객체:
  test_summary.PipelineModel - summary_fixtures.answer 로 결정적으로 답하는 요약 모델 대역.
  여러 테스트가 generate 를 지역 함수로 바꿔 응답(빈 값·잘못된 구조·OSError)을 정한다.
  run_summary_quality.cases·dataset - 목차 수·길이·문장부호가 다른 합성 사례(few·many·unequal 등).
"""
from copy import deepcopy
from dataclasses import replace
import json
import unittest
from unittest.mock import patch

from backend.app.errors import DomainError
from backend.app.summary_context import prepare_chapters
from backend.app.summary_generation import (
    generate, INSTRUCTION, NOTE_INSTRUCTION, CHAPTER_INSTRUCTION, REDUCE_INSTRUCTION, POLICY,
)
from run_summary_quality import cases, dataset
from test_summary import PipelineModel


def rows(prompt):
    """프롬프트에 실린 자료 JSON 을 읽는다(최종 종합이면 '목차별 내부 요약:' 뒤, 아니면 '자료:' 뒤)."""
    marker = '목차별 내부 요약:\n' if prompt.startswith(INSTRUCTION) else '자료:\n'
    return json.loads(prompt.split(marker)[1])


def fixed_answer(model, text):
    """모든 요청에 스키마 첫 필드 = text 로 답하도록 model.generate 를 바꾼다."""
    def respond(prompt, schema, check):
        model.calls.append(prompt)
        return {next(iter(schema['properties'])): text}
    model.generate = respond


class TitleSummaryTests(unittest.TestCase):
    def test_all_chapters_precede_final_synthesis_in_original_order(self):
        """다섯 사례 모두 목차 메모가 원래 순서로 먼저 나오고, 마지막 종합 입력도 같은 순서다."""
        for name in ('few', 'many', 'unequal', 'unpunctuated', 'noisy'):
            source, chapters = cases()[name]
            model = PipelineModel()
            saved = []
            before = source.model_dump_json()
            result = generate(source, model, lambda: None, chapters=chapters,
                              save=lambda value: saved.append(deepcopy(value)))
            notes = [rows(prompt)[0] for prompt in model.calls if prompt.startswith(NOTE_INSTRUCTION)]
            self.assertEqual([note['id'] for note in notes], [chapter['id'] for chapter in chapters])
            for note, chapter in zip(notes, chapters):
                owned_text = '\n'.join(segment.text for segment in source.segments
                                       if segment.id in chapter['owned_segment_ids'])
                self.assertEqual(note['text'], owned_text)
            self.assertEqual([row['id'] for row in rows(model.calls[-1])], [chapter['id'] for chapter in chapters])
            self.assertEqual(result['diagnostics']['generation_calls'], len(chapters) + 1)
            self.assertEqual(len(saved[-1]['chapter_notes']), len(chapters))
            self.assertNotIn('chapter_notes', result)
            self.assertEqual(source.model_dump_json(), before)

    def test_long_chapter_visits_every_character_then_merges_its_parts(self):
        """문맥 1400토큰으로 줄이면 첫 목차를 조각으로 나눠 전부 읽고, 조각 메모를 합치는 요청이 생긴다."""
        source, chapters = dataset([('원본 보관', ['자료의 출처와 원본을 별도로 보관합니다.'] * 150),
                                    ('접근 권한', ['공유 대상의 접근 권한을 확인합니다.'])])
        model = PipelineModel()
        model.spec = replace(model.spec, context_tokens=1400, max_output_tokens=200)
        fixed_answer(model, '원본 파일을 보관하며 접근 권한을 확인합니다.')
        generate(source, model, lambda: None, chapters=chapters)
        parts = [rows(prompt)[0] for prompt in model.calls if prompt.startswith(NOTE_INSTRUCTION)]
        self.assertEqual(''.join(part['text'] for part in parts if part['id'] == chapters[0]['id']),
                         '\n'.join(segment.text for segment in source.segments[:-1]))
        self.assertEqual(parts[-1]['text'], source.segments[-1].text)
        self.assertTrue(any(prompt.startswith(CHAPTER_INSTRUCTION) for prompt in model.calls))

    def test_many_notes_use_ordered_hierarchical_groups(self):
        """긴 메모가 많으면 순서를 지킨 축약 묶음이 생기고 compression_levels 가 0 보다 크다."""
        source, chapters = cases()['many']
        model = PipelineModel()
        model.spec = replace(model.spec, context_tokens=1600, max_output_tokens=200)

        def response(prompt, schema, check):
            model.calls.append(prompt)
            if prompt.startswith(NOTE_INSTRUCTION):
                text = '요약 사실과 조건입니다. ' * 28
            else:
                text = '핵심 사실을 종합합니다.'
            return {next(iter(schema['properties'])): text}

        model.generate = response
        value = generate(source, model, lambda: None, chapters=chapters)
        groups = [rows(prompt) for prompt in model.calls if prompt.startswith(REDUCE_INSTRUCTION)]
        self.assertTrue(groups)
        self.assertEqual([row['id'] for group in groups for row in group], [chapter['id'] for chapter in chapters])
        self.assertGreater(value['diagnostics']['compression_levels'], 0)

    def test_technical_structure_and_empty_output_stop_without_repair(self):
        """모르는 필드·빈 문자열·숫자 응답은 한 번 호출로 OUTPUT_INVALID/OUTPUT_EMPTY 실패다."""
        source, chapters = cases()['few']
        cases_and_codes = (
            ({'wrong': 'a'}, 'OUTPUT_INVALID'),
            ({'note': ''}, 'OUTPUT_EMPTY'),
            ({'note': 3}, 'OUTPUT_INVALID'),
        )
        for output, code in cases_and_codes:
            model = PipelineModel()

            def respond(prompt, schema, check):
                model.calls.append(prompt)
                return output

            model.generate = respond
            with self.assertRaises(DomainError) as error:
                generate(source, model, lambda: None, chapters=chapters)
            self.assertEqual(error.exception.code, code)
            self.assertEqual(len(model.calls), 1)

    def test_io_error_diagnostics_identify_chapter_without_source_text(self):
        """OSError 진단 기록은 단계·목차 id 를 담고 재시도하지 않으며 오류 문구를 담지 않는다."""
        source, chapters = cases()['few']
        model = PipelineModel()
        records = []

        def broken(*args):
            raise OSError('private fixture I/O')

        model.generate = broken
        with self.assertRaises(OSError):
            generate(source, model, lambda: None, chapters=chapters, diagnostic=records.append)
        self.assertEqual(records[0]['stage'], 'chapter_summary')
        self.assertEqual(records[0]['chapter_id'], chapters[0]['id'])
        self.assertFalse(records[0]['retrying'])
        self.assertNotIn('private fixture', json.dumps(records))

    def test_checkpoint_write_failure_is_identified_as_storage_failure(self):
        """체크포인트 저장 OSError 는 STORAGE_FAILED 이고 진단 단계는 checkpoint_persistence 다."""
        source, chapters = cases()['few']
        records = []

        def broken(value):
            raise OSError('private storage fixture')

        with self.assertRaises(DomainError) as error:
            generate(source, PipelineModel(), lambda: None, chapters=chapters, save=broken,
                     diagnostic=records.append)
        self.assertEqual(error.exception.code, 'STORAGE_FAILED')
        self.assertEqual(records[-1]['stage'], 'checkpoint_persistence')
        self.assertNotIn('private storage fixture', json.dumps(records))

    def test_resume_after_cancellation_reuses_completed_chapter(self):
        """두 번째 목차에서 취소한 뒤 재개하면 첫 목차 메모를 캐시로 재사용한다."""
        source, chapters = cases()['few']
        model = PipelineModel()
        saved = []

        def progress(value):
            if value.get('chapter_index') == 2:
                raise InterruptedError()

        with self.assertRaises(InterruptedError):
            generate(source, model, lambda: None, chapters=chapters,
                     save=lambda value: saved.append(deepcopy(value)), progress=progress)
        self.assertEqual(len(model.calls), 1)
        resumed = PipelineModel()
        value = generate(source, resumed, lambda: None, chapters=chapters, checkpoint=saved[-1])
        self.assertEqual(len(resumed.calls), len(chapters))
        self.assertEqual(value['diagnostics']['cache_hits'], 1)

    def test_source_title_model_and_pipeline_changes_invalidate_cache(self):
        """제목·입력 revision·모델 지문·파이프라인 지문 중 하나라도 바뀌면 CHECKPOINT_INCOMPATIBLE 이다."""
        source, chapters = cases()['few']
        saved = []
        generate(source, PipelineModel(), lambda: None, chapters=chapters,
                 save=lambda value: saved.append(deepcopy(value)))
        for kind in ('title', 'source', 'model', 'pipeline'):
            case_source = source
            case_chapters = deepcopy(chapters)
            model = PipelineModel()
            checkpoint = deepcopy(saved[-1])
            if kind == 'title':
                case_chapters[0]['title'] = '다른 제목'
            elif kind == 'source':
                case_source = source.model_copy(update={
                    'source_revision': 1, 'source_kind': 'saved_revision', 'correction_state': 'saved_manual'})
            elif kind == 'model':
                model.fingerprint = 'changed-model'
            else:
                checkpoint['fingerprint'] = 'old-pipeline'
            with self.subTest(kind=kind), self.assertRaises(DomainError) as error:
                generate(case_source, model, lambda: None, chapters=case_chapters, checkpoint=checkpoint)
            self.assertEqual(error.exception.code, 'CHECKPOINT_INCOMPATIBLE')

    def test_invalid_ownership_and_times_remain_technical_failures(self):
        """소유 중복·누락·역순·시작 시각 불일치는 prepare_chapters 에서 거부한다."""
        source, chapters = cases()['few']
        for defect in ('duplicate', 'missing', 'reverse', 'time'):
            bad = deepcopy(chapters)
            if defect == 'duplicate':
                bad[1]['owned_segment_ids'][0] = bad[0]['owned_segment_ids'][0]
            elif defect == 'missing':
                bad[1]['owned_segment_ids'].pop()
            elif defect == 'reverse':
                bad.reverse()
            else:
                bad[1]['start_ms'] += 1
            with self.subTest(defect=defect), self.assertRaises(DomainError):
                prepare_chapters(source, bad)

    def test_request_limit_and_nonprogress_terminate(self):
        """호출 상한 1이면 SUMMARY_LIMIT, 줄지 않는 긴 응답이면 축약 정체·입력 과다로 끝난다."""
        source, chapters = cases()['many']
        model = PipelineModel()
        with patch('backend.app.summary_generation.POLICY', replace(POLICY, max_calls=1)):
            with self.assertRaises(DomainError) as error:
                generate(source, model, lambda: None, chapters=chapters)
        self.assertEqual(error.exception.code, 'SUMMARY_LIMIT')

        source, chapters = dataset([('자료 관리', ['원본을 확인합니다.'] * 100)])
        model = PipelineModel()
        model.spec = replace(model.spec, context_tokens=1400, max_output_tokens=200)

        def never_shorter(prompt, schema, check):
            return {next(iter(schema['properties'])): '자료의 원본을 확인합니다. ' * 500}

        model.generate = never_shorter
        with self.assertRaises(DomainError) as error:
            generate(source, model, lambda: None, chapters=chapters)
        self.assertIn(error.exception.code, ('SUMMARY_COMPRESSION_STALLED', 'SUMMARY_INPUT_TOO_LONG'))


if __name__ == '__main__':
    unittest.main()
