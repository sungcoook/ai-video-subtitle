"""
run_analysis_smoke.py - 합성 한국어 자막으로 실제 CPU 목차 모델을 한 번 돌려 보는 명시적 스모크. 사용자 데이터는 쓰지 않는다.

전체 흐름에서의 위치:
  사람이 직접 실행하는 수동 검증 도구다(자동 테스트가 부르지 않는다). 실제 Harrier·Qwen 가중치가 있어야 한다.

처리 순서:
  1. 임시 작업 폴더로 앱(create_app)을 띄우고, 목차 모델만 실제 LlamaTextModel(선택한 프로필)로 둔다.
  2. 모델 generate 를 감싸 호출마다 종류·상태·걸린 시간을 .state/analysis-smoke-{프로필}-calls.jsonl 에 기록한다.
  3. 안전교육 합성 자막 5줄(synthetic-korean-safety-v1)을 저장하고 목차 생성을 요청해 끝날 때까지 1초마다 확인한다.
  4. 보고서를 .state/analysis-smoke.json (기본 프로필) 또는 .state/analysis-smoke-{프로필}.json 에 쓴다.
  5. 결과가 있고 ZIP·JSON(schema v4)·km101(항목 1개, 필드 10개) 다운로드가 되는지 assert 한다.
     semantic_quality_assessed=False — 구조 스모크이지 품질 평가가 아니다.

명령줄:
  --profile ID    MODEL_SPECS 의 프로필(기본: DEFAULT_SPEC)
  --seconds N     모델 마감 시간 1~900초(기본 600). 상태 확인은 N+30초까지 기다린다.

의존: backend.app.main(create_app), analysis_model(LlamaTextModel), analysis_model_spec
"""
import json
import argparse
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.config import Settings
from backend.app.main import create_app
from fastapi.testclient import TestClient
from backend.app.analysis_model import LlamaTextModel
from backend.app.analysis_model_spec import DEFAULT_SPEC, MODEL_SPECS

# --help 에 보이는 설명. 명령줄 출력을 바꾸지 않으려고 예전 영어 문구를 그대로 둔다.
DESCRIPTION = 'Explicit CPU model smoke on a synthetic Korean transcript; never user data.'
STATUS_GRACE_SECONDS = 30  # 모델 마감 뒤 상태가 failed 로 바뀌기를 기다리는 여유

# 공개 합성 자료(synthetic-korean-safety-v1): (시작 초, 끝 초, 문장)
SAFETY_TRANSCRIPT = [
    (0, 25, '작업 전에는 안전모와 보호 안경을 착용해야 합니다. 보호구가 손상되어 있으면 작업을 시작하면 안 됩니다.'),
    (25, 50, '장비 전원을 켜기 전에 비상 정지 버튼과 덮개의 상태를 확인합니다. 이상이 있으면 관리자에게 보고하고 사용을 중단합니다.'),
    (70, 95, '이제 사고 발생 시 대응 절차를 설명하겠습니다. 사고를 발견하면 즉시 비상 정지 버튼을 누릅니다.'),
    (95, 125, '전원이 차단되었는지 확인하기 전에는 장비 안에 손을 넣으면 안 됩니다. 다친 사람이 있으면 구조를 요청하고 담당자에게 알립니다.'),
    (130, 170, '마지막으로 작업 후 정리입니다. 정해진 위치에 도구를 보관하고 점검 결과를 기록합니다. 고장이 의심되는 장비는 표시한 뒤 별도로 보관합니다.'),
]


def traced(model, trace):
    """model.generate 를 감싸 호출마다 결과를 trace(JSONL)에 한 줄씩 남기는 함수를 돌려준다."""
    original_generate = model.generate
    call_number = 0

    def generate(prompt, schema, check):
        nonlocal call_number
        call_number += 1
        number = call_number
        began = time.monotonic()
        kind = next(iter(schema.get('properties', {})), 'unknown')
        print(f'native call {number}: {kind}', flush=True)
        record = dict(call=number, kind=kind)
        try:
            value = original_generate(prompt, schema, check)
            record.update(status='generated', output=value)
            return value
        except Exception as exc:
            record.update(status='failed', code=getattr(exc, 'code', type(exc).__name__))
            raise
        finally:
            record['seconds'] = round(time.monotonic() - began, 3)
            with trace.open('a', encoding='utf-8') as log:
                log.write(json.dumps(record, ensure_ascii=False) + '\n')
            print(f'native call {number}: {record["status"]} ({record["seconds"]}s)', flush=True)

    return generate


