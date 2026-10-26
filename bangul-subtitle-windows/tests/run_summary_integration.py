"""Opt-in native CPU pipeline smoke in a disposable DB; STT is stubbed explicitly.

Uses real Harrier and the shared 4B title/summary model, never operational media/DB.
"""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
from fastapi.testclient import TestClient
from backend.app.analysis_model_spec import DEFAULT_SPEC
from backend.app.config import Settings
from backend.app.main import create_app
from run_summary_model_comparison import operational_active, Monitor
from run_summary_quality import cases


def run():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists():parser.error('Use a new output file')
    if operational_active(ROOT):raise SystemExit('운영 추론 중이므로 검사를 시작하지 않았습니다.')
    report=dict(stt='deterministic_stub_not_real_recognition',text_models='real_local_cpu',events=[],videos=[])
    with tempfile.TemporaryDirectory(prefix='bangul-4b-integration-') as folder:
        settings=Settings(root=Path(folder));media=Path(folder)/'fixture.mp4';media.write_bytes(b'stubbed STT')
        app=create_app(settings,summary_auto_enabled=True)
        with TestClient(app) as client:
            store,worker=app.state.store,app.state.worker
            title,summary=app.state.analyses.model,app.state.summaries.model
            assert title is summary and title.spec is DEFAULT_SPEC
            original_start=title.start
            def start(check):
                active=title.process is not None and title.process.poll() is None
                report['events'].append(dict(stage='shared-4b',action='reuse' if active else 'start',at=time.perf_counter()))
                return original_start(check)
            title.start=start
            original_summary=title.generate_summary
            def generate_summary(prompt,schema,check):
                assert title.process is not None and title.process.poll() is None,'Summary must reuse the title model process'
                return original_summary(prompt,schema,check)
            title.generate_summary=generate_summary
            source,_=cases()['few']
            def stt(job):
                assert title.process is None or title.process.poll() is not None
                report['events'].append(dict(video=job['id'],stage='stt_stub',at=time.perf_counter()))
                store.complete(job['id'],[dict(start=r.start_ms/1000,end=r.end_ms/1000,text=r.text) for r in source.segments])
            bid=store.register([dict(id=jid,name=jid+'.mp4',relative_path=jid+'.mp4',path=media,digest=jid*64,duration=90) for jid in ('a','b')])
            store.start(bid,'turbo');began=time.perf_counter()
            # Production worker, lifecycle and automatic per-video requests.
            monitor=Monitor(summary,ROOT);monitor.thread.start()
            try:
                with patch.object(worker,'_process_job',side_effect=stt):
                    worker.submit_batch(bid);worker.queue.join()
                progress=worker.progress_snapshot(store.batch(bid))
                assert progress['workflow_completed']==2,progress
                for jid in ('a','b'):
                    chapters=app.state.analyses.status(jid);value=app.state.summaries.status(jid)
                    assert chapters['available'] and value['available']
                    assert value['result']['schema_version']==1 and value['result']['model']['model']=='Qwen/Qwen3.5-4B'
                    response=client.get(f'/api/videos/{jid}/analysis/download?format=json')
                    assert response.status_code==200 and response.json()['analysis_kind']=='chapters_only'
                    assert client.get(f'/api/videos/{jid}/download?format=txt').status_code==200
                    report['videos'].append(dict(video=jid,chapters=len(chapters['result']['chapters']),summary=value['result'],metrics=chapters['result'].get('metrics')))
                assert title.process is None or title.process.poll() is not None
                assert sum(event['action']=='start' for event in report['events'])==2
                assert sum(event['action']=='reuse' for event in report['events'])>=2
                report.update(status='passed',workflow_completed=progress['workflow_completed'],seconds=time.perf_counter()-began,
                              sampled_parent_summary_peak_bytes=monitor.peak,model_processes_after=0)
            finally:monitor.close()
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print('PASS: real Harrier → shared 4B titles + summary, two videos; '+str(round(report['seconds'],3))+'s')


if __name__=='__main__':run()
