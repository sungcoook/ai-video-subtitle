"""
upload_guard.py - 업로드 요청 본문이 디스크에 쌓이기 전에 크기·여유 공간을 막는 ASGI 미들웨어.

전체 흐름에서의 위치:
  브라우저 POST /api/uploads → [UploadGuard] → Starlette multipart 파서(임시 폴더에 spool)
  → upload_routes 의 업로드 라우트(UploadStorage·UploadBudget 으로 영상 저장) → DB 작업 등록.
  multipart 파서는 라우트가 실행되기 전에 본문 전체를 임시 파일로 받아 두므로, 라우트 안의
  검사만으로는 "디스크가 꽉 찬 뒤에야 실패"를 막을 수 없다. 그래서 본문을 받는 순간마다 검사한다.

핵심 원칙:
  1. 업로드는 한 번에 하나만 받는다(잠금을 못 잡으면 429).
  2. Content-Length 가 있으면 시작 전에 전체 제한(upload_max_bytes)과 여유 공간을 본다.
  3. 본문 조각을 받을 때마다 누적 크기와 여유 공간(임시 폴더·uploads·data)을 다시 본다.
  4. 실패하면 파서를 MultiPartException 으로 멈추게 하고, 앱의 응답 대신 오류 JSON 한 번만 보낸다.
  5. 여기서 세는 것은 요청 본문 전체 바이트(multipart 경계·필드 포함)다. 파일 하나의 한도(max_file_bytes)와
     영상 수 한도(max_files)는 이 미들웨어가 아니라 upload_routes·UploadBudget·Store.register 가 본다.
     폴더 업로드도 화면이 고른 영상들을 한 요청에 담아 보내므로 이 한도는 "한 번에 올린 영상들의 합"에 걸린다.

한도 기본값 (config.Settings, 환경 변수로 바꿀 수 있다):
    upload_max_bytes     - 요청 하나 전체 8192MB (SUBTITLE_UPLOAD_MAX_MB)
    upload_reserve_bytes - 받은 뒤에도 남겨 둘 여유 512MB (SUBTITLE_UPLOAD_RESERVE_MB)

응답 상태 코드:
    400 Content-Length 가 숫자가 아니거나 음수 / 408 본문이 UPLOAD_IDLE_SECONDS 동안 멈춤
    413 요청 전체 한도 초과 / 429 다른 업로드 처리 중
    503 디스크 여유를 읽지 못함(OSError) / 507 여유 공간 부족

주요 공개 이름:
    UploadGuard          - ASGI 미들웨어 본체
    check_space          - 디스크 여유 검사(upload_routes·UploadBudget 도 쓴다)
    route_path           - 배포 접두사를 뗀 요청 경로(main.SecurityGuard 도 쓴다)
    UploadLimit          - 상태 코드를 담은 거절 예외

의존: starlette(MultiPartException, JSONResponse), shutil.disk_usage, tempfile.gettempdir, asyncio.wait_for.
      내부 모듈은 import 하지 않는다(설정은 main 이 settings 로 넘긴다).
  이 모듈을 쓰는 곳: main(UploadGuard·route_path), upload_routes(check_space·UploadLimit), upload_transfer(UploadLimit)
"""
# 표준 라이브러리: asyncio(본문 수신 대기 시간 제한 wait_for), shutil(disk_usage 로 디스크 여유 읽기),
# tempfile(multipart 파서가 본문을 쌓는 임시 폴더 위치), threading(한 번에 업로드 하나만 받는 잠금)
import asyncio
import shutil
import tempfile
import threading

# starlette: FastAPI 의 바탕 ASGI 프레임워크.
# MultiPartException 을 receive 안에서 던지면 multipart 파서가 본문 읽기를 멈추고 임시 파일을 닫는다.
# JSONResponse 는 앱을 거치지 않고 이 미들웨어가 직접 오류 응답 {'detail': 문구} 를 보낼 때 쓴다.
from starlette.formparsers import MultiPartException
from starlette.responses import JSONResponse

