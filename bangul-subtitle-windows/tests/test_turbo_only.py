import sys
import tempfile
from pathlib import Path
from fastapi.testclient import TestClient

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from backend.app.main import create_app, StartBody
from backend.app.config import Settings
from backend.app.worker import Worker
from backend.app.store import DomainError

assert StartBody().model=='turbo'
with tempfile.TemporaryDirectory() as temp:
    settings=Settings(root=Path(temp))
    assert settings.model_path('qwen3-asr') is None
    assert settings.model_path('komix-medium') is None
    with TestClient(create_app(settings,model_factory=lambda _:None)) as client:
        config=client.get('/api/config').json()
        assert [m['id'] for m in config['models']]==['small','medium','turbo']
        headers={'X-Workspace-Token':config['token']}
        for model in ('komix-medium','qwen3-asr','large-v3'):
            response=client.post('/api/batches/unused/start',headers=headers,json={'model':model})
            assert response.status_code==422,(model,response.text)
        assert 'id="models"' in client.get('/').text
        for model in ('komix-medium','qwen3-asr'):
            try:
                client.app.state.worker.load_model(model)
            except DomainError:
                pass
            else:
                raise AssertionError('Unsupported worker model allowed')
print('PASS: Turbo default, Small/Medium/Large config, legacy API/worker rejection, model UI restored')
