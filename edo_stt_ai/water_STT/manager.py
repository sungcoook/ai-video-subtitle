"""
manager.py - water_STT HTML UI management server.
설정: settings.json 단일 파일 사용 (.env 미사용)
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import List, Optional


# ---------------------------------------------------------------------------
# 의존성 검사 (manager 자체 실행용)
# ---------------------------------------------------------------------------

def _check_manager_deps() -> List[str]:
    """manager.py 실행에 필요한 패키지 검사."""
    errors: List[str] = []
    _REQUIRED = [
        ("fastapi",  "pip install fastapi",  "UI 웹 서버"),
        ("uvicorn",  "pip install uvicorn",  "UI 웹 서버"),
        ("httpx",    "pip install httpx",    "HTTP 클라이언트"),
    ]
    for mod, install, desc in _REQUIRED:
        try:
            __import__(mod)
        except ImportError:
            errors.append(f"  [ERROR] {desc} 필수 패키지 누락: {mod}\n          설치: {install}")

    # ffmpeg 검사
    _root = Path(__file__).resolve().parent
    ffmpeg_found = shutil.which("ffmpeg")
    if not ffmpeg_found:
        _candidates = [
            _root / "ffmpeg" / "win"   / "ffmpeg.exe",
            _root / "ffmpeg" / "linux" / "ffmpeg",
            _root / "ffmpeg" / "bin"   / "ffmpeg.exe",
            _root / "ffmpeg" / "bin"   / "ffmpeg",
        ]
        if not any(p.exists() for p in _candidates):
            print(
                "  [WARN] ffmpeg 를 찾을 수 없습니다. 오디오 처리 시 실패할 수 있습니다.\n"
                "          Windows: ffmpeg/win/ 또는 ffmpeg/bin/ 에 ffmpeg.exe 배치\n"
                "          Linux:   sudo apt install ffmpeg",
                file=sys.stderr, flush=True,
            )
    return errors


# ---------------------------------------------------------------------------
# 외부 라이브러리 import
# ---------------------------------------------------------------------------

try:
    import httpx
    import uvicorn
    from fastapi import FastAPI, File, Form, Query, Request, UploadFile
    from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
except ImportError as e:
    print(f"\n{'=' * 55}", file=sys.stderr)
    print(f"[FATAL] manager.py 필수 패키지 누락: {e}", file=sys.stderr)
    print("  설치: pip install -r requirements.txt", file=sys.stderr)
    print(f"{'=' * 55}\n", file=sys.stderr)
    sys.exit(2)

app = FastAPI(title="water_STT Manager", docs_url="/docs")

_ROOT          = Path(__file__).resolve().parent
_IS_WINDOWS    = sys.platform.startswith("win")
_SETTINGS_FILE = _ROOT / "settings.json"
_PROMPTS_FILE  = _ROOT / "llm" / "prompts.py"

_PROMPT_KEYS = [
    ("SEGMENT_PLAN_SYSTEM",       "구간 계획 - 시스템"),
    ("SEGMENT_PLAN_USER_TEMPLATE","구간 계획 - 유저"),
    ("SUMMARY_SYSTEM",            "전체 요약 + 태그 - 시스템"),
    ("SUMMARY_WITH_TEXT_USER_TEMPLATE", "전체 요약 (직접) - 유저"),
    ("SUMMARY_CASCADE_USER_TEMPLATE",   "전체 요약 (캐스케이드) - 유저"),
    ("CORRECTION_SYSTEM",         "SRT 교정 - 시스템"),
    ("CORRECTION_USER_TEMPLATE",  "SRT 교정 - 유저"),
]

def _load_settings() -> dict:
    if _SETTINGS_FILE.exists():
        try:
            return json.loads(_SETTINGS_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}

def _save_settings(data: dict) -> None:
    merged = _load_settings()
    merged.update(data)
    _SETTINGS_FILE.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")


def _load_prompts() -> dict:
    try:
        src  = _PROMPTS_FILE.read_text(encoding="utf-8")
        tree = ast.parse(src)
        result = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name) and t.id in {k for k, _ in _PROMPT_KEYS}:
                        if isinstance(node.value, ast.Constant):
                            result[t.id] = node.value.value
        return result
    except Exception as e:
        return {"error": str(e)}

def _save_prompt(key: str, value: str) -> None:
    valid_keys = {k for k, _ in _PROMPT_KEYS}
    if key not in valid_keys:
        raise ValueError(f"허용되지 않은 키: {key}")
    src        = _PROMPTS_FILE.read_text(encoding="utf-8")
    escaped    = re.escape(key)
    triple_pat = re.compile(rf'^({escaped}\s*=\s*""")(.*?)(""")', re.DOTALL | re.MULTILINE)
    single_pat = re.compile(rf'^({escaped}\s*=\s*")(.*?)(")',      re.DOTALL | re.MULTILINE)
    new_val    = value.replace('\\', '\\\\').replace('"""', '\\"\\"\\"')
    if triple_pat.search(src):
        new_src = triple_pat.sub(rf'\g<1>{value}\g<3>', src, count=1)
    elif single_pat.search(src):
        new_src = single_pat.sub(rf'\g<1>{new_val}\g<3>', src, count=1)
    else:
        raise ValueError(f"키를 찾을 수 없음: {key}")
    _PROMPTS_FILE.write_text(new_src, encoding="utf-8")


def _popen(cmd: list, cwd: str) -> subprocess.Popen:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    kwargs: dict = dict(
        cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, bufsize=1, encoding="utf-8", env=env,
    )
    if _IS_WINDOWS:
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    return subprocess.Popen(cmd, **kwargs)

def _to_rel(line: str) -> str:
    root = str(_ROOT)
    for sep in ('\\', '/'):
        line = line.replace(root.replace('\\', sep).replace('/', sep), '.')
    line = re.sub(r'[./\\]{2,}', lambda m: m.group(0)[:2], line)
    return line

def _make_log_reader(proc: subprocess.Popen, log_list: List) -> threading.Thread:
    def _reader():
        try:
            for line in proc.stdout:
                log_list.append(_to_rel(line.rstrip()))
        except Exception:
            pass
    t = threading.Thread(target=_reader, daemon=True)
    t.start()
    return t


_stt_proc:       Optional[subprocess.Popen] = None
_stt_port:       Optional[int]              = None
_stt_log:        List[str]                  = []
_stt_log_thread: Optional[threading.Thread] = None

def _stt_alive() -> bool:
    return _stt_proc is not None and _stt_proc.poll() is None

async def _fetch_stt_health() -> Optional[dict]:
    if not _stt_port:
        return None
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(f"http://localhost:{_stt_port}/health")
            if resp.status_code == 200:
                return resp.json()
    except Exception:
        pass
    return None

_run_proc:       Optional[subprocess.Popen] = None
_run_start_time: Optional[float]            = None
_run_log:        List[str]                  = []
_run_log_thread: Optional[threading.Thread] = None

def _run_alive() -> bool:
    return _run_proc is not None and _run_proc.poll() is None


# ---------------------------------------------------------------------------
# 정적 파일
# ---------------------------------------------------------------------------

@app.get("/style.css")
async def serve_css() -> FileResponse:
    return FileResponse(str(_ROOT / "style.css"), media_type="text/css")

@app.get("/app.js")
async def serve_js() -> FileResponse:
    return FileResponse(str(_ROOT / "app.js"), media_type="application/javascript")


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------

@app.get("/api/settings")
async def get_settings() -> JSONResponse:
    s = _load_settings()
    s["has_openai_key"] = bool(s.get("openai_api_key", ""))
    s.pop("openai_api_key", None)
    return JSONResponse(s)

@app.post("/api/settings")
async def post_settings(request: Request) -> JSONResponse:
    try:
        body = await request.json()
        body.pop("openai_api_key", None)
        body.pop("has_openai_key", None)
        _save_settings(body)
        return JSONResponse({"status": "ok"})
    except Exception as e:
        return JSONResponse({"status": "error", "message": str(e)}, status_code=500)

@app.get("/api/prompts")
async def get_prompts() -> JSONResponse:
    values = _load_prompts()
    return JSONResponse({"keys": [{"key": k, "label": l} for k, l in _PROMPT_KEYS], "values": values})

@app.post("/api/prompts")
async def post_prompt(request: Request) -> JSONResponse:
    try:
        body  = await request.json()
        key   = body.get("key", "")
        value = body.get("value", "")
        if not key:
            return JSONResponse({"status": "error", "message": "key 필요"}, status_code=400)
        _save_prompt(key, value)
        return JSONResponse({"status": "ok"})
    except Exception as e:
        return JSONResponse({"status": "error", "message": str(e)}, status_code=500)

@app.post("/api/stt/start")
async def stt_start(request: Request) -> JSONResponse:
    global _stt_proc, _stt_port, _stt_log, _stt_log_thread
    if _stt_alive():
        return JSONResponse({"status": "already_running", "port": _stt_port, "pid": _stt_proc.pid}, status_code=400)
    ct   = request.headers.get("content-type", "")
    body = await request.json() if ct.startswith("application/json") else {}
    port         = int(body.get("port", 9002))
    model_path   = body.get("model_path", "./models/faster-whisper/large-v2")
    device       = body.get("device", "auto")
    compute_type = body.get("compute_type", "float16")
    language     = body.get("language", "ko")
    beam_size    = int(body.get("beam_size", 5))
    max_workers  = int(body.get("max_workers", 2))
    model_abs    = str((_ROOT / model_path).resolve()) if not Path(model_path).is_absolute() else model_path
    cmd = [
        sys.executable, str(_ROOT / "stt_server" / "run_server.py"),
        "--port", str(port), "--model-path", model_abs,
        "--device", device, "--compute-type", compute_type,
        "--language", language, "--beam-size", str(beam_size),
        "--max-workers", str(max_workers),
    ]
    _stt_log = []
    try:
        _stt_proc       = _popen(cmd, cwd=str(_ROOT))
        _stt_port       = port
        _stt_log_thread = _make_log_reader(_stt_proc, _stt_log)
        return JSONResponse({"status": "started", "port": port, "pid": _stt_proc.pid})
    except Exception as e:
        return JSONResponse({"status": "error", "message": str(e)}, status_code=500)

@app.post("/api/stt/stop")
async def stt_stop() -> JSONResponse:
    global _stt_proc, _stt_port
    if not _stt_alive():
        return JSONResponse({"status": "not_running"}, status_code=400)
    _stt_proc.terminate()
    try:    _stt_proc.wait(timeout=5)
    except: _stt_proc.kill()
    pid = _stt_proc.pid; _stt_proc = None; _stt_port = None
    return JSONResponse({"status": "stopped", "pid": pid})

@app.get("/api/stt/status")
async def stt_status() -> JSONResponse:
    alive  = _stt_alive()
    health = await _fetch_stt_health() if alive else None
    return JSONResponse({"proc_alive": alive, "pid": _stt_proc.pid if alive else None,
                         "port": _stt_port, "stt_health": health})

@app.get("/api/stt/log")
async def stt_log(offset: int = Query(0)) -> JSONResponse:
    lines = _stt_log[offset:]
    return JSONResponse({"lines": lines, "total": len(_stt_log),
                         "proc_alive": _stt_alive(),
                         "returncode": _stt_proc.returncode if _stt_proc and not _stt_alive() else None})

@app.post("/api/run")
async def run_pipeline(
    file:            UploadFile = File(...),
    mode:            str = Form("local"),
    device:          str = Form("auto"),
    compute_type:    str = Form("float16"),
    max_workers:     str = Form(""),
    skip_llm:        str = Form("false"),
    force:           str = Form("false"),
    target_segments: str = Form(""),
    output_stem:     str = Form(""),
    input_key:       str = Form(""),
    input_name:      str = Form(""),
) -> JSONResponse:
    global _run_proc, _run_start_time, _run_log, _run_log_thread
    if _run_alive():
        return JSONResponse({"status": "already_running", "pid": _run_proc.pid}, status_code=400)
    uploads_dir = _ROOT / "cache" / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    original_stem = Path(file.filename).stem   if file.filename else "upload"
    suffix        = Path(file.filename).suffix if file.filename else ".wav"
    input_path    = uploads_dir / f"{original_stem}{suffix}"
    try:
        content = await file.read()
        input_path.write_bytes(content)
    except Exception as e:
        return JSONResponse({"status": "error", "message": str(e)}, status_code=500)

    api_key = ""
    if mode == "api":
        api_key = _load_settings().get("openai_api_key", "") or ""

    cmd = [
        sys.executable, str(_ROOT / "main.py"),
        "-i", str(input_path),
        "-o", str(_ROOT / "results"),
        "--mode", mode,
        "--device", device,
        "--compute-type", compute_type,
    ]
    if api_key:                     cmd += ["--api-key",         api_key]
    if max_workers.strip():         cmd += ["--max-workers",     max_workers.strip()]
    if skip_llm.lower() == "true":  cmd.append("--skip-llm")
    if force.lower() == "true":     cmd.append("--force")
    if target_segments.strip():     cmd += ["--target-segments", target_segments.strip()]
    if output_stem.strip():         cmd += ["--output-stem",     output_stem.strip()]
    if input_key.strip():           cmd += ["--input-key",       input_key.strip()]
    if input_name.strip():          cmd += ["--input-name",      input_name.strip()]
    _run_log = []
    try:
        _run_proc       = _popen(cmd, cwd=str(_ROOT))
        _run_start_time = time.time()
        _run_log_thread = _make_log_reader(_run_proc, _run_log)
        return JSONResponse({"status": "started", "pid": _run_proc.pid})
    except Exception as e:
        return JSONResponse({"status": "error", "message": str(e)}, status_code=500)

@app.get("/api/run/status")
async def run_status(offset: int = Query(0)) -> JSONResponse:
    alive      = _run_alive()
    returncode = None if alive else (_run_proc.returncode if _run_proc else None)
    elapsed    = round(time.time() - _run_start_time, 1) if _run_start_time else None
    return JSONResponse({
        "running":     alive,
        "pid":         _run_proc.pid if _run_proc else None,
        "returncode":  returncode,
        "elapsed_sec": elapsed,
        "new_lines":   _run_log[offset:],
        "total_lines": len(_run_log),
        "log_tail":    _run_log[-50:],
    })

@app.post("/api/run/cancel")
async def run_cancel() -> JSONResponse:
    global _run_proc
    if not _run_alive():
        return JSONResponse({"status": "not_running"}, status_code=400)
    _run_proc.terminate()
    try:    _run_proc.wait(timeout=5)
    except: _run_proc.kill()
    pid = _run_proc.pid; _run_proc = None
    return JSONResponse({"status": "cancelled", "pid": pid})

@app.get("/api/result/last")
async def result_last() -> JSONResponse:
    """
    마지막 성공한 파이프라인 결과 캐시를 반환한다.
    main.py가 완료 시 cache/last_result.json에 저장함.
    HTML UI 새로고침 시 복원용.
    """
    last_path = _ROOT / "cache" / "last_result.json"
    if not last_path.exists():
        return JSONResponse({"error": "No saved result."}, status_code=404)
    try:
        data = json.loads(last_path.read_text(encoding="utf-8-sig"))
        return JSONResponse(data)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)

