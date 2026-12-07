"""
test_analysis_default.py - 기본 텍스트 모델 선택·자동 설치 일치·저장된 옛 결과와의 호환 계약.

무엇을 고정하나:
  1. 자동 설치(prepare_analysis.prepare)가 받는 모델 파일·해시·리비전이 기본 사양(DEFAULT_SPEC)과 같고,
     실행 bat 가 `prepare_analysis.py --check` 로 그것을 확인한다(R-15 자동 설치 경로).
  2. 생성 요청의 샘플링 값은 선택된 사양 그대로다.
  3. 샘플링만 다른 옛 사양으로 만든 결과는 지우지 않고 그대로 두며 '갱신 필요(stale)'로 보인다.
     새 요청은 공용 4B 사양으로 analysis_revision 을 하나 올려 만든다.
  4. 옛 사양의 pending 요청은 자동 실행하지 않고(CONFIG_CHANGED) 사용자가 다시 요청해야 한다.
왜: 모델·설정을 바꾸는 배포 뒤에도 사용자 결과가 사라지거나 옛 설정으로 몰래 다시 돌면 안 된다.

가짜 객체:
  prepare_analysis.fetch·ZipFile·prepare_embedding 을 patch 로 막아 네트워크·압축 해제 없이 설치 흐름만 본다.
  Harrier 재다운로드 검사는 sys.modules 의 huggingface_hub 를 hf_hub_download 대역으로 바꾼다.
  test_analysis_model.FakeModel(HTTP 응답 대역), test_analysis_requests.TextModel·Worker 를 쓴다.
  start_windows.bat 를 텍스트로 읽어 `prepare_analysis.py --check` 호출이 있는지 본다(그 bat 의 문구를 바꾸면 실패한다).
실행(bangul-subtitle-windows 에서 .venv 의 Python 으로):
  python -B -m unittest discover -s tests -p "test_analysis_default.py"   또는 전체 검사 scripts/test.ps1
"""
# 표준 라이브러리: hashlib - 가짜 Harrier 파일 해시, sys - huggingface_hub 모듈 바꿔 끼우기,
# replace - 샘플링만 다른 옛 사양 만들기, tempfile - 임시 설치 폴더·DB
import hashlib
import json
import sys
from dataclasses import replace
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import prepare_analysis   # 검사 대상: 텍스트 모델·Harrier 자동 설치 스크립트(앱 폴더 최상위)
from backend.app.analysis_service import Analyses   # 목차 요청·실행 관리(옛 결과 보존 검사)
from backend.app.analysis_model import LlamaTextModel   # 실제 llama.cpp 모델 래퍼(객체만 만들고 서버는 띄우지 않는다)
from backend.app.analysis_model_spec import DEFAULT_SPEC   # 기본 텍스트 모델 사양(파일·해시·리비전·샘플링)
from backend.app.store import Store
import test_analysis_model as model_fixture   # FakeModel·SCHEMA: HTTP 없이 요청 본문을 기록하는 모델
import test_analysis_requests as request_fixture   # TextModel·Worker 대역


