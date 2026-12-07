"""텍스트·자막 분할 모듈의 화이트박스(기본 경로·조건) 검사.

- 대상: diagnostics, summary_context, subtitle_exports, subtitle_results, segmentation(시간 창),
  segment_edits, sentence_segmentation, adaptive_segmentation(공통 계약), subtitle_reflow(_preview).
- 순수 함수 호출, 임시 SQLite, 가짜 Kiwi(FakeKiwi)만 쓴다. 모델 추론·사용자 데이터·실행 중 서버는 없다.
- 결함 회귀: W1(길이 0 자막), W2(빈 자막뿐인 목차 힌트), W3(손상된 저장 목차).
- 각 검사는 자기가 통과시키는 판정 결과를 이름이나 주석으로 밝힌다.
- 왜: 자막 분할·내보내기·요약 입력은 원자 조건(NaN·무한대·음수·겹침·빈 글·순서)마다 다른 거절 경로가 있다.
  실제 Whisper·Kiwi·서버 없이 각 조건을 한 번씩 열어 거절 사유와 정상 결과를 고정한다.
- 가짜 객체·fixture: FakeKiwi(공백 단위 형태소 분석기 대역), FakeStore(connection() 만 있는 SQLite 저장소 대역),
  TempDB(임시 DB), EditDB(segment_edits 용 jobs·segments·revisions 표), PreviewStore(preview_reflow 용 저장소 대역).
- 실행: bangul-subtitle-windows 에서 `.venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_whitebox_text.py"`
"""
# 표준 라이브러리
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import os
import json
import math
import sqlite3
import tempfile
import unittest

# 검사 대상 모듈은 각 검사 안에서 가져온다. 여기서는 공통 예외만 가져온다.
from backend.app.errors import DomainError


def tok(form, tag, start, end=None):
    """Kiwi 토큰 대역(form·tag·start·end). end 를 주지 않으면 start + 글자 수다."""
    return SimpleNamespace(form=form, tag=tag, start=start, end=start + len(form) if end is None else end)


class FakeKiwi:
    """kiwipiepy.Kiwi 대역. 공백으로 낱말을 나누고, 끝의 [.!?] 는 SF(문장부호) 토큰으로 떼어 낸다.

    낱말 태그는 tags 사전에서 찾고 없으면 NNG(일반 명사)다. 문장은 SF 토큰 뒤에서 끝나고, ends 를 주면
    그 글자 위치에서 끝난다. tokens=False 면 문장의 tokens 가 None 이다(토큰 없는 분석 결과 분기).
    calls 에 split_into_sents 로 받은 글을 남긴다.
    """

    def __init__(self, tags=None, ends=None, tokens=True):
        self.tags, self.ends, self.tokens = tags or {}, ends, tokens
        self.calls = []

    def _tokens(self, text):
        import re
        result = []
        for match in re.finditer(r'\S+', text):
            word, start = match.group(), match.start()
            body = word.rstrip('.!?')
            if body:
                result.append(tok(body, self.tags.get(body, 'NNG'), start))
            for k, ch in enumerate(word[len(body):]):
                result.append(tok(ch, 'SF', start + len(body) + k))
        return result

    def split_into_sents(self, text, return_tokens=True):
        self.calls.append(text)
        tokens = self._tokens(text)
        if self.ends is not None:
            stops = sorted(e for e in self.ends if 0 < e <= len(text))
        else:
            stops = [t.end for t in tokens if t.tag == 'SF']
        if not stops or stops[-1] != len(text):
            stops.append(len(text))
        result, begin = [], 0
        for stop in stops:
            if stop <= begin:
                continue
            inside = [t for t in tokens if begin <= t.start < stop]
            result.append(SimpleNamespace(start=begin, end=stop, text=text[begin:stop],
                                          tokens=inside if self.tokens else None))
            begin = stop
        return result


class FakeStore:
    """Store 대역. 요약·미리보기 모듈이 쓰는 connection() 만 있다(행 접근은 sqlite3.Row)."""

    def __init__(self, path):
        self.path = path

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()


class TempDB(unittest.TestCase):
    """임시 폴더의 SQLite 파일 하나를 FakeStore 로 준비한다."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = FakeStore(Path(self.tmp.name) / 'w.db')


# --------------------------------------------------------------------------
# diagnostics (진단 로그)
# --------------------------------------------------------------------------
class DiagnosticsTests(unittest.TestCase):
    """diagnostics: 예외 위치 기록·오류 로그 파일 쓰기·회전·실패 처리. 경로·자막 문구를 남기지 않는지 본다."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'nested' / 'summary-errors.jsonl'

    def test_exception_frames_strip_paths_and_limit(self):
        """기본 8개(limit)까지 프레임을 남기고, 파일은 이름만 두며 예외 문구는 넣지 않는다."""
        from backend.app.diagnostics import exception_frames

        def deep(n):
            if n:
                deep(n - 1)
            raise RuntimeError('secret payload')
        try:
            deep(12)
        except RuntimeError as exc:
            frames = exception_frames(exc)
            short = exception_frames(exc, limit=2)
        self.assertEqual(len(frames), 8)
        self.assertEqual(len(short), 2)
        self.assertTrue(all('/' not in f['file'] and '\\' not in f['file'] for f in frames))
        self.assertNotIn('secret', json.dumps(frames))
        self.assertEqual(exception_frames(ValueError()), [])  # traceback 이 없으면 빈 목록

    def test_write_creates_parent_and_appends_utf8_jsonl(self):
        """없는 상위 폴더를 만들고 UTF-8 JSON 한 줄씩 덧붙이며 timestamp 를 더한다."""
        from backend.app.diagnostics import ErrorLog
        log = ErrorLog(self.path)
        log.write({'code': '요약', 'n': 1})       # 파일이 없으면 회전하지 않는다
        log.write({'code': 'B'})                 # 있어도 MAX_BYTES 미만이면 회전하지 않는다
        lines = self.path.read_text(encoding='utf-8').splitlines()
        self.assertEqual([json.loads(line)['code'] for line in lines], ['요약', 'B'])
        self.assertIn('timestamp', json.loads(lines[0]))

    def test_rotation_shifts_backups_and_drops_oldest(self):
        """MAX_BYTES 를 넘으면 .N 백업을 한 칸씩 밀고 가장 오래된 것을 지운 뒤 새 파일에 쓴다."""
        from backend.app.diagnostics import ErrorLog
        log = ErrorLog(self.path)
        log.MAX_BYTES = 10
        self.path.parent.mkdir(parents=True)
        self.path.write_text('current-0000', encoding='utf-8')
        # .1 없음(건너뜀), .2 있음(.3 으로 옮김), .3 있음(BACKUPS=3 이라 가장 오래된 것으로 지움)
        Path(str(self.path) + '.2').write_text('two', encoding='utf-8')
        Path(str(self.path) + '.3').write_text('three', encoding='utf-8')
        log.write({'code': 'X'})
        self.assertEqual(Path(str(self.path) + '.3').read_text(encoding='utf-8'), 'two')
        self.assertEqual(Path(str(self.path) + '.1').read_text(encoding='utf-8'), 'current-0000')
        self.assertFalse(Path(str(self.path) + '.2').exists())
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['code'], 'X')

    def test_describe_names_type_and_location_without_message_or_path(self):
        """describe 는 예외 종류와 '파일 이름:줄 함수'만 남기고 문구·폴더 경로는 넣지 않는다."""
        from backend.app.diagnostics import describe
        try:
            raise KeyError('비밀 자막 문구')
        except KeyError as exc:
            text = describe(exc)
        self.assertRegex(text, r'^KeyError at test_whitebox_text\.py:\d+ test_describe')
        self.assertNotIn('비밀', text)
        self.assertNotIn(os.sep, text)
        self.assertEqual(describe(ValueError('x')), 'ValueError')   # traceback 없는 예외

    def test_write_failures_are_logged_not_raised(self):
        """기록할 수 없는 값·쓰기 실패는 예외를 올리지 않고 uvicorn.error 경고 로그만 남긴다."""
        from backend.app.diagnostics import ErrorLog
        log = ErrorLog(self.path)
        cases = ({'big': 'x' * (70 * 1024)},      # 한 줄 크기 한도 초과 ValueError
                 {'nan': float('nan')},          # allow_nan=False 라 ValueError
                 {'obj': object()})              # JSON 으로 바꿀 수 없어 TypeError
        for record in cases:
            with self.subTest(record=list(record)), self.assertLogs('uvicorn.error', 'WARNING'):
                log.write(record)
        self.assertFalse(self.path.exists())
        blocked = ErrorLog(Path(self.tmp.name) / 'file')
        (Path(self.tmp.name) / 'file').mkdir()   # 경로가 폴더라 쓰기가 OSError
        with self.assertLogs('uvicorn.error', 'WARNING') as logs:
            blocked.write({'code': 'X'})
        self.assertIn('summary_diagnostic_write_failed', logs.output[0])


# --------------------------------------------------------------------------
# summary_context
# --------------------------------------------------------------------------
def summary_source(texts, revision=3):
    """요약 입력(source) 대역. 자막 i 는 i초에 시작해 0.9초 길이이고 영상 ID 는 'job' 이다."""
    segments = [SimpleNamespace(id=f's{i}', text=t, start_ms=i * 1000, end_ms=i * 1000 + 900)
                for i, t in enumerate(texts)]
    return SimpleNamespace(segments=segments, source_revision=revision,
                           media=SimpleNamespace(job_id='job'))


def chapter(cid, ids, start, end, title='제목'):
    """요약에 넘기는 목차 한 개(목차 분석 결과의 chapter 모양)."""
    return dict(id=cid, title=title, subtitle=[], summary='', owned_segment_ids=ids, start_ms=start, end_ms=end)


