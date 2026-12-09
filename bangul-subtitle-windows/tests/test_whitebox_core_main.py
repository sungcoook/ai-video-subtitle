"""main·upload_routes·video_routes·instance_lock 의 API 화이트박스 경로 검사.

- 앱 생성 가드(root_path, 데이터 폴더 단일 실행 잠금 Windows·POSIX), 출처·토큰 검사, 오류 응답, 정적 파일.
- 업로드: 파일별 거절(W17 한 파일의 OSError 는 그 파일만), 거절 파일 정리 실패 허용.
- 영상 라우트: 휴지통 영상 검토 410(W16), MP4 렌더 제출 실패 시 queued 행을 남기지 않음(W18).
임시 작업 폴더만 쓴다. 용어 사전도 임시 폴더를 가리키고, 인식 모델은 가짜이거나 없는 것으로 바꾼다.

대상: main(ffmpeg_status, build_services 의 목차 모델 갈래, SecurityGuard, 정적 파일·index, 종료 라우트, 오류 처리),
      instance_lock(Windows·POSIX 잠금), upload_routes(업로드·시작·재시작·재시도·정지), batch_routes(초기화 계획·초기화),
      video_routes(원본·검토·미리보기·사전·렌더).
왜: 라우트의 거절 갈래(403·409·410·413·503)는 화면에서 드물게만 생기지만, 틀리면 보안 구멍이나 남는 행(W18)이 된다.
    실제 HTTP 경로로 요청해 미들웨어·라우트·Store 가 함께 맞게 반응하는지 본다.
가짜 객체·fixture:
  - ApiBase: 임시 폴더로 create_app 을 띄운 TestClient(raise_server_exceptions=False 라 500 응답을 그대로 받는다).
    하위 클래스가 make_settings·app_options·shutdown_callback·client_address 를 바꿔 갈래를 고른다.
    Worker.submit_batch 는 patch 해 묶음을 실제로 처리하지 않는다.
  - SUBTITLE_TERM_DICTIONARY 는 임시 폴더의 없는 terms.csv 를 가리킨다(개인 사전을 건드리지 않는다).
실행: bangul-subtitle-windows 에서 `.venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_whitebox_core_main.py"`
"""
# 표준 라이브러리: 업로드 본문 스트림, 환경 변수, 경로, subprocess 예외 형식, 가짜 fcntl 모듈 등록, 임시 폴더,
# 가짜 모듈·객체, 테스트 틀, 대역 교체
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

# fastapi.testclient.TestClient: 서버 없이 ASGI 앱에 HTTP 요청을 보내고 lifespan 을 돌린다(httpx 기반).
from fastapi.testclient import TestClient

from backend.app import instance_lock as instance_lock_module   # 모듈의 os 를 posix 대역으로 바꾸려고 모듈째
from backend.app import main as main_module                     # subprocess·Store·DomainError 를 patch·사용
from backend.app import upload_routes as upload_routes_module   # 모듈의 probe(영상 검사)를 patch 하려고 모듈째
from backend.app.config import Settings                         # 작업 폴더·업로드 한도 설정
from backend.app.main import create_app, ffmpeg_status          # 앱 조립, FFmpeg subtitles 필터 확인


