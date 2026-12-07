"""
stage_times.py - 처리 현황에 보여 줄 단계별 소요 시간을 job_stage_times 에 쌓는다.

전체 흐름에서의 위치:
  단계에 들어갈 때 enter 를 부른다.
    - Worker.set_phase → enter_safely (음성 인식 단계: audio·subtitle)
    - analysis_service(목차 실행을 집어 들 때와 phase 가 바뀔 때) → enter (chapter·titles)
    - summary_service·question_service(실행 시작, 클래스 속성 STAGE) → enter (summary·questions)
  실행이 끝나면 close 를 부른다: Worker._process_job 과 derived_runs(목차·요약·문제 공통 뼈대)가 close_safely.
  workflow_status.snapshot 이 read 로 읽어 jobs[*].stage_times 로 내보내고,
  frontend/progress-status.js 가 seconds(쌓인 초) + 지금 - started(열린 구간 시작) 로 표시한다.

단계 이름(job_stage_times.stage 값):
  audio(음성 추출), subtitle(자막 생성), chapter(목차 구성), titles·summary(둘을 합쳐 내용 요약),
  questions(문제 생성. 생성 범위가 '문제 생성'인 묶음에서만 생긴다).
  이 모듈은 단계 이름을 검사하지 않는다. 부르는 쪽이 넘긴 문자열을 그대로 행의 키로 쓴다.

저장 형식(job_stage_times, 기본 키 job_id+stage. 표는 store_schema 가 만든다):
  seconds - 닫힌 구간을 모두 더한 초(실수)
  started - 지금 열려 있는 구간의 시작 시각(time.time() 의 epoch 초). 열린 구간이 없으면 NULL
  한 영상에서 started 가 NULL 이 아닌 행은 많아야 하나다(enter 가 다른 단계를 먼저 닫는다).

원칙 (ENGINEERING 5.1 '단계별 소요 시간'):
  1. 일시중지·재시작을 거쳐도 이어 쌓는다. 멈춰 있던 시간은 세지 않는다.
  2. 결과를 새로 만들면(새 목차 실행, 체크포인트를 버린 재시작·재시도) 그 단계 기록을 지운다(reset).
  3. 표시용 기록이므로 기록 실패가 영상 처리를 실패시키면 안 된다(*_safely).
  4. 메모리가 아니라 DB 에 둔다. 서버를 다시 켜거나 작업 기록을 열어도 시간이 남아야 한다.

주요 공개 함수:
    enter / close / reset / read   - 부르는 쪽의 DB 연결(트랜잭션) 안에서 실행한다. commit 은 부르는 쪽이 한다.
    enter_safely / close_safely    - store 로 자기 연결을 열어 실행하고 sqlite3 오류는 로그만 남긴다.
    chapter_stage                  - 목차 실행 phase → 'chapter' 또는 'titles'

의존: 표준 라이브러리와 diagnostics.describe(로그용 실패 요약)뿐이다.
  이 파일을 쓰는 모듈: worker, analysis_service, summary_service(question_service 가 상속), derived_runs,
    store(reset), workflow_status(read·CHAPTER_TITLE_PHASES).
"""
# 표준 라이브러리: 기록 실패 경고 로그, *_safely 가 삼킬 sqlite3.Error, 구간 시작·끝 시각(epoch 초)
import logging
import sqlite3
import time

from .diagnostics import describe   # 예외 종류와 호출 위치만 남기는 로그용 요약(경로·문구는 남기지 않는다)

# 목차 실행(analysis_runs.phase) 값 중 시간 단계 'titles'(화면의 내용 요약)로 셀 값. Qwen 을 쓰는 구간이다.
# 나머지 running phase(시작값 'chunking' 등)는 'chapter'(목차 구성)다. workflow_status 도 화면 단계 판정에 이 묶음을 쓴다.
CHAPTER_TITLE_PHASES = ('loading', 'chapters', 'validating')
# Worker.set_phase 의 화면 단계(processing_phase) → 시간 단계.
# 모델 준비(model_loading)를 audio 에 넣는다: 화면의 '음성 추출'이 모델 준비와 음성 구간 검출을 함께 뜻한다(ENGINEERING 5.1).
# 여기에 없는 단계(completed·failed·stopped)는 시간을 열지 않는다.
STAGE_BY_WORKER_PHASE = {'model_loading': 'audio', 'audio_analysis': 'audio',
                         'transcription': 'subtitle', 'saving': 'subtitle'}


def chapter_stage(phase):
    """목차 실행 phase 가 어느 시간 단계인지 돌려준다.

    호출: analysis_service (실행을 집어 들 때 'chunking', 그 뒤 phase 가 바뀔 때마다)
    입력: phase - analysis_runs.phase 문자열
    출력: 'titles'(CHAPTER_TITLE_PHASES 에 있음) 또는 'chapter'(그 밖의 모든 값)
    """
    return 'titles' if phase in CHAPTER_TITLE_PHASES else 'chapter'


