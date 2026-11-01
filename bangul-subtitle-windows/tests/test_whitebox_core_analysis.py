"""analysis_boundaries·analysis_compat·analysis_embedding·analysis_model 의 화이트박스 경로 검사.

- Harrier·llama 모델은 불러오지 않는다. 토크나이저·모델·프로세스·HTTP 는 모두 대역(double)이다.
- analysis_compat 은 현재 형식인 목차 전용 v4 만 검사한다(v2·v3 읽기는 삭제됨).
- 결함 회귀: W20(v4 판, 손상된 저장 목차는 PARTITION_INVALID). analysis_model 은 Linux /proc 메모리 측정과
  OS 중립 안내 문구(prepare_analysis.bat / start_linux.sh)를 검사한다.
"""
import copy
from dataclasses import replace
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace, ModuleType
import unittest
from unittest.mock import MagicMock, patch
import urllib.error

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from backend.app import analysis_embedding as ae
from backend.app import analysis_model as am
from backend.app.analysis_compat import km101, saved_km101, validate_result
from backend.app.analysis_embedding import HarrierEmbedding
from backend.app.analysis_model import LlamaTextModel, configured_model_path
from backend.app.analysis_model_spec import DEFAULT_SPEC
from backend.app.errors import DomainError
from test_analysis_topics import source as make_source


def row(i, text, start=None, end=None):
    start = i * 1000 if start is None else start
    return SimpleNamespace(id=f's{i}', text=text, start_ms=start, end_ms=end if end is not None else start + 900)


def loose(**changes):
    values = dict(unit_chars=1, unit_max_chars=420, min_chapter_ms=0, min_chapter_chars=1,
                  context_windows=(1,), depth_radius=1)
    values.update(changes)
    return BoundarySettings(**values)


class CompatTests(unittest.TestCase):
    """analysis_compat: anchor 목차 v5 결과 검증과 km101 투영. v4 이하 읽기는 삭제되어 검사하지 않는다."""

    @classmethod
    def setUpClass(cls):
        from test_analysis_projection import ProjectionTests
        cls.source, cls.v4 = ProjectionTests().fixture(make_source(['안전 점검한다.']))

    def assertCode(self, code, result, call=validate_result):
        with self.assertRaises(DomainError) as caught:
            call(result, self.source)
        self.assertEqual(caught.exception.code, code)

    def mutate(self, base, change):
        value = copy.deepcopy(base); change(value); return value

    def test_v5_chapter_result_rejects_whole_summary(self):
        validate_result(self.v4, self.source)
        self.assertEqual(self.v4['schema_version'], 5)
        self.assertCode('RESULT_INVALID', self.mutate(self.v4, lambda v: v.update(summary='x')))
        self.assertCode('RESULT_INVALID', self.mutate(self.v4, lambda v: v.update(tags=['x'])))
        self.assertCode('RESULT_INVALID', self.mutate(self.v4, lambda v: v.update(analysis_kind='full')))
        self.assertCode('RESULT_SOURCE_MISMATCH', self.mutate(self.v4, lambda v: v.update(schema_version=4)))

    def test_corrupt_v4_chapters_are_coded_not_server_errors(self):
        # W20(v4 판): 저장 결과의 목차 원소가 dict 가 아니면 TypeError(500)가 아니라 PARTITION_INVALID
        for chapters in ([None], [1], ['ab'], [{}], [], 'x', None):
            with self.subTest(chapters=chapters):
                self.assertCode('PARTITION_INVALID', self.mutate(self.v4, lambda v: v.update(chapters=chapters)))

    def test_km101_requires_current_schema(self):
        self.assertEqual(km101(self.v4, self.source)['error_message'], '')
        for call in (km101, lambda r, s: saved_km101(None, r)):
            with self.assertRaises(DomainError) as caught:
                call({'schema_version': 1}, self.source)
            self.assertEqual(caught.exception.code, 'SCHEMA_UPGRADE_REQUIRED')

    def test_saved_km101_requires_snapshot(self):
        import sqlite3
        db = sqlite3.connect(':memory:'); db.row_factory = sqlite3.Row
        db.execute('CREATE TABLE analysis_requests (id TEXT, source_snapshot TEXT, job_id TEXT)')
        db.execute('CREATE TABLE summary_runs (job_id TEXT, state TEXT, summary_revision INTEGER, result TEXT)')
        with self.assertRaises(DomainError) as caught:
            saved_km101(db, self.v4)
        self.assertEqual(caught.exception.code, 'SNAPSHOT_INVALID')
        db.execute('INSERT INTO analysis_requests VALUES (?,?,?)', (self.v4['request_id'], self.source.model_dump_json(), 'j'))
        self.assertEqual(saved_km101(db, self.v4)['summary_all_text'], '')
        from backend.app.summary_context import chapter_digest
        current = json.dumps(dict(summary='요약 문단', tags=['태그'],
                                  diagnostics=dict(chapter_hash=chapter_digest(self.v4['chapters']))))
        db.execute("INSERT INTO summary_runs VALUES ('j','completed',1,?)", (current,))
        db.execute("INSERT INTO summary_runs VALUES ('j','completed',2,?)", (json.dumps(dict(summary='낡음', tags=[], diagnostics=dict(chapter_hash='x'))),))
        self.assertEqual(saved_km101(db, self.v4)['summary_all_text'], '')   # 최신 완료 요약의 목차 해시가 다르면 빈 값
        db.execute('DELETE FROM summary_runs WHERE summary_revision=2')
        self.assertEqual(saved_km101(db, self.v4)['tag_all_text'], ['태그'])


