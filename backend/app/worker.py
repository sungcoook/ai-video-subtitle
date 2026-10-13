import gc
import logging
import queue
import subprocess
import threading
import time
from pathlib import Path

from .store import DomainError


class Worker:
    """One owned thread serializes inference and video rendering."""
    def __init__(self, store, settings, model_factory=None):
        self.store, self.settings = store, settings
        self.model_factory = model_factory
        self.queue = queue.Queue()
        self.stop_event = threading.Event()
        self.thread = None
        self.model = None
        self.model_name = None
        self.process = None

    def start(self):
        self.thread = threading.Thread(target=self.run, name='subtitle-worker', daemon=True)
        self.thread.start()

    def close(self):
        self.stop_event.set()
        if self.process and self.process.poll() is None:
            self.process.terminate()
        self.queue.put(None)
        if self.thread:
            # Retain the OS instance lock until this thread has actually stopped.
            self.thread.join()

    def submit_batch(self, batch_id):
        self.queue.put(('batch', batch_id))

    def submit_render(self, render_id, srt):
        self.queue.put(('render', render_id, srt))

    def load_model(self, name):
        if self.model_name != name or self.model is None:
            self.model = None
            gc.collect()
            if self.model_factory:
                self.model = self.model_factory(name)
            else:
                from faster_whisper import WhisperModel
                path = self.settings.model_path(name)
                if not path:
                    raise DomainError('로컬 모델 파일이 없습니다. 승인된 모델 반입 경로를 확인해주세요.')
                self.model = WhisperModel(str(path), device='cpu', compute_type='int8',
                                         local_files_only=True, cpu_threads=self.settings.cpu_threads)
            self.model_name = name
        return self.model

    def run(self):
        while not self.stop_event.is_set():
            item = self.queue.get()
            try:
                if item is None:
                    return
                if item[0] == 'batch':
                    self.batch(item[1])
                else:
                    self.render(item[1], item[2])
            except Exception as exc:
                # No media paths or subtitle content in logs.
                logging.error('Worker operation failed (%s)', type(exc).__name__)
                if item and item[0] == 'batch':
                    for job in self.store.batch(item[1])['jobs']:
                        if job['state'] in ('processing', 'queued'):
                            self.store.update_job(job['id'], state='failed', error='작업 오류가 발생했습니다. 앱 환경을 확인해주세요.', finished=time.time())
                    self.store.finish_batch(item[1])
                elif item:
                    self.store.update_render(item[1], 'failed', error='렌더링 저장 오류가 발생했습니다.')
            finally:
                self.queue.task_done()

    def batch(self, batch_id):
        for public in self.store.batch(batch_id)['jobs']:
            if self.stop_event.is_set():
                break
            if public['state'] != 'queued':
                continue
            job = self.store.job(public['id'])
            self.store.update_job(job['id'], state='processing', started=time.time(), error=None)
            try:
                model = self.load_model(job['model'])
                options = {'language': 'ko', 'beam_size': 5, 'vad_filter': True}
                if job['interval_seconds'] is not None:
                    options['word_timestamps'] = True
                generator, info = model.transcribe(job['path'], **options)
                segments, processed = [], 0
                duration = job['duration'] or info.duration
                for segment in generator:
                    if self.stop_event.is_set():
                        raise InterruptedError()
                    processed = min(max(processed, segment.end), duration)
                    self.store.update_job(job['id'], processed=processed,
                                          progress=min(.99, processed / duration) if duration > 0 else 0)
                    text = segment.text.strip()
                    if text:
                        original = {'start': segment.start, 'end': segment.end, 'text': text}
                        words = getattr(segment, 'words', None)
                        if words:
                            original['words'] = [{'start': w.start, 'end': w.end, 'word': w.word} for w in words]
                        segments.append(original)
                self.store.complete(job['id'], segments)
            except Exception as exc:
                error = ('로컬 모델을 불러올 수 없습니다. 모델 파일과 메모리를 확인해주세요.'
                         if self.model_name != job['model'] else
                         '영상 처리에 실패했습니다. 오디오·파일 손상·메모리를 확인하고 재시도해주세요.')
                if isinstance(exc, InterruptedError):
                    error = '앱 종료로 작업이 중단되었습니다. 재시도해주세요.'
                logging.error('Inference failed (%s)', type(exc).__name__)
                self.store.update_job(job['id'], state='failed', error=error, finished=time.time())
        self.store.finish_batch(batch_id)

    def render(self, render_id, srt):
        render = self.store.render(render_id)
        job = self.store.job(render['job_id'])
        ffmpeg = self.settings.ffmpeg()
        if not ffmpeg:
            self.store.update_render(render_id, 'failed', error='FFmpeg 실행 파일이 없습니다.')
            return
        folder = self.settings.outputs / render_id
        folder.mkdir(parents=True, exist_ok=True)
        # Filter arguments use a server-owned ASCII basename and cwd, avoiding Windows escaping.
        (folder / 'captions.srt').write_bytes(srt)
        partial, final = folder / 'partial.mp4', folder / 'subtitled.mp4'
        self.store.update_render(render_id, 'rendering')
        command = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-n',
                   '-i', job['path'], '-map', '0:v:0', '-map', '0:a:0?',
                   '-vf', "subtitles=filename=captions.srt:charenc=UTF-8:force_style='FontName=Malgun Gothic,FontSize=20,Outline=1,MarginV=18'",
                   '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p',
                   '-c:a', 'aac', '-movflags', '+faststart', str(partial)]
        try:
            self.process = subprocess.Popen(command, cwd=folder, stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL,
                                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            code = self.process.wait()
            if code or self.stop_event.is_set() or not partial.is_file() or not partial.stat().st_size:
                raise RuntimeError('FFmpeg rendering failed')
            partial.replace(final)
            self.store.update_render(render_id, 'completed', path=final)
        except Exception as exc:
            logging.error('Render failed (%s)', type(exc).__name__)
            if partial.is_file():
                partial.unlink()  # Only this operation's own incomplete output.
            self.store.update_render(render_id, 'failed', error='MP4 생성에 실패했습니다. FFmpeg 필터·한국어 폰트·영상 코덱·디스크 공간을 확인해주세요.')
        finally:
            self.process = None
