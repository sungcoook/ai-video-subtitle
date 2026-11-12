"""config·recognition_model·history·media_probe 의 화이트박스 경로 검사.

- 음성 모델 폴더 찾기(환경 변수, 작업 폴더·앱 폴더 models/, HF 캐시 snapshots)와 미완성 폴더 건너뛰기.
- 모델 신원(revision) 기록, OS별 FFmpeg 실행 파일 선택, 상태 폴더·환경 변수 해석.
- 휴지통·처리 중 판정(history), 오디오 트랙 확인(media_probe).
모델 폴더는 모두 임시 폴더의 가짜 파일이다. ROOT 를 바꿔 실제 앱 models/ 와 HF 캐시는 보지 않는다.
"""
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

from backend.app import config as config_module
from backend.app.config import Settings, MODEL_REPOS
from backend.app.errors import DomainError, JobStopped
from backend.app.history import History, ensure_batch_visible, ensure_job_visible, runtime_busy
from backend.app import media_probe
from backend.app.recognition_model import comma_token_ids, create_whisper_model, text_context_tokens
from backend.app.store import Store

APP = Path(__file__).resolve().parents[1]


def whisper_folder(path, vocabulary='vocabulary.json', empty=()):
    path.mkdir(parents=True, exist_ok=True)
    for name in ('model.bin', 'config.json', 'tokenizer.json', vocabulary):
        if name:
            (path / name).write_bytes(b'' if name in empty else b'x')
    return path


class ConfigBase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.fake_root = self.tmp / 'app'
        self.fake_root.mkdir()
        self.cache = self.tmp / 'hub'
        env = {k: v for k, v in os.environ.items() if not k.startswith('SUBTITLE_')}
        env['HF_HUB_CACHE'] = str(self.cache)
        for p in (patch.dict(os.environ, env, clear=True), patch.object(config_module, 'ROOT', self.fake_root)):
            p.start()
            self.addCleanup(p.stop)
        self.settings = Settings(root=self.tmp / 'workspace')


class ModelPathTests(ConfigBase):
    def test_inactive_and_unknown_repositories_are_rejected(self):
        self.assertIsNone(self.settings.model_path('qwen3-asr'))
        self.assertIsNone(self.settings.model_path('large-v3'))
        # 보관된 Korean Turbo 저장소는 현재 Turbo 저장소가 아니므로 찾지 않는다.
        self.assertIsNone(self.settings.model_path('turbo', 'ghost613/faster-whisper-large-v3-turbo-korean'))
        self.assertIsNone(self.settings.model_path('small', MODEL_REPOS['medium']))

    def test_absolute_override(self):
        folder = whisper_folder(self.tmp / 'override')
        with patch.dict(os.environ, {'SUBTITLE_MODEL_SMALL': str(folder)}):
            self.assertEqual(self.settings.model_path('small'), folder.resolve())

    def test_relative_override_resolves_against_root(self):
        whisper_folder(self.fake_root / 'rel/medium-model')
        with patch.dict(os.environ, {'SUBTITLE_MODEL_MEDIUM': 'rel/medium-model'}):
            self.assertEqual(self.settings.model_path('medium'), (self.fake_root / 'rel/medium-model').resolve())

    def test_workspace_models_folder_first(self):
        folder = whisper_folder(self.settings.root / 'models/small', vocabulary='vocabulary.txt')
        self.assertEqual(self.settings.model_path('small'), folder.resolve())

    def test_root_models_folder_fallback(self):
        folder = whisper_folder(self.fake_root / 'models/small')
        self.assertEqual(self.settings.model_path('small'), folder.resolve())

    def test_incomplete_folders_are_skipped(self):
        whisper_folder(self.settings.root / 'models/small', empty=('model.bin',))  # zero-size weight
        whisper_folder(self.fake_root / 'models/small', vocabulary=None)  # no vocabulary
        self.assertIsNone(self.settings.model_path('small'))

    def test_hub_ref_snapshot_then_newest_snapshot(self):
        repo = self.cache / ('models--' + MODEL_REPOS['turbo'].replace('/', '--'))
        referenced = whisper_folder(repo / 'snapshots/abc')
        (repo / 'refs').mkdir(parents=True)
        (repo / 'refs/main').write_text('abc\n')
        self.assertEqual(self.settings.model_path('turbo'), referenced.resolve())
        (repo / 'refs/main').unlink()
        newest = whisper_folder(repo / 'snapshots/def')
        os.utime(referenced, (1, 1))
        self.assertEqual(self.settings.model_path('turbo'), newest.resolve())

    def test_missing_cache_returns_none(self):
        self.assertIsNone(self.settings.model_path('turbo'))


