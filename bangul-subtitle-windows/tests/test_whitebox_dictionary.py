"""용어 사전·사전 검토·사전 학습의 화이트박스(기본 경로·분기·조건) 검사.

- 대상: term_dictionary(CSV 읽기·검증·추가), korean_review(사전 검토), dictionary_learning(후보·등록).
- 임시 CSV 와 임시 SQLite 만 쓴다. 사용자 사전·DB 는 건드리지 않는다.
- 결함 회귀: W10(첫 저장이 구조 변경), W11(등록된 오인식 표현으로 바꾸는 후보), W12(연쇄 쌍 충돌 409),
  W13(읽는 사이 CSV 변경 409), W14(없는·휴지통 영상 404/410), W15(CSV 따옴표 오류 행 번호).
"""
from pathlib import Path
import hashlib
import os
import tempfile
import unicodedata
import unittest
import uuid
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import term_dictionary as td
from backend.app.config import Settings
from backend.app.dictionary_learning import DictionaryLearning, extract_pairs
from backend.app.errors import DomainError
from backend.app.korean_review import KoreanReview, comparison_text
from backend.app.main import create_app
from backend.app.term_dictionary import TermDictionary

HEADER = 'incorrect,correct\r\n'
BOM = b'\xef\xbb\xbf'


class Item:
    def __init__(self, id, text):
        self.id, self.text = id, text


