"""업로드 실패 시 용량 집계·임시 파일 정리, 그리고 저장 수정본 기준 일괄 ZIP 계획의 계약을 고정한다.

- 거부된 파일의 바이트도 요청 전체 용량 제한에 포함한다(제한 우회 방지).
- 일부만 받아들일 때 원래 이름과 받아들인 파일만 남기고, 실패하면 업로드한 파일을 모두 지운다.
- 남은 공간 검사는 사전 검사 → 업로드 → 데이터 폴더 순서로 한다.
- 일괄 다운로드 계획(파일 이름·순서·제외 목록·plan_key)은 기준선과 같고, 저장 수정본이 바뀌면 plan_key 도 바뀐다.
가짜 객체: probe(영상 검사)·check_space·Store.register 를 patch 하고, 업로드 파일은 BytesIO 로 만든다.
fixture: tests/fixtures/batch_plan_baseline.json
"""
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi import UploadFile
from fastapi.testclient import TestClient
from backend.app import main as api
from backend.app import upload_routes
from backend.app.config import Settings
from backend.app.errors import DomainError
from backend.app.store import Store
from backend.app.batch_download import BatchDownloads


def plan_fixture():
    """완료 2개·대기 1개인 배치의 txt 일괄 계획을 저장 수정 전후로 만들어 (전, 후)를 돌려준다."""
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        source = root / 'synthetic.mp4'
        source.write_bytes(b'never decoded')
        store = Store(root / 'data/workspace.sqlite3')
        jobs = [('first', '영상2.mp4', 'a/영상2.mp4'),
                ('second', '영상2.mp4', 'b/영상2.mp4'),
                ('waiting', '영상10.mp4', '영상10.mp4')]
        entries = [dict(id=job_id, name=name, relative_path=relative, path=source, digest=job_id, duration=1)
                   for job_id, name, relative in jobs]
        with patch('backend.app.store.time.time', return_value=0):
            batch_id = store.register(entries, new_batch_id='a' * 32)
            store.start(batch_id, 'turbo')
            for job_id in ('first', 'second'):
                store.claim_job(job_id)
                store.complete(job_id, [dict(start=.1, end=.8, text='합성 자막')])
        # 작업 스레드 없이 plan 만 쓰기 위해 __init__ 을 건너뛴다.
        manager = BatchDownloads.__new__(BatchDownloads)
        manager.store = store
        before = manager.plan(batch_id, 'txt')
        row = store.result('first')['segments'][0]
        store.save('first', 0, [dict(id=row['id'], text='저장된 변경')])
        return before, manager.plan(batch_id, 'txt')


class UploadSequenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings = Settings(root=Path(self.temp.name), max_file_bytes=4, upload_max_bytes=100,
                                 upload_reserve_bytes=0)
        self.client = TestClient(api.create_app(self.settings, model_factory=lambda _: None))
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))
        # HTTP 를 거치지 않고 업로드 처리 함수를 직접 불러 예외를 그대로 받는다.
        self.endpoint = next(route.endpoint for route in self.client.app.routes if route.path == '/api/uploads')

    def files(self, *contents):
        return [UploadFile(file=BytesIO(content), filename=f'영상{index}.mp4')
                for index, content in enumerate(contents)]

    def upload(self, files):
        return self.endpoint(files=files, relative_paths='[]', batch_id='')

    def test_rejected_oversize_bytes_still_count_toward_total(self):
        self.settings.upload_max_bytes = 7
        files = self.files(b'12345', b'678')
        with patch.object(upload_routes, 'probe', return_value=1):
            with self.assertRaises(DomainError) as caught:
                self.upload(files)
        self.assertEqual((str(caught.exception), caught.exception.status),
                         ('요청 전체 업로드 용량 제한을 초과했습니다.', 413))
        self.assertTrue(all(file.file.closed for file in files))
        self.assertEqual(list(self.settings.uploads.iterdir()), [])
        self.assertEqual(self.client.app.state.store.batches(), [])

    def test_decoder_rejection_also_retains_received_byte_count(self):
        self.settings.max_file_bytes = 100
        self.settings.upload_max_bytes = 7
        files = self.files(b'12345', b'678')
        with patch.object(upload_routes, 'probe', side_effect=DomainError('합성 디코딩 오류')):
            with self.assertRaises(DomainError) as caught:
                self.upload(files)
        self.assertEqual(caught.exception.status, 413)
        self.assertEqual(list(self.settings.uploads.iterdir()), [])

    def test_partial_success_keeps_original_name_and_only_accepted_file(self):
        files = self.files(b'12345', b'678')
        with patch.object(upload_routes, 'probe', return_value=1):
            result = self.upload(files)
        self.assertEqual((result['accepted'], result['rejected']),
                         (1, [dict(name='영상0.mp4', reason='파일별 업로드 용량 제한을 초과했습니다.')]))
        paths = [path for path in self.settings.uploads.rglob('*') if path.is_file()]
        self.assertEqual([(path.name, path.read_bytes()) for path in paths], [('영상1.mp4', b'678')])
        self.assertTrue(all(file.file.closed for file in files))

    def test_space_checks_keep_preflight_then_upload_then_data_order(self):
        files = self.files(b'123')
        with patch.object(upload_routes, 'check_space') as space, \
             patch.object(upload_routes, 'probe', return_value=1):
            self.upload(files)
        self.assertEqual([call.args for call in space.call_args_list],
                         [(self.settings.uploads, 0, 0), (self.settings.uploads, 0, 3), (self.settings.data, 0)])

    def test_registration_failure_cleans_owned_files_without_persisting_batch(self):
        files = self.files(b'123')
        with patch.object(upload_routes, 'probe', return_value=1), \
             patch.object(self.client.app.state.store, 'register',
                          side_effect=RuntimeError('synthetic registration')):
            with self.assertRaisesRegex(RuntimeError, 'synthetic registration'):
                self.upload(files)
        self.assertEqual(list(self.settings.uploads.iterdir()), [])
        self.assertTrue(files[0].file.closed)


class BatchPlanTests(unittest.TestCase):
    def test_plan_hash_names_order_and_exclusions_match_baseline(self):
        expected = json.loads((Path(__file__).parent / 'fixtures/batch_plan_baseline.json').read_text(encoding='utf-8'))
        self.assertEqual(list(plan_fixture()), expected)

    def test_saved_revision_changes_confirmation_key(self):
        before, after = plan_fixture()
        self.assertNotEqual(before['plan_key'], after['plan_key'])
        self.assertEqual(before['excluded'], after['excluded'])
        self.assertEqual(next(file for file in after['files'] if file['id'] == 'first')['revision'], 1)


if __name__ == '__main__':
    unittest.main()
