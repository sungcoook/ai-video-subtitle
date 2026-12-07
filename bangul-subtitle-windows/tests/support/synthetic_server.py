"""
synthetic_server.py - Playwright 용 합성 서버(run_*_browser.py)가 함께 쓰는 뼈대.

검은 화면 영상 만들기, 앱이 뜬 직후 Store 채우기(lifespan 감싸기), uvicorn 실행, --serve 인자 확인을 한 곳에 둔다.
각 run_*_browser.py 에는 자기 데이터(등록할 영상·자막)만 남는다.
사용처: run_analysis_browser·run_review_browser(black_video·serve_app·run), run_waveform_browser(serve_app·run),
  run_generation_browser·run_history_browser·run_whitebox_chapters_browser(run 또는 위 파일의 serve 재사용).
  Playwright 는 support/server.cjs 가 `python run_*_browser.py --serve <폴더> <포트>` 로 이 서버들을 띄운다.
의존: av·numpy(black_video, 함수 안에서 import), uvicorn(serve_app, 함수 안에서 import). 앱 .venv 에 있어야 한다.
"""
# 표준 라이브러리: asynccontextmanager - 앱 lifespan 을 감싸는 비동기 컨텍스트, sys - 명령줄 인자·종료
from contextlib import asynccontextmanager
import sys


def black_video(path, seconds, silent_audio=False):
    """160x90 검은 화면 영상(초당 1프레임)을 만든다. silent_audio 면 같은 길이의 무음 AAC 를 붙인다.

    입력: path - 쓸 파일 경로(확장자로 컨테이너가 정해진다), seconds - 길이(정수 초)
    주의: 무음이 없으면 업로드 검사(오디오 트랙 필수)를 지나지 못한다. Store 에 직접 등록하는 서버만 무음 없이 쓴다.
    """
    import av   # PyAV - H.264·AAC 인코딩
    import numpy as np   # 검은 프레임·무음 표본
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
    """앱이 뜬 직후(lifespan 안에서) await seed(app) 로 합성 데이터를 채운 뒤 127.0.0.1:port 로 띄운다.

    왜: Store·Worker 는 lifespan 에서 만들어지므로, 데이터를 채우려면 원래 lifespan 이 시작된 뒤에 seed 를 불러야 한다.
    입력: app - create_app 결과, port - 포트(문자열도 된다), seed - async 함수(app 을 받는다)
    부작용: 이 호출은 서버가 끝날 때까지 돌아오지 않는다(종료 신호에 3초 안에 정리).
    """
    import uvicorn   # ASGI 서버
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
    # 끝에서 세 번째 인자가 '--serve' 여야 한다(앞에 다른 인자가 있어도 된다).
    if sys.argv[-3:-2] != ['--serve']:
        sys.exit('사용법: python <스크립트> --serve <폴더> <포트>')
    serve(sys.argv[-2], sys.argv[-1])
