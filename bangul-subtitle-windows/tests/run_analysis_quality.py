"""
run_analysis_quality.py - 실제 로컬 CPU 텍스트 모델로 하는 명시적·제한된 평가 하네스. 의미 품질 합격을 주장하지 않는다.

전체 흐름에서의 위치:
  사람이 직접 실행하는 수동 검증 도구다(자동 테스트가 부르지 않는다). 다만 test_analysis_model 이
  EvaluationManifest·evaluate·load_manifest·own_workspace 를 import 해 계약을 시험하므로 이름을 바꾸면 안 된다.

실행 방법(앱 폴더 bangul-subtitle-windows 에서):
  검증만:   .venv/Scripts/python.exe tests/run_analysis_quality.py --manifest <manifest.json>
  실제 생성: 위 명령에 --run --workspace <앱 작업 폴더> --output .state/<새 보고서>.json 을 더한다.
  필요한 것: --run 에는 MODEL_SPECS 프로필의 Qwen GGUF 가중치와 tools/llama 의 llama-server(topics_v3 면 Harrier 도).
  내려받지 않는다. manifest 와 사례 입력(validate_source 형식 JSON)은 사람이 준비한다(저장소에 두지 않는다).
  결과: --output 의 JSON 보고서(사례별 status·출력·지표·시간). 의미 품질 판정은 사람이 이 보고서를 읽고 한다.

처리 순서:
  1. manifest(JSON)를 검증한다: 프로필은 MODEL_SPECS 에 있어야 하고, 사례마다 시간·메모리 예산이 필수다.
  2. 각 사례의 고정 입력 파일을 읽어 snapshot_hash 가 manifest 와 같은지 확인한다(다르면 ValueError).
  3. --run 이 없으면 검증 결과만 출력하고 모델을 띄우지 않는다.
  4. --run 이면 앱과 같은 작업 폴더 잠금(instance.lock)을 잡아 STT 와 겹치지 않게 한 뒤,
     프로필 × 반복 × 사례마다 생성하고 형식만 검사한다. 모든 행은 human_review_required=True 다.
  5. 보고서에는 semantic_quality_assessed=False, production_model_selected=False 를 고정으로 적는다.

명령줄:
  --manifest PATH   평가 manifest (필수)
  --run             실제 CPU 생성을 수행한다(없으면 검증만)
  --workspace PATH  앱 작업 폴더(--run 에 필수, 잠금 대상)
  --output PATH     보고서 경로(--run 에 필수, 저장소 안이면 .state 아래만, 이미 있으면 거부)

의존: backend.app.analysis_model(LlamaTextModel), analysis_model_spec(MODEL_SPECS),
      analysis_schema(검증·해시), analysis_topics(topics_v3 파이프라인일 때), errors(DomainError)
"""
import argparse
from contextlib import contextmanager   # own_workspace 를 with 문으로 쓰기 위해
import json
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace        # 모델 생성자에 넘길 최소 설정(cpu_threads 만)
from typing import Annotated, Literal

# pydantic: manifest JSON 을 엄격(strict·extra 금지·불변)하게 검증하는 데이터 모델 라이브러리(fastapi 의존으로 설치됨).
from pydantic import BaseModel, ConfigDict, Field, model_validator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))   # 앱 폴더를 넣어 backend 패키지를 찾게 한다(ruff 설정이 run_*.py 의 E402 를 허용한다)
from backend.app.analysis_model import LlamaTextModel
from backend.app.analysis_model_spec import MODEL_SPECS
from backend.app.analysis_schema import Nonempty, snapshot_hash, validate_source
from backend.app.errors import DomainError

# --help 에 보이는 설명. 명령줄 출력을 바꾸지 않으려고 예전 영어 문구를 그대로 둔다.
DESCRIPTION = 'Explicit bounded CPU analysis evaluation. No semantic pass or downloads.'
METRIC_KEYS = ('calls', 'prompt_tokens', 'completion_tokens', 'generation_seconds')  # 실행별 증가분을 기록할 지표


# ---------------------------------------------------------------------------
# manifest 형식
# ---------------------------------------------------------------------------

class EvaluationCase(BaseModel):
    """평가 사례 하나. source_path 는 manifest 파일 기준 상대 경로다."""
    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)
    case_id: Annotated[str, Field(min_length=1)]
    source_path: Annotated[str, Field(min_length=1)]
    snapshot_hash: Annotated[str, Field(pattern=r'^[a-f0-9]{64}$')]
    split: Literal['tuning', 'evaluation']
    required_facts: Annotated[tuple[Nonempty, ...], Field(min_length=1)]


