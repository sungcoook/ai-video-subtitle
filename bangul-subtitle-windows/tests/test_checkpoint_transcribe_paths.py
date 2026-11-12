"""체크포인트 기반 인식(Checkpoints.transcribe)의 제어 경로를 결정적인 디코딩 창으로 고정한다.

긴 영상을 30초 디코딩 창(window) 단위로 인식하면서, 확정된 앞부분만 체크포인트에 저장해
중지·실패 뒤에도 이어서 처리할 수 있어야 한다. 이 파일은 다음을 막는다.
- EOF·끝 위치에서 모델을 다시 부르거나, 저장된 원본을 호출자가 바꿀 수 있게 되는 것.
- 잘못된 음성 배열·커서로 디코딩을 시작하는 것, 창 경계가 뒤로 가거나 겹칠 때 앞부분을 확정하는 것.
- 재개·청크(chunk) 매핑 시 원래 영상 시각과 단어 시각을 잘못 복원하거나 디코더 입력을 바꾸는 것.
- 중지·예외·쓰기 실패 때 generator 를 닫지 않거나 확정되지 않은 내용을 저장하는 것.
가짜 객체: Decoder 가 faster-whisper WhisperModel(feature_extractor.time_per_frame·max_length·transcribe)을,
ClosingIterator 가 close 를 가진 세그먼트 generator 를 흉내 낸다. seek 100 = 1초(time_per_frame .01) 뒤 창.
Store 는 MagicMock 이고 open·prepare·write 는 patch 로 대신한다.
"""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from backend.app.checkpoints import Checkpoints
from backend.app.errors import DomainError, JobStopped


def segment(seek, start, end, text, *, tokens=(1, 2), temperature=0, words=None):
    """faster-whisper Segment 흉내(seek 는 창 시작 프레임)."""
    return SimpleNamespace(seek=seek, start=start, end=end, text=text,
                           tokens=list(tokens), temperature=temperature, words=words)


class ClosingIterator:
    def __init__(self, items):
        self.iterator = iter(items)
        self.closed = False

    def __iter__(self):
        return self

    def __next__(self):
        return next(self.iterator)

    def close(self):
        self.closed = True


class Decoder:
    feature_extractor = SimpleNamespace(time_per_frame=.01)
    max_length = 448

    def __init__(self, items):
        self.generator = ClosingIterator(items)
        # (음성 길이, transcribe 옵션) 호출 기록
        self.calls = []

    def transcribe(self, audio, **options):
        self.calls.append((len(audio), options))
        return self.generator, None


def stop_on_call(count):
    """count 번째 호출에서 JobStopped 를 던지는 중지 확인 함수."""
    calls = 0

    def check():
        nonlocal calls
        calls += 1
        if calls == count:
            raise JobStopped()
    return check


def texts(rows):
    return [row['text'] for row in rows]


