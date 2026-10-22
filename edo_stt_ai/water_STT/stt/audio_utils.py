"""
stt/audio_utils.py
==================
오디오 파일 로드, 청크 분할, 무음 탐지 저수준 유틸.

ffmpeg 경로 탐색 우선순위:
  1. ffmpeg/win/ 또는 ffmpeg/linux/ (플랫폼별 패키징)
  2. ffmpeg/bin/ (기존 호환)
  3. 시스템 PATH
"""

from __future__ import annotations

import sys as _sys
import os as _os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

# pydub discovers ffprobe through PATH while importing pydub.utils. Put the
# packaged Windows binaries on PATH before importing pydub so its probe lookup
# and child processes work even when the project is launched by an absolute path.
_ROOT = Path(__file__).resolve().parent.parent
if _sys.platform.startswith("win"):
    for _ffmpeg_dir in (_ROOT / "ffmpeg" / "win", _ROOT / "ffmpeg" / "bin"):
        if (_ffmpeg_dir / "ffmpeg.exe").is_file():
            _os.environ["PATH"] = str(_ffmpeg_dir) + _os.pathsep + _os.environ.get("PATH", "")
            break

from pydub import AudioSegment
from pydub.silence import detect_silence

from utils.logger import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# 프로젝트 내 ffmpeg 경로 설정 (Windows + Linux 패키징 지원)
# ---------------------------------------------------------------------------
def _find_ffmpeg() -> Optional[str]:
    """
    플랫폼별 ffmpeg 바이너리 탐색.
    1순위: 프로젝트 내 플랫폼별 경로 (ffmpeg/win/, ffmpeg/linux/)
    2순위: 프로젝트 내 공용 경로 (ffmpeg/bin/) - 기존 호환
    3순위: 시스템 PATH (None 반환 → pydub 기본 동작)
    """
    is_win = _sys.platform.startswith("win")

    # 1. 플랫폼별 경로
    if is_win:
        p = _ROOT / "ffmpeg" / "win" / "ffmpeg.exe"
    else:
        p = _ROOT / "ffmpeg" / "linux" / "ffmpeg"
    if p.exists():
        return str(p)

    # 2. 기존 호환 (ffmpeg/bin/)
    legacy = _ROOT / "ffmpeg" / "bin" / ("ffmpeg.exe" if is_win else "ffmpeg")
    if legacy.exists():
        return str(legacy)

    # 3. 시스템 PATH
    return None


_local_ffmpeg = _find_ffmpeg()
if _local_ffmpeg:
    AudioSegment.converter = _local_ffmpeg
    # ffprobe도 같은 디렉토리에 있으면 설정
    _probe_name = "ffprobe.exe" if _sys.platform.startswith("win") else "ffprobe"
    _probe_path = Path(_local_ffmpeg).parent / _probe_name
    if _probe_path.exists():
        AudioSegment.ffprobe = str(_probe_path)
    logger.debug(f"ffmpeg 로컬 경로 사용: {_local_ffmpeg}")
else:
    logger.debug("ffmpeg: 시스템 PATH 사용 (프로젝트 내 바이너리 없음)")


# ---------------------------------------------------------------------------
# 데이터 클래스
# ---------------------------------------------------------------------------

@dataclass
class AudioChunk:
    index: int
    start_sec: float
    end_sec: float
    file_path: str
    duration_sec: float = field(init=False)

    def __post_init__(self):
        self.duration_sec = self.end_sec - self.start_sec

    def to_dict(self) -> dict:
        return {"index": self.index, "start_sec": self.start_sec,
                "end_sec": self.end_sec, "file_path": self.file_path,
                "duration_sec": self.duration_sec}

    @classmethod
    def from_dict(cls, d: dict) -> "AudioChunk":
        return cls(index=d["index"], start_sec=d["start_sec"],
                   end_sec=d["end_sec"], file_path=d["file_path"])


# ---------------------------------------------------------------------------
# 오디오 로드
# ---------------------------------------------------------------------------

def load_audio(input_path: str) -> Tuple[AudioSegment, float]:
    path = Path(input_path)
    if not path.exists():
        raise FileNotFoundError(f"입력 파일 없음: {input_path}")

    ext = path.suffix.lower()
    logger.info(f"오디오 로드: {path.name}  ({ext})")

    if ext == ".mp4":
        audio = AudioSegment.from_file(input_path, format="mp4")
    elif ext == ".mp3":
        audio = AudioSegment.from_mp3(input_path)
    elif ext in (".wav", ".wave"):
        audio = AudioSegment.from_wav(input_path)
    elif ext in (".m4a", ".aac"):
        audio = AudioSegment.from_file(input_path)
    else:
        raise ValueError(f"지원하지 않는 오디오 형식: {ext}")

    duration_sec = len(audio) / 1000.0
    logger.info(f"오디오 로드 완료: {duration_sec:.1f}s  채널={audio.channels}  샘플레이트={audio.frame_rate}Hz")
    return audio, duration_sec


