"""
config.py - 앱 전체 설정(환경 변수)과 음성 인식 모델 위치를 한곳에서 정한다.

전체 흐름에서의 위치:
  main.create_app() 이 Settings() 를 한 번 만들고 모든 서비스(Store, Worker, 업로드, 다운로드…)에 넘긴다.
  run_windows.py 가 실행 전에 SUBTITLE_* 환경 변수를 채우고, 여기서 그 값을 읽는다.

담는 것:
  1. 음성 인식 모델 표(MODEL_REPOS 등): 화면의 모델 선택지와 모델 파일 위치의 기준
  2. Settings: 업로드·다운로드 용량 제한, CPU 스레드 수, 작업 폴더 경로
  3. model_path(): 선택한 모델의 로컬 파일이 "완전히" 있는지 확인하고 그 폴더를 돌려준다
  4. ffmpeg(): 자막 입힌 MP4 내보내기에 쓸 FFmpeg 실행 파일 위치(prepare_ffmpeg.py 가 tools/ffmpeg 에 받는다)
  5. ffmpeg_fonts(): Linux 렌더용 한국어 글꼴 폴더(prepare_ffmpeg.py --platform linux 가 받는다)
  6. model_identity(): 작업을 시작할 때 기록하는 모델 신원(저장소·revision·장치)

핵심 원칙:
  1. 모델을 몰래 바꾸지 않는다. 파일이 없거나 작업에 기록된 저장소가 지금 표와 다르면 model_path() 는
     다른 모델을 대신 주지 않고 None 을 준다.
  2. 이 모듈은 파일을 내려받지 않는다. 있는지 확인하고 경로만 돌려준다(받는 일은 download_models.py·prepare_ffmpeg.py).
  3. 환경 변수 이름은 모두 SUBTITLE_ 로 시작한다. 용량은 MB(여기서 MiB 로 계산해 바이트로 바꾼다), 시간은 초다.

폴더 두 개를 구분한다:
  ROOT           앱 소스 폴더(bangul-subtitle-windows/). 모델(models/)·도구(tools/)·화면(frontend/)의 기준.
  Settings.root  작업 데이터 폴더. data/(DB·잠금·체크포인트)·uploads/·outputs/ 가 이 아래에 생긴다.
                 SUBTITLE_WORKSPACE_ROOT 로 정하고, 주지 않으면 ROOT 자체다.

여기서 읽는 환경 변수(기본값):
  SUBTITLE_WORKSPACE_ROOT(ROOT)  SUBTITLE_MAX_FILE_MB(2048)  SUBTITLE_MAX_FILES(200)
  SUBTITLE_UPLOAD_MAX_MB(8192)  SUBTITLE_UPLOAD_RESERVE_MB(512)  SUBTITLE_CPU_THREADS(논리 프로세서 수)
  SUBTITLE_BATCH_MAX_MB(10240)  SUBTITLE_BATCH_RESERVE_MB(512)  SUBTITLE_BATCH_TTL_SECONDS(3600)
  SUBTITLE_ROOT_PATH('')  SUBTITLE_ALLOWED_HOSTS(localhost,127.0.0.1,[::1],testserver)
  SUBTITLE_MODEL_COHERE·_TURBO(없음)  SUBTITLE_FFMPEG(없음)  HF_HUB_CACHE(~/.cache/huggingface/hub)
  다른 SUBTITLE_* 변수(텍스트 모델·임베딩·장치 등)는 그 값을 쓰는 모듈이 직접 읽는다.

의존: 표준 라이브러리만 사용한다. model_identity() 만 compute_device 를 호출 시점에 import 한다.
      이 모듈을 import 하는 곳: main(Settings·모델 표), store·upload_routes·worker(MODEL_REPOS·ACTIVE_MODELS),
      checkpoints(REQUIRED_MODEL_FILES·VOCABULARY_FILES)·루트의 download_models.py(model_folder_complete), api_models(DEFAULT_MODEL),
      analysis_embedding·analysis_model(ROOT, 모델 폴더 기준). 루트의 run_windows.py 는 import 하지 않고 환경 변수만 채운다.
"""
# 표준 라이브러리: json(source.json 의 revision 읽기), os(환경 변수·CPU 수), shutil(PATH 에서 ffmpeg 찾기),
# sys(OS 판별), dataclasses(Settings 필드 정의), pathlib(경로)
import json
import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

