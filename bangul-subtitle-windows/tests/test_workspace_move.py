"""작업 폴더(workspace)를 통째로 옮긴 뒤에도 일시중지 작업의 이어 하기와 끝나지 않은 작업 초기화가 되는지 고정한다.

- 체크포인트는 원본 영상 경로가 아니라 SHA-256·크기로 같은 파일인지 본다.
- 끝나지 않은 초기화 계획의 절대 경로는 지금 작업 폴더 기준으로 바꿔 이어 간다.
예전에는 둘 다 옛 절대 경로 때문에 409·503 으로 막혀, 처음부터 다시 인식하거나 그 묶음을 지울 수 없었다.
실제 SQLite·파일만 쓴다(임시 폴더 두 개를 옮기는 방식). 모델·디코딩은 쓰지 않는다.
대상: Store.relocate_media(main.lifespan 이 서버 시작 때 부름), Checkpoints.open, ResetJobs.reset·recover.
가짜 객체: 초기화 실패는 reset_jobs 의 Path.rename 을 PermissionError 로, 재시도 대기 time.sleep 을 patch 로 바꿔 만든다.
실행(bangul-subtitle-windows 에서): .venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_workspace_move.py"
  전체 검사는 scripts/test.ps1.
"""
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
import uuid

from backend.app.checkpoints import Checkpoints
from backend.app.config import Settings
from backend.app.errors import DomainError
from backend.app.reset_jobs import ResetJobs
from backend.app.store import Store
from backend.app.worker import Worker


class WorkspaceMoveTests(unittest.TestCase):
    """작업 폴더 이동 뒤 체크포인트 재개(Checkpoints.open)와 끝나지 않은 초기화 이어 하기(ResetJobs.recover)를 검사한다."""

    def setUp(self):
        """임시 폴더 old 를 작업 폴더로 삼아 업로드 경로에 가짜 영상 파일을 두고, 한 묶음(영상 1개)을 등록·시작한다."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.old, self.new = Path(temp.name) / 'old', Path(temp.name) / 'new'
        self.settings = Settings(root=self.old)
        self.settings.uploads.mkdir(parents=True)
        self.settings.outputs.mkdir(parents=True)
        self.store = Store(self.settings.data / 'workspace.sqlite3')
        self.bid, self.jid = uuid.uuid4().hex, uuid.uuid4().hex
        video = self.settings.uploads / self.bid / self.jid / 'a.mp4'
        video.parent.mkdir(parents=True)
        video.write_bytes(b'video')
        self.store.register([dict(id=self.jid, name='a.mp4', relative_path='a.mp4', path=video, digest='0' * 64,
                                  duration=60)], new_batch_id=self.bid)
        self.store.start(self.bid, 'turbo')

    def move(self):
        """작업 폴더를 옮기고 서버 시작 때처럼 새 위치의 Store 로 영상 경로를 고친다."""
        del self.store
        shutil.move(str(self.old), str(self.new))
        settings = Settings(root=self.new)
        store = Store(settings.data / 'workspace.sqlite3')
        self.assertEqual(store.relocate_media(settings.uploads, settings.outputs), 1)
        return settings, store

    def test_paused_checkpoint_resumes_after_workspace_move(self):
        """체크포인트를 만든 뒤 일시중지하고 폴더를 옮겨도, 같은 해시·크기의 영상이면 체크포인트를 다시 열고 재시작할 수 있다."""
        self.store.claim_job(self.jid)
        job = self.store.job(self.jid)
        manager = Checkpoints(self.store, self.settings)
        payload = manager.open(job, Worker.inference_options(job), create=True)
        manager.write(self.jid, payload)
        self.store.request_stop(self.bid)
        self.store.acknowledge_stop(self.jid)
        self.store.finish_batch(self.bid)
        settings, store = self.move()
        moved = store.job(self.jid)
        reopened = Checkpoints(store, settings).open(moved, Worker.inference_options(moved))
        self.assertEqual(reopened['status'], 'initialized')
        self.assertTrue(store.restart(self.bid))

    def test_unfinished_reset_finishes_after_workspace_move(self):
        """파일 잠금으로 초기화가 503 으로 중단(reset_failed)된 뒤 폴더를 옮겨도, 서버 시작 복구가 새 경로 기준으로 초기화를 끝낸다."""
        self.store.request_stop(self.bid)
        resetter = ResetJobs(self.store, self.settings)
        key = resetter.manifest(self.bid)['plan_key']
        # 파일 이동을 PermissionError(파일이 잠겨 옮길 수 없는 경우)로 실패시키고 재시도 대기를 없애, 초기화가 중간에 멈춘 상태를 만든다.
        with patch('backend.app.reset_jobs.Path.rename', side_effect=PermissionError(5, 'locked')), \
                patch('backend.app.reset_jobs.time.sleep'):
            with self.assertRaises(DomainError) as failed:
                resetter.reset(self.bid, key)
        self.assertEqual(failed.exception.status, 503)
        self.assertEqual(self.store.batch(self.bid)['state'], 'reset_failed')
        del resetter
        settings, store = self.move()
        ResetJobs(store, settings).recover()   # 서버 시작 때 끝나지 않은 초기화를 이어 간다
        with self.assertRaises(DomainError) as gone:
            store.batch(self.bid)
        self.assertEqual(gone.exception.status, 404)
        self.assertFalse((settings.uploads / self.bid / self.jid).exists())


if __name__ == '__main__':
    unittest.main()
