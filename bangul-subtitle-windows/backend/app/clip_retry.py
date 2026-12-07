"""
clip_retry.py - 저장된 자막 구간 하나를 앞뒤 문맥과 함께 다시 인식해, 사용자가 검토할 후보 문구를 만든다.

전체 흐름에서의 위치:
  검토 화면 '구간 다시 인식' → video_routes → ClipRetries.request() → Worker 큐(JOB_CLIP_RETRY)
  → Worker 스레드가 execute() → 화면이 status() 를 주기적으로 읽어 후보를 보여 준다.
  후보는 사용자가 확인해야 초안에 들어가며, 저장은 일반 변경 저장(revision 충돌 검사)을 거친다.

제한 (ENGINEERING 5.4):
  1. 대상: 저장된 30초 이하 자막 구간.
  2. 앞뒤 15초 문맥을 붙여 최대 60초를 16kHz mono 로 읽고, 그 영상에 저장된 모델로 인식한다.
  3. 후보 문구는 단어 중앙 시각이 원래 구간 안에 있는 단어만 이어 붙인 것이다.
  4. 한 번에 하나만 실행한다. 항목은 메모리에만 있고 30분 뒤 정리, 최대 10개. 서버를 재시작하면 사라진다.
  5. 오류 기록은 단계·예외 종류·코드·호출 위치만 남긴다(자막·모델 응답 본문은 기록하지 않음).

상태: queued → running → completed / failed / cancelled

의존(이 파일이 import 하는 모듈):
  모듈 수준 import
    errors          - DomainError(화면용 문구·HTTP 상태), JobStopped(취소·종료 신호로 실행을 끊는 데 쓴다)
    subtitle_import - SUBTITLE_MEDIA_MESSAGE (자막 파일로 만든 작업은 음성이 없어 거절할 때의 문구)
    media_probe     - LOCAL_FILE_ONLY (decode_clip 이 로컬 파일 프로토콜만 열도록 av.open 에 넘긴다)
    worker          - Worker 클래스. 정적 메서드 Worker.inference_options 만 쓴다(본 인식과 같은 옵션)
  함수 안에서 늦게 import
    diagnostics     - ErrorLog(__init__), exception_frames(log_failure)
    file_safety     - regular_media_file (execute 가 디코딩 전에 원본 파일 검사)
    av·numpy        - decode_clip (테스트가 backend.app.clip_retry.decode_clip 을 patch)
  import 하지 않고 생성자로 받는 객체(주입, main.build_services 가 넘긴다)
    store  - result(저장본·자막 줄), job(원본 경로가 든 내부용 사전)
    worker - Worker 인스턴스: ensure_available, submit_clip_retry, load_model, speech_gpu_failed, stop_event
  이 파일을 쓰는 곳:
    main.build_services - ClipRetries 를 만들어 app.state.clip_retries 와 worker.clip_retries 에 둔다
    video_routes        - POST·GET·취소 라우트가 request·status·cancel 을 부른다(app.state.clip_retries)
    worker              - _dispatch 가 execute, _recover_operation 이 failed 를 부른다(worker.clip_retries)
    history.runtime_busy - busy_job_ids (구간 다시 인식 중인 영상의 묶음을 busy 로 보아 기록 목록 표시·
                           휴지통 이동·영구 삭제에서 막고, /api/config 의 busy 에도 더한다)
"""
import threading     # 항목 사전 잠금(lock), 요청별 취소 신호(Event)
import time          # 항목 생성 시각(epoch 초, 보관 시간 계산)
import uuid          # 요청 ID(retry_id) 생성

from .errors import DomainError, JobStopped
from .media_probe import LOCAL_FILE_ONLY   # 로컬 파일 프로토콜만 여는 av.open 옵션
from .subtitle_import import SUBTITLE_MEDIA_MESSAGE
from .worker import Worker

