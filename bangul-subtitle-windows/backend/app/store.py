import json
import math
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from .errors import DomainError, JobStopped
from .history import ensure_batch_visible, ensure_job_visible
from .subtitle_results import validate_generated_segments, prepare_generated_segments
from .subtitle_exports import timestamp, timed_cues, sami_events, export_text, preview_labels
from .config import MODEL_REPOS
from .segmentation import segment_subtitles, validate_mode
from .segment_edits import current_segments, normalize_structure

# 저장소 이름 → 화면 모델 ID (DB의 jobs.model 에는 저장소 이름이 기록된다)
MODEL_ALIASES = {repo: name for name, repo in MODEL_REPOS.items()}


def natural_key(value):
    return tuple((1, int(part)) if part.isdigit() else (0, part.casefold())
                 for part in re.split(r'(\d+)', value))


def safe_relative(value):
    value = value.replace('\\', '/')
    parts = value.split('/')
    if (not value or len(value) > 500 or any(p in ('', '.', '..') for p in parts)
            or any(ord(c) < 32 for c in value) or ':' in value or value.startswith('/')):
        raise DomainError('안전하지 않은 파일 상대 경로입니다.')
    return str(PurePosixPath(value))








def normalize_changes(rows, changes):
    allowed = {r['id'] for r in rows}
    if len({s['id'] for s in changes}) != len(changes) or any(s['id'] not in allowed for s in changes):
        raise DomainError('자막 구간 ID가 유효하지 않습니다.')
    normalized = {}
    for item in changes:
        text = item['text'].replace('\r\n', '\n').replace('\r', '\n')
        if not text.strip() or '\n\n' in text or '\x00' in text or len(text) > 10000:
            raise DomainError('자막 문구는 비어 있거나 빈 줄을 포함할 수 없으며 최대 10,000자입니다.')
        normalized[item['id']] = text
    return normalized



