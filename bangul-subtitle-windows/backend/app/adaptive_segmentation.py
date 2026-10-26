"""Shared exact-source coverage contract for readable subtitle reconstruction."""
import math
import hashlib
import json
import re

from . import sentence_segmentation as language

def source_digest(segments):
    return hashlib.sha256(json.dumps(segments, ensure_ascii=False, sort_keys=True,
                                    separators=(',', ':')).encode('utf-8')).hexdigest()


def metrics(cue):
    duration = float(cue['end'] - cue['start'])
    chars = len(cue['text'])
    return {'duration': duration, 'characters': chars,
            'cps': chars / duration if duration > 0 else float('inf'),
            'line_proxy': math.ceil(chars / 24),
            'explicit_lines': cue['text'].count('\n') + 1}


def validate_timeline(cues, duration=None):
    previous = 0.0
    if duration is not None and (not math.isfinite(duration) or duration <= 0):
        raise ValueError('Invalid video duration')
    for cue in cues:
        a, b = cue['start'], cue['end']
        if (not isinstance(cue['text'], str) or not cue['text'].strip()
                or not math.isfinite(a) or not math.isfinite(b) or a < previous-1e-6 or b <= a
                or (duration is not None and b > duration+1e-6)):
            raise ValueError('Original or candidate subtitle timeline is unsafe')
        previous = b


def validate_candidate(sources, indices, cues, duration=None):
    """Exact coverage and exact source-slice text, not whitespace-normalized diff."""
    validate_timeline(cues, duration)
    coverage = {i: [] for i in indices}
    order = []
    for cue in cues:
        spans = cue['source_spans']
        parts = []
        for span in spans:
            i, a, b = span['source_index'], span['char_start'], span['char_end']
            if i not in coverage or not 0 <= a < b <= len(sources[i]['text']):
                raise ValueError('Unsafe source range')
            coverage[i].append((a, b))
            order.append((i, a))
            parts.append(sources[i]['text'][a:b])
        # Only a declared single space between different source segments is new.
        if cue['text'] != ' '.join(parts):
            raise ValueError('Candidate text does not match exact source spans')
    if order != sorted(order):
        raise ValueError('Source order changed')
    for i, ranges in coverage.items():
        cursor = 0
        for a, b in ranges:
            if a != cursor:
                raise ValueError('Missing or duplicated source characters')
            cursor = b
        if cursor != len(sources[i]['text']):
            raise ValueError('Incomplete source coverage')
    if cues[0]['start'] != sources[indices[0]]['start'] or cues[-1]['end'] != sources[indices[-1]]['end']:
        raise ValueError('Outer speech bounds changed')


def _language(text, analyzer=None):
    with language._lock:
        kiwi = analyzer if analyzer is not None else language._analyzer()
        sentences = kiwi.split_into_sents(text, return_tokens=True)
    tokens = [t for s in sentences for t in (s.tokens or [])]
    return {s.end for s in sentences}, tokens


def _dialogue_marker(text):
    return bool(re.search(r'(?:^|\n)\s*[-–—]|\[[^\]\n]{1,30}\]', text))


def adaptive_regroup(segments, duration=None, report=None, analyzer=None):
    from .subtitle_reflow import readable_regroup
    return readable_regroup(segments,duration,report,mode='adaptive',analyzer=analyzer)