class TempDir(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.csv = self.root / 'terms.csv'

    def write(self, text, bom=True):
        self.csv.write_bytes((BOM if bom else b'') + text.encode('utf-8'))
        return self.csv

    def terms(self, rows=(), bom=True):
        self.write(HEADER + ''.join(f'{a},{b}\r\n' for a, b in rows), bom)
        return TermDictionary(self.csv)

    def fails(self, dictionary, fragment, status=503):
        with self.assertRaises(DomainError) as caught:
            dictionary.load()
        self.assertEqual(caught.exception.status, status)
        self.assertIn(fragment, str(caught.exception))
        return str(caught.exception)


class TermDictionaryLoadTests(TempDir):
    def test_default_path_and_digest_cache(self):
        self.assertEqual(TermDictionary().path, td.DEFAULT_PATH)
        terms = self.terms([('타자마', '파자마')])
        digest = terms.load()
        self.assertEqual(digest, hashlib.sha256(self.csv.read_bytes()).hexdigest())
        self.assertEqual([entry[0] for entry in terms.entries], ['파자마'])
        with patch.object(td.csv, 'DictReader', side_effect=AssertionError('reparsed')):
            self.assertEqual(terms.load(), digest)  # unchanged bytes: early return

    def test_missing_file_and_directory_are_access_errors(self):
        self.fails(TermDictionary(self.root / 'absent.csv'), '파일 접근 또는 UTF-8')
        self.fails(TermDictionary(self.root), '파일 접근 또는 UTF-8')

    def test_size_limit_boundary(self):
        self.csv.write_bytes(b'x\n' * (512 * 1024))  # exactly 1MiB passes the size gate
        self.fails(TermDictionary(self.csv), '첫 행은')
        self.csv.write_bytes(b'x\n' * (512 * 1024) + b'x')
        self.fails(TermDictionary(self.csv), '1MiB')

    def test_encoding_bom_and_header(self):
        self.csv.write_bytes((HEADER + '타자마,파자마\r\n').encode('cp949'))
        self.fails(TermDictionary(self.csv), 'UTF-8 인코딩')
        self.csv.write_bytes((HEADER + 'a,b\r\n').encode('utf-16'))
        self.fails(TermDictionary(self.csv), 'UTF-8 인코딩')
        self.assertTrue(self.terms([('ab', 'cd')], bom=False).load())
        self.assertTrue(self.terms([('ab', 'cd')], bom=True).load())
        for header in ('', 'correct,incorrect\r\n', 'incorrect, correct\r\n', 'incorrect,correct,\r\n', 'incorrect\r\n'):
            self.write(header + 'a,b\r\n')
            self.fails(TermDictionary(self.csv), '첫 행은 incorrect,correct')

    def test_header_only_and_blank_lines(self):
        terms = self.terms()
        terms.load()
        self.assertEqual(terms.entries, [])
        self.write(HEADER + '\r\n타자마,파자마\r\n\r\n')
        terms = TermDictionary(self.csv)
        terms.load()
        self.assertEqual(len(terms.entries), 1)

    def test_csv_quote_error_reports_line(self):
        # Regression D6: csv line_num excludes the line being parsed, so the
        # message pointed at the previous (valid) line.
        self.write(HEADER + 'ab,cd\r\n"ef"gh,ij\r\n')
        message = self.fails(TermDictionary(self.csv), '3행의 따옴표')
        self.assertIn('terms.csv', message)
        self.write(HEADER + 'ab,cd\r\n"multi\r\nline",xy\r\n"ef"gh,ij\r\n')
        self.fails(TermDictionary(self.csv), '5행의 따옴표')
        self.write('"inc"x,correct\r\n')
        self.fails(TermDictionary(self.csv), '1행의 따옴표')
        self.write(HEADER + 'ab,"unterminated\r\n')
        self.fails(TermDictionary(self.csv), '2행의 따옴표')
        self.write(HEADER + 'ab,' + 'c' * 131073 + '\r\n')  # csv field size limit
        self.fails(TermDictionary(self.csv), '2행의 따옴표')

    def test_column_count(self):
        self.write(HEADER + 'ab,cd,ef\r\n')
        self.fails(TermDictionary(self.csv), '2행의 컬럼 개수')
        self.write(HEADER + 'ab\r\n')
        self.fails(TermDictionary(self.csv), '2행의 컬럼 개수')

    def test_row_limit_boundary(self):
        rows = [(f'w{i}', f'c{i}') for i in range(10000)]
        terms = self.terms(rows)
        terms.load()
        self.assertEqual(len(terms.entries), 10000)
        self.terms(rows + [('w10000', 'c10000')])
        self.fails(TermDictionary(self.csv), '최대 10,000행')

    def test_correct_field_conditions(self):
        cases = [' ', ' 파자마', '파자마 ', '"파\n자마"', '"파\r자마"', 'x' * 101]
        for correct in cases:
            self.write(HEADER + f'타자마,{correct}\r\n')
            self.fails(TermDictionary(self.csv), '1번 항목의 표현')
        self.terms([('타자마', 'x' * 100)]).load()

    def test_incorrect_field_conditions(self):
        cases = ['', ' ', ' 타자마', '타자마 ', '"타\n자마"', '"타\r자마"', 'y' * 101, '파자마']
        for wrong in cases:
            self.write(HEADER + f'{wrong},파자마\r\n')
            self.fails(TermDictionary(self.csv), '1번 항목의 incorrect는')
        self.terms([('y' * 100, '파자마')]).load()

    def test_duplicate_and_chain_conflict(self):
        self.terms([('ab', 'cd'), ('ef', 'gh'), ('ab', 'gh')])
        self.fails(TermDictionary(self.csv), '3번 항목에 중복된')
        self.terms([('ab', 'cd'), ('cd', 'ef')])
        self.fails(TermDictionary(self.csv), '충돌')
        terms = self.terms([('ab', 'cd'), ('ef', 'cd')])  # many-to-one is allowed
        terms.load()
        self.assertEqual(len(terms.entries), 2)

    def test_failed_reload_keeps_last_good_entries(self):
        terms = self.terms([('ab', 'cd')])
        digest = terms.load()
        entries = terms.entries
        self.write(HEADER + 'ab\r\n')
        self.fails(terms, '컬럼 개수')
        self.assertEqual((terms.digest, terms.entries), (digest, entries))


class TermDictionaryInspectTests(TempDir):
    def test_boundaries_particles_and_offsets(self):
        terms = self.terms([('타자마', '파자마'), ('HR 디본관', 'HRD 본관')])
        terms.load()
        def spans(text):
            return [(i['start'], i['end'], i['suggestion']) for i in terms.inspect(text)[0]]
        self.assertEqual(spans('타자마'), [(0, 3, '파자마')])
        self.assertEqual(spans('타자마를 입고'), [(0, 3, '파자마')])  # particle is lookahead only
        self.assertEqual(spans('새 타자마.'), [(2, 5, '파자마')])
        self.assertEqual(spans('타자마에서'), [(0, 3, '파자마')])
        self.assertEqual(spans('타자마켓'), [])
        self.assertEqual(spans('큰타자마'), [])
        self.assertEqual(spans('타자마에서도'), [])  # particle must itself end the word
        self.assertEqual(spans('타자마 타자마'), [(0, 3, '파자마'), (4, 7, '파자마')])
        self.assertEqual(spans('HR 디본관에'), [(0, 6, 'HRD 본관')])
        issues, protected = terms.inspect('😀타자마')
        self.assertEqual(protected, [(1, 4)])
        self.assertEqual(issues[0]['change'], {'start': 1, 'end': 4, 'replacement': '파자마', 'operation': 'replace'})
        self.assertEqual((issues[0]['source'], issues[0]['detail']), ('dictionary', ''))

    def test_regex_metacharacters_are_literal(self):
        terms = self.terms([('a.b', 'acb')])
        terms.load()
        self.assertEqual(terms.inspect('axb')[0], [])
        self.assertEqual(len(terms.inspect('a.b')[0]), 1)

    def test_empty_dictionary(self):
        self.assertEqual(TermDictionary(self.csv).inspect('아무 문장'), ([], []))


class AppendPairsTests(TempDir):
    def setUp(self):
        super().setUp()
        self.terms_obj = self.terms([('ab', 'cd')])
        self.version = self.terms_obj.load()
        self.original = self.csv.read_bytes()

    def backups(self):
        folder = self.root / 'backups'
        return sorted(folder.iterdir()) if folder.exists() else []

    def leftovers(self):
        return list(self.root.glob('.terms-*.tmp'))

    def test_already_present_is_idempotent_even_with_stale_version(self):
        self.assertEqual(self.terms_obj.append_pairs([('ab', 'cd')], 'stale'), {'added': 0, 'already_present': 1})
        self.assertEqual(self.csv.read_bytes(), self.original)
        self.assertEqual(self.backups(), [])

    def test_stale_expected_version(self):
        with self.assertRaises(DomainError) as caught:
            self.terms_obj.append_pairs([('ef', 'gh')], '0' * 64)
        self.assertEqual(caught.exception.status, 409)
        self.assertEqual(self.csv.read_bytes(), self.original)

    def test_existing_mapping_with_other_correction(self):
        with self.assertRaises(DomainError) as caught:
            self.terms_obj.append_pairs([('ab', 'zz')], self.version)
        self.assertEqual(caught.exception.status, 409)
        self.assertIn('다른 교정어', str(caught.exception))

    def test_success_appends_backs_up_and_reloads(self):
        result = self.terms_obj.append_pairs([('ab', 'cd'), ('ef', 'gh')], self.version)
        self.assertEqual(result, {'added': 1, 'already_present': 1})
        self.assertEqual(self.csv.read_bytes(), self.original + b'ef,gh\r\n')
        self.assertIsNone(self.terms_obj.digest)
        backups = self.backups()
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), self.original)
        self.assertEqual(self.leftovers(), [])
        self.terms_obj.load()
        self.assertEqual({e[0] for e in self.terms_obj.entries}, {'cd', 'gh'})

    def test_bom_added_and_missing_newline_completed(self):
        self.csv.write_bytes(b'incorrect,correct\r\nab,cd')
        terms = TermDictionary(self.csv)
        terms.append_pairs([('ef', 'gh')], terms.load())
        self.assertEqual(self.csv.read_bytes(), BOM + b'incorrect,correct\r\nab,cd\r\nef,gh\r\n')
        for ending in (b'\n', b'\r'):
            self.csv.write_bytes(BOM + b'incorrect,correct\r\nab,cd' + ending)
            terms = TermDictionary(self.csv)
            terms.append_pairs([('ef', 'gh')], terms.load())
            self.assertEqual(self.csv.read_bytes(), BOM + b'incorrect,correct\r\nab,cd' + ending + b'ef,gh\r\n')

    def test_unicode_values_round_trip(self):
        self.terms_obj.append_pairs([('타자마', '파자마')], self.version)
        terms = TermDictionary(self.csv)
        terms.load()
        self.assertEqual(len(terms.inspect('타자마를')[0]), 1)

    def test_merged_csv_conflict_is_409_without_temp_name(self):
        # Regression D3: a selected pair whose correction is a registered
        # misrecognition used to surface as 503 naming the temporary file.
        with self.assertRaises(DomainError) as caught:
            self.terms_obj.append_pairs([('xy', 'ab')], self.version)
        self.assertEqual(caught.exception.status, 409)
        self.assertNotIn('.tmp', str(caught.exception))
        self.assertIn('terms.csv', str(caught.exception))
        self.assertEqual(self.csv.read_bytes(), self.original)
        self.assertEqual((self.leftovers(), self.backups()), ([], []))

    def test_read_failure_after_load(self):
        with patch.object(Path, 'read_bytes', side_effect=PermissionError):
            with self.assertRaises(DomainError) as caught:
                self.terms_obj.append_pairs([('ef', 'gh')], self.version)
        self.assertEqual(caught.exception.status, 503)
        self.assertIn('읽지 못했습니다', str(caught.exception))

    def test_file_replaced_between_load_and_read_is_conflict(self):
        # Regression D4: bytes read after load() were parsed before the
        # version check, so an invalid concurrent edit raised KeyError (500).
        real = Path.read_bytes
        def changed(path):
            return b'other,header\r\nx,y\r\n' if path == self.csv else real(path)
        with patch.object(Path, 'read_bytes', changed):
            with self.assertRaises(DomainError) as caught:
                self.terms_obj.append_pairs([('ab', 'cd')], self.version)
        self.assertEqual(caught.exception.status, 409)

    def test_external_edit_during_write_is_preserved(self):
        real = uuid.uuid4
        def edit():
            self.csv.write_bytes(self.original + b'kl,mn\r\n')
            return real()
        with patch.object(td.uuid, 'uuid4', edit):
            with self.assertRaises(DomainError) as caught:
                self.terms_obj.append_pairs([('ef', 'gh')], self.version)
        self.assertEqual(caught.exception.status, 409)
        self.assertEqual(self.csv.read_bytes(), self.original + b'kl,mn\r\n')
        self.assertEqual(self.leftovers(), [])

    def test_temporary_file_creation_failure(self):
        with patch.object(td.tempfile, 'NamedTemporaryFile', side_effect=OSError):
            with self.assertRaises(DomainError) as caught:
                self.terms_obj.append_pairs([('ef', 'gh')], self.version)
        self.assertEqual(caught.exception.status, 503)
        self.assertIn('디스크 공간', str(caught.exception))
        self.assertEqual(self.csv.read_bytes(), self.original)

    def test_replace_failure_cleans_temporary_even_if_unlink_fails(self):
        with patch.object(td.os, 'replace', side_effect=PermissionError):
            with self.assertRaises(DomainError) as caught:
                self.terms_obj.append_pairs([('ef', 'gh')], self.version)
        self.assertEqual(caught.exception.status, 503)
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(self.csv.read_bytes(), self.original)
        with patch.object(td.os, 'replace', side_effect=PermissionError), \
                patch.object(Path, 'unlink', side_effect=PermissionError):
            with self.assertRaises(DomainError) as caught:
                self.terms_obj.append_pairs([('ef', 'gh')], self.version)
        self.assertEqual(caught.exception.status, 503)  # unlink OSError is swallowed
        for leftover in self.leftovers():
            os.remove(leftover)


