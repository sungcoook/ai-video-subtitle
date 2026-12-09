"""실제로 만든 작은 MP4 로 오디오 없는 업로드와 과거 작업 재시도 경로를 고정한다.

- 오디오 트랙이 없는 영상은 업로드 단계에서 거부하고 작업·임시 파일을 남기지 않는다(섞인 업로드는 정상 파일만 받는다).
- 영상 스트림이 없거나 손상된 파일은 사용자가 이해할 수 있는 오류로 거부한다.
- 폴더 업로드는 영상마다 독립된 상대 경로·작업 id 를 가진다(결과 단위는 영상 한 개).
- 이 검사가 생기기 전에 등록된 오디오 없는 작업은 시작·재시도 때 모델·체크포인트를 건드리기 전에 실패한다.
- 정상 오디오는 실제 디코더를 거쳐 자막으로 저장된다.
- WMV(ASF)와 음성 파일(MP3·M4A·WAV·FLAC·OGG)도 받고, 음성 파일은 MP4 렌더·일괄 MP4 ZIP 에서 빠진다.
  확장자와 내용(컨테이너)이 다르면 거부한다. Xing 헤더 없는 VBR MP3 의 길이는 패킷으로 잰다.
- 등록·형식 확인·재생 MIME·초기화·파일 선택 창(frontend/index.html 의 files-input accept)의 확장자 목록이 같다.
- 묶음 시작의 output_stage 는 저장되고 옛 subtitles_only 와 어긋나면 422 다.
가짜 객체: Model 이 faster-whisper WhisperModel(feature_extractor·max_length·transcribe)을 흉내 내고(그래서 시작 요청은 model='turbo'),
VAD 는 고정 음성 구간을 돌려주도록 patch 한다. 영상은 PyAV 로 메모리에서 합성한다(실제 사용자 파일 없음).
대상: backend/app/media_probe.py 의 probe 와 업로드·시작·재시도 API, Worker 의 오디오 트랙 확인.
실행(bangul-subtitle-windows 에서 .venv 의 Python 으로):
  python -B -m unittest discover -s tests -p "test_media_probe.py"   또는 전체 검사 scripts/test.ps1
  (실제 인코딩·디코딩을 해서 수 초 걸린다.)
"""
# 표준 라이브러리: io - 메모리 영상 버퍼, json - 상대 경로 목록 보내기, re - index.html 의 accept 값 뽑기
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import av   # PyAV(FFmpeg 라이브러리 바인딩) - 테스트 영상·음성을 실제로 인코딩해 만든다
import numpy as np   # numpy - 검은 화면·무음·잡음 표본
from fastapi.testclient import TestClient   # fastapi - 실제 앱 API 호출

from backend.app.checkpoints import Checkpoints
from backend.app.config import Settings
from backend.app.main import create_app
# 검사 대상: 영상 검사 함수와 사용자 문구, 확장자 → 컨테이너·디먹서 표
from backend.app.media_probe import (AUDIO_RENDER_MESSAGE, CONTAINERS_BY_SUFFIX, DEMUXER_BY_SUFFIX, NO_AUDIO_MESSAGE,
                                     probe)
# 아래 넷은 서로 같아야 하는 확장자 목록(초기화 소유 확인·자막 파일·업로드 허용·재생 MIME)
from backend.app.reset_jobs import VIDEO_SUFFIXES
from backend.app.subtitle_import import SUBTITLE_SUFFIXES
from backend.app.upload_routes import EXTENSIONS
from backend.app.video_routes import VIDEO_MIME_TYPES
from backend.app.worker import Worker   # inference_options(체크포인트 identity 재료)

ROOT = Path(__file__).resolve().parents[1]   # 앱 폴더(frontend/index.html 을 읽는다)


