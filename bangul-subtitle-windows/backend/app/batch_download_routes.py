"""
batch_download_routes.py - 묶음 전체 결과를 ZIP 하나로 내려받는 API.

전체 흐름에서의 위치:
  화면(frontend/batch-download.js)의 '전체 다운로드'
    1. GET  /api/batches/{id}/download-plan     → 포함·제외 영상과 계획 해시(plan_key)를 보여 준다
    2. POST /api/batches/{id}/downloads         → 같은 plan_key 일 때만 ZIP 만들기를 시작한다
    3. GET  /api/batch-downloads/{id}           → 진행률 조회(화면이 주기적으로 부른다)
    4. GET  /api/batch-downloads/{id}/file      → 완성된 ZIP 을 스트리밍으로 보낸다
       POST /api/batch-downloads/{id}/cancel    → 만들기·전송 취소
  실제 작업은 batch_download.BatchDownloads 가 한다. main.create_app 이 등록한다.

원칙:
  1. ZIP 파일은 "대여(lease)"해서 보낸다. 보내는 동안에는 만료 정리·초기화가 지우지 않고,
     전송이 끝나거나 끊기면 release 로 반납한다(완전히 보냈으면 downloaded 로 표시).
  2. 취소·서버 종료가 요청되면 다음 조각을 보내기 전에 멈춘다.

의존: api_models.BatchDownloadBody, batch_download.BatchDownloads(app.state.batch_downloads)
"""
import asyncio
from urllib.parse import quote

from fastapi import Request
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from .api_models import BatchDownloadBody
from .errors import DomainError

# ZIP 을 읽어 보내는 조각 크기. 1MiB 는 경험적으로 정한 값이다.
STREAM_CHUNK_BYTES = 1024 * 1024


def register_batch_download_routes(app, *, control, shutdown_requested):
    """일괄 다운로드 라우트를 등록한다.

    입력: control - 앱 전체 상태 변경 잠금, shutdown_requested - 서버 종료 요청 threading.Event
    주의: 등록 순서는 tests/test_behavior_baseline.py 가 고정한 라우트 순서의 일부다.
    """

    @app.get('/api/batches/{batch_id}/download-plan')
    def batch_download_plan(batch_id: str, format: str, encoding: str = 'utf-8'):
        return app.state.batch_downloads.plan(batch_id, format, encoding)

    @app.post('/api/batches/{batch_id}/downloads')
    def start_batch_download(batch_id: str, body: BatchDownloadBody):
        with control:
            return app.state.batch_downloads.start(batch_id, body.format, body.encoding,
                                                  body.plan_key, body.allow_partial,
                                                  app.state.ffmpeg['available'])

    @app.get('/api/batch-downloads/{download_id}')
    def batch_download_status(download_id: str):
        return app.state.batch_downloads.status(download_id)

    @app.post('/api/batch-downloads/{download_id}/cancel')
    def cancel_batch_download(download_id: str):
        return app.state.batch_downloads.cancel(download_id)

    @app.get('/api/batch-downloads/{download_id}/file')
    async def batch_download_file(download_id: str, request: Request):
        """완성된 ZIP 을 보낸다. 끝까지 보냈을 때만 '받음'으로 반납한다.

        주의: stream_zip 이 끝까지 돌지 못하고 응답이 끝나는 경우를 대비해, 응답 뒤
              BackgroundTask(finish) 가 생성기를 닫고 release(task, False) 를 한 번 더 부른다. 이미 반납했으면
              release 는 아무 일도 하지 않는다(BatchDownloads.release 의 _leases 검사).
        """
        manager = app.state.batch_downloads

        def lease():
            with control:
                return manager.acquire(download_id)

        task, path = await asyncio.to_thread(lease)
        try:
            size = path.stat().st_size
        except OSError:
            # W7: 크기 확인이 실패해도 대여를 반납해야 만료 정리·초기화가 막히지 않는다
            manager.release(task, False)
            raise DomainError('ZIP 파일을 찾을 수 없습니다. 다시 요청해주세요.', 404) from None

        async def stream_zip():
            complete = False
            try:
                with path.open('rb') as source:
                    while not task['_cancel'].is_set() and not shutdown_requested.is_set():
                        if await request.is_disconnected():
                            return
                        chunk = await asyncio.to_thread(source.read, STREAM_CHUNK_BYTES)
                        if not chunk:
                            complete = True
                            return
                        yield chunk
            finally:
                manager.release(task, complete)

        body = stream_zip()

        async def finish():
            # W8: 중단된 생성기를 먼저 닫아야 Windows 가 열린 ZIP 을 지울 수 있다
            await body.aclose()
            manager.release(task, False)

        disposition = "attachment; filename*=UTF-8''" + quote(task['filename'], safe='')
        return StreamingResponse(body, media_type='application/zip',
                                 headers={'Content-Length': str(size),
                                          'Content-Disposition': disposition},
                                 background=BackgroundTask(finish))
