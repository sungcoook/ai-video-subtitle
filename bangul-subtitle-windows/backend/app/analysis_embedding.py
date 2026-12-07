"""
analysis_embedding.py - 목차 경계용 Harrier(microsoft/harrier-oss-v1-270m) 임베딩. 로컬 파일만 쓴다.

전체 흐름에서의 위치:
  LlamaTextModel.__init__ 이 HarrierEmbedding 하나를 만들어 model.embedding 으로 들고 있는다(만들 때는 모델을 읽지 않는다).
  analysis_topics.analyze 가 창 신호 단계에서만 쓴다: Qwen 을 내린 뒤 analysis_anchor.window_signal 이
  encode(texts, check) 로 창 텍스트 벡터를 받고(이때 start 가 모델을 연다), 끝나면 analyze 가 close 로 닫는다.
  벡터 자체는 저장하지 않는다. 벡터로 만든 창 신호(시각·점수)만 목차 체크포인트에 남고,
  결과에는 출처(embedding_provenance: 저장소·리비전·SHA256)만 기록된다.
  준비 파일은 prepare_analysis.py 가 models/harrier 에 내려받는다(추론 중 다운로드는 없다).
  화면의 "목차 임베딩 모델을 준비해주세요" 안내는 readiness() 의 reason 문구다(LlamaTextModel.readiness 가 함께 돌려준다).

원칙 (pooling·정규화의 근거: docs/history/HARRIER_QWEN35_DESIGN.md "생성·모델·메모리". 그 문서의 경계 계산 방식은
      지금 쓰지 않고 analysis_anchor.window_signal 이 대신한다):
  1. 고정 snapshot(리비전·파일별 SHA256)을 처음 열 때 전부 확인한다. 파일 서명이 같으면 다시 하지 않는다.
  2. 공식 방식: float32, last-token pooling, L2 정규화. 양쪽 모두 "문서"라 검색 질의 지시문은 붙이지 않는다.
  3. 긴 문맥은 자르지 않는다. 토큰 한도(기본 512)를 넘으면 반으로 나눠 따로 인코딩하고,
     조각 벡터를 토큰 수로 가중 합한 뒤 다시 L2 정규화한다.
  4. 설정(batch 4, 토큰 512, 스레드 수)은 fingerprint 에 들어가 목차 지문을 바꾼다.
  5. 장치: compute_device 가 허용하면 GPU 로 옮겨 계산하고, 옮기기·계산이 실패하면 CPU 로 다시 한다(ENGINEERING 5.5).
     dtype 은 GPU 에서도 float32 이고 장치는 fingerprint 에 넣지 않는다(장치가 바뀌어도 기존 목차가 그대로 유효하다).
  6. 로컬 파일만 읽는다(local_files_only=True, trust_remote_code=False). 모델 폴더 안의 코드를 실행하지 않는다.
  7. 메모리: Qwen(llama-server)과 동시에 올리지 않는다. 호출하는 쪽이 Qwen 을 먼저 닫고, 다 쓰면 이 모델을 닫는다.

주요 공개 이름:
    HarrierEmbedding           - 임베딩기. readiness / start / encode / close, fingerprint, metrics
    last_token_pool            - 마지막 실제 토큰의 hidden state 를 고르는 pooling 함수
    HARRIER_REPO·HARRIER_REVISION·HARRIER_HASHES·HARRIER_FILES·HARRIER_SHA - 고정 snapshot 식별값
                                 (prepare_analysis.py 가 내려받을 때, analysis_topics 가 지문·출처에 쓴다.
                                  tests/test_analysis_embedding.py 는 HARRIER_FILES·HARRIER_REVISION 으로 가짜 snapshot 을 만든다)
    HASH_BLOCK_BYTES           - 파일 해시를 읽는 블록 크기(analysis_model 도 GGUF 검증에 같이 쓴다)

환경변수(없으면 기본값. 모두 HarrierEmbedding 을 만들 때 한 번 읽는다):
    SUBTITLE_EMBEDDING_MODEL       - 모델 폴더(기본 <ROOT>/models/harrier)
    SUBTITLE_EMBEDDING_BATCH_SIZE  - 한 번에 인코딩하는 조각 수(기본 4, 1~64)
    SUBTITLE_EMBEDDING_MAX_TOKENS  - 조각 하나의 토큰 한도(기본 512, 32~32768)

의존:
    torch, transformers (지연 import: 앱 시작을 무겁게 하지 않는다)
    compute_device      - use('embedding')·disable
    config              - ROOT (기본 모델 폴더 <ROOT>/models/harrier 의 기준)
    diagnostics         - describe (GPU 실패 사유를 경로·문구 없이 요약)
    errors              - DomainError (화면에 보이는 409·503)
  이 파일을 쓰는 모듈: analysis_model(HarrierEmbedding·HASH_BLOCK_BYTES), analysis_topics(상수),
    prepare_analysis.py(HARRIER_HASHES·HARRIER_REPO·HARRIER_REVISION), tests
"""
import gc              # close: 모델을 놓은 뒤 메모리를 바로 돌려받는다
import hashlib         # snapshot 파일 SHA256, 임베딩 방식 지문
import json            # resource.json 읽기, 지문 재료 직렬화
import logging         # GPU 캐시 해제 실패 경고(닫기는 성공으로 둔다)
import os              # SUBTITLE_EMBEDDING_* 환경변수
from pathlib import Path   # 모델 폴더와 파일 경로
import time            # 로딩·인코딩 소요 시간(metrics)

