"""analysis_compat·analysis_embedding·analysis_model 의 화이트박스 경로 검사.

- Harrier·llama 모델은 불러오지 않는다. 토크나이저·모델·프로세스·HTTP 는 모두 대역(double)이다.
- analysis_compat 은 현재 형식인 목차 전용 schema v5 만 검사한다(v4 이하 읽기는 삭제됨).
- 결함 회귀: W20(지금은 v5 결과에 적용, 손상된 저장 목차는 PARTITION_INVALID). analysis_model 은 Linux /proc 메모리 측정과
  OS 중립 안내 문구(prepare_analysis.bat / start_linux.sh)를 검사한다.

덮는 분기:
  - analysis_compat: validate_result 의 RESULT_INVALID·RESULT_SOURCE_MISMATCH·PARTITION_INVALID,
    km101·saved_km101 의 SCHEMA_UPGRADE_REQUIRED·SNAPSHOT_INVALID, current_summary 의 목차 해시 불일치.
  - analysis_embedding.HarrierEmbedding: 환경변수 한도 검사, 검증된 snapshot 서명 재사용, snapshot 불일치 503,
    로딩 중 취소, encode 의 문맥 한도 409·고르지 않은 반 나누기·계산 실패 503·취소.
  - analysis_model.LlamaTextModel: 경로 환경변수, readiness·해시 검증 문구, request 의 deadline,
    서버 재사용·준비 대기(_await_server), 토큰 응답 검증, generate 의 실패 코드, peak RSS 측정(POSIX·Windows).
왜: 목차 파이프라인의 모델 쪽 오류는 실제 모델로는 재현하기 어렵다(해시 손상, 서버 무응답, 응답 형식 이상).
    이런 경로가 정해진 409·503 DomainError 로 바뀌고 반쯤 열린 모델이 남지 않는지 대역으로 확인한다.
가짜 객체·fixture:
  - test_analysis_projection.ProjectionTests.fixture: 대역 모델로 만든 검증된 목차 결과(schema v5)와 고정 입력.
  - FakeTokenizer: 글자 수 + 1 을 토큰 수로 돌려주는 토크나이저 대역(아래 정의).
  - EmbeddingTests 는 임시 폴더에 '파일 이름 = 내용' 인 가짜 Harrier snapshot 을 만들고 HARRIER_* 상수를 그 해시로 patch 한다.
  - LlamaModelTests 는 5바이트 가짜 GGUF·가짜 실행기 파일과 그에 맞춘 spec(expected_bytes·sha256)을 쓴다.
실행: bangul-subtitle-windows 에서 `.venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_whitebox_core_analysis.py"`
"""
# 표준 라이브러리: 결과 사전 깊은 복사, dataclass 필드 교체(spec), 해시, JSON, 환경변수, 경로, import 경로,
# 임시 폴더, 가짜 모듈·객체, 테스트 틀, 대역 교체, urllib 오류 형식
import copy
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace, ModuleType
import unittest
from unittest.mock import MagicMock, patch
import urllib.error


# tests 폴더를 import 경로에 넣어 test_analysis_topics·test_analysis_projection 의 fixture 를 가져온다.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from backend.app import analysis_embedding as ae   # 모듈 상수(HARRIER_*)·hashlib 를 patch 하려고 모듈째 가져온다
from backend.app import analysis_model as am       # 모듈의 os·subprocess·time·hashlib·Path 를 patch 하려고 모듈째
from backend.app.analysis_compat import km101, saved_km101, validate_result  # 목차 결과 검증·km101 투영
from backend.app.analysis_embedding import HarrierEmbedding                 # Harrier 임베딩 모델 수명·인코딩
from backend.app.analysis_model import LlamaTextModel, configured_model_path  # llama-server 기반 텍스트 모델
from backend.app.analysis_model_spec import DEFAULT_SPEC                    # 기본 GGUF 사양(문맥·출력 예약 등)
from backend.app.errors import DomainError                                  # 화면에 보일 오류(status·code)
from test_analysis_topics import source as make_source                      # 문장 목록 → 검증된 고정 입력


