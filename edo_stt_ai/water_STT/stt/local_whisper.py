"""
stt/local_whisper.py
====================
faster-whisper 로컬 직접 실행 모듈.

캐시 전략:
  - {chunk}.json : 전사 결과 (words, text 등)
  - {chunk}.srt  : 해당 청크 SRT 텍스트 (별도 저장, 참고용)
  - .json만 있으면 캐시 재사용 → [캐시] 로그 표기
    (.srt는 words에서 항상 재생성하므로 캐시 조건에서 제외)
"""

from __future__ import annotations

import json
import sys as _sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import List, Optional, Tuple

from config.settings import settings
from stt.audio_utils import AudioChunk
from stt.whisper_types import TranscribeResult, WordSegment
from utils.logger import get_logger

logger = get_logger(__name__)

_model_lock     = threading.Lock()
_model_instance = None


def _resolve_device(requested: str) -> str:
    """auto → cuda/cpu 결정. 플랫폼 무관 torch 우선 확인."""
    if requested != "auto":
        return requested
    # torch로 통일 감지 (Windows/Linux 공통)
    try:
        import torch
        return "cuda" if torch.cuda.is_available() else "cpu"
    except ImportError:
        pass
    # torch 없을 때 Windows 전용 DLL fallback
    if _sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.cdll.LoadLibrary("nvcuda.dll")
            return "cuda"
        except OSError:
            pass
    return "cpu"


def _resolve_compute_type(device: str, requested: str) -> str:
    if device == "cpu" and requested == "float16":
        logger.info("CPU 장치에서 float16 -> int8 자동 변환")
        return "int8"
    return requested


def _get_model(model_path: str, device: str, compute_type: str):
    global _model_instance
    if _model_instance is not None:
        return _model_instance
    with _model_lock:
        if _model_instance is None:
            from faster_whisper import WhisperModel
            actual_device       = _resolve_device(device)
            actual_compute_type = _resolve_compute_type(actual_device, compute_type)
            logger.info(
                f"WhisperModel 로드: {model_path}  "
                f"device={actual_device}({device})  compute={actual_compute_type}({compute_type})"
            )
            _model_instance = WhisperModel(model_path, device=actual_device, compute_type=actual_compute_type)
            logger.info("WhisperModel 로드 완료")
    return _model_instance


def _join_words_srt(words: List[WordSegment]) -> str:
    """
    WordSegment 목록 텍스트 이어붙이기.
    한국어(공백 없음)는 단어 사이 공백 삽입, 영어(앞 공백 포함)는 그대로 붙임.
    """
    if not words:
        return ""
    result = words[0].word
    for w in words[1:]:
        if w.word.startswith(" ") or result.endswith(" "):
            result += w.word
        else:
            result += " " + w.word
    return result.strip()


