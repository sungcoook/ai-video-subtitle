"""
segmentation/segment_planner.py
================================
Anchor 기반 Tier 분할 시스템 (W04~W07 통합)

흐름:
  1. 압축 텍스트 생성 & 길이 측정
  2. select_tier() → T1/T2/T3 결정
  3. 임베딩 depth score 신호 계산
  4. 청크 분할 (T1: 70k 상한, T2/T3: 5k 상한)
  5. ANCHOR_PLAN: 청크별 GPT → 구간 시작 발화 인용 (anchor_text)
  6. word_lookup.apply_anchors_to_segments → 정확한 timestamp 확정
  7. ANCHOR_LABEL: 각 구간 제목/소제목/요약 병렬 GPT
  8. (T3) ANCHOR_REFINE: 청크 이음매 검증 병합/재조정
  9. text/script 채우기

GPT 호출 횟수:
  T1: PLAN 1 + LABEL N + 요약 1
  T2: PLAN M + LABEL N + 요약 1  (병렬)
  T3: PLAN M + LABEL N + REFINE R + 요약 1  (병렬)

핵심 개선:
  - GPT가 시각 직접 출력 X → anchor_text 출력 → word_lookup이 정확한 timestamp 결정
  - 분 단위 라운딩 구조적으로 불가능
  - 모든 경계가 실제 발화 시작 시각에 정렬 (snap)
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import numpy as np

from config.settings import settings
from llm.prompts import (
    ANCHOR_PLAN_SYSTEM, ANCHOR_PLAN_USER_TEMPLATE,
    ANCHOR_LABEL_SYSTEM, ANCHOR_LABEL_USER_TEMPLATE,
    ANCHOR_REFINE_SYSTEM, ANCHOR_REFINE_USER_TEMPLATE,
)
from llm.vllm_client import LLMMessage, LLMResponse, VllmClient
from segmentation.boundary_detector import BoundaryDetector
from segmentation.embedder import Embedder
from segmentation.strategy import Tier, select_tier, get_target_segments_per_chunk
from stt.srt_merger import extract_text_range
from stt.whisper_types import WordSegment
from utils.logger import get_logger
from utils.word_lookup import apply_anchors_to_segments

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# 상수
# ---------------------------------------------------------------------------

_PLAN_MAX_TOKENS    = 4_000   # fallback: settings.plan_max_tokens 사용 권장
_LABEL_MAX_TOKENS   = 2_000   # fallback: settings.label_max_tokens 사용 권장
_REFINE_MAX_TOKENS  = 500     # fallback: settings.refine_max_tokens 사용 권장

_CHUNK_TEXT_LIMIT_T1   = 70_000   # T1: 단일 청크 상한
_CHUNK_TEXT_LIMIT_T2T3 = 5_000    # T2/T3: 강제 분할 상한 (W05)
_COMPRESS_STEP_SEC     = 10       # 경계 해상도 용 (M2: 30→10초)
_MAX_CANDIDATES        = 20
_MIN_CHUNK_GAP_SEC     = 180.0

# Rebalance (P): 구간 길이 균형 조정
_REBALANCE_MIN_RATIO   = 0.5      # 평균 × 0.5 미만 → 짧은 구간으로 병합 대상
_REBALANCE_MAX_RATIO   = 1.8      # 평균 × 1.8 초과 → 긴 구간으로 분할 대상
_REBALANCE_MIN_ABS_SEC = 900      # 긴 구간 분할은 절대 길이 15분 초과인 경우만
_REBALANCE_MAX_ITER    = 3        # 병합/분할 반복 상한
_REBALANCE_MIN_GAP_SEC = 120.0    # 분할 시 하위 구간 최소 길이


def _calc_max_segments(duration_sec: float) -> int:
    """
    사용자 target_count 상한.
    구간 최소 길이 = STT 청크 길이(chunk_max_sec, 기본 60초).
    5분 이하 영상은 1구간 허용.
    """
    chunk_sec = settings.chunk_max_sec  # 기본 60
    if duration_sec <= 300:  # 5분 이하
        return max(1, int(duration_sec / chunk_sec))
    return max(2, int(duration_sec / chunk_sec))


def _distribute_target_to_chunks(
    chunks: List,
    target_count: int,
    duration_sec: float,
) -> None:
    """
    target_count를 청크별 길이 비례로 배분해 target_min=target_max 설정.
    예: 4청크, target=6 → 청크 길이 비례로 [2,2,1,1] 배분.
    """
    if not chunks or target_count < 1:
        return
    total_dur = sum(c.end_sec - c.start_sec for c in chunks)
    if total_dur <= 0:
        return

    # 비례 배분 (최소 1구간/청크)
    raw = [(c.end_sec - c.start_sec) / total_dur * target_count for c in chunks]
    assigned = [max(1, round(r)) for r in raw]

    # 총합 조정 (반올림 오차)
    diff = sum(assigned) - target_count
    if diff > 0:
        # 초과: 가장 많이 배정된 청크부터 1씩 감소
        for _ in range(diff):
            idx = max(range(len(assigned)), key=lambda i: assigned[i])
            if assigned[idx] > 1:
                assigned[idx] -= 1
    elif diff < 0:
        # 부족: 가장 긴 청크부터 1씩 증가
        for _ in range(-diff):
            idx = max(range(len(chunks)), key=lambda i: chunks[i].end_sec - chunks[i].start_sec)
            assigned[idx] += 1

    for c, n in zip(chunks, assigned):
        c.target_min = n
        c.target_max = n


# ---------------------------------------------------------------------------
# 데이터 클래스
# ---------------------------------------------------------------------------

@dataclass
class SegmentPlan:
    """GPT가 결정한 단일 구간."""
    index: int
    start_sec: float
    end_sec: float
    title: str = ""
    subtitle: List[str] = field(default_factory=list)
    summary: str = ""
    ko2en_title: str = ""
    ko2en_subtitle: List[str] = field(default_factory=list)
    ko2en_summary: str = ""
    text: str = ""
    script: str = ""
    ko2en_script: str = ""
    error: Optional[str] = None

    @property
    def duration_sec(self) -> float:
        return round(self.end_sec - self.start_sec, 2)

    @property
    def is_ok(self) -> bool:
        return self.error is None and bool(self.title)

    @property
    def segment_index(self) -> int:
        return self.index

    def start_hhmmss(self) -> str:
        return _sec_to_hhmmss(self.start_sec)

    def end_hhmmss(self) -> str:
        return _sec_to_hhmmss(self.end_sec)

    def to_dict(self) -> dict:
        return {
            "timeline_start":          _sec_to_srt_ts(self.start_sec),
            "timeline_end":            _sec_to_srt_ts(self.end_sec),
            "timeline_title":          self.title,
            "timeline_subtitle":       self.subtitle,
            "timeline_summary":        self.summary,
            "timeline_script":         self.script,
            "ko2en_timeline_title":    self.ko2en_title,
            "ko2en_timeline_subtitle": self.ko2en_subtitle,
            "ko2en_timeline_summary":  self.ko2en_summary,
            "ko2en_timeline_script":   self.ko2en_script,
        }


@dataclass
class _Chunk:
    """내부 처리 단위."""
    chunk_index: int
    start_sec: float
    end_sec: float
    compressed_text: str
    candidates: List[Tuple[float, float]]
    prev_context: str = ""
    target_min: int = 1   # 권장 구간 수 최소 (N3)
    target_max: int = 3   # 권장 구간 수 최대 (N3)


# ---------------------------------------------------------------------------
# 메인 클래스
# ---------------------------------------------------------------------------

class SegmentPlanner:

    def __init__(
        self,
        client: Optional[VllmClient] = None,
        embedder: Optional[Embedder] = None,
    ):
        self.client   = client   or VllmClient()
        self.embedder = embedder or Embedder()

    # ------------------------------------------------------------------
    # 공개 인터페이스
    # ------------------------------------------------------------------

    def plan(
        self,
        words: List[WordSegment],
        duration_sec: float,
        srt_text: str = "",
        target_count: Optional[int] = None,
    ) -> List[SegmentPlan]:

        logger.info(f"SegmentPlanner.plan: duration={duration_sec:.0f}s ({_sec_to_hhmmss(duration_sec)})")

        if not words:
            return [SegmentPlan(index=0, start_sec=0.0, end_sec=duration_sec, title="전체")]

        # ── 1. 압축 텍스트 생성 ──────────────────────────────────────
        full_compressed = _compress_text(words, 0.0, duration_sec)
        text_len = len(full_compressed)
        logger.info(f"압축 텍스트={text_len:,}자")

        # ── 2. Tier 결정 (W03 strategy.py) ───────────────────────────
        tier = select_tier(
            duration_sec=duration_sec,
            compressed_text_len=text_len,
            forced=settings.segment_tier,
        )

        # ── 3. 임베딩 신호 ───────────────────────────────────────────
        signal = None
        if len(words) > 10 and duration_sec >= 60:
            detector = BoundaryDetector(embedder=self.embedder)
            signal   = detector.compute_signal(words, duration_sec)
            logger.info(f"임베딩 신호: {len(signal.positions)}개 포인트")

        # ── 4. 청크 분할 (W05: T2/T3는 5,000자 상한) ────────────────
        chunk_limit = _CHUNK_TEXT_LIMIT_T1 if tier is Tier.T1 else _CHUNK_TEXT_LIMIT_T2T3
        chunks = self._split_into_chunks(
            words, duration_sec, full_compressed, signal, chunk_limit,
        )

        # target 구간 수 범위 산정 (N3)
        for c in chunks:
            c.target_min, c.target_max = get_target_segments_per_chunk(
                tier, c.end_sec - c.start_sec,
            )

        # target_count 지정 시: 상한 클램프 + 청크별 비례 배분 (서두에 반영)
        clamped_target: Optional[int] = None
        if target_count is not None and target_count > 0:
            max_segs = _calc_max_segments(duration_sec)
            clamped_target = max(1, min(target_count, max_segs))
            if clamped_target != target_count:
                logger.info(
                    f"target_count={target_count} → 클램프={clamped_target} "
                    f"(상한={max_segs}, 구간 최소 {settings.chunk_max_sec}초)"
                )
            else:
                logger.info(f"target_count={clamped_target} (상한={max_segs})")
            _distribute_target_to_chunks(chunks, clamped_target, duration_sec)

        logger.info(f"Tier={tier.value}  청크={len(chunks)}개")
        for c in chunks:
            logger.info(
                f"  청크 {c.chunk_index}: {_sec_to_hhmmss(c.start_sec)} ~ "
                f"{_sec_to_hhmmss(c.end_sec)} "
                f"텍스트={len(c.compressed_text):,}자 "
                f"target={c.target_min}~{c.target_max}구간"
            )

        # ── 5. ANCHOR_PLAN: GPT가 구간 시작 발화 인용 ────────────────
        anchor_lists = self._run_anchor_plan_gpt(chunks, duration_sec)

        # ── 6. Anchor → 경계 시각 변환 (W07: word_lookup 사용) ───────
        boundaries = self._resolve_anchors(anchor_lists, chunks, words, duration_sec)
        logger.info(f"경계 확정: {len(boundaries)}개")
        for b in boundaries:
            logger.info(f"  {_sec_to_hhmmss(b)} ({b:.1f}s)")

        # ── 7. LABEL: 구간별 제목/소제목/요약 병렬 ───────────────────
        plans = self._run_label(boundaries, words, duration_sec)
        label_count = len(plans)  # LABEL 직후 구간 수 기록 (변경 감지용)

        # ── 8. REFINE: T3 청크 이음매 검증 (W06) ────────────────────
        if tier.needs_refine and len(chunks) > 1:
            plans = self._run_refine(plans, chunks, words, duration_sec)

        # ── 8b. REBALANCE: 구간 길이 균형 조정 (P)
        if len(plans) >= 2:
            plans = self._rebalance_by_duration(
                plans, words, signal, duration_sec, target_count=clamped_target,
            )

        # ── 8c. REFINE/REBALANCE로 구간 수 변경 시 → 전체 LABEL 재호출
        if len(plans) != label_count and len(plans) >= 1:
            logger.info(
                f"REFINE/REBALANCE 후 구간 수 변경 ({label_count}→{len(plans)}) "
                f"→ LABEL 전체 재호출"
            )
            new_boundaries = [plans[0].start_sec]
            for p in plans:
                new_boundaries.append(p.end_sec)
            plans = self._run_label(new_boundaries, words, duration_sec)

        if not plans:
            logger.warning("GPT 구간 계획 전체 실패 → 단일 구간 fallback")
            return [SegmentPlan(
                index=0, start_sec=0.0, end_sec=duration_sec,
                title="전체", error="GPT 실패",
            )]

        # ── 9. 텍스트·SRT 채우기 ─────────────────────────────────────
        for plan in plans:
            plan.text   = extract_text_range(words, plan.start_sec, plan.end_sec)
            plan.script = _extract_segment_srt(srt_text, plan.start_sec, plan.end_sec)

        logger.info(f"SegmentPlanner 완료: {len(plans)}개 구간 (Tier={tier.value})")
        if clamped_target is not None:
            if len(plans) == clamped_target:
                logger.info(f"  ✔ 사용자 지정 구간 수 {clamped_target}개 달성")
            else:
                min_seg = settings.chunk_max_sec
                logger.warning(
                    f"  ⚠ 사용자 지정={clamped_target}개 → 실제={len(plans)}개 "
                    f"(구간 최소 {min_seg}초 제약으로 더 분할 불가)"
                )
        else:
            logger.info("  구간 수: 자동 결정")
        for p in plans:
            logger.info(
                f"  [{p.index}] {p.start_hhmmss()} ~ {p.end_hhmmss()} "
                f"({p.duration_sec:.0f}s) {p.title!r}"
            )
        return plans

    # ------------------------------------------------------------------
    # 청크 분할 (W05)
    # ------------------------------------------------------------------

    def _split_into_chunks(
        self,
        words: List[WordSegment],
        duration_sec: float,
        full_compressed: str,
        signal,
        chunk_text_limit: int,
    ) -> List[_Chunk]:
        """
        압축 텍스트 길이 기반 반복 분할 (M1).

        알고리즘:
        1. 전체를 1청크로 시작
        2. 최대 청크 음: 텍스트가 chunk_text_limit 초과하는 청크가 있는가?
        3. 있으면 그 중 가장 큰 청크를 골라 내부에서 임베딩 경계 하나 추가
        4. 모든 청크가 상한 이하 또는 MAX_CHUNKS 도달시 종료

        기존(치명적): 임베딩 경계 top-N을 한꺼번에 고르면 텍스트 길이를
        전혀 못 고려해 한 청크가 상한을 크게 초과하고 또 다른 청크는 식각이
        되는 불균형이 생겼음 (km101 1차 실행: 3733 / 8174 / 300자).
        """
        text_len = len(full_compressed)

        if text_len <= chunk_text_limit:
            cands = _top_candidates(signal, 0.0, duration_sec, _MAX_CANDIDATES)
            return [_Chunk(0, 0.0, duration_sec, full_compressed, cands)]

        MAX_CHUNKS = 12
        boundaries: List[float] = []

        while len(boundaries) + 1 < MAX_CHUNKS:
            all_pts = [0.0] + sorted(boundaries) + [duration_sec]

            # 각 청크 텍스트 길이 산정
            chunk_info = []  # [(start, end, text_len)]
            for cs, ce in zip(all_pts[:-1], all_pts[1:]):
                tl = len(_compress_text(words, cs, ce))
                chunk_info.append((cs, ce, tl))

            # 상한 초과인 청크 중 가장 큰 것
            oversized = [ci for ci in chunk_info if ci[2] > chunk_text_limit]
            if not oversized:
                break
            oversized.sort(key=lambda x: -x[2])
            cs_big, ce_big, tl_big = oversized[0]

            # 이 범위 안에서 임베딩 신호 가장 강한 경계 찾기
            new_b = self._find_best_boundary_within(
                signal, cs_big, ce_big, boundaries,
            )
            if new_b is None:
                logger.warning(
                    f"청크 분할 한계: [{_sec_to_hhmmss(cs_big)}~{_sec_to_hhmmss(ce_big)}] "
                    f"{tl_big:,}자 > 상한 {chunk_text_limit:,}자, 경계 미검출"
                )
                break

            boundaries.append(new_b)
            logger.debug(
                f"  청크 분할: [{_sec_to_hhmmss(cs_big)}~{_sec_to_hhmmss(ce_big)}] "
                f"({tl_big:,}자) → 경계 {_sec_to_hhmmss(new_b)} 추가"
            )

        # 최종 청크 구성
        all_pts = [0.0] + sorted(boundaries) + [duration_sec]
        chunks: List[_Chunk] = []
        for i, (cs, ce) in enumerate(zip(all_pts[:-1], all_pts[1:])):
            comp  = _compress_text(words, cs, ce)
            cands = _top_candidates(signal, cs, ce, _MAX_CANDIDATES)
            chunks.append(_Chunk(i, cs, ce, comp, cands))

        return chunks

    def _find_best_boundary_within(
        self,
        signal,
        range_start: float,
        range_end: float,
        existing: List[float],
        min_gap: float = _MIN_CHUNK_GAP_SEC,
    ) -> Optional[float]:
        """
        [range_start, range_end] 구간 안에서 임베딩 신호 가장 강한 경계 반환.

        제약:
        - 경계는 range 양쪽 끝에서 각각 min_gap 이상 떨어져야 함
          (너무 짧은 하위 청크가 생김 방지)
        - 기존 경계 목록과 min_gap 이상 떨어져야 함
        - 신호 없으면 중간점을 대체 반환

        제약 모두 만족하는 경계가 없으면 None.
        """
        # 하한이 너무 짧으면 분할 불가
        if range_end - range_start < min_gap * 2:
            return None

        if signal is None or signal.is_empty:
            mid = (range_start + range_end) / 2
            if all(abs(mid - b) >= min_gap for b in existing):
                return mid
            return None

        scores    = np.array(signal.boundary_score(), dtype=np.float64)
        positions = signal.positions
        top_idx   = np.argsort(scores)[::-1]

        for idx in top_idx:
            pos = positions[idx]
            # 구간 끝에서 min_gap 이상 떨어져 있어야 함
            if pos - range_start < min_gap:
                continue
            if range_end - pos < min_gap:
                continue
            # 기존 경계와도 min_gap 이상
            if all(abs(pos - b) >= min_gap for b in existing):
                return pos

        # 임베딩에서 적절한 경계 못 찾음 → 중간점 fallback
        mid = (range_start + range_end) / 2
        if all(abs(mid - b) >= min_gap for b in existing):
            return mid
        return None

    # ------------------------------------------------------------------
    # ANCHOR_PLAN: GPT 호출 → anchor 텍스트 목록
    # ------------------------------------------------------------------

    def _run_anchor_plan_gpt(
        self,
        chunks: List[_Chunk],
        duration_sec: float,
    ) -> List[List[str]]:
        """
        청크별 ANCHOR_PLAN GPT 병렬 호출.
        Returns: List[List[str]] — 청크별 anchor_text 목록.
        """
        responses = _run_async(self._anchor_plan_async(chunks, duration_sec))

        results: List[List[str]] = []
        for chunk, resp in zip(chunks, responses):
            anchors = self._parse_anchor_plan(resp, chunk)
            results.append(anchors)
            logger.info(
                f"  청크 {chunk.chunk_index} PLAN: {len(anchors)}개 anchor"
            )
            for a in anchors:
                logger.debug(f"    anchor: {a!r:.60}")

        return results

    async def _anchor_plan_async(
        self,
        chunks: List[_Chunk],
        duration_sec: float,
    ) -> List[LLMResponse]:
        """청크별 ANCHOR_PLAN GPT 비동기 병렬. JSON 파싱 실패 시 1회 retry (M3)."""
        semaphore = asyncio.Semaphore(settings.vllm_max_concurrent)

        async def _call(chunk: _Chunk, idx: int) -> LLMResponse:
            async with semaphore:
                msgs = self._build_anchor_plan_messages(chunk, duration_sec)
                orig_tok  = self.client.max_tokens
                orig_temp = self.client.temperature
                self.client.max_tokens = settings.plan_max_tokens
                try:
                    resp = await self.client.achat(msgs, index=idx)
                    # JSON 파싱 가능 확인
                    if resp.is_ok and _extract_json(resp.content) is not None:
                        return resp
                    # 1차 실패 → 온도 상향 retry
                    logger.warning(
                        f"  청크 {chunk.chunk_index} PLAN 1차 파싱 실패 → retry (temp +0.2)"
                    )
                    self.client.temperature = min(1.0, orig_temp + 0.2)
                    resp = await self.client.achat(msgs, index=idx)
                    return resp
                finally:
                    self.client.max_tokens  = orig_tok
                    self.client.temperature = orig_temp

        tasks = [_call(c, i) for i, c in enumerate(chunks)]
        responses = await asyncio.gather(*tasks)
        return sorted(responses, key=lambda r: r.index)

    def _build_anchor_plan_messages(
        self, chunk: _Chunk, duration_sec: float,
    ) -> List[LLMMessage]:
        prev_ctx = chunk.prev_context or "(첫 번째 청크)"
        user_content = ANCHOR_PLAN_USER_TEMPLATE.format(
            chunk_start_hhmmss=_sec_to_hhmmss(chunk.start_sec),
            chunk_end_hhmmss=_sec_to_hhmmss(chunk.end_sec),
            duration_hhmmss=_sec_to_hhmmss(duration_sec),
            prev_context=prev_ctx,
            compressed_text=chunk.compressed_text,
            target_min=chunk.target_min,
            target_max=chunk.target_max,
        )
        return [
            LLMMessage(role="system", content=ANCHOR_PLAN_SYSTEM),
            LLMMessage(role="user",   content=user_content),
        ]

    def _parse_anchor_plan(self, resp: LLMResponse, chunk: _Chunk) -> List[str]:
        """GPT 응답에서 anchor_text 목록 파싱."""
        if not resp.is_ok:
            logger.error(f"청크 {chunk.chunk_index} ANCHOR_PLAN 실패: {resp.error}")
            return []

        parsed = _extract_json(resp.content)
        if not parsed or "segments" not in parsed:
            logger.error(f"청크 {chunk.chunk_index} ANCHOR_PLAN JSON 파싱 실패")
            return []

        anchors = []
        for seg in parsed["segments"]:
            a = str(seg.get("anchor_text", "")).strip()
            if a:
                anchors.append(a)

        return anchors

    # ------------------------------------------------------------------
    # Anchor → 경계 시각 변환 (W07: word_lookup 사용)
    # ------------------------------------------------------------------

    def _resolve_anchors(
        self,
        anchor_lists: List[List[str]],
        chunks: List[_Chunk],
        words: List[WordSegment],
        duration_sec: float,
    ) -> List[float]:
        """
        anchor_text 목록 → 경계 시각 목록 변환.
        utils.word_lookup.apply_anchors_to_segments로 정확한 word timestamp 추출.
        """
        all_boundaries: set = {0.0, duration_sec}

        for chunk, anchor_texts in zip(chunks, anchor_lists):
            if not anchor_texts:
                continue

            # anchor_text 목록 → dict 목록으로 변환
            anchor_dicts = [{"anchor_text": a} for a in anchor_texts]

            # word_lookup으로 매칭 + snap
            results = apply_anchors_to_segments(
                anchors=anchor_dicts,
                words=words,
                duration_sec=duration_sec,
                range_start=chunk.start_sec,
                range_end=chunk.end_sec,
            )

            for start_sec, end_sec, anchor_dict, lookup in results:
                all_boundaries.add(round(start_sec, 2))

        boundaries = sorted(all_boundaries)

        # 너무 가까운 경계 제거 (최소 30초 간격)
        filtered = [boundaries[0]]
        for b in boundaries[1:]:
            if b - filtered[-1] >= 30.0 or b == duration_sec:
                filtered.append(b)

        # duration_sec 보장
        if filtered[-1] < duration_sec - 5:
            filtered.append(duration_sec)

        return filtered

    # ------------------------------------------------------------------
    # LABEL: 구간별 제목/소제목/요약 병렬
    # ------------------------------------------------------------------

    def _run_label(
        self,
        boundaries: List[float],
        words: List[WordSegment],
        duration_sec: float,
    ) -> List[SegmentPlan]:

        if len(boundaries) < 2:
            return [SegmentPlan(index=0, start_sec=0.0, end_sec=duration_sec, title="전체")]

        segs = list(zip(boundaries[:-1], boundaries[1:]))
        logger.info(f"LABEL 병렬 호출: {len(segs)}개 구간")

        label_results = _run_async(self._label_async(segs, words, duration_sec))

        plans: List[SegmentPlan] = []
        for i, ((start, end), parsed) in enumerate(zip(segs, label_results)):
            plan = SegmentPlan(index=i, start_sec=start, end_sec=end)

            if parsed:
                plan.title          = str(parsed.get("title",    "")).strip()[:50]
                plan.subtitle       = _to_str_list(parsed.get("subtitle",       []))
                plan.summary        = str(parsed.get("summary",   "")).strip()[:300]
                plan.ko2en_title    = str(parsed.get("ko2en_title",   "")).strip()[:100]
                plan.ko2en_subtitle = _to_str_list(parsed.get("ko2en_subtitle", []))
                plan.ko2en_summary  = str(parsed.get("ko2en_summary", "")).strip()[:500]

            # title이 비었거나 "구간 N" 같은 fallback이면 세그먼트 텍스트에서 생성 (O2)
            if not plan.title or _is_placeholder_title(plan.title):
                section_text = extract_text_range(words, start, end)
                plan.title   = _generate_fallback_title(section_text, i + 1)
                plan.error   = "LABEL GPT 실패 → fallback 제목 생성"
                logger.warning(
                    f"  LABEL [{i}] GPT 실패 → fallback 제목: {plan.title!r}"
                )

            logger.info(
                f"  LABEL [{i}] {_sec_to_hhmmss(start)}~{_sec_to_hhmmss(end)} "
                f"({int(end-start)}s) {plan.title!r}"
            )
            plans.append(plan)

        return plans

    async def _label_async(
        self,
        segs: List[Tuple[float, float]],
        words: List[WordSegment],
        duration_sec: float,
    ) -> List[Optional[dict]]:
        """
        구간별 LABEL GPT 병렬. JSON 파싱까지 완료한 parsed dict 반환.
        최대 3회 시도 (1차 기본 → 2차 temp+0.2 → 3차 temp+0.4). → 마지막까지 실패하면 None (O1).
        """
        semaphore = asyncio.Semaphore(settings.vllm_max_concurrent)
        total     = len(segs)

        async def _call(start: float, end: float, idx: int) -> Optional[dict]:
            async with semaphore:
                text = extract_text_range(words, start, end)
                msgs = [
                    LLMMessage(role="system", content=ANCHOR_LABEL_SYSTEM),
                    LLMMessage(role="user",   content=ANCHOR_LABEL_USER_TEMPLATE.format(
                        section_index=idx + 1,
                        section_count=total,
                        section_start_hhmmss=_sec_to_hhmmss(start),
                        section_end_hhmmss=_sec_to_hhmmss(end),
                        section_duration_sec=int(end - start),
                        section_text=text if text else "(텍스트 없음)",
                    )),
                ]
                orig_tok  = self.client.max_tokens
                orig_temp = self.client.temperature
                self.client.max_tokens = settings.label_max_tokens
                try:
                    # 최대 3회 시도
                    for attempt in range(3):
                        if attempt > 0:
                            new_temp = min(1.0, orig_temp + 0.2 * attempt)
                            self.client.temperature = new_temp
                            logger.warning(
                                f"  LABEL [{idx}] {attempt+1}차 시도 (temp={new_temp:.2f})"
                            )
                        resp = await self.client.achat(msgs, index=idx)
                        if resp.is_ok:
                            parsed = _extract_json(resp.content)
                            if parsed and parsed.get("title", "").strip():
                                return parsed
                    logger.error(f"  LABEL [{idx}] 3회 시도 모두 실패")
                    return None
                finally:
                    self.client.max_tokens  = orig_tok
                    self.client.temperature = orig_temp

        tasks = [_call(s, e, i) for i, (s, e) in enumerate(segs)]
        return await asyncio.gather(*tasks)

    # ------------------------------------------------------------------
    # REFINE: T3 청크 이음매 검증 (W06)
    # ------------------------------------------------------------------

    def _run_refine(
        self,
        plans: List[SegmentPlan],
        chunks: List[_Chunk],
        words: List[WordSegment],
        duration_sec: float,
    ) -> List[SegmentPlan]:
        """청크 경계 근처 구간 이음매를 검증해 merge 또는 경계 조정."""

        chunk_boundaries = {round(c.start_sec, 1) for c in chunks if c.start_sec > 0}

        # 청크 경계 근처(±60초)에 있는 구간 이음매만 검증
        refine_pairs: List[Tuple[int, int]] = []
        for i in range(len(plans) - 1):
            boundary = plans[i].end_sec
            if any(abs(boundary - cb) < 60 for cb in chunk_boundaries):
                refine_pairs.append((i, i + 1))

        if not refine_pairs:
            return plans

        logger.info(f"REFINE: {len(refine_pairs)}개 이음매 검증")

        results = _run_async(
            self._refine_async(plans, refine_pairs, words, duration_sec)
        )

        # 뒤에서부터 처리 (index 변화 최소화)
        to_merge: List[int] = []
        for prev_idx, next_idx, res in sorted(results, key=lambda x: x[0], reverse=True):
            if res["merge"]:
                to_merge.append(next_idx)
                logger.info(f"  REFINE: 구간 {prev_idx} + {next_idx} 병합")
            elif res["new_anchor_text"]:
                from utils.word_lookup import find_anchor_in_words
                lookup = find_anchor_in_words(
                    res["new_anchor_text"], words,
                    start_idx=next(
                        (j for j, w in enumerate(words)
                         if w.start >= plans[prev_idx].start_sec),
                        0
                    ),
                )
                if lookup.matched and abs(lookup.start_sec - plans[prev_idx].end_sec) > 10:
                    new_ts = lookup.start_sec
                    plans[prev_idx].end_sec   = new_ts
                    plans[next_idx].start_sec = new_ts
                    logger.info(
                        f"  REFINE: 구간 {prev_idx}/{next_idx} "
                        f"경계 조정 → {_sec_to_hhmmss(new_ts)}"
                    )

        # 병합 처리
        for merge_idx in sorted(to_merge, reverse=True):
            if merge_idx < len(plans):
                merged    = plans[merge_idx - 1]
                to_remove = plans[merge_idx]
                merged.end_sec = to_remove.end_sec
                merged.text    = extract_text_range(words, merged.start_sec, merged.end_sec)
                plans.pop(merge_idx)

        # 인덱스 재부여
        for i, p in enumerate(plans):
            p.index = i

        return plans

    async def _refine_async(
        self,
        plans: List[SegmentPlan],
        pairs: List[Tuple[int, int]],
        words: List[WordSegment],
        duration_sec: float,
    ) -> List[Tuple[int, int, dict]]:

        semaphore = asyncio.Semaphore(settings.vllm_max_concurrent)

        async def _call(prev_idx: int, next_idx: int) -> Tuple[int, int, dict]:
            async with semaphore:
                prev_p = plans[prev_idx]
                next_p = plans[next_idx]
                prev_text = extract_text_range(words, prev_p.start_sec, prev_p.end_sec)[-300:]
                next_text = extract_text_range(words, next_p.start_sec, next_p.end_sec)[:300]
                msgs = [
                    LLMMessage(role="system", content=ANCHOR_REFINE_SYSTEM),
                    LLMMessage(role="user",   content=ANCHOR_REFINE_USER_TEMPLATE.format(
                        prev_title=prev_p.title, prev_summary=prev_p.summary,
                        prev_text=prev_text,
                        next_title=next_p.title, next_summary=next_p.summary,
                        next_text=next_text,
                    )),
                ]
                orig = self.client.max_tokens
                self.client.max_tokens = settings.refine_max_tokens
                try:
                    resp = await self.client.achat(msgs, index=prev_idx)
                finally:
                    self.client.max_tokens = orig

                result = {"merge": False, "new_anchor_text": ""}
                if resp.is_ok:
                    parsed = _extract_json(resp.content)
                    if parsed:
                        result["merge"]           = bool(parsed.get("merge", False))
                        result["new_anchor_text"] = str(parsed.get("new_anchor_text", "")).strip()
                return prev_idx, next_idx, result

        tasks = [_call(p, n) for p, n in pairs]
        return await asyncio.gather(*tasks)

    # ------------------------------------------------------------------
    # REBALANCE: 구간 길이 균형 조정 (P)
    # ------------------------------------------------------------------

    def _rebalance_by_duration(
        self,
        plans: List[SegmentPlan],
        words: List[WordSegment],
        signal,
        duration_sec: float,
        target_count: Optional[int] = None,
    ) -> List[SegmentPlan]:
        """
        구간 길이 균형 조정.

        전략 (반복, 최대 _REBALANCE_MAX_ITER회):
          1. 짧은 구간 병합: duration < 평균 × _REBALANCE_MIN_RATIO
          2. 긴 구간 분할: duration > 평균 × _REBALANCE_MAX_RATIO AND > _REBALANCE_MIN_ABS_SEC
          3. target_count 지정 시: 목표 구간 수에 도달할 때까지 추가 병합/분할
          4. 한 패스에 어떤 조정도 안 발생하면 종료
        """
        max_iter = _REBALANCE_MAX_ITER
        if target_count is not None:
            max_iter = max(max_iter, abs(len(plans) - target_count) + 2)

        for iteration in range(max_iter):
            if len(plans) < 2:
                break

            durations = [p.duration_sec for p in plans]
            avg = sum(durations) / len(durations)
            min_d = min(durations)
            max_d = max(durations)

            logger.info(
                f"REBALANCE iter {iteration+1}: n={len(plans)} avg={avg:.0f}s "
                f"min={min_d:.0f}s max={max_d:.0f}s "
                f"(ratio min={min_d/avg:.2f} max={max_d/avg:.2f})"
            )

            # target_count 지정 시: ratio 기반 건너뛰고 target 기반만 실행
            if target_count is not None:
                if len(plans) == target_count:
                    break  # 목표 도달
                if len(plans) > target_count:
                    merged = self._rebalance_try_merge_short(
                        plans, words, avg=float("inf"),
                    )
                    if merged:
                        logger.info(
                            f"  REBALANCE target 병합: {len(plans)+1}→{len(plans)} "
                            f"(목표={target_count})"
                        )
                        continue
                elif len(plans) < target_count:
                    split = _run_async(
                        self._rebalance_try_split_for_target(
                            plans, words, signal, duration_sec,
                        )
                    )
                    if split:
                        logger.info(
                            f"  REBALANCE target 분할: {len(plans)-1}→{len(plans)} "
                            f"(목표={target_count})"
                        )
                        continue
                break  # 병합/분할 실패 → 종료

            # target_count 없을 때만 ratio 기반 조정
            # 1. 짧은 구간 병합
            merged_this_pass = self._rebalance_try_merge_short(plans, words, avg)
            if merged_this_pass:
                continue

            # 2. 긴 구간 분할
            split_this_pass = _run_async(
                self._rebalance_try_split_long_async(plans, words, signal, avg, duration_sec)
            )
            if split_this_pass:
                continue

            # 조정 없음 → 종료
            break

        # 인덱스 재부여
        for i, p in enumerate(plans):
            p.index = i
        return plans

    def _rebalance_try_merge_short(
        self,
        plans: List[SegmentPlan],
        words: List[WordSegment],
        avg: float,
    ) -> bool:
        """가장 짧은 구간 1개를 병합. 성공 시 True."""
        threshold = avg * _REBALANCE_MIN_RATIO

        # 가장 짧은 것 찾기
        short_idx = -1
        short_dur = float("inf")
        for i, p in enumerate(plans):
            if p.duration_sec < threshold and p.duration_sec < short_dur:
                short_idx = i
                short_dur = p.duration_sec

        if short_idx == -1:
            return False

        # 인접 구간 선택 (더 짧은 쪽)
        left = plans[short_idx - 1] if short_idx > 0 else None
        right = plans[short_idx + 1] if short_idx < len(plans) - 1 else None

        if left and right:
            target_idx = short_idx - 1 if left.duration_sec <= right.duration_sec else short_idx + 1
        elif left:
            target_idx = short_idx - 1
        elif right:
            target_idx = short_idx + 1
        else:
            return False

        lo = min(short_idx, target_idx)
        hi = max(short_idx, target_idx)

        # 통합: 두 구간 중 더 긴 쪽의 메타(제목/요약) 유지
        kept = plans[lo] if plans[lo].duration_sec >= plans[hi].duration_sec else plans[hi]
        merged = SegmentPlan(
            index=lo,
            start_sec=plans[lo].start_sec,
            end_sec=plans[hi].end_sec,
            title=kept.title,
            subtitle=kept.subtitle,
            summary=kept.summary,
            ko2en_title=kept.ko2en_title,
            ko2en_subtitle=kept.ko2en_subtitle,
            ko2en_summary=kept.ko2en_summary,
        )

        logger.info(
            f"  REBALANCE 병합: [{lo}]({plans[lo].duration_sec:.0f}s) + "
            f"[{hi}]({plans[hi].duration_sec:.0f}s) → "
            f"{merged.duration_sec:.0f}s  타겟={short_idx}(short)"
        )

        plans[lo:hi+1] = [merged]
        return True

    async def _rebalance_try_split_long_async(
        self,
        plans: List[SegmentPlan],
        words: List[WordSegment],
        signal,
        avg: float,
        duration_sec: float,
    ) -> bool:
        """가장 긴 구간 1개를 임베딩 경계 기준으로 분할 + LABEL 재호출. 성공 시 True."""
        threshold = avg * _REBALANCE_MAX_RATIO

        long_idx = -1
        long_dur = 0.0
        for i, p in enumerate(plans):
            if (p.duration_sec > threshold
                and p.duration_sec > _REBALANCE_MIN_ABS_SEC
                and p.duration_sec > long_dur):
                long_idx = i
                long_dur = p.duration_sec

        if long_idx == -1:
            return False

        target = plans[long_idx]
        new_b = self._find_best_boundary_within(
            signal, target.start_sec, target.end_sec, [],
            min_gap=_REBALANCE_MIN_GAP_SEC,
        )
        if new_b is None:
            logger.warning(
                f"  REBALANCE 분할 실패: [{long_idx}] 범위 내 경계 미검출"
            )
            return False

        logger.info(
            f"  REBALANCE 분할: [{long_idx}]({long_dur:.0f}s) → "
            f"경계 {_sec_to_hhmmss(new_b)} 추가"
        )

        # 두 구간만 LABEL 재호출
        new_segs = [(target.start_sec, new_b), (new_b, target.end_sec)]
        label_results = await self._label_async(new_segs, words, duration_sec)

        new_plans = []
        for i, ((s, e), parsed) in enumerate(zip(new_segs, label_results)):
            np_plan = SegmentPlan(index=long_idx + i, start_sec=s, end_sec=e)
            if parsed:
                np_plan.title          = str(parsed.get("title",    "")).strip()[:50]
                np_plan.subtitle       = _to_str_list(parsed.get("subtitle",       []))
                np_plan.summary        = str(parsed.get("summary",   "")).strip()[:300]
                np_plan.ko2en_title    = str(parsed.get("ko2en_title",   "")).strip()[:100]
                np_plan.ko2en_subtitle = _to_str_list(parsed.get("ko2en_subtitle", []))
                np_plan.ko2en_summary  = str(parsed.get("ko2en_summary", "")).strip()[:500]
            if not np_plan.title or _is_placeholder_title(np_plan.title):
                section_text = extract_text_range(words, s, e)
                np_plan.title = _generate_fallback_title(section_text, long_idx + i + 1)
                np_plan.error = "REBALANCE 분할 후 LABEL 실패 → fallback"
            new_plans.append(np_plan)
            logger.info(
                f"    분할[{i}] {_sec_to_hhmmss(s)}~{_sec_to_hhmmss(e)} "
                f"({int(e-s)}s) {np_plan.title!r}"
            )

        plans[long_idx:long_idx+1] = new_plans
        return True

    async def _rebalance_try_split_for_target(
        self,
        plans: List[SegmentPlan],
        words: List[WordSegment],
        signal,
        duration_sec: float,
    ) -> bool:
        """
        target_count 목표 배분용 분할. _REBALANCE_MIN_ABS_SEC 제한 없이
        가장 긴 구간을 분할. _REBALANCE_MIN_GAP_SEC는 유지.
        """
        long_idx = max(range(len(plans)), key=lambda i: plans[i].duration_sec)
        target = plans[long_idx]

        if target.duration_sec < settings.chunk_max_sec * 2:
            return False  # 분할 불가 (구간이 STT 청크의 2배 미만)

        min_gap = float(settings.chunk_max_sec)  # target 모드: STT 청크 길이까지 허용
        new_b = self._find_best_boundary_within(
            signal, target.start_sec, target.end_sec, [],
            min_gap=min_gap,
        )
        if new_b is None:
            return False

        logger.info(
            f"  REBALANCE target 분할: [{long_idx}]({target.duration_sec:.0f}s) → "
            f"경계 {_sec_to_hhmmss(new_b)}"
        )

        new_segs = [(target.start_sec, new_b), (new_b, target.end_sec)]
        label_results = await self._label_async(new_segs, words, duration_sec)

        new_plans = []
        for i, ((s, e), parsed) in enumerate(zip(new_segs, label_results)):
            np_plan = SegmentPlan(index=long_idx + i, start_sec=s, end_sec=e)
            if parsed:
                np_plan.title          = str(parsed.get("title",    "")).strip()[:50]
                np_plan.subtitle       = _to_str_list(parsed.get("subtitle",       []))
                np_plan.summary        = str(parsed.get("summary",   "")).strip()[:300]
                np_plan.ko2en_title    = str(parsed.get("ko2en_title",   "")).strip()[:100]
                np_plan.ko2en_subtitle = _to_str_list(parsed.get("ko2en_subtitle", []))
                np_plan.ko2en_summary  = str(parsed.get("ko2en_summary", "")).strip()[:500]
            if not np_plan.title or _is_placeholder_title(np_plan.title):
                section_text = extract_text_range(words, s, e)
                np_plan.title = _generate_fallback_title(section_text, long_idx + i + 1)
            new_plans.append(np_plan)

        plans[long_idx:long_idx+1] = new_plans
        return True


# ---------------------------------------------------------------------------
# Async 래퍼
# ---------------------------------------------------------------------------

def _run_async(coro):
    """asyncio.run() 래퍼. 이벤트 루프 실행 중이면 별도 스레드로 처리."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result()
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 텍스트 압축 (30초 타임코드 통합)
# ---------------------------------------------------------------------------

