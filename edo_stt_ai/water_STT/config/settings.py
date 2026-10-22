"""
config/settings.py
==================
settings.json 단일 파일 기반 설정 관리.
.env는 더 이상 사용하지 않음.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal, Optional

_ROOT = Path(__file__).resolve().parent.parent
_SETTINGS_FILE = _ROOT / "settings.json"


def _load() -> dict:
    if _SETTINGS_FILE.exists():
        try:
            return json.loads(_SETTINGS_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


class Settings:
    def __init__(self):
        d = _load()
        g = d.get

        # vLLM
        self.vllm_server_url:    str   = g("vllm_server_url",    "http://localhost:8000/v1")
        self.vllm_model:         str   = g("vllm_model",         "gpt-oss-120b")
        self.vllm_max_concurrent:int   = int(g("vllm_max_concurrent", 8))
        self.vllm_temperature:   float = float(g("vllm_temperature",  0.3))
        self.vllm_max_tokens:    int   = int(g("vllm_max_tokens",     2048))
        self.vllm_timeout:       int   = int(g("vllm_timeout",        120))

        # LLM 단계별 max_tokens (gpt-oss 같은 reasoning 모델은 reasoning 토큰 포함 높게 필요)
        self.plan_max_tokens:    int   = int(g("plan_max_tokens",    8000))
        self.label_max_tokens:   int   = int(g("label_max_tokens",   8000))
        self.refine_max_tokens:  int   = int(g("refine_max_tokens",  2000))

        # OpenAI
        self.openai_api_key: Optional[str] = g("openai_api_key") or None

        # Whisper
        self.whisper_mode:         str           = g("whisper_mode",         "local")
        self.whisper_language:     Optional[str] = g("whisper_language",     "ko") or None
        self.whisper_model_path:   str           = g("whisper_model_path",   "./models/faster-whisper/large-v2")
        self.whisper_device:       str           = g("whisper_device",       "cuda")
        self.whisper_compute_type: str           = g("whisper_compute_type", "float16")
        self.whisper_beam_size:    int           = int(g("whisper_beam_size", 5))
        self.whisper_server_url:   str           = g("whisper_server_url",   "http://localhost:9002")

        # STT server
        self.stt_server_port: int = int(g("stt_server_port", 9002))
        self.stt_server_host: str = g("stt_server_host", "0.0.0.0")

        # STT chunking
        self.chunk_max_sec:      int = int(g("chunk_max_sec",      60))
        self.vad_min_silence_ms: int = int(g("vad_min_silence_ms", 500))
        self.vad_speech_pad_ms:  int = int(g("vad_speech_pad_ms",  200))
        self.audio_thread:       int = int(g("audio_thread",        4))
        self.stt_thread:         int = int(g("stt_thread",          2))

        # Segmentation
        self.embed_model_path: str = g("embed_model_path", "./models/embedding")
        self.embed_model_name: str = g("embed_model_name", "paraphrase-multilingual-MiniLM-L12-v2")
        # 임베딩 실행 장치 - "auto" | "cuda" | "cpu"
        # auto: torch.cuda.is_available() 확인 후 없으면 cpu
        self.embed_device:     str = g("embed_device",     "auto")
        self.window_size_sec:  int = int(g("window_size_sec",  60))
        self.window_step_sec:  int = int(g("window_step_sec",  15))
        self.min_segment_sec:  int = int(g("min_segment_sec",  120))
        self.max_segments:     int = int(g("max_segments",      25))
        # Tier 시스템 (W03) - "auto" | "T1" | "T2" | "T3"
        self.segment_tier:     str = g("segment_tier", "auto")

        # Output/cache
        self.output_dir:  str  = g("output_dir",  "./results")
        self.cache_dir:   str  = g("cache_dir",   "./cache")
        self.force_rerun: bool = bool(g("force_rerun", False))

        # Logging
        self.debug_mode: int = int(g("debug_mode", 1))
        self.log_dir:    str = g("log_dir", "./logs")

    def abs_path(self, rel: str) -> Path:
        p = Path(rel)
        return p if p.is_absolute() else (_ROOT / p).resolve()

    @property
    def abs_model_path(self) -> str:
        return str(self.abs_path(self.whisper_model_path))

    @property
    def abs_output_dir(self) -> str:
        return str(self.abs_path(self.output_dir))

    @property
    def abs_cache_dir(self) -> str:
        return str(self.abs_path(self.cache_dir))

    @property
    def abs_embed_model_path(self) -> str:
        return str(self.abs_path(self.embed_model_path))

    @property
    def abs_log_dir(self) -> str:
        return str(self.abs_path(self.log_dir))

    def dynamic_window_size(self, duration_sec: float) -> int:
        if duration_sec < 1800:   return 30
        elif duration_sec < 7200: return 60
        else:                     return 90

    def ensure_dirs(self) -> None:
        for d in [self.abs_output_dir, self.abs_cache_dir, self.abs_log_dir]:
            Path(d).mkdir(parents=True, exist_ok=True)


settings = Settings()
