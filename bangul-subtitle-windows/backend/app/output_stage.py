"""
output_stage.py - 묶음의 생성 범위(자막 생성 · 목차 구성 · 내용 요약 · 문제 생성)를 일시중지 중에 늘리거나 줄인다.

전체 흐름에서의 위치:
  화면 '생성 범위' 슬라이더(일시중지된 작업) → POST /api/batches/{id}/output-stage(upload_routes)
  → Store.change_output_stage → 여기 함수들이 같은 트랜잭션 안에서 목차·요약 요청 행을 등록·취소한다.
  범위 값은 batches.subtitles_only·skip_summary·make_questions 세 열이다(1단계=subtitles_only, 2단계=skip_summary,
  3단계=모두 0, 4단계=make_questions).
  재시작하면 Worker.batch 가 영상 순서대로 남은 요청을 처리하고, 자막이 아직 없는 영상은
  Store.complete 가 그때의 범위로 요청을 등록한다.

원칙 (사용자 지시 2026-11-11: '변경할 수 있는 시점이면 변경할 수 있게'):
  1. 늘리기는 언제나 된다. 자막이 끝난 영상 중 그 단계의 요청·실행·결과가 하나도 없는 영상에만 요청을 더한다.
  2. 줄이기는 빠지는 단계를 아직 어느 영상도 시작하지 않았을 때만 된다. 완료·실행 중이거나 진행 기록
     (체크포인트·진행률)이 남은 실행이 있으면 거절한다. 만든 결과나 일부 진행을 화면에서 숨기거나 버리지 않기 위해서다.
     실패한 실행은 보여 줄 결과가 없으므로 막지 않는다.
  3. 줄일 때는 시작 전 요청만 cancelled 로 바꾼다(각 서비스의 cancel 과 같은 상태값). 행은 지우지 않는다.

의존: analysis_requests.register_source, summary_service.register, question_service.register (같은 트랜잭션에서 부른다)
  세 모듈은 register_added 안에서 늦게 import 한다. 늘리기를 실제로 할 때만 서비스 모듈과 그 의존
  (요약·문제 생성 모듈)을 불러오고, reset_jobs 처럼 취소만 쓰는 쪽은 그 모듈들을 끌어오지 않는다.
  이 파일을 쓰는 모듈: store(change_output_stage: level_of·refuse_started·cancel_unstarted·register_added·
    OUTPUT_STAGE_LEVELS), reset_jobs(cancel_unstarted·QUESTION_LEVEL·SUBTITLES_LEVEL).
  주의: 모든 함수는 호출자의 연결(db)과 트랜잭션 안에서 실행된다. 여기서 commit 하지 않는다.
        tables 인자는 store_schema.table_names(db) 결과다. 목차·요약·문제 표는 서비스가 처음 실행될 때 생겨 없을 수 있다.
"""
import time   # 취소한 실행의 finished 시각(UNIX 초)

# 화면 슬라이더 단계(1~4)와 StartBody.output_stage 값
SUBTITLES_LEVEL = 1
CHAPTER_LEVEL = 2
SUMMARY_LEVEL = 3
QUESTION_LEVEL = 4
OUTPUT_STAGE_LEVELS = {'subtitles': SUBTITLES_LEVEL, 'chapters': CHAPTER_LEVEL, 'summary': SUMMARY_LEVEL,
                       'questions': QUESTION_LEVEL}

# 빠지는 단계를 이미 시작한 영상이 있는지. 시작 전 행이라도 진행 기록이 있으면 일시중지로 멈춘 실행이다.
# analysis_runs·summary_runs·question_runs 의 checkpoint 기본값은 '{}' 이다.
# 목차는 queued 행의 checkpoint 또는 progress>0 을, 요약·문제는 pending·queued 행의 checkpoint 만 진행 기록으로 본다.
# _RUN_STARTED 의 '{{}}' 는 str.format 이 '{}' 로 바꾼다({table} 자리만 채우기 위해 중괄호를 겹쳐 썼다).
_CHAPTER_STARTED = """SELECT 1 FROM analysis_runs r JOIN jobs j ON j.id=r.job_id WHERE j.batch_id=?
    AND (r.state IN ('running','completed') OR (r.state='queued' AND (r.checkpoint<>'{}' OR r.progress>0))) LIMIT 1"""
_RUN_STARTED = """SELECT 1 FROM {table} s JOIN jobs j ON j.id=s.job_id WHERE j.batch_id=?
    AND (s.state IN ('running','completed') OR (s.state IN ('pending','queued') AND s.checkpoint<>'{{}}')) LIMIT 1"""
# 규칙이 같고 표 이름만 다른 두 단계(단계, 실행 표, 화면 이름). 줄이기 검사는 이 순서(문제 → 요약) 뒤에 목차를 본다.
_RUN_STAGES = ((QUESTION_LEVEL, 'question_runs', '문제 생성'), (SUMMARY_LEVEL, 'summary_runs', '내용 요약'))
_BATCH_JOBS = 'SELECT id FROM jobs WHERE batch_id=?'


def level_of(batch):
    """batches 행의 범위 열 → 단계(1~4).

    호출: Store.change_output_stage(지금 단계 계산)
    입력: batch - subtitles_only·skip_summary·make_questions 열이 있는 행(sqlite3.Row 또는 dict)
    출력: subtitles_only=1 → 1, make_questions=1 → 4, skip_summary=1 → 2, 셋 다 0 → 3.
          열이 둘 이상 1 인 행은 정상 흐름에서 생기지 않는다. 생기면 위 순서대로 먼저 맞는 값이 이긴다.
    """
    if batch['subtitles_only']:
        return 1
    if batch['make_questions']:
        return QUESTION_LEVEL
    return CHAPTER_LEVEL if batch['skip_summary'] else SUMMARY_LEVEL


