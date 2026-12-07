"""자막 파일 업로드 작업의 흐름을 고정한다(업로드 → 시작 → 음성 인식 없이 자막 저장 → 목차 단계).

- SRT·SMI 는 영상처럼 등록되고 길이는 마지막 자막 끝 + 10초다. 화면에 subtitle_source 를 싣는다.
- 같은 폴더에 같은 이름의 영상·음성이 있으면 자막 파일은 등록하지 않는다.
- 자막만 있는 묶음은 인식 모델 파일이 없어도 시작되고, Worker 는 모델을 올리지 않고 자막을 그대로(다시 나누지 않고) 저장한다.
- 재생·파형·구간 다시 인식은 409, 일괄 MP4 는 이유와 함께 제외, 작업 초기화는 자막 파일도 지운다.
  (이 파일은 재생·파형 409 만 확인한다. 구간 다시 인식의 409 는 clip_retry 의 subtitle_source 분기가 낸다.)
- 생성 범위가 목차 구성이면 자막 저장과 같은 트랜잭션에서 목차 요청이 남는다.
가짜 객체·fixture: model_factory 없이 실제 앱을 띄운다(인식 모델 파일이 없어도 자막 묶음이 도는지 보기 위해).
  SRT·SMI 상수는 합성 자막, 같은 이름 검사용 MP3 는 test_media_probe.media_bytes 가 메모리에서 만든다(PyAV 필요).
실행(bangul-subtitle-windows 에서): .venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_subtitle_upload.py"
  test_media_probe 를 import 하므로 tests 가 sys.path 에 들어가는 discover 형식으로 돌린다. 전체 검사는 scripts/test.ps1.
"""
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.subtitle_import import SUBTITLE_TAIL_SECONDS
from backend.app.upload_routes import SAME_NAME_SUBTITLE_MESSAGE
from test_media_probe import media_bytes

SRT = ('1\n00:00:01,000 --> 00:00:04,000\n오늘은 행렬을 배웁니다\n\n'
       '2\n00:00:05,000 --> 00:00:09,000\n아주 긴 줄이라도 다시 나누지 않습니다 아주 긴 줄이라도 다시 나누지 않습니다\n')
SMI = '<SAMI><BODY><SYNC Start=0><P Class=KRCC>첫 자막<SYNC Start=2000><P Class=KRCC>&nbsp;</BODY></SAMI>'


