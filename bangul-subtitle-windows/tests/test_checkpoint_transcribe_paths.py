"""체크포인트 기반 인식(Checkpoints.transcribe)의 제어 경로를 결정적인 디코딩 창으로 고정한다.

긴 영상을 30초 디코딩 창(window) 단위로 인식하면서, 확정된 앞부분만 체크포인트에 저장해
중지·실패 뒤에도 이어서 처리할 수 있어야 한다. 이 파일은 다음을 막는다.
- EOF·끝 위치에서 모델을 다시 부르거나, 저장된 원본을 호출자가 바꿀 수 있게 되는 것.
- 잘못된 음성 배열·커서로 디코딩을 시작하는 것, 창 경계가 뒤로 가거나 겹칠 때 앞부분을 확정하는 것.
- 재개·청크(chunk) 매핑 시 원래 영상 시각과 단어 시각을 잘못 복원하거나 디코더 입력을 바꾸는 것.
- 중지·예외·쓰기 실패 때 generator 를 닫지 않거나 확정되지 않은 내용을 저장하는 것.
가짜 객체: Decoder 가 faster-whisper WhisperModel(feature_extractor.time_per_frame·max_length·transcribe)을,
ClosingIterator 가 close 를 가진 세그먼트 generator 를 흉내 낸다. seek 100 = 1초(time_per_frame .01) 뒤 창.
Store 는 MagicMock 이고 open·prepare·write 는 patch 로 대신한다. 음성 표본 단위는 16kHz(16000 = 1초)다.
대상: backend/app/checkpoints.py 의 Checkpoints.transcribe·validate_raw (호출: Worker._process_job).
실행(bangul-subtitle-windows 에서 .venv 의 Python 으로):
  python -B -m unittest discover -s tests -p "test_checkpoint_transcribe_paths.py"   또는 전체 검사 scripts/test.ps1
"""
# 표준 라이브러리: deepcopy - 저장 순간의 체크포인트 payload 를 복사해 기록, SimpleNamespace - Segment·단어 대역
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import numpy as np   # numpy - 16kHz float32 음성 배열(준비된 음성 대역)

from backend.app.checkpoints import Checkpoints   # 검사 대상: 창 단위 인식과 체크포인트 저장
from backend.app.errors import DomainError, JobStopped


def segment(seek, start, end, text, *, tokens=(1, 2), temperature=0, words=None):
    """faster-whisper Segment 흉내(seek 는 창 시작 프레임)."""
    return SimpleNamespace(seek=seek, start=start, end=end, text=text,
                           tokens=list(tokens), temperature=temperature, words=words)


class ClosingIterator:
    """close() 를 가진 세그먼트 generator 대역. transcribe 가 끝·중지·예외 때 close 를 불렀는지 closed 로 본다."""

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
    """faster-whisper WhisperModel 대역. 정해 둔 세그먼트 generator 를 돌려주고 transcribe 호출을 기록한다."""

    feature_extractor = SimpleNamespace(time_per_frame=.01)   # 프레임 1개 = 0.01초(seek 100 = 1초)
    max_length = 448   # Whisper 디코더 최대 토큰 수(prompt 는 마지막 max_length//2 - 1 개만 남긴다)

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
    """결과 행 목록의 text 만 뽑는다."""
    return [row['text'] for row in rows]


