"""
run_analysis_smoke.py - 합성 한국어 자막으로 실제 CPU 목차 모델을 한 번 돌려 보는 명시적 스모크. 사용자 데이터는 쓰지 않는다.

전체 흐름에서의 위치:
  사람이 직접 실행하는 수동 검증 도구다(자동 테스트가 부르지 않는다). 실제 Harrier·Qwen 가중치가 있어야 한다.

처리 순서:
  1. 임시 작업 폴더로 앱(create_app)을 띄우고, 목차 모델만 실제 LlamaTextModel(선택한 프로필)로 둔다.
  2. 모델 generate 를 감싸 호출마다 종류·상태·걸린 시간을 .state/analysis-smoke-{프로필}-calls.jsonl 에 기록한다.
  3. 안전교육 합성 자막 5줄(synthetic-korean-safety-v1)을 저장하고 목차 생성을 요청해 끝날 때까지 1초마다 확인한다.
  4. 보고서를 .state/analysis-smoke.json (기본 프로필) 또는 .state/analysis-smoke-{프로필}.json 에 쓴다.
  5. 결과가 있고 ZIP·JSON(schema_version 5)·km101(local 항목 1개, 필드 13개) 다운로드가 되는지 assert 한다.
     semantic_quality_assessed=False — 구조 스모크이지 품질 평가가 아니다.
     assert 가 실패하면 보고서는 이미 써진 뒤이므로 .state 의 보고서로 원인을 본다.

실행 방법(앱 폴더 bangul-subtitle-windows 에서, 앱이 영상을 처리하지 않을 때):
  .venv/Scripts/python.exe tests/run_analysis_smoke.py [--profile ID] [--seconds N]
  필요한 것: models/ 아래 Harrier 임베딩·Qwen GGUF 가중치, tools/llama 의 llama-server. 내려받지 않는다.
  compute_device.detect() 를 부르지 않으므로 GPU 가 있어도 CPU 로 돈다(import 시 기본 상태가 전부 CPU).
  작업 폴더는 임시 폴더라 운영 DB 를 건드리지 않는다. 결과는 위 4번의 .state 파일 두 개(보고서·호출 기록)다.

명령줄:
  --profile ID    MODEL_SPECS 의 프로필(기본: DEFAULT_SPEC)
  --seconds N     모델 마감 시간 1~900초(기본 600). 상태 확인은 N+30초까지 기다린다.

의존: backend.app.main(create_app), config(Settings), analysis_model(LlamaTextModel), analysis_model_spec,
      fastapi.testclient(TestClient)
"""
import json
import argparse
from pathlib import Path
import sys
import tempfile   # 운영 작업 폴더 대신 쓰는 임시 작업 폴더
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))   # 앱 폴더를 넣어 backend 패키지를 찾게 한다
from backend.app.config import Settings
from backend.app.main import create_app
# TestClient: 실제 HTTP 서버 없이 앱의 lifespan(Store·Worker 시작)과 API 를 같은 프로세스에서 부른다(httpx 필요).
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
    """model.generate 를 감싸 호출마다 결과를 trace(JSONL)에 한 줄씩 남기는 함수를 돌려준다.

    kind 는 응답 스키마의 첫 속성 이름(요청 종류 구분용)이다. 실패해도 기록한 뒤 예외를 그대로 올린다.
    주의: 감싼 함수는 (prompt, schema, check) 세 인자만 받는다. 목차 경로(analysis_anchor._Caller.ask)는
          그렇게 부르므로 맞지만, sampling·system_prompt 키워드로 부르는 경로(요약·문제)에 쓰면 TypeError 가 난다.
    호출: run
    """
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


def run(profile=DEFAULT_SPEC.spec_id, seconds=600):
    """임시 작업 폴더의 앱으로 합성 자막 목차를 실제 모델로 한 번 만들고 보고서·내보내기를 확인한다.

    입력: profile - MODEL_SPECS 키, seconds - 모델 마감(초)
    부작용: llama-server·Harrier 를 띄운다. ROOT/.state 에 보고서·호출 기록을 쓴다. 확인 실패는 AssertionError.
    """
    with tempfile.TemporaryDirectory() as folder:
        settings = Settings(root=Path(folder))
        started = time.perf_counter()

        def analysis_factory(settings):
            return LlamaTextModel(settings, spec=MODEL_SPECS[profile])

        # model_factory 는 STT 자리(쓰지 않음). model_factory 를 주므로 요약 자동 생성은 꺼진다(main.build_services).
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
            # 영상 파일은 디코딩하지 않으므로(STT 없이 자막을 바로 저장) 아무 바이트나 둔다. digest 는 가짜 SHA256.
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
                output = ROOT / '.state/analysis-smoke.json'
            else:
                output = ROOT / f'.state/analysis-smoke-{profile}.json'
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
