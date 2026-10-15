"""Conservative sentence-first regrouping using original text and measured bounds.

All limits are initial readability heuristics, not measured optimal thresholds.
Kiwi tokens are boundary evidence only: their forms never replace source text.
"""
import bisect
import math
import logging
import re
import threading
from copy import deepcopy

MAX_CHARS = 64
MAX_SECONDS = 8.0
LONG_PAUSE = 1.2
SENTENCE_PAUSE = 0.35
ANALYSIS_CHARS = 1800
_lock = threading.Lock()
_kiwi = None
_count = re.compile(r'^(?:하나|둘|셋|넷|다섯|여섯|일|이|삼|시작)[,~!?.…]*$')
_ordinal = re.compile(r'(?:첫|두|세|네|다섯|여섯|\d+)\s*번째[,~]*$')


def _analyzer():
    global _kiwi
    if _kiwi is None:
        from kiwipiepy import Kiwi
        _kiwi = Kiwi(num_workers=1, load_typo_dict=False, typos=None)
    return _kiwi


def _compact(text):
    return re.sub(r'\s+', '', text)


def _units(segments):
    """Only real word times or entire source segments, never proportional times."""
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
        joined = ''.join(w['word'] for w in words)
        local, cursor, last = [], 0, start
        if words and joined.strip() == source:
            leading = len(joined) - len(joined.lstrip())
            for word in words:
                a, b = float(word['start']), float(word['end'])
                part = word['word']
                lo = max(0, cursor - leading)
                hi = min(len(source), cursor + len(part) - leading)
                if not (math.isfinite(a) and math.isfinite(b) and start <= a < b <= end and a >= last):
                    local = []
                    break
                # An ASR word may be only part of a Korean eojeol. Never cut it.
                if local and not part[:1].isspace():
                    local[-1].update(hi=offset + hi, end=b)
                elif hi > lo and source[lo:hi].strip():
                    local.append(dict(lo=offset+lo, hi=offset+hi, start=a, end=b, source=index))
                cursor += len(part)
                last = b
        if local and local[0]['lo'] == offset and local[-1]['hi'] == len(text):
            units.extend(local)
            modes.add('word')
        else:
            units.append(dict(lo=offset, hi=len(text), start=start, end=end, source=index))
            modes.add('segment')
    return text, units, modes


def _protected(left, right):
    a, b = left.strip(), right.strip()
    if _count.fullmatch(a) and _count.fullmatch(b):
        return True
    if _ordinal.search(a) or a.rstrip(',~').endswith('번째') or b.startswith('번째'):
        return True
    # Keep numeric time/date expressions together when they span ASR words.
    return bool(re.search(r'\d+(?:시|분|년|월)?$', a)
                and re.match(r'(?:\d+(?:시|분|초|일|월)|시|분|초)', b))


