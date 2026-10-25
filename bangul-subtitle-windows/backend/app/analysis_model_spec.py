"""Pinned CPU profiles; the active default is separate from the preserved 4B baseline."""
from dataclasses import asdict, dataclass, replace
import hashlib
import json
from types import MappingProxyType


RUNTIME_TAG = 'b11789'
RUNTIME_FILE = f'llama-{RUNTIME_TAG}-bin-win-cpu-x64.zip'
RUNTIME_BYTES = 24015741
RUNTIME_SHA = 'b99906dca1bbbb8cb2a6ea328583e135a85335794d8f82b5cc43839417bed8f0'


@dataclass(frozen=True)
class AnalysisModelSpec:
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
        # Preserve the exact baseline v1 identity, keeping existing results readable.
        return {'model': self.base_model, 'quantization': self.quantization,
                'revision': self.revision, 'sha256': self.sha256,
                'runtime': 'llama.cpp-' + RUNTIME_TAG}

    def fingerprint(self, threads):
        data = {**asdict(self), 'runtime': RUNTIME_TAG, 'runtime_archive_sha256': RUNTIME_SHA,
                'threads': threads, 'batch_threads': threads, 'thinking': False,
                'reasoning': 'off', 'reasoning_budget': 0,
                'template_policy': 'runtime-jinja-enable-thinking-false-v2'}
        return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


BASELINE = AnalysisModelSpec(
    'qwen35-4b-q4', 'Qwen/Qwen3.5-4B', 'unsloth/Qwen3.5-4B-GGUF',
    'e87f176479d0855a907a41277aca2f8ee7a09523', 'Qwen3.5-4B-Q4_K_M.gguf', 2740937888,
    '00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4', 'Q4_K_M')

# Official HF API metadata checked 2026-10-22. No weights downloaded by this module.
QWEN06 = AnalysisModelSpec(
    'qwen3-06b-q8', 'Qwen/Qwen3-0.6B', 'Qwen/Qwen3-0.6B-GGUF',
    '23749fefcc72300e3a2ad315e1317431b06b590a', 'Qwen3-0.6B-Q8_0.gguf', 639446688,
    '9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031', 'Q8_0',
    temperature=.7, top_k=20, presence_penalty=1.5)

QWEN08 = AnalysisModelSpec(
    'qwen35-08b-q8', 'Qwen/Qwen3.5-0.8B', 'ggml-org/Qwen3.5-0.8B-GGUF',
    '807dfd9a6fadbf703207aac3bfb0b2b3040d077c', 'Qwen3.5-0.8B-Q8_0.gguf', 833592096,
    '37ae482d336108d23516fa35e8e0c4126688d81018b87178a18d752a1357814f', 'Q8_0',
    temperature=1., top_p=1., top_k=20, presence_penalty=1.5)

# Q8 keeps quantization error modest for the small Korean generator; quality is measured separately.
DEFAULT_SPEC = QWEN08

# User-selected 4b-initial/synthesis/v1: keep chapter/title sampling unchanged.
SUMMARY_SPEC = replace(BASELINE, top_k=20, presence_penalty=.2)

MODEL_SPECS = MappingProxyType({spec.spec_id: spec for spec in (BASELINE, QWEN06, QWEN08)})
