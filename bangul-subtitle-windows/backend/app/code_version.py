"""
code_version.py - 서버 코드(backend/app 의 .py)의 내용 지문. 떠 있는 서버가 디스크의 코드와 같은 버전인지 가린다.

전체 흐름에서의 위치:
  main.create_app 이 불릴 때(main 모듈을 import 하는 순간의 기본 app 포함) 한 번 계산해 /api/config 의
  code_version 으로 내고, /api/config 요청 때마다 다시 계산해
  restart_required(디스크 코드가 바뀜)를 낸다. 실행기(run_windows.py)는 이미 떠 있는 서버의 code_version 을
  디스크 값과 비교해, 다르면 처리 중이 아닐 때 그 서버를 끄고 새로 띄운다.

왜: 실행기는 떠 있는 서버를 다시 쓴다.
막는 결함: 서버를 켠 채 git pull 하고 다시 실행하면 화면 파일(디스크에서 바로 읽음)은 새것인데 서버는 예전
    코드라, 실시간 미리보기 칸만 생기고 글이 오지 않아 커서만 깜빡였다(2026-11-13, ENGINEERING 3.1).

주의: 줄바꿈(CRLF·LF)은 같게 본다. 내용이 같으면 수정 시각이 달라도 같은 버전이다.
      지문에 들어가는 것은 backend/app 아래의 .py 뿐이다. 화면 파일(frontend/), 루트의 실행 스크립트,
      설치된 패키지, 모델 파일이 바뀌어도 지문은 그대로다.
의존: 표준 라이브러리만(실행기 프로세스도 가볍게 import 한다)
      쓰는 곳: main.py(시작 때와 /api/config 요청 때), run_windows.stale_app
"""
# 표준 라이브러리: hashlib(SHA-256 지문), pathlib(패키지 폴더 아래 .py 찾기·읽기)
import hashlib
from pathlib import Path

# 이 패키지 폴더(backend/app). 지문에 넣는 상대 경로의 기준이다.
PACKAGE = Path(__file__).resolve().parent


def code_version():
    """backend/app 아래 .py 파일의 상대 경로·내용으로 만든 16자리 지문.

    출력: SHA-256 16진 문자열의 앞 16자(예: '3fa9c0d2e17b4a55' 모양).
    방법: 하위 폴더까지 모든 .py 를 경로순으로 돌며 "상대 경로(/ 구분) + NUL + 내용(CRLF 를 LF 로) + NUL" 을
          차례로 해시에 넣는다. 경로를 넣으므로 파일 이름을 바꾸거나 파일을 더하고 빼도 지문이 바뀐다.
          NUL 은 경로와 내용의 경계가 달라도 같은 바이트열이 되는 일을 막는 구분자다.
    실패: 파일을 읽지 못하면 OSError 가 올라간다(/api/config 와 run_windows.stale_app 이 잡아 "안 바뀜"으로 본다).
          create_app 의 시작 계산(started_version)은 잡지 않으므로 그때 실패하면 앱 생성 자체가 실패한다.
    호출: main.create_app(started_version), main 의 GET /api/config(restart_required), run_windows.stale_app
    주의: 부를 때마다 모든 파일을 다시 읽는다(캐시 없음). 주석만 바꿔도 지문은 바뀐다.
    """
    digest = hashlib.sha256()
    for path in sorted(PACKAGE.rglob('*.py')):
        digest.update(path.relative_to(PACKAGE).as_posix().encode('utf-8') + b'\0')
        digest.update(path.read_bytes().replace(b'\r\n', b'\n') + b'\0')
    return digest.hexdigest()[:16]
