"""Analysis browser fixture with vectors sized for structural edit inputs."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

import test_analysis_topics


class FlexibleEmbedding(test_analysis_topics.Embedding):
    def encode(self, texts, check):
        self.calls += 1
        check()
        self.metrics['texts'] = self.metrics.get('texts', 0) + len(texts)
        if self.vectors is not None and len(self.vectors) == len(texts):
            return self.vectors
        return [[1., 0.] if i % 2 == 0 else [0., 1.] for i in range(len(texts))]


test_analysis_topics.Embedding = FlexibleEmbedding
from run_analysis_browser import serve

if __name__ == '__main__':
    serve(sys.argv[-2], sys.argv[-1])
