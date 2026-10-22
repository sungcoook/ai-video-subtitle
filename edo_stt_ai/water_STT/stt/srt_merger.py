"""
stt/srt_merger.py
=================
여러 청크의 TranscribeResult를 하나로 병합해 전체 SRT와 WordSegment 목록을 생성.

병합 전략 (3단계):
  1. 정렬: 모든 청크의 WordSegment를 start 기준으로 오름차순 정렬
  2. 겹침 제거: VAD 기반 분할로 overlap은 거의 없지만, 청크 경계 부근에서
     동일 시간대 단어가 중복될 수 있음.
     → 앞 단어의 end보다 뒤 단어의 start가 작으면 뒤 단어를 제거(앞 청크 우선).
     → 단, 청크 경계(chunk_index가 바뀌는 지점)에서의 겹침은 뒤 청크 우선으로 교체.
  3. SRT 그룹핑: 단어들을 세그먼트로 묶어 SRT 블록 생성
     - 최대 SRT_MAX_WORDS 단어 또는 SRT_MAX_SEC 초마다 새 세그먼트
     - 문장 끝 문자(。.?!？！)가 나오면 즉시 세그먼트 종료

공백 처리:
  faster-whisper 한국어는 형태소 단위로 분리되며 단어 자체에 공백이 없음.
  영어는 단어 앞에 공백(" word")이 포함됨.
  _join_words()로 언어에 맞게 자동 처리:
    - 현재 단어가 공백으로 시작하거나 이전 단어가 공백으로 끝나면 그대로 붙임
    - 그 외엔 단어 사이에 공백 삽입 (한국어)

추가 유틸:
  extract_text_range(words, start_sec, end_sec) → str
    구간 탐지 모듈(segmentation)에서 특정 시간 범위의 텍스트 추출 시 사용.

주요 export:
    MergedResult     - 병합 결과 데이터클래스
    merge_results()  - 전체 병합 파이프라인
    sec_to_srt_time()  - 초 → SRT 타임스탬프 문자열
    extract_text_range() - 시간 범위 텍스트 추출

의존:
    stt.whisper_types - WordSegment, TranscribeResult
    utils.logger      - get_logger
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from stt.whisper_types import TranscribeResult, WordSegment
from utils.logger import get_logger

logger = get_logger(__name__)

# SRT 세그먼트 그룹핑 파라미터
SRT_MAX_WORDS: int = 15     # 세그먼트당 최대 단어 수
SRT_MAX_SEC: float = 7.0    # 세그먼트 최대 길이 (초)

# 문장 종료 문자 - 이 문자로 끝나는 단어 뒤에서 세그먼트 강제 종료
_SENTENCE_END_CHARS = frozenset("。.?!？！")


# ---------------------------------------------------------------------------
# 결과 데이터클래스
# ---------------------------------------------------------------------------

@dataclass
class MergedResult:
    """
    전체 청크 병합 결과.

    Attributes:
        words:      겹침 제거 후 정렬된 전체 WordSegment 목록
        srt_text:   SRT 포맷 전체 문자열
        full_text:  단어를 이어붙인 평문 (공백 구분)
        duration_sec: 마지막 단어의 end 시각 (전체 오디오 길이 근사값)
    """
    words: List[WordSegment] = field(default_factory=list)
    srt_text: str = ""
    full_text: str = ""
    duration_sec: float = 0.0

    def text_in_range(self, start_sec: float, end_sec: float) -> str:
        """start_sec ~ end_sec 범위에 걸치는 단어들의 텍스트 반환."""
        return extract_text_range(self.words, start_sec, end_sec)


# ---------------------------------------------------------------------------
# 공개 함수
# ---------------------------------------------------------------------------

def _join_words(words: List[WordSegment]) -> str:
    """
    WordSegment 목록의 텍스트를 이어붙인다.

    faster-whisper 한국어 결과는 형태소 단위로 분리되며 단어 자체에
    공백이 없다. 영어는 단어 앞에 공백(" word")이 포함된다.

    규칙:
    - 현재 단어가 이미 공백으로 시작하면 그대로 붙임 (영어)
    - 이전 단어가 공백으로 끝나면 그대로 붙임
    - 둘 다 아니면 단어 사이에 공백 삽입 (한국어)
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