class Store:
    def __init__(self, path):
        self.analysis_registration = None
        self.summary_registration = None
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript('''
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS batches (
              id TEXT PRIMARY KEY, created REAL NOT NULL, model TEXT, state TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS jobs (
              id TEXT PRIMARY KEY, batch_id TEXT NOT NULL REFERENCES batches(id), name TEXT NOT NULL,
              relative_path TEXT NOT NULL, path TEXT NOT NULL, digest TEXT NOT NULL,
              position INTEGER NOT NULL, state TEXT NOT NULL, model TEXT, duration REAL NOT NULL,
              processed REAL NOT NULL DEFAULT 0, progress REAL NOT NULL DEFAULT 0,
              error TEXT, started REAL, finished REAL, revision INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS segments (
              id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id), sequence INTEGER NOT NULL,
              start REAL NOT NULL, end REAL NOT NULL, original_text TEXT NOT NULL, saved_text TEXT NOT NULL,
              UNIQUE(job_id, sequence));
            CREATE TABLE IF NOT EXISTS revisions (
              job_id TEXT NOT NULL REFERENCES jobs(id), revision INTEGER NOT NULL,
              created REAL NOT NULL, content TEXT NOT NULL, PRIMARY KEY(job_id, revision));
            CREATE TABLE IF NOT EXISTS renders (
              id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id), revision INTEGER NOT NULL,
              state TEXT NOT NULL, path TEXT, error TEXT, created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS inference_checkpoints (
              job_id TEXT PRIMARY KEY REFERENCES jobs(id), content TEXT NOT NULL, digest TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS reset_intents (
              batch_id TEXT PRIMARY KEY, state TEXT NOT NULL, content TEXT NOT NULL, error TEXT);
            CREATE TRIGGER IF NOT EXISTS original_immutable BEFORE UPDATE OF original_text ON segments
              BEGIN SELECT RAISE(ABORT, 'original text is immutable'); END;
            CREATE TABLE IF NOT EXISTS recognition_originals (
              job_id TEXT PRIMARY KEY REFERENCES jobs(id), content TEXT NOT NULL);
            CREATE TRIGGER IF NOT EXISTS recognition_immutable BEFORE UPDATE ON recognition_originals
              BEGIN SELECT RAISE(ABORT, 'recognition original is immutable'); END;
            CREATE TRIGGER IF NOT EXISTS recognition_no_delete BEFORE DELETE ON recognition_originals
              BEGIN SELECT RAISE(ABORT, 'recognition original is immutable'); END;
            ''')
            # Replace the unconditional delete prohibition atomically, never
            # disable it globally. Only an authorized batch reset transaction
            # with its own persistent intent can delete that batch's originals.
            trigger = db.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name='recognition_no_delete'").fetchone()
            if 'reset_intents' not in trigger['sql']:
                db.execute('BEGIN IMMEDIATE')
                db.execute('DROP TRIGGER recognition_no_delete')
                db.execute("""CREATE TRIGGER recognition_no_delete BEFORE DELETE ON recognition_originals
                    WHEN NOT EXISTS (SELECT 1 FROM reset_intents r JOIN jobs j ON j.batch_id=r.batch_id
                                     WHERE j.id=OLD.job_id AND r.state='deleting')
                    BEGIN SELECT RAISE(ABORT,'recognition original is immutable'); END""")
            # Additive migration only: existing original/saved text and revisions
            # remain unchanged. Old jobs retain automatic segmentation.
            for table, additions in {'batches': {'history_deleted_at': 'REAL', 'interval_seconds': 'REAL', 'segmentation_mode': "TEXT NOT NULL DEFAULT 'auto'"},
                    'jobs': {'interval_seconds': 'REAL', 'segmentation_timing': "TEXT NOT NULL DEFAULT 'original'",
                             'segmentation_mode': "TEXT NOT NULL DEFAULT 'auto'", 'segmentation_note': 'TEXT'}}.items():
                columns = {row['name'] for row in db.execute(f'PRAGMA table_info({table})')}
                for name, definition in additions.items():
                    if name not in columns:
                        db.execute(f'ALTER TABLE {table} ADD COLUMN {name} {definition}')

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            with db:
                yield db
        finally:
            db.close()

    def recover(self):
        with self.connection() as db:
            db.execute("UPDATE jobs SET state='stopped', error=NULL, finished=? WHERE state='stop_requested'",
                       (time.time(),))
            db.execute("""UPDATE jobs SET state='stopped',error=NULL,finished=? WHERE state='processing'
                       AND id IN (SELECT job_id FROM inference_checkpoints)""",(time.time(),))
            db.execute("""UPDATE jobs SET state='stopped',error=NULL,finished=? WHERE state='queued'
                       AND batch_id IN (SELECT batch_id FROM jobs WHERE state='stopped')""",(time.time(),))
            db.execute("""UPDATE batches SET state='stopped' WHERE state='running'
                       AND id IN (SELECT batch_id FROM jobs WHERE state='stopped')""")
            db.execute("UPDATE batches SET state='stopped' WHERE state='stop_requested'")
            db.execute("UPDATE jobs SET state='failed', error=?, finished=? WHERE state IN ('processing','queued')",
                       ('앱 재시작으로 작업이 중단되었습니다. 재시도해주세요.', time.time()))
            db.execute("UPDATE batches SET state='interrupted' WHERE state='running'")
            db.execute("UPDATE renders SET state='failed',error=? WHERE state IN ('queued','rendering')",
                       ('앱 재시작으로 렌더링이 중단되었습니다. 다시 요청해주세요.',))

    def register(self, entries, batch_id=None, max_files=200, *, new_batch_id=None):
        if new_batch_id is not None and (batch_id or not re.fullmatch(r'[a-f0-9]{32}', new_batch_id)):
            raise ValueError('invalid new batch identifier')
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            if batch_id:
                ensure_batch_visible(db, batch_id)
                batch = db.execute('SELECT * FROM batches WHERE id=?', (batch_id,)).fetchone()
                if not batch:
                    raise DomainError('작업 묶음을 찾을 수 없습니다.', 404)
                if batch['state'] != 'draft':
                    raise DomainError('이미 시작한 작업에는 파일을 추가할 수 없습니다.', 409)
            else:
                batch_id = new_batch_id or uuid.uuid4().hex
                db.execute('INSERT INTO batches (id,created,model,state) VALUES (?,?,NULL,?)', (batch_id, time.time(), 'draft'))
            count = db.execute('SELECT count(*) FROM jobs WHERE batch_id=?', (batch_id,)).fetchone()[0]
            if count + len(entries) > max_files:
                raise DomainError(f'작업당 최대 {max_files}개까지 등록할 수 있습니다.')
            for item in entries:
                db.execute('''INSERT INTO jobs
                (id,batch_id,name,relative_path,path,digest,position,state,duration)
                VALUES (?,?,?,?,?,?,?,'waiting',?)''',
                (item['id'], batch_id, item['name'], item['relative_path'], str(item['path']),
                 item['digest'], count, item['duration']))
                count += 1
            self._sort(db, batch_id)
        return batch_id

    def _sort(self, db, batch_id):
        rows = db.execute('SELECT id,name,relative_path FROM jobs WHERE batch_id=?', (batch_id,)).fetchall()
        rows = sorted(rows, key=lambda r: (natural_key(r['name']), natural_key(r['relative_path']), r['id']))
        for i, row in enumerate(rows):
            db.execute('UPDATE jobs SET position=? WHERE id=?', (i, row['id']))

    def batches(self):
        with self.connection() as db:
            return [self._with_model_metadata({k: r[k] for k in r.keys() if k != 'history_deleted_at'}) for r in db.execute('SELECT * FROM batches WHERE history_deleted_at IS NULL ORDER BY created DESC')]

    def batch(self, batch_id):
        with self.connection() as db:
            db.execute('BEGIN')
            ensure_batch_visible(db, batch_id)
            batch = db.execute('SELECT * FROM batches WHERE id=?', (batch_id,)).fetchone()
            if not batch:
                raise DomainError('작업 묶음을 찾을 수 없습니다.', 404)
            result = self._with_model_metadata({k: batch[k] for k in batch.keys() if k != 'history_deleted_at'})
            rows = db.execute('SELECT * FROM jobs WHERE batch_id=? ORDER BY position', (batch_id,)).fetchall()
            jobs = [self.public_job(dict(r)) for r in rows]
            result['jobs'] = jobs
            result['completed'] = sum(j['state'] == 'completed' for j in jobs)
            result['failed'] = sum(j['state'] == 'failed' for j in jobs)
            result['stopped'] = sum(j['state'] == 'stopped' for j in jobs)
            result['stop_requested'] = sum(j['state'] == 'stop_requested' for j in jobs)
            result['restart_policy'] = 'confirmed_decoder_windows'
            result['resume_from_checkpoint'] = True
            result['restart_notice'] = '확정된 디코딩 창은 재사용하며 마지막 미확정 창부터 재개합니다. 유효한 체크포인트가 없으면 처음부터 시작할지 확인합니다.'
            result['stop_notice'] = ('일시중지되었습니다.'
                                     if result['state'] == 'stop_requested' else None)
            result['progress'] = (sum(j['progress'] for j in jobs) / len(jobs)) if jobs else 0
            return result

    def _with_model_metadata(self, item):
        if item.get('interval_seconds') is not None:
            item['segmentation_mode'] = 'time'  # Old numeric settings need no DB rewrite.
        stored = item.get('model')
        if not stored:
            return item
        if stored in MODEL_REPOS:
            alias, repo = stored, MODEL_REPOS[stored]
        elif stored in MODEL_ALIASES:
            alias, repo = MODEL_ALIASES[stored], stored
        else:
            # 지원을 끝낸 과거 모델(qwen3-asr·komix·large-v3 등)의 기록. 목록·결과 보기는 그대로 되고,
            # 재시도·재시작은 Worker.load_model / Settings.model_path 가 막는다.
            alias, repo = 'unsupported', stored
        item.update(model=alias, model_repo=repo, model_revision=None)
        # The repository in the existing DB model field remains authoritative,
        # even when optional revision metadata is not copied to a new PC.
        metadata = self.path.parent.parent / 'outputs/model_metadata' / (item['id'] + '.json')
        if metadata.is_file():
            try:
                identity = json.loads(metadata.read_text(encoding='utf-8'))
                if identity['model_repo'] != repo:
                    raise ValueError('identity mismatch')
                item['model_revision'] = identity.get('model_revision')
            except (ValueError, TypeError, KeyError, OSError):
                raise DomainError('모델 이력 파일이 손상되었습니다. 다른 모델로 대체하지 않습니다.', 409) from None
        return item

    def public_job(self, job):
        return self._with_model_metadata({k: v for k, v in job.items() if k not in ('path', 'digest')})

    def job(self, job_id):
        with self.connection() as db:
            row = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if not row:
                raise DomainError('영상을 찾을 수 없습니다.', 404)
            return self._with_model_metadata(dict(row))

    def segments(self, job_id):
        with self.connection() as db:
            return current_segments(db, job_id)

    def analysis_source(self, job_id, revision=None):
        """Read an immutable source contract without changing subtitle state."""
        from .analysis_schema import capture_source, SourceContractError
        try:
            with self.connection() as db:
                db.execute('BEGIN')
                return capture_source(db, job_id, revision)
        except SourceContractError as exc:
            error = DomainError(str(exc), exc.status)
            error.code = exc.code
            raise error from None

    def download_name(self, job_id, extension):
        from .download_names import download_filename
        with self.connection() as db:
            row=db.execute('SELECT j.*,b.created AS batch_created FROM jobs j JOIN batches b ON b.id=j.batch_id WHERE j.id=?',(job_id,)).fetchone()
            if not row:raise DomainError('영상을 찾을 수 없습니다.',404)
            return download_filename(dict(row),extension)

    def result(self, job_id):
        with self.connection() as db:
            db.execute('BEGIN')
            return self._result(db, job_id)

    def _result(self, db, job_id):
        row = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        if not row:
            raise DomainError('영상을 찾을 수 없습니다.', 404)
        baseline = [dict(r) for r in db.execute('SELECT * FROM segments WHERE job_id=? ORDER BY sequence', (job_id,))]
        segments = current_segments(db, job_id)
        original = db.execute('SELECT content FROM recognition_originals WHERE job_id=?', (job_id,)).fetchone()
        recognition = json.loads(original['content']) if original else [
            {'start': s['start'], 'end': s['end'], 'text': s['original_text']} for s in baseline]
        result = {'job': self.public_job(dict(row)), 'segments': segments,
                  'recognition_original': recognition, 'original_segments': baseline,
                  'structure_edited': any('source_ids' in s for s in segments)}
        if row['segmentation_mode'] in ('auto','adaptive'):
            from .subtitle_reflow import quality, fragmented_indices
            current=[dict(start=s['start'],end=s['end'],text=s['saved_text']) for s in segments]
            measures=quality(current)
            measures['fragmented_cues']=len(fragmented_indices(current,row['segmentation_mode']))
            measures['needs_review']=bool(measures['fragmented_cues'] or measures['long_over_8s'] or measures['long_over_48chars'] or measures['high_reading_speed'])
            result['segmentation_quality']=measures
        if row['segmentation_mode'] in ('auto','adaptive'):
            audit = self.path.parent.parent / 'outputs/segmentation_metadata' / (job_id+'.json')
            try:
                from .adaptive_segmentation import source_digest
                details = json.loads(audit.read_text(encoding='utf-8'))
                if (details.get('version') not in (1,2) or details.get('source_digest') != source_digest(recognition)
                        or (row['segmentation_timing'] in ('adaptive-original','auto-original') and details.get('applied'))):
                    raise ValueError('Segmentation audit mismatch')
                result['segmentation_report'] = {**details,'basis_revision':0,'scope':'initial_generation'}
            except (OSError, ValueError, TypeError, AttributeError):
                result['segmentation_report'] = {'status':'unavailable', 'viewing_quality':'unverified'}
        return result

    def start(self, batch_id, model, interval_seconds=None, model_identity=None, segmentation_mode=None):
        try:
            segmentation_mode = validate_mode(interval_seconds, segmentation_mode)
        except ValueError:
            raise DomainError('자막 분할 모드와 시간 설정이 일치하지 않습니다.') from None
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            ensure_batch_visible(db, batch_id)
            if db.execute("SELECT 1 FROM batches WHERE state IN ('running','stop_requested')").fetchone():
                raise DomainError('이미 처리 중인 작업이 있습니다.', 409)
            batch = db.execute('SELECT * FROM batches WHERE id=?', (batch_id,)).fetchone()
            if not batch:
                raise DomainError('작업 묶음을 찾을 수 없습니다.', 404)
            if batch['state'] != 'draft':
                raise DomainError('이미 시작한 작업입니다.', 409)
            if not db.execute('SELECT 1 FROM jobs WHERE batch_id=?', (batch_id,)).fetchone():
                raise DomainError('등록된 영상이 없습니다.')
            self._sort(db, batch_id)
            stored_model = model
            if model_identity is not None:
                if model not in MODEL_REPOS or model_identity.get('model_repo') != MODEL_REPOS[model]:
                    raise DomainError('모델 식별자가 선택한 모델과 일치하지 않습니다.')
                stored_model = model_identity['model_repo']
                folder = self.path.parent.parent / 'outputs/model_metadata'
                folder.mkdir(parents=True, exist_ok=True)
                ids = [batch_id] + [r['id'] for r in db.execute('SELECT id FROM jobs WHERE batch_id=?', (batch_id,))]
                for identifier in ids:
                    target = folder / (identifier + '.json')
                    partial = target.with_suffix('.tmp')
                    partial.write_text(json.dumps(model_identity, ensure_ascii=False, indent=2), encoding='utf-8')
                    partial.replace(target)
            db.execute("UPDATE jobs SET model=?,interval_seconds=?,segmentation_mode=?,state='queued' WHERE batch_id=?", (stored_model, interval_seconds, segmentation_mode, batch_id))
            db.execute("UPDATE batches SET model=?,interval_seconds=?,segmentation_mode=?,state='running' WHERE id=?", (stored_model, interval_seconds, segmentation_mode, batch_id))

    def retry(self, job_id, discard_checkpoint=False):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            ensure_job_visible(db, job_id)
            if db.execute("SELECT 1 FROM batches WHERE state IN ('running','stop_requested')").fetchone():
                raise DomainError('진행 중인 작업이 끝난 후 재시도해주세요.', 409)
            job = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if not job or job['state'] != 'failed':
                raise DomainError('실패한 작업만 재시도할 수 있습니다.', 409)
            if db.execute('SELECT 1 FROM recognition_originals WHERE job_id=?', (job_id,)).fetchone():
                raise DomainError('보존된 인식 원본이 있어 재시도를 차단했습니다.', 409)
            if discard_checkpoint:
                db.execute('DELETE FROM inference_checkpoints WHERE job_id=?', (job_id,))
            db.execute("UPDATE jobs SET state='queued',processed=0,progress=0,error=NULL,started=NULL,finished=NULL WHERE id=?", (job_id,))
            db.execute("UPDATE batches SET state='running' WHERE id=?", (job['batch_id'],))
            return self._with_model_metadata(dict(job))

    def update_job(self, job_id, **fields):
        allowed = {'state', 'processed', 'progress', 'error', 'started', 'finished'}
        if not fields.keys() <= allowed:
            raise ValueError('invalid job field')
        with self.connection() as db:
            db.execute('UPDATE jobs SET ' + ','.join(k+'=?' for k in fields) + ' WHERE id=?', (*fields.values(), job_id))

    def request_stop(self, batch_id):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            batch = db.execute('SELECT state FROM batches WHERE id=?', (batch_id,)).fetchone()
            if not batch:
                raise DomainError('작업 묶음을 찾을 수 없습니다.', 404)
            if batch['state'] in ('stopped', 'stop_requested', 'completed', 'partial', 'failed', 'interrupted'):
                return False
            if batch['state'] != 'running':
                raise DomainError('시작된 자막 생성 작업만 중지할 수 있습니다.', 409)
            now = time.time()
            db.execute("UPDATE jobs SET state='stopped',finished=?,error=NULL WHERE batch_id=? AND state='queued'", (now, batch_id))
            db.execute("UPDATE jobs SET state='stop_requested' WHERE batch_id=? AND state='processing'", (batch_id,))
            pending = db.execute("SELECT 1 FROM jobs WHERE batch_id=? AND state='stop_requested'", (batch_id,)).fetchone()
            stopped = db.execute("SELECT 1 FROM jobs WHERE batch_id=? AND state='stopped'", (batch_id,)).fetchone()
            derived = self._derived_pending(db, batch_id)
            if pending or stopped or derived:
                state = 'stop_requested' if pending or 'running' in derived else 'stopped'
            else:
                states = [r['state'] for r in db.execute('SELECT state FROM jobs WHERE batch_id=?', (batch_id,))]
                failed = states.count('failed')
                state = 'completed' if not failed else 'failed' if failed == len(states) else 'partial'
            db.execute("UPDATE batches SET state=? WHERE id=? AND state NOT IN ('resetting','reset_failed')", (state, batch_id))
            return True

    def restart(self, batch_id, discard_checkpoints=()):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            ensure_batch_visible(db, batch_id)
            batch = db.execute('SELECT state FROM batches WHERE id=?', (batch_id,)).fetchone()
            if not batch:
                raise DomainError('작업 묶음을 찾을 수 없습니다.', 404)
            if batch['state'] == 'running':
                return False  # An identical restart cannot enqueue another attempt.
            if batch['state'] != 'stopped':
                raise DomainError('중지 완료된 작업만 재시작할 수 있습니다. 중지 요청 중이면 기다려주세요.', 409)
            if db.execute("SELECT 1 FROM batches WHERE state IN ('running','stop_requested')").fetchone():
                raise DomainError('다른 자막 생성 작업이 끝난 후 재시작해주세요.', 409)
            jobs = db.execute("SELECT id,path FROM jobs WHERE batch_id=? AND state='stopped'", (batch_id,)).fetchall()
            if not jobs and not self._derived_pending(db, batch_id):
                raise DomainError('재시작할 중지 영상이 없습니다.', 409)
            for job in jobs:
                if not Path(job['path']).is_file():
                    raise DomainError('재시작할 원본 영상 파일이 없습니다. 원본 입력 파일을 확인해주세요.', 409)
                if (db.execute('SELECT 1 FROM recognition_originals WHERE job_id=?', (job['id'],)).fetchone()
                        or db.execute('SELECT 1 FROM segments WHERE job_id=?', (job['id'],)).fetchone()):
                    raise DomainError('중지 영상에 기존 원본 결과가 있어 덮어쓰지 않았습니다. 작업 상태를 확인해주세요.', 409)
            for identifier in discard_checkpoints:
                if identifier not in {j['id'] for j in jobs}:
                    raise DomainError('체크포인트 초기화 대상이 다릅니다.', 409)
                db.execute('DELETE FROM inference_checkpoints WHERE job_id=?', (identifier,))
            db.execute("UPDATE jobs SET state='queued',processed=0,progress=0,error=NULL,started=NULL,finished=NULL WHERE batch_id=? AND state='stopped'", (batch_id,))
            db.execute("UPDATE batches SET state='running' WHERE id=?", (batch_id,))
            return True

    def claim_job(self, job_id):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            changed = db.execute("""UPDATE jobs SET state='processing',started=?,error=NULL
                WHERE id=? AND state='queued' AND batch_id IN (SELECT id FROM batches WHERE state='running')""",
                (time.time(), job_id)).rowcount
            return bool(changed)

    def acknowledge_stop(self, job_id):
        with self.connection() as db:
            db.execute("UPDATE jobs SET state='stopped',finished=?,error=NULL WHERE id=? AND state='stop_requested'",
                       (time.time(), job_id))

    def fail_job(self, job_id, message):
        with self.connection() as db:
            # A racing stop is acknowledged by the worker only after cleanup.
            db.execute("""UPDATE jobs SET state='failed',error=?,finished=?
                WHERE id=? AND state IN ('processing','queued')""", (message, time.time(), job_id))

    def complete(self, job_id, segments):
        job = self.job(job_id)
        validate_generated_segments(segments, job['duration'])
        if job['state'] in ('stop_requested', 'stopped'):
            raise JobStopped()
        mode = 'time' if job['interval_seconds'] is not None else job.get('segmentation_mode', 'auto')
        audit = {}
        canonical, timing, note = prepare_generated_segments(
            segments, job['interval_seconds'], mode, duration=job['duration'],
            report=audit, segmenter=segment_subtitles)
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            state = db.execute('SELECT state FROM jobs WHERE id=?', (job_id,)).fetchone()
            validate_generated_segments(canonical, job['duration'])
            if state and state['state'] in ('stop_requested', 'stopped'):
                raise JobStopped()
            if db.execute('SELECT 1 FROM segments WHERE job_id=?', (job_id,)).fetchone():
                raise DomainError('기존 원본 자막을 덮어쓸 수 없습니다.', 409)
            if mode in ('auto','adaptive'):
                target = self.path.parent.parent / 'outputs/segmentation_metadata' / (job_id+'.json')
                partial = target.with_suffix('.'+uuid.uuid4().hex+'.tmp')
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    # Never overwrite prior diagnostic artifacts.
                    if target.exists():
                        raise OSError('Existing segmentation audit')
                    partial.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding='utf-8')
                    partial.rename(target)
                except (OSError, TypeError, ValueError):
                    # A transformation without its audit is not accepted.
                    canonical, timing = segments, mode+'-original'
                    note = '분할 판단 내역을 보존하지 못해 원구간을 유지했습니다. 자막 구간을 확인해주세요.'
                finally:
                    try:
                        if partial.exists(): partial.unlink()
                    except OSError:
                        pass
            db.execute('INSERT INTO recognition_originals VALUES (?,?)',
                       (job_id, json.dumps(segments, ensure_ascii=False)))
            for i, s in enumerate(canonical, 1):
                db.execute('INSERT INTO segments VALUES (?,?,?,?,?,?,?)',
                           (uuid.uuid4().hex, job_id, i, s['start'], s['end'], s['text'], s['text']))
            db.execute("UPDATE jobs SET state='completed',progress=1,processed=duration,finished=?,error=NULL,segmentation_timing=?,segmentation_note=? WHERE id=?",
                       (time.time(), timing, note, job_id))
            if self.analysis_registration:
                from .analysis_requests import register_source
                register_source(db, job_id, self.analysis_registration())
            if self.summary_registration:
                from .summary_service import register
                register(db, job_id, self.summary_registration())
            db.execute('DELETE FROM inference_checkpoints WHERE job_id=?', (job_id,))

    def finish_batch(self, batch_id):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            rows = db.execute('SELECT state FROM jobs WHERE batch_id=?', (batch_id,)).fetchall()
            failed = sum(r['state'] == 'failed' for r in rows)
            pending = any(r['state'] in ('queued', 'processing') for r in rows)
            paused = db.execute('SELECT state FROM batches WHERE id=?',(batch_id,)).fetchone()['state'] in ('stopped','stop_requested')
            state = ('stop_requested' if any(r['state'] == 'stop_requested' for r in rows) else
                     'stopped' if any(r['state'] == 'stopped' for r in rows) else
                     'stopped' if paused and self._derived_pending(db, batch_id) else
                     'interrupted' if pending else ('completed' if not failed else ('failed' if failed == len(rows) else 'partial')))
            db.execute("UPDATE batches SET state=? WHERE id=? AND state NOT IN ('resetting','reset_failed')", (state, batch_id))

    @staticmethod
    def _derived_pending(db, batch_id):
        """Optional derived tables do not change the subtitle-only Store contract."""
        tables = {r['name'] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        states = []
        for table in ('analysis_requests','analysis_runs','summary_runs'):
            if table in tables:
                states.extend(r['state'] for r in db.execute(f"""SELECT r.state FROM {table} r
                    JOIN jobs j ON j.id=r.job_id WHERE j.batch_id=? AND r.state IN ('pending','queued','running')""", (batch_id,)))
        return states

    def save(self, job_id, revision, changes, segments=None):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            ensure_job_visible(db, job_id)
            job = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if not job or job['state'] != 'completed':
                raise DomainError('완료된 자막만 수정할 수 있습니다.', 409)
            if db.execute("SELECT 1 FROM batches WHERE id=? AND state IN ('resetting','reset_failed')", (job['batch_id'],)).fetchone():
                raise DomainError('작업 초기화 중에는 저장할 수 없습니다.', 409)
            if revision != job['revision']:
                raise DomainError('다른 화면에서 저장되었습니다. 최신 결과를 다시 불러와주세요.', 409)
            rows = current_segments(db, job_id)
            normalized = normalize_changes(rows, changes)
            if segments is not None and changes:
                raise DomainError('구조 초안과 텍스트 변경 요청을 동시에 보낼 수 없습니다.')
            if segments is not None:
                snapshot = normalize_structure(db, job, segments)
            elif any('source_ids' in r for r in rows):
                snapshot = [{**r, 'saved_text': normalized.get(r['id'], r['saved_text'])} for r in rows]
            else:
                for sid, text in normalized.items():
                    db.execute('UPDATE segments SET saved_text=? WHERE id=? AND job_id=?', (text, sid, job_id))
                snapshot = [dict(r) for r in db.execute('SELECT * FROM segments WHERE job_id=? ORDER BY sequence', (job_id,))]
            new_revision = revision + 1
            db.execute('INSERT INTO revisions VALUES (?,?,?,?)',
                       (job_id, new_revision, time.time(), json.dumps(snapshot, ensure_ascii=False)))
            db.execute('UPDATE jobs SET revision=? WHERE id=?', (new_revision, job_id))
            response = self._result(db, job_id)
        return response

    def preview(self, job_id, revision, changes, segments=None):
        # A read-only snapshot with a transient draft overlay. No format strings
        # or drafts are persisted and downloads always use the saved snapshot.
        with self.connection() as db:
            db.execute('BEGIN')
            job = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if not job:
                raise DomainError('영상을 찾을 수 없습니다.', 404)
            if job['state'] != 'completed':
                raise DomainError('완료된 자막만 미리 볼 수 있습니다.', 409)
            if job['revision'] != revision:
                raise DomainError('다른 화면에서 저장되었습니다. 최신 결과를 다시 불러와주세요.', 409)
            rows = current_segments(db, job_id)
            if segments is not None:
                if changes:
                    raise DomainError('구조 초안과 텍스트 변경을 동시에 미리 볼 수 없습니다.')
                return normalize_structure(db, job, segments)
        normalized = normalize_changes(rows, changes)
        for row in rows:
            if row['id'] in normalized:
                row['saved_text'] = normalized[row['id']]
        return rows

    def create_render(self, job_id, revision):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            ensure_job_visible(db, job_id)
            job = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if not job or job['state'] != 'completed' or revision != job['revision']:
                raise DomainError('최신 저장본을 불러온 뒤 렌더링해주세요.', 409)
            if db.execute("SELECT 1 FROM batches WHERE id=? AND state IN ('resetting','reset_failed')",(job['batch_id'],)).fetchone():
                raise DomainError('작업 초기화 중에는 렌더링할 수 없습니다.',409)
            existing = db.execute("SELECT * FROM renders WHERE job_id=? AND revision=? AND state IN ('queued','rendering','completed') ORDER BY created DESC", (job_id, revision)).fetchall()
            for row in existing:
                if row['state'] in ('queued', 'rendering'):
                    return dict(row), None
                try:
                    output = Path(row['path']) if row['path'] else None
                    reusable = bool(output and output.is_file() and output.stat().st_size > 0)
                except OSError:
                    reusable = False
                if reusable:
                    return dict(row), None
                db.execute("UPDATE renders SET state='failed',error=? WHERE id=?",
                           ('완료된 MP4 파일을 찾을 수 없어 다시 생성해야 합니다.', row['id']))
            rid = uuid.uuid4().hex
            db.execute("INSERT INTO renders VALUES (?,?,?,'queued',NULL,NULL,?)", (rid, job_id, revision, time.time()))
            rows = current_segments(db, job_id)
            render = dict(db.execute('SELECT * FROM renders WHERE id=?', (rid,)).fetchone())
            return render, export_text(rows, 'srt')

    def render(self, render_id):
        with self.connection() as db:
            row = db.execute('SELECT * FROM renders WHERE id=?', (render_id,)).fetchone()
            if not row:
                raise DomainError('렌더링 작업을 찾을 수 없습니다.', 404)
            return dict(row)

    def update_render(self, render_id, state, path=None, error=None):
        with self.connection() as db:
            db.execute('UPDATE renders SET state=?,path=?,error=? WHERE id=?', (state, str(path) if path else None, error, render_id))
