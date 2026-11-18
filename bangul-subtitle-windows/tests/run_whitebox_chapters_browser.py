"""목차 구조 편집 화이트박스 검사용 분석 브라우저 서버.

run_analysis_browser 의 합성 분석 서버를 그대로 쓰되, 임베딩 대역이 입력 문장 수에 맞춰 벡터를 만들게 한다.
구조 편집(목차 나누기·합치기)으로 문장 수가 바뀌어도 고정 벡터 길이가 맞지 않아 실패하지 않게 하려는 것이다.
Playwright spec(whitebox-chapters)이 `python run_whitebox_chapters_browser.py --serve <폴더> <포트>` 로 띄운다.
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

import test_analysis_topics  # noqa: E402


class FlexibleEmbedding(test_analysis_topics.Embedding):
    def encode(self, texts, check):
        self.calls += 1
        check()
        self.metrics['texts'] = self.metrics.get('texts', 0) + len(texts)
        if self.vectors is not None and len(self.vectors) == len(texts):
            return self.vectors
        # 길이가 맞는 고정 벡터가 없으면 두 주제를 번갈아 배정한다.
        return [[1., 0.] if index % 2 == 0 else [0., 1.] for index in range(len(texts))]


# run_analysis_browser 를 불러오기 전에 바꿔 둬야 서버가 이 임베딩을 쓴다.
test_analysis_topics.Embedding = FlexibleEmbedding
from run_analysis_browser import serve  # noqa: E402

if __name__ == '__main__':
    from support.synthetic_server import run
    run(serve)
