"""Harrier semantic chapter segmentation with source-owned, globally optimized boundaries."""
from dataclasses import asdict, dataclass
import hashlib
import json
import math
import os
import re
import statistics

import numpy as np

from .analysis_validation import fail, validate_coverage


ORDINAL = re.compile(r"^(?:제\s*\d+\s*[장절부]|[첫두세네다섯여섯일곱여덟아홉열]+\s*번째|\d+\s*[.)번])\s*[,.:：]?\s*")
MAJOR = re.compile(r"^(?:네[,，]?\s*)?(?:지금부터(?:는)?|이제(?:부터)?\s*(?:다음|본격)|본격적으로|다음\s*(?:주제|장|시간)|마지막으로|끝으로)")
ACTIVITY = re.compile(r"(?:퀴즈|정리|실천|다짐).{0,20}(?:풀어|살펴|알아|해보|하겠)|(?:알아|살펴|이야기).{0,15}(?:시간|하겠습니다)")
CONTINUATION = re.compile(r"^(?:그러나|하지만|따라서|그렇기에|이를|이는|이것은|예를\s*들|특히|또한|그리고|그것|이러한|이때|네[,，]?\s*(?:맞습니다|말씀))")


@dataclass(frozen=True)
class BoundarySettings:
    unit_chars: int = 100
    unit_max_chars: int = 420
    unit_max_ms: int = 30000
    context_units: int = 2
    context_windows: tuple[int, ...] = (2, 4, 8, 16)
    depth_radius: int = 16
    min_depth: float = .06
    relative_drop: float = .04
    depth_mad_scale: float = .5
    max_similarity: float = .92
    min_chapter_ms: int = 30000
    min_chapter_units: int = 1
    min_chapter_chars: int = 600
    max_chapters: int = 12
    max_units: int = 1500
    single_gap_similarity: float = .55
    complexity_scale: float = 2.5
    complexity_penalty: float | None = None
    boundary_reward_scale: float = .55
    salience_reward: float = .50
    transition_weight: float = 1.30
    agenda_boundary_weight: float = .45
    continuation_weight: float = 1.0
    agenda_count_weight: float = .22
    agenda_alignment_weight: float = .20
    refine_radius_ms: int = 30000
    refine_max_candidates: int = 8
    refine_context_chars: int = 180
    refine_min_gain: float = .30

    def __post_init__(self):
        for key in ('unit_chars', 'unit_max_chars', 'unit_max_ms', 'context_units',
                    'depth_radius', 'min_chapter_units', 'min_chapter_chars',
                    'max_chapters', 'max_units'):
            if type(getattr(self, key)) is not int or getattr(self, key) < 1:
                raise ValueError('invalid boundary setting: ' + key)
        if (self.unit_max_chars < self.unit_chars or type(self.min_chapter_ms) is not int
                or self.min_chapter_ms < 0):
            raise ValueError('invalid boundary limits')
        if (not isinstance(self.context_windows, tuple) or not self.context_windows
                or any(type(value) is not int or value < 1 for value in self.context_windows)):
            raise ValueError('invalid context windows')
        if any(not math.isfinite(getattr(self, key)) or getattr(self, key) < 0 for key in (
                'min_depth', 'relative_drop', 'depth_mad_scale', 'complexity_scale',
                'boundary_reward_scale', 'salience_reward', 'transition_weight', 'agenda_boundary_weight',
                'continuation_weight', 'agenda_count_weight', 'agenda_alignment_weight')):
            raise ValueError('invalid boundary weight')
        if (not math.isfinite(self.max_similarity) or not 0 <= self.max_similarity <= 1
                or not math.isfinite(self.single_gap_similarity)
                or not 0 <= self.single_gap_similarity <= 1):
            raise ValueError('invalid cosine threshold')
        if (self.complexity_penalty is not None
                and (not math.isfinite(self.complexity_penalty) or self.complexity_penalty < 0)):
            raise ValueError('invalid complexity penalty')
        if (type(self.refine_radius_ms) is not int or not 0 <= self.refine_radius_ms <= 120000
                or type(self.refine_max_candidates) is not int or not 2 <= self.refine_max_candidates <= 16
                or type(self.refine_context_chars) is not int or not 32 <= self.refine_context_chars <= 1000
                or not math.isfinite(self.refine_min_gain) or self.refine_min_gain < 0):
            raise ValueError('invalid boundary refinement setting')

    @classmethod
    def from_environment(cls):
        defaults = asdict(cls())
        values = {}
        for key, default in defaults.items():
            raw = os.getenv('SUBTITLE_BOUNDARY_' + key.upper())
            if raw is None:
                continue
            if key == 'context_windows':
                values[key] = tuple(int(part.strip()) for part in raw.split(',') if part.strip())
            elif key == 'complexity_penalty':
                values[key] = float(raw)
            else:
                values[key] = type(default)(raw)
        return cls(**values)


