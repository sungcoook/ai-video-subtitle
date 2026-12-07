"""
term_dictionary.py - 음성 인식 오인식 → 올바른 표현 대응표(CSV)를 읽어 자막 안의 후보를 찾는다.

전체 흐름에서의 위치:
  run_windows.prepare_term_dictionary 가 workspace/dictionaries/korean_terms.csv 를 준비하고
  SUBTITLE_TERM_DICTIONARY 환경 변수로 알려 준다.
  → KoreanReview.review(검토 화면 '용어 확인 필요' 밑줄) 와 DictionaryLearning(저장한 수정 → 사전 추가 후보)이
    이 클래스의 load()·inspect()·append_pairs() 를 쓴다.
  Kiwi 형태소 사전과는 별개다. 여기 있는 대응만 명시적으로 찾는다.
  처리 순서(STT → 분할 → 목차 → 요약 → 문제)에는 끼지 않는다. 영상 처리가 끝난 뒤 검토 화면에서만 쓰인다.

왜 따로 있나:
  같은 강의 분야에서는 같은 용어가 같은 꼴로 잘못 인식되는 일이 반복된다. 사람이 고친 대응을 CSV 로 모아 두면
  다음 영상에서 그 자리를 바로 짚어 줄 수 있다. 파일 형식·검증·안전한 쓰기를 한곳에 두어, 검토(KoreanReview)와
  사전 추가(DictionaryLearning)가 같은 규칙으로 읽고 쓴다.

CSV 형식: 첫 행 'incorrect,correct', 이후 한 행에 오인식 표현 하나와 올바른 표현 하나. UTF-8(BOM 허용).
  사용자가 Excel 로 직접 고칠 수 있으므로 읽을 때마다 SHA256 을 비교해 바뀐 경우에만 다시 컴파일한다.

검증 규칙(어기면 DomainError 503, 화면에는 "편집·저장은 계속 가능합니다" 안내):
  1. 파일 1MiB 이하, 최대 10,000행, 모든 행이 정확히 2열.
  2. 두 표현 모두 앞뒤 공백 없는 1~100자 한 줄, 서로 다름.
  3. 같은 오인식 표현이 두 번 나오지 않고, 어떤 올바른 표현도 다른 행의 오인식 표현이 아님.
     (A→B 와 B→C 가 함께 있으면 교정이 꼬리를 물기 때문이다. 같은 올바른 표현으로 가는 오인식 여러 개는 된다.)

핵심 원칙:
  1. 이 모듈은 자막을 바꾸지 않는다. 후보(위치와 제안)만 돌려주고, 바꿀지는 사용자가 화면에서 고른다.
  2. CSV 는 사용자 데이터다. 쓰는 길은 append_pairs 하나뿐이고, 쓰기 전에 backups/ 에 원본을 남긴다.
     읽기는 파일을 고치지 않는다(검증에 실패해도 파일은 그대로다).
  3. 음성 인식 모델에는 관여하지 않는다. 인식이 끝난 자막 글자를 정규식으로 찾을 뿐이다.

주요 공개 함수(TermDictionary 의 메서드):
  load()                          CSV 를 읽어 검증·컴파일하고 사전 버전(SHA256)을 돌려준다
  inspect(text)                   문장 하나에서 오인식 후보와 일치 구간을 찾는다
  correct_terms()                 올바른 표현 집합
  append_pairs(pairs, version)    사용자가 고른 쌍을 CSV 끝에 추가한다

의존: errors.DomainError, file_safety.MIB
  이 파일을 쓰는 모듈: korean_review(KoreanReview 가 객체 하나를 가진다), dictionary_learning(그 객체를 빌려 쓴다),
                       tests/test_whitebox_dictionary.py
"""
# 표준 라이브러리:
#   csv·io      - CSV 읽기(DictReader)·쓰기(writer)를 메모리 문자열 위에서 한다
#   hashlib     - 파일 바이트의 SHA256(사전 버전)
#   os          - fsync(디스크에 확실히 쓰기)·replace(원자적 바꿔치기)
#   re          - 오인식 표현을 찾는 정규식
#   tempfile    - 같은 폴더의 임시 파일(.terms-*.tmp)
#   uuid·datetime - 백업 파일 이름(시각 + 임의 8자리)
#   pathlib     - 경로 처리
import csv
import hashlib
import io
import os
import re
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

