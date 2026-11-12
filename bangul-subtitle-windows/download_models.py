"""
download_models.py - 음성 인식(Whisper) 체크포인트 3개를 고정 revision에서 내려받아 검증한다.

전체 흐름에서의 위치:
  방울자막 실행.bat → start_windows.bat 이 앱 실행 전에 이 스크립트를 부른다.
    1. `download_models.py --check` 로 Small·Medium·Large(turbo) 필수 파일이 있는지만 빠르게 본다.
    2. 하나라도 없으면 `download_models.py` 로 Hugging Face에서 받는다(전체 약 3.6GB).
  받은 모델은 models/<small|medium|turbo>/ 에 저장되고, 앱(config.Settings.model_path)이 그 폴더를 찾는다.

원칙:
  - 저장소·revision(커밋 해시)·파일별 크기·SHA256 은 Git 에 든 models/MODEL_MANIFEST.json 이 기준이다.
    모든 파일(이미 있는 것도)을 그 값과 맞춘다. 예전에는 서버가 알려 준 해시로만, 작은 파일은 크기로만 확인해
    프록시가 같은 크기의 다른 파일을 줘도 받아들였다.
  - *.part 로 받고 크기·SHA256 이 맞을 때만 정식 이름으로 바꾼다. 중간에 끊겨도 깨진 모델이 남지 않는다.
  - 큰 파일은 받은 구간을 *.part.ranges 에 적어 두고, 끊기면 남은 구간만 이어 받는다. 예전에는 몇 초만 끊겨도
    처음부터 다시 받아, 느린 네트워크에서는 1.6GB 파일이 끝나지 않을 수 있었다.
  - 앱 실행 중에는 모델을 내려받지 않는다. 이 스크립트는 설치 단계에서만 쓴다.

의존: 표준 라이브러리와 backend.app.config(표준 라이브러리만 쓰는 모듈)만 사용한다(가상환경이 준비되기 전에도 실행될 수 있도록).
       prepare_analysis.py 가 이 파일의 fetch_verified()·sha256() 을 가져다 쓴다.
       테스트가 HUB·RANGE_*·RETRY_SECONDS·ROOT·MANIFEST 를 바꿔 로컬 서버로 받는다.
"""
import hashlib
import json
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from backend.app.config import REQUIRED_MODEL_FILES, VOCABULARY_FILES

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / 'models' / 'MODEL_MANIFEST.json'   # 모델 폴더별 저장소·revision·파일 크기·SHA256
HUB = 'https://huggingface.co'

MIB = 1024 * 1024
HASH_BLOCK_BYTES = 8 * MIB            # 해시 계산 때 한 번에 읽는 크기
RANGE_DOWNLOAD_MIN_BYTES = 32 * MIB   # 이보다 큰 파일만 구간을 나눠 받는다
RANGE_BLOCK_BYTES = 8 * MIB           # 구간 하나의 크기
RANGE_WORKERS = 4                     # 동시에 받는 구간 수
ATTEMPTS = 5                          # 구간·파일마다 시도 횟수(첫 시도 포함)
RETRY_SECONDS = 2                     # n 번째 재시도 전에 n × 이 값만큼 기다린다(2·4·6·8초)
TIMEOUT_SECONDS = 60


# ---------------------------------------------------------------------------
# 파일 검증과 전송
# ---------------------------------------------------------------------------

def sha256(path):
    """파일의 SHA256 16진 문자열. 큰 모델 파일도 메모리에 다 올리지 않도록 나눠 읽는다."""
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        while data := stream.read(HASH_BLOCK_BYTES):
            digest.update(data)
    return digest.hexdigest()


