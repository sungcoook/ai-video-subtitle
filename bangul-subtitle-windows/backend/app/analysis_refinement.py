"""Refine coarse topic edges using existing cue starts, never invented timestamps."""
from bisect import bisect_right
import re
import time

import numpy as np

from .analysis_validation import fail

POLICY = 'cue-boundary-refinement-v1'
_FILLER = re.compile(r'^(?:(?:자|네|예|음|어|그럼|그러면|일단)[,，.]*\s+)+')
_ORDINAL = re.compile(r'^(?:제\s*\d+\s*[장절부]|[첫두세네다섯여섯일곱여덟아홉열]+\s*번째|\d+\s*[.)번])')
_NEXT = re.compile(r'^(?:(?:그\s*)?다음(?:으로|은)?\s*|이제\s*(?:부터|본격)|지금부터|본격적으로|마지막으로|끝으로)')
_INTRO = re.compile(r'입니다|이겠습니다|있습니다|알아보|살펴보|설명하|다루|소개하|배워|살펴볼|알아볼')
_CLOSING = re.compile(r'살펴봤|알아봤|설명했|정리했|배웠|마치겠|이상입니다|감사합니다|생각하시면\s*되겠습니다')
_CONTINUATION = re.compile(r'^(?:그래서|따라서|이처럼|이를|이는|이것|그것|이러한|그리고|하지만|그러나|즉)')


def discourse(text):
    text = _FILLER.sub('', text.strip())
    transition = 0.0
    reasons = []
    if _NEXT.match(text):
        transition = 1.0 if _INTRO.search(text) else .65
        reasons.append('topic_introduction' if transition == 1 else 'transition_phrase')
    elif _ORDINAL.match(text) and _INTRO.search(text):
        transition = .8
        reasons.append('numbered_introduction')
    closing = bool(_CLOSING.search(text))
    continuation = bool(_CONTINUATION.match(text)) and not transition
    fragment = len(text) < 6 or bool(re.search(r'(?:\.{2,}|…)$', text))
    return dict(transition=transition, closing=closing, continuation=continuation,
                fragment=fragment, reasons=reasons)


def _context(rows, begin, direction, limit):
    parts, size = [], 0
    iterator = range(begin - 1, -1, -1) if direction < 0 else range(begin, len(rows))
    for i in iterator:
        text = rows[i].text.strip()
        separator = int(bool(parts))
        remaining = limit - size - separator
        if remaining <= 0:
            break
        text = text[-remaining:] if direction < 0 else text[:remaining]
        parts.append(text)
        size += len(text) + separator
        if size >= limit:
            break
    if direction < 0:
        parts.reverse()
    return ' '.join(parts)


def _signals(rows, index, original, settings):
    current, previous = rows[index], rows[index - 1]
    cue = discourse(current.text)
    gap = max(0, current.start_ms - previous.end_ms)
    score = 1.3 * cue['transition'] + .25 * min(gap / 1500, 1)
    score += .20 * discourse(previous.text)['closing']
    score -= .8 * cue['closing'] + .25 * cue['continuation'] + .5 * cue['fragment']
    shift = current.start_ms - rows[original].start_ms
    score -= .15 * abs(shift) / max(settings.refine_radius_ms, 1)
    reasons = list(cue['reasons'])
    if gap >= 750:
        reasons.append('speech_pause')
    if cue['closing']:
        reasons.append('closing_utterance')
    if cue['continuation']:
        reasons.append('continuation')
    if cue['fragment']:
        reasons.append('fragment')
    return dict(index=index, lexical_score=score, gap_ms=gap, shift_ms=shift, reasons=reasons)


