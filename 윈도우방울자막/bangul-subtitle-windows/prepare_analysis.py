"""Download pinned CPU text-analysis resources; never called during inference."""
from pathlib import Path
import argparse
import hashlib
import json
import zipfile
from download_models import transfer

ROOT = Path(__file__).resolve().parent
MODEL_REPO = 'unsloth/Qwen3.5-4B-GGUF'
MODEL_REVISION = 'e87f176479d0855a907a41277aca2f8ee7a09523'
MODEL_FILE = 'Qwen3.5-4B-Q4_K_M.gguf'
MODEL_BYTES = 2740937888
MODEL_SHA = '00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4'
RUNTIME_TAG = 'b11789'
RUNTIME_FILE = f'llama-{RUNTIME_TAG}-bin-win-cpu-x64.zip'
RUNTIME_BYTES = 24015741
RUNTIME_SHA = 'b99906dca1bbbb8cb2a6ea328583e135a85335794d8f82b5cc43839417bed8f0'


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


def prepare():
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
    fetch(f'https://huggingface.co/{MODEL_REPO}/resolve/{MODEL_REVISION}/{MODEL_FILE}?download=true',
          folder / MODEL_FILE, MODEL_BYTES, MODEL_SHA)
    metadata = dict(model_repo=MODEL_REPO, model_revision=MODEL_REVISION,
                    model_file=MODEL_FILE, model_bytes=MODEL_BYTES, model_sha256=MODEL_SHA,
                    quantization='Q4_K_M', runtime_tag=RUNTIME_TAG, runtime_sha256=RUNTIME_SHA,
                    base_model='Qwen/Qwen3.5-4B', license='Apache-2.0')
    (folder / 'resource.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')
    print('CPU text-analysis model and runtime verified.', flush=True)


if __name__ == '__main__':
    argparse.ArgumentParser(description=__doc__).parse_args()
    prepare()
