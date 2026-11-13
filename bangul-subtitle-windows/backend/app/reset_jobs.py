"""
reset_jobs.py - 작업 묶음 하나를 영상·자막·체크포인트·렌더·ZIP 까지 통째로 지우는 초기화와 영구 삭제.

전체 흐름에서의 위치:
  화면 "작업 초기화"(일시중지된 묶음) → GET 계획(plan) → 삭제 대상 안내와 plan_key 표시
  → 사용자가 확인 → POST 초기화(reset, plan_key) → finish() → 묶음이 목록에서 사라진다.
  화면 기록 관리의 "영구 삭제"(휴지통의 묶음, 상태 무관) → POST /api/history {action: 'purge'} → purge()
  → 같은 manifest·상태 기계로 지운다(trashed=True: stopped 대신 '휴지통에 있음'을 확인한다).
  서버가 시작될 때 main 의 lifespan 이 recover() 로 중단된 초기화를 먼저 마무리한다.

삭제 대상(manifest 가 고른다): 앱이 소유했다고 확인된 경로만
  - uploads/<묶음 ID>/<작업 ID>/
  - data/checkpoints/<작업 ID>/, outputs/<렌더 ID>/, outputs/batch_downloads/<ZIP 작업 ID>/
  - outputs/model_metadata/<ID>.json, outputs/segmentation_metadata/<ID>.json
  - DB: 묶음의 jobs·segments·revisions·renders·inference_checkpoints·recognition_originals·job_stage_times, batches 행
  API 는 임의 경로를 받지 않는다. 경로는 모두 DB 기록과 정해진 폴더 구조에서 만든다.

초기화 기록(reset_intents 행)의 상태 기계 — 전원이 꺼져도 같은 자리에서 이어 간다:

  (없음) ──reset()──▶ moving ──파일 격리──▶ deleting ──DB 삭제──▶ purging ──격리 폴더 삭제·batches 삭제──▶ done
                      │  (같은 트랜잭션에서 batches.state='resetting')
                      └─ 어느 단계에서든 실패 → batches.state='reset_failed', reset_intents.error 기록(상태는 그대로)

  1. reset(): manifest(지문 포함)를 다시 만들어 plan_key 를 비교하고, BEGIN IMMEDIATE 안에서
     묶음이 아직 stopped 인지·실행 중인 생성 작업이 없는지 재확인하고, 시작 전 목차·요약 요청을
     취소한 뒤 intent(moving)를 기록한다.
  2. moving: 대상마다 data/reset_trash/<trash_id>/<번호> 로 rename(같은 디스크 안 이동이라 원자적).
     이미 옮겨진 항목(원본 없음)은 건너뛰므로 다시 실행해도 안전하다.
  3. deleting: 한 트랜잭션에서 DB 행을 지우고 purging 으로 바꾼다. recognition_originals 의 삭제 금지
     트리거는 reset_intents.state='deleting' 인 묶음만 예외로 둔다(store 스키마).
  4. purging: 격리 폴더가 reset_trash 바로 아래이고 링크가 없는지 확인한 뒤 재귀 삭제한다.
     그다음 batches 행을 지우고 done 으로 바꾼다. 빈 uploads/<묶음 ID> 폴더만 마지막에 지운다.
  - 실패하면 intent 와 manifest 가 남아 있으므로 같은 계획으로 reset() 을 다시 부르거나,
    서버 재시작 때 recover() 가 finish() 를 다시 부른다.

의존: store, file_safety(is_link·safe_directory·SAFE_IDENTIFIER), json_text.canonical_json,
      upload_storage.validate_upload_name, batch_download.BatchDownloads(공개 메서드)
"""
import hashlib
import json
import logging
import os
import re
import shutil
import time
import uuid
from pathlib import Path

from .diagnostics import describe
from .errors import DomainError
from .file_safety import SAFE_IDENTIFIER, is_link, safe_directory
from .history import ensure_batch_visible
from .json_text import canonical_json
from .media_probe import MIME_BY_SUFFIX
from .output_stage import QUESTION_LEVEL, SUBTITLES_LEVEL, cancel_unstarted
from .states import BUSY_JOB_STATES
from .upload_storage import validate_upload_name

