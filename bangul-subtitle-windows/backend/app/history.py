"""
history.py - 작업 기록 관리(휴지통으로 옮기기·복원)와 "숨긴 묶음" 접근 차단.

전체 흐름에서의 위치:
  화면의 '기록 관리'(frontend/history.js) → GET/POST /api/history → History.items / change
  다른 모듈은 ensure_batch_visible / ensure_job_visible 로 휴지통의 묶음·영상 접근을 막는다
  (Store.batch·register·start·save, video_routes.clip_retry 등).

원칙:
  1. 휴지통으로 옮기기는 되돌릴 수 있다. batches.history_deleted_at 에 시각을 적을 뿐이고,
     영상·원본 자막·결과·파일은 지우지 않는다. 복원하면 NULL 로 되돌린다.
     디스크를 비우려면 휴지통에서 '영구 삭제'(purge)한다. 이것은 되돌릴 수 없고 reset_jobs 가 지운다.
  2. 처리·생성·다운로드가 진행 중이거나 대기 중인 묶음은 휴지통으로 옮길 수 없다(busy).
     busy 는 DB 상태(History.busy)와 메모리 상태(runtime_busy: ZIP 작업·구간 재인식)를 합친다.
     단, 일시중지(stopped)된 묶음의 대기 목차·요약은 busy 가 아니다. 일시중지가 남은 단계를 대기로
     남기므로, 그것까지 막으면 일시중지한 작업을 영영 정리할 수 없다(복원 후 재시작하면 이어서 처리된다).
  3. 변경은 BEGIN IMMEDIATE 안에서 busy 를 다시 계산한 뒤 한 번에 적용한다(검사와 쓰기 사이 경합 차단).

의존: errors.DomainError, pydantic(요청 본문 모델), store_schema.table_names, states(상태 묶음),
      store.waiting_batch_ids(History.items 안에서 늦게 import. store 가 이 파일을 먼저 import 하므로
      위에서 import 하면 순환 import 가 된다)
  이 파일을 쓰는 모듈:
    main               - register_history_routes(라우트 등록), History.busy·runtime_busy(/api/config 의 busy)
    store              - ensure_batch_visible·ensure_job_visible(등록·시작·저장·렌더·재시도 등)
    video_routes·analysis_service·summary_service·analysis_overview·dictionary_learning - ensure_job_visible
    batch_download     - ensure_batch_visible
    reset_jobs         - ensure_batch_visible·validate_batch_ids·History.busy(영구 삭제 전 검사)
"""
# 표준 라이브러리: 휴지통으로 옮긴 시각(UNIX 초), 요청 본문의 고정 값 타입
import time
from typing import Literal

# pydantic: FastAPI 가 요청 JSON 을 검사·변환할 때 쓰는 모델 라이브러리. HistoryChange 본문 검사에 쓴다.
from pydantic import BaseModel, ConfigDict, Field

from .errors import DomainError                 # 화면용 오류(상태 코드 포함)
from .store_schema import table_names           # 목차·요약·문제 표가 아직 없을 수 있어 먼저 확인한다
# 진행 중으로 볼 묶음·영상·렌더·목차/요약/문제 상태와 그 표 이름(states.py 가 단일 출처)
from .states import (BUSY_BATCH_STATES, BUSY_JOB_STATES, BUSY_RENDER_STATES, DERIVED_PENDING_STATES,
                     DERIVED_TABLES)

# 한 번에 정리할 수 있는 묶음 수 상한과 묶음 ID 최대 길이(비정상 요청 방어선).
MAX_CHANGE_IDS = 10000
MAX_BATCH_ID_LENGTH = 128


# ---------------------------------------------------------------------------
# 휴지통 묶음 접근 차단 (다른 모듈이 쓰는 공개 함수)
# ---------------------------------------------------------------------------

def ensure_batch_visible(db, batch_id):
    """묶음이 있고 휴지통에 있지 않은지 확인한다. 없으면 404, 휴지통이면 410.

    호출: Store(register·batch·start·change_output_stage·restart), reset_jobs.manifest, batch_download, ensure_job_visible
    입력: db - 호출자의 연결(트랜잭션 안에서 읽기만 한다), batch_id - 묶음 ID
    출력: 없음. 통과하면 그냥 돌아간다.
    """
    row = db.execute('SELECT history_deleted_at FROM batches WHERE id=?', (batch_id,)).fetchone()
    if not row:
        raise DomainError('작업 기록을 찾을 수 없습니다.', 404)
    if row['history_deleted_at'] is not None:
        raise DomainError('휴지통에 있는 작업입니다. 기록 관리에서 복원한 뒤 사용해주세요.', 410)


def ensure_job_visible(db, job_id):
    """영상이 있고 그 영상의 묶음이 휴지통에 있지 않은지 확인한다. 없는 영상 404, 휴지통 묶음 410.

    호출: Store(retry·save·create_render), video_routes, analysis_service·summary_service(요청 등록),
          analysis_overview, dictionary_learning
    """
    row = db.execute('SELECT batch_id FROM jobs WHERE id=?', (job_id,)).fetchone()
    if not row:
        raise DomainError('영상을 찾을 수 없습니다.', 404)
    ensure_batch_visible(db, row['batch_id'])


