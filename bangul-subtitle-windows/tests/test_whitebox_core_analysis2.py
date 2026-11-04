"""목차 생성 쪽(analysis_schema·refinement·generation·exports·topics·service)의 화이트박스 경로 검사.

- 순수 함수와 격리된 SQLite 만 쓴다. 임베딩·텍스트 모델은 대역(double)이다.
- 삭제된 기능(요약 조건 검사, 키워드 어휘, v2 partition·validate_summary, analysis_wire, LegacyAnalyses)은 검사하지 않는다.
- 요청 기록이 없는 옛 형식 대기 실행은 위임하지 않고 실패로 닫히는지 본다.
"""
import json
import csv
import io
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))

from backend.app.analysis_exports import export_files, result_table, table_csv
from backend.app.analysis_schema import (ChapterVideoEntry, SourceContractError, capture_source, snapshot_hash,
                                         validate_source, _milliseconds)
from backend.app.analysis_topics import analyze, fingerprint, validate_new_chapters
from backend.app.errors import DomainError
from backend.app.store import Store
from backend.app.analysis_requests import register_source
from backend.app.config import Settings
from backend.app.main import create_app
from test_analysis import Model as ServiceModel
from test_analysis_topics import Model as TopicModel, source


def snapshot(**changes):
    value = dict(media=dict(job_id='j', filename='a.mp4', sha256='0' * 64, duration_ms=100000),
                 source_revision=0, source_kind='stt_initial', correction_state='not_saved',
                 segments=[dict(id='s0', start_ms=0, end_ms=1000, text='가')],
                 recognition_original=[dict(sequence=1, start_ms=0, end_ms=1000, text='가')])
    value.update(changes)
    return value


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
        timeline = [dict(timeline_start='00:00:00', timeline_end='00:00:01', timeline_title='가',
                         timeline_subtitle=['나'], timeline_summary='')]
        base = dict(input_key='k', input_name='n', tag_text=[], timestamp_script='s', timestamp_script_correction='',
                    full_script='f', full_script_correction='', summary='', ko2en_timestamp_script='',
                    ko2en_full_script='', ko2en_summary='')
        ChapterVideoEntry.model_validate_json(json.dumps(dict(base, contents_text=contents, timeline_text=timeline)))
        with self.assertRaises(ValueError):
            ChapterVideoEntry.model_validate_json(json.dumps(dict(base, contents_text=contents * 2, timeline_text=timeline)))


class CaptureSourceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        media = root / 'a.mp4'
        media.write_bytes(b'x')
        self.store = Store(root / 'data/w.sqlite3')
        bid = self.store.register([dict(id='j', name='a.mp4', relative_path='a.mp4', path=media,
                                        digest='0' * 64, duration=60)])
        self.store.start(bid, 'turbo', 1)
        self.store.claim_job('j')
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


class KoreanGuardTests(unittest.TestCase):
    def test_korean_guard(self):
        from backend.app.analysis_validation import korean
        korean('Safety', [SimpleNamespace(text='English only')])  # no Hangul source: not enforced
        with self.assertRaises(DomainError):
            korean('Safety', [SimpleNamespace(text='보호구')])


