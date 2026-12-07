"""목차 생성 쪽(analysis_schema·validation·exports·topics·requests·service)의 화이트박스 경로 검사.

- 순수 함수와 격리된 SQLite 만 쓴다. 임베딩·텍스트 모델은 대역(double)이다.
- 삭제된 기능(요약 조건 검사, 키워드 어휘, v2 partition·validate_summary, analysis_wire, LegacyAnalyses)은 검사하지 않는다.
- 요청 행이 취소·삭제·변경된 실행은 결과를 저장하지 않고 끊김(InterruptedError)으로 닫히는지 본다
  (Analyses._validated_source·_publish_result).

덮는 분기:
  - analysis_schema: validate_source 계약 조건(파일 이름, source_ids 중복, 인식 원본 순번·시각·빈 목록, 중복 키 JSON,
    NO_TEXT), _milliseconds 거부값, ChapterVideoEntry 의 목차·타임라인 길이 일치, capture_source 의 트랜잭션·영상·
    revision 검사와 저장 revision 읽기 실패 코드.
  - analysis_validation.korean: 원문에 한글이 없으면 검사하지 않고, 있으면 영어 제목을 거부한다.
  - analysis_exports: export_files 의 파일 구성·제목 이스케이프, result_table 의 행 구성, table_csv 의 Excel 호환·수식 차단.
  - analysis_topics: validate_new_chapters 의 빈 목록·원본에 없는 ID, analyze 체크포인트의 구조 검사·목차 재사용·소유 불완전.
  - analysis_service.Analyses: readiness 의 임베딩 미준비, request 의 실행 재사용·실패 뒤 재요청·미완료 자막 409,
    recover 의 종료 중·진행 중 실행 대기·큐 제출 실패, execute 의 없는 실행·취소된 요청, _publish_result 의 변경 감지.
왜: 목차 결과는 "그 결과를 만든 고정 입력"과 짝이 맞아야만 화면·다운로드에 쓰인다. 입력이 바뀌거나 손상된 경우를
    500 이나 엉뚱한 결과 저장이 아니라 정해진 코드로 끊는지 조건마다 확인한다.
가짜 객체·fixture:
  - snapshot(): 자막 한 줄짜리 최소 고정 입력 사전(아래 정의). 키워드 인자로 일부를 바꿔 계약 위반을 만든다.
  - test_analysis_topics.Model(TopicModel)·source: 목차 파이프라인 대역 모델과 문장 목록 → 고정 입력.
  - test_analysis.Model(ServiceModel): create_app 의 analysis_factory 로 넣는 앱용 목차 대역.
  - AnalysisServiceTests 는 임시 폴더로 실제 create_app 을 띄우고 Worker.submit_analysis 만 patch 한다.
실행: bangul-subtitle-windows 에서 `.venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_whitebox_core_analysis2.py"`
"""
# 표준 라이브러리: JSON, CSV 다시 읽기, 문자열 스트림, 경로, import 경로, 임시 폴더, 가짜 행 객체, 테스트 틀, 대역 교체
import json
import csv
import io
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

# fastapi.testclient.TestClient: 서버 없이 앱 lifespan(Store·Worker·Analyses 생성)을 돌린다.
from fastapi.testclient import TestClient

# tests 폴더를 import 경로에 넣어 test_analysis·test_analysis_topics 의 대역을 가져온다.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from backend.app.analysis_exports import export_files, result_table, table_csv  # 다운로드 파일·결과 표·CSV
# 고정 입력 계약(SourceSnapshot)과 km101 영상 항목 모델, 저장본 읽기, 해시, 초→ms 변환
from backend.app.analysis_schema import (ChapterVideoEntry, SourceContractError, capture_source, snapshot_hash,
                                         validate_source, _milliseconds)
from backend.app.analysis_topics import analyze, fingerprint, validate_new_chapters  # 목차 생성·설정 지문·목차 검증
from backend.app.errors import DomainError                       # 화면에 보일 오류(status·code)
from backend.app.store import Store                              # SQLite 작업 저장소
from backend.app.analysis_requests import register_source        # analysis_requests 행(고정 입력 요청) 등록
from backend.app.config import Settings                          # 작업 폴더 설정
from backend.app.main import create_app                          # FastAPI 앱 조립
from test_analysis import Model as ServiceModel                  # 앱용 목차 모델 대역
from test_analysis_topics import Model as TopicModel, source     # 파이프라인 대역 모델, 문장 → 고정 입력


