"""checkpoints·clip_retry 의 화이트박스 경로 검사.

- 작업 폴더 이름·링크 검사, 체크포인트 읽기의 모든 손상 조건(체크섬·버전·모양·구간·cursor·raw), 쓰기 상태 조건.
- 창 단위 인식 저장·이어하기·안전하지 않은 창 경계, 완료 뒤 정리.
- 구간 다시 인식(clip_retry)의 오디오 자르기·기록 상한·취소·실패 경로.
실제 SQLite 를 임시 폴더에 쓰고, 모델·디코더·컨테이너는 모두 가짜다.

대상 함수:
  checkpoints - safe_directory(file_safety 에서 다시 내보낸 것), checkpoint_manager, Checkpoints.read·write·identity·
                cleanup_completed·transcribe(_save_window·absolute 포함)·validate_raw
  clip_retry  - decode_clip, ClipRetries.request·status·cancel·failed·execute·log_failure
왜: STT 를 멈췄다 이어 하는 체크포인트가 손상됐을 때 500 이 아니라 409(처음부터 확인)로 끝나야 하고,
    안전하지 않은 창 경계에서 재개 위치를 저장하면 자막이 빠지거나 겹친다. 실제 Whisper 로는 이런 경계를
    골라 만들 수 없어 segment·seek 를 직접 꾸민 대역으로 검사한다. 결함 회귀: W19(문자열이 아닌 raw text).
가짜 객체·fixture:
  - StoreFixture: 임시 폴더의 Settings·Store 와 합성 원본 파일. claimed() 로 처리 중인 영상 'job' 을 만든다.
  - valid_payload(): read 검사를 통과하는 최소 체크포인트 payload(아래 정의).
  - FakeWhisper·segment(): faster-whisper 모델과 segment 대역(seek 100 프레임 = 1초).
  - FakeFrame·FakeContainer: PyAV 프레임·컨테이너 대역(decode_clip 용).
  - ClipStore·ClipWorker: ClipRetries 가 쓰는 Store·Worker 메서드만 가진 대역.
  - support.store_fixtures.register_videos: 영상 등록과 묶음 시작을 한 번에 하는 공용 준비 함수.
실행: bangul-subtitle-windows 에서 `.venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_whitebox_core_checkpoints.py"`
"""
# 표준 라이브러리: digest 계산, JSON, 하드 링크(os.link), 경로, 임시 폴더, Worker 대역의 Event, 생성 시각, 가짜 객체,
# 테스트 틀, 대역 교체
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

# numpy: 합성 음성 배열(float32 0 으로 채운 16kHz 샘플)과 디코딩 결과 비교
import numpy as np

# 체크포인트 관리자·생성 함수, 작업 폴더 이름 검사, 파일 SHA-256
from backend.app.checkpoints import Checkpoints, checkpoint_manager, safe_directory, sha256_file
from backend.app.clip_retry import ClipRetries, decode_clip   # 구간 다시 인식 서비스·구간 디코딩
from backend.app.config import Settings                       # 작업 폴더(data)·모델 경로
from backend.app.errors import DomainError, JobStopped        # 화면용 오류, 사용자 정지 신호
from backend.app.store import Store                           # SQLite 작업 저장소
from backend.app.worker import Worker                         # inference_options(job) 만 쓴다
from support.store_fixtures import register_videos            # 영상 등록 + 묶음 시작 준비


