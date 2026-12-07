"""용어 사전·사전 검토·사전 학습의 화이트박스(기본 경로·분기·조건) 검사.

- 대상: term_dictionary(CSV 읽기·검증·추가), korean_review(사전 검토), dictionary_learning(후보·등록).
- 임시 CSV 와 임시 SQLite 만 쓴다. 사용자 사전·DB 는 건드리지 않는다.
- 결함 회귀: W10(첫 저장이 구조 변경), W11(등록된 오인식 표현으로 바꾸는 후보), W12(연쇄 쌍 충돌 409),
  W13(읽는 사이 CSV 변경 409), W14(없는·휴지통 영상 404/410), W15(CSV 따옴표 오류 행 번호).
  본문의 옛 표기 D1~D6 은 차례로 W10·W11·W12·W13·W14·W15 에 대응한다(docs/WHITE_BOX_TEST_PLAN.md 의 W 번호).
- 왜: 사전 CSV 는 사용자가 직접 고치는 파일이라 형식 오류·동시 수정·디스크 실패가 흔하다. 어느 경우에도
  원본 CSV 를 망가뜨리지 않고 알맞은 상태 코드(400·409·429·503)로 끝나는지 분기마다 확인한다.
- 가짜 객체·fixture: TempDir(임시 terms.csv 작성 도우미), Item(검토 입력 한 줄), AppTestCase(SUBTITLE_TERM_DICTIONARY
  로 임시 사전을 가리킨 실제 앱 TestClient, 인식 모델 없음). 파일 실패는 unittest.mock.patch 로 만든다.
- 실행: bangul-subtitle-windows 에서 `.venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_whitebox_dictionary.py"`
"""
# 표준 라이브러리
from pathlib import Path
import hashlib
import os
import tempfile
import unicodedata
import unittest
import uuid
from unittest.mock import patch

# 외부 패키지
from fastapi.testclient import TestClient

# 검사 대상(앱 백엔드)
from backend.app import term_dictionary as td
from backend.app.config import Settings
from backend.app.dictionary_learning import DictionaryLearning, extract_pairs
from backend.app.errors import DomainError
from backend.app.korean_review import KoreanReview, comparison_text
from backend.app.main import create_app
from backend.app.term_dictionary import TermDictionary

HEADER = 'incorrect,correct\r\n'   # 사전 CSV 의 필수 첫 행(term_dictionary.HEADER)
BOM = b'\xef\xbb\xbf'             # UTF-8 BOM. 엑셀이 저장한 CSV 처럼 있어도 없어도 읽어야 한다.


class Item:
    """KoreanReview.review 에 넘기는 자막 한 줄 대역(id·text 만 있다)."""

    def __init__(self, id, text):
        self.id, self.text = id, text


