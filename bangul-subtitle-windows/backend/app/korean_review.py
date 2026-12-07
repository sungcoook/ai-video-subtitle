"""
korean_review.py - 검토 화면의 '용어 확인 필요' 표시를 만든다. 용어 사전만 쓰고 저장된 자막은 바꾸지 않는다.

전체 흐름에서의 위치:
  검토 화면(korean-review.js) → POST /api/videos/{id}/review → KoreanReview.review(items)
  → TermDictionary.inspect 로 후보를 찾고 → 화면 위치(UTF-16)로 바꿔 돌려준다 → 화면에 밑줄·제안.
  결과는 '참고용(advisory)'이다. 사용자가 고르기 전에는 아무것도 저장하지 않는다.
  요청 검사(최신 revision·줄 ID·최대 8줄·총 2,000자)는 video_routes 가 먼저 하고, 여기서는 사전 대조만 한다.
  처리 순서(STT → 분할 → 목차 → 요약 → 문제)에는 끼지 않는다. 처리가 끝난 영상의 검토·수정 단계에서만 쓰인다.

왜 따로 있나:
  TermDictionary 는 CSV 하나를 읽고 찾는 일만 한다. 여러 요청이 같은 사전을 함께 쓰므로 잠금·결과 캐시·
  화면 위치(UTF-16) 변환을 여기 한곳에 둔다. 앱 실행 동안 객체 하나를 main 이 만들어 video_routes 와
  DictionaryLearning 이 나눠 쓴다.

원칙:
  1. 검토는 한 번에 하나만(잠금을 못 잡으면 429). 사전 추가 후보(DictionaryLearning)도 같은 잠금을 쓴다.
  2. 같은 문장 결과는 최근 128개까지 캐시한다. 사전 버전이 바뀌면 캐시를 비운다.
  3. 바꿔도 보이는 글자가 같은 후보(공백·NFC·폭 없는 문자만 다름)는 내보내지 않는다.

의존: term_dictionary.TermDictionary, errors.DomainError, diagnostics.describe(예상 밖 실패의 로그 요약)
  이 파일을 쓰는 모듈: main(객체 생성), video_routes(POST /api/videos/{id}/review), dictionary_learning
  테스트: tests/test_whitebox_dictionary.py
"""
# 표준 라이브러리:
#   logging     - 예상 밖 검토 실패를 서버 로그에 남김
#   re          - 연속 공백을 한 칸으로(comparison_text)
#   threading   - 사전·캐시를 지키는 잠금
#   unicodedata - NFC 정규화(조합형·완성형 한글을 같은 글자로 본다)
#   OrderedDict - 오래된 것부터 버리는 결과 캐시(LRU)
#   contextmanager - exclusive() 를 with 문으로 쓰게 한다
import logging
import re
import threading
import unicodedata
from collections import OrderedDict
from contextlib import contextmanager

# 예외를 문구 없이 '종류와 호출 위치'로만 요약한다(자막 글자가 로그에 남지 않게)
from .diagnostics import describe
# 화면에 그대로 보여 줄 오류(문구 + HTTP 상태 429·503)
from .errors import DomainError
# CSV 용어 사전(읽기·검증·후보 찾기·추가)
from .term_dictionary import TermDictionary

# 검토 결과를 기억하는 문장 수(경험적으로 정한 값). 화면은 한 번에 최대 8줄을 보내므로 최근 화면 여러 번 분량이다.
# 키우면 메모리를 조금 더 쓰고, 줄이면 같은 줄을 다시 검토할 때 정규식 대조를 다시 한다(결과는 같다).
CACHE_SIZE = 128
# 비교할 때 지우는 폭 없는 문자: ZERO WIDTH SPACE, WORD JOINER, BOM
# str.translate 에 넘기는 표 모양이다(코드 포인트 → None 이면 그 문자를 지운다).
INVISIBLE_CHARACTERS = {0x200B: None, 0x2060: None, 0xFEFF: None}


def comparison_text(text):
    """눈에 보이는 글자만 비교하기 위한 정규화: NFC, 폭 없는 문자 제거, 공백 하나로, 앞뒤 공백 제거.

    호출: KoreanReview.analyze(바꿔도 보이는 글자가 같은 후보 거르기), dictionary_learning.extract_pairs(같은 표현 거르기)
    입력: text - 문자열. 출력: 정규화한 새 문자열(원문은 바꾸지 않는다).
    """
    normalized = unicodedata.normalize('NFC', text).translate(INVISIBLE_CHARACTERS)
    return re.sub(r'\s+', ' ', normalized).strip()