class ApiBase(unittest.TestCase):
    """create_app 으로 만든 앱을 TestClient 로 띄우는 공통 바탕. 하위 클래스가 훅 메서드로 설정을 바꾼다."""

    # STT 모델 factory. 기본은 늘 None 을 돌려주는 함수(모델 없음)이고, MissingModelTests 는 None(실제 factory)으로 바꾼다.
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
        # raise_server_exceptions=False: 라우트 예외를 테스트로 올리지 않고 500 응답으로 받는다(일반 오류 문구 확인용).
        self.client = TestClient(self.app, raise_server_exceptions=False, client=self.client_address())
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))
        self.store = self.app.state.store
        # 쓰기 요청에 필요한 작업 토큰은 화면처럼 /api/config 에서 받는다.
        self.headers = {'X-Workspace-Token': self.client.get('/api/config').json()['token']}
        submit = patch.object(self.app.state.worker, 'submit_batch')
        submit.start()
        self.addCleanup(submit.stop)

    def make_settings(self):
        """앱에 넘길 Settings. 업로드 한도·root_path 를 바꾸는 하위 클래스가 덮어쓴다."""
        return Settings(root=self.root)

    def app_options(self):
        """create_app 에 더 넘길 키워드 인자(summary_factory 등)."""
        return {}

    def shutdown_callback(self):
        """서버 종료 요청 때 부를 콜백(None 이면 실행기 없이 띄운 서버라 종료 라우트가 503)."""
        return None

    def client_address(self):
        """요청을 보내는 클라이언트 주소. 로컬(127.0.0.1)이어야 종료 라우트가 받아 준다."""
        return ('127.0.0.1', 50000)

    def post(self, url, **kwargs):
        """작업 토큰을 붙인 POST."""
        return self.client.post(url, headers=self.headers, **kwargs)

    def job(self, jid='job', start=True):
        """영상 jid 를 등록하고(start=True 면 turbo 로 묶음 시작) 묶음 ID 를 돌려준다. start=False 면 시작 전(초안) 묶음이다."""
        source = self.root / f'{jid}.mp4'
        source.write_bytes(b'synthetic')
        bid = self.store.register([dict(id=jid, name=source.name, relative_path=source.name, path=source,
                                        digest='a' * 64, duration=10)])
        if start:
            self.store.start(bid, 'turbo', 1)
        return bid

    def completed(self, jid='job'):
        """영상 jid 를 자막 두 줄('하나'·'둘')로 STT 완료하고 묶음을 끝낸 뒤 묶음 ID 를 돌려준다."""
        bid = self.job(jid)
        self.store.claim_job(jid)
        self.store.complete(jid, [dict(start=0, end=1, text='하나'), dict(start=1, end=2, text='둘')])
        self.store.finish_batch(bid)
        return bid


class FfmpegStatusTests(unittest.TestCase):
    """main.ffmpeg_status: FFmpeg 유무와 subtitles(libass) 필터 확인 결과별 응답."""

    def status(self, run=None, exe='ffmpeg'):
        """settings.ffmpeg() 가 exe 를 돌려주고 subprocess.run 이 run(함수 또는 예외)을 따르게 해 ffmpeg_status 를 부른다."""
        settings = SimpleNamespace(ffmpeg=lambda: exe)
        with patch.object(main_module.subprocess, 'run', side_effect=run):
            return ffmpeg_status(settings)

    def test_each_outcome(self):
        """실행 파일 없음, 필터 있음(통과), 종료 코드 1·필터 없음(libass 안내), 실행 실패·시간 초과('실행에 실패')."""
        self.assertFalse(self.status(exe=None)['available'])
        def ok(*a, **k):
            return SimpleNamespace(returncode=0, stdout=' ... subtitles  V->V ')
        self.assertEqual(self.status(ok), {'available': True, 'reason': None})
        self.assertIn('libass', self.status(lambda *a, **k: SimpleNamespace(returncode=1, stdout=' subtitles '))['reason'])
        self.assertIn('libass', self.status(lambda *a, **k: SimpleNamespace(returncode=0, stdout='none'))['reason'])
        for error in (OSError('x'), subprocess.TimeoutExpired('ffmpeg', 15)):
            self.assertIn('실행에 실패', self.status(error)['reason'])