class SummaryContextTests(TempDB):
    """summary_context: 요약용 목차 준비(prepare_chapters)·저장 목차 읽기(capture_chapters)·목차 해시."""

    def code(self, call):
        """call 이 DomainError 를 내는지 확인하고 그 오류 코드를 돌려준다."""
        with self.assertRaises(DomainError) as caught:
            call()
        return caught.exception.code

    def test_digest_ignores_extra_keys_and_tracks_titles(self):
        """chapter_digest 는 정해진 키만 보고 다른 키는 무시하며, 제목이 바뀌면 달라진다."""
        from backend.app.summary_context import chapter_digest
        a = [chapter('c1', ['s0'], 0, 900)]
        self.assertEqual(chapter_digest(a), chapter_digest([dict(a[0], extra=1)]))
        self.assertNotEqual(chapter_digest(a), chapter_digest([dict(a[0], title='다른')]))

    def test_none_builds_single_whole_video_hint(self):
        """목차가 없으면 빈 글을 뺀 모든 자막을 가진 영상 전체 목차 하나를 만든다."""
        from backend.app.summary_context import prepare_chapters
        result = prepare_chapters(summary_source(['가', '  ', '나']))
        self.assertEqual(result[0]['owned_segment_ids'], ['s0', 's2'])
        self.assertEqual((result[0]['start_ms'], result[0]['end_ms']), (0, 2900))
        self.assertEqual(result[0]['_source_revision'], 3)

    def test_none_with_only_blank_text_is_domain_error(self):
        # 회귀 W2: 글이 모두 비면 rows[0] 이 IndexError 였다. 지금은 정해진 도메인 오류다.
        from backend.app.summary_context import prepare_chapters
        self.assertEqual(self.code(lambda: prepare_chapters(summary_source([' ', '']))),
                         'SUMMARY_CHAPTERS_REQUIRED')

    def test_each_invalid_chapter_condition(self):
        """목록 아님·빈 목록·형식 오류·중복 ID 는 SUMMARY_CHAPTERS_REQUIRED, 자막을 다 덮지 않으면 PARTITION_INCOMPLETE.
        이미 있는 _source_revision 은 그대로 둔다."""
        from backend.app.summary_context import prepare_chapters
        src = summary_source(['가'])
        good = chapter('c1', ['s0'], 0, 900)
        bad = ('not-list', [], [None], [{'id': 'c1'}], [dict(good, id=1)], [dict(good, id='')],
               [dict(good, title=2)], [dict(good, title='  ')], [dict(good, owned_segment_ids='s0')])
        for value in bad:
            with self.subTest(value=value):
                self.assertEqual(self.code(lambda: prepare_chapters(src, value)), 'SUMMARY_CHAPTERS_REQUIRED')
        two = summary_source(['가', '나'])
        dup = [chapter('c1', ['s0'], 0, 900), chapter('c1', ['s1'], 1000, 1900)]
        self.assertEqual(self.code(lambda: prepare_chapters(two, dup)), 'SUMMARY_CHAPTERS_REQUIRED')
        self.assertEqual(self.code(lambda: prepare_chapters(two, [chapter('c1', ['s0'], 0, 900)])),
                         'PARTITION_INCOMPLETE')
        kept = prepare_chapters(src, [dict(good, _source_revision=1)])
        self.assertEqual(kept[0]['_source_revision'], 1)

    def make_runs(self, *rows):
        """capture_chapters 가 읽는 analysis_runs 표를 만들고 행을 넣는다."""
        with self.store.connection() as db:
            db.execute('CREATE TABLE analysis_runs(job_id TEXT, state TEXT, analysis_revision INT, result TEXT, source_revision INT)')
            db.executemany('INSERT INTO analysis_runs VALUES (?,?,?,?,?)', rows)

    def test_capture_paths(self):
        """손상된 행·실패 행·다른 영상 행은 건너뛰고, 이 영상의 유효한 completed 결과를 고른다(여기서는 리비전 2)."""
        from backend.app.summary_context import capture_chapters
        src = summary_source(['가'])
        good = json.dumps({'chapters': [chapter('c1', ['s0'], 0, 900)]})
        self.make_runs(('job', 'completed', 1, '{"chapters": "bad"}', 1),
                       ('job', 'completed', 2, good, 2), ('job', 'failed', 3, None, 3),
                       ('other', 'completed', 9, None, 9))
        with self.store.connection() as db:
            result = capture_chapters(db, src)
        self.assertEqual(result[0]['_source_revision'], 2)

    def test_capture_rejects_missing_and_corrupt_rows(self):
        """완료 행이 없거나 저장 결과가 손상되면 모두 SUMMARY_CHAPTERS_REQUIRED 다(W3)."""
        from backend.app.summary_context import capture_chapters
        src = summary_source(['가'])
        self.make_runs()
        with self.store.connection() as db:
            self.assertEqual(self.code(lambda: capture_chapters(db, src)), 'SUMMARY_CHAPTERS_REQUIRED')
        # JSON 오류(ValueError)·NULL(TypeError)·키 없음(KeyError), 그리고 회귀 W3 인 목록·객체가 아닌
        # `chapters` 값이 모두 같은 도메인 오류여야 한다.
        for payload in ('{', None, '{}', '[]', '{"chapters": null}', '{"chapters": "ab"}',
                        '{"chapters": [1]}', '{"chapters": []}'):
            with self.subTest(payload=payload), self.store.connection() as db:
                db.execute('DELETE FROM analysis_runs')
                db.execute('INSERT INTO analysis_runs VALUES (?,?,?,?,?)', ('job', 'completed', 1, payload, 1))
                self.assertEqual(self.code(lambda: capture_chapters(db, src)), 'SUMMARY_CHAPTERS_REQUIRED')


# --------------------------------------------------------------------------
# subtitle_exports
# --------------------------------------------------------------------------
def row(i, start, end, text):
    """내보내기 입력 행 한 개(Store.segments 의 모양)."""
    return dict(id=f'r{i}', start=start, end=end, saved_text=text)


class SubtitleExportTests(unittest.TestCase):
    """subtitle_exports: 시각 표기·검증·SAMI 이벤트·형식별 본문·인코딩·미리보기 표시."""

    def test_timestamp_clamps_negative_and_carries_units(self):
        """음수는 0 으로, 반올림한 밀리초는 위 단위로 올리며, 100시간 이상도 그대로 적는다."""
        from backend.app.subtitle_exports import timestamp
        self.assertEqual(timestamp(-3), '00:00:00,000')
        self.assertEqual(timestamp(3725.25), '01:02:05,250')
        self.assertEqual(timestamp(59.9996), '00:01:00,000')
        self.assertEqual(timestamp(360000), '100:00:00,000')

    def test_timed_cues_each_rejection_and_normalization(self):
        """NaN·무한대·음수·끝이 시작보다 앞섬·순서 역전·NUL 은 거절하고, 나머지는 밀리초 정수로 바꾼다."""
        from backend.app.subtitle_exports import timed_cues
        for bad in (row(1, math.nan, 1, 'a'), row(1, 0, math.inf, 'a'), row(1, -1, 1, 'a'), row(1, 2, 1, 'a')):
            with self.subTest(bad=bad), self.assertRaises(DomainError):
                timed_cues([bad])
        with self.assertRaises(DomainError):
            timed_cues([row(1, 2, 3, 'a'), row(2, 1, 3, 'b')])      # 시작 순서가 거꾸로다
        with self.assertRaises(DomainError):
            timed_cues([row(1, 0, 1, 'a\x00')])
        # 길이 0 은 1ms 로 늘리고, CRLF·CR 은 LF 로 바꾸고, 같은 시작 시각은 허용한다
        self.assertEqual(timed_cues([row(1, 1, 1, 'a\r\nb\rc'), row(2, 1, 2, 'd')]),
                         [(1, 1000, 1001, 'a\nb\nc'), (2, 1000, 2000, 'd')])
        self.assertEqual(timed_cues([]), [])

    def test_sami_events_gap_adjacent_and_overlap(self):
        """SAMI 는 시점 이벤트 목록이다. 빈틈은 &nbsp;, 겹침은 두 글을 <br> 로 합치고, HTML 문자는 이스케이프한다."""
        from backend.app.subtitle_exports import sami_events
        events = sami_events([row(1, 0, 1, '<a&b>'), row(2, 1, 2, 'x\ny'),
                              row(3, 3, 5, 'c'), row(4, 4, 6, 'd')])
        self.assertEqual(events, [(0, '&lt;a&amp;b&gt;'), (1000, 'x<br>y'), (2000, '&nbsp;'),
                                  (3000, 'c'), (4000, 'c<br>d'), (5000, 'd'), (6000, '&nbsp;')])
        self.assertEqual(sami_events([]), [(0, '&nbsp;')])
        self.assertEqual(sami_events([row(1, 2, 3, 'a')])[0], (0, '&nbsp;'))

    def test_export_encoding_guard_conditions(self):
        """SMI 는 UTF-8·CP949 만, SRT·TXT 는 UTF-8 만 허용한다. 모르는 형식(ass)도 거절한다."""
        from backend.app.subtitle_exports import export_text
        for fmt, enc in (('smi', 'latin-1'), ('srt', 'cp949'), ('txt', 'cp949')):
            with self.subTest(fmt=fmt, enc=enc), self.assertRaises(DomainError):
                export_text([], fmt, enc)
        with self.assertRaises(DomainError):
            export_text([], 'ass')

    def test_txt_vtt_srt_smi_bodies(self):
        """형식별 본문: TXT 는 BOM 붙은 글, VTT 는 빈 줄을 공백 줄로 바꾸고 이스케이프, SRT 는 쉼표 시각,
        SMI 는 charset 표기. CP949 로 못 쓰는 문자(이모지)는 거절한다."""
        from backend.app.subtitle_exports import export_text
        rows = [row(1, 0, 1.5, '첫 줄\n\n<b>&'), row(2, 2, 3, 'A --> B')]
        self.assertEqual(export_text(rows, 'txt').decode('utf-8-sig'), '첫 줄\n\n<b>&\nA --> B\n')
        self.assertEqual(export_text([], 'txt'), '﻿'.encode('utf-8'))
        vtt = export_text(rows, 'vtt').decode('utf-8')
        self.assertTrue(vtt.startswith('WEBVTT\n\n1\n00:00:00.000 --> 00:00:01.500\n첫 줄\n \n&lt;b&gt;&amp;\n\n'))
        self.assertIn('A --&gt; B', vtt)
        srt = export_text(rows, 'srt').decode('utf-8')
        self.assertTrue(srt.startswith('1\n00:00:00,000 --> 00:00:01,500\n'))
        self.assertEqual(export_text([], 'srt'), b'')
        smi = export_text(rows, 'smi', 'cp949')
        self.assertIn(b'charset=CP949', smi)
        self.assertIn('첫 줄'.encode('cp949'), smi)
        self.assertIn(b'charset=UTF-8', export_text(rows, 'smi'))
        with self.assertRaises(DomainError):
            export_text([row(1, 0, 1, '\U0001F600')], 'smi', 'cp949')

    def test_preview_labels_every_format(self):
        """미리보기의 시각 표시: TXT 는 빈 표시, VTT 는 길이 0 을 1ms 로, SMI 는 SYNC 시작 쌍이다."""
        from backend.app.subtitle_exports import preview_labels
        rows = [row(1, 0.0004, 0.0004, 'a')]
        with self.assertRaises(DomainError):
            preview_labels(rows, 'ass')
        self.assertEqual(preview_labels(rows, 'txt'), [{'id': 'r1', 'label': ''}])
        self.assertEqual(preview_labels(rows, 'srt')[0]['label'], '00:00:00,000 --> 00:00:00,000')
        self.assertEqual(preview_labels(rows, 'vtt')[0]['label'], '00:00:00.000 --> 00:00:00.001')
        self.assertTrue(preview_labels(rows, 'smi')[0]['label'].startswith('SYNC Start="0" → SYNC Start="1"'))
        self.assertEqual(preview_labels([], 'vtt'), [])



