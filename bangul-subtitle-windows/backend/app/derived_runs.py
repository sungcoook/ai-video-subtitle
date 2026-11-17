"""
derived_runs.py - 목차(Analyses)와 전체 요약(Summaries) 서비스가 똑같이 하는 "실행 관리"를 한 번만 구현한다.

전체 흐름에서의 위치:
  analysis_service.Analyses, summary_service.Summaries 가 RunService 를 상속한다.
  두 서비스는 자기 표(analysis_runs / summary_runs)의 실행 행을 Worker 스레드에서 하나씩 실행하고,
  API 스레드가 취소·일시중지한다. 그 뼈대(잠금·취소 신호·큐 알림·claim·일시중지·정리)가 여기 있다.
  무엇을 만들고 어떻게 저장하는지(요청 표 유무, 보류 사유, 결과 형식, 진단 로그)는 각 서비스에 남는다.

왜: 두 서비스가 같은 코드를 복사해 갖고 있어 한쪽만 고친 세부가 어긋났다(복구 때 phase 미복원,
    시작 전 실행의 저장 실패 미기록 등). 같은 규칙은 한 곳에서만 고치게 한다.

원칙:
  1. 스레드 사이에 공유되는 events·active·notified·paused 는 self.lock 안에서만 바꾼다.
  2. 일시중지·서버 종료로 끊긴 실행은 queued 로 되돌리고(다시 실행), 사용자 취소만 cancelled 다.
  3. 일시중지·초기화 중인 묶음(states.UNRUNNABLE_BATCH_STATES)의 실행은 시작하지 않는다.

의존: states.UNRUNNABLE_BATCH_STATES, stage_times
"""
import threading

from . import stage_times
from .states import BUSY_JOB_STATES, UNRUNNABLE_BATCH_STATES

# 실행 중 측정치 중 "이번 실행에서 늘어난 양"만 결과에 남길 항목(모델의 누적 측정치에서 실행 전 값을 뺀다).
METRIC_KEYS = ('calls', 'prompt_tokens', 'completion_tokens', 'generation_seconds', 'load_seconds')

# 자동으로 진행해도 되는 영상인지 거르는 SQL 조건(jobs j, batches b 를 JOIN 한 질의의 WHERE 에 붙인다).
#   - 초기화 중이거나 일시중지된 묶음, 휴지통의 묶음은 제외한다.
#   - 특정 영상(job_id)을 지정하지 않은 전체 스캔이면, 같은 묶음에서 아직 STT 중인 영상이 있을 때 미룬다
#     (한 영상씩 STT→목차→요약을 끝까지 하는 순서를 지키기 위해서다).
#   매개변수 순서: (job_id, job_id, job_id)
RUNNABLE_JOB = f"""
    b.state NOT IN {UNRUNNABLE_BATCH_STATES} AND b.history_deleted_at IS NULL
    AND (? IS NULL OR j.id=?)
    AND (? IS NOT NULL OR NOT EXISTS (SELECT 1 FROM jobs other WHERE other.batch_id=j.batch_id
                                      AND other.state IN {BUSY_JOB_STATES}))"""


def blocked_reason(requested_fingerprint, current_fingerprint, model_available):
    """요청을 지금 실행할 수 없는 공통 사유. 없으면 None.

    CONFIG_CHANGED - 요청 이후 모델·설정이 바뀌었다(사용자가 다시 요청해야 한다)
    MODEL_MISSING  - 로컬 모델 파일이 없다(파일이 생기면 유휴 재확인으로 진행한다)
    """
    if requested_fingerprint != current_fingerprint:
        return 'CONFIG_CHANGED'
    if not model_available:
        return 'MODEL_MISSING'
    return None


def metric_delta(model, before):
    """모델 누적 측정치에서 실행 전 값(before)을 뺀 사전. 측정치가 없는 대역 모델이면 빈 사전."""
    metrics = dict(getattr(model, 'metrics', {}))
    for key in METRIC_KEYS:
        if key in metrics:
            metrics[key] -= before.get(key, 0)
    return metrics


