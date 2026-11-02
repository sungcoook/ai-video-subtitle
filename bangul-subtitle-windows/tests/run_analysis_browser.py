"""Playwright spec 이 쓰는 목차·전체 요약 화면용 합성 서버.

사용법: `python run_analysis_browser.py --serve <폴더> <포트>` — tests/support/server.cjs 가 이렇게 띄운다.
실제 앱(FastAPI)을 모델 추론 없이 합성 데이터로 띄우며 운영 DB·실제 영상·모델 호출은 쓰지 않는다.
(격리 Chrome CDP 검사 모드는 2026-11-02 코드 다이어트 2단계에서 삭제, 그 검사는 tests/*.spec.cjs 가 맡는다.)
"""
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

def serve(folder, port):
    """목차 분석·전체 요약까지 끝난 합성 영상 2개(browser-a·browser-b)를 가진 서버를 띄운다."""
    import av
    import numpy as np
    import uvicorn
    from backend.app.main import create_app
    from backend.app.config import Settings
    from test_analysis import Model
    from test_analysis_topics import Embedding
    # 모델 호출 횟수. '/api/qa/model-calls' 로 검사 스크립트가 읽는다.
    model_calls = []

    class BrowserModel(Model):
        """목차 분석은 test_analysis.Model, 요약 스키마는 summary_fixtures.answer 로 답하는 모델 대역."""
        def __init__(self, settings):
            super().__init__(settings)
            self.split = True   # 압축 텍스트 줄마다 anchor 를 인용해 자막 두 줄이 목차 둘이 된다
            self.embedding = Embedding([[1., 0.], [0., 1.]])

        def generate(self, prompt, schema, check):
            model_calls.append(1)
            if 'tags' in schema['properties']:
                from summary_fixtures import answer
                return answer(prompt, schema)
            result = super().generate(prompt, schema, check)
            if 'title' in result:
                result['title'] = '작업 준비' if '순서: 1번 구간' in prompt else '작업 후 정리'
            return result

    folder = Path(folder)
    source = folder / 'fixture.mp4'
    # 오디오 없는 60초 검은 화면 영상(재생·이동 검사용)
    with av.open(str(source), 'w') as output:
        stream = output.add_stream('libx264', rate=1)
        stream.width = 160
        stream.height = 90
        stream.pix_fmt = 'yuv420p'
        for _ in range(60):
            frame = av.VideoFrame.from_ndarray(np.zeros((90, 160, 3), dtype=np.uint8), format='rgb24')
            for packet in stream.encode(frame):
                output.mux(packet)
        for packet in stream.encode():
            output.mux(packet)
    app = create_app(Settings(root=folder), model_factory=lambda _: None, analysis_factory=BrowserModel,
                     summary_factory=BrowserModel, summary_auto_enabled=True)
    original = app.router.lifespan_context

    # 앱이 뜬 직후(lifespan 안에서) 자막 완료 → 목차 분석 요청 → 요약 복구 → 큐가 빌 때까지 기다린다.
    @asynccontextmanager
    async def bootstrap(application):
        async with original(application):
            store = application.state.store
            batch_id = store.register([dict(id='browser-' + suffix, name='합성 영상.mp4', relative_path='합성 영상.mp4',
                                            path=source, digest=suffix * 64, duration=60) for suffix in ('a', 'b')])
            store.start(batch_id, 'turbo')
            for suffix in ('a', 'b'):
                job_id = 'browser-' + suffix
                store.complete(job_id, [dict(start=2, end=20, text='작업 전 장비를 점검합니다.'),
                                        dict(start=25, end=50, text='작업 후 도구를 정리합니다.')])
            store.finish_batch(batch_id)
            for suffix in ('a', 'b'):
                application.state.analyses.request('browser-' + suffix)
            application.state.summaries.recover()
            await asyncio.to_thread(application.state.worker.queue.join)
            yield
    app.router.lifespan_context = bootstrap
    runner = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=int(port), log_level='warning',
                                           access_log=False, timeout_graceful_shutdown=3))

    @app.get('/api/qa/model-calls')
    def calls():
        return {'count': len(model_calls)}

    # 검사 스크립트가 끝날 때 서버를 정상 종료시키는 QA 전용 경로.
    @app.post('/api/qa/shutdown')
    def shutdown():
        runner.should_exit = True
        return {'stopping': True}
    runner.run()


if __name__ == '__main__':
    assert sys.argv[1:2] == ['--serve'], '사용법: run_analysis_browser.py --serve <폴더> <포트>'
    serve(sys.argv[2], sys.argv[3])
