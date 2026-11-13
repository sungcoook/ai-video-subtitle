"""
analysis_model_spec.py - 목차 제목·전체 요약에 쓰는 Qwen GGUF 와 llama.cpp 실행기의 고정 프로필.

전체 흐름에서의 위치:
  prepare_analysis.py 가 이 값으로 GGUF·llama.cpp 압축 파일을 내려받아 해시를 확인하고,
  analysis_model.LlamaTextModel 이 같은 값으로 서버를 띄우고 문맥·출력 한도를 지킨다.
  spec.fingerprint 가 목차·요약 지문에 들어가므로, 값을 바꾸면 기존 결과가 "갱신 필요"로 표시된다.

근거: docs/history/HARRIER_QWEN35_DESIGN.md "생성·모델·메모리", docs/history/QWEN4B_SUMMARY_INTEGRATION_20261025.md
  (context 8192 / source 2800 / output 1500 / seed 42, 제목과 요약이 같은 4B 모델을 공유)
"""
from dataclasses import asdict, dataclass
import hashlib
import json
from types import MappingProxyType

# llama.cpp CPU 실행기(Windows x64) 고정 릴리스
RUNTIME_TAG = 'b11789'
RUNTIME_FILE = f'llama-{RUNTIME_TAG}-bin-win-cpu-x64.zip'
RUNTIME_BYTES = 24015741
RUNTIME_SHA = 'b99906dca1bbbb8cb2a6ea328583e135a85335794d8f82b5cc43839417bed8f0'

# llama.cpp CUDA 실행기(Windows x64, 같은 릴리스): (파일 이름, 크기, SHA256). 실행기 본체와 CUDA 런타임 DLL 묶음이다.
# NVIDIA GPU 가 있는 PC 에서만 prepare_gpu.py 가 tools/llama-cuda 에 받는다.
# CUDA 13.4 를 고른 이유: 대상 GPU 가 RTX 50 계열이다(ENGINEERING 5.5). NVIDIA 드라이버 580 이상이 필요하다.
# 크기·해시는 2026-11-13 에 직접 받아 계산했고 GitHub 이 공개한 값과 같다.
# fingerprint 에는 넣지 않는다. 장치가 바뀌거나 CPU 로 넘어가도 기존 목차·요약이 "갱신 필요"가 되지 않게 한다.
CUDA_RUNTIME_FILES = (
    (f'llama-{RUNTIME_TAG}-bin-win-cuda-13.4-x64.zip', 159665876,
     '06cf8c8e34fff3261f80f467fb92a74e8df21989845bacc0ac93bca5028c3f70'),
    ('cudart-llama-bin-win-cuda-13.4-x64.zip', 423535356,
     '738f8c251ac22b70c3ae6f83a10cf222725df0395246a2cf58f32bdb85fbe668'),
)


@dataclass(frozen=True)
class AnalysisModelSpec:
    """가중치 식별(저장소·리비전·파일·크기·SHA256)과 추론 한도·샘플링.

    context_tokens      - llama-server 문맥 크기(-c)
    source_token_budget - 예전 제목 발췌 예산(지금은 지문에만 남는다. analysis_anchor 는 문맥 전체 예산을 쓴다)
    max_output_tokens   - 출력 예약, safety_tokens - 템플릿 오차 여유
    """
    spec_id: str
    base_model: str
    artifact_repo: str
    revision: str
    filename: str
    expected_bytes: int
    sha256: str
    quantization: str
    license: str = 'Apache-2.0'
    context_tokens: int = 8192
    source_token_budget: int = 2800
    max_output_tokens: int = 1500
    safety_tokens: int = 256
    temperature: float = .2
    top_p: float = .8
    seed: int = 42
    top_k: int | None = None
    presence_penalty: float | None = None

    @property
    def identity(self):
        """결과에 남는 모델 신원. 첫 버전과 정확히 같은 모양을 유지해야 기존 결과를 계속 읽을 수 있다."""
        return {'model': self.base_model, 'quantization': self.quantization,
                'revision': self.revision, 'sha256': self.sha256,
                'runtime': 'llama.cpp-' + RUNTIME_TAG}

    def fingerprint(self, threads):
        """프로필 전체 + 런타임 + 스레드 수 + 템플릿 정책의 SHA256(목차·요약 지문의 재료)."""
        data = {**asdict(self), 'runtime': RUNTIME_TAG, 'runtime_archive_sha256': RUNTIME_SHA,
                'threads': threads, 'batch_threads': threads, 'thinking': False,
                'reasoning': 'off', 'reasoning_budget': 0,
                'template_policy': 'runtime-jinja-enable-thinking-false-v2'}
        return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


# 제목과 전체 요약이 함께 쓰는 고정 모델(사용자 결정, ENGINEERING 7.2 "4B 공용 채택 근거").
DEFAULT_SPEC = AnalysisModelSpec(
    'qwen35-4b-q4', 'Qwen/Qwen3.5-4B', 'unsloth/Qwen3.5-4B-GGUF',
    'e87f176479d0855a907a41277aca2f8ee7a09523', 'Qwen3.5-4B-Q4_K_M.gguf', 2740937888,
    '00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4', 'Q4_K_M',
    top_k=20, presence_penalty=.2)
SUMMARY_SPEC = DEFAULT_SPEC

# prepare_analysis.py --profile 와 측정 스크립트가 고르는 프로필 표
MODEL_SPECS = MappingProxyType({DEFAULT_SPEC.spec_id: DEFAULT_SPEC})
