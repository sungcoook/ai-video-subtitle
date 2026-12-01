"""
upload_routes.py - 영상 등록(업로드)과 자막 생성 시작·중지·재시작·재시도·초기화 API.

전체 흐름에서의 위치:
  화면(frontend/app.js)의 '영상 추가' → POST /api/uploads → Store.register (jobs.state='waiting')
  '생성 시작'                         → POST .../start    → Store.start + Worker.submit_batch
  '일시중지'·'재개'                    → .../stop, .../restart (체크포인트에서 이어 인식)
  실패한 영상의 '재시도'                → POST /api/videos/{id}/retry
  '작업 초기화'                        → GET .../reset-plan 으로 계획을 보여 준 뒤 POST .../reset
  main.create_app 이 register_upload_routes(app, ...) 로 등록한다.

원칙:
  1. 상태를 바꾸는 요청은 모두 control 잠금 안에서 처리한다. 업로드 등록·시작·중지가 엇갈려
     같은 묶음을 동시에 바꾸지 않게 하는 앱 전체 직렬화 지점이다. 업로드의 파일 복사·해시만 잠금 밖에서 한다
     (DB 는 바꾸지 않는다. 등록은 다시 잠금을 잡고 Store.register 가 묶음 상태를 재확인한다).
  2. 모델 파일이 없으면 다른 모델로 대체하지 않고 409 로 거절한다(사용자 확정 요구사항).
  3. 업로드는 "받은 파일만 남기고, 실패하면 남김없이 지운다". 영상마다 따로 거절하고,
     등록(DB 커밋)에 실패하면 이번 요청이 만든 파일을 모두 지운다(UploadStorage.cleanup).

주의 (테스트가 의존하는 이름):
  probe, check_space 는 이 모듈의 전역 이름으로 호출 시점에 조회된다.
  tests/test_file_contracts.py 가 patch.object(upload_routes, 'probe'/'check_space') 로 바꿔 끼운다.

의존: store(safe_relative), upload_guard(check_space·UploadLimit), upload_storage, upload_transfer,
      media_probe(probe), checkpoints(지연 import), worker(Worker.inference_options)
"""
import hashlib
import json
import logging
import uuid
from pathlib import PurePosixPath

from fastapi import File, Form, UploadFile

from .api_models import OutputStageBody, ResetBody, RestartBody, StartBody
from .config import ACTIVE_MODELS, MODEL_REPOS
from .errors import DomainError
from .media_probe import MIME_BY_SUFFIX, probe
from .store import safe_relative
from .subtitle_import import SUBTITLE_SUFFIXES, is_subtitle_source, parse_subtitle
from .upload_guard import UploadLimit, check_space
from .upload_storage import UploadStorage
from .upload_transfer import UploadBudget
from .worker import Worker

# 등록을 받는 영상 확장자. /api/config 로 화면에도 알려 파일 선택 창을 거른다.
EXTENSIONS = frozenset(MIME_BY_SUFFIX) | SUBTITLE_SUFFIXES


