"""
output/formatter.py
===================
파이프라인 최종 결과를 local_whisperAI 호환 JSON + SRT 파일로 저장.
(수정: 불필요한 datetime import 제거)
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from config.settings import settings
from utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class PipelineResult:
    """파이프라인 전체 실행 결과. local_whisperAI JSON 구조와 1:1 대응."""

    input_path: str = ""
    input_key: str = ""
    input_name: str = ""
    duration_sec: float = 0.0
    whisper_mode: str = "local"

    srt_text: str = ""           # timestamp_script
    full_text: str = ""          # full_script

    srt_correction: str = ""     # timestamp_script_correction
    full_text_correction: str = ""

    ko2en_srt_text: str = ""     # ko2en_timestamp_script
    ko2en_full_text: str = ""    # ko2en_full_script

    tag_text: str = ""
    ko2en_tag_text: str = ""

    summary: str = ""
    ko2en_summary: str = ""

    sections: List = field(default_factory=list)  # List[SectionResult]

    error: Optional[str] = None

    @property
    def is_ok(self) -> bool:
        return self.error is None

    def to_output_json(self) -> dict:
        """local_whisperAI 호환 JSON 구조로 변환."""
        timeline_text = [sec.to_dict() for sec in self.sections]
        contents_text = [sec.to_contents_dict() for sec in self.sections]

        local_entry = {
            "input_key":   self.input_key,
            "input_name":  self.input_name,
            "tag_text":    self.tag_text,
            "timestamp_script":            self.srt_text,
            "timestamp_script_correction": self.srt_correction,
            "full_script":                 self.full_text,
            "full_script_correction":      self.full_text_correction,
            "summary":                     self.summary,
            "learning_goal":               "",
            "learning_contents":           "",
            "ko2en_tag_text":         self.ko2en_tag_text,
            "ko2en_timestamp_script": self.ko2en_srt_text,
            "ko2en_full_script":      self.ko2en_full_text,
            "ko2en_summary":          self.ko2en_summary,
            "timeline_text":  timeline_text,
            "contents_text":  contents_text,
        }

        return {
            "tag_all_text":     self.tag_text,
            "summary_all_text": self.summary,
            "error_message":    self.error or "",
            "local":            [local_entry],
        }


def save_json(result: PipelineResult, output_dir: str, stem: Optional[str] = None) -> str:
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    file_stem = stem or Path(result.input_path).stem
    json_path = out_dir / f"{file_stem}.json"
    json_path.write_text(
        json.dumps(result.to_output_json(), ensure_ascii=False, indent=4),
        encoding="utf-8-sig",
    )
    logger.info(f"JSON 저장: {json_path}")
    return str(json_path)


def save_srt(srt_text: str, output_dir: str, stem: str, suffix: str = "") -> str:
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    srt_path = out_dir / f"{stem}{suffix}.srt"
    srt_path.write_text(srt_text, encoding="utf-8-sig")
    logger.info(f"SRT 저장: {srt_path}")
    return str(srt_path)


def save_all(
    result: PipelineResult,
    output_dir: Optional[str] = None,
    stem: Optional[str] = None,
) -> dict:
    """JSON + SRT + SRT(영문) 저장. {stem}.json / {stem}.srt / {stem}_eng.srt"""
    out_dir   = output_dir or settings.output_dir
    file_stem = stem or Path(result.input_path).stem

    json_path    = save_json(result, out_dir, file_stem)
    srt_path     = save_srt(result.srt_text,       out_dir, file_stem)
    srt_eng_path = save_srt(result.ko2en_srt_text, out_dir, file_stem, suffix="_eng")

    logger.info(f"출력 완료: JSON={json_path} / SRT={srt_path} / SRT(영문)={srt_eng_path}")
    return {"json": json_path, "srt": srt_path, "srt_eng": srt_eng_path}
