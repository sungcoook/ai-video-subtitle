"""Selective, auditable changes to Whisper cues; never a full sentence rewrite.

Thresholds are initial product heuristics. Human viewing quality is unverified.
Source character spans, including whitespace, partition each original exactly.
"""
import math
import hashlib
import json
import re
from copy import deepcopy

from . import sentence_segmentation as language

MIN_DURATION = 5 / 6
LONG_DURATION = 7.0
MAX_CHARS = 48
SOFT_CHARS = 32
CPS_LIMIT = 12.0
CPS_TOLERANCE = .5
MAX_ANALYSIS_CHARS = 1200
MERGE_GAP = .15
MAX_EARLY_REVEAL = .8


def source_digest(segments):
    return hashlib.sha256(json.dumps(segments, ensure_ascii=False, sort_keys=True,
                                    separators=(',', ':')).encode('utf-8')).hexdigest()


def metrics(cue):
    duration = cue['end'] - cue['start']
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
                or not math.isfinite(a) or not math.isfinite(b) or a < previous or b <= a
                or (duration is not None and b > duration)):
            raise ValueError('Original or candidate subtitle timeline is unsafe')
        previous = b


def _span(index, lo, hi):
    return {'source_index': index, 'char_start': lo, 'char_end': hi}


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


def _tag(tokens, end):
    lexical = [t for t in tokens if t.end <= end and not t.tag.startswith(('SF', 'SP', 'SS', 'SE', 'SO', 'SW', 'W_'))]
    return lexical[-1].tag if lexical else ''


def _dialogue_marker(text):
    return bool(re.search(r'(?:^|\n)\s*[-–—]|\[[^\]\n]{1,30}\]', text))


def _split(source, index, analyzer=None):
    text = source['text']
    if len(text) > MAX_ANALYSIS_CHARS:
        return None, 'analysis_size_limit'
    if _dialogue_marker(text):
        return None, 'possible_speaker_boundary'
    if text != text.strip():
        return None, 'ambiguous_outer_whitespace'
    joined, units, modes = language._units([source])
    if modes != {'word'} or len(units) < 2:
        return None, 'reliable_word_times_unavailable'
    ends, tokens = _language(text, analyzer)
    before = metrics(source)
    choices = []
    for i, left in enumerate(units[:-1]):
        right = units[i+1]
        cut = left['hi']
        if language._protected(text[left['lo']:cut], text[right['lo']:right['hi']]):
            continue
        tag = _tag(tokens, cut)
        gap = right['start'] - left['end']
        terminal = tag.startswith('EF')
        connective = tag.startswith('EC')
        punctuation = bool(re.search(r'[.!?,。！？]["\'”’)]*$', text[:cut]))
        linguistic = cut in ends or terminal or (connective and gap >= MERGE_GAP) or punctuation
        if not linguistic or (not terminal and gap < MERGE_GAP):
            continue
        cues = [dict(start=source['start'], end=left['end'], text=text[:cut],
                     source_spans=[_span(index, 0, cut)]),
                dict(start=right['start'], end=source['end'], text=text[cut:],
                     source_spans=[_span(index, cut, len(text))])]
        after = [metrics(c) for c in cues]
        # Never fix a long cue by making flashes or increasing peak reading load.
        if (any(m['duration'] < MIN_DURATION or m['characters'] > MAX_CHARS
                or m['cps'] > min(CPS_LIMIT, before['cps'] + CPS_TOLERANCE) for m in after)
                or max(m['duration'] for m in after) >= before['duration']):
            continue
        choices.append((max(m['characters'] for m in after), abs(after[0]['duration']-after[1]['duration']), cues))
    if not choices:
        return None, 'no_nonworsening_timed_boundary'
    return min(choices, key=lambda item:item[:2])[2], 'long_cue_safe_linguistic_word_boundary'


