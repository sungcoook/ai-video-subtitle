"""Read-only raw Whisper comparison; no company text is written to reports."""
import ctypes
import json
import math
import os
import platform
import sqlite3
import statistics
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

from backend.app.config import ROOT
from backend.app import sentence_segmentation as language
from backend.app.adaptive_segmentation import adaptive_regroup, validate_timeline, metrics, MIN_DURATION
from backend.app.segmentation import regroup
from tests.test_adaptive_segmentation import FIXTURES


def memory():
    if os.name != 'nt': return None
    from ctypes import wintypes
    class M(ctypes.Structure):
        _fields_=[('cb',wintypes.DWORD),('PageFaultCount',wintypes.DWORD)]+[(n,ctypes.c_size_t) for n in
            ('PeakWorkingSetSize','WorkingSetSize','QuotaPeakPagedPoolUsage','QuotaPagedPoolUsage',
             'QuotaPeakNonPagedPoolUsage','QuotaNonPagedPoolUsage','PagefileUsage','PeakPagefileUsage')]
    ctypes.windll.kernel32.GetCurrentProcess.restype=wintypes.HANDLE
    ctypes.windll.psapi.GetProcessMemoryInfo.argtypes=[wintypes.HANDLE,ctypes.POINTER(M),wintypes.DWORD]
    data=M();data.cb=ctypes.sizeof(data)
    if not ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(),ctypes.byref(data),data.cb):
        raise ctypes.WinError()
    return dict(working_set_mib=round(data.WorkingSetSize/1048576,2), peak_working_set_mib=round(data.PeakWorkingSetSize/1048576,2))


def summary(cues):
    values=[metrics(c) for c in cues]
    n=len(values)
    if not n:return {'count':0}
    durations=[v['duration'] for v in values]
    return {'count':n,'mean_seconds':statistics.mean(durations),'median_seconds':statistics.median(durations),
            'short_ratio':sum(d<MIN_DURATION for d in durations)/n,
            'long_ratio':sum(d>7 for d in durations)/n,
            'mean_cps':statistics.mean(v['cps'] for v in values),'max_cps':max(v['cps'] for v in values),
            'high_cps_ratio':sum(v['cps']>12 for v in values)/n,
            'long_text_ratio':sum(v['characters']>48 for v in values)/n,
            'estimated_over_two_lines_ratio':sum(v['line_proxy']>2 for v in values)/n,
            'explicit_over_two_lines_ratio':sum(v['explicit_lines']>2 for v in values)/n}


def compare(raw, duration=None):
    audit={};wall=time.perf_counter();cpu=time.process_time()
    result,timing,note=adaptive_regroup(raw,duration,report=audit)
    adaptive_wall=time.perf_counter()-wall;adaptive_cpu=time.process_time()-cpu
    wall=time.perf_counter();baseline=regroup(raw,None)[0];auto_wall=time.perf_counter()-wall
    # Text-only Kiwi baseline: it has no word-to-time mapping; never invent times.
    text=' '.join(s['text'] for s in raw)
    sentence_count=0;wall=time.perf_counter()
    with language._lock:
        kiwi=language._analyzer()
        for start in range(0,len(text),1200):
            sentence_count+=len(kiwi.split_into_sents(text[start:start+1200]))
    b_wall=time.perf_counter()-wall
    validate_timeline(result,duration)
    # Exact text coverage for each modification is validated by adaptive_regroup.
    return {'A_auto':summary(baseline),'B_kiwi_text_only':{'sentence_candidates':sentence_count,
            'timing_metrics':None,'note':'1200-character text windows; no timestamps inferred','wall_seconds':b_wall},
            'C_adaptive':summary(result),'adaptive_wall_seconds':adaptive_wall,'adaptive_cpu_seconds':adaptive_cpu,
            'auto_wall_seconds':auto_wall,'timing':timing,'changed_original_count':len({i for d in audit['decisions'] if d['action']!='keep' for i in d['source_indices']}),
            'change_reasons':dict(Counter(d['reason'] for d in audit['decisions'] if d['action']!='keep')),
            'keep_reasons':dict(Counter(d['reason'] for d in audit['decisions'] if d['action']=='keep')),
            'text_preserved':True,'valid_timeline':True,'decisions':audit['decisions'],
            'viewing_quality':'unverified'}


def run():
    folder=ROOT/'test_runs'/('adaptive-comparison-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
    folder.mkdir()
    before=memory()
    report={'environment':{'os':platform.platform(),'python':platform.python_version(),'cpu':platform.processor(),
                           'kiwipiepy':'0.24.0','workers':1},'before':before,'synthetic':{},'saved_raw_samples':[]}
    # The first long fixture includes cold Kiwi initialization in its C cost.
    names=['long_explanation']+[name for name in FIXTURES if name!='long_explanation']
    for name in names:report['synthetic'][name]=compare(FIXTURES[name])
    report['after_synthetic']=memory()
    path=ROOT/'data/workspace.sqlite3'
    if path.exists():
        con=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True);con.execute('PRAGMA query_only=ON')
        rows=con.execute("SELECT r.content,j.duration,j.revision FROM recognition_originals r JOIN jobs j ON j.id=r.job_id WHERE j.state='completed' ORDER BY j.finished DESC LIMIT 3").fetchall()
        con.close()
        for index,(content,duration,revision) in enumerate(rows,1):
            all_raw=json.loads(content);raw=all_raw[:100]
            record={'sample':index,'original_segment_count':len(all_raw),'sample_count':len(raw),
                    'has_word_times':sum(bool(s.get('words')) for s in raw),'user_revision_exists':revision>0,
                    'source':'recognition_originals only; saved_text not read','content_type':'unclassified'}
            try:record['comparison']=compare(raw,duration or None)
            except ValueError as exc:record['not_testable']=str(exc)
            report['saved_raw_samples'].append(record)
    report['after_all']=memory()
    (folder/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'report':str(folder.relative_to(ROOT)),'before':before,'after':report['after_all'],
        'synthetic':{k:{'A':v['A_auto']['count'],'C':v['C_adaptive']['count'],'changed':v['changed_original_count'],
                        'wall':v['adaptive_wall_seconds']} for k,v in report['synthetic'].items()},
        'saved':[{k:v for k,v in r.items() if k!='comparison'}|({'A':r['comparison']['A_auto']['count'],
          'C':r['comparison']['C_adaptive']['count'],'changed':r['comparison']['changed_original_count'],
          'wall':r['comparison']['adaptive_wall_seconds']} if 'comparison' in r else {}) for r in report['saved_raw_samples']]},ensure_ascii=True))


if __name__=='__main__':run()
