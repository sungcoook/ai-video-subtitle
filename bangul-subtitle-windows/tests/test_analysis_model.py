"""
test_analysis_model.py - 텍스트 모델(Qwen, llama.cpp 서버) 사양 고정·토큰 예산·출력 검증과 품질 평가 하네스 계약.

무엇을 고정하나:
  1. 기본 사양은 Qwen3.5-4B 하나를 제목·요약이 함께 쓰고, 사양 객체·사양 표는 바꿀 수 없다(frozen).
  2. 설정 지문(fingerprint)은 스레드 수·샘플링 설정이 바뀌면 달라진다.
  3. 토큰 수는 실제 채팅 템플릿을 적용한 결과로 세고, 출력 예약분을 넘으면 추론을 보내지 않는다.
  4. 요약 정책은 같은 런타임을 쓰되 샘플링 값만 다르고, 제목 샘플링은 바뀌지 않는다.
  5. 잘린 응답·깨진 JSON·중복 키·NaN·reasoning 출력은 모두 거부하고, 오류에 원문이 새지 않는다.
  6. 가중치 바이트·해시가 틀리면 프로세스를 띄우기 전에 실패하고, 취소 시 띄운 프로세스를 거둔다.
     스스로 죽은 서버는 다시 띄우고, 문제 LoRA 어댑터는 꺼진 채 올려 문제 요청에서만 scale 1 로 쓴다.
     평가 마감 시각이 지나면 INFERENCE_TIMEOUT 이다.
  7. 품질 평가(run_analysis_quality)는 예산 누락·미검증 프로필을 거부하고, 생성만으로 품질 합격을 주장하지 않는다.
왜: 실제 모델은 수 GB 이고 CPU 로 느리다. 모델 없이도 "보내기 전 거부"와 "결과 검증" 경로를 확인해야 한다.

가짜 객체:
  FakeModel - LlamaTextModel 의 HTTP request() 만 바꿔 llama.cpp 서버 응답
              (/apply-template, /tokenize, /v1/chat/completions)을 흉내 낸다.
  subprocess.Popen·socket 은 patch 로 막아 실제 프로세스·네트워크를 쓰지 않는다.

다른 테스트가 import 하는 이름이라 바꾸면 안 된다: FakeModel, SCHEMA (test_analysis_default)
실행(bangul-subtitle-windows 에서 .venv 의 Python 으로):
  python -B -m unittest discover -s tests -p "test_analysis_model.py"   또는 전체 검사 scripts/test.ps1
  (tests 폴더의 run_analysis_quality·test_analysis_topics 를 import 하므로 discover -s tests 형식을 쓴다.)
"""
# 표준 라이브러리: FrozenInstanceError·replace - 사양 불변 검사와 값 바꾼 사양, hashlib - 가짜 가중치 해시,
# subprocess - TimeoutExpired(terminate 무응답 흉내), time - 지난 마감 시각, urllib.error - 서버 연결 오류 흉내
from dataclasses import FrozenInstanceError, replace
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch
import urllib.error

from pydantic import ValidationError   # pydantic - 평가 manifest 검증 실패 예외

from backend.app.analysis_model import LlamaTextModel, IDENTITY   # 검사 대상: llama.cpp 서버 래퍼와 기본 신원
from backend.app.analysis_model_spec import DEFAULT_SPEC, SUMMARY_SPEC, MODEL_SPECS   # 고정 사양과 사양 표
from backend.app.analysis_schema import snapshot_hash, validate_source   # 평가 입력 만들기·해시
from backend.app.errors import DomainError
# 검사 대상: 수동 품질 평가 도구(tests/run_analysis_quality.py)의 manifest 검증·평가·작업 폴더 잠금
from run_analysis_quality import EvaluationManifest, evaluate, load_manifest, own_workspace


# 요약 하나만 요구하는 최소 JSON 스키마(generate 의 schema 인자)
SCHEMA = {'type': 'object', 'properties': {'summary': {'type': 'string'}},
          'required': ['summary'], 'additionalProperties': False}


