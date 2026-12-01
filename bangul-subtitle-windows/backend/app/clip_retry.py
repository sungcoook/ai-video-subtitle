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

의존:
    worker      - ensure_available, submit_clip_retry, load_model, stop_event
    store       - result, job
    diagnostics - ErrorLog, exception_frames
    av·numpy    - decode_clip (지연 import, 테스트가 backend.app.clip_retry.decode_clip 을 patch)
"""
import threading
import time
import uuid

from .errors import DomainError, JobStopped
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

RETRY_FAILED = '구간 재인식에 실패했습니다. 원본 영상과 모델 상태를 확인해주세요.'
NOT_FOUND = '다시 인식한 결과를 찾을 수 없습니다.'


# ---------------------------------------------------------------------------
# 오디오 디코딩
# ---------------------------------------------------------------------------

def decode_clip(path, begin, end, rate=SAMPLE_RATE):
    """원본의 [begin, end) 초 구간만 디코딩해 float32 mono 배열로 돌려준다.

    배열의 i 번째 샘플은 원본 시각 begin + i/rate 에 해당한다(프레임 pts 로 자리를 맞춘다).
    실패(409): 오디오 없음, 프레임 시각 없음, 구간에서 읽은 샘플이 하나도 없음.
    """
    import av
    import numpy as np
    samples = np.zeros(round((end - begin) * rate), dtype=np.float32)
    written = 0
    with av.open(str(path), mode='r', metadata_errors='ignore') as container:
        if not container.streams.audio:
            raise DomainError('원본 영상에 오디오가 없습니다.', 409)
        container.seek(max(0, int(begin * av.time_base)), backward=True)
        resampler = av.audio.resampler.AudioResampler(format='s16', layout='mono', rate=rate)
        for frame in container.decode(audio=0):
            if frame.pts is None or frame.time_base is None:
                raise DomainError('오디오 구간의 실제 시각을 확인하지 못했습니다.', 409)
            if float(frame.pts * frame.time_base) > end + DECODE_OVERRUN_SECONDS:
                break
            for converted in resampler.resample(frame):
                if converted.pts is None or converted.time_base is None:
                    raise DomainError('변환된 오디오의 실제 시각을 확인하지 못했습니다.', 409)
                offset = round((float(converted.pts * converted.time_base) - begin) * rate)
                data = converted.to_ndarray().reshape(-1)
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
        self.store = store
        self.worker = worker
        self.lock = threading.Lock()
        self.items = {}
        from .diagnostics import ErrorLog
        self.errors = ErrorLog(diagnostic_path) if diagnostic_path else None

    def log_failure(self, item, phase, exc):
        """.state/clip-retry-errors.jsonl 에 실패 단계·예외 종류·코드·호출 위치만 남긴다."""
        if self.errors:
            from .diagnostics import exception_frames
            self.errors.write(dict(operation='clip_retry', job_id=item['job_id'], retry_id=item['id'],
                                   phase=phase, error_type=type(exc).__name__,
                                   error_code=getattr(exc, 'code', None), frames=exception_frames(exc)))

    def _source(self, job_id, revision, segment_id):
        """요청한 자막 구간을 지금 저장본에서 다시 찾는다. 저장본이 바뀌었으면 409."""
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
        """새 요청을 만들어 Worker 큐에 넣고 상태를 돌려준다. 이미 실행 중인 요청이 있으면 409."""
        self.worker.ensure_available()
        job, row = self._source(job_id, revision, segment_id)
        with self.lock:
            if any(item['status'] in ('queued', 'running') for item in self.items.values()):
                raise DomainError('다른 구간을 다시 인식하고 있습니다. 완료 후 요청해주세요.', 409)
            now = time.time()
            self.items = {key: item for key, item in self.items.items()
                          if now - item['created'] < ITEM_TTL_SECONDS}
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
        """화면에 보여 줄 상태 {'id','job_id','segment_id','status','result','error'}."""
        with self.lock:
            item = self.items.get(rid)
            if not item:
                raise DomainError('다시 인식한 결과를 찾을 수 없습니다. 다시 요청해주세요.', 404)
            return {key: item[key] for key in ('id', 'job_id', 'segment_id', 'status', 'result', 'error')}

    def cancel(self, rid):
        with self.lock:
            item = self.items.get(rid)
            if not item:
                raise DomainError(NOT_FOUND, 404)
            item['cancel'].set()
            if item['status'] in ('queued', 'running'):
                item['status'] = 'cancelled'
        return self.status(rid)

    def failed(self, rid):
        """실패로 표시한다(취소된 항목은 그대로). Worker._recover_operation 도 부른다."""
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
        """
        with self.lock:
            item = self.items.get(rid)
            if not item or item['status'] != 'queued':
                return
            item['status'] = 'running'

        def check():
            if item['cancel'].is_set() or self.worker.stop_event.is_set():
                raise JobStopped()

        phase = 'source'
        try:
            # ── 1. 저장본 재확인과 읽을 범위 ──
            check()
            job, row = self._source(item['job_id'], item['revision'], item['segment_id'])
            if (row['start'], row['end']) != (item['start'], item['end']):
                raise DomainError('자막 시간이 변경됐습니다. 다시 선택해주세요.', 409)
            from .file_safety import regular_media_file
            private_job = self.store.job(item['job_id'])
            path = regular_media_file(private_job['path'])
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
            self._source(item['job_id'], item['revision'], item['segment_id'])
            candidate = ''.join(words).strip()
            with self.lock:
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
        """취소 신호나 앱 종료 때문에 난 예외면 cancelled 로 표시하고 True."""
        if item['cancel'].is_set() or self.worker.stop_event.is_set():
            with self.lock:
                item['status'] = 'cancelled'
            return True
        return False