class CheckpointTranscribePaths(unittest.TestCase):
    """Checkpoints.transcribe 의 EOF·창 확정·재개·청크 시각 복원·중지·실패 경로를 하나씩 본다."""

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
        """이미 eof 인 체크포인트는 모델을 부르지 않고 저장된 raw 의 독립 복사본을 돌려준다."""
        self.payload.update(status='eof', raw=[dict(start=.1, end=.8, text='기존')])
        decoder = Decoder([])
        result = self.run_case(decoder)
        self.assertEqual(result, self.payload['raw'])
        self.assertIsNot(result, self.payload['raw'])
        result[0]['text'] = '변경'
        self.assertEqual(self.payload['raw'][0]['text'], '기존')
        self.assertEqual((decoder.calls, self.writes), ([], []))

    def test_at_end_saves_eof_without_decoding(self):
        """커서가 음성 끝이면 디코딩 없이 eof 로 저장한다."""
        self.payload['cursor'] = len(self.audio)
        decoder = Decoder([])
        self.assertEqual(self.run_case(decoder), [])
        self.assertEqual(decoder.calls, [])
        self.assertEqual(self.writes[-1]['status'], 'eof')

    def test_empty_generator_is_closed_and_saves_eof(self):
        """세그먼트가 하나도 없으면 generator 를 닫고 eof 로 저장한다."""
        decoder = Decoder([])
        self.assertEqual(self.run_case(decoder), [])
        self.assertEqual(len(decoder.calls), 1)
        self.assertTrue(decoder.generator.closed)
        self.assertEqual(self.writes[-1]['status'], 'eof')

    def test_iterator_without_close_can_complete(self):
        """close 가 없는 일반 이터레이터도 끝까지 처리할 수 있다."""
        decoder = Decoder([])
        decoder.generator = iter([segment(0, .1, .8, '내용')])
        self.assertEqual(texts(self.run_case(decoder)), ['내용'])

    def test_invalid_audio_or_cursor_is_rejected_before_decoding(self):
        """float32 1차원이 아닌 음성이나 범위 밖 커서는 디코딩·저장 전에 거부한다."""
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
        """둘째 창이 시작되면 첫 창까지(커서 1초=16000)를 확정 저장하고, 끝나면 eof 를 저장한다. 진행률은 1 미만이다."""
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
        """같은 창(seek)의 세그먼트들은 함께 확정된다."""
        decoder = Decoder([segment(0, .1, .4, '하나'), segment(0, .5, .8, '둘'),
                           segment(100, 1.1, 1.8, '셋')])
        result = self.run_case(decoder)
        self.assertEqual(texts(self.writes[0]['raw']), ['하나', '둘'])
        self.assertEqual(texts(result), ['하나', '둘', '셋'])

    def test_high_temperature_clears_prompt_and_adapter_is_used(self):
        """temperature 가 RESET_PROMPT_TEMPERATURE(.5)보다 높은 창 뒤에는 prompt 를 비우고, prompt_context 어댑터를 거친다."""
        decoder = Decoder([segment(0, .1, .8, '첫 창', temperature=.8), segment(100, 1.1, 1.8, '둘째 창')])
        decoder.prompt_context = MagicMock(side_effect=lambda tokens: tokens)
        self.run_case(decoder)
        decoder.prompt_context.assert_called_once_with([])
        self.assertEqual(self.writes[0]['prompt'], [])

    def test_resume_uses_cursor_offset_and_existing_prompt(self):
        """재개는 커서 뒤 음성(3초-1초=32000 표본)만 디코딩하고 저장된 prompt 를 쓰며, 시각에 커서 1초를 더한다."""
        self.payload.update(cursor=16000, raw=[dict(start=.1, end=.8, text='이전')], prompt=[7, 8])
        decoder = Decoder([segment(0, .1, .7, '재개')])
        result = self.run_case(decoder)
        self.assertEqual(decoder.calls[0][0], 32000)
        self.assertEqual(decoder.calls[0][1]['initial_prompt'], [7, 8])
        self.assertEqual([(row['start'], row['end'], row['text']) for row in result],
                         [(.1, .8, '이전'), (1.1, 1.7, '재개')])

    def test_resume_offsets_word_times_without_mutating_decoder_segment(self):
        """재개할 때 단어 시각에도 커서만큼 더하되 디코더가 준 객체는 바꾸지 않는다."""
        self.payload['cursor'] = 16000
        word = SimpleNamespace(start=.1, end=.4, word='단어')
        item = segment(0, .1, .7, '단어', words=[word])
        decoder = Decoder([item])
        result = self.run_case(decoder)
        self.assertEqual(result[0]['words'], [dict(start=1.1, end=1.4, word='단어')])
        self.assertEqual((word.start, word.end), (.1, .4))

    def test_chunk_mapping_restores_original_time(self):
        """음성 구간만 이어 붙인 압축 음성의 시각을 chunks 로 원래 영상 시각으로 되돌린다."""
        # 음성 구간만 이어 붙인 audio(2초)를 원래 영상의 1~2초, 3~4초로 되돌린다.
        self.audio = np.zeros(32000, dtype=np.float32)
        self.payload['chunks'] = [dict(start=16000, end=32000), dict(start=48000, end=64000)]
        decoder = Decoder([segment(0, .1, .8, '첫 구간'), segment(100, 1.1, 1.8, '다음 구간')])
        result = self.run_case(decoder)
        self.assertEqual([(row['start'], row['end']) for row in result], [(1.1, 1.8), (3.1, 3.8)])

    def test_chunk_mapping_restores_word_time_and_keeps_input_unchanged(self):
        """청크 시각 복원은 단어 시각에도 적용되고 디코더 입력 객체는 그대로다(압축 0~1초 → 원래 2~3초)."""
        self.audio = np.zeros(16000, dtype=np.float32)
        self.payload['chunks'] = [dict(start=32000, end=48000)]
        word = SimpleNamespace(start=.1, end=.4, word='단어')
        decoder = Decoder([segment(0, .1, .4, '단어', words=[word])])
        result = self.run_case(decoder)
        self.assertEqual((result[0]['start'], result[0]['end']), (2.1, 2.4))
        self.assertEqual(result[0]['words'], [dict(start=2.1, end=2.4, word='단어')])
        self.assertEqual((word.start, word.end), (.1, .4))

    def test_zero_duration_progress_is_not_divided(self):
        """영상 길이가 0 이면 진행률을 0 으로 둔다(0 으로 나누지 않는다)."""
        self.job['duration'] = 0
        self.run_case(Decoder([segment(0, .1, .8, '내용')]))
        self.assertEqual(self.store.update_job.call_args.kwargs['progress'], 0)

    def test_prompt_context_is_trimmed_before_checkpoint(self):
        """저장하는 prompt 는 마지막 max_length//2 - 1 개(10//2-1 = 4개)만 남긴다."""
        decoder = Decoder([segment(0, .1, .8, '첫 창', tokens=range(20)), segment(100, 1.1, 1.8, '다음')])
        decoder.max_length = 10
        decoder.prompt_context = MagicMock(side_effect=lambda tokens: tokens)
        self.run_case(decoder)
        self.assertEqual(self.writes[0]['prompt'], [16, 17, 18, 19])
        decoder.prompt_context.assert_called_once()

    def test_backwards_or_overlapping_window_never_confirms_prefix(self):
        """창 seek 가 뒤로 가거나 앞 창 단어가 다음 창 시작을 넘으면 확정하지 않고 '디코딩 창 경계' 오류다."""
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
        # 다음 창 seek 80 = 0.8초 = 12800 표본(16kHz)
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
        """첫 창을 확정한 뒤 중지되면 그 앞부분만 저장하고 generator 를 닫는다."""
        decoder = Decoder([segment(0, .1, .8, '첫 창'), segment(100, 1.1, 1.8, '둘째 창')])
        with self.assertRaises(JobStopped):
            self.run_case(decoder, stop_on_call(3))
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.writes[0]['cursor'], 16000)
        self.assertEqual(texts(self.writes[0]['raw']), ['첫 창'])
        self.assertTrue(decoder.generator.closed)

    def test_stop_after_eof_keeps_finished_checkpoint_for_resume(self):
        """eof 저장 뒤 중지돼도 체크포인트는 eof 로 남아, 재개 때 모델 없이 결과를 돌려준다."""
        decoder = Decoder([segment(0, .1, .8, '완료')])
        with self.assertRaises(JobStopped):
            self.run_case(decoder, stop_on_call(3))
        self.assertEqual(self.writes[-1]['status'], 'eof')
        self.assertTrue(decoder.generator.closed)
        resumed = Decoder([])
        self.assertEqual(texts(self.run_case(resumed)), ['완료'])
        self.assertEqual(resumed.calls, [])

    def test_decoder_exception_closes_generator_without_checkpoint(self):
        """디코더 예외는 그대로 올라가고, generator 를 닫으며 아무것도 저장하지 않는다."""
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
        """체크포인트 쓰기가 실패해도 generator 를 닫는다."""
        decoder = Decoder([segment(0, .1, .8, '첫 창'), segment(100, 1.1, 1.8, '둘째 창')])
        with patch.object(self.manager, 'open', return_value=self.payload), \
             patch.object(self.manager, 'prepare', return_value=self.audio), \
             patch.object(self.manager, 'write', side_effect=OSError('synthetic write error')):
            with self.assertRaisesRegex(OSError, 'synthetic write error'):
                self.manager.transcribe(decoder, self.job, {}, lambda: None, lambda *args, **kwargs: None)
        self.assertTrue(decoder.generator.closed)

    def test_stop_before_decoding_makes_no_model_call(self):
        """디코딩 전 첫 중지 확인에서 멈추면 모델을 부르지 않는다."""
        decoder = Decoder([])
        with self.assertRaises(JobStopped):
            self.run_case(decoder, stop_on_call(1))
        self.assertEqual((decoder.calls, self.writes), ([], []))

    def test_empty_text_is_not_persisted_as_completed(self):
        """공백뿐인 결과는 '내용 검증' 오류로 거부하고 저장하지 않는다."""
        decoder = Decoder([segment(0, .1, .8, '   ')])
        with self.assertRaisesRegex(DomainError, '내용 검증'):
            self.run_case(decoder)
        self.assertEqual(self.writes, [])
        self.assertTrue(decoder.generator.closed)

    def test_invalid_raw_is_rejected(self):
        """validate_raw 는 빈 텍스트·NaN·길이 0·겹치는 행을 거부한다."""
        # 빈 텍스트, NaN 끝 시각, 시작=끝, 서로 겹치는 두 행
        cases = [[dict(start=0, end=1, text=' ')], [dict(start=0, end=float('nan'), text='x')],
                 [dict(start=1, end=1, text='x')],
                 [dict(start=0, end=2, text='x'), dict(start=1, end=3, text='y')]]
        for raw in cases:
            with self.subTest(raw=raw), self.assertRaises(DomainError):
                self.manager.validate_raw(raw)


if __name__ == '__main__':
    unittest.main()
