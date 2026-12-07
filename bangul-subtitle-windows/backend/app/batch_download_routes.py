"""
batch_download_routes.py - 묶음 전체 결과를 ZIP 하나로 내려받는 API.

전체 흐름에서의 위치:
  화면(frontend/batch-download.js)의 '전체 다운로드'
    1. GET  /api/batches/{id}/download-plan     → 포함·제외 영상과 계획 해시(plan_key)를 보여 준다
    2. POST /api/batches/{id}/downloads         → 같은 plan_key 일 때만 ZIP 만들기를 시작한다
    3. GET  /api/batch-downloads/{id}           → 진행률 조회(화면이 주기적으로 부른다)
    4. GET  /api/batch-downloads/{id}/file      → 완성된 ZIP 을 스트리밍으로 보낸다
       POST /api/batch-downloads/{id}/cancel    → 만들기·전송 취소
  실제 작업은 batch_download.BatchDownloads 가 한다. main.create_app 이 register_batch_download_routes 로
  가장 먼저(다른 register_*_routes 보다 앞, 목차 라우트 다음) 등록한다.

원칙:
  1. ZIP 파일은 "대여(lease)"해서 보낸다. 보내는 동안에는 만료 정리·초기화가 지우지 않고,
     전송이 끝나거나 끊기면 release 로 반납한다(완전히 보냈으면 downloaded 로 표시).
  2. 취소·서버 종료가 요청되면 다음 조각을 보내기 전에 멈춘다.

의존: api_models.BatchDownloadBody, batch_download.BatchDownloads(app.state.batch_downloads, import 하지 않는다),
      download_names.attachment_header(ZIP 파일 이름 헤더), errors.DomainError
  이 모듈을 쓰는 곳: main.create_app
"""
# 표준 라이브러리: 파일 읽기·임대를 스레드로 넘겨 이벤트 루프를 막지 않는다(asyncio.to_thread)
import asyncio

# fastapi: Request 로 브라우저 연결 끊김을 확인하고, StreamingResponse 로 ZIP 을 조각씩 보낸다.
from fastapi import Request
from fastapi.responses import StreamingResponse
# starlette: 응답을 다 보낸 뒤(또는 끊긴 뒤) 실행할 정리 작업. 임대 반납을 보장하는 데 쓴다.
from starlette.background import BackgroundTask

# 일괄 다운로드 시작 요청 본문(format·encoding·plan_key·allow_partial)
from .api_models import BatchDownloadBody
# 한글 파일 이름을 안전하게 담은 Content-Disposition: attachment 헤더 사전
from .download_names import attachment_header
# 화면에 한글 문구와 HTTP 상태 코드로 전달되는 업무 오류
from .errors import DomainError

# ZIP 을 읽어 보내는 조각 크기. 1MiB 는 경험적으로 정한 값이다.
STREAM_CHUNK_BYTES = 1024 * 1024


