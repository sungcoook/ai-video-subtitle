"""커밋 b69106b 시점에 관측한 출력·이름·오류·API 계약을 고정한다(기준선 회귀 검사).

- 자막 내보내기 바이트(SRT·VTT·SMI 등 × 인코딩)와 미리보기 라벨이 기준선과 바이트 단위로 같아야 한다.
- 다운로드·분석 파일 이름 규칙과 압축 파일 안 이름 충돌 처리 순서를 고정한다.
- 내보내기 오류의 종류·문구·상태 코드·검사 순서를 고정한다.
- 기존 API 경로·요청 스키마는 그대로이고, 요약·구간 재인식·재배치·기록 경로만 추가됐는지 본다.
- 지원을 끝낸 모델로 만든 과거 기록도 계속 보고 고칠 수 있어야 한다(R-02).
fixture(tests/fixtures/behavior_baseline.json)는 합성 데이터이며 사용자 데이터를 담지 않는다.
  출력 형식·경로·스키마를 의도적으로 바꾸면 이 fixture 를 함께 갱신한다(README '회귀 계약'). 새 API 경로는
  test_existing_routes_... 의 추가 목록에 더한다. 스키마 비교는 api_models 의 pydantic 클래스 docstring 도 포함한다.
실행(bangul-subtitle-windows 에서 .venv 의 Python 으로):
  python -B -m unittest discover -s tests -p "test_behavior_baseline.py"   또는 전체 검사 scripts/test.ps1
  (tests/support 를 import 하므로 discover -s tests 형식을 쓴다.)
"""
# 표준 라이브러리: base64 - fixture 에 담긴 기대 바이트 풀기, json - fixture 읽기, tempfile - 임시 작업 폴더
import base64
import json
from pathlib import Path
import tempfile
import unittest

from backend.app.errors import DomainError
from backend.app.store import Store
from backend.app.subtitle_exports import export_text, preview_labels, timed_cues   # 자막 파일 바이트·미리보기 라벨·시각 검사
from backend.app.config import Settings, MODEL_REPOS   # MODEL_REPOS - 지원 모델 별칭 → 저장소 이름
from backend.app.download_names import download_filename   # 영상별 다운로드 파일 이름
from backend.app.analysis_exports import safe_stem   # 목차 내보내기 파일 이름 줄기
from backend.app.batch_download import archive_names   # ZIP 안 이름(충돌 시 번호 붙이기)
from backend.app.api_models import SaveBody, StartBody   # 요청 본문 pydantic 모델(JSON 스키마 비교)
from backend.app.main import create_app   # 등록된 라우트 목록을 얻으려고 앱만 만든다(서버는 띄우지 않는다)
from backend.app.worker import Worker
from support.store_fixtures import register_videos   # 가짜 영상 등록 + 묶음 시작 공용 도우미

# 기준선: cases(자막 행), exports(형식·인코딩별 base64 바이트·미리보기), jobs·names·stems·archive_names, routes, schemas
FIXTURE = json.loads((Path(__file__).parent / 'fixtures/behavior_baseline.json').read_text(encoding='utf-8'))


class OutputBaselineTests(unittest.TestCase):
    """자막 바이트·파일 이름·내보내기 오류·API 경로·요청 스키마를 기준선 fixture 와 대조한다."""

    def test_subtitle_bytes_and_preview_labels(self):
        """형식 × 인코딩마다 export_text 결과가 기준 바이트와, preview_labels 가 기준 라벨과 같다."""
        for case in FIXTURE['exports']:
            with self.subTest(case=case['case'], format=case['format'], encoding=case['encoding']):
                rows = FIXTURE['cases'][case['case']]
                self.assertEqual(export_text(rows, case['format'], case['encoding']),
                                 base64.b64decode(case['base64']))
                self.assertEqual(preview_labels(rows, case['format']), case['preview'])

    def test_filename_rules_are_distinct_and_collisions_keep_order(self):
        """다운로드 이름·목차 파일 줄기·ZIP 안 이름(중복 시 번호 순서)이 기준선과 같다."""
        jobs = FIXTURE['jobs']
        self.assertEqual([download_filename(job, 'mp4') for job in jobs], FIXTURE['names'])
        self.assertEqual([safe_stem(job['name']) for job in jobs], FIXTURE['stems'])
        # 첫 작업을 한 번 더 넣어 같은 이름이 생겼을 때의 번호 붙이기 순서를 본다.
        self.assertEqual(archive_names(jobs + jobs[:1], 'mp4'), FIXTURE['archive_names'])

    def test_export_error_types_messages_and_validation_order(self):
        """내보내기 오류는 DomainError(400)이고 문구·검사 순서가 기준선과 같다. NaN 시각은 거부한다."""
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
        """기준선 뒤에 더한 경로(요약·overview·구간 재인식·재배치·기록·생성 범위)를 빼면 경로 목록·순서·스키마가 기준선과 같다."""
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
        """model 이름으로 시작해 자막 한 줄로 완료된 영상 'history' 가 있는 Store 와 묶음 id 를 만든다."""
        source = root / 'synthetic.mp4'
        source.write_bytes(b'never decoded')
        store = Store(root / 'data/workspace.sqlite3')
        batch_id = register_videos(store, source, {'history': source.name}, model=model)
        store.claim_job('history')
        store.complete('history', [dict(start=.1, end=.8, text='과거 원문')])
        store.finish_batch(batch_id)
        return store, batch_id

    def test_old_model_results_remain_listed_readable_and_editable(self):
        """지원 종료 모델은 'unsupported', 지금 모델은 별칭(cohere·turbo)으로 보이고 목록·결과·저장이 모두 된다."""
        for model, alias in (('Qwen/Qwen3-ASR-0.6B-hf', 'unsupported'), ('komix-medium', 'unsupported'),
                             ('small', 'unsupported'), ('Systran/faster-whisper-medium', 'unsupported'),
                             (MODEL_REPOS['cohere'], 'cohere'), (MODEL_REPOS['turbo'], 'turbo')):
            with self.subTest(model=model), tempfile.TemporaryDirectory() as directory:
                store, batch_id = self.make_completed(Path(directory), model)
                self.assertEqual([batch['id'] for batch in store.batches()], [batch_id])
                result = store.result('history')
                self.assertEqual(result['recognition_original'][0]['text'], '과거 원문')
                self.assertEqual(result['job']['model'], alias)
                store.save('history', 0, [dict(id=result['segments'][0]['id'], text='저장 수정본')])
                self.assertEqual(store.result('history')['segments'][0]['saved_text'], '저장 수정본')

    def test_retired_model_cannot_load_for_new_inference(self):
        """지원 종료 모델로는 load_model 이 409 와 안내 문구로 새 추론을 막는다."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store, _ = self.make_completed(root, 'Qwen/Qwen3-ASR-0.6B-hf')
            with self.assertRaises(DomainError) as caught:
                Worker(store, Settings(root=root)).load_model(store.job('history')['model'])
            self.assertEqual((str(caught.exception), caught.exception.status),
                             ('Cohere Transcribe·OpenAI Whisper만 지원합니다. 새 작업으로 시작해주세요.', 409))


if __name__ == '__main__':
    unittest.main()
