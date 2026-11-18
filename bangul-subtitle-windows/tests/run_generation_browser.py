"""실제 업로드·시작·중지·재시작 API 를 격리된 SQLite 로 띄우는 브라우저 검사 서버. 추론은 하지 않는다.

run_review_browser 의 합성 서버에 '/api/qa/generation-step' 을 덧붙여, 검사가 작업 상태를
claim(처리 시작)·ack(중지 확인)·complete(완료)·fail(실패) 단계로 직접 넘길 수 있게 한다.
모델 경로는 가짜 경로로, 큐 제출은 아무것도 하지 않게 바꿔 모델을 불러오지 않는다.
Playwright spec(generation-state, whitebox-status, whitebox-upload)이
`python run_generation_browser.py --serve <폴더> <포트>` 로 띄운다.
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))


def serve(folder, port):
    from backend.app import main
    from backend.app.config import Settings
    from backend.app.worker import Worker
    # 모델 준비 상태와 큐 제출만 흉내 낸다. 모델은 불러오지 않는다.
    Settings.model_path = lambda self, name, repo_id=None: Path(folder) / 'fake-model'
    Worker.submit_batch = lambda self, batch_id: None
    # 대기열이 빌 때 하는 재개 검사가 claim 만 하고 처리하지 않은 묶음을 실행해 '중단됨'으로 바꾸지 않게 막는다.
    Worker.batch = lambda self, batch_id: None
    original = main.create_app

    def factory(*args, **kwargs):
        app = original(*args, **kwargs)

        @app.post('/api/qa/generation-step')
        def step(batch_id: str, mode: str):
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
    from support.synthetic_server import run
    run(serve)
