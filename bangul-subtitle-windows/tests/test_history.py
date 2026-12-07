"""작업 기록 정리(휴지통 삭제·복원) API 와 실제 SQLite 동작을 고정한다. 추론·사용자 데이터는 쓰지 않는다.

- 삭제는 기록을 숨길 뿐 원본 영상·결과·인식 원본을 지우지 않고, 복원하면 그대로 돌아온다.
- 휴지통의 기록만 영구 삭제(purge)할 수 있고, 그때 업로드 사본·체크포인트·모델 이력 JSON·DB 행이 지워진다.
- 여러 기록 삭제는 하나라도 처리 중이거나 없으면 전부 거부한다(원자성).
- 분석 요청·렌더·ZIP·구간 재인식이 진행 중이면 정리를 막고, 휴지통의 기록은 시작·저장·재요청할 수 없다(410).
- 토큰·같은 출처·요청 형식 검사, 그리고 시작과 삭제가 동시에 와도 SQLite 가 하나만 통과시키는지 본다.
- 예전 스키마의 batches 행도 마이그레이션 뒤에 보인다.
가짜 객체: 없다. 실제 앱(TestClient, STT 모델 없음)과 임시 SQLite 를 쓰고, 일부 상태는 SQL 로 직접 만든다.
대상: backend/app/history.py 의 History 와 /api/history 라우트, Store 의 휴지통 검사.
실행(bangul-subtitle-windows 에서 .venv 의 Python 으로):
  python -B -m unittest discover -s tests -p "test_history.py"   또는 전체 검사 scripts/test.ps1
"""
# 표준 라이브러리: ThreadPoolExecutor·threading - 시작·삭제 동시 실행, sqlite3 - 옛 DB·트리거 확인, uuid - 영상 id
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
import uuid
from unittest.mock import patch

from fastapi.testclient import TestClient   # fastapi - 서버 없이 실제 앱 API 호출

from backend.app.config import Settings
from backend.app.errors import DomainError
from backend.app.history import History   # 검사 대상: 기록 삭제·복원·영구 삭제
from backend.app.main import create_app
from backend.app.store import Store