CONTEXT_SECONDS = 15          # 앞뒤로 붙이는 문맥 길이(초)
MAX_CUE_SECONDS = 30          # 다시 인식할 수 있는 자막 구간의 최대 길이(초). 문맥 포함 최대 60초
SAMPLE_RATE = 16000           # Whisper 입력 샘플레이트(Hz)
DECODE_OVERRUN_SECONDS = 1    # 끝 시각보다 이만큼 지난 프레임이 나오면 디코딩을 멈춘다(초)
ITEM_TTL_SECONDS = 1800       # 항목 보관 시간(30분)
MAX_ITEMS = 10                # 메모리에 두는 최대 항목 수(넘으면 가장 오래된 것부터 버림)
MAX_CONTEXT_CHARS = 10000     # 화면에 돌려주는 문맥 문구 최대 길이
PCM16_SCALE = 32768           # s16 정수 → [-1, 1) 실수 변환

# 화면에 그대로 보이는 문구. RETRY_FAILED 는 원인을 감춘 일반 실패(failed·Worker 복구), NOT_FOUND 는 cancel 의 404.
RETRY_FAILED = '구간 재인식에 실패했습니다. 원본 영상과 모델 상태를 확인해주세요.'
NOT_FOUND = '다시 인식한 결과를 찾을 수 없습니다.'


# ---------------------------------------------------------------------------
# 오디오 디코딩
# ---------------------------------------------------------------------------

def decode_clip(path, begin, end, rate=SAMPLE_RATE):
    """원본의 [begin, end) 초 구간만 디코딩해 float32 mono 배열로 돌려준다.

    배열의 i 번째 샘플은 원본 시각 begin + i/rate 에 해당한다(프레임 pts 로 자리를 맞춘다).
    실패(409): 오디오 없음, 프레임 시각 없음, 구간에서 읽은 샘플이 하나도 없음.
    호출: ClipRetries.execute (Worker 스레드, regular_media_file 로 검사한 경로를 넘긴다). 테스트가 이 이름을 patch 한다.
    입력: path - 원본 영상 경로, begin·end - 원본 시각(초), rate - 샘플레이트(Hz, 기본 16000)
    출력: 길이 round((end - begin) × rate) 의 float32 배열. 소리가 없는(프레임이 덮지 않은) 자리는 0(무음)이다.
    주의: media_probe·waveforms 와 같이 LOCAL_FILE_ONLY(protocol_whitelist=file)로 로컬 파일만 연다.
    """
    import av
    import numpy as np
    # 결과 자리를 무음으로 먼저 만들어 두고, 디코딩한 프레임을 제 시각 위치에 써 넣는다.
    samples = np.zeros(round((end - begin) * rate), dtype=np.float32)
    written = 0   # 실제로 채운 샘플 수. 0 이면 구간을 하나도 못 읽은 것이다.
    with av.open(str(path), mode='r', metadata_errors='ignore', options=LOCAL_FILE_ONLY) as container:
        if not container.streams.audio:
            raise DomainError('원본 영상에 오디오가 없습니다.', 409)
        # begin 근처로 건너뛴다. 스트림을 지정하지 않은 seek 는 av.time_base(마이크로초) 단위이고,
        # backward=True 라 begin 이전의 키 프레임에 선다(그래서 아래에서 begin 이전 샘플은 잘라 낸다).
        container.seek(max(0, int(begin * av.time_base)), backward=True)
        # 원본 형식과 상관없이 16bit 정수·mono·rate Hz 로 바꾼다.
        resampler = av.audio.resampler.AudioResampler(format='s16', layout='mono', rate=rate)
        for frame in container.decode(audio=0):
            if frame.pts is None or frame.time_base is None:
                raise DomainError('오디오 구간의 실제 시각을 확인하지 못했습니다.', 409)
            # end 를 DECODE_OVERRUN_SECONDS 넘게 지난 프레임이 나오면 필요한 구간은 다 읽은 것이다.
            if float(frame.pts * frame.time_base) > end + DECODE_OVERRUN_SECONDS:
                break
            for converted in resampler.resample(frame):
                if converted.pts is None or converted.time_base is None:
                    raise DomainError('변환된 오디오의 실제 시각을 확인하지 못했습니다.', 409)
                # 이 조각의 첫 샘플이 결과 배열의 몇 번째 자리인가(음수면 begin 이전에서 시작한 조각).
                offset = round((float(converted.pts * converted.time_base) - begin) * rate)
                data = converted.to_ndarray().reshape(-1)
                # 결과 배열 [0, len) 과 겹치는 부분 [left, right) 만 복사한다. s16 값을 PCM16_SCALE 로 나눠 [-1, 1) 로.
                left, right = max(0, offset), min(len(samples), offset + len(data))
                if right > left:
                    samples[left:right] = data[left - offset:right - offset].astype(np.float32) / PCM16_SCALE
                    written += right - left
    if not written:
        raise DomainError('선택한 구간의 오디오를 읽지 못했습니다.', 409)
    return samples


