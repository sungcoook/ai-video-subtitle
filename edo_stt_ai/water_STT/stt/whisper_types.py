"""
stt/whisper_types.py
====================
STT 결과를 표현하는 공유 데이터 타입.
local_whisper, server_whisper, srt_merger 모두 이 타입을 공유한다.

주요 export:
    WordSegment      - 단어 하나의 타임스탬프 정보
    TranscribeResult - 청크 하나의 전사 결과 (WordSegment 리스트 포함)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class WordSegment:
    """
    단어 단위 타임스탬프.
    faster-whisper word_timestamps=True 결과와 1:1 대응.

    Attributes:
        word:  단어 문자열 (앞뒤 공백 포함될 수 있음)
        start: 원본 오디오 기준 시작 시각 (초, 절대값)
        end:   원본 오디오 기준 종료 시각 (초, 절대값)
    """
    word: str
    start: float
    end: float

    def to_dict(self) -> dict:
        return {"word": self.word, "start": self.start, "end": self.end}

    @classmethod
    def from_dict(cls, d: dict) -> "WordSegment":
        return cls(word=d["word"], start=d["start"], end=d["end"])


@dataclass
class TranscribeResult:
    """
    청크 하나의 전사 결과.

    Attributes:
        chunk_index: AudioChunk.index와 일치
        start_sec:   청크의 원본 오디오 기준 시작 시각 (초)
        end_sec:     청크의 원본 오디오 기준 종료 시각 (초)
        words:       단어별 타임스탬프 목록 (절대 시각)
        text:        전체 텍스트 (words를 이어붙인 것)
        language:    감지된 언어 코드 (예: "ko", "en")
        error:       오류 발생 시 메시지, 정상이면 None
    """
    chunk_index: int
    start_sec: float
    end_sec: float
    words: List[WordSegment] = field(default_factory=list)
    text: str = ""
    language: Optional[str] = None
    error: Optional[str] = None

    @property
    def is_ok(self) -> bool:
        return self.error is None

    def to_dict(self) -> dict:
        return {
            "chunk_index": self.chunk_index,
            "start_sec": self.start_sec,
            "end_sec": self.end_sec,
            "words": [w.to_dict() for w in self.words],
            "text": self.text,
            "language": self.language,
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "TranscribeResult":
        return cls(
            chunk_index=d["chunk_index"],
            start_sec=d["start_sec"],
            end_sec=d["end_sec"],
            words=[WordSegment.from_dict(w) for w in d.get("words", [])],
            text=d.get("text", ""),
            language=d.get("language"),
            error=d.get("error"),
        )
