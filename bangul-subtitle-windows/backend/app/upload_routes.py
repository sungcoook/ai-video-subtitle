"""
upload_routes.py - 영상 등록(업로드)과 자막 생성 시작·중지·재시작·재시도·초기화 API.

전체 흐름에서의 위치:
  영상·폴더 고르기(frontend/upload.js)   → POST /api/uploads → Store.register (영상마다 jobs 행 하나)
  '생성 시작'(generation-controls.js)   → POST /api/batches/{id}/start → Store.start + Worker.submit_batch
  '일시중지'·'재개'(generation-controls) → .../stop, .../restart (체크포인트에서 이어 인식)
  일시중지 중 생성 범위 슬라이더         → POST .../output-stage → Store.change_output_stage(output_stage.py)
  실패한 영상의 '재시도'(queue-view.js)  → POST /api/videos/{id}/retry
  '작업 초기화'(generation-controls)    → GET .../reset-plan 으로 계획을 보여 준 뒤 POST .../reset
  main.create_app 이 register_upload_routes(app, ...) 로 등록한다.
  묶음 조회·SSE 는 batch_routes, 영상 한 개의 검토·내보내기는 video_routes 에 있다.

  폴더 업로드: 화면이 폴더 안의 영상들을 한 요청의 files 로 보내고, 각 파일의 폴더 안 상대 경로를
  relative_paths 로 함께 보낸다. 서버는 영상마다 작업(jobs 행)을 하나씩 만든다. 폴더는 여러 영상을
  한 번에 등록하는 수단일 뿐이고, 자막·목차·요약 결과의 단위는 언제나 영상 한 개다.

  자막 파일 업로드(.srt·.smi·.vtt): 영상과 같은 방법으로 받아 jobs 행 하나가 된다. 음성 인식을 하지 않으므로
  시작·재시작·재시도에서 인식 모델 파일 검사와 체크포인트 검사를 건너뛴다(is_subtitle_source 로 구분).
  같은 폴더에 확장자만 다른 영상·음성이 함께 있으면 자막 파일은 거절한다(SAME_NAME_SUBTITLE_MESSAGE).

핵심 원칙:
  1. 상태를 바꾸는 요청은 모두 control 잠금 안에서 처리한다. 업로드 등록·시작·중지가 엇갈려
     같은 묶음을 동시에 바꾸지 않게 하는 앱 전체 직렬화 지점이다. 업로드의 파일 복사·해시만 잠금 밖에서 한다
     (DB 는 바꾸지 않는다. 등록은 다시 잠금을 잡고 Store.register 가 묶음 상태를 재확인한다).
  2. 모델 파일이 없으면 다른 모델로 대체하지 않고 409 로 거절한다(사용자 확정 요구사항).
  3. 업로드는 "받은 파일만 남기고, 실패하면 남김없이 지운다". 영상마다 따로 거절하고,
     등록(DB 커밋)에 실패하면 이번 요청이 만든 파일을 모두 지운다(UploadStorage.cleanup).
  4. 재시작·재시도는 체크포인트를 미리 열어 본다. 쓸 수 없는 체크포인트를 조용히 버리고 처음부터
     다시 인식하지 않는다. 409 로 묻고, 사용자가 allow_from_beginning 으로 확인한 영상만 버린다.

업로드 한도 (config.Settings 기본값, 환경 변수로 바꿀 수 있다):
    max_files 200개(요청 하나·묶음 하나) / max_file_bytes 파일당 2048MB / upload_max_bytes 요청당 8192MB
    upload_reserve_bytes 받은 뒤 남길 여유 512MB. 같은 값이 GET /api/config 로 화면에도 간다.
  검사는 세 겹이다: UploadGuard(본문 수신 중, 요청 전체) → 이 라우트의 사전 검사(파일 크기 합)
  → UploadBudget.copy(복사하는 조각마다, 요청 전체·파일별·디스크 여유).

주요 공개 이름:
    register_upload_routes(app, ...) - 아래 라우트 8개를 등록한다
    EXTENSIONS                       - 등록을 받는 확장자 집합(main 의 /api/config 가 화면에 내보낸다)

주의 (테스트가 의존하는 이름):
  probe, check_space 는 이 모듈의 전역 이름으로 호출 시점에 조회된다.
  tests/test_file_contracts.py 가 patch.object(upload_routes, 'probe'/'check_space') 로 바꿔 끼운다.

의존: api_models(StartBody·OutputStageBody·RestartBody·ResetBody), config(ACTIVE_MODELS·MODEL_REPOS),
      errors(DomainError), store(safe_relative), upload_guard(check_space·UploadLimit), upload_storage, upload_transfer,
      media_probe(MIME_BY_SUFFIX·probe), subtitle_import(SUBTITLE_SUFFIXES·is_subtitle_source·parse_subtitle),
      checkpoints(지연 import), worker(Worker.inference_options)
  이 모듈을 쓰는 곳: main(register_upload_routes, EXTENSIONS)
"""
# 표준 라이브러리: 파일 해시(SHA256), relative_paths JSON 해석, 오류 로그, 작업·묶음 ID 생성, 상대 경로 조각 다루기
import hashlib
import json
import logging
import uuid
from pathlib import PurePosixPath

