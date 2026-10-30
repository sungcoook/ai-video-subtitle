"""
term_dictionary.py - 음성 인식 오인식 → 올바른 표현 대응표(CSV)를 읽어 자막 안의 후보를 찾는다.

전체 흐름에서의 위치:
  run_windows.prepare_term_dictionary 가 workspace/dictionaries/korean_terms.csv 를 준비하고
  SUBTITLE_TERM_DICTIONARY 환경 변수로 알려 준다.
  → KoreanReview.review(검토 화면 '용어 확인 필요' 밑줄) 와 DictionaryLearning(저장한 수정 → 사전 추가 후보)이
    이 클래스의 load()·inspect()·append_pairs() 를 쓴다.
  Kiwi 형태소 사전과는 별개다. 여기 있는 대응만 명시적으로 찾는다.

CSV 형식: 첫 행 'incorrect,correct', 이후 한 행에 오인식 표현 하나와 올바른 표현 하나. UTF-8(BOM 허용).
  사용자가 Excel 로 직접 고칠 수 있으므로 읽을 때마다 SHA256 을 비교해 바뀐 경우에만 다시 컴파일한다.

검증 규칙(어기면 DomainError 503, 화면에는 "편집·저장은 계속 가능합니다" 안내):
  1. 파일 1MiB 이하, 최대 10,000행, 모든 행이 정확히 2열.
  2. 두 표현 모두 앞뒤 공백 없는 1~100자 한 줄, 서로 다름.
  3. 같은 오인식 표현이 두 번 나오지 않고, 어떤 올바른 표현도 다른 행의 오인식 표현이 아님.

의존: errors.DomainError
"""
import csv
import hashlib
import io
import os
import re
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

from .errors import DomainError
from .file_safety import MIB

DEFAULT_PATH = Path(__file__).resolve().parents[1] / 'dictionaries' / 'korean_terms.csv'
# 용어 바로 뒤에 붙어도 같은 용어로 보는 조사(긴 것부터 시도)
PARTICLES = '(?:에서|에게|으로|부터|까지|처럼|보다|이라|라고|하고|이며|이고|이다|입니다|은|는|이|가|을|를|의|에|도|와|과|로|만)'
HEADER = ['incorrect', 'correct']
MAX_FILE_BYTES = MIB
MAX_ROWS = 10000
MAX_TERM_CHARACTERS = 100
UTF8_BOM = b'\xef\xbb\xbf'


