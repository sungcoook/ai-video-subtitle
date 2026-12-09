"""
cohere_asr.py - Cohere Transcribe 2.0 음성 인식(transformers)과 창 단위 재개 체크포인트.

전체 흐름에서의 위치:
  사용자가 'Cohere Transcribe'(모델 id 'cohere', 기본)를 고르면
    Worker.load_model 이 CohereASR 를 올리고, checkpoints.checkpoint_manager 가 CohereCheckpoints 를 준다.
    Worker._process_job → CohereCheckpoints.transcribe → 창마다 CohereASR.recognize → 원본 자막(raw)
    → Store.complete(자막 분할 auto·adaptive·interval 은 turbo 와 같은 경로)
  구간 다시 인식(clip_retry)은 faster-whisper 와 같은 모양의 CohereASR.transcribe 를 부른다(코드 분기 없음).
  모델은 서버가 아닌 자식 프로세스(spawn)에 올라간다. CohereASR 는 창 음성을 보내고 자막 줄을 받는 대리자이고,
  실제 인식은 자식의 CohereEngine 이 한다. unload 가 자식을 닫아 메모리를 OS 에 바로 돌려준다(원칙 7).
  'OpenAI Whisper'(turbo)는 이 모듈을 쓰지 않는다(checkpoints.Checkpoints 그대로).

핵심 원칙:
  1. 한국어 고정(language='ko'), 전사 방식 verbatim(사용자 확정 2026-12-09). 프롬프트·사용자 어휘는 모델이 지원하지 않는다.
  2. 모델에는 30초 이하 창만 넣는다. 모델은 35초를 넘는 입력을 안에서 따로 나누는데(max_audio_clip_s),
     그러면 창 하나에 결과가 여러 줄로 나와 단어 시각 정렬이 어긋날 수 있다.
  3. 원문 보존: 인식 글자를 한 글자도 바꾸거나 버리지 않는다. 단어 시각을 원문에 맞출 수 없으면
     그 창은 단어 시각 없이 글 전체를 한 줄로 저장한다(자막 분할이 구간 단위로 처리한다).
  4. 출력 길이 한도(generation_config.max_length)에 걸려 끝(EOS)이 없으면 잘린 글을 저장하지 않고 실패시킨다.
  5. 장치(CPU·GPU)와 dtype 은 체크포인트 identity 에 넣지 않는다. GPU 실패 뒤 CPU 로 같은 체크포인트를 이어 한다(ENGINEERING 5.5).
  6. 실행 중 내려받지 않는다(local_files_only=True). 파일은 download_models.py 가 models/cohere 에 받는다.
  7. 별도 프로세스: Windows 의 PyTorch 할당기(mimalloc)는 해제한 메모리를 OS 에 돌려주지 않아, 서버 안에서 올리면
     놓은 뒤에도 약 14GB 커밋이 재시작 때까지 남았다(2026-12-09 측정, ENGINEERING 8.2). 그래서 프로세스째 닫는다.

0단계 실측(2026-12-09, i7-1360P CPU, 한국어 강의 1편 앞 5분, ENGINEERING 8.2):
  float32 RTF 0.46, 최대 작업 집합 8.8GB·최대 커밋 14.2GB, turbo 와 낱말 시작 차이 중앙값 0.08초.
  bf16 은 같은 CPU 에서 RTF 5.0 이라 CPU 는 float32 를 쓴다. 한국어 단어 시각 정확도는 제작사가 평가하지 않았다.

의존: numpy, torch·transformers(5.27.0 이상, cohere_asr_v2)·torchaudio(단어 정렬의 forced_align),
      faster_whisper.audio·vad(음성 디코딩·Silero VAD, turbo 와 같은 설정), checkpoints(Checkpoints·safe_directory 등).
      torch·transformers 는 호출 시점에 import 한다(turbo 만 쓰는 실행에서 수 초·수 GB 를 쓰지 않게).
"""
import copy                                    # 체크포인트 raw 를 고치지 않고 사본으로 이어 붙인다
import logging                                 # 단어 정렬 실패 경고(글은 보존)
import math                                    # 시각이 유한한지
from importlib.metadata import version         # identity 에 넣는 transformers·torch 버전
from types import SimpleNamespace              # transcribe 가 돌려주는 faster-whisper 모양 segment·word

