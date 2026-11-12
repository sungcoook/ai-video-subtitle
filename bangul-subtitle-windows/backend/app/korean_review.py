"""
korean_review.py - 검토 화면의 '용어 확인 필요' 표시를 만든다. 용어 사전만 쓰고 저장된 자막은 바꾸지 않는다.

전체 흐름에서의 위치:
  검토 화면(korean-review.js) → POST /api/videos/{id}/review → KoreanReview.review(items)
  → TermDictionary.inspect 로 후보를 찾고 → 화면 위치(UTF-16)로 바꿔 돌려준다 → 화면에 밑줄·제안.
  결과는 '참고용(advisory)'이다. 사용자가 고르기 전에는 아무것도 저장하지 않는다.

원칙:
  1. 검토는 한 번에 하나만(잠금을 못 잡으면 429). 사전 추가 후보(DictionaryLearning)도 같은 잠금을 쓴다.
  2. 같은 문장 결과는 최근 128개까지 캐시한다. 사전 버전이 바뀌면 캐시를 비운다.
  3. 바꿔도 보이는 글자가 같은 후보(공백·NFC·폭 없는 문자만 다름)는 내보내지 않는다.

의존: term_dictionary.TermDictionary, errors.DomainError
"""
import logging
import re
import threading
import unicodedata
from collections import OrderedDict
from contextlib import contextmanager

from .diagnostics import describe
from .errors import DomainError
from .term_dictionary import TermDictionary

CACHE_SIZE = 128   # 검토 결과를 기억하는 문장 수(경험적으로 정한 값)
# 비교할 때 지우는 폭 없는 문자: ZERO WIDTH SPACE, WORD JOINER, BOM
INVISIBLE_CHARACTERS = {ord('​'): None, ord('⁠'): None, ord('﻿'): None}


def comparison_text(text):
    """눈에 보이는 글자만 비교하기 위한 정규화: NFC, 폭 없는 문자 제거, 공백 하나로, 앞뒤 공백 제거."""
    normalized = unicodedata.normalize('NFC', text).translate(INVISIBLE_CHARACTERS)
    return re.sub(r'\s+', ' ', normalized).strip()


class KoreanReview:
    """용어 사전 검토 서비스. 이름은 편집·라우팅 코드를 바꾸지 않으려고 그대로 둔다.

    호출: main(KoreanReview(SUBTITLE_TERM_DICTIONARY)), DictionaryLearning(같은 객체를 공유)
    """

    def __init__(self, dictionary_path=None):
        self.lock = threading.Lock()
        self.cache = OrderedDict()
        self.dictionary = TermDictionary(dictionary_path) if dictionary_path else TermDictionary()
        self.dictionary_version = None

    @contextmanager
    def exclusive(self, busy_message):
        """사전 잠금을 기다리지 않고 잡는다. 이미 쓰는 중이면 busy_message 로 DomainError(429).

        호출: review, DictionaryLearning.candidates·register. 잡은 동안 self.dictionary 를 넘겨준다.
        """
        if not self.lock.acquire(blocking=False):
            raise DomainError(busy_message, 429)
        try:
            yield self.dictionary
        finally:
            self.lock.release()

    def review(self, items):
        """자막 항목들(id, text)마다 사전 후보를 찾는다.

        출력: {'items': [{'id', 'text', 'issues'}], 'engine': 'term_dictionary', 'advisory': True,
               'dictionary_version': 사전 SHA256}
        실패: 사전 CSV 오류는 그 DomainError(503) 그대로, 그 밖의 예외는 일반 안내(503).
        """
        with self.exclusive('다른 자막을 검토 중입니다. 잠시 후 다시 시도해주세요.'):
            try:
                version = self.dictionary.load()
                if version != self.dictionary_version:
                    self.cache.clear()
                    self.dictionary_version = version
                results = []
                for item in items:
                    if item.text not in self.cache:
                        self.cache[item.text] = self.analyze(item.text)
                        if len(self.cache) > CACHE_SIZE:
                            self.cache.popitem(last=False)
                    self.cache.move_to_end(item.text)
                    results.append({'id': item.id, 'text': item.text, 'issues': self.cache[item.text]})
                return {'items': results, 'engine': 'term_dictionary', 'advisory': True,
                        'dictionary_version': version}
            except DomainError:
                raise
            except Exception as exc:
                logging.error('Term review failed (%s)', describe(exc))
                raise DomainError('용어 사전 검토를 사용할 수 없습니다. 편집·저장은 계속 가능합니다.', 503) from None

    def analyze(self, text):
        """문장 하나의 후보를 위치순으로 정리하고 화면용 UTF-16 위치로 바꾼다.

        왜 UTF-16: 브라우저 문자열 위치는 UTF-16 코드 단위라서, 이모지 등 BMP 밖 문자가 있으면
                   파이썬 문자 위치와 어긋난다.
        """
        issues, _ = self.dictionary.inspect(text)

        def utf16_index(position):
            return len(text[:position].encode('utf-16-le')) // 2

        results, seen = [], set()
        for issue in sorted(issues, key=lambda issue: (issue['start'], issue['end'])):
            start, end = issue['start'], issue['end']
            original = text[start:end]
            identity = (start, end, issue['suggestion'])
            if (not (0 <= start < end <= len(text))
                    or comparison_text(original) == comparison_text(issue['suggestion'])
                    or identity in seen):
                continue
            seen.add(identity)
            change = issue['change']
            results.append({**issue, 'start': utf16_index(start), 'end': utf16_index(end), 'original': original,
                            'change': {**change, 'start': utf16_index(change['start']),
                                       'end': utf16_index(change['end'])}})
        return results