# --------------------------------------------------------------------------
# subtitle_results
# --------------------------------------------------------------------------
class SubtitleResultTests(unittest.TestCase):
    """subtitle_results: 인식 결과 검증과 분할 함수 호출."""

    def test_validate_each_atomic_condition(self):
        """시각이 bool·문자열·None·NaN·무한대·음수·순서 역전·영상 길이 초과이거나 글이 비면 거절한다."""
        from backend.app.subtitle_results import validate_generated_segments as check
        ok = dict(start=0, end=1, text='a')
        check([], 0)
        check([ok, dict(start=0.9995, end=2, text='b')], 2)       # 1ms 허용 오차 안의 겹침
        check([dict(start=0, end=99, text='a')], 0)               # 영상 길이 0(모름)이면 끝 시각 상한을 보지 않는다
        bad = (dict(ok, start=True), dict(ok, end=False), dict(ok, start='0'), dict(ok, end=None),
               dict(ok, start=math.nan), dict(ok, end=math.inf), dict(ok, start=-0.1), dict(ok, start=1),
               dict(ok, end=3), dict(ok, text=None), dict(ok, text=' \n'))
        for item in bad:
            with self.subTest(item=item), self.assertRaises(DomainError):
                check([item], 2)
        with self.assertRaises(DomainError):
            check([dict(start=1, end=2, text='a'), dict(start=0.5, end=3, text='b')], 0)

    def test_prepare_passes_duration_or_none_and_maps_value_error(self):
        """영상 길이 0 은 None 으로 넘기고, 분할 함수의 ValueError 는 DomainError 로 바꾼다."""
        from backend.app.subtitle_results import prepare_generated_segments as prepare
        seen = []

        def segmenter(segments, seconds, mode, *, duration, report):
            seen.append(duration)
            return segments, 'word', None
        self.assertEqual(prepare([1], None, 'auto', duration=0, report={}, segmenter=segmenter), ([1], 'word', None))
        prepare([1], None, 'auto', duration=5, report={}, segmenter=segmenter)
        self.assertEqual(seen, [None, 5])

        def broken(*args, **kwargs):
            raise ValueError('x')
        with self.assertRaises(DomainError):
            prepare([], None, 'auto', duration=1, report={}, segmenter=broken)


# --------------------------------------------------------------------------
# segmentation (시간 창 분할)
# --------------------------------------------------------------------------
class SegmentationTests(unittest.TestCase):
    """segmentation: 시간 간격 분할의 입력 검증·분기·atom 만들기·창 묶기."""

    def test_validate_interval_each_condition(self):
        """간격은 None 이거나 1~60초 수여야 한다. bool·문자열·NaN·무한대·범위 밖은 ValueError."""
        from backend.app.segmentation import validate_interval
        for good in (None, 1, 60, 2.5):
            validate_interval(good)
        for bad in (True, '5', math.nan, math.inf, 0.99, 61):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_interval(bad)

    def test_validate_mode_defaults_and_mismatch(self):
        """간격이 없으면 auto, 있으면 time 이 기본이고, 간격과 맞지 않는 모드는 ValueError 다."""
        from backend.app.segmentation import validate_mode
        self.assertEqual(validate_mode(None), 'auto')
        self.assertEqual(validate_mode(5), 'time')
        for seconds, mode in ((None, 'bogus'), (None, 'time'), (5, 'auto')):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                validate_mode(seconds, mode)

    def test_segment_subtitles_dispatch(self):
        """간격이 있으면 시간 창, adaptive 는 adaptive_regroup, auto 는 readable_regroup 으로 보낸다."""
        from backend.app.segmentation import segment_subtitles
        self.assertEqual(segment_subtitles([{'start': 0, 'end': 1, 'text': '가'}], 5)[1:], ('estimated', None))
        for mode, target in (('adaptive', 'backend.app.adaptive_segmentation.adaptive_regroup'),
                             ('auto', 'backend.app.subtitle_reflow.readable_regroup')):
            with self.subTest(mode=mode), patch(target, return_value='r'):
                self.assertEqual(segment_subtitles([], None, mode), 'r')

    def test_atoms_word_path_and_each_fallback(self):
        """단어 시각이 글과 맞고 유효하면 word, 하나라도 어긋나면 글자 수 비례 추정(estimated)으로 바꾼다."""
        from backend.app.segmentation import _atoms
        words = [{'word': '가', 'start': -1, 'end': 0.5}, {'word': ' 나', 'start': 0.4, 'end': 9}]
        atoms, mode = _atoms({'start': 0, 'end': 2, 'text': ' 가 나 ', 'words': words})
        self.assertEqual(mode, 'word')
        self.assertEqual([(a['start'], a['end']) for a in atoms], [(0, 0.5), (0.5, 2)])
        base = {'start': 0, 'end': 2, 'text': '가 나다'}
        cases = {
            'mismatch': [{'word': '가', 'start': 0, 'end': 1}],
            'nan': [{'word': '가', 'start': math.nan, 'end': 1}, {'word': ' 나다', 'start': 1, 'end': 2}],
            'inf': [{'word': '가', 'start': 0, 'end': math.inf}, {'word': ' 나다', 'start': 1, 'end': 2}],
            'reversed': [{'word': '가', 'start': 1, 'end': 0.5}, {'word': ' 나다', 'start': 1, 'end': 2}],
            'after_end': [{'word': '가', 'start': 0, 'end': 1}, {'word': ' 나다', 'start': 3, 'end': 4}],
        }
        for name, ws in cases.items():
            with self.subTest(name=name):
                atoms, mode = _atoms(dict(base, words=ws))
                self.assertEqual(mode, 'estimated')
                self.assertEqual(''.join(a['text'] for a in atoms), '가 나다')
                self.assertEqual((atoms[0]['start'], atoms[-1]['end']), (0, 2))
        self.assertEqual(_atoms({'start': 0, 'end': 1, 'text': '   '}), ([], 'estimated'))
        atoms, _ = _atoms({'start': 2, 'end': 1, 'text': '가 나'})       # 길이가 음수면 0 으로 눌러 모두 시작 시각이 된다
        self.assertTrue(all(a['start'] == a['end'] == 2 for a in atoms))

    def test_regroup_windows_spacing_and_timing_labels(self):
        """창 단위로 원본 줄을 묶고 공백을 한 칸으로 맞춘다. 시각 출처에 따라 word·estimated·mixed 로 표시한다."""
        from backend.app.segmentation import regroup
        self.assertEqual(regroup([{'start': 0, 'end': 1, 'text': 'a'}], None)[1], 'original')
        self.assertEqual(regroup([], 5), ([], 'word'))
        segments = [
            {'start': 0, 'end': 1, 'text': '가 나', 'words': [{'word': '가', 'start': 0, 'end': 0.4}, {'word': ' 나', 'start': 0.5, 'end': 1}]},
            {'start': 1, 'end': 2, 'text': '다'},                      # 같은 창의 새 원본 줄: 사이에 공백을 넣는다
            {'start': 2.2, 'end': 3, 'text': ' 라'},                   # 앞 공백이 있으면 공백을 겹쳐 넣지 않는다
            {'start': 6, 'end': 7, 'text': '마'},                      # 5초 창을 넘어 새 자막이 된다
        ]
        result, timing = regroup(segments, 5)
        self.assertEqual(timing, 'mixed')
        self.assertEqual([(c['text'], c['source_indices']) for c in result], [('가 나 다 라', [0, 1, 2]), ('마', [3])])
        self.assertEqual(regroup(segments[:1], 5)[1], 'word')
        self.assertEqual(regroup(segments[1:2], 5)[1], 'estimated')
        # 공백뿐인 자막은 두 내보내기 지점(창이 바뀔 때·마지막) 모두에서 버린다.
        ws = [{'start': 0, 'end': 2, 'text': 'a ', 'words': [{'word': 'a', 'start': 0, 'end': 0.5}, {'word': ' ', 'start': 1.5, 'end': 1.6}]}]
        self.assertEqual([c['text'] for c in regroup(ws, 1)[0]], ['a'])
        trailing = [{'start': 0, 'end': 1, 'text': '가', 'words': [{'word': '가 ', 'start': 0, 'end': 1}]},
                    {'start': 1, 'end': 2, 'text': '나'}]
        self.assertEqual(regroup(trailing, 5)[0][0]['text'], '가 나')     # 앞 글이 공백으로 끝나면 공백을 더 넣지 않는다
        ws2 = ws + [{'start': 3, 'end': 4, 'text': 'b'}]
        self.assertEqual([c['text'] for c in regroup(ws2, 1)[0]], ['a', 'b'])

    def test_regroup_never_emits_zero_length_cue(self):
        """어떤 단어 시각에서도 길이 0 자막을 만들지 않고 글을 잃지 않는다(W1)."""
        # 회귀 W1: 시점뿐인(start=end) 단어나 1ms 이내로 겹친 단어가 새 창을 열면 길이 0 자막이 생겨
        # validate_generated_segments 가 거절하고 영상 생성 전체가 실패했다.
        from backend.app.segmentation import regroup
        from backend.app.subtitle_results import validate_generated_segments
        cases = [
            [{'start': 0, 'end': 2, 'text': '가 나', 'words': [
                {'word': '가', 'start': 0.2, 'end': 0.9}, {'word': ' 나', 'start': 1.5, 'end': 1.5}]}],
            [{'start': 0, 'end': 2, 'text': '가 나', 'words': [
                {'word': '가', 'start': 0.5, 'end': 0.5}, {'word': ' 나', 'start': 1.2, 'end': 1.8}]}],
            [{'start': 0, 'end': 2, 'text': '가', 'words': [{'word': '가', 'start': 1, 'end': 1}]}],
            [{'start': 0, 'end': 1.0005, 'text': '가'}, {'start': 1, 'end': 1.0004, 'text': '나'}],
        ]
        for segments in cases:
            with self.subTest(segments=segments):
                result, _ = regroup(segments, 1)
                validate_generated_segments(result, 0)
                self.assertEqual(' '.join(c['text'] for c in result).split(),
                                 ' '.join(s['text'] for s in segments).split())


