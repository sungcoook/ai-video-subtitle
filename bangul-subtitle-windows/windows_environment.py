"""Check pinned packages and show installation output in both CMD and a log."""
from __future__ import annotations

import argparse
import importlib.metadata
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parent


def environment_issues(requirements: Path | None = None) -> list[str]:
    issues = []
    if sys.version_info < (3, 10) or sys.maxsize <= 2**32:
        issues.append('Python 3.10 이상 64비트 환경이 필요합니다.')
    for line in (requirements or ROOT / 'requirements-windows.txt').read_text(encoding='utf-8-sig').splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        name, expected = line.split('==', 1)
        try:
            installed = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            installed = '미설치'
        # Linux CPU torch reports a local label (2.8.0+cpu); == pins ignore it too.
        if installed.split('+', 1)[0] != expected:
            issues.append(f'{name}: {installed} → {expected}')
    return issues


def stream_command(command: list[str], log_path: Path, label: str) -> int:
    """Keep the child's exit code and stream output without a shell pipeline."""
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
                    line = output.get(timeout=10)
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


def install() -> int:
    issues = environment_issues()
    if not issues:
        print('필수 패키지 확인 완료. 설치된 환경을 바로 사용합니다.', flush=True)
        return 0
    print('설치 또는 업데이트할 패키지:\n  ' + '\n  '.join(issues), flush=True)
    log = ROOT / '.state/setup.log'
    # PyPI's Linux torch pulls ~3GB of CUDA wheels; the CPU index serves 2.8.0+cpu.
    # Offline installs set PIP_NO_INDEX/PIP_FIND_LINKS, which makes this a no-op.
    cpu_index = [] if os.name == 'nt' else ['--extra-index-url', 'https://download.pytorch.org/whl/cpu']
    code = stream_command([sys.executable, '-u', '-m', 'pip', 'install',
                           '--disable-pip-version-check', '--progress-bar', 'on', *cpu_index,
                           '-r', str(ROOT / 'requirements-windows.txt')], log, '패키지 설치')
    if code:
        return code
    code = stream_command([sys.executable, '-u', '-m', 'pip', 'check'], log, '패키지 호환성 검사')
    if code:
        return code
    issues = environment_issues()
    if issues:
        print('\n'.join(issues), flush=True)
        return 1
    # Validate compiled libraries before declaring a fresh environment ready.
    return stream_command([sys.executable, '-B', '-c',
                           'import fastapi, uvicorn, faster_whisper, av, kiwipiepy, torch, transformers; '
                           'print("필수 패키지 로딩 확인 완료")'], log, '실행 환경 검사')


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
            return int(bool(issues))
        if args.prepare_analysis:
            return stream_command([sys.executable, '-u', '-B', str(ROOT / 'prepare_analysis.py')],
                                  ROOT / '.state/analysis-setup.log', '요약·목차 모델 준비')
        return install()
    except (OSError, ValueError) as exc:
        print(f'환경 준비 실패: {exc}', flush=True)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
