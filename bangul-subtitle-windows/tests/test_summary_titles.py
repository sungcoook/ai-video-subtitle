"""Regressions for missing topics and source-changing small-model outputs."""
from copy import deepcopy
import unittest

from backend.app.errors import DomainError
from backend.app.summary_context import prepare_chapters
from backend.app.summary_generation import generate, sentence_count
from backend.app.summary_source import source_frames
from run_summary_quality import cases, dataset
from summary_fixtures import answer
from test_summary import PipelineModel


class TitleSummaryTests(unittest.TestCase):
    def test_short_korean_terms_such_as_value_column_and_row_remain_candidates(self):
        source, chapters = cases()['few']
        frames = source_frames(source, chapters, lambda: None)
        self.assertIn('빈 값이 있는 항목을 찾습니다.', {r['text'] for r in frames})

    def test_all_twelve_independent_topics_survive_sentence_merging(self):
        source, chapters = cases()['many']
        result = generate(source, PipelineModel(), lambda: None, chapters=chapters)
        self.assertTrue(3 <= sentence_count(result['summary']) <= 10)
        for row in source.segments:
            # Only the final parallel ending may change in the assembled text.
            self.assertIn(row.text.rsplit(' ', 1)[0], result['summary'])
        self.assertEqual({s for c in result['summary_evidence'][1:] for s in c['evidence_ids']},
                         {r.id for r in source.segments})

    def test_short_final_topic_is_not_displaced_by_repeated_long_first_topic(self):
        source, chapters = cases()['unequal']
        result = generate(source, PipelineModel(), lambda: None, chapters=chapters)
        self.assertIn('수정본과 분리해서 보관', result['summary'])
        self.assertIn(source.segments[-1].id, result['summary_evidence'][-1]['evidence_ids'])

    def test_missing_middle_slot_and_wrong_slot_source_are_bounded_failures(self):
        source, chapters = cases()['few']
        for wrong_slot in (False, True):
            model = PipelineModel(); calls = []
            def invalid(prompt, schema, check):
                calls.append(prompt); value = answer(prompt, schema)
                keys = list(value['selected'])
                if wrong_slot: value['selected'][keys[1]] = value['selected'][keys[0]][:1]
                else: del value['selected'][keys[1]]
                return value
            model.generate = invalid
            with self.assertRaises(DomainError): generate(source, model, lambda: None, chapters=chapters)
            self.assertEqual(len(calls), 2)

    def test_changed_title_invalidates_checkpoint_even_with_same_subtitles(self):
        source, chapters = cases()['few']; saved = []
        generate(source, PipelineModel(), lambda: None, chapters=chapters,
                 save=lambda value: saved.append(deepcopy(value)))
        changed = deepcopy(chapters); changed[1]['title'] = '표의 빈 값 확인'
        with self.assertRaises(DomainError) as error:
            generate(source, PipelineModel(), lambda: None, chapters=changed, checkpoint=saved[-1])
        self.assertEqual(error.exception.code, 'CHECKPOINT_INCOMPATIBLE')

    def test_introductory_topic_cannot_invent_new_concepts_either(self):
        source, chapters = cases()['few']; model = PipelineModel()
        def invented(prompt, schema, check):
            value = answer(prompt, schema); value['topics'] = ['자동 수집의 성능 향상']
            return value
        model.generate = invented
        with self.assertRaises(DomainError) as error: generate(source, model, lambda: None, chapters=chapters)
        self.assertEqual(error.exception.code, 'SUMMARY_TOPIC_INVALID')

    def test_unrelated_saved_title_cannot_introduce_unsupported_subject(self):
        source, chapters = cases()['few']; chapters[0]['title'] = '핵융합 설계'
        result = generate(source, PipelineModel(), lambda: None, chapters=chapters)
        self.assertNotIn('핵융합', result['summary'])

    def test_invalid_ownership_and_times_never_change_original_source(self):
        source, chapters = cases()['few']; before = source.model_dump_json()
        for defect in ('duplicate', 'missing', 'reverse', 'time'):
            bad = deepcopy(chapters)
            if defect == 'duplicate': bad[1]['owned_segment_ids'][0] = bad[0]['owned_segment_ids'][0]
            elif defect == 'missing': bad[1]['owned_segment_ids'].pop()
            elif defect == 'reverse': bad.reverse()
            else: bad[1]['start_ms'] += 1
            with self.subTest(defect=defect), self.assertRaises(DomainError): prepare_chapters(source, bad)
        self.assertEqual(source.model_dump_json(), before)

    def test_unpunctuated_finite_speech_is_reconstructed_without_nominal_rewrite(self):
        source, chapters = dataset([('원본 관리', ['자료는 출처에 따라 분류합니다 원본 파일은 별도로 보관합니다']),
                                    ('권한', ['공유 전에 접근 권한을 확인합니다'])])
        result = generate(source, PipelineModel(), lambda: None, chapters=chapters)
        self.assertIn('별도로 보관', result['summary'])
        self.assertIn('접근 권한', result['summary'])
        self.assertEqual(result['diagnostics']['generation_calls'], 1)

    def test_duplicate_sentences_keep_original_owners_in_evidence(self):
        source, chapters = dataset([('원본 보관', ['원본 파일을 따로 보관합니다.']),
                                    ('다시 확인', ['원본 파일을 따로 보관합니다.', '접근 권한을 확인합니다.'])])
        result = generate(source, PipelineModel(), lambda: None, chapters=chapters)
        self.assertEqual({i for c in result['summary_evidence'][1:] for i in c['evidence_ids']},
                         {r.id for r in source.segments})

    def test_repeated_allowed_model_choice_is_deduplicated_without_extra_call(self):
        source, chapters = cases()['few']; model = PipelineModel(); calls = []
        def repeated(prompt, schema, check):
            calls.append(prompt); value = answer(prompt, schema)
            for key, texts in value['selected'].items(): value['selected'][key] = texts[:2]+texts[:1]
            return value
        model.generate = repeated
        result = generate(source, model, lambda: None, chapters=chapters)
        self.assertEqual(len(calls), 1)
        self.assertEqual(result['summary'].count('자료는 출처에 따라'), 1)

    def test_instruction_scope_and_stop_statement_cannot_be_dropped(self):
        source, chapters = dataset([('작업 수칙', [
            '장비의 발열을 느낀다면 다음 수칙을 기억하고 실천해 주세요.',
            '첫 번째, 작업을 멈추세요.', '두 번째, 담당자에게 연락하세요.',
            '전원이 차단되기 전에는 덮개를 열면 안 됩니다.'])])
        model = PipelineModel()
        def omit(prompt, schema, check):
            value = answer(prompt, schema)
            for key in value['selected']: value['selected'][key] = ['두 번째, 담당자에게 연락하세요.']
            return value
        model.generate = omit
        result = generate(source, model, lambda: None, chapters=chapters)
        self.assertIn('발열을 느낀다면', result['summary'])
        self.assertIn('작업을 멈추세요', result['summary'])
        self.assertIn('열면 안', result['summary'])

    def test_ambiguous_nominal_only_input_does_not_publish_raw_noun_chain(self):
        source, chapters = cases()['noisy']; before = source.model_dump_json(); model = PipelineModel()
        with self.assertRaises(DomainError) as error: generate(source, model, lambda: None, chapters=chapters)
        self.assertEqual(error.exception.code, 'SUMMARY_SENTENCE_INVALID')
        self.assertEqual(model.calls, [])
        self.assertEqual(source.model_dump_json(), before)

    def test_insufficient_source_is_explicit_failure_not_padded_summary(self):
        source, chapters = dataset([('자료 관리', ['원본 파일을 따로 보관합니다.'])])
        with self.assertRaises(DomainError) as error: generate(source, PipelineModel(), lambda: None, chapters=chapters)
        self.assertEqual(error.exception.code, 'SUMMARY_INCOMPLETE')

    def test_ordinal_is_not_stripped_from_substantive_first_step_sentence(self):
        source, chapters = dataset([('작업 순서', ['첫 번째 절차만 먼저 확인합니다.', '두 번째 절차는 나중에 진행합니다.'])])
        result = generate(source, PipelineModel(), lambda: None, chapters=chapters)
        self.assertIn('첫 번째 절차만', result['summary'])


if __name__ == '__main__': unittest.main()