class FakeModel(LlamaTextModel):
    """llama.cpp 서버의 HTTP 응답만 흉내 내는 텍스트 모델. tokens 로 토큰 수를, response 로 응답을 바꾼다."""

    def __init__(self, settings, **kwargs):
        super().__init__(settings, **kwargs)
        self.requests = []
        self.tokens = 50
        self.response = {
            'choices': [{'finish_reason': 'stop', 'message': {'content': '{"summary":"합성 요약"}'}}],
            'usage': {'prompt_tokens': 50, 'completion_tokens': 12},
        }
        self.closed = False

    def start(self, check):
        # 실제 llama-server 를 띄우지 않는다.
        check()

    def readiness(self):
        return {'available': True}

    def request(self, path, payload=None, timeout=30):
        # 경로별 응답: 템플릿 적용 → 고정 문자열, 토큰화 → self.tokens 개, 그 밖(추론) → self.response.
        self.requests.append((path, payload))
        if path == '/apply-template':
            return {'prompt': '<formatted-system-user-assistant>'}
        if path == '/tokenize':
            return {'tokens': list(range(self.tokens))}
        return self.response

    def close(self):
        self.closed = True
        super().close()


def chat_body(model, path):
    """기록된 요청 중 path 로 보낸 첫 요청 본문을 찾는다."""
    return next(body for request_path, body in model.requests if request_path == path)