class CreateAppGuardTests(unittest.TestCase):
    """create_app 의 root_path 검사와 데이터 폴더 단일 실행 잠금(instance_lock)."""

    def test_unsafe_root_path_rejected(self):
        """'/' 로 시작하지 않거나 '..'·'.'·공백이 든 root_path 는 앱을 만들 때 ValueError 다."""
        with tempfile.TemporaryDirectory() as temp:
            for value in ('sub', '/a/..', '/a b', '/./x'):
                settings = Settings(root=Path(temp), root_path=value)
                with self.assertRaises(ValueError, msg=value):
                    create_app(settings, model_factory=lambda _: None)

    def test_second_instance_on_same_data_folder_is_refused(self):
        """같은 데이터 폴더로 두 번째 앱을 시작하면 lifespan 에서 '이미 실행 중' RuntimeError 다(같은 SQLite 를 두 서버가 쓰지 않게)."""
        with tempfile.TemporaryDirectory() as temp, \
             patch.dict(os.environ, {'SUBTITLE_TERM_DICTIONARY': str(Path(temp) / 't.csv')}):
            settings = Settings(root=Path(temp))
            with TestClient(create_app(settings, model_factory=lambda _: None)):
                with self.assertRaisesRegex(RuntimeError, '이미 실행 중'):
                    with TestClient(create_app(settings, model_factory=lambda _: None)):
                        pass

    def test_relaunch_reuses_existing_lock_byte(self):
        """앞 앱이 정상 종료한 뒤 다시 시작하면 남은 instance.lock 파일(내용 b'0' 한 바이트)을 재사용해 시작된다."""
        with tempfile.TemporaryDirectory() as temp,              patch.dict(os.environ, {'SUBTITLE_TERM_DICTIONARY': str(Path(temp) / 't.csv')}):
            settings = Settings(root=Path(temp))
            for _ in range(2):
                with TestClient(create_app(settings, model_factory=lambda _: None)) as client:
                    self.assertEqual(client.get('/api/config').status_code, 200)
            self.assertEqual((settings.data / 'instance.lock').read_bytes(), b'0')

    def test_failed_startup_releases_lock_without_services(self):
        """서비스를 만들기 전(Store 생성)에 시작이 실패해도 잠금을 풀어, 다음 시작이 막히지 않는다."""
        with tempfile.TemporaryDirectory() as temp,              patch.dict(os.environ, {'SUBTITLE_TERM_DICTIONARY': str(Path(temp) / 't.csv')}):
            settings = Settings(root=Path(temp))
            with patch.object(main_module, 'Store', side_effect=OSError('disk')):
                with self.assertRaises(OSError):
                    with TestClient(create_app(settings, model_factory=lambda _: None)):
                        pass
            with TestClient(create_app(settings, model_factory=lambda _: None)) as client:  # lock was released
                self.assertEqual(client.get('/api/config').status_code, 200)

    def test_posix_lock_paths(self):
        """POSIX 갈래: flock(LOCK_EX|LOCK_NB=3) 으로 잠그고 종료 때 LOCK_UN(8) 으로 푼다. flock 이 OSError 면 '이미 실행 중'."""
        # Windows 에는 fcntl 이 없으므로 가짜 모듈을 sys.modules 에 넣고, instance_lock 의 os.name 을 'posix' 로 바꾼다.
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
    """build_services 갈래 2: summary_factory 만 주고 analysis_factory 는 없을 때."""

    def app_options(self):
        from backend.app.analysis_model import LlamaTextModel
        from backend.app.analysis_model_spec import SUMMARY_SPEC
        return {'summary_factory': lambda settings: LlamaTextModel(settings, spec=SUMMARY_SPEC)}

    def test_separate_analysis_model_is_created(self):
        """목차용 LlamaTextModel 을 요약과 별도로(SUBTITLE_ANALYSIS_MODEL 경로) 만들고, 앱은 정상으로 뜬다(모델 파일은 없어도 된다)."""
        from backend.app.analysis_model import LlamaTextModel
        self.assertIsInstance(self.app.state.analyses.model, LlamaTextModel)
        self.assertEqual(self.client.get('/api/config').status_code, 200)


