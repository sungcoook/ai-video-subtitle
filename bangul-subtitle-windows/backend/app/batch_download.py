"""
batch_download.py - 묶음의 저장본 자막·MP4·목차를 ZIP 하나로 만들어 내려주는 백그라운드 관리자.

전체 흐름에서의 위치(batch_download_routes 가 HTTP 를 맡는다):
  1. 계획  GET  → plan()      : 포함·제외 영상과 plan_key 를 화면 확인 창에 보여 준다.
  2. 확인  POST → start()     : 화면이 보낸 plan_key 가 지금 계획과 같을 때만 작업(task)을 큐에 넣는다.
  3. 생성  스레드 → _build()   : 자막 고정(_snapshot) → (MP4면 렌더) → partial.zip → download.zip
                               진행 상태는 status() 로 화면 진행률에 나타난다.
  4. 전송  GET  → acquire()    : 임대(lease)를 잡고 download.zip 을 스트리밍한다. 끝나면 release().
  5. 정리  cleanup()/TTL       : 내려받았거나 취소·실패했거나 TTL(settings.batch_ttl_seconds)이
                               지난 작업 폴더를 지운다.

작업 상태: queued → preparing → (rendering) → zipping → ready → downloaded / expired
           어느 단계에서든 → failed / cancelled
파일 위치: outputs/batch_downloads/<32자리 UUID>/  (.batch-export 표시 파일, <작업 ID>.caption, partial.zip,
           download.zip). ZIP 바이트는 메모리에 모으지 않고 디스크에 쓴다.

원칙:
  - 결과 단위는 영상 한 개다. ZIP 은 영상별 결과 파일을 나란히 담는 봉투일 뿐이고, 묶음(폴더) 전체를
    하나로 합친 자막·목차는 만들지 않는다. 목차 ZIP 도 영상마다 폴더 하나씩이다.
  - 계획 이후 저장본이 바뀌면 plan_key 가 달라져 409 로 멈춘다(사용자가 확인한 대상만 내려준다).
  - 단계마다 _check() 로 취소·종료·용량 제한·디스크 여유를 본다.
  - 동시에 진행하는 작업은 서버 전체에서 하나다(start 가 409 로 막는다). 생성 스레드도 하나다.
  - 작업 표(self.tasks)는 메모리에만 있다. 서버를 다시 켜면 작업 ID 는 모두 404 가 되고,
    남은 폴더는 _remove_orphans 가 지운다.
  - 임대 중인 작업은 지우지 않는다. 작업 초기화(reset_jobs)·기록 삭제(history)도 공개 메서드
    busy_batch_ids()·batch_tasks()·forget_batch() 로 상태를 확인한다.

용량 설정(config.Settings, 단위 바이트·초):
  batch_max_bytes     ZIP 하나(와 그 안에 넣을 내용 합계)의 상한. 환경 변수 SUBTITLE_BATCH_MAX_MB, 기본 10240MB.
  batch_reserve_bytes 작업 중에도 디스크에 남겨 둘 여유. SUBTITLE_BATCH_RESERVE_MB, 기본 512MB.
  batch_ttl_seconds   ready 가 된 ZIP 을 보관하는 시간. SUBTITLE_BATCH_TTL_SECONDS, 기본 3600초.

주요 공개 함수:
  archive_names(jobs, fmt)          ZIP 안 항목 이름(겹치면 번호를 붙인다)
  BatchDownloads.plan / start       계획 조회, 확인한 계획으로 작업 시작
  BatchDownloads.status / cancel    진행 상태, 취소
  BatchDownloads.acquire / release  전송 임대 잡기·반납
  BatchDownloads.cleanup / close    TTL 정리, 서버 종료 정리
  BatchDownloads.busy_batch_ids / batch_tasks / forget_batch   기록 관리·초기화가 쓰는 조회

의존: store(DB, import 하지 않고 생성자 인자로 받는다), worker(MP4 렌더·목차 모델, 생성자 인자),
      subtitle_exports(EXPORT_FORMATS·export_text), batch_export_plan.build_plan, download_names.download_filename,
      history.ensure_batch_visible, media_probe(AUDIO_RENDER_MESSAGE·is_audio_only: 음성 파일 판별),
      subtitle_import(SUBTITLE_RENDER_MESSAGE·is_subtitle_source: 자막 파일 작업 판별), states(상태 묶음 상수),
      file_safety(MIB·UUID_HEX_NAME), errors.DomainError, diagnostics.describe(로그용 예외 요약),
      segment_edits.current_segments·analysis_status·analysis_topics·analysis_compat·analysis_exports(지연 import)
  이 파일을 쓰는 모듈: main(조립·종료), batch_download_routes(HTTP), history.runtime_busy, reset_jobs
"""
# 표준 라이브러리: json(목차 고정 파일·manifest.json), logging(실패 로그), queue(생성 스레드 작업 큐),
# shutil(디스크 여유·폴더 재귀 삭제), threading(생성 스레드·잠금·취소 신호), time(TTL·렌더 행 시각),
# uuid(작업·렌더 ID), zipfile(ZIP 쓰기), pathlib.Path(경로)
import json
import logging
import queue
import shutil
import threading
import time
import uuid
import zipfile
from pathlib import Path

# 로그에 경로·문구 없이 예외 종류와 호출 위치만 남기는 요약 함수
from .diagnostics import describe
# 포함·제외 영상과 plan_key 를 담은 확인 계획을 만드는 순수 함수
from .batch_export_plan import build_plan
# 작업 행으로 내려받을 파일 이름을 짓는 함수(ZIP 안 항목 이름·ZIP 이름)
from .download_names import download_filename
# 화면에 한글 문구와 HTTP 상태 코드로 전달되는 업무 오류
from .errors import DomainError
# MIB - 1MiB 복사 조각, UUID_HEX_NAME - 32자 16진 작업 폴더 이름 정규식
from .file_safety import MIB, UUID_HEX_NAME
# 없는 묶음 404·휴지통 묶음 410 을 내는 확인 함수
from .history import ensure_batch_visible
# 음성 파일 판별과 MP4 를 만들 수 없을 때의 제외 사유 문구
from .media_probe import AUDIO_RENDER_MESSAGE, is_audio_only
# 자막 파일 작업 판별과 MP4 를 만들 수 없을 때의 제외 사유 문구
from .subtitle_import import SUBTITLE_RENDER_MESSAGE, is_subtitle_source
# 초기화 중 묶음 상태('resetting'·'reset_failed'), 재사용할 수 있는 렌더 상태(queued·rendering·completed)
from .states import RESETTING_BATCH_STATES, REUSABLE_RENDER_STATES
# 자막 형식 목록(txt·srt·vtt·smi)과 자막 줄 → 파일 바이트 변환
from .subtitle_exports import EXPORT_FORMATS, export_text

# 일괄 다운로드가 받는 형식. 자막 4종(txt·srt·vtt·smi)에 'mp4'(자막 입힌 영상)와 'analysis'(목차 내보내기)를 더한다.
# 화면이 보내는 format 값이 이 안에 없으면 _plan 이 400 으로 거절한다.
FORMATS = (*EXPORT_FORMATS, 'mp4', 'analysis')
TERMINAL = ('ready', 'failed', 'cancelled', 'downloaded', 'expired')   # 생성 스레드가 더 손대지 않는 상태
# 완료되지 않은 영상을 계획에서 뺄 때 화면에 보여 줄 사유(키는 jobs.state).
# 표에 없는 상태(completed 인데 자막이 0개)는 '인식된 자막 결과 없음' 으로 나간다(_plan).
REASONS = {'waiting': '추론 시작 전', 'queued': '추론 대기 중',
           'processing': '추론 처리 중', 'failed': '추론 실패',
           'stop_requested': '일시중지 중', 'stopped': '일시중지됨', 'interrupted': '추론 중단됨'}