class ModelContractTests(unittest.TestCase):
    """LlamaTextModel 의 사양·지문·토큰 예산·응답 검증·프로세스 수명을 실제 서버 없이 본다."""

    def settings(self):
        # LlamaTextModel 이 읽는 설정은 cpu_threads 뿐이다(llama-server -t 값과 지문 재료).
        return SimpleNamespace(cpu_threads=3)

    def test_default_uses_shared_4b_and_comparison_profiles_remain_pinned(self):
        """기본 사양은 제목·요약 공용 Qwen3.5-4B 이고, 사양과 사양 표는 바꿀 수 없다."""
        model = LlamaTextModel(self.settings())
        self.assertEqual(model.identity, IDENTITY)
        self.assertIs(model.spec, DEFAULT_SPEC)
        self.assertIs(DEFAULT_SPEC, SUMMARY_SPEC)
        self.assertEqual(model.model.name, DEFAULT_SPEC.filename)
        self.assertEqual(DEFAULT_SPEC.base_model, 'Qwen/Qwen3.5-4B')
        self.assertEqual(LlamaTextModel(self.settings(), spec=DEFAULT_SPEC).identity, DEFAULT_SPEC.identity)
        with self.assertRaises(FrozenInstanceError):
            DEFAULT_SPEC.expected_bytes = 1
        with self.assertRaises(TypeError):
            MODEL_SPECS['other'] = DEFAULT_SPEC

    def test_fingerprint_covers_settings_and_threads(self):
        """지문은 같은 설정이면 같고, 스레드 수나 seed 가 바뀌면 달라진다."""
        self.assertEqual(DEFAULT_SPEC.fingerprint(3), DEFAULT_SPEC.fingerprint(3))
        self.assertNotEqual(DEFAULT_SPEC.fingerprint(3), DEFAULT_SPEC.fingerprint(4))
        self.assertNotEqual(DEFAULT_SPEC.fingerprint(3), replace(DEFAULT_SPEC, seed=9).fingerprint(3))

    def test_actual_template_tokens_and_output_reserve_are_counted(self):
        """템플릿 적용 → 토큰 세기 → 추론 순서이고, 출력 예약분이 모자라면 추론 요청을 보내지 않는다."""
        model = FakeModel(self.settings())
        self.assertEqual(model.generate('자료', SCHEMA, lambda: None), {'summary': '합성 요약'})
        self.assertEqual([path for path, _ in model.requests],
                         ['/apply-template', '/tokenize', '/v1/chat/completions'])
        messages = model.requests[0][1]['messages']
        self.assertEqual(messages[0]['role'], 'system')
        self.assertEqual(model.requests[1][1]['content'], '<formatted-system-user-assistant>')
        self.assertFalse(model.requests[2][1]['chat_template_kwargs']['enable_thinking'])

        model.requests.clear()
        # 프롬프트 토큰이 문맥에서 출력 예약분을 뺀 값에 닿으면 출력 자리가 모자라 보내지 않는다.
        model.tokens = model.spec.context_tokens - model.spec.max_output_tokens
        with self.assertRaises(DomainError):
            model.generate('작은 사용자 입력', SCHEMA, lambda: None)
        self.assertNotIn('/v1/chat/completions', [path for path, _ in model.requests])

    def test_summary_policy_reuses_runtime_without_changing_title_sampling(self):
        """요약은 temperature·presence_penalty 0.2 와 요약용 시스템 문구를 쓰고, 제목 호출은 사양 값 그대로다."""
        model = FakeModel(self.settings())
        model.generate_summary('전체 자막', SCHEMA, lambda: None)
        summary = chat_body(model, '/v1/chat/completions')
        # analysis_model.SUMMARY_SAMPLING(temperature .2, top_p .8, presence_penalty .2)
        self.assertEqual(summary['temperature'], .2)
        self.assertEqual(summary['presence_penalty'], .2)
        self.assertFalse(summary['chat_template_kwargs']['enable_thinking'])
        summary_system = summary['messages'][0]['content']
        counted = chat_body(model, '/apply-template')
        self.assertEqual(counted['messages'], summary['messages'])
        self.assertIn('영상 종류를 미리 가정하지 않는다', summary_system)

        model.requests.clear()
        model.generate('목차 제목', SCHEMA, lambda: None)
        title = chat_body(model, '/v1/chat/completions')
        self.assertEqual(title['temperature'], model.spec.temperature)
        self.assertEqual(title['presence_penalty'], model.spec.presence_penalty)
        self.assertIn('한국어 교육영상', title['messages'][0]['content'])

    def test_invalid_template_response_is_safe_and_no_inference_occurs(self):
        """서버 연결 오류의 내부 문구(private)는 사용자 오류에 새지 않는다."""
        model = FakeModel(self.settings())

        def unavailable(*args, **kwargs):
            raise urllib.error.URLError('private fixture')

        model.request = unavailable
        with self.assertRaises(DomainError) as error:
            model.generate('개인 원문', SCHEMA, lambda: None)
        self.assertNotIn('private', str(error.exception))

    def test_truncation_invalid_json_and_malformed_choices_are_rejected(self):
        """빈 응답·잘림(length)·배열·중복 키·NaN·usage 없음·reasoning 출력·깨진 JSON 을 모두 거부한다."""
        model = FakeModel(self.settings())
        cases = [
            None,
            {},
            {'choices': []},
            {'choices': [{'message': {'content': []}}]},
            {'choices': [{'finish_reason': 'length', 'message': {'content': '{"summary":"끝"}'}}]},
            {'choices': [{'message': {'content': '[1,2]'}}]},
            {'choices': [{'message': {'content': '{"summary":"a","summary":"b"}'}}]},
            {'choices': [{'message': {'content': '{"summary":NaN}'}}]},
            {'choices': [{'message': {'content': '{"summary":"a"}'}}], 'usage': None},
            {'choices': [{'message': {'content': '{"summary":"a"}', 'reasoning_content': 'unexpected reasoning'}}]},
            {'choices': [{'message': {'content': '{broken'}}]},
        ]
        for response in cases:
            model.response = response
            with self.subTest(response=response), self.assertRaises(DomainError):
                model.generate('자료', SCHEMA, lambda: None)

    def test_wrong_model_bytes_fail_before_native_start(self):
        """가중치 크기·해시가 사양과 다르면 llama 서버 프로세스를 띄우지 않는다."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'fixture.gguf'
            path.write_bytes(b'wrong')
            binary = Path(folder) / 'server.exe'
            binary.write_bytes(b'fixture only')
            spec = replace(DEFAULT_SPEC, expected_bytes=5, sha256='0' * 64)
            model = LlamaTextModel(self.settings(), spec=spec)
            model.model = path
            model.binary = binary
            with patch('backend.app.analysis_model.subprocess.Popen') as spawn:
                with self.assertRaises(DomainError):
                    model.start(lambda: None)
                spawn.assert_not_called()

    def test_start_cancel_reaps_owned_process_and_close_escalates_to_kill(self):
        """시작 중 취소되면 terminate 후 응답이 없을 때 kill 까지 하고, reasoning 은 꺼서 띄운다."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'model.gguf'
            path.write_bytes(b'valid')
            binary = Path(folder) / 'server.exe'
            binary.write_bytes(b'fixture')
            spec = replace(DEFAULT_SPEC, expected_bytes=5, sha256=hashlib.sha256(b'valid').hexdigest())
            model = LlamaTextModel(self.settings(), spec=spec)
            model.model = path
            model.binary = binary
            process = MagicMock()
            process.poll.return_value = None
            process.wait.side_effect = [subprocess.TimeoutExpired('fixture', 5), None]  # terminate 에 응답 없음
            calls = []

            def cancel():
                # 첫 확인은 통과시키고 두 번째(프로세스를 띄운 뒤)부터 취소한다.
                calls.append(1)
                if len(calls) > 1:
                    raise InterruptedError()

            with patch('backend.app.analysis_model.subprocess.Popen', return_value=process) as spawn, \
                    patch('backend.app.analysis_model.socket.socket'):
                with self.assertRaises(InterruptedError):
                    model.start(cancel)
                command = spawn.call_args.args[0]
                self.assertEqual(command[command.index('--reasoning') + 1], 'off')
                self.assertEqual(command[command.index('--reasoning-budget') + 1], '0')
            process.terminate.assert_called_once()
            process.kill.assert_called_once()
            self.assertIsNone(model.process)

    def test_start_relaunches_a_server_that_died_on_its_own(self):
        """스스로 죽은 llama-server 가 남아 있어도 start 가 CPU 실행기로 다시 띄운다(GPU 없는 PC)."""
        model = LlamaTextModel(self.settings())
        model.process = MagicMock()
        model.process.poll.return_value = 1   # 이미 끝난 프로세스
        with patch.object(model, 'readiness', return_value={'available': True}), \
                patch.object(model, '_verify_weights'), patch.object(model, '_record_memory'), \
                patch('backend.app.analysis_model.compute_device.runtime', return_value=None), \
                patch.object(model, '_launch') as launch:
            model.start(lambda: None)
        launch.assert_called_once()

    def test_gpu_launch_os_error_falls_back_to_cpu(self):
        """GPU 실행기를 띄우다 OSError(권한·실행 형식)가 나도 GPU 를 끄고 CPU 실행기로 다시 띄운다.

        막는 결함: start 가 DomainError 만 잡아 Popen 의 OSError 는 CPU 폴백 없이 목차·요약 실패로 올라갔다.
        """
        model = LlamaTextModel(self.settings())
        calls = []

        def launch(binary, layers, check):
            """첫 호출(GPU)은 OSError, 두 번째(CPU)는 성공한 것처럼 process 를 채운다."""
            calls.append(layers)
            if len(calls) == 1:
                raise OSError('exec format error')
            model.process = MagicMock()

        with patch.object(model, 'readiness', return_value={'available': True}), \
                patch.object(model, '_verify_weights'), patch.object(model, '_record_memory'), \
                patch('backend.app.analysis_model.compute_device.runtime', return_value=Path('gpu-server')), \
                patch('backend.app.analysis_model.compute_device.disable') as disable, \
                patch.object(model, '_launch', side_effect=launch):
            model.start(lambda: None)
        self.assertEqual(calls, ['auto', '0'])
        disable.assert_called_once()
        self.assertEqual(disable.call_args.args[0], 'llama')

    def test_question_lora_sha_follows_a_replaced_adapter_file(self):
        """실행 중에 어댑터 파일을 바꾸면 지문용 해시도 새 파일 것으로 바뀐다(다시 뜬 llama-server 가 읽는 파일과 맞게).

        막는 결함: 처음 계산한 해시를 객체가 끝까지 기억해, 새 어댑터로 만든 문제가 옛 지문으로 저장될 수 있었다.
        """
        with tempfile.TemporaryDirectory() as folder:
            adapter = Path(folder) / 'question-lora.gguf'
            adapter.write_bytes(b'adapter-1')
            with patch.dict('os.environ', {'SUBTITLE_QUESTION_LORA': str(adapter)}):
                model = LlamaTextModel(self.settings())
            self.assertEqual(model.question_lora_sha, hashlib.sha256(b'adapter-1').hexdigest())
            adapter.write_bytes(b'adapter-two')
            os.utime(adapter, ns=(1, 2_000_000_000))   # 수정 시각도 확실히 다르게
            self.assertEqual(model.question_lora_sha, hashlib.sha256(b'adapter-two').hexdigest())

    def test_question_lora_is_loaded_switched_off_and_can_be_disabled(self):
        """문제 어댑터 파일이 있으면 꺼진 채(--lora-init-without-apply) 올리고 SHA256 을 지문용으로 낸다. 'off' 면 올리지 않는다."""
        with tempfile.TemporaryDirectory() as folder:
            adapter = Path(folder) / 'question-lora.gguf'
            adapter.write_bytes(b'adapter')
            # SUBTITLE_QUESTION_LORA 값: 있는 파일 → 올림, 'off' → 끔, 없는 파일 → 올리지 않음
            for value, expected in ((str(adapter), True), ('off', False), (str(Path(folder) / 'missing.gguf'), False)):
                with patch.dict('os.environ', {'SUBTITLE_QUESTION_LORA': value}):
                    model = LlamaTextModel(self.settings())
                with patch('backend.app.analysis_model.subprocess.Popen') as spawn, \
                        patch('backend.app.analysis_model.socket.socket'), patch.object(model, '_await_server'):
                    model._launch(Path(folder) / 'server.exe', '0', lambda: None)
                command = spawn.call_args.args[0]
                self.assertEqual('--lora' in command, expected, value)
                plain = model._completion_body('p', {'type': 'object'}, None, None)
                asked = model._completion_body('p', {'type': 'object'}, {'lora': [{'id': 0, 'scale': 1.0}]}, None)
                if expected:
                    self.assertEqual(command[command.index('--lora') + 1:command.index('--lora') + 3],
                                     [str(adapter), '--lora-init-without-apply'])
                    self.assertEqual(model.question_lora_sha, hashlib.sha256(b'adapter').hexdigest())
                    # 필드 없는 요청에 어댑터가 적용되는 llama.cpp 동작 때문에 그 밖의 요청은 scale 0 을 명시한다
                    self.assertEqual(plain['lora'], [{'id': 0, 'scale': 0.0}])
                    self.assertEqual(asked['lora'], [{'id': 0, 'scale': 1.0}])
                else:
                    self.assertIsNone(model.question_lora_sha)
                    self.assertNotIn('lora', plain)

    def test_expired_evaluation_deadline_has_explicit_timeout_code(self):
        """평가 마감 시각이 지나면 요청은 INFERENCE_TIMEOUT 으로 실패한다."""
        model = LlamaTextModel(self.settings())
        model.deadline = time.monotonic() - 1
        with self.assertRaises(DomainError) as error:
            model.request('/health')
        self.assertEqual(error.exception.code, 'INFERENCE_TIMEOUT')


