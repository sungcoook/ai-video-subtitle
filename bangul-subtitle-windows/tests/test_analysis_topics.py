"""Harrier pipeline regression contracts, plus historical output read validation."""
from copy import deepcopy
from dataclasses import replace
import json
import math
import unittest
from types import SimpleNamespace

from backend.app.analysis_model_spec import BASELINE
from backend.app.analysis_schema import validate_source
from backend.app.analysis_topics import analyze, fingerprint, keyword_vocabulary
from backend.app.analysis_boundaries import BoundarySettings, detect_boundaries, context_units
from backend.app.analysis_validation import partition, numbers, check_evidence
from backend.app.analysis_wire import expand_wire
from backend.app.store import DomainError

def source(texts):
    return validate_source(dict(media=dict(job_id='test',filename='합성.mp4',sha256='0'*64,duration_ms=len(texts)*10000),
        source_revision=0,source_kind='stt_initial',correction_state='not_saved',
        segments=[dict(id=f's{i}',start_ms=i*10000,end_ms=i*10000+9000,text=t) for i,t in enumerate(texts)],
        recognition_original=[dict(sequence=n+1,start_ms=i*10000,end_ms=i*10000+9000,text=t) for n,(i,t) in enumerate((i,t) for i,t in enumerate(texts) if t.strip())]))


def topic(rows):
    ids=[r['id'] for r in rows]
    text=' '.join(r['text'] for r in rows)
    return dict(end_segment_id=ids[-1],title='안전 점검',title_evidence_ids=ids,
        subtopics=[dict(text='안전 점검',evidence_ids=ids)],
        summary_claims=[dict(text=text,evidence_ids=ids)],
        key_facts=[dict(text=text,evidence_ids=ids,priority='critical')],
        keyword_candidates=[dict(text=keyword_vocabulary([SimpleNamespace(text=rows[0]['text'])])[0],evidence_ids=ids)])


def wire_topic(value,schema):
    if 'WireTopic' not in schema.get('$defs',{}):return value
    return {**{key:value[key] for key in ('end_segment_id','title','title_evidence_ids','subtopics')},
            'claims':value['key_facts']}


