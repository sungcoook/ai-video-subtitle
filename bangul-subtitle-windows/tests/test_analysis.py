"""
test_analysis.py - 목차 생성의 API 수명주기·버전(stale) 판정·내보내기 계약(실제 모델 없음).

무엇을 고정하나:
  1. 인증: 토큰 없는 POST 는 403, 모르는 형식은 400, 결과가 없으면 다운로드 409.
  2. 저장 결과는 원본 revision·영상 해시·밀리초 시각을 담고, 작업 폴더 절대 경로를 담지 않는다.
  3. 완료된 요청을 다시 보내면 같은 결과를 돌려주고 모델을 다시 부르지 않는다(멱등).
  4. 줄 시각을 바꾸는 구조 편집을 저장하거나 모델 identity 가 바뀌면 결과는 '갱신 필요(stale)'가 되고 내보내기가 막힌다.
     문구만 고친 저장은 layout_hash(문구 제외)가 같아 결과가 그대로 current 이고, km101 수정 대본은 지금 저장본을 쓴다.
     생성 중에 문구 저장이 끼어들어도 완료된 결과는 revision 0 으로 남고 current 로 보인다.
  5. TXT(BOM·CRLF)·JSON(schema v5)·VTT·km101(BOM·들여쓰기 4, reference 형식)·ZIP 은 같은 결과 하나(snapshot)를 공유한다.
  6. 모델이 엉뚱한 응답을 내도 anchor 가 없으면 목차 하나·대체 제목으로 완료되고(소유권은 항상 완전), 취소는 cancelled.
  7. 묶음 ZIP 은 영상마다 001_·002_ 폴더와 manifest 를 두고, 계획 이후 상태가 바뀌면 409 로 거부한다.
  8. 목차 단계에서 실패해도 창 신호 체크포인트는 남아, 다시 하면 임베딩 없이 같은 프롬프트부터 이어 한다.
  9. 모델 자원이 없으면 waiting_resource 로 기다리고 자막 상태는 그대로다. 영상 삭제 시 목차 기록도 지워진다.
 10. 자동 실행: 영상마다 STT → 목차 순서로, 모두 같은 Worker 스레드에서 돈다.
 11. 옛 schema(v1~v4) 결과는 읽지 않고 stale 로 숨기며, 다시 만들면 v5 가 된다.
왜: 결과 단위는 영상 한 개이며(AGENTS.md), 사용자가 고친 자막과 어긋난 목차가 최신처럼 내보내지면 안 된다.

가짜 객체:
  Model - test_analysis_topics.Model 에 identity·fingerprint(identity 의 해시)·readiness·close 를 더한
          목차 모델. identity 를 바꾸면 지문이 바뀌어 '모델 변경'을 흉내 낸다.
  실제 앱(create_app)과 TestClient, 임시 폴더 SQLite 를 쓴다. STT 모델은 없거나(model_factory=None)
  마지막 테스트에서만 지역 ASR 대역을 쓴다.

다른 테스트가 import 하는 이름이라 바꾸면 안 된다: Model (test_summary 의 OriginalModel,
  test_whitebox_batch_upload·test_whitebox_core_analysis2, 수동 도구 run_analysis_browser.py).
실행(bangul-subtitle-windows 에서 .venv 의 Python 으로):
  python -B -m unittest discover -s tests -p "test_analysis.py"   또는 전체 검사 scripts/test.ps1
  (tests 폴더가 sys.path 에 있어야 test_analysis_topics 를 import 하므로 discover -s tests 형식을 쓴다.)
"""
# 표준 라이브러리: csv·io·zipfile - 내려받은 CSV·ZIP 읽기, hashlib·json - 가짜 모델 지문,
# tempfile - 테스트마다 새 작업 폴더, threading - 취소·같은 스레드 검사, wave - 1초 무음 WAV 만들기,
# unquote - Content-Disposition 의 filename*=UTF-8'' 값 풀기
import csv
import hashlib
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
import wave
import zipfile
from types import SimpleNamespace
from urllib.parse import unquote

