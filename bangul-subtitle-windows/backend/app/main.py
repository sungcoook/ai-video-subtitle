"""
main.py - FastAPI 앱을 조립한다: 서비스 생성, 보안 검사, 라우트 등록, 정적 화면 제공.

전체 흐름에서의 위치:
  run_windows.py(방울자막 실행.bat) → uvicorn 이 create_app() 이 만든 app 을 띄운다.
  브라우저가 GET / 로 frontend/index.html 을 받고, 화면은 /api/* 를 부른다.
  서버가 시작되면 lifespan 이 DB·Worker·목차·요약·문제 서비스를 만들고, 끝나면 파형 → 일괄 다운로드 →
  Worker 순으로 닫는다.

담는 것:
  1. lifespan: 인스턴스 잠금 → 서비스 생성·복구 → Worker 시작 → (서비스) → 정리
  2. SecurityGuard: 모든 요청의 Origin·작업 토큰·종료 중 검사와 보안 헤더(CSP nonce). 순수 ASGI 미들웨어
  3. 앱 공통 라우트(/api/config, /api/server/shutdown, /)와 다른 모듈의 register_*_routes 호출
  4. LocalStaticFiles: /assets 정적 파일의 MIME·캐시 헤더

핵심 원칙:
  1. 무거운 것(DB·Worker·모델 객체)은 create_app 이 아니라 lifespan 에서 만든다. 그래서 이 모듈을 import 해
     맨 아래 `app = create_app()` 이 실행되어도 DB 파일·스레드는 생기지 않는다(서버가 lifespan 을 열 때 생긴다).
  2. 요청 하나가 지나는 순서(바깥 → 안): SecurityGuard → TrustedHostMiddleware(Host 검사) → UploadGuard
     → 라우트 함수. add_middleware 는 나중에 등록한 것이 바깥이다.
  3. 작업 토큰은 create_app 을 부를 때마다 새로 만든다. 서버를 다시 켜면 열린 화면의 토큰은 403 이 되고,
     화면의 api() 가 /api/config 를 다시 받아 한 번 더 보낸다(ENGINEERING 3.2).
  4. 상태를 바꾸는 라우트는 control(threading.Lock) 하나로 직렬화한다. 이 잠금은 create_app 이 만들어
     register_*_routes 에 넘긴다.

주의 (바꾸면 안 되는 것):
  - 라우트 등록 순서는 tests/test_behavior_baseline.py 가 전체 목록으로 비교한다.
    create_app 안의 register_* 호출 순서를 바꾸지 않는다.
  - 작업 토큰·same-origin·Host 검사·CSP 는 보안 경계다(docs/SECURITY_INTEGRITY.md).

주요 공개 이름:
  create_app()   앱 하나를 만든다(테스트는 가짜 모델 생성기를 넘겨 여러 개를 만든다)
  app            uvicorn 이 쓰는 기본 앱(환경 변수로 만든 Settings)

의존: config, store, worker, errors, diagnostics, code_version, instance_lock, upload_guard,
      upload_routes, video_routes, batch_routes, batch_download_routes, history,
      korean_review, dictionary_learning, batch_download
      (+ 지연 import: analysis_routes(create_app 안), reset_jobs, upload_storage(lifespan 안), clip_retry, waveforms,
         analysis_service, analysis_model, analysis_model_spec, summary_service, question_service(build_services 안))
      외부: fastapi(앱·응답·정적 파일), starlette(BackgroundTask·MutableHeaders·TrustedHostMiddleware)
      요청 본문 모델(api_models)은 이 파일이 아니라 각 *_routes 모듈이 import 한다.
"""
# 표준 라이브러리
#   asyncio(동기 정리 작업을 to_thread 로 돌림), html(<base href> 이스케이프), ipaddress(종료 요청의 loopback 판별),
#   logging(예상 밖 오류 로그), os(SUBTITLE_TERM_DICTIONARY), re(root_path 모양 검사), secrets(작업 토큰·nonce·
#   토큰 비교), subprocess(FFmpeg 필터 확인), threading(control 잠금·종료 신호), contextlib(lifespan 컨텍스트),
#   pathlib(정적 파일 확장자), urllib.parse(URL 인코딩·Origin 해석)
import asyncio
import html
import ipaddress
import logging
import os
import re
import secrets
import subprocess
import threading
from contextlib import asynccontextmanager
from pathlib import PurePosixPath
from urllib.parse import quote, urlsplit

# fastapi: HTTP API 프레임워크. 앱 객체·요청(Request)·JSON/HTML 응답·정적 파일 마운트를 만든다.
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
# starlette: fastapi 의 바탕인 ASGI 도구 모음.
#   BackgroundTask(종료 응답을 보낸 뒤 콜백 실행), MutableHeaders(ASGI 응답 시작 메시지의 헤더 고치기),
#   TrustedHostMiddleware(Host 헤더 허용 목록 검사)
from starlette.background import BackgroundTask
from starlette.datastructures import MutableHeaders
from starlette.middleware.trustedhost import TrustedHostMiddleware

# 내부 모듈
from .diagnostics import describe   # 예외 종류·호출 위치만 남기는 로그용 한 줄 요약
from .batch_download import BatchDownloads   # 일괄 다운로드(ZIP·MP4) 작업 관리 서비스
from .batch_download_routes import register_batch_download_routes   # 일괄 다운로드 계획·시작·파일 라우트
from .batch_routes import register_batch_routes   # 묶음 목록·조회·SSE 진행 상황 라우트
from .config import ACTIVE_MODELS, DEFAULT_MODEL, MODEL_DESCRIPTIONS, MODEL_LABELS, MODEL_REPOS, ROOT, Settings   # 설정·음성 인식 모델 표
from .dictionary_learning import DictionaryLearning   # 사용자 수정에서 용어 사전 후보 찾기·등록
from .errors import DomainError   # 화면에 문구·상태 코드로 보일 예상된 실패
from .code_version import code_version   # backend/app .py 내용 지문(재시작 필요 판정)
from .history import History, register_history_routes, runtime_busy   # 작업 기록·휴지통 라우트와 진행 중 판정
from .instance_lock import instance_lock   # 같은 데이터 폴더의 두 번째 프로세스 차단
from .korean_review import KoreanReview   # 맞춤법·용어 검토(용어 사전 사용)
from .store import Store   # SQLite 저장소(묶음·영상·자막·렌더)
from .upload_guard import UploadGuard, route_path   # 업로드 크기·디스크 여유 검사 미들웨어, 접두사 뗀 경로
from .upload_routes import EXTENSIONS, register_upload_routes   # 업로드·시작·중지·재시작 라우트와 허용 확장자
from .video_routes import register_video_routes   # 영상별 자막·파형·렌더·검토 라우트
from .worker import Worker   # 단일 직렬 처리 스레드(STT·목차·요약·문제·렌더)

