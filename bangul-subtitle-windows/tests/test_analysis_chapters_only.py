"""Active v4 never generates, validates, displays or exports a summary."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from backend.app.analysis_topics import analyze, PIPELINE_V2
from backend.app.analysis_compat import assemble, validate_result, km101, native_v1
from backend.app.analysis_exports import export_files
from test_analysis_topics import Model, source


class ChaptersOnlyTests(unittest.TestCase):
    def result(self):
        s=source(['전원 차단 확인 전에는 손을 넣으면 안 됩니다.','작업 뒤 도구를 정리합니다.'])
        model=Model(split=True)
        value=assemble(s,analyze(s,model,lambda:None),
            dict(id='run',analysis_revision=1,request_id='req',pipeline=PIPELINE_V2),{}, {})
        return s,model,value

    def test_only_title_requests_even_when_source_contains_negative_conditions(self):
        s=source(['혼자 해결하려고 하지 마세요.','도움을 요청합니다.'])
        model=Model();phases=[]
        with patch('backend.app.analysis_generation.summary_conditions',side_effect=AssertionError('summary guard called')):
            result=analyze(s,model,lambda:None,phase=phases.append)
        self.assertEqual(len(model.calls),1)
        self.assertIn('목차마다',model.calls[0])
        self.assertTrue({'summary','summary_evidence','keywords','fact_coverage'}.isdisjoint(result))
        self.assertNotIn('summary',phases);self.assertNotIn('reducing',phases)
        self.assertEqual(result['analysis_kind'],'chapters_only')

    def test_complete_checkpoint_needs_no_embedding_or_model_start(self):
        s=source(['장비를 점검합니다.']);states=[]
        analyze(s,Model(),lambda:None,save=lambda state,p:states.append(deepcopy(state)))
        resumed=Model()
        with patch.object(resumed,'start',side_effect=AssertionError('unnecessary model start')):
            result=analyze(s,resumed,lambda:None,checkpoint=states[-1])
        self.assertEqual(resumed.calls,[]);self.assertEqual(resumed.embedding.calls,0)
        self.assertEqual(len(result['chapters']),1)

    def test_clipped_opening_is_not_used_as_title_anchor_but_keeps_ownership(self):
        s=source(['앞서 이야기하던 내용을...','지금부터는 예방 실천 수칙을 알아보겠습니다.'])
        model=Model()
        result=analyze(s,model,lambda:None)
        data=json.JSONDecoder().raw_decode(model.calls[0].split('자료:\n')[1])[0]
        self.assertNotIn(s.segments[0].text,data[0]['source_text'])
        self.assertEqual(result['chapters'][0]['owned_segment_ids'],['s0','s1'])

    def test_new_native_projection_txt_and_json_have_no_summary_or_tags(self):
        s,model,result=self.result()
        validate_result(result,s)
        self.assertEqual(native_v1(result)['schema_version'],4)
        projected=km101(result,s)
        self.assertEqual(projected['analysis_kind'],'chapters_only')
        self.assertEqual(set(projected),{'schema_version','analysis_kind','error_message','local'})
        self.assertNotIn('summary',projected['local'][0]);self.assertNotIn('tag_text',projected['local'][0])
        files=export_files(result,projected)
        self.assertEqual(len(files),4)
        text=next(v for n,v in files.items() if n.endswith('.목차.txt')).decode('utf-8-sig')
        self.assertIn('[목차]',text);self.assertNotIn('[전체 요약]',text);self.assertNotIn('[키워드]',text)
        for name,data in files.items():
            if name.endswith('.json'):
                self.assertNotIn('"summary"',data.decode('utf-8'))
                self.assertNotIn('"keywords"',data.decode('utf-8'))

    def test_v3_saved_result_still_validates_and_exports_its_historical_summary(self):
        s,model,result=self.result()
        legacy=deepcopy(result)
        legacy.pop('analysis_kind')
        legacy.update(schema_version=3,summary='작업 뒤 도구를 정리합니다.',
            summary_evidence=[dict(text='작업 뒤 도구를 정리합니다.',evidence_ids=['s1'])],
            keywords=[dict(text='도구',evidence_ids=['s1'])])
        validate_result(legacy,s)
        value=km101(legacy,s)
        self.assertEqual(value['summary_all_text'],legacy['summary'])
        self.assertEqual(value['local'][0]['summary'],legacy['summary'])


if __name__=='__main__':unittest.main()