def register_upload_routes(app, *, settings, control, model_factory):
    """업로드·생성 제어 라우트를 app 에 등록한다.

    입력: settings - config.Settings, control - 앱 전체 상태 변경 잠금(threading.Lock),
          model_factory - 테스트용 가짜 인식 모델 생성기. 있으면 모델 파일 존재 검사를 건너뛴다.
    주의: 아래 등록 순서는 tests/test_behavior_baseline.py 가 고정한 라우트 순서의 일부다.
    """

    # -----------------------------------------------------------------------
    # 업로드
    # -----------------------------------------------------------------------

    @app.post('/api/uploads')
    def uploads(files: list[UploadFile] = File(...), relative_paths: str = Form('[]'),
                batch_id: str = Form('')):
        """영상 여러 개를 받아 작업 묶음에 등록한다.

        입력: files - 업로드 파일들, relative_paths - 폴더 업로드일 때 각 파일의 상대 경로 JSON 배열
              ('[]' 이면 파일명을 그대로 쓴다), batch_id - 기존 draft 묶음에 추가할 때 그 ID
        출력: {'batch': 묶음 상세 또는 None, 'accepted': 받은 수, 'rejected': [{'name', 'reason'}]}
              → 화면이 받은 영상을 목록에 넣고 거절 사유를 토스트로 보여 준다.
        주의: 파일 하나의 문제(확장자·크기·디코딩 실패)는 그 파일만 거절하고 나머지는 받는다.
              단, 요청 전체 용량 초과(UploadLimit)는 요청 전체를 413 으로 거절한다.
        """
        store = app.state.store
        # ── 1. 요청 모양 검사 ──
        try:
            paths = json.loads(relative_paths)
        except (ValueError, TypeError):
            raise DomainError('파일 경로 목록이 유효하지 않습니다.')
        if (not isinstance(paths, list) or (paths and len(paths) != len(files))
                or not all(isinstance(path, str) for path in paths)):
            raise DomainError('파일 경로와 업로드 파일 수가 일치하지 않습니다.')
        if len(files) > settings.max_files:
            raise DomainError(f'한 번에 최대 {settings.max_files}개까지 업로드할 수 있습니다.')

        entries, rejected = [], []
        storage = None
        # 같은 폴더에 확장자만 다른 영상·음성이 있는 자막 파일은 받지 않는다(같은 강의를 두 번 처리하지 않게).
        # 이번 요청의 파일과 이미 이 묶음에 등록된 영상을 함께 본다.
        names = [paths[index] if paths else (upload.filename or '') for index, upload in enumerate(files)]
        if batch_id:
            names += [job['relative_path'] or job['name'] for job in store.batch(batch_id)['jobs']]
        media_keys = {_same_name_key(name) for name in names if PurePosixPath(name).suffix.lower() in MIME_BY_SUFFIX}
        committed = False
        try:
            with control:
                # ── 2. 묶음 상태·전체 용량·디스크 여유 사전 검사 ──
                if batch_id and store.batch(batch_id)['state'] != 'draft':
                    raise DomainError('이미 시작한 작업입니다. 새 작업을 만들어주세요.', 409)
                known_total = sum(upload.size or 0 for upload in files)
                if known_total > settings.upload_max_bytes:
                    raise DomainError('요청 전체 업로드 용량 제한을 초과했습니다.', 413)
                check_space(settings.uploads, settings.upload_reserve_bytes, known_total)
                target_batch_id = batch_id or uuid.uuid4().hex
                storage = UploadStorage(settings.uploads, target_batch_id, existing_batch=bool(batch_id))
                budget = UploadBudget(settings, check_space)

            # ── 3. 파일마다 저장·해시·길이 확인 (실패한 파일만 거절) ──
            # 잠금 밖에서 한다. 수 GB 복사·해시 동안 다른 묶음의 저장·일시중지가 기다리지 않게 한다.
            # 동시 업로드는 UploadGuard 가 하나로 제한하고, 그사이 묶음이 시작·삭제됐으면 register 가 거절한다.
            for index, upload in enumerate(files):
                path = None
                display = upload.filename or '이름 없는 파일'
                try:
                    relative = safe_relative(paths[index] if paths else display)
                    if PurePosixPath(relative).name != display:
                        raise DomainError('파일명과 상대 경로의 파일명이 일치하지 않습니다.')
                    extension = PurePosixPath(display).suffix.lower()
                    if extension not in EXTENSIONS:
                        raise DomainError('지원하지 않는 파일 확장자입니다.')
                    if is_subtitle_source(display) and _same_name_key(relative) in media_keys:
                        raise DomainError(SAME_NAME_SUBTITLE_MESSAGE)
                    job_id = uuid.uuid4().hex
                    path = storage.create(job_id, display)
                    digest = hashlib.sha256()
                    with path.open('xb') as output:
                        budget.copy(upload.file, output, digest)
                    # 자막 파일은 미디어로 열지 않고 자막으로 읽어 형식을 검사한다(길이 = 마지막 자막 끝 + 여유).
                    duration = parse_subtitle(path)[1] if is_subtitle_source(display) else probe(path)
                    entries.append({'id': job_id, 'name': display, 'relative_path': relative,
                                    'path': path, 'duration': duration,
                                    'digest': digest.hexdigest()})
                except (DomainError, OSError) as exc:
                    # W17: 한 파일의 OSError(경로 길이·백신 잠금·권한)는 그 파일만 거절하고 나머지는 받는다
                    reason = (str(exc) if isinstance(exc, DomainError) else
                              '파일을 저장하지 못했습니다. 경로 길이·접근 권한·보안 프로그램을 확인해주세요.')
                    rejected.append({'name': display, 'reason': reason})
                    try:
                        if path and path.is_file():
                            storage.discard(path)
                    except OSError:
                        logging.error('Rejected upload cleanup failed')
                finally:
                    upload.file.close()

            with control:
                # ── 4. 받은 파일을 DB 에 한 번에 등록 ──
                if not entries:
                    return {'batch': store.batch(batch_id) if batch_id else None,
                            'accepted': 0, 'rejected': rejected}
                registered_batch_id = store.register(
                    entries, batch_id or None, settings.max_files,
                    new_batch_id=target_batch_id if not batch_id else None)
                committed = True
            return {'batch': store.batch(registered_batch_id), 'accepted': len(entries),
                    'rejected': rejected}
        except UploadLimit as exc:
            # 요청 전체 용량 초과는 업로드 도중에 알게 되므로 여기서 화면용 오류로 바꾼다.
            raise DomainError(str(exc), exc.status) from None
        finally:
            # 등록에 실패했거나 아무것도 받지 않았으면 이번 요청이 만든 파일·폴더를 지운다.
            if storage is not None:
                storage.cleanup(keep_files=committed)
            for upload in files:
                upload.file.close()

    # -----------------------------------------------------------------------
    # 생성 시작·중지
    # -----------------------------------------------------------------------

    @app.post('/api/batches/{batch_id}/start')
    def start(batch_id: str, body: StartBody):
        """draft 묶음의 자막 생성을 시작한다. 묶음 → running, 영상 → queued.

        출력: 묶음 상세 → 화면 처리 현황이 '대기 중'으로 바뀌고 SSE 로 진행률을 받는다.
        """
        if body.model not in ACTIVE_MODELS:
            raise DomainError('모델 선택이 유효하지 않습니다.')
        needs_model = not all(is_subtitle_source(job['name']) for job in app.state.store.batch(batch_id)['jobs'])
        if needs_model and not model_factory and not settings.model_path(body.model):
            location = f'models/{body.model} 또는 SUBTITLE_MODEL_{body.model.upper()}'
            raise DomainError(f'모델 파일이 없거나 불완전합니다: {MODEL_REPOS[body.model]}. {location}를 확인해주세요. 다른 모델로 대체하지 않습니다.', 409)
        with control:
            app.state.worker.ensure_available()
            app.state.store.start(batch_id, body.model, body.interval_seconds,
                                  settings.model_identity(body.model), _segmentation_mode(body),
                                  subtitles_only=body.output_stage == 'subtitles',
                                  skip_summary=body.output_stage == 'chapters',
                                  make_questions=body.output_stage == 'questions')
            app.state.worker.submit_batch(batch_id)
        return app.state.store.batch(batch_id)

    @app.post('/api/batches/{batch_id}/output-stage')
    def change_output_stage(batch_id: str, body: OutputStageBody):
        """일시중지된 묶음의 생성 범위(자막 생성·목차 구성·내용 요약·문제 생성)를 바꾼다(Store.change_output_stage).

        출력: 묶음 상세 → 화면 처리 현황의 단계 수·전체 요약 칸·목차 메뉴가 새 범위로 바뀐다.
              늘린 단계는 재시작하면 처리된다(stopped 묶음은 Worker 가 실행하지 않는다).
        """
        with control:
            app.state.store.change_output_stage(batch_id, body.output_stage)
        return app.state.store.batch(batch_id)

    @app.post('/api/batches/{batch_id}/stop')
    def stop_batch(batch_id: str):
        """일시중지를 요청한다. 대기 영상은 바로 stopped, 처리 중 영상은 stop_requested 가 된다.

        실행 중인 목차·요약은 llama-server 를 닫아 바로 끊고 queued 로 되돌린다(재시작 때 이어 한다).
        """
        with control:
            if app.state.store.request_stop(batch_id):
                app.state.analyses.pause(batch_id)
                app.state.summaries.pause(batch_id)
                if getattr(app.state, 'questions', None):
                    app.state.questions.pause(batch_id)
        return app.state.worker.progress_snapshot(app.state.store.batch(batch_id))

    # -----------------------------------------------------------------------
    # 작업 초기화 (계획 확인 → 실행)
    # -----------------------------------------------------------------------

    @app.get('/api/batches/{batch_id}/reset-plan')
    def reset_plan(batch_id: str):
        with control:
            return app.state.resetter.plan(batch_id)

    @app.post('/api/batches/{batch_id}/reset')
    def reset_batch(batch_id: str, body: ResetBody):
        with control:
            return app.state.resetter.reset(batch_id, body.plan_key)

    # -----------------------------------------------------------------------
    # 재시작·재시도 (체크포인트에서 이어 인식)
    # -----------------------------------------------------------------------

    @app.post('/api/batches/{batch_id}/restart')
    def restart_batch(batch_id: str, body: RestartBody | None = None):
        """일시중지된(stopped) 묶음을 다시 시작한다.

        체크포인트가 있는 영상은 확정된 디코딩 창을 재사용해 이어 인식한다. 체크포인트를 열 수
        없으면 409 로 묻고, 사용자가 allow_from_beginning 으로 확인하면 그 영상만 처음부터 한다.
        """
        with control:
            app.state.worker.ensure_available()
            batch = app.state.store.batch(batch_id)
            # ── 1. 중지된 영상이 쓰던 모델 파일이 아직 있는지 ──
            if batch['state'] == 'stopped' and not model_factory:
                for public in batch['jobs']:
                    if public['state'] == 'stopped' and not is_subtitle_source(public['name']):
                        job = app.state.store.job(public['id'])
                        if not settings.model_path(job['model'], job['model_repo']):
                            raise DomainError('재시작할 로컬 인식 모델이 없습니다. 기존 모델 파일을 확인해주세요.', 409)
            # ── 2. 이미 시작했던 영상의 체크포인트를 열어 본다 ──
            discard = []
            if batch['state'] == 'stopped':
                from .checkpoints import checkpoint_manager
                # started 만 보면 안 된다. 재시작이 started 를 지우므로 '재시작 → 차례 전에 다시 일시중지'한 영상은
                # 체크포인트가 있어도 검사를 건너뛰어, 깨진 체크포인트를 묻지 않고 Worker 에서 실패했다.
                with app.state.store.connection() as db:
                    saved = {row['job_id'] for row in db.execute(
                        'SELECT c.job_id FROM inference_checkpoints c JOIN jobs j ON j.id=c.job_id WHERE j.batch_id=?',
                        (batch_id,))}
                for public in batch['jobs']:
                    if public['state'] != 'stopped' or (public['started'] is None and public['id'] not in saved):
                        continue
                    if is_subtitle_source(public['name']):
                        continue
                    job = app.state.store.job(public['id'])
                    try:
                        checkpoint_manager(app.state.store, settings, job).open(
                            job, Worker.inference_options(job))
                    except DomainError:
                        if not body or not body.allow_from_beginning:
                            raise
                        discard.append(job['id'])
            # ── 3. 상태를 되돌리고 큐에 넣는다 (이미 running 이면 다시 넣지 않는다) ──
            if app.state.store.restart(batch_id, discard):
                app.state.worker.submit_batch(batch_id)
        return app.state.worker.progress_snapshot(app.state.store.batch(batch_id))

    @app.post('/api/videos/{job_id}/retry')
    def retry(job_id: str, body: RestartBody | None = None):
        """실패한(failed) 영상 하나를 다시 인식한다. 체크포인트가 있으면 이어서 한다."""
        with control:
            app.state.worker.ensure_available()
            job = app.state.store.job(job_id)
            if is_subtitle_source(job['name']):
                # 자막 파일 작업은 인식 모델·체크포인트 없이 자막을 다시 읽는다.
                job = app.state.store.retry(job_id)
                app.state.worker.submit_batch(job['batch_id'])
                return app.state.store.batch(job['batch_id'])
            if not model_factory and not settings.model_path(job['model'], job['model_repo']):
                raise DomainError(f"로컬 모델 파일이 없습니다: {job['model_repo']}. 다른 모델로 대체하지 않습니다.", 409)
            from .checkpoints import RESTART_REQUIRED, checkpoint_manager
            discard = False
            with app.state.store.connection() as db:
                checkpoint = db.execute('SELECT 1 FROM inference_checkpoints WHERE job_id=?',
                                        (job_id,)).fetchone()
            if checkpoint:
                try:
                    checkpoint_manager(app.state.store, settings, job).open(
                        job, Worker.inference_options(job))
                except DomainError:
                    if not body or not body.allow_from_beginning:
                        raise DomainError('체크포인트를 사용할 수 없습니다. 처음부터 재시작하려면 확인이 필요합니다.', 409,
                                          RESTART_REQUIRED) from None
                    discard = True
            job = app.state.store.retry(job_id, discard_checkpoint=discard)
            app.state.worker.submit_batch(job['batch_id'])
        return app.state.store.batch(job['batch_id'])


SAME_NAME_SUBTITLE_MESSAGE = '같은 폴더에 같은 이름의 영상·음성 파일이 있어 자막 파일은 등록하지 않았습니다.'


def _same_name_key(relative):
    """폴더 + 확장자 뺀 이름(소문자). 같은 강의의 영상과 자막을 알아보는 열쇠다."""
    path = PurePosixPath(relative)
    return str(path.parent / path.stem).lower()


def _segmentation_mode(body):
    """시작 요청의 자막 분할 방식. 지정이 없으면 간격이 있을 때 'time', 없을 때 'auto'."""
    return body.segmentation_mode or ('time' if body.interval_seconds is not None else 'auto')
