"""
worker.py - 음성 인식·목차·요약·문제 생성·구간 다시 인식·MP4 렌더를 한 줄로 세워 처리하는 단일 작업 스레드.

전체 흐름에서의 위치:
  main.create_app 이 Worker 하나를 만들고 start() 로 스레드 'subtitle-worker' 를 띄운다.
  API(시작·재시작·재시도·MP4 생성)와 Analyses·Summaries·Questions·ClipRetries·일괄 다운로드가
  submit_*() 로 큐에 넣고, 이 스레드만 꺼내 실행한다.
  결과는 Store(DB)에 저장되어 처리 현황·검토 화면에 나타난다. MP4 는 outputs/<render_id>/ 에 파일로 남는다.

핵심 원칙:
  1. 단일 직렬 스레드. 무거운 추론과 렌더는 언제나 이 스레드 하나에서만 돈다(동시에 두 모델을 쓰지 않음).
  2. 영상별 처리 순서는 STT → 목차(경계·제목) → 전체 요약 → 목차별 문제다(ENGINEERING 5.1).
     한 영상의 단계를 다 끝낸 뒤에야 다음 영상의 STT 를 시작한다.
     자막 파일(.srt·.smi·.vtt)로 등록한 영상은 STT 대신 _import_subtitles 가 자막을 읽어 저장하고 목차부터 한다(5.6).
     어느 단계까지 도는지는 Worker 가 정하지 않는다. Store.complete 가 묶음의 생성 범위에 맞춰 남긴
     요청 행만 보고 움직인다(문제 단계는 생성 범위가 '문제 생성'인 묶음에만 요청이 있다).
  3. 모델 해제 규칙.
     - STT 모델은 목차·요약·문제 단계 전에 버린다(prepare_text_model).
     - 텍스트 모델(LLM)은 두 개가 동시에 메모리에 있으면 안 된다(release_text_models).
     - 큐가 비면 텍스트 모델과 STT 모델을 모두 놓는다(run 의 finally).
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
  6. 연산 장치(ENGINEERING 5.5). STT 는 compute_device 가 허용하면 GPU(float16)로 올려 무음 1초를 시험 인식하고,
     올리기·시험·인식 도중 어느 것이든 실패하면 CPU int8 로 넘어간다.
     한 번 꺼진 GPU 는 서버를 다시 시작할 때까지 쓰지 않는다.

큐 항목 형식:
  (JOB_BATCH, batch_id) / (JOB_ANALYSIS, run_id) / (JOB_SUMMARY, run_id) / (JOB_QUESTION, run_id)
  (JOB_CLIP_RETRY, run_id)
  (JOB_RENDER, render_id, srt 바이트, cancel_event, max_bytes, reserve_bytes)
  None 은 종료 신호다(close).
  JOB_BATCH 의 batch_id 는 '처리할 묶음이 생겼다'는 신호로만 쓴다. 실제 순서는 DB 의 queued_at 이 정한다(_run_batches).

주요 공개 함수(Worker 메서드):
    start / stop / close          - 스레드 시작, 종료 신호(실행 중 묶음을 일시중지로), 정리하고 스레드 종료 대기
    submit_*                      - 큐에 항목을 넣는다. 받을 수 없는 상태면 503
    health / ensure_available     - 건강 상태 조회, 새 작업을 받을 수 있는지 검사
    set_phase / progress_snapshot - 화면용 처리 단계 기록, 처리 현황 응답 조립
    load_model / speech_gpu_failed - STT 모델 로드(GPU 우선), 인식 도중 GPU 실패 처리
    prepare_text_model / release_text_models - 텍스트 모델을 쓰기 전·후 메모리 정리
    render                        - 자막 입힌 MP4 만들기(FFmpeg)
    inference_options             - faster-whisper transcribe 옵션(체크포인트에도 함께 저장됨)

의존(이 파일이 import 하는 모듈):
  모듈 수준 import
    diagnostics       - describe (로그에 경로·자막 없이 예외 종류·위치만 남기는 한 줄 요약)
    compute_device    - GPU 사용 여부 조회(use)·끄기(disable)·진단 상태(state)·WHISPER_COMPUTE_TYPE
    stage_times       - 단계별 소요 시간 기록(set_phase 가 enter_safely, _process_job 이 close_safely)
    errors            - DomainError(화면용 문구 + HTTP 상태), JobStopped(사용자 정지 신호)
    media_probe       - require_audio_track (모델 로딩 전 오디오 트랙 재검사)
    subtitle_import   - is_subtitle_source·parse_subtitle (자막 파일 작업 판별과 읽기, batch·_import_subtitles)
    states·store_schema - 남은 목차·요약·문제 요청 확인에 쓰는 표 이름·상태 묶음(_derived_done)
  함수 안에서 늦게 import (테스트 patch 이음새이거나 무거운 라이브러리를 필요할 때만 불러오기 위해)
    workflow_status   - snapshot (처리 현황 화면용 진행 상태, progress_snapshot)
    config            - ACTIVE_MODELS·MODEL_REPOS (load_model 의 모델 이름 검사·기본 저장소 ID)
    recognition_model - create_whisper_model (load_model)
    checkpoints       - checkpoint_manager (확정 디코딩 창 단위 재개, _process_job)
    file_safety       - regular_media_file (렌더 직전 입력 파일 검사, render)
    numpy             - GPU 시험 인식용 무음 배열(_load_on_gpu)
  import 하지 않고 생성자·속성으로 받는 객체(주입)
    store(Store)      - 작업·묶음·렌더 상태 저장. main.lifespan 이 Worker(store, settings) 로 넘긴다.
    settings          - config 의 설정 객체(모델 경로·스레드 수·출력 폴더·FFmpeg 위치)
    analyses·summaries·questions·clip_retries - 텍스트 단계·구간 다시 인식 서비스. main.build_services 가 붙인다.
  이 파일을 import 하는 모듈(from .worker import Worker):
    main          - Worker 생성·start·stop·close, /api/config 의 health
    upload_routes - Worker.inference_options (재시작·재시도 전 체크포인트 검사)
    clip_retry    - Worker.inference_options (구간 다시 인식도 같은 옵션으로 인식)
  Worker 객체를 넘겨받아 쓰는 모듈(주입, import 없음):
    app.state.worker 로 쓰는 라우트 - upload_routes(submit_batch·progress_snapshot·ensure_available),
        batch_routes(progress_snapshot), video_routes(submit_render·ensure_available)
    생성자 인자로 받는 서비스 - analysis_service.Analyses·summary_service.Summaries·question_service.Questions
        (submit_*·ensure_available·stop_event), clip_retry.ClipRetries(submit_clip_retry·load_model·
        speech_gpu_failed·stop_event), batch_download.BatchDownloads(submit_render·ensure_available·analyses.model),
        derived_runs.RunService(Analyses·Summaries 의 공통 뼈대. self.worker.stop_event 를 본다)
    tests/run_gpu_check.py - Worker 를 직접 만들어 load_model 로 GPU 경로를 확인한다.
"""
# 표준 라이브러리: gc(모델을 놓은 뒤 메모리 즉시 회수), logging(실패 로그), os(CPU 수·OS 판별·환경 변수),
# queue(작업 큐), shutil(렌더 중 디스크 여유 확인), subprocess(FFmpeg 실행), threading(작업 스레드·락·종료 신호),
# time(화면 단계 시각, epoch 초), deque(실시간 미리보기 최근 줄만 보관)
import gc
import logging
import os
import queue
import shutil
import subprocess
import threading
import time
from collections import deque

from .diagnostics import describe                  # 예외를 경로·내용 없이 한 줄로 요약(로그용)
from . import compute_device, stage_times          # GPU/CPU 장치 판단, 단계별 소요 시간 기록
from .errors import DomainError, JobStopped        # 화면용 오류(HTTP 상태 포함), 사용자 정지 신호
# 테스트가 backend.app.worker.require_audio_track 을 patch 하므로 모듈 수준에서 import 해 둔다.
from .media_probe import require_audio_track
from .subtitle_import import is_subtitle_source, parse_subtitle   # 자막 파일(.srt·.smi·.vtt) 작업 판별·읽기
from .states import DERIVED_PENDING_STATES, DERIVED_TABLES       # 남은 목차·요약·문제 요청을 찾을 상태·표 이름
from .store_schema import table_names                            # DB 에 실제로 있는 표 이름 목록

# ---------------------------------------------------------------------------
# 큐 항목 종류와 상수
# ---------------------------------------------------------------------------

# 큐 항목(튜플)의 첫 칸. _dispatch 가 이 값으로 갈라 실행하고 _recover_operation 이 이 값으로 실패를 기록한다.
# JOB_ANALYSIS·JOB_SUMMARY·JOB_QUESTION 은 _text_services 의 순서(목차 → 요약 → 문제)로 서비스와 짝지어진다.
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
COHERE_WEIGHTS = 'model.safetensors'   # Cohere Transcribe 가중치 파일. 같은 용도
# 모델 id → compute_device 엔진 이름. turbo 는 CTranslate2(whisper), cohere 는 torch(cohere) 조건으로 GPU 를 정한다.
SPEECH_ENGINES = {'cohere': 'cohere', 'turbo': 'whisper'}
GPU_WARMUP_SAMPLES = 16000        # GPU 로드 직후 시험 인식할 무음 길이(16kHz 1초). 경험적 값(GPU PC 검증 스크립트)

# 처리 현황(progress_snapshot)에 싣는 실시간 미리보기와, 처리 중이 아닌 영상의 화면 단계 표시
HEARD_TAIL = 60                     # SSE 로 보내는 실시간 미리보기 줄 수(1초에 이보다 많이 나오면 화면이 건너뛴다)
# activity 항목 중 미리보기에 속하는 키. 처리 중(processing)이 아닌 영상의 응답에서는 이 키들을 뺀다.
HEARD_FIELDS = ('heard', 'heard_count', 'heard_epoch')
# jobs.state → 화면 단계(processing_phase). 처리 중이 아닌 영상은 메모리의 지난 단계 대신 이 값으로 보여 준다.
# 여기에 없는 상태(stopped·stop_requested 등)는 상태 이름을 그대로 단계로 쓴다(progress_snapshot).
PHASE_BY_JOB_STATE = {'completed': 'completed', 'failed': 'failed', 'waiting': 'queued', 'queued': 'queued'}

# MP4 렌더 자막 필터. 파일 이름은 서버가 만든 ASCII 이름을 cwd 기준으로 써서 Windows 경로 이스케이프를 피한다.
# {font} 자리는 subtitle_filter 가 OS 에 맞는 글꼴 이름으로 채운다. 완성 예(Windows):
#   subtitles=filename=captions.srt:charenc=UTF-8:force_style='FontName=Malgun Gothic,FontSize=20,Outline=1,MarginV=18'
# FontSize·Outline·MarginV 는 libass 의 ASS 스타일 값이다. 경험적 값.
SUBTITLE_FILTER = ("subtitles=filename=captions.srt:charenc=UTF-8:"
                   "force_style='FontName={font},FontSize=20,Outline=1,MarginV=18'")


