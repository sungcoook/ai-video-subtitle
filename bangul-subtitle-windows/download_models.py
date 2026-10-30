"""
download_models.py - 음성 인식(Whisper) 체크포인트 3개를 고정 revision에서 내려받아 검증한다.

전체 흐름에서의 위치:
  방울자막 실행.bat → start_windows.bat 이 앱 실행 전에 이 스크립트를 부른다.
    1. `download_models.py --check` 로 Small·Medium·Large(turbo) 필수 파일이 있는지만 빠르게 본다.
    2. 하나라도 없으면 `download_models.py` 로 Hugging Face에서 받는다(전체 약 3.6GB).
  받은 모델은 models/<small|medium|turbo>/ 에 저장되고, 앱(config.Settings.model_path)이 그 폴더를 찾는다.

원칙:
  - 저장소와 revision(커밋 해시)을 고정한다. 같은 버전을 받아야 인식 결과와 체크포인트가 재현된다.
  - 파일마다 크기와 SHA256을 확인한 뒤에만 정식 이름으로 바꾼다. 중간에 끊겨도 깨진 모델이 남지 않는다.
  - 앱 실행 중에는 모델을 내려받지 않는다. 이 스크립트는 설치 단계에서만 쓴다.

의존: 표준 라이브러리만 사용한다(가상환경이 준비되기 전에도 실행될 수 있도록).
       prepare_analysis.py 가 이 파일의 transfer()·sha256() 을 가져다 쓴다.
"""
import hashlib
import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# 모델 폴더 이름 → (Hugging Face 저장소, 고정 revision)
SOURCES = {
    'small':  ('Systran/faster-whisper-small',                   '536b0662742c02347bc0e980a01041f333bce120'),
    'medium': ('Systran/faster-whisper-medium',                  '08e178d48790749d25932bbc082711ddcfdfbc4f'),
    'turbo':  ('mobiuslabsgmbh/faster-whisper-large-v3-turbo',   '0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf'),
}

MIB = 1024 * 1024
HASH_BLOCK_BYTES = 8 * MIB            # 해시 계산 때 한 번에 읽는 크기
RANGE_DOWNLOAD_MIN_BYTES = 32 * MIB   # 이보다 큰 파일만 구간을 나눠 받는다
RANGE_BLOCK_BYTES = 8 * MIB           # 구간 하나의 크기
RANGE_WORKERS = 4                     # 동시에 받는 구간 수
ATTEMPTS = 3                          # 네트워크 오류 시 재시도 횟수(첫 시도 포함)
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
    """url의 내용을 partial 파일에 정확히 size 바이트로 받아 쓴다.

    입력: url - 내려받을 주소, partial - 임시 파일 경로(*.part), size - 기대 바이트 수
    출력: 없음. 성공하면 partial 파일이 완성되어 있다. 검증·이름 변경은 호출자가 한다.
    왜 구간 다운로드인가:
      수 GB 파일을 한 번에 받으면 일부 프록시가 응답 전체를 버퍼링해 멈춘다.
      그래서 큰 파일은 8MB씩 Range 요청으로 나눠 4개를 동시에 받는다.
    """
    if size < RANGE_DOWNLOAD_MIN_BYTES:
        with urllib.request.urlopen(url, timeout=TIMEOUT_SECONDS) as response, partial.open('wb') as output:
            while block := response.read(MIB):
                output.write(block)
        return

    # Hugging Face는 실제 파일 위치로 리디렉션하므로, 구간 요청은 최종 주소로 보낸다.
    with urllib.request.urlopen(urllib.request.Request(url, method='HEAD'), timeout=TIMEOUT_SECONDS) as response:
        resolved = response.url
    with partial.open('wb') as output:
        output.truncate(size)  # 각 구간을 제자리에 쓸 수 있도록 파일 크기를 먼저 확보한다
    ranges = [(start, min(start + RANGE_BLOCK_BYTES, size) - 1) for start in range(0, size, RANGE_BLOCK_BYTES)]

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
                return len(data)
            except Exception:
                if attempt == ATTEMPTS - 1:
                    raise
                time.sleep(1)

    completed = 0
    with ThreadPoolExecutor(max_workers=RANGE_WORKERS) as pool:
        for index, count in enumerate(pool.map(fetch_range, ranges), 1):
            completed += count
            if index % 16 == 0 or completed == size:
                print(f'  {completed / 1e6:.0f} / {size / 1e6:.0f} MB', flush=True)


