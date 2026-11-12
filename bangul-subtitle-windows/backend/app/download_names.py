"""
download_names.py - DB에 저장된 작업 정보로 내려받기 파일명을 만든다. 저장된 데이터 이름은 바꾸지 않는다.

전체 흐름에서의 위치:
  자막 내려받기 라우트(TXT·SRT·VTT·SMI·MP4)와 일괄 ZIP(batch_download·batch_export_plan)이
  download_filename(job, 확장자) 로 이름을 받아 Content-Disposition·ZIP 항목 이름에 쓴다.

이름 형식:
  자막 파일(TXT·SRT·VTT·SMI, 사용자 지시 2026-11-04): <원본 이름 줄기>[_<중복번호>]_ko.<확장자>  예: 강의1_ko.srt
  폴더로 올린 묶음의 일괄 ZIP(사용자 지시 2026-11-06): <폴더 이름>.zip  예: 신규 전입자 온보딩(토목_수도).zip
  그 밖(MP4·ZIP): <원본 이름 줄기>[_<중복번호>]_<모델>_<분할>_<묶음 생성 시각 KST>.<확장자>
    예: 강의1_Turbo_자동_20261031-142530.mp4

원칙:
  1. Windows·Linux 어디서든 저장되도록 금지 문자를 '_' 로 바꾸고, 예약 이름 앞에 '_' 를 붙인다.
  2. 전체 길이는 UTF-8 기준 240바이트 이하(흔한 파일명 상한 255바이트보다 작게 잡은 값).
  3. MP4·ZIP 파일명 규칙은 tests/fixtures/behavior_baseline.json 에, 자막 파일 규칙은 test_whitebox_batch_upload 에 고정되어 있다.

의존: file_safety.WINDOWS_RESERVED_NAME
"""
import math
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import PurePosixPath

from .file_safety import WINDOWS_RESERVED_NAME
from .segmentation import MAX_INTERVAL, MIN_INTERVAL
from .subtitle_exports import EXPORT_FORMATS

KST = timezone(timedelta(hours=9))
SUBTITLE_EXTENSIONS = EXPORT_FORMATS
EXTENSIONS = (*EXPORT_FORMATS, 'mp4', 'zip')
UNSAFE_CHARACTERS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
# 아래 두 값은 경험적으로 정한 상한이다(검증: tests/test_behavior_baseline.py 의 파일명 고정값).
STEM_MAX_CHARACTERS = 90      # 원본 이름 줄기를 먼저 자르는 글자 수
NAME_MAX_BYTES = 240          # 전체 이름 UTF-8 바이트 상한
FALLBACK_STEM = '영상'

# 파일명에 쓰는 모델 이름. turbo 는 'Turbo' 로 쓴다. config.MODEL_LABELS('Large')와 일부러 다르다.
# 화면 표시는 Large 지만 이미 배포된 파일명 규칙(behavior_baseline.json)이 Turbo 로 고정되어 있다.
MODEL_LABELS = {'small': 'Small', 'medium': 'Medium', 'turbo': 'Turbo', 'large-v3-turbo': 'Turbo'}
SEGMENTATION_LABELS = {'auto': '자동', 'adaptive': '가독성최적화-실험'}
INTERVAL_RANGE_SECONDS = (MIN_INTERVAL, MAX_INTERVAL)  # 고정 간격 분할로 인정하는 범위(초)


def download_filename(job, extension, number=1):
    """작업 하나의 내려받기 파일명.

    입력: job - jobs 행 dict(name, model 또는 model_repo, interval_seconds, segmentation_mode,
                batch_created 초 단위 UNIX 시각), extension - EXTENSIONS 중 하나,
          number - ZIP 안 이름 충돌 시 붙이는 번호(1이면 붙이지 않음)
    출력: 파일명 문자열. 값이 없거나 이상하면 '모델미상'·'분할미상'·'날짜미상' 으로 채운다.
    """
    if extension not in EXTENSIONS:
        raise ValueError('Unsupported download extension')
    # ── 1. 원본 이름 줄기: 경로·확장자 제거 뒤 안전한 이름으로 ──
    stem = _safe_stem(PurePosixPath(job['name'].replace('\\', '/')).stem)

    # ── 2. 꼬리: 자막 파일은 언어 표시, 나머지는 모델·분할·시각 ──
    duplicate = f'_{number}' if number > 1 else ''
    tail = f'_ko.{extension}' if extension in SUBTITLE_EXTENSIONS else f'{_run_label(job)}.{extension}'
    return _fit(stem, duplicate + tail)


def folder_archive_name(jobs):
    """폴더로 올린 묶음의 일괄 ZIP 이름 '<폴더 이름>.zip'(사용자 지시 2026-11-06).

    입력: jobs - 묶음의 모든 작업 행(relative_path 는 '폴더/영상.mp4' 모양)
    출력: 모든 영상이 같은 맨 위 폴더 아래 있으면 그 이름, 낱개 파일이 섞이거나 폴더가 여럿이면 None
    주의: 폴더 이름의 점은 확장자가 아니므로 download_filename 과 달리 .stem 을 쓰지 않는다.
    """
    folders = {PurePosixPath(job.get('relative_path') or '').parts[:-1][:1] for job in jobs}
    if len(folders) != 1 or not (folder := folders.pop()):
        return None
    return _fit(_safe_stem(folder[0]), '.zip')


def _safe_stem(value):
    """NFC 정규화, 금지 문자 치환, 길이 제한, 예약 이름 회피를 거친 이름 줄기."""
    stem = unicodedata.normalize('NFC', value)
    stem = UNSAFE_CHARACTERS.sub('_', stem).strip(' .')[:STEM_MAX_CHARACTERS] or FALLBACK_STEM
    return '_' + stem if WINDOWS_RESERVED_NAME.match(stem) else stem


def _fit(stem, tail):
    """바이트 상한: 꼬리는 지키고 줄기를 UTF-8 글자 경계에서 자른다."""
    budget = NAME_MAX_BYTES - len(tail.encode('utf-8'))
    # W9: 중복 번호가 터무니없이 커도 음수 길이로 반대쪽부터 자르지 않는다
    return (stem.encode('utf-8')[:max(budget, 0)].decode('utf-8', errors='ignore') or FALLBACK_STEM) + tail


def _run_label(job):
    """'_<모델>_<분할>_<묶음 생성 시각 KST>' 꼬리."""
    model = job.get('model_repo') or job.get('model') or ''
    alias = model.rsplit('/', 1)[-1].removeprefix('faster-whisper-')
    label = MODEL_LABELS.get(alias, '모델미상')
    try:
        stamp = datetime.fromtimestamp(job.get('batch_created'), KST).strftime('%Y%m%d-%H%M%S')
    except (TypeError, ValueError, OverflowError, OSError):
        stamp = '날짜미상'
    return f'_{label}_{_split_label(job)}_{stamp}'


def _split_label(job):
    """고정 간격(초)이 유효하면 '5초' 같은 값, 아니면 분할 방식 이름."""
    seconds = job.get('interval_seconds')
    low, high = INTERVAL_RANGE_SECONDS
    if (isinstance(seconds, (int, float)) and not isinstance(seconds, bool)
            and math.isfinite(seconds) and low <= seconds <= high):
        return f'{seconds:g}초'
    return SEGMENTATION_LABELS.get(job.get('segmentation_mode') or 'auto', '분할미상')
