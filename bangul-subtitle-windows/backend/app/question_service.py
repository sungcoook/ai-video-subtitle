"""
question_service.py - 영상별 문제 생성 요청을 저장하고 단일 Worker 스레드에서 실행·취소·복구한다.

전체 흐름에서의 위치:
  생성 범위가 '문제 생성'(4단계)인 묶음만 해당한다(batches.make_questions).
  1. Store.complete 가 STT 결과를 저장하는 트랜잭션 안에서 register() 로 question_runs 에 pending 행을 남긴다
     (store.question_registration 훅). 일시중지 중 범위를 4단계로 늘리면 output_stage.register_added 가 남긴다.
  2. Worker._finish_video 가 목차 → 전체 요약 다음에 Questions.recover(job_id, enqueue=False) → execute() 한다.
     요약과 같은 텍스트 모델 객체를 쓴다(main.build_services 가 summary_model 을 그대로 넘긴다). 실제 실행에서는
     목차·요약·문제가 공용 LlamaTextModel(SUBTITLE_TEXT_MODEL) 하나, 즉 llama-server 프로세스 하나를 함께 쓴다.
     문제 어댑터(LoRA)는 이 공용 모델일 때만 올라간다(analysis_model.LlamaTextModel.__init__ 의 model_env 조건).
  3. execute() → question_generation.generate → question_runs.result.
     km101 JSON(analysis_compat.km101)이 결과를 timeline_text[i].question_answer 로 옮긴다.
  그 밖의 진입: 서버 시작(main)과 유휴 Worker(Worker._resume_idle_work)가 recover() 로 남은 요청을 큐에 올리고,
  일시중지(upload_routes 의 stop 라우트)가 pause(batch_id) 를 부른다. 문제 전용 HTTP API(request·status·cancel)는 없다.

요약 서비스(summary_service.Summaries)와 같은 흐름·상태값을 표 이름과 생성 함수만 바꿔 쓴다.
차이:
  - 체크포인트에 목차별 완료 결과가 들어 있어 일시중지 뒤 이미 만든 목차는 다시 만들지 않는다.
    체크포인트의 입력 해시가 지금과 다르면 실패하지 않고 처음부터 만든다(요약은 CHECKPOINT_INCOMPATIBLE 로 실패).
  - 화면 단계(phase)는 summary 대신 question_generation, 실패 코드 기본값은 QUESTION_FAILED,
    진단 로그는 .state/question-errors.jsonl 이다.
  - 상속한 recover 가 목차를 구할 길이 없는 행을 닫을 때의 오류 코드는 문제 행도 SUMMARY_CHAPTERS_REQUIRED 다
    (문구만 LABEL 로 '문제'가 된다).

의존:
    question_generation - generate(목차별 문제 생성), fingerprint(문제 설정 지문), PIPELINE(파이프라인 이름)
    summary_service     - Summaries(상태 전이·실행 뼈대 전체), register(pending 행 삽입)
    이 파일을 쓰는 모듈: main(생성·연결), store(Store.complete 의 register), output_stage(register_added 의 register),
                         upload_routes(pause), worker(main 이 붙인 객체로 recover·execute·storage_failed 호출)
"""
# 문제 생성 함수와 그 지문·파이프라인 이름. Summaries 의 GENERATE·FINGERPRINT·PIPELINE 자리에 끼운다.
from .question_generation import generate, fingerprint, PIPELINE
# 요약 서비스의 상태 관리 전체를 물려받는다. register 는 표 이름만 바꿔 다시 감싼다.
from .summary_service import Summaries, register as _register

# 문제 실행 행 표와 그 요청 번호 열. summary_service 의 SQL 이 이 이름으로 조립된다(코드 상수라 외부 입력이 아니다).
RUN_TABLE = 'question_runs'
REVISION = 'question_revision'


def register(db, job_id, token):
    """pending 문제 행을 하나 만든다(호출자 트랜잭션 안. 모델 작업 없음).

    호출: Store.complete(생성 범위가 '문제 생성'인 묶음의 STT 저장 트랜잭션 안, store.question_registration 이 준 지문),
          output_stage.register_added(일시중지 중 범위를 4단계로 늘릴 때)
    입력: db - 호출자의 쓰기 트랜잭션 연결, job_id - 영상 ID, token - 문제 설정 지문(question_generation.fingerprint)
    출력: 새 실행 ID(uuid4 hex). 커밋은 호출자가 한다. 동작은 summary_service.register 와 같다.
    """
    return _register(db, job_id, token, RUN_TABLE, REVISION)


class Questions(Summaries):
    """영상별 문제 생성 서비스. main.build_services 가 만들어 app.state.questions 와 worker.questions 에 둔다.

    메서드는 모두 Summaries 것을 그대로 쓰고, 아래 클래스 상수와 두 메서드(_submit·_install_registration)만 바꾼다.
    """

    RUN_TABLE = RUN_TABLE
    REVISION = REVISION
    KIND = 'question'      # 인덱스 이름(question_pending 등)·진단 이벤트(question_failed)·결과 키(question_id)·QUESTION_FAILED
    LABEL = '문제'         # 화면·오류 문구에 들어가는 이름
    STAGE = 'questions'    # stage_times 단계 이름(처리 현황의 단계 시간)
    GENERATE = staticmethod(generate)
    FINGERPRINT = staticmethod(fingerprint)
    PIPELINE = PIPELINE

    def _submit(self, run_id):
        """실행 ID 를 Worker 큐에 (JOB_QUESTION, run_id) 로 넣는다. RunService._enqueue 가 부른다."""
        self.worker.submit_question(run_id)

    @staticmethod
    def _install_registration(store, token):
        """Store 의 문제 등록 훅을 건다. Store.complete 는 묶음의 make_questions 가 켜져 있을 때만 이 훅을 부른다.

        입력: token - 인자 없이 부르면 지금 문제 설정 지문을 돌려주는 함수
        """
        store.question_registration = token
