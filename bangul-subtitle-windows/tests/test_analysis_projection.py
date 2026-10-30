"""
test_analysis_projection.py - 목차 결과를 km101 JSON 으로 투영(projection)하는 계약.

무엇을 고정하나:
  1. 영상 하나당 local 항목 하나, 정확히 8개 필드. 목차(contents_text)와 타임라인(timeline_text)의 제목이 같다.
     km101 JSON 은 BOM 없이 UTF-8 이고, 번역(ko2en) 필드가 없다.
  2. 밀리초·1시간 넘는 시각·구간 사이 빈틈이 시각 문자열로 왕복해도 그대로다.
  3. 교정 대본(*_correction)은 사용자가 실제로 저장한 revision 에서만 채우고, 결과와 다른 revision 이면 거부한다.
  4. schema v4 결과에는 요약·키워드가 없고, v1 같은 옛 결과는 SCHEMA_UPGRADE_REQUIRED 로 거부한다.
  5. 시간·소유 구간·요약·해시를 위조한 결과는 validate_result 가 거부한다.
왜: km101 은 외부 시스템에 넘기는 고정 형식이다. 필드나 시각이 흔들리면 받는 쪽이 깨진다.

가짜 객체: test_analysis_topics.Model(제목 모델 대역)과 source(합성 자막 입력)를 쓴다.
"""
import copy
import json
import unittest

from backend.app.analysis_compat import assemble, km101, validate_result
from backend.app.analysis_topics import analyze, PIPELINE_V2
from backend.app.analysis_schema import validate_source, clock_ms
from backend.app.errors import DomainError
from test_analysis_topics import Model, source


class ProjectionTests(unittest.TestCase):
    def fixture(self, sample=None):
        """입력(기본: 두 문장)을 목차로 만들고 조립한 결과를 돌려준다. 비지 않은 자막이 둘 이상이면 나눈다."""
        sample = sample or source(['이상 시 작동하지 않는다.', '작업 후 정리한다.'])
        spoken = sum(bool(segment.text.strip()) for segment in sample.segments)
        model = Model(split=spoken > 1)
        run = dict(id='run', analysis_revision=1, request_id='request', pipeline=PIPELINE_V2)
        return sample, assemble(sample, analyze(sample, model, lambda: None), run, {}, {})

    def test_one_video_exact_fields_shared_titles_and_original_scripts(self):
        """local 항목 하나·필드 8개, 목차와 타임라인 제목 일치, BOM·ko2en 없음."""
        sample, result = self.fixture()
        value = km101(result, sample)
        self.assertEqual(len(value['local']), 1)
        self.assertEqual(len(value['local'][0]), 8)
        local = value['local'][0]
        self.assertEqual(local['input_key'], 'test')
        self.assertEqual(local['input_name'], '합성')
        self.assertEqual(local['timestamp_script_correction'], '')
        self.assertEqual(local['full_script_correction'], '')
        for content, timeline in zip(local['contents_text'], local['timeline_text']):
            self.assertEqual(content['main_title'], timeline['timeline_title'])
            self.assertEqual(content['subtitle'], timeline['timeline_subtitle'])
        encoded = json.dumps(value, ensure_ascii=False).encode('utf-8')
        self.assertFalse(encoded.startswith(b'\xef\xbb\xbf'))
        self.assertNotIn('ko2en', encoded.decode())

    def test_millisecond_hour_and_gaps_roundtrip(self):
        """12.180초, 59.999초, 1시간 0.001초 같은 경계 시각이 문자열 왕복 후에도 같다."""
        value = source(['점검한다.', '정리한다.']).model_dump(mode='json')
        value['media']['duration_ms'] = 3601000
        for key in ('segments', 'recognition_original'):
            value[key][0].update(start_ms=12180, end_ms=59999)
            value[key][1].update(start_ms=3600001, end_ms=3600909)
        sample, result = self.fixture(validate_source(value))
        timeline = km101(result, sample)['local'][0]['timeline_text']
        self.assertEqual(clock_ms(timeline[0]['timeline_start']), 12180)
        self.assertEqual(clock_ms(timeline[0]['timeline_end']), 59999)
        self.assertEqual(timeline[1]['timeline_start'], '01:00:00,001')
        self.assertEqual(clock_ms(timeline[1]['timeline_end']), 3600909)

    def test_saved_manual_only_correction_and_frozen_revision(self):
        """저장된 revision 이면 원본·교정 대본이 따로 채워지고, 다른 revision 입력으로는 투영을 거부한다."""
        value = source(['원본 점검한다.']).model_dump(mode='json')
        value.update(source_revision=1, source_kind='saved_revision', correction_state='saved_manual')
        value['segments'][0]['text'] = '수정 후 점검한다.'
        sample, result = self.fixture(validate_source(value))
        local = km101(result, sample)['local'][0]
        self.assertIn('원본', local['timestamp_script'])
        self.assertIn('수정 후', local['timestamp_script_correction'])
        value['source_revision'] = 2
        with self.assertRaises(DomainError):
            km101(result, validate_source(value))

    def test_new_schema_has_no_summary_and_old_versions_need_upgrade(self):
        """v4 결과·투영에 요약 필드가 없고, v1 결과는 SCHEMA_UPGRADE_REQUIRED 로 거부한다."""
        sample, result = self.fixture()
        self.assertEqual(result['schema_version'], 4)
        self.assertNotIn('summary', result)
        self.assertNotIn('keywords', result)
        self.assertNotIn('summary_all_text', km101(result, sample))
        self.assertNotIn('summary', result['chapters'][0])
        self.assertTrue(all('timeline_summary' not in item
                            for item in km101(result, sample)['local'][0]['timeline_text']))
        legacy = dict(schema_version=1, chapters=[dict(title='이전 제목', summary='이전 구간 요약')])
        with self.assertRaises(DomainError) as error:
            km101(legacy, sample)
        self.assertEqual(error.exception.code, 'SCHEMA_UPGRADE_REQUIRED')

    def test_mutated_time_ownership_summary_or_hash_rejected(self):
        """끝 시각·소유 구간·요약 추가·해시 중 하나라도 바꾼 결과는 검증에서 거부한다."""
        sample, result = self.fixture()
        for key in ('time', 'ownership', 'summary', 'hash'):
            value = copy.deepcopy(result)
            if key == 'time':
                value['chapters'][0]['end_ms'] += 1
            if key == 'ownership':
                value['chapters'][1]['owned_segment_ids'] = ['s0']
            if key == 'summary':
                value['summary'] = '다른 문구'
            if key == 'hash':
                value['snapshot_hash'] = 'f' * 64
            with self.subTest(key=key), self.assertRaises(DomainError):
                validate_result(value, sample)


if __name__ == '__main__':
    unittest.main()
