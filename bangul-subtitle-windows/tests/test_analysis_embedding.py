"""
test_analysis_embedding.py - Harrier 임베딩의 공식 last-token pooling·잘림 없는 긴 문장 인코딩·로컬 전용 로딩 계약.

무엇을 고정하나:
  1. last_token_pool 은 왼쪽·오른쪽 패딩 모두에서 실제 마지막 토큰의 은닉 상태를 고른다(공식 구현과 같음).
  2. 긴 문장도 토큰을 조용히 자르지 않고(truncation=False) 최대 길이 안으로 나눠 인코딩하며,
     KV 캐시를 쓰지 않고, 결과 벡터는 길이 1로 정규화된다.
  3. 자원이 없거나 경계 임계값이 잘못되면 명시적으로 실패한다.
  4. 추론 로딩은 로컬 파일만 쓰며, 해시가 맞지 않는 파일이면 transformers 로딩 전에 거부한다.
왜: 잘린 임베딩은 긴 자막의 뒷부분을 무시해 목차 경계를 틀리게 만든다. 네트워크 로딩은 오프라인 실행(R-15)을 깬다.

가짜 객체:
  Tokenizer·Model(테스트 안 지역 클래스) - transformers 토크나이저·모델을 흉내 낸다.
    잘림 옵션이나 KV 캐시를 켜면 AssertionError 를 내서 금지 조건을 검사한다.
"""
import json
import math
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from backend.app.analysis_embedding import HARRIER_FILES, HARRIER_REVISION, HarrierEmbedding, last_token_pool
from backend.app.analysis_boundaries import BoundarySettings
from backend.app.errors import DomainError


class EmbeddingTests(unittest.TestCase):
    def test_official_last_token_pool_handles_left_and_right_padding(self):
        """오른쪽 패딩이면 마스크의 마지막 1 위치, 왼쪽 패딩이면 맨 끝 토큰을 고른다."""
        import torch
        hidden = torch.tensor([
            [[1., 2.], [3., 4.], [5., 6.]],
            [[7., 8.], [9., 10.], [11., 12.]],
        ])
        right_padded = torch.tensor([[1, 1, 0], [1, 1, 1]])
        left_padded = torch.tensor([[0, 1, 1], [1, 1, 1]])
        self.assertEqual(last_token_pool(hidden, right_padded).tolist(), [[3., 4.], [11., 12.]])
        self.assertEqual(last_token_pool(hidden, left_padded).tolist(), [[5., 6.], [11., 12.]])

    def test_long_context_has_no_token_truncation_and_returns_normalized_vectors(self):
        """150자 문장을 32토큰 한도로 나눠 모두 인코딩하고, 결과는 정규화된 벡터 2개다."""
        import torch
        batches = []

        class Tokenizer:
            def __call__(self, texts, **options):
                if options.get('truncation') is not False:
                    raise AssertionError('silent truncation')
                if isinstance(texts, str):
                    return dict(input_ids=[1] + [3] * len(texts))
                ids = [[1] + [3] * len(text) for text in texts]
                width = max(map(len, ids))
                batches.extend(texts)
                return dict(
                    input_ids=torch.tensor([row + [0] * (width - len(row)) for row in ids]),
                    attention_mask=torch.tensor([[1] * len(row) + [0] * (width - len(row)) for row in ids]),
                )

        class Model:
            def __call__(self, **batch):
                if batch['use_cache']:
                    raise AssertionError('KV cache not needed for embeddings')
                shape = (*batch['input_ids'].shape, 2)
                return SimpleNamespace(last_hidden_state=torch.ones(shape))

        embedding = HarrierEmbedding(SimpleNamespace(cpu_threads=1))
        embedding.max_tokens = 32
        embedding.batch_size = 2
        embedding.tokenizer = Tokenizer()
        embedding.model = Model()
        result = embedding.encode(['가' * 150, '짧은 발화'], lambda: None)
        self.assertEqual(''.join(batches[:-1]), '가' * 150)
        self.assertTrue(all(len(text) + 1 <= 32 for text in batches))
        self.assertEqual(len(result), 2)
        self.assertTrue(all(math.isclose(sum(value * value for value in row), 1., rel_tol=1e-6)
                            for row in result))

    def test_missing_resources_and_bad_thresholds_fail_explicitly(self):
        """빈 자원 폴더는 사용 불가로 보고, NaN·0·범위 밖 임계값은 ValueError 다."""
        embedding = HarrierEmbedding(SimpleNamespace(cpu_threads=1))
        with tempfile.TemporaryDirectory() as folder:
            embedding.path = Path(folder)
            self.assertFalse(embedding.readiness()['available'])
            with self.assertRaises(DomainError):
                embedding.start(lambda: None)
        for options in (dict(min_depth=float('nan')), dict(context_units=0), dict(max_similarity=2)):
            with self.subTest(options=options), self.assertRaises(ValueError):
                BoundarySettings(**options)

    def test_inference_loading_is_local_only(self):
        """변조된 자원 파일이면 transformers 로딩을 부르기 전에 거부한다."""
        embedding = HarrierEmbedding(SimpleNamespace(cpu_threads=1))
        with tempfile.TemporaryDirectory() as folder:
            embedding.path = Path(folder)
            for name in HARRIER_FILES:
                (embedding.path / name).write_bytes(b'tampered resource')
            (embedding.path / 'resource.json').write_text(
                json.dumps(dict(revision=HARRIER_REVISION)), encoding='utf-8')
            with patch.object(embedding, 'readiness', return_value=dict(available=True)), \
                    patch('transformers.AutoModel.from_pretrained') as load:
                with self.assertRaises(DomainError):
                    embedding.start(lambda: None)
                load.assert_not_called()
        self.assertIsNone(embedding.model)


if __name__ == '__main__':
    unittest.main()
