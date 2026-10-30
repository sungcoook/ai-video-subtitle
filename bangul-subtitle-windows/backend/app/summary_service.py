"""Independent revision-bound 4B summaries on the existing serial worker."""
import json
import threading
import time
import uuid

from .analysis_schema import capture_source, snapshot_hash, validate_source, SourceContractError
from .history import ensure_job_visible
from .errors import DomainError
from .summary_generation import generate, fingerprint, PIPELINE
from .summary_context import capture_chapters, chapter_digest, prepare_chapters
from .summary_diagnostics import SummaryErrorLog, exception_frames


def register(db, job_id, token):
    """Called in the STT commit transaction; no tokenizer/model/native work."""
    source = capture_source(db, job_id)
    try: chapters = json.dumps(capture_chapters(db, source), ensure_ascii=False)
    except (DomainError, SourceContractError): chapters = None
    rid = uuid.uuid4().hex
    revision = db.execute('SELECT coalesce(max(summary_revision),0)+1 FROM summary_runs WHERE job_id=?', (job_id,)).fetchone()[0]
    db.execute("""INSERT INTO summary_runs(id,job_id,summary_revision,source_revision,snapshot_hash,
        source_snapshot,config_fingerprint,chapter_snapshot,state,phase,created)
        VALUES (?,?,?,?,?,?,?,?,'pending','waiting_worker',?)""",
        (rid, job_id, revision, source.source_revision, snapshot_hash(source), source.model_dump_json(), token, chapters, time.time()))
    return rid


