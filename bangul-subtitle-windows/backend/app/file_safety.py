"""
file_safety.py - 앱이 소유한 파일·폴더만 안전하게 읽고 쓰기 위한 공용 함수.

왜 필요한가:
  업로드 영상, 체크포인트, 출력 파일은 모두 workspace 아래에 앱이 만든다. 누군가 그 자리에
  심볼릭 링크·정션(Windows 폴더 링크)·하드 링크를 끼워 넣으면, 앱이 다른 위치의 파일을
  읽거나 지울 수 있다. 그래서 경로를 쓰기 전에 "링크가 아닌 일반 파일/폴더인지" 확인한다.
  사용자가 입력한 경로는 받지 않는다. 여기의 경로는 모두 DB에 기록된 앱 소유 경로다.

전체 흐름에서의 위치:
  음성 인식(checkpoints·media_probe)·파형·구간 다시 인식·MP4 렌더·원본 영상 재생(video_routes 의 source)이
  원본 영상을 열기 전에 regular_media_file() 을 거치고,
  체크포인트·파형 저장·업로드·작업 초기화가 폴더를 만들거나 지우기 전에 safe_directory()·is_link() 를 거친다.
  거절은 DomainError 로 올라가 화면에 그 문구와 상태 코드(404·409·503)로 보인다.

담는 것:
  is_link()            심볼릭 링크 또는 정션인지
  regular_media_file() 원본 영상 경로가 링크 없는 일반 파일인지 확인
  safe_directory()     작업 ID 로 만든 하위 폴더 경로가 안전한지 확인
  sha256_file()        큰 파일의 SHA256
  WINDOWS_RESERVED_NAME Windows 예약 장치 이름 정규식
  atomic_write_bytes() 임시 파일에 쓰고 fsync 후 바꿔치기(중간에 꺼져도 반쯤 쓴 파일이 남지 않음)
  MIB·SAFE_IDENTIFIER·UUID_HEX_NAME·ATOMIC_TEMP_NAME  다른 모듈도 함께 쓰는 상수·이름 규칙

한계:
  검사와 실제 사용 사이에는 틈이 있다(검사한 뒤 누군가 경로를 바꾸면 막지 못한다). 이 함수들은 실수로
  생긴 링크와 앱이 꺼져 있는 동안 끼워 넣은 링크를 걸러 내는 방어선이다.

의존: errors.DomainError
      쓰는 곳: checkpoints, waveforms, store, reset_jobs, upload_storage, media_probe, clip_retry, video_routes,
               worker, download_names, batch_download, term_dictionary, upload_transfer
"""
# 표준 라이브러리: hashlib(SHA256), os(fsync), re(이름 규칙 정규식), stat(일반 파일 판별 S_ISREG),
# uuid(임시 파일 이름), pathlib(링크·정션 검사와 경로 다루기)
import hashlib
import os
import re
import stat
import uuid
from pathlib import Path

# 내부 모듈: 화면에 문구·HTTP 상태 코드로 보일 예상된 실패
from .errors import DomainError

# 1 MiB 의 바이트 수. sha256_file 의 읽기 단위이고, upload_transfer·batch_download·term_dictionary 도 가져다 쓴다.
MIB = 1024 * 1024
# 아래 세 정규식은 모두 fullmatch 로 쓴다(이름 전체가 일치해야 한다. 경로 구분자·점·공백이 섞이면 불일치).
#   SAFE_IDENTIFIER   일치: 'a1b2', 'job_01-x'            불일치: '', '../x', 'a.b', 129자 이상
#   UUID_HEX_NAME     일치: 소문자 16진 32자(uuid4().hex)   불일치: 대문자, 하이픈이 든 UUID, 31자
#   ATOMIC_TEMP_NAME  일치: '<소문자 16진 32자>.tmp'        불일치: 'audio.npy', 'x.tmp'
SAFE_IDENTIFIER = re.compile(r'[A-Za-z0-9_-]{1,128}')   # 작업 폴더 이름으로 쓸 수 있는 ID
UUID_HEX_NAME = re.compile(r'[a-f0-9]{32}')             # uuid4().hex 로 만든 ID·폴더 이름
ATOMIC_TEMP_NAME = re.compile(r'[a-f0-9]{32}\.tmp')     # atomic_write_bytes 가 남길 수 있는 임시 파일 이름
# Windows 예약 장치 이름(CON, NUL, COM1 …). 확장자가 붙어도(NUL.txt) 같은 장치를 가리킨다.
# 다운로드 이름 보정(download_names)이 쓴다. 업로드 거부는 upload_storage 가 더 넓은 규칙을 쓴다.
#   match 로 쓴다(이름의 앞부분). 대소문자 무시.
#   일치: 'CON', 'nul.txt', 'COM1.mp4', 'LPT9'   불일치: 'CONSOLE', 'COM0', 'COM10', 'my CON'
WINDOWS_RESERVED_NAME = re.compile(r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)', re.I)


