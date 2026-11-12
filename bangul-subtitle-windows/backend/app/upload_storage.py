"""
upload_storage.py - 업로드 요청 하나가 만든 폴더·파일을 관리한다. 원본 파일명은 바꾸지 않고 보존한다.

전체 흐름에서의 위치:
  main 업로드 라우트가 요청마다 UploadStorage 를 만들고, 영상마다 create() 로 저장 경로를 받는다.
  저장 구조: uploads/<묶음 ID>/<작업 ID>/<원본 파일명>
  성공하면 경로가 jobs.path 로 DB에 들어가고, 실패하면 cleanup() 이 이번 요청이 만든 것만 지운다.
  나중에 작업 초기화(reset_jobs)가 같은 구조인지 다시 확인하고 <작업 ID> 폴더째 격리한다.

원칙:
  1. 원본 이름을 몰래 고치지 않는다. Windows·Linux 양쪽에 그대로 저장할 수 없는 이름은 거절한다.
  2. 영상마다 전용 폴더를 배타적으로(mkdir) 만든다. 같은 묶음 안 같은 이름 영상도 덮어쓰지 않는다.
  3. 지울 때 재귀 삭제를 하지 않는다. 내가 만든 파일과 빈 폴더만 지운다.

의존: file_safety.safe_directory, errors.DomainError
"""
import errno
import logging
import os
import re
from pathlib import Path

from .diagnostics import describe
from .errors import DomainError
from .file_safety import is_link, safe_directory

FORBIDDEN_NAME_CHARACTERS = '<>:"/\\|?*'   # Windows 파일명에 쓸 수 없는 문자
DELETE_CHARACTER = 127
# W5: 예전 Windows 는 첨자 포트(COM¹)·'CON .mp4'·CONIN$/CONOUT$ 도 장치로 해석한다.
# 다운로드 이름 보정용 file_safety.WINDOWS_RESERVED_NAME 보다 넓게 거부한다.
UPLOAD_RESERVED_NAME = re.compile(r'^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³]) *(?:\.|$)', re.I)
UPLOAD_FOLDER_NAME = re.compile(r'[a-f0-9]{32}')   # 묶음·영상 폴더 이름(uuid4().hex)
NTFS_NAME_MAX_UTF16_BYTES = 510   # NTFS 이름 한도 255 UTF-16 단위
POSIX_NAME_MAX_BYTES = 255        # Linux 파일시스템 이름 한도 255바이트


def validate_upload_name(name):
    """원본 파일명을 그대로 저장해도 안전하면 그대로 돌려주고, 아니면 DomainError(400).

    호출: UploadStorage.create, reset_jobs.ResetJobs.manifest(저장된 이름이 규칙을 지키는지 재확인)
    거절: 빈 이름, '.'/'..', 끝이 공백·마침표, 금지 문자·제어 문자, Windows 예약 이름(CON, NUL.txt, CON .mp4 …),
          파일시스템 이름 길이 한도 초과
    왜: 이름을 몰래 바꾸거나, ':' 로 대체 데이터 스트림(ADS)이 열리거나, 다른 파일을 덮어쓰지 않도록.
    """
    if (not name or name in ('.', '..') or name[-1:] in (' ', '.')
            or any(char in FORBIDDEN_NAME_CHARACTERS or ord(char) < 32 or ord(char) == DELETE_CHARACTER
                   for char in name)
            or UPLOAD_RESERVED_NAME.match(name)
            # W4: 너무 긴 이름 하나가 OSError(503)로 요청 전체를 버리지 않도록 미리 거부한다
            or len(name.encode('utf-16-le')) > NTFS_NAME_MAX_UTF16_BYTES
            or (os.name != 'nt' and len(name.encode('utf-8')) > POSIX_NAME_MAX_BYTES)):
        raise DomainError('원본 파일명을 안전하게 저장할 수 없습니다. 파일명을 확인해주세요.')
    return name