def register_batch_download_routes(app, *, control, shutdown_requested):
    """일괄 다운로드 라우트를 등록한다.

    호출: main.create_app
    입력: control - 앱 전체 상태 변경 잠금, shutdown_requested - 서버 종료 요청 threading.Event
    주의: 등록 순서는 tests/test_behavior_baseline.py 가 고정한 라우트 순서의 일부다.
    """

    @app.get('/api/batches/{batch_id}/download-plan')
    def batch_download_plan(batch_id: str, format: str, encoding: str = 'utf-8'):
        """일괄 다운로드 확인 창에 보여 줄 계획(BatchDownloads.plan). 아무것도 만들지 않는다.

        HTTP: GET /api/batches/{batch_id}/download-plan?format=...&encoding=...
        호출: 화면 batch-download.js 가 형식·인코딩을 고를 때마다 부른다.
        입력: format - txt·srt·vtt·smi·mp4·analysis, encoding - 'utf-8'(기본) 또는 'cp949'(smi 만)
        출력: build_plan 의 dict(plan_key·files·excluded·archive_filename·total·available·excluded_count)
        실패: 형식·인코딩 오류 400, 없는 묶음 404, 휴지통 410, 작업 초기화 중 409.
        """
        return app.state.batch_downloads.plan(batch_id, format, encoding)

    @app.post('/api/batches/{batch_id}/downloads')
    def start_batch_download(batch_id: str, body: BatchDownloadBody):
        """확인한 계획(plan_key)으로 ZIP 만들기를 시작한다(BatchDownloads.start).

        HTTP: POST /api/batches/{batch_id}/downloads, JSON 본문 BatchDownloadBody
        호출: 화면 batch-download.js 의 확인 버튼(제외 영상이 있으면 allow_partial=true 로 보낸다)
        출력: 작업 상태 dict(state='queued'). 화면은 그 id 로 GET /api/batch-downloads/{id} 를 주기적으로 묻는다.
        실패: 계획이 바뀜·다른 작업 진행 중·대상 없음·부분 다운로드 미동의 409, 처리기 중지·MP4 인데 FFmpeg 없음 503.
        주의: control 잠금 안에서 계획을 다시 만들어 비교하므로 그사이 저장·시작 요청과 엇갈리지 않는다.
        """
        with control:
            return app.state.batch_downloads.start(batch_id, body.format, body.encoding,
                                                  body.plan_key, body.allow_partial,
                                                  app.state.ffmpeg['available'])

    @app.get('/api/batch-downloads/{download_id}')
    def batch_download_status(download_id: str):
        """ZIP 작업의 진행 상태(BatchDownloads.status). 조회할 때마다 TTL 이 지난 ZIP 을 먼저 정리한다.

        HTTP: GET /api/batch-downloads/{download_id}
        호출: 화면 batch-download.js(ready 가 될 때까지 주기적으로, 그리고 화면을 다시 열었을 때 기억한 작업 확인)
        출력: 작업 필드('_' 로 시작하는 내부 필드 제외) + downloading
        실패: 없는 작업 404(서버를 다시 켜면 작업 표가 비어 모든 ID 가 404 다).
        """
        return app.state.batch_downloads.status(download_id)

    @app.post('/api/batch-downloads/{download_id}/cancel')
    def cancel_batch_download(download_id: str):
        """ZIP 만들기·전송을 취소한다(BatchDownloads.cancel). 결과는 바뀐 뒤의 작업 상태다.

        HTTP: POST /api/batch-downloads/{download_id}/cancel, 본문 없음
        호출: 화면 batch-download.js 의 취소 버튼
        실패: 없는 작업 404. 이미 끝난 작업은 상태가 그대로다.
        """
        return app.state.batch_downloads.cancel(download_id)

    @app.get('/api/batch-downloads/{download_id}/file')
    async def batch_download_file(download_id: str, request: Request):
        """완성된 ZIP 을 보낸다. 끝까지 보냈을 때만 '받음'으로 반납한다.

        HTTP: GET /api/batch-downloads/{download_id}/file
        호출: 화면 batch-download.js 가 ready 를 확인하면 triggerDownload 로 브라우저 다운로드를 시작한다.
        출력: application/zip 스트림. Content-Length 는 ZIP 크기, 파일 이름은 작업의 filename(계획의 archive_filename).
        실패: 없는 작업 404, ready 가 아님·이미 전송 중 409, ZIP 파일 없음 404(BatchDownloads.acquire).
        한 번만 받을 수 있다: 끝까지 보내면 downloaded, 끊기면 cancelled 로 바뀌고 폴더가 지워진다.
        주의: stream_zip 이 끝까지 돌지 못하고 응답이 끝나는 경우를 대비해, 응답 뒤
              BackgroundTask(finish) 가 생성기를 닫고 release(task, False) 를 한 번 더 부른다. 이미 반납했으면
              release 는 아무 일도 하지 않는다(BatchDownloads.release 의 _leases 검사).
        """
        manager = app.state.batch_downloads

        # 임대는 control 잠금을 잡으므로 이벤트 루프가 아닌 스레드에서 잡는다(다른 요청을 막지 않게).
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

        # ZIP 을 STREAM_CHUNK_BYTES 씩 읽어 보낸다. 조각마다 취소·서버 종료·연결 끊김을 확인한다.
        # complete 는 파일 끝까지 읽었을 때만 참이 되어 release 가 downloaded 로 적는다.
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

        return StreamingResponse(body, media_type='application/zip',
                                 headers={'Content-Length': str(size), **attachment_header(task['filename'])},
                                 background=BackgroundTask(finish))