def media_bytes(*, video=True, audio=True, container='mp4', codecs=('mpeg4', 'aac')):
    """1초짜리 검은 화면(160×90, 10fps)·무음(16kHz 모노) 영상을 메모리에서 만든다. 기본은 MP4(MPEG-4·AAC)."""
    buffer = io.BytesIO()
    with av.open(buffer, 'w', format=container) as output:
        audio_stream = output.add_stream(codecs[1], rate=16000) if audio else None
        if audio_stream is not None:
            audio_stream.layout = 'mono'
            if codecs[1] == 'wmav2':           # WMA 인코더는 16kHz 에서 기본 비트레이트로 열리지 않는다
                audio_stream.bit_rate = 32000
        if video:
            stream = output.add_stream(codecs[0], rate=10)
            stream.width, stream.height, stream.pix_fmt = 160, 90, 'yuv420p'
            for _ in range(10):
                frame = av.VideoFrame.from_ndarray(np.zeros((90, 160, 3), dtype=np.uint8), format='rgb24')
                for packet in stream.encode(frame):
                    output.mux(packet)
            for packet in stream.encode():
                output.mux(packet)
        if audio:
            frame = av.AudioFrame.from_ndarray(np.zeros((1, 16000), dtype=np.float32), format='fltp', layout='mono')
            frame.sample_rate = 16000
            for packet in audio_stream.encode(frame):
                output.mux(packet)
            for packet in audio_stream.encode():
                output.mux(packet)
    return buffer.getvalue()


