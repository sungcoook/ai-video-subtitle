"""
workflow_status.py - 영상마다 "자막 → 목차 → 요약 → 문제" 전체 처리가 어디까지 왔는지 읽기만 해서 계산한다.

전체 흐름에서의 위치:
  Worker.progress_snapshot → snapshot() → GET /api/batches/{id} 와 SSE(.../events) 응답의
  jobs[*].workflow_state/phase/error/finished·stage_times, workflow_completed/failed
  → 처리 현황 화면(frontend/progress-status.js)의 영상별 상태와 완료 건수.

원칙:
  1. 자막 준비 여부는 여전히 jobs.state=completed 가 기준이다. 이 모듈은 DB 에 쓰지 않는다.
  2. 영상의 '완료'는 현재 저장 버전의 목차와 요약이 모두 성공했을 때만 센다
     (docs/WORKFLOW_STATUS_20261029.md). 생성 범위를 줄인 묶음은 예외다: subtitles_only 는 자막 완료,
     skip_summary 는 목차 완료가 곧 영상 완료다(요약 단계를 계산하지 않는다).
     make_questions(문제 생성까지) 묶음은 문제 단계까지 끝나야 완료다.
  3. 목차·요약 결과는 다음이 다르면 stale(갱신 필요)이다.
       - 결과를 만든 자막과 지금 자막의 구성(줄 ID·시각·빈 줄)이 다르다. 문구만 고친 저장은 그대로 둔다
       - 모델·설정 지문(fingerprint)이 지금 모델과 다르다
       - 요약이 기준으로 삼은 목차(chapter_hash)가 지금 목차와 다르다

phase 이름 (화면이 단계 문구를 고르는 값):
  chapter_waiting / chapter_boundaries / chapter_titles / chapter_<stale|failed|cancelled|blocked>
  chapter_titles_<failed|cancelled> (제목 단계 이후 실패), summary_waiting / summary_generation /
  summary_<stale|failed|cancelled|blocked> / summary_stale(목차가 바뀜),
  question_waiting / question_generation / question_<stale|failed|cancelled|blocked> / question_stale(목차가 바뀜)

주의: tests/test_video_workflow.py 가 'backend.app.workflow_status.snapshot' 을 patch 한다.
      Worker 는 호출 시점에 지연 import 로 이 이름을 찾는다.

의존: analysis_topics(fingerprint·SIGNAL_PROGRESS), summary_generation.fingerprint, question_generation.fingerprint,
      summary_context.chapter_digest, analysis_schema.layout_matches, stage_times(read·CHAPTER_TITLE_PHASES)
  이 파일을 쓰는 모듈: worker(progress_snapshot 안에서 지연 import)
"""
import json   # 완료된 실행의 result JSON 읽기

from .analysis_schema import layout_matches   # 실행을 만든 자막과 지금 자막의 구성(줄 ID·시각)이 같은지
from . import stage_times                      # 단계별 소요 시간 읽기, 목차 phase 중 '제목 단계' 묶음
# 목차 경계 계산이 끝났을 때의 진행률, 지금 목차 모델·설정의 지문
from .analysis_topics import SIGNAL_PROGRESS, fingerprint as chapter_fingerprint
from .summary_context import chapter_digest    # 목차 해시(요약·문제가 기준으로 삼은 목차와 비교)
from .summary_generation import fingerprint as summary_fingerprint     # 지금 요약 모델·설정의 지문
from .question_generation import fingerprint as question_fingerprint   # 지금 문제 생성 모델·설정의 지문

# 목차 진행률이 이 값 이상이면 경계 계산을 마치고 제목 생성 단계에 들어간 것이다.
CHAPTER_TITLES_PROGRESS = SIGNAL_PROGRESS   # analysis_topics.analyze 가 경계 체크포인트를 저장할 때 기록하는 값
# 진행 중이 아니라 "기다리는" 상태로 묶어 보여 줄 상태.
WAITING_STATES = ('pending', 'queued', 'unavailable')
# 단계 상태 → 화면 phase 로 그대로 이어 붙이는 상태.
SETTLED_STATES = WAITING_STATES + ('stale', 'failed', 'cancelled', 'blocked')
# 단계 상태 → 영상 workflow_state 이름.
WORKFLOW_STATE_NAMES = {'running': 'processing', 'pending': 'queued'}


