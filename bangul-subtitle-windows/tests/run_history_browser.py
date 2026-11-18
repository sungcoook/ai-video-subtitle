"""작업 기록(휴지통) 화면 검사용 브라우저 서버. 합성 기록만 쓰고 실제 데이터는 쓰지 않는다.

run_review_browser 의 합성 서버에 두 QA 경로를 덧붙인다.
- '/api/qa/history-seed': 완료(current)·정리 연습(extra)·등록만(draft)·처리 중(busy)·휴지통(trash) 기록을
  만들거나 처음 상태로 되돌리고 각 배치 id 를 돌려준다(여러 번 불러도 같은 상태가 된다).
- '/api/qa/history-busy': 지정한 기록을 처리 중으로 바꿔 '삭제 불가' 경로를 검사하게 한다.
Playwright spec(history)이 `python run_history_browser.py --serve <폴더> <포트>` 로 띄운다.
"""
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

FIXTURE_BATCHES = [('extra', '정리 연습.mp4'), ('draft', '등록만 한 영상.mp4'),
                   ('busy', '처리 중 합성 영상.mp4'), ('trash', '휴지통 연습.mp4')]


def serve(folder, port):
    from backend.app import main
    original = main.create_app

    def factory(*args, **kwargs):
        app = original(*args, **kwargs)

        @app.post('/api/qa/history-seed')
        def seed():
            store = app.state.store
            if not hasattr(app.state, 'history_fixture'):
                first = store.batches()[0]['id']
                ids = dict(current=first)
                for key, name in FIXTURE_BATCHES:
                    ids[key] = store.register([dict(id='history-' + key, name=name, relative_path=name,
                                                    path=Path(folder) / 'review.mp4', digest='b' * 64,
                                                    duration=60)])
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
            batch_id = app.state.history_fixture[target]
            with app.state.store.connection() as db:
                db.execute("UPDATE batches SET state='running' WHERE id=?", (batch_id,))
                db.execute("UPDATE jobs SET state='queued' WHERE batch_id=?", (batch_id,))
            return dict(id=batch_id)
        return app

    main.create_app = factory
    from run_review_browser import serve as review_server
    review_server(folder, port)


if __name__ == '__main__':
    from support.synthetic_server import run
    run(serve)
