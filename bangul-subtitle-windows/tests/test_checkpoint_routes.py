"""영상 재시도(retry)·배치 재시작(restart) API 가 체크포인트를 어떻게 읽고 보존하는지 실제 SQLite·체크포인트 파일로 고정한다.

- 올바른 체크포인트는 바이트 그대로 두고 이어서 처리한다. 체크포인트가 없으면 확인 없이 처음부터 한다.
- 손상·누락된 체크포인트는 사용자 확인(allow_from_beginning) 없이는 409 로 멈추고 DB·파일을 바꾸지 않는다.
- 확인하면 선택한 작업의 체크포인트 행만 지우고 다른 작업의 행·파일은 남긴다. 읽기·해시 순서도 고정한다.
- 앱이 비정상 종료된 뒤 복구(recover)는 체크포인트가 있으면 중지(stopped), 없으면 실패로 표시한다
  (묶음은 각각 stopped·interrupted).
- Store.restart·Store.retry 에 잘못된 삭제 대상을 주면 앞서 지운 것까지 되돌리고, 인식 원본이 있으면 지우지 않는다.
왜: 체크포인트를 잘못 지우면 긴 영상의 인식을 처음부터 다시 해야 하고, 손상된 것으로 이어 하면 자막이 틀린다.
가짜 객체: Worker.submit_batch 만 patch 해 큐 제출을 기록한다. 추론·사용자 작업 공간은 쓰지 않는다.
Checkpoints.open 과 sha256_file 은 원래 동작을 감싸 호출 순서만 기록한다.
실행(bangul-subtitle-windows 에서 .venv 의 Python 으로):
  python -B -m unittest discover -s tests -p "test_checkpoint_routes.py"   또는 전체 검사 scripts/test.ps1
"""
# 표준 라이브러리: contextmanager - 읽기 기록용 with 도우미, tempfile - 임시 작업 폴더
from contextlib import contextmanager
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np   # numpy - 체크포인트의 준비된 음성(audio.npy) 파일 만들기
from fastapi.testclient import TestClient   # fastapi - 서버 없이 실제 앱 API 호출

from backend.app.checkpoints import Checkpoints   # 실제 체크포인트 관리자(파일·DB 행을 만든다)
from backend.app.file_safety import sha256_file as digest_file   # 파일 SHA256(원래 함수, 감싸서 호출 기록)
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.errors import DomainError
from backend.app.worker import Worker   # inference_options(체크포인트 identity 재료)를 얻는다


