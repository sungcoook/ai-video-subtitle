"""
llm/summarizer.py
=================
전체 요약 + 태그 (GPT 1회)

전사 텍스트가 청크 상한(70,000자) 이하 → 압축 전사 텍스트 직접 전달
초과 → 구간별 제목+요약 목차(캐스케이드)만 전달
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import List, Optional

from llm.prompts import (
    SUMMARY_SYSTEM,
    SUMMARY_WITH_TEXT_USER_TEMPLATE,
    SUMMARY_CASCADE_USER_TEMPLATE,
)
from llm.vllm_client import LLMMessage, VllmClient
from segmentation.segment_planner import _CHUNK_TEXT_LIMIT_T1 as _CHUNK_TEXT_LIMIT, _sec_to_hhmmss
from utils.logger import get_logger

logger = get_logger(__name__)

_SUMMARY_MAX_TOKENS = 4_000


@dataclass
class SummaryResult:
    summary:        str = ""
    ko2en_summary:  str = ""
    tag_text:       str = ""
    ko2en_tag_text: str = ""


class Summarizer:

    def __init__(self, client: Optional[VllmClient] = None):
        self.client = client or VllmClient()

    def summarize(self, plans: list, full_text: str, duration_sec: float = 0.0) -> SummaryResult:
        """
        구간 계획 목록 + 전사 텍스트 → 요약 + 태그 (GPT 1회)

        전사 텍스트 길이에 따라 입력 방식 자동 선택:
        - 70,000자 이하 → 압축 전사 텍스트 직접 전달 (품질 최상)
        - 초과          → 구간별 제목+요약 캐스케이드 (토큰 절약)
        """
        toc_lines = []
        cascade_lines = []

        for i, p in enumerate(plans, 1):
            title   = getattr(p, "title",     "") or f"구간 {i}"
            summary = getattr(p, "summary",   "") or ""
            start   = getattr(p, "start_sec", 0)
            end     = getattr(p, "end_sec",   0)
            time_range = f"{_sec_to_hhmmss(start)} ~ {_sec_to_hhmmss(end)}"

            toc_lines.append(f"{i}. [{time_range}] {title}")
            cascade_lines.append(
                f"{i}. [{time_range}] {title}\n   {summary}" if summary
                else f"{i}. [{time_range}] {title}"
            )

        toc     = "\n".join(toc_lines)
        cascade = "\n".join(cascade_lines)

        use_cascade = len(full_text) > _CHUNK_TEXT_LIMIT
        logger.info(
            f"전체 요약: plans={len(plans)}, text={len(full_text):,}자, "
            f"mode={'cascade' if use_cascade else 'direct'}"
        )

        if use_cascade:
            user_content = SUMMARY_CASCADE_USER_TEMPLATE.format(
                cascade=cascade,
                duration_hhmmss=_sec_to_hhmmss(duration_sec),
            )
        else:
            user_content = SUMMARY_WITH_TEXT_USER_TEMPLATE.format(
                toc=toc,
                full_text=full_text if full_text else "(텍스트 없음)",
            )

        messages = [
            LLMMessage(role="system", content=SUMMARY_SYSTEM),
            LLMMessage(role="user",   content=user_content),
        ]

        # 요약 응답은 max_tokens 오버라이드
        original = self.client.max_tokens
        self.client.max_tokens = _SUMMARY_MAX_TOKENS
        try:
            resp = self.client.chat(messages)
        finally:
            self.client.max_tokens = original

        if not resp.is_ok:
            logger.error(f"요약 실패: {resp.error}")
            return SummaryResult()

        parsed = _extract_json(resp.content.strip())
        if not parsed:
            logger.warning("요약 JSON 파싱 실패")
            return SummaryResult()

        result = SummaryResult(
            summary=str(parsed.get("summary", "")).strip(),
            ko2en_summary=str(parsed.get("ko2en_summary", "")).strip(),
            tag_text=str(parsed.get("tags", "")).strip(),
            ko2en_tag_text=str(parsed.get("ko2en_tags", "")).strip(),
        )
        logger.info(f"완료: summary={len(result.summary)}자 tags={result.tag_text[:60]!r}")
        return result


def _extract_json(text: str) -> Optional[dict]:
    text = re.sub(r"```(?:json)?\s*", "", text).replace("```", "").strip()
    s = text.find("{"); e = text.rfind("}") + 1
    if s == -1 or e == 0:
        return None
    try:
        return json.loads(text[s:e])
    except json.JSONDecodeError:
        return None
