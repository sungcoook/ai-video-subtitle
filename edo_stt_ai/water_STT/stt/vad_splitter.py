"""
stt/vad_splitter.py
===================
VAD(Voice Activity Detection) 기반 오디오 청크 분할기.

캐시 유효성 검사:
  manifest.json에 분할에 사용된 VAD 파라미터를 기록한다.
  재실행 시 파라미터가 달라지면 캐시를 무효화하고 재분할한다.
  동일 파라미터라면 동일 음원에서 동일 청크가 생성되므로 캐시를 그대로 사용한다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import List, Optional

from stt.audio_utils import (
    AudioChunk,
    export_chunk,
    find_nearest_silence,
    get_silence_ranges,
    load_audio,
)
from config.settings import settings
from utils.logger import get_logger

logger = get_logger(__name__)

_SNAP_WINDOW_MS = 10_000  # 10초


class VadSplitter:

    def __init__(
        self,
        chunk_max_sec:      Optional[int] = None,
        vad_min_silence_ms: Optional[int] = None,
        vad_speech_pad_ms:  Optional[int] = None,
    ):
        self.chunk_max_sec      = chunk_max_sec      or settings.chunk_max_sec
        self.vad_min_silence_ms = vad_min_silence_ms or settings.vad_min_silence_ms
        self.vad_speech_pad_ms  = vad_speech_pad_ms  or settings.vad_speech_pad_ms

    def _params(self) -> dict:
        """현재 분할 파라미터를 dict로 반환 (유효성 검사용)."""
        return {
            "chunk_max_sec":      self.chunk_max_sec,
            "vad_min_silence_ms": self.vad_min_silence_ms,
            "vad_speech_pad_ms":  self.vad_speech_pad_ms,
        }

    def split(
        self,
        input_path: str,
        cache_dir:  Optional[str] = None,
        force:      bool          = False,
    ) -> List[AudioChunk]:
        cache_dir = cache_dir or settings.cache_dir
        force     = force     or settings.force_rerun

        stem          = Path(input_path).stem
        chunk_dir     = Path(cache_dir) / "chunks" / stem
        manifest_path = chunk_dir / "manifest.json"

        # ── 캐시 유효성 검사 후 재사용 ───────────────────────────────
        if not force and manifest_path.exists():
            chunks = self._load_manifest(manifest_path, self._params())
            if chunks:
                logger.info(f"청크 캐시 재사용: {len(chunks)}개 ({manifest_path})")
                return chunks
            logger.warning("manifest 유효하지 않음 (파라미터 변경 또는 파일 손상) -> 재분할")

        # ── 오디오 로드 ───────────────────────────────────────────────
        logger.info(f"오디오 로드 시작: {input_path}")
        audio, duration_sec = load_audio(input_path)
        duration_ms = int(duration_sec * 1000)

        # ── 무음 탐지 ─────────────────────────────────────────────────
        logger.info(f"무음 탐지 중... (min_silence={self.vad_min_silence_ms}ms)")
        silence_ranges = get_silence_ranges(audio, min_silence_ms=self.vad_min_silence_ms)

        # ── 컷포인트 계산 ─────────────────────────────────────────────
        cut_points_ms = self._get_cut_points(duration_ms, silence_ranges)
        logger.info(
            f"컷포인트 {len(cut_points_ms)}개 확정 -> {len(cut_points_ms)+1}개 청크 예정"
        )

        # ── 청크 추출 및 저장 ──────────────────────────────────────────
        chunk_dir.mkdir(parents=True, exist_ok=True)
        chunks = self._export_chunks(audio, cut_points_ms, duration_ms, chunk_dir, stem)

        # ── manifest 저장 (파라미터 포함) ─────────────────────────────
        self._save_manifest(manifest_path, chunks, self._params())
        logger.info(f"분할 완료: {len(chunks)}개 청크 저장 -> {chunk_dir}")
        return chunks

    def _get_cut_points(self, duration_ms: int, silence_ranges: list) -> List[int]:
        chunk_max_ms = self.chunk_max_sec * 1000
        targets: List[int] = []
        t = chunk_max_ms
        while t < duration_ms:
            targets.append(t)
            t += chunk_max_ms

        if not targets:
            return []

        cut_points: List[int] = []
        prev_cut = 0
        min_chunk_ms = 10_000

        for target in targets:
            snapped = find_nearest_silence(
                silence_ranges, target_ms=target, search_window_ms=_SNAP_WINDOW_MS
            )
            if snapped - prev_cut >= min_chunk_ms:
                cut_points.append(snapped)
                prev_cut = snapped

        return cut_points

    def _export_chunks(
        self,
        audio,
        cut_points_ms: List[int],
        duration_ms:   int,
        chunk_dir:     Path,
        stem:          str,
    ) -> List[AudioChunk]:
        boundaries = [0] + cut_points_ms + [duration_ms]
        chunks: List[AudioChunk] = []

        for i, (start_ms, end_ms) in enumerate(zip(boundaries[:-1], boundaries[1:])):
            wav_path = str(chunk_dir / f"{stem}_chunk_{i:04d}.wav")
            export_chunk(audio, start_ms, end_ms, wav_path)

            chunk = AudioChunk(
                index=i,
                start_sec=start_ms / 1000.0,
                end_sec=end_ms   / 1000.0,
                file_path=wav_path,
            )
            chunks.append(chunk)
            logger.info(
                f"  [{i:04d}] {chunk.start_sec:.1f}s ~ {chunk.end_sec:.1f}s "
                f"({chunk.duration_sec:.1f}s)"
            )

        return chunks

    @staticmethod
    def _save_manifest(
        manifest_path: Path,
        chunks:        List[AudioChunk],
        params:        dict,
    ) -> None:
        data = {
            "version": 2,
            "params":  params,   # VAD 파라미터 기록
            "count":   len(chunks),
            "chunks":  [c.to_dict() for c in chunks],
        }
        manifest_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        logger.debug(f"manifest 저장 (params={params}): {manifest_path}")

    @staticmethod
    def _load_manifest(manifest_path: Path, current_params: dict) -> List[AudioChunk]:
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))

            # 버전 1 manifest는 파라미터 없음 -> 무효화
            if data.get("version", 1) < 2:
                logger.debug("manifest version<2 -> 파라미터 없음, 재분할")
                return []

            # 파라미터 일치 여부 검사
            saved_params = data.get("params", {})
            if saved_params != current_params:
                logger.info(
                    f"VAD 파라미터 변경 감지 -> 재분할\n"
                    f"  저장: {saved_params}\n"
                    f"  현재: {current_params}"
                )
                return []

            chunks = [AudioChunk.from_dict(c) for c in data["chunks"]]

            # WAV 파일 실제 존재 여부 확인
            missing = [c for c in chunks if not Path(c.file_path).exists()]
            if missing:
                logger.warning(f"캐시 WAV {len(missing)}개 없음 -> 재분할")
                return []

            return chunks

        except Exception as e:
            logger.warning(f"manifest 로드 실패: {e}")
            return []