class StoreFixture(unittest.TestCase):
    """임시 작업 폴더·Store·합성 원본 파일을 준비하는 공통 바탕 클래스(자체 테스트는 없다)."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.settings = Settings(root=self.root)
        self.store = Store(self.settings.data / 'workspace.sqlite3')
        self.source = self.root / 'source.mp4'
        self.source.write_bytes(b'synthetic source')

    def claimed(self, model='turbo', duration=10):
        """영상 'job' 을 등록·시작하고 processing 으로 claim 한 뒤 Store.job 사전을 돌려준다(체크포인트 쓰기 조건)."""
        register_videos(self.store, self.source, {'job': 'source.mp4'}, model=model, duration=duration)
        self.assertTrue(self.store.claim_job('job'))
        return self.store.job('job')

    def put(self, content):
        """content(문자열이면 그대로, 아니면 JSON)를 올바른 digest 와 함께 inference_checkpoints 에 직접 넣는다.

        write 의 상태 검사를 거치지 않으므로 손상된 payload 를 그대로 심어 read 의 검증만 시험할 수 있다.
        """
        raw = content if isinstance(content, str) else json.dumps(content)
        with self.store.connection() as db:
            db.execute('INSERT OR REPLACE INTO inference_checkpoints VALUES (?,?,?)',
                       ('job', raw, hashlib.sha256(raw.encode('utf-8')).hexdigest()))


def valid_payload(**changes):
    """read 를 통과하는 최소 payload(prepared, cursor 0, 압축 음성 10샘플). changes 로 필드 하나씩 어긋나게 만든다."""
    payload = dict(version=1, identity={'job_id': 'job'}, status='prepared', cursor=0, raw=[], prompt=[],
                   original_boundary=0, chunks=[], samples=10, audio_sha256=None)
    payload.update(changes)
    return payload


class SafeDirectoryTests(unittest.TestCase):
    """safe_directory(작업 폴더 이름·링크 검사)와 checkpoint_manager 선택."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_identifier_and_link_guards(self):
        """영숫자·_·- 이름만 허용(빈 값·경로 구분자·'..'·129자·공백은 409), 정규화되지 않은 루트·링크 경로도 거부한다."""
        self.assertEqual(safe_directory(self.root, 'job_1-a'), self.root / 'job_1-a')
        for bad in ('', 'a/b', '..', 'x' * 129, 'a b'):
            with self.assertRaises(DomainError) as caught:
                safe_directory(self.root, bad)
            self.assertEqual(caught.exception.status, 409)
        (self.root / 'x').mkdir()
        with self.assertRaisesRegex(DomainError, '링크 경로'):
            safe_directory(self.root / 'x' / '..', 'job')  # non-canonical root
        # 링크를 실제로 만들지 않고(Windows 는 권한이 필요하다) is_symlink 를 참으로 바꿔 링크 분기를 탄다.
        with patch.object(Path, 'is_symlink', return_value=True):
            with self.assertRaisesRegex(DomainError, '링크 경로'):
                safe_directory(self.root, 'job')

    def test_manager_selection(self):
        """checkpoint_manager 는 모델과 무관하게 Checkpoints 를 만든다(store 없이 만들어도 DB 를 건드리지 않는다)."""
        settings = SimpleNamespace(data=self.root)
        self.assertIs(type(checkpoint_manager(None, settings, {'model': 'turbo'})), Checkpoints)


