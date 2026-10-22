"""
segmentation/boundary_detector.py
==================================
슬라이딩 윈도우 기반 토픽 경계 신호 계산 모듈.

알고리즘:
  1. 전체 words를 window_size_sec 크기 윈도우로 window_step_sec마다 슬라이딩
  2. 각 윈도우의 텍스트를 임베딩
  3. 인접한 두 윈도우 쌍의 코사인 유사도를 계산
  4. depth score 계산 (TextTiling 방식):
     단순 1-similarity 대신, 각 극소점 기준 양쪽 극대점까지의 합을 사용.
     유사도가 전반적으로 높아도 상대적 골짜기(local minimum)를 잘 잡음.
  5. SimilaritySignal 반환

depth score 원리:
  - 유사도 곡선에서 극소점 i에 대해:
    depth(i) = (max_left - sim[i]) + (max_right - sim[i])
    여기서 max_left = i 왼쪽의 가장 가까운 극대값, max_right = 오른쪽 극대값
  - 강의처럼 전반적 유사도가 높은 경우에도 상대적 변화량을 포착 가능

의존:
    segmentation.embedder  - Embedder
    stt.srt_merger         - extract_text_range
    stt.whisper_types      - WordSegment
    config.settings        - settings
    utils.logger           - get_logger
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np
from scipy.signal import find_peaks

from config.settings import settings
from segmentation.embedder import Embedder
from stt.srt_merger import extract_text_range
from stt.whisper_types import WordSegment
from utils.logger import get_logger

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# 데이터 클래스
# ---------------------------------------------------------------------------

@dataclass
class WindowPoint:
    center_sec: float
    start_sec: float
    end_sec: float
    text: str
    embedding: np.ndarray = field(repr=False)


@dataclass
class SimilaritySignal:
    """
    유사도 신호 전체.

    Attributes:
        positions:    각 경계 후보의 시각 (초)
        similarities: 코사인 유사도 [-1, 1] (낮을수록 경계 가능성 높음)
        depth_scores: TextTiling depth score (높을수록 경계 가능성 높음)
        windows:      WindowPoint 목록
    """
    positions:    List[float]
    similarities: List[float]
    depth_scores: List[float]
    windows:      List[WindowPoint] = field(repr=False)

    @property
    def is_empty(self) -> bool:
        return len(self.positions) == 0

    def boundary_score(self) -> List[float]:
        """
        depth_scores가 있으면 그것을, 없으면 1-similarity를 반환.
        높을수록 경계 가능성 높음.
        """
        if self.depth_scores and any(s > 0 for s in self.depth_scores):
            return self.depth_scores
        return [1.0 - s for s in self.similarities]


# ---------------------------------------------------------------------------
# 메인 클래스
# ---------------------------------------------------------------------------

class BoundaryDetector:

    def __init__(
        self,
        embedder: Optional[Embedder] = None,
        window_size_sec: Optional[int] = None,
        window_step_sec: Optional[int] = None,
    ):
        self.embedder         = embedder or Embedder()
        self._window_size_sec = window_size_sec
        self.window_step_sec  = window_step_sec or settings.window_step_sec

    def compute_signal(
        self,
        words: List[WordSegment],
        duration_sec: float,
    ) -> SimilaritySignal:
        if not words:
            logger.warning("compute_signal: words가 비어있음")
            return SimilaritySignal(positions=[], similarities=[], depth_scores=[], windows=[])

        window_size = self._window_size_sec or settings.dynamic_window_size(duration_sec)
        logger.info(
            f"유사도 신호 계산: duration={duration_sec:.0f}s "
            f"window={window_size}s step={self.window_step_sec}s"
        )

        windows = self._build_windows(words, duration_sec, window_size)
        if len(windows) < 2:
            logger.warning(f"윈도우 수 부족 ({len(windows)}개) → 경계 탐지 불가")
            return SimilaritySignal(positions=[], similarities=[], depth_scores=[], windows=windows)

        logger.info(f"윈도우 {len(windows)}개 생성 완료")

        texts      = [w.text for w in windows]
        embeddings = self.embedder.embed(texts)
        for i, wp in enumerate(windows):
            wp.embedding = embeddings[i]

        # 인접 윈도우 유사도 계산
        positions:    List[float] = []
        similarities: List[float] = []
        for i in range(len(windows) - 1):
            sim = self.embedder.cosine_sim(windows[i].embedding, windows[i + 1].embedding)
            pos = (windows[i].end_sec + windows[i + 1].start_sec) / 2.0
            positions.append(round(pos, 2))
            similarities.append(round(float(sim), 6))

        # depth score 계산 (TextTiling 방식)
        depth_scores = _compute_depth_scores(similarities)

        logger.info(
            f"유사도 신호 완료: {len(positions)}개 포인트 / "
            f"sim min={min(similarities):.3f} max={max(similarities):.3f} mean={float(np.mean(similarities)):.3f} / "
            f"depth max={max(depth_scores):.4f} mean={float(np.mean(depth_scores)):.4f}"
        )

        return SimilaritySignal(
            positions=positions,
            similarities=similarities,
            depth_scores=depth_scores,
            windows=windows,
        )

    def _build_windows(
        self,
        words: List[WordSegment],
        duration_sec: float,
        window_size_sec: int,
    ) -> List[WindowPoint]:
        windows: List[WindowPoint] = []
        step = self.window_step_sec
        start = 0.0

        while start < duration_sec:
            end    = min(start + window_size_sec, duration_sec)
            text   = extract_text_range(words, start, end)
            center = (start + end) / 2.0
            windows.append(WindowPoint(
                center_sec=round(center, 2),
                start_sec=round(start, 2),
                end_sec=round(end, 2),
                text=text,
                embedding=np.empty(0),
            ))
            if end >= duration_sec:
                break
            start += step

        if windows and windows[-1].end_sec < duration_sec:
            start  = max(0.0, duration_sec - window_size_sec)
            end    = duration_sec
            text   = extract_text_range(words, start, end)
            center = (start + end) / 2.0
            windows.append(WindowPoint(
                center_sec=round(center, 2),
                start_sec=round(start, 2),
                end_sec=round(end, 2),
                text=text,
                embedding=np.empty(0),
            ))

        seen: set = set()
        unique: List[WindowPoint] = []
        for w in windows:
            if w.center_sec not in seen:
                seen.add(w.center_sec)
                unique.append(w)

        logger.debug(f"윈도우 생성: {len(unique)}개 (window={window_size_sec}s, step={step}s)")
        return unique


# ---------------------------------------------------------------------------
# Depth Score (TextTiling 방식)
# ---------------------------------------------------------------------------

def _compute_depth_scores(similarities: List[float]) -> List[float]:
    """
    TextTiling depth score 계산.

    각 포인트 i에 대해:
        depth(i) = (max_left - sim[i]) + (max_right - sim[i])
        max_left  = i 왼쪽 방향에서 처음 만나는 극대값 (없으면 i까지 최댓값)
        max_right = i 오른쪽 방향에서 처음 만나는 극대값 (없으면 i부터 최댓값)

    결과: 높을수록 경계 가능성 높음 (골짜기가 깊을수록 점수 높음)
    정규화: [0, 1] 범위로 min-max 정규화
    """
    n = len(similarities)
    if n == 0:
        return []

    sim = np.array(similarities, dtype=np.float64)
    depth = np.zeros(n, dtype=np.float64)

    for i in range(n):
        # 왼쪽 극대값 탐색
        max_left = sim[i]
        for j in range(i - 1, -1, -1):
            if sim[j] >= max_left:
                max_left = sim[j]
            if j > 0 and sim[j] > sim[j - 1] and sim[j] >= sim[j + 1 if j + 1 < n else j]:
                break

        # 오른쪽 극대값 탐색
        max_right = sim[i]
        for j in range(i + 1, n):
            if sim[j] >= max_right:
                max_right = sim[j]
            if j < n - 1 and sim[j] > sim[j + 1] and sim[j] >= sim[j - 1]:
                break

        depth[i] = (max_left - sim[i]) + (max_right - sim[i])

    # min-max 정규화
    d_min, d_max = depth.min(), depth.max()
    if d_max > d_min:
        depth = (depth - d_min) / (d_max - d_min)
    else:
        depth = np.zeros(n, dtype=np.float64)

    return [round(float(v), 6) for v in depth]
