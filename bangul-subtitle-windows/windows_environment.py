"""
windows_environment.py - 고정 버전 패키지를 확인·설치하고, 설치 출력을 CMD 창과 로그 파일에 함께 보여 준다.

전체 흐름에서의 위치:
  start_windows.bat 은 Python 후보마다 `windows_environment.py --check` 를 돌려 바로 쓸 수 있는 환경을 고른다.
  쓸 환경이 없으면 setup_windows.bat 이 .venv 를 만들고 `windows_environment.py`(인자 없음)로 설치한다.
  prepare_analysis.bat 은 `windows_environment.py --prepare-analysis` 로 prepare_analysis.py 를 실행한다.

동작:
  --check             requirements-windows.txt 와 설치된 버전을 비교한다. 버전이 맞아도 검사 표시가 없으면
                      검사(verify)를 한 번 돌린다. 종료 코드 0=바로 쓸 수 있음, 그 밖=쓸 수 없음.
  (인자 없음)         불일치가 있으면 pip install, 그다음 검사(pip check → 버전 재확인 → 핵심 라이브러리 import).
                      로그: .state/setup.log
  검사 표시           검사를 끝까지 통과하면 .state/environment-verified 에 이 Python·requirements 의 지문을 남긴다.
                      없으면 버전이 맞아도 다시 검사한다. 첫 설치가 import 검사에서 실패해도 다음 실행은
                      버전만 보고 '준비 완료'로 넘어가 첫 작업에서야 실패했기 때문이다.
  --prepare-analysis  요약·목차 모델 준비. 로그: .state/analysis-setup.log

원칙:
  - 이미 맞는 환경이면 pip 를 부르지 않는다(두 번째 실행부터 인터넷 없이 바로 시작).
  - 자식 프로세스의 종료 코드를 그대로 돌려준다. 실패를 성공으로 보고하지 않는다.
  - 셸 파이프라인 없이 출력을 읽어 CMD 와 로그 양쪽에 쓴다(파이프를 쓰면 종료 코드를 잃는다).

의존: 표준 라이브러리만(가상환경이 비어 있어도 실행되어야 한다)
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parent


PROGRESS_INTERVAL_SECONDS = 10   # 출력이 없을 때 '진행 중' 안내를 찍는 간격
VERIFIED_FILE = ROOT / '.state/environment-verified'   # 검사를 끝까지 통과한 환경의 지문(테스트가 바꿔 끼운다)
PIP_INSTALL = [sys.executable, '-u', '-m', 'pip', 'install', '--disable-pip-version-check', '--progress-bar', 'on']
CPU_TORCH_INDEX = 'https://download.pytorch.org/whl/cpu'   # CPU 빌드 torch 색인(prepare_gpu 의 되돌리기도 쓴다)
IMPORT_CHECK = ('import fastapi, uvicorn, faster_whisper, av, kiwipiepy, torch, transformers; '
                'print("필수 패키지 로딩 확인 완료")')


def environment_issues(requirements: Path | None = None) -> list[str]:
    """맞지 않는 항목 목록(한글 문구). 빈 목록이면 이 Python 으로 바로 실행할 수 있다.

    확인: Python 3.12 이상 64비트, requirements 의 `이름==버전` 이 설치 버전과 정확히 같은지.
    """
    issues = []
    if sys.version_info < (3, 12) or sys.maxsize <= 2**32:
        issues.append('Python 3.12 이상 64비트 환경이 필요합니다.')
    for line in (requirements or ROOT / 'requirements-windows.txt').read_text(encoding='utf-8-sig').splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        name, expected = line.split('==', 1)
        try:
            installed = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            installed = '미설치'
        # Linux CPU torch 는 로컬 표지(2.8.0+cpu)를 붙인다. pip 의 == 고정도 이를 무시한다.
        if installed.split('+', 1)[0] != expected:
            issues.append(f'{name}: {installed} → {expected}')
    return issues


def stream_command(command: list[str], log_path: Path, label: str) -> int:
    """command 를 실행하며 출력을 줄마다 CMD 와 log_path 에 쓰고, 자식의 종료 코드를 돌려준다.

    왜 스레드: pip 가 오래 조용할 때도 PROGRESS_INTERVAL_SECONDS 마다 '진행 중' 안내를 찍어
              사용자가 멈춘 것으로 오해해 창을 닫지 않게 한다.
    """
    log_path.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PYTHONUNBUFFERED='1', PYTHONIOENCODING='utf-8')
    started = time.monotonic()
    with log_path.open('a', encoding='utf-8') as log:
        def emit(line):
            print(line, end='', flush=True)
            log.write(line)
            log.flush()

        emit(f'\n[{time.strftime("%Y-%m-%d %H:%M:%S")}] {label}\n')
        with subprocess.Popen(command, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, encoding='utf-8',
                              errors='replace', bufsize=1) as process:
            output = queue.Queue()

            def read_output():
                try:
                    for line in process.stdout:
                        output.put(line)
                finally:
                    output.put(None)

            reader = threading.Thread(target=read_output, daemon=True)
            reader.start()
            while True:
                try:
                    line = output.get(timeout=PROGRESS_INTERVAL_SECONDS)
                except queue.Empty:
                    emit(f'[진행 중] {label} · 경과 {int(time.monotonic() - started)}초. 잠시 기다려주세요.\n')
                    continue
                if line is None:
                    break
                emit(line)
            reader.join()
            code = process.wait()
        emit(f'[{label}] 종료 코드: {code}\n')
        return code


def fingerprint() -> str:
    """이 Python 과 requirements 내용의 지문. 둘 중 하나가 바뀌면 검사를 다시 한다."""
    requirements = (ROOT / 'requirements-windows.txt').read_bytes()
    return hashlib.sha256(requirements + sys.executable.encode('utf-8') + sys.version.encode('utf-8')).hexdigest()


def verified() -> bool:
    """이 환경이 검사(verify)를 끝까지 통과한 적이 있는가."""
    try:
        return VERIFIED_FILE.read_text(encoding='utf-8') == fingerprint()
    except OSError:
        return False


def verify(log: Path) -> int:
    """pip check → 버전 재확인 → 핵심 라이브러리 import 검사. 모두 통과하면 검사 표시를 남기고 0."""
    code = stream_command([sys.executable, '-u', '-m', 'pip', 'check'], log, '패키지 호환성 검사')
    if code:
        return code
    issues = environment_issues()
    if issues:
        print('\n'.join(issues), flush=True)
        return 1
    # 컴파일된 라이브러리(torch·av 등)가 실제로 로드되는지까지 확인한다.
    code = stream_command([sys.executable, '-B', '-c', IMPORT_CHECK], log, '실행 환경 검사')
    if code:
        return code
    VERIFIED_FILE.parent.mkdir(parents=True, exist_ok=True)
    VERIFIED_FILE.write_text(fingerprint(), encoding='utf-8')
    return 0


def install() -> int:
    """필요할 때만 설치하고 단계마다 종료 코드를 확인한다. 0이면 실행 환경 준비 완료."""
    issues = environment_issues()
    if not issues and verified():
        print('필수 패키지 확인 완료. 설치된 환경을 바로 사용합니다.', flush=True)
        return 0
    log = ROOT / '.state/setup.log'
    # 설치가 중간에 실패하면 예전 표시로 '준비 완료'가 되지 않게 먼저 지운다.
    VERIFIED_FILE.unlink(missing_ok=True)
    if not issues:
        return verify(log)
    print('설치 또는 업데이트할 패키지:\n  ' + '\n  '.join(issues), flush=True)
    # PyPI 의 Linux torch 는 약 3GB CUDA 휠을 함께 받는다. CPU 색인은 2.8.0+cpu 를 준다.
    # 폐쇄망 설치(PIP_NO_INDEX·PIP_FIND_LINKS)에서는 이 색인이 쓰이지 않는다.
    cpu_index = [] if os.name == 'nt' else ['--extra-index-url', CPU_TORCH_INDEX]
    code = stream_command([*PIP_INSTALL, *cpu_index, '-r', str(ROOT / 'requirements-windows.txt')], log, '패키지 설치')
    if code:
        return code
    return verify(log)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--prepare-analysis', action='store_true')
    args = parser.parse_args()
    try:
        if args.check:
            issues = environment_issues()
            if issues:
                print('\n'.join(issues))
                return 1
            # 버전은 맞지만 검사를 끝까지 통과한 적 없는 환경(첫 설치가 import 검사에서 실패 등)은 여기서 검사한다.
            return 0 if verified() else verify(ROOT / '.state/setup.log')
        if args.prepare_analysis:
            return stream_command([sys.executable, '-u', '-B', str(ROOT / 'prepare_analysis.py')],
                                  ROOT / '.state/analysis-setup.log', '요약·목차 모델 준비')
        return install()
    except (OSError, ValueError) as exc:
        print(f'환경 준비 실패: {exc}', flush=True)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