class FakeTokenizer:
    def __call__(self, texts, **options):
        import torch
        if isinstance(texts, str):
            return dict(input_ids=[1] * (len(texts) + 1))
        ids = [[1] * (len(t) + 1) for t in texts]
        width = max(map(len, ids))
        return dict(input_ids=torch.ones((len(ids), width), dtype=torch.long),
                    attention_mask=torch.tensor([[1] * len(r) + [0] * (width - len(r)) for r in ids]))


class EmbeddingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.embedding = HarrierEmbedding(SimpleNamespace(cpu_threads=1))
        self.embedding.path = self.path
        hashes = {}
        for name in ae.HARRIER_FILES:
            (self.path / name).write_bytes(name.encode())
            hashes[name] = hashlib.sha256(name.encode()).hexdigest()
        self.manifest = dict(revision=ae.HARRIER_REVISION, sha256={'model.safetensors': hashes['model.safetensors']})
        (self.path / 'resource.json').write_text(json.dumps(self.manifest), encoding='utf-8')
        for p in (patch.object(ae, 'HARRIER_HASHES', hashes), patch.object(ae, 'HARRIER_SHA', hashes['model.safetensors']),
                  patch.object(ae, 'HARRIER_BYTES', len(b'model.safetensors'))):
            p.start(); self.addCleanup(p.stop)

    def transformers(self, model=None):
        module = ModuleType('transformers')
        module.AutoTokenizer = SimpleNamespace(from_pretrained=lambda *a, **k: FakeTokenizer())
        module.AutoModel = SimpleNamespace(from_pretrained=lambda *a, **k: SimpleNamespace(eval=lambda: model or 'model'))
        return patch.dict(sys.modules, {'transformers': module})

    def test_invalid_limits(self):
        for env in ({'SUBTITLE_EMBEDDING_BATCH_SIZE': '0'}, {'SUBTITLE_EMBEDDING_MAX_TOKENS': '16'}):
            with patch.dict(os.environ, env), self.assertRaises(ValueError):
                HarrierEmbedding(SimpleNamespace(cpu_threads=1))

    def test_verified_start_is_cached(self):
        with self.transformers():
            self.embedding.start(lambda: None)
            self.assertEqual(self.embedding.model, 'model')
            self.embedding.start(lambda: None)           # already loaded
            self.embedding.close()
            with patch.object(ae.hashlib, 'sha256', side_effect=AssertionError('rehashed')):
                self.embedding.start(lambda: None)       # signature unchanged: no re-hash
        self.assertGreater(self.embedding.metrics['load_seconds'], 0)

    def test_snapshot_mismatches_fail_closed(self):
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
        calls = []
        def check():
            calls.append(1)
            if len(calls) == 2: raise InterruptedError()
        with self.transformers(), self.assertRaises(InterruptedError):
            self.embedding.start(check)
        self.assertIsNone(self.embedding.model)

    def test_encode_failure_paths(self):
        import torch
        self.embedding.tokenizer = FakeTokenizer(); self.embedding.max_tokens = 1
        self.embedding.model = object()
        with self.assertRaisesRegex(DomainError, '문맥 한도'):
            self.embedding.encode(['가나'], lambda: None)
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
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.weights = self.path / 'model.gguf'; self.weights.write_bytes(b'valid')
        self.binary = self.path / 'server.exe'; self.binary.write_bytes(b'x')
        spec = replace(DEFAULT_SPEC, expected_bytes=5, sha256=hashlib.sha256(b'valid').hexdigest())
        self.model = LlamaTextModel(SimpleNamespace(cpu_threads=2), spec=spec)
        self.model.model, self.model.binary = self.weights, self.binary

    def test_configured_model_path_conflict(self):
        with patch.dict(os.environ, {'A_MODEL': str(self.path / 'a'), 'B_MODEL': str(self.path / 'b')}):
            with self.assertRaises(ValueError):
                configured_model_path(DEFAULT_SPEC, ('A_MODEL', 'B_MODEL'))
            self.assertEqual(configured_model_path(DEFAULT_SPEC, 'A_MODEL'), self.path / 'a')

    def test_unavailable_model_is_rejected_before_hashing(self):
        self.weights.write_bytes(b'short')
        self.binary.unlink()
        with self.assertRaisesRegex(DomainError, '준비해주세요'):
            self.model.start(lambda: None)

    def test_summary_prompt_tokens_use_summary_system_prompt(self):
        with patch.object(self.model, 'request', side_effect=[{'prompt': 'x'}, {'tokens': [1, 2]}]) as request:
            self.assertEqual(self.model.summary_prompt_tokens('p'), 2)
        self.assertEqual(request.call_args_list[0].args[1]['messages'][0]['content'], am.SUMMARY_SYSTEM_PROMPT)
        with patch.object(self.model, 'request', return_value={'prompt': 3}), self.assertRaises(DomainError):
            self.model.prompt_tokens('p')

    def test_messages_are_os_neutral(self):
        self.weights.write_bytes(b'bad')
        reason = self.model.readiness()['reason']
        self.assertIn('Linux: start_linux.sh', reason)
        self.weights.write_bytes(b'wrong')
        with self.assertRaisesRegex(DomainError, 'start_linux.sh'):
            self.model.start(lambda: None)

    def test_request_deadline_shortens_timeout(self):
        import time
        self.model.deadline = time.monotonic() + 100
        self.model.port = 1
        response = MagicMock(); response.__enter__.return_value = io_json({'ok': True})
        with patch.object(self.model.opener, 'open', return_value=response) as opener:
            self.assertEqual(self.model.request('/health', {'a': 1}, timeout=30), {'ok': True})
        self.assertLessEqual(opener.call_args.kwargs['timeout'], 30)

    def test_start_reuses_running_and_verified_process(self):
        process = MagicMock(); process.poll.return_value = None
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
        self.model.process = None
        with self.assertRaises(DomainError):
            self.model._await_server(lambda: None)
        process = MagicMock(); process.poll.return_value = None
        self.model.process = process
        with patch.object(self.model, 'request', side_effect=[urllib.error.URLError('x'), {}]), \
             patch.object(am.time, 'sleep'):
            self.model._await_server(lambda: None)
        with patch.object(am.time, 'monotonic', side_effect=[0, 200]), patch.object(self.model, 'close') as close:
            with self.assertRaisesRegex(DomainError, '시간이 초과'):
                self.model._await_server(lambda: None)
        close.assert_called_once()

    def test_token_count_validation(self):
        for response in ({'tokens': [1, 'x']}, {'tokens': 'x'}, [], {'tokens': [True]}):
            with patch.object(self.model, 'request', return_value=response), self.assertRaises(DomainError):
                self.model.token_count('text')

    def test_generate_failure_and_deadline(self):
        import time
        model = self.model
        with patch.object(model, 'start'), patch.object(model, 'prompt_tokens', return_value=10), \
             patch.object(model, 'request', side_effect=OSError('reset')):
            with self.assertRaises(DomainError) as caught:
                model.generate('p', {}, lambda: None)
            self.assertEqual(caught.exception.status, 503)
            model.deadline = time.monotonic() - 1
            with self.assertRaises(DomainError) as caught:
                model.generate('p', {}, lambda: None)
            self.assertEqual(caught.exception.code, 'INFERENCE_TIMEOUT')
        model.deadline = None
        ok = {'choices': [{'finish_reason': 'stop', 'message': {'content': '{"a":1}'}}], 'usage': 'x'}
        with patch.object(model, 'start'), patch.object(model, 'prompt_tokens', return_value=10), \
             patch.object(model, 'request', return_value=ok), self.assertRaises(DomainError):
            model.generate('p', {}, lambda: None, system_prompt='s')
        with patch.object(model, 'start'), patch.object(model, 'prompt_tokens', return_value=10 ** 6), \
             self.assertRaises(DomainError) as caught:
            model.generate('p', {}, lambda: None)
        self.assertEqual(caught.exception.status, 409)

    def test_record_memory_posix_and_windows(self):
        self.model._record_memory()  # no process
        self.model.process = SimpleNamespace(pid=os.getpid())
        posix = SimpleNamespace(name='posix', getenv=os.getenv)
        status = 'Name:\tllama\nVmHWM:\t  2048 kB\nVmRSS:\t 1024 kB\n'
        with patch.object(am, 'os', posix), patch.object(am.Path, 'read_text', return_value=status):
            self.model._record_memory()
        self.assertEqual(self.model.metrics['peak_rss_bytes'], 2048 * 1024)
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
    import io
    return io.BytesIO(json.dumps(value).encode())


if __name__ == '__main__':
    unittest.main()
