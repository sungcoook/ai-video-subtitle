"""Saved-revision batch exports. ZIP bytes live on disk, never in a giant buffer."""
import hashlib
import json
import logging
import queue
import re
import shutil
import threading
import time
import uuid
import zipfile
from pathlib import Path

from .errors import DomainError
from .store import export_text
from .download_names import download_filename

FORMATS = ('txt', 'srt', 'vtt', 'smi', 'mp4', 'analysis')
TERMINAL = ('ready', 'failed', 'cancelled', 'downloaded', 'expired')
REASONS = {'waiting': '추론 시작 전', 'queued': '추론 대기 중',
           'processing': '추론 처리 중', 'failed': '추론 실패'}


def archive_names(jobs, fmt):
    """Flat, portable names; handle collisions after sanitization and case folding."""
    used, names = set(), []
    for job in jobs:
        number = 1
        name = download_filename(job,fmt,number)
        while name.casefold() in used:
            number += 1
            name = download_filename(job,fmt,number)
        used.add(name.casefold())
        names.append(name)
    return names


class BatchDownloads:
    def __init__(self, store, settings, worker):
        self.store, self.settings, self.worker = store, settings, worker
        self.root = settings.outputs / 'batch_downloads'
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.tasks = {}
        self.queue = queue.Queue()
        self.stopping = threading.Event()
        self._remove_orphans()
        self.thread = threading.Thread(target=self._run, name='batch-zip-worker', daemon=True)
        self.thread.start()

    def _remove_orphans(self):
        # Only our UUID directories bearing our marker; never render outputs.
        for folder in self.root.iterdir():
            if re.fullmatch(r'[a-f0-9]{32}', folder.name) and (folder / '.batch-export').is_file():
                self._delete_folder(folder)

    def _delete_folder(self, folder):
        folder = folder.resolve()
        if folder.parent != self.root.resolve() or not re.fullmatch(r'[a-f0-9]{32}', folder.name):
            raise ValueError('invalid owned export folder')
        if folder.exists():
            shutil.rmtree(folder)

    def _plan(self, db, batch_id, fmt, encoding):
        if fmt not in FORMATS or encoding not in ('utf-8', 'cp949') or (fmt != 'smi' and encoding != 'utf-8'):
            raise DomainError('파일 형식 또는 인코딩이 유효하지 않습니다.')
        batch=db.execute('SELECT state FROM batches WHERE id=?', (batch_id,)).fetchone()
        if not batch:
            raise DomainError('작업 묶음을 찾을 수 없습니다.', 404)
        if batch['state'] in ('resetting','reset_failed'):
            raise DomainError('작업 초기화 중에는 ZIP을 준비할 수 없습니다.',409)
        jobs = [dict(row) for row in db.execute('''SELECT j.id,j.name,j.relative_path,j.state,j.revision,j.duration,
            j.model,j.interval_seconds,j.segmentation_mode,b.created AS batch_created,
            (SELECT count(*) FROM segments s WHERE s.job_id=j.id) AS segment_count
            FROM jobs j JOIN batches b ON b.id=j.batch_id WHERE batch_id=? ORDER BY position''', (batch_id,))]
        available, excluded = [], []
        for job in jobs:
            from .segment_edits import current_segments
            job['segment_count'] = len(current_segments(db, job['id']))
            if job['state'] == 'completed' and job['segment_count']:
                if fmt == 'analysis':
                    from .analysis import current
                    from .analysis_topics import fingerprint
                    analysis = current(db, job['id'], identity=self.worker.analyses.model.identity,
                                       config_fingerprint=fingerprint(self.worker.analyses.model))
                    if not analysis['available']:
                        excluded.append({'id': job['id'], 'name': job['name'], 'relative_path': job['relative_path'],
                                         'reason': '요약·목차 갱신 필요' if analysis['status'] == 'stale' else '요약·목차 준비 안 됨'})
                        continue
                    job['analysis_id'] = analysis['result']['analysis_id']
                    job['analysis_revision'] = analysis['result']['analysis_revision']
                available.append(job)
            else:
                excluded.append({'id': job['id'], 'name': job['name'], 'relative_path': job['relative_path'],
                    'reason': REASONS.get(job['state'], '인식된 자막 결과 없음')})
        key = hashlib.sha256(json.dumps([batch_id, fmt, encoding, jobs],
                                       ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        names = archive_names(available, 'zip' if fmt == 'analysis' else fmt)
        files = [{'id': job['id'], 'name': job['name'], 'relative_path': job['relative_path'],
                  'revision': job['revision'], 'filename': name,
                  **({'analysis_id': job['analysis_id'], 'analysis_revision': job['analysis_revision']}
                     if fmt == 'analysis' else {})} for job, name in zip(available, names)]
        archive_job={**(available[0] if available else jobs[0] if jobs else {}), 'name':f'일괄결과-{fmt.upper()}.zip'}
        return {'batch_id': batch_id, 'format': fmt, 'encoding': encoding, 'plan_key': key,
                'archive_filename': download_filename(archive_job,'zip'),
                'total': len(jobs), 'available': len(files), 'excluded_count': len(excluded),
                'files': files, 'excluded': excluded}

    def plan(self, batch_id, fmt, encoding='utf-8'):
        with self.store.connection() as db:
            db.execute('BEGIN')
            return self._plan(db, batch_id, fmt, encoding)

    def start(self, batch_id, fmt, encoding, plan_key, allow_partial, ffmpeg_available):
        with self.lock:
            if self.stopping.is_set() or not self.thread.is_alive():
                raise DomainError('일괄 다운로드 처리기가 중지되었습니다. 관리자에게 확인해주세요.', 503)
            self.cleanup()
            if any(task['state'] not in TERMINAL for task in self.tasks.values()):
                raise DomainError('일괄 다운로드를 준비 중입니다. 완료하거나 취소한 뒤 다시 요청해주세요.', 409)
            plan = self.plan(batch_id, fmt, encoding)
            if plan['plan_key'] != plan_key:
                raise DomainError('작업 상태나 저장본이 변경되었습니다. 다운로드 대상을 다시 확인해주세요.', 409)
            if not plan['available']:
                raise DomainError('완료된 자막 결과가 없습니다.', 409)
            if plan['excluded_count'] and not allow_partial:
                raise DomainError('완료되지 않은 영상의 제외 사유를 확인해주세요.', 409)
            if fmt == 'mp4' and not ffmpeg_available:
                raise DomainError('FFmpeg가 준비되지 않아 MP4를 생성할 수 없습니다.', 503)
            rid = uuid.uuid4().hex
            task = {**plan, 'id': rid, 'state': 'queued', 'completed': 0,
                    'render_completed': 0, 'render_total': plan['available'] if fmt == 'mp4' else 0,
                    'reused': 0, 'current_name': '', 'error': None, 'failed_video': None,
                    'bytes': 0, 'created': time.time(), 'expires': None,
                    'filename': plan['archive_filename'],
                    '_cancel': threading.Event(), '_leases': 0, '_folder': self.root / rid}
            self.tasks[rid] = task
            self.queue.put(rid)
            return self.status(rid)

    def _task(self, rid):
        if rid not in self.tasks:
            raise DomainError('일괄 다운로드 작업이 없습니다. 서버가 재시작됐다면 다시 요청해주세요.', 404)
        return self.tasks[rid]

    def _update(self, task, **fields):
        with self.lock:
            task.update(fields)

    def status(self, rid):
        with self.lock:
            self.cleanup()
            task = self._task(rid)
            return {**{k: v for k, v in task.items() if not k.startswith('_')},
                    'downloading': bool(task['_leases'])}

    def cancel(self, rid):
        with self.lock:
            task = self._task(rid)
            task['_cancel'].set()
            if task['state'] in ('queued', 'ready'):
                task['state'] = 'cancelled'
                if not task['_leases']:
                    self._cleanup_task(task)
            return self.status(rid)

    def _check(self, task, additional=0):
        if self.stopping.is_set() or task['_cancel'].is_set():
            raise InterruptedError()
        if additional > self.settings.batch_max_bytes:
            raise DomainError('일괄 다운로드 용량 제한을 초과했습니다. 영상을 더 작은 작업으로 나눠주세요.')
        if shutil.disk_usage(self.root).free < self.settings.batch_reserve_bytes + additional:
            raise DomainError('ZIP/MP4 생성에 필요한 디스크 여유 공간이 부족합니다.')

    def _snapshot(self, task):
        folder = task['_folder']
        folder.mkdir(exist_ok=False)
        (folder / '.batch-export').touch()
        with self.store.connection() as db:
            db.execute('BEGIN')
            plan = self._plan(db, task['batch_id'], task['format'], task['encoding'])
            if plan['plan_key'] != task['plan_key']:
                raise DomainError('대상 확인 후 저장본이 변경되었습니다. 다시 요청해주세요.', 409)
            total = 0
            for file in task['files']:
                self._update(task, current_name=file['name'])
                self._check(task)
                from .segment_edits import current_segments
                if task['format'] == 'analysis':
                    from .analysis import current
                    result = current(db, file['id'], required=True, identity=self.worker.analyses.model.identity)['result']
                    if result['analysis_id'] != file['analysis_id']:
                        raise DomainError('요약 저장본이 변경되었습니다. 다운로드 대상을 다시 확인해주세요.', 409)
                    from .analysis_compat import saved_km101
                    compat=saved_km101(db,result) if result.get('schema_version')==2 else None
                    content = json.dumps(dict(result=result,compat=compat), ensure_ascii=False).encode('utf-8')
                else:
                    rows = current_segments(db, file['id'])
                    content = export_text(rows, 'srt' if task['format'] == 'mp4' else task['format'], task['encoding'])
                total += len(content)
                self._check(task, total)
                (folder / (file['id'] + '.caption')).write_bytes(content)
        self._update(task, current_name='')

    def _render(self, task, file):
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            # The captions were frozen earlier. Do not read a newer saved_text.
            old = db.execute('''SELECT * FROM renders WHERE job_id=? AND revision=?
                AND state IN ('queued','rendering','completed') ORDER BY created DESC''',
                (file['id'], file['revision'])).fetchall()
            existing = next((dict(r) for r in old if r['state'] != 'completed' or
                             (r['path'] and Path(r['path']).is_file() and Path(r['path']).stat().st_size)), None)
            if existing:
                rid, owned = existing['id'], False
            else:
                rid, owned = uuid.uuid4().hex, True
                db.execute("INSERT INTO renders VALUES (?,?,?,'queued',NULL,NULL,?)",
                           (rid, file['id'], file['revision'], time.time()))
        if owned:
            content = (task['_folder'] / (file['id'] + '.caption')).read_bytes()
            self.worker.submit_render(rid, content, task['_cancel'],
                                      self.settings.batch_max_bytes, self.settings.batch_reserve_bytes)
        else:
            self._update(task, reused=task['reused'] + 1)
        while True:
            self._check(task)
            self.worker.ensure_available()
            render = self.store.render(rid)
            if render['state'] == 'failed':
                raise DomainError(render['error'] or 'MP4 생성에 실패했습니다.')
            if render['state'] == 'completed':
                path = Path(render['path']) if render['path'] else None
                if not path or not path.is_file() or not path.stat().st_size:
                    raise DomainError('완료된 MP4 파일을 찾을 수 없습니다.')
                self._update(task, render_completed=task['render_completed'] + 1)
                return path
            if task['_cancel'].wait(.25):
                raise InterruptedError()

    def _build(self, task):
        self._update(task, state='preparing')
        self._snapshot(task)
        paths = []
        if task['format'] == 'mp4':
            self._update(task, state='rendering')
            rendered_bytes = 0
            for file in task['files']:
                self._update(task, current_name=file['name'])
                path = self._render(task, file)
                rendered_bytes += path.stat().st_size
                # Stop before rendering the remaining videos when the combined
                # archive is already too large or lacks space for its copy.
                self._check(task, rendered_bytes + len(task['files']) * 1024 + rendered_bytes // 100)
                paths.append(path)
        else:
            paths = [task['_folder'] / (file['id'] + '.caption') for file in task['files']]
        sizes = sum(path.stat().st_size for path in paths)
        # Leave room for ZIP headers and a possible slight deflate expansion.
        self._check(task, sizes + len(paths) * 1024 + sizes // 100)
        self._update(task, state='zipping')
        partial = task['_folder'] / 'partial.zip'
        compression = zipfile.ZIP_STORED if task['format'] == 'mp4' else zipfile.ZIP_DEFLATED
        with zipfile.ZipFile(partial, 'x', compression=compression, allowZip64=True) as archive:
            manifest = {'schema_version': 1, 'videos': [], 'excluded': task['excluded']}
            for index, (file, path) in enumerate(zip(task['files'], paths), 1):
                self._update(task, current_name=file['name'])
                if task['format'] == 'analysis':
                    from .analysis_exports import export_files, safe_stem, file_manifest
                    saved = json.loads(path.read_text(encoding='utf-8'))
                    result = saved['result']
                    prefix = f'{index:03}_' + safe_stem(result['media']['filename'])
                    contents = {prefix + '/' + n: data for n, data in export_files(result,saved['compat']).items()}
                    self._check(task, sum(len(data) for data in contents.values()))
                    for name, data in contents.items():
                        self._check(task)
                        archive.writestr(name, data)
                    manifest['videos'].append(file_manifest(result, contents))
                else:
                    with path.open('rb') as source, archive.open(file['filename'], 'w', force_zip64=True) as target:
                        while chunk := source.read(1024 * 1024):
                            self._check(task)
                            target.write(chunk)
                            size = partial.stat().st_size
                            if size > self.settings.batch_max_bytes:
                                raise DomainError('ZIP 파일 용량 제한을 초과했습니다.')
                            self._update(task, bytes=size)
                self._update(task, completed=task['completed'] + 1)
            if task['format'] == 'analysis':
                archive.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2).encode('utf-8'))
        self._check(task)
        if partial.stat().st_size > self.settings.batch_max_bytes:
            raise DomainError('ZIP 파일 용량 제한을 초과했습니다.')
        partial.replace(task['_folder'] / 'download.zip')
        for file in task['files']:
            (task['_folder'] / (file['id'] + '.caption')).unlink()
        self._update(task, state='ready', current_name='', bytes=(task['_folder'] / 'download.zip').stat().st_size,
                     expires=time.time() + self.settings.batch_ttl_seconds)

    def _cleanup_task(self, task):
        try:
            self._delete_folder(task['_folder'])
            task.pop('cleanup_error', None)
        except Exception as exc:
            task['cleanup_error'] = True
            logging.error('Batch cleanup failed (%s)', type(exc).__name__)

    def _run(self):
        while not self.stopping.is_set():
            try:
                rid = self.queue.get(timeout=10)
            except queue.Empty:
                self.cleanup()
                continue
            if rid is None:
                return
            task = self.tasks[rid]
            try:
                self._check(task)
                self._build(task)
            except InterruptedError:
                with self.lock:
                    task.update(state='cancelled', current_name='')
            except Exception as exc:
                logging.error('Batch download failed (%s)', type(exc).__name__)
                message = str(exc) if isinstance(exc, DomainError) else '일괄 다운로드에 실패했습니다. 디스크 공간·권한·파일 상태를 확인해주세요.'
                with self.lock:
                    task.update(state='failed', error=message, failed_video=task['current_name'])
            finally:
                with self.lock:
                    if task['state'] != 'ready' and not task['_leases']:
                        self._cleanup_task(task)
                self.queue.task_done()

    def acquire(self, rid):
        with self.lock:
            self.cleanup()
            task = self._task(rid)
            if task['state'] != 'ready':
                raise DomainError('다운로드 가능한 ZIP이 없습니다. 상태를 확인하고 다시 요청해주세요.', 409)
            path = task['_folder'] / 'download.zip'
            if not path.is_file():
                raise DomainError('ZIP 파일을 찾을 수 없습니다. 다시 요청해주세요.', 404)
            if task['_leases']:
                raise DomainError('이 ZIP을 이미 다운로드 중입니다.', 409)
            task['_leases'] = 1
            return task, path

    def release(self, task, complete):
        with self.lock:
            if not task['_leases']:
                return
            task['_leases'] = 0
            task['state'] = 'downloaded' if complete and not task['_cancel'].is_set() else 'cancelled'
            self._cleanup_task(task)

    def cleanup(self):
        with self.lock:
            for task in self.tasks.values():
                if task['state'] == 'ready' and task['expires'] < time.time() and not task['_leases']:
                    task['state'] = 'expired'
                    self._cleanup_task(task)

    def close(self):
        self.stopping.set()
        with self.lock:
            for task in self.tasks.values():
                task['_cancel'].set()
        self.queue.put(None)
        self.thread.join()
        with self.lock:
            for task in self.tasks.values():
                if not task['_leases']:
                    self._cleanup_task(task)
