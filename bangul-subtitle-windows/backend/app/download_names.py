"""
download_names.py - DB에 저장된 작업 정보로 내려받기 파일명을 만든다. 저장된 데이터 이름은 바꾸지 않는다.

전체 흐름에서의 위치:
  자막 내려받기 라우트(TXT·SRT·VTT·SMI·MP4)와 일괄 ZIP(batch_download·batch_export_plan)이
  download_filename(job, 확장자) 로 이름을 받아 Content-Disposition·ZIP 항목 이름에 쓴다.
  쓰는 곳: store.download_name(video_routes 의 자막·MP4 내려받기, 지연 import) → download_filename,
          batch_download.archive_names → download_filename, batch_export_plan.build_plan → folder_archive_name,
          video_routes·batch_download_routes·analysis_routes → attachment_header(응답 헤더)

이름 형식:
  자막 파일(TXT·SRT·VTT·SMI, 사용자 지시 2026-11-04): <원본 이름 줄기>[_<중복번호>]_ko.<확장자>  예: 강의1_ko.srt
  폴더로 올린 묶음의 일괄 ZIP(사용자 지시 2026-11-06): <폴더 이름>.zip  예: 신규 전입자 온보딩(토목_수도).zip
  그 밖(MP4·ZIP): <원본 이름 줄기>[_<중복번호>]_<모델>_<분할>_<묶음 생성 시각 KST>.<확장자>
    예: 강의1_Turbo_자동_20261031-142530.mp4

원칙:
  1. Windows·Linux 어디서든 저장되도록 금지 문자를 '_' 로 바꾸고, 예약 이름 앞에 '_' 를 붙인다.
  2. 전체 길이는 UTF-8 기준 240바이트 이하(흔한 파일명 상한 255바이트보다 작게 잡은 값).
  3. MP4·ZIP 파일명 규칙은 tests/fixtures/behavior_baseline.json 에, 자막 파일 규칙은 test_whitebox_batch_upload 에 고정되어 있다.

의존: file_safety.WINDOWS_RESERVED_NAME, segmentation.is_valid_interval(간격을 이름에 넣을지),
      subtitle_exports.EXPORT_FORMATS(자막 확장자 목록)
"""
# 표준 라이브러리: re(금지 문자 정규식), unicodedata(NFC 정규화: macOS 식 분해 한글을 합친다),
# datetime(묶음 생성 시각을 KST 문자열로), PurePosixPath(경로·확장자 떼기), quote(RFC 5987 퍼센트 인코딩)
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import PurePosixPath
from urllib.parse import quote

# Windows 장치 예약 이름(CON·NUL·COM1 …) 정규식. 이런 이름이면 앞에 '_' 를 붙인다.
from .file_safety import WINDOWS_RESERVED_NAME
# 시간 간격 분할의 간격(초)이 1~60 의 유효한 값인지
from .segmentation import is_valid_interval
# 자막 형식 목록(txt·srt·vtt·smi)
from .subtitle_exports import EXPORT_FORMATS

# 파일명의 묶음 생성 시각은 서버 시간대와 무관하게 한국 표준시(UTC+9)로 쓴다.
KST = timezone(timedelta(hours=9))
# 자막 파일 확장자. 이 확장자면 '_ko' 꼬리, 아니면 모델·분할·시각 꼬리를 붙인다.
SUBTITLE_EXTENSIONS = EXPORT_FORMATS
# download_filename 이 받는 확장자 전체. 그 밖이면 ValueError(프로그램 오류)다.
EXTENSIONS = (*EXPORT_FORMATS, 'mp4', 'zip')
# 파일명에서 '_' 로 바꿀 문자: Windows 금지 문자, 경로 구분자, 제어 문자(0x00~0x1F), DEL(0x7F)
UNSAFE_CHARACTERS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
# 아래 두 값은 경험적으로 정한 상한이다(검증: tests/test_behavior_baseline.py 의 파일명 고정값).
STEM_MAX_CHARACTERS = 90      # 원본 이름 줄기를 먼저 자르는 글자 수
NAME_MAX_BYTES = 240          # 전체 이름 UTF-8 바이트 상한
# 이름 줄기가 비었거나 다 잘려 나갔을 때 쓰는 이름
FALLBACK_STEM = '영상'

# 파일명에 쓰는 모델 이름. turbo 는 'Turbo' 로 쓴다. config.MODEL_LABELS('OpenAI Whisper')와 일부러 다르다.
# 이미 배포된 파일명 규칙(behavior_baseline.json)이 Turbo 로 고정되어 있다. small·medium 은 지원을 끝냈지만
# 예전 작업의 다운로드 이름을 그대로 두려고 남긴다. cohere-transcribe-2.0 은 저장소 이름의 마지막 조각이다.
MODEL_LABELS = {'small': 'Small', 'medium': 'Medium', 'turbo': 'Turbo', 'large-v3-turbo': 'Turbo',
                'cohere': 'Cohere', 'cohere-transcribe-2.0': 'Cohere'}