def wire_keywords(prompt,schema):
    values=json.JSONDecoder().raw_decode(prompt.split('\n키워드 후보:\n')[1])[0]
    if schema['properties']['keywords']['items'].get('type')=='string':
        return [value['text'] if isinstance(value,dict) else value for value in values]
    return values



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
    spec=BASELINE
    def __init__(self,budget=2800,split=False,merge=True,compact=False):
        self.spec=replace(BASELINE,source_token_budget=budget)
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
    def test_overlap_context_cannot_own_or_cite_outside_segment(self):
        s=source(['점검한다.','정리한다.'])
        value=topic([dict(id='s0',text='점검한다.')]);value['subtopics'][0]['evidence_ids']=['s1']
        with self.assertRaises(DomainError):partition({'chapters':[value]},s.segments[:1])

    def test_reverse_missing_duplicate_end_and_bool_id_rejected(self):
        s=source(['점검한다.','정리한다.'])
        rows=[dict(id=r.id,text=r.text) for r in s.segments]
        for value in ({'chapters':[topic(rows[:1])]},
                      {'chapters':[topic(rows),topic(rows[:1])]},
                      {'chapters':[dict(topic(rows),end_segment_id=True)]}):
            with self.subTest(value=value),self.assertRaises(DomainError):partition(value,s.segments)

    def test_numeric_boundary_unit_and_negative_limits(self):
        s=source(['312초 뒤 12개를 점검한다.'])
        rows=[dict(id='s0',text=s.segments[0].text)]
        for text in ('12초 점검','12분 점검','313초 점검'):
            value=dict(topic(rows),title=text)
            with self.subTest(text=text),self.assertRaises(DomainError):partition({'chapters':[value]},s.segments)
        self.assertEqual(numbers('312초 12개'),{'312초','12개'})

    def test_duplicate_subtopics_merge_evidence(self):
        s=source(['점검한다.','정리한다.']);rows=[dict(id=r.id,text=r.text) for r in s.segments]
        value=topic(rows);value['subtopics']=[dict(text='점검',evidence_ids=['s0']),dict(text='점검',evidence_ids=['s1'])]
        result=partition({'chapters':[value]},s.segments)
        self.assertEqual(result[0]['subtopics'],[dict(text='점검',evidence_ids=['s0','s1'])])

    def test_keyword_vocabulary_contains_only_source_spans_and_covers_many_cues(self):
        rows=[SimpleNamespace(text='안전모와 보호 안경을 착용하고 비상 정지 버튼을 점검한다.')]
        vocabulary=keyword_vocabulary(rows)
        for keyword in ('안전모','보호 안경','비상 정지 버튼'):self.assertIn(keyword,vocabulary)
        self.assertTrue(all(keyword in rows[0].text for keyword in vocabulary))
        many=[SimpleNamespace(text=f'항목{i} 점검') for i in range(120)]
        vocabulary=keyword_vocabulary(many)
        self.assertTrue(all(f'항목{i}' in vocabulary for i in range(120)))
        vocabulary=keyword_vocabulary([SimpleNamespace(text='작업 후 정리입니다. 정해진 위치에 도구를 보관하고 점검 결과를 기록한다.')])
        self.assertTrue(all('.' not in keyword for keyword in vocabulary))
        self.assertIn('점검 결과',vocabulary)

    def test_unseen_han_characters_are_rejected_without_removing_original_han(self):
        row=SimpleNamespace(text='손을 넣으면 안 된다.')
        with self.assertRaises(DomainError) as error:check_evidence('손放入 금지',['s1'],{'s1':row})
        self.assertEqual(error.exception.code,'UNSUPPORTED_SCRIPT')
        check_evidence('放入 금지',['s1'],{'s1':SimpleNamespace(text='放入 금지라고 한다.')})

    def test_old_reversed_end_error_is_reproduced(self):
        rows=(SimpleNamespace(id='s1',text='안전 점검'),SimpleNamespace(id='s2',text='도구 정리'))
        value=dict(chapters=[wire_topic(topic([dict(id='s2',text='도구 정리')]), {'$defs':{'WireTopic':{}}}),
                             wire_topic(topic([dict(id='s1',text='안전 점검')]), {'$defs':{'WireTopic':{}}})])
        with self.assertRaises(DomainError) as caught:expand_wire(value,rows,keyword_vocabulary)
        self.assertEqual(str(caught.exception),'목차 경계가 소유 가능한 원문 순서와 다릅니다.')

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
        self.assertIn('정리한다',result['summary'])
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
        self.assertEqual(len(resumed.calls),1)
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

    def test_summary_must_reference_real_source_and_korean(self):
        s=source(['안전 점검한다.']);model=Model();original=model.generate
        for claim in (dict(text='점검한다.',evidence_ids=['invented']),dict(text='점검 99개',evidence_ids=['s1']),dict(text='Safety inspection.',evidence_ids=['s1'])):
            def bad(prompt,schema,check):
                if 'claims' in schema['properties']:return dict(claims=[claim])
                return original(prompt,schema,check)
            model.generate=bad
            with self.subTest(claim=claim),self.assertRaises(DomainError):analyze(s,model,lambda:None)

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

    def test_very_long_cue_is_summarized_without_fabricated_times(self):
        s=source(['장비 점검한다. '*500]);result=analyze(s,Model(budget=400),lambda:None)
        self.assertEqual(result['chapters'][0]['owned_segment_ids'],['s0'])
        self.assertEqual((result['chapters'][0]['start_ms'],result['chapters'][0]['end_ms']),(0,9000))
        self.assertTrue(all(c['evidence_ids']==['s0'] for c in result['summary_evidence']))

if __name__=='__main__':unittest.main()