def _compress_text(
    words: List[WordSegment],
    start_sec: float,
    end_sec: float,
    step_sec: float = _COMPRESS_STEP_SEC,
) -> str:
    if not words:
        return ""
    lines: List[str] = []
    t = start_sec
    while t < end_sec:
        seg_end = min(t + step_sec, end_sec)
        text    = extract_text_range(words, t, seg_end).strip()
        if text:
            lines.append(f"[{_sec_to_hhmmss(t)}] {text}")
        t = seg_end
    return "\n".join(lines)


def _top_candidates(signal, start_sec, end_sec, n) -> List[Tuple[float, float]]:
    if signal is None or signal.is_empty:
        return []
    scores    = np.array(signal.boundary_score(), dtype=np.float64)
    positions = signal.positions
    in_range  = [(pos, scores[i]) for i, pos in enumerate(positions)
                 if start_sec <= pos <= end_sec]
    if not in_range:
        return []
    in_range.sort(key=lambda x: x[1], reverse=True)
    top = in_range[:n]
    top.sort(key=lambda x: x[0])
    return [(round(pos, 1), round(score, 3)) for pos, score in top]


# ---------------------------------------------------------------------------
# 유틸
# ---------------------------------------------------------------------------

def _extract_json(text: str) -> Optional[dict]:
    import json
    text = re.sub(r"```(?:json)?\s*", "", text).replace("```", "").strip()
    s = text.find("{"); e = text.rfind("}") + 1
    if s == -1 or e == 0:
        return None
    try:
        return json.loads(text[s:e])
    except json.JSONDecodeError:
        return None


