"""
stt_server/transcriber.py
=========================
WAV 바이너리 → SRT 텍스트 변환 핵심 로직.

server.py의 /transcribe 엔드포인트에서 호출된다.
WAV bytes를 임시 파일에 저장 → faster-whisper 전사 → SRT 포맷 문자열 반환.

SRT 포맷:
    1
    00:00:01,200 --> 00:00:04,800
    안녕하세요.

    2
    ...

주요 export:
    transcribe_bytes(wav_bytes, model, config) → str

의존:
    faster-whisper (WhisperModel은 model_loader에서 주입)
    stt_server.model_loader - ModelConfig
"""

from __future__ import annotations

import os
import tempfile
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from faster_whisper import WhisperModel
    from stt_server.model_loader import ModelConfig


def transcribe_bytes(
    wav_bytes: bytes,
    model: "WhisperModel",
    config: "ModelConfig",
) -> str:
    """
    WAV 바이너리를 전사해 SRT 텍스트로 반환한다.

    Args:
        wav_bytes: 16kHz mono 16bit WAV 바이너리 (VadSplitter가 생성한 포맷)
        model:     로드된 WhisperModel 인스턴스
        config:    ModelConfig (language, beam_size, vad_filter, word_timestamps)

    Returns:
        SRT 포맷 문자열. 전사 결과가 없으면 빈 문자열.

    Raises:
        RuntimeError: 전사 중 예외 발생 시
    """
    # 임시 WAV 파일 저장 (faster-whisper는 파일 경로를 받음)
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            suffix=".wav",
            delete=False,
        ) as tmp:
            tmp.write(wav_bytes)
            tmp_path = tmp.name

        # 전사 실행
        segments, info = model.transcribe(
            tmp_path,
            language=config.language,
            beam_size=config.beam_size,
            word_timestamps=config.word_timestamps,
            vad_filter=config.vad_filter,
        )

        # segments는 제너레이터 → 소비하면서 SRT 생성
        srt_text = _build_srt(segments)
        return srt_text

    except Exception as e:
        raise RuntimeError(f"전사 실패: {e}") from e

    finally:
        # 임시 파일 반드시 삭제
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _build_srt(segments) -> str:
    """
    faster-whisper segments 제너레이터를 SRT 포맷 문자열로 변환한다.

    각 세그먼트를 하나의 SRT 블록으로 변환.
    텍스트가 없는 세그먼트는 스킵.

    Args:
        segments: model.transcribe() 반환값 (제너레이터)

    Returns:
        SRT 포맷 문자열. 결과 없으면 빈 문자열.
    """
    lines = []
    idx = 1

    for seg in segments:
        text = seg.text.strip()
        if not text:
            continue

        start = _sec_to_srt_time(seg.start)
        end = _sec_to_srt_time(seg.end)

        lines.append(str(idx))
        lines.append(f"{start} --> {end}")
        lines.append(text)
        lines.append("")  # SRT 블록 구분 빈 줄
        idx += 1

    return "\n".join(lines)


def _sec_to_srt_time(sec: float) -> str:
    """
    초(float)를 SRT 타임스탬프 문자열로 변환한다.

    Args:
        sec: 초 단위 (음수면 0으로 클램프)

    Returns:
        "HH:MM:SS,mmm"
    """
    sec = max(0.0, sec)
    total_ms = int(round(sec * 1000))
    ms = total_ms % 1000
    total_s = total_ms // 1000
    s = total_s % 60
    total_m = total_s // 60
    m = total_m % 60
    h = total_m // 60
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
