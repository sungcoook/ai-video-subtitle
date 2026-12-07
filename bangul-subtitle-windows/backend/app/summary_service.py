"""
summary_service.py - 영상별 전체 요약 요청을 저장하고, 단일 Worker 스레드에서 실행·취소·복구한다.

전체 흐름에서의 위치:
  1. 음성 인식이 끝나 자막이 저장되는 그 트랜잭션 안에서 Store.complete → register() 가
     요약 실행 행(summary_runs, pending)을 남긴다(store.summary_registration 이 그 훅이다).
  2. Worker._finish_video 가 목차 단계 다음에 Summaries.recover(job_id, enqueue=False) 로 실행할 ID 를 받아
     바로 execute() 한다. 목차가 아직 없으면 CHAPTERS_REQUIRED 로 보류했다가 목차가 끝난 뒤 진행한다.
  3. execute() → summary_generation.generate (목차 제목·구간 요약 → 최종 문단. 길면 묶음별 부분 요약 뒤 병합)
     → summary_runs.result 에 저장. 화면 위쪽 "전체 요약"은 status() 로 읽는다.
  사용자가 "요약 작성/갱신"을 누르면 POST /api/videos/{id}/summary → request().
  유휴 Worker(큐가 5초 비었을 때, Worker._resume_idle_work)와 서버 시작(main)이 recover() 로 남은 요청을 큐에 올린다.
  결과 단위는 영상 한 개다. 폴더(묶음) 전체를 합친 요약은 없다.

핵심 원칙:
  1. 모델을 부르는 것은 Worker 스레드의 execute() 뿐이다. API 스레드(status·request·cancel)는 DB 만 읽고 쓴다.
  2. 요청 시점의 자막(source_snapshot)·설정 지문(config_fingerprint)·목차(chapter_snapshot)를 행에 고정한다.
     실행 때 셋 중 하나라도 달라졌으면 만들지 않는다. 저장된 요약이 "현재"인지도 같은 셋으로 판정한다.
  3. 한 영상에 활성(pending·queued·running) 행은 하나뿐이다(부분 고유 인덱스 summary_active_video).
  4. 완료된 옛 행은 지우지 않는다. 화면은 가장 최근 completed 행이 현재 입력과 맞을 때만 그 결과를 보여 준다.
  5. 이 클래스는 문제 서비스(question_service.Questions)의 부모다. 표 이름·생성 함수는 클래스 상수로만 가른다.
     그래서 SQL 은 모두 self.RUN_TABLE / self.REVISION 으로 조립한다(값은 코드 상수라 SQL 주입 경로가 아니다).

summary_runs 열 (question_runs 도 revision 열 이름만 다르고 같다):
  id                 실행 ID(uuid4 hex)
  job_id             영상(jobs.id). 영상을 지우면 함께 지워진다(ON DELETE CASCADE)
  summary_revision   영상 안에서 1부터 늘어나는 요청 번호(job_id 와 함께 고유)
  source_revision    요청 시점의 자막 revision(jobs.revision)
  snapshot_hash      고정 입력의 해시(analysis_schema.snapshot_hash)
  source_snapshot    고정 입력 JSON(analysis_schema.capture_source 결과)
  config_fingerprint 설정 지문(summary_generation.fingerprint)
  chapter_snapshot   요청 시점 목차 JSON. 요청 때 완료 목차가 없었으면 NULL 이고 실행 때 채운다
  state / phase      아래 상태 전이
  blocked_reason     보류 사유(CONFIG_CHANGED·MODEL_MISSING·CHAPTERS_REQUIRED) 또는 NULL
  checkpoint         생성 함수가 save() 로 넘긴 JSON. 요약은 입력 해시 셋, 문제는 거기에 목차별 완료 결과가 더 있다
  progress           화면 진행 표시용 JSON({stage, chapter_count, part, part_count})
  result             완료 결과 JSON(외부 schema_version=1)
  error / error_code 화면 오류 문구와 코드
  created / finished 요청 시각과 완료·실패·취소 시각(time.time() 초)

결과 JSON(result, schema_version=1)의 키:
  schema_version, summary_id, summary_revision, source_revision, snapshot_hash, pipeline, model, metrics,
  그리고 생성 함수가 돌려준 키(요약: summary·tags·diagnostics). 문제 서비스는 summary_id 대신 question_id 다.
  사용자가 수정 모드에서 요약을 직접 고치면 analysis_overview 가 이 result 를 고쳐 쓴다.

상태 전이 (summary_runs.state 하나로 요청과 실행을 함께 표현한다):
  pending ──(recover)──> queued → running → completed | failed | cancelled
  pending/queued ──(새 요청·설정 변경)──> cancelled  (새 pending 행이 대신한다)
  running ──(서버 종료·일시중지 중단)──> queued  (다음 실행 때 처음부터 다시 만든다. 체크포인트에는 입력 해시만 있다)
  phase(화면 단계): waiting_worker / waiting_resource → loading → summary → saving → completed
    (실패·취소는 phase 도 failed·cancelled. 문제 서비스는 summary 자리에 question_generation 이 온다)
  pending/queued ──(목차가 없고 목차 작업도 없음)──> failed (SUMMARY_CHAPTERS_REQUIRED, recover 에서)
  queued/running ──(상태 저장 실패)──> failed (STORAGE_FAILED, storage_failed 에서)

주요 공개 함수:
    register(db, job_id, token)  - 호출자 트랜잭션 안에서 pending 행 하나를 만든다
    Summaries.status(job_id)     - 화면용 상태·결과
    Summaries.request(job_id)    - 사용자 요청
    Summaries.recover(job_id)    - pending → queued, Worker 에 알림
    Summaries.cancel(job_id)     - 사용자 취소
    Summaries.execute(run_id)    - Worker 스레드에서 실제 생성
    Summaries.storage_failed(..) - 상태 저장 실패 복구
    (pause·close 는 derived_runs.RunService 에 있다)

목차 서비스(analysis_service.Analyses)와의 차이:
  - 요청 행이 따로 없다. analysis 는 analysis_requests(pending) → analysis_runs(queued…) 두 테이블이지만
    요약은 summary_runs 한 테이블에 pending 상태로 요청을 둔다. 한 영상에 활성 행은 하나뿐이다
    (summary_active_video 부분 고유 인덱스).
  - 진단 로그: 실패 원인을 .state/summary-errors.jsonl(diagnostics.ErrorLog)에 남긴다.
  - finished 열: 완료·실패·취소 시각을 기록한다.
  - claim 방식: execute 가 "state='queued' 인 행"을 SELECT 로 확인한 뒤 UPDATE 하며 rowcount 를 검사하지 않는다
    (같은 BEGIN IMMEDIATE 트랜잭션·같은 lock 안이라 그사이 다른 쓰기가 끼어들 수 없다).
  - storage_failed: 상태 저장 자체가 실패했을 때 Worker 가 부르는 복구 경로가 있다.
  - 목차 의존: 요약은 완료된 목차가 있어야 한다(chapter_snapshot 에 요청 시점 목차를 고정한다).

의존:
    analysis_schema    - 고정 입력(snapshot) 읽기·검증·해시
    summary_generation - generate, fingerprint, PIPELINE
    summary_context    - capture_chapters, chapter_digest, prepare_chapters
    diagnostics        - ErrorLog, exception_frames
    derived_runs       - RunService(잠금·취소 신호·claim·끊김 처리), RUNNABLE_JOB, blocked_reason, metric_delta
    history            - ensure_job_visible (없는 영상·휴지통 묶음의 요청 거부)
    stage_times        - 단계별 걸린 시간 기록
    states             - DERIVED_PENDING_STATES (활성 상태 묶음)
    errors             - DomainError (화면 문구·HTTP 상태가 붙은 오류)
    이 파일을 쓰는 모듈: main(생성·연결), worker(main 이 붙인 객체로 recover·execute·status·storage_failed 호출),
                         store·output_stage(register), analysis_routes(API), upload_routes(일시중지 때 pause),
                         question_service(상속), analysis_overview(Summaries.saved_is_current·status 호출, 표 직접 수정),
                         workflow_status·analysis_compat·reset_jobs(summary_runs 표를 직접 읽음)
"""
import json        # 고정 입력·목차·체크포인트·진행·결과를 TEXT 열에 JSON 으로 저장
import threading   # 실행별 취소 신호(threading.Event)
import time        # created·finished 열(time.time() 초)
import uuid        # 실행 ID(uuid4 hex)