# ---------------------------------------------------------------------------
# 요청 모델과 기록 관리
# ---------------------------------------------------------------------------

def validate_batch_ids(ids):
    """기록 관리 요청의 묶음 ID 목록 검사(개수·중복·길이). 이상하면 400.

    호출: History.change(휴지통 이동·복원), reset_jobs.ResetJobs.purge(영구 삭제)
    거절: 빈 목록, MAX_CHANGE_IDS 초과, 중복 ID, 문자열이 아니거나 빈 ID, MAX_BATCH_ID_LENGTH 초과
    """
    if (not ids or len(ids) > MAX_CHANGE_IDS or len(set(ids)) != len(ids)
            or any(not isinstance(batch_id, str) or not batch_id
                   or len(batch_id) > MAX_BATCH_ID_LENGTH for batch_id in ids)):
        raise DomainError('정리할 작업 기록을 다시 선택해주세요.')


# POST /api/history 본문. action: 'delete'(휴지통으로)·'restore'(복원)·'purge'(휴지통에서 영구 삭제),
# confirm 은 반드시 true. purge 는 reset_jobs.ResetJobs.purge 가 처리한다(파일·DB 를 지운다).
class HistoryChange(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['delete', 'restore', 'purge']
    batch_ids: list[str] = Field(min_length=1, max_length=MAX_CHANGE_IDS)
    confirm: Literal[True]


# 작업 기록 목록 조회와 휴지통 이동·복원. 라우트(register_history_routes)가 요청마다 History(store) 로 새로 만든다.
# 객체는 store 참조만 가진다. busy 는 정적 메서드라 main(/api/config)·reset_jobs(영구 삭제)가 객체 없이 부른다.
# (이 파일에는 pydantic 모델이 있어 클래스 docstring 은 고정 검사 대상이다. 설명은 이 주석에 단다.)
class History:
    """작업 기록 목록 조회와 휴지통 이동·복원. 요청마다 새로 만들어 쓴다(상태 없음)."""

    def __init__(self, store):
        self.store = store

    @staticmethod
    def busy(db, batches=(), jobs=()):
        """지금 정리하면 안 되는 묶음 ID 집합.

        입력: db - 열린 연결(호출자의 트랜잭션 안), batches·jobs - runtime_busy 가 준
              메모리 상태의 진행 중 묶음 ID·영상 ID
        출력: DB 상태(묶음·영상·렌더·목차/요약/문제 요청·실행)와 메모리 상태를 합친 묶음 ID 집합
        호출: History.items·change, reset_jobs.ResetJobs.purge, main 의 /api/config(busy 표시: 실행기가 서버를 끄지 않게)
        주의: DERIVED_TABLES 는 states 의 상수라 f-string 으로 SQL 에 넣는다. 표가 없으면 건너뛴다.
        """
        busy = set(batches)
        busy.update(row['id'] for row in db.execute(
            f'SELECT id FROM batches WHERE state IN {BUSY_BATCH_STATES}'))
        busy.update(row['batch_id'] for row in db.execute(
            f'SELECT DISTINCT batch_id FROM jobs WHERE state IN {BUSY_JOB_STATES}'))
        busy.update(row['batch_id'] for row in db.execute(
            'SELECT DISTINCT j.batch_id FROM renders r JOIN jobs j ON j.id=r.job_id '
            f'WHERE r.state IN {BUSY_RENDER_STATES}'))
        tables = table_names(db)
        for table in DERIVED_TABLES:
            if table in tables:
                # 모델 없음·설정 바뀜으로 보류된 대기 요청(blocked_reason)은 실행되지 않으므로 정리를 막지 않는다.
                # 휴지통의 묶음은 Worker 가 가져가지 않고, 복원하면 요청이 그대로 이어진다.
                columns = {column['name'] for column in db.execute(f'PRAGMA table_info({table})')}
                waiting = 'AND r.blocked_reason IS NULL' if 'blocked_reason' in columns else ''
                busy.update(row['batch_id'] for row in db.execute(
                    f'SELECT DISTINCT j.batch_id FROM {table} r JOIN jobs j ON j.id=r.job_id '
                    'JOIN batches b ON b.id=j.batch_id '
                    # 일시중지 묶음은 실행 중(running)만 busy. 대기 요청은 Worker 가 가져가지 않는다.
                    f"WHERE r.state='running' OR (r.state IN {DERIVED_PENDING_STATES} AND b.state<>'stopped' {waiting})"))
        for job_id in jobs:
            row = db.execute('SELECT batch_id FROM jobs WHERE id=?', (job_id,)).fetchone()
            if row:
                busy.add(row['batch_id'])
        return busy

    def items(self, trash=False, *, batches=(), jobs=()):
        """기록 목록. trash=True 면 휴지통, False 면 일반 목록을 최신순으로 돌려준다.

        출력: {'items': [{묶음 정보, 'video_count', 'first_name', 'can_delete', 'waiting_turn', 'blocked_reason'}],
               'active_count', 'trash_count'} → 기록 관리 창의 목록·탭 숫자
        호출: GET /api/history(register_history_routes, control 잠금 안)
        입력: batches·jobs - runtime_busy 가 준 메모리 상태의 진행 중 묶음·영상 ID
        주의: 'BEGIN' 으로 busy 계산과 목록 읽기를 한 시점의 스냅숏으로 한다. 개수 두 개는 탭과 무관하게 전체를 센다.
        """
        with self.store.connection() as db:
            db.execute('BEGIN')
            busy = self.busy(db, batches, jobs)
            from .store import waiting_batch_ids
            waiting = waiting_batch_ids(db)
            rows = db.execute('''SELECT b.id,b.created,b.state,b.history_deleted_at,
                (SELECT count(*) FROM jobs j WHERE j.batch_id=b.id) AS video_count,
                (SELECT j.name FROM jobs j WHERE j.batch_id=b.id ORDER BY j.position LIMIT 1) AS first_name
                FROM batches b ORDER BY b.created DESC,b.id''').fetchall()
            values = [dict(row) for row in rows]
            items = []
            for value in values:
                if (value['history_deleted_at'] is not None) != trash:
                    continue
                is_busy = value['id'] in busy
                items.append({**value, 'can_delete': not is_busy, 'waiting_turn': value['id'] in waiting,
                              'blocked_reason': '처리·생성·다운로드가 진행 중이거나 대기 중입니다.' if is_busy else ''})
            return dict(items=items,
                        active_count=sum(value['history_deleted_at'] is None for value in values),
                        trash_count=sum(value['history_deleted_at'] is not None for value in values))

    def change(self, action, ids, *, batches=(), jobs=()):
        """묶음 여러 개를 휴지통으로 옮기거나(delete) 복원(restore)한다. 전부 되거나 전부 안 된다.

        실패: 선택이 이상하면 400, 목록을 연 뒤 상태가 바뀌었거나 진행 중이면 409.
        호출: POST /api/history(action 이 'delete'·'restore' 일 때. 'purge' 는 reset_jobs 가 받는다)
        출력: {'action', 'batch_ids', 'changed'(바꾼 묶음 수)}
        부작용: batches.history_deleted_at 만 쓴다(delete 는 지금 시각, restore 는 NULL). 파일·결과는 그대로다.
        주의: 복원은 busy 검사를 하지 않는다(휴지통 묶음은 실행되지 않으므로 되돌려도 해가 없다).
        """
        validate_batch_ids(ids)
        if action not in ('delete', 'restore'):
            raise DomainError('작업 기록 처리 방식이 유효하지 않습니다.')
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            busy = self.busy(db, batches, jobs)
            for batch_id in ids:
                row = db.execute('SELECT history_deleted_at FROM batches WHERE id=?', (batch_id,)).fetchone()
                if not row:
                    raise DomainError('선택한 작업 기록이 없어졌습니다. 목록을 새로고침해주세요.', 409)
                if (row['history_deleted_at'] is not None) != (action == 'restore'):
                    raise DomainError('작업 기록 상태가 바뀌었습니다. 목록을 새로고침해주세요.', 409)
                if action == 'delete' and batch_id in busy:
                    raise DomainError('진행 중이거나 생성·다운로드가 대기 중인 작업은 삭제할 수 없습니다. 완료 또는 취소 후 다시 시도해주세요.', 409)
            deleted_at = time.time() if action == 'delete' else None
            db.executemany('UPDATE batches SET history_deleted_at=? WHERE id=?',
                           [(deleted_at, batch_id) for batch_id in ids])
        return dict(action=action, batch_ids=ids, changed=len(ids))


# ---------------------------------------------------------------------------
# 메모리 상태와 라우트
# ---------------------------------------------------------------------------

def runtime_busy(app):
    """DB 에 남지 않는 진행 중 작업(일괄 ZIP 생성·전송, 구간 다시 인식)의 묶음·영상 ID.

    출력: {'batches': 묶음 ID 집합, 'jobs': 영상 ID 집합} → History.items/change, ResetJobs.purge,
          main /api/config 의 History.busy 키워드 인자
    입력: app - FastAPI 앱. app.state.batch_downloads(BatchDownloads)·clip_retries(ClipRetries)가 있어야 한다.
    """
    return dict(batches=app.state.batch_downloads.busy_batch_ids(), jobs=app.state.clip_retries.busy_job_ids())


def register_history_routes(app, *, control):
    """GET/POST /api/history 를 등록한다. control 잠금으로 업로드·시작 요청과 엇갈리지 않게 한다."""

    @app.get('/api/history')
    def history(trash: bool = False):
        with control:
            return History(app.state.store).items(trash, **runtime_busy(app))

    @app.post('/api/history')
    def change_history(body: HistoryChange):
        with control:
            if body.action == 'purge':
                return app.state.resetter.purge(body.batch_ids, **runtime_busy(app))
            return History(app.state.store).change(body.action, body.batch_ids, **runtime_busy(app))
