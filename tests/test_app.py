import hashlib
import io
import json
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

import av
import numpy as np
from fastapi.testclient import TestClient

from backend.app.config import ROOT, Settings
from backend.app.main import create_app
from backend.app.store import DomainError, Store, export_text, natural_key, safe_relative, timestamp


def video_bytes(duration=1):
    buffer = io.BytesIO()
    with av.open(buffer, mode='w', format='mp4') as output:
        stream = output.add_stream('mpeg4', rate=10)
        stream.width, stream.height, stream.pix_fmt = 320, 180, 'yuv420p'
        for _ in range(int(duration * 10)):
            frame = av.VideoFrame.from_ndarray(np.zeros((180, 320, 3), dtype=np.uint8), format='rgb24')
            for packet in stream.encode(frame):
                output.mux(packet)
        for packet in stream.encode():
            output.mux(packet)
    return buffer.getvalue()


class AppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.video = video_bytes(2)

    def setUp(self):
        (ROOT / 'data/qa').mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / 'data/qa')
        self.settings = Settings(root=Path(self.temp.name), max_file_bytes=2*1024*1024, max_files=10)
        self.settings.ffmpeg = Settings().ffmpeg
        self.active = 0
        self.max_active = 0
        self.calls = []
        self.gate = threading.Event()
        self.gate.set()
        owner = self

        class Model:
            def transcribe(self, path, **kwargs):
                owner.assertEqual(kwargs, {'language': 'ko', 'task': 'transcribe', 'beam_size': 5, 'vad_filter': True})
                def generate():
                    owner.active += 1
                    owner.max_active = max(owner.max_active, owner.active)
                    owner.calls.append(str(Path(path)))
                    try:
                        if not owner.gate.wait(5):
                            raise RuntimeError('test timeout')
                        if getattr(owner, 'fail_first', False):
                            owner.fail_first = False
                            raise RuntimeError('controlled inference failure')
                        yield SimpleNamespace(start=0.1, end=0.9, text='자막 테스트입니다.')
                        time.sleep(.04)
                        yield SimpleNamespace(start=1.0, end=1.8, text='변경 없는 구간입니다.')
                    finally:
                        owner.active -= 1
                return generate(), SimpleNamespace(duration=2)
        self.client = TestClient(create_app(self.settings, model_factory=lambda _: Model()), raise_server_exceptions=False)
        self.client.__enter__()
        self.config = self.client.get('/api/config').json()
        self.headers = {'X-Workspace-Token': self.config['token']}

    def tearDown(self):
        self.gate.set()
        self.client.__exit__(None, None, None)
        self.temp.cleanup()

    def upload(self, names, paths=None, batch_id=''):
        return self.client.post('/api/uploads', headers=self.headers,
            files=[('files',(n,self.video,'video/mp4')) for n in names],
            data={'relative_paths': json.dumps(paths or names), 'batch_id': batch_id})

    def process(self, batch):
        response = self.client.post(f"/api/batches/{batch['id']}/start", headers=self.headers, json={'model':'turbo'})
        self.assertEqual(response.status_code, 200, response.text)
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            result = self.client.get(f"/api/batches/{batch['id']}").json()
            if result['state'] != 'running':
                return result
            time.sleep(.02)
        self.fail('worker timeout')

    def test_registration_sort_and_no_autostart(self):
        response = self.upload(['video10.mp4','video2.mp4','video2.mp4'],
                               ['folder/video10.mp4','z/video2.mp4','a/video2.mp4'])
        self.assertEqual(response.status_code,200)
        batch=response.json()['batch']
        self.assertEqual([j['relative_path'] for j in batch['jobs']],['a/video2.mp4','z/video2.mp4','folder/video10.mp4'])
        self.assertEqual({j['state'] for j in batch['jobs']},{'waiting'})
        self.assertFalse(self.calls)
        self.assertTrue(all('path' not in j and 'digest' not in j for j in batch['jobs']))
        self.assertEqual(len(set(j['id'] for j in batch['jobs'])),3)
        result=self.process(batch)
        self.assertEqual(result['completed'],3)
        self.assertEqual(self.max_active,1)
        self.assertEqual(self.calls,[self.client.app.state.store.job(j['id'])['path'] for j in batch['jobs']])

    def test_invalid_files_paths_and_limits(self):
        response=self.client.post('/api/uploads',headers=self.headers,
            files=[('files',('broken.mp4',b'bad','video/mp4')),('files',('document.txt',b'hello','text/plain'))])
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['accepted'],0)
        self.assertEqual(len(response.json()['rejected']),2)
        for value in ('../video.mp4','/video.mp4','C:/video.mp4','a/../video.mp4','a//video.mp4'):
            self.assertEqual(self.upload(['video.mp4'],[value]).json()['accepted'],0)
        self.assertFalse(list(self.settings.uploads.glob('*')))
        self.assertEqual(self.upload(['a.mp4']*11).status_code,400)
        self.settings.max_file_bytes=10
        self.assertEqual(self.upload(['large.mp4']).json()['accepted'],0)

    def test_start_idempotency_progress_and_failure_continuation(self):
        self.fail_first=True
        self.gate.clear()
        batch=self.upload(['video10.mp4','video2.mp4']).json()['batch']
        url=f"/api/batches/{batch['id']}/start"
        self.assertEqual(self.client.post(url,headers=self.headers,json={'model':'turbo'}).status_code,200)
        self.assertEqual(self.client.post(url,headers=self.headers,json={'model':'turbo'}).status_code,409)
        current=self.client.get(f"/api/batches/{batch['id']}").json()
        self.assertLess(current['progress'],1)
        self.assertEqual(self.upload(['extra.mp4'],batch_id=batch['id']).status_code,409)
        self.gate.set()
        self.client.app.state.worker.queue.join()
        result=self.client.get(f"/api/batches/{batch['id']}").json()
        self.assertEqual((result['state'],result['completed'],result['failed']),('partial',1,1))
        failed=next(j for j in result['jobs'] if j['state']=='failed')
        self.assertEqual(self.client.post(f"/api/videos/{failed['id']}/retry",headers=self.headers).status_code,200)
        self.client.app.state.worker.queue.join()
        self.assertEqual(self.client.get(f"/api/batches/{batch['id']}").json()['completed'],2)

    def test_save_conflict_original_export_and_persistence(self):
        batch=self.process(self.upload(['한글 (시험) #영상.mp4']).json()['batch'])
        jid=batch['jobs'][0]['id']
        url=f'/api/videos/{jid}/subtitles'
        result=self.client.get(url).json()
        original=result['segments'][0]['original_text']
        sid=result['segments'][0]['id']
        response=self.client.put(url,headers=self.headers,json={'revision':0,'changes':[{'id':sid,'text':'수정한 한국어 문구입니다.'}]})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['job']['revision'],1)
        self.assertEqual(response.json()['segments'][0]['original_text'],original)
        self.assertEqual(self.client.put(url,headers=self.headers,json={'revision':0,'changes':[]}).status_code,409)
        self.assertEqual(self.client.put(url,headers=self.headers,json={'revision':1,'changes':[{'id':'wrong','text':'test'}]}).status_code,400)
        self.assertEqual(self.client.put(url,headers=self.headers,json={'revision':1,'changes':[{'id':sid,'text':'bad\n\ntext'}]}).status_code,400)
        self.assertEqual(self.client.put(url,headers=self.headers,json={'revision':1,'changes':[{'id':sid,'text':'', 'start':0}]}).status_code,422)
        text=self.client.get(f'/api/videos/{jid}/download?format=txt')
        srt=self.client.get(f'/api/videos/{jid}/download?format=srt')
        self.assertTrue(text.content.startswith(b'\xef\xbb\xbf'))
        self.assertIn('수정한 한국어 문구입니다.',text.content.decode('utf-8-sig'))
        self.assertIn('수정한 한국어 문구입니다.',srt.content.decode('utf-8'))
        self.assertIn('00:00:00,100 --> 00:00:00,900',srt.text)
        self.assertIn("filename*=UTF-8''",text.headers['content-disposition'])
        self.assertEqual(self.client.get(f'/api/videos/{jid}/download?format=bad').status_code,400)
        reopened=Store(self.settings.data/'workspace.sqlite3')
        self.assertEqual(reopened.result(jid)['segments'][0]['saved_text'],'수정한 한국어 문구입니다.')
        with reopened.connection() as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute('UPDATE segments SET original_text=? WHERE id=?',('overwrite',sid))

    def test_security_and_incomplete_results(self):
        self.assertEqual(self.client.post('/api/uploads').status_code,403)
        self.assertEqual(self.client.post('/api/uploads',headers={**self.headers,'Origin':'https://other.example'}).status_code,403)
        self.assertEqual(self.client.get('/api/config',headers={'Host':'other.example'}).status_code,400)
        batch=self.upload(['video.mp4']).json()['batch']
        jid=batch['jobs'][0]['id']
        self.assertEqual(self.client.get(f'/api/videos/{jid}/download?format=srt').status_code,409)
        self.assertEqual(self.client.put(f'/api/videos/{jid}/subtitles',headers=self.headers,json={'revision':0,'changes':[]}).status_code,409)
        self.assertEqual(self.client.get('/api/videos/missing/subtitles').status_code,404)
        self.assertEqual(self.client.get('/').status_code,200)
        self.assertEqual(self.client.get('/assets/app.js').status_code,200)

    def test_recovery_and_second_instance_lock(self):
        batch=self.upload(['video.mp4']).json()['batch']
        store=self.client.app.state.store
        store.start(batch['id'],'turbo')
        store.recover()
        self.assertEqual(store.batch(batch['id'])['state'],'interrupted')
        self.assertEqual(store.batch(batch['id'])['jobs'][0]['state'],'failed')
        with self.assertRaises(RuntimeError):
            with TestClient(create_app(self.settings)):
                pass

    def test_mp4_real_burn_in_snapshot_and_original_unchanged(self):
        if not self.config['ffmpeg']['available']:
            self.skipTest('FFmpeg not ready')
        batch=self.process(self.upload(['한글 (시험) #영상.mp4']).json()['batch'])
        jid=batch['jobs'][0]['id']
        store=self.client.app.state.store
        source=Path(store.job(jid)['path'])
        digest=hashlib.sha256(source.read_bytes()).hexdigest()
        response=self.client.post(f'/api/videos/{jid}/render',headers=self.headers,json={'revision':0})
        self.assertEqual(response.status_code,200,response.text)
        rid=response.json()['id']
        duplicate=self.client.post(f'/api/videos/{jid}/render',headers=self.headers,json={'revision':0})
        self.assertEqual(duplicate.json()['id'],rid)
        self.client.app.state.worker.queue.join()
        render=self.client.get(f'/api/renders/{rid}').json()
        self.assertEqual(render['state'],'completed',render)
        self.assertNotIn('path',render)
        download=self.client.get(f'/api/renders/{rid}/download')
        self.assertEqual(download.status_code,200)
        with av.open(io.BytesIO(download.content)) as container:
            frames=list(container.decode(video=0))
        pixels=frames[3].to_ndarray(format='rgb24')
        self.assertGreater(int(pixels.max()),80,'subtitle pixels must be present on black frame')
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(),digest)

    def test_missing_completed_render_is_not_reused(self):
        batch=self.process(self.upload(['render-cache.mp4']).json()['batch'])
        jid=batch['jobs'][0]['id']
        store=self.client.app.state.store
        stale_id='stale-render'
        missing=Path(self.temp.name)/'outputs'/'missing.mp4'
        with store.connection() as db:
            db.execute("INSERT INTO renders VALUES (?,?,?,'completed',?,NULL,?)",
                       (stale_id,jid,0,str(missing),time.time()))
        render,srt=store.create_render(jid,0)
        self.assertNotEqual(render['id'],stale_id)
        self.assertEqual(render['state'],'queued')
        self.assertIn('00:00:00,100 --> 00:00:00,900',srt.decode('utf-8'))
        self.assertEqual(store.render(stale_id)['state'],'failed')


