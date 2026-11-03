"""main·upload_routes·video_routes·instance_lock 의 API 화이트박스 경로 검사.

- 앱 생성 가드(root_path, 데이터 폴더 단일 실행 잠금 Windows·POSIX), 출처·토큰 검사, 오류 응답, 정적 파일.
- 업로드: 파일별 거절(W17 한 파일의 OSError 는 그 파일만), 거절 파일 정리 실패 허용.
- 영상 라우트: 휴지통 영상 검토 410(W16), MP4 렌더 제출 실패 시 queued 행을 남기지 않음(W18).
임시 작업 폴더만 쓴다. 용어 사전도 임시 폴더를 가리키고, 인식 모델은 가짜이거나 없는 것으로 바꾼다.
"""
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import instance_lock as instance_lock_module
from backend.app import main as main_module
from backend.app import upload_routes as upload_routes_module
from backend.app.config import Settings
from backend.app.main import create_app, ffmpeg_status


class ApiBase(unittest.TestCase):
    model_factory = staticmethod(lambda _: None)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        env = patch.dict(os.environ, {'SUBTITLE_TERM_DICTIONARY': str(self.root / 'terms.csv')})
        env.start()
        self.addCleanup(env.stop)
        self.settings = self.make_settings()
        self.callbacks = []
        self.app = create_app(self.settings, model_factory=self.model_factory,
                              shutdown_callback=self.shutdown_callback(), **self.app_options())
        self.client = TestClient(self.app, raise_server_exceptions=False, client=self.client_address())
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))
        self.store = self.app.state.store
        self.headers = {'X-Workspace-Token': self.client.get('/api/config').json()['token']}
        submit = patch.object(self.app.state.worker, 'submit_batch')
        submit.start()
        self.addCleanup(submit.stop)

    def make_settings(self):
        return Settings(root=self.root)

    def app_options(self):
        return {}

    def shutdown_callback(self):
        return None

    def client_address(self):
        return ('127.0.0.1', 50000)

    def post(self, url, **kwargs):
        return self.client.post(url, headers=self.headers, **kwargs)

    def job(self, jid='job', start=True):
        source = self.root / f'{jid}.mp4'
        source.write_bytes(b'synthetic')
        bid = self.store.register([dict(id=jid, name=source.name, relative_path=source.name, path=source,
                                        digest='a' * 64, duration=10)])
        if start:
            self.store.start(bid, 'turbo', 1)
        return bid

    def completed(self, jid='job'):
        bid = self.job(jid)
        self.store.claim_job(jid)
        self.store.complete(jid, [dict(start=0, end=1, text='하나'), dict(start=1, end=2, text='둘')])
        self.store.finish_batch(bid)
        return bid


class FfmpegStatusTests(unittest.TestCase):
    def status(self, run=None, exe='ffmpeg'):
        settings = SimpleNamespace(ffmpeg=lambda: exe)
        with patch.object(main_module.subprocess, 'run', side_effect=run):
            return ffmpeg_status(settings)

    def test_each_outcome(self):
        self.assertFalse(self.status(exe=None)['available'])
        def ok(*a, **k):
            return SimpleNamespace(returncode=0, stdout=' ... subtitles  V->V ')
        self.assertEqual(self.status(ok), {'available': True, 'reason': None})
        self.assertIn('libass', self.status(lambda *a, **k: SimpleNamespace(returncode=1, stdout=' subtitles '))['reason'])
        self.assertIn('libass', self.status(lambda *a, **k: SimpleNamespace(returncode=0, stdout='none'))['reason'])
        for error in (OSError('x'), subprocess.TimeoutExpired('ffmpeg', 15)):
            self.assertIn('실행에 실패', self.status(error)['reason'])


