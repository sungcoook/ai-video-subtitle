"""
analysis_anchor.py - reference(water_STT) 방식의 목차 계획. 임베딩 창 비교로 주제 전환이 의심되는 지점을 고르고,
Qwen 이 그 근처에서 "구간 시작 발화"를 인용(anchor)하면 단어 시각에 맞춰 경계를 정한 뒤 구간별 제목·소제목·요약을 붙인다.

전체 흐름에서의 위치:
  analysis_topics.analyze
    → words_from_cues(인식 원본의 단어 시각, 없으면 자막 문구를 시간에 비례해 나눔)
    → window_signal(Harrier): 영상 길이별 창(30/60/90초)으로 이웃 창 유사도 → TextTiling depth 점수
    → plan_chapters(Qwen): 압축 텍스트 → Tier → 청크 → PLAN(anchor 인용) → 단어 시각 → LABEL(제목·소제목·요약)
                            → REFINE(T3 이음매) → REBALANCE(길이 균형)
    → snap_to_cues: anchor 시각을 가장 가까운 자막 시작으로 옮겨 소유 자막 목록을 만든다(경계는 항상 자막 사이).

reference 와 다른 점(모두 로컬 CPU Qwen3.5-4B·문맥 8,192 때문):
  - 청크 압축 텍스트 상한은 Tier 와 무관하게 5,000자다(reference T1 은 70,000자).
  - 임베딩 경계 후보를 PLAN 프롬프트에 넘긴다(reference 는 계산만 하고 넘기지 않았다. 사용자 확정).
  - 모든 LLM 응답은 JSON 스키마로 제한한다(자유 텍스트 파싱·온도 상향 재시도 없음).
  - 요청 전에 토큰 수를 재어 넘치면 입력 텍스트를 줄인다.
  - 구간 수가 바뀐 뒤에는 경계가 바뀐 구간만 다시 LABEL 한다(reference 는 전부 다시 요청).
  - 영어(ko2en) 필드는 만들지 않는다(사용자 확정).

의존:
    analysis_validation - fail
    difflib(표준 라이브러리) - anchor 퍼지 매칭(rapidfuzz 를 추가하지 않는다)
"""
from collections import namedtuple
from dataclasses import asdict, dataclass
import difflib
import hashlib
import json
import re
import statistics

from .analysis_validation import fail

Word = namedtuple('Word', 'word start end')   # 단어 하나와 초 단위 시작·끝


@dataclass(frozen=True)
class AnchorSettings:
    """목차 계획 설정. 모든 필드가 fingerprint 에 들어가 바꾸면 기존 목차가 '갱신 필요'가 된다.
    값의 출처는 reference segment_planner.py·strategy.py·word_lookup.py 상수다(docs/REFERENCE_PIPELINE_ANALYSIS_20261101)."""
    compress_step_sec: int = 10        # 압축 텍스트 한 줄의 길이
    chunk_chars: int = 5000            # 청크 압축 텍스트 상한(reference T2/T3 값. T1 70,000자는 문맥에 안 들어간다)
    max_chunks: int = 12
    min_chunk_gap_sec: float = 180.0   # 청크 경계 사이 최소 간격
    candidates_per_chunk: int = 8      # PLAN 프롬프트에 넘기는 임베딩 경계 후보 수
    min_boundary_gap_sec: float = 30.0 # 이보다 가까운 경계는 버린다
    tier_t1_sec: int = 600             # 10분 미만 T1, 30분 미만 T2, 그 외 T3
    tier_t2_sec: int = 1800
    tier_t1_chars: int = 4000          # 압축 텍스트 길이로 등급을 올리는 기준
    tier_t2_chars: int = 12000
    window_step_sec: int = 15          # 임베딩 창 간격(창 크기는 영상 길이로 30/60/90초)
    anchor_words: int = 8              # anchor 매칭 창 단어 수(±2)
    fuzzy_threshold: float = .80
    refine_seam_sec: float = 60.0      # 청크 경계 ±이 범위의 이음매만 REFINE
    rebalance_min_ratio: float = .5    # 평균 × 이 값 미만이면 짧은 구간 → 병합
    rebalance_max_ratio: float = 1.8   # 평균 × 이 값 초과이고 min_abs 초과면 긴 구간 → 분할
    rebalance_min_abs_sec: float = 900.0
    rebalance_max_iter: int = 3
    rebalance_min_gap_sec: float = 120.0
    title_chars: int = 50
    summary_chars: int = 300


def settings_fingerprint(settings):
    return hashlib.sha256(json.dumps(asdict(settings), sort_keys=True).encode()).hexdigest()


# ---------------------------------------------------------------------------
# 단어와 텍스트
# ---------------------------------------------------------------------------

