"""
test_analysis_compat.py - 목차·요약의 고정 입력(source snapshot)과 요청 스키마 계약(S1 단계).

무엇을 고정하나:
  1. revision 0 의 인식 원본(recognition_original)과 검토 기준 자막(segments)은 서로 다른 것이다.
     이후 저장이 있어도 이미 붙잡은(capture) 입력과 원본 대본은 바뀌지 않는다.
  2. 저장하지 않은 자막을 '수정됨'으로 꾸며 내지 않는다(saved 대본이 빈 값).
  3. 입력 모델은 불변(frozen)이고 JSON 왕복이 같으며, 해시는 유니코드 정규화·순서·시간을 그대로 반영한다
     (NFC '가'와 NFD 자모 '가'를 정규화하지 않아 해시가 다르다).
     snapshot_hash 는 원본 대본과 영상 해시까지 묶는다.
  4. 읽기 트랜잭션 안에서 다른 연결이 저장해도 섞인 revision 을 읽지 않는다.
  5. 잘못된 revision·시간·id·형식은 명시적 오류이며, 오류 문구에 자막 본문이 새지 않는다.
  6. analysis_requests 스키마 생성은 호출자의 트랜잭션을 커밋하지 않고, 추가만 하며 중복 생성에 안전하다.
왜: 목차·요약은 "어느 revision 의 어떤 자막으로 만들었는가"로 최신 여부(stale)를 판정한다.
    입력이 흔들리면 오래된 결과가 최신으로 보이거나 원본 비교가 깨진다.

가짜 객체: 없다. 임시 폴더의 실제 SQLite Store 를 쓰고, 모델·HTTP 클라이언트는 쓰지 않는다.
  analysis_source 는 테스트 전용 도우미다(아래 설명). 메서드 이름의 s1_tNN 은 S1 단계 검사 항목 번호다.
실행(bangul-subtitle-windows 에서 .venv 의 Python 으로):
  python -B -m unittest discover -s tests -p "test_analysis_compat.py"   또는 전체 검사 scripts/test.ps1
"""
# 표준 라이브러리: copy - 입력 사전을 복사해 한 필드씩 바꾸기, sqlite3 - 메모리 DB 로 스키마 도우미 검사
import copy
from pathlib import Path
import sqlite3
import tempfile
import unittest

from pydantic import ValidationError   # pydantic - frozen 모델에 대입할 때 나는 예외

# 검사 대상: 고정 입력 읽기(capture_source)·검증·대본 렌더링·해시, analysis_requests 스키마 도우미
from backend.app.analysis_schema import (
    SourceContractError, capture_source, ensure_request_schema,
    render_original_scripts, render_saved_scripts, snapshot_hash, source_hash,
    validate_source,
)
from backend.app.errors import DomainError
from backend.app.store import Store


def analysis_source(store, job_id, revision=None):
    """테스트 전용: 목차·요약 입력이 될 고정 자막 계약을 읽는다(제품 코드의 같은 이름 메서드는 2026-11-02 제거)."""
    try:
        with store.connection() as db:
            db.execute('BEGIN')
            return capture_source(db, job_id, revision)
    except SourceContractError as exc:
        error = DomainError(str(exc), exc.status)
        error.code = exc.code
        raise error from None