from .checkpoints import AUDIO_FILE, SAMPLE_RATE, Checkpoints   # 부모 체크포인트·음성 파일 이름·샘플레이트
from .config import COHERE_MODEL_FILES                           # identity 에 서명을 넣는 모델 파일 목록
from .errors import DomainError                                  # 화면용 오류(문구·HTTP 상태)
from .file_safety import atomic_write_bytes, safe_directory, sha256_file   # 원자적 저장·작업 폴더·해시

ENGINE = 'transformers-cohere-asr-v1'   # inference_options·identity 에 들어가는 엔진 이름. 처리 방식이 바뀌면 올린다
WINDOW_POLICY = 'vad-quiet-30s-v1'      # 창 나누기 규칙 이름(identity). 규칙을 바꾸면 올려 옛 체크포인트를 이어 쓰지 않게 한다
WINDOW_SECONDS = 30                     # 창 최대 길이(초). 모델 내부 분할 기준 35초보다 짧게(원칙 2)
MIN_CUT_SECONDS = 10                    # 긴 발화를 자를 때 창 시작에서 최소 이만큼 뒤에서 자른다. 경험적 값(0단계 측정)
FRAME_SAMPLES = SAMPLE_RATE // 50       # 가장 조용한 지점을 찾는 에너지 프레임(20ms)
SMOOTH_FRAMES = 10                      # 에너지를 이 프레임 수(200ms)로 평균해 단어 사이 짧은 틈 대신 쉼을 고른다. 경험적 값
CUE_PAUSE = .6                          # 단어 사이 쉼이 이보다 길면 자막 줄을 나눈다(초). 예전 qwen_asr 와 같은 값
CUE_SECONDS = 6                         # 줄 길이가 이 이상이면 나눈다(초)
CUE_CHARS = 52                          # 줄 글자 수가 이 이상이면 나눈다
SENTENCE_ENDS = ('.', '!', '?', '。', '！', '？')
WARMUP_SAMPLES = SAMPLE_RATE            # GPU 로드 직후 시험 인식할 무음(1초)


