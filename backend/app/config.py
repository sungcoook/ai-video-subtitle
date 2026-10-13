import os
from dataclasses import dataclass, field
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[2]
MODEL_REPOS = {
    'small': 'Systran/faster-whisper-small',
    'medium': 'Systran/faster-whisper-medium',
    'large-v3': 'Systran/faster-whisper-large-v3',
    'turbo': 'mobiuslabsgmbh/faster-whisper-large-v3-turbo',
}

@dataclass
class Settings:
    root: Path = field(default_factory=lambda: Path(os.getenv('SUBTITLE_WORKSPACE_ROOT', str(ROOT))).resolve())
    max_file_bytes: int = int(os.getenv('SUBTITLE_MAX_FILE_MB', '2048')) * 1024 * 1024
    max_files: int = int(os.getenv('SUBTITLE_MAX_FILES', '200'))
    cpu_threads: int = int(os.getenv('SUBTITLE_CPU_THREADS', '4'))

    @property
    def data(self):
        return self.root / 'data'

    @property
    def uploads(self):
        return self.root / 'uploads'

    @property
    def outputs(self):
        return self.root / 'outputs'

    def model_path(self, name):
        if name not in MODEL_REPOS:
            return None
        override = os.getenv('SUBTITLE_MODEL_' + name.upper().replace('-', '_'))
        if override:
            paths = [Path(override)]
        else:
            repo = MODEL_REPOS[name].replace('/', '--')
            cache = Path(os.getenv('HF_HUB_CACHE', str(Path.home() / '.cache/huggingface/hub')))
            snapshots = cache / ('models--' + repo) / 'snapshots'
            ref = snapshots.parent / 'refs/main'
            paths = [self.root / 'models' / name, ROOT / 'models' / name]
            if ref.is_file():
                paths.append(snapshots / ref.read_text().strip())
            paths.extend(sorted(snapshots.glob('*'), key=lambda p: p.stat().st_mtime, reverse=True))
        return next((p.resolve() for p in paths if all((p / n).is_file() for n in
            ('model.bin', 'config.json', 'tokenizer.json')) and
            any((p / n).is_file() for n in ('vocabulary.json', 'vocabulary.txt'))), None)

    def ffmpeg(self):
        configured = os.getenv('SUBTITLE_FFMPEG')
        if configured:
            return str(Path(configured).resolve()) if Path(configured).is_file() else None
        bundled = ROOT / 'tools/ffmpeg/bin/ffmpeg.exe'
        return str(bundled) if bundled.is_file() else shutil.which('ffmpeg')