# 화면에 보여 줄 오류(문구 + HTTP 상태 503·409)
from .errors import DomainError
# 1MiB 바이트 수 상수(파일 크기 상한에 쓴다)
from .file_safety import MIB

# 경로를 넘기지 않았을 때 읽는 자리(backend/dictionaries/korean_terms.csv).
# run_windows 로 실행하면 SUBTITLE_TERM_DICTIONARY 가 workspace 쪽 경로를 가리켜 이 값 대신 그 경로를 쓴다.
# 환경 변수가 없을 때(테스트 등)만 이 자리를 읽는다. 저장소의 같은 폴더에는 예시 korean_terms.example.csv 가 있다.
DEFAULT_PATH = Path(__file__).resolve().parents[1] / 'dictionaries' / 'korean_terms.csv'
# 용어 바로 뒤에 붙어도 같은 용어로 보는 조사(긴 것부터 시도)
# 정규식 조각이다(_term_pattern 이 붙여 쓴다). 여기 없는 조사·어미가 붙은 꼴은 일치하지 않는다.
# 수정 쌍에서 조사를 떼는 dictionary_learning.SUFFIXES 와는 별개 목록이다(항목이 조금 다르다).
# 항목을 늘리면 조사가 붙은 꼴도 더 많이 '용어 확인 필요'로 잡히고, 빼면 그 조사가 붙은 오인식은 밑줄이 사라진다.
# 정규식은 내용이 바뀐 사전을 load 할 때 컴파일되므로, 이 목록을 바꾸면 서버를 다시 시작해야 반영된다.
PARTICLES = '(?:에서|에게|으로|부터|까지|처럼|보다|이라|라고|하고|이며|이고|이다|입니다|은|는|이|가|을|를|의|에|도|와|과|로|만)'
# CSV 첫 행. csv.DictReader 의 fieldnames 와 통째로 비교하므로 열 이름·순서·개수가 모두 같아야 한다.
HEADER = ['incorrect', 'correct']
# 아래 세 상한은 경험적 값이다(검증: tests/test_whitebox_dictionary.py). 초과하면 load 가 503 으로 거절한다.
#   MAX_FILE_BYTES      파일 크기 상한(바이트). 1MiB
#   MAX_ROWS            머리 행을 뺀 대응 행 수 상한
#   MAX_TERM_CHARACTERS 표현 하나의 글자 수 상한(파이썬 문자 기준)
MAX_FILE_BYTES = MIB
MAX_ROWS = 10000
MAX_TERM_CHARACTERS = 100
# Excel 이 UTF-8 CSV 를 한글로 바르게 열게 하는 머리 3바이트. 읽을 때는 'utf-8-sig' 가 떼어 낸다.
UTF8_BOM = b'\xef\xbb\xbf'


