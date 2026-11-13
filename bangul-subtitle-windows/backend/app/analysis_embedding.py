"""
analysis_embedding.py - 목차 경계용 Harrier(microsoft/harrier-oss-v1-270m) 임베딩. 로컬 파일만 쓴다.

전체 흐름에서의 위치:
  LlamaTextModel.embedding 으로 하나 만들어지고, analysis_topics.analyze 가 경계 계산 동안만 연다.
  analysis_anchor.window_signal 이 encode(texts, check) 로 창 텍스트 벡터를 받는다.
  준비 파일은 prepare_analysis.py 가 models/harrier 에 내려받는다(추론 중 다운로드는 없다).

원칙 (근거: docs/history/HARRIER_QWEN35_DESIGN.md "의미 분할 알고리즘과 근거" 2번 — 임베딩 방식은 그대로다):
  1. 고정 snapshot(리비전·파일별 SHA256)을 처음 열 때 전부 확인한다. 파일 서명이 같으면 다시 하지 않는다.
  2. 공식 방식: float32, last-token pooling, L2 정규화. 양쪽 모두 "문서"라 검색 질의 지시문은 붙이지 않는다.
  3. 긴 문맥은 자르지 않는다. 토큰 한도(기본 512)를 넘으면 반으로 나눠 따로 인코딩하고,
     조각 벡터를 토큰 수로 가중 합한 뒤 다시 L2 정규화한다.
  4. 설정(batch 4, 토큰 512, 스레드 수)은 fingerprint 에 들어가 목차 지문을 바꾼다.
  5. 장치: compute_device 가 허용하면 GPU 로 옮겨 계산하고, 옮기기·계산이 실패하면 CPU 로 다시 한다(ENGINEERING 5.5).
     dtype 은 GPU 에서도 float32 이고 장치는 fingerprint 에 넣지 않는다(장치가 바뀌어도 기존 목차가 그대로 유효하다).

의존:
    torch, transformers (지연 import: 앱 시작을 무겁게 하지 않는다)
    compute_device      - use('embedding')·disable
"""
import gc
import hashlib
import json
import logging
import os
from pathlib import Path
import time

from . import compute_device
from .config import ROOT
from .diagnostics import describe
from .errors import DomainError

HARRIER_REPO = 'microsoft/harrier-oss-v1-270m'
HARRIER_REVISION = '31de22b673913c7d658c0f03f792d77c2dcf8ebd'
HARRIER_BYTES = 536221640   # model.safetensors 크기(준비 여부 빠른 확인용)
HARRIER_HASHES = {
    'config.json': 'f77ed9972d4c5d69e58c4e1ee831d8e38bdbacfa358dfe0ce9a9d1885528976c',
    'tokenizer.json': '6852f8d561078cc0cebe70ca03c5bfdd0d60a45f9d2e0e1e4cc05b68e9ec329e',
    'tokenizer_config.json': '0227c7691ee78ae2e96b0cb7088a29caa74edb7be592d36d9479086b0bac403d',
    'special_tokens_map.json': '2f7b0adf4fb469770bb1490e3e35df87b1dc578246c5e7e6fc76ecf33213a397',
    'model.safetensors': '90933b6826b61afd9331e0ebe3c0598b421a32eda5fb301a114fe36f306cb51a',
}
HARRIER_FILES = tuple(HARRIER_HASHES)
HARRIER_SHA = HARRIER_HASHES['model.safetensors']

DEFAULT_BATCH_SIZE = '4'         # SUBTITLE_EMBEDDING_BATCH_SIZE 기본값(허용 1~64)
DEFAULT_MAX_TOKENS = '512'       # SUBTITLE_EMBEDDING_MAX_TOKENS 기본값(허용 32~32768)
HASH_BLOCK_BYTES = 8 * 1024 * 1024


def last_token_pool(hidden, mask):
    """각 문장의 마지막 실제 토큰 위치의 hidden state(Harrier 공식 pooling).

    모든 행의 마지막 칸이 실제 토큰이면(왼쪽 padding) 마지막 열을 그대로 쓰고,
    아니면(오른쪽 padding) 행마다 길이 - 1 위치를 고른다.
    """
    import torch
    if bool((mask[:, -1].sum() == mask.shape[0]).item()):
        return hidden[:, -1]
    lengths = mask.sum(dim=1) - 1
    return hidden[torch.arange(hidden.shape[0], device=hidden.device), lengths]