class GuardMiddlewareTests(ApiBase):
    """SecurityGuard·TrustedHost 미들웨어, 일반 오류 응답, 정적 파일, index 주입."""

    def test_origin_and_token_checks(self):
        """깨진·다른 사이트·경로가 붙은 Origin 과 틀린·없는 토큰은 403, 낯선 Host 는 400, 통과한 /api/* 응답은 no-store 다."""
        # 없는 묶음의 정지 요청이라 검사를 통과하면 라우트가 404 를 준다(검사 통과 여부를 상태 코드로 구분한다).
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
        """DomainError 가 아닌 예외는 500 이고 응답 본문에 예외 문구(경로 등 내부 정보)가 실리지 않는다."""
        with patch.object(self.store, 'result', side_effect=RuntimeError('secret path C:/x')):
            response = self.client.get('/api/videos/job/subtitles')
        self.assertEqual(response.status_code, 500)
        self.assertNotIn('secret', response.text)

    def test_static_assets_mime_and_missing(self):
        """/assets 의 JS 는 text/javascript·no-cache, 없는 파일은 404, ETag 가 같으면 304 다(favicon 은 있든 없든 허용)."""
        response = self.client.get('/assets/app.js')
        self.assertEqual((response.status_code, response.headers['content-type']), (200, 'text/javascript; charset=utf-8'))
        self.assertEqual(response.headers['cache-control'], 'no-cache')
        self.assertEqual(self.client.get('/assets/missing.css').status_code, 404)
        cached = self.client.get('/assets/app.js', headers={'If-None-Match': response.headers['etag']})
        self.assertEqual(cached.status_code, 304)
        self.assertEqual(self.client.get('/assets/favicon.ico').status_code in (200, 404), True)

    def test_index_injects_base_and_nonce(self):
        """index 는 <base href> 를 root_path 로 채우고, 파형 style nonce 자리표시자를 요청마다의 nonce 로 바꾼다."""
        response = self.client.get('/')
        self.assertIn('<base href="/">', response.text)
        self.assertNotIn('__WAVE_STYLE_NONCE__', response.text)


class RootPathTests(ApiBase):
    """역방향 프록시 접두사(root_path='/sub') 아래의 경로 처리."""

    def make_settings(self):
        return Settings(root=self.root, root_path='/sub')

    def test_prefix_is_added_once(self):
        """접두사를 뗀 경로와 붙은 경로 모두 받고(두 번 붙이지 않음), index 의 base 는 '/sub/' 이며 정적 파일도 열린다."""
        self.assertEqual(self.client.get('/api/config').status_code, 200)
        self.assertEqual(self.client.get('/sub/api/config').status_code, 200)
        self.assertIn('<base href="/sub/">', self.client.get('/').text)
        self.assertEqual(self.client.get('/assets/app.js').status_code, 200)


class ShutdownTests(ApiBase):
    """종료 콜백이 있는(실행기로 띄운) 서버의 /api/server/shutdown."""

    def shutdown_callback(self):
        return lambda: self.callbacks.append('stopped')

    def test_shutdown_once_then_block_writes(self):
        """첫 요청은 202 와 콜백 한 번, 두 번째는 콜백 없이 {'stopping': True}, 그 뒤 다른 쓰기는 503, config 에 종료 표시."""
        first = self.post('/api/server/shutdown')
        self.assertEqual((first.status_code, self.callbacks), (202, ['stopped']))
        self.assertEqual(self.post('/api/server/shutdown').json(), {'stopping': True})
        self.assertEqual(self.post('/api/batches/x/stop').status_code, 503)
        self.assertTrue(self.client.get('/api/config').json()['shutdown_requested'])


class RemoteShutdownTests(ApiBase):
    """클라이언트 주소가 루프백 IP 가 아닐 때의 종료 요청."""

    def client_address(self):
        # TestClient 기본 주소 'testclient' 는 IP 로 해석되지 않는 이름이다.
        return ('testclient', 50000)

    def test_non_ip_client_is_not_local(self):
        """IP 가 아닌 클라이언트 주소는 로컬로 보지 않아 종료 요청이 403 이다."""
        self.assertEqual(self.post('/api/server/shutdown').status_code, 403)


class NoCallbackShutdownTests(ApiBase):
    """종료 콜백 없이(실행기 없이 uvicorn 으로) 띄운 서버의 종료 요청."""

    def test_launcher_without_callback(self):
        """종료할 수단이 없으므로 503 이다."""
        self.assertEqual(self.post('/api/server/shutdown').status_code, 503)


