"""Bound upload bodies before multipart spooling, plus disk headroom checks."""
import shutil
import tempfile
import threading

from starlette.formparsers import MultiPartException
from starlette.responses import JSONResponse


def route_path(scope):
    """Normalize a trusted ASGI deployment prefix, without changing routing."""
    path, root = scope.get('path', ''), scope.get('root_path', '').rstrip('/')
    return (path[len(root):] or '/') if root and (path == root or path.startswith(root + '/')) else path


def check_space(path, reserve, additional=0):
    if shutil.disk_usage(path).free < reserve + additional:
        raise UploadLimit('업로드 저장공간이 부족합니다. 임시 폴더와 작업 폴더의 여유 공간을 확인해주세요.', 507)


class UploadLimit(Exception):
    def __init__(self, message, status):
        super().__init__(message)
        self.status=status


class UploadGuard:
    def __init__(self, app, settings):
        self.app,self.settings=app,settings
        # Multipart spooling happens before the route's existing control lock.
        self.lock=threading.Lock()

    async def __call__(self, scope, receive, send):
        if scope['type']!='http' or scope['method']!='POST' or route_path(scope)!='/api/uploads':
            return await self.app(scope,receive,send)
        if not self.lock.acquire(blocking=False):
            return await JSONResponse({'detail':'다른 영상 업로드를 처리 중입니다. 완료 후 다시 등록해주세요.'},429)(scope,receive,send)
        fault=None;replied=False;received=0;response_started=False
        settings=self.settings
        try:
            headers=dict(scope.get('headers',[]))
            try:
                declared=int(headers[b'content-length']) if b'content-length' in headers else None
                if declared is not None and declared<0:raise ValueError()
            except ValueError:
                raise UploadLimit('업로드 요청의 Content-Length가 유효하지 않습니다.',400)
            if declared is not None and declared>settings.upload_max_bytes:
                raise UploadLimit('요청 전체 업로드 용량 제한을 초과했습니다. 파일을 나누어 등록해주세요.',413)
            temporary=tempfile.gettempdir()
            check_space(temporary,settings.upload_reserve_bytes,declared or 0)
            for path in (settings.uploads,settings.data):
                check_space(path,settings.upload_reserve_bytes)

            async def bounded_receive():
                nonlocal received,fault
                message=await receive()
                if message['type']=='http.request':
                    size=len(message.get('body',b''));received+=size
                    try:
                        if received>settings.upload_max_bytes:
                            raise UploadLimit('요청 전체 업로드 용량 제한을 초과했습니다. 파일을 나누어 등록해주세요.',413)
                        check_space(temporary,settings.upload_reserve_bytes,size)
                        for path in (settings.uploads,settings.data):
                            check_space(path,settings.upload_reserve_bytes)
                    except (UploadLimit,OSError) as exc:
                        fault=exc if isinstance(exc,UploadLimit) else UploadLimit('업로드 저장공간을 확인할 수 없습니다. 경로·권한을 확인해주세요.',503)
                        # Starlette closes multipart spooled files on parse failure.
                        raise MultiPartException(str(fault)) from None
                return message

            async def guarded_send(message):
                nonlocal replied,response_started
                if message['type']=='http.response.start':response_started=True
                if fault:
                    if not replied:
                        replied=True
                        await JSONResponse({'detail':str(fault)},fault.status)(scope,receive,send)
                else:
                    await send(message)
            await self.app(scope,bounded_receive,guarded_send)
        except (UploadLimit,OSError) as exc:
            if response_started and not replied:
                raise  # Do not send a second response on transport/send failure.
            error=exc if isinstance(exc,UploadLimit) else UploadLimit('업로드 저장공간을 확인할 수 없습니다. 경로·권한을 확인해주세요.',503)
            if not replied:
                await JSONResponse({'detail':str(error)},error.status)(scope,receive,send)
        finally:
            self.lock.release()
