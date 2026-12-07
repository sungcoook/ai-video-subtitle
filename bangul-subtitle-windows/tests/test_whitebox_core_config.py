"""config·recognition_model·errors·history·media_probe 의 화이트박스 경로 검사.

- 음성 모델 폴더 찾기(환경 변수, 작업 폴더·앱 폴더 models/, HF 캐시 snapshots)와 미완성 폴더 건너뛰기.
- 모델 신원(revision) 기록, OS별 FFmpeg 실행 파일 선택, 상태 폴더·환경 변수 해석.
- recognition_model 의 prompt 문맥 정책(timestamp·쉼표 토큰 빼기), errors 의 오류 클래스 위치·기본 상태.
- 휴지통·처리 중 판정(history), 오디오 트랙 확인(media_probe).
모델 폴더는 모두 임시 폴더의 가짜 파일이다. ROOT 를 바꿔 실제 앱 models/ 와 HF 캐시는 보지 않는다.

왜: 모델 폴더 찾기·FFmpeg 선택은 설치 상태에 따라 갈래가 달라 한 PC 에서는 일부만 실행된다. 받다가 끊긴 폴더를
    준비된 것으로 보거나 지정한 것과 다른 실행 파일로 조용히 넘어가지 않는지 갈래마다 확인한다.
    history 는 진행 중 작업을 휴지통으로 보내지 못하게 막는 판정이라 조건 조합을 따로 본다.
가짜 객체·fixture:
  - ConfigBase: SUBTITLE_* 환경 변수를 모두 지우고 HF_HUB_CACHE·config.ROOT 를 임시 폴더로 바꾼 Settings.
  - whisper_folder(): faster-whisper 모델 폴더 모양의 가짜 파일 묶음(아래 정의).
  - RecognitionModelTests 의 FakeWhisper: faster_whisper.WhisperModel 자리에 끼우는 부모 클래스 대역.
  - HistoryBasisTests 는 임시 Store 에 영상 하나를 등록하고, 필요하면 summary_runs 표를 직접 만든다.
실행: bangul-subtitle-windows 에서 `.venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_whitebox_core_config.py"`
"""
# 표준 라이브러리: JSON, 환경 변수·mtime 조작, 경로, 자식 프로세스(import 실패 확인), 실행 파일 경로, 임시 폴더,
# 가짜 잠금, 가짜 객체, 테스트 틀, 대역 교체
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from backend.app import config as config_module      # ROOT·sys·shutil 을 patch 하려고 모듈째 가져온다
from backend.app.config import Settings, MODEL_REPOS  # 설정 객체, 모델 ID → Hugging Face 저장소 표
from backend.app.errors import DomainError, JobStopped  # 화면용 오류, 사용자 정지 신호
# 기록 관리: 묶음 목록·휴지통, 묶음·영상 존재/휴지통 확인, 메모리 상태의 진행 중 ID
from backend.app.history import History, ensure_batch_visible, ensure_job_visible, runtime_busy
from backend.app import media_probe                   # 모듈의 regular_media_file·av 를 patch 하려고 모듈째
# Whisper prompt 문맥 정책: 쉼표 토큰 찾기, 정책 적용 모델 생성, timestamp·쉼표 빼기
from backend.app.recognition_model import comma_token_ids, create_whisper_model, text_context_tokens
from backend.app.store import Store                   # SQLite 작업 저장소

APP = Path(__file__).resolve().parents[1]   # bangul-subtitle-windows 폴더(자식 Python 의 작업 폴더·PYTHONPATH)


def whisper_folder(path, vocabulary='vocabulary.json', empty=()):
    """path 에 model.bin·config.json·tokenizer.json·vocabulary(이름 지정) 를 만든다.

    vocabulary=None 이면 어휘 파일을 빼고, empty 에 든 이름은 0바이트로 만든다(받다가 끊긴 폴더 흉내).
    config.model_path 의 "완전한 폴더" 기준을 갈래별로 맞추거나 어기려는 용도다.
    """
    path.mkdir(parents=True, exist_ok=True)
    for name in ('model.bin', 'config.json', 'tokenizer.json', vocabulary):
        if name:
            (path / name).write_bytes(b'' if name in empty else b'x')
    return path


