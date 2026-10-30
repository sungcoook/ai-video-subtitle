"""White-box paths for analysis_boundaries, analysis_compat, analysis_embedding and analysis_model.

No Harrier/llama model is loaded: tokenizers, models, processes and HTTP are doubles.
"""
import copy
from dataclasses import replace
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace, ModuleType
import unittest
from unittest.mock import MagicMock, patch
import urllib.error

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from backend.app import analysis_boundaries as ab
from backend.app import analysis_embedding as ae
from backend.app import analysis_model as am
from backend.app.analysis_boundaries import (BoundarySettings, agenda_hints, boundary_features, context_units,
                                             detect_boundaries, segment_dp)
from backend.app.analysis_compat import km101, native_v1, saved_km101, validate_result
from backend.app.analysis_embedding import HarrierEmbedding
from backend.app.analysis_model import LlamaTextModel, configured_model_path
from backend.app.analysis_model_spec import BASELINE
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


class BoundarySettingsTests(unittest.TestCase):
    def test_each_invalid_group(self):
        for changes in (dict(unit_chars=0), dict(unit_chars=1.0), dict(unit_max_chars=10, unit_chars=20),
                        dict(min_chapter_ms=-1), dict(min_chapter_ms=1.5), dict(context_windows=[2]),
                        dict(context_windows=()), dict(context_windows=(0,)), dict(context_windows=(1.0,)),
                        dict(min_depth=-1), dict(transition_weight=math.inf), dict(max_similarity=math.nan),
                        dict(max_similarity=1.1), dict(single_gap_similarity=math.nan),
                        dict(single_gap_similarity=-.1), dict(complexity_penalty=math.inf),
                        dict(complexity_penalty=-1), dict(refine_radius_ms=1.0), dict(refine_radius_ms=130000),
                        dict(refine_max_candidates=1), dict(refine_max_candidates=2.0),
                        dict(refine_context_chars=10), dict(refine_context_chars=50.0),
                        dict(refine_min_gain=math.nan), dict(refine_min_gain=-1)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                BoundarySettings(**changes)
        self.assertEqual(BoundarySettings(complexity_penalty=.5).complexity_penalty, .5)

    def test_from_environment(self):
        env = {'SUBTITLE_BOUNDARY_CONTEXT_WINDOWS': '3, ,5', 'SUBTITLE_BOUNDARY_COMPLEXITY_PENALTY': '0.25',
               'SUBTITLE_BOUNDARY_MAX_CHAPTERS': '4', 'SUBTITLE_BOUNDARY_MIN_DEPTH': '0.1'}
        with patch.dict(os.environ, env):
            settings = BoundarySettings.from_environment()
        self.assertEqual((settings.context_windows, settings.complexity_penalty, settings.max_chapters,
                          settings.min_depth), ((3, 5), .25, 4, .1))
        with patch.dict(os.environ, {'SUBTITLE_BOUNDARY_MAX_CHAPTERS': 'many'}), self.assertRaises(ValueError):
            BoundarySettings.from_environment()


class ContextUnitTests(unittest.TestCase):
    def test_grouping_paths(self):
        settings = BoundarySettings(unit_chars=10, unit_max_chars=20, unit_max_ms=5000)
        rows = [row(0, '   '), row(1, '가' * 15), row(2, '나' * 15),          # blank skipped; max chars split
                row(3, '다' * 4, start=3000), row(4, '라' * 4, start=9000),     # max ms split before row 4
                row(5, '마' * 10 + '.', start=10000), row(6, '바', start=11000)]  # sentence end; short tail merged
        units = context_units(rows, settings)
        self.assertEqual([[r.id for r in unit] for unit in units], [['s1'], ['s2', 's3'], ['s4', 's5', 's6']])
        self.assertEqual([[r.id for r in u] for u in context_units([row(0, '짧')], settings)], [['s0']])
        long_ms = [row(0, '가' * 12, start=0, end=6000)]
        self.assertEqual(len(context_units(long_ms + [row(1, '나' * 12, start=6000)], settings)), 2)

    def test_agenda_hints(self):
        units = [None] * 10
        texts = ['오늘 교육 목차를 살펴보겠습니다', '1. 안전 수칙', '2. 장비 점검', '설명', '3. 정리']
        hints, protected = agenda_hints(units, texts + [''] * 5)
        self.assertEqual([h['title'] for h in hints], ['안전 수칙', '장비 점검'])
        self.assertEqual(protected, {1, 2})
        self.assertEqual(agenda_hints(units, ['목차를 알아보겠습니다', '1. ', '2. 끝'] + [''] * 7), ([], set()))
        self.assertEqual(agenda_hints(units, ['목차를 알아보겠습니다', '1. 질문', '2. 끝'] + [''] * 7), ([], set()))
        self.assertEqual(agenda_hints(units, ['목차를 알아보겠습니다', '1. 하나', '보통'] + [''] * 7), ([], set()))
        # Prose before the list is skipped; a list running to the search limit ends the scan.
        hints, _ = agenda_hints([None] * 4, ['오늘 강의 목차', '소개', '1. 가', '2. 나'])
        self.assertEqual([h['unit'] for h in hints], [2, 3])


class BoundaryFeatureTests(unittest.TestCase):
    def features(self, texts, vectors, hints=(), hint_vectors=None, settings=None):
        units = [(row(i, t),) for i, t in enumerate(texts)]
        vectors = np.asarray(vectors, dtype=float)
        hint_vectors = np.asarray(hint_vectors if hint_vectors is not None else np.zeros((0, vectors.shape[1])))
        return boundary_features(units, texts, vectors, hint_vectors, list(hints), set(), settings or loose())

    def test_transition_and_continuation_reasons(self):
        texts = ['도입 설명입니다 길게', '지금부터 본론입니다', '퀴즈를 풀어보겠습니다', '그럼 시작합니다',
                 '그러나 예외가 있죠?', '그리고 답입니다', '네', '설명하는데요', '1. 첫째 항목', '보통 문장입니다']
        vectors = np.eye(len(texts))
        features, diagnostics = self.features(texts, vectors)
        reasons = {f['unit']: f['reasons'] for f in features[1:-1]}
        self.assertIn('major_transition', reasons[1])
        self.assertIn('activity_transition', reasons[2])
        self.assertIn('weak_transition', reasons[3])
        self.assertIn('discourse_continuation', reasons[4])
        self.assertIn('question_answer', reasons[5])
        self.assertIn('short_reply_before', reasons[7])
        self.assertIn('explanation_follows', reasons[8])
        self.assertIn('enumeration_not_chapter', reasons[8])
        self.assertEqual(len(diagnostics['similarities']), len(texts) - 1)

    def test_single_gap_and_agenda_change(self):
        features, _ = self.features(['첫 주제 설명입니다', '둘째 주제 설명입니다'], [[1, 0], [0, 1]])
        self.assertIn('single_gap', features[1]['reasons'])
        self.assertGreater(features[1]['single_gap_strength'], 0)
        hints = [{'title': 'a', 'unit': 0}, {'title': 'b', 'unit': 1}]
        features, _ = self.features(['가 설명입니다 길게', '가 설명입니다 길게', '나 설명입니다 길게', '나 설명입니다 길게'],
                                    [[1, 0], [1, 0], [0, 1], [0, 1]], hints, [[1, 0], [0, 1]])
        self.assertIn('ordered_agenda_change', features[2]['reasons'])
        self.assertIn('multiscale_semantic_peak', features[2]['reasons'])


class SegmentDpTests(unittest.TestCase):
    def test_guards_and_fixed_penalty(self):
        units = [(row(i, '설명 문장입니다'),) for i in range(3)]
        texts = ['설명 문장입니다'] * 3
        vectors = np.asarray([[1., 0], [1, 0], [0, 1]])
        features = [{'unit': i, 'score': 0.0, 'eligible': True} for i in range(4)]
        with self.assertRaises(DomainError) as caught:
            segment_dp(units, texts, vectors, features, np.zeros((0, 2)), [], loose(max_units=2))
        self.assertEqual(caught.exception.code, 'TOO_MANY_ANALYSIS_UNITS')
        with self.assertRaises(DomainError) as caught:
            segment_dp([], [], np.zeros((0, 2)), [], np.zeros((0, 2)), [], loose())
        self.assertEqual(caught.exception.code, 'NO_TEXT')
        bounds, info = segment_dp(units, texts, vectors, features, np.zeros((0, 2)), [], loose(complexity_penalty=0.0))
        self.assertEqual(info['per_extra_chapter_penalty'], 0.0)
        self.assertEqual(bounds[0], 0)

    def test_agenda_aligned_solution(self):
        texts = ['가 설명입니다'] * 2 + ['나 설명입니다'] * 2
        units = [(row(i, t),) for i, t in enumerate(texts)]
        vectors = np.asarray([[1., 0], [1, 0], [0, 1], [0, 1]])
        features = [{'unit': i, 'score': 0.0, 'eligible': True} for i in range(5)]
        hints = [{'title': 'a', 'unit': 0}, {'title': 'b', 'unit': 2}]
        bounds, info = segment_dp(units, texts, vectors, features, np.asarray([[1., 0], [0, 1]]), hints, loose())
        self.assertEqual(bounds, [0, 2, 4])
        self.assertGreater(info['solutions'][0]['agenda_count_prior'], 0)


class Embedding:
    fingerprint = 'synthetic'
    def __init__(self, vectors):
        self.vectors, self.metrics = vectors, {}
    def encode(self, texts, check):
        return self.vectors(texts) if callable(self.vectors) else self.vectors


class DetectBoundariesTests(unittest.TestCase):
    def test_embedding_and_unit_guards(self):
        s = make_source(['안전 점검한다.', '장비 정리한다.'])
        for vectors, code in (([[1, 0], [1]], 'EMBEDDING_INVALID'), ([[1, 0]], 'EMBEDDING_INVALID'),
                              ([[1, 0], [math.nan, 1]], 'EMBEDDING_INVALID'), ([[0, 0], [1, 0]], 'EMBEDDING_INVALID'),
                              ([1, 2], 'EMBEDDING_INVALID')):
            with self.subTest(vectors=vectors), self.assertRaises(DomainError) as caught:
                detect_boundaries(s, Embedding(vectors), lambda: None, loose())
            self.assertEqual(caught.exception.code, code)
        with self.assertRaises(DomainError) as caught:
            detect_boundaries(s, Embedding([[1, 0], [0, 1]]), lambda: None, loose(max_units=1))
        self.assertEqual(caught.exception.code, 'TOO_MANY_ANALYSIS_UNITS')
        empty = SimpleNamespace(segments=[row(0, '  ')])
        with self.assertRaises(DomainError) as caught:
            detect_boundaries(empty, Embedding([]), lambda: None, loose())
        self.assertEqual(caught.exception.code, 'NO_TEXT')

    def test_default_settings_from_environment(self):
        s = make_source(['안전 점검한다.'])
        with patch.object(BoundarySettings, 'from_environment', return_value=loose()) as env:
            chapters, _ = detect_boundaries(s, Embedding(lambda texts: [[1., 0.] for _ in texts]), lambda: None)
        env.assert_called_once()
        self.assertEqual(len(chapters), 1)


class CompatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from test_analysis_projection import ProjectionTests
        from test_analysis_topics import topic
        from backend.app.analysis_validation import partition
        helper = ProjectionTests()
        cls.source, cls.v3 = helper.fixture(make_source(['안전 점검한다.']))
        chapter = partition(dict(chapters=[topic([dict(id='s0', text='안전 점검한다.')])]), cls.source.segments)[0]
        chapter['id'] = 'chapter-001'; chapter['key_facts'][0]['id'] = 'chapter-001-fact-01'
        cls.v2 = dict(copy.deepcopy(cls.v3), schema_version=2, chapters=[chapter], summary=chapter['summary'],
                      keywords=chapter['keyword_candidates'], summary_evidence=[dict(
                          text=chapter['summary'], evidence_ids=['s0'], chapter_ids=['chapter-001'],
                          fact_ids=['chapter-001-fact-01'])])

    def assertCode(self, code, result, call=validate_result):
        with self.assertRaises(DomainError) as caught:
            call(result, self.source)
        self.assertEqual(caught.exception.code, code)

    def mutate(self, base, change):
        value = copy.deepcopy(base); change(value); return value

    def test_v2_every_mismatch(self):
        validate_result(self.v2, self.source)
        for change in (lambda v: v.update(schema_version=True), lambda v: v.update(snapshot_hash='x'),
                       lambda v: v.update(input_hash='x'), lambda v: v.update(source_revision=9),
                       lambda v: v.update(media={})):
            self.assertCode('RESULT_SOURCE_MISMATCH', self.mutate(self.v2, change))
        for change in (lambda v: v.update(chapters=[]), lambda v: v.update(chapters='x'),
                       lambda v: v['chapters'][0].update(id='chapter-002'),
                       lambda v: v['chapters'][0].update(owned_segment_ids=['missing']),
                       lambda v: v['chapters'][0].pop('title'),
                       lambda v: v['chapters'][0].update(summary='다른'),
                       lambda v: v['chapters'][0]['key_facts'][0].update(id='x'),
                       lambda v: v.update(summary='다른 요약'),
                       lambda v: v['chapters'][0].update(key_facts=['not a fact'])):
            with self.subTest(change=change):
                with self.assertRaises(DomainError):
                    validate_result(self.mutate(self.v2, change), self.source)

    def test_v2_missing_summary_fields_are_coded_not_server_errors(self):
        # Regression D-AC1: missing keys / non-dict facts in a stored v2 result raised KeyError/AttributeError.
        for change in (lambda v: v.pop('summary_evidence'), lambda v: v.pop('summary'),
                       lambda v: v['chapters'][0].update(key_facts=[1])):
            with self.subTest(change=change), self.assertRaises(DomainError):
                validate_result(self.mutate(self.v2, change), self.source)

    def test_v3_summary_and_keyword_conditions(self):
        v3 = copy.deepcopy(self.v3)
        v3.pop('analysis_kind', None)
        v3.update(schema_version=3, summary='안전 점검한다.',
                  summary_evidence=[dict(text='안전 점검한다.', evidence_ids=['s0'])],
                  keywords=[dict(text='안전', evidence_ids=['s0'])])
        validate_result(v3, self.source)
        self.assertCode('RESULT_INVALID', self.mutate(v3, lambda v: v.update(summary='다름')))
        self.assertCode('RESULT_INVALID', self.mutate(v3, lambda v: v.update(keywords=[])))
        self.assertCode('RESULT_INVALID', self.mutate(v3, lambda v: v.update(keywords='안전')))
        self.assertCode('UNSUPPORTED_KEYWORD', self.mutate(v3, lambda v: v.update(
            keywords=[dict(text='점검표', evidence_ids=['s0'])])))

    def test_v4_chapters_only_rejects_summary(self):
        self.assertEqual(self.v3['schema_version'], 4)
        self.assertCode('RESULT_INVALID', self.mutate(self.v3, lambda v: v.update(summary='x')))
        self.assertCode('RESULT_INVALID', self.mutate(self.v3, lambda v: v.update(analysis_kind='full')))
        self.assertCode('RESULT_SOURCE_MISMATCH', self.mutate(self.v3, lambda v: v.update(schema_version=5)))

    def test_native_v1_and_km101_versions(self):
        self.assertEqual(native_v1(self.v2)['schema_version'], 1)
        with self.assertRaises(DomainError):
            native_v1({'schema_version': 7})
        self.assertIn('summary_all_text', km101(self.v2, self.source))
        for call in (km101, lambda r, s: saved_km101(None, r)):
            with self.assertRaises(DomainError) as caught:
                call({'schema_version': 1}, self.source)
            self.assertEqual(caught.exception.code, 'SCHEMA_UPGRADE_REQUIRED')

    def test_saved_km101_requires_snapshot(self):
        import sqlite3
        db = sqlite3.connect(':memory:'); db.row_factory = sqlite3.Row
        db.execute('CREATE TABLE analysis_requests (id TEXT, source_snapshot TEXT)')
        with self.assertRaises(DomainError) as caught:
            saved_km101(db, self.v3)
        self.assertEqual(caught.exception.code, 'SNAPSHOT_INVALID')
        db.execute('INSERT INTO analysis_requests VALUES (?,?)', (self.v3['request_id'], self.source.model_dump_json()))
        self.assertEqual(saved_km101(db, self.v3)['analysis_kind'], 'chapters_only')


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
        import torch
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
        spec = replace(BASELINE, expected_bytes=5, sha256=hashlib.sha256(b'valid').hexdigest())
        self.model = LlamaTextModel(SimpleNamespace(cpu_threads=2), spec=spec)
        self.model.model, self.model.binary = self.weights, self.binary

    def test_configured_model_path_conflict(self):
        with patch.dict(os.environ, {'A_MODEL': str(self.path / 'a'), 'B_MODEL': str(self.path / 'b')}):
            with self.assertRaises(ValueError):
                configured_model_path(BASELINE, ('A_MODEL', 'B_MODEL'))
            self.assertEqual(configured_model_path(BASELINE, 'A_MODEL'), self.path / 'a')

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