class ComparisonTextTests(unittest.TestCase):
    def test_normalizes_only_for_comparison(self):
        nfd = unicodedata.normalize('NFD', '가나')
        self.assertEqual(comparison_text(nfd), '가나')
        self.assertEqual(comparison_text('﻿ 가​나⁠ \t\n다 '), '가나 다')
        self.assertEqual(comparison_text(''), '')


class KoreanReviewTests(TempDir):
    def review(self, rows=(('타자마', '파자마'),)):
        self.terms(rows)
        return KoreanReview(str(self.csv))

    def test_constructor_paths(self):
        self.assertEqual(KoreanReview().dictionary.path, td.DEFAULT_PATH)
        self.assertEqual(KoreanReview('').dictionary.path, td.DEFAULT_PATH)
        self.assertEqual(KoreanReview(str(self.csv)).dictionary.path, self.csv)

    def test_review_result_shape_and_utf16_offsets(self):
        review = self.review()
        result = review.review([Item('a', '😀 타자마를'), Item('b', '정상 문장')])
        self.assertEqual((result['engine'], result['advisory']), ('term_dictionary', True))
        self.assertEqual(result['dictionary_version'], review.dictionary.digest)
        issue = result['items'][0]['issues'][0]
        self.assertEqual((issue['start'], issue['end'], issue['original']), (3, 6, '타자마'))
        self.assertEqual((issue['change']['start'], issue['change']['end']), (3, 6))
        self.assertEqual(result['items'][1], {'id': 'b', 'text': '정상 문장', 'issues': []})
        self.assertFalse(review.lock.locked())

    def test_busy_lock(self):
        review = self.review()
        review.lock.acquire()
        try:
            with self.assertRaises(DomainError) as caught:
                review.review([Item('a', '타자마')])
            self.assertEqual(caught.exception.status, 429)
        finally:
            review.lock.release()

    def test_dictionary_errors_pass_through_and_release_lock(self):
        review = KoreanReview(str(self.root / 'absent.csv'))
        with self.assertRaises(DomainError) as caught:
            review.review([Item('a', '타자마')])
        self.assertEqual(caught.exception.status, 503)
        self.assertIn('absent.csv', str(caught.exception))
        self.assertFalse(review.lock.locked())

    def test_unexpected_errors_become_503(self):
        review = self.review()
        with patch.object(review, 'analyze', side_effect=RuntimeError('boom')):
            with self.assertRaises(DomainError) as caught:
                review.review([Item('a', '타자마')])
        self.assertEqual(caught.exception.status, 503)
        self.assertNotIn('boom', str(caught.exception))
        self.assertFalse(review.lock.locked())

    def test_cache_hit_lru_eviction_and_version_invalidation(self):
        review = self.review()
        review.review([Item('a', '타자마')])
        with patch.object(review, 'analyze', side_effect=AssertionError('cache miss')):
            self.assertEqual(len(review.review([Item('a', '타자마'), Item('b', '타자마')])['items']), 2)
        review.review([Item(str(i), f'문장 {i}') for i in range(8)])
        for start in range(0, 128, 8):
            review.review([Item(str(i), f'채움 {i}') for i in range(start, start + 8)])
        self.assertEqual(len(review.cache), 128)
        self.assertNotIn('타자마', review.cache)  # least recently used was evicted
        self.assertIn('채움 127', review.cache)
        self.terms([('타자마', '파자마'), ('ab', 'cd')])
        review.review([Item('a', 'ab')])
        self.assertEqual(list(review.cache), ['ab'])  # new CSV version clears the cache

    def test_recent_use_moves_to_end(self):
        review = self.review()
        review.review([Item('a', 'first'), Item('b', 'second')])
        review.review([Item('a', 'first')])
        self.assertEqual(list(review.cache), ['second', 'first'])

    def test_analyze_skips_visually_identical_and_sorts(self):
        nfd = unicodedata.normalize('NFD', '가나')
        review = self.review([('가나', nfd), ('다라', '마바')])
        review.dictionary.load()
        self.assertEqual(review.analyze('가나 다라'), review.analyze('가나 다라'))
        issues = review.analyze('다라 가나 다라')
        self.assertEqual([(i['start'], i['suggestion']) for i in issues], [(0, '마바'), (6, '마바')])

    def test_analyze_defensive_filters(self):
        review = self.review()
        fake = [{'start': 2, 'end': 2, 'suggestion': 'x', 'change': {'start': 2, 'end': 2}},
                {'start': -1, 'end': 1, 'suggestion': 'x', 'change': {'start': -1, 'end': 1}},
                {'start': 0, 'end': 9, 'suggestion': 'x', 'change': {'start': 0, 'end': 9}},
                {'start': 0, 'end': 1, 'suggestion': 'x', 'change': {'start': 0, 'end': 1}},
                {'start': 0, 'end': 1, 'suggestion': 'x', 'change': {'start': 0, 'end': 1}}]
        with patch.object(review.dictionary, 'inspect', return_value=(fake, [])):
            self.assertEqual([(i['start'], i['end']) for i in review.analyze('abc')], [(0, 1)])


