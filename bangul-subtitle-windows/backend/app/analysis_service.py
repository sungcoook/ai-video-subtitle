"""Durable per-video requests on the application's existing serial worker."""
import json
import threading
import time
import uuid

from .analysis_legacy import LegacyAnalyses, current, _json
from .analysis_schema import ensure_request_schema, validate_source, snapshot_hash, SourceContractError
from .analysis_requests import register_source
from .analysis_topics import analyze, fingerprint, PIPELINE_V2
from .analysis_compat import assemble
from .history import ensure_job_visible
from .errors import DomainError


class Analyses(LegacyAnalyses):
    def readiness(self):
        resource = self.model.readiness()
        if 'embedding' in resource and not resource['embedding']['available']:
            return {**resource, 'available': False, 'reason': resource['embedding']['reason']}
        return resource

    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.notified=set()
        with self.store.connection() as db:
            ensure_request_schema(db)
            columns={r['name'] for r in db.execute('PRAGMA table_info(analysis_runs)')}
            additions=dict(request_id='TEXT REFERENCES analysis_requests(id)',config_fingerprint='TEXT',
                           phase="TEXT NOT NULL DEFAULT 'waiting_worker'",error_code='TEXT')
            for name,definition in additions.items():
                if name not in columns:db.execute(f'ALTER TABLE analysis_runs ADD COLUMN {name} {definition}')
            db.execute('CREATE UNIQUE INDEX IF NOT EXISTS analysis_run_request ON analysis_runs(request_id)')
        if self.auto_enabled:self.store.analysis_registration=lambda:fingerprint(self.model)

    def status(self,job_id):
        with self.store.connection() as db:
            db.execute('BEGIN')
            value=current(db,job_id,identity=self.model.identity,config_fingerprint=fingerprint(self.model))
        return {**value,'resource':self.readiness()}

    def request(self,job_id):
        self.worker.ensure_available()
        with self.lock,self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            ensure_job_visible(db, job_id)
            source=self.store_source(db,job_id)
            token=fingerprint(self.model)
            active=db.execute("SELECT * FROM analysis_runs WHERE job_id=? AND state IN ('queued','running')",(job_id,)).fetchone()
            if active:
                if active['source_revision']!=source.source_revision or active['config_fingerprint']!=token:
                    self.conflict()
                return current(db,job_id,identity=self.model.identity,config_fingerprint=token)
            previous=db.execute('SELECT * FROM analysis_requests WHERE job_id=? ORDER BY created DESC LIMIT 1',(job_id,)).fetchone()
            parent=None
            if previous:
                same=previous['snapshot_hash']==snapshot_hash(source) and previous['config_fingerprint']==token
                if previous['state']=='pending' and not same:
                    db.execute("UPDATE analysis_requests SET state='cancelled' WHERE id=?",(previous['id'],))
                if same and previous['state']=='materialized':
                    run=db.execute('SELECT state FROM analysis_runs WHERE request_id=?',(previous['id'],)).fetchone()
                    if run and run['state']=='completed':return current(db,job_id,identity=self.model.identity,config_fingerprint=token)
                if previous['state']!='pending' or not same:parent=previous['id']
            register_source(db,job_id,token,parent=parent)
        self.recover()
        return self.status(job_id)

    @staticmethod
    def conflict():
        error=DomainError('기존 목차 생성을 취소한 뒤 최신 저장본으로 갱신해주세요.',409)
        error.code='ACTIVE_SOURCE_CONFLICT'
        raise error

    @staticmethod
    def store_source(db,job_id):
        from .analysis_schema import capture_source
        try:return capture_source(db,job_id)
        except SourceContractError as exc:
            error=DomainError(str(exc),exc.status);error.code=exc.code
            raise error from None

    def recover(self, job_id=None, *, enqueue=True):
        if self.stopping.is_set():return
        available=self.readiness()['available']
        token=fingerprint(self.model)
        with self.lock,self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            pending=db.execute("""SELECT r.id,r.job_id,r.source_revision,r.input_hash,
                r.config_fingerprint,r.parent_request_id,r.blocked_reason
                FROM analysis_requests r JOIN jobs j ON j.id=r.job_id
                JOIN batches b ON b.id=j.batch_id
                WHERE r.state='pending' AND b.state NOT IN ('resetting','reset_failed','stopped','stop_requested')
                AND (? IS NULL OR j.id=?) AND (? IS NOT NULL OR NOT EXISTS
                (SELECT 1 FROM jobs other WHERE other.batch_id=j.batch_id AND other.state IN ('queued','processing','stop_requested'))
                ) ORDER BY r.created""",(job_id,job_id,job_id)).fetchall()
            for request in pending:
                reason='CONFIG_CHANGED' if request['config_fingerprint']!=token else 'MODEL_MISSING' if not available else None
                if reason!=request['blocked_reason']:
                    db.execute('UPDATE analysis_requests SET blocked_reason=? WHERE id=?',(reason,request['id']))
                if reason:continue
                previous=db.execute('SELECT max(analysis_revision) AS revision FROM analysis_runs WHERE job_id=?',(request['job_id'],)).fetchone()['revision'] or 0
                if db.execute("SELECT 1 FROM analysis_runs WHERE job_id=? AND state IN ('queued','running')",(request['job_id'],)).fetchone():continue
                prior=db.execute("SELECT checkpoint FROM analysis_runs WHERE request_id=? AND config_fingerprint=? AND input_hash=? AND state='failed'",(request['parent_request_id'],token,request['input_hash'])).fetchone()
                checkpoint=prior['checkpoint'] if prior else '{}'
                db.execute("""INSERT INTO analysis_runs(id,job_id,analysis_revision,source_revision,input_hash,
                    pipeline,identity,state,created,request_id,config_fingerprint,checkpoint,phase)
                    VALUES (?,?,?,?,?,?,?,'queued',?,?,?,?,'waiting_worker')""",
                    (uuid.uuid4().hex,request['job_id'],previous+1,request['source_revision'],request['input_hash'],
                     PIPELINE_V2,_json(self.model.identity),time.time(),request['id'],token,checkpoint))
                db.execute("UPDATE analysis_requests SET state='materialized',blocked_reason=NULL WHERE id=?",(request['id'],))
            ids=[r['id'] for r in db.execute("""SELECT r.id FROM analysis_runs r JOIN jobs j ON j.id=r.job_id
                JOIN batches b ON b.id=j.batch_id WHERE r.state='queued'
                AND b.state NOT IN ('resetting','reset_failed','stopped','stop_requested')
                AND (? IS NULL OR j.id=?) AND (? IS NOT NULL OR NOT EXISTS
                (SELECT 1 FROM jobs other WHERE other.batch_id=j.batch_id AND other.state IN ('queued','processing','stop_requested')))
                ORDER BY r.created""",(job_id,job_id,job_id))]
            notify=[rid for rid in ids if rid not in self.notified]
            self.notified.update(notify)
        for rid in notify if enqueue else []:
            try:self.worker.submit_analysis(rid)
            except Exception:
                with self.lock:self.notified.discard(rid)
                raise
        return notify

    def automatic(self,batch_id):
        # Requests were committed with each STT result. Never backfill old jobs.
        self.recover()

    def cancel(self,job_id):
        with self.lock,self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            self.store.job(job_id)
            ids=[r['id'] for r in db.execute("SELECT id FROM analysis_runs WHERE job_id=? AND state IN ('queued','running')",(job_id,))]
            db.execute("""UPDATE analysis_requests SET state='cancelled' WHERE job_id=? AND
                (state='pending' OR id IN (SELECT request_id FROM analysis_runs WHERE job_id=? AND state IN ('queued','running')))""",(job_id,job_id))
            db.execute("UPDATE analysis_runs SET state='cancelled',error=NULL,error_code=NULL,phase='cancelled' WHERE job_id=? AND state IN ('queued','running')",(job_id,))
            if self.active in ids:self.events.setdefault(self.active,threading.Event()).set()
            active=self.active in ids
        if active:self.model.close()
        return self.status(job_id)

    def execute(self,rid):
        with self.lock,self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute("SELECT * FROM analysis_runs WHERE id=? AND state='queued'",(rid,)).fetchone()
            if row is None:
                self.notified.discard(rid);return
            run=dict(row)
            if run['request_id'] is None:
                legacy=True
            else:
                legacy=False
                claimed=db.execute("UPDATE analysis_runs SET state='running',phase='loading',error=NULL,error_code=NULL WHERE id=? AND state='queued'",(rid,)).rowcount
                if claimed!=1:return
                request=db.execute('SELECT * FROM analysis_requests WHERE id=?',(run['request_id'],)).fetchone()
                request=dict(request) if request else None
                self.active=rid;event=self.events.setdefault(rid,threading.Event())
        if legacy:
            try:return super().execute(rid)
            finally:self.notified.discard(rid)
        def check():
            if event.is_set() or self.stopping.is_set() or self.worker.stop_event.is_set():raise InterruptedError()
        try:
            source = self._validated_source(request, run)
            result = self._generate_result(rid, run, source, check)
            check()
            self._publish_result(rid, run, request, result)
        except InterruptedError:
            if self.stopping.is_set() or self.worker.stop_event.is_set():
                self._update(rid,state='queued',phase='waiting_worker',error=None)
            else:self._update(rid,state='cancelled',phase='cancelled',error=None)
        except Exception as exc:
            safe=isinstance(exc,(DomainError,SourceContractError))
            self._update(rid,state='failed',phase='failed',error=str(exc) if safe else '목차 생성에 실패했습니다. 다시 시도해주세요.',error_code=getattr(exc,'code','ANALYSIS_FAILED'))
        finally:
            with self.lock:
                self.active=None;self.events.pop(rid,None);self.notified.discard(rid)

    def _validated_source(self, request, run):
        if not request or request['state']!='materialized':raise InterruptedError()
        source=validate_source(request['source_snapshot'],require_text=True)
        if (snapshot_hash(source)!=request['snapshot_hash'] or run['config_fingerprint']!=fingerprint(self.model)
                or request['config_fingerprint']!=run['config_fingerprint']
                or run['input_hash']!=request['input_hash'] or run['pipeline']!=PIPELINE_V2):
            raise DomainError('고정 입력 또는 분석 설정이 변경되었습니다. 다시 요청해주세요.',409)
        return source

    def _generate_result(self, rid, run, source, check):
        before=dict(getattr(self.model,'metrics',{}))
        check()
        payload=analyze(source,self.model,check,checkpoint=json.loads(run['checkpoint']),
            phase=lambda phase:self._update(rid,phase=phase),
            save=lambda state,progress:self._update(rid,checkpoint=_json(state),progress=progress,phase='chapters'))
        metrics=dict(getattr(self.model,'metrics',{}))
        for key in ('calls','prompt_tokens','completion_tokens','generation_seconds','load_seconds'):
            if key in metrics:metrics[key]-=before.get(key,0)
        self._update(rid,phase='validating')
        result=assemble(source,payload,run,self.model.identity,metrics)
        return result

    def _publish_result(self, rid, run, request, result):
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            persisted=db.execute('SELECT * FROM analysis_requests WHERE id=?',(run['request_id'],)).fetchone()
            if (not persisted or persisted['state']!='materialized'
                    or persisted['source_snapshot']!=request['source_snapshot']
                    or persisted['config_fingerprint']!=run['config_fingerprint']):raise InterruptedError()
            db.execute("UPDATE analysis_runs SET state='completed',phase='completed',result=?,progress=1,error=NULL,error_code=NULL WHERE id=? AND state='running'",(_json(result),rid))