def words_from_cues(cues):
    """인식 원본 [{start, end, text, words?}] → Word 목록. words 가 없는 줄은 어절을 시간에 비례해 나눈다."""
    words = []
    for cue in cues:
        if cue.get('words'):
            words.extend(Word(str(w['word']), float(w['start']), float(w['end'])) for w in cue['words'])
            continue
        tokens = str(cue['text']).split()
        start, end = float(cue['start']), float(cue['end'])
        step = (end - start) / max(len(tokens), 1)
        words.extend(Word(token, start + k * step, start + (k + 1) * step) for k, token in enumerate(tokens))
    return sorted(words, key=lambda w: w.start)


def join_words(words):
    """단어가 공백으로 시작하면(영어) 그대로, 아니면(한국어 형태소) 사이에 공백을 넣어 잇는다."""
    text = ''
    for word in words:
        text += word.word if (not text or word.word.startswith(' ') or text.endswith(' ')) else ' ' + word.word
    return text.strip()


def text_range(words, start, end):
    """[start, end) 와 겹치는 단어의 텍스트(경계에 걸친 단어는 양쪽에 들어간다)."""
    return join_words([w for w in words if w.start < end and w.end > start])


def hhmmss(sec):
    t = int(max(0.0, sec))
    return f'{t // 3600:02d}:{(t % 3600) // 60:02d}:{t % 60:02d}'


def compress_text(words, start, end, step):
    """step 초마다 '[HH:MM:SS] 텍스트' 한 줄. PLAN 입력과 Tier 판정에 쓴다."""
    lines, t = [], start
    while t < end:
        text = text_range(words, t, min(t + step, end))
        if text:
            lines.append(f'[{hhmmss(t)}] {text}')
        t += step
    return '\n'.join(lines)


# ---------------------------------------------------------------------------
# Tier 와 구간 수 범위 (reference strategy.py)
# ---------------------------------------------------------------------------

def select_tier(duration, text_len, settings):
    """영상 길이와 압축 텍스트 길이 중 더 높은 등급. T3 만 REFINE 을 한다."""
    by_time = 1 if duration < settings.tier_t1_sec else 2 if duration < settings.tier_t2_sec else 3
    by_text = 1 if text_len < settings.tier_t1_chars else 2 if text_len < settings.tier_t2_chars else 3
    return max(by_time, by_text)


def target_range(tier, chunk_sec):
    """청크 하나에 권장하는 구간 수 (min, max)."""
    minutes = chunk_sec / 60
    if tier == 1:
        low = max(2, round(minutes / 5))
        return low, max(low + 1, min(6, round(minutes / 3)))
    return (1, 1) if minutes < 5 else (1, 2) if minutes < 10 else (2, 3)


# ---------------------------------------------------------------------------
# 임베딩 창 신호 (reference boundary_detector.py)
# ---------------------------------------------------------------------------

def window_size(duration):
    return 30 if duration < 1800 else 60 if duration < 7200 else 90


def _depth_scores(sims):
    """TextTiling depth: 좌우로 처음 만나는 극대값까지의 깊이 합을 0..1 로 정규화."""
    n = len(sims)
    depth = []
    for i in range(n):
        left = right = sims[i]
        for j in range(i - 1, -1, -1):
            left = max(left, sims[j])
            if j > 0 and sims[j] > sims[j - 1] and sims[j] >= sims[min(j + 1, n - 1)]:
                break
        for j in range(i + 1, n):
            right = max(right, sims[j])
            if j < n - 1 and sims[j] > sims[j + 1] and sims[j] >= sims[j - 1]:
                break
        depth.append((left - sims[i]) + (right - sims[i]))
    low, high = min(depth), max(depth)
    return [(d - low) / (high - low) if high > low else 0.0 for d in depth]


def window_signal(words, duration, embedding, check, settings):
    """이웃 창의 의미 차이 신호 {'positions': [초], 'scores': [0..1]}. 단어 10개 이하·60초 미만이면 None."""
    if len(words) <= 10 or duration < 60:
        return None
    size, step = window_size(duration), settings.window_step_sec
    windows = []
    start = 0.0
    while start < duration:
        end = min(start + size, duration)
        windows.append((start, end, text_range(words, start, end)))
        if end >= duration:
            break
        start += step
    if len(windows) < 2:
        return None
    vectors = embedding.encode([text or ' ' for _, _, text in windows], check)
    sims = [sum(a * b for a, b in zip(vectors[i], vectors[i + 1])) for i in range(len(vectors) - 1)]
    positions = [round((windows[i][1] + windows[i + 1][0]) / 2, 2) for i in range(len(windows) - 1)]
    return dict(positions=positions, scores=_depth_scores(sims))


