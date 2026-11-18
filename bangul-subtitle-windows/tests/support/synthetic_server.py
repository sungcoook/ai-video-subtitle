"""
synthetic_server.py - Playwright 용 합성 서버(run_*_browser.py)가 함께 쓰는 뼈대.

검은 화면 영상 만들기, 앱이 뜬 직후 Store 채우기(lifespan 감싸기), uvicorn 실행, --serve 인자 확인을 한 곳에 둔다.
각 run_*_browser.py 에는 자기 데이터(등록할 영상·자막)만 남는다.
"""
from contextlib import asynccontextmanager
import sys


def black_video(path, seconds, silent_audio=False):
    """160x90 검은 화면 영상(초당 1프레임)을 만든다. silent_audio 면 같은 길이의 무음 AAC 를 붙인다."""
    import av
    import numpy as np
    with av.open(str(path), 'w') as output:
        stream = output.add_stream('libx264', rate=1)
        stream.width = 160
        stream.height = 90
        stream.pix_fmt = 'yuv420p'
        if silent_audio:
            audio = output.add_stream('aac', rate=16000)
            audio.layout = 'mono'
        for _ in range(seconds):
            frame = av.VideoFrame.from_ndarray(np.zeros((90, 160, 3), dtype=np.uint8), format='rgb24')
            for packet in stream.encode(frame):
                output.mux(packet)
        for packet in stream.encode():
            output.mux(packet)
        if silent_audio:
            frame = av.AudioFrame.from_ndarray(np.zeros((1, seconds * 16000), dtype=np.float32), format='fltp',
                                               layout='mono')
            frame.sample_rate = 16000
            for packet in audio.encode(frame):
                output.mux(packet)
            for packet in audio.encode():
                output.mux(packet)


def serve_app(app, port, seed):
    """앱이 뜬 직후(lifespan 안에서) await seed(app) 로 합성 데이터를 채운 뒤 127.0.0.1:port 로 띄운다."""
    import uvicorn
    original = app.router.lifespan_context

    @asynccontextmanager
    async def bootstrap(application):
        async with original(application):
            await seed(application)
            yield
    app.router.lifespan_context = bootstrap
    uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=int(port), log_level='warning', access_log=False,
                                  timeout_graceful_shutdown=3)).run()


def run(serve):
    """`python <스크립트> --serve <폴더> <포트>` 인자를 확인하고 serve(폴더, 포트)를 부른다."""
    if sys.argv[-3:-2] != ['--serve']:
        sys.exit('사용법: python <스크립트> --serve <폴더> <포트>')
    serve(sys.argv[-2], sys.argv[-1])
