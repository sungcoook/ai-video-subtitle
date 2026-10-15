"""Batch exports only; saved fixtures and a short existing video, no Whisper."""
import hashlib
import io
import json
import threading
import time
import unittest
import uuid
import zipfile
from datetime import datetime, timezone, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.config import ROOT, Settings
from backend.app.main import create_app
from backend.app.store import export_text
from backend.app.batch_download import archive_names


class BatchDownloadTests(unittest.TestCase):
    def setUp(self):
        self.root = ROOT / 'test_runs' / ('batch-download-' + uuid.uuid4().hex[:12])
        self.root.mkdir()
        self.settings = Settings(root=self.root)
        self.client = TestClient(create_app(self.settings, model_factory=lambda _: None), raise_server_exceptions=False)
        self.client.__enter__()
        self.config = self.client.get('/api/config').json()
        self.headers = {'X-Workspace-Token': self.config['token']}
        self.store = self.client.app.state.store
        self.manager = self.client.app.state.batch_downloads
        self.source = ROOT / 'test_runs/four-formats-20261013-142715/test-only.mp4'
        self.assertTrue(self.source.is_file(), 'Existing short test fixture is required')
        self.source_hash = hashlib.sha256(self.source.read_bytes()).hexdigest()
        names = ['교육영상02.mp4', '교육영상01.mp4', '교육영상01.mp4', '실패.mp4', '대기.mp4']
        self.bid = self.store.register([{'id': f'video{i}', 'name': name,
            'relative_path': f'folder{i}/{name}', 'path': self.source, 'digest': 'fixture', 'duration': 2}
            for i, name in enumerate(names)])
        with self.store.connection() as db:
            db.execute('UPDATE batches SET created=? WHERE id=?',
                (datetime(2026,10,15,14,30,5,tzinfo=timezone(timedelta(hours=9))).timestamp(),self.bid))
        self.store.start(self.bid, 'small')
        for i in range(3):
            self.store.complete(f'video{i}', [{'start': .1, 'end': .8, 'text': f'한국어 원본 {i} <기호> &'},
                                            {'start': 1, 'end': 1.8, 'text': '변경 없는 문구'}])
        rows = self.store.result('video1')['segments']
        self.store.save('video1', 0, [{'id': rows[0]['id'], 'text': '저장된 수정본 <검수> & 문구'}])
        self.store.update_job('video3', state='failed', error='시험 실패')
        self.store.update_job('video4', state='waiting')
        self.store.finish_batch(self.bid)

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.assertEqual(hashlib.sha256(self.source.read_bytes()).hexdigest(), self.source_hash)

    def plan(self, fmt, encoding='utf-8'):
        response = self.client.get(f'/api/batches/{self.bid}/download-plan?format={fmt}&encoding={encoding}')
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def start(self, fmt, encoding='utf-8', plan=None):
        plan = plan or self.plan(fmt, encoding)
        response = self.client.post(f'/api/batches/{self.bid}/downloads', headers=self.headers,
            json={'format': fmt, 'encoding': encoding, 'plan_key': plan['plan_key'], 'allow_partial': True})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def wait(self, rid, expected='ready', timeout=40):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            task = self.client.get(f'/api/batch-downloads/{rid}').json()
            if task['state'] in ('ready', 'failed', 'cancelled', 'expired', 'downloaded'):
                self.assertEqual(task['state'], expected, task)
                return task
            time.sleep(.02)
        self.fail('batch export timed out')

    def test_four_formats_sorted_saved_revisions_download_and_cleanup(self):
        for fmt in ('txt', 'srt', 'vtt', 'smi'):
            with self.subTest(format=fmt):
                plan = self.plan(fmt)
                self.assertEqual((plan['total'], plan['available'], plan['excluded_count']), (5, 3, 2))
                self.assertEqual([f['id'] for f in plan['files']], ['video1', 'video2', 'video0'])
                self.assertEqual([f['filename'] for f in plan['files']],
                                 [f'교육영상01_Small_자동_20261015-143005.{fmt}', f'교육영상01_2_Small_자동_20261015-143005.{fmt}', f'교육영상02_Small_자동_20261015-143005.{fmt}'])
                self.assertEqual({e['reason'] for e in plan['excluded']}, {'추론 실패', '추론 시작 전'})
                task = self.start(fmt, plan=plan)
                self.wait(task['id'])
                response = self.client.get(f'/api/batch-downloads/{task["id"]}/file')
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers['content-type'], 'application/zip')
                with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                    self.assertIsNone(archive.testzip())
                    self.assertEqual(archive.namelist(), [f['filename'] for f in plan['files']])
                    for file in plan['files']:
                        rows = self.store.result(file['id'])['segments']
                        expected = export_text(rows, fmt)
                        self.assertEqual(archive.read(file['filename']), expected)
                        single = self.client.get(f'/api/videos/{file["id"]}/download?format={fmt}')
                        self.assertEqual(single.content, expected)
                self.assertEqual(self.manager.status(task['id'])['state'], 'downloaded')
                self.assertFalse((self.manager.root / task['id']).exists())
                self.assertEqual(self.store.result('video1')['segments'][0]['original_text'], '한국어 원본 1 <기호> &')
        with self.store.connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM renders').fetchone()[0], 0)

    def test_encoding_cp949_and_invalid_unicode_reports_video(self):
        task = self.start('smi', 'cp949')
        self.wait(task['id'])
        content = self.client.get(f'/api/batch-downloads/{task["id"]}/file').content
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            self.assertIn('저장된 수정본', archive.read('교육영상01_Small_자동_20261015-143005.smi').decode('cp949'))
        result = self.store.result('video1')
        self.store.save('video1', result['job']['revision'], [{'id': result['segments'][0]['id'], 'text': '이모지 😀'}])
        task = self.start('smi', 'cp949')
        failed = self.wait(task['id'], 'failed')
        self.assertIn('UTF-8', failed['error'])
        self.assertEqual(failed['failed_video'], '교육영상01.mp4')
        self.assertFalse((self.manager.root / task['id']).exists())

    def test_confirmation_revision_guards_no_results_and_token(self):
        plan = self.plan('srt')
        body = {'format': 'srt', 'plan_key': plan['plan_key']}
        self.assertEqual(self.client.post(f'/api/batches/{self.bid}/downloads', json=body).status_code, 403)
        self.assertEqual(self.client.post(f'/api/batches/{self.bid}/downloads', headers=self.headers, json=body).status_code, 409)
        result = self.store.result('video1')
        self.store.save('video1', 1, [{'id': result['segments'][0]['id'], 'text': '새 저장본'}])
        body['allow_partial'] = True
        self.assertEqual(self.client.post(f'/api/batches/{self.bid}/downloads', headers=self.headers, json=body).status_code, 409)
        self.assertEqual(self.client.get(f'/api/batches/{self.bid}/download-plan?format=exe').status_code, 400)
        for i in range(3): self.store.update_job(f'video{i}', state='failed')
        self.assertEqual(self.plan('txt')['available'], 0)
        body['format']='txt';body['plan_key']=self.plan('txt')['plan_key']
        self.assertEqual(self.client.post(f'/api/batches/{self.bid}/downloads', headers=self.headers, json=body).status_code, 409)

    def test_portable_filenames_special_characters_and_case_collisions(self):
        names = archive_names([{'name': n} for n in ('한글 <자료>:?.mp4','한글 _자료___.mp4',
            '../CON.mp4', 'a.mp4', 'A.mp4', 'a_2.mp4', '...mp4')], 'srt')
        self.assertEqual(len(set(n.casefold() for n in names)), len(names))
        for name in names:
            self.assertNotIn('/', name); self.assertNotIn('\\', name)
            self.assertFalse(name.startswith('.'))
            self.assertFalse(any(c in name for c in '<>:"|?*'))
        self.assertTrue(any(name.startswith('_CON_') for name in names))

    def test_cancel_cleanup_expiry_and_size_disk_limits(self):
        original = self.manager._snapshot
        entered, resume = threading.Event(), threading.Event()
        def blocked(task):
            original(task); entered.set(); resume.wait(5); self.manager._check(task)
        with patch.object(self.manager, '_snapshot', blocked):
            task = self.start('txt'); self.assertTrue(entered.wait(5))
            other=self.client.post(f'/api/batches/{self.bid}/downloads',headers=self.headers,
                json={'format':'txt','plan_key':self.plan('txt')['plan_key'],'allow_partial':True})
            self.assertEqual(other.status_code,409)
            self.client.post(f'/api/batch-downloads/{task["id"]}/cancel',headers=self.headers)
            resume.set(); self.wait(task['id'],'cancelled')
        self.assertFalse((self.manager.root/task['id']).exists())
        task=self.start('txt');self.wait(task['id'])
        leased,path=self.manager.acquire(task['id'])
        self.client.post(f'/api/batch-downloads/{task["id"]}/cancel',headers=self.headers)
        self.assertTrue(path.is_file())  # Do not unlink a file still leased by the response.
        self.manager.release(leased,False)
        self.assertFalse(path.exists())
        self.assertEqual(self.manager.status(task['id'])['state'],'cancelled')

    def test_mp4_cancel_owned_queue_does_not_touch_existing_outputs(self):
        if not self.config['ffmpeg']['available']:self.skipTest('FFmpeg not ready')
        worker=self.client.app.state.worker
        original=worker.render;entered=threading.Event();resume=threading.Event()
        def blocked(*args):
            entered.set();resume.wait(5);return original(*args)
        with patch.object(worker,'render',blocked):
            task=self.start('mp4');self.assertTrue(entered.wait(5))
            self.client.post(f'/api/batch-downloads/{task["id"]}/cancel',headers=self.headers)
            self.wait(task['id'],'cancelled');resume.set();worker.queue.join()
        with self.store.connection() as db:
            rows=db.execute('SELECT state,error FROM renders').fetchall()
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['state'],'failed')
        self.assertIn('취소',rows[0]['error'])

    def test_size_disk_limits_and_expiry(self):
        self.settings.batch_max_bytes=3
        task=self.start('txt');self.assertIn('용량',self.wait(task['id'],'failed')['error'])
        self.settings.batch_max_bytes=10*1024*1024
        with patch('backend.app.batch_download.shutil.disk_usage',return_value=SimpleNamespace(free=0)):
            task=self.start('txt');self.assertIn('디스크',self.wait(task['id'],'failed')['error'])
        task=self.start('txt');self.wait(task['id'])
        self.manager.tasks[task['id']]['expires']=0
        self.assertEqual(self.manager.status(task['id'])['state'],'expired')
        self.assertFalse((self.manager.root/task['id']).exists())

    def test_mp4_snapshot_reuse_rerender_failure_and_download(self):
        if not self.config['ffmpeg']['available']:self.skipTest('FFmpeg not ready')
        task=self.start('mp4');ready=self.wait(task['id'])
        self.assertEqual(ready['render_completed'],3);self.assertEqual(ready['reused'],0)
        response=self.client.get(f'/api/batch-downloads/{task["id"]}/file')
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            self.assertEqual(len(archive.namelist()),3);self.assertIsNone(archive.testzip())
            import av
            for name in archive.namelist():
                with av.open(io.BytesIO(archive.read(name))) as video:self.assertTrue(list(video.decode(video=0)))
        with self.store.connection() as db:
            renders=[dict(r) for r in db.execute('SELECT * FROM renders')]
        for render in renders:
            self.assertEqual((Path(render['path']).parent/'captions.srt').read_bytes(),
                             export_text(self.store.result(render['job_id'])['segments'],'srt'))
        task=self.start('mp4');self.assertEqual(self.wait(task['id'])['reused'],3)
        self.client.get(f'/api/batch-downloads/{task["id"]}/file')
        result=self.store.result('video1')
        self.store.save('video1',1,[{'id':result['segments'][0]['id'],'text':'MP4 새 저장본'}])
        entered,resume=threading.Event(),threading.Event();original=self.manager._render
        def blocked(task,file):
            if file['id']=='video1':entered.set();resume.wait(5)
            return original(task,file)
        with patch.object(self.manager,'_render',blocked):
            task=self.start('mp4');self.assertTrue(entered.wait(5))
            self.store.save('video1',2,[{'id':result['segments'][0]['id'],'text':'준비 이후 새 문구'}])
            resume.set();self.assertEqual(self.wait(task['id'])['reused'],2)
        with self.store.connection() as db:
            saved=dict(db.execute("SELECT * FROM renders WHERE job_id='video1' AND revision=2").fetchone())
        self.assertIn('MP4 새 저장본',(Path(saved['path']).parent/'captions.srt').read_text(encoding='utf-8'))
        self.assertNotIn('준비 이후',(Path(saved['path']).parent/'captions.srt').read_text(encoding='utf-8'))
        self.client.get(f'/api/batch-downloads/{task["id"]}/file')
        self.source=Path('missing-test-source.mp4')
        with self.store.connection() as db:db.execute("UPDATE jobs SET path=? WHERE id='video1'",(str(self.source),))
        task=self.start('mp4');failed=self.wait(task['id'],'failed')
        self.assertEqual(failed['failed_video'],'교육영상01.mp4')
        self.source=ROOT/'test_runs/four-formats-20261013-142715/test-only.mp4'


if __name__ == '__main__': unittest.main()
