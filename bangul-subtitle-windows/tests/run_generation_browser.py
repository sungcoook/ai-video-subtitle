"""실제 업로드·시작·중지·재시작 API 를 격리된 SQLite 로 띄우는 브라우저 검사 서버. 추론은 하지 않는다.

run_review_browser 의 합성 서버에 '/api/qa/generation-step' 을 덧붙여, 검사가 작업 상태를
claim(처리 시작)·ack(중지 확인)·complete(완료)·fail(실패) 단계로 직접 넘길 수 있게 한다.
모델 경로는 가짜 경로로, 큐 제출은 아무것도 하지 않게 바꿔 모델을 불러오지 않는다.
Playwright spec(generation-state, whitebox-status, whitebox-upload, whitebox-frontend)이
`python run_generation_browser.py --serve <폴더> <포트>` 로 띄운다(whitebox-frontend 도 /api/qa/generation-step 을 부른다).
css-snapshot.cjs 의 'generation' 화면 검사도 이 서버를 쓴다.

필요한 것: 앱 .venv 의 Python(BANGUL_TEST_PYTHON)과 PyAV. 모델 가중치는 필요 없다.
결과: 작업 폴더는 support/server.cjs 가 .state/test-fixtures/run_generation_browser-*/ 로 만들고 서버를 멈출 때 지운다.

의존:
  backend.app.main(create_app 을 감싼다)·config(Settings)·worker(Worker) - 클래스 메서드를 프로세스 안에서만 바꾼다
  run_review_browser.serve - 합성 영상·완료 작업 2개를 가진 기본 서버
  support.synthetic_server.run - --serve 인자 확인
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
# 앱 폴더(backend)와 tests 폴더(run_review_browser·support)를 import 경로에 넣는다.
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))


def serve(folder, port):
    """모델 경로·큐 제출을 가짜로 바꾸고 단계 넘기기 QA 경로를 더한 뒤 run_review_browser 서버를 띄운다.

    입력: folder - server.cjs 가 만든 작업 폴더(str), port - 포트(str)
    호출: support.synthetic_server.run(__main__)
    부작용: Settings.model_path·Worker.submit_batch·Worker.batch·main.create_app 을 이 프로세스 안에서 바꾼다
            (검사 전용 서버 프로세스라 되돌리지 않는다).
    왜: 실제 업로드·시작·중지 API 를 그대로 쓰되, 작업 상태 변화를 검사가 원하는 시점에 직접 일으키기 위해서다.
    """
    from backend.app import main
    from backend.app.config import Settings
    from backend.app.worker import Worker
    # 모델 준비 상태와 큐 제출만 흉내 낸다. 모델은 불러오지 않는다.
    Settings.model_path = lambda self, name, repo_id=None: Path(folder) / 'fake-model'
    Worker.submit_batch = lambda self, batch_id: None
    # 대기열이 빌 때 하는 재개 검사가 claim 만 하고 처리하지 않은 묶음을 실행해 '중단됨'으로 바꾸지 않게 막는다.
    Worker.batch = lambda self, batch_id: None
    original = main.create_app

    # run_review_browser.serve 가 main.create_app 을 함수 안에서 import 하므로, 그 전에 바꿔 두면 이 factory 가 쓰인다.
    def factory(*args, **kwargs):
        app = original(*args, **kwargs)

        @app.post('/api/qa/generation-step')
        def step(batch_id: str, mode: str):
            """묶음의 모든 작업을 mode 단계로 넘기고 묶음 상태를 돌려준다(쿼리 인자 batch_id·mode).

            claim 은 queued 작업만 처리 중으로, ack 는 stop_requested 작업만 중지됨으로 바꾼다.
            claim 이 아니면 finish_batch 로 묶음 상태를 작업 상태에 맞춰 다시 계산한다.
            호출: generation-state·whitebox-status·whitebox-upload·whitebox-frontend spec, css-snapshot.cjs 의 단계 넘기기.
            """
            store = app.state.store
            jobs = store.batch(batch_id)['jobs']
            for job in jobs:
                if mode == 'claim' and job['state'] == 'queued':
                    store.claim_job(job['id'])
                elif mode == 'ack' and job['state'] == 'stop_requested':
                    store.acknowledge_stop(job['id'])
                elif mode == 'complete':
                    store.complete(job['id'], [dict(start=0, end=1, text='합성 자막입니다.')])
                elif mode == 'fail':
                    store.fail_job(job['id'], '합성 실패: 테스트 오류')
            if mode != 'claim':
                store.finish_batch(batch_id)
            return store.batch(batch_id)
        return app

    main.create_app = factory
    from run_review_browser import serve as review_server
    review_server(folder, port)


if __name__ == '__main__':
    # run_review_browser 를 import 하기 전이라도 sys.path 에 tests 가 있어 support 를 찾는다.
    from support.synthetic_server import run
    run(serve)