class CheckpointReadWriteTests(StoreFixture):
    """Checkpoints.read 의 손상 판정 조건 하나하나, write 의 작업 상태 조건, identity 의 원본·모델 파일 기록."""

    def setUp(self):
        super().setUp()
        self.claimed()
        self.manager = Checkpoints(self.store, self.settings)

    def assertCorrupt(self, content):
        """content 를 심고 read 하면 손상(DomainError 409)인지 확인한다. 실패 메시지에 content 를 싣는다."""
        self.put(content)
        with self.assertRaises(DomainError) as caught:
            self.manager.read('job')
        self.assertEqual(caught.exception.status, 409, content)

    def test_absent_and_valid(self):
        """행이 없으면 None, initialized·eof(구간·raw 포함) payload 는 그대로 돌려준다."""
        self.assertIsNone(self.manager.read('job'))
        self.put(valid_payload(status='initialized', cursor=0))
        self.assertEqual(self.manager.read('job')['status'], 'initialized')
        payload = valid_payload(status='eof', cursor=10, chunks=[dict(start=0, end=4), dict(start=4, end=9)],
                                raw=[dict(start=0, end=1, text='a'), dict(start=1, end=2, text='b')])
        self.put(payload)
        self.assertEqual(self.manager.read('job'), payload)

    def test_checksum_and_version(self):
        """digest 불일치, version 2, JSON 아님, dict 아님(목록)은 모두 손상이다."""
        raw = json.dumps(valid_payload())
        with self.store.connection() as db:
            db.execute('INSERT INTO inference_checkpoints VALUES (?,?,?)', ('job', raw, 'bad'))
        with self.assertRaises(DomainError):
            self.manager.read('job')
        self.assertCorrupt(valid_payload(version=2))
        self.assertCorrupt('not json')
        self.assertCorrupt('[1, 2]')

    def test_every_shape_condition(self):
        """status 값, cursor(bool·float·음수), 다른 영상 identity, raw·prompt 형식, prompt 원소(문자열·bool),
        original_boundary(무한대·음수·문자열) 조건을 하나씩 어긴다."""
        for changes in (dict(status='running'), dict(cursor=True), dict(cursor=1.0), dict(cursor=-1),
                        dict(identity={'job_id': 'other'}), dict(raw={}), dict(prompt={}), dict(prompt=[1, 'x']),
                        dict(prompt=[True]), dict(original_boundary=float('inf')), dict(original_boundary=-1),
                        dict(original_boundary='x')):
            self.assertCorrupt(valid_payload(**changes))

    def test_chunk_conditions(self):
        """VAD 구간: start·end 가 float, 길이 0, 앞 구간과 겹침, 음수, 키 없음, dict 아님은 손상이다."""
        for chunks in ([dict(start=0.0, end=1)], [dict(start=0, end=1.0)], [dict(start=2, end=2)],
                       [dict(start=0, end=4), dict(start=3, end=5)], [dict(start=-1, end=1)], [dict(end=1)], [1]):
            self.assertCorrupt(valid_payload(chunks=chunks))

    def test_cursor_beyond_samples_only_after_initialization(self):
        """prepared 에서는 cursor > samples·samples 없음이 손상이고, initialized 에서는 samples 검사를 건너뛴다."""
        self.assertCorrupt(valid_payload(cursor=11))
        self.assertCorrupt(valid_payload(samples=None))
        self.put(valid_payload(status='initialized', cursor=11, samples=None))
        self.assertEqual(self.manager.read('job')['cursor'], 11)

    def test_raw_validation(self):
        """raw: 공백 문구, text 없음, 앞 구간과 겹침, 길이 0, 문자열 시각, dict 아님, NaN 시각은 손상이다."""
        for raw in ([dict(start=0, end=1, text=' ')], [dict(start=0, end=1)],
                    [dict(start=0, end=2, text='a'), dict(start=1, end=3, text='b')],
                    [dict(start=1, end=1, text='a')], [dict(start='0', end=1, text='a')], ['x']):
            self.assertCorrupt(valid_payload(raw=raw))
        self.assertCorrupt(valid_payload(raw=[dict(start=float('nan'), end=1, text='a')]))

    def test_non_string_raw_text_is_corruption_not_server_error(self):
        """raw 의 text 가 숫자·None·목록이면 .strip() 의 AttributeError 대신 손상(409)이다."""
        # Regression D-CK1: AttributeError from .strip() escaped as a 500.
        # (docs/WHITE_BOX_TEST_PLAN.md 의 결함 번호로는 W19 다. checkpoints.read 가 AttributeError 도 손상으로 바꾼다.)
        for text in (1, None, ['a']):
            self.assertCorrupt(valid_payload(raw=[dict(start=0, end=1, text=text)]))

    def test_write_requires_active_job(self):
        """write 는 processing·stop_requested 에서만 쓰고, 끝난·대기 중인 작업이나 없는 영상이면 409 다."""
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
        """regular_media_file 검사를 통과한 뒤 파일이 사라진 경우(없는 경로를 돌려주게 patch)는 '원본 입력 영상이 없습니다' 409."""
        # identity 는 regular_media_file 을 호출 시점에 file_safety 에서 찾으므로 그 모듈의 이름을 patch 한다.
        job = self.store.job('job')
        with patch('backend.app.file_safety.regular_media_file', return_value=self.root / 'gone.mp4'):
            with self.assertRaisesRegex(DomainError, '원본 입력 영상이 없습니다'):
                self.manager.identity(job, {})

    def test_identity_records_model_file_signatures(self):
        """모델 폴더에 실제로 있는 MODEL_FILES 만 model_files 에 [크기, 수정 시각] 으로 남고, 원본 SHA-256 이 기록된다."""
        model = self.root / 'model'
        model.mkdir()
        for name in ('model.bin', 'config.json', 'vocabulary.txt'):
            (model / name).write_bytes(b'xx')
        with patch.object(self.settings, 'model_path', return_value=model):
            identity = self.manager.identity(self.store.job('job'), {'beam_size': 5})
        self.assertEqual(sorted(identity['model_files']), ['config.json', 'model.bin', 'vocabulary.txt'])
        self.assertEqual(identity['source_sha256'], sha256_file(self.source))