# 이 미들웨어가 지키는 유일한 경로(POST 만). upload_routes 의 @app.post('/api/uploads') 와 같아야 한다.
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
    입력: scope - ASGI 연결 정보(path, root_path)
    출력: '/' 로 시작하는 앱 내부 경로(str). 접두사가 없거나 path 가 접두사로 시작하지 않으면 path 그대로.
    예: root_path='/app', path='/app/api/uploads' → '/api/uploads'
    왜: 역방향 프록시 아래 하위 경로로 배포하면 서버에 따라 scope['path'] 에 접두사가 붙어 온다.
        접두사를 떼지 않으면 업로드 경로 비교가 어긋나 검사를 건너뛴다.
    """
    path = scope.get('path', '')
    root = scope.get('root_path', '').rstrip('/')
    # '/app' 이 '/application' 과 겹치지 않게 경로 조각 경계('/')까지 맞을 때만 뗀다.
    if root and (path == root or path.startswith(root + '/')):
        return path[len(root):] or '/'
    return path


def check_space(path, reserve, additional=0):
    """path 가 있는 디스크에 reserve + additional 바이트 이상 남았는지 확인한다.

    호출: 이 모듈의 _check_request_space, upload_routes 업로드 라우트(시작 전 한 번 + UploadBudget 에 넘겨 조각마다)
    입력: path - 여유를 볼 폴더(그 폴더가 있는 디스크 전체를 본다), reserve - 늘 남겨 둘 여유 바이트
          (settings.upload_reserve_bytes), additional - 곧 쓸 바이트 수
    출력: 없음. 부족하면 예외.
    실패: UploadLimit(507). 경로를 못 읽으면 OSError 가 그대로 올라간다(이 미들웨어 안에서는 _as_limit 가 503 으로 바꾼다).
    주의: 테스트가 patch.object(upload_routes, 'check_space') 와 patch('backend.app.upload_guard.check_space') 로
          바꿔 끼운다. upload_routes 는 이 이름을 모듈 전역으로 import 해 두고, 이 모듈도 전역 이름으로 부른다.
    """
    if shutil.disk_usage(path).free < reserve + additional:
        raise UploadLimit(NO_SPACE_MESSAGE, 507)


class UploadLimit(Exception):
    """업로드를 거절하는 이유와 HTTP 상태 코드(400·408·413·503·507)를 함께 담는 예외.

    입력: message - 화면에 보일 한글 문구(str(exc) 로 꺼낸다), status - HTTP 상태 코드(.status)
    왜 DomainError 가 아닌가: 한 파일만 거절하는 DomainError 와 구분해 "요청 전체를 버린다"는 뜻을 싣는다.
        upload_routes 가 파일 반복문 밖에서 잡아 DomainError(문구, status) 로 바꿔 화면에 보낸다.
    """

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
          잠금은 요청이 끝날 때(finally)까지 잡는다. 그래서 업로드 라우트의 파일 복사·해시가 control 밖에서
          돌아도 동시에 두 업로드가 디스크를 쓰지 않는다.
    """

    def __init__(self, app, settings):
        self.app = app
        self.settings = settings
        # 프로세스 전체에 미들웨어 객체가 하나이므로 이 잠금이 "한 번에 업로드 하나"를 보장한다.
        self.lock = threading.Lock()

    async def __call__(self, scope, receive, send):
        """ASGI 진입점. 업로드 요청이 아니면 그대로 넘기고, 업로드 요청이면 receive·send 를 감싸 검사한다.

        입력: scope·receive·send - ASGI 표준 인자
        흐름: 0) 대상 판정·잠금 → 1) 수신 전 검사 → 2) 조각마다 검사(bounded_receive)
              → 3) 응답 바꿔치기(guarded_send) → 예외 정리 → 잠금 해제
        """
        # ── 0. 대상이 아니면 손대지 않는다(웹소켓·lifespan·다른 경로·GET) ──
        if scope['type'] != 'http' or scope['method'] != 'POST' or route_path(scope) != UPLOAD_ROUTE:
            return await self.app(scope, receive, send)
        # 다른 업로드가 진행 중이면 기다리지 않고 바로 429 로 거절한다(본문을 읽지 않는다).
        if not self.lock.acquire(blocking=False):
            return await JSONResponse({'detail': BUSY_MESSAGE}, 429)(scope, receive, send)
        fault = None              # 본문을 받다가 생긴 거절 사유(있으면 앱 응답 대신 이것을 보낸다)
        replied = False           # 오류 응답을 이미 보냈는지
        response_started = False  # 앱이 응답을 시작했는지
        received = 0              # 지금까지 받은 본문 바이트 수
        settings = self.settings
        try:
            # ── 1. 본문을 받기 전: 선언된 크기와 여유 공간 ──
            # Content-Length 가 없는 요청(chunked)은 declared=None 이라 여기서는 기본 여유만 보고,
            # 실제 크기는 2단계의 누적 검사가 잡는다. 여기서 난 예외는 아래 except 가 오류 JSON 으로 바꾼다.
            declared = _declared_length(scope)
            if declared is not None and declared > settings.upload_max_bytes:
                raise UploadLimit(TOO_LARGE_MESSAGE, 413)
            temporary = tempfile.gettempdir()
            self._check_request_space(temporary, declared or 0)

            # ── 2. 본문 조각마다: 누적 크기와 여유 공간 ──
            # 앱(multipart 파서)이 본문을 달라고 할 때마다 불린다. 조각을 파서에 넘기기 전에 검사하므로
            # 한도를 넘긴 조각은 임시 파일에 쓰이지 않는다.
            async def bounded_receive():
                nonlocal received, fault
                try:
                    # 브라우저가 FIN 없이 사라지면(모바일 망 전환 등) receive 가 영원히 기다려 잠금이 안 풀린다.
                    message = await asyncio.wait_for(receive(), UPLOAD_IDLE_SECONDS)
                except asyncio.TimeoutError:
                    fault = UploadLimit(STALLED_MESSAGE, 408)
                    raise MultiPartException(str(fault)) from None
                # 'http.disconnect' 같은 다른 메시지는 세지 않고 그대로 넘긴다.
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
            # 파서가 MultiPartException 을 받으면 앱은 자기 나름의 400 응답을 보내려 한다. 그 응답의
            # start·body 메시지를 모두 버리고, 첫 메시지 때 우리 상태 코드(408·413·507·503)와 문구로 바꿔 보낸다.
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
            # 여기로 오는 경우: 1단계 검사 실패, 또는 앱 안에서 UploadLimit·OSError 가 처리되지 않고 올라온 경우.
            # 앱이 이미 정상 응답을 시작했다면(response_started) 그 뒤의 OSError 는 송신 실패이므로 다시 올린다.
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
        입력: temporary - multipart spool 이 쌓이는 임시 폴더, additional - 곧 받을 바이트 수
        실패: UploadLimit(507) 또는 OSError(경로를 읽지 못함). 호출자가 _as_limit 로 정리한다.
        왜 세 곳: 본문은 임시 폴더에 먼저 쌓이고, 그 뒤 영상은 uploads 에, 작업 DB 는 data 에 쓰인다.
                 어느 한 곳이라도 여유가 없으면 받은 뒤에 실패하므로 받기 전에 거절한다.
        """
        reserve = self.settings.upload_reserve_bytes
        check_space(temporary, reserve, additional)
        for path in (self.settings.uploads, self.settings.data):
            check_space(path, reserve)


# ---------------------------------------------------------------------------
# 내부 보조 함수
# ---------------------------------------------------------------------------

def _declared_length(scope):
    """Content-Length 헤더 값(없으면 None). 숫자가 아니거나 음수면 UploadLimit(400).

    입력: scope['headers'] - ASGI 규격대로 (소문자 bytes 이름, bytes 값) 쌍의 목록
    출력: 바이트 수(int) 또는 None(헤더 없음 = 크기를 미리 알 수 없는 요청)
    """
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
    """UploadLimit 은 그대로, 디스크 확인 중 OSError 는 '확인할 수 없음'(503)으로 바꾼다.

    왜: OSError 의 원래 문구에는 서버 경로가 들어 있을 수 있다. 화면에는 정해진 한글 안내만 보낸다.
    """
    if isinstance(error, UploadLimit):
        return error
    return UploadLimit(SPACE_UNKNOWN_MESSAGE, 503)