class KoreanReview:
    """용어 사전 검토 서비스. 이름은 편집·라우팅 코드를 바꾸지 않으려고 그대로 둔다.

    호출: main(KoreanReview(SUBTITLE_TERM_DICTIONARY)), DictionaryLearning(같은 객체를 공유)
    상태: lock(사전·캐시 잠금), cache(문장 → 화면용 후보 목록, 최근 CACHE_SIZE 개),
          dictionary(TermDictionary), dictionary_version(캐시를 만든 사전의 SHA256, 아직 없으면 None)
    스레드: FastAPI 가 동기 라우트를 스레드 풀에서 돌리므로 요청이 겹칠 수 있다. 모든 접근은 exclusive() 안에서 한다.
    """

    def __init__(self, dictionary_path=None):
        """dictionary_path - CSV 경로(환경 변수 SUBTITLE_TERM_DICTIONARY). 비어 있으면 TermDictionary.DEFAULT_PATH.

        여기서는 파일을 읽지 않는다. 사전이 없거나 잘못돼도 서버는 뜨고, 첫 검토 요청에서 503 이 된다.
        """
        self.lock = threading.Lock()
        self.cache = OrderedDict()
        self.dictionary = TermDictionary(dictionary_path) if dictionary_path else TermDictionary()
        self.dictionary_version = None

    @contextmanager
    def exclusive(self, busy_message):
        """사전 잠금을 기다리지 않고 잡는다. 이미 쓰는 중이면 busy_message 로 DomainError(429).

        호출: review, DictionaryLearning.candidates·register. 잡은 동안 self.dictionary 를 넘겨준다.
        왜 기다리지 않나: 사전 읽기·CSV 쓰기는 길어질 수 있다. 요청 스레드를 붙잡아 두지 않고 바로 '잠시 후 다시'를
              알려 화면이 다시 시도하게 한다.
        """
        if not self.lock.acquire(blocking=False):
            raise DomainError(busy_message, 429)
        try:
            yield self.dictionary
        finally:
            self.lock.release()

    def review(self, items):
        """자막 항목들(id, text)마다 사전 후보를 찾는다.

        호출: video_routes 의 POST /api/videos/{id}/review (요청 검사를 마친 뒤)
        입력: items - api_models.ReviewChange 목록(.id, .text 속성. 최대 8줄, 줄당 1,000자)
        출력: {'items': [{'id', 'text', 'issues'}], 'engine': 'term_dictionary', 'advisory': True,
               'dictionary_version': 사전 SHA256}
        실패: 사전 CSV 오류는 그 DomainError(503) 그대로, 그 밖의 예외는 일반 안내(503).
        """
        with self.exclusive('다른 자막을 검토 중입니다. 잠시 후 다시 시도해주세요.'):
            try:
                # 사전 파일이 바뀌었으면(버전이 다르면) 옛 사전으로 만든 캐시를 버린다.
                version = self.dictionary.load()
                if version != self.dictionary_version:
                    self.cache.clear()
                    self.dictionary_version = version
                results = []
                # 캐시: 없으면 분석해 넣고, 넘치면 가장 오래 안 쓴 것(맨 앞)을 버린다. 쓴 항목은 맨 뒤로 옮긴다(LRU).
                for item in items:
                    if item.text not in self.cache:
                        self.cache[item.text] = self.analyze(item.text)
                        if len(self.cache) > CACHE_SIZE:
                            self.cache.popitem(last=False)
                    self.cache.move_to_end(item.text)
                    results.append({'id': item.id, 'text': item.text, 'issues': self.cache[item.text]})
                return {'items': results, 'engine': 'term_dictionary', 'advisory': True,
                        'dictionary_version': version}
            # 사전 CSV 오류(503)는 문구가 이미 화면용이라 그대로 올린다. 그 밖의 예외는 내부 내용을 숨기고 일반 안내로 바꾼다.
            except DomainError:
                raise
            except Exception as exc:
                logging.error('Term review failed (%s)', describe(exc))
                raise DomainError('용어 사전 검토를 사용할 수 없습니다. 편집·저장은 계속 가능합니다.', 503) from None

    def analyze(self, text):
        """문장 하나의 후보를 위치순으로 정리하고 화면용 UTF-16 위치로 바꾼다.

        왜 UTF-16: 브라우저 문자열 위치는 UTF-16 코드 단위라서, 이모지 등 BMP 밖 문자가 있으면
                   파이썬 문자 위치와 어긋난다.

        호출: review (캐시에 없는 문장마다, 잠금 안)
        입력: text - 자막 한 줄. 출력: 후보 목록. 각 항목은 TermDictionary.inspect 의 항목에 'original'(일치한 원문)을
              더하고 start·end·change.start·change.end 를 UTF-16 위치로 바꾼 것이다. 위치순으로 정렬된다.
        """
        issues, _ = self.dictionary.inspect(text)

        # 파이썬 문자 위치 → UTF-16 코드 단위 위치. 앞부분을 UTF-16(BOM 없음)으로 바꾼 바이트 수의 절반이다.
        def utf16_index(position):
            return len(text[:position].encode('utf-16-le')) // 2

        # seen: 이미 낸 (시작, 끝, 제안). 사전의 서로 다른 행이 같은 자리에 같은 제안을 내면 한 번만 낸다.
        results, seen = [], set()
        for issue in sorted(issues, key=lambda issue: (issue['start'], issue['end'])):
            start, end = issue['start'], issue['end']
            original = text[start:end]
            identity = (start, end, issue['suggestion'])
            # 버리는 후보: 범위가 잘못됨 / 바꿔도 보이는 글자가 같음 / 이미 낸 것과 같음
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