class ExportTests(unittest.TestCase):
    def test_file_set_and_title_escaping(self):
        result = dict(schema_version=4, media=dict(filename='con.mp4'), source_revision=1, analysis_revision=2,
                      chapters=[dict(id='chapter-001', start_ms=0, end_ms=1000, title='<a&b>-->')])
        files = export_files(result, compat=self.compat())
        self.assertEqual(sorted(files), ['영상.analysis.json', '영상.chapters.vtt', '영상.csv', '영상.json', '영상.목차.txt'])
        text = files['영상.목차.txt'].decode('utf-8-sig')
        self.assertIn('1. 00:00:00.000  <a&b>-->', text)
        self.assertIn('&lt;a&amp;b&gt;→', files['영상.chapters.vtt'].decode())
        self.assertNotIn('영상.json', export_files(result))
        self.assertNotIn('영상.csv', export_files(result))

    @staticmethod
    def compat():
        chapter = dict(timeline_start='00:00:00', timeline_end='00:01:00', timeline_title='=위험, "제목"',
                       timeline_subtitle=['소제목1', '소제목2'], timeline_summary='줄\n바꿈')
        return dict(tag_all_text=['태그1', '태그2'], summary_all_text='전체 요약',
                    local=[dict(input_name='영상', timeline_text=[chapter, {**chapter, 'timeline_start': '00:01:00',
                                'timeline_end': '00:02:30', 'timeline_title': '둘째'}])])

    def test_result_table_is_one_whole_row_then_one_row_per_chapter(self):
        table = result_table(self.compat())
        self.assertEqual(table['columns'], ['번호', '시작', '끝', '제목', '소제목', '요약', '태그'])
        self.assertEqual(table['rows'][0], ['전체', '00:00:00', '00:02:30', '영상', '', '전체 요약', '태그1 | 태그2'])
        self.assertEqual(table['rows'][1], ['1', '00:00:00', '00:01:00', '=위험, "제목"', '소제목1 | 소제목2', '줄\n바꿈', ''])
        self.assertEqual([row[0] for row in table['rows']], ['전체', '1', '2'])

    def test_csv_opens_in_excel_and_blocks_formula_cells(self):
        """BOM·CRLF 로 Excel 에서 한글이 깨지지 않고, 쉼표·따옴표·줄바꿈을 지키며, 수식 칸은 글자로 남는다."""
        data = table_csv(result_table(self.compat()))
        self.assertTrue(data.startswith(b'\xef\xbb\xbf'))
        self.assertIn(b'\r\n', data)
        rows = list(csv.reader(io.StringIO(data.decode('utf-8-sig'), newline='')))
        self.assertEqual(rows[0][0], '번호')
        self.assertEqual(rows[2][3], '\'=위험, "제목"')   # = 로 시작해 앞에 ' 를 붙였다
        self.assertEqual(rows[2][5], '줄\n바꿈')
        self.assertEqual(rows[3][3], '둘째')


class TopicTests(unittest.TestCase):
    def test_validate_new_chapters_guards(self):
        s = source(['가나다입니다.'])
        for chapters in ([], 'x'):
            with self.assertRaises(DomainError):
                validate_new_chapters(chapters, s)
        chapter = dict(id='chapter-001', title='가나다', subtitle=[], summary='', owned_segment_ids=['zz'],
                       source_segment_ids=['zz'], start_ms=0, end_ms=9000)
        with self.assertRaisesRegex(DomainError, '원본에 없는 ID'):
            validate_new_chapters([chapter], s)

    def test_checkpoint_structure_and_chapter_mismatch(self):
        s = source(['장비를 점검합니다.', '도구를 정리합니다.'])
        model = TopicModel()
        base = dict(fingerprint=fingerprint(model), snapshot_hash=snapshot_hash(s))
        with self.assertRaises(DomainError) as caught:
            analyze(s, model, lambda: None, checkpoint=dict(base, signal=[1, 2]))
        self.assertEqual(caught.exception.code, 'CHECKPOINT_INVALID')
        chapters = [dict(id='chapter-001', title='장비', subtitle=[], summary='', owned_segment_ids=['s0', 's1'],
                         source_segment_ids=['s0', 's1'], start_ms=0, end_ms=19000)]
        ok = analyze(s, model, lambda: None, checkpoint=dict(base, signal=None, chapters=chapters))
        self.assertEqual(ok['chapters'][0]['title'], '장비')
        self.assertEqual(model.calls, [])
        bad = [dict(chapters[0], owned_segment_ids=['s0'], source_segment_ids=['s0'])]
        with self.assertRaises(DomainError) as caught:
            analyze(s, model, lambda: None, checkpoint=dict(base, signal=None, chapters=bad))
        self.assertEqual(caught.exception.code, 'PARTITION_INCOMPLETE')


class AnalysisServiceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.settings = Settings(root=Path(temp.name))
        self.client = TestClient(create_app(self.settings, model_factory=lambda _: None, analysis_factory=ServiceModel))
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))
        self.store, self.manager = self.client.app.state.store, self.client.app.state.analyses
        submit = patch.object(self.client.app.state.worker, 'submit_analysis')
        self.submit = submit.start()
        self.addCleanup(submit.stop)
        self.make('a')

    def make(self, jid, complete=True):
        media = self.settings.root / f'{jid}.mp4'
        media.write_bytes(b'x')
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
            self.manager.recover()
        self.assertEqual(self.manager.notified, set())
        self.submit.side_effect = None
        self.assertEqual(len(self.manager.recover()), 1)

    def test_execute_unknown_run_does_nothing(self):
        self.assertIsNone(self.manager.execute('missing'))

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
            db.execute('DELETE FROM analysis_runs')
            db.execute('DELETE FROM analysis_requests')
        with self.assertRaises(InterruptedError):
            self.manager._publish_result(rid, run, request, {})


if __name__ == '__main__':
    unittest.main()
