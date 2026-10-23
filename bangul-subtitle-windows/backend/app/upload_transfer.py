"""Request-wide received-byte accounting, including rejected files."""
from .errors import DomainError
from .upload_guard import UploadLimit


class UploadBudget:
    def __init__(self, settings, space_check):
        self.settings = settings
        self.space_check = space_check
        self.total = 0

    def copy(self, stream, output, digest):
        size = 0
        while chunk := stream.read(1024 * 1024):
            size += len(chunk)
            self.total += len(chunk)
            if self.total>self.settings.upload_max_bytes:
                raise UploadLimit('요청 전체 업로드 용량 제한을 초과했습니다.',413)
            if size > self.settings.max_file_bytes:
                raise DomainError('파일별 업로드 용량 제한을 초과했습니다.')
            self.space_check(self.settings.uploads,self.settings.upload_reserve_bytes,len(chunk))
            self.space_check(self.settings.data,self.settings.upload_reserve_bytes)
            digest.update(chunk)
            output.write(chunk)
