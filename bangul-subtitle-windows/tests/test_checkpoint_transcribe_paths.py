"""Checkpoint transcription control paths using deterministic decoder windows."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from backend.app.checkpoints import Checkpoints
from backend.app.errors import DomainError, JobStopped


def segment(seek, start, end, text, *, tokens=(1, 2), temperature=0, words=None):
    return SimpleNamespace(seek=seek, start=start, end=end, text=text,
                           tokens=list(tokens), temperature=temperature, words=words)


class ClosingIterator:
    def __init__(self, items):
        self.iterator = iter(items)
        self.closed = False

    def __iter__(self): return self
    def __next__(self): return next(self.iterator)
    def close(self): self.closed = True


class Decoder:
    feature_extractor = SimpleNamespace(time_per_frame=.01)
    max_length = 448

    def __init__(self, items):
        self.generator = ClosingIterator(items)
        self.calls = []

    def transcribe(self, audio, **options):
        self.calls.append((len(audio), options))
        return self.generator, None


class CheckpointTranscribePaths(unittest.TestCase):
    def setUp(self):
        self.store = MagicMock()
        self.manager = Checkpoints(self.store, SimpleNamespace(data=Path('fixture')))
        self.job = {'id': 'job', 'duration': 4}
        self.payload = {'status': 'prepared', 'cursor': 0, 'raw': [], 'prompt': [],
                        'chunks': [], 'original_boundary': 0}
        self.audio = np.zeros(48000, dtype=np.float32)
        self.writes, self.phases = [], []

    def run_case(self, decoder, check=lambda: None):
        def record(_job_id, payload): self.writes.append(deepcopy(payload))
        def phase(name, progress=False): self.phases.append((name, progress))
        with patch.object(self.manager, 'open', return_value=self.payload), \
             patch.object(self.manager, 'prepare', return_value=self.audio), \
             patch.object(self.manager, 'write', side_effect=record):
            return self.manager.transcribe(decoder, self.job, {'language': 'ko'}, check, phase)

    def test_eof_returns_independent_copy_without_model_call(self):
        self.payload.update(status='eof', raw=[dict(start=.1, end=.8, text='기존')])
        decoder = Decoder([]); result = self.run_case(decoder)
        self.assertEqual(result, self.payload['raw']); self.assertIsNot(result, self.payload['raw'])
        result[0]['text'] = '변경'; self.assertEqual(self.payload['raw'][0]['text'], '기존')
        self.assertEqual((decoder.calls, self.writes), ([], []))

    def test_at_end_saves_eof_without_decoding(self):
        self.payload['cursor'] = len(self.audio)
        decoder = Decoder([]); self.assertEqual(self.run_case(decoder), [])
        self.assertEqual(decoder.calls, []); self.assertEqual(self.writes[-1]['status'], 'eof')

    def test_empty_generator_is_closed_and_saves_eof(self):
        decoder = Decoder([]); self.assertEqual(self.run_case(decoder), [])
        self.assertEqual(len(decoder.calls), 1); self.assertTrue(decoder.generator.closed)
        self.assertEqual(self.writes[-1]['status'], 'eof')

    def test_iterator_without_close_can_complete(self):
        decoder = Decoder([]); decoder.generator = iter([segment(0, .1, .8, '내용')])
        self.assertEqual([r['text'] for r in self.run_case(decoder)], ['내용'])

    def test_invalid_audio_or_cursor_is_rejected_before_decoding(self):
        for audio, cursor in ((np.zeros(10, dtype=np.float64), 0),
                              (np.zeros((2, 2), dtype=np.float32), 0),
                              (np.zeros(10, dtype=np.float32), -1),
                              (np.zeros(10, dtype=np.float32), 11)):
            with self.subTest(shape=audio.shape, dtype=str(audio.dtype), cursor=cursor):
                self.audio = audio; self.payload['cursor'] = cursor; decoder = Decoder([])
                with self.assertRaisesRegex(DomainError, '음성 범위'):
                    self.run_case(decoder)
                self.assertEqual((decoder.calls, self.writes), ([], []))

    def test_two_windows_commit_confirmed_prefix_then_eof(self):
        decoder = Decoder([segment(0, .1, .8, '첫 창'), segment(100, 1.1, 1.8, '둘째 창')])
        result = self.run_case(decoder)
        self.assertEqual([item['text'] for item in result], ['첫 창', '둘째 창'])
        self.assertEqual([(p['cursor'], p['status']) for p in self.writes], [(16000, 'prepared'), (48000, 'eof')])
        self.assertEqual([r['text'] for r in self.writes[0]['raw']], ['첫 창'])
        self.assertEqual(self.writes[0]['prompt'], [1, 2]); self.assertTrue(decoder.generator.closed)
        self.assertTrue(all(call.kwargs['progress'] < 1 for call in self.store.update_job.call_args_list))

    def test_multiple_segments_in_same_window_commit_together(self):
        decoder = Decoder([segment(0, .1, .4, '하나'), segment(0, .5, .8, '둘'),
                           segment(100, 1.1, 1.8, '셋')])
        result = self.run_case(decoder)
        self.assertEqual([r['text'] for r in self.writes[0]['raw']], ['하나', '둘'])
        self.assertEqual([r['text'] for r in result], ['하나', '둘', '셋'])

    def test_high_temperature_clears_prompt_and_adapter_is_used(self):
        decoder = Decoder([segment(0, .1, .8, '첫 창', temperature=.8), segment(100, 1.1, 1.8, '둘째 창')])
        decoder.prompt_context = MagicMock(side_effect=lambda tokens: tokens)
        self.run_case(decoder)
        decoder.prompt_context.assert_called_once_with([]); self.assertEqual(self.writes[0]['prompt'], [])

    def test_resume_uses_cursor_offset_and_existing_prompt(self):
        self.payload.update(cursor=16000, raw=[dict(start=.1, end=.8, text='이전')], prompt=[7, 8])
        decoder = Decoder([segment(0, .1, .7, '재개')]); result = self.run_case(decoder)
        self.assertEqual(decoder.calls[0][0], 32000)
        self.assertEqual(decoder.calls[0][1]['initial_prompt'], [7, 8])
        self.assertEqual([(s['start'], s['end'], s['text']) for s in result], [(.1, .8, '이전'), (1.1, 1.7, '재개')])

    def test_resume_offsets_word_times_without_mutating_decoder_segment(self):
        self.payload['cursor'] = 16000
        word = SimpleNamespace(start=.1, end=.4, word='단어')
        item = segment(0, .1, .7, '단어', words=[word]); decoder = Decoder([item])
        result = self.run_case(decoder)
        self.assertEqual(result[0]['words'], [dict(start=1.1, end=1.4, word='단어')])
        self.assertEqual((word.start, word.end), (.1, .4))

    def test_chunk_mapping_restores_original_time(self):
        self.audio = np.zeros(32000, dtype=np.float32)
        self.payload['chunks'] = [dict(start=16000, end=32000), dict(start=48000, end=64000)]
        decoder = Decoder([segment(0, .1, .8, '첫 구간'), segment(100, 1.1, 1.8, '다음 구간')])
        result = self.run_case(decoder)
        self.assertEqual([(s['start'], s['end']) for s in result], [(1.1, 1.8), (3.1, 3.8)])

    def test_chunk_mapping_restores_word_time_and_keeps_input_unchanged(self):
        self.audio = np.zeros(16000, dtype=np.float32)
        self.payload['chunks'] = [dict(start=32000, end=48000)]
        word = SimpleNamespace(start=.1, end=.4, word='단어')
        decoder = Decoder([segment(0, .1, .4, '단어', words=[word])])
        result = self.run_case(decoder)
        self.assertEqual((result[0]['start'], result[0]['end']), (2.1, 2.4))
        self.assertEqual(result[0]['words'], [dict(start=2.1, end=2.4, word='단어')])
        self.assertEqual((word.start, word.end), (.1, .4))

    def test_zero_duration_progress_is_not_divided(self):
        self.job['duration'] = 0
        self.run_case(Decoder([segment(0, .1, .8, '내용')]))
        self.assertEqual(self.store.update_job.call_args.kwargs['progress'], 0)

    def test_prompt_context_is_trimmed_before_checkpoint(self):
        decoder = Decoder([segment(0, .1, .8, '첫 창', tokens=range(20)), segment(100, 1.1, 1.8, '다음')])
        decoder.max_length = 10; decoder.prompt_context = MagicMock(side_effect=lambda tokens: tokens)
        self.run_case(decoder)
        self.assertEqual(self.writes[0]['prompt'], [16, 17, 18, 19])
        decoder.prompt_context.assert_called_once()

    def test_backwards_or_overlapping_window_never_confirms_prefix(self):
        cases = ([segment(100, 1.1, 1.5, '앞'), segment(0, 1.6, 1.8, '뒤')],
                 [segment(0, .1, 1.5, '앞'), segment(100, 1.6, 1.8, '뒤')])
        for items in cases:
            with self.subTest(first=items[0].seek):
                self.writes.clear(); decoder = Decoder(items)
                with self.assertRaisesRegex(DomainError, '디코딩 창 경계'):
                    self.run_case(decoder)
                self.assertEqual(self.writes, []); self.assertTrue(decoder.generator.closed)

    def test_stop_after_window_saves_only_confirmed_prefix(self):
        decoder = Decoder([segment(0, .1, .8, '첫 창'), segment(100, 1.1, 1.8, '둘째 창')])
        calls = 0
        def check():
            nonlocal calls
            calls += 1
            if calls == 3: raise JobStopped()
        with self.assertRaises(JobStopped): self.run_case(decoder, check)
        self.assertEqual(len(self.writes), 1); self.assertEqual(self.writes[0]['cursor'], 16000)
        self.assertEqual([r['text'] for r in self.writes[0]['raw']], ['첫 창'])
        self.assertTrue(decoder.generator.closed)

    def test_stop_after_eof_keeps_finished_checkpoint_for_resume(self):
        decoder = Decoder([segment(0, .1, .8, '완료')]); calls = 0
        def check():
            nonlocal calls
            calls += 1
            if calls == 3: raise JobStopped()
        with self.assertRaises(JobStopped): self.run_case(decoder, check)
        self.assertEqual(self.writes[-1]['status'], 'eof'); self.assertTrue(decoder.generator.closed)
        resumed = Decoder([]); self.assertEqual([r['text'] for r in self.run_case(resumed)], ['완료'])
        self.assertEqual(resumed.calls, [])

    def test_decoder_exception_closes_generator_without_checkpoint(self):
        class BrokenIterator(ClosingIterator):
            def __next__(self): raise OSError('synthetic decoder error')
        decoder = Decoder([]); decoder.generator = BrokenIterator([])
        with self.assertRaisesRegex(OSError, 'synthetic decoder error'): self.run_case(decoder)
        self.assertTrue(decoder.generator.closed); self.assertEqual(self.writes, [])

    def test_checkpoint_write_failure_closes_decoder(self):
        decoder = Decoder([segment(0, .1, .8, '첫 창'), segment(100, 1.1, 1.8, '둘째 창')])
        with patch.object(self.manager, 'open', return_value=self.payload), \
             patch.object(self.manager, 'prepare', return_value=self.audio), \
             patch.object(self.manager, 'write', side_effect=OSError('synthetic write error')):
            with self.assertRaisesRegex(OSError, 'synthetic write error'):
                self.manager.transcribe(decoder, self.job, {}, lambda: None, lambda *a, **k: None)
        self.assertTrue(decoder.generator.closed)

    def test_stop_before_decoding_makes_no_model_call(self):
        decoder = Decoder([])
        def stop(): raise JobStopped()
        with self.assertRaises(JobStopped): self.run_case(decoder, stop)
        self.assertEqual((decoder.calls, self.writes), ([], []))

    def test_empty_text_is_not_persisted_as_completed(self):
        decoder = Decoder([segment(0, .1, .8, '   ')])
        with self.assertRaisesRegex(DomainError, '내용 검증'):
            self.run_case(decoder)
        self.assertEqual(self.writes, []); self.assertTrue(decoder.generator.closed)

    def test_invalid_raw_is_rejected(self):
        cases = [[dict(start=0, end=1, text=' ')], [dict(start=0, end=float('nan'), text='x')],
                 [dict(start=1, end=1, text='x')],
                 [dict(start=0, end=2, text='x'), dict(start=1, end=3, text='y')]]
        for raw in cases:
            with self.subTest(raw=raw), self.assertRaises(DomainError):
                self.manager.validate_raw(raw)


if __name__ == '__main__':
    unittest.main()
