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

의존: 표준 라이브러리(msvcrt 또는 fcntl)
"""
import os
from contextlib import contextmanager

LOCK_FILE_NAME = 'instance.lock'


@contextmanager
def instance_lock(folder):
    """folder/instance.lock 을 배타적으로 잠근 채 with 블록을 실행한다.

    입력: folder - 데이터 폴더(Path, 이미 있어야 한다)
    실패: 다른 프로세스가 잠그고 있으면 RuntimeError('이 데이터 폴더를 사용하는 앱이 이미 실행 중입니다.')
    """
    lockfile = open(folder / LOCK_FILE_NAME, 'a+b')
    try:
        if os.name == 'nt':
            import msvcrt
            lockfile.seek(0)
            if not lockfile.read(1):
                lockfile.write(b'0')
                lockfile.flush()
            lockfile.seek(0)
            msvcrt.locking(lockfile.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lockfile.close()
        raise RuntimeError('이 데이터 폴더를 사용하는 앱이 이미 실행 중입니다.') from None
    try:
        yield
    finally:
        if os.name == 'nt':
            lockfile.seek(0)
            msvcrt.locking(lockfile.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(lockfile, fcntl.LOCK_UN)
        lockfile.close()
