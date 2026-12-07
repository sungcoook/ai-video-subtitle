"""
media_probe.py - 영상 컨테이너를 열어 확장자·영상/오디오 스트림·길이를 확인한다.

전체 흐름에서의 위치:
  업로드 등록(upload_routes 의 POST /api/uploads → probe): 받아들일 영상·음성 파일인지 판정하고
      길이(초)를 돌려준다. 라우트가 그 값을 Store.register 로 넘겨 jobs.duration 에 저장한다.
  추론 시작·재시도(Worker._process_job → require_audio_track): 모델을 불러오기 전에 오디오 트랙을 다시 확인한다.
  실패하면 DomainError 의 한글 문구가 업로드 응답의 rejected[].reason·작업 오류로 화면에 나타난다.
  폴더 업로드도 파일마다 probe 를 한 번씩 부른다. 판정과 길이의 단위는 언제나 영상(또는 음성) 파일 한 개다.

핵심 원칙:
  1. 확장자로 고른 demuxer 로만 연다(파일 내용으로 형식을 추측하지 않음). 실제 컨테이너 이름이
     확장자 계열과 다르면 거부한다.
  2. protocol_whitelist='file' 로 로컬 파일 외의 프로토콜(네트워크·concat 등)을 막는다.
  3. 오디오 트랙이 있다고 실제 음성이 있거나 디코딩이 정상이라는 보증은 아니다(ENGINEERING 5.2).
  4. 이 모듈은 파일을 읽기만 한다. DB·디스크에 아무것도 쓰지 않고, 실패는 모두 DomainError(기본 400)로 올린다.
     PyAV 가 낸 예외 문구는 화면에 내보내지 않는다(경로·내부 정보가 섞일 수 있어 from None 으로 끊는다).

주요 공개 함수·상수:
    probe(path)               - 업로드 판정 + 길이(초, float)
    require_audio_track(path) - 추론 직전 오디오 트랙 재확인
    is_audio_only(name)       - 확장자로 음성 파일인지 판정(MP4 렌더 제외 기준)
    MIME_BY_SUFFIX            - 지원 확장자와 재생용 MIME 의 단일 출처
    NO_AUDIO_MESSAGE, AUDIO_RENDER_MESSAGE, LOCAL_FILE_ONLY - 다른 모듈이 함께 쓰는 문구·옵션

의존:
    av(PyAV)    - 컨테이너 열기. 테스트가 backend.app.media_probe.av.open 을 patch 한다.
    file_safety - regular_media_file (링크·특수 파일 거부)
    errors      - DomainError (화면용 한글 문구 + HTTP 상태, 기본 400)
  이 모듈을 쓰는 곳: upload_routes(probe·MIME_BY_SUFFIX → EXTENSIONS), worker(require_audio_track),
      waveforms(LOCAL_FILE_ONLY·NO_AUDIO_MESSAGE), video_routes(MIME_BY_SUFFIX 를 VIDEO_MIME_TYPES 로),
      reset_jobs(MIME_BY_SUFFIX → VIDEO_SUFFIXES), store·batch_download(is_audio_only·AUDIO_RENDER_MESSAGE)
"""
import math                 # isfinite: 길이가 무한·NaN 인지 검사
from pathlib import Path    # 확장자(suffix) 추출

# PyAV: FFmpeg 라이브러리(libavformat 등)의 파이썬 바인딩. 별도 ffmpeg 실행 파일 없이 컨테이너를 연다.
import av

from .errors import DomainError                  # 화면에 그대로 보이는 검증 오류
from .file_safety import regular_media_file      # 링크·특수 파일이 아닌 일반 파일인지 확인

# 오디오 스트림이 하나도 없을 때 화면에 그대로 보이는 문구(글자를 바꾸지 않는다).
# probe·require_audio_track 은 400, waveforms.decode_levels 는 같은 문구를 422 로 쓴다.
NO_AUDIO_MESSAGE = (
    '오디오 트랙이 없는 영상입니다. 자막을 만들려면 음성이 포함된 파일이 필요합니다. '
    "다운로드한 영상은 '영상+오디오'로 다시 받아주세요."
)