class TermDictionary:
    """CSV 사전 하나. entries 는 [(올바른 표현, 사유, [컴파일된 정규식])] 이다.

    사유(reason)는 CSV 에 열이 없어 항상 '' 이다. 검토 결과의 'detail' 로 나간다.

    호출: KoreanReview.__init__ 이 앱 실행 동안 쓸 객체 하나를 만든다. append_pairs 는 임시 파일 검증용으로
          TermDictionary(임시 경로) 를 한 번 더 만든다.
    상태: path(CSV 경로), digest(마지막으로 읽어 들인 파일 바이트의 SHA256 hex, 아직 없으면 None),
          entries(위 형식. 정규식 목록은 지금 항상 한 개짜리다).
    주의: 이 클래스에는 잠금이 없다. 동시에 부르지 않게 하는 것은 KoreanReview.exclusive 의 몫이다.
          파일을 계속 열어 두지 않는다. 부를 때마다 열고 닫으므로 그사이 사용자가 Excel 로 고쳐 저장할 수 있다.
    """

    def __init__(self, path=DEFAULT_PATH):
        # 여기서는 파일을 읽지 않는다. 없는 경로여도 객체는 만들어지고, 첫 load() 에서 503 이 된다.
        self.path = Path(path)
        self.digest = None
        self.entries = []

    def load(self):
        """CSV 를 읽어 검증하고 정규식으로 컴파일한다. 내용 SHA256(=사전 버전)을 돌려준다.

        호출: KoreanReview.review·DictionaryLearning.candidates(요청마다), append_pairs(쓰기 전후)
        출력: 버전 문자열. 화면은 이 값을 dictionary_version 으로 받아 사전 추가 때 되돌려 보낸다.
        주의: 내용이 그대로면(digest 같음) 다시 컴파일하지 않는다. 실패하면 이전 entries 를 유지한다.

        실패(모두 DomainError 503, 문구 끝에 '편집·저장은 계속 가능합니다'):
          파일 없음·권한 없음·폴더임·UTF-8 아님 → '파일 접근 또는 UTF-8 인코딩을 확인해주세요.'
          머리 행·열 개수·행 수·표현 규칙 위반   → 무엇이 틀렸는지와 항목 번호
          따옴표·구분자 오류(csv.Error)           → 문제가 난 행 번호
        왜 503 인가: 사전이 잘못돼도 자막 편집·저장은 사전과 무관하게 계속돼야 한다. 검토 기능만 쉰다는 뜻이다.
        왜 매번 읽나: 사용자가 실행 중에 CSV 를 고칠 수 있다. 1MiB 이하라 읽고 해시하는 값은 싸고,
                      비싼 정규식 컴파일은 내용이 바뀐 때만 한다.
        """
        # 예외 처리에서 줄 번호를 읽기 위해 미리 잡아 둔다(reader 를 만들기 전에 실패할 수도 있다).
        reader = None
        try:
            # 상한보다 1바이트 더 읽어 본다. 그만큼 읽히면 상한을 넘는 파일이고, 큰 파일을 통째로 올리지 않는다.
            with self.path.open('rb') as file:
                raw = file.read(MAX_FILE_BYTES + 1)
            if len(raw) > MAX_FILE_BYTES:
                raise ValueError('파일 크기는 1MiB 이하여야 합니다.')
            # 바이트 그대로의 해시가 사전 버전이다. BOM·줄바꿈만 달라져도 다른 버전이 된다.
            digest = hashlib.sha256(raw).hexdigest()
            if digest == self.digest:
                return digest

            # ── 1. CSV 행 읽기: 열 개수와 행 수만 먼저 전부 확인한다 ──
            # 'utf-8-sig' 는 BOM 이 있으면 떼고 없으면 그대로 읽는다. newline='' 은 따옴표 안의 줄바꿈을 csv 가
            # 직접 다루게 한다. strict=True 라 닫히지 않은 따옴표 같은 형식 오류가 csv.Error 로 드러난다.
            reader = csv.DictReader(io.StringIO(raw.decode('utf-8-sig'), newline=''), strict=True)
            if reader.fieldnames != HEADER:
                raise ValueError('첫 행은 incorrect,correct이어야 합니다.')
            pairs = []
            for row in reader:
                # DictReader 는 열이 남으면 None 키에 모으고, 모자라면 빠진 열 값을 None 으로 채운다.
                # 둘 중 하나라도 있으면 그 행은 2열이 아니다. 오류 문구의 행 번호는 파일의 실제 줄 번호(line_num)다.
                if None in row or any(value is None for value in row.values()):
                    raise ValueError(f'{reader.line_num}행의 컬럼 개수가 2개가 아닙니다.')
                pairs.append((row['incorrect'], row['correct']))
                if len(pairs) > MAX_ROWS:
                    raise ValueError('사전은 최대 10,000행이어야 합니다.')

            # ── 2. 표현 검증과 정규식 컴파일(index 는 머리 행을 뺀 1부터의 항목 번호) ──
            # 주의: csv 는 빈 줄을 건너뛰므로, 빈 줄이 있는 파일에서는 항목 번호가 파일의 줄 번호와 다를 수 있다.
            # seen 은 오인식 표현 → 올바른 표현(중복 검사와 3단계 충돌 검사에 쓴다).
            entries, seen = [], {}
            for index, (wrong, correct) in enumerate(pairs, 1):
                if not _valid_term(correct):
                    raise ValueError(f'{index}번 항목의 표현·사유·오인식 배열을 확인해주세요.')
                if not _valid_term(wrong) or wrong == correct:
                    raise ValueError(f'{index}번 항목의 incorrect는 correct와 다른 비어 있지 않은 표현이어야 합니다.')
                if wrong in seen:
                    raise ValueError(f'{index}번 항목에 중복된 오인식 표현이 있습니다.')
                seen[wrong] = correct
                entries.append((correct, '', [_term_pattern(wrong)]))

            # ── 3. 올바른 표현이 다른 행의 오인식 표현이면 교정이 연쇄되므로 거절 ──
            correct_terms = {entry[0] for entry in entries}
            if any(wrong in correct_terms for wrong in seen):
                raise ValueError('올바른 표현이 다른 항목의 오인식 표현과 충돌합니다.')
            # 모든 검사를 통과한 뒤에만 한꺼번에 바꾼다. 중간에 실패하면 이전 entries·digest 가 그대로 남아
            # 다음 load 가 같은 파일을 다시 검증하고 같은 오류를 낸다.
            self.entries, self.digest = entries, digest
            return digest
        # 아래 두 except 는 원인을 화면 문구로 바꾼다. 'from None' 으로 내부 예외 사슬(경로 포함)을 끊는다.
        # csv.Error: reader.line_num 은 지금 해석하던 줄을 세지 않은 값이라, +1 한 값이 문제가 난 줄이다
        # (검증: tests/test_whitebox_dictionary.py 의 test_csv_quote_error_reports_line).
        except csv.Error:
            raise DomainError(f'용어 사전 {self.path.name} CSV 오류: {reader.line_num + 1}행의 따옴표·구분자를 확인해주세요. 편집·저장은 계속 가능합니다.', 503) from None
        # UnicodeError 는 ValueError 의 하위 클래스다. 위에서 직접 던진 ValueError 만 문구를 그대로 보여 주고,
        # 디코딩 오류와 OSError(파일 없음·권한·폴더)는 내부 문구 대신 한 가지 일반 안내로 바꾼다.
        except (OSError, UnicodeError, ValueError) as error:
            if isinstance(error, ValueError) and not isinstance(error, UnicodeError):
                detail = str(error)
            else:
                detail = '파일 접근 또는 UTF-8 인코딩을 확인해주세요.'
            raise DomainError('용어 사전 ' + self.path.name + ' CSV 오류: ' + detail + ' 편집·저장은 계속 가능합니다.', 503) from None

    def correct_terms(self):
        """현재 사전의 올바른 표현 집합. DictionaryLearning 이 이미 등록된 표현을 후보에서 뺄 때 쓴다.

        호출: DictionaryLearning.candidates(같은 잠금 안에서 load() 한 직후)
        주의: 마지막으로 성공한 load() 기준이다. 파일을 다시 읽지 않는다.
        """
        return {correct for correct, _, _ in self.entries}

    def inspect(self, text):
        """text 안의 오인식 후보 목록과 보호 구간(span) 목록을 돌려준다.

        출력: issues - [{'start', 'end'(파이썬 문자 위치), 'suggestion', 'change': 바꾸기 제안, ...}]
              KoreanReview.analyze 가 화면용 UTF-16 위치로 바꾼다.

        호출: KoreanReview.analyze(검토 화면 밑줄), DictionaryLearning.candidates(표현이 이미 등록된 규칙에 걸리는지 판정)
        입력: text - 자막 한 행의 글자. 마지막으로 성공한 load() 의 entries 로 찾는다(여기서 파일을 읽지 않는다).
        출력: (issues, protected)
              issues 항목: start·end 는 일치한 오인식 표현의 [start, end) 구간(뒤에 붙은 조사는 포함하지 않는다),
                           reason '용어 확인 필요'(화면 표시 문구), suggestion 올바른 표현, detail 사유(항상 ''),
                           source 'dictionary', change 는 그 구간을 suggestion 으로 바꾸라는 제안(operation 'replace').
              protected: 일치 구간 (start, end) 튜플 목록. 지금 호출자는 둘 다 issues 만 쓴다.
        주의: 사전 행 순서대로 찾으므로 결과는 위치순이 아니다(정렬은 KoreanReview.analyze 가 한다).
              서로 다른 행이 같은 자리에 걸리면 후보가 겹쳐 나올 수 있다.
        """
        issues, protected = [], []
        for correct, reason, patterns in self.entries:
            for pattern in patterns:
                for match in pattern.finditer(text):
                    issues.append({'start': match.start(), 'end': match.end(), 'reason': '용어 확인 필요',
                                   'suggestion': correct, 'detail': reason, 'source': 'dictionary',
                                   'change': {'start': match.start(), 'end': match.end(),
                                              'replacement': correct, 'operation': 'replace'}})
                    protected.append(match.span())
        return issues, protected

    def append_pairs(self, pairs, expected_version):
        """사용자가 고른 (오인식, 올바른 표현) 쌍을 CSV 끝에 추가한다. 백업 후 원자적으로 바꿔치기한다.

        호출: DictionaryLearning.register(사용자가 명시적으로 선택한 뒤에만)
        입력: expected_version - 화면이 후보를 받을 때의 사전 버전(load() 의 SHA256)
        출력: {'added': 새로 넣은 수, 'already_present': 이미 있던 수}
        순서: 이미 다 있으면 바로 성공 → 버전 비교(다르면 409) → 충돌 확인(409) → 임시 파일에 쓰고 fsync
              → 임시 파일을 TermDictionary 로 다시 읽어 전체 검증 → backups/<시각>-<임의>.csv 에 원본 백업(fsync)
              → 원본이 그사이 안 바뀌었는지 재확인 → os.replace
        주의: file_safety.atomic_write_bytes 로 바꾸지 않았다. 쓰기와 바꿔치기 사이에 '임시 파일 검증·백업·
              재확인'이 들어가야 하고 임시 파일 이름 규칙(.terms-*.tmp)도 다르기 때문이다.

        입력 pairs: [(오인식, 올바른 표현), ...]. DictionaryLearning.register 가 이번 저장본에서 나온 후보인지와
                    중복 없음을 이미 확인하고 넘긴다. 표현 규칙(길이·공백·충돌)은 여기서 임시 파일 전체 검증으로 본다.
        실패: 버전 불일치·파일이 그사이 바뀜·같은 오인식이 다른 교정어로 등록됨·연쇄 충돌은 409,
              읽기·쓰기 실패(Excel 이 파일을 잡고 있음, 권한, 디스크 공간)는 503. 원본 CSV 는 어느 경우에도 그대로다.
        부작용: 성공하면 CSV 가 새 내용으로 바뀌고 backups/ 에 바뀌기 전 사본이 하나 생긴다.
                self.digest 를 None 으로 되돌려 다음 load() 가 새 파일을 다시 읽게 한다.
        주의: 자막 저장은 이 호출 전에 이미 끝났다. 그래서 실패 문구가 '자막은 이미 저장되었습니다' 로 끝난다.
              사전 추가가 실패해도 자막 저장을 되돌리지 않는다.
        """
        # 1) 지금 파일을 검증하고(잘못된 사전에는 덧붙이지 않는다) 그 바이트를 다시 읽는다.
        self.load()
        try:
            raw = self.path.read_bytes()
        except OSError:
            raise DomainError('CSV를 읽지 못했습니다. Excel 파일 잠금·읽기 권한을 확인해주세요. 자막은 이미 저장되었습니다.', 503) from None
        current_version = hashlib.sha256(raw).hexdigest()
        # W13: load() 뒤에 바뀐 바이트는 검증 전이므로 해석하지 않고 먼저 409 로 돌려보낸다
        if current_version != self.digest:
            raise DomainError('CSV가 변경되었습니다. 최신 후보를 다시 확인해주세요.', 409)
        # 2) 지금 사전의 오인식 → 올바른 표현 표. 위에서 load() 가 검증한 바이트와 같으므로 형식 오류는 없다.
        rows = list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'), newline='')))
        existing = {row['incorrect']: row['correct'] for row in rows}
        # 3) 고른 쌍이 전부 이미 같은 값으로 있으면 쓸 것이 없다. 버전이 달라도 성공으로 답한다
        #    (같은 등록 요청이 두 번 와도, 다른 창에서 먼저 등록했어도 결과가 같다).
        if all(existing.get(wrong) == correct for wrong, correct in pairs):
            return {'added': 0, 'already_present': len(pairs)}
        # 4) 화면이 후보를 받은 뒤 사전이 바뀌었으면 멈춘다. 후보는 그때의 사전을 기준으로 걸러진 것이기 때문이다.
        if current_version != expected_version:
            raise DomainError('CSV가 변경되었습니다. 최신 후보를 다시 확인해주세요.', 409)
        # 5) 같은 오인식 표현이 다른 올바른 표현으로 이미 있으면 덮어쓰지 않고 사용자에게 CSV 확인을 맡긴다.
        for wrong, correct in pairs:
            if wrong in existing and existing[wrong] != correct:
                raise DomainError('같은 표현이 다른 교정어로 등록되어 있습니다. CSV를 확인해주세요.', 409)
        # 6) 새로 넣을 행만 CSV 글자로 만든다. csv.writer 가 쉼표·따옴표를 알아서 감싸고 행 끝은 CRLF 다.
        additions = [(wrong, correct) for wrong, correct in pairs if wrong not in existing]
        text = io.StringIO(newline='')
        csv.writer(text).writerows(additions)
        # Excel 이 한글을 깨뜨리지 않도록 BOM 을 붙이고, 마지막 행이 줄바꿈 없이 끝났으면 CRLF 를 더한다.
        output = raw if raw.startswith(UTF8_BOM) else UTF8_BOM + raw
        if output and not output.endswith((b'\n', b'\r')):
            output += b'\r\n'
        output += text.getvalue().encode('utf-8')
        # 7) 임시 파일 → 전체 검증 → 백업 → 재확인 → 바꿔치기. 어느 단계에서 실패해도 원본은 손대지 않은 상태다.
        temporary = None
        try:
            # 임시 파일은 원본과 같은 폴더에 만든다. 같은 디스크여야 os.replace 가 한 번에 바뀐다.
            # delete=False: with 를 벗어나도 지우지 않는다(닫은 뒤 검증하고 바꿔치기에 써야 한다).
            with tempfile.NamedTemporaryFile(dir=self.path.parent, prefix='.terms-', suffix='.tmp',
                                             delete=False) as file:
                temporary = Path(file.name)
                _write_synced(file, output)
            try:
                TermDictionary(temporary).load()  # 기존·새 대응 전체를 다시 검증
            except DomainError as error:
                # W12: 연쇄 쌍(A→B, B→C) 충돌은 임시 파일명이 아닌 실제 파일명으로, 503 이 아닌 409 로 알린다
                raise DomainError(str(error).replace(temporary.name, self.path.name), 409) from None
            # 백업 이름 예: backups/20261125-142530-1a2b3c4d.csv (서버 현지 시각 + 임의 8자리).
            # 'xb' 는 같은 이름이 이미 있으면 실패한다(기존 백업을 덮어쓰지 않는다). 백업은 자동으로 지우지 않는다.
            backup_dir = self.path.parent / 'backups'
            backup_dir.mkdir(exist_ok=True)
            backup = backup_dir / (datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8] + '.csv')
            with backup.open('xb') as file:
                _write_synced(file, raw)
            # 임시 파일을 쓰고 백업하는 사이에 사용자가 원본을 저장했으면 그 변경을 덮어쓰게 된다. 바꾸기 직전에 다시 본다.
            if hashlib.sha256(self.path.read_bytes()).hexdigest() != current_version:
                raise DomainError('CSV가 변경되었습니다. 최신 후보를 다시 확인해주세요.', 409)
            # os.replace 는 같은 디스크 안에서 원자적으로 바꾼다(반쯤 쓰인 CSV 가 보이지 않는다).
            os.replace(temporary, self.path)
            self.digest = None
            return {'added': len(additions), 'already_present': len(pairs) - len(additions)}
        except OSError:
            raise DomainError('사전에 추가하지 못했습니다. Excel 파일 잠금·쓰기 권한·디스크 공간을 확인해주세요. 자막은 이미 저장되었습니다.', 503) from None
        finally:
            if temporary:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass


