"""
test_analysis_projection.py - km101 투영(analysis_compat.km101)의 필드·시각·교정 대본 계약.

무엇을 고정하나:
  1. local 항목 하나·필드 13개(reference km101.json 과 같음), 목차와 타임라인의 제목·소제목이 같다, ko2en 은 빈 문자열.
  2. 시각은 초 단위 'HH:MM:SS'(ms 반올림)이며 1시간 넘는 값도 자리수가 맞는다.
  3. 저장된 revision 이면 원본·교정 대본이 따로 채워지고, 다른 revision 입력으로는 투영을 거부한다.
  4. 옛 schema(v4 이하) 결과는 SCHEMA_UPGRADE_REQUIRED 로 거부한다.
  5. 시간·소유 구간·전체 요약 섞임·해시를 위조하거나 필수 필드(subtitle)를 뺀 결과는 validate_result 가 거부한다.
왜: km101 JSON 은 reference 형식 그대로 외부에 넘기는 결과 파일이라, 필드 수·시각 형식이 바뀌면 받는 쪽이 깨진다.
가짜 객체: test_analysis_topics 의 Model 과 source. 앱·DB 는 쓰지 않는다.
실행(bangul-subtitle-windows 에서 .venv 의 Python 으로):
  python -B -m unittest discover -s tests -p "test_analysis_projection.py"   또는 전체 검사 scripts/test.ps1
"""
import copy   # 결과를 깊은 복사해 한 필드씩 위조한다
import unittest

from backend.app.analysis_compat import assemble, km101, validate_result   # 검사 대상: 결과 조립·km101 투영·결과 검증
from backend.app.analysis_topics import analyze, PIPELINE_V2   # 목차 파이프라인과 파이프라인 이름
from backend.app.analysis_schema import validate_source, clock_ms   # 입력 검증, 'HH:MM:SS' → ms 변환
from backend.app.errors import DomainError
from test_analysis_topics import Model, source   # 공용 가짜 목차 모델과 합성 입력 생성기


class ProjectionTests(unittest.TestCase):
    """조립된 목차 결과를 km101 로 투영한 모양과 validate_result 의 위조 거부를 본다."""

    def fixture(self, sample=None):
        """입력(기본: 두 문장)을 목차로 만들고 조립한 결과를 돌려준다. 비지 않은 자막이 둘 이상이면 나눈다."""
        sample = sample or source(['이상 시 작동하지 않는다.', '작업 후 정리한다.'])
        spoken = sum(bool(segment.text.strip()) for segment in sample.segments)
        model = Model(split=spoken > 1)
        run = dict(id='run', analysis_revision=1, request_id='request', pipeline=PIPELINE_V2)
        return sample, assemble(sample, analyze(sample, model, lambda: None), run, {}, {})

    def test_one_video_exact_fields_shared_titles_and_empty_ko2en(self):
        """local 항목 하나·필드 13개, 목차와 타임라인 제목·소제목 일치, ko2en 세 필드는 빈 문자열."""
        sample, result = self.fixture()
        value = km101(result, sample)
        self.assertEqual(len(value['local']), 1)
        self.assertEqual(len(value['local'][0]), 13)
        local = value['local'][0]
        self.assertEqual(local['input_key'], 'test')
        self.assertEqual(local['input_name'], '합성')
        self.assertEqual(local['timestamp_script_correction'], '')
        self.assertEqual(local['full_script_correction'], '')
        self.assertEqual(len(local['timeline_text']), 2)
        for content, timeline in zip(local['contents_text'], local['timeline_text']):
            self.assertEqual(content['main_title'], timeline['timeline_title'])
            self.assertEqual(content['subtitle'], timeline['timeline_subtitle'])
            self.assertIsInstance(timeline['timeline_summary'], str)
        self.assertEqual([local[key] for key in ('ko2en_timestamp_script', 'ko2en_full_script', 'ko2en_summary')],
                         ['', '', ''])
        self.assertIsInstance(local['tag_text'], list)

    def test_second_rounding_hour_and_gaps_roundtrip(self):
        """12.180초 → 00:00:12, 59.999초 → 00:01:00, 1시간 0.001초 → 01:00:00 처럼 초로 반올림한다."""
        value = source(['점검한다.', '정리한다.']).model_dump(mode='json')
        # 영상 길이 1시간 1초. 첫 자막 12.180~59.999초, 둘째 자막 1시간 0.001초~0.909초.
        value['media']['duration_ms'] = 3601000
        for key in ('segments', 'recognition_original'):
            value[key][0].update(start_ms=12180, end_ms=59999)
            value[key][1].update(start_ms=3600001, end_ms=3600909)
        sample, result = self.fixture(validate_source(value))
        timeline = km101(result, sample)['local'][0]['timeline_text']
        self.assertEqual(timeline[0]['timeline_start'], '00:00:12')
        self.assertEqual(timeline[0]['timeline_end'], '00:01:00')
        self.assertEqual(timeline[1]['timeline_start'], '01:00:00')
        self.assertEqual(clock_ms(timeline[1]['timeline_end']), 3601000)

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

    def test_chapter_result_has_no_whole_summary_and_old_versions_need_upgrade(self):
        """v5 결과에는 전체 요약·태그가 없고 목차에는 구간 요약이 있으며, v4 이하 결과는 SCHEMA_UPGRADE_REQUIRED 다."""
        sample, result = self.fixture()
        self.assertEqual(result['schema_version'], 5)
        self.assertNotIn('summary', result)
        self.assertNotIn('tags', result)
        self.assertIn('summary', result['chapters'][0])
        self.assertIn('subtitle', result['chapters'][0])
        for version in (1, 4):
            legacy = dict(schema_version=version, chapters=[dict(title='이전 제목')])
            with self.assertRaises(DomainError) as error:
                km101(legacy, sample)
            self.assertEqual(error.exception.code, 'SCHEMA_UPGRADE_REQUIRED')

    def test_mutated_time_ownership_summary_or_hash_rejected(self):
        """끝 시각·소유 구간·전체 요약 추가·해시 중 하나라도 바꾼 결과는 검증에서 거부한다."""
        sample, result = self.fixture()
        for key in ('time', 'ownership', 'summary', 'hash', 'fields'):
            value = copy.deepcopy(result)
            if key == 'time':
                value['chapters'][0]['end_ms'] += 1
            if key == 'ownership':
                value['chapters'][1]['owned_segment_ids'] = ['s0']
            if key == 'summary':
                value['summary'] = '다른 문구'
            if key == 'hash':
                value['snapshot_hash'] = 'f' * 64
            if key == 'fields':
                del value['chapters'][0]['subtitle']
            with self.subTest(key=key), self.assertRaises(DomainError):
                validate_result(value, sample)


if __name__ == '__main__':
    unittest.main()
