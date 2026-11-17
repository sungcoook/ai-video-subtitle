"""
file_safety.py - 앱이 소유한 파일·폴더만 안전하게 읽고 쓰기 위한 공용 함수.

왜 필요한가:
  업로드 영상, 체크포인트, 출력 파일은 모두 workspace 아래에 앱이 만든다. 누군가 그 자리에
  심볼릭 링크·정션(Windows 폴더 링크)·하드 링크를 끼워 넣으면, 앱이 다른 위치의 파일을
  읽거나 지울 수 있다. 그래서 경로를 쓰기 전에 "링크가 아닌 일반 파일/폴더인지" 확인한다.
  사용자가 입력한 경로는 받지 않는다. 여기의 경로는 모두 DB에 기록된 앱 소유 경로다.

담는 것:
  is_link()            심볼릭 링크 또는 정션인지
  regular_media_file() 원본 영상 경로가 링크 없는 일반 파일인지 확인
  safe_directory()     작업 ID 로 만든 하위 폴더 경로가 안전한지 확인
  sha256_file()        큰 파일의 SHA256
  WINDOWS_RESERVED_NAME Windows 예약 장치 이름 정규식
  atomic_write_bytes() 임시 파일에 쓰고 fsync 후 바꿔치기(중간에 꺼져도 반쯤 쓴 파일이 남지 않음)
"""
import hashlib
import os
import re
import stat
import uuid
from pathlib import Path

from .errors import DomainError

MIB = 1024 * 1024
SAFE_IDENTIFIER = re.compile(r'[A-Za-z0-9_-]{1,128}')   # 작업 폴더 이름으로 쓸 수 있는 ID
UUID_HEX_NAME = re.compile(r'[a-f0-9]{32}')             # uuid4().hex 로 만든 ID·폴더 이름
ATOMIC_TEMP_NAME = re.compile(r'[a-f0-9]{32}\.tmp')     # atomic_write_bytes 가 남길 수 있는 임시 파일 이름
# Windows 예약 장치 이름(CON, NUL, COM1 …). 확장자가 붙어도(NUL.txt) 같은 장치를 가리킨다.
# 다운로드 이름 보정(download_names)이 쓴다. 업로드 거부는 upload_storage 가 더 넓은 규칙을 쓴다.
WINDOWS_RESERVED_NAME = re.compile(r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)', re.I)


def is_link(path):
    """심볼릭 링크이거나 Windows 정션이면 True."""
    path = Path(path)
    return path.is_symlink() or path.is_junction()


def regular_media_file(path):
    """DB에 기록된 원본 영상 경로를 검사해 절대 경로로 돌려준다.

    거부하는 경우: 경로 중간 어디든 링크가 있음(409), 일반 파일이 아니거나 하드 링크가 여러 개(409),
                   파일 없음(404), 권한 문제(503)
    """
    path = Path(path).absolute()
    try:
        for part in (path, *path.parents):
            if is_link(part):
                raise DomainError('연결된 영상 경로는 사용할 수 없습니다.', 409)
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise DomainError('공유 링크 또는 일반 파일이 아닌 영상은 사용할 수 없습니다.', 409)
    except FileNotFoundError:
        raise DomainError('원본 영상 파일이 없습니다.', 404) from None
    except OSError:
        raise DomainError('영상 파일의 접근 권한을 확인해주세요.', 503) from None
    return path


def safe_directory(root, identifier):
    """root/identifier 폴더 경로를 돌려준다(만들지는 않는다).

    identifier 는 영문·숫자·_- 로만 된 1~128자여야 하고, root 와 그 하위 폴더 모두 링크가 아니어야 한다.
    체크포인트(data/checkpoints/<작업 ID>), 업로드(uploads/<묶음 ID>), 초기화 격리 폴더에 쓴다.
    """
    if not SAFE_IDENTIFIER.fullmatch(identifier):
        raise DomainError('작업 파일 식별자가 유효하지 않습니다.', 409)
    folder = root / identifier
    if root.resolve() != root.absolute() or folder.resolve() != folder.absolute():
        raise DomainError('작업 폴더의 링크 경로는 사용할 수 없습니다.', 409)
    for part in (root, folder):
        if is_link(part):
            raise DomainError('작업 폴더의 링크 경로는 사용할 수 없습니다.', 409)
    return folder


def sha256_file(path):
    """파일의 SHA256 16진 문자열. 모델 가중치처럼 큰 파일도 1MiB 씩 나눠 읽는다."""
    digest = hashlib.sha256()
    with Path(path).open('rb') as file:
        while block := file.read(MIB):
            digest.update(block)
    return digest.hexdigest()


def atomic_write_bytes(target, write):
    """target 파일을 "전부 쓰거나, 전혀 안 쓰거나"로 만든다.

    입력: target - 최종 경로, write - 열린 바이너리 파일을 받아 내용을 쓰는 함수
    순서: 같은 폴더의 <임의이름>.tmp 에 쓰기 → flush·fsync(디스크에 확정) → target 으로 바꿔치기
    실패하면 임시 파일을 지우고 예외를 그대로 올린다. target 은 이전 내용 그대로 남는다.
    """
    target = Path(target)
    partial = target.parent / (uuid.uuid4().hex + '.tmp')
    try:
        with partial.open('xb') as file:
            write(file)
            file.flush()
            os.fsync(file.fileno())
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
