"""
store_schema.py - 자막 작업 DB(workspace.sqlite3)의 테이블·트리거와 추가형 마이그레이션.

전체 흐름에서의 위치:
  Store.__init__ 이 연결을 열자마자 migrate(db) 를 부른다(서버 시작·테스트마다 한 번).
  목차·요약·문제 테이블(analysis_requests, analysis_runs, summary_runs, question_runs)은 여기가 아니라
  각 서비스의 생성자가 만든다: analysis_requests 는 analysis_schema.ensure_request_schema,
  analysis_runs 는 analysis_service.Analyses, summary_runs 는 summary_service.Summaries, question_runs 는
  그 하위 클래스 question_service.Questions 다. Store 만 만든 DB 에는 이 네 표가 없다
  (그래서 store·history·worker·reset_jobs 는 table_names 로 있는지 먼저 본다).

원칙:
  1. 추가만 한다. 테이블·열·트리거를 지우거나 의미를 바꾸지 않는다(기존 사용자 DB 보호).
  2. 인식 원본은 고칠 수 없다.
       - segments.original_text 수정 금지(original_immutable)
       - recognition_originals 수정 금지(recognition_immutable)
       - recognition_originals 삭제 금지(recognition_no_delete). 단 하나의 예외는
         reset_intents 에 그 묶음의 'deleting' 기록이 있는 "승인된 작업 초기화" 트랜잭션이다.
  3. SCHEMA 가 만드는 무조건 삭제 금지 트리거(옛 DB 에 남아 있는 것도 같다)는 BEGIN IMMEDIATE 안에서
     예외가 있는 새 트리거로 바꾼다. 금지를 잠깐이라도 전역으로 끄지 않는다.

테이블 (요약):
  batches                작업 묶음 하나(함께 등록해 차례로 처리하는 영상들). state 는 Store docstring 의 전이표
  jobs                   영상 하나. revision 은 사용자 저장 횟수(0 = 인식 직후)
  job_stage_times        영상의 단계별 소요 시간(stage_times.py). 영상 행을 지우면 함께 지워진다(ON DELETE CASCADE)
  segments               인식 직후 자막 줄. original_text 는 불변, saved_text 는 텍스트 저장본
  revisions              저장할 때마다의 자막 전체 스냅숏(JSON). 구조 편집 결과도 여기 있다
  renders                자막 입힌 MP4 렌더 작업
  inference_checkpoints  일시중지·재시작용 음성 인식 체크포인트(checkpoints.py)
  reset_intents          작업 초기화 진행 기록(reset_jobs.py). 중간에 죽어도 다시 이어 간다
  recognition_originals  음성 인식 원본 결과 JSON(분할 전). 원본 비교의 기준
  결과 단위는 영상 하나다. 묶음 전체를 합친 결과를 담는 표는 없다.

열 (SCHEMA 의 순서. 시각은 UNIX 초 REAL, 길이·위치는 초 REAL):
  batches   id(uuid4 hex) · created · model(시작 때 정한다. draft 는 NULL) · state
            + ADDED_COLUMNS 의 열(생성 범위·분할 설정·queued_at·휴지통 시각)
  jobs      id · batch_id · name(올린 파일 이름) · relative_path(폴더 업로드의 상대 경로)
            · path(서버에 저장한 파일의 절대 경로) · digest(원본 SHA256 hex) · position(묶음 안 처리·표시 순서, 0 부터)
            · state · model · duration(영상 길이) · processed(인식한 위치) · progress(0~1)
            · error(화면에 보일 문구) · started · finished · revision
            + ADDED_COLUMNS 의 열(분할 설정과 결과 표시)
  job_stage_times  job_id · stage(단계 이름) · seconds(쌓인 초) · started(열린 구간의 시작 시각 또는 NULL)
                   기본 키 (job_id, stage)
  segments  id · job_id · sequence(1 부터, 영상 안에서 유일) · start · end · original_text · saved_text
  revisions job_id · revision(1 부터) · created · content(자막 줄 목록 JSON). 기본 키 (job_id, revision)
  renders   id · job_id · revision(어느 저장본으로 만들었는지) · state · path(완성된 MP4) · error · created
  inference_checkpoints  job_id(영상당 한 행) · content(JSON) · digest(content 의 SHA256 hex)
  reset_intents  batch_id · state(moving → deleting → purging → done) · content(삭제 계획 JSON) · error
                 batches 를 참조하는 외래 키가 없다(초기화가 끝나면 batches 행이 지워져도 이 행은 남는다).
  recognition_originals  job_id(영상당 한 행) · content(인식 결과 JSON)

주요 공개 이름:
  SCHEMA                         처음 만드는 DB 의 테이블·트리거 SQL
  RESET_AWARE_NO_DELETE_TRIGGER  작업 초기화만 예외로 두는 삭제 금지 트리거 SQL
  ADDED_COLUMNS                  나중에 추가한 열(테스트가 SCHEMA 와 함께 import 한다: test_db_safety)
  table_names(db)                지금 있는 표 이름 집합
  migrate(db)                    스키마 생성과 옛 DB 올리기

의존: 표준 라이브러리 sqlite3 연결(Row factory 필요). 이 파일은 다른 앱 모듈을 import 하지 않는다.
      쓰는 곳: store(migrate·table_names), history·worker·reset_jobs(table_names)
"""

