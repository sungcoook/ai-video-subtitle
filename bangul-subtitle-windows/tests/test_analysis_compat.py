"""S1 source/version/export contracts; isolated SQLite, no model or HTTP client."""
import copy
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from pydantic import ValidationError

from backend.app.analysis_schema import (
    KM101Result, SourceContractError, capture_source, ensure_request_schema,
    render_original_scripts, render_saved_scripts, snapshot_hash, source_hash,
    validate_source,
)
from backend.app.store import DomainError, Store


class SourceContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = Store(self.root / 'db.sqlite3')
        self.batch = self.store.register([dict(
            id='video-a', name='교육.원본.mp4', relative_path='교육.원본.mp4',
            path=self.root / 'not-opened.mp4', digest='a' * 64, duration=20)])
        self.store.start(self.batch, 'turbo')
        self.store.complete('video-a', [
            dict(start=1.234, end=4.567, text='보호구를 점검합니다. "한글" 😀'),
            dict(start=6, end=9.001, text='이상이 있으면\n작업을 중단합니다.')])
        self.store.finish_batch(self.batch)

    def save(self, text, revision=None):
        data = self.store.result('video-a')
        self.store.save('video-a', data['job']['revision'] if revision is None else revision,
                        [dict(id=data['segments'][0]['id'], text=text)])

    def test_s1_t01_r0_original_and_review_baseline_are_distinct(self):
        source = self.store.analysis_source('video-a')
        self.assertEqual((source.source_revision, source.source_kind), (0, 'stt_initial'))
        self.assertEqual(source.media.filename, '교육.원본.mp4')
        self.assertEqual(source.recognition_original[0].start_ms, 1234)
        self.assertEqual(source.segments[0].text, source.recognition_original[0].text)
        with self.store.connection() as db:
            # A historical canonical partition may differ from raw STT cues.
            db.execute('UPDATE segments SET end=3.5 WHERE job_id=? AND sequence=1', ('video-a',))
        changed = self.store.analysis_source('video-a')
        self.assertEqual(changed.segments[0].end_ms, 3500)
        self.assertEqual(changed.recognition_original[0].end_ms, 4567)

    def test_s1_t02_no_phantom_correction(self):
        source = self.store.analysis_source('video-a')
        self.assertEqual(render_saved_scripts(source), ('', ''))
        srt, full = render_original_scripts(source)
        self.assertIn('00:00:01,234 --> 00:00:04,567', srt)
        self.assertIn('"한글" 😀', srt)
        self.assertIn('이상이 있으면 작업을 중단합니다.', full)
        self.assertEqual(self.store.job('video-a')['revision'], 0)

    def test_s1_t03_captured_input_and_r0_survive_later_saves(self):
        initial = self.store.analysis_source('video-a')
        original_scripts = render_original_scripts(initial)
        initial_hash = snapshot_hash(initial)
        self.save('첫 번째 수정입니다.')
        first = self.store.analysis_source('video-a')
        self.save('두 번째 수정입니다.')
        historical = self.store.analysis_source('video-a', 1)
        zero = self.store.analysis_source('video-a', 0)
        self.assertEqual(snapshot_hash(initial), initial_hash)
        self.assertEqual(snapshot_hash(zero), initial_hash)
        self.assertEqual(historical, first)
        self.assertEqual(first.correction_state, 'saved_manual')
        self.assertIn('첫 번째 수정입니다.', render_saved_scripts(first)[0])
        self.assertNotIn('두 번째 수정입니다.', render_saved_scripts(first)[0])
        self.assertEqual(render_original_scripts(first), original_scripts)
        self.assertEqual(self.store.job('video-a')['revision'], 2)

    def test_s1_t03_structure_revision_has_its_own_cues(self):
        original = self.store.analysis_source('video-a')
        rows = self.store.result('video-a')['segments']
        merged = [dict(id=rows[0]['id'], start=rows[0]['start'], end=rows[-1]['end'],
                       text='두 구간을 사용자가 합쳤습니다.', source_ids=[r['id'] for r in rows])]
        self.store.save('video-a', 0, [], segments=merged)
        source = self.store.analysis_source('video-a')
        self.assertEqual(len(source.segments), 1)
        self.assertEqual(len(source.recognition_original), 2)
        self.assertEqual(source.segments[0].source_ids, tuple(r['id'] for r in rows))
        self.assertEqual(render_original_scripts(source), render_original_scripts(original))
        self.assertEqual(render_saved_scripts(source)[1], '두 구간을 사용자가 합쳤습니다.')

    def test_s1_t03_same_text_saved_does_not_mean_review_complete(self):
        self.store.save('video-a', 0, [])
        source = self.store.analysis_source('video-a')
        self.assertEqual(source.correction_state, 'saved_manual')
        self.assertNotIn('review_completed', source.model_dump_json())
        self.assertNotEqual(render_saved_scripts(source), ('', ''))

    def test_s1_t04_immutable_nested_models_and_json_roundtrip(self):
        source = self.store.analysis_source('video-a')
        frozen_hash = snapshot_hash(source)
        self.assertEqual(validate_source(source.model_dump_json()), source)
        with self.assertRaises(ValidationError):
            source.source_revision = 3
        with self.assertRaises(ValidationError):
            source.segments[0].text = '변경'
        with self.assertRaises(AttributeError):
            source.segments.append(source.segments[0])
        mutable = source.model_dump(mode='json')
        mutable['segments'][0]['text'] = '별도 객체'
        self.assertEqual(snapshot_hash(source), frozen_hash)

    def test_s1_t04_hashes_preserve_unicode_order_and_time(self):
        source = self.store.analysis_source('video-a')
        body = source.model_dump(mode='json')
        baseline = source_hash(source.segments)
        for field, value in [('text', '가'), ('start_ms', 1235), ('id', 'different')]:
            changed = copy.deepcopy(body)
            changed['segments'][0][field] = value
            self.assertNotEqual(source_hash(validate_source(changed).segments), baseline)
        decomposed = copy.deepcopy(body)
        decomposed['segments'][0]['text'] = '가'
        composed = copy.deepcopy(body)
        composed['segments'][0]['text'] = '가'
        self.assertNotEqual(source_hash(validate_source(decomposed).segments),
                            source_hash(validate_source(composed).segments))

    def test_s1_t04_snapshot_hash_binds_originals_and_media(self):
        source = self.store.analysis_source('video-a')
        changed = source.model_dump(mode='json')
        changed['recognition_original'][0]['text'] = '다른 원본 대본입니다.'
        different_original = validate_source(changed)
        self.assertEqual(source_hash(source.segments), source_hash(different_original.segments))
        self.assertNotEqual(snapshot_hash(source), snapshot_hash(different_original))
        changed = source.model_dump(mode='json')
        changed['media']['sha256'] = 'c' * 64
        self.assertNotEqual(snapshot_hash(source), snapshot_hash(validate_source(changed)))

    def test_s1_t04_historical_raw_order_is_not_rewritten(self):
        source = self.store.analysis_source('video-a').model_dump(mode='json')
        source['recognition_original'][1]['start_ms'] = 1000
        historical = validate_source(source)
        srt, _ = render_original_scripts(historical)
        self.assertEqual(historical.recognition_original[1].start_ms, 1000)
        self.assertIn('2\n00:00:01,000 --> 00:00:09,001', srt)

    def test_s1_t05_reader_does_not_mix_a_concurrent_saved_revision(self):
        with self.store.connection() as reader:
            reader.execute('BEGIN')
            self.assertEqual(reader.execute('SELECT revision FROM jobs WHERE id=?', ('video-a',)).fetchone()[0], 0)
            self.save('다른 연결에서 저장했습니다.')
            source = capture_source(reader, 'video-a')
            self.assertEqual(source.source_revision, 0)
            self.assertEqual(source.correction_state, 'not_saved')
            self.assertNotIn('다른 연결', source.segments[0].text)
        self.assertEqual(self.store.analysis_source('video-a').source_revision, 1)

    def test_s1_t06_missing_or_invalid_revision_is_explicit(self):
        for revision in (True, -1, 1, '0'):
            with self.subTest(revision=revision), self.assertRaises(DomainError) as error:
                self.store.analysis_source('video-a', revision)
            self.assertEqual(error.exception.code, 'SOURCE_REVISION_CONFLICT')
        with self.assertRaises(DomainError) as error:
            self.store.analysis_source('missing')
        self.assertEqual(error.exception.status, 404)
        with self.store.connection() as db:
            with self.assertRaises(SourceContractError) as error:
                capture_source(db, 'video-a')
        self.assertEqual(error.exception.code, 'READ_TRANSACTION_REQUIRED')

    def test_s1_t06_missing_original_is_never_fabricated(self):
        self.store.register([dict(id='legacy', name='과거.mp4', relative_path='과거.mp4',
            path=self.root / 'legacy.mp4', digest='b' * 64, duration=10)])
        self.store.update_job('legacy', state='completed')
        with self.assertRaises(DomainError) as error:
            self.store.analysis_source('legacy')
        self.assertEqual(error.exception.code, 'ORIGINAL_MISSING')
        self.assertEqual(self.store.job('legacy')['state'], 'completed')

    def test_s1_t06_invalid_times_ids_and_types_do_not_leak_text(self):
        source = self.store.analysis_source('video-a').model_dump(mode='json')
        cases = []
        for key, value in [('start_ms', True), ('end_ms', '4567'), ('end_ms', 1234),
                           ('end_ms', 21000), ('text', None)]:
            item = copy.deepcopy(source);item['segments'][0][key] = value;cases.append(item)
        item = copy.deepcopy(source);item['segments'][1]['id'] = item['segments'][0]['id'];cases.append(item)
        item = copy.deepcopy(source);item['segments'][1]['start_ms'] = 4000;cases.append(item)
        item = copy.deepcopy(source);item['correction_state'] = 'saved_manual';cases.append(item)
        item = copy.deepcopy(source);item['snapshot_schema_version'] = True;cases.append(item)
        for item in cases:
            with self.subTest(item=item), self.assertRaises(SourceContractError) as error:
                validate_source(item)
            self.assertEqual(error.exception.code, 'SNAPSHOT_INVALID')
            self.assertNotIn('보호구', str(error.exception))
        with self.assertRaises(SourceContractError):
            validate_source('{"media":{},"media":{}}')

    def test_s1_t06_no_speech_snapshot_is_storable_but_not_analyzable(self):
        body = self.store.analysis_source('video-a').model_dump(mode='json')
        body['segments'] = [];body['recognition_original'] = []
        source = validate_source(body)
        self.assertEqual(render_original_scripts(source), ('', ''))
        with self.assertRaises(SourceContractError) as error:
            validate_source(source, require_text=True)
        self.assertEqual(error.exception.code, 'NO_TEXT')