class SubtitleUploadTests(unittest.TestCase):
    """자막 파일 업로드부터 시작·저장·제한·초기화까지 실제 앱(TestClient)과 실제 Worker 스레드로 검사한다."""

    def setUp(self):
        """임시 작업 폴더로 실제 앱을 띄우고(lifespan 실행), Store 와 작업 토큰 헤더를 준비한다."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings = Settings(root=Path(self.temp.name))
        # model_factory 없이 만든다: 이 PC 의 테스트 폴더에는 인식 모델 파일이 없다.
        self.client = TestClient(create_app(self.settings))
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))
        self.store = self.client.app.state.store
        self.headers = {'X-Workspace-Token': self.client.get('/api/config').json()['token']}

    def upload(self, files, batch_id=''):
        """(파일 이름, 바이트) 목록을 /api/uploads 로 올리고 200 인지 확인한 뒤 응답 JSON 을 돌려준다. batch_id 를 주면 그 묶음에 더한다."""
        response = self.client.post('/api/uploads', headers=self.headers, data={'batch_id': batch_id},
                                    files=[('files', (name, content, 'application/octet-stream'))
                                           for name, content in files])
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_subtitle_batch_runs_without_speech_model(self):
        """SRT·SMI 묶음은 모델 없이 시작·완료되고 자막 시각을 그대로 저장하며, 재생·파형은 409, 일괄 MP4 계획에서는 둘 다 제외된다."""
        result = self.upload([('강의1.srt', SRT.encode('utf-8')), ('강의2.smi', SMI.encode('cp949'))])
        self.assertEqual((result['accepted'], result['rejected']), (2, []))
        batch_id = result['batch']['id']
        jobs = {job['name']: job for job in result['batch']['jobs']}
        self.assertTrue(all(job['subtitle_source'] and not job['audio_only'] for job in jobs.values()))
        self.assertEqual(jobs['강의1.srt']['duration'], 9 + SUBTITLE_TAIL_SECONDS)

        started = self.client.post(f'/api/batches/{batch_id}/start', headers=self.headers,
                                   json={'output_stage': 'subtitles'})
        self.assertEqual(started.status_code, 200, started.text)
        self.client.app.state.worker.queue.join()   # 실제 Worker 스레드가 큐의 묶음 작업을 다 처리할 때까지 기다린다
        srt_id = jobs['강의1.srt']['id']
        self.assertEqual(self.store.job(srt_id)['state'], 'completed')
        self.assertIsNone(self.client.app.state.worker.model)
        segments = self.client.get(f'/api/videos/{srt_id}/subtitles').json()['segments']
        self.assertEqual([(row['start'], row['end']) for row in segments], [(1.0, 4.0), (5.0, 9.0)])
        self.assertEqual(self.store.job(jobs['강의2.smi']['id'])['state'], 'completed')

        for path in ('waveform', 'source'):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(f'/api/videos/{srt_id}/{path}').status_code, 409)
        plan = self.client.get(f'/api/batches/{batch_id}/download-plan', params={'format': 'mp4'}).json()
        self.assertEqual(len(plan['excluded']), 2)

    def test_subtitle_job_requests_chapters_after_import(self):
        """생성 범위가 목차 구성이면 자막을 저장한 같은 트랜잭션에서 목차 요청이 남는다(이후는 영상과 같은 경로)."""
        result = self.upload([('강의.srt', SRT.encode('utf-8'))])
        job_id = result['batch']['jobs'][0]['id']
        started = self.client.post(f"/api/batches/{result['batch']['id']}/start", headers=self.headers,
                                   json={'output_stage': 'chapters'})
        self.assertEqual(started.status_code, 200, started.text)
        self.client.app.state.worker.queue.join()
        with self.store.connection() as db:
            requests = db.execute('SELECT COUNT(*) FROM analysis_requests WHERE job_id=?', (job_id,)).fetchone()[0]
        self.assertEqual(requests, 1)

    def test_subtitle_with_same_name_media_is_skipped(self):
        """같은 이름의 음성·영상이 함께 올라오거나 이미 묶음에 있으면 자막 파일은 사유와 함께 거부한다(같은 강의를 두 번 처리하지 않게)."""
        result = self.upload([('강의1.mp3', media_bytes(video=False, container='mp3', codecs=(None, 'libmp3lame'))),
                              ('강의1.SRT', SRT.encode('utf-8'))])
        self.assertEqual(result['accepted'], 1)
        self.assertEqual(result['rejected'], [{'name': '강의1.SRT', 'reason': SAME_NAME_SUBTITLE_MESSAGE}])
        # 이미 등록한 영상과도 비교한다.
        again = self.upload([('강의1.vtt', b'WEBVTT\n\n00:01.000 --> 00:02.000\nx\n')], result['batch']['id'])
        self.assertEqual(again['rejected'][0]['reason'], SAME_NAME_SUBTITLE_MESSAGE)

    def test_restart_keeps_upload_of_registered_subtitle_job(self):
        """서버를 다시 켜도 DB 에 있는 자막 파일 작업의 업로드 파일은 고아 정리에서 지워지지 않는다.

        막는 결함: 고아 정리에 넘기는 '아는 영상' 집합을 Store.waveform_jobs 로 만들었는데, 그 목록은 파형이 없는
        자막 파일 작업을 뺀다. 그래서 시작 전 자막 작업은 재시작 뒤 파일이 사라져 처리할 수 없었다.
        """
        result = self.upload([('강의.srt', SRT.encode('utf-8'))])
        path = Path(self.store.job(result['batch']['jobs'][0]['id'])['path'])
        self.client.__exit__(None, None, None)
        restarted = TestClient(create_app(self.settings))
        with restarted:
            self.assertTrue(path.exists())
            self.assertEqual(restarted.app.state.store.job(result['batch']['jobs'][0]['id'])['state'], 'waiting')

    def test_broken_subtitle_is_rejected_and_reset_removes_subtitle_files(self):
        """읽을 수 없는 자막(BOM 뒤가 깨진 파일 포함)은 그 파일만 업로드에서 거부되고, 받아들인 자막 파일은 작업 초기화 때 업로드 폴더에서 지워진다."""
        result = self.upload([('빈.srt', b'nothing'), ('깨진BOM.srt', b'\xef\xbb\xbf\xff\xfe'),
                              ('강의.vtt', b'WEBVTT\n\n00:01.000 --> 00:02.000\nx\n')])
        self.assertEqual([item['name'] for item in result['rejected']], ['빈.srt', '깨진BOM.srt'])
        batch_id = result['batch']['id']
        path = Path(self.store.job(result['batch']['jobs'][0]['id'])['path'])
        self.store.start(batch_id, 'turbo')
        self.store.request_stop(batch_id)
        key = self.client.get(f'/api/batches/{batch_id}/reset-plan').json()['plan_key']
        response = self.client.post(f'/api/batches/{batch_id}/reset', headers=self.headers,
                                    json={'plan_key': key, 'confirm': True})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(path.exists())


if __name__ == '__main__':
    unittest.main()
