"""Route registration using the application's existing guards and services."""
import asyncio
from urllib.parse import quote
from fastapi import Request
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask
from .errors import DomainError


def register_batch_download_routes(app, *, control, shutdown_requested, body_type):
    @app.get('/api/batches/{batch_id}/download-plan')
    def batch_download_plan(batch_id: str, format: str, encoding: str = 'utf-8'):
        return app.state.batch_downloads.plan(batch_id, format, encoding)

    @app.post('/api/batches/{batch_id}/downloads')
    def start_batch_download(batch_id: str, body: body_type):
        with control:
            return app.state.batch_downloads.start(batch_id, body.format, body.encoding, body.plan_key,
                                                  body.allow_partial, app.state.ffmpeg['available'])

    @app.get('/api/batch-downloads/{download_id}')
    def batch_download_status(download_id: str):
        return app.state.batch_downloads.status(download_id)

    @app.post('/api/batch-downloads/{download_id}/cancel')
    def cancel_batch_download(download_id: str):
        return app.state.batch_downloads.cancel(download_id)

    @app.get('/api/batch-downloads/{download_id}/file')
    async def batch_download_file(download_id: str, request: Request):
        manager = app.state.batch_downloads
        def lease():
            with control: return manager.acquire(download_id)
        task, path = await asyncio.to_thread(lease)
        try:
            size = path.stat().st_size
        except OSError:
            manager.release(task, False)  # never leave a lease that blocks expiry and reset
            raise DomainError('ZIP 파일을 찾을 수 없습니다. 다시 요청해주세요.', 404) from None
        async def stream_zip():
            complete = False
            try:
                with path.open('rb') as source:
                    while not task['_cancel'].is_set() and not shutdown_requested.is_set():
                        if await request.is_disconnected():
                            return
                        chunk = await asyncio.to_thread(source.read, 1024 * 1024)
                        if not chunk:
                            complete = True
                            return
                        yield chunk
            finally:
                manager.release(task, complete)
        body = stream_zip()
        async def finish():
            # Close an abandoned generator first: Windows cannot delete the open ZIP.
            await body.aclose()
            manager.release(task, False)
        return StreamingResponse(body, media_type='application/zip',
            headers={'Content-Length': str(size), 'Content-Disposition': "attachment; filename*=UTF-8''" + quote(task['filename'],safe='')},
            background=BackgroundTask(finish))
