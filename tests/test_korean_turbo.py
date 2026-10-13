"""Focused model routing/provenance checks without real inference."""
import json
import os
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend.app.config import ROOT, Settings, MODEL_REPOS, LEGACY_MODEL_REPOS, TURBO_DIRECTORY, KOREAN_TURBO_REPO
from backend.app.main import create_app
from backend.app.store import Store, DomainError
from backend.app.worker import Worker


@unittest.skipUnless(MODEL_REPOS['turbo'] == KOREAN_TURBO_REPO, 'Historical Korean-default profile; ordinary Turbo is restored.')
class KoreanTurboTests(unittest.TestCase):
    def setUp(self):
        self.root=ROOT/'test_runs'/('korean-routing-'+uuid.uuid4().hex[:10])
        self.root.mkdir(parents=True)
        self.settings=Settings(root=self.root)

    def register(self,store):
        return store.register([{'id':'sample','name':'sample.mp4','relative_path':'sample.mp4',
            'path':self.root/'unused.mp4','duration':1,'digest':'fixture'}])

    def bundle(self,folder):
        folder.mkdir(parents=True)
        for name in ['model.bin','config.json','tokenizer.json','tokenizer_config.json','preprocessor_config.json','vocabulary.json']:
            (folder/name).write_text('{}',encoding='utf-8')

    def test_default_paths_and_other_repo_mappings(self):
        self.assertEqual(Settings().model_path('turbo'),ROOT/'models'/TURBO_DIRECTORY)
        for name in ['small','medium','large-v3']:
            self.assertEqual(MODEL_REPOS[name],LEGACY_MODEL_REPOS[name])
            self.assertEqual(Settings().model_path(name),Settings().model_path(name,LEGACY_MODEL_REPOS[name]))
        old=Settings().model_path('turbo',LEGACY_MODEL_REPOS['turbo'])
        self.assertIsNotNone(old)
        self.assertNotEqual(old,Settings().model_path('turbo'))

    def test_missing_override_never_falls_back_to_existing_turbo(self):
        with patch.dict(os.environ,{'SUBTITLE_MODEL_TURBO':str(self.root/'missing')}):
            self.assertIsNone(self.settings.model_path('turbo'))
            with TestClient(create_app(self.settings)) as client:
                bid=self.register(client.app.state.store)
                token=client.get('/api/config').json()['token']
                response=client.post(f'/api/batches/{bid}/start',headers={'X-Workspace-Token':token},json={'model':'turbo'})
                self.assertEqual(response.status_code,409)
                self.assertIn(MODEL_REPOS['turbo'],response.json()['detail'])
                self.assertEqual(client.app.state.store.job('sample')['state'],'waiting')

    def test_incomplete_bundle_and_relative_override(self):
        folder=self.root/'models'/TURBO_DIRECTORY
        self.bundle(folder)
        relative=folder.relative_to(ROOT)
        with patch.dict(os.environ,{'SUBTITLE_MODEL_TURBO':str(relative)}):
            self.assertEqual(self.settings.model_path('turbo'),folder)
            (folder/'preprocessor_config.json').write_text('',encoding='utf-8')
            self.assertIsNone(self.settings.model_path('turbo'))

    def test_historical_identity_new_identity_and_no_schema_migration(self):
        store=Store(self.settings.data/'workspace.sqlite3')
        bid=self.register(store)
        store.start(bid,'turbo')
        self.assertEqual(store.job('sample')['model_repo'],LEGACY_MODEL_REPOS['turbo'])
        store.update_job('sample',state='failed')
        store.finish_batch(bid)
        before=store.result('sample')
        new_bid=store.register([{'id':'new','name':'new.mp4','relative_path':'new.mp4',
            'path':self.root/'unused2.mp4','duration':1,'digest':'new'}])
        store.start(new_bid,'turbo',model_identity=self.settings.model_identity('turbo'))
        self.assertEqual(store.job('new')['model_repo'],MODEL_REPOS['turbo'])
        self.assertEqual(store.job('new')['model'],'turbo')
        with store.connection() as db:
            self.assertEqual(db.execute("SELECT model FROM jobs WHERE id='new'").fetchone()[0],MODEL_REPOS['turbo'])
            self.assertEqual(db.execute("SELECT model FROM jobs WHERE id='sample'").fetchone()[0],'turbo')
            self.assertNotIn('model_repo',[r['name'] for r in db.execute('PRAGMA table_info(jobs)')])
        self.assertEqual(store.result('sample'),before)
        metadata=self.settings.outputs/'model_metadata/new.json'
        valid=metadata.read_text(encoding='utf-8')
        metadata.write_text('null',encoding='utf-8')
        with self.assertRaises(DomainError):store.job('new')
        metadata.write_text(valid,encoding='utf-8')
        # Losing optional revision sidecars must not make a new job use the old model.
        (self.settings.outputs/'model_metadata/new.json').rename(self.settings.outputs/'model_metadata/new-detached.json')
        self.assertEqual(store.job('new')['model_repo'],MODEL_REPOS['turbo'])

    def test_worker_exact_path_cpu_int8_offline_and_cache_identity(self):
        worker=Worker(Store(self.settings.data/'workspace.sqlite3'),self.settings)
        with patch('faster_whisper.WhisperModel') as constructor:
            worker.load_model('turbo')
            self.assertEqual(Path(constructor.call_args.args[0]),ROOT/'models'/TURBO_DIRECTORY)
            self.assertEqual(constructor.call_args.kwargs['device'],'cpu')
            self.assertEqual(constructor.call_args.kwargs['compute_type'],'int8')
            self.assertTrue(constructor.call_args.kwargs['local_files_only'])
            worker.load_model('turbo')
            self.assertEqual(constructor.call_count,1)
            worker.load_model('turbo',LEGACY_MODEL_REPOS['turbo'])
            self.assertEqual(constructor.call_count,2)
            self.assertNotEqual(Path(constructor.call_args.args[0]),ROOT/'models'/TURBO_DIRECTORY)
            worker.load_model('turbo')
            self.assertEqual(constructor.call_count,3)
            for name in ['small','medium','large-v3']:
                worker.load_model(name)
                self.assertEqual(Path(constructor.call_args.args[0]),Settings().model_path(name))

    def test_failed_loading_is_explicit_and_never_substitutes(self):
        store=Store(self.settings.data/'workspace.sqlite3')
        bid=self.register(store)
        store.start(bid,'turbo',model_identity=self.settings.model_identity('turbo'))
        worker=Worker(store,self.settings)
        with patch('faster_whisper.WhisperModel',side_effect=RuntimeError('controlled load failure')) as constructor:
            worker.batch(bid)
            self.assertEqual(constructor.call_count,1)
        job=store.job('sample')
        self.assertEqual(job['state'],'failed')
        self.assertIn(MODEL_REPOS['turbo'],job['error'])
        self.assertIn('대체하지 않습니다',job['error'])

    def test_api_button_description_and_worker_transcription_task(self):
        calls=[]
        class Model:
            def transcribe(self,path,**kwargs):
                calls.append(kwargs)
                return iter([SimpleNamespace(start=.1,end=.9,text='한국어 자막')]),SimpleNamespace(duration=1)
        with TestClient(create_app(self.settings,model_factory=lambda _:Model())) as client:
            config=client.get('/api/config').json()
            self.assertEqual([m['label'] for m in config['models']],['Small','Medium','Large','Turbo'])
            self.assertEqual(config['models'][-1]['repo_id'],MODEL_REPOS['turbo'])
            self.assertIn('한국어 특화',config['models'][-1]['description'])
            bid=self.register(client.app.state.store)
            client.post(f'/api/batches/{bid}/start',headers={'X-Workspace-Token':config['token']},json={'model':'turbo'})
            client.app.state.worker.queue.join()
            job=client.get('/api/videos/sample/subtitles').json()['job']
            self.assertEqual(job['state'],'completed')
            self.assertEqual(job['model_repo'],MODEL_REPOS['turbo'])
            self.assertEqual(calls[0]['language'],'ko')
            self.assertEqual(calls[0]['task'],'transcribe')


if __name__=='__main__':unittest.main()