class ExtractPairsTests(unittest.TestCase):
    def test_unchanged_and_length_limits(self):
        self.assertEqual(extract_pairs('타자마', '타자마'), [])
        self.assertEqual(extract_pairs('타자마 ' + 'x' * 1996, '파자마 ' + 'x' * 1996), [('타자마', '파자마')])
        self.assertEqual(extract_pairs('타자마 ' + 'x' * 1997, '파자마 ' + 'x' * 1996), [])
        self.assertEqual(extract_pairs('타자마 ' + 'x' * 1996, '파자마 ' + 'x' * 1997), [])

    def test_only_short_replacements(self):
        self.assertEqual(extract_pairs('가 나', '가 나 다라'), [])  # insert
        self.assertEqual(extract_pairs('가 나 다라', '가 나'), [])  # delete
        self.assertEqual(extract_pairs('AB CD EF GH', 'AX CX EX GX'), [])  # 4 words
        self.assertEqual(extract_pairs('AB CD EF', 'AX CX EX'), [('AB CD EF', 'AX CX EX')])

    def test_multiword_requires_latin_on_both_sides(self):
        self.assertEqual(extract_pairs('HR 디본관', 'HRD 본관'), [('HR 디본관', 'HRD 본관')])
        self.assertEqual(extract_pairs('가나 다라', '마바 사아'), [])
        self.assertEqual(extract_pairs('HR 디본관', '본관 건물'), [])
        self.assertEqual(extract_pairs('본관 건물', 'HR 본관'), [])

    def test_suffix_stripping(self):
        self.assertEqual(extract_pairs('타자마를', '파자마를'), [('타자마', '파자마')])
        self.assertEqual(extract_pairs('타자마에서는', '파자마에서는'), [('타자마', '파자마')])
        self.assertEqual(extract_pairs('가를', '나를'), [('가를', '나를')])  # stem too short
        self.assertEqual(extract_pairs('가나를', '다를'), [('가나를', '다를')])
        self.assertEqual(extract_pairs('타자마를', '파자마가'), [('타자마를', '파자마가')])
        self.assertEqual(extract_pairs('타자마', '파자마를'), [('타자마', '파자마를')])

    def test_token_filters(self):
        self.assertEqual(extract_pairs('"타자마",', '파자마.'), [('타자마', '파자마')])
        self.assertEqual(extract_pairs('가 나', '다 나'), [])  # one character
        self.assertEqual(extract_pairs('타자마', '파'), [])
        self.assertEqual(extract_pairs('가' * 61, '나' * 61), [])
        self.assertEqual(extract_pairs('가' * 60, '나' * 60), [('가' * 60, '나' * 60)])
        self.assertEqual(extract_pairs('타자마', '나' * 61), [])
        self.assertEqual(extract_pairs('타자#마', '파자마'), [])
        self.assertEqual(extract_pairs('타자마', '파자#마'), [])
        self.assertEqual(extract_pairs('123', '파자마'), [])
        self.assertEqual(extract_pairs('타자마', '456'), [])
        self.assertEqual(extract_pairs('A_1-b', 'A_2-b'), [('A_1-b', 'A_2-b')])

    def test_same_after_normalization_is_not_learned(self):
        nfd = unicodedata.normalize('NFD', '타자마')
        self.assertEqual(extract_pairs('타자마', nfd), [])
        self.assertEqual(extract_pairs('HR 본관 가', 'HR본관 가'), [])  # spacing only


