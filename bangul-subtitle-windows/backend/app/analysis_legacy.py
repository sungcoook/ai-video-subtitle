"""Revision-bound per-video analyses, executed on the existing serial worker."""
import hashlib
import copy
import json
import re
import threading
import time
import uuid

from .analysis_model import LlamaTextModel
from .segment_edits import current_segments
from .errors import DomainError

PIPELINE = 'chapters-v5-evidence-batched45s-window5000-token2800'


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def snapshot(db, job_id):
    row = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
    if not row:
        raise DomainError('영상을 찾을 수 없습니다.', 404)
    job = dict(row)
    rows = [dict(s) for s in current_segments(db, job_id)]
    content = [{'id': r['id'], 'start': r['start'], 'end': r['end'], 'text': r['saved_text']} for r in rows]
    return job, content, hashlib.sha256(_json(content).encode()).hexdigest()


def current(db, job_id, required=False, identity=None, config_fingerprint=None):
    job, rows, input_hash = snapshot(db, job_id)
    latest = db.execute('SELECT * FROM analysis_runs WHERE job_id=? ORDER BY analysis_revision DESC LIMIT 1',
                        (job_id,)).fetchone()
    saved = db.execute("SELECT * FROM analysis_runs WHERE job_id=? AND state='completed' ORDER BY analysis_revision DESC LIMIT 1",
                       (job_id,)).fetchone()
    result = json.loads(saved['result']) if saved else None
    ready = bool(saved and saved['source_revision'] == job['revision'] and saved['input_hash'] == input_hash
                 and saved['pipeline'] == PIPELINE and (identity is None or saved['identity'] == _json(identity)))
    if result and result.get('schema_version') in (2, 3, 4):
        from .analysis_schema import capture_source, source_hash, snapshot_hash, SourceContractError
        from .analysis_topics import PIPELINE_V2
        try:
            source = capture_source(db, job_id)
            ready = bool(saved['source_revision'] == job['revision']
                and saved['input_hash'] == source_hash(source.segments)
                and result['snapshot_hash'] == snapshot_hash(source)
                and saved['pipeline'] == PIPELINE_V2
                and (identity is None or saved['identity'] == _json(identity))
                and (config_fingerprint is None or saved['config_fingerprint'] == config_fingerprint))
        except SourceContractError:
            ready = False
    status = latest['state'] if latest else 'unavailable'
    if saved and not ready and status not in ('queued', 'running'):
        status = 'stale'
    elif ready and status not in ('queued', 'running', 'failed', 'cancelled'):
        status = 'completed'
    public = {'status': status, 'available': ready, 'source_revision': job['revision'],
              'result': result if ready else None,
              'run_id': latest['id'] if latest else None,
              'progress': latest['progress'] if latest else 0,
              'error': latest['error'] if latest else None,
              'completed_source_revision': saved['source_revision'] if saved else None}
    public.update(freshness='current' if ready else 'stale' if saved else 'none',
                  execution_status=latest['state'] if latest else 'none',
                  km101_ready=bool(ready and result.get('schema_version') in (2, 3, 4)),
                  km101_reason=None if ready and result.get('schema_version') in (2, 3, 4) else 'schema_upgrade_required' if ready else 'analysis_unavailable')
    columns={r['name'] for r in db.execute('PRAGMA table_info(analysis_runs)')}
    if 'phase' in columns:
        public['phase']=latest['phase'] if latest else None
        public['latest_run']=dict(id=latest['id'],state=latest['state'],phase=latest['phase'],
            error_code=latest['error_code'],error=latest['error']) if latest else None
        pending=db.execute("SELECT id,blocked_reason FROM analysis_requests WHERE job_id=? AND state='pending' ORDER BY created DESC LIMIT 1",(job_id,)).fetchone()
        if pending:
            public.update(status='queued',execution_status='pending',phase='waiting_resource' if pending['blocked_reason'] else 'waiting_worker',
                          blocked_reason=pending['blocked_reason'],request_id=pending['id'])
    if required and not ready:
        raise DomainError('현재 저장 자막의 목차가 준비되지 않았습니다. 생성 또는 갱신 후 내려받아주세요.', 409)
    return public


def clean_text(value, maximum):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise DomainError('모델의 제목·요약 길이 또는 내용 형식이 유효하지 않습니다.', 409)
    return value.strip()


