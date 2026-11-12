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

상태 전이 (summary_runs.state 하나로 요청과 실행을 함께 표현한다):
  pending ──(recover)──> queued → running → completed | failed | cancelled
  pending/queued ──(새 요청·설정 변경)──> cancelled  (새 pending 행이 대신한다)
  running ──(서버 종료·일시중지 중단)──> queued  (다음 실행 때 처음부터 다시 만든다. 체크포인트에는 입력 해시만 있다)
  phase(화면 단계): waiting_worker / waiting_resource → loading → summary → saving → completed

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
"""
import json
import threading
import time
import uuid

from . import stage_times
from .analysis_schema import capture_source, layout_matches, snapshot_hash, validate_source, SourceContractError
from .history import ensure_job_visible
from .errors import DomainError
from .summary_generation import generate, fingerprint, PIPELINE
from .summary_context import capture_chapters, chapter_digest, prepare_chapters
from .diagnostics import ErrorLog, exception_frames

# 실행 중 측정치 중 "이번 실행에서 늘어난 양"만 결과에 남길 항목
METRIC_KEYS = ('calls', 'load_seconds', 'generation_seconds', 'prompt_tokens', 'completion_tokens')
ACTIVE_STATES = ('pending', 'queued', 'running')
# 진단 로그에 오류 문구(최대 240자)를 남기지 않는 코드(원문 내용이 문구에 섞일 수 있다)
UNLOGGED_MESSAGE_CODES = ('UNSUPPORTED_CONDITION', 'SUMMARY_CHAPTER_OMITTED')
ERROR_MESSAGE_LOG_CHARS = 240

_INSERT_RUN = """INSERT INTO summary_runs(id,job_id,summary_revision,source_revision,snapshot_hash,
    source_snapshot,config_fingerprint,chapter_snapshot,state,phase,created)
    VALUES (?,?,?,?,?,?,?,?,'pending','waiting_worker',?)"""


def register(db, job_id, token):
    """지금 저장된 자막으로 pending 요약 행을 하나 만들고 그 ID 를 돌려준다.

    호출: Store.complete (STT 결과를 저장하는 BEGIN IMMEDIATE 트랜잭션 안), Summaries.request
    입력: db - 호출자의 트랜잭션 연결, token - summary_generation.fingerprint 결과
    주의: STT 저장 트랜잭션 안에서 불리므로 토크나이저·모델·네이티브 작업을 하지 않는다.
          완료 목차가 아직 없으면 chapter_snapshot=NULL 로 두고, 실행 시점에 목차를 다시 읽는다.
    """
    source = capture_source(db, job_id)
    try:
        chapters = json.dumps(capture_chapters(db, source), ensure_ascii=False)
    except (DomainError, SourceContractError):
        chapters = None
    run_id = uuid.uuid4().hex
    revision = db.execute('SELECT coalesce(max(summary_revision),0)+1 FROM summary_runs WHERE job_id=?',
                          (job_id,)).fetchone()[0]
    db.execute(_INSERT_RUN, (run_id, job_id, revision, source.source_revision, snapshot_hash(source),
                             source.model_dump_json(), token, chapters, time.time()))
    return run_id


class Summaries:
    """영상별 전체 요약 서비스. main.create_app 이 하나 만들어 app.state.summaries 와 worker.summaries 에 둔다.

    Attributes:
        model:          요약용 LlamaTextModel(Qwen, 목차와 같은 가중치)
        diagnostic_log: 실패 진단 JSONL(ErrorLog) 또는 None
        lock:           실행 행을 바꾸는 동안 잡는 잠금(API 스레드와 Worker 스레드가 함께 쓴다)
        events:         실행 ID → 취소 신호, active: 지금 실행 중인 summary_runs.id
        notified:       이미 Worker 큐에 넣은 실행 ID, stopping: 서버 종료 신호
        paused:         일시중지로 끊은 실행 ID(cancelled 가 아니라 queued 로 되돌린다)
    """

    def __init__(self, store, worker, model, *, auto_enabled, diagnostic_path=None):
        self.store, self.worker, self.model = store, worker, model
        self.diagnostic_log = ErrorLog(diagnostic_path) if diagnostic_path else None
        self.lock = threading.RLock()
        self.events, self.notified, self.paused = {}, set(), set()
        self.stopping = threading.Event()
        self.active = None
        with store.connection() as db:
            db.executescript("""CREATE TABLE IF NOT EXISTS summary_runs (
                id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                summary_revision INTEGER NOT NULL, source_revision INTEGER NOT NULL,
                snapshot_hash TEXT NOT NULL, source_snapshot TEXT NOT NULL, config_fingerprint TEXT NOT NULL,
                state TEXT NOT NULL, phase TEXT NOT NULL, blocked_reason TEXT,
                checkpoint TEXT NOT NULL DEFAULT '{}', result TEXT, error TEXT, error_code TEXT,
                created REAL NOT NULL, finished REAL, UNIQUE(job_id,summary_revision));
                CREATE INDEX IF NOT EXISTS summary_pending ON summary_runs(state,created);
                CREATE UNIQUE INDEX IF NOT EXISTS summary_active_video ON summary_runs(job_id)
                    WHERE state IN ('pending','queued','running');""")
            # 추가 전용 마이그레이션: 예전 DB에 없던 열만 더한다.
            columns = {row['name'] for row in db.execute('PRAGMA table_info(summary_runs)')}
            for name, definition in (('chapter_snapshot', 'TEXT'), ('progress', "TEXT NOT NULL DEFAULT '{}'")):
                if name not in columns:
                    db.execute(f'ALTER TABLE summary_runs ADD COLUMN {name} {definition}')
            db.execute('BEGIN IMMEDIATE')
            # 서버가 실행 도중 꺼졌다면 그 실행은 다시 대기열로 돌린다.
            db.execute("UPDATE summary_runs SET state='queued',phase='waiting_worker' WHERE state='running'")
            # 아직 시작하지 않은 요청만 현재 설정으로 갈아 끼운다. 고정 입력과 옛 행은 남기고,
            # 다른 모델·프롬프트의 체크포인트는 재사용하지 않는다(새 행의 checkpoint 는 비어 있다).
            token = fingerprint(model)
            old = db.execute("SELECT * FROM summary_runs WHERE state IN ('pending','queued') "
                             "AND config_fingerprint<>?", (token,)).fetchall()
            for row in old:
                db.execute("UPDATE summary_runs SET state='cancelled',phase='cancelled',finished=? WHERE id=?",
                           (time.time(), row['id']))
                revision = db.execute('SELECT max(summary_revision)+1 FROM summary_runs WHERE job_id=?',
                                      (row['job_id'],)).fetchone()[0]
                db.execute(_INSERT_RUN, (uuid.uuid4().hex, row['job_id'], revision, row['source_revision'],
                                         row['snapshot_hash'], row['source_snapshot'], token,
                                         row['chapter_snapshot'], time.time()))
        if auto_enabled:
            # Store.complete 가 STT 결과를 저장하는 트랜잭션 안에서 이 지문으로 요약 요청을 남긴다.
            store.summary_registration = lambda: fingerprint(model)

    # ---------------------------------------------------------------------------
    # 조회
    # ---------------------------------------------------------------------------

    def status(self, job_id):
        """GET /api/videos/{id}/summary 응답. 화면의 전체 요약 영역이 이 값으로 그려진다.

        status:    unavailable | queued | running | completed | failed | cancelled | stale
                   (pending 은 화면에 queued 로 보인다)
        available: 저장된 요약이 지금 자막·설정·목차와 모두 맞을 때만 True → result 를 함께 준다
        freshness: current | stale(낡은 요약이 있거나 옛 자막용 요청) | none
        """
        token = fingerprint(self.model)
        with self.store.connection() as db:
            db.execute('BEGIN')
            job = db.execute('SELECT revision FROM jobs WHERE id=?', (job_id,)).fetchone()
            if not job:
                raise DomainError('영상을 찾을 수 없습니다.', 404)
            latest = db.execute('SELECT * FROM summary_runs WHERE job_id=? ORDER BY summary_revision DESC LIMIT 1',
                                (job_id,)).fetchone()
            saved = db.execute("SELECT * FROM summary_runs WHERE job_id=? AND state='completed' "
                               "ORDER BY summary_revision DESC LIMIT 1", (job_id,)).fetchone()
            ready = self._saved_is_current(db, job_id, job, saved, token)

            # ── 화면 상태 ──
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
            if ready:
                freshness = 'current'
            elif saved or old_layout:
                freshness = 'stale'
            else:
                freshness = 'none'
            visible = latest and not outdated
            return dict(
                status='queued' if status == 'pending' else status,
                pipeline=PIPELINE, model=self.model.identity,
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
    def _saved_is_current(db, job_id, job, saved, token):
        """저장된 완료 요약이 지금 자막 구성·설정 지문·목차 해시와 모두 같은가.

        문구만 고친 저장은 요약을 낡게 하지 않는다(layout_matches). 고친 문구는 사용자가 요약을 직접 고쳐 반영한다.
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
        - 같은 입력·목차로 실패·취소됐던 실행의 체크포인트(입력 해시)는 새 행에 옮긴다.
        """
        self.worker.ensure_available()
        with self.lock, self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            ensure_job_visible(db, job_id)
            try:
                source = capture_source(db, job_id)
            except SourceContractError as exc:
                raise DomainError(str(exc), exc.status) from None
            digest, token = snapshot_hash(source), fingerprint(self.model)
            try:
                binding = chapter_digest(capture_chapters(db, source))
            except (DomainError, SourceContractError):
                binding = None
            previous = db.execute('SELECT * FROM summary_runs WHERE job_id=? ORDER BY summary_revision DESC LIMIT 1',
                                  (job_id,)).fetchone()
            if previous:
                same = previous['snapshot_hash'] == digest and previous['config_fingerprint'] == token
                if previous['state'] in ('pending', 'queued') and not same:
                    # 아직 시작 전: 옛 요청을 현재 저장본 요청으로 대체한다.
                    db.execute("UPDATE summary_runs SET state='cancelled',phase='cancelled',finished=? WHERE id=?",
                               (time.time(), previous['id']))
                    self.notified.discard(previous['id'])
                elif previous['state'] in ACTIVE_STATES:
                    if not same:
                        raise DomainError('진행 중인 전체 요약을 취소한 뒤 최신 저장본으로 갱신해주세요.', 409)
                    return self.status(job_id)
                if (same and previous['state'] == 'completed'
                        and binding == json.loads(previous['result']).get('diagnostics', {}).get('chapter_hash')):
                    return self.status(job_id)
            run_id = register(db, job_id, token)
            if (previous and previous['state'] in ('failed', 'cancelled') and same
                    and binding == json.loads(previous['checkpoint']).get('chapter_hash')):
                db.execute('UPDATE summary_runs SET checkpoint=? WHERE id=?', (previous['checkpoint'], run_id))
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
        목차가 맞지 않는데 목차 작업도 없으면 그 요약은 SUMMARY_CHAPTERS_REQUIRED 로 실패 처리한다.
        """
        if self.stopping.is_set() or self.worker.stop_event.is_set():
            return
        available, token = self.model.readiness()['available'], fingerprint(self.model)
        with self.lock, self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            rows = db.execute("""SELECT s.* FROM summary_runs s JOIN jobs j ON j.id=s.job_id
                JOIN batches b ON b.id=j.batch_id WHERE s.state IN ('pending','queued')
                AND b.state NOT IN ('resetting','reset_failed','stopped','stop_requested') AND b.history_deleted_at IS NULL
                AND (? IS NULL OR j.id=?) AND (? IS NOT NULL OR NOT EXISTS
                (SELECT 1 FROM jobs other WHERE other.batch_id=j.batch_id
                    AND other.state IN ('queued','processing','stop_requested'))) ORDER BY s.created""",
                (job_id, job_id, job_id)).fetchall()
            notify = []
            for row in rows:
                if row['config_fingerprint'] != token:
                    reason = 'CONFIG_CHANGED'
                elif not available:
                    reason = 'MODEL_MISSING'
                else:
                    reason = None
                if reason is None:
                    try:
                        source = validate_source(row['source_snapshot'], require_text=True)
                        if row['chapter_snapshot']:
                            prepare_chapters(source, json.loads(row['chapter_snapshot']))
                        else:
                            capture_chapters(db, source)
                    except (DomainError, SourceContractError, ValueError, TypeError):
                        chapter_work = db.execute(
                            "SELECT 1 FROM analysis_runs WHERE job_id=? AND state IN ('queued','running') "
                            "UNION ALL SELECT 1 FROM analysis_requests WHERE job_id=? AND state='pending'",
                            (row['job_id'], row['job_id'])).fetchone()
                        if not chapter_work:
                            db.execute("UPDATE summary_runs SET state='failed',phase='failed',blocked_reason=NULL,"
                                       "error_code='SUMMARY_CHAPTERS_REQUIRED',error=?,finished=? WHERE id=?",
                                       ('현재 자막과 대응하는 목차·제목을 먼저 준비한 뒤 전체 요약을 다시 요청해주세요.',
                                        time.time(), row['id']))
                            continue
                        reason = 'CHAPTERS_REQUIRED'
                phase = 'waiting_resource' if reason else 'waiting_worker'
                # 유휴 스캔(5초)마다 같은 값을 다시 쓰지 않는다(쓰기 잠금·WAL 증가 방지).
                if (reason, phase) != (row['blocked_reason'], row['phase']):
                    db.execute('UPDATE summary_runs SET blocked_reason=?,phase=? WHERE id=?', (reason, phase, row['id']))
                if reason or row['id'] in self.notified:
                    continue
                db.execute("UPDATE summary_runs SET state='queued' WHERE id=?", (row['id'],))
                self.notified.add(row['id'])
                notify.append(row['id'])
        if enqueue:
            for run_id in notify:
                try:
                    self.worker.submit_summary(run_id)
                except Exception:
                    with self.lock:
                        self.notified.discard(run_id)
                    raise
        return notify

    def cancel(self, job_id):
        """POST .../summary/cancel. 활성 요약을 취소하고, 실행 중이면 모델 프로세스를 멈춘다."""
        self.store.job(job_id)
        with self.lock, self.store.connection() as db:
            ids = [row['id'] for row in db.execute(
                "SELECT id FROM summary_runs WHERE job_id=? AND state IN ('pending','queued','running')", (job_id,))]
            active = self.active in ids
            if active:
                self.events[self.active].set()
            db.execute("UPDATE summary_runs SET state='cancelled',phase='cancelled',error=NULL,error_code=NULL,"
                       "finished=? WHERE job_id=? AND state IN ('pending','queued','running')", (time.time(), job_id))
        if active:
            self.model.close()  # 생성 중인 llama-server 를 멈춰 취소가 바로 반영되게 한다
        return self.status(job_id)

    def pause(self, batch_id):
        """일시중지 요청(POST .../stop) 때 이 묶음 영상의 요약을 실행 중이면 바로 멈춘다.

        호출: upload_routes.stop_batch (Store.request_stop 직후)
        왜: 요약 생성 요청 하나가 수십 초 걸려 일시중지가 2분 넘게 늦었다. cancel 처럼 llama-server 를
            닫아 바로 끊되, 실행은 cancelled 가 아니라 queued 로 되돌려(_interrupted) 재시작 때 다시 실행한다.
        """
        with self.lock, self.store.connection() as db:
            run_id = self.active
            owned = run_id and db.execute(
                'SELECT 1 FROM summary_runs s JOIN jobs j ON j.id=s.job_id WHERE s.id=? AND j.batch_id=?',
                (run_id, batch_id)).fetchone()
            if not owned:
                return
            self.paused.add(run_id)
            self.events.setdefault(run_id, threading.Event()).set()
        self.model.close()

    # ---------------------------------------------------------------------------
    # 상태 기록
    # ---------------------------------------------------------------------------

    def update(self, run_id, **values):
        """실행 중(running)인 행의 열만 바꾼다. 이미 취소된 행은 덮어쓰지 않는다."""
        with self.store.connection() as db:
            columns = ','.join(f'{key}=?' for key in values)
            db.execute(f"UPDATE summary_runs SET {columns} WHERE id=? AND state='running'", (*values.values(), run_id))

    def storage_failed(self, run_id, *, cause=None, recovery_attempt=None):
        """상태 저장이 실패했을 때 Worker._recover_operation 이 부른다. 진단을 남기고 실패로 닫는다."""
        if self.diagnostic_log:
            self.diagnostic_log.write(dict(event='summary_failed', run_id=run_id,
                stage='state_persistence', attempt=recovery_attempt, code='STORAGE_FAILED',
                cause_type=type(cause).__name__ if cause is not None else None,
                cause_code=getattr(cause, 'code', None),
                exception_frames=exception_frames(cause) if cause is not None else [],
                retryable=False, retrying=False))
        with self.store.connection() as db:
            db.execute("UPDATE summary_runs SET state='failed',phase='failed',error=?,error_code='STORAGE_FAILED',"
                       "finished=? WHERE id=? AND state IN ('queued','running')",
                       ('전체 요약 상태를 저장하지 못했습니다. 다시 시도해주세요.', time.time(), run_id))
        with self.lock:
            self.notified.discard(run_id)

    def _interrupted(self, run_id):
        """취소·일시중지·서버 종료로 멈췄을 때: 일시중지·종료면 queued 로 되돌리고(다음에 이어 함), 아니면 cancelled."""
        if run_id in self.paused or self.stopping.is_set() or self.worker.stop_event.is_set():
            self.update(run_id, state='queued', phase='waiting_worker')
        else:
            self.update(run_id, state='cancelled', phase='cancelled', finished=time.time())

    # ---------------------------------------------------------------------------
    # 실행 (Worker 스레드에서만 호출)
    # ---------------------------------------------------------------------------

    def execute(self, run_id):
        """대기 중인 요약 하나를 끝까지 처리한다. 결과는 summary_runs 행에만 기록된다.

        실패 처리: 취소·일시중지·종료 → _interrupted, 그 밖의 예외 → 진단 기록(아직 안 남겼으면) 후 failed.
                   화면 문구는 DomainError·SourceContractError 만 그대로, 나머지는 일반 문구로 바꾼다.
        주의: 일시중지·초기화 중인 묶음의 실행은 시작하지 않고 queued 로 둔다(recover 와 같은 기준).
              일시중지 직전에 큐에 들어간 실행이 처음부터 끝까지 도는 경합을 막는다.
        """
        # ── 1. claim: queued 행을 running 으로 ──
        with self.lock, self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("""SELECT s.* FROM summary_runs s JOIN jobs j ON j.id=s.job_id
                JOIN batches b ON b.id=j.batch_id WHERE s.id=? AND s.state='queued'
                AND b.state NOT IN ('resetting','reset_failed','stopped','stop_requested')""", (run_id,)).fetchone()
            if row is None:
                self.notified.discard(run_id)
                return
            run = dict(row)
            db.execute("UPDATE summary_runs SET state='running',phase='loading',error=NULL,error_code=NULL WHERE id=?",
                       (run_id,))
            stage_times.enter(db, run['job_id'], 'summary')
            self.active = run_id
            event = self.events.setdefault(run_id, threading.Event())

        def check():
            """긴 계산 사이사이에 불러 취소·서버 종료를 확인한다."""
            if event.is_set() or self.stopping.is_set() or self.worker.stop_event.is_set():
                raise InterruptedError()

        current_phase = 'loading'
        current_progress = {}

        def set_phase(value):
            nonlocal current_phase
            current_phase = value
            self.update(run_id, phase=value)

        def set_progress(value):
            nonlocal current_progress
            current_progress = value
            self.update(run_id, progress=json.dumps(value, ensure_ascii=False))

        def write_diagnostic(details):
            """실행 식별 정보 + 마지막 진행 위치 + details 를 진단 로그에 남긴다."""
            if self.diagnostic_log is None:
                return
            record = dict(run_id=run_id, job_id=run['job_id'], summary_revision=run['summary_revision'],
                          source_revision=run['source_revision'], snapshot_hash=run['snapshot_hash'])
            record.update(current_progress)
            record.update(details)
            self.diagnostic_log.write(record)

        try:
            # ── 2. 고정 입력·설정 확인과 목차 고정 ──
            source = validate_source(run['source_snapshot'], require_text=True)
            if snapshot_hash(source) != run['snapshot_hash'] or fingerprint(self.model) != run['config_fingerprint']:
                raise DomainError('전체 요약의 고정 입력이나 모델 설정이 변경됐습니다. 다시 요청해주세요.', 409)
            with self.store.connection() as db:
                if run['chapter_snapshot']:
                    chapters = prepare_chapters(source, json.loads(run['chapter_snapshot']))
                else:
                    chapters = capture_chapters(db, source)
                    db.execute("UPDATE summary_runs SET chapter_snapshot=? WHERE id=? AND state='running'",
                               (json.dumps(chapters, ensure_ascii=False), run_id))

            # ── 3. 생성 ──
            before = dict(getattr(self.model, 'metrics', {}))
            payload = generate(source, self.model, check, checkpoint=json.loads(run['checkpoint']),
                save=lambda value: self.update(run_id, checkpoint=json.dumps(value, ensure_ascii=False)),
                phase=set_phase, chapters=chapters, progress=set_progress)
            check()
            metrics = dict(getattr(self.model, 'metrics', {}))
            for key in METRIC_KEYS:
                if key in metrics:
                    metrics[key] -= before.get(key, 0)
            result = dict(schema_version=1, summary_id=run_id, summary_revision=run['summary_revision'],
                source_revision=source.source_revision, snapshot_hash=run['snapshot_hash'],
                pipeline=PIPELINE, model=self.model.identity, metrics=metrics, **payload)

            # ── 4. 저장 ──
            set_phase('saving')
            try:
                self.update(run_id, state='completed', phase='completed',
                            result=json.dumps(result, ensure_ascii=False),
                            error=None, error_code=None, finished=time.time())
            except Exception as exc:
                self.storage_failed(run_id, cause=exc)
        except InterruptedError:
            self._interrupted(run_id)
        except Exception as exc:
            shutdown = self.stopping.is_set() or self.worker.stop_event.is_set()
            if shutdown or event.is_set():
                self._interrupted(run_id)
            else:
                self._record_failure(run_id, exc, current_phase, write_diagnostic)
        finally:
            with self.lock:
                self.active = None
                self.events.pop(run_id, None)
                self.notified.discard(run_id)
                self.paused.discard(run_id)
            stage_times.close_safely(self.store, run['job_id'])

    def _record_failure(self, run_id, exc, stage, write_diagnostic):
        """실패를 진단 로그와 summary_runs 에 기록한다."""
        code = getattr(exc, 'code', 'SUMMARY_FAILED')
        log_message = isinstance(exc, DomainError) and code not in UNLOGGED_MESSAGE_CODES
        write_diagnostic(dict(event='summary_failed', stage=stage, attempt=None,
            code=code, exception_type=type(exc).__name__, retryable=False, retrying=False,
            exception_frames=exception_frames(exc),
            error_message=str(exc)[:ERROR_MESSAGE_LOG_CHARS] if log_message else None,
            diagnostics=getattr(exc, 'diagnostics', {})))
        if isinstance(exc, (DomainError, SourceContractError)):
            message = str(exc)
        else:
            message = '전체 요약을 작성하지 못했습니다. 다시 시도해주세요.'
        self.update(run_id, state='failed', phase='failed', finished=time.time(),
                    error=message, error_code=code)

    def close(self):
        self.stopping.set()
        self.model.close()
