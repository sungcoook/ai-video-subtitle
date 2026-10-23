"""Download pinned CPU text-analysis resources; never called during inference."""
from pathlib import Path
import argparse
import hashlib
import json
import zipfile
from download_models import transfer
from backend.app.analysis_model_spec import DEFAULT_SPEC, MODEL_SPECS, RUNTIME_TAG, RUNTIME_FILE, RUNTIME_BYTES, RUNTIME_SHA

ROOT = Path(__file__).resolve().parent
MODEL_REPO, MODEL_REVISION = DEFAULT_SPEC.artifact_repo, DEFAULT_SPEC.revision
MODEL_FILE, MODEL_BYTES, MODEL_SHA = DEFAULT_SPEC.filename, DEFAULT_SPEC.expected_bytes, DEFAULT_SPEC.sha256


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        while block := f.read(8 * 1024 * 1024):
            h.update(block)
    return h.hexdigest()


def fetch(url, target, size, sha):
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        raise RuntimeError('Resource path must not be a link.')
    if target.is_file() and target.stat().st_size == size and digest(target) == sha:
        print(f'Verified existing {target.name}', flush=True)
        return
    partial = target.with_suffix(target.suffix + '.part')
    if partial.is_symlink():
        raise RuntimeError('Partial path must not be a link.')
    print(f'Downloading {target.name} ({size / 1e6:.1f} MB)', flush=True)
    transfer(url, partial, size)
    if partial.stat().st_size != size or digest(partial) != sha:
        raise RuntimeError('Resource SHA256 or size mismatch.')
    partial.replace(target)


def prepare(profile=DEFAULT_SPEC.spec_id):
    spec = MODEL_SPECS[profile]
    runtime = ROOT / 'tools/llama'
    archive = ROOT / 'tools' / RUNTIME_FILE
    fetch(f'https://github.com/ggml-org/llama.cpp/releases/download/{RUNTIME_TAG}/{RUNTIME_FILE}',
          archive, RUNTIME_BYTES, RUNTIME_SHA)
    runtime.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        for item in z.infolist():
            target = (runtime / item.filename).resolve()
            if not target.is_relative_to(runtime.resolve()) or item.file_size > 500 * 1024 * 1024:
                raise RuntimeError('Invalid runtime archive entry.')
        z.extractall(runtime)
    folder = ROOT / 'models/text-analysis'
    fetch(f'https://huggingface.co/{spec.artifact_repo}/resolve/{spec.revision}/{spec.filename}?download=true',
          folder / spec.filename, spec.expected_bytes, spec.sha256)
    metadata = dict(model_repo=spec.artifact_repo, model_revision=spec.revision,
                    model_file=spec.filename, model_bytes=spec.expected_bytes, model_sha256=spec.sha256,
                    quantization=spec.quantization, runtime_tag=RUNTIME_TAG, runtime_sha256=RUNTIME_SHA,
                    base_model=spec.base_model, license=spec.license)
    metadata_name = 'resource.json' if spec == DEFAULT_SPEC else 'resource-' + spec.spec_id + '.json'
    (folder / metadata_name).write_text(json.dumps(metadata, indent=2), encoding='utf-8')
    print('CPU text-analysis model and runtime verified.', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', choices=tuple(MODEL_SPECS), default=DEFAULT_SPEC.spec_id)
    prepare(parser.parse_args().profile)