class CompatTests(unittest.TestCase):
    """analysis_compat: anchor 목차 v5 결과 검증과 km101 투영. v4 이하 읽기는 삭제되어 검사하지 않는다."""

    @classmethod
    def setUpClass(cls):
        # 함수 안 import: 다른 모듈의 TestCase 를 모듈 맨 위에서 import 하면 unittest 가 이 파일에서도 그 테스트를 찾아 함께 돌린다.
        from test_analysis_projection import ProjectionTests
        # cls.v4 는 옛 이름이 남은 것이고 값은 지금 형식(schema_version=5)의 목차 결과다.
        cls.source, cls.v4 = ProjectionTests().fixture(make_source(['안전 점검한다.']))

    def assertCode(self, code, result, call=validate_result):
        """call(result, self.source) 가 DomainError 를 내고 그 code 가 기대값인지 확인한다."""
        with self.assertRaises(DomainError) as caught:
            call(result, self.source)
        self.assertEqual(caught.exception.code, code)

    def mutate(self, base, change):
        """base 의 깊은 복사본에 change 를 적용해 돌려준다(공유 fixture 를 테스트끼리 오염시키지 않게)."""
        value = copy.deepcopy(base)
        change(value)
        return value

    def test_v5_chapter_result_rejects_whole_summary(self):
        """목차 결과 최상위에 summary·tags 가 있거나 종류가 다르면 RESULT_INVALID, 형식 버전이 다르면 RESULT_SOURCE_MISMATCH."""
        validate_result(self.v4, self.source)
        self.assertEqual(self.v4['schema_version'], 5)
        self.assertCode('RESULT_INVALID', self.mutate(self.v4, lambda v: v.update(summary='x')))
        self.assertCode('RESULT_INVALID', self.mutate(self.v4, lambda v: v.update(tags=['x'])))
        self.assertCode('RESULT_INVALID', self.mutate(self.v4, lambda v: v.update(analysis_kind='full')))
        self.assertCode('RESULT_SOURCE_MISMATCH', self.mutate(self.v4, lambda v: v.update(schema_version=4)))

    def test_corrupt_v4_chapters_are_coded_not_server_errors(self):
        """손상된 chapters(null·숫자·문자열 원소, 빈 dict, 빈 목록, 목록 아님)는 500 이 아니라 PARTITION_INVALID 다."""
        # W20(v4 판): 저장 결과의 목차 원소가 dict 가 아니면 TypeError(500)가 아니라 PARTITION_INVALID
        # (메서드 이름의 v4 는 옛 이름이고 지금 검사 대상은 v5 결과다)
        for chapters in ([None], [1], ['ab'], [{}], [], 'x', None):
            with self.subTest(chapters=chapters):
                self.assertCode('PARTITION_INVALID', self.mutate(self.v4, lambda v: v.update(chapters=chapters)))

    def test_km101_requires_current_schema(self):
        """정상 v5 결과는 km101 로 투영되고, 옛 형식(schema_version=1)은 km101·saved_km101 모두 SCHEMA_UPGRADE_REQUIRED 다."""
        self.assertEqual(km101(self.v4, self.source)['error_message'], '')
        # saved_km101 은 형식 버전부터 보므로 DB 없이(None) 불러도 그 분기에서 끝난다.
        for call in (km101, lambda r, s: saved_km101(None, r)):
            with self.assertRaises(DomainError) as caught:
                call({'schema_version': 1}, self.source)
            self.assertEqual(caught.exception.code, 'SCHEMA_UPGRADE_REQUIRED')

    def test_saved_km101_requires_snapshot(self):
        """saved_km101: 요청 행이 없으면 SNAPSHOT_INVALID, 최신 완료 요약의 목차 해시가 다르면 요약·태그는 빈 값이다."""
        import sqlite3
        # 실제 Store 대신 saved_km101·current_summary 가 읽는 열만 가진 메모리 DB 를 만든다.
        db = sqlite3.connect(':memory:')
        db.row_factory = sqlite3.Row
        db.execute('CREATE TABLE analysis_requests (id TEXT, source_snapshot TEXT, job_id TEXT)')
        db.execute('CREATE TABLE summary_runs (job_id TEXT, state TEXT, summary_revision INTEGER, result TEXT)')
        with self.assertRaises(DomainError) as caught:
            saved_km101(db, self.v4)
        self.assertEqual(caught.exception.code, 'SNAPSHOT_INVALID')
        db.execute('INSERT INTO analysis_requests VALUES (?,?,?)', (self.v4['request_id'], self.source.model_dump_json(), 'j'))
        # 수정 대본은 지금 저장본(capture_source)으로 만든다. 이 메모리 DB 에는 jobs 표가 없어 대역으로 바꾼다.
        patch('backend.app.analysis_compat.capture_source', return_value=self.source).start()
        self.addCleanup(patch.stopall)
        # summary_runs 행이 없으면 current_summary 가 None → 전체 요약은 빈 문자열이다.
        self.assertEqual(saved_km101(db, self.v4)['summary_all_text'], '')
        # 요약이 이 목차에 묶여 있다는 표지는 diagnostics.chapter_hash == chapter_digest(목차) 다.
        from backend.app.summary_context import chapter_digest
        current = json.dumps(dict(summary='요약 문단', tags=['태그'],
                                  diagnostics=dict(chapter_hash=chapter_digest(self.v4['chapters']))))
        db.execute("INSERT INTO summary_runs VALUES ('j','completed',1,?)", (current,))
        db.execute("INSERT INTO summary_runs VALUES ('j','completed',2,?)", (json.dumps(dict(summary='낡음', tags=[], diagnostics=dict(chapter_hash='x'))),))
        self.assertEqual(saved_km101(db, self.v4)['summary_all_text'], '')   # 최신 완료 요약의 목차 해시가 다르면 빈 값
        # 가장 최근(revision 2)의 해시가 틀린 요약을 지우면 revision 1 이 현재 요약이 되어 태그가 실린다.
        db.execute('DELETE FROM summary_runs WHERE summary_revision=2')
        self.assertEqual(saved_km101(db, self.v4)['tag_all_text'], ['태그'])


