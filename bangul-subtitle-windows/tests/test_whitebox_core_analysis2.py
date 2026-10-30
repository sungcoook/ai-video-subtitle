"""White-box paths for analysis schema/refinement/generation/exports/topics/validation/wire/service.

Pure functions and isolated SQLite only; embeddings and text models are doubles.
"""
from dataclasses import replace
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from backend.app.analysis_boundaries import BoundarySettings
from backend.app.analysis_exports import export_files
from backend.app.analysis_generation import korean, summary_conditions, title_chapters
from backend.app.analysis_refinement import discourse, _context, refine_boundaries, title_scope
from backend.app.analysis_schema import (ChapterVideoEntry, SourceContractError, capture_source, snapshot_hash,
                                         validate_source, _milliseconds)
from backend.app.analysis_topics import analyze, fingerprint, keyword_vocabulary, validate_new_chapters
from backend.app.analysis_validation import partition, validate_summary
from backend.app.analysis_wire import expand_wire
from backend.app.errors import DomainError
from backend.app.store import Store
from test_analysis_topics import Model as TopicModel, source


def snapshot(**changes):
    value = dict(media=dict(job_id='j', filename='a.mp4', sha256='0' * 64, duration_ms=100000),
                 source_revision=0, source_kind='stt_initial', correction_state='not_saved',
                 segments=[dict(id='s0', start_ms=0, end_ms=1000, text='가')],
                 recognition_original=[dict(sequence=1, start_ms=0, end_ms=1000, text='가')])
    value.update(changes)
    return value


def row(i, text, start=None, end=None):
    start = i * 10000 if start is None else start
    return SimpleNamespace(id=f's{i}', text=text, start_ms=start, end_ms=start + 9000 if end is None else end)


class SchemaTests(unittest.TestCase):
    def assertInvalid(self, value):
        with self.assertRaises(SourceContractError):
            validate_source(value)

    def test_contract_conditions(self):
        validate_source(snapshot())
        for name in ('..', 'a/b', 'a\\b', 'a:b'):
            self.assertInvalid(snapshot(media=dict(job_id='j', filename=name, sha256='0' * 64, duration_ms=1)))
        self.assertInvalid(snapshot(segments=[dict(id='s0', start_ms=0, end_ms=1000, text='가', source_ids=['x', 'x'])]))
        self.assertInvalid(snapshot(recognition_original=[dict(sequence=1, start_ms=5, end_ms=5, text='가')]))
        self.assertInvalid(snapshot(recognition_original=[dict(sequence=2, start_ms=0, end_ms=1000, text='가')]))
        self.assertInvalid(snapshot(recognition_original=[dict(sequence=1, start_ms=0, end_ms=200000, text='가')]))
        self.assertInvalid(snapshot(recognition_original=[]))
        self.assertInvalid('{"a":1,"a":2}')
        with self.assertRaises(SourceContractError) as caught:
            validate_source(snapshot(segments=[dict(id='s0', start_ms=0, end_ms=1000, text=' ')]), require_text=True)
        self.assertEqual(caught.exception.code, 'NO_TEXT')

    def test_milliseconds(self):
        self.assertEqual(_milliseconds(1.5), 1500)
        for value in (True, -1, float('inf'), '1', None):
            with self.assertRaises(ValueError):
                _milliseconds(value)

    def test_chapter_video_entry_lengths_must_match(self):
        contents = [dict(main_title='가', subtitle=['나'])]
        timeline = [dict(timeline_start='00:00:00,000', timeline_end='00:00:01,000', timeline_title='가',
                         timeline_subtitle=['나'])]
        base = dict(input_key='k', input_name='n', timestamp_script='s', timestamp_script_correction='',
                    full_script='f', full_script_correction='')
        ChapterVideoEntry.model_validate_json(json.dumps(dict(base, contents_text=contents, timeline_text=timeline)))
        with self.assertRaises(ValueError):
            ChapterVideoEntry.model_validate_json(json.dumps(dict(base, contents_text=contents * 2, timeline_text=timeline)))


class CaptureSourceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        root = Path(temp.name); media = root / 'a.mp4'; media.write_bytes(b'x')
        self.store = Store(root / 'data/w.sqlite3')
        bid = self.store.register([dict(id='j', name='a.mp4', relative_path='a.mp4', path=media,
                                        digest='0' * 64, duration=60)])
        self.store.start(bid, 'turbo', 1); self.store.claim_job('j')
        self.store.complete('j', [dict(start=0, end=1, text='가'), dict(start=1, end=2, text='나')])

    def capture(self, revision=None):
        with self.store.connection() as db:
            db.execute('BEGIN')
            return capture_source(db, 'j', revision)

    def assertCode(self, code, call):
        with self.assertRaises(SourceContractError) as caught:
            call()
        self.assertEqual(caught.exception.code, code)

    def test_guard_paths(self):
        with self.store.connection() as db:
            self.assertCode('READ_TRANSACTION_REQUIRED', lambda: capture_source(db, 'j'))
            db.execute('BEGIN')
            self.assertCode('VIDEO_NOT_FOUND', lambda: capture_source(db, 'missing'))
        for revision in (-1, 1, True, '0'):
            self.assertCode('SOURCE_REVISION_CONFLICT', lambda: self.capture(revision))
        self.assertEqual(self.capture().source_revision, 0)

    def test_saved_revision_paths(self):
        with self.store.connection() as db:
            db.execute('UPDATE jobs SET revision=2')
            db.execute("INSERT INTO revisions VALUES ('j',1,0,'not json')")
        self.assertCode('SOURCE_REVISION_MISSING', lambda: self.capture(2))
        self.assertCode('SNAPSHOT_INVALID', lambda: self.capture(1))
        with self.store.connection() as db:
            db.execute("UPDATE revisions SET content='[{\"id\":\"x\"}]'")
        self.assertCode('SNAPSHOT_INVALID', lambda: self.capture(1))  # missing keys
        overlap = [dict(id='a', start=0, end=2, saved_text='가'), dict(id='b', start=1, end=3, saved_text='나')]
        with self.store.connection() as db:
            db.execute('UPDATE revisions SET content=?', (json.dumps(overlap),))
        self.assertCode('SNAPSHOT_INVALID', lambda: self.capture(1))  # contract error re-raised
        good = [dict(id='a', start=0, end=2, saved_text='가', source_ids=['x'])]
        with self.store.connection() as db:
            db.execute('UPDATE revisions SET content=?', (json.dumps(good),))
        captured = self.capture(1)
        self.assertEqual((captured.source_kind, captured.segments[0].source_ids), ('saved_revision', ('x',)))

    def test_missing_original(self):
        with self.store.connection() as db:
            db.execute('DROP TRIGGER recognition_no_delete')
            db.execute('DELETE FROM recognition_originals')
        self.assertCode('ORIGINAL_MISSING', self.capture)


class RefinementTests(unittest.TestCase):
    def test_discourse_signals(self):
        self.assertEqual(discourse('네, 다음으로 안전을 알아보겠습니다')['transition'], 1.0)
        self.assertEqual(discourse('다음으로 넘어가요')['transition'], .65)
        self.assertEqual(discourse('1. 장비를 살펴보겠습니다')['transition'], .8)
        self.assertTrue(discourse('그래서 계속합니다')['continuation'])
        self.assertTrue(discourse('짧음')['fragment'])
        self.assertTrue(discourse('잘리고 있는 문장…')['fragment'])
        self.assertTrue(discourse('잘 알아봤습니다')['closing'])

    def test_context_limits(self):
        rows = [row(0, '가나다'), row(1, '라마바'), row(2, '사아자')]
        self.assertEqual(_context(rows, 3, -1, 7), '라마바 사아자')
        self.assertEqual(_context(rows, 0, 1, 4), '가나다')  # remaining 0 after first part
        self.assertEqual(_context(rows, 0, 1, 5), '가나다 라')

    def settings(self, **changes):
        return BoundarySettings(min_chapter_ms=0, min_chapter_chars=1, refine_max_candidates=2, **changes)

    def embed(self, vectors=None):
        return SimpleNamespace(encode=lambda texts, check: vectors(texts) if vectors else [[1., i] for i in range(len(texts))])

    def test_not_needed(self):
        rows = [row(0, '가'), row(1, '나')]
        _, report = refine_boundaries(rows, [(rows[0],), (rows[1],)], [0, 1, 2], None, lambda: None, self.settings())
        self.assertEqual(report['status'], 'not_needed')

    def test_original_cue_is_always_a_candidate_and_signals(self):
        rows = [row(0, '첫 주제의 설명입니다', end=500),
                row(1, '다음으로 장비를 알아보겠습니다', start=600),
                row(2, '그래서 짧음…'),
                row(3, '마지막으로 정리를 살펴보겠습니다'),
                row(4, '본격적으로 시작합니다'),
                row(5, '끝입니다')]
        units = [(rows[0], rows[1]), (rows[2], rows[3]), (rows[4], rows[5])]
        chosen, report = refine_boundaries(rows, units, [0, 1, 3], self.embed(), lambda: None, self.settings())
        candidates = report['adjustments'][0]['candidates']
        self.assertIn(2, [c['index'] for c in candidates])
        reasons = {r for c in candidates for r in c['reasons']}
        self.assertTrue({'continuation', 'fragment'} <= reasons)
        self.assertEqual(chosen[0], 0); self.assertEqual(chosen[-1], 6)

    def test_zero_vector_rejected(self):
        rows = [row(i, f'문장 {i}입니다') for i in range(6)]
        units = [(rows[0], rows[1]), (rows[2], rows[3]), (rows[4], rows[5])]
        with self.assertRaises(DomainError) as caught:
            refine_boundaries(rows, units, [0, 1, 3], self.embed(lambda t: [[0., 0.]] * len(t)), lambda: None,
                              self.settings())
        self.assertEqual(caught.exception.code, 'EMBEDDING_INVALID')

    def test_title_scope_statuses(self):
        rows = [row(i, f'내용 {i}') for i in range(10)]
        self.assertEqual(title_scope('가', rows)['status'], 'unverified')
        self.assertEqual(title_scope('제목', [])['status'], 'unverified')
        self.assertEqual(title_scope('없는말', rows)['status'], 'no_literal_anchor')
        rows[7].text = '보호구 착용'
        self.assertEqual(title_scope('보호구', rows)['status'], 'late_title_anchor')
        self.assertEqual(title_scope('내용', rows)['status'], 'anchored')