class TempDir(unittest.TestCase):
    """임시 폴더의 terms.csv 를 쓰고 읽는 공통 도우미."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.csv = self.root / 'terms.csv'

    def write(self, text, bom=True):
        """text 를 UTF-8(기본은 BOM 포함)로 terms.csv 에 그대로 쓴다."""
        self.csv.write_bytes((BOM if bom else b'') + text.encode('utf-8'))
        return self.csv

    def terms(self, rows=(), bom=True):
        """머리 행과 (incorrect, correct) 행으로 CSV 를 쓰고 그 경로의 TermDictionary 를 돌려준다(아직 load 하지 않는다)."""
        self.write(HEADER + ''.join(f'{a},{b}\r\n' for a, b in rows), bom)
        return TermDictionary(self.csv)

    def fails(self, dictionary, fragment, status=503):
        """load() 가 주어진 상태 코드와 문구 조각의 DomainError 를 내는지 확인하고 그 문구를 돌려준다."""
        with self.assertRaises(DomainError) as caught:
            dictionary.load()
        self.assertEqual(caught.exception.status, status)
        self.assertIn(fragment, str(caught.exception))
        return str(caught.exception)


class TermDictionaryLoadTests(TempDir):
    """TermDictionary.load 의 파일·인코딩·머리 행·행·필드 검증과 캐시."""

    def test_default_path_and_digest_cache(self):
        """기본 경로는 DEFAULT_PATH 이고, load 는 파일 바이트의 SHA-256 을 버전으로 돌려준다."""
        self.assertEqual(TermDictionary().path, td.DEFAULT_PATH)
        terms = self.terms([('타자마', '파자마')])
        digest = terms.load()
        self.assertEqual(digest, hashlib.sha256(self.csv.read_bytes()).hexdigest())
        self.assertEqual([entry[0] for entry in terms.entries], ['파자마'])
        with patch.object(td.csv, 'DictReader', side_effect=AssertionError('reparsed')):
            self.assertEqual(terms.load(), digest)  # 바이트가 같으면 다시 파싱하지 않고 바로 돌아간다

    def test_missing_file_and_directory_are_access_errors(self):
        """없는 파일과 폴더 경로는 모두 접근 오류(503)다."""
        self.fails(TermDictionary(self.root / 'absent.csv'), '파일 접근 또는 UTF-8')
        self.fails(TermDictionary(self.root), '파일 접근 또는 UTF-8')

    def test_size_limit_boundary(self):
        """1MiB(MAX_FILE_BYTES)까지는 읽고, 1바이트라도 넘으면 크기 오류다."""
        self.csv.write_bytes(b'x\n' * (512 * 1024))  # 정확히 1MiB 는 크기 검사를 통과해 머리 행 검사에서 걸린다
        self.fails(TermDictionary(self.csv), '첫 행은')
        self.csv.write_bytes(b'x\n' * (512 * 1024) + b'x')
        self.fails(TermDictionary(self.csv), '1MiB')

    def test_encoding_bom_and_header(self):
        """CP949·UTF-16 은 거절하고 BOM 유무는 상관없다. 첫 행은 정확히 incorrect,correct 여야 한다."""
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
        """머리 행만 있으면 빈 사전이고, 빈 줄은 건너뛴다."""
        terms = self.terms()
        terms.load()
        self.assertEqual(terms.entries, [])
        self.write(HEADER + '\r\n타자마,파자마\r\n\r\n')
        terms = TermDictionary(self.csv)
        terms.load()
        self.assertEqual(len(terms.entries), 1)

    def test_csv_quote_error_reports_line(self):
        # 회귀 D6(W15): csv 의 line_num 은 지금 파싱 중인 줄을 세지 않아 오류 문구가 한 줄 앞(정상 줄)을 가리켰다.
        # 여러 줄 따옴표 필드가 있으면 그 줄 수만큼 뒤로 밀린 실제 행 번호(5행)를 말해야 한다.
        self.write(HEADER + 'ab,cd\r\n"ef"gh,ij\r\n')
        message = self.fails(TermDictionary(self.csv), '3행의 따옴표')
        self.assertIn('terms.csv', message)
        self.write(HEADER + 'ab,cd\r\n"multi\r\nline",xy\r\n"ef"gh,ij\r\n')
        self.fails(TermDictionary(self.csv), '5행의 따옴표')
        self.write('"inc"x,correct\r\n')
        self.fails(TermDictionary(self.csv), '1행의 따옴표')
        self.write(HEADER + 'ab,"unterminated\r\n')
        self.fails(TermDictionary(self.csv), '2행의 따옴표')
        self.write(HEADER + 'ab,' + 'c' * 131073 + '\r\n')  # csv 모듈 필드 크기 한도(131072자) 초과도 따옴표 오류로 알린다
        self.fails(TermDictionary(self.csv), '2행의 따옴표')

    def test_column_count(self):
        """한 행의 칸이 2개가 아니면 그 행 번호로 거절한다."""
        self.write(HEADER + 'ab,cd,ef\r\n')
        self.fails(TermDictionary(self.csv), '2행의 컬럼 개수')
        self.write(HEADER + 'ab\r\n')
        self.fails(TermDictionary(self.csv), '2행의 컬럼 개수')

    def test_row_limit_boundary(self):
        """10,000행(MAX_ROWS)까지 읽고 10,001행이면 거절한다."""
        rows = [(f'w{i}', f'c{i}') for i in range(10000)]
        terms = self.terms(rows)
        terms.load()
        self.assertEqual(len(terms.entries), 10000)
        self.terms(rows + [('w10000', 'c10000')])
        self.fails(TermDictionary(self.csv), '최대 10,000행')

    def test_correct_field_conditions(self):
        """교정어가 빈칸·앞뒤 공백·줄바꿈·100자 초과면 거절하고, 100자는 허용한다."""
        cases = [' ', ' 파자마', '파자마 ', '"파\n자마"', '"파\r자마"', 'x' * 101]
        for correct in cases:
            self.write(HEADER + f'타자마,{correct}\r\n')
            self.fails(TermDictionary(self.csv), '1번 항목의 표현')
        self.terms([('타자마', 'x' * 100)]).load()

    def test_incorrect_field_conditions(self):
        """오인식 표현이 빈 값·앞뒤 공백·줄바꿈·100자 초과이거나 교정어와 같으면 거절한다."""
        cases = ['', ' ', ' 타자마', '타자마 ', '"타\n자마"', '"타\r자마"', 'y' * 101, '파자마']
        for wrong in cases:
            self.write(HEADER + f'{wrong},파자마\r\n')
            self.fails(TermDictionary(self.csv), '1번 항목의 incorrect는')
        self.terms([('y' * 100, '파자마')]).load()

    def test_duplicate_and_chain_conflict(self):
        """같은 오인식의 중복 행과, 교정어가 다른 행의 오인식인 연쇄(ab→cd, cd→ef)는 거절한다."""
        self.terms([('ab', 'cd'), ('ef', 'gh'), ('ab', 'gh')])
        self.fails(TermDictionary(self.csv), '3번 항목에 중복된')
        self.terms([('ab', 'cd'), ('cd', 'ef')])
        self.fails(TermDictionary(self.csv), '충돌')
        terms = self.terms([('ab', 'cd'), ('ef', 'cd')])  # 여러 오인식이 같은 교정어로 가는 것은 허용한다
        terms.load()
        self.assertEqual(len(terms.entries), 2)

    def test_failed_reload_keeps_last_good_entries(self):
        """다시 읽기가 실패하면 마지막으로 성공한 digest·entries 를 그대로 둔다."""
        terms = self.terms([('ab', 'cd')])
        digest = terms.load()
        entries = terms.entries
        self.write(HEADER + 'ab\r\n')
        self.fails(terms, '컬럼 개수')
        self.assertEqual((terms.digest, terms.entries), (digest, entries))


class TermDictionaryInspectTests(TempDir):
    """TermDictionary.inspect 의 어절 경계·조사·UTF-16 위치 계산."""

    def test_boundaries_particles_and_offsets(self):
        """어절 앞뒤가 경계이거나 조사 하나가 붙은 경우만 찾는다. inspect 의 위치는 파이썬 문자 위치라 이모지도 1칸이다
        (화면용 UTF-16 위치 변환은 KoreanReview 가 한다)."""
        terms = self.terms([('타자마', '파자마'), ('HR 디본관', 'HRD 본관')])
        terms.load()
        def spans(text):
            return [(i['start'], i['end'], i['suggestion']) for i in terms.inspect(text)[0]]
        self.assertEqual(spans('타자마'), [(0, 3, '파자마')])
        self.assertEqual(spans('타자마를 입고'), [(0, 3, '파자마')])  # 조사는 뒤 확인(lookahead)만 하고 범위에 넣지 않는다
        self.assertEqual(spans('새 타자마.'), [(2, 5, '파자마')])
        self.assertEqual(spans('타자마에서'), [(0, 3, '파자마')])
        self.assertEqual(spans('타자마켓'), [])
        self.assertEqual(spans('큰타자마'), [])
        self.assertEqual(spans('타자마에서도'), [])  # 조사 뒤에서 어절이 끝나야 한다(조사 하나만 허용)
        self.assertEqual(spans('타자마 타자마'), [(0, 3, '파자마'), (4, 7, '파자마')])
        self.assertEqual(spans('HR 디본관에'), [(0, 6, 'HRD 본관')])
        issues, protected = terms.inspect('😀타자마')
        self.assertEqual(protected, [(1, 4)])
        self.assertEqual(issues[0]['change'], {'start': 1, 'end': 4, 'replacement': '파자마', 'operation': 'replace'})
        self.assertEqual((issues[0]['source'], issues[0]['detail']), ('dictionary', ''))

    def test_regex_metacharacters_are_literal(self):
        """오인식 표현의 '.' 같은 정규식 기호는 글자 그대로 찾는다."""
        terms = self.terms([('a.b', 'acb')])
        terms.load()
        self.assertEqual(terms.inspect('axb')[0], [])
        self.assertEqual(len(terms.inspect('a.b')[0]), 1)

    def test_empty_dictionary(self):
        """load 전(entries 없음)에는 찾은 것이 없다."""
        self.assertEqual(TermDictionary(self.csv).inspect('아무 문장'), ([], []))


class AppendPairsTests(TempDir):
    """TermDictionary.append_pairs 의 버전 확인·충돌·백업·원자적 교체·실패 정리."""

    def setUp(self):
        super().setUp()
        self.terms_obj = self.terms([('ab', 'cd')])
        self.version = self.terms_obj.load()
        self.original = self.csv.read_bytes()

    def backups(self):
        """append_pairs 가 남긴 backups/ 의 파일 목록."""
        folder = self.root / 'backups'
        return sorted(folder.iterdir()) if folder.exists() else []

    def leftovers(self):
        """교체하지 못하고 남은 임시 파일(.terms-*.tmp)."""
        return list(self.root.glob('.terms-*.tmp'))

    def test_already_present_is_idempotent_even_with_stale_version(self):
        """모두 이미 있는 쌍이면 버전이 낡아도 파일·백업을 건드리지 않고 already_present 만 센다."""
        self.assertEqual(self.terms_obj.append_pairs([('ab', 'cd')], 'stale'), {'added': 0, 'already_present': 1})
        self.assertEqual(self.csv.read_bytes(), self.original)
        self.assertEqual(self.backups(), [])

    def test_stale_expected_version(self):
        """새 쌍이 있는데 기대 버전이 지금 파일과 다르면 409 이고 파일은 그대로다."""
        with self.assertRaises(DomainError) as caught:
            self.terms_obj.append_pairs([('ef', 'gh')], '0' * 64)
        self.assertEqual(caught.exception.status, 409)
        self.assertEqual(self.csv.read_bytes(), self.original)

    def test_existing_mapping_with_other_correction(self):
        """이미 다른 교정어로 등록된 오인식 표현은 409 다."""
        with self.assertRaises(DomainError) as caught:
            self.terms_obj.append_pairs([('ab', 'zz')], self.version)
        self.assertEqual(caught.exception.status, 409)
        self.assertIn('다른 교정어', str(caught.exception))

    def test_success_appends_backs_up_and_reloads(self):
        """새 쌍만 끝에 덧붙이고 원본을 백업한다. 캐시(digest)를 비워 다음 load 가 새 내용을 읽는다."""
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
        """BOM 이 없던 파일에는 BOM 을 붙이고, 끝 줄바꿈이 없으면 \r\n 을 채운다. 기존 \n·\r 끝은 그대로 둔다."""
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
        """한글 쌍을 덧붙인 뒤 새로 읽어도 같은 표현을 찾는다."""
        self.terms_obj.append_pairs([('타자마', '파자마')], self.version)
        terms = TermDictionary(self.csv)
        terms.load()
        self.assertEqual(len(terms.inspect('타자마를')[0]), 1)

    def test_merged_csv_conflict_is_409_without_temp_name(self):
        # 회귀 D3(W12): 교정어가 이미 등록된 오인식 표현(ab)인 쌍은 연쇄 충돌인데, 임시 파일 이름을 담은 503 으로 나왔다.
        with self.assertRaises(DomainError) as caught:
            self.terms_obj.append_pairs([('xy', 'ab')], self.version)
        self.assertEqual(caught.exception.status, 409)
        self.assertNotIn('.tmp', str(caught.exception))
        self.assertIn('terms.csv', str(caught.exception))
        self.assertEqual(self.csv.read_bytes(), self.original)
        self.assertEqual((self.leftovers(), self.backups()), ([], []))

    def test_read_failure_after_load(self):
        """쓰기 전 다시 읽기가 실패하면 503 '읽지 못했습니다'다."""
        with patch.object(Path, 'read_bytes', side_effect=PermissionError):
            with self.assertRaises(DomainError) as caught:
                self.terms_obj.append_pairs([('ef', 'gh')], self.version)
        self.assertEqual(caught.exception.status, 503)
        self.assertIn('읽지 못했습니다', str(caught.exception))

    def test_file_replaced_between_load_and_read_is_conflict(self):
        # 회귀 D4(W13): load() 뒤에 다시 읽은 바이트를 버전 비교 전에 파싱해, 형식이 깨진 동시 수정이 KeyError(500)였다.
        real = Path.read_bytes
        def changed(path):
            return b'other,header\r\nx,y\r\n' if path == self.csv else real(path)
        with patch.object(Path, 'read_bytes', changed):
            with self.assertRaises(DomainError) as caught:
                self.terms_obj.append_pairs([('ab', 'cd')], self.version)
        self.assertEqual(caught.exception.status, 409)

    def test_external_edit_during_write_is_preserved(self):
        """백업 이름을 만드는 순간(uuid4 대역)에 다른 프로그램이 CSV 를 고치면 교체 직전 재확인이 409 를 내고 그 수정을 덮어쓰지 않는다."""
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
        """임시 파일을 만들지 못하면 디스크 공간 안내의 503 이고 원본은 그대로다."""
        with patch.object(td.tempfile, 'NamedTemporaryFile', side_effect=OSError):
            with self.assertRaises(DomainError) as caught:
                self.terms_obj.append_pairs([('ef', 'gh')], self.version)
        self.assertEqual(caught.exception.status, 503)
        self.assertIn('디스크 공간', str(caught.exception))
        self.assertEqual(self.csv.read_bytes(), self.original)

    def test_replace_failure_cleans_temporary_even_if_unlink_fails(self):
        """os.replace 가 실패하면 임시 파일을 지우고 503 이다. 지우기마저 실패해도 503 으로 끝난다."""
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
        self.assertEqual(caught.exception.status, 503)  # 임시 파일 unlink 의 OSError 는 삼키고 원래 실패만 알린다
        for leftover in self.leftovers():
            os.remove(leftover)


class ComparisonTextTests(unittest.TestCase):
    """korean_review.comparison_text: 비교용 정규화(NFC·보이지 않는 문자 제거·공백 정리)."""

    def test_normalizes_only_for_comparison(self):
        """NFD 를 NFC 로 맞추고, BOM·폭 없는 공백·단어 결합자를 지우고, 공백 덩어리를 한 칸으로 줄이고 앞뒤 공백을 뗀다."""
        nfd = unicodedata.normalize('NFD', '가나')
        self.assertEqual(comparison_text(nfd), '가나')
        self.assertEqual(comparison_text('﻿ 가​나⁠ \t\n다 '), '가나 다')
        self.assertEqual(comparison_text(''), '')


class KoreanReviewTests(TempDir):
    """KoreanReview 의 결과 형식·잠금·오류 변환·캐시·analyze 필터."""

    def review(self, rows=(('타자마', '파자마'),)):
        """rows 로 임시 사전을 쓰고 그 경로의 KoreanReview 를 만든다."""
        self.terms(rows)
        return KoreanReview(str(self.csv))

    def test_constructor_paths(self):
        """경로를 주지 않거나 빈 문자열이면 기본 사전, 주면 그 경로를 쓴다."""
        self.assertEqual(KoreanReview().dictionary.path, td.DEFAULT_PATH)
        self.assertEqual(KoreanReview('').dictionary.path, td.DEFAULT_PATH)
        self.assertEqual(KoreanReview(str(self.csv)).dictionary.path, self.csv)

    def test_review_result_shape_and_utf16_offsets(self):
        """결과는 engine·advisory·dictionary_version·items 이고, 위치는 UTF-16 단위다('😀 ' 가 3단위). 끝나면 잠금이 풀린다."""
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
        """다른 검토가 잠금을 쥐고 있으면 기다리지 않고 429 다."""
        review = self.review()
        review.lock.acquire()
        try:
            with self.assertRaises(DomainError) as caught:
                review.review([Item('a', '타자마')])
            self.assertEqual(caught.exception.status, 429)
        finally:
            review.lock.release()

    def test_dictionary_errors_pass_through_and_release_lock(self):
        """사전 오류(503)는 문구 그대로 전달하고 잠금을 푼다."""
        review = KoreanReview(str(self.root / 'absent.csv'))
        with self.assertRaises(DomainError) as caught:
            review.review([Item('a', '타자마')])
        self.assertEqual(caught.exception.status, 503)
        self.assertIn('absent.csv', str(caught.exception))
        self.assertFalse(review.lock.locked())

    def test_unexpected_errors_become_503(self):
        """예상하지 못한 예외는 내부 문구를 숨긴 503 으로 바꾸고 잠금을 푼다."""
        review = self.review()
        with patch.object(review, 'analyze', side_effect=RuntimeError('boom')):
            with self.assertRaises(DomainError) as caught:
                review.review([Item('a', '타자마')])
        self.assertEqual(caught.exception.status, 503)
        self.assertNotIn('boom', str(caught.exception))
        self.assertFalse(review.lock.locked())

    def test_cache_hit_lru_eviction_and_version_invalidation(self):
        """같은 문장은 analyze 를 다시 부르지 않는다. 128개를 넘으면 오래된 것부터 버리고, 사전이 바뀌면 비운다."""
        review = self.review()
        review.review([Item('a', '타자마')])
        with patch.object(review, 'analyze', side_effect=AssertionError('cache miss')):
            self.assertEqual(len(review.review([Item('a', '타자마'), Item('b', '타자마')])['items']), 2)
        review.review([Item(str(i), f'문장 {i}') for i in range(8)])
        for start in range(0, 128, 8):
            review.review([Item(str(i), f'채움 {i}') for i in range(start, start + 8)])
        self.assertEqual(len(review.cache), 128)
        self.assertNotIn('타자마', review.cache)  # 가장 오래 쓰지 않은 항목이 밀려난다(CACHE_SIZE=128)
        self.assertIn('채움 127', review.cache)
        self.terms([('타자마', '파자마'), ('ab', 'cd')])
        review.review([Item('a', 'ab')])
        self.assertEqual(list(review.cache), ['ab'])  # CSV 버전이 바뀌면 캐시를 비운다

    def test_recent_use_moves_to_end(self):
        """다시 쓴 문장은 캐시의 맨 뒤(가장 최근)로 옮긴다."""
        review = self.review()
        review.review([Item('a', 'first'), Item('b', 'second')])
        review.review([Item('a', 'first')])
        self.assertEqual(list(review.cache), ['second', 'first'])

    def test_analyze_skips_visually_identical_and_sorts(self):
        """교정어가 정규화하면 원문과 같은 항목(NFC/NFD)은 버리고, 결과를 위치 순으로 정렬한다."""
        nfd = unicodedata.normalize('NFD', '가나')
        review = self.review([('가나', nfd), ('다라', '마바')])
        review.dictionary.load()
        self.assertEqual(review.analyze('가나 다라'), review.analyze('가나 다라'))
        issues = review.analyze('다라 가나 다라')
        self.assertEqual([(i['start'], i['suggestion']) for i in issues], [(0, '마바'), (6, '마바')])

    def test_analyze_defensive_filters(self):
        """inspect 가 빈 범위·음수·문장 밖 범위·중복 항목을 내도 analyze 가 걸러 한 개만 남긴다."""
        review = self.review()
        fake = [{'start': 2, 'end': 2, 'suggestion': 'x', 'change': {'start': 2, 'end': 2}},
                {'start': -1, 'end': 1, 'suggestion': 'x', 'change': {'start': -1, 'end': 1}},
                {'start': 0, 'end': 9, 'suggestion': 'x', 'change': {'start': 0, 'end': 9}},
                {'start': 0, 'end': 1, 'suggestion': 'x', 'change': {'start': 0, 'end': 1}},
                {'start': 0, 'end': 1, 'suggestion': 'x', 'change': {'start': 0, 'end': 1}}]
        with patch.object(review.dictionary, 'inspect', return_value=(fake, [])):
            self.assertEqual([(i['start'], i['end']) for i in review.analyze('abc')], [(0, 1)])


class ExtractPairsTests(unittest.TestCase):
    """dictionary_learning.extract_pairs: 수정 전후 한 줄에서 사전 후보 쌍을 뽑는 규칙."""

    def test_unchanged_and_length_limits(self):
        """같은 글은 후보가 없고, 어느 쪽이든 2,000자(MAX_TEXT_CHARACTERS)를 넘으면 비교하지 않는다."""
        self.assertEqual(extract_pairs('타자마', '타자마'), [])
        self.assertEqual(extract_pairs('타자마 ' + 'x' * 1996, '파자마 ' + 'x' * 1996), [('타자마', '파자마')])
        self.assertEqual(extract_pairs('타자마 ' + 'x' * 1997, '파자마 ' + 'x' * 1996), [])
        self.assertEqual(extract_pairs('타자마 ' + 'x' * 1996, '파자마 ' + 'x' * 1997), [])

    def test_only_short_replacements(self):
        """어절 바꿈(replace)만 보고, 넣기·지우기와 3어절 넘는 바꿈은 버린다."""
        self.assertEqual(extract_pairs('가 나', '가 나 다라'), [])  # insert
        self.assertEqual(extract_pairs('가 나 다라', '가 나'), [])  # delete
        self.assertEqual(extract_pairs('AB CD EF GH', 'AX CX EX GX'), [])  # 4어절(MAX_CHANGED_WORDS=3 초과)
        self.assertEqual(extract_pairs('AB CD EF', 'AX CX EX'), [('AB CD EF', 'AX CX EX')])

    def test_multiword_requires_latin_on_both_sides(self):
        """여러 어절 쌍은 양쪽 모두 로마자가 있을 때만 후보다(예: HR 디본관 → HRD 본관)."""
        self.assertEqual(extract_pairs('HR 디본관', 'HRD 본관'), [('HR 디본관', 'HRD 본관')])
        self.assertEqual(extract_pairs('가나 다라', '마바 사아'), [])
        self.assertEqual(extract_pairs('HR 디본관', '본관 건물'), [])
        self.assertEqual(extract_pairs('본관 건물', 'HR 본관'), [])

    def test_suffix_stripping(self):
        """양쪽에 같은 조사가 붙고 뗀 줄기가 2글자 이상이면 조사를 뗀다. 조사가 다르거나 한쪽만 있으면 그대로 둔다."""
        self.assertEqual(extract_pairs('타자마를', '파자마를'), [('타자마', '파자마')])
        self.assertEqual(extract_pairs('타자마에서는', '파자마에서는'), [('타자마', '파자마')])
        self.assertEqual(extract_pairs('가를', '나를'), [('가를', '나를')])  # 조사를 떼면 줄기가 1글자(MIN_STEM_CHARACTERS=2 미만)
        self.assertEqual(extract_pairs('가나를', '다를'), [('가나를', '다를')])
        self.assertEqual(extract_pairs('타자마를', '파자마가'), [('타자마를', '파자마가')])
        self.assertEqual(extract_pairs('타자마', '파자마를'), [('타자마', '파자마를')])

    def test_token_filters(self):
        """앞뒤 문장부호는 떼고, 길이 2~60자·허용 문자(한글·로마자·숫자·공백·_-)·글자 포함 조건을 어기면 버린다."""
        self.assertEqual(extract_pairs('"타자마",', '파자마.'), [('타자마', '파자마')])
        self.assertEqual(extract_pairs('가 나', '다 나'), [])  # 1글자 표현(TERM_LENGTH_RANGE=(2, 60) 밖)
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
        """NFC 로 맞추면 같은 쌍과 띄어쓰기만 다른 쌍은 학습하지 않는다."""
        nfd = unicodedata.normalize('NFD', '타자마')
        self.assertEqual(extract_pairs('타자마', nfd), [])
        self.assertEqual(extract_pairs('HR 본관 가', 'HR본관 가'), [])  # 띄어쓰기만 다르다


class AppTestCase(TempDir):
    """임시 사전(타자기 → 타이핑)을 가리킨 실제 앱과 완료 영상을 만드는 API 도우미."""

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
        """texts 를 10초 간격 구간으로 저장한 완료 영상을 만들고 (묶음 ID, 영상 ID) 를 돌려준다."""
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
        """GET /subtitles 의 현재 구간 목록."""
        return self.client.get(f'/api/videos/{jid}/subtitles', headers=self.headers).json()['segments']

    def save(self, jid, texts, revision):
        """구간 순서대로 글만 바꿔 저장한다(구조 그대로)."""
        rows = self.rows(jid)
        response = self.client.put(f'/api/videos/{jid}/subtitles', headers=self.headers, json=dict(
            revision=revision, changes=[dict(id=r['id'], text=t) for r, t in zip(rows, texts)]))
        self.assertEqual(response.status_code, 200, response.text)

    def save_structure(self, jid, revision, edit):
        """현재 구간을 구조 수정 본문으로 바꾸고 edit 로 고쳐 segments 로 저장한다."""
        rows = [dict(id=r['id'], text=r['saved_text'], start=r['start'], end=r['end'],
                     source_ids=r.get('source_ids', [r['id']])) for r in self.rows(jid)]
        rows = edit(rows)
        response = self.client.put(f'/api/videos/{jid}/subtitles', headers=self.headers,
                                   json=dict(revision=revision, changes=[], segments=rows))
        self.assertEqual(response.status_code, 200, response.text)

    def candidates(self, jid, revision, excluded=()):
        """POST /dictionary-candidates 응답(상태 코드 확인용으로 그대로 돌려준다)."""
        return self.client.post(f'/api/videos/{jid}/dictionary-candidates', headers=self.headers, json=dict(
            revision=revision, excluded_pairs=[dict(incorrect=a, correct=b) for a, b in excluded]))

    def pairs(self, jid, revision, excluded=()):
        """후보 조회가 200 인지 확인하고 (incorrect, correct) 목록만 돌려준다."""
        response = self.candidates(jid, revision, excluded)
        self.assertEqual(response.status_code, 200, response.text)
        return [(c['incorrect'], c['correct']) for c in response.json()['candidates']]

    def register(self, jid, revision, pairs, version=None, excluded=()):
        """POST /dictionary-register. version 을 주지 않으면 후보 조회의 dictionary_version 을 쓴다."""
        version = version or self.candidates(jid, revision).json()['dictionary_version']
        return self.client.post(f'/api/videos/{jid}/dictionary-register', headers=self.headers, json=dict(
            revision=revision, dictionary_version=version, excluded_pairs=[dict(incorrect=a, correct=b) for a, b in excluded],
            pairs=[dict(incorrect=a, correct=b) for a, b in pairs]))


class SavedEditsTests(AppTestCase):
    """DictionaryLearning.saved_edits: 어느 두 저장본을 비교해 후보를 뽑는가."""

    def test_text_save_revision_one_and_two(self):
        """리비전 1 은 인식 원본과, 리비전 2 는 리비전 1 과 비교한다. 후보에 수정 전후 예문이 붙는다."""
        _, jid = self.completed(['타자마를 입었다', 'HR 디본관 가요', '그대로'])
        self.save(jid, ['파자마를 입었다', 'HR 디본관 가요', '그대로'], 0)
        candidates = self.candidates(jid, 1).json()
        self.assertEqual(candidates['candidates'], [{'incorrect': '타자마', 'correct': '파자마',
                                                     'before': '타자마를 입었다', 'after': '파자마를 입었다'}])
        self.assertEqual((candidates['revision'], candidates['omitted']), (1, 0))
        self.save(jid, ['파자마를 입었다', 'HRD 본관 가요', '그대로'], 1)
        self.assertEqual(self.pairs(jid, 2), [('HR 디본관', 'HRD 본관')])  # 리비전 2 는 바로 앞 리비전 1 과만 비교한다

    def test_job_state_and_revision_guards(self):
        """요청 리비전이 영상과 다르거나 1 미만이거나, 완료 영상이 아니면 409 다."""
        _, jid = self.completed(['타자마를 입었다'])
        self.assertEqual(self.candidates(jid, 1).status_code, 409)  # 영상은 아직 리비전 0 이라 맞지 않는다
        learning = DictionaryLearning(KoreanReview(str(self.csv)))
        with self.assertRaises(DomainError) as caught:
            learning.saved_edits(self.store, jid, 0, set())  # 리비전 0 은 저장본이 없어 비교할 수 없다
        self.assertEqual(caught.exception.status, 409)
        with self.store.connection() as db:
            db.execute("UPDATE jobs SET state='failed' WHERE id=?", (jid,))
        with self.assertRaises(DomainError) as caught:
            learning.saved_edits(self.store, jid, 0, set())
        self.assertEqual(caught.exception.status, 409)

    def test_unknown_and_trashed_jobs(self):
        # 회귀 D5(W14): 없는 영상이 409 였고, 휴지통에 넣은 영상으로도 후보 조회·사전 등록이 됐다.
        self.assertEqual(self.candidates('0' * 32, 1).status_code, 404)
        bid, jid = self.completed(['타자마를 입었다'])
        self.save(jid, ['파자마를 입었다'], 0)
        response = self.client.post('/api/history', headers=self.headers,
                                    json=dict(action='delete', batch_ids=[bid], confirm=True))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.candidates(jid, 1).status_code, 410)
        self.assertEqual(self.register(jid, 1, [('타자마', '파자마')], version='0' * 64).status_code, 410)

    def test_missing_previous_revision(self):
        """비교할 앞 저장본(revisions 행)이 없으면 409 '이전 저장본'이다."""
        _, jid = self.completed(['타자마를 입었다'])
        self.save(jid, ['파자마를 입었다'], 0)
        self.save(jid, ['파자마를 입는다'], 1)
        with self.store.connection() as db:
            db.execute('DELETE FROM revisions WHERE job_id=? AND revision=1', (jid,))
        response = self.candidates(jid, 2)
        self.assertEqual(response.status_code, 409)
        self.assertIn('이전 저장본', response.json()['detail'])

    def test_structural_rows_only_learn_unchanged_structure(self):
        """구조 저장에서는 시작·끝·원본 구간이 그대로인 줄만 비교하고, 새로 만든 draft 줄은 버린다."""
        _, jid = self.completed(['타자마를 입었다', '바뀐 시각 가방', '분할 대상 사과', '새 초안'])
        self.save(jid, ['타자마를 입었다', '바뀐 시각 가방', '분할 대상 사과', '새 초안'], 0)  # 리비전 1: 글 그대로 저장
        def edit(rows):
            rows[0]['text'] = '파자마를 입었다'           # 구조가 그대로인 줄: 학습한다
            rows[1]['text'] = '바뀐 시각 지갑'
            rows[1]['end'] = 15   # 끝 시각이 바뀜: 건너뛴다
            rows[2]['text'] = '분할 대상 배를'
            rows[2]['start'] = 21  # 시작 시각이 바뀜: 건너뛴다
            draft = dict(id='draft:' + 'a' * 32, text='새 초안 원숭이', start=35, end=36, source_ids=[])
            rows[3]['text'] = '새 초안 고양이'
            rows[3]['source_ids'] = [rows[3]['id'], rows[2]['id']]  # 원본 구간이 바뀜: 건너뛴다
            rows[3]['end'] = 34
            return rows[:3] + [rows[3], draft]
        self.save_structure(jid, 1, edit)
        self.assertEqual(self.pairs(jid, 2), [('타자마', '파자마')])
        self.save_structure(jid, 2, lambda rows: [dict(r, text=r['text'].replace('지갑', '가죽')) for r in rows])
        self.assertEqual(self.pairs(jid, 3), [('지갑', '가죽')])  # 구조 저장본끼리도 같은 구조의 줄은 비교한다

    def test_first_save_structural_still_learns_unchanged_rows(self):
        # 회귀 D1(W10): 첫 저장(리비전 1)이 구조 변경이면 비교할 앞 저장본이 없어 그 저장의 글 교정이 모두 빠졌다.
        # 지금은 리비전 1 을 인식 원본과 비교한다.
        _, jid = self.completed(['타자마를 입었다', '합칠 문장', '합쳐질 문장'])
        def edit(rows):
            rows[0]['text'] = '파자마를 입었다'
            merged = dict(rows[1], text='합칠 문장 합쳐질 구절', end=rows[2]['end'],
                          source_ids=[rows[1]['id'], rows[2]['id']])
            return [rows[0], merged]
        self.save_structure(jid, 0, edit)
        self.assertEqual(self.pairs(jid, 1), [('타자마', '파자마')])

    def test_exclusions_and_ambiguous_corrections(self):
        """교정어가 둘인 오인식은 빼고, 사용자가 제외한 쌍은 다시 보여 주지 않는다."""
        _, jid = self.completed(['타자마를 입었다', '타자마는 좋다', '사과를 먹다', '배를 먹다'])
        self.save(jid, ['파자마를 입었다', '바자마는 좋다', '능금을 먹다', '사과를 먹다'], 0)
        pairs = self.pairs(jid, 1)
        self.assertNotIn('타자마', [a for a, _ in pairs])  # 같은 오인식에 교정어가 둘이라 모호하다
        self.assertIn(('사과를', '능금을'), pairs)
        self.assertEqual(self.pairs(jid, 1, [('사과를', '능금을')]), [('배를', '사과를')])  # '배' 는 1글자라 조사를 떼지 않는다
        self.assertIn(('타자마', '바자마'), self.pairs(jid, 1, [('타자마를', '파자마를')]))  # 제외 쌍도 조사를 뗀 형태로 맞춰 본다


class CandidatesAndRegisterTests(AppTestCase):
    """후보 필터·개수 제한·잠금과 등록 검증."""

    def test_registered_expressions_are_filtered(self):
        """등록된 교정어를 바꾸는 쌍과 교정어가 등록된 오인식이 되는 쌍을 빼고 나머지(연필 → 볼펜)만 남긴다."""
        _, jid = self.completed(['타이핑을 했다', '타자기를 샀다', '좋은 키보드', '새 연필'])
        self.save(jid, ['타자질을 했다', '타자기는 샀다', '좋은 타자기', '새 볼펜'], 0)
        # 회귀 D2(W11): 사전에 타자기→타이핑이 있다. 타이핑을 바꾸는 쌍(등록된 교정어)과, 교정어가 등록된
        # 오인식 표현(타자기)이 되는 쌍(키보드→타자기)은 등록하면 충돌하므로 후보에서 뺀다.
        self.assertEqual(self.pairs(jid, 1), [('연필', '볼펜')])

    def test_omitted_after_fifty(self):
        """후보는 50개(MAX_CANDIDATES)까지 보여 주고 나머지 수를 omitted 로 알린다."""
        words = [f'가나{chr(0xAC00 + i)}' for i in range(55)]
        _, jid = self.completed([f'{w} 끝' for w in words])
        self.save(jid, [f'{w}다 끝' for w in words], 0)
        body = self.candidates(jid, 1).json()
        self.assertEqual((len(body['candidates']), body['omitted']), (50, 5))

    def test_busy_lock_for_candidates_and_register(self):
        """검토 잠금을 다른 작업이 쥐고 있으면 후보 조회·등록 모두 429 다."""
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
        """빈 목록·중복 쌍·후보에 없는 쌍·제외한 쌍은 400. 성공하면 CSV 끝에 덧붙고, 다시 보내면 already_present 이며,
        등록한 쌍은 후보에서 빠지고 사전 검토에 바로 쓰인다."""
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
                         {'added': 0, 'already_present': 1})  # 성공 뒤 같은 등록을 다시 보내도 안전하다
        self.assertEqual(self.pairs(jid, 1), [])
        review = self.client.post(f'/api/videos/{jid}/review', headers=self.headers, json=dict(
            revision=1, segments=[dict(id=self.rows(jid)[0]['id'], text='타자마를 입었다')]))
        self.assertEqual(review.json()['items'][0]['issues'][0]['suggestion'], '파자마')

    def test_register_chain_in_one_request_is_409(self):
        """한 요청에 연쇄 쌍(가방 → 지갑, 지갑 → 주머니)을 함께 등록하면 409 이고 CSV 는 그대로다(W12)."""
        _, jid = self.completed(['가방 들다', '지갑 들다'])
        self.save(jid, ['지갑 들다', '주머니 들다'], 0)
        self.assertEqual(set(self.pairs(jid, 1)), {('가방', '지갑'), ('지갑', '주머니')})
        before = self.csv.read_bytes()
        response = self.register(jid, 1, [('가방', '지갑'), ('지갑', '주머니')])
        self.assertEqual(response.status_code, 409, response.text)
        self.assertNotIn('.tmp', response.json()['detail'])
        self.assertEqual(self.csv.read_bytes(), before)


class ReviewRouteTests(AppTestCase):
    """POST /api/videos/{id}/review 경로."""

    def test_review_route_and_concurrent_lock(self):
        """사전대로 교정 제안을 돌려주고, 사전 CSV 가 깨지면 '편집·저장은 계속 가능' 안내의 503 이다."""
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