def _words_to_srt(words: List[WordSegment]) -> str:
    if not words:
        return ""

    def _ts(sec: float) -> str:
        h = int(sec) // 3600
        m = (int(sec) % 3600) // 60
        s = int(sec) % 60
        ms = int((sec - int(sec)) * 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    lines = []
    idx = 1
    buf_words: List[WordSegment] = []
    for w in words:
        buf_words.append(w)
        text = _join_words_srt(buf_words)
        span = buf_words[-1].end - buf_words[0].start
        if len(text) >= 30 or span >= 5.0 or w is words[-1]:
            if text:
                lines.append(str(idx))
                lines.append(f"{_ts(buf_words[0].start)} --> {_ts(buf_words[-1].end)}")
                lines.append(text)
                lines.append("")
                idx += 1
            buf_words = []
    return "\n".join(lines)


class LocalWhisper:

    def __init__(
        self,
        model_path:   Optional[str] = None,
        device:       Optional[str] = None,
        compute_type: Optional[str] = None,
        beam_size:    Optional[int] = None,
        language:     Optional[str] = None,
    ):
        self.model_path   = model_path   or settings.abs_model_path
        self.device       = device       or settings.whisper_device
        self.compute_type = compute_type or settings.whisper_compute_type
        self.beam_size    = beam_size    if beam_size    is not None else settings.whisper_beam_size
        self.language     = language     if language     is not None else settings.whisper_language

    def transcribe_chunks(
        self,
        chunks:      List[AudioChunk],
        max_workers: Optional[int] = None,
        force:       bool          = False,
    ) -> List[TranscribeResult]:
        max_workers = max_workers or settings.stt_thread
        force = force or settings.force_rerun

        _get_model(self.model_path, self.device, self.compute_type)
        logger.info(f"전사 시작: {len(chunks)}개 청크 / max_workers={max_workers}")

        results: List[TranscribeResult] = [None] * len(chunks)  # type: ignore
        t_all_start = time.time()

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_chunk = {
                executor.submit(self._transcribe_one, chunk, force): chunk
                for chunk in chunks
            }

            done_count = 0
            for future in as_completed(future_to_chunk):
                chunk = future_to_chunk[future]
                idx   = chunk.index
                try:
                    result, chunk_elapsed = future.result()
                except Exception as e:
                    logger.error(f"[청크 {idx}] 전사 실패: {e}")
                    result        = TranscribeResult(
                        chunk_index=idx,
                        start_sec=chunk.start_sec,
                        end_sec=chunk.end_sec,
                        error=str(e),
                    )
                    chunk_elapsed = -1.0

                results[idx] = result
                done_count  += 1
                audio_dur   = chunk.end_sec - chunk.start_sec
                accumulated = time.time() - t_all_start

                if chunk_elapsed == 0.0:
                    tail = f"  [캐시]  누적={accumulated:.1f}s"
                elif chunk_elapsed < 0:
                    tail = f"  [오류]  누적={accumulated:.1f}s"
                else:
                    tail = f"  소요={chunk_elapsed:.1f}s  누적={accumulated:.1f}s"

                logger.info(
                    f"  전사 완료 [{done_count}/{len(chunks)}] "
                    f"chunk={idx}  오디오={audio_dur:.1f}s  words={len(result.words)}{tail}"
                )

        total_elapsed = time.time() - t_all_start
        results = [r for r in results if r is not None]
        results.sort(key=lambda r: r.chunk_index)
        logger.info(f"전사 전체 완료: {len(results)}개  총 소요: {total_elapsed:.1f}s")
        return results

    def _transcribe_one(self, chunk: AudioChunk, force: bool = False) -> Tuple[TranscribeResult, float]:
        """전사 결과와 소요시간(초) 반환. 캐시 히트 시 0.0 반환."""
        json_path = Path(chunk.file_path).with_suffix(".json")
        srt_path  = Path(chunk.file_path).with_suffix(".srt")

        # .json만 있으면 캐시 재사용 (.srt는 words에서 재생성하므로 체크 불필요)
        if not force and json_path.exists():
            try:
                data   = json.loads(json_path.read_text(encoding="utf-8"))
                result = TranscribeResult.from_dict(data)
                logger.debug(f"캐시 재사용: chunk {chunk.index}")
                return result, 0.0
            except Exception as e:
                logger.warning(f"캐시 로드 실패 chunk {chunk.index}: {e} -> 재전사")

        t0      = time.time()
        result  = self._run_transcribe(chunk)
        elapsed = time.time() - t0

        try:
            json_path.write_text(
                json.dumps(result.to_dict(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as e:
            logger.warning(f"JSON 캐시 저장 실패 chunk {chunk.index}: {e}")

        try:
            srt_text = _words_to_srt(result.words)
            if srt_text:
                srt_path.write_text(srt_text, encoding="utf-8")
        except Exception as e:
            logger.warning(f"SRT 캐시 저장 실패 chunk {chunk.index}: {e}")

        return result, elapsed

    def _run_transcribe(self, chunk: AudioChunk) -> TranscribeResult:
        model  = _get_model(self.model_path, self.device, self.compute_type)
        offset = chunk.start_sec

        try:
            segments, info = model.transcribe(
                chunk.file_path,
                language=self.language,
                beam_size=self.beam_size,
                word_timestamps=True,
                vad_filter=True,
                vad_parameters={
                    "min_silence_duration_ms": settings.vad_min_silence_ms,
                    "speech_pad_ms":           settings.vad_speech_pad_ms,
                },
            )

            words:      List[WordSegment] = []
            text_parts: List[str]         = []

            for segment in segments:
                if segment.words:
                    for w in segment.words:
                        words.append(WordSegment(
                            word=w.word,
                            start=round(w.start + offset, 3),
                            end=round(w.end   + offset, 3),
                        ))
                        text_parts.append(w.word)
                else:
                    text_parts.append(segment.text)

            return TranscribeResult(
                chunk_index=chunk.index,
                start_sec=chunk.start_sec,
                end_sec=chunk.end_sec,
                words=words,
                text="".join(text_parts).strip(),
                language=info.language,
            )

        except Exception as e:
            logger.error(f"[chunk {chunk.index}] transcribe 실패: {e}")
            return TranscribeResult(
                chunk_index=chunk.index,
                start_sec=chunk.start_sec,
                end_sec=chunk.end_sec,
                error=str(e),
            )
