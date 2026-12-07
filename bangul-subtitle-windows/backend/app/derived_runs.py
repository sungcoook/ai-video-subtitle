"""
derived_runs.py - 목차(Analyses)·전체 요약(Summaries)·문제(Questions) 서비스가 똑같이 하는 "실행 관리"를 한 번만 구현한다.

전체 흐름에서의 위치:
  analysis_service.Analyses, summary_service.Summaries 가 RunService 를 상속한다.
  question_service.Questions 는 Summaries 를 상속하므로 같은 뼈대를 쓴다.
  각 서비스는 자기 표(analysis_runs / summary_runs / question_runs)의 실행 행을 Worker 스레드에서 하나씩 실행하고,
  API 스레드가 취소·일시중지한다. 그 뼈대(잠금·취소 신호·큐 알림·claim·일시중지·정리)가 여기 있다.
  무엇을 만들고 어떻게 저장하는지(요청 표 유무, 보류 사유, 결과 형식, 진단 로그)는 각 서비스에 남는다.
  실행 행의 state·phase 는 처리 현황·검토 화면의 목차·요약·문제 진행 표시로 나타난다.

실행 한 번의 흐름 (하위 클래스의 recover·execute 가 이 순서로 여기 함수를 부른다):
  recover  : RUNNABLE_JOB 조건으로 대기 행을 고르고 blocked_reason() 으로 보류 사유를 정한 뒤 _enqueue
  execute  : _claim(queued 행 읽기) → running 으로 UPDATE → _checker(event) 로 취소 확인 함수 준비
             → 모델 실행(사이사이 check()) → 결과 저장(metric_delta 로 이번 실행분 측정치)
             → 끊겼으면 _interrupted, 끝나면 언제나 _release
  API 스레드: pause(묶음 일시중지), 하위 클래스의 cancel(사용자 취소), close(서버 종료)

왜: 같은 규칙은 한 곳에서만 고치게 한다(사용자 지시 2026-11-12, ENGINEERING 8.6).
막는 결함: 두 서비스가 같은 코드를 복사해 갖고 있어 한쪽만 고친 세부가 어긋났다(복구 때 phase 미복원,
    시작 전 실행의 저장 실패 미기록 등).

원칙:
  1. 스레드 사이에 공유되는 events·active·notified·paused 는 self.lock 안에서만 바꾼다.
  2. 일시중지·서버 종료로 끊긴 실행은 queued 로 되돌리고(다시 실행), 사용자 취소만 cancelled 다.
  3. 일시중지·초기화 중인 묶음(states.UNRUNNABLE_BATCH_STATES)의 실행은 시작하지 않는다.
  4. 실행은 Worker 스레드 하나에서만 돈다. 그래서 active 는 서비스마다 많아야 하나다.

주요 공개 이름:
  RunService           공통 뼈대 클래스(pause·close 와 _ 로 시작하는 도우미)
  RUNNABLE_JOB         자동 진행 대상 영상을 거르는 SQL 조건 조각
  blocked_reason()     공통 보류 사유(CONFIG_CHANGED·MODEL_MISSING)
  metric_delta()       이번 실행에서 늘어난 모델 측정치

의존: states.UNRUNNABLE_BATCH_STATES·BUSY_JOB_STATES, stage_times.close_safely
      쓰는 곳: analysis_service, summary_service(question_service 는 Summaries 를 거쳐 쓴다)
"""
import threading   # 잠금(RLock)과 취소·종료 신호(Event)

from . import stage_times   # 실행이 끝날 때 영상의 열린 단계 시간을 닫는다(close_safely)
from .states import BUSY_JOB_STATES, UNRUNNABLE_BATCH_STATES   # 영상·묶음 상태 묶음(아래 SQL 조건에 들어간다)

