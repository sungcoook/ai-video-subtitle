"""Playwright spec 이 쓰는 파형 화면용 합성 서버.

사용법: `python run_waveform_browser.py --serve <폴더> <포트>` — tests/support/server.cjs 가 이렇게 띄운다.
실제 앱(FastAPI)을 모델 추론 없이 합성 데이터로 띄우며 운영 DB·실제 영상·모델 호출은 쓰지 않는다.
(격리 Chrome CDP 검사 모드는 2026-11-02 코드 다이어트 2단계에서 삭제, 그 검사는 tests/*.spec.cjs 가 맡는다.)

언제 쓰나:
  사람이 직접 돌리는 도구가 아니다. 지금 이 서버를 띄우는 곳은 theme.spec.cjs 하나다
  (`cd tests && npx playwright test --project <이름>`, support/server.cjs 의 startServer).
필요한 것: 앱 .venv 의 Python(BANGUL_TEST_PYTHON), PyAV(libx264·aac 인코더 포함 휠), numpy. 모델 가중치는 필요 없다.
결과: 작업 폴더는 server.cjs 가 .state/test-fixtures/run_waveform_browser-*/ 로 만들고 서버를 멈출 때 지운다.
  파형 자료(waveforms)는 앱이 그 작업 폴더 안에 만든다.

의존:
  support.synthetic_server - serve_app(lifespan 안에서 seed 후 uvicorn 실행)·run(인자 확인)
  backend.app.main(create_app)·config(Settings) - 실제 앱 조립
  test_media_probe.media_bytes - 오디오 트랙 없는 작은 MP4 바이트(단위 테스트와 같은 합성 영상)
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
# 앱 폴더(backend)와 tests 폴더(test_media_probe·support)를 import 경로에 넣는다.
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from support.synthetic_server import run, serve_app  # noqa: E402


def serve(folder, port):
    """32초 실제 오디오 영상(a·b), 오디오 없는 영상(c), 3시간 초과로 등록한 영상(d)을 가진 서버를 띄운다.

    입력: folder - server.cjs 가 만든 작업 폴더(str), port - 포트(str)
    호출: support.synthetic_server.run(__main__)
    부작용: folder 에 actual-audio.mp4·no-audio.mp4·SQLite 를 만들고, 서버가 끝날 때까지 돌아오지 않는다.
    왜: 파형은 실제 디코딩한 오디오에서 계산되므로, 모양을 알 수 있는 진폭 변화를 가진 진짜 오디오가 필요하다.
        d 는 같은 32초 파일을 duration=10801(3시간 + 1초)로 등록한, 등록 길이가 실제보다 긴 영상이다.
        지금 이 영상을 이름으로 집어 검사하는 spec 은 없다(waveforms.MAX_DURATION 은 5시간이라 상한 초과도 아니다).
    """
    # av(PyAV): FFmpeg 라이브러리 바인딩으로 MP4 를 직접 인코딩한다. numpy: 프레임·오디오 샘플 배열.
    import av
    import numpy as np
    from backend.app.config import Settings
    from backend.app.main import create_app
    from test_media_probe import media_bytes
    folder = Path(folder)
    source = folder / 'actual-audio.mp4'
    # 160x90 검은 화면 32프레임(초당 1프레임) + 16kHz 모노 AAC 32초. 영상 프레임을 먼저 다 넣고 오디오를 한 프레임으로 넣는다.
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
        # 213Hz·417Hz 두 사인파를 섞은 소리(최대 진폭 0.95 로 잘림 없음)에 위 진폭 곡선을 곱한다.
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
    # (id 꼬리, 화면 이름, 파일, 등록 길이 초). a·b 는 같은 파일을 쓰고, d 는 길이만 3시간 초과로 적는다.
    videos = [('a', '수자원 AI 전략.mp4', source, 32), ('b', '현장 안전교육.mp4', source, 32),
              ('c', '오디오 없는 파일.mp4', no_audio, 1), ('d', '3시간 초과 영상.mp4', source, 10801)]

    # 앱이 뜬 직후 합성 영상 네 개를 등록해 둔다.
    async def seed(application):
        application.state.store.register([dict(id='wave-' + suffix, name=name, relative_path=name, path=path,
                                               digest=suffix * 64, duration=duration)
                                          for suffix, name, path, duration in videos])
    serve_app(create_app(Settings(root=folder), model_factory=lambda _: None), port, seed)


if __name__ == '__main__':
    run(serve)
