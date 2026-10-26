"""Pinned specs, full-chat budgets and bounded evaluation; no real model/network."""
from dataclasses import FrozenInstanceError, replace
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch
import urllib.error

from pydantic import ValidationError

from backend.app.analysis_model import LlamaTextModel, IDENTITY
from backend.app.analysis_model_spec import BASELINE, DEFAULT_SPEC, SUMMARY_SPEC, QWEN06, QWEN08, MODEL_SPECS
from backend.app.analysis_schema import snapshot_hash, validate_source
from backend.app.store import DomainError
from run_analysis_quality import EvaluationManifest, evaluate, load_manifest, own_workspace


SCHEMA = {'type': 'object', 'properties': {'summary': {'type': 'string'}},
          'required': ['summary'], 'additionalProperties': False}


class FakeModel(LlamaTextModel):
    def __init__(self, settings, **kwargs):
        super().__init__(settings, **kwargs)
        self.requests = []
        self.tokens = 50
        self.response = {'choices': [{'finish_reason': 'stop', 'message': {'content': '{"summary":"합성 요약"}'}}],
                         'usage': {'prompt_tokens': 50, 'completion_tokens': 12}}
        self.closed = False

    def start(self, check):
        check()

    def readiness(self):
        return {'available': True}

    def request(self, path, payload=None, timeout=30):
        self.requests.append((path, payload))
        if path == '/apply-template':return {'prompt': '<formatted-system-user-assistant>'}
        if path == '/tokenize':return {'tokens': list(range(self.tokens))}
        return self.response

    def close(self):
        self.closed = True
        super().close()


