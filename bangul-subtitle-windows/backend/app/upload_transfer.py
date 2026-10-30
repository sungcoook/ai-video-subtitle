"""
upload_transfer.py - 업로드 영상 하나를 저장 파일로 복사하면서 요청 전체 바이트를 센다.

전체 흐름에서의 위치:
  UploadGuard(본문 수신 중 검사) → multipart 파서 → main 업로드 라우트가 파일마다
  UploadBudget.copy(업로드 스트림, 저장 파일, SHA256 객체)를 부른다.
  복사된 영상은 UploadStorage 가 만든 uploads/<묶음 ID>/<작업 ID>/<원본 이름> 에 남는다.

원칙:
  - 거절된 파일의 바이트도 요청 전체 합계(total)에 들어간다. 그래서 요청마다 객체 하나를 쓴다.
  - 조각(1MiB)마다 요청 전체 제한, 파일별 제한, 디스크 여유를 확인한 뒤에만 쓴다.

의존: upload_guard.UploadLimit, errors.DomainError
"""
from .errors import DomainError
from .file_safety import MIB
from .upload_guard import UploadLimit


class UploadBudget:
    """요청 하나 동안 받은 바이트 수를 누적하는 복사기.

    호출: main 업로드 라우트(UploadBudget(settings, check_space))
    입력: space_check - main 이 넘기는 upload_guard.check_space. 테스트가 main.check_space 를
          patch 하므로 직접 import 하지 않고 주입받는다.
    """

    def __init__(self, settings, space_check):
        self.settings = settings
        self.space_check = space_check
        self.total = 0

    def copy(self, stream, output, digest):
        """stream 을 1MiB 씩 output 에 쓰고 digest(hashlib 객체)를 갱신한다.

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
