"""Explicit ASR review mappings, separate from Kiwi's morphological lexicon."""
import hashlib
import csv
import io
import re
import os
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from .errors import DomainError

DEFAULT_PATH = Path(__file__).resolve().parents[1] / 'dictionaries' / 'korean_terms.csv'
PARTICLES = '(?:에서|에게|으로|부터|까지|처럼|보다|이라|라고|하고|이며|이고|이다|입니다|은|는|이|가|을|를|의|에|도|와|과|로|만)'


class TermDictionary:
    def __init__(self, path=DEFAULT_PATH):
        self.path = Path(path)
        self.digest = None
        self.entries = []

    def load(self):
        try:
            with self.path.open('rb') as file:
                raw = file.read(1024*1024 + 1)
            if len(raw) > 1024*1024:
                raise ValueError('파일 크기는 1MiB 이하여야 합니다.')
            digest = hashlib.sha256(raw).hexdigest()
            if digest == self.digest:
                return digest
            reader = csv.DictReader(io.StringIO(raw.decode('utf-8-sig'), newline=''), strict=True)
            if reader.fieldnames != ['incorrect', 'correct']:
                raise ValueError('첫 행은 incorrect,correct이어야 합니다.')
            data = []
            for row in reader:
                if None in row or any(value is None for value in row.values()):
                    raise ValueError(f'{reader.line_num}행의 컬럼 개수가 2개가 아닙니다.')
                data.append({'correct':row['correct'], 'incorrect':[row['incorrect']], 'reason':''})
                if len(data) > 10000:
                    raise ValueError('사전은 최대 10,000행이어야 합니다.')
            entries, seen = [], {}
            for index, item in enumerate(data, 1):
                if not isinstance(item, dict) or set(item) != {'correct', 'incorrect', 'reason'}:
                    raise ValueError(f'{index}번 항목은 correct, incorrect, reason 필드가 필요합니다.')
                correct, variants, reason = item['correct'], item['incorrect'], item['reason']
                if (not isinstance(correct, str) or not correct.strip() or correct != correct.strip()
                        or len(correct) > 100 or '\n' in correct or '\r' in correct
                        or not isinstance(reason, str) or len(reason) > 300
                        or not isinstance(variants, list) or len(variants) > 20):
                    raise ValueError(f'{index}번 항목의 표현·사유·오인식 배열을 확인해주세요.')
                patterns = []
                for wrong in variants:
                    if (not isinstance(wrong, str) or not wrong.strip() or wrong != wrong.strip()
                            or len(wrong) > 100 or '\n' in wrong or '\r' in wrong or wrong == correct):
                        raise ValueError(f'{index}번 항목의 incorrect는 correct와 다른 비어 있지 않은 표현이어야 합니다.')
                    if wrong in seen:
                        raise ValueError(f'{index}번 항목에 중복된 오인식 표현이 있습니다.')
                    seen[wrong] = correct
                    if len(seen) > 10000:
                        raise ValueError('오인식 표현은 전체 10,000개 이하여야 합니다.')
                    # A known particle may follow a term; substring matches inside
                    # unrelated longer words (e.g. 타자마켓) are not candidates.
                    pattern = re.compile(r'(?<!\w)' + re.escape(wrong) + r'(?=$|[^\w]|' + PARTICLES + r'(?=$|[^\w]))')
                    patterns.append(pattern)
                entries.append((correct, reason, patterns))
            correct_terms = {entry[0] for entry in entries}
            if any(wrong in correct_terms for wrong in seen):
                raise ValueError('올바른 표현이 다른 항목의 오인식 표현과 충돌합니다.')
            self.entries, self.digest = entries, digest
            return digest
        except csv.Error:
            raise DomainError(f'용어 사전 {self.path.name} CSV 오류: {reader.line_num + 1}행의 따옴표·구분자를 확인해주세요. 편집·저장은 계속 가능합니다.', 503) from None
        except (OSError, UnicodeError, ValueError) as error:
            detail = str(error) if isinstance(error, ValueError) and not isinstance(error, UnicodeError) else '파일 접근 또는 UTF-8 인코딩을 확인해주세요.'
            raise DomainError('용어 사전 ' + self.path.name + ' CSV 오류: ' + detail + ' 편집·저장은 계속 가능합니다.', 503) from None

    def inspect(self, text):
        issues, protected = [], []
        for correct, reason, patterns in self.entries:
            for pattern in patterns:
                for match in pattern.finditer(text):
                    issues.append({'start':match.start(), 'end':match.end(), 'reason':'용어 확인 필요',
                        'suggestion':correct, 'detail':reason, 'source':'dictionary',
                        'change':{'start':match.start(), 'end':match.end(), 'replacement':correct, 'operation':'replace'}})
                    protected.append(match.span())
        return issues, protected

    def append_pairs(self, pairs, expected_version):
        """Called only after explicit selection; atomic replacement and backup."""
        self.load()
        try:
            raw = self.path.read_bytes()
        except OSError:
            raise DomainError('CSV를 읽지 못했습니다. Excel 파일 잠금·읽기 권한을 확인해주세요. 자막은 이미 저장되었습니다.',503) from None
        current_version = hashlib.sha256(raw).hexdigest()
        if current_version != self.digest:  # changed after load(); never parse unvalidated bytes
            raise DomainError('CSV가 변경되었습니다. 최신 후보를 다시 확인해주세요.',409)
        rows = list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'),newline='')))
        existing = {row['incorrect']:row['correct'] for row in rows}
        if all(existing.get(wrong)==correct for wrong,correct in pairs):
            return {'added':0,'already_present':len(pairs)}
        if current_version != expected_version:
            raise DomainError('CSV가 변경되었습니다. 최신 후보를 다시 확인해주세요.',409)
        for wrong,correct in pairs:
            if wrong in existing and existing[wrong] != correct:
                raise DomainError('같은 표현이 다른 교정어로 등록되어 있습니다. CSV를 확인해주세요.',409)
        additions = [(wrong,correct) for wrong,correct in pairs if wrong not in existing]
        text = io.StringIO(newline='')
        csv.writer(text).writerows(additions)
        output = (raw if raw.startswith(b'\xef\xbb\xbf') else b'\xef\xbb\xbf'+raw)
        if output and not output.endswith((b'\n',b'\r')):
            output += b'\r\n'
        output += text.getvalue().encode('utf-8')
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.path.parent,prefix='.terms-',suffix='.tmp',delete=False) as file:
                temporary = Path(file.name)
                file.write(output);file.flush();os.fsync(file.fileno())
            try:
                TermDictionary(temporary).load()  # validate every old and new mapping
            except DomainError as error:
                raise DomainError(str(error).replace(temporary.name, self.path.name), 409) from None
            backup_dir = self.path.parent/'backups'
            backup_dir.mkdir(exist_ok=True)
            backup = backup_dir/(datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]+'.csv')
            with backup.open('xb') as file:
                file.write(raw);file.flush();os.fsync(file.fileno())
            if hashlib.sha256(self.path.read_bytes()).hexdigest() != current_version:
                raise DomainError('CSV가 변경되었습니다. 최신 후보를 다시 확인해주세요.',409)
            os.replace(temporary,self.path)
            self.digest = None
            return {'added':len(additions),'already_present':len(pairs)-len(additions)}
        except OSError:
            raise DomainError('사전에 추가하지 못했습니다. Excel 파일 잠금·쓰기 권한·디스크 공간을 확인해주세요. 자막은 이미 저장되었습니다.',503) from None
        finally:
            if temporary:
                try:temporary.unlink(missing_ok=True)
                except OSError:pass
