"""Cue refinement/coverage contracts; synthetic vectors, no native models or user DB."""
from copy import deepcopy
from dataclasses import replace
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from backend.app.analysis_boundaries import BoundarySettings, boundary_fingerprint, detect_boundaries
from backend.app.analysis_generation import title_chapters
from backend.app.analysis_refinement import _context, discourse, refine_boundaries, title_scope
from backend.app.analysis_topics import analyze
from backend.app.analysis_validation import validate_coverage
from backend.app.errors import DomainError, JobStopped
from test_analysis_topics import Embedding, Model, source


def fixture():
    s=source(['관절의 정의입니다.','연골 관절을 설명합니다.','계속 설명합니다.',
        '유리 연골 결합은 약하다고','좀 더 물렁하다고 생각하시면 되겠습니다.',
        '자 그 다음 문제 윤활관절입니다.','윤활관절이 가장 흔한 유형입니다.',
        '윤활관절의 구조입니다.','인대를 설명합니다.','정리합니다.'])
    rows=s.segments
    units=[rows[:3],rows[3:7],rows[7:]]
    settings=BoundarySettings(min_chapter_ms=0,min_chapter_chars=1)
    return s,rows,units,settings


class RefinementTests(unittest.TestCase):
    def test_inside_unit_intro_is_selected_and_ownership_times_match(self):
        s,rows,units,settings=fixture()
        model=Embedding();bounds,report=refine_boundaries(rows,units,[0,1,3],model,lambda:None,settings)
        self.assertEqual(bounds,[0,5,10])
        self.assertEqual(model.calls,1)
        self.assertEqual(report['adjustments'][0]['cue_id'],'s5')
        self.assertNotIn('text',json.dumps(report))
        chapters=[dict(owned_segment_ids=[r.id for r in rows[b:e]],start_ms=rows[b].start_ms,end_ms=rows[e-1].end_ms)
                  for b,e in zip(bounds,bounds[1:])]
        validate_coverage(chapters,s.segments)
        self.assertEqual(chapters[0]['end_ms'],rows[4].end_ms)

    def test_already_correct_intro_is_kept(self):
        _,rows,_,settings=fixture();units=[rows[:5],rows[5:7],rows[7:]]
        bounds,report=refine_boundaries(rows,units,[0,1,3],Embedding(),lambda:None,settings)
        self.assertEqual(bounds,[0,5,10]);self.assertEqual(report['adjustments'][0]['status'],'kept')

    def test_both_forward_and_backward_moves_use_existing_cues(self):
        _,rows,_,settings=fixture();units=[rows[:6],rows[6:8],rows[8:]]
        bounds,report=refine_boundaries(rows,units,[0,1,3],Embedding(),lambda:None,settings)
        self.assertEqual(bounds,[0,5,10]);self.assertLess(report['adjustments'][0]['shift_ms'],0)

    def test_radius_and_minimum_length_block_unsafe_moves(self):
        _,rows,units,settings=fixture()
        for changed in (replace(settings,refine_radius_ms=1),replace(settings,min_chapter_ms=55000),
                        replace(settings,min_chapter_chars=10000)):
            bounds,_=refine_boundaries(rows,units,[0,1,3],Embedding(),lambda:None,changed)
            self.assertEqual(bounds,[0,3,10])

    def test_disabled_single_chapter_and_singleton_units_skip_embeddings(self):
        _,rows,units,settings=fixture()
        for u,b,s in ((units,[0,3],settings),(units,[0,1,3],replace(settings,refine_radius_ms=0)),
                      ([(r,) for r in rows],[0,3,10],settings)):
            m=Embedding();_,report=refine_boundaries(rows,u,b,m,lambda:None,s)
            self.assertEqual(m.calls,0);self.assertEqual(report['status'],'not_needed')

    def test_candidate_count_context_size_and_dedup_are_bounded(self):
        _,rows,units,settings=fixture();m=Embedding();seen=[]
        original=m.encode
        def encode(texts,check):seen.extend(texts);return original(texts,check)
        m.encode=encode
        _,report=refine_boundaries(rows,units,[0,1,2,3],m,lambda:None,replace(settings,refine_max_candidates=2))
        self.assertLessEqual(len(seen),8);self.assertEqual(len(seen),len(set(seen)))
        self.assertTrue(all(len(c['candidates'])<=2 for c in report['adjustments']))
        long=[SimpleNamespace(text='가'*5000)]
        self.assertEqual(len(_context(long,0,1,180)),180)
        self.assertEqual(len(_context(long,1,-1,180)),180)

    def test_invalid_vectors_and_cancellation_are_not_swallowed(self):
        _,rows,units,settings=fixture()
        for vectors in ([[0,0]],[[float('nan'),0]],[[1],[1,2]],[]):
            with self.subTest(vectors=vectors),self.assertRaises(DomainError) as error:
                refine_boundaries(rows,units,[0,1,3],Embedding(vectors),lambda:None,settings)
            self.assertEqual(error.exception.code,'EMBEDDING_INVALID')
        def stop():raise JobStopped()
        with self.assertRaises(JobStopped):refine_boundaries(rows,units,[0,1,3],Embedding(),stop,settings)

    def test_settings_are_fingerprinted_and_invalid_settings_rejected(self):
        base=BoundarySettings()
        for key,value in dict(refine_radius_ms=20000,refine_max_candidates=6,refine_context_chars=140,refine_min_gain=.5).items():
            self.assertNotEqual(boundary_fingerprint(base),boundary_fingerprint(replace(base,**{key:value})))
        for key,value in dict(refine_radius_ms=-1,refine_max_candidates=1,refine_context_chars=0,refine_min_gain=float('nan')).items():
            with self.assertRaises(ValueError):replace(base,**{key:value})

    def test_avoiding_a_closing_does_not_justify_a_random_move(self):
        _,rows,_,settings=fixture()
        changed=list(rows)
        changed[5]=rows[5].model_copy(update={'text':'이렇게 살펴봤고요.'})
        changed[6]=rows[6].model_copy(update={'text':'고민됩니다 고민돼요.'})
        units=[changed[:5],changed[5:7],changed[7:]]
        bounds,report=refine_boundaries(changed,units,[0,1,3],Embedding(),lambda:None,settings)
        self.assertEqual(bounds,[0,5,10]);self.assertTrue(report['needs_review'])

    def test_discourse_does_not_treat_closing_or_fragment_as_intro(self):
        self.assertEqual(discourse('자 그 다음 문제 윤활관절입니다.')['transition'],1)
        self.assertGreater(discourse('자 두 번째 연골 관절이 있습니다.')['transition'],0)
        self.assertEqual(discourse('이렇게 살펴봤고요.')['transition'],0)
        self.assertTrue(discourse('그')['fragment'])

    def test_detector_integrates_refined_ownership_not_only_display_time(self):
        s,rows,units,settings=fixture()
        with patch('backend.app.analysis_boundaries.context_units',return_value=units),patch(
                'backend.app.analysis_boundaries.segment_dp',return_value=([0,1,3],{})):
            chapters,diag=detect_boundaries(s,Embedding(),lambda:None,settings)
        self.assertEqual(chapters[1]['owned_segment_ids'][0],'s5')
        self.assertEqual(chapters[1]['start_ms'],rows[5].start_ms)
        self.assertEqual(chapters[0]['owned_segment_ids'],[r.id for r in rows[:5]])
        self.assertEqual(diag['selected_unit_offsets'],[1]);self.assertEqual(diag['selected_cue_offsets'],[5])

    def test_embedding_is_closed_before_title_start_and_exports_share_refined_time(self):
        from backend.app.analysis_compat import assemble,km101
        from backend.app.analysis_exports import export_files
        from backend.app.analysis_topics import PIPELINE_V2
        s,rows,units,settings=fixture();m=Model();m.boundary_settings=settings
        events=[]
        encode=m.embedding.encode
        def counted(texts,check):events.append('encode');return encode(texts,check)
        m.embedding.encode=counted;m.embedding.close=lambda:events.append('embedding-close')
        m.start=lambda check:events.append('title-start')
        with patch('backend.app.analysis_boundaries.context_units',return_value=units),patch(
                'backend.app.analysis_boundaries.segment_dp',return_value=([0,1,3],{})):
            payload=analyze(s,m,lambda:None)
        self.assertEqual(events,['encode','encode','embedding-close','title-start'])
        result=assemble(s,payload,dict(id='test',analysis_revision=1,request_id='req',pipeline=PIPELINE_V2),{}, {})
        projected=km101(result,s);files=export_files(result,projected)
        self.assertEqual(projected['local'][0]['timeline_text'][1]['timeline_start'],'00:00:50,000')
        text=next(v for n,v in files.items() if n.endswith('.목차.txt')).decode('utf-8-sig')
        self.assertIn('00:00:50.000',text)
        self.assertEqual(result['chapters'][1]['source_segment_ids'][0],'s5')


