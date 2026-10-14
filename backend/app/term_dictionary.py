"""Explicit ASR review mappings, separate from Kiwi's morphological lexicon."""
import hashlib
import json
import re
from pathlib import Path
from .store import DomainError

DEFAULT_PATH = Path(__file__).resolve().parents[1] / 'dictionaries' / 'korean_terms.json'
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
            data = json.loads(raw.decode('utf-8-sig'))
            if isinstance(data, dict) and set(data) == {'terms'}:
                data = data['terms']
            if not isinstance(data, list) or len(data) > 2000:
                raise ValueError('최상위는 최대 2,000개 항목의 배열 또는 terms 배열을 포함한 객체여야 합니다.')
            entries, seen = [], {}
            for index, item in enumerate(data, 1):
                if not isinstance(item, dict) or set(item) != {'correct', 'incorrect', 'reason'}:
                    raise ValueError(f'{index}번 항목은 correct, incorrect, reason 필드가 필요합니다.')
                correct, variants, reason = item['correct'], item['incorrect'], item['reason']
                if (not isinstance(correct, str) or not correct.strip() or correct != correct.strip()
                        or len(correct) > 100 or '\n' in correct or '\r' in correct
                        or not isinstance(reason, str) or not reason.strip() or len(reason) > 300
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
        except json.JSONDecodeError as error:
            raise DomainError(f'용어 사전 korean_terms.json JSON 오류: {error.lineno}행 {error.colno}열. 파일을 수정한 뒤 다시 검수해주세요. 편집·저장은 계속 가능합니다.', 503) from None
        except (OSError, UnicodeError, ValueError) as error:
            detail = str(error) if isinstance(error, ValueError) and not isinstance(error, UnicodeError) else '파일 접근 또는 UTF-8 인코딩을 확인해주세요.'
            raise DomainError('용어 사전 korean_terms.json 오류: ' + detail + ' 편집·저장은 계속 가능합니다.', 503) from None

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
