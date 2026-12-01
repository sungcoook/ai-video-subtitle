"""
batch_download.py - 묶음의 저장본 자막·MP4·목차를 ZIP 하나로 만들어 내려주는 백그라운드 관리자.

전체 흐름에서의 위치(batch_download_routes 가 HTTP 를 맡는다):
  1. 계획  GET  → plan()      : 포함·제외 영상과 plan_key 를 화면 확인 창에 보여 준다.
  2. 확인  POST → start()     : 화면이 보낸 plan_key 가 지금 계획과 같을 때만 작업(task)을 큐에 넣는다.
  3. 생성  스레드 → _build()   : 자막 고정(_snapshot) → (MP4면 렌더) → partial.zip → download.zip
                               진행 상태는 status() 로 화면 진행률에 나타난다.
  4. 전송  GET  → acquire()    : 임대(lease)를 잡고 download.zip 을 스트리밍한다. 끝나면 release().
  5. 정리  cleanup()/TTL       : 내려받았거나 취소·실패했거나 TTL(settings.batch_ttl_seconds)이
                               지난 작업 폴더를 지운다.

작업 상태: queued → preparing → (rendering) → zipping → ready → downloaded / expired
           어느 단계에서든 → failed / cancelled
파일 위치: outputs/batch_downloads/<32자리 UUID>/  (.batch-export 표시 파일, <작업 ID>.caption, partial.zip,
           download.zip). ZIP 바이트는 메모리에 모으지 않고 디스크에 쓴다.

원칙:
  - 계획 이후 저장본이 바뀌면 plan_key 가 달라져 409 로 멈춘다(사용자가 확인한 대상만 내려준다).
  - 단계마다 _check() 로 취소·종료·용량 제한·디스크 여유를 본다.
  - 임대 중인 작업은 지우지 않는다. 작업 초기화(reset_jobs)·기록 삭제(history)도 공개 메서드
    busy_batch_ids()·batch_tasks()·forget_batch() 로 상태를 확인한다.

의존: store(DB), subtitle_exports.export_text, batch_export_plan.build_plan, download_names, worker(MP4 렌더·목차 모델),
      analysis_status·analysis_exports(목차 ZIP, 지연 import)
"""
import json
import logging
import queue
import shutil
import threading
import time
import uuid
import zipfile
from pathlib import Path

from .diagnostics import describe
from .batch_export_plan import build_plan
from .download_names import download_filename
from .errors import DomainError
from .file_safety import MIB, UUID_HEX_NAME
from .history import ensure_batch_visible
from .media_probe import AUDIO_RENDER_MESSAGE, is_audio_only
from .subtitle_import import SUBTITLE_RENDER_MESSAGE, is_subtitle_source
from .states import RESETTING_BATCH_STATES, REUSABLE_RENDER_STATES
from .subtitle_exports import EXPORT_FORMATS, export_text

FORMATS = (*EXPORT_FORMATS, 'mp4', 'analysis')
TERMINAL = ('ready', 'failed', 'cancelled', 'downloaded', 'expired')   # 생성 스레드가 더 손대지 않는 상태
REASONS = {'waiting': '추론 시작 전', 'queued': '추론 대기 중',
           'processing': '추론 처리 중', 'failed': '추론 실패'}

OWNED_MARKER = '.batch-export'                     # 이 관리자가 만든 폴더라는 표시 파일
# ZIP 크기 추정 여유. 항목마다 헤더 몫 1KiB, 압축이 오히려 늘어날 경우 대비 1%.
# 경험적으로 정한 값(검증: tests/test_file_contracts.py).
ZIP_ENTRY_OVERHEAD_BYTES = 1024
ZIP_EXPANSION_DIVISOR = 100
RENDER_POLL_SECONDS = .25    # MP4 렌더 완료를 확인하는 간격
IDLE_CLEANUP_SECONDS = 10    # 큐가 비어 있을 때 TTL 정리를 도는 간격


