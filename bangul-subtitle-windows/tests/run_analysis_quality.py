"""Explicit bounded CPU analysis evaluation. No semantic pass or downloads."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.analysis_model import LlamaTextModel
from backend.app.analysis_model_spec import MODEL_SPECS
from backend.app.analysis_schema import Nonempty, snapshot_hash, validate_source
from backend.app.store import DomainError


class EvaluationCase(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)
    case_id: Annotated[str, Field(min_length=1)]
    source_path: Annotated[str, Field(min_length=1)]
    snapshot_hash: Annotated[str, Field(pattern=r'^[a-f0-9]{64}$')]
    split: Literal['tuning', 'evaluation']
    required_facts: Annotated[tuple[Nonempty, ...], Field(min_length=1)]


class EvaluationManifest(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)
    schema_version: Annotated[int, Field(ge=1, le=1)]
    profiles: Annotated[tuple[str, ...], Field(min_length=1)]
    threads: Annotated[int, Field(ge=1)]
    repeats: Annotated[int, Field(ge=1, le=20)]
    max_case_seconds: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    max_model_rss_bytes: Annotated[int, Field(gt=0)]
    cases: Annotated[tuple[EvaluationCase, ...], Field(min_length=1)]
    pipeline: Literal['summary_prompt', 'topics_v3'] = 'summary_prompt'

    @model_validator(mode='after')
    def known_profiles_and_cases(self):
        if any(p not in MODEL_SPECS for p in self.profiles):
            raise ValueError('unknown model profile')
        if len(set(self.profiles)) != len(self.profiles):
            raise ValueError('duplicate model profile')
        if len({c.case_id for c in self.cases}) != len(self.cases):
            raise ValueError('duplicate case ID')
        return self


def load_manifest(path):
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
    """Use the application's instance lock so evaluation cannot overlap its STT."""
    folder = Path(workspace).resolve() / 'data'
    folder.mkdir(parents=True, exist_ok=True)
    lock = (folder / 'instance.lock').open('a+b')
    acquired = False
    try:
        if os.name == 'nt':
            import msvcrt
            lock.seek(0)
            if not lock.read(1):
                lock.write(b'0');lock.flush()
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
                lock.seek(0);msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()


def evaluate(manifest, sources, *, model_factory=LlamaTextModel):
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
                    started = time.monotonic()
                    model.deadline = started + manifest.max_case_seconds
                    source = sources[case.case_id]
                    text = json.dumps([{'id': s.id, 'text': s.text} for s in source.segments], ensure_ascii=False)
                    row = dict(profile=profile, case_id=case.case_id, split=case.split, repeat=repeat,
                               fingerprint=model.fingerprint, human_review_required=True,
                               source_revision=source.source_revision, snapshot_hash=snapshot_hash(source))
                    def check():
                        if time.monotonic() >= model.deadline:
                            raise DomainError('평가 시간 예산을 초과했습니다.', 409)
                    try:
                        check()
                        before=dict(model.metrics)
                        if manifest.pipeline=='topics_v3':
                            from backend.app.analysis_topics import analyze
                            output=analyze(source,model,check)
                        else:
                            output = model.generate('다음 자막의 핵심 사실·부정·조건을 보존해 한국어로 요약하라. 자료:\n' + text, schema, check)
                        check()
                        if not isinstance(output,dict):
                            raise DomainError('평가 출력 형식이 유효하지 않습니다.', 409)
                        if manifest.pipeline=='topics_v3':
                            if output.get('analysis_kind')!='chapters_only' or not output.get('chapters'):
                                raise DomainError('목차 평가 출력 형식이 유효하지 않습니다.',409)
                        elif (set(output)!={'summary'} or not isinstance(output['summary'],str)
                                or not output['summary'].strip()):
                            raise DomainError('평가 출력 형식이 유효하지 않습니다.',409)
                        peak = model.metrics.get('peak_rss_bytes') or None
                        row.update(status='generated', output=output, peak_model_rss_bytes=peak,
                                   memory_budget_assessed=peak is not None)
                        row['execution']={k:model.metrics.get(k,0)-before.get(k,0) for k in
                            ('calls','prompt_tokens','completion_tokens','generation_seconds')}
                        if peak is not None and peak > manifest.max_model_rss_bytes:
                            row['status'] = 'memory_budget_exceeded'
                    except Exception as exc:
                        row.update(status='failed', error_type=type(exc).__name__)
                        # Reset the owned process after a failure before another case.
                        model.close()
                    row['elapsed_seconds'] = time.monotonic() - started
                    report['runs'].append(row)
                    if row['status'] == 'memory_budget_exceeded':
                        memory_exceeded = True
                        break
                if memory_exceeded:
                    break
        finally:
            model.close()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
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