def remove_orphan_uploads(root, known_job_ids):
    """서버 시작 때 uploads/<묶음>/<작업 ID>/ 중 jobs 에 없는 영상 폴더를 지우고, 지운 폴더 수를 돌려준다.

    호출: main.lifespan (복구 직후, 요청을 받기 전이라 진행 중인 업로드가 없다)
    왜: 업로드는 최종 경로에 바로 쓰고 실패 정리는 요청의 finally 뿐이다. 받는 도중 프로세스가 죽으면
        DB 행 없는 수 GB 파일이 남고, 작업 초기화는 DB 에 있는 영상만 지운다.
    주의: 앱이 만든 모양(32자 16진 묶음 폴더 아래 32자 16진 영상 폴더, 링크 아님, 안에 일반 파일만)일 때만 지운다.
          실패는 로그만 남긴다(정리 때문에 서버 시작을 막지 않는다).
    """
    root, removed = Path(root), 0
    if not root.is_dir():
        return 0
    for batch in root.iterdir():
        if not UPLOAD_FOLDER_NAME.fullmatch(batch.name) or is_link(batch) or not batch.is_dir():
            continue
        try:
            for folder in batch.iterdir():
                if (folder.name in known_job_ids or not UPLOAD_FOLDER_NAME.fullmatch(folder.name)
                        or is_link(folder) or not folder.is_dir()):
                    continue
                files = list(folder.iterdir())
                if any(is_link(file) or not file.is_file() for file in files):
                    continue
                for file in files:
                    file.unlink()
                folder.rmdir()
                removed += 1
            if not any(batch.iterdir()):
                batch.rmdir()
        except OSError as exc:
            logging.error('Orphan upload cleanup failed (%s)', describe(exc))
    if removed:
        logging.info('Removed %s unregistered upload folders', removed)
    return removed


class UploadStorage:
    """업로드 요청 하나가 만든 경로를 기억했다가, 실패하면 그것만 정리한다.

    입력: root - settings.uploads, batch_id - 묶음 ID,
          existing_batch - 기존 묶음에 영상을 추가하는 요청이면 True(묶음 폴더가 이미 있어도 된다)
    """

    def __init__(self, root, batch_id, existing_batch=False):
        self.root = Path(root)
        self.batch_id = batch_id
        self.existing_batch = existing_batch
        self.paths = []          # 이번 요청이 만들 영상 파일 경로
        self.directories = []    # 이번 요청이 새로 만든 폴더(정리할 때 역순으로 지운다)
        self.batch_folder = None

    def create(self, job_id, name):
        """영상 하나의 저장 경로 uploads/<묶음 ID>/<작업 ID>/<name> 를 만들고 돌려준다.

        파일은 만들지 않는다(호출자가 열어서 쓴다). 폴더만 만든다.
        실패: 이름이 안전하지 않음(400), 묶음 폴더나 영상 폴더가 이미 있음(409).
        """
        validate_upload_name(name)
        if self.batch_folder is None:
            folder = safe_directory(self.root, self.batch_id)
            try:
                folder.mkdir()
            except FileExistsError:
                if not self.existing_batch or not folder.is_dir():
                    raise DomainError('업로드 작업 폴더가 이미 존재합니다. 새 작업으로 다시 등록해주세요.', 409) from None
            else:
                self.directories.append(folder)
            self.batch_folder = folder
        # 영상마다 배타적으로 만든 전용 폴더가 있어야 같은 묶음 안 중복 이름도 보존된다.
        # 상위 폴더는 모두 링크가 아닌 일반 폴더여야 한다(safe_directory 가 확인).
        folder = safe_directory(self.batch_folder, job_id)
        try:
            folder.mkdir()
        except FileExistsError:
            raise DomainError('영상 저장 폴더가 이미 존재합니다. 다시 등록해주세요.', 409) from None
        self.directories.append(folder)
        path = folder / name
        self.paths.append(path)
        return path

    def discard(self, path):
        path.unlink(missing_ok=True)

    def cleanup(self, keep_files=False):
        """이번 요청이 만든 파일(keep_files=False 일 때)과 빈 폴더를 지운다. 예외를 올리지 않는다.

        호출: main 업로드 라우트의 finally. 성공한 요청은 keep_files=True 로 빈 폴더만 정리한다.
        주의: 재귀 삭제를 하지 않는다. 예상 밖 파일이나 다른 요청이 받은 업로드가 있는 폴더는
              비어 있지 않으므로 rmdir 이 실패하고 그대로 남는다.
        """
        if not keep_files:
            for path in self.paths:
                try:
                    self.discard(path)
                except OSError as exc:
                    logging.error('Incomplete upload cleanup failed (%s)', describe(exc))
        for folder in reversed(self.directories):
            try:
                folder.rmdir()
            except OSError as exc:
                if exc.errno not in (errno.ENOENT, errno.ENOTEMPTY, errno.EEXIST):
                    logging.error('Upload folder cleanup failed (%s)', describe(exc))
