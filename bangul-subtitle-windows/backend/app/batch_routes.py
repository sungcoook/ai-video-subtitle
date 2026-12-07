"""
batch_routes.py - 작업 묶음 목록·상세 조회와 진행 상황 실시간 전송(SSE) API.

전체 흐름에서의 위치:
  화면 왼쪽 작업 목록   → GET /api/batches (app.js 의 작업 목록 새로 고침)
  묶음을 열면          → GET /api/batches/{id} (app.js. Worker.progress_snapshot: 진행률 + workflow_* 필드)
  처리 현황 실시간 갱신 → GET /api/batches/{id}/events (app.js 의 EventSource. Server-Sent Events, 1초마다 한 번)
  main.create_app 이 register_batch_routes(app, shutdown_requested=...) 로 등록한다(batch_download_routes 다음).
  생성 시작·중지 같은 쓰기 API 는 upload_routes 에 있다. 세 라우트 모두 읽기만 하므로 control 잠금을 잡지 않는다.

SSE 이벤트 종류 (frontend/app.js 가 받는다):
  data: {묶음 상세 JSON}     - 평소 진행 상황. storage_error 에 DB 읽기 실패 안내가 들어갈 수 있다
  event: server-shutdown     - 서버 종료 중. 화면이 연결을 닫고 종료 안내를 보여 준다
  event: history-deleted     - 묶음이 휴지통으로 옮겨졌거나(410) 작업 초기화로 지워졌다(404). 화면이 묶음을 닫는다
  server-shutdown 을 받으면 app.js 가 ServerControl.accepted() 로 화면을 종료 상태로 바꾼다.
  묶음이 끝나도 스트림은 끝나지 않는다. 화면이 다른 묶음을 열거나 창을 닫아 연결을 끊을 때까지 계속 보낸다.

의존: errors.DomainError, diagnostics.describe(로그용 예외 요약), Store(app.state.store), Worker(app.state.worker)
  이 모듈을 쓰는 곳: main.create_app
"""
# 표준 라이브러리: asyncio(DB 읽기를 스레드로 넘기기·전송 간격 대기), json(이벤트 본문 직렬화), logging(읽기 실패 로그)
import asyncio
import json
import logging

# fastapi: Request 로 브라우저 연결 끊김을 확인하고, StreamingResponse 로 SSE 본문을 계속 흘려 보낸다.
from fastapi import Request
from fastapi.responses import StreamingResponse

# 로그에 경로·문구 없이 예외 종류와 호출 위치만 남기는 요약 함수
from .diagnostics import describe
# 묶음이 지워졌는지(404·410) 구분하는 데 쓰는 업무 오류
from .errors import DomainError

# DB 읽기가 연달아 이만큼 실패하면 더 읽지 않고 마지막 상태와 안내만 보낸다. 경험적으로 정한 값이다.
MAX_READ_FAILURES = 3
# SSE 전송 간격(초). 화면의 진행률·경과 시간이 1초 단위로 바뀐다.
EVENT_INTERVAL_SECONDS = 1


def register_batch_routes(app, *, shutdown_requested):
    """묶음 조회·SSE 라우트를 등록한다. shutdown_requested 가 켜지면 SSE 를 끝낸다.

    호출: main.create_app
    입력: app - FastAPI 앱(라우트 함수는 요청 시점에 app.state.store·worker 를 읽는다),
          shutdown_requested - main 의 threading.Event. 서버 종료 요청(POST /api/server/shutdown)이 켠다.
    주의: 등록 순서는 tests/test_behavior_baseline.py 가 고정한 라우트 순서의 일부다.
    """

    @app.get('/api/batches')
    def batches():
        """휴지통에 없는 묶음 목록(Store.batches, 만든 시각 최신순). 영상 목록은 들어 있지 않다.

        HTTP: GET /api/batches
        호출: 화면 app.js 의 작업 목록 새로 고침(state.batches)
        출력: [묶음 행 사전 + waiting_turn + 모델 표시 값]
        """
        return app.state.store.batches()

    @app.get('/api/batches/{batch_id}')
    def batch(batch_id: str):
        """묶음 상세(영상 목록 포함)에 처리 현황 필드를 붙여 돌려준다.

        HTTP: GET /api/batches/{batch_id}
        호출: 화면 app.js(묶음 열기, SSE 재연결 전 상태 확인)
        출력: Store.batch 결과에 Worker.progress_snapshot 이 진행률·workflow_* 필드를 더한 사전(SSE data 와 같은 모양)
        실패: 없는 묶음 404, 휴지통 410, 모델 이력 파일이 깨진 묶음 409(Store.batch).
        """
        return app.state.worker.progress_snapshot(app.state.store.batch(batch_id))

    @app.get('/api/batches/{batch_id}/events')
    async def events(batch_id: str, request: Request):
        """묶음 진행 상황을 연결이 끊길 때까지 1초마다 보낸다.

        HTTP: GET /api/batches/{batch_id}/events (text/event-stream)
        호출: 화면 app.js 의 connectEvents → new EventSource(...)
        출력: 위 머리 설명의 SSE 이벤트들. X-Accel-Buffering: no 는 nginx 같은 앞단 프록시가 이벤트를 모아 두지 않게 한다.
        실패: 연결을 열 때 묶음이 없으면 404·휴지통이면 410 을 일반 JSON 오류로 돌려준다(스트림을 시작하지 않는다).
        주의: DB 읽기가 실패해도 연결을 끊지 않는다. 마지막으로 읽은 상태에 storage_error 를 붙여
              보내고, MAX_READ_FAILURES 번 연속 실패하면 더 이상 DB 를 읽지 않는다.
        """
        # 스트림을 열기 전에 한 번 읽어 없는 묶음은 일반 오류로 끝낸다. 이벤트 루프에서 도는 짧은 동기 DB 읽기다.
        initial = app.state.store.batch(batch_id)

        async def stream():
            last = initial
            read_failures = 0
            # 한 바퀴 = 연결 확인 → 종료 확인 → DB 읽기(실패 횟수 관리) → 처리 현황 붙이기 → 전송 → 1초 대기
            while not await request.is_disconnected():
                if shutdown_requested.is_set():
                    yield 'event: server-shutdown\ndata: {}\n\n'
                    return
                # 읽기에 실패해도 보낼 수 있게 마지막으로 읽은 상태를 먼저 깔아 둔다.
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
