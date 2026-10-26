import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
import shutil
import json

ROOT = Path(__file__).resolve().parents[2]
# Retain historical aliases for persisted results; new inference uses ACTIVE_MODELS.
MODEL_REPOS = {
    'small': 'Systran/faster-whisper-small',
    'medium': 'Systran/faster-whisper-medium',
    'komix-medium': 'seastar105/whisper-medium-komixv2',
    'turbo': 'mobiuslabsgmbh/faster-whisper-large-v3-turbo',
    'qwen3-asr': 'Qwen/Qwen3-ASR-0.6B-hf',
}
DEFAULT_MODEL = 'turbo'
ACTIVE_MODELS = ('small', 'medium', 'turbo')
MODEL_LABELS = {'small': 'Small', 'medium': 'Medium', 'komix-medium': 'Komix v2',
    'turbo': 'Large', 'qwen3-asr': 'Qwen3-ASR 0.6B'}
ALIGNER_REPO = 'Qwen/Qwen3-ForcedAligner-0.6B-hf'
# Keep repository identities only so historical results remain readable.
LEGACY_MODEL_REPOS = {'small': 'Systran/faster-whisper-small',
    'medium': 'Systran/faster-whisper-medium', 'large-v3': 'Systran/faster-whisper-large-v3',
    'turbo': MODEL_REPOS['turbo']}
KOREAN_TURBO_REPO = 'ghost613/faster-whisper-large-v3-turbo-korean'
KNOWN_MODEL_REPOS = {name: (repo,) for name, repo in {**LEGACY_MODEL_REPOS, **MODEL_REPOS}.items()}
KNOWN_MODEL_REPOS['turbo'] = (MODEL_REPOS['turbo'],)
TURBO_DIRECTORY = 'whisper-large-v3-turbo-korean-ct2'
MODEL_DESCRIPTIONS = {
    'small': 'Whisper Small · 적은 메모리와 빠른 처리를 우선',
    'medium': 'Whisper Medium · 처리 속도와 인식 정확도의 균형',
    'komix-medium': 'seastar105 Whisper Medium Komix v2 · 한국어 특화',
    'turbo': 'Whisper Large-v3 Turbo · 인식 품질을 우선하는 기본 모델',
    'qwen3-asr': 'Qwen3-ASR-0.6B · 한국어 인식 및 단어 시각 정렬'}

@dataclass
class Settings:
    root: Path = field(default_factory=lambda: Path(os.getenv('SUBTITLE_WORKSPACE_ROOT', str(ROOT))).resolve())
    max_file_bytes: int = int(os.getenv('SUBTITLE_MAX_FILE_MB', '2048')) * 1024 * 1024
    max_files: int = int(os.getenv('SUBTITLE_MAX_FILES', '200'))
    upload_max_bytes: int = int(os.getenv('SUBTITLE_UPLOAD_MAX_MB', '8192')) * 1024 * 1024
    upload_reserve_bytes: int = int(os.getenv('SUBTITLE_UPLOAD_RESERVE_MB', '512')) * 1024 * 1024
    cpu_threads: int = field(default_factory=lambda: max(
        1, int(os.getenv('SUBTITLE_CPU_THREADS', str(os.cpu_count() or 1)))))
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

    @property
    def state_dir(self):
        # ROOT is derived from this source file, not the Codex/user-profile path.
        # The Windows launcher uses ROOT/workspace, so logs stay beside the app.
        # Explicit isolated Settings(root=...) instances keep state with that root.
        app_workspace = (ROOT / 'workspace').resolve()
        return ROOT / '.state' if self.root.resolve() == app_workspace else self.root / '.state'

    @property
    def summary_error_log(self):
        return self.state_dir / 'summary-errors.jsonl'

    def model_path(self, name, repo_id=None):
        if name not in ACTIVE_MODELS:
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

    # Historical Qwen checkpoint identities still inspect these file signatures.
    def _qwen_path(self, directory):
        override = os.getenv('SUBTITLE_MODEL_' + directory.upper().replace('-', '_'))
        candidates = [Path(override)] if override else [self.root / 'models' / directory, ROOT / 'models' / directory]
        required = ('model.safetensors', 'config.json', 'tokenizer.json', 'tokenizer_config.json',
                    'processor_config.json', 'chat_template.jinja')
        for path in candidates:
            if not path.is_absolute(): path = ROOT / path
            if all((path / n).is_file() and (path / n).stat().st_size for n in required):
                return path.resolve()
        return None

    def aligner_path(self):
        return self._qwen_path('qwen3-aligner')

    def model_identity(self, name):
        path = self.model_path(name)
        revision = None
        if path:
            metadata = path / '.cache/huggingface/download/model.bin.metadata'
            if (path / 'source.json').is_file():
                revision = json.loads((path / 'source.json').read_text(encoding='utf-8'))['revision']
            elif metadata.is_file():
                lines = metadata.read_text(encoding='utf-8').splitlines()
                revision = lines[0] if lines else None
            elif path.parent.name == 'snapshots':
                revision = path.name
        result = {'model_repo': MODEL_REPOS[name], 'model_revision': revision,
                  'language': 'ko', 'task': 'transcribe', 'device': 'cpu',
                  'compute_type': 'dynamic-int8' if name == 'qwen3-asr' else 'int8'}
        if name == 'qwen3-asr':
            metadata = self.aligner_path() / 'source.json' if self.aligner_path() else None
            result.update(aligner_repo=ALIGNER_REPO, aligner_revision=(
                json.loads(metadata.read_text(encoding='utf-8'))['revision'] if metadata and metadata.is_file() else None))
        return result

    def ffmpeg(self):
        configured = os.getenv('SUBTITLE_FFMPEG')
        if configured:
            return str(Path(configured).resolve()) if Path(configured).is_file() else None
        bundled = ROOT / 'tools/ffmpeg/bin/ffmpeg.exe'
        return str(bundled) if sys.platform == 'win32' and bundled.is_file() else shutil.which('ffmpeg')
