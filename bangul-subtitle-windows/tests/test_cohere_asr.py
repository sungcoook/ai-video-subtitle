"""test_cohere_asr.py - Cohere Transcribe 엔진(cohere_asr.py)의 원문 보존·창 나누기·체크포인트·연결을 고정한다.

대상: word_cues(정렬 결과 → 원본 자막 줄), plan_windows(30초 이하 창), CohereCheckpoints(창 단위 저장·재개),
      checkpoint_manager·Worker.inference_options 의 모델 id 분기, 매니페스트·config 의 cohere 파일 목록,
      CohereASR 대리자와 자식 프로세스(_serve)가 주고받는 규칙(스레드로 대신 돌림)과 실제 spawn 한 번.
가짜 객체: 실제 가중치를 읽지 않는다. 인식은 recognize 만 가진 가짜 모델, 디코딩·VAD 는 patch 한 대역이다.
실행(bangul-subtitle-windows 에서): .venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_cohere_asr.py"
"""
import json
import multiprocessing
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from backend.app import cohere_asr
from backend.app.checkpoints import SAMPLE_RATE, Checkpoints, checkpoint_manager
from backend.app.cohere_asr import CohereCheckpoints, plan_windows, word_cues
from backend.app.config import COHERE_MODEL_FILES, ROOT, Settings, model_folder_complete
from backend.app.errors import DomainError, JobStopped
from backend.app.store import Store
from backend.app.subtitle_reflow import _atoms
from backend.app.worker import Worker
from support.store_fixtures import register_videos


def chunk(text, start, end):
    """align_word_timestamps 의 정렬 낱말 하나."""
    return {'text': text, 'timestamp': (start, end)}


class WordCueTests(unittest.TestCase):
    """word_cues 는 원문을 한 글자도 바꾸지 않고, 자막 분할기가 받아들이는 단어 시각을 만든다."""

    def assert_lossless(self, text, cues):
        """줄 글 = 단어를 이은 것의 앞뒤 공백 뺀 것, 줄들을 공백으로 이으면 원문, 시각은 줄 안에서 증가한다."""
        self.assertEqual(' '.join(cue['text'] for cue in cues), text)
        for cue in cues:
            words = cue.get('words', [])
            if words:
                self.assertEqual(''.join(word['word'] for word in words).strip(), cue['text'])
                self.assertEqual((cue['start'], cue['end']), (words[0]['start'], words[-1]['end']))
            for word in words:
                self.assertLess(word['start'], word['end'])
            for before, after in zip(words, words[1:]):
                self.assertLessEqual(before['end'], after['start'])
            self.assertLess(cue['start'], cue['end'])

    def test_words_keep_text_and_absolute_times(self):
        text = '안녕하세요, 오늘은 회귀 분석을 배웁니다.'
        chunks = [chunk('안녕하세요,', .1, .8), chunk('오늘은', .9, 1.3), chunk('회귀', 1.4, 1.7),
                  chunk('분석을', 1.7, 2.1), chunk('배웁니다.', 2.2, 2.9)]
        cues = word_cues(text, chunks, [], 100., 30.)
        self.assert_lossless(text, cues)
        self.assertEqual(cues[0]['start'], 100.1)
        self.assertEqual(cues[0]['words'][1]['word'], ' 오늘은')   # faster-whisper 처럼 앞 공백을 단어에 붙인다
        # 자막 분할기(_atoms)가 단어 단위로 받아들인다(통째 한 원자로 떨어지지 않는다).
        self.assertGreater(len(_atoms(cues[0], 0)), 1)

    def test_unaligned_and_zero_length_words_attach_to_neighbours(self):
        """정렬 못 한 낱말·길이 0 낱말의 글자는 앞 단어에 붙고(맨 앞이면 다음 단어 앞), 글자는 하나도 빠지지 않는다."""
        text = '음 그러니까 이것이 핵심입니다'
        chunks = [chunk('그러니까', .5, 1.), chunk('이것이', 1.2, 1.2), chunk('핵심입니다', 1.3, 2.)]
        cues = word_cues(text, chunks, [{'text': '음', 'index': 0}], 0., 10.)
        self.assert_lossless(text, cues)
        words = cues[0]['words']
        self.assertEqual([word['word'] for word in words], ['음 그러니까', ' 이것이 핵심입니다'])

    def test_mismatch_keeps_whole_text_without_word_times(self):
        """정렬 낱말을 원문에서 찾지 못하면 창 전체를 단어 없이 한 줄로 낸다(글을 버리지 않는다)."""
        text = '원문과 다른 정렬'
        cues = word_cues(text, [chunk('전혀', 0., .5)], [], 5., 8.)
        self.assertEqual(cues, [dict(start=5., end=13., text=text)])
        self.assertEqual(word_cues('  ', [], [], 0., 1.), [])

    def test_times_are_clamped_into_the_window_and_increasing(self):
        text = '하나 둘 셋'
        chunks = [chunk('하나', -.2, .4), chunk('둘', .3, .6), chunk('셋', .9, 12.)]
        cues = word_cues(text, chunks, [], 0., 10.)
        self.assert_lossless(text, cues)
        words = [word for cue in cues for word in cue['words']]
        self.assertEqual((words[0]['start'], words[1]['start'], words[-1]['end']), (0., .4, 10.))

    def test_lines_split_on_pause_and_sentence_end(self):
        text = '첫 문장입니다. 다음 말 쉼 뒤'
        chunks = [chunk('첫', 0., .3), chunk('문장입니다.', .3, 1.), chunk('다음', 1.1, 1.4),
                  chunk('말', 1.4, 1.6), chunk('쉼', 2.5, 2.8), chunk('뒤', 2.8, 3.)]
        cues = word_cues(text, chunks, [], 0., 5.)
        self.assert_lossless(text, cues)
        self.assertEqual([cue['text'] for cue in cues], ['첫 문장입니다.', '다음 말', '쉼 뒤'])