# av.open 의 options 로 넘기는 FFmpeg 옵션. 로컬 파일 프로토콜만 허용한다(원칙 2).
# 막는 결함: 컨테이너 안의 참조(재생 목록·concat·네트워크 주소)를 따라가 다른 파일이나 외부 주소를 여는 것.
LOCAL_FILE_ONLY = {'protocol_whitelist': 'file'}

# 등록을 받는 확장자 → 원본 재생에 쓰는 MIME. 지원 확장자의 단일 출처다(upload_routes.EXTENSIONS,
# reset_jobs.VIDEO_SUFFIXES, video_routes.VIDEO_MIME_TYPES 가 여기서 온다. 화면 accept 는 test_media_probe 가 맞춘다).
MIME_BY_SUFFIX = {
    '.mp4':  'video/mp4',
    '.mov':  'video/quicktime',
    '.mkv':  'video/x-matroska',
    '.avi':  'video/x-msvideo',
    '.webm': 'video/webm',
    '.wmv':  'video/x-ms-wmv',    # Chrome 은 재생하지 못한다(화면이 재생 불가 안내를 띄움)
    '.mp3':  'audio/mpeg',        # 음성 파일도 화면의 <video> 가 그대로 재생한다
    '.m4a':  'audio/mp4',
    '.wav':  'audio/wav',
    '.flac': 'audio/flac',
    '.ogg':  'audio/ogg',
}
# 영상 스트림 없이 받는 음성 파일 확장자. 화면이 없으므로 자막 입힌 MP4 는 만들지 않는다(store.public_job 의 audio_only).
AUDIO_SUFFIXES = {suffix for suffix, mime in MIME_BY_SUFFIX.items() if mime.startswith('audio/')}
# 확장자 → 여는 데 쓸 demuxer(FFmpeg 입력 형식 이름). av.open(format=...) 으로 강제한다.
# 왜: 형식을 내용으로 추측하게 두면 확장자를 속인 파일이 다른 demuxer 로 열린다(원칙 1).
# .m4a 는 MP4 계열 컨테이너라 mov, .webm 은 matroska demuxer 가 함께 읽고, .wmv 는 ASF 컨테이너다.
DEMUXER_BY_SUFFIX = {'.mp4': 'mov', '.mov': 'mov', '.mkv': 'matroska', '.webm': 'matroska', '.avi': 'avi',
                     '.wmv': 'asf', '.mp3': 'mp3', '.m4a': 'mov', '.wav': 'wav', '.flac': 'flac', '.ogg': 'ogg'}
# 확장자 → 허용하는 실제 컨테이너 이름(PyAV format.name 은 'mov,mp4,m4a,...' 처럼 쉼표로 이어져 온다)
# probe 는 format.name 을 쉼표로 나눈 집합과 아래 집합의 교집합이 비면 거부한다.
# 같은 계열(mov 계열, matroska 계열) 안에서는 확장자가 달라도 받는다(.mp4 로 저장된 mov 등).
_MOV_FAMILY = {'mov', 'mp4', 'm4a', '3gp', '3g2', 'mj2'}
_MATROSKA_FAMILY = {'matroska', 'webm'}
CONTAINERS_BY_SUFFIX = {'.mp4': _MOV_FAMILY, '.mov': _MOV_FAMILY,
                        '.mkv': _MATROSKA_FAMILY, '.webm': _MATROSKA_FAMILY, '.avi': {'avi'}, '.wmv': {'asf'},
                        '.mp3': {'mp3'}, '.m4a': _MOV_FAMILY, '.wav': {'wav'}, '.flac': {'flac'}, '.ogg': {'ogg'}}


# 음성 파일에 MP4 렌더를 요청했을 때의 문구. Store.create_render 가 409 로, batch_download 가 제외 사유로 쓴다.
AUDIO_RENDER_MESSAGE = '음성 파일은 화면이 없어 자막 입힌 MP4를 만들 수 없습니다.'


