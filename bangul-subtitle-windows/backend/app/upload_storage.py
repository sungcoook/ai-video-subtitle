"""Request-owned upload folders; keep original basenames without collisions."""
import errno
import logging
import os
import re
from pathlib import Path

from .checkpoints import safe_directory
from .errors import DomainError


def validate_upload_name(name):
    # Reject names we cannot preserve on both Windows and Linux. Never silently
    # sanitize a name, interpret an alternate data stream, or overwrite a peer.
    if (not name or name in ('.', '..') or name[-1:] in (' ', '.')
            or any(c in '<>:"/\\|?*' or ord(c) < 32 or ord(c) == 127 for c in name)
            # Older Windows also maps superscript ports and "CON .mp4" to devices.
            or re.match(r'^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³]) *(?:\.|$)', name, re.I)
            # NTFS allows 255 UTF-16 units per name; Linux filesystems 255 bytes.
            or len(name.encode('utf-16-le')) > 510 or (os.name != 'nt' and len(name.encode('utf-8')) > 255)):
        raise DomainError('원본 파일명을 안전하게 저장할 수 없습니다. 파일명을 확인해주세요.')
    return name


class UploadStorage:
    def __init__(self, root, batch_id, existing_batch=False):
        self.root = Path(root)
        self.batch_id = batch_id
        self.existing_batch = existing_batch
        self.paths = []
        self.directories = []
        self.batch_folder = None

    def create(self, job_id, name):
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
        # A separate, exclusively created directory preserves even duplicate
        # names within one batch. All parents must remain ordinary directories.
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
        if not keep_files:
            for path in self.paths:
                try:
                    self.discard(path)
                except OSError as exc:
                    logging.error('Incomplete upload cleanup failed (%s)', type(exc).__name__)
        # Never recursively delete: an unexpected file or another request's
        # accepted upload keeps its directory intact. Only prune our creations.
        for folder in reversed(self.directories):
            try:
                folder.rmdir()
            except OSError as exc:
                if exc.errno not in (errno.ENOENT, errno.ENOTEMPTY, errno.EEXIST):
                    logging.error('Upload folder cleanup failed (%s)', type(exc).__name__)
