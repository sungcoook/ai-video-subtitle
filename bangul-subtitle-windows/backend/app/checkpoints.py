"""
checkpoints.py - 음성 인식을 "확정된 디코딩 창" 단위로 저장해, 중단된 작업을 같은 자리에서 이어 인식한다.

전체 흐름에서의 위치:
  Worker._process_job → checkpoint_manager(...).open() → transcribe() → 원본 인식 결과 → store.complete
  main 의 이어하기·처음부터 재시작 라우트도 open() 으로 체크포인트가 유효한지 먼저 확인한다.
  저장 위치: DB inference_checkpoints(content JSON·digest) + data/checkpoints/<job_id>/audio.npy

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

의존:
    file_safety       - atomic_write_bytes, is_link, safe_directory, sha256_file, regular_media_file
    json_text         - canonical_json (digest 를 안정적으로 만들기 위한 고정 JSON)
    recognition_model - PROMPT_POLICY, subtitle_reflow - POLICY (identity 에 넣는 정책 이름)
    faster_whisper    - decode_audio, VAD, SpeechTimestampsMap, restore_speech_timestamps (지연 import)
"""
import copy
import hashlib
import json
import logging
import math
import re
from importlib.metadata import version

from .config import REQUIRED_MODEL_FILES, VOCABULARY_FILES
from .errors import DomainError
# 테스트가 backend.app.checkpoints.safe_directory·sha256_file 을 patch 하므로 모듈 이름으로 조회한다.
from .file_safety import atomic_write_bytes, is_link, safe_directory, sha256_file
from .json_text import canonical_json

# ---------------------------------------------------------------------------
# 상수
# ---------------------------------------------------------------------------

SAMPLE_RATE = 16000               # Whisper 입력 표준 샘플레이트(Hz)
PAYLOAD_VERSION = 1
AUDIO_FILE = 'audio.npy'          # VAD 로 압축한 음성(float32, 1차원)
TIME_TOLERANCE = .001             # 시각 비교 허용 오차(초)
RESET_PROMPT_TEMPERATURE = .5     # 이보다 높은 temperature 로 나온 창 뒤에는 prompt 를 버린다(faster-whisper 와 같은 규칙)
# identity 에 크기·수정 시각을 넣는 모델 파일. 바뀌면 같은 모델이라도 재개하지 않는다.
MODEL_FILES = (*REQUIRED_MODEL_FILES, *VOCABULARY_FILES)
TEMP_FILE = re.compile(r'[a-f0-9]{32}\.tmp')   # atomic_write_bytes 가 남길 수 있는 임시 파일

# 이어 할 수 없어 '처음부터' 확인이 필요한 거절의 오류 코드. 화면(queue-view.js·generation-controls.js)이 이 코드로 확인 창을 띄운다.
RESTART_REQUIRED = 'CHECKPOINT_RESTART_REQUIRED'
CORRUPTED = '체크포인트가 손상되었습니다. 처음부터 재시작하려면 명시적으로 확인해주세요.'


# ---------------------------------------------------------------------------
# 공개 함수
# ---------------------------------------------------------------------------

def checkpoint_manager(store, settings, job):
    """체크포인트 관리자를 만든다.

    worker·main 이 이 이름으로 호출하고 테스트가 이 이름을 바꿔 끼운다(patch 이음새).
    Checkpoints 도 호출 시점에 이름으로 찾으므로 테스트가 Checkpoints 를 patch 할 수 있다.
    """
    return Checkpoints(store, settings)


# ---------------------------------------------------------------------------
# Checkpoints
# ---------------------------------------------------------------------------