class CreateAppGuardTests(unittest.TestCase):
    def test_unsafe_root_path_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            for value in ('sub', '/a/..', '/a b', '/./x'):
                settings = Settings(root=Path(temp), root_path=value)
                with self.assertRaises(ValueError, msg=value):
                    create_app(settings, model_factory=lambda _: None)

    def test_second_instance_on_same_data_folder_is_refused(self):
        with tempfile.TemporaryDirectory() as temp, \
             patch.dict(os.environ, {'SUBTITLE_TERM_DICTIONARY': str(Path(temp) / 't.csv')}):
            settings = Settings(root=Path(temp))
            with TestClient(create_app(settings, model_factory=lambda _: None)):
                with self.assertRaisesRegex(RuntimeError, '이미 실행 중'):
                    with TestClient(create_app(settings, model_factory=lambda _: None)):
                        pass

    def test_relaunch_reuses_existing_lock_byte(self):
        with tempfile.TemporaryDirectory() as temp,              patch.dict(os.environ, {'SUBTITLE_TERM_DICTIONARY': str(Path(temp) / 't.csv')}):
            settings = Settings(root=Path(temp))
            for _ in range(2):
                with TestClient(create_app(settings, model_factory=lambda _: None)) as client:
                    self.assertEqual(client.get('/api/config').status_code, 200)
            self.assertEqual((settings.data / 'instance.lock').read_bytes(), b'0')

    def test_failed_startup_releases_lock_without_services(self):
        with tempfile.TemporaryDirectory() as temp,              patch.dict(os.environ, {'SUBTITLE_TERM_DICTIONARY': str(Path(temp) / 't.csv')}):
            settings = Settings(root=Path(temp))
            with patch.object(main_module, 'Store', side_effect=OSError('disk')):
                with self.assertRaises(OSError):
                    with TestClient(create_app(settings, model_factory=lambda _: None)):
                        pass
            with TestClient(create_app(settings, model_factory=lambda _: None)) as client:  # lock was released
                self.assertEqual(client.get('/api/config').status_code, 200)

    def test_posix_lock_paths(self):
        calls = []
        fcntl = ModuleType('fcntl')
        fcntl.LOCK_EX, fcntl.LOCK_NB, fcntl.LOCK_UN = 1, 2, 8
        fcntl.flock = lambda file, flags: calls.append(flags)
        posix_os = SimpleNamespace(name='posix', getenv=os.getenv)
        with tempfile.TemporaryDirectory() as temp, \
             patch.dict(os.environ, {'SUBTITLE_TERM_DICTIONARY': str(Path(temp) / 't.csv')}), \
             patch.dict(sys.modules, {'fcntl': fcntl}), patch.object(instance_lock_module, 'os', posix_os):
            settings = Settings(root=Path(temp))
            with TestClient(create_app(settings, model_factory=lambda _: None)) as client:
                self.assertEqual(client.get('/api/config').status_code, 200)
            self.assertEqual(calls, [3, 8])
            def busy(file, flags): raise OSError('locked')
            fcntl.flock = busy
            with self.assertRaisesRegex(RuntimeError, '이미 실행 중'):
                with TestClient(create_app(settings, model_factory=lambda _: None)):
                    pass


class SummaryFactoryOnlyTests(ApiBase):
    def app_options(self):
        from backend.app.analysis_model import LlamaTextModel
        from backend.app.analysis_model_spec import SUMMARY_SPEC
        return {'summary_factory': lambda settings: LlamaTextModel(settings, spec=SUMMARY_SPEC)}

    def test_separate_analysis_model_is_created(self):
        from backend.app.analysis_model import LlamaTextModel
        self.assertIsInstance(self.app.state.analyses.model, LlamaTextModel)
        self.assertEqual(self.client.get('/api/config').status_code, 200)