def refine_boundaries(rows, units, bounds, embedding, check, settings):
    """Keep chapter count; use bounded extra embeddings before the same model closes."""
    began = time.perf_counter()
    unit_offsets = [0]
    for unit in units:
        unit_offsets.append(unit_offsets[-1] + len(unit))
    original = [unit_offsets[at] for at in bounds]
    report = dict(policy=POLICY, radius_ms=settings.refine_radius_ms,
                  max_candidates=settings.refine_max_candidates, embedding_inputs=0,
                  adjustments=[], needs_review=False)
    if (len(bounds) <= 2 or settings.refine_radius_ms == 0
            or all(len(unit) == 1 for unit in units)):
        report.update(status='not_needed', seconds=time.perf_counter() - began)
        return original, report

    groups, texts, text_index = [], [], {}
    def intern(text):
        if text not in text_index:
            text_index[text] = len(texts)
            texts.append(text)
        return text_index[text]

    for number, at in enumerate(original[1:-1], 1):
        check()
        candidates = [_signals(rows, i, at, settings)
                      for i in range(original[number - 1] + 1, original[number + 1])
                      if abs(rows[i].start_ms - rows[at].start_ms) <= settings.refine_radius_ms]
        candidates.sort(key=lambda c: (-c['lexical_score'], abs(c['shift_ms']), c['index']))
        candidates = candidates[:settings.refine_max_candidates]
        if not any(c['index'] == at for c in candidates):
            candidates[-1:] = [_signals(rows, at, at, settings)]
        for candidate in candidates:
            i = candidate['index']
            candidate['left'] = intern(_context(rows, i, -1, settings.refine_context_chars))
            candidate['right'] = intern(_context(rows, i, 1, settings.refine_context_chars))
        groups.append(candidates)

    raw = embedding.encode(texts, check)
    try:
        vectors = np.asarray(raw, dtype=np.float64)
    except (TypeError, ValueError):
        fail('EMBEDDING_INVALID', '목차 경계 보정 임베딩의 구조를 확인하지 못했습니다.')
    if (vectors.ndim != 2 or len(vectors) != len(texts) or vectors.shape[1] < 1
            or not np.isfinite(vectors).all()):
        fail('EMBEDDING_INVALID', '목차 경계 보정 임베딩의 구조·수치가 유효하지 않습니다.')
    norms = np.linalg.norm(vectors, axis=1)
    if np.any(norms < 1e-12):
        fail('EMBEDDING_INVALID', '목차 경계 보정에 영벡터를 사용할 수 없습니다.')
    vectors /= norms[:, None]
    report['embedding_inputs'] = len(texts)
    chosen = list(original)
    char_prefix = [0]
    for row in rows:
        char_prefix.append(char_prefix[-1] + len(row.text.strip()) + 1)

    def legal(begin, end):
        return (begin < end
                and rows[end - 1].end_ms - rows[begin].start_ms >= settings.min_chapter_ms
                and char_prefix[end] - char_prefix[begin] - 1 >= settings.min_chapter_chars)

    for number, candidates in enumerate(groups, 1):
        check()
        old = original[number]
        for candidate in candidates:
            contrast = 1 - float(np.dot(vectors[candidate['left']], vectors[candidate['right']]))
            candidate['contrast'] = float(np.clip(contrast, 0, 2))
            candidate['score'] = candidate['lexical_score'] + .35 * candidate['contrast']
            i = candidate['index']
            candidate['legal'] = i == old or (legal(chosen[number - 1], i) and legal(i, chosen[number + 1]))
        previous = next(c for c in candidates if c['index'] == old)
        for candidate in candidates:
            i = candidate['index']
            transition = discourse(rows[i].text)['transition']
            semantic_gain = candidate['contrast'] - previous['contrast']
            candidate['supported'] = (i == old or transition >= .8
                or (transition >= .65 and (candidate['gap_ms'] >= 750
                    or discourse(rows[i - 1].text)['closing'] or discourse(rows[old].text)['fragment']))
                or (semantic_gain >= .25 and candidate['gap_ms'] >= 750
                    and not any(discourse(rows[i].text)[key] for key in ('fragment','closing','continuation'))))
        best = max((c for c in candidates if c['legal'] and c['supported']),
                   key=lambda c: (c['score'], -abs(c['shift_ms']), -c['index']))
        gain = best['score'] - previous['score']
        accepted = best['index'] != old and gain >= settings.refine_min_gain
        if accepted:
            chosen[number] = best['index']
        new = chosen[number]
        uncertain = not accepted and any(discourse(rows[old].text)[key] for key in ('closing','fragment','continuation'))
        report['needs_review'] |= bool(uncertain)
        report['adjustments'].append(dict(
            boundary=number, original_cue_id=rows[old].id, original_start_ms=rows[old].start_ms,
            cue_id=rows[new].id, start_ms=rows[new].start_ms,
            shift_ms=rows[new].start_ms - rows[old].start_ms, gain=float(gain),
            needs_review=bool(uncertain),
            status='adjusted' if accepted else 'needs_review' if uncertain else 'kept',
            candidates=[{k: v for k, v in c.items() if k not in ('left', 'right')} for c in candidates]))
    if chosen != sorted(set(chosen)) or chosen[0] != 0 or chosen[-1] != len(rows):
        fail('PARTITION_INVALID', '보정한 목차 경계의 순서·범위를 확인할 수 없습니다.')
    report.update(status='needs_review' if report['needs_review'] else 'adjusted' if chosen != original else 'kept',
                  seconds=time.perf_counter() - began)
    return chosen, report


def title_scope(title, rows):
    """A late literal anchor is a warning, not a general entailment validator."""
    compact = lambda text: re.sub(r'[^가-힣A-Za-z0-9]', '', text).casefold()
    needle = compact(title)
    if not rows or len(needle) < 2:
        return dict(status='unverified', needs_review=False)
    parts, ends, size = [], [], 0
    for row in rows:
        value = compact(row.text)
        parts.append(value)
        size += len(value)
        ends.append(size)
    at = ''.join(parts).find(needle)
    if at < 0:
        return dict(status='no_literal_anchor', needs_review=False)
    first = rows[bisect_right(ends, at)].start_ms
    lag = first - rows[0].start_ms
    threshold = max(45000, round((rows[-1].end_ms - rows[0].start_ms) * .18))
    late = lag > threshold
    return dict(status='late_title_anchor' if late else 'anchored', needs_review=late,
                first_mention_ms=first, lag_ms=lag, threshold_ms=threshold)