def _merge(left, right, index, analyzer=None):
    # Whisper in this app has no diarization. Missing speaker identity vetoes
    # merging, regardless of punctuation or a short silence.
    if not left.get('speaker_id') or left.get('speaker_id') != right.get('speaker_id'):
        return None, 'speaker_identity_unavailable_or_different'
    if _dialogue_marker(left['text']) or _dialogue_marker(right['text']):
        return None, 'possible_speaker_boundary'
    if any(s['text'] != s['text'].strip() for s in (left, right)):
        return None, 'ambiguous_outer_whitespace'
    gap = right['start']-left['end']
    if not 0 <= gap <= MERGE_GAP or right['start']-left['start'] > MAX_EARLY_REVEAL:
        return None, 'merge_timing_or_early_reveal_risk'
    merged = dict(start=left['start'], end=right['end'], text=left['text']+' '+right['text'],
                  source_spans=[_span(index, 0, len(left['text'])), _span(index+1, 0, len(right['text']))])
    m = metrics(merged)
    if not 1 <= m['duration'] <= 4 or m['characters'] > SOFT_CHARS or m['cps'] > CPS_LIMIT:
        return None, 'merge_reading_load_or_duration'
    if len(merged['text']) > MAX_ANALYSIS_CHARS:
        return None, 'analysis_size_limit'
    _, tokens = _language(left['text'], analyzer)
    if not _tag(tokens, len(left['text'])).startswith('EC'):
        return None, 'insufficient_continuation_evidence'
    return [merged], 'short_cue_known_speaker_connective'


def adaptive_regroup(segments, duration=None, report=None, analyzer=None):
    """Apply local candidates; an invalid original timeline is never stored anew."""
    validate_timeline(segments, duration)
    result, decisions, coverage, i = [], [], [], 0
    while i < len(segments):
        source = segments[i]
        m = metrics(source)
        long = m['characters'] > MAX_CHARS or (m['duration'] > LONG_DURATION and m['characters'] > SOFT_CHARS)
        short = m['duration'] < MIN_DURATION
        if not long and not short and m['cps'] <= CPS_LIMIT and m['explicit_lines'] <= 2:
            result.append(deepcopy(source))
            coverage.append({**source,'source_spans':[_span(i,0,len(source['text']))]})
            i += 1
            continue
        candidate, consumed, reason = None, 1, 'reading_load_requires_manual_review'
        try:
            if long:
                candidate, reason = _split(source, i, analyzer)
            elif short and i+1 < len(segments):
                candidate, reason = _merge(source, segments[i+1], i, analyzer)
                if candidate: consumed = 2
            elif short:
                reason = 'no_safe_neighbor'
            if candidate:
                validate_candidate(segments, list(range(i, i+consumed)), candidate, duration)
                neighbors = (result[-1:] + candidate + segments[i+consumed:i+consumed+1])
                validate_timeline(neighbors, duration)
        except Exception as exc:
            candidate, consumed, reason = None, 1, 'candidate_rejected_'+type(exc).__name__
        decisions.append({'source_indices':list(range(i, i+consumed)),
            'action':('merge' if consumed==2 else 'split') if candidate else 'keep',
            'reason':reason, 'before':[metrics(s) for s in segments[i:i+consumed]],
            'after':[metrics(s) for s in candidate] if candidate else [m],
            'outputs':[{k:c[k] for k in ('start','end','source_spans')} for c in candidate] if candidate else []})
        result.extend(candidate if candidate else [deepcopy(source)])
        coverage.extend(candidate if candidate else [{**source,'source_spans':[_span(i,0,len(source['text']))]}])
        i += consumed
    # Every changed interval has exact source coverage. Also check all neighbors.
    validate_timeline(result, duration)
    if segments:
        validate_candidate(segments,list(range(len(segments))),coverage,duration)
    applied = sum(d['action'] != 'keep' for d in decisions)
    audit = {'version':1, 'source_digest':source_digest(segments), 'source_count':len(segments),
             'viewing_quality':'unverified', 'text_integrity':'exact_source_spans',
             'duration_checked':duration is not None, 'applied':applied,
             'reviewed':len(decisions), 'decisions':decisions}
    if report is not None: report.update(audit)
    actions={d['action'] for d in decisions if d['action']!='keep'}
    timing=('adaptive-mixed' if len(actions)>1 else 'adaptive-word' if 'split' in actions
            else 'adaptive-segment' if 'merge' in actions else 'adaptive-original')
    return result, timing, f'가독성 실험: {applied}곳 조정 / {len(decisions)}곳 검토. 시청 가독성 개선 검증 전.'
