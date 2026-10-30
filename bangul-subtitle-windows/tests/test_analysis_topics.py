"""Harrier 경계 + Qwen 제목 파이프라인(analysis_topics.analyze)의 회귀 계약."""
from copy import deepcopy
from dataclasses import replace
import json
import math
import unittest
from types import SimpleNamespace

from backend.app.analysis_model_spec import DEFAULT_SPEC
from backend.app.analysis_schema import validate_source
from backend.app.analysis_topics import analyze, fingerprint
from backend.app.analysis_boundaries import BoundarySettings, detect_boundaries, context_units
from backend.app.analysis_validation import numbers, check_evidence
from backend.app.store import DomainError

def source(texts):
    return validate_source(dict(media=dict(job_id='test',filename='합성.mp4',sha256='0'*64,duration_ms=len(texts)*10000),
        source_revision=0,source_kind='stt_initial',correction_state='not_saved',
        segments=[dict(id=f's{i}',start_ms=i*10000,end_ms=i*10000+9000,text=t) for i,t in enumerate(texts)],
        recognition_original=[dict(sequence=n+1,start_ms=i*10000,end_ms=i*10000+9000,text=t) for n,(i,t) in enumerate((i,t) for i,t in enumerate(texts) if t.strip())]))


class Embedding:
    fingerprint='synthetic-vectors'
    def __init__(self,vectors=None):
        self.vectors=vectors;self.calls=0;self.metrics={};self.closed=False
    def encode(self,texts,check):
        self.calls+=1;check()
        self.metrics['texts']=self.metrics.get('texts',0)+len(texts)
        return self.vectors if self.vectors is not None else [[1.,0.] for _ in texts]
    def close(self):self.closed=True


