import gc
import logging
import os
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path

from .errors import DomainError, JobStopped
from .media_probe import require_audio_track


class Worker:
    """One owned thread serializes inference and video rendering."""
    def __init__(self, store, settings, model_factory=None):
        self.store, self.settings = store, settings
        self.model_factory = model_factory
        self.queue = queue.Queue()
        self.analyses = None
        self.summaries = None
        self.clip_retries = None
        self.stop_event = threading.Event()
        self.thread = None
        self.model = None
        self.model_name = None
        self.model_key = None
        self.model_cpu_threads = None
        self.process = None
        self.activity_lock = threading.Lock()
        self.activity = {}
        self.fault = None
        self.recovering = False
        self.inline_operation = None

    def health(self):
        with self.activity_lock:
            fault = dict(self.fault) if self.fault else None
            recovering = self.recovering
        alive = bool(self.thread and self.thread.is_alive())
        return {'alive': alive, 'accepting': alive and not fault and not recovering and not self.stop_event.is_set(),
                'state': 'blocked' if fault else 'recovering' if recovering else 'ready' if alive else 'stopped',
                'error': fault['message'] if fault else '작업 오류 복구 중입니다. 실패 상태 기록을 확인하고 있습니다.' if recovering else None,
                'cpu': {'logical_processors': os.cpu_count() or 1,
                        'configured_threads': self.settings.cpu_threads,
                        'loaded_model_threads': self.model_cpu_threads if self.model is not None else None}}

    def ensure_available(self):
        if not self.health()['accepting']:
            raise DomainError(self.health()['error'] or '작업 스레드가 준비되지 않았습니다. 서버 상태를 확인해주세요.', 503)

    def _recover_operation(self, item, *, cause=None, recovery_attempt=None):
        if item[0] == 'clip_retry':
            self.clip_retries.failed(item[1])
        elif item[0] == 'analysis':
            self.analyses._update(item[1], state='failed', error='요약 상태 저장에 실패했습니다. 다시 시도해주세요.')
        elif item[0] == 'summary':
            self.summaries.storage_failed(item[1], cause=cause, recovery_attempt=recovery_attempt)
        elif item[0] == 'batch':
            if self.inline_operation:
                self._recover_operation(self.inline_operation, cause=cause, recovery_attempt=recovery_attempt)
                self.inline_operation = None
            for job in self.store.batch(item[1])['jobs']:
                if job['state'] in ('processing', 'queued'):
                    self.store.fail_job(job['id'], '작업 오류로 중단되었습니다. 상태를 확인한 뒤 재시도해주세요.')
                # Conditional writes recheck current state, not this snapshot.
                self.store.acknowledge_stop(job['id'])
            self.store.finish_batch(item[1])
        else:
            self.store.update_render(item[1], 'failed', error='렌더링 저장 오류가 발생했습니다.')

    def _recover_safely(self, item, original):
        # Retry only failure-state recording, never inference or completed work.
        with self.activity_lock:
            self.recovering = True
        for attempt in range(2):
            try:
                self._recover_operation(item, cause=original, recovery_attempt=attempt+1)
                with self.activity_lock:
                    self.recovering = False
                return
            except Exception as recovery:
                logging.error('Worker recovery failed: operation=%s recovery=%s attempt=%s',
                              type(original).__name__, type(recovery).__name__, attempt+1)
                if not attempt and not self.stop_event.wait(.1):
                    continue
                with self.activity_lock:
                    self.fault = {'message': '작업 상태를 저장하지 못해 처리를 중단했습니다. 디스크 공간·DB 권한을 확인한 뒤 서버를 정상 재시작해주세요.'}
                    self.recovering = False
                return

    def set_phase(self, job_id, phase, progress=False):
        now = time.time()
        with self.activity_lock:
            item = self.activity.setdefault(job_id, {})
            if item.get('processing_phase') != phase:
                item.update(processing_phase=phase, phase_started=now)
            if phase == 'model_loading':
                item.pop('progress_updated', None)
            if progress:
                item['progress_updated'] = now

    def progress_snapshot(self, batch):
        """Read-only telemetry; no database migration or predicted percentages."""
        with self.activity_lock:
            activity = {j['id']: dict(self.activity.get(j['id'], {})) for j in batch['jobs']}
        jobs = []
        for job in batch['jobs']:
            status = activity[job['id']]
            if job['state'] != 'processing':
                status['processing_phase'] = {'completed': 'completed', 'failed': 'failed',
                    'waiting': 'queued', 'queued': 'queued'}.get(job['state'], job['state'])
            jobs.append({**job, **status})
        from .workflow_status import snapshot
        try:
            if batch.get('storage_error'): raise OSError('Snapshot unavailable')
            result = snapshot(self.store, {**batch, 'jobs': jobs}, self.analyses, self.summaries)
        except Exception as exc:
            logging.error('Workflow progress read failed (%s)', type(exc).__name__)
            result = {**batch, 'jobs':[{**j,'workflow_state':'unavailable','workflow_phase':'workflow_unavailable'} for j in jobs],
                      'workflow_completed':0, 'storage_error':batch.get('storage_error') or '목차·요약 진행 상태를 읽지 못했습니다. 디스크·DB 상태를 확인해주세요.'}
        return {**result, 'worker': self.health()}

    def start(self):
        self.thread = threading.Thread(target=self.run, name='subtitle-worker', daemon=True)
        self.thread.start()

    def close(self):
        self.stop_event.set()
        if self.summaries:
            self.summaries.close()
        if self.analyses:
            self.analyses.close()
        if self.process and self.process.poll() is None:
            self.process.terminate()
        self.queue.put(None)
        if self.thread:
            # Retain the OS instance lock until this thread has actually stopped.
            self.thread.join()

    def submit_batch(self, batch_id):
        self.ensure_available()
        self.queue.put(('batch', batch_id))

    def submit_analysis(self, run_id):
        self.ensure_available()
        self.queue.put(('analysis', run_id))

    def submit_summary(self, run_id):
        self.ensure_available()
        self.queue.put(('summary', run_id))

    def submit_clip_retry(self, run_id):
        self.ensure_available()
        self.queue.put(('clip_retry', run_id))

    def release_text_models(self, keep=None):
        """Only the serial worker switches stages; never keep two LLMs resident."""
        seen = set()
        for service in (self.analyses, self.summaries):
            if service and service.model is not keep and id(service.model) not in seen:
                seen.add(id(service.model))
                try:
                    service.model.close()
                except Exception as exc:
                    with self.activity_lock:
                        self.fault = {'message': '이전 분석 모델을 해제하지 못해 새 추론을 중단했습니다. 서버를 정상 재시작해주세요.'}
                    raise DomainError(self.fault['message'], 503) from exc

    def prepare_text_model(self, service):
        self.model = self.model_name = self.model_key = None
        gc.collect()
        self.release_text_models(keep=service.model)

    def submit_render(self, render_id, srt, cancel_event=None, max_bytes=None, reserve_bytes=0):
        self.ensure_available()
        self.queue.put(('render', render_id, srt, cancel_event, max_bytes, reserve_bytes))

    def load_model(self, name, repo_id=None):
        from .config import MODEL_REPOS, ACTIVE_MODELS
        if name not in ACTIVE_MODELS:
            raise DomainError('Small·Medium·Large(Turbo)만 지원합니다. 새 작업으로 시작해주세요.', 409)
        repo_id = repo_id or MODEL_REPOS[name]
        path = self.settings.model_path(name, repo_id)
        weights = 'model.bin'
        signature = ((path / weights).stat().st_size, (path / weights).stat().st_mtime_ns) if path else None
        key = (name, repo_id, str(path), signature, self.settings.cpu_threads)
        if self.model_key != key or self.model is None:
            self.model = None
            self.model_name = None
            self.model_key = None
            gc.collect()
            if self.model_factory:
                self.model = self.model_factory(name)
            else:
                if not path:
                    raise DomainError(f'로컬 모델 파일이 없습니다: {repo_id}. 다른 모델로 대체하지 않습니다.')
                from .recognition_model import create_whisper_model
                self.model = create_whisper_model(str(path), device='cpu', compute_type='int8',
                                         local_files_only=True, cpu_threads=self.settings.cpu_threads)
            self.model_name = name
            self.model_key = key
            self.model_cpu_threads = self.settings.cpu_threads
            logging.getLogger('uvicorn.error').info(
                'CPU inference: model=%s threads=%s logical_processors=%s',
                name, self.model_cpu_threads, os.cpu_count() or 1)
        return self.model

    def run(self):
        while not self.stop_event.is_set():
            try:
                item = self.queue.get(timeout=5)
            except queue.Empty:
                if self.analyses and not self.stop_event.is_set():
                    try:
                        # A missing local model keeps this video's remaining
                        # stages pending; resume it before any later video's STT.
                        for batch in self.store.batches():
                            if batch['state'] == 'running':
                                try: self.batch(batch['id'])
                                except Exception as exc: self._recover_safely(('batch', batch['id']), exc)
                            if self.fault: break
                        if self.fault: continue
                        self.analyses.recover()
                        if self.summaries: self.summaries.recover()
                    except Exception as exc:
                        logging.error('Analysis request scan failed (%s)', type(exc).__name__)
                continue
            try:
                if item is None:
                    return
                if self.fault:
                    # No more model/file writes after unrecoverable state loss.
                    continue
                if item[0] in ('analysis','summary'):
                    service = self.analyses if item[0]=='analysis' else self.summaries
                    self.prepare_text_model(service)
                    service.execute(item[1])
                elif item[0] == 'clip_retry':
                    self.release_text_models()
                    try:self.clip_retries.execute(item[1])
                    finally:
                        self.model = self.model_name = self.model_key = None
                        self.model_cpu_threads = None
                        gc.collect()
                elif item[0] == 'batch':
                    self.release_text_models()
                    self.batch(item[1])
                else:
                    self.release_text_models()
                    self.render(*item[1:])
            except Exception as exc:
                # No media paths or subtitle content in logs.
                logging.error('Worker operation failed (%s)', type(exc).__name__)
                if item:
                    self._recover_safely(item, exc)
            finally:
                if self.queue.empty():
                    try:
                        self.release_text_models()
                    except Exception as cleanup:
                        # release_text_models already blocks future inference.
                        # Keep recovery/queue accounting alive after close failure.
                        logging.error('Text model cleanup failed (%s)', type(cleanup).__name__)
                if item and item[0] == 'batch':
                    # Terminal progress is derived from the Store snapshot; do
                    # not retain one activity entry for every historical job.
                    with self.activity_lock:
                        self.activity.clear()
                self.queue.task_done()

    def batch(self, batch_id):
        try:
            batch = self.store.batch(batch_id)
        except DomainError as exc:
            with self.store.connection() as db:
                removed=db.execute('SELECT 1 FROM reset_intents WHERE batch_id=?',(batch_id,)).fetchone()
            if exc.status==404 and removed: return
            raise
        if batch['state'] != 'running': return
        for public in batch['jobs']:
            if self.stop_event.is_set():
                break
            if not self._batch_running(batch_id): break
            if public['state'] == 'queued' and self.store.claim_job(public['id']):
                self.release_text_models()
                self._process_job(self.store.job(public['id']))
            if self.store.job(public['id'])['state'] == 'completed':
                if not self._finish_video(public['id'], batch_id):
                    self.release_text_models()
                    return  # Pending resource: keep the batch active, never skip ahead.
        self.store.finish_batch(batch_id)
        self.release_text_models()

    def _batch_running(self, batch_id):
        # Do not reload every video's metadata on every stage/idle retry.
        with self.store.connection() as db:
            row = db.execute('SELECT state FROM batches WHERE id=?', (batch_id,)).fetchone()
            return bool(row and row['state']=='running')

    def _finish_video(self, job_id, batch_id):
        """Run derived stages inline on this worker, never wait on its own queue."""
        for service in (self.analyses, self.summaries):
            if not service or self.stop_event.is_set(): continue
            # Pausing waits for the current native stage to finish, then keeps
            # unstarted stages and all later videos intact for restart.
            if not self._batch_running(batch_id): return True
            for rid in service.recover(job_id, enqueue=False) or []:
                self.inline_operation = ('analysis' if service is self.analyses else 'summary', rid)
                self.prepare_text_model(service)
                service.execute(rid)
                self.inline_operation = None
            status = service.status(job_id)
            if status['status'] in ('queued','running'):
                return False
        return True


    def _process_job(self, job):
        """Process one claimed job with its existing cancellation and cleanup scope."""
        generator, segments, stopped = None, [], False
        options = self.inference_options(job)
        def checkpoint():
            if self.store.job(job['id'])['state'] == 'stop_requested':
                raise JobStopped()
            if self.stop_event.is_set():
                raise InterruptedError()
        try:
            checkpoint()
            require_audio_track(job['path'])
            from .checkpoints import checkpoint_manager
            checkpoints = checkpoint_manager(self.store, self.settings, job)
            checkpoints.open(job, options, create=True)
            self.set_phase(job['id'], 'model_loading')
            model = self.load_model(job['model'], job.get('model_repo'))
            checkpoint()
            self.set_phase(job['id'], 'audio_analysis')
            if job['model'] == 'qwen3-asr' or hasattr(model, 'feature_extractor'):
                segments = checkpoints.transcribe(model, job, options, checkpoint,
                    lambda phase, progress=False: self.set_phase(job['id'], phase, progress))
                checkpoint()
                self.set_phase(job['id'], 'saving')
                self.store.complete(job['id'], segments)
                self.set_phase(job['id'], 'completed', progress=True)
                try: checkpoints.cleanup_completed(job['id'])
                except (OSError, DomainError): logging.warning('Completed checkpoint cleanup deferred')
                return
            # Legacy injected model factories in isolated tests may not
            # expose decoder seeks. They never advance a resume cursor.
            generator, info = model.transcribe(job['path'], **options)
            checkpoint()
            processed = 0
            duration = job['duration'] or info.duration
            self.set_phase(job['id'], 'transcription')
            for segment in generator:
                checkpoint()
                processed = min(max(processed, segment.end), duration)
                self.store.update_job(job['id'], processed=processed,
                                      progress=min(.99, processed / duration) if duration > 0 else 0)
                self.set_phase(job['id'], 'transcription', progress=True)
                text = segment.text.strip()
                if text:
                    original = {'start': segment.start, 'end': segment.end, 'text': text}
                    words = getattr(segment, 'words', None)
                    if words:
                        original['words'] = [{'start': w.start, 'end': w.end, 'word': w.word} for w in words]
                    segments.append(original)
            checkpoint()
            self.set_phase(job['id'], 'saving')
            self.store.complete(job['id'], segments)
            self.set_phase(job['id'], 'completed', progress=True)
            try: checkpoints.cleanup_completed(job['id'])
            except (OSError, DomainError): logging.warning('Completed checkpoint cleanup deferred')
        except JobStopped:
            stopped = True
        except Exception as exc:
            self.set_phase(job['id'], 'failed')
            error = (f"로컬 모델을 불러올 수 없습니다: {job.get('model_repo', job['model'])}. 파일·실행 환경·메모리를 확인해주세요. 다른 모델로 대체하지 않습니다."
                     if self.model_name != job['model'] else
                     '영상 처리에 실패했습니다. 오디오·파일 손상·메모리를 확인하고 재시도해주세요.')
            if isinstance(exc, InterruptedError):
                error = '앱 종료로 작업이 중단되었습니다. 재시도해주세요.'
            elif isinstance(exc, DomainError):
                error = str(exc)
            logging.error('Inference failed (%s)', type(exc).__name__)
            self.store.fail_job(job['id'], error)
        finally:
            # Close the lazy decoder/generator before acknowledging stop.
            # No input files or shared model cache are removed.
            try:
                if generator is not None and hasattr(generator, 'close'):
                    generator.close()
            finally:
                segments.clear()
                generator = None
        if stopped or self.store.job(job['id'])['state'] == 'stop_requested':
            self.store.acknowledge_stop(job['id'])
            self.set_phase(job['id'], 'stopped')

    @staticmethod
    def inference_options(job):
        if job['model'] == 'qwen3-asr':
            return {'language': 'Korean', 'chunk_seconds': 20, 'max_new_tokens': 512,
                    'engine': 'transformers-qwen3-asr-v1', 'compute_type': 'dynamic-int8'}
        options = {'language':'ko', 'task':'transcribe', 'beam_size':5, 'vad_filter':True,
                   'word_timestamps':True}
        return options

    def render(self, render_id, srt, cancel_event=None, max_bytes=None, reserve_bytes=0):
        render = self.store.render(render_id)
        job = self.store.job(render['job_id'])
        ffmpeg = self.settings.ffmpeg()
        if not ffmpeg:
            self.store.update_render(render_id, 'failed', error='FFmpeg 실행 파일이 없습니다.')
            return
        if cancel_event and cancel_event.is_set():
            self.store.update_render(render_id, 'failed', error='일괄 MP4 생성이 취소되었습니다.')
            return
        folder = self.settings.outputs / render_id
        folder.mkdir(parents=True, exist_ok=True)
        # Filter arguments use a server-owned ASCII basename and cwd, avoiding Windows escaping.
        (folder / 'captions.srt').write_bytes(srt)
        partial, final = folder / 'partial.mp4', folder / 'subtitled.mp4'
        self.store.update_render(render_id, 'rendering')
        font = 'Malgun Gothic' if os.name == 'nt' else 'Noto Sans CJK KR'
        command = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-n',
                   '-i', job['path'], '-map', '0:v:0', '-map', '0:a:0?',
                   '-vf', f"subtitles=filename=captions.srt:charenc=UTF-8:force_style='FontName={font},FontSize=20,Outline=1,MarginV=18'",
                   '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p',
                   '-c:a', 'aac', '-movflags', '+faststart', str(partial)]
        try:
            from .file_safety import regular_media_file
            regular_media_file(job['path'])
            self.process = subprocess.Popen(command, cwd=folder, stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL,
                                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            while self.process.poll() is None:
                if (cancel_event and cancel_event.is_set()) or self.stop_event.is_set():
                    raise DomainError('MP4 생성이 취소되었습니다.')
                if max_bytes and partial.is_file() and partial.stat().st_size > max_bytes:
                    raise DomainError('MP4 파일 용량 제한을 초과했습니다. 영상을 나눠주세요.')
                if shutil.disk_usage(folder).free < reserve_bytes:
                    raise DomainError('MP4 생성 중 디스크 여유 공간이 부족합니다.')
                try:
                    self.process.wait(timeout=.25)
                except subprocess.TimeoutExpired:
                    pass
            code = self.process.returncode
            if code or self.stop_event.is_set() or not partial.is_file() or not partial.stat().st_size:
                raise RuntimeError('FFmpeg rendering failed')
            partial.replace(final)
            self.store.update_render(render_id, 'completed', path=final)
        except Exception as exc:
            logging.error('Render failed (%s)', type(exc).__name__)
            if self.process and self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
            if partial.is_file():
                partial.unlink()  # Only this operation's own incomplete output.
            message = str(exc) if isinstance(exc, DomainError) else 'MP4 생성에 실패했습니다. FFmpeg 필터·한국어 폰트·영상 코덱·디스크 공간을 확인해주세요.'
            self.store.update_render(render_id, 'failed', error=message)
        finally:
            self.process = None