class AppTestCase(TempDir):
    def setUp(self):
        super().setUp()
        self.terms([('타자기', '타이핑')])
        env = patch.dict(os.environ, {'SUBTITLE_TERM_DICTIONARY': str(self.csv)})
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(create_app(Settings(root=self.root / 'ws'), model_factory=lambda _: None))
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))
        self.store = self.client.app.state.store
        self.headers = {'X-Workspace-Token': self.client.get('/api/config').json()['token']}

    def completed(self, texts):
        source = self.root / f'{uuid.uuid4().hex}.mp4'
        source.write_bytes(b'synthetic')
        jid = uuid.uuid4().hex
        bid = self.store.register([dict(id=jid, name=source.name, relative_path=source.name, path=source,
                                        digest='a' * 64, duration=10 * len(texts))])
        self.store.start(bid, 'turbo', interval_seconds=10)
        self.store.complete(jid, [dict(start=10 * i, end=10 * i + 4, text=t) for i, t in enumerate(texts)])
        self.store.finish_batch(bid)
        self.assertEqual([r['saved_text'] for r in self.store.segments(jid)], list(texts))
        return bid, jid

    def rows(self, jid):
        return self.client.get(f'/api/videos/{jid}/subtitles', headers=self.headers).json()['segments']

    def save(self, jid, texts, revision):
        rows = self.rows(jid)
        response = self.client.put(f'/api/videos/{jid}/subtitles', headers=self.headers, json=dict(
            revision=revision, changes=[dict(id=r['id'], text=t) for r, t in zip(rows, texts)]))
        self.assertEqual(response.status_code, 200, response.text)

    def save_structure(self, jid, revision, edit):
        rows = [dict(id=r['id'], text=r['saved_text'], start=r['start'], end=r['end'],
                     source_ids=r.get('source_ids', [r['id']])) for r in self.rows(jid)]
        rows = edit(rows)
        response = self.client.put(f'/api/videos/{jid}/subtitles', headers=self.headers,
                                   json=dict(revision=revision, changes=[], segments=rows))
        self.assertEqual(response.status_code, 200, response.text)

    def candidates(self, jid, revision, excluded=()):
        return self.client.post(f'/api/videos/{jid}/dictionary-candidates', headers=self.headers, json=dict(
            revision=revision, excluded_pairs=[dict(incorrect=a, correct=b) for a, b in excluded]))

    def pairs(self, jid, revision, excluded=()):
        response = self.candidates(jid, revision, excluded)
        self.assertEqual(response.status_code, 200, response.text)
        return [(c['incorrect'], c['correct']) for c in response.json()['candidates']]

    def register(self, jid, revision, pairs, version=None, excluded=()):
        version = version or self.candidates(jid, revision).json()['dictionary_version']
        return self.client.post(f'/api/videos/{jid}/dictionary-register', headers=self.headers, json=dict(
            revision=revision, dictionary_version=version, excluded_pairs=[dict(incorrect=a, correct=b) for a, b in excluded],
            pairs=[dict(incorrect=a, correct=b) for a, b in pairs]))


