"""Recoverable history cleanup. Never deletes jobs, originals, results or files."""
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .errors import DomainError


def ensure_batch_visible(db, batch_id):
    row = db.execute('SELECT history_deleted_at FROM batches WHERE id=?', (batch_id,)).fetchone()
    if not row:
        raise DomainError('작업 기록을 찾을 수 없습니다.', 404)
    if row['history_deleted_at'] is not None:
        raise DomainError('휴지통에 있는 작업입니다. 기록 관리에서 복원한 뒤 사용해주세요.', 410)


def ensure_job_visible(db, job_id):
    row = db.execute('SELECT batch_id FROM jobs WHERE id=?', (job_id,)).fetchone()
    if not row:
        raise DomainError('영상을 찾을 수 없습니다.', 404)
    ensure_batch_visible(db, row['batch_id'])


class HistoryChange(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['delete', 'restore']
    batch_ids: list[str] = Field(min_length=1, max_length=10000)
    confirm: Literal[True]


class History:
    def __init__(self, store):
        self.store = store

    @staticmethod
    def busy(db, batches=(), jobs=()):
        busy = set(batches)
        busy.update(r['id'] for r in db.execute("SELECT id FROM batches WHERE state IN ('running','stop_requested','resetting','reset_failed')"))
        busy.update(r['batch_id'] for r in db.execute("SELECT DISTINCT batch_id FROM jobs WHERE state IN ('queued','processing','stop_requested')"))
        busy.update(r['batch_id'] for r in db.execute("SELECT DISTINCT j.batch_id FROM renders r JOIN jobs j ON j.id=r.job_id WHERE r.state IN ('queued','rendering')"))
        tables = {r['name'] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table in ('analysis_requests', 'analysis_runs', 'summary_runs'):
            if table in tables:
                busy.update(r['batch_id'] for r in db.execute(f"SELECT DISTINCT j.batch_id FROM {table} r JOIN jobs j ON j.id=r.job_id WHERE r.state IN ('pending','queued','running')"))
        for job_id in jobs:
            row = db.execute('SELECT batch_id FROM jobs WHERE id=?', (job_id,)).fetchone()
            if row:
                busy.add(row['batch_id'])
        return busy

    def items(self, trash=False, *, batches=(), jobs=()):
        with self.store.connection() as db:
            db.execute('BEGIN')
            busy = self.busy(db, batches, jobs)
            rows = db.execute('''SELECT b.id,b.created,b.state,b.history_deleted_at,
                (SELECT count(*) FROM jobs j WHERE j.batch_id=b.id) AS video_count,
                (SELECT j.name FROM jobs j WHERE j.batch_id=b.id ORDER BY j.position LIMIT 1) AS first_name
                FROM batches b ORDER BY b.created DESC,b.id''').fetchall()
            values = [dict(r) for r in rows]
            return dict(items=[{**r, 'can_delete': r['id'] not in busy,
                'blocked_reason': '처리·생성·다운로드가 진행 중이거나 대기 중입니다.' if r['id'] in busy else ''}
                for r in values if (r['history_deleted_at'] is not None) == trash],
                active_count=sum(r['history_deleted_at'] is None for r in values),
                trash_count=sum(r['history_deleted_at'] is not None for r in values))

    def change(self, action, ids, *, batches=(), jobs=()):
        if (not ids or len(ids) > 10000 or len(set(ids)) != len(ids)
                or any(not isinstance(i, str) or not i or len(i) > 128 for i in ids)):
            raise DomainError('정리할 작업 기록을 다시 선택해주세요.')
        if action not in ('delete', 'restore'):
            raise DomainError('작업 기록 처리 방식이 유효하지 않습니다.')
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            busy = self.busy(db, batches, jobs)
            for bid in ids:
                row = db.execute('SELECT history_deleted_at FROM batches WHERE id=?', (bid,)).fetchone()
                if not row:
                    raise DomainError('선택한 작업 기록이 없어졌습니다. 목록을 새로고침해주세요.', 409)
                if (row['history_deleted_at'] is not None) != (action == 'restore'):
                    raise DomainError('작업 기록 상태가 바뀌었습니다. 목록을 새로고침해주세요.', 409)
                if action == 'delete' and bid in busy:
                    raise DomainError('진행 중이거나 생성·다운로드가 대기 중인 작업은 삭제할 수 없습니다. 완료 또는 취소 후 다시 시도해주세요.', 409)
            timestamp = time.time() if action == 'delete' else None
            db.executemany('UPDATE batches SET history_deleted_at=? WHERE id=?', [(timestamp, bid) for bid in ids])
        return dict(action=action, batch_ids=ids, changed=len(ids))


def runtime_busy(app):
    batches, jobs = set(), set()
    manager = app.state.batch_downloads
    with manager.lock:
        for task in manager.tasks.values():
            if task['state'] not in ('ready', 'failed', 'cancelled', 'downloaded', 'expired') or task.get('_leases'):
                batches.add(task['batch_id'])
    clips = app.state.clip_retries
    with clips.lock:
        jobs.update(item['job_id'] for item in clips.items.values() if item['status'] in ('queued', 'running'))
    return dict(batches=batches, jobs=jobs)


def register_history_routes(app, *, control):
    @app.get('/api/history')
    def history(trash: bool = False):
        with control:
            return History(app.state.store).items(trash, **runtime_busy(app))

    @app.post('/api/history')
    def change_history(body: HistoryChange):
        with control:
            return History(app.state.store).change(body.action, body.batch_ids, **runtime_busy(app))
