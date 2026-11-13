"""
code_version.py - 서버 코드(backend/app 의 .py)의 내용 지문. 떠 있는 서버가 디스크의 코드와 같은 버전인지 가린다.

전체 흐름에서의 위치:
  main.create_app 이 시작할 때 한 번 계산해 /api/config 의 code_version 으로 내고, 요청 때 다시 계산해
  restart_required(디스크 코드가 바뀜)를 낸다. 실행기(run_windows.py)는 이미 떠 있는 서버의 code_version 을
  디스크 값과 비교해, 다르면 처리 중이 아닐 때 그 서버를 끄고 새로 띄운다.

왜: 실행기는 떠 있는 서버를 다시 쓴다. 서버를 켠 채 git pull 하고 다시 실행하면 화면 파일(디스크에서 바로 읽음)은
    새것인데 서버는 예전 코드라, 실시간 미리보기 칸만 생기고 글이 오지 않아 커서만 깜빡였다(2026-11-13).

주의: 줄바꿈(CRLF·LF)은 같게 본다. 내용이 같으면 수정 시각이 달라도 같은 버전이다.
의존: 표준 라이브러리만(실행기 프로세스도 가볍게 import 한다)
"""
import hashlib
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent


def code_version():
    """backend/app 아래 .py 파일의 상대 경로·내용으로 만든 16자리 지문."""
    digest = hashlib.sha256()
    for path in sorted(PACKAGE.rglob('*.py')):
        digest.update(path.relative_to(PACKAGE).as_posix().encode('utf-8') + b'\0')
        digest.update(path.read_bytes().replace(b'\r\n', b'\n') + b'\0')
    return digest.hexdigest()[:16]