class ConfigBase(unittest.TestCase):
    """실제 앱 폴더·HF 캐시·운영자 환경 변수를 보지 않도록 격리한 Settings 를 준비하는 바탕 클래스."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        # fake_root 는 config.ROOT(앱 폴더) 대신, cache 는 Hugging Face 캐시 대신 쓴다.
        self.fake_root = self.tmp / 'app'
        self.fake_root.mkdir()
        self.cache = self.tmp / 'hub'
        # SUBTITLE_* 를 모두 뺀 환경으로 통째로 바꾼다(clear=True). 개발 PC 의 설정이 결과를 바꾸지 않게 한다.
        env = {k: v for k, v in os.environ.items() if not k.startswith('SUBTITLE_')}
        env['HF_HUB_CACHE'] = str(self.cache)
        for p in (patch.dict(os.environ, env, clear=True), patch.object(config_module, 'ROOT', self.fake_root)):
            p.start()
            self.addCleanup(p.stop)
        self.settings = Settings(root=self.tmp / 'workspace')


class ModelPathTests(ConfigBase):
    """Settings.model_path 의 찾는 순서(환경 변수 → 작업 폴더 models → 앱 폴더 models → HF 캐시)와 거부 조건."""

    def test_inactive_and_unknown_repositories_are_rejected(self):
        """표에 없는 모델 ID, 지금 표와 다른 저장소(옛 Korean Turbo, 다른 크기의 저장소)는 찾지 않고 None 이다."""
        self.assertIsNone(self.settings.model_path('qwen3-asr'))
        self.assertIsNone(self.settings.model_path('large-v3'))
        # 보관된 Korean Turbo 저장소는 현재 Turbo 저장소가 아니므로 찾지 않는다.
        self.assertIsNone(self.settings.model_path('turbo', 'ghost613/faster-whisper-large-v3-turbo-korean'))
        self.assertIsNone(self.settings.model_path('small', MODEL_REPOS['medium']))

    def test_absolute_override(self):
        """SUBTITLE_MODEL_SMALL 의 절대 경로가 완전한 폴더면 그 경로(링크를 푼 절대 경로)를 쓴다."""
        folder = whisper_folder(self.tmp / 'override')
        with patch.dict(os.environ, {'SUBTITLE_MODEL_SMALL': str(folder)}):
            self.assertEqual(self.settings.model_path('small'), folder.resolve())

    def test_relative_override_resolves_against_root(self):
        """환경 변수의 상대 경로는 작업 폴더가 아니라 ROOT(앱 폴더) 기준으로 푼다."""
        whisper_folder(self.fake_root / 'rel/medium-model')
        with patch.dict(os.environ, {'SUBTITLE_MODEL_MEDIUM': 'rel/medium-model'}):
            self.assertEqual(self.settings.model_path('medium'), (self.fake_root / 'rel/medium-model').resolve())

    def test_workspace_models_folder_first(self):
        """환경 변수가 없으면 <작업 폴더>/models/<이름> 을 먼저 본다. 어휘 파일은 vocabulary.txt 여도 된다."""
        folder = whisper_folder(self.settings.root / 'models/small', vocabulary='vocabulary.txt')
        self.assertEqual(self.settings.model_path('small'), folder.resolve())

    def test_root_models_folder_fallback(self):
        """작업 폴더에 없으면 ROOT/models/<이름> 을 쓴다."""
        folder = whisper_folder(self.fake_root / 'models/small')
        self.assertEqual(self.settings.model_path('small'), folder.resolve())

    def test_incomplete_folders_are_skipped(self):
        """0바이트 model.bin 이나 어휘 파일이 없는 폴더는 완전하지 않아 건너뛰고, 남은 후보가 없으면 None 이다."""
        whisper_folder(self.settings.root / 'models/small', empty=('model.bin',))  # zero-size weight
        whisper_folder(self.fake_root / 'models/small', vocabulary=None)  # no vocabulary
        self.assertIsNone(self.settings.model_path('small'))

    def test_hub_ref_snapshot_then_newest_snapshot(self):
        """HF 캐시에서는 refs/main 이 가리키는 snapshot 을 먼저 쓰고, refs/main 이 없으면 수정 시각이 가장 최근인 snapshot 이다."""
        # 캐시 폴더 이름 규칙: 'models--' + 저장소 이름의 '/' 를 '--' 로 바꾼 것
        repo = self.cache / ('models--' + MODEL_REPOS['turbo'].replace('/', '--'))
        referenced = whisper_folder(repo / 'snapshots/abc')
        (repo / 'refs').mkdir(parents=True)
        (repo / 'refs/main').write_text('abc\n')
        self.assertEqual(self.settings.model_path('turbo'), referenced.resolve())
        (repo / 'refs/main').unlink()
        newest = whisper_folder(repo / 'snapshots/def')
        # 'abc' 의 수정 시각을 1970년으로 돌려 'def' 가 확실히 최신이 되게 한다.
        os.utime(referenced, (1, 1))
        self.assertEqual(self.settings.model_path('turbo'), newest.resolve())

    def test_missing_cache_returns_none(self):
        """어느 후보에도 폴더가 없으면(캐시 폴더도 없음) None 이다."""
        self.assertIsNone(self.settings.model_path('turbo'))


class IdentityTests(ConfigBase):
    """Settings.model_identity 의 revision 을 찾는 세 갈래(source.json → 내려받기 metadata → snapshot 폴더 이름)."""

    def test_identity_without_model(self):
        """모델 폴더가 없으면 revision 은 None, 저장소는 표의 값이다.

        compute_type 'int8' 은 CPU 갈래의 값이다(GPU 를 쓰는 환경에서는 compute_device.WHISPER_COMPUTE_TYPE 이 된다).
        """
        identity = self.settings.model_identity('turbo')
        self.assertEqual((identity['model_repo'], identity['model_revision'], identity['compute_type']),
                         (MODEL_REPOS['turbo'], None, 'int8'))

    def test_identity_source_json(self):
        """모델 폴더의 source.json(download_models.py 가 쓴다)에 revision 이 있으면 그 값이다."""
        folder = whisper_folder(self.settings.root / 'models/small')
        (folder / 'source.json').write_text(json.dumps({'revision': 'r1'}), encoding='utf-8')
        self.assertEqual(self.settings.model_identity('small')['model_revision'], 'r1')

    def test_identity_download_metadata(self):
        """source.json 이 없으면 .cache/huggingface/download/model.bin.metadata 의 첫 줄, 파일이 비면 None 이다."""
        folder = whisper_folder(self.settings.root / 'models/small')
        metadata = folder / '.cache/huggingface/download/model.bin.metadata'
        metadata.parent.mkdir(parents=True)
        metadata.write_text('rev-meta\nhash\n', encoding='utf-8')
        self.assertEqual(self.settings.model_identity('small')['model_revision'], 'rev-meta')
        metadata.write_text('', encoding='utf-8')
        self.assertIsNone(self.settings.model_identity('small')['model_revision'])

    def test_identity_snapshot_name_and_plain_folder(self):
        """HF 캐시 snapshot 이면 폴더 이름이 revision 이고, 표식 없는 일반 폴더(작업 폴더 models)면 None 이다."""
        repo = self.cache / ('models--' + MODEL_REPOS['small'].replace('/', '--'))
        whisper_folder(repo / 'snapshots/snap1')
        self.assertEqual(self.settings.model_identity('small')['model_revision'], 'snap1')
        # 작업 폴더 models/small 이 생기면 찾는 순서상 그쪽이 먼저 뽑힌다.
        whisper_folder(self.settings.root / 'models/small')
        self.assertIsNone(self.settings.model_identity('small')['model_revision'])


class FfmpegAndStateTests(ConfigBase):
    """Settings.ffmpeg 선택 순서, state_dir·로그·폴더 경로, 환경 변수 해석."""

    def test_configured_ffmpeg(self):
        """SUBTITLE_FFMPEG 가 있는 파일이면 그 경로, 없는 파일이면 None(PATH 로 넘어가지 않는다)."""
        exe = self.tmp / 'ffmpeg.exe'
        exe.write_bytes(b'x')
        with patch.dict(os.environ, {'SUBTITLE_FFMPEG': str(exe)}):
            self.assertEqual(self.settings.ffmpeg(), str(exe.resolve()))
        with patch.dict(os.environ, {'SUBTITLE_FFMPEG': str(self.tmp / 'missing.exe')}):
            self.assertIsNone(self.settings.ffmpeg())  # never silently falls back to PATH

    def test_bundled_ffmpeg_matches_platform_executable(self):
        """동봉본은 OS 에 맞는 이름(win32 는 ffmpeg.exe, Linux 는 ffmpeg)만 쓰고, 없으면 PATH(shutil.which) 결과다."""
        # sys.platform 을 바꿔 한 PC 에서 Windows·Linux 갈래를 모두 탄다.
        bundled = self.fake_root / 'tools/ffmpeg/bin/ffmpeg.exe'
        bundled.parent.mkdir(parents=True)
        bundled.write_bytes(b'x')
        with patch.object(config_module.sys, 'platform', 'win32'):
            self.assertEqual(self.settings.ffmpeg(), str(bundled))
        # A Windows .exe is never used on Linux; PATH is the fallback there.
        with patch.object(config_module.sys, 'platform', 'linux'), \
             patch.object(config_module.shutil, 'which', return_value='/usr/bin/ffmpeg'):
            self.assertEqual(self.settings.ffmpeg(), '/usr/bin/ffmpeg')
        linux = bundled.with_name('ffmpeg')
        linux.write_bytes(b'x')
        with patch.object(config_module.sys, 'platform', 'linux'):
            self.assertEqual(self.settings.ffmpeg(), str(linux))
        bundled.unlink()
        with patch.object(config_module.sys, 'platform', 'win32'), \
             patch.object(config_module.shutil, 'which', return_value=None):
            self.assertIsNone(self.settings.ffmpeg())

    def test_state_dir_for_launcher_workspace_and_isolated_root(self):
        """root 가 ROOT/workspace(실행기 기본)면 ROOT/.state, 다른 root 면 그 안의 .state 다. 하위 폴더 이름도 확인한다."""
        launcher = Settings(root=self.fake_root / 'workspace')
        self.assertEqual(launcher.state_dir, self.fake_root / '.state')
        self.assertEqual(self.settings.state_dir, self.settings.root / '.state')
        self.assertEqual(self.settings.summary_error_log.name, 'summary-errors.jsonl')
        self.assertEqual((self.settings.data.name, self.settings.uploads.name, self.settings.outputs.name),
                         ('data', 'uploads', 'outputs'))

    def test_instance_env_parsing(self):
        """CPU 스레드 0 → 1 로 올림, root_path 끝 '/' 제거, 허용 호스트의 공백·빈 항목 제거, 작업 폴더 환경 변수 적용."""
        with patch.dict(os.environ, {'SUBTITLE_CPU_THREADS': '0', 'SUBTITLE_ROOT_PATH': '/sub/',
                                     'SUBTITLE_ALLOWED_HOSTS': ' a ,, b ', 'SUBTITLE_WORKSPACE_ROOT': str(self.tmp)}):
            settings = Settings()
        self.assertEqual((settings.cpu_threads, settings.root_path, settings.allowed_hosts, settings.root),
                         (1, '/sub', ('a', 'b'), self.tmp.resolve()))
        with patch.dict(os.environ, {'SUBTITLE_CPU_THREADS': '3'}):
            self.assertEqual(Settings(root=self.tmp).cpu_threads, 3)

    def test_invalid_numeric_env_fails_fast_at_import(self):
        """SUBTITLE_MAX_FILE_MB 가 숫자가 아니면 config 를 import 하는 순간 ValueError 로 끝난다(잘못된 설정으로 서버가 뜨지 않게)."""
        # 클래스 속성 기본값이 import 때 계산되므로 이미 import 된 이 프로세스가 아니라 새 Python 자식으로 확인한다.
        env = {**os.environ, 'SUBTITLE_MAX_FILE_MB': 'many', 'PYTHONPATH': str(APP)}
        # 자식 출력 인코딩은 환경(PYTHONIOENCODING)에 따라 달라지므로, 깨진 글자는 바꿔 읽고 영문 예외 이름만 본다.
        result = subprocess.run([sys.executable, '-B', '-c', 'import backend.app.config'], cwd=APP, env=env,
                                capture_output=True, encoding='utf-8', errors='replace', timeout=60)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('ValueError', result.stderr)


class RecognitionModelTests(unittest.TestCase):
    """recognition_model 의 text-context-v2 prompt 정책(timestamp·쉼표 토큰을 문맥에서 뺀다)."""

    def test_text_context_drops_timestamp_tokens(self):
        """timestamp_begin(50364, <|0.00|>) 이상 토큰을 빼고, dropped 로 준 쉼표 토큰도 뺀다."""
        self.assertEqual(text_context_tokens([1, 5, 50364, 7], 50364), [1, 5, 7])
        # 쉼표 토큰도 뺀다(text-context-v2): 쉼표 많은 문맥이 다음 창의 쉼표를 늘리는 고리를 끊는다.
        self.assertEqual(text_context_tokens([1, 11, 5, 50364, 7], 50364, frozenset({11})), [1, 5, 7])

    def test_comma_tokens_are_found_in_the_byte_bpe_vocabulary(self):
        """바이트 BPE 조각 문자열에 ',' 가 들어간 ID 만 고른다('Ġ' 는 앞 공백 표시, 'ìķĪ' 는 한글 바이트 조각)."""
        vocab = {',': 11, 'Ġ,': 3182, '),': 3824, ',"': 2494, '.': 13, 'ìķĪ': 5, '<|0.00|>': 50364}
        self.assertEqual(comma_token_ids(vocab), {11, 3182, 3824, 2494})

    def test_text_context_model_paths(self):
        """create_whisper_model: 경로는 str 로, kwargs 는 그대로 넘긴다. <|notimestamps|> 가 없으면 prompt_context 는 ValueError,
        있으면 그 다음 ID 부터를 timestamp 로 보고 쉼표와 함께 뺀다. get_prompt 도 같은 정책으로 거른 뒤 부모에 넘긴다."""
        calls = []
        # faster_whisper.WhisperModel 자리에 들어갈 부모 클래스. 어휘는 {',': 5} 이고 token_to_id 는 처음엔 늘 None 이다.
        # get_prompt 는 부모 구현 대신 받은 인자를 그대로 돌려줘 무엇이 넘어왔는지 볼 수 있게 한다.
        class FakeWhisper:
            def __init__(self, path, **kwargs):
                calls.append((path, kwargs))
                self.hf_tokenizer = SimpleNamespace(token_to_id={}.get, get_vocab=lambda: {',': 5})
            def get_prompt(self, tokenizer, previous_tokens, **kwargs):
                return previous_tokens, kwargs
        with patch('faster_whisper.WhisperModel', FakeWhisper):
            model = create_whisper_model(Path('m'), device='cpu')
        self.assertEqual(calls, [('m', {'device': 'cpu'})])
        with self.assertRaises(ValueError):
            model.prompt_context([1])
        # Small·Medium 토크나이저처럼 <|0.00|> 없이 <|notimestamps|> 만 있어도 경계를 찾아야 한다.
        model.hf_tokenizer.token_to_id = {'<|notimestamps|>': 9}.get
        self.assertEqual(model.prompt_context([1, 5, 10, 11, 2]), [1, 2])   # 5 = 쉼표, 10 이상 = timestamp
        tokens, kwargs = model.get_prompt(SimpleNamespace(timestamp_begin=10), [3, 5, 12, 4], prefix='p')
        self.assertEqual((tokens, kwargs['prefix'], kwargs['without_timestamps']), ([3, 4], 'p', False))


class ErrorsTests(unittest.TestCase):
    """errors 모듈의 오류 클래스 위치와 DomainError 기본 상태."""

    def test_identities_and_status(self):
        """DomainError 의 기본 status 는 400, 지정하면 그 값이다. 두 클래스 모두 backend.app.errors 에 정의돼 있다."""
        self.assertEqual(DomainError('x').status, 400)
        self.assertEqual(DomainError('x', 409).status, 409)
        # 리팩토링으로 오류 클래스의 집은 errors.py 다(store 는 가져다 쓴다).
        self.assertEqual(DomainError.__module__, 'backend.app.errors')
        self.assertEqual(JobStopped.__module__, 'backend.app.errors')


class HistoryBasisTests(unittest.TestCase):
    """history 의 존재·휴지통 확인, 진행 중 묶음 판정(busy), 휴지통 이동·복원 검사, 메모리 상태 진행 중 ID."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = Store(self.root / 'data/workspace.sqlite3')
        source = self.root / 'a.mp4'
        source.write_bytes(b'x')
        self.bid = self.store.register([dict(id='j1', name='a.mp4', relative_path='a.mp4', path=source,
                                             digest='a' * 64, duration=1)])

    def test_visibility_guards(self):
        """없는 묶음·영상은 404, 묶음이 휴지통(history_deleted_at 있음)이면 그 영상은 410 이다."""
        with self.store.connection() as db:
            with self.assertRaises(DomainError) as missing:
                ensure_batch_visible(db, 'nope')
            self.assertEqual(missing.exception.status, 404)
            with self.assertRaises(DomainError) as job:
                ensure_job_visible(db, 'nope')
            self.assertEqual(job.exception.status, 404)
            ensure_job_visible(db, 'j1')
            db.execute('UPDATE batches SET history_deleted_at=1')
            with self.assertRaises(DomainError) as trashed:
                ensure_job_visible(db, 'j1')
            self.assertEqual(trashed.exception.status, 410)

    def test_busy_includes_derived_tables_and_runtime_jobs(self):
        """busy: jobs 인자로 준 영상(없는 영상은 무시)의 묶음과, 파생 실행 표의 대기 행이 있는 묶음을 진행 중으로 본다."""
        # Store 만으로 만든 DB 에는 summary_runs 가 없다(Summaries 가 만든다). blocked_reason 열이 없는 최소 표를 직접 만든다.
        with self.store.connection() as db:
            db.execute('CREATE TABLE summary_runs (job_id TEXT, state TEXT)')
            self.assertEqual(History.busy(db, jobs=('missing',)), set())
            self.assertEqual(History.busy(db, jobs=('j1',)), {self.bid})
            db.execute("INSERT INTO summary_runs VALUES ('j1','queued')")
            self.assertEqual(History.busy(db), {self.bid})

    def test_paused_batch_with_waiting_derived_work_can_be_trashed(self):
        """일시중지 묶음의 대기 목차·요약은 삭제를 막지 않는다. 실행 중이거나 다른 상태의 대기 요청은 막는다."""
        with self.store.connection() as db:
            db.execute('CREATE TABLE summary_runs (job_id TEXT, state TEXT)')
            db.execute("INSERT INTO summary_runs VALUES ('j1','queued')")
            for batch_state, run_state, busy in (('stopped', 'queued', set()), ('stopped', 'pending', set()),
                                                 ('stopped', 'running', {self.bid}),
                                                 ('completed', 'pending', {self.bid})):
                db.execute('UPDATE batches SET state=?', (batch_state,))
                db.execute('UPDATE summary_runs SET state=?', (run_state,))
                self.assertEqual(History.busy(db), busy, (batch_state, run_state))
            db.execute("UPDATE batches SET state='stopped'")
            db.execute("UPDATE summary_runs SET state='queued'")
        self.assertEqual(History(self.store).change('delete', [self.bid])['changed'], 1)

    def test_change_validation(self):
        """change: ID 목록 이상(빈 목록·중복·빈 문자열·숫자·129자)·모르는 action 은 400, 없는 묶음·상태 불일치·진행 중은 409.
        통과하면 휴지통으로 옮기고(trash_count 1) 다시 복원할 수 있다."""
        history = History(self.store)
        for ids in ([], ['a', 'a'], [''], [1], ['x' * 129]):
            with self.assertRaises(DomainError):
                history.change('delete', ids)
        with self.assertRaises(DomainError):
            history.change('purge', [self.bid])
        with self.assertRaises(DomainError) as gone:
            history.change('delete', ['missing'])
        self.assertEqual(gone.exception.status, 409)
        with self.assertRaises(DomainError) as state:
            history.change('restore', [self.bid])
        self.assertEqual(state.exception.status, 409)
        with self.assertRaises(DomainError) as busy:
            history.change('delete', [self.bid], batches={self.bid})
        self.assertEqual(busy.exception.status, 409)
        self.assertEqual(history.change('delete', [self.bid])['changed'], 1)
        self.assertEqual(history.items(True)['trash_count'], 1)
        self.assertEqual(history.change('restore', [self.bid])['changed'], 1)

    def test_runtime_busy_collects_live_downloads_and_clip_retries(self):
        """일괄 ZIP 은 생성 중이거나 대여(_leases) 중인 묶음만, 구간 재인식은 대기·실행 중인 영상만 진행 중으로 모은다."""
        # BatchDownloads·ClipRetries 의 실제 판정 메서드를 가짜 상태 표(tasks·items)에 그대로 적용한다.
        downloads = SimpleNamespace(lock=threading.Lock(), tasks={
            'r1': {'state': 'ready', 'batch_id': 'b-ready'},
            'r2': {'state': 'ready', 'batch_id': 'b-leased', '_leases': {'x'}},
            'r3': {'state': 'building', 'batch_id': 'b-building'}})
        clips = SimpleNamespace(lock=threading.Lock(), items={
            'c1': {'status': 'running', 'job_id': 'j-run'}, 'c2': {'status': 'completed', 'job_id': 'j-done'}})
        # 리팩토링 후 runtime_busy 는 BatchDownloads.busy_batch_ids() 를 부른다. 같은 판정을 가짜 표에 적용한다.
        from backend.app.batch_download import BatchDownloads
        downloads.busy_batch_ids = lambda: BatchDownloads.busy_batch_ids(downloads)
        from backend.app.clip_retry import ClipRetries
        clips.busy_job_ids = lambda: ClipRetries.busy_job_ids(clips)
        app = SimpleNamespace(state=SimpleNamespace(batch_downloads=downloads, clip_retries=clips))
        self.assertEqual(runtime_busy(app), {'batches': {'b-leased', 'b-building'}, 'jobs': {'j-run'}})