class CheckpointCleanupTests(StoreFixture):
    """Checkpoints.cleanup_completed 가 지우는 파일과 남기는 파일."""

    def test_cleanup_paths(self):
        """폴더가 없으면 그냥 끝, audio.npy·임시 파일만 있으면 폴더째 지운다.
        다른 이름의 파일, 폴더인 audio.npy, 하드 링크된 임시 파일(st_nlink≠1)은 남기고 링크 원본도 그대로다."""
        manager = Checkpoints(self.store, self.settings)
        manager.cleanup_completed('job')  # no folder: nothing to do
        folder = manager.root / 'job'
        folder.mkdir(parents=True)
        (folder / 'audio.npy').write_bytes(b'a')
        # 'hex 32자 + .tmp' 는 atomic_write_bytes 가 남기는 임시 파일 이름 형식(ATOMIC_TEMP_NAME)이다.
        (folder / ('a' * 32 + '.tmp')).write_bytes(b't')
        manager.cleanup_completed('job')
        self.assertFalse(folder.exists())
        folder.mkdir()
        (folder / 'keep.txt').write_bytes(b'k')                 # unrelated name kept
        (folder / 'audio.npy').mkdir()                          # not a regular file
        shared = self.root / 'shared.bin'
        shared.write_bytes(b's')
        os.link(shared, folder / ('b' * 32 + '.tmp'))          # hard link kept
        manager.cleanup_completed('job')
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ['audio.npy', 'b' * 32 + '.tmp', 'keep.txt'])
        self.assertTrue(shared.is_file())


class Segment(SimpleNamespace):
    """faster-whisper Segment 대역(속성만 가진 객체). copy.deepcopy 가 되도록 SimpleNamespace 를 쓴다."""
    pass


def segment(seek, start, end, text='말', temperature=0, words=None):
    """seek(특징 프레임)·시각(초)을 가진 segment. 토큰은 [seek + 1] 이라 저장된 prompt 로 어느 창 것인지 알 수 있다."""
    return Segment(seek=seek, start=start, end=end, text=text, tokens=[seek + 1], temperature=temperature,
                   words=words)


