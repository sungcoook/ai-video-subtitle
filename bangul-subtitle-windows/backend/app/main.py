"""
main.py - FastAPI 앱을 조립한다: 서비스 생성, 보안 검사, 라우트 등록, 정적 화면 제공.

전체 흐름에서의 위치:
  run_windows.py(방울자막 실행.bat) → uvicorn 이 create_app() 이 만든 app 을 띄운다.
  브라우저가 GET / 로 frontend/index.html 을 받고, 화면은 /api/* 를 부른다.
  서버가 시작되면 lifespan 이 DB·Worker·목차·요약 서비스를 만들고, 끝나면 역순으로 닫는다.

담는 것:
  1. lifespan: 인스턴스 잠금 → 서비스 생성·복구 → Worker 시작 → (서비스) → 정리
  2. SecurityGuard: 모든 요청의 Origin·작업 토큰·종료 중 검사와 보안 헤더(CSP nonce). 순수 ASGI 미들웨어
  3. 앱 공통 라우트(/api/config, /api/server/shutdown, /)와 다른 모듈의 register_*_routes 호출
  4. LocalStaticFiles: /assets 정적 파일의 MIME·캐시 헤더

주의 (바꾸면 안 되는 것):
  - 라우트 등록 순서는 tests/test_behavior_baseline.py 가 전체 목록으로 비교한다.
    create_app 안의 register_* 호출 순서를 바꾸지 않는다.
  - 작업 토큰·same-origin·Host 검사·CSP 는 보안 경계다(docs/SECURITY_INTEGRITY.md).

의존: config, store, worker, errors, api_models, instance_lock, upload_guard,
      upload_routes, video_routes, batch_routes, batch_download_routes, history, analysis_routes,
      korean_review, dictionary_learning, batch_download (+ lifespan 안의 지연 import)
"""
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
from pathlib import Path, PurePosixPath
from urllib.parse import quote, urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask
from starlette.datastructures import MutableHeaders
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .diagnostics import describe
from .batch_download import BatchDownloads
from .batch_download_routes import register_batch_download_routes
from .batch_routes import register_batch_routes
from .config import ACTIVE_MODELS, DEFAULT_MODEL, MODEL_DESCRIPTIONS, MODEL_LABELS, MODEL_REPOS, Settings
from .dictionary_learning import DictionaryLearning
from .errors import DomainError
from .code_version import code_version
from .history import History, register_history_routes, runtime_busy
from .instance_lock import instance_lock
from .korean_review import KoreanReview
from .store import Store
from .upload_guard import UploadGuard, route_path
from .upload_routes import EXTENSIONS, register_upload_routes
from .video_routes import register_video_routes
from .worker import Worker

__all__ = ['app', 'create_app']

FRONTEND = Path(__file__).resolve().parents[2] / 'frontend'

# 응답마다 붙이는 Content-Security-Policy. {nonce} 자리에 요청마다 새로 만든 값이 들어간다.
# 스크립트는 같은 출처만, 인라인 스타일은 nonce 가 맞는 것만(WaveSurfer Shadow DOM 스타일) 허용한다.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'nonce-{nonce}'; "
    "img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; "
    "base-uri 'self'; form-action 'self'"
)
# 토큰·Origin 검사를 하지 않는 읽기 전용 메서드.
SAFE_METHODS = ('GET', 'HEAD', 'OPTIONS')
# root_path(역방향 프록시 접두사)로 허용하는 모양: /a, /a/b ... (각 부분은 URL 안전 문자만)
ROOT_PATH_PATTERN = re.compile(r'(?:/[A-Za-z0-9._~-]+)+')
# FFmpeg 필터 목록 확인의 시간 제한(초). 경험적으로 정한 값이다.
FFMPEG_CHECK_TIMEOUT_SECONDS = 15

