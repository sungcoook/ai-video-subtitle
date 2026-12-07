"""
upload_storage.py - 업로드 요청 하나가 만든 폴더·파일을 관리한다. 원본 파일명은 바꾸지 않고 보존한다.

전체 흐름에서의 위치:
  upload_routes 의 업로드 라우트(POST /api/uploads)가 요청마다 UploadStorage 를 만들고,
  영상마다 create() 로 저장 경로를 받는다.
  저장 구조: uploads/<묶음 ID>/<작업 ID>/<원본 파일명>   (두 ID 는 uuid4().hex, 32자 16진)
  성공하면 경로가 jobs.path 로 DB에 들어가고, 실패하면 cleanup() 이 이번 요청이 만든 것만 지운다.
  나중에 작업 초기화(reset_jobs)가 같은 구조인지 다시 확인하고 <작업 ID> 폴더째 격리한다.
  서버 시작 때는 main.lifespan 이 remove_orphan_uploads 로 DB 에 없는 영상 폴더를 치운다.
  폴더 업로드의 상대 경로(jobs.relative_path)는 DB 에만 남는다. 디스크에는 폴더 구조를 만들지 않고
  영상 한 개마다 <작업 ID> 폴더 하나를 둔다(폴더 업로드는 여러 영상을 등록하는 수단일 뿐이다).

핵심 원칙:
  1. 원본 이름을 몰래 고치지 않는다. Windows·Linux 양쪽에 그대로 저장할 수 없는 이름은 거절한다.
  2. 영상마다 전용 폴더를 배타적으로(mkdir) 만든다. 같은 묶음 안 같은 이름 영상도 덮어쓰지 않는다.
  3. 지울 때 재귀 삭제를 하지 않는다. 내가 만든 파일과 빈 폴더만 지운다.
  4. 링크(심볼릭 링크·정션)는 따라가지 않는다. 만들 때는 safe_directory 가, 지울 때는 is_link 가 거른다.

주요 공개 이름:
    validate_upload_name(name)        - 원본 파일명을 그대로 저장해도 되는지 검사
    remove_orphan_uploads(root, ids)  - 서버 시작 때 DB 에 없는 영상 폴더 삭제
    UploadStorage                     - 요청 하나의 폴더 생성·실패 정리

의존: file_safety(safe_directory·is_link·UUID_HEX_NAME), errors.DomainError, diagnostics.describe(로그용 예외 요약)
  이 모듈을 쓰는 곳: upload_routes(UploadStorage), main(remove_orphan_uploads),
      store·reset_jobs(validate_upload_name 으로 저장된 이름을 다시 확인)
"""
# 표준 라이브러리: errno(rmdir 실패 원인 구분), logging(정리 실패 로그), os(운영체제 판별 os.name),
# re(Windows 예약 이름 정규식), pathlib.Path(경로 조작)
import errno
import logging
import os
import re
from pathlib import Path

# 로그에 경로·예외 문구 없이 예외 종류와 호출 위치만 남기는 요약 함수
from .diagnostics import describe
# 화면에 한글 문구와 HTTP 상태 코드로 전달되는 업무 오류
from .errors import DomainError
# UUID_HEX_NAME - 32자 16진 ID 정규식, is_link - 심볼릭 링크·정션 판정,
# safe_directory - 이름 규칙(영문·숫자·_-)과 링크 여부를 확인한 root/ID 경로(만들지는 않는다)
from .file_safety import UUID_HEX_NAME, is_link, safe_directory

# 아래 상수는 모두 validate_upload_name 의 거절 기준이다.
# '/' 와 '\\' 가 들어 있어 경로 구분자가 섞인 이름(다른 폴더로 빠져나가는 이름)도 여기서 걸린다.
FORBIDDEN_NAME_CHARACTERS = '<>:"/\\|?*'   # Windows 파일명에 쓸 수 없는 문자
# ASCII DEL(0x7F). 0~31 제어 문자와 함께 거절한다(보이지 않아 다른 파일과 구분할 수 없는 이름이 된다).
DELETE_CHARACTER = 127
# W5: 예전 Windows 는 첨자 포트(COM¹)·'CON .mp4'·CONIN$/CONOUT$ 도 장치로 해석한다.
# 다운로드 이름 보정용 file_safety.WINDOWS_RESERVED_NAME 보다 넓게 거부한다.
# 정규식: 이름이 장치 이름으로 시작하고, 그 뒤에 공백 0개 이상, 그리고 '.' 또는 이름 끝이 오면 일치한다(대소문자 무시).
#   일치: 'CON', 'nul.txt', 'CON .mp4', 'COM1.mp4', 'COM¹', 'LPT²', 'CONIN$'
#   불일치: 'CONFERENCE.mp4'(장치 이름 뒤가 '.'·끝이 아님), 'COM0.mp4', 'my CON.mp4'
UPLOAD_RESERVED_NAME = re.compile(r'^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³]) *(?:\.|$)', re.I)
# 이름 한 조각의 길이 한도. 바이트로 비교하려고 UTF-16 단위 255개를 510바이트로 적었다(utf-16-le 는 단위당 2바이트).
# 한글 한 글자는 UTF-16 으로 1단위(2바이트), UTF-8 로 3바이트라 Linux 쪽 한도가 먼저 찬다(한글 85자).
NTFS_NAME_MAX_UTF16_BYTES = 510   # NTFS 이름 한도 255 UTF-16 단위
POSIX_NAME_MAX_BYTES = 255        # Linux 파일시스템 이름 한도 255바이트


