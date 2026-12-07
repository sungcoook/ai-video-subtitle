"""구간 재인식(ClipRetries)이 정해진 범위의 음성만 다시 인식하고, 저장된 자막을 바꾸지 않으며,
Worker 큐를 거쳐 실행되는지 고정한다.

- 음성 자르기는 실제 시간축 기준이고, 선택 자막 앞뒤 15초 문맥까지만(영상 길이 안에서) 읽는다.
- 후보 문구는 선택한 자막 시간에 걸친 단어만 고르며, 원본 자막 행은 건드리지 않는다.
- 오래된 revision·없는 자막·중복 요청은 큐에 넣기 전에 거부하고, 인식 중 원본이 바뀌면 후보를 버린다.
- 실패 진단 로그에는 단계·예외 종류만 남기고 자막·예외 내용은 남기지 않는다(개인정보 보호).
가짜 객체: FakeStore 가 Store.result/job 을, FakeWorker 가 Worker 의 큐 제출·모델 로드를 흉내 낸다.
모델은 transcribe 만 가진 SimpleNamespace 이고, 음성은 440Hz 사인파 WAV 를 직접 만든다.
마지막 테스트만 실제 앱(TestClient)과 Worker 스레드로 API → 큐 → 실행 전체를 지난다.
대상: backend/app/clip_retry.py 의 ClipRetries·decode_clip.
실행(bangul-subtitle-windows 에서 .venv 의 Python 으로):
  python -B -m unittest discover -s tests -p "test_clip_retry.py"   또는 전체 검사 scripts/test.ps1
  (tests/support 를 import 하므로 discover -s tests 형식을 쓴다.)
"""
# 표준 라이브러리: math - 사인파 계산, json - 진단 로그 읽기, threading - Worker 대역의 stop_event, wave - WAV 쓰기
import math
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
import wave
from unittest.mock import patch

import numpy as np   # numpy - 사인파 표본과 디코딩 결과 비교
from fastapi.testclient import TestClient   # fastapi - 실제 앱 API 호출
from backend.app.clip_retry import ClipRetries, decode_clip   # 검사 대상: 구간 재인식 요청 관리, 구간 음성 디코딩
from backend.app.config import Settings
from backend.app.errors import DomainError
from backend.app.main import create_app
from support.store_fixtures import register_videos   # 가짜 영상 등록 + 묶음 시작 공용 도우미


class FakeStore:
    """Store 대역. 60초 영상의 20~23초 자막 한 줄을 가지며, revision 을 바꿔 '원본 변경'을 흉내 낸다."""

    def __init__(self, path):
        self.path = path
        self.revision = 0
        self.row = dict(id='cue-1', start=20., end=23., saved_text='잘못된 원문')
        self.job_data = dict(id='job-1', state='completed', revision=0, duration=60., model='turbo',
                             model_repo='repo')

    def result(self, job_id):
        return dict(job=dict(self.job_data, revision=self.revision), segments=[dict(self.row)])

    def job(self, job_id):
        return dict(self.job_data, path=str(self.path))


class FakeWorker:
    """Worker 대역. 큐 제출은 id 만 기록하고(실행은 테스트가 execute 로 직접), load_model 은 self.model 을 준다."""

    def __init__(self):
        self.stop_event = threading.Event()
        self.requests = []
        self.model = None

    def ensure_available(self):
        pass

    def submit_clip_retry(self, retry_id):
        self.requests.append(retry_id)

    def load_model(self, *args):
        return self.model


def word(start, end, text):
    """faster-whisper Word 대역(시각은 잘라 낸 구간 시작 기준 초)."""
    return SimpleNamespace(start=start, end=end, word=text)


def fixed_model(text, words):
    """세그먼트 하나(text, words)를 돌려주는 모델 대역."""
    return SimpleNamespace(transcribe=lambda *args, **kwargs: ([SimpleNamespace(text=text, words=words)], None))


