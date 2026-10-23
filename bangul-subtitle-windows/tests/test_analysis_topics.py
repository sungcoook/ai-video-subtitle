"""Synthetic source ownership/evidence/summary pipeline, without model weights."""
from copy import deepcopy
from dataclasses import replace
import json
import unittest
from types import SimpleNamespace

from backend.app.analysis_model_spec import BASELINE
from backend.app.analysis_schema import validate_source
from backend.app.analysis_topics import analyze, fingerprint, windows, keyword_vocabulary
from backend.app.analysis_validation import partition, validate_summary, numbers,check_evidence
from backend.app.store import DomainError


def source(texts):
    return validate_source(dict(media=dict(job_id='test',filename='합성.mp4',sha256='0'*64,duration_ms=len(texts)*10000),
        source_revision=0,source_kind='stt_initial',correction_state='not_saved',
        segments=[dict(id=f's{i}',start_ms=i*10000,end_ms=i*10000+9000,text=t) for i,t in enumerate(texts)],
        recognition_original=[dict(sequence=i+1,start_ms=i*10000,end_ms=i*10000+9000,text=t) for i,t in enumerate(texts) if t.strip()]))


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


class Model:
    fingerprint=BASELINE.fingerprint(2)
    spec=BASELINE
    def __init__(self,budget=2800,split=False,merge=True,compact=False):
        self.spec=replace(BASELINE,source_token_budget=budget)
        self.fingerprint=self.spec.fingerprint(2)
        self.calls=[];self.split=split;self.merge=merge;self.invalid=0;self.compact=compact
    def start(self,check):check()
    def token_count(self,text):return len(text)//2
    def generate(self,prompt,schema,check):
        check();self.calls.append(prompt)
        # Prompt payload precedes an optional correction instruction.
        data=json.JSONDecoder().raw_decode(prompt.split('\n',1)[1])[0]
        props=schema['properties']
        if 'merge' in props:return {'merge':self.merge}
        if 'chapters' in props:
            rows=data['owned_segments']
            if self.compact:rows=[dict(r,text=r['text'].split('.')[0]+'.') for r in rows]
            if self.invalid:
                self.invalid-=1
                result=topic(rows);result['title_evidence_ids']=['invented']
                return {'chapters':[wire_topic(result,schema)]}
            parts=[topic([r]) for r in rows] if self.split and '정확히 하나' not in prompt else [topic(rows)]
            return {'chapters':[wire_topic(part,schema) for part in parts]}
        claims=[]
        for item in data:
            if 'key_facts' in item:
                for fact in item['key_facts']:
                    claims.append(dict(text=fact['text'],chapter_ids=[item['chapter_id']],fact_ids=[fact['id']],evidence_ids=fact['evidence_ids']))
            else:claims+=item['claims']
        return {'claims':claims,'keywords':wire_keywords(prompt,schema)}


