"""White-box paths for checkpoints, qwen_asr and clip_retry.

Real SQLite in temp folders; every model, decoder and container is a double.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace, ModuleType
import unittest
from unittest.mock import patch

import numpy as np

from backend.app import checkpoints as checkpoints_module
from backend.app.checkpoints import Checkpoints, checkpoint_manager, safe_directory, digest_file, packed
from backend.app.clip_retry import ClipRetries, decode_clip
from backend.app.config import Settings
from backend.app.errors import DomainError, JobStopped
from backend.app.qwen_asr import QwenASR, QwenCheckpoints, aligned_cues
from backend.app.store import Store
from backend.app.worker import Worker


class StoreFixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.settings = Settings(root=self.root)
        self.store = Store(self.settings.data / 'workspace.sqlite3')
        self.source = self.root / 'source.mp4'; self.source.write_bytes(b'synthetic source')

    def claimed(self, model='turbo', duration=10):
        bid = self.store.register([dict(id='job', name='source.mp4', relative_path='source.mp4',
                                        path=self.source, digest='a' * 64, duration=duration)])
        self.store.start(bid, model)
        self.assertTrue(self.store.claim_job('job'))
        return self.store.job('job')

    def put(self, content):
        raw = content if isinstance(content, str) else json.dumps(content)
        with self.store.connection() as db:
            db.execute('INSERT OR REPLACE INTO inference_checkpoints VALUES (?,?,?)',
                       ('job', raw, hashlib.sha256(raw.encode('utf-8')).hexdigest()))


def valid_payload(**changes):
    payload = dict(version=1, identity={'job_id': 'job'}, status='prepared', cursor=0, raw=[], prompt=[],
                   original_boundary=0, chunks=[], samples=10, audio_sha256=None)
    payload.update(changes)
    return payload


class SafeDirectoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_identifier_and_link_guards(self):
        self.assertEqual(safe_directory(self.root, 'job_1-a'), self.root / 'job_1-a')
        for bad in ('', 'a/b', '..', 'x' * 129, 'a b'):
            with self.assertRaises(DomainError) as caught:
                safe_directory(self.root, bad)
            self.assertEqual(caught.exception.status, 409)
        (self.root / 'x').mkdir()
        with self.assertRaisesRegex(DomainError, '링크 경로'):
            safe_directory(self.root / 'x' / '..', 'job')  # non-canonical root
        with patch.object(Path, 'is_symlink', return_value=True):
            with self.assertRaisesRegex(DomainError, '링크 경로'):
                safe_directory(self.root, 'job')

    def test_manager_selection(self):
        settings = SimpleNamespace(data=self.root)
        self.assertIs(type(checkpoint_manager(None, settings, {'model': 'qwen3-asr'})), QwenCheckpoints)
        self.assertIs(type(checkpoint_manager(None, settings, {'model': 'turbo'})), Checkpoints)


class CheckpointReadWriteTests(StoreFixture):
    def setUp(self):
        super().setUp()
        self.claimed()
        self.manager = Checkpoints(self.store, self.settings)

    def assertCorrupt(self, content):
        self.put(content)
        with self.assertRaises(DomainError) as caught:
            self.manager.read('job')
        self.assertEqual(caught.exception.status, 409, content)

    def test_absent_and_valid(self):
        self.assertIsNone(self.manager.read('job'))
        self.put(valid_payload(status='initialized', cursor=0))
        self.assertEqual(self.manager.read('job')['status'], 'initialized')
        payload = valid_payload(status='eof', cursor=10, chunks=[dict(start=0, end=4), dict(start=4, end=9)],
                                raw=[dict(start=0, end=1, text='a'), dict(start=1, end=2, text='b')])
        self.put(payload)
        self.assertEqual(self.manager.read('job'), payload)

    def test_checksum_and_version(self):
        raw = json.dumps(valid_payload())
        with self.store.connection() as db:
            db.execute('INSERT INTO inference_checkpoints VALUES (?,?,?)', ('job', raw, 'bad'))
        with self.assertRaises(DomainError):
            self.manager.read('job')
        self.assertCorrupt(valid_payload(version=2))
        self.assertCorrupt('not json')
        self.assertCorrupt('[1, 2]')

    def test_every_shape_condition(self):
        for changes in (dict(status='running'), dict(cursor=True), dict(cursor=1.0), dict(cursor=-1),
                        dict(identity={'job_id': 'other'}), dict(raw={}), dict(prompt={}), dict(prompt=[1, 'x']),
                        dict(prompt=[True]), dict(original_boundary=float('inf')), dict(original_boundary=-1),
                        dict(original_boundary='x')):
            self.assertCorrupt(valid_payload(**changes) if 'inf' not in repr(changes)
                               else json.dumps(valid_payload(**changes)))

    def test_chunk_conditions(self):
        for chunks in ([dict(start=0.0, end=1)], [dict(start=0, end=1.0)], [dict(start=2, end=2)],
                       [dict(start=0, end=4), dict(start=3, end=5)], [dict(start=-1, end=1)], [dict(end=1)], [1]):
            self.assertCorrupt(valid_payload(chunks=chunks))

    def test_cursor_beyond_samples_only_after_initialization(self):
        self.assertCorrupt(valid_payload(cursor=11))
        self.assertCorrupt(valid_payload(samples=None))
        self.put(valid_payload(status='initialized', cursor=11, samples=None))
        self.assertEqual(self.manager.read('job')['cursor'], 11)

    def test_raw_validation(self):
        for raw in ([dict(start=0, end=1, text=' ')], [dict(start=0, end=1)],
                    [dict(start=0, end=2, text='a'), dict(start=1, end=3, text='b')],
                    [dict(start=1, end=1, text='a')], [dict(start='0', end=1, text='a')], ['x']):
            self.assertCorrupt(valid_payload(raw=raw))
        self.assertCorrupt(json.dumps(valid_payload(raw=[dict(start=float('nan'), end=1, text='a')])))

    def test_non_string_raw_text_is_corruption_not_server_error(self):
        # Regression D-CK1: AttributeError from .strip() escaped as a 500.
        for text in (1, None, ['a']):
            self.assertCorrupt(valid_payload(raw=[dict(start=0, end=1, text=text)]))

    def test_write_requires_active_job(self):
        self.manager.write('job', valid_payload())
        self.store.update_job('job', state='stop_requested')
        self.manager.write('job', valid_payload(cursor=1))
        for state in ('completed', 'failed', 'stopped', 'queued'):
            self.store.update_job('job', state=state)
            with self.assertRaises(DomainError) as caught:
                self.manager.write('job', valid_payload())
            self.assertEqual(caught.exception.status, 409)
        with self.assertRaises(DomainError):
            self.manager.write('missing', valid_payload())

    def test_identity_source_disappearing_after_safety_check(self):
        job = self.store.job('job')
        with patch('backend.app.file_safety.regular_media_file', return_value=self.root / 'gone.mp4'):
            with self.assertRaisesRegex(DomainError, '원본 입력 영상이 없습니다'):
                self.manager.identity(job, {})

    def test_identity_records_model_file_signatures(self):
        model = self.root / 'model'; model.mkdir()
        for name in ('model.bin', 'config.json', 'vocabulary.txt'):
            (model / name).write_bytes(b'xx')
        with patch.object(self.settings, 'model_path', return_value=model):
            identity = self.manager.identity(self.store.job('job'), {'beam_size': 5})
        self.assertEqual(sorted(identity['model_files']), ['config.json', 'model.bin', 'vocabulary.txt'])
        self.assertEqual(identity['source_sha256'], digest_file(self.source))


class CheckpointCleanupTests(StoreFixture):
    def test_cleanup_paths(self):
        manager = Checkpoints(self.store, self.settings)
        manager.cleanup_completed('job')  # no folder: nothing to do
        folder = manager.root / 'job'; folder.mkdir(parents=True)
        (folder / 'audio.npy').write_bytes(b'a')
        (folder / ('a' * 32 + '.tmp')).write_bytes(b't')
        manager.cleanup_completed('job')
        self.assertFalse(folder.exists())
        folder.mkdir()
        (folder / 'keep.txt').write_bytes(b'k')                 # unrelated name kept
        (folder / 'audio.npy').mkdir()                          # not a regular file
        shared = self.root / 'shared.bin'; shared.write_bytes(b's')
        os.link(shared, folder / ('b' * 32 + '.tmp'))          # hard link kept
        manager.cleanup_completed('job')
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ['audio.npy', 'b' * 32 + '.tmp', 'keep.txt'])
        self.assertTrue(shared.is_file())


class Segment(SimpleNamespace):
    pass


def segment(seek, start, end, text='말', temperature=0, words=None):
    return Segment(seek=seek, start=start, end=end, text=text, tokens=[seek + 1], temperature=temperature,
                   words=words)


class FakeWhisper:
    feature_extractor = SimpleNamespace(time_per_frame=.01)  # seek 100 frames == 1 s
    max_length = 8

    def __init__(self, segments, prompt_context=None):
        self.segments, self.calls, self.closed = segments, [], 0
        if prompt_context:
            self.prompt_context = prompt_context

    def transcribe(self, audio, **options):
        self.calls.append((len(audio), dict(options)))
        model = self
        def generator():
            try:
                yield from model.segments
            finally:
                model.closed += 1
        return generator(), None


class CheckpointTranscribeTests(StoreFixture):
    def setUp(self):
        super().setUp()
        self.job = self.claimed(duration=4)
        self.manager = Checkpoints(self.store, self.settings)
        self.options = Worker.inference_options(self.job)
        self.audio = np.zeros(64000, dtype=np.float32)

    def run_transcribe(self, model, chunks=None, check=lambda: None):
        with patch('faster_whisper.audio.decode_audio', return_value=self.audio), \
             patch('faster_whisper.vad.get_speech_timestamps', return_value=chunks or []), \
             patch('faster_whisper.vad.collect_chunks', return_value=([self.audio], None)):
            return self.manager.transcribe(model, self.job, self.options, check, lambda *a, **k: None)

    def test_windows_persist_prompt_and_boundaries(self):
        words = [SimpleNamespace(start=.1, end=.2, word='말')]
        model = FakeWhisper([segment(0, .1, .5, words=words), segment(0, .6, .9),
                             segment(100, 1.1, 1.5, temperature=.9), segment(200, 2.1, 2.5)],
                            prompt_context=lambda tokens: [t for t in tokens if t < 100])
        raw = self.run_transcribe(model)
        self.assertEqual([r['start'] for r in raw], [.1, .6, 1.1, 2.1])
        self.assertEqual(raw[0]['words'], [dict(start=.1, end=.2, word='말')])
        saved = self.manager.read('job')
        self.assertEqual((saved['status'], saved['cursor'], saved['original_boundary']), ('eof', 64000, 4))
        self.assertEqual(model.closed, 1)
        # A completed checkpoint returns its raw result without decoding again.
        again = FakeWhisper([])
        self.assertEqual(self.run_transcribe(again), raw)
        self.assertEqual(again.calls, [])

    def test_resume_uses_prompt_and_vad_mapping(self):
        chunks = [dict(start=0, end=32000), dict(start=48000, end=64000)]
        first = FakeWhisper([segment(0, .1, .5), segment(100, 1.1, 1.5), segment(200, 2.1, 2.2)])
        calls = []
        def stop_on_third():
            calls.append(1)
            if len(calls) == 4: raise JobStopped()
        with self.assertRaises(JobStopped):
            self.run_transcribe(first, chunks, stop_on_third)
        saved = self.manager.read('job')
        self.assertEqual(saved['cursor'], 32000)
        self.assertEqual(saved['prompt'], [1, 101])
        second = FakeWhisper([segment(0, .5, .9)])
        raw = self.run_transcribe(second, chunks)
        self.assertEqual(second.calls[0][1]['initial_prompt'], [1, 101])
        self.assertEqual(len(raw), 3)
        self.assertGreater(raw[-1]['start'], 3)  # restored onto the original timeline

    def test_unsafe_window_boundary_is_not_persisted(self):
        for segments in ([segment(100, .1, .5), segment(50, .6, .9)],     # seek moved backwards
                         [segment(0, .1, 1.5), segment(100, 1.6, 1.9)]):  # pending cue crosses boundary
            with self.subTest(segments=segments):
                with self.assertRaisesRegex(DomainError, '디코딩 창 경계'):
                    self.run_transcribe(FakeWhisper(segments))
                self.assertEqual(self.manager.read('job')['cursor'], 0)
                with self.store.connection() as db:
                    db.execute('DELETE FROM inference_checkpoints')

    def test_invalid_audio_shape_or_cursor(self):
        self.audio = np.zeros(10, dtype=np.float64)
        with self.assertRaisesRegex(DomainError, '음성 범위'):
            self.run_transcribe(FakeWhisper([]))

    def test_cursor_at_end_skips_decoding(self):
        self.audio = np.zeros(0, dtype=np.float32)
        with patch('numpy.concatenate', return_value=self.audio):
            raw = self.run_transcribe(FakeWhisper([]))
        self.assertEqual(raw, [])

    def test_validate_raw_rejects_overlap(self):
        with self.assertRaises(DomainError):
            Checkpoints.validate_raw([dict(start=1, end=2, text='a'), dict(start=0, end=1, text='b')])


class AlignedCueTests(unittest.TestCase):
    def stamps(self, *items):
        return [dict(text=t, start_time=s, end_time=e) for t, s, e in items]

    def test_mismatches(self):
        with self.assertRaisesRegex(DomainError, '일치하지 않습니다'):
            aligned_cues('가.', self.stamps(('...', 0, 1)), 0, 5)  # empty token
        with self.assertRaisesRegex(DomainError, '모두 확인할 수 없습니다'):
            aligned_cues('가나', self.stamps(('가', 0, 1)), 0, 5)
        with self.assertRaisesRegex(DomainError, '모두 확인할 수 없습니다'):
            aligned_cues('...', [], 0, 5)

    def test_each_time_condition(self):
        for start, end in ((float('nan'), 1), (0, float('inf')), (-1, 1), (2, 1), (0, 5.1)):
            with self.assertRaisesRegex(DomainError, '순서 또는 음성 범위'):
                aligned_cues('가', self.stamps(('가', start, end)), 0, 5)
        with self.assertRaisesRegex(DomainError, '순서 또는 음성 범위'):
            aligned_cues('가나', self.stamps(('가', 1, 2), ('나', .5, 3)), 0, 5)
        # Slightly beyond the duration is clamped instead of rejected.
        self.assertEqual(aligned_cues('가', self.stamps(('가', 0, 5.04)), 0, 5)[0]['end'], 5)

    def test_zero_length_tokens(self):
        cues = aligned_cues('가 나', self.stamps(('가', 0, 1), ('나', 1, 1)), 0, 5)
        self.assertEqual(cues[0]['text'], '가 나')  # trailing zero-length token kept in the last word
        with self.assertRaisesRegex(DomainError, '유효한 발화 길이'):
            aligned_cues('가', self.stamps(('가', 1, 1)), 0, 5)

    def test_grouping_conditions(self):
        def groups(text, items):
            return [c['text'] for c in aligned_cues(text, self.stamps(*items), 0, 100)]
        self.assertEqual(groups('가 나', [('가', 0, 1), ('나', 1.2, 2)]), ['가 나'])
        self.assertEqual(groups('가 나', [('가', 0, 1), ('나', 2, 3)]), ['가', '나'])           # pause
        self.assertEqual(groups('가 나', [('가', 0, 6), ('나', 6, 7)]), ['가', '나'])           # long cue
        long = '가' * 52
        self.assertEqual(groups(long + ' 나', [(long, 0, 1), ('나', 1, 2)]), [long, '나'])       # many chars
        self.assertEqual(groups('가. 나', [('가', 0, 1), ('나', 1, 2)]), ['가.', '나'])         # sentence end


class FakeTensorInputs(dict):
    def to(self, *args):
        return self


def fake_torch():
    torch = ModuleType('torch')
    torch.float32, torch.qint8 = 'float32', 'qint8'
    torch.threads = []
    torch.set_num_threads = torch.threads.append
    class InferenceMode:
        def __enter__(self): return self
        def __exit__(self, *a): return False
    torch.inference_mode = InferenceMode
    torch.nn = SimpleNamespace(Linear=object)
    torch.quantized = []
    torch.ao = SimpleNamespace(quantization=SimpleNamespace(
        quantize_dynamic=lambda model, *a, **k: torch.quantized.append(model)))
    return torch


class QwenModelTests(unittest.TestCase):
    def test_constructor_loads_offline_quantized_models(self):
        torch = fake_torch()
        loaded = []
        class Factory:
            @staticmethod
            def from_pretrained(location, **kwargs):
                loaded.append((location, kwargs['local_files_only']))
                return SimpleNamespace(eval=lambda: f'model:{location}')
        transformers = ModuleType('transformers')
        transformers.AutoProcessor = Factory
        transformers.AutoModelForMultimodalLM = transformers.AutoModelForTokenClassification = Factory
        with patch.dict(sys.modules, {'torch': torch, 'transformers': transformers}):
            model = QwenASR(Path('asr'), Path('aligner'), threads=3)
            QwenASR(Path('asr'), Path('aligner'))
        self.assertEqual(torch.threads[0], 3)
        self.assertGreaterEqual(torch.threads[1], 1)
        self.assertEqual(model.model, 'model:asr')
        self.assertEqual(torch.quantized[:2], ['model:asr', 'model:aligner'])
        self.assertTrue(all(local for _, local in loaded))

    def recognizer(self, generated_tokens, text):
        model = QwenASR.__new__(QwenASR)
        prompt = np.zeros((1, 3))
        model.processor = SimpleNamespace(
            apply_transcription_request=lambda **k: FakeTensorInputs(input_ids=prompt),
            decode=lambda tokens, **k: [text])
        model.model = SimpleNamespace(generate=lambda **k: np.zeros((1, 3 + generated_tokens)))
        model.aligner_processor = SimpleNamespace(
            prepare_forced_aligner_inputs=lambda **k: (FakeTensorInputs(input_ids=prompt), ['w']),
            decode_forced_alignment=lambda **k: [[dict(text='안녕', start_time=0, end_time=.5)]])
        class Aligner:
            config = SimpleNamespace(timestamp_token_id=9)
            def __call__(self, **kwargs): return SimpleNamespace(logits=1)
        model.aligner = Aligner()
        return model

    def test_recognize_paths(self):
        phases = []
        with patch.dict(sys.modules, {'torch': fake_torch()}):
            with self.assertRaisesRegex(DomainError, '출력 길이 제한'):
                self.recognizer(512, '안녕').recognize(np.zeros(16000), 0, lambda: None, phases.append)
            self.assertEqual(self.recognizer(4, '  ').recognize(np.zeros(16000), 0, lambda: None, phases.append), [])
            cues = self.recognizer(4, '안녕').recognize(np.zeros(16000), 2, lambda: None, phases.append)
        self.assertEqual(phases, ['alignment'])
        self.assertEqual((cues[0]['text'], cues[0]['start'], cues[0]['end']), ('안녕', 2, 2.5))


class QwenCheckpointTests(StoreFixture):
    def setUp(self):
        super().setUp()
        self.job = self.claimed('qwen3-asr', duration=0)
        self.manager = QwenCheckpoints(self.store, self.settings)
        self.options = Worker.inference_options(self.job)

    def test_identity_records_aligner_signatures(self):
        aligner = self.root / 'aligner'; aligner.mkdir()
        for name in ('model.safetensors', 'config.json', 'chat_template.jinja', 'readme.txt'):
            (aligner / name).write_bytes(b'x')
        with patch.object(self.settings, 'aligner_path', return_value=aligner):
            identity = self.manager.identity(self.job, self.options)
        self.assertEqual(sorted(identity['qwen_files']['aligner']),
                         ['chat_template.jinja', 'config.json', 'model.safetensors'])
        self.assertNotIn('asr', identity['qwen_files'])

    def test_prepare_merges_and_splits_speech_windows(self):
        limit = 20 * 16000
        speech = [dict(start=0, end=16000), dict(start=32000, end=48000),        # merged
                  dict(start=400000, end=400000 + 2 * limit + 100)]              # split three ways
        audio = np.zeros(400000 + 2 * limit + 200, dtype=np.float32)
        payload = self.manager.open(self.job, self.options, create=True)
        with patch('faster_whisper.audio.decode_audio', return_value=audio), \
             patch('faster_whisper.vad.get_speech_timestamps', return_value=speech):
            loaded = self.manager.prepare(None, self.job, payload)
        self.assertEqual(len(loaded), len(audio))  # duration 0 keeps all decoded audio
        self.assertEqual(payload['chunks'], [dict(start=0, end=48000), dict(start=400000, end=400000 + limit),
            dict(start=400000 + limit, end=400000 + 2 * limit), dict(start=400000 + 2 * limit, end=400000 + 2 * limit + 100)])

    def prepared(self, chunks, cursor=0, status='prepared', samples=100, raw=()):
        payload = self.manager.open(self.job, self.options, create=True)
        folder = self.manager.root / 'job'; folder.mkdir(parents=True, exist_ok=True)
        np.save(folder / 'audio.npy', np.zeros(samples, dtype=np.float32), allow_pickle=False)
        payload.update(status=status, chunks=chunks, cursor=cursor, samples=samples, raw=list(raw),
                       audio_sha256=digest_file(folder / 'audio.npy'))
        self.manager.write('job', payload)

    def test_invalid_window_and_cursor(self):
        self.prepared([dict(start=0, end=200)])
        with self.assertRaisesRegex(DomainError, '음성 창 범위'):
            self.manager.transcribe(None, self.job, self.options, lambda: None, lambda *a, **k: None)
        self.prepared([dict(start=0, end=50)], cursor=30)
        with self.assertRaisesRegex(DomainError, '재개 위치'):
            self.manager.transcribe(None, self.job, self.options, lambda: None, lambda *a, **k: None)

    def test_eof_returns_saved_raw(self):
        raw = [dict(start=0, end=.001, text='끝')]
        self.prepared([dict(start=0, end=50)], cursor=100, status='eof', raw=raw)
        self.assertEqual(self.manager.transcribe(None, self.job, self.options, lambda: None,
                                                 lambda *a, **k: None), raw)

    def test_zero_duration_progress(self):
        self.prepared([dict(start=0, end=50), dict(start=60, end=100)])
        phases = []
        class Model:
            def recognize(self, audio, offset, check, phase):
                phase('alignment')
                return [dict(start=offset, end=offset + .001, text='말')]
        raw = self.manager.transcribe(Model(), self.job, self.options, lambda: None,
                                      lambda name, progress=False: phases.append(name))
        self.assertEqual(len(raw), 2)
        self.assertIn('alignment', phases)
        self.assertEqual(self.store.job('job')['progress'], 0)


class FakeFrame(SimpleNamespace):
    def to_ndarray(self):
        return self.data


class FakeContainer:
    def __init__(self, frames, audio=True):
        self.frames, self.seeks = frames, []
        self.streams = SimpleNamespace(audio=[1] if audio else [])
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def seek(self, position, backward):
        self.seeks.append(position)
    def decode(self, audio):
        return iter(self.frames)


class DecodeClipTests(unittest.TestCase):
    def decode(self, container, converted=None, begin=1, end=2):
        resampler = SimpleNamespace(resample=lambda frame: converted(frame) if converted else [frame])
        with patch('av.open', return_value=container), \
             patch('av.audio.resampler.AudioResampler', return_value=resampler):
            return decode_clip('x.mp4', begin, end, rate=10)

    def frame(self, pts, data, time_base=1):
        return FakeFrame(pts=pts, time_base=time_base, data=np.array(data, dtype=np.int16))

    def test_no_audio(self):
        with self.assertRaisesRegex(DomainError, '오디오가 없습니다'):
            self.decode(FakeContainer([], audio=False))

    def test_missing_timestamps(self):
        with self.assertRaisesRegex(DomainError, '실제 시각'):
            self.decode(FakeContainer([self.frame(None, [1])]))
        with self.assertRaisesRegex(DomainError, '실제 시각'):
            self.decode(FakeContainer([self.frame(1, [1], time_base=None)]))
        with self.assertRaisesRegex(DomainError, '변환된 오디오'):
            self.decode(FakeContainer([self.frame(1, [1])]), converted=lambda f: [FakeFrame(pts=None, time_base=1)])

    def test_nothing_written(self):
        with self.assertRaisesRegex(DomainError, '오디오를 읽지 못했습니다'):
            self.decode(FakeContainer([]))
        with self.assertRaisesRegex(DomainError, '오디오를 읽지 못했습니다'):
            self.decode(FakeContainer([self.frame(5, [1, 2])]))  # entirely after the clip

    def test_frames_are_placed_on_timeline_and_late_frames_stop(self):
        frames = [self.frame(0, [16384] * 15), self.frame(1.5, [32767] * 3), self.frame(4, [1])]
        samples = self.decode(FakeContainer(frames))
        self.assertEqual(len(samples), 10)
        self.assertTrue(np.allclose(samples[:5], .5))
        self.assertTrue(np.allclose(samples[5:8], 32767 / 32768))
        self.assertTrue(np.allclose(samples[8:], 0))


class ClipStore:
    def __init__(self, path):
        self.path, self.revision, self.state = path, 0, 'completed'
        self.row = dict(id='cue', start=20., end=23., saved_text='원문')
    def result(self, job_id):
        return dict(job=dict(id=job_id, state=self.state, revision=self.revision, duration=60., model='turbo',
                             model_repo='repo'), segments=[dict(self.row)])
    def job(self, job_id):
        return dict(id=job_id, path=str(self.path))


class ClipWorker:
    def __init__(self):
        self.stop_event, self.requests, self.model, self.fail_submit = threading.Event(), [], None, None
    def ensure_available(self): pass
    def submit_clip_retry(self, rid):
        if self.fail_submit: raise self.fail_submit
        self.requests.append(rid)
    def load_model(self, *args): return self.model


class ClipRetryBasisTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'a.mp4'; self.path.write_bytes(b'x')
        self.log = Path(temp.name) / 'clip.jsonl'
        self.store, self.worker = ClipStore(self.path), ClipWorker()
        self.service = ClipRetries(self.store, self.worker, self.log)
        decoder = patch('backend.app.clip_retry.decode_clip', return_value=np.zeros(10, dtype=np.float32))
        decoder.start(); self.addCleanup(decoder.stop)
        safety = patch('backend.app.file_safety.regular_media_file', side_effect=lambda p: Path(p))
        safety.start(); self.addCleanup(safety.stop)

    def model(self, segments):
        self.worker.model = SimpleNamespace(transcribe=lambda *a, **k: (segments, None))

    def queued(self):
        return self.service.request('job', 0, 'cue')['id']

    def test_source_conditions(self):
        self.store.state = 'processing'
        with self.assertRaisesRegex(DomainError, '변경됐습니다'):
            self.queued()
        self.store.state, self.store.revision = 'completed', 1
        with self.assertRaisesRegex(DomainError, '변경됐습니다'):
            self.queued()
        self.store.revision = 0
        for start, end in ((0, 31), (5, 5)):
            self.store.row.update(start=start, end=end)
            with self.assertRaisesRegex(DomainError, '30초 이하'):
                self.queued()
        self.store.row.update(start=0, end=30)
        self.assertEqual(self.service.status(self.queued())['status'], 'queued')

    def test_history_is_bounded_and_expires(self):
        for index in range(10):
            rid = self.queued()
            self.service.items[rid].update(status='completed', created=time.time() + index)
        oldest = min(self.service.items, key=lambda k: self.service.items[k]['created'])
        expired = next(k for k in self.service.items if k != oldest)
        self.service.items[expired]['created'] = time.time() - 4000
        self.queued()
        self.assertNotIn(expired, self.service.items)
        self.assertIn(oldest, self.service.items)
        self.assertEqual(len(self.service.items), 10)
        for rid in list(self.service.items)[:2]:
            self.service.items[rid]['created'] = 0
        self.service.items[list(self.service.items)[-1]]['status'] = 'completed'
        for rid, item in self.service.items.items(): item['status'] = 'completed'
        before = set(self.service.items)
        self.queued()
        self.assertEqual(len(self.service.items), 9)
        self.assertLess(len(before & set(self.service.items)), len(before))

    def test_full_history_pops_oldest(self):
        for index in range(10):
            rid = self.queued()
            self.service.items[rid].update(status='completed', created=time.time() + index)
        oldest = min(self.service.items, key=lambda k: self.service.items[k]['created'])
        self.queued()
        self.assertNotIn(oldest, self.service.items)
        self.assertEqual(len(self.service.items), 10)

    def test_submit_failure_discards_item(self):
        self.worker.fail_submit = RuntimeError('queue closed')
        with self.assertRaises(RuntimeError):
            self.queued()
        self.assertEqual(self.service.items, {})

    def test_status_cancel_and_failed_guards(self):
        with self.assertRaises(DomainError):
            self.service.status('missing')
        with self.assertRaises(DomainError):
            self.service.cancel('missing')
        rid = self.queued()
        self.assertEqual(self.service.cancel(rid)['status'], 'cancelled')
        self.service.failed(rid)  # a cancelled item stays cancelled
        self.assertEqual(self.service.status(rid)['status'], 'cancelled')
        self.service.failed('missing')
        self.service.items[rid]['status'] = 'completed'
        self.assertEqual(self.service.cancel(rid)['status'], 'completed')
        self.service.execute(rid)  # not queued: ignored
        self.service.execute('missing')
        self.service.items[rid]['status'] = 'running'
        self.service.failed(rid)
        self.assertEqual(self.service.status(rid)['status'], 'failed')

    def test_changed_cue_time_fails(self):
        rid = self.queued()
        self.store.row['end'] = 22.
        self.service.execute(rid)
        self.assertEqual(self.service.status(rid)['status'], 'failed')
        self.assertIn('시간이 변경', self.service.status(rid)['error'])
        self.assertEqual(json.loads(self.log.read_text(encoding='utf-8').splitlines()[0])['phase'], 'source')

    def test_stop_and_cancel_outcomes(self):
        rid = self.queued()
        self.worker.stop_event.set()
        self.service.execute(rid)
        self.assertEqual(self.service.status(rid)['status'], 'cancelled')
        self.worker.stop_event.clear()
        # A domain error after cancellation is reported as cancellation, not failure.
        rid = self.queued()
        def cancel_then_fail(*a, **k):
            self.service.items[rid]['cancel'].set()
            raise DomainError('late')
        with patch.object(self.worker, 'load_model', side_effect=cancel_then_fail):
            self.service.execute(rid)
        self.assertEqual(self.service.status(rid)['status'], 'cancelled')
        rid = self.queued()
        def stop_then_crash(*a, **k):
            self.worker.stop_event.set()
            raise RuntimeError('late')
        with patch.object(self.worker, 'load_model', side_effect=stop_then_crash):
            self.service.execute(rid)
        self.assertEqual(self.service.status(rid)['status'], 'cancelled')
        self.worker.stop_event.clear()
        self.assertFalse(self.log.exists())

    def test_cancel_during_transcription_never_publishes(self):
        rid = self.queued()
        class Segments(list):
            closed = False
            def close(self): Segments.closed = True
        segment = SimpleNamespace(text=' 말 ', words=None)
        self.model(Segments([segment]))
        original_source = self.service._source
        calls = []
        def source(*args):
            calls.append(args)
            if len(calls) == 2:
                self.service.cancel(rid)  # user cancels during the final recheck
            return original_source(*args)
        with patch.object(self.service, '_source', side_effect=source):
            self.service.execute(rid)
        self.assertTrue(Segments.closed)
        self.assertEqual(self.service.status(rid)['status'], 'cancelled')
        self.assertIsNone(self.service.status(rid)['result'])

    def test_generic_failure_is_logged_without_text(self):
        rid = self.queued()
        with patch.object(self.worker, 'load_model', side_effect=RuntimeError('secret subtitle text')):
            self.service.execute(rid)
        self.assertEqual(self.service.status(rid)['status'], 'failed')
        logged = self.log.read_text(encoding='utf-8')
        self.assertIn('model_loading', logged)
        self.assertNotIn('secret subtitle text', logged)
        quiet = ClipRetries(self.store, self.worker)
        quiet.log_failure(dict(job_id='j', id='r'), 'phase', RuntimeError())  # no diagnostic path


if __name__ == '__main__':
    unittest.main()
