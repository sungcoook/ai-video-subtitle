"""
sentence_segmentation.py - '문장' 분할 방식: 원문과 실제 단어 시각을 그대로 써서 문장 단위로 자막을 다시 묶는다.

전체 흐름에서의 위치:
  segmentation.segment_subtitles(mode='sentence') → sentence_regroup() → 표시·편집용 자막
  다른 모듈이 쓰는 공용 도구:
    kiwi_lock·kiwi_analyzer - 형태소 분석기 Kiwi 하나를 앱 전체가 함께 쓴다(adaptive_segmentation, 테스트 픽스처)
    timed_units             - 원문을 실제 시각이 있는 단위로 나눈다(subtitle_reflow._atoms)
    is_protected_pair       - 사이를 끊으면 안 되는 두 조각인지(subtitle_reflow._boundaries)

원칙:
  1. 원문 문자만 쓴다. Kiwi 토큰은 '여기서 끊어도 되는가'의 증거일 뿐, 토큰 모양으로 원문을 바꾸지 않는다.
  2. 시각은 실제 단어 시각이나 원본 구간 전체만 쓴다. 글자 수에 비례한 시각 추정은 하지 않는다.
  3. 아래 한도(64자·8초·휴지 1.2초/0.35초·분석 1,800자)는 초기 가독성 경험값이며,
     측정으로 찾은 최적값이 아니다(검증: tests/test_readable_cues.py, tests/test_basis_segmentation.py).
  4. 검증(원문 보존·시간 순서)에 실패하면 Whisper 원구간을 그대로 돌려주고 화면에 이유를 알린다.

알고리즘:
  1. timed_units: 원본 구간들을 한 문자열로 잇고, 단어 시각이 원문과 정확히 맞으면 어절 단위,
     아니면 원본 구간 통째로 단위를 만든다.
  2. 긴 휴지(1.2초 이상)나 분석 한도(1,800자)에서 블록을 나눈다.
  3. 블록마다 Kiwi 로 문장 끝·종결/연결 어미를 찾아 경계 점수를 매기고,
     64자·8초를 넘으면 가장 좋은 경계에서, 문장 끝이면 그 자리에서 자른다.

의존:
    kiwipiepy - Kiwi (지연 생성, 단일 작업자, 오타 교정 사전 없이)
"""
import bisect
import logging
import math
import re
import threading
from copy import deepcopy

# ---------------------------------------------------------------------------
# 한도와 패턴 (경험값, 위 원칙 3 참고)
# ---------------------------------------------------------------------------

MAX_CHARS = 64                # 문장 자막 한 개의 목표 최대 글자 수
MAX_SECONDS = 8.0             # 자막 한 개의 목표 최대 길이(초)
LONG_PAUSE = 1.2              # 이 이상 쉬면 블록(분석 단위)을 나눈다(초)
SENTENCE_PAUSE = 0.35         # 문장 끝 후보를 문장 끝으로 인정하는 최소 휴지(초)
ANALYSIS_CHARS = 1800         # Kiwi 에 한 번에 넘기는 최대 글자 수(분석 비용 제한)
MIN_CUT_CHARS = 20            # 길이 초과로 자를 때, 앞 자막이 최소 이만큼은 되어야 하는 글자 수
MIN_CUT_SECONDS = 2           # 또는 최소 이만큼의 길이(초)
SHORT_TAIL_CHARS = 12         # 블록 끝에 이보다 짧은 꼬리만 남기는 자리는 피한다
MIN_SENTENCE_CHARS = 4        # 문장 끝에서 자를 때 자막의 최소 글자 수
MIN_SENTENCE_SECONDS = .6     # 문장 끝에서 자를 때 자막의 최소 길이(초)

# 문장 부호·기호 태그. 경계 앞의 '마지막 어휘 토큰'을 찾을 때 건너뛴다.
PUNCTUATION_TAGS = ('SF', 'SP', 'SS', 'SE', 'SO', 'SW', 'W_')

