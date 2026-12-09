"""실행기(run_windows)의 CPU 스레드 설정과 불러온 모델의 CPU 진단값을 고정한다. 실제 추론은 하지 않는다.

- 실행기와 서버가 같은 논리 CPU 수를 쓰고, 운영자가 SUBTITLE_CPU_THREADS 로 준 값은 실행기가 덮어쓰지 않는다.
- CPU 수를 알 수 없어도 스레드 1개로 시작한다.
- 운영자가 정한 모델 경로(SUBTITLE_MODEL_*)와 허용 호스트(SUBTITLE_ALLOWED_HOSTS)도 실행기가 덮어쓰지 않는다.
  허용 호스트 기본값은 이 PC 주소(localhost·127.0.0.1·[::1])뿐이다.
- 설정 스레드 수(configured)와 이미 불러온 모델의 스레드 수(loaded)는 따로 보고하고,
  설정이 바뀌면 다음 load_model 에서 모델을 새로 만든다.
가짜 객체: model_factory 가 object() 를 모델 대역으로 돌려주고, run_windows 의 경로 상수와
사전 준비 함수는 임시 폴더로 바꾼다. 환경 변수는 patch.dict(os.environ, clear=True) 로 테스트마다 비운다.
대상: run_windows.configure_environment, backend/app/config.py 의 Settings, backend/app/worker.py 의 Worker.health·load_model.
실행(bangul-subtitle-windows 에서 .venv 의 Python 으로):
  python -B -m unittest discover -s tests -p "test_cpu_configuration.py"   또는 전체 검사 scripts/test.ps1
"""
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient   # fastapi - 실제 앱의 /api/config 호출

import run_windows   # 검사 대상: 실행기(앱 폴더 최상위). configure_environment 가 환경 변수를 채운다
from backend.app.config import Settings   # 환경 변수에서 기본값을 읽는 설정
from backend.app.main import create_app
from backend.app.worker import Worker   # 모델 캐시와 CPU 진단(health)


class CpuConfigurationTests(unittest.TestCase):
    """실행기 환경 설정과 Settings·Worker 진단이 CPU 스레드·모델 경로·허용 호스트를 일관되게 다루는지 본다."""

    def configure(self, root):
        """실행기의 환경 설정 단계만 임시 폴더에서 실행한다."""
        with patch.multiple(run_windows, ROOT=root, STATE=root / '.state',
                            WORKSPACE=root / 'workspace'):
            with patch.object(run_windows, 'prepare_term_dictionary', return_value=root / 'terms.csv'):
                run_windows.configure_environment()

    def test_launcher_and_server_agree_on_all_logical_cpus(self):
        """실행기가 채운 환경으로 만든 Settings 는 논리 CPU 수(16) 전부를 스레드로 쓴다."""
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            with patch('os.cpu_count', return_value=16):
                self.configure(Path(directory))
                self.assertEqual(Settings().cpu_threads, 16)

    def test_explicit_model_path_survives_launcher(self):
        """모델 없음 오류가 안내하는 SUBTITLE_MODEL_* 를 사용자가 정하면 실행기가 덮어쓰지 않는다."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.dict(os.environ, {'SUBTITLE_MODEL_TURBO': str(root / 'mine')}, clear=True):
                self.configure(root)
                self.assertEqual(os.environ['SUBTITLE_MODEL_TURBO'], str(root / 'mine'))
                self.assertEqual(os.environ['SUBTITLE_MODEL_COHERE'], str(root / 'models' / 'cohere'))

    def test_allowed_hosts_default_and_operator_override(self):
        """기본은 이 PC 주소만 허용하고, 역방향 프록시용으로 운영자가 준 값은 덮어쓰지 않는다."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.dict(os.environ, {}, clear=True):
                self.configure(root)
                self.assertEqual(Settings().allowed_hosts, ('localhost', '127.0.0.1', '[::1]'))
            with patch.dict(os.environ, {'SUBTITLE_ALLOWED_HOSTS': 'bangul.local,127.0.0.1'}, clear=True):
                self.configure(root)
                self.assertEqual(Settings().allowed_hosts, ('bangul.local', '127.0.0.1'))

    def test_explicit_operator_override_survives_launcher(self):
        """운영자가 SUBTITLE_CPU_THREADS=6 을 주면 실행기를 거쳐도 6 이다."""
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {'SUBTITLE_CPU_THREADS': '6'}, clear=True):
                with patch('os.cpu_count', return_value=16):
                    self.configure(Path(directory))
                    self.assertEqual(Settings().cpu_threads, 6)

    def test_unknown_cpu_count_still_starts_with_one_thread(self):
        """os.cpu_count() 가 None 이어도 스레드 1개로 시작한다."""
        with patch.dict(os.environ, {}, clear=True), patch('os.cpu_count', return_value=None):
            self.assertEqual(Settings().cpu_threads, 1)

    def test_loaded_thread_diagnostics_and_model_cache_follow_configuration(self):
        """설정 스레드가 바뀌면 진단은 설정값과 불러온 값을 따로 보이고, 다음 load_model 이 모델을 새로 만든다."""
        settings = SimpleNamespace(cpu_threads=8, model_path=lambda *args: None)
        created = []

        def factory(name):
            model = object()
            created.append(model)
            return model

        worker = Worker(None, settings, model_factory=factory)
        first = worker.load_model('turbo')
        self.assertEqual(worker.health()['cpu']['loaded_model_threads'], 8)
        settings.cpu_threads = 16
        # 설정만 바뀐 상태: 진단은 설정값 16, 불러온 모델은 아직 8.
        self.assertEqual(worker.health()['cpu']['configured_threads'], 16)
        self.assertEqual(worker.health()['cpu']['loaded_model_threads'], 8)
        self.assertIsNot(worker.load_model('turbo'), first)
        self.assertEqual(worker.health()['cpu']['loaded_model_threads'], 16)
        self.assertEqual(len(created), 2)

    def test_config_api_reports_configured_and_loaded_counts_separately(self):
        """/api/config 의 worker.cpu 는 모델을 올리기 전 loaded 가 None, 올린 뒤 설정 스레드 수다."""
        with tempfile.TemporaryDirectory() as directory:
            settings = Settings(root=Path(directory), cpu_threads=16)
            with TestClient(create_app(settings, model_factory=lambda name: object())) as client:
                cpu = client.get('/api/config').json()['worker']['cpu']
                self.assertEqual(cpu['configured_threads'], 16)
                self.assertIsNone(cpu['loaded_model_threads'])
                client.app.state.worker.load_model('turbo')
                self.assertEqual(client.get('/api/config').json()['worker']['cpu']['loaded_model_threads'], 16)
