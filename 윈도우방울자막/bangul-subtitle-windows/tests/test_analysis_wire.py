from types import SimpleNamespace
import unittest

from backend.app.analysis_wire import expand_wire
from backend.app.store import DomainError
from backend.app.analysis_topics import keyword_vocabulary
from backend.app.analysis_validation import partition


class WireTests(unittest.TestCase):
    def value(self):
        return dict(chapters=[dict(end_segment_id='s2',title='보호구 점검',title_evidence_ids=['s1'],
            subtopics=[dict(text='손상 시 작업 금지',evidence_ids=['s2'])],
            claims=[dict(text='안전모를 착용한다.',evidence_ids=['s1'],priority='normal'),
                    dict(text='손상 시 작업하지 않는다.',evidence_ids=['s2'],priority='critical')])])
    def rows(self):
        return (SimpleNamespace(id='s1',text='안전모를 착용한다.'),SimpleNamespace(id='s2',text='손상 시 작업하지 않는다.'))
    def test_claims_expand_without_rewriting_negation_and_keywords_have_real_evidence(self):
        result=expand_wire(self.value(),self.rows(),keyword_vocabulary)['chapters'][0]
        self.assertEqual(result['summary_claims'][1]['text'],'손상 시 작업하지 않는다.')
        self.assertEqual(result['key_facts'][1]['text'],result['summary_claims'][1]['text'])
        self.assertEqual(result['key_facts'][1]['priority'],'critical')
        self.assertIn(dict(text='안전모',evidence_ids=['s1']),result['keyword_candidates'])
        self.assertIn(dict(text='손상',evidence_ids=['s2']),result['keyword_candidates'])
    def test_keyword_from_another_chapter_and_missing_owned_cue_rejected(self):
        value=self.value();value['chapters'][0]['end_segment_id']='s1'
        with self.assertRaises(DomainError):expand_wire(value,self.rows(),keyword_vocabulary)
        value=self.value();value['chapters'][0]['keywords']=['존재하지 않음']
        with self.assertRaises(DomainError):expand_wire(value,self.rows(),keyword_vocabulary)
    def test_extra_fields_and_wrong_types_remain_strict(self):
        for field in ('ko2en','claims'):
            value=self.value()
            if field=='ko2en':value['chapters'][0][field]='translation'
            else:value['chapters'][0][field]=True
            with self.assertRaises(DomainError):expand_wire(value,self.rows(),keyword_vocabulary)

    def test_seven_wire_facts_fit_the_expanded_canonical_contract(self):
        value=self.value();part=value['chapters'][0];part['end_segment_id']='s1'
        part['subtopics']=[dict(text='항목 점검',evidence_ids=['s1'])]
        part['claims']=[dict(text=f'항목 {i}를 점검한다.',evidence_ids=['s1'],priority='normal') for i in range(1,8)]
        rows=(SimpleNamespace(id='s1',text=' '.join(c['text'] for c in part['claims']),start_ms=0,end_ms=1000),)
        result=partition(expand_wire(value,rows,keyword_vocabulary),rows)[0]
        self.assertEqual(len(result['summary_claims']),7)
        self.assertEqual(len(result['key_facts']),7)


if __name__=='__main__':unittest.main()
