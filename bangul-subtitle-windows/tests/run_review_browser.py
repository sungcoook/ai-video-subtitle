"""Playwright spec 이 쓰는 자막 검수 화면용 합성 서버.

사용법: `python run_review_browser.py --serve <폴더> <포트>` — tests/support/server.cjs 가 이렇게 띄운다.
60초 무음 합성 영상과 완료된 자막 작업 2개(review-a·review-b)를 가진 실제 앱(FastAPI)을 모델 추론 없이 띄운다.
운영 DB·실제 영상·모델 호출은 쓰지 않는다. (격리 Chrome CDP 검사 모드는 2026-11-02 코드 다이어트 2단계에서 삭제,
그 검사는 tests/*.spec.cjs 가 맡는다.)

언제 쓰나:
  사람이 직접 돌리는 도구가 아니다. Playwright 검사(`cd tests && npx playwright test --project <이름>`)가
  support/server.cjs 의 startServer 로 띄우고 stopServer 로 끈다. 가장 많이 쓰이는 기본 합성 서버다.
  이 서버를 띄우는 곳: compare-structure·editor-density·light-sidebar·row-layout·stage-slider-geometry·
  theme·theme-polish·web_design·whitebox-batch·whitebox-editor·whitebox-frontend·whitebox-navigation·
  whitebox-shutdown spec 과 css-snapshot.cjs.
  run_generation_browser.py·run_history_browser.py 는 main.create_app 을 감싼 뒤 이 파일의 serve 를 그대로 부른다.
필요한 것:
  앱 .venv 의 Python(BANGUL_TEST_PYTHON)과 PyAV. 모델 가중치·llama-server 는 필요 없다.
결과:
  작업 폴더(review.mp4·SQLite·server.log)는 server.cjs 가 .state/test-fixtures/<스크립트 이름>-*/ 로 만들어
  넘기고 서버를 멈출 때 지운다.

의존:
  support.synthetic_server - black_video·serve_app·run (스크립트로 실행하면 tests/ 가 sys.path 맨 앞에 있어 import 된다)
  backend.app.main(create_app)·config(Settings) - 실제 앱 조립
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))   # backend 패키지를 찾게 한다
from support.synthetic_server import black_video, run, serve_app  # noqa: E402


def serve(folder, port):
    """60초 합성 영상과 완료된 자막 작업 2개(review-a·review-b)를 가진 서버를 띄운다.

    입력: folder - server.cjs 가 만든 빈 작업 폴더(str), port - 127.0.0.1 에서 들을 포트(str)
    호출: support.synthetic_server.run(__main__), run_generation_browser.serve, run_history_browser.serve
    부작용: folder 에 review.mp4·SQLite 를 만들고, 서버가 끝날 때까지 돌아오지 않는다.
    왜: 자막 검수·편집 화면은 완료된 자막이 있어야 열리므로 STT 없이 Store 에 바로 완료 결과를 넣는다.
    """
    from backend.app.config import Settings
    from backend.app.main import create_app
    folder = Path(folder)
    source = folder / 'review.mp4'
    black_video(source, 60, silent_audio=True)

    # 합성 작업을 등록·완료해 둔다.
    # 자막은 2.5초짜리 24개(0~60초). 17번째(cues[16])는 아주 긴 문장으로 줄바꿈·겹침 검사를,
    # 18번째(cues[17])는 줄바꿈이 든 문장으로 여러 줄 표시 검사를 하게 한다.
    # model_factory 를 주고 analysis_factory 는 주지 않으므로 목차·요약 자동 생성은 꺼져 있다(main.build_services).
    async def seed(application):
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
    serve_app(create_app(Settings(root=folder), model_factory=lambda _: None), port, seed)


if __name__ == '__main__':
    run(serve)
