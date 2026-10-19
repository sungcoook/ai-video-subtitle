"""Static delivery and prefixed routing on isolated workspaces, no inference."""
import re
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from fastapi.testclient import TestClient
from backend.app.config import ROOT, Settings
from backend.app.main import create_app


class StaticAssetTests(unittest.TestCase):
    def test_dynamic_viewport_declarations_have_classic_fallbacks(self):
        # Match source declarations: CSSOM retains only the winning declaration.
        found=0
        for path in (ROOT/'frontend').glob('*.css'):
            source=path.read_text(encoding='utf-8')
            for match in re.finditer(r'([\w-]+\s*:\s*[^;{}]*dvh[^;{}]*)(?=[;}])',source):
                declaration=match[0]
                self.assertTrue(source[:match.start()].rstrip().endswith(declaration.replace('dvh','vh')+';'),str(path))
                found+=1
        self.assertGreater(found,8)

    def test_root_and_prefix_assets_mime_cache_and_exact_case(self):
        for prefix in ('','/subtitle'):
            with self.subTest(prefix=prefix),tempfile.TemporaryDirectory() as directory:
                app=create_app(Settings(root=Path(directory),root_path=prefix),model_factory=lambda _:None)
                with TestClient(app) as client:
                    page=client.get(prefix+'/')
                    self.assertEqual(page.status_code,200)
                    self.assertEqual(page.headers['cache-control'],'no-store')
                    self.assertIn(f'<base href="{prefix}/">',page.text)
                    self.assertNotIn('style="display:none"',page.text)
                    refs=re.findall(r'(?:src|href)="(assets/[^"]+)"',page.text)
                    self.assertGreater(len(refs),20)
                    for ref in refs:
                        url=prefix+'/'+ref;response=client.get(url)
                        self.assertEqual(response.status_code,200,url)
                        self.assertEqual(response.headers['cache-control'],'no-cache')
                        self.assertIn('etag',response.headers)
                        local=ROOT/'frontend'/urlsplit(ref).path.removeprefix('assets/')
                        cursor=ROOT/'frontend'
                        for part in local.relative_to(cursor).parts:
                            self.assertIn(part,[p.name for p in cursor.iterdir()],ref)
                            cursor=cursor/part
                        suffix=local.suffix
                        expected={'.css':'text/css','.js':'text/javascript','.woff2':'font/woff2','.png':'image/png'}[suffix]
                        self.assertTrue(response.headers['content-type'].startswith(expected),(url,response.headers))
                    css=client.get(prefix+'/assets/tokens.css').text
                    font=re.search(r"url\('([^']+)'\)",css).group(1)
                    font_url=urljoin('http://testserver'+prefix+'/assets/tokens.css',font)
                    self.assertEqual(urlsplit(font_url).path,prefix+'/assets/fonts/pretendard/PretendardVariable.woff2')
                    response=client.get(font_url)
                    self.assertEqual(response.headers['content-type'],'font/woff2')
                    cached=client.get(font_url,headers={'If-None-Match':response.headers['etag']})
                    self.assertEqual(cached.status_code,304)
                    self.assertEqual(cached.headers['cache-control'],'no-cache')

    def test_prefix_preserves_api_cache_and_pre_multipart_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            settings=Settings(root=Path(directory),root_path='/subtitle',upload_max_bytes=16)
            with TestClient(create_app(settings,model_factory=lambda _:None)) as client:
                config=client.get('/subtitle/api/config')
                self.assertEqual(config.status_code,200)
                self.assertEqual(config.headers['cache-control'],'no-store')
                response=client.post('/subtitle/api/uploads',headers={'X-Workspace-Token':config.json()['token']},content=b'x'*17)
                self.assertEqual(response.status_code,413,response.text)
                self.assertEqual(list(settings.uploads.iterdir()),[])

    def test_prefix_stripping_proxy_static_mount(self):
        with tempfile.TemporaryDirectory() as directory:
            app=create_app(Settings(root=Path(directory),root_path='/subtitle'),model_factory=lambda _:None)
            async def proxy(scope,receive,send):
                if scope['type']=='http':
                    if scope['path'].startswith('/subtitle/'):
                        scope={**scope,'path':scope['path'][len('/subtitle'):],
                               'raw_path':scope['raw_path'][len(b'/subtitle'):]}
                return await app(scope,receive,send)
            with TestClient(proxy) as client:
                self.assertIn('<base href="/subtitle/">',client.get('/subtitle/').text)
                for path in ('tokens.css','app.js','fonts/pretendard/PretendardVariable.woff2'):
                    response=client.get('/subtitle/assets/'+path)
                    self.assertEqual(response.status_code,200,response.text[:100] if 'text' in response.headers.get('content-type','') else response.status_code)
                self.assertEqual(client.get('/subtitle/api/config').headers['cache-control'],'no-store')

    def test_explicit_host_allowlist_and_invalid_prefix(self):
        with tempfile.TemporaryDirectory() as directory:
            settings=Settings(root=Path(directory),allowed_hosts=('testserver','subtitle.internal'))
            with TestClient(create_app(settings,model_factory=lambda _:None)) as client:
                self.assertEqual(client.get('/',headers={'Host':'subtitle.internal'}).status_code,200)
                self.assertEqual(client.get('/',headers={'Host':'unapproved.invalid'}).status_code,400)
        for prefix in ('http://other.invalid','//other.invalid','/../escape','/a/./b','/a"bad'):
            with self.assertRaises(ValueError):create_app(Settings(root_path=prefix))

    def test_prefix_upload_source_edit_and_download(self):
        from tests.test_app import video_bytes
        content=video_bytes(1)
        with tempfile.TemporaryDirectory() as directory:
            app=create_app(Settings(root=Path(directory),root_path='/subtitle'),model_factory=lambda _:None)
            with TestClient(app) as client:
                headers={'X-Workspace-Token':client.get('/subtitle/api/config').json()['token']}
                uploaded=client.post('/subtitle/api/uploads',headers=headers,files={'files':('qa.mp4',content,'video/mp4')},data={'relative_paths':'["qa.mp4"]'})
                self.assertEqual(uploaded.status_code,200,uploaded.text)
                batch=uploaded.json()['batch'];job=batch['jobs'][0]['id']
                self.assertEqual(client.get(f'/subtitle/api/videos/{job}/source').content,content)
                store=app.state.store;store.start(batch['id'],'small')
                store.complete(job,[dict(start=0,end=.8,text='ORIGINAL')]);store.finish_batch(batch['id'])
                sid=store.result(job)['segments'][0]['id']
                saved=client.put(f'/subtitle/api/videos/{job}/subtitles',headers=headers,json=dict(revision=0,changes=[dict(id=sid,text='SAVED')]))
                self.assertEqual(saved.status_code,200,saved.text)
                for fmt in ('txt','srt','vtt','smi'):
                    response=client.get(f'/subtitle/api/videos/{job}/download?format={fmt}')
                    self.assertEqual(response.status_code,200)
                    self.assertIn(b'SAVED',response.content)


if __name__=='__main__':unittest.main()
