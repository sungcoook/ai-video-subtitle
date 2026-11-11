"""커밋 b69106b 시점에 관측한 출력·이름·오류·API 계약을 고정한다(기준선 회귀 검사).

- 자막 내보내기 바이트(SRT·VTT·SMI 등 × 인코딩)와 미리보기 라벨이 기준선과 바이트 단위로 같아야 한다.
- 다운로드·분석 파일 이름 규칙과 압축 파일 안 이름 충돌 처리 순서를 고정한다.
- 내보내기 오류의 종류·문구·상태 코드·검사 순서를 고정한다.
- 기존 API 경로·요청 스키마는 그대로이고, 요약·구간 재인식·재배치·기록 경로만 추가됐는지 본다.
- 지원을 끝낸 모델로 만든 과거 기록도 계속 보고 고칠 수 있어야 한다(R-02).
fixture(tests/fixtures/behavior_baseline.json)는 합성 데이터이며 사용자 데이터를 담지 않는다.
"""
import base64
import json
from pathlib import Path
import tempfile
import unittest

from backend.app.errors import DomainError
from backend.app.store import Store
from backend.app.subtitle_exports import export_text, preview_labels, timed_cues
from backend.app.config import Settings, MODEL_REPOS
from backend.app.download_names import download_filename
from backend.app.analysis_exports import safe_stem
from backend.app.batch_download import archive_names
from backend.app.api_models import SaveBody, StartBody
from backend.app.main import create_app
from backend.app.worker import Worker

FIXTURE = json.loads((Path(__file__).parent / 'fixtures/behavior_baseline.json').read_text(encoding='utf-8'))


class OutputBaselineTests(unittest.TestCase):
    def test_subtitle_bytes_and_preview_labels(self):
        for case in FIXTURE['exports']:
            with self.subTest(case=case['case'], format=case['format'], encoding=case['encoding']):
                rows = FIXTURE['cases'][case['case']]
                self.assertEqual(export_text(rows, case['format'], case['encoding']),
                                 base64.b64decode(case['base64']))
                self.assertEqual(preview_labels(rows, case['format']), case['preview'])

    def test_filename_rules_are_distinct_and_collisions_keep_order(self):
        jobs = FIXTURE['jobs']
        self.assertEqual([download_filename(job, 'mp4') for job in jobs], FIXTURE['names'])
        self.assertEqual([safe_stem(job['name']) for job in jobs], FIXTURE['stems'])
        # 첫 작업을 한 번 더 넣어 같은 이름이 생겼을 때의 번호 붙이기 순서를 본다.
        self.assertEqual(archive_names(jobs + jobs[:1], 'mp4'), FIXTURE['archive_names'])

    def test_export_error_types_messages_and_validation_order(self):
        # 형식·인코딩 조합 검사가 내용 검사보다 먼저 일어나야 한다.
        cases = [([], 'ass', 'cp949', 'CP949 인코딩은 SMI에서만 선택할 수 있습니다.'),
                 ([], 'ass', 'utf-8', '지원하지 않는 형식입니다.'),
                 ([dict(start=0, end=1, saved_text='😀')], 'smi', 'cp949',
                  'CP949로 표현할 수 없는 문자가 있습니다. UTF-8 인코딩을 선택해주세요.')]
        for rows, subtitle_format, encoding, message in cases:
            with self.subTest(format=subtitle_format, encoding=encoding):
                with self.assertRaises(DomainError) as caught:
                    export_text(rows, subtitle_format, encoding)
                self.assertIs(type(caught.exception), DomainError)
                self.assertEqual((str(caught.exception), caught.exception.status), (message, 400))
        with self.assertRaisesRegex(DomainError, '유효하지 않은 자막 시각'):
            timed_cues([dict(start=float('nan'), end=1, saved_text='합성')])

    def test_existing_routes_and_schemas_preserved_with_additive_summary_routes(self):
        routes = [dict(path=route.path, methods=sorted(getattr(route, 'methods', []) or []))
                  for route in create_app().routes]
        additions = [dict(path='/api/videos/{job_id}/summary', methods=['GET']),
                     dict(path='/api/videos/{job_id}/summary', methods=['POST']),
                     dict(path='/api/videos/{job_id}/summary/cancel', methods=['POST']),
                     dict(path='/api/videos/{job_id}/clip-retry', methods=['POST']),
                     dict(path='/api/clip-retries/{retry_id}', methods=['GET']),
                     dict(path='/api/clip-retries/{retry_id}/cancel', methods=['POST']),
                     dict(path='/api/videos/{job_id}/reflow', methods=['POST'])]
        # 목차·요약 수동 수정은 목차 라우트 맨 끝에 등록된다(요약 3개 뒤, clip-retry 앞).
        additions.insert(3, dict(path='/api/videos/{job_id}/overview', methods=['PUT']))
        added_paths = {addition['path'] for addition in additions}
        self.assertEqual([route for route in routes if route['path'] in added_paths], additions)
        history = [dict(path='/api/history', methods=['GET']), dict(path='/api/history', methods=['POST'])]
        self.assertEqual([route for route in routes if route['path'] == '/api/history'], history)
        # 일시중지된 묶음의 생성 범위 변경(2026-11-11)도 기준선 뒤에 더한 경로다.
        scope = [dict(path='/api/batches/{batch_id}/output-stage', methods=['POST'])]
        self.assertEqual([route for route in routes if route['path'] == scope[0]['path']], scope)
        # 추가 경로를 뺀 나머지는 기준선 경로 목록과 순서까지 같아야 한다.
        self.assertEqual([route for route in routes if route not in additions + history + scope], FIXTURE['routes'])
        self.assertEqual(StartBody.model_json_schema(), FIXTURE['schemas']['start'])
        self.assertEqual(SaveBody.model_json_schema(), FIXTURE['schemas']['save'])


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


if __name__ == '__main__':
    unittest.main()