class EvaluationManifest(BaseModel):
    """평가 manifest. 시간(max_case_seconds)·메모리(max_model_rss_bytes) 예산은 생략할 수 없다."""
    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)
    schema_version: Annotated[int, Field(ge=1, le=1)]
    profiles: Annotated[tuple[str, ...], Field(min_length=1)]
    threads: Annotated[int, Field(ge=1)]
    repeats: Annotated[int, Field(ge=1, le=20)]
    max_case_seconds: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    max_model_rss_bytes: Annotated[int, Field(gt=0)]
    cases: Annotated[tuple[EvaluationCase, ...], Field(min_length=1)]
    pipeline: Literal['summary_prompt', 'topics_v3'] = 'summary_prompt'

    # 필드 검증 뒤 교차 검사: 프로필은 MODEL_SPECS 에 있어야 하고(지금은 qwen35-4b-q4 하나),
    # 프로필·사례 ID 는 겹치면 안 된다. 어기면 ValueError → pydantic ValidationError 로 load_manifest 가 실패한다.
    @model_validator(mode='after')
    def known_profiles_and_cases(self):
        if any(profile not in MODEL_SPECS for profile in self.profiles):
            raise ValueError('unknown model profile')
        if len(set(self.profiles)) != len(self.profiles):
            raise ValueError('duplicate model profile')
        if len({case.case_id for case in self.cases}) != len(self.cases):
            raise ValueError('duplicate case ID')
        return self


# ---------------------------------------------------------------------------
# 공개 함수
# ---------------------------------------------------------------------------

def load_manifest(path):
    """manifest 와 사례 입력을 읽어 (manifest, {case_id: source}) 를 돌려준다. 모델은 띄우지 않는다.

    호출: main, test_analysis_model(계약 시험)
    예외: manifest 형식 오류는 pydantic ValidationError, 사례 입력 형식 오류는 analysis_schema 의
          SourceContractError, 입력 해시 불일치는 ValueError, 파일이 없으면 OSError.
    """
    path = Path(path).resolve()
    manifest = EvaluationManifest.model_validate_json(path.read_bytes())
    sources = {}
    for case in manifest.cases:
        source = validate_source((path.parent / case.source_path).read_bytes(), require_text=True)
        if snapshot_hash(source) != case.snapshot_hash:
            raise ValueError('evaluation source hash mismatch')
        sources[case.case_id] = source
    return manifest, sources


@contextmanager
def own_workspace(workspace):
    """앱과 같은 인스턴스 잠금(data/instance.lock)을 잡아, 평가가 앱의 STT 와 겹치지 않게 한다.

    이미 잠겨 있으면 OSError 가 난다. Windows 는 msvcrt 1바이트 잠금, 그 밖은 fcntl.flock 을 쓴다.
    backend.app.instance_lock 과 같은 파일·같은 방식이라 앱 서버와 서로를 막는다(같은 코드를 복사해 둔 것이다).
    호출: main(--run), test_analysis_model
    """
    folder = Path(workspace).resolve() / 'data'
    folder.mkdir(parents=True, exist_ok=True)
    lock = (folder / 'instance.lock').open('a+b')
    acquired = False
    try:
        if os.name == 'nt':
            import msvcrt
            lock.seek(0)
            if not lock.read(1):
                # 빈 파일은 1바이트를 잠글 수 없으므로 한 바이트를 써 둔다.
                lock.write(b'0')
                lock.flush()
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        acquired = True
        yield
    finally:
        if acquired:
            if os.name == 'nt':
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()


def evaluate(manifest, sources, *, model_factory=LlamaTextModel):
    """프로필 × 반복 × 사례마다 생성하고 형식만 검사한 보고서 dict 를 돌려준다.

    한 사례가 실패하면 모델 프로세스를 닫고 다음 사례로 간다. 메모리 예산을 넘으면 그 프로필을 멈춘다.
    입력: model_factory - (settings, spec=) 로 모델을 만드는 함수. 테스트는 가짜 모델을 넣는다.
    출력: {'scope', 'semantic_quality_assessed': False, 'production_model_selected': False, 'manifest', 'runs': [행...]}
          모델 파일·실행기가 없으면(readiness 의 available 이 거짓) 그 프로필은 status='blocked' 한 줄만 남는다.
    호출: main(--run), test_analysis_model
    """
    schema = {'type': 'object', 'properties': {'summary': {'type': 'string'}},
              'required': ['summary'], 'additionalProperties': False}
    report = {'scope': manifest.pipeline, 'semantic_quality_assessed': False,
              'production_model_selected': False, 'manifest': manifest.model_dump(mode='json'), 'runs': []}
    for profile in manifest.profiles:
        model = model_factory(SimpleNamespace(cpu_threads=manifest.threads), spec=MODEL_SPECS[profile])
        memory_exceeded = False
        try:
            if not model.readiness()['available']:
                report['runs'].append({'profile': profile, 'status': 'blocked', 'reason': 'resources_unavailable'})
                continue
            for repeat in range(manifest.repeats):
                for case in manifest.cases:
                    row = run_case(model, manifest, profile, case, sources[case.case_id], repeat, schema)
                    report['runs'].append(row)
                    if row['status'] == 'memory_budget_exceeded':
                        memory_exceeded = True
                        break
                if memory_exceeded:
                    break
        finally:
            model.close()
    return report