class ClipRetryTests(unittest.TestCase):
    """구간 재인식의 음성 범위·후보 선택·거부·취소·진단 로그·API 경로를 본다."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'sample.wav'
        # 5초 길이 16kHz 모노 440Hz 사인파
        with wave.open(str(self.path), 'wb') as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(16000)
            seconds = np.arange(16000 * 5) / 16000
            output.writeframes((np.sin(seconds * 2 * math.pi * 440) * 12000).astype('<i2').tobytes())
        self.store = FakeStore(self.path)
        self.worker = FakeWorker()
        self.service = ClipRetries(self.store, self.worker)

    def request(self):
        """revision 0 의 cue-1 에 대해 재인식을 요청하고 요청 id 를 돌려준다."""
        return self.service.request('job-1', 0, 'cue-1')['id']

    def use_diagnostics_log(self):
        """진단 로그 파일을 쓰는 ClipRetries 로 바꾸고 그 로그 경로를 돌려준다."""
        log = Path(self.temp.name) / 'diagnostics.jsonl'
        self.service = ClipRetries(self.store, self.worker, log)
        return log

    def test_audio_clip_uses_actual_bounded_timeline(self):
        """1.1~2.4초를 자르면 1.3초 × 16kHz = 20800 표본이고, 위상까지 원래 사인파의 그 구간과 같다."""
        import av
        opened = []
        real_open = av.open

        def spy(*args, **kwargs):
            """av.open 에 넘긴 옵션을 기록하고 실제 함수로 연다."""
            opened.append(kwargs.get('options'))
            return real_open(*args, **kwargs)

        with patch('av.open', side_effect=spy):
            value = decode_clip(self.path, 1.1, 2.4)
        # media_probe·waveforms 와 같이 로컬 파일 프로토콜만 허용한다(원본 경로가 URL 로 해석되지 않게).
        self.assertEqual(opened, [{'protocol_whitelist': 'file'}])
        self.assertEqual(len(value), 20800)
        # 16비트 정수 진폭 12000 을 float 로 정규화(÷32768)한 기대 파형
        expected = np.sin(np.arange(20800) / 16000 * 2 * math.pi * 440 + 1.1 * 2 * math.pi * 440) * (12000 / 32768)
        self.assertLess(np.mean(np.abs(value - expected)), .001)

    def test_candidate_uses_selected_word_times_without_writing_source(self):
        """후보는 선택 자막 시간에 걸친 단어만, 문맥은 전체 인식 문구이며 원본 자막 행은 바뀌지 않는다."""
        # 단어 시각은 잘라 낸 구간(5초 시작) 기준이다. 선택 자막(20~23초)과 겹치는 '선택 단어'만 후보가 된다.
        self.worker.model = fixed_model('앞 설명 선택 단어 뒤 설명', [
            word(14.0, 14.5, ' 앞'),
            word(15.3, 16., ' 선택'),
            word(16., 17., ' 단어'),
            word(18., 19., ' 뒤')])
        before = dict(self.store.row)
        result = self.service.request('job-1', 0, 'cue-1')
        self.assertEqual(self.worker.requests, [result['id']])
        with patch('backend.app.clip_retry.decode_clip', return_value=np.zeros(16000)) as decoder:
            self.service.execute(result['id'])
        value = self.service.status(result['id'])
        self.assertEqual(value['status'], 'completed')
        self.assertEqual(value['result']['candidate'], '선택 단어')
        self.assertEqual(value['result']['context'], '앞 설명 선택 단어 뒤 설명')
        # 20~23초 자막의 앞뒤 15초 여유 → 5~38초
        self.assertEqual(decoder.call_args.args[1:], (5., 38.))
        self.assertEqual(self.store.row, before)

    def test_stale_revision_and_unknown_cue_fail_before_queue(self):
        """지금과 다른 revision 이나 없는 자막 id 는 큐에 넣기 전에 거부한다."""
        for revision, cue in [(1, 'cue-1'), (0, 'missing')]:
            with self.assertRaises(DomainError):
                self.service.request('job-1', revision, cue)
        self.assertEqual(self.worker.requests, [])

    def test_source_change_during_inference_never_publishes_candidate(self):
        """인식 도중 저장본 revision 이 바뀌면 후보를 버리고 failed 로 끝낸다."""
        def transcribe(*args, **kwargs):
            self.store.revision = 1
            return ([SimpleNamespace(text='후보', words=[word(15.2, 16., '후보')])], None)
        self.worker.model = SimpleNamespace(transcribe=transcribe)
        retry_id = self.request()
        with patch('backend.app.clip_retry.decode_clip', return_value=np.zeros(100)):
            self.service.execute(retry_id)
        value = self.service.status(retry_id)
        self.assertEqual(value['status'], 'failed')
        self.assertIsNone(value['result'])

    def test_cancel_and_concurrent_request_are_bounded(self):
        """대기 중인 요청이 있으면 새 요청은 거부되고, 취소한 요청은 실행되지 않고 cancelled 로 남는다."""
        retry_id = self.request()
        with self.assertRaises(DomainError):
            self.service.request('job-1', 0, 'cue-1')
        self.service.cancel(retry_id)
        with patch('backend.app.clip_retry.decode_clip', side_effect=AssertionError('cancelled job ran')):
            self.service.execute(retry_id)
        self.assertEqual(self.service.status(retry_id)['status'], 'cancelled')

    def test_unaligned_words_do_not_create_a_candidate(self):
        """단어 시각이 없으면 후보를 지어내지 않고 빈 문자열로 완료한다."""
        self.worker.model = fixed_model('앞뒤 음성', [])
        retry_id = self.request()
        with patch('backend.app.clip_retry.decode_clip', return_value=np.zeros(100)):
            self.service.execute(retry_id)
        self.assertEqual(self.service.status(retry_id)['result']['candidate'], '')

    def test_failure_log_has_phase_and_type_without_subtitle_or_exception_text(self):
        """디코딩 실패 로그에는 단계(audio_decode)와 예외 종류만 있고 예외 문구·자막 본문은 없다."""
        log = self.use_diagnostics_log()
        retry_id = self.request()
        with patch('backend.app.clip_retry.decode_clip', side_effect=OSError('비공개 오류 내용')):
            self.service.execute(retry_id)
        value = json.loads(log.read_text(encoding='utf-8'))
        self.assertEqual((value['phase'], value['error_type']), ('audio_decode', 'OSError'))
        self.assertNotIn('비공개', json.dumps(value, ensure_ascii=False))
        self.assertNotIn(self.store.row['saved_text'], json.dumps(value, ensure_ascii=False))

    def test_cancelled_decode_failure_does_not_write_an_error_log(self):
        """취소된 뒤 난 디코딩 실패는 오류가 아니라 cancelled 이고 진단 로그를 남기지 않는다."""
        log = self.use_diagnostics_log()
        retry_id = self.request()

        def cancelled(*args):
            self.service.cancel(retry_id)
            raise OSError('cancelled')

        with patch('backend.app.clip_retry.decode_clip', side_effect=cancelled):
            self.service.execute(retry_id)
        self.assertEqual(self.service.status(retry_id)['status'], 'cancelled')
        self.assertFalse(log.exists())

    def test_api_worker_queues_candidate_without_saving_user_data(self):
        """토큰 없는 요청은 403, 토큰이 있으면 실제 Worker 큐로 실행해 후보를 내고 저장된 결과는 그대로다."""
        model = fixed_model('실제 후보', [word(1.1, 1.8, ' 실제 후보')])
        with TestClient(create_app(Settings(root=Path(self.temp.name)), model_factory=lambda _: model)) as client:
            store = client.app.state.store
            batch_id = register_videos(store, self.path, {'job-a': '합성.mp4'}, duration=5)
            store.complete('job-a', [dict(start=1, end=2, text='원래 자막')])
            store.finish_batch(batch_id)
            before = store.result('job-a')
            cue = before['segments'][0]['id']
            url = '/api/videos/job-a/clip-retry'
            body = dict(revision=0, segment_id=cue)
            self.assertEqual(client.post(url, json=body).status_code, 403)
            token = client.get('/api/config').json()['token']
            headers = {'X-Workspace-Token': token}
            with patch('backend.app.clip_retry.decode_clip', return_value=np.zeros(16000)):
                response = client.post(url, json=body, headers=headers)
                self.assertEqual(response.status_code, 200, response.text)
                client.app.state.worker.queue.join()
            value = client.get('/api/clip-retries/' + response.json()['id']).json()
            self.assertEqual(value['status'], 'completed')
            self.assertEqual(value['result']['candidate'], '실제 후보')
            self.assertEqual(store.result('job-a'), before)


if __name__ == '__main__':
    unittest.main()