class FakeTokenizer:
    """transformers 토크나이저 대역. 글자 하나 = 토큰 하나에 특수 토큰 1개를 더한 길이를 돌려준다.

    문자열 하나면 input_ids 목록(HarrierEmbedding._token_count 용), 목록이면 오른쪽을 0 으로 채운
    input_ids·attention_mask 텐서(encode 의 batch 용)를 돌려준다.
    """

    def __call__(self, texts, **options):
        import torch
        if isinstance(texts, str):
            return dict(input_ids=[1] * (len(texts) + 1))
        ids = [[1] * (len(t) + 1) for t in texts]
        width = max(map(len, ids))
        return dict(input_ids=torch.ones((len(ids), width), dtype=torch.long),
                    attention_mask=torch.tensor([[1] * len(r) + [0] * (width - len(r)) for r in ids]))


class EmbeddingTests(unittest.TestCase):
    """analysis_embedding.HarrierEmbedding 의 준비 검사·로딩·인코딩 실패 경로."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.embedding = HarrierEmbedding(SimpleNamespace(cpu_threads=1))
        self.embedding.path = self.path
        # 가짜 snapshot: 파일마다 내용을 그 파일 이름으로 쓰고, 고정 해시 표(HARRIER_HASHES)를 그 해시로 바꾼다.
        hashes = {}
        for name in ae.HARRIER_FILES:
            (self.path / name).write_bytes(name.encode())
            hashes[name] = hashlib.sha256(name.encode()).hexdigest()
        # prepare_analysis.py 가 쓰는 resource.json 과 같은 모양(revision, 가중치 sha256).
        self.manifest = dict(revision=ae.HARRIER_REVISION, sha256={'model.safetensors': hashes['model.safetensors']})
        (self.path / 'resource.json').write_text(json.dumps(self.manifest), encoding='utf-8')
        # HARRIER_BYTES 는 readiness 가 보는 가중치 크기라 가짜 가중치 파일 길이에 맞춘다.
        for p in (patch.object(ae, 'HARRIER_HASHES', hashes), patch.object(ae, 'HARRIER_SHA', hashes['model.safetensors']),
                  patch.object(ae, 'HARRIER_BYTES', len(b'model.safetensors'))):
            p.start()
            self.addCleanup(p.stop)

    def transformers(self, model=None):
        """start 안의 `from transformers import ...` 가 받을 가짜 transformers 모듈을 sys.modules 에 끼운다.

        AutoModel.from_pretrained(...).eval() 은 model(없으면 문자열 'model')을 돌려준다.
        """
        module = ModuleType('transformers')
        module.AutoTokenizer = SimpleNamespace(from_pretrained=lambda *a, **k: FakeTokenizer())
        module.AutoModel = SimpleNamespace(from_pretrained=lambda *a, **k: SimpleNamespace(eval=lambda: model or 'model'))
        return patch.dict(sys.modules, {'transformers': module})

    def test_invalid_limits(self):
        """batch 크기 0(허용 1~64)이나 토큰 한도 16(허용 32~32768)은 생성자에서 ValueError 다."""
        for env in ({'SUBTITLE_EMBEDDING_BATCH_SIZE': '0'}, {'SUBTITLE_EMBEDDING_MAX_TOKENS': '16'}):
            with patch.dict(os.environ, env), self.assertRaises(ValueError):
                HarrierEmbedding(SimpleNamespace(cpu_threads=1))

    def test_verified_start_is_cached(self):
        """이미 열린 모델은 다시 열지 않고, 닫았다 열어도 파일 서명이 같으면 SHA256 을 다시 계산하지 않는다."""
        with self.transformers():
            self.embedding.start(lambda: None)
            self.assertEqual(self.embedding.model, 'model')
            self.embedding.start(lambda: None)           # already loaded
            self.embedding.close()
            with patch.object(ae.hashlib, 'sha256', side_effect=AssertionError('rehashed')):
                self.embedding.start(lambda: None)       # signature unchanged: no re-hash
        self.assertGreater(self.embedding.metrics['load_seconds'], 0)

    def test_snapshot_mismatches_fail_closed(self):
        """resource.json 리비전 불일치, 파일 내용 변조, 기록된 가중치 해시 불일치는 모두 503 이고 모델이 남지 않는다."""
        # 각 경우는 setUp 을 다시 불러 새 snapshot·새 객체(verified 없음)에서 시작한다.
        cases = [lambda: (self.path / 'resource.json').write_text(json.dumps(dict(self.manifest, revision='x'))),
                 lambda: (self.path / 'config.json').write_bytes(b'tampered'),
                 lambda: (self.path / 'resource.json').write_text(json.dumps(dict(self.manifest, sha256={'model.safetensors': 'x'})))]
        for mutate in cases:
            with self.subTest(mutate=mutate):
                self.setUp()
                mutate()
                with self.transformers(), self.assertRaises(DomainError) as caught:
                    self.embedding.start(lambda: None)
                self.assertEqual(caught.exception.status, 503)
                self.assertIsNone(self.embedding.model)

    def test_interrupt_during_load_is_propagated(self):
        """해시 확인 도중의 취소(InterruptedError)는 503 으로 바뀌지 않고 그대로 올라가며 반쯤 연 모델을 닫는다."""
        calls = []
        # 첫 호출은 start 맨 앞의 check(), 두 번째는 _verify_snapshot 의 첫 블록 읽기 때다.
        def check():
            calls.append(1)
            if len(calls) == 2:
                raise InterruptedError()
        with self.transformers(), self.assertRaises(InterruptedError):
            self.embedding.start(check)
        self.assertIsNone(self.embedding.model)

    def test_encode_failure_paths(self):
        """encode: 한 글자도 한도를 넘으면 409, 반 나누기가 고르지 않아도 한 벡터, CPU 계산 실패 503, 취소는 그대로."""
        import torch
        # 모델을 직접 넣어 두면 start 가 바로 돌아오므로 파일 로딩 없이 encode 만 시험한다(장치는 CPU).
        self.embedding.tokenizer = FakeTokenizer()
        self.embedding.max_tokens = 1
        self.embedding.model = object()
        # 한도 1: '가'·'나' 한 글자도 2토큰이라 더 나눌 수 없어 409 다.
        with self.assertRaisesRegex(DomainError, '문맥 한도'):
            self.embedding.encode(['가나'], lambda: None)
        # 한도 3: '가나다라마'(6토큰) → '가나' + '다라마'(4토큰) → '다' + '라마' 로 세 조각이 되어도 결과는 문맥당 한 벡터다.
        self.embedding.max_tokens = 3
        self.embedding.model = lambda **batch: SimpleNamespace(last_hidden_state=torch.ones((*batch['input_ids'].shape, 2)))
        self.assertEqual(len(self.embedding.encode(['가나다라마'], lambda: None)), 1)  # uneven split
        self.embedding.max_tokens = 3
        def broken(**batch): raise RuntimeError('native')
        self.embedding.model = broken
        with self.assertRaises(DomainError) as caught:
            self.embedding.encode(['가나다라', '가'], lambda: None)
        self.assertEqual(caught.exception.status, 503)
        def interrupted(**batch): raise InterruptedError()
        self.embedding.model = interrupted
        with self.assertRaises(InterruptedError):
            self.embedding.encode(['가'], lambda: None)


class LlamaModelTests(unittest.TestCase):
    """analysis_model.LlamaTextModel 의 준비·서버 수명·요청·응답 검증 분기. 실제 llama-server 는 띄우지 않는다."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        # 5바이트 가짜 GGUF 와 가짜 실행기. spec 의 expected_bytes·sha256 을 이 파일에 맞춰 readiness·해시 검증을 통과시킨다.
        self.weights = self.path / 'model.gguf'
        self.weights.write_bytes(b'valid')
        self.binary = self.path / 'server.exe'
        self.binary.write_bytes(b'x')
        spec = replace(DEFAULT_SPEC, expected_bytes=5, sha256=hashlib.sha256(b'valid').hexdigest())
        self.model = LlamaTextModel(SimpleNamespace(cpu_threads=2), spec=spec)
        self.model.model, self.model.binary = self.weights, self.binary

    def test_configured_model_path_reads_the_named_env(self):
        """configured_model_path 는 넘겨받은 이름의 환경변수가 있으면 그 경로를 그대로 쓴다."""
        with patch.dict(os.environ, {'A_MODEL': str(self.path / 'a')}):
            self.assertEqual(configured_model_path(DEFAULT_SPEC, 'A_MODEL'), self.path / 'a')

    def test_unavailable_model_is_rejected_before_hashing(self):
        """실행기 파일이 없으면 GGUF 해시를 계산하기 전에 readiness 의 '준비해주세요' 문구로 409 다."""
        # b'short' 도 5바이트라 크기 조건은 맞는다. 거절 이유는 실행기 파일이 없다는 것이다.
        self.weights.write_bytes(b'short')
        self.binary.unlink()
        with self.assertRaisesRegex(DomainError, '준비해주세요'):
            self.model.start(lambda: None)

    def test_summary_prompt_tokens_use_summary_system_prompt(self):
        """summary_prompt_tokens 는 요약 시스템 프롬프트로 템플릿을 적용해 세고, 템플릿 응답이 문자열이 아니면 503 이다."""
        # 첫 요청은 /apply-template(렌더한 문자열), 두 번째는 /tokenize(토큰 목록) 응답이다.
        with patch.object(self.model, 'request', side_effect=[{'prompt': 'x'}, {'tokens': [1, 2]}]) as request:
            self.assertEqual(self.model.summary_prompt_tokens('p'), 2)
        self.assertEqual(request.call_args_list[0].args[1]['messages'][0]['content'], am.SUMMARY_SYSTEM_PROMPT)
        with patch.object(self.model, 'request', return_value={'prompt': 3}), self.assertRaises(DomainError):
            self.model.prompt_tokens('p')

    def test_messages_are_os_neutral(self):
        """준비 안내(크기 불일치)와 해시 검증 실패 문구가 Windows 배치와 Linux start_linux.sh 를 함께 안내한다."""
        # 3바이트: 크기 불일치라 readiness 가 거절한다.
        self.weights.write_bytes(b'bad')
        reason = self.model.readiness()['reason']
        self.assertIn('Linux: start_linux.sh', reason)
        # 5바이트지만 내용이 달라 readiness 는 통과하고 _verify_weights 의 해시 불일치 409 가 된다.
        self.weights.write_bytes(b'wrong')
        with self.assertRaisesRegex(DomainError, 'start_linux.sh'):
            self.model.start(lambda: None)

    def test_request_deadline_shortens_timeout(self):
        """deadline 이 남아 있으면 요청을 보내고, timeout 은 min(요청 timeout, 남은 시간)이라 30초를 넘지 않는다."""
        import time
        self.model.deadline = time.monotonic() + 100
        self.model.port = 1
        # urllib 의 응답은 with 문으로 쓰이므로 __enter__ 가 JSON 바이트 스트림을 돌려주게 한다.
        response = MagicMock()
        response.__enter__.return_value = io_json({'ok': True})
        with patch.object(self.model.opener, 'open', return_value=response) as opener:
            self.assertEqual(self.model.request('/health', {'a': 1}, timeout=30), {'ok': True})
        self.assertLessEqual(opener.call_args.kwargs['timeout'], 30)

    def test_start_reuses_running_and_verified_process(self):
        """살아 있는 서버는 다시 띄우지 않고, 서버가 사라져 다시 띄울 때도 GGUF 서명이 같으면 해시를 다시 계산하지 않는다."""
        # poll() 이 None 이면 살아 있는 프로세스다. request(/health)·메모리 측정은 대역으로 막는다.
        process = MagicMock()
        process.poll.return_value = None
        with patch.object(am.subprocess, 'Popen', return_value=process) as spawn, \
             patch.object(self.model, 'request', return_value={}), \
             patch.object(self.model, '_record_memory'):
            self.model.start(lambda: None)
            self.model.start(lambda: None)        # running: no second process
            self.model.process = None
            with patch.object(am.hashlib, 'sha256', side_effect=AssertionError('rehashed')):
                self.model.start(lambda: None)    # verified signature reused
        self.assertEqual(spawn.call_count, 2)

    def test_await_server_paths(self):
        """_await_server: 프로세스가 없으면 503, /health 가 한 번 실패한 뒤 응답하면 통과, 180초가 지나면 close 후 503."""
        self.model.process = None
        with self.assertRaises(DomainError):
            self.model._await_server(lambda: None)
        process = MagicMock()
        process.poll.return_value = None
        self.model.process = process
        # 모델 로딩 중 /health 의 실패(URLError)는 다시 묻는 경로다. sleep 은 대역이라 기다리지 않는다.
        with patch.object(self.model, 'request', side_effect=[urllib.error.URLError('x'), {}]), \
             patch.object(am.time, 'sleep'):
            self.model._await_server(lambda: None)
        # monotonic: 첫 값 0 으로 deadline=180 을 잡고, 다음 값 200 이 while 조건을 거짓으로 만들어 바로 시간 초과다.
        with patch.object(am.time, 'monotonic', side_effect=[0, 200]), patch.object(self.model, 'close') as close:
            with self.assertRaisesRegex(DomainError, '시간이 초과'):
                self.model._await_server(lambda: None)
        close.assert_called_once()

    def test_token_count_validation(self):
        """/tokenize 응답이 정수 목록이 아니면(문자열 섞임, 목록 아님, dict 아님, bool) 503 이다."""
        # True 는 int 의 하위형이지만 token_count 는 type(...) is int 로 엄격히 본다.
        for response in ({'tokens': [1, 'x']}, {'tokens': 'x'}, [], {'tokens': [True]}):
            with patch.object(self.model, 'request', return_value=response), self.assertRaises(DomainError):
                self.model.token_count('text')

    def test_generate_failure_and_deadline(self):
        """generate: 통신 실패 503, deadline 이 지난 뒤의 통신 실패 INFERENCE_TIMEOUT, usage 형식 이상 503, 문맥 초과 409.

        장치가 CPU 라 generate 의 GPU 재시도 분기는 타지 않고 _generate_once 의 오류가 그대로 올라온다.
        """
        import time
        model = self.model
        # start·prompt_tokens 는 대역이라 서버 없이 _generate_once 의 생성 요청 단계까지 간다.
        with patch.object(model, 'start'), patch.object(model, 'prompt_tokens', return_value=10), \
             patch.object(model, 'request', side_effect=OSError('reset')):
            with self.assertRaises(DomainError) as caught:
                model.generate('p', {}, lambda: None)
            self.assertEqual(caught.exception.status, 503)
            # request 가 대역이라 deadline 검사는 _generate_once 의 except 갈래(통신 실패 뒤 시각 확인)에서 일어난다.
            model.deadline = time.monotonic() - 1
            with self.assertRaises(DomainError) as caught:
                model.generate('p', {}, lambda: None)
            self.assertEqual(caught.exception.code, 'INFERENCE_TIMEOUT')
        model.deadline = None
        # 응답 본문은 정상이지만 usage 가 dict 가 아니라 '토큰 사용량 응답' 503 이다.
        ok = {'choices': [{'finish_reason': 'stop', 'message': {'content': '{"a":1}'}}], 'usage': 'x'}
        with patch.object(model, 'start'), patch.object(model, 'prompt_tokens', return_value=10), \
             patch.object(model, 'request', return_value=ok), self.assertRaises(DomainError):
            model.generate('p', {}, lambda: None, system_prompt='s')
        # 프롬프트 100만 토큰 + 출력 예약 + 여유가 문맥 창을 넘으므로 요청 전에 409 다.
        with patch.object(model, 'start'), patch.object(model, 'prompt_tokens', return_value=10 ** 6), \
             self.assertRaises(DomainError) as caught:
            model.generate('p', {}, lambda: None)
        self.assertEqual(caught.exception.status, 409)

    def test_record_memory_posix_and_windows(self):
        """_record_memory: 프로세스 없음은 건너뜀, POSIX 는 /proc VmHWM(kB→바이트), 못 읽으면 값 유지, Windows 는 실제 카운터."""
        self.model._record_memory()  # no process
        self.model.process = SimpleNamespace(pid=os.getpid())
        # 모듈의 os 를 name='posix' 인 대역으로 바꿔 Windows 에서도 Linux 갈래를 실행한다(getenv 는 진짜를 그대로 쓴다).
        posix = SimpleNamespace(name='posix', getenv=os.getenv)
        status = 'Name:\tllama\nVmHWM:\t  2048 kB\nVmRSS:\t 1024 kB\n'
        with patch.object(am, 'os', posix), patch.object(am.Path, 'read_text', return_value=status):
            self.model._record_memory()
        self.assertEqual(self.model.metrics['peak_rss_bytes'], 2048 * 1024)
        # 읽기 실패(OSError), 숫자 아님(ValueError), VmHWM 줄 없음(StopIteration)은 예외 없이 이전 최댓값을 둔다.
        for failure in (OSError('gone'), 'VmHWM:\tbad kB\n', 'nothing\n'):
            kwargs = {'side_effect': failure} if isinstance(failure, Exception) else {'return_value': failure}
            with patch.object(am, 'os', posix), patch.object(am.Path, 'read_text', **kwargs):
                self.model._record_memory()
        self.assertEqual(self.model.metrics['peak_rss_bytes'], 2048 * 1024)
        if os.name == 'nt':
            self.model._record_memory()  # real Windows counters for this test process
            self.assertGreater(self.model.metrics['peak_rss_bytes'], 2048 * 1024)
            self.model.process = SimpleNamespace(pid=0)  # OpenProcess fails: unchanged
            before = self.model.metrics['peak_rss_bytes']
            self.model._record_memory()
            self.assertEqual(self.model.metrics['peak_rss_bytes'], before)


def io_json(value):
    """value 를 JSON 바이트로 담은 스트림. LlamaTextModel.request 의 json.load(response) 가 읽는다."""
    import io
    return io.BytesIO(json.dumps(value).encode())


if __name__ == '__main__':
    unittest.main()
