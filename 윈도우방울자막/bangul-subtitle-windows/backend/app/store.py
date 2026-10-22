import json
import html
import math
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from .config import MODEL_REPOS, LEGACY_MODEL_REPOS, KNOWN_MODEL_REPOS
from .segmentation import segment_subtitles, validate_mode
from .segment_edits import current_segments, normalize_structure


class DomainError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class JobStopped(Exception):
    """Internal cooperative cancellation, never a completed partial result."""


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


def timestamp(seconds):
    ms = round(max(0, seconds) * 1000)
    h, rest = divmod(ms, 3600000)
    m, rest = divmod(rest, 60000)
    s, ms = divmod(rest, 1000)
    return f'{h:02}:{m:02}:{s:02},{ms:03}'


def timed_cues(segments):
    """Shared millisecond bounds for VTT/SMI and their exact preview labels."""
    previous_start, result = -1, []
    for i, segment in enumerate(segments, 1):
        start, end = segment['start'], segment['end']
        if not (math.isfinite(start) and math.isfinite(end) and 0 <= start <= end):
            raise DomainError('유효하지 않은 자막 시각으로 파일을 생성할 수 없습니다.')
        start_ms = round(start * 1000)
        if start_ms < previous_start:
            raise DomainError('자막 시각 순서가 올바르지 않습니다.')
        previous_start = start_ms
        end_ms = max(start_ms + 1, round(end * 1000))
        text = segment['saved_text'].replace('\r\n', '\n').replace('\r', '\n')
        if '\x00' in text:
            raise DomainError('자막에 사용할 수 없는 문자가 있습니다.')
        result.append((i, start_ms, end_ms, text))
    return result


def sami_events(segments):
    """Sweep active cues so gaps/end clear and adjacent/overlapping cues survive."""
    points, texts = {0: {'start': [], 'end': []}}, {}
    for i, start, end, text in timed_cues(segments):
        texts[i] = html.escape(text, quote=False).replace('\n', '<br>')
        points.setdefault(start, {'start': [], 'end': []})['start'].append(i)
        points.setdefault(end, {'start': [], 'end': []})['end'].append(i)
    active, events = set(), []
    for moment, point in sorted(points.items()):
        active.difference_update(point['end'])
        active.update(point['start'])
        payload = '<br>'.join(texts[i] for i in sorted(active)) if active else '&nbsp;'
        events.append((moment, payload))
    return events


def export_text(segments, fmt, encoding='utf-8'):
    if encoding not in ('utf-8', 'cp949') or (fmt != 'smi' and encoding != 'utf-8'):
        raise DomainError('CP949 인코딩은 SMI에서만 선택할 수 있습니다.')
    if fmt == 'txt':
        return ('\n'.join(s['saved_text'] for s in segments) + ('\n' if segments else '')).encode('utf-8-sig')
    if fmt == 'vtt':
        cues = []
        for i, start_ms, end_ms, text in timed_cues(segments):
            # Captions are plain text, not user-authored VTT markup. Escape cue
            # tags/entities and keep blank text lines from terminating a cue.
            payload = '\n'.join(html.escape(line, quote=False) if line.strip() else '\u00a0'
                                for line in text.split('\n'))
            begin = timestamp(start_ms / 1000).replace(',', '.')
            finish = timestamp(end_ms / 1000).replace(',', '.')
            cues.append(f'{i}\n{begin} --> {finish}\n{payload}\n\n')
        return ('WEBVTT\n\n' + ''.join(cues)).encode('utf-8')
    if fmt == 'smi':
        charset = 'UTF-8' if encoding == 'utf-8' else 'CP949'
        header = ('<SAMI>\n<HEAD>\n<TITLE>한국어 자막</TITLE>\n'
                  f'<META HTTP-EQUIV="Content-Type" CONTENT="text/sami; charset={charset}">\n'
                  '<STYLE TYPE="text/css">\n<!--\n'
                  'P { font-family: Malgun Gothic, sans-serif; font-size: 20pt; color: white; text-align: center; }\n'
                  '.KRCC { Name: Korean; lang: ko-KR; SAMIType: CC; }\n'
                  '-->\n</STYLE>\n</HEAD>\n<BODY>\n')
        body = ''.join(f'<SYNC Start="{moment}"><P Class="KRCC">{payload}</P></SYNC>\n'
                       for moment, payload in sami_events(segments))
        try:
            return (header + body + '</BODY>\n</SAMI>\n').encode(encoding, errors='strict')
        except UnicodeEncodeError:
            raise DomainError('CP949로 표현할 수 없는 문자가 있습니다. UTF-8 인코딩을 선택해주세요.') from None
    if fmt != 'srt':
        raise DomainError('지원하지 않는 형식입니다.')
    return ''.join(f"{i}\n{timestamp(s['start'])} --> {timestamp(s['end'])}\n{s['saved_text']}\n\n"
                   for i, s in enumerate(segments, 1)).encode('utf-8')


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


def preview_labels(segments, fmt):
    if fmt not in ('txt', 'srt', 'vtt', 'smi'):
        raise DomainError('지원하지 않는 형식입니다.')
    labels = []
    bounds = timed_cues(segments) if fmt in ('vtt', 'smi') else None
    for index, row in enumerate(segments):
        if fmt == 'txt':
            label = ''
        elif fmt == 'srt':
            label = f"{timestamp(row['start'])} --> {timestamp(row['end'])}"
        elif fmt == 'vtt':
            _, start, end, _ = bounds[index]
            label = f"{timestamp(start / 1000).replace(',', '.')} --> {timestamp(end / 1000).replace(',', '.')}"
        else:
            _, start, end, _ = bounds[index]
            label = f'SYNC Start="{start}" → SYNC Start="{end}" · 종료/다음 구간 전환'
        labels.append({'id': row['id'], 'label': label})
    return labels