def is_audio_only(name):
    """등록 이름의 확장자로 음성 파일인지 본다(등록 때 probe 가 같은 기준으로 영상 스트림 요구를 뺐다).

    호출: store(화면용 작업 사전의 audio_only, MP4 렌더 요청 거절), batch_download(MP4 일괄 다운로드 제외)
    입력: name - jobs.name(원본 파일명). 파일을 열지 않으므로 경로가 없어도 된다.
    출력: bool. 확장자는 대소문자를 구분하지 않는다.
    """
    return Path(name).suffix.lower() in AUDIO_SUFFIXES


def _packet_end(container):
    """첫 오디오 스트림의 마지막 패킷 끝 시각(초). 디코딩 없이 패킷 머리만 읽는다(10분 MP3 약 40ms).

    왜: 음성 파일 머리의 길이는 추정일 수 있다. Xing 헤더 없는 VBR MP3 는 첫 프레임 비트레이트로 계산해
        실제 60초를 54초로 적었고, 그 뒤 자막이 길이 검사(subtitle_results)에 걸려 저장되지 않았다.
    호출: probe (음성 확장자일 때만. _require_audio 뒤라 audio[0] 이 반드시 있다)
    출력: 초(float). 시각(pts)이 있는 패킷이 하나도 없으면 0 → probe 가 컨테이너 길이로 넘어간다.
    주의: 컨테이너를 끝까지 demux 하므로 읽기 위치가 끝으로 간다. probe 는 이 뒤에 머리 정보만 읽는다.
    """
    stream = container.streams.audio[0]
    end = None
    for packet in container.demux(stream):
        # 끝 시각 = pts + duration(스트림 time_base 단위). 패킷이 시각 순서가 아닐 수 있어 최댓값을 남긴다.
        # pts 가 없는 패킷(demux 끝의 빈 패킷 등)은 건너뛴다.
        if packet.pts is not None:
            end = max(end or packet.pts, packet.pts + (packet.duration or 0))
    # 스트림 시작 시각을 빼서 길이로 바꾸고, time_base 를 곱해 초로 만든다.
    return float((end - (stream.start_time or 0)) * stream.time_base) if end is not None else 0


def _require_audio(container):
    """열린 컨테이너에 오디오 스트림이 없으면 NO_AUDIO_MESSAGE 로 거부한다.

    호출: probe, require_audio_track (두 곳이 같은 문구·같은 기준을 쓰게 하는 공통 검사)
    주의: 스트림 목록만 본다. 무음이거나 디코딩이 깨진 트랙은 통과한다(원칙 3).
    """
    if not container.streams.audio:
        raise DomainError(NO_AUDIO_MESSAGE)


def require_audio_track(path):
    """예전에 등록된 영상도 모델을 불러오기 전에 오디오 트랙을 다시 확인한다.

    호출: Worker._process_job (모델 로딩 전). 테스트는 backend.app.worker.require_audio_track 을 patch 한다.
    입력: path - jobs.path(업로드 저장 경로)
    출력: 없음. 통과하면 그냥 돌아온다.
    실패: 트랙 없음 → NO_AUDIO_MESSAGE, 열 수 없음 → 파일 손상·권한 안내, 링크·특수 파일 → regular_media_file 의 오류
    왜: 등록 뒤 파일이 바뀌었거나 사라졌으면 모델을 불러오기 전에 그 영상만 실패로 끝내기 위해서다.
    주의: probe 와 달리 demuxer 를 강제하지 않는다(확장자·컨테이너 대조는 등록 때 probe 가 한다).
    """
    path = regular_media_file(path)
    try:
        # with 블록을 나가면 컨테이너가 닫혀 파일 핸들을 놓는다(뒤이은 추론이 같은 파일을 다시 연다).
        with av.open(str(path), options=LOCAL_FILE_ONLY) as container:
            _require_audio(container)
    except DomainError:
        raise
    except Exception:
        raise DomainError('영상의 오디오 정보를 읽을 수 없습니다. 파일 손상·접근 권한을 확인해주세요.') from None


