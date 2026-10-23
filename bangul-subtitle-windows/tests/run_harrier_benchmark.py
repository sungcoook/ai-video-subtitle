"""Explicit offline CPU benchmark on synthetic Korean text; no user data."""
import argparse
import json
import os
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend.app.analysis_model import LlamaTextModel
from backend.app.analysis_model_spec import QWEN06, QWEN08
from backend.app.analysis_schema import validate_source, snapshot_hash
from backend.app.analysis_topics import analyze, PIPELINE_V2
from backend.app.analysis_compat import assemble, km101
from backend.app.analysis_exports import export_files

TEXTS=[
 '작업 전에는 안전모와 보호 안경을 착용해야 합니다. 보호구가 손상되어 있으면 작업을 시작하면 안 됩니다.',
 '장비 전원을 켜기 전에 비상 정지 버튼과 덮개의 상태를 확인합니다. 이상이 있으면 관리자에게 보고하고 사용을 중단합니다.',
 '이제 사고 발생 시 대응 절차를 설명하겠습니다. 사고를 발견하면 즉시 비상 정지 버튼을 누릅니다.',
 '전원이 차단되었는지 확인하기 전에는 장비 안에 손을 넣으면 안 됩니다. 다친 사람이 있으면 구조를 요청하고 담당자에게 알립니다.',
 '마지막으로 작업 후 정리입니다. 정해진 위치에 도구를 보관하고 점검 결과를 기록합니다. 고장이 의심되는 장비는 표시한 뒤 별도로 보관합니다.']
TIMES=[(0,25000),(25000,50000),(70000,95000),(95000,125000),(130000,170000)]


def fixture():
    return validate_source(dict(media=dict(job_id='synthetic', filename='합성 안전교육.mp4',sha256='0'*64,duration_ms=180000),
        source_revision=0,source_kind='stt_initial',correction_state='not_saved',
        segments=[dict(id=f's{i}',start_ms=a,end_ms=b,text=text) for i,(text,(a,b)) in enumerate(zip(TEXTS,TIMES))],
        recognition_original=[dict(sequence=i+1,start_ms=a,end_ms=b,text=text) for i,(text,(a,b)) in enumerate(zip(TEXTS,TIMES))]))


def process_rss(pid):
    if os.name != 'nt':
        try:return int(Path(f'/proc/{pid}/status').read_text().split('VmRSS:')[1].split()[0])*1024
        except (OSError, IndexError):return None
    import ctypes
    from ctypes import wintypes
    class Counters(ctypes.Structure):
        _fields_=[('cb',wintypes.DWORD),('faults',wintypes.DWORD)]+[(n,ctypes.c_size_t) for n in
            ('peak','working','paged_peak','paged','nonpaged_peak','nonpaged','pagefile','pagefile_peak')]
    kernel,psapi=ctypes.windll.kernel32,ctypes.windll.psapi
    kernel.OpenProcess.restype=wintypes.HANDLE
    kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    psapi.GetProcessMemoryInfo.argtypes=[wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD]
    handle=kernel.OpenProcess(0x0410,False,pid)
    if not handle:return None
    try:
        value=Counters();value.cb=ctypes.sizeof(value)
        return value.working if psapi.GetProcessMemoryInfo(handle,ctypes.byref(value),value.cb) else None
    finally:kernel.CloseHandle(handle)


def run(threads=4):
    source=fixture();report=dict(fixture='synthetic-korean-safety-v1',snapshot_hash=snapshot_hash(source),
        threads=threads,semantic_quality_assessed=False,human_labelled_boundary_accuracy=None,runs=[])
    for spec in (QWEN06,QWEN08):
        model=LlamaTextModel(SimpleNamespace(cpu_threads=threads),spec=spec)
        stop=threading.Event();peak=[0]
        def sample():
            while not stop.wait(.1):
                rss=process_rss(os.getpid()) or 0
                if model.process:rss+=process_rss(model.process.pid) or 0
                peak[0]=max(peak[0],rss)
        monitor=threading.Thread(target=sample,daemon=True);monitor.start()
        row=dict(profile=spec.spec_id,pipeline=PIPELINE_V2,model_identity=spec.identity)
        started=time.perf_counter()
        model.deadline=time.monotonic()+300
        try:
            payload=analyze(source,model,lambda:None,phase=lambda p:print(spec.spec_id,p,flush=True))
            result=assemble(source,payload,dict(id='benchmark',analysis_revision=1,request_id='benchmark',pipeline=PIPELINE_V2),model.identity,model.metrics)
            compatible=km101(result,source)
            assert all('timeline_summary' not in c for c in compatible['local'][0]['timeline_text'])
            assert all('summary' not in c for c in result['chapters'])
            assert len(export_files(result,compatible))==4
            row.update(status='completed',result=result)
        except Exception as exc:
            row.update(status='failed',error=str(exc),error_code=getattr(exc,'code',type(exc).__name__))
        finally:
            stop.set();monitor.join();row.update(seconds=time.perf_counter()-started,
                sampled_combined_rss_bytes=peak[0],execution=dict(model.metrics),embedding=dict(model.embedding.metrics))
            model.close()
        report['runs'].append(row)
        (ROOT/'.state/harrier-benchmark.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({k:v for k,v in row.items() if k not in ('result',)},ensure_ascii=True),flush=True)
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--threads',type=int,default=4)
    run(parser.parse_args().threads)
