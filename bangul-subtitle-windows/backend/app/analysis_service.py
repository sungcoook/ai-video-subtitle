"""
analysis_service.py - 영상별 목차 생성 요청을 저장하고, 단일 Worker 스레드에서 실행·취소·복구한다.

전체 흐름에서의 위치:
  1. 음성 인식이 끝나 자막이 저장되는 그 트랜잭션 안에서 Store.complete → analysis_requests.register_source
     가 "목차 요청(pending)"을 남긴다(store.analysis_registration 이 그 훅이다).
  2. Worker 가 영상 하나의 STT 를 마치면 _finish_video → Analyses.recover(job_id, enqueue=False) 로
     요청을 실행 행(analysis_runs, queued)으로 바꾸고 바로 execute() 를 부른다.
  3. execute() → analysis_topics.analyze (Harrier 창 신호 → Qwen anchor 목차·제목·소제목·요약) → analysis_compat.assemble 로 결과 검증
     → analysis_runs.result 에 저장. 화면은 analysis_status.current() 로 읽는다.
  사용자가 "목차 생성/갱신"을 누르면 POST /api/videos/{id}/analysis → request() 가 새 요청을 남긴다.

  그 밖에 요청이 생기는 곳: output_stage(일시중지 중 생성 범위를 목차 이상으로 올릴 때)도 register_source 를 부른다.

두 테이블의 역할:
  analysis_requests - "이 자막(고정 입력)·이 설정으로 만들어 달라"는 요청. 자막 전체를 source_snapshot 에 담는다.
                      STT 저장 트랜잭션 안에서 순수 SQL 로만 남길 수 있게 실행과 분리했다.
  analysis_runs     - 요청 하나를 실제로 돌린 실행. 진행률·단계(phase)·체크포인트·결과·오류를 가진다.
                      요청 하나에 실행은 하나뿐이다(analysis_run_request UNIQUE 색인).

상태 전이:
  analysis_requests: pending ──(recover: 실행 행 생성)──> materialized
                     pending ──(다른 입력의 새 요청·취소·생성 범위 축소)──> cancelled
                     materialized ──(cancel: 그 실행이 queued·running 일 때)──> cancelled
  analysis_runs:     queued → running → completed | failed | cancelled
                     running ──(서버 종료·일시중지 중단)──> queued  (다음 실행 때 체크포인트부터 이어 한다)
  실행 phase(화면 단계): waiting_worker → chunking → embedding → loading → chapters → validating → completed
                         (끝 상태에 따라 failed·cancelled). chunking 뒤의 이름은 analysis_topics.analyze 가 알린다.

핵심 원칙:
  1. 실행(execute)은 Worker 스레드 하나에서만 돈다. API 스레드는 요청·취소·상태 조회만 한다.
  2. 영상 하나에 queued·running 실행은 많아야 하나다(recover 가 있으면 새 실행을 만들지 않는다).
  3. 결과는 요청에 고정한 입력과 설정 지문이 실행 시작·저장 시점 모두에서 그대로일 때만 저장한다.
  4. 실행 행은 state='running' 조건으로만 고친다(_update). 취소된 행을 늦게 끝난 실행이 덮어쓰지 않는다.
  5. 결과 단위는 영상 한 개다. 폴더(묶음) 전체를 합친 목차는 없다.

주요 공개 함수(Analyses):
  status(job_id)   - 화면용 목차 상태            request(job_id) - 사용자 요청 등록
  recover(...)     - 대기 요청 → 실행 행, 큐 알림  cancel(job_id)  - 요청·실행 취소
  execute(run_id)  - 실행 하나 처리(Worker 전용)  storage_failed(run_id) - 상태 저장 실패 기록
  pause(batch_id)·close() 는 RunService(derived_runs)에 있다.

같은 구조를 요약(summary_service.Summaries)도 쓴다. 차이점은 그 파일 머리 설명에 적었다.

의존:
    analysis_schema   - 고정 입력(snapshot) 검증과 해시
    analysis_requests - register_source (요청 행 기록)
    analysis_topics   - analyze, fingerprint, PIPELINE_V2
    analysis_compat   - assemble (결과 조립·검증)
    analysis_status   - current (화면 상태), stored_json
    derived_runs      - RunService(잠금·취소 신호·claim·일시중지), RUNNABLE_JOB, blocked_reason, metric_delta
    stage_times       - 단계별 소요 시간 기록(chapter·titles, 새 실행 때 summary 까지 초기화)
    analysis_model    - LlamaTextModel (model_factory 를 주지 않았을 때의 기본 모델)
    history           - ensure_job_visible (없는 영상 404, 휴지통 영상 410), errors - DomainError
  이 파일을 쓰는 모듈: main(생성·서버 시작 때 recover), worker(execute·recover·status·storage_failed·close·model),
    analysis_routes(status·request·cancel·model), upload_routes(pause), analysis_overview(status·model),
    batch_download(model), workflow_status(model)
"""
# 표준 라이브러리: json(체크포인트·인식 원본 읽기), threading(취소 신호 Event), time(created 시각), uuid(실행 ID)
import json
import threading
import time
import uuid