def refuse_started(db, batch_id, current, target, tables):
    """줄이기에서 빠지는 단계를 시작한 영상이 있으면 그 단계 이름을, 없으면 None 을 돌려준다.

    호출: Store.change_output_stage(이름이 오면 409 문구에 넣는다)
    입력: current·target - 지금·목표 단계(1~4), tables - 지금 있는 표 이름 집합
    출력: '문제 생성'·'내용 요약'·'목차 구성' 중 하나 또는 None. 늘리기(target > current)면 언제나 None 이다.
    """
    for level, table, label in _RUN_STAGES:
        if target < level <= current and table in tables:
            if db.execute(_RUN_STARTED.format(table=table), (batch_id,)).fetchone():
                return label
    if target < CHAPTER_LEVEL <= current and 'analysis_runs' in tables:
        if db.execute(_CHAPTER_STARTED, (batch_id,)).fetchone():
            return '목차 구성'
    return None


def cancel_unstarted(db, batch_id, current, target, tables):
    """줄이기: 빠지는 단계의 시작 전 요청(목차 pending·queued, 요약·문제 pending·queued)을 cancelled 로 바꾼다.

    호출: Store.change_output_stage(refuse_started 가 통과한 뒤라 바꾸는 queued 실행에 진행 기록이 없다),
          reset_jobs(작업 초기화: 진행 기록이 있어도 묶음째 지우므로 모두 취소한다).
    주의: Worker 큐에 이미 들어간 실행 ID 는 execute 가 state='queued' 를 확인하므로 실행되지 않는다.
          목차는 대기 요청(analysis_requests pending)과 그 요청으로 만든 queued 실행을 함께 취소한다.
          표 이름은 _RUN_STAGES 의 고정값만 f-string 으로 들어간다(사용자 입력이 아니다).
    """
    for level, table, _ in _RUN_STAGES:
        if target < level <= current and table in tables:
            db.execute(f"""UPDATE {table} SET state='cancelled',phase='cancelled',blocked_reason=NULL,finished=?
                WHERE state IN ('pending','queued') AND job_id IN ({_BATCH_JOBS})""", (time.time(), batch_id))
    if target < CHAPTER_LEVEL <= current and 'analysis_requests' in tables:
        db.execute(f"""UPDATE analysis_requests SET state='cancelled' WHERE job_id IN ({_BATCH_JOBS}) AND (state='pending'
            OR id IN (SELECT request_id FROM analysis_runs WHERE state='queued' AND request_id IS NOT NULL))""",
                   (batch_id,))
        db.execute(f"""UPDATE analysis_runs SET state='cancelled',phase='cancelled',error=NULL,error_code=NULL
            WHERE state='queued' AND job_id IN ({_BATCH_JOBS})""", (batch_id,))


def register_added(db, batch_id, current, target, tables, analysis_token, summary_token, question_token=None):
    """늘리기: 자막이 끝난 영상 중 더해진 단계의 요청·실행·결과가 없는 영상에 요청을 남긴다.

    호출: Store.change_output_stage(줄이기 검사·취소 뒤, 범위 열을 저장하기 전)
    입력: analysis_token·summary_token·question_token - Store 의 *_registration() 결과.
          서비스가 없거나 자동 실행이 꺼져 있으면 None 이고, 그 단계는 Store.complete 처럼 등록하지 않는다.
    주의: 취소된 목차 요청과 같은 입력이면 dedupe_key 가 같아 INSERT OR IGNORE 에 막힌다.
          그래서 Analyses.request 처럼 직전 요청을 parent 로 넘겨 새 요청을 만든다(실패한 부모의 체크포인트도 이어 쓴다).
    """
    from .analysis_requests import register_source
    from .summary_service import register
    from .question_service import register as register_questions
    jobs = [row['id'] for row in db.execute("SELECT id FROM jobs WHERE batch_id=? AND state='completed' "
                                            'ORDER BY position', (batch_id,))]
    for job_id in jobs:
        if current < CHAPTER_LEVEL <= target and analysis_token is not None and 'analysis_requests' in tables:
            busy = db.execute("""SELECT 1 FROM analysis_requests WHERE job_id=? AND state='pending'
                UNION ALL SELECT 1 FROM analysis_runs WHERE job_id=? AND state IN ('queued','running','completed')""",
                              (job_id, job_id)).fetchone()
            if not busy:
                previous = db.execute('SELECT id FROM analysis_requests WHERE job_id=? ORDER BY created DESC LIMIT 1',
                                      (job_id,)).fetchone()
                register_source(db, job_id, analysis_token, parent=previous['id'] if previous else None)
        for level, table, token, add in ((SUMMARY_LEVEL, 'summary_runs', summary_token, register),
                                         (QUESTION_LEVEL, 'question_runs', question_token, register_questions)):
            if current < level <= target and token is not None and table in tables:
                busy = db.execute(f"SELECT 1 FROM {table} WHERE job_id=? AND state IN "
                                  "('pending','queued','running','completed')", (job_id,)).fetchone()
                if not busy:
                    add(db, job_id, token)
