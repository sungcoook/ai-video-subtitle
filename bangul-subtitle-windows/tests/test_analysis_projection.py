import copy
import json
import unittest

from backend.app.analysis_compat import assemble,km101,native_v1,validate_result
from backend.app.analysis_topics import analyze,PIPELINE_V2
from backend.app.analysis_schema import validate_source,clock_ms
from backend.app.store import DomainError
from test_analysis_topics import Model,source


class ProjectionTests(unittest.TestCase):
    def fixture(self,s=None):
        s=s or source(['이상 시 작동하지 않는다.','작업 후 정리한다.'])
        model=Model(split=sum(bool(segment.text.strip()) for segment in s.segments)>1)
        return s,assemble(s,analyze(s,model,lambda:None),
            dict(id='run',analysis_revision=1,request_id='request',pipeline=PIPELINE_V2),{}, {})

    def test_one_video_exact_fields_shared_titles_and_original_scripts(self):
        s,result=self.fixture();value=km101(result,s)
        self.assertEqual(len(value['local']),1)
        self.assertEqual(len(value['local'][0]),8)
        local=value['local'][0]
        self.assertEqual(local['input_key'],'test')
        self.assertEqual(local['input_name'],'합성')
        self.assertEqual(local['timestamp_script_correction'],'')
        self.assertEqual(local['full_script_correction'],'')
        for a,b in zip(local['contents_text'],local['timeline_text']):
            self.assertEqual(a['main_title'],b['timeline_title'])
            self.assertEqual(a['subtitle'],b['timeline_subtitle'])
        encoded=json.dumps(value,ensure_ascii=False).encode('utf-8')
        self.assertFalse(encoded.startswith(b'\xef\xbb\xbf'))
        self.assertNotIn('ko2en',encoded.decode())

    def test_millisecond_hour_and_gaps_roundtrip(self):
        value=source(['점검한다.','정리한다.']).model_dump(mode='json')
        value['media']['duration_ms']=3601000
        for key in ('segments','recognition_original'):
            value[key][0].update(start_ms=12180,end_ms=59999)
            value[key][1].update(start_ms=3600001,end_ms=3600909)
        s,result=self.fixture(validate_source(value));timeline=km101(result,s)['local'][0]['timeline_text']
        self.assertEqual(clock_ms(timeline[0]['timeline_start']),12180)
        self.assertEqual(clock_ms(timeline[0]['timeline_end']),59999)
        self.assertEqual(timeline[1]['timeline_start'],'01:00:00,001')
        self.assertEqual(clock_ms(timeline[1]['timeline_end']),3600909)

    def test_saved_manual_only_correction_and_frozen_revision(self):
        value=source(['원본 점검한다.']).model_dump(mode='json')
        value.update(source_revision=1,source_kind='saved_revision',correction_state='saved_manual')
        value['segments'][0]['text']='수정 후 점검한다.'
        s,result=self.fixture(validate_source(value));local=km101(result,s)['local'][0]
        self.assertIn('원본',local['timestamp_script'])
        self.assertIn('수정 후',local['timestamp_script_correction'])
        value['source_revision']=2
        with self.assertRaises(DomainError):km101(result,validate_source(value))

    def test_new_schema_removes_summary_and_legacy_v1_stays_readable(self):
        s,result=self.fixture();native=native_v1(result)
        self.assertEqual(native['schema_version'],4)
        self.assertNotIn('summary',native)
        self.assertNotIn('keywords',native)
        self.assertNotIn('summary_all_text',km101(result,s))
        self.assertNotIn('summary',native['chapters'][0])
        self.assertTrue(all('timeline_summary' not in t for t in km101(result,s)['local'][0]['timeline_text']))
        legacy=dict(schema_version=1,chapters=[dict(title='이전 제목',summary='이전 구간 요약')])
        self.assertIs(native_v1(legacy),legacy)
        with self.assertRaises(DomainError) as error:km101(legacy,s)
        self.assertEqual(error.exception.code,'SCHEMA_UPGRADE_REQUIRED')

    def test_mutated_time_ownership_summary_or_hash_rejected(self):
        s,result=self.fixture()
        for key in ('time','ownership','summary','hash'):
            value=copy.deepcopy(result)
            if key=='time':value['chapters'][0]['end_ms']+=1
            if key=='ownership':value['chapters'][1]['owned_segment_ids']=['s0']
            if key=='summary':value['summary']='다른 문구'
            if key=='hash':value['snapshot_hash']='f'*64
            with self.subTest(key=key),self.assertRaises(DomainError):validate_result(value,s)

    def test_historical_v2_result_and_km101_keep_read_compatibility(self):
        from test_analysis_topics import topic
        from backend.app.analysis_validation import partition
        s,result=self.fixture(source(['안전 점검한다.']))
        chapter=partition(dict(chapters=[topic([dict(id='s0',text='안전 점검한다.')])]),s.segments)[0]
        chapter['id']='chapter-001';chapter['key_facts'][0]['id']='chapter-001-fact-01'
        result.update(schema_version=2,chapters=[chapter],summary=chapter['summary'],
            keywords=chapter['keyword_candidates'],summary_evidence=[dict(text=chapter['summary'],
                evidence_ids=['s0'],chapter_ids=['chapter-001'],fact_ids=['chapter-001-fact-01'])])
        validate_result(result,s)
        self.assertEqual(native_v1(result)['chapters'][0]['summary'],chapter['summary'])
        self.assertEqual(km101(result,s)['local'][0]['timeline_text'][0]['timeline_summary'],chapter['summary'])


if __name__=='__main__':unittest.main()