class Model:
    spec=DEFAULT_SPEC
    def __init__(self,budget=2800,split=False,merge=True,compact=False):
        self.spec=replace(DEFAULT_SPEC,source_token_budget=budget)
        self.fingerprint=self.spec.fingerprint(2)
        self.calls=[];self.invalid=0
        self.embedding=Embedding([[1.,0.],[0.,1.]] if split else None)
        self.boundary_settings=BoundarySettings(unit_chars=1,unit_max_chars=420,
            min_chapter_ms=0,min_chapter_chars=1,context_windows=(1,),depth_radius=1)
    def start(self,check):check()
    def close(self):pass
    def token_count(self,text):return max(1,len(text)//2)
    def generate(self,prompt,schema,check):
        check();self.calls.append(prompt)
        data=json.JSONDecoder().raw_decode(prompt.split('資料:\n')[-1] if '資料:\n' in prompt else prompt.split('자료:\n')[1])[0]
        if 'titles' in schema['properties']:
            return dict(titles=[dict(chapter_id=('invented' if self.invalid else item['chapter_id']),title='안전 점검') for item in data])
        text=' '.join(item['text'].split('.')[0]+'.' for item in data)
        if len(text)>1000:text=data[0]['text'].split('.')[0]+'.'
        return dict(claims=[dict(text=text,evidence_ids=[item['id'] for item in data])])


class TopicTests(unittest.TestCase):
    def test_numbers_keep_units(self):
        self.assertEqual(numbers('312초 12개'),{'312초','12개'})

    def test_unseen_han_characters_are_rejected_without_removing_original_han(self):
        row=SimpleNamespace(text='손을 넣으면 안 된다.')
        with self.assertRaises(DomainError) as error:check_evidence('손放入 금지',['s1'],{'s1':row})
        self.assertEqual(error.exception.code,'UNSUPPORTED_SCRIPT')
        check_evidence('放入 금지',['s1'],{'s1':SimpleNamespace(text='放入 금지라고 한다.')})

    def test_qwen_cannot_set_boundaries_and_reversed_titles_map_by_id(self):
        s=source(['작업 전 점검한다.','작업 후 정리한다.']);model=Model(split=True)
        generate=model.generate
        def reverse(prompt,schema,check):
            value=generate(prompt,schema,check)
            if 'titles' in value:value['titles'].reverse()
            return value
        model.generate=reverse;result=analyze(s,model,lambda:None)
        self.assertEqual([c['owned_segment_ids'] for c in result['chapters']],[['s0'],['s1']])
        self.assertEqual([c['start_ms'] for c in result['chapters']],[0,10000])
        self.assertTrue(all('summary' not in c and 'key_facts' not in c for c in result['chapters']))
        self.assertTrue(all('end_segment_id' not in p for p in model.calls))
        self.assertNotIn('summary',result)
        self.assertEqual(len(model.calls),1)
        self.assertTrue(model.embedding.closed)

    def test_single_topic_no_punctuation_short_and_blank_ownership(self):
        for texts in (['짧은 안내'],['점검을 합니다','전원을 끕니다','도구를 정리합니다'],['점검한다.',' ','정리한다.']):
            with self.subTest(texts=texts):
                s=source(texts);result=analyze(s,Model(),lambda:None)
                self.assertEqual(len(result['chapters']),1)
                self.assertEqual(result['chapters'][0]['owned_segment_ids'],[r.id for r in s.segments if r.text.strip()])

    def test_local_depth_detects_changes_and_merges_short_spans(self):
        s=source(['주제 설명입니다.']*9)
        settings=BoundarySettings(unit_chars=1,context_units=1,context_windows=(1,),depth_radius=1,
            min_chapter_ms=0,min_chapter_chars=1)
        vectors=[[1.,0.,0.]]*3+[[0.,1.,0.]]*3+[[0.,0.,1.]]*3
        chapters,diag=detect_boundaries(s,Embedding(vectors),lambda:None,settings)
        self.assertEqual(diag['selected_unit_offsets'],[3,6])
        self.assertEqual([len(c['owned_segment_ids']) for c in chapters],[3,3,3])
        merged,_=detect_boundaries(s,Embedding(vectors),lambda:None,replace(settings,min_chapter_ms=40000))
        self.assertEqual(len(merged),1)

    def test_global_optimizer_keeps_non_peak_boundaries_as_candidates(self):
        s=source(['설명합니다.']*4)
        settings=BoundarySettings(unit_chars=1,context_units=1,context_windows=(1,),depth_radius=1,
            min_chapter_ms=0,min_chapter_chars=1)
        _,diag=detect_boundaries(s,Embedding([[1.,0.],[1.,0.],[0.,1.],[0.,1.]]),lambda:None,settings)
        self.assertEqual(diag['eligible_unit_offsets'],[1,2,3])

    def test_similar_subtopics_do_not_force_a_chapter_count(self):
        s=source(['장비 점검 설명입니다.']*6)
        result,_=detect_boundaries(s,Embedding([[1.,0.]]*6),lambda:None,
            BoundarySettings(unit_chars=1,min_chapter_ms=0,min_chapter_chars=1,context_windows=(1,)))
        self.assertEqual(len(result),1)

    def test_checkpoint_revalidates_ownership_and_skips_embedding_and_titles(self):
        s=source(['작업 점검한다.']);states=[];model=Model()
        first=analyze(s,model,lambda:None,save=lambda value,p:states.append(deepcopy(value)))
        resumed=Model();second=analyze(s,resumed,lambda:None,checkpoint=states[-1])
        self.assertEqual(resumed.embedding.calls,0)
        self.assertEqual(len(resumed.calls),0)
        self.assertEqual(first['chapters'],second['chapters'])
        state=deepcopy(states[-1]);state['chapters'][0]['owned_segment_ids']=['invented']
        with self.assertRaises(DomainError):analyze(s,Model(),lambda:None,checkpoint=state)
        other=Model();other.fingerprint='changed'
        with self.assertRaises(DomainError):analyze(s,other,lambda:None,checkpoint=states[-1])

    def test_unknown_duplicate_missing_title_ids_never_change_partition(self):
        s=source(['점검한다.','정리한다.'])
        for kind in ('unknown','duplicate','missing','boundary'):
            model=Model(split=True);original=model.generate
            def broken(prompt,schema,check):
                value=original(prompt,schema,check)
                if 'titles' not in value:return value
                if kind=='unknown':value['titles'][0]['chapter_id']='invented'
                if kind=='duplicate' and len(value['titles'])>1:value['titles'][1]['chapter_id']=value['titles'][0]['chapter_id']
                if kind=='missing':value['titles']=[]
                if kind=='boundary':value['titles'][0]['end_segment_id']='s1'
                return value
            model.generate=broken
            if kind=='duplicate':
                result=analyze(s,model,lambda:None)
                self.assertEqual(len(result['chapters']),2) # Safe single-title retries.
            else:
                with self.subTest(kind=kind),self.assertRaises(DomainError):analyze(s,model,lambda:None)

    def test_embedding_failure_and_cancellation_do_not_start_qwen(self):
        s=source(['점검한다.','정리한다.']);model=Model()
        def cancel():raise InterruptedError()
        with self.assertRaises(InterruptedError):analyze(s,model,cancel)
        self.assertEqual(model.calls,[])
        model.embedding=Embedding([[float('nan'),0.],[0.,1.]])
        with self.assertRaises(DomainError):analyze(s,model,lambda:None)
        self.assertEqual(model.calls,[])

    def test_config_fingerprint_changes_with_thresholds(self):
        a=Model();b=Model();b.boundary_settings=replace(b.boundary_settings,min_depth=.2)
        self.assertNotEqual(fingerprint(a),fingerprint(b))
        s=source(['장비를 점검한다.','도구를 정리한다.'])
        first=analyze(s,a,lambda:None);second=analyze(s,a,lambda:None)
        self.assertEqual(first['diagnostics'][0]['embedding_metrics']['texts'],2)
        self.assertEqual(second['diagnostics'][0]['embedding_metrics']['texts'],2)
        self.assertEqual(a.embedding.metrics['texts'],4)

    def test_very_long_cue_has_only_title_and_original_times(self):
        s=source(['장비 점검한다. '*500]);result=analyze(s,Model(budget=400),lambda:None)
        self.assertEqual(result['chapters'][0]['owned_segment_ids'],['s0'])
        self.assertEqual((result['chapters'][0]['start_ms'],result['chapters'][0]['end_ms']),(0,9000))
        self.assertEqual(result['analysis_kind'],'chapters_only')
        self.assertEqual(len(result['chapters']),1)
        self.assertNotIn('summary_evidence',result)

if __name__=='__main__':unittest.main()
