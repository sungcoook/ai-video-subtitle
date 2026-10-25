"""Direct synthesis input, bounded long-context processing and data integrity."""
from copy import deepcopy
from dataclasses import replace
import json
import unittest
from unittest.mock import patch

from backend.app.errors import DomainError
from backend.app.summary_context import prepare_chapters
from backend.app.summary_generation import generate, sentence_count, INSTRUCTION, SCHEMA, POLICY
from run_summary_model_comparison import synthesis_prompt, SCHEMA as INITIAL_SCHEMA
from run_summary_quality import cases, dataset
from test_summary import PipelineModel
from summary_fixtures import answer


class TitleSummaryTests(unittest.TestCase):
    def test_direct_request_exactly_matches_chosen_initial_experiment(self):
        source, chapters = cases()['few']; model = PipelineModel()
        result = generate(source, model, lambda: None, chapters=chapters)
        self.assertEqual(model.calls, [synthesis_prompt(source,chapters,'v1')])
        self.assertEqual(SCHEMA,INITIAL_SCHEMA)
        self.assertEqual(result['diagnostics']['compression_levels'],0)
        self.assertEqual(result['diagnostics']['generation_calls'],1)
        self.assertEqual(result['diagnostics']['evidence_kind'],'input_scope_not_verified_entailment')

    def test_all_twelve_independent_topics_are_delivered_in_original_order(self):
        source, chapters = cases()['many']; model = PipelineModel()
        generate(source, model, lambda: None, chapters=chapters)
        packet=json.loads(model.calls[0].split('목차와 실제 자막:\n')[1])
        self.assertEqual([r['id'] for r in packet],[c['id'] for c in chapters])
        self.assertEqual([r['text'] for r in packet],[r.text for r in source.segments])

    def test_short_final_chapter_is_not_displaced_by_long_first_chapter(self):
        source, chapters = cases()['unequal']; model = PipelineModel()
        value=generate(source,model,lambda:None,chapters=chapters)
        self.assertIn(source.segments[-1].text,model.calls[0])
        self.assertIn(source.segments[-1].id,value['summary_evidence'][0]['evidence_ids'])

    def test_changed_title_invalidates_checkpoint_even_with_same_subtitles(self):
        source,chapters=cases()['few'];saved=[]
        generate(source,PipelineModel(),lambda:None,chapters=chapters,save=lambda v:saved.append(deepcopy(v)))
        changed=deepcopy(chapters);changed[1]['title']='표의 빈 값 확인'
        with self.assertRaises(DomainError) as error:
            generate(source,PipelineModel(),lambda:None,chapters=changed,checkpoint=saved[-1])
        self.assertEqual(error.exception.code,'CHECKPOINT_INCOMPATIBLE')

    def test_invalid_ownership_or_times_rejected_without_modifying_subtitles(self):
        source,chapters=cases()['few'];before=source.model_dump_json()
        for defect in ('duplicate','missing','reverse','time'):
            bad=deepcopy(chapters)
            if defect=='duplicate':bad[1]['owned_segment_ids'][0]=bad[0]['owned_segment_ids'][0]
            elif defect=='missing':bad[1]['owned_segment_ids'].pop()
            elif defect=='reverse':bad.reverse()
            else:bad[1]['start_ms']+=1
            with self.subTest(defect=defect),self.assertRaises(DomainError):prepare_chapters(source,bad)
        self.assertEqual(source.model_dump_json(),before)

    def test_unpunctuated_and_noisy_input_is_delivered_without_rules_rewriting_it(self):
        for name in ('unpunctuated','noisy'):
            source,chapters=cases()[name];model=PipelineModel();seen=[]
            def observe(prompt,schema,check):
                seen.append(prompt)
                # This test verifies input transport, not grammar of a fake LLM.
                return dict(summary='자료의 항목을 확인하고 원본 파일을 보관합니다. 수정한 부분을 기록합니다. 공유 전에 접근 권한을 확인합니다.')
            model.generate=observe
            generate(source,model,lambda:None,chapters=chapters)
            for row in source.segments:self.assertIn(row.text,seen[0])

    def test_missing_topic_is_rejected_and_repaired_only_once(self):
        source,chapters=dataset([('색채',['보라색 안료의 채도를 조절합니다.']),
                                 ('운동',['수영에서 발차기의 균형을 유지합니다.'])])
        model=PipelineModel();seen=[]
        def omit(*args):
            seen.append(args[0]);return dict(summary='보라색 안료의 채도를 조절합니다. 안료의 색채를 비교합니다. 보라색의 채도를 확인합니다.')
        model.generate=omit
        with self.assertRaises(DomainError) as error:generate(source,model,lambda:None,chapters=chapters)
        self.assertEqual(error.exception.code,'SUMMARY_CHAPTER_OMITTED');self.assertEqual(len(seen),2)

    def test_exact_repetition_not_published(self):
        source,chapters=cases()['few'];model=PipelineModel();seen=[]
        def repeat(*args):
            seen.append(1);return dict(summary='자료는 출처에 따라 분류합니다. 자료는 출처에 따라 분류합니다. 자료는 출처에 따라 분류합니다.')
        model.generate=repeat
        with self.assertRaises(DomainError) as error:generate(source,model,lambda:None,chapters=chapters)
        self.assertEqual(error.exception.code,'SUMMARY_REPEATED');self.assertEqual(len(seen),2)

    def test_infrastructure_failure_not_retried_as_output_failure(self):
        source,chapters=cases()['few'];model=PipelineModel();seen=[]
        def broken(*args):seen.append(1);raise DomainError('메모리 오류',503)
        model.generate=broken
        with self.assertRaises(DomainError):generate(source,model,lambda:None,chapters=chapters)
        self.assertEqual(len(seen),1)

    def test_natural_paraphrase_is_diagnostic_not_hard_failure(self):
        source,chapters=dataset([('수정 이력',['무엇을 바꾸었는지 기록합니다.']),
                                 ('공유',['파일 공유 대상에 맞는 접근 권한을 설정하고 설정 내역을 기록합니다.'])])
        model=PipelineModel()
        model.generate=lambda *args:dict(summary='자료의 수정 이력을 기록합니다. 파일을 공유합니다. 대상에 맞게 접근 권한을 설정합니다.')
        result=generate(source,model,lambda:None,chapters=chapters)
        self.assertIn(chapters[0]['id'],result['diagnostics']['lexical_review_chapter_ids'])

    def test_meta_instructions_new_scripts_and_malformed_cache_are_rejected(self):
        source,chapters=cases()['few'];model=PipelineModel()
        for text,code in (
            ('자료의 출처를 확인합니다. 전체 과정은 객관적인 사실에 기반하여 설명됩니다. 접근 권한을 설정합니다.','SUMMARY_META_INVALID'),
            ('자료의 출처를 확인합니다. 資料의 열을 확인합니다. 접근 권한을 설정합니다.','UNSUPPORTED_SCRIPT')):
            model.generate=lambda *args,value=text:dict(summary=value)
            with self.assertRaises(DomainError) as error:generate(source,model,lambda:None,chapters=chapters)
            self.assertEqual(error.exception.code,code)
        with self.assertRaises(DomainError) as error:generate(source,model,lambda:None,chapters=chapters,checkpoint={'cache':[]})
        self.assertEqual(error.exception.code,'CHECKPOINT_INVALID')

    def test_long_path_visits_every_character_and_retains_all_chapter_slots(self):
        source,chapters=dataset([('원본 보관',['자료는 출처를 확인하고 원본을 별도로 보관합니다.']*120),
                                 ('접근 권한',['공유 대상에 맞게 접근 권한을 설정합니다.'])])
        model=PipelineModel();model.spec=replace(model.spec,context_tokens=2200,max_output_tokens=300)
        original_generate=model.generate
        def compressed(prompt,schema,check):
            if 'note' in schema['properties']:
                model.calls.append(prompt)
                row=json.loads(prompt.split('자료:\n')[1])[0]
                return dict(note=source.segments[0].text if row['id']==chapters[0]['id'] else source.segments[-1].text)
            return original_generate(prompt,schema,check)
        model.generate=compressed
        result=generate(source,model,lambda:None,chapters=chapters)
        notes=[json.loads(p.split('자료:\n')[1])[0] for p in model.calls if p.startswith('긴 영상')]
        first=''.join(r['text'] for r in notes if r['id']==chapters[0]['id'])
        self.assertEqual(first,' '.join(r.text for r in source.segments[:-1]))
        self.assertTrue(any(source.segments[-1].text==r['text'] for r in notes))
        final=json.loads(model.calls[-1].split('목차와 실제 자막:\n')[1])
        self.assertEqual([r['id'] for r in final],[c['id'] for c in chapters])
        self.assertEqual(result['diagnostics']['compression_levels'],1)
        self.assertLessEqual(result['diagnostics']['generation_calls'],POLICY.max_calls)

    def test_no_progress_compression_fails_instead_of_looping(self):
        source,chapters=dataset([('자료 관리',['자료의 원본 파일을 확인합니다.']*500)])
        model=PipelineModel();model.spec=replace(model.spec,context_tokens=2100,max_output_tokens=300)
        def expand(prompt,schema,check):
            if 'note' in schema['properties']:return dict(note='자료의 원본 파일을 확인합니다. '*50)
            return answer(prompt,schema)
        model.generate=expand
        with self.assertRaises(DomainError) as error:generate(source,model,lambda:None,chapters=chapters)
        self.assertIn(error.exception.code,('SUMMARY_COMPRESSION_STALLED','SUMMARY_INPUT_TOO_LONG'))

    def test_repair_can_use_reserved_tokens_but_never_actual_context_overflow(self):
        source,chapters=cases()['few']
        for added in (200,POLICY.repair_reserve_tokens+1):
            model=PipelineModel();seen=[]
            cap=model.spec.context_tokens-model.spec.max_output_tokens-model.spec.safety_tokens-POLICY.repair_reserve_tokens
            model.prompt_tokens=lambda prompt:cap+(added if '검증 보완:' in prompt else 0)
            def output(prompt,schema,check):
                seen.append(prompt)
                if len(seen)==1:return dict(summary='자료의 출처를 확인합니다. 접근 권한을 설정합니다.')
                return answer(prompt,schema)
            model.generate=output
            if added<=POLICY.repair_reserve_tokens:
                generate(source,model,lambda:None,chapters=chapters);self.assertEqual(len(seen),2)
            else:
                with self.assertRaises(DomainError) as error:generate(source,model,lambda:None,chapters=chapters)
                self.assertEqual(error.exception.code,'SUMMARY_INPUT_TOO_LONG');self.assertEqual(len(seen),1)

    def test_excess_titles_fail_before_expensive_model_calls(self):
        source,chapters=cases()['many'];model=PipelineModel()
        model.spec=replace(model.spec,context_tokens=1200,max_output_tokens=300)
        for c in chapters:c['title']='아주 긴 목차 제목 '*100
        with self.assertRaises(DomainError) as error:generate(source,model,lambda:None,chapters=chapters)
        self.assertEqual(error.exception.code,'SUMMARY_INPUT_TOO_LONG');self.assertEqual(model.calls,[])

    def test_compression_call_budget_and_cancel_are_bounded(self):
        source,chapters=cases()['long'];model=PipelineModel()
        model.spec=replace(model.spec,context_tokens=2200,max_output_tokens=300)
        with patch('backend.app.summary_generation.POLICY',replace(POLICY,max_calls=1)):
            with self.assertRaises(DomainError) as error:generate(source,model,lambda:None,chapters=chapters)
        self.assertEqual(error.exception.code,'SUMMARY_LIMIT')


if __name__=='__main__':unittest.main()
