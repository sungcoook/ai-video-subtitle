"""
store.py - 작업 묶음·영상·자막·저장본·렌더를 SQLite(workspace.sqlite3)에 읽고 쓴다.

전체 흐름에서의 위치:
  main.lifespan 이 Store 하나를 만들어 app.state.store 로 모든 라우트·Worker·목차·요약 서비스에 준다.
    업로드(upload_routes)  → register()            영상 등록(waiting)
    생성 시작              → start()               queued, 모델 이력 파일 기록. 다른 묶음이 처리 중이면
                                                  그 뒤에 줄을 선다(queued_at 순서, waiting_turn 표시)
    Worker                → claim_job() → complete()/fail_job()/acknowledge_stop() → finish_batch()
    검토 화면(video_routes) → result()·save()·preview()·create_render()
  스키마·마이그레이션은 store_schema.py 에 있다.
  목차·요약·문제 서비스, history, reset_jobs, checkpoints, stage_times 는 Store 메서드 대신
  connection() 으로 연결을 받아 자기 테이블을 직접 읽고 쓴다(같은 DB 파일, 같은 잠금 규칙).

단위:
  시각(created·started·finished·queued_at)은 time.time() 의 UNIX 초(REAL)다.
  자막 start·end, 영상 duration·processed 는 초(REAL)다. progress 는 0~1 이다.
  revision 은 영상별 사용자 저장 횟수다(0 = 인식 직후, 저장할 때마다 +1).

원칙:
  1. 인식 원본은 고치지 않는다. complete() 가 recognition_originals·segments.original_text 를
     한 번 쓰고, 이후 저장은 saved_text 와 revisions 에만 쌓인다(트리거가 수정·삭제를 막는다).
  2. 상태를 읽고 바꾸는 메서드는 BEGIN IMMEDIATE 로 쓰기 잠금을 먼저 잡는다. 검사와 쓰기 사이에
     Worker 스레드·다른 요청이 상태를 바꾸는 경합을 막는다(예: 일시중지와 완료 저장이 겹칠 때).
  3. 화면에는 public_job() 으로 서버 내부 경로(path)·해시(digest)를 뺀 값만 보낸다.
  4. 휴지통에 있는 묶음은 history.ensure_*_visible 로 읽기·쓰기를 막는다.

주의 (테스트가 의존하는 이름):
  - segment_subtitles 는 이 모듈 전역 이름으로 complete() 호출 시점에 조회된다
    (tests 가 'backend.app.store.segment_subtitles' 를 patch 한다).
  - time.time 도 같은 이유로 `import time` 후 time.time() 으로 부른다('backend.app.store.time.time').
  - prepare_generated_segments, is_link 도 이 모듈 전역 이름으로 patch 된다(test_whitebox_core_store).
  - safe_relative 는 upload_routes 와 테스트가, natural_key·normalize_changes 는 테스트가 여기서 import 한다.
  - waiting_batch_ids 는 history 가 여기서 import 한다.

주요 공개 함수:
  Store              DB 출입구(아래 클래스 docstring 의 전이표 참고)
  natural_key        이름 속 숫자를 수로 비교하는 정렬 키
  safe_relative      폴더 업로드 상대 경로 검사
  waiting_batch_ids  앞 묶음을 기다리는 running 묶음 ID 집합

의존:
  쓰는 모듈: store_schema(migrate·table_names), states(상태 묶음), errors, history(휴지통 검사),
            segment_edits, segmentation, subtitle_results, subtitle_exports, stage_times, file_safety,
            media_probe, subtitle_import(자막 파일 작업 판정·렌더 거절 문구), upload_storage, config(MODEL_REPOS).
            함수 안에서 늦게 import 하는 모듈:
            download_names, subtitle_reflow, adaptive_segmentation, output_stage, analysis_requests,
            summary_service, question_service.
  쓰이는 곳: main(생성·복구), worker, upload_routes, video_routes, batch_routes, batch_download,
            history, reset_jobs, checkpoints, clip_retry, 목차·요약·문제 서비스
"""
# 표준 라이브러리: JSON 직렬화(원본·스냅숏·이력 파일), 로그, 자연 정렬용 정규식, SQLite 연결, UNIX 초 시각,
# uuid4 hex(묶음·자막 줄·렌더 ID), connection() 의 with 문, 파일 경로 처리(PurePosixPath 는 상대 경로 정규화).
import json
import logging
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

# 내부 모듈
from . import stage_times                                  # 단계별 소요 시간 기록 지우기(retry·restart 의 reset)
from .config import MODEL_REPOS                            # 화면 모델 ID → faster-whisper 저장소 이름
from .errors import DomainError, JobStopped                # 화면용 오류(상태 코드 포함), 일시중지 신호
# 경로 이름 검사용 정규식, 임시 파일+fsync 바꿔치기 쓰기, 심볼릭 링크·정션 판정
from .file_safety import SAFE_IDENTIFIER, UUID_HEX_NAME, atomic_write_bytes, is_link
from .history import ensure_batch_visible, ensure_job_visible   # 없는 묶음 404·휴지통 묶음 410
from .media_probe import AUDIO_RENDER_MESSAGE, is_audio_only    # 음성 파일 판정과 렌더 거절 문구
from .subtitle_import import SUBTITLE_RENDER_MESSAGE, is_subtitle_source   # 자막 파일 작업 판정과 렌더 거절 문구
# 지금 저장본 읽기, 텍스트 변경 검사, 구조 편집(나누기·합치기·시간 조정) 초안 검사
from .segment_edits import current_segments, normalize_changes, normalize_structure
from .segmentation import segment_subtitles, validate_mode     # 자막 분할 함수와 분할 방식·간격 검사
# 상태 묶음(어느 상태를 '진행 중'·'일시중지'로 볼지)의 단일 출처
from .states import (ACTIVE_BATCH_STATES, BUSY_RENDER_STATES, DERIVED_PENDING_STATES, DERIVED_TABLES, PAUSED_BATCH_STATES,
                     PAUSED_JOB_STATES, RESETTING_BATCH_STATES, REUSABLE_RENDER_STATES,
                     STOP_IGNORED_BATCH_STATES, UNFINISHED_JOB_STATES)
from .store_schema import migrate, table_names             # 스키마 생성·옛 DB 올리기, 지금 있는 표 이름
from .subtitle_exports import export_text                  # 렌더용 SRT 문자열 만들기
# 인식 결과 → 저장할 자막 줄(분할 적용), 자막 시각·문구의 저장 조건 검사
from .subtitle_results import prepare_generated_segments, validate_generated_segments
from .upload_storage import validate_upload_name           # relocate_media 가 DB 의 파일 이름을 다시 검사

__all__ = ['Store', 'natural_key', 'safe_relative', 'waiting_batch_ids']

# 저장소 이름 → 화면 모델 ID (DB 의 jobs.model 에는 저장소 이름이 기록된다)
# 예: 'mobiuslabsgmbh/faster-whisper-large-v3-turbo' → 'turbo'. config.MODEL_REPOS 를 뒤집은 것이다.
# start() 에 model_identity 가 없으면 화면 모델 ID 가 그대로 저장되므로 _with_model_metadata 는 둘 다 읽는다.
MODEL_ALIASES = {repo: name for name, repo in MODEL_REPOS.items()}

# ---------------------------------------------------------------------------
# 상수 (상태 묶음은 states.py, 전이표는 Store docstring 참고)
# ---------------------------------------------------------------------------

# 자막 품질 측정·분할 기록을 남기는 분할 방식.
# jobs.segmentation_mode 값이다. 'time'(시간 간격 분할)은 판단 기록 없이 저장한다.
ADAPTIVE_MODES = ('auto', 'adaptive')
# 상대 경로 최대 길이(글자 수, 비정상 요청 방어선). 경험적 값.
MAX_RELATIVE_PATH_LENGTH = 500
# 지원하는 분할 기록(outputs/segmentation_metadata/*.json) 형식 버전.
# 기록의 'version' 이 여기 없으면 _result 가 분할 보고를 'unavailable' 로 낸다.
SEGMENTATION_AUDIT_VERSIONS = (2,)
# 영상을 다시 대기열로 돌릴 때 쓰는 UPDATE jobs 의 SET 절(값이 모두 상수라 f-string 으로 넣어도 안전하다).
# 진행률·오류·시작/종료 시각을 지워 화면이 '대기'로 보이게 한다. 체크포인트는 여기서 지우지 않는다.
REQUEUED = "state='queued',processed=0,progress=0,error=NULL,started=NULL,finished=NULL"  # retry·restart 의 SET 절

# batch() 응답의 restart_notice 로 나가는 재시작 안내 문구.
RESTART_NOTICE = '확정된 디코딩 창은 재사용하며 마지막 미확정 창부터 재개합니다. 유효한 체크포인트가 없으면 처음부터 시작할지 확인합니다.'


# ---------------------------------------------------------------------------
# 공개 보조 함수
# ---------------------------------------------------------------------------

def natural_key(value):
    """'영상2' 가 '영상10' 보다 앞에 오도록 숫자 부분을 수로 비교하는 정렬 키.

    호출: Store._sort(영상 position 매기기), 테스트
    입력: value - 파일 이름 또는 상대 경로(str)
    출력: ((0, 소문자화한 글자 조각) | (1, 정수)) 의 tuple. 예: '영상10.mp4' → ((0,'영상'),(1,10),(0,'.mp4'))
          글자 조각은 0, 숫자 조각은 1 로 표시해 서로 다른 타입끼리 비교하지 않게 한다.
    """
    # re.split(r'(\d+)') 는 숫자 덩어리를 경계로 나누고 그 덩어리도 결과에 남긴다.
    # 막는 결함: isdigit 는 '①'·'²' 도 참이지만 int() 가 못 바꿔 등록 전체가 500 으로 끝났다.
    #            정규식 \d 와 같은 범위인 isdecimal 을 쓴다(검증: test_whitebox_core_store 의 test_natural_key).
    return tuple((1, int(part)) if part.isdecimal() else (0, part.casefold())
                 for part in re.split(r'(\d+)', value))


def safe_relative(value):
    """폴더 업로드의 상대 경로를 검사해 'a/b.mp4' 모양으로 돌려준다.

    호출: upload_routes 의 업로드 처리(파일마다, 저장하기 전). 실패하면 그 파일만 거절 목록에 들어간다.
    입력: value - 브라우저가 보낸 상대 경로(없으면 파일 이름). 역슬래시는 '/' 로 바꿔 본다.
    출력: '/' 로 이은 상대 경로 문자열 → jobs.relative_path 에 저장된다.
    거절: 빈 값, 500자 초과, 빈·'.'·'..' 경로 조각, 제어 문자, ':'(드라이브·스트림), 절대 경로
          → DomainError(400) '안전하지 않은 파일 상대 경로입니다.'
    왜:  상대 경로는 화면 표시와 일괄 ZIP 안의 경로로 쓰인다. 저장 위치를 벗어나는 경로를 막는다.
    주의: 실제 저장 폴더는 이 값이 아니라 묶음 ID·영상 ID 로 만든다(relocate_media 의 경로 구조 참고).
    """
    # 빈 조각 검사가 'a//b'(연속 구분자)와 끝의 '/' 도 함께 거른다. 앞의 '/' 는 첫 조각이 비어 걸린다.
    value = value.replace('\\', '/')
    parts = value.split('/')
    if (not value or len(value) > MAX_RELATIVE_PATH_LENGTH
            or any(part in ('', '.', '..') for part in parts)
            or any(ord(char) < 32 for char in value) or ':' in value or value.startswith('/')):
        raise DomainError('안전하지 않은 파일 상대 경로입니다.')
    return str(PurePosixPath(value))


# ---------------------------------------------------------------------------
# 저장소
# ---------------------------------------------------------------------------