class RunService:
    """실행 행 하나씩을 Worker 에서 돌리는 서비스의 공통 뼈대.

    하위 클래스가 정하는 것:
        RUN_TABLE - 실행 행 표 이름('analysis_runs' / 'summary_runs')
        _submit(run_id) - 실행 ID 를 Worker 큐에 넣는다
        _update(run_id, **열) - 실행 중(running)인 행의 열만 바꾼다
    하위 클래스 __init__ 이 준비해야 하는 속성: store, worker, model. 그 뒤 _init_runs() 를 부른다.

    Attributes:
        lock:      실행 행을 바꾸는 동안 잡는 잠금(API 스레드와 Worker 스레드가 함께 쓴다)
        events:    실행 ID → 취소 신호(threading.Event)
        active:    지금 Worker 가 실행 중인 실행 ID
        notified:  이미 Worker 큐에 넣은 실행 ID(같은 실행을 두 번 넣지 않기 위해)
        paused:    일시중지로 끊은 실행 ID(cancelled 가 아니라 queued 로 되돌린다)
        stopping:  서버 종료 신호
    """

    RUN_TABLE = None

    def _init_runs(self):
        self.lock = threading.RLock()
        self.events = {}
        self.notified = set()
        self.paused = set()
        self.stopping = threading.Event()
        self.active = None

    def _submit(self, run_id):
        raise NotImplementedError

    # ---------------------------------------------------------------------------
    # 큐 알림·일시중지·종료 (API 스레드·Worker 스레드)
    # ---------------------------------------------------------------------------

    def _enqueue(self, run_ids):
        """새로 알릴 실행을 Worker 큐에 넣는다. 넣지 못한 실행은 notified 에서 빼 다음 recover 가 다시 알리게 한다."""
        for run_id in run_ids:
            try:
                self._submit(run_id)
            except Exception:
                with self.lock:
                    self.notified.discard(run_id)
                raise

    def pause(self, batch_id):
        """일시중지 요청(POST .../stop) 때 이 묶음 영상의 실행이 돌고 있으면 바로 멈춘다.

        호출: upload_routes.stop_batch (Store.request_stop 직후)
        왜: 생성 요청 하나가 수십 초 걸려 일시중지가 그만큼 늦었다. 취소처럼 llama-server 를 닫아 바로 끊되,
            실행은 cancelled 가 아니라 queued 로 되돌려(_resumable) 재시작 때 다시 실행한다.
        """
        with self.lock, self.store.connection() as db:
            run_id = self.active
            owned = run_id and db.execute(
                f'SELECT 1 FROM {self.RUN_TABLE} r JOIN jobs j ON j.id=r.job_id WHERE r.id=? AND j.batch_id=?',
                (run_id, batch_id)).fetchone()
            if not owned:
                return
            self.paused.add(run_id)
            self.events.setdefault(run_id, threading.Event()).set()
        self.model.close()

    def close(self):
        self.stopping.set()
        self.model.close()

    # ---------------------------------------------------------------------------
    # 실행 뼈대 (Worker 스레드에서만 호출)
    # ---------------------------------------------------------------------------

    def _claim(self, db, run_id):
        """실행할 수 있는 queued 행을 읽어 사전으로 돌려준다. 없으면 notified 에서 빼고 None.

        호출: execute (self.lock 과 BEGIN IMMEDIATE 안). running 으로 바꾸는 UPDATE 와 self.active 설정은
              호출자가 한다(UPDATE 가 실패하면 active 가 남지 않게 UPDATE 뒤에 세운다).
        주의: 일시중지·초기화 중인 묶음의 실행은 시작하지 않는다(recover 의 RUNNABLE_JOB 과 같은 기준).
              일시중지 직전에 큐에 들어간 실행이 처음부터 끝까지 도는 경합을 막는다.
        """
        row = db.execute(f"""SELECT r.* FROM {self.RUN_TABLE} r JOIN jobs j ON j.id=r.job_id
            JOIN batches b ON b.id=j.batch_id WHERE r.id=? AND r.state='queued'
            AND b.state NOT IN {UNRUNNABLE_BATCH_STATES}""", (run_id,)).fetchone()
        if row is None:
            self.notified.discard(run_id)
            return None
        return dict(row)

    def _checker(self, event):
        """긴 계산 사이사이에 불러 취소·서버 종료를 확인하는 함수를 돌려준다(끊겼으면 InterruptedError)."""
        def check():
            if self._halted(event):
                raise InterruptedError()
        return check

    def _halted(self, event):
        """취소·일시중지(event)나 서버 종료가 요청됐는가. 실행 중 예외가 '끊김'인지 '실패'인지 가른다."""
        return event.is_set() or self.stopping.is_set() or self.worker.stop_event.is_set()

    def _resumable(self, run_id):
        """끊긴 실행을 queued 로 되돌려야 하는가(일시중지·서버 종료). 아니면 사용자 취소다."""
        return run_id in self.paused or self.stopping.is_set() or self.worker.stop_event.is_set()

    def _interrupted(self, run_id, **cancelled):
        """취소·일시중지·서버 종료로 멈췄을 때: 일시중지·종료면 queued 로 되돌리고(다음에 이어 함), 사용자 취소면
        cancelled 로 닫는다. cancelled - 취소로 닫을 때만 더 적는 열(요약의 finished)."""
        if self._resumable(run_id):
            self._update(run_id, state='queued', phase='waiting_worker', error=None)
        else:
            self._update(run_id, state='cancelled', phase='cancelled', error=None, **cancelled)

    def _release(self, run_id, job_id):
        """실행이 끝났을 때(성공·실패·끊김 모두) 메모리 상태를 치우고 열린 단계 시간을 닫는다."""
        with self.lock:
            self.active = None
            self.events.pop(run_id, None)
            self.notified.discard(run_id)
            self.paused.discard(run_id)
        stage_times.close_safely(self.store, job_id)
