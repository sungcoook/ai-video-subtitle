"""목차 구조 편집 화이트박스 검사용 분석 브라우저 서버.

run_analysis_browser 의 합성 분석 서버를 그대로 쓰되, 임베딩 대역이 입력 문장 수에 맞춰 벡터를 만들게 한다.
구조 편집(목차 나누기·합치기)으로 문장 수가 바뀌어도 고정 벡터 길이가 맞지 않아 실패하지 않게 하려는 것이다.
Playwright spec(whitebox-chapters)이 `python run_whitebox_chapters_browser.py --serve <폴더> <포트>` 로 띄운다.
css-snapshot.cjs 의 'chapters' 화면 검사도 이 서버를 쓴다.
참고(지금 코드 기준): test_analysis_topics.Embedding 자체가 이제 vectors 를 문장 순서대로 돌려 가며 주므로
(index % len(vectors)) 길이가 달라도 실패하지 않는다. run_analysis_browser 가 주는 두 벡터 [[1,0],[0,1]] 에서는
FlexibleEmbedding 과 결과가 같다. 이 파일은 그 대역이 예전처럼 바뀌어도 화이트박스 검사가 흔들리지 않게 남아 있다.

필요한 것: 앱 .venv 의 Python(BANGUL_TEST_PYTHON)과 PyAV. 모델 가중치는 필요 없다.
결과: 작업 폴더는 support/server.cjs 가 .state/test-fixtures/run_whitebox_chapters_browser-*/ 로 만들고 멈출 때 지운다.

의존: test_analysis_topics(Embedding 대역을 바꿔 끼운다), run_analysis_browser.serve(합성 분석 서버),
      support.synthetic_server.run(--serve 인자 확인)
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
# 앱 폴더(backend)와 tests 폴더(test_analysis_topics·run_analysis_browser·support)를 import 경로에 넣는다.
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

import test_analysis_topics  # noqa: E402


class FlexibleEmbedding(test_analysis_topics.Embedding):
    """입력 문장 수에 맞춰 벡터를 만드는 Harrier 임베딩 대역.

    호출: run_analysis_browser.serve 의 BrowserModel 이 Embedding([[1., 0.], [0., 1.]]) 로 만들고,
          목차 분석(analysis_anchor.window_signal)이 encode 를 부른다.
    """

    def encode(self, texts, check):
        """texts(문장 목록)마다 2차원 벡터 하나를 돌려준다. 호출 수·문장 수를 metrics 에 쌓는다."""
        self.calls += 1
        check()
        self.metrics['texts'] = self.metrics.get('texts', 0) + len(texts)
        if self.vectors is not None and len(self.vectors) == len(texts):
            return self.vectors
        # 길이가 맞는 고정 벡터가 없으면 두 주제를 번갈아 배정한다.
        return [[1., 0.] if index % 2 == 0 else [0., 1.] for index in range(len(texts))]


# run_analysis_browser 를 불러오기 전에 바꿔 둬야 서버가 이 임베딩을 쓴다.
# (엄밀히는 serve() 가 함수 안에서 `from test_analysis_topics import Embedding` 을 하므로 serve 를 부르기 전이면 된다.
#  모듈 속성을 바꾸므로 같은 프로세스에서 그 뒤에 Embedding 을 읽는 곳은 모두 이 클래스를 받는다.)
test_analysis_topics.Embedding = FlexibleEmbedding
from run_analysis_browser import serve  # noqa: E402

if __name__ == '__main__':
    from support.synthetic_server import run
    run(serve)
