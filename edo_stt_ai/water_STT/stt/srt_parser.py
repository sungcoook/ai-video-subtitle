"""
stt/srt_parser.py
=================
SRT 텍스트를 파싱해 WordSegment / TranscribeResult로 변환하는 유틸.

서버 whisper는 단어 단위 타임스탬프를 제공하지 않고 세그먼트 단위 SRT를 반환한다.
이 모듈은 SRT 세그먼트를 WordSegment로 변환할 때
'세그먼트 전체를 하나의 WordSegment'로 취급하는 전략을 사용한다.
(srt_merger.py의 타임스탬프 기반 병합은 세그먼트 단위로도 정상 동작)

주요 export:
    srt_time_to_sec(ts_str)          - "HH:MM:SS,mmm" → float(초)
    parse_srt(srt_text, offset_sec)  - SRT 전체 텍스트 → List[WordSegment]
    result_from_srt(chunk, srt_text) - TranscribeResult 생성 (server_whisper 전용)
"""

from __future__ import annotations

import re
from typing import List, Optional

from stt.whisper_types import TranscribeResult, WordSegment
from stt.audio_utils import AudioChunk
from utils.logger import get_logger

logger = get_logger(__name__)

# SRT 블록 패턴:
#   (순번)\n
#   HH:MM:SS,mmm --> HH:MM:SS,mmm\n
#   텍스트 (여러 줄 가능)\n
_SRT_BLOCK_RE = re.compile(
    r"\d+\s*\n"                                     # 순번
    r"(\d{2}:\d{2}:\d{2}[,\.]\d{3})"               # 시작 타임스탬프
    r"\s*-->\s*"
    r"(\d{2}:\d{2}:\d{2}[,\.]\d{3})"               # 종료 타임스탬프
    r"\s*\n"
    r"([\s\S]*?)(?=\n\s*\n|\Z)",                    # 텍스트 (빈 줄까지)
    re.MULTILINE,
)


def srt_time_to_sec(ts_str: str) -> float:
    """
    SRT 타임스탬프 문자열을 초(float)로 변환한다.

    지원 포맷:
        "HH:MM:SS,mmm"  (SRT 표준)
        "HH:MM:SS.mmm"  (일부 서버가 점(.)으로 반환)

    Args:
        ts_str: 타임스탬프 문자열

    Returns:
        초 단위 float
    """
    ts_str = ts_str.strip().replace(",", ".").replace("،", ".")
    parts = ts_str.split(":")
    if len(parts) != 3:
        raise ValueError(f"잘못된 SRT 타임스탬프: {ts_str!r}")

    h = int(parts[0])
    m = int(parts[1])
    s_ms = parts[2].split(".")
    s = int(s_ms[0])
    ms = int(s_ms[1]) if len(s_ms) > 1 else 0

    return h * 3600 + m * 60 + s + ms / 1000.0


def parse_srt(srt_text: str, offset_sec: float = 0.0) -> List[WordSegment]:
    """
    SRT 전체 텍스트를 파싱해 WordSegment 목록으로 반환한다.

    서버가 반환한 SRT의 각 세그먼트를 WordSegment 1개로 변환한다.
    (세그먼트 텍스트 전체 = word, 시작/종료 타임스탬프에 offset_sec 가산)

    Args:
        srt_text:   SRT 포맷 문자열
        offset_sec: 청크 시작 오프셋(초). 절대 타임스탬프로 변환할 때 사용.

    Returns:
        List[WordSegment] - 시간순 정렬
    """
    if not srt_text or not srt_text.strip():
        return []

    words: List[WordSegment] = []

    for match in _SRT_BLOCK_RE.finditer(srt_text):
        ts_start_str, ts_end_str, text_raw = match.groups()
        text = text_raw.strip()
        if not text:
            continue

        try:
            start = srt_time_to_sec(ts_start_str) + offset_sec
            end = srt_time_to_sec(ts_end_str) + offset_sec
        except ValueError as e:
            logger.warning(f"SRT 타임스탬프 파싱 실패: {e} → 스킵")
            continue

        # 줄바꿈 정리 (멀티라인 자막 → 공백으로 합치기)
        text_clean = " ".join(text.splitlines()).strip()

        words.append(WordSegment(
            word=text_clean,
            start=round(start, 3),
            end=round(end, 3),
        ))

    logger.debug(f"SRT 파싱: {len(words)}개 세그먼트 (offset={offset_sec:.1f}s)")
    return words


def result_from_srt(
    chunk: AudioChunk,
    srt_text: str,
    language: Optional[str] = None,
) -> TranscribeResult:
    """
    SRT 텍스트로부터 TranscribeResult를 생성한다.
    server_whisper._call_server() 결과를 바로 변환할 때 사용.

    Args:
        chunk:      원본 AudioChunk (index, start_sec, end_sec 참조)
        srt_text:   서버가 반환한 SRT 문자열
        language:   언어 코드 (서버가 제공하면 전달, 없으면 None)

    Returns:
        TranscribeResult
    """
    words = parse_srt(srt_text, offset_sec=chunk.start_sec)
    full_text = " ".join(w.word for w in words).strip()

    return TranscribeResult(
        chunk_index=chunk.index,
        start_sec=chunk.start_sec,
        end_sec=chunk.end_sec,
        words=words,
        text=full_text,
        language=language,
    )
