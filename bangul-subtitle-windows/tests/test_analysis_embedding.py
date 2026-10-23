"""Official pooling, bounded full-text encoding and local-only resource guards."""
import math
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from backend.app.analysis_embedding import HarrierEmbedding, last_token_pool
from backend.app.analysis_boundaries import BoundarySettings
from backend.app.analysis_generation import summary_conditions
from backend.app.store import DomainError


class EmbeddingTests(unittest.TestCase):
    def test_official_last_token_pool_handles_left_and_right_padding(self):
        import torch
        hidden=torch.tensor([[[1.,2.],[3.,4.],[5.,6.]],[[7.,8.],[9.,10.],[11.,12.]]])
        self.assertEqual(last_token_pool(hidden,torch.tensor([[1,1,0],[1,1,1]])).tolist(),[[3.,4.],[11.,12.]])
        self.assertEqual(last_token_pool(hidden,torch.tensor([[0,1,1],[1,1,1]])).tolist(),[[5.,6.],[11.,12.]])

    def test_long_context_has_no_token_truncation_and_returns_normalized_vectors(self):
        import torch
        batches=[]
        class Tokenizer:
            def __call__(self,texts,**options):
                self_check=options.get('truncation')
                if self_check is not False:raise AssertionError('silent truncation')
                if isinstance(texts,str):return dict(input_ids=[1]+[3]*len(texts))
                ids=[[1]+[3]*len(text) for text in texts]
                width=max(map(len,ids));batches.extend(texts)
                return dict(input_ids=torch.tensor([row+[0]*(width-len(row)) for row in ids]),
                    attention_mask=torch.tensor([[1]*len(row)+[0]*(width-len(row)) for row in ids]))
        class Model:
            def __call__(self,**batch):
                self_check=batch['use_cache']
                if self_check:raise AssertionError('KV cache not needed for embeddings')
                shape=(*batch['input_ids'].shape,2)
                return SimpleNamespace(last_hidden_state=torch.ones(shape))
        embedding=HarrierEmbedding(SimpleNamespace(cpu_threads=1))
        embedding.max_tokens=32;embedding.batch_size=2
        embedding.tokenizer=Tokenizer();embedding.model=Model()
        result=embedding.encode(['가'*150,'짧은 발화'],lambda:None)
        self.assertEqual(''.join(batches[:-1]),'가'*150)
        self.assertTrue(all(len(t)+1<=32 for t in batches))
        self.assertEqual(len(result),2)
        self.assertTrue(all(math.isclose(sum(v*v for v in row),1.,rel_tol=1e-6) for row in result))

    def test_missing_resources_and_bad_thresholds_fail_explicitly(self):
        embedding=HarrierEmbedding(SimpleNamespace(cpu_threads=1))
        with tempfile.TemporaryDirectory() as folder:
            embedding.path=Path(folder)
            self.assertFalse(embedding.readiness()['available'])
            with self.assertRaises(DomainError):embedding.start(lambda:None)
        for options in (dict(min_depth=float('nan')),dict(context_units=0),dict(max_similarity=2)):
            with self.subTest(options=options),self.assertRaises(ValueError):BoundarySettings(**options)

    def test_korean_prohibition_regression_is_rejected(self):
        row=SimpleNamespace(text='전원이 차단되었는지 확인하기 전에는 장비 안에 손을 넣으면 안 됩니다.')
        for text in ('전원이 차단된 상태에서 작업을 진행할 수 있다.','장비 안에 손을 넣는다.'):
            with self.subTest(text=text),self.assertRaises(DomainError) as error:summary_conditions(text,[row])
            self.assertEqual(error.exception.code,'UNSUPPORTED_CONDITION')
        summary_conditions('전원이 차단되었는지 확인하기 전에는 장비 안에 손을 넣으면 안 됩니다.',[row])

    def test_inference_loading_is_local_only(self):
        import json
        from backend.app.analysis_embedding import HARRIER_FILES, HARRIER_REVISION
        embedding=HarrierEmbedding(SimpleNamespace(cpu_threads=1))
        with tempfile.TemporaryDirectory() as folder:
            embedding.path=Path(folder)
            for name in HARRIER_FILES:(embedding.path/name).write_bytes(b'tampered resource')
            (embedding.path/'resource.json').write_text(json.dumps(dict(revision=HARRIER_REVISION)),encoding='utf-8')
            with patch.object(embedding,'readiness',return_value=dict(available=True)), patch('transformers.AutoModel.from_pretrained') as load:
                with self.assertRaises(DomainError):embedding.start(lambda:None)
                load.assert_not_called()
        self.assertIsNone(embedding.model)


if __name__=='__main__':unittest.main()