# 처음 만드는 DB 의 테이블·트리거. IF NOT EXISTS 라서 기존 DB 에는 아무 일도 하지 않는다.
# (문자열 안은 SQL 코드라 주석을 넣지 않는다. 표·열의 뜻은 모듈 설명의 '테이블'·'열' 을 본다.)
#   - PRAGMA journal_mode=WAL: 쓰는 연결이 있어도 다른 연결이 읽을 수 있다. 쓰기는 한 번에 한 연결뿐이라
#     Store 의 쓰기 메서드는 BEGIN IMMEDIATE 로 차례를 기다린다. 이 설정은 DB 파일에 남는다.
#   - REFERENCES: Store.connection 이 연결마다 foreign_keys 를 켜므로 실제로 검사된다. 영상(jobs)을 지우려면
#     그 영상의 segments·revisions·renders·inference_checkpoints·recognition_originals 를 먼저 지워야 한다
#     (job_stage_times 만 ON DELETE CASCADE 로 함께 지워진다).
#   - UNIQUE(job_id, sequence): 한 영상 안에서 자막 줄 번호가 겹치지 않는다.
#   - 트리거 세 개(모두 RAISE(ABORT) 로 그 문장을 취소하고 sqlite3.IntegrityError 를 낸다):
#       original_immutable    segments.original_text 를 바꾸는 UPDATE 를 막는다(saved_text 만 바꾸는 UPDATE 는 통과)
#       recognition_immutable recognition_originals 의 모든 UPDATE 를 막는다
#       recognition_no_delete recognition_originals 의 모든 DELETE 를 막는다. migrate 가 곧바로 아래의
#                             RESET_AWARE_NO_DELETE_TRIGGER 로 바꾼다.
#   - 테스트(test_db_safety)가 이 이름을 import 한다.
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
# WHEN 절: 지우려는 원본(OLD.job_id)의 영상이 속한 묶음에 state='deleting' 인 reset_intents 행이 없으면
#          삭제를 막는다. 있으면 트리거 본문이 실행되지 않아 삭제가 통과한다.
# 'deleting' 은 reset_jobs 가 DB 행을 지우는 한 트랜잭션 안에서만 켜고, 같은 트랜잭션에서 'purging' 으로 넘긴다.
# 그래서 다른 연결에는 'deleting' 이 커밋된 상태로 보이지 않고, 예외는 그 묶음의 영상에만 적용된다.
# 이름은 SCHEMA 의 트리거와 같다(recognition_no_delete). migrate 가 옛것을 DROP 한 뒤 이것을 만든다.
# 판별: migrate 는 트리거 SQL 에 'reset_intents' 라는 글자가 있는지로 새 트리거인지 가린다.
RESET_AWARE_NO_DELETE_TRIGGER = """CREATE TRIGGER recognition_no_delete BEFORE DELETE ON recognition_originals
                    WHEN NOT EXISTS (SELECT 1 FROM reset_intents r JOIN jobs j ON j.batch_id=r.batch_id
                                     WHERE j.id=OLD.job_id AND r.state='deleting')
                    BEGIN SELECT RAISE(ABORT,'recognition original is immutable'); END"""