# 파일명에 쓰는 분할 방식 이름. 'time' 은 간격 초('5초')로 쓰므로 여기에 없다(간격이 잘못되면 '분할미상').
SEGMENTATION_LABELS = {'auto': '자동', 'adaptive': '가독성최적화-실험'}


def attachment_header(filename):
    """이 이름으로 내려받게 하는 응답 헤더(한글 이름은 RFC 5987 방식으로 싣는다).

    호출: video_routes(자막 내려받기), batch_download_routes(ZIP 전송), analysis_routes(목차 내려받기)
    입력: filename - download_filename 등이 만든 파일 이름
    출력: {'Content-Disposition': "attachment; filename*=UTF-8''<퍼센트 인코딩>"}
    왜: HTTP 헤더에는 ASCII 만 안전하게 실을 수 있다. safe='' 로 '/' 까지 인코딩해 헤더 값이 깨지지 않게 한다.
    """
    return {'Content-Disposition': "attachment; filename*=UTF-8''" + quote(filename, safe='')}


def download_filename(job, extension, number=1):
    """작업 하나의 내려받기 파일명.

    호출: store.download_name, batch_download.archive_names, batch_export_plan.build_plan(filename 인자, ZIP 이름)
    입력: job - jobs 행 dict(name, model 또는 model_repo, interval_seconds, segmentation_mode,
                batch_created 초 단위 UNIX 시각), extension - EXTENSIONS 중 하나,
          number - ZIP 안 이름 충돌 시 붙이는 번호(1이면 붙이지 않음)
    출력: 파일명 문자열. 값이 없거나 이상하면 '모델미상'·'분할미상'·'날짜미상' 으로 채운다.
    실패: extension 이 EXTENSIONS 밖이면 ValueError(화면 오류가 아니라 호출 코드의 잘못이다).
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

    호출: batch_export_plan.build_plan(None 이면 download_filename 규칙으로 짓는다)

    입력: jobs - 묶음의 모든 작업 행(relative_path 는 '폴더/영상.mp4' 모양)
    출력: 모든 영상이 같은 맨 위 폴더 아래 있으면 그 이름, 낱개 파일이 섞이거나 폴더가 여럿이면 None
    주의: 폴더 이름의 점은 확장자가 아니므로 download_filename 과 달리 .stem 을 쓰지 않는다.
    """
    # 영상마다 맨 위 폴더 이름 하나를 튜플로 모은다(낱개 파일은 빈 튜플). 모두 같은 폴더면 집합 원소가 하나다.
    folders = {PurePosixPath(job.get('relative_path') or '').parts[:-1][:1] for job in jobs}
    if len(folders) != 1 or not (folder := folders.pop()):
        return None
    return _fit(_safe_stem(folder[0]), '.zip')


def _safe_stem(value):
    """NFC 정규화, 금지 문자 치환, 길이 제한, 예약 이름 회피를 거친 이름 줄기.

    호출: download_filename, folder_archive_name
    주의: 앞뒤 공백·마침표를 뗀다(Windows 가 저장할 때 조용히 떼어 내는 문자).
    """
    stem = unicodedata.normalize('NFC', value)
    stem = UNSAFE_CHARACTERS.sub('_', stem).strip(' .')[:STEM_MAX_CHARACTERS] or FALLBACK_STEM
    return '_' + stem if WINDOWS_RESERVED_NAME.match(stem) else stem


def _fit(stem, tail):
    """바이트 상한: 꼬리는 지키고 줄기를 UTF-8 글자 경계에서 자른다.

    출력: 줄기 + 꼬리, UTF-8 NAME_MAX_BYTES(240) 바이트 이하. errors='ignore' 가 잘린 글자 조각을 버린다.
    """
    budget = NAME_MAX_BYTES - len(tail.encode('utf-8'))
    # W9: 중복 번호가 터무니없이 커도 음수 길이로 반대쪽부터 자르지 않는다
    return (stem.encode('utf-8')[:max(budget, 0)].decode('utf-8', errors='ignore') or FALLBACK_STEM) + tail


def _run_label(job):
    """'_<모델>_<분할>_<묶음 생성 시각 KST>' 꼬리.

    모델 이름은 model_repo(저장소 경로)의 마지막 조각에서 'faster-whisper-' 를 떼어 MODEL_LABELS 로 바꾼다.
    model_repo 가 없으면 model('cohere'·'turbo', 예전 작업은 'small'·'medium')을 그대로 찾는다.
    """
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
    if is_valid_interval(seconds):
        return f'{seconds:g}초'
    return SEGMENTATION_LABELS.get(job.get('segmentation_mode') or 'auto', '분할미상')