OWNED_MARKER = '.batch-export'                     # 이 관리자가 만든 폴더라는 표시 파일
# ZIP 크기 추정 여유. 항목마다 헤더 몫 1KiB, 압축이 오히려 늘어날 경우 대비 1%.
# 경험적으로 정한 값(검증: tests/test_whitebox_batch_upload.py 의 test_size_and_space_limits 등 용량 한도 시험).
ZIP_ENTRY_OVERHEAD_BYTES = 1024
ZIP_EXPANSION_DIVISOR = 100
RENDER_POLL_SECONDS = .25    # MP4 렌더 완료를 확인하는 간격
IDLE_CLEANUP_SECONDS = 10    # 큐가 비어 있을 때 TTL 정리를 도는 간격


def archive_names(jobs, fmt):
    """ZIP 안에서 쓸 평평한(폴더 없는) 이름 목록. 대소문자만 다른 이름도 충돌로 보고 번호를 붙인다.

    호출: batch_export_plan.build_plan(archive_namer 인자로 받는다)
    입력: jobs - 내려받을 작업 행(dict) 목록, fmt - download_names.EXTENSIONS 의 확장자
    출력: jobs 와 같은 순서·같은 길이의 파일명 목록. 겹치는 두 번째부터 '_2', '_3' … 이 붙는다.
    왜: 대소문자를 구분하지 않는 파일 시스템(Windows 기본)에 ZIP 을 풀면 'A.srt' 와 'a.srt' 가
        서로 덮어쓴다. 그래서 casefold 한 이름으로 충돌을 본다.
    """
    used, names = set(), []
    for job in jobs:
        # 번호 1 은 번호 없는 이름이다. 이미 쓴 이름이면 2부터 올려 가며 빈 이름을 찾는다.
        number = 1
        name = download_filename(job, fmt, number)
        while name.casefold() in used:
            number += 1
            name = download_filename(job, fmt, number)
        used.add(name.casefold())
        names.append(name)
    return names


def _estimated_archive_bytes(content_bytes, count):
    """내용 content_bytes 바이트, 항목 count 개를 담을 ZIP 의 예상 최대 크기(바이트).

    호출: _build(ZIP 쓰기 전 최종 확인), _render_all(MP4 를 하나 렌더할 때마다)
    계산: 내용 그대로 + 항목마다 1KiB + 내용의 1%. 압축으로 줄어드는 몫은 세지 않는 보수적 추정이라,
          이 값이 batch_max_bytes 를 넘으면 실제로 써 보지 않고 거절한다(_check 의 additional).
    """
    return content_bytes + count * ZIP_ENTRY_OVERHEAD_BYTES + content_bytes // ZIP_EXPANSION_DIVISOR