# 나중에 추가한 열. 옛 DB 에 없으면 ALTER TABLE ... ADD COLUMN 으로 붙인다.
# 기존 원본·저장본·revision 은 그대로이고, 옛 영상은 자동 분할('auto')로 읽힌다.
# 모양: {표 이름: {열 이름: 열 정의(타입과 기본값)}}. migrate 가 이 값을 그대로 ALTER TABLE 문에 이어 붙인다.
# 규칙: SQLite 의 ADD COLUMN 은 NOT NULL 열에 기본값이 있어야 한다. 그래서 여기 열은 NULL 허용이거나 DEFAULT 가 있다.
#       열을 더할 때는 이 사전에만 넣는다. SCHEMA 의 CREATE TABLE 은 고치지 않는다(새 DB 도 이 경로로 열이 생긴다).
#       한번 넣은 열의 이름·정의는 바꾸지 않는다(이미 올라간 사용자 DB 와 어긋난다).
# 값의 뜻:
#   batches.history_deleted_at  NULL 이면 일반 목록, 값(UNIX 초)이 있으면 휴지통에 있는 묶음이다
#   batches.interval_seconds · jobs.interval_seconds  NULL 이 아니면 '시간 간격' 분할이다(읽을 때 mode 를 'time' 으로 본다)
#   batches.segmentation_mode · jobs.segmentation_mode  분할 방식. Store.start 가 묶음과 영상에 같은 값을 쓴다
#   batches.subtitles_only · skip_summary · make_questions  생성 범위(0/1). 셋 다 0 이면 자막·목차·요약까지다
#   batches.queued_at  Store.start·restart, 그리고 끝난 묶음에 대한 retry 가 쓰는 시각. Worker 의 묶음 처리 순서다
#   jobs.segmentation_timing  Store.complete 가 쓴다. 분할하지 못해 원구간을 유지하면 'auto-original' 처럼 '-original' 로 끝난다
#   jobs.segmentation_note    Store.complete 가 쓴다. 안내할 것이 없으면 NULL 이다
# 테스트(test_db_safety)가 이 이름을 import 해 옛 DB 올리기를 검사한다.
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
    """지금 DB 에 있는 표 이름 집합. 목차·요약·문제 표는 각 서비스의 생성자가 만들기 전에는 없다.

    호출: store(_derived_pending·change_output_stage), history, worker, reset_jobs - 없는 표에 질의하지 않기 위해
    입력: db - row_factory 가 sqlite3.Row 인 연결(row['name'] 으로 읽는다). 호출자의 트랜잭션 안에서 읽기만 한다.
    출력: set[str]. sqlite_master 에서 type='table' 인 이름이다(인덱스·트리거는 빠진다).
    """
    return {row['name'] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def migrate(db):
    """테이블·트리거를 만들고, 옛 DB 를 지금 모양으로 올린다. 여러 번 불러도 안전하다.

    입력: db - Store.connection() 이 연 연결(row_factory=sqlite3.Row)
    주의: executescript 는 열린 트랜잭션을 먼저 커밋한다. 트리거 교체만 BEGIN IMMEDIATE 로 감싸,
          DROP 과 CREATE 사이에 다른 연결이 원본을 지우는 틈이 없게 한다.

    호출: Store.__init__ (서버 시작 때와 테스트의 Store 생성마다 한 번)
    출력: 없음. 커밋은 호출자의 `with` 블록(Store.connection)이 끝날 때 된다.
    여러 번 불러도 안전한 이유: 1 은 IF NOT EXISTS, 2 는 이미 새 트리거면 건너뛰고, 3 은 없는 열만 더한다.
    실패: sqlite3 예외가 그대로 올라가 Store 생성이 실패한다(서버가 시작되지 않는다). 2 의 DROP·CREATE 는
          한 트랜잭션이라 중간에 실패하면 옛 트리거가 그대로 남는다.
    하지 않는 일: 표·열·트리거를 지우거나 이름·뜻을 바꾸지 않는다. 기존 행의 값도 고치지 않는다
          (옛 값은 Store._with_model_metadata 처럼 읽는 쪽에서 지금 값으로 바꿔 읽는다).
    """
    # ── 1. 테이블·트리거 생성 ──
    # 새 DB: 표 9개와 트리거 3개가 생긴다. 기존 DB: 그사이 새로 추가된 표만 생긴다.
    db.executescript(SCHEMA)

    # ── 2. 삭제 금지 트리거를 초기화 예외가 있는 것으로 교체 ──
    # 1 이 만든(또는 옛 DB 에 있던) 무조건 금지 트리거를 RESET_AWARE_NO_DELETE_TRIGGER 로 바꾼다.
    # 새 DB 도 이 단계를 한 번 거친다. 이미 바뀐 DB 는 SQL 에 'reset_intents' 가 있어 건너뛴다.
    # BEGIN IMMEDIATE 로 쓰기 잠금을 먼저 잡으므로 DROP 과 CREATE 사이에 다른 연결이 쓰지 못한다.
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