# --------------------------------------------------------------------------
# segment_edits
# --------------------------------------------------------------------------
class EditDB(TempDB):
    """segment_edits 가 읽는 jobs·segments·revisions 표와 영상 'job'(자막 a·b, 리비전 1, 길이 10초)."""

    def setUp(self):
        super().setUp()
        with self.store.connection() as db:
            db.executescript('''
                CREATE TABLE jobs(id TEXT PRIMARY KEY, revision INT, state TEXT, duration REAL);
                CREATE TABLE segments(id TEXT PRIMARY KEY, job_id TEXT, sequence INT, start REAL, end REAL,
                                      original_text TEXT, saved_text TEXT);
                CREATE TABLE revisions(job_id TEXT, revision INT, content TEXT);
                INSERT INTO jobs VALUES ('job', 1, 'completed', 10);
                INSERT INTO segments VALUES ('a', 'job', 1, 0, 1, '가', '가'), ('b', 'job', 2, 1, 2, '나', '나');
            ''')

    def revise(self, rows, revision=1):
        """revisions 표에 저장본 하나를 넣는다."""
        with self.store.connection() as db:
            db.execute('INSERT INTO revisions VALUES (?,?,?)', ('job', revision, json.dumps(rows)))


class SegmentEditTests(EditDB):
    """segment_edits: 현재 자막 읽기와 구조 수정 정규화."""

    def current(self):
        """current_segments(db, 'job') 결과."""
        from backend.app.segment_edits import current_segments
        with self.store.connection() as db:
            return current_segments(db, 'job')

    def test_current_segments_three_sources(self):
        """구조 저장본(source_ids 가 있는 행)이 있으면 그것을, 아니면 segments 표를 현재 자막으로 쓴다."""
        self.assertEqual([r['id'] for r in self.current()], ['a', 'b'])          # 저장본 없음: segments 표
        self.revise([{'id': 'a', 'saved_text': 'x'}])                            # source_ids 없는 옛 저장본: segments 표
        self.assertEqual([r['id'] for r in self.current()], ['a', 'b'])
        self.revise([], 2)                                                       # 빈 저장본: segments 표
        self.assertEqual(len(self.current()), 2)
        self.revise([{'id': 'm', 'source_ids': ['a', 'b']}], 3)                  # 구조 저장본: 그 내용을 그대로 쓴다
        self.assertEqual(self.current(), [{'id': 'm', 'source_ids': ['a', 'b']}])

    def normalize(self, items, duration=10):
        """normalize_structure 를 영상 길이 duration 으로 부른다."""
        from backend.app.segment_edits import normalize_structure
        with self.store.connection() as db:
            return normalize_structure(db, {'id': 'job', 'duration': duration}, items)

    def item(self, sid, start, end, text='문장', sources=None):
        """구조 수정 행 한 개. sources 를 주지 않으면 자기 자신을 원본으로 가리킨다."""
        return dict(id=sid, start=start, end=end, text=text, source_ids=[sid] if sources is None else sources)

    def test_normalize_valid_merge_draft_and_crlf(self):
        """줄바꿈을 LF 로 맞추고 순서 번호를 매기며, 원본 글은 source_ids 의 원본을 공백으로 이어 만든다."""
        draft = 'draft:' + 'a' * 32
        rows = self.normalize([self.item('a', 0, 1, '줄\r\n둘'), self.item(draft, 1, 2, '합', ['b'])])
        self.assertEqual([(r['id'], r['sequence'], r['saved_text'], r['original_text']) for r in rows],
                         [('a', 1, '줄\n둘', '가'), (draft, 2, '합', '나')])
        merged = self.normalize([self.item('a', 0, 2, sources=['a', 'b'])], duration=0)
        self.assertEqual(merged[0]['original_text'], '가 나')
        # 앞 구간의 끝과 허용 오차(1µs) 안에서 겹치는 구간은 받아들인다
        self.assertEqual(len(self.normalize([self.item('a', 0, 1), self.item('b', 0.9999995, 1)])), 2)

    def test_normalize_each_rejection(self):
        """빈 목록·중복·모르는 ID·draft ID 형식·시각 형식·음수·길이 0·영상 길이 초과·겹침·순서·원본 중복·빈 글을
        모두 거절한다. 겹침 오류 문구에는 자막 번호·시각·겹친 초를 담는다."""
        draft = 'draft:' + 'b' * 32
        cases = {
            'empty': [],
            'duplicate id': [self.item('a', 0, 1), self.item('a', 1, 2)],
            'unknown id': [self.item('zz', 0, 1)],
            'bad draft': [self.item('draft:XYZ', 0, 1, sources=['a'])],
            'bool time': [self.item('a', True, 2)],
            'string time': [self.item('a', '0', 1)],
            'nan time': [self.item('a', 0, math.nan)],
            'negative': [self.item('a', -1, 1)],
            'zero length': [self.item('a', 1, 1)],
            'past duration': [self.item('a', 0, 10.1)],
            'overlap': [self.item('a', 0, 2), self.item('b', 1.5, 3)],
            'order': [self.item('a', 5, 6), self.item('b', 1, 2)],
            'dup source': [self.item(draft, 0, 1, sources=['a', 'a'])],
            'unknown source': [self.item(draft, 0, 1, sources=['zz'])],
            'blank text': [self.item('a', 0, 1, ' ')],
        }
        for name, items in cases.items():
            with self.subTest(name=name), self.assertRaises(DomainError) as caught:
                self.normalize(items)
            if name == 'overlap':
                self.assertIn('001번 자막 (00:00:00.000 ~ 00:00:02.000)', str(caught.exception))
                self.assertIn('0.500초 겹쳐', str(caught.exception))
        # 모듈 전역 len 을 덮어 목록 길이를 100,001 로 보이게 해 MAX_SEGMENTS(100,000) 초과 분기를 연다.
        with patch('backend.app.segment_edits.len', create=True, side_effect=lambda v: 100001 if isinstance(v, list) else len(v)):
            with self.assertRaises(DomainError):
                self.normalize([self.item('a', 0, 1)])
        # 1µs 허용 오차 안의 겹침은 받아들인다
        self.assertEqual(len(self.normalize([self.item('a', 0, 1.0000005), self.item('b', 1, 2)])), 2)


# --------------------------------------------------------------------------
# sentence_segmentation
# --------------------------------------------------------------------------
def worded(words, start=None, end=None):
    """(낱말, 시작, 끝) 목록으로 단어 시각이 있는 원본 구간을 만든다. 글은 낱말을 이어 앞뒤 공백을 뗀 것이다."""
    return dict(start=words[0][1] if start is None else start, end=words[-1][2] if end is None else end,
                text=''.join(w for w, _, _ in words).strip(),
                words=[dict(word=w, start=a, end=b) for w, a, b in words])


