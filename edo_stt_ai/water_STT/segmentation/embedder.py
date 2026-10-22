"""
segmentation/embedder.py
========================
sentence-transformers 기반 텍스트 임베딩 모듈.
구간 경계 탐지(boundary_detector)에서 윈도우 텍스트 임베딩에 사용.

E5 계열 모델 처리:
  multilingual-e5-* 모델은 입력 텍스트에 "passage: " prefix 필요.
  모델 소스 경로/이름에 "e5" 포함 시 자동으로 prefix 추가.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import List, Optional

import numpy as np

from config.settings import settings
from utils.logger import get_logger

logger = get_logger(__name__)

_model_lock   = threading.Lock()
_model_inst   = None
_model_source = ""


def _is_e5(source: str) -> bool:
    """소스 경로/이름에 'e5'가 포함되면 passage: prefix 필요."""
    return "e5" in source.lower()


def _resolve_device(configured: str) -> str:
    """
    설정값 → 실제 사용할 device 문자열 변환.

    - "auto": cuda 가능하면 cuda, 아니면 cpu
    - "cuda"/"gpu": cuda 가능하면 cuda, 아니면 cpu (경고 로그)
    - "cpu": 항상 cpu
    """
    v = (configured or "auto").strip().lower()
    try:
        import torch
        cuda_ok = torch.cuda.is_available()
    except Exception:
        cuda_ok = False

    if v in ("cuda", "gpu"):
        if cuda_ok:
            return "cuda"
        logger.warning("embed_device=cuda 지정이지만 CUDA 사용 불가 → cpu fallback")
        return "cpu"
    if v == "cpu":
        return "cpu"
    # auto
    return "cuda" if cuda_ok else "cpu"


def _get_model(model_path: str, model_name: str, device: str):
    global _model_inst, _model_source

    if _model_inst is not None:
        return _model_inst

    with _model_lock:
        if _model_inst is not None:
            return _model_inst

        from sentence_transformers import SentenceTransformer

        local = Path(model_path)
        if local.exists():
            source = str(local)
            logger.info(f"임베딩 모델 로컬 로드: {source}  device={device}")
        else:
            source = model_name
            logger.info(f"임베딩 모델 HuggingFace 다운로드: {source}  device={device}")

        _model_inst   = SentenceTransformer(source, device=device)
        _model_source = source
        logger.info(
            f"임베딩 모델 로드 완료  (e5_prefix={'yes' if _is_e5(source) else 'no'}, device={device})"
        )

    return _model_inst


class Embedder:

    def __init__(
        self,
        model_path: Optional[str] = None,
        model_name: Optional[str] = None,
        device: Optional[str] = None,
    ):
        self.model_path = model_path or settings.embed_model_path
        self.model_name = model_name or settings.embed_model_name
        self.device     = _resolve_device(device or settings.embed_device)

    def embed(self, texts: List[str]) -> np.ndarray:
        if not texts:
            return np.empty((0, 0), dtype=np.float32)

        model     = _get_model(self.model_path, self.model_name, self.device)
        safe      = [t if t.strip() else " " for t in texts]

        # E5 계열: "passage: " prefix 자동 추가
        if _is_e5(_model_source):
            safe = [
                t if (t.startswith("passage:") or t.startswith("query:")) else "passage: " + t
                for t in safe
            ]

        vecs = model.encode(
            safe,
            batch_size=64,
            show_progress_bar=False,
            normalize_embeddings=True,
            convert_to_numpy=True,
        )
        return vecs.astype(np.float32)

    def embed_single(self, text: str) -> np.ndarray:
        return self.embed([text])[0]

    @staticmethod
    def cosine_sim(a: np.ndarray, b: np.ndarray) -> float:
        return float(np.dot(a, b))