# ---------------------------------------------------------------------------
# 무음 탐지
# ---------------------------------------------------------------------------

# 긴 오디오는 슬라이스 단위로 탐지하여 진행 로그 제공
_SILENCE_SLICE_SEC = 600  # 10분 슬라이스 (너무 작으면 로그 폭주, 너무 크면 긴 대기)


def get_silence_ranges(
    audio: AudioSegment,
    min_silence_ms: int = 500,
    silence_thresh_db: int = -40,
    slice_sec: int = _SILENCE_SLICE_SEC,
) -> List[Tuple[int, int]]:
    """
    오디오에서 무음 구간을 탐지한다.

    긴 파일(slice_sec 초과)은 슬라이스 단위로 처리하여 진행 로그를 남긴다.
    슬라이스 경계에 걸친 무음 구간은 overlap으로 커버 후 merge로 처리.

    Returns:
        [(start_ms, end_ms), ...] 무음 구간 목록 (정렬됨, 중복 제거됨)
    """
    total_ms = len(audio)
    slice_ms = slice_sec * 1000

    # 짧은 파일은 기존 방식 그대로
    if total_ms <= slice_ms:
        t0 = time.time()
        silence_ranges = detect_silence(
            audio,
            min_silence_len=min_silence_ms,
            silence_thresh=silence_thresh_db,
        )
        logger.info(
            f"무음 구간 {len(silence_ranges)}개 탐지 "
            f"(thresh={silence_thresh_db}dB, min={min_silence_ms}ms, {time.time()-t0:.1f}s)"
        )
        return silence_ranges

    # 긴 파일: 슬라이스 단위 처리
    overlap_ms = max(min_silence_ms + 100, 1000)  # 경계 걸친 무음 커버
    n_slices = (total_ms + slice_ms - 1) // slice_ms
    logger.info(
        f"긴 오디오 감지 ({total_ms/1000:.0f}s) → {n_slices}개 슬라이스 단위 탐지 "
        f"(slice={slice_sec}s, overlap={overlap_ms}ms)"
    )

    all_ranges: List[Tuple[int, int]] = []
    t_all = time.time()

    for i in range(n_slices):
        s_start = i * slice_ms
        s_end   = min((i + 1) * slice_ms + overlap_ms, total_ms)
        slice_audio = audio[s_start:s_end]

        t0 = time.time()
        slice_ranges = detect_silence(
            slice_audio,
            min_silence_len=min_silence_ms,
            silence_thresh=silence_thresh_db,
        )
        elapsed = time.time() - t0

        # 로컬 좌표 → 전체 좌표 변환
        for s, e in slice_ranges:
            all_ranges.append((s + s_start, e + s_start))

        pct = (i + 1) / n_slices * 100
        logger.info(
            f"  무음 탐지 [{i+1}/{n_slices}] {pct:5.1f}%  "
            f"{s_start//1000:>5}s~{s_end//1000:>5}s  "
            f"무음 {len(slice_ranges):>3}개  ({elapsed:.1f}s)"
        )

    # 슬라이스 경계에서 중복/겹침 병합
    merged = _merge_overlapping_ranges(all_ranges)
    logger.info(
        f"무음 구간 총 {len(merged)}개 탐지 "
        f"(thresh={silence_thresh_db}dB, min={min_silence_ms}ms, 전체 {time.time()-t_all:.1f}s)"
    )
    return merged


def _merge_overlapping_ranges(
    ranges: List[Tuple[int, int]],
) -> List[Tuple[int, int]]:
    """겹치거나 인접한 (start, end) 구간을 하나로 병합."""
    if not ranges:
        return []
    ranges = sorted(ranges)
    merged = [ranges[0]]
    for start, end in ranges[1:]:
        last_start, last_end = merged[-1]
        if start <= last_end:
            merged[-1] = (last_start, max(last_end, end))
        else:
            merged.append((start, end))
    return merged


# ---------------------------------------------------------------------------
# 컷포인트 탐지
# ---------------------------------------------------------------------------

def find_nearest_silence(
    silence_ranges: List[Tuple[int, int]],
    target_ms: int,
    search_window_ms: int = 10_000,
) -> int:
    """
    target_ms 근처에서 가장 가까운 무음 구간의 중간 지점을 반환한다.
    무음이 없으면 target_ms 그대로 반환.
    """
    best_pos  = target_ms
    best_dist = float("inf")

    for start, end in silence_ranges:
        mid = (start + end) // 2
        if abs(mid - target_ms) <= search_window_ms:
            dist = abs(mid - target_ms)
            if dist < best_dist:
                best_dist = dist
                best_pos  = mid

    return best_pos


# ---------------------------------------------------------------------------
# 청크 export
# ---------------------------------------------------------------------------

def export_chunk(
    audio: AudioSegment,
    start_ms: int,
    end_ms: int,
    output_path: str,
) -> None:
    """오디오 구간을 WAV 파일로 저장한다."""
    chunk = audio[start_ms:end_ms]
    chunk.export(output_path, format="wav")
