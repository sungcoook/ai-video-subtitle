"""Playwright spec 이 쓰는 자막 검수 화면용 합성 서버.

사용법: `python run_review_browser.py --serve <폴더> <포트>` — tests/support/server.cjs 가 이렇게 띄운다.
60초 무음 합성 영상과 완료된 자막 작업 2개(review-a·review-b)를 가진 실제 앱(FastAPI)을 모델 추론 없이 띄운다.
운영 DB·실제 영상·모델 호출은 쓰지 않는다. (격리 Chrome CDP 검사 모드는 2026-11-02 코드 다이어트 2단계에서 삭제,
그 검사는 tests/*.spec.cjs 가 맡는다.)
"""
from contextlib import asynccontextmanager
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def serve(folder, port):
    """60초 합성 영상과 완료된 자막 작업 2개(review-a·review-b)를 가진 서버를 띄운다."""
    import av
    import numpy as np
    import uvicorn
    from backend.app.config import Settings
    from backend.app.main import create_app
    folder = Path(folder)
    source = folder / 'review.mp4'
    with av.open(str(source), 'w') as output:
        stream = output.add_stream('libx264', rate=1)
        stream.width = 160
        stream.height = 90
        stream.pix_fmt = 'yuv420p'
        audio = output.add_stream('aac', rate=16000)
        audio.layout = 'mono'
        for _ in range(60):
            frame = av.VideoFrame.from_ndarray(np.zeros((90, 160, 3), dtype=np.uint8), format='rgb24')
            for packet in stream.encode(frame):
                output.mux(packet)
        for packet in stream.encode():
            output.mux(packet)
        frame = av.AudioFrame.from_ndarray(np.zeros((1, 60 * 16000), dtype=np.float32), format='fltp', layout='mono')
        frame.sample_rate = 16000
        for packet in audio.encode(frame):
            output.mux(packet)
        for packet in audio.encode():
            output.mux(packet)
    app = create_app(Settings(root=folder), model_factory=lambda _: None)
    original = app.router.lifespan_context

    # 앱이 뜬 직후(lifespan 안에서) 합성 작업을 등록·완료해 둔다.
    @asynccontextmanager
    async def bootstrap(application):
        async with original(application):
            store = application.state.store
            batch_id = store.register([dict(id='review-' + suffix, name='검수 영상.mp4', relative_path='검수 영상.mp4',
                                            path=source, digest=suffix * 64, duration=60) for suffix in ('a', 'b')])
            store.start(batch_id, 'turbo')
            for suffix in ('a', 'b'):
                cues = [dict(start=index * 2.5, end=(index + 1) * 2.5, text='작업 전에는 장비 상태를 먼저 확인합니다.')
                        for index in range(24)]
                cues[16]['text'] = '긴 자막에서도 시간 버튼과 문구가 겹치지 않고 원문 전체를 읽을 수 있어야 합니다. ' * 4
                cues[17]['text'] = '첫 번째 줄입니다.\n두 번째 줄입니다.'
                store.complete('review-' + suffix, cues)
            store.finish_batch(batch_id)
            yield
    app.router.lifespan_context = bootstrap
    runner = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=int(port), log_level='warning',
                                           access_log=False, timeout_graceful_shutdown=3))

    # 검사 스크립트가 끝날 때 서버를 정상 종료시키는 QA 전용 경로.
    @app.post('/api/qa/shutdown')
    def shutdown():
        runner.should_exit = True
        return {'stopping': True}
    runner.run()


if __name__ == '__main__':
    assert sys.argv[1:2] == ['--serve'], '사용법: run_review_browser.py --serve <폴더> <포트>'
    serve(sys.argv[2], sys.argv[3])
