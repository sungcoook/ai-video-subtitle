"""
stt_server/server.py
====================
FastAPI 기반 STT HTTP 서버.

엔드포인트:
    POST /transcribe
        - Content-Type: application/octet-stream
        - Body: WAV 바이너리 (16kHz mono 16bit)
        - Response 200: SRT 텍스트 (UTF-8 plain text)
        - Response 503: 모델 미로드 시
        - Response 500: 전사 오류 시
        - 기존 server_whisper.py 클라이언트와 완전 호환

    GET /health  (= GET /status)
        - Response 200: JSON 상태 정보
        - 모델 미로드 시에도 200 반환 (loaded=false)

    GET /
        - 간단한 서버 안내 메시지

의존:
    fastapi, uvicorn (pip install fastapi uvicorn)
    stt_server.model_loader - get_model, get_config, is_loaded
    stt_server.transcriber  - transcribe_bytes
"""

from __future__ import annotations

import time
from typing import Optional

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse

from stt_server.model_loader import get_config, get_model, is_loaded
from stt_server.transcriber import transcribe_bytes

# 서버 시작 시각 (uptime 계산용)
_start_time = time.time()

app = FastAPI(
    title="water_STT Server",
    description="faster-whisper 기반 STT HTTP 서버",
    version="1.0.0",
    docs_url="/docs",
    redoc_url=None,
)


# ---------------------------------------------------------------------------
# 루트
# ---------------------------------------------------------------------------

@app.get("/", response_class=PlainTextResponse)
async def root() -> str:
    config = get_config()
    loaded = is_loaded()
    model_info = config.model_path if config else "미로드"
    return (
        f"water_STT Server\n"
        f"  model  : {model_info}\n"
        f"  loaded : {loaded}\n"
        f"  uptime : {int(time.time() - _start_time)}s\n"
        f"  docs   : /docs\n"
        f"  health : /health\n"
        f"  transcribe : POST /transcribe (octet-stream WAV)\n"
    )


# ---------------------------------------------------------------------------
# 헬스체크
# ---------------------------------------------------------------------------

@app.get("/health")
@app.get("/status")
async def health() -> JSONResponse:
    """
    서버 상태 조회.

    Returns:
        {
            "status": "ok" | "not_ready",
            "loaded": bool,
            "model_path": str | null,
            "device": str | null,
            "compute_type": str | null,
            "language": str | null,
            "beam_size": int | null,
            "uptime_sec": int
        }
    """
    config = get_config()
    loaded = is_loaded()

    return JSONResponse({
        "status": "ok" if loaded else "not_ready",
        "loaded": loaded,
        "model_path": config.model_path if config else None,
        "device": config.device if config else None,
        "compute_type": config.compute_type if config else None,
        "language": config.language if config else None,
        "beam_size": config.beam_size if config else None,
        "uptime_sec": int(time.time() - _start_time),
    })


# ---------------------------------------------------------------------------
# STT 전사
# ---------------------------------------------------------------------------

@app.post("/transcribe")
async def transcribe(request: Request) -> Response:
    """
    WAV 바이너리를 전사해 SRT 텍스트를 반환한다.

    Request:
        Content-Type: application/octet-stream
        Body: WAV 바이너리 (16kHz mono 16bit PCM)

    Response:
        200: SRT 텍스트 (text/plain; charset=utf-8)
        503: 모델 미로드
        400: 빈 요청 바디
        500: 전사 오류
    """
    # 모델 로드 확인
    if not is_loaded():
        return PlainTextResponse(
            "모델이 아직 로드되지 않았습니다. 잠시 후 다시 시도하세요.",
            status_code=503,
        )

    # WAV 바이트 수신
    wav_bytes = await request.body()
    if not wav_bytes:
        return PlainTextResponse("요청 바디가 비어있습니다.", status_code=400)

    # 전사 실행
    try:
        model = get_model()
        config = get_config()
        srt_text = transcribe_bytes(wav_bytes, model, config)
        return PlainTextResponse(srt_text, status_code=200)

    except RuntimeError as e:
        return PlainTextResponse(f"전사 오류: {e}", status_code=500)

    except Exception as e:
        return PlainTextResponse(f"서버 내부 오류: {e}", status_code=500)
