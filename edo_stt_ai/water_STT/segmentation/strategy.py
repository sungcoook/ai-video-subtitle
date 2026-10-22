"""
segmentation/strategy.py
========================
Tier 시스템 - 영상 길이/텍스트 길이 기반 자동 선택 전략.

3등급 분류 (모두 anchor + snap base):
    T1 - Single-pass anchor    : < 10분, 1+N+1 GPT 호출
    T2 - Chunked anchor        : 10~30분, M+N+1 GPT 호출
    T3 - Chunked + Refine      : >= 30분, M+M'+N+1 GPT 호출

핵심 원칙:
- 모든 등급이 anchor sentence 방식 사용 (GPT가 시각 직접 출력 X)
- 모든 등급이 word boundary snap (음성 없는 구간 회피)
- 모든 등급이 라벨링/요약 분리 (분할 호출 부담 최소)
- 짧을수록 GPT 한 번에 더 많이, 길수록 잘게 나눠 호출

자동 선택 규칙:
- 영상 길이와 압축 텍스트 길이를 모두 고려해 더 높은 등급 채택
- duration 기준이 우선 (사용자가 시간 감각으로 이해하기 쉬움)
- text 기준은 보조 (압축 결과가 임계 초과 시 강제 상승)

settings.json에서 강제 지정 가능:
    "segment_tier": "auto" | "T1" | "T2" | "T3"

이 모듈은 settings에 의존하지 않는다 (호출자가 segment_tier 값을 forced로 전달).
"""

from __future__ import annotations

from enum import Enum
from typing import Optional

from utils.logger import get_logger

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Tier enum
# ---------------------------------------------------------------------------

class Tier(Enum):
    """구간 분할 처리 등급."""
    T1 = "T1"  # < 10분 - single-pass anchor
    T2 = "T2"  # 10~30분 - chunked anchor
    T3 = "T3"  # >= 30분 - chunked + refine

    @property
    def needs_chunking(self) -> bool:
        """청크 분할이 필요한 등급인가? (T2, T3)"""
        return self in (Tier.T2, Tier.T3)

    @property
    def needs_refine(self) -> bool:
        """청크 이음매 refine 패스가 필요한 등급인가? (T3)"""
        return self is Tier.T3


# ---------------------------------------------------------------------------
# 자동 선택 임계값
# ---------------------------------------------------------------------------

# 영상 길이(초) 기준
_T1_MAX_SEC = 600     # 10분
_T2_MAX_SEC = 1800    # 30분

# 압축 텍스트 길이(자) 기준 (보조 판정)
# _COMPRESS_STEP_SEC = 30 기준이므로 30분 = 60줄 ≈ 6,000~12,000자
_T1_MAX_CHARS = 4000
_T2_MAX_CHARS = 12000


# ---------------------------------------------------------------------------
# 자동 선택
# ---------------------------------------------------------------------------

def select_tier(
    duration_sec: float,
    compressed_text_len: Optional[int] = None,
    forced: Optional[str] = None,
) -> Tier:
    """
    영상 길이와 압축 텍스트 길이를 모두 고려해 Tier를 결정한다.

    Args:
        duration_sec:        영상 전체 길이 (초)
        compressed_text_len: 압축 텍스트 길이 (자). None이면 duration만 사용
        forced:              강제 지정값. "auto" | "T1" | "T2" | "T3" | None
                             "auto" 또는 None이면 자동 선택, 그 외는 강제 적용
                             (잘못된 값이면 자동 fallback)

    Returns:
        Tier
    """
    # 강제 지정 처리
    if forced and forced.lower() != "auto":
        try:
            t = Tier(forced.upper())
            logger.info(f"select_tier: forced={t.value}")
            return t
        except ValueError:
            logger.warning(
                f"select_tier: 알 수 없는 forced 값 '{forced}' → auto fallback"
            )

    # duration 기반
    if duration_sec < _T1_MAX_SEC:
        tier_by_duration = Tier.T1
    elif duration_sec < _T2_MAX_SEC:
        tier_by_duration = Tier.T2
    else:
        tier_by_duration = Tier.T3

    # text 기반 (보조)
    if compressed_text_len is None:
        chosen = tier_by_duration
        logger.info(
            f"select_tier: duration={duration_sec:.0f}s "
            f"→ {chosen.value} (duration only)"
        )
        return chosen

    if compressed_text_len < _T1_MAX_CHARS:
        tier_by_text = Tier.T1
    elif compressed_text_len < _T2_MAX_CHARS:
        tier_by_text = Tier.T2
    else:
        tier_by_text = Tier.T3

    # 더 높은 등급 채택 (T3 > T2 > T1)
    order = [Tier.T1, Tier.T2, Tier.T3]
    chosen = order[max(
        order.index(tier_by_duration),
        order.index(tier_by_text),
    )]

    logger.info(
        f"select_tier: duration={duration_sec:.0f}s ({tier_by_duration.value}) "
        f"text={compressed_text_len:,}자 ({tier_by_text.value}) "
        f"→ {chosen.value}"
    )
    return chosen


# ---------------------------------------------------------------------------
# 청크 수 결정 (T2/T3에서 사용)
# ---------------------------------------------------------------------------

def get_chunk_count(tier: Tier, duration_sec: float) -> int:
    """
    Tier별 권장 청크 수.

    T1은 1청크 (분할 안 함). T2/T3는 약 5~7분당 1청크.

    Args:
        tier:         처리 등급
        duration_sec: 영상 길이

    Returns:
        청크 수 (T1=1, T2=2~6, T3=3~12)
    """
    if tier is Tier.T1:
        return 1

    # 5분당 1청크 기준
    base = max(1, round(duration_sec / 360))  # 360s = 6분

    if tier is Tier.T2:
        return max(2, min(6, base))

    # T3
    return max(3, min(12, base))


# ---------------------------------------------------------------------------
# 구간당 권장 길이 (anchor 분할 시 GPT에게 힌트로 전달)
# ---------------------------------------------------------------------------

def get_target_segments_per_chunk(
    tier: Tier,
    chunk_duration_sec: float,
) -> tuple[int, int]:
    """
    청크 내에서 GPT에게 권장할 구간 수 범위 (min, max).

    대략 5분당 1구간 기준 + tier별 클램프.
    Tier별 청크 특성:
    - T1: 청크가 곷 영상 전체 → 구간 수 많아도 OK
    - T2/T3: 청크가 이미 분할되어 있음 → 중복 낭비 방지 위해 보수적

    Returns:
        (min_segments, max_segments)
    """
    minutes = chunk_duration_sec / 60.0

    if tier is Tier.T1:
        # T1은 청크 = 영상 전체
        # 5분 → 2, 10분 → 3, 15분 → 4분, 20분 → 5구간
        min_n = max(2, round(minutes / 5))
        max_n = max(min_n + 1, min(6, round(minutes / 3)))
        return (min_n, max_n)

    # T2/T3: 청크별 보수적 값
    # <5분 → 1~1, 5~10분 → 1~2, >=10분 → 2~3
    if minutes < 5:
        return (1, 1)
    if minutes < 10:
        return (1, 2)
    return (2, 3)