class FakeWhisper:
    """faster-whisper WhisperModel 대역. transcribe 는 준비된 segment 를 차례로 내는 generator 를 돌려준다.

    calls 에 (입력 음성 길이, 옵션)을 남기고, generator 가 닫히면 closed 를 센다(transcribe 의 finally 확인용).
    max_length=8 이면 _save_window 가 prompt 를 마지막 3개(8 // 2 - 1)만 남긴다.
    """
    feature_extractor = SimpleNamespace(time_per_frame=.01)  # seek 100 frames == 1 s
    max_length = 8

    def __init__(self, segments, prompt_context=None):
        self.segments, self.calls, self.closed = segments, [], 0
        # prompt_context 는 있는 모델에서만 쓰는 선택 메서드라 주어졌을 때만 붙인다(hasattr 분기 시험).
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
    """Checkpoints.transcribe 의 창 단위 저장·이어 하기·창 경계 거부·음성 범위 검사."""

    def setUp(self):
        super().setUp()
        self.job = self.claimed(duration=4)
        self.manager = Checkpoints(self.store, self.settings)
        self.options = Worker.inference_options(self.job)
        # 4초 영상 = 16kHz × 4 = 64000 샘플의 무음
        self.audio = np.zeros(64000, dtype=np.float32)

    def run_transcribe(self, model, chunks=None, check=lambda: None):
        """prepare 의 음성 디코딩·VAD 를 대역으로 바꿔 transcribe 를 부른다.

        decode_audio 는 self.audio, get_speech_timestamps 는 chunks(없으면 빈 목록 → 구간 표 없음),
        collect_chunks 는 self.audio 한 덩어리를 돌려준다. phase 콜백은 아무것도 하지 않는다.
        """
        with patch('faster_whisper.audio.decode_audio', return_value=self.audio), \
             patch('faster_whisper.vad.get_speech_timestamps', return_value=chunks or []), \
             patch('faster_whisper.vad.collect_chunks', return_value=([self.audio], None)):
            return self.manager.transcribe(model, self.job, self.options, check, lambda *a, **k: None)

    def test_windows_persist_prompt_and_boundaries(self):
        """seek 0·0·100·200 의 네 segment 가 창 셋으로 확정되고 eof 체크포인트(cursor=전체 길이, 경계=영상 길이)가 남는다.

        단어 시각은 raw 에 옮겨지고 generator 는 닫힌다. eof 체크포인트로 다시 부르면 디코딩 없이 같은 raw 다.
        세 번째 segment 의 temperature .9 는 prompt 를 비우는 분기, prompt_context 는 토큰 거르기 분기를 탄다.
        """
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
        """세 번째 segment 에서 정지하면 앞 두 창까지 저장(cursor 32000, prompt [1, 101])되고,
        다시 부르면 그 prompt 를 initial_prompt 로 넘기고 이어 나온 결과를 VAD 구간 표로 원본 시각에 되돌린다."""
        # VAD 구간: 원본 0~2초와 3~4초만 음성이다. 압축 음성 2초 이후는 원본 3초 이후로 옮겨진다.
        chunks = [dict(start=0, end=32000), dict(start=48000, end=64000)]
        first = FakeWhisper([segment(0, .1, .5), segment(100, 1.1, 1.5), segment(200, 2.1, 2.2)])
        calls = []
        # check 는 transcribe 첫머리에서 한 번, 그 뒤 segment 마다 한 번 불린다. 네 번째 호출 = 세 번째 segment 다.
        # 그 segment 의 seek 가 바뀐 시점에 두 번째 창이 이미 저장된 뒤라 cursor 는 32000(2초)이다.
        def stop_on_third():
            calls.append(1)
            if len(calls) == 4:
                raise JobStopped()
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
        """seek 가 뒤로 가거나 단어 시각이 있는 segment 가 새 창 경계를 넘으면 409 이고 cursor 는 0 그대로다."""
        for segments in ([segment(100, .1, .5), segment(50, .6, .9)],     # seek moved backwards
                         [segment(0, .1, 1.5, words=[SimpleNamespace(start=.1, end=1.5, word='말')]),
                          segment(100, 1.6, 1.9)]):  # pending cue with words crosses boundary
            with self.subTest(segments=segments):
                with self.assertRaisesRegex(DomainError, '디코딩 창 경계'):
                    self.run_transcribe(FakeWhisper(segments))
                self.assertEqual(self.manager.read('job')['cursor'], 0)
                # 다음 subTest 가 새 체크포인트에서 시작하도록 지운다.
                with self.store.connection() as db:
                    db.execute('DELETE FROM inference_checkpoints')

    def test_invalid_audio_shape_or_cursor(self):
        """압축 음성이 float32 1차원이 아니면(float64) '체크포인트 음성 범위' 409 다."""
        self.audio = np.zeros(10, dtype=np.float64)
        with self.assertRaisesRegex(DomainError, '음성 범위'):
            self.run_transcribe(FakeWhisper([]))

    def test_cursor_at_end_skips_decoding(self):
        """압축 음성 길이가 cursor(0)와 같으면 model.transcribe 를 부르지 않고 빈 raw 로 eof 를 저장한다."""
        self.audio = np.zeros(0, dtype=np.float32)
        # prepare 가 음성 조각을 numpy.concatenate 로 잇는다. 빈 배열이 나오게 그것도 대역으로 바꾼다.
        with patch('numpy.concatenate', return_value=self.audio):
            raw = self.run_transcribe(FakeWhisper([]))
        self.assertEqual(raw, [])

    def test_validate_raw_rejects_overlap(self):
        """validate_raw 는 앞 구간 끝보다 이른 시작(순서가 뒤집힘)을 409 로 거부한다."""
        with self.assertRaises(DomainError):
            Checkpoints.validate_raw([dict(start=1, end=2, text='a'), dict(start=0, end=1, text='b')])


