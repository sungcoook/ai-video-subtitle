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
    if result and result.get('schema_version') == 2:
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
                  km101_ready=bool(ready and result.get('schema_version') == 2),
                  km101_reason=None if ready and result.get('schema_version') == 2 else 'schema_upgrade_required' if ready else 'analysis_unavailable')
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
        raise DomainError('현재 저장 자막의 요약·목차가 준비되지 않았습니다. 생성 또는 갱신 후 내려받아주세요.', 409)
    return public


def clean_text(value, maximum):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise DomainError('모델의 제목·요약 길이 또는 내용 형식이 유효하지 않습니다.', 409)
    return value.strip()


def validate_numbers(text, source):
    # A conservative guard, not a semantic faithfulness guarantee.
    if any(number not in source for number in re.findall(r'\d+(?:[.,]\d+)*', text)):
        raise DomainError('원문에 없는 숫자가 요약에서 발견됐습니다. 결과를 확인할 수 없어 저장하지 않았습니다.', 409)


CHAPTER_SCHEMA = {'type': 'object', 'properties': {'chapters': {'type': 'array', 'minItems': 1,
    'maxItems': 12, 'items': {'type': 'object', 'properties': {
        'end_index': {'type': 'integer'}, 'title': {'type': 'string'}, 'summary': {'type': 'string'},
        'source_indices': {'type': 'array', 'items': {'type': 'integer'}, 'minItems': 1}},
        'required': ['end_index', 'title', 'summary', 'source_indices'], 'additionalProperties': False}}},
    'required': ['chapters'], 'additionalProperties': False}