def validate_upload_name(name):
    """원본 파일명을 그대로 저장해도 안전하면 그대로 돌려주고, 아니면 DomainError(400).

    호출: UploadStorage.create, reset_jobs 의 _job_paths(초기화 대상 영상의 저장된 이름이 규칙을 지키는지 재확인),
          store(Store.relocate_media 가 옛 경로의 영상을 옮기기 전에 jobs.name 을 재확인)
    입력: name - 경로가 아닌 파일명 한 조각(str). 업로드 라우트는 UploadFile.filename 을 그대로 넘긴다.
    출력: 받은 name 그대로(검사만 하고 고치지 않는다).
    거절: 빈 이름, '.'/'..', 끝이 공백·마침표, 금지 문자·제어 문자, Windows 예약 이름(CON, NUL.txt, CON .mp4 …),
          파일시스템 이름 길이 한도 초과
    왜: 이름을 몰래 바꾸거나, ':' 로 대체 데이터 스트림(ADS)이 열리거나, 다른 파일을 덮어쓰지 않도록.
        끝의 공백·마침표는 Windows 가 저장할 때 조용히 떼어 내 DB 의 이름과 디스크의 이름이 달라진다.
    주의: NTFS 길이 검사는 운영체제와 무관하게 하고(Windows 로 옮겨도 열리게), UTF-8 255바이트 검사는
          Windows 가 아닐 때만 한다.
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
    입력: root - settings.uploads, known_job_ids - jobs 표의 모든 영상 ID 집합(main 이 Store.waveform_jobs 로 모은다)
    출력: 지운 영상 폴더 수(int). uploads 폴더가 없으면 0.
    부작용: 고아 영상 폴더와 그 안의 파일 삭제, 비게 된 묶음 폴더 삭제, 지운 수를 INFO 로그로 남김.
    """
    root, removed = Path(root), 0
    if not root.is_dir():
        return 0
    for batch in root.iterdir():
        # 1) 묶음 폴더 모양이 아니면(사용자가 직접 넣은 폴더·파일, 링크) 들여다보지도 않는다.
        if not UUID_HEX_NAME.fullmatch(batch.name) or is_link(batch) or not batch.is_dir():
            continue
        try:
            for folder in batch.iterdir():
                # 2) DB 에 있는 영상, 영상 폴더 모양이 아닌 것, 링크는 건드리지 않는다.
                if (folder.name in known_job_ids or not UUID_HEX_NAME.fullmatch(folder.name)
                        or is_link(folder) or not folder.is_dir()):
                    continue
                # 3) 안에 하위 폴더나 링크가 하나라도 있으면 앱이 만든 모양이 아니므로 통째로 남긴다.
                files = list(folder.iterdir())
                if any(is_link(file) or not file.is_file() for file in files):
                    continue
                # 4) 일반 파일만 하나씩 지운 뒤 빈 폴더를 지운다(재귀 삭제 함수를 쓰지 않는다).
                for file in files:
                    file.unlink()
                folder.rmdir()
                removed += 1
            # 5) 영상 폴더가 모두 사라져 빈 묶음 폴더만 지운다. 등록된 영상이 남아 있으면 그대로 둔다.
            if not any(batch.iterdir()):
                batch.rmdir()
        except OSError as exc:
            logging.error('Orphan upload cleanup failed (%s)', describe(exc))
    if removed:
        logging.info('Removed %s unregistered upload folders', removed)
    return removed


