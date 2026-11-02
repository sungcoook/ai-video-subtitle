"""
sentence_segmentation.py - 자막 분할 모듈들이 함께 쓰는 한국어 처리 도구(Kiwi·시각 단위·보호 쌍).

전체 흐름에서의 위치:
  kiwi_lock·kiwi_analyzer - 형태소 분석기 Kiwi 하나를 앱 전체가 함께 쓴다(adaptive_segmentation, 테스트 픽스처)
  timed_units             - 원문을 실제 시각이 있는 단위로 나눈다(subtitle_reflow._atoms)
  is_protected_pair       - 사이를 끊으면 안 되는 두 조각인지(subtitle_reflow._boundaries)
  MAX_CHARS·MAX_SECONDS·LONG_PAUSE·PUNCTUATION_TAGS - subtitle_reflow 가 쓰는 가독성 한도

원칙:
  1. 원문 문자만 쓴다. Kiwi 토큰은 '여기서 끊어도 되는가'의 증거일 뿐, 토큰 모양으로 원문을 바꾸지 않는다.
  2. 시각은 실제 단어 시각이나 원본 구간 전체만 쓴다. 글자 수에 비례한 시각 추정은 하지 않는다.
  3. 한도(64자·8초·휴지 1.2초)는 초기 가독성 경험값이며 측정으로 찾은 최적값이 아니다
     (검증: tests/test_readable_cues.py, tests/test_basis_segmentation.py).

'문장' 분할 방식(sentence_regroup)은 화면에서 고를 수 없게 된 뒤 2026-11-02 코드 다이어트 4단계에서 삭제했다.
옛 작업의 segmentation_mode='sentence' 행은 Store 가 읽을 때 'auto' 로 본다.

의존:
    kiwipiepy - Kiwi (지연 생성, 단일 작업자, 오타 교정 사전 없이)
"""
import math
import re
import threading

# ---------------------------------------------------------------------------
# 한도와 패턴 (경험값, 위 원칙 3 참고)
# ---------------------------------------------------------------------------

MAX_CHARS = 64                # 문장 자막 한 개의 목표 최대 글자 수
MAX_SECONDS = 8.0             # 자막 한 개의 목표 최대 길이(초)
LONG_PAUSE = 1.2              # 이 이상 쉬면 블록(분석 단위)을 나눈다(초)

# 문장 부호·기호 태그. 경계 앞의 '마지막 어휘 토큰'을 찾을 때 건너뛴다.
PUNCTUATION_TAGS = ('SF', 'SP', 'SS', 'SE', 'SO', 'SW', 'W_')

# 예: "하나, 둘, 셋" — 숫자 세기 조각끼리는 끊지 않는다
_COUNT = re.compile(r'^(?:하나|둘|셋|넷|다섯|여섯|일|이|삼|시작)[,~!?.…]*$')

kiwi_lock = threading.Lock()   # Kiwi 인스턴스는 한 번에 한 호출만 쓴다
_kiwi = None

# ---------------------------------------------------------------------------
# 공용 도구 (다른 모듈도 쓴다)
# ---------------------------------------------------------------------------

def kiwi_analyzer():
    """앱 전체가 함께 쓰는 Kiwi 를 처음 부를 때 만든다. 호출자는 kiwi_lock 을 잡고 써야 한다.

    맞춤법·띄어쓰기·오타 교정 기능은 쓰지 않는다(원문을 바꾸지 않기 위해).
    """
    global _kiwi
    if _kiwi is None:
        from kiwipiepy import Kiwi
        _kiwi = Kiwi(num_workers=1, load_typo_dict=False, typos=None)
    return _kiwi

def timed_units(segments):
    """원본 구간들을 공백 한 칸으로 이은 문자열과, 실제 시각이 있는 단위 목록을 만든다.

    입력: segments - [{'start': 초, 'end': 초, 'text', 'words'?: [{'start','end','word'}]}] (시간순)
    출력: (text, units, modes)
          units - [{'lo','hi': text 안 문자 위치, 'start','end': 초, 'source': 원본 번호}]
          modes - {'word'} / {'segment'} / 둘 다. 구간마다 단어 시각을 썼는지 통째로 썼는지
    규칙: 단어 이어 붙인 문자열이 원문과 정확히 같고 시각이 모두 유효하면 단어 단위,
          아니면 원본 구간 하나를 한 단위로 둔다(비례 시각을 만들지 않음).
          ASR 단어가 한국어 어절의 일부일 수 있으므로, 앞 공백이 없는 단어는 앞 단위에 붙인다.
    실패: 원본 시각 역전·빈 문구 → ValueError
    """
    text, units, modes = '', [], set()
    previous = 0.0
    for index, segment in enumerate(segments):
        start, end = float(segment['start']), float(segment['end'])
        raw = segment['text']
        if (not isinstance(raw, str) or not raw.strip() or not math.isfinite(start)
                or not math.isfinite(end) or start < previous or end <= start):
            raise ValueError('invalid original timeline or text')
        previous = end
        source = raw.strip()
        if text:
            text += ' '
        offset = len(text)
        text += source

        words = segment.get('words') or []
        joined = ''.join(word['word'] for word in words)
        local, cursor, last = [], 0, start
        if words and joined.strip() == source:
            leading = len(joined) - len(joined.lstrip())   # 첫 단어 앞 공백(원문에서는 strip 됨)
            for word in words:
                word_start, word_end = float(word['start']), float(word['end'])
                part = word['word']
                lo = max(0, cursor - leading)
                hi = min(len(source), cursor + len(part) - leading)
                if not (math.isfinite(word_start) and math.isfinite(word_end)
                        and start <= word_start < word_end <= end and word_start >= last):
                    local = []
                    break
                # ASR 단어가 한국어 어절의 일부일 수 있다. 어절 가운데를 끊지 않는다.
                if local and not part[:1].isspace():
                    local[-1].update(hi=offset + hi, end=word_end)
                elif hi > lo and source[lo:hi].strip():
                    local.append(dict(lo=offset + lo, hi=offset + hi, start=word_start, end=word_end,
                                      source=index))
                cursor += len(part)
                last = word_end
        if local and local[0]['lo'] == offset and local[-1]['hi'] == len(text):
            units.extend(local)
            modes.add('word')
        else:
            units.append(dict(lo=offset, hi=len(text), start=start, end=end, source=index))
            modes.add('segment')
    return text, units, modes

def is_protected_pair(left, right):
    """left 와 right 사이를 자막 경계로 끊으면 안 되는지.

    보호: 숫자 세기끼리("하나, 둘"), 서수("두 번째"), 시각·날짜 표현("3시 | 20분", "2026년 | 10월")
    """
    left, right = left.strip(), right.strip()
    if _COUNT.fullmatch(left) and _COUNT.fullmatch(right):
        return True
    # 서수("두 번째", "3번째"): '번째'로 끝나거나 '번째'로 시작하면 끊지 않는다
    if left.rstrip(',~').endswith('번째') or right.startswith('번째'):
        return True
    # ASR 단어 경계에 걸친 숫자 시각·날짜 표현은 함께 둔다.
    return bool(re.search(r'\d+(?:시|분|년|월)?$', left)
                and re.match(r'(?:\d+(?:시|분|초|일|월)|시|분|초)', right))
