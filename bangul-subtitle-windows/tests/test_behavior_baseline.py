"""Observed b69106b contracts; fixtures are synthetic and contain no user data."""
import base64
import json
import pickle
from pathlib import Path
import tempfile
import unittest

from backend.app.store import Store, DomainError, export_text, preview_labels, timed_cues
from backend.app.config import Settings, MODEL_REPOS
from backend.app.download_names import download_filename
from backend.app.analysis_exports import safe_stem
from backend.app.batch_download import archive_names
from backend.app.main import create_app, StartBody, SaveBody
from backend.app.worker import Worker

FIXTURE=json.loads((Path(__file__).parent/'fixtures/behavior_baseline.json').read_text(encoding='utf-8'))

class OutputBaselineTests(unittest.TestCase):
    def test_subtitle_bytes_and_preview_labels(self):
        for case in FIXTURE['exports']:
            with self.subTest(case=case['case'],format=case['format'],encoding=case['encoding']):
                rows=FIXTURE['cases'][case['case']]
                self.assertEqual(export_text(rows,case['format'],case['encoding']),base64.b64decode(case['base64']))
                self.assertEqual(preview_labels(rows,case['format']),case['preview'])

    def test_filename_rules_are_distinct_and_collisions_keep_order(self):
        jobs=FIXTURE['jobs']
        self.assertEqual([download_filename(job,'srt') for job in jobs],FIXTURE['names'])
        self.assertEqual([safe_stem(job['name']) for job in jobs],FIXTURE['stems'])
        self.assertEqual(archive_names(jobs+jobs[:1],'srt'),FIXTURE['archive_names'])

    def test_export_error_types_messages_and_validation_order(self):
        cases=[([], 'ass', 'cp949', 'CP949 인코딩은 SMI에서만 선택할 수 있습니다.'),
               ([], 'ass', 'utf-8', '지원하지 않는 형식입니다.'),
               ([dict(start=0,end=1,saved_text='😀')], 'smi', 'cp949', 'CP949로 표현할 수 없는 문자가 있습니다. UTF-8 인코딩을 선택해주세요.')]
        for rows,fmt,encoding,message in cases:
            with self.subTest(format=fmt,encoding=encoding):
                with self.assertRaises(DomainError) as caught:export_text(rows,fmt,encoding)
                self.assertIs(type(caught.exception),DomainError)
                self.assertEqual((str(caught.exception),caught.exception.status),(message,400))
        with self.assertRaisesRegex(DomainError,'유효하지 않은 자막 시각'):
            timed_cues([dict(start=float('nan'),end=1,saved_text='합성')])

    def test_legacy_error_and_export_imports_keep_pickle_identity(self):
        from backend.app import store
        error=store.DomainError('합성 오류',409);error.code='SYNTHETIC'
        restored=pickle.loads(pickle.dumps(error))
        self.assertIs(type(restored),store.DomainError)
        self.assertEqual((str(restored),restored.status,restored.code),('합성 오류',409,'SYNTHETIC'))
        self.assertEqual(store.DomainError.__module__,'backend.app.store')
        self.assertEqual(store.JobStopped.__module__,'backend.app.store')
        for name in ('timestamp','timed_cues','sami_events','export_text','preview_labels'):
            function=getattr(store,name)
            self.assertEqual(function.__module__,'backend.app.store')
            self.assertIs(pickle.loads(pickle.dumps(function)),function)

    def test_existing_routes_and_schemas_preserved_with_additive_summary_routes(self):
        routes=[dict(path=r.path,methods=sorted(getattr(r,'methods',[]) or [])) for r in create_app().routes]
        additions=[dict(path='/api/videos/{job_id}/summary',methods=['GET']),
                   dict(path='/api/videos/{job_id}/summary',methods=['POST']),
                   dict(path='/api/videos/{job_id}/summary/cancel',methods=['POST']),
                   dict(path='/api/videos/{job_id}/clip-retry',methods=['POST']),
                   dict(path='/api/clip-retries/{retry_id}',methods=['GET']),
                   dict(path='/api/clip-retries/{retry_id}/cancel',methods=['POST']),
                   dict(path='/api/videos/{job_id}/reflow',methods=['POST'])]
        self.assertEqual([r for r in routes if r['path'] in {x['path'] for x in additions}],additions)
        history=[dict(path='/api/history',methods=['GET']),dict(path='/api/history',methods=['POST'])]
        self.assertEqual([r for r in routes if r['path']=='/api/history'],history)
        self.assertEqual([r for r in routes if r not in additions+history],FIXTURE['routes'])
        self.assertEqual(StartBody.model_json_schema(),FIXTURE['schemas']['start'])
        self.assertEqual(SaveBody.model_json_schema(),FIXTURE['schemas']['save'])

class RetiredModelTests(unittest.TestCase):
    """지원을 끝낸 모델(qwen3-asr·komix 등)로 만든 과거 기록도 목록·결과 보기·수정 저장은 되어야 한다.

    새 추론(재시도·재시작)은 Worker.load_model 이 409 로 막는다.
    """
    def make_completed(self, root, model):
        source = root / 'synthetic.mp4'
        source.write_bytes(b'never decoded')
        store = Store(root / 'data/workspace.sqlite3')
        batch_id = store.register([dict(id='history', name=source.name, relative_path=source.name,
                                        path=source, digest='a' * 64, duration=1)])
        store.start(batch_id, model)
        store.claim_job('history')
        store.complete('history', [dict(start=.1, end=.8, text='과거 원문')])
        store.finish_batch(batch_id)
        return store, batch_id

    def test_old_model_results_remain_listed_readable_and_editable(self):
        for model, alias in (('Qwen/Qwen3-ASR-0.6B-hf', 'unsupported'), ('komix-medium', 'unsupported'),
                             ('small', 'small'), (MODEL_REPOS['turbo'], 'turbo')):
            with self.subTest(model=model), tempfile.TemporaryDirectory() as directory:
                store, batch_id = self.make_completed(Path(directory), model)
                self.assertEqual([batch['id'] for batch in store.batches()], [batch_id])
                result = store.result('history')
                self.assertEqual(result['recognition_original'][0]['text'], '과거 원문')
                self.assertEqual(result['job']['model'], alias)
                store.save('history', 0, [dict(id=result['segments'][0]['id'], text='저장 수정본')])
                self.assertEqual(store.result('history')['segments'][0]['saved_text'], '저장 수정본')

    def test_retired_model_cannot_load_for_new_inference(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store, _ = self.make_completed(root, 'Qwen/Qwen3-ASR-0.6B-hf')
            with self.assertRaises(DomainError) as caught:
                Worker(store, Settings(root=root)).load_model(store.job('history')['model'])
            self.assertEqual((str(caught.exception), caught.exception.status),
                             ('Small·Medium·Large(Turbo)만 지원합니다. 새 작업으로 시작해주세요.', 409))


if __name__=='__main__':unittest.main()