VIDEO_SUFFIXES = tuple(MIME_BY_SUFFIX)          # 업로드 영상으로 인정하는 확장자
RENDER_ID = re.compile(r'[a-f0-9]{32}')        # 렌더·ZIP 작업 폴더 이름(uuid4().hex)
DB_TABLES_BY_JOB = ('inference_checkpoints', 'revisions', 'segments', 'renders', 'recognition_originals',
                    'job_stage_times')
RETRY_MESSAGE = '작업 초기화를 완료하지 못했습니다. 디스크·권한 확인 후 같은 작업 초기화를 재시도해주세요.'
# Windows 는 다른 요청(영상 재생 스트림 등)이 파일을 연 동안 그 폴더 이동을 거부한다(PermissionError).
# 스트림이 닫히는 짧은 시간만 다시 시도한다. 경험적 값(작업 중단 재현: 파형 추출 외 거부는 1초 안에 풀림).
MOVE_ATTEMPTS = 10
MOVE_RETRY_SECONDS = .3


class ResetJobs:
    """묶음 초기화의 계획·실행·복구.

    호출: main lifespan(ResetJobs(store, settings) → recover(), 나중에 downloads 연결),
          upload_routes(plan, reset), tests/test_summary.py(manifest)
    """

    def __init__(self, store, settings, downloads=None):
        self.store, self.settings, self.downloads = store, settings, downloads
        self.waveforms = None   # main lifespan 이 서비스를 만든 뒤 연결한다(시작 때 recover 에는 추출이 없다)
        self.trash = settings.data / 'reset_trash'

    def intent(self, batch_id):
        """reset_intents 행(dict) 또는 None."""
        with self.store.connection() as db:
            row = db.execute('SELECT * FROM reset_intents WHERE batch_id=?', (batch_id,)).fetchone()
            return dict(row) if row else None

    # -----------------------------------------------------------------------
    # 경로 검증과 삭제 계획
    # -----------------------------------------------------------------------

    def validate_path(self, path):
        """앱 소유 루트(uploads·outputs·data/checkpoints) 아래의 링크 없는 경로면 절대 경로로 돌려준다.

        확인: 루트 자신이 아님, resolve 결과가 같음(링크 없음), 루트까지 모든 상위가 링크 아님,
              폴더면 안의 모든 항목이 링크 아님, 파일은 하드 링크가 하나뿐.
        실패: DomainError(409). 다른 곳의 파일을 지우는 일을 막는다.
        """
        path = Path(path).absolute()
        roots = [self.settings.uploads.absolute(), self.settings.outputs.absolute(),
                 (self.settings.data / 'checkpoints').absolute()]
        root = next((candidate for candidate in roots if path.is_relative_to(candidate) and path != candidate),
                    None)
        if root is None or path.resolve() != path:
            raise DomainError('작업 소유 경로 밖이거나 링크 경로여서 초기화하지 않았습니다.', 409)
        current = path
        while True:
            if is_link(current):
                raise DomainError('심볼릭 링크·정션 경로는 초기화할 수 없습니다.', 409)
            if current == root:
                break
            current = current.parent
        paths = [path]
        if path.is_dir():
            for parent, dirs, files in os.walk(path, followlinks=False):
                paths.extend(Path(parent) / name for name in dirs + files)
        for item in paths:
            if is_link(item):
                raise DomainError('소유 폴더 안의 링크를 확인해주세요. 초기화하지 않았습니다.', 409)
            if item.is_file() and item.stat().st_nlink != 1:
                raise DomainError('공유 하드링크 파일은 초기화하지 않습니다.', 409)
        return path

    def manifest(self, batch_id, trashed=False):
        """삭제 대상 목록과 지문(fingerprint), 그 해시 plan_key 를 만든다.

        trashed=True(영구 삭제): 묶음이 stopped 인지 대신 휴지통에 있는지 확인한다. 완료·실패·초안 묶음도 지운다.

        출력: {batch_id, jobs: [[ID, revision, state]], entries: [{path, fingerprint}], names, plan_key}
              fingerprint 는 대상 안 모든 항목의 [상대 경로, 크기, mtime_ns]. 계획 확인 뒤 파일이
              하나라도 바뀌면 plan_key 가 달라져 reset() 이 409 로 멈춘다.
        실패: 묶음이 stopped 가 아님, 추론·렌더·목차·요약·ZIP 이 실행 중, 소유를 확인할 수 없는 경로(409).
              시작 전 대기 중인 목차·요약 요청은 실패 사유가 아니다(reset 이 취소한다).
        """
        with self.store.connection() as db:
            row = db.execute('SELECT state,history_deleted_at FROM batches WHERE id=?', (batch_id,)).fetchone()
            if trashed:
                if not row:
                    raise DomainError('작업 기록을 찾을 수 없습니다.', 404)
                if row['history_deleted_at'] is None:
                    raise DomainError('휴지통에 있는 작업만 영구 삭제할 수 있습니다.', 409)
            else:
                ensure_batch_visible(db, batch_id)
                if row['state'] != 'stopped':
                    raise DomainError('실제 일시중지 완료 상태에서만 작업을 초기화할 수 있습니다.', 409)
            # DB 행을 그대로 쓴다. Store.job 은 모델 이력 JSON 이 손상되면 409 인데, 그 파일도 이 작업이 지울 대상이다.
            jobs = [dict(job) for job in db.execute('SELECT * FROM jobs WHERE batch_id=? ORDER BY position',
                                                     (batch_id,))]
        if any(job['state'] in BUSY_JOB_STATES for job in jobs):
            raise DomainError('추론 정리가 끝난 뒤 초기화해주세요.', 409)
        paths = []
        with self.store.connection() as db:
            db.execute('BEGIN')
            renders = [dict(row) for row in db.execute(
                'SELECT r.* FROM renders r JOIN jobs j ON r.job_id=j.id WHERE j.batch_id=?', (batch_id,))]
            _reject_active_runs(db, batch_id, renders)
            for job in jobs:
                paths.extend(self._job_paths(db, batch_id, job))
            paths.extend(self._render_paths(renders))
        paths.extend(self._metadata_paths(batch_id, jobs))
        paths.extend(self._download_paths(batch_id))

        entries = []
        for path in sorted(set(paths), key=str):
            path = self.validate_path(path)
            entries.append(dict(path=str(path), fingerprint=_fingerprint(path)))
        manifest = dict(batch_id=batch_id, root=str(self.settings.root.absolute()),
                        jobs=[[job['id'], job['revision'], job['state']] for job in jobs],
                        entries=entries, names=[job['name'] for job in jobs])
        manifest['plan_key'] = hashlib.sha256(canonical_json(manifest).encode()).hexdigest()
        return manifest

    def _job_paths(self, db, batch_id, job):
        """영상 하나가 소유한 업로드 경로와 체크포인트 폴더.

        묶음 업로드(uploads/<묶음>/<작업>/<원본 이름>)만 영상 전용 폴더째 소유한다.
        """
        path = Path(job['path']).absolute()
        root = self.settings.uploads.absolute()
        expected = root / batch_id / job['id'] / job['name']
        grouped = (bool(SAFE_IDENTIFIER.fullmatch(job['id']))
                   and path == expected and validate_upload_name(job['name']) == job['name'])
        if not grouped or path.suffix.lower() not in VIDEO_SUFFIXES:
            raise DomainError('서버가 소유한 업로드 영상이 아니므로 초기화하지 않았습니다.', 409)
        owned = path.parent
        self.validate_path(owned)
        if grouped and owned.is_dir() and any(item != path for item in owned.iterdir()):
            raise DomainError('영상 폴더에 소유를 확인할 수 없는 파일이 있어 초기화하지 않았습니다.', 409)
        others = db.execute('SELECT path FROM jobs WHERE id!=?', (job['id'],)).fetchall()
        if any(Path(row['path']).absolute().is_relative_to(owned) for row in others):
            raise DomainError('다른 작업이 공유하는 입력 파일은 초기화하지 않습니다.', 409)
        return [owned, safe_directory(self.settings.data / 'checkpoints', job['id'])]

    def _render_paths(self, renders):
        """렌더 행마다 outputs/<렌더 ID> 폴더. 기록된 MP4 경로가 그 폴더의 subtitled.mp4 여야 한다."""
        paths = []
        for render in renders:
            if not RENDER_ID.fullmatch(render['id']):
                raise DomainError('렌더 소유 식별자를 확인할 수 없습니다.', 409)
            folder = self.settings.outputs / render['id']
            if render['path'] and Path(render['path']).absolute() != folder.absolute() / 'subtitled.mp4':
                raise DomainError('렌더 경로가 작업 소유 폴더와 다릅니다.', 409)
            paths.append(folder)
        return paths

    def _metadata_paths(self, batch_id, jobs):
        """묶음·영상 ID 마다 outputs/model_metadata·segmentation_metadata 의 JSON 파일."""
        paths = []
        for name in [batch_id] + [job['id'] for job in jobs]:
            if not SAFE_IDENTIFIER.fullmatch(name):
                raise DomainError('작업 식별자가 유효하지 않습니다.', 409)
            paths.extend([self.settings.outputs / 'model_metadata' / (name + '.json'),
                          self.settings.outputs / 'segmentation_metadata' / (name + '.json')])
        return paths

    def _download_paths(self, batch_id):
        """이 묶음의 일괄 ZIP 작업 폴더. 생성·전송 중인 ZIP 이 있으면 409."""
        if not self.downloads:
            return []
        paths = []
        expected_root = self.settings.outputs / 'batch_downloads'
        for task_id, folder, busy in self.downloads.batch_tasks(batch_id):
            if busy:
                raise DomainError('ZIP 준비·전송이 끝난 뒤 초기화해주세요.', 409)
            if (not RENDER_ID.fullmatch(task_id)
                    or Path(folder).absolute() != (expected_root / task_id).absolute()):
                raise DomainError('ZIP의 소유 경로를 확인할 수 없어 초기화하지 않았습니다.', 409)
            paths.append(folder)
        return paths

    # -----------------------------------------------------------------------
    # 계획 조회와 실행
    # -----------------------------------------------------------------------

    def plan(self, batch_id):
        """화면 확인 창용 계획. 이미 시작된 초기화가 있으면 그 기록의 plan_key 로 재시도를 안내한다."""
        intent = self.intent(batch_id)
        if intent:
            data = json.loads(intent['content'])
            return dict(batch_id=batch_id, plan_key=data['plan_key'], names=data['names'],
                        reset_complete=intent['state'] == 'done', retry=intent['state'] != 'done',
                        warning='현재 작업의 영상·부분/완료 자막·수정본·MP4·ZIP·체크포인트·작업 기록이 영구 삭제됩니다. 복구할 수 없습니다.')
        data = self.manifest(batch_id)
        return dict(batch_id=batch_id, plan_key=data['plan_key'], names=data['names'],
                    reset_complete=False, retry=False,
                    warning='현재 작업의 영상·부분/완료 자막·수정본·MP4·ZIP·체크포인트·작업 기록이 영구 삭제됩니다. 다른 작업·모델·공용 사전·백업·PC 원본은 대상이 아닙니다. 복구할 수 없습니다.')

    def reset(self, batch_id, plan_key):
        """확인한 plan_key 로 초기화를 시작하거나(기록 없음) 이어 간다(기록 있음).

        주의: intent 기록과 batches.state='resetting' 은 같은 BEGIN IMMEDIATE 트랜잭션에서 쓴다.
              그 사이에 묶음 재시작·생성 요청이 끼어들지 못한다.
        """
        intent = self.intent(batch_id)
        if intent and intent['state'] == 'done':
            return dict(reset_complete=True, batch_id=batch_id)
        if intent:
            data = json.loads(intent['content'])
            if data['plan_key'] != plan_key:
                raise DomainError('초기화 확인 정보가 다릅니다.', 409)
            return self.finish(batch_id)
        data = self.manifest(batch_id)
        if data['plan_key'] != plan_key:
            raise DomainError('초기화 대상이 변경됐습니다. 삭제 내역을 다시 확인해주세요.', 409)
        return self._start(batch_id, data)

    def purge(self, batch_ids, *, batches=(), jobs=()):
        """휴지통의 묶음들을 영구 삭제한다. 묶음마다 manifest(trashed=True) → _start → finish 를 끝까지 한다.

        호출: history 라우트(POST /api/history {action: 'purge'}), control 잠금 안
        입력: batches·jobs - history.runtime_busy 의 진행 중 묶음·영상(ZIP·구간 재인식)
        왜: 휴지통 이동은 기록만 숨겨 업로드 사본·체크포인트·MP4 가 디스크에 계속 남았다(2026-11-01 이 PC 6.24GB).
        실패: 휴지통에 없음·진행 중이면 409. 묶음 하나가 지우다 실패하면 503 이고, 앞에서 지운 묶음은 지워진 채다.
              실패한 묶음은 reset_failed 로 휴지통에 남고, 다시 영구 삭제하면 기록된 단계부터 이어 간다.
        """
        from .history import History, validate_batch_ids
        validate_batch_ids(batch_ids)
        purged = 0
        for batch_id in batch_ids:
            intent = self.intent(batch_id)
            if intent and intent['state'] != 'done':
                self.finish(batch_id)   # 지난번에 끝나지 않은 영구 삭제·초기화를 이어 간다
            else:
                with self.store.connection() as db:
                    if batch_id in History.busy(db, batches, jobs):
                        raise DomainError('진행 중이거나 생성·다운로드가 대기 중인 작업은 영구 삭제할 수 없습니다.', 409)
                self._start(batch_id, self.manifest(batch_id, trashed=True), trashed=True)
            purged += 1
        return dict(action='purge', batch_ids=batch_ids, changed=purged)

    def _start(self, batch_id, data, trashed=False):
        """확인한 계획으로 intent(moving)를 기록하고 finish 로 끝까지 지운다.

        주의: intent 기록과 batches.state='resetting' 은 같은 BEGIN IMMEDIATE 트랜잭션에서 쓴다.
              그 안에서 묶음이 아직 stopped(초기화) 또는 휴지통(영구 삭제)인지 다시 확인한다.
        """
        data['trash_id'] = uuid.uuid4().hex
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT state,history_deleted_at FROM batches WHERE id=?', (batch_id,)).fetchone()
            if not row:
                raise DomainError('작업 기록을 찾을 수 없습니다.', 404)
            if (row['history_deleted_at'] is None) if trashed else (row['state'] != 'stopped'):
                raise DomainError('작업 상태가 바뀌어 초기화를 취소했습니다.', 409)
            _reject_active_runs(db, batch_id)
            _cancel_waiting_runs(db, batch_id)
            db.execute("INSERT INTO reset_intents VALUES (?,'moving',?,NULL)", (batch_id, canonical_json(data)))
            db.execute("UPDATE batches SET state='resetting' WHERE id=?", (batch_id,))
        return self.finish(batch_id)

    def finish(self, batch_id):
        """기록된 상태(moving·deleting·purging)부터 초기화를 끝까지 진행한다. 상태 기계는 모듈 설명 참고.

        실패: 어떤 예외든 batches.state='reset_failed' 와 재시도 안내를 기록하고 DomainError(503).
        """
        intent = self.intent(batch_id)
        data = json.loads(intent['content'])
        if intent['state'] == 'done':
            return dict(reset_complete=True, batch_id=batch_id)
        try:
            folder = safe_directory(self.trash, data['trash_id'])
            folder.mkdir(parents=True, exist_ok=True)
            if intent['state'] == 'moving':
                entries = self._rebased(data)
                # 파형 추출이 영상을 열어 두면 Windows 가 폴더를 옮기지 못한다. 먼저 멈추고 새 추출을 막는다.
                if self.waveforms:
                    self.waveforms.release([entry['path'] for entry in entries])
                self._quarantine(entries, folder)
                self._delete_rows(batch_id)
            self._purge(folder)
            with self.store.connection() as db:
                db.execute('BEGIN IMMEDIATE')
                db.execute('DELETE FROM batches WHERE id=?', (batch_id,))
                db.execute("UPDATE reset_intents SET state='done',error=NULL WHERE batch_id=?", (batch_id,))
            # 비어 있는 묶음 폴더만 지우고 남은 파일은 건드리지 않는다(없거나 비어 있지 않으면 무시).
            try:
                safe_directory(self.settings.uploads, batch_id).rmdir()
            except (OSError, DomainError):
                pass
            if self.downloads:
                self.downloads.forget_batch(batch_id)
            return dict(reset_complete=True, batch_id=batch_id)
        except Exception as exc:
            logging.error('Batch reset failed (%s)', describe(exc))
            with self.store.connection() as db:
                db.execute("UPDATE batches SET state='reset_failed' WHERE id=?", (batch_id,))
                db.execute('UPDATE reset_intents SET error=? WHERE batch_id=?', (RETRY_MESSAGE, batch_id))
            raise DomainError('작업 초기화를 완료하지 못했습니다. 데이터 정리 기록은 보존됐습니다. 디스크·권한 확인 후 작업 초기화를 재시도해주세요.', 503) from None

    def recover(self):
        """서버 시작 때 done 이 아닌 초기화를 모두 이어 간다. 실패한 묶음은 reset_failed 로 화면에 남는다."""
        with self.store.connection() as db:
            batch_ids = [row['batch_id'] for row in db.execute("SELECT batch_id FROM reset_intents WHERE state!='done'")]
        for batch_id in batch_ids:
            try:
                self.finish(batch_id)
            except DomainError:
                pass

    # -----------------------------------------------------------------------
    # 상태 기계의 단계
    # -----------------------------------------------------------------------

    def _rebased(self, data):
        """기록된 대상 경로를 지금 작업 폴더 기준으로 바꾼다. 바꾼 경로도 _quarantine 이 validate_path 로 다시 확인한다.

        왜: 계획은 만들 때의 절대 경로다. 끝나지 않은 초기화가 있는 채로 작업 폴더를 옮기면 옛 경로를 소유 밖으로
            보고 매번 거부해, 그 묶음은 재시작·초기화·휴지통 이동이 모두 막혔다.
        주의: root 를 기록하기 전에 만든 계획은 그대로 둔다(옮기지 않았다면 결과가 같다).
        """
        old_root = Path(data.get('root', self.settings.root)).absolute()
        new_root = self.settings.root.absolute()
        entries = []
        for entry in data['entries']:
            path = Path(entry['path'])
            if path.is_relative_to(old_root):
                path = new_root / path.relative_to(old_root)
            entries.append({**entry, 'path': str(path)})
        return entries

    def _quarantine(self, entries, folder):
        """moving 단계: 대상을 격리 폴더의 <번호> 로 옮긴다. 이미 옮긴 항목(원본 없음)은 건너뛴다."""
        for index, entry in enumerate(entries):
            source = self.validate_path(entry['path'])
            target = folder / str(index)
            if source.exists():
                if target.exists() or is_link(target):
                    raise OSError('source and quarantine both exist')
                _rename_retrying(source, target)

    def _delete_rows(self, batch_id):
        """deleting 단계: 묶음의 영상별 DB 행과 jobs 를 지우고 purging 으로 넘긴다(한 트랜잭션)."""
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            # 'deleting' 이어야 recognition_originals 삭제 금지 트리거가 이 묶음을 허용한다.
            db.execute("UPDATE reset_intents SET state='deleting' WHERE batch_id=?", (batch_id,))
            for table in DB_TABLES_BY_JOB:
                db.execute(f'DELETE FROM {table} WHERE job_id IN (SELECT id FROM jobs WHERE batch_id=?)',
                           (batch_id,))
            db.execute('DELETE FROM jobs WHERE batch_id=?', (batch_id,))
            db.execute("UPDATE reset_intents SET state='purging',error=NULL WHERE batch_id=?", (batch_id,))

    def _purge(self, folder):
        """purging 단계: 격리 폴더가 reset_trash 바로 아래이고 안에 링크가 없을 때만 재귀 삭제한다."""
        if folder.resolve() != folder.absolute() or folder.parent.resolve() != self.trash.resolve():
            raise OSError('unsafe quarantine')
        for parent, dirs, files in os.walk(folder, followlinks=False):
            for name in dirs + files:
                if is_link(Path(parent) / name):
                    raise OSError('quarantine link')
        shutil.rmtree(folder)


