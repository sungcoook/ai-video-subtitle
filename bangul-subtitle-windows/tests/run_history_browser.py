"""Extend the synthetic review server with history-only fixtures, never real data."""
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / 'tests'))


def serve(folder, port):
    from backend.app import main
    from backend.app.history import History
    original = main.create_app

    def factory(*args, **kwargs):
        app = original(*args, **kwargs)

        @app.post('/api/qa/history-seed')
        def seed():
            store = app.state.store
            if not hasattr(app.state, 'history_fixture'):
                first = store.batches()[0]['id']
                ids = dict(current=first)
                for key, name in [('extra', '정리 연습.mp4'), ('draft', '등록만 한 영상.mp4'),
                                  ('busy', '처리 중 합성 영상.mp4'), ('trash', '휴지통 연습.mp4')]:
                    ids[key] = store.register([dict(id='history-' + key, name=name, relative_path=name,
                        path=Path(folder) / 'review.mp4', digest='b' * 64, duration=60)])
                app.state.history_fixture = ids
            ids = app.state.history_fixture
            with store.connection() as db:
                db.execute('UPDATE batches SET history_deleted_at=NULL')
                db.execute("UPDATE batches SET state='completed' WHERE id=?", (ids['current'],))
                db.execute("UPDATE jobs SET state='completed' WHERE batch_id=?", (ids['current'],))
                for key in ('extra', 'draft', 'trash'):
                    db.execute("UPDATE batches SET state='draft' WHERE id=?", (ids[key],))
                    db.execute("UPDATE jobs SET state='waiting' WHERE batch_id=?", (ids[key],))
                db.execute('UPDATE batches SET history_deleted_at=? WHERE id=?', (time.time(), ids['trash']))
                db.execute("UPDATE batches SET state='running' WHERE id=?", (ids['busy'],))
                db.execute("UPDATE jobs SET state='processing' WHERE batch_id=?", (ids['busy'],))
            return ids

        @app.post('/api/qa/history-busy')
        def busy(target: str = 'extra'):
            bid = app.state.history_fixture[target]
            with app.state.store.connection() as db:
                db.execute("UPDATE batches SET state='running' WHERE id=?", (bid,))
                db.execute("UPDATE jobs SET state='queued' WHERE batch_id=?", (bid,))
            return dict(id=bid)
        return app

    main.create_app = factory
    from run_review_browser import serve as review_server
    review_server(folder, port)


if __name__ == '__main__':
    serve(sys.argv[-2], sys.argv[-1])