class GuardMiddlewareTests(ApiBase):
    def test_origin_and_token_checks(self):
        url = '/api/batches/x/stop'
        self.assertEqual(self.client.post(url, headers={**self.headers, 'Origin': 'http://[::1'}).status_code, 403)
        self.assertEqual(self.client.post(url, headers={**self.headers, 'Origin': 'http://evil'}).status_code, 403)
        self.assertEqual(self.client.post(url, headers={**self.headers, 'Origin': 'http://testserver/x'}).status_code, 403)
        self.assertEqual(self.client.post(url, headers={'X-Workspace-Token': 'wrong'}).status_code, 403)
        self.assertEqual(self.client.post(url).status_code, 403)   # 토큰 없음
        # 낯선 Host(DNS 리바인딩)는 토큰이 맞아도 TrustedHost 가 400 으로 거부한다
        self.assertEqual(self.client.post(url, headers={**self.headers, 'Host': 'evil.example'}).status_code, 400)
        self.assertEqual(self.client.get('/api/config', headers={'Host': 'evil.example'}).status_code, 400)
        ok = self.client.post(url, headers={**self.headers, 'Origin': 'http://testserver'})
        self.assertEqual(ok.status_code, 404)
        self.assertEqual(ok.headers['Cache-Control'], 'no-store')

    def test_unexpected_errors_are_generic(self):
        with patch.object(self.store, 'result', side_effect=RuntimeError('secret path C:/x')):
            response = self.client.get('/api/videos/job/subtitles')
        self.assertEqual(response.status_code, 500)
        self.assertNotIn('secret', response.text)

    def test_static_assets_mime_and_missing(self):
        response = self.client.get('/assets/app.js')
        self.assertEqual((response.status_code, response.headers['content-type']), (200, 'text/javascript; charset=utf-8'))
        self.assertEqual(response.headers['cache-control'], 'no-cache')
        self.assertEqual(self.client.get('/assets/missing.css').status_code, 404)
        cached = self.client.get('/assets/app.js', headers={'If-None-Match': response.headers['etag']})
        self.assertEqual(cached.status_code, 304)
        self.assertEqual(self.client.get('/assets/favicon.ico').status_code in (200, 404), True)

    def test_index_injects_base_and_nonce(self):
        response = self.client.get('/')
        self.assertIn('<base href="/">', response.text)
        self.assertNotIn('__WAVE_STYLE_NONCE__', response.text)


class RootPathTests(ApiBase):
    def make_settings(self):
        return Settings(root=self.root, root_path='/sub')

    def test_prefix_is_added_once(self):
        self.assertEqual(self.client.get('/api/config').status_code, 200)
        self.assertEqual(self.client.get('/sub/api/config').status_code, 200)
        self.assertIn('<base href="/sub/">', self.client.get('/').text)
        self.assertEqual(self.client.get('/assets/app.js').status_code, 200)


class ShutdownTests(ApiBase):
    def shutdown_callback(self):
        return lambda: self.callbacks.append('stopped')

    def test_shutdown_once_then_block_writes(self):
        first = self.post('/api/server/shutdown')
        self.assertEqual((first.status_code, self.callbacks), (202, ['stopped']))
        self.assertEqual(self.post('/api/server/shutdown').json(), {'stopping': True})
        self.assertEqual(self.post('/api/batches/x/stop').status_code, 503)
        self.assertTrue(self.client.get('/api/config').json()['shutdown_requested'])


class RemoteShutdownTests(ApiBase):
    def client_address(self):
        return ('testclient', 50000)

    def test_non_ip_client_is_not_local(self):
        self.assertEqual(self.post('/api/server/shutdown').status_code, 403)


class NoCallbackShutdownTests(ApiBase):
    def test_launcher_without_callback(self):
        self.assertEqual(self.post('/api/server/shutdown').status_code, 503)


