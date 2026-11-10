"""
media_probe.py - 영상 컨테이너를 열어 확장자·영상/오디오 스트림·길이를 확인한다.

전체 흐름에서의 위치:
  업로드 등록(main → probe)      : 받아들일 영상인지 판정하고 길이(초)를 jobs.duration 에 저장한다.
  추론 시작·재시도(Worker._process_job → require_audio_track): 모델을 불러오기 전에 오디오 트랙을 다시 확인한다.
  실패하면 DomainError 의 한글 문구가 업로드 결과·작업 오류로 화면에 나타난다.

원칙:
  1. 확장자로 고른 demuxer 로만 연다(파일 내용으로 형식을 추측하지 않음). 실제 컨테이너 이름이
     확장자 계열과 다르면 거부한다.
  2. protocol_whitelist='file' 로 로컬 파일 외의 프로토콜(네트워크·concat 등)을 막는다.
  3. 오디오 트랙이 있다고 실제 음성이 있거나 디코딩이 정상이라는 보증은 아니다(ENGINEERING 5.2).

의존:
    av(PyAV)    - 컨테이너 열기. 테스트가 backend.app.media_probe.av.open 을 patch 한다.
    file_safety - regular_media_file (링크·특수 파일 거부)
"""
import math
from pathlib import Path

import av

from .errors import DomainError
from .file_safety import regular_media_file

NO_AUDIO_MESSAGE = (
    '오디오 트랙이 없는 영상입니다. 자막을 만들려면 음성이 포함된 파일이 필요합니다. '
    "다운로드한 영상은 '영상+오디오'로 다시 받아주세요."
)

LOCAL_FILE_ONLY = {'protocol_whitelist': 'file'}

# 확장자 → 여는 데 쓸 demuxer
DEMUXER_BY_SUFFIX = {'.mp4': 'mov', '.mov': 'mov', '.mkv': 'matroska', '.webm': 'matroska', '.avi': 'avi',
                     '.wmv': 'asf'}
# 확장자 → 허용하는 실제 컨테이너 이름(PyAV format.name 은 'mov,mp4,m4a,...' 처럼 쉼표로 이어져 온다)
_MOV_FAMILY = {'mov', 'mp4', 'm4a', '3gp', '3g2', 'mj2'}
_MATROSKA_FAMILY = {'matroska', 'webm'}
CONTAINERS_BY_SUFFIX = {'.mp4': _MOV_FAMILY, '.mov': _MOV_FAMILY,
                        '.mkv': _MATROSKA_FAMILY, '.webm': _MATROSKA_FAMILY, '.avi': {'avi'}, '.wmv': {'asf'}}


def _require_audio(container):
    """열린 컨테이너에 오디오 스트림이 없으면 NO_AUDIO_MESSAGE 로 거부한다(tests/test_basis_dispatch.py 가 직접 부름)."""
    if not container.streams.audio:
        raise DomainError(NO_AUDIO_MESSAGE)


def require_audio_track(path):
    """예전에 등록된 영상도 모델을 불러오기 전에 오디오 트랙을 다시 확인한다.

    호출: Worker._process_job (모델 로딩 전)
    실패: 트랙 없음 → NO_AUDIO_MESSAGE, 열 수 없음 → 파일 손상·권한 안내
    """
    path = regular_media_file(path)
    try:
        with av.open(str(path), options=LOCAL_FILE_ONLY) as container:
            _require_audio(container)
    except DomainError:
        raise
    except Exception:
        raise DomainError('영상의 오디오 정보를 읽을 수 없습니다. 파일 손상·접근 권한을 확인해주세요.') from None


def probe(path):
    """업로드한 영상이 지원 형식인지 확인하고 길이(초, float)를 돌려준다.

    호출: main 업로드 라우트(테스트가 main.probe 를 patch 한다)
    길이: 컨테이너 길이를 먼저 쓰고, 없으면 첫 영상 스트림 길이를 쓴다. 0 이하·무한이면 거부한다.
    """
    try:
        suffix = Path(path).suffix.lower()
        demuxer = DEMUXER_BY_SUFFIX.get(suffix)
        if not demuxer:
            raise DomainError('지원하지 않는 영상 확장자입니다.')
        with av.open(str(path), format=demuxer, options=LOCAL_FILE_ONLY) as container:
            if not set(container.format.name.split(',')) & CONTAINERS_BY_SUFFIX.get(suffix, set()):
                raise DomainError('확장자와 실제 영상 컨테이너가 일치하지 않습니다.')
            if not container.streams.video:
                raise DomainError('영상 스트림이 없는 파일입니다.')
            _require_audio(container)
            duration = container.duration / av.time_base if container.duration else 0
            if duration <= 0:
                video = container.streams.video[0]
                duration = float(video.duration * video.time_base) if video.duration else 0
            if not math.isfinite(duration) or duration <= 0:
                raise DomainError('영상 길이를 확인할 수 없습니다.')
            return duration
    except DomainError:
        raise
    except Exception:
        raise DomainError('지원하지 않는 컨테이너이거나 손상된 영상입니다.') from None
