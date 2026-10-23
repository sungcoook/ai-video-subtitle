import asyncio
import hashlib
import html
import ipaddress
import json
import logging
import os
import secrets
import subprocess
import threading
import uuid
from contextlib import asynccontextmanager
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit, quote
from typing import Literal

import re
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.background import BackgroundTask

from .config import Settings, MODEL_REPOS, MODEL_DESCRIPTIONS, MODEL_LABELS, DEFAULT_MODEL
from .errors import DomainError
from .store import Store, export_text, safe_relative, preview_labels
from .worker import Worker
from .batch_download import BatchDownloads
from .korean_review import KoreanReview
from .dictionary_learning import DictionaryLearning
from .upload_guard import UploadGuard, UploadLimit, check_space, route_path
from .upload_storage import UploadStorage
from .media_probe import probe

EXTENSIONS = {'.mp4', '.mov', '.mkv', '.avi', '.webm'}


class LocalStaticFiles(StaticFiles):
    """OS-independent asset MIME and conditional cache revalidation."""
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers['Cache-Control'] = 'no-cache'
        mime = {'.css': 'text/css; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
                '.woff2': 'font/woff2', '.png': 'image/png', '.svg': 'image/svg+xml'}.get(PurePosixPath(path).suffix.lower())
        if mime and response.status_code in (200, 206):
            response.headers['Content-Type'] = mime
        return response


class StartBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    model: Literal['turbo'] = 'turbo'
    interval_seconds: float | None = Field(default=None, ge=1, le=60, allow_inf_nan=False, strict=True)
    segmentation_mode: Literal['adaptive', 'sentence', 'auto', 'time'] | None = None


class RestartBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    allow_from_beginning: bool = False


class ResetBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    plan_key: str = Field(min_length=64,max_length=64)
    confirm: Literal[True]


