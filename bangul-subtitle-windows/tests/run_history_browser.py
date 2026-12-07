"""작업 기록(휴지통) 화면 검사용 브라우저 서버. 합성 기록만 쓰고 실제 데이터는 쓰지 않는다.

run_review_browser 의 합성 서버에 두 QA 경로를 덧붙인다.
- '/api/qa/history-seed': 완료(current)·정리 연습(extra)·등록만(draft)·처리 중(busy)·휴지통(trash) 기록을
  만들거나 처음 상태로 되돌리고 각 배치 id 를 돌려준다(여러 번 불러도 같은 상태가 된다).
- '/api/qa/history-busy': 지정한 기록을 처리 중으로 바꿔 '삭제 불가' 경로를 검사하게 한다.
Playwright spec(history)이 `python run_history_browser.py --serve <폴더> <포트>` 로 띄운다.
css-snapshot.cjs 와 whitebox-frontend.spec.cjs 의 'history' 화면 검사도 이 서버를 쓴다.

필요한 것: 앱 .venv 의 Python(BANGUL_TEST_PYTHON)과 PyAV. 모델 가중치는 필요 없다.
결과: 작업 폴더는 support/server.cjs 가 .state/test-fixtures/run_history_browser-*/ 로 만들고 서버를 멈출 때 지운다.

의존:
  backend.app.main(create_app 을 감싼다), run_review_browser.serve(합성 영상 review.mp4·완료 작업 2개),
  support.synthetic_server.run(--serve 인자 확인)
"""
from pathlib import Path
import sys
import time   # 휴지통으로 보낸 시각(history_deleted_at, epoch 초)

ROOT = Path(__file__).resolve().parents[1]
# 앱 폴더(backend)와 tests 폴더(run_review_browser·support)를 import 경로에 넣는다.
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

# history-seed 가 더 등록하는 묶음: (기록 키, 화면에 보일 영상 이름). current 는 run_review_browser 가 만든 첫 묶음이다.
FIXTURE_BATCHES = [('extra', '정리 연습.mp4'), ('draft', '등록만 한 영상.mp4'),
                   ('busy', '처리 중 합성 영상.mp4'), ('trash', '휴지통 연습.mp4')]


def serve(folder, port):
    """기록 QA 경로 두 개를 더한 create_app 으로 run_review_browser 서버를 띄운다.

    입력: folder - server.cjs 가 만든 작업 폴더(str), port - 포트(str)
    호출: support.synthetic_server.run(__main__)
    부작용: main.create_app 을 이 프로세스 안에서 바꾼다.
    왜: 기록 화면은 여러 상태(완료·등록만·처리 중·휴지통)의 묶음이 함께 있어야 검사할 수 있다.
    """
    from backend.app import main
    original = main.create_app

    # run_review_browser.serve 가 main.create_app 을 함수 안에서 import 하므로, 그 전에 바꿔 두면 이 factory 가 쓰인다.
    def factory(*args, **kwargs):
        app = original(*args, **kwargs)

        @app.post('/api/qa/history-seed')
        def seed():
            """기록 묶음을 처음 한 번 등록하고, 부를 때마다 상태를 처음 값으로 되돌려 {키: 묶음 id} 를 돌려준다.

            호출: history.spec.cjs·css-snapshot.cjs·whitebox-frontend.spec.cjs(검사마다 같은 시작 상태가 필요하다).
            """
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
            # 상태 되돌리기: 휴지통 표시를 모두 지운 뒤 current=완료, extra·draft·trash=등록만(draft/waiting),
            # trash 는 다시 휴지통으로, busy=처리 중(running/processing). 검사가 바꾼 상태를 여기서 덮어쓴다.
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
            """target 기록(기본 extra)의 묶음을 running, 작업을 queued 로 바꿔 '처리 중이라 삭제 불가' 경로를 만든다.

            history-seed 를 먼저 불러야 한다(app.state.history_fixture 가 없으면 AttributeError 로 500).
            """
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