def _to_str_list(value) -> List[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str) and value.strip():
        return [v.strip() for v in value.split(",") if v.strip()]
    return []


def _extract_segment_srt(srt_text: str, start_sec: float, end_sec: float) -> str:
    if not srt_text:
        return ""
    from stt.srt_parser import srt_time_to_sec
    _RE = re.compile(
        r"\d+\s*\n(\d{2}:\d{2}:\d{2}[,\.]\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2}[,\.]\d{3})\s*\n([\s\S]*?)(?=\n\s*\n|\Z)",
        re.MULTILINE,
    )
    out, idx = [], 1
    for m in _RE.finditer(srt_text):
        ts_s, ts_e, txt = m.group(1), m.group(2), m.group(3).strip()
        if not txt:
            continue
        try:
            bs, be = srt_time_to_sec(ts_s), srt_time_to_sec(ts_e)
        except Exception:
            continue
        if bs < end_sec and be > start_sec:
            out.append(f"{idx}\n{ts_s} --> {ts_e}\n{txt}\n")
            idx += 1
    return "\n".join(out)


def _sec_to_hhmmss(sec: float) -> str:
    sec = max(0.0, sec)
    t   = int(sec)
    return f"{t//3600:02d}:{(t%3600)//60:02d}:{t%60:02d}"