# 앱 소스 폴더(bangul-subtitle-windows/). 모델·도구·frontend 경로의 기준이다.
ROOT = Path(__file__).resolve().parents[2]

# ---------------------------------------------------------------------------
# 음성 인식 모델 (사용자 확정 R-02, 2026-12-09: Cohere Transcribe(기본)·OpenAI Whisper 중 선택)
# ---------------------------------------------------------------------------

# 화면·DB에서 쓰는 모델 ID → Hugging Face 저장소. DB의 jobs.model 에는 저장소 이름이 기록된다.
#   cohere - Cohere Transcribe 2.0(transformers, cohere_asr.py 가 돌린다)
#   turbo  - Faster Whisper Large-v3 Turbo(CTranslate2, checkpoints.py 가 돌린다). 화면 이름이 OpenAI Whisper 다
# 이 표에 없는 ID(예전 small·medium 등)는 model_path() 가 None 을 주고, 요청 본문(api_models.StartBody)도 422 로 거절한다.
# 예전 small·medium 작업은 store._with_model_metadata 가 unsupported 로 표시한다(보기·수정·다운로드만 된다).
MODEL_REPOS = {
    'cohere': 'CohereLabs/cohere-transcribe-2.0',
    'turbo':  'mobiuslabsgmbh/faster-whisper-large-v3-turbo',
}
# 요청에 model 이 없을 때의 값이자 /api/config 의 default_model.
DEFAULT_MODEL = 'cohere'
ACTIVE_MODELS = ('cohere', 'turbo')   # 화면 선택지 순서(왼쪽부터)
# 화면에 보이는 이름과 한 줄 설명. /api/config 의 models[].label·description 으로 나간다.
MODEL_LABELS = {'cohere': 'Cohere Transcribe', 'turbo': 'OpenAI Whisper'}
MODEL_DESCRIPTIONS = {
    'cohere': 'Cohere Transcribe 2.0 · 인식 정확도를 우선하는 기본 모델',
    'turbo':  'Whisper Large-v3 Turbo · 기존 방식',
}
# Whisper(CTranslate2) 폴더가 "준비됨"이려면 있어야 하는 파일. checkpoints.MODEL_FILES 도 이 값을 쓴다.
#   model.bin(가중치)·config.json·tokenizer.json 은 모두 있고 크기가 0 보다 커야 한다.
REQUIRED_MODEL_FILES = ('model.bin', 'config.json', 'tokenizer.json')
VOCABULARY_FILES = ('vocabulary.json', 'vocabulary.txt')   # 둘 중 하나만 있으면 된다
# Cohere(transformers) 폴더가 "준비됨"이려면 있어야 하는 파일. models/MODEL_MANIFEST.json 의 cohere 목록과 같다
# (tests/test_cohere_asr.py 가 맞는지 검사한다). 하위 폴더 alignment_tokenizer 는 단어 시각 정렬용이다.
COHERE_MODEL_FILES = ('config.json', 'generation_config.json', 'model.safetensors', 'processor_config.json',
                      'special_tokens_map.json', 'tokenizer.json', 'tokenizer_config.json', 'chat_template.jinja',
                      'alignment_tokenizer/tokenizer.json', 'alignment_tokenizer/tokenizer_config.json')