class PlanWindowTests(unittest.TestCase):
    """plan_windows 는 30초 이하 창을 겹치지 않게 만들고, 긴 발화는 조용한 지점에서 자른다."""

    def test_short_spans_merge_and_long_span_is_cut_quietly(self):
        audio = np.full(100 * SAMPLE_RATE, .5, dtype=np.float32)
        audio[52 * SAMPLE_RATE:52 * SAMPLE_RATE + 8000] = 0   # 52초 근처의 쉼
        spans = [(0, 5 * SAMPLE_RATE), (8 * SAMPLE_RATE, 20 * SAMPLE_RATE), (40 * SAMPLE_RATE, 95 * SAMPLE_RATE)]
        windows = plan_windows(audio, spans)
        self.assertEqual(windows[0], (0, 20 * SAMPLE_RATE))
        self.assertTrue(all(end - start <= 30 * SAMPLE_RATE for start, end in windows))
        self.assertTrue(all(a[1] <= b[0] for a, b in zip(windows, windows[1:])))
        self.assertEqual(windows[-1][1], 95 * SAMPLE_RATE)
        cut = windows[1][1]
        self.assertTrue(52 * SAMPLE_RATE <= cut < 52 * SAMPLE_RATE + 8000, cut / SAMPLE_RATE)


class TranscribeShapeTests(unittest.TestCase):
    """구간 다시 인식(clip_retry)이 부르는 transcribe 는 faster-whisper 와 같은 (segment 반복자, None) 을 돌려준다."""

    def test_clip_is_split_into_windows_and_returned_as_segments(self):
        model = cohere_asr.CohereASR.__new__(cohere_asr.CohereASR)   # 가중치를 읽지 않는다
        calls = []

        def recognize(audio, offset):
            calls.append((offset, len(audio)))
            return [dict(start=offset + .1, end=offset + 1., text='말', words=[dict(start=offset + .1, end=offset + 1., word='말')])]

        model.recognize = recognize
        segments, info = model.transcribe(np.full(45 * SAMPLE_RATE, .5, dtype=np.float32), language='ko', beam_size=5)
        segments = list(segments)
        self.assertIsNone(info)
        self.assertEqual(len(calls), 2)
        self.assertTrue(all(length <= 30 * SAMPLE_RATE for _, length in calls))
        self.assertEqual(sum(length for _, length in calls), 45 * SAMPLE_RATE)   # 빈틈 없이 나눈다
        self.assertEqual((segments[0].text, segments[0].words[0].word, segments[0].words[0].start), ('말', '말', .1))
        self.assertEqual(segments[1].start, calls[1][0] + .1)


class FakeCohere:
    """recognize 만 가진 가짜 모델. 창마다 '창N' 한 줄을 돌려주고, stop_after 번째 뒤 호출에서 정지한다."""

    def __init__(self, stop_after=None):
        self.calls, self.stop_after = [], stop_after

    def recognize(self, audio, offset):
        if self.stop_after is not None and len(self.calls) == self.stop_after:
            raise JobStopped()
        self.calls.append((offset, len(audio)))
        return [dict(start=offset + .1, end=offset + 1., text=f'창{len(self.calls)}',
                     words=[dict(start=offset + .1, end=offset + 1., word=f'창{len(self.calls)}')])]