class Store:
    """자막 작업 DB 의 유일한 출입구.

    상태 전이표

      jobs.state (영상)
        waiting ─start→ queued ─claim_job→ processing ─complete→ completed
                                              │        └fail_job→ failed ─retry→ queued
                                              └request_stop→ stop_requested ─acknowledge_stop→ stopped
                          queued ─request_stop→ stopped ─restart→ queued
        앱 재시작(recover): stop_requested→stopped, 체크포인트 있는 processing→stopped,
                           일시중지 묶음·처리 중 영상이 없는 running 묶음의 queued→stopped,
                           나머지 processing·queued→failed

      batches.state (묶음)
        draft ─start→ running ─finish_batch→ completed / partial(일부 실패) / failed(전부 실패)
                         │                    / interrupted(대기 영상이 남은 채 끝남)
                         └request_stop→ stop_requested ─(처리 중 영상이 멈추면)→ stopped ─restart→ running
        failed·partial 등 ─retry(영상 하나)→ running
        running 이 여럿이면 Worker 가 queued_at 순서로 하나씩 처리하고, 나머지는 차례를 기다린다(waiting_turn).
        앱 재시작(recover): 멈춘 영상이 있는 running·stop_requested → stopped,
                           처리 중 영상 없이 대기 영상이 남은 running → stopped, 나머지 running → interrupted
        작업 초기화(reset_jobs): → resetting → 끝나면 batches 행을 지운다. 실패하면 reset_failed(재시도 필요).
          이 두 상태는 request_stop·finish_batch·change_output_stage 가 덮어쓰지 않는다(_set_batch_state).
          resetting·reset_failed 로 바꾸는 쓰기는 이 파일이 아니라 reset_jobs 가 한다.

      renders.state (자막 입힌 MP4)
        queued(create_render) ─Worker→ rendering ─→ completed / failed
        앱 재시작(recover): queued·rendering → failed. 완료인데 파일이 사라졌으면 create_render 가 failed 로 바꾼다.

      목차·요약·문제 실행 상태(analysis_requests·analysis_runs·summary_runs·question_runs)는 각 서비스가 바꾼다.
        이 파일은 끝나지 않은 상태(states.DERIVED_PENDING_STATES)가 남았는지만 읽어 묶음 상태 계산에 쓴다(_derived_pending).

    revision 규칙:
      jobs.revision 은 0 에서 시작하고 save() 만 1 씩 올린다. revisions 테이블에는 1 부터 쌓인다.
      save·preview·create_render 는 화면이 보낸 revision 이 jobs.revision 과 다르면 409 로 거절한다
      (다른 창에서 먼저 저장한 경우). renders.revision 은 그 MP4 가 어느 저장본으로 만들어졌는지다.

    트랜잭션: connection() 은 요청마다 새 연결을 연다. `with db:` 가 끝나면 커밋, 예외면 롤백한다.
      - 'BEGIN IMMEDIATE': 상태를 읽고 그 값에 따라 쓰는 메서드. 쓰기 잠금을 먼저 잡아 읽은 값이 쓰기 전에 바뀌지 않는다.
      - 'BEGIN': 여러 SELECT 를 한 시점의 스냅숏으로 읽는 메서드(batch·result·preview).
      - 표시 없음: UPDATE 한 문장뿐이라 그 자체로 원자적인 메서드(update_job·acknowledge_stop·fail_job·update_render).
    스레드: Store 는 연결을 보관하지 않으므로 HTTP 요청 스레드와 Worker 스레드가 한 인스턴스를 함께 쓴다.
      스레드 사이 순서는 SQLite 쓰기 잠금(최대 30초 대기)이 정한다. 그 밖의 묶음 단위 직렬화(control 잠금)는
      라우트 쪽(upload_routes)에 있다.
    속성:
      path - workspace.sqlite3 의 경로(pathlib.Path). 모델 이력·분할 기록 폴더 위치도 여기서 계산한다.
      analysis_registration, summary_registration, question_registration - 목차·요약·문제 서비스가 넣는 훅.
        인자 없이 부르면 그 서비스의 설정 지문(요청 행에 기록할 값)을 돌려주는 함수다. 자동 실행이 꺼져 있거나
        서비스가 없으면 None 으로 남는다. complete() 가 자막을 저장하는 같은 트랜잭션에서, change_output_stage()
        가 범위를 늘리는 트랜잭션에서 이 값으로 목차·요약·문제 요청(pending)을 남긴다.
    """

    def __init__(self, path):
        """DB 파일의 폴더를 만들고 스키마를 올린다(store_schema.migrate).

        호출: main.lifespan(서버 시작 때 한 번), 테스트(임시 폴더마다)
        입력: path - workspace.sqlite3 의 pathlib.Path. 폴더가 없으면 만든다.
        주의: 훅 세 개는 None 으로 시작한다. 서비스가 만들어질 때 채운다(Store 를 먼저 만들어야 하기 때문).
        """
        self.analysis_registration = None
        self.summary_registration = None
        self.question_registration = None
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            migrate(db)

    @property
    def model_metadata_dir(self):
        """outputs/model_metadata: 묶음·영상별 모델 이력(revision 등) JSON 폴더.

        DB 파일(…/data/workspace.sqlite3)에서 두 단계 위 폴더의 outputs 아래다. 파일 이름은 <묶음 또는 영상 ID>.json.
        쓰기: _write_model_metadata(start), 읽기: _with_model_metadata.
        """
        return self.path.parent.parent / 'outputs/model_metadata'

    @property
    def segmentation_metadata_dir(self):
        """outputs/segmentation_metadata: 영상별 자막 분할 판단 기록 JSON 폴더.

        파일 이름은 <영상 ID>.json. 쓰기: _write_segmentation_audit(complete), 읽기: _result.
        """
        return self.path.parent.parent / 'outputs/segmentation_metadata'

    @contextmanager
    def connection(self):
        """새 SQLite 연결. 다른 연결이 쓰기 잠금을 잡고 있으면 최대 30초 기다린다.

        호출: 이 클래스의 모든 메서드, 그리고 자기 테이블을 직접 다루는 모듈(목차·요약·문제 서비스,
              history, reset_jobs, checkpoints, stage_times, worker, 라우트)
        출력: sqlite3.Connection(행은 sqlite3.Row 라 row['열'] 로 읽는다). with 블록을 벗어나면 닫힌다.
        트랜잭션: 블록이 정상으로 끝나면 커밋, 예외로 끝나면 롤백한다(안쪽 `with db:`).
                  블록 안에서 return 해도 커밋된다.
        주의:
          - 연결을 스레드 사이에 넘기지 않는다. 부를 때마다 새로 열고 닫는다.
          - 외래 키 검사는 SQLite 에서 연결마다 켜야 한다(기본 꺼짐). 그래서 여기서 매번 켠다.
          - 30초 안에 잠금을 못 얻으면 sqlite3.OperationalError 가 그대로 올라간다.
        """
        # timeout 은 초 단위다. 쓰기 잠금이 풀리기를 기다리는 최대 시간이다(경험적 값).
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            with db:
                yield db
        finally:
            db.close()

    def recover(self):
        """앱이 비정상 종료된 뒤 남은 처리 중 상태를 정리한다(서버 시작 때 한 번).

        체크포인트가 있거나 일시중지 중이던 것은 stopped(재시작 가능)로, 나머지 진행 중이던
        영상은 failed(재시도 필요)로, 진행 중이던 렌더는 failed 로 바꾼다. 순서가 중요하다.

        호출: main.lifespan (relocate_media·ResetJobs.recover 다음, Worker 를 만들기 전)
        출력: 없음. jobs·batches·renders·job_stage_times 를 한 트랜잭션에서 고친다(중간에 실패하면 전부 롤백).
        왜 순서가 중요한가: 뒤 단계가 앞 단계가 만든 stopped 영상을 조건으로 쓴다. 그리고 8)·9) 는 앞에서
            건지지 못한 '나머지'를 실패·중단으로 바꾸므로 반드시 뒤에 와야 한다.
        주의: 묶음 ID 를 가리지 않고 DB 전체를 고친다. 서버가 하나만 실행 중이라는 전제(instance_lock)에 기댄다.
              목차·요약·문제 실행의 복구는 여기가 아니라 각 서비스의 recover 가 한다.
        """
        with self.connection() as db:
            # 1) 일시중지 요청 중이던 영상: 멈추라는 뜻이 이미 있었으므로 stopped 로 확정한다.
            db.execute("UPDATE jobs SET state='stopped', error=NULL, finished=? WHERE state='stop_requested'",
                       (time.time(),))
            # 2) 인식 중이었고 체크포인트가 남은 영상: 이어서 할 수 있으므로 failed 가 아니라 stopped 다.
            db.execute("""UPDATE jobs SET state='stopped',error=NULL,finished=? WHERE state='processing'
                       AND id IN (SELECT job_id FROM inference_checkpoints)""", (time.time(),))
            # 3) 1)·2) 로 멈춘 영상이 있는 묶음의 대기 영상도 함께 멈춘다(재시작 한 번으로 모두 이어 가게).
            db.execute("""UPDATE jobs SET state='stopped',error=NULL,finished=? WHERE state='queued'
                       AND batch_id IN (SELECT batch_id FROM jobs WHERE state='stopped')""", (time.time(),))
            # 4) 멈춘 영상이 있는 running 묶음은 stopped 로 바꾼다.
            db.execute("""UPDATE batches SET state='stopped' WHERE state='running'
                       AND id IN (SELECT batch_id FROM jobs WHERE state='stopped')""")
            # 5) 4) 를 거치고도 running 인 묶음 가운데 처리 중 영상이 없는 묶음의 대기 영상.
            # 처리 중 영상이 없는 running 묶음(앞 묶음 차례를 기다리던 묶음 등)의 대기 영상은 시작 전이므로
            # 실패가 아니라 일시중지로 남겨 재시작만 누르면 되게 한다.
            db.execute("""UPDATE jobs SET state='stopped',error=NULL,finished=? WHERE state='queued'
                       AND batch_id IN (SELECT id FROM batches WHERE state='running')
                       AND batch_id NOT IN (SELECT batch_id FROM jobs WHERE state='processing')""", (time.time(),))
            # 6) 5) 로 새로 멈춘 영상이 생긴 묶음을 stopped 로 바꾼다(4) 와 같은 문장을 한 번 더 실행한다).
            db.execute("""UPDATE batches SET state='stopped' WHERE state='running'
                       AND id IN (SELECT batch_id FROM jobs WHERE state='stopped')""")
            # 7) 일시중지 요청 중이던 묶음: 기다리던 영상은 1) 에서 멈췄으므로 묶음도 stopped 로 확정한다.
            db.execute("UPDATE batches SET state='stopped' WHERE state='stop_requested'")
            # 8) 남은 queued·processing 영상: 체크포인트 없이 인식 중이던 영상과 그 묶음의 대기 영상이다.
            #    이어서 할 근거가 없으므로 failed 로 바꾸고 화면에 재시도 안내를 남긴다.
            db.execute(f"UPDATE jobs SET state='failed', error=?, finished=? WHERE state IN {UNFINISHED_JOB_STATES}",
                       ('앱 재시작으로 작업이 중단되었습니다. 재시도해주세요.', time.time()))
            # 9) 여기까지 running 으로 남은 묶음(멈춘 영상이 하나도 없는 묶음)은 interrupted 로 남긴다.
            #    8) 로 실패한 영상은 영상별 재시도(retry)가 묶음을 다시 running 으로 돌린다.
            db.execute("UPDATE batches SET state='interrupted' WHERE state='running'")
            # 10) 렌더는 이어서 할 수 없다. queued·rendering 을 failed 로 바꾸고 다시 요청하게 한다.
            db.execute(f"UPDATE renders SET state='failed',error=? WHERE state IN {BUSY_RENDER_STATES}",
                       ('앱 재시작으로 렌더링이 중단되었습니다. 다시 요청해주세요.',))
            # 11) 단계 소요 시간의 열린 구간(started)을 버린다. 쌓인 초(seconds)는 그대로 둔다.
            # 꺼져 있던 시간은 소요 시간에 넣지 않는다.
            db.execute('UPDATE job_stage_times SET started=NULL WHERE started IS NOT NULL')

    def relocate_media(self, uploads, outputs):
        """작업 폴더(workspace)를 옮긴 뒤 옛 위치를 가리키는 영상·렌더 경로를 새 위치로 고친다(서버 시작 때 한 번).

        호출: main.lifespan (Store 생성 직후)
        입력: uploads·outputs - 지금 설정의 업로드·출력 폴더(settings.uploads·outputs)
        출력: 고친 행 수
        왜: jobs.path·renders.path 는 절대 경로라 DB 를 다른 폴더로 옮기면 옛 위치를 가리킨다. 그러면
            재시작('재시작할 원본 영상 파일이 없습니다')·작업 초기화(소유 경로 아님)·재생·렌더가 모두 막힌다.
        주의: 기록된 파일이 없고, 옛 경로의 끝부분(앱이 만든 폴더 구조)이 DB 의 ID·이름과 같으며, 새 위치에
              링크가 아닌 일반 파일이 있을 때만 바꾼다. 다른 곳의 파일을 추측해 연결하지 않는다.
        """
        uploads, outputs = Path(uploads).absolute(), Path(outputs).absolute()
        changed = 0
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            # ── 1. 영상 원본: <uploads>/<묶음 ID>/<영상 ID>/<파일 이름> ──
            for job in db.execute('SELECT id,batch_id,name,path FROM jobs').fetchall():
                old = Path(job['path'])
                # 기록된 자리에 파일이 그대로 있으면 옮긴 것이 아니다. ID 가 폴더 이름으로 안전하지 않으면 건드리지 않는다.
                if old.is_file() or not SAFE_IDENTIFIER.fullmatch(job['id']):
                    continue
                grouped = (job['batch_id'], job['id'], job['name'])
                # 옛 경로의 마지막 세 조각이 앱이 만든 구조와 다르면 앱이 만든 경로가 아니므로 추측하지 않는다.
                if old.parts[-3:] != grouped or not SAFE_IDENTIFIER.fullmatch(job['batch_id']):
                    continue
                # DB 의 파일 이름이 업로드 이름 규칙을 어기면(손상·조작된 행) 경로를 만들지 않는다.
                try:
                    validate_upload_name(job['name'])
                except DomainError:
                    continue
                target = uploads.joinpath(*grouped)
                if _moved_file(target):
                    db.execute('UPDATE jobs SET path=? WHERE id=?', (str(target), job['id']))
                    changed += 1
            # ── 2. 렌더 결과: <outputs>/<렌더 ID>/subtitled.mp4 (같은 규칙, 조각은 마지막 두 개) ──
            for render in db.execute('SELECT id,path FROM renders WHERE path IS NOT NULL').fetchall():
                old = Path(render['path'])
                if (old.is_file() or not SAFE_IDENTIFIER.fullmatch(render['id'])
                        or old.parts[-2:] != (render['id'], 'subtitled.mp4')):
                    continue
                target = outputs / render['id'] / 'subtitled.mp4'
                if _moved_file(target):
                    db.execute('UPDATE renders SET path=? WHERE id=?', (str(target), render['id']))
                    changed += 1
        # 로그에는 개수만 남긴다(경로는 남기지 않는다).
        if changed:
            logging.info('Relocated %s media paths to the current workspace', changed)
        return changed

    # -----------------------------------------------------------------------
    # 등록과 조회
    # -----------------------------------------------------------------------

    def register(self, entries, batch_id=None, max_files=200, *, new_batch_id=None):
        """업로드한 영상들을 jobs(waiting)로 등록하고 묶음 ID 를 돌려준다.

        호출: upload_routes 의 업로드 처리(파일을 모두 디스크에 저장한 뒤, control 잠금 안에서 한 번)
        입력: entries - [{'id', 'name', 'relative_path', 'path', 'digest', 'duration'(초)}]
                id 는 영상 ID(uuid4 hex), path 는 저장된 파일의 경로, digest 는 원본의 SHA256 hex 다.
              batch_id - 기존 draft 묶음에 추가할 때, new_batch_id - 새 묶음에 쓸 32자 16진 ID
              (업로드 파일을 이미 그 ID 폴더에 저장했기 때문에 호출자가 정한다)
              max_files - 묶음 하나에 넣을 수 있는 영상 수 한도(호출자가 settings.max_files 를 넘긴다)
        출력: 묶음 ID(str). 새 묶음이면 batches 에 draft 행이 하나 생긴다(model 은 start 때 정한다).
        실패: 휴지통 묶음 410, 없는 묶음 404(ensure_batch_visible), draft 가 아닌 묶음 409, 한도 초과 400.
              batch_id 와 new_batch_id 를 함께 주거나 new_batch_id 형식이 틀리면 ValueError(호출자 버그).
              실패하면 트랜잭션이 롤백되어 영상이 하나도 등록되지 않는다(파일 정리는 호출자가 한다).
        주의: 등록 후 이름의 자연 정렬 순서로 position 을 다시 매긴다(처리 순서 = 화면 순서).
              폴더 업로드는 영상 여러 개를 한 묶음에 넣는 수단일 뿐이고, 결과는 영상마다 따로 만들어진다.
        """
        if new_batch_id is not None and (batch_id or not UUID_HEX_NAME.fullmatch(new_batch_id)):
            raise ValueError('invalid new batch identifier')
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            # 파일을 저장하는 동안(잠금 밖) 묶음이 시작·삭제됐을 수 있으므로 쓰기 잠금 안에서 다시 확인한다.
            if batch_id:
                ensure_batch_visible(db, batch_id)
                batch = db.execute('SELECT * FROM batches WHERE id=?', (batch_id,)).fetchone()
                if batch['state'] != 'draft':
                    raise DomainError('이미 시작한 작업에는 파일을 추가할 수 없습니다.', 409)
            else:
                batch_id = new_batch_id or uuid.uuid4().hex
                db.execute('INSERT INTO batches (id,created,model,state) VALUES (?,?,NULL,?)',
                           (batch_id, time.time(), 'draft'))
            # 이미 있는 영상 수 + 이번 영상 수로 한도를 본다. count 는 아래에서 임시 position 으로도 쓴다.
            count = db.execute('SELECT count(*) FROM jobs WHERE batch_id=?', (batch_id,)).fetchone()[0]
            if count + len(entries) > max_files:
                raise DomainError(f'작업당 최대 {max_files}개까지 등록할 수 있습니다.')
            # 나머지 열(model·processed·progress·revision 등)은 스키마 기본값으로 둔다.
            for item in entries:
                db.execute('''INSERT INTO jobs
                (id,batch_id,name,relative_path,path,digest,position,state,duration)
                VALUES (?,?,?,?,?,?,?,'waiting',?)''',
                           (item['id'], batch_id, item['name'], item['relative_path'], str(item['path']),
                            item['digest'], count, item['duration']))
                count += 1
            self._sort(db, batch_id)
        return batch_id

    def _sort(self, db, batch_id):
        """묶음 안 영상의 position 을 (이름, 상대 경로, ID) 자연 정렬 순서로 다시 매긴다.

        호출: register(영상을 더한 뒤), start(시작 직전) - 둘 다 BEGIN IMMEDIATE 트랜잭션 안에서 부른다.
        입력: db - 호출자의 트랜잭션 연결. 여기서 커밋하지 않는다.
        출력: 없음. jobs.position 을 0 부터 다시 쓴다.
        왜: batch() 와 Worker 가 position 순서로 영상을 읽는다. 이름이 같으면 상대 경로, 그것도 같으면 ID 로
            순서를 정해 실행할 때마다 같은 순서가 나오게 한다.
        """
        rows = db.execute('SELECT id,name,relative_path FROM jobs WHERE batch_id=?', (batch_id,)).fetchall()
        rows = sorted(rows, key=lambda row: (natural_key(row['name']), natural_key(row['relative_path']),
                                             row['id']))
        for position, row in enumerate(rows):
            db.execute('UPDATE jobs SET position=? WHERE id=?', (position, row['id']))

    def batches(self):
        """휴지통에 없는 묶음 목록(만든 시각 최신순).

        호출: GET /api/batches(batch_routes, 화면의 작업 목록), Worker._run_batches(running 묶음을 찾아 처리)
        출력: [batches 행 사전 + 'waiting_turn'(앞 묶음을 기다리는 중이면 True) + 모델 표시 값]
              영상 목록은 들어 있지 않다(batch() 가 준다). history_deleted_at 열은 뺀다.
        주의: 모델 이력 파일이 깨진 묶음도 목록에는 남긴다(model_revision 없이). 그 묶음을 열 때 batch() 가 409 로 알린다.
        막는 결함: 이력 파일 하나가 깨지면 목록 전체가 409 였고, Worker 의 유휴 재개도 멈췄다
                   (검증: test_whitebox_core_store 의 test_damaged_batch_metadata_does_not_hide_other_batches).
        """
        with self.connection() as db:
            waiting = waiting_batch_ids(db)
            rows = db.execute('SELECT * FROM batches WHERE history_deleted_at IS NULL ORDER BY created DESC')
            items = []
            for row in rows:
                item = _without_history(row)
                item['waiting_turn'] = item['id'] in waiting
                # 이력 파일이 깨졌으면 _with_model_metadata 가 예외 전에 채운 값(model·model_repo, revision 은 None)만 남는다.
                try:
                    self._with_model_metadata(item)
                except DomainError:
                    pass
                items.append(item)
            return items

    def batch(self, batch_id):
        """묶음 상세: 영상 목록과 상태별 개수, 평균 진행률, 재시작 안내 문구.

        출력은 Worker.progress_snapshot 을 거쳐 GET /api/batches/{id} 와 SSE 로 화면에 간다.

        호출: batch_routes(상세·SSE), upload_routes(업로드·시작·중지·재시작·재시도 응답), Worker.batch(처리할 영상 목록)
        출력: batches 행 사전에 다음을 더한 것
              jobs - public_job 을 거친 영상 목록(position 순, path·digest 없음)
              completed·failed·stopped·stop_requested - 그 상태인 영상 수
              progress - 영상 progress(0~1)의 단순 평균(영상 길이로 가중하지 않는다). 영상이 없으면 0
              waiting_turn - 앞 묶음이 끝나기를 기다리는 중인지
              restart_policy·resume_from_checkpoint·restart_notice·stop_notice - 화면 안내용 고정 값
        실패: 없는 묶음 404, 휴지통 묶음 410, 묶음이나 영상의 모델 이력 파일이 깨졌으면 409.
        주의: 'BEGIN' 으로 묶음과 영상을 같은 시점의 스냅숏으로 읽는다(쓰기 잠금은 잡지 않는다).
              영상마다 모델 이력 파일을 읽으므로 영상 수만큼 파일 접근이 생긴다.
        """
        with self.connection() as db:
            db.execute('BEGIN')
            ensure_batch_visible(db, batch_id)
            batch = db.execute('SELECT * FROM batches WHERE id=?', (batch_id,)).fetchone()
            result = self._with_model_metadata(_without_history(batch))
            rows = db.execute('SELECT * FROM jobs WHERE batch_id=? ORDER BY position', (batch_id,)).fetchall()
            jobs = [self.public_job(dict(row)) for row in rows]
            result['jobs'] = jobs
            # 화면의 상태별 개수 배지용. queued·processing·waiting 은 세지 않는다.
            for state in ('completed', 'failed', 'stopped', 'stop_requested'):
                result[state] = sum(job['state'] == state for job in jobs)
            # 아래 세 값은 DB 에 없는 고정 응답이다(재시작이 체크포인트에서 이어 한다는 안내).
            result['restart_policy'] = 'confirmed_decoder_windows'
            result['resume_from_checkpoint'] = True
            result['restart_notice'] = RESTART_NOTICE
            result['stop_notice'] = '일시중지되었습니다.' if result['state'] == 'stop_requested' else None
            result['progress'] = (sum(job['progress'] for job in jobs) / len(jobs)) if jobs else 0
            result['waiting_turn'] = batch_id in waiting_batch_ids(db)
            return result

    def _with_model_metadata(self, item):
        """묶음·영상 사전의 model 을 화면 모델 ID 로 바꾸고 model_repo·model_revision 을 붙인다.

        호출: batches·batch·public_job·job·retry (화면이나 Worker 로 나가는 모든 묶음·영상 사전)
        입력: item - batches 또는 jobs 행 사전(model 에 저장소 이름이 들어 있다). 'id' 가 있어야 한다.
        출력: 같은 사전(제자리 수정). model='cohere'|'turbo'|'unsupported'(예전 small·medium 작업도 unsupported)
              model_repo - 저장소 이름, model_revision - 이력 파일의 revision(파일이 없으면 None)
              model 이 비어 있으면(draft 묶음·waiting 영상) 이 세 값은 건드리지 않는다.
              segmentation_mode 도 읽을 때 지금 값('time'·'auto' 등)으로 맞춘다(DB 는 고치지 않는다).
        주의: DB 의 저장소 이름이 기준이다. 선택적인 revision 이력 파일이 새 PC 로 복사되지 않았어도
              그대로 동작한다. 이력 파일이 있는데 저장소가 다르거나 깨졌으면 409 로 막는다
              (다른 모델로 바꿔 끼우지 않는다).
              여기의 model_revision 은 모델 저장소의 revision 이다. 자막 저장 버전(jobs.revision)과 다른 값이다.
        """
        # ── 1. 분할 방식 읽기 보정 ──
        if item.get('interval_seconds') is not None:
            item['segmentation_mode'] = 'time'  # 옛 숫자 설정은 DB 를 고치지 않고 읽을 때 바꾼다.
        if item.get('segmentation_mode') == 'sentence':
            item['segmentation_mode'] = 'auto'  # shortcut: 2026-11-02 삭제한 문장 분할 모드의 옛 행. 옛 DB 가 사라지면 지운다.
        # ── 2. 저장된 모델 값 → (화면 모델 ID, 저장소 이름) ──
        stored = item.get('model')
        if not stored:
            return item
        # 화면 모델 ID 가 그대로 저장된 행과 저장소 이름이 저장된 행을 모두 읽는다.
        if stored in MODEL_REPOS:
            alias, repo = stored, MODEL_REPOS[stored]
        elif stored in MODEL_ALIASES:
            alias, repo = MODEL_ALIASES[stored], stored
        else:
            # 지원을 끝낸 과거 모델(qwen3-asr·komix·large-v3 등)의 기록. 목록·결과 보기는 그대로 되고,
            # 재시도·재시작은 Worker.load_model / Settings.model_path 가 막는다.
            alias, repo = 'unsupported', stored
        item.update(model=alias, model_repo=repo, model_revision=None)
        # ── 3. 이력 파일이 있으면 저장소가 같은지 확인하고 revision 을 붙인다 ──
        # JSON 이 아니거나(ValueError), 사전이 아니거나(TypeError), model_repo 가 없거나(KeyError),
        # 읽지 못하면(OSError) 모두 '손상'으로 본다. `from None` 으로 원인 예외를 DomainError 에 연결하지 않는다.
        metadata = self.model_metadata_dir / (item['id'] + '.json')
        if metadata.is_file():
            try:
                identity = json.loads(metadata.read_text(encoding='utf-8'))
                if identity['model_repo'] != repo:
                    raise ValueError('identity mismatch')
                item['model_revision'] = identity.get('model_revision')
            except (ValueError, TypeError, KeyError, OSError):
                raise DomainError('모델 이력 파일이 손상되었습니다. 다른 모델로 대체하지 않습니다.', 409) from None
        return item

    def public_job(self, job):
        """화면에 보낼 영상 사전. 서버 파일 경로(path)와 원본 해시(digest)는 빼고, 음성 파일 여부(audio_only)와
        자막 파일 작업 여부(subtitle_source)를 더한다.

        호출: batch()(영상 목록), _result()(검토 화면의 'job')
        입력: job - jobs 행 사전. 원본은 고치지 않고 새 사전을 만든다.
        출력: path·digest 가 없는 사전 + audio_only(확장자로 판정, media_probe.is_audio_only)
              + subtitle_source(확장자로 판정, subtitle_import.is_subtitle_source) + 모델 표시 값.
              두 값은 job 에 'name' 이 있을 때만 더한다.
        왜: 서버의 폴더 구조와 원본 해시는 화면에 필요 없고 밖으로 내보내지 않는다.
            audio_only 는 음성 파일에는 MP4 렌더가 없음을 화면에 알린다(create_render 도 같은 기준으로 409).
        실패: 모델 이력 파일이 깨졌으면 409(_with_model_metadata).
        """
        public = {key: value for key, value in job.items() if key not in ('path', 'digest')}
        if 'name' in job:
            public['audio_only'] = is_audio_only(job['name'])
            # 자막 파일로 만든 작업(영상·음성 없음). 화면이 플레이어·파형·음성 단계를 숨긴다.
            public['subtitle_source'] = is_subtitle_source(job['name'])
        return self._with_model_metadata(public)

    def job(self, job_id):
        """영상 행 전체(내부용, path 포함). 없으면 404.

        호출: Worker(처리할 영상·상태 재확인), upload_routes·video_routes, clip_retry, 목차·요약 서비스(존재 확인)
        출력: jobs 행 사전 + model(화면 모델 ID)·model_repo·model_revision. 응답으로 그대로 내보내지 않는다.
        주의: 휴지통 여부는 보지 않는다(ensure_job_visible 을 부르지 않는다). 필요한 호출자가 따로 확인한다.
              읽는 순간의 값이다. 상태에 따라 쓰려면 호출자가 쓰기 메서드(claim_job 등)의 조건부 UPDATE 에 맡긴다.
        """
        with self.connection() as db:
            return self._with_model_metadata(dict(_job_row(db, job_id)))

    def job_ids(self):
        """DB 에 있는 모든 영상 ID 집합(휴지통·자막 파일 작업 포함, 상태 무관).

        호출: main.lifespan - remove_orphan_uploads 에 '지우지 않을 영상'으로 넘긴다.
        왜 따로: waveform_jobs 는 파형이 없는 자막 파일 작업을 빼므로, 그 목록으로 만들면 등록된 자막 작업의
              업로드 파일이 재시작 때 고아로 지워졌다.
        """
        with self.connection() as db:
            return {row['id'] for row in db.execute('SELECT id FROM jobs')}

    def waveform_jobs(self):
        """파형을 미리 만들 영상 목록. 최근에 끝난 영상부터 준다(Waveforms.start_backfill).

        호출: main.lifespan - start_backfill 에 이 메서드를 넘긴다(고아 업로드 정리는 job_ids 를 쓴다).
        출력: [{'id', 'name', 'path', 'digest', 'duration'(초)}] - 모든 묶음의 영상(휴지통 포함, 상태 무관).
              단 자막 파일로 만든 작업(is_subtitle_source)은 빠진다.
        주의: SQLite 는 내림차순에서 NULL 을 맨 뒤에 둔다. 아직 끝나지 않은 영상(finished 가 NULL)이 마지막에 온다.
        """
        with self.connection() as db:
            rows = db.execute('SELECT id, name, path, digest, duration FROM jobs ORDER BY finished DESC').fetchall()
        # 자막 파일 작업은 오디오가 없어 파형을 만들지 않는다.
        return [dict(row) for row in rows if not is_subtitle_source(row['name'])]

    def segments(self, job_id):
        """지금 저장본의 자막 줄 목록(segment_edits.current_segments).

        호출: video_routes(검토 요청이 보낸 자막 ID 가 실제로 있는지 확인)
        출력: [{'id', 'start'(초), 'end'(초), 'original_text', 'saved_text', …}] 시간순.
              최신 저장본이 구조 편집본이면 revisions 의 스냅숏을, 아니면 segments 행을 준다.
              영상이 없거나 자막이 아직 없으면 빈 목록이다(404 를 내지 않는다).
        """
        with self.connection() as db:
            return current_segments(db, job_id)

    def download_name(self, job_id, extension):
        """내려받을 파일 이름(download_names.download_filename 규칙).

        호출: video_routes 의 자막 다운로드·MP4 파일 응답
        입력: extension - 'srt'·'mp4' 같은 확장자(점 없이, download_names.EXTENSIONS 중 하나)
        출력: 파일 이름 문자열. 이름 규칙에 묶음을 만든 시각이 필요해 batches.created 를 batch_created 로 붙여 넘긴다.
        실패: 없는 영상 404.
        주의: jobs 행을 _with_model_metadata 없이 그대로 넘긴다(model 은 DB 에 저장된 값이다).
        """
        from .download_names import download_filename
        with self.connection() as db:
            row = db.execute('SELECT j.*,b.created AS batch_created FROM jobs j '
                             'JOIN batches b ON b.id=j.batch_id WHERE j.id=?', (job_id,)).fetchone()
            if not row:
                raise DomainError('영상을 찾을 수 없습니다.', 404)
            return download_filename(dict(row), extension)

    def result(self, job_id):
        """검토 화면이 여는 영상 결과 전체(_result 참고).

        호출: GET /api/videos/{id}/subtitles, 자막 다운로드(video_routes), clip_retry
        실패: 없는 영상 404. 휴지통 여부와 영상 상태는 보지 않는다(자막이 없으면 빈 목록이 나간다).
        주의: 'BEGIN' 으로 여러 SELECT 를 한 시점의 스냅숏으로 읽는다. 저장(save)과 겹쳐도 자막 줄과 revision 이
              서로 다른 시점의 값으로 섞이지 않는다.
        """
        with self.connection() as db:
            db.execute('BEGIN')
            return self._result(db, job_id)

    def _result(self, db, job_id):
        """영상 결과를 한 트랜잭션 안에서 모은다.

        출력: {'job', 'segments'(지금 저장본), 'recognition_original'(분할 전 인식 원본),
               'original_segments'(인식 직후 자막 줄), 'structure_edited',
               auto·adaptive 분할이면 'segmentation_quality'·'segmentation_report' 추가}
              → GET /api/videos/{id}/subtitles, 저장 직후 PUT 응답

        호출: result()(읽기 트랜잭션), save()(저장한 같은 쓰기 트랜잭션 안 - 방금 쓴 값이 그대로 보인다)
        입력: db - 호출자의 트랜잭션 연결
        항목 설명:
          job                  public_job 을 거친 영상 사전(revision 포함 - 화면이 다음 저장 때 되돌려 보낸다)
          segments             지금 저장본(구조 편집본이면 revisions 스냅숏, 아니면 segments 행)
          recognition_original 분할 전 인식 결과 [{'start', 'end', 'text', …}] (초 단위)
          original_segments    인식 직후 분할된 자막 줄(segments 테이블 그대로, 구조 편집과 무관)
          structure_edited     지금 저장본에 source_ids 가 있으면 True(나누기·합치기·시간 조정을 저장한 영상)
          segmentation_quality 지금 저장본으로 다시 계산한 분할 품질 지표(needs_review 포함)
          segmentation_report  처음 생성 때의 분할 판단 기록. 쓸 수 없으면 {'status': 'unavailable', …}
        주의: 분할 판단 기록 파일이 없거나 원본과 맞지 않아도 실패하지 않는다. 보고만 'unavailable' 로 낸다.
        """
        row = _job_row(db, job_id)
        # ── 1. 원본·저장본 ──
        baseline = [dict(item) for item in db.execute(
            'SELECT * FROM segments WHERE job_id=? ORDER BY sequence', (job_id,))]
        segments = current_segments(db, job_id)
        original = db.execute('SELECT content FROM recognition_originals WHERE job_id=?', (job_id,)).fetchone()
        # recognition_originals 행이 없는 영상은 segments 의 original_text 로 원본 모양을 만들어 준다.
        if original:
            recognition = json.loads(original['content'])
        else:
            recognition = [{'start': item['start'], 'end': item['end'], 'text': item['original_text']}
                           for item in baseline]
        result = {'job': self.public_job(dict(row)), 'segments': segments,
                  'recognition_original': recognition, 'original_segments': baseline,
                  'structure_edited': any('source_ids' in segment for segment in segments)}
        # '시간 간격' 분할 영상은 품질 지표와 판단 기록이 없다. 여기서 끝낸다.
        if row['segmentation_mode'] not in ADAPTIVE_MODES:
            return result

        # ── 2. 자동 분할 품질(지금 저장본 기준) ──
        from .subtitle_reflow import quality, fragmented_indices
        # quality 가 받는 모양(start·end·text)으로 바꾼다. 문구는 사용자가 고친 saved_text 를 쓴다.
        current = [dict(start=segment['start'], end=segment['end'], text=segment['saved_text'])
                   for segment in segments]
        measures = quality(current)
        measures['fragmented_cues'] = len(fragmented_indices(current))
        # 과분할 구간, 너무 긴 줄(시간·글자 수), 읽기 속도가 빠른 줄 중 하나라도 있으면 '분할 검토 필요'다.
        measures['needs_review'] = bool(measures['fragmented_cues'] or measures['long_over_8s']
                                        or measures['long_over_48chars'] or measures['high_reading_speed'])
        result['segmentation_quality'] = measures

        # ── 3. 처음 생성 때 남긴 분할 판단 기록(원본과 맞을 때만 보여 준다) ──
        # 다음 중 하나면 기록을 믿지 않고 'unavailable' 로 낸다.
        #   - 파일이 없거나 읽지 못함(OSError), JSON 이 아님(ValueError), 사전이 아님(AttributeError·TypeError)
        #   - 형식 버전이 다름
        #   - 기록의 source_digest 가 지금 인식 원본의 해시와 다름(다른 인식 결과로 만든 기록)
        #   - 원구간을 유지한 영상(…-original)인데 기록은 분할을 적용했다고 함(applied) - 서로 모순
        # basis_revision=0, scope='initial_generation' 은 이 기록이 사용자 저장 이전(revision 0)의 것임을 알린다.
        audit = self.segmentation_metadata_dir / (job_id + '.json')
        try:
            from .adaptive_segmentation import source_digest
            details = json.loads(audit.read_text(encoding='utf-8'))
            original_kept = row['segmentation_timing'] in ('adaptive-original', 'auto-original')
            if (details.get('version') not in SEGMENTATION_AUDIT_VERSIONS
                    or details.get('source_digest') != source_digest(recognition)
                    or (original_kept and details.get('applied'))):
                raise ValueError('Segmentation audit mismatch')
            result['segmentation_report'] = {**details, 'basis_revision': 0, 'scope': 'initial_generation'}
        except (OSError, ValueError, TypeError, AttributeError):
            result['segmentation_report'] = {'status': 'unavailable', 'viewing_quality': 'unverified'}
        return result

    # -----------------------------------------------------------------------
    # 생성 시작·재시도·중지·재시작 (HTTP 요청 스레드)
    # -----------------------------------------------------------------------

    def start(self, batch_id, model, interval_seconds=None, model_identity=None, segmentation_mode=None,
              *, subtitles_only=False, skip_summary=False, make_questions=False):
        """draft 묶음을 running 으로, 영상들을 queued 로 바꾼다.

        다른 묶음이 처리 중이어도 거절하지 않는다(사용자 지시 2026-11-09). 단일 Worker 가 시작한 순서대로
        처리하므로 이 묶음은 앞 묶음이 끝날 때까지 기다린다(waiting_turn). 순서는 queued_at 에 남긴다.

        입력: model - 화면 모델 ID, interval_seconds - '시간 간격' 분할 간격(초) 또는 None,
              model_identity - Settings.model_identity() 결과(저장소·revision). 있으면 jobs.model 에
              저장소 이름을 쓰고, 묶음·영상마다 outputs/model_metadata/<ID>.json 에 이력을 남긴다.
              subtitles_only - 참이면 complete() 가 목차·요약 요청을 남기지 않는다.
              skip_summary - 참이면 complete() 가 목차 요청만 남기고 요약 요청은 남기지 않는다.
              make_questions - 참이면 complete() 가 요약 다음 문제 요청도 남긴다.
              segmentation_mode - 분할 방식(segmentation.validate_mode 가 검사). None 이면 간격이
              있을 때 'time', 없을 때 'auto' 다.
        호출: POST /api/batches/{id}/start(upload_routes, control 잠금 안). 호출자가 이어서 Worker.submit_batch 를 부른다.
        출력: 없음. batches·jobs 에 모델·분할 설정·생성 범위를 쓰고 상태를 바꾼다. 이력 파일을 쓴다.
        실패: draft 가 아니면 409, 영상이 없으면 400, 분할 방식과 간격이 어긋나면 400, 모델 식별자가
              선택한 모델과 다르면 400, 없는 묶음 404, 휴지통 410. 실패하면 DB 는 롤백된다.
        주의: 생성 범위 세 열은 묶음에만 쓴다(영상 행에는 없다). complete() 가 영상을 저장할 때 묶음에서 읽으므로,
              일시중지 중 change_output_stage 로 바꾼 범위가 아직 처리하지 않은 영상에 그대로 적용된다.
              모델·분할 설정은 묶음과 영상 양쪽에 쓴다.
        """
        # 분할 방식 검사는 DB 를 건드리기 전에 한다(잘못된 요청으로 쓰기 잠금을 잡지 않는다).
        try:
            segmentation_mode = validate_mode(interval_seconds, segmentation_mode)
        except ValueError:
            raise DomainError('자막 분할 모드와 시간 설정이 일치하지 않습니다.') from None
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            ensure_batch_visible(db, batch_id)
            batch = db.execute('SELECT * FROM batches WHERE id=?', (batch_id,)).fetchone()
            # 시작 요청이 두 번 와도 두 번째는 여기서 409 다(첫 요청이 이미 running 으로 바꿨다).
            if batch['state'] != 'draft':
                raise DomainError('이미 시작한 작업입니다.', 409)
            if not db.execute('SELECT 1 FROM jobs WHERE batch_id=?', (batch_id,)).fetchone():
                raise DomainError('등록된 영상이 없습니다.')
            self._sort(db, batch_id)
            # model_identity 가 있으면 저장소 이름을, 없으면 화면 모델 ID 를 그대로 DB 에 쓴다.
            stored_model = model
            if model_identity is not None:
                if model not in MODEL_REPOS or model_identity.get('model_repo') != MODEL_REPOS[model]:
                    raise DomainError('모델 식별자가 선택한 모델과 일치하지 않습니다.')
                stored_model = model_identity['model_repo']
                self._write_model_metadata(db, batch_id, model_identity)
            # 묶음의 모든 영상을 queued 로 바꾼다(draft 묶음의 영상은 register 가 넣은 waiting 뿐이다).
            # queued_at 은 Worker 가 묶음을 처리하는 순서이자 waiting_turn 계산의 기준이다.
            db.execute("UPDATE jobs SET model=?,interval_seconds=?,segmentation_mode=?,state='queued' "
                       'WHERE batch_id=?', (stored_model, interval_seconds, segmentation_mode, batch_id))
            db.execute("UPDATE batches SET model=?,interval_seconds=?,segmentation_mode=?,subtitles_only=?,"
                       "skip_summary=?,make_questions=?,state='running',queued_at=? WHERE id=?",
                       (stored_model, interval_seconds, segmentation_mode, int(subtitles_only), int(skip_summary),
                        int(make_questions), time.time(), batch_id))

    def _write_model_metadata(self, db, batch_id, model_identity):
        """묶음과 그 영상마다 모델 이력 JSON 을 쓴다(atomic_write_bytes: 임시 파일에 쓰고 fsync 뒤 바꿔치기).

        호출: start() (model_identity 가 있을 때만)
        입력: db - start() 의 트랜잭션 연결(영상 ID 를 읽는 데만 쓴다)
              model_identity - 'model_repo'(저장소 이름)가 들어 있는, JSON 으로 쓸 수 있는 사전
        출력: outputs/model_metadata/<묶음 ID>.json 과 <영상 ID>.json (내용은 모두 같다, UTF-8, 들여쓰기 2)
        주의: start() 의 트랜잭션 안에서 부른다. 쓰기에 실패하면 예외가 트랜잭션을 롤백한다.
              파일은 DB 트랜잭션에 속하지 않는다. 일부만 쓰고 실패하면 쓴 파일은 남고, 묶음은 draft 로 남는다.
              다시 시작하면 같은 이름으로 덮어쓴다.
        막는 결함: fsync 를 하지 않으면 정전 때 빈 파일이 남아 그 묶음이 '모델 이력 파일이 손상'으로 막혔다.
        """
        folder = self.model_metadata_dir
        folder.mkdir(parents=True, exist_ok=True)
        content = json.dumps(model_identity, ensure_ascii=False, indent=2).encode('utf-8')
        ids = [batch_id] + [row['id'] for row in db.execute('SELECT id FROM jobs WHERE batch_id=?', (batch_id,))]
        for identifier in ids:
            atomic_write_bytes(folder / (identifier + '.json'), lambda file: file.write(content))

    def retry(self, job_id, discard_checkpoint=False):
        """실패한 영상 하나를 queued 로 되돌리고 그 묶음을 running 으로 바꾼다.

        다른 묶음이 처리 중이어도 받는다(사용자 지시, 2026-11-09).
          - 끝난 묶음(partial·failed 등)이면 queued_at 을 지금으로 해 맨 뒤에 줄을 선다(waiting_turn).
          - 이미 running 인 묶음(처리 중·대기 중)이면 자리를 그대로 두고, Worker 가 그 묶음의 남은 영상 뒤에
            이 영상을 처리한다(Worker.batch 가 finish_batch(keep_queued=True) 로 한 번 더 돈다).
        호출: POST /api/videos/{id}/retry(upload_routes, control 잠금 안). 호출자가 이어서 Worker.submit_batch 를 부른다.
        입력: discard_checkpoint - 참이면 인식 체크포인트와 단계 소요 시간(job_stage_times)을 지우고 처음부터 한다
              (체크포인트를 열 수 없어 사용자가 '처음부터'를 확인한 경우). 거짓이면 체크포인트를 그대로 둔다.
        출력: 되돌리기 전에 읽은 jobs 행 사전(+ 모델 표시 값). state 는 아직 'failed' 로 들어 있다.
              호출자는 batch_id 만 쓴다.
        실패: 실패 상태가 아님·인식 원본이 이미 있음·묶음이 일시중지 처리 중·작업 초기화 중이면 409.
              없는 영상 404, 휴지통 410.
        주의: 묶음의 다른 영상은 건드리지 않는다. 이 영상 하나와 묶음 상태만 바꾼다.
        """
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            ensure_job_visible(db, job_id)
            job = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if job['state'] != 'failed':
                raise DomainError('실패한 작업만 재시도할 수 있습니다.', 409)
            batch_state = db.execute('SELECT state FROM batches WHERE id=?', (job['batch_id'],)).fetchone()['state']
            # 일시중지 정리 중에 되돌리면 finish_batch 가 그 영상을 남은 영상으로 보고 묶음 상태가 꼬인다.
            if batch_state == 'stop_requested':
                raise DomainError('일시중지를 정리하는 중입니다. 끝난 뒤 재시도해주세요.', 409)
            # 초기화가 실패(reset_failed)한 묶음을 running 으로 돌리면 옮기던 파일이 다시 생겨 초기화를 끝낼 수 없다.
            if _is_resetting(db, job['batch_id']):
                raise DomainError('작업 초기화 중에는 재시도할 수 없습니다.', 409)
            # 인식 원본은 트리거가 수정을 막는다. 원본이 남은 영상을 다시 인식해도 결과를 저장할 수 없으므로 미리 거절한다.
            if db.execute('SELECT 1 FROM recognition_originals WHERE job_id=?', (job_id,)).fetchone():
                raise DomainError('보존된 인식 원본이 있어 재시도를 차단했습니다.', 409)
            if discard_checkpoint:
                db.execute('DELETE FROM inference_checkpoints WHERE job_id=?', (job_id,))
                stage_times.reset(db, job_id)
            db.execute(f'UPDATE jobs SET {REQUEUED} WHERE id=?', (job_id,))
            # 이미 running 이면 queued_at 을 바꾸지 않는다(줄 선 자리를 지킨다). 끝난 묶음만 지금 시각으로 맨 뒤에 세운다.
            if batch_state != 'running':
                db.execute("UPDATE batches SET state='running',queued_at=? WHERE id=?", (time.time(), job['batch_id']))
            return self._with_model_metadata(dict(job))

    def update_job(self, job_id, **fields):
        """Worker 가 진행률 등을 갱신한다. 허용한 열만 바꿀 수 있다(SQL 열 이름 주입 방지).

        호출: Worker 와 checkpoints 의 인식 루프(segment 마다 processed·progress), 테스트(state 를 직접 놓을 때)
        입력: fields - 열 이름=값. processed 는 처리한 위치(초), progress 는 0~1(제품 코드는 인식 중 0.99 를 넘기지 않는다),
              started·finished 는 UNIX 초다.
        출력: 없음. jobs 행 하나를 고친다. 없는 ID 면 아무 행도 바뀌지 않고 오류도 없다.
        실패: 허용하지 않은 열(예: revision·path)이면 ValueError(호출자 버그). DB 는 건드리지 않는다.
        주의: 조건 없는 UPDATE 다. 지금 상태를 확인하지 않으므로 제품 코드는 상태 전이에 쓰지 않는다
              (전이는 claim_job·complete·fail_job·acknowledge_stop 의 조건부 UPDATE 로 한다).
              열 이름은 allowed 를 통과한 것만 SQL 문자열에 이어 붙이고, 값은 자리표시자(?)로 넘긴다.
        """
        allowed = {'state', 'processed', 'progress', 'error', 'started', 'finished'}
        if not fields.keys() <= allowed:
            raise ValueError('invalid job field')
        with self.connection() as db:
            db.execute('UPDATE jobs SET ' + ','.join(key + '=?' for key in fields) + ' WHERE id=?',
                       (*fields.values(), job_id))

    def request_stop(self, batch_id):
        """일시중지 요청. 대기 영상은 바로 stopped, 처리 중 영상은 stop_requested 로 바꾼다.

        출력: 상태를 바꿨으면 True, 이미 멈췄거나 끝난 묶음이면 False(같은 요청을 두 번 눌러도 안전)
        묶음 상태: 처리 중 영상이나 진행 중 목차·요약이 있으면 stop_requested(멈추기를 기다림),
                   멈춘 영상·대기 중 목차·요약만 있으면 stopped, 아무것도 없으면 완료 상태로 계산한다.
        주의: finish_batch 와 상태 계산이 다르다(이쪽은 진행 중인 목차·요약도 기다린다).

        호출: POST /api/batches/{id}/stop(upload_routes, control 잠금 안) - True 면 호출자가 목차·요약·문제 서비스의
              pause 를 부른다. Worker.stop(앱 종료) - running 묶음마다 불러 다음 실행에서 재시작할 수 있게 남긴다.
        실패: 없는 묶음 404. running 도 아니고 무시 대상(states.STOP_IGNORED_BATCH_STATES)도 아닌 상태
              (draft·resetting·reset_failed)면 409.
        이후: stop_requested 영상은 Worker 가 다음 확인 지점에서 인식을 멈추고 acknowledge_stop 으로 stopped 로
              확정한다. 묶음은 finish_batch 가 stopped 로 확정한다.
        주의: 휴지통 여부는 확인하지 않는다(ensure_batch_visible 을 부르지 않는다).
              영상의 체크포인트는 지우지 않는다. 재시작(restart)이 그 체크포인트에서 이어 한다.
        """
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            batch = db.execute('SELECT state FROM batches WHERE id=?', (batch_id,)).fetchone()
            if not batch:
                raise DomainError('작업 묶음을 찾을 수 없습니다.', 404)
            # 이미 멈췄거나(요청 포함) 끝난 묶음: 아무것도 바꾸지 않는다. 호출자는 pause 도 부르지 않는다.
            if batch['state'] in STOP_IGNORED_BATCH_STATES:
                return False
            if batch['state'] != 'running':
                raise DomainError('시작한 작업만 일시중지할 수 있습니다.', 409)
            # ── 1. 영상: 대기 → stopped(바로), 처리 중 → stop_requested(Worker 가 멈추기를 기다림) ──
            now = time.time()
            db.execute("UPDATE jobs SET state='stopped',finished=?,error=NULL WHERE batch_id=? AND state='queued'",
                       (now, batch_id))
            db.execute("UPDATE jobs SET state='stop_requested' WHERE batch_id=? AND state='processing'",
                       (batch_id,))
            # ── 2. 묶음 상태 계산 ──
            # pending: 멈추기를 기다리는 영상이 있는가, stopped: 멈춘 영상이 있는가,
            # derived: 이 묶음 영상들의 끝나지 않은 목차·요약·문제 상태 목록('pending'·'queued'·'running').
            pending = db.execute("SELECT 1 FROM jobs WHERE batch_id=? AND state='stop_requested'",
                                 (batch_id,)).fetchone()
            stopped = db.execute("SELECT 1 FROM jobs WHERE batch_id=? AND state='stopped'",
                                 (batch_id,)).fetchone()
            derived = self._derived_pending(db, batch_id)
            # 남은 일이 있으면 일시중지 계열 상태다. 지금 돌고 있는 것(영상 인식·running 실행)이 있으면 그것이
            # 멈출 때까지 stop_requested, 없으면 바로 stopped 다.
            # 남은 일이 하나도 없으면(모두 끝난 뒤 누른 경우) 일시중지가 아니라 끝난 상태로 닫는다.
            if pending or stopped or derived:
                state = 'stop_requested' if pending or 'running' in derived else 'stopped'
            else:
                states = [row['state'] for row in db.execute('SELECT state FROM jobs WHERE batch_id=?', (batch_id,))]
                state = _finished_state(states)
            _set_batch_state(db, batch_id, state)
            return True

    def change_output_stage(self, batch_id, output_stage):
        """일시중지된(stopped) 묶음의 생성 범위를 바꾼다(늘리기는 언제나, 줄이기는 빠지는 단계를 아무도 시작하지 않았을 때).

        호출: POST /api/batches/{id}/output-stage (upload_routes, control 잠금 안)
        입력: output_stage - 'subtitles' | 'chapters' | 'summary' | 'questions' (output_stage.OUTPUT_STAGE_LEVELS)
        처리: 한 BEGIN IMMEDIATE 트랜잭션에서 상태 확인 → 줄이기 검사·시작 전 요청 취소 → 늘리기 요청 등록 →
              범위 열 저장 → 남은 일(멈춘 영상·대기 요청)이 없으면 묶음을 끝난 상태로 바꾼다. 실패하면 전부 되돌린다.
        왜 stopped 만: Worker 와 목차·요약·문제 서비스는 stopped 묶음을 실행하지 않는다(claim_job 의 running 조건,
              derived_runs 의 RUNNABLE_JOB·_claim). 그래서 이 트랜잭션과 실행이 엇갈리지 않는다.
              처리 중·일시중지 처리 중·끝난 묶음은 409 다.
        단계 번호(output_stage): 1 자막 생성, 2 목차 구성, 3 내용 요약, 4 문제 생성. 범위 열과의 대응은
              1 → subtitles_only=1, 2 → skip_summary=1, 3 → 세 열 모두 0, 4 → make_questions=1 이다.
        출력: 없음. 지금 범위와 같으면 아무것도 쓰지 않고 돌아간다. 호출자가 이어서 batch() 로 새 상태를 읽는다.
        왜 끝난 상태로 바꾸나: 줄인 뒤 남은 일이 없으면 restart 가 '재시작할 중지 영상이 없습니다'로 거절해
              묶음이 일시중지에 영원히 남는다(request_stop 이 남은 일이 없을 때 고르는 상태와 같은 계산).
        실패: 없는 묶음 404, 휴지통 410, stopped 아님 409, 빠지는 단계를 시작한 영상이 있음 409, 모르는 값 ValueError.
        """
        from .output_stage import OUTPUT_STAGE_LEVELS, cancel_unstarted, level_of, refuse_started, register_added
        target = OUTPUT_STAGE_LEVELS.get(output_stage)
        if target is None:
            raise ValueError(f'unknown output stage: {output_stage!r}')
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            ensure_batch_visible(db, batch_id)
            batch = db.execute('SELECT state,subtitles_only,skip_summary,make_questions FROM batches WHERE id=?',
                               (batch_id,)).fetchone()
            if batch['state'] != 'stopped':
                raise DomainError('생성 범위는 일시중지된 작업에서만 바꿀 수 있습니다. 일시중지가 끝난 뒤 다시 시도해주세요.', 409)
            # ── 1. 지금 단계(범위 열에서 계산)와 목표 단계 비교 ──
            current = level_of(batch)
            if target == current:
                return
            # 목차·요약·문제 표는 서비스가 처음 실행될 때 생긴다. 없는 표는 아래 함수들이 건너뛴다.
            tables = table_names(db)
            # ── 2. 줄이기: 빠지는 단계를 시작한 영상이 있으면 그 단계 이름과 함께 거절한다(늘리기면 None) ──
            started = refuse_started(db, batch_id, current, target, tables)
            if started:
                raise DomainError(f'이미 {started} 단계를 시작했거나 마친 영상이 있어 범위를 줄일 수 없습니다. '
                                  '범위를 늘리는 것은 가능합니다.', 409)
            # ── 3. 줄이기: 빠지는 단계의 시작 전 요청을 cancelled 로 바꾼다(행은 지우지 않는다) ──
            cancel_unstarted(db, batch_id, current, target, tables)
            # ── 4. 늘리기: 자막이 끝난 영상에 더해진 단계의 요청을 남긴다. 훅이 없는 단계는 토큰이 None 이라 건너뛴다 ──
            analysis_token = self.analysis_registration() if self.analysis_registration else None
            summary_token = self.summary_registration() if self.summary_registration else None
            question_token = self.question_registration() if self.question_registration else None
            register_added(db, batch_id, current, target, tables, analysis_token, summary_token, question_token)
            # ── 5. 범위 열 저장. 1·2·4 는 output_stage 의 SUBTITLES_LEVEL·CHAPTER_LEVEL·QUESTION_LEVEL 값이다 ──
            # 아직 자막이 없는 영상은 complete() 가 이 열을 읽어 그때 요청을 남긴다.
            db.execute('UPDATE batches SET subtitles_only=?,skip_summary=?,make_questions=? WHERE id=?',
                       (int(target == 1), int(target == 2), int(target == 4), batch_id))
            # ── 6. 남은 일이 없으면 묶음을 끝난 상태로 닫는다 ──
            # 남은 일: 멈췄거나(stopped·stop_requested) 아직 처리하지 않은(queued·processing) 영상, 또는 끝나지 않은 요청.
            states = [row['state'] for row in db.execute('SELECT state FROM jobs WHERE batch_id=?', (batch_id,))]
            unfinished = PAUSED_JOB_STATES + UNFINISHED_JOB_STATES
            if not any(state in unfinished for state in states) and not self._derived_pending(db, batch_id):
                _set_batch_state(db, batch_id, _finished_state(states))

    def restart(self, batch_id, discard_checkpoints=()):
        """일시중지된(stopped) 묶음의 멈춘 영상을 queued 로 되돌리고 running 으로 바꾼다.

        입력: discard_checkpoints - 체크포인트를 버리고 처음부터 할 영상 ID(사용자 확인을 받은 것)
        출력: True, 이미 running 이면 False(같은 재시작이 두 번 큐에 들어가지 않게)
        다른 묶음이 처리 중이면 start() 처럼 그 뒤에 줄을 선다(queued_at 을 지금 시각으로 바꾼다).
        실패: 원본 영상 파일이 없거나, 멈춘 영상에 이미 인식 원본이 있으면 409(덮어쓰지 않는다).
              stopped 도 running 도 아닌 묶음(일시중지 처리 중·끝난 묶음 등) 409, 멈춘 영상도 남은 목차·요약·문제
              요청도 없으면 409, discard_checkpoints 에 멈춘 영상이 아닌 ID 가 있으면 409, 없는 묶음 404, 휴지통 410.
              하나라도 실패하면 아무 영상도 되돌리지 않는다(롤백).
        호출: POST /api/batches/{id}/restart(upload_routes, control 잠금 안). 호출자가 먼저 모델 파일과 체크포인트를
              열어 보고, True 일 때만 Worker.submit_batch 를 부른다.
        주의: 멈춘 영상이 없어도 끝나지 않은 목차·요약·문제 요청이 있으면 재시작된다(자막은 끝났고 뒤 단계만 남은 묶음).
              체크포인트를 버리지 않은 영상은 Worker 가 체크포인트에서 이어 인식한다. REQUEUED 가 화면의 진행률은
              0 으로 되돌리지만 체크포인트 행은 그대로다.
        """
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            ensure_batch_visible(db, batch_id)
            batch = db.execute('SELECT state FROM batches WHERE id=?', (batch_id,)).fetchone()
            # 재시작 요청이 겹쳐 두 번째가 왔을 때: 이미 running 이므로 아무것도 하지 않는다.
            if batch['state'] == 'running':
                return False
            if batch['state'] != 'stopped':
                raise DomainError('중지 완료된 작업만 재시작할 수 있습니다. 중지 요청 중이면 기다려주세요.', 409)
            jobs = db.execute("SELECT id,path FROM jobs WHERE batch_id=? AND state='stopped'", (batch_id,)).fetchall()
            if not jobs and not self._derived_pending(db, batch_id):
                raise DomainError('재시작할 중지 영상이 없습니다.', 409)
            # 멈춘 영상마다: 원본 파일이 실제로 있고, 인식 결과(원본·자막 줄)가 아직 없어야 한다.
            # 결과가 있는 stopped 영상은 정상 흐름에서는 생기지 않는다. 생겼다면 덮어쓰지 않고 멈춘다.
            for job in jobs:
                if not Path(job['path']).is_file():
                    raise DomainError('재시작할 원본 영상 파일이 없습니다. 원본 입력 파일을 확인해주세요.', 409)
                if (db.execute('SELECT 1 FROM recognition_originals WHERE job_id=?', (job['id'],)).fetchone()
                        or db.execute('SELECT 1 FROM segments WHERE job_id=?', (job['id'],)).fetchone()):
                    raise DomainError('중지 영상에 기존 원본 결과가 있어 덮어쓰지 않았습니다. 작업 상태를 확인해주세요.', 409)
            # 처음부터 할 영상의 체크포인트와 단계 소요 시간을 지운다. 이 묶음의 멈춘 영상만 대상으로 받는다.
            stopped_ids = {job['id'] for job in jobs}
            for identifier in discard_checkpoints:
                if identifier not in stopped_ids:
                    raise DomainError('체크포인트 초기화 대상이 다릅니다.', 409)
                db.execute('DELETE FROM inference_checkpoints WHERE job_id=?', (identifier,))
                stage_times.reset(db, identifier)
            db.execute(f"UPDATE jobs SET {REQUEUED} WHERE batch_id=? AND state='stopped'", (batch_id,))
            db.execute("UPDATE batches SET state='running',queued_at=? WHERE id=?", (time.time(), batch_id))
            return True

    # -----------------------------------------------------------------------
    # Worker 쪽 상태 전이 (단일 Worker 스레드)
    # -----------------------------------------------------------------------

    def claim_job(self, job_id):
        """queued 영상을 processing 으로 가져온다. 묶음이 running 이 아니면(중지됨 등) False.

        호출: Worker.batch (영상마다, 인식을 시작하기 직전)
        출력: 가져왔으면 True. 영상이 queued 가 아니거나 묶음이 running 이 아니면 False(아무것도 바꾸지 않는다).
              True 면 started 를 지금 시각(UNIX 초)으로, error 를 NULL 로 쓴다.
        왜: Worker 가 읽은 영상 목록은 조금 전 스냅숏이다. 그사이 일시중지(request_stop)가 그 영상을 stopped 로
            바꿨을 수 있으므로 '아직 queued 이고 묶음이 running' 을 UPDATE 의 조건으로 확인한다.
            조건과 쓰기가 한 문장이라 확인과 전이 사이에 틈이 없다.
        """
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            changed = db.execute("""UPDATE jobs SET state='processing',started=?,error=NULL
                WHERE id=? AND state='queued' AND batch_id IN (SELECT id FROM batches WHERE state='running')""",
                                 (time.time(), job_id)).rowcount
            return bool(changed)

    def acknowledge_stop(self, job_id):
        """Worker 가 인식을 실제로 멈춘 뒤 stop_requested → stopped 로 확정한다.

        호출: Worker - 영상 처리 중 JobStopped 로 멈춘 뒤, 그리고 실패 기록(_recover_operation)에서 묶음의 영상마다
        출력: 없음. stop_requested 인 영상만 바꾼다(finished 를 지금 시각으로, error 를 NULL 로).
              다른 상태의 영상에는 아무 일도 하지 않으므로 상태를 모르고 불러도 안전하다.
        주의: 묶음 상태는 바꾸지 않는다. 묶음은 뒤따르는 finish_batch 가 정한다.
        """
        with self.connection() as db:
            db.execute("UPDATE jobs SET state='stopped',finished=?,error=NULL WHERE id=? AND state='stop_requested'",
                       (time.time(), job_id))

    def fail_job(self, job_id, message):
        """영상을 failed 로 바꾸고 화면에 보일 오류 문구를 남긴다.

        호출: Worker - 영상 처리가 예외로 끝났을 때, 그리고 실패 기록(_recover_operation)에서 남은 영상마다
        입력: message - 화면 영상 목록에 그대로 보일 한국어 문구(jobs.error). 경로·예외 원문을 넣지 않는다.
        출력: 없음. queued·processing 인 영상만 failed 로 바꾼다(finished 를 지금 시각으로).
        주의: stop_requested·stopped·completed 영상은 건드리지 않는다. 일시중지와 실패가 겹치면 일시중지가 이긴다
              (stopped 는 재시작으로 이어 갈 수 있지만 failed 는 영상마다 재시도해야 한다).
              체크포인트는 지우지 않는다. 재시도(retry)가 그대로 이어서 할 수 있다.
        """
        with self.connection() as db:
            # 경합한 일시중지 요청은 Worker 가 정리를 마친 뒤 acknowledge_stop 으로 확정한다.
            db.execute(f"""UPDATE jobs SET state='failed',error=?,finished=?
                WHERE id=? AND state IN {UNFINISHED_JOB_STATES}""", (message, time.time(), job_id))

    def complete(self, job_id, segments):
        """음성 인식이 끝난 영상의 자막을 처음으로 저장한다.

        호출: Worker (STT 가 끝난 직후, 또는 _import_subtitles 가 자막 파일을 읽은 뒤. 단일 Worker 스레드)
        입력: segments - [{'start': 초, 'end': 초, 'text': str, 'words': [...]}] 원본 인식 결과
        출력: recognition_originals(분할 전 원본)·segments(분할된 자막 줄) 행, jobs.state='completed'
              → 검토 화면 GET /api/videos/{id}/subtitles 에 나타난다.
              같은 트랜잭션에서 묶음의 생성 범위에 맞는 목차·요약·문제 요청을 남기고 인식 체크포인트를 지운다.
              auto·adaptive 분할이면 분할 판단 기록 파일도 쓴다.
              자막 파일 작업은 다시 나누지 않고 올린 자막 줄을 그대로 쓴다(segmentation_timing='imported').
        왜:  원본은 트리거로 수정·삭제가 막혀 있어 나중에 '원본 비교'의 기준이 된다.
        주의:
          - 일시중지 요청이 경합할 수 있어 트랜잭션 안에서 상태를 다시 확인하고 JobStopped 를 던진다.
          - auto·adaptive 분할은 판단 기록(outputs/segmentation_metadata/<ID>.json)을 함께 남겨야
            분할 결과를 쓴다. 이 영상의 자막이 없음을 쓰기 잠금 안에서 확인한 뒤 쓰므로, 이미 있는 기록은
            롤백된 이전 시도가 남긴 것이라 덮어쓴다.
            기록을 남기지 못하면(OSError·TypeError·ValueError) 분할하지 않은 원구간을 저장하고
            segmentation_note 로 사용자에게 알린다.
          - 판단 기록 파일은 DB 트랜잭션에 속하지 않는다. 파일을 쓴 뒤 INSERT 나 커밋이 실패하면 파일만 남는다
            (그래서 다음 시도가 덮어쓴다).
          - segment_subtitles·prepare_generated_segments 는 모듈 전역 이름으로 부른다(테스트가 patch 한다).
        막는 결함: 저장 트랜잭션이 실패해 남은 판단 기록을 덮어쓰지 않아, 그 영상은 다시 해도 원구간으로 저장됐다
                   (검증: test_whitebox_core_store 의 test_leftover_audit_from_failed_save_is_replaced).
        실패: 없는 영상 404, 모델 이력 파일 손상 409(job()), 자막 시각·문구가 저장 조건을 어기면 DomainError
              (validate_generated_segments), 일시중지 요청이 먼저 왔으면 JobStopped, 이미 자막 줄이 있으면 409.
              어느 경우든 DB 에는 아무것도 쓰지 않는다. 호출자(Worker)가 JobStopped 는 acknowledge_stop 으로,
              그 밖의 예외는 fail_job 으로 정리한다.
        """
        # 트랜잭션 밖의 첫 확인이다. 이미 멈춘 영상이면 분할 계산을 하지 않고 바로 끝낸다.
        job = self.job(job_id)
        validate_generated_segments(segments, job['duration'])
        if job['state'] in PAUSED_JOB_STATES:
            raise JobStopped()
        # ── 1. 자막 분할 (트랜잭션 밖: 오래 걸릴 수 있다) ──
        # 쓰기 잠금을 잡은 채 계산하면 그동안 다른 요청의 저장·일시중지가 기다린다. 그래서 잠금 밖에서 한다.
        # 간격(초)이 있으면 '시간 간격' 분할, 없으면 영상에 기록된 방식(없으면 'auto')이다.
        # audit 은 분할 함수가 판단 근거를 채워 주는 빈 사전이다(3 단계에서 파일로 쓴다).
        # 결과: canonical - 화면에 보일 자막 줄, timing - 분할 결과의 출처 표시, note - 화면 안내 문구 또는 None.
        mode = 'time' if job['interval_seconds'] is not None else job.get('segmentation_mode', 'auto')
        audit = {}
        if is_subtitle_source(job['name']):
            # 업로드한 자막 파일은 사람이 나눈 줄이라 다시 나누지 않는다(분할 판단 기록도 없다).
            mode = 'imported'
            canonical, timing, note = segments, 'imported', None
        else:
            canonical, timing, note = prepare_generated_segments(
                segments, job['interval_seconds'], mode, duration=job['duration'],
                report=audit, segmenter=segment_subtitles)
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            # ── 2. 잠금을 잡은 뒤 상태·기존 결과 재확인 ──
            # 1 단계를 계산하는 동안 일시중지가 들어왔을 수 있다. 여기서부터는 쓰기 잠금 안이라 request_stop 이
            # 끼어들 수 없으므로, 이 확인을 통과하면 저장이 끝날 때까지 상태가 바뀌지 않는다.
            # 분할된 자막 줄도 저장 조건(시각 순서·영상 길이·빈 문구 없음)을 다시 검사한다.
            state = db.execute('SELECT state FROM jobs WHERE id=?', (job_id,)).fetchone()
            validate_generated_segments(canonical, job['duration'])
            if state and state['state'] in PAUSED_JOB_STATES:
                raise JobStopped()
            # 자막 줄이 이미 있으면 이 영상은 한 번 완료된 것이다. 원본을 두 번 쓰지 않는다.
            if db.execute('SELECT 1 FROM segments WHERE job_id=?', (job_id,)).fetchone():
                raise DomainError('기존 원본 자막을 덮어쓸 수 없습니다.', 409)
            # ── 3. 분할 판단 기록 (실패하면 원구간으로 되돌림) ──
            if mode in ADAPTIVE_MODES and not self._write_segmentation_audit(job_id, audit):
                # 판단 기록이 없는 변환 결과는 받아들이지 않는다.
                # 인식 원본 구간을 그대로 자막 줄로 쓰고, timing 을 'auto-original'·'adaptive-original' 로 남긴다
                # (_result 가 이 값을 보고 분할 보고를 판정한다).
                canonical, timing = segments, mode + '-original'
                note = '분할 판단 내역을 보존하지 못해 원구간을 유지했습니다. 자막 구간을 확인해주세요.'
            # ── 4. 원본·자막 줄 저장, 완료 표시 ──
            # recognition_originals: 분할 전 인식 결과 전체를 JSON 한 행으로(영상당 한 행, 이후 수정·삭제 불가).
            # segments: 열 순서는 (id, job_id, sequence, start, end, original_text, saved_text).
            #   sequence 는 1 부터다. 처음에는 original_text 와 saved_text 가 같은 문구다.
            # jobs: completed, progress=1, processed=영상 길이. revision 은 0 그대로다(사용자 저장 전).
            db.execute('INSERT INTO recognition_originals VALUES (?,?)',
                       (job_id, json.dumps(segments, ensure_ascii=False)))
            for sequence, segment in enumerate(canonical, 1):
                db.execute('INSERT INTO segments VALUES (?,?,?,?,?,?,?)',
                           (uuid.uuid4().hex, job_id, sequence, segment['start'], segment['end'],
                            segment['text'], segment['text']))
            db.execute("UPDATE jobs SET state='completed',progress=1,processed=duration,finished=?,error=NULL,"
                       'segmentation_timing=?,segmentation_note=? WHERE id=?',
                       (time.time(), timing, note, job_id))
            # ── 5. 생성 범위에 따라 목차·요약·문제 요청 등록, 체크포인트 삭제 ──
            # 범위는 묶음 행에서 지금 읽는다(일시중지 중 바꾼 범위가 반영된다).
            #   subtitles_only=1 → 목차·요약 요청을 남기지 않는다
            #   skip_summary=1   → 목차 요청만 남기고 요약 요청은 남기지 않는다
            #   make_questions=1 → 문제 요청도 남긴다
            # 훅이 None 인 단계(서비스 없음·자동 실행 꺼짐)는 건너뛴다. 등록이 예외를 내면 자막 저장까지 롤백된다.
            # 인식 체크포인트는 더 쓸 일이 없으므로 같은 트랜잭션에서 지운다.
            scope = db.execute('SELECT subtitles_only,skip_summary,make_questions FROM batches WHERE id=?',
                               (job['batch_id'],)).fetchone()
            if self.analysis_registration and not scope['subtitles_only']:
                from .analysis_requests import register_source
                register_source(db, job_id, self.analysis_registration())
            if self.summary_registration and not scope['subtitles_only'] and not scope['skip_summary']:
                from .summary_service import register
                register(db, job_id, self.summary_registration())
            if self.question_registration and scope['make_questions']:
                from .question_service import register as register_questions
                register_questions(db, job_id, self.question_registration())
            db.execute('DELETE FROM inference_checkpoints WHERE job_id=?', (job_id,))

    def _write_segmentation_audit(self, job_id, audit):
        """complete 의 쓰기 잠금 안에서 분할 판단 기록을 임시 파일을 거쳐 쓴다. 쓰지 못하면(OSError·TypeError·ValueError) False.

        호출: complete() (auto·adaptive 분할일 때만)
        입력: audit - 분할 함수가 채운 판단 기록 사전(JSON 으로 쓸 수 있어야 한다)
        출력: outputs/segmentation_metadata/<영상 ID>.json (UTF-8, 들여쓰기 2). 성공하면 True.
        왜 False 를 돌려주나: 기록을 못 남겼다고 인식 결과 전체를 버리지 않는다. 호출자가 분할만 포기하고
            원구간으로 저장한다.
        주의: 같은 폴더의 임시 파일(<영상 ID>.<32자 hex>.tmp)에 쓴 뒤 이름을 바꿔치기하므로 반쯤 쓴 기록이
              최종 이름으로 남지 않는다. fsync 는 하지 않는다. 임시 파일은 성공·실패와 무관하게 남기지 않는다.
              JSON 으로 바꿀 수 없는 값은 TypeError·ValueError 로 걸러 False 가 된다.
        """
        target = self.segmentation_metadata_dir / (job_id + '.json')
        partial = target.with_suffix('.' + uuid.uuid4().hex + '.tmp')
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            partial.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding='utf-8')
            # complete 가 이 영상의 자막이 없음을 확인했다. 남아 있는 기록은 실패한 이전 저장의 것이다.
            partial.replace(target)
            return True
        except (OSError, TypeError, ValueError):
            return False
        finally:
            try:
                if partial.exists():
                    partial.unlink()
            except OSError:
                pass

    def finish_batch(self, batch_id, keep_queued=False):
        """Worker 가 묶음 처리를 마치거나 멈춘 뒤, 영상 상태들을 보고 묶음 상태를 정한다.

        keep_queued: Worker 가 영상을 끝까지 돈 뒤 부를 때 True. 그사이 재시도로 되돌린 queued 영상이 있으면
                     묶음을 running 으로 두고 False 를 돌려준다(Worker 가 한 번 더 돈다). 같은 쓰기 잠금 안에서
                     확인하므로 재시도와 엇갈려도 그 영상이 interrupted 로 남지 않는다.
        출력: 상태를 정했으면 True.

        우선순위: 일시중지 요청 영상 있음 → stop_requested
                  멈춘 영상 있음 → stopped
                  묶음이 일시중지 중이고 목차·요약이 남음 → stopped
                  대기·처리 중 영상이 남음 → interrupted
                  그 밖 → completed / failed(전부 실패) / partial(일부 실패)
        주의: request_stop 과 계산이 다르다. 여기서는 진행 중인 목차·요약이 있어도 stop_requested 로
              두지 않는다(Worker 가 이미 그 묶음을 떠났기 때문).

        호출: Worker.batch - 영상을 끝까지 돈 뒤(keep_queued=True), 앱 종료·일시중지로 중간에 멈춘 뒤(기본값)
              Worker._dispatch - 큐로 들어온 목차·요약·문제 단독 실행이 끝난 뒤 stop_requested 묶음마다
              Worker._recover_operation - 묶음 처리 실패를 기록한 뒤
        입력: batch_id - 있는 묶음이어야 한다(행이 없으면 상태를 읽는 줄에서 TypeError).
        부작용: batches.state 한 열만 쓴다. 영상 행은 건드리지 않는다. 작업 초기화 중인 묶음은 그대로 둔다
              (_set_batch_state). 그때도 True 를 돌려준다.
        상태별 뜻: interrupted 는 '멈춘 것도 아닌데 대기·처리 중 영상이 남은 채 Worker 가 떠났다'는 뜻이다
              (앱 종료 신호로 루프를 빠져나온 경우 등). completed·failed·partial 은 _finished_state 가 정한다.
        """
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            rows = db.execute('SELECT state FROM jobs WHERE batch_id=?', (batch_id,)).fetchall()
            states = [row['state'] for row in rows]
            batch_state = db.execute('SELECT state FROM batches WHERE id=?', (batch_id,)).fetchone()['state']
            paused = batch_state in PAUSED_BATCH_STATES
            # 재시도(retry)가 Worker 가 이미 지나간 영상을 queued 로 되돌린 경우: 닫지 않고 한 번 더 돌게 한다.
            # 묶음이 running 일 때만이다. 일시중지된 묶음의 queued 는 아래 우선순위대로 계산한다.
            if keep_queued and batch_state == 'running' and 'queued' in states:
                return False
            if 'stop_requested' in states:
                state = 'stop_requested'
            elif 'stopped' in states:
                state = 'stopped'
            elif paused and self._derived_pending(db, batch_id):
                state = 'stopped'
            elif any(job_state in UNFINISHED_JOB_STATES for job_state in states):
                state = 'interrupted'
            else:
                state = _finished_state(states)
            _set_batch_state(db, batch_id, state)
            return True

    @staticmethod
    def _derived_pending(db, batch_id):
        """묶음 영상들의 끝나지 않은 목차·요약·문제 요청 상태 목록(['pending', 'running', ...]).

        목차·요약·문제 테이블이 아직 없으면 빈 목록이다. 자막만 다루는 Store 계약은 그대로다.

        호출: request_stop·change_output_stage·restart·finish_batch (모두 자기 트랜잭션의 db 를 넘긴다)
        입력: db - 호출자의 트랜잭션 연결
        출력: states.DERIVED_TABLES 네 표(analysis_requests·analysis_runs·summary_runs·question_runs)에서 이 묶음
              영상에 걸린 pending·queued·running 행의 state 값을 모은 목록. 행마다 하나씩이라 같은 값이 여러 번 나온다.
              호출자는 비었는지(남은 일이 있는가)와 'running' 이 있는지(지금 돌고 있는가)만 본다.
        주의: 표 이름과 상태 묶음은 states.py 의 상수라 f-string 으로 SQL 에 넣는다(사용자 입력이 아니다).
              이 표들은 Store 가 만들지 않는다. 서비스가 만들기 전에는 표가 없으므로 table_names 로 먼저 확인한다.
        """
        tables = table_names(db)
        states = []
        for table in DERIVED_TABLES:
            if table in tables:
                states.extend(row['state'] for row in db.execute(
                    f'SELECT r.state FROM {table} r JOIN jobs j ON j.id=r.job_id '
                    f'WHERE j.batch_id=? AND r.state IN {DERIVED_PENDING_STATES}', (batch_id,)))
        return states

    # -----------------------------------------------------------------------
    # 사용자 저장·미리보기
    # -----------------------------------------------------------------------

    def save(self, job_id, revision, changes, segments=None):
        """검토 화면의 저장. 새 revision 스냅숏을 쌓고 갱신된 결과 전체를 돌려준다.

        입력: revision - 화면이 불러온 저장 버전(다르면 409), changes - [{'id', 'text'}] 텍스트 변경,
              segments - 구조 편집 전체 초안(나누기·합치기·시간 조정). changes 와 함께 보낼 수 없다.
        저장 방식:
          - 구조 초안이 있으면 normalize_structure 로 검사한 초안을 그대로 스냅숏으로 쓴다
          - 이미 구조 편집된 영상은 지금 줄 목록에 텍스트 변경만 덮어 스냅숏으로 쓴다
          - 구조 편집이 없으면 segments.saved_text 를 고치고 그 행들을 스냅숏으로 쓴다

        호출: PUT /api/videos/{id}/subtitles(video_routes, control 잠금 안)
        출력: _result() 와 같은 사전(job.revision 이 1 늘어 있다). 화면은 이 응답으로 초안을 저장본으로 바꾼다.
        부작용: revisions 에 (job_id, 새 revision, 지금 시각, 스냅숏 JSON) 한 행을 더하고 jobs.revision 을 올린다.
              바뀐 것이 없어도(changes 가 비어도) 저장할 때마다 revision 이 1 늘고 스냅숏이 쌓인다.
              original_text 와 recognition_originals 는 어느 방식에서도 쓰지 않는다(트리거가 막는다).
        revision 규칙: 화면이 보낸 revision 이 DB 의 jobs.revision 과 같아야 한다(낙관적 잠금). 다른 창이 먼저
              저장했으면 409 이고, 화면이 최신 결과를 다시 불러와야 한다. 확인과 +1 이 같은 쓰기 잠금 안이라
              두 저장이 겹쳐도 같은 번호가 두 번 쓰이지 않는다.
        실패: 없는 영상 404, 휴지통 410, 완료되지 않은 영상 409, 작업 초기화 중 409, revision 불일치 409,
              잘못된 자막 ID·문구·구조는 segment_edits 의 검사가 DomainError 로 거절한다. 실패하면 전부 롤백된다.
        주의: 목차·요약·문제는 여기서 다시 만들지 않는다. MP4 렌더도 revision 별로 따로 요청해야 한다.
        """
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            ensure_job_visible(db, job_id)
            job = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if job['state'] != 'completed':
                raise DomainError('완료된 자막만 수정할 수 있습니다.', 409)
            if _is_resetting(db, job['batch_id']):
                raise DomainError('작업 초기화 중에는 저장할 수 없습니다.', 409)
            if revision != job['revision']:
                raise DomainError('다른 화면에서 저장되었습니다. 최신 결과를 다시 불러와주세요.', 409)
            # 텍스트 변경은 구조 초안이 함께 왔더라도 먼저 검사한다(잘못된 ID·문구면 여기서 거절).
            rows = current_segments(db, job_id)
            normalized = normalize_changes(rows, changes)
            if segments is not None and changes:
                raise DomainError('구조 초안과 텍스트 변경 요청을 동시에 보낼 수 없습니다.')
            # 스냅숏 만들기: 세 방식 중 하나(docstring 의 '저장 방식' 순서).
            if segments is not None:
                # (가) 구조 초안: 검사를 통과한 줄 목록이 그대로 스냅숏이다(줄마다 source_ids 가 붙는다).
                snapshot = normalize_structure(db, job, segments)
            elif any('source_ids' in row for row in rows):
                # (나) 이미 구조 편집된 영상의 텍스트 저장: 지금 줄은 revisions 스냅숏에만 있고 segments 행과
                #      일대일이 아니다. 그래서 segments 를 고치지 않고 스냅숏의 saved_text 만 바꿔 새로 쌓는다.
                snapshot = [{**row, 'saved_text': normalized.get(row['id'], row['saved_text'])} for row in rows]
            else:
                # (다) 구조 편집이 없는 영상: segments.saved_text 를 직접 고치고 그 행 전체를 스냅숏으로 남긴다.
                #      job_id 조건을 함께 걸어 다른 영상의 줄 ID 로는 고칠 수 없다.
                for segment_id, text in normalized.items():
                    db.execute('UPDATE segments SET saved_text=? WHERE id=? AND job_id=?',
                               (text, segment_id, job_id))
                snapshot = [dict(row) for row in db.execute(
                    'SELECT * FROM segments WHERE job_id=? ORDER BY sequence', (job_id,))]
            # revisions 열 순서는 (job_id, revision, created, content). 기본 키가 (job_id, revision) 이라
            # 같은 번호를 두 번 쓰려 하면 INSERT 가 실패한다(위의 revision 확인이 깨졌을 때의 마지막 방어선).
            # 응답은 같은 트랜잭션 안에서 읽어 방금 쓴 값과 새 revision 을 그대로 담는다.
            new_revision = revision + 1
            db.execute('INSERT INTO revisions VALUES (?,?,?,?)',
                       (job_id, new_revision, time.time(), json.dumps(snapshot, ensure_ascii=False)))
            db.execute('UPDATE jobs SET revision=? WHERE id=?', (new_revision, job_id))
            response = self._result(db, job_id)
        return response

    def preview(self, job_id, revision, changes, segments=None):
        """저장본에 화면 초안을 잠깐 덮어 본 자막 줄 목록. 아무것도 저장하지 않는다.

        파일 형식 문자열도 초안도 남기지 않으며, 다운로드는 언제나 저장본을 쓴다.

        호출: POST /api/videos/{id}/preview(video_routes), subtitle_reflow_preview(구조 초안을 검사할 때)
        입력: save() 와 같다. revision - 화면이 불러온 저장 버전, changes - [{'id', 'text'}],
              segments - 구조 편집 전체 초안. 둘을 함께 보낼 수 없다.
        출력: 자막 줄 사전 목록(start·end 초, saved_text 에 초안 문구). 구조 초안이면 normalize_structure 의 결과,
              아니면 지금 저장본 줄에 텍스트 변경을 덮은 것이다. 호출자가 이 목록으로 파일 문자열을 만든다.
        실패: 없는 영상 404, 완료되지 않은 영상 409, revision 불일치 409, 초안 검사 실패는 DomainError.
        주의: 읽기 전용이라 'BEGIN' 만 쓴다(쓰기 잠금 없음). save() 와 달리 휴지통·작업 초기화 여부는 확인하지 않는다.
              돌려준 목록은 이 호출이 새로 만든 사전들이라 고쳐도 DB 에 영향이 없다.
        """
        with self.connection() as db:
            db.execute('BEGIN')
            job = _job_row(db, job_id)
            if job['state'] != 'completed':
                raise DomainError('완료된 자막만 미리 볼 수 있습니다.', 409)
            if job['revision'] != revision:
                raise DomainError('다른 화면에서 저장되었습니다. 최신 결과를 다시 불러와주세요.', 409)
            rows = current_segments(db, job_id)
            # 구조 초안: 저장할 때와 같은 검사를 거친 줄 목록을 돌려준다(DB 를 읽어야 하므로 연결 안에서 한다).
            if segments is not None:
                if changes:
                    raise DomainError('구조 초안과 텍스트 변경을 동시에 미리 볼 수 없습니다.')
                return normalize_structure(db, job, segments)
        # 텍스트 초안: 연결을 닫은 뒤 메모리의 줄 목록에만 덮는다(rows 는 DB 행의 사본이다).
        normalized = normalize_changes(rows, changes)
        for row in rows:
            if row['id'] in normalized:
                row['saved_text'] = normalized[row['id']]
        return rows

    # -----------------------------------------------------------------------
    # 자막 입힌 MP4 렌더
    # -----------------------------------------------------------------------

    def create_render(self, job_id, revision):
        """저장본 revision 의 MP4 렌더 작업을 만든다.

        출력: (렌더 행, SRT 바이트). 같은 revision 의 진행 중 렌더나 파일이 남은 완료 렌더가 있으면
              (그 행, None) 을 돌려주고 새로 만들지 않는다. 완료인데 파일이 없으면 그 행을 failed 로 바꾼다.
              SRT 가 있으면 호출자(video_routes.render)가 Worker 큐에 넣는다.

        호출: POST /api/videos/{id}/render(video_routes, control 잠금 안)
        입력: revision - 화면이 불러온 저장 버전. jobs.revision 과 같아야 한다(저장하지 않은 초안은 렌더하지 않는다).
        부작용: 새로 만들 때 renders 에 queued 행 하나(id 는 uuid4 hex, path·error 는 NULL)를 넣는다.
              SRT 는 지금 저장본으로 만든 UTF-8 바이트이고 DB 에 저장하지 않는다(호출자가 Worker 에 넘긴다).
        실패: 없는 영상 404, 휴지통 410, 완료되지 않았거나 revision 이 다르면 409, 음성 파일 409,
              자막 파일로 만든 작업 409(입힐 영상이 없다), 작업 초기화 중 409.
        왜 BEGIN IMMEDIATE: 같은 revision 의 렌더 요청 두 개가 겹쳐도 한쪽이 먼저 queued 행을 만들고, 다른 쪽은
              그 행을 찾아 돌려받는다. 같은 MP4 를 두 번 만들지 않는다.
        주의: 호출자가 큐에 넣지 못하면 update_render 로 그 행을 failed 로 바꾼다(queued 로 남으면 작업 초기화와
              기록 정리가 막힌다). 반환한 렌더 행에는 서버 경로(path)가 있으므로 그대로 응답하지 않는다.
        """
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            ensure_job_visible(db, job_id)
            job = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            # ── 1. 렌더할 수 있는 영상인지 ──
            if job['state'] != 'completed' or revision != job['revision']:
                raise DomainError('최신 저장본을 불러온 뒤 렌더링해주세요.', 409)
            if is_audio_only(job['name']):
                raise DomainError(AUDIO_RENDER_MESSAGE, 409)
            if is_subtitle_source(job['name']):
                raise DomainError(SUBTITLE_RENDER_MESSAGE, 409)
            if _is_resetting(db, job['batch_id']):
                raise DomainError('작업 초기화 중에는 렌더링할 수 없습니다.', 409)
            # ── 2. 같은 revision 의 기존 렌더(queued·rendering·completed)를 최신 것부터 본다 ──
            existing = db.execute(f'SELECT * FROM renders WHERE job_id=? AND revision=? '
                                  f'AND state IN {REUSABLE_RENDER_STATES} ORDER BY created DESC',
                                  (job_id, revision)).fetchall()
            for row in existing:
                # 진행 중이면 그 렌더를 그대로 돌려준다(화면은 그 ID 로 상태를 확인한다).
                if row['state'] in BUSY_RENDER_STATES:
                    return dict(row), None
                # 완료 렌더는 결과 파일이 실제로 있고 0 바이트가 아닐 때만 다시 쓴다.
                # 파일 확인이 실패하면(OSError) 없는 것으로 본다.
                try:
                    output = Path(row['path']) if row['path'] else None
                    reusable = bool(output and output.is_file() and output.stat().st_size > 0)
                except OSError:
                    reusable = False
                if reusable:
                    return dict(row), None
                # 파일이 사라진 완료 렌더: failed 로 바꿔 다음 요청이 다시 이 행을 고르지 않게 하고 계속 찾는다.
                db.execute("UPDATE renders SET state='failed',error=? WHERE id=?",
                           ('완료된 MP4 파일을 찾을 수 없어 다시 생성해야 합니다.', row['id']))
            # ── 3. 다시 쓸 렌더가 없으면 새 행을 만든다 ──
            # renders 열 순서는 (id, job_id, revision, state, path, error, created).
            # SRT 는 같은 트랜잭션에서 읽은 지금 저장본으로 만든다(행의 revision 과 내용이 어긋나지 않는다).
            render_id = uuid.uuid4().hex
            db.execute("INSERT INTO renders VALUES (?,?,?,'queued',NULL,NULL,?)",
                       (render_id, job_id, revision, time.time()))
            rows = current_segments(db, job_id)
            render = dict(db.execute('SELECT * FROM renders WHERE id=?', (render_id,)).fetchone())
            return render, export_text(rows, 'srt')

    def render(self, render_id):
        """렌더 행(내부용, path 포함). 없으면 404.

        호출: video_routes(렌더 상태·MP4 내려받기), Worker(렌더 실행), batch_download(일괄 MP4 대기)
        출력: {'id', 'job_id', 'revision', 'state', 'path', 'error', 'created'(UNIX 초)}
              state 는 queued·rendering·completed·failed 중 하나다. path 는 완료 전에는 None 이다.
        주의: path 는 서버의 절대 경로다. 라우트는 공개용으로 걸러서 응답한다(video_routes 의 _public_render).
        """
        with self.connection() as db:
            row = db.execute('SELECT * FROM renders WHERE id=?', (render_id,)).fetchone()
            if not row:
                raise DomainError('렌더링 작업을 찾을 수 없습니다.', 404)
            return dict(row)

    def update_render(self, render_id, state, path=None, error=None):
        """Worker 가 렌더 상태·결과 경로·오류를 기록한다.

        호출: Worker 의 렌더 실행(rendering → completed 또는 failed)과 실패 기록, 큐에 넣지 못했을 때의
              video_routes·batch_download(failed)
        입력: state - 'rendering'·'completed'·'failed', path - 완성된 MP4 경로(Path 또는 str, 완료일 때만),
              error - 화면에 보일 한국어 문구(실패일 때만)
        출력: 없음. renders 행 하나의 state·path·error 를 쓴다. 없는 ID 면 아무 행도 바뀌지 않는다.
        주의: 세 열을 매번 함께 덮어쓴다. path·error 를 주지 않으면 NULL 이 된다
              (rendering 으로 바꾸면 이전 오류가 지워지고, failed 로 바꾸면 경로가 지워진다).
              지금 상태를 조건으로 걸지 않는 UPDATE 다. 상태 순서는 호출자가 지킨다.
        """
        with self.connection() as db:
            db.execute('UPDATE renders SET state=?,path=?,error=? WHERE id=?',
                       (state, str(path) if path else None, error, render_id))


