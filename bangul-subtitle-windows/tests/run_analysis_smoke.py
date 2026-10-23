"""Explicit CPU model smoke on a synthetic Korean transcript; never user data."""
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
from backend.app.analysis_model_spec import BASELINE,DEFAULT_SPEC,MODEL_SPECS


def run(profile=DEFAULT_SPEC.spec_id,seconds=600,output=None):
    with tempfile.TemporaryDirectory() as folder:
        settings = Settings(root=Path(folder))
        started = time.perf_counter()
        with TestClient(create_app(settings, model_factory=lambda _: None,
                analysis_factory=lambda settings:LlamaTextModel(settings,spec=MODEL_SPECS[profile]))) as client:
            model=client.app.state.analyses.model
            model.deadline=time.monotonic()+seconds
            trace=ROOT/f'.state/analysis-smoke-{profile}-calls.jsonl'
            trace.parent.mkdir(exist_ok=True);trace.write_text('',encoding='utf-8')
            original_generate=model.generate
            call_number=0
            def generate(prompt,schema,check):
                nonlocal call_number
                call_number+=1;number=call_number;began=time.monotonic()
                kind=next(iter(schema.get('properties',{})),'unknown')
                print(f'native call {number}: {kind}',flush=True)
                record=dict(call=number,kind=kind)
                try:
                    value=original_generate(prompt,schema,check)
                    record.update(status='generated',output=value)
                    return value
                except Exception as exc:
                    record.update(status='failed',code=getattr(exc,'code',type(exc).__name__))
                    raise
                finally:
                    record['seconds']=round(time.monotonic()-began,3)
                    with trace.open('a',encoding='utf-8') as log:log.write(json.dumps(record,ensure_ascii=False)+'\n')
                    print(f'native call {number}: {record["status"]} ({record["seconds"]}s)',flush=True)
            model.generate=generate
            store = client.app.state.store
            source = Path(folder) / 'synthetic.mp4'
            source.write_bytes(b'synthetic transcript fixture, not actual media')
            bid = store.register([dict(id='analysis-fixture', name='합성 안전교육.mp4', relative_path='합성 안전교육.mp4',
                                      path=source, digest='0'*64, duration=180)])
            store.start(bid, 'turbo')
            store.complete('analysis-fixture', [
                dict(start=0,end=25,text='작업 전에는 안전모와 보호 안경을 착용해야 합니다. 보호구가 손상되어 있으면 작업을 시작하면 안 됩니다.'),
                dict(start=25,end=50,text='장비 전원을 켜기 전에 비상 정지 버튼과 덮개의 상태를 확인합니다. 이상이 있으면 관리자에게 보고하고 사용을 중단합니다.'),
                dict(start=70,end=95,text='이제 사고 발생 시 대응 절차를 설명하겠습니다. 사고를 발견하면 즉시 비상 정지 버튼을 누릅니다.'),
                dict(start=95,end=125,text='전원이 차단되었는지 확인하기 전에는 장비 안에 손을 넣으면 안 됩니다. 다친 사람이 있으면 구조를 요청하고 담당자에게 알립니다.'),
                dict(start=130,end=170,text='마지막으로 작업 후 정리입니다. 정해진 위치에 도구를 보관하고 점검 결과를 기록합니다. 고장이 의심되는 장비는 표시한 뒤 별도로 보관합니다.')])
            store.finish_batch(bid)
            headers = {'X-Workspace-Token': client.get('/api/config').json()['token']}
            response = client.post('/api/videos/analysis-fixture/analysis', headers=headers)
            response.raise_for_status()
            deadline = time.monotonic()+seconds+30
            while time.monotonic() < deadline:
                status = client.get('/api/videos/analysis-fixture/analysis').json()
                if status['status'] not in ('queued','running'):
                    break
                time.sleep(1)
            report = {'fixture': 'synthetic-korean-safety-v1', 'profile':profile,
                      'scope':'native-structural-smoke','semantic_quality_assessed':False,
                      'elapsed_seconds': round(time.perf_counter()-started,3),
                      'execution':dict(client.app.state.analyses.model.metrics),
                      'status': status['status'], 'error': status['error'], 'result': status['result']}
            output = output or ROOT / ('.state/analysis-smoke.json' if profile==BASELINE.spec_id else f'.state/analysis-smoke-{profile}.json')
            output.parent.mkdir(exist_ok=True)
            output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps({'status':status['status'],'seconds':report['elapsed_seconds'],
                              'chapters':len((status['result'] or {}).get('chapters',[])), 'error':status['error']},ensure_ascii=True),flush=True)
            assert status['available'], status
            assert client.get('/api/videos/analysis-fixture/analysis/download?format=zip').status_code == 200
            assert client.get('/api/videos/analysis-fixture/analysis/download?format=json').json()['schema_version']==3
            compat=client.get('/api/videos/analysis-fixture/analysis/download?format=km101').json()
            assert len(compat['local'])==1 and len(compat['local'][0])==10


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile',choices=tuple(MODEL_SPECS),default=DEFAULT_SPEC.spec_id)
    parser.add_argument('--seconds',type=int,default=600)
    args=parser.parse_args()
    if not 1<=args.seconds<=900:parser.error('--seconds must be between 1 and 900')
    run(args.profile,args.seconds)
