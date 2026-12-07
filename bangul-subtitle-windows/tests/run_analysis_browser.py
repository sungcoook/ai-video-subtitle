"""Playwright spec 이 쓰는 목차·전체 요약 화면용 합성 서버.

사용법: `python run_analysis_browser.py --serve <폴더> <포트>` — tests/support/server.cjs 가 이렇게 띄운다.
실제 앱(FastAPI)을 모델 추론 없이 합성 데이터로 띄우며 운영 DB·실제 영상·모델 호출은 쓰지 않는다.
(격리 Chrome CDP 검사 모드는 2026-11-02 코드 다이어트 2단계에서 삭제, 그 검사는 tests/*.spec.cjs 가 맡는다.)

언제 쓰나:
  사람이 직접 돌리는 도구가 아니다. Playwright 검사(`cd tests && npx playwright test --project <이름>`)가
  support/server.cjs 의 startServer 로 띄우고 끝나면 stopServer 로 끈다. 이 서버를 띄우는 곳:
  theme.spec.cjs, web_design.spec.cjs, whitebox-batch.spec.cjs(목차 묶음 ZIP 검사).
  run_whitebox_chapters_browser.py 는 임베딩 대역만 바꾼 뒤 이 파일의 serve 를 그대로 쓴다.
필요한 것:
  앱 .venv 의 Python(BANGUL_TEST_PYTHON 으로 지정, 없으면 PATH 의 python)과 PyAV(합성 영상 만들기).
  모델 가중치·llama-server·Chrome 은 이 서버에 필요 없다(브라우저는 spec 쪽이 띄운다).
결과:
  작업 폴더(합성 영상·SQLite·server.log)는 server.cjs 가 .state/test-fixtures/run_analysis_browser-*/ 로 만들어
  넘기고, 서버를 멈출 때 지운다. 이 스크립트가 따로 남기는 파일은 없다.

의존:
  support.synthetic_server - black_video(검은 화면 영상), serve_app(lifespan 안에서 seed 후 uvicorn 실행), run(인자 확인)
  backend.app.main(create_app)·config(Settings) - 실제 앱 조립
  test_analysis.Model, test_analysis_topics.Embedding - 목차 모델·임베딩 대역(단위 테스트와 같은 가짜 객체)
  summary_fixtures.answer - 요약 스키마('summary'+'tags') 응답 대역
"""
import asyncio   # seed 안에서 Worker 큐 대기를 스레드로 넘긴다(asyncio.to_thread)
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
# 앱 폴더(backend 패키지)와 tests 폴더(test_analysis·summary_fixtures·support)를 import 경로에 넣는다.
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from support.synthetic_server import black_video, run, serve_app  # noqa: E402


def serve(folder, port):
    """목차 분석·전체 요약까지 끝난 합성 영상 2개(browser-a·browser-b)를 가진 서버를 띄운다.

    입력: folder - server.cjs 가 만든 빈 작업 폴더(str), port - 127.0.0.1 에서 들을 포트(str)
    호출: support.synthetic_server.run(이 파일과 run_whitebox_chapters_browser.py 의 __main__)
    부작용: folder 에 fixture.mp4·SQLite 를 만들고, 끝날 때까지 돌아오지 않는다(uvicorn 실행).
    왜: 목차·요약 화면은 결과가 있어야 그려지므로, 모델 대역으로 실제 Worker 경로를 한 번 돌려 결과를 DB 에 남긴다.
    """
    # 함수 안에서 import 한다: run() 이 인자를 확인한 뒤에만 무거운 앱 모듈을 불러오고,
    # run_whitebox_chapters_browser 가 test_analysis_topics.Embedding 을 바꿔 둔 뒤에 읽히게 한다.
    from backend.app.main import create_app
    from backend.app.config import Settings
    from test_analysis import Model
    from test_analysis_topics import Embedding

    class BrowserModel(Model):
        """목차 분석은 test_analysis.Model, 요약 스키마는 summary_fixtures.answer 로 답하는 모델 대역."""
        def __init__(self, settings):
            super().__init__(settings)
            self.split = True   # 압축 텍스트 줄마다 anchor 를 인용해 자막 두 줄이 목차 둘이 된다
            self.embedding = Embedding([[1., 0.], [0., 1.]])

        def generate(self, prompt, schema, check):
            """요약 요청이면 summary_fixtures.answer, 목차 요청이면 부모 대역의 답에 고정 제목을 넣어 돌려준다.

            제목은 구간 순서(LABEL 프롬프트의 '순서: N번 구간')로 정해, 화면 검사가 늘 같은 제목을 보게 한다.
            """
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
    black_video(source, 60)

    # 앱이 뜬 직후 자막 완료 → 목차 분석 요청 → 요약 복구 → 큐가 빌 때까지 기다린다.
    # digest 는 가짜 SHA256(64자), 같은 영상 파일을 두 작업이 함께 쓴다.
    # summaries.recover() 가 STT 완료 때 남은 요약 요청을 Worker 큐에 올리고, queue.join 으로 목차·요약이 다
    # 끝난 뒤에야 lifespan 이 끝나 서버가 응답을 시작한다(server.cjs 의 /api/config 대기가 곧 결과 준비 대기다).
    async def seed(application):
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
    # model_factory 는 STT 모델 자리(쓰지 않음). 목차·요약 모두 BrowserModel 이고, 요약 자동 생성을 강제로 켠다
    # (model_factory 를 주면 기본값이 꺼짐이기 때문이다, main.build_services).
    app = create_app(Settings(root=folder), model_factory=lambda _: None, analysis_factory=BrowserModel,
                     summary_factory=BrowserModel, summary_auto_enabled=True)
    serve_app(app, port, seed)


if __name__ == '__main__':
    run(serve)