@app.get("/api/result/latest")
async def result_latest() -> JSONResponse:
    results_dir = _ROOT / "results"
    json_files  = sorted(results_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not json_files:
        return JSONResponse({"error": "No result files found."}, status_code=404)
    try:
        data = json.loads(json_files[0].read_text(encoding="utf-8-sig"))
        data["_filename"] = json_files[0].name
        return JSONResponse(data)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)

@app.get("/")
async def index() -> FileResponse:
    p = _ROOT / "index.html"
    return FileResponse(str(p)) if p.exists() else PlainTextResponse("index.html not ready.", status_code=200)


def main() -> None:
    # ── 의존성 사전 검사 ──
    dep_errors = _check_manager_deps()
    if dep_errors:
        print(f"\n{'=' * 55}", file=sys.stderr)
        print("[FATAL] 실행 전 환경 검사 실패:", file=sys.stderr)
        for e in dep_errors:
            print(e, file=sys.stderr)
        print("\n  전체 설치: pip install -r requirements.txt", file=sys.stderr)
        print(f"{'=' * 55}\n", file=sys.stderr)
        sys.exit(2)

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--host", type=str, default="127.0.0.1")
    args = parser.parse_args()
    (_ROOT / "cache").mkdir(exist_ok=True)
    (_ROOT / "results").mkdir(exist_ok=True)
    print(f"water_STT Manager: http://{args.host}:{args.port}", flush=True)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