class BatchDownloads:
    """일괄 ZIP 작업 표(self.tasks)와 생성 스레드 하나를 가진 관리자.

    호출: main 의 lifespan 이 서비스 조립 때 BatchDownloads(store, settings, worker) 로 한 번 만든다(app.state.batch_downloads).
    작업(task) dict: 계획 필드 + id·state·진행 카운터·error·bytes·expires 와 내부 필드
                     _cancel(Event), _leases(0 또는 1, 전송 중), _folder(작업 폴더 Path).
                     '_' 로 시작하는 필드는 status() 응답에서 빠진다.
    주의: self.lock(RLock) 안에서만 tasks 를 읽고 바꾼다. ZIP 생성은 batch-zip-worker 스레드 하나가 한다.

    작업(task) 필드(status() 로 화면에 나가는 것):
      batch_id·format·encoding·plan_key·files·excluded·total·available·excluded_count  build_plan 의 계획 그대로
      id            작업 ID(32자리 UUID hex). 폴더 이름이기도 하다.
      state         모듈 설명의 작업 상태
      completed     ZIP 에 다 쓴 영상 수(진행률 분자, 분모는 available)
      render_completed / render_total   MP4 형식에서 렌더가 끝난 영상 수 / 전체(다른 형식은 0)
      reused        새로 렌더하지 않고 기존 렌더 행을 다시 쓴 영상 수
      current_name  지금 다루는 영상 이름(실패하면 failed_video 로 옮겨 적는다)
      error         실패 문구(화면 표시용), bytes - 지금까지 쓴 ZIP 크기
      created / expires   UNIX 초. expires 는 ready 가 될 때 정해진다(그 전에는 None).
      filename      내려받을 ZIP 파일 이름(계획의 archive_filename)
      cleanup_error 폴더 삭제에 실패했을 때만 True 로 생긴다(_cleanup_task).
    스레드: plan·start·status·cancel·acquire 는 HTTP 요청 스레드, _build 이하는 생성 스레드,
            release 는 전송을 끝낸 요청 쪽(이벤트 루프)에서 불린다. 그래서 lock 이 재진입 가능(RLock)하다.
    """

    def __init__(self, store, settings, worker):
        # store: DB 접근, settings: 경로·용량 설정, worker: MP4 렌더 제출과 목차 모델 정보(worker.analyses.model)
        self.store, self.settings, self.worker = store, settings, worker
        self.root = settings.outputs / 'batch_downloads'
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        # 작업 ID → task dict. 끝난 작업도 서버가 꺼질 때까지(또는 forget_batch 까지) 남아 상태 조회에 답한다.
        self.tasks = {}
        # 생성 스레드가 꺼내 갈 작업 ID 큐. None 은 종료 신호다(close).
        self.queue = queue.Queue()
        self.stopping = threading.Event()
        # 스레드를 띄우기 전에 지난 실행의 폴더를 지운다(이 시점에는 다른 스레드가 폴더를 쓰지 않는다).
        self._remove_orphans()
        self.thread = threading.Thread(target=self._run, name='batch-zip-worker', daemon=True)
        self.thread.start()

    # -----------------------------------------------------------------------
    # 다른 서비스가 쓰는 조회·정리(작업 초기화, 기록 삭제)
    # -----------------------------------------------------------------------

    def busy_batch_ids(self):
        """ZIP 을 준비 중이거나 전송 중인 묶음 ID 집합.

        호출: history.runtime_busy(기록 목록·휴지통 이동·영구 삭제 요청마다)
        왜: ZIP 작업은 DB 에 남지 않아 History.busy 의 SQL 로는 보이지 않는다. 이 집합에 든 묶음은
            휴지통으로 옮기거나 영구 삭제할 수 없다.
        """
        with self.lock:
            return {task['batch_id'] for task in self.tasks.values() if _busy(task)}

    def batch_tasks(self, batch_id):
        """묶음 하나의 작업 목록 [(작업 ID, 작업 폴더 Path, 진행·전송 중 여부)].

        호출: reset_jobs.ResetJobs._download_paths(manifest 가 삭제 대상을 모을 때)
        주의: 끝난 작업(downloaded·cancelled 등)도 표에 남아 있어 함께 나온다. 폴더는 이미 지워졌을 수 있다.
        """
        with self.lock:
            return [(task_id, task.get('_folder'), _busy(task))
                    for task_id, task in self.tasks.items() if task['batch_id'] == batch_id]

    def forget_batch(self, batch_id):
        """초기화가 끝난 묶음의 작업 기록을 표에서 지운다(폴더는 초기화가 이미 격리·삭제했다).

        호출: reset_jobs.ResetJobs.finish(batches 행까지 지운 뒤)
        주의: 큐에 아직 남은 작업 ID 가 있을 수 있다. _run 은 표에 없는 ID 를 건너뛴다.
        """
        with self.lock:
            # 순회 중에 dict 를 바꾸지 않도록 지울 ID 목록을 먼저 만든다.
            for task_id in [key for key, task in self.tasks.items() if task['batch_id'] == batch_id]:
                del self.tasks[task_id]

    # -----------------------------------------------------------------------
    # 계획과 시작 (HTTP 요청 스레드)
    # -----------------------------------------------------------------------

    def plan(self, batch_id, fmt, encoding='utf-8'):
        """화면 확인 창에 보여 줄 계획. 한 읽기 트랜잭션 안에서 만든다.

        호출: GET /api/batches/{id}/download-plan(batch_download_routes), start(잠금 안에서 재계산)
        입력: batch_id - 묶음 ID, fmt - FORMATS 중 하나, encoding - 'utf-8' 또는 'cp949'(smi 만)
        출력: batch_export_plan.build_plan 의 dict(plan_key·files·excluded·archive_filename·개수들)
        실패: 형식·인코딩이 이상하면 400, 없는 묶음 404, 휴지통 묶음 410, 초기화 중인 묶음 409.
        주의: 아무것도 쓰지 않는다. 작업을 만들지 않으므로 여러 번 불러도 된다.
        """
        with self.store.connection() as db:
            # BEGIN 으로 읽기 스냅샷을 잡아, 영상마다 자막 수를 세는 동안 다른 저장이 끼어들어도 한 시점의 계획이 된다.
            db.execute('BEGIN')
            return self._plan(db, batch_id, fmt, encoding)

    def _plan(self, db, batch_id, fmt, encoding):
        """DB 에서 묶음의 작업을 골라 포함·제외로 나누고 build_plan 으로 계획을 만든다.

        주의: tests/test_file_contracts.py 가 BatchDownloads.__new__ 로 store 만 넣고 부른다.
              그래서 목차(analysis)가 아닌 형식에서는 self.settings·self.worker·self.root 를 쓰지 않는다.

        호출: plan(화면 계획), _snapshot(생성 스레드가 자막을 고정하기 직전 재확인)
        입력: db - 호출자가 연 트랜잭션의 연결. 같은 연결로 읽어야 계획과 고정 내용이 같은 시점이 된다.
        포함 조건: jobs.state='completed' 이고 저장본 기준 자막이 1개 이상.
                   MP4 는 영상 트랙이 있는 파일만, 목차는 지금 모델·설정으로 만든 최신 결과가 있는 영상만.
        제외된 영상은 사유와 함께 excluded 에 들어가 확인 창에 보인다(사용자가 allow_partial 로 동의해야 시작된다).
        """
        # 1) 형식·인코딩 검사. CP949 는 SMI 에서만 받는다(나머지 형식은 UTF-8 고정).
        if fmt not in FORMATS or encoding not in ('utf-8', 'cp949') or (fmt != 'smi' and encoding != 'utf-8'):
            raise DomainError('파일 형식 또는 인코딩이 유효하지 않습니다.')
        # 2) 묶음이 있고 휴지통이 아닌지(404·410), 초기화가 파일을 옮기는 중이 아닌지(409).
        ensure_batch_visible(db, batch_id)
        batch = db.execute('SELECT state FROM batches WHERE id=?', (batch_id,)).fetchone()
        if batch['state'] in RESETTING_BATCH_STATES:
            raise DomainError('작업 초기화 중에는 ZIP을 준비할 수 없습니다.', 409)
        # 3) 묶음의 모든 영상을 등록 순서(position)대로 읽는다. 이 행 전체가 plan_key 해시에 들어가므로
        #    state·revision 뿐 아니라 여기 고른 열(이름·길이·모델·분할 설정) 중 하나만 바뀌어도 키가 달라진다.
        #    model·interval_seconds·segmentation_mode·batch_created 는 MP4·ZIP 파일명(download_names)에 쓴다.
        jobs = [dict(row) for row in db.execute('''SELECT j.id,j.name,j.relative_path,j.state,j.revision,j.duration,
            j.model,j.interval_seconds,j.segmentation_mode,b.created AS batch_created
            FROM jobs j JOIN batches b ON b.id=j.batch_id WHERE batch_id=? ORDER BY position''', (batch_id,))]
        # 4) 영상마다 포함·제외를 가른다. 제외 사유는 먼저 걸린 것 하나만 적는다.
        available, excluded = [], []
        for job in jobs:
            from .segment_edits import current_segments
            # 저장본 기준 자막 수(병합·분할 수정이 반영된 수).
            job['segment_count'] = len(current_segments(db, job['id']))
            # 처리가 끝나지 않았거나, 끝났어도 인식된 자막이 없는 영상(무음 등).
            if job['state'] != 'completed' or not job['segment_count']:
                excluded.append(_excluded(job, REASONS.get(job['state'], '인식된 자막 결과 없음')))
                continue
            # 음성 파일(확장자로 판별)에는 자막을 입힐 화면이 없어 MP4 를 만들 수 없다.
            if fmt == 'mp4' and is_audio_only(job['name']):
                excluded.append(_excluded(job, AUDIO_RENDER_MESSAGE))
                continue
            # 자막 파일 작업도 입힐 영상이 없어 MP4 를 만들 수 없다.
            if fmt == 'mp4' and is_subtitle_source(job['name']):
                excluded.append(_excluded(job, SUBTITLE_RENDER_MESSAGE))
                continue
            # 목차는 결과가 없거나 낡았으면 제외한다. 통과하면 job 에 analysis_id·analysis_revision 이 붙어
            # plan_key 에도 들어간다(목차를 다시 만들면 키가 달라진다).
            if fmt == 'analysis':
                reason = self._attach_analysis(db, job)
                if reason:
                    excluded.append(_excluded(job, reason))
                    continue
            available.append(job)
        return build_plan(batch_id, fmt, encoding, jobs, available, excluded,
                          archive_namer=archive_names, filename=download_filename)

    def _attach_analysis(self, db, job):
        """목차 결과가 최신이면 job 에 analysis_id·analysis_revision 을 붙이고 None, 아니면 제외 사유.

        입력: db - _plan 의 연결, job - 작업 행 dict(여기서 직접 고쳐 쓴다)
        출력: None(포함) 또는 화면에 보일 사유 문자열('목차 갱신 필요' / '목차 준비 안 됨')
        판정: analysis_status.current 가 지금 목차 모델(identity)과 설정 지문(fingerprint)으로 만든 결과인지 본다.
              status 가 'stale' 이면 '목차 갱신 필요', 그 밖에 결과가 없으면 '목차 준비 안 됨' 이다.
        """
        from .analysis_status import current
        from .analysis_topics import fingerprint
        # 목차 모델 정보는 Worker 가 가진 목차 서비스(worker.analyses)에서 읽는다.
        model = self.worker.analyses.model
        analysis = current(db, job['id'], identity=model.identity, config_fingerprint=fingerprint(model))
        if not analysis['available']:
            return '목차 갱신 필요' if analysis['status'] == 'stale' else '목차 준비 안 됨'
        job['analysis_id'] = analysis['result']['analysis_id']
        job['analysis_revision'] = analysis['result']['analysis_revision']
        return None

    def start(self, batch_id, fmt, encoding, plan_key, allow_partial, ffmpeg_available):
        """사용자가 확인한 계획(plan_key)으로 ZIP 작업을 큐에 넣고 첫 상태를 돌려준다.

        실패: 처리기 중지(503), 다른 작업 진행 중(409), 계획 변경(409), 대상 없음(409),
              제외 영상이 있는데 부분 다운로드 미허용(409), MP4인데 FFmpeg 없음(503).
        주의: 동시에 작업 하나만 진행한다(전역 디스크·CPU 사용을 제한).

        호출: POST /api/batches/{id}/downloads(control 잠금 안)
        입력: plan_key - 화면이 계획을 받을 때의 해시(64자리 hex), allow_partial - 제외 영상이 있어도
              받겠다는 사용자 동의, ffmpeg_available - app.state.ffmpeg['available']
        출력: status() 와 같은 dict(state='queued'). 화면은 그 id 로 진행률을 묻는다.
        부작용: self.tasks 에 작업을 넣고 큐에 ID 를 넣는다. 폴더는 아직 만들지 않는다(_snapshot 이 만든다).
        """
        with self.lock:
            # 1) 생성 스레드가 죽었거나 종료 중이면 큐에 넣어도 아무도 꺼내지 않는다.
            if self.stopping.is_set() or not self.thread.is_alive():
                raise DomainError('일괄 다운로드 처리기가 중지되었습니다. 관리자에게 확인해주세요.', 503)
            # 2) TTL 이 지난 ZIP 을 먼저 치운다(디스크를 비워 새 작업의 공간 검사를 정확하게 한다).
            self.cleanup()
            # 3) 끝나지 않은 작업(queued·preparing·rendering·zipping)이 하나라도 있으면 거절한다.
            #    ready 는 TERMINAL 이라 막지 않는다. 받지 않은 ZIP 이 남아 있어도 새 작업을 시작할 수 있다.
            if any(task['state'] not in TERMINAL for task in self.tasks.values()):
                raise DomainError('일괄 다운로드를 준비 중입니다. 완료하거나 취소한 뒤 다시 요청해주세요.', 409)
            # 4) 계획을 지금 다시 만들어 사용자가 본 계획과 같은지 비교한다.
            plan = self.plan(batch_id, fmt, encoding)
            if plan['plan_key'] != plan_key:
                raise DomainError('작업 상태나 저장본이 변경되었습니다. 다운로드 대상을 다시 확인해주세요.', 409)
            # 5) 담을 영상이 하나도 없으면 빈 ZIP 을 만들지 않는다.
            if not plan['available']:
                raise DomainError('완료된 자막 결과가 없습니다.', 409)
            # 6) 빠지는 영상이 있는데 화면이 동의(allow_partial)를 보내지 않았다.
            if plan['excluded_count'] and not allow_partial:
                raise DomainError('완료되지 않은 영상의 제외 사유를 확인해주세요.', 409)
            # 7) MP4 는 FFmpeg 로 자막을 입힌다. 없으면 시작하지 않는다.
            if fmt == 'mp4' and not ffmpeg_available:
                raise DomainError('FFmpeg가 준비되지 않아 MP4를 생성할 수 없습니다.', 503)
            # 8) 작업을 만든다. 계획 필드를 그대로 복사해 두므로 이후 DB 가 바뀌어도 files·excluded 는 고정이다.
            task_id = uuid.uuid4().hex
            task = {**plan, 'id': task_id, 'state': 'queued', 'completed': 0,
                    'render_completed': 0, 'render_total': plan['available'] if fmt == 'mp4' else 0,
                    'reused': 0, 'current_name': '', 'error': None, 'failed_video': None,
                    'bytes': 0, 'created': time.time(), 'expires': None,
                    'filename': plan['archive_filename'],
                    '_cancel': threading.Event(), '_leases': 0, '_folder': self.root / task_id}
            self.tasks[task_id] = task
            self.queue.put(task_id)
            return self.status(task_id)

    # -----------------------------------------------------------------------
    # 상태 조회와 취소
    # -----------------------------------------------------------------------

    def _task(self, task_id):
        """작업 ID 의 task dict. 없으면 404.

        주의: 호출자가 self.lock 을 잡고 부른다. 작업 표는 메모리에만 있어 서버를 다시 켜면 모든 ID 가 여기서 404 다.
              화면(batch-download.js)은 이 404 를 받으면 기억해 둔 작업을 실패로 끝낸다.
        """
        if task_id not in self.tasks:
            raise DomainError('일괄 다운로드 작업이 없습니다. 서버가 재시작됐다면 다시 요청해주세요.', 404)
        return self.tasks[task_id]

    def _update(self, task, **fields):
        """생성 스레드가 진행 필드(state·current_name·bytes 등)를 바꿀 때 쓴다.

        왜: status() 가 요청 스레드에서 같은 dict 를 읽으므로 잠금 안에서 한 번에 바꾼다.
        """
        with self.lock:
            task.update(fields)

    def status(self, task_id):
        """화면 진행률용 작업 상태. 내부 필드('_')는 빼고 downloading(전송 중 여부)을 더한다.

        호출: GET /api/batch-downloads/{id}(화면이 주기적으로), start·cancel 의 반환값
        출력: 클래스 설명의 작업 필드 + 'downloading'(bool). JSON 으로 그대로 나간다.
        부작용: 조회할 때마다 TTL 정리(cleanup)를 먼저 돈다. 그래서 만료된 ZIP 은 조회 응답에서 바로 expired 로 보인다.
        실패: 없는 작업 404.
        """
        with self.lock:
            self.cleanup()
            task = self._task(task_id)
            # '_cancel'(Event)·'_folder'(Path)는 JSON 으로 만들 수 없고 화면에 줄 정보도 아니다.
            return {**{key: value for key, value in task.items() if not key.startswith('_')},
                    'downloading': bool(task['_leases'])}

    def cancel(self, task_id):
        """취소 신호를 보낸다. 대기 중이거나 준비 완료(전송 전)면 바로 cancelled 로 바꾸고 정리한다.

        호출: POST /api/batch-downloads/{id}/cancel
        상태별 동작:
          queued                         바로 cancelled. 생성 스레드가 나중에 꺼내면 _check 가 InterruptedError 를 낸다.
          preparing·rendering·zipping    신호만 켠다. 생성 스레드가 다음 _check 에서 멈추고 cancelled 로 바꾼다.
          ready(전송 전)                 바로 cancelled, 폴더 삭제.
          ready(전송 중)                 바로 cancelled. 스트림이 다음 조각 전에 멈추고 release 가 폴더를 지운다.
          이미 끝난 상태                 신호만 켜지고 상태는 그대로다.
        출력: 바뀐 뒤의 status().
        """
        with self.lock:
            task = self._task(task_id)
            task['_cancel'].set()
            if task['state'] in ('queued', 'ready'):
                task['state'] = 'cancelled'
                if not task['_leases']:
                    self._cleanup_task(task)
            return self.status(task_id)

    # -----------------------------------------------------------------------
    # ZIP 생성 (batch-zip-worker 스레드)
    # -----------------------------------------------------------------------

    def _check(self, task, additional=0):
        """계속해도 되는지 확인한다. 취소·종료면 InterruptedError, 용량·공간 부족이면 DomainError.

        additional: 곧 디스크에 둘 예상 바이트(ZIP 크기 추정값 등)

        호출: 생성 스레드의 모든 단계(_run·_snapshot·_render·_build·_render_all·_write_archive·_write_analysis_entry)
        검사 순서와 결과:
          1. 서버 종료 중이거나 이 작업이 취소됨 → InterruptedError(_run 이 cancelled 로 적는다)
          2. additional 이 batch_max_bytes 초과 → DomainError(_run 이 failed 와 이 문구를 적는다)
          3. 디스크 여유 < batch_reserve_bytes + additional → DomainError
        주의: additional=0 으로 부르면 취소 확인과 '여유 공간이 reserve 이상인지'만 본다.
              여유 공간은 batch_downloads 폴더가 있는 디스크 기준이다.
        """
        if self.stopping.is_set() or task['_cancel'].is_set():
            raise InterruptedError()
        if additional > self.settings.batch_max_bytes:
            raise DomainError('일괄 다운로드 용량 제한을 초과했습니다. 영상을 더 작은 작업으로 나눠주세요.')
        # 쓰고 난 뒤에도 reserve 만큼은 남아야 한다(다른 처리의 체크포인트·DB 쓰기가 막히지 않게).
        if shutil.disk_usage(self.root).free < self.settings.batch_reserve_bytes + additional:
            raise DomainError('ZIP/MP4 생성에 필요한 디스크 여유 공간이 부족합니다.')

    def _snapshot(self, task):
        """한 읽기 트랜잭션 안에서 계획을 재확인하고 영상마다 내용을 <작업 ID>.caption 파일로 고정한다.

        왜: ZIP 을 만드는 동안 사용자가 자막을 저장해도, 확인한 시점의 저장본만 담기 위해서다.
        출력: 자막 형식이면 export_text 바이트, MP4면 SRT 바이트, 목차면 {result, compat} JSON.

        호출: _build 의 첫 단계(state='preparing')
        부작용: 작업 폴더와 .batch-export 표시 파일을 만들고, 영상마다 <작업 ID>.caption 을 쓴다.
                (확장자는 형식과 무관하게 .caption 이다. ZIP 에 넣을 때 계획의 filename 으로 이름이 바뀐다.)
        실패: start 와 이 시점 사이에 저장본·상태가 바뀌었으면 409 문구로 failed.
              폴더가 이미 있으면 FileExistsError(작업 ID 는 새 UUID 라 정상 흐름에서는 생기지 않는다).
        주의: 읽기 트랜잭션을 연 채로 파일을 쓴다. 쓰기 잠금은 잡지 않으므로 자막 저장을 막지는 않는다.
        """
        folder = task['_folder']
        # exist_ok=False: 남의 폴더에 섞어 쓰지 않는다. 표시 파일은 _remove_orphans 가 소유를 확인하는 근거다.
        folder.mkdir(exist_ok=False)
        (folder / OWNED_MARKER).touch()
        with self.store.connection() as db:
            db.execute('BEGIN')
            # 1) 큐에서 기다리는 동안 바뀐 것이 없는지 같은 트랜잭션에서 다시 확인한다.
            plan = self._plan(db, task['batch_id'], task['format'], task['encoding'])
            if plan['plan_key'] != task['plan_key']:
                raise DomainError('대상 확인 후 저장본이 변경되었습니다. 다시 요청해주세요.', 409)
            # 2) 영상마다 내용을 만들어 파일로 고정한다. total 은 지금까지 고정한 바이트 합계다.
            total = 0
            for file in task['files']:
                self._update(task, current_name=file['name'])
                self._check(task)
                if task['format'] == 'analysis':
                    content = self._analysis_snapshot(db, file)
                else:
                    from .segment_edits import current_segments
                    rows = current_segments(db, file['id'])
                    # MP4 는 FFmpeg 에 줄 자막이 필요하므로 SRT 로 고정한다(인코딩은 계획대로 utf-8 이다).
                    caption_format = 'srt' if task['format'] == 'mp4' else task['format']
                    content = export_text(rows, caption_format, task['encoding'])
                total += len(content)
                # 쓰기 전에 합계가 용량 제한·디스크 여유 안인지 본다.
                self._check(task, total)
                (folder / (file['id'] + '.caption')).write_bytes(content)
        self._update(task, current_name='')

    def _analysis_snapshot(self, db, file):
        """목차 결과와 KM101 호환 데이터를 JSON 바이트로. 계획 뒤 목차가 바뀌었으면 409.

        호출: _snapshot(목차 형식일 때 영상마다)
        입력: db - _snapshot 의 읽기 트랜잭션, file - 계획의 files 항목(id·analysis_id 포함)
        출력: {"result": 목차 결과, "compat": KM101 호환 데이터} 를 UTF-8 JSON 으로 만든 바이트.
              _write_analysis_entry 가 이 파일을 다시 읽어 영상별 내보내기 파일들을 만든다.
        왜 따로 고정하나: 내보내기 파일을 ZIP 에 쓰는 것은 트랜잭션 밖이다. 그사이 목차를 다시 만들어도
                          확인한 결과가 담기도록 필요한 데이터를 여기서 모두 읽어 둔다.
        """
        from .analysis_status import current
        from .analysis_compat import saved_km101
        identity = self.worker.analyses.model.identity
        # required=True: 결과가 없으면 current 가 직접 오류를 낸다(계획 재확인을 통과했으므로 보통 있다).
        result = current(db, file['id'], required=True, identity=identity)['result']
        if result['analysis_id'] != file['analysis_id']:
            raise DomainError('요약 저장본이 변경되었습니다. 다운로드 대상을 다시 확인해주세요.', 409)
        compat = saved_km101(db, result)
        return json.dumps(dict(result=result, compat=compat), ensure_ascii=False).encode('utf-8')

    def _render(self, task, file):
        """영상 하나의 MP4 경로를 돌려준다. 같은 revision 의 렌더가 있으면 재사용, 없으면 새로 요청한다.

        흐름: renders 행 확인(BEGIN IMMEDIATE) → 새 행이면 Worker 에 렌더 제출 → 완료까지 대기(0.25초 간격)
        주의: 자막은 _snapshot 에서 고정한 .caption 을 쓴다. 더 새로운 saved_text 를 읽지 않는다.

        호출: _render_all(영상마다 차례로)
        입력: file - 계획의 files 항목(id=작업 ID, revision=계획 시점 저장본 번호)
        출력: 완성된 MP4 의 Path(outputs/<렌더 ID>/subtitled.mp4, renders.path 에 기록된 값). ZIP 에는 이 파일을 그대로 넣는다.
        부작용: renders 행 추가(새 렌더일 때), Worker 큐에 렌더 작업 제출, task 의 reused·render_completed 증가.
        실패: 렌더 실패·파일 없음은 DomainError, 취소·종료는 InterruptedError, Worker 가 멈췄으면 503.
        왜 재사용하나: 같은 영상·같은 revision 의 MP4 는 내용이 같다. 검토 화면에서 이미 만든 MP4 나
                       지금 렌더 중인 것을 다시 만들지 않는다. 실제 렌더는 Worker 스레드 하나가 순서대로 한다.
        """
        # 1) 재사용할 렌더를 찾거나 새 행을 넣는다. BEGIN IMMEDIATE 로 쓰기 잠금을 먼저 잡아,
        #    같은 영상의 단일 MP4 요청과 동시에 들어와도 행이 두 개 생기지 않게 한다.
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            # REUSABLE_RENDER_STATES = queued·rendering·completed. 최신 것부터 본다.
            old = db.execute(f'''SELECT * FROM renders WHERE job_id=? AND revision=?
                AND state IN {REUSABLE_RENDER_STATES} ORDER BY created DESC''',
                (file['id'], file['revision'])).fetchall()
            existing = next((dict(render) for render in old if _reusable(render)), None)
            # owned: 이 작업이 만든 렌더인지. 취소·제출 실패 때 자기 행만 실패로 적기 위해 구분한다.
            if existing:
                render_id, owned = existing['id'], False
            else:
                render_id, owned = uuid.uuid4().hex, True
                # renders 열 순서대로 넣는다: id, job_id, revision, state='queued', NULL 두 칸(path·error), created(UNIX 초)
                db.execute("INSERT INTO renders VALUES (?,?,?,'queued',NULL,NULL,?)",
                           (render_id, file['id'], file['revision'], time.time()))
        # 2) 새 렌더면 고정해 둔 SRT 바이트와 이 작업의 취소 신호·용량 제한을 Worker 에 넘긴다.
        if owned:
            try:
                content = (task['_folder'] / (file['id'] + '.caption')).read_bytes()
                self.worker.submit_render(render_id, content, task['_cancel'],
                                          self.settings.batch_max_bytes, self.settings.batch_reserve_bytes)
            except Exception:
                # W6: 제출 못 한 queued 행이 남으면 초기화와 이후 렌더가 모두 막힌다
                self.store.update_render(render_id, 'failed', error='MP4 생성 요청을 시작하지 못했습니다. 다시 요청해주세요.')
                raise
        else:
            self._update(task, reused=task['reused'] + 1)
        # 3) 렌더가 끝날 때까지 renders 행을 RENDER_POLL_SECONDS 간격으로 확인한다.
        try:
            while True:
                # 취소·종료·디스크 여유를 매번 본다(렌더가 길어도 취소가 0.25초 안에 반영된다).
                self._check(task)
                # Worker 가 fault 등으로 새 작업을 받지 못하면 렌더가 끝나지 않으므로 503 으로 멈춘다.
                self.worker.ensure_available()
                render = self.store.render(render_id)
                if render['state'] == 'failed':
                    raise DomainError(render['error'] or 'MP4 생성에 실패했습니다.')
                if render['state'] == 'completed':
                    # 완료로 적혀 있어도 파일이 없거나 0바이트면 ZIP 에 넣지 않는다.
                    path = Path(render['path']) if render['path'] else None
                    if not path or not path.is_file() or not path.stat().st_size:
                        raise DomainError('완료된 MP4 파일을 찾을 수 없습니다.')
                    self._update(task, render_completed=task['render_completed'] + 1)
                    return path
                # 기다리는 동안 취소가 들어오면 wait 가 True 를 돌려준다.
                if task['_cancel'].wait(RENDER_POLL_SECONDS):
                    raise InterruptedError()
        except InterruptedError:
            # 취소한 작업이 만든 렌더가 아직 Worker 큐에서 '대기'면 실패로 적는다.
            # 막는 결함: 그대로 두면 다음 일괄·단일 MP4 가 그 행을 재사용했다가, 차례가 왔을 때 이 작업의
            #            취소 신호 때문에 '취소됨'으로 실패한다.
            # 이미 렌더 중이면 Worker 가 취소 신호를 보고 FFmpeg 를 멈춘 뒤 스스로 실패로 적는다.
            # 재사용한 남의 렌더(owned=False)는 건드리지 않는다. 그 렌더를 요청한 쪽이 계속 쓴다.
            if owned:
                with self.store.connection() as db:
                    db.execute("UPDATE renders SET state='failed',error=? WHERE id=? AND state='queued'",
                               ('일괄 MP4 생성이 취소되었습니다.', render_id))
            raise

    def _build(self, task):
        """작업 하나의 ZIP 을 만든다: 고정 → (렌더) → 크기 확인 → partial.zip → download.zip → ready.

        호출: _run(생성 스레드). 예외는 모두 _run 이 받아 failed·cancelled 로 적고 폴더를 지운다.
        출력: 없음. 성공하면 task 가 state='ready', bytes=ZIP 크기, expires=지금+batch_ttl_seconds 가 된다.
        ZIP 내용: 자막 형식은 영상마다 파일 하나(계획의 filename), MP4 는 영상마다 MP4 하나,
                  목차는 영상마다 폴더 하나와 맨 위 manifest.json. 어느 형식도 영상들을 하나로 합치지 않는다.
        """
        # ── 1. 자막 고정 ──
        self._update(task, state='preparing')
        self._snapshot(task)

        # ── 2. ZIP 에 넣을 원본 파일 ──
        # MP4 는 렌더 결과 파일(작업 폴더 밖 outputs/<렌더 ID>/), 나머지는 방금 고정한 .caption 파일이다.
        if task['format'] == 'mp4':
            paths = self._render_all(task)
        else:
            paths = [task['_folder'] / (file['id'] + '.caption') for file in task['files']]
        # 쓰기 전에 예상 ZIP 크기로 용량 제한과 디스크 여유를 한 번 더 본다.
        sizes = sum(path.stat().st_size for path in paths)
        self._check(task, _estimated_archive_bytes(sizes, len(paths)))

        # ── 3. partial.zip 쓰기 ──
        # 쓰는 동안은 partial.zip 이라 acquire 가 찾는 download.zip 이 없다. 덜 쓴 ZIP 이 전송될 수 없다.
        self._update(task, state='zipping')
        partial = task['_folder'] / 'partial.zip'
        self._write_archive(task, paths, partial)
        self._check(task)
        # 중앙 디렉터리까지 닫힌 실제 크기로 마지막 확인.
        if partial.stat().st_size > self.settings.batch_max_bytes:
            raise DomainError('ZIP 파일 용량 제한을 초과했습니다.')

        # ── 4. 완성: 이름 바꾸기, 고정 파일 삭제, ready + 만료 시각 ──
        # 같은 폴더 안 replace 라 한 번에 바뀐다. 아래에서 지우는 것은 .caption 뿐이고 렌더된 MP4 는 그대로 둔다.
        archive = task['_folder'] / 'download.zip'
        partial.replace(archive)
        for file in task['files']:
            (task['_folder'] / (file['id'] + '.caption')).unlink()
        self._update(task, state='ready', current_name='', bytes=archive.stat().st_size,
                     expires=time.time() + self.settings.batch_ttl_seconds)

    def _render_all(self, task):
        """MP4 를 순서대로 렌더한다. 이미 합계가 제한을 넘거나 공간이 모자라면 남은 영상을 렌더하지 않는다.

        호출: _build(MP4 형식일 때)
        출력: task['files'] 와 같은 순서의 MP4 Path 목록
        왜 하나 끝날 때마다 검사하나: 렌더는 영상 길이만큼 오래 걸린다. 지금까지 만든 MP4 합계로 추정한
            ZIP 크기가 이미 제한을 넘으면, 나머지를 렌더해 봐야 버릴 것이므로 바로 실패시킨다.
        주의: 항목 수는 전체 영상 수(len(task['files']))로 잡아 헤더 몫을 미리 다 센다.
        """
        self._update(task, state='rendering')
        paths = []
        rendered_bytes = 0
        for file in task['files']:
            self._update(task, current_name=file['name'])
            path = self._render(task, file)
            rendered_bytes += path.stat().st_size
            self._check(task, _estimated_archive_bytes(rendered_bytes, len(task['files'])))
            paths.append(path)
        return paths

    def _write_archive(self, task, paths, partial):
        """partial 경로에 ZIP 을 쓴다. MP4 는 이미 압축된 영상이라 STORED, 나머지는 DEFLATED.

        목차(analysis)는 영상마다 '<번호>_<이름>/' 폴더에 내보내기 파일들을 넣고 manifest.json 을 더한다.
        나머지 형식은 1MiB 씩 복사하며 ZIP 크기가 batch_max_bytes 를 넘는지 계속 본다.

        호출: _build(state='zipping')
        입력: paths - task['files'] 와 같은 순서의 원본 파일(.caption 또는 MP4), partial - 쓸 ZIP 경로
        부작용: task 의 current_name·bytes·completed 를 갱신한다(화면 진행률).
        주의: 모드 'x' 는 파일이 이미 있으면 실패한다(같은 폴더에 두 번 쓰지 않는다).
              allowZip64·force_zip64 는 4GiB 를 넘는 MP4 나 ZIP 을 쓸 수 있게 한다.
              예외가 나면 with 가 ZIP 을 닫고, 덜 쓴 partial.zip 은 _run 의 폴더 정리가 지운다.
        """
        compression = zipfile.ZIP_STORED if task['format'] == 'mp4' else zipfile.ZIP_DEFLATED
        with zipfile.ZipFile(partial, 'x', compression=compression, allowZip64=True) as archive:
            # 목차 ZIP 맨 위에 넣을 목록. videos 는 영상별 항목, excluded 는 계획에서 빠진 영상과 사유다.
            manifest = {'schema_version': 1, 'videos': [], 'excluded': task['excluded']}
            # index 는 1부터 센 영상 순번이다(목차 ZIP 의 폴더 접두어 '001_' 에 쓴다).
            for index, (file, path) in enumerate(zip(task['files'], paths), 1):
                self._update(task, current_name=file['name'])
                if task['format'] == 'analysis':
                    manifest['videos'].append(self._write_analysis_entry(task, archive, index, path))
                else:
                    # 파일 전체를 메모리에 올리지 않고 1MiB 씩 옮긴다. 조각마다 취소·디스크 여유를 보고,
                    # 디스크에 실제로 쓰인 ZIP 크기(partial 의 현재 크기)로 상한을 확인한다.
                    with path.open('rb') as source, archive.open(file['filename'], 'w', force_zip64=True) as target:
                        while chunk := source.read(MIB):
                            self._check(task)
                            target.write(chunk)
                            size = partial.stat().st_size
                            if size > self.settings.batch_max_bytes:
                                raise DomainError('ZIP 파일 용량 제한을 초과했습니다.')
                            self._update(task, bytes=size)
                self._update(task, completed=task['completed'] + 1)
            # manifest.json 은 모든 영상을 쓴 뒤 마지막 항목으로 넣는다(영상별 내용을 합친 파일이 아니라 목록이다).
            if task['format'] == 'analysis':
                archive.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2).encode('utf-8'))

    def _write_analysis_entry(self, task, archive, index, path):
        """고정해 둔 목차 JSON(path)으로 내보내기 파일들을 만들어 ZIP 에 쓰고 manifest 항목을 돌려준다.

        호출: _write_archive(목차 형식일 때 영상마다)
        입력: archive - 열려 있는 ZipFile, index - 1부터의 영상 순번, path - _analysis_snapshot 이 쓴 .caption
        출력: analysis_exports.file_manifest 가 만든 이 영상의 manifest 항목
        ZIP 안 위치: '<세 자리 순번>_<영상 이름 줄기>/<내보내기 파일>'. 순번을 붙여 이름이 같은 영상도 폴더가 겹치지 않는다.
        주의: 이 영상의 내보내기 파일들은 메모리(contents)에 만든 뒤 쓴다. 쓰기 전에 그 합계로 _check 를 한 번 한다.
        """
        from .analysis_exports import export_files, safe_stem, file_manifest
        saved = json.loads(path.read_text(encoding='utf-8'))
        result = saved['result']
        # 예: 3번째 영상 '강의.mp4' → '003_강의'
        prefix = f'{index:03}_' + safe_stem(result['media']['filename'])
        contents = {prefix + '/' + name: data for name, data in export_files(result, saved['compat']).items()}
        self._check(task, sum(len(data) for data in contents.values()))
        for name, data in contents.items():
            self._check(task)
            archive.writestr(name, data)
        return file_manifest(result, contents)

    def _run(self):
        """생성 스레드 본체. 큐에서 작업 ID 를 꺼내 _build 하고, 실패·취소 상태와 정리를 맡는다.

        큐가 IDLE_CLEANUP_SECONDS 동안 비면 TTL 정리를 한다. None 을 받으면 끝난다(close).
        실패 문구: DomainError 면 그 문구, 그 밖의 예외는 일반 안내 문구(내부 정보를 화면에 내지 않음).

        호출: __init__ 이 띄운 daemon 스레드 'batch-zip-worker' 의 target
        끝난 뒤 상태:
          성공      ready(폴더 유지, 전송 또는 TTL 을 기다린다)
          취소·종료 cancelled(폴더 삭제)
          실패      failed, error=문구, failed_video=그때 다루던 영상 이름(폴더 삭제)
        주의: 작업 하나가 실패해도 스레드는 죽지 않고 다음 작업을 꺼낸다(모든 예외를 여기서 받는다).
        """
        while not self.stopping.is_set():
            try:
                task_id = self.queue.get(timeout=IDLE_CLEANUP_SECONDS)
            except queue.Empty:
                # 아무 요청이 없어도 만료된 ZIP 이 디스크에 남지 않게 주기적으로 정리한다.
                self.cleanup()
                continue
            if task_id is None:
                return
            with self.lock:
                task = self.tasks.get(task_id)
            if task is None:   # 대기 중 취소된 뒤 초기화(forget_batch)가 기록을 지웠다
                self.queue.task_done()
                continue
            try:
                # 큐에서 기다리는 동안 취소됐으면 폴더를 만들기 전에 여기서 멈춘다.
                self._check(task)
                self._build(task)
            except InterruptedError:
                with self.lock:
                    task.update(state='cancelled', current_name='')
            except Exception as exc:
                # 로그에는 describe(exc) 로 예외 종류와 호출 위치만 남긴다(경로·자막이 섞일 수 있는 예외 문구는 넣지 않는다).
                logging.error('Batch download failed (%s)', describe(exc))
                if isinstance(exc, DomainError):
                    message = str(exc)
                else:
                    message = '일괄 다운로드에 실패했습니다. 디스크 공간·권한·파일 상태를 확인해주세요.'
                with self.lock:
                    task.update(state='failed', error=message, failed_video=task['current_name'])
            finally:
                # ready 가 아니면 내려줄 것이 없으므로 폴더(고정 파일·partial.zip)를 지운다.
                # 임대가 잡혀 있으면(ready 뒤 전송 중) 손대지 않는다. release 가 정리한다.
                with self.lock:
                    if task['state'] != 'ready' and not task['_leases']:
                        self._cleanup_task(task)
                self.queue.task_done()

    # -----------------------------------------------------------------------
    # 전송 임대와 정리
    # -----------------------------------------------------------------------

    def acquire(self, task_id):
        """준비된 ZIP 의 전송 임대를 잡고 (task, download.zip 경로)를 돌려준다. 동시에 한 번만 허용.

        호출: GET /api/batch-downloads/{id}/file(control 잠금 안, 별도 스레드)
        출력: (task dict, Path). 호출자는 전송이 끝나거나 실패하면 반드시 release(task, complete) 를 부른다.
        실패: 없는 작업 404, ready 가 아님 409(만료·취소·이미 받음 포함), 파일 없음 404, 이미 전송 중 409.
        왜 임대인가: 전송 중에는 TTL 정리(cleanup)·종료 정리(close)·초기화(reset_jobs)가 폴더를 지우지 않게
                     '_leases' 로 표시한다. Windows 는 열려 있는 파일을 지우지 못해 정리가 실패로 남는다.
        """
        with self.lock:
            # 임대를 잡기 직전에 만료를 반영한다(TTL 이 막 지난 ZIP 은 여기서 expired 가 되어 아래 409 로 간다).
            self.cleanup()
            task = self._task(task_id)
            if task['state'] != 'ready':
                raise DomainError('다운로드 가능한 ZIP이 없습니다. 상태를 확인하고 다시 요청해주세요.', 409)
            path = task['_folder'] / 'download.zip'
            if not path.is_file():
                raise DomainError('ZIP 파일을 찾을 수 없습니다. 다시 요청해주세요.', 404)
            if task['_leases']:
                raise DomainError('이 ZIP을 이미 다운로드 중입니다.', 409)
            task['_leases'] = 1
            return task, path

    def release(self, task, complete):
        """전송이 끝나면(complete) downloaded, 중단·취소면 cancelled 로 두고 폴더를 지운다. ZIP 은 한 번만 내려준다.

        호출: batch_download_routes 의 stream_zip(finally)·finish(BackgroundTask)·크기 확인 실패 처리
        입력: task - acquire 가 돌려준 dict, complete - 파일 끝까지 보냈는지
        주의: 같은 임대에 두 번 불려도 된다. 두 번째는 '_leases' 가 0 이라 아무 일도 하지 않는다.
              끝까지 보냈어도 그사이 취소 신호가 켜졌으면 cancelled 로 적는다.
              중간에 끊긴 전송도 폴더를 지우므로 이어받기는 없다. 다시 받으려면 새 작업을 시작한다.
        """
        with self.lock:
            # 임대가 없으면 이미 반납한 것이다(상태를 다시 바꾸지 않는다).
            if not task['_leases']:
                return
            task['_leases'] = 0
            task['state'] = 'downloaded' if complete and not task['_cancel'].is_set() else 'cancelled'
            self._cleanup_task(task)

    def cleanup(self):
        """TTL 이 지난 준비 완료 ZIP(전송 중 아님)을 expired 로 바꾸고 폴더를 지운다.

        호출: start·status·acquire(요청마다), _run(큐가 IDLE_CLEANUP_SECONDS 동안 비었을 때)
        기준: state='ready' 이고 expires(ready 가 된 시각 + batch_ttl_seconds, UNIX 초)가 지났다.
        주의: ready 가 아닌 작업은 expires 가 None 이어도 state 비교에서 먼저 걸러진다.
              작업 기록 자체는 지우지 않는다(상태 조회에 expired 로 답한다).
        """
        with self.lock:
            for task in self.tasks.values():
                if task['state'] == 'ready' and task['expires'] < time.time() and not task['_leases']:
                    task['state'] = 'expired'
                    self._cleanup_task(task)

    def close(self):
        """서버 종료(lifespan): 모든 작업에 취소 신호 → 스레드 종료 대기 → 임대 없는 폴더 정리.

        순서의 이유:
          1. stopping 을 먼저 켜 새 start 를 503 으로 막고, 생성 스레드의 다음 _check 가 멈추게 한다.
          2. 작업마다 _cancel 을 켜 렌더 대기(_cancel.wait)와 전송 스트림을 바로 깨운다.
          3. None 을 넣어 큐에서 기다리던 스레드를 깨우고 join 으로 끝나기를 기다린다.
          4. ready 로 남아 있던 ZIP 을 포함해 임대 없는 폴더를 모두 지운다(다음 실행에서는 작업 표가 비어 쓸 수 없다).
        주의: 전송 중(임대)인 폴더는 남긴다. 다음 시작 때 _remove_orphans 가 지운다.
        """
        self.stopping.set()
        with self.lock:
            for task in self.tasks.values():
                task['_cancel'].set()
        self.queue.put(None)
        self.thread.join()
        with self.lock:
            for task in self.tasks.values():
                if not task['_leases']:
                    self._cleanup_task(task)

    def _cleanup_task(self, task):
        """작업 폴더를 지운다. 실패해도 예외를 올리지 않고 cleanup_error 를 표시한다(화면 상태에 보임).

        호출: cancel·_run·release·cleanup·close. 모두 self.lock 을 잡은 채 부른다.
        왜 예외를 삼키나: 정리는 상태 전이의 뒷일이다. 삭제가 실패했다고 취소·만료·다운로드 완료 자체를
                          실패로 돌리지 않는다. 남은 폴더는 다음 서버 시작 때 _remove_orphans 가 다시 지운다.
        주의: 폴더가 아직 없어도(대기 중 취소) 오류가 아니다. 성공하면 이전의 cleanup_error 표시를 지운다.
        """
        try:
            self._delete_folder(task['_folder'])
            task.pop('cleanup_error', None)
        except Exception as exc:
            task['cleanup_error'] = True
            logging.error('Batch cleanup failed (%s)', describe(exc))

    def _remove_orphans(self):
        """서버 시작 때 지난 실행이 남긴 작업 폴더를 지운다.

        UUID 이름이고 .batch-export 표시 파일이 있는 폴더만 지운다. 렌더 결과(outputs/<렌더 ID>)는 건드리지 않는다.

        호출: __init__(생성 스레드를 띄우기 전)
        왜: 작업 표가 메모리에만 있어, 서버가 꺼지면 남은 폴더를 가리키는 기록이 없다. 내려받을 방법이 없는
            ZIP 이 디스크만 차지하므로 시작할 때 모두 지운다.
        왜 두 가지를 다 보나: 이름만 맞는 폴더(사용자가 직접 둔 것 등)를 지우지 않으려고 표시 파일까지 확인한다.
        """
        for folder in self.root.iterdir():
            if UUID_HEX_NAME.fullmatch(folder.name) and (folder / OWNED_MARKER).is_file():
                try:
                    self._delete_folder(folder)
                except Exception as exc:
                    # 탐색기·백신이 ZIP 을 잡고 있어도 서버는 떠야 한다. 남은 폴더는 다음 시작 때 다시 지운다.
                    logging.error('Batch cleanup failed (%s)', describe(exc))

    def _delete_folder(self, folder):
        """batch_downloads 바로 아래의 UUID 폴더일 때만 재귀 삭제한다. 링크로 밖을 가리키면 ValueError.

        호출: _cleanup_task, _remove_orphans
        입력: folder - 지울 폴더 Path(없어도 된다. 그때는 아무 일도 하지 않는다)
        왜: 재귀 삭제(shutil.rmtree)는 되돌릴 수 없다. 경로가 잘못 만들어졌거나 폴더가 링크로 바뀌었어도
            batch_downloads 밖의 파일을 지우는 일이 없게, 지우기 직전에 실제 위치를 다시 확인한다.
        """
        # resolve 로 링크를 따라간 실제 경로를 얻는다. 실제 부모가 root 가 아니면 밖을 가리키는 것이다.
        folder = folder.resolve()
        if folder.parent != self.root.resolve() or not UUID_HEX_NAME.fullmatch(folder.name):
            raise ValueError('invalid owned export folder')
        if folder.exists():
            shutil.rmtree(folder)


