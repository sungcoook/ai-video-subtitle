"""
analysis_service.py - 영상별 목차 생성 요청을 저장하고, 단일 Worker 스레드에서 실행·취소·복구한다.

전체 흐름에서의 위치:
  1. 음성 인식이 끝나 자막이 저장되는 그 트랜잭션 안에서 Store.complete → analysis_requests.register_source
     가 "목차 요청(pending)"을 남긴다(store.analysis_registration 이 그 훅이다).
  2. Worker 가 영상 하나의 STT 를 마치면 _finish_video → Analyses.recover(job_id, enqueue=False) 로
     요청을 실행 행(analysis_runs, queued)으로 바꾸고 바로 execute() 를 부른다.
  3. execute() → analysis_topics.analyze (Harrier 창 신호 → Qwen anchor 목차·제목·소제목·요약) → analysis_compat.assemble 로 결과 검증
     → analysis_runs.result 에 저장. 화면은 analysis_status.current() 로 읽는다.
  사용자가 "목차 생성/갱신"을 누르면 POST /api/videos/{id}/analysis → request() 가 새 요청을 남긴다.

상태 전이:
  analysis_requests: pending ──(recover: 실행 행 생성)──> materialized
                     pending ──(새 자막 저장·취소)──────> cancelled
  analysis_runs:     queued → running → completed | failed | cancelled
                     running ──(서버 종료·일시중지 중단)──> queued  (다음 실행 때 체크포인트부터 이어 한다)

같은 구조를 요약(summary_service.Summaries)도 쓴다. 차이점은 그 파일 머리 설명에 적었다.

의존:
    analysis_schema   - 고정 입력(snapshot) 검증과 해시
    analysis_requests - register_source (요청 행 기록)
    analysis_topics   - analyze, fingerprint, PIPELINE_V2
    analysis_compat   - assemble (결과 조립·검증)
    analysis_status   - current (화면 상태), stored_json
"""
import json
import threading
import time
import uuid

from . import stage_times
from .analysis_compat import assemble
from .analysis_model import LlamaTextModel
from .analysis_requests import register_source
from .analysis_schema import SourceContractError, ensure_request_schema, snapshot_hash, validate_source
from .analysis_status import current, stored_json
from .analysis_topics import PIPELINE_V2, analyze, fingerprint
from .errors import DomainError
from .history import ensure_job_visible

# 실행 중 측정치 중 "이번 실행에서 늘어난 양"만 결과에 남길 항목
METRIC_KEYS = ('calls', 'prompt_tokens', 'completion_tokens', 'generation_seconds', 'load_seconds')

# 목차를 자동으로 진행해도 되는 영상인지 거르는 SQL 조건.
#   - 초기화 중이거나 일시중지된 묶음은 제외한다.
#   - 특정 영상(job_id)을 지정하지 않은 전체 스캔이면, 같은 묶음에서 아직 STT 중인 영상이 있을 때 미룬다
#     (한 영상씩 STT→목차→요약을 끝까지 하는 순서를 지키기 위해서다).
#   매개변수 순서: (job_id, job_id, job_id)
_RUNNABLE_JOB = """
    b.state NOT IN ('resetting','reset_failed','stopped','stop_requested') AND b.history_deleted_at IS NULL
    AND (? IS NULL OR j.id=?)
    AND (? IS NOT NULL OR NOT EXISTS (SELECT 1 FROM jobs other WHERE other.batch_id=j.batch_id
                                      AND other.state IN ('queued','processing','stop_requested')))"""


