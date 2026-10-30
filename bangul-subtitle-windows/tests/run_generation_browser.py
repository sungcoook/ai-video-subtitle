"""Real upload/start/stop/restart routes with isolated SQLite and no inference."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / 'tests'))


def serve(folder, port):
    from backend.app import main
    from backend.app.config import Settings
    from backend.app.worker import Worker
    # Synthetic readiness and queue submission only; no model is loaded.
    Settings.model_path = lambda self, name, repo_id=None: Path(folder) / 'fake-model'
    Worker.submit_batch = lambda self, batch_id: None
    # The idle worker scan would run a claimed-but-unprocessed batch and mark it interrupted.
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
    serve(sys.argv[-2], sys.argv[-1])