class UploadStorage:
    """업로드 요청 하나가 만든 경로를 기억했다가, 실패하면 그것만 정리한다.

    호출: upload_routes 의 POST /api/uploads (요청마다 객체 하나. 요청 사이에 공유하지 않는다)
    입력: root - settings.uploads, batch_id - 묶음 ID,
          existing_batch - 기존 묶음에 영상을 추가하는 요청이면 True(묶음 폴더가 이미 있어도 된다)
    쓰는 순서: create()(영상마다) → 호출자가 파일 쓰기 → 거절된 영상은 discard() → 끝에 cleanup()
    주의: 스레드 안전하지 않다. 동시 업로드는 UploadGuard 가 하나로 제한하므로 한 번에 한 객체만 디스크를 쓴다.
    """

    def __init__(self, root, batch_id, existing_batch=False):
        self.root = Path(root)
        self.batch_id = batch_id
        self.existing_batch = existing_batch
        self.paths = []          # 이번 요청이 만들 영상 파일 경로
        self.directories = []    # 이번 요청이 새로 만든 폴더(정리할 때 역순으로 지운다)
        # 묶음 폴더 경로. 첫 create() 때 정해진다(아무 영상도 받지 않은 요청은 묶음 폴더를 만들지 않는다).
        self.batch_folder = None

    def create(self, job_id, name):
        """영상 하나의 저장 경로 uploads/<묶음 ID>/<작업 ID>/<name> 를 만들고 돌려준다.

        파일은 만들지 않는다(호출자가 열어서 쓴다). 폴더만 만든다.
        입력: job_id - 이 영상의 새 작업 ID(uuid4().hex), name - 원본 파일명(검사만 하고 그대로 쓴다)
        출력: pathlib.Path. 호출자는 'xb'(배타 생성) 모드로 열어 쓴다.
        부작용: 묶음 폴더(처음 한 번)와 영상 폴더를 만들고, cleanup 이 지울 수 있게 self.directories·self.paths 에 기록한다.
        실패: 이름이 안전하지 않음(400), 묶음 폴더나 영상 폴더가 이미 있음(409),
              ID 모양이 틀리거나 상위 폴더가 링크(safe_directory 의 409). uploads 폴더가 없으면 mkdir 의 OSError 가
              그대로 올라간다(업로드 라우트가 그 파일만 거절한다).
        """
        validate_upload_name(name)
        # 1) 묶음 폴더: 이 요청의 첫 영상에서만 만든다. parents=True 를 쓰지 않으므로 uploads 는 미리 있어야 한다.
        if self.batch_folder is None:
            folder = safe_directory(self.root, self.batch_id)
            try:
                folder.mkdir()
            except FileExistsError:
                # 새 묶음인데 폴더가 이미 있으면 ID 충돌이거나 남의 폴더다. 기존 묶음에 추가할 때만 허용한다.
                # 이미 있던 폴더는 self.directories 에 넣지 않는다(실패 정리 때 지우지 않는다).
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
        """거절된 영상의 받다 만 파일 하나를 지운다(없어도 오류가 아니다). 폴더는 cleanup 이 지운다.

        호출: 업로드 라우트(파일 하나를 거절한 직후), cleanup. OSError 는 그대로 올린다(호출자가 로그를 남긴다).
        주의: 테스트가 patch.object(UploadStorage, 'discard') 로 삭제 실패를 흉내 낸다.
        """
        path.unlink(missing_ok=True)

    def cleanup(self, keep_files=False):
        """이번 요청이 만든 파일(keep_files=False 일 때)과 빈 폴더를 지운다. 예외를 올리지 않는다.

        호출: upload_routes 업로드 라우트의 finally. 성공한 요청은 keep_files=True 로 빈 폴더만 정리한다.
        입력: keep_files - DB 등록(Store.register)이 커밋됐으면 True. 받은 영상 파일을 남긴다.
        주의: 재귀 삭제를 하지 않는다. 예상 밖 파일이나 다른 요청이 받은 업로드가 있는 폴더는
              비어 있지 않으므로 rmdir 이 실패하고 그대로 남는다.
              keep_files=True 여도 거절된 영상의 빈 폴더는 여기서 지워진다(받은 영상의 폴더는 파일이 있어 남는다).
        """
        # 1) 등록하지 못한 요청: 이번 요청이 만든 영상 파일을 모두 지운다. 하나가 실패해도 나머지를 계속 지운다.
        if not keep_files:
            for path in self.paths:
                try:
                    self.discard(path)
                except OSError as exc:
                    logging.error('Incomplete upload cleanup failed (%s)', describe(exc))
        # 2) 만든 순서의 역순(영상 폴더 → 묶음 폴더)으로 빈 폴더만 지운다.
        for folder in reversed(self.directories):
            try:
                folder.rmdir()
            except OSError as exc:
                # 이미 없음(ENOENT)·비어 있지 않음(ENOTEMPTY, 일부 플랫폼은 EEXIST)은 정상이라 로그를 남기지 않는다.
                if exc.errno not in (errno.ENOENT, errno.ENOTEMPTY, errno.EEXIST):
                    logging.error('Upload folder cleanup failed (%s)', describe(exc))