# 예: "하나, 둘, 셋" — 숫자 세기 조각끼리는 끊지 않는다
_COUNT = re.compile(r'^(?:하나|둘|셋|넷|다섯|여섯|일|이|삼|시작)[,~!?.…]*$')
# 예: "첫 번째", "3번째" — 서수 뒤에서 끊지 않는다
_ORDINAL = re.compile(r'(?:첫|두|세|네|다섯|여섯|\d+)\s*번째[,~]*$')
_SENTENCE_PUNCTUATION = re.compile(r'[.!?。！？]["\'”’)]*$')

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
    if _ORDINAL.search(left) or left.rstrip(',~').endswith('번째') or right.startswith('번째'):
        return True
    # ASR 단어 경계에 걸친 숫자 시각·날짜 표현은 함께 둔다.
    return bool(re.search(r'\d+(?:시|분|년|월)?$', left)
                and re.match(r'(?:\d+(?:시|분|초|일|월)|시|분|초)', right))


# ---------------------------------------------------------------------------
# 문장 분할
# ---------------------------------------------------------------------------

def sentence_regroup(segments, analyzer=None):
    """'문장' 방식 자막을 만든다.

    호출: segmentation.segment_subtitles(mode='sentence') (테스트가 이 이름을 patch 한다)
    입력: segments - 원본 인식 결과, analyzer - 테스트용 Kiwi 대체물(없으면 공용 Kiwi)
    출력: (cues, timing, note)
          cues   - [{'start','end','text','source_indices'}]
          timing - 'sentence-word' / 'sentence-segment' / 'sentence-mixed' / 실패 시 'original-fallback'
          note   - 화면 안내 문구 또는 None
    실패: 어떤 예외든 원본을 그대로 돌려준다(인식 문구를 잃지 않음).
    """
    if not segments:
        return [], 'sentence-segment', None
    try:
        # ── 1. 시각 단위와 분석 블록 ──
        text, units, modes = timed_units(segments)
        blocks, current = [], []
        for unit in units:
            if current and (unit['start'] - current[-1]['end'] >= LONG_PAUSE
                            or unit['hi'] - current[0]['lo'] > ANALYSIS_CHARS):
                blocks.append(current)
                current = []
            if unit['hi'] - unit['lo'] > ANALYSIS_CHARS:
                raise ValueError('untimed source exceeds bounded analysis size')
            current.append(unit)
        if current:
            blocks.append(current)

        # ── 2. 블록별 문장 분할 (Kiwi 하나를 잠그고 쓴다) ──
        with kiwi_lock:
            kiwi = analyzer if analyzer is not None else kiwi_analyzer()
            result = [cue for block in blocks for cue in _split_block(text, block, kiwi)]

        # ── 3. 원문 보존·시간 순서 검증 ──
        if _compact(''.join(cue['text'] for cue in result)) != _compact(text):
            raise ValueError('text conservation failed')
        previous = 0.0
        for cue in result:
            if (not cue['text'] or cue['start'] < previous or cue['end'] <= cue['start']
                    or not math.isfinite(cue['end'])):
                raise ValueError('output timeline validation failed')
            previous = cue['end']

        if modes == {'word'}:
            timing = 'word'
        elif modes == {'segment'}:
            timing = 'segment'
        else:
            timing = 'mixed'
        oversized = any(len(cue['text']) > MAX_CHARS or cue['end'] - cue['start'] > MAX_SECONDS
                        for cue in result)
        note = '정확한 시간·구절 경계를 우선하여 일부 구간은 가독성 목표보다 길게 유지했습니다.' if oversized else None
        return result, 'sentence-' + timing, note
    except Exception as exc:
        # 후처리가 실패해도 인식된 원문은 지킨다.
        logging.warning('Sentence segmentation fell back (%s)', type(exc).__name__)
        return (deepcopy(segments), 'original-fallback',
                '문장 분석 또는 텍스트·시간 검증을 통과하지 못해 Whisper 원구간을 유지했습니다.')


# ---------------------------------------------------------------------------
# 내부 보조 함수
# ---------------------------------------------------------------------------

def _compact(text):
    return re.sub(r'\s+', '', text)