class UploadRouteTests(ApiBase):
    """POST /api/uploads 의 요청 형식 오류·파일별 거절·묶음 상태 조건."""

    def make_settings(self):
        # 파일 수 한도 2개, 요청 본문 한도 10,000바이트로 줄여 경계를 작은 파일로 넘긴다.
        return Settings(root=self.root, max_files=2, upload_max_bytes=10_000)

    def upload(self, files, **data):
        """files((이름, 스트림, MIME) 목록)를 'files' 필드로, data 를 폼 필드로 보낸다."""
        return self.post('/api/uploads', files=[('files', f) for f in files], data=data)

    def test_request_shape_errors(self):
        """relative_paths 가 JSON 이 아님·목록 아님·개수 불일치·문자열 아님이면 400, 파일 3개는 '최대 2개', 본문 초과는 413."""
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
        """W17: 한 파일 복사의 OSError 는 그 파일만 거절(내부 문구 숨김)하고 나머지는 받아 묶음에 넣으며, 거절 파일은 남기지 않는다."""
        # Regression: an OSError for one file failed the whole request and dropped accepted files.
        from backend.app.upload_transfer import UploadBudget
        # bad.mp4 를 쓸 때만 PermissionError 를 내고 나머지는 원래 복사를 쓴다. probe 는 영상 검사를 건너뛰고 길이 1초를 준다.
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
        """영상 검사에서 거절된 파일을 지우다 OSError 가 나도 요청은 실패하지 않고 거절 사유만 돌려준다."""
        # discard 의 첫 호출(거절 파일 정리)은 OSError, 두 번째 호출은 성공(None)이다.
        from backend.app.upload_storage import UploadStorage
        with patch.object(upload_routes_module, 'probe', side_effect=main_module.DomainError('손상')),              patch.object(UploadStorage, 'discard', side_effect=[OSError('locked'), None]):
            body = self.upload([('a.mp4', io.BytesIO(b'x'), 'video/mp4')]).json()
        self.assertEqual((body['accepted'], body['rejected'][0]['reason']), (0, '손상'))

    def test_per_file_rejections_and_started_batch(self):
        """파일명과 상대 경로 끝이 다르면·허용하지 않는 확장자면 그 파일만 거절. 시작된 묶음에 추가는 409,
        시작 전 묶음에 추가하면 영상이 아닌 파일은 거절되고 묶음은 그대로 돌려준다."""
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
    """묶음 정지·초기화 계획·초기화 라우트와 구간 재인식 라우트의 연결 확인."""

    def test_stop_reset_plan_and_reset_routes(self):
        """대기 중 묶음의 정지는 200·stopped·worker 상태 포함. 초기화 계획·틀린 plan_key 의 초기화는 거절 코드까지만 본다."""
        bid = self.job()
        response = self.post(f'/api/batches/{bid}/stop')
        self.assertEqual((response.status_code, response.json()['state']), (200, 'stopped'))
        self.assertIn('worker', response.json())
        self.assertIn(self.client.get(f'/api/batches/{bid}/reset-plan').status_code, (200, 409))
        self.assertIn(self.post(f'/api/batches/{bid}/reset', json={'plan_key': '0' * 64, 'confirm': True}).status_code,
                      (409, 400))

    def test_clip_retry_cancel_route(self):
        """없는 재인식 요청의 취소와 없는 영상의 재인식 요청은 404 다."""
        self.assertEqual(self.post('/api/clip-retries/missing/cancel').status_code, 404)
        self.assertEqual(self.post('/api/videos/missing/clip-retry', json={'revision': 0, 'segment_id': 'x'}).status_code, 404)