class CheckpointRouteTests(unittest.TestCase):
    """재시도·재시작 API 와 Store.recover·restart·retry 가 체크포인트 DB 행·파일을 읽고 보존·삭제하는 방식을 본다."""

    def setUp(self):
        # 실제 앱(STT 모델 없음)을 띄우고 Worker 의 묶음 제출만 가로챈다. 영상은 각 테스트가 batch() 로 만든다.
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings = Settings(root=Path(self.temp.name))
        self.client = TestClient(create_app(self.settings, model_factory=lambda _: None))
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))
        self.store = self.client.app.state.store
        self.headers = {'X-Workspace-Token': self.client.get('/api/config').json()['token']}
        submit = patch.object(self.client.app.state.worker, 'submit_batch')
        self.submit = submit.start()
        self.addCleanup(submit.stop)

    def batch(self, mode, specs, unstarted=()):
        """mode 상태(retry=실패, restart=중지, active=처리 중)의 배치를 만든다.

        specs 는 (작업 id, 체크포인트 종류) 목록이다. 종류는 'valid'(이어 쓸 수 있는 audio.npy 포함),
        'corrupt'(DB 의 digest 를 망가뜨림), None(체크포인트 없음). unstarted 의 작업은 시작하지 않는다.
        """
        entries = []
        for index, (job_id, _) in enumerate(specs):
            source = self.settings.root / f'{index:02}-{job_id}.mp4'
            source.write_bytes(b'synthetic source; never decoded')
            entries.append(dict(id=job_id, name=source.name, relative_path=source.name,
                                path=source, digest=digest_file(source), duration=1))
        batch_id = self.store.register(entries)
        self.store.start(batch_id, 'turbo')
        for job_id, kind in specs:
            if job_id in unstarted:
                continue
            self.assertTrue(self.store.claim_job(job_id))
            if kind is not None:
                job = self.store.job(job_id)
                manager = Checkpoints(self.store, self.settings)
                payload = manager.open(job, Worker.inference_options(job), create=True)
                folder = manager.root / job_id
                folder.mkdir(parents=True)
                audio = folder / 'audio.npy'
                # 16kHz 표본 4개짜리 무음. 해시를 체크포인트에 적어 '이어 쓸 수 있는' 상태로 만든다.
                np.save(audio, np.zeros(4, dtype=np.float32), allow_pickle=False)
                payload.update(status='prepared', samples=4, chunks=[dict(start=0, end=4)],
                               audio_sha256=digest_file(audio))
                manager.write(job_id, payload)
                if kind == 'corrupt':
                    with self.store.connection() as db:
                        db.execute("UPDATE inference_checkpoints SET digest='corrupt' WHERE job_id=?", (job_id,))
            if mode == 'retry':
                self.store.fail_job(job_id, 'synthetic failure')
        if mode == 'restart':
            self.store.request_stop(batch_id)
            for job_id, _ in specs:
                self.store.acknowledge_stop(job_id)
        if mode != 'active':
            self.store.finish_batch(batch_id)
        return batch_id

    def database(self):
        """DB 전체 덤프(SQL 문 튜플). 요청 전후로 비교해 아무것도 바뀌지 않았는지 본다."""
        with self.store.connection() as db:
            return tuple(db.iterdump())

    def checkpoints(self):
        """{작업 id: (체크포인트 content, digest)} — inference_checkpoints 행."""
        with self.store.connection() as db:
            return {row['job_id']: (row['content'], row['digest'])
                    for row in db.execute('SELECT * FROM inference_checkpoints ORDER BY job_id')}

    def files(self):
        """{data/checkpoints 기준 상대 경로: 바이트} — 체크포인트 폴더의 모든 파일."""
        root = self.settings.data / 'checkpoints'
        return {str(path.relative_to(root)): path.read_bytes()
                for path in root.rglob('*') if path.is_file()}

    @contextmanager
    def reads(self):
        """체크포인트를 연 작업 id 순서와 sha256_file 호출을 기록한다(동작은 원래대로)."""
        opened = []
        original = Checkpoints.open

        def tracked(manager, job, options, create=False):
            opened.append(job['id'])
            return original(manager, job, options, create=create)

        with patch.object(Checkpoints, 'open', new=tracked):
            with patch('backend.app.checkpoints.sha256_file', wraps=digest_file) as hashed:
                yield opened, hashed

    def post(self, path, confirm=False):
        """confirm=True 면 '처음부터 다시 해도 된다'는 사용자 확인을 함께 보낸다."""
        return self.client.post(path, headers=self.headers,
                                json={'allow_from_beginning': True} if confirm else {})

    def test_retry_valid_checkpoint_preserves_bytes_and_plain_batch_response(self):
        """올바른 체크포인트로 재시도하면 원본 영상·audio.npy 순서로 해시를 확인하고 아무것도 바꾸지 않은 채 큐에 넣는다."""
        batch_id = self.batch('retry', [('target', 'valid')])
        before = self.checkpoints(), self.files()
        with self.reads() as (opened, hashed):
            response = self.post('/api/videos/target/retry')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), self.store.batch(batch_id))
        self.assertNotIn('worker', response.json())
        self.assertEqual(opened, ['target'])
        self.assertEqual([Path(call.args[0]) for call in hashed.call_args_list],
                         [Path(self.store.job('target')['path']), self.settings.data / 'checkpoints/target/audio.npy'])
        self.assertEqual((self.checkpoints(), self.files()), before)
        self.submit.assert_called_once_with(batch_id)

    def test_retry_missing_checkpoint_needs_no_confirmation_or_file_read(self):
        """체크포인트가 없으면 확인 없이, 파일 해시도 읽지 않고 처음부터 처리하도록 큐에 넣는다."""
        batch_id = self.batch('retry', [('target', None)])
        with self.reads() as (opened, hashed):
            response = self.post('/api/videos/target/retry')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(opened, [])
        hashed.assert_not_called()
        self.assertEqual(self.checkpoints(), {})
        self.submit.assert_called_once_with(batch_id)

    def test_retry_corrupt_checkpoint_requires_confirmation_and_preserves_data(self):
        """손상된 체크포인트면 409 CHECKPOINT_RESTART_REQUIRED 로 멈추고 DB·파일을 그대로 둔다."""
        self.batch('retry', [('target', 'corrupt')])
        before = self.database(), self.files()
        with self.reads() as (opened, hashed):
            response = self.post('/api/videos/target/retry')
        self.assertEqual((response.status_code, response.json()), (409, {'code': 'CHECKPOINT_RESTART_REQUIRED', 'detail':
            '체크포인트를 사용할 수 없습니다. 처음부터 재시작하려면 확인이 필요합니다.'}))
        self.assertEqual(opened, ['target'])
        self.assertEqual(hashed.call_count, 1)
        self.assertEqual((self.database(), self.files()), before)
        self.submit.assert_not_called()

    def test_retry_confirmation_deletes_only_selected_row_and_keeps_files(self):
        """확인과 함께 재시도하면 그 영상의 체크포인트 행만 지우고 다른 영상의 행·모든 파일은 남긴다."""
        batch_id = self.batch('retry', [('target', 'corrupt'), ('peer', 'valid')])
        rows, files = self.checkpoints(), self.files()
        with self.reads() as (opened, _):
            response = self.post('/api/videos/target/retry', confirm=True)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(opened, ['target'])
        self.assertEqual(self.checkpoints(), {'peer': rows['peer']})
        self.assertEqual(self.files(), files)
        self.assertEqual(self.store.job('peer')['state'], 'failed')
        self.assertEqual(self.store.job('target')['state'], 'queued')
        self.submit.assert_called_once_with(batch_id)

    def test_restart_valid_skips_unstarted_and_repeated_request_does_not_enqueue(self):
        """재시작은 시작한 영상의 체크포인트만 열고, 같은 요청을 두 번 보내도 큐에는 한 번만 넣는다."""
        batch_id = self.batch('restart', [('ready', 'valid'), ('waiting', None)], unstarted=('waiting',))
        before = self.checkpoints(), self.files()
        with self.reads() as (opened, hashed):
            response = self.post(f'/api/batches/{batch_id}/restart')
            repeated = self.post(f'/api/batches/{batch_id}/restart')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(repeated.status_code, 200, repeated.text)
        self.assertIn('worker', response.json())
        self.assertIn('processing_phase', response.json()['jobs'][0])
        self.assertEqual(opened, ['ready'])
        self.assertEqual(hashed.call_count, 2)
        self.assertEqual((self.checkpoints(), self.files()), before)
        self.submit.assert_called_once_with(batch_id)

    def test_restart_missing_started_checkpoint_requires_confirmation(self):
        """시작했던 영상의 체크포인트가 없으면 409 로 확인을 묻고, 확인하면 재시작한다."""
        batch_id = self.batch('restart', [('target', None)])
        before = self.database(), self.files()
        with self.reads() as (opened, _):
            response = self.post(f'/api/batches/{batch_id}/restart')
        self.assertEqual((response.status_code, response.json()), (409, {'code': 'CHECKPOINT_RESTART_REQUIRED', 'detail':
            '이어하기 체크포인트가 없습니다. 처음부터 재시작하려면 명시적으로 확인해주세요.'}))
        self.assertEqual(opened, ['target'])
        self.assertEqual((self.database(), self.files()), before)
        self.submit.assert_not_called()
        response = self.post(f'/api/batches/{batch_id}/restart', confirm=True)
        self.assertEqual(response.status_code, 200, response.text)
        self.submit.assert_called_once_with(batch_id)

    def test_restart_checks_checkpoint_even_after_started_was_cleared(self):
        """재시작 → 차례 전에 다시 일시중지한 영상은 started 가 비어도 체크포인트가 있으면 검사하고 확인을 묻는다."""
        batch_id = self.batch('restart', [('bad', 'corrupt')])
        with self.store.connection() as db:   # Store.restart 가 started 를 지운 상태
            db.execute("UPDATE jobs SET started=NULL WHERE id='bad'")
        with self.reads() as (opened, _):
            response = self.post(f'/api/batches/{batch_id}/restart')
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(opened, ['bad'])
        self.submit.assert_not_called()

    def test_restart_corruption_preserves_data_and_stops_before_later_jobs(self):
        """앞 영상의 체크포인트가 손상되면 거기서 409 로 멈추고 뒤 영상은 읽지도 않는다."""
        batch_id = self.batch('restart', [('bad', 'corrupt'), ('later', 'valid')])
        before = self.database(), self.files()
        with self.reads() as (opened, hashed):
            response = self.post(f'/api/batches/{batch_id}/restart')
        self.assertEqual((response.status_code, response.json()), (409, {'code': 'CHECKPOINT_RESTART_REQUIRED', 'detail':
            '체크포인트가 손상되었습니다. 처음부터 재시작하려면 명시적으로 확인해주세요.'}))
        self.assertEqual(opened, ['bad'])
        self.assertEqual(hashed.call_count, 1)
        self.assertEqual((self.database(), self.files()), before)
        self.submit.assert_not_called()

    def test_restart_confirmation_keeps_valid_row_and_read_order(self):
        """확인 재시작은 영상 순서대로 읽어, 올바른 행만 남기고 손상·누락 행을 정리한 뒤 모두 queued 로 둔다."""
        batch_id = self.batch('restart', [('valid', 'valid'), ('bad', 'corrupt'),
                                    ('missing', None), ('waiting', None)], unstarted=('waiting',))
        rows, files = self.checkpoints(), self.files()
        with self.reads() as (opened, hashed):
            response = self.post(f'/api/batches/{batch_id}/restart', confirm=True)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(opened, ['valid', 'bad', 'missing'])
        # 원본 영상 해시는 영상마다, audio.npy 해시는 DB 행이 올바른 'valid' 에서만 확인한다.
        expected = [Path(self.store.job('valid')['path']), self.settings.data / 'checkpoints/valid/audio.npy',
                    Path(self.store.job('bad')['path']), Path(self.store.job('missing')['path'])]
        self.assertEqual([Path(call.args[0]) for call in hashed.call_args_list], expected)
        self.assertEqual(self.checkpoints(), {'valid': rows['valid']})
        self.assertEqual(self.files(), files)
        self.assertEqual([job['state'] for job in response.json()['jobs']], ['queued'] * 4)
        self.submit.assert_called_once_with(batch_id)

    def test_store_restart_rolls_back_prior_delete_when_discard_target_is_invalid(self):
        """삭제 대상에 묶음 밖 영상이 섞이면 Store.restart 는 거부하고 앞서 지운 행까지 되돌린다."""
        batch_id = self.batch('restart', [('target', 'valid')])
        before = self.database(), self.files()
        with self.assertRaisesRegex(DomainError, '체크포인트 초기화 대상이 다릅니다.'):
            self.store.restart(batch_id, ('target', 'outside-batch'))
        self.assertEqual((self.database(), self.files()), before)

    def test_store_retry_preserves_original_and_checkpoint_when_discard_is_requested(self):
        """인식 원본이 이미 있는 영상은 체크포인트 삭제 재시도를 거부하고 원본·체크포인트를 지킨다."""
        self.batch('retry', [('target', 'valid')])
        with self.store.connection() as db:
            db.execute('INSERT INTO recognition_originals VALUES (?,?)', ('target', '[]'))
        before = self.database(), self.files()
        with self.assertRaisesRegex(DomainError, '보존된 인식 원본'):
            self.store.retry('target', discard_checkpoint=True)
        self.assertEqual((self.database(), self.files()), before)

    def test_store_recover_preserves_checkpoint_then_restart_preserves_unstarted_peer(self):
        """체크포인트가 있는 처리 중 묶음은 복구 뒤 stopped 이고, 재시작은 한 번만 성공하며 체크포인트를 지킨다."""
        batch_id = self.batch('active', [('target', 'valid'), ('waiting', None)], unstarted=('waiting',))
        before = self.checkpoints(), self.files()
        self.store.recover()
        self.assertEqual(self.store.batch(batch_id)['state'], 'stopped')
        self.assertEqual([job['state'] for job in self.store.batch(batch_id)['jobs']], ['stopped', 'stopped'])
        self.assertIsNone(self.store.job('waiting')['started'])
        self.assertEqual((self.checkpoints(), self.files()), before)
        self.assertTrue(self.store.restart(batch_id))
        self.assertEqual((self.checkpoints(), self.files()), before)
        self.assertFalse(self.store.restart(batch_id))

    def test_store_recover_without_checkpoint_marks_jobs_failed(self):
        """체크포인트가 없는 처리 중 묶음은 복구 뒤 interrupted, 영상은 모두 failed 다."""
        batch_id = self.batch('active', [('target', None), ('waiting', None)], unstarted=('waiting',))
        self.store.recover()
        self.assertEqual(self.store.batch(batch_id)['state'], 'interrupted')
        self.assertEqual([job['state'] for job in self.store.batch(batch_id)['jobs']], ['failed', 'failed'])
        self.assertEqual(self.checkpoints(), {})
        self.assertEqual(self.files(), {})


if __name__ == '__main__':
    unittest.main()
