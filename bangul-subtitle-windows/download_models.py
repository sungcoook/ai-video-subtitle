"""Prepare pinned Small, Medium and Large-v3 Turbo checkpoints for offline inference."""
import hashlib
import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCES = {
    'small': ('Systran/faster-whisper-small', '536b0662742c02347bc0e980a01041f333bce120'),
    'medium': ('Systran/faster-whisper-medium', '08e178d48790749d25932bbc082711ddcfdfbc4f'),
    'turbo': ('mobiuslabsgmbh/faster-whisper-large-v3-turbo', '0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf'),
}


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        while data := stream.read(8 * 1024 * 1024):
            digest.update(data)
    return digest.hexdigest()


def prepared_komix(folder, repo, revision):
    try:
        meta = json.loads((folder / 'source.json').read_text(encoding='utf-8'))
        return (meta['repo_id'] == repo and meta['revision'] == revision
                and 'model.bin' in meta['files'] and all(
                    Path(name).name == name and (folder / name).is_file()
                    and (folder / name).stat().st_size == record['bytes']
                    and sha256(folder / name) == record['sha256']
                    for name, record in meta['files'].items()))
    except (OSError, ValueError, KeyError, TypeError):
        return False


def transfer(url, partial, size):
    if size < 32 * 1024 * 1024:
        with urllib.request.urlopen(url, timeout=60) as response, partial.open('wb') as output:
            while block := response.read(1024 * 1024): output.write(block)
        return
    # Bounded ranges avoid proxies buffering an entire multi-GB response.
    with urllib.request.urlopen(urllib.request.Request(url, method='HEAD'), timeout=60) as response:
        resolved = response.url
    with partial.open('wb') as output: output.truncate(size)
    block_size = 8 * 1024 * 1024
    ranges = [(start, min(start + block_size, size) - 1) for start in range(0, size, block_size)]
    def block(bounds):
        start, end = bounds
        for attempt in range(3):
            try:
                request = urllib.request.Request(resolved, headers={'Range': f'bytes={start}-{end}'})
                with urllib.request.urlopen(request, timeout=60) as response:
                    if response.status != 206 or not response.headers.get('Content-Range', '').startswith(f'bytes {start}-{end}/'):
                        raise RuntimeError('Download server did not honor the requested byte range.')
                    data = response.read(end - start + 2)
                if len(data) != end - start + 1:
                    raise RuntimeError('Incomplete download range.')
                with partial.open('r+b') as output:
                    output.seek(start); output.write(data)
                return len(data)
            except Exception:
                if attempt == 2: raise
                time.sleep(1)
    completed = 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i, count in enumerate(pool.map(block, ranges), 1):
            completed += count
            if i % 16 == 0 or completed == size:
                print(f'  {completed / 1e6:.0f} / {size / 1e6:.0f} MB', flush=True)


def missing(only='all'):
    """Names of speech checkpoints whose files the app needs are absent (cheap, no hashing)."""
    absent = []
    for directory in SOURCES:
        if only not in ('all', directory): continue
        folder = ROOT / 'models' / directory
        required = ('model.bin', 'config.json', 'tokenizer.json')
        if not all((folder / n).is_file() and (folder / n).stat().st_size for n in required) \
                or not any((folder / n).is_file() for n in ('vocabulary.json', 'vocabulary.txt')):
            absent.append(directory)
    return absent


def download(only='all'):
    for directory, (repo, revision) in SOURCES.items():
        if only not in ('all', directory): continue
        if only == 'komix' and 'komix' not in directory: continue
        if only == 'qwen' and not directory.startswith('qwen'): continue
        converted = ROOT / 'models/komix-medium'
        if 'komix' in directory and prepared_komix(converted, repo, revision):
            print('Komix CTranslate2 model already prepared.', flush=True)
            continue
        folder = ROOT / 'models' / directory
        folder.mkdir(parents=True, exist_ok=True)
        if folder.resolve() != folder.absolute():
            raise RuntimeError('Model destination must not be a link.')
        request = f'https://huggingface.co/api/models/{repo}/tree/{revision}'
        with urllib.request.urlopen(request, timeout=60) as response:
            entries = json.load(response)
        files = {}
        for entry in entries:
            name = entry['path']
            if '/' in name or not (name.endswith(('.json', '.jinja', '.safetensors', '.txt')) or name == 'model.bin'):
                continue
            target = folder / name
            expected = entry.get('lfs', {}).get('oid')
            size = entry['size']
            if target.is_symlink():
                raise RuntimeError('Model file must not be a link.')
            valid = target.is_file() and target.stat().st_size == size
            if valid and expected:
                valid = sha256(target) == expected
            if not valid:
                partial = target.with_name(name + '.part')
                if partial.is_symlink():
                    raise RuntimeError('Partial download must not be a link.')
                for attempt in range(3):
                    try:
                        print(f'Downloading {repo}/{name} ({size / 1e6:.1f} MB)', flush=True)
                        url = f'https://huggingface.co/{repo}/resolve/{revision}/{name}?download=true'
                        transfer(url, partial, size)
                        if partial.stat().st_size != size or (expected and sha256(partial) != expected):
                            raise RuntimeError('Downloaded file failed size/SHA256 verification.')
                        partial.replace(target)
                        break
                    except Exception:
                        if attempt == 2:
                            raise
                        time.sleep(1)
            files[name] = {'bytes': size, 'sha256': sha256(target)}
        (folder / 'source.json').write_text(json.dumps(
            {'repo_id': repo, 'revision': revision, 'files': files}, indent=2), encoding='utf-8')
        print(f'Verified {repo} @ {revision}', flush=True)
        if 'komix' in directory:
            convert_komix(folder, repo, revision)


def convert_komix(source, repo, revision):
    import uuid
    from transformers import WhisperTokenizerFast
    from ctranslate2.converters import TransformersConverter
    WhisperTokenizerFast.from_pretrained(str(source), local_files_only=True).save_pretrained(str(source))
    target = ROOT / 'models/komix-medium'
    partial = ROOT / 'models' / ('komix-' + uuid.uuid4().hex + '.partial')
    print('Converting Komix to CTranslate2 int8 for offline faster-whisper...', flush=True)
    TransformersConverter(str(source), copy_files=['tokenizer.json', 'preprocessor_config.json'],
        low_cpu_mem_usage=False).convert(str(partial), quantization='int8')
    target.mkdir(exist_ok=True)
    for path in partial.iterdir(): path.replace(target / path.name)
    partial.rmdir()
    files = {p.name: {'bytes': p.stat().st_size, 'sha256': sha256(p)} for p in target.iterdir() if p.is_file() and p.name != 'source.json'}
    (target / 'source.json').write_text(json.dumps({'repo_id': repo, 'revision': revision,
        'format': 'CTranslate2', 'quantization': 'int8', 'files': files}, indent=2), encoding='utf-8')
    # Only the newly downloaded redundant source weights; keep the converted model.
    (source / 'model.safetensors').unlink()
    print('Komix conversion verified; redundant source weights removed.', flush=True)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--only', choices=('all', 'small', 'medium', 'turbo'), default='all')
    parser.add_argument('--check', action='store_true', help='exit 1 when a checkpoint is missing')
    args = parser.parse_args()
    if args.check:
        absent = missing(args.only)
        if absent: print('Missing speech models: ' + ', '.join(absent), flush=True)
        raise SystemExit(1 if absent else 0)
    download(args.only)
