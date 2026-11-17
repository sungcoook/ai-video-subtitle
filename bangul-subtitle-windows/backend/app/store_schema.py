"""
store_schema.py - 자막 작업 DB(workspace.sqlite3)의 테이블·트리거와 추가형 마이그레이션.

전체 흐름에서의 위치:
  Store.__init__ 이 연결을 열자마자 migrate(db) 를 부른다(서버 시작·테스트마다 한 번).
  목차·요약 테이블(analysis_requests, analysis_runs, summary_runs)은 여기가 아니라
  각 서비스(analysis_service, summary_service)가 처음 실행될 때 만든다.

원칙:
  1. 추가만 한다. 테이블·열·트리거를 지우거나 의미를 바꾸지 않는다(기존 사용자 DB 보호).
  2. 인식 원본은 고칠 수 없다.
       - segments.original_text 수정 금지(original_immutable)
       - recognition_originals 수정 금지(recognition_immutable)
       - recognition_originals 삭제 금지(recognition_no_delete). 단 하나의 예외는
         reset_intents 에 그 묶음의 'deleting' 기록이 있는 "승인된 작업 초기화" 트랜잭션이다.
  3. 옛 DB 의 무조건 삭제 금지 트리거는 BEGIN IMMEDIATE 안에서 예외가 있는 새 트리거로 바꾼다.
     금지를 잠깐이라도 전역으로 끄지 않는다.

테이블 (요약):
  batches                작업 묶음 하나(폴더 업로드 한 번). state 는 Store docstring 의 전이표
  jobs                   영상 하나. revision 은 사용자 저장 횟수(0 = 인식 직후)
  segments               인식 직후 자막 줄. original_text 는 불변, saved_text 는 텍스트 저장본
  revisions              저장할 때마다의 자막 전체 스냅숏(JSON). 구조 편집 결과도 여기 있다
  renders                자막 입힌 MP4 렌더 작업
  inference_checkpoints  일시중지·재시작용 음성 인식 체크포인트(checkpoints.py)
  reset_intents          작업 초기화 진행 기록(reset_jobs.py). 중간에 죽어도 다시 이어 간다
  recognition_originals  음성 인식 원본 결과 JSON(분할 전). 원본 비교의 기준

의존: 표준 라이브러리 sqlite3 연결(Row factory 필요)
"""

# 처음 만드는 DB 의 테이블·트리거. IF NOT EXISTS 라서 기존 DB 에는 아무 일도 하지 않는다.
SCHEMA = '''
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS batches (
  id TEXT PRIMARY KEY, created REAL NOT NULL, model TEXT, state TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY, batch_id TEXT NOT NULL REFERENCES batches(id), name TEXT NOT NULL,
  relative_path TEXT NOT NULL, path TEXT NOT NULL, digest TEXT NOT NULL,
  position INTEGER NOT NULL, state TEXT NOT NULL, model TEXT, duration REAL NOT NULL,
  processed REAL NOT NULL DEFAULT 0, progress REAL NOT NULL DEFAULT 0,
  error TEXT, started REAL, finished REAL, revision INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS job_stage_times (
  job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE, stage TEXT NOT NULL,
  seconds REAL NOT NULL DEFAULT 0, started REAL, PRIMARY KEY(job_id, stage));
CREATE TABLE IF NOT EXISTS segments (
  id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id), sequence INTEGER NOT NULL,
  start REAL NOT NULL, end REAL NOT NULL, original_text TEXT NOT NULL, saved_text TEXT NOT NULL,
  UNIQUE(job_id, sequence));
CREATE TABLE IF NOT EXISTS revisions (
  job_id TEXT NOT NULL REFERENCES jobs(id), revision INTEGER NOT NULL,
  created REAL NOT NULL, content TEXT NOT NULL, PRIMARY KEY(job_id, revision));
CREATE TABLE IF NOT EXISTS renders (
  id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id), revision INTEGER NOT NULL,
  state TEXT NOT NULL, path TEXT, error TEXT, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS inference_checkpoints (
  job_id TEXT PRIMARY KEY REFERENCES jobs(id), content TEXT NOT NULL, digest TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reset_intents (
  batch_id TEXT PRIMARY KEY, state TEXT NOT NULL, content TEXT NOT NULL, error TEXT);
CREATE TRIGGER IF NOT EXISTS original_immutable BEFORE UPDATE OF original_text ON segments
  BEGIN SELECT RAISE(ABORT, 'original text is immutable'); END;
CREATE TABLE IF NOT EXISTS recognition_originals (
  job_id TEXT PRIMARY KEY REFERENCES jobs(id), content TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS recognition_immutable BEFORE UPDATE ON recognition_originals
  BEGIN SELECT RAISE(ABORT, 'recognition original is immutable'); END;
CREATE TRIGGER IF NOT EXISTS recognition_no_delete BEFORE DELETE ON recognition_originals
  BEGIN SELECT RAISE(ABORT, 'recognition original is immutable'); END;
'''

