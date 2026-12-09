"""
checkpoints.py - 음성 인식을 "확정된 디코딩 창" 단위로 저장해, 중단된 작업을 같은 자리에서 이어 인식한다.

전체 흐름에서의 위치:
  Worker._process_job → checkpoint_manager(...).open() → transcribe() → 원본 인식 결과 → store.complete
  → cleanup_completed() (자막이 DB 에 저장된 뒤 audio.npy 삭제)
  upload_routes 의 재시작(POST /api/batches/{id}/restart)·재시도(POST /api/videos/{id}/retry) 라우트도
  open() 으로 체크포인트가 유효한지 먼저 확인한다. 쓸 수 없으면 화면이 '처음부터' 확인을 받는다.
  저장 위치: DB inference_checkpoints(job_id·content JSON·digest) + data/checkpoints/<job_id>/audio.npy
  화면에 나타나는 것: 처리 중 진행률(jobs.processed·progress)과 실시간 미리보기 글(phase 의 heard).

핵심 원칙:
  1. 저장하는 것은 "확정된 창"까지의 결과뿐이다. 디코딩 중인 창의 결과는 저장하지 않고, 재개하면 그 창을 다시 인식한다.
  2. 조건이 하나라도 다르면 이어 하지 않는다(identity). 조용히 섞어 쓰지 않고 409 로 알려 사용자가 '처음부터'를 고르게 한다.
  3. 읽을 때마다 검증한다. DB 내용의 해시(digest), 필드 형식, audio.npy 의 해시가 맞아야 쓴다.
  4. 체크포인트는 처리 중인 작업에만 쓴다(write 가 jobs.state 를 같은 트랜잭션에서 확인한다).

재개 원리("확정 디코딩 창"):
  1. 처음 시작할 때 원본을 16kHz 로 디코딩하고 VAD 로 음성 구간만 이어 붙인 '압축 음성'을 audio.npy 로 저장한다.
  2. faster-whisper 는 압축 음성 위에서 30초 특징 창을 하나씩 디코딩한다. segment.seek 는 그 창의 시작 위치다.
  3. 새 seek 가 나타나면 바로 앞 창의 결과가 모두 반환된 것이 확실하다. 그때 앞 창 결과(raw)와
     다음 창에 넘길 prompt 를 저장하고, cursor 를 새 seek(압축 음성의 샘플 위치)로 옮긴다.
  4. 재개할 때는 audio.npy[cursor:] 부터 다시 디코딩하고 저장된 prompt 로 문맥을 잇는다.
  cursor 는 압축 음성 위의 디코더 seek 이며, 절대로 자막의 끝 시각이 아니다.
  (자막 끝 시각으로 재개하면 창 경계가 달라져 앞뒤 결과가 겹치거나 빠진다.)
  압축 음성의 시각은 chunks(VAD 구간 표)로 원본 영상 시각으로 되돌린다.

payload(DB content JSON) 필드:
  version            1 (형식이 다르면 손상으로 본다)
  identity           입력 파일 해시·모델 파일·라이브러리 버전·옵션·분할/prompt 정책. 하나라도 다르면 재개 거부
  status             initialized(음성 준비 전) → prepared(audio.npy 저장됨) → eof(인식 끝)
  cursor             다음에 디코딩할 압축 음성 샘플 위치(int)
  samples            압축 음성 전체 샘플 수(prepared 이후)
  raw                확정된 원본 인식 결과 [{'start': 초, 'end': 초, 'text', 'words'?}] (원본 영상 시각)
  prompt             다음 창에 넘길 텍스트 토큰 ID 목록(int)
  original_boundary  cursor 에 해당하는 원본 영상 시각(초)
  chunks             VAD 구간 [{'start': 샘플, 'end': 샘플}] (겹치지 않고 증가)
  audio_sha256       audio.npy 의 SHA-256 (바꿔치기·손상 검사)

단위 정리(섞어 쓰면 재개 위치가 틀어진다):
  샘플        cursor·samples·chunks 의 start/end. 16kHz 기준 정수(1초 = 16000)
  압축 시각   압축 음성 위의 초. segment.start/end 에 offset(= cursor / 16000)을 더한 값
  원본 시각   원본 영상 위의 초. raw 의 start/end, original_boundary, jobs.processed

주요 공개 이름:
  checkpoint_manager(store, settings, job)  관리자를 만든다(Worker·upload_routes 가 이 이름으로 부른다)
  Checkpoints.open()               체크포인트를 열고 identity·음성 파일을 검증한다(create=True 면 새로 만든다)
  Checkpoints.transcribe()         cursor 부터 인식하고 창마다 저장한다
  Checkpoints.read() / write()     payload 를 DB 에서 읽고(검증 포함) 쓴다
  Checkpoints.cleanup_completed()  끝난 작업의 audio.npy·임시 파일을 지운다
  RESTART_REQUIRED                 '처음부터' 확인이 필요한 거절의 오류 코드

의존:
  모듈 수준 import
    config            - REQUIRED_MODEL_FILES, VOCABULARY_FILES (identity 에 넣는 모델 파일 목록)
    errors            - DomainError (409 거절과 RESTART_REQUIRED 코드를 응답으로 싣는다)
    file_safety       - ATOMIC_TEMP_NAME, atomic_write_bytes, is_link, safe_directory, sha256_file
    json_text         - canonical_json (digest 를 안정적으로 만들기 위한 고정 JSON)
  함수 안에서 늦게 import
    file_safety       - regular_media_file (identity)
    recognition_model - PROMPT_POLICY, subtitle_reflow - POLICY (identity 에 넣는 정책 이름)
    numpy             - 압축 음성 배열 저장·메모리 매핑(prepare)
    faster_whisper    - decode_audio·VadOptions·collect_chunks·get_speech_timestamps (prepare),
                        SpeechTimestampsMap·restore_speech_timestamps (transcribe)
  쓰는 곳: worker(Worker._process_job 이 open·transcribe·read·cleanup_completed),
      upload_routes(재시작·재시도 라우트가 open(create=False) 과 RESTART_REQUIRED. 둘 다 함수 안에서 import),
      체크포인트 테스트들
  같은 data/checkpoints 폴더를 waveforms 도 쓴다(파형 캐시. 이 모듈은 그 파일을 건드리지 않는다).
"""
# 표준 라이브러리: copy(raw·segment 깊은 복사), hashlib(digest SHA-256), json(content 읽기),
# logging(창 경계 경고), math(유한한 수 검사), importlib.metadata.version(faster-whisper·CTranslate2 버전을 identity 에)
import copy
import hashlib
import json
import logging
import math
from importlib.metadata import version