class UploadRouteTests(ApiBase):
    def make_settings(self):
        return Settings(root=self.root, max_files=2, upload_max_bytes=10_000)

    def upload(self, files, **data):
        return self.post('/api/uploads', files=[('files', f) for f in files], data=data)

    def test_request_shape_errors(self):
        one = ('a.mp4', io.BytesIO(b'x'), 'video/mp4')
        self.assertEqual(self.upload([one], relative_paths='{').status_code, 400)
        self.assertEqual(self.upload([one], relative_paths='{}').status_code, 400)
        self.assertEqual(self.upload([one], relative_paths='["a.mp4","b.mp4"]').status_code, 400)
        self.assertEqual(self.upload([one], relative_paths='[1]').status_code, 400)
        many = [(f'{i}.mp4', io.BytesIO(b'x'), 'video/mp4') for i in range(3)]
        self.assertIn('최대 2개', self.upload(many).json()['detail'])
        big = ('a.mp4', io.BytesIO(b'x' * 20_000), 'video/mp4')
        self.assertEqual(self.upload([big]).status_code, 413)

    def test_os_error_rejects_only_that_file(self):
        # Regression: an OSError for one file failed the whole request and dropped accepted files.
        from backend.app.upload_transfer import UploadBudget
        real = UploadBudget.copy
        def copy(budget, stream, output, digest):
            if output.name.endswith('bad.mp4'):
                raise PermissionError('locked by antivirus')
            return real(budget, stream, output, digest)
        with patch.object(UploadBudget, 'copy', copy), patch.object(upload_routes_module, 'probe', return_value=1.0):
            body = self.upload([('good.mp4', io.BytesIO(b'x'), 'video/mp4'),
                                ('bad.mp4', io.BytesIO(b'x'), 'video/mp4')]).json()
        self.assertEqual(body['accepted'], 1)
        self.assertEqual([r['name'] for r in body['rejected']], ['bad.mp4'])
        self.assertNotIn('antivirus', body['rejected'][0]['reason'])
        self.assertEqual([j['name'] for j in body['batch']['jobs']], ['good.mp4'])
        self.assertFalse(any(p.name.endswith('bad.mp4') for p in self.settings.uploads.rglob('*')))

    def test_rejected_file_cleanup_failure_is_tolerated(self):
        from backend.app.upload_storage import UploadStorage
        with patch.object(upload_routes_module, 'probe', side_effect=main_module.DomainError('손상')),              patch.object(UploadStorage, 'discard', side_effect=[OSError('locked'), None]):
            body = self.upload([('a.mp4', io.BytesIO(b'x'), 'video/mp4')]).json()
        self.assertEqual((body['accepted'], body['rejected'][0]['reason']), (0, '손상'))

    def test_per_file_rejections_and_started_batch(self):
        response = self.upload([('a.mp4', io.BytesIO(b'x'), 'video/mp4'), ('b.txt', io.BytesIO(b'x'), 'text/plain')],
                               relative_paths='["dir/other.mp4","b.txt"]')
        body = response.json()
        self.assertEqual((body['accepted'], body['batch']), (0, None))
        self.assertIn('파일명과 상대 경로', body['rejected'][0]['reason'])
        self.assertIn('확장자', body['rejected'][1]['reason'])
        bid = self.job()
        self.assertEqual(self.upload([('a.mp4', io.BytesIO(b'x'), 'video/mp4')], batch_id=bid).status_code, 409)
        draft = self.job('draft', start=False)
        body = self.upload([('c.mp4', io.BytesIO(b'not video'), 'video/mp4')], batch_id=draft).json()
        self.assertEqual((body['accepted'], body['batch']['id']), (0, draft))


class BatchRouteTests(ApiBase):
    def test_stop_reset_plan_and_reset_routes(self):
        bid = self.job()
        response = self.post(f'/api/batches/{bid}/stop')
        self.assertEqual((response.status_code, response.json()['state']), (200, 'stopped'))
        self.assertIn('worker', response.json())
        self.assertIn(self.client.get(f'/api/batches/{bid}/reset-plan').status_code, (200, 409))
        self.assertIn(self.post(f'/api/batches/{bid}/reset', json={'plan_key': '0' * 64, 'confirm': True}).status_code,
                      (409, 400))

    def test_clip_retry_cancel_route(self):
        self.assertEqual(self.post('/api/clip-retries/missing/cancel').status_code, 404)
        self.assertEqual(self.post('/api/videos/missing/clip-retry', json={'revision': 0, 'segment_id': 'x'}).status_code, 404)