def archive_names(jobs, fmt):
    """ZIP 안에서 쓸 평평한(폴더 없는) 이름 목록. 대소문자만 다른 이름도 충돌로 보고 번호를 붙인다."""
    used, names = set(), []
    for job in jobs:
        number = 1
        name = download_filename(job, fmt, number)
        while name.casefold() in used:
            number += 1
            name = download_filename(job, fmt, number)
        used.add(name.casefold())
        names.append(name)
    return names


def _estimated_archive_bytes(content_bytes, count):
    """내용 content_bytes 바이트, 항목 count 개를 담을 ZIP 의 예상 최대 크기."""
    return content_bytes + count * ZIP_ENTRY_OVERHEAD_BYTES + content_bytes // ZIP_EXPANSION_DIVISOR


class BatchDownloads:
    """일괄 ZIP 작업 표(self.tasks)와 생성 스레드 하나를 가진 관리자.

    호출: main.create_app 이 서비스 조립 때 한 번 만든다(app.state.batch_downloads).
    작업(task) dict: 계획 필드 + id·state·진행 카운터·error·bytes·expires 와 내부 필드
                     _cancel(Event), _leases(0 또는 1, 전송 중), _folder(작업 폴더 Path).
                     '_' 로 시작하는 필드는 status() 응답에서 빠진다.
    주의: self.lock(RLock) 안에서만 tasks 를 읽고 바꾼다. ZIP 생성은 batch-zip-worker 스레드 하나가 한다.
    """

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

    # -----------------------------------------------------------------------
    # 다른 서비스가 쓰는 조회·정리(작업 초기화, 기록 삭제)
    # -----------------------------------------------------------------------

    def busy_batch_ids(self):
        """ZIP 을 준비 중이거나 전송 중인 묶음 ID 집합. history.runtime_busy 가 쓸 수 있다."""
        with self.lock:
            return {task['batch_id'] for task in self.tasks.values() if _busy(task)}

    def batch_tasks(self, batch_id):
        """묶음 하나의 작업 목록 [(작업 ID, 작업 폴더, 진행·전송 중 여부)]. reset_jobs.manifest 가 쓴다."""
        with self.lock:
            return [(task_id, task.get('_folder'), _busy(task))
                    for task_id, task in self.tasks.items() if task['batch_id'] == batch_id]

    def forget_batch(self, batch_id):
        """초기화가 끝난 묶음의 작업 기록을 표에서 지운다(폴더는 초기화가 이미 격리·삭제했다)."""
        with self.lock:
            for task_id in [key for key, task in self.tasks.items() if task['batch_id'] == batch_id]:
                del self.tasks[task_id]

    # -----------------------------------------------------------------------
    # 계획과 시작 (HTTP 요청 스레드)
    # -----------------------------------------------------------------------

    def plan(self, batch_id, fmt, encoding='utf-8'):
        """화면 확인 창에 보여 줄 계획. 한 읽기 트랜잭션 안에서 만든다."""
        with self.store.connection() as db:
            db.execute('BEGIN')
            return self._plan(db, batch_id, fmt, encoding)

    def _plan(self, db, batch_id, fmt, encoding):
        """DB 에서 묶음의 작업을 골라 포함·제외로 나누고 build_plan 으로 계획을 만든다.

        주의: tests/test_file_contracts.py 가 BatchDownloads.__new__ 로 store 만 넣고 부른다.
              그래서 목차(analysis)가 아닌 형식에서는 self.settings·self.worker·self.root 를 쓰지 않는다.
        """
        if fmt not in FORMATS or encoding not in ('utf-8', 'cp949') or (fmt != 'smi' and encoding != 'utf-8'):
            raise DomainError('파일 형식 또는 인코딩이 유효하지 않습니다.')
        ensure_batch_visible(db, batch_id)
        batch = db.execute('SELECT state FROM batches WHERE id=?', (batch_id,)).fetchone()
        if batch['state'] in RESETTING_BATCH_STATES:
            raise DomainError('작업 초기화 중에는 ZIP을 준비할 수 없습니다.', 409)
        jobs = [dict(row) for row in db.execute('''SELECT j.id,j.name,j.relative_path,j.state,j.revision,j.duration,
            j.model,j.interval_seconds,j.segmentation_mode,b.created AS batch_created
            FROM jobs j JOIN batches b ON b.id=j.batch_id WHERE batch_id=? ORDER BY position''', (batch_id,))]
        available, excluded = [], []
        for job in jobs:
            from .segment_edits import current_segments
            # 저장본 기준 자막 수(병합·분할 수정이 반영된 수).
            job['segment_count'] = len(current_segments(db, job['id']))
            if job['state'] != 'completed' or not job['segment_count']:
                excluded.append(_excluded(job, REASONS.get(job['state'], '인식된 자막 결과 없음')))
                continue
            if fmt == 'mp4' and is_audio_only(job['name']):
                excluded.append(_excluded(job, AUDIO_RENDER_MESSAGE))
                continue
            if fmt == 'mp4' and is_subtitle_source(job['name']):
                excluded.append(_excluded(job, SUBTITLE_RENDER_MESSAGE))
                continue
            if fmt == 'analysis':
                reason = self._attach_analysis(db, job)
                if reason:
                    excluded.append(_excluded(job, reason))
                    continue
            available.append(job)
        return build_plan(batch_id, fmt, encoding, jobs, available, excluded,
                          archive_namer=archive_names, filename=download_filename)

    def _attach_analysis(self, db, job):
        """목차 결과가 최신이면 job 에 analysis_id·analysis_revision 을 붙이고 None, 아니면 제외 사유."""
        from .analysis_status import current
        from .analysis_topics import fingerprint
        model = self.worker.analyses.model
        analysis = current(db, job['id'], identity=model.identity, config_fingerprint=fingerprint(model))
        if not analysis['available']:
            return '목차 갱신 필요' if analysis['status'] == 'stale' else '목차 준비 안 됨'
        job['analysis_id'] = analysis['result']['analysis_id']
        job['analysis_revision'] = analysis['result']['analysis_revision']
        return None

    def start(self, batch_id, fmt, encoding, plan_key, allow_partial, ffmpeg_available):
        """사용자가 확인한 계획(plan_key)으로 ZIP 작업을 큐에 넣고 첫 상태를 돌려준다.

        실패: 처리기 중지(503), 다른 작업 진행 중(409), 계획 변경(409), 대상 없음(409),
              제외 영상이 있는데 부분 다운로드 미허용(409), MP4인데 FFmpeg 없음(503).
        주의: 동시에 작업 하나만 진행한다(전역 디스크·CPU 사용을 제한).
        """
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
            task_id = uuid.uuid4().hex
            task = {**plan, 'id': task_id, 'state': 'queued', 'completed': 0,
                    'render_completed': 0, 'render_total': plan['available'] if fmt == 'mp4' else 0,
                    'reused': 0, 'current_name': '', 'error': None, 'failed_video': None,
                    'bytes': 0, 'created': time.time(), 'expires': None,
                    'filename': plan['archive_filename'],
                    '_cancel': threading.Event(), '_leases': 0, '_folder': self.root / task_id}
            self.tasks[task_id] = task
            self.queue.put(task_id)
            return self.status(task_id)

    # -----------------------------------------------------------------------
    # 상태 조회와 취소
    # -----------------------------------------------------------------------

    def _task(self, task_id):
        if task_id not in self.tasks:
            raise DomainError('일괄 다운로드 작업이 없습니다. 서버가 재시작됐다면 다시 요청해주세요.', 404)
        return self.tasks[task_id]

    def _update(self, task, **fields):
        with self.lock:
            task.update(fields)

    def status(self, task_id):
        """화면 진행률용 작업 상태. 내부 필드('_')는 빼고 downloading(전송 중 여부)을 더한다."""
        with self.lock:
            self.cleanup()
            task = self._task(task_id)
            return {**{key: value for key, value in task.items() if not key.startswith('_')},
                    'downloading': bool(task['_leases'])}

    def cancel(self, task_id):
        """취소 신호를 보낸다. 대기 중이거나 준비 완료(전송 전)면 바로 cancelled 로 바꾸고 정리한다."""
        with self.lock:
            task = self._task(task_id)
            task['_cancel'].set()
            if task['state'] in ('queued', 'ready'):
                task['state'] = 'cancelled'
                if not task['_leases']:
                    self._cleanup_task(task)
            return self.status(task_id)

    # -----------------------------------------------------------------------
    # ZIP 생성 (batch-zip-worker 스레드)
    # -----------------------------------------------------------------------

    def _check(self, task, additional=0):
        """계속해도 되는지 확인한다. 취소·종료면 InterruptedError, 용량·공간 부족이면 DomainError.

        additional: 곧 디스크에 둘 예상 바이트(ZIP 크기 추정값 등)
        """
        if self.stopping.is_set() or task['_cancel'].is_set():
            raise InterruptedError()
        if additional > self.settings.batch_max_bytes:
            raise DomainError('일괄 다운로드 용량 제한을 초과했습니다. 영상을 더 작은 작업으로 나눠주세요.')
        if shutil.disk_usage(self.root).free < self.settings.batch_reserve_bytes + additional:
            raise DomainError('ZIP/MP4 생성에 필요한 디스크 여유 공간이 부족합니다.')

    def _snapshot(self, task):
        """한 읽기 트랜잭션 안에서 계획을 재확인하고 영상마다 내용을 <작업 ID>.caption 파일로 고정한다.

        왜: ZIP 을 만드는 동안 사용자가 자막을 저장해도, 확인한 시점의 저장본만 담기 위해서다.
        출력: 자막 형식이면 export_text 바이트, MP4면 SRT 바이트, 목차면 {result, compat} JSON.
        """
        folder = task['_folder']
        folder.mkdir(exist_ok=False)
        (folder / OWNED_MARKER).touch()
        with self.store.connection() as db:
            db.execute('BEGIN')
            plan = self._plan(db, task['batch_id'], task['format'], task['encoding'])
            if plan['plan_key'] != task['plan_key']:
                raise DomainError('대상 확인 후 저장본이 변경되었습니다. 다시 요청해주세요.', 409)
            total = 0
            for file in task['files']:
                self._update(task, current_name=file['name'])
                self._check(task)
                if task['format'] == 'analysis':
                    content = self._analysis_snapshot(db, file)
                else:
                    from .segment_edits import current_segments
                    rows = current_segments(db, file['id'])
                    caption_format = 'srt' if task['format'] == 'mp4' else task['format']
                    content = export_text(rows, caption_format, task['encoding'])
                total += len(content)
                self._check(task, total)
                (folder / (file['id'] + '.caption')).write_bytes(content)
        self._update(task, current_name='')

    def _analysis_snapshot(self, db, file):
        """목차 결과와 KM101 호환 데이터를 JSON 바이트로. 계획 뒤 목차가 바뀌었으면 409."""
        from .analysis_status import current
        from .analysis_compat import saved_km101
        identity = self.worker.analyses.model.identity
        result = current(db, file['id'], required=True, identity=identity)['result']
        if result['analysis_id'] != file['analysis_id']:
            raise DomainError('요약 저장본이 변경되었습니다. 다운로드 대상을 다시 확인해주세요.', 409)
        compat = saved_km101(db, result)
        return json.dumps(dict(result=result, compat=compat), ensure_ascii=False).encode('utf-8')

    def _render(self, task, file):
        """영상 하나의 MP4 경로를 돌려준다. 같은 revision 의 렌더가 있으면 재사용, 없으면 새로 요청한다.

        흐름: renders 행 확인(BEGIN IMMEDIATE) → 새 행이면 Worker 에 렌더 제출 → 완료까지 대기(0.25초 간격)
        주의: 자막은 _snapshot 에서 고정한 .caption 을 쓴다. 더 새로운 saved_text 를 읽지 않는다.
        """
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            old = db.execute(f'''SELECT * FROM renders WHERE job_id=? AND revision=?
                AND state IN {REUSABLE_RENDER_STATES} ORDER BY created DESC''',
                (file['id'], file['revision'])).fetchall()
            existing = next((dict(render) for render in old if _reusable(render)), None)
            if existing:
                render_id, owned = existing['id'], False
            else:
                render_id, owned = uuid.uuid4().hex, True
                db.execute("INSERT INTO renders VALUES (?,?,?,'queued',NULL,NULL,?)",
                           (render_id, file['id'], file['revision'], time.time()))
        if owned:
            try:
                content = (task['_folder'] / (file['id'] + '.caption')).read_bytes()
                self.worker.submit_render(render_id, content, task['_cancel'],
                                          self.settings.batch_max_bytes, self.settings.batch_reserve_bytes)
            except Exception:
                # W6: 제출 못 한 queued 행이 남으면 초기화와 이후 렌더가 모두 막힌다
                self.store.update_render(render_id, 'failed', error='MP4 생성 요청을 시작하지 못했습니다. 다시 요청해주세요.')
                raise
        else:
            self._update(task, reused=task['reused'] + 1)
        try:
            while True:
                self._check(task)
                self.worker.ensure_available()
                render = self.store.render(render_id)
                if render['state'] == 'failed':
                    raise DomainError(render['error'] or 'MP4 생성에 실패했습니다.')
                if render['state'] == 'completed':
                    path = Path(render['path']) if render['path'] else None
                    if not path or not path.is_file() or not path.stat().st_size:
                        raise DomainError('완료된 MP4 파일을 찾을 수 없습니다.')
                    self._update(task, render_completed=task['render_completed'] + 1)
                    return path
                if task['_cancel'].wait(RENDER_POLL_SECONDS):
                    raise InterruptedError()
        except InterruptedError:
            # 취소한 작업이 만든 렌더가 아직 Worker 큐에서 '대기'면 실패로 적는다. 그대로 두면 다음 일괄·단일 MP4 가
            # 그 행을 재사용했다가, 차례가 왔을 때 이 작업의 취소 신호 때문에 '취소됨'으로 실패했다.
            # 이미 렌더 중이면 Worker 가 취소 신호를 보고 FFmpeg 를 멈춘 뒤 스스로 실패로 적는다.
            if owned:
                with self.store.connection() as db:
                    db.execute("UPDATE renders SET state='failed',error=? WHERE id=? AND state='queued'",
                               ('일괄 MP4 생성이 취소되었습니다.', render_id))
            raise

    def _build(self, task):
        """작업 하나의 ZIP 을 만든다: 고정 → (렌더) → 크기 확인 → partial.zip → download.zip → ready."""
        # ── 1. 자막 고정 ──
        self._update(task, state='preparing')
        self._snapshot(task)

        # ── 2. ZIP 에 넣을 원본 파일 ──
        if task['format'] == 'mp4':
            paths = self._render_all(task)
        else:
            paths = [task['_folder'] / (file['id'] + '.caption') for file in task['files']]
        sizes = sum(path.stat().st_size for path in paths)
        self._check(task, _estimated_archive_bytes(sizes, len(paths)))

        # ── 3. partial.zip 쓰기 ──
        self._update(task, state='zipping')
        partial = task['_folder'] / 'partial.zip'
        self._write_archive(task, paths, partial)
        self._check(task)
        if partial.stat().st_size > self.settings.batch_max_bytes:
            raise DomainError('ZIP 파일 용량 제한을 초과했습니다.')

        # ── 4. 완성: 이름 바꾸기, 고정 파일 삭제, ready + 만료 시각 ──
        archive = task['_folder'] / 'download.zip'
        partial.replace(archive)
        for file in task['files']:
            (task['_folder'] / (file['id'] + '.caption')).unlink()
        self._update(task, state='ready', current_name='', bytes=archive.stat().st_size,
                     expires=time.time() + self.settings.batch_ttl_seconds)

    def _render_all(self, task):
        """MP4 를 순서대로 렌더한다. 이미 합계가 제한을 넘거나 공간이 모자라면 남은 영상을 렌더하지 않는다."""
        self._update(task, state='rendering')
        paths = []
        rendered_bytes = 0
        for file in task['files']:
            self._update(task, current_name=file['name'])
            path = self._render(task, file)
            rendered_bytes += path.stat().st_size
            self._check(task, _estimated_archive_bytes(rendered_bytes, len(task['files'])))
            paths.append(path)
        return paths

    def _write_archive(self, task, paths, partial):
        """partial 경로에 ZIP 을 쓴다. MP4 는 이미 압축된 영상이라 STORED, 나머지는 DEFLATED.

        목차(analysis)는 영상마다 '<번호>_<이름>/' 폴더에 내보내기 파일들을 넣고 manifest.json 을 더한다.
        나머지 형식은 1MiB 씩 복사하며 ZIP 크기가 batch_max_bytes 를 넘는지 계속 본다.
        """
        compression = zipfile.ZIP_STORED if task['format'] == 'mp4' else zipfile.ZIP_DEFLATED
        with zipfile.ZipFile(partial, 'x', compression=compression, allowZip64=True) as archive:
            manifest = {'schema_version': 1, 'videos': [], 'excluded': task['excluded']}
            for index, (file, path) in enumerate(zip(task['files'], paths), 1):
                self._update(task, current_name=file['name'])
                if task['format'] == 'analysis':
                    manifest['videos'].append(self._write_analysis_entry(task, archive, index, path))
                else:
                    with path.open('rb') as source, archive.open(file['filename'], 'w', force_zip64=True) as target:
                        while chunk := source.read(MIB):
                            self._check(task)
                            target.write(chunk)
                            size = partial.stat().st_size
                            if size > self.settings.batch_max_bytes:
                                raise DomainError('ZIP 파일 용량 제한을 초과했습니다.')
                            self._update(task, bytes=size)
                self._update(task, completed=task['completed'] + 1)
            if task['format'] == 'analysis':
                archive.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2).encode('utf-8'))

    def _write_analysis_entry(self, task, archive, index, path):
        """고정해 둔 목차 JSON(path)으로 내보내기 파일들을 만들어 ZIP 에 쓰고 manifest 항목을 돌려준다."""
        from .analysis_exports import export_files, safe_stem, file_manifest
        saved = json.loads(path.read_text(encoding='utf-8'))
        result = saved['result']
        prefix = f'{index:03}_' + safe_stem(result['media']['filename'])
        contents = {prefix + '/' + name: data for name, data in export_files(result, saved['compat']).items()}
        self._check(task, sum(len(data) for data in contents.values()))
        for name, data in contents.items():
            self._check(task)
            archive.writestr(name, data)
        return file_manifest(result, contents)

    def _run(self):
        """생성 스레드 본체. 큐에서 작업 ID 를 꺼내 _build 하고, 실패·취소 상태와 정리를 맡는다.

        큐가 IDLE_CLEANUP_SECONDS 동안 비면 TTL 정리를 한다. None 을 받으면 끝난다(close).
        실패 문구: DomainError 면 그 문구, 그 밖의 예외는 일반 안내 문구(내부 정보를 화면에 내지 않음).
        """
        while not self.stopping.is_set():
            try:
                task_id = self.queue.get(timeout=IDLE_CLEANUP_SECONDS)
            except queue.Empty:
                self.cleanup()
                continue
            if task_id is None:
                return
            with self.lock:
                task = self.tasks.get(task_id)
            if task is None:   # 대기 중 취소된 뒤 초기화(forget_batch)가 기록을 지웠다
                self.queue.task_done()
                continue
            try:
                self._check(task)
                self._build(task)
            except InterruptedError:
                with self.lock:
                    task.update(state='cancelled', current_name='')
            except Exception as exc:
                logging.error('Batch download failed (%s)', describe(exc))
                if isinstance(exc, DomainError):
                    message = str(exc)
                else:
                    message = '일괄 다운로드에 실패했습니다. 디스크 공간·권한·파일 상태를 확인해주세요.'
                with self.lock:
                    task.update(state='failed', error=message, failed_video=task['current_name'])
            finally:
                with self.lock:
                    if task['state'] != 'ready' and not task['_leases']:
                        self._cleanup_task(task)
                self.queue.task_done()

    # -----------------------------------------------------------------------
    # 전송 임대와 정리
    # -----------------------------------------------------------------------

    def acquire(self, task_id):
        """준비된 ZIP 의 전송 임대를 잡고 (task, download.zip 경로)를 돌려준다. 동시에 한 번만 허용."""
        with self.lock:
            self.cleanup()
            task = self._task(task_id)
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
        """전송이 끝나면(complete) downloaded, 중단·취소면 cancelled 로 두고 폴더를 지운다. ZIP 은 한 번만 내려준다."""
        with self.lock:
            if not task['_leases']:
                return
            task['_leases'] = 0
            task['state'] = 'downloaded' if complete and not task['_cancel'].is_set() else 'cancelled'
            self._cleanup_task(task)

    def cleanup(self):
        """TTL 이 지난 준비 완료 ZIP(전송 중 아님)을 expired 로 바꾸고 폴더를 지운다."""
        with self.lock:
            for task in self.tasks.values():
                if task['state'] == 'ready' and task['expires'] < time.time() and not task['_leases']:
                    task['state'] = 'expired'
                    self._cleanup_task(task)

    def close(self):
        """서버 종료(lifespan): 모든 작업에 취소 신호 → 스레드 종료 대기 → 임대 없는 폴더 정리."""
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

    def _cleanup_task(self, task):
        """작업 폴더를 지운다. 실패해도 예외를 올리지 않고 cleanup_error 를 표시한다(화면 상태에 보임)."""
        try:
            self._delete_folder(task['_folder'])
            task.pop('cleanup_error', None)
        except Exception as exc:
            task['cleanup_error'] = True
            logging.error('Batch cleanup failed (%s)', describe(exc))

    def _remove_orphans(self):
        """서버 시작 때 지난 실행이 남긴 작업 폴더를 지운다.

        UUID 이름이고 .batch-export 표시 파일이 있는 폴더만 지운다. 렌더 결과(outputs/<렌더 ID>)는 건드리지 않는다.
        """
        for folder in self.root.iterdir():
            if UUID_HEX_NAME.fullmatch(folder.name) and (folder / OWNED_MARKER).is_file():
                try:
                    self._delete_folder(folder)
                except Exception as exc:
                    # 탐색기·백신이 ZIP 을 잡고 있어도 서버는 떠야 한다. 남은 폴더는 다음 시작 때 다시 지운다.
                    logging.error('Batch cleanup failed (%s)', describe(exc))

    def _delete_folder(self, folder):
        """batch_downloads 바로 아래의 UUID 폴더일 때만 재귀 삭제한다. 링크로 밖을 가리키면 ValueError."""
        folder = folder.resolve()
        if folder.parent != self.root.resolve() or not UUID_HEX_NAME.fullmatch(folder.name):
            raise ValueError('invalid owned export folder')
        if folder.exists():
            shutil.rmtree(folder)


# ---------------------------------------------------------------------------
# 내부 보조 함수
# ---------------------------------------------------------------------------

def _busy(task):
    """아직 생성 중이거나 전송 임대가 잡혀 있으면 True."""
    return task['state'] not in TERMINAL or bool(task.get('_leases'))


def _excluded(job, reason):
    """계획의 제외 목록 항목."""
    return {'id': job['id'], 'name': job['name'], 'relative_path': job['relative_path'], 'reason': reason}


def _reusable(render):
    """진행 중인 렌더이거나, 완료됐고 MP4 파일이 실제로 남아 있으면 재사용한다."""
    if render['state'] != 'completed':
        return True
    try:
        return bool(render['path'] and Path(render['path']).is_file() and Path(render['path']).stat().st_size)
    except OSError:
        return False
