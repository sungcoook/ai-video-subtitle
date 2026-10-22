"""
llm/section_analyzer.py
========================
SectionResult 데이터클래스만 정의.
(SectionAnalyzer는 segment_planner로 대체됨)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class SectionResult:
    segment_index: int
    start_sec: float
    end_sec: float

    title: str = ""
    subtitle: List[str] = field(default_factory=list)
    summary: str = ""
    script: str = ""

    ko2en_title: str = ""
    ko2en_subtitle: List[str] = field(default_factory=list)
    ko2en_summary: str = ""
    ko2en_script: str = ""

    error: Optional[str] = None

    @property
    def is_ok(self) -> bool:
        return self.error is None and bool(self.title)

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

    def to_contents_dict(self) -> dict:
        return {
            "main_title": self.title,
            "subtitle":   self.subtitle,
        }


def _sec_to_srt_ts(sec: float) -> str:
    """
    timeline_start/end 시각 포맷: HH:MM:SS (초 단위까지만).
    SRT 자막 본문(timestamp_script)은 표준 SRT 포맷이므로 ms를 유지하지만,
    구간 timeline의 시각은 화면 표시용으로 ms를 제거하고 초 단위까지만 출력한다.
    """
    sec = max(0.0, sec)
    t = int(round(sec))
    h = t // 3600
    m = (t % 3600) // 60
    s = t % 60
    return f"{h:02d}:{m:02d}:{s:02d}"
