"""Launcher overrides and loaded-model CPU diagnostics; no real inference."""
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import run_windows
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.worker import Worker


class CpuConfigurationTests(unittest.TestCase):
    def configure(self, root):
        with patch.multiple(run_windows, ROOT=root, STATE=root / '.state',
                            WORKSPACE=root / 'workspace'):
            with patch.object(run_windows, 'prepare_term_dictionary', return_value=root / 'terms.csv'):
                run_windows.configure_environment()

    def test_launcher_and_server_agree_on_all_logical_cpus(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            with patch('os.cpu_count', return_value=16):
                self.configure(Path(directory))
                self.assertEqual(Settings().cpu_threads, 16)

    def test_explicit_operator_override_survives_launcher(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {'SUBTITLE_CPU_THREADS': '6'}, clear=True):
                with patch('os.cpu_count', return_value=16):
                    self.configure(Path(directory))
                    self.assertEqual(Settings().cpu_threads, 6)

    def test_unknown_cpu_count_still_starts_with_one_thread(self):
        with patch.dict(os.environ, {}, clear=True), patch('os.cpu_count', return_value=None):
            self.assertEqual(Settings().cpu_threads, 1)

    def test_loaded_thread_diagnostics_and_model_cache_follow_configuration(self):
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
        self.assertEqual(worker.health()['cpu']['configured_threads'], 16)
        self.assertEqual(worker.health()['cpu']['loaded_model_threads'], 8)
        self.assertIsNot(worker.load_model('turbo'), first)
        self.assertEqual(worker.health()['cpu']['loaded_model_threads'], 16)
        self.assertEqual(len(created), 2)

    def test_config_api_reports_configured_and_loaded_counts_separately(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Settings(root=Path(directory), cpu_threads=16)
            with TestClient(create_app(settings, model_factory=lambda name: object())) as client:
                cpu = client.get('/api/config').json()['worker']['cpu']
                self.assertEqual(cpu['configured_threads'], 16)
                self.assertIsNone(cpu['loaded_model_threads'])
                client.app.state.worker.load_model('turbo')
                self.assertEqual(client.get('/api/config').json()['worker']['cpu']['loaded_model_threads'], 16)