class SourceContractTests(unittest.TestCase):
    """실제 Store 에서 붙잡은 고정 입력의 revision·원본 분리·불변성·해시·오류 문구를 본다."""

    def setUp(self):
        # 자막 두 줄(이모지·따옴표·줄바꿈 포함, 소수 초 시각)로 완료된 영상 'video-a'. 아직 저장하지 않아 revision 0.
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
        """첫 줄 문구를 text 로 저장한다. revision 을 주지 않으면 지금 revision 을 기준으로 저장한다."""
        data = self.store.result('video-a')
        self.store.save('video-a', data['job']['revision'] if revision is None else revision,
                        [dict(id=data['segments'][0]['id'], text=text)])

    def test_s1_t01_r0_original_and_review_baseline_are_distinct(self):
        """revision 0 의 segments 와 recognition_original 은 따로 읽힌다. 기준 구간 시각을 바꿔도 원본 시각은 그대로다."""
        source = analysis_source(self.store, 'video-a')
        self.assertEqual((source.source_revision, source.source_kind), (0, 'stt_initial'))
        self.assertEqual(source.media.filename, '교육.원본.mp4')
        self.assertEqual(source.recognition_original[0].start_ms, 1234)
        self.assertEqual(source.segments[0].text, source.recognition_original[0].text)
        with self.store.connection() as db:
            # 과거에 저장된 기준 구간은 원래 STT 구간과 다를 수 있다.
            db.execute('UPDATE segments SET end=3.5 WHERE job_id=? AND sequence=1', ('video-a',))
        changed = analysis_source(self.store, 'video-a')
        self.assertEqual(changed.segments[0].end_ms, 3500)
        self.assertEqual(changed.recognition_original[0].end_ms, 4567)

    def test_s1_t02_no_phantom_correction(self):
        """저장 전에는 교정 대본이 비어 있고, 원본 대본은 SRT 시각·특수문자·줄바꿈→공백을 그대로 담는다."""
        source = analysis_source(self.store, 'video-a')
        self.assertEqual(render_saved_scripts(source), ('', ''))
        srt, full = render_original_scripts(source)
        self.assertIn('00:00:01,234 --> 00:00:04,567', srt)
        self.assertIn('"한글" 😀', srt)
        self.assertIn('이상이 있으면 작업을 중단합니다.', full)
        self.assertEqual(self.store.job('video-a')['revision'], 0)

    def test_s1_t03_captured_input_and_r0_survive_later_saves(self):
        """두 번 저장해도 이미 붙잡은 입력·revision 0·revision 1 입력과 원본 대본은 바뀌지 않는다."""
        initial = analysis_source(self.store, 'video-a')
        original_scripts = render_original_scripts(initial)
        initial_hash = snapshot_hash(initial)
        self.save('첫 번째 수정입니다.')
        first = analysis_source(self.store, 'video-a')
        self.save('두 번째 수정입니다.')
        historical = analysis_source(self.store, 'video-a', 1)
        zero = analysis_source(self.store, 'video-a', 0)
        self.assertEqual(snapshot_hash(initial), initial_hash)
        self.assertEqual(snapshot_hash(zero), initial_hash)
        self.assertEqual(historical, first)
        self.assertEqual(first.correction_state, 'saved_manual')
        self.assertIn('첫 번째 수정입니다.', render_saved_scripts(first)[0])
        self.assertNotIn('두 번째 수정입니다.', render_saved_scripts(first)[0])
        self.assertEqual(render_original_scripts(first), original_scripts)
        self.assertEqual(self.store.job('video-a')['revision'], 2)

    def test_s1_t03_structure_revision_has_its_own_cues(self):
        """두 줄을 합친 구조 저장은 segments 한 줄(source_ids 에 두 원래 id)이 되고 원본은 두 줄 그대로다."""
        original = analysis_source(self.store, 'video-a')
        rows = self.store.result('video-a')['segments']
        merged = [dict(id=rows[0]['id'], start=rows[0]['start'], end=rows[-1]['end'],
                       text='두 구간을 사용자가 합쳤습니다.', source_ids=[r['id'] for r in rows])]
        self.store.save('video-a', 0, [], segments=merged)
        source = analysis_source(self.store, 'video-a')
        self.assertEqual(len(source.segments), 1)
        self.assertEqual(len(source.recognition_original), 2)
        self.assertEqual(source.segments[0].source_ids, tuple(r['id'] for r in rows))
        self.assertEqual(render_original_scripts(source), render_original_scripts(original))
        self.assertEqual(render_saved_scripts(source)[1], '두 구간을 사용자가 합쳤습니다.')

    def test_s1_t03_same_text_saved_does_not_mean_review_complete(self):
        """바꾼 것 없이 저장해도 saved_manual 일 뿐 '검토 완료'라는 상태는 만들지 않는다."""
        self.store.save('video-a', 0, [])
        source = analysis_source(self.store, 'video-a')
        self.assertEqual(source.correction_state, 'saved_manual')
        self.assertNotIn('review_completed', source.model_dump_json())
        self.assertNotEqual(render_saved_scripts(source), ('', ''))

    def test_s1_t04_immutable_nested_models_and_json_roundtrip(self):
        """입력 모델과 안쪽 목록은 바꿀 수 없고, JSON 왕복이 같으며, 덤프한 사전을 고쳐도 원래 해시는 그대로다."""
        source = analysis_source(self.store, 'video-a')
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
        """문구·시작 시각·id 가 하나만 달라도 source_hash 가 다르고, NFD·NFC 같은 글자도 다른 해시다."""
        source = analysis_source(self.store, 'video-a')
        body = source.model_dump(mode='json')
        baseline = source_hash(source.segments)
        for field, value in [('text', '가'), ('start_ms', 1235), ('id', 'different')]:
            changed = copy.deepcopy(body)
            changed['segments'][0][field] = value
            self.assertNotEqual(source_hash(validate_source(changed).segments), baseline)
        # decomposed 는 NFD(초성·중성 자모 두 글자), composed 는 NFC(완성형 한 글자) '가'다. 화면에서는 같아 보인다.
        decomposed = copy.deepcopy(body)
        decomposed['segments'][0]['text'] = '가'
        composed = copy.deepcopy(body)
        composed['segments'][0]['text'] = '가'
        self.assertNotEqual(source_hash(validate_source(decomposed).segments),
                            source_hash(validate_source(composed).segments))

    def test_s1_t04_snapshot_hash_binds_originals_and_media(self):
        """원본 대본이나 영상 해시만 바꿔도 snapshot_hash 는 달라진다(source_hash 는 segments 만 본다)."""
        source = analysis_source(self.store, 'video-a')
        changed = source.model_dump(mode='json')
        changed['recognition_original'][0]['text'] = '다른 원본 대본입니다.'
        different_original = validate_source(changed)
        self.assertEqual(source_hash(source.segments), source_hash(different_original.segments))
        self.assertNotEqual(snapshot_hash(source), snapshot_hash(different_original))
        changed = source.model_dump(mode='json')
        changed['media']['sha256'] = 'c' * 64
        self.assertNotEqual(snapshot_hash(source), snapshot_hash(validate_source(changed)))

    def test_s1_t04_historical_raw_order_is_not_rewritten(self):
        """원본의 시각 순서가 뒤바뀐 과거 기록도 고쳐 쓰지 않고 sequence 순서대로 그대로 렌더링한다."""
        source = analysis_source(self.store, 'video-a').model_dump(mode='json')
        source['recognition_original'][1]['start_ms'] = 1000
        historical = validate_source(source)
        srt, _ = render_original_scripts(historical)
        self.assertEqual(historical.recognition_original[1].start_ms, 1000)
        self.assertIn('2\n00:00:01,000 --> 00:00:09,001', srt)

    def test_s1_t05_reader_does_not_mix_a_concurrent_saved_revision(self):
        """읽기 트랜잭션을 연 뒤 다른 연결이 저장해도, 그 트랜잭션은 revision 0 을 일관되게 읽는다(WAL 스냅숏)."""
        with self.store.connection() as reader:
            reader.execute('BEGIN')
            self.assertEqual(reader.execute('SELECT revision FROM jobs WHERE id=?', ('video-a',)).fetchone()[0], 0)
            self.save('다른 연결에서 저장했습니다.')
            source = capture_source(reader, 'video-a')
            self.assertEqual(source.source_revision, 0)
            self.assertEqual(source.correction_state, 'not_saved')
            self.assertNotIn('다른 연결', source.segments[0].text)
        self.assertEqual(analysis_source(self.store, 'video-a').source_revision, 1)

    def test_s1_t06_missing_or_invalid_revision_is_explicit(self):
        """bool·음수·없는 revision·문자열은 SOURCE_REVISION_CONFLICT, 없는 영상은 404, 트랜잭션 밖 읽기는 거부한다."""
        for revision in (True, -1, 1, '0'):
            with self.subTest(revision=revision), self.assertRaises(DomainError) as error:
                analysis_source(self.store, 'video-a', revision)
            self.assertEqual(error.exception.code, 'SOURCE_REVISION_CONFLICT')
        with self.assertRaises(DomainError) as error:
            analysis_source(self.store, 'missing')
        self.assertEqual(error.exception.status, 404)
        with self.store.connection() as db:
            with self.assertRaises(SourceContractError) as error:
                capture_source(db, 'video-a')
        self.assertEqual(error.exception.code, 'READ_TRANSACTION_REQUIRED')

    def test_s1_t06_missing_original_is_never_fabricated(self):
        """인식 원본이 없는 완료 영상은 ORIGINAL_MISSING 이고, 원본을 지어내거나 영상 상태를 바꾸지 않는다."""
        self.store.register([dict(id='legacy', name='과거.mp4', relative_path='과거.mp4',
            path=self.root / 'legacy.mp4', digest='b' * 64, duration=10)])
        self.store.update_job('legacy', state='completed')
        with self.assertRaises(DomainError) as error:
            analysis_source(self.store, 'legacy')
        self.assertEqual(error.exception.code, 'ORIGINAL_MISSING')
        self.assertEqual(self.store.job('legacy')['state'], 'completed')

    def test_s1_t06_invalid_times_ids_and_types_do_not_leak_text(self):
        """잘못된 시각·id·형식·상태 조합은 SNAPSHOT_INVALID 이고 오류 문구에 자막 본문('보호구')이 없다."""
        source = analysis_source(self.store, 'video-a').model_dump(mode='json')
        cases = []
        # bool 시각, 문자열 시각, 시작과 같은 끝(길이 0), 영상 길이(20초) 넘는 끝, 문구 없음
        for key, value in [('start_ms', True), ('end_ms', '4567'), ('end_ms', 1234),
                           ('end_ms', 21000), ('text', None)]:
            item = copy.deepcopy(source)
            item['segments'][0][key] = value
            cases.append(item)
        item = copy.deepcopy(source)
        item['segments'][1]['id'] = item['segments'][0]['id']  # 중복 id
        cases.append(item)
        item = copy.deepcopy(source)
        item['segments'][1]['start_ms'] = 4000  # 앞 구간과 겹치는 시간
        cases.append(item)
        item = copy.deepcopy(source)
        item['correction_state'] = 'saved_manual'  # revision 0 인데 저장됨
        cases.append(item)
        item = copy.deepcopy(source)
        item['snapshot_schema_version'] = True  # bool 은 정수가 아니다
        cases.append(item)
        for item in cases:
            with self.subTest(item=item), self.assertRaises(SourceContractError) as error:
                validate_source(item)
            self.assertEqual(error.exception.code, 'SNAPSHOT_INVALID')
            self.assertNotIn('보호구', str(error.exception))
        with self.assertRaises(SourceContractError):   # 중복 키 JSON
            validate_source('{"media":{},"media":{}}')

    def test_s1_t06_no_speech_snapshot_is_storable_but_not_analyzable(self):
        """말소리가 없는(빈) 입력은 저장 형식으로는 유효하지만 require_text=True 면 NO_TEXT 로 거부한다."""
        body = analysis_source(self.store, 'video-a').model_dump(mode='json')
        body['segments'] = []
        body['recognition_original'] = []
        source = validate_source(body)
        self.assertEqual(render_original_scripts(source), ('', ''))
        with self.assertRaises(SourceContractError) as error:
            validate_source(source, require_text=True)
        self.assertEqual(error.exception.code, 'NO_TEXT')


