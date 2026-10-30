"""Upload failure accounting/cleanup and saved-revision ZIP planning contracts."""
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
from backend.app.store import Store, DomainError
from backend.app.batch_download import BatchDownloads

def plan_fixture():
    with tempfile.TemporaryDirectory() as directory:
        root=Path(directory);source=root/'synthetic.mp4';source.write_bytes(b'never decoded')
        store=Store(root/'data/workspace.sqlite3')
        entries=[dict(id=jid,name=name,relative_path=relative,path=source,digest=jid,duration=1)
            for jid,name,relative in [('first','영상2.mp4','a/영상2.mp4'),('second','영상2.mp4','b/영상2.mp4'),('waiting','영상10.mp4','영상10.mp4')]]
        with patch('backend.app.store.time.time',return_value=0):
            bid=store.register(entries,new_batch_id='a'*32);store.start(bid,'turbo')
            for jid in ('first','second'):
                store.claim_job(jid);store.complete(jid,[dict(start=.1,end=.8,text='합성 자막')])
        manager=BatchDownloads.__new__(BatchDownloads);manager.store=store
        before=manager.plan(bid,'txt')
        row=store.result('first')['segments'][0]
        store.save('first',0,[dict(id=row['id'],text='저장된 변경')])
        return before,manager.plan(bid,'txt')

class UploadSequenceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.settings=Settings(root=Path(self.temp.name),max_file_bytes=4,upload_max_bytes=100,upload_reserve_bytes=0)
        self.client=TestClient(api.create_app(self.settings,model_factory=lambda _:None));self.client.__enter__()
        self.addCleanup(lambda:self.client.__exit__(None,None,None))
        self.endpoint=next(r.endpoint for r in self.client.app.routes if r.path=='/api/uploads')

    def files(self,*contents):
        return [UploadFile(file=BytesIO(content),filename=f'영상{i}.mp4') for i,content in enumerate(contents)]

    def test_rejected_oversize_bytes_still_count_toward_total(self):
        self.settings.upload_max_bytes=7;files=self.files(b'12345',b'678')
        with patch.object(upload_routes,'probe',return_value=1):
            with self.assertRaises(DomainError) as caught:self.endpoint(files=files,relative_paths='[]',batch_id='')
        self.assertEqual((str(caught.exception),caught.exception.status),('요청 전체 업로드 용량 제한을 초과했습니다.',413))
        self.assertTrue(all(f.file.closed for f in files));self.assertEqual(list(self.settings.uploads.iterdir()),[])
        self.assertEqual(self.client.app.state.store.batches(),[])

    def test_decoder_rejection_also_retains_received_byte_count(self):
        self.settings.max_file_bytes=100;self.settings.upload_max_bytes=7;files=self.files(b'12345',b'678')
        with patch.object(upload_routes,'probe',side_effect=DomainError('합성 디코딩 오류')):
            with self.assertRaises(DomainError) as caught:self.endpoint(files=files,relative_paths='[]',batch_id='')
        self.assertEqual(caught.exception.status,413);self.assertEqual(list(self.settings.uploads.iterdir()),[])

    def test_partial_success_keeps_original_name_and_only_accepted_file(self):
        files=self.files(b'12345',b'678')
        with patch.object(upload_routes,'probe',return_value=1):result=self.endpoint(files=files,relative_paths='[]',batch_id='')
        self.assertEqual((result['accepted'],result['rejected']),(1,[dict(name='영상0.mp4',reason='파일별 업로드 용량 제한을 초과했습니다.')]))
        paths=[p for p in self.settings.uploads.rglob('*') if p.is_file()]
        self.assertEqual([(p.name,p.read_bytes()) for p in paths],[('영상1.mp4',b'678')])
        self.assertTrue(all(f.file.closed for f in files))

    def test_space_checks_keep_preflight_then_upload_then_data_order(self):
        files=self.files(b'123')
        with patch.object(upload_routes,'check_space') as space,patch.object(upload_routes,'probe',return_value=1):
            self.endpoint(files=files,relative_paths='[]',batch_id='')
        self.assertEqual([c.args for c in space.call_args_list],[(self.settings.uploads,0,0),(self.settings.uploads,0,3),(self.settings.data,0)])

    def test_registration_failure_cleans_owned_files_without_persisting_batch(self):
        files=self.files(b'123')
        with patch.object(upload_routes,'probe',return_value=1),patch.object(self.client.app.state.store,'register',side_effect=RuntimeError('synthetic registration')):
            with self.assertRaisesRegex(RuntimeError,'synthetic registration'):self.endpoint(files=files,relative_paths='[]',batch_id='')
        self.assertEqual(list(self.settings.uploads.iterdir()),[]);self.assertTrue(files[0].file.closed)

class BatchPlanTests(unittest.TestCase):
    def test_plan_hash_names_order_and_exclusions_match_baseline(self):
        expected=json.loads((Path(__file__).parent/'fixtures/batch_plan_baseline.json').read_text(encoding='utf-8'))
        self.assertEqual(list(plan_fixture()),expected)

    def test_saved_revision_changes_confirmation_key(self):
        before,after=plan_fixture();self.assertNotEqual(before['plan_key'],after['plan_key'])
        self.assertEqual(before['excluded'],after['excluded'])
        self.assertEqual(next(f for f in after['files'] if f['id']=='first')['revision'],1)

if __name__=='__main__':unittest.main()