from .config import REQUIRED_MODEL_FILES, VOCABULARY_FILES   # Whisper 모델 폴더에 있어야 하는 파일 이름들
from .errors import DomainError                             # 화면용 오류(문구·HTTP 상태·오류 코드)
# 테스트가 backend.app.checkpoints.safe_directory·sha256_file 을 patch 하므로 모듈 이름으로 조회한다.
from .file_safety import ATOMIC_TEMP_NAME, atomic_write_bytes, is_link, safe_directory, sha256_file
from .json_text import canonical_json                       # 키 정렬·고정 형식 JSON(같은 값 → 같은 문자열)

# ---------------------------------------------------------------------------
# 상수
# ---------------------------------------------------------------------------

SAMPLE_RATE = 16000               # Whisper 입력 표준 샘플레이트(Hz)
# payload 형식 번호. read 가 저장된 version 과 비교해 다르면 손상(409)으로 본다. 필드 구성을 바꾸면 올린다.
PAYLOAD_VERSION = 1
AUDIO_FILE = 'audio.npy'          # VAD 로 압축한 음성(float32, 1차원)
# 부동소수 오차로 생기는 아주 작은 겹침·경계 넘김을 봐주는 폭. 경험적 값.
TIME_TOLERANCE = .001             # 시각 비교 허용 오차(초)
RESET_PROMPT_TEMPERATURE = .5     # 이보다 높은 temperature 로 나온 창 뒤에는 prompt 를 버린다(faster-whisper 와 같은 규칙)
# identity 에 크기·수정 시각을 넣는 모델 파일. 바뀌면 같은 모델이라도 재개하지 않는다.
#   model.bin, config.json, tokenizer.json, vocabulary.json, vocabulary.txt 중 실제로 있는 파일만 들어간다.
MODEL_FILES = (*REQUIRED_MODEL_FILES, *VOCABULARY_FILES)

# 이어 할 수 없어 '처음부터' 확인이 필요한 거절의 오류 코드. DomainError 의 code 로 실려 응답 JSON 의 'code' 가 된다.
# 화면(frontend/app.js 의 postAllowingRestart. queue-view.js·generation-controls.js 가 부른다)이 이 코드로 확인 창을 띄우고,
# 사용자가 동의하면 allow_from_beginning=true 로 다시 요청한다.
RESTART_REQUIRED = 'CHECKPOINT_RESTART_REQUIRED'
# read 가 형식·해시 오류를 만났을 때 화면에 보이는 문구(원인 종류는 구분해 알리지 않는다).
CORRUPTED = '체크포인트가 손상되었습니다. 처음부터 재시작하려면 명시적으로 확인해주세요.'


# ---------------------------------------------------------------------------
# 공개 함수
# ---------------------------------------------------------------------------

def checkpoint_manager(store, settings, job):
    """체크포인트 관리자를 만든다.

    worker·upload_routes 가 이 이름으로 호출하고 테스트가 이 이름을 바꿔 끼운다(patch 이음새).
    Checkpoints 도 호출 시점에 이름으로 찾으므로 테스트가 Checkpoints 를 patch 할 수 있다.
    입력: store - Store, settings - Settings(data 폴더·model_path 를 쓴다)
          job - 영상 사전. model 이 'cohere' 면 Cohere 용 관리자를 준다(관리자는 영상마다 새로 만든다).
    출력: Checkpoints(turbo) 또는 cohere_asr.CohereCheckpoints(cohere) 객체. 만드는 것만으로는 DB·파일을 건드리지 않는다.
    주의: 호출자는 `from .checkpoints import checkpoint_manager` 를 함수 안에서 한다(호출 시점 import).
          모듈 머리에서 import 하면 테스트의 patch('backend.app.checkpoints.checkpoint_manager') 가 통하지 않는다.
          엔진은 모델 id 로 고른다(모델 객체의 모양으로 가리지 않는다).
    """
    if job and job.get('model') == 'cohere':
        # cohere_asr 가 이 모듈의 Checkpoints 를 상속하므로 순환 import 를 피해 호출 시점에 가져온다.
        from .cohere_asr import CohereCheckpoints
        return CohereCheckpoints(store, settings)
    return Checkpoints(store, settings)