SUMMARY_SCHEMA = {'type': 'object', 'properties': {'summary': {'type': 'string'}},
                  'required': ['summary'], 'additionalProperties': False}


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
                raise DomainError('자막 생성이 완료된 영상에서 요약·목차를 만들 수 있습니다.', 409)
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
        with self.lock, self.store.connection() as db:
            row = db.execute("SELECT * FROM analysis_runs WHERE id=? AND state='queued'", (rid,)).fetchone()
            if not row:
                return
            run = dict(row)
            db.execute("UPDATE analysis_runs SET state='running',error=NULL WHERE id=?", (rid,))
            self.active = rid
            event = self.events.setdefault(rid, threading.Event())
        def check():
            if event.is_set() or self.stopping.is_set() or self.worker.stop_event.is_set():
                raise InterruptedError()
        try:
            metrics_before = dict(getattr(self.model, 'metrics', {}))
            with self.store.connection() as db:
                db.execute('BEGIN')
                job, rows, h = snapshot(db, run['job_id'])
            if h != run['input_hash'] or job['revision'] != run['source_revision']:
                raise DomainError('저장 자막이 변경되었습니다. 최신 저장본으로 다시 생성해주세요.', 409)
            if run['identity'] != _json(self.model.identity) or run['pipeline'] != PIPELINE:
                raise DomainError('요약 설정이 변경되었습니다. 다시 생성해주세요.', 409)
            check()
            self.model.start(check)
            windows, window = [], []
            for item in rows:
                if not item['text'].strip():
                    continue
                if window and sum(len(s['text']) for s in window) + len(item['text']) > 5000:
                    windows.append(window)
                    window = []
                window.append(item)
            if window:
                windows.append(window)
            if not windows:
                raise DomainError('요약할 자막 내용이 없습니다.', 409)
            # Split at existing segment boundaries using the real model tokenizer.
            i = 0
            while i < len(windows):
                check()
                if self.model.token_count(_json(windows[i])) > 2800:
                    if len(windows[i]) == 1:
                        raise DomainError('한 자막 구간의 내용이 너무 깁니다. 구간을 나누어 저장한 후 다시 생성해주세요.', 409)
                    mid = len(windows[i]) // 2
                    windows[i:i+1] = [windows[i][:mid], windows[i][mid:]]
                else:
                    i += 1
            saved = json.loads(run['checkpoint'])
            chapters = saved.get('chapters', [])
            done = saved.get('windows', 0)
            if not isinstance(done, int) or not 0 <= done <= len(windows):
                raise DomainError('요약 체크포인트가 유효하지 않습니다.', 409)
            for wi, items in enumerate(windows):
                if wi < done:
                    continue
                check()
                data = [{'index': n, 'text': s['text']} for n, s in enumerate(items, 1)]
                transitions, previous_time = [], items[0]['start']
                for n, item in enumerate(items, 1):
                    if (n > 1 and item['start'] - previous_time >= 45 and len(transitions) < 11 and
                            re.match(r'\s*(이제|다음으로|마지막으로).{0,40}(절차|설명|정리|살펴|다루)', item['text'])):
                        transitions.append(n)
                        previous_time = item['start']
                required_ends = [n-1 for n in transitions]
                prompt = ('아래 자료를 시간순의 연속 주제 목차로 나누고 각 제목과 간단한 핵심 요약을 작성하라. '
                          '주제나 절차 단계가 명확히 전환되면 별도 목차로 나누며, 한 제목에 여러 단계를 나열하지 않는다. '
                          '내용이 같은 때에만 한 목차로 유지한다. 제목에 번호를 붙이지 않는다. 구간 요약은 핵심 1~3문장으로 작성한다. '
                          '각 end_index는 그 목차의 마지막 자료 번호이며 모든 자료를 순서대로 정확히 한 번 포함한다. '
                          f'마지막 end_index는 {len(items)}여야 한다. source_indices는 해당 목차 안에서 요약의 근거가 된 번호다. '
                          f'명시적 절차 전환이 시작되는 번호는 {transitions}다. '
                          f'end_index {required_ends}에서는 앞 목차를 반드시 끝내고 새 목차를 시작한다. '
                          '숫자와 금지·조건·예외를 보존하고 추측하지 않는다. 자료:\n' + _json(data))
                schema = copy.deepcopy(CHAPTER_SCHEMA)
                schema['properties']['chapters']['minItems'] = len(transitions)+1
                output = self.model.generate(prompt, schema, check)
                parts = output.get('chapters')
                if not isinstance(parts, list) or not 1 <= len(parts) <= 12:
                    raise DomainError('목차 구조를 검증하지 못했습니다.', 409)
                start = 0
                for part in parts:
                    end = part.get('end_index')
                    if type(end) is not int or not start < end <= len(items):
                        raise DomainError('목차 범위가 원문 순서와 다릅니다.', 409)
                    evidence = part.get('source_indices')
                    if not isinstance(evidence, list) or not evidence or any(type(n) is not int or not start < n <= end for n in evidence):
                        raise DomainError('목차의 원문 근거가 유효하지 않습니다.', 409)
                    title, summary = clean_text(part.get('title'), 120), clean_text(part.get('summary'), 2000)
                    source = ' '.join(s['text'] for s in items[start:end])
                    validate_numbers(title + '\n' + summary, source)
                    begin_ms, end_ms = round(items[start]['start'] * 1000), round(items[end-1]['end'] * 1000)
                    if (not 0 <= begin_ms < end_ms <= round(job['duration'] * 1000) or
                            (chapters and begin_ms < chapters[-1]['end_ms'])):
                        raise DomainError('목차 시간이 영상 범위 또는 앞 목차와 맞지 않습니다.', 409)
                    chapters.append({'id': f'chapter-{len(chapters)+1:03}', 'title': title,
                                     'summary': summary, 'start_ms': begin_ms, 'end_ms': end_ms,
                                     'source_segment_ids': list(dict.fromkeys(items[n-1]['id'] for n in evidence))})
                    start = end
                if start != len(items):
                    raise DomainError('목차에서 누락된 원문이 있습니다.', 409)
                if not set(required_ends).issubset({p['end_index'] for p in parts}):
                    raise DomainError('명시적 절차 전환이 목차에 반영되지 않았습니다. 다시 생성해주세요.', 409)
                self._update(rid, checkpoint=_json({'windows': wi+1, 'chapters': chapters}),
                             progress=.85 * (wi+1) / len(windows))
            sources = {s['id']: s['text'] for s in rows}
            notes = [{'title': c['title'], 'summary': c['summary'],
                      'source_excerpt': next((sources[sid] for sid in c['source_segment_ids']
                                              if sid in sources and len(sources[sid]) <= 800), '')}
                     for c in chapters]
            # Hierarchical reduction bounds the final prompt without dropping a chapter.
            while self.model.token_count(_json(notes)) > 2800:
                reduced, chunk = [], []
                for note in notes:
                    if chunk and self.model.token_count(_json(chunk + [note])) > 2400:
                        reduced.append(self._summarize(chunk, check))
                        chunk = []
                    chunk.append(note)
                if chunk:
                    reduced.append(self._summarize(chunk, check))
                if self.model.token_count(_json(reduced)) >= self.model.token_count(_json(notes)):
                    raise DomainError('요약 중간 자료가 너무 깁니다. 다시 생성해주세요.', 409)
                notes = reduced
            summary = chapters[0]['summary'] if len(chapters) == 1 else self._summarize(notes, check)
            validate_numbers(summary, ' '.join(s['text'] for s in rows))
            metrics = dict(getattr(self.model, 'metrics', {}))
            for key in ('calls', 'prompt_tokens', 'completion_tokens', 'generation_seconds'):
                if key in metrics:
                    metrics[key] -= metrics_before.get(key, 0)
            result = {'schema_version': 1, 'analysis_id': rid, 'analysis_revision': run['analysis_revision'],
                      'source_revision': run['source_revision'], 'input_hash': h, 'pipeline': PIPELINE,
                      'media': {'filename': job['name'], 'duration_ms': round(job['duration'] * 1000), 'sha256': job['digest']},
                      'summary': summary, 'chapters': chapters, 'provenance': self.model.identity,
                      'execution': metrics,
                      'created_at': time.time(), 'review_status': 'automatic_draft'}
            check()
            # Revision is checked in the same write transaction as publication.
            with self.store.connection() as db:
                db.execute('BEGIN IMMEDIATE')
                now, _, latest_hash = snapshot(db, job['id'])
                if now['revision'] != run['source_revision'] or latest_hash != h:
                    raise DomainError('생성 중 자막이 변경되었습니다. 최신 저장본으로 다시 생성해주세요.', 409)
                db.execute("UPDATE analysis_runs SET state='completed',result=?,progress=1,error=NULL WHERE id=? AND state='running'",
                           (_json(result), rid))
        except InterruptedError:
            self._update(rid, state='cancelled', error=None)
        except Exception as exc:
            message = str(exc) if isinstance(exc, DomainError) else '요약·목차 생성에 실패했습니다. 실행 환경과 원문을 확인하고 다시 시도해주세요.'
            self._update(rid, state='failed', error=message)
        finally:
            with self.lock:
                self.active = None
                self.events.pop(rid, None)

    def _summarize(self, notes, check):
        output = self.model.generate('아래 시간순 목차별 핵심 내용을 모두 고려해 영상 전체 내용을 3~5개의 간결한 문장으로 요약하라. '
            '목차 제목이나 원문을 그대로 반복하지 말고 핵심 조건과 예외를 보존한다. 원문에 없는 내용은 추가하지 않는다. 자료:\n' + _json(notes), SUMMARY_SCHEMA, check)
        return clean_text(output.get('summary'), 6000)
