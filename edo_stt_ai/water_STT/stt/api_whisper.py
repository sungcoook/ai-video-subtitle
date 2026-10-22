"""
stt/api_whisper.py
==================
OpenAI Whisper API (whisper-1) 호출 모듈.
LocalWhisper/ServerWhisper와 동일한 인터페이스 제공.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import List, Optional

import httpx

from config.settings import settings
from stt.audio_utils import AudioChunk
from stt.whisper_types import TranscribeResult, WordSegment
from utils.logger import get_logger

logger = get_logger(__name__)

_OPENAI_TRANSCRIBE_URL = "https://api.openai.com/v1/audio/transcriptions"
_MODEL = "whisper-1"
_REQUEST_TIMEOUT = 120


class ApiWhisperError(RuntimeError):
    """OpenAI API 호출 실패 전용 예외."""
    pass


class ApiWhisper:
    """
    OpenAI Whisper API를 통해 청크 전사.
    LocalWhisper와 동일한 transcribe_chunks() 인터페이스.
    """

    def __init__(self, api_key: Optional[str] = None, language: Optional[str] = None):
        self.api_key  = api_key or settings.openai_api_key
        self.language = language or settings.whisper_language
        if not self.api_key:
            raise ApiWhisperError("OpenAI API 키가 설정되지 않았습니다.")
        logger.info(f"ApiWhisper 초기화: model={_MODEL}  language={self.language}")

    def transcribe_chunks(
        self,
        chunks: List[AudioChunk],
        max_workers: Optional[int] = None,
        force: bool = False,
    ) -> List[TranscribeResult]:
        max_workers = max_workers or min(settings.stt_thread, 3)  # API rate limit 고려
        force = force or settings.force_rerun

        logger.info(f"전사 시작 (OpenAI API): {len(chunks)}개 청크 / max_workers={max_workers}")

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
                    logger.error(f"[청크 {idx}] API 전사 실패: {e}")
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
        logger.info(f"전사 전체 완료 (API): {len(results)}개  총 소요: {total_elapsed:.1f}s")
        return results

    def _transcribe_one(self, chunk: AudioChunk, force: bool = False):
        """단일 청크 전사. (result, elapsed) 반환."""
        # 캐시 확인 (local_whisper와 동일한 캐시 공유)
        json_path = Path(chunk.file_path).with_suffix(".json")
        srt_path  = Path(chunk.file_path).with_suffix(".srt")

        if not force and json_path.exists() and srt_path.exists():
            try:
                import json as _json
                data   = _json.loads(json_path.read_text(encoding="utf-8"))
                result = TranscribeResult.from_dict(data)
                logger.debug(f"캐시 재사용: chunk {chunk.index}")
                return result, 0.0
            except Exception as e:
                logger.warning(f"캐시 로드 실패 chunk {chunk.index}: {e} -> 재전사")

        t0     = time.time()
        result = self._call_api(chunk)
        elapsed = time.time() - t0

        # 캐시 저장
        try:
            import json as _json
            json_path.write_text(
                _json.dumps(result.to_dict(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as e:
            logger.warning(f"JSON 캐시 저장 실패 chunk {chunk.index}: {e}")

        return result, elapsed

    def _call_api(self, chunk: AudioChunk) -> TranscribeResult:
        """OpenAI Whisper API 호출."""
        offset = chunk.start_sec
        headers = {"Authorization": f"Bearer {self.api_key}"}

        try:
            with open(chunk.file_path, "rb") as f:
                files = {"file": (Path(chunk.file_path).name, f, "audio/wav")}
                data  = {
                    "model":            _MODEL,
                    "response_format":  "verbose_json",
                    "timestamp_granularities[]": "word",
                }
                if self.language:
                    data["language"] = self.language

                resp = httpx.post(
                    _OPENAI_TRANSCRIBE_URL,
                    headers=headers,
                    data=data,
                    files=files,
                    timeout=_REQUEST_TIMEOUT,
                )

            if resp.status_code != 200:
                raise ApiWhisperError(f"API 오류 {resp.status_code}: {resp.text[:200]}")

            body = resp.json()

            # word-level timestamps 파싱
            words: List[WordSegment] = []
            raw_words = body.get("words") or []
            for w in raw_words:
                words.append(WordSegment(
                    word=w.get("word", ""),
                    start=round(w.get("start", 0.0) + offset, 3),
                    end=round(w.get("end",   0.0) + offset, 3),
                ))

            text = body.get("text", "").strip()

            return TranscribeResult(
                chunk_index=chunk.index,
                start_sec=chunk.start_sec,
                end_sec=chunk.end_sec,
                words=words,
                text=text,
                language=body.get("language", self.language or ""),
            )

        except ApiWhisperError:
            raise
        except Exception as e:
            raise ApiWhisperError(f"chunk {chunk.index} API 호출 실패: {e}") from e
