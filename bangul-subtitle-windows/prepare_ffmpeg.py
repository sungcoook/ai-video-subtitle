# prepare_ffmpeg.py - 자막을 입힌 MP4 내보내기용 FFmpeg 준비 도구.
# 아래 모듈 docstring 은 `--help` 출력(argparse description=__doc__)이므로 바꾸지 않고, 보충은 이 주석에 쓴다.
#
# 왜 따로 있나: Windows 에는 FFmpeg 가 기본으로 없고, 있더라도 libass(자막 그리기)가 빠진 빌드면 MP4 렌더가 실패한다.
#   고정 빌드를 설치 단계에서 받아 두지 않으면 화면의 자막 삽입 MP4 다운로드가 꺼진다(main.ffmpeg_status 가 판단).
# 이 파일을 부르는 곳: start_windows.bat·start_linux.sh(`--check` 뒤 1 이면 인자 없이 실행, 실패해도 앱은 시작),
#   tests/test_prepare_ffmpeg.py(BUILDS·FONT·ROOT·fetch_verified 를 바꾸고, 두 시작 스크립트에서
#   'prepare_ffmpeg.py --check' 가 마지막 'run_windows.py' 보다 앞에 있는지 검사한다).
# 이 파일이 부르는 것: download_models.fetch_verified·sha256.
# 결과를 읽는 쪽: backend.app.config.Settings.ffmpeg·ffmpeg_fonts → Worker 의 MP4 렌더.
"""
prepare_ffmpeg.py - 자막을 입힌 MP4 내보내기에 쓸 FFmpeg(libass 포함 정적 빌드)를 고정 버전으로 받는다.

전체 흐름에서의 위치:
  방울자막 실행.bat → start_windows.bat(Rocky 는 start_linux.sh)이 앱 실행 전에 부른다.
    1. `prepare_ffmpeg.py --check` : 받지 않고 준비 상태만 본다. 종료 코드 0=준비됨, 1=받아야 함.
    2. 1 이면 `prepare_ffmpeg.py` 로 받는다. 실패해도 앱은 시작한다(MP4 내보내기만 꺼짐, 다음 실행 때 이어 받음).
  폐쇄망(Rocky)은 인터넷이 되는 PC(Windows 도 됨)에서 `prepare_ffmpeg.py --platform linux` 로 받아
  tools/ffmpeg 폴더째 반입한다. 두 OS 의 실행 파일 이름이 달라(ffmpeg.exe / ffmpeg) 한 폴더에 함께 둘 수 있다.
  결과 위치: tools/ffmpeg/bin/ffmpeg(.exe), tools/ffmpeg/LICENSE-<os>.txt, tools/ffmpeg/resource-<os>.json,
            Linux 는 한국어 자막 글꼴 tools/ffmpeg/fonts/NotoSansCJKkr-Regular.otf 도 받는다.
  앱(config.Settings.ffmpeg)이 tools/ffmpeg/bin 을 PATH 보다 먼저 찾는다. 앱 실행 중에는 받지 않는다.

원칙:
  - 주소·크기·SHA256 을 아래 BUILDS·FONT 에 고정한다. *.part 로 받아 맞을 때만 정식 이름으로 바꾼다
    (download_models.fetch_verified: 끊기면 이어 받고 재시도).
  - 압축본에서는 ffmpeg 실행 파일과 라이선스만 꺼낸다. 항목 이름을 고정해 두므로 경로 탈출이 생길 수 없다.
  - 다 꺼내면 압축본을 지운다(Windows 115MB). 다시 받지 않도록 resource-<os>.json 에 꺼낸 파일 크기를 적는다.

빌드 선택(2026-11-11):
  - Windows: Gyan.dev 의 FFmpeg 9.0.2 essentials(GitHub GyanD/codexffmpeg 버전 태그, GitHub 이 SHA256 을 공개).
  - Linux x86_64: John Van Sickle 의 FFmpeg 6.0.1 정적 빌드(old-releases 의 고정 주소). 동적 링크가 없어
    Rocky 8(glibc 2.28)·9 어디서나 따로 설치할 라이브러리가 없다.
  - 둘 다 --enable-libass·--enable-fontconfig·--enable-libx264 로 빌드되어 있다(실행 파일의 빌드 설정 문자열로 확인).
  - 글꼴: Rocky 에 Noto Sans CJK 가 없으면 한글이 네모로 그려지므로 notofonts/noto-cjk Sans2.004 의 한국어 OTF 를 받는다.
  - 라이선스: 두 빌드 모두 GPL 이다. 함께 받은 LICENSE 파일을 tools/ffmpeg 에 둔다. 글꼴은 SIL OFL 이다.

의존: 표준 라이브러리와 download_models(fetch_verified·sha256)만 쓴다. 테스트가 ROOT·BUILDS·FONT·fetch_verified 를 바꾼다.
"""
import argparse                     # --check / --platform 인자
import json                         # resource-<os>.json 읽기·쓰기
import os                           # OS 판별, SUBTITLE_FFMPEG 읽기
import platform as host_platform    # CPU 종류(x86_64) 확인. --platform 인자 이름과 겹치지 않게 별칭을 쓴다
import shutil                       # 압축본 항목을 파일로 복사
import sys                          # 종료 코드, 오류 출력
import tarfile                      # Linux 빌드(tar.xz)
import zipfile                      # Windows 빌드(zip)
from pathlib import Path