from fastapi.testclient import TestClient   # fastapi(httpx 기반) - 서버 없이 앱에 HTTP 요청을 보낸다
from backend.app.config import Settings   # 작업 폴더 경로 설정(root 아래에 data·uploads 를 만든다)
from backend.app.main import create_app   # 실제 앱 조립. model_factory·analysis_factory 로 모델을 바꿔 끼운다
from backend.app.analysis_exports import safe_stem   # 내려받기 파일 이름 정리
from backend.app.errors import DomainError   # 상태 코드를 가진 앱 오류(일시 실패 흉내)

from test_analysis_topics import Model as PipelineModel   # PLAN·LABEL 응답을 만드는 목차 파이프라인 가짜 모델


class Model(PipelineModel):
    """앱이 쓰는 목차 모델 대역. 지문은 identity 에서 계산하므로 identity 를 바꾸면 지문도 바뀐다."""

    identity = {'model': 'synthetic-test-model', 'revision': 'v1'}

    @property
    def fingerprint(self):
        # 서비스는 요청·결과의 config_fingerprint 와 이 값을 비교해 '모델 변경'을 판정한다.
        return hashlib.sha256(json.dumps(self.identity, sort_keys=True).encode()).hexdigest()

    @fingerprint.setter
    def fingerprint(self, value):
        pass  # 부모 __init__ 의 대입을 무시한다(지문은 항상 identity 에서 계산).

    def __init__(self, settings):
        # create_app 이 analysis_factory(settings) 로 부른다. 가짜 모델은 settings 를 쓰지 않는다.
        super().__init__()

    def readiness(self):
        # 모델 자원(가중치·llama-server)이 준비됐다고 답한다. 없음 경로는 테스트에서 이 메서드를 바꿔 낸다.
        return dict(available=True, reason=None)