def snapshot(**changes):
    """계약을 만족하는 최소 고정 입력 사전(영상 100초, 자막·인식 원본 각 한 줄). changes 로 최상위 키를 바꾼다."""
    value = dict(media=dict(job_id='j', filename='a.mp4', sha256='0' * 64, duration_ms=100000),
                 source_revision=0, source_kind='stt_initial', correction_state='not_saved',
                 segments=[dict(id='s0', start_ms=0, end_ms=1000, text='가')],
                 recognition_original=[dict(sequence=1, start_ms=0, end_ms=1000, text='가')])
    value.update(changes)
    return value


class SchemaTests(unittest.TestCase):
    """analysis_schema 의 고정 입력 계약 검증(validate_source)·시각 변환·km101 영상 항목 모델."""

    def assertInvalid(self, value):
        """validate_source(value) 가 SourceContractError 로 거부하는지 확인한다."""
        with self.assertRaises(SourceContractError):
            validate_source(value)

    def test_contract_conditions(self):
        """경로 조작 파일 이름, source_ids 중복, 길이 0·순번 건너뜀·영상 밖 인식 원본, 빈 원본, 중복 키 JSON 을 거부한다.

        require_text=True 이면 공백뿐인 자막만 있는 입력은 NO_TEXT 다.
        """
        validate_source(snapshot())
        # 파일 이름은 경로 구분자·'..'·':' 가 없는 순수 이름이어야 한다.
        for name in ('..', 'a/b', 'a\\b', 'a:b'):
            self.assertInvalid(snapshot(media=dict(job_id='j', filename=name, sha256='0' * 64, duration_ms=1)))
        self.assertInvalid(snapshot(segments=[dict(id='s0', start_ms=0, end_ms=1000, text='가', source_ids=['x', 'x'])]))
        self.assertInvalid(snapshot(recognition_original=[dict(sequence=1, start_ms=5, end_ms=5, text='가')]))
        self.assertInvalid(snapshot(recognition_original=[dict(sequence=2, start_ms=0, end_ms=1000, text='가')]))
        # 영상 길이(100000ms)를 넘는 인식 원본
        self.assertInvalid(snapshot(recognition_original=[dict(sequence=1, start_ms=0, end_ms=200000, text='가')]))
        self.assertInvalid(snapshot(recognition_original=[]))
        # JSON 문자열 입력은 중복 키를 거부한다(뒤 값이 앞 값을 조용히 덮지 않게).
        self.assertInvalid('{"a":1,"a":2}')
        with self.assertRaises(SourceContractError) as caught:
            validate_source(snapshot(segments=[dict(id='s0', start_ms=0, end_ms=1000, text=' ')]), require_text=True)
        self.assertEqual(caught.exception.code, 'NO_TEXT')

    def test_milliseconds(self):
        """_milliseconds 는 초를 정수 ms 로 바꾸고 bool·음수·무한대·문자열·None 은 ValueError 다."""
        self.assertEqual(_milliseconds(1.5), 1500)
        for value in (True, -1, float('inf'), '1', None):
            with self.assertRaises(ValueError):
                _milliseconds(value)

    def test_chapter_video_entry_lengths_must_match(self):
        """ChapterVideoEntry 는 contents_text 와 timeline_text 의 개수가 다르면 검증 오류(ValueError 하위)다."""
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
    """analysis_schema.capture_source: 실제 Store(임시 SQLite)에서 저장본을 고정 입력으로 읽는 분기."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        media = root / 'a.mp4'
        media.write_bytes(b'x')
        self.store = Store(root / 'data/w.sqlite3')
        # 영상 'j' 를 등록 → 묶음 시작 → 처리 중으로 claim → 자막 두 줄로 STT 완료(revision 0)까지 만든다.
        bid = self.store.register([dict(id='j', name='a.mp4', relative_path='a.mp4', path=media,
                                        digest='0' * 64, duration=60)])
        self.store.start(bid, 'turbo', 1)
        self.store.claim_job('j')
        self.store.complete('j', [dict(start=0, end=1, text='가'), dict(start=1, end=2, text='나')])

    def capture(self, revision=None):
        """읽기 트랜잭션(BEGIN) 안에서 capture_source(db, 'j', revision) 를 부른다."""
        with self.store.connection() as db:
            db.execute('BEGIN')
            return capture_source(db, 'j', revision)

    def assertCode(self, code, call):
        """call() 이 SourceContractError 를 내고 그 code 가 기대값인지 확인한다."""
        with self.assertRaises(SourceContractError) as caught:
            call()
        self.assertEqual(caught.exception.code, code)

    def test_guard_paths(self):
        """트랜잭션 밖 READ_TRANSACTION_REQUIRED, 없는 영상 VIDEO_NOT_FOUND, 범위 밖·int 아닌 revision 은 SOURCE_REVISION_CONFLICT."""
        with self.store.connection() as db:
            self.assertCode('READ_TRANSACTION_REQUIRED', lambda: capture_source(db, 'j'))
            db.execute('BEGIN')
            self.assertCode('VIDEO_NOT_FOUND', lambda: capture_source(db, 'missing'))
        # -1 은 음수, 1 은 지금 revision(0)보다 큼, True·'0' 은 int 가 아니다(bool 도 type 검사로 거른다).
        for revision in (-1, 1, True, '0'):
            self.assertCode('SOURCE_REVISION_CONFLICT', lambda: self.capture(revision))
        self.assertEqual(self.capture().source_revision, 0)

    def test_saved_revision_paths(self):
        """revision 1 이상은 revisions.content 를 읽는다: 행 없음 SOURCE_REVISION_MISSING, JSON·키·계약 오류는 SNAPSHOT_INVALID.

        올바른 저장본이면 source_kind='saved_revision' 이고 source_ids 가 튜플로 실린다.
        """
        # jobs.revision 을 2 로 올리고 revision 1 만 넣어 둔다. revisions 열 순서는 (job_id, revision, created, content) 다.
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
        # 저장 revision 의 행 형식: 초 단위 start·end, saved_text, 선택 키 source_ids(분할·병합 출처 ID)
        good = [dict(id='a', start=0, end=2, saved_text='가', source_ids=['x'])]
        with self.store.connection() as db:
            db.execute('UPDATE revisions SET content=?', (json.dumps(good),))
        captured = self.capture(1)
        self.assertEqual((captured.source_kind, captured.segments[0].source_ids), ('saved_revision', ('x',)))


class KoreanGuardTests(unittest.TestCase):
    """analysis_validation.korean: 한국어 원문 구간의 제목이 번역되지 않았는지 보는 검사."""

    def test_korean_guard(self):
        """원문에 한글이 없으면 영어 제목도 통과, 한글 원문에 원문에 없는 영어 제목이면 LANGUAGE_INVALID DomainError."""
        from backend.app.analysis_validation import korean
        korean('Safety', [SimpleNamespace(text='English only')])  # no Hangul source: not enforced
        with self.assertRaises(DomainError):
            korean('Safety', [SimpleNamespace(text='보호구')])


class ExportTests(unittest.TestCase):
    """analysis_exports: 목차 다운로드 파일 묶음, 결과 표, CSV 직렬화."""

    def test_file_set_and_title_escaping(self):
        """compat 이 있으면 파일 5종, 없으면 km101 JSON·CSV 가 빠진다. TXT 는 제목 그대로, VTT 는 '-->'·HTML 특수문자를 바꾼다.

        예약 이름 'con.mp4' 는 safe_stem 이 '영상' 으로 바꾼다.
        """
        # export_files 는 schema_version 을 보지 않으므로 필요한 키만 가진 사전이면 된다.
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
        """목차 둘을 가진 최소 km101 사전. 첫 제목은 '=' 로 시작하고 쉼표·따옴표를, 구간 요약은 줄바꿈을 담는다(CSV 경계값)."""
        chapter = dict(timeline_start='00:00:00', timeline_end='00:01:00', timeline_title='=위험, "제목"',
                       timeline_subtitle=['소제목1', '소제목2'], timeline_summary='줄\n바꿈')
        return dict(tag_all_text=['태그1', '태그2'], summary_all_text='전체 요약',
                    local=[dict(input_name='영상', timeline_text=[chapter, {**chapter, 'timeline_start': '00:01:00',
                                'timeline_end': '00:02:30', 'timeline_title': '둘째'}])])

    def test_result_table_is_one_whole_row_then_one_row_per_chapter(self):
        """첫 행은 '전체'(영상 이름·전체 요약·태그, 끝 시각은 마지막 목차 끝), 그 뒤 목차마다 한 행이고 소제목은 ' | ' 로 잇는다."""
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
    """analysis_topics 의 목차 검증과 체크포인트 재사용 분기."""

    def test_validate_new_chapters_guards(self):
        """빈 목록·목록 아님은 DomainError, 고정 입력에 없는 자막 ID 를 소유한 목차는 '원본에 없는 ID' 오류다."""
        s = source(['가나다입니다.'])
        for chapters in ([], 'x'):
            with self.assertRaises(DomainError):
                validate_new_chapters(chapters, s)
        chapter = dict(id='chapter-001', title='가나다', subtitle=[], summary='', owned_segment_ids=['zz'],
                       source_segment_ids=['zz'], start_ms=0, end_ms=9000)
        with self.assertRaisesRegex(DomainError, '원본에 없는 ID'):
            validate_new_chapters([chapter], s)

    def test_checkpoint_structure_and_chapter_mismatch(self):
        """analyze 체크포인트: signal 형식이 틀리면 CHECKPOINT_INVALID, 완성된 chapters 가 있으면 모델 호출 없이 재사용,
        그 목차가 자막을 다 소유하지 않으면 PARTITION_INCOMPLETE 다."""
        s = source(['장비를 점검합니다.', '도구를 정리합니다.'])
        model = TopicModel()
        # 지문·입력 해시가 맞는 체크포인트 바탕. 여기에 signal·chapters 를 바꿔 끼운다.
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
    """analysis_service.Analyses 의 request·recover·execute·_publish_result 분기를 실제 앱(임시 DB)에서 검사한다."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.settings = Settings(root=Path(temp.name))
        # STT 모델은 쓰지 않고(None), 목차 모델만 ServiceModel 대역으로 넣는다.
        self.client = TestClient(create_app(self.settings, model_factory=lambda _: None, analysis_factory=ServiceModel))
        # lifespan 을 setUp~cleanup 동안 열어 둔다(with 문 대신 직접 __enter__/__exit__).
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))
        self.store, self.manager = self.client.app.state.store, self.client.app.state.analyses
        # Worker 큐에는 넣지 않는다. 실행은 테스트가 execute 를 직접 불러 같은 스레드에서 한다.
        submit = patch.object(self.client.app.state.worker, 'submit_analysis')
        self.submit = submit.start()
        self.addCleanup(submit.stop)
        self.make('a')

    def make(self, jid, complete=True):
        """영상 jid 를 등록하고, complete=True 면 자막 두 줄로 STT 완료·묶음 종료까지 기록한다. 묶음 ID 를 돌려준다."""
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
        """영상 jid 의 analysis_runs 행 전체(실행 순번 순)."""
        with self.store.connection() as db:
            return [dict(r) for r in db.execute('SELECT * FROM analysis_runs WHERE job_id=? ORDER BY analysis_revision', (jid,))]

    def queued(self):
        """'a' 의 목차를 요청해 queued 실행 행을 만들고 그 ID 를 돌려준다."""
        self.manager.request('a')
        return self.runs()[-1]['id']

    def test_readiness_reports_missing_embedding(self):
        """텍스트 모델이 준비돼도 임베딩이 없으면 전체 available=False, reason 은 임베딩 쪽 사유다."""
        with patch.object(self.manager.model, 'readiness',
                          return_value=dict(available=True, reason=None, embedding=dict(available=False, reason='harrier'))):
            self.assertEqual(self.manager.readiness(), dict(available=False, reason='harrier',
                                                            embedding=dict(available=False, reason='harrier')))

    def test_request_reuses_active_and_completed_runs(self):
        """같은 입력이면 진행 중(queued) 실행도, 완료된 실행도 재사용해 새 실행 행을 만들지 않는다."""
        rid = self.queued()
        self.manager.request('a')                    # active run, same input: no new run
        self.assertEqual(len(self.runs()), 1)
        self.manager.execute(rid)
        self.assertEqual(self.runs()[-1]['state'], 'completed')
        self.manager.request('a')                    # completed with same input: reused
        self.assertEqual(len(self.runs()), 1)

    def test_failed_materialized_run_is_requested_again(self):
        """같은 입력이라도 이전 실행이 failed 면 parent 를 단 새 요청이 생겨 새 실행이 queued 로 올라간다."""
        self.queued()
        with self.store.connection() as db:
            db.execute("UPDATE analysis_runs SET state='failed'")
        self.manager.request('a')
        self.assertEqual([r['state'] for r in self.runs()], ['failed', 'queued'])

    def test_incomplete_source_is_a_coded_domain_error(self):
        """인식이 끝나지 않은 영상의 요청은 store_source 가 SourceContractError 의 code 를 옮긴 DomainError 로 바꾼다."""
        self.make('b', complete=False)
        with self.assertRaises(DomainError) as caught:
            self.manager.request('b')
        self.assertEqual(caught.exception.code, 'SOURCE_REVISION_CONFLICT')

    def test_recover_guards(self):
        """종료 중 recover 는 None. 진행 중 실행이 있으면 새 pending 요청은 실행 행이 되지 않고 기다린다."""
        self.manager.stopping.set()
        self.assertIsNone(self.manager.recover())
        self.manager.stopping.clear()
        self.queued()
        # 큐에 있는 실행의 요청을 부모로 하는 새 요청을 직접 넣어 "영상당 진행 중 실행 하나" 분기를 만든다.
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            parent = db.execute('SELECT id FROM analysis_requests').fetchone()['id']
            register_source(db, 'a', fingerprint(self.manager.model), parent=parent)
        self.assertEqual(self.manager.recover(), [])  # active run: the new pending request waits
        self.assertEqual(len(self.runs()), 1)

    def test_submit_failure_allows_later_notification(self):
        """큐 제출이 실패하면 예외가 올라가고 notified 에서 빠져, 다음 recover 가 같은 실행을 다시 알린다."""
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            register_source(db, 'a', fingerprint(self.manager.model))
        self.submit.side_effect = RuntimeError('queue closed')
        with self.assertRaises(RuntimeError):
            self.manager.recover()
        self.assertEqual(self.manager.notified, set())
        self.submit.side_effect = None
        self.assertEqual(len(self.manager.recover()), 1)

    def test_submit_failure_releases_runs_not_yet_submitted(self):
        """여러 실행을 알리다 중간에 실패하면 실패한 실행과 그 뒤 실행 모두 notified 에서 빠진다.

        막는 결함: 실패한 실행만 빠지고 뒤 실행은 큐에 없는데 notified 에 남아, 서버를 다시 켤 때까지 알리지 않았다.
        """
        self.manager.notified.update({'x', 'y', 'z'})

        def submit(run_id):
            """'y' 를 넣을 때만 큐가 닫힌 것처럼 실패한다."""
            if run_id == 'y':
                raise RuntimeError('queue closed')

        self.submit.side_effect = submit
        with self.assertRaises(RuntimeError):
            self.manager._enqueue(['x', 'y', 'z'])
        self.assertEqual(self.manager.notified, {'x'})

    def test_execute_unknown_run_does_nothing(self):
        """queued 행이 없는 ID 는 _claim 이 None 을 돌려 아무것도 하지 않는다."""
        self.assertIsNone(self.manager.execute('missing'))

    def test_cancelled_request_cancels_run(self):
        """실행 전에 요청이 cancelled 가 되면 _validated_source 의 InterruptedError 로 끊기고 실행은 cancelled 로 끝난다."""
        rid = self.queued()
        with self.store.connection() as db:
            db.execute("UPDATE analysis_requests SET state='cancelled'")
        self.manager.execute(rid)
        self.assertEqual(self.runs()[-1]['state'], 'cancelled')

    def test_changed_request_is_not_published(self):
        """_publish_result: 시작 때 읽은 요청과 지금 요청의 고정 입력·설정 지문이 다르거나, 요청이 취소·삭제됐으면
        결과를 저장하지 않고 InterruptedError 다."""
        rid = self.queued()
        run = self.runs()[-1]
        with self.store.connection() as db:
            request = dict(db.execute('SELECT * FROM analysis_requests').fetchone())
        # source_snapshot 은 "시작 때 읽은 요청" 쪽을, config_fingerprint 는 실행 행 쪽을 바꿔 DB 의 요청과 어긋나게 한다.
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