# 이어 받기·재시도·크기·SHA-256 확인을 하는 공용 내려받기(테스트가 fetch_verified 를 바꿔 끼운다)
from download_models import fetch_verified, sha256

ROOT = Path(__file__).resolve().parent
# OS 별 고정 빌드. url·archive(압축본 이름)·bytes·sha256 은 받기 검증에, member·license 는 압축본 안에서 꺼낼 항목 이름,
# executable 은 tools/ffmpeg/bin 아래 저장 이름, version 은 화면·기록용 설명이다.
BUILDS = {
    'windows': dict(
        url='https://github.com/GyanD/codexffmpeg/releases/download/9.0.2/ffmpeg-9.0.2-essentials_build.zip',
        archive='ffmpeg-9.0.2-essentials_build.zip', bytes=114768076,
        sha256='60f467265b1e312373dbcd92200c2618a74850f98d3d078e94296bb3fa2047ba',
        member='ffmpeg-9.0.2-essentials_build/bin/ffmpeg.exe', license='ffmpeg-9.0.2-essentials_build/LICENSE',
        executable='ffmpeg.exe', version='9.0.2 essentials (gyan.dev)'),
    'linux': dict(
        url='https://johnvansickle.com/ffmpeg/old-releases/ffmpeg-6.0.1-amd64-static.tar.xz',
        archive='ffmpeg-6.0.1-amd64-static.tar.xz', bytes=41164188,
        sha256='28268bf402f1083833ea269331587f60a242848880073be8016501d864bd07a5',
        member='ffmpeg-6.0.1-amd64-static/ffmpeg', license='ffmpeg-6.0.1-amd64-static/GPLv3.txt',
        executable='ffmpeg', version='6.0.1 amd64 static (johnvansickle.com)'),
}
# Linux 자막 글꼴. worker.subtitle_filter 의 'Noto Sans CJK KR' 과 같은 이름(OTF 안의 글꼴 이름으로 확인).
FONT = dict(url='https://github.com/notofonts/noto-cjk/raw/Sans2.004/Sans/OTF/Korean/NotoSansCJKkr-Regular.otf',
            name='NotoSansCJKkr-Regular.otf', bytes=16433112,
            sha256='6bcb2a0703aa137e874fc2dffa85f6c21ba9a67fa329e81b8c801663af7e992a')


def folder():
    """FFmpeg 를 두는 폴더 tools/ffmpeg. 함수로 둔 것은 테스트가 ROOT 를 바꾸면 따라 바뀌게 하려는 것이다."""
    return ROOT / 'tools' / 'ffmpeg'


def current_platform():
    """이 PC 에 맞는 BUILDS 키. Linux 는 x86_64 만 준비된 빌드가 있다.

    호출: main(--platform 을 주지 않았을 때). 그 밖의 CPU(ARM 등)는 RuntimeError(종료 코드 1, 앱은 MP4 없이 시작).
    """
    if os.name == 'nt':
        return 'windows'
    if host_platform.machine().lower() not in ('x86_64', 'amd64'):
        raise RuntimeError(f'No pinned FFmpeg build for {host_platform.machine()}. Set SUBTITLE_FFMPEG instead.')
    return 'linux'