class SavedEditsTests(AppTestCase):
    def test_text_save_revision_one_and_two(self):
        _, jid = self.completed(['타자마를 입었다', 'HR 디본관 가요', '그대로'])
        self.save(jid, ['파자마를 입었다', 'HR 디본관 가요', '그대로'], 0)
        candidates = self.candidates(jid, 1).json()
        self.assertEqual(candidates['candidates'], [{'incorrect': '타자마', 'correct': '파자마',
                                                     'before': '타자마를 입었다', 'after': '파자마를 입었다'}])
        self.assertEqual((candidates['revision'], candidates['omitted']), (1, 0))
        self.save(jid, ['파자마를 입었다', 'HRD 본관 가요', '그대로'], 1)
        self.assertEqual(self.pairs(jid, 2), [('HR 디본관', 'HRD 본관')])  # compares with revision 1 only

    def test_job_state_and_revision_guards(self):
        _, jid = self.completed(['타자마를 입었다'])
        self.assertEqual(self.candidates(jid, 1).status_code, 409)  # stale revision (job at 0)
        learning = DictionaryLearning(KoreanReview(str(self.csv)))
        with self.assertRaises(DomainError) as caught:
            learning.saved_edits(self.store, jid, 0, set())  # revision < 1 while job revision is 0
        self.assertEqual(caught.exception.status, 409)
        with self.store.connection() as db:
            db.execute("UPDATE jobs SET state='failed' WHERE id=?", (jid,))
        with self.assertRaises(DomainError) as caught:
            learning.saved_edits(self.store, jid, 0, set())
        self.assertEqual(caught.exception.status, 409)

    def test_unknown_and_trashed_jobs(self):
        # Regression D5: missing jobs were 409 and trashed jobs stayed usable.
        self.assertEqual(self.candidates('0' * 32, 1).status_code, 404)
        bid, jid = self.completed(['타자마를 입었다'])
        self.save(jid, ['파자마를 입었다'], 0)
        response = self.client.post('/api/history', headers=self.headers,
                                    json=dict(action='delete', batch_ids=[bid], confirm=True))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.candidates(jid, 1).status_code, 410)
        self.assertEqual(self.register(jid, 1, [('타자마', '파자마')], version='0' * 64).status_code, 410)

    def test_missing_previous_revision(self):
        _, jid = self.completed(['타자마를 입었다'])
        self.save(jid, ['파자마를 입었다'], 0)
        self.save(jid, ['파자마를 입는다'], 1)
        with self.store.connection() as db:
            db.execute('DELETE FROM revisions WHERE job_id=? AND revision=1', (jid,))
        response = self.candidates(jid, 2)
        self.assertEqual(response.status_code, 409)
        self.assertIn('이전 저장본', response.json()['detail'])

    def test_structural_rows_only_learn_unchanged_structure(self):
        _, jid = self.completed(['타자마를 입었다', '바뀐 시각 가방', '분할 대상 사과', '새 초안'])
        self.save(jid, ['타자마를 입었다', '바뀐 시각 가방', '분할 대상 사과', '새 초안'], 0)  # rev 1 plain
        def edit(rows):
            rows[0]['text'] = '파자마를 입었다'           # unchanged structure: learned
            rows[1]['text'] = '바뀐 시각 지갑'
            rows[1]['end'] = 15   # end moved: skipped
            rows[2]['text'] = '분할 대상 배를'
            rows[2]['start'] = 21  # start moved: skipped
            draft = dict(id='draft:' + 'a' * 32, text='새 초안 원숭이', start=35, end=36, source_ids=[])
            rows[3]['text'] = '새 초안 고양이'
            rows[3]['source_ids'] = [rows[3]['id'], rows[2]['id']]  # sources changed: skipped
            rows[3]['end'] = 34
            return rows[:3] + [rows[3], draft]
        self.save_structure(jid, 1, edit)
        self.assertEqual(self.pairs(jid, 2), [('타자마', '파자마')])
        self.save_structure(jid, 2, lambda rows: [dict(r, text=r['text'].replace('지갑', '가죽')) for r in rows])
        self.assertEqual(self.pairs(jid, 3), [('지갑', '가죽')])  # structural -> structural

    def test_first_save_structural_still_learns_unchanged_rows(self):
        # Regression D1: revision 1 structural snapshots had no previous rows,
        # so every text correction in the first save was silently dropped.
        _, jid = self.completed(['타자마를 입었다', '합칠 문장', '합쳐질 문장'])
        def edit(rows):
            rows[0]['text'] = '파자마를 입었다'
            merged = dict(rows[1], text='합칠 문장 합쳐질 구절', end=rows[2]['end'],
                          source_ids=[rows[1]['id'], rows[2]['id']])
            return [rows[0], merged]
        self.save_structure(jid, 0, edit)
        self.assertEqual(self.pairs(jid, 1), [('타자마', '파자마')])

    def test_exclusions_and_ambiguous_corrections(self):
        _, jid = self.completed(['타자마를 입었다', '타자마는 좋다', '사과를 먹다', '배를 먹다'])
        self.save(jid, ['파자마를 입었다', '바자마는 좋다', '능금을 먹다', '사과를 먹다'], 0)
        pairs = self.pairs(jid, 1)
        self.assertNotIn('타자마', [a for a, _ in pairs])  # two corrections: ambiguous
        self.assertIn(('사과를', '능금을'), pairs)
        self.assertEqual(self.pairs(jid, 1, [('사과를', '능금을')]), [('배를', '사과를')])  # stem '배' too short to strip
        self.assertIn(('타자마', '바자마'), self.pairs(jid, 1, [('타자마를', '파자마를')]))  # expanded