# ---------------------------------------------------------------------------
# 확인과 다운로드
# ---------------------------------------------------------------------------

def missing(only='all'):
    """필수 파일이 없는 모델 폴더 이름 목록. 해시는 계산하지 않아 빠르다(start_windows.bat --check 용).

    필수 파일은 config.Settings.model_path 가 모델을 "준비됨"으로 보는 조건과 같다.
    """
    absent = []
    for directory in SOURCES:
        if only not in ('all', directory):
            continue
        folder = ROOT / 'models' / directory
        required = ('model.bin', 'config.json', 'tokenizer.json')
        has_required = all((folder / name).is_file() and (folder / name).stat().st_size for name in required)
        has_vocabulary = any((folder / name).is_file() for name in ('vocabulary.json', 'vocabulary.txt'))
        if not (has_required and has_vocabulary):
            absent.append(directory)
    return absent


def download(only='all'):
    """SOURCES의 모델을 받아 models/<폴더>/ 에 두고 source.json(파일별 크기·SHA256)을 남긴다.

    이미 같은 크기·해시의 파일이 있으면 다시 받지 않는다. 그래서 중간에 실패해도 다시 실행하면 이어진다.
    """
    for directory, (repo, revision) in SOURCES.items():
        if only not in ('all', directory):
            continue
        folder = ROOT / 'models' / directory
        folder.mkdir(parents=True, exist_ok=True)
        if folder.resolve() != folder.absolute():
            raise RuntimeError('Model destination must not be a link.')

        # ── 1. 고정 revision의 파일 목록(크기·LFS 해시)을 받는다 ──
        request = f'https://huggingface.co/api/models/{repo}/tree/{revision}'
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            entries = json.load(response)

        # ── 2. 필요한 파일만 받아 검증한다 ──
        files = {}
        for entry in entries:
            name = entry['path']
            wanted = name.endswith(('.json', '.jinja', '.safetensors', '.txt')) or name == 'model.bin'
            if '/' in name or not wanted:
                continue
            target = folder / name
            expected = entry.get('lfs', {}).get('oid')  # 큰 파일(LFS)만 서버가 SHA256을 알려 준다
            size = entry['size']
            if target.is_symlink():
                raise RuntimeError('Model file must not be a link.')
            valid = target.is_file() and target.stat().st_size == size
            if valid and expected:
                valid = sha256(target) == expected
            if not valid:
                download_file(repo, revision, name, target, size, expected)
            files[name] = {'bytes': size, 'sha256': sha256(target)}

        # ── 3. 받은 결과를 기록한다(앱의 모델 이력 표시에 revision을 쓴다) ──
        (folder / 'source.json').write_text(json.dumps(
            {'repo_id': repo, 'revision': revision, 'files': files}, indent=2), encoding='utf-8')
        print(f'Verified {repo} @ {revision}', flush=True)


def download_file(repo, revision, name, target, size, expected):
    """파일 하나를 *.part 로 받고, 크기·해시가 맞을 때만 target 으로 바꾼다."""
    partial = target.with_name(name + '.part')
    if partial.is_symlink():
        raise RuntimeError('Partial download must not be a link.')
    for attempt in range(ATTEMPTS):
        try:
            print(f'Downloading {repo}/{name} ({size / 1e6:.1f} MB)', flush=True)
            url = f'https://huggingface.co/{repo}/resolve/{revision}/{name}?download=true'
            transfer(url, partial, size)
            if partial.stat().st_size != size or (expected and sha256(partial) != expected):
                raise RuntimeError('Downloaded file failed size/SHA256 verification.')
            partial.replace(target)
            return
        except Exception:
            if attempt == ATTEMPTS - 1:
                raise
            time.sleep(1)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--only', choices=('all', *SOURCES), default='all')
    parser.add_argument('--check', action='store_true', help='exit 1 when a checkpoint is missing')
    args = parser.parse_args()
    if args.check:
        absent = missing(args.only)
        if absent:
            print('Missing speech models: ' + ', '.join(absent), flush=True)
        raise SystemExit(1 if absent else 0)
    download(args.only)
