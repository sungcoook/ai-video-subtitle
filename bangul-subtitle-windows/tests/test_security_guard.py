"""보안 검사 미들웨어(main.SecurityGuard)가 엔드포인트의 연결 끊김 감지를 막지 않는지 고정한다.

예전에는 @app.middleware('http')(Starlette BaseHTTPMiddleware)였고, 그 아래에서는 request.is_disconnected() 가
브라우저가 떠난 것을 보지 못했다(8초 동안 못 봄). 그래서 버려진 파형 추출이 끝까지 돌며 다른 요청을 429 로 막았다.
실제 Uvicorn 서버와 실제 앱(create_app)에 검사용 라우트 하나를 더해, 클라이언트가 0.5초 만에 끊고 나가게 한다.
보안 헤더가 정상 응답과 거절 응답에 붙는지도 함께 본다.
가짜 객체: model_factory 는 None 을 돌려준다(모델을 올리지 않음). 작업 공간은 임시 폴더, 포트는 빈 포트를 고른다.
실행(bangul-subtitle-windows 에서): .venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_security_guard.py"
  전체 검사는 scripts/test.ps1. 실제 소켓을 열므로 수 초 걸린다.
"""
import asyncio
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

from fastapi import Request
import uvicorn

from backend.app.config import Settings
from backend.app.main import create_app


class SecurityGuardTests(unittest.TestCase):
    """실제 Uvicorn 서버 위에서 SecurityGuard 가 연결 끊김 감지와 보안 헤더를 깨지 않는지 본다(실제 소켓 연결이 끊기는 경우를 보려고 TestClient 대신 서버를 띄운다)."""

    def test_endpoint_sees_client_disconnect_and_headers_are_set(self):
        """클라이언트가 0.5초 만에 떠나면 엔드포인트가 3초 안에 is_disconnected() 로 알아채고, 정상·403 응답 모두 보안 헤더를 단다."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        app = create_app(Settings(root=Path(temp.name)), model_factory=lambda _: None)
        seen = {}

        async def probe(request: Request):
            """검사용 엔드포인트. 최대 5초 동안 0.05초마다 연결 끊김을 확인해, 알아챈 시각(초) 또는 None 을 seen['after'] 에 남긴다."""
            started = time.monotonic()
            while time.monotonic() - started < 5:
                if await request.is_disconnected():
                    seen['after'] = time.monotonic() - started
                    return {}
                await asyncio.sleep(.05)
            seen['after'] = None
            return {}

        app.add_api_route('/api/qa/disconnect-probe', probe)
        # 포트 0 으로 묶어 운영체제가 고른 빈 포트 번호만 얻고 소켓은 바로 닫는다(그 포트에 Uvicorn 을 띄운다).
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='warning'))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()

        def stop():
            """Uvicorn 서버 스레드에 종료를 알리고 최대 10초 기다린다(addCleanup 으로 테스트 끝에 부른다)."""
            server.should_exit = True
            thread.join(10)
        self.addCleanup(stop)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # 시스템 프록시를 거치지 않게 한다
        base = f'http://127.0.0.1:{port}'
        # 서버가 뜰 때까지 최대 약 5초(100 × 0.05초) /api/config 를 다시 시도하고, 첫 성공 응답의 보안 헤더를 본다.
        for _ in range(100):
            try:
                with opener.open(base + '/api/config', timeout=1) as response:
                    self.assertEqual(response.headers['Cache-Control'], 'no-store')
                    self.assertIn("style-src", response.headers['Content-Security-Policy'])
                break
            except OSError:
                time.sleep(.05)
        with self.assertRaises(OSError):
            opener.open(base + '/api/qa/disconnect-probe', timeout=.5)
        deadline = time.monotonic() + 6
        while 'after' not in seen and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertIsNotNone(seen.get('after'), 'the endpoint never saw the client leave')
        self.assertLess(seen['after'], 3)
        # 거절 응답(토큰 없음)에도 보안 헤더가 붙는다.
        request = urllib.request.Request(base + '/api/uploads', data=b'', method='POST')
        with self.assertRaises(urllib.error.HTTPError) as rejected:
            opener.open(request, timeout=5)
        self.assertEqual(rejected.exception.code, 403)
        self.assertEqual(rejected.exception.headers['X-Content-Type-Options'], 'nosniff')


if __name__ == '__main__':
    unittest.main()
