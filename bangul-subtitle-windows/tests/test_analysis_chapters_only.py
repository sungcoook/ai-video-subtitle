"""
test_analysis_chapters_only.py - 목차 결과는 목차·제목·소제목·구간 요약까지이고, 전체 요약·키워드는 요약 작업의 몫이라는 계약.

무엇을 고정하나:
  1. analyze 는 PLAN·LABEL 요청만 보내고(전체 요약 단계 없음) 결과에는 summary·tags·keywords 가 없다.
  2. 완료 체크포인트에서는 임베딩도 모델 start 도 필요 없다.
  3. km101 투영은 reference 결과 파일과 같은 키·순서를 가지며, 요약이 아직 없으면 summary_all_text 는 ''·tag_all_text 는 [] 다.
  4. 내보내기 파일 4개 중 TXT 에는 소제목·구간 요약이 들어가고, native JSON 에는 전체 요약·키워드가 없다.
"""
from copy import deepcopy
import unittest
from unittest.mock import patch

from backend.app.analysis_compat import assemble, validate_result, km101
from backend.app.analysis_topics import analyze, ANALYSIS_KIND, PIPELINE_V2
from backend.app.analysis_exports import export_files
from test_analysis_topics import Model, source

KM101_TOP = ['tag_all_text', 'summary_all_text', 'error_message', 'local']
KM101_LOCAL = ['contents_text', 'timeline_text', 'input_key', 'input_name', 'tag_text', 'timestamp_script',
               'timestamp_script_correction', 'full_script', 'full_script_correction', 'summary',
               'ko2en_timestamp_script', 'ko2en_full_script', 'ko2en_summary']
KM101_TIMELINE = ['timeline_start', 'timeline_end', 'timeline_title', 'timeline_subtitle', 'timeline_summary']


class ChaptersOnlyTests(unittest.TestCase):
    def result(self):
        """목차 둘로 나뉘는 합성 영상의 조립된 결과를 만든다."""
        sample = source(['전원 차단 확인 전에는 손을 넣으면 안 됩니다.', '작업 뒤 도구를 정리합니다.'])
        model = Model(split=True)
        run = dict(id='run', analysis_revision=1, request_id='req', pipeline=PIPELINE_V2)
        value = assemble(sample, analyze(sample, model, lambda: None), run, {}, {})
        return sample, model, value

    def test_only_plan_and_label_requests_even_when_source_contains_negative_conditions(self):
        """부정 조건이 있는 자막이라도 PLAN 한 번 + LABEL 한 번뿐이고 전체 요약 단계는 없다."""
        sample = source(['혼자 해결하려고 하지 마세요.', '도움을 요청합니다.'])
        model = Model()
        phases = []
        result = analyze(sample, model, lambda: None, phase=phases.append)
        self.assertEqual(len(model.calls), 2)
        self.assertIn('anchor_text', model.calls[0])
        self.assertIn('[구간 텍스트]', model.calls[1])
        self.assertTrue({'summary', 'summary_evidence', 'keywords', 'tags'}.isdisjoint(result))
        self.assertNotIn('summary', phases)
        self.assertEqual(result['analysis_kind'], ANALYSIS_KIND)

    def test_complete_checkpoint_needs_no_embedding_or_model_start(self):
        """완료 체크포인트에서는 모델 start 를 부르면 실패하도록 막아도 결과가 나온다."""
        sample = source(['장비를 점검합니다.'])
        states = []
        analyze(sample, Model(), lambda: None,
                save=lambda state, progress: states.append(deepcopy(state)))
        resumed = Model()
        with patch.object(resumed, 'start', side_effect=AssertionError('unnecessary model start')):
            result = analyze(sample, resumed, lambda: None, checkpoint=states[-1])
        self.assertEqual(resumed.calls, [])
        self.assertEqual(resumed.embedding.calls, 0)
        self.assertEqual(len(result['chapters']), 1)

    def test_km101_projection_matches_reference_file_shape(self):
        """km101 투영은 reference km101.json 과 키·순서가 같고, 요약이 없으면 빈 값이며, 있으면 요약·태그가 채워진다."""
        sample, _, result = self.result()
        validate_result(result, sample)
        self.assertEqual(result['schema_version'], 5)
        projected = km101(result, sample)
        self.assertEqual(list(projected), KM101_TOP)
        self.assertEqual(list(projected['local'][0]), KM101_LOCAL)
        self.assertEqual(list(projected['local'][0]['timeline_text'][0]), KM101_TIMELINE)
        self.assertEqual(projected['tag_all_text'], [])
        self.assertEqual(projected['summary_all_text'], '')
        self.assertEqual(projected['error_message'], '')
        local = projected['local'][0]
        self.assertEqual(local['tag_text'], [])
        self.assertEqual(local['summary'], '')
        self.assertEqual((local['ko2en_summary'], local['ko2en_full_script'], local['ko2en_timestamp_script']), ('', '', ''))
        self.assertEqual(local['timeline_text'][0]['timeline_subtitle'], ['점검 절차', '정리 절차'])
        self.assertIn('손을', local['timeline_text'][0]['timeline_summary'])
        self.assertEqual(local['contents_text'][0]['subtitle'], local['timeline_text'][0]['timeline_subtitle'])

        with_summary = km101(result, sample, summary=dict(summary='전체 요약 문단.', tags=['전원', '정리']))
        self.assertEqual(with_summary['tag_all_text'], ['전원', '정리'])
        self.assertEqual(with_summary['summary_all_text'], '전체 요약 문단.')
        self.assertEqual(with_summary['local'][0]['tag_text'], ['전원', '정리'])
        self.assertEqual(with_summary['local'][0]['summary'], '전체 요약 문단.')

    def test_exports_carry_chapter_labels_but_no_whole_summary(self):
        """내보내기 파일 4개: TXT 에는 소제목·구간 요약, native JSON 에는 전체 요약·키워드 없음, km101 은 BOM·들여쓰기 4."""
        sample, _, result = self.result()
        files = export_files(result, km101(result, sample))
        self.assertEqual(len(files), 4)
        text = next(data for name, data in files.items() if name.endswith('.목차.txt')).decode('utf-8-sig')
        self.assertIn('[목차]', text)
        self.assertIn('   - 점검 절차', text)
        self.assertNotIn('[전체 요약]', text)
        native = next(data for name, data in files.items() if name.endswith('.analysis.json')).decode('utf-8')
        self.assertNotIn('"tags"', native)
        self.assertNotIn('"summary_all_text"', native)
        compat = next(data for name, data in files.items() if name.endswith('.km101.json'))
        self.assertTrue(compat.startswith(b'\xef\xbb\xbf'))
        self.assertIn(b'\n    "tag_all_text"', compat)


if __name__ == '__main__':
    unittest.main()