# ---------------------------------------------------------------------------
# Checkpoints
# ---------------------------------------------------------------------------

class Checkpoints:
    """영상 하나의 재개 체크포인트를 열고·쓰고·검증하고·정리한다.

    상태를 갖지 않는다. payload 는 메서드 사이에 인자로 오가고, 저장은 DB(write)와 audio.npy(prepare) 두 곳이다.
    보통의 호출 순서: open(create=True) → transcribe(payload=...) → (store.complete) → cleanup_completed
    재시작·재시도 라우트는 open(create=False) 만 불러 "이어 할 수 있는가"를 확인한다.
    스레드: transcribe·prepare·write 는 Worker 스레드에서, 라우트의 open 은 API 스레드에서 돈다.
            DB 연결은 호출마다 store.connection() 으로 새로 연다.
    """

    def __init__(self, store, settings):
        """store - Store(DB 연결·update_job), settings - Settings. root 는 data/checkpoints 폴더(Path)다.

        root 폴더는 여기서 만들지 않는다. prepare 가 영상별 하위 폴더를 만들 때 함께 생긴다.
        같은 폴더를 파형 저장(waveforms)도 쓴다(waveform-<SHA-256>.npy. cleanup_completed 는 그 파일을 지우지 않는다).
        """
        self.store = store
        self.settings = settings
        self.root = settings.data / 'checkpoints'

    # -----------------------------------------------------------------------
    # 신원·읽기·쓰기
    # -----------------------------------------------------------------------

    def identity(self, job, options):
        """이 체크포인트를 이어 써도 되는 조건 묶음. 저장된 identity 와 하나라도 다르면 재개를 거부한다.

        포함: 원본 파일 SHA-256·크기, 모델 이름·revision·파일 크기·수정 시각,
              faster-whisper·CTranslate2 버전, 추론 옵션, 분할 방식·간격, prompt·분할 정책 이름
        경로는 넣지 않는다. 같은 파일인지는 SHA-256·크기로 확인한다.
        막는 결함: 작업 폴더를 옮기면 relocate_media 가 영상 경로를 고치는데, identity 에 경로가 있으면
                   경로가 다르다는 이유로 이어 하기를 거부해 처음부터 다시 인식해야 했다.
        호출: open (열 때마다 지금 조건으로 다시 계산해 저장된 것과 통째로 비교한다)
        입력: job - Store.job() 의 영상 사전(id·batch_id·path·model·model_repo·model_revision·
                    segmentation_mode·interval_seconds 를 쓴다)
              options - Worker.inference_options(job) 의 추론 옵션 dict
        출력: JSON 으로 저장할 수 있는 dict(값은 문자열·숫자·목록·dict 뿐)
        실패: 원본 영상이 링크·없음·권한 문제면 regular_media_file 의 DomainError(409·404·503),
              일반 파일이 아니면 409
        주의: 원본 영상 전체를 읽어 SHA-256 을 계산하므로 큰 영상은 시간이 걸린다. transcribe 가 payload 를
              받아 쓰는 것은 이 계산을 두 번 하지 않기 위해서다.
              모델 파일은 내용 해시가 아니라 크기·수정 시각(ns)으로 본다. 모델 폴더가 없으면 model_files 는 빈 dict 다.
              장치(CPU·GPU)와 compute_type 은 넣지 않는다(ENGINEERING 5.5).
        """
        # 정책 이름은 호출 시점에 import 한다(recognition_model·subtitle_reflow 를 이 모듈 import 때 끌어오지 않는다).
        # regular_media_file 도 호출 시점에 file_safety 에서 찾는다.
        from .file_safety import regular_media_file
        from .recognition_model import PROMPT_POLICY
        from .subtitle_reflow import POLICY
        source = regular_media_file(job['path'])
        if not source.is_file():
            raise DomainError('원본 입력 영상이 없습니다. 체크포인트 재개를 중단했습니다.', 409)
        # 모델 폴더의 파일별 [크기(바이트), 수정 시각(ns)]. 같은 저장소라도 파일을 다시 받았으면 달라진다.
        model = self.settings.model_path(job['model'], job.get('model_repo'))
        files = {}
        if model:
            for name in MODEL_FILES:
                path = model / name
                if path.is_file():
                    stat = path.stat()
                    files[name] = [stat.st_size, stat.st_mtime_ns]
        # model 은 작업에 기록된 저장소 이름(model_repo)이고, 그 키가 없는 job 이면 모델 ID(job['model'])를 쓴다.
        # segmentation 은 [분할 방식, 간격(초) 또는 None] 이다. 분할 방식이 달라도 이어 하지 않는다.
        return dict(job_id=job['id'], batch_id=job['batch_id'], source_sha256=sha256_file(source),
                    source_size=source.stat().st_size,
                    model=job.get('model_repo', job['model']), model_revision=job.get('model_revision'),
                    model_files=files, faster_whisper=version('faster-whisper'),
                    ctranslate2=version('ctranslate2'),
                    options=options, segmentation=[job.get('segmentation_mode'), job['interval_seconds']],
                    prompt_policy=PROMPT_POLICY, segmentation_policy=POLICY)

    def read(self, job_id):
        """저장된 payload 를 읽고 검증한다. 없으면 None, 형식이 하나라도 어긋나면 409(손상)를 던진다.

        검사: digest 일치·version, status·cursor·prompt·original_boundary 형식, identity 의 job_id,
              chunks 가 겹치지 않고 증가, prepared 이후 cursor ≤ samples, raw 의 순서·내용(validate_raw)
        호출: open, Worker._process_job(GPU 실패 뒤 CPU 로 다시 인식할 때 최신 payload 를 읽는다), 테스트
        입력: job_id - 영상 ID
        출력: payload dict(모듈 머리의 필드 표) 또는 None
        실패: DomainError(CORRUPTED, 409, RESTART_REQUIRED). 어떤 검사에서 걸렸는지는 밖으로 알리지 않는다.
        주의: 여기서는 identity 가 지금 조건과 같은지, audio.npy 가 온전한지는 보지 않는다(open 이 본다).
              type(x) is not int 로 비교하는 것은 bool(True·False)을 정수로 받아들이지 않기 위해서다.
        """
        with self.store.connection() as db:
            row = db.execute('SELECT content,digest FROM inference_checkpoints WHERE job_id=?',
                             (job_id,)).fetchone()
        if not row:
            return None
        try:
            # 1) 무결성: 저장된 문자열 그대로의 SHA-256 이 digest 와 같아야 한다(DB 를 직접 고쳤거나 깨진 경우).
            payload = json.loads(row['content'])
            if (hashlib.sha256(row['content'].encode('utf-8')).hexdigest() != row['digest']
                    or payload['version'] != PAYLOAD_VERSION):
                raise ValueError('checksum/version')
            # 2) 필드 형식: status 는 세 값 중 하나, cursor 는 0 이상 정수, 이 영상의 체크포인트,
            #    raw·prompt 는 목록, prompt 는 정수 토큰 ID 뿐, original_boundary 는 0 이상의 유한한 수.
            if (payload['status'] not in ('initialized', 'prepared', 'eof')
                    or type(payload['cursor']) is not int or payload['cursor'] < 0
                    or payload['identity']['job_id'] != job_id
                    or not isinstance(payload['raw'], list) or not isinstance(payload['prompt'], list)
                    or any(type(token) is not int for token in payload['prompt'])
                    or not math.isfinite(payload['original_boundary']) or payload['original_boundary'] < 0):
                raise ValueError('shape')
            # 3) VAD 구간 표: 각 구간은 start < end 이고, 앞 구간의 end 이후에서 시작해야 한다(샘플 단위 정수).
            end = 0
            for chunk in payload['chunks']:
                if (type(chunk['start']) is not int or type(chunk['end']) is not int
                        or not end <= chunk['start'] < chunk['end']):
                    raise ValueError('chunks')
                end = chunk['end']
            # 4) 음성이 준비된 뒤(prepared·eof)에는 cursor 가 압축 음성 길이(samples)를 넘을 수 없다.
            #    initialized 에는 samples 키가 아직 없어 이 검사를 건너뛴다.
            if payload['status'] != 'initialized' and not 0 <= payload['cursor'] <= payload['samples']:
                raise ValueError('cursor')
            # 5) 확정 결과(raw)의 내용·순서. 어긋나면 DomainError 가 나고 아래에서 손상으로 바뀐다.
            self.validate_raw(payload['raw'])
            return payload
        # 위 ValueError 의 문구('checksum/version' 등)는 어디서 걸렸는지 코드에서 구분하기 위한 표시일 뿐이고
        # 화면·로그로 나가지 않는다. 키가 없으면 KeyError, 타입이 틀리면 TypeError 가 난다.
        # W19: text 가 문자열이 아니면 AttributeError 가 난다 — 이것도 손상(409)이다
        # (W19 는 docs/WHITE_BOX_TEST_PLAN.md 의 항목 번호다.)
        except (ValueError, KeyError, TypeError, AttributeError, DomainError):
            raise DomainError(CORRUPTED, 409, RESTART_REQUIRED) from None

    def write(self, job_id, payload):
        """payload 를 저장한다. 작업이 처리 중(processing·stop_requested)일 때만 쓴다.

        주의: BEGIN IMMEDIATE 로 상태 확인과 쓰기를 한 트랜잭션에 묶어, 초기화·정지와 경합해도
              끝난 작업에 체크포인트가 다시 생기지 않게 한다.
        호출: open(새로 만들 때), prepare(음성 준비 뒤), _save_window(창마다), transcribe(eof)
        입력: job_id - 영상 ID, payload - 저장할 dict 전체(부분 갱신이 아니라 통째로 바꾼다)
        부작용: inference_checkpoints 에 행을 넣거나(처음) content·digest 를 바꾼다(영상당 한 행).
        실패: 영상이 없거나 processing·stop_requested 가 아니면 DomainError 409.
              payload 에 NaN·무한대가 있으면 canonical_json 이 ValueError 를 낸다.
        digest: 저장하는 JSON 문자열의 SHA-256. read 가 같은 문자열로 다시 계산해 비교한다.
                canonical_json 은 키를 정렬하므로 같은 payload 는 언제나 같은 문자열·같은 digest 가 된다.
        """
        raw = canonical_json(payload)
        with self.store.connection() as db:
            # 쓰기 잠금을 먼저 잡은 뒤 상태를 읽는다. 읽고 나서 쓰기 전에 다른 연결이 상태를 바꾸지 못한다.
            db.execute('BEGIN IMMEDIATE')
            job = db.execute('SELECT state FROM jobs WHERE id=?', (job_id,)).fetchone()
            if not job or job['state'] not in ('processing', 'stop_requested'):
                raise DomainError('현재 작업 상태에서는 체크포인트를 기록할 수 없습니다.', 409)
            # 열 순서는 (job_id, content, digest). 이미 행이 있으면(job_id 가 기본 키) content·digest 만 바꾼다.
            db.execute('INSERT INTO inference_checkpoints VALUES (?,?,?) ON CONFLICT(job_id) '
                       'DO UPDATE SET content=excluded.content,digest=excluded.digest',
                       (job_id, raw, hashlib.sha256(raw.encode('utf-8')).hexdigest()))

    def open(self, job, options, create=False):
        """체크포인트를 열어 payload 를 돌려준다. create=True 면 없을 때 새로 만든다.

        거부(409): 체크포인트 없음(create=False), identity 불일치, audio.npy 없음·링크·해시 불일치.
                   화면은 오류 코드 RESTART_REQUIRED 로 '처음부터 재시작' 확인을 받는다.
        호출: Worker._process_job(create=True. 처음이면 만들고, 있으면 이어 한다),
              upload_routes 의 재시작·재시도 라우트(create=False. 이어 할 수 있는지만 확인),
              transcribe(payload 를 받지 못했을 때)
        입력: job - 영상 사전, options - 추론 옵션(identity 에 들어간다), create - 없을 때 새로 만들지
        출력: 검증된 payload dict. 새로 만든 것은 status='initialized'·cursor=0 이고 DB 에 이미 저장된 상태다.
        부작용: create=True 이고 체크포인트가 없을 때만 DB 에 쓴다(write 의 상태 조건을 따른다).
        주의: 열 때마다 원본 영상 전체(identity)와, 음성이 준비된 뒤라면 audio.npy 전체의 SHA-256 을 계산한다.
              읽기 단계의 손상(read 의 409)도 같은 RESTART_REQUIRED 코드로 올라간다.
        """
        # 1) 지금 조건의 identity 와 저장된 payload 를 구한다.
        identity = self.identity(job, options)
        payload = self.read(job['id'])
        # 2) 없음: 만들거나(create) 거절한다.  3) 있음: identity 가 통째로 같아야 한다(dict 비교).
        if payload is None:
            if not create:
                raise DomainError('이어하기 체크포인트가 없습니다. 처음부터 재시작하려면 명시적으로 확인해주세요.', 409, RESTART_REQUIRED)
            payload = dict(version=PAYLOAD_VERSION, identity=identity, status='initialized', cursor=0,
                           raw=[], prompt=[], original_boundary=0, chunks=[], audio_sha256=None)
            self.write(job['id'], payload)
        elif payload['identity'] != identity:
            raise DomainError('입력 파일·모델·추론 설정이 체크포인트와 다릅니다. 처음부터 재시작하려면 명시적으로 확인해주세요.', 409, RESTART_REQUIRED)
        # 4) 음성이 준비된 체크포인트(prepared·eof)는 audio.npy 가 있어야 하고, 링크가 아니며, 해시가 같아야 한다.
        #    cursor 는 이 파일 위의 위치이므로 파일이 바뀌면 cursor 가 뜻을 잃는다.
        if payload['status'] != 'initialized':
            path = safe_directory(self.root, job['id']) / AUDIO_FILE
            if is_link(path) or not path.is_file() or sha256_file(path) != payload['audio_sha256']:
                raise DomainError('체크포인트 음성 파일이 손상되거나 없습니다. 처음부터 재시작하려면 명시적으로 확인해주세요.', 409, RESTART_REQUIRED)
        return payload

    # -----------------------------------------------------------------------
    # 음성 준비·정리
    # -----------------------------------------------------------------------

    def prepare(self, job, payload):
        """압축 음성(audio.npy)을 준비해 메모리 매핑으로 돌려준다.

        initialized 이면: 16kHz 디코딩 → VAD 음성 구간(chunks) → 이어 붙이기 → audio.npy 원자적 저장
                          → status='prepared'·chunks·samples·audio_sha256 기록
        prepared·eof 이면: 디코딩하지 않고 저장된 audio.npy 를 그대로 연다(재개가 빠른 이유).
        호출: transcribe (Worker 스레드)
        입력: job - 영상 사전(id·path), payload - open 이 돌려준 dict. initialized 이면 이 dict 를 제자리에서 고친다.
        출력: numpy 메모리 매핑 배열(float32, 1차원, 16kHz). 파일 전체를 메모리에 올리지 않는다.
        부작용: data/checkpoints/<job_id>/ 폴더 생성, audio.npy 생성, DB 의 payload 갱신.
        왜 VAD 를 여기서 하는가: 음성 구간만 이어 붙인 음성을 한 번 저장해 두면 재개할 때 cursor 가 같은 음성 위의
            같은 위치를 가리킨다. 그래서 transcribe 는 모델에 vad_filter=False 로 넘긴다.
        주의: 원본 음성 전체를 16kHz float32 로 메모리에 올린다(영상 길이에 비례).
              VAD 설정은 faster-whisper 의 기본값(VadOptions())이다.
              말소리가 전혀 없는 영상(음성 구간 0개)도 실패하지 않는다. faster-whisper 1.2.1 의 collect_chunks 는
              구간이 없으면 빈 배열 하나를 돌려주므로 samples=0 인 audio.npy 가 저장되고, transcribe 는 디코딩 없이
              빈 결과로 eof 를 적는다(2026-12-07 설치본으로 확인).
        """
        import numpy as np
        from faster_whisper.audio import decode_audio
        from faster_whisper.vad import VadOptions, collect_chunks, get_speech_timestamps
        folder = safe_directory(self.root, job['id'])
        folder.mkdir(parents=True, exist_ok=True)
        if payload['status'] == 'initialized':
            audio = decode_audio(job['path'], sampling_rate=SAMPLE_RATE)
            # VAD 가 준 구간의 값(numpy 정수일 수 있다)을 파이썬 int 로 바꾼다. JSON 저장과 read 의 타입 검사에 필요하다.
            chunks = [{key: int(value) for key, value in chunk.items()}
                      for chunk in get_speech_timestamps(audio, VadOptions())]
            # collect_chunks 는 구간별 음성 조각 목록을 준다(두 번째 반환값은 쓰지 않는다). 하나로 이어 붙인다.
            parts, _ = collect_chunks(audio, chunks)
            compressed = np.concatenate(parts)
            # allow_pickle=False: 숫자 배열만 저장·로드한다(파일에서 임의 객체를 복원하지 않는다).
            atomic_write_bytes(folder / AUDIO_FILE,
                               lambda file: np.save(file, compressed, allow_pickle=False))
            payload.update(status='prepared', chunks=chunks, samples=len(compressed),
                           audio_sha256=sha256_file(folder / AUDIO_FILE))
            self.write(job['id'], payload)
        return np.load(folder / AUDIO_FILE, mmap_mode='r', allow_pickle=False)

    def cleanup_completed(self, job_id):
        """자막이 DB 에 최종 저장된 뒤, 이 체크포인트가 만든 음성·임시 파일만 지운다.

        지우지 않는 것: 다른 이름의 파일, 심볼릭 링크, 하드 링크가 걸린 파일(st_nlink≠1).
        폴더가 비면 폴더도 지운다.
        호출: Worker._process_job (store.complete 뒤. OSError·DomainError 는 경고만 남기고 넘어간다)
        왜 DB 행은 지우지 않는가: inference_checkpoints 행은 store.complete 가 자막 저장 트랜잭션에서 함께 지운다.
            이 함수는 그 뒤에 남는 디스크 파일만 맡는다.
        지우는 이름: audio.npy 와 atomic_write_bytes 가 남겼을 수 있는 임시 파일(file_safety.ATOMIC_TEMP_NAME 형식).
        """
        folder = safe_directory(self.root, job_id)
        if not folder.is_dir():
            return
        for path in folder.iterdir():
            if path.name != AUDIO_FILE and not ATOMIC_TEMP_NAME.fullmatch(path.name):
                continue
            if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
                continue
            path.unlink()
        if not any(folder.iterdir()):
            folder.rmdir()

    # -----------------------------------------------------------------------
    # 이어 인식
    # -----------------------------------------------------------------------

    def transcribe(self, model, job, options, check, phase, payload=None):
        """cursor 부터 압축 음성을 인식하고, 확정된 창마다 체크포인트를 저장한 뒤 전체 원본 결과를 돌려준다.

        호출: Worker._process_job (Worker 스레드. GPU 실패 뒤 CPU 로 다시 부를 때는 read 로 다시 읽은 payload 를 넘긴다)
        입력: model - recognition_model.create_whisper_model 이 만든 faster-whisper 모델
                      (feature_extractor·max_length·transcribe, 있으면 prompt_context 를 쓴다)
              job - 영상 사전(id·path·duration 등), options - Worker.inference_options(job)
              check - 정지·종료 확인(JobStopped·InterruptedError 를 던질 수 있음)
              phase - Worker.set_phase(job_id, ...) 를 감싼 함수(화면 진행 표시, heard= 실시간 미리보기 글)
              payload - 방금 open 한 체크포인트. 없으면 여기서 연다(원본 영상 전체 해시를 다시 계산).
        출력: [{'start': 초, 'end': 초, 'text', 'words'?}] (원본 영상 시각, 완료된 결과만)
        부작용: 창마다 DB 의 체크포인트와 jobs.processed·progress 를 갱신한다. 처음이면 prepare 가 audio.npy 를 쓴다.
        주의: 진행률(processed·progress)은 원본 영상 시각 기준이며 완료 전에는 0.99 를 넘지 않는다.
              이미 eof 인 체크포인트는 디코딩 없이 저장된 raw 를 돌려준다.
        """
        from faster_whisper.transcribe import restore_speech_timestamps
        from faster_whisper.vad import SpeechTimestampsMap
        if payload is None:
            payload = self.open(job, options, create=True)
        audio = self.prepare(job, payload)
        generator = None
        try:
            # ── 1. 재개 위치와 문맥 확인 ──
            check()
            phase('transcription')
            cursor = payload['cursor']
            if payload['status'] == 'eof':
                return copy.deepcopy(payload['raw'])
            if audio.dtype.name != 'float32' or audio.ndim != 1 or cursor < 0 or cursor > len(audio):
                raise DomainError('체크포인트 음성 범위가 유효하지 않습니다.', 409)
            mapping = SpeechTimestampsMap(payload['chunks'], SAMPLE_RATE) if payload['chunks'] else None
            offset = cursor / SAMPLE_RATE      # 이번 디코딩 결과에 더할 압축 음성 시각(초)
            raw = copy.deepcopy(payload['raw'])
            for old in raw[-60:]:              # 재개: 이미 확정된 글로 실시간 미리보기를 채운다(worker.HEARD_TAIL)
                phase('transcription', heard=old['text'])
            prompt = list(payload['prompt'])
            pending, group_seek = [], None     # 아직 확정되지 않은 현재 창의 segment 들과 그 창의 seek
            native_options = {**options, 'vad_filter': False}   # 이미 VAD 로 압축한 음성이다
            if prompt:
                native_options['initial_prompt'] = list(prompt)

            # ── 2. 창 단위 디코딩: 새 seek 가 보이면 앞 창을 확정 저장 ──
            if len(audio) > cursor:
                generator, _ = model.transcribe(audio[cursor:], **native_options)
                for segment in generator:
                    # seek 는 완전히 디코딩된 특징 창의 시작이지 segment 의 끝이 아니다.
                    # 새 seek 가 나왔다는 것은 앞 창의 결과가 모두 반환되었다는 증거다.
                    # 단위 변환: segment.seek(특징 프레임 수) × time_per_frame(초/프레임) × 16000 = 샘플 수.
                    # audio[cursor:] 위의 위치이므로 cursor 를 더해 압축 음성 전체 기준 샘플 위치로 만든다.
                    seek = cursor + round(segment.seek * model.feature_extractor.time_per_frame * SAMPLE_RATE)
                    if group_seek is not None and seek != group_seek:
                        prompt = self._save_window(model, job, payload, pending, raw, prompt, offset,
                                                   seek, group_seek, mapping, restore_speech_timestamps)
                        pending = []
                    group_seek = seek
                    check()
                    pending.append(segment)
                    position = segment.end + offset
                    source_position = mapping.get_original_time(position, is_end=True) if mapping else position
                    self.store.update_job(
                        job['id'], processed=source_position,
                        progress=min(.99, source_position / job['duration']) if job['duration'] else 0)
                    # 단어 없는 segment 는 창 경계에서 버려지고 다음 창이 다시 인식하므로 미리보기에 넣지 않는다.
                    phase('transcription', progress=True,
                          heard=segment.text.strip() if segment.words else None)

            # ── 3. 마지막 창까지 확정하고 eof 저장 ──
            for old in pending:
                raw.append(self.absolute(old, offset, payload['chunks'], restore_speech_timestamps))
            self.validate_raw(raw)
            payload.update(status='eof', cursor=len(audio), original_boundary=job['duration'], raw=raw)
            self.write(job['id'], payload)
            check()
            return raw
        finally:
            if generator is not None and hasattr(generator, 'close'):
                generator.close()
            # 메모리 매핑 참조를 놓는다. 열린 매핑이 남아 있으면 Windows 에서 cleanup_completed 가 audio.npy 를 지우지 못한다.
            del audio

    def _save_window(self, model, job, payload, pending, raw, prompt, offset, seek, group_seek, mapping,
                     restore):
        """앞 창(pending)을 확정해 raw 에 더하고 cursor=seek 로 체크포인트를 저장한다. 새 prompt 를 돌려준다.

        새 창 경계를 넘어 끝나는 단어 시각 없는 segment: raw 에서 뺀다(토큰은 prompt 에 남긴다).
                   단어 시각을 켜면 faster-whisper 는 다음 창을 '마지막 단어 끝'에서 시작하므로, 창 끝의
                   단어 없는 조각(문장부호만 남은 조각 등)은 경계를 넘고 그 음성은 다음 창이 다시 인식한다.
                   prompt 는 끊김 없이 인식할 때 라이브러리가 쓰는 문맥과 같게 둔다.
        거부(409): seek 가 뒤로 가거나, 단어 시각이 있는 segment 가 새 창 경계를 넘어 끝나면
                   안전한 재개 위치가 아니므로 저장하지 않는다.
        prompt: 앞 창 토큰을 이어 붙이고, 높은 temperature 창 뒤에는 비우고, 모델 어댑터(prompt_context)로
                timestamp 토큰을 뺀 뒤, faster-whisper get_prompt 처럼 마지막 (max_length//2 - 1)개만 남긴다.
                (timestamp 를 뺀 뒤에 자르므로 같은 텍스트 문맥이 보존된다. SEGMENTATION_REPAIR 문서)
        호출: transcribe (새 seek 가 나타날 때마다)
        입력: pending - 앞 창의 segment 목록, raw·prompt - 지금까지의 확정 결과·문맥(raw 는 제자리에서 늘린다),
              offset - 이번 디코딩의 압축 시각 기준(초), seek·group_seek - 새 창·앞 창의 시작(샘플),
              mapping - SpeechTimestampsMap 또는 None, restore - restore_speech_timestamps
        """
        boundary = seek / SAMPLE_RATE
        crossing = [old for old in pending if old.end + offset > boundary + TIME_TOLERANCE]
        if seek <= group_seek or any(old.words for old in crossing):
            raise DomainError('안전한 디코딩 창 경계를 확인할 수 없어 재개 위치를 저장하지 않았습니다.', 409)
        if crossing:
            logging.warning('Dropped %d wordless segment(s) past window boundary', len(crossing))
        for old in pending:
            if old not in crossing:
                raw.append(self.absolute(old, offset, payload['chunks'], restore))
            prompt.extend(old.tokens)
        if pending and pending[-1].temperature > RESET_PROMPT_TEMPERATURE:
            prompt = []
        if hasattr(model, 'prompt_context'):
            prompt = model.prompt_context(prompt)
        # get_prompt 는 문맥 토큰의 마지막 절반만 쓴다.
        prompt = prompt[-(model.max_length // 2 - 1):]
        payload.update(cursor=seek, raw=raw, prompt=prompt,
                       original_boundary=mapping.get_original_time(boundary) if mapping else boundary)
        self.validate_raw(raw)
        self.write(job['id'], payload)
        return prompt

    # -----------------------------------------------------------------------
    # 시각 변환과 검증
    # -----------------------------------------------------------------------

    @staticmethod
    def absolute(segment, offset, chunks, restore):
        """디코딩 결과 segment 를 원본 영상 시각의 원본 자막 사전으로 바꾼다.

        offset(초)을 더해 압축 음성 전체 기준 시각으로 만든 뒤, chunks 가 있으면 restore 로
        VAD 로 잘라 낸 침묵을 되돌려 원본 영상 시각으로 옮긴다. 입력 segment 는 바꾸지 않는다.
        호출: _save_window(확정된 창), transcribe(마지막 창)
        입력: restore - faster_whisper 의 restore_speech_timestamps(지연 import 한 것을 호출자가 넘긴다)
        출력: {'start', 'end', 'text'(앞뒤 공백 제거), 'words'?} — 단어 시각이 있을 때만 words 를 넣는다.
        """
        item = copy.deepcopy(segment)
        item.start += offset
        item.end += offset
        if item.words:
            for word in item.words:
                word.start += offset
                word.end += offset
        if chunks:
            item = next(iter(restore([item], chunks, SAMPLE_RATE)))
        raw = dict(start=item.start, end=item.end, text=item.text.strip())
        if item.words:
            raw['words'] = [dict(start=word.start, end=word.end, word=word.word) for word in item.words]
        return raw

    @staticmethod
    def validate_raw(raw):
        """원본 결과가 비어 있지 않은 문구·유한 시각·시작 < 끝·앞 구간과 겹치지 않음을 만족하는지 검사한다.

        호출: read(저장본 검증), _save_window·transcribe(저장 직전)
        실패: DomainError 409. read 안에서는 CORRUPTED(손상)로 바뀌어 올라간다.
        주의: 앞 구간 끝보다 TIME_TOLERANCE(0.001초) 이내로 이른 시작은 겹침으로 보지 않는다.
        """
        previous = 0
        for item in raw:
            if (not item['text'].strip() or not all(math.isfinite(item[key]) for key in ('start', 'end'))
                    or item['start'] < previous - TIME_TOLERANCE or item['end'] <= item['start']):
                raise DomainError('체크포인트 구간의 순서·겹침·내용 검증에 실패했습니다.', 409)
            previous = item['end']
