"""Playwright spec 이 쓰는 파형 화면용 합성 서버.

사용법: `python run_waveform_browser.py --serve <폴더> <포트>` — tests/support/server.cjs 가 이렇게 띄운다.
실제 앱(FastAPI)을 모델 추론 없이 합성 데이터로 띄우며 운영 DB·실제 영상·모델 호출은 쓰지 않는다.
(격리 Chrome CDP 검사 모드는 2026-11-02 코드 다이어트 2단계에서 삭제, 그 검사는 tests/*.spec.cjs 가 맡는다.)
"""
from contextlib import asynccontextmanager
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

def serve(folder, port):
    """32초 실제 오디오 영상(a·b), 오디오 없는 영상(c), 3시간 초과로 등록한 영상(d)을 가진 서버를 띄운다."""
    import av
    import numpy as np
    import uvicorn
    from backend.app.config import Settings
    from backend.app.main import create_app
    from test_media_probe import media_bytes
    folder = Path(folder)
    source = folder / 'actual-audio.mp4'
    with av.open(str(source), 'w') as out:
        audio = out.add_stream('aac', rate=16000)
        audio.layout = 'mono'
        video = out.add_stream('libx264', rate=1)
        video.width = 160
        video.height = 90
        video.pix_fmt = 'yuv420p'
        for _ in range(32):
            frame = av.VideoFrame.from_ndarray(np.zeros((90, 160, 3), np.uint8), format='rgb24')
            for packet in video.encode(frame):
                out.mux(packet)
        for packet in video.encode():
            out.mux(packet)
        seconds = np.arange(16000 * 32) / 16000
        # 알려진 복잡한 진폭 변화. 실제 오디오 샘플이며 가짜 봉우리 값이 아니다. 7초마다 0.65초는 거의 무음.
        envelope = (.2 + .65 * np.sin(seconds * 1.7) ** 2) * (.2 + .8 * np.sin(seconds * 13) ** 2)
        envelope *= np.where(seconds % 7 < .65, .015, 1)
        tone = .7 * np.sin(2 * np.pi * 213 * seconds) + .25 * np.sin(2 * np.pi * 417 * seconds)
        samples = (envelope * tone).astype(np.float32)
        frame = av.AudioFrame.from_ndarray(samples.reshape(1, -1), format='fltp', layout='mono')
        frame.sample_rate = 16000
        for packet in audio.encode(frame):
            out.mux(packet)
        for packet in audio.encode():
            out.mux(packet)
    no_audio = folder / 'no-audio.mp4'
    no_audio.write_bytes(media_bytes(audio=False))
    app = create_app(Settings(root=folder), model_factory=lambda _: None)
    original = app.router.lifespan_context
    videos = [('a', '수자원 AI 전략.mp4', source, 32), ('b', '현장 안전교육.mp4', source, 32),
              ('c', '오디오 없는 파일.mp4', no_audio, 1), ('d', '3시간 초과 영상.mp4', source, 10801)]

    # 앱이 뜬 직후(lifespan 안에서) 합성 영상 네 개를 등록해 둔다.
    @asynccontextmanager
    async def bootstrap(application):
        async with original(application):
            store = application.state.store
            store.register([dict(id='wave-' + suffix, name=name, relative_path=name, path=path, digest=suffix * 64,
                                 duration=duration) for suffix, name, path, duration in videos])
            yield
    app.router.lifespan_context = bootstrap
    runner = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=int(port), log_level='warning',
                                           access_log=False))

    # 검사 스크립트가 끝날 때 서버를 정상 종료시키는 QA 전용 경로.
    @app.post('/api/qa/shutdown')
    def shutdown():
        runner.should_exit = True
        return {'stopping': True}
    runner.run()


if __name__ == '__main__':
    assert sys.argv[1:2] == ['--serve'], '사용법: run_waveform_browser.py --serve <폴더> <포트>'
    serve(sys.argv[2], sys.argv[3])