# ---------------------------------------------------------------------------
# ClipRetries
# ---------------------------------------------------------------------------

class ClipRetries:
    """구간 다시 인식 요청을 메모리에 들고 Worker 와 화면 사이를 잇는다.

    주의: items 는 API 스레드와 Worker 스레드가 함께 만지므로 lock 안에서만 읽고 쓴다.
    """

    def __init__(self, store, worker, diagnostic_path=None):
        """호출: main.build_services (diagnostic_path = settings.state_dir / 'clip-retry-errors.jsonl'), 테스트.

        입력: store - Store, worker - Worker 인스턴스(큐 제출·STT 모델 로드·종료 신호),
              diagnostic_path - 실패 진단 JSONL 경로. None 이면 진단 기록을 남기지 않는다.
        """
        self.store = store
        self.worker = worker
        self.lock = threading.Lock()
        # retry_id → 항목 사전(id·job_id·revision·segment_id·start·end·duration·status·created·result·error·cancel)
        self.items = {}
        from .diagnostics import ErrorLog
        self.errors = ErrorLog(diagnostic_path) if diagnostic_path else None

    def log_failure(self, item, phase, exc):
        """.state/clip-retry-errors.jsonl 에 실패 단계·예외 종류·코드·호출 위치만 남긴다.

        호출: execute (취소가 아닌 실패일 때). phase 는 'source'·'audio_decode'·'model_loading'·'transcription'·
              'source_recheck' 중 실패한 단계다. 예외 문구(경로·자막이 섞일 수 있다)는 남기지 않는다.
        """
        if self.errors:
            from .diagnostics import exception_frames
            self.errors.write(dict(operation='clip_retry', job_id=item['job_id'], retry_id=item['id'],
                                   phase=phase, error_type=type(exc).__name__,
                                   error_code=getattr(exc, 'code', None), frames=exception_frames(exc)))

    def _source(self, job_id, revision, segment_id):
        """요청한 자막 구간을 지금 저장본에서 다시 찾는다. 저장본이 바뀌었으면 409.

        호출: request(요청 때), execute(실행 시작과 후보 기록 직전, 두 번)
        입력: revision - 화면이 본 jobs.revision(자막을 저장할 때마다 오른다), segment_id - 자막 줄 ID
        출력: (화면용 작업 사전, 자막 줄 사전)
        거절(409): 자막 파일로 만든 작업(음성 없음), 완료 상태가 아님, revision 다름, 줄 없음, 길이가 0 이하·30초 초과
        """
        result = self.store.result(job_id)
        job = result['job']
        if job.get('subtitle_source'):
            raise DomainError(SUBTITLE_MEDIA_MESSAGE, 409)
        if job['state'] != 'completed' or job['revision'] != revision:
            raise DomainError('저장된 자막이 변경됐습니다. 새로고침하고 다시 선택해주세요.', 409)
        row = next((segment for segment in result['segments'] if segment['id'] == segment_id), None)
        if not row:
            raise DomainError('저장된 자막 구간을 찾지 못했습니다. 저장 후 다시 선택해주세요.', 409)
        if not 0 < row['end'] - row['start'] <= MAX_CUE_SECONDS:
            raise DomainError('30초 이하의 자막 구간을 선택해주세요.', 409)
        return job, row

    # -----------------------------------------------------------------------
    # API 쪽 (요청·조회·취소)
    # -----------------------------------------------------------------------

    def request(self, job_id, revision, segment_id):
        """새 요청을 만들어 Worker 큐에 넣고 상태를 돌려준다. 이미 실행 중인 요청이 있으면 409.

        호출: video_routes 의 POST .../clip-retry (API 스레드)
        출력: status() 형식의 사전(status='queued')
        실패: Worker 가 받을 수 없음 503, 저장본 불일치 409(_source), 다른 요청 실행 중 409.
              큐에 넣다 실패하면 만든 항목을 지우고 예외를 그대로 올린다.
        """
        self.worker.ensure_available()
        job, row = self._source(job_id, revision, segment_id)
        with self.lock:
            # 한 번에 하나만(제한 4). 대기·실행 중 항목이 있으면 새 요청을 받지 않는다.
            if any(item['status'] in ('queued', 'running') for item in self.items.values()):
                raise DomainError('다른 구간을 다시 인식하고 있습니다. 완료 후 요청해주세요.', 409)
            # 보관 시간(ITEM_TTL_SECONDS)이 지난 항목을 정리한다. 정리는 새 요청 때만 한다.
            now = time.time()
            self.items = {key: item for key, item in self.items.items()
                          if now - item['created'] < ITEM_TTL_SECONDS}
            # 그래도 MAX_ITEMS 개면 가장 오래된(created 가 가장 작은) 항목 하나를 버린다.
            if len(self.items) >= MAX_ITEMS:
                self.items.pop(min(self.items, key=lambda key: self.items[key]['created']))
            retry_id = uuid.uuid4().hex
            self.items[retry_id] = dict(id=retry_id, job_id=job_id, revision=revision, segment_id=segment_id,
                                        start=row['start'], end=row['end'], duration=job['duration'],
                                        status='queued', created=time.time(), result=None, error=None,
                                        cancel=threading.Event())
        try:
            self.worker.submit_clip_retry(retry_id)
        except Exception:
            with self.lock:
                self.items.pop(retry_id, None)
            raise
        return self.status(retry_id)

    def busy_job_ids(self):
        """대기·실행 중인 구간 다시 인식의 영상 ID 집합(history.runtime_busy 가 쓴다)."""
        with self.lock:
            return {item['job_id'] for item in self.items.values() if item['status'] in ('queued', 'running')}

    def status(self, rid):
        """화면에 보여 줄 상태 {'id','job_id','segment_id','status','result','error'}.

        호출: video_routes 의 GET(화면이 주기적으로 읽는다), request·cancel 의 반환값
        출력: result 는 완료 때만 {'candidate', 'context', 'audio_start', 'audio_end'}(시각은 원본 초), 아니면 None.
        실패: 없는(만료·버려진) 요청 404.
        """
        with self.lock:
            item = self.items.get(rid)
            if not item:
                raise DomainError('다시 인식한 결과를 찾을 수 없습니다. 다시 요청해주세요.', 404)
            return {key: item[key] for key in ('id', 'job_id', 'segment_id', 'status', 'result', 'error')}

    def cancel(self, rid):
        """요청을 취소하고 상태를 돌려준다. 대기·실행 중이면 바로 cancelled 로 바꾸고 취소 신호를 켠다.

        호출: video_routes 의 취소 라우트
        주의: 실행 중이면 Worker 가 다음 check() 에서 JobStopped 로 멈춘다. 이미 시작한 디코딩·인식 한 덩어리는
              끝나야 멈추지만, cancel 신호가 켜져 있으므로 결과는 기록되지 않는다. 끝난 항목은 상태를 바꾸지 않는다.
        """
        with self.lock:
            item = self.items.get(rid)
            if not item:
                raise DomainError(NOT_FOUND, 404)
            item['cancel'].set()
            if item['status'] in ('queued', 'running'):
                item['status'] = 'cancelled'
        return self.status(rid)

    def failed(self, rid):
        """실패로 표시한다(취소된 항목은 그대로). Worker._recover_operation 도 부른다.

        호출: execute(DomainError 가 아닌 예외), Worker._recover_operation(execute 밖으로 예외가 나간 경우)
        주의: 화면 문구는 원인을 감춘 RETRY_FAILED 로 고정이다. 없는 rid 는 조용히 지나간다.
        """
        with self.lock:
            item = self.items.get(rid)
            if item and item['status'] != 'cancelled':
                item.update(status='failed', error=RETRY_FAILED)

    # -----------------------------------------------------------------------
    # Worker 쪽 (실행)
    # -----------------------------------------------------------------------

    def execute(self, rid):
        """Worker 스레드에서 요청 하나를 실행한다.

        흐름: 저장본 재확인 → 문맥 포함 구간 디코딩 → 모델 로딩 → 인식 → 저장본 재확인 → 후보 저장
        실패·취소: 취소 신호나 앱 종료가 있으면 cancelled, 아니면 진단 기록 후 failed(화면 문구).
        호출: Worker._dispatch (JOB_CLIP_RETRY 항목. 끝나면 Worker 가 STT 모델을 놓는다)
        입력: rid - request 가 만든 retry_id. 항목이 없거나(만료) queued 가 아니면(취소됨) 아무것도 하지 않는다.
        출력: 없음. 결과는 items[rid] 에만 남고 DB·자막 저장본은 바꾸지 않는다(후보 반영은 화면의 일반 저장).
        실패 문구: DomainError 는 그 문구를, 그 밖의 예외는 RETRY_FAILED 를 화면에 보인다. 예외를 밖으로 내지 않는다.
        GPU: 인식 도중 GPU 오류면 Worker.speech_gpu_failed 로 GPU 를 끄고 CPU 로 한 번만 다시 인식한다.
        """
        with self.lock:
            item = self.items.get(rid)
            if not item or item['status'] != 'queued':
                return
            item['status'] = 'running'

        def check():
            # 단계 사이와 segment 마다 부른다. 사용자 취소나 앱 종료면 JobStopped 로 끊고 아래에서 cancelled 로 적는다.
            if item['cancel'].is_set() or self.worker.stop_event.is_set():
                raise JobStopped()

        # 지금 단계 이름. 실패하면 log_failure 가 이 값을 진단 기록에 남긴다.
        phase = 'source'
        try:
            # ── 1. 저장본 재확인과 읽을 범위 ──
            check()
            job, row = self._source(item['job_id'], item['revision'], item['segment_id'])
            if (row['start'], row['end']) != (item['start'], item['end']):
                raise DomainError('자막 시간이 변경됐습니다. 다시 선택해주세요.', 409)
            from .file_safety import regular_media_file
            # 화면용 사전(result['job'])에는 path 가 없어 내부용 store.job 으로 원본 경로를 얻는다.
            private_job = self.store.job(item['job_id'])
            path = regular_media_file(private_job['path'])
            # 앞뒤 CONTEXT_SECONDS 문맥을 붙이되 영상 시작(0)과 길이(duration)를 넘지 않게 자른다(원본 시각, 초).
            begin = max(0., row['start'] - CONTEXT_SECONDS)
            end = min(float(job['duration']), row['end'] + CONTEXT_SECONDS)

            # ── 2. 디코딩·모델 로딩·인식 ──
            phase = 'audio_decode'
            audio = decode_clip(path, begin, end)
            check()
            phase = 'model_loading'
            model = self.worker.load_model(job['model'], job.get('model_repo'))
            phase = 'transcription'
            try:
                segments, _ = model.transcribe(audio, **Worker.inference_options(job))
                words, context = self._collect_words(segments, begin, row, check)
            except (JobStopped, InterruptedError, DomainError):
                raise
            except Exception as exc:
                # GPU 연산 오류면 GPU 를 끄고 CPU 로 한 번만 다시 인식한다(취소가 먼저다).
                check()
                if not self.worker.speech_gpu_failed(exc):
                    raise
                model = self.worker.load_model(job['model'], job.get('model_repo'))
                segments, _ = model.transcribe(audio, **Worker.inference_options(job))
                words, context = self._collect_words(segments, begin, row, check)

            # ── 3. 저장본 재확인과 후보 기록 ──
            phase = 'source_recheck'
            check()
            # 인식하는 사이 사용자가 자막을 저장했으면(revision 이 바뀜) 후보를 버리고 409 로 끝낸다.
            self._source(item['job_id'], item['revision'], item['segment_id'])
            # faster-whisper 의 단어 조각은 앞 공백을 포함하므로 구분자 없이 이어 붙인다.
            candidate = ''.join(words).strip()
            with self.lock:
                # 마지막 check() 뒤에 들어온 취소도 존중한다(cancel 이 이미 cancelled 로 바꿔 두었다).
                if not item['cancel'].is_set():
                    item.update(status='completed', error=None,
                                result=dict(candidate=candidate, context=' '.join(context)[:MAX_CONTEXT_CHARS],
                                            audio_start=begin, audio_end=end))
        except JobStopped:
            with self.lock:
                item['status'] = 'cancelled'
        except DomainError as exc:
            if self._cancelled_by_signal(item):
                return
            self.log_failure(item, phase, exc)
            with self.lock:
                if item['status'] != 'cancelled':
                    item.update(status='failed', error=str(exc))
        except Exception as exc:
            if self._cancelled_by_signal(item):
                return
            self.log_failure(item, phase, exc)
            self.failed(rid)

    @staticmethod
    def _collect_words(segments, begin, row, check):
        """인식 결과에서 (원래 구간 안 단어 목록, 전체 문맥 문구 목록)을 모은다.

        단어 시각은 디코딩한 배열 기준이므로 begin 을 더해 원본 시각으로 바꾸고,
        단어 중앙이 [row.start, row.end) 안에 있으면 후보에 넣는다. generator 는 끝나면 닫는다.
        호출: execute (첫 인식과 GPU 실패 뒤 CPU 재인식)
        입력: segments - model.transcribe 의 segment generator, begin - 디코딩 배열 0 초의 원본 시각,
              row - 원래 자막 줄(start·end 원본 초), check - 취소 확인 함수(segment 마다 부른다)
        출력: (words - 후보에 들어갈 단어 조각 목록, context - segment 문구 목록. 문맥 15초까지 포함한 전체)
        """
        words, context = [], []
        try:
            for segment in segments:
                check()
                context.append(segment.text.strip())
                for word in getattr(segment, 'words', None) or ():
                    midpoint = begin + (word.start + word.end) / 2
                    if row['start'] <= midpoint < row['end']:
                        words.append(word.word)
        finally:
            if hasattr(segments, 'close'):
                segments.close()
        return words, context

    def _cancelled_by_signal(self, item):
        """취소 신호나 앱 종료 때문에 난 예외면 cancelled 로 표시하고 True.

        호출: execute 의 except (DomainError·그 밖의 예외). 취소 중에 난 오류를 실패로 기록하지 않기 위해서다.
        """
        if item['cancel'].is_set() or self.worker.stop_event.is_set():
            with self.lock:
                item['status'] = 'cancelled'
            return True
        return False