class AnalysisTests(unittest.TestCase):
    """실제 앱(TestClient)으로 목차 생성 요청·상태·내보내기·묶음 ZIP 의 계약을 확인한다."""

    def setUp(self):
        # STT 모델은 쓰지 않는다(model_factory 가 None). 영상 'a' 는 make() 가 자막까지 저장해 둔다.
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings = Settings(root=Path(self.temp.name))
        self.client = TestClient(create_app(self.settings, model_factory=lambda _: None, analysis_factory=Model))
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))
        self.store = self.client.app.state.store
        self.manager = self.client.app.state.analyses
        self.headers = {'X-Workspace-Token': self.client.get('/api/config').json()['token']}
        self.batch_id = self.make('a')

    # ---------------------------------------------------------------------------
    # 도우미
    # ---------------------------------------------------------------------------

    def make(self, job_id, name='교육.mp4', batch=None):
        """자막 두 줄이 저장된 완료 영상을 등록한다. batch 를 주면 그 묶음에 넣고 시작은 하지 않는다."""
        source = self.settings.root / (job_id + '.mp4')
        source.write_bytes(b'isolated fixture')
        batch_id = self.store.register(
            [dict(id=job_id, name=name, relative_path=name, path=source, digest=job_id * 64, duration=60)],
            batch_id=batch)
        if batch is None:
            self.store.start(batch_id, 'turbo')
        self.store.complete(job_id, [
            dict(start=2, end=20, text='작업 전 장비를 점검합니다.'),
            dict(start=25, end=50, text='작업 후 도구를 정리합니다.'),
        ])
        self.store.finish_batch(batch_id)
        return batch_id

    def generate(self, job_id='a'):
        """목차 생성을 요청하고 Worker 가 끝날 때까지 기다린 뒤 상태를 돌려준다."""
        response = self.client.post(f'/api/videos/{job_id}/analysis', headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.client.app.state.worker.queue.join()
        value = self.client.get(f'/api/videos/{job_id}/analysis').json()
        self.assertTrue(value['available'], value)
        return value

    def request_and_wait(self, job_id='a'):
        """결과를 검사하지 않고 목차 생성만 요청해 끝까지 기다린다(실패·취소 경로용)."""
        self.client.post(f'/api/videos/{job_id}/analysis', headers=self.headers)
        self.client.app.state.worker.queue.join()

    def move_into_batch(self, job_id):
        """두 번째 영상을 첫 묶음의 두 번째 자리로 옮긴다(같은 이름 충돌 검사용)."""
        with self.store.connection() as db:
            db.execute('UPDATE jobs SET batch_id=?,position=1 WHERE id=?', (self.batch_id, job_id))

    # ---------------------------------------------------------------------------
    # 테스트
    # ---------------------------------------------------------------------------

    def test_auth_and_unsupported_download(self):
        """토큰 없는 요청 403, 모르는 형식 400, 결과 없음 409."""
        self.assertEqual(self.client.post('/api/videos/a/analysis').status_code, 403)
        self.assertEqual(self.client.get('/api/videos/a/analysis/download?format=bad').status_code, 400)
        self.assertEqual(self.client.get('/api/videos/a/analysis/download').status_code, 409)

    def test_stored_result_has_source_identity_and_valid_times(self):
        """결과에 revision·영상 해시·ms 시각이 있고 작업 폴더 경로는 없다."""
        data = self.generate()['result']
        self.assertEqual(data['source_revision'], 0)
        self.assertEqual(data['media']['sha256'], 'a' * 64)
        self.assertEqual(data['chapters'][0]['start_ms'], 2000)
        self.assertEqual(data['chapters'][0]['end_ms'], 50000)
        self.assertNotIn(str(self.settings.root), json.dumps(data))

    def test_completed_request_is_idempotent(self):
        """완료 후 같은 요청은 같은 analysis_id 를 주고 모델을 다시 부르지 않는다."""
        first = self.generate()
        calls = list(self.manager.model.calls)
        second = self.generate()
        self.assertEqual(first['result']['analysis_id'], second['result']['analysis_id'])
        self.assertEqual(calls, self.manager.model.calls)

    def test_text_only_save_keeps_result_and_exports_saved_text(self):
        """문구만 고친 저장은 목차를 그대로 두고, km101 수정 대본은 지금 저장본이다."""
        old = self.generate()['result']
        row = self.store.result('a')['segments'][0]
        self.store.save('a', 0, [{'id': row['id'], 'text': '작업 전 보호구를 확인합니다.'}])
        state = self.client.get('/api/videos/a/analysis').json()
        self.assertEqual((state['status'], state['freshness']), ('completed', 'current'))
        self.assertEqual(state['result']['analysis_id'], old['analysis_id'])
        km101 = self.client.get('/api/videos/a/analysis/download?format=km101')
        self.assertEqual(km101.status_code, 200)
        self.assertIn('작업 전 보호구를 확인합니다.', km101.json()['local'][0]['full_script_correction'])

    def test_timing_edit_marks_stale_and_blocks_export(self):
        """줄 시각을 바꾸면(구조 편집) stale·다운로드 409, 다시 만들면 revision 1 결과가 하나 더 생긴다."""
        old = self.generate()['result']
        rows = self.store.result('a')['segments']
        edits = [dict(id=row['id'], start=row['start'], end=row['end'], text=row['saved_text'], source_ids=[row['id']])
                 for row in rows]
        edits[0]['end'] = round(rows[0]['start'] + (rows[0]['end'] - rows[0]['start']) / 2, 3)
        self.store.save('a', 0, [], edits)
        state = self.client.get('/api/videos/a/analysis').json()
        self.assertEqual(state['status'], 'stale')
        self.assertIsNone(state['result'])
        self.assertEqual(self.client.get('/api/videos/a/analysis/download').status_code, 409)
        new = self.generate()['result']
        self.assertEqual(new['source_revision'], 1)
        self.assertGreater(new['analysis_revision'], old['analysis_revision'])
        with self.store.connection() as db:
            completed = db.execute("SELECT count(*) FROM analysis_runs WHERE state='completed'").fetchone()[0]
            self.assertEqual(completed, 2)

    def test_model_identity_change_invalidates_result(self):
        """모델 identity 가 바뀌면 결과는 stale 이고, 다시 만들면 새 analysis_id 다."""
        old = self.generate()['result']
        self.manager.model.identity = {'model': 'synthetic-test-model', 'revision': 'v2'}
        self.assertEqual(self.manager.status('a')['status'], 'stale')
        self.assertEqual(self.client.get('/api/videos/a/analysis/download').status_code, 409)
        new = self.generate()['result']
        self.assertNotEqual(old['analysis_id'], new['analysis_id'])

    def test_text_save_during_generation_keeps_completed_result_current(self):
        """생성 도중 문구만 저장하면 결과는 revision 0 으로 완료되고 그대로 현재 결과다. 저장한 자막도 그대로다."""
        original = self.manager.model.generate

        def changed(*args):
            value = original(*args)
            row = self.store.result('a')['segments'][0]
            if self.store.job('a')['revision'] == 0:
                self.store.save('a', 0, [{'id': row['id'], 'text': '수정된 저장 자막입니다.'}])
            return value

        self.manager.model.generate = changed
        self.request_and_wait()
        status = self.manager.status('a')
        self.assertTrue(status['available'])
        self.assertEqual(status['freshness'], 'current')
        with self.store.connection() as db:
            run = db.execute("SELECT * FROM analysis_runs WHERE job_id='a'").fetchone()
        self.assertEqual(run['state'], 'completed')
        self.assertEqual(json.loads(run['result'])['source_revision'], 0)
        self.assertEqual(self.store.result('a')['segments'][0]['saved_text'], '수정된 저장 자막입니다.')

    def test_txt_json_and_vtt_share_snapshot(self):
        """TXT(BOM·CRLF)·JSON(v5, 전체 요약 없음)·ZIP 안의 JSON·km101·VTT 가 같은 결과에서 나온다."""
        result = self.generate()['result']
        txt = self.client.get('/api/videos/a/analysis/download?format=txt')
        self.assertTrue(txt.content.startswith(b'\xef\xbb\xbf'))
        self.assertIn(b'\r\n', txt.content)

        json_response = self.client.get('/api/videos/a/analysis/download?format=json')
        self.assertEqual(json_response.status_code, 200)
        downloaded = json_response.json()
        self.assertEqual(downloaded['schema_version'], 5)
        self.assertEqual(downloaded['analysis_id'], result['analysis_id'])
        self.assertNotIn('summary', downloaded)
        self.assertNotIn('tags', downloaded)
        self.assertTrue(downloaded['chapters'])
        self.assertEqual(set(downloaded['chapters'][0]),
                         {'id', 'title', 'subtitle', 'summary', 'start_ms', 'end_ms', 'owned_segment_ids', 'source_segment_ids'})

        body = self.client.get('/api/videos/a/analysis/download?format=zip')
        with zipfile.ZipFile(io.BytesIO(body.content)) as archive:
            names = archive.namelist()

            def member(suffix):
                return archive.read(next(name for name in names if name.endswith(suffix)))

            # 목차.txt·analysis.json·chapters.vtt·km101 '<이름>.json'·'<이름>.csv' (analysis_exports.export_files)
            self.assertEqual(len(names), 5)
            self.assertEqual(member('.csv')[:3], b'\xef\xbb\xbf')
            data = json.loads(member('.analysis.json'))
            self.assertEqual(data['schema_version'], 5)
            self.assertEqual(data, downloaded)
            compat = json.loads(archive.read(next(name for name in names if name.endswith('.json')
                                                  and not name.endswith('.analysis.json'))).decode('utf-8-sig'))
            self.assertEqual(len(compat['local']), 1)
            vtt = member('.vtt').decode()
            self.assertEqual(data['analysis_id'], result['analysis_id'])
            self.assertIn('00:00:02.000 --> 00:00:50.000', vtt)

    def test_garbage_model_output_still_yields_one_fully_owned_chapter(self):
        """스키마와 다른 응답이 와도 anchor 가 없으면 자막 전체를 소유한 목차 하나와 대체 제목으로 완료된다."""
        self.manager.model.generate = lambda *args: {'chapters': [
            {'end_index': 1, 'title': '작업', 'summary': '원문', 'source_indices': [1]}]}
        status = self.generate()
        chapters = status['result']['chapters']
        self.assertEqual(len(chapters), 1)
        self.assertEqual(chapters[0]['title'], '작업 전 장비를 점검합니다')
        self.assertEqual(chapters[0]['owned_segment_ids'], [row['id'] for row in self.store.result('a')['segments']])

    def test_cancel_running_work(self):
        """실행 중 취소하면 모델의 check() 에서 멈추고 cancelled 가 된다."""
        entered = threading.Event()
        release = threading.Event()

        def blocked(prompt, schema, check):
            entered.set()
            while not release.wait(.01):
                check()
            check()

        self.manager.model.generate = blocked
        self.client.post('/api/videos/a/analysis', headers=self.headers)
        self.assertTrue(entered.wait(3))
        self.client.post('/api/videos/a/analysis/cancel', headers=self.headers)
        release.set()
        self.client.app.state.worker.queue.join()
        self.assertEqual(self.manager.status('a')['status'], 'cancelled')

    def test_missing_video_and_safe_names(self):
        """없는 영상은 404, Windows 예약 이름·경로 구분자는 안전한 파일 이름으로 바꾼다."""
        self.assertEqual(self.client.get('/api/videos/missing/analysis').status_code, 404)
        self.assertEqual(safe_stem('CON.mp4'), '영상')
        self.assertNotIn('/', safe_stem('../unsafe/name.mp4'))

    def test_batch_analysis_zip_uses_per_video_folders_and_manifest(self):
        """같은 이름 영상 두 개의 묶음 ZIP 은 001_·002_ 폴더, manifest, km101·CSV 각 두 개로 11개 항목이다."""
        self.make('b', name='교육.mp4')
        # 두 번째 합성 영상을 같은 묶음으로 옮겨 이름 충돌을 일으킨다.
        self.move_into_batch('b')
        self.generate('a')
        self.generate('b')
        path = f'/api/batches/{self.batch_id}'
        plan = self.client.get(path + '/download-plan?format=analysis').json()
        self.assertEqual(plan['available'], 2, plan)
        response = self.client.post(path + '/downloads', headers=self.headers, json={
            'format': 'analysis', 'encoding': 'utf-8', 'plan_key': plan['plan_key'], 'allow_partial': False})
        self.assertEqual(response.status_code, 200, response.text)
        download_id = response.json()['id']
        self.client.app.state.batch_downloads.queue.join()
        status = self.client.get('/api/batch-downloads/' + download_id).json()
        self.assertEqual(status['state'], 'ready', status)
        content = self.client.get('/api/batch-downloads/' + download_id + '/file')
        with zipfile.ZipFile(io.BytesIO(content.content)) as archive:
            names = archive.namelist()
            manifest = json.loads(archive.read('manifest.json'))
            self.assertEqual(len(manifest['videos']), 2)
            self.assertEqual(len(names), 11)   # manifest.json 1 + 영상 2개 × export_files 5개
            self.assertEqual(len([name for name in names if '/' in name and name.endswith('.csv')]), 2)   # 영상마다 CSV 하나, 합친 CSV 없음
            self.assertTrue(any(name.startswith('001_') for name in names))
            self.assertTrue(any(name.startswith('002_') for name in names))
            self.assertEqual(len([name for name in names if '/' in name and name.endswith('.json')
                                  and not name.endswith('.analysis.json')]), 2)   # 영상마다 '<이름>.json'(km101)

    def test_csv_and_screen_table_come_from_the_same_rows(self):
        """화면 표(format=table)와 CSV 내려받기가 같은 행이고, 파일 이름은 '<영상 이름>.csv' 다."""
        result = self.generate()['result']
        table = self.client.get('/api/videos/a/analysis/download?format=table').json()
        self.assertEqual(table['rows'][0][0], '전체')
        self.assertEqual(len(table['rows']), len(result['chapters']) + 1)
        self.assertEqual(table['rows'][1][3], result['chapters'][0]['title'])
        response = self.client.get('/api/videos/a/analysis/download?format=csv')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers['content-type'].startswith('text/csv'))
        filename = unquote(response.headers['content-disposition'].split("''", 1)[1])
        self.assertTrue(filename.endswith('.csv'), filename)
        rows = list(csv.reader(io.StringIO(response.content.decode('utf-8-sig'), newline='')))
        self.assertEqual(rows, [table['columns']] + table['rows'])

    def test_km101_download_uses_immutable_source_in_reference_format(self):
        """km101 다운로드는 BOM 과 들여쓰기 4(reference 파일 형식), 요약 전이면 빈 요약·태그, 교정 대본 비어 있음, 제목은 결과와 같다."""
        result = self.generate()['result']
        response = self.client.get('/api/videos/a/analysis/download?format=km101')
        self.assertEqual(response.status_code, 200)
        filename = unquote(response.headers['content-disposition'].split("''", 1)[1])
        self.assertTrue(filename.endswith('.json') and not filename.endswith('.analysis.json'), filename)
        self.assertNotIn('km101', filename)
        self.assertTrue(response.content.startswith(b'\xef\xbb\xbf'))
        self.assertIn(b'\n    "local"', response.content)
        value = json.loads(response.content.decode('utf-8-sig'))
        local = value['local'][0]
        self.assertEqual(value['summary_all_text'], '')
        self.assertEqual(value['tag_all_text'], [])
        self.assertEqual(local['summary'], '')
        self.assertEqual(local['timestamp_script_correction'], '')
        self.assertEqual(local['contents_text'][0]['main_title'], result['chapters'][0]['title'])
        self.assertEqual(local['timeline_text'][0]['timeline_start'], '00:00:02')
        json_download = self.client.get('/api/videos/a/analysis/download?format=json').json()
        self.assertEqual(json_download['schema_version'], 5)

    def test_old_schema_result_is_hidden_as_stale_and_regenerates_v5(self):
        """v1~v4 목차는 더 읽지 않는다. 옛 결과는 '갱신 필요'로 보이고 다시 생성하면 v5가 된다."""
        result = self.generate()['result']
        legacy = {**result, 'schema_version': 4}
        with self.store.connection() as db:
            # 실제 옛 결과처럼 파이프라인 이름과 설정 지문도 옛 값으로 바꾼다.
            db.execute(
                "UPDATE analysis_runs SET result=?,"
                "pipeline='harrier270m-qwen35-titles-whole-summary-v3-1',config_fingerprint='old' WHERE id=?",
                (json.dumps(legacy), result['analysis_id']))
            db.execute("UPDATE analysis_requests SET config_fingerprint='old' WHERE job_id='a'")
        status = self.manager.status('a')
        self.assertFalse(status['available'])
        self.assertEqual(status['status'], 'stale')
        self.assertIsNone(status['result'])
        self.assertEqual(status['freshness'], 'stale')
        self.assertEqual(self.client.get('/api/videos/a/analysis/download?format=json').status_code, 409)
        self.assertEqual(self.generate()['result']['schema_version'], 5)

    def test_partial_batch_reports_analysis_exclusion_and_plan_change(self):
        """목차 없는 영상은 계획에서 제외로 세고, 계획 뒤 상태가 바뀌면 다운로드 요청은 409 다."""
        self.make('b')
        self.move_into_batch('b')
        self.manager.cancel('b')
        self.generate('a')
        path = f'/api/batches/{self.batch_id}'
        plan = self.client.get(path + '/download-plan?format=analysis').json()
        self.assertEqual(plan['available'], 1)
        self.assertEqual(plan['excluded_count'], 1)
        self.generate('b')
        response = self.client.post(path + '/downloads', headers=self.headers, json={
            'format': 'analysis', 'encoding': 'utf-8', 'plan_key': plan['plan_key'], 'allow_partial': True})
        self.assertEqual(response.status_code, 409)

    def test_checkpoint_reuses_signal_after_chapter_failure(self):
        """목차 단계 일시 실패 뒤 체크포인트에는 창 신호만 있고, 재시도는 임베딩 없이 같은 프롬프트로 시작한다."""
        self.manager.cancel('a')
        source = self.settings.root / 'long.mp4'
        source.write_bytes(b'fixture')
        batch_id = self.store.register([dict(
            id='long', name='long.mp4', relative_path='long.mp4', path=source, digest='c' * 64, duration=120)])
        self.store.start(batch_id, 'turbo')
        self.store.complete('long', [
            # 20초 간격 6줄, 줄마다 같은 문장 150번 + 고유 항목으로 길고 서로 다른 자막을 만든다.
            # 120초·단어 10개 초과라 창 신호(임베딩)를 실제로 계산해 체크포인트에 signal 이 생긴다.
            dict(start=i * 20, end=i * 20 + 15, text='점검 내용을 확인합니다. ' * 150 + f'고유 항목 {i} 확인.')
            for i in range(6)
        ])
        self.store.finish_batch(batch_id)

        original = self.manager.model.generate
        attempts = []

        def fail_once(prompt, schema, check):
            # 첫 모델 호출만 503 으로 실패시키고, 이후에는 원래 가짜 응답을 돌려준다. 프롬프트는 모두 기록한다.
            attempts.append(prompt)
            if len(attempts) == 1:
                raise DomainError('synthetic temporary failure', 503)
            return original(prompt, schema, check)

        self.manager.model.generate = fail_once
        self.request_and_wait('long')
        self.assertEqual(self.manager.status('long')['status'], 'failed')
        with self.store.connection() as db:
            saved = json.loads(db.execute("SELECT checkpoint FROM analysis_runs WHERE job_id='long'").fetchone()[0])
        self.assertNotIn('chapters', saved, self.manager.status('long'))
        self.assertIn('signal', saved)

        calls_before = len(attempts)
        embeddings_before = self.manager.model.embedding.calls
        result = self.generate('long')['result']
        owned = [segment_id for chapter in result['chapters'] for segment_id in chapter['owned_segment_ids']]
        self.assertEqual(owned, [row['id'] for row in self.store.result('long')['segments']])
        self.assertEqual(attempts[calls_before], attempts[0])
        self.assertEqual(self.manager.model.embedding.calls, embeddings_before)

    def test_missing_resources_does_not_change_subtitle_state(self):
        """모델 자원이 없으면 waiting_resource 로 응답하고 영상 상태는 completed 그대로다."""
        self.manager.model.readiness = lambda: {'available': False, 'reason': 'fixture unavailable'}
        response = self.client.post('/api/videos/a/analysis', headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['phase'], 'waiting_resource')
        self.assertEqual(self.store.job('a')['state'], 'completed')

    def test_deleted_video_cascades_analysis_records(self):
        """초기화 intent 아래에서 영상을 지우면 analysis_runs 도 함께 지워진다."""
        self.generate()
        with self.store.connection() as db:
            # 작업 초기화(reset_jobs)와 같은 조건을 만든다. reset intent 가 없으면 영상 삭제 트리거가 막는다.
            db.execute("INSERT INTO reset_intents(batch_id,state,content) VALUES (?,'deleting','{}')",
                       (self.batch_id,))
            for table in ('recognition_originals', 'segments', 'revisions'):
                db.execute(f"DELETE FROM {table} WHERE job_id='a'")
            db.execute("DELETE FROM jobs WHERE id='a'")
            self.assertEqual(db.execute('SELECT count(*) FROM analysis_runs').fetchone()[0], 0)

    def test_automatic_analysis_runs_per_video_on_same_thread(self):
        """묶음 시작 시 영상마다 STT → 목차(PLAN·LABEL) 순서이며 모두 같은 스레드에서 돈다."""
        events = []

        class ASR:
            """Faster Whisper 대역: 2초짜리 문장 하나를 돌려준다."""

            def transcribe(self, *args, **kwargs):
                events.append(('asr', threading.get_ident()))
                segment = SimpleNamespace(start=0, end=2, text='작업 내용을 확인합니다.', words=None)
                return iter([segment]), SimpleNamespace(duration=60)

        class Text(Model):
            """모델 호출이 일어난 스레드를 기록하는 목차 모델."""

            def generate(self, *args):
                events.append(('analysis', threading.get_ident()))
                return super().generate(*args)

        with tempfile.TemporaryDirectory() as folder:
            settings = Settings(root=Path(folder))
            with TestClient(create_app(settings, model_factory=lambda _: ASR(), analysis_factory=Text)) as client:
                store = client.app.state.store
                source = Path(folder) / 'fixture.wav'
                with wave.open(str(source), 'wb') as wav:
                    wav.setnchannels(1)
                    wav.setsampwidth(2)
                    wav.setframerate(16000)
                    wav.writeframes(b'\0\0' * 16000)  # 1초 무음
                batch_id = store.register([
                    dict(id=job_id, name=job_id + '.mp4', relative_path=job_id + '.mp4',
                         path=source, digest=job_id * 64, duration=60)
                    for job_id in ('a', 'b')
                ])
                headers = {'X-Workspace-Token': client.get('/api/config').json()['token']}
                response = client.post(f'/api/batches/{batch_id}/start', headers=headers, json={})
                self.assertEqual(response.status_code, 200, response.text)
                client.app.state.worker.queue.join()
                # 영상마다 STT 1번, 목차 모델 2번(PLAN·LABEL). 영상 a 가 모두 끝난 뒤 b 가 시작한다.
                self.assertEqual([kind for kind, _ in events], ['asr', 'analysis', 'analysis'] * 2)
                self.assertEqual(len({thread for _, thread in events}), 1)
                self.assertTrue(client.app.state.analyses.status('a')['available'])
                self.assertTrue(client.app.state.analyses.status('b')['available'])


if __name__ == '__main__':
    unittest.main()