class SentenceUnitTests(unittest.TestCase):
    """sentence_segmentation: 시각 단위 만들기와 보호할 낱말 쌍."""

    def test_invalid_segment_each_condition(self):
        """글 없음·빈 글·NaN·무한대·음수·길이 0·앞 구간과 겹침은 ValueError 다."""
        from backend.app.sentence_segmentation import timed_units
        base = dict(start=1, end=2, text='가')
        for bad in (dict(base, text=None), dict(base, text=' '), dict(base, start=math.nan),
                    dict(base, end=math.inf), dict(base, start=-1), dict(base, end=1)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                timed_units([bad])
        with self.assertRaises(ValueError):
            timed_units([dict(base, start=0, end=3), dict(base)])          # 앞 구간 끝보다 먼저 시작한다

    def test_word_units_continuation_whitespace_and_fallbacks(self):
        """공백 없이 이어진 단어는 한 단위로 합치고, 단어 시각이 어긋나면 그 구간은 segment 단위로 바꾼다."""
        from backend.app.sentence_segmentation import timed_units
        seg = worded([(' ', 0, 0.1), (' 하', 0.1, 0.3), ('늘', 0.3, 0.5), (' ', 0.5, 0.6), (' 파랗다', 0.6, 1.0)], start=0)
        text, units, modes = timed_units([seg, dict(start=1.0, end=2, text='  둘째  ')])
        self.assertEqual(text, '하늘  파랗다 둘째')
        self.assertEqual([text[u['lo']:u['hi']] for u in units], ['하늘', ' 파랗다', '둘째'])
        self.assertEqual([(u['start'], u['end'], u['source']) for u in units], [(0.1, 0.5, 0), (0.6, 1.0, 0), (1.0, 2, 1)])
        self.assertEqual(modes, {'word', 'segment'})
        good = [('가', 0, 0.5), (' 나', 0.5, 1)]
        for name, words in {
            'mismatch': [('가', 0, 0.5)],
            'nan': [('가', math.nan, 0.5), (' 나', 0.5, 1)],
            'before start': [('가', -0.1, 0.5), (' 나', 0.5, 1)],
            'point': [('가', 0.2, 0.2), (' 나', 0.5, 1)],
            'after end': [('가', 0, 0.5), (' 나', 0.5, 1.5)],
            'inf end': [('가', 0, math.inf), (' 나', 0.5, 1)],
            'backwards': [('가', 0, 0.6), (' 나', 0.5, 1)],
        }.items():
            with self.subTest(name=name):
                seg = dict(start=0, end=1, text='가 나', words=[dict(word=w, start=a, end=b) for w, a, b in words])
                self.assertEqual(timed_units([seg])[2], {'segment'})
        self.assertEqual(timed_units([worded(good)])[2], {'word'})

    def test_protected_each_condition(self):
        """쉼표 나열·서수·숫자와 단위(시·분·년·월)처럼 떼면 어색한 쌍만 보호한다."""
        from backend.app.sentence_segmentation import is_protected_pair
        cases = [(('하나,', ' 둘'), True), (('하나', '사과'), False), (('사과', '둘'), False),
                 (('첫 번째,', '사과'), True), (('열 번째~', '사과'), True), (('열', '번째'), True),
                 (('3', '시'), True), (('3시', '30분'), True), (('2024년', '5월'), True),
                 (('3', '사과'), False), (('사과', '3시'), False)]
        for (a, b), expected in cases:
            with self.subTest(a=a, b=b):
                self.assertEqual(is_protected_pair(a, b), expected)


# --------------------------------------------------------------------------
# adaptive_segmentation (공통 덮기 계약)
# --------------------------------------------------------------------------
def cue(start, end, text, spans=None):
    """분할 결과 자막 한 개. spans 는 (원본 번호, 시작 글자, 끝 글자) 목록이다."""
    value = dict(start=start, end=end, text=text)
    if spans is not None:
        value['source_spans'] = [dict(source_index=i, char_start=a, char_end=b) for i, a, b in spans]
    return value


class AdaptiveContractTests(unittest.TestCase):
    """adaptive_segmentation 의 공통 계약: 원본 해시·지표·시간표 검증·후보 검증·언어 분석 위임."""

    def test_digest_and_metrics(self):
        """source_digest 는 키 순서와 무관하다. metrics 는 초당 글자 수·줄 수 추정·명시 줄 수를 준다."""
        from backend.app.adaptive_segmentation import metrics, source_digest
        self.assertEqual(source_digest([{'b': 1, 'a': '가'}]), source_digest([{'a': '가', 'b': 1}]))
        m = metrics(cue(0, 2, 'a\nbc'))
        self.assertEqual((m['cps'], m['line_proxy'], m['explicit_lines']), (2.0, 1, 2))
        self.assertEqual(metrics(cue(1, 1, 'a'))['cps'], math.inf)
        self.assertEqual(metrics(cue(0, 1, 'x' * 25))['line_proxy'], 2)

    def test_validate_timeline_each_condition(self):
        """영상 길이가 NaN·0·음수이거나, 글이 문자열 아님·빈 글·잘못된 시각·영상 길이 초과·겹침이면 ValueError."""
        from backend.app.adaptive_segmentation import validate_timeline
        validate_timeline([cue(0, 1, 'a'), cue(0.9999995, 2, 'b')], 2.0000005)
        validate_timeline([])
        for duration in (math.nan, 0, -1):
            with self.subTest(duration=duration), self.assertRaises(ValueError):
                validate_timeline([], duration)
        for bad in (cue(0, 1, 5), cue(0, 1, ' '), cue(math.nan, 1, 'a'), cue(0, math.inf, 'a'),
                    cue(1, 1, 'a'), cue(0, 3, 'a')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_timeline([bad], 2)
        with self.assertRaises(ValueError):
            validate_timeline([cue(0, 1, 'a'), cue(0.5, 2, 'b')])

    def test_validate_candidate_each_rejection(self):
        """후보 자막의 source_spans 가 원본 범위·순서·연속성·글 일치·전체 덮기·바깥 시각을 어기면 ValueError."""
        from backend.app.adaptive_segmentation import validate_candidate
        sources = [cue(0, 1, '가나'), cue(1, 2, '다')]
        ok = [cue(0, 0.5, '가', [(0, 0, 1)]), cue(0.5, 2, '나 다', [(0, 1, 2), (1, 0, 1)])]
        validate_candidate(sources, [0, 1], ok)
        cases = {
            'index outside': [cue(0, 2, '가나', [(5, 0, 2)])],
            'negative start': [cue(0, 2, '가나', [(0, -1, 2)])],
            'empty span': [cue(0, 2, '가나', [(0, 1, 1)])],
            'past end': [cue(0, 2, '가나', [(0, 0, 3)])],
            'text mismatch': [cue(0, 1, '가 나', [(0, 0, 2)]), cue(1, 2, '다', [(1, 0, 1)])],
            'order': [cue(0, 1, '다', [(1, 0, 1)]), cue(1, 2, '가나', [(0, 0, 2)])],
            'gap': [cue(0, 1, '나', [(0, 1, 2)]), cue(1, 2, '다', [(1, 0, 1)])],
            'incomplete': [cue(0, 1, '가', [(0, 0, 1)]), cue(1, 2, '다', [(1, 0, 1)])],
            'outer start': [cue(0.1, 1, '가나', [(0, 0, 2)]), cue(1, 2, '다', [(1, 0, 1)])],
            'outer end': [cue(0, 1, '가나', [(0, 0, 2)]), cue(1, 1.5, '다', [(1, 0, 1)])],
        }
        for name, cues in cases.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate_candidate(sources, [0, 1], cues)

    def test_language_dialogue_and_delegate(self):
        """_language 는 문장 끝 위치와 토큰을 주고, 분석기를 주지 않으면 language.kiwi_analyzer 를 쓴다.
        대화 표시(-·—·[소리])를 알아보고, adaptive_regroup 은 readable_regroup(mode='adaptive')에 맡긴다."""
        from backend.app import adaptive_segmentation as ad
        ends, tokens = ad._language('가. 나', FakeKiwi())
        self.assertEqual(ends, {2, 4})
        self.assertEqual([t.form for t in tokens], ['가', '.', '나'])
        self.assertEqual(ad._language('가', FakeKiwi(tokens=False))[1], [])
        with patch.object(ad.language, 'kiwi_analyzer', return_value=FakeKiwi()) as default:
            ad._language('가')
        default.assert_called_once()
        for text, expected in (('- 네', True), ('가\n — 나', True), ('[웃음] 가', True), ('가-나', False),
                               ('[' + 'x' * 31 + ']', False), ('가', False)):
            with self.subTest(text=text):
                self.assertEqual(ad._dialogue_marker(text), expected)
        with patch('backend.app.subtitle_reflow.readable_regroup', return_value='r') as target:
            self.assertEqual(ad.adaptive_regroup([1], 5, {}, analyzer='k'), 'r')
        target.assert_called_once_with([1], 5, {}, mode='adaptive', analyzer='k')


# --------------------------------------------------------------------------
# subtitle_reflow
# --------------------------------------------------------------------------
def src(start, end, text, **extra):
    """원본 자막 한 줄(추가 키로 words·speaker_id 등을 붙인다)."""
    return dict(start=start, end=end, text=text, **extra)


def long_timed_source():
    # 나눠야 하는 긴 원문: 글, 낱말마다 0.6초씩 준 시각 목록, 끝 시각
    text = '오늘은 새로운 교육의 기본 내용과 필요한 절차를 차근차근 설명하고 함께 확인해 보겠습니다 그리고 다음 시간에는 실습을 진행합니다'
    words, moment = [], 0.0
    for index, part in enumerate(text.split(' ')):
        words.append(dict(word=('' if index == 0 else ' ') + part, start=round(moment, 2), end=round(moment + 0.6, 2)))
        moment += 0.6
    return text, words, round(moment, 2)


def whole_atoms(sources):
    # 원본 한 줄을 통째로 atom 하나로 본다
    return [dict(start=s['start'], end=s['end'], text=s['text'], source=i, lo=0, hi=len(s['text']))
            for i, s in enumerate(sources)]


class ReflowHelperTests(unittest.TestCase):
    """subtitle_reflow 의 보조 함수: 품질 지표·경계 판정·숫자 세기·조각 판정·atom·경계 비용."""

    def test_quality_counts_and_empty(self):
        """quality 가 짧음·두 낱말 이하·8초 초과·48자 초과·빠른 읽기 수를 세고, 빈 목록은 peak_cps 0 이다."""
        from backend.app.subtitle_reflow import quality
        q = quality([src(0, 0.5, '네'), src(1, 10, 'x' * 49), src(10, 10.5, '가나다라마바사아자차카')])
        self.assertEqual((q['count'], q['short_under_1s'], q['at_most_two_words'], q['long_over_8s'],
                          q['long_over_48chars'], q['high_reading_speed']), (3, 2, 3, 1, 1, 1))
        self.assertEqual(quality([])['peak_cps'], 0)

    def test_speaker_and_hard_boundary_each_condition(self):
        """화자가 한쪽만 있거나 다르면 화자 경계다. 긴 쉼·화자·대화 표시·짧은 응답은 강제 경계다."""
        from backend.app.subtitle_reflow import _hard_boundary, _speaker_boundary
        self.assertFalse(_speaker_boundary({}, {}))
        self.assertTrue(_speaker_boundary({'speaker_id': 'A'}, {}))
        self.assertTrue(_speaker_boundary({}, {'speaker_id': 'B'}))
        self.assertFalse(_speaker_boundary({'speaker_id': 'A'}, {'speaker_id': 'A'}))
        base = (src(0, 1, '가'), src(1, 2, '나'))
        self.assertFalse(_hard_boundary(*base))
        for name, (left, right) in {
            'pause': (base[0], src(2.2, 3, '나')),
            'speaker': (dict(base[0], speaker_id='A'), base[1]),
            'dialogue left': (src(0, 1, '- 가'), base[1]),
            'dialogue right': (base[0], src(1, 2, '[음악] 나')),
            'response left': (src(0, 1, ' 네. '), base[1]),
            'response right': (base[0], src(1, 2, '감사합니다!')),
        }.items():
            with self.subTest(name=name):
                self.assertTrue(_hard_boundary(left, right))

    def test_countdown_runs(self):
        """세 줄 이상 이어진 숫자 세기(하나·둘·셋, 3·2·1)를 찾고, 쉼·화자 변경·다른 낱말이 끊는다."""
        from backend.app.subtitle_reflow import _countdown_indices
        def run(texts, gaps=None, speakers=None):
            """0.5초 길이 줄을 이어 만들고(gaps 의 줄 앞에 쉼, speakers 로 화자) 숫자 세기 번호를 돌려준다."""
            out, t = [], 0
            for k, text in enumerate(texts):
                t += (gaps or {}).get(k, 0)
                item = src(t, t + 0.5, text)
                if speakers:
                    item['speaker_id'] = speakers[k]
                out.append(item)
                t += 0.5
            return _countdown_indices(out)
        self.assertEqual(run(['하나', '둘', '셋 시작']), {0, 1, 2})               # 목록 끝에서 끝나는 연속
        self.assertEqual(run(['3', '2', '1!', '좋아요']), {0, 1, 2})              # 맞지 않는 줄에서 닫히는 연속
        self.assertEqual(run(['하나', '둘', '사과']), set())                      # 연속이 두 줄뿐이라 짧다
        self.assertEqual(run(['하나', '둘', '셋'], gaps={2: 2}), set())           # 쉼이 연속을 끊는다
        self.assertEqual(run(['하나', '둘', '셋', '넷'], speakers='AABB'), set())
        self.assertEqual(run(['하나 사과', '둘', '셋']), set())                    # 두 번째 낱말이 시작·출발·끝이 아니다
        self.assertEqual(_countdown_indices([src(0, 1, ' ')]), set())             # 낱말이 없다

    def test_fragmented_indices_conditions(self):
        """짧고 작은 줄이 네 개 이상 쉼 없이 이어지면 조각이다. 숫자 세기·쉼·느린 줄·긴 줄은 아니다."""
        from backend.app.subtitle_reflow import fragmented_indices
        frag = [src(i * 0.5, i * 0.5 + 0.5, w) for i, w in enumerate(['오늘은', '새로운', '내용을', '배웁니다'])]
        self.assertEqual(fragmented_indices(frag), {0, 1, 2, 3})
        self.assertEqual(fragmented_indices(frag[:3]), set())                     # 네 줄 미만
        count = [src(i * 0.5, i * 0.5 + 0.5, w) for i, w in enumerate(['하나', '둘', '셋', '넷'])]
        self.assertEqual(fragmented_indices(count), set())                        # 숫자 세기는 조각으로 보지 않는다
        gap = [dict(s) for s in frag]
        gap[2] = src(1.8, 2.3, '내용을')
        gap[3] = src(2.3, 2.8, '배웁니다')
        self.assertEqual(fragmented_indices(gap), set())                          # 중간에 쉼이 있다
        slow = [src(i * 2, i * 2 + 2, w) for i, w in enumerate(['오늘은', '새로운', '내용을', '배웁니다'])]
        self.assertEqual(fragmented_indices(slow), set())                         # 길이 중앙값이 1.8초 이상
        long = [src(i * 0.5, i * 0.5 + 0.5, '아주 긴 문장 하나') for i in range(4)]
        self.assertEqual(fragmented_indices(long), set())                         # 줄마다 낱말이 많아 작은 조각이 아니다

    def test_atoms_point_words_and_fallbacks(self):
        """단어 시각으로 atom 을 만들고, 시각이 하나라도 믿을 수 없으면 원본 한 줄을 atom 하나로 쓴다."""
        from backend.app.subtitle_reflow import _atoms
        def w(word, a, b):
            return dict(word=word, start=a, end=b)
        # 맨 앞 시점 단어는 보류했다가 다음 단어 앞에 붙이고, 길이 있는 단어 바로 뒤의 시점 단어는 그 단어에 합친다.
        # 멀리 떨어진 시점 단어가 끝까지 보류로 남으면 단어 시각을 버리고 원본 한 줄을 통째로 쓴다(아래 경우들).
        source = src(0, 3, '가나 다라 마', words=[w('가', 0.1, 0.1), w('나', 0.1, 0.5), w(' 다', 0.6, 1.0),
                                                  w('라', 1.0, 1.0), w(' 마', 1.1, 2.0)])
        atoms = _atoms(source, 7)
        self.assertEqual([a['text'] for a in atoms], ['가나', ' 다라', ' 마'])
        self.assertEqual((atoms[0]['start'], atoms[-1]['end'], atoms[0]['source']), (0, 3, 7))
        self.assertEqual([(a['lo'], a['hi']) for a in atoms], [(0, 2), (2, 5), (5, 7)])
        whole = [dict(start=0, end=3, text='가 나', source=0, lo=0, hi=3)]
        for name, words in {
            'nan': [w('가', math.nan, 1), w(' 나', 1, 2)],
            'inf': [w('가', 0, math.inf), w(' 나', 1, 2)],
            'before start': [w('가', -1, 1), w(' 나', 1, 2)],
            'after end': [w('가', 0, 1), w(' 나', 1, 4)],
            'reversed': [w('가', 1, 0.5), w(' 나', 1, 2)],
            'backwards': [w('가', 0, 1.5), w(' 나', 1, 2)],
            'trailing point': [w('가', 0, 1), w(' 나', 2.5, 2.5)],          # 긴 쉼 뒤의 시점 단어가 끝까지 보류로 남는다
            'two points': [w('가', 0, 1), w(' 나', 2.5, 2.5), w('', 2.5, 2.5)],    # 보류 뒤에 또 보류
            'no words': [],
        }.items():
            with self.subTest(name=name):
                self.assertEqual(_atoms(src(0, 3, '가 나', words=words), 0), whole)
        padded = src(0, 2, ' 가 나', words=[w(' 가', 0, 1), w(' 나', 1, 2)])
        self.assertEqual(len(_atoms(padded, 0)), 1)                                # 글 앞에 공백이 있으면 통째로 한 덩어리다

    def test_cue_span_merge_and_split(self):
        """_cue 는 atom 들을 한 자막으로 합치고, 이어진 같은 원본 범위는 span 하나로 묶는다."""
        from backend.app.subtitle_reflow import _cue
        sources = [src(0, 1, '가나'), src(1, 2, '다')]
        atoms = [dict(start=0, end=0.5, source=0, lo=0, hi=1), dict(start=0.5, end=1, source=0, lo=1, hi=2),
                 dict(start=1, end=2, source=1, lo=0, hi=1)]
        value = _cue(atoms, sources)
        self.assertEqual((value['text'], value['start'], value['end']), ('가나 다', 0, 2))
        self.assertEqual(len(value['source_spans']), 2)
        gap = _cue([atoms[0], dict(atoms[0], lo=2, hi=3, start=0.6)], [src(0, 1, '가 나')])
        self.assertEqual((len(gap['source_spans']), gap['text']), (2, '가 나'))                             # 같은 원본이지만 이어지지 않아 span 이 둘이다

    def boundaries(self, atoms, kiwi):
        """_boundaries(atoms, kiwi) 결과."""
        from backend.app.subtitle_reflow import _boundaries
        return _boundaries(atoms, kiwi)

    def test_boundaries_cost_terms_and_protection(self):
        """경계 비용의 항(종결·연결 어미·의존 명사·쉼)과 보호 조건(관형사·부사·보조 부정), 강제 경계를 하나씩 연다."""
        def atoms(*parts):
            return [dict(text=t, start=a, end=b, source=s) for t, a, b, s in parts]
        b = self.boundaries(atoms(('먹었다.', 0, 1, 0), ('다음', 1.4, 2, 1)), FakeKiwi({'먹었다': 'EF'}))[0]
        self.assertEqual((b['cost'], b['terminal'], b['protected'], b['hard']), (-8.0, True, False, False))
        b = self.boundaries(atoms(('먹고', 0, 1, 0), (' 것', 1.2, 2, 0)), FakeKiwi({'먹고': 'EC'}))[0]
        self.assertEqual(b['cost'], -2.0 + 4 - .5)                                # 연결 어미(EC), 오른쪽이 의존 명사, 짧은 쉼
        b = self.boundaries(atoms(('새', 0, 1, 0), (' 책', 1, 2, 0)), FakeKiwi({'새': 'MM'}))[0]
        self.assertEqual((b['cost'], b['protected']), (4.0, True))               # 관형사(MM) 뒤는 보호한다
        b = self.boundaries(atoms(('바로', 0, 1, 0), (' 책', 1, 2, 0)), FakeKiwi())[0]
        self.assertTrue(b['protected'])
        b = self.boundaries(atoms(('하지', 0, 1, 0), (' 않습니다', 1, 2, 0)), FakeKiwi())[0]
        self.assertTrue(b['protected'])                                           # 보조 부정(하지 않습니다)은 보호한다
        b = self.boundaries(atoms(('사과', 0, 1, 0), (' 배', 1, 2, 0)), FakeKiwi(ends=[2]))[0]
        self.assertEqual(b['cost'], 0.0)                                          # Kiwi 문장 끝이지만 종결은 아니다
        b = self.boundaries(atoms(('하지', 0, 1, 0), (' 사과', 1, 2, 0)), FakeKiwi())[0]
        self.assertFalse(b['protected'])
        b = self.boundaries(atoms(('하나', 0, 1, 0), (' 둘', 3, 4, 0)), FakeKiwi())[0]
        self.assertEqual((b['protected'], b['hard']), (False, True))             # 긴 쉼(hard)이 보호보다 앞선다
        b = self.boundaries(atoms(('...', 0, 1, 0), (' 책', 1, 2, 0)), FakeKiwi())[0]
        self.assertEqual(b['cost'], -6.0)                                         # 문장부호뿐: 태그는 '' 이고 글로 종결을 판정한다
        b = self.boundaries(atoms(('끝!', 0, 1, 0), (' 책', 1, 2, 0)), FakeKiwi(ends=[]))[0]
        self.assertEqual(b['cost'], -5.0)                                         # 종결 부호지만 Kiwi 문장 끝은 아니다


class ReflowPartitionTests(unittest.TestCase):
    """subtitle_reflow._partition: atom 열을 비용이 가장 작게 나누는 동적 계획."""

    def partition(self, atoms, sources, kiwi=None, limit=18):
        """_partition 을 읽기 속도 한도 limit(초당 글자)로 부른다."""
        from backend.app.subtitle_reflow import _partition
        return _partition(atoms, sources, kiwi or FakeKiwi(), limit)

    def atoms_for(self, source, index=0):
        """원본 한 줄의 _atoms 결과."""
        from backend.app.subtitle_reflow import _atoms
        return _atoms(source, index)

    def test_single_atom_and_word_split(self):
        """atom 하나면 그대로, 긴 원본은 48자·8초 한도 안의 여러 자막으로 나눈다."""
        sources = [src(0, 1, '가')]
        self.assertEqual(self.partition(self.atoms_for(sources[0]), sources)[0]['text'], '가')
        text, ws, end = long_timed_source()
        source = src(0, end, text, words=ws)
        cues = self.partition(self.atoms_for(source), [source], FakeKiwi({'보겠습니다': 'EF', '설명하고': 'EC'}))
        self.assertGreater(len(cues), 1)
        self.assertEqual(''.join(c['text'] for c in cues), text)          # 원문을 그대로 잘라 구분 공백까지 보존한다
        self.assertTrue(all(len(c['text']) <= 48 and c['end'] - c['start'] <= 8.001 for c in cues))

    def test_hard_and_reading_limits(self):
        """강제 경계는 합치지 않고, 모든 분할이 읽기 속도 한도를 넘으면 ValueError 다."""
        # 긴 쉼(hard)으로 떨어진 두 atom 은 합치지 않는다.
        sources = [src(0, 1.5, '가나다라마바'), src(3, 4.5, '사아자차카타')]
        atoms = whole_atoms(sources)
        self.assertEqual(len(self.partition(atoms, sources)), 2)
        # 어떻게 나눠도 읽기 속도 한도를 넘으면 경로가 없어 ValueError 다.
        fast = [src(0, 0.1, '가나다라마바사'), src(0.1, 0.2, '아자차카타파하')]
        atoms = whole_atoms(fast)
        with self.assertRaises(ValueError):
            self.partition(atoms, fast, limit=18)

    def test_protected_boundaries_and_oversized_atoms(self):
        """보호 경계는 합치게 하고, 한도를 넘는 단일 atom·보호로 묶인 구간도 결과로 허용한다."""
        # 보호 경계(숫자 세기)는 합치게 하고, 한도를 넘는 atom 하나짜리 구간도 벌점(+20)을 받고 허용한다.
        sources = [src(0, 0.8, '하나'), src(0.8, 1.6, '둘'), src(1.6, 10.6, 'x' * 50)]
        atoms = whole_atoms(sources)
        cues = self.partition(atoms, sources, limit=100)
        self.assertEqual([c['text'] for c in cues], ['하나 둘', 'x' * 50])
        # 안쪽 경계가 모두 보호이면 합친 구간이 한도를 넘어도 이어 붙인다.
        long = [src(0, 5, '하나'), src(5, 10, '둘')]
        atoms = whole_atoms(long)
        self.assertEqual([c['text'] for c in self.partition(atoms, long)], ['하나 둘'])

    def test_duration_penalty_bands(self):
        """길이 벌점 구간마다 짧은 두 줄을 한 자막으로 합친다."""
        # 0.5·1.5·3초 구간으로 길이 항의 1초 미만·2초 미만·2초 이상 구간을 하나씩 지난다.
        for length in (0.5, 1.5, 3.0):
            sources = [src(0, length, '가나'), src(length, 2 * length, '다라')]
            atoms = whole_atoms(sources)
            with self.subTest(length=length):
                self.assertEqual(' '.join(c['text'] for c in self.partition(atoms, sources, limit=100)), '가나 다라')


class ReadableRegroupTests(unittest.TestCase):
    """subtitle_reflow.readable_regroup: 대상 선택·후보 검증·품질 회귀 방지·보고서(report)."""

    def regroup(self, sources, duration=None, report=None, mode='adaptive', kiwi=None):
        """readable_regroup 을 FakeKiwi 로 부른다. 기본 mode 는 adaptive 다."""
        from backend.app.subtitle_reflow import readable_regroup
        return readable_regroup(sources, duration, report, mode=mode, analyzer=kiwi or FakeKiwi())

    def test_empty_and_unchanged(self):
        """빈 입력은 adaptive-original·unchanged, 고칠 것이 없으면 원본과 같은 값의 새 dict 를 돌려준다."""
        report = {}
        self.assertEqual(self.regroup([], report=report), ([], 'adaptive-original', None))
        self.assertEqual((report['status'], report['source_count']), ('unchanged', 0))
        same = [src(0, 3, '오늘 교육 내용을 함께 확인합니다.'), src(3, 6, '실제 사례를 보며 설명합니다.')]
        out, timing, note = self.regroup(same, 10, mode='auto')
        self.assertEqual((out, timing, note), (same, 'original', None))
        self.assertIsNot(out[0], same[0])

    def test_fragment_merge_reports_merge(self):
        """조각난 짧은 줄은 합치고 auto-reflow·adjusted·merge 결정과 재구성 안내를 남긴다."""
        words = ['오늘은', '새로운', '교육의', '기본', '내용과', '필요한']
        sources = [src(i * .65, (i + 1) * .65, t) for i, t in enumerate(words)]
        report = {}
        out, timing, note = self.regroup(sources, 20, report, mode='auto')
        self.assertLess(len(out), len(sources))
        self.assertEqual((timing, report['status']), ('auto-reflow', 'adjusted'))
        self.assertEqual(report['decisions'][0]['action'], 'merge')
        self.assertIn('재구성', note)
        self.assertIsNone(self.regroup(sources, 20, None, mode='auto')[2] and None)  # report=None 이어도 예외 없이 돈다

    def test_long_cue_split_and_unsafe_kept(self):
        """단어 시각이 있는 긴 자막은 나누고(split), 없으면 그대로 두고 needs_review 로 확인을 요청한다."""
        text, ws, end = long_timed_source()
        timed = src(0, end, text, words=ws)
        report = {}
        out, timing, note = self.regroup([timed], 20, report)
        self.assertEqual((timing, report['decisions'][0]['action']), ('adaptive-reflow', 'split'))
        self.assertEqual(''.join(c['text'] for c in out), text)
        # 단어 시각이 없으면 긴 자막을 안전하게 나눌 수 없어 그대로 두고 확인을 요청한다.
        report = {}
        out, timing, note = self.regroup([src(0, 12, text)], 20, report)
        self.assertEqual((out[0]['text'], timing, report['status']), (text, 'adaptive-original', 'needs_review'))
        self.assertEqual(report['decisions'][0]['reason'], 'reliable_word_times_or_safe_boundary_unavailable')
        self.assertIn('확인해주세요', note)

    def test_candidate_failure_codes(self):
        """_partition 의 ValueError 문구별로 오류 코드를 정하고 원본을 지킨다. 오류 프레임에는 경로를 넣지 않는다."""
        from backend.app import subtitle_reflow as rf
        sources = [src(0, 9, 'x' * 10)]
        for message, code in (('Reading speed would worsen', 'READING_SPEED_REGRESSION'),
                              ('Long subtitle limits would worsen', 'READABLE_LIMIT_REGRESSION'),
                              ('other', 'CANDIDATE_REJECTED')):
            report = {}
            with self.subTest(code=code), patch.object(rf, '_partition', side_effect=ValueError(message)):
                out, _, _ = self.regroup(sources, report=report)
            self.assertEqual(out, sources)
            error = report['decisions'][0]['error']
            self.assertEqual((error['code'], report['decisions'][0]['reason']), (code, 'kept_ValueError'))
            self.assertTrue(all('/' not in f['file'] and '\\' not in f['file'] for f in error['frames']))

    def test_quality_regression_guards(self):
        """후보가 읽기 속도를 나쁘게 하면 READING_SPEED_REGRESSION 으로 거절한다."""
        from backend.app import subtitle_reflow as rf
        base = [src(0, 9, '가나다라마바 사아자차')]
        candidate = [cue(0, 0.1, '가나다라마바', [(0, 0, 6)]), cue(0.1, 9, '사아자차', [(0, 7, 11)])]
        report = {}
        with patch.object(rf, '_partition', return_value=candidate), patch.object(rf, 'validate_candidate'):
            self.regroup(base, report=report)
        self.assertEqual(report['decisions'][0]['error']['code'], 'READING_SPEED_REGRESSION')

    def test_limit_regression_each_condition(self):
        """8초 초과·48자 초과 수 증가, 더 긴 구간, 더 많은 글자 중 하나라도 있으면 READABLE_LIMIT_REGRESSION 이다."""
        from backend.app import subtitle_reflow as rf
        real = rf.quality
        def whole(n):
            """원본 0번의 처음 n 글자를 덮는 span 하나."""
            return [dict(source_index=0, char_start=0, char_end=n)]
        cases = {
            # 이름: (원본, 후보, 후보에만 덮어쓸 quality 값)
            'more long-8s': ([src(0, 9, '가나다라')], [dict(start=0, end=9, text='가나다라', source_spans=whole(4))],
                             dict(long_over_8s=2)),
            'more long-chars': ([src(0, 9, '가나다라')], [dict(start=0, end=9, text='가나다라', source_spans=whole(4))],
                                dict(long_over_48chars=1)),
            'longer duration': ([src(0, 9, '가나다라')], [dict(start=0, end=9.5, text='가나다라', source_spans=whole(4))], {}),
            'more characters': ([src(0, 4, '가' * 50)], [dict(start=0, end=4, text='가' * 51, source_spans=whole(50))], {}),
        }
        for name, (original, candidate, overrides) in cases.items():
            def fake_quality(cues, candidate=candidate, overrides=overrides):
                value = real(cues)
                if cues is candidate:
                    value.update(overrides)
                return value
            report = {}
            with self.subTest(name=name), patch.object(rf, '_partition', return_value=candidate), \
                    patch.object(rf, 'validate_candidate'), patch.object(rf, 'validate_timeline'), \
                    patch.object(rf, 'quality', side_effect=fake_quality):
                out, _, _ = self.regroup(original, report=report)
                self.assertEqual(report['decisions'][0]['error']['code'], 'READABLE_LIMIT_REGRESSION')
                self.assertEqual(out, original)

    def test_reflow_action_and_neighbor_selection(self):
        """두 줄에 걸친 후보는 reflow 결정이며 원본 번호를 모두 남긴다."""
        from backend.app import subtitle_reflow as rf
        sources = [src(0, 1.5, '가' * 20), src(1.5, 3, '나' * 20)]      # adaptive 선택 조건: 초당 13.3자(> 12), 2초 미만
        candidate = [cue(0, 1.7, '가' * 20, [(0, 0, 20)]), cue(1.7, 3, '나' * 20, [(1, 0, 20)])]
        report = {}
        with patch.object(rf, '_partition', return_value=candidate):
            out, timing, _ = self.regroup(sources, report=report)
        self.assertEqual((report['decisions'][0]['action'], report['decisions'][0]['source_indices']), ('reflow', [0, 1]))
        self.assertEqual((timing, out), ('adaptive-reflow', candidate))

    def test_adaptive_fast_short_cue_selection_and_countdown_exclusion(self):
        """adaptive 는 빠르고 짧은 줄과 가까운 이웃을 고르되 숫자 세기는 빼고, auto 는 이 규칙을 쓰지 않는다."""
        report = {}
        countdown = [src(0, 0.5, '하나'), src(0.5, 1, '둘'), src(1, 1.5, '셋 시작!'), src(1.5, 3.5, '이제 출발합니다 모두 함께')]
        out, _, _ = self.regroup(countdown, report=report)
        self.assertEqual([s['text'] for s in out][:3], ['하나', '둘', '셋 시작!'])
        fast = [src(0, 1, '가나다라마바사아자차카타파'), src(1.1, 4, '조금 더 천천히 말합니다.'), src(6, 9, '쉬고 나서 말합니다.')]
        report = {}
        self.regroup(fast, report=report)
        self.assertEqual(report['decisions'][0]['source_indices'], [0, 1])       # 가까운 이웃 줄을 함께 고른다
        report = {}
        self.regroup(fast, report=report, mode='auto')
        self.assertEqual(report['decisions'], [])                                 # auto 는 읽기 속도 규칙을 쓰지 않는다

    def test_block_growth_stops(self):
        """고른 블록은 강제 경계·글자 수 한도·한도를 넘는 이웃에서 더 자라지 않는다."""
        from backend.app import subtitle_reflow as rf
        frag = [src(i * .5, i * .5 + .5, w) for i, w in enumerate(['오늘은', '새로운', '내용을', '배웁니다'])]
        report = {}
        # 고른 연속 안의 강제 경계('네' 같은 짧은 응답)
        sources = frag[:2] + [src(1.0, 1.5, '네')] + frag[2:]
        sources = [dict(s, start=k * .5, end=k * .5 + .5) for k, s in enumerate(sources)]
        self.regroup(sources, report=report)
        self.assertTrue(all(2 not in d['source_indices'] or d['source_indices'] == [2] for d in report['decisions']))
        # 블록 글자 수 한도(MAX_BLOCK_CHARS)
        report = {}
        with patch.object(rf, 'MAX_BLOCK_CHARS', 8):
            self.regroup(frag, report=report)
        self.assertGreater(len(report['decisions']), 1)
        # 한도를 넘는 조각 아닌 이웃에서 확장을 멈춘다
        report = {}
        long = [src(0, 9, '가' * 10), src(9, 18, '나' * 10)]
        self.regroup(long, report=report)
        self.assertEqual([d['source_indices'] for d in report['decisions']], [[0], [1]])

    def test_condition_coverage_extras(self):
        """분기 검사만으로는 반대 결과가 나오지 않는 원자 조건들을 따로 연다(조건 커버리지 보충)."""
        from backend.app import subtitle_reflow as rf
        # 빠른(초당 12자 초과, 2초 미만) 숫자 세기 줄도 고르지 않는다. 빠른 이웃 줄은 고르지만
        # 숫자 세기 줄을 함께 끌어들이지 않는다.
        countdown = [src(0, .3, '하나'), src(.3, .6, '둘'), src(.6, .9, '셋 시작!'), src(.9, 1.5, '이제출발합니다모두함께가요')]
        report = {}
        out, _, _ = self.regroup(countdown, report=report)
        self.assertEqual([s['text'] for s in out][:3], ['하나', '둘', '셋 시작!'])
        self.assertTrue(all(d['source_indices'] == [3] for d in report['decisions']))
        # 이웃과 0.35초 이상 떨어진 빠른 자막은 합치지 않는다. 혼자 남은 빠른 자막은 길지 않아 keep 이다
        report = {}
        self.regroup([src(0, 1, '가' * 13), src(1.5, 4, '천천히 말합니다.')], report=report)
        self.assertEqual([(d['source_indices'], d['action'], d['reason']) for d in report['decisions']],
                         [([0], 'keep', 'measured_boundaries_and_language')])
        # 조각이 아닌 첫 줄 뒤에 조각이 이어지면 확장을 계속한다(j 가 조각 집합에 있음)
        frags = [src(1.6 + k * .5, 2.1 + k * .5, w) for k, w in enumerate(['오늘은', '새로운', '내용을', '배웁니다'])]
        report = {}
        self.regroup([src(0, .9, '가 나 다라마바사아자차카타')] + frags, report=report)
        self.assertEqual(report['decisions'][0]['source_indices'], [0, 1, 2, 3, 4])
        # 고른 짧은 자막 뒤가 한도를 넘는 조각 아닌 줄이면 확장을 멈춘다(oversized(j) 조건만 참)
        report = {}
        self.regroup([src(0, 1, '가' * 14), src(1, 10, '나' * 10)], report=report)
        self.assertEqual([d['source_indices'] for d in report['decisions']], [[0], [1]])
        # 읽기 속도만으로 needs_review 가 된다(auto 는 빠른 자막을 고치지 않고 둔다)
        report = {}
        self.regroup([src(0, 1, '가' * 20)], report=report, mode='auto')
        self.assertEqual((report['status'], report['after']['high_reading_speed']), ('needs_review', 1))
        # 고칠 수 없는 조각(_partition 실패)은 조각으로 남아 needs_review 다
        frag = [src(i * .5, i * .5 + .5, w) for i, w in enumerate(['오늘은', '새로운', '내용을', '배웁니다'])]
        report = {}
        with patch.object(rf, '_partition', side_effect=ValueError('x')):
            self.regroup(frag, report=report, mode='auto')
        self.assertEqual((report['fragmented_output_count'], report['status']), (4, 'needs_review'))
        # 길이(8초 이하)가 아니라 글자 수만으로 받는 한도 초과 벌점
        from backend.app.subtitle_reflow import _partition
        sources = [src(0, 1, '가나'), src(1, 5, 'x' * 50)]
        atoms = whole_atoms(sources)
        self.assertEqual(len(_partition(atoms, sources, FakeKiwi(), 100)), 2)

    def test_point_word_count_and_fallback_note(self):
        """시점 단어 수와 영상 길이 확인 여부를 보고서에 남기고, 영상 길이를 넘는 원본은 ValueError 다."""
        report = {}
        source = src(0, 2, '가 나', words=[dict(word='가', start=0, end=1), dict(word=' 나', start=1.5, end=1.5)])
        self.regroup([source], 5, report)
        self.assertEqual(report['point_word_times'], 1)
        self.assertTrue(report['duration_checked'])
        with self.assertRaises(ValueError):
            self.regroup([src(0, 3, '가')], 2)


# --------------------------------------------------------------------------
# subtitle_reflow_preview
# --------------------------------------------------------------------------
class PreviewStore(FakeStore):
    """preview_reflow 용 Store 대역. jobs·recognition_originals 표를 만들고 preview() 는 rows 사본을 그대로 돌려준다."""

    def __init__(self, path, rows, original=None, duration=20):
        super().__init__(path)
        self.rows = rows
        with self.connection() as db:
            db.execute('CREATE TABLE jobs(id TEXT, duration REAL)')
            db.execute('CREATE TABLE recognition_originals(job_id TEXT, content TEXT)')
            db.execute("INSERT INTO jobs VALUES ('job', ?)", (duration,))
            if original is not None:
                db.execute("INSERT INTO recognition_originals VALUES ('job', ?)", (json.dumps(original),))

    def preview(self, job_id, revision, changes, segments=None):
        return [dict(r) for r in self.rows]


class ReflowPreviewTests(TempDB):
    """subtitle_reflow_preview.preview_reflow: 저장하지 않는 정리 미리보기의 ID·원본·안내."""

    def preview(self, rows, original=None, mode='adaptive'):
        """경우마다 다른 DB 파일 이름으로 PreviewStore 를 만들고 리비전 4 로 preview_reflow 를 부른다."""
        from backend.app.subtitle_reflow_preview import preview_reflow
        store = PreviewStore(Path(self.tmp.name) / f'p{len(rows)}{mode}{original is None}.db', rows, original)
        return preview_reflow(store, 'job', 4, [{'id': 'x'}], mode)

    def test_size_limit(self):
        """자막 글이 모두 합쳐 1,000,000자(MAX_PREVIEW_CHARS)를 넘으면 거절한다."""
        with self.assertRaises(DomainError):
            self.preview([dict(id='a', start=0, end=1, saved_text='x' * 1_000_001, original_text='x')])

    def test_unchanged_rows_keep_ids_and_default_note(self):
        """고칠 것이 없으면 ID 를 유지하고(source_ids 가 없으면 자기 ID) 기본 안내 문구를 준다."""
        rows = [dict(id='a', start=0, end=3, saved_text='오늘 교육 내용을 확인합니다.', original_text='o', source_ids=['a']),
                dict(id='b', start=3, end=6, saved_text='실제 사례를 설명합니다.', original_text='p')]
        value = self.preview(rows, mode='auto')
        self.assertEqual([s['id'] for s in value['segments']], ['a', 'b'])
        self.assertEqual([s['source_ids'] for s in value['segments']], [['a'], ['b']])
        self.assertFalse(any(s['_changed'] for s in value['segments']))
        self.assertEqual((value['revision'], value['note']), (4, '현재 자막은 추가 정리가 필요하지 않습니다.'))

    def test_split_single_source_becomes_drafts_with_same_owner(self):
        """한 줄을 나눈 결과는 모두 바뀜(_changed)이고 같은 원본 ID·원본 글을 가리킨다. 단어 시각은 인식 원본에서 온다."""
        text, ws, end = long_timed_source()
        rows = [dict(id='a', start=0, end=end, saved_text=text, original_text=text, source_ids=['a'])]
        from backend.app import sentence_segmentation as ss
        with patch.object(ss, 'kiwi_analyzer', return_value=FakeKiwi()):
            value = self.preview(rows, [dict(start=0, end=end, text=text, words=ws)])
        self.assertGreater(len(value['segments']), 1)
        self.assertTrue(all(s['_changed'] and s['source_ids'] == ['a'] and s['original_text'] == text
                            for s in value['segments']))
        self.assertEqual(''.join(s['saved_text'] for s in value['segments']), text)

    def test_merged_draft_and_timed_words_from_original(self):
        """합친 줄은 draft: ID 를 받고, 원본 ID 순서와 글을 잃지 않는다."""
        words = ['오늘은', '새로운', '교육의', '기본', '내용과', '필요한']
        rows = [dict(id=f'r{i}', start=i * .65, end=(i + 1) * .65, saved_text=t, original_text=t, source_ids=[f'r{i}'])
                for i, t in enumerate(words)]
        original = [dict(start=0, end=.65, text='오늘은', words=[dict(word='오늘은', start=0, end=.65)]),
                    dict(start=9, end=10, text='무관')]
        from backend.app import sentence_segmentation as ss
        with patch.object(ss, 'kiwi_analyzer', return_value=FakeKiwi()):
            value = self.preview(rows, original, mode='auto')
        merged = [s for s in value['segments'] if s['_changed']]
        self.assertTrue(merged and all(s['id'].startswith('draft:') for s in merged))
        self.assertEqual(' '.join(s['saved_text'] for s in value['segments']), ' '.join(words))
        self.assertEqual([o for s in value['segments'] for o in s['source_ids']], [f'r{i}' for i in range(6)])
        self.assertIn('재구성', value['note'])


if __name__ == '__main__':
    unittest.main()