def _candidates(signal, start, end, n):
    """범위 안에서 점수가 높은 후보 시각 n개(시간순)."""
    if not signal:
        return []
    rows = [(p, s) for p, s in zip(signal['positions'], signal['scores']) if start <= p <= end]
    rows.sort(key=lambda row: -row[1])
    return sorted(p for p, _ in rows[:n])


def _best_boundary_within(signal, start, end, existing, min_gap):
    """범위 안에서 신호가 가장 센 경계(양끝·기존 경계와 min_gap 이상). 신호가 없으면 중간점."""
    if end - start < min_gap * 2:
        return None
    order = sorted(zip(signal['positions'], signal['scores']), key=lambda row: -row[1]) if signal else []
    for pos, _ in order:
        if pos - start >= min_gap and end - pos >= min_gap and all(abs(pos - b) >= min_gap for b in existing):
            return pos
    mid = (start + end) / 2
    return mid if all(abs(mid - b) >= min_gap for b in existing) else None


def split_chunks(words, duration, compressed, signal, settings, fits=None):
    """압축 텍스트가 상한을 넘는 청크를 신호가 센 곳에서 둘로 나누기를 반복한다(reference _split_into_chunks).

    fits(chunk) - 그 청크의 PLAN 프롬프트가 문맥에 드는가. 주면 max_chunks 에 닿은 뒤에도 안 드는 청크를 더 나눈다.
    왜: 4시간 영상은 청크 12개면 하나가 약 9,400자라 프롬프트가 넘쳐 뒤가 잘렸고, 그 부분은 목차를 나눌 때 보이지 않았다.
        문맥에 드는 영상은 이 단계가 아무것도 하지 않아 결과가 같다.
    """
    bounds = []
    while len(compressed) > settings.chunk_chars and len(bounds) + 1 < settings.max_chunks:
        points = [0.0] + sorted(bounds) + [duration]
        sizes = [(len(compress_text(words, s, e, settings.compress_step_sec)), s, e)
                 for s, e in zip(points, points[1:])]
        oversized = [row for row in sizes if row[0] > settings.chunk_chars]
        if not oversized:
            break
        _, s, e = max(oversized)
        new = _best_boundary_within(signal, s, e, bounds, settings.min_chunk_gap_sec)
        if new is None:
            break
        bounds.append(new)

    def chunk(s, e):
        return dict(start=s, end=e, text=compress_text(words, s, e, settings.compress_step_sec),
                    candidates=_candidates(signal, s, e, settings.candidates_per_chunk))

    while fits:
        points = [0.0] + sorted(bounds) + [duration]
        over = [(s, e) for s, e in zip(points, points[1:]) if not fits(chunk(s, e))]
        if not over:
            break
        s, e = max(over, key=lambda row: row[1] - row[0])
        new = _best_boundary_within(signal, s, e, bounds, settings.min_chunk_gap_sec)
        if new is None:
            break   # 180초보다 짧아 더 못 나누면 _Caller.ask 의 안전장치(자르기)에 맡긴다
        bounds.append(new)
    points = [0.0] + sorted(bounds) + [duration]
    return [chunk(s, e) for s, e in zip(points, points[1:])]


# ---------------------------------------------------------------------------
# anchor → 단어 시각 (reference word_lookup.py)
# ---------------------------------------------------------------------------

_NORMALIZE = re.compile(r'[^\w가-힣]+')


def normalize(text):
    return _NORMALIZE.sub('', text or '')


def find_anchor(anchor, words, start_idx, settings, end_idx=None):
    """anchor 문장을 words[start_idx:end_idx] 에서 6~10 단어 창으로 퍼지 매칭. (단어 번호, 유사도) 또는 (None, 최고 유사도).

    end_idx: 청크·구간 끝. 반복이 많은 강의에서 뒤 청크의 같은 말이 더 잘 맞으면 경계가 청크 끝으로 몰려
    그 청크의 나머지 목차가 사라졌다(2026-11-03).
    """
    target = normalize(anchor)
    limit = len(words) if end_idx is None else min(end_idx, len(words))
    if len(target) < 4 or start_idx >= limit:
        return None, 0.0
    best_idx, best = None, 0.0
    for i in range(start_idx, limit):
        for size in range(max(3, settings.anchor_words - 2), settings.anchor_words + 3):
            # 끝에 단어가 모자라도 남은 단어만으로 한 번은 비교한다(reference 는 건너뛰어 마지막 구간 anchor 를 놓쳤다)
            end = min(i + size, limit)
            candidate = normalize(''.join(w.word for w in words[i:end]))
            if not candidate:
                continue
            matcher = difflib.SequenceMatcher(None, target, candidate)
            if matcher.real_quick_ratio() <= best or matcher.quick_ratio() <= best:
                continue
            ratio = matcher.ratio()
            if ratio > best:
                best_idx, best = i, ratio
                if ratio >= .99:
                    return best_idx, best
            if end == limit:
                break
    return (best_idx if best >= settings.fuzzy_threshold else None), best