class IdentityTests(ConfigBase):
    def test_identity_without_model(self):
        identity = self.settings.model_identity('turbo')
        self.assertEqual((identity['model_repo'], identity['model_revision'], identity['compute_type']),
                         (MODEL_REPOS['turbo'], None, 'int8'))

    def test_identity_source_json(self):
        folder = whisper_folder(self.settings.root / 'models/small')
        (folder / 'source.json').write_text(json.dumps({'revision': 'r1'}), encoding='utf-8')
        self.assertEqual(self.settings.model_identity('small')['model_revision'], 'r1')

    def test_identity_download_metadata(self):
        folder = whisper_folder(self.settings.root / 'models/small')
        metadata = folder / '.cache/huggingface/download/model.bin.metadata'
        metadata.parent.mkdir(parents=True)
        metadata.write_text('rev-meta\nhash\n', encoding='utf-8')
        self.assertEqual(self.settings.model_identity('small')['model_revision'], 'rev-meta')
        metadata.write_text('', encoding='utf-8')
        self.assertIsNone(self.settings.model_identity('small')['model_revision'])

    def test_identity_snapshot_name_and_plain_folder(self):
        repo = self.cache / ('models--' + MODEL_REPOS['small'].replace('/', '--'))
        whisper_folder(repo / 'snapshots/snap1')
        self.assertEqual(self.settings.model_identity('small')['model_revision'], 'snap1')
        whisper_folder(self.settings.root / 'models/small')
        self.assertIsNone(self.settings.model_identity('small')['model_revision'])


class FfmpegAndStateTests(ConfigBase):
    def test_configured_ffmpeg(self):
        exe = self.tmp / 'ffmpeg.exe'
        exe.write_bytes(b'x')
        with patch.dict(os.environ, {'SUBTITLE_FFMPEG': str(exe)}):
            self.assertEqual(self.settings.ffmpeg(), str(exe.resolve()))
        with patch.dict(os.environ, {'SUBTITLE_FFMPEG': str(self.tmp / 'missing.exe')}):
            self.assertIsNone(self.settings.ffmpeg())  # never silently falls back to PATH

    def test_bundled_ffmpeg_matches_platform_executable(self):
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
        launcher = Settings(root=self.fake_root / 'workspace')
        self.assertEqual(launcher.state_dir, self.fake_root / '.state')
        self.assertEqual(self.settings.state_dir, self.settings.root / '.state')
        self.assertEqual(self.settings.summary_error_log.name, 'summary-errors.jsonl')
        self.assertEqual((self.settings.data.name, self.settings.uploads.name, self.settings.outputs.name),
                         ('data', 'uploads', 'outputs'))

    def test_instance_env_parsing(self):
        with patch.dict(os.environ, {'SUBTITLE_CPU_THREADS': '0', 'SUBTITLE_ROOT_PATH': '/sub/',
                                     'SUBTITLE_ALLOWED_HOSTS': ' a ,, b ', 'SUBTITLE_WORKSPACE_ROOT': str(self.tmp)}):
            settings = Settings()
        self.assertEqual((settings.cpu_threads, settings.root_path, settings.allowed_hosts, settings.root),
                         (1, '/sub', ('a', 'b'), self.tmp.resolve()))
        with patch.dict(os.environ, {'SUBTITLE_CPU_THREADS': '3'}):
            self.assertEqual(Settings(root=self.tmp).cpu_threads, 3)

    def test_invalid_numeric_env_fails_fast_at_import(self):
        env = {**os.environ, 'SUBTITLE_MAX_FILE_MB': 'many', 'PYTHONPATH': str(APP)}
        # 자식 출력 인코딩은 환경(PYTHONIOENCODING)에 따라 달라지므로, 깨진 글자는 바꿔 읽고 영문 예외 이름만 본다.
        result = subprocess.run([sys.executable, '-B', '-c', 'import backend.app.config'], cwd=APP, env=env,
                                capture_output=True, encoding='utf-8', errors='replace', timeout=60)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('ValueError', result.stderr)


class RecognitionModelTests(unittest.TestCase):
    def test_text_context_drops_timestamp_tokens(self):
        self.assertEqual(text_context_tokens([1, 5, 50364, 7], 50364), [1, 5, 7])
        # 쉼표 토큰도 뺀다(text-context-v2): 쉼표 많은 문맥이 다음 창의 쉼표를 늘리는 고리를 끊는다.
        self.assertEqual(text_context_tokens([1, 11, 5, 50364, 7], 50364, frozenset({11})), [1, 5, 7])

    def test_comma_tokens_are_found_in_the_byte_bpe_vocabulary(self):
        vocab = {',': 11, 'Ġ,': 3182, '),': 3824, ',"': 2494, '.': 13, 'ìķĪ': 5, '<|0.00|>': 50364}
        self.assertEqual(comma_token_ids(vocab), {11, 3182, 3824, 2494})

    def test_text_context_model_paths(self):
        calls = []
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
    def test_identities_and_status(self):
        self.assertEqual(DomainError('x').status, 400)
        self.assertEqual(DomainError('x', 409).status, 409)
        # 리팩토링으로 오류 클래스의 집은 errors.py 다(store 는 가져다 쓴다).
        self.assertEqual(DomainError.__module__, 'backend.app.errors')
        self.assertEqual(JobStopped.__module__, 'backend.app.errors')


class HistoryBasisTests(unittest.TestCase):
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
    def test_unreadable_audio_container_is_domain_error(self):
        with patch.object(media_probe, 'regular_media_file', side_effect=lambda p: p), \
             patch.object(media_probe.av, 'open', side_effect=RuntimeError('corrupt')):
            with self.assertRaises(DomainError) as caught:
                media_probe.require_audio_track('x.mp4')
        self.assertIn('오디오 정보를 읽을 수 없습니다', str(caught.exception))

    def test_missing_audio_stream_keeps_specific_message(self):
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