class Change(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str
    text: str = Field(max_length=10000)


class SegmentEdit(Change):
    start: float = Field(ge=0, allow_inf_nan=False, strict=True)
    end: float = Field(gt=0, allow_inf_nan=False, strict=True)
    source_ids: list[str] = Field(max_length=100000)


class SaveBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(ge=0)
    changes: list[Change] = Field(max_length=100000)
    segments: list[SegmentEdit] | None = Field(default=None, min_length=1, max_length=100000)


class RenderBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(ge=0)


class ReviewChange(Change):
    text: str = Field(max_length=1000)


class ReviewBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(ge=0)
    segments: list[ReviewChange] = Field(min_length=1, max_length=8)


class DictionaryPair(BaseModel):
    model_config = ConfigDict(extra='forbid')
    incorrect: str = Field(min_length=1,max_length=100)
    correct: str = Field(min_length=1,max_length=100)


class DictionaryCandidatesBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(ge=1)
    excluded_pairs: list[DictionaryPair] = Field(default_factory=list,max_length=1000)


class DictionaryRegisterBody(DictionaryCandidatesBody):
    dictionary_version: str = Field(min_length=64,max_length=64)
    pairs: list[DictionaryPair] = Field(min_length=1,max_length=50)


class BatchDownloadBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    format: str
    encoding: str = 'utf-8'
    plan_key: str = Field(min_length=64, max_length=64)
    allow_partial: bool = False


def ffmpeg_status(settings):
    executable = settings.ffmpeg()
    if not executable:
        return {'available': False, 'reason': 'FFmpeg 준비가 필요합니다. 관리자 승인 후 libass 지원 빌드를 반입해주세요.'}
    try:
        result = subprocess.run([executable, '-hide_banner', '-filters'], capture_output=True, text=True,
                                encoding='utf-8', errors='replace', timeout=15,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode or ' subtitles ' not in result.stdout:
            return {'available': False, 'reason': 'FFmpeg에 subtitles/libass 필터가 필요합니다.'}
        return {'available': True, 'reason': None}
    except (OSError, subprocess.TimeoutExpired):
        return {'available': False, 'reason': 'FFmpeg 실행에 실패했습니다. 설정 경로를 확인해주세요.'}


def create_app(settings=None, model_factory=None, analysis_factory=None, shutdown_callback=None):
    settings = settings or Settings()
    if settings.root_path and (not re.fullmatch(r'(?:/[A-Za-z0-9._~-]+)+', settings.root_path)
                               or any(p in ('.', '..') for p in settings.root_path.split('/'))):
        raise ValueError('SUBTITLE_ROOT_PATH must be a safe absolute URL prefix, e.g. /subtitle')
    token = secrets.token_urlsafe(32)
    control = threading.Lock()
    shutdown_requested = threading.Event()
    korean_review = KoreanReview(os.getenv('SUBTITLE_TERM_DICTIONARY'))
    dictionary_learning = DictionaryLearning(korean_review)

    @asynccontextmanager
    async def lifespan(app):
        settings.data.mkdir(parents=True, exist_ok=True)
        # Prevent a second process from recovering or processing the same database.
        lockfile = open(settings.data / 'instance.lock', 'a+b')
        try:
            if os.name == 'nt':
                import msvcrt
                lockfile.seek(0)
                if not lockfile.read(1):
                    lockfile.write(b'0')
                    lockfile.flush()
                lockfile.seek(0)
                msvcrt.locking(lockfile.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            lockfile.close()
            raise RuntimeError('이 데이터 폴더를 사용하는 앱이 이미 실행 중입니다.') from None
        worker = None
        downloads = None
        try:
            settings.uploads.mkdir(parents=True, exist_ok=True)
            settings.outputs.mkdir(parents=True, exist_ok=True)
            store = Store(settings.data / 'workspace.sqlite3')
            from .reset_jobs import ResetJobs
            resetter = ResetJobs(store,settings)
            resetter.recover()
            store.recover()
            worker = Worker(store, settings, model_factory)
            app.state.store, app.state.worker = store, worker
            from .waveforms import Waveforms
            app.state.waveforms = Waveforms()
            from .analysis import Analyses
            analyses = Analyses(store, settings, worker, analysis_factory,
                                auto_enabled=model_factory is None or analysis_factory is not None)
            app.state.analyses = worker.analyses = analyses
            app.state.ffmpeg = await asyncio.to_thread(ffmpeg_status, settings)
            worker.start()
            analyses.recover()
            downloads = BatchDownloads(store, settings, worker)
            app.state.batch_downloads = downloads
            resetter.downloads=downloads
            app.state.resetter=resetter
            yield
        finally:
            if hasattr(app.state, 'waveforms'):
                app.state.waveforms.close()
            if downloads:
                await asyncio.to_thread(downloads.close)
            if worker:
                await asyncio.to_thread(worker.close)
            if os.name == 'nt':
                lockfile.seek(0)
                msvcrt.locking(lockfile.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lockfile, fcntl.LOCK_UN)
            lockfile.close()

    app = FastAPI(title='AI 자막 워크스페이스', lifespan=lifespan, root_path=settings.root_path,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.shutdown_requested = shutdown_requested
    from .analysis_routes import register_analysis_routes
    register_analysis_routes(app)
    app.add_middleware(UploadGuard, settings=settings)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(settings.allowed_hosts))

    @app.middleware('http')
    async def guard(request, call_next):
        request.state.style_nonce = secrets.token_urlsafe(24)
        root = request.scope.get('root_path', '').rstrip('/')
        incoming = request.scope['path']
        # A prefix-stripping proxy may supply /assets/... while root_path is
        # /subtitle. StaticFiles mounts need the full ASGI path, like Uvicorn's
        # --root-path handling. Do not duplicate an already present prefix.
        if root and incoming != root and not incoming.startswith(root + '/'):
            request.scope['path'] = root + incoming
            if 'raw_path' in request.scope:
                request.scope['raw_path'] = quote(root, safe='/').encode('ascii') + request.scope['raw_path']
        path = route_path(request.scope)
        if request.method not in ('GET', 'HEAD', 'OPTIONS'):
            origin = request.headers.get('origin')
            try:
                parsed = urlsplit(origin) if origin else None
                valid_origin = not parsed or (parsed.scheme == request.url.scheme and parsed.netloc == request.headers.get('host') and not parsed.path and not parsed.query and not parsed.fragment)
            except ValueError:
                valid_origin = False
            if not valid_origin:
                return JSONResponse({'detail': '다른 사이트에서 요청할 수 없습니다.'}, status_code=403)
            if not secrets.compare_digest(request.headers.get('x-workspace-token', '').encode('utf-8'), token.encode('utf-8')):
                return JSONResponse({'detail': '앱 화면을 새로고침한 후 다시 시도해주세요.'}, status_code=403)
            if shutdown_requested.is_set() and path != '/api/server/shutdown':
                return JSONResponse({'detail': '서버를 종료하고 있습니다. 다시 사용하려면 방울자막 실행 파일을 실행해주세요.'}, status_code=503)
        response = await call_next(request)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Content-Security-Policy'] = f"default-src 'self'; script-src 'self'; style-src 'self' 'nonce-{request.state.style_nonce}'; img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        if path.startswith('/api/'):
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.exception_handler(DomainError)
    async def domain_handler(request, exc):
        return JSONResponse({'detail': str(exc)}, status_code=exc.status)

    @app.exception_handler(Exception)
    async def unexpected(request, exc):
        logging.error('API operation failed (%s)', type(exc).__name__)
        return JSONResponse({'detail': '요청을 처리하지 못했습니다. 디스크 공간·파일 권한·앱 상태를 확인해주세요.'}, status_code=500)

    @app.get('/api/config')
    def config():
        app.state.ffmpeg = ffmpeg_status(settings)
        return {'token': token, 'capabilities': {'structural_editing': 1, 'batch_stop_restart': 1, 'checkpoint_control': 1, 'batch_reset': 1, 'server_shutdown': int(shutdown_callback is not None)}, 'shutdown_requested': shutdown_requested.is_set(), 'worker': app.state.worker.health(), 'models': [{'id': m, 'label': label, 'repo_id': MODEL_REPOS[m],
                    'description': MODEL_DESCRIPTIONS[m], 'available': settings.model_path(m) is not None}
                    for m, label in [(DEFAULT_MODEL, MODEL_LABELS[DEFAULT_MODEL])]], 'default_model': DEFAULT_MODEL,
                'ffmpeg': app.state.ffmpeg, 'max_file_bytes': settings.max_file_bytes,
                'max_files': settings.max_files, 'extensions': sorted(EXTENSIONS),
                'upload_max_bytes':settings.upload_max_bytes, 'upload_reserve_bytes':settings.upload_reserve_bytes,
                'batch_download': {'max_bytes': settings.batch_max_bytes, 'ttl_seconds': settings.batch_ttl_seconds}}

    @app.post('/api/server/shutdown')
    def shutdown_server(request: Request):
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
            app.state.worker.stop_event.set()
            app.state.waveforms.close()
        # Reply before telling Uvicorn to drain connections and run lifespan cleanup.
        return JSONResponse({'stopping': True}, status_code=202,
                            background=BackgroundTask(shutdown_callback))

    @app.get('/api/batches/{batch_id}/download-plan')
    def batch_download_plan(batch_id: str, format: str, encoding: str = 'utf-8'):
        return app.state.batch_downloads.plan(batch_id, format, encoding)

    @app.post('/api/batches/{batch_id}/downloads')
    def start_batch_download(batch_id: str, body: BatchDownloadBody):
        with control:
            return app.state.batch_downloads.start(batch_id, body.format, body.encoding, body.plan_key,
                                                  body.allow_partial, app.state.ffmpeg['available'])

    @app.get('/api/batch-downloads/{download_id}')
    def batch_download_status(download_id: str):
        return app.state.batch_downloads.status(download_id)

    @app.post('/api/batch-downloads/{download_id}/cancel')
    def cancel_batch_download(download_id: str):
        return app.state.batch_downloads.cancel(download_id)

    @app.get('/api/batch-downloads/{download_id}/file')
    async def batch_download_file(download_id: str, request: Request):
        manager = app.state.batch_downloads
        def lease():
            with control: return manager.acquire(download_id)
        task, path = await asyncio.to_thread(lease)
        size = path.stat().st_size
        async def stream_zip():
            complete = False
            try:
                with path.open('rb') as source:
                    while not task['_cancel'].is_set() and not shutdown_requested.is_set():
                        if await request.is_disconnected():
                            return
                        chunk = await asyncio.to_thread(source.read, 1024 * 1024)
                        if not chunk:
                            complete = True
                            return
                        yield chunk
            finally:
                manager.release(task, complete)
        return StreamingResponse(stream_zip(), media_type='application/zip',
            headers={'Content-Length': str(size), 'Content-Disposition': "attachment; filename*=UTF-8''" + quote(task['filename'],safe='')},
            background=BackgroundTask(manager.release, task, False))

    @app.get('/api/batches')
    def batches():
        return app.state.store.batches()

    @app.get('/api/batches/{batch_id}')
    def batch(batch_id: str):
        return app.state.worker.progress_snapshot(app.state.store.batch(batch_id))

    @app.get('/api/batches/{batch_id}/events')
    async def events(batch_id: str, request: Request):
        initial = app.state.store.batch(batch_id)
        async def stream():
            last = initial
            read_failures = 0
            while not await request.is_disconnected():
                if shutdown_requested.is_set():
                    yield 'event: server-shutdown\ndata: {}\n\n'
                    return
                result = {**last, 'storage_error': None}
                if read_failures < 3:
                    try:
                        last = await asyncio.to_thread(app.state.store.batch, batch_id)
                        read_failures = 0
                        result = {**last, 'storage_error': None}
                    except Exception as exc:
                        read_failures += 1
                        logging.error('Progress read failed (%s)', type(exc).__name__)
                        result['storage_error'] = '작업 상태를 읽지 못했습니다. 디스크 공간·DB 권한을 확인해주세요.'
                else:
                    result['storage_error'] = '상태 조회가 반복 실패하여 조회를 중단했습니다. 디스크·DB 상태를 확인한 후 화면을 새로고침해주세요.'
                result = app.state.worker.progress_snapshot(result)
                yield 'data: ' + json.dumps(result, ensure_ascii=False) + '\n\n'
                await asyncio.sleep(1)
        return StreamingResponse(stream(), media_type='text/event-stream', headers={'X-Accel-Buffering': 'no'})

    @app.post('/api/uploads')
    def uploads(files: list[UploadFile] = File(...), relative_paths: str = Form('[]'), batch_id: str = Form('')):
        store = app.state.store
        try:
            paths = json.loads(relative_paths)
        except (ValueError, TypeError):
            raise DomainError('파일 경로 목록이 유효하지 않습니다.')
        if not isinstance(paths, list) or (paths and len(paths) != len(files)) or not all(isinstance(p, str) for p in paths):
            raise DomainError('파일 경로와 업로드 파일 수가 일치하지 않습니다.')
        if len(files) > settings.max_files:
            raise DomainError(f'한 번에 최대 {settings.max_files}개까지 업로드할 수 있습니다.')
        entries, rejected = [], []
        storage = None
        committed=False
        try:
            with control:
                if batch_id and store.batch(batch_id)['state'] != 'draft':
                    raise DomainError('이미 시작한 작업입니다. 새 작업을 만들어주세요.', 409)
                known_total=sum(upload.size or 0 for upload in files)
                if known_total>settings.upload_max_bytes:
                    raise DomainError('요청 전체 업로드 용량 제한을 초과했습니다.',413)
                check_space(settings.uploads,settings.upload_reserve_bytes,known_total)
                target_batch_id = batch_id or uuid.uuid4().hex
                storage = UploadStorage(settings.uploads, target_batch_id, existing_batch=bool(batch_id))
                total=0
                for i, upload in enumerate(files):
                    path = None
                    display = upload.filename or '이름 없는 파일'
                    try:
                        relative = safe_relative(paths[i] if paths else display)
                        name = display
                        if PurePosixPath(relative).name != name:
                            raise DomainError('파일명과 상대 경로의 파일명이 일치하지 않습니다.')
                        extension = PurePosixPath(name).suffix.lower()
                        if extension not in EXTENSIONS:
                            raise DomainError('지원하지 않는 파일 확장자입니다.')
                        jid = uuid.uuid4().hex
                        path = storage.create(jid, name)
                        digest, size = hashlib.sha256(), 0
                        with path.open('xb') as output:
                            while chunk := upload.file.read(1024 * 1024):
                                size += len(chunk)
                                total += len(chunk)
                                if total>settings.upload_max_bytes:
                                    raise UploadLimit('요청 전체 업로드 용량 제한을 초과했습니다.',413)
                                if size > settings.max_file_bytes:
                                    raise DomainError('파일별 업로드 용량 제한을 초과했습니다.')
                                check_space(settings.uploads,settings.upload_reserve_bytes,len(chunk))
                                check_space(settings.data,settings.upload_reserve_bytes)
                                digest.update(chunk)
                                output.write(chunk)
                        duration = probe(path)
                        entries.append({'id': jid, 'name': name, 'relative_path': relative, 'path': path,
                                        'duration': duration, 'digest': digest.hexdigest()})
                    except DomainError as exc:
                        rejected.append({'name': display, 'reason': str(exc)})
                        if path and path.is_file():
                            storage.discard(path)
                    finally:
                        upload.file.close()
                if not entries:
                    return {'batch': store.batch(batch_id) if batch_id else None, 'accepted': 0, 'rejected': rejected}
                bid = store.register(entries, batch_id or None, settings.max_files,
                                     new_batch_id=target_batch_id if not batch_id else None)
                committed=True
            return {'batch': store.batch(bid), 'accepted': len(entries), 'rejected': rejected}
        except Exception as exc:
            if isinstance(exc,UploadLimit):raise DomainError(str(exc),exc.status) from None
            raise
        finally:
            if storage is not None:
                storage.cleanup(keep_files=committed)
            for upload in files:upload.file.close()

    @app.post('/api/batches/{batch_id}/start')
    def start(batch_id: str, body: StartBody):
        if body.model not in MODEL_REPOS:
            raise DomainError('모델 선택이 유효하지 않습니다.')
        if not model_factory and not settings.model_path(body.model):
            location = 'models/turbo 또는 SUBTITLE_MODEL_TURBO' if body.model == 'turbo' else '승인된 로컬 모델 폴더'
            raise DomainError(f'모델 파일이 없거나 불완전합니다: {MODEL_REPOS[body.model]}. {location}를 확인해주세요. 다른 모델로 대체하지 않습니다.', 409)
        with control:
            app.state.worker.ensure_available()
            # Old clients explicitly send interval_seconds (including null).
            # Unspecified settings preserve the selected engine's native cues.
            mode = body.segmentation_mode or (
                ('auto' if body.interval_seconds is None else 'time')
                if 'interval_seconds' in body.model_fields_set else 'auto')
            app.state.store.start(batch_id, body.model, body.interval_seconds, settings.model_identity(body.model), mode)
            app.state.worker.submit_batch(batch_id)
        return app.state.store.batch(batch_id)

    @app.post('/api/batches/{batch_id}/stop')
    def stop_batch(batch_id: str):
        with control:
            app.state.store.request_stop(batch_id)
        return app.state.worker.progress_snapshot(app.state.store.batch(batch_id))

    @app.get('/api/batches/{batch_id}/reset-plan')
    def reset_plan(batch_id: str):
        with control: return app.state.resetter.plan(batch_id)

    @app.post('/api/batches/{batch_id}/reset')
    def reset_batch(batch_id: str,body: ResetBody):
        with control: return app.state.resetter.reset(batch_id,body.plan_key)

    @app.post('/api/batches/{batch_id}/restart')
    def restart_batch(batch_id: str, body: RestartBody | None = None):
        with control:
            app.state.worker.ensure_available()
            batch = app.state.store.batch(batch_id)
            if batch['state'] == 'stopped' and not model_factory:
                for public in batch['jobs']:
                    if public['state'] == 'stopped':
                        job = app.state.store.job(public['id'])
                        if not settings.model_path(job['model'], job['model_repo']):
                            raise DomainError('재시작할 로컬 인식 모델이 없습니다. 기존 모델 파일을 확인해주세요.', 409)
            discard = []
            if batch['state'] == 'stopped':
                from .checkpoints import checkpoint_manager
                for public in batch['jobs']:
                    if public['state'] != 'stopped' or public['started'] is None: continue
                    job = app.state.store.job(public['id'])
                    try:
                        checkpoint_manager(app.state.store, settings, job).open(job, Worker.inference_options(job))
                    except DomainError:
                        if not body or not body.allow_from_beginning: raise
                        discard.append(job['id'])
            if app.state.store.restart(batch_id, discard):
                app.state.worker.submit_batch(batch_id)
        return app.state.worker.progress_snapshot(app.state.store.batch(batch_id))

    @app.post('/api/videos/{job_id}/retry')
    def retry(job_id: str, body: RestartBody | None = None):
        with control:
            app.state.worker.ensure_available()
            job = app.state.store.job(job_id)
            if not model_factory and not settings.model_path(job['model'], job['model_repo']):
                raise DomainError(f"로컬 모델 파일이 없습니다: {job['model_repo']}. 다른 모델로 대체하지 않습니다.", 409)
            from .checkpoints import checkpoint_manager
            discard = False
            with app.state.store.connection() as db:
                checkpoint = db.execute('SELECT 1 FROM inference_checkpoints WHERE job_id=?', (job_id,)).fetchone()
            if checkpoint:
                try:
                    checkpoint_manager(app.state.store, settings, job).open(job, Worker.inference_options(job))
                except DomainError:
                    if not body or not body.allow_from_beginning:
                        raise DomainError('체크포인트를 사용할 수 없습니다. 처음부터 재시작하려면 확인이 필요합니다.', 409) from None
                    discard = True
            job = app.state.store.retry(job_id, discard_checkpoint=discard)
            app.state.worker.submit_batch(job['batch_id'])
        return app.state.store.batch(job['batch_id'])

    @app.get('/api/videos/{job_id}/waveform')
    async def video_waveform(job_id: str, request: Request):
        job = app.state.store.job(job_id)
        return await app.state.waveforms.response(job, request)

    @app.api_route('/api/videos/{job_id}/source', methods=['GET', 'HEAD'])
    def video_source(job_id: str):
        job = app.state.store.job(job_id)
        from .file_safety import regular_media_file
        path = regular_media_file(job['path'])
        if not path.is_file():
            raise DomainError('원본 영상 파일이 없습니다. 영상 보관 경로를 확인해주세요.', 404)
        mime = {'.mp4': 'video/mp4', '.mov': 'video/quicktime', '.mkv': 'video/x-matroska',
                '.avi': 'video/x-msvideo', '.webm': 'video/webm'}.get(path.suffix.lower(), 'application/octet-stream')
        # Starlette FileResponse provides streaming, HEAD, and HTTP byte ranges.
        return FileResponse(path, media_type=mime, headers={'Content-Disposition': 'inline'})

    @app.get('/api/videos/{job_id}/subtitles')
    def subtitles(job_id: str):
        return app.state.store.result(job_id)

    @app.put('/api/videos/{job_id}/subtitles')
    def save(job_id: str, body: SaveBody):
        with control:
            return app.state.store.save(job_id, body.revision, [c.model_dump() for c in body.changes],
                                        [s.model_dump() for s in body.segments] if body.segments is not None else None)

    @app.post('/api/videos/{job_id}/review')
    def review(job_id: str, body: ReviewBody):
        job = app.state.store.job(job_id)
        if job['state'] != 'completed' or job['revision'] != body.revision:
            raise DomainError('최신 저장 결과를 불러온 후 검수해주세요.', 409)
        requested = [s.id for s in body.segments]
        ids = {row['id'] for row in app.state.store.segments(job_id)}
        # New unsaved draft segments contain text only; review never persists it.
        ids.update(sid for sid in requested if re.fullmatch(r'draft:[a-f0-9]{32}', sid))
        if (sum(len(s.text) for s in body.segments) > 2000
                or len({s.id for s in body.segments}) != len(body.segments)
                or any(s.id not in ids for s in body.segments)):
            raise DomainError('검수 요청의 구간 또는 분량이 올바르지 않습니다.')
        return korean_review.review(body.segments)

    @app.get('/api/videos/{job_id}/download')
    def download(job_id: str, format: str, encoding: str = 'utf-8'):
        result = app.state.store.result(job_id)
        job = result['job']
        if job['state'] != 'completed':
            raise DomainError('완료된 결과가 없습니다.', 409)
        content = export_text(result['segments'], format, encoding)
        from urllib.parse import quote
        filename = app.state.store.download_name(job_id, format)
        mime = f'application/x-sami; charset={encoding}' if format == 'smi' else ('text/vtt; charset=utf-8' if format == 'vtt' else 'text/plain; charset=utf-8')
        return Response(content, media_type=mime,
                        headers={'Content-Disposition': "attachment; filename*=UTF-8''" + quote(filename, safe='')})

    @app.post('/api/videos/{job_id}/dictionary-candidates')
    def dictionary_candidates(job_id: str, body: DictionaryCandidatesBody):
        excluded = {(pair.incorrect,pair.correct) for pair in body.excluded_pairs}
        return dictionary_learning.candidates(app.state.store,job_id,body.revision,excluded)

    @app.post('/api/videos/{job_id}/dictionary-register')
    def dictionary_register(job_id: str, body: DictionaryRegisterBody):
        excluded = {(pair.incorrect,pair.correct) for pair in body.excluded_pairs}
        pairs = [(pair.incorrect,pair.correct) for pair in body.pairs]
        return dictionary_learning.register(app.state.store,job_id,body.revision,body.dictionary_version,pairs,excluded)

    @app.post('/api/videos/{job_id}/preview')
    def preview(job_id: str, body: SaveBody, format: str, encoding: str = 'utf-8'):
        rows = app.state.store.preview(job_id, body.revision, [c.model_dump() for c in body.changes],
                                       [s.model_dump() for s in body.segments] if body.segments is not None else None)
        content = export_text(rows, format, encoding)
        return {'format': format, 'encoding': encoding, 'revision': body.revision,
                'text': content.decode('utf-8-sig' if format == 'txt' else encoding),
                'cues': preview_labels(rows, format)}

    @app.post('/api/videos/{job_id}/render')
    def render(job_id: str, body: RenderBody):
        if not app.state.ffmpeg['available']:
            raise DomainError(app.state.ffmpeg['reason'], 503)
        with control:
            app.state.worker.ensure_available()
            render, srt = app.state.store.create_render(job_id, body.revision)
            if srt is not None:
                app.state.worker.submit_render(render['id'], srt,
                    max_bytes=settings.batch_max_bytes, reserve_bytes=settings.batch_reserve_bytes)
        return {k: v for k, v in render.items() if k != 'path'}

    @app.get('/api/renders/{render_id}')
    def render_status(render_id: str):
        return {k: v for k, v in app.state.store.render(render_id).items() if k != 'path'}

    @app.get('/api/renders/{render_id}/download')
    def render_download(render_id: str):
        render = app.state.store.render(render_id)
        if render['state'] != 'completed' or not render['path'] or not Path(render['path']).is_file():
            raise DomainError('완료된 MP4 파일이 없습니다.', 409)
        job = app.state.store.job(render['job_id'])
        return FileResponse(render['path'], media_type='video/mp4',
                            filename=app.state.store.download_name(job['id'], 'mp4'))

    @app.get('/')
    def index(request: Request):
        # The prefix comes from ASGI configuration/mounting, never an arbitrary
        # forwarded header. Escape it even when supplied by the operator.
        root = request.scope.get('root_path', '').rstrip('/')
        base = html.escape(quote(root, safe='/') + '/', quote=True)
        document = (Path(__file__).resolve().parents[2] / 'frontend/index.html').read_text(encoding='utf-8')
        document = document.replace('__WAVE_STYLE_NONCE__', request.state.style_nonce)
        return HTMLResponse(document.replace('<base href="/">', f'<base href="{base}">'),
                            headers={'Cache-Control': 'no-store'})

    app.mount('/assets', LocalStaticFiles(directory=Path(__file__).resolve().parents[2] / 'frontend'), name='assets')
    return app


app = create_app()