# ---------------------------------------------------------------------------
# 내부 보조 함수
# ---------------------------------------------------------------------------

def _busy(task):
    """아직 생성 중이거나 전송 임대가 잡혀 있으면 True.

    호출: busy_batch_ids, batch_tasks
    뜻: True 인 묶음은 휴지통 이동·영구 삭제·초기화를 할 수 없다.
        ready 는 TERMINAL 이라 전송 중이 아니면 busy 가 아니다(받지 않은 ZIP 은 초기화가 폴더째 지운다).
    """
    return task['state'] not in TERMINAL or bool(task.get('_leases'))


def _excluded(job, reason):
    """계획의 제외 목록 항목.

    출력: {'id', 'name', 'relative_path', 'reason'}. 확인 창이 영상 이름과 사유를 한 줄씩 보여 주고,
          목차 ZIP 의 manifest.json 'excluded' 에도 그대로 들어간다.
    """
    return {'id': job['id'], 'name': job['name'], 'relative_path': job['relative_path'], 'reason': reason}


def _reusable(render):
    """진행 중인 렌더이거나, 완료됐고 MP4 파일이 실제로 남아 있으면 재사용한다.

    호출: _render(REUSABLE_RENDER_STATES 로 고른 renders 행마다)
    입력: render - renders 행(state 는 queued·rendering·completed 중 하나)
    왜 파일까지 보나: 완료 행이 남아 있어도 MP4 가 지워졌거나 0바이트일 수 있다. 그런 행을 재사용하면
                      '완료된 MP4 파일을 찾을 수 없습니다' 로 실패하므로 건너뛰고 새로 렌더한다.
    주의: 파일 상태를 읽다 OSError 가 나면 재사용하지 않는 쪽으로 본다.
    """
    if render['state'] != 'completed':
        return True
    try:
        return bool(render['path'] and Path(render['path']).is_file() and Path(render['path']).stat().st_size)
    except OSError:
        return False
