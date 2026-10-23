"""Container checks shared by upload validation and inference retries."""
import math
from pathlib import Path

import av

from .file_safety import regular_media_file
from .errors import DomainError


NO_AUDIO_MESSAGE = (
    '오디오 트랙이 없는 영상입니다. 자막을 만들려면 음성이 포함된 파일이 필요합니다. '
    "다운로드한 영상은 '영상+오디오'로 다시 받아주세요."
)


def _require_audio(container):
    if not container.streams.audio:
        raise DomainError(NO_AUDIO_MESSAGE)


def require_audio_track(path):
    """Check historical uploads before loading the recognition model."""
    path = regular_media_file(path)
    try:
        with av.open(str(path), options={'protocol_whitelist': 'file'}) as container:
            _require_audio(container)
    except DomainError:
        raise
    except Exception:
        raise DomainError('영상의 오디오 정보를 읽을 수 없습니다. 파일 손상·접근 권한을 확인해주세요.') from None


def probe(path):
    try:
        suffix = Path(path).suffix.lower()
        demuxer = {'.mp4': 'mov', '.mov': 'mov', '.mkv': 'matroska', '.webm': 'matroska', '.avi': 'avi'}.get(suffix)
        if not demuxer:
            raise DomainError('지원하지 않는 영상 확장자입니다.')
        with av.open(str(path), format=demuxer, options={'protocol_whitelist': 'file'}) as container:
            families = {'.mp4': {'mov', 'mp4', 'm4a', '3gp', '3g2', 'mj2'}, '.mov': {'mov', 'mp4', 'm4a', '3gp', '3g2', 'mj2'},
                        '.mkv': {'matroska', 'webm'}, '.webm': {'matroska', 'webm'}, '.avi': {'avi'}}
            if not set(container.format.name.split(',')) & families.get(suffix, set()):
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