# ---------------------------------------------------------------------------
# 내부 보조 함수
# ---------------------------------------------------------------------------

def _without_history(row):
    """batches 행을 사전으로 바꾸면서 history_deleted_at 은 뺀다(화면에 보내지 않는 열).

    호출: Store.batches, Store.batch
    입력: row - sqlite3.Row(SELECT * FROM batches)
    왜: 휴지통 여부는 조회 조건과 ensure_batch_visible 이 이미 걸렀다. 이 두 메서드가 내보내는 묶음은 모두
        휴지통에 없는 묶음이므로 값이 늘 NULL 이다.
    """
    return {key: row[key] for key in row.keys() if key != 'history_deleted_at'}


def waiting_batch_ids(db):
    """앞 묶음이 끝나기를 기다리는 running 묶음 ID 집합(화면의 '대기 중' 표시).

    기준: 이 묶음에 처리 중 영상(processing·stop_requested)이 없고, 먼저 시작한(queued_at 이 작은)
          running·stop_requested 묶음이 하나라도 있다. 앞 묶음에 처리 중 영상이 있는지는 따지지 않는다.
    주의: Worker 는 시작 순서대로 묶음을 처리한다. 앞 묶음이 목차 모델 대기 등으로 멈춰 뒤 묶음 영상을
          처리하는 동안에는 뒤 묶음에 처리 중 영상이 있으므로 대기로 보이지 않는다.

    호출: Store.batches·Store.batch(응답의 waiting_turn), history(기록 관리 목록) - 모두 자기 연결을 넘긴다.
    입력: db - 호출자의 연결(읽기만 한다)
    출력: 묶음 ID 의 set. 활성 묶음이 하나뿐이면 언제나 빈 집합이다.
    SQL: 활성 묶음(states.ACTIVE_BATCH_STATES)마다 (id, state, queued_at, busy) 를 읽는다.
         busy 는 그 묶음에 processing·stop_requested 영상이 있으면 1 이다(EXISTS 부분 질의).
         queued_at 이 NULL 인 행(이 열이 생기기 전에 시작한 묶음)은 0 으로 읽어 가장 앞선 것으로 본다.
    """
    rows = db.execute(f"""SELECT b.id, b.state, COALESCE(b.queued_at, 0) AS queued_at,
        EXISTS(SELECT 1 FROM jobs j WHERE j.batch_id=b.id AND j.state IN ('processing','stop_requested')) AS busy
        FROM batches b WHERE b.state IN {ACTIVE_BATCH_STATES}""").fetchall()
    return {row['id'] for row in rows if row['state'] == 'running' and not row['busy']
            and any(other['queued_at'] < row['queued_at'] for other in rows)}


