"""
segmentation/segment_adjuster.py
=================================
유사도 신호(SimilaritySignal)에서 최종 구간(Segment) 목록을 생성.

알고리즘 (4단계):
  1. 피크 검출: boundary_score 배열에서 scipy find_peaks로 극대 피크 탐지
     - prominence 파라미터로 "얼마나 뚜렷한 경계인가" 제어
  2. Binary search: min_prominence를 [0, 1] 범위에서 탐색
     - 목표 구간 수(target_count)에 가장 가까운 결과 선택
     - 정확히 target_count가 안 나와도 ±허용 범위 내 최선 선택
  3. 최소 구간 길이 강제(settings.min_segment_sec):
     - 짧은 구간은 더 짧은 인접 구간 쪽으로 흡수
  4. Segment 생성: 확정된 경계 시각으로 start/end/text를 채운 Segment 목록 반환

영상 길이 적응:
  - target_count = settings.target_segment_count(duration_sec)
  - 30분→3~6개, 1시간→5~10개, 2시간→8~15개, 4시간→12~20개

주요 export:
    Segment          - 최종 구간 데이터클래스
    SegmentAdjuster  - 메인 클래스

의존:
    scipy.signal       - find_peaks
    numpy
    segmentation.boundary_detector - SimilaritySignal
    stt.srt_merger     - extract_text_range
    stt.whisper_types  - WordSegment
    config.settings    - settings
    utils.logger       - get_logger
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import numpy as np
from scipy.signal import find_peaks

from config.settings import settings
from segmentation.boundary_detector import SimilaritySignal
from stt.srt_merger import extract_text_range
from stt.whisper_types import WordSegment
from utils.logger import get_logger

logger = get_logger(__name__)

# Binary search 최대 반복 횟수
_BISECT_MAX_ITER = 40

# 목표 구간 수 허용 오차 (±이 값 이내면 허용)
_COUNT_TOLERANCE = 1


# ---------------------------------------------------------------------------
# 데이터 클래스
# ---------------------------------------------------------------------------

@dataclass
class Segment:
    """
    최종 확정된 하나의 구간.

    Attributes:
        index:      구간 순서 (0-based)
        start_sec:  구간 시작 시각 (초)
        end_sec:    구간 종료 시각 (초)
        text:       구간 내 평문 텍스트 (LLM 입력용)
        duration_sec: 구간 길이 (자동 계산)
    """
    index: int
    start_sec: float
    end_sec: float
    text: str = ""
    duration_sec: float = field(init=False)

    def __post_init__(self):
        self.duration_sec = round(self.end_sec - self.start_sec, 2)

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "start_sec": self.start_sec,
            "end_sec": self.end_sec,
            "duration_sec": self.duration_sec,
            "text": self.text,
        }

    def start_hhmmss(self) -> str:
        """start_sec을 HH:MM:SS 문자열로 반환 (출력 포맷용)."""
        return _sec_to_hhmmss(self.start_sec)

    def end_hhmmss(self) -> str:
        return _sec_to_hhmmss(self.end_sec)


# ---------------------------------------------------------------------------
# 메인 클래스
# ---------------------------------------------------------------------------

class SegmentAdjuster:
    """
    SimilaritySignal → List[Segment] 변환기.

    Attributes:
        words (List[WordSegment]): 전체 단어 목록 (텍스트 추출용)
        duration_sec (float):     전체 오디오 길이 (초)
        target_count (int):       목표 구간 수. None이면 settings에서 자동 계산
    """

    def __init__(
        self,
        words: List[WordSegment],
        duration_sec: float,
        target_count: Optional[int] = None,
    ):
        self.words = words
        self.duration_sec = duration_sec
        self.target_count = target_count or settings.target_segment_count(duration_sec)
        self.min_segment_sec = settings.min_segment_sec

        logger.info(
            f"SegmentAdjuster 초기화: duration={duration_sec:.0f}s "
            f"target_count={self.target_count} min_segment={self.min_segment_sec}s"
        )

    # ------------------------------------------------------------------
    # 공개 인터페이스
    # ------------------------------------------------------------------

    def adjust(self, signal: SimilaritySignal) -> List[Segment]:
        """
        유사도 신호에서 최종 구간 목록을 생성한다.

        Args:
            signal: BoundaryDetector.compute_signal() 결과

        Returns:
            List[Segment] - index 순 정렬, text 채워짐
        """
        if signal.is_empty:
            logger.warning("신호가 비어있음 → 전체를 단일 구간으로 반환")
            return self._single_segment()

        scores = np.array(signal.boundary_score(), dtype=np.float64)
        positions = signal.positions  # List[float], 초

        logger.info(f"피크 검출 시작: {len(scores)}개 신호 포인트")

        # ── 1~2단계: binary search로 prominence 조정 ─────────────────
        best_boundaries = self._search_prominence(scores, positions)

        if not best_boundaries:
            logger.warning("경계 탐지 실패 → 전체를 단일 구간으로 반환")
            return self._single_segment()

        logger.info(f"초기 경계 {len(best_boundaries)}개 탐지 완료")

        # ── 3단계: 최소 구간 길이 강제 ───────────────────────────────
        enforced = self._enforce_min_length(best_boundaries)
        logger.info(
            f"최소 길이 강제 후 경계: {len(enforced)}개 "
            f"(min={self.min_segment_sec}s)"
        )

        # ── 4단계: Segment 생성 ───────────────────────────────────────
        segments = self._build_segments(enforced)
        logger.info(f"최종 구간 {len(segments)}개 생성 완료")

        for seg in segments:
            logger.debug(
                f"  [{seg.index}] {seg.start_hhmmss()} ~ {seg.end_hhmmss()} "
                f"({seg.duration_sec:.0f}s) text={len(seg.text)}chars"
            )

        return segments

    # ------------------------------------------------------------------
    # 내부: Binary search for prominence
    # ------------------------------------------------------------------

    def _search_prominence(
        self,
        scores: np.ndarray,
        positions: List[float],
    ) -> List[float]:
        """
        binary search로 min_prominence를 조정해 target_count에 가장 가까운
        경계 목록을 반환한다.

        탐색 범위: prominence ∈ [0.0, 1.0]
        수렴 조건: 피크 수가 (target_count - 1) ± _COUNT_TOLERANCE 이내
                  (구간 수 = 경계 수 + 1)
        """
        target_boundaries = self.target_count - 1  # 경계 수 = 구간 수 - 1

        lo, hi = 0.0, 1.0
        best_boundaries: List[float] = []
        best_diff = float("inf")

        for iteration in range(_BISECT_MAX_ITER):
            mid = (lo + hi) / 2.0
            boundaries = self._find_peaks_at_prominence(scores, positions, mid)
            n = len(boundaries)
            diff = abs(n - target_boundaries)

            logger.debug(
                f"bisect iter={iteration:02d} prominence={mid:.4f} "
                f"boundaries={n} target={target_boundaries} diff={diff}"
            )

            # 더 좋은 결과 갱신
            if diff < best_diff or (
                diff == best_diff and n >= target_boundaries
            ):
                best_diff = diff
                best_boundaries = boundaries

            # 수렴 판단
            if diff <= _COUNT_TOLERANCE:
                logger.info(
                    f"binary search 수렴: prominence={mid:.4f} "
                    f"boundaries={n} (iter={iteration})"
                )
                break

            # 방향 조정: 경계 많으면 prominence ↑ (더 강한 피크만), 적으면 ↓
            if n > target_boundaries:
                lo = mid
            else:
                hi = mid

            # 탐색 범위가 너무 좁아지면 종료
            if hi - lo < 1e-6:
                logger.debug("binary search: 탐색 범위 수렴 종료")
                break

        logger.info(
            f"binary search 완료: best_diff={best_diff} "
            f"boundaries={len(best_boundaries)}"
        )
        return best_boundaries

    def _find_peaks_at_prominence(
        self,
        scores: np.ndarray,
        positions: List[float],
        min_prominence: float,
    ) -> List[float]:
        """
        주어진 prominence 기준으로 피크를 탐지하고 경계 시각 목록을 반환한다.

        Args:
            scores:          boundary_score 배열 (높을수록 경계 가능성)
            positions:       각 점수에 대응하는 시각 (초)
            min_prominence:  최소 prominence (0~1)

        Returns:
            경계 시각 목록 (float, 초), 오름차순 정렬
        """
        if len(scores) < 3:
            # 신호가 너무 짧으면 최댓값 하나만 경계로
            if len(scores) > 0 and min_prominence < 0.5:
                peak_idx = int(np.argmax(scores))
                return [positions[peak_idx]]
            return []

        peak_indices, _ = find_peaks(
            scores,
            prominence=min_prominence,
            # distance: 최소 간격 (인접 피크 억제) - window_step 기준 최소 2포인트
            distance=max(1, int(self.min_segment_sec / settings.window_step_sec / 2)),
        )

        return sorted([positions[i] for i in peak_indices])

    # ------------------------------------------------------------------
    # 내부: 최소 구간 길이 강제
    # ------------------------------------------------------------------

    def _enforce_min_length(self, boundaries: List[float]) -> List[float]:
        """
        최소 구간 길이(min_segment_sec)보다 짧은 구간이 생기면 경계를 제거한다.

        전략:
        - 전체 경계(0 + boundaries + duration)로 구간 목록 구성
        - 짧은 구간 발견 시 해당 구간 양쪽 경계 중 점수가 낮은 쪽 제거
        - 제거 후 다시 검사 (반복)
        """
        if not boundaries:
            return []

        boundaries = sorted(boundaries)
        changed = True
        while changed:
            changed = False
            all_pts = [0.0] + boundaries + [self.duration_sec]
            new_boundaries = list(boundaries)

            for i in range(len(all_pts) - 1):
                seg_len = all_pts[i + 1] - all_pts[i]
                if seg_len < self.min_segment_sec:
                    # 이 구간을 만드는 경계 제거
                    # - 왼쪽 경계 = all_pts[i] (0.0이면 건드릴 수 없음)
                    # - 오른쪽 경계 = all_pts[i+1] (duration이면 건드릴 수 없음)
                    left_b = all_pts[i]
                    right_b = all_pts[i + 1]
                    removed = False

                    if right_b < self.duration_sec and right_b in new_boundaries:
                        new_boundaries.remove(right_b)
                        removed = True
                    elif left_b > 0.0 and left_b in new_boundaries:
                        new_boundaries.remove(left_b)
                        removed = True

                    if removed:
                        changed = True
                        break  # 리스트 변경 후 재시작

            boundaries = sorted(new_boundaries)

        return boundaries

    # ------------------------------------------------------------------
    # 내부: Segment 생성
    # ------------------------------------------------------------------

    def _build_segments(self, boundaries: List[float]) -> List[Segment]:
        """확정된 경계 시각으로 Segment 목록 생성. 각 구간 텍스트 채움."""
        all_pts = [0.0] + sorted(boundaries) + [self.duration_sec]
        segments: List[Segment] = []

        for i, (start, end) in enumerate(zip(all_pts[:-1], all_pts[1:])):
            text = extract_text_range(self.words, start, end)
            segments.append(Segment(
                index=i,
                start_sec=round(start, 2),
                end_sec=round(end, 2),
                text=text,
            ))

        return segments

    def _single_segment(self) -> List[Segment]:
        """전체를 단일 구간으로 반환 (경계 탐지 실패 fallback)."""
        text = extract_text_range(self.words, 0.0, self.duration_sec)
        return [Segment(index=0, start_sec=0.0, end_sec=self.duration_sec, text=text)]


# ---------------------------------------------------------------------------
# 유틸
# ---------------------------------------------------------------------------

def _sec_to_hhmmss(sec: float) -> str:
    """초 → HH:MM:SS 문자열 (로그 출력용)."""
    sec = max(0.0, sec)
    total = int(sec)
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    return f"{h:02d}:{m:02d}:{s:02d}"
