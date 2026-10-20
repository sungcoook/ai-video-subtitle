import os
import sys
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
LEGACY_MODEL_REPOS = {**MODEL_REPOS, 'turbo': 'mobiuslabsgmbh/faster-whisper-large-v3-turbo'}
KOREAN_TURBO_REPO = 'ghost613/faster-whisper-large-v3-turbo-korean'
KNOWN_MODEL_REPOS = {name: (repo,) for name, repo in MODEL_REPOS.items()}
KNOWN_MODEL_REPOS['turbo'] = (MODEL_REPOS['turbo'], KOREAN_TURBO_REPO)
TURBO_DIRECTORY = 'whisper-large-v3-turbo-korean-ct2'
MODEL_DESCRIPTIONS = {'small': 'Whisper Small', 'medium': 'Whisper Medium',
    'large-v3': '일반 Whisper Large-v3', 'turbo': '일반 Whisper Large-v3 Turbo · 기존 모델'}

@dataclass
class Settings:
    root: Path = field(default_factory=lambda: Path(os.getenv('SUBTITLE_WORKSPACE_ROOT', str(ROOT))).resolve())
    max_file_bytes: int = int(os.getenv('SUBTITLE_MAX_FILE_MB', '2048')) * 1024 * 1024
    max_files: int = int(os.getenv('SUBTITLE_MAX_FILES', '200'))
    upload_max_bytes: int = int(os.getenv('SUBTITLE_UPLOAD_MAX_MB', '8192')) * 1024 * 1024
    upload_reserve_bytes: int = int(os.getenv('SUBTITLE_UPLOAD_RESERVE_MB', '512')) * 1024 * 1024
    cpu_threads: int = int(os.getenv('SUBTITLE_CPU_THREADS', '4'))
    batch_max_bytes: int = int(os.getenv('SUBTITLE_BATCH_MAX_MB', '10240')) * 1024 * 1024
    batch_reserve_bytes: int = int(os.getenv('SUBTITLE_BATCH_RESERVE_MB', '512')) * 1024 * 1024
    batch_ttl_seconds: int = int(os.getenv('SUBTITLE_BATCH_TTL_SECONDS', '3600'))
    root_path: str = field(default_factory=lambda: os.getenv('SUBTITLE_ROOT_PATH', '').rstrip('/'))
    allowed_hosts: tuple = field(default_factory=lambda: tuple(
        host.strip() for host in os.getenv('SUBTITLE_ALLOWED_HOSTS', 'localhost,127.0.0.1,[::1],testserver').split(',') if host.strip()))

    @property
    def data(self):
        return self.root / 'data'

    @property
    def uploads(self):
        return self.root / 'uploads'

    @property
    def outputs(self):
        return self.root / 'outputs'

    def model_path(self, name, repo_id=None):
        if name not in MODEL_REPOS:
            return None
        repo_id = repo_id or MODEL_REPOS[name]
        if repo_id not in KNOWN_MODEL_REPOS[name]:
            return None
        korean = name == 'turbo' and repo_id == KOREAN_TURBO_REPO
        variable = 'SUBTITLE_MODEL_' + name.upper().replace('-', '_')
        if korean:
            variable += '_KOREAN'
        override = os.getenv(variable)
        if override:
            location = Path(override)
            paths = [location if location.is_absolute() else ROOT / location]
            if name == 'turbo' and not korean and location.name == TURBO_DIRECTORY:
                return None  # A former Korean override must not silently replace ordinary Turbo.
        elif korean:
            # Never use the former Turbo folder/cache as a fallback for Korean Turbo.
            paths = [self.root / 'models' / TURBO_DIRECTORY, ROOT / 'models' / TURBO_DIRECTORY]
        else:
            repo = repo_id.replace('/', '--')
            cache = Path(os.getenv('HF_HUB_CACHE', str(Path.home() / '.cache/huggingface/hub')))
            snapshots = cache / ('models--' + repo) / 'snapshots'
            ref = snapshots.parent / 'refs/main'
            paths = [self.root / 'models' / name, ROOT / 'models' / name]
            if ref.is_file():
                paths.append(snapshots / ref.read_text().strip())
            paths.extend(sorted(snapshots.glob('*'), key=lambda p: p.stat().st_mtime, reverse=True))
        for path in paths:
            required = ('model.bin', 'config.json', 'tokenizer.json')
            if korean:
                required += ('tokenizer_config.json', 'preprocessor_config.json', 'vocabulary.json')
            if not all((path / n).is_file() and (path / n).stat().st_size for n in required):
                continue
            if not any((path / n).is_file() for n in ('vocabulary.json', 'vocabulary.txt')):
                continue
            return path.resolve()
        return None

    def model_identity(self, name):
        path = self.model_path(name)
        revision = None
        if path:
            metadata = path / '.cache/huggingface/download/model.bin.metadata'
            if metadata.is_file():
                lines = metadata.read_text(encoding='utf-8').splitlines()
                revision = lines[0] if lines else None
            elif path.parent.name == 'snapshots':
                revision = path.name
        return {'model_repo': MODEL_REPOS[name], 'model_revision': revision,
                'language': 'ko', 'task': 'transcribe', 'device': 'cpu', 'compute_type': 'int8'}

    def ffmpeg(self):
        configured = os.getenv('SUBTITLE_FFMPEG')
        if configured:
            return str(Path(configured).resolve()) if Path(configured).is_file() else None
        bundled = ROOT / 'tools/ffmpeg/bin/ffmpeg.exe'
        return str(bundled) if sys.platform == 'win32' and bundled.is_file() else shutil.which('ffmpeg')