def _boundary_signals(text, units, analyzer):
    """블록 안 이웃 단위 사이마다 (문장 끝인가, 보호 경계인가, 경계 점수)를 매긴다.

    점수: 종결 어미 4 > 연결 어미 3 > 쉼표 2 > 원본 구간 경계 1 > 그 외 0, 휴지 0.35초 이상이면 +2.
          길이 초과로 어디서든 잘라야 할 때 점수가 높은 경계를 고른다.
    """
    base, stop = units[0]['lo'], units[-1]['hi']
    sentences = analyzer.split_into_sents(text[base:stop], return_tokens=True)
    candidates = {sentence.end + base for sentence in sentences}
    tokens = sorted((token for sentence in sentences for token in (sentence.tokens or [])),
                    key=lambda token: token.end)
    token_ends = [token.end + base for token in tokens]
    boundaries = []
    for index, left in enumerate(units[:-1]):
        right = units[index + 1]
        left_text = text[left['lo']:left['hi']]
        right_text = text[right['lo']:right['hi']]
        # 왼쪽 단위의 마지막 어휘 토큰을 찾는다. 문장 부호는 별도 토큰이라 건너뛴다.
        position = bisect.bisect_right(token_ends, left['hi']) - 1
        while position >= 0 and tokens[position].tag.startswith(PUNCTUATION_TAGS):
            position -= 1
        tag = tokens[position].tag if position >= 0 and token_ends[position] > left['lo'] else ''
        gap = right['start'] - left['end']
        candidate = any(left['hi'] <= end <= right['lo'] for end in candidates)
        punctuation = bool(_SENTENCE_PUNCTUATION.search(left_text))
        protected = is_protected_pair(left_text, right_text)
        connective = tag.startswith('EC')
        terminal = tag.startswith('EF')
        sentence = not protected and not connective and (
            (candidate and (terminal or punctuation or gap >= SENTENCE_PAUSE))
            or (terminal and gap >= SENTENCE_PAUSE) or punctuation)
        if terminal:
            score = 4
        elif connective:
            score = 3
        elif left_text.rstrip().endswith(','):
            score = 2
        elif left['source'] != right['source']:
            score = 1
        else:
            score = 0
        if gap >= SENTENCE_PAUSE:
            score += 2
        boundaries.append((sentence, protected, score))
    return boundaries


def _split_block(text, units, analyzer):
    """분석 블록 하나를 자막 목록으로 자른다.

    규칙: 64자 또는 8초를 넘기면, 보호되지 않고 앞 자막이 20자·2초 이상 되는 경계 중
          (꼬리가 12자 이상 남는가, 경계 점수, 뒤쪽 위치) 순으로 가장 좋은 곳에서 자른다.
          그 전에 문장 끝 경계를 만나고 자막이 4자·0.6초 이상이면 그 자리에서 자른다.
    """
    boundaries = _boundary_signals(text, units, analyzer)
    ranges, begin, index = [], 0, 0
    while index < len(units):
        chars = units[index]['hi'] - units[begin]['lo']
        duration = units[index]['end'] - units[begin]['start']
        if index > begin and (chars > MAX_CHARS or duration > MAX_SECONDS):
            choices = [cut for cut in range(begin, index) if not boundaries[cut][1]
                       and (units[cut]['hi'] - units[begin]['lo'] >= MIN_CUT_CHARS
                            or units[cut]['end'] - units[begin]['start'] >= MIN_CUT_SECONDS)]
            if choices:
                # 끝에 짧은 보조 용언·맺음말만 홀로 남기는 자리는 피한다.
                def rank(cut):
                    tail = units[-1]['hi'] - units[cut + 1]['lo']
                    return (tail >= SHORT_TAIL_CHARS, boundaries[cut][2], cut)
                cut = max(choices, key=rank)
                ranges.append((begin, cut))
                begin, index = cut + 1, cut + 1
                continue
        if (index < len(units) - 1 and boundaries[index][0] and chars >= MIN_SENTENCE_CHARS
                and duration >= MIN_SENTENCE_SECONDS):
            ranges.append((begin, index))
            begin = index + 1
        index += 1
    if begin < len(units):
        ranges.append((begin, len(units) - 1))
    return [dict(start=units[first]['start'], end=units[last]['end'],
                 text=text[units[first]['lo']:units[last]['hi']].strip(),
                 source_indices=list(dict.fromkeys(unit['source'] for unit in units[first:last + 1])))
            for first, last in ranges]