from . import stage_times   # 처리 현황의 단계별 시간(enter 로 시작, RunService._release 가 닫는다)
# capture_source: DB 의 지금 자막을 고정 입력으로 읽는다, layout_matches: 저장본과 지금 자막의 구성(줄 ID·시각)이 같은가,
# snapshot_hash: 고정 입력 해시, validate_source: 저장된 고정 입력 JSON 검증, SourceContractError: 자막을 읽지 못함
from .analysis_schema import capture_source, layout_matches, snapshot_hash, validate_source, SourceContractError
from .history import ensure_job_visible   # 없는 영상·휴지통 묶음이면 DomainError
from .states import DERIVED_PENDING_STATES   # ('pending', 'queued', 'running')
# RunService: 실행 행 서비스 공통 뼈대(부모 클래스), RUNNABLE_JOB: recover 의 "실행 가능한 영상" SQL 조건,
# blocked_reason: CONFIG_CHANGED·MODEL_MISSING 판정, metric_delta: 이번 실행의 모델 측정치 증가분
from .derived_runs import RUNNABLE_JOB, RunService, blocked_reason, metric_delta
from .errors import DomainError
# 요약 생성 함수와 지문·파이프라인 이름. 클래스 상수 GENERATE·FINGERPRINT·PIPELINE 의 기본값이다(문제 서비스가 바꾼다).
from .summary_generation import generate, fingerprint, PIPELINE
# capture_chapters: DB 의 최근 완료 목차를 읽어 검증, prepare_chapters: 고정해 둔 목차 검증, chapter_digest: 목차 해시
from .summary_context import capture_chapters, chapter_digest, prepare_chapters
# ErrorLog: 실패 진단 JSONL 기록기, exception_frames: 예외의 스택 위치(문구 없이)
from .diagnostics import ErrorLog, exception_frames

# 아직 끝나지 않은 실행의 state 값: ('pending', 'queued', 'running'). 한 영상에 이 상태의 행은 하나뿐이다.
ACTIVE_STATES = DERIVED_PENDING_STATES
# 진단 로그에 남기는 오류 문구의 글자 상한. DomainError 문구만 남기며 그 밖의 예외 문구는 남기지 않는다
# (_record_failure). 경험적 값.
ERROR_MESSAGE_LOG_CHARS = 240

# pending 행 삽입문. {table}·{revision} 은 서비스 상수(summary_runs/summary_revision, question_runs/question_revision)다.
# 값 9개 순서: id, job_id, revision 번호, source_revision, snapshot_hash, source_snapshot, config_fingerprint,
#              chapter_snapshot, created. state='pending', phase='waiting_worker' 로 시작한다.
_INSERT_RUN = """INSERT INTO {table}(id,job_id,{revision},source_revision,snapshot_hash,
    source_snapshot,config_fingerprint,chapter_snapshot,state,phase,created)
    VALUES (?,?,?,?,?,?,?,?,'pending','waiting_worker',?)"""


def register(db, job_id, token, table='summary_runs', revision='summary_revision'):
    """지금 저장된 자막으로 pending 요약 행을 하나 만들고 그 ID 를 돌려준다.

    호출: Store.complete (STT 결과를 저장하는 BEGIN IMMEDIATE 트랜잭션 안), Summaries.request,
          output_stage.register_added (일시중지 중 생성 범위를 늘릴 때),
          question_service.register (table·revision 만 바꿔 부른다)
    입력: db - 호출자의 트랜잭션 연결, job_id - 영상 ID, token - 설정 지문(FINGERPRINT 결과)
          table·revision - 실행 행 표와 그 번호 열 이름
    출력: 새 실행 ID(uuid4 hex). 커밋은 호출자가 한다.
    주의: STT 저장 트랜잭션 안에서 불리므로 토크나이저·모델·네이티브 작업을 하지 않는다.
          완료 목차가 아직 없으면 chapter_snapshot=NULL 로 두고, 실행 시점에 목차를 다시 읽는다.
          자막을 읽지 못하면 capture_source 의 SourceContractError 가 그대로 올라간다.
          그 영상에 활성 행이 이미 있으면 부분 고유 인덱스에 걸린다(호출자가 먼저 옛 활성 행을 정리한다).
    """
    source = capture_source(db, job_id)
    # STT 직후에는 목차가 아직 없는 것이 정상이다. 그때는 NULL 로 두고 execute 가 채운다.
    try:
        chapters = json.dumps(capture_chapters(db, source), ensure_ascii=False)
    except (DomainError, SourceContractError):
        chapters = None
    run_id = uuid.uuid4().hex
    # 영상 안에서 다음 요청 번호(1부터). 호출자의 쓰기 트랜잭션 안이라 다른 요청과 겹치지 않는다.
    number = db.execute(f'SELECT coalesce(max({revision}),0)+1 FROM {table} WHERE job_id=?',
                        (job_id,)).fetchone()[0]
    db.execute(_INSERT_RUN.format(table=table, revision=revision),
               (run_id, job_id, number, source.source_revision, snapshot_hash(source),
                source.model_dump_json(), token, chapters, time.time()))
    return run_id