class TitleScopeTests(unittest.TestCase):
    def chapters(self,s):
        return [dict(id='chapter-001',owned_segment_ids=[r.id for r in s.segments],
                     start_ms=s.segments[0].start_ms,end_ms=s.segments[-1].end_ms)]

    def text_source(self):
        return source(['인대와 관절의 유형을 설명합니다.']+['관절의 구조를 설명합니다.']*10
                      +['자 네 번째가 평면 관절입니다.','평면 관절의 설명입니다.'])

    def test_late_literal_title_is_diagnosed_without_moving_chapter(self):
        s=self.text_source();report=title_scope('평면 관절',s.segments)
        self.assertTrue(report['needs_review']);self.assertEqual(report['first_mention_ms'],110000)
        self.assertEqual(title_scope('인대',s.segments)['status'],'anchored')
        self.assertEqual(title_scope('다양한 관절의 특성',s.segments)['status'],'no_literal_anchor')

    def test_title_split_across_cues_has_original_first_timestamp(self):
        s=source(['윤활','관절을 설명합니다.'])
        self.assertEqual(title_scope('윤활 관절',s.segments)['first_mention_ms'],0)

    def test_bounded_title_repair_preserves_boundaries_and_reports_uncertainty(self):
        s=self.text_source();chapters=self.chapters(s);before=deepcopy(chapters);m=Model();calls=[]
        def generate(prompt,schema,check):
            calls.append(prompt)
            return {'titles':[{'chapter_id':'chapter-001','title':'평면 관절' if len(calls)==1 else '인대와 관절의 유형'}]}
        m.generate=generate;report=[]
        result=title_chapters(chapters,s,m,lambda:None,report=report)
        self.assertEqual(chapters,before);self.assertEqual(len(calls),2)
        self.assertEqual(result[0]['title'],'인대와 관절의 유형')
        self.assertTrue(report[0]['repair_attempted']);self.assertFalse(report[0]['needs_review'])
        self.assertIn('coverage_instruction',calls[1])

    def test_unchanged_narrow_title_stays_reviewable_without_infinite_retries(self):
        s=self.text_source();m=Model();calls=[]
        def generate(prompt,schema,check):
            calls.append(prompt);return {'titles':[{'chapter_id':'chapter-001','title':'평면 관절'}]}
        m.generate=generate;report=[]
        title_chapters(self.chapters(s),s,m,lambda:None,report=report)
        self.assertEqual(len(calls),2);self.assertTrue(report[0]['needs_review'])

    def test_optional_invalid_repair_retains_valid_initial_title(self):
        s=self.text_source();m=Model();calls=[]
        def generate(prompt,schema,check):
            calls.append(prompt)
            return {'titles':[{'chapter_id':'chapter-001' if len(calls)==1 else 'invented','title':'평면 관절'}]}
        m.generate=generate;report=[]
        result=title_chapters(self.chapters(s),s,m,lambda:None,report=report)
        self.assertEqual(result[0]['title'],'평면 관절');self.assertEqual(len(calls),3)
        self.assertEqual(report[0]['repair_error_code'],'TITLE_MAPPING_INVALID')

    def test_complete_checkpoint_preserves_title_diagnostics_and_skips_models(self):
        s=source(['안전 점검을 합니다.']);m=Model();saved=[]
        result=analyze(s,m,lambda:None,save=lambda v,p:saved.append(deepcopy(v)))
        with patch.object(m,'start',side_effect=AssertionError('reload')),patch.object(m.embedding,'encode',side_effect=AssertionError('reload')):
            resumed=analyze(s,m,lambda:None,checkpoint=saved[-1])
        self.assertEqual(json.loads(json.dumps(result['diagnostics'])),resumed['diagnostics'])


if __name__=='__main__':unittest.main()
