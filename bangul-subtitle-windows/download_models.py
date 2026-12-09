"""
download_models.py - 음성 인식 모델 2개(Cohere Transcribe, OpenAI Whisper turbo)를 고정 revision에서 내려받아 검증한다.

전체 흐름에서의 위치:
  방울자막 실행.bat → start_windows.bat 이 앱 실행 전에 이 스크립트를 부른다.
    0. `download_models.py --prune-retired` 로 더는 쓰지 않는 models/small·models/medium 폴더를 지운다.
    1. `download_models.py --check` 로 cohere·turbo 필수 파일이 있는지만 빠르게 본다.
    2. 하나라도 없으면 `download_models.py` 로 Hugging Face에서 받는다(전체 약 5.9GB: cohere 4.3GB + turbo 1.6GB).
  받은 모델은 models/<cohere|turbo>/ 에 저장되고, 앱(config.Settings.model_path)이 그 폴더를 찾는다.
  같은 단계를 start_linux.sh(Rocky)도 부르고, download_models.bat(수동 모델 받기)은 확인 없이 바로 받는다.

왜 따로 있나:
  faster-whisper 가 실행 중에 Hugging Face 에서 모델을 받게 두면 폐쇄망에서 첫 인식이 실패하고, 어느 revision 을
  받았는지 고정되지 않는다. 설치 단계에서 고정 revision·해시로 받아 두어 실행은 항상 오프라인으로 한다
  (run_windows.configure_environment 가 HF_HUB_OFFLINE=1 을 켠다).

원칙:
  - 저장소·revision(커밋 해시)·파일별 크기·SHA256 은 Git 에 든 models/MODEL_MANIFEST.json 이 기준이다.
    모든 파일(이미 있는 것도)을 그 값과 맞춘다. 예전에는 서버가 알려 준 해시로만, 작은 파일은 크기로만 확인해
    프록시가 같은 크기의 다른 파일을 줘도 받아들였다.
  - *.part 로 받고 크기·SHA256 이 맞을 때만 정식 이름으로 바꾼다. 중간에 끊겨도 깨진 모델이 남지 않는다.
  - 큰 파일은 받은 구간을 *.part.ranges 에 적어 두고, 끊기면 남은 구간만 이어 받는다. 예전에는 몇 초만 끊겨도
    처음부터 다시 받아, 느린 네트워크에서는 1.6GB 파일이 끝나지 않을 수 있었다.
  - 앱 실행 중에는 모델을 내려받지 않는다. 이 스크립트는 설치 단계에서만 쓴다.

의존: 표준 라이브러리와 backend.app.config·file_safety(표준 라이브러리만 쓰는 모듈)만 사용한다(가상환경이 준비되기 전에도 실행될 수 있도록).
       prepare_analysis.py·prepare_ffmpeg.py 가 이 파일의 fetch_verified()·sha256() 을 가져다 쓴다
       (prepare_gpu.py 는 prepare_analysis.fetch 를 거쳐 쓴다).
       테스트(tests/test_download_models.py)가 HUB·RANGE_*·RETRY_SECONDS·ROOT·MANIFEST 를 바꿔 로컬 서버로 받는다.
"""
import json                                        # 매니페스트 읽기, source.json 쓰기
import threading                                   # 구간 기록 파일 쓰기 잠금
import time                                        # 재시도 대기
import urllib.request                              # HTTPS 내려받기(HEAD·Range 요청)
from concurrent.futures import ThreadPoolExecutor  # 구간 여러 개를 동시에 받기
from pathlib import Path

import os                                          # 옛 모델 폴더가 링크인지 확인(lexists)
import shutil                                      # 옛 모델 폴더 지우기(rmtree)

# 앱이 모델 폴더를 "준비됨"으로 보는 기준(모델별 필수 파일). missing() 이 같은 기준을 쓰려고 가져온다.
from backend.app.config import model_folder_complete
# 파일 SHA-256(16진 문자열). 이 모듈에서는 sha256 이라는 이름으로 다시 내보내 prepare_* 가 가져다 쓴다.
from backend.app.file_safety import sha256_file as sha256

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / 'models' / 'MODEL_MANIFEST.json'   # 모델 폴더별 저장소·revision·파일 크기·SHA256
HUB = 'https://huggingface.co'                       # 받을 주소의 앞부분(테스트가 로컬 서버 주소로 바꾼다)
# 지원을 끝낸 모델 폴더 이름(2026-12-09 Whisper Small·Medium 삭제). prune_retired 가 models/ 아래에서만 지운다.
RETIRED_MODELS = ('small', 'medium')

