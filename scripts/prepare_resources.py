"""Run only after explicit approval for downloads; never invoked by the app."""
import argparse
import hashlib
import json
import shutil
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def ffmpeg():
    folder = ROOT / 'tools/ffmpeg'
    folder.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request('https://api.github.com/repos/GyanD/codexffmpeg/releases/latest',
                                     headers={'User-Agent': 'subtitle-ai-local-setup'})
    with urllib.request.urlopen(request, timeout=30) as response:
        release = json.load(response)
    asset = next(a for a in release['assets'] if a['name'].endswith('essentials_build.zip'))
    url = asset['browser_download_url']
    archive = folder / 'download.zip'
    print('Downloading approved FFmpeg build...', flush=True)
    with urllib.request.urlopen(url, timeout=30) as source, archive.open('wb') as output:
        total, last = 0, 0
        while chunk := source.read(1024 * 1024):
            output.write(chunk)
            total += len(chunk)
            if total - last >= 10 * 1024 * 1024:
                print('Downloaded', total // 1024 // 1024, 'MB', flush=True)
                last = total
    checksum = asset['digest'].removeprefix('sha256:').lower()
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != checksum:
        raise RuntimeError('FFmpeg checksum mismatch')
    with zipfile.ZipFile(archive) as zipped:
        for member in zipped.infolist():
            name = Path(member.filename)
            if member.is_dir():
                continue
            if name.name in ('ffmpeg.exe', 'ffprobe.exe'):
                destination = folder / 'bin' / name.name
            elif name.name.lower().startswith(('license', 'readme')):
                destination = folder / name.name
            else:
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.exists():
                raise RuntimeError('Refusing to overwrite existing resource')
            with zipped.open(member) as source, destination.open('xb') as target:
                shutil.copyfileobj(source, target)
    (folder / 'source.json').write_text(json.dumps({'url': url, 'sha256': digest}, indent=2), encoding='utf-8')
    print('FFmpeg ready; system PATH unchanged.', flush=True)


def small():
    from huggingface_hub import snapshot_download
    print('Downloading approved Small model...', flush=True)
    snapshot_download('Systran/faster-whisper-small', local_dir=str(ROOT / 'models/small'),
                      cache_dir=str(ROOT / 'models/download-cache'), token=False,
                      allow_patterns=['config.json', 'preprocessor_config.json', 'model.bin',
                                      'tokenizer.json', 'vocabulary.*', 'README.md'])
    print('Small model ready; existing cache unchanged.', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('resource', choices=['ffmpeg', 'small'])
    args = parser.parse_args()
    ffmpeg() if args.resource == 'ffmpeg' else small()