def probe(path):
    """업로드한 영상·음성 파일이 지원 형식인지 확인하고 길이(초, float)를 돌려준다.

    호출: upload_routes 의 POST /api/uploads (파일을 저장한 직후, 파일마다 한 번).
          테스트가 patch.object(upload_routes, 'probe') 로 바꿔 끼운다.
    입력: path - 방금 저장한 업로드 파일 경로(uploads/<묶음 ID>/<작업 ID>/<원본 파일명>)
    출력: 길이(초, float, 0 보다 크고 유한). 라우트가 jobs.duration 으로 등록한다.
    스트림: 영상 확장자는 영상 스트림이 있어야 하고, 음성 확장자(AUDIO_SUFFIXES)는 오디오만 있으면 된다.
    길이: 음성 파일은 패킷 끝 시각(_packet_end)을 먼저 쓴다. 영상 파일과 패킷 시각이 없는 음성 파일은 컨테이너 길이,
          없으면 첫 영상 스트림(음성 파일은 첫 오디오 스트림) 길이를 쓴다. 0 이하·무한이면 거부한다.
    실패: 모두 DomainError(400). 라우트가 그 파일만 rejected 에 넣고 저장한 파일을 지운다(다른 파일은 계속 받는다).
    """
    try:
        # 1) 확장자로 demuxer 를 고른다. 표에 없는 확장자는 열어 보지도 않는다.
        suffix = Path(path).suffix.lower()
        demuxer = DEMUXER_BY_SUFFIX.get(suffix)
        if not demuxer:
            raise DomainError('지원하지 않는 영상 확장자입니다.')
        with av.open(str(path), format=demuxer, options=LOCAL_FILE_ONLY) as container:
            # 2) 실제 컨테이너 이름이 확장자 계열에 드는지 본다(확장자만 바꾼 파일을 거른다).
            if not set(container.format.name.split(',')) & CONTAINERS_BY_SUFFIX.get(suffix, set()):
                raise DomainError('확장자와 실제 영상 컨테이너가 일치하지 않습니다.')
            # 3) 스트림 구성: 영상 확장자인데 영상 스트림이 없으면 음성 확장자로 올리라고 안내한다.
            if not container.streams.video and suffix not in AUDIO_SUFFIXES:
                raise DomainError('영상 스트림이 없는 파일입니다. 소리만 든 파일은 MP3·M4A 등 음성 확장자로 올려주세요.')
            _require_audio(container)
            # 4) 길이: 믿을 만한 값부터 차례로 시도한다. 앞 단계가 0 이하일 때만 다음으로 넘어간다.
            #    4-1) 음성 파일은 패킷 끝 시각(머리의 추정 길이를 믿지 않는다)
            duration = _packet_end(container) if suffix in AUDIO_SUFFIXES else 0
            #    4-2) 컨테이너 길이. container.duration 은 av.time_base(마이크로초) 단위 정수라 나눠서 초로 바꾼다.
            if duration <= 0:
                duration = container.duration / av.time_base if container.duration else 0
            #    4-3) 첫 스트림 길이(스트림 time_base 단위). 영상 스트림이 있으면 그것을, 없으면 오디오를 쓴다.
            if duration <= 0:
                stream = (container.streams.video or container.streams.audio)[0]
                duration = float(stream.duration * stream.time_base) if stream.duration else 0
            # 길이를 모르면 진행률·자막 시각 검사를 할 수 없으므로 등록하지 않는다.
            if not math.isfinite(duration) or duration <= 0:
                raise DomainError('영상 길이를 확인할 수 없습니다.')
            return duration
    except DomainError:
        raise
    except Exception:
        # 손상 파일·demuxer 불일치로 PyAV 가 낸 예외. 원인 문구는 감추고 한 가지 안내로 바꾼다.
        raise DomainError('지원하지 않는 컨테이너이거나 손상된 영상입니다.') from None
