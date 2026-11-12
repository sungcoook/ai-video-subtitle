"""
batch_routes.py - 작업 묶음 목록·상세 조회와 진행 상황 실시간 전송(SSE) API.

전체 흐름에서의 위치:
  화면 왼쪽 작업 목록   → GET /api/batches
  묶음을 열면          → GET /api/batches/{id} (Worker.progress_snapshot: 진행률 + workflow_* 필드)
  처리 현황 실시간 갱신 → GET /api/batches/{id}/events (Server-Sent Events, 1초마다 한 번)
  main.create_app 이 등록한다. 생성 시작·중지 같은 쓰기 API 는 upload_routes 에 있다.

SSE 이벤트 종류 (frontend/app.js 가 받는다):
  data: {묶음 상세 JSON}     - 평소 진행 상황. storage_error 에 DB 읽기 실패 안내가 들어갈 수 있다
  event: server-shutdown     - 서버 종료 중. 화면이 연결을 닫고 종료 안내를 보여 준다
  event: history-deleted     - 묶음이 휴지통으로 옮겨졌거나(410) 작업 초기화로 지워졌다(404). 화면이 묶음을 닫는다

의존: errors.DomainError, Store(app.state.store), Worker(app.state.worker)
"""
import asyncio
import json
import logging

from fastapi import Request
from fastapi.responses import StreamingResponse

from .diagnostics import describe
from .errors import DomainError

# DB 읽기가 연달아 이만큼 실패하면 더 읽지 않고 마지막 상태와 안내만 보낸다. 경험적으로 정한 값이다.
MAX_READ_FAILURES = 3
# SSE 전송 간격(초). 화면의 진행률·경과 시간이 1초 단위로 바뀐다.
EVENT_INTERVAL_SECONDS = 1


def register_batch_routes(app, *, shutdown_requested):
    """묶음 조회·SSE 라우트를 등록한다. shutdown_requested 가 켜지면 SSE 를 끝낸다."""

    @app.get('/api/batches')
    def batches():
        return app.state.store.batches()

    @app.get('/api/batches/{batch_id}')
    def batch(batch_id: str):
        return app.state.worker.progress_snapshot(app.state.store.batch(batch_id))

    @app.get('/api/batches/{batch_id}/events')
    async def events(batch_id: str, request: Request):
        """묶음 진행 상황을 연결이 끊길 때까지 1초마다 보낸다.

        주의: DB 읽기가 실패해도 연결을 끊지 않는다. 마지막으로 읽은 상태에 storage_error 를 붙여
              보내고, MAX_READ_FAILURES 번 연속 실패하면 더 이상 DB 를 읽지 않는다.
        """
        initial = app.state.store.batch(batch_id)

        async def stream():
            last = initial
            read_failures = 0
            while not await request.is_disconnected():
                if shutdown_requested.is_set():
                    yield 'event: server-shutdown\ndata: {}\n\n'
                    return
                result = {**last, 'storage_error': None}
                if read_failures < MAX_READ_FAILURES:
                    try:
                        last = await asyncio.to_thread(app.state.store.batch, batch_id)
                        read_failures = 0
                        result = {**last, 'storage_error': None}
                    except Exception as exc:
                        # 다른 화면·재시도에서 초기화가 끝나 묶음이 지워졌으면(404) 조회 실패로 세지 않고 화면을 닫게 한다.
                        if isinstance(exc, DomainError) and exc.status in (404, 410):
                            yield 'event: history-deleted\ndata: {}\n\n'
                            return
                        read_failures += 1
                        logging.error('Progress read failed (%s)', describe(exc))
                        result['storage_error'] = '작업 상태를 읽지 못했습니다. 디스크 공간·DB 권한을 확인해주세요.'
                else:
                    result['storage_error'] = '상태 조회가 반복 실패하여 조회를 중단했습니다. 디스크·DB 상태를 확인한 후 화면을 새로고침해주세요.'
                # DB 조회·결과 JSON 파싱이 이벤트 루프(업로드 수신·ZIP 전송)를 막지 않게 스레드에서 한다.
                result = await asyncio.to_thread(app.state.worker.progress_snapshot, result)
                yield 'data: ' + json.dumps(result, ensure_ascii=False) + '\n\n'
                await asyncio.sleep(EVENT_INTERVAL_SECONDS)

        return StreamingResponse(stream(), media_type='text/event-stream',
                                 headers={'X-Accel-Buffering': 'no'})