class Store:
    def __init__(self, path):
        self.analysis_registration = None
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
            for table, additions in {'batches': {'interval_seconds': 'REAL', 'segmentation_mode': "TEXT NOT NULL DEFAULT 'auto'"},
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
            return [self._with_model_metadata(dict(r)) for r in db.execute('SELECT * FROM batches ORDER BY created DESC')]

    def batch(self, batch_id):
        with self.connection() as db:
            db.execute('BEGIN')
            batch = db.execute('SELECT * FROM batches WHERE id=?', (batch_id,)).fetchone()
            if not batch:
                raise DomainError('작업 묶음을 찾을 수 없습니다.', 404)
            result = self._with_model_metadata(dict(batch))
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
            result['stop_notice'] = ('중지 요청을 기록했습니다. 현재 네이티브 처리의 안전한 지점과 자원 정리가 끝날 때까지 기다려주세요.'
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
        elif stored in LEGACY_MODEL_REPOS:
            alias, repo = stored, LEGACY_MODEL_REPOS[stored]
        else:
            alias = next((name for name in KNOWN_MODEL_REPOS if stored in KNOWN_MODEL_REPOS[name]), None)
            if not alias:
                raise DomainError('알 수 없는 모델 이력입니다. 다른 모델로 대체하지 않습니다.', 409)
            repo = stored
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
        if row['segmentation_mode'] == 'adaptive':
            audit = self.path.parent.parent / 'outputs/segmentation_metadata' / (job_id+'.json')
            try:
                from .adaptive_segmentation import source_digest
                details = json.loads(audit.read_text(encoding='utf-8'))
                if (details.get('version') != 1 or details.get('source_digest') != source_digest(recognition)
                        or (row['segmentation_timing']=='adaptive-original' and details.get('applied'))):
                    raise ValueError('Segmentation audit mismatch')
                result['segmentation_report'] = details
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
            if pending or stopped:
                state = 'stop_requested' if pending else 'stopped'
            else:
                states = [r['state'] for r in db.execute('SELECT state FROM jobs WHERE batch_id=?', (batch_id,))]
                failed = states.count('failed')
                state = 'completed' if not failed else 'failed' if failed == len(states) else 'partial'
            db.execute("UPDATE batches SET state=? WHERE id=? AND state NOT IN ('resetting','reset_failed')", (state, batch_id))
            return True

    def restart(self, batch_id, discard_checkpoints=()):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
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
            if not jobs:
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
        def validate(rows):
            previous = 0.0
            for row in rows:
                start, end = row.get('start'), row.get('end')
                if (isinstance(start, bool) or isinstance(end, bool)
                        or not isinstance(start, (int, float)) or not isinstance(end, (int, float))
                        or not math.isfinite(start) or not math.isfinite(end)
                        or start < 0 or start >= end or start < previous - .001
                        or (job['duration'] and end > job['duration'] + .001)
                        or not isinstance(row.get('text'), str) or not row['text'].strip()):
                    raise DomainError('생성 자막의 텍스트·시간 정합성이 올바르지 않아 저장하지 않았습니다.')
                previous = end
        validate(segments)
        if job['state'] in ('stop_requested', 'stopped'):
            raise JobStopped()
        mode = 'time' if job['interval_seconds'] is not None else job.get('segmentation_mode', 'auto')
        audit = {}
        try:
            canonical, timing, note = segment_subtitles(segments, job['interval_seconds'], mode,
                                                       duration=job['duration'] or None, report=audit)
        except ValueError:
            raise DomainError('Whisper 원본의 시간·영상 길이 정합성을 확인할 수 없어 새 결과를 저장하지 않았습니다. 원본 파일은 보존됩니다.') from None
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            state = db.execute('SELECT state FROM jobs WHERE id=?', (job_id,)).fetchone()
            validate(canonical)
            if state and state['state'] in ('stop_requested', 'stopped'):
                raise JobStopped()
            if db.execute('SELECT 1 FROM segments WHERE job_id=?', (job_id,)).fetchone():
                raise DomainError('기존 원본 자막을 덮어쓸 수 없습니다.', 409)
            if mode == 'adaptive':
                target = self.path.parent.parent / 'outputs/segmentation_metadata' / (job_id+'.json')
                partial = target.with_suffix('.'+uuid.uuid4().hex+'.tmp')
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    # Never overwrite prior diagnostic artifacts.
                    if target.exists():
                        raise OSError('Existing segmentation audit')
                    partial.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding='utf-8')
                    partial.rename(target)
                except OSError:
                    # A transformation without its audit is not accepted.
                    canonical, timing = segments, 'adaptive-original'
                    note = '분할 판단 내역을 보존하지 못해 Whisper 원구간을 유지했습니다. 시청 가독성 개선 검증 전.'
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
            db.execute('DELETE FROM inference_checkpoints WHERE job_id=?', (job_id,))

    def finish_batch(self, batch_id):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            rows = db.execute('SELECT state FROM jobs WHERE batch_id=?', (batch_id,)).fetchall()
            failed = sum(r['state'] == 'failed' for r in rows)
            pending = any(r['state'] in ('queued', 'processing') for r in rows)
            state = ('stop_requested' if any(r['state'] == 'stop_requested' for r in rows) else
                     'stopped' if any(r['state'] == 'stopped' for r in rows) else
                     'interrupted' if pending else ('completed' if not failed else ('failed' if failed == len(rows) else 'partial')))
            db.execute("UPDATE batches SET state=? WHERE id=? AND state NOT IN ('resetting','reset_failed')", (state, batch_id))

    def save(self, job_id, revision, changes, segments=None):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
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
