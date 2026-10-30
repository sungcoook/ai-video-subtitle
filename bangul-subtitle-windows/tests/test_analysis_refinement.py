"""
test_analysis_refinement.py - 목차 경계 미세 조정(refine_boundaries)과 제목 범위 진단(title_scope) 계약.

무엇을 고정하나:
  1. 단위(unit) 경계 안쪽에 있는 도입 문장("자 그 다음 문제 ...")으로 경계를 옮기되, 이미 맞으면 그대로 둔다.
     앞·뒤 어느 쪽으로든 기존 자막 경계로만 옮기고, 반경·최소 길이를 넘는 이동은 막는다.
  2. 조정이 필요 없으면(목차 하나, 반경 0, 단위가 자막 하나) 임베딩을 부르지 않는다.
  3. 후보 수·문맥 길이에 상한이 있고 같은 문장을 두 번 인코딩하지 않는다. 보고서에 자막 본문을 남기지 않는다.
  4. 잘못된 벡터·취소는 삼키지 않는다. 설정은 지문에 들어가며 잘못된 설정은 거부한다.
  5. 맺음말을 피하는 것만으로 임의 이동을 정당화하지 않는다(needs_review 로 남김).
  6. 조정된 경계는 표시 시간만이 아니라 소유 구간·내보내기 시각에도 반영된다.
     임베딩 모델은 제목 모델을 시작하기 전에 닫는다(메모리 동시 점유 방지).
  7. 제목이 목차 뒤쪽에서만 언급되면 경계를 옮기지 않고 진단만 하며, 제목 보정은 한 번만 재시도한다.
왜: 원래 DP 경계는 "단위" 해상도라 강의의 실제 주제 전환 문장보다 몇 초 앞뒤로 어긋났다(관절 강의 사례).

가짜 객체: test_analysis_topics.Embedding·Model·source.
  context_units·segment_dp 를 patch 로 고정해 단위 구성과 DP 결과를 정해 놓고 조정 단계만 본다.
"""
from copy import deepcopy
from dataclasses import replace
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from backend.app.analysis_boundaries import BoundarySettings, boundary_fingerprint, detect_boundaries
from backend.app.analysis_compat import assemble, km101
from backend.app.analysis_exports import export_files
from backend.app.analysis_generation import title_chapters
from backend.app.analysis_refinement import _context, discourse, refine_boundaries, title_scope
from backend.app.analysis_topics import PIPELINE_V2, analyze
from backend.app.analysis_validation import validate_coverage
from backend.app.errors import DomainError, JobStopped
from test_analysis_topics import Embedding, Model, source


def fixture():
    """관절 강의를 줄인 10문장 입력. 세 단위 [0:3], [3:7], [7:] 로 나뉘고 실제 주제 전환은 s5 다.

    반환: (입력, 자막 목록, 단위 목록, 길이 제한을 끈 경계 설정)
    """
    sample = source([
        '관절의 정의입니다.', '연골 관절을 설명합니다.', '계속 설명합니다.',
        '유리 연골 결합은 약하다고', '좀 더 물렁하다고 생각하시면 되겠습니다.',
        '자 그 다음 문제 윤활관절입니다.', '윤활관절이 가장 흔한 유형입니다.',
        '윤활관절의 구조입니다.', '인대를 설명합니다.', '정리합니다.',
    ])
    rows = sample.segments
    units = [rows[:3], rows[3:7], rows[7:]]
    settings = BoundarySettings(min_chapter_ms=0, min_chapter_chars=1)
    return sample, rows, units, settings


def fixed_units_and_dp(units):
    """단위 구성과 DP 결과(단위 경계 [0,1,3])를 고정하는 patch 두 개를 묶는다."""
    return (patch('backend.app.analysis_boundaries.context_units', return_value=units),
            patch('backend.app.analysis_boundaries.segment_dp', return_value=([0, 1, 3], {})))