# fastapi: multipart 본문의 파일 목록(File·UploadFile)과 일반 필드(Form)를 라우트 인자로 받는다.
# multipart 해석 자체는 python-multipart 패키지가 한다(fastapi 가 내부에서 쓴다).
from fastapi import File, Form, UploadFile

# 요청 본문 모델(pydantic). 형식이 틀리면 FastAPI 가 라우트 실행 전에 422 로 거절한다.
from .api_models import OutputStageBody, ResetBody, RestartBody, StartBody
# 고를 수 있는 인식 모델 이름 목록과 모델별 Hugging Face 저장소 이름(모델 파일 없음 안내 문구용)
from .config import ACTIVE_MODELS, MODEL_REPOS
# 화면에 한글 문구와 HTTP 상태 코드로 전달되는 업무 오류
from .errors import DomainError
# 받을 미디어 확장자 표와 저장한 파일의 컨테이너·오디오·길이 검사(probe 는 테스트가 patch 하는 전역 이름)
from .media_probe import MIME_BY_SUFFIX, probe
# 폴더 업로드 상대 경로를 검사·정규화한다('..'·절대 경로·빈 조각 거절)
from .store import safe_relative
# 자막 파일 확장자, 자막 파일 여부 판정, 자막 파일을 읽어 형식 검사·길이(초) 계산
from .subtitle_import import SUBTITLE_SUFFIXES, is_subtitle_source, parse_subtitle
# 요청 전체 거절 예외와 디스크 여유 검사(check_space 는 테스트가 patch 하는 전역 이름)
from .upload_guard import UploadLimit, check_space
# uploads/<묶음 ID>/<작업 ID>/ 폴더 만들기·정리
from .upload_storage import UploadStorage
# 요청 전체 바이트를 세면서 1MiB 씩 복사하는 객체
from .upload_transfer import UploadBudget
# 체크포인트 지문 비교에 쓰는 인식 옵션(Worker.inference_options, 정적 메서드라 객체 없이 부른다)
from .worker import Worker

# 등록을 받는 영상·음성·자막 확장자 집합('.mp4' 처럼 점을 포함한 소문자). 미디어의 단일 출처는
# media_probe.MIME_BY_SUFFIX, 자막은 subtitle_import.SUBTITLE_SUFFIXES 다.
# main 이 GET /api/config 응답의 extensions 로도 내보낸다. 화면의 파일 선택 창은 이 값이 아니라
# index.html 의 #files-input accept 속성으로 거르며, 둘이 같은지는 tests/test_media_probe.py 가 확인한다.
EXTENSIONS = frozenset(MIME_BY_SUFFIX) | SUBTITLE_SUFFIXES