class Analyses:
    """영상별 목차 서비스. main.create_app 이 하나 만들어 app.state.analyses 와 worker.analyses 에 둔다.

    Attributes:
        model:     제목을 만드는 LlamaTextModel(Qwen). Harrier 임베딩도 model.embedding 으로 가진다.
        lock:      요청·실행 행을 바꾸는 동안 잡는 잠금(API 스레드와 Worker 스레드가 함께 쓴다)
        events:    실행 ID → 취소 신호(threading.Event)
        active:    지금 Worker 가 실행 중인 analysis_runs.id
        notified:  이미 Worker 큐에 넣은 실행 ID(같은 실행을 두 번 넣지 않기 위해)
        paused:    일시중지로 끊은 실행 ID(cancelled 가 아니라 queued 로 되돌린다)
        stopping:  서버 종료 신호
    """

    def __init__(self, store, settings, worker, model_factory=None, auto_enabled=True):
        self.store, self.settings, self.worker = store, settings, worker
        self.model = model_factory(settings) if model_factory else LlamaTextModel(settings)
        self.stopping = threading.Event()
        self.events = {}
        self.lock = threading.RLock()
        self.active = None
        self.auto_enabled = auto_enabled
        self.notified = set()
        self.paused = set()
        with store.connection() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS analysis_runs (
                  id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                  analysis_revision INTEGER NOT NULL, source_revision INTEGER NOT NULL,
                  input_hash TEXT NOT NULL, pipeline TEXT NOT NULL, identity TEXT NOT NULL,
                  state TEXT NOT NULL, progress REAL NOT NULL DEFAULT 0,
                  checkpoint TEXT NOT NULL DEFAULT '{}', result TEXT, error TEXT, created REAL NOT NULL,
                  UNIQUE(job_id, analysis_revision));
                CREATE INDEX IF NOT EXISTS analysis_job_state ON analysis_runs(job_id,state);
            ''')
            ensure_request_schema(db)
            # 추가 전용 마이그레이션: 예전 DB에 없던 열만 더한다.
            columns = {row['name'] for row in db.execute('PRAGMA table_info(analysis_runs)')}
            additions = dict(request_id='TEXT REFERENCES analysis_requests(id)', config_fingerprint='TEXT',
                             phase="TEXT NOT NULL DEFAULT 'waiting_worker'", error_code='TEXT')
            for name, definition in additions.items():
                if name not in columns:
                    db.execute(f'ALTER TABLE analysis_runs ADD COLUMN {name} {definition}')
            db.execute('CREATE UNIQUE INDEX IF NOT EXISTS analysis_run_request ON analysis_runs(request_id)')
            # 서버가 실행 도중 꺼졌다면 그 실행은 다시 대기열로 돌린다(체크포인트부터 이어 한다).
            # phase 도 되돌려야 화면이 대기 중인 실행을 '제목 생성 중'으로 보이지 않는다(phase 열을 더한 뒤라야 한다).
            db.execute("UPDATE analysis_runs SET state='queued',phase='waiting_worker' WHERE state='running'")
        if self.auto_enabled:
            # Store.complete 가 STT 결과를 저장하는 트랜잭션 안에서 이 지문으로 목차 요청을 남긴다.
            self.store.analysis_registration = lambda: fingerprint(self.model)

    # ---------------------------------------------------------------------------
    # 조회
    # ---------------------------------------------------------------------------

    def readiness(self):
        """모델 파일이 준비됐는지. 화면의 "모델 준비 필요" 안내와 요청 차단(MODEL_MISSING)에 쓴다."""
        resource = self.model.readiness()
        if 'embedding' in resource and not resource['embedding']['available']:
            return {**resource, 'available': False, 'reason': resource['embedding']['reason']}
        return resource

    def status(self, job_id):
        """GET /api/videos/{id}/analysis 응답. 목차 상태 + 모델 준비 상태."""
        with self.store.connection() as db:
            db.execute('BEGIN')
            value = current(db, job_id, identity=self.model.identity, config_fingerprint=fingerprint(self.model))
        return {**value, 'resource': self.readiness()}

    # ---------------------------------------------------------------------------
    # 요청과 복구
    # ---------------------------------------------------------------------------

    def request(self, job_id):
        """사용자의 "목차 생성/갱신" 요청. 지금 저장된 자막으로 새 요청을 남기고 실행을 시도한다.

        - 같은 자막·설정의 실행이 이미 진행 중이거나 완료됐으면 새로 만들지 않는다.
        - 다른 자막으로 실행 중이면 409(ACTIVE_SOURCE_CONFLICT): 먼저 취소해야 한다.
        - 아직 실행 전인 옛 요청(pending)은 새 요청으로 대체(cancelled)한다.
        """
        self.worker.ensure_available()
        with self.lock, self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            ensure_job_visible(db, job_id)
            source = self.store_source(db, job_id)
            config = fingerprint(self.model)
            active = db.execute("SELECT * FROM analysis_runs WHERE job_id=? AND state IN ('queued','running')",
                                (job_id,)).fetchone()
            if active:
                if active['source_revision'] != source.source_revision or active['config_fingerprint'] != config:
                    self.conflict()
                return current(db, job_id, identity=self.model.identity, config_fingerprint=config)

            previous = db.execute('SELECT * FROM analysis_requests WHERE job_id=? ORDER BY created DESC LIMIT 1',
                                  (job_id,)).fetchone()
            parent, waiting = None, False
            if previous:
                same_input = previous['snapshot_hash'] == snapshot_hash(source) and previous['config_fingerprint'] == config
                if previous['state'] == 'pending' and not same_input:
                    db.execute("UPDATE analysis_requests SET state='cancelled' WHERE id=?", (previous['id'],))
                if same_input and previous['state'] == 'materialized':
                    run = db.execute('SELECT state FROM analysis_runs WHERE request_id=?', (previous['id'],)).fetchone()
                    if run and run['state'] == 'completed':
                        return current(db, job_id, identity=self.model.identity, config_fingerprint=config)
                # parent 를 남기면 recover() 가 실패한 이전 실행의 체크포인트를 이어 쓸 수 있다.
                if previous['state'] != 'pending' or not same_input:
                    parent = previous['id']
                # 같은 입력의 요청이 이미 기다리고 있으면 또 만들지 않는다. parent 가 있는 대기 요청은 dedupe_key 가
                # 달라 새 행이 생겼고, 그 영상의 목차를 두 번 만들었다.
                waiting = previous['state'] == 'pending' and same_input
            if not waiting:
                register_source(db, job_id, config, parent=parent)
        self.recover()
        return self.status(job_id)

    @staticmethod
    def conflict():
        raise DomainError('기존 목차 생성을 취소한 뒤 최신 저장본으로 갱신해주세요.', 409,
                          code='ACTIVE_SOURCE_CONFLICT')

    @staticmethod
    def store_source(db, job_id):
        """지금 저장된 자막을 고정 입력(snapshot)으로 읽는다. 형식 오류는 화면용 DomainError 로 바꾼다."""
        from .analysis_schema import capture_source
        try:
            return capture_source(db, job_id)
        except SourceContractError as exc:
            raise DomainError(str(exc), exc.status, code=exc.code) from None

    def recover(self, job_id=None, *, enqueue=True):
        """대기 요청(pending)을 실행 행(queued)으로 바꾸고, 실행할 ID 목록을 돌려준다.

        입력: job_id  - 지정하면 그 영상만, None 이면 모든 영상(서버 시작·Worker 유휴 스캔)
              enqueue - True 면 Worker 큐에 넣는다. Worker 가 영상 처리 중 직접 부를 때는 False
                        (자기 큐를 기다리면 교착되므로 돌려받은 ID 를 그 자리에서 execute 한다).
        출력: 이번에 새로 알린 실행 ID 목록
        실행을 보류하는 경우(blocked_reason):
          CONFIG_CHANGED - 요청 이후 모델·설정이 바뀌었다(사용자가 다시 요청해야 함)
          MODEL_MISSING  - 로컬 모델 파일이 없다(파일이 생기면 5초 간격 재확인으로 진행)
        """
        if self.stopping.is_set():
            return
        available = self.readiness()['available']
        config = fingerprint(self.model)
        with self.lock, self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            pending = db.execute(f"""SELECT r.id,r.job_id,r.source_revision,r.input_hash,
                r.config_fingerprint,r.parent_request_id,r.blocked_reason
                FROM analysis_requests r JOIN jobs j ON j.id=r.job_id JOIN batches b ON b.id=j.batch_id
                WHERE r.state='pending' AND {_RUNNABLE_JOB} ORDER BY r.created""",
                (job_id, job_id, job_id)).fetchall()
            for request in pending:
                if request['config_fingerprint'] != config:
                    reason = 'CONFIG_CHANGED'
                elif not available:
                    reason = 'MODEL_MISSING'
                else:
                    reason = None
                if reason != request['blocked_reason']:
                    db.execute('UPDATE analysis_requests SET blocked_reason=? WHERE id=?', (reason, request['id']))
                if reason:
                    continue
                if db.execute("SELECT 1 FROM analysis_runs WHERE job_id=? AND state IN ('queued','running')",
                              (request['job_id'],)).fetchone():
                    continue
                previous_revision = db.execute('SELECT max(analysis_revision) AS revision FROM analysis_runs '
                                               'WHERE job_id=?', (request['job_id'],)).fetchone()['revision'] or 0
                # 같은 입력·설정으로 실패했던 부모 실행이 있으면 그 체크포인트(경계·제목)를 이어 쓴다.
                prior = db.execute("SELECT checkpoint FROM analysis_runs WHERE request_id=? AND config_fingerprint=? "
                                   "AND input_hash=? AND state='failed'",
                                   (request['parent_request_id'], config, request['input_hash'])).fetchone()
                checkpoint = prior['checkpoint'] if prior else '{}'
                db.execute("""INSERT INTO analysis_runs(id,job_id,analysis_revision,source_revision,input_hash,
                    pipeline,identity,state,created,request_id,config_fingerprint,checkpoint,phase)
                    VALUES (?,?,?,?,?,?,?,'queued',?,?,?,?,'waiting_worker')""",
                    (uuid.uuid4().hex, request['job_id'], previous_revision + 1, request['source_revision'],
                     request['input_hash'], PIPELINE_V2, stored_json(self.model.identity), time.time(),
                     request['id'], config, checkpoint))
                stage_times.reset(db, request['job_id'], 'chapter', 'titles', 'summary')
                db.execute("UPDATE analysis_requests SET state='materialized',blocked_reason=NULL WHERE id=?",
                           (request['id'],))
            queued = [row['id'] for row in db.execute(f"""SELECT r.id FROM analysis_runs r
                JOIN jobs j ON j.id=r.job_id JOIN batches b ON b.id=j.batch_id
                WHERE r.state='queued' AND {_RUNNABLE_JOB} ORDER BY r.created""", (job_id, job_id, job_id))]
            notify = [run_id for run_id in queued if run_id not in self.notified]
            self.notified.update(notify)
        if enqueue:
            for run_id in notify:
                try:
                    self.worker.submit_analysis(run_id)
                except Exception:
                    with self.lock:
                        self.notified.discard(run_id)
                    raise
        return notify

    def cancel(self, job_id):
        """POST .../analysis/cancel. 대기 요청과 실행을 취소하고, 실행 중이면 모델 프로세스를 멈춘다."""
        with self.lock, self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            self.store.job(job_id)
            run_ids = [row['id'] for row in db.execute(
                "SELECT id FROM analysis_runs WHERE job_id=? AND state IN ('queued','running')", (job_id,))]
            db.execute("""UPDATE analysis_requests SET state='cancelled' WHERE job_id=? AND (state='pending'
                OR id IN (SELECT request_id FROM analysis_runs WHERE job_id=? AND state IN ('queued','running')))""",
                (job_id, job_id))
            db.execute("UPDATE analysis_runs SET state='cancelled',error=NULL,error_code=NULL,phase='cancelled' "
                       "WHERE job_id=? AND state IN ('queued','running')", (job_id,))
            running = self.active in run_ids
            if running:
                self.events.setdefault(self.active, threading.Event()).set()
        if running:
            self.model.close()  # 생성 중인 llama-server 를 멈춰 취소가 바로 반영되게 한다
        return self.status(job_id)

    def pause(self, batch_id):
        """일시중지 요청(POST .../stop) 때 이 묶음 영상의 목차를 실행 중이면 바로 멈춘다.

        호출: upload_routes.stop_batch (Store.request_stop 직후)
        왜: 제목 생성 요청 하나가 수십 초 걸려 일시중지가 그만큼 늦었다. cancel 처럼 llama-server 를 닫아
            바로 끊되, 실행은 cancelled 가 아니라 queued 로 되돌려 재시작 때 체크포인트부터 이어 한다.
        """
        with self.lock, self.store.connection() as db:
            run_id = self.active
            owned = run_id and db.execute(
                'SELECT 1 FROM analysis_runs r JOIN jobs j ON j.id=r.job_id WHERE r.id=? AND j.batch_id=?',
                (run_id, batch_id)).fetchone()
            if not owned:
                return
            self.paused.add(run_id)
            self.events.setdefault(run_id, threading.Event()).set()
        self.model.close()

    # ---------------------------------------------------------------------------
    # 실행 (Worker 스레드에서만 호출)
    # ---------------------------------------------------------------------------

    def execute(self, run_id):
        """대기 중인 실행 하나를 끝까지 처리한다. 결과는 analysis_runs 행에만 기록된다.

        주의: 일시중지·초기화 중인 묶음의 실행은 시작하지 않고 queued 로 둔다(recover 의 _RUNNABLE_JOB 과 같은 기준).
              일시중지 직전에 큐에 들어간 실행이 처음부터 끝까지 도는 경합을 막는다.
        """
        with self.lock, self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("""SELECT r.* FROM analysis_runs r JOIN jobs j ON j.id=r.job_id
                JOIN batches b ON b.id=j.batch_id WHERE r.id=? AND r.state='queued'
                AND b.state NOT IN ('resetting','reset_failed','stopped','stop_requested')""", (run_id,)).fetchone()
            if row is None:
                self.notified.discard(run_id)
                return
            run = dict(row)
            # 시작값은 analyze 의 첫 단계와 같다. 'loading' 은 Qwen 준비라서 처리 현황이 '내용 요약'으로 튄다.
            db.execute("UPDATE analysis_runs SET state='running',phase='chunking',error=NULL,error_code=NULL "
                       "WHERE id=? AND state='queued'", (run_id,))
            stage_times.enter(db, run['job_id'], stage_times.chapter_stage('chunking'))
            request = db.execute('SELECT * FROM analysis_requests WHERE id=?', (run['request_id'],)).fetchone()
            request = dict(request) if request else None
            self.active = run_id
            event = self.events.setdefault(run_id, threading.Event())

        def check():
            """긴 계산 사이사이에 불러 취소·서버 종료를 확인한다."""
            if event.is_set() or self.stopping.is_set() or self.worker.stop_event.is_set():
                raise InterruptedError()

        try:
            source = self._validated_source(request, run)
            result = self._generate_result(run_id, run, source, check)
            check()
            self._publish_result(run_id, run, request, result)
        except InterruptedError:
            self._interrupted(run_id)
        except Exception as exc:
            if event.is_set() or self.stopping.is_set() or self.worker.stop_event.is_set():
                # 취소·일시중지·종료로 llama-server 를 닫아 생긴 연결 오류는 실패가 아니라 끊김이다.
                self._interrupted(run_id)
            else:
                # 검증된 도메인 오류만 문구를 그대로 보여 주고, 나머지는 일반 문구로 바꾼다(내부 정보 노출 방지).
                safe = isinstance(exc, (DomainError, SourceContractError))
                self._update(run_id, state='failed', phase='failed',
                             error=str(exc) if safe else '목차 생성에 실패했습니다. 다시 시도해주세요.',
                             error_code=getattr(exc, 'code', 'ANALYSIS_FAILED'))
        finally:
            with self.lock:
                self.active = None
                self.events.pop(run_id, None)
                self.notified.discard(run_id)
                self.paused.discard(run_id)
            stage_times.close_safely(self.store, run['job_id'])

    def _interrupted(self, run_id):
        """취소·일시중지·서버 종료로 멈췄을 때: 일시중지·종료면 queued 로 되돌리고(다음에 체크포인트부터 이어 함),
        사용자 취소면 cancelled."""
        if run_id in self.paused or self.stopping.is_set() or self.worker.stop_event.is_set():
            self._update(run_id, state='queued', phase='waiting_worker', error=None)
        else:
            self._update(run_id, state='cancelled', phase='cancelled', error=None)

    def _validated_source(self, request, run):
        """요청에 고정해 둔 입력이 손상·변경되지 않았는지 확인한다."""
        if not request or request['state'] != 'materialized':
            raise InterruptedError()
        source = validate_source(request['source_snapshot'], require_text=True)
        if (snapshot_hash(source) != request['snapshot_hash']
                or run['config_fingerprint'] != fingerprint(self.model)
                or request['config_fingerprint'] != run['config_fingerprint']
                or run['input_hash'] != request['input_hash']
                or run['pipeline'] != PIPELINE_V2):
            raise DomainError('고정 입력 또는 분석 설정이 변경되었습니다. 다시 요청해주세요.', 409)
        return source

    def _generate_result(self, run_id, run, source, check):
        """목차를 만들고(경계→제목) 측정치를 붙여 검증된 결과 사전을 돌려준다."""
        before = dict(getattr(self.model, 'metrics', {}))
        check()
        # 단어 시각은 불변 인식 원본에만 있다(snapshot 에는 없다). 원본은 트리거로 바뀌지 않으므로 실행 시점에 읽어도 같다.
        with self.store.connection() as db:
            raw = db.execute('SELECT content FROM recognition_originals WHERE job_id=?', (run['job_id'],)).fetchone()
        payload = analyze(
            source, self.model, check, words=json.loads(raw['content']) if raw else None,
            checkpoint=json.loads(run['checkpoint']),
            phase=lambda phase: self._update(run_id, phase=phase),
            save=lambda state, progress: self._update(run_id, checkpoint=stored_json(state),
                                                      progress=progress, phase='chapters'))
        metrics = dict(getattr(self.model, 'metrics', {}))
        for key in METRIC_KEYS:
            if key in metrics:
                metrics[key] -= before.get(key, 0)
        self._update(run_id, phase='validating')
        return assemble(source, payload, run, self.model.identity, metrics)

    def _publish_result(self, run_id, run, request, result):
        """결과를 저장한다. 그사이 요청이 취소·대체됐으면 저장하지 않는다(새 자막에 옛 목차가 붙는 것 방지)."""
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            persisted = db.execute('SELECT * FROM analysis_requests WHERE id=?', (run['request_id'],)).fetchone()
            if (not persisted or persisted['state'] != 'materialized'
                    or persisted['source_snapshot'] != request['source_snapshot']
                    or persisted['config_fingerprint'] != run['config_fingerprint']):
                raise InterruptedError()
            db.execute("UPDATE analysis_runs SET state='completed',phase='completed',result=?,progress=1,"
                       "error=NULL,error_code=NULL WHERE id=? AND state='running'", (stored_json(result), run_id))

    # ---------------------------------------------------------------------------
    # 상태 기록과 종료
    # ---------------------------------------------------------------------------

    def _update(self, run_id, **values):
        """실행 중(running)인 행의 열만 바꾼다. 이미 취소된 행은 덮어쓰지 않는다."""
        with self.store.connection() as db:
            fields = ','.join(f'{key}=?' for key in values)
            changed = db.execute(f"UPDATE analysis_runs SET {fields} WHERE id=? AND state='running'",
                                 (*values.values(), run_id)).rowcount
            if changed and 'phase' in values and 'state' not in values:
                job = db.execute('SELECT job_id FROM analysis_runs WHERE id=?', (run_id,)).fetchone()
                stage_times.enter(db, job['job_id'], stage_times.chapter_stage(values['phase']))

    def storage_failed(self, run_id):
        """Worker 가 상태 저장 실패를 복구할 때 부른다. 아직 시작 전(queued)인 실행도 실패로 적는다.

        왜: _update 는 running 행만 바꾼다. claim 전에 예외가 나면 행은 queued, notified 에는 ID 가 남아
            서버를 다시 켤 때까지 그 실행을 다시 알리지 않았다(Summaries.storage_failed 와 같은 처리).
        """
        with self.store.connection() as db:
            db.execute("UPDATE analysis_runs SET state='failed',phase='failed',error=?,error_code='STORAGE_FAILED' "
                       "WHERE id=? AND state IN ('queued','running')",
                       ('목차 상태 저장에 실패했습니다. 다시 시도해주세요.', run_id))
        with self.lock:
            self.notified.discard(run_id)

    def close(self):
        self.stopping.set()
        self.model.close()
