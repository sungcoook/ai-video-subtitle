"""Dictionary-only review; no Kiwi import or saved subtitle writes."""
import threading
import re
import unicodedata
from collections import OrderedDict

from .errors import DomainError
from .term_dictionary import TermDictionary


def comparison_text(text):
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFC', text).translate(
        {ord('\u200b'):None, ord('\u2060'):None, ord('\ufeff'):None})).strip()


class KoreanReview:
    # Retain the service/API name to avoid changing editing and routing.
    def __init__(self, dictionary_path=None):
        self.lock = threading.Lock()
        self.cache = OrderedDict()
        self.dictionary = TermDictionary(dictionary_path) if dictionary_path else TermDictionary()
        self.dictionary_version = None

    def review(self, items):
        if not self.lock.acquire(blocking=False):
            raise DomainError('다른 자막을 검수 중입니다. 잠시 후 다시 시도해주세요.', 429)
        try:
            version = self.dictionary.load()
            if version != self.dictionary_version:
                self.cache.clear()
                self.dictionary_version = version
            results = []
            for item in items:
                if item.text not in self.cache:
                    self.cache[item.text] = self.analyze(item.text)
                    if len(self.cache) > 128:
                        self.cache.popitem(last=False)
                self.cache.move_to_end(item.text)
                results.append({'id':item.id, 'text':item.text, 'issues':self.cache[item.text]})
            return {'items':results, 'engine':'term_dictionary', 'advisory':True, 'dictionary_version':version}
        except DomainError:
            raise
        except Exception:
            raise DomainError('용어 사전 검수를 사용할 수 없습니다. 편집·저장은 계속 가능합니다.', 503) from None
        finally:
            self.lock.release()

    def analyze(self, text):
        issues, _ = self.dictionary.inspect(text)
        def index(position):
            return len(text[:position].encode('utf-16-le')) // 2
        results, seen = [], set()
        for issue in sorted(issues, key=lambda i:(i['start'],i['end'])):
            a,b=issue['start'],issue['end']
            original=text[a:b]
            identity=(a,b,issue['suggestion'])
            if not (0 <= a < b <= len(text)) or comparison_text(original)==comparison_text(issue['suggestion']) or identity in seen:
                continue
            seen.add(identity)
            change=issue['change']
            results.append({**issue, 'start':index(a), 'end':index(b), 'original':original,
                'change':{**change,'start':index(change['start']),'end':index(change['end'])}})
        return results