# torch·transformers 는 여기서 import 하지 않는다. start·encode·last_token_pool·close 안에서 처음 쓸 때 읽는다
# (서버 시작과 상태 조회가 torch 를 읽지 않게 한다).
from . import compute_device       # GPU 사용 허용 여부(use)와 실패 뒤 끄기(disable)
from .config import ROOT           # 앱 폴더(bangul-subtitle-windows) 경로
from .diagnostics import describe  # 예외 → '예외 종류 at 파일:줄 함수' 한 줄(전체 경로·예외 문구는 넣지 않는다)
from .errors import DomainError    # 화면에 문구가 그대로 보이는 앱 공통 예외

# 고정 snapshot: Hugging Face 저장소 이름과 커밋 해시. 이 리비전의 파일만 받아 쓰고(ENGINEERING 3.3 모델 표),
# 리비전·해시가 다르면 start 가 모델을 열지 않는다. 값을 바꾸면 fingerprint 가 달라져 기존 목차가 '갱신 필요'가 된다.
HARRIER_REPO = 'microsoft/harrier-oss-v1-270m'
HARRIER_REVISION = '31de22b673913c7d658c0f03f792d77c2dcf8ebd'
HARRIER_BYTES = 536221640   # model.safetensors 크기(준비 여부 빠른 확인용)
# 파일 이름 → SHA256(16진수). 모델 가중치뿐 아니라 설정·토크나이저 파일까지 확인한다
# (토크나이저가 바뀌면 같은 가중치라도 벡터가 달라진다). prepare_analysis.py 가 이 표대로 받고 resource.json 에 적는다.
HARRIER_HASHES = {
    'config.json': 'f77ed9972d4c5d69e58c4e1ee831d8e38bdbacfa358dfe0ce9a9d1885528976c',
    'tokenizer.json': '6852f8d561078cc0cebe70ca03c5bfdd0d60a45f9d2e0e1e4cc05b68e9ec329e',
    'tokenizer_config.json': '0227c7691ee78ae2e96b0cb7088a29caa74edb7be592d36d9479086b0bac403d',
    'special_tokens_map.json': '2f7b0adf4fb469770bb1490e3e35df87b1dc578246c5e7e6fc76ecf33213a397',
    'model.safetensors': '90933b6826b61afd9331e0ebe3c0598b421a32eda5fb301a114fe36f306cb51a',
}
# 준비·검증에 필요한 파일 이름 목록(HARRIER_HASHES 의 키 순서)과 가중치 파일의 해시(지문·출처 기록용).
HARRIER_FILES = tuple(HARRIER_HASHES)
HARRIER_SHA = HARRIER_HASHES['model.safetensors']