class MissingModelTests(ApiBase):
    model_factory = None

    def setUp(self):
        super().setUp()
        missing = patch.object(self.settings, 'model_path', return_value=None)
        missing.start()
        self.addCleanup(missing.stop)

    def test_restart_checks_only_stopped_jobs_with_available_model(self):
        bid = self.job('a')
        self.store.claim_job('a')
        self.store.complete('a', [dict(start=0, end=1, text='자막')])
        source = self.root / 'b.mp4'
        source.write_bytes(b'x')
        self.store.request_stop(bid)
        with self.store.connection() as db:
            db.execute("UPDATE batches SET state='stopped'")
            db.execute("INSERT INTO jobs (id,batch_id,name,relative_path,path,digest,position,state,model,duration) "
                       "VALUES ('b',?,'b.mp4','b.mp4',?,?,1,'stopped',?,1)", (bid, str(source), 'a' * 64,
                                                                              self.store.job('a')['model_repo']))
        with patch.object(self.settings, 'model_path', return_value=self.root):
            self.assertEqual(self.post(f'/api/batches/{bid}/restart').status_code, 200)
        self.app.state.worker.submit_batch.assert_called_once_with(bid)

    def test_start_restart_retry_require_local_model(self):
        draft = self.job('a', start=False)
        response = self.post(f'/api/batches/{draft}/start', json={'model': 'small'})
        self.assertEqual(response.status_code, 409)
        self.assertIn('SUBTITLE_MODEL_SMALL', response.json()['detail'])
        bid = self.job('b')
        self.store.request_stop(bid)
        self.assertEqual(self.post(f'/api/batches/{bid}/restart').status_code, 409)
        with self.store.connection() as db:
            db.execute("UPDATE batches SET state='failed' WHERE id=?", (bid,))
            db.execute("UPDATE jobs SET state='failed' WHERE id='b'")
        response = self.post('/api/videos/b/retry')
        self.assertEqual(response.status_code, 409)
        self.assertIn('로컬 모델 파일이 없습니다', response.json()['detail'])


