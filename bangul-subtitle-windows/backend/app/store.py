"""
store.py - 작업 묶음·영상·자막·저장본·렌더를 SQLite(workspace.sqlite3)에 읽고 쓴다.

전체 흐름에서의 위치:
  main.lifespan 이 Store 하나를 만들어 app.state.store 로 모든 라우트·Worker·목차·요약 서비스에 준다.
    업로드(upload_routes)  → register()            영상 등록(waiting)
    생성 시작              → start()               queued, 모델 이력 파일 기록. 다른 묶음이 처리 중이면
                                                  그 뒤에 줄을 선다(queued_at 순서, waiting_turn 표시)
    Worker                → claim_job() → complete()/fail_job()/acknowledge_stop() → finish_batch()
    검토 화면(video_routes) → result()·save()·preview()·create_render()
  스키마·마이그레이션은 store_schema.py 에 있다.

원칙:
  1. 인식 원본은 고치지 않는다. complete() 가 recognition_originals·segments.original_text 를
     한 번 쓰고, 이후 저장은 saved_text 와 revisions 에만 쌓인다(트리거가 수정·삭제를 막는다).
  2. 상태를 읽고 바꾸는 메서드는 BEGIN IMMEDIATE 로 쓰기 잠금을 먼저 잡는다. 검사와 쓰기 사이에
     Worker 스레드·다른 요청이 상태를 바꾸는 경합을 막는다(예: 일시중지와 완료 저장이 겹칠 때).
  3. 화면에는 public_job() 으로 서버 내부 경로(path)·해시(digest)를 뺀 값만 보낸다.
  4. 휴지통에 있는 묶음은 history.ensure_*_visible 로 읽기·쓰기를 막는다.

주의 (테스트가 의존하는 이름):
  - segment_subtitles 는 이 모듈 전역 이름으로 complete() 호출 시점에 조회된다
    (tests 가 'backend.app.store.segment_subtitles' 를 patch 한다).
  - time.time 도 같은 이유로 `import time` 후 time.time() 으로 부른다('backend.app.store.time.time').
  - natural_key, safe_relative 는 다른 모듈·테스트가 여기서 import 한다.

의존: store_schema, history, subtitle_results, subtitle_exports, segmentation, segment_edits, config
"""
import json
import logging
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from . import stage_times
from .config import MODEL_REPOS
from .errors import DomainError, JobStopped
from .file_safety import SAFE_IDENTIFIER, atomic_write_bytes, is_link
from .history import ensure_batch_visible, ensure_job_visible
from .media_probe import AUDIO_RENDER_MESSAGE, is_audio_only
from .segment_edits import current_segments, normalize_changes, normalize_structure
from .segmentation import segment_subtitles, validate_mode
from .store_schema import migrate
from .subtitle_exports import export_text
from .subtitle_results import prepare_generated_segments, validate_generated_segments
from .upload_storage import validate_upload_name

__all__ = ['Store', 'natural_key', 'safe_relative']

# 저장소 이름 → 화면 모델 ID (DB 의 jobs.model 에는 저장소 이름이 기록된다)
MODEL_ALIASES = {repo: name for name, repo in MODEL_REPOS.items()}

# ---------------------------------------------------------------------------
# 상태 묶음 (전이표는 Store docstring 참고)
# ---------------------------------------------------------------------------

# 처리 중이거나 차례를 기다리는 묶음. Worker 는 한 번에 한 묶음을 처리하고, 시작·재시작·재시도한 묶음은
# 막지 않고 queued_at 순서로 뒤에 세운다(_waiting_batch_ids).
ACTIVE_BATCH_STATES = ('running', 'stop_requested')
# 작업 초기화 중인 묶음. 저장·렌더를 막고, 상태 계산이 이 상태를 덮어쓰지 않는다.
RESETTING_BATCH_STATES = ('resetting', 'reset_failed')
# 일시중지(요청 포함)된 묶음.
PAUSED_BATCH_STATES = ('stopped', 'stop_requested')
# 더 중지할 것이 없는 묶음. request_stop 이 아무 일도 하지 않고 False 를 돌려준다.
STOP_IGNORED_BATCH_STATES = ('stopped', 'stop_requested', 'completed', 'partial', 'failed', 'interrupted')
# 일시중지(요청 포함)된 영상. complete() 가 결과를 저장하지 않고 JobStopped 를 던진다.
PAUSED_JOB_STATES = ('stop_requested', 'stopped')
# 아직 인식 중이거나 대기 중인 영상.
UNFINISHED_JOB_STATES = ('queued', 'processing')
# 같은 revision 으로 다시 렌더를 요청하면 새로 만들지 않고 돌려줄 렌더 상태.
REUSABLE_RENDER_STATES = ('queued', 'rendering', 'completed')
# 목차·요약 요청 중 아직 끝나지 않은 상태.
DERIVED_PENDING_STATES = ('pending', 'queued', 'running')
# 목차·요약 테이블. 각 서비스가 처음 실행될 때 만들어지므로 없을 수도 있다.
DERIVED_TABLES = ('analysis_requests', 'analysis_runs', 'summary_runs')
# 자막 품질 측정·분할 기록을 남기는 분할 방식.
ADAPTIVE_MODES = ('auto', 'adaptive')
# 상대 경로 최대 길이(비정상 요청 방어선).
MAX_RELATIVE_PATH_LENGTH = 500
# 지원하는 분할 기록(outputs/segmentation_metadata/*.json) 형식 버전.
SEGMENTATION_AUDIT_VERSIONS = (2,)

RESTART_NOTICE = '확정된 디코딩 창은 재사용하며 마지막 미확정 창부터 재개합니다. 유효한 체크포인트가 없으면 처음부터 시작할지 확인합니다.'


# ---------------------------------------------------------------------------
# 공개 보조 함수
# ---------------------------------------------------------------------------

def natural_key(value):
    """'영상2' 가 '영상10' 보다 앞에 오도록 숫자 부분을 수로 비교하는 정렬 키."""
    # isdigit 는 '①'·'²' 도 참이지만 int() 가 못 바꿔 등록 전체가 500 으로 끝났다. 정규식 \d 와 같은 isdecimal 을 쓴다.
    return tuple((1, int(part)) if part.isdecimal() else (0, part.casefold())
                 for part in re.split(r'(\d+)', value))


def safe_relative(value):
    """폴더 업로드의 상대 경로를 검사해 'a/b.mp4' 모양으로 돌려준다.

    거절: 빈 값, 500자 초과, 빈·'.'·'..' 경로 조각, 제어 문자, ':'(드라이브·스트림), 절대 경로
    왜:  상대 경로는 화면 표시와 일괄 ZIP 안의 경로로 쓰인다. 저장 위치를 벗어나는 경로를 막는다.
    """
    value = value.replace('\\', '/')
    parts = value.split('/')
    if (not value or len(value) > MAX_RELATIVE_PATH_LENGTH
            or any(part in ('', '.', '..') for part in parts)
            or any(ord(char) < 32 for char in value) or ':' in value or value.startswith('/')):
        raise DomainError('안전하지 않은 파일 상대 경로입니다.')
    return str(PurePosixPath(value))


