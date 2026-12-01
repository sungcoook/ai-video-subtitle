"""
worker.py - 음성 인식·목차·요약·구간 다시 인식·MP4 렌더를 한 줄로 세워 처리하는 단일 작업 스레드.

전체 흐름에서의 위치:
  main.create_app 이 Worker 하나를 만들고 start() 로 스레드 'subtitle-worker' 를 띄운다.
  API(시작·재시도·구간 다시 인식·MP4 생성)와 Analyses·Summaries·ClipRetries 가 submit_*() 로 큐에 넣고,
  이 스레드만 꺼내 실행한다. 결과는 Store(DB)에 저장되어 처리 현황·검토 화면에 나타난다.

핵심 원칙:
  1. 단일 직렬 스레드. 무거운 추론과 렌더는 언제나 이 스레드 하나에서만 돈다(동시에 두 모델을 쓰지 않음).
  2. 영상별 처리 순서는 STT → 목차 경계 → 목차 제목 → 전체 요약이다(ENGINEERING 5.1).
     한 영상의 네 단계를 다 끝낸 뒤에야 다음 영상의 STT 를 시작한다.
  3. 모델 해제 규칙.
     - STT 모델은 목차 단계 전에 버린다(prepare_text_model).
     - 텍스트 모델(LLM)은 두 개가 동시에 메모리에 있으면 안 된다(release_text_models).
     - 큐가 비면 텍스트 모델도 모두 닫는다.
  4. 정지·일시중지.
     - 사용자 정지: job.state='stop_requested' → 다음 checkpoint() 에서 JobStopped → acknowledge_stop.
     - 일시중지(묶음 state 가 running 이 아님): 지금 돌고 있는 네이티브 단계는 끝까지 두고,
       시작하지 않은 단계와 뒤 영상은 그대로 남겨 재시작할 때 이어서 한다.
     - 앱 종료(stop): 실행 중인 묶음을 먼저 일시중지로 바꾼 뒤 stop_event 를 켠다. 그래서 지금 영상은
       JobStopped 로 멈추고 묶음은 stopped 로 남아 다음 실행에서 재시작할 수 있다.
       stop_event 만 켜진 경우(테스트·DB 오류)는 InterruptedError 로 현재 작업을 실패 처리한다.
  5. 건강 상태(health).
     - recovering: 실패 상태를 DB 에 기록하는 중. 그동안 새 작업을 받지 않는다.
     - fault: 실패 상태조차 저장하지 못했거나 모델 해제에 실패함. 이후 모델·파일 쓰기를 모두 멈추고
       서버 재시작을 안내한다(state='blocked').

큐 항목 형식:
  (JOB_BATCH, batch_id) / (JOB_ANALYSIS, run_id) / (JOB_SUMMARY, run_id) / (JOB_CLIP_RETRY, run_id)
  (JOB_RENDER, render_id, srt 바이트, cancel_event, max_bytes, reserve_bytes)
  None 은 종료 신호다(close).

의존:
    store             - 작업·묶음·렌더 상태 저장
    checkpoints       - 확정 디코딩 창 단위 재개(checkpoint_manager, _process_job 안에서 지연 import)
    media_probe       - require_audio_track (모델 로딩 전 오디오 트랙 재검사)
    recognition_model - create_whisper_model
    workflow_status   - snapshot (처리 현황 화면용 진행 상태, 지연 import)
"""
import gc
import logging
import os
import queue
import shutil
import subprocess
import threading
import time
from collections import deque

from .diagnostics import describe
from . import compute_device, stage_times
from .errors import DomainError, JobStopped
# 테스트가 backend.app.worker.require_audio_track 을 patch 하므로 모듈 수준에서 import 해 둔다.
from .media_probe import require_audio_track
from .subtitle_import import is_subtitle_source, parse_subtitle
from .states import DERIVED_PENDING_STATES, DERIVED_TABLES
from .store_schema import table_names

# ---------------------------------------------------------------------------
# 큐 항목 종류와 상수
# ---------------------------------------------------------------------------

JOB_BATCH = 'batch'               # 묶음(여러 영상) 처리
JOB_ANALYSIS = 'analysis'         # 목차 생성 요청 하나
JOB_SUMMARY = 'summary'           # 전체 요약 요청 하나
JOB_QUESTION = 'question'         # 문제 생성 요청 하나
JOB_CLIP_RETRY = 'clip_retry'     # 구간 다시 인식 요청 하나
JOB_RENDER = 'render'             # 자막 입힌 MP4 렌더 하나

IDLE_POLL_SECONDS = 5             # 큐가 비었을 때 pending 요청을 다시 살펴보는 간격(ENGINEERING 5.1)
RECOVERY_ATTEMPTS = 2             # 실패 상태 기록 재시도 횟수(추론은 다시 하지 않음)
RECOVERY_RETRY_DELAY = .1         # 재시도 사이 대기(초)
RENDER_POLL_SECONDS = .25         # FFmpeg 진행 중 취소·용량·디스크 검사 간격(초)
RENDER_TERMINATE_GRACE = 5        # terminate 후 kill 하기 전 기다리는 시간(초)
WHISPER_WEIGHTS = 'model.bin'     # CTranslate2 변환 가중치 파일. 크기·수정 시각이 바뀌면 모델을 다시 연다
GPU_WARMUP_SAMPLES = 16000        # GPU 로드 직후 시험 인식할 무음 길이(16kHz 1초). 경험적 값(GPU PC 검증 스크립트)

# 처리 중이 아닌 영상의 화면 단계 표시(처리 현황 progress_snapshot)
HEARD_TAIL = 60                     # SSE 로 보내는 실시간 미리보기 줄 수(1초에 이보다 많이 나오면 화면이 건너뛴다)
HEARD_FIELDS = ('heard', 'heard_count', 'heard_epoch')
PHASE_BY_JOB_STATE = {'completed': 'completed', 'failed': 'failed', 'waiting': 'queued', 'queued': 'queued'}

# MP4 렌더 자막 필터. 파일 이름은 서버가 만든 ASCII 이름을 cwd 기준으로 써서 Windows 경로 이스케이프를 피한다.
SUBTITLE_FILTER = ("subtitles=filename=captions.srt:charenc=UTF-8:"
                   "force_style='FontName={font},FontSize=20,Outline=1,MarginV=18'")