# ---------------------------------------------------------------------------
# 공개 함수
# ---------------------------------------------------------------------------

def snapshot(store, batch, analyses, summaries, questions=None):
    """묶음 상세(batch)의 영상마다 workflow_* 필드를 붙여 새 사전으로 돌려준다.

    호출: Worker.progress_snapshot(GET /api/batches/{id}·SSE 응답을 만들 때)
    입력: store - Store(연결을 연다), batch - Store.batch() 결과,
          analyses·summaries·questions - 서비스(없으면 None → 그 단계 생략). .model 로 지문을 계산한다.
    출력: {**batch, 'jobs': [..workflow_state/phase/error/finished, stage_times..],
           'workflow_completed': 수, 'workflow_failed': 수}
    주의: 'BEGIN' 으로 모든 영상을 한 시점의 스냅숏으로 읽는다. 쓰지 않는다. batch 원본은 고치지 않고 새 사전을 만든다.
          목차 실행 표에는 finished 를 읽지 않으므로, 목차까지만 만드는 묶음의 workflow_finished 는 None 이다.
    """
    chapter_token = chapter_fingerprint(analyses.model) if analyses else None
    summary_token = summary_fingerprint(summaries.model) if summaries else None
    question_token = question_fingerprint(questions.model) if questions else None
    # 범위가 요구하는 단계 수(목차·요약·문제). 서비스가 하나라도 없으면 '완료'로 셀 수 없다.
    expected = 1 if batch.get('skip_summary') else 3 if batch.get('make_questions') else 2
    jobs = []
    with store.connection() as db:
        db.execute('BEGIN')
        for job in batch['jobs']:
            # ── 1. 목차·요약·문제 단계 상태(각 표의 최신 revision 실행 한 행씩) ──
            stages = []
            chapters = None
            if analyses:
                run = db.execute('''SELECT state,phase,source_revision,config_fingerprint,error,progress,result,
                    (SELECT source_snapshot FROM analysis_requests WHERE id=r.request_id) AS source_snapshot
                    FROM analysis_runs r WHERE job_id=? ORDER BY analysis_revision DESC LIMIT 1''',
                                 (job['id'],)).fetchone()
                pending = db.execute("SELECT blocked_reason FROM analysis_requests WHERE job_id=? "
                                     "AND state='pending' ORDER BY created DESC LIMIT 1",
                                     (job['id'],)).fetchone()
                stages.append(stage(run, pending, fresh(db, job, run), chapter_token, 'chapter'))
                if run and run['state'] == 'completed':
                    chapters = json.loads(run['result']).get('chapters')
            derived = []
            if summaries and not batch.get('skip_summary'):
                derived.append(('summary', 'summary_runs', 'summary_revision', summary_token))
            if questions and batch.get('make_questions'):
                derived.append(('question', 'question_runs', 'question_revision', question_token))
            for kind, table, revision, token in derived:
                run = db.execute(f'''SELECT state,phase,source_revision,config_fingerprint,error,blocked_reason,finished,
                    result,source_snapshot FROM {table} WHERE job_id=? ORDER BY {revision} DESC LIMIT 1''',
                                 (job['id'],)).fetchone()
                stages.append(stage(run, None, fresh(db, job, run), token, kind))
                if run and stages[-1]['state'] == 'completed':
                    # 요약·문제는 만들 때 본 목차의 해시를 저장한다. 목차가 바뀌었으면 함께 갱신 필요다.
                    binding = json.loads(run['result']).get('diagnostics', {}).get('chapter_hash')
                    if not chapters or binding != chapter_digest(chapters):
                        stages[-1].update(state='stale', phase=kind + '_stale')

            # ── 2. 영상 전체 상태: 자막이 끝났으면 아직 안 끝난 첫 단계를 보여 준다 ──
            state, phase, error = job['state'], job.get('processing_phase'), job.get('error')
            finished = None
            if job['state'] == 'completed' and batch.get('subtitles_only'):
                # 자막만 생성하는 묶음은 목차·요약을 만들지 않으므로 자막 완료가 곧 영상 완료다.
                state, phase = 'completed', 'completed'
                finished = job.get('finished')
            elif job['state'] == 'completed':
                active = next((item for item in stages if item['state'] == 'running'), None)
                unfinished = active or next((item for item in stages if item['state'] != 'completed'), None)
                if unfinished:
                    state = WORKFLOW_STATE_NAMES.get(unfinished['state'], unfinished['state'])
                    phase, error = unfinished['phase'], unfinished['error']
                elif len(stages) == expected:
                    # 목차까지만 만드는 묶음은 목차 단계 하나, 문제까지 만드는 묶음은 세 단계가 끝나면 완료다.
                    state, phase = 'completed', 'completed'
                    finished = stages[-1]['finished']
                else:
                    # 목차·요약·문제 서비스 중 필요한 것이 없으면 '완료'로 셀 수 없다.
                    state, phase = 'unavailable', 'chapter_waiting'
            jobs.append({**job, 'workflow_state': state, 'workflow_phase': phase,
                         'workflow_error': error, 'workflow_finished': finished,
                         'stage_times': stage_times.read(db, job['id'])})
    return {**batch, 'jobs': jobs,
            'workflow_completed': sum(job['workflow_state'] == 'completed' for job in jobs),
            'workflow_failed': sum(job['workflow_state'] == 'failed' for job in jobs)}