class RequestSchemaTests(unittest.TestCase):
    """ensure_request_schema 가 호출자 트랜잭션을 건드리지 않고, 추가·중복 안전·중복 제거·연쇄 삭제를 지키는지 본다."""

    def test_schema_helper_does_not_commit_the_callers_transaction(self):
        """열린 트랜잭션 안에서 불러도 커밋하지 않아, 롤백하면 호출자의 INSERT 와 새 테이블이 함께 사라진다."""
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.execute('CREATE TABLE jobs(id TEXT PRIMARY KEY)')
        db.execute('BEGIN')
        db.execute("INSERT INTO jobs VALUES ('uncommitted')")
        ensure_request_schema(db)
        self.assertTrue(db.in_transaction)
        db.rollback()
        self.assertEqual(db.execute('SELECT count(*) FROM jobs').fetchone()[0], 0)
        self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='analysis_requests'").fetchone())

    def test_additive_idempotent_schema_dedupe_cascade_and_rollback(self):
        """두 번 불러도 안전하고, 같은 dedupe_key 는 거부되며, 영상을 지우면 요청도 연쇄 삭제된다."""
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('CREATE TABLE jobs(id TEXT PRIMARY KEY)')
        db.execute("INSERT INTO jobs VALUES ('a')")
        db.commit()
        ensure_request_schema(db)
        ensure_request_schema(db)  # 두 번 불러도 안전해야 한다.
        args = ('r1', 'a', 0, 'stt_initial', 'a' * 64, 'b' * 64, 1, '{}', 'config-v1', 'dedupe-a', 'pending', 1)
        sql = '''INSERT INTO analysis_requests(id,job_id,source_revision,source_kind,input_hash,
                 snapshot_hash,snapshot_schema_version,source_snapshot,config_fingerprint,
                 dedupe_key,state,created) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)'''
        db.execute(sql, args)
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute(sql, ('r2', *args[1:]))
        db.execute("DELETE FROM jobs WHERE id='a'")
        self.assertEqual(db.execute('SELECT count(*) FROM analysis_requests').fetchone()[0], 0)
        db.rollback()
        self.assertEqual(db.execute('SELECT count(*) FROM jobs').fetchone()[0], 1)
        self.assertEqual(db.execute('SELECT count(*) FROM analysis_requests').fetchone()[0], 0)


if __name__ == '__main__':
    unittest.main()