class AnalysisDefaultTests(unittest.TestCase):
    """기본 사양과 자동 설치·실행 bat 의 일치, 샘플링 값 전달, 사양 변경 뒤 옛 결과·요청 처리를 본다."""

    def test_automatic_preparation_matches_default_model_and_launcher(self):
        """설치 스크립트가 기록한 resource.json 이 기본 사양과 같고, 실행 bat 가 설치 확인을 부른다."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'models/text-analysis').mkdir(parents=True)
            with patch.object(prepare_analysis, 'ROOT', root), \
                    patch.object(prepare_analysis, 'fetch') as fetch, \
                    patch.object(prepare_analysis.zipfile, 'ZipFile'), \
                    patch.object(prepare_analysis, 'prepare_embedding'):
                prepare_analysis.prepare()
            resource = json.loads((root / 'models/text-analysis/resource.json').read_text())
            self.assertEqual(resource['model_file'], DEFAULT_SPEC.filename)
            self.assertEqual(resource['model_sha256'], DEFAULT_SPEC.sha256)
            self.assertEqual(resource['base_model'], 'Qwen/Qwen3.5-4B')
            urls = [call.args[0] for call in fetch.call_args_list]
            self.assertTrue(any(DEFAULT_SPEC.revision in url for url in urls))
            self.assertFalse((root / 'models/text-analysis/resource-summary.json').exists())

        project_root = Path(__file__).resolve().parents[1]
        launcher = (project_root / 'start_windows.bat').read_text(encoding='utf-8')
        self.assertIn('prepare_analysis.py --check', launcher)
        model = LlamaTextModel(SimpleNamespace(cpu_threads=2))
        self.assertEqual(model.identity, DEFAULT_SPEC.identity)
        self.assertEqual(model.model.name, resource['model_file'])

    def test_check_reports_configuration_errors_as_exit_code_2(self):
        """--check 도중 예외는 '받아야 함'(1)이 아니라 '설정 오류'(2)다. bat 는 2 면 받지 않고 멈춘다."""
        with patch('backend.app.analysis_model.LlamaTextModel', side_effect=ValueError('bad env')),                 patch('sys.stderr'):
            self.assertEqual(prepare_analysis.check(DEFAULT_SPEC.spec_id), 2)

    def test_corrupted_harrier_file_is_downloaded_again(self):
        """해시가 틀린 Harrier 파일은 force_download 로 다시 받는다(캐시 파일을 그대로 돌려받으면 영원히 실패)."""
        def download(repo, name, *, revision, local_dir, force_download=False):
            # hf_hub_download 대역: 파일이 이미 있으면 force_download 없이는 깨진 캐시를 그대로 돌려준다.
            target = Path(local_dir) / name
            if force_download or not target.exists():
                target.write_bytes(b'good')
            return str(target)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'models/harrier').mkdir(parents=True)
            (root / 'models/harrier/model.bin').write_bytes(b'broken')
            with patch.object(prepare_analysis, 'ROOT', root),                     patch.object(prepare_analysis, 'HARRIER_HASHES', {'model.bin': hashlib.sha256(b'good').hexdigest()}),                     patch.dict(sys.modules, huggingface_hub=SimpleNamespace(hf_hub_download=download)):
                prepare_analysis.prepare_embedding()
            self.assertEqual((root / 'models/harrier/model.bin').read_bytes(), b'good')

    def test_generation_uses_the_selected_profile_sampling(self):
        """추론 요청 본문의 temperature·top_p·top_k·presence_penalty 가 사양 값과 같다."""
        for spec in (DEFAULT_SPEC,):   # 지금 사양은 하나뿐이다. 사양이 늘면 이 튜플에 더한다
            with self.subTest(profile=spec.spec_id):
                model = model_fixture.FakeModel(SimpleNamespace(cpu_threads=2), spec=spec)
                model.generate('합성 자막', model_fixture.SCHEMA, lambda: None)
                body = model.requests[-1][1]
                self.assertEqual(body['temperature'], spec.temperature)
                self.assertEqual(body['top_p'], spec.top_p)
                self.assertEqual(body.get('top_k'), spec.top_k)
                self.assertEqual(body.get('presence_penalty'), spec.presence_penalty)
                self.assertFalse(body['chat_template_kwargs']['enable_thinking'])

    def setup_store(self):
        """옛 사양으로 만든 Analyses 와 STT 가 끝난 영상 하나가 있는 저장소를 만든다.

        반환: (store, manager(spec) 생성 함수, 옛 사양 Analyses, 그 Worker 대역)
        """
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        store = Store(Path(temp.name) / 'workspace.sqlite3')
        settings = SimpleNamespace(cpu_threads=2)

        def manager(spec):
            # 주어진 사양으로 지문·identity 를 맞춘 TextModel 을 쓰는 Analyses(앱 재시작 흉내)와 그 Worker 대역.
            def factory(settings):
                model = request_fixture.TextModel(settings)
                model.spec = spec
                model.identity = spec.identity
                model.fingerprint = spec.fingerprint(2)
                return model
            worker = request_fixture.Worker()
            return Analyses(store, settings, worker, factory), worker

        # 설정이 바뀐 상황을 만들기 위해, 지금 기본 프로필에서 샘플링만 다른 옛 프로필을 쓴다.
        old, worker = manager(replace(DEFAULT_SPEC, top_k=None, presence_penalty=None))
        batch_id = store.register([dict(
            id='a', name='합성.mp4', relative_path='합성.mp4',
            path=Path(temp.name) / 'unused.mp4', digest='a' * 64, duration=30)])
        store.start(batch_id, 'turbo')
        store.complete('a', [
            dict(start=0, end=10, text='작업 전 장비를 점검한다.'),
            dict(start=15, end=25, text='이상 시 작업하지 않는다.'),
        ])
        store.finish_batch(batch_id)
        return store, manager, old, worker

    def test_old_title_result_is_preserved_and_new_request_uses_shared_4b(self):
        """옛 결과 행은 한 글자도 바뀌지 않고, 새 결과는 새 지문·다음 revision 으로 생긴다."""
        store, manager, old, worker = self.setup_store()
        old.recover()
        old.execute(worker.ids[0])
        self.assertTrue(old.status('a')['available'])
        with store.connection() as db:
            saved = dict(db.execute('SELECT * FROM analysis_runs').fetchone())

        active, new_worker = manager(DEFAULT_SPEC)
        status = active.status('a')
        self.assertEqual(status['freshness'], 'stale')
        self.assertFalse(status['available'])
        active.request('a')
        active.execute(new_worker.ids[0])
        self.assertTrue(active.status('a')['available'])
        with store.connection() as db:
            previous = dict(db.execute('SELECT * FROM analysis_runs WHERE id=?', (saved['id'],)).fetchone())
            current = dict(db.execute(
                'SELECT * FROM analysis_runs ORDER BY analysis_revision DESC LIMIT 1').fetchone())
        self.assertEqual(previous, saved)
        self.assertEqual(json.loads(current['identity']), DEFAULT_SPEC.identity)
        self.assertNotEqual(current['config_fingerprint'], saved['config_fingerprint'])
        self.assertEqual(current['analysis_revision'], saved['analysis_revision'] + 1)
        self.assertEqual(store.job('a')['model'], 'turbo')

    def test_old_pending_request_requires_explicit_refresh(self):
        """옛 사양의 pending 요청은 CONFIG_CHANGED 로 막히고, 사용자가 다시 요청하면 취소 후 새로 만든다."""
        store, manager, _, _ = self.setup_store()
        active, new_worker = manager(DEFAULT_SPEC)
        active.recover()
        self.assertEqual(new_worker.ids, [])
        with store.connection() as db:
            previous = dict(db.execute('SELECT * FROM analysis_requests').fetchone())
        self.assertEqual(previous['blocked_reason'], 'CONFIG_CHANGED')
        active.request('a')
        with store.connection() as db:
            state = db.execute('SELECT state FROM analysis_requests WHERE id=?',
                               (previous['id'],)).fetchone()['state']
        self.assertEqual(state, 'cancelled')
        self.assertEqual(len(new_worker.ids), 1)
        self.assertEqual(store.job('a')['state'], 'completed')


if __name__ == '__main__':
    unittest.main()