class TitleModel:
    def __init__(self, budget=2000, answers=None, count=len):
        self.spec = SimpleNamespace(source_token_budget=budget)
        self.answers, self.count, self.prompts = list(answers or []), count, []
    def token_count(self, text):
        return self.count(text)
    def generate(self, prompt, schema, check):
        self.prompts.append(prompt)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception): raise answer
        ids = schema['$defs']['Title']['properties']['chapter_id']['enum']
        return dict(titles=[dict(chapter_id=i, title=answer(i) if callable(answer) else answer) for i in ids])


def coded(code):
    error = DomainError('x', 409); error.code = code
    return error


class GenerationTests(unittest.TestCase):
    def setUp(self):
        texts = [f'보호구 점검 내용 {i}입니다.' if i != 8 else '안전모 착용을 설명합니다.' for i in range(10)]
        texts[0] = '보호구 점검을 시작합니다.'
        self.source = source(texts)
        self.chapters = [dict(id='chapter-001', owned_segment_ids=['s0', 's1'], start_ms=0, end_ms=19000),
                         dict(id='chapter-002', owned_segment_ids=[f's{i}' for i in range(2, 10)], start_ms=20000, end_ms=99000)]

    def test_korean_guard(self):
        korean('Safety', [SimpleNamespace(text='English only')])  # no Hangul source: not enforced
        with self.assertRaises(DomainError):
            korean('Safety', [SimpleNamespace(text='보호구')])

    def test_historical_condition_guard(self):
        summary_conditions('대기합니다', [SimpleNamespace(text='대기합니다')])
        with self.assertRaises(DomainError):
            summary_conditions('대기합니다', [SimpleNamespace(text='전원 확인 전에는 대기합니다')])

    def test_input_that_cannot_fit_fails(self):
        model = TitleModel(count=lambda text: 10 ** 6)
        with self.assertRaises(DomainError) as caught:
            title_chapters(self.chapters, self.source, model, lambda: None)
        self.assertEqual(caught.exception.code, 'TITLE_INPUT_TOO_LONG')

    def test_budget_split_and_no_report(self):
        model = TitleModel(budget=200, answers=['보호구 점검', '보호구 점검'], count=len)
        result = title_chapters(self.chapters, self.source, model, lambda: None)
        self.assertEqual(len(model.prompts), 2)  # one request per chapter after the budget split
        self.assertEqual([c['title'] for c in result], ['보호구 점검', '보호구 점검'])

    def test_late_title_repair_failure_paths(self):
        late = lambda i: '안전모' if i == 'chapter-002' else '보호구 점검'
        report = []
        model = TitleModel(answers=[late, coded('UNSUPPORTED_NUMBER'), coded('UNSUPPORTED_NUMBER')])  # retried once
        title_chapters(self.chapters, self.source, model, lambda: None, report=report)
        self.assertEqual([r.get('repair_error_code') for r in report], [None, 'UNSUPPORTED_NUMBER'])
        model = TitleModel(answers=[late, coded('MODEL_CRASHED')])
        with self.assertRaises(DomainError):
            title_chapters(self.chapters, self.source, model, lambda: None)