class HarrierEmbedding:
    """Harrier 모델·토크나이저를 필요할 때 열고(start) 다 쓰면 닫는(close) 임베딩기.

    metrics: load_seconds·embedding_seconds·batches·texts 누적. analyze 가 전후 차이를 진단에 남긴다.
    """

    def __init__(self, settings):
        self.path = Path(os.getenv('SUBTITLE_EMBEDDING_MODEL', str(ROOT / 'models/harrier')))
        self.threads = max(1, settings.cpu_threads)
        self.batch_size = int(os.getenv('SUBTITLE_EMBEDDING_BATCH_SIZE', DEFAULT_BATCH_SIZE))
        self.max_tokens = int(os.getenv('SUBTITLE_EMBEDDING_MAX_TOKENS', DEFAULT_MAX_TOKENS))
        if not 1 <= self.batch_size <= 64 or not 32 <= self.max_tokens <= 32768:
            raise ValueError('invalid Harrier batch/token limit')
        self.model = self.tokenizer = None
        self.device = 'cpu'   # 지금 모델이 올라간 장치('cuda'·'cpu')
        self.verified = None
        self.metrics = dict(load_seconds=0., embedding_seconds=0., batches=0, texts=0)

    @property
    def fingerprint(self):
        """임베딩 방식 지문. analysis_topics.fingerprint 에 들어간다."""
        return hashlib.sha256(json.dumps(dict(repo=HARRIER_REPO, revision=HARRIER_REVISION,
            sha256=HARRIER_SHA, pooling='last-token', normalization='L2', instruction='none-documents',
            dtype='float32', batch=self.batch_size, tokens=self.max_tokens, threads=self.threads),
            sort_keys=True).encode()).hexdigest()

    def readiness(self):
        """필요한 파일과 resource.json 이 있고 가중치 크기가 맞는지. reason 은 화면 안내 문구다."""
        ready = all((self.path / name).is_file() for name in (*HARRIER_FILES, 'resource.json'))
        ready = ready and (self.path / 'model.safetensors').stat().st_size == HARRIER_BYTES
        return dict(available=ready, model=HARRIER_REPO,
                    reason=None if ready else '목차 임베딩 모델을 준비해주세요. 앱을 다시 시작하면 자동으로 준비합니다.')

    def _verify_snapshot(self, check):
        """resource.json 리비전과 모든 파일의 SHA256 을 확인한다(가중치 파일만이 아니라 snapshot 전체)."""
        manifest = json.loads((self.path / 'resource.json').read_text(encoding='utf-8'))
        if manifest['revision'] != HARRIER_REVISION:
            raise ValueError('revision mismatch')
        signature = tuple((name, (self.path / name).stat().st_size,
                           (self.path / name).stat().st_mtime_ns) for name in HARRIER_FILES)
        if self.verified == signature:
            return
        for name in HARRIER_FILES:
            digest = hashlib.sha256()
            with (self.path / name).open('rb') as stream:
                while block := stream.read(HASH_BLOCK_BYTES):
                    check()
                    digest.update(block)
            if digest.hexdigest() != HARRIER_HASHES[name]:
                raise ValueError('snapshot hash mismatch')
        if manifest['sha256']['model.safetensors'] != HARRIER_SHA:
            raise ValueError('weight identity mismatch')
        self.verified = signature

    def start(self, check):
        """모델을 연다(이미 열려 있으면 그대로). 준비 안 됨 409, 로딩 실패 503, 취소는 그대로 올린다."""
        if self.model is not None:
            return
        check()
        began = time.perf_counter()
        if not self.readiness()['available']:
            raise DomainError(self.readiness()['reason'], 409)
        try:
            import torch
            from transformers import AutoModel, AutoTokenizer
            self._verify_snapshot(check)
            torch.set_num_threads(self.threads)
            self.tokenizer = AutoTokenizer.from_pretrained(self.path, local_files_only=True, trust_remote_code=False)
            self.model = AutoModel.from_pretrained(self.path, local_files_only=True,
                trust_remote_code=False, dtype=torch.float32, attn_implementation='eager').eval()
            if compute_device.use('embedding'):
                self._move_to_gpu(torch)
        except (InterruptedError, KeyboardInterrupt):
            self.close()
            raise
        except Exception:
            self.close()
            raise DomainError('Harrier 임베딩 모델을 불러오지 못했습니다. 모델 준비와 메모리를 확인해주세요.', 503) from None
        check()
        self.metrics['load_seconds'] += time.perf_counter() - began

    def _move_to_gpu(self, torch):
        """CPU 에 올린 모델을 GPU 로 옮긴다. 못 옮기면 GPU 임베딩을 끄고 CPU 에 그대로 둔다.

        주의: .to('cuda') 가 도중에 실패하면(VRAM 부족 등) 일부 가중치만 GPU 에 남으므로 CPU 로 되돌린다.
        """
        try:
            if not torch.cuda.is_available():
                raise RuntimeError('torch.cuda.is_available() is False')
            self.model = self.model.to('cuda')
            self.device = 'cuda'
        except Exception as exc:
            compute_device.disable('embedding', describe(exc))
            self.model = self.model.to('cpu')

    def _token_count(self, text):
        return len(self.tokenizer(text, truncation=False)['input_ids'])

    def _pieces(self, text):
        """토큰 한도를 넘는 조각을 반씩 나누기를 반복한 조각 목록(원문 글자를 버리지 않는다)."""
        pieces = [text]
        while any(self._token_count(piece) > self.max_tokens for piece in pieces):
            split = []
            for piece in pieces:
                if self._token_count(piece) > self.max_tokens:
                    if len(piece) < 2:
                        raise DomainError('임베딩 문맥 한도가 너무 작습니다.', 409)
                    middle = len(piece) // 2
                    split.extend([piece[:middle], piece[middle:]])
                else:
                    split.append(piece)
            pieces = split
        return pieces

    def encode(self, texts, check):
        """texts 각각의 L2 정규화 벡터 목록(list[list[float]], 입력 순서).

        실패: 모델 계산 오류 503(원본 자막은 그대로), 한 글자도 한도를 넘으면 409. 취소는 그대로 올린다.
        """
        self.start(check)
        import torch
        import torch.nn.functional as F
        began = time.perf_counter()
        # ── 1. 긴 문맥을 토큰 한도 안 조각으로 (자르지 않는다) ──
        chunks, owners = [], []
        for index, text in enumerate(texts):
            check()
            pieces = self._pieces(text)
            chunks.extend(pieces)
            owners.extend([index] * len(pieces))
        # ── 2. batch 단위 인코딩 → 원래 문맥별 토큰 수 가중 합 → 다시 정규화 ──
        #    GPU 계산이 실패하면 GPU 임베딩을 끄고 CPU 로 처음부터 한 번만 다시 계산한다(취소가 먼저다).
        for attempt in (0, 1):
            sums = [None] * len(texts)
            try:
                with torch.inference_mode():
                    for at in range(0, len(chunks), self.batch_size):
                        check()
                        batch = self.tokenizer(chunks[at:at + self.batch_size], padding=True,
                                               truncation=False, return_tensors='pt')
                        if self.device == 'cuda':
                            batch = {name: tensor.to('cuda') for name, tensor in batch.items()}
                        output = self.model(**batch, use_cache=False)
                        vectors = F.normalize(last_token_pool(output.last_hidden_state, batch['attention_mask']),
                                              p=2, dim=1)
                        for offset, vector in enumerate(vectors):
                            owner = owners[at + offset]
                            weight = int(batch['attention_mask'][offset].sum())
                            if sums[owner] is None:
                                sums[owner] = vector * weight
                            else:
                                sums[owner] = sums[owner] + vector * weight
                        self.metrics['batches'] += 1
                result = [F.normalize(value, p=2, dim=0).tolist() for value in sums]
                break
            except InterruptedError:
                raise
            except Exception as exc:
                if attempt or self.device != 'cuda':
                    raise DomainError('Harrier 의미 분석에 실패했습니다. 원본 자막은 보존됩니다.', 503) from None
                check()
                compute_device.disable('embedding', describe(exc))
                self.close()
                self.start(check)
        self.metrics['texts'] += len(texts)
        self.metrics['embedding_seconds'] += time.perf_counter() - began
        return result

    def close(self):
        """모델·토크나이저를 놓고 GC 로 메모리를 돌려준다(Qwen 을 올리기 전에 부른다). 여러 번 불러도 된다."""
        used_gpu = self.device == 'cuda'
        self.model = self.tokenizer = None
        self.device = 'cpu'
        gc.collect()
        if used_gpu:
            # torch 가 붙잡아 둔 VRAM 을 돌려준다. 실패해도 닫기 자체는 성공으로 둔다(Worker 가 닫기 실패를 장애로 본다).
            try:
                import torch
                torch.cuda.empty_cache()
            except Exception as exc:
                logging.warning('GPU embedding cache release failed (%s)', describe(exc))