class MediaProbeBasisTests(unittest.TestCase):
    """media_probe.require_audio_track 의 컨테이너 열기 실패·오디오 스트림 없음 분기."""

    def test_unreadable_audio_container_is_domain_error(self):
        """av.open 의 임의 예외는 원인을 숨긴 '오디오 정보를 읽을 수 없습니다' DomainError 가 된다."""
        # regular_media_file 은 파일 검사 없이 받은 경로를 그대로 돌려주게 한다.
        with patch.object(media_probe, 'regular_media_file', side_effect=lambda p: p), \
             patch.object(media_probe.av, 'open', side_effect=RuntimeError('corrupt')):
            with self.assertRaises(DomainError) as caught:
                media_probe.require_audio_track('x.mp4')
        self.assertIn('오디오 정보를 읽을 수 없습니다', str(caught.exception))

    def test_missing_audio_stream_keeps_specific_message(self):
        """오디오 스트림이 없을 때의 DomainError 는 일반 문구로 덮이지 않고 NO_AUDIO_MESSAGE 그대로다."""
        class Container:
            streams = SimpleNamespace(audio=[])
            def __enter__(self): return self
            def __exit__(self, *a): return False
        with patch.object(media_probe, 'regular_media_file', side_effect=lambda p: p), \
             patch.object(media_probe.av, 'open', return_value=Container()):
            with self.assertRaises(DomainError) as caught:
                media_probe.require_audio_track('x.mp4')
        self.assertEqual(str(caught.exception), media_probe.NO_AUDIO_MESSAGE)


if __name__ == '__main__':
    unittest.main()