class FakeFrame(SimpleNamespace):
    """PyAV AudioFrame 대역. pts·time_base 와 to_ndarray() 가 돌려줄 data 만 가진다."""

    def to_ndarray(self):
        return self.data


class FakeContainer:
    """av.open() 이 돌려주는 컨테이너 대역. with 문, seek(위치 기록), decode(준비된 프레임 순회), streams.audio 를 흉내 낸다."""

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
    """clip_retry.decode_clip 의 오디오 없음·시각 없음·읽은 샘플 없음·프레임 배치 분기."""

    def decode(self, container, converted=None, begin=1, end=2):
        """av.open·AudioResampler 를 대역으로 바꿔 [begin, end) 를 10Hz 로 디코딩한다(결과 길이 = (end-begin)×10).

        converted 가 없으면 리샘플러는 프레임을 그대로 돌려주고, 있으면 converted(frame) 의 결과를 돌려준다.
        """
        resampler = SimpleNamespace(resample=lambda frame: converted(frame) if converted else [frame])
        with patch('av.open', return_value=container), \
             patch('av.audio.resampler.AudioResampler', return_value=resampler):
            return decode_clip('x.mp4', begin, end, rate=10)

    def frame(self, pts, data, time_base=1):
        """pts×time_base 초에 시작하는 s16 프레임(time_base=1 이면 pts 가 곧 초)."""
        return FakeFrame(pts=pts, time_base=time_base, data=np.array(data, dtype=np.int16))

    def test_no_audio(self):
        """오디오 스트림이 없으면 '오디오가 없습니다' 409."""
        with self.assertRaisesRegex(DomainError, '오디오가 없습니다'):
            self.decode(FakeContainer([], audio=False))

    def test_missing_timestamps(self):
        """원본 프레임의 pts·time_base 가 없거나 변환된 프레임의 pts 가 없으면 '실제 시각' 409."""
        with self.assertRaisesRegex(DomainError, '실제 시각'):
            self.decode(FakeContainer([self.frame(None, [1])]))
        with self.assertRaisesRegex(DomainError, '실제 시각'):
            self.decode(FakeContainer([self.frame(1, [1], time_base=None)]))
        with self.assertRaisesRegex(DomainError, '변환된 오디오'):
            self.decode(FakeContainer([self.frame(1, [1])]), converted=lambda f: [FakeFrame(pts=None, time_base=1)])

    def test_nothing_written(self):
        """프레임이 없거나 모두 구간 밖이면 채운 샘플이 0개라 '오디오를 읽지 못했습니다' 409."""
        with self.assertRaisesRegex(DomainError, '오디오를 읽지 못했습니다'):
            self.decode(FakeContainer([]))
        with self.assertRaisesRegex(DomainError, '오디오를 읽지 못했습니다'):
            self.decode(FakeContainer([self.frame(5, [1, 2])]))  # entirely after the clip

    def test_frames_are_placed_on_timeline_and_late_frames_stop(self):
        """프레임은 pts 위치에 놓이고 begin 이전 부분은 잘린다. end + 1초를 넘긴 프레임에서 디코딩을 멈춘다.

        0초 프레임(15샘플)은 앞 10샘플이 begin(1초) 이전이라 버려지고 결과 [0:5] 에 16384/32768 = 0.5 가 들어간다.
        1.5초 프레임은 결과 5번째 자리부터 3샘플, 4초 프레임은 end(2초) + 1초를 넘어 읽지 않으므로 [8:] 은 무음(0)이다.
        """
        frames = [self.frame(0, [16384] * 15), self.frame(1.5, [32767] * 3), self.frame(4, [1])]
        samples = self.decode(FakeContainer(frames))
        self.assertEqual(len(samples), 10)
        self.assertTrue(np.allclose(samples[:5], .5))
        self.assertTrue(np.allclose(samples[5:8], 32767 / 32768))
        self.assertTrue(np.allclose(samples[8:], 0))


