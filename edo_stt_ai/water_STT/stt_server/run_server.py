"""
stt_server/run_server.py
========================
STT server entry point.

OS-specific handling:
  - Windows: uvicorn uses default asyncio loop (uvloop not supported on Windows)
  - Linux  : uvicorn can use uvloop for better performance if installed
"""

from __future__ import annotations

import sys
from pathlib import Path

# 프로젝트 루트(water_STT/)를 sys.path에 추가
# → subprocess로 실행될 때도 config, stt, utils 등 모든 패키지 import 가능
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


def build_parser():
    import argparse
    from config.settings import settings

    parser = argparse.ArgumentParser(
        prog="water_stt_server",
        description="faster-whisper STT HTTP server (POST /transcribe -> SRT)",
    )
    parser.add_argument("--port",         type=int, default=settings.stt_server_port)
    parser.add_argument("--host",         type=str, default=settings.stt_server_host)
    parser.add_argument("--model-path",   type=str, default=settings.whisper_model_path, dest="model_path")
    parser.add_argument("--device",       type=str, default=settings.whisper_device,
                        choices=["cuda", "cpu", "auto"])
    parser.add_argument("--compute-type", type=str, default=settings.whisper_compute_type, dest="compute_type",
                        choices=["float16", "int8", "int8_float16", "float32"])
    parser.add_argument("--language",     type=str, default=settings.whisper_language or "")
    parser.add_argument("--beam-size",    type=int, default=settings.whisper_beam_size, dest="beam_size")
    parser.add_argument("--no-vad",       action="store_true", default=False)
    parser.add_argument("--workers",      type=int, default=1)
    return parser


def main() -> int:
    parser = build_parser()
    args   = parser.parse_args()

    model_path = Path(args.model_path)
    if not model_path.exists():
        print(f"[warn] Model path not found: {model_path}", flush=True)

    from stt_server.model_loader import ModelConfig, load_model

    config = ModelConfig(
        model_path=str(model_path.resolve()),   # 항상 절대경로
        device=args.device,
        compute_type=args.compute_type,
        language=args.language or None,
        beam_size=args.beam_size,
        vad_filter=not args.no_vad,
        word_timestamps=True,
    )

    is_windows = sys.platform.startswith("win")

    print("=" * 55, flush=True)
    print("water_STT Server starting", flush=True)
    print(f"  host         : {args.host}", flush=True)
    print(f"  port         : {args.port}", flush=True)
    print(f"  model_path   : {config.model_path}", flush=True)
    print(f"  device       : {config.device}", flush=True)
    print(f"  compute_type : {config.compute_type}", flush=True)
    print(f"  language     : {config.language or 'auto'}", flush=True)
    print(f"  beam_size    : {config.beam_size}", flush=True)
    print(f"  OS           : {'Windows' if is_windows else 'Linux/macOS'}", flush=True)
    print("=" * 55, flush=True)

    try:
        load_model(config)
    except RuntimeError as e:
        print(f"[ERROR] Model load failed: {e}", flush=True)
        return 1

    import uvicorn
    from stt_server.server import app

    print(f"\nSTT server ready: http://{args.host}:{args.port}", flush=True)

    uvicorn_kwargs = dict(
        host=args.host,
        port=args.port,
        workers=args.workers,
        log_level="info",
        access_log=True,
    )
    if not is_windows:
        uvicorn_kwargs["loop"] = "uvloop"

    uvicorn.run(app, **uvicorn_kwargs)
    return 0


if __name__ == "__main__":
    sys.exit(main())