def subtitle_filter():
    """렌더 시점의 OS 에 맞는 자막 필터. Windows 는 맑은 고딕, Linux(Rocky)는 Noto Sans CJK KR.

    호출: Worker.render (FFmpeg 의 -vf 인자)
    주의: 글꼴 이름만 정한다. 그 글꼴을 FFmpeg 가 찾게 하는 것은 render_environment(Linux 의 받아 둔 글꼴 폴더)와 OS 다.
    """
    return SUBTITLE_FILTER.format(font='Malgun Gothic' if os.name == 'nt' else 'Noto Sans CJK KR')


def render_environment(folder, fonts):
    """FFmpeg 실행 환경 변수. fonts(받아 둔 글꼴 폴더)가 있으면 fontconfig 가 그 폴더도 보게 하고, 없으면 None(그대로 상속).

    자막 필터의 fontsdir 대신 FONTCONFIG_FILE 을 쓴다: 필터 인자에 절대 경로를 넣으면 ':'·작은따옴표 이스케이프가
    필요하다(SUBTITLE_FILTER 가 cwd 기준 ASCII 이름만 쓰는 이유와 같음). 설정 파일은 렌더 폴더에 매번 쓰므로
    앱 폴더를 다른 PC(Windows → Rocky)로 옮겨도 경로가 맞다. 시스템 설정(/etc/fonts)도 함께 읽어 다른 글꼴은 그대로다.

    호출: Worker.render (fonts 는 settings.ffmpeg_fonts() 결과), tests/test_prepare_ffmpeg.py
    입력: folder - 렌더 작업 폴더(Path), fonts - 글꼴 폴더(Path) 또는 None
    출력: None 또는 현재 환경 변수에 FONTCONFIG_FILE 을 더한 사전. 부작용으로 folder/fonts.conf 를 쓴다.
    """
    if fonts is None:
        return None
    from xml.sax.saxutils import escape
    # 글꼴 폴더 경로의 '&'·'<'·'>' 를 XML 로 이스케이프해 설정 파일이 깨지지 않게 한다.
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

    호출: main.create_app 의 lifespan (생성·start·close), API 라우트와 각 서비스(submit_*. 목록은 모듈 머리 참고)
    주의: 스레드 사이에 공유되는 activity·fault·recovering 은 activity_lock 으로 쓴다(읽기는 health·progress_snapshot 이
          락 안에서 사본을 뜬다. Worker 스레드 자신의 `if self.fault` 검사는 락 없이 읽는다).
          analyses·summaries·questions·clip_retries 는 생성 뒤 main 이 붙여 준다(None 일 수 있음).
          model·model_*·inline_operation·process 는 Worker 스레드만 바꾼다(process 는 close 가 다른 스레드에서 읽는다).
    """

    def __init__(self, store, settings, model_factory=None):
        """스레드는 아직 띄우지 않는다(start). 모델도 올리지 않는다(첫 load_model 에서 올린다).

        호출: main.lifespan(Worker(store, settings, model_factory)), tests/run_gpu_check.py, Worker 를 쓰는 테스트들
        입력: store - Store, settings - config 의 설정 객체(cpu_threads·outputs·model_path·ffmpeg·ffmpeg_fonts 를 쓴다),
              model_factory - 테스트용. 주면 name 을 받아 가짜 STT 모델을 돌려주고, GPU 경로는 타지 않는다.
        """
        self.store = store
        self.settings = settings
        self.model_factory = model_factory   # 테스트가 주입하는 가짜 STT 모델 생성기
        # 작업 큐. 항목 형식은 모듈 머리의 '큐 항목 형식'. 크기 제한이 없어 submit_* 은 막히지 않는다.
        self.queue = queue.Queue()
        # 텍스트 단계 서비스와 구간 다시 인식 서비스. main 이 Worker 를 만든 뒤 붙인다(서비스가 Worker 를 참조하기 때문).
        self.analyses = None
        self.summaries = None
        self.questions = None
        self.clip_retries = None
        # 앱 종료 신호. 켜지면 run 루프가 끝나고, 인식 중인 영상은 checkpoint() 에서, 렌더는 감시 루프에서 멈춘다.
        self.stop_event = threading.Event()
        self.thread = None
        # 지금 메모리에 있는 STT 모델과 그 신원(같은 키면 다시 불러오지 않는다)
        self.model = None
        self.model_name = None               # 'cohere'·'turbo'. _failure_message 가 로드 성공 여부 판단에 쓴다
        self.model_key = None                # (이름, 저장소 ID, 경로, 가중치 크기·수정 시각, 스레드 수, 장치)
        self.model_cpu_threads = None        # 이 모델을 올릴 때 쓴 스레드 수(health 의 loaded_model_threads)
        self.model_device = None             # 지금 STT 모델이 올라간 장치('cuda'·'cpu'). 모델이 없으면 None
        self.process = None                  # 실행 중인 FFmpeg 프로세스
        self.activity_lock = threading.Lock()
        self.activity = {}                   # job_id → 화면용 처리 단계·시각(DB 에 저장하지 않음)
        # fault: None 또는 {'message': 화면용 안내}. 한 번 서면 프로세스가 끝날 때까지 지우지 않는다.
        self.fault = None
        # recovering: 실패 상태를 DB 에 적는 동안만 True(_recover_safely).
        self.recovering = False
        # 묶음 처리 안에서 바로 실행 중인 목차·요약·문제 요청 (종류, run_id). 실패하면 그 요청도 함께 실패로 기록한다.
        self.inline_operation = None

    # -----------------------------------------------------------------------
    # 상태 조회
    # -----------------------------------------------------------------------

    def health(self):
        """작업 스레드 상태. /api/config 의 worker 항목과 처리 현황(progress_snapshot)에 실린다.

        state: blocked(fault) / recovering / ready / stopped
        accepting 이 False 면 새 작업 요청은 503 으로 거절된다(ensure_available).
        호출: main 의 /api/config, progress_snapshot, ensure_available (API 스레드에서 불린다)
        출력: {'alive', 'accepting', 'state', 'error', 'cpu': {...}, 'device': {...}}
              error 는 화면에 그대로 보여 줄 한국어 문구 또는 None.
              cpu.loaded_model_threads 는 STT 모델이 메모리에 있을 때만 값이 있다(없으면 None).
        주의: 판정 우선순위는 fault > recovering > 스레드 생존이다. 스레드가 죽어 있어도 fault 면 'blocked' 다.
        """
        # 락 안에서는 사본만 뜨고 바로 놓는다. 아래 계산은 락 밖에서 한다.
        with self.activity_lock:
            fault = dict(self.fault) if self.fault else None
            recovering = self.recovering
        # 스레드를 아직 띄우지 않았거나(start 전) run 이 끝났으면 False.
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
            # 종료 신호(stop_event)가 켜진 뒤에는 스레드가 아직 살아 있어도 받지 않는다.
            'accepting': alive and not fault and not recovering and not self.stop_event.is_set(),
            'state': state,
            'error': error,
            # cpu: 논리 프로세서 수 / 설정값 / 로드된 모델에 실제 적용된 값을 따로 보여 준다(ENGINEERING 5.2 CPU 스레드).
            'cpu': {
                'logical_processors': os.cpu_count() or 1,
                'configured_threads': self.settings.cpu_threads,
                'loaded_model_threads': self.model_cpu_threads if self.model is not None else None,
            },
            # 엔진별 GPU 사용 여부와 CPU 로 도는 이유(compute_device). 화면은 쓰지 않고 진단용이다.
            'device': compute_device.state(),
        }

    def ensure_available(self):
        """새 작업을 받을 수 없으면 화면에 보여 줄 이유와 함께 503 을 던진다.

        호출: submit_* 전부, 그리고 DB 를 바꾸기 전에 먼저 확인하려는 라우트·서비스
              (upload_routes·video_routes·analysis_service·summary_service·clip_retry·batch_download)
        주의: fault·recovering 이면 health 의 error 문구를, 스레드가 없거나 종료 중이면 일반 문구를 쓴다.
        """
        if not self.health()['accepting']:
            raise DomainError(self.health()['error'] or '작업 스레드가 준비되지 않았습니다. 서버 상태를 확인해주세요.',
                              503)

    def set_phase(self, job_id, phase, progress=False, heard=None):
        """영상의 화면용 처리 단계를 기록한다(메모리만, DB 저장 없음).

        phase_started 는 단계가 바뀔 때만 갱신한다. progress=True 면 '진행이 실제로 있었던 시각'을 남겨
        화면이 멈춤 여부를 판단한다. 모델 로딩을 시작하면 이전 진행 시각과 미리보기 글을 지운다.
        heard - 방금 인식된 segment 글(처리 중 화면의 실시간 미리보기). 최근 HEARD_TAIL 줄만 남기고
                heard_count 는 이번 실행에서 받은 전체 줄 수다. heard_epoch 가 바뀌면 화면은 처음부터 다시 그린다.
        호출: _process_job·_collect_iterator_segments, checkpoints.transcribe(report_phase 를 거쳐)
        입력: phase - 'model_loading'·'audio_analysis'·'transcription'·'saving'·'completed'·'failed'·'stopped'
              progress - True 면 진행 시각(progress_updated)을 지금으로 갱신
        부작용: 단계가 바뀌었고 시간 단계가 있는 phase 면 job_stage_times 에 구간을 연다(stage_times.enter_safely).
        주의: 시각은 모두 time.time() 의 epoch 초다. DB 쓰기는 락 밖에서 한다(API 스레드의 조회를 막지 않기 위해).
        """
        now = time.time()
        with self.activity_lock:
            item = self.activity.setdefault(job_id, {})
            # 같은 단계로 다시 불리면(창마다 진행 보고) phase_started 를 건드리지 않는다.
            changed = item.get('processing_phase') != phase
            if changed:
                item.update(processing_phase=phase, phase_started=now)
            # 새 실행의 시작(GPU 실패 뒤 CPU 로 다시 올릴 때도 여기를 지난다): 미리보기를 비우고 epoch 를 바꾼다.
            if phase == 'model_loading':
                item.pop('progress_updated', None)
                item.update(heard=deque(maxlen=HEARD_TAIL), heard_count=0, heard_epoch=now)
            if progress:
                item['progress_updated'] = now
            # 빈 글(공백뿐인 segment)은 미리보기에 넣지 않는다. deque 가 HEARD_TAIL 줄을 넘으면 앞에서부터 버린다.
            if heard:
                item.setdefault('heard', deque(maxlen=HEARD_TAIL)).append(heard)
                item['heard_count'] = item.get('heard_count', 0) + 1
                item.setdefault('heard_epoch', now)
        # 음성 인식 단계(audio·subtitle)에 들어설 때만 시간 구간을 연다. 닫는 것은 _process_job 끝의 close_safely 다.
        if changed and phase in stage_times.STAGE_BY_WORKER_PHASE:
            stage_times.enter_safely(self.store, job_id, stage_times.STAGE_BY_WORKER_PHASE[phase])

    def progress_snapshot(self, batch):
        """처리 현황 화면(GET·SSE)용 묶음 진행 상태를 만든다. 읽기 전용이며 예상 퍼센트를 지어내지 않는다.

        입력: batch - store.batch() 결과
        출력: batch 에 영상별 processing_phase·workflow_*·worker(health) 를 더한 사전.
              목차·요약 상태를 읽지 못하면 workflow_state='unavailable' 과 storage_error 로 대신 알린다.
        호출: batch_routes(묶음 GET)·upload_routes 의 묶음 응답 (API 스레드)
        주의: 예외를 밖으로 내지 않는다. 화면이 진행 상태를 계속 받아야 오류 안내를 볼 수 있다.
        """
        # 1) 메모리의 화면 단계를 락 안에서 사본으로 뜬다. 이 묶음의 영상만 고른다.
        with self.activity_lock:
            activity = {job['id']: dict(self.activity.get(job['id'], {})) for job in batch['jobs']}
            for status in activity.values():
                if 'heard' in status:
                    status['heard'] = list(status['heard'])   # deque 는 worker 스레드가 계속 덧붙인다
        # 2) DB 의 영상 정보에 화면 단계를 덧씌운다. 처리 중이 아닌 영상은 DB 상태에서 단계를 만든다
        #    (메모리에 남은 지난 단계가 끝난 영상에 보이지 않게).
        jobs = []
        for job in batch['jobs']:
            status = activity[job['id']]
            if job['state'] != 'processing':
                status['processing_phase'] = PHASE_BY_JOB_STATE.get(job['state'], job['state'])
                for key in HEARD_FIELDS:              # 미리보기 글은 인식 중일 때만 보낸다
                    status.pop(key, None)
            jobs.append({**job, **status})
        # 3) 목차·요약·문제 진행(workflow_*)과 단계별 소요 시간을 더한다.
        from .workflow_status import snapshot   # 테스트가 workflow_status.snapshot 을 patch 한다
        try:
            # store.batch 가 이미 저장소 오류를 알렸으면 더 읽지 않고 아래 '읽지 못함' 응답으로 간다.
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
        """작업 스레드 'subtitle-worker' 를 띄운다. main 의 lifespan 시작에서 한 번 부른다.

        주의: daemon 스레드라 프로세스가 죽으면 함께 끝난다. 정상 종료는 close 가 join 으로 기다린다.
        """
        self.thread = threading.Thread(target=self.run, name='subtitle-worker', daemon=True)
        self.thread.start()

    def stop(self):
        """앱 종료 신호. 실행 중인 묶음을 일시중지로 바꾼 뒤 stop_event 를 켠다.

        호출: 화면 '서버 종료'(main.shutdown_server), close(lifespan 종료·Ctrl+C)
        막는 결함: stop_event 만 켜면 지금 영상은 failed·묶음은 interrupted 가 되고, 다음 시작의 Store.recover 가
            대기 영상까지 failed 로 바꿔 재시작·작업 초기화가 모두 막혔다(영상마다 재시도해야 했다).
        결과: 대기 영상은 바로 stopped, 처리 중 영상은 stop_requested 가 되어 다음 checkpoint() 에서 JobStopped 로 멈춘다.
              묶음은 stopped 로 남아 다음 실행에서 '재시작'으로 이어 할 수 있다.
        주의: 두 번 불러도 안전하다(이미 켜져 있으면 바로 돌아간다). 스레드가 끝나기를 기다리지 않는다(기다림은 close).
        """
        if self.stop_event.is_set():
            return
        try:
            # 처리 중인 묶음뿐 아니라 차례를 기다리던 running 묶음도 모두 일시중지한다.
            with self.store.connection() as db:
                running = [row['id'] for row in db.execute("SELECT id FROM batches WHERE state='running'")]
            for batch_id in running:
                self.store.request_stop(batch_id)
        except Exception as exc:
            # DB 를 못 써도 종료는 계속한다. 남은 상태는 다음 시작의 recover 가 정리한다.
            logging.warning('Shutdown pause failed (%s)', describe(exc))
        # 일시중지를 DB 에 적은 뒤에 켠다. 순서가 반대면 checkpoint() 가 InterruptedError 를 먼저 내 영상이 failed 가 된다.
        self.stop_event.set()

    def close(self):
        """서버 종료(lifespan)에서 부른다. 텍스트 모델·FFmpeg 를 닫고 스레드가 끝날 때까지 기다린다.

        순서: stop(일시중지·종료 신호) → 텍스트 서비스 close(문제 → 요약 → 목차, 실행 순서의 반대)
              → 실행 중 FFmpeg terminate → 큐에 None → 스레드 join
        주의: join 에 시간 제한이 없다. 음성 인식은 지금 디코딩 중인 창이 끝나야 checkpoint() 에 닿으므로 그만큼 기다린다.
              서비스 close 가 예외를 내면 그 뒤 단계(FFmpeg 종료·join)는 실행되지 않는다.
        """
        self.stop()
        for _, service in reversed(self._text_services()):
            if service:
                service.close()
        process = self.process   # Worker 스레드가 렌더를 끝내며 None 으로 바꿀 수 있어 한 번만 읽는다
        if process and process.poll() is None:
            # 렌더 감시 루프도 stop_event 를 보고 스스로 멈추지만(_stop_ffmpeg), 폴링 간격을 기다리지 않고 바로 끝낸다.
            process.terminate()
        # 큐가 비어 get 에서 기다리던 스레드를 깨운다. None 을 받으면 run 이 끝난다.
        self.queue.put(None)
        if self.thread:
            # 스레드가 실제로 멈출 때까지 OS 인스턴스 잠금을 놓지 않기 위해 기다린다.
            self.thread.join()

    # submit_* 공통: 받을 수 없는 상태(fault·recovering·종료 중·스레드 없음)면 503(DomainError)이고 큐에 넣지 않는다.
    # 넣은 뒤에는 바로 돌아온다. 실행 결과는 DB 의 각 행(jobs·analysis_runs·summary_runs·question_runs·renders)에 남고,
    # 구간 다시 인식만 ClipRetries 의 메모리에 남는다.

    def submit_batch(self, batch_id):
        """묶음 처리를 큐에 올린다. 호출: upload_routes(시작·재시작·실패 영상 재시도)."""
        self.ensure_available()
        self.queue.put((JOB_BATCH, batch_id))

    def submit_analysis(self, run_id):
        """목차 실행(analysis_runs.id)을 큐에 올린다. 호출: analysis_service."""
        self.ensure_available()
        self.queue.put((JOB_ANALYSIS, run_id))

    def submit_summary(self, run_id):
        """전체 요약 실행(summary_runs.id)을 큐에 올린다. 호출: summary_service."""
        self.ensure_available()
        self.queue.put((JOB_SUMMARY, run_id))

    def submit_question(self, run_id):
        """목차별 문제 실행(question_runs.id)을 큐에 올린다. 호출: question_service."""
        self.ensure_available()
        self.queue.put((JOB_QUESTION, run_id))

    def submit_clip_retry(self, run_id):
        """구간 다시 인식 요청 ID 를 큐에 올린다. 호출: clip_retry.ClipRetries."""
        self.ensure_available()
        self.queue.put((JOB_CLIP_RETRY, run_id))

    def submit_render(self, render_id, srt, cancel_event=None, max_bytes=None, reserve_bytes=0):
        """MP4 렌더를 큐에 올린다. 인자는 render 와 같다(큐 항목에 그대로 실려 render(*item[1:]) 로 넘어간다).

        호출: video_routes(영상 하나의 MP4 만들기. 용량 한도·디스크 여유를 넘긴다),
              batch_download(일괄 MP4. cancel_event 도 함께 넘긴다)
        """
        self.ensure_available()
        self.queue.put((JOB_RENDER, render_id, srt, cancel_event, max_bytes, reserve_bytes))

    # -----------------------------------------------------------------------
    # 모델 적재·해제
    # -----------------------------------------------------------------------

    def _text_services(self):
        """(작업 종류, 서비스) 를 실행 순서(목차 → 요약 → 문제)로. 서비스는 main 이 생성 뒤에 붙여 없으면 None 이다.

        이 순서가 곧 영상 하나의 텍스트 단계 순서다(_finish_video 가 이 순서로 돈다).
        _dispatch 는 dict 로 바꿔 종류 → 서비스를 찾고, close 는 뒤집어 닫는다.
        """
        return ((JOB_ANALYSIS, self.analyses), (JOB_SUMMARY, self.summaries), (JOB_QUESTION, self.questions))

    def release_text_models(self, keep=None):
        """목차·요약·문제 서비스가 들고 있는 텍스트 모델(LLM)을 닫는다. keep 으로 넘긴 모델만 남긴다.

        호출: prepare_text_model(keep=쓸 모델), _dispatch(묶음·구간 다시 인식·렌더 전), batch(STT 전·끝),
              run 의 finally(큐가 비었을 때)
        왜: 단계를 바꾸는 것은 이 직렬 Worker 뿐이며, LLM 두 개가 동시에 메모리에 있으면 안 된다.
            여러 서비스가 같은 모델 객체를 공유하면 한 번만 닫는다.
        주의: 닫기에 실패하면 메모리 상태를 믿을 수 없으므로 fault 로 새 추론을 막고 503 을 던진다.
              닫는 것은 service.model.close() 다(서비스 객체와 그 설정은 그대로 두며, 다음에 쓸 때 다시 뜬다).
              아직 뜨지 않은 모델에도 close 를 부른다.
        """
        # 이미 닫은 모델 객체의 id. 같은 객체를 두 번 닫지 않는다.
        seen = set()
        for _, service in self._text_services():
            if service and service.model is not keep and id(service.model) not in seen:
                seen.add(id(service.model))
                try:
                    service.model.close()
                except Exception as exc:
                    # fault 는 한 번 서면 지우지 않는다. health 가 'blocked' 가 되고 run 은 큐만 비운다.
                    with self.activity_lock:
                        self.fault = {'message': '이전 분석 모델을 해제하지 못해 새 추론을 중단했습니다. 서버를 정상 재시작해주세요.'}
                    raise DomainError(self.fault['message'], 503) from exc

    def prepare_text_model(self, service):
        """목차·요약·문제 단계 직전에 STT 모델을 버리고, service 의 모델을 뺀 나머지 LLM 을 닫는다.

        호출: _dispatch(큐로 들어온 단독 실행), _finish_video(묶음 안에서 바로 실행)
        입력: service - 이제 실행할 서비스(Analyses·Summaries·Questions). 그 service.model 은 닫지 않는다.
        왜: 한 영상의 목차·요약·문제가 같은 모델 객체를 쓰면 단계 사이에 다시 띄우지 않고 이어 쓴다(ENGINEERING 5.1).
        """
        self._drop_speech_model()
        self.release_text_models(keep=service.model)

    def load_model(self, name, repo_id=None):
        """작업에 저장된 STT 모델을 불러온다. 같은 모델·파일·스레드 수·장치면 이미 있는 것을 다시 쓴다.

        입력: name - 'cohere'·'turbo' (config.ACTIVE_MODELS), repo_id - 작업에 저장된 저장소 ID
        엔진: 모델 id 로 고른다. cohere 는 cohere_asr.CohereASR(transformers), turbo 는 faster-whisper.
        장치: compute_device 가 GPU 를 허용하면 GPU 로 올려 보고, 실패하면 CPU 로 올린다(ENGINEERING 5.5).
              CPU 는 turbo int8·cohere float32, GPU 는 turbo float16·cohere bfloat16 이다.
        주의: 로컬 파일이 없으면 다른 모델로 대체하지 않고 실패시킨다(사용자 확정 요구).
        호출: _process_job, ClipRetries.execute, tests/run_gpu_check.py (모두 Worker 스레드 또는 단독 실행)
        출력: 모델 객체. self.model·model_name·model_key·model_cpu_threads·model_device 를 함께 갱신한다.
        실패: 지원하지 않는 이름 → 409, 로컬 파일 없음 → DomainError, 그 밖의 로드 오류는 예외 그대로.
              모델을 만들다 실패하면 이전 모델은 이미 버린 뒤라 self.model_name 이 None 이고,
              _failure_message 가 이것을 보고 모델 문제로 안내한다.
        """
        from .config import ACTIVE_MODELS, MODEL_REPOS
        # 1) 이름 검사. ACTIVE_MODELS 밖의 이름(새 추론에 쓰지 않는 원래 Large-v3 등)이 작업에 저장돼 있으면 여기서 막는다.
        if name not in ACTIVE_MODELS:
            raise DomainError('Cohere Transcribe·OpenAI Whisper만 지원합니다. 새 작업으로 시작해주세요.', 409)
        repo_id = repo_id or MODEL_REPOS[name]
        engine = SPEECH_ENGINES[name]
        # 2) 로컬 모델 폴더(없으면 None)와 가중치 파일 지문. 파일을 바꿔 넣으면 지문이 달라져 다시 올린다.
        path = self.settings.model_path(name, repo_id)
        signature = None
        if path:
            weights = (path / (COHERE_WEIGHTS if name == 'cohere' else WHISPER_WEIGHTS)).stat()
            signature = (weights.st_size, weights.st_mtime_ns)
        # 스레드 수도 키에 넣는다. 설정이 바뀌면 같은 모델이라도 새 스레드 수로 다시 올린다.
        key = (name, repo_id, str(path), signature, self.settings.cpu_threads)
        # 장치를 키에 넣는다. 없으면 GPU 실패로 끈 뒤에도 깨진 GPU 모델을 그대로 다시 쓴다.
        # 테스트가 주입한 가짜 모델(model_factory)은 언제나 'cpu' 로 본다.
        wanted = 'cuda' if compute_device.use(engine) and not self.model_factory else 'cpu'
        # 3) 같은 모델이 이미 올라와 있으면 그대로 쓴다(텍스트 단계 없이 다음 영상으로 넘어온 경우 등).
        # Cohere 는 자식 프로세스가 죽었으면(alive False) 다시 올린다.
        if self.model_key == (*key, wanted) and self.model is not None and getattr(self.model, 'alive', True):
            return self.model

        # 새 모델을 만들기 전에 이전 모델을 먼저 놓아 두 모델이 겹쳐 메모리에 올라가지 않게 한다.
        self._drop_speech_model()
        # 4) 올린다. device 는 실제로 올라간 장치다(GPU 를 원했어도 실패하면 'cpu').
        device = 'cpu'
        if self.model_factory:
            self.model = self.model_factory(name)
        else:
            if not path:
                raise DomainError(f'로컬 모델 파일이 없습니다: {repo_id}. 다른 모델로 대체하지 않습니다.')
            if name == 'cohere':
                self.model, device = self._load_cohere(path, wanted)
            else:
                self.model, device = self._load_whisper(path, wanted)
        # 5) 신원 기록. 키의 장치는 '원한 장치'가 아니라 '올라간 장치'다. GPU 가 꺼진 뒤에는 wanted 도 'cpu' 가 되어
        #    다음 호출에서 이 CPU 모델을 그대로 다시 쓴다.
        self.model_name = name
        self.model_key = (*key, device)
        self.model_cpu_threads = self.settings.cpu_threads
        self.model_device = device
        # 어느 장치로 올렸는지 uvicorn 로거로 남긴다. 이 로그 문구는 바꾸지 않는다.
        if device == 'cuda':
            logging.getLogger('uvicorn.error').info(
                'GPU inference: model=%s compute_type=%s', name,
                'bfloat16' if name == 'cohere' else compute_device.WHISPER_COMPUTE_TYPE)
        else:
            logging.getLogger('uvicorn.error').info(
                'CPU inference: model=%s threads=%s logical_processors=%s',
                name, self.model_cpu_threads, os.cpu_count() or 1)
        return self.model

    def _load_whisper(self, path, wanted):
        """faster-whisper(turbo) 모델을 올려 (모델, 실제 장치)를 돌려준다. GPU 가 실패하면 CPU int8 로 올린다."""
        from .recognition_model import create_whisper_model
        if wanted == 'cuda':
            # 실패하면 None 이고 compute_device 에서 whisper 가 꺼진다. 아래 CPU 분기가 이어받는다.
            model = self._load_on_gpu(create_whisper_model, path)
            if model is not None:
                return model, 'cuda'
        # CPU 경로: int8 양자화, 내려받기 없이 로컬 파일만(local_files_only).
        return create_whisper_model(str(path), device='cpu', compute_type='int8',
                                    local_files_only=True, cpu_threads=self.settings.cpu_threads), 'cpu'

    def _load_cohere(self, path, wanted):
        """Cohere Transcribe 모델을 올려 (모델, 실제 장치)를 돌려준다.

        GPU 를 원하면 bfloat16 으로 올리고 무음 1초를 시험 인식한다. 실패하면 GPU 의 Cohere 인식을 끄고
        (compute_device.disable('cohere')) 반쯤 올라간 모델을 치운 뒤 CPU float32 로 올린다.
        주의: CPU 로드는 최대 커밋 메모리가 약 14GB 다(0단계 실측, bf16 가중치를 float32 로 바꾸는 순간). 실패하면 예외 그대로.
        """
        from .cohere_asr import CohereASR
        if wanted == 'cuda':
            model = None
            try:
                model = CohereASR(path, device='cuda', threads=self.settings.cpu_threads)
                model.warmup()
                return model, 'cuda'
            except Exception as exc:
                compute_device.disable('cohere', describe(exc))
                if model is not None:
                    model.unload()
                gc.collect()
        return CohereASR(path, device='cpu', threads=self.settings.cpu_threads), 'cpu'

    def _load_on_gpu(self, create_whisper_model, path):
        """모델을 GPU 에 올리고 무음 1초를 시험 인식한다. 실패하면 GPU 음성 인식을 끄고 None 을 돌려준다.

        왜 시험 인식: 모델 객체는 만들어져도 cuBLAS 를 못 찾거나 GPU 가 지원되지 않으면 첫 연산에서야 오류가 난다.
            영상을 인식하기 전에 여기서 걸러 CPU 로 넘긴다. generator 를 끝까지 돌려야 실제 연산이 일어난다.
        호출: load_model (compute_device.use('whisper') 가 참이고 model_factory 가 없을 때만)
        입력: create_whisper_model - 지연 import 한 생성 함수(load_model 이 넘긴다), path - 로컬 모델 폴더
        주의: 어떤 예외든 삼키고 None 이다(영상을 실패시키지 않는다). 실패 이유는 compute_device.state() 와 로그에 남는다.
        """
        try:
            model = create_whisper_model(str(path), device='cuda', compute_type=compute_device.WHISPER_COMPUTE_TYPE,
                                         local_files_only=True, cpu_threads=self.settings.cpu_threads)
            import numpy
            # 16kHz float32 무음 1초. VAD 를 끄는 이유: 켜면 무음이 통째로 걸러져 디코더가 돌지 않는다.
            # beam 1 은 시험을 가장 싸게 하려는 것이다(결과 글은 쓰지 않는다).
            segments, _ = model.transcribe(numpy.zeros(GPU_WARMUP_SAMPLES, dtype=numpy.float32),
                                           language='ko', beam_size=1, vad_filter=False)
            list(segments)
            return model
        except Exception as exc:
            # 이 프로세스에서는 다시 GPU 로 올려 보지 않는다. 반쯤 만들어진 모델은 GC 로 치운다.
            compute_device.disable('whisper', describe(exc))
            gc.collect()
            return None

    def speech_gpu_failed(self, exc):
        """GPU 로 인식하다 난 오류(exc)면 GPU 음성 인식을 끄고 모델을 버린 뒤 True 를 돌려준다.

        호출: _process_job, ClipRetries (True 면 load_model 을 다시 불러 CPU 로 한 번만 다시 한다)
        주의: 정지·종료·검증 오류(JobStopped·InterruptedError·DomainError)는 호출한 쪽이 먼저 걸러 여기로 넘기지 않는다.
              오류 내용으로 GPU 탓인지 가리지 않는다. 지금 모델이 GPU 에 있었는지만 본다.
              CPU 모델이었으면(False) 아무것도 바꾸지 않으며, 호출한 쪽이 원래 오류를 그대로 실패 처리한다.
        """
        if self.model_device != 'cuda':
            return False
        compute_device.disable(SPEECH_ENGINES.get(self.model_name, 'whisper'), describe(exc))
        self._drop_speech_model()
        return True

    def _drop_speech_model(self):
        """STT 모델을 메모리에서 놓고 신원 필드를 모두 None 으로 되돌린다. 모델이 없을 때 불러도 안전하다.

        호출: load_model(다른 모델로 바꾸기 전), prepare_text_model(텍스트 단계 전), speech_gpu_failed,
              _dispatch(구간 다시 인식 뒤), run 의 finally(큐가 비었을 때)
        주의: unload(Cohere 자식 닫기·turbo GPU VRAM 반환)가 실패해도 경고만 남기고 참조는 놓는다(fault 로 올리지 않는다).
        """
        # Cohere 는 장치와 무관하게 자식 프로세스를 닫는다(CohereASR.unload, 메모리·VRAM 이 프로세스와 함께 돌아간다).
        # turbo GPU 는 GC 를 기다리지 않고 VRAM 을 바로 돌려준다(곧 임베딩·Qwen 이 같은 GPU 를 쓴다).
        if self.model_name == 'cohere' or self.model_device == 'cuda':
            try:
                if self.model_name == 'cohere':
                    self.model.unload()
                else:
                    self.model.model.unload_model()
            except Exception as exc:
                logging.warning('Speech model unload failed (%s)', describe(exc))
        self.model = self.model_name = self.model_key = None
        self.model_cpu_threads = None
        self.model_device = None
        gc.collect()

    # -----------------------------------------------------------------------
    # 스레드 본체
    # -----------------------------------------------------------------------

    def run(self):
        """큐에서 항목을 하나씩 꺼내 처리한다. 큐가 IDLE_POLL_SECONDS 동안 비면 pending 작업을 다시 살핀다.

        스레드 'subtitle-worker' 의 본체다(start 가 띄운다). 끝나는 경우는 둘이다: 큐에서 None 을 받거나(close),
        stop_event 가 켜진 것을 루프 머리에서 본다.
        항목 하나의 처리:
          정상      - _dispatch 가 종류별로 실행한다.
          예외      - 로그를 남기고 _recover_safely 로 그 항목을 '실패'로 DB 에 적는다(다시 실행하지 않는다).
          fault 뒤  - 실행하지 않고 꺼내기만 한다.
          끝(finally) - 큐가 비었으면 모델을 모두 놓고, 묶음 항목이었으면 화면 단계 기록(activity)을 비운다.
        주의: 예외가 이 루프 밖으로 나가면 스레드가 죽어 아무 작업도 처리되지 않는다. 그래서 정리 단계의 예외도 삼킨다.
        """
        while not self.stop_event.is_set():
            try:
                item = self.queue.get(timeout=IDLE_POLL_SECONDS)
            except queue.Empty:
                # 유휴 재개: IDLE_POLL_SECONDS 마다 한 번. analyses 가 붙어 있지 않은 Worker(None)와 종료 중에는 건너뛴다.
                if self.analyses and not self.stop_event.is_set():
                    self._resume_idle_work()
                continue
            try:
                if item is None:
                    # 종료 신호. finally 를 거쳐(모델 정리·task_done) 스레드가 끝난다.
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
                # 뒤에 기다리는 항목이 없을 때만 모델을 놓는다. 항목이 더 있으면 다음 _dispatch 가 필요한 것만 정리한다
                # (같은 텍스트 모델을 쓰는 요청이 이어지면 다시 띄우지 않는다).
                if self.queue.empty():
                    try:
                        self.release_text_models()
                    except Exception as cleanup:
                        # release_text_models 가 이미 fault 로 다음 추론을 막았다.
                        # 닫기에 실패해도 복구·큐 정리는 계속 돌아야 한다.
                        logging.error('Text model cleanup failed (%s)', describe(cleanup))
                    # 막는 결함: 마지막 영상이 음성 인식에서 실패하는 등 목차 단계로 가지 않으면
                    # STT 모델이 다음 작업까지 메모리에 남았다. 큐가 비면 여기서 놓는다.
                    self._drop_speech_model()
                if item and item[0] == JOB_BATCH:
                    # 끝난 영상의 진행 표시는 Store 스냅숏에서 다시 만든다. 지난 작업 기록을 쌓아 두지 않는다.
                    with self.activity_lock:
                        self.activity.clear()
                # get 한 항목마다 한 번(None·fault 로 건너뛴 항목 포함) 불러 큐의 미완료 수를 맞춘다.
                self.queue.task_done()

    def _dispatch(self, item):
        """큐 항목 종류별 실행. 각 종류에 맞게 모델을 먼저 정리한 뒤 실행한다.

        호출: run (항목 하나당 한 번)
        종류별 모델 정리:
          목차·요약·문제 - STT 를 놓고, 이 서비스가 쓸 모델만 남기고 다른 LLM 을 닫는다(prepare_text_model).
          구간 다시 인식 - LLM 을 모두 닫는다. STT 는 ClipRetries 가 load_model 로 올리고, 끝나면 여기서 놓는다.
          묶음           - LLM 을 모두 닫는다. STT 는 영상마다 _process_job 이 올린다.
          렌더(else)     - LLM 을 모두 닫는다. STT 모델은 건드리지 않는다.
        주의: 여기서 난 예외는 run 이 받아 _recover_safely 로 실패를 기록한다.
        """
        kind = item[0]
        if kind in (JOB_ANALYSIS, JOB_SUMMARY, JOB_QUESTION):
            # 큐로 들어온 단독 실행(submit_analysis·submit_summary·submit_question). 묶음 안의 실행은 _finish_video 가 한다.
            service = dict(self._text_services())[kind]
            self.prepare_text_model(service)
            service.execute(item[1])
            # 큐로 들어온 단독 실행 중에 일시중지됐으면 그 묶음을 처리하는 루프가 없으므로 여기서 stopped 로 확정한다.
            # 단일 Worker 라 지금 처리 중인 영상은 없다(request_stop 이 대기 영상은 이미 stopped 로 바꿨다).
            # 어느 묶음의 실행이었는지 가리지 않고 stop_requested 인 묶음 전부를 확정한다.
            with self.store.connection() as db:
                waiting = [row['id'] for row in db.execute("SELECT id FROM batches WHERE state='stop_requested'")]
            for batch_id in waiting:
                self.store.finish_batch(batch_id)
        elif kind == JOB_CLIP_RETRY:
            self.release_text_models()
            try:
                self.clip_retries.execute(item[1])
            finally:
                # 성공·실패와 무관하게 STT 모델을 놓는다. 큐에 다음 항목이 있어도 구간 다시 인식 뒤에는 남기지 않는다.
                self._drop_speech_model()
        elif kind == JOB_BATCH:
            self.release_text_models()
            # 항목의 묶음 ID 가 아니라 시작 순서대로 돈다(_run_batches 의 '왜' 참고).
            self._run_batches()
        else:
            # JOB_RENDER: (종류, render_id, srt, cancel_event, max_bytes, reserve_bytes) 의 뒤 다섯 칸을 그대로 넘긴다.
            self.release_text_models()
            self.render(*item[1:])

    def _resume_idle_work(self):
        """큐가 비었을 때: running 묶음을 이어서 처리하고, 남은 목차·요약 요청을 다시 큐에 올린다.

        왜: 로컬 모델이 없어 pending 으로 남은 영상은 그 영상의 남은 단계를 다른 영상의 STT 보다 먼저
            이어서 해야 한다(영상 단위 순서 보장).
        호출: run (큐가 IDLE_POLL_SECONDS 동안 비었을 때마다)
        순서: 1) running 묶음을 시작 순서대로 이어 한다(batch 가 기다리던 영상부터 다시 본다).
              2) 묶음과 무관하게 남은 목차·요약·문제 요청을 서비스 recover() 가 큐에 올린다(목차 → 요약 → 문제).
        주의: 예외는 로그만 남기고 삼킨다. 다음 유휴 주기에 다시 시도한다. fault 가 섰으면 2) 는 하지 않는다.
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
        호출: _dispatch(JOB_BATCH 항목), _resume_idle_work(유휴 재개)
        순서 키: (queued_at 또는 0, created). queued_at 은 시작·재시작·끝난 묶음의 재시도 때 적는 시각(epoch 초)이다.
        한 묶음이 텍스트 모델을 기다리며 돌아오면(batch 가 running 인 채 반환) 다음 running 묶음으로 넘어간다.
        """
        # 목록은 한 번만 읽는다. 도는 동안 새로 시작한 묶음은 그 시작이 넣은 큐 항목이나 다음 유휴 주기에 처리된다.
        order = sorted(self.store.batches(), key=lambda item: (item.get('queued_at') or 0, item['created']))
        for batch in order:
            # 종료 신호나 fault 가 서면 남은 묶음을 시작하지 않는다.
            if self.stop_event.is_set() or self.fault:
                return
            # 목록을 읽을 때의 상태로 거른다. 그 뒤 바뀐 상태는 batch() 가 다시 읽어 확인한다.
            if batch['state'] != 'running':
                continue
            try:
                self.batch(batch['id'])
            except Exception as exc:
                # 이 묶음만 실패로 기록한다. 큐 항목의 묶음 ID 가 아니라 실제로 실패한 묶음 ID 로 복구해야 한다.
                logging.error('Worker operation failed (%s)', describe(exc))
                self._recover_safely((JOB_BATCH, batch['id']), exc)

    # -----------------------------------------------------------------------
    # 실패 기록(복구)
    # -----------------------------------------------------------------------

    def _recover_operation(self, item, *, cause=None, recovery_attempt=None):
        """실패한 큐 항목의 상태를 '실패'로 DB 에 기록한다. 추론이나 완료된 작업은 다시 하지 않는다.

        묶음이면: 처리 중이던 인라인 목차·요약·문제도 실패로 적고, processing·queued 영상을 실패로 바꾸고,
        정지 요청을 확인 처리한 뒤 묶음을 끝낸다.
        호출: _recover_safely (RECOVERY_ATTEMPTS 번까지), 그리고 묶음 분기에서 인라인 실행을 위해 자기 자신
        입력: item - 큐 항목 또는 (종류, ID) 두 칸 튜플. 앞의 두 칸만 쓴다.
              cause - 원래 예외, recovery_attempt - 몇 번째 기록 시도인지(1부터). 요약·문제 서비스에만 넘긴다.
        주의: 여기서 난 예외는 _recover_safely 가 받아 한 번 더 시도하거나 fault 로 올린다.
        """
        kind, target = item[0], item[1]
        # 서비스가 자기 실행 행을 실패로 적는다. 화면 문구는 각 서비스가 정한다.
        if kind == JOB_CLIP_RETRY:
            self.clip_retries.failed(target)
        elif kind == JOB_ANALYSIS:
            self.analyses.storage_failed(target)
        elif kind == JOB_SUMMARY:
            self.summaries.storage_failed(target, cause=cause, recovery_attempt=recovery_attempt)
        elif kind == JOB_QUESTION:
            self.questions.storage_failed(target, cause=cause, recovery_attempt=recovery_attempt)
        elif kind == JOB_BATCH:
            # 1) 묶음 안에서 바로 실행하던 텍스트 단계가 있으면 그 실행부터 실패로 적는다.
            #    기록이 성공한 뒤에야 지운다(실패하면 다음 시도가 같은 실행을 다시 적는다).
            if self.inline_operation:
                self._recover_operation(self.inline_operation, cause=cause,
                                        recovery_attempt=recovery_attempt)
                self.inline_operation = None
            # 2) 영상 상태를 직접 읽는다. store.batch() 를 쓰지 않는다.
            # 막는 결함: 휴지통(410)·모델 이력 오류로 실패한 묶음이면 복구도 같은 이유로 실패해
            # Worker 가 fault 로 멈췄다. 실패 기록에는 영상 ID·상태만 있으면 된다.
            with self.store.connection() as db:
                jobs = db.execute('SELECT id, state FROM jobs WHERE batch_id=? ORDER BY position', (target,)).fetchall()
            for job in jobs:
                # 3) 아직 끝나지 않은 영상(처리 중·대기)을 실패로 바꾼다. 완료·실패·멈춘 영상은 그대로 둔다.
                if job['state'] in ('processing', 'queued'):
                    self.store.fail_job(job['id'], '작업 오류로 중단되었습니다. 상태를 확인한 뒤 재시도해주세요.')
                # 조건부 쓰기라 이 스냅숏이 아니라 DB 의 현재 상태를 다시 확인한다.
                # (stop_requested 인 영상만 stopped 로 바뀐다. 나머지 영상에는 아무 일도 없다.)
                self.store.acknowledge_stop(job['id'])
            # 4) 영상 상태를 모아 묶음 상태를 정한다(stopped·failed·partial 등은 Store.finish_batch 가 계산).
            self.store.finish_batch(target)
        else:   # JOB_RENDER
            self.store.update_render(target, 'failed', error='렌더링 저장 오류가 발생했습니다.')

    def _recover_safely(self, item, original):
        """실패 상태 기록을 RECOVERY_ATTEMPTS 번까지 시도한다. 그래도 안 되면 fault 로 Worker 를 멈춘다.

        재시도하는 것은 '실패 기록'뿐이며 추론이나 완료된 작업은 다시 하지 않는다.
        기록하는 동안 recovering=True 라 새 작업 요청은 거절된다.
        호출: run(큐 항목이 예외로 끝났을 때), _run_batches(묶음 하나가 예외로 끝났을 때)
        입력: item - 실패한 큐 항목 또는 (JOB_BATCH, batch_id), original - 그 항목을 실패시킨 예외
        출력: 없음. 예외를 밖으로 내지 않는다(Worker 스레드를 살려 둔다).
              성공하면 recovering 만 내리고, 실패하면 fault 를 세운 뒤 recovering 을 내린다.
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
                # 원래 실패와 기록 실패를 함께 남긴다(둘 다 예외 종류·위치만. 경로·자막 내용 없음).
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
    # 묶음 처리: 영상 하나씩 STT → 목차 → 요약 → 문제
    # -----------------------------------------------------------------------

    def batch(self, batch_id):
        """묶음의 영상을 순서대로 처리한다. 한 영상의 파생 단계까지 끝나야 다음 영상으로 간다.

        주의: 파생 단계가 pending(로컬 모델 없음 등)이면 묶음을 running 으로 둔 채 돌아간다.
              다음 유휴 검사(_resume_idle_work)에서 같은 영상부터 이어서 하며, 절대 건너뛰지 않는다.
              초기화(reset) 중 삭제된 묶음이면 조용히 끝낸다.
        호출: _run_batches (running 묶음마다)
        끝나는 길 네 가지:
          a) 모든 영상을 돌았고 되돌린 queued 영상이 없다 → finish_batch(keep_queued=True) 가 완료 상태를 정한다.
          b) 앱 종료·일시중지로 for 를 빠져나왔다 → finish_batch 가 stopped 등을 정한다.
          c) 텍스트 단계가 pending 이라 기다린다 → running 인 채 return (묶음 상태를 건드리지 않는다).
          d) 묶음이 없거나(초기화로 삭제) 휴지통이거나 running 이 아니다 → 아무것도 하지 않고 return.
        결과 단위는 영상 하나다. 묶음은 영상을 줄 세우는 단위일 뿐, 묶음 전체를 합친 결과는 만들지 않는다.
        """
        try:
            batch = self.store.batch(batch_id)
        except DomainError as exc:
            # 404 인데 초기화 기록(reset_intents)이 있으면 작업 초기화가 지운 묶음이다. 오류가 아니다.
            with self.store.connection() as db:
                removed = db.execute('SELECT 1 FROM reset_intents WHERE batch_id=?', (batch_id,)).fetchone()
            if exc.status == 404 and removed:
                return
            # 차례를 기다리다 일시중지한 뒤 휴지통에 넣은 묶음의 옛 큐 항목. 복원하면 재시작으로 다시 큐에 오른다.
            if exc.status == 410:
                return
            # 그 밖(초기화 기록 없는 404, 모델 이력 오류 409 등)은 실패로 올려 _recover_safely 가 기록하게 한다.
            raise
        if batch['state'] != 'running':
            return
        while True:
            # batch['jobs'] 는 읽은 시점의 영상 목록이다. 영상마다 최신 상태는 claim_job·store.job 으로 다시 확인한다.
            for public in batch['jobs']:
                # 앱 종료: 남은 영상을 시작하지 않는다.
                if self.stop_event.is_set():
                    break
                # 일시중지·초기화 등으로 묶음이 running 이 아니게 됐다: 남은 영상을 시작하지 않는다.
                if not self._batch_running(batch_id):
                    break
                # 1) 음성 인식. claim_job 이 queued → processing 으로 바꾼 영상만 한다(묶음이 running 일 때만 성공).
                #    목록을 읽은 뒤 누가 상태를 바꿨으면 claim 이 실패해 건너뛴다.
                if public['state'] == 'queued' and self.store.claim_job(public['id']):
                    if is_subtitle_source(public['name']):
                        # 자막 파일 작업은 음성 인식 없이 자막을 저장하고 곧바로 목차 단계로 간다.
                        self._import_subtitles(self.store.job(public['id']))
                    else:
                        self.release_text_models()
                        self._process_job(self.store.job(public['id']))
                # 2) 텍스트 단계. 방금 끝난 영상뿐 아니라 전에 자막이 끝난 영상(completed)도 남은 요청이 있으면 이어 한다.
                #    실패·멈춘 영상은 자막이 없으므로 건너뛰고 다음 영상으로 간다.
                if self.store.job(public['id'])['state'] == 'completed':
                    if not self._finish_video(public['id'], batch_id):
                        # 길 c): 이 영상에서 기다린다. 뒤 영상의 STT 를 먼저 하지 않는다.
                        self.release_text_models()
                        return
            else:
                # 끝까지 돌았다. 그사이 재시도로 되돌린 앞 영상(queued)이 있으면 묶음을 running 으로 두고 한 번 더 돈다.
                # (for 의 else: break 없이 모든 영상을 돌았을 때만 여기로 온다.)
                if self.store.finish_batch(batch_id, keep_queued=True):
                    break
                # 되돌린 영상이 있다: 영상 목록을 새로 읽어 처음부터 한 번 더 돈다(끝난 영상은 위 조건들이 건너뛴다).
                batch = self.store.batch(batch_id)
                continue
            # 앱 종료·일시중지로 멈췄다.
            self.store.finish_batch(batch_id)
            break
        # 묶음을 떠나기 전에 텍스트 모델을 닫는다(다음 묶음의 STT 와 겹치지 않게).
        self.release_text_models()

    def _batch_running(self, batch_id):
        """묶음이 지금 running 인가(DB 를 한 번 읽는다). 묶음 행이 없으면 False.

        호출: batch(영상마다), _finish_video(텍스트 단계 앞뒤)
        왜 따로 있는가: store.batch() 는 모든 영상 정보를 함께 읽는다. 여기서는 상태 한 칸만 필요하다.
        """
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
        호출: batch (영상의 jobs.state 가 completed 일 때마다. 이미 다 끝난 영상에도 불린다)
        입력: job_id - 영상 ID, batch_id - 그 영상의 묶음(일시중지 여부 확인용)
        주의: 요청이 없는 단계(생성 범위 밖)는 recover 가 빈 목록을 주고 status 도 기다릴 상태가 아니어서 그냥 지나간다.
              execute 가 예외를 내면 inline_operation 이 남은 채 batch 밖으로 올라가고,
              _recover_operation 이 그 실행과 묶음을 함께 실패로 적는다.
        """
        # 0) 남은 요청이 없으면(가장 흔한 경우: 이미 다 끝난 앞 영상) 서비스 호출 없이 바로 넘어간다.
        if self._derived_done(job_id):
            return True
        # 목차 → 요약 → 문제 순서로 한 단계씩.
        for kind, service in self._text_services():
            # 서비스가 없거나 앱 종료 중이면 이 단계를 시작하지 않는다(남은 요청은 DB 에 그대로 남는다).
            if not service or self.stop_event.is_set():
                continue
            # 일시중지는 지금 네이티브 단계가 끝나기를 기다린 뒤, 시작 전 단계와 뒤 영상을 그대로 둔다.
            if not self._batch_running(batch_id):
                return True
            # 1) 이 영상의 pending 요청을 실행 행(queued)으로 바꾸고 그 ID 를 받아 그 자리에서 실행한다.
            #    서비스가 종료 중이면 None 이 와서 `or []` 로 받는다.
            for run_id in service.recover(job_id, enqueue=False) or []:
                self.inline_operation = (kind, run_id)
                self.prepare_text_model(service)
                service.execute(run_id)
                self.inline_operation = None
            # 일시중지로 끊긴 실행은 queued 로 남는다. 기다리지 않고 batch() 가 finish_batch 로 stopped 를 확정하게 한다.
            if not self._batch_running(batch_id):
                return True
            # 2) 실행 뒤에도 queued·running 이면 실행하지 못하고 보류된 것이다(모델 파일 없음, 설정 바뀜 등).
            status = service.status(job_id)
            if status['status'] in ('queued', 'running'):
                # CONFIG_CHANGED(요청 뒤 업데이트 등으로 설정이 바뀜)는 사용자가 다시 요청해야 풀린다. 여기서 기다리면
                # 묶음이 영원히 '실행 중'이고 다른 작업도 시작하지 못했다. 이 영상의 남은 단계는 두고 넘어간다.
                return status.get('blocked_reason') == 'CONFIG_CHANGED'
        return True

    def _derived_done(self, job_id):
        """이 영상에 남은 목차·요약·문제 요청(pending·queued·running)이 하나도 없는가. 표가 하나라도 없으면 모른다(False).

        막는 결함: 모델이 없어 뒤 영상에서 기다리는 동안 5초마다 묶음의 끝난 영상 전부를 recover·status(결과 검증·해시)로
            다시 봤다. 남은 요청이 없으면 그 검사는 아무것도 하지 않으므로 DB 한 번 확인으로 건너뛴다.
            다시 요청한 영상은 요청 행이 생기므로 그대로 이어서 처리된다.
        호출: _finish_video (맨 앞)
        보는 표: states.DERIVED_TABLES = analysis_requests·analysis_runs·summary_runs·question_runs
        보는 상태: states.DERIVED_PENDING_STATES = pending·queued·running
        주의: False 는 '남은 것이 있다'가 아니라 '건너뛸 수 없다'는 뜻이다. 그때는 서비스가 정확히 판단한다.
        """
        with self.store.connection() as db:
            # 네 표 중 이 DB 에 아직 만들어지지 않은 것이 있으면 빠른 길을 쓰지 않는다(없는 표를 SELECT 하면 오류다).
            tables = table_names(db)
            if not tables.issuperset(DERIVED_TABLES):
                return False
            # 표마다 한 행만 찾는다(LIMIT 1). 표 이름·상태 묶음은 코드 상수라 f-string 으로 넣고, job_id 만 바인딩한다.
            # 완성 예: SELECT 1 FROM summary_runs WHERE job_id=? AND state IN ('pending', 'queued', 'running') LIMIT 1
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
        입력: job - store.job() 결과(내부용 사전). id·path·model·model_repo·duration 을 쓴다. 상태는 processing 이다.
        끝나는 상태: completed(자막 저장) / stopped(사용자 정지·앱 종료 일시중지) / failed(그 밖의 모든 오류).
              예외를 밖으로 내지 않는다. 영상 하나의 실패가 묶음의 다음 영상을 막지 않는다.
              단, 실패·정지를 DB 에 적는 store 호출 자체가 실패하면 예외가 batch 밖으로 올라가 _recover_safely 가 받는다.
        화면 단계: model_loading → audio_analysis → transcription → saving → completed (또는 failed·stopped).
              단계별 소요 시간은 set_phase 가 열고, 끝날 때 여기서 닫는다(stage_times.close_safely).
        GPU: 인식 도중 GPU 오류가 나면 모델을 버리고 CPU 로 다시 올려, 저장된 체크포인트의 마지막 창부터 한 번만 이어 한다.
        """
        # generator - 가짜 모델 경로의 segment generator(finally 에서 닫는다). segments - 원본 자막 사전 목록.
        # stopped - JobStopped 로 빠져나왔는가.
        generator, segments, stopped = None, [], False
        options = self.inference_options(job)

        def checkpoint():
            # 멈춰도 되는 지점마다 부른다(시작 전, 모델 로딩 뒤, 인식 창 사이, 저장 직전).
            # 순서가 중요하다: 사용자 정지(와 stop() 이 먼저 적어 둔 일시중지)를 먼저 보아 JobStopped → stopped 로 남기고,
            # 일시중지 기록 없이 stop_event 만 켜진 경우에만 InterruptedError → failed 가 된다.
            if self.store.job(job['id'])['state'] == 'stop_requested':
                raise JobStopped()
            if self.stop_event.is_set():
                raise InterruptedError()

        def report_phase(phase, progress=False, heard=None):
            # checkpoints.transcribe 에 넘기는 진행 보고 함수. job_id 를 묶어 set_phase 로 전한다.
            self.set_phase(job['id'], phase, progress, heard)

        try:
            # ── 1. 시작 전 검사와 체크포인트 ──
            checkpoint()
            # 등록 때 한 오디오 트랙 검사를 모델을 올리기 전에 다시 한다(ENGINEERING 5.2 오디오 트랙 검사).
            require_audio_track(job['path'])
            from .checkpoints import checkpoint_manager   # 테스트가 checkpoints.checkpoint_manager 를 patch 한다
            checkpoints = checkpoint_manager(self.store, self.settings, job)
            # 이어 할 체크포인트가 있으면 열고 없으면 새로 만든다(create=True).
            # 입력 파일·모델·추론 설정(identity)이 저장된 것과 다르면 409(DomainError)로 이 영상이 실패한다.
            payload = checkpoints.open(job, options, create=True)

            # ── 2. 모델 로딩 ──
            self.set_phase(job['id'], 'model_loading')
            model = self.load_model(job['model'], job.get('model_repo'))
            # 모델 로딩은 중간에 끊을 수 없다. 그사이 들어온 정지 요청을 인식 시작 전에 확인한다.
            checkpoint()
            self.set_phase(job['id'], 'audio_analysis')

            # ── 3. 인식 ──
            # 진짜 모델(faster-whisper 는 feature_extractor, CohereASR 는 recognize 가 있다)과 테스트용 가짜 모델을 가른다.
            # 어느 체크포인트 관리자(창 방식)를 쓸지는 위 checkpoint_manager 가 모델 id 로 이미 골랐다.
            if hasattr(model, 'feature_extractor') or hasattr(model, 'recognize'):
                # 실제 모델: 확정 창 단위로 체크포인트를 남기며 인식한다.
                # 연 payload 를 넘긴다. 다시 열면 원본 영상(수 GB) 전체 SHA-256 을 한 번 더 계산한다.
                try:
                    segments = checkpoints.transcribe(model, job, options, checkpoint, report_phase, payload)
                except (JobStopped, InterruptedError, DomainError):
                    # 정지·종료·검증 오류는 GPU 실패가 아니다. 그대로 바깥 처리로 보낸다.
                    raise
                except Exception as exc:
                    # GPU 연산 오류일 수 있다. 정지 요청이 먼저이고, GPU 로 돌던 중이 아니면 그대로 실패시킨다.
                    # (checkpoint() 가 JobStopped 를 내면 GPU 를 끄지 않고 정지로 끝난다.)
                    checkpoint()
                    if not self.speech_gpu_failed(exc):
                        raise
                    # GPU 를 끄고, 마지막으로 저장한 창부터 CPU 로 이어 한다(메모리의 payload 는 믿지 않고 다시 읽는다).
                    # 체크포인트 identity 에 장치가 없어서 GPU 로 만든 체크포인트를 CPU 가 그대로 이어받을 수 있다.
                    self.set_phase(job['id'], 'model_loading')
                    model = self.load_model(job['model'], job.get('model_repo'))
                    self.set_phase(job['id'], 'audio_analysis')
                    # 두 번째 시도는 감싸지 않는다. CPU 에서도 실패하면 이 영상은 failed 다.
                    segments = checkpoints.transcribe(model, job, options, checkpoint, report_phase,
                                                      checkpoints.read(job['id']))
            else:
                # 테스트가 주입한 가짜 모델용 경로. 디코더 seek 가 없어 재개 위치를 남기지 않는다.
                generator, info = model.transcribe(job['path'], **options)
                checkpoint()
                self._collect_iterator_segments(job, generator, info, checkpoint, segments)

            # ── 4. 저장과 체크포인트 정리 ──
            # 저장 직전 마지막 정지 확인. 여기를 지나면 자막을 저장하고 completed 가 된다.
            checkpoint()
            self.set_phase(job['id'], 'saving')
            # 자막 저장과 함께 Store.complete 가 묶음의 생성 범위에 맞는 목차·요약·문제 요청을 남긴다(batch 가 이어서 처리).
            self.store.complete(job['id'], segments)
            self.set_phase(job['id'], 'completed', progress=True)
            try:
                checkpoints.cleanup_completed(job['id'])
            except (OSError, DomainError):
                # 자막은 이미 저장됐다. 체크포인트 파일을 못 지운 것은 실패로 보지 않는다.
                logging.warning('Completed checkpoint cleanup deferred')
        except JobStopped:
            # 사용자 정지 또는 앱 종료의 일시중지. 실패로 적지 않는다. 저장된 체크포인트는 지우지 않아 재시작 때 이어 한다.
            stopped = True
        except Exception as exc:
            # InterruptedError(종료 신호만 켜짐), DomainError(검증·체크포인트 불일치), 모델 로드·인식 오류가 모두 여기로 온다.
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
                # 긴 영상의 자막 목록을 다음 영상까지 들고 있지 않는다.
                segments.clear()
                generator = None
        # 열려 있던 단계 시간(audio 또는 subtitle)을 닫는다. 완료·정지·실패 모두 여기를 지난다.
        stage_times.close_safely(self.store, job['id'])
        # 정지 확정: JobStopped 로 나왔거나, 오류 처리와 엇갈려 들어온 정지 요청이 DB 에 남아 있는 경우.
        # fail_job 은 queued·processing 영상만 failed 로 바꾼다. 그래서 정지 요청 중(stop_requested)에 난 오류는
        # 실패로 덮이지 않고 여기서 stopped 로 확정된다. acknowledge_stop 은 stop_requested 일 때만 바꾸는 조건부 쓰기다.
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
        호출: _process_job (model_factory 로 주입한 가짜 모델일 때만. 실제 faster-whisper 는 checkpoints.transcribe 가 맡는다)
        입력: generator·info - model.transcribe 의 반환값(segment 는 start·end·text 와 선택적 words 를 가진다. 시각은 초)
              checkpoint - 정지·종료 확인 함수, segments - 결과를 덧붙일 목록(부르는 쪽 것을 그대로 채운다)
        출력: 없음. segments 에 {'start', 'end', 'text', 'words'?} 를 덧붙이고, jobs.processed·progress 를 갱신한다.
        """
        processed = 0
        # 등록 때 잰 영상 길이를 먼저 쓰고, 없으면(0·None) 모델이 알려 준 길이를 쓴다.
        duration = job['duration'] or info.duration
        self.set_phase(job['id'], 'transcription')
        for segment in generator:
            # segment 하나마다 정지를 확인한다. 정지하면 여기서 JobStopped 가 나가고 _process_job 이 generator 를 닫는다.
            checkpoint()
            # 끝 시각이 뒤로 가거나 영상 길이를 넘어도 진행률이 줄거나 1 을 넘지 않게 한다.
            processed = min(max(processed, segment.end), duration)
            self.store.update_job(job['id'], processed=processed,
                                  progress=min(.99, processed / duration) if duration > 0 else 0)
            text = segment.text.strip()
            # 빈 글이어도 진행 시각은 갱신한다(멈춘 것으로 보이지 않게). 미리보기에는 글이 있을 때만 들어간다.
            self.set_phase(job['id'], 'transcription', progress=True, heard=text)
            if text:
                original = {'start': segment.start, 'end': segment.end, 'text': text}
                # 단어 시각이 있으면 함께 남긴다(자막 분할이 쓴다). 없는 가짜 모델은 words 키 자체를 넣지 않는다.
                words = getattr(segment, 'words', None)
                if words:
                    original['words'] = [{'start': word.start, 'end': word.end, 'word': word.word}
                                         for word in words]
                segments.append(original)

    def _failure_message(self, job, exc):
        """인식 실패를 화면에 보여 줄 문구로 바꾼다. 모델을 아직 못 불러왔으면 모델 문제로 안내한다.

        호출: _process_job (store.fail_job 에 넘길 jobs.error 문구)
        판정 순서: 1) InterruptedError → 앱 종료 안내
                   2) DomainError → 그 문구 그대로(이미 화면용 한국어 문구다)
                   3) 지금 올라와 있는 모델 이름이 작업의 모델과 다름 → 모델 로드 실패 안내
                   4) 그 밖 → 일반 실패 안내
        주의: 예외의 원래 문구·경로는 화면에 내지 않는다(1·3·4 는 고정 문구). 자세한 것은 로그의 describe(exc) 로 본다.
        """
        if isinstance(exc, InterruptedError):
            return '앱 종료로 작업이 중단되었습니다. 재시도해주세요.'
        if isinstance(exc, DomainError):
            return str(exc)
        # load_model 이 끝까지 성공해야 model_name 이 작업의 모델 이름이 된다. 다르면 모델을 올리다 실패한 것이다.
        if self.model_name != job['model']:
            return (f"로컬 모델을 불러올 수 없습니다: {job.get('model_repo', job['model'])}. "
                    "파일·실행 환경·메모리를 확인해주세요. 다른 모델로 대체하지 않습니다.")
        return '영상 처리에 실패했습니다. 오디오·파일 손상·메모리를 확인하고 재시도해주세요.'

    @staticmethod
    def inference_options(job):
        """음성 인식 옵션. turbo 는 faster-whisper transcribe 옵션(한국어·beam 5·VAD·단어 시각, ENGINEERING 5.2),
        cohere 는 Cohere 방식 표시(한국어·verbatim·엔진·창 길이)다.

        체크포인트 파일에 이 옵션이 함께 저장되어, 재개할 때 옵션이 다르면 이어 붙이지 않는다.
        호출: _process_job, clip_retry(구간 다시 인식도 같은 옵션으로 인식), upload_routes(재시작·재시도 전에
              체크포인트를 열어 볼 때), 체크포인트 테스트들. 정적 메서드라 Worker.inference_options(job) 로 부른다.
        입력: job - 영상 사전(model 만 본다. 'cohere' 가 아니면 turbo 옵션).
        출력: model.transcribe(**options) 에 그대로 넘기는 사전(CohereASR.transcribe 는 옵션을 읽지 않는다).
              language 'ko' 고정(언어 자동 감지 없음), task 'transcribe'(번역하지 않음), beam_size 5,
              vad_filter True(무음 구간을 빼고 인식), word_timestamps True(자막 분할이 단어 시각을 쓴다).
        주의: 값을 바꾸면 체크포인트 identity 가 달라져 그 전에 멈춘 작업은 이어 하지 못하고 처음부터 다시 시작해야 한다.
              장치·compute_type 은 여기에 없다(체크포인트 identity 에 장치를 넣지 않는다, ENGINEERING 5.5).
        """
        if job.get('model') == 'cohere':
            from .cohere_asr import ENGINE, WINDOW_SECONDS
            return {'language': 'ko', 'engine': ENGINE, 'transcript_mode': 'verbatim', 'window_seconds': WINDOW_SECONDS}
        # turbo 옵션은 Cohere 도입 전과 바이트 단위로 같아야 한다(tests/test_turbo_frozen.py).
        return {'language': 'ko', 'task': 'transcribe', 'beam_size': 5, 'vad_filter': True,
                'word_timestamps': True}

    # -----------------------------------------------------------------------
    # MP4 렌더 (FFmpeg)
    # -----------------------------------------------------------------------
    # 렌더는 별도 모듈로 나누지 않고 Worker 메서드로 둔다(같은 큐·stop_event·process 를 쓴다).
    # 개발 환경에 FFmpeg 실행을 검증할 수단이 없어, 검증할 수 없는 구조 변경을 하지 않았다.

    def render(self, render_id, srt, cancel_event=None, max_bytes=None, reserve_bytes=0):
        """자막(SRT 바이트)을 영상에 입혀 outputs/<render_id>/subtitled.mp4 를 만든다.

        입력: srt - 렌더할 SRT 바이트, cancel_event - 일괄 MP4 생성 취소 신호,
              max_bytes - 결과 파일 최대 크기, reserve_bytes - 렌더 중 남겨야 할 디스크 여유(바이트)
        출력: renders 행 state='completed'·path 또는 'failed'·화면용 오류 문구
        주의: partial.mp4 에 쓴 뒤 완성되면 이름을 바꾼다. 실패하면 이 작업이 만든 partial 만 지운다.
        호출: _dispatch (JOB_RENDER 항목. Worker 스레드)
        상태 전이(renders.state): queued → rendering → completed 또는 failed. 화면은 /api/renders/{id} 로 확인한다.
        영상: libx264(preset veryfast, crf 20, yuv420p)로 다시 인코딩하며 자막을 그려 넣는다(원본 영상은 바꾸지 않는다).
        소리: 첫 오디오 트랙을 AAC 로. 오디오가 없으면 영상만 만든다('0:a:0?' 의 물음표).
        멈추는 조건(RENDER_POLL_SECONDS 마다 검사): 일괄 취소, 앱 종료, 결과 파일이 max_bytes 초과, 디스크 여유 부족.
        주의: store.render·store.job 이 실패하면(없는 렌더·영상) 예외가 run 까지 올라가 _recover_operation 이
              renders 행을 failed 로 적는다. 그 뒤(FFmpeg 실행 이후)의 오류는 이 함수가 직접 failed 로 적는다.
        """
        render = self.store.render(render_id)
        job = self.store.job(render['job_id'])
        ffmpeg = self.settings.ffmpeg()
        # 큐에서 기다리는 사이 FFmpeg 가 없어졌거나 일괄 다운로드가 취소됐으면 폴더도 만들지 않고 끝낸다.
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
        # FFmpeg 인자:
        #   -hide_banner -loglevel error  출력 최소화(stdout·stderr 는 어차피 버린다)
        #   -nostdin                      입력을 기다리며 멈추지 않게
        #   -n                            출력 파일이 이미 있으면 덮어쓰지 않고 실패(남의 partial 을 건드리지 않는다)
        #   -map 0:v:0 -map 0:a:0?        첫 영상 트랙과 첫 오디오 트랙(오디오는 없어도 됨)
        #   -vf subtitles=...             자막을 화면에 그려 넣는다(libass)
        #   -movflags +faststart          재생 정보를 파일 앞에 두어 내려받는 중에도 재생이 시작되게
        # 입력(job['path'])과 출력(partial)은 경로를 그대로 넘기고, 자막 파일만 cwd(folder) 기준 이름으로 찾는다.
        command = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-n',
                   '-i', job['path'], '-map', '0:v:0', '-map', '0:a:0?',
                   '-vf', subtitle_filter(),
                   '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p',
                   '-c:a', 'aac', '-movflags', '+faststart', str(partial)]
        try:
            # ── 2. FFmpeg 실행과 감시(취소·용량·디스크) ──
            from .file_safety import regular_media_file
            # 원본 영상이 링크가 아닌 일반 파일인지 실행 직전에 다시 본다. 문제가 있으면 DomainError 문구가 그대로 화면에 간다.
            regular_media_file(job['path'])
            # 출력은 읽지 않으므로 버린다(파이프가 차서 FFmpeg 가 멈추는 일이 없다). Windows 에서는 콘솔 창을 띄우지 않는다.
            # env 가 None 이면 현재 환경을 그대로 물려받는다(render_environment).
            self.process = subprocess.Popen(command, cwd=folder, stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL,
                                            env=render_environment(folder, self.settings.ffmpeg_fonts()),
                                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            # FFmpeg 가 끝날 때까지 RENDER_POLL_SECONDS 마다 깨어 멈출 조건을 본다.
            # 조건에 걸리면 DomainError 를 던지고, 아래 except 가 FFmpeg 를 끝내고 partial 을 지운다.
            while self.process.poll() is None:
                # 일괄 다운로드 취소 또는 앱 종료.
                if (cancel_event and cancel_event.is_set()) or self.stop_event.is_set():
                    raise DomainError('MP4 생성이 취소되었습니다.')
                # 지금까지 쓴 크기가 한도(바이트)를 넘었다. max_bytes 가 None·0 이면 검사하지 않는다.
                if max_bytes and partial.is_file() and partial.stat().st_size > max_bytes:
                    raise DomainError('MP4 파일 용량 제한을 초과했습니다. 영상을 나눠주세요.')
                # 렌더 폴더가 있는 디스크의 남은 공간이 reserve_bytes 아래로 내려갔다(기본 0 이면 걸리지 않는다).
                if shutil.disk_usage(folder).free < reserve_bytes:
                    raise DomainError('MP4 생성 중 디스크 여유 공간이 부족합니다.')
                try:
                    self.process.wait(timeout=RENDER_POLL_SECONDS)
                except subprocess.TimeoutExpired:
                    # 아직 도는 중이다. 다음 주기로.
                    pass

            # ── 3. 결과 확인과 완성 파일로 이름 바꾸기 ──
            # 실패로 보는 경우: 종료 코드가 0 이 아님, 그사이 앱 종료 신호가 켜짐(close 가 terminate 했을 수 있다),
            # 출력 파일이 없거나 0 바이트.
            code = self.process.returncode
            if code or self.stop_event.is_set() or not partial.is_file() or not partial.stat().st_size:
                raise RuntimeError('FFmpeg rendering failed')
            # 완성된 뒤에만 최종 이름이 생긴다. subtitled.mp4 가 있으면 온전한 파일이다.
            partial.replace(final)
            self.store.update_render(render_id, 'completed', path=final)
        except Exception as exc:
            logging.error('Render failed (%s)', describe(exc))
            # 아직 돌고 있으면 끝낸 뒤에 지운다(Windows 는 열려 있는 파일을 지우지 못한다).
            self._stop_ffmpeg()
            if partial.is_file():
                partial.unlink()   # 이 작업이 만든 미완성 출력만 지운다.
            # DomainError 는 화면용 문구라 그대로 쓰고, 그 밖은 원인 후보를 묶은 고정 문구로 바꾼다
            # (stderr 를 버리므로 FFmpeg 가 실패한 정확한 이유는 남지 않는다).
            if isinstance(exc, DomainError):
                message = str(exc)
            else:
                message = 'MP4 생성에 실패했습니다. FFmpeg 필터·한국어 폰트·영상 코덱·디스크 공간을 확인해주세요.'
            self.store.update_render(render_id, 'failed', error=message)
        finally:
            # close 가 다른 스레드에서 읽으므로 끝난 프로세스 참조를 남기지 않는다.
            self.process = None

    def _stop_ffmpeg(self):
        """실행 중인 FFmpeg 를 terminate 하고, RENDER_TERMINATE_GRACE 초 안에 안 끝나면 kill 한다.

        호출: render 의 except (취소·한도 초과·오류). 이미 끝났거나 아직 띄우지 못했으면 아무것도 하지 않는다.
        주의: kill 뒤의 wait 에는 시간 제한이 없다. 프로세스가 완전히 끝나야 partial.mp4 를 지울 수 있다.
        """
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=RENDER_TERMINATE_GRACE)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