class Summaries(RunService):
    """영상별 전체 요약 서비스. main.build_services 가 하나 만들어 app.state.summaries 와 worker.summaries 에 둔다.

    Attributes:
        store:          DB 연결을 주는 Store
        worker:         단일 Worker(ensure_available·stop_event·submit_summary 를 쓴다)
        model:          요약용 텍스트 모델(LlamaTextModel 또는 테스트 대역). fingerprint·identity·readiness()·close() 를 쓴다
        diagnostic_log: 실패 진단 JSONL(ErrorLog) 또는 None
        잠금·취소 신호·큐 알림 상태(lock·events·active·notified·paused·stopping)는 RunService 설명 참고.
    스레드: status·request·cancel·pause 는 API 스레드, execute·storage_failed 는 Worker 스레드,
            recover 는 양쪽에서 불린다. 메모리 상태(active·events·notified)는 self.lock 안에서만 바꾼다.
    """

    # 문제 서비스(question_service.Questions)가 같은 흐름을 표 이름·생성 함수만 바꿔 쓴다.
    # GENERATE(source, model, check, *, checkpoint, save, phase, chapters, progress) → 결과 dict
    # FINGERPRINT(model) → 설정 지문 문자열, PIPELINE → 결과·상태 응답에 싣는 파이프라인 이름
    RUN_TABLE = 'summary_runs'
    REVISION = 'summary_revision'
    KIND = 'summary'          # 인덱스 이름({KIND}_pending 등)·진단 이벤트({KIND}_failed)·결과 키({KIND}_id)·기본 오류 코드({KIND}_FAILED) 접두
    LABEL = '전체 요약'       # 화면·오류 문구
    STAGE = 'summary'         # stage_times 단계 이름
    GENERATE = staticmethod(generate)
    FINGERPRINT = staticmethod(fingerprint)
    PIPELINE = PIPELINE

    def __init__(self, store, worker, model, *, auto_enabled, diagnostic_path=None):
        """표를 준비하고, 서버가 꺼질 때 남은 실행을 정리하고, STT 완료 훅을 건다.

        입력: auto_enabled    - True 면 STT 가 끝날 때 자동으로 요청 행을 남긴다(Store 의 등록 훅 설치)
              diagnostic_path - 실패 진단 JSONL 경로(요약 .state/summary-errors.jsonl, 문제 question-errors.jsonl)
        부작용(DB): 1) 표·인덱스 생성(없을 때만) 2) 없는 열 추가 3) running → queued
                    4) 지문이 다른 pending·queued 행을 cancelled 로 닫고 같은 고정 입력의 새 pending 행으로 교체
        주의: 3)·4)는 한 BEGIN IMMEDIATE 트랜잭션이다. 완료·실패·취소된 옛 행은 지문이 달라도 건드리지 않는다
              (옛 결과는 status 가 '낡음'으로 판정할 뿐 지우지 않는다).
        """
        self.store, self.worker, self.model = store, worker, model
        self.diagnostic_log = ErrorLog(diagnostic_path) if diagnostic_path else None
        self._init_runs()
        with store.connection() as db:
            # 인덱스 둘: {KIND}_pending(state,created) 은 recover 의 대기 행 스캔용,
            # {KIND}_active_video 는 "한 영상에 활성 행 하나"를 DB 가 보장하게 하는 부분 고유 인덱스다.
            db.executescript(f"""CREATE TABLE IF NOT EXISTS {self.RUN_TABLE} (
                id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                {self.REVISION} INTEGER NOT NULL, source_revision INTEGER NOT NULL,
                snapshot_hash TEXT NOT NULL, source_snapshot TEXT NOT NULL, config_fingerprint TEXT NOT NULL,
                state TEXT NOT NULL, phase TEXT NOT NULL, blocked_reason TEXT,
                checkpoint TEXT NOT NULL DEFAULT '{{}}', result TEXT, error TEXT, error_code TEXT,
                created REAL NOT NULL, finished REAL, UNIQUE(job_id,{self.REVISION}));
                CREATE INDEX IF NOT EXISTS {self.KIND}_pending ON {self.RUN_TABLE}(state,created);
                CREATE UNIQUE INDEX IF NOT EXISTS {self.KIND}_active_video ON {self.RUN_TABLE}(job_id)
                    WHERE state IN ('pending','queued','running');""")
            # 추가 전용 마이그레이션: chapter_snapshot·progress 열은 위 CREATE TABLE 에 없고 여기서 더한다
            # (새 DB 도 이 경로로 생긴다). 열을 지우거나 형을 바꾸는 마이그레이션은 하지 않는다.
            columns = {row['name'] for row in db.execute(f'PRAGMA table_info({self.RUN_TABLE})')}
            for name, definition in (('chapter_snapshot', 'TEXT'), ('progress', "TEXT NOT NULL DEFAULT '{}'")):
                if name not in columns:
                    db.execute(f'ALTER TABLE {self.RUN_TABLE} ADD COLUMN {name} {definition}')
            db.execute('BEGIN IMMEDIATE')
            # 서버가 실행 도중 꺼졌다면 그 실행은 다시 대기열로 돌린다. 이 시점에는 Worker 가 아직 돌지 않으므로
            # running 행은 모두 지난 실행의 흔적이다. checkpoint 는 그대로 남아 생성 함수가 이어 쓸 수 있다.
            db.execute(f"UPDATE {self.RUN_TABLE} SET state='queued',phase='waiting_worker' WHERE state='running'")
            # 아직 시작하지 않은 요청만 현재 설정으로 갈아 끼운다. 고정 입력과 옛 행은 남기고,
            # 다른 모델·프롬프트의 체크포인트는 재사용하지 않는다(새 행의 checkpoint 는 비어 있다).
            token = self.FINGERPRINT(model)
            old = db.execute(f"SELECT * FROM {self.RUN_TABLE} WHERE state IN ('pending','queued') "
                             "AND config_fingerprint<>?", (token,)).fetchall()
            for row in old:
                # 옛 행을 먼저 닫아야 부분 고유 인덱스(활성 행 하나)에 걸리지 않고 새 행을 넣을 수 있다.
                db.execute(f"UPDATE {self.RUN_TABLE} SET state='cancelled',phase='cancelled',finished=? WHERE id=?",
                           (time.time(), row['id']))
                revision = db.execute(f'SELECT max({self.REVISION})+1 FROM {self.RUN_TABLE} WHERE job_id=?',
                                      (row['job_id'],)).fetchone()[0]
                db.execute(_INSERT_RUN.format(table=self.RUN_TABLE, revision=self.REVISION),
                           (uuid.uuid4().hex, row['job_id'], revision, row['source_revision'],
                            row['snapshot_hash'], row['source_snapshot'], token,
                            row['chapter_snapshot'], time.time()))
        if auto_enabled:
            # Store.complete 가 STT 결과를 저장하는 트랜잭션 안에서 이 지문으로 요약 요청을 남긴다.
            self._install_registration(store, lambda: self.FINGERPRINT(model))

    # ---------------------------------------------------------------------------
    # 조회
    # ---------------------------------------------------------------------------

    def status(self, job_id):
        """GET /api/videos/{id}/summary 응답. 화면의 전체 요약 영역이 이 값으로 그려진다.

        호출: analysis_routes(GET, 그리고 request·cancel 의 반환값), Worker._finish_video(이 영상에서 기다릴지 판단),
              analysis_overview.save(수정 저장 뒤 최신 상태 반환)
        입력: job_id - 영상 ID. 없으면 DomainError 404.
        출력(dict):
          status:    unavailable | queued | running | completed | failed | cancelled | stale
                     (pending 은 화면에 queued 로 보인다. unavailable 은 요청 행이 하나도 없다는 뜻이다)
          available: 저장된 요약이 지금 자막·설정·목차와 모두 맞을 때만 True → result 를 함께 준다
          freshness: current | stale(낡은 요약이 있거나 옛 자막용 요청) | none
          result:    available 일 때 가장 최근 completed 행의 결과 JSON, 아니면 None
          request_config_current: 가장 최근 요청의 설정 지문이 지금 설정과 같은가
          source_revision / requested_source_revision: 지금 자막 revision / 가장 최근 요청이 고정한 revision
          phase·blocked_reason: 가장 최근 요청의 화면 단계·보류 사유(옛 자막용 요청이면 None)
          run_id·progress·error·error_code: 가장 최근 요청 행의 값
          pipeline·model·resource: 파이프라인 이름, 모델 식별 정보, 모델 준비 상태(model.readiness())
        주의: latest(가장 최근 요청)와 saved(가장 최근 완료)는 다른 행일 수 있다. 다시 만드는 중에도
              옛 완료 결과가 현재 입력과 맞으면 result 로 계속 보인다.
              읽기만 한다(BEGIN 으로 한 스냅샷에서 읽어 행들이 서로 어긋나지 않게 한다).
        """
        token = self.FINGERPRINT(self.model)
        with self.store.connection() as db:
            db.execute('BEGIN')
            job = db.execute('SELECT revision FROM jobs WHERE id=?', (job_id,)).fetchone()
            if not job:
                raise DomainError('영상을 찾을 수 없습니다.', 404)
            latest = db.execute(f'SELECT * FROM {self.RUN_TABLE} WHERE job_id=? ORDER BY {self.REVISION} DESC LIMIT 1',
                                (job_id,)).fetchone()
            saved = db.execute(f"SELECT * FROM {self.RUN_TABLE} WHERE job_id=? AND state='completed' "
                               f"ORDER BY {self.REVISION} DESC LIMIT 1", (job_id,)).fetchone()
            ready = self.saved_is_current(db, job_id, job, saved, token)

            # ── 화면 상태 ──
            # 기본은 가장 최근 요청의 state 다. 그 요청이 completed 인데 저장본이 지금 입력과 맞지 않으면 stale 이다.
            # 진행 중·실패·취소는 그 상태가 더 중요한 정보라 stale 로 덮지 않는다.
            status = latest['state'] if latest else 'unavailable'
            if saved and not ready and status not in ('pending', 'queued', 'running', 'failed', 'cancelled'):
                status = 'stale'
            # 자막 구성(줄 ID·시각)이 다른 옛 저장본을 기다리는 요청은 현재 요약이 될 수 없다.
            # 그 phase·보류 사유는 옛 요청 이야기라 화면에 보여 주지 않는다.
            old_layout = bool(latest) and not layout_matches(db, job_id, latest['source_revision'],
                                                             latest['source_snapshot'])
            outdated = status in ('pending', 'queued') and old_layout
            if outdated:
                status = 'stale'
            # 신선도: 맞는 저장본이 있으면 current, 맞지 않는 저장본이나 옛 자막용 요청만 있으면 stale, 아무것도 없으면 none
            if ready:
                freshness = 'current'
            elif saved or old_layout:
                freshness = 'stale'
            else:
                freshness = 'none'
            visible = latest and not outdated
            return dict(
                status='queued' if status == 'pending' else status,
                pipeline=self.PIPELINE, model=self.model.identity,
                request_config_current=bool(latest and latest['config_fingerprint'] == token),
                available=ready, source_revision=job['revision'],
                requested_source_revision=latest['source_revision'] if latest else None,
                freshness=freshness,
                result=json.loads(saved['result']) if ready else None,
                phase=latest['phase'] if visible else None,
                run_id=latest['id'] if latest else None,
                progress=json.loads(latest['progress']) if latest else {},
                error=latest['error'] if latest else None,
                error_code=latest['error_code'] if latest else None,
                blocked_reason=latest['blocked_reason'] if visible else None,
                resource=self.model.readiness())

    @staticmethod
    def saved_is_current(db, job_id, job, saved, token):
        """저장된 완료 요약이 지금 자막 구성·설정 지문·목차 해시와 모두 같은가.

        문구만 고친 저장은 요약을 낡게 하지 않는다(layout_matches). 고친 문구는 사용자가 요약을 직접 고쳐 반영한다.

        호출: status (같은 읽기 트랜잭션 안), analysis_overview.save(사용자가 요약을 고쳐 저장할 수 있는지, 쓰기 트랜잭션 안)
        입력: db - 트랜잭션 안의 연결, job - jobs 행(revision 포함), saved - 가장 최근 completed 행 또는 None,
              token - 지금 설정 지문
        출력: 세 조건이 모두 맞으면 True.
              1) 설정 지문이 같다 2) 자막 구성(영상·줄 ID·시각)이 같다
              3) 결과의 diagnostics.chapter_hash 가 지금 완료 목차의 chapter_digest 와 같다
        주의: 지금 목차를 읽지 못하거나(목차 없음·자막과 어긋남) 저장 결과가 손상돼 있으면 예외 대신 False 다.
              job 인자는 쓰지 않는다(호출 형태를 맞추려고 받는다).
        """
        if not (saved and saved['config_fingerprint'] == token
                and layout_matches(db, job_id, saved['source_revision'], saved['source_snapshot'])):
            return False
        try:
            chapters = capture_chapters(db, capture_source(db, job_id))
            return json.loads(saved['result'])['diagnostics'].get('chapter_hash') == chapter_digest(chapters)
        except (DomainError, SourceContractError, ValueError, KeyError, TypeError):
            return False

    # ---------------------------------------------------------------------------
    # 요청과 복구
    # ---------------------------------------------------------------------------

    def request(self, job_id):
        """사용자의 "요약 작성/갱신" 요청. 지금 저장된 자막·목차로 새 pending 행을 만들고 실행을 시도한다.

        - 아직 시작 전인 옛 요청(pending·queued)이 입력·설정이 다르면 취소하고 새로 만든다.
        - 같은 입력으로 진행 중이면 그대로 둔다. 다른 입력으로 진행 중이면 409(먼저 취소해야 한다).
        - 같은 입력·목차로 이미 완료됐으면 새로 만들지 않는다.
        - 같은 입력·목차로 실패·취소됐던 실행의 체크포인트는 새 행에 옮긴다
          (요약은 입력 해시뿐이고, 문제는 이미 만든 목차별 결과가 들어 있어 그 목차를 다시 만들지 않는다).

        호출: analysis_routes 의 POST /api/videos/{id}/summary (API 스레드). 문제 서비스는 이 경로를 쓰는 API 가 없다.
        입력: job_id - 영상 ID
        출력: status(job_id) 와 같은 dict
        실패(DomainError): Worker 를 쓸 수 없음(ensure_available), 영상 없음·휴지통(ensure_job_visible),
              자막을 고정 입력으로 읽지 못함(SourceContractError 의 status 그대로),
              다른 입력으로 진행 중 409.
        주의: self.lock 과 BEGIN IMMEDIATE 안에서 읽고 쓴다(Worker 의 claim·완료 기록과 섞이지 않게).
              "같은 입력"은 자막 해시와 설정 지문이 같다는 뜻이고 목차는 따로(binding) 본다.
              목차가 아직 없어도 행은 만든다. 그때는 recover 가 CHAPTERS_REQUIRED 로 보류하거나 실패로 닫는다.
        """
        self.worker.ensure_available()
        with self.lock, self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            # 1) 영상 확인과 지금 자막·설정·목차의 해시 계산
            ensure_job_visible(db, job_id)
            try:
                source = capture_source(db, job_id)
            except SourceContractError as exc:
                raise DomainError(str(exc), exc.status) from None
            digest, token = snapshot_hash(source), self.FINGERPRINT(self.model)
            try:
                binding = chapter_digest(capture_chapters(db, source))
            except (DomainError, SourceContractError):
                binding = None
            # 2) 가장 최근 요청과 비교해 새 행이 필요한지 정한다
            previous = db.execute(f'SELECT * FROM {self.RUN_TABLE} WHERE job_id=? ORDER BY {self.REVISION} DESC LIMIT 1',
                                  (job_id,)).fetchone()
            if previous:
                same = previous['snapshot_hash'] == digest and previous['config_fingerprint'] == token
                if previous['state'] in ('pending', 'queued') and not same:
                    # 아직 시작 전: 옛 요청을 현재 저장본 요청으로 대체한다.
                    db.execute(f"UPDATE {self.RUN_TABLE} SET state='cancelled',phase='cancelled',finished=? WHERE id=?",
                               (time.time(), previous['id']))
                    self.notified.discard(previous['id'])
                elif previous['state'] in ACTIVE_STATES:
                    # 여기 오는 경우: running(입력 무관) 또는 같은 입력의 pending·queued.
                    # 실행 중인 생성을 요청만으로 끊지 않는다. 사용자가 먼저 취소해야 한다.
                    if not same:
                        raise DomainError(f'진행 중인 {self.LABEL}을 취소한 뒤 최신 저장본으로 갱신해주세요.', 409)
                    return self.status(job_id)
                # 이미 같은 자막·설정·목차로 완료된 결과가 있으면 모델을 다시 돌리지 않는다.
                if (same and previous['state'] == 'completed'
                        and binding == json.loads(previous['result']).get('diagnostics', {}).get('chapter_hash')):
                    return self.status(job_id)
            # 3) 새 pending 행. 직전 실행이 같은 입력·목차에서 실패·취소됐다면 그 체크포인트를 물려준다.
            run_id = register(db, job_id, token, self.RUN_TABLE, self.REVISION)
            if (previous and previous['state'] in ('failed', 'cancelled') and same
                    and binding == json.loads(previous['checkpoint']).get('chapter_hash')):
                db.execute(f'UPDATE {self.RUN_TABLE} SET checkpoint=? WHERE id=?', (previous['checkpoint'], run_id))
        # 4) 트랜잭션을 닫은 뒤 전체 스캔으로 queued 로 올리고 Worker 큐에 알린다(job_id 를 주지 않으므로
        #    같은 묶음에 STT 중인 영상이 있으면 그 뒤로 미뤄진다).
        self.recover()
        return self.status(job_id)

    def recover(self, job_id=None, *, enqueue=True):
        """실행할 수 있는 pending·queued 요약을 queued 로 올리고, 새로 알린 실행 ID 목록을 돌려준다.

        입력: job_id  - 지정하면 그 영상만, None 이면 전체 스캔(같은 묶음에 STT 중인 영상이 있으면 미룬다)
              enqueue - True 면 Worker 큐에 넣는다. Worker 가 영상 처리 중 직접 부를 때는 False
        보류 사유(blocked_reason, phase='waiting_resource'):
          CONFIG_CHANGED    - 요청 이후 모델·설정이 바뀌었다
          MODEL_MISSING     - 로컬 모델 파일이 없다
          CHAPTERS_REQUIRED - 목차가 아직 없거나 맞지 않지만 목차 작업이 진행·대기 중이다
        목차가 맞지 않는데 목차 작업도 없으면 그 요약은 SUMMARY_CHAPTERS_REQUIRED 로 실패 처리한다
        (문제 서비스도 이 메서드를 그대로 써서 문제 행의 오류 코드도 SUMMARY_CHAPTERS_REQUIRED 다. 문구만 LABEL 로 바뀐다).

        호출: request(요청 직후), main(서버 시작), Worker._resume_idle_work(큐가 5초 비었을 때, 전체 스캔),
              Worker._finish_video(job_id 지정, enqueue=False 로 받아 그 자리에서 execute)
        출력: 이번에 새로 알린 실행 ID 목록(오래된 요청부터). 서버 종료 중이면 아무것도 하지 않고 None 이다
              (호출자는 `or []` 로 받는다).
        부작용(DB): blocked_reason·phase 갱신, pending → queued, 목차를 구할 길이 없는 행은 failed.
        주의: self.lock 과 BEGIN IMMEDIATE 안에서 돈다. 이미 알린 실행(notified)은 다시 알리지 않는다.
              대상은 초기화·일시중지 중이 아니고 휴지통에 없는 묶음의 영상뿐이다(derived_runs.RUNNABLE_JOB).
              보류된 행은 pending(또는 queued)인 채 남고, 다음 스캔에서 사유가 풀리면 진행한다.
        """
        # 서버가 내려가는 중이면 새 실행을 올리지 않는다(올려도 실행되지 못하고 notified 만 남는다).
        if self.stopping.is_set() or self.worker.stop_event.is_set():
            return
        available, token = self.model.readiness()['available'], self.FINGERPRINT(self.model)
        with self.lock, self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            # RUNNABLE_JOB 의 ? 세 개가 모두 job_id 다: "지정 안 했거나 그 영상", "지정했거나 묶음에 STT 중 영상 없음".
            rows = db.execute(f"""SELECT s.* FROM {self.RUN_TABLE} s JOIN jobs j ON j.id=s.job_id
                JOIN batches b ON b.id=j.batch_id WHERE s.state IN ('pending','queued')
                AND {RUNNABLE_JOB} ORDER BY s.created""", (job_id, job_id, job_id)).fetchall()
            notify = []
            for row in rows:
                # 1) 공통 보류 사유: 설정이 바뀌었거나 모델 파일이 없다.
                reason = blocked_reason(row['config_fingerprint'], token, available)
                if reason is None:
                    # 2) 목차 확인: 요청 때 고정한 목차가 있으면 그것이 고정 자막과 맞는지,
                    #    없으면 지금 완료 목차를 읽을 수 있는지 본다(여기서는 읽어 보기만 하고 저장은 execute 가 한다).
                    try:
                        source = validate_source(row['source_snapshot'], require_text=True)
                        if row['chapter_snapshot']:
                            prepare_chapters(source, json.loads(row['chapter_snapshot']))
                        else:
                            capture_chapters(db, source)
                    except (DomainError, SourceContractError, ValueError, TypeError):
                        # 목차가 없거나 맞지 않는다. 목차 작업(analysis_runs 의 queued·running, analysis_requests 의
                        # pending)이 남아 있으면 기다리고, 없으면 기다려도 오지 않으므로 실패로 닫아 사용자에게 알린다.
                        chapter_work = db.execute(
                            "SELECT 1 FROM analysis_runs WHERE job_id=? AND state IN ('queued','running') "
                            "UNION ALL SELECT 1 FROM analysis_requests WHERE job_id=? AND state='pending'",
                            (row['job_id'], row['job_id'])).fetchone()
                        if not chapter_work:
                            db.execute(f"UPDATE {self.RUN_TABLE} SET state='failed',phase='failed',blocked_reason=NULL,"
                                       "error_code='SUMMARY_CHAPTERS_REQUIRED',error=?,finished=? WHERE id=?",
                                       (f'현재 자막과 대응하는 목차·제목을 먼저 준비한 뒤 {self.LABEL}을 다시 요청해주세요.',
                                        time.time(), row['id']))
                            continue
                        reason = 'CHAPTERS_REQUIRED'
                phase = 'waiting_resource' if reason else 'waiting_worker'
                # 유휴 스캔(5초)마다 같은 값을 다시 쓰지 않는다(쓰기 잠금·WAL 증가 방지).
                if (reason, phase) != (row['blocked_reason'], row['phase']):
                    db.execute(f'UPDATE {self.RUN_TABLE} SET blocked_reason=?,phase=? WHERE id=?', (reason, phase, row['id']))
                # 3) 보류 중이면 pending 그대로 두고, 이미 Worker 에 알린 실행은 두 번 알리지 않는다.
                if reason or row['id'] in self.notified:
                    continue
                # 4) 실행 가능: queued 로 올리고 알림 목록에 넣는다(서버 재시작 뒤의 queued 행도 여기서 다시 알린다).
                db.execute(f"UPDATE {self.RUN_TABLE} SET state='queued' WHERE id=?", (row['id'],))
                self.notified.add(row['id'])
                notify.append(row['id'])
        # 큐에 넣는 일은 트랜잭션·잠금 밖에서 한다. 넣지 못하면 _enqueue 가 notified 에서 빼 다음 스캔이 다시 알린다.
        if enqueue:
            self._enqueue(notify)
        return notify

    def _submit(self, run_id):
        """실행 ID 를 Worker 큐에 (JOB_SUMMARY, run_id) 로 넣는다. RunService._enqueue 가 부른다(문제 서비스가 재정의)."""
        self.worker.submit_summary(run_id)

    @staticmethod
    def _install_registration(store, token):
        """Store.complete 가 STT 결과 저장 트랜잭션 안에서 이 지문으로 요약 요청을 남기게 한다.

        입력: token - 인자 없이 부르면 지금 설정 지문을 돌려주는 함수(값이 아니라 함수다. 부를 때마다 다시 계산한다)
        주의: Store 는 묶음의 생성 범위가 요약을 포함할 때만 이 훅을 부른다. 문제 서비스는 question_registration 에 건다.
        """
        store.summary_registration = token

    def cancel(self, job_id):
        """POST .../summary/cancel. 활성 요약을 취소하고, 실행 중이면 모델 프로세스를 멈춘다.

        호출: analysis_routes (API 스레드)
        출력: status(job_id). 영상이 없으면 Store.job 의 오류가 올라간다.
        부작용: 그 영상의 pending·queued·running 행을 모두 cancelled 로 닫고 finished 를 적는다.
                지금 Worker 가 돌리는 실행이면 취소 신호(events)를 켜고 model.close() 로 llama-server 를 닫는다.
        주의: 취소 신호를 켜는 일과 행을 닫는 일을 같은 잠금·트랜잭션에서 한다. Worker 쪽 _update 는
              state='running' 인 행만 바꾸므로, 취소 뒤 도착한 완료·실패 기록은 이 행을 덮어쓰지 못한다.
              model.close() 는 잠금 밖에서 부른다(프로세스 종료를 기다리는 동안 다른 API 를 막지 않는다).
        """
        self.store.job(job_id)
        with self.lock, self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')  # 읽고 고치는 사이에 Worker 의 완료 기록이 끼어들지 못하게 한다
            ids = [row['id'] for row in db.execute(
                f"SELECT id FROM {self.RUN_TABLE} WHERE job_id=? AND state IN ('pending','queued','running')", (job_id,))]
            active = self.active in ids
            if active:
                self.events[self.active].set()
            db.execute(f"UPDATE {self.RUN_TABLE} SET state='cancelled',phase='cancelled',error=NULL,error_code=NULL,"
                       "finished=? WHERE job_id=? AND state IN ('pending','queued','running')", (time.time(), job_id))
        if active:
            self.model.close()  # 생성 중인 llama-server 를 멈춰 취소가 바로 반영되게 한다
        return self.status(job_id)

    # ---------------------------------------------------------------------------
    # 상태 기록
    # ---------------------------------------------------------------------------

    def _update(self, run_id, **values):
        """실행 중(running)인 행의 열만 바꾼다. 이미 취소된 행은 덮어쓰지 않는다.

        호출: execute 의 단계·진행·체크포인트·완료 기록, _record_failure, RunService._interrupted
        입력: values - 열 이름=값. 열 이름은 코드에서만 오므로 SQL 에 그대로 끼운다(값은 ? 로 묶는다)
        주의: 조건에 맞는 행이 없어도(이미 cancelled 등) 오류 없이 지나간다. DB 오류는 그대로 올라간다.
        """
        with self.store.connection() as db:
            columns = ','.join(f'{key}=?' for key in values)
            db.execute(f"UPDATE {self.RUN_TABLE} SET {columns} WHERE id=? AND state='running'", (*values.values(), run_id))

    def storage_failed(self, run_id, *, cause=None, recovery_attempt=None):
        """상태 저장이 실패했을 때 Worker._recover_operation 이 부른다. 진단을 남기고 실패로 닫는다.

        호출: Worker._recover_operation(실행 도중 예외가 Worker 까지 올라왔을 때), execute(완료 결과 저장이 실패했을 때)
        입력: run_id - 실행 ID, cause - 원인 예외(없을 수 있다), recovery_attempt - Worker 의 복구 시도 번호
        부작용: 진단 JSONL 에 stage='state_persistence', code='STORAGE_FAILED' 한 줄,
                queued·running 인 그 행을 failed(error_code='STORAGE_FAILED')로 닫음, notified 에서 제거.
        왜: 이 행을 running 으로 둔 채 넘어가면 그 영상에 활성 행이 남아 새 요청을 만들 수 없다.
        주의: 여기서 하는 UPDATE 도 실패하면 예외가 올라간다(Worker 가 다시 시도하거나 fault 로 간다).
              원인 예외의 문구는 로그에 남기지 않고 형·코드·스택 위치만 남긴다.
        """
        if self.diagnostic_log:
            self.diagnostic_log.write(dict(event=f'{self.KIND}_failed', run_id=run_id,
                stage='state_persistence', attempt=recovery_attempt, code='STORAGE_FAILED',
                cause_type=type(cause).__name__ if cause is not None else None,
                cause_code=getattr(cause, 'code', None),
                exception_frames=exception_frames(cause) if cause is not None else [],
                retryable=False, retrying=False))
        with self.store.connection() as db:
            db.execute(f"UPDATE {self.RUN_TABLE} SET state='failed',phase='failed',error=?,error_code='STORAGE_FAILED',"
                       "finished=? WHERE id=? AND state IN ('queued','running')",
                       (f'{self.LABEL} 상태를 저장하지 못했습니다. 다시 시도해주세요.', time.time(), run_id))
        with self.lock:
            self.notified.discard(run_id)

    # ---------------------------------------------------------------------------
    # 실행 (Worker 스레드에서만 호출)
    # ---------------------------------------------------------------------------

    def execute(self, run_id):
        """대기 중인 요약 하나를 끝까지 처리한다. 결과는 summary_runs 행에만 기록된다.

        실패 처리: 취소·일시중지·종료 → _interrupted, 그 밖의 예외 → 진단 기록(아직 안 남겼으면) 후 failed.
                   화면 문구는 DomainError·SourceContractError 만 그대로, 나머지는 일반 문구로 바꾼다.
        주의: 일시중지·초기화 중인 묶음의 실행은 시작하지 않고 queued 로 둔다(RunService._claim).

        호출: Worker 스레드만. 큐에서 꺼낸 (JOB_SUMMARY, run_id) 또는 Worker._finish_video 가 그 자리에서 부른다.
              부르기 전에 Worker 가 prepare_text_model 로 다른 모델을 내린다.
        입력: run_id - recover 가 queued 로 올린 실행 ID. queued 가 아니면(취소됨 등) 아무것도 하지 않는다.
        출력: 없음. 상태는 DB 행으로만 전한다(completed·failed·cancelled, 끊기면 queued).
        단계: 1) claim 2) 고정 입력·설정 확인과 목차 고정 3) 생성 4) 저장. finally 에서 메모리 상태와 단계 시간을 닫는다.
        """
        # ── 1. claim: queued 행을 running 으로 ──
        # 같은 잠금·트랜잭션에서 읽고 바꾸므로 그사이 취소가 끼어들 수 없다. active 는 UPDATE 가 성공한 뒤에 세운다
        # (UPDATE 가 실패하면 active 가 남아 다음 취소·일시중지가 없는 실행을 가리키게 된다).
        with self.lock, self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            run = self._claim(db, run_id)
            if run is None:
                return
            db.execute(f"UPDATE {self.RUN_TABLE} SET state='running',phase='loading',error=NULL,error_code=NULL WHERE id=?",
                       (run_id,))
            stage_times.enter(db, run['job_id'], self.STAGE)
            self.active = run_id
            event = self.events.setdefault(run_id, threading.Event())

        # check(): 생성 함수가 요청 사이사이에 부른다. 취소·일시중지·서버 종료면 InterruptedError 를 던진다.
        check = self._checker(event)
        # 마지막으로 알려진 단계·진행 위치. 실패했을 때 어디서 멈췄는지 진단 로그에 남기려고 메모리에도 둔다.
        current_phase = 'loading'
        current_progress = {}

        def set_phase(value):
            """생성 함수의 phase 콜백. 화면 단계(summary_runs.phase)를 바꾼다."""
            nonlocal current_phase
            current_phase = value
            self._update(run_id, phase=value)

        def set_progress(value):
            """생성 함수의 progress 콜백. {stage, chapter_count, part, part_count} 를 progress 열에 JSON 으로 쓴다."""
            nonlocal current_progress
            current_progress = value
            self._update(run_id, progress=json.dumps(value, ensure_ascii=False))

        def write_diagnostic(details):
            """실행 식별 정보 + 마지막 진행 위치 + details 를 진단 로그에 남긴다."""
            if self.diagnostic_log is None:
                return
            record = dict(run_id=run_id, job_id=run['job_id'], **{self.REVISION: run[self.REVISION]},
                          source_revision=run['source_revision'], snapshot_hash=run['snapshot_hash'])
            record.update(current_progress)
            record.update(details)
            self.diagnostic_log.write(record)

        try:
            # ── 2. 고정 입력·설정 확인과 목차 고정 ──
            # 행에 저장된 고정 입력을 다시 해시해 저장 값과 대조하고(손상·수동 변경 감지), 설정 지문이 요청 때와
            # 같은지 본다. recover 뒤 큐에서 기다리는 사이 설정이 바뀐 실행을 옛 지문으로 저장하지 않기 위해서다.
            # 목차는 요청 때 고정한 것을 쓰고, 없으면(STT 직후 등록된 행) 지금 완료 목차를 읽어 행에 고정한다.
            source = validate_source(run['source_snapshot'], require_text=True)
            if snapshot_hash(source) != run['snapshot_hash'] or self.FINGERPRINT(self.model) != run['config_fingerprint']:
                raise DomainError(f'{self.LABEL}의 고정 입력이나 모델 설정이 변경됐습니다. 다시 요청해주세요.', 409)
            with self.store.connection() as db:
                if run['chapter_snapshot']:
                    chapters = prepare_chapters(source, json.loads(run['chapter_snapshot']))
                else:
                    chapters = capture_chapters(db, source)
                    db.execute(f"UPDATE {self.RUN_TABLE} SET chapter_snapshot=? WHERE id=? AND state='running'",
                               (json.dumps(chapters, ensure_ascii=False), run_id))

            # ── 3. 생성 ──
            # before: 모델의 누적 측정치(호출 수·토큰·초). 끝난 뒤 뺀 값만 결과의 metrics 에 남긴다.
            # save 콜백은 생성 함수가 넘긴 체크포인트를 행에 쓴다(취소된 행에는 쓰이지 않는다).
            # 생성이 끝난 뒤 check() 를 한 번 더 부른다: 마지막 요청 도중 들어온 취소·일시중지를 완료로 덮지 않는다.
            # result 는 외부 계약(schema_version=1)이다. 키 이름은 KIND 로 만든다(summary_id / question_id).
            before = dict(getattr(self.model, 'metrics', {}))
            payload = self.GENERATE(source, self.model, check, checkpoint=json.loads(run['checkpoint']),
                save=lambda value: self._update(run_id, checkpoint=json.dumps(value, ensure_ascii=False)),
                phase=set_phase, chapters=chapters, progress=set_progress)
            check()
            metrics = metric_delta(self.model, before)
            result = dict(schema_version=1, **{f'{self.KIND}_id': run_id, self.REVISION: run[self.REVISION]},
                source_revision=source.source_revision, snapshot_hash=run['snapshot_hash'],
                pipeline=self.PIPELINE, model=self.model.identity, metrics=metrics, **payload)

            # ── 4. 저장 ──
            # 완료 기록 하나가 state·phase·result·finished 를 한 UPDATE 로 바꾼다(running 인 행만).
            # 이 쓰기가 실패하면 결과를 잃은 것이므로 일반 실패가 아니라 STORAGE_FAILED 로 닫는다.
            set_phase('saving')
            try:
                self._update(run_id, state='completed', phase='completed',
                            result=json.dumps(result, ensure_ascii=False),
                            error=None, error_code=None, finished=time.time())
            except Exception as exc:
                self.storage_failed(run_id, cause=exc)
        except InterruptedError:
            # check() 가 던진 끊김: 일시중지·종료면 queued 로 되돌리고, 사용자 취소면 cancelled(finished 기록)다.
            self._interrupted(run_id, finished=time.time())
        except Exception as exc:
            # 취소·일시중지는 model.close() 로 llama-server 를 닫으므로 진행 중이던 요청이 연결 오류로 끝난다.
            # 그 예외를 실패로 기록하지 않도록, 끊김 신호가 켜져 있으면 끊김으로 처리한다.
            if self._halted(event):
                self._interrupted(run_id, finished=time.time())
            else:
                self._record_failure(run_id, exc, current_phase, write_diagnostic)
        finally:
            self._release(run_id, run['job_id'])

    def _record_failure(self, run_id, exc, stage, write_diagnostic):
        """실패를 진단 로그와 summary_runs 에 기록한다.

        호출: execute 의 except (끊김이 아닌 예외)
        입력: exc - 원인 예외, stage - 실패 당시 화면 단계(loading·summary·saving 등),
              write_diagnostic - execute 안의 진단 기록 함수(실행 식별 정보와 마지막 진행 위치를 붙인다)
        오류 코드: 예외에 code 가 있으면 그것(analysis_validation.fail 이 붙인 OUTPUT_INVALID 등),
                   없으면 'SUMMARY_FAILED'(문제 서비스는 'QUESTION_FAILED').
        화면 문구: DomainError·SourceContractError 는 사용자에게 보여도 되는 문구라 그대로 쓰고,
                   그 밖의 예외는 내부 정보가 섞일 수 있어 일반 문구로 바꾼다.
        진단 로그: 예외 문구는 DomainError 일 때만 ERROR_MESSAGE_LOG_CHARS 글자까지 남긴다.
        주의: 마지막 _update(DB 쓰기)가 실패하면 예외가 execute 밖으로 나가 Worker 가 storage_failed 로 닫는다.
        """
        code = getattr(exc, 'code', f'{self.KIND.upper()}_FAILED')
        log_message = isinstance(exc, DomainError)
        write_diagnostic(dict(event=f'{self.KIND}_failed', stage=stage, attempt=None,
            code=code, exception_type=type(exc).__name__, retryable=False, retrying=False,
            exception_frames=exception_frames(exc),
            error_message=str(exc)[:ERROR_MESSAGE_LOG_CHARS] if log_message else None,
            diagnostics=getattr(exc, 'diagnostics', {})))
        if isinstance(exc, (DomainError, SourceContractError)):
            message = str(exc)
        else:
            message = f'{self.LABEL}을 작성하지 못했습니다. 다시 시도해주세요.'
        self._update(run_id, state='failed', phase='failed', finished=time.time(),
                    error=message, error_code=code)