# 정적 파일 MIME. Windows 레지스트리의 확장자 연결에 따라 .js 가 text/plain 으로 나가는 것을 막는다.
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
    """/assets 정적 파일. OS 와 무관한 MIME 을 쓰고, 매번 서버에 바뀌었는지 묻게(no-cache) 한다."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers['Cache-Control'] = 'no-cache'
        mime = STATIC_MIME_TYPES.get(PurePosixPath(path).suffix.lower())
        if mime and response.status_code in (200, 206):
            response.headers['Content-Type'] = mime
        return response


def ffmpeg_status(settings):
    """자막 입힌 MP4 내보내기를 쓸 수 있는지 확인한다.

    출력: {'available': bool, 'reason': 화면에 보일 안내 또는 None}
          → /api/config 의 ffmpeg 로 화면에 전달되고, 렌더·MP4 일괄 다운로드가 이 값을 본다.
    왜:  자막을 영상에 입히려면 subtitles(libass) 필터가 있는 빌드여야 한다.
    """
    executable = settings.ffmpeg()
    if not executable:
        return {'available': False, 'reason': '자막 삽입 MP4를 만드는 FFmpeg가 아직 없습니다. 인터넷에 연결된 상태에서 방울자막을 다시 실행하면 자동으로 받습니다.'}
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
    """Worker 에 붙는 보조 서비스(구간 재인식·파형·목차·요약)를 만들어 app.state 에 둔다.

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
    """
    store = app.state.store
    from .clip_retry import ClipRetries
    app.state.clip_retries = worker.clip_retries = ClipRetries(
        store, worker, settings.state_dir / 'clip-retry-errors.jsonl')
    from .waveforms import Waveforms
    app.state.waveforms = Waveforms(settings.data / 'checkpoints')   # 체크포인트 폴더에 파형을 저장해 재사용한다

    # ── 목차 ──
    from .analysis_service import Analyses
    from .analysis_model import LlamaTextModel
    from .analysis_model_spec import SUMMARY_SPEC
    shared_text_model = None
    active_analysis_factory = analysis_factory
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
    """

    def __init__(self, app, token, shutdown_requested):
        self.app, self.token, self.shutdown_requested = app, token, shutdown_requested

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        nonce = secrets.token_urlsafe(24)
        scope.setdefault('state', {})['style_nonce'] = nonce
        root = scope.get('root_path', '').rstrip('/')
        incoming = scope['path']
        # 접두사를 떼는 프록시는 root_path 가 /subtitle 이어도 /assets/... 를 넘길 수 있다.
        # StaticFiles 마운트는 전체 ASGI 경로가 필요하다(Uvicorn --root-path 처리와 같다).
        # 이미 접두사가 붙어 있으면 두 번 붙이지 않는다.
        if root and incoming != root and not incoming.startswith(root + '/'):
            scope['path'] = root + incoming
            if 'raw_path' in scope:
                scope['raw_path'] = quote(root, safe='/').encode('ascii') + scope['raw_path']
        path = route_path(scope)

        async def send_with_headers(message):
            if message['type'] == 'http.response.start':
                headers = MutableHeaders(scope=message)
                headers['X-Content-Type-Options'] = 'nosniff'
                headers['Referrer-Policy'] = 'no-referrer'
                headers['Content-Security-Policy'] = CONTENT_SECURITY_POLICY.format(nonce=nonce)
                if path.startswith('/api/'):
                    headers['Cache-Control'] = 'no-store'
            await send(message)

        rejection = self._rejection(Request(scope), path)
        if rejection:
            return await rejection(scope, receive, send_with_headers)
        await self.app(scope, receive, send_with_headers)

    def _rejection(self, request, path):
        """쓰기 요청이 통과하지 못하면 보낼 JSON 응답, 통과하면 None."""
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
    """Origin 헤더가 없거나, 이 서버와 scheme·host 가 같고 경로·쿼리가 없으면 True."""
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
    """
    settings = settings or Settings()
    if settings.root_path and (not ROOT_PATH_PATTERN.fullmatch(settings.root_path)
                               or any(part in ('.', '..') for part in settings.root_path.split('/'))):
        raise ValueError('SUBTITLE_ROOT_PATH must be a safe absolute URL prefix, e.g. /subtitle')
    token = secrets.token_urlsafe(32)
    started_version = code_version()   # 이 서버가 실행 중인 코드의 지문(code_version.py)
    # 업로드·시작·중지·저장처럼 상태를 바꾸는 요청을 한 줄로 세우는 앱 전체 잠금.
    control = threading.Lock()
    shutdown_requested = threading.Event()
    korean_review = KoreanReview(os.getenv('SUBTITLE_TERM_DICTIONARY'))
    dictionary_learning = DictionaryLearning(korean_review)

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
                        └─ Summaries(store, worker)   요약 ─┘
            ffmpeg_status()                           MP4 내보내기 가능 여부
            worker.start() → analyses.recover() → summaries.recover()
            BatchDownloads(store, worker)             일괄 다운로드(ResetJobs 에도 연결)

        닫는 순서: Waveforms → BatchDownloads → Worker(목차·요약 포함, 스레드 종료까지 대기)
                  → 인스턴스 잠금 해제. 만들다 실패해도 이미 만든 것만 닫는다.
        """
        settings.data.mkdir(parents=True, exist_ok=True)
        with instance_lock(settings.data):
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
                from .upload_storage import remove_orphan_uploads
                remove_orphan_uploads(settings.uploads, {job['id'] for job in store.waveform_jobs()})
                # ── 2. Worker 와 보조 서비스 ──
                worker = Worker(store, settings, model_factory)
                app.state.store, app.state.worker = store, worker
                build_services(app, settings, worker, model_factory=model_factory,
                               analysis_factory=analysis_factory, summary_factory=summary_factory,
                               summary_auto_enabled=summary_auto_enabled)
                app.state.ffmpeg = await asyncio.to_thread(ffmpeg_status, settings)
                # ── 3. 시작과 남은 요청 복구 ──
                worker.start()
                app.state.analyses.recover()
                worker.summaries.recover()
                worker.questions.recover()
                downloads = BatchDownloads(store, settings, worker)
                app.state.batch_downloads = downloads
                resetter.downloads = downloads
                resetter.waveforms = app.state.waveforms
                app.state.resetter = resetter
                if waveform_backfill:
                    app.state.waveforms.start_backfill(store.waveform_jobs)
                yield
            finally:
                if hasattr(app.state, 'waveforms'):
                    app.state.waveforms.close()
                if downloads:
                    await asyncio.to_thread(downloads.close)
                if worker:
                    await asyncio.to_thread(worker.close)

    app = FastAPI(title='AI 자막 워크스페이스', lifespan=lifespan, root_path=settings.root_path,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.shutdown_requested = shutdown_requested

    # ── 미들웨어 (마지막에 등록한 SecurityGuard 가 가장 바깥에서 먼저 실행된다) ──
    from .analysis_routes import register_analysis_routes
    register_analysis_routes(app)
    app.add_middleware(UploadGuard, settings=settings)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(settings.allowed_hosts))
    app.add_middleware(SecurityGuard, token=token, shutdown_requested=shutdown_requested)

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

    # ── 앱 공통 라우트 ──
    @app.get('/api/config')
    def config():
        """화면이 처음 불러오는 설정: 작업 토큰, 기능 목록, 모델 선택지, 용량 제한, FFmpeg 상태."""
        app.state.ffmpeg = ffmpeg_status(settings)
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
        """화면의 '서버 종료'. 현재 PC(loopback)에서 온 요청만 받고, 한 번만 처리한다."""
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

    # ── 영역별 라우트 (등록 순서 고정) ──
    register_batch_download_routes(app, control=control, shutdown_requested=shutdown_requested)
    register_batch_routes(app, shutdown_requested=shutdown_requested)
    register_history_routes(app, control=control)
    register_upload_routes(app, settings=settings, control=control, model_factory=model_factory)
    register_video_routes(app, settings=settings, control=control, korean_review=korean_review,
                          dictionary_learning=dictionary_learning)

    @app.get('/')
    def index(request: Request):
        """frontend/index.html 에 <base href> 와 스타일 nonce 를 채워 보낸다."""
        # 접두사는 ASGI 설정·마운트에서만 오고, 임의의 전달 헤더에서는 받지 않는다.
        # 운영자가 준 값이어도 HTML 에 넣기 전에 이스케이프한다.
        root = request.scope.get('root_path', '').rstrip('/')
        base = html.escape(quote(root, safe='/') + '/', quote=True)
        document = (FRONTEND / 'index.html').read_text(encoding='utf-8')
        document = document.replace('__WAVE_STYLE_NONCE__', request.state.style_nonce)
        return HTMLResponse(document.replace('<base href="/">', f'<base href="{base}">'),
                            headers={'Cache-Control': 'no-store'})

    app.mount('/assets', LocalStaticFiles(directory=FRONTEND), name='assets')
    return app


app = create_app()