def quiet_cut(audio, lo, hi):
    """audio[lo:hi] 에서 평균 에너지가 가장 낮은 20ms 프레임의 시작 위치(샘플). 긴 발화를 자를 자리다."""
    import numpy as np
    frames = (hi - lo) // FRAME_SAMPLES
    if frames < 1:
        return hi
    piece = np.asarray(audio[lo:lo + frames * FRAME_SAMPLES], dtype=np.float32).reshape(frames, FRAME_SAMPLES)
    energy = (piece ** 2).mean(axis=1)
    if frames < SMOOTH_FRAMES:
        return lo + last_minimum(energy) * FRAME_SAMPLES
    # 'valid': 가장자리를 0 으로 채우지 않는다('same' 은 양 끝 에너지가 낮아 보여 늘 창 끝을 고른다).
    smoothed = np.convolve(energy, np.ones(SMOOTH_FRAMES) / SMOOTH_FRAMES, mode='valid')
    return lo + (last_minimum(smoothed) + SMOOTH_FRAMES // 2) * FRAME_SAMPLES


def last_minimum(values):
    """가장 작은 값의 마지막 위치. 쉼 없이 고른 소리(배경음 등)에서 앞쪽(시작+10초)만 골라 창이 잘게 나뉘지 않게 한다."""
    import numpy as np
    return len(values) - 1 - int(np.argmin(values[::-1]))


def plan_windows(audio, spans, limit=WINDOW_SECONDS * SAMPLE_RATE):
    """음성 구간 spans[(시작, 끝) 샘플] 을 limit 이하 창 [(시작, 끝)] 으로 묶는다(원본 음성 위치, 겹치지 않고 증가).

    규칙: 이어지는 구간은 창 길이가 limit 을 넘지 않는 한 한 창에 넣는다(사이 무음 포함).
          limit 보다 긴 구간은 [시작+10초, 시작+limit] 에서 가장 조용한 지점에서 자른다.
    호출: CohereCheckpoints.prepare(VAD 구간), CohereASR.transcribe(구간 다시 인식: 클립 전체가 구간 하나)
    """
    windows = []
    for start, end in spans:
        if windows and end - windows[-1][0] <= limit:
            windows[-1] = (windows[-1][0], end)
            continue
        while end - start > limit:
            cut = quiet_cut(audio, start + MIN_CUT_SECONDS * SAMPLE_RATE, start + limit)
            windows.append((start, cut))
            start = cut
        windows.append((start, end))
    return windows


def word_cues(text, chunks, unaligned, offset, duration):
    """창 하나의 인식 원문과 정렬 결과를 원본 자막 줄 목록으로 바꾼다(원문 보존).

    입력: text - 인식 원문, chunks - align_word_timestamps 의 [{'text', 'timestamp': (시작, 끝) 창 기준 초}],
          unaligned - 정렬 못 한 낱말 [{'text', 'index'(전체 낱말 순서)}], offset - 창 시작의 원본 시각(초),
          duration - 창 길이(초)
    출력: [{'start', 'end', 'text', 'words': [{'start', 'end', 'word'}]}] (원본 시각). 원문이 비면 [].
          단어 문자열은 앞 공백을 포함해(faster-whisper 와 같은 관례) 줄 안에서 이으면 줄 글과 같다.
    규칙: 낱말을 원문에서 차례로 찾아 위치를 정한다. 정렬 못 한 낱말과 길이 0 낱말은 글자를 앞 단어에 붙인다
          (맨 앞이면 다음 단어 앞에). 줄은 쉼 > 0.6초, 6초 이상, 52자 이상, 문장 끝 부호에서 나눈다.
    실패 대신: 원문에서 낱말을 찾지 못하거나 길이 있는 낱말이 하나도 없으면, 창 전체를 단어 없이 한 줄로 낸다.
    호출: CohereASR.recognize. tests/test_cohere_asr.py 가 직접 검사한다.
    """
    text = text.strip()
    if not text:
        return []
    whole = [dict(start=offset, end=offset + duration, text=text)]
    # 1) 정렬 낱말과 미정렬 낱말을 원래 순서로 합친다(미정렬은 시각 None).
    ordered = [None] * (len(chunks) + len(unaligned))
    for item in unaligned:
        if not 0 <= item['index'] < len(ordered):
            return whole
        ordered[item['index']] = (item['text'], None)
    timed = iter(chunks)
    for position, entry in enumerate(ordered):
        if entry is None:
            chunk = next(timed, None)
            if chunk is None:
                return whole
            ordered[position] = (chunk['text'], chunk['timestamp'])
    # 2) 원문에서 낱말 끝 위치를 찾는다. 낱말 사이에는 공백만 있어야 한다.
    ends, cursor = [], 0
    for word, _ in ordered:
        piece = word.strip()
        if not piece:
            ends.append(cursor)
            continue
        found = text.find(piece, cursor)
        if found < 0 or text[cursor:found].strip():
            logging.warning('Cohere word alignment did not match the transcript; keeping text without word times')
            return whole
        cursor = found + len(piece)
        ends.append(cursor)
    if text[cursor:].strip():
        logging.warning('Cohere word alignment left transcript text uncovered; keeping text without word times')
        return whole
    # 3) 낱말 문자열(앞 공백 포함)과 시각. 시각은 창 안으로 자르고 앞 단어 끝보다 앞서지 않게 한다.
    words, pending, previous_end, last = [], '', 0, 0.
    for (_, stamp), end_position in zip(ordered, ends):
        piece = pending + text[previous_end:end_position]
        previous_end = end_position
        if stamp is None or not all(math.isfinite(value) for value in stamp):
            pending = piece
            continue
        start = min(max(float(stamp[0]), last), duration)
        end = min(max(float(stamp[1]), start), duration)
        if end <= start:
            pending = piece
            continue
        words.append(dict(start=offset + start, end=offset + end, word=piece))
        pending, last = '', end
    if not words:
        return whole
    if pending:
        words[-1]['word'] += pending
    # 4) 줄로 묶는다.
    cues, group = [], []
    for word in words:
        if group and (word['start'] - group[-1]['end'] > CUE_PAUSE
                      or group[-1]['end'] - group[0]['start'] >= CUE_SECONDS
                      or len(''.join(item['word'] for item in group).strip()) >= CUE_CHARS
                      or group[-1]['word'].rstrip().endswith(SENTENCE_ENDS)):
            cues.append(_cue(group))
            group = []
        group.append(word)
    cues.append(_cue(group))
    return cues


def _cue(words):
    """단어 묶음 → 원본 자막 줄 {'start', 'end', 'text', 'words'}. 줄 글은 단어를 이어 앞뒤 공백을 뺀 것이다."""
    return dict(start=words[0]['start'], end=words[-1]['end'],
                text=''.join(word['word'] for word in words).strip(), words=words)


class CohereEngine:
    """Cohere Transcribe 2.0 모델 하나(자식 프로세스 안). 30초 이하 음성 창을 받아 원본 자막 줄을 돌려준다.

    장치: CPU 는 float32(0단계 실측: bf16 은 CPU 에서 10배 느리다), GPU 는 bfloat16.
    호출: _serve(자식 프로세스 본체)만 만든다. 서버 쪽은 CohereASR 를 쓴다.
    """

    def __init__(self, path, device='cpu', threads=1):
        import torch
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor
        torch.set_num_threads(max(1, threads))
        self.device = device
        self.dtype = torch.bfloat16 if device == 'cuda' else torch.float32
        self.processor = AutoProcessor.from_pretrained(str(path), local_files_only=True)
        # device_map 을 쓰지 않는다(accelerate 미설치, 메모리가 모자라면 가중치를 디스크로 내려 매우 느려진다).
        self.model = AutoModelForSpeechSeq2Seq.from_pretrained(str(path), local_files_only=True,
                                                               dtype=self.dtype).to(device).eval()
        eos = self.model.generation_config.eos_token_id
        self.eos = set(eos if isinstance(eos, list) else [eos])
        self.max_length = self.model.generation_config.max_length

    def recognize(self, audio, offset):
        """음성 창 하나(16kHz float32, 30초 이하)를 인식해 원본 자막 줄 목록을 돌려준다(word_cues 형식, 원본 시각).

        입력: audio - 창 음성, offset - 창 시작의 원본 시각(초)
        실패: 출력 길이 한도에 걸려 끝이 없으면 DomainError 409(잘린 자막을 저장하지 않는다).
              결과가 여러 줄(모델 내부 분할)이면 DomainError 409(창이 35초를 넘은 것으로, 생기면 안 되는 경우다).
        """
        import numpy as np
        import torch
        clip = np.ascontiguousarray(audio, dtype=np.float32)
        with torch.inference_mode():
            inputs = self.processor.apply_transcription_request(clip, language='ko', transcript_mode='verbatim')
            inputs = inputs.to(self.device, dtype=self.dtype)
            output = self.model.generate(**inputs, return_alignment_logits=True, do_sample=False)
            if output.sequences.shape[0] != 1:
                raise DomainError('Cohere 인식 창이 한 번에 처리되지 않았습니다. 결과를 저장하지 않았습니다.', 409)
            sequence = output.sequences[0].tolist()
            if sequence[-1] not in self.eos or len(sequence) >= self.max_length:
                raise DomainError('Cohere 출력 길이 제한에 도달했습니다. 잘린 자막은 저장하지 않았습니다.', 409)
            texts = self.processor.decode(output.sequences, skip_special_tokens=True)
            text = (texts[0] if isinstance(texts, list) else texts).strip()
            if not text:
                return []
            # alignment_logits 는 텐서 묶음(CohereAsrV2AlignmentLogits)이다. bf16(GPU)이어도 processor 가 float32·CPU 로 바꾼다.
            aligned = self.processor.align_word_timestamps(
                [text], output.alignment_logits, inputs['attention_mask'], language='ko')
        item = aligned[0] if isinstance(aligned, list) else aligned
        if item.get('alignment_error'):
            logging.warning('Cohere word alignment reported an error; keeping text without word times')
            return word_cues(text, [], [], offset, len(clip) / SAMPLE_RATE)
        return word_cues(text, item['chunks'], item['unaligned_words'], offset, len(clip) / SAMPLE_RATE)


def _serve(conn, path, device, threads):
    """자식 프로세스 본체. 모델을 올린 뒤 conn 으로 요청을 받아 답한다(한 번에 하나, 순서대로).

    주고받는 것: 시작 → ('ready',) 또는 ('error', 종류, 문구, 상태)
                 ('recognize', 음성, offset) → ('ok', 자막 줄 목록) 또는 ('error', ...)
                 ('close',) 또는 부모 끝 닫힘(EOFError) → 끝낸다. 부모 서버가 죽어도 자식이 남지 않는다.
    """
    try:
        engine = CohereEngine(path, device, threads)
    except BaseException as exc:   # MemoryError 도 문구로 부모에게 넘긴다
        conn.send(_error_reply(exc))
        return
    conn.send(('ready',))
    while True:
        try:
            message = conn.recv()
        except EOFError:
            return
        if message[0] == 'close':
            return
        try:
            conn.send(('ok', engine.recognize(message[1], message[2])))
        except Exception as exc:
            conn.send(_error_reply(exc))


def _error_reply(exc):
    """예외 → ('error', 종류 이름, 문구, DomainError 상태 또는 None). 예외 객체는 그대로 pickle 하면 상태 코드가 빠진다."""
    return ('error', type(exc).__name__, str(exc), exc.status if isinstance(exc, DomainError) else None)


def _rebuild_error(reply):
    """_error_reply 를 부모 쪽 예외로 되돌린다. DomainError 는 문구·상태 그대로, 메모리 부족은 MemoryError."""
    _, kind, message, status = reply
    if status is not None:
        return DomainError(message, status)
    if kind == 'MemoryError':
        return MemoryError(message)
    return RuntimeError(f'Cohere 인식 프로세스 오류({kind}): {message}')


class CohereASR:
    """서버 쪽 대리자. 자식 프로세스의 CohereEngine 에 창 음성을 보내 원본 자막 줄을 받는다(원칙 7).

    호출: Worker.load_model(만들기·GPU 시험), CohereCheckpoints.transcribe(recognize), clip_retry(transcribe),
          Worker._drop_speech_model(unload, 장치와 무관하게 늘 부른다)
    실패: 모델 로드 실패는 만들 때 예외(자식은 이미 끝남), 자식이 죽으면(메모리 부족으로 OS 가 끝낸 경우 등) RuntimeError.
    """

    def __init__(self, path, device='cpu', threads=1):
        import multiprocessing
        context = multiprocessing.get_context('spawn')   # fork 는 서버의 스레드·잠금을 복사하므로 쓰지 않는다
        self.device = device
        self._conn, child = context.Pipe()
        self._process = context.Process(target=_serve, args=(child, str(path), device, threads),
                                        name='cohere-asr', daemon=True)
        self._process.start()
        child.close()
        try:
            self._receive()
        except BaseException:
            self.unload()
            raise

    @property
    def alive(self):
        """자식 프로세스가 살아 있는지. Worker.load_model 이 죽은 모델을 다시 쓰지 않게 본다."""
        return self._process is not None and self._process.is_alive()

    def _receive(self):
        """자식의 답 하나를 받아 내용(또는 None)을 돌려준다. 오류 답이면 예외로 바꿔 낸다."""
        try:
            reply = self._conn.recv()
        except (EOFError, OSError):
            raise RuntimeError('Cohere 인식 프로세스가 예기치 않게 끝났습니다(메모리 부족 등).') from None
        if reply[0] == 'error':
            raise _rebuild_error(reply)
        return reply[1] if len(reply) > 1 else None

    def recognize(self, audio, offset):
        """창 하나를 자식에게 보내 인식한다. 입력·출력·실패는 CohereEngine.recognize 와 같다."""
        import numpy as np
        if not self.alive:
            raise RuntimeError('Cohere 인식 프로세스가 실행 중이 아닙니다.')
        self._conn.send(('recognize', np.ascontiguousarray(audio, dtype=np.float32), offset))
        return self._receive()

    def transcribe(self, audio, **_options):
        """faster-whisper 의 model.transcribe 와 같은 모양으로 인식한다: (segment 반복자, None).

        호출: clip_retry.ClipRetries.execute(구간 다시 인식, 앞뒤 문맥 포함 최대 약 1분). 옵션은 무시한다
              (Worker.inference_options 의 cohere 값이 넘어오며 언어·방식은 이 클래스가 고정한다).
        출력: segment.text·start·end 와 segment.words[].start·end·word (audio 0초 기준 초)
        """
        segments = []
        for start, end in plan_windows(audio, [(0, len(audio))]):
            for cue in self.recognize(audio[start:end], start / SAMPLE_RATE):
                words = [SimpleNamespace(**word) for word in cue.get('words', [])]
                segments.append(SimpleNamespace(start=cue['start'], end=cue['end'], text=cue['text'], words=words))
        return iter(segments), None

    def warmup(self):
        """무음 1초를 인식해 실제 연산이 되는지 본다(GPU 로드 직후). 실패하면 예외 그대로."""
        import numpy as np
        self.recognize(np.zeros(WARMUP_SAMPLES, dtype=np.float32), 0.)

    def unload(self):
        """자식 프로세스를 닫는다. 메모리·VRAM 이 프로세스와 함께 OS 에 돌아간다. 여러 번 불러도 안전하다."""
        process, self._process = self._process, None
        if process is None:
            return
        try:
            self._conn.send(('close',))
        except (OSError, ValueError):
            pass
        process.join(30)
        if process.is_alive():
            process.terminate()
            process.join(5)
        self._conn.close()


class CohereCheckpoints(Checkpoints):
    """Cohere 작업의 재개 체크포인트. 부모(Checkpoints)의 저장·검증·정리를 그대로 쓰고 음성 준비와 인식만 다르다.

    payload 차이: audio.npy 는 원본 음성 전체(VAD 로 줄이지 않음), chunks 는 VAD 로 정한 인식 창 [{start, end}]
                  (원본 음성 샘플 위치, prepare 때 한 번 정해 저장), cursor 는 마지막으로 끝낸 창의 끝, prompt 는 늘 [].
    창 단위 일시중지: 정지 요청은 창(최대 30초) 하나가 끝난 뒤 반영된다. 이어 하기는 저장된 다음 창부터다.
    """

    def identity(self, job, options):
        """부모 identity 에 Cohere 모델 파일 서명·transformers·torch 버전·창 규칙을 더한다.

        왜: 같은 저장소라도 가중치·라이브러리·창 규칙이 바뀌면 같은 창에서 다른 글이 나올 수 있다.
        torch 는 로컬 표지를 뗀 버전(2.8.0+cu128 → 2.8.0)이다. GPU 준비(prepare_gpu)로 빌드만 바뀐 경우는 이어 한다.
        """
        result = super().identity(job, options)
        folder = self.settings.model_path(job['model'], job.get('model_repo'))
        files = {}
        if folder:
            for name in COHERE_MODEL_FILES:
                path = folder / name
                if path.is_file():
                    stat = path.stat()
                    files[name] = [stat.st_size, stat.st_mtime_ns]
        result.update(cohere_files=files, transformers=version('transformers'),
                      torch=version('torch').split('+', 1)[0], window_policy=WINDOW_POLICY)
        return result

    def prepare(self, job, payload):
        """원본 음성(audio.npy)과 인식 창 목록을 준비해 음성을 메모리 매핑으로 돌려준다.

        initialized 이면: 16kHz 디코딩(영상 길이까지) → Silero VAD(turbo 와 같은 VadOptions 기본값) → plan_windows
                          → audio.npy 원자적 저장 → status='prepared'·chunks(창)·samples·audio_sha256 기록
        prepared·eof 이면: 저장된 audio.npy 를 그대로 연다(창 목록도 저장된 것을 쓴다).
        주의: 원본 음성 전체를 float32 로 저장한다(1시간 약 230MB). 체크포인트 정리 때 지운다.
        """
        import numpy as np
        from faster_whisper.audio import decode_audio
        from faster_whisper.vad import VadOptions, get_speech_timestamps
        folder = safe_directory(self.root, job['id'])
        folder.mkdir(parents=True, exist_ok=True)
        if payload['status'] == 'initialized':
            audio = decode_audio(job['path'], sampling_rate=SAMPLE_RATE)
            if job.get('duration'):
                audio = audio[:int(job['duration'] * SAMPLE_RATE)]
            spans = [(int(span['start']), int(span['end'])) for span in get_speech_timestamps(audio, VadOptions())]
            windows = [dict(start=int(start), end=int(end)) for start, end in plan_windows(audio, spans)]
            atomic_write_bytes(folder / AUDIO_FILE, lambda file: np.save(file, audio, allow_pickle=False))
            payload.update(status='prepared', chunks=windows, samples=len(audio),
                           audio_sha256=sha256_file(folder / AUDIO_FILE))
            self.write(job['id'], payload)
        return np.load(folder / AUDIO_FILE, mmap_mode='r', allow_pickle=False)

    def transcribe(self, model, job, options, check, phase, payload=None):
        """cursor 뒤의 창을 하나씩 인식하고, 창마다 체크포인트를 저장한 뒤 전체 원본 결과를 돌려준다.

        호출: Worker._process_job (부모와 같은 인자. GPU 실패 뒤 CPU 로 다시 부를 때는 read 로 다시 읽은 payload)
        입력: model - CohereASR(recognize 를 쓴다), 나머지는 Checkpoints.transcribe 와 같다.
        출력: [{'start', 'end', 'text', 'words'?}] (원본 영상 시각)
        실패: 창 목록이 음성 범위를 넘거나 30초를 넘거나, cursor 가 창 경계가 아니면 409(손상).
        """
        if payload is None:
            payload = self.open(job, options, create=True)
        audio = self.prepare(job, payload)
        try:
            check()
            phase('transcription')
            if payload['status'] == 'eof':
                return copy.deepcopy(payload['raw'])
            windows = payload['chunks']
            limit = WINDOW_SECONDS * SAMPLE_RATE
            if (audio.dtype.name != 'float32' or audio.ndim != 1
                    or any(window['end'] > len(audio) or window['end'] - window['start'] > limit for window in windows)):
                raise DomainError('체크포인트 음성 범위가 유효하지 않습니다.', 409)
            if payload['cursor'] not in {0, *(window['end'] for window in windows)}:
                raise DomainError('체크포인트 재개 위치가 인식 창 경계와 다릅니다.', 409)
            raw = copy.deepcopy(payload['raw'])
            for old in raw[-60:]:   # 재개: 이미 확정된 글로 실시간 미리보기를 채운다(worker.HEARD_TAIL)
                phase('transcription', heard=old['text'])
            for window in windows:
                start, end = window['start'], window['end']
                if end <= payload['cursor']:
                    continue
                check()
                cues = model.recognize(audio[start:end], start / SAMPLE_RATE)
                raw.extend(cues)
                self.validate_raw(raw)
                payload.update(cursor=end, raw=raw, original_boundary=end / SAMPLE_RATE)
                self.write(job['id'], payload)
                position = end / SAMPLE_RATE
                self.store.update_job(job['id'], processed=position,
                                      progress=min(.99, position / job['duration']) if job['duration'] else 0)
                for cue in cues:
                    phase('transcription', progress=True, heard=cue['text'])
                if not cues:
                    phase('transcription', progress=True)
            payload.update(status='eof', cursor=len(audio), original_boundary=job['duration'], raw=raw)
            self.write(job['id'], payload)
            check()
            return raw
        finally:
            # 메모리 매핑 참조를 놓는다(Windows 에서 cleanup_completed 가 audio.npy 를 지울 수 있게).
            del audio
