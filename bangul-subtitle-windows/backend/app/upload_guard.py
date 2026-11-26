"""
upload_guard.py - 업로드 요청 본문이 디스크에 쌓이기 전에 크기·여유 공간을 막는 ASGI 미들웨어.

전체 흐름에서의 위치:
  브라우저 POST /api/uploads → [UploadGuard] → Starlette multipart 파서(임시 폴더에 spool)
  → main 의 업로드 라우트(UploadStorage·UploadBudget 으로 영상 저장) → DB 작업 등록.
  multipart 파서는 라우트가 실행되기 전에 본문 전체를 임시 파일로 받아 두므로, 라우트 안의
  검사만으로는 "디스크가 꽉 찬 뒤에야 실패"를 막을 수 없다. 그래서 본문을 받는 순간마다 검사한다.

핵심 원칙:
  1. 업로드는 한 번에 하나만 받는다(잠금을 못 잡으면 429).
  2. Content-Length 가 있으면 시작 전에 전체 제한(upload_max_bytes)과 여유 공간을 본다.
  3. 본문 조각을 받을 때마다 누적 크기와 여유 공간(임시 폴더·uploads·data)을 다시 본다.
  4. 실패하면 파서를 MultiPartException 으로 멈추게 하고, 앱의 응답 대신 오류 JSON 한 번만 보낸다.

의존: starlette(MultiPartException, JSONResponse), shutil.disk_usage
"""
import asyncio
import shutil
import tempfile
import threading

from starlette.formparsers import MultiPartException
from starlette.responses import JSONResponse

UPLOAD_ROUTE = '/api/uploads'

# 화면에 그대로 보이는 오류 문구(글자를 바꾸지 않는다)
BUSY_MESSAGE = '다른 영상 업로드를 처리 중입니다. 완료 후 다시 등록해주세요.'
TOO_LARGE_MESSAGE = '요청 전체 업로드 용량 제한을 초과했습니다. 파일을 나누어 등록해주세요.'
NO_SPACE_MESSAGE = '업로드 저장공간이 부족합니다. 임시 폴더와 작업 폴더의 여유 공간을 확인해주세요.'
SPACE_UNKNOWN_MESSAGE = '업로드 저장공간을 확인할 수 없습니다. 경로·권한을 확인해주세요.'
STALLED_MESSAGE = '업로드가 멈춰 중단했습니다. 다시 등록해주세요.'

# 본문 조각이 이 시간(초) 동안 오지 않으면 끊긴 업로드로 보고 잠금을 푼다.
UPLOAD_IDLE_SECONDS = 120


# ---------------------------------------------------------------------------
# 공개 함수
# ---------------------------------------------------------------------------

def route_path(scope):
    """배포 접두사(root_path)를 뗀 요청 경로. 라우팅 자체는 바꾸지 않는다.

    호출: UploadGuard.__call__, main 의 보안 미들웨어
    예: root_path='/app', path='/app/api/uploads' → '/api/uploads'
    """
    path = scope.get('path', '')
    root = scope.get('root_path', '').rstrip('/')
    if root and (path == root or path.startswith(root + '/')):
        return path[len(root):] or '/'
    return path


def check_space(path, reserve, additional=0):
    """path 가 있는 디스크에 reserve + additional 바이트 이상 남았는지 확인한다.

    호출: 이 모듈의 _check_request_space, main 업로드 라우트(UploadBudget 에 넘겨 조각마다 호출)
    입력: reserve - 늘 남겨 둘 여유(settings.upload_reserve_bytes), additional - 곧 쓸 바이트 수
    실패: UploadLimit(507). 경로를 못 읽으면 OSError 가 그대로 올라간다(호출자가 503 으로 바꾼다).
    주의: 테스트가 main.check_space 를 patch 하므로 main 은 이 이름을 그대로 import 해야 한다.
    """
    if shutil.disk_usage(path).free < reserve + additional:
        raise UploadLimit(NO_SPACE_MESSAGE, 507)


class UploadLimit(Exception):
    """업로드를 거절하는 이유와 HTTP 상태 코드(400·413·503·507)를 함께 담는 예외."""

    def __init__(self, message, status):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------------------
# 미들웨어
# ---------------------------------------------------------------------------