class VideoRouteTests(ApiBase):
    def test_source_mime_and_missing_file(self):
        self.job()
        response = self.client.get('/api/videos/job/source')
        self.assertEqual((response.status_code, response.headers['content-type']), (200, 'video/mp4'))
        with self.store.connection() as db:
            other = self.root / 'clip.bin'
            other.write_bytes(b'x')
            db.execute('UPDATE jobs SET path=?', (str(other),))
        self.assertEqual(self.client.get('/api/videos/job/source').headers['content-type'], 'application/octet-stream')
        with patch('backend.app.file_safety.regular_media_file', return_value=self.root / 'gone.mp4'):
            self.assertEqual(self.client.get('/api/videos/job/source').status_code, 404)

    def test_review_guards(self):
        self.completed()
        ids = [row['id'] for row in self.store.segments('job')]
        def review(segments, revision=0, jid='job'):
            return self.post(
                    f'/api/videos/{jid}/review', json={'revision': revision, 'segments': segments})
        self.assertEqual(review([dict(id=ids[0], text='a')], revision=1).status_code, 409)
        for segments in ([dict(id=ids[0], text='a'), dict(id=ids[0], text='b')],
                         [dict(id='unknown', text='a')],
                         [dict(id=ids[0], text='가' * 1000), dict(id=ids[1], text='가' * 1000),
                          dict(id='draft:' + 'a' * 32, text='가')]):
            self.assertEqual(review(segments).status_code, 400)
        # Guards pass; the temp dictionary is absent, so the review service itself answers.
        accepted = review([dict(id=ids[0], text='하나'), dict(id='draft:' + 'b' * 32, text='새')])
        self.assertNotIn(accepted.status_code, (400, 409, 410))
        self.assertEqual(review([dict(id=ids[0], text='a')], jid='missing').status_code, 404)

    def test_review_of_trashed_job_is_gone(self):
        # Regression: review read store.job() without the history trash check.
        bid = self.completed()
        with self.store.connection() as db:
            db.execute('UPDATE batches SET history_deleted_at=1 WHERE id=?', (bid,))
        row = self.store.segments('job')[0]
        response = self.post('/api/videos/job/review', json={'revision': 0, 'segments': [dict(id=row['id'], text='하나')]})
        self.assertEqual(response.status_code, 410)

    def test_download_preview_and_dictionary_routes(self):
        pending = self.job('pending')
        self.assertEqual(self.client.get('/api/videos/pending/download', params={'format': 'srt'}).status_code, 409)
        self.store.request_stop(pending)
        self.completed()
        for fmt, encoding in (('txt', 'utf-8'), ('smi', 'cp949'), ('vtt', 'utf-8')):
            response = self.post('/api/videos/job/preview', params={'format': fmt, 'encoding': encoding},
                                 json={'revision': 0, 'changes': []})
            self.assertEqual(response.status_code, 200, fmt)
            self.assertIn('하나', response.json()['text'])
        self.assertIn(self.post('/api/videos/job/dictionary-candidates', json={'revision': 1}).status_code, (200, 409, 503))
        pair = {'incorrect': '하나', 'correct': '한'}
        self.assertIn(self.post('/api/videos/job/dictionary-register', json={
            'revision': 1, 'dictionary_version': '0' * 64, 'pairs': [pair], 'excluded_pairs': [pair]}).status_code, (200, 409, 503))
        self.assertFalse((self.root / 'terms.csv').exists())

    def test_render_routes(self):
        self.completed()
        self.app.state.ffmpeg = {'available': False, 'reason': 'FFmpeg 없음'}
        self.assertEqual(self.post('/api/videos/job/render', json={'revision': 0}).status_code, 503)
        self.app.state.ffmpeg = {'available': True, 'reason': None}
        with patch.object(self.app.state.worker, 'submit_render') as submit:
            first = self.post('/api/videos/job/render', json={'revision': 0}).json()
            second = self.post('/api/videos/job/render', json={'revision': 0}).json()
        self.assertEqual((submit.call_count, first['id']), (1, second['id']))
        self.assertNotIn('path', first)
        self.assertEqual(self.client.get(f"/api/renders/{first['id']}").json()['state'], 'queued')
        self.assertEqual(self.client.get(f"/api/renders/{first['id']}/download").status_code, 409)
        output = self.root / 'out.mp4'
        output.write_bytes(b'mp4')
        self.store.update_render(first['id'], 'completed', path=output)
        response = self.client.get(f"/api/renders/{first['id']}/download")
        self.assertEqual((response.status_code, response.content), (200, b'mp4'))
        output.unlink()
        self.assertEqual(self.client.get(f"/api/renders/{first['id']}/download").status_code, 409)

    def test_render_queue_failure_does_not_leave_queued_row(self):
        # Regression: a submit failure after create_render left the row 'queued' until restart.
        self.completed()
        self.app.state.ffmpeg = {'available': True, 'reason': None}
        with patch.object(self.app.state.worker, 'submit_render',
                          side_effect=main_module.DomainError('작업 스레드가 준비되지 않았습니다.', 503)):
            self.assertEqual(self.post('/api/videos/job/render', json={'revision': 0}).status_code, 503)
        with self.store.connection() as db:
            states = [r['state'] for r in db.execute('SELECT state FROM renders')]
        self.assertEqual(states, ['failed'])
        with patch.object(self.app.state.worker, 'submit_render') as submit:
            self.assertEqual(self.post('/api/videos/job/render', json={'revision': 0}).json()['state'], 'queued')
        submit.assert_called_once()


if __name__ == '__main__':
    unittest.main()