class OutputContractTests(unittest.TestCase):
    def payload(self):
        return dict(tag_all_text=['안전 점검'], summary_all_text='안전 장비를 점검한다.', error_message='', local=[dict(
            contents_text=[dict(main_title='작업 전 점검', subtitle=['보호구 확인'])],
            timeline_text=[dict(timeline_start='00:00:01,234', timeline_end='00:00:04,567',
                timeline_title='작업 전 점검', timeline_subtitle=['보호구 확인'], timeline_summary='보호구를 확인한다.')],
            input_key='video-a', input_name='합성교육', tag_text=['안전 점검'],
            timestamp_script='1\n00:00:01,234 --> 00:00:04,567\n보호구 확인\n\n',
            timestamp_script_correction='', full_script='보호구 확인', full_script_correction='',
            summary='안전 장비를 점검한다.')])

    def parse(self, payload):
        return KM101Result.model_validate_json(json.dumps(payload, ensure_ascii=False))

    def test_exact_public_keys_and_unicode_roundtrip(self):
        model = self.parse(self.payload())
        output = model.model_dump(mode='json')
        self.assertEqual(set(output), {'tag_all_text', 'summary_all_text', 'error_message', 'local'})
        self.assertEqual(set(output['local'][0]), {'contents_text', 'timeline_text', 'input_key',
            'input_name', 'tag_text', 'timestamp_script', 'timestamp_script_correction',
            'full_script', 'full_script_correction', 'summary'})
        self.assertEqual(self.parse(json.loads(model.model_dump_json())), model)
        self.assertEqual(len(output['local']), 1)
        self.assertNotIn('ko2en', model.model_dump_json())

    def test_translation_fields_rejected_at_every_level(self):
        for level in ('top', 'video', 'timeline', 'contents'):
            body = self.payload()
            target = {'top': body, 'video': body['local'][0],
                      'timeline': body['local'][0]['timeline_text'][0],
                      'contents': body['local'][0]['contents_text'][0]}[level]
            target['ko2en_summary'] = 'English'
            with self.subTest(level=level), self.assertRaises(ValidationError):
                self.parse(body)

    def test_mismatched_fields_and_multiple_videos_rejected(self):
        for change in ('title', 'subtitle', 'summary', 'tags', 'time', 'seconds', 'correction', 'multi'):
            body = self.payload();video = body['local'][0]
            if change == 'title':video['timeline_text'][0]['timeline_title'] = '다른 제목'
            if change == 'subtitle':video['timeline_text'][0]['timeline_subtitle'] = ['다른 주제']
            if change == 'summary':body['summary_all_text'] = '다른 요약'
            if change == 'tags':body['tag_all_text'] = ['다른 키워드']
            if change == 'time':video['timeline_text'][0]['timeline_end'] = '00:00:00,001'
            if change == 'seconds':video['timeline_text'][0]['timeline_start'] = '00:00:01'
            if change == 'correction':video['full_script_correction'] = '검수된 것처럼 위장'
            if change == 'multi':body['local'].append(copy.deepcopy(video))
            with self.subTest(change=change), self.assertRaises(ValidationError):
                self.parse(body)