def boundary_fingerprint(settings):
    return hashlib.sha256(json.dumps(asdict(settings), sort_keys=True).encode()).hexdigest()


def context_units(rows, settings):
    """Group adjacent source cues for analysis only; never alter cue text, IDs or times."""
    units, pending, size = [], [], 0
    for row in rows:
        if not row.text.strip():
            continue
        if pending and (size + len(row.text) > settings.unit_max_chars
                        or row.end_ms - pending[0].start_ms > settings.unit_max_ms):
            units.append(tuple(pending))
            pending, size = [], 0
        pending.append(row)
        size += len(row.text)
        if size >= settings.unit_chars and (
                re.search(r'[.!?。！？][\s"\u201d\u2019]*$', row.text)
                or size >= settings.unit_max_chars
                or row.end_ms - pending[0].start_ms >= settings.unit_max_ms):
            units.append(tuple(pending))
            pending, size = [], 0
    if pending:
        if units and size < settings.unit_chars // 2:
            units[-1] += tuple(pending)
        else:
            units.append(tuple(pending))
    return units


def _unit_text(unit):
    return ' '.join(row.text.strip() for row in unit if row.text.strip())


def agenda_hints(units, texts):
    """Use an early, explicit numbered agenda only as a weak optional prior."""
    limit = min(30, max(8, len(units) // 4))
    for i, text in enumerate(texts[:limit]):
        if not re.search(r"(?:교육|강의|오늘|학습).{0,15}목차|목차.{0,15}(?:살펴|알아|보겠)", text):
            continue
        found = []
        for j in range(i + 1, min(i + 9, len(units))):
            match = ORDINAL.match(texts[j])
            if match:
                title = texts[j][match.end():].strip(" ,.:：?!")
                if not title or re.search(r"질문|정답|보기", title):
                    break
                found.append({'title': title, 'unit': j})
            elif found:
                break
        if 2 <= len(found) <= 12:
            return found, set(range(i + 1, found[-1]['unit'] + 1))
    return [], set()


def _normalize(vector):
    return vector / max(float(np.linalg.norm(vector)), 1e-12)


def boundary_features(units, texts, vectors, hint_vectors, hints, protected, settings):
    n = len(units)
    lengths = np.asarray([max(1, len(text)) for text in texts], dtype=np.float64)
    weights = np.sqrt(np.clip(lengths, 16, 200))
    prefix = np.vstack([np.zeros(vectors.shape[1]), np.cumsum(vectors * weights[:, None], axis=0)])

    def centroid(begin, end):
        return _normalize(prefix[end] - prefix[begin])

    windows = sorted(set((*settings.context_windows, settings.context_units)))
    per_scale = np.zeros((n + 1, len(windows)), dtype=np.float64)
    for boundary in range(1, n):
        for column, width in enumerate(windows):
            left = centroid(max(0, boundary - width), boundary)
            right = centroid(boundary, min(n, boundary + width))
            per_scale[boundary, column] = 1.0 - float(np.dot(left, right))

    semantic = per_scale.mean(axis=1) if len(windows) else np.zeros(n + 1)
    interior = semantic[1:n]
    median = float(np.median(interior)) if len(interior) else 0.0
    mad = float(np.median(np.abs(interior - median))) if len(interior) else 0.0
    scale = max(mad * 1.4826, .015)
    radius = max(settings.depth_radius, max(windows, default=1))

    raw_depths, drops = [], []
    for boundary in range(1, n):
        left = semantic[max(1, boundary - radius):boundary]
        right = semantic[boundary + 1:min(n, boundary + radius + 1)]
        depth = max(0.0, semantic[boundary] - min(left)) if len(left) else 0.0
        depth += max(0.0, semantic[boundary] - min(right)) if len(right) else 0.0
        neighbors = [semantic[boundary - 1]] if boundary > 1 else []
        if boundary + 1 < n:
            neighbors.append(semantic[boundary + 1])
        drop = semantic[boundary] - statistics.mean(neighbors) if neighbors else semantic[boundary]
        raw_depths.append(float(depth))
        drops.append(float(drop))
    median_depth = float(np.median(raw_depths)) if raw_depths else 0.0
    mad_depth = float(np.median(np.abs(np.asarray(raw_depths) - median_depth))) if raw_depths else 0.0
    depth_threshold = max(settings.min_depth, median_depth + settings.depth_mad_scale * mad_depth)

    hint_prefix = None
    if len(hints):
        hint_prefix = np.vstack([
            np.zeros(len(hints)),
            np.cumsum((vectors * weights[:, None]) @ hint_vectors.T, axis=0)
        ])
    features = [{'unit': 0, 'score': 0.0, 'eligible': True}]
    for boundary in range(1, n):
        before, after = texts[boundary - 1], texts[boundary]
        reasons = []
        z = float(np.clip((semantic[boundary] - median) / scale, -1.0, 3.0))
        depth = raw_depths[boundary - 1]
        drop = drops[boundary - 1]
        similarity = float(1.0 - semantic[boundary])
        adjacent = []
        if boundary > 1:
            adjacent.append(semantic[boundary - 1])
        if boundary + 1 < n:
            adjacent.append(semantic[boundary + 1])
        local_peak = all(semantic[boundary] >= value for value in adjacent)

        transition = 0.0
        if MAJOR.match(after):
            transition = 1.0
            reasons.append('major_transition')
        elif ACTIVITY.search(after):
            transition = .45
            reasons.append('activity_transition')
        elif re.match(r'^(?:그럼|다음은|우선|먼저)', after):
            transition = .12
            reasons.append('weak_transition')

        continuation = 0.0
        if CONTINUATION.match(after):
            continuation += .6
            reasons.append('discourse_continuation')
        if before.endswith(('?', '까요', '인가요')) and transition < .9:
            continuation += .8
            reasons.append('question_answer')
        if re.match(r'^(?:네[,，]?\s*)?(?:맞습니다|그렇습니다|그러시군요|감사합니다)[.!]?$',
                    before) or len(before) < 12:
            continuation += .55
            reasons.append('short_reply_before')
        if re.search(r'(?:는데요|말하는데요|표현을 했는데요)[.!]?$',
                     before):
            continuation += .6
            reasons.append('explanation_follows')
        if ORDINAL.match(after):
            continuation += .5
            reasons.append('enumeration_not_chapter')

        hint_change = 0.0
        if len(hints) >= 2:
            width = max(windows)
            left = centroid(max(0, boundary - width), boundary) @ hint_vectors.T
            right = centroid(boundary, min(n, boundary + width)) @ hint_vectors.T
            li, ri = int(np.argmax(left)), int(np.argmax(right))
            if ri > li:
                hint_change = float(np.clip(
                    ((right[ri] - right[li]) + (left[li] - left[ri])) * 4.0, 0.0, 1.0))
                if hint_change:
                    reasons.append('ordered_agenda_change')

        score = (.40 * z + .25 * min(depth / scale, 2.0)
                 + settings.transition_weight * transition
                 + settings.agenda_boundary_weight * hint_change
                 - settings.continuation_weight * continuation)
        salient = (local_peak and depth >= depth_threshold
                   and drop >= settings.relative_drop
                   and similarity <= settings.max_similarity)
        if salient:
            score += settings.salience_reward
        single_gap = n == 2 and similarity < settings.single_gap_similarity
        single_gap_strength = (max(0.0, (settings.single_gap_similarity - similarity)
                                    / max(settings.single_gap_similarity, 1e-12))
                               if single_gap else 0.0)
        score += single_gap_strength
        if salient:
            reasons.append('multiscale_semantic_peak')
        if single_gap:
            reasons.append('single_gap')
        # Keep every unprotected unit edge available to the global optimizer.
        # Local minima/depth and transition cues affect its reward, while a
        # hard salience gate could discard a real topic change before DP sees it.
        eligible = boundary not in protected
        features.append({
            'unit': boundary, 'score': float(score), 'eligible': eligible,
            'multiscale_dissimilarity': [float(x) for x in per_scale[boundary]],
            'similarity': similarity, 'semantic_z': z, 'valley_depth': depth,
            'relative_drop': drop, 'transition': transition,
            'continuation_penalty': continuation, 'agenda_change': hint_change,
            'single_gap_strength': single_gap_strength,
            'reasons': reasons
        })
    features.append({'unit': n, 'score': 0.0, 'eligible': True})
    diagnostics = {
        'context_windows': windows,
        'similarities': [float(1.0 - semantic[i]) for i in range(1, n)],
        'dissimilarities_by_window': [[float(x) for x in per_scale[i]] for i in range(1, n)],
        'depths': raw_depths, 'relative_drops': drops,
        'depth_threshold': float(depth_threshold),
        'eligible_unit_offsets': [f['unit'] for f in features[1:-1] if f['eligible']],
        'protected_outline_boundaries': sorted(protected),
    }
    return features, diagnostics


def segment_dp(units, texts, vectors, features, hint_vectors, hints, settings):
    """Choose chapter count and source-order boundaries by global cohesion and boundary evidence."""
    n, dimension = vectors.shape
    if n > settings.max_units:
        fail('TOO_MANY_ANALYSIS_UNITS',
             f'분석 단위가 {n}개로 한도 {settings.max_units}개를 넘었습니다. 경계 계산 설정을 확인해주세요.')
    if n == 0:
        fail('NO_TEXT', '분석할 자막 내용이 없습니다.')

    weights = np.sqrt(np.clip([len(text) for text in texts], 16, 200)).astype(np.float64)
    weights /= weights.sum()
    prefix_weight = np.r_[0.0, np.cumsum(weights)]
    prefix_vector = np.vstack([np.zeros(dimension), np.cumsum(vectors * weights[:, None], axis=0)])
    prefix_norm = np.r_[0.0, np.cumsum(np.sum(vectors * vectors, axis=1) * weights)]
    total_variance = max(float(prefix_norm[n] - np.dot(prefix_vector[n], prefix_vector[n])), 0.0)
    if total_variance < 1e-12:
        total_variance = 0.0  # Remove floating-point residue for identical embeddings.
    if settings.complexity_penalty is None:
        penalty = (settings.complexity_scale * total_variance
                   * math.log(max(n, 2)) / max(n, 2))
    else:
        penalty = settings.complexity_penalty

    positions = [0] + [f['unit'] for f in features[1:n] if f['eligible']] + [n]
    positions = sorted(set(positions))
    m = len(positions)
    if m < 2:
        fail('PARTITION_INVALID', '목차 경계 후보를 구성하지 못했습니다.')
    char_prefix = np.r_[0, np.cumsum([len(text) for text in texts])]
    starts = np.asarray([units[at][0].start_ms for at in positions[:-1]], dtype=np.int64)
    costs = np.full((m, m), np.inf, dtype=np.float64)
    for end_index in range(1, m):
        end = positions[end_index]
        begins = np.asarray(positions[:end_index], dtype=np.int64)
        sums = prefix_vector[end] - prefix_vector[begins]
        mass = prefix_weight[end] - prefix_weight[begins]
        values = prefix_norm[end] - prefix_norm[begins] - np.sum(sums * sums, axis=1) / mass
        values = np.maximum(values, 0.0)
        durations = units[end - 1][-1].end_ms - starts[:end_index]
        legal = ((end - begins >= settings.min_chapter_units)
                 & (char_prefix[end] - char_prefix[begins] >= settings.min_chapter_chars)
                 & (durations >= settings.min_chapter_ms))
        costs[:end_index, end_index] = np.where(legal, values, np.inf)
    # A short transcript remains a valid one-chapter result even below normal minimums.
    costs[0, m - 1] = total_variance

    max_k = min(settings.max_chapters, m - 1,
                max(1, int(char_prefix[n]) // settings.min_chapter_chars))
    boundary_scores = np.asarray([features[position]['score'] for position in positions[:-1]],
                                 dtype=np.float64)
    boundary_scores[0] = 0.0
    hint_prefix = None
    if hints:
        weighted_projection = (vectors * weights[:, None]) @ hint_vectors.T
        hint_prefix = np.vstack([np.zeros(len(hints)), np.cumsum(weighted_projection, axis=0)])

    def solve(k_limit, align_agenda=False):
        dp = np.full((k_limit + 1, m), np.inf, dtype=np.float64)
        previous = np.full((k_limit + 1, m), -1, dtype=np.int64)
        dp[0, 0] = 0.0
        for chapter in range(1, k_limit + 1):
            for end_index in range(1, m):
                end = positions[end_index]
                begins = np.asarray(positions[:end_index], dtype=np.int64)
                values = dp[chapter - 1, :end_index] + costs[:end_index, end_index]
                if align_agenda and hint_prefix is not None:
                    sums = prefix_vector[end] - prefix_vector[begins]
                    norms = np.maximum(np.linalg.norm(sums, axis=1), 1e-12)
                    scores = (hint_prefix[end] - hint_prefix[begins]) / norms[:, None]
                    best_hint = scores.max(axis=1)
                    ordered_hint = scores[:, chapter - 1]
                    values += (settings.agenda_alignment_weight * penalty
                               * np.maximum(0.0, best_hint - ordered_hint))
                values -= settings.boundary_reward_scale * penalty * boundary_scores[:end_index]
                best = int(np.argmin(values))
                dp[chapter, end_index] = values[best]
                previous[chapter, end_index] = best
        return dp, previous

    general_dp, general_previous = solve(max_k)
    ordered_dp = ordered_previous = None
    if hints and len(hints) <= max_k:
        ordered_dp, ordered_previous = solve(len(hints), align_agenda=True)

    solutions = []
    for chapters in range(1, max_k + 1):
        dp, previous = ((ordered_dp, ordered_previous)
                        if hints and chapters == len(hints)
                        else (general_dp, general_previous))
        if not math.isfinite(float(dp[chapters, m - 1])):
            continue
        path = [m - 1]
        end_index = m - 1
        for count in range(chapters, 0, -1):
            end_index = int(previous[count, end_index])
            if end_index < 0:
                path = []
                break
            path.append(end_index)
        if not path:
            continue
        path.reverse()
        bounds = [positions[index] for index in path]
        count_prior = (settings.agenda_count_weight * penalty
                       * (chapters - len(hints)) ** 2) if hints else 0.0
        objective = float(dp[chapters, m - 1] + penalty * (chapters - 1) + count_prior)
        solutions.append({
            'chapters': chapters, 'objective': objective,
            'segment_and_boundary_cost': float(dp[chapters, m - 1]),
            'complexity_penalty': float(penalty * (chapters - 1)),
            'agenda_count_prior': float(count_prior), 'boundaries': bounds,
        })
    if not solutions:
        fail('PARTITION_INVALID', '최소 목차 길이를 만족하는 분할을 찾지 못했습니다.')
    winner = min(solutions, key=lambda solution: (solution['objective'], solution['chapters']))
    objectives = sorted(solution['objective'] for solution in solutions)
    margin = objectives[1] - objectives[0] if len(objectives) > 1 else None
    return winner['boundaries'], {
        'criterion': 'weighted_embedding_SSE + chapter_complexity - multiscale_boundary_reward + optional_agenda_prior',
        'global_variance': float(total_variance), 'per_extra_chapter_penalty': float(penalty),
        'min_content_chars': settings.min_chapter_chars, 'selected_chapters': winner['chapters'],
        'solutions': solutions, 'selection_margin': margin,
        'count_selection_is_close': margin is not None and margin < .15 * penalty,
        'eligible_boundaries': positions[1:-1],
    }


def detect_boundaries(source, embedding, check, settings=None):
    settings = settings or BoundarySettings.from_environment()
    rows = tuple(segment for segment in source.segments if segment.text.strip())
    units = context_units(rows, settings)
    if not units:
        fail('NO_TEXT', '분석할 자막 내용이 없습니다.')
    if len(units) > settings.max_units:
        fail('TOO_MANY_ANALYSIS_UNITS',
             f'분석 단위가 {len(units)}개로 한도 {settings.max_units}개를 넘었습니다. 경계 계산 설정을 확인해주세요.')

    texts = [_unit_text(unit) for unit in units]
    hints, protected = agenda_hints(units, texts)
    encoded_texts = texts + [hint['title'] for hint in hints]
    raw_vectors = embedding.encode(encoded_texts, check)
    try:
        vectors = np.asarray(raw_vectors, dtype=np.float64)
    except (TypeError, ValueError):
        fail('EMBEDDING_INVALID', '임베딩 행렬의 구조를 확인하지 못했습니다.')
    if (vectors.ndim != 2 or vectors.shape[0] != len(encoded_texts)
            or vectors.shape[1] < 1 or not np.isfinite(vectors).all()):
        fail('EMBEDDING_INVALID', '임베딩 개수나 수치가 유효하지 않습니다.')
    norms = np.linalg.norm(vectors, axis=1)
    if np.any(norms < 1e-12):
        fail('EMBEDDING_INVALID', '영벡터 임베딩을 사용할 수 없습니다.')
    vectors = vectors / norms[:, None]
    unit_vectors = vectors[:len(units)]
    hint_vectors = vectors[len(units):]
    features, feature_diagnostics = boundary_features(
        units, texts, unit_vectors, hint_vectors, hints, protected, settings)
    bounds, optimization = segment_dp(
        units, texts, unit_vectors, features, hint_vectors, hints, settings)

    from .analysis_refinement import refine_boundaries
    cue_bounds, refinement = refine_boundaries(rows, units, bounds, embedding, check, settings)

    chapters, begin = [], 0
    for number, end in enumerate(cue_bounds[1:], 1):
        owned = rows[begin:end]
        chapters.append(dict(id=f'chapter-{number:03}',
                             owned_segment_ids=[segment.id for segment in owned],
                             start_ms=owned[0].start_ms, end_ms=owned[-1].end_ms))
        begin = end
    validate_coverage(chapters, source.segments)
    diagnostics = dict(unit_count=len(units),
                       embedding_inputs=len(encoded_texts) + refinement['embedding_inputs'],
                       coarse_embedding_inputs=len(encoded_texts),
                       selected_unit_offsets=bounds[1:-1], agenda_hints=hints,
                       selected_cue_offsets=cue_bounds[1:-1], refinement=refinement,
                       settings=asdict(settings), optimization=optimization, **feature_diagnostics)
    return chapters, diagnostics