def transfer(url, partial, size):
    """url의 내용을 partial 파일에 정확히 size 바이트로 받아 쓴다. 큰 파일은 이미 받은 구간을 건너뛴다.

    입력: url - 내려받을 주소, partial - 임시 파일 경로(*.part), size - 기대 바이트 수
    출력: 없음. 성공하면 partial 파일이 완성되어 있다. 검증·이름 변경은 호출자가 한다.
    왜 구간 다운로드인가:
      수 GB 파일을 한 번에 받으면 일부 프록시가 응답 전체를 버퍼링해 멈춘다.
      그래서 큰 파일은 8MB씩 Range 요청으로 나눠 4개를 동시에 받는다.
    이어 받기: 다 쓴 구간의 시작 위치를 partial 옆 *.ranges 에 한 줄씩 적는다. 다음 호출은 그 구간을 건너뛴다.
      적힌 구간이 실제로는 깨졌더라도(정전 등) 호출자의 SHA256 확인이 잡아 처음부터 다시 받게 한다.
    """
    if size < RANGE_DOWNLOAD_MIN_BYTES:
        with urllib.request.urlopen(url, timeout=TIMEOUT_SECONDS) as response, partial.open('wb') as output:
            while block := response.read(MIB):
                output.write(block)
        return

    # Hugging Face는 실제 파일 위치로 리디렉션하므로, 구간 요청은 최종 주소로 보낸다(시도마다 새로 받는다).
    with urllib.request.urlopen(urllib.request.Request(url, method='HEAD'), timeout=TIMEOUT_SECONDS) as response:
        resolved = response.url
    record = ranges_file(partial)
    done = None
    if partial.is_file() and partial.stat().st_size == size and record.is_file():
        try:
            done = {int(line) for line in record.read_text(encoding='ascii').split()}
        except ValueError:
            done = None   # 기록이 깨졌다(정전 등). 매번 같은 줄에서 실패하지 않도록 처음부터 다시 받는다
    if done is None:
        done = set()
        with partial.open('wb') as output:
            output.truncate(size)  # 각 구간을 제자리에 쓸 수 있도록 파일 크기를 먼저 확보한다
        record.write_text('', encoding='ascii')
    ranges = [(start, min(start + RANGE_BLOCK_BYTES, size) - 1)
              for start in range(0, size, RANGE_BLOCK_BYTES) if start not in done]
    record_lock = threading.Lock()

    def fetch_range(bounds):
        start, end = bounds
        for attempt in range(ATTEMPTS):
            try:
                request = urllib.request.Request(resolved, headers={'Range': f'bytes={start}-{end}'})
                with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                    content_range = response.headers.get('Content-Range', '')
                    if response.status != 206 or not content_range.startswith(f'bytes {start}-{end}/'):
                        raise RuntimeError('Download server did not honor the requested byte range.')
                    # 한 바이트 더 요청해 서버가 구간보다 많이 보내는지도 확인한다.
                    data = response.read(end - start + 2)
                if len(data) != end - start + 1:
                    raise RuntimeError('Incomplete download range.')
                with partial.open('r+b') as output:
                    output.seek(start)
                    output.write(data)
                with record_lock, record.open('a', encoding='ascii') as written:
                    written.write(f'{start}\n')
                return len(data)
            except Exception:
                if attempt == ATTEMPTS - 1:
                    raise
                time.sleep(RETRY_SECONDS * (attempt + 1))

    completed = len(done) * RANGE_BLOCK_BYTES
    if done:
        print(f'  이어 받기: {min(completed, size) / 1e6:.0f} / {size / 1e6:.0f} MB 는 이미 받았습니다', flush=True)
    with ThreadPoolExecutor(max_workers=RANGE_WORKERS) as pool:
        for index, count in enumerate(pool.map(fetch_range, ranges), 1):
            completed += count
            if index % 16 == 0 or completed >= size:
                print(f'  {min(completed, size) / 1e6:.0f} / {size / 1e6:.0f} MB', flush=True)


def ranges_file(partial):
    """partial 의 받은 구간 기록 파일(*.part.ranges)."""
    return partial.with_name(partial.name + '.ranges')