def merge_results(results: List[TranscribeResult]) -> MergedResult:
    """
    TranscribeResult 목록(청크들)을 병합해 MergedResult를 반환한다.

    Args:
        results: chunk_index 순으로 정렬된 TranscribeResult 목록.
                 오류 청크(is_ok=False)는 words가 없으므로 자동 스킵됨.

    Returns:
        MergedResult
    """
    if not results:
        logger.warning("merge_results: 입력 results가 비어있음")
        return MergedResult()

    # ── 1단계: 모든 단어 수집 + chunk_index 태깅 ─────────────────────
    tagged: List[tuple] = []  # (start, chunk_idx, word)
    error_count = 0

    for r in results:
        if not r.is_ok:
            error_count += 1
            logger.warning(f"오류 청크 스킵: index={r.chunk_index}, error={r.error}")
            continue
        for w in r.words:
            tagged.append((w.start, r.chunk_index, w))

    if error_count > 0:
        logger.warning(f"전체 {len(results)}개 중 {error_count}개 오류 청크 제외됨")

    # start 기준 정렬, 같은 start이면 chunk_index 작은 것 우선
    tagged.sort(key=lambda t: (t[0], t[1]))

    # ── 2단계: 겹침 제거 ──────────────────────────────────────────────
    merged_words = _remove_overlaps(tagged)
    logger.info(
        f"병합: 원본 {len(tagged)}개 단어 → 겹침 제거 후 {len(merged_words)}개"
    )

    if not merged_words:
        return MergedResult()

    # ── 3단계: SRT 생성 ───────────────────────────────────────────────
    srt_text = _build_srt(merged_words)

    # ── 4단계: 평문 생성 ──────────────────────────────────────────────
    full_text    = _join_words(merged_words)
    duration_sec = merged_words[-1].end if merged_words else 0.0

    logger.info(
        f"병합 완료: {len(merged_words)}단어 / "
        f"duration={duration_sec:.1f}s / SRT={len(srt_text)}chars"
    )

    return MergedResult(
        words=merged_words,
        srt_text=srt_text,
        full_text=full_text,
        duration_sec=duration_sec,
    )


def sec_to_srt_time(sec: float) -> str:
    """
    초(float)를 SRT 타임스탬프 문자열로 변환한다.

    Args:
        sec: 초 단위 시각 (음수면 0으로 클램프)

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


def extract_text_range(
    words: List[WordSegment],
    start_sec: float,
    end_sec: float,
) -> str:
    """
    words 목록에서 [start_sec, end_sec) 범위에 걸치는 단어들의 텍스트를 반환한다.
    segmentation 모듈에서 구간별 텍스트를 추출할 때 사용.

    겹침 판단: word.start < end_sec AND word.end > start_sec
    """
    in_range = [w for w in words if w.start < end_sec and w.end > start_sec]
    return _join_words(in_range)


# ---------------------------------------------------------------------------
# 내부 함수
# ---------------------------------------------------------------------------

def _remove_overlaps(
    tagged: List[tuple],
) -> List[WordSegment]:
    """
    start 기준 정렬된 (start, chunk_idx, word) 튜플에서 시간 겹침을 제거한다.

    규칙:
    - 현재 단어의 start < 직전 단어의 end 이면 겹침으로 판단
    - 겹침 발생 시:
        * 같은 청크 내: 직전 단어 유지 (중복 단어 제거)
        * 다른 청크 경계: 뒤 청크(더 큰 chunk_idx) 우선 → 직전 단어 교체
          (VAD 스냅 특성상 청크 경계의 일부 단어는 뒤 청크가 더 정확)
    """
    if not tagged:
        return []

    result: List[WordSegment] = []
    prev_end: float = -1.0
    prev_chunk_idx: int = -1

    for start, chunk_idx, word in tagged:
        if start >= prev_end:
            # 겹침 없음 → 그냥 추가
            result.append(word)
            prev_end = word.end
            prev_chunk_idx = chunk_idx
        else:
            # 겹침 발생
            if chunk_idx != prev_chunk_idx:
                # 청크 경계 겹침 → 뒤 청크 단어로 교체
                if result:
                    result.pop()
                result.append(word)
                prev_end = word.end
                prev_chunk_idx = chunk_idx
            # 같은 청크 내 겹침 → 직전 단어 유지 (현재 단어 스킵)

    return result


def _build_srt(words: List[WordSegment]) -> str:
    """
    WordSegment 목록을 SRT 포맷 문자열로 변환한다.

    그룹핑 기준 (둘 중 하나라도 초과하면 새 세그먼트):
    - 단어 수 SRT_MAX_WORDS 초과
    - 세그먼트 길이 SRT_MAX_SEC 초과
    - 문장 끝 문자(_SENTENCE_END_CHARS)로 끝나는 단어 다음
    """
    if not words:
        return ""

    lines: List[str] = []
    seg_idx = 1

    seg_words: List[WordSegment] = []
    seg_start: Optional[float] = None

    def flush_segment() -> None:
        nonlocal seg_idx, seg_words, seg_start
        if not seg_words:
            return
        s_time = sec_to_srt_time(seg_words[0].start)
        e_time = sec_to_srt_time(seg_words[-1].end)
        text = _join_words(seg_words)
        if text:
            lines.append(f"{seg_idx}")
            lines.append(f"{s_time} --> {e_time}")
            lines.append(text)
            lines.append("")  # 빈 줄 (SRT 블록 구분)
            seg_idx += 1
        seg_words.clear()
        seg_start = None

    for word in words:
        if seg_start is None:
            seg_start = word.start

        seg_words.append(word)
        seg_duration = word.end - seg_start
        word_stripped = word.word.rstrip()
        is_sentence_end = bool(word_stripped) and word_stripped[-1] in _SENTENCE_END_CHARS

        # 세그먼트 종료 조건 체크
        if (
            len(seg_words) >= SRT_MAX_WORDS
            or seg_duration >= SRT_MAX_SEC
            or is_sentence_end
        ):
            flush_segment()

    # 마지막 남은 단어들 처리
    flush_segment()

    return "\n".join(lines)