# 환경변수 기본값이라 문자열이다(os.getenv 의 기본 인자로 그대로 넘기고 int 로 바꾼다).
# 4 와 512 는 경험적 값이다(검증: tests/test_analysis_embedding.py 는 한도를 넘는 문맥이 잘리지 않는지만 본다).
DEFAULT_BATCH_SIZE = '4'         # SUBTITLE_EMBEDDING_BATCH_SIZE 기본값(허용 1~64)
DEFAULT_MAX_TOKENS = '512'       # SUBTITLE_EMBEDDING_MAX_TOKENS 기본값(허용 32~32768)
# SHA256 을 계산할 때 한 번에 읽는 크기(8MiB). 블록마다 취소 확인을 하므로 큰 파일을 읽는 중에도 취소가 듣는다.
HASH_BLOCK_BYTES = 8 * 1024 * 1024


def last_token_pool(hidden, mask):
    """각 문장의 마지막 실제 토큰 위치의 hidden state(Harrier 공식 pooling).

    호출: HarrierEmbedding.encode, tests/test_analysis_embedding.py
    입력: hidden - 모델 출력 last_hidden_state [batch, 토큰 수, 차원],
          mask   - attention_mask [batch, 토큰 수] (실제 토큰 1, padding 0).
    출력: [batch, 차원] 텐서(정규화 전).
    모든 행의 마지막 칸이 실제 토큰이면(왼쪽 padding) 마지막 열을 그대로 쓰고,
    아니면(오른쪽 padding) 행마다 길이 - 1 위치를 고른다.
    왜: 공식 사용법이 last-token pooling 이다(docs/history/HARRIER_QWEN35_DESIGN.md). padding 칸을 고르면 문장과
        무관한 벡터가 나오므로 토크나이저의 padding 방향이 어느 쪽이든 실제 마지막 토큰을 찾는다.
    """
    import torch
    if bool((mask[:, -1].sum() == mask.shape[0]).item()):
        return hidden[:, -1]
    lengths = mask.sum(dim=1) - 1
    return hidden[torch.arange(hidden.shape[0], device=hidden.device), lengths]