class ClipStore:
    """ClipRetries 가 쓰는 Store 메서드 대역. state·revision·row 를 테스트가 바꿔 저장본 변경을 흉내 낸다.

    result 는 화면용 사전(job·segments), job 은 원본 경로가 든 내부용 사전이다.
    """

    def __init__(self, path):
        self.path, self.revision, self.state = path, 0, 'completed'
        # 20~23초, 3초짜리 자막 한 줄(MAX_CUE_SECONDS 30초 이하)
        self.row = dict(id='cue', start=20., end=23., saved_text='원문')
    def result(self, job_id):
        return dict(job=dict(id=job_id, state=self.state, revision=self.revision, duration=60., model='turbo',
                             model_repo='repo'), segments=[dict(self.row)])
    def job(self, job_id):
        return dict(id=job_id, path=str(self.path))


class ClipWorker:
    """ClipRetries 가 쓰는 Worker 메서드 대역. 큐 제출은 requests 에 쌓고, fail_submit 이 있으면 그 예외를 낸다.

    load_model 은 테스트가 넣어 둔 self.model 을 돌려준다.
    """

    def __init__(self):
        self.stop_event, self.requests, self.model, self.fail_submit = threading.Event(), [], None, None
    def ensure_available(self): pass
    def submit_clip_retry(self, rid):
        if self.fail_submit:
            raise self.fail_submit
        self.requests.append(rid)
    def load_model(self, *args): return self.model


