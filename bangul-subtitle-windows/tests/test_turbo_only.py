"""test_turbo_only.py - 새 작업에서 쓸 수 있는 음성 인식 모델이 Small·Medium·Large(turbo) 셋뿐인지 고정한다.

요구사항 R-02: 기본 모델은 Large(=Faster Whisper Large-v3 Turbo)이고, 지원을 끝낸 모델
(qwen3-asr, komix-medium, large-v3)은 API·Worker 어디에서도 새 추론에 쓸 수 없어야 한다.
"""
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.errors import DomainError
from backend.app.api_models import StartBody
from backend.app.main import create_app

RETIRED_MODELS = ('komix-medium', 'qwen3-asr', 'large-v3')


class TurboOnlyTests(unittest.TestCase):
    def test_default_model_is_turbo(self):
        self.assertEqual(StartBody().model, 'turbo')

    def test_retired_models_have_no_path_and_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            settings = Settings(root=Path(temp))
            for model in RETIRED_MODELS:
                self.assertIsNone(settings.model_path(model))
            with TestClient(create_app(settings, model_factory=lambda _: None)) as client:
                config = client.get('/api/config').json()
                self.assertEqual([model['id'] for model in config['models']], ['small', 'medium', 'turbo'])
                headers = {'X-Workspace-Token': config['token']}
                for model in RETIRED_MODELS:
                    # StartBody 의 Literal 검사가 422 로 거부한다.
                    response = client.post('/api/batches/unused/start', headers=headers, json={'model': model})
                    self.assertEqual(response.status_code, 422, (model, response.text))
                    with self.assertRaises(DomainError):
                        client.app.state.worker.load_model(model)
                self.assertIn('id="models"', client.get('/').text)


if __name__ == '__main__':
    unittest.main()