class HistoryTests(unittest.TestCase):
    """기록 정리 API 의 삭제·복원·영구 삭제, 진행 중 작업 차단, 휴지통 410, 보안 검사, 동시성을 본다."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.settings = Settings(root=self.root)
        self.client = TestClient(create_app(self.settings, model_factory=lambda _: None))
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))
        self.store = self.client.app.state.store
        self.history = History(self.store)
        self.headers = {'X-Workspace-Token': self.client.get('/api/config').json()['token']}

    def batch(self, name='合成.mp4'):
        """영상 하나를 등록만 한(시작 전) 묶음을 만들고 (묶음 id, 영상 id, 원본 경로)를 돌려준다. 기본 이름은 한자."""
        source = self.root / name
        source.write_bytes(b'synthetic source retained verbatim')
        job_id = uuid.uuid4().hex
        batch_id = self.store.register([dict(id=job_id, name=name, relative_path=name,
                                             path=source, digest='a' * 64, duration=2)])
        return batch_id, job_id, source

    def completed(self):
        """batch() 묶음을 시작해 자막 한 줄로 완료까지 만든다."""
        batch_id, job_id, source = self.batch()
        self.store.start(batch_id, 'turbo')
        self.store.complete(job_id, [dict(start=0, end=2, text='보존할 합성 자막')])
        self.store.finish_batch(batch_id)
        return batch_id, job_id, source

    def change(self, ids, action='delete', **headers):
        """기록 정리 API 를 확인(confirm=True) 상태로 부른다. headers 로 Origin 등을 덧붙인다."""
        return self.client.post('/api/history', headers={**self.headers, **headers},
                                json=dict(action=action, batch_ids=ids, confirm=True))

    def test_delete_restore_keeps_sources_results_and_original_immutability(self):
        """삭제하면 목록에서 빠지고(조회 410) 휴지통에 보이며, 원본 파일·결과·인식 원본은 그대로이고 복원된다."""
        batch_id, job_id, source = self.completed()
        original = self.store.result(job_id)
        contents = source.read_bytes()
        self.assertEqual(self.change([batch_id]).status_code, 200)
        self.assertEqual(self.store.batches(), [])
        self.assertEqual(self.client.get('/api/batches/' + batch_id).status_code, 410)
        self.assertEqual(self.client.get('/api/history?trash=true').json()['items'][0]['id'], batch_id)
        self.assertEqual(self.store.result(job_id), original)
        self.assertEqual(source.read_bytes(), contents)
        with self.store.connection() as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute('DELETE FROM recognition_originals WHERE job_id=?', (job_id,))
        self.assertEqual(self.change([batch_id], 'restore').status_code, 200)
        self.assertEqual(self.store.batch(batch_id)['jobs'][0]['id'], job_id)
        self.assertEqual(self.store.result(job_id), original)

    def test_purge_from_trash_frees_disk_and_keeps_other_batches(self):
        """휴지통에서 영구 삭제하면 업로드 사본·체크포인트·DB 행이 지워진다(되돌릴 수 없음). 휴지통에 없는 묶음은 409.
        예전에는 휴지통 이동만 있어 지운 작업의 파일이 디스크에 계속 남았다."""
        def uploaded(name):
            # 업로드 폴더(uploads/<묶음>/<영상>/이름)에 사본이 있는 완료 묶음을 만든다.
            batch_id, job_id = uuid.uuid4().hex, uuid.uuid4().hex
            video = self.settings.uploads / batch_id / job_id / name
            video.parent.mkdir(parents=True)
            video.write_bytes(b'uploaded copy')
            self.store.register([dict(id=job_id, name=name, relative_path=name, path=video, digest='a' * 64,
                                      duration=2)], new_batch_id=batch_id)
            self.store.start(batch_id, 'turbo')
            self.store.complete(job_id, [dict(start=0, end=2, text='지울 합성 자막')])
            self.store.finish_batch(batch_id)
            return batch_id, job_id, video

        trashed, trashed_job, video = uploaded('a.mp4')
        kept, _, kept_video = uploaded('b.mp4')
        checkpoint = self.settings.data / 'checkpoints' / trashed_job
        checkpoint.mkdir(parents=True)
        (checkpoint / 'audio.npy').write_bytes(b'npy')
        # 모델 이력 JSON 이 손상돼도 영구 삭제는 된다(예전에는 Store.job 이 409 를 내 영상이 디스크에 남았다).
        metadata = self.store.model_metadata_dir / (trashed_job + '.json')
        metadata.parent.mkdir(parents=True, exist_ok=True)
        metadata.write_text('{broken', encoding='utf-8')
        self.assertEqual(self.change([kept], 'purge').status_code, 409)   # 휴지통에 없는 묶음
        self.assertEqual(self.change([trashed]).status_code, 200)
        response = self.change([trashed], 'purge')
        self.assertEqual((response.status_code, response.json()['changed']), (200, 1), response.text)
        self.assertFalse(video.parent.exists())
        self.assertFalse(checkpoint.exists())
        self.assertFalse(metadata.exists())
        self.assertEqual(self.client.get('/api/history?trash=true').json()['trash_count'], 0)
        with self.store.connection() as db:
            self.assertIsNone(db.execute('SELECT 1 FROM jobs WHERE id=?', (trashed_job,)).fetchone())
        self.assertTrue(kept_video.is_file())
        self.assertEqual(self.store.batch(kept)['id'], kept)

    def test_bulk_is_atomic_when_one_target_is_busy_or_missing(self):
        """여러 기록 중 하나라도 실행 중이거나 없으면 409 로 전부 거부하고, 실행 중인 기록은 can_delete 가 거짓이다."""
        idle, _, _ = self.batch('one.mp4')
        running, _, _ = self.batch('two.mp4')
        self.store.start(running, 'turbo')
        for ids in ([idle, running], [idle, 'missing']):
            self.assertEqual(self.change(ids).status_code, 409)
            self.assertEqual(len(self.store.batches()), 2)
        items = self.client.get('/api/history').json()['items']
        self.assertFalse(next(item for item in items if item['id'] == running)['can_delete'])
        self.assertEqual(self.change([idle]).status_code, 200)
        self.assertEqual(self.store.batch(running)['state'], 'running')

    def test_active_derived_requests_and_renders_block_cleanup(self):
        """보류된(MODEL_MISSING) 목차 요청은 정리를 막지 않지만, Worker 를 기다리는 요청·대기 렌더는 409 로 막는다."""
        batch_id, job_id, _ = self.completed()
        unavailable = {'available': False, 'reason': 'synthetic model disabled'}
        with patch.object(self.client.app.state.analyses.model, 'readiness', return_value=unavailable):
            # 로컬 분석 모델을 쓸 수 없어도 실제 서비스는 대기 상태 요청을 DB 에 남긴다(보류 사유 MODEL_MISSING).
            self.client.app.state.analyses.request(job_id)
            # 보류된 요청은 실행되지 않으므로 정리를 막지 않는다(2026-11-03). 복원하면 요청이 그대로 남아 이어진다.
            self.assertEqual(self.change([batch_id]).status_code, 200)
            self.assertEqual(self.change([batch_id], 'restore').status_code, 200)
        with self.store.connection() as db:
            self.assertEqual(tuple(db.execute('SELECT state,blocked_reason FROM analysis_requests WHERE job_id=?',
                                              (job_id,)).fetchone()), ('pending', 'MODEL_MISSING'))
            db.execute('UPDATE analysis_requests SET blocked_reason=NULL WHERE job_id=?', (job_id,))
        self.assertEqual(self.change([batch_id]).status_code, 409)   # Worker 를 기다리는 대기 요청은 막는다
        with self.store.connection() as db:
            db.execute("UPDATE analysis_requests SET state='cancelled' WHERE job_id=?", (job_id,))
            db.execute("INSERT INTO renders(id,job_id,revision,state,created) "
                       "VALUES ('test-render',?,0,'queued',0)", (job_id,))
        self.assertEqual(self.change([batch_id]).status_code, 409)
        with self.store.connection() as db:
            db.execute("UPDATE renders SET state='failed' WHERE id='test-render'")
        self.assertEqual(self.change([batch_id]).status_code, 200)

    def test_runtime_zip_and_clip_operations_block_cleanup(self):
        """실행 중인 ZIP·구간 재인식 대상이거나 받을 수 있는 ZIP 이 남아 있으면 정리를 409 로 막는다."""
        batch_id, job_id, _ = self.completed()
        # 실행 중인 ZIP 묶음(batches)·구간 재인식(jobs) 목록에 걸려 있으면 막는다.
        for kwargs in (dict(batches={batch_id}), dict(jobs={job_id})):
            with self.assertRaises(DomainError) as error:
                self.history.change('delete', [batch_id], **kwargs)
            self.assertEqual(error.exception.status, 409)
        manager = self.client.app.state.batch_downloads
        with manager.lock:
            # 내려받는 중(_leases=1)인 ready ZIP 작업을 직접 넣는다.
            manager.tasks['history-probe'] = dict(state='ready', batch_id=batch_id, _leases=1)
        try:
            self.assertEqual(self.change([batch_id]).status_code, 409)
        finally:
            with manager.lock:
                manager.tasks.pop('history-probe')

    def test_archived_records_cannot_be_started_saved_or_requeued(self):
        """휴지통의 기록은 저장·렌더·목차·요약·구간 재인식·다운로드 계획·시작이 모두 410 이다."""
        batch_id, job_id, _ = self.completed()
        self.assertEqual(self.change([batch_id]).status_code, 200)
        for operation in (lambda: self.store.save(job_id, 0, []),
                          lambda: self.store.create_render(job_id, 0),
                          lambda: self.client.app.state.analyses.request(job_id),
                          lambda: self.client.app.state.summaries.request(job_id)):
            with self.assertRaises(DomainError) as error:
                operation()
            self.assertEqual(error.exception.status, 410)
        retry = self.client.post(f'/api/videos/{job_id}/clip-retry', headers=self.headers,
                                 json=dict(revision=0, segment_id='anything'))
        self.assertEqual(retry.status_code, 410)
        self.assertEqual(self.client.get(f'/api/batches/{batch_id}/download-plan?format=srt').status_code, 410)
        draft, _, _ = self.batch('draft.mp4')
        self.history.change('delete', [draft])
        with self.assertRaises(DomainError) as error:
            self.store.start(draft, 'turbo')
        self.assertEqual(error.exception.status, 410)

    def test_security_validation_and_stale_restore(self):
        """토큰 없음·다른 출처는 403, 형식 오류는 422, 중복 id 는 400, 상태에 맞지 않는 삭제·복원은 409 다."""
        batch_id, _, _ = self.batch()
        payload = dict(action='delete', batch_ids=[batch_id], confirm=True)
        self.assertEqual(self.client.post('/api/history', json=payload).status_code, 403)
        self.assertEqual(self.change([batch_id], origin='https://other.example').status_code, 403)
        for invalid in (dict(action='delete', batch_ids=[], confirm=True),
                        dict(action='delete', batch_ids=[batch_id], confirm=False),
                        dict(action='erase', batch_ids=[batch_id], confirm=True),
                        dict(action='delete', batch_ids=[batch_id], confirm=True, path='anything')):
            self.assertEqual(self.client.post('/api/history', json=invalid, headers=self.headers).status_code, 422)
        self.assertEqual(self.change([batch_id, batch_id]).status_code, 400)
        self.assertEqual(self.change([batch_id], 'restore').status_code, 409)
        self.assertEqual(self.change([batch_id]).status_code, 200)
        self.assertEqual(self.change([batch_id]).status_code, 409)
        self.assertEqual(self.change([batch_id], 'restore').status_code, 200)

    def test_start_and_delete_are_serialized_by_sqlite(self):
        """시작과 삭제를 Barrier 로 동시에 5번 부딪쳐도 매번 하나만 통과하고 '실행 중이면서 삭제됨' 상태는 없다."""
        for _ in range(5):
            batch_id, _, _ = self.batch()
            barrier = threading.Barrier(2)

            def run(kind):
                barrier.wait()
                try:
                    if kind == 'start':
                        self.store.start(batch_id, 'turbo')
                    else:
                        self.history.change('delete', [batch_id])
                    return kind
                except DomainError:
                    return 'blocked'
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(run, ['start', 'delete']))
            self.assertEqual(results.count('blocked'), 1, results)
            with self.store.connection() as db:
                row = db.execute('SELECT state,history_deleted_at FROM batches WHERE id=?', (batch_id,)).fetchone()
                self.assertFalse(row['state'] == 'running' and row['history_deleted_at'] is not None)
                # 다음 경쟁 시도 전에 이번 합성 배치를 끝낸다.
                db.execute("UPDATE jobs SET state='failed' WHERE batch_id=?", (batch_id,))
                db.execute("UPDATE batches SET state='failed' WHERE id=?", (batch_id,))


class HistoryMigrationTests(unittest.TestCase):
    """history_deleted_at 열이 없는 옛 DB 를 올리는 마이그레이션을 본다."""

    def test_existing_batch_rows_are_visible_after_idempotent_migration(self):
        """옛 batches 행은 Store 를 두 번 열어도(멱등) 보이고 history_deleted_at 은 NULL 이다."""
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'old.sqlite3'
            with sqlite3.connect(path) as db:
                db.execute('CREATE TABLE batches(id TEXT PRIMARY KEY,created REAL NOT NULL,model TEXT,state TEXT NOT NULL)')
                db.execute("INSERT INTO batches VALUES ('legacy',10,NULL,'draft')")
            db.close()
            Store(path)
            store = Store(path)
            self.assertEqual(store.batches()[0]['id'], 'legacy')
            with store.connection() as db:
                self.assertIsNone(db.execute("SELECT history_deleted_at FROM batches WHERE id='legacy'").fetchone()[0])