class ClipRetryBasisTests(unittest.TestCase):
    """clip_retry.ClipRetries 의 요청 조건·기록 상한·취소·실패·진단 기록 분기."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'a.mp4'
        self.path.write_bytes(b'x')
        # 진단 기록(JSONL) 경로. 실패하면 여기에 단계·예외 종류만 한 줄씩 남는다.
        self.log = Path(temp.name) / 'clip.jsonl'
        self.store, self.worker = ClipStore(self.path), ClipWorker()
        self.service = ClipRetries(self.store, self.worker, self.log)
        # 실제 PyAV 디코딩 대신 10샘플 무음을 돌려준다.
        decoder = patch('backend.app.clip_retry.decode_clip', return_value=np.zeros(10, dtype=np.float32))
        decoder.start()
        self.addCleanup(decoder.stop)
        # execute 가 호출 시점에 file_safety.regular_media_file 을 import 하므로 그 모듈 이름을 patch 한다(검사 없이 Path 로).
        safety = patch('backend.app.file_safety.regular_media_file', side_effect=lambda p: Path(p))
        safety.start()
        self.addCleanup(safety.stop)

    def model(self, segments):
        """load_model 이 돌려줄 모델 대역: transcribe 가 (segments, None) 을 돌려준다."""
        self.worker.model = SimpleNamespace(transcribe=lambda *a, **k: (segments, None))

    def queued(self):
        """영상 'job' revision 0 의 자막 'cue' 를 요청하고 새 retry_id 를 돌려준다."""
        return self.service.request('job', 0, 'cue')['id']

    def test_source_conditions(self):
        """완료가 아니거나 revision 이 다르면 '변경됐습니다', 길이 31초·0초 구간은 '30초 이하', 30초 정확히는 허용."""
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
        """새 요청 때 보관 시간(ITEM_TTL_SECONDS, 1800초)이 지난 항목을 먼저 지우고, 그래서 10개 미만이면 가장 오래된 것은 남긴다."""
        # 완료 항목 10개(MAX_ITEMS)를 created 가 1초씩 늘도록 만든다. 진행 중 항목이 있으면 새 요청이 막히므로 completed 로 둔다.
        for index in range(10):
            rid = self.queued()
            self.service.items[rid].update(status='completed', created=time.time() + index)
        oldest = min(self.service.items, key=lambda k: self.service.items[k]['created'])
        expired = next(k for k in self.service.items if k != oldest)
        # 4000초 전 = 보관 시간 초과. 이 항목이 지워져 9개가 되므로 가장 오래된 항목을 버리는 분기는 타지 않는다.
        self.service.items[expired]['created'] = time.time() - 4000
        self.queued()
        self.assertNotIn(expired, self.service.items)
        self.assertIn(oldest, self.service.items)
        self.assertEqual(len(self.service.items), 10)
        # 두 항목을 만료시키면 10개 → 8개 → 새 요청 하나로 9개가 된다.
        for rid in list(self.service.items)[:2]:
            self.service.items[rid]['created'] = 0
        for rid, item in self.service.items.items():
            item['status'] = 'completed'
        before = set(self.service.items)
        self.queued()
        self.assertEqual(len(self.service.items), 9)
        self.assertLess(len(before & set(self.service.items)), len(before))

    def test_full_history_pops_oldest(self):
        """만료된 항목 없이 10개가 차 있으면 새 요청 때 created 가 가장 작은 항목 하나를 버려 10개를 유지한다."""
        for index in range(10):
            rid = self.queued()
            self.service.items[rid].update(status='completed', created=time.time() + index)
        oldest = min(self.service.items, key=lambda k: self.service.items[k]['created'])
        self.queued()
        self.assertNotIn(oldest, self.service.items)
        self.assertEqual(len(self.service.items), 10)

    def test_submit_failure_discards_item(self):
        """큐 제출이 실패하면 방금 만든 항목을 지우고 예외를 그대로 올린다(다음 요청이 '실행 중'으로 막히지 않게)."""
        self.worker.fail_submit = RuntimeError('queue closed')
        with self.assertRaises(RuntimeError):
            self.queued()
        self.assertEqual(self.service.items, {})

    def test_status_cancel_and_failed_guards(self):
        """없는 ID 의 status·cancel 은 404, failed 는 조용히 무시. 취소된 항목은 failed 로 바뀌지 않고,
        끝난 항목의 cancel 은 상태를 바꾸지 않으며, queued 가 아닌 항목의 execute 는 무시된다."""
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
        """요청 뒤 같은 revision 에서 자막 끝 시각이 바뀌면 '시간이 변경' 으로 실패하고 진단 기록의 phase 는 'source' 다."""
        rid = self.queued()
        self.store.row['end'] = 22.
        self.service.execute(rid)
        self.assertEqual(self.service.status(rid)['status'], 'failed')
        self.assertIn('시간이 변경', self.service.status(rid)['error'])
        self.assertEqual(json.loads(self.log.read_text(encoding='utf-8').splitlines()[0])['phase'], 'source')

    def test_stop_and_cancel_outcomes(self):
        """앱 종료 신호, 취소 뒤 DomainError, 종료 뒤 일반 예외는 모두 failed 가 아니라 cancelled 이고 진단 기록도 남지 않는다."""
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
        """마지막 저장본 재확인(_source 두 번째 호출) 도중 취소되면 후보를 기록하지 않고 cancelled, 인식 결과는 닫힌다."""
        rid = self.queued()
        # close() 를 가진 목록: faster-whisper 의 segment generator 처럼 닫혔는지 확인한다.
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
        """일반 예외는 failed 이고 진단 기록에는 단계(model_loading)만 남으며 예외 문구(자막이 섞일 수 있다)는 남지 않는다.
        진단 경로 없이 만든 ClipRetries 의 log_failure 는 아무것도 쓰지 않는다."""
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