def is_link(path):
    """심볼릭 링크이거나 Windows 정션이면 True.

    입력: path - str 또는 Path. 없는 경로는 False 다.
    왜 둘 다 보는가: Windows 정션(폴더 링크)은 is_symlink() 로는 잡히지 않는다.
    주의: 하드 링크는 여기서 가리지 못한다(regular_media_file 이 st_nlink 로 본다).
          경로의 마지막 부분만 본다. 중간 폴더가 링크인지는 호출자가 부모를 따라 올라가며 확인한다.
    """
    path = Path(path)
    return path.is_symlink() or path.is_junction()


def regular_media_file(path):
    """DB에 기록된 원본 영상 경로를 검사해 절대 경로로 돌려준다.

    거부하는 경우: 경로 중간 어디든 링크가 있음(409), 일반 파일이 아니거나 하드 링크가 여러 개(409),
                   파일 없음(404), 권한 문제(503)
    호출: checkpoints.identity, media_probe, waveforms, clip_retry, worker(렌더), video_routes(원본 영상 재생)
    입력: path - jobs.path 에 기록된 영상 경로(str·Path)
    출력: 절대 경로 Path. resolve() 가 아니라 absolute() 다(링크를 풀어 다른 위치로 바꾸지 않는다).
    실패: DomainError. 문구는 화면에 그대로 보인다.
    주의: 드라이브 루트까지 모든 상위 폴더를 본다. 작업 폴더 자체를 정션 아래에 두면 모든 영상이 409 가 된다.
          하드 링크(st_nlink != 1)를 막는 것은 같은 내용을 가리키는 다른 이름으로 앱 밖 파일을 건드리지 않기 위해서다.
    """
    path = Path(path).absolute()
    try:
        # 1) 파일 자신과 모든 상위 폴더 중 링크·정션이 하나라도 있으면 거절.
        for part in (path, *path.parents):
            if is_link(part):
                raise DomainError('연결된 영상 경로는 사용할 수 없습니다.', 409)
        # 2) 일반 파일(폴더·장치·파이프가 아님)이고 이름이 하나뿐(하드 링크 없음)이어야 한다.
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise DomainError('공유 링크 또는 일반 파일이 아닌 영상은 사용할 수 없습니다.', 409)
    # 3) OS 오류를 화면용 오류로 바꾼다. FileNotFoundError 가 OSError 의 하위 클래스라 먼저 잡는다.
    #    위의 DomainError 는 OSError 가 아니므로 여기서 바뀌지 않고 그대로 올라간다.
    except FileNotFoundError:
        raise DomainError('원본 영상 파일이 없습니다.', 404) from None
    except OSError:
        raise DomainError('영상 파일의 접근 권한을 확인해주세요.', 503) from None
    return path