def ready(target):
    """target OS 용 실행 파일(과 Linux 글꼴)이 기록된 크기 그대로 있으면 True. 해시는 계산하지 않아 빠르다.

    호출: main(--check, 매 실행), prepare(이미 준비됐으면 건너뜀). 입력: target - 'windows' 또는 'linux'.
    판단: resource-<os>.json 의 sha256 이 지금 BUILDS 고정값과 같아야 한다. 고정 빌드를 바꾸면 다시 받는다.
    """
    build = BUILDS[target]
    executable = folder() / 'bin' / build['executable']
    try:
        record = json.loads((folder() / f'resource-{target}.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return False
    if record.get('sha256') != build['sha256'] or not executable.is_file() \
            or executable.stat().st_size != record.get('executable_bytes'):
        return False
    font = folder() / 'fonts' / FONT['name']
    return target != 'linux' or (font.is_file() and font.stat().st_size == FONT['bytes'])


def _members(archive):
    """압축본에서 이름으로 항목을 여는 함수. zip(Windows)·tar.xz(Linux) 둘 다 같은 모양으로 다룬다.

    호출: prepare. 출력: (닫아야 할 압축본 객체, 이름 → 읽기 파일 객체 함수).
    """
    if archive.suffix == '.zip':
        bundle = zipfile.ZipFile(archive)
        return bundle, bundle.open
    bundle = tarfile.open(archive)
    return bundle, lambda name: bundle.extractfile(bundle.getmember(name))


def _extract(open_member, name, target, mode=None):
    """항목 하나를 target.part 에 쓴 뒤 정식 이름으로 바꾼다. 실행 중인 ffmpeg 를 덮어써도 깨진 파일이 남지 않게.

    호출: prepare(실행 파일은 mode 0o755, 라이선스는 mode 없음). 복사는 8MiB 단위로 한다.
    """
    partial = target.with_name(target.name + '.part')
    with open_member(name) as source, partial.open('wb') as output:
        shutil.copyfileobj(source, output, 8 * 1024 * 1024)
    if mode is not None:
        partial.chmod(mode)
    partial.replace(target)


def prepare(target):
    """target OS 용 FFmpeg(와 Linux 글꼴)를 받아 tools/ffmpeg 에 둔다. 이미 준비됐으면 아무것도 하지 않는다.

    호출: main(인자 없음 또는 --platform). 순서: 압축본 받기(이미 있고 해시가 맞으면 건너뜀) → 실행 파일·라이선스 꺼내기
          → Linux 면 글꼴 받기 → resource-<os>.json 기록 → 압축본 삭제.
    주의: resource-<os>.json 은 모든 단계가 끝난 뒤 마지막에 쓴다. 중간에 실패하면 ready 가 False 라 다음 실행이 다시 한다.
    """
    build = BUILDS[target]
    if ready(target):
        print(f'FFmpeg for {target} is ready.', flush=True)
        return
    base = folder()
    (base / 'bin').mkdir(parents=True, exist_ok=True)
    archive = base / build['archive']
    if archive.is_symlink():
        raise RuntimeError('FFmpeg archive path must not be a link.')
    if not (archive.is_file() and archive.stat().st_size == build['bytes'] and sha256(archive) == build['sha256']):
        print(f"Downloading FFmpeg {build['version']} ({build['bytes'] / 1e6:.0f} MB)", flush=True)
        fetch_verified(build['url'], archive, build['bytes'], build['sha256'])
    bundle, open_member = _members(archive)
    with bundle:
        executable = base / 'bin' / build['executable']
        _extract(open_member, build['member'], executable, 0o755)
        _extract(open_member, build['license'], base / f'LICENSE-{target}.txt')
    if target == 'linux':
        fonts = base / 'fonts'
        fonts.mkdir(exist_ok=True)
        font = fonts / FONT['name']
        if not (font.is_file() and font.stat().st_size == FONT['bytes'] and sha256(font) == FONT['sha256']):
            print(f"Downloading Korean subtitle font ({FONT['bytes'] / 1e6:.0f} MB)", flush=True)
            fetch_verified(FONT['url'], font, FONT['bytes'], FONT['sha256'])
    (base / f'resource-{target}.json').write_text(json.dumps(dict(
        url=build['url'], sha256=build['sha256'], version=build['version'],
        executable_bytes=executable.stat().st_size), indent=2), encoding='utf-8')
    archive.unlink()
    print(f'FFmpeg for {target} verified.', flush=True)


def main(argv=None):
    """명령줄 진입점. 출력: 종료 코드(--check 는 0 준비됨·1 받아야 함, 받기는 성공 0).

    호출: 아래 __main__(시작 스크립트), tests/test_prepare_ffmpeg.py(argv 를 직접 넘김).
    실패: prepare 의 예외는 여기서 잡지 않는다. __main__ 블록이 잡아 한 줄 안내 후 1 로 끝낸다.
    """
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--check', action='store_true', help='Check without downloading (exit 0 ready, 1 missing).')
    parser.add_argument('--platform', choices=tuple(BUILDS), help='Default: this PC. Use linux to prepare a Rocky carry-in.')
    args = parser.parse_args(argv)
    if args.check:
        # SUBTITLE_FFMPEG 로 직접 지정한 FFmpeg 가 있으면 받지 않는다(config.Settings.ffmpeg 가 그것을 먼저 쓴다).
        if not args.platform and os.getenv('SUBTITLE_FFMPEG'):
            return 0
        return 0 if ready(args.platform or current_platform()) else 1
    prepare(args.platform or current_platform())
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        print(f'FFmpeg preparation failed: {type(exc).__name__}: {exc}', file=sys.stderr, flush=True)
        sys.exit(1)