class TopicTests(unittest.TestCase):
    def test_one_chapter_reuses_facts_and_times_reach_last_utterance(self):
        s=source(['작업 전 점검한다.','이상 시 작업하지 않는다.'])
        model=Model();result=analyze(s,model,lambda:None)
        self.assertEqual(len(model.calls),1)
        self.assertEqual(result['chapters'][0]['owned_segment_ids'],['s0','s1'])
        self.assertEqual(result['chapters'][0]['end_ms'],19000)
        self.assertEqual(result['fact_coverage']['method'],'single-chapter-facts')
        self.assertTrue(result['fact_coverage']['semantic_review_required'])

    def test_multiple_topics_have_all_facts_and_separate_evidence(self):
        s=source(['작업 전 점검한다.','작업 후 정리한다.'])
        model=Model(split=True);result=analyze(s,model,lambda:None)
        self.assertEqual(len(result['chapters']),2)
        self.assertEqual(len(result['summary_evidence']),2)
        self.assertEqual(len(result['fact_coverage']['fact_ids']),2)
        self.assertNotIn('source_excerpt',result['chapters'][0]['key_facts'][0])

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

    def test_short_warning_does_not_require_45_second_boundary(self):
        s=source(['점검한다.','주의: 이상 시 작동하지 않는다.'])
        result=analyze(s,Model(split=True),lambda:None)
        self.assertEqual(len(result['chapters']),2)
        self.assertIn('작동하지 않는다',result['summary'])

    def test_numeric_boundary_unit_and_negative_limits(self):
        s=source(['312초 뒤 12개를 점검한다.'])
        rows=[dict(id='s0',text=s.segments[0].text)]
        for text in ('12초 점검','12분 점검','313초 점검'):
            value=dict(topic(rows),title=text)
            with self.subTest(text=text),self.assertRaises(DomainError):partition({'chapters':[value]},s.segments)
        self.assertEqual(numbers('312초 12개'),{'312초','12개'})
        # Lexical numeric checks do not claim to prove semantic negation.

    def test_duplicate_subtopics_merge_evidence(self):
        s=source(['점검한다.','정리한다.']);rows=[dict(id=r.id,text=r.text) for r in s.segments]
        value=topic(rows);value['subtopics']=[dict(text='점검',evidence_ids=['s0']),dict(text='점검',evidence_ids=['s1'])]
        result=partition({'chapters':[value]},s.segments)
        self.assertEqual(result[0]['subtopics'],[dict(text='점검',evidence_ids=['s0','s1'])])

    def test_one_bounded_retry_and_second_invalid_output_fails(self):
        s=source(['점검한다.']);model=Model();model.invalid=1
        analyze(s,model,lambda:None);self.assertEqual(len(model.calls),2)
        model=Model();model.invalid=2
        with self.assertRaises(DomainError):analyze(s,model,lambda:None)
        self.assertEqual(len(model.calls),2)

    def test_checkpoint_is_revalidated_and_resume_skips_completed_window(self):
        s=source(['점검한다.']);checkpoints=[];model=Model()
        first=analyze(s,model,lambda:None,save=lambda state,progress:checkpoints.append(deepcopy(state)))
        model=Model();second=analyze(s,model,lambda:None,checkpoint=checkpoints[-1])
        self.assertEqual(len(model.calls),0);self.assertEqual(first,second)
        state=deepcopy(checkpoints[-1]);state['completed'][0]['chapters'][0]['title_evidence_ids']=['bad']
        with self.assertRaises(DomainError):analyze(s,Model(),lambda:None,checkpoint=state)
        model=Model();model.fingerprint='changed'
        with self.assertRaises(DomainError):analyze(s,model,lambda:None,checkpoint=checkpoints[-1])

    def test_source_window_budget_and_oversized_cue_fail_without_fake_time(self):
        s=source(['점검한다.'*100,'정리한다.'*100]);model=Model(budget=330,compact=True)
        groups=windows(s,model,lambda:None)
        self.assertEqual([r.id for group in groups for r in group],['s0','s1'])
        self.assertEqual(len(groups),2)
        with self.assertRaises(DomainError) as error:windows(s,Model(budget=10),lambda:None)
        self.assertEqual(error.exception.code,'SOURCE_CUE_TOO_LONG')

    def test_seam_too_large_is_explicit_uncertainty_not_forced_time_split(self):
        s=source(['점검한다.'*100,'정리한다.'*100]);model=Model(budget=330,compact=True)
        result=analyze(s,model,lambda:None)
        self.assertEqual([c['owned_segment_ids'] for c in result['chapters']],[['s0'],['s1']])
        self.assertIn('window_boundary_uncertain',[d['code'] for d in result['diagnostics']])

    def test_summary_missing_critical_fact_or_wrong_chapter_mapping_fails(self):
        s=source(['작동하지 않는다.','정리한다.']);result=analyze(s,Model(split=True),lambda:None)
        value={'claims':result['summary_evidence'][:1],'keywords':result['keywords']}
        with self.assertRaises(DomainError):validate_summary(value,result['chapters'],s.segments)
        value={'claims':deepcopy(result['summary_evidence']),'keywords':result['keywords']};value['claims'][0]['chapter_ids']=['chapter-002']
        with self.assertRaises(DomainError):validate_summary(value,result['chapters'],s.segments)

    def test_cancel_checked_before_generation(self):
        def check():raise InterruptedError()
        model=Model()
        with self.assertRaises(InterruptedError):analyze(source(['점검한다.']),model,check)
        self.assertEqual(model.calls,[])

    def test_adjacent_window_seam_merge_regenerates_metadata_with_full_ownership(self):
        class SeamModel(Model):
            def token_count(self,text):
                data=json.loads(text)
                return len(data)*100 if isinstance(data,list) and data and set(data[0])=={'id','text'} else 1
        s=source(['첫 점검이다.','같은 점검이다.','이어서 점검한다.','마무리 정리한다.'])
        model=SeamModel(budget=250,split=True,merge=True)
        result=analyze(s,model,lambda:None)
        self.assertEqual([c['owned_segment_ids'] for c in result['chapters']],[['s0'],['s1','s2'],['s3']])
        self.assertTrue(any('정확히 하나' in prompt for prompt in model.calls))

    def test_nonexistent_keyword_and_nonshrinking_reduction_fail(self):
        s=source(['점검한다.','정리한다.'])
        value=topic([dict(id='s0',text='점검한다.')]);value['keyword_candidates'][0]['text']='없는 고유명사'
        with self.assertRaises(DomainError):partition({'chapters':[value]},s.segments[:1])
        class NoShrinkModel(Model):
            def token_count(self,text):
                data=json.loads(text)
                return len(data)*1000 if isinstance(data,list) and data and ('key_facts' in data[0] or 'claims' in data[0]) else 1
        model=NoShrinkModel(budget=1500,split=True)
        with self.assertRaises(DomainError) as error:analyze(s,model,lambda:None)
        self.assertEqual(error.exception.code,'REDUCTION_NO_PROGRESS')

    def test_truncated_window_splits_at_real_cues_and_aliases_restore_original_ids(self):
        class TruncatedModel(Model):
            def generate(self,prompt,schema,check):
                if 'chapters' in schema['properties']:
                    data=json.JSONDecoder().raw_decode(prompt.split('\n',1)[1])[0]
                    if len(data['owned_segments'])>1:
                        error=DomainError('fixture truncation',409);error.code='OUTPUT_TRUNCATED'
                        raise error
                return super().generate(prompt,schema,check)
        raw=source(['첫 점검이다.','다음 정리다.']).model_dump(mode='json')
        for i,row in enumerate(raw['segments']):row['id']='immutable-long-source-id-'+str(i)
        s=validate_source(raw);state=[]
        result=analyze(s,TruncatedModel(),lambda:None,save=lambda value,progress:state.append(deepcopy(value)))
        self.assertEqual([c['owned_segment_ids'] for c in result['chapters']],[['immutable-long-source-id-0'],['immutable-long-source-id-1']])
        resumed=analyze(s,TruncatedModel(),lambda:None,checkpoint=state[-1])
        self.assertEqual(result,resumed)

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


if __name__=='__main__':unittest.main()