def close(db, job_id):
    """영상의 열린 구간을 닫아 seconds 에 더한다. 열린 구간이 없으면 아무 행도 바뀌지 않는다.

    호출: enter(다른 단계로 넘어가기 전), close_safely
    입력: db - 부르는 쪽 연결(commit 은 부르는 쪽), job_id - 영상 ID
    주의: MAX(0, 지금-started) 로 시계가 뒤로 간 경우에도 seconds 가 줄지 않게 한다.
    """
    # 단계를 가리지 않고 이 영상의 열린 행 전부를 닫는다(정상이라면 많아야 한 행).
    db.execute('UPDATE job_stage_times SET seconds=seconds+MAX(0,?-started),started=NULL '
               'WHERE job_id=? AND started IS NOT NULL', (time.time(), job_id))


def enter(db, job_id, stage):
    """stage 구간을 연다. 다른 단계가 열려 있으면 닫고, 이미 열려 있으면 그대로 둔다.

    호출: enter_safely(Worker), analysis_service(목차 실행 claim·phase 변경), summary_service(요약·문제 실행 시작)
    입력: db - 부르는 쪽 연결, job_id - 영상 ID, stage - 단계 이름(모듈 머리의 목록)
    왜 이미 열려 있으면 그대로: 같은 단계에서 여러 번 불린다(목차 phase 가 바뀌어도 같은 시간 단계일 수 있다).
        다시 열면 started 가 지금으로 바뀌어 그사이 시간이 사라진다.
    """
    # 1) 같은 단계가 이미 열려 있으면 끝.
    if db.execute('SELECT 1 FROM job_stage_times WHERE job_id=? AND stage=? AND started IS NOT NULL',
                  (job_id, stage)).fetchone():
        return
    # 2) 열려 있던 다른 단계를 닫아 그 시간을 확정한다.
    close(db, job_id)
    # 3) 행이 없으면 새로 만들고(seconds 는 표의 기본값), 있으면 seconds 는 두고 started 만 지금으로 바꾼다.
    #    그래서 일시중지 뒤 같은 단계로 돌아오면 이전 seconds 에 이어 쌓인다.
    db.execute('INSERT INTO job_stage_times(job_id,stage,started) VALUES (?,?,?) '
               'ON CONFLICT(job_id,stage) DO UPDATE SET started=excluded.started', (job_id, stage, time.time()))


def reset(db, job_id, *stages):
    """단계 기록을 지운다. stages 를 주지 않으면 영상의 모든 단계를 지운다.

    호출: store(체크포인트를 버린 재시도·재시작 → 전 단계),
          analysis_service(새 목차 실행을 만들 때 → 'chapter'·'titles'·'summary')
    주의: 행을 통째로 지우므로 열려 있던 구간도 함께 사라진다.
    """
    # stages 개수만큼 '?' 를 만든다. 예: ('chapter','titles') → ' AND stage IN (?,?)'
    marks = ','.join('?' * len(stages))
    where = f' AND stage IN ({marks})' if stages else ''
    db.execute('DELETE FROM job_stage_times WHERE job_id=?' + where, (job_id, *stages))


def read(db, job_id):
    """{단계: {'seconds': 쌓인 초, 'started': 열린 구간 시작 시각 또는 None}}

    호출: workflow_status.snapshot (처리 현황 GET·SSE 의 jobs[*].stage_times)
    출력: 기록이 없는 영상은 빈 사전이다. 지금 진행 중인 시간은 더하지 않는다(화면이 '지금 - started' 를 더한다).
    """
    return {row['stage']: {'seconds': row['seconds'], 'started': row['started']} for row in db.execute(
        'SELECT stage,seconds,started FROM job_stage_times WHERE job_id=?', (job_id,))}


def enter_safely(store, job_id, stage):
    """자기 연결로 enter 한다. 실패는 로그만 남긴다.

    호출: Worker.set_phase (화면 단계가 바뀌고 STAGE_BY_WORKER_PHASE 에 있을 때)
    주의: sqlite3.Error 만 삼킨다. 로그에는 예외 종류와 위치만 남는다(describe).
    """
    try:
        with store.connection() as db:
            enter(db, job_id, stage)
    except sqlite3.Error as exc:
        logging.warning('Stage time write failed (%s)', describe(exc))


def close_safely(store, job_id):
    """자기 연결로 close 한다. 실패는 로그만 남긴다.

    호출: Worker._process_job (음성 인식이 끝나거나 멈추거나 실패한 뒤),
          derived_runs (목차·요약·문제 실행이 끝났을 때. 성공·실패·끊김 모두)
    """
    try:
        with store.connection() as db:
            close(db, job_id)
    except sqlite3.Error as exc:
        logging.warning('Stage time write failed (%s)', describe(exc))
