"""Route registration using the application's existing guards and services."""
import asyncio
import json
import logging
from fastapi import Request
from .errors import DomainError
from fastapi.responses import StreamingResponse


def register_batch_routes(app, *, shutdown_requested):
    @app.get('/api/batches')
    def batches():
        return app.state.store.batches()

    @app.get('/api/batches/{batch_id}')
    def batch(batch_id: str):
        return app.state.worker.progress_snapshot(app.state.store.batch(batch_id))

    @app.get('/api/batches/{batch_id}/events')
    async def events(batch_id: str, request: Request):
        initial = app.state.store.batch(batch_id)
        async def stream():
            last = initial
            read_failures = 0
            while not await request.is_disconnected():
                if shutdown_requested.is_set():
                    yield 'event: server-shutdown\ndata: {}\n\n'
                    return
                result = {**last, 'storage_error': None}
                if read_failures < 3:
                    try:
                        last = await asyncio.to_thread(app.state.store.batch, batch_id)
                        read_failures = 0
                        result = {**last, 'storage_error': None}
                    except Exception as exc:
                        if isinstance(exc, DomainError) and exc.status == 410:
                            yield 'event: history-deleted\ndata: {}\n\n'
                            return
                        read_failures += 1
                        logging.error('Progress read failed (%s)', type(exc).__name__)
                        result['storage_error'] = '작업 상태를 읽지 못했습니다. 디스크 공간·DB 권한을 확인해주세요.'
                else:
                    result['storage_error'] = '상태 조회가 반복 실패하여 조회를 중단했습니다. 디스크·DB 상태를 확인한 후 화면을 새로고침해주세요.'
                result = app.state.worker.progress_snapshot(result)
                yield 'data: ' + json.dumps(result, ensure_ascii=False) + '\n\n'
                await asyncio.sleep(1)
        return StreamingResponse(stream(), media_type='text/event-stream', headers={'X-Accel-Buffering': 'no'})
