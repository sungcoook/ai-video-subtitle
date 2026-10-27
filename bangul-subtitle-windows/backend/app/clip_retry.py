"""Transient, user-reviewed audio retries on the existing serial worker."""
import threading
import time
import uuid

from .errors import DomainError, JobStopped

CONTEXT_SECONDS = 15
MAX_CUE_SECONDS = 30


def decode_clip(path, begin, end, rate=16000):
    """Decode only the bounded interval; preserve positions on the original timeline."""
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
            if float(frame.pts * frame.time_base) > end + 1:
                break
            for converted in resampler.resample(frame):
                if converted.pts is None or converted.time_base is None:
                    raise DomainError('변환된 오디오의 실제 시각을 확인하지 못했습니다.', 409)
                offset = round((float(converted.pts * converted.time_base) - begin) * rate)
                data = converted.to_ndarray().reshape(-1)
                left, right = max(0, offset), min(len(samples), offset + len(data))
                if right > left:
                    samples[left:right] = data[left - offset:right - offset].astype(np.float32) / 32768
                    written += right - left
    if not written:
        raise DomainError('선택한 구간의 오디오를 읽지 못했습니다.', 409)
    return samples


class ClipRetries:
    def __init__(self, store, worker, diagnostic_path=None):
        self.store, self.worker = store, worker
        self.lock = threading.Lock()
        self.items = {}
        from .summary_diagnostics import SummaryErrorLog
        self.errors = SummaryErrorLog(diagnostic_path) if diagnostic_path else None

    def log_failure(self, item, phase, exc):
        if self.errors:
            from .summary_diagnostics import exception_frames
            self.errors.write(dict(operation='clip_retry',job_id=item['job_id'],retry_id=item['id'],
                phase=phase,error_type=type(exc).__name__,error_code=getattr(exc,'code',None),
                frames=exception_frames(exc)))

    def _source(self, job_id, revision, segment_id):
        result = self.store.result(job_id)
        job = result['job']
        if job['state'] != 'completed' or job['revision'] != revision:
            raise DomainError('저장된 자막이 변경됐습니다. 새로고침하고 다시 선택해주세요.', 409)
        row = next((s for s in result['segments'] if s['id'] == segment_id), None)
        if not row:
            raise DomainError('저장된 자막 구간을 찾지 못했습니다. 저장 후 다시 선택해주세요.', 409)
        if not 0 < row['end'] - row['start'] <= MAX_CUE_SECONDS:
            raise DomainError('30초 이하의 자막 구간을 선택해주세요.', 409)
        return job, row

    def request(self, job_id, revision, segment_id):
        self.worker.ensure_available()
        job, row = self._source(job_id, revision, segment_id)
        with self.lock:
            if any(item['status'] in ('queued', 'running') for item in self.items.values()):
                raise DomainError('다른 구간을 다시 인식하고 있습니다. 완료 후 요청해주세요.', 409)
            self.items = {k:v for k,v in self.items.items() if time.time()-v['created'] < 1800}
            if len(self.items) >= 10:
                self.items.pop(min(self.items, key=lambda k:self.items[k]['created']))
            rid = uuid.uuid4().hex
            self.items[rid] = dict(id=rid, job_id=job_id, revision=revision, segment_id=segment_id,
                start=row['start'], end=row['end'], duration=job['duration'], status='queued',
                created=time.time(), result=None, error=None, cancel=threading.Event())
        try:self.worker.submit_clip_retry(rid)
        except Exception:
            with self.lock:self.items.pop(rid, None)
            raise
        return self.status(rid)

    def status(self, rid):
        with self.lock:
            item = self.items.get(rid)
            if not item:raise DomainError('다시 인식한 결과를 찾을 수 없습니다. 다시 요청해주세요.', 404)
            return {k:item[k] for k in ('id','job_id','segment_id','status','result','error')}

    def cancel(self, rid):
        with self.lock:
            item = self.items.get(rid)
            if not item:raise DomainError('다시 인식한 결과를 찾을 수 없습니다.', 404)
            item['cancel'].set()
            if item['status'] in ('queued','running'):item['status']='cancelled'
        return self.status(rid)

    def failed(self, rid):
        with self.lock:
            item=self.items.get(rid)
            if item and item['status'] != 'cancelled':
                item.update(status='failed',error='구간 재인식에 실패했습니다. 원본 영상과 모델 상태를 확인해주세요.')

    def execute(self, rid):
        with self.lock:
            item=self.items.get(rid)
            if not item or item['status'] != 'queued':return
            item['status']='running'
        def check():
            if item['cancel'].is_set() or self.worker.stop_event.is_set():raise JobStopped()
        phase='source'
        try:
            check()
            job, row=self._source(item['job_id'],item['revision'],item['segment_id'])
            if (row['start'],row['end']) != (item['start'],item['end']):
                raise DomainError('자막 시간이 변경됐습니다. 다시 선택해주세요.',409)
            from .file_safety import regular_media_file
            private_job=self.store.job(item['job_id'])
            path=regular_media_file(private_job['path'])
            begin=max(0.,row['start']-CONTEXT_SECONDS)
            end=min(float(job['duration']),row['end']+CONTEXT_SECONDS)
            phase='audio_decode'
            audio=decode_clip(path,begin,end)
            check()
            phase='model_loading'
            model=self.worker.load_model(job['model'],job.get('model_repo'))
            phase='transcription'
            segments,_=model.transcribe(audio,language='ko',task='transcribe',beam_size=5,
                                         vad_filter=True,word_timestamps=True)
            words,context=[],[]
            try:
                for segment in segments:
                    check();context.append(segment.text.strip())
                    for word in getattr(segment,'words',None) or ():
                        midpoint=begin+(word.start+word.end)/2
                        if row['start'] <= midpoint < row['end']:
                            words.append(word.word)
            finally:
                if hasattr(segments,'close'):segments.close()
            phase='source_recheck'
            check();self._source(item['job_id'],item['revision'],item['segment_id'])
            candidate=''.join(words).strip()
            with self.lock:
                if not item['cancel'].is_set():
                    item.update(status='completed',result=dict(candidate=candidate,
                        context=' '.join(context)[:10000],audio_start=begin,audio_end=end),error=None)
        except JobStopped:
            with self.lock:item['status']='cancelled'
        except DomainError as exc:
            if item['cancel'].is_set() or self.worker.stop_event.is_set():
                with self.lock:item['status']='cancelled'
                return
            self.log_failure(item,phase,exc)
            with self.lock:
                if item['status'] != 'cancelled':item.update(status='failed',error=str(exc))
        except Exception as exc:
            if item['cancel'].is_set() or self.worker.stop_event.is_set():
                with self.lock:item['status']='cancelled'
                return
            self.log_failure(item,phase,exc)
            self.failed(rid)
