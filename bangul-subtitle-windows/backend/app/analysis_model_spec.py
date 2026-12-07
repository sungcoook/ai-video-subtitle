"""
analysis_model_spec.py - 목차 제목·전체 요약·목차별 문제에 쓰는 Qwen GGUF 와 llama.cpp 실행기의 고정 프로필.

전체 흐름에서의 위치:
  prepare_analysis.py 가 이 값으로 GGUF·llama.cpp 압축 파일을 내려받아 해시를 확인하고,
  prepare_gpu.py 가 CUDA_RUNTIME_FILES 로 GPU 실행기를 받는다.
  analysis_model.LlamaTextModel 이 같은 값으로 서버를 띄우고 문맥·출력 한도를 지킨다.
  spec.fingerprint 가 목차·요약·문제 지문에 들어가므로, 값을 바꾸면 기존 결과가 "갱신 필요"로 표시된다.

왜 따로 있는가: 내려받기(prepare_analysis·prepare_gpu)와 추론(analysis_model)이 같은 숫자를 봐야 한다.
  숫자를 한 곳에 두어 어긋나지 않게 하고, 이 파일은 다른 앱 모듈을 import 하지 않는다.

근거: docs/history/HARRIER_QWEN35_DESIGN.md "생성·모델·메모리", docs/history/QWEN4B_SUMMARY_INTEGRATION_20261025.md
  (context 8192 / source 2800 / output 1500 / seed 42, 제목과 요약이 같은 4B 모델을 공유)

의존: 없음(표준 라이브러리만).
  이 파일을 쓰는 모듈: analysis_model(DEFAULT_SPEC), main(SUMMARY_SPEC), prepare_analysis.py(DEFAULT_SPEC·MODEL_SPECS·
    RUNTIME_*), prepare_gpu.py(CUDA_RUNTIME_FILES·RUNTIME_TAG), tests·측정 스크립트
"""
# 표준 라이브러리: dataclass(불변 사양 객체), hashlib·json(지문 계산), MappingProxyType(읽기 전용 프로필 표)
from dataclasses import asdict, dataclass
import hashlib
import json
from types import MappingProxyType

# llama.cpp CPU 실행기(Windows x64) 고정 릴리스. prepare_analysis.py 가 받아 크기·SHA256 을 확인하고 tools/llama 에 푼다.
#   RUNTIME_TAG  - llama.cpp 릴리스 태그. 모델 신원(identity['runtime'])과 지문에 들어간다
#   RUNTIME_FILE - 릴리스 압축 파일 이름, RUNTIME_BYTES - 그 크기(바이트), RUNTIME_SHA - 그 SHA256
#   RUNTIME_SHA 는 지문에도 들어가므로 실행기를 바꾸면 기존 목차·요약이 '갱신 필요'가 된다.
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
    # 가중치 식별. prepare_analysis.py 가 artifact_repo·revision·filename 으로 내려받고 expected_bytes·sha256 으로 확인한다.
    spec_id: str          # 프로필 이름(MODEL_SPECS 의 키, prepare_analysis.py --profile)
    base_model: str       # 원래 모델 이름(identity['model'], 화면·결과에 남는다)
    artifact_repo: str    # GGUF 를 받는 Hugging Face 저장소
    revision: str         # 그 저장소의 고정 커밋
    filename: str         # GGUF 파일 이름(models/text-analysis/ 아래 저장)
    expected_bytes: int   # GGUF 크기(바이트). LlamaTextModel.readiness 가 이 값으로 준비 여부를 본다
    sha256: str           # GGUF 전체 SHA256. LlamaTextModel._verify_weights 가 서버를 띄우기 전에 대조한다
    quantization: str     # 양자화 이름(identity 에 남는다)
    license: str = 'Apache-2.0'
    # 추론 한도와 샘플링. 모두 llama-server 명령줄·요청 본문으로 들어간다(analysis_model._launch·_completion_body).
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
        """결과에 남는 모델 신원. 첫 버전과 정확히 같은 모양을 유지해야 기존 결과를 계속 읽을 수 있다.

        호출: LlamaTextModel.__init__(model.identity), analysis_model.IDENTITY.
        주의: analysis_runs.identity 에 stored_json 문자열로 저장되고 analysis_status.current 가 문자열 그대로 비교한다.
              키·값을 하나라도 바꾸면 저장된 모든 목차가 '갱신 필요'가 된다.
        """
        return {'model': self.base_model, 'quantization': self.quantization,
                'revision': self.revision, 'sha256': self.sha256,
                'runtime': 'llama.cpp-' + RUNTIME_TAG}

    def fingerprint(self, threads):
        """프로필 전체 + 런타임 + 스레드 수 + 템플릿 정책의 SHA256(목차·요약 지문의 재료).

        호출: LlamaTextModel.fingerprint (threads = max(1, settings.cpu_threads))
        입력: threads - llama-server 의 -t·-tb 에 넣는 스레드 수. 스레드 수가 바뀌면 지문도 바뀐다.
        출력: SHA256 16진수 64자.
        주의: thinking·reasoning·template_policy 는 _launch 의 명령줄 정책을 글로 적은 값이다. 명령줄 정책을 바꾸면
              이 값도 함께 바꿔야 기존 결과가 낡은 것으로 표시된다. 장치(GPU·CPU)와 CUDA 실행기는 넣지 않는다.
        """
        data = {**asdict(self), 'runtime': RUNTIME_TAG, 'runtime_archive_sha256': RUNTIME_SHA,
                'threads': threads, 'batch_threads': threads, 'thinking': False,
                'reasoning': 'off', 'reasoning_budget': 0,
                'template_policy': 'runtime-jinja-enable-thinking-false-v2'}
        return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


# 제목과 전체 요약이 함께 쓰는 고정 모델(사용자 결정, ENGINEERING 7.2 "4B 공용 채택 근거"). 목차별 문제도 같은 모델이다.
# 위치 인자 순서: spec_id, base_model, artifact_repo, revision, filename, expected_bytes, sha256, quantization.
# top_k·presence_penalty 는 기본값(None)을 덮어 요청 본문에 넣게 한다.
DEFAULT_SPEC = AnalysisModelSpec(
    'qwen35-4b-q4', 'Qwen/Qwen3.5-4B', 'unsloth/Qwen3.5-4B-GGUF',
    'e87f176479d0855a907a41277aca2f8ee7a09523', 'Qwen3.5-4B-Q4_K_M.gguf', 2740937888,
    '00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4', 'Q4_K_M',
    top_k=20, presence_penalty=.2)
# 요약 전용 모델을 따로 띄울 때(main.build_services 의 테스트 갈래)의 사양. 지금은 같은 객체다.
SUMMARY_SPEC = DEFAULT_SPEC

# prepare_analysis.py --profile 와 측정 스크립트가 고르는 프로필 표
MODEL_SPECS = MappingProxyType({DEFAULT_SPEC.spec_id: DEFAULT_SPEC})