class MissingModelTests(ApiBase):
    """로컬 음성 모델 파일이 없을 때 시작·재시작·재시도 라우트가 막히는지(upload_routes 의 모델 확인)."""

    # None 이면 upload_routes 가 모델 파일 존재 검사를 한다(가짜 factory 가 있으면 건너뛴다).
    # 아래 setUp 이 settings.model_path 를 None 으로 바꿔 "모델 없음"을 만든다.
    model_factory = None

    def setUp(self):
        super().setUp()
        missing = patch.object(self.settings, 'model_path', return_value=None)
        missing.start()
        self.addCleanup(missing.stop)

    def test_restart_checks_only_stopped_jobs_with_available_model(self):
        """재시작은 남은 stopped 영상의 모델만 확인한다. 완료된 영상 'a' 와 멈춘 영상 'b' 가 있고 모델이 있으면 200, 묶음을 한 번 제출한다."""
        bid = self.job('a')
        self.store.claim_job('a')
        self.store.complete('a', [dict(start=0, end=1, text='자막')])
        source = self.root / 'b.mp4'
        source.write_bytes(b'x')
        self.store.request_stop(bid)
        # 같은 묶음에 stopped 영상 'b' 를 직접 넣는다(model 은 'a' 와 같은 저장소 이름).
        with self.store.connection() as db:
            db.execute("UPDATE batches SET state='stopped'")
            db.execute("INSERT INTO jobs (id,batch_id,name,relative_path,path,digest,position,state,model,duration) "
                       "VALUES ('b',?,'b.mp4','b.mp4',?,?,1,'stopped',?,1)", (bid, str(source), 'a' * 64,
                                                                              self.store.job('a')['model_repo']))
        with patch.object(self.settings, 'model_path', return_value=self.root):
            self.assertEqual(self.post(f'/api/batches/{bid}/restart').status_code, 200)
        self.app.state.worker.submit_batch.assert_called_once_with(bid)

    def test_start_restart_retry_require_local_model(self):
        """모델이 없으면 시작(환경 변수 SUBTITLE_MODEL_COHERE 안내)·재시작·실패 영상 재시도가 모두 409 다."""
        draft = self.job('a', start=False)
        response = self.post(f'/api/batches/{draft}/start', json={'model': 'cohere'})
        self.assertEqual(response.status_code, 409)
        self.assertIn('SUBTITLE_MODEL_COHERE', response.json()['detail'])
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
    """video_routes: 원본 재생, 용어 검토, 다운로드·미리보기, 사전 후보·등록, MP4 렌더."""

    def test_source_mime_and_missing_file(self):
        """원본은 확장자로 MIME 을 정하고(.mp4 → video/mp4, 모르는 확장자 → octet-stream), 검사 뒤 파일이 없으면 404."""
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
        """검토: revision 불일치 409, 줄 ID 중복·모르는 ID·전체 글자 수 초과는 400, 저장 전 'draft:' ID 는 허용, 없는 영상 404."""
        self.completed()
        ids = [row['id'] for row in self.store.segments('job')]
        def review(segments, revision=0, jid='job'):
            return self.post(
                    f'/api/videos/{jid}/review', json={'revision': revision, 'segments': segments})
        self.assertEqual(review([dict(id=ids[0], text='a')], revision=1).status_code, 409)
        # 세 번째 경우는 1000 + 1000 + 1 = 2001자로 REVIEW_MAX_TOTAL_CHARS(2000)를 넘는다.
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
        """W16: 휴지통에 있는 묶음의 영상은 검토하지 않고 410 이다."""
        # Regression: review read store.job() without the history trash check.
        bid = self.completed()
        with self.store.connection() as db:
            db.execute('UPDATE batches SET history_deleted_at=1 WHERE id=?', (bid,))
        row = self.store.segments('job')[0]
        response = self.post('/api/videos/job/review', json={'revision': 0, 'segments': [dict(id=row['id'], text='하나')]})
        self.assertEqual(response.status_code, 410)

    def test_download_preview_and_dictionary_routes(self):
        """완료 전 영상의 다운로드는 409. 미리보기는 TXT·SMI(CP949)·VTT 모두 자막 글을 담는다.
        사전 후보·등록은 사전 파일이 없는 환경이라 상태 코드 범위만 보고, 임시 사전 파일이 만들어지지 않았는지 확인한다."""
        pending = self.job('pending')
        self.assertEqual(self.client.get('/api/videos/pending/download', params={'format': 'srt'}).status_code, 409)
        # 완료 전 다운로드 확인이 끝난 'pending' 묶음은 일시중지(request_stop)해 둔다.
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
        """FFmpeg 가 없으면 503. 같은 revision 렌더 요청은 기존 렌더를 재사용(제출 한 번), 응답에 서버 경로가 없다.
        완료 전 다운로드 409, 완료 뒤 파일 전송, 파일이 지워지면 다시 409."""
        self.completed()
        # app.state.ffmpeg 는 시작 때 ffmpeg_status 로 정해지는 값이다. 직접 바꿔 두 갈래를 탄다.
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
        """W18: 렌더 큐 제출이 실패하면 행을 failed 로 바꿔, 다음 요청이 새 렌더를 queued 로 만들 수 있다."""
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