def safe_directory(root, identifier):
    """root/identifier 폴더 경로를 돌려준다(만들지는 않는다).

    identifier 는 영문·숫자·_- 로만 된 1~128자여야 하고, root 와 그 하위 폴더 모두 링크가 아니어야 한다.
    체크포인트(data/checkpoints/<작업 ID>), 업로드(uploads/<묶음 ID>), 초기화 격리 폴더에 쓴다.
    호출: checkpoints, waveforms, upload_storage, reset_jobs
    입력: root - 앱이 소유한 상위 폴더(Path), identifier - DB 에서 온 ID 문자열
    출력: root / identifier (Path). 폴더가 아직 없어도 돌려준다. 만들기·지우기는 호출자가 한다.
    실패: DomainError 409 (식별자 모양이 틀림, 또는 링크가 낀 경로)
    왜 식별자를 다시 검사하는가: ID 는 앱이 만든 값이지만, '../' 나 절대 경로가 들어오면 root 밖을 가리킨다.
        DB 가 손상되거나 바뀌어도 폴더 밖으로 나가지 않게 여기서 한 번 더 막는다.
    """
    # 1) 이름 규칙: 영문·숫자·_- 만. 구분자·점이 없으므로 root 바로 아래 한 단계만 가리킨다.
    if not SAFE_IDENTIFIER.fullmatch(identifier):
        raise DomainError('작업 파일 식별자가 유효하지 않습니다.', 409)
    folder = root / identifier
    # 2) 링크를 모두 푼 경로(resolve)와 그대로의 절대 경로(absolute)가 다르면 중간 어딘가에 링크가 있다.
    #    root 에 '..' 이 들어 있어도 두 값이 달라져 거절된다.
    # 3) 마지막으로 root 와 folder 자신이 링크·정션인지 직접 본다.
    if root.resolve() != root.absolute() or folder.resolve() != folder.absolute():
        raise DomainError('작업 폴더의 링크 경로는 사용할 수 없습니다.', 409)
    for part in (root, folder):
        if is_link(part):
            raise DomainError('작업 폴더의 링크 경로는 사용할 수 없습니다.', 409)
    return folder


def sha256_file(path):
    """파일의 SHA256 16진 문자열. 원본 영상처럼 큰 파일도 1MiB 씩 나눠 읽어 메모리를 적게 쓴다.

    호출: checkpoints (원본 영상의 source_sha256, audio.npy 의 audio_sha256)
    입력: path - str 또는 Path.  출력: 소문자 16진 64자.
    실패: 파일을 열거나 읽지 못하면 OSError 가 그대로 올라간다.
    주의: 파일 전체를 읽으므로 큰 영상은 시간이 걸린다. 링크 검사는 하지 않는다(호출자가 먼저 한다).
          테스트가 backend.app.checkpoints.sha256_file 을 patch 한다(checkpoints 의 import 주석).
    """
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
    호출: checkpoints.prepare(audio.npy), waveforms(저장한 파형 .npy), store(모델 이력 JSON)
    출력: 없음. 부작용: target 생성 또는 교체. target 의 상위 폴더는 미리 있어야 한다(만들지 않는다).
    왜: 그냥 쓰다가 전원이 꺼지거나 프로세스가 죽으면 반쯤 쓴 파일이 남고, 다음 실행이 그것을 온전한 파일로 읽는다.
        같은 폴더에 임시 파일을 두는 것은 바꿔치기(replace)가 같은 볼륨 안에서만 한 번에 끝나기 때문이다.
    주의: 프로세스가 중간에 죽으면 <32자 16진>.tmp 가 남을 수 있다(ATOMIC_TEMP_NAME).
          체크포인트 정리(cleanup_completed)가 이 이름의 파일을 함께 지운다.
          상위 폴더 자체는 fsync 하지 않는다.
    """
    target = Path(target)
    # 임시 이름은 uuid4 라 겹치지 않는다. 'xb'(배타 생성)로 열어, 만에 하나 같은 이름이 있으면 덮어쓰지 않고 실패한다.
    partial = target.parent / (uuid.uuid4().hex + '.tmp')
    try:
        with partial.open('xb') as file:
            write(file)
            # 파이썬 버퍼 → OS(flush), OS 캐시 → 디스크(fsync). 둘 다 끝나야 내용이 디스크에 확정된다.
            file.flush()
            os.fsync(file.fileno())
        # 파일을 닫은 뒤 이름을 바꾼다. 이 시점부터 읽는 쪽은 새 내용 전체를 본다.
        partial.replace(target)
    finally:
        # 성공하면 임시 파일은 이미 target 이 되어 없다(missing_ok). 실패하면 남은 임시 파일을 지운다.
        partial.unlink(missing_ok=True)