# ---------------------------------------------------------------------------
# 내부 보조 함수
# ---------------------------------------------------------------------------

def _valid_term(term):
    """앞뒤 공백 없는 1~100자 한 줄 표현인지."""
    return (bool(term.strip()) and term == term.strip() and len(term) <= MAX_TERM_CHARACTERS
            and '\n' not in term and '\r' not in term)


def _term_pattern(wrong):
    """오인식 표현 하나의 정규식. 앞은 단어 경계, 뒤는 끝·비단어 문자·알려진 조사만 허용한다.

    예: '타자' 는 '타자를'·'타자.' 에는 맞고, '타자마켓' 처럼 더 긴 다른 단어 안에서는 맞지 않는다.

    호출: load (사전 행마다 한 번)
    정규식 구성:
      (?<!\\w)          앞 글자가 단어 문자(한글·영문·숫자·_)가 아니어야 한다(다른 단어의 꼬리에서 시작하지 않음)
      re.escape(wrong)  표현을 글자 그대로 찾는다(점·괄호 같은 특수 문자도 문자로 본다)
      (?=$|[^\\w]|조사(?=$|[^\\w]))  뒤는 문장 끝, 비단어 문자, 또는 '조사 하나 + 끝·비단어 문자'만 허용한다
    일치 구간에는 뒤의 조사가 들어가지 않는다(앞을 보는 조건이라 소비하지 않는다).
    """
    return re.compile(r'(?<!\w)' + re.escape(wrong) + r'(?=$|[^\w]|' + PARTICLES + r'(?=$|[^\w]))')


def _write_synced(file, data):
    """열린 바이너리 파일에 data 를 쓰고 디스크까지 내려보낸다(flush 뒤 fsync).

    호출: append_pairs (임시 파일 쓰기, 백업 파일 쓰기)
    왜: os.replace 직전에 정전·강제 종료가 나도 새 CSV·백업이 반쯤 빈 파일로 남지 않게 한다.
    """
    file.write(data)
    file.flush()
    os.fsync(file.fileno())
