"""Production chapter hierarchy and technical failure contracts."""
from copy import deepcopy
from dataclasses import replace
import json
import unittest
from unittest.mock import patch

from backend.app.errors import DomainError
from backend.app.summary_context import prepare_chapters
from backend.app.summary_generation import (generate, INSTRUCTION, NOTE_INSTRUCTION,
    CHAPTER_INSTRUCTION, REDUCE_INSTRUCTION, POLICY)
from run_summary_quality import cases, dataset
from test_summary import PipelineModel


def rows(prompt):
    marker='목차별 내부 요약:\n' if prompt.startswith(INSTRUCTION) else '자료:\n'
    return json.loads(prompt.split(marker)[1])


class TitleSummaryTests(unittest.TestCase):
    def test_all_chapters_precede_final_synthesis_in_original_order(self):
        for name in ('few','many','unequal','unpunctuated','noisy'):
            source,chapters=cases()[name];model=PipelineModel();saved=[]
            before=source.model_dump_json()
            result=generate(source,model,lambda:None,chapters=chapters,
                            save=lambda v:saved.append(deepcopy(v)))
            notes=[rows(p)[0] for p in model.calls if p.startswith(NOTE_INSTRUCTION)]
            self.assertEqual([r['id'] for r in notes],[c['id'] for c in chapters])
            for note,chapter in zip(notes,chapters):
                self.assertEqual(note['text'],'\n'.join(s.text for s in source.segments if s.id in chapter['owned_segment_ids']))
            self.assertEqual([r['id'] for r in rows(model.calls[-1])],[c['id'] for c in chapters])
            self.assertEqual(result['diagnostics']['generation_calls'],len(chapters)+1)
            self.assertEqual(len(saved[-1]['chapter_notes']),len(chapters))
            self.assertNotIn('chapter_notes',result)
            self.assertEqual(source.model_dump_json(),before)

    def test_long_chapter_visits_every_character_then_merges_its_parts(self):
        source,chapters=dataset([('원본 보관',['자료의 출처와 원본을 별도로 보관합니다.']*150),
                                ('접근 권한',['공유 대상의 접근 권한을 확인합니다.'])])
        model=PipelineModel();model.spec=replace(model.spec,context_tokens=1400,max_output_tokens=200)
        model.generate=lambda p,s,c:(model.calls.append(p) or
            {next(iter(s['properties'])):'원본 파일을 보관하며 접근 권한을 확인합니다.'})
        generate(source,model,lambda:None,chapters=chapters)
        parts=[rows(p)[0] for p in model.calls if p.startswith(NOTE_INSTRUCTION)]
        self.assertEqual(''.join(r['text'] for r in parts if r['id']==chapters[0]['id']),
                         '\n'.join(s.text for s in source.segments[:-1]))
        self.assertEqual(parts[-1]['text'],source.segments[-1].text)
        self.assertTrue(any(p.startswith(CHAPTER_INSTRUCTION) for p in model.calls))

    def test_many_notes_use_ordered_hierarchical_groups(self):
        source,chapters=cases()['many'];model=PipelineModel()
        model.spec=replace(model.spec,context_tokens=1600,max_output_tokens=200)
        def response(p,s,c):
            model.calls.append(p)
            return {next(iter(s['properties'])):('요약 사실과 조건입니다. '*28 if p.startswith(NOTE_INSTRUCTION) else '핵심 사실을 종합합니다.')}
        model.generate=response
        value=generate(source,model,lambda:None,chapters=chapters)
        groups=[rows(p) for p in model.calls if p.startswith(REDUCE_INSTRUCTION)]
        self.assertTrue(groups)
        self.assertEqual([r['id'] for group in groups for r in group],[c['id'] for c in chapters])
        self.assertGreater(value['diagnostics']['compression_levels'],0)

    def test_technical_structure_and_empty_output_stop_without_repair(self):
        source,chapters=cases()['few']
        for output,code in (({'wrong':'a'},'OUTPUT_INVALID'),({'note':''},'OUTPUT_EMPTY'),({'note':3},'OUTPUT_INVALID')):
            model=PipelineModel()
            model.generate=lambda p,s,c:(model.calls.append(p) or output)
            with self.assertRaises(DomainError) as error:generate(source,model,lambda:None,chapters=chapters)
            self.assertEqual(error.exception.code,code);self.assertEqual(len(model.calls),1)

    def test_io_error_diagnostics_identify_chapter_without_source_text(self):
        source,chapters=cases()['few'];model=PipelineModel();records=[]
        model.generate=lambda *args:(_ for _ in ()).throw(OSError('private fixture I/O'))
        with self.assertRaises(OSError):generate(source,model,lambda:None,chapters=chapters,diagnostic=records.append)
        self.assertEqual(records[0]['stage'],'chapter_summary')
        self.assertEqual(records[0]['chapter_id'],chapters[0]['id'])
        self.assertFalse(records[0]['retrying'])
        self.assertNotIn('private fixture',json.dumps(records))

    def test_checkpoint_write_failure_is_identified_as_storage_failure(self):
        source,chapters=cases()['few'];records=[]
        def broken(value):raise OSError('private storage fixture')
        with self.assertRaises(DomainError) as error:
            generate(source,PipelineModel(),lambda:None,chapters=chapters,save=broken,diagnostic=records.append)
        self.assertEqual(error.exception.code,'STORAGE_FAILED')
        self.assertEqual(records[-1]['stage'],'checkpoint_persistence')
        self.assertNotIn('private storage fixture',json.dumps(records))

    def test_resume_after_cancellation_reuses_completed_chapter(self):
        source,chapters=cases()['few'];model=PipelineModel();saved=[]
        def progress(value):
            if value.get('chapter_index')==2:raise InterruptedError()
        with self.assertRaises(InterruptedError):
            generate(source,model,lambda:None,chapters=chapters,
                     save=lambda v:saved.append(deepcopy(v)),progress=progress)
        self.assertEqual(len(model.calls),1)
        resumed=PipelineModel()
        value=generate(source,resumed,lambda:None,chapters=chapters,checkpoint=saved[-1])
        self.assertEqual(len(resumed.calls),len(chapters))
        self.assertEqual(value['diagnostics']['cache_hits'],1)

    def test_source_title_model_and_pipeline_changes_invalidate_cache(self):
        source,chapters=cases()['few'];saved=[];model=PipelineModel()
        generate(source,model,lambda:None,chapters=chapters,save=lambda v:saved.append(deepcopy(v)))
        for kind in ('title','source','model','pipeline'):
            s=source;c=deepcopy(chapters);m=PipelineModel();cp=deepcopy(saved[-1])
            if kind=='title':c[0]['title']='다른 제목'
            elif kind=='source':s=source.model_copy(update={'source_revision':1,'source_kind':'saved_revision','correction_state':'saved_manual'})
            elif kind=='model':m.fingerprint='changed-model'
            else:cp['fingerprint']='old-pipeline'
            with self.subTest(kind=kind),self.assertRaises(DomainError) as error:
                generate(s,m,lambda:None,chapters=c,checkpoint=cp)
            self.assertEqual(error.exception.code,'CHECKPOINT_INCOMPATIBLE')

    def test_invalid_ownership_and_times_remain_technical_failures(self):
        source,chapters=cases()['few']
        for defect in ('duplicate','missing','reverse','time'):
            bad=deepcopy(chapters)
            if defect=='duplicate':bad[1]['owned_segment_ids'][0]=bad[0]['owned_segment_ids'][0]
            elif defect=='missing':bad[1]['owned_segment_ids'].pop()
            elif defect=='reverse':bad.reverse()
            else:bad[1]['start_ms']+=1
            with self.subTest(defect=defect),self.assertRaises(DomainError):prepare_chapters(source,bad)

    def test_request_limit_and_nonprogress_terminate(self):
        source,chapters=cases()['many'];model=PipelineModel()
        with patch('backend.app.summary_generation.POLICY',replace(POLICY,max_calls=1)):
            with self.assertRaises(DomainError) as error:generate(source,model,lambda:None,chapters=chapters)
        self.assertEqual(error.exception.code,'SUMMARY_LIMIT')
        source,chapters=dataset([('자료 관리',['원본을 확인합니다.']*100)])
        model=PipelineModel();model.spec=replace(model.spec,context_tokens=1400,max_output_tokens=200)
        model.generate=lambda p,s,c:{next(iter(s['properties'])):'자료의 원본을 확인합니다. '*500}
        with self.assertRaises(DomainError) as error:generate(source,model,lambda:None,chapters=chapters)
        self.assertIn(error.exception.code,('SUMMARY_COMPRESSION_STALLED','SUMMARY_INPUT_TOO_LONG'))


if __name__=='__main__':unittest.main()
