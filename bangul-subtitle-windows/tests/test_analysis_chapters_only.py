"""
test_analysis_chapters_only.py - 현재 목차 결과(schema v4)는 요약을 만들지도, 검증·표시·내보내지도 않는다.

무엇을 고정하나:
  1. 목차 생성은 제목 요청 한 번만 보낸다(요약·축약 단계가 없다).
  2. 완료된 체크포인트로 이어 하면 임베딩도 모델 시작도 하지 않는다.
  3. 앞이 잘린 첫 자막("앞서 이야기하던...")은 제목 근거로 쓰지 않지만 소유 구간에는 남긴다.
  4. km101 투영·TXT·JSON 내보내기에 summary·keywords·tag_text 가 없다.
왜: 요약은 summary_service 가 따로 맡는다. 목차 결과에 요약이 다시 섞이면 두 결과의 갱신 시점이 엇갈린다.

가짜 객체: test_analysis_topics.Model(제목 모델 대역)과 source(합성 자막 입력)를 쓴다.
"""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from backend.app.analysis_topics import analyze, PIPELINE_V2
from backend.app.analysis_compat import assemble, validate_result, km101
from backend.app.analysis_exports import export_files
from test_analysis_topics import Model, source


class ChaptersOnlyTests(unittest.TestCase):
    def result(self):
        """목차 둘로 나뉘는 합성 영상의 조립된 결과를 만든다."""
        sample = source(['전원 차단 확인 전에는 손을 넣으면 안 됩니다.', '작업 뒤 도구를 정리합니다.'])
        model = Model(split=True)
        run = dict(id='run', analysis_revision=1, request_id='req', pipeline=PIPELINE_V2)
        value = assemble(sample, analyze(sample, model, lambda: None), run, {}, {})
        return sample, model, value

    def test_only_title_requests_even_when_source_contains_negative_conditions(self):
        """부정 조건이 있는 자막이라도 제목 요청 한 번만 보내고 요약 단계는 없다."""
        sample = source(['혼자 해결하려고 하지 마세요.', '도움을 요청합니다.'])
        model = Model()
        phases = []
        result = analyze(sample, model, lambda: None, phase=phases.append)
        self.assertEqual(len(model.calls), 1)
        self.assertIn('목차마다', model.calls[0])
        self.assertTrue({'summary', 'summary_evidence', 'keywords', 'fact_coverage'}.isdisjoint(result))
        self.assertNotIn('summary', phases)
        self.assertNotIn('reducing', phases)
        self.assertEqual(result['analysis_kind'], 'chapters_only')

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

    def test_clipped_opening_is_not_used_as_title_anchor_but_keeps_ownership(self):
        """잘린 첫 문장은 제목 프롬프트의 source_text 에서 빠지지만 목차 소유에는 남는다."""
        sample = source(['앞서 이야기하던 내용을...', '지금부터는 예방 실천 수칙을 알아보겠습니다.'])
        model = Model()
        result = analyze(sample, model, lambda: None)
        data = json.JSONDecoder().raw_decode(model.calls[0].split('자료:\n')[1])[0]
        self.assertNotIn(sample.segments[0].text, data[0]['source_text'])
        self.assertEqual(result['chapters'][0]['owned_segment_ids'], ['s0', 's1'])

    def test_new_native_projection_txt_and_json_have_no_summary_or_tags(self):
        """km101 투영과 내보내기 파일 4개 어디에도 요약·키워드·태그가 없다."""
        sample, _, result = self.result()
        validate_result(result, sample)
        self.assertEqual(result['schema_version'], 4)

        projected = km101(result, sample)
        self.assertEqual(projected['analysis_kind'], 'chapters_only')
        self.assertEqual(set(projected), {'schema_version', 'analysis_kind', 'error_message', 'local'})
        self.assertNotIn('summary', projected['local'][0])
        self.assertNotIn('tag_text', projected['local'][0])

        files = export_files(result, projected)
        self.assertEqual(len(files), 4)
        text = next(data for name, data in files.items() if name.endswith('.목차.txt')).decode('utf-8-sig')
        self.assertIn('[목차]', text)
        self.assertNotIn('[전체 요약]', text)
        self.assertNotIn('[키워드]', text)
        for name, data in files.items():
            if name.endswith('.json'):
                self.assertNotIn('"summary"', data.decode('utf-8'))
                self.assertNotIn('"keywords"', data.decode('utf-8'))


if __name__ == '__main__':
    unittest.main()