# ---------------------------------------------------------------------------
# 내부 보조 함수
# ---------------------------------------------------------------------------

def run_case(model, manifest, profile, case, source, repeat, schema):
    """사례 하나를 시간 예산 안에서 생성하고 보고서 행 하나를 만든다.

    status: generated(형식 통과) / memory_budget_exceeded(생성은 됐지만 peak RSS 가 예산 초과) / failed(예외).
    시간 예산은 model.deadline(모델 쪽 요청 중단)과 check()(파이프라인 단계 사이) 두 곳에서 지킨다.
    execution 은 이 사례 동안 늘어난 METRIC_KEYS 지표(실행 전 값을 뺀 증가분)다.
    호출: evaluate
    """
    started = time.monotonic()
    model.deadline = started + manifest.max_case_seconds
    text = json.dumps([{'id': segment.id, 'text': segment.text} for segment in source.segments],
                      ensure_ascii=False)
    row = dict(profile=profile, case_id=case.case_id, split=case.split, repeat=repeat,
               fingerprint=model.fingerprint, human_review_required=True,
               source_revision=source.source_revision, snapshot_hash=snapshot_hash(source))

    def check():
        if time.monotonic() >= model.deadline:
            raise DomainError('평가 시간 예산을 초과했습니다.', 409)

    try:
        check()
        before = dict(model.metrics)
        if manifest.pipeline == 'topics_v3':
            from backend.app.analysis_topics import analyze
            output = analyze(source, model, check)
        else:
            output = model.generate(
                '다음 자막의 핵심 사실·부정·조건을 보존해 한국어로 요약하라. 자료:\n' + text, schema, check)
        check()
        validate_output(manifest.pipeline, output)
        peak = model.metrics.get('peak_rss_bytes') or None
        row.update(status='generated', output=output, peak_model_rss_bytes=peak,
                   memory_budget_assessed=peak is not None)
        row['execution'] = {key: model.metrics.get(key, 0) - before.get(key, 0) for key in METRIC_KEYS}
        if peak is not None and peak > manifest.max_model_rss_bytes:
            row['status'] = 'memory_budget_exceeded'
    except Exception as exc:
        row.update(status='failed', error_type=type(exc).__name__)
        # 실패한 뒤에는 다음 사례 전에 소유한 모델 프로세스를 새로 시작하도록 닫는다.
        model.close()
    row['elapsed_seconds'] = time.monotonic() - started
    return row


def validate_output(pipeline, output):
    """출력 형식만 검사한다(의미 품질은 사람이 본다). 틀리면 DomainError."""
    if not isinstance(output, dict):
        raise DomainError('평가 출력 형식이 유효하지 않습니다.', 409)
    if pipeline == 'topics_v3':
        if output.get('analysis_kind') != 'anchor_chapters' or not output.get('chapters'):
            raise DomainError('목차 평가 출력 형식이 유효하지 않습니다.', 409)
    elif (set(output) != {'summary'} or not isinstance(output['summary'], str)
            or not output['summary'].strip()):
        raise DomainError('평가 출력 형식이 유효하지 않습니다.', 409)


def main():
    """명령줄을 읽어 manifest 를 검증하고, --run 이면 잠금 아래에서 평가해 보고서를 쓴다.

    거부(parser.error, 종료 코드 2): --run 에 --workspace·--output 이 없을 때, 저장소 안인데 .state 밖일 때,
    보고서 파일이 이미 있을 때(이전 결과를 덮어쓰지 않는다).
    """
    parser = argparse.ArgumentParser(description=DESCRIPTION)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--run', action='store_true', help='Explicitly perform local CPU generation')
    parser.add_argument('--workspace', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    manifest, sources = load_manifest(args.manifest)
    if not args.run:
        print(json.dumps({'manifest_valid': True, 'cases': len(manifest.cases), 'inference_started': False}))
        return
    if not args.workspace or not args.output:
        parser.error('--run requires the app --workspace and an explicit --output')
    # 저장소 안에 쓰는 보고서는 Git 에 들어가지 않는 .state 아래만 허용한다.
    if args.output.resolve().is_relative_to(ROOT) and '.state' not in args.output.resolve().parts:
        parser.error('In-repository reports must be stored inside .state')
    if args.output.exists():
        parser.error('Output exists; choose a new report path')
    with own_workspace(args.workspace):
        report = evaluate(manifest, sources)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'runs': len(report['runs']), 'semantic_quality_assessed': False}))


if __name__ == '__main__':
    main()
