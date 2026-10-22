"""
utils/word_lookup.py
====================
Anchor sentence 기반 구간 분할의 후처리 유틸 모듈.

T1~T3 모든 tier가 공유하는 base. GPT가 시각이 아닌 "구간 시작 발화 인용"
(anchor_text)을 출력하면, 이 모듈이 그 anchor를 word 시퀀스에서 검색해
정확한 timestamp를 추출한다. 또한 임의의 시각이 음성 없는 구간 한가운데에
떨어지지 않도록 가까운 word boundary로 snap한다.

핵심 export:
    normalize_text(text)              - 공백/문장부호 제거 정규화
    snap_to_word_boundary(...)        - 시각 → 가까운 word 시작/끝
    find_anchor_in_words(...)         - anchor 문장 → 첫 매칭 word 위치
    apply_anchors_to_segments(...)    - anchor 리스트 → (start, end) 리스트
    WordLookupResult                  - 검색 결과 데이터클래스

설계 원칙:
    1. GPT가 시각을 직접 다루지 않게 한다 (분 단위 라운딩 방지)
    2. 모든 경계는 실제 발화 시작/끝에 정렬한다 (음성 없는 구간 회피)
    3. 매칭 실패는 균등 분할로 fallback 후 snap 적용 (silent failure 없음)
    4. rapidfuzz 미설치 시 difflib fallback (느려도 동작은 함)

의존:
    rapidfuzz (권장, 없으면 difflib fallback)
    stt.whisper_types.WordSegment
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional, Tuple

from stt.whisper_types import WordSegment
from utils.logger import get_logger

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# rapidfuzz fallback
# ---------------------------------------------------------------------------

try:
    from rapidfuzz import fuzz as _rf_fuzz
    _HAS_RAPIDFUZZ = True
except ImportError:
    _HAS_RAPIDFUZZ = False
    from difflib import SequenceMatcher
    logger.warning(
        "rapidfuzz 미설치 - difflib fallback 사용 (느림). "
        "'pip install rapidfuzz' 권장."
    )


def _ratio(a: str, b: str) -> float:
    """0.0 ~ 1.0 범위의 문자열 유사도. rapidfuzz 또는 difflib."""
    if not a or not b:
        return 0.0
    if _HAS_RAPIDFUZZ:
        return _rf_fuzz.ratio(a, b) / 100.0
    return SequenceMatcher(None, a, b).ratio()


# ---------------------------------------------------------------------------
# 텍스트 정규화
# ---------------------------------------------------------------------------

# 한글, 영문, 숫자만 유지. 나머지(공백, 문장부호, 특수문자)는 모두 제거
# \w는 [A-Za-z0-9_]만 포함하므로 가-힣을 명시적으로 추가
_NORM_RE = re.compile(r"[^\w가-힣]+", re.UNICODE)


def normalize_text(text: str) -> str:
    """
    fuzzy match용 텍스트 정규화.

    공백, 문장부호, 특수문자를 모두 제거하고 한글/영문/숫자만 남긴다.
    예: "오늘은, 물 분자를 살펴봅시다." -> "오늘은물분자를살펴봅시다"
    """
    if not text:
        return ""
    return _NORM_RE.sub("", text)


# ---------------------------------------------------------------------------
# 데이터클래스
# ---------------------------------------------------------------------------

@dataclass
class WordLookupResult:
    """
    Anchor 검색 결과.

    Attributes:
        matched:       검색 성공 여부 (similarity >= threshold)
        word_index:    매칭된 첫 word의 인덱스 (-1이면 실패)
        start_sec:     매칭된 첫 word의 시작 시각
        end_sec:       매칭에 사용된 마지막 word의 종료 시각
        similarity:    매칭 유사도 (0.0~1.0)
        anchor_text:   원본 anchor 문장
        matched_text:  실제 매칭된 word 시퀀스 텍스트
    """
    matched: bool = False
    word_index: int = -1
    start_sec: float = 0.0
    end_sec: float = 0.0
    similarity: float = 0.0
    anchor_text: str = ""
    matched_text: str = ""


# ---------------------------------------------------------------------------
# Word boundary snap
# ---------------------------------------------------------------------------

def snap_to_word_boundary(
    target_sec: float,
    words: List[WordSegment],
    prefer: str = "next",
) -> float:
    """
    target_sec과 가장 가까운 word boundary로 시각을 보정한다.

    음성 없는 구간(긴 silence)이 있을 때 임의의 시각이 그 한가운데에
    떨어지지 않도록 자연스러운 발화 경계로 옮기는 것이 목적.

    Args:
        target_sec: 보정할 시각 (초)
        words:      전체 word 목록 (start 오름차순 정렬돼 있다고 가정)
        prefer:
            "next"    - target_sec 이상에서 시작하는 첫 word.start (구간 시작용, 기본)
            "prev"    - target_sec 이하에서 끝나는 마지막 word.end (구간 끝용)
            "nearest" - 가장 가까운 word 경계 (시작/끝 중)

    Returns:
        보정된 시각 (초). words가 비어있으면 target_sec 그대로.
    """
    if not words:
        return target_sec

    first_start = words[0].start
    last_end    = words[-1].end

    # 범위 밖
    if target_sec <= first_start:
        return first_start
    if target_sec >= last_end:
        return last_end

    if prefer == "next":
        # target_sec 이상에서 시작하는 첫 word
        for w in words:
            if w.start >= target_sec:
                return w.start
        return last_end

    if prefer == "prev":
        # target_sec 이하에서 끝나는 마지막 word
        result = first_start
        for w in words:
            if w.end <= target_sec:
                result = w.end
            else:
                break
        return result

    # nearest: 모든 word boundary 중 가장 가까운 것
    best      = first_start
    best_diff = abs(target_sec - first_start)
    for w in words:
        for boundary in (w.start, w.end):
            d = abs(target_sec - boundary)
            if d < best_diff:
                best_diff = d
                best      = boundary
    return best


# ---------------------------------------------------------------------------
# Anchor 검색
# ---------------------------------------------------------------------------

# 매칭에 사용할 anchor 앞쪽 단어 수 (대략 6~10단어)
_ANCHOR_WORD_COUNT = 8

# fuzzy 매칭 최소 유사도
_DEFAULT_FUZZY_THRESHOLD = 0.80


def find_anchor_in_words(
    anchor_text: str,
    words: List[WordSegment],
    start_idx: int = 0,
    fuzzy_threshold: float = _DEFAULT_FUZZY_THRESHOLD,
    anchor_word_count: int = _ANCHOR_WORD_COUNT,
) -> WordLookupResult:
    """
    anchor 문장을 word 시퀀스에서 검색해 첫 매칭 위치를 반환한다.

    검색 전략:
    1. anchor_text를 정규화 (공백/문장부호 제거)
    2. words[start_idx:]에 대해 슬라이딩 윈도우 검색
       (윈도우 크기 = anchor_word_count ± 2)
    3. 각 윈도우의 정규화 텍스트와 anchor 정규화 텍스트의 유사도 측정
    4. 가장 높은 유사도가 fuzzy_threshold 이상이면 매칭 성공
    5. 정확 매칭(similarity >= 0.99)을 발견하면 즉시 반환

    Args:
        anchor_text:        GPT가 출력한 구간 시작 인용 문장
        words:              전체 word 목록
        start_idx:          검색 시작 word 인덱스
                            (이전 anchor 매칭 위치 다음부터 검색)
        fuzzy_threshold:    매칭 인정 최소 유사도 (0.0~1.0)
        anchor_word_count:  매칭에 사용할 anchor 앞쪽 단어 수

    Returns:
        WordLookupResult. 실패 시 matched=False지만 best 시도 결과가
        남아 있어 호출자가 디버깅에 활용 가능.
    """
    if not anchor_text or not words or start_idx >= len(words):
        return WordLookupResult(anchor_text=anchor_text)

    norm_anchor = normalize_text(anchor_text)
    if len(norm_anchor) < 4:
        # 너무 짧은 anchor는 신뢰 불가
        return WordLookupResult(anchor_text=anchor_text)

    # 윈도우 크기: anchor 단어 수 ± 2
    win     = anchor_word_count
    win_min = max(3, win - 2)
    win_max = win + 2

    best    = WordLookupResult(anchor_text=anchor_text)
    n_words = len(words)

    for i in range(start_idx, n_words):
        # 이 위치에서 win_min ~ win_max개 단어까지 시도
        for w_size in range(win_min, win_max + 1):
            j = i + w_size
            if j > n_words:
                break
            window_text = "".join(words[k].word for k in range(i, j))
            norm_window = normalize_text(window_text)
            if not norm_window:
                continue
            sim = _ratio(norm_anchor, norm_window)
            if sim > best.similarity:
                best = WordLookupResult(
                    matched=sim >= fuzzy_threshold,
                    word_index=i,
                    start_sec=words[i].start,
                    end_sec=words[j - 1].end,
                    similarity=sim,
                    anchor_text=anchor_text,
                    matched_text=window_text.strip(),
                )
                if sim >= 0.99:
                    return best

    return best


# ---------------------------------------------------------------------------
# Anchor 리스트 → 구간 리스트
# ---------------------------------------------------------------------------

def apply_anchors_to_segments(
    anchors: List[dict],
    words: List[WordSegment],
    duration_sec: float,
    range_start: float = 0.0,
    range_end: Optional[float] = None,
) -> List[Tuple[float, float, dict, WordLookupResult]]:
    """
    GPT가 출력한 anchor 리스트를 (start_sec, end_sec) 구간 리스트로 변환.

    각 anchor는 dict 형태로 최소 "anchor_text" 키를 가져야 한다.
    제목, 요약 등 다른 키는 그대로 보존되어 호출자가 원본 dict를 받는다.

    동작:
    - 첫 anchor의 start = range_start (검색 안 함, 항상 시작점 고정)
    - 두 번째 anchor부터 find_anchor_in_words 호출
    - 다음 검색 시작 위치는 직전 매칭 word index + 1
    - segment[i].end_sec = matches[i+1].start_sec (인접 구간 연결)
    - 마지막 segment.end = range_end
    - 매칭 실패한 anchor는 인접 매칭 사이에서 균등 분할로 fallback
    - 최종적으로 모든 시각을 word boundary에 snap

    Args:
        anchors:      [{"anchor_text": "...", "title": "...", ...}, ...]
        words:        전체 word 목록
        duration_sec: 전체 영상 길이 (range_end 기본값으로 사용)
        range_start:  적용 범위 시작 (청크 처리 시 청크 시작 시각)
        range_end:    적용 범위 끝 (None이면 duration_sec)

    Returns:
        [(start_sec, end_sec, original_anchor_dict, lookup_result), ...]
        리스트 길이는 anchors와 동일.
    """
    if range_end is None:
        range_end = duration_sec

    if not anchors:
        return []

    # 범위 내 word 인덱스 추출
    range_words_idx = [
        i for i, w in enumerate(words)
        if w.start >= range_start - 0.01 and w.end <= range_end + 0.5
    ]
    if not range_words_idx:
        # 범위 내 word 없음 → 균등 분할 fallback
        logger.warning(
            f"apply_anchors: 범위 내 word 없음 "
            f"({range_start:.1f}~{range_end:.1f}) → 균등 분할 fallback"
        )
        return _equal_split_fallback(anchors, range_start, range_end)

    n           = len(anchors)
    matches: List[WordLookupResult] = []
    search_from = range_words_idx[0]
    range_last  = range_words_idx[-1]

    for i, a in enumerate(anchors):
        anchor_text = (a.get("anchor_text") or "").strip()

        if i == 0:
            # 첫 anchor는 항상 range_start에서 시작 (검색 안 함)
            matches.append(WordLookupResult(
                matched=True,
                word_index=search_from,
                start_sec=range_start,
                end_sec=range_start,
                similarity=1.0,
                anchor_text=anchor_text,
                matched_text="(범위 시작)",
            ))
            continue

        if not anchor_text:
            matches.append(WordLookupResult(anchor_text=""))
            continue

        result = find_anchor_in_words(
            anchor_text, words, start_idx=search_from,
        )

        if result.matched and result.word_index >= 0:
            # 다음 검색 위치 = 매칭된 word + 1
            search_from = min(result.word_index + 1, range_last)
        matches.append(result)

    # 매칭 실패한 anchor 자리 채우기
    _fill_failed_matches(matches, range_start, range_end)

    # snap 보정 (균등 분할로 채워진 시각 → 가까운 word 시작으로)
    for i, m in enumerate(matches):
        if i == 0:
            continue  # 첫 segment는 range_start 고정
        # 균등 분할로 채워졌거나 매칭 결과가 word 사이가 아닌 경우 snap
        snapped = snap_to_word_boundary(m.start_sec, words, prefer="next")
        m.start_sec = max(range_start, min(snapped, range_end))

    # (start, end) 결정 + 최종 클램핑
    out: List[Tuple[float, float, dict, WordLookupResult]] = []
    for i in range(n):
        start = matches[i].start_sec
        end   = matches[i + 1].start_sec if i + 1 < n else range_end
        start = max(range_start, min(start, range_end))
        end   = max(start,        min(end,   range_end))
        out.append((start, end, anchors[i], matches[i]))

    # 매칭 통계 로그
    ok = sum(1 for m in matches if m.matched and m.similarity >= _DEFAULT_FUZZY_THRESHOLD)
    logger.info(
        f"apply_anchors: {ok}/{n}개 매칭 성공 "
        f"(범위 {range_start:.0f}~{range_end:.0f}s)"
    )
    return out


def _fill_failed_matches(
    matches: List[WordLookupResult],
    range_start: float,
    range_end: float,
) -> None:
    """
    매칭 실패한 anchor의 start_sec을 인접 성공 anchor 사이에서 균등 분할로 채운다.
    matches 리스트를 in-place 수정.
    """
    n = len(matches)
    if n == 0:
        return

    # 첫 매치는 호출자가 항상 성공으로 설정함
    if not matches[0].matched:
        matches[0].start_sec = range_start
        matches[0].matched   = True

    i = 0
    while i < n:
        if matches[i].matched:
            # 다음 실패 구간 끝(= 다음 성공 anchor 인덱스)을 찾음
            j = i + 1
            while j < n and not matches[j].matched:
                j += 1
            if j > i + 1:
                left  = matches[i].start_sec
                right = matches[j].start_sec if j < n else range_end
                gap   = j - i  # 사이 칸 수
                step  = (right - left) / gap if gap > 0 else 0.0
                for k in range(i + 1, j):
                    matches[k].start_sec = left + step * (k - i)
                    matches[k].matched   = True   # 채워졌음 표시
            i = j
        else:
            i += 1


def _equal_split_fallback(
    anchors: List[dict],
    range_start: float,
    range_end: float,
) -> List[Tuple[float, float, dict, WordLookupResult]]:
    """word 매칭이 전혀 불가능할 때의 균등 분할 fallback."""
    n    = len(anchors)
    span = range_end - range_start
    out: List[Tuple[float, float, dict, WordLookupResult]] = []
    for i, a in enumerate(anchors):
        s = range_start + span * i / n
        e = range_start + span * (i + 1) / n
        result = WordLookupResult(
            matched=False,
            start_sec=s,
            end_sec=e,
            anchor_text=(a.get("anchor_text") or ""),
            matched_text="(균등 분할 fallback)",
        )
        out.append((s, e, a, result))
    return out