class CohereCheckpointTests(unittest.TestCase):
    """창 목록을 prepare 때 저장하고, 창마다 저장한 뒤 정지해도 다음 창부터 이어 한다."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.settings = Settings(root=self.root)
        self.store = Store(self.settings.data / 'workspace.sqlite3')
        (self.root / 'source.mp4').write_bytes(b'synthetic source')
        register_videos(self.store, self.root / 'source.mp4', {'job': 'source.mp4'}, model='cohere', duration=70)
        self.assertTrue(self.store.claim_job('job'))
        self.job = self.store.job('job')
        self.options = Worker.inference_options(self.job)
        self.audio = np.zeros(70 * SAMPLE_RATE, dtype=np.float32)
        self.spans = [{'start': 0, 'end': 25 * SAMPLE_RATE}, {'start': 30 * SAMPLE_RATE, 'end': 50 * SAMPLE_RATE},
                      {'start': 55 * SAMPLE_RATE, 'end': 65 * SAMPLE_RATE}]

    def run_transcribe(self, model, payload=None):
        manager = checkpoint_manager(self.store, self.settings, self.job)
        with patch('faster_whisper.audio.decode_audio', return_value=self.audio), \
                patch('faster_whisper.vad.get_speech_timestamps', return_value=self.spans):
            return manager.transcribe(model, self.job, self.options, lambda: None, lambda *a, **k: None, payload)

    def test_manager_options_and_identity_follow_the_model_id(self):
        self.assertIs(type(checkpoint_manager(None, self.settings, self.job)), CohereCheckpoints)
        self.assertIs(type(checkpoint_manager(None, self.settings, {'model': 'turbo'})), Checkpoints)
        self.assertEqual(self.options, {'language': 'ko', 'engine': cohere_asr.ENGINE,
                                        'transcript_mode': 'verbatim', 'window_seconds': 30})
        identity = CohereCheckpoints(self.store, self.settings).identity(self.job, self.options)
        self.assertEqual(identity['window_policy'], cohere_asr.WINDOW_POLICY)
        self.assertNotIn('+', identity['torch'])   # GPU 빌드로 바뀌어도(2.8.0+cu128) 이어 한다
        self.assertNotIn('device', identity)

    def test_windows_are_saved_and_resumed_after_stop(self):
        with self.assertRaises(JobStopped):
            self.run_transcribe(FakeCohere(stop_after=1))
        saved = CohereCheckpoints(self.store, self.settings).read('job')
        self.assertEqual(saved['chunks'], [dict(start=0, end=25 * SAMPLE_RATE), dict(start=30 * SAMPLE_RATE, end=50 * SAMPLE_RATE),
                                           dict(start=55 * SAMPLE_RATE, end=65 * SAMPLE_RATE)])
        self.assertEqual(saved['cursor'], 25 * SAMPLE_RATE)
        model = FakeCohere()
        raw = self.run_transcribe(model, CohereCheckpoints(self.store, self.settings).read('job'))
        self.assertEqual(model.calls, [(30., 20 * SAMPLE_RATE), (55., 10 * SAMPLE_RATE)])   # 첫 창은 다시 하지 않는다
        self.assertEqual([item['start'] for item in raw], [.1, 30.1, 55.1])
        self.assertEqual(CohereCheckpoints(self.store, self.settings).read('job')['status'], 'eof')

    def test_cursor_off_a_window_boundary_is_rejected(self):
        with self.assertRaises(JobStopped):
            self.run_transcribe(FakeCohere(stop_after=1))
        manager = CohereCheckpoints(self.store, self.settings)
        payload = manager.read('job')
        payload['cursor'] = 26 * SAMPLE_RATE
        manager.write('job', payload)
        with self.assertRaises(DomainError) as caught:
            self.run_transcribe(FakeCohere(), manager.read('job'))
        self.assertEqual(caught.exception.status, 409)


class ModelFileTests(unittest.TestCase):
    """config 의 cohere 필수 파일 목록이 매니페스트와 같고, 빈 파일이 있으면 준비되지 않은 것으로 본다."""

    def test_manifest_matches_required_files(self):
        manifest = json.loads((ROOT / 'models/MODEL_MANIFEST.json').read_text(encoding='utf-8'))['models']
        self.assertEqual(list(manifest), ['cohere', 'turbo'])
        self.assertEqual(sorted(manifest['cohere']['files']), sorted(COHERE_MODEL_FILES))

    def test_folder_completeness(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            for name in COHERE_MODEL_FILES:
                (folder / name).parent.mkdir(parents=True, exist_ok=True)
                (folder / name).write_bytes(b'x')
            self.assertTrue(model_folder_complete('cohere', folder))
            (folder / 'alignment_tokenizer/tokenizer.json').write_bytes(b'')   # 받다가 끊긴 빈 파일
            self.assertFalse(model_folder_complete('cohere', folder))
            self.assertFalse(model_folder_complete('turbo', folder))


class FakeEngine:
    """자식 프로세스의 CohereEngine 대역. offset 99 는 DomainError, 98 은 일반 오류를 낸다."""

    def __init__(self, path, device, threads):
        if path == 'broken':
            raise MemoryError('not enough memory')

    def recognize(self, audio, offset):
        if offset == 99:
            raise DomainError('Cohere 출력 길이 제한에 도달했습니다.', 409)
        if offset == 98:
            raise ValueError('bad window')
        return [dict(start=offset, end=offset + len(audio) / SAMPLE_RATE, text='말')]


class ThreadProcess:
    """multiprocessing.Process 대신 같은 프로세스의 스레드로 target 을 돌린다(patch 한 FakeEngine 이 보이게)."""

    def __init__(self, target, args, name, daemon):
        self.thread = threading.Thread(target=target, args=args, name=name, daemon=daemon)

    def start(self):
        self.thread.start()

    def is_alive(self):
        return self.thread.is_alive()

    def join(self, timeout=None):
        self.thread.join(timeout)

    def terminate(self):
        raise AssertionError('close 요청으로 끝나야 한다')


class ChildEnd:
    """자식 쪽 연결 끝. 진짜 spawn 은 자식이 핸들 사본을 받아 부모가 자기 사본을 닫아도 되므로, close 를 무시해 흉내 낸다."""

    def __init__(self, conn):
        self.conn = conn

    def __getattr__(self, name):
        return getattr(self.conn, name)

    def close(self):
        pass


class ThreadContext:
    """get_context('spawn') 대역: 진짜 Pipe(자식 끝은 ChildEnd)와 ThreadProcess."""
    Process = ThreadProcess

    @staticmethod
    def Pipe():
        parent, child = multiprocessing.Pipe()
        return parent, ChildEnd(child)


class ChildProcessTests(unittest.TestCase):
    """CohereASR 는 자식의 답을 그대로 돌려주고, 오류는 종류·상태를 살려 다시 내며, unload 로 자식을 끝낸다."""

    def make(self, path='model'):
        with patch('backend.app.cohere_asr.CohereEngine', FakeEngine),                 patch('multiprocessing.get_context', return_value=ThreadContext()):
            return cohere_asr.CohereASR(path, 'cpu', 2)

    def test_round_trip_errors_and_close(self):
        with patch('backend.app.cohere_asr.CohereEngine', FakeEngine):
            model = self.make()
            self.assertTrue(model.alive)
            self.assertEqual(model.recognize(np.zeros(SAMPLE_RATE), 5.), [dict(start=5., end=6., text='말')])
            with self.assertRaises(DomainError) as caught:
                model.recognize(np.zeros(10), 99)
            self.assertEqual(caught.exception.status, 409)   # 상태 코드가 자식 경계를 넘어도 그대로
            with self.assertRaisesRegex(RuntimeError, 'ValueError'):
                model.recognize(np.zeros(10), 98)
            self.assertEqual(model.recognize(np.zeros(10), 1.)[0]['text'], '말')   # 오류 뒤에도 계속 쓴다
            model.unload()
            model.unload()   # 두 번 불러도 안전
            self.assertFalse(model.alive)
            with self.assertRaisesRegex(RuntimeError, '실행 중이 아닙니다'):
                model.recognize(np.zeros(10), 0.)

    def test_load_failure_is_raised_and_child_ends(self):
        with patch('backend.app.cohere_asr.CohereEngine', FakeEngine),                 patch('multiprocessing.get_context', return_value=ThreadContext()):
            with self.assertRaises(MemoryError):
                cohere_asr.CohereASR('broken', 'cpu', 1)

    def test_dead_child_raises(self):
        model = self.make()
        model._conn.close()   # 자식이 갑자기 끝난 것과 같이 연결이 끊긴다
        model._process.is_alive = lambda: True
        with self.assertRaises((RuntimeError, OSError)):
            model.recognize(np.zeros(10), 0.)

    def test_real_spawn_reports_missing_model_folder(self):
        """진짜 spawn 자식: 없는 모델 폴더면 자식의 로드 오류가 부모 예외로 오고 자식은 끝나 있다."""
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(RuntimeError):
                cohere_asr.CohereASR(Path(temp) / 'missing', 'cpu', 1)


if __name__ == '__main__':
    unittest.main()