class Summaries:
    def __init__(self, store, worker, model, *, auto_enabled, diagnostic_path=None):
        self.store, self.worker, self.model = store, worker, model
        self.diagnostic_log = SummaryErrorLog(diagnostic_path) if diagnostic_path else None
        self.lock = threading.RLock()
        self.events, self.notified = {}, set()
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
            columns = {row['name'] for row in db.execute('PRAGMA table_info(summary_runs)')}
            for name, definition in (('chapter_snapshot', 'TEXT'), ('progress', "TEXT NOT NULL DEFAULT '{}'")):
                if name not in columns:
                    db.execute(f'ALTER TABLE summary_runs ADD COLUMN {name} {definition}')
            db.execute('BEGIN IMMEDIATE')
            db.execute("UPDATE summary_runs SET state='queued',phase='waiting_worker' WHERE state='running'")
            # Upgrade only unfinished requests, retaining their frozen input and
            # old row. Never reuse a checkpoint from another model/prompt.
            token = fingerprint(model)
            old = db.execute("SELECT * FROM summary_runs WHERE state IN ('pending','queued') AND config_fingerprint<>?", (token,)).fetchall()
            for row in old:
                db.execute("UPDATE summary_runs SET state='cancelled',phase='cancelled',finished=? WHERE id=?", (time.time(),row['id']))
                revision = db.execute('SELECT max(summary_revision)+1 FROM summary_runs WHERE job_id=?',(row['job_id'],)).fetchone()[0]
                db.execute("""INSERT INTO summary_runs(id,job_id,summary_revision,source_revision,snapshot_hash,
                    source_snapshot,config_fingerprint,chapter_snapshot,state,phase,created) VALUES (?,?,?,?,?,?,?,?,'pending','waiting_worker',?)""",
                    (uuid.uuid4().hex,row['job_id'],revision,row['source_revision'],row['snapshot_hash'],row['source_snapshot'],token,row['chapter_snapshot'],time.time()))
        if auto_enabled: store.summary_registration = lambda: fingerprint(model)

    def status(self, job_id):
        token = fingerprint(self.model)
        with self.store.connection() as db:
            db.execute('BEGIN')
            job = db.execute('SELECT revision FROM jobs WHERE id=?', (job_id,)).fetchone()
            if not job: raise DomainError('영상을 찾을 수 없습니다.', 404)
            latest = db.execute('SELECT * FROM summary_runs WHERE job_id=? ORDER BY summary_revision DESC LIMIT 1', (job_id,)).fetchone()
            saved = db.execute("SELECT * FROM summary_runs WHERE job_id=? AND state='completed' ORDER BY summary_revision DESC LIMIT 1", (job_id,)).fetchone()
            digest = None
            if saved and saved['source_revision'] == job['revision']:
                try:
                    source = capture_source(db, job_id)
                    digest = snapshot_hash(source)
                except SourceContractError: pass
            ready = bool(saved and saved['source_revision'] == job['revision']
                and saved['snapshot_hash'] == digest and saved['config_fingerprint'] == token)
            if ready:
                try:
                    chapters=capture_chapters(db,source)
                    ready=json.loads(saved['result'])['diagnostics'].get('chapter_hash')==chapter_digest(chapters)
                except (DomainError,SourceContractError,ValueError,KeyError,TypeError): ready=False
            status = latest['state'] if latest else 'unavailable'
            if saved and not ready and status not in ('pending','queued','running','failed','cancelled'): status = 'stale'
            # A request waiting for an older saved revision can never become current;
            # its phase/block reason describe that obsolete request, not the current state.
            outdated = status in ('pending','queued') and latest['source_revision'] != job['revision']
            if outdated: status = 'stale'
            return dict(status='queued' if status=='pending' else status,
                pipeline=PIPELINE, model=self.model.identity,
                request_config_current=bool(latest and latest['config_fingerprint']==token),
                available=ready, source_revision=job['revision'], requested_source_revision=latest['source_revision'] if latest else None,
                freshness='current' if ready else 'stale' if saved or (latest and latest['source_revision']!=job['revision']) else 'none',
                result=json.loads(saved['result']) if ready else None,
                phase=latest['phase'] if latest and not outdated else None, run_id=latest['id'] if latest else None,
                progress=json.loads(latest['progress']) if latest else {},
                error=latest['error'] if latest else None, error_code=latest['error_code'] if latest else None,
                blocked_reason=latest['blocked_reason'] if latest and not outdated else None, resource=self.model.readiness())

    def request(self, job_id):
        self.worker.ensure_available()
        with self.lock, self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            ensure_job_visible(db, job_id)
            try: source = capture_source(db, job_id)
            except SourceContractError as exc: raise DomainError(str(exc), exc.status) from None
            digest, token = snapshot_hash(source), fingerprint(self.model)
            try: binding=chapter_digest(capture_chapters(db,source))
            except (DomainError,SourceContractError): binding=None
            previous = db.execute('SELECT * FROM summary_runs WHERE job_id=? ORDER BY summary_revision DESC LIMIT 1', (job_id,)).fetchone()
            if previous:
                same = previous['snapshot_hash'] == digest and previous['config_fingerprint'] == token
                if previous['state'] in ('pending','queued') and not same:
                    # Not started yet: supersede the outdated request with the current saved revision.
                    db.execute("UPDATE summary_runs SET state='cancelled',phase='cancelled',finished=? WHERE id=?", (time.time(), previous['id']))
                    self.notified.discard(previous['id'])
                elif previous['state'] in ('pending','queued','running'):
                    if not same: raise DomainError('진행 중인 전체 요약을 취소한 뒤 최신 저장본으로 갱신해주세요.', 409)
                    return self.status(job_id)
                if same and previous['state'] == 'completed' and binding==json.loads(previous['result']).get('diagnostics',{}).get('chapter_hash'):
                    return self.status(job_id)
            rid = register(db, job_id, token)
            if previous and previous['state'] in ('failed','cancelled') and same and binding==json.loads(previous['checkpoint']).get('chapter_hash'):
                db.execute('UPDATE summary_runs SET checkpoint=? WHERE id=?', (previous['checkpoint'], rid))
        self.recover()
        return self.status(job_id)

    def recover(self, job_id=None, *, enqueue=True):
        if self.stopping.is_set() or self.worker.stop_event.is_set(): return
        available, token = self.model.readiness()['available'], fingerprint(self.model)
        with self.lock, self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            rows = db.execute("""SELECT s.* FROM summary_runs s JOIN jobs j ON j.id=s.job_id
                JOIN batches b ON b.id=j.batch_id WHERE s.state IN ('pending','queued')
                AND b.state NOT IN ('resetting','reset_failed','stopped','stop_requested')
                AND (? IS NULL OR j.id=?) AND (? IS NOT NULL OR NOT EXISTS
                (SELECT 1 FROM jobs other WHERE other.batch_id=j.batch_id
                    AND other.state IN ('queued','processing','stop_requested'))) ORDER BY s.created""",
                (job_id,job_id,job_id)).fetchall()
            notify = []
            for row in rows:
                reason = 'CONFIG_CHANGED' if row['config_fingerprint'] != token else 'MODEL_MISSING' if not available else None
                if reason is None:
                    try:
                        source = validate_source(row['source_snapshot'], require_text=True)
                        if row['chapter_snapshot']:
                            prepare_chapters(source, json.loads(row['chapter_snapshot']))
                        else:
                            capture_chapters(db, source)
                    except (DomainError,SourceContractError,ValueError,TypeError):
                        active=db.execute("SELECT 1 FROM analysis_runs WHERE job_id=? AND state IN ('queued','running') UNION ALL SELECT 1 FROM analysis_requests WHERE job_id=? AND state='pending'",(row['job_id'],row['job_id'])).fetchone()
                        if not active:
                            db.execute("UPDATE summary_runs SET state='failed',phase='failed',blocked_reason=NULL,error_code='SUMMARY_CHAPTERS_REQUIRED',error=?,finished=? WHERE id=?",
                                ('현재 자막과 대응하는 목차·제목을 먼저 준비한 뒤 전체 요약을 다시 요청해주세요.',time.time(),row['id']))
                            continue
                        reason='CHAPTERS_REQUIRED'
                db.execute('UPDATE summary_runs SET blocked_reason=?,phase=? WHERE id=?',
                    (reason, 'waiting_resource' if reason else 'waiting_worker', row['id']))
                if reason or row['id'] in self.notified: continue
                db.execute("UPDATE summary_runs SET state='queued' WHERE id=?", (row['id'],))
                self.notified.add(row['id']); notify.append(row['id'])
        for rid in notify if enqueue else []:
            try: self.worker.submit_summary(rid)
            except Exception:
                with self.lock: self.notified.discard(rid)
                raise
        return notify

    def update(self, rid, **values):
        with self.store.connection() as db:
            columns = ','.join(f'{key}=?' for key in values)
            db.execute(f"UPDATE summary_runs SET {columns} WHERE id=? AND state='running'", (*values.values(), rid))

    def storage_failed(self, rid, *, cause=None, recovery_attempt=None):
        if self.diagnostic_log:
            self.diagnostic_log.write(dict(event='summary_failed', run_id=rid,
                stage='state_persistence', attempt=recovery_attempt, code='STORAGE_FAILED',
                cause_type=type(cause).__name__ if cause is not None else None,
                cause_code=getattr(cause, 'code', None),
                exception_frames=exception_frames(cause) if cause is not None else [],
                retryable=False, retrying=False))
        with self.store.connection() as db:
            db.execute("UPDATE summary_runs SET state='failed',phase='failed',error=?,error_code='STORAGE_FAILED' WHERE id=? AND state IN ('queued','running')",
                       ('전체 요약 상태를 저장하지 못했습니다. 다시 시도해주세요.', rid))
        with self.lock: self.notified.discard(rid)

    def execute(self, rid):
        with self.lock, self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("SELECT * FROM summary_runs WHERE id=? AND state='queued'", (rid,)).fetchone()
            if row is None:
                self.notified.discard(rid); return
            run = dict(row)
            db.execute("UPDATE summary_runs SET state='running',phase='loading',error=NULL,error_code=NULL WHERE id=?", (rid,))
            self.active = rid
            event = self.events.setdefault(rid, threading.Event())
        def check():
            if event.is_set() or self.stopping.is_set() or self.worker.stop_event.is_set(): raise InterruptedError()
        current_phase = 'loading'
        current_progress = {}

        def set_phase(value):
            nonlocal current_phase
            current_phase = value
            self.update(rid, phase=value)

        def set_progress(value):
            nonlocal current_progress
            current_progress = value
            self.update(rid, progress=json.dumps(value, ensure_ascii=False))

        def write_diagnostic(details):
            if self.diagnostic_log is None: return
            record = dict(run_id=rid, job_id=run['job_id'], summary_revision=run['summary_revision'],
                source_revision=run['source_revision'], snapshot_hash=run['snapshot_hash'])
            record.update(current_progress)
            record.update(details)
            self.diagnostic_log.write(record)

        try:
            source = validate_source(run['source_snapshot'], require_text=True)
            if snapshot_hash(source) != run['snapshot_hash'] or fingerprint(self.model) != run['config_fingerprint']:
                raise DomainError('전체 요약의 고정 입력이나 모델 설정이 변경됐습니다. 다시 요청해주세요.', 409)
            with self.store.connection() as db:
                chapters = (prepare_chapters(source, json.loads(run['chapter_snapshot']))
                            if run['chapter_snapshot'] else capture_chapters(db, source))
                if not run['chapter_snapshot']:
                    db.execute("UPDATE summary_runs SET chapter_snapshot=? WHERE id=? AND state='running'",
                               (json.dumps(chapters, ensure_ascii=False), rid))
            before = dict(getattr(self.model, 'metrics', {}))
            payload = generate(source, self.model, check, checkpoint=json.loads(run['checkpoint']),
                save=lambda value: self.update(rid, checkpoint=json.dumps(value, ensure_ascii=False)),
                phase=set_phase, chapters=chapters, diagnostic=write_diagnostic, progress=set_progress)
            check()
            metrics = dict(getattr(self.model, 'metrics', {}))
            for key in ('calls','load_seconds','generation_seconds','prompt_tokens','completion_tokens'):
                if key in metrics: metrics[key] -= before.get(key, 0)
            result = dict(schema_version=1, summary_id=rid, summary_revision=run['summary_revision'],
                source_revision=source.source_revision, snapshot_hash=run['snapshot_hash'],
                pipeline=PIPELINE, model=self.model.identity, metrics=metrics, **payload)
            set_phase('saving')
            try:
                self.update(rid, state='completed', phase='completed', result=json.dumps(result, ensure_ascii=False),
                            error=None, error_code=None, finished=time.time())
            except Exception as exc:
                self.storage_failed(rid, cause=exc)
        except InterruptedError:
            shutdown = self.stopping.is_set() or self.worker.stop_event.is_set()
            self.update(rid, state='queued' if shutdown else 'cancelled', phase='waiting_worker' if shutdown else 'cancelled')
        except Exception as exc:
            shutdown=self.stopping.is_set() or self.worker.stop_event.is_set()
            if shutdown or event.is_set():
                self.update(rid,state='queued' if shutdown else 'cancelled',phase='waiting_worker' if shutdown else 'cancelled')
            else:
                if not getattr(exc, 'summary_diagnostic_logged', False):
                    code = getattr(exc, 'code', 'SUMMARY_FAILED')
                    write_diagnostic(dict(event='summary_failed', stage=current_phase, attempt=None,
                        code=code, exception_type=type(exc).__name__, retryable=False, retrying=False,
                        exception_frames=exception_frames(exc),
                        error_message=(str(exc)[:240] if isinstance(exc, DomainError)
                                       and code not in ('UNSUPPORTED_CONDITION', 'SUMMARY_CHAPTER_OMITTED') else None),
                        diagnostics=getattr(exc, 'diagnostics', {})))
                self.update(rid, state='failed', phase='failed', finished=time.time(),
                    error=str(exc) if isinstance(exc, (DomainError, SourceContractError)) else '전체 요약을 작성하지 못했습니다. 다시 시도해주세요.',
                    error_code=getattr(exc, 'code', 'SUMMARY_FAILED'))
        finally:
            with self.lock:
                self.active=None; self.events.pop(rid, None); self.notified.discard(rid)

    def cancel(self, job_id):
        self.store.job(job_id)
        with self.lock, self.store.connection() as db:
            ids = [r['id'] for r in db.execute("SELECT id FROM summary_runs WHERE job_id=? AND state IN ('pending','queued','running')", (job_id,))]
            active = self.active in ids
            if active: self.events[self.active].set()
            db.execute("UPDATE summary_runs SET state='cancelled',phase='cancelled',error=NULL,error_code=NULL WHERE job_id=? AND state IN ('pending','queued','running')", (job_id,))
        if active: self.model.close()
        return self.status(job_id)

    def close(self):
        self.stopping.set()
        self.model.close()
