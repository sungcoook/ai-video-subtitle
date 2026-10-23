"""Source-order semantic segmentation. Only Python may assign chapter ownership."""
from dataclasses import asdict, dataclass
import hashlib
import json
import math
import os
import re
import statistics

from .analysis_validation import fail, validate_coverage


@dataclass(frozen=True)
class BoundarySettings:
    unit_chars: int = 100
    unit_max_chars: int = 420
    unit_max_ms: int = 30000
    context_units: int = 2
    depth_radius: int = 3
    min_depth: float = .06
    relative_drop: float = .04
    depth_mad_scale: float = .5
    max_similarity: float = .92
    min_chapter_ms: int = 30000
    min_chapter_units: int = 1
    single_gap_similarity: float = .55

    def __post_init__(self):
        for key in ('unit_chars', 'unit_max_chars', 'unit_max_ms', 'context_units',
                    'depth_radius', 'min_chapter_units'):
            if type(getattr(self, key)) is not int or getattr(self, key) < 1:
                raise ValueError('invalid boundary setting: ' + key)
        if (type(self.min_chapter_ms) is not int or self.min_chapter_ms < 0
                or self.unit_max_chars < self.unit_chars):
            raise ValueError('invalid boundary limits')
        for key in ('min_depth', 'relative_drop', 'depth_mad_scale', 'max_similarity', 'single_gap_similarity'):
            if not math.isfinite(getattr(self, key)) or getattr(self, key) < 0:
                raise ValueError('invalid boundary threshold')
        if self.max_similarity > 1:
            raise ValueError('invalid cosine threshold')

    @classmethod
    def from_environment(cls):
        default = cls()
        return cls(**{key: type(value)(os.getenv('SUBTITLE_BOUNDARY_' + key.upper(), value))
                      for key, value in asdict(default).items()})


def boundary_fingerprint(settings):
    return hashlib.sha256(json.dumps(asdict(settings), sort_keys=True).encode()).hexdigest()


def context_units(rows, settings):
    """Restore analysis-only sentences; never alter stored text, IDs or timestamps."""
    units, pending, size = [], [], 0
    for row in rows:
        if pending and (size + len(row.text) > settings.unit_max_chars
                        or row.end_ms - pending[0].start_ms > settings.unit_max_ms):
            units.append(tuple(pending)); pending, size = [], 0
        pending.append(row); size += len(row.text)
        # Punctuation-free STT is bounded by characters and original cue ends.
        if size >= settings.unit_chars and (re.search(r'[.!?。！？][\s"\u201d\u2019]*$', row.text)
                                           or size >= settings.unit_max_chars
                                           or row.end_ms - pending[0].start_ms >= settings.unit_max_ms):
            units.append(tuple(pending)); pending, size = [], 0
    if pending:
        if units and size < settings.unit_chars // 2:
            units[-1] += tuple(pending)
        else:
            units.append(tuple(pending))
    return units


def detect_boundaries(source, embedding, check, settings=None):
    settings = settings or BoundarySettings.from_environment()
    rows = tuple(s for s in source.segments if s.text.strip())
    units = context_units(rows, settings)
    if not units:
        fail('NO_TEXT', '분석할 자막 내용이 없습니다.')
    pairs = []
    for at in range(1, len(units)):
        left = units[max(0, at-settings.context_units):at]
        right = units[at:at+settings.context_units]
        pairs.extend(' '.join(s.text for group in side for s in group) for side in (left, right))
    vectors = embedding.encode(pairs, check) if pairs else []
    if len(vectors) != len(pairs):
        fail('EMBEDDING_INVALID', '임베딩 개수가 문맥 범위와 일치하지 않습니다.')
    similarities = []
    for i in range(0, len(vectors), 2):
        a, b = vectors[i:i+2]
        if len(a) != len(b) or not len(a):
            fail('EMBEDDING_INVALID', '임베딩 차원을 확인하지 못했습니다.')
        aa, bb = sum(float(x)**2 for x in a), sum(float(x)**2 for x in b)
        value = sum(float(x)*float(y) for x, y in zip(a, b)) / math.sqrt(aa*bb) if aa*bb else float('nan')
        if not math.isfinite(value):
            fail('EMBEDDING_INVALID', '유효하지 않은 의미 유사도입니다.')
        similarities.append(max(-1., min(1., value)))
    depths, drops = [], []
    for i, value in enumerate(similarities):
        left = similarities[max(0, i-settings.depth_radius):i]
        right = similarities[i+1:i+1+settings.depth_radius]
        # At an edge there is only one available shoulder; do not invent one.
        shoulders = [max(side) for side in (left, right) if side]
        depths.append(sum(max(0., peak-value) for peak in shoulders))
        neighbors = left + right
        drops.append((statistics.mean(neighbors)-value) if neighbors else 0.)
    median = statistics.median(depths) if depths else 0.
    mad = statistics.median(abs(d-median) for d in depths) if depths else 0.
    threshold = max(settings.min_depth, median + settings.depth_mad_scale*mad)
    candidates = []
    for i, value in enumerate(similarities):
        adjacent = similarities[max(0, i-1):i] + similarities[i+1:i+2]
        if ((adjacent and value <= min(adjacent) and value <= settings.max_similarity
                and depths[i] >= threshold and drops[i] >= settings.relative_drop)
                or (len(similarities)==1 and value < settings.single_gap_similarity)):
            candidates.append(i+1)
    # Strongest boundaries survive short-span merging. Equal scores prefer source order.
    accepted = []
    def enough(begin, end):
        return (end-begin >= settings.min_chapter_units
                and units[end-1][-1].end_ms-units[begin][0].start_ms >= settings.min_chapter_ms)
    for at in sorted(candidates, key=lambda at: (-depths[at-1], at)):
        check()
        lower = max([0] + [b for b in accepted if b < at])
        upper = min([len(units)] + [b for b in accepted if b > at])
        if enough(lower, at) and enough(at, upper):
            accepted.append(at)
    chapters, begin = [], 0
    for n, end in enumerate(sorted(accepted) + [len(units)], 1):
        owned = [s for unit in units[begin:end] for s in unit]
        chapters.append(dict(id=f'chapter-{n:03}', owned_segment_ids=[s.id for s in owned],
                             start_ms=owned[0].start_ms, end_ms=owned[-1].end_ms))
        begin = end
    validate_coverage(chapters, source.segments)
    diagnostics = dict(unit_count=len(units), similarities=similarities, depths=depths,
                       relative_drops=drops, depth_threshold=threshold, selected_unit_offsets=sorted(accepted),
                       settings=asdict(settings))
    return chapters, diagnostics