def validate_numbers(text, source):
    # A conservative guard, not a semantic faithfulness guarantee.
    if any(number not in source for number in re.findall(r'\d+(?:[.,]\d+)*', text)):
        raise DomainError('원문에 없는 숫자가 요약에서 발견됐습니다. 결과를 확인할 수 없어 저장하지 않았습니다.', 409)


class LegacyAnalyses:
    def __init__(self, store, settings, worker, model_factory=None, auto_enabled=True):
        self.store, self.settings, self.worker = store, settings, worker
        self.model = model_factory(settings) if model_factory else LlamaTextModel(settings)
        self.stopping = threading.Event()
        self.events = {}
        self.lock = threading.RLock()
        self.active = None
        self.auto_enabled = auto_enabled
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
            db.execute("UPDATE analysis_runs SET state='queued' WHERE state='running'")

    def readiness(self):
        return self.model.readiness()

    def status(self, job_id):
        with self.store.connection() as db:
            db.execute('BEGIN')
            value = current(db, job_id, identity=self.model.identity)
        return {**value, 'resource': self.readiness()}

    def recover(self):
        with self.store.connection() as db:
            ids = [r['id'] for r in db.execute("SELECT id FROM analysis_runs WHERE state='queued' ORDER BY created")]
        for rid in ids:
            self.worker.submit_analysis(rid)

    def request(self, job_id):
        self.worker.ensure_available()
        if not self.readiness()['available']:
            raise DomainError(self.readiness()['reason'], 409)
        with self.lock, self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            job, rows, h = snapshot(db, job_id)
            if job['state'] != 'completed' or not rows:
                raise DomainError('자막 생성이 완료된 영상에서 목차를 만들 수 있습니다.', 409)
            previous = db.execute('SELECT * FROM analysis_runs WHERE job_id=? ORDER BY analysis_revision DESC LIMIT 1',
                                  (job_id,)).fetchone()
            identity = _json(self.model.identity)
            same = bool(previous and previous['input_hash'] == h and previous['source_revision'] == job['revision']
                        and previous['pipeline'] == PIPELINE and previous['identity'] == identity)
            if same and previous['state'] in ('queued', 'running', 'completed'):
                return current(db, job_id, identity=self.model.identity)
            if previous and previous['state'] in ('queued', 'running'):
                raise DomainError('기존 요약 생성을 취소한 뒤 다시 요청해주세요.', 409)
            rid = uuid.uuid4().hex
            revision = previous['analysis_revision'] + 1 if previous else 1
            checkpoint = previous['checkpoint'] if same else '{}'
            db.execute('INSERT INTO analysis_runs(id,job_id,analysis_revision,source_revision,input_hash,pipeline,identity,state,checkpoint,created) '
                       "VALUES (?,?,?,?,?,?,?,'queued',?,?)",
                       (rid, job_id, revision, job['revision'], h, PIPELINE, identity, checkpoint, time.time()))
        self.worker.submit_analysis(rid)
        return self.status(job_id)

    def automatic(self, batch_id):
        if not self.auto_enabled or not self.readiness()['available']:
            return
        for job in self.store.batch(batch_id)['jobs']:
            if job['state'] == 'completed':
                try:
                    self.request(job['id'])
                except DomainError:
                    pass

    def cancel(self, job_id):
        with self.lock, self.store.connection() as db:
            rows = db.execute("SELECT id FROM analysis_runs WHERE job_id=? AND state IN ('queued','running')", (job_id,)).fetchall()
            for row in rows:
                if row['id'] == self.active:
                    self.events.setdefault(row['id'], threading.Event()).set()
            db.execute("UPDATE analysis_runs SET state='cancelled',error=NULL WHERE job_id=? AND state IN ('queued','running')", (job_id,))
            stop_model = self.active in {r['id'] for r in rows}
        if stop_model:
            self.model.close()
        return self.status(job_id)

    def close(self):
        self.stopping.set()
        self.model.close()

    def _update(self, rid, **values):
        with self.store.connection() as db:
            fields = ','.join(f'{k}=?' for k in values)
            db.execute(f"UPDATE analysis_runs SET {fields} WHERE id=? AND state='running'", (*values.values(), rid))

    def execute(self, rid):
        # Historical queued runs cannot invoke retired chapter-summary generation.
        with self.store.connection() as db:
            db.execute("UPDATE analysis_runs SET state='failed',error=? WHERE id=? AND state='queued'",
                       ('분석 방식이 변경되었습니다. 현재 설정으로 다시 생성해주세요.', rid))