def register_upload_routes(app, *, settings, control, model_factory):
    """업로드·생성 제어 라우트를 app 에 등록한다.

    호출: main.create_app (batch_download_routes·batch_routes·history 라우트 등록 뒤, video_routes 등록 앞)
    입력: settings - config.Settings, control - 앱 전체 상태 변경 잠금(threading.Lock),
          model_factory - 테스트용 가짜 인식 모델 생성기. 있으면 모델 파일 존재 검사를 건너뛴다.
    출력: 없음. app 에 라우트를 붙인다. 라우트 함수는 app.state 의 store·worker·analyses·summaries·questions·
          resetter 를 요청 시점에 읽는다(lifespan 이 서버 시작 때 채운다).
    주의: 아래 등록 순서는 tests/test_behavior_baseline.py 가 고정한 라우트 순서의 일부다.
          라우트 함수는 모두 동기 함수라 FastAPI 가 스레드 풀에서 돌린다. 그래서 control 잠금과
          파일 복사가 이벤트 루프를 막지 않는다.
    """

    # -----------------------------------------------------------------------
    # 업로드
    # -----------------------------------------------------------------------

    @app.post('/api/uploads')
    def uploads(files: list[UploadFile] = File(...), relative_paths: str = Form('[]'),
                batch_id: str = Form('')):
        """영상(또는 음성·자막 파일) 여러 개를 받아 작업 묶음에 등록한다.

        HTTP: POST /api/uploads, multipart/form-data
        호출: 화면 upload.js 의 업로드(XMLHttpRequest 로 진행률을 받으며 files·relative_paths·batch_id 를 보낸다)
        입력: files - 업로드 파일들, relative_paths - 폴더 업로드일 때 각 파일의 상대 경로 JSON 배열
              ('[]' 이면 파일명을 그대로 쓴다), batch_id - 기존 draft 묶음에 추가할 때 그 ID
        출력: {'batch': 묶음 상세 또는 None, 'accepted': 받은 수, 'rejected': [{'name', 'reason'}]}
              → 화면이 받은 영상을 목록에 넣고 거절 사유를 토스트로 보여 준다.
        주의: 파일 하나의 문제(상대 경로·확장자·같은 이름 자막·크기·디코딩·자막 형식 실패, 저장 OSError)는
              그 파일만 거절하고 나머지는 받는다. 예외: BOM 이 붙었는데 내용이 깨진 자막 파일은
              subtitle_import._decode 가 UnicodeDecodeError 를 그대로 올려 아래 except 에 걸리지 않으므로
              요청 전체가 500 으로 끝나고 이번 요청이 받은 파일이 모두 지워진다(지금 코드의 동작).
              단, 요청 전체 용량 초과(UploadLimit)는 요청 전체를 413 으로 거절한다.
        부작용: uploads/<묶음 ID>/<작업 ID>/<원본 파일명> 파일 생성, jobs 행 추가(새 묶음이면 batches 의 draft 행).
        실패(요청 전체): 경로 목록 모양 오류·개수 초과 400, 이미 시작한 묶음 409, 용량 초과 413,
              디스크 여유 부족 507, 묶음 없음 404·휴지통 410(Store.batch·Store.register).
        폴더 업로드: relative_paths[i] 는 files[i] 의 폴더 안 경로다('강의/1주차/a.mp4'). 마지막 조각이
              파일명과 같아야 한다. 경로는 jobs.relative_path 로만 남고 디스크 폴더 구조에는 쓰지 않는다.
        """
        store = app.state.store
        # ── 1. 요청 모양 검사 ──
        # relative_paths 는 비어 있거나('[]'), files 와 길이가 같은 문자열 배열이어야 한다.
        try:
            paths = json.loads(relative_paths)
        except (ValueError, TypeError):
            raise DomainError('파일 경로 목록이 유효하지 않습니다.')
        if (not isinstance(paths, list) or (paths and len(paths) != len(files))
                or not all(isinstance(path, str) for path in paths)):
            raise DomainError('파일 경로와 업로드 파일 수가 일치하지 않습니다.')
        if len(files) > settings.max_files:
            raise DomainError(f'한 번에 최대 {settings.max_files}개까지 업로드할 수 있습니다.')

        # entries - 받은 영상(Store.register 에 넘길 사전들), rejected - 거절한 영상과 사유(화면 토스트용)
        entries, rejected = [], []
        # storage 는 사전 검사를 통과한 뒤에 생긴다. None 이면 finally 가 정리할 폴더가 없다.
        storage = None
        # 같은 폴더에 확장자만 다른 영상·음성이 있는 자막 파일은 받지 않는다(같은 강의를 두 번 처리하지 않게).
        # 이번 요청의 파일과 이미 이 묶음에 등록된 영상을 함께 본다.
        names = [paths[index] if paths else (upload.filename or '') for index, upload in enumerate(files)]
        if batch_id:
            names += [job['relative_path'] or job['name'] for job in store.batch(batch_id)['jobs']]
        media_keys = {_same_name_key(name) for name in names if PurePosixPath(name).suffix.lower() in MIME_BY_SUFFIX}
        # DB 등록이 커밋됐는가. 참이면 finally 가 받은 파일을 남기고 빈 폴더만 지운다.
        committed = False
        try:
            with control:
                # ── 2. 묶음 상태·전체 용량·디스크 여유 사전 검사 ──
                # upload.size 는 multipart 파서가 센 파일별 바이트 수다(모르면 None → 0 으로 센다).
                # 이 시점에 본문은 이미 임시 폴더에 다 받아져 있다(UploadGuard 가 그 과정을 지켰다).
                # 여기서는 그것을 uploads 로 옮겨 쓸 공간이 있는지 본다.
                if batch_id and store.batch(batch_id)['state'] != 'draft':
                    raise DomainError('이미 시작한 작업입니다. 새 작업을 만들어주세요.', 409)
                known_total = sum(upload.size or 0 for upload in files)
                if known_total > settings.upload_max_bytes:
                    raise DomainError('요청 전체 업로드 용량 제한을 초과했습니다.', 413)
                check_space(settings.uploads, settings.upload_reserve_bytes, known_total)
                # 새 묶음의 ID 는 여기서 정한다. 파일을 그 ID 폴더에 먼저 저장하고, 등록 때 같은 ID 를
                # Store.register(new_batch_id=...) 로 넘겨 폴더 이름과 DB 의 묶음 ID 를 맞춘다.
                target_batch_id = batch_id or uuid.uuid4().hex
                storage = UploadStorage(settings.uploads, target_batch_id, existing_batch=bool(batch_id))
                budget = UploadBudget(settings, check_space)

            # ── 3. 파일마다 저장·해시·길이 확인 (실패한 파일만 거절) ──
            # 잠금 밖에서 한다. 수 GB 복사·해시 동안 다른 묶음의 저장·일시중지가 기다리지 않게 한다.
            # 동시 업로드는 UploadGuard 가 하나로 제한하고, 그사이 묶음이 시작·삭제됐으면 register 가 거절한다.
            for index, upload in enumerate(files):
                # path 가 None 이면 아직 저장 폴더를 만들기 전에 거절된 것이다(지울 파일이 없다).
                path = None
                display = upload.filename or '이름 없는 파일'
                try:
                    # 3-1) 상대 경로 검사(store.safe_relative). 폴더 업로드가 아니면 파일명이 곧 상대 경로다.
                    relative = safe_relative(paths[index] if paths else display)
                    if PurePosixPath(relative).name != display:
                        raise DomainError('파일명과 상대 경로의 파일명이 일치하지 않습니다.')
                    # 3-2) 확장자: 파일을 저장하기 전에 거른다(EXTENSIONS = 미디어 MIME_BY_SUFFIX + 자막 SUBTITLE_SUFFIXES).
                    #      자막 파일은 같은 폴더에 같은 이름(확장자 제외)의 영상·음성이 있으면 거절한다.
                    extension = PurePosixPath(display).suffix.lower()
                    if extension not in EXTENSIONS:
                        raise DomainError('지원하지 않는 파일 확장자입니다.')
                    if is_subtitle_source(display) and _same_name_key(relative) in media_keys:
                        raise DomainError(SAME_NAME_SUBTITLE_MESSAGE)
                    # 3-3) 영상 전용 폴더를 만들고 원본 이름 그대로 저장한다. 'xb' 는 이미 있는 파일을 덮어쓰지 않는다.
                    job_id = uuid.uuid4().hex
                    path = storage.create(job_id, display)
                    digest = hashlib.sha256()
                    with path.open('xb') as output:
                        budget.copy(upload.file, output, digest)
                    # 3-4) 저장한 파일을 열어 컨테이너·오디오 트랙·길이(초)를 확인한다.
                    #      자막 파일은 미디어로 열지 않고 자막으로 읽어 형식을 검사한다(길이 = 마지막 자막 끝 + 여유).
                    duration = parse_subtitle(path)[1] if is_subtitle_source(display) else probe(path)
                    entries.append({'id': job_id, 'name': display, 'relative_path': relative,
                                    'path': path, 'duration': duration,
                                    'digest': digest.hexdigest()})
                except (DomainError, OSError) as exc:
                    # W17: 한 파일의 OSError(경로 길이·백신 잠금·권한)는 그 파일만 거절하고 나머지는 받는다
                    reason = (str(exc) if isinstance(exc, DomainError) else
                              '파일을 저장하지 못했습니다. 경로 길이·접근 권한·보안 프로그램을 확인해주세요.')
                    rejected.append({'name': display, 'reason': reason})
                    # 받다 만 파일은 바로 지운다. 지우지 못해도(백신 잠금 등) 나머지 파일은 계속 받고,
                    # 남은 파일은 요청 끝의 cleanup 이나 다음 서버 시작의 remove_orphan_uploads 가 다시 시도한다.
                    try:
                        if path and path.is_file():
                            storage.discard(path)
                    except OSError:
                        logging.error('Rejected upload cleanup failed')
                finally:
                    # multipart 파서가 만든 임시 파일을 닫아 임시 폴더 공간을 바로 돌려준다.
                    upload.file.close()

            with control:
                # ── 4. 받은 파일을 DB 에 한 번에 등록 ──
                # 하나도 받지 못했으면 등록하지 않는다(committed=False 라 finally 가 만든 폴더를 모두 지운다).
                # Store.register 는 한 트랜잭션이다. 실패하면 영상이 하나도 등록되지 않고 예외가 올라간다.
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

        HTTP: POST /api/batches/{batch_id}/start, JSON 본문 StartBody
        호출: 화면 generation-controls.js 의 '생성 시작' 버튼
        입력: body(StartBody) - model('cohere'·'turbo', 기본 Cohere Transcribe = cohere),
              interval_seconds(시간 간격 분할의 초, 1~60 또는 None), segmentation_mode, output_stage(생성 범위).
              output_stage 를 보내지 않으면 StartBody 검증기가 옛 subtitles_only 값으로 채운다(라우트는 output_stage 만 읽는다).
        출력: 묶음 상세 → 화면 처리 현황이 '대기 중'으로 바뀌고 SSE 로 진행률을 받는다.
        부작용: Store.start 가 묶음·영상 상태와 생성 범위 열(subtitles_only·skip_summary·make_questions)을 쓰고,
              Worker.submit_batch 가 묶음을 처리 큐에 넣는다. 다른 묶음이 처리 중이면 그 뒤에 줄을 선다.
        실패: 모델 이름이 ACTIVE_MODELS 에 없음 400, 모델 파일 없음 409(묶음이 자막 파일로만 이루어졌으면 검사하지 않는다),
              Worker 가 작업을 받을 수 없음 503, draft 가 아님 409, 영상 없음 400, 분할 방식과 간격 불일치 400,
              없는 묶음 404, 본문 형식 오류 422.
        """
        # 1) 모델 검사는 잠금 밖에서 한다(디스크만 읽는다). 고른 모델이 없으면 다른 모델로 바꾸지 않고 거절한다.
        if body.model not in ACTIVE_MODELS:
            raise DomainError('모델 선택이 유효하지 않습니다.')
        needs_model = not all(is_subtitle_source(job['name']) for job in app.state.store.batch(batch_id)['jobs'])
        if needs_model and not model_factory and not settings.model_path(body.model):
            location = f'models/{body.model} 또는 SUBTITLE_MODEL_{body.model.upper()}'
            raise DomainError(f'모델 파일이 없거나 불완전합니다: {MODEL_REPOS[body.model]}. {location}를 확인해주세요. 다른 모델로 대체하지 않습니다.', 409)
        # 2) 상태 변경과 큐 넣기를 한 잠금 안에서 한다. Worker 가 죽어 있으면 상태를 바꾸기 전에 503 으로 끝낸다.
        #    output_stage 한 값을 Store 의 세 불리언으로 편다('summary' 는 셋 다 거짓 = 요약까지).
        #    model_identity(저장소·revision)는 영상에 기록되어 재시작·재시도 때 같은 모델인지 확인하는 데 쓰인다.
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

        HTTP: POST /api/batches/{batch_id}/output-stage, JSON 본문 OutputStageBody
        호출: 화면 generation-controls.js 의 생성 범위 슬라이더(일시중지된 작업에서 값을 바꿨을 때만 보낸다)
        입력: body(OutputStageBody) - output_stage 'subtitles'·'chapters'·'summary'·'questions' 중 하나
        출력: 묶음 상세 → 화면 처리 현황의 단계 수·전체 요약 칸·목차 메뉴가 새 범위로 바뀐다.
              늘린 단계는 재시작하면 처리된다(stopped 묶음은 Worker 가 실행하지 않는다).
        부작용: batches 의 범위 세 열을 바꾸고, 목차·요약·문제 요청 행을 등록하거나 cancelled 로 바꾼다(output_stage.py).
              남은 일이 없어지면 묶음 상태를 끝난 상태로 바꾼다. 모두 한 트랜잭션이다.
        실패: stopped 가 아닌 묶음 409, 빠지는 단계를 이미 시작했거나 마친 영상이 있음 409, 없는 묶음 404, 휴지통 410.
        주의: 영상마다 따로 범위를 두지 않는다. 범위는 묶음의 설정이고, 요청 행은 영상 한 개마다 생긴다.
        """
        # Store 가 BEGIN IMMEDIATE 한 번으로 처리한다. 여기서는 다른 상태 변경 요청과 겹치지 않게 잠금만 잡는다.
        with control:
            app.state.store.change_output_stage(batch_id, body.output_stage)
        return app.state.store.batch(batch_id)

    @app.post('/api/batches/{batch_id}/stop')
    def stop_batch(batch_id: str):
        """일시중지를 요청한다. 대기 영상은 바로 stopped, 처리 중 영상은 stop_requested 가 된다.

        HTTP: POST /api/batches/{batch_id}/stop, 본문 없음
        호출: 화면 generation-controls.js 의 '일시중지' 버튼
        실행 중인 목차·요약은 llama-server 를 닫아 바로 끊고 queued 로 되돌린다(재시작 때 이어 한다).
        출력: 진행 상태가 붙은 묶음 상세(Worker.progress_snapshot).
              처리 중 영상이 남아 있는 동안 묶음은 stop_requested 이고, 모두 멈추면 stopped 가 된다.
        실패: 없는 묶음 404, running 이 아닌 묶음(draft 등) 409. 이미 멈췄거나 끝난 묶음
              (states.STOP_IGNORED_BATCH_STATES)은 오류 없이 현재 상태를 돌려준다.
        """
        with control:
            # request_stop 이 실제로 상태를 바꿨을 때만(True) 목차·요약·문제 서비스의 실행을 멈춘다.
            # 같은 요청을 두 번 받아도 안전하다. questions 는 app.state 에 없을 때를 대비해 getattr 로 확인한다.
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
        """작업 초기화 확인 창에 보여 줄 계획을 만든다(ResetJobs.plan). 아무것도 지우지 않는다.

        HTTP: GET /api/batches/{batch_id}/reset-plan
        호출: 화면 generation-controls.js 의 '작업 초기화' 버튼(이 응답으로 확인 창을 띄운 뒤 POST .../reset)
        출력: {'batch_id', 'plan_key', 'names', 'reset_complete', 'retry', 'warning'}
              plan_key - 삭제 대상 목록의 해시. 화면이 확인 뒤 POST .../reset 에 그대로 돌려보낸다.
              retry - 이미 시작했다가 끝내지 못한 초기화가 있으면 True(같은 plan_key 로 이어 한다).
        주의: 읽기 요청이지만 control 잠금을 잡는다. 계획을 만드는 동안 묶음 상태가 바뀌지 않게 하기 위해서다.
        """
        with control:
            return app.state.resetter.plan(batch_id)

    @app.post('/api/batches/{batch_id}/reset')
    def reset_batch(batch_id: str, body: ResetBody):
        """확인한 계획(plan_key)대로 일시중지된 묶음을 통째로 지운다(ResetJobs.reset).

        HTTP: POST /api/batches/{batch_id}/reset, JSON 본문 ResetBody
        호출: 화면 generation-controls.js 가 confirm 창(경고·대상 영상 목록)에서 확인을 받으면 {plan_key, confirm: true} 로 보낸다.
        입력: body(ResetBody) - plan_key(GET .../reset-plan 이 준 SHA256 hex), confirm(반드시 true)
        출력: ResetJobs.reset 의 결과 사전. 이미 끝난 초기화면 {'reset_complete': True, 'batch_id'}.
        부작용: 업로드 사본·체크포인트·렌더·ZIP 을 data/reset_trash 로 옮긴 뒤 지우고, 묶음의 DB 행을 지운다
              (순서와 중단 뒤 이어 하기는 reset_jobs.py 머리의 상태 기계 참고). 사용자 PC 의 원본 영상은 건드리지 않는다.
        실패: 계획을 본 뒤 대상이 바뀌어 plan_key 가 다르면 409.
        """
        with control:
            return app.state.resetter.reset(batch_id, body.plan_key)

    # -----------------------------------------------------------------------
    # 재시작·재시도 (체크포인트에서 이어 인식)
    # -----------------------------------------------------------------------

    @app.post('/api/batches/{batch_id}/restart')
    def restart_batch(batch_id: str, body: RestartBody | None = None):
        """일시중지된(stopped) 묶음을 다시 시작한다.

        HTTP: POST /api/batches/{batch_id}/restart, JSON 본문 RestartBody(생략 가능)
        호출: 화면 generation-controls.js 의 '재개' 버튼(postAllowingRestart: 409 오류 코드 CHECKPOINT_RESTART_REQUIRED 를 받으면
              '처음부터 다시 추론할까요?'를 묻고 allow_from_beginning=true 로 한 번 더 보낸다)
        체크포인트가 있는 영상은 확정된 디코딩 창을 재사용해 이어 인식한다. 체크포인트를 열 수
        없으면 409 로 묻고, 사용자가 allow_from_beginning 으로 확인하면 그 영상만 처음부터 한다.
        입력: body(RestartBody, 없어도 됨) - allow_from_beginning: 체크포인트를 버려도 된다는 사용자 확인
        출력: 진행 상태가 붙은 묶음 상세(Worker.progress_snapshot)
        부작용: Store.restart 가 멈춘 영상을 queued 로, 묶음을 running 으로 바꾸고(확인받은 영상의 체크포인트는 버린다)
              Worker 큐에 묶음을 넣는다. 일시중지 중 늘린 생성 범위의 요청도 이때부터 처리된다.
        실패: Worker 가 작업을 받을 수 없음 503, 모델 파일 없음 409, 체크포인트 사용 불가 409
              (오류 코드 checkpoints.RESTART_REQUIRED), stopped 가 아닌 묶음 409(Store.restart).
        주의: 검사 1·2 는 묶음이 stopped 일 때만 한다. 이미 running 이면 Store.restart 가 False 를 돌려
              큐에 다시 넣지 않고(같은 재시작을 두 번 눌러도 한 번만 처리) 현재 상태만 돌려준다.
        """
        with control:
            app.state.worker.ensure_available()
            batch = app.state.store.batch(batch_id)
            # ── 1. 중지된 영상이 쓰던 모델 파일이 아직 있는지 ──
            # 영상에 기록된 모델(jobs.model)과 저장소(jobs.model_repo)가 지금 설치된 것과 같아야 한다.
            # 다르거나 없으면 다른 모델로 이어 인식하지 않고 거절한다(앞부분과 뒷부분의 모델이 달라지지 않게).
            if batch['state'] == 'stopped' and not model_factory:
                for public in batch['jobs']:
                    if public['state'] == 'stopped' and not is_subtitle_source(public['name']):
                        job = app.state.store.job(public['id'])
                        if not settings.model_path(job['model'], job['model_repo']):
                            raise DomainError('재시작할 로컬 인식 모델이 없습니다. 기존 모델 파일을 확인해주세요.', 409)
            # ── 2. 이미 시작했던 영상의 체크포인트를 열어 본다 ──
            # discard - 사용자 확인을 받아 체크포인트를 버리고 처음부터 할 영상 ID 목록
            discard = []
            if batch['state'] == 'stopped':
                # 지연 import: 테스트가 checkpoints.checkpoint_manager 를 patch 하므로 호출 시점에 이름을 찾는다.
                from .checkpoints import checkpoint_manager
                # started 만 보면 안 된다. 재시작이 started 를 지우므로 '재시작 → 차례 전에 다시 일시중지'한 영상은
                # 체크포인트가 있어도 검사를 건너뛰어, 깨진 체크포인트를 묻지 않고 Worker 에서 실패했다.
                with app.state.store.connection() as db:
                    saved = {row['job_id'] for row in db.execute(
                        'SELECT c.job_id FROM inference_checkpoints c JOIN jobs j ON j.id=c.job_id WHERE j.batch_id=?',
                        (batch_id,))}
                # saved - 이 묶음에서 inference_checkpoints 행이 있는 영상 ID 집합
                for public in batch['jobs']:
                    # 한 번도 시작하지 않았고 체크포인트도 없는 영상은 열어 볼 것이 없다(처음부터 인식한다).
                    if public['state'] != 'stopped' or (public['started'] is None and public['id'] not in saved):
                        continue
                    if is_subtitle_source(public['name']):
                        continue
                    job = app.state.store.job(public['id'])
                    # open(create=False): 체크포인트가 없거나, 모델·옵션 지문이 다르거나, 저장된 오디오가
                    # 손상됐으면 DomainError(409, RESTART_REQUIRED)를 낸다. 인식 옵션은 Worker 가 쓸 것과 같아야 한다.
                    try:
                        checkpoint_manager(app.state.store, settings, job).open(
                            job, Worker.inference_options(job))
                    except DomainError:
                        # 확인이 없으면 그대로 409 를 올려 화면이 묻게 하고, 확인이 있으면 이 영상만 버릴 목록에 넣는다.
                        if not body or not body.allow_from_beginning:
                            raise
                        discard.append(job['id'])
            # ── 3. 상태를 되돌리고 큐에 넣는다 (이미 running 이면 다시 넣지 않는다) ──
            if app.state.store.restart(batch_id, discard):
                app.state.worker.submit_batch(batch_id)
        return app.state.worker.progress_snapshot(app.state.store.batch(batch_id))

    @app.post('/api/videos/{job_id}/retry')
    def retry(job_id: str, body: RestartBody | None = None):
        """실패한(failed) 영상 하나를 다시 인식한다. 체크포인트가 있으면 이어서 한다.

        HTTP: POST /api/videos/{job_id}/retry, JSON 본문 RestartBody(생략 가능)
        호출: 화면 queue-view.js 의 실패 영상 '재시도' 버튼(postAllowingRestart 로 409 확인 뒤 다시 보낸다)
        입력: body(RestartBody, 없어도 됨) - allow_from_beginning: 체크포인트를 버리고 처음부터 해도 된다는 확인
        출력: 그 영상이 속한 묶음의 상세(Store.batch). restart 와 달리 progress_snapshot 을 붙이지 않는다.
        부작용: Store.retry 가 영상을 queued 로, 묶음을 running 으로 바꾸고 Worker 큐에 묶음을 넣는다.
              다른 묶음이 처리 중이어도 받는다(그 뒤에 줄을 선다).
        실패: Worker 가 작업을 받을 수 없음 503, 모델 파일 없음 409, 체크포인트 사용 불가 409(RESTART_REQUIRED),
              failed 가 아닌 영상·일시중지 정리 중·작업 초기화 중 409(Store.retry), 없는 영상 404.
        주의: 재시도 단위는 영상 한 개다. 같은 묶음의 다른 영상 결과는 건드리지 않는다.
        """
        with control:
            app.state.worker.ensure_available()
            job = app.state.store.job(job_id)
            if is_subtitle_source(job['name']):
                # 자막 파일 작업은 인식 모델·체크포인트 없이 자막을 다시 읽는다.
                job = app.state.store.retry(job_id)
                app.state.worker.submit_batch(job['batch_id'])
                return app.state.store.batch(job['batch_id'])
            # 1) 처음 인식할 때 기록한 모델·저장소가 지금도 설치돼 있어야 한다(다른 모델로 바꿔 인식하지 않는다).
            if not model_factory and not settings.model_path(job['model'], job['model_repo']):
                raise DomainError(f"로컬 모델 파일이 없습니다: {job['model_repo']}. 다른 모델로 대체하지 않습니다.", 409)
            from .checkpoints import RESTART_REQUIRED, checkpoint_manager
            # 2) 체크포인트 행이 있을 때만 열어 본다. 없으면 버릴 것이 없으므로 그대로 처음부터 인식한다.
            #    (restart 와 다른 점: 여기서는 원래 오류 문구 대신 한 가지 안내 문구로 바꿔 409 를 낸다.)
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
            # 3) 상태를 되돌리고 묶음을 큐에 넣는다. Worker 는 영상이 아니라 묶음 단위로 큐를 받는다.
            job = app.state.store.retry(job_id, discard_checkpoint=discard)
            app.state.worker.submit_batch(job['batch_id'])
        return app.state.store.batch(job['batch_id'])