class RefinementTests(unittest.TestCase):
    def test_inside_unit_intro_is_selected_and_ownership_times_match(self):
        """단위 [3:7] 안의 도입 문장 s5 로 경계를 옮기고, 소유 구간과 시각이 맞는다."""
        sample, rows, units, settings = fixture()
        model = Embedding()
        bounds, report = refine_boundaries(rows, units, [0, 1, 3], model, lambda: None, settings)
        self.assertEqual(bounds, [0, 5, 10])
        self.assertEqual(model.calls, 1)
        self.assertEqual(report['adjustments'][0]['cue_id'], 's5')
        self.assertNotIn('text', json.dumps(report))
        chapters = [
            dict(owned_segment_ids=[row.id for row in rows[begin:end]],
                 start_ms=rows[begin].start_ms, end_ms=rows[end - 1].end_ms)
            for begin, end in zip(bounds, bounds[1:])
        ]
        validate_coverage(chapters, sample.segments)
        self.assertEqual(chapters[0]['end_ms'], rows[4].end_ms)

    def test_already_correct_intro_is_kept(self):
        """단위 경계가 이미 도입 문장에 있으면 kept 로 그대로 둔다."""
        _, rows, _, settings = fixture()
        units = [rows[:5], rows[5:7], rows[7:]]
        bounds, report = refine_boundaries(rows, units, [0, 1, 3], Embedding(), lambda: None, settings)
        self.assertEqual(bounds, [0, 5, 10])
        self.assertEqual(report['adjustments'][0]['status'], 'kept')

    def test_both_forward_and_backward_moves_use_existing_cues(self):
        """단위 경계가 도입 문장보다 뒤에 있으면 앞으로(음수 이동) 옮긴다."""
        _, rows, _, settings = fixture()
        units = [rows[:6], rows[6:8], rows[8:]]
        bounds, report = refine_boundaries(rows, units, [0, 1, 3], Embedding(), lambda: None, settings)
        self.assertEqual(bounds, [0, 5, 10])
        self.assertLess(report['adjustments'][0]['shift_ms'], 0)

    def test_radius_and_minimum_length_block_unsafe_moves(self):
        """반경이 너무 작거나 이동 후 목차가 최소 길이·글자 수보다 짧으면 옮기지 않는다."""
        _, rows, units, settings = fixture()
        for changed in (replace(settings, refine_radius_ms=1),
                        replace(settings, min_chapter_ms=55000),
                        replace(settings, min_chapter_chars=10000)):
            bounds, _ = refine_boundaries(rows, units, [0, 1, 3], Embedding(), lambda: None, changed)
            self.assertEqual(bounds, [0, 3, 10])

    def test_disabled_single_chapter_and_singleton_units_skip_embeddings(self):
        """목차 하나·반경 0·자막 하나짜리 단위면 임베딩 없이 not_needed 다."""
        _, rows, units, settings = fixture()
        cases = (
            (units, [0, 3], settings),
            (units, [0, 1, 3], replace(settings, refine_radius_ms=0)),
            ([(row,) for row in rows], [0, 3, 10], settings),
        )
        for case_units, unit_bounds, case_settings in cases:
            embedding = Embedding()
            _, report = refine_boundaries(rows, case_units, unit_bounds, embedding, lambda: None, case_settings)
            self.assertEqual(embedding.calls, 0)
            self.assertEqual(report['status'], 'not_needed')

    def test_candidate_count_context_size_and_dedup_are_bounded(self):
        """후보 2개 제한이면 인코딩 문장은 8개 이하·중복 없음, 문맥은 180자로 자른다."""
        _, rows, units, settings = fixture()
        embedding = Embedding()
        seen = []
        original = embedding.encode

        def encode(texts, check):
            seen.extend(texts)
            return original(texts, check)

        embedding.encode = encode
        _, report = refine_boundaries(rows, units, [0, 1, 2, 3], embedding, lambda: None,
                                      replace(settings, refine_max_candidates=2))
        self.assertLessEqual(len(seen), 8)
        self.assertEqual(len(seen), len(set(seen)))
        self.assertTrue(all(len(adjustment['candidates']) <= 2 for adjustment in report['adjustments']))
        long_rows = [SimpleNamespace(text='가' * 5000)]
        self.assertEqual(len(_context(long_rows, 0, 1, 180)), 180)
        self.assertEqual(len(_context(long_rows, 1, -1, 180)), 180)

    def test_invalid_vectors_and_cancellation_are_not_swallowed(self):
        """영벡터·NaN·차원 불일치·빈 결과는 EMBEDDING_INVALID, 취소(JobStopped)는 그대로 올라온다."""
        _, rows, units, settings = fixture()
        for vectors in ([[0, 0]], [[float('nan'), 0]], [[1], [1, 2]], []):
            with self.subTest(vectors=vectors), self.assertRaises(DomainError) as error:
                refine_boundaries(rows, units, [0, 1, 3], Embedding(vectors), lambda: None, settings)
            self.assertEqual(error.exception.code, 'EMBEDDING_INVALID')

        def stop():
            raise JobStopped()

        with self.assertRaises(JobStopped):
            refine_boundaries(rows, units, [0, 1, 3], Embedding(), stop, settings)

    def test_settings_are_fingerprinted_and_invalid_settings_rejected(self):
        """조정 설정 4개는 각각 지문을 바꾸고, 음수·1·0·NaN 같은 잘못된 값은 거부한다."""
        base = BoundarySettings()
        changed_values = dict(refine_radius_ms=20000, refine_max_candidates=6,
                              refine_context_chars=140, refine_min_gain=.5)
        for key, value in changed_values.items():
            self.assertNotEqual(boundary_fingerprint(base), boundary_fingerprint(replace(base, **{key: value})))
        invalid_values = dict(refine_radius_ms=-1, refine_max_candidates=1,
                              refine_context_chars=0, refine_min_gain=float('nan'))
        for key, value in invalid_values.items():
            with self.assertRaises(ValueError):
                replace(base, **{key: value})

    def test_avoiding_a_closing_does_not_justify_a_random_move(self):
        """도입 문장 없이 맺음말만 있으면 경계는 정하지만 needs_review 로 표시한다."""
        _, rows, _, settings = fixture()
        changed = list(rows)
        changed[5] = rows[5].model_copy(update={'text': '이렇게 살펴봤고요.'})
        changed[6] = rows[6].model_copy(update={'text': '고민됩니다 고민돼요.'})
        units = [changed[:5], changed[5:7], changed[7:]]
        bounds, report = refine_boundaries(changed, units, [0, 1, 3], Embedding(), lambda: None, settings)
        self.assertEqual(bounds, [0, 5, 10])
        self.assertTrue(report['needs_review'])

    def test_discourse_does_not_treat_closing_or_fragment_as_intro(self):
        """'자 그 다음'은 전환, 맺음말은 전환 아님, 한 글자 '그'는 조각으로 본다."""
        self.assertEqual(discourse('자 그 다음 문제 윤활관절입니다.')['transition'], 1)
        self.assertGreater(discourse('자 두 번째 연골 관절이 있습니다.')['transition'], 0)
        self.assertEqual(discourse('이렇게 살펴봤고요.')['transition'], 0)
        self.assertTrue(discourse('그')['fragment'])

    def test_detector_integrates_refined_ownership_not_only_display_time(self):
        """detect_boundaries 결과의 소유 구간과 진단 오프셋이 조정된 경계(s5)를 따른다."""
        sample, rows, units, settings = fixture()
        units_patch, dp_patch = fixed_units_and_dp(units)
        with units_patch, dp_patch:
            chapters, diagnostics = detect_boundaries(sample, Embedding(), lambda: None, settings)
        self.assertEqual(chapters[1]['owned_segment_ids'][0], 's5')
        self.assertEqual(chapters[1]['start_ms'], rows[5].start_ms)
        self.assertEqual(chapters[0]['owned_segment_ids'], [row.id for row in rows[:5]])
        self.assertEqual(diagnostics['selected_unit_offsets'], [1])
        self.assertEqual(diagnostics['selected_cue_offsets'], [5])

    def test_embedding_is_closed_before_title_start_and_exports_share_refined_time(self):
        """임베딩 → 임베딩 닫기 → 제목 모델 시작 순서이고, km101·TXT 시각이 조정된 50초다."""
        sample, _, units, settings = fixture()
        model = Model()
        model.boundary_settings = settings
        events = []
        encode = model.embedding.encode

        def counted(texts, check):
            events.append('encode')
            return encode(texts, check)

        model.embedding.encode = counted
        model.embedding.close = lambda: events.append('embedding-close')
        model.start = lambda check: events.append('title-start')
        units_patch, dp_patch = fixed_units_and_dp(units)
        with units_patch, dp_patch:
            payload = analyze(sample, model, lambda: None)
        self.assertEqual(events, ['encode', 'encode', 'embedding-close', 'title-start'])

        run = dict(id='test', analysis_revision=1, request_id='req', pipeline=PIPELINE_V2)
        result = assemble(sample, payload, run, {}, {})
        projected = km101(result, sample)
        files = export_files(result, projected)
        self.assertEqual(projected['local'][0]['timeline_text'][1]['timeline_start'], '00:00:50,000')
        text = next(data for name, data in files.items() if name.endswith('.목차.txt')).decode('utf-8-sig')
        self.assertIn('00:00:50.000', text)
        self.assertEqual(result['chapters'][1]['source_segment_ids'][0], 's5')