MIB = 1024 * 1024
RANGE_DOWNLOAD_MIN_BYTES = 32 * MIB   # 이보다 큰 파일만 구간을 나눠 받는다
RANGE_BLOCK_BYTES = 8 * MIB           # 구간 하나의 크기
RANGE_WORKERS = 4                     # 동시에 받는 구간 수
ATTEMPTS = 5                          # 구간·파일마다 시도 횟수(첫 시도 포함)
RETRY_SECONDS = 2                     # n 번째 재시도 전에 n × 이 값만큼 기다린다(2·4·6·8초)
TIMEOUT_SECONDS = 60                  # 요청 하나의 연결·읽기 제한 시간(초). 넘으면 그 시도는 실패로 보고 재시도한다


# ---------------------------------------------------------------------------
# 파일 검증과 전송
# ---------------------------------------------------------------------------

def transfer(url, partial, size):
    """url의 내용을 partial 파일에 정확히 size 바이트로 받아 쓴다. 큰 파일은 이미 받은 구간을 건너뛴다.

    입력: url - 내려받을 주소, partial - 임시 파일 경로(*.part), size - 기대 바이트 수
    출력: 없음. 성공하면 partial 파일이 완성되어 있다. 검증·이름 변경은 호출자가 한다.
    왜 구간 다운로드인가:
      수 GB 파일을 한 번에 받으면 일부 프록시가 응답 전체를 버퍼링해 멈춘다.
      그래서 큰 파일은 8MB씩 Range 요청으로 나눠 4개를 동시에 받는다.
    이어 받기: 다 쓴 구간의 시작 위치를 partial 옆 *.ranges 에 한 줄씩 적는다. 다음 호출은 그 구간을 건너뛴다.
      적힌 구간이 실제로는 깨졌더라도(정전 등) 호출자의 SHA256 확인이 잡아 처음부터 다시 받게 한다.
    호출: fetch_verified(시도마다). 실패: 네트워크 오류·서버가 Range 를 지키지 않음은 예외로 올린다
          (구간 하나는 ATTEMPTS 번까지 다시 시도한 뒤 올린다).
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
    # 이어 받기는 partial 이 이미 최종 크기로 잡혀 있고 기록 파일도 있을 때만 한다.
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
    # 받을 구간 목록: (시작, 끝) 바이트(끝 포함). 마지막 구간은 파일 끝에서 자른다. 이미 받은 시작 위치는 뺀다.
    ranges = [(start, min(start + RANGE_BLOCK_BYTES, size) - 1)
              for start in range(0, size, RANGE_BLOCK_BYTES) if start not in done]
    record_lock = threading.Lock()

    def fetch_range(bounds):
        # 작업 스레드에서 구간 하나를 받아 partial 의 제자리에 쓰고, 받은 바이트 수를 돌려준다.
        # 파일 핸들은 스레드마다 따로 연다(위치가 겹치지 않으므로 쓰기 잠금은 기록 파일에만 둔다).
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

    # 진행 표시용 누계. 마지막 구간이 짧아도 블록 크기로 세므로 화면에서는 size 로 자른다.
    completed = len(done) * RANGE_BLOCK_BYTES
    if done:
        print(f'  이어 받기: {min(completed, size) / 1e6:.0f} / {size / 1e6:.0f} MB 는 이미 받았습니다', flush=True)
    with ThreadPoolExecutor(max_workers=RANGE_WORKERS) as pool:
        # pool.map 은 구간 하나라도 끝내 실패하면 그 예외를 여기서 올린다. 진행은 16구간(128MB)마다 한 줄 찍는다.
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
    호출: download(이 파일), prepare_analysis.fetch(텍스트 모델·llama.cpp 런타임, prepare_gpu 의 CUDA 런타임도 이것을 거침),
          prepare_ffmpeg.prepare(FFmpeg 압축본·Linux 글꼴)
    입력: url - 주소, target - 최종 파일 경로, size - 기대 바이트 수, expected - 기대 SHA-256(16진 소문자)
    왜 링크 거부: *.part 가 다른 위치를 가리키는 링크면 내려받은 내용이 앱 폴더 밖 파일을 덮어쓸 수 있다.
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
    """MODEL_MANIFEST.json 의 모델 목록 {폴더 이름: {repo_id, revision, files: {파일 이름: {bytes, sha256}}}}.

    호출: missing, download, 아래 명령줄 처리(--only 선택지). 부를 때마다 파일을 다시 읽는다.
    """
    return json.loads(MANIFEST.read_text(encoding='utf-8'))['models']


def missing(only='all'):
    """필수 파일이 없는 모델 폴더 이름 목록. 해시는 계산하지 않아 빠르다(`download_models.py --check` 용).

    필수 파일은 config.Settings.model_path 가 모델을 "준비됨"으로 보는 조건(config.model_folder_complete)과 같다.
    호출: 아래 명령줄 처리의 --check(start_windows.bat·start_linux.sh 가 매 실행마다 부름)
    입력: only - 'all' 또는 매니페스트의 폴더 이름 하나. 출력: 빠진 폴더 이름 목록(비면 모두 준비됨).
    주의: 크기 0 이 아닌지만 보므로, 내용이 손상된 파일은 여기서 잡지 못한다(download 는 해시까지 확인한다).
    """
    absent = []
    for directory in models():
        if only not in ('all', directory):
            continue
        if not model_folder_complete(directory, ROOT / 'models' / directory):
            absent.append(directory)
    return absent


def download(only='all'):
    """매니페스트의 모델을 받아 models/<폴더>/ 에 두고 source.json(파일별 크기·SHA256)을 남긴다.

    이미 매니페스트와 크기·해시가 같은 파일은 다시 받지 않는다. 그래서 중간에 실패해도 다시 실행하면 이어진다.
    호출: 아래 명령줄 처리(인자 없음 또는 --only). 입력: only - 'all' 또는 폴더 이름 하나.
    실패: 모델 폴더·파일이 링크이면 RuntimeError, 받기 실패는 fetch_verified 의 예외(종료 코드 1, bat 가 실패 안내).
    주의: 이미 있는 파일도 SHA-256 을 계산하므로 다시 실행하면 수 GB 를 읽는 데 시간이 걸린다.
    """
    for directory, model in models().items():
        if only not in ('all', directory):
            continue
        folder = ROOT / 'models' / directory
        folder.mkdir(parents=True, exist_ok=True)
        # 실제 경로와 다르면 경로 어딘가가 링크(정션)다. 앱 폴더 밖에 쓰지 않도록 거부한다.
        if folder.resolve() != folder.absolute():
            raise RuntimeError('Model destination must not be a link.')
        repo, revision = model['repo_id'], model['revision']
        for name, expected in model['files'].items():
            # 이름에 '/' 가 있으면 하위 폴더 파일이다(cohere 의 alignment_tokenizer/…). 하위 폴더도 링크면 거부한다.
            target = folder / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_symlink() or target.parent.resolve() != target.parent.absolute():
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


def prune_retired(root=None):
    """지원을 끝낸 models/small·models/medium 폴더를 지우고, 지운 폴더 이름 목록을 돌려준다(2026-12-09 사용자 결정).

    호출: 아래 명령줄 처리의 --prune-retired(start_windows.bat·start_linux.sh 가 모델 확인 전에 매번 부름)
    입력: root - 앱 폴더(테스트가 임시 폴더를 넘긴다. 없으면 ROOT)
    지우지 않는 것: RETIRED_MODELS 밖의 폴더, 링크·정션인 폴더(가리키는 곳을 지우지 않는다), models 폴더 자체가 링크인 경우,
                    SUBTITLE_MODEL_* 로 지정한 외부 폴더(여기서는 보지도 않는다).
    실패: 지우지 못하면(읽기 전용 마운트·권한·사용 중 파일) 경고만 찍고 다음으로 넘어간다. 앱 실행을 막지 않는다.
    """
    models_dir = (root or ROOT) / 'models'
    removed = []
    for name in RETIRED_MODELS:
        folder = models_dir / name
        if not os.path.lexists(folder):
            continue
        if folder.is_symlink() or folder.is_junction() or models_dir.resolve() != models_dir.absolute():
            print(f'Skipped retired model folder (link): {folder}', flush=True)
            continue
        try:
            shutil.rmtree(folder)
            removed.append(name)
            print(f'Removed retired model folder: {folder}', flush=True)
        except OSError as exc:
            print(f'Could not remove retired model folder {folder}: {exc.__class__.__name__}', flush=True)
    return removed


# 명령줄 처리: `--prune-retired` 는 옛 폴더 정리 후 0, `--check` 는 빠진 모델이 있으면 1(받지 않음), 그 밖에는 download.
# 이 파일은 argparse 에 __doc__ 를 넘기지 않으므로 모듈 docstring 을 고쳐도 --help 는 바뀌지 않는다.
if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--only', choices=('all', *models()), default='all')
    parser.add_argument('--check', action='store_true', help='exit 1 when a checkpoint is missing')
    parser.add_argument('--prune-retired', action='store_true', help='remove models/small and models/medium')
    args = parser.parse_args()
    if args.prune_retired:
        prune_retired()
        raise SystemExit(0)
    if args.check:
        absent = missing(args.only)
        if absent:
            print('Missing speech models: ' + ', '.join(absent), flush=True)
        raise SystemExit(1 if absent else 0)
    download(args.only)
