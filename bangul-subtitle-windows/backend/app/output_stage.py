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
"""
import time

# 화면 슬라이더 단계(1~4)와 StartBody.output_stage 값
SUBTITLES_LEVEL = 1
CHAPTER_LEVEL = 2
SUMMARY_LEVEL = 3
QUESTION_LEVEL = 4
OUTPUT_STAGE_LEVELS = {'subtitles': SUBTITLES_LEVEL, 'chapters': CHAPTER_LEVEL, 'summary': SUMMARY_LEVEL,
                       'questions': QUESTION_LEVEL}

# 빠지는 단계를 이미 시작한 영상이 있는지. 시작 전 행이라도 진행 기록이 있으면 일시중지로 멈춘 실행이다.
# analysis_runs·summary_runs·question_runs 의 checkpoint 기본값은 '{}' 이다.
_CHAPTER_STARTED = """SELECT 1 FROM analysis_runs r JOIN jobs j ON j.id=r.job_id WHERE j.batch_id=?
    AND (r.state IN ('running','completed') OR (r.state='queued' AND (r.checkpoint<>'{}' OR r.progress>0))) LIMIT 1"""
_SUMMARY_STARTED = """SELECT 1 FROM summary_runs s JOIN jobs j ON j.id=s.job_id WHERE j.batch_id=?
    AND (s.state IN ('running','completed') OR (s.state IN ('pending','queued') AND s.checkpoint<>'{}')) LIMIT 1"""
_QUESTION_STARTED = _SUMMARY_STARTED.replace('summary_runs', 'question_runs')
_BATCH_JOBS = 'SELECT id FROM jobs WHERE batch_id=?'


def level_of(batch):
    """batches 행의 범위 열 → 단계(1~4)."""
    if batch['subtitles_only']:
        return 1
    if batch['make_questions']:
        return QUESTION_LEVEL
    return CHAPTER_LEVEL if batch['skip_summary'] else SUMMARY_LEVEL


def refuse_started(db, batch_id, current, target, tables):
    """줄이기에서 빠지는 단계를 시작한 영상이 있으면 그 단계 이름을, 없으면 None 을 돌려준다."""
    if target < QUESTION_LEVEL <= current and 'question_runs' in tables:
        if db.execute(_QUESTION_STARTED, (batch_id,)).fetchone():
            return '문제 생성'
    if target < SUMMARY_LEVEL <= current and 'summary_runs' in tables:
        if db.execute(_SUMMARY_STARTED, (batch_id,)).fetchone():
            return '내용 요약'
    if target < CHAPTER_LEVEL <= current and 'analysis_runs' in tables:
        if db.execute(_CHAPTER_STARTED, (batch_id,)).fetchone():
            return '목차 구성'
    return None


def cancel_unstarted(db, batch_id, current, target, tables):
    """줄이기: 빠지는 단계의 시작 전 요청(목차 pending·queued, 요약·문제 pending·queued)을 cancelled 로 바꾼다.

    호출: Store.change_output_stage(refuse_started 가 통과한 뒤라 바꾸는 queued 실행에 진행 기록이 없다),
          reset_jobs(작업 초기화: 진행 기록이 있어도 묶음째 지우므로 모두 취소한다).
    주의: Worker 큐에 이미 들어간 실행 ID 는 execute 가 state='queued' 를 확인하므로 실행되지 않는다.
    """
    for level, table in ((QUESTION_LEVEL, 'question_runs'), (SUMMARY_LEVEL, 'summary_runs')):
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
        if current < SUMMARY_LEVEL <= target and summary_token is not None and 'summary_runs' in tables:
            busy = db.execute("SELECT 1 FROM summary_runs WHERE job_id=? AND state IN "
                              "('pending','queued','running','completed')", (job_id,)).fetchone()
            if not busy:
                register(db, job_id, summary_token)
        if current < QUESTION_LEVEL <= target and question_token is not None and 'question_runs' in tables:
            busy = db.execute("SELECT 1 FROM question_runs WHERE job_id=? AND state IN "
                              "('pending','queued','running','completed')", (job_id,)).fetchone()
            if not busy:
                register_questions(db, job_id, question_token)