class CandidatesAndRegisterTests(AppTestCase):
    def test_registered_expressions_are_filtered(self):
        _, jid = self.completed(['타이핑을 했다', '타자기를 샀다', '좋은 키보드', '새 연필'])
        self.save(jid, ['타자질을 했다', '타자기는 샀다', '좋은 타자기', '새 볼펜'], 0)
        # 타이핑 is a registered correction; 좋은 키보드->타자기 would make the
        # correction a registered misrecognition (regression D2).
        self.assertEqual(self.pairs(jid, 1), [('연필', '볼펜')])

    def test_omitted_after_fifty(self):
        words = [f'가나{chr(0xAC00 + i)}' for i in range(55)]
        _, jid = self.completed([f'{w} 끝' for w in words])
        self.save(jid, [f'{w}다 끝' for w in words], 0)
        body = self.candidates(jid, 1).json()
        self.assertEqual((len(body['candidates']), body['omitted']), (50, 5))

    def test_busy_lock_for_candidates_and_register(self):
        _, jid = self.completed(['타자마를 입었다'])
        self.save(jid, ['파자마를 입었다'], 0)
        version = self.candidates(jid, 1).json()['dictionary_version']
        learning = DictionaryLearning(KoreanReview(str(self.csv)))
        learning.review.lock.acquire()
        try:
            for call in (lambda: learning.candidates(self.store, jid, 1, set()),
                         lambda: learning.register(self.store, jid, 1, version, [('타자마', '파자마')], set())):
                with self.assertRaises(DomainError) as caught:
                    call()
                self.assertEqual(caught.exception.status, 429)
        finally:
            learning.review.lock.release()

    def test_register_validation_and_success(self):
        _, jid = self.completed(['타자마를 입었다', 'HR 디본관 가요'])
        self.save(jid, ['파자마를 입었다', 'HRD 본관 가요'], 0)
        version = self.candidates(jid, 1).json()['dictionary_version']
        learning = DictionaryLearning(KoreanReview(str(self.csv)))
        with self.assertRaises(DomainError) as caught:
            learning.register(self.store, jid, 1, version, [], set())
        self.assertEqual(caught.exception.status, 400)
        self.assertFalse(learning.review.lock.locked())
        for pairs, excluded in (([('타자마', '파자마'), ('타자마', '파자마')], ()),
                                ([('가짜', '진짜')], ()),
                                ([('타자마', '파자마')], [('타자마', '파자마')])):
            response = self.register(jid, 1, pairs, version, excluded)
            self.assertEqual(response.status_code, 400, pairs)
        before = self.csv.read_bytes()
        response = self.register(jid, 1, [('타자마', '파자마'), ('HR 디본관', 'HRD 본관')], version)
        self.assertEqual(response.json(), {'added': 2, 'already_present': 0})
        self.assertEqual(self.csv.read_bytes(), before + '타자마,파자마\r\nHR 디본관,HRD 본관\r\n'.encode())
        self.assertEqual(self.register(jid, 1, [('타자마', '파자마')], version).json(),
                         {'added': 0, 'already_present': 1})  # retry after success
        self.assertEqual(self.pairs(jid, 1), [])
        review = self.client.post(f'/api/videos/{jid}/review', headers=self.headers, json=dict(
            revision=1, segments=[dict(id=self.rows(jid)[0]['id'], text='타자마를 입었다')]))
        self.assertEqual(review.json()['items'][0]['issues'][0]['suggestion'], '파자마')

    def test_register_chain_in_one_request_is_409(self):
        _, jid = self.completed(['가방 들다', '지갑 들다'])
        self.save(jid, ['지갑 들다', '주머니 들다'], 0)
        self.assertEqual(set(self.pairs(jid, 1)), {('가방', '지갑'), ('지갑', '주머니')})
        before = self.csv.read_bytes()
        response = self.register(jid, 1, [('가방', '지갑'), ('지갑', '주머니')])
        self.assertEqual(response.status_code, 409, response.text)
        self.assertNotIn('.tmp', response.json()['detail'])
        self.assertEqual(self.csv.read_bytes(), before)


class ReviewRouteTests(AppTestCase):
    def test_review_route_and_concurrent_lock(self):
        _, jid = self.completed(['타자기를 샀다'])
        sid = self.rows(jid)[0]['id']
        body = dict(revision=0, segments=[dict(id=sid, text='타자기를 샀다')])
        response = self.client.post(f'/api/videos/{jid}/review', headers=self.headers, json=body)
        self.assertEqual(response.json()['items'][0]['issues'][0]['suggestion'], '타이핑')
        self.write('incorrect\r\n')
        response = self.client.post(f'/api/videos/{jid}/review', headers=self.headers, json=body)
        self.assertEqual(response.status_code, 503)
        self.assertIn('편집·저장은 계속 가능', response.json()['detail'])


if __name__ == '__main__':
    unittest.main()