def _block(text, units, analyzer):
    base, stop = units[0]['lo'], units[-1]['hi']
    source = text[base:stop]
    sentences = analyzer.split_into_sents(source, return_tokens=True)
    candidates = {s.end + base for s in sentences}
    tokens = sorted((t for s in sentences for t in (s.tokens or [])), key=lambda t: t.end)
    token_ends = [t.end + base for t in tokens]
    boundaries = []
    for i, left in enumerate(units[:-1]):
        right = units[i+1]
        left_text = text[left['lo']:left['hi']]
        right_text = text[right['lo']:right['hi']]
        # Find the last lexical token in the left unit; punctuation is separate.
        pos = bisect.bisect_right(token_ends, left['hi']) - 1
        while pos >= 0 and tokens[pos].tag.startswith(('SF', 'SP', 'SS', 'SE', 'SO', 'SW', 'W_')):
            pos -= 1
        tag = tokens[pos].tag if pos >= 0 and token_ends[pos] > left['lo'] else ''
        gap = right['start'] - left['end']
        candidate = any(left['hi'] <= c <= right['lo'] for c in candidates)
        punctuation = bool(re.search(r'[.!?。！？]["\'”’)]*$', left_text))
        protected = _protected(left_text, right_text)
        connective = tag.startswith('EC')
        terminal = tag.startswith('EF')
        sentence = not protected and not connective and (
            (candidate and (terminal or punctuation or gap >= SENTENCE_PAUSE))
            or (terminal and gap >= SENTENCE_PAUSE) or punctuation)
        score = (4 if terminal else 3 if connective else 2 if left_text.rstrip().endswith(',')
                 else 1 if left['source'] != right['source'] else 0)
        if gap >= SENTENCE_PAUSE:
            score += 2
        boundaries.append((sentence, protected, score))

    ranges, begin, i = [], 0, 0
    while i < len(units):
        chars = units[i]['hi'] - units[begin]['lo']
        duration = units[i]['end'] - units[begin]['start']
        if i > begin and (chars > MAX_CHARS or duration > MAX_SECONDS):
            choices = [j for j in range(begin, i) if not boundaries[j][1]
                       and (units[j]['hi']-units[begin]['lo'] >= 20
                            or units[j]['end']-units[begin]['start'] >= 2)]
            if choices:
                # Avoid leaving only a short auxiliary/closing phrase at the end.
                def rank(j):
                    tail = units[-1]['hi'] - units[j+1]['lo']
                    return (tail >= 12, boundaries[j][2], j)
                cut = max(choices, key=rank)
                ranges.append((begin, cut))
                begin, i = cut+1, cut+1
                continue
        if (i < len(units)-1 and boundaries[i][0] and chars >= 4
                and duration >= .6):
            ranges.append((begin, i))
            begin = i+1
        i += 1
    if begin < len(units):
        ranges.append((begin, len(units)-1))
    return [dict(start=units[a]['start'], end=units[b]['end'],
                 text=text[units[a]['lo']:units[b]['hi']].strip(),
                 source_indices=list(dict.fromkeys(u['source'] for u in units[a:b+1])))
            for a, b in ranges]


def sentence_regroup(segments, analyzer=None):
    """Return cues, timing provenance, and an optional visible diagnostic note."""
    if not segments:
        return [], 'sentence-segment', None
    try:
        text, units, modes = _units(segments)
        blocks, current = [], []
        for unit in units:
            if current and (unit['start']-current[-1]['end'] >= LONG_PAUSE
                            or unit['hi']-current[0]['lo'] > ANALYSIS_CHARS):
                blocks.append(current)
                current = []
            if unit['hi']-unit['lo'] > ANALYSIS_CHARS:
                raise ValueError('untimed source exceeds bounded analysis size')
            current.append(unit)
        if current:
            blocks.append(current)
        # One lazy, single-worker Kiwi instance. No spelling/spacing/typo API.
        with _lock:
            kiwi = analyzer if analyzer is not None else _analyzer()
            result = [cue for block in blocks for cue in _block(text, block, kiwi)]
        if _compact(''.join(s['text'] for s in result)) != _compact(text):
            raise ValueError('text conservation failed')
        previous = 0.0
        for cue in result:
            if (not cue['text'] or cue['start'] < previous or cue['end'] <= cue['start']
                    or not math.isfinite(cue['end'])):
                raise ValueError('output timeline validation failed')
            previous = cue['end']
        timing = 'word' if modes == {'word'} else 'segment' if modes == {'segment'} else 'mixed'
        oversized = any(len(s['text']) > MAX_CHARS or s['end']-s['start'] > MAX_SECONDS for s in result)
        note = '정확한 시간·구절 경계를 우선하여 일부 구간은 가독성 목표보다 길게 유지했습니다.' if oversized else None
        return result, 'sentence-'+timing, note
    except Exception as exc:
        # Preserve recognized source text even if postprocessing fails.
        logging.warning('Sentence segmentation fell back (%s)', type(exc).__name__)
        return deepcopy(segments), 'original-fallback', '문장 분석 또는 텍스트·시간 검증을 통과하지 못해 Whisper 원구간을 유지했습니다.'