# 같은 이름 영상이 있는 자막 파일을 거절할 때 화면 토스트에 보이는 문구(uploads 의 3-2 단계).
SAME_NAME_SUBTITLE_MESSAGE = '같은 폴더에 같은 이름의 영상·음성 파일이 있어 자막 파일은 등록하지 않았습니다.'


def _same_name_key(relative):
    """폴더 + 확장자 뺀 이름(소문자). 같은 강의의 영상과 자막을 알아보는 열쇠다.

    호출: uploads 라우트(media_keys 만들기, 자막 파일 거절 판정)
    입력: relative - '강의/1주차/a.mp4' 모양의 상대 경로 또는 파일명
    출력: '강의/1주차/a' 모양의 소문자 문자열. 대소문자만 다른 이름도 같은 강의로 본다(Windows 파일 이름 규칙).
    """
    path = PurePosixPath(relative)
    return str(path.parent / path.stem).lower()


def _segmentation_mode(body):
    """시작 요청의 자막 분할 방식. 지정이 없으면 간격이 있을 때 'time', 없을 때 'auto'.

    호출: start 라우트
    입력: body - StartBody(segmentation_mode 는 'adaptive'·'auto'·'time' 또는 None, interval_seconds 는 초 또는 None)
    출력: 'adaptive'·'auto'·'time' 중 하나. 방식과 간격이 서로 맞는지는 Store.start 가 검사한다(어긋나면 400).
    """
    return body.segmentation_mode or ('time' if body.interval_seconds is not None else 'auto')