# ---------------------------------------------------------------------------
# 저장소
# ---------------------------------------------------------------------------

class Store:
    """자막 작업 DB 의 유일한 출입구.

    상태 전이표

      jobs.state (영상)
        waiting ─start→ queued ─claim_job→ processing ─complete→ completed
                                              │        └fail_job→ failed ─retry→ queued
                                              └request_stop→ stop_requested ─acknowledge_stop→ stopped
                          queued ─request_stop→ stopped ─restart→ queued
        앱 재시작(recover): stop_requested→stopped, 체크포인트 있는 processing→stopped,
                           일시중지 묶음·처리 중 영상이 없는 running 묶음의 queued→stopped,
                           나머지 processing·queued→failed

      batches.state (묶음)
        draft ─start→ running ─finish_batch→ completed / partial(일부 실패) / failed(전부 실패)
                         │                    / interrupted(대기 영상이 남은 채 끝남)
                         └request_stop→ stop_requested ─(처리 중 영상이 멈추면)→ stopped ─restart→ running
        failed·partial 등 ─retry(영상 하나)→ running
        running 이 여럿이면 Worker 가 queued_at 순서로 하나씩 처리하고, 나머지는 차례를 기다린다(waiting_turn).
        앱 재시작(recover): 멈춘 영상이 있는 running·stop_requested → stopped,
                           처리 중 영상 없이 대기 영상이 남은 running → stopped, 나머지 running → interrupted
        작업 초기화(reset_jobs): → resetting → reset 완료 또는 reset_failed(재시도 필요).
          이 두 상태는 request_stop·finish_batch 가 덮어쓰지 않는다.

    트랜잭션: connection() 은 요청마다 새 연결을 연다. `with db:` 가 끝나면 커밋, 예외면 롤백한다.
    속성:
      analysis_registration, summary_registration - 목차·요약 서비스가 넣는 훅.
        complete() 가 자막을 저장하는 같은 트랜잭션에서 목차·요약 요청(pending)을 남긴다.
    """

    def __init__(self, path):
        self.analysis_registration = None
        self.summary_registration = None
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            migrate(db)

    @property
    def model_metadata_dir(self):
        """outputs/model_metadata: 묶음·영상별 모델 이력(revision 등) JSON 폴더."""
        return self.path.parent.parent / 'outputs/model_metadata'

    @property
    def segmentation_metadata_dir(self):
        """outputs/segmentation_metadata: 영상별 자막 분할 판단 기록 JSON 폴더."""
        return self.path.parent.parent / 'outputs/segmentation_metadata'

    @contextmanager
    def connection(self):
        """새 SQLite 연결. 다른 연결이 쓰기 잠금을 잡고 있으면 최대 30초 기다린다."""
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            with db:
                yield db
        finally:
            db.close()

    def recover(self):
        """앱이 비정상 종료된 뒤 남은 처리 중 상태를 정리한다(서버 시작 때 한 번).

        체크포인트가 있거나 일시중지 중이던 것은 stopped(재시작 가능)로, 나머지 진행 중이던
        영상은 failed(재시도 필요)로, 진행 중이던 렌더는 failed 로 바꾼다. 순서가 중요하다.
        """
        with self.connection() as db:
            db.execute("UPDATE jobs SET state='stopped', error=NULL, finished=? WHERE state='stop_requested'",
                       (time.time(),))
            db.execute("""UPDATE jobs SET state='stopped',error=NULL,finished=? WHERE state='processing'
                       AND id IN (SELECT job_id FROM inference_checkpoints)""", (time.time(),))
            db.execute("""UPDATE jobs SET state='stopped',error=NULL,finished=? WHERE state='queued'
                       AND batch_id IN (SELECT batch_id FROM jobs WHERE state='stopped')""", (time.time(),))
            db.execute("""UPDATE batches SET state='stopped' WHERE state='running'
                       AND id IN (SELECT batch_id FROM jobs WHERE state='stopped')""")
            # 처리 중 영상이 없는 running 묶음(앞 묶음 차례를 기다리던 묶음 등)의 대기 영상은 시작 전이므로
            # 실패가 아니라 일시중지로 남겨 재시작만 누르면 되게 한다.
            db.execute("""UPDATE jobs SET state='stopped',error=NULL,finished=? WHERE state='queued'
                       AND batch_id IN (SELECT id FROM batches WHERE state='running')
                       AND batch_id NOT IN (SELECT batch_id FROM jobs WHERE state='processing')""", (time.time(),))
            db.execute("""UPDATE batches SET state='stopped' WHERE state='running'
                       AND id IN (SELECT batch_id FROM jobs WHERE state='stopped')""")
            db.execute("UPDATE batches SET state='stopped' WHERE state='stop_requested'")
            db.execute("UPDATE jobs SET state='failed', error=?, finished=? WHERE state IN ('processing','queued')",
                       ('앱 재시작으로 작업이 중단되었습니다. 재시도해주세요.', time.time()))
            db.execute("UPDATE batches SET state='interrupted' WHERE state='running'")
            db.execute("UPDATE renders SET state='failed',error=? WHERE state IN ('queued','rendering')",
                       ('앱 재시작으로 렌더링이 중단되었습니다. 다시 요청해주세요.',))
            # 꺼져 있던 시간은 소요 시간에 넣지 않는다.
            db.execute('UPDATE job_stage_times SET started=NULL WHERE started IS NOT NULL')

    def relocate_media(self, uploads, outputs):
        """작업 폴더(workspace)를 옮긴 뒤 옛 위치를 가리키는 영상·렌더 경로를 새 위치로 고친다(서버 시작 때 한 번).

        호출: main.lifespan (Store 생성 직후)
        입력: uploads·outputs - 지금 설정의 업로드·출력 폴더(settings.uploads·outputs)
        출력: 고친 행 수
        왜: jobs.path·renders.path 는 절대 경로라 DB 를 다른 폴더로 옮기면 옛 위치를 가리킨다. 그러면
            재시작('재시작할 원본 영상 파일이 없습니다')·작업 초기화(소유 경로 아님)·재생·렌더가 모두 막힌다.
        주의: 기록된 파일이 없고, 옛 경로의 끝부분(앱이 만든 폴더 구조)이 DB 의 ID·이름과 같으며, 새 위치에
              링크가 아닌 일반 파일이 있을 때만 바꾼다. 다른 곳의 파일을 추측해 연결하지 않는다.
        """
        uploads, outputs = Path(uploads).absolute(), Path(outputs).absolute()
        changed = 0
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            for job in db.execute('SELECT id,batch_id,name,path FROM jobs').fetchall():
                old = Path(job['path'])
                if old.is_file() or not SAFE_IDENTIFIER.fullmatch(job['id']):
                    continue
                grouped = (job['batch_id'], job['id'], job['name'])
                if old.parts[-3:] == grouped and SAFE_IDENTIFIER.fullmatch(job['batch_id']):
                    try:
                        validate_upload_name(job['name'])
                    except DomainError:
                        continue
                    target = uploads.joinpath(*grouped)
                else:
                    continue
                if _moved_file(target):
                    db.execute('UPDATE jobs SET path=? WHERE id=?', (str(target), job['id']))
                    changed += 1
            for render in db.execute('SELECT id,path FROM renders WHERE path IS NOT NULL').fetchall():
                old = Path(render['path'])
                if (old.is_file() or not SAFE_IDENTIFIER.fullmatch(render['id'])
                        or old.parts[-2:] != (render['id'], 'subtitled.mp4')):
                    continue
                target = outputs / render['id'] / 'subtitled.mp4'
                if _moved_file(target):
                    db.execute('UPDATE renders SET path=? WHERE id=?', (str(target), render['id']))
                    changed += 1
        if changed:
            logging.info('Relocated %s media paths to the current workspace', changed)
        return changed

    # -----------------------------------------------------------------------
    # 등록과 조회
    # -----------------------------------------------------------------------

    def register(self, entries, batch_id=None, max_files=200, *, new_batch_id=None):
        """업로드한 영상들을 jobs(waiting)로 등록하고 묶음 ID 를 돌려준다.

        입력: entries - [{'id', 'name', 'relative_path', 'path', 'digest', 'duration'(초)}]
              batch_id - 기존 draft 묶음에 추가할 때, new_batch_id - 새 묶음에 쓸 32자 16진 ID
              (업로드 파일을 이미 그 ID 폴더에 저장했기 때문에 호출자가 정한다)
        주의: 등록 후 이름의 자연 정렬 순서로 position 을 다시 매긴다(처리 순서 = 화면 순서).
        """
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
                db.execute('INSERT INTO batches (id,created,model,state) VALUES (?,?,NULL,?)',
                           (batch_id, time.time(), 'draft'))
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
        """묶음 안 영상의 position 을 (이름, 상대 경로, ID) 자연 정렬 순서로 다시 매긴다."""
        rows = db.execute('SELECT id,name,relative_path FROM jobs WHERE batch_id=?', (batch_id,)).fetchall()
        rows = sorted(rows, key=lambda row: (natural_key(row['name']), natural_key(row['relative_path']),
                                             row['id']))
        for position, row in enumerate(rows):
            db.execute('UPDATE jobs SET position=? WHERE id=?', (position, row['id']))

    def batches(self):
        """휴지통에 없는 묶음 목록(최신순). 화면 왼쪽 작업 목록, Worker 의 유휴 재개.

        모델 이력 파일이 깨진 묶음도 목록에는 남긴다(revision 없이). 그 묶음을 열 때 batch() 가 409 로 알린다.
        예전에는 파일 하나 때문에 목록 전체가 409 였고, Worker 의 유휴 재개도 멈췄다.
        """
        with self.connection() as db:
            waiting = _waiting_batch_ids(db)
            rows = db.execute('SELECT * FROM batches WHERE history_deleted_at IS NULL ORDER BY created DESC')
            items = []
            for row in rows:
                item = _without_history(row)
                item['waiting_turn'] = item['id'] in waiting
                try:
                    self._with_model_metadata(item)
                except DomainError:
                    pass
                items.append(item)
            return items

    def batch(self, batch_id):
        """묶음 상세: 영상 목록과 상태별 개수, 평균 진행률, 재시작 안내 문구.

        출력은 Worker.progress_snapshot 을 거쳐 GET /api/batches/{id} 와 SSE 로 화면에 간다.
        """
        with self.connection() as db:
            db.execute('BEGIN')
            ensure_batch_visible(db, batch_id)
            batch = db.execute('SELECT * FROM batches WHERE id=?', (batch_id,)).fetchone()
            if not batch:
                raise DomainError('작업 묶음을 찾을 수 없습니다.', 404)
            result = self._with_model_metadata(_without_history(batch))
            rows = db.execute('SELECT * FROM jobs WHERE batch_id=? ORDER BY position', (batch_id,)).fetchall()
            jobs = [self.public_job(dict(row)) for row in rows]
            result['jobs'] = jobs
            for state in ('completed', 'failed', 'stopped', 'stop_requested'):
                result[state] = sum(job['state'] == state for job in jobs)
            result['restart_policy'] = 'confirmed_decoder_windows'
            result['resume_from_checkpoint'] = True
            result['restart_notice'] = RESTART_NOTICE
            result['stop_notice'] = '일시중지되었습니다.' if result['state'] == 'stop_requested' else None
            result['progress'] = (sum(job['progress'] for job in jobs) / len(jobs)) if jobs else 0
            result['waiting_turn'] = batch_id in _waiting_batch_ids(db)
            return result

    def _with_model_metadata(self, item):
        """묶음·영상 사전의 model 을 화면 모델 ID 로 바꾸고 model_repo·model_revision 을 붙인다.

        입력: item - batches 또는 jobs 행 사전(model 에 저장소 이름이 들어 있다)
        출력: 같은 사전(제자리 수정). model='small'|'medium'|'turbo'|'unsupported'
        주의: DB 의 저장소 이름이 기준이다. 선택적인 revision 이력 파일이 새 PC 로 복사되지 않았어도
              그대로 동작한다. 이력 파일이 있는데 저장소가 다르거나 깨졌으면 409 로 막는다
              (다른 모델로 바꿔 끼우지 않는다).
        """
        if item.get('interval_seconds') is not None:
            item['segmentation_mode'] = 'time'  # 옛 숫자 설정은 DB 를 고치지 않고 읽을 때 바꾼다.
        if item.get('segmentation_mode') == 'sentence':
            item['segmentation_mode'] = 'auto'  # shortcut: 2026-11-02 삭제한 문장 분할 모드의 옛 행. 옛 DB 가 사라지면 지운다.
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
        metadata = self.model_metadata_dir / (item['id'] + '.json')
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
        """화면에 보낼 영상 사전. 서버 파일 경로(path)와 원본 해시(digest)는 빼고, 음성 파일 여부(audio_only)를 더한다."""
        public = {key: value for key, value in job.items() if key not in ('path', 'digest')}
        if 'name' in job:
            public['audio_only'] = is_audio_only(job['name'])
        return self._with_model_metadata(public)

    def job(self, job_id):
        """영상 행 전체(내부용, path 포함). 없으면 404."""
        with self.connection() as db:
            row = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if not row:
                raise DomainError('영상을 찾을 수 없습니다.', 404)
            return self._with_model_metadata(dict(row))

    def waveform_jobs(self):
        """파형을 미리 만들 영상 목록. 최근에 끝난 영상부터 준다(Waveforms.start_backfill)."""
        with self.connection() as db:
            rows = db.execute('SELECT id, path, digest, duration FROM jobs ORDER BY finished DESC').fetchall()
        return [dict(row) for row in rows]

    def segments(self, job_id):
        """지금 저장본의 자막 줄 목록(segment_edits.current_segments)."""
        with self.connection() as db:
            return current_segments(db, job_id)

    def download_name(self, job_id, extension):
        """내려받을 파일 이름(download_names.download_filename 규칙)."""
        from .download_names import download_filename
        with self.connection() as db:
            row = db.execute('SELECT j.*,b.created AS batch_created FROM jobs j '
                             'JOIN batches b ON b.id=j.batch_id WHERE j.id=?', (job_id,)).fetchone()
            if not row:
                raise DomainError('영상을 찾을 수 없습니다.', 404)
            return download_filename(dict(row), extension)

    def result(self, job_id):
        """검토 화면이 여는 영상 결과 전체(_result 참고)."""
        with self.connection() as db:
            db.execute('BEGIN')
            return self._result(db, job_id)

    def _result(self, db, job_id):
        """영상 결과를 한 트랜잭션 안에서 모은다.

        출력: {'job', 'segments'(지금 저장본), 'recognition_original'(분할 전 인식 원본),
               'original_segments'(인식 직후 자막 줄), 'structure_edited',
               auto·adaptive 분할이면 'segmentation_quality'·'segmentation_report' 추가}
              → GET /api/videos/{id}/subtitles, 저장 직후 PUT 응답
        """
        row = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        if not row:
            raise DomainError('영상을 찾을 수 없습니다.', 404)
        # ── 1. 원본·저장본 ──
        baseline = [dict(item) for item in db.execute(
            'SELECT * FROM segments WHERE job_id=? ORDER BY sequence', (job_id,))]
        segments = current_segments(db, job_id)
        original = db.execute('SELECT content FROM recognition_originals WHERE job_id=?', (job_id,)).fetchone()
        if original:
            recognition = json.loads(original['content'])
        else:
            recognition = [{'start': item['start'], 'end': item['end'], 'text': item['original_text']}
                           for item in baseline]
        result = {'job': self.public_job(dict(row)), 'segments': segments,
                  'recognition_original': recognition, 'original_segments': baseline,
                  'structure_edited': any('source_ids' in segment for segment in segments)}
        if row['segmentation_mode'] not in ADAPTIVE_MODES:
            return result

        # ── 2. 자동 분할 품질(지금 저장본 기준) ──
        from .subtitle_reflow import quality, fragmented_indices
        current = [dict(start=segment['start'], end=segment['end'], text=segment['saved_text'])
                   for segment in segments]
        measures = quality(current)
        measures['fragmented_cues'] = len(fragmented_indices(current))
        measures['needs_review'] = bool(measures['fragmented_cues'] or measures['long_over_8s']
                                        or measures['long_over_48chars'] or measures['high_reading_speed'])
        result['segmentation_quality'] = measures

        # ── 3. 처음 생성 때 남긴 분할 판단 기록(원본과 맞을 때만 보여 준다) ──
        audit = self.segmentation_metadata_dir / (job_id + '.json')
        try:
            from .adaptive_segmentation import source_digest
            details = json.loads(audit.read_text(encoding='utf-8'))
            original_kept = row['segmentation_timing'] in ('adaptive-original', 'auto-original')
            if (details.get('version') not in SEGMENTATION_AUDIT_VERSIONS
                    or details.get('source_digest') != source_digest(recognition)
                    or (original_kept and details.get('applied'))):
                raise ValueError('Segmentation audit mismatch')
            result['segmentation_report'] = {**details, 'basis_revision': 0, 'scope': 'initial_generation'}
        except (OSError, ValueError, TypeError, AttributeError):
            result['segmentation_report'] = {'status': 'unavailable', 'viewing_quality': 'unverified'}
        return result

    # -----------------------------------------------------------------------
    # 생성 시작·재시도·중지·재시작 (HTTP 요청 스레드)
    # -----------------------------------------------------------------------

    def start(self, batch_id, model, interval_seconds=None, model_identity=None, segmentation_mode=None,
              *, subtitles_only=False, skip_summary=False):
        """draft 묶음을 running 으로, 영상들을 queued 로 바꾼다.

        다른 묶음이 처리 중이어도 거절하지 않는다(사용자 지시 2026-11-09). 단일 Worker 가 시작한 순서대로
        처리하므로 이 묶음은 앞 묶음이 끝날 때까지 기다린다(waiting_turn). 순서는 queued_at 에 남긴다.

        입력: model - 화면 모델 ID, interval_seconds - '시간 간격' 분할 간격(초) 또는 None,
              model_identity - Settings.model_identity() 결과(저장소·revision). 있으면 jobs.model 에
              저장소 이름을 쓰고, 묶음·영상마다 outputs/model_metadata/<ID>.json 에 이력을 남긴다.
              subtitles_only - 참이면 complete() 가 목차·요약 요청을 남기지 않는다.
              skip_summary - 참이면 complete() 가 목차 요청만 남기고 요약 요청은 남기지 않는다.
        실패: draft 가 아니면 409, 영상이 없으면 400.
        """
        try:
            segmentation_mode = validate_mode(interval_seconds, segmentation_mode)
        except ValueError:
            raise DomainError('자막 분할 모드와 시간 설정이 일치하지 않습니다.') from None
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            ensure_batch_visible(db, batch_id)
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
                self._write_model_metadata(db, batch_id, model_identity)
            db.execute("UPDATE jobs SET model=?,interval_seconds=?,segmentation_mode=?,state='queued' "
                       'WHERE batch_id=?', (stored_model, interval_seconds, segmentation_mode, batch_id))
            db.execute("UPDATE batches SET model=?,interval_seconds=?,segmentation_mode=?,subtitles_only=?,"
                       "skip_summary=?,state='running',queued_at=? WHERE id=?",
                       (stored_model, interval_seconds, segmentation_mode, int(subtitles_only), int(skip_summary),
                        time.time(), batch_id))

    def _write_model_metadata(self, db, batch_id, model_identity):
        """묶음과 그 영상마다 모델 이력 JSON 을 쓴다(atomic_write_bytes: 임시 파일에 쓰고 fsync 뒤 바꿔치기).

        주의: start() 의 트랜잭션 안에서 부른다. 쓰기에 실패하면 예외가 트랜잭션을 롤백한다.
              fsync 를 하지 않으면 정전 때 빈 파일이 남아 그 묶음이 '모델 이력 파일이 손상'으로 막혔다.
        """
        folder = self.model_metadata_dir
        folder.mkdir(parents=True, exist_ok=True)
        content = json.dumps(model_identity, ensure_ascii=False, indent=2).encode('utf-8')
        ids = [batch_id] + [row['id'] for row in db.execute('SELECT id FROM jobs WHERE batch_id=?', (batch_id,))]
        for identifier in ids:
            atomic_write_bytes(folder / (identifier + '.json'), lambda file: file.write(content))

    def retry(self, job_id, discard_checkpoint=False):
        """실패한 영상 하나를 queued 로 되돌리고 그 묶음을 running 으로 바꾼다.

        다른 묶음이 처리 중이어도 받는다(사용자 지시, 2026-11-09).
          - 끝난 묶음(partial·failed 등)이면 queued_at 을 지금으로 해 맨 뒤에 줄을 선다(waiting_turn).
          - 이미 running 인 묶음(처리 중·대기 중)이면 자리를 그대로 두고, Worker 가 그 묶음의 남은 영상 뒤에
            이 영상을 처리한다(batch() 가 finish_batch(keep_queued=True) 로 한 번 더 돈다).
        실패: 실패 상태가 아님·인식 원본이 이미 있음·묶음이 일시중지 처리 중·작업 초기화 중이면 409.
        """
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            ensure_job_visible(db, job_id)
            job = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if not job or job['state'] != 'failed':
                raise DomainError('실패한 작업만 재시도할 수 있습니다.', 409)
            batch_state = db.execute('SELECT state FROM batches WHERE id=?', (job['batch_id'],)).fetchone()['state']
            # 일시중지 정리 중에 되돌리면 finish_batch 가 그 영상을 남은 영상으로 보고 묶음 상태가 꼬인다.
            if batch_state == 'stop_requested':
                raise DomainError('일시중지를 정리하는 중입니다. 끝난 뒤 재시도해주세요.', 409)
            # 초기화가 실패(reset_failed)한 묶음을 running 으로 돌리면 옮기던 파일이 다시 생겨 초기화를 끝낼 수 없다.
            if _is_resetting(db, job['batch_id']):
                raise DomainError('작업 초기화 중에는 재시도할 수 없습니다.', 409)
            if db.execute('SELECT 1 FROM recognition_originals WHERE job_id=?', (job_id,)).fetchone():
                raise DomainError('보존된 인식 원본이 있어 재시도를 차단했습니다.', 409)
            if discard_checkpoint:
                db.execute('DELETE FROM inference_checkpoints WHERE job_id=?', (job_id,))
                stage_times.reset(db, job_id)
            db.execute("UPDATE jobs SET state='queued',processed=0,progress=0,error=NULL,started=NULL,"
                       'finished=NULL WHERE id=?', (job_id,))
            if batch_state != 'running':
                db.execute("UPDATE batches SET state='running',queued_at=? WHERE id=?", (time.time(), job['batch_id']))
            return self._with_model_metadata(dict(job))

    def update_job(self, job_id, **fields):
        """Worker 가 진행률 등을 갱신한다. 허용한 열만 바꿀 수 있다(SQL 열 이름 주입 방지)."""
        allowed = {'state', 'processed', 'progress', 'error', 'started', 'finished'}
        if not fields.keys() <= allowed:
            raise ValueError('invalid job field')
        with self.connection() as db:
            db.execute('UPDATE jobs SET ' + ','.join(key + '=?' for key in fields) + ' WHERE id=?',
                       (*fields.values(), job_id))

    def request_stop(self, batch_id):
        """일시중지 요청. 대기 영상은 바로 stopped, 처리 중 영상은 stop_requested 로 바꾼다.

        출력: 상태를 바꿨으면 True, 이미 멈췄거나 끝난 묶음이면 False(같은 요청을 두 번 눌러도 안전)
        묶음 상태: 처리 중 영상이나 진행 중 목차·요약이 있으면 stop_requested(멈추기를 기다림),
                   멈춘 영상·대기 중 목차·요약만 있으면 stopped, 아무것도 없으면 완료 상태로 계산한다.
        주의: finish_batch 와 상태 계산이 다르다(이쪽은 진행 중인 목차·요약도 기다린다).
        """
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            batch = db.execute('SELECT state FROM batches WHERE id=?', (batch_id,)).fetchone()
            if not batch:
                raise DomainError('작업 묶음을 찾을 수 없습니다.', 404)
            if batch['state'] in STOP_IGNORED_BATCH_STATES:
                return False
            if batch['state'] != 'running':
                raise DomainError('시작한 작업만 일시중지할 수 있습니다.', 409)
            now = time.time()
            db.execute("UPDATE jobs SET state='stopped',finished=?,error=NULL WHERE batch_id=? AND state='queued'",
                       (now, batch_id))
            db.execute("UPDATE jobs SET state='stop_requested' WHERE batch_id=? AND state='processing'",
                       (batch_id,))
            pending = db.execute("SELECT 1 FROM jobs WHERE batch_id=? AND state='stop_requested'",
                                 (batch_id,)).fetchone()
            stopped = db.execute("SELECT 1 FROM jobs WHERE batch_id=? AND state='stopped'",
                                 (batch_id,)).fetchone()
            derived = self._derived_pending(db, batch_id)
            if pending or stopped or derived:
                state = 'stop_requested' if pending or 'running' in derived else 'stopped'
            else:
                states = [row['state'] for row in db.execute('SELECT state FROM jobs WHERE batch_id=?', (batch_id,))]
                state = _finished_state(states)
            _set_batch_state(db, batch_id, state)
            return True

    def change_output_stage(self, batch_id, output_stage):
        """일시중지된(stopped) 묶음의 생성 범위를 바꾼다(늘리기는 언제나, 줄이기는 빠지는 단계를 아무도 시작하지 않았을 때).

        호출: POST /api/batches/{id}/output-stage (upload_routes, control 잠금 안)
        입력: output_stage - 'subtitles' | 'chapters' | 'summary' (output_stage.OUTPUT_STAGE_LEVELS)
        처리: 한 BEGIN IMMEDIATE 트랜잭션에서 상태 확인 → 줄이기 검사·시작 전 요청 취소 → 늘리기 요청 등록 →
              범위 열 저장 → 남은 일(멈춘 영상·대기 요청)이 없으면 묶음을 끝난 상태로 바꾼다. 실패하면 전부 되돌린다.
        왜 stopped 만: Worker 와 목차·요약 서비스는 stopped 묶음을 실행하지 않는다(_RUNNABLE_JOB·execute 의 claim).
              그래서 이 트랜잭션과 실행이 엇갈리지 않는다. 처리 중·일시중지 처리 중·끝난 묶음은 409 다.
        왜 끝난 상태로 바꾸나: 줄인 뒤 남은 일이 없으면 restart 가 '재시작할 중지 영상이 없습니다'로 거절해
              묶음이 일시중지에 영원히 남는다(request_stop 이 남은 일이 없을 때 고르는 상태와 같은 계산).
        실패: 없는 묶음 404, 휴지통 410, stopped 아님 409, 빠지는 단계를 시작한 영상이 있음 409, 모르는 값 ValueError.
        """
        from .output_stage import OUTPUT_STAGE_LEVELS, cancel_unstarted, level_of, refuse_started, register_added
        target = OUTPUT_STAGE_LEVELS.get(output_stage)
        if target is None:
            raise ValueError(f'unknown output stage: {output_stage!r}')
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            ensure_batch_visible(db, batch_id)
            batch = db.execute('SELECT state,subtitles_only,skip_summary FROM batches WHERE id=?', (batch_id,)).fetchone()
            if batch['state'] != 'stopped':
                raise DomainError('생성 범위는 일시중지된 작업에서만 바꿀 수 있습니다. 일시중지가 끝난 뒤 다시 시도해주세요.', 409)
            current = level_of(batch)
            if target == current:
                return
            tables = {row['name'] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            started = refuse_started(db, batch_id, current, target, tables)
            if started:
                raise DomainError(f'이미 {started} 단계를 시작했거나 마친 영상이 있어 범위를 줄일 수 없습니다. '
                                  '범위를 늘리는 것은 가능합니다.', 409)
            cancel_unstarted(db, batch_id, current, target, tables)
            analysis_token = self.analysis_registration() if self.analysis_registration else None
            summary_token = self.summary_registration() if self.summary_registration else None
            register_added(db, batch_id, current, target, tables, analysis_token, summary_token)
            db.execute('UPDATE batches SET subtitles_only=?,skip_summary=? WHERE id=?',
                       (int(target == 1), int(target == 2), batch_id))
            states = [row['state'] for row in db.execute('SELECT state FROM jobs WHERE batch_id=?', (batch_id,))]
            unfinished = PAUSED_JOB_STATES + UNFINISHED_JOB_STATES
            if not any(state in unfinished for state in states) and not self._derived_pending(db, batch_id):
                _set_batch_state(db, batch_id, _finished_state(states))

    def restart(self, batch_id, discard_checkpoints=()):
        """일시중지된(stopped) 묶음의 멈춘 영상을 queued 로 되돌리고 running 으로 바꾼다.

        입력: discard_checkpoints - 체크포인트를 버리고 처음부터 할 영상 ID(사용자 확인을 받은 것)
        출력: True, 이미 running 이면 False(같은 재시작이 두 번 큐에 들어가지 않게)
        다른 묶음이 처리 중이면 start() 처럼 그 뒤에 줄을 선다(queued_at 을 지금 시각으로 바꾼다).
        실패: 원본 영상 파일이 없거나, 멈춘 영상에 이미 인식 원본이 있으면 409(덮어쓰지 않는다).
        """
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            ensure_batch_visible(db, batch_id)
            batch = db.execute('SELECT state FROM batches WHERE id=?', (batch_id,)).fetchone()
            if not batch:
                raise DomainError('작업 묶음을 찾을 수 없습니다.', 404)
            if batch['state'] == 'running':
                return False
            if batch['state'] != 'stopped':
                raise DomainError('중지 완료된 작업만 재시작할 수 있습니다. 중지 요청 중이면 기다려주세요.', 409)
            jobs = db.execute("SELECT id,path FROM jobs WHERE batch_id=? AND state='stopped'", (batch_id,)).fetchall()
            if not jobs and not self._derived_pending(db, batch_id):
                raise DomainError('재시작할 중지 영상이 없습니다.', 409)
            for job in jobs:
                if not Path(job['path']).is_file():
                    raise DomainError('재시작할 원본 영상 파일이 없습니다. 원본 입력 파일을 확인해주세요.', 409)
                if (db.execute('SELECT 1 FROM recognition_originals WHERE job_id=?', (job['id'],)).fetchone()
                        or db.execute('SELECT 1 FROM segments WHERE job_id=?', (job['id'],)).fetchone()):
                    raise DomainError('중지 영상에 기존 원본 결과가 있어 덮어쓰지 않았습니다. 작업 상태를 확인해주세요.', 409)
            stopped_ids = {job['id'] for job in jobs}
            for identifier in discard_checkpoints:
                if identifier not in stopped_ids:
                    raise DomainError('체크포인트 초기화 대상이 다릅니다.', 409)
                db.execute('DELETE FROM inference_checkpoints WHERE job_id=?', (identifier,))
                stage_times.reset(db, identifier)
            db.execute("UPDATE jobs SET state='queued',processed=0,progress=0,error=NULL,started=NULL,"
                       "finished=NULL WHERE batch_id=? AND state='stopped'", (batch_id,))
            db.execute("UPDATE batches SET state='running',queued_at=? WHERE id=?", (time.time(), batch_id))
            return True

    # -----------------------------------------------------------------------
    # Worker 쪽 상태 전이 (단일 Worker 스레드)
    # -----------------------------------------------------------------------

    def claim_job(self, job_id):
        """queued 영상을 processing 으로 가져온다. 묶음이 running 이 아니면(중지됨 등) False."""
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            changed = db.execute("""UPDATE jobs SET state='processing',started=?,error=NULL
                WHERE id=? AND state='queued' AND batch_id IN (SELECT id FROM batches WHERE state='running')""",
                                 (time.time(), job_id)).rowcount
            return bool(changed)

    def acknowledge_stop(self, job_id):
        """Worker 가 인식을 실제로 멈춘 뒤 stop_requested → stopped 로 확정한다."""
        with self.connection() as db:
            db.execute("UPDATE jobs SET state='stopped',finished=?,error=NULL WHERE id=? AND state='stop_requested'",
                       (time.time(), job_id))

    def fail_job(self, job_id, message):
        """영상을 failed 로 바꾸고 화면에 보일 오류 문구를 남긴다."""
        with self.connection() as db:
            # 경합한 일시중지 요청은 Worker 가 정리를 마친 뒤 acknowledge_stop 으로 확정한다.
            db.execute("""UPDATE jobs SET state='failed',error=?,finished=?
                WHERE id=? AND state IN ('processing','queued')""", (message, time.time(), job_id))

    def complete(self, job_id, segments):
        """음성 인식이 끝난 영상의 자막을 처음으로 저장한다.

        호출: Worker (STT 가 끝난 직후, 단일 Worker 스레드)
        입력: segments - [{'start': 초, 'end': 초, 'text': str, 'words': [...]}] 원본 인식 결과
        출력: recognition_originals(분할 전 원본)·segments(분할된 자막 줄) 행, jobs.state='completed'
              → 검토 화면 GET /api/videos/{id}/subtitles 에 나타난다.
              같은 트랜잭션에서 목차·요약 요청을 남기고 인식 체크포인트를 지운다.
        왜:  원본은 트리거로 수정·삭제가 막혀 있어 나중에 '원본 비교'의 기준이 된다.
        주의:
          - 일시중지 요청이 경합할 수 있어 트랜잭션 안에서 상태를 다시 확인하고 JobStopped 를 던진다.
          - auto·adaptive 분할은 판단 기록(outputs/segmentation_metadata/<ID>.json)을 함께 남겨야
            분할 결과를 쓴다. 이 영상의 자막이 없음을 쓰기 잠금 안에서 확인한 뒤 쓰므로, 이미 있는 기록은
            롤백된 이전 시도가 남긴 것이라 덮어쓴다(예전에는 덮어쓰지 않아 그 영상은 다시 해도 원구간이었다).
            기록을 남기지 못하면(OSError·TypeError·ValueError) 분할하지 않은 원구간을 저장하고
            segmentation_note 로 사용자에게 알린다.
        """
        job = self.job(job_id)
        validate_generated_segments(segments, job['duration'])
        if job['state'] in PAUSED_JOB_STATES:
            raise JobStopped()
        # ── 1. 자막 분할 (트랜잭션 밖: 오래 걸릴 수 있다) ──
        mode = 'time' if job['interval_seconds'] is not None else job.get('segmentation_mode', 'auto')
        audit = {}
        canonical, timing, note = prepare_generated_segments(
            segments, job['interval_seconds'], mode, duration=job['duration'],
            report=audit, segmenter=segment_subtitles)
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            # ── 2. 잠금을 잡은 뒤 상태·기존 결과 재확인 ──
            state = db.execute('SELECT state FROM jobs WHERE id=?', (job_id,)).fetchone()
            validate_generated_segments(canonical, job['duration'])
            if state and state['state'] in PAUSED_JOB_STATES:
                raise JobStopped()
            if db.execute('SELECT 1 FROM segments WHERE job_id=?', (job_id,)).fetchone():
                raise DomainError('기존 원본 자막을 덮어쓸 수 없습니다.', 409)
            # ── 3. 분할 판단 기록 (실패하면 원구간으로 되돌림) ──
            if mode in ADAPTIVE_MODES:
                target = self.segmentation_metadata_dir / (job_id + '.json')
                partial = target.with_suffix('.' + uuid.uuid4().hex + '.tmp')
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    partial.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding='utf-8')
                    # 위에서 이 영상의 자막이 없음을 확인했다. 남아 있는 기록은 실패한 이전 저장의 것이다.
                    partial.replace(target)
                except (OSError, TypeError, ValueError):
                    # 판단 기록이 없는 변환 결과는 받아들이지 않는다.
                    canonical, timing = segments, mode + '-original'
                    note = '분할 판단 내역을 보존하지 못해 원구간을 유지했습니다. 자막 구간을 확인해주세요.'
                finally:
                    try:
                        if partial.exists():
                            partial.unlink()
                    except OSError:
                        pass
            # ── 4. 원본·자막 줄 저장, 완료 표시 ──
            db.execute('INSERT INTO recognition_originals VALUES (?,?)',
                       (job_id, json.dumps(segments, ensure_ascii=False)))
            for sequence, segment in enumerate(canonical, 1):
                db.execute('INSERT INTO segments VALUES (?,?,?,?,?,?,?)',
                           (uuid.uuid4().hex, job_id, sequence, segment['start'], segment['end'],
                            segment['text'], segment['text']))
            db.execute("UPDATE jobs SET state='completed',progress=1,processed=duration,finished=?,error=NULL,"
                       'segmentation_timing=?,segmentation_note=? WHERE id=?',
                       (time.time(), timing, note, job_id))
            # ── 5. 목차·요약 요청 등록(자막만 생성하면 둘 다, 목차까지만이면 요약을 건너뜀), 체크포인트 삭제 ──
            scope = db.execute('SELECT subtitles_only,skip_summary FROM batches WHERE id=?',
                               (job['batch_id'],)).fetchone()
            if self.analysis_registration and not scope['subtitles_only']:
                from .analysis_requests import register_source
                register_source(db, job_id, self.analysis_registration())
            if self.summary_registration and not scope['subtitles_only'] and not scope['skip_summary']:
                from .summary_service import register
                register(db, job_id, self.summary_registration())
            db.execute('DELETE FROM inference_checkpoints WHERE job_id=?', (job_id,))

    def finish_batch(self, batch_id, keep_queued=False):
        """Worker 가 묶음의 마지막 영상을 처리한 뒤 묶음 상태를 정한다.

        keep_queued: Worker 가 영상을 끝까지 돈 뒤 부를 때 True. 그사이 재시도로 되돌린 queued 영상이 있으면
                     묶음을 running 으로 두고 False 를 돌려준다(Worker 가 한 번 더 돈다). 같은 쓰기 잠금 안에서
                     확인하므로 재시도와 엇갈려도 그 영상이 interrupted 로 남지 않는다.
        출력: 상태를 정했으면 True.

        우선순위: 일시중지 요청 영상 있음 → stop_requested
                  멈춘 영상 있음 → stopped
                  묶음이 일시중지 중이고 목차·요약이 남음 → stopped
                  대기·처리 중 영상이 남음 → interrupted
                  그 밖 → completed / failed(전부 실패) / partial(일부 실패)
        주의: request_stop 과 계산이 다르다. 여기서는 진행 중인 목차·요약이 있어도 stop_requested 로
              두지 않는다(Worker 가 이미 그 묶음을 떠났기 때문).
        """
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            rows = db.execute('SELECT state FROM jobs WHERE batch_id=?', (batch_id,)).fetchall()
            states = [row['state'] for row in rows]
            batch_state = db.execute('SELECT state FROM batches WHERE id=?', (batch_id,)).fetchone()['state']
            paused = batch_state in PAUSED_BATCH_STATES
            if keep_queued and batch_state == 'running' and 'queued' in states:
                return False
            if 'stop_requested' in states:
                state = 'stop_requested'
            elif 'stopped' in states:
                state = 'stopped'
            elif paused and self._derived_pending(db, batch_id):
                state = 'stopped'
            elif any(job_state in UNFINISHED_JOB_STATES for job_state in states):
                state = 'interrupted'
            else:
                state = _finished_state(states)
            _set_batch_state(db, batch_id, state)
            return True

    @staticmethod
    def _derived_pending(db, batch_id):
        """묶음 영상들의 끝나지 않은 목차·요약 요청 상태 목록(['pending', 'running', ...]).

        목차·요약 테이블이 아직 없으면 빈 목록이다. 자막만 다루는 Store 계약은 그대로다.
        """
        tables = {row['name'] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        states = []
        for table in DERIVED_TABLES:
            if table in tables:
                states.extend(row['state'] for row in db.execute(
                    f'SELECT r.state FROM {table} r JOIN jobs j ON j.id=r.job_id '
                    f'WHERE j.batch_id=? AND r.state IN {DERIVED_PENDING_STATES}', (batch_id,)))
        return states

    # -----------------------------------------------------------------------
    # 사용자 저장·미리보기
    # -----------------------------------------------------------------------

    def save(self, job_id, revision, changes, segments=None):
        """검토 화면의 저장. 새 revision 스냅숏을 쌓고 갱신된 결과 전체를 돌려준다.

        입력: revision - 화면이 불러온 저장 버전(다르면 409), changes - [{'id', 'text'}] 텍스트 변경,
              segments - 구조 편집 전체 초안(나누기·합치기·시간 조정). changes 와 함께 보낼 수 없다.
        저장 방식:
          - 구조 초안이 있으면 normalize_structure 로 검사한 초안을 그대로 스냅숏으로 쓴다
          - 이미 구조 편집된 영상은 지금 줄 목록에 텍스트 변경만 덮어 스냅숏으로 쓴다
          - 구조 편집이 없으면 segments.saved_text 를 고치고 그 행들을 스냅숏으로 쓴다
        """
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            ensure_job_visible(db, job_id)
            job = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if not job or job['state'] != 'completed':
                raise DomainError('완료된 자막만 수정할 수 있습니다.', 409)
            if _is_resetting(db, job['batch_id']):
                raise DomainError('작업 초기화 중에는 저장할 수 없습니다.', 409)
            if revision != job['revision']:
                raise DomainError('다른 화면에서 저장되었습니다. 최신 결과를 다시 불러와주세요.', 409)
            rows = current_segments(db, job_id)
            normalized = normalize_changes(rows, changes)
            if segments is not None and changes:
                raise DomainError('구조 초안과 텍스트 변경 요청을 동시에 보낼 수 없습니다.')
            if segments is not None:
                snapshot = normalize_structure(db, job, segments)
            elif any('source_ids' in row for row in rows):
                snapshot = [{**row, 'saved_text': normalized.get(row['id'], row['saved_text'])} for row in rows]
            else:
                for segment_id, text in normalized.items():
                    db.execute('UPDATE segments SET saved_text=? WHERE id=? AND job_id=?',
                               (text, segment_id, job_id))
                snapshot = [dict(row) for row in db.execute(
                    'SELECT * FROM segments WHERE job_id=? ORDER BY sequence', (job_id,))]
            new_revision = revision + 1
            db.execute('INSERT INTO revisions VALUES (?,?,?,?)',
                       (job_id, new_revision, time.time(), json.dumps(snapshot, ensure_ascii=False)))
            db.execute('UPDATE jobs SET revision=? WHERE id=?', (new_revision, job_id))
            response = self._result(db, job_id)
        return response

    def preview(self, job_id, revision, changes, segments=None):
        """저장본에 화면 초안을 잠깐 덮어 본 자막 줄 목록. 아무것도 저장하지 않는다.

        파일 형식 문자열도 초안도 남기지 않으며, 다운로드는 언제나 저장본을 쓴다.
        """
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

    # -----------------------------------------------------------------------
    # 자막 입힌 MP4 렌더
    # -----------------------------------------------------------------------

    def create_render(self, job_id, revision):
        """저장본 revision 의 MP4 렌더 작업을 만든다.

        출력: (렌더 행, SRT 바이트). 같은 revision 의 진행 중 렌더나 파일이 남은 완료 렌더가 있으면
              (그 행, None) 을 돌려주고 새로 만들지 않는다. 완료인데 파일이 없으면 그 행을 failed 로 바꾼다.
              SRT 가 있으면 호출자(video_routes.render)가 Worker 큐에 넣는다.
        """
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            ensure_job_visible(db, job_id)
            job = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if not job or job['state'] != 'completed' or revision != job['revision']:
                raise DomainError('최신 저장본을 불러온 뒤 렌더링해주세요.', 409)
            if is_audio_only(job['name']):
                raise DomainError(AUDIO_RENDER_MESSAGE, 409)
            if _is_resetting(db, job['batch_id']):
                raise DomainError('작업 초기화 중에는 렌더링할 수 없습니다.', 409)
            existing = db.execute(f'SELECT * FROM renders WHERE job_id=? AND revision=? '
                                  f'AND state IN {REUSABLE_RENDER_STATES} ORDER BY created DESC',
                                  (job_id, revision)).fetchall()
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
            render_id = uuid.uuid4().hex
            db.execute("INSERT INTO renders VALUES (?,?,?,'queued',NULL,NULL,?)",
                       (render_id, job_id, revision, time.time()))
            rows = current_segments(db, job_id)
            render = dict(db.execute('SELECT * FROM renders WHERE id=?', (render_id,)).fetchone())
            return render, export_text(rows, 'srt')

    def render(self, render_id):
        """렌더 행(내부용, path 포함). 없으면 404."""
        with self.connection() as db:
            row = db.execute('SELECT * FROM renders WHERE id=?', (render_id,)).fetchone()
            if not row:
                raise DomainError('렌더링 작업을 찾을 수 없습니다.', 404)
            return dict(row)

    def update_render(self, render_id, state, path=None, error=None):
        """Worker 가 렌더 상태·결과 경로·오류를 기록한다."""
        with self.connection() as db:
            db.execute('UPDATE renders SET state=?,path=?,error=? WHERE id=?',
                       (state, str(path) if path else None, error, render_id))


# ---------------------------------------------------------------------------
# 내부 보조 함수
# ---------------------------------------------------------------------------

def _without_history(row):
    """batches 행을 사전으로 바꾸면서 history_deleted_at 은 뺀다(화면에 보내지 않는 열)."""
    return {key: row[key] for key in row.keys() if key != 'history_deleted_at'}


def _waiting_batch_ids(db):
    """앞 묶음이 끝나기를 기다리는 running 묶음 ID 집합(화면의 '대기 중' 표시).

    기준: 처리 중 영상이 없고, 먼저 시작한(queued_at 이 작은) 처리 중 묶음이 있다.
    주의: Worker 는 시작 순서대로 묶음을 처리한다. 앞 묶음이 목차 모델 대기 등으로 멈춰 뒤 묶음 영상을
          처리하는 동안에는 뒤 묶음에 처리 중 영상이 있으므로 대기로 보이지 않는다.
    """
    rows = db.execute(f"""SELECT b.id, b.state, COALESCE(b.queued_at, 0) AS queued_at,
        EXISTS(SELECT 1 FROM jobs j WHERE j.batch_id=b.id AND j.state IN ('processing','stop_requested')) AS busy
        FROM batches b WHERE b.state IN {ACTIVE_BATCH_STATES}""").fetchall()
    return {row['id'] for row in rows if row['state'] == 'running' and not row['busy']
            and any(other['queued_at'] < row['queued_at'] for other in rows)}


def _is_resetting(db, batch_id):
    """묶음이 작업 초기화 중(resetting·reset_failed)이면 True."""
    return db.execute(f'SELECT 1 FROM batches WHERE id=? AND state IN {RESETTING_BATCH_STATES}',
                      (batch_id,)).fetchone() is not None


def _finished_state(job_states):
    """모든 영상이 끝난 묶음의 상태: 실패 없음 completed, 전부 실패 failed, 일부 실패 partial."""
    failed = job_states.count('failed')
    if not failed:
        return 'completed'
    if failed == len(job_states):
        return 'failed'
    return 'partial'


def _set_batch_state(db, batch_id, state):
    """묶음 상태를 바꾼다. 작업 초기화 중인 묶음은 건드리지 않는다."""
    db.execute(f'UPDATE batches SET state=? WHERE id=? AND state NOT IN {RESETTING_BATCH_STATES}',
               (state, batch_id))


def _moved_file(path):
    """relocate_media 의 새 위치 확인: 링크·정션을 거치지 않는 일반 파일이면 True(reset_jobs 소유 검사와 같은 기준)."""
    return path.is_file() and not is_link(path) and path.resolve() == path