class EvaluationContractTests(unittest.TestCase):
    """수동 품질 평가 도구(run_analysis_quality)의 manifest 검증·평가 보고·잠금 계약을 본다."""

    def source(self):
        """한 문장짜리 합성 평가 입력."""
        return validate_source(dict(
            media=dict(job_id='a', filename='합성.mp4', sha256='0' * 64, duration_ms=2000),
            source_revision=0,
            source_kind='stt_initial',
            correction_state='not_saved',
            segments=[dict(id='s1', start_ms=0, end_ms=1000, text='점검한다.')],
            recognition_original=[dict(sequence=1, start_ms=0, end_ms=1000, text='점검한다.')],
        ))

    def manifest(self):
        """시간·메모리 예산이 모두 있는 최소 평가 manifest."""
        case = dict(case_id='fixture', source_path='source.json', snapshot_hash='0' * 64,
                    split='evaluation', required_facts=['점검한다.'])
        return dict(schema_version=1, profiles=[DEFAULT_SPEC.spec_id], threads=2, repeats=1,
                    max_case_seconds=10.0, max_model_rss_bytes=1000000, cases=[case])

    def test_missing_budgets_unknown_profiles_and_bool_version_rejected(self):
        """예산 누락·미검증 프로필·bool 버전·빈 필수 사실은 manifest 검증에서 거부한다."""
        for change in ('missing_time', 'missing_memory', 'profile', 'version', 'facts'):
            value = self.manifest()
            if change == 'missing_time':
                value.pop('max_case_seconds')
            if change == 'missing_memory':
                value.pop('max_model_rss_bytes')
            if change == 'profile':
                value['profiles'] = ['unverified']
            if change == 'version':
                value['schema_version'] = True
            if change == 'facts':
                value['cases'][0]['required_facts'] = [' ']
            with self.subTest(change=change), self.assertRaises(ValidationError):
                EvaluationManifest.model_validate_json(json.dumps(value))

    def test_generated_output_does_not_imply_semantic_quality_pass(self):
        """출력이 만들어져도 사람 검토가 필요하다고 표시하고, 품질 평가·모델 선정을 주장하지 않는다."""
        manifest = EvaluationManifest.model_validate_json(json.dumps(self.manifest()))
        created = []

        def factory(*args, **kwargs):
            # 평가가 만든 모델을 모아 두고, 끝난 뒤 close 됐는지 본다.
            model = FakeModel(*args, **kwargs)
            created.append(model)
            return model

        report = evaluate(manifest, {'fixture': self.source()}, model_factory=factory)
        run = report['runs'][0]
        self.assertEqual(run['status'], 'generated')
        self.assertTrue(run['human_review_required'])
        self.assertIsNone(run['peak_model_rss_bytes'])
        self.assertFalse(report['semantic_quality_assessed'])
        self.assertFalse(report['production_model_selected'])
        self.assertTrue(created[0].closed)

    def test_manifest_is_validated_without_model_start_and_source_mismatch_rejected(self):
        """manifest 읽기는 모델을 띄우지 않고, 입력 해시가 다르면 거부한다."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = self.source()
            (root / 'source.json').write_text(source.model_dump_json(), encoding='utf-8')
            manifest = self.manifest()
            manifest['cases'][0]['snapshot_hash'] = snapshot_hash(source)
            path = root / 'manifest.json'
            path.write_text(json.dumps(manifest), encoding='utf-8')
            with patch('backend.app.analysis_model.subprocess.Popen') as spawn:
                _, sources = load_manifest(path)
                spawn.assert_not_called()
            self.assertEqual(sources['fixture'], source)

            manifest['cases'][0]['snapshot_hash'] = '1' * 64
            path.write_text(json.dumps(manifest), encoding='utf-8')
            with self.assertRaises(ValueError):
                load_manifest(path)

    def test_evaluation_uses_exclusive_application_lock(self):
        """평가는 앱과 같은 작업 폴더 잠금을 잡아, 두 번째 잠금은 실패하고 해제 뒤에는 다시 잡힌다."""
        with tempfile.TemporaryDirectory() as folder:
            with own_workspace(folder):
                with self.assertRaises(OSError):
                    with own_workspace(folder):
                        self.fail('second lock acquired')
            with own_workspace(folder):
                pass

    def test_topics_pipeline_is_evaluated_with_the_same_source_and_no_quality_claim(self):
        """topics_v3 파이프라인 평가도 같은 입력으로 목차를 만들고 품질 합격을 주장하지 않는다."""
        from test_analysis_topics import Model
        value = self.manifest()
        value['pipeline'] = 'topics_v3'
        manifest = EvaluationManifest.model_validate_json(json.dumps(value))

        def factory(settings, spec):
            # 목차 파이프라인용 가짜 모델에 평가 도구가 요구하는 metrics·readiness·close 를 붙인다.
            model = Model()
            model.metrics = {}
            model.readiness = lambda: dict(available=True)
            model.close = lambda: None
            return model

        report = evaluate(manifest, {'fixture': self.source()}, model_factory=factory)
        self.assertEqual(report['scope'], 'topics_v3')
        self.assertEqual(report['runs'][0]['output']['chapters'][0]['owned_segment_ids'], ['s1'])
        self.assertFalse(report['semantic_quality_assessed'])


if __name__ == '__main__':
    unittest.main()
