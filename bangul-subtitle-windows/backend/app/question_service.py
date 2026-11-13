"""
question_service.py - 영상별 문제 생성 요청을 저장하고 단일 Worker 스레드에서 실행·취소·복구한다.

전체 흐름에서의 위치:
  생성 범위가 '문제 생성'(4단계)인 묶음만 해당한다(batches.make_questions).
  1. Store.complete 가 STT 결과를 저장하는 트랜잭션 안에서 register() 로 question_runs 에 pending 행을 남긴다
     (store.question_registration 훅). 일시중지 중 범위를 4단계로 늘리면 output_stage.register_added 가 남긴다.
  2. Worker._finish_video 가 목차 → 전체 요약 다음에 Questions.recover(job_id, enqueue=False) → execute() 한다.
     같은 Qwen 프로세스를 그대로 쓴다(main.build_services 가 공용 모델을 넘긴다).
  3. execute() → question_generation.generate → question_runs.result.
     km101 JSON(analysis_compat.km101)이 결과를 timeline_text[i].question_answer 로 옮긴다.

요약 서비스(summary_service.Summaries)와 같은 흐름·상태값을 표 이름과 생성 함수만 바꿔 쓴다.
차이: 체크포인트에 목차별 완료 결과가 들어 있어 일시중지 뒤 이미 만든 목차는 다시 만들지 않는다.
"""
from .question_generation import generate, fingerprint, PIPELINE
from .summary_service import Summaries, register as _register

RUN_TABLE = 'question_runs'
REVISION = 'question_revision'


def register(db, job_id, token):
    """pending 문제 행을 하나 만든다(호출자 트랜잭션 안. 모델 작업 없음)."""
    return _register(db, job_id, token, RUN_TABLE, REVISION)


class Questions(Summaries):
    """영상별 문제 생성 서비스. main.build_services 가 만들어 app.state.questions 와 worker.questions 에 둔다."""

    RUN_TABLE = RUN_TABLE
    REVISION = REVISION
    KIND = 'question'
    LABEL = '문제'
    STAGE = 'questions'
    GENERATE = staticmethod(generate)
    FINGERPRINT = staticmethod(fingerprint)
    PIPELINE = PIPELINE

    def _submit(self, run_id):
        self.worker.submit_question(run_id)

    @staticmethod
    def _install_registration(store, token):
        store.question_registration = token
