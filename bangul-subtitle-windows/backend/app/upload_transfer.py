"""
upload_transfer.py - 업로드 영상 하나를 저장 파일로 복사하면서 요청 전체 바이트를 센다.

전체 흐름에서의 위치:
  UploadGuard(본문 수신 중 검사) → multipart 파서 → upload_routes 의 업로드 라우트(POST /api/uploads)가
  파일마다 UploadBudget.copy(업로드 스트림, 저장 파일, SHA256 객체)를 부른다.
  복사된 영상은 UploadStorage 가 만든 uploads/<묶음 ID>/<작업 ID>/<원본 이름> 에 남는다.
  해시(digest)는 라우트가 jobs.digest 로 등록한다.

핵심 원칙:
  - 거절된 파일의 바이트도 요청 전체 합계(total)에 들어간다. 그래서 요청마다 객체 하나를 쓴다.
  - 조각(1MiB)마다 요청 전체 제한, 파일별 제한, 디스크 여유를 확인한 뒤에만 쓴다.
  - 한도 두 가지의 범위가 다르다. 요청 전체(upload_max_bytes, 기본 8192MB)를 넘으면 UploadLimit 으로
    요청 전체를 버리고, 파일 하나(max_file_bytes, 기본 2048MB)를 넘으면 DomainError 로 그 파일만 거절한다.
    폴더로 여러 영상을 올려도 파일별 한도는 영상 한 개마다 따로 센다.

의존: upload_guard.UploadLimit, errors.DomainError, file_safety.MIB(1024*1024)
  이 모듈을 쓰는 곳: upload_routes
"""
# 파일 하나만 거절하는 업무 오류(파일별 한도 초과, 400)
from .errors import DomainError
# 1MiB(1024*1024). 한 번에 읽고 쓰는 조각 크기
from .file_safety import MIB
# 요청 전체를 버리는 거절 예외(요청 전체 한도 413, 디스크 부족 507)
from .upload_guard import UploadLimit


class UploadBudget:
    """요청 하나 동안 받은 바이트 수를 누적하는 복사기.

    호출: upload_routes 업로드 라우트(UploadBudget(settings, check_space))
    입력: settings - config.Settings(upload_max_bytes·max_file_bytes·upload_reserve_bytes·uploads·data 를 읽는다),
          space_check - upload_routes 가 넘기는 upload_guard.check_space. 테스트가 upload_routes.check_space 를
          patch 하므로 직접 import 하지 않고 주입받는다.
    주의: 테스트가 patch.object(UploadBudget, 'copy') 로 복사를 바꿔 끼운다.
    """

    def __init__(self, settings, space_check):
        self.settings = settings
        self.space_check = space_check
        # 이 요청에서 지금까지 읽은 바이트 수(거절된 파일 포함)
        self.total = 0

    def copy(self, stream, output, digest):
        """stream 을 1MiB 씩 output 에 쓰고 digest(hashlib 객체)를 갱신한다.

        입력: stream - UploadFile.file(multipart 파서가 임시 폴더에 받아 둔 파일), output - 'xb' 로 연 저장 파일,
              digest - hashlib.sha256() 객체(호출자가 끝난 뒤 hexdigest 를 꺼낸다)
        출력: 없음. 부작용으로 self.total 이 늘고 output 에 바이트가 쓰인다.
        실패: 요청 전체 초과 UploadLimit(413), 파일별 초과 DomainError(400), 공간 부족 UploadLimit(507).
              실패하면 output 에는 앞 조각까지만 남는다. 지우는 일은 UploadStorage.cleanup 이 한다.
        주의: 여유 공간 규칙이 UploadGuard 와 다르다. 여기서는 영상을 uploads 에 쓰므로
              uploads 에 조각 크기를 더해 확인하고, data 는 기본 여유만 본다.
        """
        size = 0
        while chunk := stream.read(MIB):
            size += len(chunk)
            self.total += len(chunk)
            if self.total > self.settings.upload_max_bytes:
                raise UploadLimit('요청 전체 업로드 용량 제한을 초과했습니다.', 413)
            if size > self.settings.max_file_bytes:
                raise DomainError('파일별 업로드 용량 제한을 초과했습니다.')
            self.space_check(self.settings.uploads, self.settings.upload_reserve_bytes, len(chunk))
            self.space_check(self.settings.data, self.settings.upload_reserve_bytes)
            digest.update(chunk)
            output.write(chunk)