def _job_row(db, job_id):
    """영상 행. 없으면 404.

    호출: Store.job, Store._result, Store.preview (휴지통 여부를 보지 않는 읽기 경로)
    출력: sqlite3.Row(jobs 의 모든 열). 쓰기 경로(save·create_render·retry)는 이 함수 대신
          history.ensure_job_visible 로 404·410 을 함께 확인한 뒤 행을 읽는다.
    """
    row = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
    if not row:
        raise DomainError('영상을 찾을 수 없습니다.', 404)
    return row


def _is_resetting(db, batch_id):
    """묶음이 작업 초기화 중(resetting·reset_failed)이면 True.

    호출: retry·save·create_render (모두 BEGIN IMMEDIATE 안에서 409 로 거절하기 위해)
    왜: 초기화는 영상 파일을 격리 폴더로 옮기고 DB 행을 지우는 여러 단계다. 그 사이에 저장·렌더·재시도를
        받으면 지워질 행에 쓰거나 옮기던 파일이 다시 생긴다. reset_failed 도 초기화가 끝나지 않은 상태라 같이 막는다.
    """
    return db.execute(f'SELECT 1 FROM batches WHERE id=? AND state IN {RESETTING_BATCH_STATES}',
                      (batch_id,)).fetchone() is not None


def _finished_state(job_states):
    """모든 영상이 끝난 묶음의 상태: 실패 없음 completed, 전부 실패 failed, 일부 실패 partial.

    호출: request_stop·change_output_stage·finish_batch (남은 일이 없다고 판단한 뒤에만)
    입력: job_states - 묶음 영상들의 jobs.state 문자열 목록
    주의: failed 개수만 센다. 끝나지 않은 영상이 섞여 있는지는 호출자가 먼저 걸러야 한다.
          영상이 하나도 없는 목록은 completed 가 된다.
    """
    failed = job_states.count('failed')
    if not failed:
        return 'completed'
    if failed == len(job_states):
        return 'failed'
    return 'partial'