# 실행 중 측정치 중 "이번 실행에서 늘어난 양"만 결과에 남길 항목(모델의 누적 측정치에서 실행 전 값을 뺀다).
#   calls(모델 호출 수)·prompt_tokens·completion_tokens(토큰 수)·generation_seconds·load_seconds(초).
#   모델 객체(LlamaTextModel.metrics)는 서버가 떠 있는 동안 계속 누적하므로, 실행마다 차이를 내야 그 실행의 값이 된다.
#   여기 없는 항목(threads·context_tokens·device·peak_rss_bytes 등)은 누적량이 아니라서 빼지 않고 그대로 둔다.
METRIC_KEYS = ('calls', 'prompt_tokens', 'completion_tokens', 'generation_seconds', 'load_seconds')

# 자동으로 진행해도 되는 영상인지 거르는 SQL 조건(jobs j, batches b 를 JOIN 한 질의의 WHERE 에 붙인다).
#   - 초기화 중이거나 일시중지된 묶음, 휴지통의 묶음은 제외한다.
#   - 특정 영상(job_id)을 지정하지 않은 전체 스캔이면, 같은 묶음에서 아직 STT 중인 영상이 있을 때 미룬다
#     (한 영상씩 STT→목차→요약을 끝까지 하는 순서를 지키기 위해서다).
#   매개변수 순서: (job_id, job_id, job_id)
#   세 ? 의 뜻(모두 같은 값을 넣는다. None 이면 전체 스캔, 값이 있으면 그 영상만):
#     (? IS NULL OR j.id=?)          전체 스캔이면 모든 영상, 아니면 그 영상 하나
#     (? IS NOT NULL OR NOT EXISTS…) 영상을 지정했으면 "STT 중인 다른 영상" 조건을 건너뛴다
#   UNRUNNABLE_BATCH_STATES·BUSY_JOB_STATES 는 파이썬 튜플이라 f-string 에 넣으면 SQL 의 ('a', 'b') 목록이 된다.
#     펼친 모양: b.state NOT IN ('resetting', 'reset_failed', 'stopped', 'stop_requested') …
#                other.state IN ('queued', 'processing', 'stop_requested')
#   쓰는 곳: Analyses.recover, Summaries.recover(문제 포함). 실행 직전의 _claim 은 묶음 상태 조건만 다시 본다.
RUNNABLE_JOB = f"""
    b.state NOT IN {UNRUNNABLE_BATCH_STATES} AND b.history_deleted_at IS NULL
    AND (? IS NULL OR j.id=?)
    AND (? IS NOT NULL OR NOT EXISTS (SELECT 1 FROM jobs other WHERE other.batch_id=j.batch_id
                                      AND other.state IN {BUSY_JOB_STATES}))"""


def blocked_reason(requested_fingerprint, current_fingerprint, model_available):
    """요청을 지금 실행할 수 없는 공통 사유. 없으면 None.

    CONFIG_CHANGED - 요청 이후 모델·설정이 바뀌었다(사용자가 다시 요청해야 한다)
    MODEL_MISSING  - 로컬 모델 파일이 없다(파일이 생기면 유휴 재확인으로 진행한다)

    호출: Analyses.recover, Summaries.recover (대기 중인 요청·실행마다)
    입력: requested_fingerprint - 요청할 때 기록한 설정 지문(config_fingerprint 열)
          current_fingerprint   - 지금 모델·설정으로 계산한 지문
          model_available       - 로컬 모델 파일이 있는가(bool)
    출력: 'CONFIG_CHANGED' | 'MODEL_MISSING' | None. 표의 blocked_reason 열에 그대로 저장된다.
    주의: 두 사유가 함께 해당하면 CONFIG_CHANGED 가 먼저다(다른 설정의 요청은 모델이 생겨도 실행하지 않는다).
          각 서비스는 이 밖의 사유를 더 가질 수 있다(요약의 CHAPTERS_REQUIRED 등).
    """
    if requested_fingerprint != current_fingerprint:
        return 'CONFIG_CHANGED'
    if not model_available:
        return 'MODEL_MISSING'
    return None