class TitleScopeTests(unittest.TestCase):
    def chapters(self, sample):
        """입력 전체를 소유하는 목차 하나."""
        return [dict(id='chapter-001', owned_segment_ids=[row.id for row in sample.segments],
                     start_ms=sample.segments[0].start_ms, end_ms=sample.segments[-1].end_ms)]

    def text_source(self):
        """'평면 관절'이 110초(12번째 문장)에야 처음 나오는 입력."""
        return source(['인대와 관절의 유형을 설명합니다.'] + ['관절의 구조를 설명합니다.'] * 10
                      + ['자 네 번째가 평면 관절입니다.', '평면 관절의 설명입니다.'])

    def title_model(self, titles, calls):
        """호출마다 titles(호출 번호 → (chapter_id, 제목))로 답하는 제목 모델을 만든다."""
        model = Model()

        def generate(prompt, schema, check):
            calls.append(prompt)
            chapter_id, title = titles(len(calls))
            return {'titles': [{'chapter_id': chapter_id, 'title': title}]}

        model.generate = generate
        return model

    def test_late_literal_title_is_diagnosed_without_moving_chapter(self):
        """뒤늦게 나온 제목은 needs_review, 앞에 나오면 anchored, 문자 그대로 없으면 no_literal_anchor."""
        sample = self.text_source()
        report = title_scope('평면 관절', sample.segments)
        self.assertTrue(report['needs_review'])
        self.assertEqual(report['first_mention_ms'], 110000)
        self.assertEqual(title_scope('인대', sample.segments)['status'], 'anchored')
        self.assertEqual(title_scope('다양한 관절의 특성', sample.segments)['status'], 'no_literal_anchor')

    def test_title_split_across_cues_has_original_first_timestamp(self):
        """두 자막에 걸쳐 나뉜 제목도 첫 자막 시각(0)으로 찾는다."""
        sample = source(['윤활', '관절을 설명합니다.'])
        self.assertEqual(title_scope('윤활 관절', sample.segments)['first_mention_ms'], 0)

    def test_bounded_title_repair_preserves_boundaries_and_reports_uncertainty(self):
        """좁은 첫 제목이면 범위 지시를 넣어 한 번 다시 묻고, 목차 경계는 바꾸지 않는다."""
        sample = self.text_source()
        chapters = self.chapters(sample)
        before = deepcopy(chapters)
        calls = []
        model = self.title_model(
            lambda count: ('chapter-001', '평면 관절' if count == 1 else '인대와 관절의 유형'), calls)
        report = []
        result = title_chapters(chapters, sample, model, lambda: None, report=report)
        self.assertEqual(chapters, before)
        self.assertEqual(len(calls), 2)
        self.assertEqual(result[0]['title'], '인대와 관절의 유형')
        self.assertTrue(report[0]['repair_attempted'])
        self.assertFalse(report[0]['needs_review'])
        self.assertIn('coverage_instruction', calls[1])

    def test_unchanged_narrow_title_stays_reviewable_without_infinite_retries(self):
        """보정해도 같은 좁은 제목이면 두 번에서 멈추고 needs_review 로 남긴다."""
        sample = self.text_source()
        calls = []
        model = self.title_model(lambda count: ('chapter-001', '평면 관절'), calls)
        report = []
        title_chapters(self.chapters(sample), sample, model, lambda: None, report=report)
        self.assertEqual(len(calls), 2)
        self.assertTrue(report[0]['needs_review'])

    def test_optional_invalid_repair_retains_valid_initial_title(self):
        """보정 응답의 id 가 틀리면 첫 제목을 유지하고 오류 코드를 보고한다."""
        sample = self.text_source()
        calls = []
        model = self.title_model(
            lambda count: ('chapter-001' if count == 1 else 'invented', '평면 관절'), calls)
        report = []
        result = title_chapters(self.chapters(sample), sample, model, lambda: None, report=report)
        self.assertEqual(result[0]['title'], '평면 관절')
        self.assertEqual(len(calls), 3)
        self.assertEqual(report[0]['repair_error_code'], 'TITLE_MAPPING_INVALID')

    def test_complete_checkpoint_preserves_title_diagnostics_and_skips_models(self):
        """완료 체크포인트에서 이어 하면 모델을 다시 부르지 않고 제목 진단이 같다."""
        sample = source(['안전 점검을 합니다.'])
        model = Model()
        saved = []
        result = analyze(sample, model, lambda: None,
                         save=lambda value, progress: saved.append(deepcopy(value)))
        with patch.object(model, 'start', side_effect=AssertionError('reload')), \
                patch.object(model.embedding, 'encode', side_effect=AssertionError('reload')):
            resumed = analyze(sample, model, lambda: None, checkpoint=saved[-1])
        self.assertEqual(json.loads(json.dumps(result['diagnostics'])), resumed['diagnostics'])


if __name__ == '__main__':
    unittest.main()
