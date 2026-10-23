"""Pinned local-only Harrier CPU embeddings with official pooling/normalization."""
import gc
import hashlib
import json
import os
from pathlib import Path
import time

from .config import ROOT
from .errors import DomainError

HARRIER_REPO = 'microsoft/harrier-oss-v1-270m'
HARRIER_REVISION = '31de22b673913c7d658c0f03f792d77c2dcf8ebd'
HARRIER_BYTES = 536221640
HARRIER_SHA = '90933b6826b61afd9331e0ebe3c0598b421a32eda5fb301a114fe36f306cb51a'
HARRIER_HASHES = {'config.json': 'f77ed9972d4c5d69e58c4e1ee831d8e38bdbacfa358dfe0ce9a9d1885528976c', 'tokenizer.json': '6852f8d561078cc0cebe70ca03c5bfdd0d60a45f9d2e0e1e4cc05b68e9ec329e', 'tokenizer_config.json': '0227c7691ee78ae2e96b0cb7088a29caa74edb7be592d36d9479086b0bac403d', 'special_tokens_map.json': '2f7b0adf4fb469770bb1490e3e35df87b1dc578246c5e7e6fc76ecf33213a397', 'model.safetensors': '90933b6826b61afd9331e0ebe3c0598b421a32eda5fb301a114fe36f306cb51a'}
HARRIER_FILES = ('config.json', 'tokenizer.json', 'tokenizer_config.json',
                 'special_tokens_map.json', 'model.safetensors')


def last_token_pool(hidden, mask):
    import torch
    if bool((mask[:, -1].sum() == mask.shape[0]).item()):
        return hidden[:, -1]
    lengths = mask.sum(dim=1) - 1
    return hidden[torch.arange(hidden.shape[0], device=hidden.device), lengths]


class HarrierEmbedding:
    def __init__(self, settings):
        self.path = Path(os.getenv('SUBTITLE_EMBEDDING_MODEL', str(ROOT / 'models/harrier')))
        self.threads = max(1, settings.cpu_threads)
        self.batch_size = int(os.getenv('SUBTITLE_EMBEDDING_BATCH_SIZE', '4'))
        self.max_tokens = int(os.getenv('SUBTITLE_EMBEDDING_MAX_TOKENS', '512'))
        if not 1 <= self.batch_size <= 64 or not 32 <= self.max_tokens <= 32768:
            raise ValueError('invalid Harrier batch/token limit')
        self.model = self.tokenizer = None
        self.verified = None
        self.metrics = dict(load_seconds=0., embedding_seconds=0., batches=0, texts=0)

    @property
    def fingerprint(self):
        return hashlib.sha256(json.dumps(dict(repo=HARRIER_REPO, revision=HARRIER_REVISION,
            sha256=HARRIER_SHA, pooling='last-token', normalization='L2', instruction='none-documents',
            dtype='float32', batch=self.batch_size, tokens=self.max_tokens, threads=self.threads),
            sort_keys=True).encode()).hexdigest()

    def readiness(self):
        ready = all((self.path/name).is_file() for name in (*HARRIER_FILES, 'resource.json'))
        ready = ready and (self.path/'model.safetensors').stat().st_size == HARRIER_BYTES
        return dict(available=ready, model=HARRIER_REPO,
                    reason=None if ready else '목차 임베딩 모델을 준비해주세요. 앱을 다시 시작하면 자동으로 준비합니다.')

    def start(self, check):
        if self.model is not None:
            return
        check()
        began = time.perf_counter()
        if not self.readiness()['available']:
            raise DomainError(self.readiness()['reason'], 409)
        try:
            import torch
            from transformers import AutoModel, AutoTokenizer
            # Verify the complete prepared snapshot, not only the large weight file.
            manifest = json.loads((self.path/'resource.json').read_text(encoding='utf-8'))
            if manifest['revision'] != HARRIER_REVISION:
                raise ValueError('revision mismatch')
            signature = tuple((name, (self.path/name).stat().st_size,
                               (self.path/name).stat().st_mtime_ns) for name in HARRIER_FILES)
            if self.verified != signature:
                for name in HARRIER_FILES:
                    digest = hashlib.sha256()
                    with (self.path/name).open('rb') as stream:
                        while block := stream.read(8*1024*1024):
                            check(); digest.update(block)
                    if digest.hexdigest() != HARRIER_HASHES[name]:
                        raise ValueError('snapshot hash mismatch')
                if manifest['sha256']['model.safetensors'] != HARRIER_SHA:
                    raise ValueError('weight identity mismatch')
                self.verified = signature
            torch.set_num_threads(self.threads)
            self.tokenizer = AutoTokenizer.from_pretrained(self.path, local_files_only=True, trust_remote_code=False)
            self.model = AutoModel.from_pretrained(self.path, local_files_only=True,
                trust_remote_code=False, dtype=torch.float32, attn_implementation='eager').eval()
        except (InterruptedError, KeyboardInterrupt):
            self.close(); raise
        except Exception:
            self.close()
            raise DomainError('Harrier 임베딩 모델을 불러오지 못했습니다. 모델 준비와 메모리를 확인해주세요.', 503) from None
        check()
        self.metrics['load_seconds'] += time.perf_counter()-began

    def encode(self, texts, check):
        self.start(check)
        import torch
        import torch.nn.functional as F
        began = time.perf_counter()
        # Both sides are source documents, not asymmetric retrieval queries.
        # Oversized contexts are fully encoded in bounded token pieces, never truncated.
        chunks, owners = [], []
        for i, text in enumerate(texts):
            check()
            pieces = [text]
            while any(len(self.tokenizer(t, truncation=False)['input_ids']) > self.max_tokens for t in pieces):
                split = []
                for piece in pieces:
                    if len(self.tokenizer(piece, truncation=False)['input_ids']) > self.max_tokens:
                        if len(piece)<2:raise DomainError('임베딩 문맥 한도가 너무 작습니다.', 409)
                        middle=len(piece)//2;split.extend([piece[:middle],piece[middle:]])
                    else:split.append(piece)
                pieces=split
            chunks.extend(pieces);owners.extend([i]*len(pieces))
        sums = [None]*len(texts)
        try:
            with torch.inference_mode():
                for at in range(0, len(chunks), self.batch_size):
                    check()
                    batch = self.tokenizer(chunks[at:at+self.batch_size], padding=True,
                                           truncation=False, return_tensors='pt')
                    output = self.model(**batch, use_cache=False)
                    vectors = F.normalize(last_token_pool(output.last_hidden_state, batch['attention_mask']), p=2, dim=1)
                    for offset, vector in enumerate(vectors):
                        owner = owners[at+offset]
                        weight = int(batch['attention_mask'][offset].sum())
                        sums[owner] = vector*weight if sums[owner] is None else sums[owner]+vector*weight
                    self.metrics['batches'] += 1
            result = [F.normalize(value, p=2, dim=0).tolist() for value in sums]
        except InterruptedError:
            raise
        except Exception:
            raise DomainError('Harrier 의미 분석에 실패했습니다. 원본 자막은 보존됩니다.', 503) from None
        self.metrics['texts'] += len(texts)
        self.metrics['embedding_seconds'] += time.perf_counter()-began
        return result

    def close(self):
        self.model = self.tokenizer = None
        gc.collect()
