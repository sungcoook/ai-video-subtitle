"""Deterministic subtitle regrouping; original recognition data stays untouched."""
import math
import re
from copy import deepcopy


def validate_interval(seconds):
    if seconds is None:
        return
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or not 1 <= seconds <= 60:
        raise ValueError('interval_seconds must be between 1 and 60, or null')


def validate_mode(seconds, mode=None):
    validate_interval(seconds)
    mode = mode or ('auto' if seconds is None else 'time')
    if mode not in ('adaptive', 'sentence', 'auto', 'time') or ((mode == 'time') != (seconds is not None)):
        raise ValueError('segmentation mode and interval do not match')
    return mode


def segment_subtitles(segments, seconds, mode=None, duration=None, report=None):
    mode = validate_mode(seconds, mode)
    if mode == 'adaptive':
        from .adaptive_segmentation import adaptive_regroup
        return adaptive_regroup(segments, duration, report)
    if mode == 'sentence':
        from .sentence_segmentation import sentence_regroup
        return sentence_regroup(segments)
    if mode == 'auto':
        from .subtitle_reflow import readable_regroup
        return readable_regroup(segments,duration,report,mode='auto')
    result, timing = regroup(segments, seconds)
    return result, timing, None


def _atoms(segment):
    text = segment['text']
    words = segment.get('words') or []
    # Some recognizers provide token text that differs from the final segment.
    # In that case use the segment text rather than losing/changing any content.
    if words and ''.join(w['word'] for w in words).strip() == text.strip():
        previous = float(segment['start'])
        result = []
        for word in words:
            start, end = float(word['start']), float(word['end'])
            if not (math.isfinite(start) and math.isfinite(end) and end >= start):
                break
            start = max(previous, start, float(segment['start']))
            end = min(float(segment['end']), max(start, end))
            if end < start:
                break
            result.append({'start': start, 'end': end, 'text': word['word']})
            previous = end
        else:
            # Point-only word times cannot bound a cue; use the segment estimate.
            if result[-1]['end'] > result[0]['start']:
                return result, 'word'
    # Safe fallback: split only at existing whitespace boundaries and estimate
    # timing proportionally. A single unspaced word is never cut into characters.
    pieces = re.findall(r'\s*\S+', text)
    total = sum(len(p) for p in pieces)
    duration = max(0, segment['end'] - segment['start'])
    offset, result = 0, []
    for piece in pieces:
        start = segment['start'] + duration * offset / total
        offset += len(piece)
        end = segment['start'] + duration * offset / total
        result.append({'start': start, 'end': end, 'text': piece})
    return result, 'estimated'


def regroup(segments, seconds):
    """Group intact words into absolute time windows; no empty silence cues.

    Cues keep actual speech bounds. Words crossing a window boundary are kept
    together, so the requested interval is a target rather than a hard cut.
    """
    validate_interval(seconds)
    if seconds is None:
        return deepcopy(segments), 'original'
    result, current, bucket, modes = [], None, None, set()
    for source_index, segment in enumerate(segments):
        atoms, mode = _atoms(segment)
        modes.add(mode)
        for atom in atoms:
            window = math.floor((max(0, atom['start']) + 1e-8) / seconds)
            start = max(0, atom['start'], current['end'] if current else 0)
            # Never emit a zero-length cue: a point-time or overlapped atom, or one
            # following a still zero-length cue, joins the current cue instead.
            if current is None or (window != bucket and atom['end'] > start
                                   and current['end'] > current['start']):
                if current:
                    current['text'] = current['text'].strip()
                    if current['text']:
                        result.append(current)
                bucket = window
                current = {'start': start, 'end': max(start, atom['end']), 'text': atom['text'],
                           'source_indices': [source_index]}
            else:
                # Adjacent original segments often have no leading whitespace.
                # Keep the word spacing within a segment and separate sources.
                if source_index != current['source_indices'][-1]:
                    if current['text'] and not current['text'][-1].isspace() and not atom['text'][:1].isspace():
                        current['text'] += ' '
                    current['source_indices'].append(source_index)
                current['text'] += atom['text']
                current['end'] = max(current['end'], atom['end'])
    if current:
        current['text'] = current['text'].strip()
        if current['text']:
            result.append(current)
    timing = 'word' if modes == {'word'} else 'estimated' if modes == {'estimated'} else 'mixed'
    return result, timing if segments else 'word'
