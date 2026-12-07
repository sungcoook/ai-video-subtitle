"""
instance_lock.py - 한 데이터 폴더를 앱 프로세스 하나만 쓰도록 OS 파일 잠금을 건다.

전체 흐름에서의 위치:
  main.create_app 의 lifespan(서버 시작~종료)이 `with instance_lock(settings.data):` 로 감싼다.
  잠금은 Worker 스레드가 완전히 멈춘 뒤에야 풀린다(lifespan 의 finally 가 먼저 끝난다).

왜 필요한가:
  두 번째 프로세스가 같은 workspace.sqlite3 를 열면 Store.recover() 가 첫 프로세스의
  처리 중 작업을 '중단됨'으로 바꾸고, 두 Worker 가 같은 영상을 동시에 처리할 수 있다.

동작:
  1. data/instance.lock 파일을 연다(없으면 만든다).
  2. Windows 는 msvcrt.locking 으로 첫 1바이트를, 그 밖의 OS 는 fcntl.flock 으로 파일 전체를
     기다리지 않고(non-blocking) 잠근다. Windows 바이트 잠금은 그 바이트가 있어야 하므로
     빈 파일이면 '0' 한 바이트를 써 둔다.
  3. 이미 잠겨 있으면 화면에 보일 RuntimeError 를 던진다.
  4. with 블록이 끝나면 잠금을 풀고 파일을 닫는다. 프로세스가 죽으면 OS 가 잠금을 풀어 준다.

핵심 원칙:
  1. 잠금의 단위는 "데이터 폴더"다. 다른 데이터 폴더(다른 SUBTITLE_WORKSPACE_ROOT)를 쓰는 앱은 함께 뜰 수 있다.
  2. 잠금은 파일의 내용이나 존재가 아니라 OS 가 프로세스에 걸어 주는 잠금이다. instance.lock 파일이
     남아 있어도(앱이 꺼진 뒤에도 지우지 않는다) 다음 실행을 막지 않는다.
  3. 기다리지 않는다. 이미 잠겨 있으면 바로 실패해 서버 시작(lifespan)이 실패한다.

주의: 테스트(tests/test_whitebox_core_main.py)가 이 모듈의 os 와 sys.modules['fcntl'] 을 바꿔 끼워
      POSIX 갈래를 검사한다. msvcrt·fcntl 을 함수 안에서 import 하는 구조를 그 테스트가 쓴다.

의존: 표준 라이브러리(msvcrt 또는 fcntl). 이 모듈을 쓰는 곳은 main.py 하나다.
"""
import os   # 표준 라이브러리: os.name 으로 Windows('nt')와 그 밖의 OS 갈래를 나눈다(테스트가 이 이름을 바꿔 끼운다)
from contextlib import contextmanager   # 표준 라이브러리: 제너레이터 함수를 with 문용 컨텍스트 관리자로 만든다

# 데이터 폴더(Settings.data) 안의 잠금 파일 이름. 내용은 의미가 없다(Windows 바이트 잠금용 '0' 한 바이트).
LOCK_FILE_NAME = 'instance.lock'


@contextmanager
def instance_lock(folder):
    """folder/instance.lock 을 배타적으로 잠근 채 with 블록을 실행한다.

    호출: main 의 lifespan. `with instance_lock(settings.data):` 안에서 서비스를 만들고 서버를 돌린다.
    입력: folder - 데이터 폴더(Path, 이미 있어야 한다)
    출력: 값을 내지 않는 컨텍스트 관리자(yield 값 없음). 블록이 도는 동안 잠금을 쥐고 있다.
    실패: 다른 프로세스가 잠그고 있으면 RuntimeError('이 데이터 폴더를 사용하는 앱이 이미 실행 중입니다.')
          folder 가 없거나 파일을 열 수 없으면 open 의 OSError 가 그대로 올라간다(try 밖이다).
    부작용: folder/instance.lock 파일을 만든다(끝나도 지우지 않는다). Windows 에서 빈 파일이면 '0' 한 바이트를 쓴다.
    주의: 잠그는 과정의 OSError 는 모두 "이미 실행 중"으로 바꾼다. 잠금 충돌이 아닌 쓰기 실패도 같은 문구가 된다.
          with 블록 안에서 난 예외는 잠금을 푼 뒤 그대로 올라간다.
    """
    # 'a+b': 없으면 만들고, 있으면 내용을 지우지 않고 읽기·쓰기로 연다.
    lockfile = open(folder / LOCK_FILE_NAME, 'a+b')
    # 1) 잠그기. 기다리지 않는 방식이라 이미 잠겨 있으면 바로 OSError 가 난다.
    try:
        if os.name == 'nt':
            # Windows: 파일의 첫 1바이트를 잠근다. 잠글 바이트가 있어야 하므로 빈 파일이면 먼저 한 바이트를 쓴다.
            # 추가 모드라 쓰기는 파일 끝에 붙고, 잠금 위치는 seek(0) 으로 첫 바이트에 맞춘다.
            import msvcrt
            lockfile.seek(0)
            if not lockfile.read(1):
                lockfile.write(b'0')
                lockfile.flush()
            lockfile.seek(0)
            msvcrt.locking(lockfile.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            # 그 밖의 OS: 파일 전체에 배타 잠금(LOCK_EX)을 기다리지 않고(LOCK_NB) 건다.
            import fcntl
            fcntl.flock(lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lockfile.close()
        raise RuntimeError('이 데이터 폴더를 사용하는 앱이 이미 실행 중입니다.') from None
    # 2) 잠근 채로 호출자의 블록을 실행하고, 끝나면(예외 포함) 3) 잠금을 풀고 파일을 닫는다.
    try:
        yield
    finally:
        # 잠글 때와 같은 위치(첫 바이트)로 돌아가 푼다. msvcrt·fcntl 은 위에서 import 한 이름이다.
        if os.name == 'nt':
            lockfile.seek(0)
            msvcrt.locking(lockfile.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(lockfile, fcntl.LOCK_UN)
        lockfile.close()