def model_folder_complete(name, path):
    """path 가 모델 name 의 완전한 폴더인지. 필수 파일이 모두 있고 크기가 0 보다 커야 한다(내용 해시는 보지 않는다).

    호출: Settings.model_path, 루트의 download_models.missing(설치 단계의 빠른 확인)
    왜: 받다가 끊긴 폴더(빈 가중치 등)를 준비된 것으로 보지 않기 위해서다.
    """
    def present(file):
        return (path / file).is_file() and (path / file).stat().st_size > 0
    if name == 'cohere':
        return all(present(file) for file in COHERE_MODEL_FILES)
    return all(present(file) for file in REQUIRED_MODEL_FILES) and any((path / file).is_file() for file in VOCABULARY_FILES)

# 1 MiB 의 바이트 수. 환경 변수의 "MB" 값은 이 값을 곱해 바이트로 바꾼다(2048 → 2 GiB).
MIB = 1024 * 1024


def _megabytes(variable, default):
    """환경 변수 variable(MB 단위 정수 문자열)을 바이트로 바꾼다. 없으면 default(문자열)를 쓴다.

    호출: Settings 의 필드 기본값(모듈을 import 할 때 한 번).
    실패: 정수로 읽을 수 없는 값이면 ValueError 가 나고 이 모듈의 import 가 실패한다(서버가 뜨지 않는다).
    """
    return int(os.getenv(variable, default)) * MIB


# ---------------------------------------------------------------------------
# 설정
# ---------------------------------------------------------------------------