class ExportTests(unittest.TestCase):
    def test_summary_keywords_and_title_escaping(self):
        result = dict(schema_version=4, media=dict(filename='con.mp4'), source_revision=1, analysis_revision=2,
                      summary='요약입니다.', keywords=[dict(text='가'), dict(text='나')],
                      chapters=[dict(id='chapter-001', start_ms=0, end_ms=1000, title='<a&b>-->',
                                     subtopics=[dict(text='소주제')])])
        files = export_files(result, compat={'k': 1})
        self.assertEqual(sorted(files), ['영상.analysis.json', '영상.chapters.vtt', '영상.km101.json', '영상.목차.txt'])
        text = files['영상.목차.txt'].decode('utf-8-sig')
        self.assertIn('[전체 요약]', text); self.assertIn('가 · 나', text); self.assertIn('  - 소주제', text)
        self.assertIn('&lt;a&amp;b&gt;→', files['영상.chapters.vtt'].decode())


class TopicTests(unittest.TestCase):
    def test_keyword_vocabulary_without_preferred_words(self):
        self.assertEqual(keyword_vocabulary([SimpleNamespace(text='합니다')]), ['합니다'])
        self.assertEqual(keyword_vocabulary([]), [])

    def test_validate_new_chapters_guards(self):
        s = source(['가나다입니다.'])
        for chapters in ([], 'x'):
            with self.assertRaises(DomainError):
                validate_new_chapters(chapters, s)
        chapter = dict(id='chapter-001', title='가나다', owned_segment_ids=['zz'], source_segment_ids=['zz'],
                       start_ms=0, end_ms=9000)
        with self.assertRaisesRegex(DomainError, '원본에 없는 ID'):
            validate_new_chapters([chapter], s)

    def test_checkpoint_structure_and_title_mismatch(self):
        s = source(['장비를 점검합니다.', '도구를 정리합니다.'])
        model = TopicModel()
        base = dict(fingerprint=fingerprint(model), snapshot_hash=snapshot_hash(s))
        bad = dict(base, boundaries=[dict(id='chapter-009', owned_segment_ids=['s0', 's1'], start_ms=0, end_ms=19000)],
                   boundary_diagnostics={})
        with self.assertRaises(DomainError) as caught:
            analyze(s, model, lambda: None, checkpoint=bad)
        self.assertEqual(caught.exception.code, 'CHECKPOINT_INVALID')
        boundaries = [dict(id='chapter-001', owned_segment_ids=['s0', 's1'], start_ms=0, end_ms=19000)]
        chapters = [dict(boundaries[0], title='장비', source_segment_ids=['s0', 's1'], end_ms=19000)]
        ok = analyze(s, model, lambda: None, checkpoint=dict(base, boundaries=boundaries, boundary_diagnostics={},
                                                             chapters=chapters))
        self.assertEqual(ok['chapters'][0]['title'], '장비')
        # Titles saved for a different (still valid) partition never replace the confirmed one.
        split = [dict(id='chapter-001', title='장비', owned_segment_ids=['s0'], source_segment_ids=['s0'],
                      start_ms=0, end_ms=9000),
                 dict(id='chapter-002', title='도구', owned_segment_ids=['s1'], source_segment_ids=['s1'],
                      start_ms=10000, end_ms=19000)]
        with self.assertRaises(DomainError) as caught:
            analyze(s, model, lambda: None, checkpoint=dict(base, boundaries=boundaries, boundary_diagnostics={},
                                                            chapters=split))
        self.assertEqual(caught.exception.code, 'CHECKPOINT_INVALID')


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.rows = [SimpleNamespace(id='s0', text='장비를 점검합니다', start_ms=0, end_ms=1000),
                     SimpleNamespace(id='s1', text='도구를 정리합니다', start_ms=1000, end_ms=2000)]
        self.source = {r.id: r for r in self.rows}

    def topic(self, keyword='장비'):
        ev = ['s0', 's1']
        return dict(end_segment_id='s1', title='장비', title_evidence_ids=ev,
                    subtopics=[dict(text='장비', evidence_ids=ev)], summary_claims=[dict(text='장비', evidence_ids=ev)],
                    key_facts=[dict(text='장비', evidence_ids=ev, priority='critical')],
                    keyword_candidates=[dict(text=keyword, evidence_ids=['s1'])])

    def test_partition_keyword_must_be_in_evidence(self):
        with self.assertRaises(DomainError) as caught:
            partition(dict(chapters=[self.topic()]), self.rows)
        self.assertEqual(caught.exception.code, 'UNSUPPORTED_KEYWORD')
        self.assertEqual(len(partition(dict(chapters=[self.topic('도구')]), self.rows)), 1)

    def test_validate_summary_conditions(self):
        chapters = [dict(id='c1', key_facts=[dict(id='f1', evidence_ids=['s0'])],
                         keyword_candidates=[dict(text='장비', evidence_ids=['s0'])]),
                    dict(id='c2', key_facts=[dict(id='f2', evidence_ids=['s1'])],
                         keyword_candidates=[dict(text='도구', evidence_ids=['s1'])])]
        def claim(**kw):
            return dict(dict(text='장비', evidence_ids=['s0'], chapter_ids=['c1'], fact_ids=['f1']), **kw)
        full = [claim(), claim(text='도구', evidence_ids=['s1'], chapter_ids=['c2'], fact_ids=['f2'])]
        keywords = [dict(text='장비', evidence_ids=['s0'])]
        validate_summary(dict(claims=full, keywords=keywords), chapters, self.rows)
        for claims, code in (([claim(fact_ids=['f1', 'f1'])], 'SUMMARY_COVERAGE_INVALID'),
                             ([claim(chapter_ids=['c1', 'c1'])], 'SUMMARY_COVERAGE_INVALID'),
                             ([claim(fact_ids=['f9'])], 'SUMMARY_COVERAGE_INVALID'),
                             ([claim(chapter_ids=['c9'])], 'SUMMARY_COVERAGE_INVALID'),
                             ([claim(chapter_ids=['c2'])], 'SUMMARY_COVERAGE_INVALID'),
                             ([claim(evidence_ids=['s1'])], 'SUMMARY_COVERAGE_INVALID'),
                             ([claim()], 'SUMMARY_INCOMPLETE')):
            with self.assertRaises(DomainError) as caught:
                validate_summary(dict(claims=claims, keywords=keywords), chapters, self.rows)
            self.assertEqual(caught.exception.code, code, claims)
        for bad in ([dict(text='없음', evidence_ids=['s0'])], [dict(text='장비', evidence_ids=['s1'])]):
            with self.assertRaises(DomainError) as caught:
                validate_summary(dict(claims=full, keywords=bad), chapters, self.rows)
            self.assertEqual(caught.exception.code, 'UNSUPPORTED_KEYWORD')