def subtitle_filter():
    """렌더 시점의 OS 에 맞는 자막 필터. Windows 는 맑은 고딕, Linux(Rocky)는 Noto Sans CJK KR."""
    return SUBTITLE_FILTER.format(font='Malgun Gothic' if os.name == 'nt' else 'Noto Sans CJK KR')


def render_environment(folder, fonts):
    """FFmpeg 실행 환경 변수. fonts(받아 둔 글꼴 폴더)가 있으면 fontconfig 가 그 폴더도 보게 하고, 없으면 None(그대로 상속).

    자막 필터의 fontsdir 대신 FONTCONFIG_FILE 을 쓴다: 필터 인자에 절대 경로를 넣으면 ':'·작은따옴표 이스케이프가
    필요하다(SUBTITLE_FILTER 가 cwd 기준 ASCII 이름만 쓰는 이유와 같음). 설정 파일은 렌더 폴더에 매번 쓰므로
    앱 폴더를 다른 PC(Windows → Rocky)로 옮겨도 경로가 맞다. 시스템 설정(/etc/fonts)도 함께 읽어 다른 글꼴은 그대로다.
    """
    if fonts is None:
        return None
    from xml.sax.saxutils import escape
    config = folder / 'fonts.conf'
    config.write_text('<?xml version="1.0"?>\n<!DOCTYPE fontconfig SYSTEM "fonts.dtd">\n<fontconfig>\n'
                      '  <include ignore_missing="yes">/etc/fonts/fonts.conf</include>\n'
                      f'  <dir>{escape(str(fonts.resolve()))}</dir>\n</fontconfig>\n', encoding='utf-8')
    return {**os.environ, 'FONTCONFIG_FILE': str(config.resolve())}


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------