def fetch_verified(url, target, size, expected):
    """url 을 target.part 로 받아 크기·SHA256 이 expected 와 맞을 때만 target 으로 바꾼다. ATTEMPTS 번 시도한다.

    끊기면 다음 시도가 받은 구간부터 이어 간다. 다 받았는데 해시가 다르면 그 파일을 버리고 처음부터 받는다.
    실패: partial 이 링크이거나, 모든 시도가 실패하면 마지막 예외를 그대로 올린다.
    """
    partial = target.with_name(target.name + '.part')
    if partial.is_symlink():
        raise RuntimeError('Partial download must not be a link.')
    for attempt in range(ATTEMPTS):
        try:
            transfer(url, partial, size)
            if partial.stat().st_size != size or sha256(partial) != expected:
                partial.unlink()
                ranges_file(partial).unlink(missing_ok=True)
                raise RuntimeError('Downloaded file failed size/SHA256 verification.')
            partial.replace(target)
            ranges_file(partial).unlink(missing_ok=True)
            return
        except Exception:
            if attempt == ATTEMPTS - 1:
                raise
            time.sleep(RETRY_SECONDS * (attempt + 1))


# ---------------------------------------------------------------------------
# 확인과 다운로드
# ---------------------------------------------------------------------------

def models():
    """MODEL_MANIFEST.json 의 모델 목록 {폴더 이름: {repo_id, revision, files: {파일 이름: {bytes, sha256}}}}."""
    return json.loads(MANIFEST.read_text(encoding='utf-8'))['models']


def missing(only='all'):
    """필수 파일이 없는 모델 폴더 이름 목록. 해시는 계산하지 않아 빠르다(start_windows.bat --check 용).

    필수 파일은 config.Settings.model_path 가 모델을 "준비됨"으로 보는 조건과 같다.
    """
    absent = []
    for directory in models():
        if only not in ('all', directory):
            continue
        folder = ROOT / 'models' / directory
        has_required = all((folder / name).is_file() and (folder / name).stat().st_size
                           for name in REQUIRED_MODEL_FILES)
        has_vocabulary = any((folder / name).is_file() for name in VOCABULARY_FILES)
        if not (has_required and has_vocabulary):
            absent.append(directory)
    return absent


def download(only='all'):
    """매니페스트의 모델을 받아 models/<폴더>/ 에 두고 source.json(파일별 크기·SHA256)을 남긴다.

    이미 매니페스트와 크기·해시가 같은 파일은 다시 받지 않는다. 그래서 중간에 실패해도 다시 실행하면 이어진다.
    """
    for directory, model in models().items():
        if only not in ('all', directory):
            continue
        folder = ROOT / 'models' / directory
        folder.mkdir(parents=True, exist_ok=True)
        if folder.resolve() != folder.absolute():
            raise RuntimeError('Model destination must not be a link.')
        repo, revision = model['repo_id'], model['revision']
        for name, expected in model['files'].items():
            target = folder / name
            if target.is_symlink():
                raise RuntimeError('Model file must not be a link.')
            if (target.is_file() and target.stat().st_size == expected['bytes']
                    and sha256(target) == expected['sha256']):
                continue
            print(f'Downloading {repo}/{name} ({expected["bytes"] / 1e6:.1f} MB)', flush=True)
            fetch_verified(f'{HUB}/{repo}/resolve/{revision}/{name}?download=true', target,
                           expected['bytes'], expected['sha256'])
        # 받은 결과를 기록한다(앱의 모델 이력 표시에 revision 을 쓴다).
        (folder / 'source.json').write_text(json.dumps(
            {'repo_id': repo, 'revision': revision, 'files': model['files']}, indent=2), encoding='utf-8')
        print(f'Verified {repo} @ {revision}', flush=True)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--only', choices=('all', *models()), default='all')
    parser.add_argument('--check', action='store_true', help='exit 1 when a checkpoint is missing')
    args = parser.parse_args()
    if args.check:
        absent = missing(args.only)
        if absent:
            print('Missing speech models: ' + ', '.join(absent), flush=True)
        raise SystemExit(1 if absent else 0)
    download(args.only)