def snap_next(sec, words):
    """sec 이상에서 시작하는 첫 단어의 시작(없으면 마지막 끝)."""
    return next((w.start for w in words if w.start >= sec), words[-1].end)


def apply_anchors(anchors, words, range_start, range_end, settings):
    """청크 안 anchor 목록 → 경계 시각 목록. 첫 anchor 는 청크 시작에 고정, 실패한 anchor 는 이웃 사이 균등 분할."""
    starts = [range_start]
    search_from = next((i for i, w in enumerate(words) if w.start >= range_start - .01), len(words))
    search_end = next((i for i, w in enumerate(words) if w.start >= range_end), len(words))
    for anchor in anchors[1:]:
        index, _ = find_anchor(anchor, words, search_from, settings, search_end)
        if index is None:
            starts.append(None)
            continue
        search_from = index + 1
        starts.append(words[index].start)
    # 실패 자리 채우기: 앞뒤 성공 지점 사이를 균등 분할
    for i, value in enumerate(starts):
        if value is None:
            j = next((k for k in range(i + 1, len(starts)) if starts[k] is not None), None)
            right = starts[j] if j is not None else range_end
            gap = (j if j is not None else len(starts)) - (i - 1)
            starts[i] = starts[i - 1] + (right - starts[i - 1]) / gap
    return [range_start] + [min(max(snap_next(s, words), range_start), range_end) for s in starts[1:]]


def resolve_boundaries(anchor_lists, chunks, words, duration, settings):
    """모든 청크의 anchor 를 시각으로 바꿔 [0, …, duration] 경계 목록을 만든다(너무 가까운 경계 제거)."""
    found = {0.0, duration}
    for chunk, anchors in zip(chunks, anchor_lists):
        if anchors:
            found.update(round(s, 2) for s in apply_anchors(anchors, words, chunk['start'], chunk['end'], settings))
    bounds = [0.0]
    for b in sorted(found)[1:]:
        if b - bounds[-1] >= settings.min_boundary_gap_sec or b == duration:
            bounds.append(b)
    if bounds[-1] < duration:
        bounds.append(duration)
    return bounds


# ---------------------------------------------------------------------------
# 프롬프트와 스키마 (reference prompts.py ANCHOR_*·SUMMARY_*; ko2en 제거, 후보 시각 추가)
# ---------------------------------------------------------------------------

PLAN_PROMPT = (
    '당신은 강의·발표·회의 영상의 구조 분석 전문가입니다.\n'
    '주어진 정보: 처리 범위, 압축된 전사 텍스트(각 줄 앞 [HH:MM:SS]는 그 발화의 시작 시각), '
    '임베딩 유사도로 고른 주제 전환 후보 시각.\n'
    '역할: 전사 텍스트를 읽고 주제가 실제로 전환되는 지점을 찾아, 각 구간이 시작되는 발화의 첫 6~10단어를 '
    '전사 텍스트에 있는 표현 그대로(오타·띄어쓰기 포함) anchor_text 로 인용하세요. 시각은 출력하지 마세요.\n'
    'anchor_text 규칙: "그래서", "이제" 같은 흔한 연결어로만 시작하지 말고 그 구간에만 나오는 표현을 고르세요. '
    '4단어 미만·15단어 초과는 금지합니다.\n'
    '구간 수: 아래 권장 범위를 지키되 하나의 완결된 주제를 한 구간으로 하고 너무 잘게 나누지 마세요(최소 2분 권장). '
    '첫 구간의 anchor_text 는 처리 범위의 첫 발화입니다. 후보 시각은 "이 근처에서 전환을 확인하라"는 힌트이며 '
    '전환이 없으면 무시하세요. segments 는 시간 순서입니다.\n\n'
    '[처리 범위]\n{start} ~ {end}\n전체 영상 길이: {duration}\n\n'
    '[구간 수 권장]\n이 범위는 {target_min}~{target_max}개 구간으로 나누세요\n\n'
    '[임베딩 경계 후보 - 이 근처에서 주제 전환을 확인]\n{candidates}\n\n'
    '[전사 텍스트]\n{text}')
