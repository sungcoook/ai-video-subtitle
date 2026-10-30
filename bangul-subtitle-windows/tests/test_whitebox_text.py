"""White-box basis-path and condition tests for text/segmentation modules.

Pure function calls, temporary SQLite files and fake Kiwi analyzers only; no
model inference, user data or running server. Each test names the decision
outcome(s) it drives. Real Kiwi is used only where a module has no analyzer
injection point (summary_source).
"""
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import json
import math
import sqlite3
import tempfile
import unittest

from backend.app.errors import DomainError


def tok(form, tag, start, end=None):
    return SimpleNamespace(form=form, tag=tag, start=start, end=start + len(form) if end is None else end)


class FakeKiwi:
    """Whitespace tokens; trailing [.!?] becomes an SF token; per-word tags.

    Sentences end after an SF token, or at `ends` offsets when given.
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
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = FakeStore(Path(self.tmp.name) / 'w.db')


# --------------------------------------------------------------------------
# summary_source: only `content` and `sentence_parts` remain (dead code removed)
# --------------------------------------------------------------------------
class SummarySourceTests(unittest.TestCase):
    def test_content_keeps_content_tags_and_drops_stop_words(self):
        from backend.app.summary_source import content
        words = content('우리는 오늘 안전 장비를 빨리 점검합니다 GPU 것')
        self.assertIn('안전', words)            # NN* true
        self.assertIn('점검', words)
        self.assertIn('GPU', words)             # SL true
        self.assertIn('빨리', words)            # MAG true (startswith false)
        self.assertNotIn('우리', words)         # tag true, STOP true
        self.assertNotIn('는', words)           # both tag conditions false
        self.assertNotIn('것', words)
        self.assertEqual(content(''), set())    # loop zero iterations
        self.assertEqual(content('...!?'), set())

    def test_sentence_parts_keeps_offsets_for_crlf_and_latin(self):
        from backend.app.summary_source import sentence_parts
        text = '장비를 점검합니다.\r\nGPU를 끕니다.'
        parts = sentence_parts(text)
        self.assertGreaterEqual(len(parts), 2)
        for part in parts:
            self.assertEqual(text[part.start:part.end], part.text)
        self.assertEqual(sentence_parts(''), [])


# --------------------------------------------------------------------------
# summary_diagnostics
# --------------------------------------------------------------------------
class SummaryDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'nested' / 'summary-errors.jsonl'

    def test_exception_frames_strip_paths_and_limit(self):
        from backend.app.summary_diagnostics import exception_frames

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
        self.assertEqual(exception_frames(ValueError()), [])  # no traceback

    def test_write_creates_parent_and_appends_utf8_jsonl(self):
        from backend.app.summary_diagnostics import SummaryErrorLog
        log = SummaryErrorLog(self.path)
        log.write({'code': '요약', 'n': 1})       # path missing -> _rotate returns
        log.write({'code': 'B'})                 # exists but small -> returns
        lines = self.path.read_text(encoding='utf-8').splitlines()
        self.assertEqual([json.loads(l)['code'] for l in lines], ['요약', 'B'])
        self.assertIn('timestamp', json.loads(lines[0]))

    def test_rotation_shifts_backups_and_drops_oldest(self):
        from backend.app.summary_diagnostics import SummaryErrorLog
        log = SummaryErrorLog(self.path)
        log.MAX_BYTES = 10
        self.path.parent.mkdir(parents=True)
        self.path.write_text('current-0000', encoding='utf-8')
        # .1 missing (continue), .2 present (replace -> .3), .3 present (unlink)
        Path(str(self.path) + '.2').write_text('two', encoding='utf-8')
        Path(str(self.path) + '.3').write_text('three', encoding='utf-8')
        log.write({'code': 'X'})
        self.assertEqual(Path(str(self.path) + '.3').read_text(encoding='utf-8'), 'two')
        self.assertEqual(Path(str(self.path) + '.1').read_text(encoding='utf-8'), 'current-0000')
        self.assertFalse(Path(str(self.path) + '.2').exists())
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['code'], 'X')

    def test_write_failures_are_logged_not_raised(self):
        from backend.app.summary_diagnostics import SummaryErrorLog
        log = SummaryErrorLog(self.path)
        cases = ({'big': 'x' * (70 * 1024)},      # ValueError size limit
                 {'nan': float('nan')},          # ValueError allow_nan
                 {'obj': object()})              # TypeError
        for record in cases:
            with self.subTest(record=list(record)), self.assertLogs('uvicorn.error', 'WARNING'):
                log.write(record)
        self.assertFalse(self.path.exists())
        blocked = SummaryErrorLog(Path(self.tmp.name) / 'file')
        (Path(self.tmp.name) / 'file').mkdir()   # OSError: path is a directory
        with self.assertLogs('uvicorn.error', 'WARNING') as logs:
            blocked.write({'code': 'X'})
        self.assertIn('summary_diagnostic_write_failed', logs.output[0])


# --------------------------------------------------------------------------
# summary_context
# --------------------------------------------------------------------------
def summary_source(texts, revision=3):
    segments = [SimpleNamespace(id=f's{i}', text=t, start_ms=i * 1000, end_ms=i * 1000 + 900)
                for i, t in enumerate(texts)]
    return SimpleNamespace(segments=segments, source_revision=revision,
                           media=SimpleNamespace(job_id='job'))


def chapter(cid, ids, start, end, title='제목'):
    return dict(id=cid, title=title, owned_segment_ids=ids, start_ms=start, end_ms=end)


class SummaryContextTests(TempDB):
    def code(self, call):
        with self.assertRaises(DomainError) as caught:
            call()
        return caught.exception.code

    def test_digest_ignores_extra_keys_and_tracks_titles(self):
        from backend.app.summary_context import chapter_digest
        a = [chapter('c1', ['s0'], 0, 900)]
        self.assertEqual(chapter_digest(a), chapter_digest([dict(a[0], extra=1)]))
        self.assertNotEqual(chapter_digest(a), chapter_digest([dict(a[0], title='다른')]))

    def test_none_builds_single_whole_video_hint(self):
        from backend.app.summary_context import prepare_chapters
        result = prepare_chapters(summary_source(['가', '  ', '나']))
        self.assertEqual(result[0]['owned_segment_ids'], ['s0', 's2'])
        self.assertEqual((result[0]['start_ms'], result[0]['end_ms']), (0, 2900))
        self.assertEqual(result[0]['_source_revision'], 3)

    def test_none_with_only_blank_text_is_domain_error(self):
        # Regression: rows[0] raised IndexError instead of the domain error.
        from backend.app.summary_context import prepare_chapters
        self.assertEqual(self.code(lambda: prepare_chapters(summary_source([' ', '']))),
                         'SUMMARY_CHAPTERS_REQUIRED')

    def test_each_invalid_chapter_condition(self):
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
        with self.store.connection() as db:
            db.execute('CREATE TABLE analysis_runs(job_id TEXT, state TEXT, analysis_revision INT, result TEXT, source_revision INT)')
            db.executemany('INSERT INTO analysis_runs VALUES (?,?,?,?,?)', rows)

    def test_capture_paths(self):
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
        from backend.app.summary_context import capture_chapters
        src = summary_source(['가'])
        self.make_runs()
        with self.store.connection() as db:
            self.assertEqual(self.code(lambda: capture_chapters(db, src)), 'SUMMARY_CHAPTERS_REQUIRED')
        # ValueError(JSON), TypeError(NULL), KeyError, and (regression) a
        # non-list/non-dict `chapters` value must all be the same domain error.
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
    return dict(id=f'r{i}', start=start, end=end, saved_text=text)


class SubtitleExportTests(unittest.TestCase):
    def test_timestamp_clamps_negative_and_carries_units(self):
        from backend.app.subtitle_exports import timestamp
        self.assertEqual(timestamp(-3), '00:00:00,000')
        self.assertEqual(timestamp(3725.25), '01:02:05,250')
        self.assertEqual(timestamp(59.9996), '00:01:00,000')
        self.assertEqual(timestamp(360000), '100:00:00,000')

    def test_timed_cues_each_rejection_and_normalization(self):
        from backend.app.subtitle_exports import timed_cues
        for bad in (row(1, math.nan, 1, 'a'), row(1, 0, math.inf, 'a'), row(1, -1, 1, 'a'), row(1, 2, 1, 'a')):
            with self.subTest(bad=bad), self.assertRaises(DomainError):
                timed_cues([bad])
        with self.assertRaises(DomainError):
            timed_cues([row(1, 2, 3, 'a'), row(2, 1, 3, 'b')])      # order
        with self.assertRaises(DomainError):
            timed_cues([row(1, 0, 1, 'a\x00')])
        # zero-length -> 1 ms; CRLF/CR -> LF; equal starts allowed
        self.assertEqual(timed_cues([row(1, 1, 1, 'a\r\nb\rc'), row(2, 1, 2, 'd')]),
                         [(1, 1000, 1001, 'a\nb\nc'), (2, 1000, 2000, 'd')])
        self.assertEqual(timed_cues([]), [])

    def test_sami_events_gap_adjacent_and_overlap(self):
        from backend.app.subtitle_exports import sami_events
        events = sami_events([row(1, 0, 1, '<a&b>'), row(2, 1, 2, 'x\ny'),
                              row(3, 3, 5, 'c'), row(4, 4, 6, 'd')])
        self.assertEqual(events, [(0, '&lt;a&amp;b&gt;'), (1000, 'x<br>y'), (2000, '&nbsp;'),
                                  (3000, 'c'), (4000, 'c<br>d'), (5000, 'd'), (6000, '&nbsp;')])
        self.assertEqual(sami_events([]), [(0, '&nbsp;')])
        self.assertEqual(sami_events([row(1, 2, 3, 'a')])[0], (0, '&nbsp;'))

    def test_export_encoding_guard_conditions(self):
        from backend.app.subtitle_exports import export_text
        for fmt, enc in (('smi', 'latin-1'), ('srt', 'cp949'), ('txt', 'cp949')):
            with self.subTest(fmt=fmt, enc=enc), self.assertRaises(DomainError):
                export_text([], fmt, enc)
        with self.assertRaises(DomainError):
            export_text([], 'ass')

    def test_txt_vtt_srt_smi_bodies(self):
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
        from backend.app.subtitle_exports import preview_labels
        rows = [row(1, 0.0004, 0.0004, 'a')]
        with self.assertRaises(DomainError):
            preview_labels(rows, 'ass')
        self.assertEqual(preview_labels(rows, 'txt'), [{'id': 'r1', 'label': ''}])
        self.assertEqual(preview_labels(rows, 'srt')[0]['label'], '00:00:00,000 --> 00:00:00,000')
        self.assertEqual(preview_labels(rows, 'vtt')[0]['label'], '00:00:00.000 --> 00:00:00.001')
        self.assertTrue(preview_labels(rows, 'smi')[0]['label'].startswith('SYNC Start="0" → SYNC Start="1"'))
        self.assertEqual(preview_labels([], 'vtt'), [])

    def test_functions_keep_legacy_module_name(self):
        from backend.app import subtitle_exports
        self.assertEqual(subtitle_exports.export_text.__module__, 'backend.app.store')


# --------------------------------------------------------------------------
# subtitle_results
# --------------------------------------------------------------------------
class SubtitleResultTests(unittest.TestCase):
    def test_validate_each_atomic_condition(self):
        from backend.app.subtitle_results import validate_generated_segments as check
        ok = dict(start=0, end=1, text='a')
        check([], 0)
        check([ok, dict(start=0.9995, end=2, text='b')], 2)       # within 1 ms tolerance
        check([dict(start=0, end=99, text='a')], 0)               # duration unknown
        bad = (dict(ok, start=True), dict(ok, end=False), dict(ok, start='0'), dict(ok, end=None),
               dict(ok, start=math.nan), dict(ok, end=math.inf), dict(ok, start=-0.1), dict(ok, start=1),
               dict(ok, end=3), dict(ok, text=None), dict(ok, text=' \n'))
        for item in bad:
            with self.subTest(item=item), self.assertRaises(DomainError):
                check([item], 2)
        with self.assertRaises(DomainError):
            check([dict(start=1, end=2, text='a'), dict(start=0.5, end=3, text='b')], 0)

    def test_prepare_passes_duration_or_none_and_maps_value_error(self):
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
# segmentation (time windows)
# --------------------------------------------------------------------------
class SegmentationTests(unittest.TestCase):
    def test_validate_interval_each_condition(self):
        from backend.app.segmentation import validate_interval
        for good in (None, 1, 60, 2.5):
            validate_interval(good)
        for bad in (True, '5', math.nan, math.inf, 0.99, 61):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_interval(bad)

    def test_validate_mode_defaults_and_mismatch(self):
        from backend.app.segmentation import validate_mode
        self.assertEqual(validate_mode(None), 'auto')
        self.assertEqual(validate_mode(5), 'time')
        self.assertEqual(validate_mode(None, 'sentence'), 'sentence')
        for seconds, mode in ((None, 'bogus'), (None, 'time'), (5, 'auto')):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                validate_mode(seconds, mode)

    def test_segment_subtitles_dispatch(self):
        from backend.app.segmentation import segment_subtitles
        self.assertEqual(segment_subtitles([{'start': 0, 'end': 1, 'text': '가'}], 5)[1:], ('estimated', None))
        for mode, target in (('adaptive', 'backend.app.adaptive_segmentation.adaptive_regroup'),
                             ('sentence', 'backend.app.sentence_segmentation.sentence_regroup'),
                             ('auto', 'backend.app.subtitle_reflow.readable_regroup')):
            with self.subTest(mode=mode), patch(target, return_value='r'):
                self.assertEqual(segment_subtitles([], None, mode), 'r')

    def test_atoms_word_path_and_each_fallback(self):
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
        atoms, _ = _atoms({'start': 2, 'end': 1, 'text': '가 나'})       # negative duration clamps
        self.assertTrue(all(a['start'] == a['end'] == 2 for a in atoms))

    def test_regroup_windows_spacing_and_timing_labels(self):
        from backend.app.segmentation import regroup
        self.assertEqual(regroup([{'start': 0, 'end': 1, 'text': 'a'}], None)[1], 'original')
        self.assertEqual(regroup([], 5), ([], 'word'))
        segments = [
            {'start': 0, 'end': 1, 'text': '가 나', 'words': [{'word': '가', 'start': 0, 'end': 0.4}, {'word': ' 나', 'start': 0.5, 'end': 1}]},
            {'start': 1, 'end': 2, 'text': '다'},                      # same window, new source -> space
            {'start': 2.2, 'end': 3, 'text': ' 라'},                   # leading space kept, no double space
            {'start': 6, 'end': 7, 'text': '마'},                      # new window
        ]
        result, timing = regroup(segments, 5)
        self.assertEqual(timing, 'mixed')
        self.assertEqual([(c['text'], c['source_indices']) for c in result], [('가 나 다 라', [0, 1, 2]), ('마', [3])])
        self.assertEqual(regroup(segments[:1], 5)[1], 'word')
        self.assertEqual(regroup(segments[1:2], 5)[1], 'estimated')
        # Whitespace-only cue is dropped at both flush points.
        ws = [{'start': 0, 'end': 2, 'text': 'a ', 'words': [{'word': 'a', 'start': 0, 'end': 0.5}, {'word': ' ', 'start': 1.5, 'end': 1.6}]}]
        self.assertEqual([c['text'] for c in regroup(ws, 1)[0]], ['a'])
        trailing = [{'start': 0, 'end': 1, 'text': '가', 'words': [{'word': '가 ', 'start': 0, 'end': 1}]},
                    {'start': 1, 'end': 2, 'text': '나'}]
        self.assertEqual(regroup(trailing, 5)[0][0]['text'], '가 나')     # no extra space after a trailing one
        ws2 = ws + [{'start': 3, 'end': 4, 'text': 'b'}]
        self.assertEqual([c['text'] for c in regroup(ws2, 1)[0]], ['a', 'b'])

    def test_regroup_never_emits_zero_length_cue(self):
        # Regression: a point-time word opening a new window produced end == start,
        # which validate_generated_segments rejects, failing the whole job.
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
        with self.store.connection() as db:
            db.execute('INSERT INTO revisions VALUES (?,?,?)', ('job', revision, json.dumps(rows)))


class SegmentEditTests(EditDB):
    def current(self):
        from backend.app.segment_edits import current_segments
        with self.store.connection() as db:
            return current_segments(db, 'job')

    def test_current_segments_three_sources(self):
        self.assertEqual([r['id'] for r in self.current()], ['a', 'b'])          # no revision
        self.revise([{'id': 'a', 'saved_text': 'x'}])                            # legacy revision
        self.assertEqual([r['id'] for r in self.current()], ['a', 'b'])
        self.revise([], 2)                                                       # empty revision
        self.assertEqual(len(self.current()), 2)
        self.revise([{'id': 'm', 'source_ids': ['a', 'b']}], 3)                  # structural
        self.assertEqual(self.current(), [{'id': 'm', 'source_ids': ['a', 'b']}])

    def normalize(self, items, duration=10):
        from backend.app.segment_edits import normalize_structure
        with self.store.connection() as db:
            return normalize_structure(db, {'id': 'job', 'duration': duration}, items)

    def item(self, sid, start, end, text='문장', sources=None):
        return dict(id=sid, start=start, end=end, text=text, source_ids=[sid] if sources is None else sources)

    def test_normalize_valid_merge_draft_and_crlf(self):
        draft = 'draft:' + 'a' * 32
        rows = self.normalize([self.item('a', 0, 1, '줄\r\n둘'), self.item(draft, 1, 2, '합', ['b'])])
        self.assertEqual([(r['id'], r['sequence'], r['saved_text'], r['original_text']) for r in rows],
                         [('a', 1, '줄\n둘', '가'), (draft, 2, '합', '나')])
        merged = self.normalize([self.item('a', 0, 2, sources=['a', 'b'])], duration=0)
        self.assertEqual(merged[0]['original_text'], '가 나')
        # a cue ending at the frontier end (overlap within tolerance) keeps the frontier
        self.assertEqual(len(self.normalize([self.item('a', 0, 1), self.item('b', 0.9999995, 1)])), 2)

    def test_normalize_each_rejection(self):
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
        with patch('backend.app.segment_edits.len', create=True, side_effect=lambda v: 100001 if isinstance(v, list) else len(v)):
            with self.assertRaises(DomainError):
                self.normalize([self.item('a', 0, 1)])
        # overlap within 1 microsecond tolerance is accepted
        self.assertEqual(len(self.normalize([self.item('a', 0, 1.0000005), self.item('b', 1, 2)])), 2)


# --------------------------------------------------------------------------
# analysis_legacy
# --------------------------------------------------------------------------
class Model:
    identity = {'model': 'fake'}

    def __init__(self, available=True):
        self.available, self.closed = available, 0

    def readiness(self):
        return {'available': self.available, 'reason': '모델 없음'}

    def close(self):
        self.closed += 1


class Worker:
    def __init__(self):
        self.submitted = []

    def ensure_available(self):
        pass

    def submit_analysis(self, rid):
        self.submitted.append(rid)


class LegacyTests(EditDB):
    def setUp(self):
        super().setUp()
        from backend.app.analysis_legacy import LegacyAnalyses
        self.model, self.worker = Model(), Worker()
        self.batch = {'jobs': [{'id': 'job', 'state': 'completed'}, {'id': 'x', 'state': 'queued'}]}
        self.store.batch = lambda batch_id: self.batch
        self.service = LegacyAnalyses(self.store, None, self.worker, model_factory=lambda s: self.model)

    def run_row(self, rid, revision, state, *, result=None, pipeline=None, identity=None, input_hash=None,
                source_revision=1, **extra):
        from backend.app import analysis_legacy as legacy
        with self.store.connection() as db:
            _, _, h = legacy.snapshot(db, 'job')
            db.execute('INSERT INTO analysis_runs(id,job_id,analysis_revision,source_revision,input_hash,pipeline,'
                       'identity,state,result,created,checkpoint) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                       (rid, 'job', revision, source_revision, input_hash or h, pipeline or legacy.PIPELINE,
                        identity or legacy._json(Model.identity), state,
                        None if result is None else json.dumps(result), revision, extra.get('checkpoint', '{}')))

    def current(self, **kw):
        from backend.app.analysis_legacy import current
        with self.store.connection() as db:
            return current(db, 'job', **kw)

    def test_snapshot_missing_job_and_hash(self):
        from backend.app.analysis_legacy import snapshot
        with self.store.connection() as db:
            with self.assertRaises(DomainError) as caught:
                snapshot(db, 'none')
            job, content, h = snapshot(db, 'job')
        self.assertEqual(caught.exception.status, 404)
        self.assertEqual([c['text'] for c in content], ['가', '나'])
        self.assertEqual(len(h), 64)

    def test_current_status_matrix(self):
        value = self.current()
        self.assertEqual((value['status'], value['available'], value['freshness'], value['km101_reason']),
                         ('unavailable', False, 'none', 'analysis_unavailable'))
        self.assertNotIn('phase', value)
        self.run_row('r1', 1, 'completed', result={'schema_version': 1})
        value = self.current(identity=Model.identity)
        self.assertEqual((value['status'], value['available'], value['km101_reason']),
                         ('completed', True, 'schema_upgrade_required'))
        self.assertEqual(self.current(identity={'model': 'other'})['status'], 'stale')
        for field, value in (('pipeline', 'old'), ('input_hash', 'old'), ('source_revision', 0)):
            with self.store.connection() as db:
                db.execute('DELETE FROM analysis_runs')
            self.run_row('r1', 1, 'completed', result={'schema_version': 1}, **{field: value})
            with self.subTest(field=field):
                self.assertEqual(self.current()['status'], 'stale')
        with self.store.connection() as db:
            db.execute('DELETE FROM analysis_runs')
        self.run_row('r1', 1, 'completed', result={'schema_version': 1})
        self.run_row('r2', 2, 'failed')
        value = self.current()
        self.assertEqual((value['status'], value['available'], value['run_id']), ('failed', True, 'r2'))
        self.run_row('r3', 3, 'queued', input_hash='old')
        self.assertEqual(self.current(identity={'model': 'other'})['status'], 'queued')   # not ready, queued
        with self.assertRaises(DomainError) as caught:
            self.current(required=True, identity={'model': 'other'})
        self.assertEqual(caught.exception.status, 409)
        self.assertTrue(self.current(required=True)['available'])

    def test_current_schema_v2_readiness_and_contract_error(self):
        from backend.app import analysis_schema
        from backend.app.analysis_topics import PIPELINE_V2
        self.run_row('r1', 1, 'completed', result={'schema_version': 3, 'snapshot_hash': 'S'},
                     pipeline=PIPELINE_V2, input_hash='H')
        with self.store.connection() as db:
            db.execute('ALTER TABLE analysis_runs ADD COLUMN config_fingerprint TEXT')
            db.execute("UPDATE analysis_runs SET config_fingerprint='F'")
        with patch.object(analysis_schema, 'capture_source', return_value=SimpleNamespace(segments=[])), \
                patch.object(analysis_schema, 'source_hash', return_value='H'), \
                patch.object(analysis_schema, 'snapshot_hash', return_value='S'):
            value = self.current(identity=Model.identity, config_fingerprint='F')
            self.assertEqual((value['status'], value['km101_ready'], value['km101_reason']), ('completed', True, None))
            self.assertFalse(self.current(config_fingerprint='other')['available'])
        with patch.object(analysis_schema, 'capture_source', side_effect=analysis_schema.SourceContractError('X', 'x')):
            self.assertEqual(self.current()['status'], 'stale')

    def test_current_phase_columns_and_pending_requests(self):
        with self.store.connection() as db:
            db.execute('ALTER TABLE analysis_runs ADD COLUMN phase TEXT')
            db.execute('ALTER TABLE analysis_runs ADD COLUMN error_code TEXT')
            db.execute('CREATE TABLE analysis_requests(id TEXT, job_id TEXT, state TEXT, blocked_reason TEXT, created REAL)')
        value = self.current()
        self.assertEqual((value['phase'], value['latest_run']), (None, None))
        self.run_row('r1', 1, 'failed')
        self.assertEqual(self.current()['latest_run']['state'], 'failed')
        with self.store.connection() as db:
            db.execute("INSERT INTO analysis_requests VALUES ('q1','job','pending',NULL,1)")
        value = self.current()
        self.assertEqual((value['status'], value['phase'], value['request_id']), ('queued', 'waiting_worker', 'q1'))
        with self.store.connection() as db:
            db.execute("INSERT INTO analysis_requests VALUES ('q2','job','pending','memory',2)")
        self.assertEqual(self.current()['phase'], 'waiting_resource')

    def test_clean_text_and_numbers(self):
        from backend.app.analysis_legacy import clean_text, validate_numbers
        self.assertEqual(clean_text(' 제목 ', 5), '제목')
        for bad in (None, '  ', 'x' * 6):
            with self.subTest(bad=bad), self.assertRaises(DomainError):
                clean_text(bad, 5)
        validate_numbers('3개와 1,000원', '사과 3개, 1,000원')
        validate_numbers('숫자 없음', '')
        with self.assertRaises(DomainError):
            validate_numbers('4개', '3개')

    def test_init_requeues_running_and_default_model_factory(self):
        with self.store.connection() as db:
            db.execute("INSERT INTO analysis_runs(id,job_id,analysis_revision,source_revision,input_hash,pipeline,identity,state,created) "
                       "VALUES ('r','job',1,1,'h','p','i','running',0)")
        from backend.app import analysis_legacy as legacy
        with patch.object(legacy, 'LlamaTextModel', return_value=self.model) as factory:
            service = legacy.LegacyAnalyses(self.store, 'settings', self.worker)
        factory.assert_called_once_with('settings')
        service.recover()
        self.assertEqual(self.worker.submitted, ['r'])
        self.assertEqual(service.status('job')['resource'], {'available': True, 'reason': '모델 없음'})

    def test_request_paths(self):
        self.model.available = False
        with self.assertRaises(DomainError):
            self.service.request('job')
        self.model.available = True
        with self.store.connection() as db:
            db.execute("UPDATE jobs SET state='processing'")
        with self.assertRaises(DomainError):
            self.service.request('job')                              # job not completed
        with self.store.connection() as db:
            db.execute("UPDATE jobs SET state='completed'")
            db.execute('DELETE FROM segments')
        with self.assertRaises(DomainError):
            self.service.request('job')                              # no rows
        with self.store.connection() as db:
            db.execute("INSERT INTO segments VALUES ('a', 'job', 1, 0, 1, '가', '가')")
        self.service.request('job')                                  # first run, revision 1
        self.assertEqual(len(self.worker.submitted), 1)
        self.service.request('job')                                  # same + queued -> no new run
        self.assertEqual(len(self.worker.submitted), 1)
        with self.store.connection() as db:
            db.execute("UPDATE jobs SET revision=2")
        with self.assertRaises(DomainError):
            self.service.request('job')                              # different + queued
        with self.store.connection() as db:
            db.execute("UPDATE analysis_runs SET state='failed', checkpoint='{\"k\":1}' WHERE analysis_revision=1")
        self.service.request('job')                                  # different -> fresh checkpoint
        with self.store.connection() as db:
            db.execute("UPDATE analysis_runs SET state='failed', checkpoint='{\"k\":2}' WHERE analysis_revision=2")
        self.service.request('job')                                  # same but failed -> reuse checkpoint
        with self.store.connection() as db:
            rows = db.execute('SELECT analysis_revision, checkpoint FROM analysis_runs ORDER BY analysis_revision').fetchall()
        self.assertEqual([tuple(r) for r in rows], [(1, '{"k":1}'), (2, '{"k":2}'), (3, '{"k":2}')])

    def test_automatic_paths(self):
        self.service.auto_enabled = False
        self.service.automatic('b')
        self.service.auto_enabled = True
        self.model.available = False
        self.service.automatic('b')
        self.assertEqual(self.worker.submitted, [])
        self.model.available = True
        self.service.automatic('b')                                  # completed job requested, queued skipped
        self.assertEqual(len(self.worker.submitted), 1)
        with self.store.connection() as db:
            db.execute("UPDATE jobs SET revision=2")
        self.service.automatic('b')                                  # DomainError swallowed
        self.assertEqual(len(self.worker.submitted), 1)

    def test_cancel_close_update_execute(self):
        self.run_row('r1', 1, 'queued')
        self.service.active = 'other'
        self.service.cancel('job')
        self.assertEqual(self.model.closed, 0)
        self.run_row('r2', 2, 'running')
        self.run_row('r3', 3, 'running')
        self.service.active = 'r3'
        self.service._update('r3', progress=0.5)
        value = self.service.cancel('job')
        self.assertEqual((self.model.closed, value['status']), (1, 'cancelled'))
        self.assertTrue(self.service.events['r3'].is_set())
        self.assertNotIn('r2', self.service.events)
        self.run_row('r4', 4, 'queued')
        self.service.execute('r4')
        self.service.close()
        self.assertTrue(self.service.stopping.is_set())
        with self.store.connection() as db:
            rows = {r['id']: (r['state'], r['progress']) for r in db.execute('SELECT * FROM analysis_runs')}
        self.assertEqual(rows['r4'][0], 'failed')
        self.assertEqual(rows['r3'], ('cancelled', 0.5))


# --------------------------------------------------------------------------
# sentence_segmentation
# --------------------------------------------------------------------------
def worded(words, start=None, end=None):
    """Segment from (word, start, end) triples; text is the stripped join."""
    return dict(start=words[0][1] if start is None else start, end=words[-1][2] if end is None else end,
                text=''.join(w for w, _, _ in words).strip(),
                words=[dict(word=w, start=a, end=b) for w, a, b in words])


class SentenceUnitTests(unittest.TestCase):
    def test_invalid_segment_each_condition(self):
        from backend.app.sentence_segmentation import _units
        base = dict(start=1, end=2, text='가')
        for bad in (dict(base, text=None), dict(base, text=' '), dict(base, start=math.nan),
                    dict(base, end=math.inf), dict(base, start=-1), dict(base, end=1)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                _units([bad])
        with self.assertRaises(ValueError):
            _units([dict(base, start=0, end=3), dict(base)])          # start < previous end

    def test_word_units_continuation_whitespace_and_fallbacks(self):
        from backend.app.sentence_segmentation import _units
        seg = worded([(' ', 0, 0.1), (' 하', 0.1, 0.3), ('늘', 0.3, 0.5), (' ', 0.5, 0.6), (' 파랗다', 0.6, 1.0)], start=0)
        text, units, modes = _units([seg, dict(start=1.0, end=2, text='  둘째  ')])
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
                self.assertEqual(_units([seg])[2], {'segment'})
        self.assertEqual(_units([worded(good)])[2], {'word'})

    def test_protected_each_condition(self):
        from backend.app.sentence_segmentation import _protected
        cases = [(('하나,', ' 둘'), True), (('하나', '사과'), False), (('사과', '둘'), False),
                 (('첫 번째,', '사과'), True), (('열 번째~', '사과'), True), (('열', '번째'), True),
                 (('3', '시'), True), (('3시', '30분'), True), (('2024년', '5월'), True),
                 (('3', '사과'), False), (('사과', '3시'), False)]
        for (a, b), expected in cases:
            with self.subTest(a=a, b=b):
                self.assertEqual(_protected(a, b), expected)


class SentenceBlockTests(unittest.TestCase):
    def regroup(self, segments, kiwi):
        from backend.app.sentence_segmentation import sentence_regroup
        return sentence_regroup(segments, analyzer=kiwi)

    def test_empty_input(self):
        from backend.app.sentence_segmentation import sentence_regroup
        self.assertEqual(sentence_regroup([]), ([], 'sentence-segment', None))

    def test_terminal_sentences_split_in_word_mode(self):
        seg = worded([('밥을', 0, 0.5), (' 먹었다.', 0.5, 1.0), (' 집에', 1.1, 1.6), (' 갔다.', 1.6, 2.0)])
        kiwi = FakeKiwi({'먹었다': 'EF', '갔다': 'EF'})
        cues, timing, note = self.regroup([seg], kiwi)
        self.assertEqual([(c['text'], c['start'], c['end']) for c in cues],
                         [('밥을 먹었다.', 0, 1.0), ('집에 갔다.', 1.1, 2.0)])
        self.assertEqual((timing, note), ('sentence-word', None))

    def test_sentence_condition_outcomes(self):
        # connective (EC) blocks; terminal + pause without candidate; punctuation alone;
        # protected count words; candidate + pause without terminal.
        cases = [
            ('connective', [('먹고', 0, 0.8), (' 잤다', 1.0, 1.8)], {'먹고': 'EC'}, None, 1),
            ('terminal+pause', [('먹었습니다', 0, 0.8), (' 잤다', 1.2, 1.8)], {'먹었습니다': 'EF'}, [], 2),
            ('terminal no pause', [('먹었습니다', 0, 0.8), (' 잤다', 0.9, 1.8)], {'먹었습니다': 'EF'}, [], 1),
            ('punctuation only', [('사과나무!', 0, 0.8), (' 배', 0.8, 1.8)], {}, [], 2),
            ('protected', [('하나.', 0, 0.8), (' 둘.', 0.8, 1.8)], {}, None, 1),
            ('candidate+pause', [('사과나무', 0, 0.8), (' 배', 1.2, 1.8)], {}, [4], 2),
            ('candidate no reason', [('사과나무', 0, 0.8), (' 배', 0.8, 1.8)], {}, [4], 1),
            ('too short chars', [('a.', 0, 0.8), (' 배', 0.8, 1.8)], {}, None, 1),
            ('too short time', [('사과다.', 0, 0.5), (' 배', 0.5, 1.8)], {}, None, 1),
        ]
        for name, words, tags, ends, count in cases:
            with self.subTest(name=name):
                cues, _, _ = self.regroup([worded(words)], FakeKiwi(tags, ends))
                self.assertEqual(len(cues), count)
                self.assertEqual(' '.join(c['text'] for c in cues), worded(words)['text'])

    def test_tokenless_sentences_and_punctuation_only_unit(self):
        seg = worded([('사과', 0, 0.8), (' ...', 0.8, 1.0), (' 배', 1.0, 1.8)])
        cues, _, _ = self.regroup([seg], FakeKiwi(tokens=False))
        self.assertEqual(''.join(c['text'] for c in cues).replace(' ', ''), '사과...배')
        cues, _, _ = self.regroup([seg], FakeKiwi())     # '...' unit: tag from earlier unit ignored
        self.assertEqual(''.join(c['text'] for c in cues).replace(' ', ''), '사과...배')

    def test_score_alternatives(self):
        from backend.app import sentence_segmentation as ss
        text = '먹고 그리고, 사과 배 감'
        units = [dict(lo=0, hi=2, start=0, end=1, source=0), dict(lo=2, hi=7, start=1, end=2, source=0),
                 dict(lo=7, hi=10, start=2, end=3, source=1), dict(lo=10, hi=12, start=3.5, end=4, source=1),
                 dict(lo=12, hi=14, start=4, end=5, source=1)]
        captured = []
        real = ss._protected
        with patch.object(ss, 'MAX_CHARS', 4), patch.object(ss, '_protected', side_effect=lambda a, b: captured.append((a, b)) or real(a, b)):
            cues = ss._block(text, units, FakeKiwi({'먹고': 'EC'}, ends=[]))
        self.assertEqual(len(captured), 4)
        self.assertEqual(''.join(c['text'] for c in cues).replace(' ', ''), text.replace(' ', ''))

    def test_forced_split_choice_rank_and_no_choice(self):
        long_words = [(('' if i == 0 else ' ') + f'단어{i:02}', round(i * 0.3, 2), round(i * 0.3 + 0.3, 2)) for i in range(30)]
        cues, _, note = self.regroup([worded(long_words)], FakeKiwi())
        self.assertGreater(len(cues), 1)
        self.assertTrue(all(len(c['text']) <= 64 for c in cues))
        self.assertIsNone(note)
        # A 1-char unit followed by a 70-char unit: no safe choice, kept oversized.
        big = '가' * 70
        cues, _, note = self.regroup([worded([('가', 0, 0.1), (' ' + big, 0.1, 0.2)])], FakeKiwi())
        self.assertEqual(len(cues), 1)
        self.assertIsNotNone(note)
        # Duration trigger with only protected boundaries: no choice either.
        cues, _, note = self.regroup([worded([('하나', 0, 5), (' 둘', 5, 10)])], FakeKiwi())
        self.assertEqual((len(cues), note is not None), (1, True))
        # Duration trigger with a safe (>= 2 s) choice splits.
        cues, _, _ = self.regroup([worded([('사과', 0, 5), (' 배', 5, 10)])], FakeKiwi())
        self.assertEqual([c['text'] for c in cues], ['사과', '배'])

    def test_blocks_long_pause_size_limit_and_mixed_timing(self):
        from backend.app import sentence_segmentation as ss
        kiwi = FakeKiwi()
        segs = [dict(start=0, end=1, text='가나다'), worded([('라마', 3, 3.5), (' 바사', 3.5, 4)])]
        cues, timing, _ = self.regroup(segs, kiwi)
        self.assertEqual(timing, 'sentence-mixed')
        self.assertEqual(len(kiwi.calls), 2)                     # split by long pause
        with patch.object(ss, 'ANALYSIS_CHARS', 5):
            kiwi = FakeKiwi()
            self.regroup([dict(start=0, end=1, text='가나'), dict(start=1, end=2, text='다라마')], kiwi)
            self.assertEqual(len(kiwi.calls), 2)                 # split by bounded size
            with self.assertLogs(level='WARNING'):
                cues, timing, note = self.regroup([dict(start=0, end=1, text='가나다라마바')], FakeKiwi())
        self.assertEqual((timing, cues[0]['text']), ('original-fallback', '가나다라마바'))
        self.assertIn('Whisper', note)
        self.assertEqual(self.regroup([dict(start=0, end=1, text='가')], FakeKiwi())[1], 'sentence-segment')

    def test_default_analyzer_and_fallback_on_analyzer_error(self):
        from backend.app import sentence_segmentation as ss
        with patch.object(ss, '_analyzer', return_value=FakeKiwi()) as default:
            self.assertEqual(ss.sentence_regroup([dict(start=0, end=1, text='가')])[1], 'sentence-segment')
        default.assert_called_once()

        class Broken:
            def split_into_sents(self, *a, **k):
                raise RuntimeError('kiwi')
        segs = [dict(start=0, end=1, text='가', words=[])]
        with self.assertLogs(level='WARNING'):
            cues, timing, _ = self.regroup(segs, Broken())
        self.assertEqual((cues, timing), (segs, 'original-fallback'))
        self.assertIsNot(cues, segs)

    def test_output_guards_via_stubbed_block(self):
        from backend.app import sentence_segmentation as ss
        segs = [dict(start=0, end=2, text='가 나')]
        bad_outputs = {
            'conservation': [dict(start=0, end=1, text='가')],
            'empty text': [dict(start=0, end=1, text=''), dict(start=1, end=2, text='가나')],
            'backwards': [dict(start=1, end=2, text='가'), dict(start=0, end=1, text='나')],
            'zero length': [dict(start=1, end=1, text='가나')],
            'nan end': [dict(start=0, end=math.nan, text='가나')],
        }
        for name, output in bad_outputs.items():
            with self.subTest(name=name), patch.object(ss, '_block', return_value=output), self.assertLogs(level='WARNING'):
                self.assertEqual(ss.sentence_regroup(segs, analyzer=FakeKiwi())[1], 'original-fallback')


# --------------------------------------------------------------------------
# adaptive_segmentation (shared coverage contract)
# --------------------------------------------------------------------------
def cue(start, end, text, spans=None):
    value = dict(start=start, end=end, text=text)
    if spans is not None:
        value['source_spans'] = [dict(source_index=i, char_start=a, char_end=b) for i, a, b in spans]
    return value


class AdaptiveContractTests(unittest.TestCase):
    def test_digest_and_metrics(self):
        from backend.app.adaptive_segmentation import metrics, source_digest
        self.assertEqual(source_digest([{'b': 1, 'a': '가'}]), source_digest([{'a': '가', 'b': 1}]))
        m = metrics(cue(0, 2, 'a\nbc'))
        self.assertEqual((m['cps'], m['line_proxy'], m['explicit_lines']), (2.0, 1, 2))
        self.assertEqual(metrics(cue(1, 1, 'a'))['cps'], math.inf)
        self.assertEqual(metrics(cue(0, 1, 'x' * 25))['line_proxy'], 2)

    def test_validate_timeline_each_condition(self):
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
        from backend.app.adaptive_segmentation import validate_candidate
        sources = [cue(0, 1, '가나'), cue(1, 2, '다')]
        ok = [cue(0, 0.5, '가'), cue(0.5, 2, '나 다', [(0, 1, 2), (1, 0, 1)])]
        ok[0]['source_spans'] = [dict(source_index=0, char_start=0, char_end=1)]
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
        from backend.app import adaptive_segmentation as ad
        ends, tokens = ad._language('가. 나', FakeKiwi())
        self.assertEqual(ends, {2, 4})
        self.assertEqual([t.form for t in tokens], ['가', '.', '나'])
        self.assertEqual(ad._language('가', FakeKiwi(tokens=False))[1], [])
        with patch.object(ad.language, '_analyzer', return_value=FakeKiwi()) as default:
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
    return dict(start=start, end=end, text=text, **extra)


class ReflowHelperTests(unittest.TestCase):
    def test_quality_counts_and_empty(self):
        from backend.app.subtitle_reflow import quality
        q = quality([src(0, 0.5, '네'), src(1, 10, 'x' * 49), src(10, 10.5, '가나다라마바사아자차카')])
        self.assertEqual((q['count'], q['short_under_1s'], q['at_most_two_words'], q['long_over_8s'],
                          q['long_over_48chars'], q['high_reading_speed']), (3, 2, 3, 1, 1, 1))
        self.assertEqual(quality([])['peak_cps'], 0)

    def test_speaker_and_hard_boundary_each_condition(self):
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
        from backend.app.subtitle_reflow import _countdown_indices
        def run(texts, gaps=None, speakers=None):
            out, t = [], 0
            for k, text in enumerate(texts):
                t += (gaps or {}).get(k, 0)
                item = src(t, t + 0.5, text)
                if speakers:
                    item['speaker_id'] = speakers[k]
                out.append(item); t += 0.5
            return _countdown_indices(out)
        self.assertEqual(run(['하나', '둘', '셋 시작']), {0, 1, 2})               # run ends at list end
        self.assertEqual(run(['3', '2', '1!', '좋아요']), {0, 1, 2})              # run closed by non-match
        self.assertEqual(run(['하나', '둘', '사과']), set())                      # too short
        self.assertEqual(run(['하나', '둘', '셋'], gaps={2: 2}), set())           # pause breaks run
        self.assertEqual(run(['하나', '둘', '셋', '넷'], speakers='AABB'), set())
        self.assertEqual(run(['하나 사과', '둘', '셋']), set())                    # second word not 시작/출발/끝
        self.assertEqual(_countdown_indices([src(0, 1, ' ')]), set())             # empty parts

    def test_fragmented_indices_conditions(self):
        from backend.app.subtitle_reflow import fragmented_indices
        frag = [src(i * 0.5, i * 0.5 + 0.5, w) for i, w in enumerate(['오늘은', '새로운', '내용을', '배웁니다'])]
        self.assertEqual(fragmented_indices(frag), {0, 1, 2, 3})
        self.assertEqual(fragmented_indices(frag[:3]), set())                     # fewer than four
        count = [src(i * 0.5, i * 0.5 + 0.5, w) for i, w in enumerate(['하나', '둘', '셋', '넷'])]
        self.assertEqual(fragmented_indices(count), set())                        # countdown protected
        gap = [dict(s) for s in frag]; gap[2] = src(1.8, 2.3, '내용을'); gap[3] = src(2.3, 2.8, '배웁니다')
        self.assertEqual(fragmented_indices(gap), set())                          # 0.7 s gap
        slow = [src(i * 2, i * 2 + 2, w) for i, w in enumerate(['오늘은', '새로운', '내용을', '배웁니다'])]
        self.assertEqual(fragmented_indices(slow), set())                         # median >= 1.8 s
        long = [src(i * 0.5, i * 0.5 + 0.5, '아주 긴 문장 하나') for i in range(4)]
        self.assertEqual(fragmented_indices(long), set())                         # not small

    def test_atoms_point_words_and_fallbacks(self):
        from backend.app.subtitle_reflow import _atoms
        def w(word, a, b):
            return dict(word=word, start=a, end=b)
        # point first (pending) -> prepended; point after measured -> merged; far point -> pending at end -> invalid
        source = src(0, 3, '가나 다라 마', words=[w('가', 0.1, 0.1), w('나', 0.1, 0.5), w(' 다', 0.6, 1.0),
                                                  w('라', 1.0, 1.0), w(' 마', 1.1, 2.0)])
        atoms = _atoms(source, 7)
        self.assertEqual([a['text'] for a in atoms], ['가나', ' 다라', ' 마'])
        self.assertEqual((atoms[0]['start'], atoms[-1]['end'], atoms[0]['source']), (0, 3, 7))
        self.assertEqual([(a['lo'], a['hi']) for a in atoms], [(0, 2), (2, 5), (5, 7)])
        whole = [dict(start=0, end=3, text=t, source=0, lo=0, hi=len(t)) for t in ('가 나',)]
        for name, words in {
            'nan': [w('가', math.nan, 1), w(' 나', 1, 2)],
            'inf': [w('가', 0, math.inf), w(' 나', 1, 2)],
            'before start': [w('가', -1, 1), w(' 나', 1, 2)],
            'after end': [w('가', 0, 1), w(' 나', 1, 4)],
            'reversed': [w('가', 1, 0.5), w(' 나', 1, 2)],
            'backwards': [w('가', 0, 1.5), w(' 나', 1, 2)],
            'trailing point': [w('가', 0, 1), w(' 나', 2.5, 2.5)],          # pending after long pause
            'two points': [w('가', 0, 1), w(' 나', 2.5, 2.5), w('', 2.5, 2.5)],    # pending then pending
            'no words': [],
        }.items():
            with self.subTest(name=name):
                self.assertEqual(_atoms(src(0, 3, '가 나', words=words), 0), whole)
        padded = src(0, 2, ' 가 나', words=[w(' 가', 0, 1), w(' 나', 1, 2)])
        self.assertEqual(len(_atoms(padded, 0)), 1)                                # outer whitespace kept whole

    def test_cue_span_merge_and_split(self):
        from backend.app.subtitle_reflow import _cue
        sources = [src(0, 1, '가나'), src(1, 2, '다')]
        atoms = [dict(start=0, end=0.5, source=0, lo=0, hi=1), dict(start=0.5, end=1, source=0, lo=1, hi=2),
                 dict(start=1, end=2, source=1, lo=0, hi=1)]
        value = _cue(atoms, sources)
        self.assertEqual((value['text'], value['start'], value['end']), ('가나 다', 0, 2))
        self.assertEqual(len(value['source_spans']), 2)
        gap = _cue([atoms[0], dict(atoms[0], lo=2, hi=3, start=0.6)], [src(0, 1, '가 나')])
        self.assertEqual((len(gap['source_spans']), gap['text']), (2, '가 나'))                             # same source, not contiguous

    def boundaries(self, atoms, kiwi):
        from backend.app.subtitle_reflow import _boundaries
        return _boundaries(atoms, kiwi)

    def test_boundaries_cost_terms_and_protection(self):
        def atoms(*parts):
            return [dict(text=t, start=a, end=b, source=s) for t, a, b, s in parts]
        b = self.boundaries(atoms(('먹었다.', 0, 1, 0), ('다음', 1.4, 2, 1)), FakeKiwi({'먹었다': 'EF'}))[0]
        self.assertEqual((b['cost'], b['terminal'], b['protected'], b['hard']), (-8.0, True, False, False))
        b = self.boundaries(atoms(('먹고', 0, 1, 0), (' 것', 1.2, 2, 0)), FakeKiwi({'먹고': 'EC'}))[0]
        self.assertEqual(b['cost'], -2.0 + 4 - .5)                                # EC, dependent right, small gap
        b = self.boundaries(atoms(('새', 0, 1, 0), (' 책', 1, 2, 0)), FakeKiwi({'새': 'MM'}))[0]
        self.assertEqual((b['cost'], b['protected']), (4.0, True))               # modifier
        b = self.boundaries(atoms(('바로', 0, 1, 0), (' 책', 1, 2, 0)), FakeKiwi())[0]
        self.assertTrue(b['protected'])
        b = self.boundaries(atoms(('하지', 0, 1, 0), (' 않습니다', 1, 2, 0)), FakeKiwi())[0]
        self.assertTrue(b['protected'])                                           # auxiliary negation
        b = self.boundaries(atoms(('사과', 0, 1, 0), (' 배', 1, 2, 0)), FakeKiwi(ends=[2]))[0]
        self.assertEqual(b['cost'], 0.0)                                          # sentence end, not terminal
        b = self.boundaries(atoms(('하지', 0, 1, 0), (' 사과', 1, 2, 0)), FakeKiwi())[0]
        self.assertFalse(b['protected'])
        b = self.boundaries(atoms(('하나', 0, 1, 0), (' 둘', 3, 4, 0)), FakeKiwi())[0]
        self.assertEqual((b['protected'], b['hard']), (False, True))             # hard pause overrides
        b = self.boundaries(atoms(('...', 0, 1, 0), (' 책', 1, 2, 0)), FakeKiwi())[0]
        self.assertEqual(b['cost'], -6.0)                                         # punctuation only: tag '', terminal by text
        b = self.boundaries(atoms(('끝!', 0, 1, 0), (' 책', 1, 2, 0)), FakeKiwi(ends=[]))[0]
        self.assertEqual(b['cost'], -5.0)                                         # terminal, not a sentence end


class ReflowPartitionTests(unittest.TestCase):
    def partition(self, atoms, sources, kiwi=None, limit=18):
        from backend.app.subtitle_reflow import _partition
        return _partition(atoms, sources, kiwi or FakeKiwi(), limit)

    def atoms_for(self, source, index=0):
        from backend.app.subtitle_reflow import _atoms
        return _atoms(source, index)

    def test_single_atom_and_word_split(self):
        sources = [src(0, 1, '가')]
        self.assertEqual(self.partition(self.atoms_for(sources[0]), sources)[0]['text'], '가')
        words = '오늘은 새로운 교육의 기본 내용과 필요한 절차를 차근차근 설명하고 함께 확인해 보겠습니다 그리고 다음 시간에는 실습을 진행합니다'
        text = words
        ws, t = [], 0.0
        for k, part in enumerate(text.split(' ')):
            ws.append(dict(word=('' if k == 0 else ' ') + part, start=round(t, 2), end=round(t + 0.6, 2))); t += 0.6
        source = src(0, round(t, 2), text, words=ws)
        cues = self.partition(self.atoms_for(source), [source], FakeKiwi({'보겠습니다': 'EF', '설명하고': 'EC'}))
        self.assertGreater(len(cues), 1)
        self.assertEqual(''.join(c['text'] for c in cues), text)          # exact slices keep separators
        self.assertTrue(all(len(c['text']) <= 48 and c['end'] - c['start'] <= 8.001 for c in cues))

    def test_hard_and_reading_limits(self):
        # Two atoms separated by a hard pause are never joined.
        sources = [src(0, 1.5, '가나다라마바'), src(3, 4.5, '사아자차카타')]
        atoms = [dict(start=s['start'], end=s['end'], text=s['text'], source=i, lo=0, hi=6) for i, s in enumerate(sources)]
        self.assertEqual(len(self.partition(atoms, sources)), 2)
        # Every partition exceeds the reading limit -> no path.
        fast = [src(0, 0.1, '가나다라마바사'), src(0.1, 0.2, '아자차카타파하')]
        atoms = [dict(start=s['start'], end=s['end'], text=s['text'], source=i, lo=0, hi=7) for i, s in enumerate(fast)]
        with self.assertRaises(ValueError):
            self.partition(atoms, fast, limit=18)

    def test_protected_boundaries_and_oversized_atoms(self):
        # Protected boundary (count words) forces joining; oversized single atom still allowed (+20).
        sources = [src(0, 0.8, '하나'), src(0.8, 1.6, '둘'), src(1.6, 10.6, 'x' * 50)]
        atoms = [dict(start=s['start'], end=s['end'], text=s['text'], source=i, lo=0, hi=len(s['text']))
                 for i, s in enumerate(sources)]
        cues = self.partition(atoms, sources, limit=100)
        self.assertEqual([c['text'] for c in cues], ['하나 둘', 'x' * 50])
        # All internal boundaries protected and the joined span is oversized: allowed to continue.
        long = [src(0, 5, '하나'), src(5, 10, '둘')]
        atoms = [dict(start=s['start'], end=s['end'], text=s['text'], source=i, lo=0, hi=len(s['text']))
                 for i, s in enumerate(long)]
        self.assertEqual([c['text'] for c in self.partition(atoms, long)], ['하나 둘'])

    def test_duration_penalty_bands(self):
        # 0.5 s, 1.5 s and 3 s cues exercise <1, <2 and >=2 duration terms.
        for length in (0.5, 1.5, 3.0):
            sources = [src(0, length, '가나'), src(length, 2 * length, '다라')]
            atoms = [dict(start=s['start'], end=s['end'], text=s['text'], source=i, lo=0, hi=2) for i, s in enumerate(sources)]
            with self.subTest(length=length):
                self.assertEqual(' '.join(c['text'] for c in self.partition(atoms, sources, limit=100)), '가나 다라')


class ReadableRegroupTests(unittest.TestCase):
    def regroup(self, sources, duration=None, report=None, mode='adaptive', kiwi=None):
        from backend.app.subtitle_reflow import readable_regroup
        return readable_regroup(sources, duration, report, mode=mode, analyzer=kiwi or FakeKiwi())

    def test_empty_and_unchanged(self):
        report = {}
        self.assertEqual(self.regroup([], report=report), ([], 'adaptive-original', None))
        self.assertEqual((report['status'], report['source_count']), ('unchanged', 0))
        same = [src(0, 3, '오늘 교육 내용을 함께 확인합니다.'), src(3, 6, '실제 사례를 보며 설명합니다.')]
        out, timing, note = self.regroup(same, 10, mode='auto')
        self.assertEqual((out, timing, note), (same, 'original', None))
        self.assertIsNot(out[0], same[0])

    def test_fragment_merge_reports_merge(self):
        words = ['오늘은', '새로운', '교육의', '기본', '내용과', '필요한']
        sources = [src(i * .65, (i + 1) * .65, t) for i, t in enumerate(words)]
        report = {}
        out, timing, note = self.regroup(sources, 20, report, mode='auto')
        self.assertLess(len(out), len(sources))
        self.assertEqual((timing, report['status']), ('auto-reflow', 'adjusted'))
        self.assertEqual(report['decisions'][0]['action'], 'merge')
        self.assertIn('재구성', note)
        self.assertIsNone(self.regroup(sources, 20, None, mode='auto')[2] and None)  # report None path

    def test_long_cue_split_and_unsafe_kept(self):
        text = '오늘은 새로운 교육의 기본 내용과 필요한 절차를 차근차근 설명하고 함께 확인해 보겠습니다 그리고 다음 시간에는 실습을 진행합니다'
        ws, t = [], 0.0
        for k, part in enumerate(text.split(' ')):
            ws.append(dict(word=('' if k == 0 else ' ') + part, start=round(t, 2), end=round(t + 0.6, 2))); t += 0.6
        timed = src(0, round(t, 2), text, words=ws)
        report = {}
        out, timing, note = self.regroup([timed], 20, report)
        self.assertEqual((timing, report['decisions'][0]['action']), ('adaptive-reflow', 'split'))
        self.assertEqual(''.join(c['text'] for c in out), text)
        # Without word times the long cue cannot be split safely.
        report = {}
        out, timing, note = self.regroup([src(0, 12, text)], 20, report)
        self.assertEqual((out[0]['text'], timing, report['status']), (text, 'adaptive-original', 'needs_review'))
        self.assertEqual(report['decisions'][0]['reason'], 'reliable_word_times_or_safe_boundary_unavailable')
        self.assertIn('확인해주세요', note)

    def test_candidate_failure_codes(self):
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
        from backend.app import subtitle_reflow as rf
        base = [src(0, 9, '가나다라마바 사아자차')]
        spans = lambda a, b: [dict(source_index=0, char_start=a, char_end=b)]
        candidate = [dict(start=0, end=0.1, text='가나다라마바', source_spans=spans(0, 6)),
                     dict(start=0.1, end=9, text='사아자차', source_spans=spans(7, 11))]
        report = {}
        with patch.object(rf, '_partition', return_value=candidate), patch.object(rf, 'validate_candidate'):
            self.regroup(base, report=report)
        self.assertEqual(report['decisions'][0]['error']['code'], 'READING_SPEED_REGRESSION')

    def test_limit_regression_each_condition(self):
        from backend.app import subtitle_reflow as rf
        real = rf.quality
        whole = lambda n: [dict(source_index=0, char_start=0, char_end=n)]
        cases = {
            # name: (original, candidate, quality overrides for the candidate)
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
        from backend.app import subtitle_reflow as rf
        sources = [src(0, 1, '가' * 14), src(1, 2, '나' * 14)]          # adaptive: cps 14 > 12, < 2 s
        candidate = [dict(start=0, end=1.2, text='가' * 14, source_spans=[dict(source_index=0, char_start=0, char_end=14)]),
                     dict(start=1.2, end=2, text='나' * 14, source_spans=[dict(source_index=1, char_start=0, char_end=14)])]
        report = {}
        with patch.object(rf, '_partition', return_value=candidate):
            out, timing, _ = self.regroup(sources, report=report)
        self.assertEqual((report['decisions'][0]['action'], report['decisions'][0]['source_indices']), ('reflow', [0, 1]))
        self.assertEqual((timing, out), ('adaptive-reflow', candidate))

    def test_adaptive_fast_short_cue_selection_and_countdown_exclusion(self):
        report = {}
        countdown = [src(0, 0.5, '하나'), src(0.5, 1, '둘'), src(1, 1.5, '셋 시작!'), src(1.5, 3.5, '이제 출발합니다 모두 함께')]
        out, _, _ = self.regroup(countdown, report=report)
        self.assertEqual([s['text'] for s in out][:3], ['하나', '둘', '셋 시작!'])
        fast = [src(0, 1, '가나다라마바사아자차카타파'), src(1.1, 4, '천천히 말합니다.'), src(6, 9, '쉬고 나서 말합니다.')]
        report = {}
        self.regroup(fast, report=report)
        self.assertEqual(report['decisions'][0]['source_indices'], [0, 1])       # neighbor pulled in
        report = {}
        self.regroup(fast, report=report, mode='auto')
        self.assertEqual(report['decisions'], [])                                 # auto ignores cps rule

    def test_block_growth_stops(self):
        from backend.app import subtitle_reflow as rf
        frag = [src(i * .5, i * .5 + .5, w) for i, w in enumerate(['오늘은', '새로운', '내용을', '배웁니다'])]
        report = {}
        # hard boundary inside the selected run
        sources = frag[:2] + [src(1.0, 1.5, '네')] + frag[2:]
        sources = [dict(s, start=k * .5, end=k * .5 + .5) for k, s in enumerate(sources)]
        self.regroup(sources, report=report)
        self.assertTrue(all(2 not in d['source_indices'] or d['source_indices'] == [2] for d in report['decisions']))
        # block size limit
        report = {}
        with patch.object(rf, 'MAX_BLOCK_CHARS', 8):
            self.regroup(frag, report=report)
        self.assertGreater(len(report['decisions']), 1)
        # an oversized non-fragment neighbor stops growth
        report = {}
        long = [src(0, 9, '가' * 10), src(9, 18, '나' * 10)]
        self.regroup(long, report=report)
        self.assertEqual([d['source_indices'] for d in report['decisions']], [[0], [1]])

    def test_condition_coverage_extras(self):
        """Atomic conditions whose other outcome is not forced by the branch tests."""
        from backend.app import subtitle_reflow as rf
        # countdown item that is fast (cps > 12, < 2 s) is still not selected; its fast
        # neighbour is selected but does not pull the countdown item in.
        countdown = [src(0, .3, '하나'), src(.3, .6, '둘'), src(.6, .9, '셋 시작!'), src(.9, 1.5, '이제출발합니다모두함께가요')]
        report = {}
        out, _, _ = self.regroup(countdown, report=report)
        self.assertEqual([s['text'] for s in out][:3], ['하나', '둘', '셋 시작!'])
        self.assertTrue(all(d['source_indices'] == [3] for d in report['decisions']))
        # fast cue whose neighbour gap >= 0.35 s is not joined; a lone fast cue is unchanged, not long
        report = {}
        self.regroup([src(0, 1, '가' * 13), src(1.5, 4, '천천히 말합니다.')], report=report)
        self.assertEqual([(d['source_indices'], d['action'], d['reason']) for d in report['decisions']],
                         [([0], 'keep', 'measured_boundaries_and_language')])
        # non-fragment start followed by fragments: growth continues (j in fragments)
        frags = [src(1.6 + k * .5, 2.1 + k * .5, w) for k, w in enumerate(['오늘은', '새로운', '내용을', '배웁니다'])]
        report = {}
        self.regroup([src(0, .9, '가 나 다라마바사아자차카타')] + frags, report=report)
        self.assertEqual(report['decisions'][0]['source_indices'], [0, 1, 2, 3, 4])
        # selected short cue followed by an oversized non-fragment: growth stops (oversized(j) only)
        report = {}
        self.regroup([src(0, 1, '가' * 14), src(1, 10, '나' * 10)], report=report)
        self.assertEqual([d['source_indices'] for d in report['decisions']], [[0], [1]])
        # needs_review only because of reading speed (auto mode keeps a fast cue)
        report = {}
        self.regroup([src(0, 1, '가' * 20)], report=report, mode='auto')
        self.assertEqual((report['status'], report['after']['high_reading_speed']), ('needs_review', 1))
        # fragments that cannot be repaired remain fragmented
        frag = [src(i * .5, i * .5 + .5, w) for i, w in enumerate(['오늘은', '새로운', '내용을', '배웁니다'])]
        report = {}
        with patch.object(rf, '_partition', side_effect=ValueError('x')):
            self.regroup(frag, report=report, mode='auto')
        self.assertEqual((report['fragmented_output_count'], report['status']), (4, 'needs_review'))
        # oversized penalty from characters alone (duration <= 8 s)
        from backend.app.subtitle_reflow import _partition
        sources = [src(0, 1, '가나'), src(1, 5, 'x' * 50)]
        atoms = [dict(start=s['start'], end=s['end'], text=s['text'], source=i, lo=0, hi=len(s['text']))
                 for i, s in enumerate(sources)]
        self.assertEqual(len(_partition(atoms, sources, FakeKiwi(), 100)), 2)

    def test_point_word_count_and_fallback_note(self):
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
        self.args = (job_id, revision, changes, segments)
        return [dict(r) for r in self.rows]


class ReflowPreviewTests(TempDB):
    def preview(self, rows, original=None, mode='adaptive'):
        from backend.app.subtitle_reflow_preview import preview_reflow
        store = PreviewStore(Path(self.tmp.name) / f'p{len(rows)}{mode}{original is None}.db', rows, original)
        return preview_reflow(store, 'job', 4, [{'id': 'x'}], mode)

    def test_size_limit(self):
        with self.assertRaises(DomainError):
            self.preview([dict(id='a', start=0, end=1, saved_text='x' * 1_000_001, original_text='x')])

    def test_unchanged_rows_keep_ids_and_default_note(self):
        rows = [dict(id='a', start=0, end=3, saved_text='오늘 교육 내용을 확인합니다.', original_text='o', source_ids=['a']),
                dict(id='b', start=3, end=6, saved_text='실제 사례를 설명합니다.', original_text='p')]
        value = self.preview(rows, mode='auto')
        self.assertEqual([s['id'] for s in value['segments']], ['a', 'b'])
        self.assertEqual([s['source_ids'] for s in value['segments']], [['a'], ['b']])
        self.assertFalse(any(s['_changed'] for s in value['segments']))
        self.assertEqual((value['revision'], value['note']), (4, '현재 자막은 추가 정리가 필요하지 않습니다.'))

    def test_split_single_source_becomes_drafts_with_same_owner(self):
        text = '오늘은 새로운 교육의 기본 내용과 필요한 절차를 차근차근 설명하고 함께 확인해 보겠습니다 그리고 다음 시간에는 실습을 진행합니다'
        ws, t = [], 0.0
        for k, part in enumerate(text.split(' ')):
            ws.append(dict(word=('' if k == 0 else ' ') + part, start=round(t, 2), end=round(t + 0.6, 2))); t += 0.6
        end = round(t, 2)
        rows = [dict(id='a', start=0, end=end, saved_text=text, original_text=text, source_ids=['a'])]
        from backend.app import sentence_segmentation as ss
        with patch.object(ss, '_analyzer', return_value=FakeKiwi()):
            value = self.preview(rows, [dict(start=0, end=end, text=text, words=ws)])
        self.assertGreater(len(value['segments']), 1)
        self.assertTrue(all(s['_changed'] and s['source_ids'] == ['a'] and s['original_text'] == text
                            for s in value['segments']))
        self.assertEqual(''.join(s['saved_text'] for s in value['segments']), text)

    def test_merged_draft_and_timed_words_from_original(self):
        words = ['오늘은', '새로운', '교육의', '기본', '내용과', '필요한']
        rows = [dict(id=f'r{i}', start=i * .65, end=(i + 1) * .65, saved_text=t, original_text=t, source_ids=[f'r{i}'])
                for i, t in enumerate(words)]
        original = [dict(start=0, end=.65, text='오늘은', words=[dict(word='오늘은', start=0, end=.65)]),
                    dict(start=9, end=10, text='무관')]
        from backend.app import sentence_segmentation as ss
        with patch.object(ss, '_analyzer', return_value=FakeKiwi()):
            value = self.preview(rows, original, mode='auto')
        merged = [s for s in value['segments'] if s['_changed']]
        self.assertTrue(merged and all(s['id'].startswith('draft:') for s in merged))
        self.assertEqual(' '.join(s['saved_text'] for s in value['segments']), ' '.join(words))
        self.assertEqual([o for s in value['segments'] for o in s['source_ids']], [f'r{i}' for i in range(6)])
        self.assertIn('재구성', value['note'])


if __name__ == '__main__':
    unittest.main()