def metric_delta(model, before):
    """모델 누적 측정치에서 실행 전 값(before)을 뺀 사전. 측정치가 없는 대역 모델이면 빈 사전.

    호출: 목차·요약(문제) 서비스가 실행을 마치고 결과를 저장할 때.
    입력: model  - 텍스트 모델 객체. metrics 속성(dict)이 없을 수 있다(테스트용 가짜 모델)
          before - 실행을 시작할 때 떠 둔 model.metrics 의 복사본
    출력: 새 dict. METRIC_KEYS 항목은 (지금 값 - before 값), 나머지 항목은 지금 값 그대로.
          model.metrics 자체는 바꾸지 않는다.
    """
    # dict(...) 로 복사한 뒤 빼므로 모델의 누적값은 그대로 남는다(다음 실행의 before 가 된다).
    metrics = dict(getattr(model, 'metrics', {}))
    for key in METRIC_KEYS:
        if key in metrics:
            metrics[key] -= before.get(key, 0)
    return metrics


class RunService:
    """실행 행 하나씩을 Worker 에서 돌리는 서비스의 공통 뼈대.

    하위 클래스가 정하는 것:
        RUN_TABLE - 실행 행 표 이름('analysis_runs' / 'summary_runs' / 'question_runs')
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

    실행 행의 상태(state 열)와 이 클래스가 하는 전이:
        queued ──(_claim 뒤 하위 클래스가 UPDATE)──▶ running
        running ──(_interrupted, 일시중지·서버 종료)──▶ queued   (phase='waiting_worker', 다음에 다시 실행)
        running ──(_interrupted, 사용자 취소)────────▶ cancelled (phase='cancelled')
        완료·실패로 닫는 것은 하위 클래스가 한다.
    스레드: pause·close 는 API 스레드(또는 종료 경로)에서, _claim·_checker·_interrupted·_release 는
            Worker 스레드에서 불린다. _enqueue 는 recover 를 부르는 쪽 스레드에서 돈다.
    주의: 이 클래스에는 __init__ 이 없다. 하위 클래스가 _init_runs() 를 부르지 않으면 lock 등이 없어 AttributeError 가 난다.
    """

    # 실행 행 표 이름. SQL 에 f-string 으로 들어가므로 하위 클래스의 고정 문자열만 쓴다(외부 입력 금지).
    RUN_TABLE = None

    def _init_runs(self):
        """메모리 상태를 빈 값으로 만든다. 하위 클래스 __init__ 이 한 번 부른다.

        lock 은 RLock 이다. 같은 스레드가 잠금을 쥔 채 이 잠금을 다시 잡는 함수를 불러도 스스로 막히지 않는다
        (하위 클래스의 request·recover·cancel·execute 가 `with self.lock, self.store.connection()` 으로 잡는다).
        주의: 이 값들은 메모리에만 있다. 서버를 다시 켜면 비고, DB 의 queued 행은 recover 가 다시 큐에 넣는다.
        """
        self.lock = threading.RLock()
        self.events = {}
        self.notified = set()
        self.paused = set()
        self.stopping = threading.Event()
        self.active = None

    def _submit(self, run_id):
        """실행 ID 하나를 Worker 큐에 넣는다. 하위 클래스가 반드시 구현한다(worker.submit_analysis 등)."""
        raise NotImplementedError

    # ---------------------------------------------------------------------------
    # 큐 알림·일시중지·종료 (API 스레드·Worker 스레드)
    # ---------------------------------------------------------------------------

    def _enqueue(self, run_ids):
        """새로 알릴 실행을 Worker 큐에 넣는다. 넣지 못한 실행은 notified 에서 빼 다음 recover 가 다시 알리게 한다.

        호출: Analyses.recover, Summaries.recover (notified 에 이미 넣어 둔 실행 ID 목록을 넘긴다)
        입력: run_ids - 실행 ID 목록(순서대로 큐에 들어간다)
        실패: _submit 의 예외는 그대로 올라간다. 실패한 실행과 그 뒤의 아직 넣지 않은 실행을 모두 notified 에서 뺀다
              (큐에 없는데 notified 에 남으면 서버를 다시 켤 때까지 다시 알리지 않는다).
        """
        for index, run_id in enumerate(run_ids):
            try:
                self._submit(run_id)
            except Exception:
                with self.lock:
                    self.notified.difference_update(run_ids[index:])
                raise

    def pause(self, batch_id):
        """일시중지 요청(POST .../stop) 때 이 묶음 영상의 실행이 돌고 있으면 바로 멈춘다.

        호출: upload_routes.stop_batch (Store.request_stop 직후)
        왜: 생성 요청 하나가 수십 초 걸려 일시중지가 그만큼 늦었다. 취소처럼 llama-server 를 닫아 바로 끊되,
            실행은 cancelled 가 아니라 queued 로 되돌려(_resumable) 재시작 때 다시 실행한다.
        입력: batch_id - 일시중지한 묶음 ID
        출력: 없음. 지금 실행 중인 것이 없거나 다른 묶음의 실행이면 아무것도 하지 않는다.
        부작용: paused 에 실행 ID 추가, 그 실행의 취소 신호(events) 켜기, self.model.close().
                DB 행은 여기서 바꾸지 않는다. Worker 스레드의 execute 가 끊김을 알아채고 _interrupted 로 되돌린다.
        주의: 대기 중(queued)인 실행은 건드리지 않는다. 묶음이 stopped·stop_requested 이면 _claim 이 시작하지 않는다.
              model.close() 는 잠금을 놓은 뒤에 부른다(닫는 동안 다른 스레드를 막지 않는다).
              목차와 요약이 모델 객체 하나를 함께 쓰면 어느 쪽 pause 든 같은 모델을 닫는다.
        """
        with self.lock, self.store.connection() as db:
            # 실행 중인 실행이 이 묶음의 영상 것인지 실행 표와 jobs 를 이어서 확인한다.
            run_id = self.active
            owned = run_id and db.execute(
                f'SELECT 1 FROM {self.RUN_TABLE} r JOIN jobs j ON j.id=r.job_id WHERE r.id=? AND j.batch_id=?',
                (run_id, batch_id)).fetchone()
            if not owned:
                return
            # paused 표시가 먼저다. Worker 스레드가 끊김을 보고 _resumable 을 물을 때 이미 들어 있어야 queued 로 간다.
            self.paused.add(run_id)
            self.events.setdefault(run_id, threading.Event()).set()
        self.model.close()

    def close(self):
        """서버 종료. 종료 신호를 켜고 모델을 닫는다.

        호출: Worker.close (목차·요약·문제 서비스를 거꾸로 돌며 부른다)
        부작용: stopping 이 켜지면 실행 중인 실행의 check() 가 InterruptedError 를 내고, _resumable 이 참이 되어
                그 실행은 queued 로 돌아간다(다음 서버 시작의 recover 가 다시 큐에 넣는다).
        """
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
        입력: db - 호출자가 연 연결(쓰기 트랜잭션 안), run_id - Worker 큐에서 꺼낸 실행 ID
        출력: 실행 행의 모든 열을 담은 dict, 또는 None.
        None 인 경우: 행이 없음, state 가 queued 가 아님(그사이 취소됐거나 이미 처리됨),
              묶음이 UNRUNNABLE_BATCH_STATES. 이때 notified 에서 빼 두므로, 묶음이 다시 실행 가능해지면
              다음 recover 가 그 queued 행을 다시 큐에 넣는다.
        """
        # 질의: 실행 표 r → jobs j → batches b 를 이어, "queued 이고 묶음이 실행 가능한" 행 하나를 읽는다.
        row = db.execute(f"""SELECT r.* FROM {self.RUN_TABLE} r JOIN jobs j ON j.id=r.job_id
            JOIN batches b ON b.id=j.batch_id WHERE r.id=? AND r.state='queued'
            AND b.state NOT IN {UNRUNNABLE_BATCH_STATES}""", (run_id,)).fetchone()
        if row is None:
            self.notified.discard(run_id)
            return None
        return dict(row)

    def _checker(self, event):
        """긴 계산 사이사이에 불러 취소·서버 종료를 확인하는 함수를 돌려준다(끊겼으면 InterruptedError).

        호출: execute 가 실행을 시작할 때 한 번 만들고, 생성 단계 함수들에 check 인자로 넘긴다.
        입력: event - 이 실행의 취소 신호(self.events[run_id])
        출력: 인자 없는 함수 check(). 끊기지 않았으면 아무 일도 하지 않고 돌아온다.
        주의: 확인은 check() 를 부르는 순간에만 일어난다. 모델 응답을 기다리는 동안에는 pause·cancel·close 가
              모델을 닫아(연결 오류) 끊고, 그 예외가 끊김인지는 _halted 로 가린다.
        """
        def check():
            if self._halted(event):
                raise InterruptedError()
        return check

    def _halted(self, event):
        """취소·일시중지(event)나 서버 종료가 요청됐는가. 실행 중 예외가 '끊김'인지 '실패'인지 가른다.

        세 신호 중 하나라도 켜져 있으면 True:
          event                  사용자 취소(cancel) 또는 일시중지(pause)가 켠 이 실행의 신호
          self.stopping          이 서비스의 close()
          self.worker.stop_event Worker 의 종료 신호(Worker.stop)
        호출: _checker 의 check(), execute 의 except 절(모델을 닫아서 난 예외를 실패로 기록하지 않기 위해).
        """
        return event.is_set() or self.stopping.is_set() or self.worker.stop_event.is_set()

    def _resumable(self, run_id):
        """끊긴 실행을 queued 로 되돌려야 하는가(일시중지·서버 종료). 아니면 사용자 취소다.

        _halted 와의 차이: _halted 는 "끊겼는가"만 답하고, 이 함수는 끊긴 이유를 가른다.
        event 는 취소와 일시중지가 함께 쓰므로 event 만으로는 둘을 구분할 수 없다. 그래서 paused 집합을 본다.
        """
        return run_id in self.paused or self.stopping.is_set() or self.worker.stop_event.is_set()

    def _interrupted(self, run_id, **cancelled):
        """취소·일시중지·서버 종료로 멈췄을 때: 일시중지·종료면 queued 로 되돌리고(다음에 이어 함), 사용자 취소면
        cancelled 로 닫는다. cancelled - 취소로 닫을 때만 더 적는 열(요약의 finished).

        호출: 하위 클래스 execute 의 except 절(InterruptedError, 또는 _halted 가 참인 다른 예외).
        부작용: _update 로 실행 행의 state·phase·error 를 바꾼다. _update 는 state='running' 인 행만 바꾸므로,
                cancel 이 이미 cancelled 로 바꿔 둔 행에는 아무 일도 일어나지 않는다.
        주의: 이 함수는 state·phase·error(와 cancelled 로 받은 열)만 바꾼다. 다른 열은 그대로 둔다.
        """
        if self._resumable(run_id):
            self._update(run_id, state='queued', phase='waiting_worker', error=None)
        else:
            self._update(run_id, state='cancelled', phase='cancelled', error=None, **cancelled)

    def _release(self, run_id, job_id):
        """실행이 끝났을 때(성공·실패·끊김 모두) 메모리 상태를 치우고 열린 단계 시간을 닫는다.

        호출: 하위 클래스 execute 의 finally.
        입력: run_id - 끝난 실행 ID, job_id - 그 실행의 영상 ID(단계 시간 기록용)
        부작용: active 비움, 그 실행의 events·notified·paused 항목 제거, stage_times.close_safely(영상의 열린 단계 닫기).
        주의: notified 에서 빼야 queued 로 되돌아간 실행을 다음 recover 가 다시 큐에 넣을 수 있다.
              close_safely 는 실패해도 로그만 남기므로 이 함수는 예외를 내지 않는다(잠금 밖에서 부른다).
        """
        with self.lock:
            self.active = None
            self.events.pop(run_id, None)
            self.notified.discard(run_id)
            self.paused.discard(run_id)
        stage_times.close_safely(self.store, job_id)