LABEL_PROMPT = (
    '당신은 강의·발표·회의 콘텐츠 분석 전문가입니다. 하나의 구간 텍스트를 받아 한국어 제목·소제목·요약을 작성합니다.\n'
    '규칙: title 은 20자 이내로 핵심 주제만, subtitle 은 구간 안 세부 토픽을 실제로 다룬 수만큼 3~10개(각 15자 이내)'
    ' — 수칙·단계·종류처럼 여러 항목을 열거하면 항목마다 하나씩 적습니다(예: 수칙 10가지면 10개), '
    'summary 는 150자 이내로 내용을 직접 서술("영상은 ~한다" 같은 제3자 묘사 금지). '
    '원문의 용어를 그대로 쓰고 번역·번호·원문에 없는 숫자를 쓰지 않습니다.\n\n'
    '[구간 정보]\n순서: {index}번 구간 (전체 {count}개 중)\n범위: {start} ~ {end} ({seconds}초)\n\n'
    '[구간 텍스트]\n{text}')
# 구간 원문이 문맥보다 길 때만 쓴다: 조각마다 LABEL 을 받은 뒤 이 프롬프트로 구간 하나의 결과로 합친다(원문을 자르지 않으려고).
LABEL_MERGE_PROMPT = (
    '당신은 강의·발표·회의 콘텐츠 분석 전문가입니다. 하나의 구간이 길어 시간 순서대로 조각을 나눠 분석했습니다. '
    '조각별 결과를 합쳐 이 구간 전체의 한국어 제목·소제목·요약을 작성합니다.\n'
    '규칙: title 은 20자 이내로 구간 전체의 핵심 주제만, subtitle 은 구간 전체의 세부 토픽을 실제로 다룬 수만큼 3~10개(각 15자 이내)'
    ' — 조각에 걸쳐 열거된 항목(수칙·단계·종류)은 빠짐없이 항목마다 하나씩 적습니다, '
    'summary 는 150자 이내로 구간 전체 흐름을 직접 서술("영상은 ~한다" 같은 제3자 묘사 금지). '
    '조각 결과의 용어를 그대로 쓰고 번역·번호·조각 결과에 없는 숫자나 내용을 쓰지 않습니다.\n\n'
    '[구간 정보]\n순서: {index}번 구간 (전체 {count}개 중)\n범위: {start} ~ {end} ({seconds}초)\n\n'
    '[조각별 분석 결과]\n{text}')
REFINE_PROMPT = (
    '당신은 영상 구간 경계 검증 전문가입니다. 두 청크 사이 이음매(앞 청크 마지막 구간 + 뒤 청크 첫 구간)를 판단합니다.\n'
    'merge=true: 두 제목이 거의 같거나 하나가 다른 것의 확장이다, 두 요약이 같은 내용이다, 뒤 구간이 앞 구간의 세부 설명이다, '
    '확실한 주제 전환 없이 청크 경계 때문에 나눠진 것 같다. 제목이 비슷하면 적극적으로 merge=true.\n'
    'merge=false 인데 경계 위치만 어색하면 더 자연스러운 경계 발화의 첫 6~10단어를 new_anchor_text 에 그대로 인용하고, '
    '적절하면 빈 문자열을 둡니다.\n\n'
    '[앞 청크 마지막 구간]\n제목: {prev_title}\n요약: {prev_summary}\n텍스트: {prev_text}\n\n'
    '[뒤 청크 첫 구간]\n제목: {next_title}\n요약: {next_summary}\n텍스트: {next_text}')

LABEL_SCHEMA = dict(type='object', properties=dict(
    title=dict(type='string', minLength=1, maxLength=60),
    # 소제목 3~10개(2026-11-03, 사용자 지시). reference 는 2~4개라 열거형 구간(예: 수칙 10가지)이 4개에서 끊겼다.
    subtitle=dict(type='array', minItems=3, maxItems=10, items=dict(type='string', minLength=1, maxLength=40)),
    summary=dict(type='string', minLength=1, maxLength=400)),
    required=['title', 'subtitle', 'summary'], additionalProperties=False)
REFINE_SCHEMA = dict(type='object', properties=dict(merge=dict(type='boolean'), new_anchor_text=dict(type='string')),
                     required=['merge', 'new_anchor_text'], additionalProperties=False)


def plan_schema(target_max):
    return dict(type='object', properties=dict(segments=dict(
        type='array', minItems=1, maxItems=max(1, target_max),
        items=dict(type='object', properties=dict(anchor_text=dict(type='string', minLength=1)),
                   required=['anchor_text'], additionalProperties=False))),
        required=['segments'], additionalProperties=False)


# ---------------------------------------------------------------------------
# Qwen 호출
# ---------------------------------------------------------------------------