# ---------------------------------------------------------------------------
# 내부 보조 함수
# ---------------------------------------------------------------------------

def _reject_active_runs(db, batch_id, renders=()):
    """묶음에 실제로 실행 중인 목차·렌더·요약 생성이 있으면 409. 검사 순서(목차 → 렌더 → 요약)가 오류 문구를 정한다.

    호출: manifest(렌더 행 포함), reset(트랜잭션 안 재확인, 렌더는 manifest 가 이미 확인)
    주의: 시작 전 대기 요청(pending·queued)은 막지 않는다. 일시중지는 남은 단계를 대기로 남기므로
          그것까지 막으면 일시중지한 작업을 초기화할 수 없다. 대기 요청은 reset 이 _cancel_waiting_runs 로 취소한다.
          목차·요약 표는 마이그레이션 전 DB 에 없을 수 있어 sqlite_master 로 먼저 확인한다.
    """
    if _table_exists(db, 'analysis_runs'):
        active = db.execute("SELECT 1 FROM analysis_runs a JOIN jobs j ON j.id=a.job_id "
                            "WHERE j.batch_id=? AND a.state='running'", (batch_id,)).fetchone()
        if active:
            raise DomainError('요약·목차 생성을 취소하고 정리가 끝난 뒤 초기화해주세요.', 409)
    if any(render['state'] in ('queued', 'rendering') for render in renders):
        raise DomainError('렌더링이 끝난 뒤 초기화해주세요.', 409)
    if _table_exists(db, 'summary_runs'):
        active = db.execute("SELECT 1 FROM summary_runs s JOIN jobs j ON j.id=s.job_id "
                            "WHERE j.batch_id=? AND s.state='running'", (batch_id,)).fetchone()
        if active:
            raise DomainError('전체 요약 생성을 취소하고 정리가 끝난 뒤 초기화해주세요.', 409)
    if _table_exists(db, 'question_runs'):
        active = db.execute("SELECT 1 FROM question_runs q JOIN jobs j ON j.id=q.job_id "
                            "WHERE j.batch_id=? AND q.state='running'", (batch_id,)).fetchone()
        if active:
            raise DomainError('문제 생성을 일시중지하고 정리가 끝난 뒤 초기화해주세요.', 409)