class UploadGuard:
    """POST /api/uploads 본문을 받는 동안 크기·여유 공간을 계속 검사하는 ASGI 미들웨어.

    호출: main.create_app 의 app.add_middleware(UploadGuard, settings=settings)
    입력: settings.upload_max_bytes(요청 전체 제한), upload_reserve_bytes(남길 여유),
          uploads·data(작업 폴더). 임시 폴더는 tempfile.gettempdir()(multipart spool 위치).
    출력: 정상이면 앱의 응답을 그대로 전달한다. 거절하면 {'detail': 한글 문구} JSON 과 상태 코드.
    주의: multipart spool 은 라우트의 control 잠금보다 먼저 일어나므로 이 미들웨어가 별도 잠금을 둔다.
    """

    def __init__(self, app, settings):
        self.app = app
        self.settings = settings
        self.lock = threading.Lock()

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or scope['method'] != 'POST' or route_path(scope) != UPLOAD_ROUTE:
            return await self.app(scope, receive, send)
        if not self.lock.acquire(blocking=False):
            return await JSONResponse({'detail': BUSY_MESSAGE}, 429)(scope, receive, send)
        fault = None              # 본문을 받다가 생긴 거절 사유(있으면 앱 응답 대신 이것을 보낸다)
        replied = False           # 오류 응답을 이미 보냈는지
        response_started = False  # 앱이 응답을 시작했는지
        received = 0              # 지금까지 받은 본문 바이트 수
        settings = self.settings
        try:
            # ── 1. 본문을 받기 전: 선언된 크기와 여유 공간 ──
            declared = _declared_length(scope)
            if declared is not None and declared > settings.upload_max_bytes:
                raise UploadLimit(TOO_LARGE_MESSAGE, 413)
            temporary = tempfile.gettempdir()
            self._check_request_space(temporary, declared or 0)

            # ── 2. 본문 조각마다: 누적 크기와 여유 공간 ──
            async def bounded_receive():
                nonlocal received, fault
                try:
                    # 브라우저가 FIN 없이 사라지면(모바일 망 전환 등) receive 가 영원히 기다려 잠금이 안 풀린다.
                    message = await asyncio.wait_for(receive(), UPLOAD_IDLE_SECONDS)
                except asyncio.TimeoutError:
                    fault = UploadLimit(STALLED_MESSAGE, 408)
                    raise MultiPartException(str(fault)) from None
                if message['type'] == 'http.request':
                    size = len(message.get('body', b''))
                    received += size
                    try:
                        if received > settings.upload_max_bytes:
                            raise UploadLimit(TOO_LARGE_MESSAGE, 413)
                        self._check_request_space(temporary, size)
                    except (UploadLimit, OSError) as exc:
                        fault = _as_limit(exc)
                        # 파싱이 실패하면 Starlette 가 spool 해 둔 임시 파일을 닫는다.
                        raise MultiPartException(str(fault)) from None
                return message

            # ── 3. 응답: 거절했다면 앱의 응답 대신 오류 JSON 한 번만 ──
            async def guarded_send(message):
                nonlocal replied, response_started
                if message['type'] == 'http.response.start':
                    response_started = True
                if fault:
                    if not replied:
                        replied = True
                        await JSONResponse({'detail': str(fault)}, fault.status)(scope, receive, send)
                else:
                    await send(message)

            await self.app(scope, bounded_receive, guarded_send)
        except (UploadLimit, OSError) as exc:
            if response_started and not replied:
                raise  # 전송·송신 실패에서 두 번째 응답을 보내지 않는다.
            error = _as_limit(exc)
            if not replied:
                await JSONResponse({'detail': str(error)}, error.status)(scope, receive, send)
        finally:
            self.lock.release()

    def _check_request_space(self, temporary, additional):
        """임시 폴더에는 곧 쓸 additional 바이트까지, uploads·data 에는 기본 여유만 확인한다.

        본문 수신 전(선언 크기)과 조각마다(조각 크기) 같은 규칙으로 두 번 쓴다.
        upload_transfer.UploadBudget 은 영상 저장 단계라 uploads 에 additional 을 더하므로 규칙이 다르다.
        """
        reserve = self.settings.upload_reserve_bytes
        check_space(temporary, reserve, additional)
        for path in (self.settings.uploads, self.settings.data):
            check_space(path, reserve)


# ---------------------------------------------------------------------------
# 내부 보조 함수
# ---------------------------------------------------------------------------

def _declared_length(scope):
    """Content-Length 헤더 값(없으면 None). 숫자가 아니거나 음수면 UploadLimit(400)."""
    headers = dict(scope.get('headers', []))
    if b'content-length' not in headers:
        return None
    try:
        declared = int(headers[b'content-length'])
    except ValueError:
        declared = -1
    if declared < 0:
        raise UploadLimit('업로드 요청의 Content-Length가 유효하지 않습니다.', 400)
    return declared


def _as_limit(error):
    """UploadLimit 은 그대로, 디스크 확인 중 OSError 는 '확인할 수 없음'(503)으로 바꾼다."""
    if isinstance(error, UploadLimit):
        return error
    return UploadLimit(SPACE_UNKNOWN_MESSAGE, 503)
