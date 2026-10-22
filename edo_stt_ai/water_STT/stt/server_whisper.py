"""
stt/server_whisper.py
=====================
faster-whisper HTTP 서버 호출 모듈.
"""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import List, Optional

import httpx

from config.settings import settings
from stt.audio_utils import AudioChunk
from stt.srt_parser import result_from_srt
from stt.whisper_types import TranscribeResult
from utils.logger import get_logger

logger = get_logger(__name__)

_TRANSCRIBE_ENDPOINT = "/transcribe"

# 재시도 1회 (총 2번 시도), 간격 1초
# HTTP 500(서버 오류)는 재시도 없이 즉시 실패
_MAX_RETRY     = 1
_RETRY_INTERVAL = 1.0
_REQUEST_TIMEOUT = 120


class ServerTranscribeError(RuntimeError):
    """서버 전사 실패 — 호출자가 fallback 여부를 판단하기 위한 전용 예외."""
    pass


class ServerWhisper:

    def __init__(self, server_url: Optional[str] = None):
        base = server_url or settings.whisper_server_url
        self.server_url = base.rstrip("/")
        self._endpoint  = self.server_url + _TRANSCRIBE_ENDPOINT
        logger.info(f"ServerWhisper 초기화: {self._endpoint}")

    # ------------------------------------------------------------------
    # 공개 인터페이스
    # ------------------------------------------------------------------

    def transcribe_chunks(
        self,
        chunks: List[AudioChunk],
        max_workers: Optional[int] = None,
        force: bool = False,
    ) -> List[TranscribeResult]:
        max_workers = max_workers or settings.stt_thread
        force = force or settings.force_rerun

        logger.info(
            f"서버 전사 시작: {len(chunks)}개 청크 / "
            f"max_workers={max_workers} / url={self._endpoint}"
        )

        results: List[Optional[TranscribeResult]] = [None] * len(chunks)
        failed_count = 0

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
                    result = future.result()
                except Exception as e:
                    logger.error(f"[청크 {idx}] 서버 전사 실패: {e}")
                    result = TranscribeResult(
                        chunk_index=idx,
                        start_sec=chunk.start_sec,
                        end_sec=chunk.end_sec,
                        error=str(e),
                    )
                    failed_count += 1
                results[idx] = result
                done_count += 1
                logger.info(
                    f"  서버 전사 [{done_count}/{len(chunks)}] "
                    f"chunk={idx}  words={len(result.words)}"
                    + (f"  [실패]" if result.error else "")
                )

        # 전체 청크가 모두 실패했으면 예외 raise → auto 모드 fallback 트리거
        if failed_count == len(chunks):
            raise ServerTranscribeError(
                f"서버 전사 전체 실패 ({failed_count}/{len(chunks)}개) — fallback 필요"
            )

        out = [r for r in results if r is not None]
        out.sort(key=lambda r: r.chunk_index)
        logger.info(f"서버 전사 완료: {len(out)}개 (실패: {failed_count}개)")
        return out

    # ------------------------------------------------------------------
    # 내부
    # ------------------------------------------------------------------

    def _transcribe_one(self, chunk: AudioChunk, force: bool = False) -> TranscribeResult:
        cache_path = Path(chunk.file_path).with_suffix(".json")

        if not force and cache_path.exists():
            try:
                data   = json.loads(cache_path.read_text(encoding="utf-8"))
                result = TranscribeResult.from_dict(data)
                logger.debug(f"캐시 재사용: chunk {chunk.index}")
                return result
            except Exception as e:
                logger.warning(f"캐시 로드 실패 chunk {chunk.index}: {e} → 재전사")

        srt_text = self._call_server_with_retry(chunk.file_path)
        result   = result_from_srt(chunk, srt_text)

        try:
            cache_path.write_text(
                json.dumps(result.to_dict(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as e:
            logger.warning(f"캐시 저장 실패 chunk {chunk.index}: {e}")

        return result

    def _call_server_with_retry(self, wav_path: str) -> str:
        last_exc: Optional[Exception] = None
        total    = _MAX_RETRY + 1   # 총 시도 횟수

        for attempt in range(1, total + 1):
            try:
                return self._call_server(wav_path)
            except ServerTranscribeError:
                # HTTP 500 등 서버 오류: 재시도해도 동일하므로 즉시 포기
                raise
            except Exception as e:
                last_exc = e
                if attempt < total:
                    logger.warning(
                        f"서버 호출 실패 (시도 {attempt}/{total}): {e} "
                        f"→ {_RETRY_INTERVAL}초 후 재시도"
                    )
                    time.sleep(_RETRY_INTERVAL)
                else:
                    logger.error(f"서버 호출 최종 실패: {wav_path} → {e}")

        raise ServerTranscribeError(f"서버 전사 실패: {wav_path}") from last_exc

    def _call_server(self, wav_path: str) -> str:
        wav_bytes = Path(wav_path).read_bytes()

        logger.debug(f"서버 POST: {Path(wav_path).name} ({len(wav_bytes)/1024:.1f} KB)")

        with httpx.Client(timeout=_REQUEST_TIMEOUT) as client:
            response = client.post(
                self._endpoint,
                content=wav_bytes,
                headers={"Content-Type": "application/octet-stream", "Accept": "text/plain"},
            )

        if response.status_code != 200:
            # 500은 즉시 포기 (재시도해도 동일한 오류)
            err_msg = (
                f"서버 응답 오류: HTTP {response.status_code} "
                f"body={response.text[:200]!r}"
            )
            raise ServerTranscribeError(err_msg)

        return response.text