def run(profile=DEFAULT_SPEC.spec_id, seconds=600, output=None):
    with tempfile.TemporaryDirectory() as folder:
        settings = Settings(root=Path(folder))
        started = time.perf_counter()

        def analysis_factory(settings):
            return LlamaTextModel(settings, spec=MODEL_SPECS[profile])

        with TestClient(create_app(settings, model_factory=lambda _: None,
                                   analysis_factory=analysis_factory)) as client:
            # ── 1. 모델 마감과 호출 기록 ──
            model = client.app.state.analyses.model
            model.deadline = time.monotonic() + seconds
            trace = ROOT / f'.state/analysis-smoke-{profile}-calls.jsonl'
            trace.parent.mkdir(exist_ok=True)
            trace.write_text('', encoding='utf-8')
            model.generate = traced(model, trace)

            # ── 2. 합성 자막 저장 ──
            store = client.app.state.store
            source = Path(folder) / 'synthetic.mp4'
            source.write_bytes(b'synthetic transcript fixture, not actual media')
            batch_id = store.register([dict(
                id='analysis-fixture', name='합성 안전교육.mp4', relative_path='합성 안전교육.mp4',
                path=source, digest='0' * 64, duration=180)])
            store.start(batch_id, 'turbo')
            store.complete('analysis-fixture',
                           [dict(start=start, end=end, text=text) for start, end, text in SAFETY_TRANSCRIPT])
            store.finish_batch(batch_id)

            # ── 3. 목차 생성 요청과 완료 대기 ──
            headers = {'X-Workspace-Token': client.get('/api/config').json()['token']}
            response = client.post('/api/videos/analysis-fixture/analysis', headers=headers)
            response.raise_for_status()
            deadline = time.monotonic() + seconds + STATUS_GRACE_SECONDS
            while time.monotonic() < deadline:
                status = client.get('/api/videos/analysis-fixture/analysis').json()
                if status['status'] not in ('queued', 'running'):
                    break
                time.sleep(1)

            # ── 4. 보고서 ──
            report = {'fixture': 'synthetic-korean-safety-v1', 'profile': profile,
                      'scope': 'native-structural-smoke', 'semantic_quality_assessed': False,
                      'elapsed_seconds': round(time.perf_counter() - started, 3),
                      'execution': dict(client.app.state.analyses.model.metrics),
                      'status': status['status'], 'error': status['error'], 'result': status['result']}
            if profile == DEFAULT_SPEC.spec_id:
                default_output = ROOT / '.state/analysis-smoke.json'
            else:
                default_output = ROOT / f'.state/analysis-smoke-{profile}.json'
            output = output or default_output
            output.parent.mkdir(exist_ok=True)
            output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
            print(json.dumps({'status': status['status'], 'seconds': report['elapsed_seconds'],
                              'chapters': len((status['result'] or {}).get('chapters', [])),
                              'error': status['error']}, ensure_ascii=True), flush=True)

            # ── 5. 내보내기 확인 ──
            assert status['available'], status
            assert client.get('/api/videos/analysis-fixture/analysis/download?format=zip').status_code == 200
            json_download = client.get('/api/videos/analysis-fixture/analysis/download?format=json').json()
            assert json_download['schema_version'] == 5
            compat = json.loads(client.get('/api/videos/analysis-fixture/analysis/download?format=km101').content.decode('utf-8-sig'))
            assert len(compat['local']) == 1
            assert len(compat['local'][0]) == 13  # reference km101.json 과 같은 13개 필드(test_analysis_projection 과 같음)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=DESCRIPTION)
    parser.add_argument('--profile', choices=tuple(MODEL_SPECS), default=DEFAULT_SPEC.spec_id)
    parser.add_argument('--seconds', type=int, default=600)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 900:
        parser.error('--seconds must be between 1 and 900')
    run(args.profile, args.seconds)