@dataclass
class Settings:
    """앱 실행 한 번 동안 쓰는 설정 묶음.

    필드의 기본값은 환경 변수에서 읽는다. 테스트는 Settings(root=임시폴더) 처럼 직접 넘겨 격리한다.
    주의: default_factory 가 없는 필드(용량 제한 등)는 이 모듈을 import 하는 순간 한 번만 환경 변수를 읽는다.

    호출: main.create_app (settings 인자가 없을 때 Settings()), 테스트.
          만든 객체 하나를 Worker·Checkpoints·BatchDownloads·ResetJobs·라우트 모듈이 함께 쓴다.

    Attributes (괄호 안은 환경 변수와 기본값):
        root:                 작업 데이터 폴더(DB·업로드·출력). 런처는 ROOT/workspace 를 쓴다.
                              (SUBTITLE_WORKSPACE_ROOT, 기본 ROOT. 절대 경로로 바꿔 둔다)
        max_file_bytes:       업로드 파일 하나의 최대 크기, 바이트 (SUBTITLE_MAX_FILE_MB, 2048MB)
        max_files:            한 작업 묶음에 등록할 수 있는 최대 영상 수 (SUBTITLE_MAX_FILES, 200)
        upload_max_bytes:     업로드 요청 하나의 전체 최대 크기, 바이트 (SUBTITLE_UPLOAD_MAX_MB, 8192MB)
        upload_reserve_bytes: 업로드 뒤에도 디스크에 남겨 둘 여유 공간, 바이트 (SUBTITLE_UPLOAD_RESERVE_MB, 512MB)
        cpu_threads:          음성 인식에 쓸 CPU 스레드 수(기본: 논리 프로세서 전체, 사용자 요청, ENGINEERING 5.2).
                              텍스트 모델·임베딩도 이 값을 쓴다. 1 보다 작은 값은 1 로 올린다. (SUBTITLE_CPU_THREADS)
        batch_max_bytes:      일괄 다운로드 ZIP·MP4 하나의 최대 크기, 바이트 (SUBTITLE_BATCH_MAX_MB, 10240MB)
        batch_reserve_bytes:  일괄 다운로드 중 남겨 둘 디스크 여유 공간, 바이트 (SUBTITLE_BATCH_RESERVE_MB, 512MB)
        batch_ttl_seconds:    만들어 둔 일괄 다운로드 파일을 보관하는 시간, 초 (SUBTITLE_BATCH_TTL_SECONDS, 3600)
        root_path:            역방향 프록시 아래에서 서비스할 때의 URL 접두사(예: /subtitle). 끝의 / 는 뗀다.
                              모양 검사는 main.create_app 이 한다. (SUBTITLE_ROOT_PATH, 빈 문자열)
        allowed_hosts:        Host 헤더 허용 목록(DNS 재바인딩 공격 방지). 쉼표로 나눈 이름의 튜플이며
                              main 이 TrustedHostMiddleware 에 넘긴다. 'testserver' 는 테스트 클라이언트의 Host 다.
                              다른 주소로 접속하게 하려면 그 주소를 더해야 한다(ENGINEERING 3.1). (SUBTITLE_ALLOWED_HOSTS)
    용량 제한 값은 /api/config 로 화면에도 나간다(batch_reserve_bytes 는 제외).
    """
    root: Path = field(default_factory=lambda: Path(os.getenv('SUBTITLE_WORKSPACE_ROOT', str(ROOT))).resolve())
    max_file_bytes: int = _megabytes('SUBTITLE_MAX_FILE_MB', '2048')
    max_files: int = int(os.getenv('SUBTITLE_MAX_FILES', '200'))
    upload_max_bytes: int = _megabytes('SUBTITLE_UPLOAD_MAX_MB', '8192')
    upload_reserve_bytes: int = _megabytes('SUBTITLE_UPLOAD_RESERVE_MB', '512')
    cpu_threads: int = field(default_factory=lambda: max(
        1, int(os.getenv('SUBTITLE_CPU_THREADS', str(os.cpu_count() or 1)))))
    batch_max_bytes: int = _megabytes('SUBTITLE_BATCH_MAX_MB', '10240')
    batch_reserve_bytes: int = _megabytes('SUBTITLE_BATCH_RESERVE_MB', '512')
    batch_ttl_seconds: int = int(os.getenv('SUBTITLE_BATCH_TTL_SECONDS', '3600'))
    root_path: str = field(default_factory=lambda: os.getenv('SUBTITLE_ROOT_PATH', '').rstrip('/'))
    allowed_hosts: tuple = field(default_factory=lambda: tuple(
        host.strip()
        for host in os.getenv('SUBTITLE_ALLOWED_HOSTS', 'localhost,127.0.0.1,[::1],testserver').split(',')
        if host.strip()))

    # ── 작업 폴더 아래의 고정 경로 ──

    @property
    def data(self):
        """SQLite DB, 인스턴스 잠금, 체크포인트가 있는 폴더(main.lifespan 이 만든다)."""
        return self.root / 'data'

    @property
    def uploads(self):
        """업로드한 원본 영상을 보관하는 폴더."""
        return self.root / 'uploads'

    @property
    def outputs(self):
        """MP4 렌더 결과와 모델·분할 이력(JSON)을 두는 폴더."""
        return self.root / 'outputs'

    @property
    def state_dir(self):
        """진단 로그(.jsonl)를 두는 폴더.

        런처가 쓰는 ROOT/workspace 이면 앱 옆의 ROOT/.state 에 둔다(런처 로그와 같은 곳).
        테스트처럼 다른 root 를 쓰면 그 root 안의 .state 에 둬서 실제 로그를 더럽히지 않는다.
        호출: main.build_services(clip-retry-errors.jsonl 경로), summary_error_log
        주의: 폴더를 만들지는 않는다. diagnostics.ErrorLog 가 첫 기록 때 만든다.
        """
        app_workspace = (ROOT / 'workspace').resolve()
        return ROOT / '.state' if self.root.resolve() == app_workspace else self.root / '.state'

    @property
    def summary_error_log(self):
        """전체 요약 실패 진단 로그 경로(.state/summary-errors.jsonl, diagnostics.ErrorLog 형식).

        main.build_services 가 Summaries 에 넘기고, 같은 폴더의 question-errors.jsonl(문제) 경로도 이 값에서 만든다.
        """
        return self.state_dir / 'summary-errors.jsonl'

    # ── 모델과 외부 도구 위치 ──

    def model_path(self, name, repo_id=None):
        """음성 인식 모델 name 의 로컬 폴더를 돌려준다. 파일이 하나라도 없으면 None.

        입력: name    - 'cohere' | 'turbo'
              repo_id - 작업에 기록된 저장소. 지정하면 현재 표의 저장소와 같을 때만 찾는다
                        (다른 모델로 몰래 바꿔 인식하지 않기 위해서다).
        출력: 모델 폴더 Path 또는 None. None 이면 화면에 "모델 파일 없음"이 뜨고 시작 버튼이 막힌다.
        찾는 순서:
          1. 환경 변수 SUBTITLE_MODEL_<NAME> (상대 경로면 ROOT 기준)
          2. <root>/models/<name>, ROOT/models/<name>  (download_models.py 가 받는 곳)
          3. Hugging Face 캐시의 snapshots (refs/main 이 가리키는 것 먼저, 그다음 최신순)
        호출: /api/config(선택지의 available), upload_routes 의 시작·재시작·재시도 라우트, Worker(모델 로딩),
              Checkpoints.identity, model_identity()
        "완전하다"의 기준: model_folder_complete(모델별 필수 파일). 내용 해시는 검사하지 않는다.
        주의: 환경 변수를 주면 그 경로만 본다(2·3 으로 넘어가지 않는다). 부를 때마다 파일 시스템을 다시 본다(캐시 없음).
        """
        # 1) 표에 없는 모델 ID, 또는 작업에 기록된 저장소가 지금 표와 다름 → 찾지 않는다.
        if name not in ACTIVE_MODELS:
            return None
        repo_id = repo_id or MODEL_REPOS[name]
        if repo_id != MODEL_REPOS[name]:
            return None
        # 2) 후보 폴더 목록을 만든다.
        override = os.getenv('SUBTITLE_MODEL_' + name.upper())
        if override:
            location = Path(override)
            candidates = [location if location.is_absolute() else ROOT / location]
        else:
            # Hugging Face 캐시 구조: <cache>/models--<소유자>--<이름>/snapshots/<revision>/ 에 파일이 있고,
            # refs/main 파일에 main 이 가리키는 revision 이 적혀 있다.
            #   예) 'Systran/faster-whisper-small' → 'models--Systran--faster-whisper-small'
            cache = Path(os.getenv('HF_HUB_CACHE', str(Path.home() / '.cache/huggingface/hub')))
            snapshots = cache / ('models--' + repo_id.replace('/', '--')) / 'snapshots'
            main_ref = snapshots.parent / 'refs/main'
            candidates = [self.root / 'models' / name, ROOT / 'models' / name]
            if main_ref.is_file():
                candidates.append(snapshots / main_ref.read_text().strip())
            # 나머지 snapshot 은 수정 시각이 최신인 것부터. snapshots 폴더가 없으면 glob 이 비어 그냥 지나간다.
            candidates.extend(sorted(snapshots.glob('*'), key=lambda path: path.stat().st_mtime, reverse=True))
        # 3) 앞에서부터 처음으로 완전한 폴더를 돌려준다(링크를 푼 절대 경로).
        for path in candidates:
            if model_folder_complete(name, path):
                return path.resolve()
        return None

    def model_identity(self, name):
        """작업을 시작할 때 기록하는 모델 신원(저장소·revision·추론 설정).

        출력은 outputs/model_metadata/<id>.json 에 저장되고(Store.start), 나중에 결과 화면의
        모델 이력과 체크포인트 재개 검사에 쓰인다. revision 은 아래 순서로 찾는다:
          source.json(download_models.py 가 남김) → HF 다운로드 메타데이터 → snapshots 폴더 이름
        호출: upload_routes 의 시작 라우트(POST /api/batches/{id}/start)가 Store.start 에 넘긴다.
        입력: name - 'cohere' | 'turbo' (표에 없는 값이면 KeyError)
        출력: {'model_repo', 'model_revision'(못 찾으면 None), 'language': 'ko', 'task': 'transcribe',
               'device': 'cuda' | 'cpu', 'compute_type'}
               compute_type 은 turbo 면 compute_device.WHISPER_COMPUTE_TYPE | 'int8',
               cohere 면 GPU 'bfloat16', CPU 'float32' 이다(cohere_asr.CohereASR 와 같은 규칙).
        주의: 모델 폴더가 없어도(path 가 None) 예외 없이 revision=None 으로 돌려준다.
              source.json 이 깨졌거나 'revision' 키가 없으면 예외가 그대로 올라간다.
        """
        path = self.model_path(name)
        revision = None
        # revision 을 찾는 세 갈래. 앞의 것이 있으면 뒤는 보지 않는다.
        #   1. <모델 폴더>/source.json 의 'revision'
        #   2. <모델 폴더>/.cache/huggingface/download/model.bin.metadata 의 첫 줄
        #   3. 폴더가 HF 캐시의 snapshots/<revision> 이면 그 폴더 이름
        if path:
            metadata = path / '.cache/huggingface/download/model.bin.metadata'
            if (path / 'source.json').is_file():
                revision = json.loads((path / 'source.json').read_text(encoding='utf-8'))['revision']
            elif metadata.is_file():
                lines = metadata.read_text(encoding='utf-8').splitlines()
                revision = lines[0] if lines else None
            elif path.parent.name == 'snapshots':
                revision = path.name
        # 묶음을 시작하는 시점에 음성 인식이 쓰려는 장치다. 인식 중 GPU 가 실패해 CPU 로 넘어가면 실제와 다를 수 있다.
        from . import compute_device
        if name == 'cohere':
            gpu = compute_device.use('cohere')
            compute_type = 'bfloat16' if gpu else 'float32'
        else:
            gpu = compute_device.use('whisper')
            compute_type = compute_device.WHISPER_COMPUTE_TYPE if gpu else 'int8'
        return {'model_repo': MODEL_REPOS[name], 'model_revision': revision,
                'language': 'ko', 'task': 'transcribe', 'device': 'cuda' if gpu else 'cpu',
                'compute_type': compute_type}

    def ffmpeg(self):
        """MP4 렌더에 쓸 FFmpeg 경로. 없으면 None (화면의 MP4 다운로드만 비활성화된다).

        순서: 환경 변수 SUBTITLE_FFMPEG → ROOT/tools/ffmpeg/bin/ffmpeg(.exe) → PATH
        호출: main.ffmpeg_status (subtitles 필터가 있는지는 거기서 확인한다), Worker 의 MP4 렌더
        출력: 실행 파일 경로 문자열 또는 None
        주의: SUBTITLE_FFMPEG 를 줬는데 그 파일이 없으면 None 이다. 동봉본·PATH 로 넘어가지 않는다
              (운영자가 지정한 것과 다른 FFmpeg 를 조용히 쓰지 않는다).
        """
        configured = os.getenv('SUBTITLE_FFMPEG')
        if configured:
            return str(Path(configured).resolve()) if Path(configured).is_file() else None
        # OS별 실행 파일 이름: Linux 에서도 tools/ffmpeg/bin/ffmpeg 를 동봉할 수 있다
        bundled = ROOT / 'tools/ffmpeg/bin' / ('ffmpeg.exe' if sys.platform == 'win32' else 'ffmpeg')
        return str(bundled) if bundled.is_file() else shutil.which('ffmpeg')

    def ffmpeg_fonts(self):
        """FFmpeg(libass)가 자막 글꼴을 더 찾아볼 폴더. Linux 에서 받아 둔 글꼴이 있을 때만, 없으면 None.

        Windows 는 시스템 글꼴 맑은 고딕을 쓰므로 받지 않는다. Rocky 는 Noto Sans CJK 가 없으면 한글이 네모로 그려진다.
        출력: ROOT/tools/ffmpeg/fonts (Path) 또는 None. Windows 에서는 폴더가 있어도 언제나 None 이다.
        호출: Worker.render (worker.render_environment 에 넘겨 렌더용 글꼴 환경을 만든다)
        """
        fonts = ROOT / 'tools/ffmpeg/fonts'
        return fonts if sys.platform != 'win32' and fonts.is_dir() else None