def _is_placeholder_title(title: str) -> bool:
    """"구간 1", "구간 12", "구간 ", "전체" 등 fallback placeholder 감지 (O2)."""
    if not title:
        return True
    t = title.strip()
    # "구간 N" (N은 숫자) 패턴
    if re.match(r"^구간\s*\d*$", t):
        return True
    return False


def _generate_fallback_title(section_text: str, index: int) -> str:
    """
    LABEL GPT가 3회 시도 모두 실패했을 때 구간 텍스트에서 제목 생성 (O2).

    전략:
    1. 텍스트가 비었으면 "구간 N" (최후 fallback)
    2. 첫 문장을 20자 이하로 자르고 "..." 추가
    """
    if not section_text or not section_text.strip():
        return f"구간 {index}"

    # 첫 문장 추출 (마침표/물음표/느낌표 기준 분리)
    sentences = re.split(r"[.!?\n]", section_text.strip())
    first = next((s.strip() for s in sentences if s.strip()), "")

    if not first:
        return f"구간 {index}"

    # 20자 이내 자르고 "..." 추가
    if len(first) > 20:
        return first[:20].rstrip() + "..."
    return first


def _sec_to_srt_ts(sec: float) -> str:
    """timeline_start/end: HH:MM:SS (ms 없음)."""
    sec = max(0.0, sec)
    t   = int(round(sec))
    h = t // 3600; m = (t % 3600) // 60; s = t % 60
    return f"{h:02d}:{m:02d}:{s:02d}"