def fresh(db, job, run):
    """run 을 만든 자막이 지금 자막과 구성이 같은가(문구만 고친 저장은 참). run 이 없으면 False.

    호출: snapshot(단계마다). run 에는 source_revision·source_snapshot 열이 있어야 한다.
    """
    return bool(run) and layout_matches(db, job['id'], run['source_revision'], run['source_snapshot'])


def stage(run, pending, fresh, token, kind):
    """목차·요약·문제 중 한 단계의 화면 상태를 계산한다.

    호출: snapshot(단계마다)
    입력: run - 최신 실행 행(없으면 None), pending - 대기 중 목차 요청 행(요약·문제는 None),
          fresh - run 이 지금 자막 구성에 맞는가(fresh()), token - 지금 모델의 설정 지문, kind - 'chapter'·'summary'·'question'
    출력: {'state', 'phase', 'error', 'finished'}. finished 는 요약·문제 실행의 끝난 시각이고 목차는 언제나 None 이다.
    blocked_reason 은 요약·문제 실행 행에만 있다(목차의 보류는 pending 요청 행의 blocked_reason 으로 본다).
    """
    state, phase, error, finished = 'unavailable', kind + '_waiting', None, None
    # ── 1. 실행 기록이 있으면 그 상태에서 출발한다 ──
    if run:
        state, phase, error = run['state'], run['phase'], run['error']
        finished = run['finished'] if kind != 'chapter' else None
        if state == 'completed' and (not fresh or run['config_fingerprint'] != token):
            state = 'stale'
        if 'blocked_reason' in run.keys() and run['blocked_reason']:
            state = 'blocked'
    # ── 2. 대기 중 요청이 있으면 그것이 우선한다(모델 없음 = blocked). phase 는 3단계가 정한다 ──
    if pending is not None:
        state = 'blocked' if pending['blocked_reason'] else 'pending'
    # ── 3. 상태별 phase 이름 ──
    if state in SETTLED_STATES:
        suffix = 'waiting' if state in WAITING_STATES else state
        phase = kind + '_' + suffix
        if (kind == 'chapter' and state in ('failed', 'cancelled') and run
                and run['progress'] >= CHAPTER_TITLES_PROGRESS):
            phase = 'chapter_titles_' + state
    elif state == 'running':
        if kind != 'chapter':
            phase = kind + '_generation'
        elif phase in stage_times.CHAPTER_TITLE_PHASES:
            phase = 'chapter_titles'
        else:
            phase = 'chapter_boundaries'
    return dict(state=state, phase=phase, error=error, finished=finished)
