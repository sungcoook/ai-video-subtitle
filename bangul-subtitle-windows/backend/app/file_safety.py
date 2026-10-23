"""Checks for database-owned media; no user-supplied paths are accepted."""
import stat
from pathlib import Path


def regular_media_file(path):
    from .errors import DomainError
    path = Path(path).absolute()
    try:
        for part in (path, *path.parents):
            if part.is_symlink() or (hasattr(part, 'is_junction') and part.is_junction()):
                raise DomainError('연결된 영상 경로는 사용할 수 없습니다.', 409)
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise DomainError('공유 링크 또는 일반 파일이 아닌 영상은 사용할 수 없습니다.', 409)
    except FileNotFoundError:
        raise DomainError('원본 영상 파일이 없습니다.', 404) from None
    except OSError:
        raise DomainError('영상 파일의 접근 권한을 확인해주세요.', 503) from None
    return path
