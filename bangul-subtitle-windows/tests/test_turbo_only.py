"""test_turbo_only.py - 새 작업에서 쓸 수 있는 음성 인식 모델이 Cohere Transcribe(cohere)·OpenAI Whisper(turbo) 둘뿐인지 고정한다.

요구사항 R-02: 기본 모델은 Cohere Transcribe 이고, 지원을 끝낸 모델
(small, medium, qwen3-asr, komix-medium, large-v3)은 API·Worker 어디에서도 새 추론에 쓸 수 없어야 한다.
가짜 객체: model_factory 는 None 을 돌려준다(가중치를 읽지 않음). 작업 공간은 임시 폴더다.
실행(bangul-subtitle-windows 에서): .venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_turbo_only.py"
  전체 검사는 scripts/test.ps1.
"""
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.errors import DomainError
from backend.app.api_models import StartBody
from backend.app.main import create_app

# 예전에 고를 수 있었으나 지원을 끝낸 모델 id. 다시 받아들이는 경로가 생기면 이 테스트가 실패한다.
RETIRED_MODELS = ('small', 'medium', 'komix-medium', 'qwen3-asr', 'large-v3')


class TurboOnlyTests(unittest.TestCase):
    """StartBody 기본값, Settings.model_path, /api/config 모델 목록, 시작 API, Worker.load_model 이 같은 모델 집합을 쓰는지 본다."""

    def test_default_model_is_cohere(self):
        """시작 요청에 모델을 적지 않으면 Cohere Transcribe(cohere)로 인식한다."""
        self.assertEqual(StartBody().model, 'cohere')

    def test_retired_models_have_no_path_and_are_rejected(self):
        """지원을 끝낸 모델은 가중치 경로가 없고, 시작 API 는 422, Worker.load_model 은 DomainError 로 거부하며 화면 목록에도 없다."""
        with tempfile.TemporaryDirectory() as temp:
            settings = Settings(root=Path(temp))
            for model in RETIRED_MODELS:
                self.assertIsNone(settings.model_path(model))
            with TestClient(create_app(settings, model_factory=lambda _: None)) as client:
                config = client.get('/api/config').json()
                self.assertEqual([model['id'] for model in config['models']], ['cohere', 'turbo'])
                self.assertEqual([model['label'] for model in config['models']], ['Cohere Transcribe', 'OpenAI Whisper'])
                self.assertEqual(config['default_model'], 'cohere')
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
