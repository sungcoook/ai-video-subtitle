"""summary_generation·summary_service 의 화이트박스 경로 검사.

- 텍스트 모델은 대역(double)만 쓴다. 실제 추론·사용자 데이터는 없다.
- 결함 회귀: W21(소유 구간이 빈 목차는 IndexError 대신 TIME_MISMATCH).
"""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi.testclient import TestClient

from backend.app import summary_generation
from backend.app.analysis_validation import validate_coverage
from backend.app.config import Settings
from backend.app.errors import DomainError
from backend.app.main import create_app
from backend.app.summary_generation import generate, SummaryPolicy, INSTRUCTION
from test_analysis_topics import source
from test_summary import Model, PipelineModel


def counting(model, limit=10, huge=10 ** 9, when=None):
    """Prompt-token double: small counts until `when(value)` or call number `limit`."""
    calls = []
    def count(value):
        calls.append(value)
        return huge if (when(value) if when else len(calls) > limit) else 10
    model.summary_prompt_tokens = count
    return calls


class SummaryGenerationBasisTests(unittest.TestCase):
    def setUp(self):
        self.source = source(['장비를 점검합니다.', '도구를 정리합니다.'])

    def assertCode(self, code, call):
        with self.assertRaises(DomainError) as caught:
            call()
        self.assertEqual(caught.exception.code, code)

    def test_checkpoint_shape(self):
        for checkpoint in ([], {'cache': []}):
            self.assertCode('CHECKPOINT_INVALID', lambda: generate(self.source, PipelineModel(), lambda: None,
                                                                   checkpoint=checkpoint))

    def test_source_limit(self):
        with patch.object(summary_generation, 'POLICY', SummaryPolicy(max_source_chars=5)):
            self.assertCode('SUMMARY_LIMIT', lambda: generate(self.source, PipelineModel(), lambda: None))

    def test_minimal_input_cannot_fit(self):
        model = PipelineModel(); counting(model, limit=0)
        self.assertCode('SUMMARY_INPUT_TOO_LONG', lambda: generate(self.source, model, lambda: None))

    def test_request_rechecks_context_limit(self):
        model = PipelineModel(); counting(model, limit=3)  # split, note request, final fit; summary request fails
        self.assertCode('SUMMARY_INPUT_TOO_LONG', lambda: generate(self.source, model, lambda: None))

    def test_compression_level_limit(self):
        model = PipelineModel(); counting(model, when=lambda value: value.startswith(INSTRUCTION))
        with patch.object(summary_generation, 'POLICY', SummaryPolicy(max_compression_levels=0)):
            self.assertCode('SUMMARY_INPUT_TOO_LONG', lambda: generate(self.source, model, lambda: None))

    def test_diagnostic_write_failure_never_masks_model_error(self):
        model = PipelineModel()
        def broken(*_args):
            error = DomainError('모델 오류', 503); error.code = 'MODEL_DOWN'; raise error
        model.generate = broken
        def diagnostic(_record): raise OSError('disk full')
        with self.assertLogs('uvicorn.error', level='WARNING'):
            self.assertCode('MODEL_DOWN', lambda: generate(self.source, model, lambda: None, diagnostic=diagnostic))

    def test_invalid_cached_output_is_regenerated(self):
        saved = []
        model = PipelineModel()
        generate(self.source, model, lambda: None, save=lambda value: saved.append(deepcopy(value)))
        checkpoint = saved[-1]
        checkpoint['cache'] = {key: {'wrong': 1} for key in checkpoint['cache']}
        events, again = [], PipelineModel()
        result = generate(self.source, again, lambda: None, checkpoint=checkpoint, diagnostic=events.append)
        self.assertTrue(result['summary'])
        self.assertEqual(len(again.calls), 2)
        self.assertIn('checkpoint_cache_invalidated', {e['event'] for e in events})


class CoverageRegressionTests(unittest.TestCase):
    def test_empty_owned_chapter_is_a_domain_error(self):
        # Regression: an empty chapter raised IndexError (generic failure) instead of a partition error.
        s = source(['장비를 점검합니다.'])
        chapters = [dict(id='c1', owned_segment_ids=['s0'], start_ms=0, end_ms=9000),
                    dict(id='c2', owned_segment_ids=[], start_ms=0, end_ms=0)]
        with self.assertRaises(DomainError) as caught:
            validate_coverage(chapters, s.segments)
        self.assertEqual(caught.exception.code, 'TIME_MISMATCH')


class SummaryServiceBasisTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.settings = Settings(root=Path(temp.name))
        self.client = TestClient(create_app(self.settings, model_factory=lambda _: None, analysis_factory=Model,
                                            summary_factory=Model, summary_auto_enabled=True))
        self.client.__enter__(); self.addCleanup(lambda: self.client.__exit__(None, None, None))
        self.store, self.worker = self.client.app.state.store, self.client.app.state.worker
        self.summaries = self.client.app.state.summaries
        submit = patch.object(self.worker, 'submit_summary'); self.submit = submit.start(); self.addCleanup(submit.stop)
        self.make('a')
        analyses = self.client.app.state.analyses
        for rid in analyses.recover('a', enqueue=False):
            analyses.execute(rid)

    def make(self, jid, complete=True):
        media = self.settings.root / f'{jid}.mp4'; media.write_bytes(b'x')
        bid = self.store.register([dict(id=jid, name=f'{jid}.mp4', relative_path=f'{jid}.mp4', path=media,
                                        digest=jid * 64, duration=60)])
        if complete:
            self.store.start(bid, 'turbo')
            self.store.complete(jid, [dict(start=0, end=20, text='작업 전에 장비를 점검합니다.'),
                                      dict(start=25, end=50, text='작업 후에는 도구 3개를 정리합니다.')])
            self.store.finish_batch(bid)

    def runs(self):
        with self.store.connection() as db:
            return [dict(r) for r in db.execute("SELECT * FROM summary_runs WHERE job_id='a' ORDER BY summary_revision")]

    def completed(self):
        for rid in self.summaries.recover('a', enqueue=False):
            self.summaries.execute(rid)
        self.assertTrue(self.summaries.status('a')['available'])

    def test_status_paths(self):
        with self.assertRaises(DomainError) as caught:
            self.summaries.status('missing')
        self.assertEqual(caught.exception.status, 404)
        self.completed()
        with self.store.connection() as db:
            db.execute("UPDATE analysis_runs SET state='failed'")   # chapters no longer available
        self.assertFalse(self.summaries.status('a')['available'])
        with self.store.connection() as db:
            db.execute("UPDATE analysis_runs SET state='completed'")
            db.execute('DROP TRIGGER recognition_no_delete')
            db.execute('DELETE FROM recognition_originals')          # source no longer capturable
        self.assertFalse(self.summaries.status('a')['available'])

    def test_request_paths(self):
        self.make('b', complete=False)
        with self.assertRaises(DomainError):
            self.summaries.request('b')
        with self.store.connection() as db:
            db.execute('DELETE FROM summary_runs')
            db.execute("UPDATE analysis_runs SET state='failed'")    # no chapter binding
        self.summaries.request('a')
        self.assertEqual(len(self.runs()), 1)
        with self.store.connection() as db:
            db.execute("UPDATE summary_runs SET state='running'")
        row = self.store.segments('a')[0]
        self.store.save('a', 0, [dict(id=row['id'], text='작업 전에 보호구를 점검합니다.')])
        with self.assertRaises(DomainError) as caught:
            self.summaries.request('a')
        self.assertEqual(caught.exception.status, 409)

    def test_recover_and_execute_guards(self):
        self.summaries.stopping.set()
        self.assertIsNone(self.summaries.recover())
        self.summaries.stopping.clear()
        self.submit.side_effect = RuntimeError('queue closed')
        with self.assertRaises(RuntimeError):
            self.summaries.recover()
        self.assertEqual(self.summaries.notified, set())
        self.submit.side_effect = None
        self.assertIsNone(self.summaries.execute('missing'))
        rid = self.summaries.recover('a', enqueue=False)[0]
        with self.store.connection() as db:
            db.execute("UPDATE summary_runs SET config_fingerprint='changed' WHERE id=?", (rid,))
        self.summaries.execute(rid)
        run = self.runs()[-1]
        self.assertEqual(run['state'], 'failed')
        self.assertIn('변경됐습니다', run['error'])


if __name__ == '__main__':
    unittest.main()
