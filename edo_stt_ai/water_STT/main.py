"""
main.py - water_STT 전체 파이프라인 진입점.

STT 캐시 확인 원칙:
  - STT 모드(local/server/api/auto) 무관하게 청크 캐시(.json)를 먼저 확인
  - .json만 있으면 캐시 로드 가능 (.srt는 words에서 항상 재생성하므로 체크 불필요)
  - 모든 청크 .json 존재 → Whisper/API 로드 없이 바로 merge
  - 일부라도 없으면 → 해당 모드로 Whisper 로드 후 전사

GPT 호출 구조:
  1. SegmentPlanner - 청크별 구간 분할+제목/소제목/요약 (청크당 1회, 병렬)
  2. Summarizer     - 전체 요약 + 태그 (1회)
  3. Correction     - SRT 교정 (선택, 5분 이상 영상)
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
import traceback
from pathlib import Path
from typing import List, Optional


# ---------------------------------------------------------------------------
# 의존성 검사 (프로세스 시작 전 실행)
# ---------------------------------------------------------------------------

def _check_dependencies() -> List[str]:
    """
    필수 라이브러리 + 외부 도구 검사.
    누락된 항목을 사람이 읽을 수 있는 메시지로 반환.
    """
    errors: List[str] = []

    # ── Python 패키지 검사 ──
    _REQUIRED = [
        ("pydub",                 "pip install pydub",                 "오디오 처리"),
        ("numpy",                 "pip install numpy",                 "수치 계산"),
        ("scipy",                 "pip install scipy",                 "임베딩 경계 탐지"),
        ("sentence_transformers", "pip install sentence-transformers", "텍스트 임베딩"),
        ("openai",                "pip install openai",                "vLLM 클라이언트"),
        ("httpx",                 "pip install httpx",                 "HTTP 클라이언트"),
        ("fastapi",               "pip install fastapi",               "API 서버"),
        ("uvicorn",               "pip install uvicorn",               "API 서버"),
    ]
    _OPTIONAL = [
        ("faster_whisper", "pip install faster-whisper", "로컬 STT (서버/API 모드 시 불필요)"),
        ("rapidfuzz",      "pip install rapidfuzz",      "Anchor 퍼지 매칭 속도 향상 (없으면 difflib fallback)"),
    ]

    for mod, install, desc in _REQUIRED:
        try:
            __import__(mod)
        except ImportError:
            errors.append(f"  [ERROR] {desc} 필수 패키지 누락: {mod}\n          설치: {install}")

    for mod, install, desc in _OPTIONAL:
        try:
            __import__(mod)
        except ImportError:
            # 경고만 (실행은 가능)
            print(f"  [WARN] {desc}: {mod} 미설치 ({install})", file=sys.stderr)

    # ── ffmpeg 검사 ──
    ffmpeg_found = shutil.which("ffmpeg")
    if not ffmpeg_found:
        # 프로젝트 내 바이너리도 확인
        _root = Path(__file__).resolve().parent
        _candidates = [
            _root / "ffmpeg" / "win"   / "ffmpeg.exe",
            _root / "ffmpeg" / "linux" / "ffmpeg",
            _root / "ffmpeg" / "bin"   / "ffmpeg.exe",
            _root / "ffmpeg" / "bin"   / "ffmpeg",
        ]
        if not any(p.exists() for p in _candidates):
            errors.append(
                "  [ERROR] ffmpeg 를 찾을 수 없습니다 (오디오 처리 필수)\n"
                "          Windows: ffmpeg/win/ 또는 ffmpeg/bin/ 에 ffmpeg.exe 배치\n"
                "          Linux:   sudo apt install ffmpeg 또는 ffmpeg/linux/ 에 바이너리 배치"
            )

    return errors


# ---------------------------------------------------------------------------
# 모듈 import (의존성 검사 후)
# ---------------------------------------------------------------------------

try:
    from config.settings import settings
    from output.formatter import PipelineResult, save_all
    from utils.logger import get_logger
except ImportError as e:
    print(f"\n[FATAL] 핵심 모듈 import 실패: {e}", file=sys.stderr)
    print("  프로젝트 구조가 손상되었거나 필수 패키지가 누락되었습니다.", file=sys.stderr)
    print("  pip install -r requirements.txt 를 실행하세요.\n", file=sys.stderr)
    sys.exit(2)

logger = get_logger(__name__)
_ROOT  = Path(__file__).resolve().parent


def _rel(path: str) -> str:
    try:
        return str(Path(path).resolve().relative_to(_ROOT))
    except ValueError:
        return path


def _sec_to_hhmmss(sec: float) -> str:
    sec = max(0.0, sec)
    t = int(sec)
    return f"{t//3600:02d}:{(t%3600)//60:02d}:{t%60:02d}"


# ---------------------------------------------------------------------------
# 전사 캐시 확인 (STT 모드 무관, 항상 먼저 실행)
# ---------------------------------------------------------------------------

def _all_chunks_cached(chunks: list, force: bool) -> bool:
    """
    .json 캐시 존재 여부만 확인.
    .srt는 words에서 항상 재생성하므로 체크하지 않음.
    force=True면 무조건 False (강제 재전사).
    """
    if force:
        return False
    for chunk in chunks:
        if not Path(chunk.file_path).with_suffix(".json").exists():
            return False
    return True


def _load_cached_results(chunks: list) -> list:
    """캐시(.json)에서 TranscribeResult 직접 로드. 모델 로드 없음."""
    from stt.whisper_types import TranscribeResult
    results = []
    for chunk in chunks:
        json_path = Path(chunk.file_path).with_suffix(".json")
        try:
            data   = json.loads(json_path.read_text(encoding="utf-8"))
            result = TranscribeResult.from_dict(data)
            results.append(result)
            logger.info(
                f"  [캐시] chunk={chunk.index}  "
                f"words={len(result.words)}  "
                f"{_sec_to_hhmmss(chunk.start_sec)}~{_sec_to_hhmmss(chunk.end_sec)}"
            )
        except Exception as e:
            logger.error(f"  캐시 로드 실패 chunk={chunk.index}: {e}")
            raise RuntimeError(f"캐시 로드 실패: {e}")
    return results


def _count_missing(chunks: list) -> int:
    return sum(
        1 for c in chunks
        if not Path(c.file_path).with_suffix(".json").exists()
    )


# ---------------------------------------------------------------------------
# Whisper 팩토리
# ---------------------------------------------------------------------------

def _check_stt_server(server_url: str, timeout: float = 3.0) -> bool:
    import httpx
    base = server_url.rstrip("/").rstrip("/transcribe")
    for ep in ["/health", "/status"]:
        try:
            r = httpx.get(base + ep, timeout=timeout)
            if r.status_code == 200:
                return bool(r.json().get("loaded", False))
        except Exception:
            pass
    return False


def _make_local_whisper(device: str, compute_type: str):
    from stt.local_whisper import LocalWhisper
    logger.info(f"  LocalWhisper 로드 (device={device}, compute={compute_type})")
    return LocalWhisper(device=device, compute_type=compute_type)


def _make_api_whisper(api_key: str, language: str):
    from stt.api_whisper import ApiWhisper
    logger.info(f"  ApiWhisper 로드 (OpenAI Whisper API  language={language})")
    return ApiWhisper(api_key=api_key, language=language)


def _resolve_whisper(mode: str, device: str, compute_type: str, api_key: str = ""):
    from stt.server_whisper import ServerWhisper

    if mode == "local":
        return _make_local_whisper(device, compute_type), "local", False
    if mode == "server":
        return ServerWhisper(), "server", False
    if mode == "api":
        key = api_key or settings.openai_api_key or ""
        if not key:
            raise RuntimeError("OpenAI API 키 미설정")
        return _make_api_whisper(key, settings.whisper_language or "ko"), "api", False

    # auto
    logger.info(f"  STT auto: 서버 체크 ({settings.whisper_server_url})")
    if _check_stt_server(settings.whisper_server_url):
        logger.info("  서버 응답 정상 → ServerWhisper")
        return ServerWhisper(), "server", True
    logger.info("  서버 응답 없음 → LocalWhisper")
    return _make_local_whisper(device, compute_type), "local", False


# ---------------------------------------------------------------------------
# argparse
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="water_stt")
    p.add_argument("-i", "--input",  required=True, metavar="FILE")
    p.add_argument("-o", "--output", default=None,  metavar="DIR")
    p.add_argument("--mode", choices=["auto","local","server","api"], default="auto")
    p.add_argument("--device", default=None, choices=["cuda","cpu","auto"])
    p.add_argument("--compute-type", default=None, dest="compute_type",
                   choices=["float16","int8","int8_float16","float32"])
    p.add_argument("--api-key", default="", dest="api_key", metavar="KEY")
    p.add_argument("--skip-llm", action="store_true", default=False)
    p.add_argument("--force",    action="store_true", default=False)
    p.add_argument("--target-segments", type=int, default=None, metavar="N")
    p.add_argument("--output-stem", default=None, metavar="NAME")
    p.add_argument("--input-key",   default="", metavar="KEY")
    p.add_argument("--input-name",  default="", metavar="NAME")
    p.add_argument("--max-workers", type=int, default=None, dest="max_workers")
    return p


# ---------------------------------------------------------------------------
# 파이프라인
# ---------------------------------------------------------------------------

def run_pipeline(args: argparse.Namespace) -> PipelineResult:
    input_path   = args.input
    output_dir   = args.output or settings.abs_output_dir
    mode         = args.mode
    skip_llm     = args.skip_llm
    force        = args.force
    input_key    = getattr(args, "input_key",    "")
    input_name   = getattr(args, "input_name",   "")
    device       = getattr(args, "device",       None) or settings.whisper_device
    compute_type = getattr(args, "compute_type", None) or settings.whisper_compute_type
    api_key      = getattr(args, "api_key",      "") or ""
    max_workers  = getattr(args, "max_workers",  None)

    logger.info("=" * 60)
    logger.info("water_STT 시작")
    logger.info(f"  입력: {_rel(input_path)}  key={input_key}  name={input_name}")
    logger.info(f"  출력: {_rel(output_dir)}  mode={mode}  device={device}  compute={compute_type}")
    logger.info(f"  LLM: {'skip' if skip_llm else 'run'}  force={force}")
    logger.info("=" * 60)

    t_start     = time.time()
    actual_mode = mode

    if not Path(input_path).exists():
        err = f"입력 파일 없음: {_rel(input_path)}"
        logger.error(err)
        return PipelineResult(input_path=input_path, input_key=input_key,
                              input_name=input_name, whisper_mode=mode, error=err)

    # ================================================================
    # [1/3] STT
    # ================================================================
    logger.info("[1/3] STT 시작")
    t0 = time.time()
    try:
        from stt.vad_splitter import VadSplitter
        from stt.srt_merger import merge_results
        from stt.server_whisper import ServerTranscribeError

        chunks = VadSplitter().split(
            input_path, cache_dir=settings.abs_cache_dir, force=force,
        )
        logger.info(f"  청크 {len(chunks)}개")

        # ── 캐시 확인 (.json만 체크, STT 모드 무관) ─────────────────
        if _all_chunks_cached(chunks, force):
            logger.info(f"  전사 캐시 {len(chunks)}개 전부 존재 → Whisper/API 로드 생략")
            results     = _load_cached_results(chunks)
            actual_mode = "cached"
        else:
            missing = _count_missing(chunks)
            logger.info(
                f"  전사 캐시 미완료: {missing}/{len(chunks)}개 없음 "
                f"→ [{mode}] 모드로 전사"
            )
            stt_max_workers = max_workers or settings.stt_thread
            whisper, actual_mode, is_auto = _resolve_whisper(mode, device, compute_type, api_key)

            try:
                results = whisper.transcribe_chunks(
                    chunks, max_workers=stt_max_workers, force=force
                )
            except ServerTranscribeError as e:
                if is_auto:
                    logger.warning(f"  서버 전사 실패 → LocalWhisper fallback: {e}")
                    whisper     = _make_local_whisper(device, compute_type)
                    actual_mode = "local"
                    results     = whisper.transcribe_chunks(
                        chunks, max_workers=stt_max_workers, force=force
                    )
                else:
                    raise

        merged = merge_results(results)
        logger.info(
            f"  STT 완료 [{actual_mode}]: {_sec_to_hhmmss(merged.duration_sec)} / "
            f"{len(merged.words)}단어  ({time.time()-t0:.1f}s)"
        )

    except FileNotFoundError as e:
        if "ffmpeg" in str(e).lower() or "avconv" in str(e).lower():
            err = (
                "STT 실패: ffmpeg를 찾을 수 없습니다.\n"
                "  Windows: ffmpeg/win/ 또는 ffmpeg/bin/ 에 ffmpeg.exe 배치\n"
                "  Linux:   sudo apt install ffmpeg"
            )
        else:
            err = f"STT 실패: 파일 없음 - {e}"
        logger.error(err)
        return PipelineResult(input_path=input_path, input_key=input_key,
                              input_name=input_name, whisper_mode=actual_mode, error=err)
    except ImportError as e:
        err = (
            f"STT 실패: 필요한 패키지 누락 - {e}\n"
            f"  설치: pip install -r requirements.txt"
        )
        logger.error(err)
        return PipelineResult(input_path=input_path, input_key=input_key,
                              input_name=input_name, whisper_mode=actual_mode, error=err)
    except Exception as e:
        err = f"STT 실패: {e}"
        logger.error(err); traceback.print_exc()
        return PipelineResult(input_path=input_path, input_key=input_key,
                              input_name=input_name, whisper_mode=actual_mode, error=err)

    # ================================================================
    # [2/3] 구간 계획 (GPT, 청크별 병렬)
    # ================================================================
    from segmentation.segment_planner import SegmentPlan

    plans: List[SegmentPlan] = []
    summary = ko2en_summary = tag_text = ko2en_tag_text = ""
    srt_correction = merged.srt_text

    if skip_llm:
        logger.info("[2/3] LLM 스킵 → 단일 구간")
        plans = [SegmentPlan(
            index=0, start_sec=0.0, end_sec=merged.duration_sec,
            title="전체", text=merged.full_text,
        )]
        logger.info("[3/3] LLM 스킵")

    else:
        logger.info("[2/3] 구간 계획 시작")
        t0     = time.time()
        client = None
        try:
            from segmentation.segment_planner import SegmentPlanner
            from llm.vllm_client import VllmClient

            client  = VllmClient()
            planner = SegmentPlanner(client=client)
            plans   = planner.plan(
                words=merged.words,
                duration_sec=merged.duration_sec,
                srt_text=merged.srt_text,
                target_count=getattr(args, "target_segments", None),
            )
            logger.info(f"  구간 계획 완료: {len(plans)}개  ({time.time()-t0:.1f}s)")

        except ImportError as e:
            logger.error(
                f"구간 계획 실패: 필요한 패키지 누락 - {e}\n"
                f"  설치: pip install -r requirements.txt"
            )
            plans = [SegmentPlan(
                index=0, start_sec=0.0, end_sec=merged.duration_sec,
                title="전체", text=merged.full_text, error=str(e),
            )]
        except ConnectionError as e:
            logger.error(
                f"구간 계획 실패: vLLM 서버 연결 불가 - {e}\n"
                f"  vLLM 서버 주소: {settings.vllm_base_url}\n"
                f"  서버가 실행 중인지 확인하세요."
            )
            plans = [SegmentPlan(
                index=0, start_sec=0.0, end_sec=merged.duration_sec,
                title="전체", text=merged.full_text, error=str(e),
            )]
        except Exception as e:
            logger.error(f"구간 계획 실패: {e}"); traceback.print_exc()
            plans = [SegmentPlan(
                index=0, start_sec=0.0, end_sec=merged.duration_sec,
                title="전체", text=merged.full_text, error=str(e),
            )]

        logger.info("[3/3] 전체 요약 + 태그 + SRT 교정 시작")
        t0 = time.time()
        try:
            from llm.summarizer import Summarizer
            from llm.vllm_client import LLMMessage, VllmClient
            from llm.prompts import CORRECTION_SYSTEM, CORRECTION_USER_TEMPLATE

            if client is None:
                client = VllmClient()

            sr = Summarizer(client=client).summarize(
                plans=plans,
                full_text=merged.full_text,
                duration_sec=merged.duration_sec,
            )
            summary        = sr.summary
            ko2en_summary  = sr.ko2en_summary
            tag_text       = sr.tag_text
            ko2en_tag_text = sr.ko2en_tag_text
            logger.info(f"  요약/태그 완료: summary={len(summary)}자")

            if merged.duration_sec >= 300:
                cr = client.chat([
                    LLMMessage(role="system", content=CORRECTION_SYSTEM),
                    LLMMessage(role="user",   content=CORRECTION_USER_TEMPLATE.format(
                        srt_text=merged.srt_text)),
                ])
                if cr.is_ok:
                    srt_correction = cr.content.strip()
                    logger.info(f"  SRT 교정 완료: {len(srt_correction)}자")
                else:
                    logger.warning(f"  SRT 교정 실패: {cr.error}")
            else:
                logger.info("  SRT 교정 스킵 (5분 미만)")

            logger.info(f"  LLM 전체: {time.time()-t0:.1f}s")

        except ConnectionError as e:
            logger.error(
                f"LLM 요약 실패: vLLM 서버 연결 불가 - {e}\n"
                f"  vLLM 서버 주소: {settings.vllm_base_url}\n"
                f"  구간 계획은 완료되었으나 요약/태그/SRT 교정이 누락됩니다."
            )
        except Exception as e:
            logger.error(f"LLM 요약 실패: {e}"); traceback.print_exc()

    # ================================================================
    # 저장
    # ================================================================
    logger.info("결과 저장 중")
    sections = _plans_to_sections(plans)

    result = PipelineResult(
        input_path=input_path, input_key=input_key, input_name=input_name,
        duration_sec=merged.duration_sec, whisper_mode=actual_mode,
        srt_text=merged.srt_text, full_text=merged.full_text,
        srt_correction=srt_correction, full_text_correction="",
        ko2en_srt_text="", ko2en_full_text="",
        tag_text=tag_text, ko2en_tag_text=ko2en_tag_text,
        summary=summary, ko2en_summary=ko2en_summary, sections=sections,
    )

    try:
        stem  = getattr(args, "output_stem", None) or Path(input_path).stem
        paths = save_all(result, output_dir=output_dir, stem=stem)
        logger.info(f"  JSON: {_rel(paths['json'])}")
        logger.info(f"  SRT : {_rel(paths['srt'])}")

        # 마지막 성공 결과 캐시
        # HTML UI 새로고침 시 복원용. results/ 폴더 mtime이 아닌
        # 별도 파일로 저장해 실패 혹은 수정된 파일에 독립. result.is_ok일 때만.
        if result.is_ok:
            try:
                last_path = Path(settings.abs_cache_dir) / "last_result.json"
                last_path.parent.mkdir(parents=True, exist_ok=True)
                last_data = result.to_output_json()
                last_data["_filename"] = f"{stem}.json"
                last_data["_saved_at"] = int(time.time())
                last_path.write_text(
                    json.dumps(last_data, ensure_ascii=False, indent=4),
                    encoding="utf-8-sig",
                )
                logger.info(f"  마지막 성공 결과 캐시: {_rel(str(last_path))}")
            except Exception as e:
                logger.warning(f"  마지막 결과 캐시 저장 실패: {e}")
    except PermissionError as e:
        logger.error(
            f"저장 실패: 파일 쓰기 권한 없음 - {e}\n"
            f"  출력 디렉토리: {_rel(output_dir)}\n"
            f"  디렉토리 권한을 확인하거나 다른 경로를 지정하세요."
        )
    except Exception as e:
        logger.error(f"저장 실패: {e}"); traceback.print_exc()

    elapsed = time.time() - t_start
    logger.info(f"전체 완료: {elapsed:.1f}s ({elapsed/60:.1f}min)")
    logger.info("=" * 60)
    return result


def _plans_to_sections(plans) -> list:
    from llm.section_analyzer import SectionResult
    out = []
    for p in plans:
        s = SectionResult(segment_index=p.index, start_sec=p.start_sec, end_sec=p.end_sec)
        s.title          = p.title
        s.subtitle       = p.subtitle
        s.summary        = p.summary
        s.script         = p.script
        s.ko2en_title    = p.ko2en_title
        s.ko2en_subtitle = p.ko2en_subtitle
        s.ko2en_summary  = p.ko2en_summary
        s.ko2en_script   = p.ko2en_script
        s.error          = p.error
        out.append(s)
    return out


def main() -> int:
    # ── 의존성 사전 검사 ──
    dep_errors = _check_dependencies()
    if dep_errors:
        print("\n" + "=" * 55, file=sys.stderr)
        print("[FATAL] 실행 전 환경 검사 실패:", file=sys.stderr)
        for e in dep_errors:
            print(e, file=sys.stderr)
        print("\n  전체 설치: pip install -r requirements.txt", file=sys.stderr)
        print("=" * 55 + "\n", file=sys.stderr)
        return 2

    parser = build_parser()
    args   = parser.parse_args()
    settings.ensure_dirs()
    result = run_pipeline(args)
    if not result.is_ok:
        logger.error(f"파이프라인 실패: {result.error}")
        return 1

    print("\n" + "=" * 55)
    print(f"완료: {Path(args.input).name}")
    print(f"  길이: {_sec_to_hhmmss(result.duration_sec)} / 구간: {len(result.sections)}개")
    if result.tag_text:  print(f"  태그: {result.tag_text}")
    if result.summary:   print(f"\n[전체 요약]\n{result.summary}")
    print("\n[목차]")
    for sec in result.sections:
        print(f"  {sec.segment_index+1}. [{_sec_to_hhmmss(sec.start_sec)}] {sec.title}")
    print("=" * 55 + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