class _Caller:
    """토큰 예산 안에서 모델을 부른다. 프롬프트가 넘치면 가변 텍스트를 3/4 로 줄이기를 반복한다."""

    def __init__(self, model, check):
        self.model, self.check = model, check
        spec = model.spec
        self.cap = spec.context_tokens - spec.max_output_tokens - spec.safety_tokens
        self.calls = 0
        self.truncated = 0   # 안전장치로 텍스트를 잘라 보낸 호출 수(정상이면 0. 0이 아니면 그만큼 품질이 떨어졌다)

    def fits(self, prompt):
        count = getattr(self.model, 'prompt_tokens', None)
        tokens = count(prompt) if count else self.model.token_count(prompt) + 256
        return tokens <= self.cap

    def ask(self, template, fields, variable, schema):
        """template.format(**fields, **{variable: text}) 로 요청한다.

        PLAN 은 청크를 더 나누고(split_chunks fits), LABEL 은 조각으로 나눠 읽어(plan_chapters label) 넘치지 않게 한다.
        그래도 넘치면(더 나눌 수 없는 180초 미만 청크 등) 마지막 안전장치로 뒤를 3/4 씩 잘라 보내고 truncated 를 센다.
        """
        text = fields[variable]
        while True:
            self.check()
            prompt = template.format(**dict(fields, **{variable: text}))
            if self.fits(prompt) or len(text) < 50:
                break
            text = text[:len(text) * 3 // 4]
        if text != fields[variable]:
            self.truncated += 1
        self.calls += 1
        return self.model.generate(prompt, schema, self.check)


# ---------------------------------------------------------------------------
# 계획 본체 (reference SegmentPlanner.plan)
# ---------------------------------------------------------------------------

_PLACEHOLDER = re.compile(r'^구간\s*\d*$')


def fallback_title(text, index):
    """LABEL 이 쓸 수 없을 때: 첫 문장 20자(+…) 또는 '구간 N'."""
    first = next((s.strip() for s in re.split(r'[.!?\n]', text or '') if s.strip()), '')
    if not first:
        return f'구간 {index}'
    return first[:20].rstrip() + '...' if len(first) > 20 else first


def plan_chapters(words, duration, model, check, *, signal, settings, target_count=None, validate_title=None,
                  report=None):
    """단어 목록 → [{start, end, title, subtitle, summary}] (초 단위, 시간순).

    입력: signal - window_signal 결과(None 가능), validate_title(title, start, end) - 제목 검사(실패 시 예외 → 대체 제목)
          report - dict 를 주면 tier·청크·호출 수·anchor 매칭 통계를 넣는다
    """
    if not words:
        return [dict(start=0.0, end=duration, title='전체', subtitle=[], summary='')]
    caller = _Caller(model, check)
    compressed = compress_text(words, 0.0, duration, settings.compress_step_sec)
    tier = select_tier(duration, len(compressed), settings)

    def plan_fields(chunk, low, high):
        return dict(start=hhmmss(chunk['start']), end=hhmmss(chunk['end']), duration=hhmmss(duration),
                    target_min=low, target_max=high,
                    candidates='\n'.join(hhmmss(p) for p in chunk['candidates']) or '(없음)', text=chunk['text'])

    def plan_fits(chunk):
        return caller.fits(PLAN_PROMPT.format(**plan_fields(chunk, *target_range(tier, chunk['end'] - chunk['start']))))

    chunks = split_chunks(words, duration, compressed, signal, settings, fits=plan_fits)
    targets = [target_range(tier, c['end'] - c['start']) for c in chunks]
    if target_count:
        targets = _distribute(chunks, max(1, min(target_count, int(duration / 60) or 1)))

    # ── 1. PLAN: 청크마다 anchor 인용 ──
    anchor_lists = []
    for chunk, (low, high) in zip(chunks, targets):
        answer = caller.ask(PLAN_PROMPT, plan_fields(chunk, low, high), 'text', plan_schema(high))
        anchor_lists.append([str(s.get('anchor_text', '')).strip() for s in answer.get('segments', [])
                             if str(s.get('anchor_text', '')).strip()])
    bounds = resolve_boundaries(anchor_lists, chunks, words, duration, settings)

    # ── 2. LABEL: 구간마다 제목·소제목·요약 ──
    labels = {}

    def label(start, end, index, total):
        key = (round(start, 2), round(end, 2))
        if key in labels:
            return labels[key]
        text = text_range(words, start, end)
        fields = dict(index=index, count=total, start=hhmmss(start), end=hhmmss(end), seconds=int(end - start),
                      text=text or '(텍스트 없음)')
        if caller.fits(LABEL_PROMPT.format(**fields)):
            answer = caller.ask(LABEL_PROMPT, fields, 'text', LABEL_SCHEMA)
        else:
            answer = label_in_parts(start, end, fields)
        title = str(answer.get('title', '')).strip()[:settings.title_chars]
        try:
            if not title or _PLACEHOLDER.match(title):
                raise ValueError('placeholder')
            if validate_title:
                validate_title(title, start, end)
        except Exception:   # 모델이 낸 제목이 검사에 걸리면 실패 대신 원문 첫 문장으로 대체한다(reference 와 같다)
            title = fallback_title(text, index)
        value = dict(title=title,
                     subtitle=[str(s).strip() for s in answer.get('subtitle', []) if str(s).strip()],
                     summary=str(answer.get('summary', '')).strip()[:settings.summary_chars])
        labels[key] = value
        return value

    def label_in_parts(start, end, fields):
        """구간 원문이 문맥보다 길 때: 원문을 빠짐없이 연속 조각으로 나눠 조각마다 LABEL 을 받고 하나로 합친다.
        조각 수는 모든 조각의 LABEL 프롬프트가 문맥에 들 때까지 2, 3, … 로 늘린다(조각을 이으면 구간 원문 전체다)."""
        span = [w for w in words if w.start < end and w.end > start]   # text_range 와 같은 단어들
        if len(span) < 2:
            return caller.ask(LABEL_PROMPT, fields, 'text', LABEL_SCHEMA)
        for count in range(2, len(span) + 1):
            size = -(-len(span) // count)
            pieces = [span[i:i + size] for i in range(0, len(span), size)]
            asks = [dict(fields, start=hhmmss(max(start, piece[0].start)), end=hhmmss(min(end, piece[-1].end)),
                         seconds=int(min(end, piece[-1].end) - max(start, piece[0].start)), text=join_words(piece))
                    for piece in pieces]
            if all(caller.fits(LABEL_PROMPT.format(**ask)) for ask in asks):
                break
        results = [caller.ask(LABEL_PROMPT, ask, 'text', LABEL_SCHEMA) for ask in asks]
        lines = [f"{i}. [{ask['start']} ~ {ask['end']}] {str(result.get('title', '')).strip()}\n"
                 f"   소제목: {', '.join(str(s).strip() for s in result.get('subtitle', []))}\n"
                 f"   요약: {str(result.get('summary', '')).strip()}"
                 for i, (ask, result) in enumerate(zip(asks, results), 1)]
        return caller.ask(LABEL_MERGE_PROMPT, dict(fields, text='\n'.join(lines)), 'text', LABEL_SCHEMA)

    def labelled(bounds):
        pairs = list(zip(bounds, bounds[1:]))
        return [dict(start=s, end=e, **label(s, e, i, len(pairs))) for i, (s, e) in enumerate(pairs, 1)]

    plans = labelled(bounds)

    # ── 3. REFINE (T3): 청크 이음매 병합·이동 ──
    if tier == 3 and len(chunks) > 1:
        plans = _refine(plans, chunks, words, caller, settings)
    # ── 4. REBALANCE: 길이 균형 ──
    if len(plans) >= 2:
        plans = _rebalance(plans, words, signal, duration, settings, target_count)
    # ── 5. 경계가 바뀐 구간만 다시 LABEL (캐시된 구간은 그대로) ──
    plans = labelled([plans[0]['start']] + [p['end'] for p in plans])
    if report is not None:
        matched = sum(1 for lst in anchor_lists for _ in lst)
        report.update(tier=f'T{tier}', chunks=len(chunks), llm_calls=caller.calls, anchors=matched,
                      boundaries=len(bounds) - 1, window_points=len(signal['positions']) if signal else 0,
                      truncated_calls=caller.truncated)
    return plans


def _distribute(chunks, target):
    """사용자 지정 구간 수를 청크 길이에 비례해 배분한다(청크당 최소 1)."""
    total = sum(c['end'] - c['start'] for c in chunks)
    counts = [max(1, round((c['end'] - c['start']) / total * target)) for c in chunks]
    while sum(counts) > target and max(counts) > 1:
        counts[counts.index(max(counts))] -= 1
    while sum(counts) < target:
        counts[max(range(len(chunks)), key=lambda i: chunks[i]['end'] - chunks[i]['start'])] += 1
    return [(n, n) for n in counts]


def _refine(plans, chunks, words, caller, settings):
    """청크 시작 경계 ±refine_seam_sec 안의 이음매마다 merge 또는 경계 이동을 모델에 묻는다.
    병합 한도: 합친 길이가 REBALANCE 의 '긴 구간' 기준(평균 × rebalance_max_ratio 와 rebalance_min_abs_sec 중 큰 값)을
    넘으면 merge 답을 무시하고 경계를 둔다. 실측에서 4B 모델이 이음매 4곳을 모두 합쳐 33분 영상이 2구간이 된 것을 막는다."""
    seams = {round(c['start'], 1) for c in chunks[1:]}
    limit = max(statistics.mean(p['end'] - p['start'] for p in plans) * settings.rebalance_max_ratio,
                settings.rebalance_min_abs_sec)
    for i in range(len(plans) - 2, -1, -1):
        prev, nxt = plans[i], plans[i + 1]
        if not any(abs(prev['end'] - s) < settings.refine_seam_sec for s in seams):
            continue
        fields = dict(prev_title=prev['title'], prev_summary=prev['summary'],
                      prev_text=text_range(words, prev['start'], prev['end'])[-300:],
                      next_title=nxt['title'], next_summary=nxt['summary'],
                      next_text=text_range(words, nxt['start'], nxt['end'])[:300])
        answer = caller.ask(REFINE_PROMPT, fields, 'prev_text', REFINE_SCHEMA)
        if answer.get('merge'):
            if nxt['end'] - prev['start'] <= limit:
                plans[i:i + 2] = [dict(prev, end=nxt['end'])]
        elif str(answer.get('new_anchor_text', '')).strip():
            start_idx = next((k for k, w in enumerate(words) if w.start >= prev['start']), 0)
            end_idx = next((k for k, w in enumerate(words) if w.start >= nxt['end']), len(words))
            index, _ = find_anchor(answer['new_anchor_text'], words, start_idx, settings, end_idx)
            if index is not None and abs(words[index].start - prev['end']) > 10 and prev['start'] < words[index].start < nxt['end']:
                prev['end'] = nxt['start'] = words[index].start
    return plans


def _rebalance(plans, words, signal, duration, settings, target_count):
    """짧은 구간은 인접 구간과 합치고 긴 구간은 신호가 센 곳에서 나눈다(reference _rebalance_by_duration)."""
    iterations = settings.rebalance_max_iter
    if target_count:
        iterations = max(iterations, abs(len(plans) - target_count) + 2)
    for _ in range(iterations):
        if len(plans) < 2:
            break
        lengths = [p['end'] - p['start'] for p in plans]
        avg = statistics.mean(lengths)
        if target_count and len(plans) == target_count:
            break
        if target_count and len(plans) > target_count or not target_count and min(lengths) < avg * settings.rebalance_min_ratio:
            i = lengths.index(min(lengths))
            j = i - 1 if i > 0 and (i == len(plans) - 1 or lengths[i - 1] <= lengths[i + 1]) else i + 1
            lo, hi = min(i, j), max(i, j)
            plans[lo:hi + 1] = [dict(start=plans[lo]['start'], end=plans[hi]['end'], title='', subtitle=[], summary='')]
            continue
        if target_count and len(plans) < target_count:
            i, min_gap, min_abs = lengths.index(max(lengths)), 60.0, 120.0
        elif not target_count and max(lengths) > avg * settings.rebalance_max_ratio and max(lengths) > settings.rebalance_min_abs_sec:
            i, min_gap, min_abs = lengths.index(max(lengths)), settings.rebalance_min_gap_sec, settings.rebalance_min_abs_sec
        else:
            break
        if lengths[i] < min_abs:
            break
        cut = _best_boundary_within(signal, plans[i]['start'], plans[i]['end'], [], min_gap)
        if cut is None:
            break
        plans[i:i + 1] = [dict(start=plans[i]['start'], end=cut, title='', subtitle=[], summary=''),
                          dict(start=cut, end=plans[i]['end'], title='', subtitle=[], summary='')]
    return plans


# ---------------------------------------------------------------------------
# 자막 경계로 옮기기
# ---------------------------------------------------------------------------

def snap_to_cues(plans, rows):
    """구간 시각을 가장 가까운 자막 시작으로 옮겨 chapters[{id, owned_segment_ids, start_ms, end_ms, title, subtitle, summary}].

    rows 는 내용 있는 자막(시간순). 경계는 자막 사이에만 놓이고, 같은 자막으로 몰린 경계는 하나로 합친다(그 구간의 메타는 앞 구간이 가진다).
    """
    if not rows:
        fail('NO_TEXT', '분석할 자막 내용이 없습니다.')
    cuts, previous = [], 0
    for plan in plans[1:]:
        target = plan['start'] * 1000
        index = min(range(previous + 1, len(rows)), key=lambda k: abs(rows[k].start_ms - target), default=None)
        if index is None:
            break
        cuts.append(index)
        previous = index
    starts = [0] + cuts
    ends = cuts + [len(rows)]
    chapters = []
    for number, (begin, end, plan) in enumerate(zip(starts, ends, plans), 1):
        owned = rows[begin:end]
        chapters.append(dict(id=f'chapter-{number:03}', owned_segment_ids=[row.id for row in owned],
                             source_segment_ids=[row.id for row in owned],
                             start_ms=owned[0].start_ms, end_ms=owned[-1].end_ms,
                             title=plan['title'] or fallback_title(' '.join(row.text for row in owned), number),
                             subtitle=list(plan['subtitle']), summary=plan['summary']))
    return chapters