class TermDictionary:
    """CSV 사전 하나. entries 는 [(올바른 표현, 사유, [컴파일된 정규식])] 이다.

    사유(reason)는 CSV 에 열이 없어 항상 '' 이다. 검토 결과의 'detail' 로 나간다.
    """

    def __init__(self, path=DEFAULT_PATH):
        self.path = Path(path)
        self.digest = None
        self.entries = []

    def load(self):
        """CSV 를 읽어 검증하고 정규식으로 컴파일한다. 내용 SHA256(=사전 버전)을 돌려준다.

        호출: KoreanReview.review·DictionaryLearning.candidates(요청마다), append_pairs(쓰기 전후)
        출력: 버전 문자열. 화면은 이 값을 dictionary_version 으로 받아 사전 추가 때 되돌려 보낸다.
        주의: 내용이 그대로면(digest 같음) 다시 컴파일하지 않는다. 실패하면 이전 entries 를 유지한다.
        """
        reader = None
        try:
            with self.path.open('rb') as file:
                raw = file.read(MAX_FILE_BYTES + 1)
            if len(raw) > MAX_FILE_BYTES:
                raise ValueError('파일 크기는 1MiB 이하여야 합니다.')
            digest = hashlib.sha256(raw).hexdigest()
            if digest == self.digest:
                return digest

            # ── 1. CSV 행 읽기: 열 개수와 행 수만 먼저 전부 확인한다 ──
            reader = csv.DictReader(io.StringIO(raw.decode('utf-8-sig'), newline=''), strict=True)
            if reader.fieldnames != HEADER:
                raise ValueError('첫 행은 incorrect,correct이어야 합니다.')
            pairs = []
            for row in reader:
                if None in row or any(value is None for value in row.values()):
                    raise ValueError(f'{reader.line_num}행의 컬럼 개수가 2개가 아닙니다.')
                pairs.append((row['incorrect'], row['correct']))
                if len(pairs) > MAX_ROWS:
                    raise ValueError('사전은 최대 10,000행이어야 합니다.')

            # ── 2. 표현 검증과 정규식 컴파일(index 는 머리 행을 뺀 1부터의 항목 번호) ──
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
            self.entries, self.digest = entries, digest
            return digest
        except csv.Error:
            raise DomainError(f'용어 사전 {self.path.name} CSV 오류: {reader.line_num + 1}행의 따옴표·구분자를 확인해주세요. 편집·저장은 계속 가능합니다.', 503) from None
        except (OSError, UnicodeError, ValueError) as error:
            if isinstance(error, ValueError) and not isinstance(error, UnicodeError):
                detail = str(error)
            else:
                detail = '파일 접근 또는 UTF-8 인코딩을 확인해주세요.'
            raise DomainError('용어 사전 ' + self.path.name + ' CSV 오류: ' + detail + ' 편집·저장은 계속 가능합니다.', 503) from None

    def correct_terms(self):
        """현재 사전의 올바른 표현 집합. DictionaryLearning 이 이미 등록된 표현을 후보에서 뺄 때 쓴다."""
        return {correct for correct, _, _ in self.entries}

    def inspect(self, text):
        """text 안의 오인식 후보 목록과 보호 구간(span) 목록을 돌려준다.

        출력: issues - [{'start', 'end'(파이썬 문자 위치), 'suggestion', 'change': 바꾸기 제안, ...}]
              KoreanReview.analyze 가 화면용 UTF-16 위치로 바꾼다.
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
        """
        self.load()
        try:
            raw = self.path.read_bytes()
        except OSError:
            raise DomainError('CSV를 읽지 못했습니다. Excel 파일 잠금·읽기 권한을 확인해주세요. 자막은 이미 저장되었습니다.', 503) from None
        current_version = hashlib.sha256(raw).hexdigest()
        # W13: load() 뒤에 바뀐 바이트는 검증 전이므로 해석하지 않고 먼저 409 로 돌려보낸다
        if current_version != self.digest:
            raise DomainError('CSV가 변경되었습니다. 최신 후보를 다시 확인해주세요.', 409)
        rows = list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'), newline='')))
        existing = {row['incorrect']: row['correct'] for row in rows}
        if all(existing.get(wrong) == correct for wrong, correct in pairs):
            return {'added': 0, 'already_present': len(pairs)}
        if current_version != expected_version:
            raise DomainError('CSV가 변경되었습니다. 최신 후보를 다시 확인해주세요.', 409)
        for wrong, correct in pairs:
            if wrong in existing and existing[wrong] != correct:
                raise DomainError('같은 표현이 다른 교정어로 등록되어 있습니다. CSV를 확인해주세요.', 409)
        additions = [(wrong, correct) for wrong, correct in pairs if wrong not in existing]
        text = io.StringIO(newline='')
        csv.writer(text).writerows(additions)
        # Excel 이 한글을 깨뜨리지 않도록 BOM 을 붙이고, 마지막 행이 줄바꿈 없이 끝났으면 CRLF 를 더한다.
        output = raw if raw.startswith(UTF8_BOM) else UTF8_BOM + raw
        if output and not output.endswith((b'\n', b'\r')):
            output += b'\r\n'
        output += text.getvalue().encode('utf-8')
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.path.parent, prefix='.terms-', suffix='.tmp',
                                             delete=False) as file:
                temporary = Path(file.name)
                _write_synced(file, output)
            try:
                TermDictionary(temporary).load()  # 기존·새 대응 전체를 다시 검증
            except DomainError as error:
                # W12: 연쇄 쌍(A→B, B→C) 충돌은 임시 파일명이 아닌 실제 파일명으로, 503 이 아닌 409 로 알린다
                raise DomainError(str(error).replace(temporary.name, self.path.name), 409) from None
            backup_dir = self.path.parent / 'backups'
            backup_dir.mkdir(exist_ok=True)
            backup = backup_dir / (datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8] + '.csv')
            with backup.open('xb') as file:
                _write_synced(file, raw)
            if hashlib.sha256(self.path.read_bytes()).hexdigest() != current_version:
                raise DomainError('CSV가 변경되었습니다. 최신 후보를 다시 확인해주세요.', 409)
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
    """
    return re.compile(r'(?<!\w)' + re.escape(wrong) + r'(?=$|[^\w]|' + PARTICLES + r'(?=$|[^\w]))')


def _write_synced(file, data):
    file.write(data)
    file.flush()
    os.fsync(file.fileno())