class WireTests(unittest.TestCase):
    def test_unsupported_vocabulary_is_skipped(self):
        rows = [SimpleNamespace(id='s0', text='장비를 점검합니다')]
        fact = dict(text='장비', evidence_ids=['s0'], priority='critical')
        value = dict(chapters=[dict(end_segment_id='s0', title='장비', title_evidence_ids=['s0'],
                                    subtopics=[dict(text='장비', evidence_ids=['s0'])], claims=[fact])])
        result = expand_wire(value, rows, lambda owned: ['없는말', '장비'])
        self.assertEqual([k['text'] for k in result['chapters'][0]['keyword_candidates']], ['장비'])


from unittest.mock import MagicMock
from fastapi.testclient import TestClient
from backend.app.analysis_legacy import LegacyAnalyses
from backend.app.analysis_requests import register_source
from backend.app.config import Settings
from backend.app.main import create_app
from test_analysis import Model as ServiceModel


class AnalysisServiceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.settings = Settings(root=Path(temp.name))
        self.client = TestClient(create_app(self.settings, model_factory=lambda _: None, analysis_factory=ServiceModel))
        self.client.__enter__(); self.addCleanup(lambda: self.client.__exit__(None, None, None))
        self.store, self.manager = self.client.app.state.store, self.client.app.state.analyses
        submit = patch.object(self.client.app.state.worker, 'submit_analysis'); self.submit = submit.start()
        self.addCleanup(submit.stop)
        self.make('a')

    def make(self, jid, complete=True):
        media = self.settings.root / f'{jid}.mp4'; media.write_bytes(b'x')
        bid = self.store.register([dict(id=jid, name=f'{jid}.mp4', relative_path=f'{jid}.mp4', path=media,
                                        digest=jid * 64, duration=60)])
        if complete:
            self.store.start(bid, 'turbo')
            self.store.complete(jid, [dict(start=2, end=20, text='작업 전 장비를 점검합니다.'),
                                      dict(start=25, end=50, text='작업 후 도구를 정리합니다.')])
            self.store.finish_batch(bid)
        return bid

    def runs(self, jid='a'):
        with self.store.connection() as db:
            return [dict(r) for r in db.execute('SELECT * FROM analysis_runs WHERE job_id=? ORDER BY analysis_revision', (jid,))]

    def queued(self):
        self.manager.request('a')
        return self.runs()[-1]['id']

    def test_readiness_reports_missing_embedding(self):
        with patch.object(self.manager.model, 'readiness',
                          return_value=dict(available=True, reason=None, embedding=dict(available=False, reason='harrier'))):
            self.assertEqual(self.manager.readiness(), dict(available=False, reason='harrier',
                                                            embedding=dict(available=False, reason='harrier')))

    def test_request_reuses_active_and_completed_runs(self):
        rid = self.queued()
        self.manager.request('a')                    # active run, same input: no new run
        self.assertEqual(len(self.runs()), 1)
        self.manager.execute(rid)
        self.assertEqual(self.runs()[-1]['state'], 'completed')
        self.manager.request('a')                    # completed with same input: reused
        self.assertEqual(len(self.runs()), 1)

    def test_failed_materialized_run_is_requested_again(self):
        self.queued()
        with self.store.connection() as db:
            db.execute("UPDATE analysis_runs SET state='failed'")
        self.manager.request('a')
        self.assertEqual([r['state'] for r in self.runs()], ['failed', 'queued'])

    def test_incomplete_source_is_a_coded_domain_error(self):
        self.make('b', complete=False)
        with self.assertRaises(DomainError) as caught:
            self.manager.request('b')
        self.assertEqual(caught.exception.code, 'SOURCE_REVISION_CONFLICT')

    def test_recover_guards(self):
        self.manager.stopping.set()
        self.assertIsNone(self.manager.recover())
        self.manager.stopping.clear()
        self.queued()
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            parent = db.execute('SELECT id FROM analysis_requests').fetchone()['id']
            register_source(db, 'a', fingerprint(self.manager.model), parent=parent)
        self.assertEqual(self.manager.recover(), [])  # active run: the new pending request waits
        self.assertEqual(len(self.runs()), 1)

    def test_submit_failure_allows_later_notification(self):
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            register_source(db, 'a', fingerprint(self.manager.model))
        self.submit.side_effect = RuntimeError('queue closed')
        with self.assertRaises(RuntimeError):
            self.manager.automatic('batch')
        self.assertEqual(self.manager.notified, set())
        self.submit.side_effect = None
        self.assertEqual(len(self.manager.recover()), 1)

    def test_legacy_run_is_delegated(self):
        with self.store.connection() as db:
            db.execute("""INSERT INTO analysis_runs(id,job_id,analysis_revision,source_revision,input_hash,pipeline,
                identity,state,created) VALUES ('legacy','a',9,0,'h','old','{}','queued',0)""")
        with patch.object(LegacyAnalyses, 'execute', return_value='done') as legacy:
            self.assertEqual(self.manager.execute('legacy'), 'done')
        legacy.assert_called_once_with('legacy')
        self.manager.execute('missing')

    def test_cancelled_request_cancels_run(self):
        rid = self.queued()
        with self.store.connection() as db:
            db.execute("UPDATE analysis_requests SET state='cancelled'")
        self.manager.execute(rid)
        self.assertEqual(self.runs()[-1]['state'], 'cancelled')

    def test_changed_request_is_not_published(self):
        rid = self.queued()
        run = self.runs()[-1]
        with self.store.connection() as db:
            request = dict(db.execute('SELECT * FROM analysis_requests').fetchone())
        for change in (dict(source_snapshot='{}'), dict(config_fingerprint='x')):
            with self.assertRaises(InterruptedError):
                self.manager._publish_result(rid, dict(run, **change) if 'config_fingerprint' in change else run,
                                             dict(request, **change) if 'source_snapshot' in change else request, {})
        with self.store.connection() as db:
            db.execute("UPDATE analysis_requests SET state='cancelled'")
        with self.assertRaises(InterruptedError):
            self.manager._publish_result(rid, run, request, {})
        with self.store.connection() as db:
            db.execute('DELETE FROM analysis_runs'); db.execute('DELETE FROM analysis_requests')
        with self.assertRaises(InterruptedError):
            self.manager._publish_result(rid, run, request, {})


if __name__ == '__main__':
    unittest.main()