class HarrierEmbedding:
    """Harrier 모델·토크나이저를 필요할 때 열고(start) 다 쓰면 닫는(close) 임베딩기.

    호출: LlamaTextModel.__init__ 이 만든다. 테스트·tests/run_gpu_check.py 는 직접 만든다.
    입력: settings - cpu_threads 를 가진 설정 객체(torch 스레드 수가 된다. 최소 1).
    필드: path       - 모델 폴더, threads·batch_size·max_tokens - 계산 설정(모두 fingerprint 에 들어간다)
          model, tokenizer - 열려 있을 때만 값이 있고 닫히면 None
          device     - 지금 모델이 올라간 장치('cuda'·'cpu'). 닫으면 'cpu' 로 돌아간다
          verified   - SHA256 을 확인한 파일 서명(이름·크기·mtime_ns). 같으면 다시 해시하지 않는다
    metrics: load_seconds·embedding_seconds·batches·texts 누적. analyze 가 전후 차이를 진단에 남긴다.
    실패: 환경변수 값이 허용 범위를 벗어나면 만들 때 ValueError(만든 쪽인 LlamaTextModel.__init__ 으로 올라간다).
    주의: 스레드 안전하지 않다. Worker 스레드 하나가 차례로 쓴다는 전제다.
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
        """임베딩 방식 지문. analysis_topics.fingerprint 에 들어간다.

        출력: SHA256 16진수 64자. 재료는 저장소·리비전·가중치 해시, pooling·정규화·지시문 방식, dtype,
              batch·토큰 한도·스레드 수다. 하나라도 바뀌면 기존 목차가 '갱신 필요'가 된다.
        주의: 장치(cuda·cpu)와 모델 폴더 경로는 넣지 않는다. 문자열 값('last-token' 등)은 방식의 이름표일 뿐이라
              코드의 계산 방식을 바꾸면 이 값도 함께 바꿔야 지문이 달라진다.
        """
        return hashlib.sha256(json.dumps(dict(repo=HARRIER_REPO, revision=HARRIER_REVISION,
            sha256=HARRIER_SHA, pooling='last-token', normalization='L2', instruction='none-documents',
            dtype='float32', batch=self.batch_size, tokens=self.max_tokens, threads=self.threads),
            sort_keys=True).encode()).hexdigest()

    def readiness(self):
        """필요한 파일과 resource.json 이 있고 가중치 크기가 맞는지. reason 은 화면 안내 문구다.

        호출: LlamaTextModel.readiness(결과의 'embedding' 키), start
        출력: {'available': bool, 'model': 저장소 이름, 'reason': None 또는 안내 문구}.
        왜 크기만: 화면 상태를 물을 때마다 불리므로 빨라야 한다. 해시 전체 확인은 start 의 _verify_snapshot 이 한다.
        """
        ready = all((self.path / name).is_file() for name in (*HARRIER_FILES, 'resource.json'))
        ready = ready and (self.path / 'model.safetensors').stat().st_size == HARRIER_BYTES
        return dict(available=ready, model=HARRIER_REPO,
                    reason=None if ready else '목차 임베딩 모델을 준비해주세요. 앱을 다시 시작하면 자동으로 준비합니다.')

    def _verify_snapshot(self, check):
        """resource.json 리비전과 모든 파일의 SHA256 을 확인한다(가중치 파일만이 아니라 snapshot 전체).

        호출: start (모델을 읽기 전)
        입력: check - 취소 확인. 8MiB 블록마다 부른다(가중치 약 536MB 를 읽는 동안에도 취소가 듣는다).
        실패: 리비전·해시가 다르면 ValueError. start 가 이것을 503 '불러오지 못했습니다'로 바꾼다.
        왜: 준비 스크립트가 받은 뒤 파일이 바뀌거나 깨졌으면 다른 벡터가 나오는데, 지문은 그대로라 알 수 없다.
        """
        # 1) resource.json(prepare_analysis.py 가 쓴 {'revision', 'sha256': {파일: 해시}})의 리비전이 고정값과 같은가.
        manifest = json.loads((self.path / 'resource.json').read_text(encoding='utf-8'))
        if manifest['revision'] != HARRIER_REVISION:
            raise ValueError('revision mismatch')
        # 2) 파일 서명(이름·크기·수정 시각)이 지난번 확인 때와 같으면 해시를 다시 계산하지 않는다(목차마다 반복하지 않게).
        signature = tuple((name, (self.path / name).stat().st_size,
                           (self.path / name).stat().st_mtime_ns) for name in HARRIER_FILES)
        if self.verified == signature:
            return
        # 3) 파일마다 SHA256 을 계산해 고정 표와 비교하고, resource.json 에 적힌 가중치 해시도 같은지 본다.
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
        """모델을 연다(이미 열려 있으면 그대로). 준비 안 됨 409, 로딩 실패 503, 취소는 그대로 올린다.

        호출: encode(첫 줄에서 항상), tests/run_gpu_check.py
        입력: check - 취소 확인 콜백. 취소면 InterruptedError 를 던지는 함수여야 한다.
        부작용: torch·transformers 를 이때 처음 import 하고, torch 스레드 수를 바꾸고, metrics['load_seconds'] 를 늘린다.
        순서: 준비 확인 → snapshot 해시 확인 → 토크나이저·모델을 CPU 에 올림 → 허용되면 GPU 로 옮김.
        실패: 어느 단계든 실패하면 close 로 반쯤 열린 상태를 치운 뒤 올린다. 취소(InterruptedError·KeyboardInterrupt)는
              그대로, 그 밖의 모든 예외(해시 불일치·메모리 부족·파일 손상)는 원인을 숨긴 503 한 가지로 바꾼다.
        주의: attn_implementation='eager' 와 dtype=float32 는 CPU·GPU 어디서든 같다(장치가 바뀌어도 같은 계산 경로를 쓴다).
        """
        if self.model is not None:
            return
        check()
        began = time.perf_counter()
        # 파일이 없으면 무거운 import 전에 화면 안내 문구로 거절한다.
        if not self.readiness()['available']:
            raise DomainError(self.readiness()['reason'], 409)
        try:
            # torch - 텐서 계산·스레드 수·CUDA 확인, transformers - 로컬 폴더에서 토크나이저·모델 읽기(지연 import).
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

        호출: start (compute_device.use('embedding') 이 참일 때만)
        입력: torch - start 가 지연 import 한 모듈.
        부작용: 성공하면 self.device='cuda'. 실패하면 compute_device.disable 로 이 프로세스가 끝날 때까지
                임베딩을 CPU 로 고정한다(영상마다 같은 실패를 되풀이하지 않는다).
        주의: .to('cuda') 가 도중에 실패하면(VRAM 부족 등) 일부 가중치만 GPU 에 남으므로 CPU 로 되돌린다.
              실패를 예외로 올리지 않는다. 호출한 start 는 CPU 모델로 그대로 성공한다.
        """
        try:
            # compute_device 는 GPU 가 있다고 봤어도 torch 빌드가 CUDA 를 못 쓰면 여기서 걸린다.
            if not torch.cuda.is_available():
                raise RuntimeError('torch.cuda.is_available() is False')
            self.model = self.model.to('cuda')
            self.device = 'cuda'
        except Exception as exc:
            compute_device.disable('embedding', describe(exc))
            self.model = self.model.to('cpu')

    def _token_count(self, text):
        """text 의 토큰 수(토크나이저가 붙이는 특수 토큰 포함, 자르지 않고 센다)."""
        return len(self.tokenizer(text, truncation=False)['input_ids'])

    def _pieces(self, text):
        """토큰 한도를 넘는 조각을 반씩 나누기를 반복한 조각 목록(원문 글자를 버리지 않는다).

        입력: text - 창 하나의 텍스트. 출력: 이으면 text 와 같은 문자열 조각 목록(한도 안이면 [text] 그대로).
        방법: 한도를 넘는 조각만 글자 수 기준 한가운데에서 둘로 나누기를 모든 조각이 들 때까지 되풀이한다
              (낱말 경계는 보지 않는다. 조각 벡터는 encode 가 토큰 수 가중으로 다시 합친다).
        실패: 한 글자짜리 조각도 한도를 넘으면 409(한도 설정이 너무 작다).
        왜: truncation 으로 자르면 창 뒷부분의 내용이 벡터에서 빠져 그 창의 주제 전환을 놓친다.
        """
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

        호출: analysis_anchor.window_signal (영상 하나에 한 번, 창 텍스트 전체를 한꺼번에 넘긴다)
        입력: texts - 문자열 목록(빈 문자열은 호출한 쪽이 공백 한 칸으로 바꿔 준다), check - 취소 확인 콜백.
        출력: 길이 1 인 벡터들. 그래서 두 벡터의 내적이 곧 코사인 유사도다.
        부작용: 모델이 닫혀 있으면 연다. metrics 의 batches·texts·embedding_seconds 를 늘린다. 닫지는 않는다(호출한 쪽 몫).
        실패: 모델 계산 오류 503(원본 자막은 그대로), 한 글자도 한도를 넘으면 409. 취소는 그대로 올린다.
        주의: batch 안에서 조각 길이가 다르면 padding 이 붙는다. 조각의 무게는 attention_mask 합(실제 토큰 수)이라
              padding 은 무게에 들어가지 않는다.
        """
        self.start(check)
        # start 가 이미 읽은 모듈이라 여기서는 이름만 가져온다. F.normalize 로 L2 정규화한다.
        import torch
        import torch.nn.functional as F
        began = time.perf_counter()
        # ── 1. 긴 문맥을 토큰 한도 안 조각으로 (자르지 않는다) ──
        # chunks 는 모든 문맥의 조각을 이어 놓은 목록, owners[k] 는 chunks[k] 가 몇 번째 문맥의 조각인지다.
        chunks, owners = [], []
        for index, text in enumerate(texts):
            check()
            pieces = self._pieces(text)
            chunks.extend(pieces)
            owners.extend([index] * len(pieces))
        # ── 2. batch 단위 인코딩 → 원래 문맥별 토큰 수 가중 합 → 다시 정규화 ──
        #    GPU 계산이 실패하면 GPU 임베딩을 끄고 CPU 로 처음부터 한 번만 다시 계산한다(취소가 먼저다).
        #    attempt 0 은 지금 장치로, attempt 1 은 GPU 실패 뒤 CPU 로 하는 재시도다. 합계(sums)는 시도마다 새로 만든다.
        for attempt in (0, 1):
            sums = [None] * len(texts)
            try:
                with torch.inference_mode():
                    for at in range(0, len(chunks), self.batch_size):
                        check()
                        batch = self.tokenizer(chunks[at:at + self.batch_size], padding=True,
                                               truncation=False, return_tensors='pt')
                        # 토크나이저는 CPU 텐서를 만든다. 모델이 GPU 에 있으면 입력도 옮긴다.
                        if self.device == 'cuda':
                            batch = {name: tensor.to('cuda') for name, tensor in batch.items()}
                        output = self.model(**batch, use_cache=False)
                        vectors = F.normalize(last_token_pool(output.last_hidden_state, batch['attention_mask']),
                                              p=2, dim=1)
                        # 조각 벡터(길이 1)에 그 조각의 토큰 수를 곱해 주인 문맥의 합계에 더한다.
                        # 문맥이 조각 하나면 합계는 그 벡터의 배수라 아래 정규화 뒤 원래 벡터가 된다.
                        for offset, vector in enumerate(vectors):
                            owner = owners[at + offset]
                            weight = int(batch['attention_mask'][offset].sum())
                            if sums[owner] is None:
                                sums[owner] = vector * weight
                            else:
                                sums[owner] = sums[owner] + vector * weight
                        self.metrics['batches'] += 1
                # 문맥마다 가중 합을 다시 길이 1 로 맞추고 Python float 목록으로 바꾼다(JSON·내적 계산용).
                result = [F.normalize(value, p=2, dim=0).tolist() for value in sums]
                break
            except InterruptedError:
                # 취소는 실패가 아니다. GPU 를 끄지 않고 그대로 올린다.
                raise
            except Exception as exc:
                # 이미 CPU 였거나 재시도까지 실패했으면 503 으로 끝낸다(원인은 숨긴다).
                if attempt or self.device != 'cuda':
                    raise DomainError('Harrier 의미 분석에 실패했습니다. 원본 자막은 보존됩니다.', 503) from None
                # GPU 계산 실패: 사용자가 그 사이 취소했으면 먼저 멈추고, 아니면 GPU 임베딩을 끄고 모델을 닫았다가
                # 다시 연다(start 는 이제 compute_device.use 가 거짓이라 CPU 에 올린다). 그 뒤 for 가 한 번 더 돈다.
                check()
                compute_device.disable('embedding', describe(exc))
                self.close()
                self.start(check)
        self.metrics['texts'] += len(texts)
        self.metrics['embedding_seconds'] += time.perf_counter() - began
        return result

    def close(self):
        """모델·토크나이저를 놓고 GC 로 메모리를 돌려준다(Qwen 을 올리기 전에 부른다). 여러 번 불러도 된다.

        호출: analysis_topics.analyze(창 신호 직후 finally), LlamaTextModel.close, start·encode 의 실패 정리.
        부작용: model·tokenizer 를 None, device 를 'cpu' 로 되돌린다. verified(해시 확인 기록)와 metrics 는 남긴다.
                그래서 다음 start 는 파일이 그대로면 해시를 다시 계산하지 않는다.
        주의: 예외를 올리지 않는다. 열려 있지 않아도 gc.collect() 는 한 번 돈다.
        """
        # GPU 에 올렸던 경우에만 아래에서 VRAM 캐시를 비운다(닫기 전에 기억해 둔다).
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