from . import stage_times   # 영상별 단계 소요 시간(enter·reset·chapter_stage)
from .analysis_compat import assemble   # 생성 결과에 실행 정보를 붙이고 schema v5 로 검증한다
from .analysis_model import LlamaTextModel   # 기본 텍스트 모델(llama-server 소유, Harrier 임베딩 포함)
from .analysis_requests import register_source   # 요청 행(analysis_requests) INSERT
from .analysis_schema import SourceContractError, ensure_request_schema, snapshot_hash, validate_source   # 고정 입력 계약
from .analysis_status import current, stored_json   # 화면용 목차 상태, 저장 JSON 형식
from .analysis_topics import PIPELINE_V2, analyze, fingerprint   # 파이프라인 이름, 목차 생성 본체, 설정 지문
from .derived_runs import RUNNABLE_JOB, RunService, blocked_reason, metric_delta   # 목차·요약·문제 공통 실행 뼈대
from .errors import DomainError   # 화면 문구를 그대로 보여 주는 오류
from .history import ensure_job_visible   # 없는 영상 404·휴지통 묶음의 영상 410

class Analyses(RunService):
    """영상별 목차 서비스. main.build_services(lifespan 안)가 하나 만들어 app.state.analyses 와 worker.analyses 에 둔다.

    Attributes:
        model: 제목을 만드는 LlamaTextModel(Qwen). Harrier 임베딩도 model.embedding 으로 가진다.
        잠금·취소 신호·큐 알림 상태(lock·events·active·notified·paused·stopping)는 RunService 설명 참고.
        store: Store(DB 연결을 내준다), settings: 앱 설정, worker: 실행을 큐에 넣을 Worker
        auto_enabled: True 면 STT 가 끝날 때 목차 요청을 자동으로 남긴다(Store.analysis_registration 훅 설치).
                      False 면 사용자가 요청한 것만 만든다.

    스레드: status·request·cancel·pause 는 API 스레드, execute·storage_failed 는 Worker 스레드,
            recover 는 양쪽에서 불린다. 공유 상태는 self.lock(RLock) 안에서만 바꾼다.
    주의: tests 가 model_factory 로 대역 모델을 넣는다. 대역 모델은 identity·readiness() 를 가져야 한다.
    """

    # RunService 가 claim·pause 질의에서 쓰는 실행 행 테이블 이름.
    RUN_TABLE = 'analysis_runs'

    def __init__(self, store, settings, worker, model_factory=None, auto_enabled=True):
        """테이블을 준비하고, 지난 실행에서 끊긴 running 행을 queued 로 되돌린다.

        입력: model_factory - settings 를 받아 모델을 돌려주는 함수. None 이면 LlamaTextModel(settings)
        부작용: analysis_runs·analysis_requests 생성(없을 때), 빠진 열 추가, running → queued 복구,
                store.analysis_registration 훅 설치(auto_enabled 일 때).
        주의: 여기서는 모델을 띄우지 않는다(객체만 만든다). 큐에 넣는 일도 하지 않는다. 서버 시작 뒤
              main 이 recover() 를 불러야 대기 중인 실행이 Worker 큐에 들어간다.
        """
        self.store, self.settings, self.worker = store, settings, worker
        self.model = model_factory(settings) if model_factory else LlamaTextModel(settings)
        self.auto_enabled = auto_enabled
        self._init_runs()
        # analysis_runs 열의 뜻:
        #   id                 - 실행 ID(uuid4 hex). 결과의 analysis_id 이고 Worker 큐에 들어가는 값이다
        #   analysis_revision  - 영상 안에서 1 부터 늘어나는 실행 순번. (job_id, analysis_revision) 은 UNIQUE
        #   source_revision    - 입력으로 쓴 자막 revision
        #   input_hash         - analysis_schema.source_hash (자막 ID·시각·문구)
        #   pipeline           - 만든 파이프라인 이름(PIPELINE_V2). 이름이 다른 옛 결과는 화면에서 '갱신 필요'가 된다
        #   identity           - 모델 신원 JSON(stored_json). 저장된 문자열을 그대로 비교한다
        #   state              - queued / running / completed / failed / cancelled
        #   progress           - 0~1. analyze 의 save 콜백이 올리고 완료 때 1 이 된다
        #   checkpoint         - analyze 가 단계마다 저장하는 상태 JSON. 끊긴 실행이 여기서 이어 한다
        #   result             - 완료 결과 JSON(schema v5, analysis_compat.assemble). 수정 모드 저장이 이 값을 고친다
        #   error              - 화면에 그대로 보여 줄 문구(없으면 NULL)
        #   created            - 실행 행을 만든 시각(time.time(), 초)
        # 색인 analysis_job_state 는 "이 영상에 queued·running 실행이 있는가" 질의를 위한 것이다.
        with store.connection() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS analysis_runs (
                  id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                  analysis_revision INTEGER NOT NULL, source_revision INTEGER NOT NULL,
                  input_hash TEXT NOT NULL, pipeline TEXT NOT NULL, identity TEXT NOT NULL,
                  state TEXT NOT NULL, progress REAL NOT NULL DEFAULT 0,
                  checkpoint TEXT NOT NULL DEFAULT '{}', result TEXT, error TEXT, created REAL NOT NULL,
                  UNIQUE(job_id, analysis_revision));
                CREATE INDEX IF NOT EXISTS analysis_job_state ON analysis_runs(job_id,state);
            ''')
            ensure_request_schema(db)
            # 추가 전용 마이그레이션: 예전 DB에 없던 열만 더한다.
            #   request_id         - 이 실행을 만든 analysis_requests 행. 아래 UNIQUE 색인으로 요청당 실행 하나를 보장한다
            #   config_fingerprint - 실행을 만들 때의 analysis_topics.fingerprint(모델·설정 지문)
            #   phase              - 화면 단계 이름. 기본 'waiting_worker'(큐에서 기다리는 중)
            #   error_code         - 기계용 오류 코드(예: ANALYSIS_FAILED·STORAGE_FAILED·검증 코드)
            # 주의: 열 정의는 f-string 으로 SQL 에 들어간다. 사용자 입력이 아니라 아래 고정 사전에서만 온다.
            columns = {row['name'] for row in db.execute('PRAGMA table_info(analysis_runs)')}
            additions = dict(request_id='TEXT REFERENCES analysis_requests(id)', config_fingerprint='TEXT',
                             phase="TEXT NOT NULL DEFAULT 'waiting_worker'", error_code='TEXT')
            for name, definition in additions.items():
                if name not in columns:
                    db.execute(f'ALTER TABLE analysis_runs ADD COLUMN {name} {definition}')
            db.execute('CREATE UNIQUE INDEX IF NOT EXISTS analysis_run_request ON analysis_runs(request_id)')
            # 서버가 실행 도중 꺼졌다면 그 실행은 다시 대기열로 돌린다(체크포인트부터 이어 한다).
            # phase 도 되돌려야 화면이 대기 중인 실행을 '제목 생성 중'으로 보이지 않는다(phase 열을 더한 뒤라야 한다).
            db.execute("UPDATE analysis_runs SET state='queued',phase='waiting_worker' WHERE state='running'")
        if self.auto_enabled:
            # Store.complete 가 STT 결과를 저장하는 트랜잭션 안에서 이 지문으로 목차 요청을 남긴다.
            self.store.analysis_registration = lambda: fingerprint(self.model)

    # ---------------------------------------------------------------------------
    # 조회
    # ---------------------------------------------------------------------------

    def readiness(self):
        """모델 파일이 준비됐는지. 화면의 "모델 준비 필요" 안내와 요청 차단(MODEL_MISSING)에 쓴다.

        출력: model.readiness() 의 사전({'available', 'reason', ...}). 임베딩(Harrier) 항목이 있고 그것이
              준비되지 않았으면 전체 available 을 False 로, reason 을 임베딩 쪽 사유로 바꾼다.
        왜: 목차는 텍스트 모델과 임베딩 모델이 둘 다 있어야 만든다. 하나만 없어도 실행을 보류해야 한다.
        호출: status(응답의 resource), recover(실행 보류 판단).
        """
        resource = self.model.readiness()
        # 'embedding' 키가 없는 모델(대역 모델 등)은 텍스트 모델의 준비 상태만 본다.
        if 'embedding' in resource and not resource['embedding']['available']:
            return {**resource, 'available': False, 'reason': resource['embedding']['reason']}
        return resource

    def status(self, job_id):
        """GET /api/videos/{id}/analysis 응답. 목차 상태 + 모델 준비 상태.

        출력: analysis_status.current 의 사전에 'resource'(readiness 결과)를 더한 것.
        호출: analysis_routes.status, request·cancel 의 반환값, Worker._finish_video(이 영상에서 기다릴지 판단),
              analysis_overview.save(저장 뒤 최신 상태).
        실패: 영상이 없으면 404 DomainError(current 가 던진다).
        """
        with self.store.connection() as db:
            # BEGIN 은 읽기 일관성용이다. current 안의 layout_matches → capture_source 가 트랜잭션을 요구한다.
            db.execute('BEGIN')
            value = current(db, job_id, identity=self.model.identity, config_fingerprint=fingerprint(self.model))
        return {**value, 'resource': self.readiness()}

    # ---------------------------------------------------------------------------
    # 요청과 복구
    # ---------------------------------------------------------------------------

    def request(self, job_id):
        """사용자의 "목차 생성/갱신" 요청. 지금 저장된 자막으로 새 요청을 남기고 실행을 시도한다.

        - 같은 자막·설정의 실행이 이미 진행 중이거나 완료됐으면 새로 만들지 않는다.
        - 다른 자막으로 실행 중이면 409(ACTIVE_SOURCE_CONFLICT): 먼저 취소해야 한다.
        - 아직 실행 전인 옛 요청(pending)은 새 요청으로 대체(cancelled)한다.

        호출: analysis_routes.generate (POST /api/videos/{id}/analysis).
        출력: status(job_id) 와 같은 모양의 사전.
        부작용: analysis_requests 행 추가·취소, recover() 로 실행 행 생성과 Worker 큐 알림.
        실패: Worker 가 새 작업을 받지 못하는 상태(ensure_available), 영상이 없거나 휴지통(ensure_job_visible),
              자막을 고정 입력으로 읽지 못함(store_source), 409 ACTIVE_SOURCE_CONFLICT.
        주의: 모델 파일이 없어도 요청은 남는다. 그 요청은 recover 가 MODEL_MISSING 으로 보류한다.
        """
        self.worker.ensure_available()
        with self.lock, self.store.connection() as db:
            # BEGIN IMMEDIATE: 읽고 판단한 뒤 쓰는 동안 다른 연결의 쓰기가 끼지 못하게 쓰기 잠금을 먼저 잡는다.
            db.execute('BEGIN IMMEDIATE')
            ensure_job_visible(db, job_id)
            source = self.store_source(db, job_id)
            config = fingerprint(self.model)
            # 1) 이미 큐에 있거나 실행 중인 실행이 있는 경우: 같은 자막 revision·설정이면 그 상태를 그대로 돌려주고,
            #    다르면 409 다(실행 중인 것을 조용히 버리지 않고 사용자가 먼저 취소하게 한다).
            active = db.execute("SELECT * FROM analysis_runs WHERE job_id=? AND state IN ('queued','running')",
                                (job_id,)).fetchone()
            if active:
                if active['source_revision'] != source.source_revision or active['config_fingerprint'] != config:
                    self.conflict()
                return current(db, job_id, identity=self.model.identity, config_fingerprint=config)

            # 2) 이 영상의 가장 최근 요청(상태와 무관)과 비교해 새 요청이 필요한지 정한다.
            #    parent  - 새 요청의 부모로 적을 요청 ID
            #    waiting - 같은 입력의 요청이 이미 pending 으로 기다리는 중(새 행을 만들지 않는다)
            previous = db.execute('SELECT * FROM analysis_requests WHERE job_id=? ORDER BY created DESC LIMIT 1',
                                  (job_id,)).fetchone()
            parent, waiting = None, False
            if previous:
                # same_input: 고정 입력 전체(영상·자막·인식 원본)와 설정 지문이 모두 같다.
                same_input = previous['snapshot_hash'] == snapshot_hash(source) and previous['config_fingerprint'] == config
                # 2-a) 다른 입력으로 기다리던 옛 요청은 실행될 일이 없게 취소한다.
                if previous['state'] == 'pending' and not same_input:
                    db.execute("UPDATE analysis_requests SET state='cancelled' WHERE id=?", (previous['id'],))
                # 2-b) 같은 입력으로 이미 완료된 실행이 있으면 다시 만들지 않고 지금 상태를 돌려준다.
                #      (실패·취소로 끝난 실행이면 아래로 내려가 새 요청을 만든다.)
                if same_input and previous['state'] == 'materialized':
                    run = db.execute('SELECT state FROM analysis_runs WHERE request_id=?', (previous['id'],)).fetchone()
                    if run and run['state'] == 'completed':
                        return current(db, job_id, identity=self.model.identity, config_fingerprint=config)
                # 2-c) parent 를 남기면 recover() 가 실패한 이전 실행의 체크포인트를 이어 쓸 수 있다.
                #      parent 는 dedupe_key 의 재료이기도 하다. 취소·실패한 요청과 입력이 같아도 parent 가
                #      달라 키가 달라지므로 INSERT OR IGNORE 에 막히지 않고 새 행이 생긴다.
                if previous['state'] != 'pending' or not same_input:
                    parent = previous['id']
                # 2-d) 같은 입력의 요청이 이미 기다리고 있으면 또 만들지 않는다.
                #      막는 결함: parent 가 있는 대기 요청은 dedupe_key 가 달라 새 행이 생겼고,
                #      그 영상의 목차를 두 번 만들었다.
                waiting = previous['state'] == 'pending' and same_input
            # 3) 요청 행을 남긴다. 이 영상의 첫 요청이면 parent 는 None 이다.
            if not waiting:
                register_source(db, job_id, config, parent=parent)
        # 4) 트랜잭션과 잠금을 놓은 뒤 실행 행으로 바꾸고 Worker 큐에 알린다. job_id 를 넘기지 않는 전체 스캔이라
        #    같은 묶음에 아직 STT 중인 영상이 있으면 실행 행을 만들지 않고 pending 으로 둔다(RUNNABLE_JOB).
        self.recover()
        return self.status(job_id)

    @staticmethod
    def conflict():
        """다른 자막·설정의 실행이 진행 중일 때의 409(ACTIVE_SOURCE_CONFLICT). 문구는 화면에 그대로 보인다."""
        raise DomainError('기존 목차 생성을 취소한 뒤 최신 저장본으로 갱신해주세요.', 409,
                          code='ACTIVE_SOURCE_CONFLICT')

    @staticmethod
    def store_source(db, job_id):
        """지금 저장된 자막을 고정 입력(snapshot)으로 읽는다. 형식 오류는 화면용 DomainError 로 바꾼다.

        입력: db - 트랜잭션 안인 연결(capture_source 가 요구한다). 출력: SourceSnapshot.
        실패: SourceContractError 의 문구·HTTP 상태·코드를 그대로 옮긴 DomainError.
              예: 인식이 끝나지 않은 영상(SOURCE_REVISION_CONFLICT 409), 없는 영상(VIDEO_NOT_FOUND 404).
        주의: from None 으로 원인 예외를 끊는다(내부 검증 문구가 응답·로그에 따라 나가지 않게).
        """
        from .analysis_schema import capture_source
        try:
            return capture_source(db, job_id)
        except SourceContractError as exc:
            raise DomainError(str(exc), exc.status, code=exc.code) from None

    def recover(self, job_id=None, *, enqueue=True):
        """대기 요청(pending)을 실행 행(queued)으로 바꾸고, 실행할 ID 목록을 돌려준다.

        입력: job_id  - 지정하면 그 영상만, None 이면 모든 영상(서버 시작·Worker 유휴 스캔)
              enqueue - True 면 Worker 큐에 넣는다. Worker 가 영상 처리 중 직접 부를 때는 False
                        (자기 큐를 기다리면 교착되므로 돌려받은 ID 를 그 자리에서 execute 한다).
        출력: 이번에 새로 알린 실행 ID 목록. 서버 종료 중(stopping)이면 아무것도 하지 않고 None 을 돌려준다
              (Worker._finish_video 는 `or []` 로 받는다).
        실행을 보류하는 경우(blocked_reason):
          CONFIG_CHANGED - 요청 이후 모델·설정이 바뀌었다(사용자가 다시 요청해야 함)
          MODEL_MISSING  - 로컬 모델 파일이 없다(파일이 생기면 5초 간격 재확인으로 진행)
        호출: main(서버 시작), request(사용자 요청 직후), Worker._resume_idle_work(큐가 비었을 때의 재확인),
              Worker._finish_video(영상 하나의 STT 직후, enqueue=False).
        부작용: analysis_runs 행 추가, analysis_requests 의 state·blocked_reason 갱신,
                그 영상의 단계 시간(chapter·titles·summary) 초기화, self.notified 갱신, Worker 큐 알림.
        주의: 영상 하나에 queued·running 실행이 있으면 그 영상의 다른 pending 요청은 이번에 건너뛴다
              (다음 recover 에서 다시 본다). 묶음이 일시중지·초기화 중이거나 휴지통이면 아예 고르지 않는다.
        """
        if self.stopping.is_set():
            return
        # 모델 준비 여부와 설정 지문은 잠금 밖에서 한 번만 구한다(파일 확인이 들어 있어 잠금을 길게 잡지 않는다).
        available = self.readiness()['available']
        config = fingerprint(self.model)
        with self.lock, self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            # 1) 실행할 수 있는 영상의 pending 요청을 오래된 순서로 읽는다.
            #    RUNNABLE_JOB 의 자리표시자 세 개가 모두 job_id 다(derived_runs 설명 참고).
            pending = db.execute(f"""SELECT r.id,r.job_id,r.source_revision,r.input_hash,
                r.config_fingerprint,r.parent_request_id,r.blocked_reason
                FROM analysis_requests r JOIN jobs j ON j.id=r.job_id JOIN batches b ON b.id=j.batch_id
                WHERE r.state='pending' AND {RUNNABLE_JOB} ORDER BY r.created""",
                (job_id, job_id, job_id)).fetchall()
            for request in pending:
                # 2) 보류 사유를 다시 계산해 달라졌을 때만 적는다(화면이 '모델 준비 필요' 등을 보여 준다).
                #    사유가 있으면 이 요청은 pending 으로 남긴다.
                reason = blocked_reason(request['config_fingerprint'], config, available)
                if reason != request['blocked_reason']:
                    db.execute('UPDATE analysis_requests SET blocked_reason=? WHERE id=?', (reason, request['id']))
                if reason:
                    continue
                # 3) 이 영상에 이미 queued·running 실행이 있으면 새 실행을 만들지 않는다(영상당 진행 중 실행 하나).
                #    같은 반복에서 앞 요청이 방금 만든 실행도 여기에 걸린다.
                if db.execute("SELECT 1 FROM analysis_runs WHERE job_id=? AND state IN ('queued','running')",
                              (request['job_id'],)).fetchone():
                    continue
                # 4) 실행 행을 만든다. analysis_revision 은 이 영상의 지금까지 최댓값 + 1 이다(첫 실행은 1).
                previous_revision = db.execute('SELECT max(analysis_revision) AS revision FROM analysis_runs '
                                               'WHERE job_id=?', (request['job_id'],)).fetchone()['revision'] or 0
                # 같은 입력·설정으로 실패했던 부모 실행이 있으면 그 체크포인트(경계·제목)를 이어 쓴다.
                # 조건: 부모 요청의 실행이고, 설정 지문과 input_hash(자막 ID·시각·문구)가 같고, state 가 failed.
                # 취소된 실행이나 자막·설정이 달라진 실행의 체크포인트는 쓰지 않고 '{}' 에서 새로 시작한다.
                prior = db.execute("SELECT checkpoint FROM analysis_runs WHERE request_id=? AND config_fingerprint=? "
                                   "AND input_hash=? AND state='failed'",
                                   (request['parent_request_id'], config, request['input_hash'])).fetchone()
                checkpoint = prior['checkpoint'] if prior else '{}'
                db.execute("""INSERT INTO analysis_runs(id,job_id,analysis_revision,source_revision,input_hash,
                    pipeline,identity,state,created,request_id,config_fingerprint,checkpoint,phase)
                    VALUES (?,?,?,?,?,?,?,'queued',?,?,?,?,'waiting_worker')""",
                    (uuid.uuid4().hex, request['job_id'], previous_revision + 1, request['source_revision'],
                     request['input_hash'], PIPELINE_V2, stored_json(self.model.identity), time.time(),
                     request['id'], config, checkpoint))
                # 새 목차를 만들면 그 뒤 단계(제목·전체 요약)의 소요 시간 기록도 처음부터 다시 잰다.
                stage_times.reset(db, request['job_id'], 'chapter', 'titles', 'summary')
                db.execute("UPDATE analysis_requests SET state='materialized',blocked_reason=NULL WHERE id=?",
                           (request['id'],))
            # 5) 알릴 실행을 고른다. 방금 만든 것뿐 아니라 서버 재시작으로 queued 로 되돌아온 실행,
            #    일시중지로 끊겼다가 묶음이 다시 실행 중이 된 실행도 여기서 잡힌다.
            queued = [row['id'] for row in db.execute(f"""SELECT r.id FROM analysis_runs r
                JOIN jobs j ON j.id=r.job_id JOIN batches b ON b.id=j.batch_id
                WHERE r.state='queued' AND {RUNNABLE_JOB} ORDER BY r.created""", (job_id, job_id, job_id))]
            # notified 는 "이미 Worker 큐에 넣은 실행"이다. 5초마다 도는 재확인이 같은 실행을 큐에 또 넣지 않게 한다.
            notify = [run_id for run_id in queued if run_id not in self.notified]
            self.notified.update(notify)
        # 6) 큐에 넣는 일은 잠금 밖에서 한다. enqueue=False 면 호출자(Worker)가 돌려받은 ID 를 직접 실행한다.
        if enqueue:
            self._enqueue(notify)
        return notify

    def _submit(self, run_id):
        """실행 ID 하나를 Worker 큐에 넣는다(RunService._enqueue 가 부른다). 큐 항목은 (JOB_ANALYSIS, run_id) 다."""
        self.worker.submit_analysis(run_id)

    def cancel(self, job_id):
        """POST .../analysis/cancel. 대기 요청과 실행을 취소하고, 실행 중이면 모델 프로세스를 멈춘다.

        호출: analysis_routes.cancel. 출력: status(job_id) 와 같은 사전.
        부작용: 그 영상의 pending 요청과 queued·running 실행(및 그 실행의 요청)을 cancelled 로 바꾼다.
                지금 Worker 가 돌리는 실행이면 취소 신호(events)를 세우고 llama-server 를 닫는다.
        완료된 결과는 건드리지 않는다. 이전에 완료한 목차가 있으면 취소 뒤에도 그대로 남는다.
        주의: 실행 중이던 execute 는 연결 오류나 다음 check() 에서 멈추고 _interrupted 로 간다. 그때 행은 이미
              cancelled 라 _update(state='running' 조건)가 아무것도 바꾸지 않는다.
        """
        with self.lock, self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            # 영상이 없으면 여기서 404 가 난다(존재 확인용 호출이며 반환값은 쓰지 않는다).
            self.store.job(job_id)
            # 취소할 실행 ID 를 UPDATE 전에 읽어 둔다(UPDATE 뒤에는 state 가 바뀌어 고를 수 없다).
            run_ids = [row['id'] for row in db.execute(
                "SELECT id FROM analysis_runs WHERE job_id=? AND state IN ('queued','running')", (job_id,))]
            # 요청을 먼저 취소한다. 아래 실행 UPDATE 보다 앞서야 하위 질의가 queued·running 실행을 찾는다.
            # 요청이 cancelled 가 되면 _validated_source·_publish_result 가 그 실행의 시작·저장을 막는다.
            db.execute("""UPDATE analysis_requests SET state='cancelled' WHERE job_id=? AND (state='pending'
                OR id IN (SELECT request_id FROM analysis_runs WHERE job_id=? AND state IN ('queued','running')))""",
                (job_id, job_id))
            db.execute("UPDATE analysis_runs SET state='cancelled',error=NULL,error_code=NULL,phase='cancelled' "
                       "WHERE job_id=? AND state IN ('queued','running')", (job_id,))
            # self.active 는 지금 Worker 가 돌리는 실행 ID 다. 그것이 이 영상의 실행일 때만 모델을 멈춘다
            # (다른 영상의 실행이 돌고 있으면 건드리지 않는다).
            running = self.active in run_ids
            if running:
                self.events.setdefault(self.active, threading.Event()).set()
        # 모델을 닫는 일은 잠금·트랜잭션 밖에서 한다(프로세스 종료를 기다리는 동안 다른 요청을 막지 않는다).
        if running:
            self.model.close()  # 생성 중인 llama-server 를 멈춰 취소가 바로 반영되게 한다
        return self.status(job_id)

    # ---------------------------------------------------------------------------
    # 실행 (Worker 스레드에서만 호출)
    # ---------------------------------------------------------------------------

    def execute(self, run_id):
        """대기 중인 실행 하나를 끝까지 처리한다. 결과는 analysis_runs 행에만 기록된다.

        주의: 일시중지·초기화 중인 묶음의 실행은 시작하지 않고 queued 로 둔다(RunService._claim).

        호출: Worker 만 부른다. 큐로 들어온 (JOB_ANALYSIS, run_id) 항목과 _finish_video(묶음 안에서 바로 실행).
              부르기 전에 Worker.prepare_text_model 이 STT 모델과 다른 LLM 을 내린다.
        입력: run_id - analysis_runs.id. 이미 취소·완료됐거나 없는 ID 면 아무것도 하지 않는다.
        끝 상태: completed(결과 저장) / failed(error·error_code 기록) / cancelled(사용자 취소) /
                 queued(일시중지·서버 종료로 끊김, 체크포인트부터 다시 실행).
        주의: 예외를 밖으로 내지 않는다. 실패는 행에 기록한다. 단 상태 기록 자체가 실패하면(DB 오류) 예외가
              올라가고 Worker 가 storage_failed 로 마무리한다.
        """
        # 1) claim: 잠금과 쓰기 트랜잭션 안에서 queued 행을 running 으로 바꾸고 취소 신호를 준비한다.
        with self.lock, self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            run = self._claim(db, run_id)
            if run is None:
                return
            # 시작값은 analyze 의 첫 단계와 같다. 'loading' 은 Qwen 준비라서 처리 현황이 '내용 요약'으로 튄다.
            db.execute("UPDATE analysis_runs SET state='running',phase='chunking',error=NULL,error_code=NULL "
                       "WHERE id=? AND state='queued'", (run_id,))
            # 'chunking' 은 시간 단계 'chapter'(목차 구성)에 속한다. 그 구간의 시계를 여기서 연다.
            stage_times.enter(db, run['job_id'], stage_times.chapter_stage('chunking'))
            # 요청 행(고정 입력 포함)을 지금 시점으로 읽어 둔다. 저장 직전에 다시 읽어 비교한다(_publish_result).
            request = db.execute('SELECT * FROM analysis_requests WHERE id=?', (run['request_id'],)).fetchone()
            request = dict(request) if request else None
            # active 와 취소 신호는 UPDATE 뒤에 세운다(UPDATE 가 실패하면 active 가 남지 않게, RunService._claim 주의).
            self.active = run_id
            event = self.events.setdefault(run_id, threading.Event())

        # 2) 실행: 입력 확인 → 목차 생성 → 저장. check() 는 취소·일시중지·종료면 InterruptedError 를 던진다.
        check = self._checker(event)
        try:
            source = self._validated_source(request, run)
            result = self._generate_result(run_id, run, source, check)
            check()
            self._publish_result(run_id, run, request, result)
        except InterruptedError:
            # 끊김: 일시중지·종료면 queued 로, 사용자 취소면 cancelled 로(RunService._interrupted).
            self._interrupted(run_id)
        except Exception as exc:
            if self._halted(event):
                # 취소·일시중지·종료로 llama-server 를 닫아 생긴 연결 오류는 실패가 아니라 끊김이다.
                self._interrupted(run_id)
            else:
                # 검증된 도메인 오류만 문구를 그대로 보여 주고, 나머지는 일반 문구로 바꾼다(내부 정보 노출 방지).
                # error_code 는 예외에 code 가 있으면 그 값(검증 코드 등), 없으면 'ANALYSIS_FAILED' 다.
                safe = isinstance(exc, (DomainError, SourceContractError))
                self._update(run_id, state='failed', phase='failed',
                             error=str(exc) if safe else '목차 생성에 실패했습니다. 다시 시도해주세요.',
                             error_code=getattr(exc, 'code', 'ANALYSIS_FAILED'))
        finally:
            # 3) 성공·실패·끊김 모두: active·events·notified·paused 를 치우고 열린 단계 시간을 닫는다.
            self._release(run_id, run['job_id'])

    def _validated_source(self, request, run):
        """요청에 고정해 둔 입력이 손상·변경되지 않았는지 확인한다.

        입력: request - execute 가 claim 때 읽은 analysis_requests 행 사전(없으면 None), run - 실행 행 사전
        출력: 검증된 SourceSnapshot(내용 있는 자막이 하나 이상).
        실패: 요청이 없거나 materialized 가 아니면(그사이 취소됨) InterruptedError → 끊김 처리.
              고정 입력이 계약과 다르거나 글이 없으면 SourceContractError → failed.
              아래 다섯 조건 중 하나라도 어긋나면 409 DomainError → failed(사용자가 다시 요청).
        """
        if not request or request['state'] != 'materialized':
            raise InterruptedError()
        source = validate_source(request['source_snapshot'], require_text=True)
        # 다섯 가지 대조:
        #   저장된 JSON 을 다시 해시한 값 == 요청의 snapshot_hash (DB 안에서 손상·변조되지 않았다)
        #   실행의 설정 지문 == 지금 모델의 지문 (큐에서 기다리는 동안 모델·설정이 바뀌지 않았다)
        #   요청의 설정 지문 == 실행의 설정 지문, 실행의 input_hash == 요청의 input_hash (행끼리 짝이 맞다)
        #   실행의 pipeline == PIPELINE_V2 (코드 갱신 전 파이프라인 이름으로 만든 실행 행이 아니다)
        if (snapshot_hash(source) != request['snapshot_hash']
                or run['config_fingerprint'] != fingerprint(self.model)
                or request['config_fingerprint'] != run['config_fingerprint']
                or run['input_hash'] != request['input_hash']
                or run['pipeline'] != PIPELINE_V2):
            raise DomainError('고정 입력 또는 분석 설정이 변경되었습니다. 다시 요청해주세요.', 409)
        return source

    def _generate_result(self, run_id, run, source, check):
        """목차를 만들고(경계→제목) 측정치를 붙여 검증된 결과 사전을 돌려준다.

        입력: source - 검증된 SourceSnapshot, check - 취소 확인 함수(끊겼으면 InterruptedError)
        출력: analysis_compat.assemble 이 만든 결과 사전(schema v5). 아직 저장하지 않은 값이다.
        부작용: 실행 행의 phase·checkpoint·progress 를 진행에 따라 고친다(_update, running 일 때만).
        analyze 에 넘기는 콜백:
          phase(name)           - 화면 단계 이름을 적는다(chunking·embedding·loading 등)
          save(state, progress) - 체크포인트 JSON 과 진행률(0~1)을 적고 phase 를 'chapters' 로 둔다
        주의: 체크포인트는 실행 행에서 읽은 값(run['checkpoint'])으로 시작한다. 끊겼다가 다시 queued 가 된
              실행은 같은 행에 남은 체크포인트를, 새 실행은 recover 가 실패한 부모에서 복사한 것을 쓴다.
        """
        # 모델의 누적 측정치(호출 수·토큰·초)를 실행 전에 떠 둔다. 끝난 뒤 차이만 결과에 남긴다(metric_delta).
        before = dict(getattr(self.model, 'metrics', {}))
        check()
        # 단어 시각은 불변 인식 원본에만 있다(snapshot 에는 없다). 원본은 트리거로 바뀌지 않으므로 실행 시점에 읽어도 같다.
        with self.store.connection() as db:
            raw = db.execute('SELECT content FROM recognition_originals WHERE job_id=?', (run['job_id'],)).fetchone()
        payload = analyze(
            source, self.model, check, words=json.loads(raw['content']) if raw else None,
            checkpoint=json.loads(run['checkpoint']),
            phase=lambda phase: self._update(run_id, phase=phase),
            save=lambda state, progress: self._update(run_id, checkpoint=stored_json(state),
                                                      progress=progress, phase='chapters'))
        metrics = metric_delta(self.model, before)
        # 'validating' 은 시간 단계로는 'titles' 에 속한다(stage_times.CHAPTER_TITLE_PHASES).
        self._update(run_id, phase='validating')
        # assemble 이 결과에 실행 정보를 붙이고 validate_result 로 고정 입력과의 대응을 다시 검사한다.
        return assemble(source, payload, run, self.model.identity, metrics)

    def _publish_result(self, run_id, run, request, result):
        """결과를 저장한다. 그사이 요청이 취소·대체됐으면 저장하지 않는다(새 자막에 옛 목차가 붙는 것 방지).

        입력: request - 실행 시작 때 읽은 요청 행 사전, result - _generate_result 의 결과 사전
        부작용: analysis_runs 행을 completed 로 바꾸고 result(JSON)·progress=1 을 쓴다.
        실패: 요청 행이 없어졌거나, materialized 가 아니거나, 고정 입력·설정 지문이 시작 때와 다르면
              InterruptedError(결과를 버린다).
        주의: UPDATE 는 state='running' 조건이다. 생성이 끝난 직후 취소가 먼저 들어왔으면 요청이 cancelled 라
              위 검사에서 걸리고, 행은 이미 cancelled 라 덮어쓰지 않는다.
        """
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            # 생성에 수 분이 걸렸으므로 요청 행을 다시 읽어 시작 때와 같은지 확인한다(같은 트랜잭션에서 저장까지).
            persisted = db.execute('SELECT * FROM analysis_requests WHERE id=?', (run['request_id'],)).fetchone()
            if (not persisted or persisted['state'] != 'materialized'
                    or persisted['source_snapshot'] != request['source_snapshot']
                    or persisted['config_fingerprint'] != run['config_fingerprint']):
                raise InterruptedError()
            db.execute("UPDATE analysis_runs SET state='completed',phase='completed',result=?,progress=1,"
                       "error=NULL,error_code=NULL WHERE id=? AND state='running'", (stored_json(result), run_id))

    # ---------------------------------------------------------------------------
    # 상태 기록과 종료
    # ---------------------------------------------------------------------------

    def _update(self, run_id, **values):
        """실행 중(running)인 행의 열만 바꾼다. 이미 취소된 행은 덮어쓰지 않는다.

        호출: execute 와 그 도우미, RunService._interrupted(queued 로 되돌리기·cancelled 로 닫기).
        입력: values - 열 이름=값. 열 이름은 이 파일과 RunService 안의 고정 키워드 인자에서만 온다
              (f-string 으로 SQL 에 들어가므로 외부 입력을 넘기면 안 된다).
        부작용: phase 만 바뀐 경우(state 를 함께 바꾸지 않을 때) 그 phase 가 속한 시간 단계(chapter·titles)의
                시계를 연다. 실패·취소·queued 로 끝내는 호출은 state 를 함께 넘기므로 시계를 열지 않는다.
        주의: 조건에 맞는 행이 없으면(이미 취소됨) 아무것도 하지 않고 조용히 끝난다.
        """
        with self.store.connection() as db:
            # 예: values={'phase': 'loading'} → "UPDATE analysis_runs SET phase=? WHERE id=? AND state='running'"
            fields = ','.join(f'{key}=?' for key in values)
            changed = db.execute(f"UPDATE analysis_runs SET {fields} WHERE id=? AND state='running'",
                                 (*values.values(), run_id)).rowcount
            if changed and 'phase' in values and 'state' not in values:
                job = db.execute('SELECT job_id FROM analysis_runs WHERE id=?', (run_id,)).fetchone()
                stage_times.enter(db, job['job_id'], stage_times.chapter_stage(values['phase']))

    def storage_failed(self, run_id):
        """Worker 가 상태 저장 실패를 복구할 때 부른다. 아직 시작 전(queued)인 실행도 실패로 적는다.

        호출: Worker 의 실패 복구 경로(큐 항목 (JOB_ANALYSIS, run_id) 처리 중 예외가 밖으로 나왔을 때).
        부작용: 행을 failed·STORAGE_FAILED 로 닫고 notified 에서 ID 를 뺀다.
        왜: _update 는 running 행만 바꾼다. 그래서 여기서는 queued 행도 함께 닫는 UPDATE 를 직접 쓴다.
        막는 결함: claim 전에 예외가 나면 행은 queued, notified 에는 ID 가 남아 서버를 다시 켤 때까지
                   그 실행을 다시 알리지 않았다(Summaries.storage_failed 와 같은 처리).
        """
        with self.store.connection() as db:
            db.execute("UPDATE analysis_runs SET state='failed',phase='failed',error=?,error_code='STORAGE_FAILED' "
                       "WHERE id=? AND state IN ('queued','running')",
                       ('목차 상태 저장에 실패했습니다. 다시 시도해주세요.', run_id))
        with self.lock:
            self.notified.discard(run_id)