class RequestSchemaTests(unittest.TestCase):
    def test_schema_helper_does_not_commit_the_callers_transaction(self):
        db = sqlite3.connect(':memory:');self.addCleanup(db.close)
        db.execute('CREATE TABLE jobs(id TEXT PRIMARY KEY)')
        db.execute('BEGIN')
        db.execute("INSERT INTO jobs VALUES ('uncommitted')")
        ensure_request_schema(db)
        self.assertTrue(db.in_transaction)
        db.rollback()
        self.assertEqual(db.execute('SELECT count(*) FROM jobs').fetchone()[0], 0)
        self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='analysis_requests'").fetchone())

    def test_additive_idempotent_schema_dedupe_cascade_and_rollback(self):
        db = sqlite3.connect(':memory:');self.addCleanup(db.close)
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('CREATE TABLE jobs(id TEXT PRIMARY KEY)')
        db.execute("INSERT INTO jobs VALUES ('a')");db.commit()
        ensure_request_schema(db);ensure_request_schema(db)
        args = ('r1', 'a', 0, 'stt_initial', 'a'*64, 'b'*64, 1, '{}', 'config-v1', 'dedupe-a', 'pending', 1)
        sql = '''INSERT INTO analysis_requests(id,job_id,source_revision,source_kind,input_hash,
                 snapshot_hash,snapshot_schema_version,source_snapshot,config_fingerprint,
                 dedupe_key,state,created) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)'''
        db.execute(sql,args)
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute(sql, ('r2', *args[1:]))
        db.execute("DELETE FROM jobs WHERE id='a'")
        self.assertEqual(db.execute('SELECT count(*) FROM analysis_requests').fetchone()[0], 0)
        db.rollback()
        self.assertEqual(db.execute('SELECT count(*) FROM jobs').fetchone()[0], 1)
        self.assertEqual(db.execute('SELECT count(*) FROM analysis_requests').fetchone()[0], 0)


if __name__ == '__main__':
    unittest.main()