def _cancel_waiting_runs(db, batch_id):
    """묶음의 시작 전 목차·요약·문제 요청(pending·queued)을 cancelled 로 바꾼다.

    호출: reset(intent 를 쓰는 같은 BEGIN IMMEDIATE 트랜잭션 안)
    왜: Worker 큐에 이미 들어간 queued 실행은 묶음 상태를 보지 않고 claim 한다. 파일을 옮기는 동안
        초기화 중인 영상을 실행하지 않도록, claim 조건(state='queued')에서 먼저 빼 둔다.
    방법: 생성 범위를 '자막만'으로 줄일 때와 같은 취소다(output_stage.cancel_unstarted 하나로 한다).
    """
    tables = {row['name'] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    cancel_unstarted(db, batch_id, QUESTION_LEVEL, SUBTITLES_LEVEL, tables)


def _rename_retrying(source, target):
    """source 를 target 으로 옮긴다. 다른 요청이 파일을 잠깐 연 동안의 거부(PermissionError)는 잠시 뒤 다시 한다."""
    for attempt in range(MOVE_ATTEMPTS):
        try:
            source.rename(target)
            return
        except PermissionError:
            if attempt == MOVE_ATTEMPTS - 1:
                raise
            time.sleep(MOVE_RETRY_SECONDS)


def _table_exists(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _fingerprint(path):
    """대상 경로 안 모든 항목의 [상대 경로('.'=자신), 크기, mtime_ns] 목록(경로순). 없으면 []."""
    fingerprint = []
    if path.exists():
        items = [path] + (list(path.rglob('*')) if path.is_dir() else [])
        for item in sorted(items, key=str):
            info = item.stat()
            relative = str(item.relative_to(path)) if item != path else '.'
            fingerprint.append([relative, info.st_size, info.st_mtime_ns])
    return fingerprint