__all__ = ['app', 'create_app']

# 화면 파일 폴더(bangul-subtitle-windows/frontend). GET / 는 여기의 index.html 을, /assets/* 는 나머지 파일을 보낸다.
# 요청 때마다 디스크에서 읽으므로 화면 파일은 서버를 다시 켜지 않아도 바뀐다(서버 코드는 code_version 으로 가린다).
FRONTEND = ROOT / 'frontend'

# 응답마다 붙이는 Content-Security-Policy. {nonce} 자리에 요청마다 새로 만든 값이 들어간다.
# 스크립트는 같은 출처만, 인라인 스타일은 nonce 가 맞는 것만(WaveSurfer Shadow DOM 스타일) 허용한다.
#   default-src 'self'        따로 정하지 않은 자원은 같은 출처만
#   script-src 'self'         인라인 스크립트·다른 출처의 스크립트 금지
#   style-src 'self' nonce    같은 출처의 CSS 와, index.html 의 __WAVE_STYLE_NONCE__ 자리에 넣은 nonce 가 붙은 스타일
#   img-src 'self' data:      data: URL 이미지 허용
#   media-src 'self' blob:    영상·오디오 요소의 blob: URL 허용
#   connect-src 'self'        fetch·SSE 는 같은 출처만
#   frame-ancestors 'none'    다른 페이지가 이 화면을 iframe 으로 감싸지 못한다(클릭재킹 방지)
#   base-uri·form-action      <base>·폼 제출 대상도 같은 출처만
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'nonce-{nonce}'; "
    "img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; "
    "base-uri 'self'; form-action 'self'"
)
# 토큰·Origin 검사를 하지 않는 읽기 전용 메서드.
# 그래서 상태를 바꾸는 라우트는 POST·PUT 으로만 등록한다(GET 라우트는 읽기만 한다).
SAFE_METHODS = ('GET', 'HEAD', 'OPTIONS')
# root_path(역방향 프록시 접두사)로 허용하는 모양: /a, /a/b ... (각 부분은 URL 안전 문자만)
#   일치: '/subtitle', '/tools/subtitle-1'   불일치: 'subtitle'(앞 / 없음), '/a/'(끝 /), '/a b', '/a?x'
#   '.'·'..' 만으로 된 부분은 이 정규식을 통과하므로 create_app 이 따로 거절한다.
ROOT_PATH_PATTERN = re.compile(r'(?:/[A-Za-z0-9._~-]+)+')
# FFmpeg 필터 목록 확인의 시간 제한(초). 경험적으로 정한 값이다.
FFMPEG_CHECK_TIMEOUT_SECONDS = 15

# 정적 파일 MIME. Windows 레지스트리의 확장자 연결에 따라 .js 가 text/plain 으로 나가는 것을 막는다.
# 응답에 nosniff 가 붙으므로(SecurityGuard) 브라우저는 여기서 정한 Content-Type 을 그대로 믿는다.
# 여기 없는 확장자는 StaticFiles 가 정한 Content-Type 을 그대로 둔다.
STATIC_MIME_TYPES = {
    '.css':   'text/css; charset=utf-8',
    '.js':    'text/javascript; charset=utf-8',
    '.woff2': 'font/woff2',
    '.png':   'image/png',
    '.svg':   'image/svg+xml',
    '.webp':  'image/webp',
}


# ---------------------------------------------------------------------------
# 정적 파일·FFmpeg 상태
# ---------------------------------------------------------------------------

class LocalStaticFiles(StaticFiles):
    """/assets 정적 파일. OS 와 무관한 MIME 을 쓰고, 매번 서버에 바뀌었는지 묻게(no-cache) 한다.

    호출: create_app 끝의 app.mount('/assets', ...). frontend/ 폴더 전체가 대상이다.
    왜 no-cache: 화면 파일이 바뀌면(업데이트) 다음 요청에서 바로 새 파일을 받게 한다.
        no-cache 는 저장은 하되 쓰기 전에 서버에 다시 확인하게 하는 값이다.
    """

    async def get_response(self, path, scope):
        """StaticFiles 의 응답에 Cache-Control 과 고정 MIME 을 덧씌운다.

        입력: path - 마운트 지점 아래 상대 경로(예: 'app.js')
        주의: Content-Type 은 본문이 있는 200·206(Range) 응답에서만 바꾼다. 그 밖의 상태는 건드리지 않는다.
              없는 파일의 예외(404)는 super() 에서 그대로 올라간다.
        """
        response = await super().get_response(path, scope)
        response.headers['Cache-Control'] = 'no-cache'
        # 확장자는 대소문자를 가리지 않고 본다(.JS 도 text/javascript).
        mime = STATIC_MIME_TYPES.get(PurePosixPath(path).suffix.lower())
        if mime and response.status_code in (200, 206):
            response.headers['Content-Type'] = mime
        return response