class HelpersTests(unittest.TestCase):
    def test_time_rounding_and_natural_sort(self):
        self.assertEqual(timestamp(59.9996),'00:01:00,000')
        self.assertEqual(timestamp(3601.23),'01:00:01,230')
        self.assertEqual(sorted(['video10','video2'],key=natural_key),['video2','video10'])

    def test_exact_ten_second_gap_is_preserved_in_all_text_formats(self):
        segments = [
            {'start':0, 'end':2, 'saved_text':'첫 자막 <기호> & 한글'},
            {'start':12, 'end':14, 'saved_text':'둘째 자막'},
        ]
        txt = export_text(segments, 'txt').decode('utf-8-sig')
        srt = export_text(segments, 'srt').decode('utf-8')
        vtt = export_text(segments, 'vtt').decode('utf-8')
        smi = export_text(segments, 'smi').decode('utf-8')
        self.assertEqual(txt, '첫 자막 <기호> & 한글\n둘째 자막\n')
        self.assertIn('00:00:00,000 --> 00:00:02,000', srt)
        self.assertIn('00:00:12,000 --> 00:00:14,000', srt)
        self.assertIn('00:00:00.000 --> 00:00:02.000', vtt)
        self.assertIn('00:00:12.000 --> 00:00:14.000', vtt)
        self.assertNotIn('00:00:02.000 --> 00:00:12.000', vtt)
        self.assertIn('<SYNC Start="2000"><P Class="KRCC">&nbsp;</P></SYNC>', smi)
        self.assertIn('<SYNC Start="12000"><P Class="KRCC">둘째 자막</P></SYNC>', smi)


if __name__=='__main__':
    unittest.main(verbosity=2)