# 승인된 작업 초기화(reset_intents.state='deleting')일 때만 인식 원본 삭제를 허용하는 트리거.
RESET_AWARE_NO_DELETE_TRIGGER = """CREATE TRIGGER recognition_no_delete BEFORE DELETE ON recognition_originals
                    WHEN NOT EXISTS (SELECT 1 FROM reset_intents r JOIN jobs j ON j.batch_id=r.batch_id
                                     WHERE j.id=OLD.job_id AND r.state='deleting')
                    BEGIN SELECT RAISE(ABORT,'recognition original is immutable'); END"""

# 나중에 추가한 열. 옛 DB 에 없으면 ALTER TABLE ... ADD COLUMN 으로 붙인다.
# 기존 원본·저장본·revision 은 그대로이고, 옛 영상은 자동 분할('auto')로 읽힌다.
ADDED_COLUMNS = {
    'batches': {
        'history_deleted_at': 'REAL',                       # 휴지통으로 옮긴 시각(history.py)
        'interval_seconds':   'REAL',                       # '시간 간격' 분할의 간격(초)
        'segmentation_mode':  "TEXT NOT NULL DEFAULT 'auto'",
        'subtitles_only':     'INTEGER NOT NULL DEFAULT 0',  # 1 이면 자막만 생성하고 목차·요약을 만들지 않는다
        'queued_at':          'REAL',                       # 시작·재시작을 누른 시각(작업 대기열 순서)
        'skip_summary':       'INTEGER NOT NULL DEFAULT 0',  # 1 이면 자막·목차까지만 만들고 전체 요약을 만들지 않는다
        'make_questions':     'INTEGER NOT NULL DEFAULT 0',  # 1 이면 전체 요약 다음에 목차별 문제까지 만든다
    },
    'jobs': {
        'interval_seconds':    'REAL',
        'segmentation_timing': "TEXT NOT NULL DEFAULT 'original'",  # 분할 결과가 어디서 왔는지
        'segmentation_mode':   "TEXT NOT NULL DEFAULT 'auto'",
        'segmentation_note':   'TEXT',                               # 화면에 보일 분할 안내
    },
}


def table_names(db):
    """지금 DB 에 있는 표 이름 집합. 목차·요약·문제 표는 서비스가 처음 실행될 때 생겨 없을 수 있다."""
    return {row['name'] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def migrate(db):
    """테이블·트리거를 만들고, 옛 DB 를 지금 모양으로 올린다. 여러 번 불러도 안전하다.

    입력: db - Store.connection() 이 연 연결(row_factory=sqlite3.Row)
    주의: executescript 는 열린 트랜잭션을 먼저 커밋한다. 트리거 교체만 BEGIN IMMEDIATE 로 감싸,
          DROP 과 CREATE 사이에 다른 연결이 원본을 지우는 틈이 없게 한다.
    """
    # ── 1. 테이블·트리거 생성 ──
    db.executescript(SCHEMA)

    # ── 2. 삭제 금지 트리거를 초기화 예외가 있는 것으로 교체 ──
    trigger = db.execute("SELECT sql FROM sqlite_master WHERE type='trigger' "
                         "AND name='recognition_no_delete'").fetchone()
    if 'reset_intents' not in trigger['sql']:
        db.execute('BEGIN IMMEDIATE')
        db.execute('DROP TRIGGER recognition_no_delete')
        db.execute(RESET_AWARE_NO_DELETE_TRIGGER)

    # ── 3. 추가 열 ──
    for table, additions in ADDED_COLUMNS.items():
        columns = {row['name'] for row in db.execute(f'PRAGMA table_info({table})')}
        for name, definition in additions.items():
            if name not in columns:
                db.execute(f'ALTER TABLE {table} ADD COLUMN {name} {definition}')