def _set_batch_state(db, batch_id, state):
    """묶음 상태를 바꾼다. 작업 초기화 중인 묶음은 건드리지 않는다.

    호출: request_stop·change_output_stage·finish_batch (계산한 상태를 쓸 때)
    왜: 이 세 메서드는 영상 상태로 묶음 상태를 '다시 계산'해 덮어쓴다. 초기화 중(resetting·reset_failed)인 묶음을
        덮어쓰면 초기화가 끝난 것처럼 보이고 저장·렌더 차단이 풀린다. 그래서 조건을 UPDATE 에 넣어 건너뛴다.
    주의: 건너뛰어도 오류를 내지 않는다(호출자는 성공으로 본다). start·retry·restart 는 이 함수를 쓰지 않고
          자기 조건을 확인한 뒤 직접 UPDATE 한다.
    """
    db.execute(f'UPDATE batches SET state=? WHERE id=? AND state NOT IN {RESETTING_BATCH_STATES}',
               (state, batch_id))


def _moved_file(path):
    """relocate_media 의 새 위치 확인: 링크·정션을 거치지 않는 일반 파일이면 True(reset_jobs 소유 검사와 같은 기준).

    입력: path - 절대 경로(pathlib.Path). relocate_media 가 지금 설정의 폴더와 DB 의 ID·이름으로 만든다.
    세 조건: 파일이 있다 / 그 경로 자체가 링크가 아니다 / resolve() 한 실제 경로가 path 와 같다
             (중간 폴더가 링크·정션이면 실제 경로가 달라진다).
    왜: DB 의 경로를 작업 폴더 밖의 파일로 바꿔 쓰지 않기 위해서다.
    주의: is_link 는 이 모듈 전역 이름으로 부른다(테스트가 'backend.app.store.is_link' 를 patch 한다).
    """
    return path.is_file() and not is_link(path) and path.resolve() == path