class Checkpoints:
    """영상 하나의 재개 체크포인트를 열고·쓰고·검증하고·정리한다."""

    def __init__(self, store, settings):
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
        경로는 넣지 않는다. 작업 폴더를 옮기면 relocate_media 가 영상 경로를 고치는데, 경로가 다르다고
        이어 하기를 거부해 처음부터 다시 인식해야 했다. 같은 파일인지는 SHA-256·크기로 확인한다.
        """
        from .file_safety import regular_media_file
        from .recognition_model import PROMPT_POLICY
        from .subtitle_reflow import POLICY
        source = regular_media_file(job['path'])
        if not source.is_file():
            raise DomainError('원본 입력 영상이 없습니다. 체크포인트 재개를 중단했습니다.', 409)
        model = self.settings.model_path(job['model'], job.get('model_repo'))
        files = {}
        if model:
            for name in MODEL_FILES:
                path = model / name
                if path.is_file():
                    stat = path.stat()
                    files[name] = [stat.st_size, stat.st_mtime_ns]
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
        """
        with self.store.connection() as db:
            row = db.execute('SELECT content,digest FROM inference_checkpoints WHERE job_id=?',
                             (job_id,)).fetchone()
        if not row:
            return None
        try:
            payload = json.loads(row['content'])
            if (hashlib.sha256(row['content'].encode('utf-8')).hexdigest() != row['digest']
                    or payload['version'] != PAYLOAD_VERSION):
                raise ValueError('checksum/version')
            if (payload['status'] not in ('initialized', 'prepared', 'eof')
                    or type(payload['cursor']) is not int or payload['cursor'] < 0
                    or payload['identity']['job_id'] != job_id
                    or not isinstance(payload['raw'], list) or not isinstance(payload['prompt'], list)
                    or any(type(token) is not int for token in payload['prompt'])
                    or not math.isfinite(payload['original_boundary']) or payload['original_boundary'] < 0):
                raise ValueError('shape')
            end = 0
            for chunk in payload['chunks']:
                if (type(chunk['start']) is not int or type(chunk['end']) is not int
                        or not end <= chunk['start'] < chunk['end']):
                    raise ValueError('chunks')
                end = chunk['end']
            if payload['status'] != 'initialized' and not 0 <= payload['cursor'] <= payload['samples']:
                raise ValueError('cursor')
            self.validate_raw(payload['raw'])
            return payload
        # W19: text 가 문자열이 아니면 AttributeError 가 난다 — 이것도 손상(409)이다
        except (ValueError, KeyError, TypeError, AttributeError, DomainError):
            raise DomainError(CORRUPTED, 409, RESTART_REQUIRED) from None

    def write(self, job_id, payload):
        """payload 를 저장한다. 작업이 처리 중(processing·stop_requested)일 때만 쓴다.

        주의: BEGIN IMMEDIATE 로 상태 확인과 쓰기를 한 트랜잭션에 묶어, 초기화·정지와 경합해도
              끝난 작업에 체크포인트가 다시 생기지 않게 한다.
        """
        raw = canonical_json(payload)
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            job = db.execute('SELECT state FROM jobs WHERE id=?', (job_id,)).fetchone()
            if not job or job['state'] not in ('processing', 'stop_requested'):
                raise DomainError('현재 작업 상태에서는 체크포인트를 기록할 수 없습니다.', 409)
            db.execute('INSERT INTO inference_checkpoints VALUES (?,?,?) ON CONFLICT(job_id) '
                       'DO UPDATE SET content=excluded.content,digest=excluded.digest',
                       (job_id, raw, hashlib.sha256(raw.encode('utf-8')).hexdigest()))

    def open(self, job, options, create=False):
        """체크포인트를 열어 payload 를 돌려준다. create=True 면 없을 때 새로 만든다.

        거부(409): 체크포인트 없음(create=False), identity 불일치, audio.npy 없음·링크·해시 불일치.
                   화면은 오류 코드 RESTART_REQUIRED 로 '처음부터 재시작' 확인을 받는다.
        """
        identity = self.identity(job, options)
        payload = self.read(job['id'])
        if payload is None:
            if not create:
                raise DomainError('이어하기 체크포인트가 없습니다. 처음부터 재시작하려면 명시적으로 확인해주세요.', 409, RESTART_REQUIRED)
            payload = dict(version=PAYLOAD_VERSION, identity=identity, status='initialized', cursor=0,
                           raw=[], prompt=[], original_boundary=0, chunks=[], audio_sha256=None)
            self.write(job['id'], payload)
        elif payload['identity'] != identity:
            raise DomainError('입력 파일·모델·추론 설정이 체크포인트와 다릅니다. 처음부터 재시작하려면 명시적으로 확인해주세요.', 409, RESTART_REQUIRED)
        if payload['status'] != 'initialized':
            path = safe_directory(self.root, job['id']) / AUDIO_FILE
            if is_link(path) or not path.is_file() or sha256_file(path) != payload['audio_sha256']:
                raise DomainError('체크포인트 음성 파일이 손상되거나 없습니다. 처음부터 재시작하려면 명시적으로 확인해주세요.', 409, RESTART_REQUIRED)
        return payload

    # -----------------------------------------------------------------------
    # 음성 준비·정리
    # -----------------------------------------------------------------------

    def prepare(self, model, job, payload):
        """압축 음성(audio.npy)을 준비해 메모리 매핑으로 돌려준다.

        initialized 이면: 16kHz 디코딩 → VAD 음성 구간(chunks) → 이어 붙이기 → audio.npy 원자적 저장
                          → status='prepared'·chunks·samples·audio_sha256 기록
        """
        import numpy as np
        from faster_whisper.audio import decode_audio
        from faster_whisper.vad import VadOptions, collect_chunks, get_speech_timestamps
        folder = safe_directory(self.root, job['id'])
        folder.mkdir(parents=True, exist_ok=True)
        if payload['status'] == 'initialized':
            audio = decode_audio(job['path'], sampling_rate=SAMPLE_RATE)
            chunks = [{key: int(value) for key, value in chunk.items()}
                      for chunk in get_speech_timestamps(audio, VadOptions())]
            parts, _ = collect_chunks(audio, chunks)
            compressed = np.concatenate(parts)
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
        """
        folder = safe_directory(self.root, job_id)
        if not folder.is_dir():
            return
        for path in folder.iterdir():
            if path.name != AUDIO_FILE and not TEMP_FILE.fullmatch(path.name):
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

        입력: check - 정지·종료 확인(JobStopped·InterruptedError 를 던질 수 있음)
              phase - Worker.set_phase(job_id, ...) 를 감싼 함수(화면 진행 표시, heard= 실시간 미리보기 글)
              payload - 방금 open 한 체크포인트. 없으면 여기서 연다(원본 영상 전체 해시를 다시 계산).
        출력: [{'start': 초, 'end': 초, 'text', 'words'?}] (원본 영상 시각, 완료된 결과만)
        주의: 진행률(processed·progress)은 원본 영상 시각 기준이며 완료 전에는 0.99 를 넘지 않는다.
        """
        from faster_whisper.transcribe import restore_speech_timestamps
        from faster_whisper.vad import SpeechTimestampsMap
        if payload is None:
            payload = self.open(job, options, create=True)
        audio = self.prepare(model, job, payload)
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
        """원본 결과가 비어 있지 않은 문구·유한 시각·시작 < 끝·앞 구간과 겹치지 않음을 만족하는지 검사한다."""
        previous = 0
        for item in raw:
            if (not item['text'].strip() or not all(math.isfinite(item[key]) for key in ('start', 'end'))
                    or item['start'] < previous - TIME_TOLERANCE or item['end'] <= item['start']):
                raise DomainError('체크포인트 구간의 순서·겹침·내용 검증에 실패했습니다.', 409)
            previous = item['end']
