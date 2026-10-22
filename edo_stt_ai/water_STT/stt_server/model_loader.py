"""
stt_server/model_loader.py
==========================
faster-whisper WhisperModel 싱글톤 관리.

장치 자동 감지 규칙:
  device="auto"  → CUDA 사용 가능하면 cuda, 아니면 cpu
  device="cuda"  → CUDA 강제 (실패하면 에러)
  device="cpu"   → CPU 강제

compute_type 자동 조정:
  CPU 장치에서 float16 → int8 자동 변환 (CPU는 float16 비효율)
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

_lock  = threading.Lock()
_model = None
_config: Optional["ModelConfig"] = None


@dataclass
class ModelConfig:
    model_path:      str            = "./models/faster-whisper/large-v2"
    device:          str            = "auto"
    compute_type:    str            = "float16"
    language:        Optional[str]  = "ko"
    beam_size:       int            = 5
    vad_filter:      bool           = True
    word_timestamps: bool           = True

    def __post_init__(self):
        if self.language == "":
            self.language = None


def _resolve_device(requested: str) -> str:
    """
    요청 장치를 실제 사용 가능한 장치로 변환.
    auto → CUDA 가용 여부 확인 후 cuda/cpu 결정.
    """
    if requested != "auto":
        return requested

    try:
        import ctypes
        # Windows: cublas DLL 존재 여부로 CUDA 가용성 판단
        ctypes.cdll.LoadLibrary("cublas64_12.dll")
        return "cuda"
    except OSError:
        pass

    try:
        # torch가 있으면 is_available()로 확인
        import torch
        return "cuda" if torch.cuda.is_available() else "cpu"
    except ImportError:
        pass

    # faster-whisper 자체 감지 시도
    try:
        import ctypes
        ctypes.cdll.LoadLibrary("nvcuda.dll")
        return "cuda"
    except OSError:
        pass

    return "cpu"


def _resolve_compute_type(device: str, requested: str) -> str:
    """
    CPU 장치에서 float16은 비효율 → int8로 자동 변환.
    """
    if device == "cpu" and requested == "float16":
        print(
            f"[model_loader] CPU 장치에서 float16 → int8 자동 변환",
            flush=True,
        )
        return "int8"
    return requested


def load_model(config: ModelConfig) -> None:
    """
    WhisperModel 로드 (싱글톤). 이미 로드된 경우 재로드하지 않음.

    Raises:
        RuntimeError: 모델 로드 실패 시
    """
    global _model, _config

    with _lock:
        if _model is not None:
            return

        from faster_whisper import WhisperModel

        model_path   = str(Path(config.model_path).resolve())
        device       = _resolve_device(config.device)
        compute_type = _resolve_compute_type(device, config.compute_type)

        print(f"[model_loader] WhisperModel 로드 시작", flush=True)
        print(f"  model_path   : {model_path}", flush=True)
        print(f"  device       : {device}  (요청: {config.device})", flush=True)
        print(f"  compute_type : {compute_type}  (요청: {config.compute_type})", flush=True)
        print(f"  language     : {config.language or 'auto'}", flush=True)

        try:
            _model  = WhisperModel(model_path, device=device, compute_type=compute_type)
            _config = config
            print("[model_loader] WhisperModel 로드 완료", flush=True)
        except Exception as e:
            raise RuntimeError(f"WhisperModel 로드 실패: {e}") from e


def get_model():
    if _model is None:
        raise RuntimeError("모델이 로드되지 않았습니다. load_model()을 먼저 호출하세요.")
    return _model


def get_config() -> Optional[ModelConfig]:
    return _config


def is_loaded() -> bool:
    return _model is not None
