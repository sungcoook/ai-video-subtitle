"""
states.py - 묶음·영상·렌더·목차/요약 요청의 "상태 묶음"을 한곳에 둔다.

전체 흐름에서의 위치:
  상태 값 자체(문자열)는 DB 에 저장되고, 전이표는 store.Store docstring 에 있다. 여기에는
  "이 상태들 중 하나면 ~로 본다"는 묶음만 둔다. store, history, reset_jobs, worker, derived_runs,
  summary_service, batch_download 가 import 한다. 목차 서비스(analysis_service)는 직접 import 하지 않고
  상속한 derived_runs.RunService 를 거쳐 UNRUNNABLE_BATCH_STATES·BUSY_JOB_STATES 를 쓴다.
  upload_routes 는 STOP_IGNORED_BATCH_STATES 를 주석에서만 언급한다(실제 판정은 Store.request_stop).

왜: 같은 묶음이 모듈마다 복사되어 있어, 상태 하나를 더하면 여러 파일을 함께 고쳐야 했고
    하나를 빠뜨려도 오류 없이 동작이 어긋났다.

주의: 모든 묶음은 원소가 둘 이상인 tuple 이다. SQL 에 f'IN {묶음}' 으로 넣는 곳이 있어
      (history, derived_runs, batch_download, store),
      원소가 하나면 ('x',) 가 되어 SQL 문법 오류가 난다. 하나로 줄일 일이 생기면 그 SQL 을
      자리표시자(?) 방식으로 먼저 바꾼다.

의존: 없음
"""

# ---------------------------------------------------------------------------
# 묶음(batches.state)
# ---------------------------------------------------------------------------

# 처리 중이거나 차례를 기다리는 묶음. Worker 는 한 번에 한 묶음을 처리하고, 시작·재시작·재시도한 묶음은
# 막지 않고 queued_at 순서로 뒤에 세운다(store.waiting_batch_ids). store 가 쓴다.
ACTIVE_BATCH_STATES = ('running', 'stop_requested')
# 작업 초기화 중인 묶음. 저장·렌더·ZIP 을 막고, 상태 계산이 이 상태를 덮어쓰지 않는다. store·batch_download 가 쓴다.
RESETTING_BATCH_STATES = ('resetting', 'reset_failed')
# 일시중지(요청 포함)된 묶음. store 가 쓴다.
PAUSED_BATCH_STATES = ('stopped', 'stop_requested')
# 더 중지할 것이 없는 묶음. Store.request_stop 이 아무 일도 하지 않고 False 를 돌려준다.
STOP_IGNORED_BATCH_STATES = ('stopped', 'stop_requested', 'completed', 'partial', 'failed', 'interrupted')
# 목차·요약·문제를 실행하면 안 되는 묶음(초기화 중이거나 일시중지됨). derived_runs 의 SQL(목차·요약·문제
# 서비스의 recover·execute 가 함께 쓰는 조건)이 이 묶음의 실행을 건너뛴다.
UNRUNNABLE_BATCH_STATES = RESETTING_BATCH_STATES + PAUSED_BATCH_STATES
# 휴지통으로 옮길 수 없는 "진행 중" 묶음(history).
BUSY_BATCH_STATES = ACTIVE_BATCH_STATES + RESETTING_BATCH_STATES

# ---------------------------------------------------------------------------
# 영상(jobs.state)
# ---------------------------------------------------------------------------

# 일시중지(요청 포함)된 영상. Store.complete 가 결과를 저장하지 않고 JobStopped 를 던진다.
PAUSED_JOB_STATES = ('stop_requested', 'stopped')
# 아직 인식 중이거나 대기 중인 영상. store 가 복구(recover)·실패 기록·묶음 상태 계산에 쓴다.
UNFINISHED_JOB_STATES = ('queued', 'processing')
# 추론이 걸려 있어 기록 정리·초기화를 막는 영상. history·reset_jobs·derived_runs 가 쓴다.
BUSY_JOB_STATES = UNFINISHED_JOB_STATES + ('stop_requested',)

# ---------------------------------------------------------------------------
# 렌더(renders.state)
# ---------------------------------------------------------------------------

# 아직 끝나지 않은 렌더. 휴지통 이동(history)·작업 초기화(reset_jobs)를 막고, store 는 복구 때
# 이 상태의 렌더를 실패로 바꾸고 렌더 재요청 때 진행 중인지 판정한다.
BUSY_RENDER_STATES = ('queued', 'rendering')
# 같은 revision 으로 다시 렌더를 요청하면 새로 만들지 않고 돌려줄 렌더 상태(store, batch_download 의 MP4 재사용).
REUSABLE_RENDER_STATES = BUSY_RENDER_STATES + ('completed',)

# ---------------------------------------------------------------------------
# 목차·요약·문제(analysis_requests, analysis_runs, summary_runs, question_runs)
# ---------------------------------------------------------------------------

# 목차·요약·문제 요청 중 아직 끝나지 않은 상태. store·history·worker·summary_service 가 쓴다.
DERIVED_PENDING_STATES = ('pending', 'queued', 'running')
# 목차·요약·문제 테이블. 각 서비스가 처음 실행될 때 만들어지므로 없을 수도 있다.
# 그래서 store·history·worker 는 이 이름들을 돌며 표가 있는지 먼저 확인한 뒤 읽는다.
DERIVED_TABLES = ('analysis_requests', 'analysis_runs', 'summary_runs', 'question_runs')
