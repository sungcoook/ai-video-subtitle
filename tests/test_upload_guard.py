"""Small isolated uploads and simulated free-space/stream failures."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.requests import Request, ClientDisconnect
from starlette.formparsers import MultiPartException
from starlette.responses import JSONResponse
import starlette.formparsers as parsers

from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.upload_guard import UploadGuard, UploadLimit
from tests.test_app import video_bytes


class UploadRouteTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings=Settings(root=Path(self.temp.name))
        self.client=TestClient(create_app(self.settings,model_factory=lambda _:None),raise_server_exceptions=False)
        self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)
        self.headers={'X-Workspace-Token':self.client.get('/api/config').json()['token']}
        self.video=video_bytes(1)

    def post(self,files):
        return self.client.post('/api/uploads',headers=self.headers,
            files=[('files',(name,data,'video/mp4')) for name,data in files])

    def test_single_multiple_partial_and_old_api(self):
        self.assertEqual(self.post([('one.mp4',self.video)]).json()['accepted'],1)
        result=self.post([('two.mp4',self.video),('three.mp4',self.video),('bad.mp4',b'bad')]).json()
        self.assertEqual((result['accepted'],len(result['rejected'])),(2,1))
        self.assertEqual(len(list(self.settings.uploads.iterdir())),2)
        self.assertEqual(sorted(p.name for p in self.settings.uploads.rglob('*') if p.is_file()),
                         ['one.mp4','three.mp4','two.mp4'])

    def test_per_file_limit_preserved(self):
        self.settings.max_file_bytes=10
        result=self.post([('large.mp4',self.video)]).json()
        self.assertEqual(result['accepted'],0)
        self.assertFalse(list(self.settings.uploads.iterdir()))

    def test_request_total_rejected_before_copy(self):
        self.settings.upload_max_bytes=len(self.video)
        response=self.post([('one.mp4',self.video),('two.mp4',self.video)])
        self.assertEqual(response.status_code,413)
        self.assertFalse(list(self.settings.uploads.iterdir()))

    def test_temp_space_shortage_rejected_before_route(self):
        with patch('backend.app.upload_guard.shutil.disk_usage',return_value=SimpleNamespace(free=1)):
            response=self.post([('one.mp4',self.video)])
        self.assertEqual(response.status_code,507)
        self.assertFalse(list(self.settings.uploads.iterdir()))

    def test_final_space_failure_removes_earlier_and_partial_files(self):
        # preflight, first file chunk (uploads/data), second chunk fails.
        calls=0
        def space(*args):
            nonlocal calls
            calls+=1
            if calls==4:raise UploadLimit('test disk reserve',507)
        with patch('backend.app.main.check_space',side_effect=space):
            response=self.post([('one.mp4',self.video),('two.mp4',self.video)])
        self.assertEqual(response.status_code,507)
        self.assertFalse(list(self.settings.uploads.iterdir()))
        self.assertEqual(self.client.get('/api/batches').json(),[])

    def test_read_failure_after_commit_does_not_delete_registered_media(self):
        store=self.client.app.state.store
        with patch.object(store,'batch',side_effect=RuntimeError('post-commit read failure')):
            response=self.post([('one.mp4',self.video)])
        self.assertEqual(response.status_code,500)
        self.assertEqual(len(list(self.settings.uploads.iterdir())),1)
        self.assertEqual(len(store.batches()),1)


class UploadStreamTests(unittest.IsolatedAsyncioTestCase):
    async def exercise(self,chunks,limit=4*1024*1024,headers=(),disk=None):
        settings=Settings();settings.upload_max_bytes=limit
        settings.upload_reserve_bytes=10
        created=[];sent=[];original=parsers.SpooledTemporaryFile
        def spool(*args,**kwargs):
            file=original(*args,**kwargs);created.append(file);return file
        async def app(scope,receive,send):
            try:
                form=await Request(scope,receive).form()
                await form.close()
                response=JSONResponse({'ok':True})
            except (ClientDisconnect,MultiPartException):response=JSONResponse({'ok':False},400)
            await response(scope,receive,send)
        events=iter(chunks)
        async def receive():return next(events)
        async def send(message):sent.append(message)
        scope={'type':'http','method':'POST','path':'/api/uploads','headers':[
            (b'content-type',b'multipart/form-data; boundary=test'),*headers]}
        with patch('starlette.formparsers.SpooledTemporaryFile',side_effect=spool),patch(
                'backend.app.upload_guard.shutil.disk_usage',side_effect=disk or (lambda _:SimpleNamespace(free=10**10))):
            await UploadGuard(app,settings)(scope,receive,send)
        self.assertTrue(all(file.closed for file in created))
        return next(m['status'] for m in sent if m['type']=='http.response.start'),created

    async def test_chunked_limit_closes_spooled_file(self):
        body=b'--test\r\nContent-Disposition: form-data; name="files"; filename="qa.mp4"\r\n\r\n'+b'x'*(1024*1024+10)
        status,created=await self.exercise([
            {'type':'http.request','body':body,'more_body':True},
            {'type':'http.request','body':b'x'*200,'more_body':True}],limit=len(body)+100)
        self.assertEqual(status,413);self.assertEqual(len(created),1)

    async def test_disconnect_closes_spooled_file(self):
        body=b'--test\r\nContent-Disposition: form-data; name="files"; filename="qa.mp4"\r\n\r\n'+b'x'*(1024*1024+10)
        status,created=await self.exercise([
            {'type':'http.request','body':body,'more_body':True},{'type':'http.disconnect'}])
        self.assertEqual(status,400);self.assertEqual(len(created),1)

    async def test_temp_disk_shrinks_during_multipart(self):
        calls=0
        def disk(_):
            nonlocal calls
            calls+=1
            return SimpleNamespace(free=1 if calls>=7 else 10**10)
        body=b'--test\r\nContent-Disposition: form-data; name="files"; filename="qa.mp4"\r\n\r\n'+b'x'*(1024*1024+10)
        status,created=await self.exercise([
            {'type':'http.request','body':body,'more_body':True},
            {'type':'http.request','body':b'last\r\n--test--\r\n','more_body':False}],disk=disk)
        self.assertEqual(status,507);self.assertEqual(len(created),1)

    async def test_concurrent_upload_is_rejected_before_receiving(self):
        guard=UploadGuard(None,Settings());sent=[]
        guard.lock.acquire()
        async def receive():raise AssertionError('must not receive a second upload')
        async def send(message):sent.append(message)
        try:
            await guard({'type':'http','method':'POST','path':'/api/uploads'},receive,send)
        finally:guard.lock.release()
        self.assertEqual(sent[0]['status'],429)


if __name__=='__main__':unittest.main()