class MediaProbeTests(unittest.TestCase):
    """실제로 인코딩한 작은 미디어로 업로드 검사·음성 파일 처리·과거 작업 재시도를 본다."""

    @classmethod
    def setUpClass(cls):
        # 인코딩은 느려 클래스에서 한 번만 만든다: 영상만, 영상+음성, 음성만(MP4)
        cls.video_only = media_bytes(audio=False)
        cls.with_audio = media_bytes()
        cls.audio_only = media_bytes(video=False)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings = Settings(root=Path(self.temp.name))
        self.model_loads = 0

        class Model:
            # 창 하나에 세그먼트 하나를 돌려주는 Whisper 대역. 디코딩된 음성이 1차원·비어 있지 않은지만 확인한다.
            feature_extractor = SimpleNamespace(time_per_frame=.01)
            max_length = 448

            def transcribe(self, audio, **options):
                assert audio.ndim == 1
                assert len(audio) > 0
                segment = SimpleNamespace(seek=0, start=.1, end=.8, text='합성 자막',
                                          words=None, tokens=[10], temperature=0)
                return iter([segment]), SimpleNamespace(duration=1)

        def factory(_):
            self.model_loads += 1
            return Model()
        self.client = TestClient(create_app(self.settings, model_factory=factory))
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))
        self.store = self.client.app.state.store
        self.headers = {'X-Workspace-Token': self.client.get('/api/config').json()['token']}

    def upload(self, files):
        """(이름, 바이트) 목록을 업로드하고 200 응답 JSON 을 돌려준다."""
        response = self.client.post('/api/uploads', headers=self.headers,
                                    files=[('files', (name, content, 'video/mp4')) for name, content in files])
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def register_historical(self):
        """업로드 검사를 거치지 않고 오디오 없는 영상을 직접 등록한다(검사 도입 전의 과거 작업 흉내)."""
        path = self.settings.root / 'historical.mp4'
        path.write_bytes(self.video_only)
        return self.store.register([dict(id='historical', name=path.name, relative_path=path.name,
                                         path=path, digest='fixture', duration=1)])

    def assert_no_audio_failure(self, batch_id):
        """Worker 를 기다린 뒤 영상이 오디오 없음 문구로 실패했고 모델을 한 번도 올리지 않았는지 확인한다."""
        self.client.app.state.worker.queue.join()
        job = self.store.batch(batch_id)['jobs'][0]
        self.assertEqual((job['state'], job['error']), ('failed', NO_AUDIO_MESSAGE))
        self.assertEqual(self.model_loads, 0)
        self.assertEqual(job['processed'], 0)

    def test_video_only_is_rejected_without_job_or_leftover_upload(self):
        """오디오 없는 영상은 거부 사유와 함께 받지 않고, 묶음·업로드 파일을 남기지 않는다."""
        result = self.upload([('영상 [AI].mp4', self.video_only)])
        self.assertEqual(result['accepted'], 0)
        self.assertIsNone(result['batch'])
        self.assertEqual(result['rejected'], [{'name': '영상 [AI].mp4', 'reason': NO_AUDIO_MESSAGE}])
        self.assertEqual(self.store.batches(), [])
        self.assertEqual(list(self.settings.uploads.iterdir()), [])
        self.assertEqual(self.model_loads, 0)

    def test_mixed_upload_preserves_valid_file_and_rejects_only_video_only(self):
        """정상 파일과 오디오 없는 파일을 함께 올리면 정상 파일만 바이트 그대로 등록한다."""
        result = self.upload([('good.mp4', self.with_audio), ('bad.mp4', self.video_only)])
        self.assertEqual(result['accepted'], 1)
        self.assertEqual(result['rejected'], [{'name': 'bad.mp4', 'reason': NO_AUDIO_MESSAGE}])
        self.assertEqual([job['name'] for job in result['batch']['jobs']], ['good.mp4'])
        paths = [path for path in self.settings.uploads.rglob('*') if path.is_file()]
        self.assertEqual([path.name for path in paths], ['good.mp4'])
        self.assertEqual(paths[0].read_bytes(), self.with_audio)
        # AAC 앞부분 지연(priming) 때문에 1초 fixture 의 컨테이너 길이가 조금 늘 수 있다.
        self.assertGreaterEqual(probe(paths[0]), 1)
        self.assertLess(probe(paths[0]), 1.2)

    def test_wmv_upload_is_accepted_and_transcribed(self):
        """WMV(ASF 컨테이너·WMV2·WMA2)를 등록하고 실제 디코더로 음성을 읽어 자막까지 저장한다."""
        wmv = media_bytes(container='asf', codecs=('wmv2', 'wmav2'))
        result = self.upload([('강의.wmv', wmv)])
        self.assertEqual((result['accepted'], result['rejected']), (1, []))
        job = result['batch']['jobs'][0]
        self.assertGreaterEqual(job['duration'], 1)
        started = self.client.post(f"/api/batches/{result['batch']['id']}/start", headers=self.headers, json={'model': 'turbo'})
        self.assertEqual(started.status_code, 200, started.text)
        self.client.app.state.worker.queue.join()
        self.assertEqual(self.store.job(job['id'])['state'], 'completed')
        self.assertEqual(self.model_loads, 1)
        # MP4 내용에 .wmv 이름을 붙이면 확장자 계열과 맞지 않아 거부한다
        self.assertEqual(self.upload([('가짜.wmv', self.with_audio)])['accepted'], 0)

    def test_vbr_mp3_without_xing_header_uses_real_length(self):
        """Xing 헤더 없는 VBR MP3 는 머리 길이가 추정이라 틀린다. 등록 길이는 패킷으로 잰 실제 길이여야 한다
        (짧게 적히면 그 뒤 자막이 길이 검사에 걸려 영상 처리가 실패했다, 2026-11-11 실제 강의 음성으로 관측)."""
        path = Path(self.temp.name) / 'vbr.mp3'
        with av.open(str(path), 'w', format='mp3', options={'write_xing': '0'}) as output:
            stream = output.add_stream('libmp3lame', rate=16000)
            stream.layout = 'mono'
            stream.codec_context.flags |= av.codec.context.Flags.qscale
            stream.codec_context.global_quality = 4 * 118          # VBR 품질 4(FF_QP2LAMBDA=118)
            # write_xing=0 이라 길이 정보 헤더가 없어, 컨테이너 길이는 첫 프레임 비트레이트로 추정된다
            # 앞 1초 무음(낮은 비트레이트) 뒤 3초 잡음(높은 비트레이트): 첫 프레임 기준 추정이 크게 어긋난다
            noise = np.random.default_rng(0).uniform(-.5, .5, 48000)
            frame = av.AudioFrame.from_ndarray(np.concatenate([np.zeros(16000), noise]).astype(np.float32)[None],
                                               format='fltp', layout='mono')
            frame.sample_rate = 16000
            for packet in [*stream.encode(frame), *stream.encode()]:
                output.mux(packet)
        with av.open(str(path)) as container:
            self.assertGreater(abs(container.duration / av.time_base - 4), .5)   # 검사 전제: 머리 길이가 틀림
        self.assertAlmostEqual(probe(path), 4, delta=.2)   # MP3 프레임(72ms) 끝 채움만큼 길 수 있다

    def test_supported_extension_lists_agree(self):
        """등록·형식 확인·재생 MIME·초기화 소유 확인·파일 선택 창의 확장자 목록이 서로 같다."""
        html = (ROOT / 'frontend/index.html').read_text(encoding='utf-8')
        accept = set(re.search(r'id="files-input" type="file" accept="([^"]+)"', html).group(1).split(','))
        # 미디어(재생·형식 확인) 목록은 서로 같고, 등록·초기화·파일 선택 창은 여기에 자막 확장자를 더한 것이다.
        for other in (set(DEMUXER_BY_SUFFIX), set(CONTAINERS_BY_SUFFIX)):
            self.assertEqual(other, set(VIDEO_MIME_TYPES))
        for other in (set(VIDEO_SUFFIXES), accept):
            self.assertEqual(other, EXTENSIONS)
        self.assertEqual(EXTENSIONS, set(VIDEO_MIME_TYPES) | SUBTITLE_SUFFIXES)

    def test_audio_only_retains_missing_video_error(self):
        """영상 확장자(.mp4)인데 음성만 있으면 '영상 스트림이 없는 파일' 로 거부한다."""
        result = self.upload([('audio.mp4', self.audio_only)])
        self.assertEqual(result['accepted'], 0)
        self.assertTrue(result['rejected'][0]['reason'].startswith('영상 스트림이 없는 파일입니다.'))

    def test_audio_files_are_accepted_without_video_and_never_rendered(self):
        """MP3·M4A·WAV·FLAC·OGG 음성 파일은 영상 스트림 없이 등록하고, 자막 입힌 MP4 는 만들지 않는다."""
        samples = {'강의.mp3': ('mp3', 'libmp3lame'), '강의.m4a': ('ipod', 'aac'), '강의.wav': ('wav', 'pcm_s16le'),
                   '강의.flac': ('flac', 'flac'), '강의.ogg': ('ogg', 'libopus')}
        files = [(name, media_bytes(video=False, container=fmt, codecs=(None, codec)))
                 for name, (fmt, codec) in samples.items()]
        result = self.upload(files)
        self.assertEqual((result['accepted'], result['rejected']), (5, []))
        jobs = result['batch']['jobs']
        self.assertEqual({job['name'] for job in jobs}, set(samples))
        for job in jobs:
            with self.subTest(name=job['name']):
                self.assertTrue(job['audio_only'])
                self.assertGreaterEqual(job['duration'], .9)
                self.assertLess(job['duration'], 1.2)
        # 영상 파일은 audio_only 가 거짓이다
        self.assertFalse(self.upload([('영상.mp4', self.with_audio)])['batch']['jobs'][0]['audio_only'])
        # MP4 내용에 .mp3 이름을 붙이면 확장자 계열과 맞지 않아 거부한다
        self.assertEqual(self.upload([('가짜.mp3', self.with_audio)])['accepted'], 0)

        mp3 = next(job for job in jobs if job['name'] == '강의.mp3')
        with patch('faster_whisper.vad.get_speech_timestamps', return_value=[dict(start=0, end=16000)]):
            started = self.client.post(f"/api/batches/{result['batch']['id']}/start", headers=self.headers, json={'model': 'turbo'})
            self.assertEqual(started.status_code, 200, started.text)
            self.client.app.state.worker.queue.join()
        for job in self.store.batch(result['batch']['id'])['jobs']:
            with self.subTest(transcribed=job['name']):
                self.assertEqual(job['state'], 'completed', job['error'])
        source = self.client.get(f"/api/videos/{mp3['id']}/source", headers=self.headers)
        self.assertEqual((source.status_code, source.headers['content-type']), (200, 'audio/mpeg'))
        self.client.app.state.ffmpeg = {'available': True, 'reason': ''}
        revision = self.store.job(mp3['id'])['revision']
        render = self.client.post(f"/api/videos/{mp3['id']}/render", headers=self.headers, json={'revision': revision})
        self.assertEqual(render.status_code, 409, render.text)
        self.assertIn('음성 파일', render.text)
        # 일괄 MP4 ZIP 계획에서도 음성 파일은 이유와 함께 빠진다
        plan = self.client.app.state.batch_downloads.plan(result['batch']['id'], 'mp4')
        self.assertEqual(plan['available'], 0)
        self.assertEqual({item['reason'] for item in plan['excluded']}, {AUDIO_RENDER_MESSAGE})

    def test_folder_upload_preserves_independent_relative_paths(self):
        """폴더 업로드의 영상마다 자기 상대 경로와 서로 다른 작업 id 를 가진다."""
        response = self.client.post(
            '/api/uploads', headers=self.headers,
            files=[('files', (name, self.with_audio, 'video/mp4')) for name in ('a.mp4', 'b.mp4')],
            data={'relative_paths': json.dumps(['교육/첫째/a.mp4', '교육/둘째/b.mp4'])})
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result['accepted'], 2)
        jobs = result['batch']['jobs']
        self.assertEqual({job['relative_path'] for job in jobs}, {'교육/첫째/a.mp4', '교육/둘째/b.mp4'})
        self.assertEqual(len({job['id'] for job in jobs}), 2)

    def test_corrupt_container_retains_actionable_error(self):
        """컨테이너가 아닌 바이트는 '지원하지 않는 컨테이너이거나 손상된 영상' 으로 거부한다."""
        result = self.upload([('broken.mp4', b'not a container')])
        self.assertEqual(result['accepted'], 0)
        self.assertEqual(result['rejected'][0]['reason'], '지원하지 않는 컨테이너이거나 손상된 영상입니다.')

    def test_historical_start_and_retry_fail_before_model_or_checkpoint(self):
        """검사 도입 전 등록된 오디오 없는 작업은 시작·재시도 모두 모델·체크포인트 전에 실패한다."""
        batch_id = self.register_historical()
        response = self.client.post(f'/api/batches/{batch_id}/start', headers=self.headers, json={})
        self.assertEqual(response.status_code, 200, response.text)
        self.assert_no_audio_failure(batch_id)
        response = self.client.post('/api/videos/historical/retry', headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assert_no_audio_failure(batch_id)
        with self.store.connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM inference_checkpoints').fetchone()[0], 0)

    def test_start_saves_output_stage_and_rejects_conflicting_flags(self):
        """output_stage='chapters' 는 skip_summary 로 저장되고, 옛 subtitles_only 와 어긋나면 422 다."""
        batch_id = self.register_historical()
        conflict = {'subtitles_only': True, 'output_stage': 'summary'}
        response = self.client.post(f'/api/batches/{batch_id}/start', headers=self.headers, json=conflict)
        self.assertEqual(response.status_code, 422, response.text)
        response = self.client.post(f'/api/batches/{batch_id}/start', headers=self.headers,
                                    json={'output_stage': 'chapters'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual((response.json()['subtitles_only'], response.json()['skip_summary']), (0, 1))
        self.client.app.state.worker.queue.join()

    def test_historical_initialized_checkpoint_still_reports_no_audio(self):
        """initialized 체크포인트가 남은 과거 실패 작업도 재시도하면 옛 일반 문구 대신 오디오 없음으로 실패한다."""
        batch_id = self.register_historical()
        self.store.start(batch_id, 'turbo')
        self.store.claim_job('historical')
        job = self.store.job('historical')
        Checkpoints(self.store, self.settings).open(job, Worker.inference_options(job), create=True)
        self.store.fail_job('historical', 'old generic error')
        self.store.finish_batch(batch_id)
        response = self.client.post('/api/videos/historical/retry', headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assert_no_audio_failure(batch_id)

    def test_valid_audio_reaches_decoder_and_saves_subtitles(self):
        """정상 MP4 는 실제 디코딩을 거쳐 모델을 한 번 올리고 인식 원본을 저장한다."""
        result = self.upload([('normal.mp4', self.with_audio)])
        batch_id = result['batch']['id']
        # 음성 구간을 고정해 컨테이너 검사 결과가 VAD 품질에 흔들리지 않게 한다.
        with patch('faster_whisper.vad.get_speech_timestamps', return_value=[dict(start=0, end=16000)]):
            response = self.client.post(f'/api/batches/{batch_id}/start', headers=self.headers, json={'model': 'turbo'})
            self.assertEqual(response.status_code, 200, response.text)
            self.client.app.state.worker.queue.join()
        job = self.store.batch(batch_id)['jobs'][0]
        self.assertEqual(job['state'], 'completed', job['error'])
        self.assertEqual(self.model_loads, 1)
        self.assertEqual(self.store.result(job['id'])['recognition_original'][0]['text'], '합성 자막')


if __name__ == '__main__':
    unittest.main()