class ModelContractTests(unittest.TestCase):
    def settings(self):
        return SimpleNamespace(cpu_threads=3)

    def test_default_uses_shared_4b_and_comparison_profiles_remain_pinned(self):
        model = LlamaTextModel(self.settings())
        self.assertEqual(model.identity, IDENTITY)
        self.assertIs(model.spec, DEFAULT_SPEC)
        self.assertIs(DEFAULT_SPEC, SUMMARY_SPEC)
        self.assertEqual(model.model.name, DEFAULT_SPEC.filename)
        self.assertEqual(DEFAULT_SPEC.base_model, 'Qwen/Qwen3.5-4B')
        self.assertEqual(DEFAULT_SPEC.identity, BASELINE.identity)
        self.assertEqual(LlamaTextModel(self.settings(), spec=BASELINE).identity, BASELINE.identity)
        self.assertEqual(QWEN06.expected_bytes, 639446688)
        self.assertEqual(QWEN06.artifact_repo, 'Qwen/Qwen3-0.6B-GGUF')
        self.assertNotEqual(QWEN06.identity, BASELINE.identity)
        self.assertEqual(LlamaTextModel(self.settings(), spec=QWEN06).identity, QWEN06.identity)
        with self.assertRaises(FrozenInstanceError):QWEN06.expected_bytes = 1
        with self.assertRaises(TypeError):MODEL_SPECS['other'] = BASELINE

    def test_fingerprint_covers_settings_and_threads(self):
        self.assertEqual(BASELINE.fingerprint(3), BASELINE.fingerprint(3))
        self.assertNotEqual(BASELINE.fingerprint(3), BASELINE.fingerprint(4))
        self.assertNotEqual(BASELINE.fingerprint(3), replace(BASELINE, seed=9).fingerprint(3))

    def test_actual_template_tokens_and_output_reserve_are_counted(self):
        model = FakeModel(self.settings())
        self.assertEqual(model.generate('자료', SCHEMA, lambda: None), {'summary': '합성 요약'})
        self.assertEqual([p for p, _ in model.requests], ['/apply-template', '/tokenize', '/v1/chat/completions'])
        messages = model.requests[0][1]['messages']
        self.assertEqual(messages[0]['role'], 'system')
        self.assertEqual(model.requests[1][1]['content'], '<formatted-system-user-assistant>')
        self.assertFalse(model.requests[2][1]['chat_template_kwargs']['enable_thinking'])
        model.requests.clear()
        model.tokens = model.spec.context_tokens - model.spec.max_output_tokens
        with self.assertRaises(DomainError):model.generate('작은 사용자 입력', SCHEMA, lambda: None)
        self.assertNotIn('/v1/chat/completions', [p for p, _ in model.requests])

    def test_summary_policy_reuses_runtime_without_changing_title_sampling(self):
        model=FakeModel(self.settings())
        model.generate_summary('전체 자막',SCHEMA,lambda:None)
        summary=next(body for path,body in model.requests if path=='/v1/chat/completions')
        self.assertEqual(summary['temperature'],.2)
        self.assertEqual(summary['presence_penalty'],.2)
        self.assertFalse(summary['chat_template_kwargs']['enable_thinking'])
        summary_system=summary['messages'][0]['content']
        counted=next(body for path,body in model.requests if path=='/apply-template')
        self.assertEqual(counted['messages'],summary['messages'])
        self.assertIn('영상 종류를 미리 가정하지 않는다',summary_system)
        model.requests.clear();model.generate('목차 제목',SCHEMA,lambda:None)
        title=next(body for path,body in model.requests if path=='/v1/chat/completions')
        self.assertEqual(title['temperature'],model.spec.temperature)
        self.assertEqual(title['presence_penalty'],model.spec.presence_penalty)
        self.assertIn('한국어 교육영상',title['messages'][0]['content'])

    def test_invalid_template_response_is_safe_and_no_inference_occurs(self):
        model = FakeModel(self.settings())
        def unavailable(*args, **kwargs):raise urllib.error.URLError('private fixture')
        model.request = unavailable
        with self.assertRaises(DomainError) as error:model.generate('개인 원문', SCHEMA, lambda: None)
        self.assertNotIn('private', str(error.exception))

    def test_truncation_invalid_json_and_malformed_choices_are_rejected(self):
        model = FakeModel(self.settings())
        cases = [None, {}, {'choices': []}, {'choices': [{'message': {'content': []}}]},
                 {'choices': [{'finish_reason': 'length', 'message': {'content': '{"summary":"끝"}'}}]},
                 {'choices': [{'message': {'content': '[1,2]'}}]},
                 {'choices': [{'message': {'content': '{"summary":"a","summary":"b"}'}}]},
                 {'choices': [{'message': {'content': '{"summary":NaN}'}}]},
                 {'choices': [{'message': {'content': '{"summary":"a"}'}}], 'usage': None},
                 {'choices': [{'message': {'content': '{"summary":"a"}', 'reasoning_content':'unexpected reasoning'}}]},
                 {'choices': [{'message': {'content': '{broken'}}]}]
        for response in cases:
            model.response = response
            with self.subTest(response=response), self.assertRaises(DomainError):
                model.generate('자료', SCHEMA, lambda: None)

    def test_wrong_model_bytes_fail_before_native_start(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'fixture.gguf';path.write_bytes(b'wrong')
            binary = Path(folder) / 'server.exe';binary.write_bytes(b'fixture only')
            spec = replace(BASELINE, expected_bytes=5, sha256='0' * 64)
            model = LlamaTextModel(self.settings(), spec=spec);model.model=path;model.binary=binary
            with patch('backend.app.analysis_model.subprocess.Popen') as spawn:
                with self.assertRaises(DomainError):model.start(lambda: None)
                spawn.assert_not_called()

    def test_start_cancel_reaps_owned_process_and_close_escalates_to_kill(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'model.gguf';path.write_bytes(b'valid')
            binary = Path(folder)/'server.exe';binary.write_bytes(b'fixture')
            spec=replace(BASELINE, expected_bytes=5, sha256=hashlib.sha256(b'valid').hexdigest())
            model=LlamaTextModel(self.settings(),spec=spec);model.model=path;model.binary=binary
            process=MagicMock();process.poll.return_value=None
            process.wait.side_effect=[subprocess.TimeoutExpired('fixture',5),None]
            calls=[]
            def cancel():
                calls.append(1)
                if len(calls)>1:raise InterruptedError()
            with patch('backend.app.analysis_model.subprocess.Popen',return_value=process) as spawn, patch('backend.app.analysis_model.socket.socket'):
                with self.assertRaises(InterruptedError):model.start(cancel)
                command=spawn.call_args.args[0]
                self.assertEqual(command[command.index('--reasoning')+1],'off')
                self.assertEqual(command[command.index('--reasoning-budget')+1],'0')
            process.terminate.assert_called_once();process.kill.assert_called_once()
            self.assertIsNone(model.process)

    def test_legacy_preparation_preserves_active_model_metadata(self):
        import prepare_analysis
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);model_dir=root/'models/text-analysis';model_dir.mkdir(parents=True)
            (model_dir/'resource.json').write_text('active default untouched',encoding='utf-8')
            with patch.object(prepare_analysis,'ROOT',root), patch.object(prepare_analysis,'fetch') as fetch, patch.object(prepare_analysis.zipfile,'ZipFile'):
                prepare_analysis.prepare(QWEN08.spec_id)
            self.assertEqual((model_dir/'resource.json').read_text(encoding='utf-8'),'active default untouched')
            legacy=json.loads((model_dir/('resource-'+QWEN08.spec_id+'.json')).read_text())
            self.assertEqual(legacy['model_sha256'],QWEN08.sha256)
            self.assertIn(QWEN08.revision,fetch.call_args_list[-1].args[0])

    def test_expired_evaluation_deadline_has_explicit_timeout_code(self):
        model=LlamaTextModel(self.settings());model.deadline=time.monotonic()-1
        with self.assertRaises(DomainError) as error:model.request('/health')
        self.assertEqual(error.exception.code,'INFERENCE_TIMEOUT')


class EvaluationContractTests(unittest.TestCase):
    def source(self):
        return validate_source(dict(media=dict(job_id='a',filename='합성.mp4',sha256='0'*64,duration_ms=2000),
            source_revision=0,source_kind='stt_initial',correction_state='not_saved',
            segments=[dict(id='s1',start_ms=0,end_ms=1000,text='점검한다.')],
            recognition_original=[dict(sequence=1,start_ms=0,end_ms=1000,text='점검한다.')]))

    def manifest(self):
        return dict(schema_version=1, profiles=[BASELINE.spec_id], threads=2, repeats=1,
            max_case_seconds=10.0,max_model_rss_bytes=1000000,cases=[dict(case_id='fixture',
                source_path='source.json',snapshot_hash='0'*64,split='evaluation',required_facts=['점검한다.'])])

    def test_missing_budgets_unknown_profiles_and_bool_version_rejected(self):
        for change in ('missing_time','missing_memory','profile','version','facts'):
            value=self.manifest()
            if change=='missing_time':value.pop('max_case_seconds')
            if change=='missing_memory':value.pop('max_model_rss_bytes')
            if change=='profile':value['profiles']=['unverified']
            if change=='version':value['schema_version']=True
            if change=='facts':value['cases'][0]['required_facts']=[' ']
            with self.subTest(change=change),self.assertRaises(ValidationError):
                EvaluationManifest.model_validate_json(json.dumps(value))

    def test_generated_output_does_not_imply_semantic_quality_pass(self):
        manifest=EvaluationManifest.model_validate_json(json.dumps(self.manifest()))
        source=validate_source(dict(media=dict(job_id='a',filename='합성.mp4',sha256='0'*64,duration_ms=2000),
            source_revision=0,source_kind='stt_initial',correction_state='not_saved',
            segments=[dict(id='s1',start_ms=0,end_ms=1000,text='점검한다.')],
            recognition_original=[dict(sequence=1,start_ms=0,end_ms=1000,text='점검한다.')]))
        created=[]
        def factory(*args,**kwargs):
            model=FakeModel(*args,**kwargs);created.append(model);return model
        report=evaluate(manifest,{'fixture':source},model_factory=factory)
        self.assertEqual(report['runs'][0]['status'],'generated')
        self.assertTrue(report['runs'][0]['human_review_required'])
        self.assertIsNone(report['runs'][0]['peak_model_rss_bytes'])
        self.assertFalse(report['semantic_quality_assessed'])
        self.assertFalse(report['production_model_selected'])
        self.assertTrue(created[0].closed)

    def test_manifest_is_validated_without_model_start_and_source_mismatch_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);source=self.source()
            (root/'source.json').write_text(source.model_dump_json(),encoding='utf-8')
            manifest=self.manifest();manifest['cases'][0]['snapshot_hash']=snapshot_hash(source)
            path=root/'manifest.json';path.write_text(json.dumps(manifest),encoding='utf-8')
            with patch('backend.app.analysis_model.subprocess.Popen') as spawn:
                _,sources=load_manifest(path)
                spawn.assert_not_called()
            self.assertEqual(sources['fixture'],source)
            manifest['cases'][0]['snapshot_hash']='1'*64
            path.write_text(json.dumps(manifest),encoding='utf-8')
            with self.assertRaises(ValueError):load_manifest(path)

    def test_evaluation_uses_exclusive_application_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            with own_workspace(folder):
                with self.assertRaises(OSError):
                    with own_workspace(folder):self.fail('second lock acquired')
            with own_workspace(folder):pass

    def test_topics_pipeline_is_evaluated_with_the_same_source_and_no_quality_claim(self):
        from test_analysis_topics import Model
        value=self.manifest();value['pipeline']='topics_v3'
        manifest=EvaluationManifest.model_validate_json(json.dumps(value))
        def factory(settings,spec):
            model=Model();model.metrics={};model.readiness=lambda:dict(available=True);model.close=lambda:None
            return model
        report=evaluate(manifest,{'fixture':self.source()},model_factory=factory)
        self.assertEqual(report['scope'],'topics_v3')
        self.assertEqual(report['runs'][0]['output']['chapters'][0]['owned_segment_ids'],['s1'])
        self.assertFalse(report['semantic_quality_assessed'])


if __name__=='__main__':unittest.main()