class Worker:
    """추론과 영상 렌더를 직렬로 처리하는 단일 스레드 소유자.

    호출: main.create_app (생성·start·close), API 라우트와 각 서비스(submit_*)
    주의: 스레드 사이에 공유되는 activity·fault·recovering 은 activity_lock 으로만 읽고 쓴다.
          analyses·summaries·clip_retries 는 생성 뒤 main 이 붙여 준다(None 일 수 있음).
    """

    def __init__(self, store, settings, model_factory=None):
        self.store = store
        self.settings = settings
        self.model_factory = model_factory   # 테스트가 주입하는 가짜 STT 모델 생성기
        self.queue = queue.Queue()
        self.analyses = None
        self.summaries = None
        self.questions = None
        self.clip_retries = None
        self.stop_event = threading.Event()
        self.thread = None
        # 지금 메모리에 있는 STT 모델과 그 신원(같은 키면 다시 불러오지 않는다)
        self.model = None
        self.model_name = None
        self.model_key = None
        self.model_cpu_threads = None
        self.model_device = None             # 지금 STT 모델이 올라간 장치('cuda'·'cpu'). 모델이 없으면 None
        self.process = None                  # 실행 중인 FFmpeg 프로세스
        self.activity_lock = threading.Lock()
        self.activity = {}                   # job_id → 화면용 처리 단계·시각(DB 에 저장하지 않음)
        self.fault = None
        self.recovering = False
        # 묶음 처리 안에서 바로 실행 중인 목차·요약 요청. 실패하면 그 요청도 함께 실패로 기록한다.
        self.inline_operation = None

    # -----------------------------------------------------------------------
    # 상태 조회
    # -----------------------------------------------------------------------

    def health(self):
        """작업 스레드 상태. /api/config 의 worker 항목과 처리 현황(progress_snapshot)에 실린다.

        state: blocked(fault) / recovering / ready / stopped
        accepting 이 False 면 새 작업 요청은 503 으로 거절된다(ensure_available).
        """
        with self.activity_lock:
            fault = dict(self.fault) if self.fault else None
            recovering = self.recovering
        alive = bool(self.thread and self.thread.is_alive())
        if fault:
            state = 'blocked'
            error = fault['message']
        elif recovering:
            state = 'recovering'
            error = '작업 오류 복구 중입니다. 실패 상태 기록을 확인하고 있습니다.'
        else:
            state = 'ready' if alive else 'stopped'
            error = None
        return {
            'alive': alive,
            'accepting': alive and not fault and not recovering and not self.stop_event.is_set(),
            'state': state,
            'error': error,
            'cpu': {
                'logical_processors': os.cpu_count() or 1,
                'configured_threads': self.settings.cpu_threads,
                'loaded_model_threads': self.model_cpu_threads if self.model is not None else None,
            },
            # 엔진별 GPU 사용 여부와 CPU 로 도는 이유(compute_device). 화면은 쓰지 않고 진단용이다.
            'device': compute_device.state(),
        }

    def ensure_available(self):
        """새 작업을 받을 수 없으면 화면에 보여 줄 이유와 함께 503 을 던진다."""
        if not self.health()['accepting']:
            raise DomainError(self.health()['error'] or '작업 스레드가 준비되지 않았습니다. 서버 상태를 확인해주세요.',
                              503)

    def set_phase(self, job_id, phase, progress=False, heard=None):
        """영상의 화면용 처리 단계를 기록한다(메모리만, DB 저장 없음).

        phase_started 는 단계가 바뀔 때만 갱신한다. progress=True 면 '진행이 실제로 있었던 시각'을 남겨
        화면이 멈춤 여부를 판단한다. 모델 로딩을 시작하면 이전 진행 시각과 미리보기 글을 지운다.
        heard - 방금 인식된 segment 글(처리 중 화면의 실시간 미리보기). 최근 HEARD_TAIL 줄만 남기고
                heard_count 는 이번 실행에서 받은 전체 줄 수다. heard_epoch 가 바뀌면 화면은 처음부터 다시 그린다.
        """
        now = time.time()
        with self.activity_lock:
            item = self.activity.setdefault(job_id, {})
            changed = item.get('processing_phase') != phase
            if changed:
                item.update(processing_phase=phase, phase_started=now)
            if phase == 'model_loading':
                item.pop('progress_updated', None)
                item.update(heard=deque(maxlen=HEARD_TAIL), heard_count=0, heard_epoch=now)
            if progress:
                item['progress_updated'] = now
            if heard:
                item.setdefault('heard', deque(maxlen=HEARD_TAIL)).append(heard)
                item['heard_count'] = item.get('heard_count', 0) + 1
                item.setdefault('heard_epoch', now)
        if changed and phase in stage_times.STAGE_BY_WORKER_PHASE:
            stage_times.enter_safely(self.store, job_id, stage_times.STAGE_BY_WORKER_PHASE[phase])

    def progress_snapshot(self, batch):
        """처리 현황 화면(GET·SSE)용 묶음 진행 상태를 만든다. 읽기 전용이며 예상 퍼센트를 지어내지 않는다.

        입력: batch - store.batch() 결과
        출력: batch 에 영상별 processing_phase·workflow_*·worker(health) 를 더한 사전.
              목차·요약 상태를 읽지 못하면 workflow_state='unavailable' 과 storage_error 로 대신 알린다.
        """
        with self.activity_lock:
            activity = {job['id']: dict(self.activity.get(job['id'], {})) for job in batch['jobs']}
            for status in activity.values():
                if 'heard' in status:
                    status['heard'] = list(status['heard'])   # deque 는 worker 스레드가 계속 덧붙인다
        jobs = []
        for job in batch['jobs']:
            status = activity[job['id']]
            if job['state'] != 'processing':
                status['processing_phase'] = PHASE_BY_JOB_STATE.get(job['state'], job['state'])
                for key in HEARD_FIELDS:              # 미리보기 글은 인식 중일 때만 보낸다
                    status.pop(key, None)
            jobs.append({**job, **status})
        from .workflow_status import snapshot   # 테스트가 workflow_status.snapshot 을 patch 한다
        try:
            if batch.get('storage_error'):
                raise OSError('Snapshot unavailable')
            result = snapshot(self.store, {**batch, 'jobs': jobs}, self.analyses, self.summaries,
                              self.questions)
        except Exception as exc:
            logging.error('Workflow progress read failed (%s)', describe(exc))
            unavailable = [{**job, 'workflow_state': 'unavailable', 'workflow_phase': 'workflow_unavailable'}
                           for job in jobs]
            result = {**batch, 'jobs': unavailable, 'workflow_completed': 0,
                      'storage_error': batch.get('storage_error')
                      or '목차·요약 진행 상태를 읽지 못했습니다. 디스크·DB 상태를 확인해주세요.'}
        return {**result, 'worker': self.health()}

    # -----------------------------------------------------------------------
    # 시작·종료와 작업 제출
    # -----------------------------------------------------------------------

    def start(self):
        self.thread = threading.Thread(target=self.run, name='subtitle-worker', daemon=True)
        self.thread.start()

    def stop(self):
        """앱 종료 신호. 실행 중인 묶음을 일시중지로 바꾼 뒤 stop_event 를 켠다.

        호출: 화면 '서버 종료'(main.shutdown_server), close(lifespan 종료·Ctrl+C)
        왜: stop_event 만 켜면 지금 영상은 failed·묶음은 interrupted 가 되고, 다음 시작의 recover 가
            대기 영상까지 failed 로 바꿔 재시작·작업 초기화가 모두 막혔다(영상마다 재시도해야 했다).
        """
        if self.stop_event.is_set():
            return
        try:
            with self.store.connection() as db:
                running = [row['id'] for row in db.execute("SELECT id FROM batches WHERE state='running'")]
            for batch_id in running:
                self.store.request_stop(batch_id)
        except Exception as exc:
            # DB 를 못 써도 종료는 계속한다. 남은 상태는 다음 시작의 recover 가 정리한다.
            logging.warning('Shutdown pause failed (%s)', describe(exc))
        self.stop_event.set()

    def close(self):
        """서버 종료(lifespan)에서 부른다. 텍스트 모델·FFmpeg 를 닫고 스레드가 끝날 때까지 기다린다."""
        self.stop()
        for _, service in reversed(self._text_services()):
            if service:
                service.close()
        process = self.process   # Worker 스레드가 렌더를 끝내며 None 으로 바꿀 수 있어 한 번만 읽는다
        if process and process.poll() is None:
            process.terminate()
        self.queue.put(None)
        if self.thread:
            # 스레드가 실제로 멈출 때까지 OS 인스턴스 잠금을 놓지 않기 위해 기다린다.
            self.thread.join()

    def submit_batch(self, batch_id):
        self.ensure_available()
        self.queue.put((JOB_BATCH, batch_id))

    def submit_analysis(self, run_id):
        self.ensure_available()
        self.queue.put((JOB_ANALYSIS, run_id))

    def submit_summary(self, run_id):
        self.ensure_available()
        self.queue.put((JOB_SUMMARY, run_id))

    def submit_question(self, run_id):
        self.ensure_available()
        self.queue.put((JOB_QUESTION, run_id))

    def submit_clip_retry(self, run_id):
        self.ensure_available()
        self.queue.put((JOB_CLIP_RETRY, run_id))

    def submit_render(self, render_id, srt, cancel_event=None, max_bytes=None, reserve_bytes=0):
        self.ensure_available()
        self.queue.put((JOB_RENDER, render_id, srt, cancel_event, max_bytes, reserve_bytes))

    # -----------------------------------------------------------------------
    # 모델 적재·해제
    # -----------------------------------------------------------------------

    def _text_services(self):
        """(작업 종류, 서비스) 를 실행 순서(목차 → 요약 → 문제)로. 서비스는 main 이 생성 뒤에 붙여 없으면 None 이다."""
        return ((JOB_ANALYSIS, self.analyses), (JOB_SUMMARY, self.summaries), (JOB_QUESTION, self.questions))

    def release_text_models(self, keep=None):
        """목차·요약 서비스가 들고 있는 텍스트 모델(LLM)을 닫는다. keep 으로 넘긴 모델만 남긴다.

        왜: 단계를 바꾸는 것은 이 직렬 Worker 뿐이며, LLM 두 개가 동시에 메모리에 있으면 안 된다.
            두 서비스가 같은 모델 객체를 공유하면 한 번만 닫는다.
        주의: 닫기에 실패하면 메모리 상태를 믿을 수 없으므로 fault 로 새 추론을 막고 503 을 던진다.
        """
        seen = set()
        for _, service in self._text_services():
            if service and service.model is not keep and id(service.model) not in seen:
                seen.add(id(service.model))
                try:
                    service.model.close()
                except Exception as exc:
                    with self.activity_lock:
                        self.fault = {'message': '이전 분석 모델을 해제하지 못해 새 추론을 중단했습니다. 서버를 정상 재시작해주세요.'}
                    raise DomainError(self.fault['message'], 503) from exc

    def prepare_text_model(self, service):
        """목차·요약 단계 직전에 STT 모델을 버리고, service 의 모델을 뺀 나머지 LLM 을 닫는다."""
        self._drop_speech_model()
        self.release_text_models(keep=service.model)

    def load_model(self, name, repo_id=None):
        """작업에 저장된 STT 모델을 불러온다. 같은 모델·파일·스레드 수·장치면 이미 있는 것을 다시 쓴다.

        입력: name - 'small'·'medium'·'turbo' (config.ACTIVE_MODELS), repo_id - 작업에 저장된 저장소 ID
        장치: compute_device 가 GPU 를 허용하면 GPU 로 올려 보고, 실패하면 CPU int8 로 올린다(ENGINEERING 5.5).
        주의: 로컬 파일이 없으면 다른 모델로 대체하지 않고 실패시킨다(사용자 확정 요구).
        """
        from .config import ACTIVE_MODELS, MODEL_REPOS
        if name not in ACTIVE_MODELS:
            raise DomainError('Small·Medium·Large(Turbo)만 지원합니다. 새 작업으로 시작해주세요.', 409)
        repo_id = repo_id or MODEL_REPOS[name]
        path = self.settings.model_path(name, repo_id)
        signature = None
        if path:
            weights = (path / WHISPER_WEIGHTS).stat()
            signature = (weights.st_size, weights.st_mtime_ns)
        key = (name, repo_id, str(path), signature, self.settings.cpu_threads)
        # 장치를 키에 넣는다. 없으면 GPU 실패로 끈 뒤에도 깨진 GPU 모델을 그대로 다시 쓴다.
        wanted = 'cuda' if compute_device.use('whisper') and not self.model_factory else 'cpu'
        if self.model_key == (*key, wanted) and self.model is not None:
            return self.model

        # 새 모델을 만들기 전에 이전 모델을 먼저 놓아 두 모델이 겹쳐 메모리에 올라가지 않게 한다.
        self._drop_speech_model()
        device = 'cpu'
        if self.model_factory:
            self.model = self.model_factory(name)
        else:
            if not path:
                raise DomainError(f'로컬 모델 파일이 없습니다: {repo_id}. 다른 모델로 대체하지 않습니다.')
            from .recognition_model import create_whisper_model
            if wanted == 'cuda':
                self.model = self._load_on_gpu(create_whisper_model, path)
            if self.model is None:
                self.model = create_whisper_model(str(path), device='cpu', compute_type='int8',
                                                  local_files_only=True, cpu_threads=self.settings.cpu_threads)
            else:
                device = 'cuda'
        self.model_name = name
        self.model_key = (*key, device)
        self.model_cpu_threads = self.settings.cpu_threads
        self.model_device = device
        if device == 'cuda':
            logging.getLogger('uvicorn.error').info(
                'GPU inference: model=%s compute_type=%s', name, compute_device.WHISPER_COMPUTE_TYPE)
        else:
            logging.getLogger('uvicorn.error').info(
                'CPU inference: model=%s threads=%s logical_processors=%s',
                name, self.model_cpu_threads, os.cpu_count() or 1)
        return self.model

    def _load_on_gpu(self, create_whisper_model, path):
        """모델을 GPU 에 올리고 무음 1초를 시험 인식한다. 실패하면 GPU 음성 인식을 끄고 None 을 돌려준다.

        왜 시험 인식: 모델 객체는 만들어져도 cuBLAS 를 못 찾거나 GPU 가 지원되지 않으면 첫 연산에서야 오류가 난다.
            영상을 인식하기 전에 여기서 걸러 CPU 로 넘긴다. generator 를 끝까지 돌려야 실제 연산이 일어난다.
        """
        try:
            model = create_whisper_model(str(path), device='cuda', compute_type=compute_device.WHISPER_COMPUTE_TYPE,
                                         local_files_only=True, cpu_threads=self.settings.cpu_threads)
            import numpy
            segments, _ = model.transcribe(numpy.zeros(GPU_WARMUP_SAMPLES, dtype=numpy.float32),
                                           language='ko', beam_size=1, vad_filter=False)
            list(segments)
            return model
        except Exception as exc:
            compute_device.disable('whisper', describe(exc))
            gc.collect()
            return None

    def speech_gpu_failed(self, exc):
        """GPU 로 인식하다 난 오류(exc)면 GPU 음성 인식을 끄고 모델을 버린 뒤 True 를 돌려준다.

        호출: _process_job, ClipRetries (True 면 load_model 을 다시 불러 CPU 로 한 번만 다시 한다)
        주의: 정지·종료·검증 오류(JobStopped·InterruptedError·DomainError)는 호출한 쪽이 먼저 걸러 여기로 넘기지 않는다.
        """
        if self.model_device != 'cuda':
            return False
        compute_device.disable('whisper', describe(exc))
        self._drop_speech_model()
        return True

    def _drop_speech_model(self):
        if self.model_device == 'cuda':
            # GC 를 기다리지 않고 VRAM 을 바로 돌려준다(곧 임베딩·Qwen 이 같은 GPU 를 쓴다).
            try:
                self.model.model.unload_model()
            except Exception as exc:
                logging.warning('GPU speech model unload failed (%s)', describe(exc))
        self.model = self.model_name = self.model_key = None
        self.model_cpu_threads = None
        self.model_device = None
        gc.collect()

    # -----------------------------------------------------------------------
    # 스레드 본체
    # -----------------------------------------------------------------------

    def run(self):
        """큐에서 항목을 하나씩 꺼내 처리한다. 큐가 IDLE_POLL_SECONDS 동안 비면 pending 작업을 다시 살핀다."""
        while not self.stop_event.is_set():
            try:
                item = self.queue.get(timeout=IDLE_POLL_SECONDS)
            except queue.Empty:
                if self.analyses and not self.stop_event.is_set():
                    self._resume_idle_work()
                continue
            try:
                if item is None:
                    return
                if self.fault:
                    # 상태를 잃은 뒤에는 모델·파일 쓰기를 더 하지 않는다. 큐만 비운다.
                    continue
                self._dispatch(item)
            except Exception as exc:
                # 로그에 미디어 경로나 자막 내용을 남기지 않는다.
                logging.error('Worker operation failed (%s)', describe(exc))
                if item:
                    self._recover_safely(item, exc)
            finally:
                if self.queue.empty():
                    try:
                        self.release_text_models()
                    except Exception as cleanup:
                        # release_text_models 가 이미 fault 로 다음 추론을 막았다.
                        # 닫기에 실패해도 복구·큐 정리는 계속 돌아야 한다.
                        logging.error('Text model cleanup failed (%s)', describe(cleanup))
                    # 마지막 영상이 음성 인식에서 실패하는 등 목차 단계로 가지 않으면 STT 모델이 다음 작업까지 남았다.
                    self._drop_speech_model()
                if item and item[0] == JOB_BATCH:
                    # 끝난 영상의 진행 표시는 Store 스냅숏에서 다시 만든다. 지난 작업 기록을 쌓아 두지 않는다.
                    with self.activity_lock:
                        self.activity.clear()
                self.queue.task_done()

    def _dispatch(self, item):
        """큐 항목 종류별 실행. 각 종류에 맞게 모델을 먼저 정리한 뒤 실행한다."""
        kind = item[0]
        if kind in (JOB_ANALYSIS, JOB_SUMMARY, JOB_QUESTION):
            service = dict(self._text_services())[kind]
            self.prepare_text_model(service)
            service.execute(item[1])
            # 큐로 들어온 단독 실행 중에 일시중지됐으면 그 묶음을 처리하는 루프가 없으므로 여기서 stopped 로 확정한다.
            # 단일 Worker 라 지금 처리 중인 영상은 없다(request_stop 이 대기 영상은 이미 stopped 로 바꿨다).
            with self.store.connection() as db:
                waiting = [row['id'] for row in db.execute("SELECT id FROM batches WHERE state='stop_requested'")]
            for batch_id in waiting:
                self.store.finish_batch(batch_id)
        elif kind == JOB_CLIP_RETRY:
            self.release_text_models()
            try:
                self.clip_retries.execute(item[1])
            finally:
                self._drop_speech_model()
        elif kind == JOB_BATCH:
            self.release_text_models()
            # 항목의 묶음 ID 가 아니라 시작 순서대로 돈다(_run_batches 의 '왜' 참고).
            self._run_batches()
        else:
            self.release_text_models()
            self.render(*item[1:])

    def _resume_idle_work(self):
        """큐가 비었을 때: running 묶음을 이어서 처리하고, 남은 목차·요약 요청을 다시 큐에 올린다.

        왜: 로컬 모델이 없어 pending 으로 남은 영상은 그 영상의 남은 단계를 다른 영상의 STT 보다 먼저
            이어서 해야 한다(영상 단위 순서 보장).
        """
        try:
            self._run_batches()
            if self.fault:
                return
            for _, service in self._text_services():
                if service:
                    service.recover()
        except Exception as exc:
            logging.error('Analysis request scan failed (%s)', describe(exc))

    def _run_batches(self):
        """running 묶음을 시작한 순서(queued_at, 같으면 만든 순서)대로 처리한다. 큐의 묶음 항목과 유휴 재개가 같이 쓴다.

        왜: 큐 항목 순서는 시작 순서와 어긋날 수 있다. 일시중지했다 재시작한 묶음은 새 항목이 뒤에 붙지만
            옛 항목도 남아 먼저 시작한 묶음을 앞질렀다. 그래서 항목은 '처리할 묶음이 생겼다'는 신호로만 쓰고
            순서는 DB 로 정한다. 남은 옛 항목은 처리할 running 묶음이 없어 그냥 지나간다.
        주의: 실패는 그 묶음만 복구하고 다음 묶음으로 간다. 목록은 만든 시각 역순이라 다시 정렬한다.
        """
        order = sorted(self.store.batches(), key=lambda item: (item.get('queued_at') or 0, item['created']))
        for batch in order:
            if self.stop_event.is_set() or self.fault:
                return
            if batch['state'] != 'running':
                continue
            try:
                self.batch(batch['id'])
            except Exception as exc:
                logging.error('Worker operation failed (%s)', describe(exc))
                self._recover_safely((JOB_BATCH, batch['id']), exc)

    # -----------------------------------------------------------------------
    # 실패 기록(복구)
    # -----------------------------------------------------------------------

    def _recover_operation(self, item, *, cause=None, recovery_attempt=None):
        """실패한 큐 항목의 상태를 '실패'로 DB 에 기록한다. 추론이나 완료된 작업은 다시 하지 않는다.

        묶음이면: 처리 중이던 인라인 목차·요약도 실패로 적고, processing·queued 영상을 실패로 바꾸고,
        정지 요청을 확인 처리한 뒤 묶음을 끝낸다.
        """
        kind, target = item[0], item[1]
        if kind == JOB_CLIP_RETRY:
            self.clip_retries.failed(target)
        elif kind == JOB_ANALYSIS:
            self.analyses.storage_failed(target)
        elif kind == JOB_SUMMARY:
            self.summaries.storage_failed(target, cause=cause, recovery_attempt=recovery_attempt)
        elif kind == JOB_QUESTION:
            self.questions.storage_failed(target, cause=cause, recovery_attempt=recovery_attempt)
        elif kind == JOB_BATCH:
            if self.inline_operation:
                self._recover_operation(self.inline_operation, cause=cause,
                                        recovery_attempt=recovery_attempt)
                self.inline_operation = None
            # store.batch() 를 쓰지 않는다. 휴지통(410)·모델 이력 오류로 실패한 묶음이면 복구도 같은 이유로 실패해
            # Worker 가 fault 로 멈췄다. 실패 기록에는 영상 ID·상태만 있으면 된다.
            with self.store.connection() as db:
                jobs = db.execute('SELECT id, state FROM jobs WHERE batch_id=? ORDER BY position', (target,)).fetchall()
            for job in jobs:
                if job['state'] in ('processing', 'queued'):
                    self.store.fail_job(job['id'], '작업 오류로 중단되었습니다. 상태를 확인한 뒤 재시도해주세요.')
                # 조건부 쓰기라 이 스냅숏이 아니라 DB 의 현재 상태를 다시 확인한다.
                self.store.acknowledge_stop(job['id'])
            self.store.finish_batch(target)
        else:   # JOB_RENDER
            self.store.update_render(target, 'failed', error='렌더링 저장 오류가 발생했습니다.')

    def _recover_safely(self, item, original):
        """실패 상태 기록을 RECOVERY_ATTEMPTS 번까지 시도한다. 그래도 안 되면 fault 로 Worker 를 멈춘다.

        재시도하는 것은 '실패 기록'뿐이며 추론이나 완료된 작업은 다시 하지 않는다.
        기록하는 동안 recovering=True 라 새 작업 요청은 거절된다.
        """
        with self.activity_lock:
            self.recovering = True
        for attempt in range(RECOVERY_ATTEMPTS):
            try:
                self._recover_operation(item, cause=original, recovery_attempt=attempt + 1)
                with self.activity_lock:
                    self.recovering = False
                return
            except Exception as recovery:
                logging.error('Worker recovery failed: operation=%s recovery=%s attempt=%s',
                              describe(original), describe(recovery), attempt + 1)
                # 첫 실패는 잠깐 기다렸다 한 번 더 시도한다(종료 중이면 바로 fault).
                if not attempt and not self.stop_event.wait(RECOVERY_RETRY_DELAY):
                    continue
                with self.activity_lock:
                    self.fault = {'message': '작업 상태를 저장하지 못해 처리를 중단했습니다. 디스크 공간·DB 권한을 확인한 뒤 서버를 정상 재시작해주세요.'}
                    self.recovering = False
                return

    # -----------------------------------------------------------------------
    # 묶음 처리: 영상 하나씩 STT → 목차 → 제목 → 요약
    # -----------------------------------------------------------------------

    def batch(self, batch_id):
        """묶음의 영상을 순서대로 처리한다. 한 영상의 파생 단계까지 끝나야 다음 영상으로 간다.

        주의: 파생 단계가 pending(로컬 모델 없음 등)이면 묶음을 running 으로 둔 채 돌아간다.
              다음 유휴 검사(_resume_idle_work)에서 같은 영상부터 이어서 하며, 절대 건너뛰지 않는다.
              초기화(reset) 중 삭제된 묶음이면 조용히 끝낸다.
        """
        try:
            batch = self.store.batch(batch_id)
        except DomainError as exc:
            with self.store.connection() as db:
                removed = db.execute('SELECT 1 FROM reset_intents WHERE batch_id=?', (batch_id,)).fetchone()
            if exc.status == 404 and removed:
                return
            # 차례를 기다리다 일시중지한 뒤 휴지통에 넣은 묶음의 옛 큐 항목. 복원하면 재시작으로 다시 큐에 오른다.
            if exc.status == 410:
                return
            raise
        if batch['state'] != 'running':
            return
        while True:
            for public in batch['jobs']:
                if self.stop_event.is_set():
                    break
                if not self._batch_running(batch_id):
                    break
                if public['state'] == 'queued' and self.store.claim_job(public['id']):
                    if is_subtitle_source(public['name']):
                        # 자막 파일 작업은 음성 인식 없이 자막을 저장하고 곧바로 목차 단계로 간다.
                        self._import_subtitles(self.store.job(public['id']))
                    else:
                        self.release_text_models()
                        self._process_job(self.store.job(public['id']))
                if self.store.job(public['id'])['state'] == 'completed':
                    if not self._finish_video(public['id'], batch_id):
                        self.release_text_models()
                        return
            else:
                # 끝까지 돌았다. 그사이 재시도로 되돌린 앞 영상(queued)이 있으면 묶음을 running 으로 두고 한 번 더 돈다.
                if self.store.finish_batch(batch_id, keep_queued=True):
                    break
                batch = self.store.batch(batch_id)
                continue
            # 앱 종료·일시중지로 멈췄다.
            self.store.finish_batch(batch_id)
            break
        self.release_text_models()

    def _batch_running(self, batch_id):
        # 단계마다·유휴 재시도마다 모든 영상 정보를 다시 읽지 않도록 묶음 상태만 본다.
        with self.store.connection() as db:
            row = db.execute('SELECT state FROM batches WHERE id=?', (batch_id,)).fetchone()
            return bool(row and row['state'] == 'running')

    def _finish_video(self, job_id, batch_id):
        """STT 가 끝난 영상의 목차·요약·문제 단계를 이 스레드에서 바로 실행한다.

        왜 큐에 넣지 않는가: 이 Worker 가 자기 큐를 기다리면 지금 실행 중인 batch 항목이 끝나지 않아
            교착된다. 그래서 recover(enqueue=False) 로 요청 ID 만 받아 그 자리에서 execute 한다.
        출력: True - 다음 영상으로 가도 됨(완료·실패·일시중지, 또는 설정이 바뀌어 사용자가 다시 요청해야 하는 요청)
              False - 요청이 아직 queued·running(pending) 이라 이 영상에서 기다려야 함(모델 파일 없음 등)
        """
        if self._derived_done(job_id):
            return True
        for kind, service in self._text_services():
            if not service or self.stop_event.is_set():
                continue
            # 일시중지는 지금 네이티브 단계가 끝나기를 기다린 뒤, 시작 전 단계와 뒤 영상을 그대로 둔다.
            if not self._batch_running(batch_id):
                return True
            for run_id in service.recover(job_id, enqueue=False) or []:
                self.inline_operation = (kind, run_id)
                self.prepare_text_model(service)
                service.execute(run_id)
                self.inline_operation = None
            # 일시중지로 끊긴 실행은 queued 로 남는다. 기다리지 않고 batch() 가 finish_batch 로 stopped 를 확정하게 한다.
            if not self._batch_running(batch_id):
                return True
            status = service.status(job_id)
            if status['status'] in ('queued', 'running'):
                # CONFIG_CHANGED(요청 뒤 업데이트 등으로 설정이 바뀜)는 사용자가 다시 요청해야 풀린다. 여기서 기다리면
                # 묶음이 영원히 '실행 중'이고 다른 작업도 시작하지 못했다. 이 영상의 남은 단계는 두고 넘어간다.
                return status.get('blocked_reason') == 'CONFIG_CHANGED'
        return True

    def _derived_done(self, job_id):
        """이 영상에 남은 목차·요약 요청(pending·queued·running)이 하나도 없는가. 표가 하나라도 없으면 모른다(False).

        왜: 모델이 없어 뒤 영상에서 기다리는 동안 5초마다 묶음의 끝난 영상 전부를 recover·status(결과 검증·해시)로
            다시 봤다. 남은 요청이 없으면 그 검사는 아무것도 하지 않으므로 DB 한 번 확인으로 건너뛴다.
            다시 요청한 영상은 요청 행이 생기므로 그대로 이어서 처리된다.
        """
        with self.store.connection() as db:
            tables = table_names(db)
            if not tables.issuperset(DERIVED_TABLES):
                return False
            return not any(db.execute(f'SELECT 1 FROM {table} WHERE job_id=? AND state IN {DERIVED_PENDING_STATES} LIMIT 1',
                                      (job_id,)).fetchone() for table in DERIVED_TABLES)

    # -----------------------------------------------------------------------
    # 영상 하나의 음성 인식
    # -----------------------------------------------------------------------

    def _process_job(self, job):
        """claim 한 영상 하나를 음성 인식해 자막을 저장한다.

        호출: batch (단일 Worker 스레드)
        흐름: 정지 확인 → 오디오 트랙 재검사 → 체크포인트 열기 → 모델 로딩 → 인식 → 저장 → 체크포인트 정리
        출력: store.complete(job_id, segments) → 검토 화면 자막. 실패하면 store.fail_job 에 화면용 문구.
        주의: 이 순서는 tests/fixtures/worker_pipeline_baseline.json 에 호출 단위로 고정되어 있다.
              정지 요청은 finally 로 디코더를 닫은 뒤에 acknowledge_stop 한다.
        """
        generator, segments, stopped = None, [], False
        options = self.inference_options(job)

        def checkpoint():
            if self.store.job(job['id'])['state'] == 'stop_requested':
                raise JobStopped()
            if self.stop_event.is_set():
                raise InterruptedError()

        def report_phase(phase, progress=False, heard=None):
            self.set_phase(job['id'], phase, progress, heard)

        try:
            # ── 1. 시작 전 검사와 체크포인트 ──
            checkpoint()
            require_audio_track(job['path'])
            from .checkpoints import checkpoint_manager   # 테스트가 checkpoints.checkpoint_manager 를 patch 한다
            checkpoints = checkpoint_manager(self.store, self.settings, job)
            payload = checkpoints.open(job, options, create=True)

            # ── 2. 모델 로딩 ──
            self.set_phase(job['id'], 'model_loading')
            model = self.load_model(job['model'], job.get('model_repo'))
            checkpoint()
            self.set_phase(job['id'], 'audio_analysis')

            # ── 3. 인식 ──
            if hasattr(model, 'feature_extractor'):
                # 실제 faster-whisper 모델: 확정 디코딩 창 단위로 체크포인트를 남기며 인식한다.
                # 연 payload 를 넘긴다. 다시 열면 원본 영상(수 GB) 전체 SHA-256 을 한 번 더 계산한다.
                try:
                    segments = checkpoints.transcribe(model, job, options, checkpoint, report_phase, payload)
                except (JobStopped, InterruptedError, DomainError):
                    raise
                except Exception as exc:
                    # GPU 연산 오류일 수 있다. 정지 요청이 먼저이고, GPU 로 돌던 중이 아니면 그대로 실패시킨다.
                    checkpoint()
                    if not self.speech_gpu_failed(exc):
                        raise
                    # GPU 를 끄고, 마지막으로 저장한 창부터 CPU 로 이어 한다(메모리의 payload 는 믿지 않고 다시 읽는다).
                    self.set_phase(job['id'], 'model_loading')
                    model = self.load_model(job['model'], job.get('model_repo'))
                    self.set_phase(job['id'], 'audio_analysis')
                    segments = checkpoints.transcribe(model, job, options, checkpoint, report_phase,
                                                      checkpoints.read(job['id']))
            else:
                # 테스트가 주입한 가짜 모델용 경로. 디코더 seek 가 없어 재개 위치를 남기지 않는다.
                generator, info = model.transcribe(job['path'], **options)
                checkpoint()
                self._collect_iterator_segments(job, generator, info, checkpoint, segments)

            # ── 4. 저장과 체크포인트 정리 ──
            checkpoint()
            self.set_phase(job['id'], 'saving')
            self.store.complete(job['id'], segments)
            self.set_phase(job['id'], 'completed', progress=True)
            try:
                checkpoints.cleanup_completed(job['id'])
            except (OSError, DomainError):
                logging.warning('Completed checkpoint cleanup deferred')
        except JobStopped:
            stopped = True
        except Exception as exc:
            self.set_phase(job['id'], 'failed')
            logging.error('Inference failed (%s)', describe(exc))
            self.store.fail_job(job['id'], self._failure_message(job, exc))
        finally:
            # 정지를 확인 처리하기 전에 지연 디코더·generator 를 닫는다.
            # 입력 파일이나 공유 모델 캐시는 지우지 않는다.
            try:
                if generator is not None and hasattr(generator, 'close'):
                    generator.close()
            finally:
                segments.clear()
                generator = None
        stage_times.close_safely(self.store, job['id'])
        if stopped or self.store.job(job['id'])['state'] == 'stop_requested':
            self.store.acknowledge_stop(job['id'])
            self.set_phase(job['id'], 'stopped')

    def _import_subtitles(self, job):
        """claim 한 자막 파일 작업의 자막을 읽어 저장한다(음성 인식·모델·체크포인트 없음).

        호출: batch (단일 Worker 스레드)
        출력: store.complete(job_id, cues) → 검토 화면 자막과 생성 범위에 맞는 목차·요약·문제 요청.
              실패하면 store.fail_job 에 화면용 문구, 일시중지 요청이면 stopped.
        주의: set_phase('saving' 등)를 부르지 않는다. 그 단계는 stage_times 의 '자막 생성' 시간을 여는데,
              이 작업의 처리 현황에는 그 단계가 없다. 그래서 단계 시간도 닫을 것이 없다.
        """
        stopped = False
        try:
            if self.store.job(job['id'])['state'] == 'stop_requested':
                raise JobStopped()
            cues, _ = parse_subtitle(job['path'])
            self.store.complete(job['id'], cues)
        except JobStopped:
            stopped = True
        except Exception as exc:
            logging.error('Subtitle import failed (%s)', describe(exc))
            message = str(exc) if isinstance(exc, DomainError) else '자막 파일을 읽지 못했습니다. 파일을 확인하고 재시도해주세요.'
            self.store.fail_job(job['id'], message)
        if stopped or self.store.job(job['id'])['state'] == 'stop_requested':
            self.store.acknowledge_stop(job['id'])

    def _collect_iterator_segments(self, job, generator, info, checkpoint, segments):
        """주입된 테스트 모델의 segment generator 를 끝까지 읽어 segments 에 원본 자막을 담는다.

        진행률은 지금까지 나온 자막의 끝 시각 / 영상 길이이며 완료 전에는 0.99 를 넘지 않는다.
        """
        processed = 0
        duration = job['duration'] or info.duration
        self.set_phase(job['id'], 'transcription')
        for segment in generator:
            checkpoint()
            processed = min(max(processed, segment.end), duration)
            self.store.update_job(job['id'], processed=processed,
                                  progress=min(.99, processed / duration) if duration > 0 else 0)
            text = segment.text.strip()
            self.set_phase(job['id'], 'transcription', progress=True, heard=text)
            if text:
                original = {'start': segment.start, 'end': segment.end, 'text': text}
                words = getattr(segment, 'words', None)
                if words:
                    original['words'] = [{'start': word.start, 'end': word.end, 'word': word.word}
                                         for word in words]
                segments.append(original)

    def _failure_message(self, job, exc):
        """인식 실패를 화면에 보여 줄 문구로 바꾼다. 모델을 아직 못 불러왔으면 모델 문제로 안내한다."""
        if isinstance(exc, InterruptedError):
            return '앱 종료로 작업이 중단되었습니다. 재시도해주세요.'
        if isinstance(exc, DomainError):
            return str(exc)
        if self.model_name != job['model']:
            return (f"로컬 모델을 불러올 수 없습니다: {job.get('model_repo', job['model'])}. "
                    "파일·실행 환경·메모리를 확인해주세요. 다른 모델로 대체하지 않습니다.")
        return '영상 처리에 실패했습니다. 오디오·파일 손상·메모리를 확인하고 재시도해주세요.'

    @staticmethod
    def inference_options(job):
        """faster-whisper transcribe 옵션. 한국어·beam 5·VAD·단어 시각(ENGINEERING 5.2).

        체크포인트 파일에 이 옵션이 함께 저장되어, 재개할 때 옵션이 다르면 이어 붙이지 않는다.
        main 의 체크포인트 검사 라우트와 테스트도 이 함수를 쓴다.
        """
        return {'language': 'ko', 'task': 'transcribe', 'beam_size': 5, 'vad_filter': True,
                'word_timestamps': True}

    # -----------------------------------------------------------------------
    # MP4 렌더 (FFmpeg)
    # -----------------------------------------------------------------------
    # FFmpeg 실행 검증 수단이 이 환경에 없어 별도 모듈로 분리하지 않았다(리팩토링 계획 단계 5).

    def render(self, render_id, srt, cancel_event=None, max_bytes=None, reserve_bytes=0):
        """자막(SRT 바이트)을 영상에 입혀 outputs/<render_id>/subtitled.mp4 를 만든다.

        입력: srt - 렌더할 SRT 바이트, cancel_event - 일괄 MP4 생성 취소 신호,
              max_bytes - 결과 파일 최대 크기, reserve_bytes - 렌더 중 남겨야 할 디스크 여유(바이트)
        출력: renders 행 state='completed'·path 또는 'failed'·화면용 오류 문구
        주의: partial.mp4 에 쓴 뒤 완성되면 이름을 바꾼다. 실패하면 이 작업이 만든 partial 만 지운다.
        """
        render = self.store.render(render_id)
        job = self.store.job(render['job_id'])
        ffmpeg = self.settings.ffmpeg()
        if not ffmpeg:
            self.store.update_render(render_id, 'failed', error='FFmpeg 실행 파일이 없습니다.')
            return
        if cancel_event and cancel_event.is_set():
            self.store.update_render(render_id, 'failed', error='일괄 MP4 생성이 취소되었습니다.')
            return

        # ── 1. 작업 폴더와 자막 파일 ──
        folder = self.settings.outputs / render_id
        folder.mkdir(parents=True, exist_ok=True)
        # 필터 인자는 서버가 정한 ASCII 파일 이름과 cwd 를 써서 Windows 경로 이스케이프 문제를 피한다.
        (folder / 'captions.srt').write_bytes(srt)
        partial, final = folder / 'partial.mp4', folder / 'subtitled.mp4'
        self.store.update_render(render_id, 'rendering')
        command = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-n',
                   '-i', job['path'], '-map', '0:v:0', '-map', '0:a:0?',
                   '-vf', subtitle_filter(),
                   '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p',
                   '-c:a', 'aac', '-movflags', '+faststart', str(partial)]
        try:
            # ── 2. FFmpeg 실행과 감시(취소·용량·디스크) ──
            from .file_safety import regular_media_file
            regular_media_file(job['path'])
            self.process = subprocess.Popen(command, cwd=folder, stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL,
                                            env=render_environment(folder, self.settings.ffmpeg_fonts()),
                                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            while self.process.poll() is None:
                if (cancel_event and cancel_event.is_set()) or self.stop_event.is_set():
                    raise DomainError('MP4 생성이 취소되었습니다.')
                if max_bytes and partial.is_file() and partial.stat().st_size > max_bytes:
                    raise DomainError('MP4 파일 용량 제한을 초과했습니다. 영상을 나눠주세요.')
                if shutil.disk_usage(folder).free < reserve_bytes:
                    raise DomainError('MP4 생성 중 디스크 여유 공간이 부족합니다.')
                try:
                    self.process.wait(timeout=RENDER_POLL_SECONDS)
                except subprocess.TimeoutExpired:
                    pass

            # ── 3. 결과 확인과 완성 파일로 이름 바꾸기 ──
            code = self.process.returncode
            if code or self.stop_event.is_set() or not partial.is_file() or not partial.stat().st_size:
                raise RuntimeError('FFmpeg rendering failed')
            partial.replace(final)
            self.store.update_render(render_id, 'completed', path=final)
        except Exception as exc:
            logging.error('Render failed (%s)', describe(exc))
            self._stop_ffmpeg()
            if partial.is_file():
                partial.unlink()   # 이 작업이 만든 미완성 출력만 지운다.
            if isinstance(exc, DomainError):
                message = str(exc)
            else:
                message = 'MP4 생성에 실패했습니다. FFmpeg 필터·한국어 폰트·영상 코덱·디스크 공간을 확인해주세요.'
            self.store.update_render(render_id, 'failed', error=message)
        finally:
            self.process = None

    def _stop_ffmpeg(self):
        """실행 중인 FFmpeg 를 terminate 하고, RENDER_TERMINATE_GRACE 초 안에 안 끝나면 kill 한다."""
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=RENDER_TERMINATE_GRACE)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