def ffmpeg_status(settings):
    """자막 입힌 MP4 내보내기를 쓸 수 있는지 확인한다.

    호출: lifespan(시작할 때 한 번, 스레드에서), GET /api/config(요청마다 다시 확인해 app.state.ffmpeg 를 갱신)
    입력: settings - Settings. ffmpeg() 가 실행 파일 경로(환경 변수 → tools/ffmpeg → PATH) 또는 None 을 준다
    출력: {'available': bool, 'reason': 화면에 보일 안내 또는 None}
          → /api/config 의 ffmpeg 로 화면에 전달되고, 렌더·MP4 일괄 다운로드가 이 값을 본다.
    왜:  자막을 영상에 입히려면 subtitles(libass) 필터가 있는 빌드여야 한다.
    주의: 예외를 밖으로 내지 않는다. 실행 실패·시간 초과(FFMPEG_CHECK_TIMEOUT_SECONDS)는 available=False 다.
          /api/config 를 부를 때마다 FFmpeg 프로세스를 한 번 띄운다.
    """
    executable = settings.ffmpeg()
    # 1) 실행 파일이 없다: MP4 내보내기만 끄고 나머지 기능은 그대로 쓴다.
    if not executable:
        return {'available': False, 'reason': '자막 삽입 MP4를 만드는 FFmpeg가 아직 없습니다. 인터넷에 연결된 상태에서 방울자막을 다시 실행하면 자동으로 받습니다.'}
    # 2) `ffmpeg -hide_banner -filters` 의 필터 목록에 subtitles 가 있는지 본다.
    #    앞뒤 공백을 붙여 ' subtitles ' 로 찾는다(이름에 subtitles 가 들어간 다른 낱말과 구분).
    #    CREATE_NO_WINDOW 는 Windows 에서 콘솔 창이 깜빡이지 않게 한다(다른 OS 에는 없는 값이라 0).
    try:
        result = subprocess.run([executable, '-hide_banner', '-filters'], capture_output=True,
                                text=True, encoding='utf-8', errors='replace',
                                timeout=FFMPEG_CHECK_TIMEOUT_SECONDS,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode or ' subtitles ' not in result.stdout:
            return {'available': False, 'reason': 'FFmpeg에 subtitles/libass 필터가 필요합니다.'}
        return {'available': True, 'reason': None}
    except (OSError, subprocess.TimeoutExpired):
        return {'available': False, 'reason': 'FFmpeg 실행에 실패했습니다. 설정 경로를 확인해주세요.'}


# ---------------------------------------------------------------------------
# 서비스 조립
# ---------------------------------------------------------------------------

def build_services(app, settings, worker, *, model_factory, analysis_factory, summary_factory,
                   summary_auto_enabled):
    """Worker 에 붙는 보조 서비스(구간 재인식·파형·목차·요약·문제)를 만들어 app.state 에 둔다.

    호출: lifespan (Store·ResetJobs·Worker 를 만든 직후, Worker 시작 전)
    입력: *_factory - 테스트가 넘기는 가짜 모델 생성기. None 이면 실제 llama.cpp 모델을 쓴다.
    출력: app.state.clip_retries·waveforms·analyses·summaries·questions (Worker 에도 같은 객체를 연결)

    텍스트 모델 공유 규칙:
      - 목차·요약 생성기를 둘 다 주지 않았으면(실제 실행) 하나의 LlamaTextModel 을 함께 쓴다.
        한 영상의 제목과 요약이 같은 Qwen 프로세스를 쓰게 해 모델을 두 번 띄우지 않는다.
      - 요약 생성기만 주었으면 목차는 SUBTITLE_ANALYSIS_MODEL 로 따로 띄운다.
      - 목차 생성기만 주었으면 요약은 SUMMARY_SPEC·SUBTITLE_SUMMARY_MODEL 로 따로 띄운다.
    자동 생성 규칙(음성 인식이 끝나면 목차·요약을 자동으로 요청할지):
      - 실제 실행(model_factory 없음)은 켠다. 인식만 가짜로 돌리는 테스트는 끈다.
      - 목차는 analysis_factory 를 주면 켠다. 요약은 summary_auto_enabled 로 직접 정할 수 있다.
      - 문제는 요약과 같은 값(summary_auto)을 쓴다.
    진단 로그(diagnostics.ErrorLog, settings.state_dir 아래):
      clip-retry-errors.jsonl(구간 다시 인식), summary-errors.jsonl(요약), question-errors.jsonl(문제)
    주의: 여기서는 객체만 만든다. LlamaTextModel 은 만들 때 llama-server 프로세스를 띄우지 않는다(process=None).
          서비스 모듈의 import 는 모두 이 함수 안에 있다(지연 import).
    """
    store = app.state.store
    # ── 구간 다시 인식·파형 ──
    from .clip_retry import ClipRetries
    app.state.clip_retries = worker.clip_retries = ClipRetries(
        store, worker, settings.state_dir / 'clip-retry-errors.jsonl')
    from .waveforms import Waveforms
    app.state.waveforms = Waveforms(settings.data / 'checkpoints')   # 체크포인트 폴더에 파형을 저장해 재사용한다

    # ── 목차 ──
    # Analyses 는 모델 객체가 아니라 "settings 를 받아 모델을 돌려주는 함수"를 받는다.
    # 아래 세 갈래가 그 함수(active_analysis_factory)를 정한다.
    from .analysis_service import Analyses
    from .analysis_model import LlamaTextModel
    from .analysis_model_spec import SUMMARY_SPEC
    shared_text_model = None
    active_analysis_factory = analysis_factory
    # 갈래 1: 실제 실행. 목차와 요약이 LlamaTextModel 하나를 함께 쓴다.
    # 갈래 2(elif): 요약만 가짜. 목차는 SUBTITLE_ANALYSIS_MODEL 환경 변수의 모델을 따로 쓴다.
    # 갈래 3(둘 다 아님): 테스트가 준 analysis_factory 를 그대로 쓴다.
    if analysis_factory is None and summary_factory is None:
        shared_text_model = LlamaTextModel(settings)
        def active_analysis_factory(_settings):
            return shared_text_model
    elif analysis_factory is None:
        def active_analysis_factory(_settings):
            return LlamaTextModel(
                    settings, model_env='SUBTITLE_ANALYSIS_MODEL')
    analyses = Analyses(store, settings, worker, active_analysis_factory,
                        auto_enabled=model_factory is None or analysis_factory is not None)
    app.state.analyses = worker.analyses = analyses

    # ── 요약 ──
    # Summaries 는 목차와 달리 모델 객체를 바로 받는다.
    #   테스트가 준 생성기 → 그 결과 / 목차와 공유하는 모델 → 같은 객체 / 그 밖 → SUMMARY_SPEC 의 요약 전용 모델
    # summary_auto: 음성 인식 뒤 요약을 자동으로 요청할지. 명시값이 없으면 실제 실행(model_factory 없음)일 때만 켠다.
    from .summary_service import Summaries
    if summary_factory:
        summary_model = summary_factory(settings)
    elif shared_text_model is not None:
        summary_model = shared_text_model
    else:
        summary_model = LlamaTextModel(settings, spec=SUMMARY_SPEC, model_env='SUBTITLE_SUMMARY_MODEL')
    if summary_auto_enabled is None:
        summary_auto = model_factory is None
    else:
        summary_auto = summary_auto_enabled
    app.state.summaries = worker.summaries = Summaries(
        store, worker, summary_model, auto_enabled=summary_auto,
        diagnostic_path=settings.summary_error_log)

    # ── 문제(요약과 같은 Qwen 을 그대로 쓴다. 생성 범위가 '문제 생성'인 묶음만 요청을 남긴다) ──
    from .question_service import Questions
    app.state.questions = worker.questions = Questions(
        store, worker, summary_model, auto_enabled=summary_auto,
        diagnostic_path=settings.summary_error_log.with_name('question-errors.jsonl'))


# ---------------------------------------------------------------------------
# 보안 검사 미들웨어
# ---------------------------------------------------------------------------

class SecurityGuard:
    """모든 HTTP 요청에 거는 보안 검사. 순수 ASGI 미들웨어다(app.add_middleware 로 가장 바깥에 등록).

    요청마다 하는 일:
      1. 인라인 스타일용 nonce 를 만든다(request.state.style_nonce → index.html·CSP).
      2. 접두사를 떼어 내는 프록시 뒤에서도 정적 파일 경로가 맞도록 root_path 를 다시 붙인다.
      3. 쓰기 요청(GET·HEAD·OPTIONS 외)은
         - Origin 이 있으면 같은 scheme·host 여야 한다(다른 사이트의 CSRF 차단, 403)
         - X-Workspace-Token 이 /api/config 가 준 토큰과 같아야 한다(403)
         - 서버 종료 중이면 종료 요청 외에는 503
      4. 응답(거절 응답 포함)에 nosniff·no-referrer·CSP 를 붙이고, /api/* 는 캐시하지 않는다(no-store).
    왜 순수 ASGI 인가: 예전에는 @app.middleware('http')(Starlette BaseHTTPMiddleware)였다. 그 아래에서는
        엔드포인트의 request.is_disconnected() 가 브라우저가 떠난 것을 보지 못해, 버려진 파형 추출이 끝까지
        돌았다(2026-11-01 측정: 미들웨어 없는 앱 1.0초, BaseHTTPMiddleware 아래 8초 동안 못 봄).
        이 클래스는 receive 를 그대로 넘기므로 끊김 신호가 엔드포인트까지 간다.
    입력: token - create_app 이 만든 작업 토큰, shutdown_requested - 종료 요청 threading.Event
    하지 않는 것: Host 헤더 검사(바로 안쪽의 TrustedHostMiddleware 가 settings.allowed_hosts 로 한다),
        업로드 크기·디스크 여유 검사(UploadGuard), 로그인(이 앱에는 사용자 계정이 없다).
    주의: 읽기 요청(SAFE_METHODS)은 토큰 없이 통과한다. 토큰 자체가 GET /api/config 로 나가기 때문이다.
          다른 사이트의 스크립트는 same-origin 정책 때문에 그 응답을 읽지 못한다(이 앱은 CORS 헤더를 내지 않는다).
    회귀 테스트: tests/test_security_guard.py
    """

    def __init__(self, app, token, shutdown_requested):
        """app - 안쪽 ASGI 앱(다음 미들웨어). 나머지는 add_middleware 의 키워드 인자로 온다."""
        self.app, self.token, self.shutdown_requested = app, token, shutdown_requested

    async def __call__(self, scope, receive, send):
        """ASGI 진입점. scope 를 고친 뒤 검사하고, 통과하면 안쪽 앱에 넘긴다.

        입력: scope·receive·send - ASGI 규약 그대로. receive 는 감싸지 않고 넘긴다(끊김 신호 보존).
        부작용: scope['state']['style_nonce'] 설정, scope['path']·['raw_path'] 에 root_path 붙이기,
                응답 시작 메시지에 보안 헤더 추가.
        """
        # http 가 아닌 scope(lifespan·websocket)는 검사 없이 그대로 넘긴다.
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        # 1) 요청마다 새 nonce(24바이트 난수의 URL 안전 문자열). index 라우트가 request.state.style_nonce 로 읽는다.
        nonce = secrets.token_urlsafe(24)
        scope.setdefault('state', {})['style_nonce'] = nonce
        # 2) root_path 보정.
        root = scope.get('root_path', '').rstrip('/')
        incoming = scope['path']
        # 접두사를 떼는 프록시는 root_path 가 /subtitle 이어도 /assets/... 를 넘길 수 있다.
        # StaticFiles 마운트는 전체 ASGI 경로가 필요하다(Uvicorn --root-path 처리와 같다).
        # 이미 접두사가 붙어 있으면 두 번 붙이지 않는다.
        if root and incoming != root and not incoming.startswith(root + '/'):
            scope['path'] = root + incoming
            if 'raw_path' in scope:
                scope['raw_path'] = quote(root, safe='/').encode('ascii') + scope['raw_path']
        # path 는 접두사를 뗀 경로다(예: root_path='/subtitle' 일 때 '/subtitle/api/config' → '/api/config').
        # 아래의 '/api/' 판정과 종료 경로 비교가 배포 접두사와 무관하게 맞는다.
        path = route_path(scope)

        # 3) 응답 헤더 붙이기. 안쪽 앱이 보낸 응답과 아래의 거절 응답이 모두 이 함수를 거친다.
        #    응답 본문 메시지(http.response.body)는 손대지 않고 그대로 보낸다(SSE·파일 스트리밍 포함).
        async def send_with_headers(message):
            if message['type'] == 'http.response.start':
                headers = MutableHeaders(scope=message)
                headers['X-Content-Type-Options'] = 'nosniff'
                headers['Referrer-Policy'] = 'no-referrer'
                headers['Content-Security-Policy'] = CONTENT_SECURITY_POLICY.format(nonce=nonce)
                if path.startswith('/api/'):
                    headers['Cache-Control'] = 'no-store'
            await send(message)

        # 4) 쓰기 요청 검사. 거절이면 안쪽 앱(Host 검사·업로드 검사·라우트)까지 가지 않고 여기서 응답한다.
        #    Request(scope) 는 헤더·URL 을 읽기 위한 것이며 본문은 읽지 않는다.
        rejection = self._rejection(Request(scope), path)
        if rejection:
            return await rejection(scope, receive, send_with_headers)
        await self.app(scope, receive, send_with_headers)

    def _rejection(self, request, path):
        """쓰기 요청이 통과하지 못하면 보낼 JSON 응답, 통과하면 None.

        입력: request - 헤더를 읽을 Request, path - root_path 를 뗀 경로
        검사 순서(앞에서 걸리면 뒤는 보지 않는다):
          1. Origin 이 다른 사이트 → 403
          2. X-Workspace-Token 불일치·없음 → 403. 서버를 다시 켠 뒤 열린 화면이 보내는 옛 토큰도 여기서 걸린다.
          3. 종료 요청 뒤의 쓰기 → 503. 종료 요청 자신(/api/server/shutdown)만 통과시켜 두 번째 클릭이
             {'stopping': True} 를 받게 한다.
        주의: 토큰 비교는 secrets.compare_digest 로 한다(걸린 시간으로 토큰을 추측하지 못하게).
              bytes 로 바꿔 비교하는 것은 compare_digest 가 ASCII 가 아닌 str 을 받지 않기 때문이다.
        """
        if request.method in SAFE_METHODS:
            return None
        if not _same_origin(request):
            return JSONResponse({'detail': '다른 사이트에서 요청할 수 없습니다.'}, status_code=403)
        sent_token = request.headers.get('x-workspace-token', '').encode('utf-8')
        if not secrets.compare_digest(sent_token, self.token.encode('utf-8')):
            return JSONResponse({'detail': '앱 화면을 새로고침한 후 다시 시도해주세요.'}, status_code=403)
        if self.shutdown_requested.is_set() and path != '/api/server/shutdown':
            return JSONResponse({'detail': '서버를 종료하고 있습니다. 다시 사용하려면 방울자막 실행 파일을 실행해주세요.'}, status_code=503)
        return None


def _same_origin(request):
    """Origin 헤더가 없거나, 이 서버와 scheme·host 가 같고 경로·쿼리가 없으면 True.

    호출: SecurityGuard._rejection (쓰기 요청만)
    비교 대상: Origin 의 scheme ↔ request.url.scheme, Origin 의 netloc(host:port) ↔ Host 헤더 문자열.
        예) Host 'localhost:8000' 일 때 Origin 'http://localhost:8000' 은 통과,
            'http://127.0.0.1:8000'(이름이 다름)·'http://localhost:8000/'(경로 있음)·'null' 은 거절.
    왜 Origin 이 없으면 통과인가: 브라우저가 아닌 호출(테스트·스크립트)은 Origin 을 보내지 않는다.
        이런 호출은 뒤의 작업 토큰 검사로 막는다.
    주의: 역방향 프록시 뒤에서는 프록시가 넘긴 scheme(X-Forwarded-Proto)을 서버가 믿어야 https 가 맞는다
          (ENGINEERING 3.1 배포 설명). urlsplit 이 못 읽는 Origin(ValueError)은 거절한다.
    """
    origin = request.headers.get('origin')
    try:
        parsed = urlsplit(origin) if origin else None
        return not parsed or (parsed.scheme == request.url.scheme
                              and parsed.netloc == request.headers.get('host')
                              and not parsed.path and not parsed.query and not parsed.fragment)
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# 앱 생성
# ---------------------------------------------------------------------------

def create_app(settings=None, model_factory=None, analysis_factory=None, shutdown_callback=None,
               summary_auto_enabled=None, summary_factory=None, waveform_backfill=False):
    """FastAPI 앱 하나를 만든다. 서비스는 서버가 시작될 때(lifespan) 만들어진다.

    입력: settings - 없으면 환경 변수로 Settings() 를 만든다
          model_factory·analysis_factory·summary_factory - 테스트용 가짜 모델 생성기
          shutdown_callback - 화면의 '서버 종료'가 부를 함수(run_windows.py 가 넘긴다).
                              None 이면 종료 버튼을 503 으로 거절한다
          summary_auto_enabled - 요약 자동 생성을 강제로 켜거나 끈다(None 이면 build_services 규칙)
          waveform_backfill - 저장본 없는 영상의 파형을 미리 만든다(run_windows.py 만 켠다. 테스트 서버는 끈 채 둔다)
    실패: root_path 가 안전한 URL 접두사가 아니면 ValueError
    출력: FastAPI 앱. app.state 에 붙는 것:
          create_app 에서 - shutdown_requested
          lifespan 에서   - store, worker, clip_retries, waveforms, analyses, summaries, questions, ffmpeg,
                            batch_downloads, resetter (라우트 모듈은 app.state.<이름> 으로 꺼내 쓴다)
    조립 순서: 1) 설정 검증 → 2) 앱 전체가 공유하는 값(토큰·지문·잠금·종료 신호·사전) → 3) lifespan 정의
               → 4) FastAPI 생성 → 5) 목차 라우트·미들웨어 → 6) 예외 처리기 → 7) 공통 라우트
               → 8) 영역별 라우트 → 9) GET / 와 /assets
    주의: 이 함수는 가볍다. DB 를 열거나 스레드를 띄우지 않는다(lifespan 이 한다).
          단 KoreanReview 는 여기서 만든다.
    """
    # ── 1. 설정 검증 ──
    # root_path 는 index 라우트가 <base href> 로 HTML 에 넣고 SecurityGuard 가 경로에 붙이는 값이다.
    # 정규식을 통과해도 '/a/../b' 처럼 '.'·'..' 인 부분이 있으면 거절한다.
    settings = settings or Settings()
    if settings.root_path and (not ROOT_PATH_PATTERN.fullmatch(settings.root_path)
                               or any(part in ('.', '..') for part in settings.root_path.split('/'))):
        raise ValueError('SUBTITLE_ROOT_PATH must be a safe absolute URL prefix, e.g. /subtitle')
    # ── 2. 앱 전체가 공유하는 값 ──
    # 작업 토큰: 32바이트 난수. GET /api/config 로 화면에 주고, 쓰기 요청의 X-Workspace-Token 과 비교한다.
    # 메모리에만 있고 디스크에 쓰지 않는다. 서버를 다시 켜면 바뀐다.
    token = secrets.token_urlsafe(32)
    started_version = code_version()   # 이 서버가 실행 중인 코드의 지문(code_version.py)
    # 업로드·시작·중지·저장처럼 상태를 바꾸는 요청을 한 줄로 세우는 앱 전체 잠금.
    control = threading.Lock()
    # 종료 요청 신호. shutdown_server 가 켜고, SecurityGuard(쓰기 503)·/api/config·일부 라우트가 읽는다.
    shutdown_requested = threading.Event()
    # 용어 사전(환경 변수 SUBTITLE_TERM_DICTIONARY 의 경로, 없으면 None)과 사전 학습. video_routes 가 쓴다.
    korean_review = KoreanReview(os.getenv('SUBTITLE_TERM_DICTIONARY'))
    dictionary_learning = DictionaryLearning(korean_review)

    # ── 3. lifespan 정의 ── 서버가 시작·종료될 때 FastAPI 가 부른다(create_app 에서는 정의만 한다).
    @asynccontextmanager
    async def lifespan(app):
        """서버 시작부터 종료까지 서비스를 만들고 닫는다.

        만드는 순서와 의존 관계 (화살표 = "앞의 것을 받아 만든다"):

            instance_lock(data)                       같은 데이터 폴더의 두 번째 프로세스 차단
              └─ Store(workspace.sqlite3)             스키마 생성·마이그레이션
                   ├─ store.relocate_media()          작업 폴더를 옮겼으면 영상·렌더 경로를 새 위치로
                   ├─ ResetJobs(store) .recover()     중단된 작업 초기화를 먼저 마무리
                   ├─ store.recover()                 처리 중이던 작업을 stopped/failed 로 정리
                   ├─ remove_orphan_uploads()         받다가 죽어 DB 행 없이 남은 업로드 폴더 삭제
                   └─ Worker(store)                   단일 처리 스레드(아직 시작 안 함)
                        ├─ ClipRetries(store, worker) 구간 다시 인식
                        ├─ Waveforms()                파형 계산(Worker 와 독립)
                        ├─ Analyses(store, worker)    목차 ─┐ 텍스트 모델(Qwen)을 함께 쓸 수 있다
                        ├─ Summaries(store, worker)   요약 ─┤
                        └─ Questions(store, worker)   문제 ─┘ (요약과 같은 모델 객체)
            ffmpeg_status()                           MP4 내보내기 가능 여부
            worker.start() → analyses.recover() → summaries.recover() → questions.recover()
            BatchDownloads(store, worker)             일괄 다운로드(ResetJobs 에도 연결)
            waveforms.start_backfill()                waveform_backfill=True 일 때만

        닫는 순서: Waveforms → BatchDownloads → Worker(목차·요약·문제 포함, 스레드 종료까지 대기)
                  → 인스턴스 잠금 해제. 만들다 실패해도 이미 만든 것만 닫는다.
        왜 이 순서인가:
          - 잠금이 가장 먼저다. 두 번째 프로세스가 아래의 복구(recover)를 실행하면 첫 프로세스의 처리 중
            작업을 중단된 것으로 바꾼다(instance_lock.py). 잠금 실패(RuntimeError)는 서버 시작 실패가 된다.
          - 복구는 Worker 를 만들기 전에 끝낸다. Worker 가 큐를 보기 전에 DB 상태가 정리되어 있어야 한다.
          - recover() 들은 worker.start() 뒤에 부른다. 남은 요청을 Worker 큐에 넣는 일이기 때문이다.
        주의: 동기 함수 중 오래 걸릴 수 있는 것(ffmpeg_status, downloads.close, worker.close)은
              asyncio.to_thread 로 돌려 이벤트 루프를 막지 않는다. worker.close 는 스레드가 끝날 때까지 기다린다.
        """
        # data 폴더는 잠금 파일(instance.lock)을 열기 전에 있어야 한다.
        settings.data.mkdir(parents=True, exist_ok=True)
        with instance_lock(settings.data):
            # finally 가 "만들어진 것만" 닫도록 None 으로 시작한다.
            worker = None
            downloads = None
            try:
                # ── 1. 저장소와 복구 ──
                settings.uploads.mkdir(parents=True, exist_ok=True)
                settings.outputs.mkdir(parents=True, exist_ok=True)
                store = Store(settings.data / 'workspace.sqlite3')
                store.relocate_media(settings.uploads, settings.outputs)
                from .reset_jobs import ResetJobs
                resetter = ResetJobs(store, settings)
                resetter.recover()
                store.recover()
                # 지우지 않을 영상 ID 집합을 넘긴다. 그 밖의 업로드 폴더가 지울 대상이다.
                # 주의: store.waveform_jobs() 는 자막 파일(.srt·.smi·.vtt) 작업을 빼고 돌려준다. 그래서 이 집합에는
                #       DB 에 있는 자막 파일 작업의 ID 가 들어가지 않고, 그 업로드 폴더도 지울 대상이 된다.
                from .upload_storage import remove_orphan_uploads
                remove_orphan_uploads(settings.uploads, {job['id'] for job in store.waveform_jobs()})
                # ── 2. Worker 와 보조 서비스 ──
                # model_factory 는 테스트용 가짜 Whisper 생성기다. None 이면 Worker 가 실제 모델을 쓴다.
                worker = Worker(store, settings, model_factory)
                app.state.store, app.state.worker = store, worker
                build_services(app, settings, worker, model_factory=model_factory,
                               analysis_factory=analysis_factory, summary_factory=summary_factory,
                               summary_auto_enabled=summary_auto_enabled)
                app.state.ffmpeg = await asyncio.to_thread(ffmpeg_status, settings)
                # ── 3. 시작과 남은 요청 복구 ──
                # 스레드를 띄운 뒤, 지난 실행에서 끝내지 못한 목차·요약·문제 요청을 다시 큐에 넣는다.
                worker.start()
                app.state.analyses.recover()
                worker.summaries.recover()
                worker.questions.recover()
                # ── 4. 일괄 다운로드와 작업 초기화 연결 ──
                # ResetJobs 는 복구 때문에 먼저 만들었으므로, 뒤에 생긴 downloads·waveforms 를 속성으로 이어 준다.
                downloads = BatchDownloads(store, settings, worker)
                app.state.batch_downloads = downloads
                resetter.downloads = downloads
                resetter.waveforms = app.state.waveforms
                app.state.resetter = resetter
                # 저장본 없는 영상의 파형을 미리 만드는 스레드. store.waveform_jobs 는 함수째 넘긴다(주기적으로 다시 부른다).
                if waveform_backfill:
                    app.state.waveforms.start_backfill(store.waveform_jobs)
                # 여기서 서버가 요청을 받기 시작한다. 종료 신호가 오면 yield 뒤(finally)로 이어진다.
                yield
            finally:
                # 정리. build_services 전에 실패했으면 app.state.waveforms 가 없으므로 hasattr 로 확인한다.
                # 텍스트 모델(목차·요약·문제)은 worker.close 가 닫는다.
                if hasattr(app.state, 'waveforms'):
                    app.state.waveforms.close()
                if downloads:
                    await asyncio.to_thread(downloads.close)
                if worker:
                    await asyncio.to_thread(worker.close)

    # ── 4. FastAPI 생성 ──
    # 자동 문서(/docs, /redoc, /openapi.json)는 끈다. 화면만 쓰는 API 다.
    app = FastAPI(title='AI 자막 워크스페이스', lifespan=lifespan, root_path=settings.root_path,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.shutdown_requested = shutdown_requested

    # ── 5. 목차·요약 라우트와 미들웨어 (마지막에 등록한 SecurityGuard 가 가장 바깥에서 먼저 실행된다) ──
    # 목차 라우트(register_analysis_routes)가 모든 라우트 중 가장 먼저 등록된다(등록 순서 고정).
    # 미들웨어 실행 순서(바깥 → 안):
    #   SecurityGuard         nonce·root_path·Origin·토큰·종료 중 검사, 보안 헤더
    #   TrustedHostMiddleware Host 헤더가 settings.allowed_hosts(SUBTITLE_ALLOWED_HOSTS)에 없으면 400.
    #                         DNS 재바인딩으로 다른 이름을 이 서버에 붙이는 공격을 막는다.
    #   UploadGuard           업로드 요청의 크기·디스크 여유 검사(upload_guard.py)
    # 그래서 TrustedHost·UploadGuard 의 거절 응답에도 SecurityGuard 의 보안 헤더가 붙는다.
    from .analysis_routes import register_analysis_routes
    register_analysis_routes(app)
    app.add_middleware(UploadGuard, settings=settings)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(settings.allowed_hosts))
    app.add_middleware(SecurityGuard, token=token, shutdown_requested=shutdown_requested)

    # ── 6. 예외 처리기 ──
    # DomainError: 앱이 의도해 던진 오류. 문구(detail)와 상태 코드(exc.status)를 그대로 화면에 보낸다.
    # 그 밖의 예외: 내용을 화면에 보이지 않는다. 로그에는 describe() 로 예외 종류와 호출 위치만 남긴다
    #   (예외 문구에는 자막·파일 이름이 섞일 수 있다. diagnostics.py).
    @app.exception_handler(DomainError)
    async def domain_handler(request, exc):
        body = {'detail': str(exc)}
        if getattr(exc, 'code', None):
            body['code'] = exc.code   # 화면이 문구가 아니라 코드로 분기한다(예: CHECKPOINT_RESTART_REQUIRED)
        return JSONResponse(body, status_code=exc.status)

    @app.exception_handler(Exception)
    async def unexpected(request, exc):
        logging.error('API operation failed (%s)', describe(exc))
        return JSONResponse({'detail': '요청을 처리하지 못했습니다. 디스크 공간·파일 권한·앱 상태를 확인해주세요.'}, status_code=500)

    # ── 7. 앱 공통 라우트 ──
    @app.get('/api/config')
    def config():
        """화면이 처음 불러오는 설정: 작업 토큰, 기능 목록, 모델 선택지, 용량 제한, FFmpeg 상태.

        호출: 화면(처음 열 때, 쓰기 요청이 403 을 받아 토큰을 다시 받을 때), 실행기 run_windows.py
              (이미 떠 있는 서버의 code_version·busy 를 보고 서버를 다시 쓸지·교체할지 정한다)
        출력 필드:
          token                X-Workspace-Token 으로 돌려보낼 작업 토큰
          capabilities         서버 기능 표시(1 = 지원). server_shutdown 은 shutdown_callback 이 있을 때만 1
          code_version         서버가 시작할 때의 코드 지문(16자리)
          restart_required     디스크의 코드 지문이 시작 때와 다르면 true
          busy                 처리·생성·다운로드가 진행·대기 중이면 true
          shutdown_requested   종료 요청을 받았으면 true
          worker               Worker.health()
          models·default_model 음성 인식 모델 선택지(available = 로컬 파일이 모두 있음)와 기본값
          ffmpeg               ffmpeg_status() 결과
          max_file_bytes·max_files·upload_max_bytes·upload_reserve_bytes  업로드 제한(바이트·개)
          extensions           올릴 수 있는 확장자(정렬된 목록)
          batch_download       {'max_bytes', 'ttl_seconds'}
        주의: 읽기 요청이라 토큰 없이 응답한다(SecurityGuard 설명). 요청마다 FFmpeg 확인·모델 파일 확인·
              코드 지문 계산(backend/app 의 .py 전부 읽기)을 다시 한다.
        """
        app.state.ffmpeg = ffmpeg_status(settings)
        # 모델 선택지: config.ACTIVE_MODELS 순서(small·medium·turbo). available 이 False 면 화면이 시작을 막는다.
        models = [{'id': model, 'label': MODEL_LABELS[model], 'repo_id': MODEL_REPOS[model],
                   'description': MODEL_DESCRIPTIONS[model],
                   'available': settings.model_path(model) is not None}
                  for model in ACTIVE_MODELS]
        # 화면이 기능을 켜기 전에 확인하는 서버 기능 표시(1 = 지원).
        capabilities = {'structural_editing': 1, 'subtitle_reflow': 1, 'clip_retry': 1,
                        'batch_stop_restart': 1, 'checkpoint_control': 1, 'batch_reset': 1,
                        'batch_history': 1, 'server_shutdown': int(shutdown_callback is not None),
                        'live_preview': 1}
        # 서버를 켠 뒤 코드가 바뀌었는가(git pull 등). 화면은 다시 실행 안내를, 실행기는 서버 교체를 판단한다.
        # 파일을 읽다 실패하면(OSError: 업데이트 도중 등) 바뀌지 않은 것으로 본다.
        try:
            restart_required = code_version() != started_version
        except OSError:
            restart_required = False
        # 진행 중 작업이 있는가(History.busy 와 같은 기준). 읽지 못하면 처리 중으로 보아 실행기가 서버를 끄지 않게 한다.
        try:
            with app.state.store.connection() as db:
                busy = bool(History.busy(db, **runtime_busy(app)))
        except Exception as exc:
            logging.error('Busy check failed (%s)', describe(exc))
            busy = True
        return {'token': token, 'capabilities': capabilities,
                'code_version': started_version, 'restart_required': restart_required, 'busy': busy,
                'shutdown_requested': shutdown_requested.is_set(),
                'worker': app.state.worker.health(), 'models': models,
                'default_model': DEFAULT_MODEL,
                'ffmpeg': app.state.ffmpeg, 'max_file_bytes': settings.max_file_bytes,
                'max_files': settings.max_files, 'extensions': sorted(EXTENSIONS),
                'upload_max_bytes': settings.upload_max_bytes,
                'upload_reserve_bytes': settings.upload_reserve_bytes,
                'batch_download': {'max_bytes': settings.batch_max_bytes,
                                   'ttl_seconds': settings.batch_ttl_seconds}}

    @app.post('/api/server/shutdown')
    def shutdown_server(request: Request):
        """화면의 '서버 종료'. 현재 PC(loopback)에서 온 요청만 받고, 한 번만 처리한다.

        출력: 처음이면 202 {'stopping': True} 를 보낸 뒤 shutdown_callback 을 부른다(BackgroundTask).
              이미 종료 중이면 200 {'stopping': True} 만 돌려주고 콜백을 다시 부르지 않는다.
        실패: loopback 이 아닌 주소 → 403, shutdown_callback 없이 띄운 서버 → 503 (DomainError)
        부작용: shutdown_requested 를 켠다(이후 다른 쓰기 요청은 SecurityGuard 가 503). Worker.stop() 으로
                실행 중인 묶음을 일시중지로 남기고, 파형 계산을 닫는다. 나머지 정리는 lifespan 의 finally 가 한다.
        주의: loopback 인지는 request.client.host 로 본다(ENGINEERING 3.2). 주소가 IP 모양이 아니거나
              client 가 없으면 현재 PC 가 아닌 것으로 본다.
              control 잠금 안에서 신호를 켜므로 동시에 온 두 요청 중 하나만 콜백을 예약한다.
        """
        try:
            local = request.client and ipaddress.ip_address(request.client.host).is_loopback
        except ValueError:
            local = False
        if not local:
            raise DomainError('현재 PC에서만 서버를 종료할 수 있습니다.', 403)
        if shutdown_callback is None:
            raise DomainError('이 실행 방식에서는 실행 창에서 서버를 종료해주세요.', 503)
        with control:
            if shutdown_requested.is_set():
                return {'stopping': True}
            shutdown_requested.set()
            app.state.worker.stop()   # 실행 중인 묶음은 일시중지로 남겨 다음 실행에서 재시작할 수 있게
            app.state.waveforms.close()
        # 먼저 202 로 응답한 뒤에 Uvicorn 에게 연결 정리와 lifespan 종료를 맡긴다.
        return JSONResponse({'stopping': True}, status_code=202,
                            background=BackgroundTask(shutdown_callback))

    # ── 8. 영역별 라우트 (등록 순서 고정) ──
    #   batch_download_routes  /api/batches/{id}/download-plan·downloads, /api/batch-downloads/*
    #   batch_routes           /api/batches, /api/batches/{id}, .../events(SSE 진행 상황)
    #   history                /api/history(작업 기록 목록·휴지통)
    #   upload_routes          /api/uploads, /api/batches/{id}/start·output-stage·stop·reset·restart, /api/videos/{id}/retry
    #   video_routes           /api/videos/{id}/subtitles·waveform·clip-retry·reflow·review·download·preview·render 등
    # control 을 받는 모듈은 상태를 바꾸는 라우트를 그 잠금으로 직렬화한다.
    register_batch_download_routes(app, control=control, shutdown_requested=shutdown_requested)
    register_batch_routes(app, shutdown_requested=shutdown_requested)
    register_history_routes(app, control=control)
    register_upload_routes(app, settings=settings, control=control, model_factory=model_factory)
    register_video_routes(app, settings=settings, control=control, korean_review=korean_review,
                          dictionary_learning=dictionary_learning)

    @app.get('/')
    def index(request: Request):
        """frontend/index.html 에 <base href> 와 스타일 nonce 를 채워 보낸다.

        바꾸는 두 곳:
          '__WAVE_STYLE_NONCE__'  → 이 요청의 nonce(SecurityGuard 가 만든 request.state.style_nonce).
                                    index.html 의 <meta name="wave-style-nonce"> 에 들어가고, 같은 값이 CSP 헤더에 실린다.
          '<base href="/">'       → '<base href="{root_path}/">'. 화면의 상대 주소(assets/…, api/…)가
                                    역방향 프록시 접두사 아래에서도 맞게 된다.
        주의: nonce 가 요청마다 달라지므로 캐시하지 않는다(no-store). index.html 은 요청마다 디스크에서 읽는다.
        """
        # 접두사는 ASGI 설정·마운트에서만 오고, 임의의 전달 헤더에서는 받지 않는다.
        # 운영자가 준 값이어도 HTML 에 넣기 전에 이스케이프한다.
        root = request.scope.get('root_path', '').rstrip('/')
        base = html.escape(quote(root, safe='/') + '/', quote=True)
        document = (FRONTEND / 'index.html').read_text(encoding='utf-8')
        document = document.replace('__WAVE_STYLE_NONCE__', request.state.style_nonce)
        return HTMLResponse(document.replace('<base href="/">', f'<base href="{base}">'),
                            headers={'Cache-Control': 'no-store'})

    # ── 9. 정적 파일 ── 라우트를 모두 등록한 뒤 마지막에 붙인다. frontend/ 의 파일이 /assets/<이름> 으로 나간다.
    app.mount('/assets', LocalStaticFiles(directory=FRONTEND), name='assets')
    return app


# 기본 앱. 환경 변수로 만든 Settings 를 쓰고, shutdown_callback 이 없어 화면의 '서버 종료'는 503 이다.
# 이 줄은 모듈을 import 하는 순간 실행된다(테스트가 create_app 만 가져와도 마찬가지다). 서비스는 lifespan 전까지 생기지 않는다.
app = create_app()