class CheckpointTranscribePaths(unittest.TestCase):
    def setUp(self):
        self.store = MagicMock()
        self.manager = Checkpoints(self.store, SimpleNamespace(data=Path('fixture')))
        self.job = {'id': 'job', 'duration': 4}
        self.payload = {'status': 'prepared', 'cursor': 0, 'raw': [], 'prompt': [],
                        'chunks': [], 'original_boundary': 0}
        # 16kHz 3초
        self.audio = np.zeros(48000, dtype=np.float32)
        self.writes = []
        self.phases = []
        self.heard = []                 # 처리 중 화면 실시간 미리보기로 보낸 글

    def run_case(self, decoder, check=lambda: None):
        """저장된 체크포인트(self.payload)와 음성(self.audio)으로 transcribe 를 실행한다. write 는 복사해 기록한다."""
        def record(_job_id, payload):
            self.writes.append(deepcopy(payload))

        def phase(name, progress=False, heard=None):
            self.phases.append((name, progress))
            if heard:
                self.heard.append(heard)

        with patch.object(self.manager, 'open', return_value=self.payload), \
             patch.object(self.manager, 'prepare', return_value=self.audio), \
             patch.object(self.manager, 'write', side_effect=record):
            return self.manager.transcribe(decoder, self.job, {'language': 'ko'}, check, phase)

    def test_eof_returns_independent_copy_without_model_call(self):
        self.payload.update(status='eof', raw=[dict(start=.1, end=.8, text='기존')])
        decoder = Decoder([])
        result = self.run_case(decoder)
        self.assertEqual(result, self.payload['raw'])
        self.assertIsNot(result, self.payload['raw'])
        result[0]['text'] = '변경'
        self.assertEqual(self.payload['raw'][0]['text'], '기존')
        self.assertEqual((decoder.calls, self.writes), ([], []))

    def test_at_end_saves_eof_without_decoding(self):
        self.payload['cursor'] = len(self.audio)
        decoder = Decoder([])
        self.assertEqual(self.run_case(decoder), [])
        self.assertEqual(decoder.calls, [])
        self.assertEqual(self.writes[-1]['status'], 'eof')

    def test_empty_generator_is_closed_and_saves_eof(self):
        decoder = Decoder([])
        self.assertEqual(self.run_case(decoder), [])
        self.assertEqual(len(decoder.calls), 1)
        self.assertTrue(decoder.generator.closed)
        self.assertEqual(self.writes[-1]['status'], 'eof')

    def test_iterator_without_close_can_complete(self):
        decoder = Decoder([])
        decoder.generator = iter([segment(0, .1, .8, '내용')])
        self.assertEqual(texts(self.run_case(decoder)), ['내용'])

    def test_invalid_audio_or_cursor_is_rejected_before_decoding(self):
        # float64, 2차원, 음수 커서, 길이 초과 커서
        for audio, cursor in ((np.zeros(10, dtype=np.float64), 0),
                              (np.zeros((2, 2), dtype=np.float32), 0),
                              (np.zeros(10, dtype=np.float32), -1),
                              (np.zeros(10, dtype=np.float32), 11)):
            with self.subTest(shape=audio.shape, dtype=str(audio.dtype), cursor=cursor):
                self.audio = audio
                self.payload['cursor'] = cursor
                decoder = Decoder([])
                with self.assertRaisesRegex(DomainError, '음성 범위'):
                    self.run_case(decoder)
                self.assertEqual((decoder.calls, self.writes), ([], []))

    def test_two_windows_commit_confirmed_prefix_then_eof(self):
        decoder = Decoder([segment(0, .1, .8, '첫 창'), segment(100, 1.1, 1.8, '둘째 창')])
        result = self.run_case(decoder)
        self.assertEqual(texts(result), ['첫 창', '둘째 창'])
        self.assertEqual([(payload['cursor'], payload['status']) for payload in self.writes],
                         [(16000, 'prepared'), (48000, 'eof')])
        self.assertEqual(texts(self.writes[0]['raw']), ['첫 창'])
        self.assertEqual(self.writes[0]['prompt'], [1, 2])
        self.assertTrue(decoder.generator.closed)
        self.assertTrue(all(call.kwargs['progress'] < 1 for call in self.store.update_job.call_args_list))

    def test_multiple_segments_in_same_window_commit_together(self):
        decoder = Decoder([segment(0, .1, .4, '하나'), segment(0, .5, .8, '둘'),
                           segment(100, 1.1, 1.8, '셋')])
        result = self.run_case(decoder)
        self.assertEqual(texts(self.writes[0]['raw']), ['하나', '둘'])
        self.assertEqual(texts(result), ['하나', '둘', '셋'])

    def test_high_temperature_clears_prompt_and_adapter_is_used(self):
        decoder = Decoder([segment(0, .1, .8, '첫 창', temperature=.8), segment(100, 1.1, 1.8, '둘째 창')])
        decoder.prompt_context = MagicMock(side_effect=lambda tokens: tokens)
        self.run_case(decoder)
        decoder.prompt_context.assert_called_once_with([])
        self.assertEqual(self.writes[0]['prompt'], [])

    def test_resume_uses_cursor_offset_and_existing_prompt(self):
        self.payload.update(cursor=16000, raw=[dict(start=.1, end=.8, text='이전')], prompt=[7, 8])
        decoder = Decoder([segment(0, .1, .7, '재개')])
        result = self.run_case(decoder)
        self.assertEqual(decoder.calls[0][0], 32000)
        self.assertEqual(decoder.calls[0][1]['initial_prompt'], [7, 8])
        self.assertEqual([(row['start'], row['end'], row['text']) for row in result],
                         [(.1, .8, '이전'), (1.1, 1.7, '재개')])

    def test_resume_offsets_word_times_without_mutating_decoder_segment(self):
        self.payload['cursor'] = 16000
        word = SimpleNamespace(start=.1, end=.4, word='단어')
        item = segment(0, .1, .7, '단어', words=[word])
        decoder = Decoder([item])
        result = self.run_case(decoder)
        self.assertEqual(result[0]['words'], [dict(start=1.1, end=1.4, word='단어')])
        self.assertEqual((word.start, word.end), (.1, .4))

    def test_chunk_mapping_restores_original_time(self):
        # 음성 구간만 이어 붙인 audio(2초)를 원래 영상의 1~2초, 3~4초로 되돌린다.
        self.audio = np.zeros(32000, dtype=np.float32)
        self.payload['chunks'] = [dict(start=16000, end=32000), dict(start=48000, end=64000)]
        decoder = Decoder([segment(0, .1, .8, '첫 구간'), segment(100, 1.1, 1.8, '다음 구간')])
        result = self.run_case(decoder)
        self.assertEqual([(row['start'], row['end']) for row in result], [(1.1, 1.8), (3.1, 3.8)])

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
        decoder.max_length = 10
        decoder.prompt_context = MagicMock(side_effect=lambda tokens: tokens)
        self.run_case(decoder)
        self.assertEqual(self.writes[0]['prompt'], [16, 17, 18, 19])
        decoder.prompt_context.assert_called_once()

    def test_backwards_or_overlapping_window_never_confirms_prefix(self):
        cases = ([segment(100, 1.1, 1.5, '앞'), segment(0, 1.6, 1.8, '뒤')],
                 [segment(0, .1, 1.5, '앞', words=[SimpleNamespace(start=.1, end=1.5, word='앞')]), segment(100, 1.6, 1.8, '뒤')])
        for items in cases:
            with self.subTest(first=items[0].seek):
                self.writes.clear()
                decoder = Decoder(items)
                with self.assertRaisesRegex(DomainError, '디코딩 창 경계'):
                    self.run_case(decoder)
                self.assertEqual(self.writes, [])
                self.assertTrue(decoder.generator.closed)

    def test_wordless_tail_past_boundary_is_dropped_but_kept_in_prompt(self):
        """창 끝의 단어 없는 조각이 다음 창 시작(마지막 단어 끝)을 넘으면 그 음성은 다음 창이 다시 인식한다.
        영상을 실패시키지 않고 raw 에서만 빼며, 문맥 토큰은 라이브러리처럼 prompt 에 남긴다."""
        word = SimpleNamespace(start=.1, end=.8, word='말')
        decoder = Decoder([segment(0, .1, .8, '말', tokens=(1,), words=[word]),
                           segment(0, .9, 1.4, '...', tokens=(2,), words=[]),
                           segment(80, .9, 1.6, '다음', tokens=(3,))])
        result = self.run_case(decoder)
        self.assertEqual(texts(result), ['말', '다음'])
        self.assertEqual((self.writes[0]['cursor'], texts(self.writes[0]['raw'])), (12800, ['말']))
        self.assertEqual(self.writes[0]['prompt'], [1, 2])

    def test_live_preview_gets_worded_text_only_and_resume_preloads_raw(self):
        """미리보기에는 단어가 있는 segment 글만 바로 보낸다. 창 경계에서 버려질 수 있는 단어 없는 조각은 빼서
        다음 창이 다시 인식한 글과 겹치지 않게 한다. 재개하면 이미 확정된 raw 글이 먼저 들어간다."""
        word = SimpleNamespace(start=.1, end=.8, word='말')
        self.payload.update(cursor=8000, raw=[dict(start=.1, end=.4, text='이전')])
        decoder = Decoder([segment(0, .1, .8, ' 말 ', tokens=(1,), words=[word]),
                           segment(0, .9, 1.4, '...', tokens=(2,), words=[]),
                           segment(80, .9, 1.6, '다음', tokens=(3,), words=[word])])
        self.run_case(decoder)
        self.assertEqual(self.heard, ['이전', '말', '다음'])

    def test_stop_after_window_saves_only_confirmed_prefix(self):
        decoder = Decoder([segment(0, .1, .8, '첫 창'), segment(100, 1.1, 1.8, '둘째 창')])
        with self.assertRaises(JobStopped):
            self.run_case(decoder, stop_on_call(3))
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.writes[0]['cursor'], 16000)
        self.assertEqual(texts(self.writes[0]['raw']), ['첫 창'])
        self.assertTrue(decoder.generator.closed)

    def test_stop_after_eof_keeps_finished_checkpoint_for_resume(self):
        decoder = Decoder([segment(0, .1, .8, '완료')])
        with self.assertRaises(JobStopped):
            self.run_case(decoder, stop_on_call(3))
        self.assertEqual(self.writes[-1]['status'], 'eof')
        self.assertTrue(decoder.generator.closed)
        resumed = Decoder([])
        self.assertEqual(texts(self.run_case(resumed)), ['완료'])
        self.assertEqual(resumed.calls, [])

    def test_decoder_exception_closes_generator_without_checkpoint(self):
        class BrokenIterator(ClosingIterator):
            def __next__(self):
                raise OSError('synthetic decoder error')

        decoder = Decoder([])
        decoder.generator = BrokenIterator([])
        with self.assertRaisesRegex(OSError, 'synthetic decoder error'):
            self.run_case(decoder)
        self.assertTrue(decoder.generator.closed)
        self.assertEqual(self.writes, [])

    def test_checkpoint_write_failure_closes_decoder(self):
        decoder = Decoder([segment(0, .1, .8, '첫 창'), segment(100, 1.1, 1.8, '둘째 창')])
        with patch.object(self.manager, 'open', return_value=self.payload), \
             patch.object(self.manager, 'prepare', return_value=self.audio), \
             patch.object(self.manager, 'write', side_effect=OSError('synthetic write error')):
            with self.assertRaisesRegex(OSError, 'synthetic write error'):
                self.manager.transcribe(decoder, self.job, {}, lambda: None, lambda *args, **kwargs: None)
        self.assertTrue(decoder.generator.closed)

    def test_stop_before_decoding_makes_no_model_call(self):
        decoder = Decoder([])
        with self.assertRaises(JobStopped):
            self.run_case(decoder, stop_on_call(1))
        self.assertEqual((decoder.calls, self.writes), ([], []))

    def test_empty_text_is_not_persisted_as_completed(self):
        decoder = Decoder([segment(0, .1, .8, '   ')])
        with self.assertRaisesRegex(DomainError, '내용 검증'):
            self.run_case(decoder)
        self.assertEqual(self.writes, [])
        self.assertTrue(decoder.generator.closed)

    def test_invalid_raw_is_rejected(self):
        # 빈 텍스트, NaN 끝 시각, 시작=끝, 서로 겹치는 두 행
        cases = [[dict(start=0, end=1, text=' ')], [dict(start=0, end=float('nan'), text='x')],
                 [dict(start=1, end=1, text='x')],
                 [dict(start=0, end=2, text='x'), dict(start=1, end=3, text='y')]]
        for raw in cases:
            with self.subTest(raw=raw), self.assertRaises(DomainError):
                self.manager.validate_raw(raw)


if __name__ == '__main__':
    unittest.main()
