"""Opt-in CPU experiment; never changes the production default or publishes runs.

Each invocation owns one model. Private input/output belongs under .state/.
Formatting checks are not semantic quality scores. No inference-time downloads.
"""
import argparse
from contextlib import closing
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import sqlite3
import sys
import threading
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
from backend.app.analysis_generation import encoded, korean
from backend.app.analysis_model import LlamaTextModel
from backend.app.analysis_model_spec import BASELINE,QWEN08,RUNTIME_TAG
from backend.app.analysis_schema import validate_source,snapshot_hash
from backend.app.analysis_validation import numbers
from backend.app.config import Settings
from backend.app.summary_context import prepare_chapters
from backend.app.summary_generation import generate,sentence_count,SAMPLING
from run_summary_quality import cases

PROFILES={'08b':QWEN08,'4b':BASELINE}
SCHEMA=dict(type='object',properties=dict(summary=dict(type='string',minLength=30,maxLength=4000)),
            required=['summary'],additionalProperties=False)
SENTENCE_SCHEMA=dict(type='object',properties=dict(sentences=dict(type='array',minItems=3,maxItems=10,
    items=dict(type='string',minLength=10,maxLength=800))),required=['sentences'],additionalProperties=False)
INSTRUCTION=('영상을 보지 않은 사람이 강의의 주제와 학습 내용을 이해하도록 전체 요약을 쓴다. '
 '제목은 구조 단서이고 사실 근거는 각 목차의 실제 자막이다. 모든 목차의 핵심 개념·원칙·실행 내용을 '
 '빠짐없이 반영하되 관련 내용은 통합한다. 제목 목록이나 목차별 요약을 쓰지 않는다. '
 '첫 문장은 전체 주제와 목적, 이후는 강의 전개 순서로 연결한다. '
 '완결된 한국어3~10문장, 한 문단, 객관적 설명체로 쓴다. 반복·일반적인 마무리·번호·마크다운·해설은 제외한다. '
 '원문 밖의 사실·효과·원인·수치·조건을 추측하지 않는다. 불완전 자막은 확인되는 내용만 자연스러운 문장으로 쓴다. '
 '내부 판단은 출력하지 않고 지정 JSON만 반환한다.\n목차와 실제 자막:\n')


def synthesis_prompt(source,chapters,version='v1'):
    data=packet(source,chapters)
    if version=='v1':return INSTRUCTION+encoded(data)
    n=len(chapters);chars=sum(len(r['text']) for r in data)
    target='3~4' if n<=3 else '4~6' if n<=6 else '5~8' if n<=10 else '7~10'
    if chars>4500:target='6~10'
    return ('강의 전체를 처음 접하는 사람에게 주제·학습내용·핵심을 설명하는 한국어 요약을 쓴다. '
        '모든 목차의 핵심을 실제 자막으로 확인한다. 핵심 정의와 중요한 분류·차이를 모두 반영한다. '
        '제목만 나열하거나 단순히 확인한다고 줄이지 말고 무엇을 어떻게 설명하는지 쓴다. '
        '도움·조치가 필요한 대상과 조건을 보존한다. 원문에 없는 효과·인과관계·전후 순서를 추가하지 않는다. '
        '첫 문장은 전체 주제·목적, 나머지는 실제 전개 순서로 자연스럽게 연결한다. 반복과 형식적 마무리는 뺀다. '
        f'목차{n}개, 권장{target}문장이다. 정보 밀도에 맞춰 조절하되 반드시3~10문장이다. '
        '한 문단·완결된 설명체로 쓰고 생각·번호·마크다운·해설 없이 지정 JSON만 반환한다. '
        '\n목차와 실제 자막:\n'+encoded(data))


def packet(source,chapters):
    source=validate_source(source,require_text=True);chapters=prepare_chapters(source,chapters)
    rows=[]
    for chapter in chapters:
        owned=set(chapter['owned_segment_ids'])
        rows.append(dict(id=chapter['id'],title=chapter['title'],
                         text=' '.join(s.text for s in source.segments if s.id in owned)))
    return rows


def assess(value,source):
    array=False
    if isinstance(value,dict) and set(value)=={'sentences'}:
        texts=value['sentences']
        if not isinstance(texts,list) or not 3<=len(texts)<=10 or any(not isinstance(t,str) or sentence_count(t)!=1 for t in texts):
            return dict(format_pass=False,reason='invalid_sentence_array')
        value=dict(summary=' '.join(texts));array=True
    if not isinstance(value,dict) or set(value)!={'summary'} or not isinstance(value['summary'],str):
        return dict(format_pass=False,reason='invalid_envelope')
    text=' '.join(value['summary'].split());count=sentence_count(text)
    try:korean(text,source.segments);language=True
    except Exception:language=False
    sentences=re.split(r'(?<=[.!?。！？])\s+',text)
    duplicate=len(set(sentences))!=len(sentences)
    outside=sorted(numbers(text)-numbers(' '.join(r.text for r in source.segments)))
    return dict(summary=text,sentence_count=count,sentence_array=array,language_pass=language,exact_duplicate=duplicate,
        outside_source_numbers=outside,format_pass=bool(3<=count<=10 and language and not duplicate
        and not re.search(r'```|^#|(?:^|\n)\s*\d+[.)]\s',value['summary'])),semantic_review='not_assessed')


def operational_active(root):
    database=root/'workspace/data/workspace.sqlite3'
    if not database.exists():return False
    with closing(sqlite3.connect(database.as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
        for table,states in (('jobs',"'processing'"),('analysis_runs',"'running'"),('summary_runs',"'running'")):
            if db.execute(f'SELECT count(*) FROM {table} WHERE state IN ({states})').fetchone()[0]:return True
    return False


def memory(pid):
    if os.name!='nt':return None
    import ctypes
    from ctypes import wintypes
    class Counters(ctypes.Structure):
        _fields_=[('cb',wintypes.DWORD),('faults',wintypes.DWORD)]+[(n,ctypes.c_size_t) for n in
            ('peak','working','paged_peak','paged','nonpaged_peak','nonpaged','pagefile','pagefile_peak')]
    # Independent function objects avoid changing the production sampler's
    # ctypes argtypes while that sampler is executing on the inference thread.
    kernel,psapi=ctypes.WinDLL('kernel32'),ctypes.WinDLL('psapi')
    kernel.OpenProcess.restype=wintypes.HANDLE
    kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    psapi.GetProcessMemoryInfo.argtypes=[wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD]
    handle=kernel.OpenProcess(0x0410,False,pid)
    if not handle:return None
    try:
        counters=Counters();counters.cb=ctypes.sizeof(counters)
        if psapi.GetProcessMemoryInfo(handle,ctypes.byref(counters),counters.cb):return counters.working
    finally:kernel.CloseHandle(handle)


class Monitor:
    def __init__(self,model,root):
        self.model,self.root=model,root;self.stop=threading.Event();self.busy=threading.Event()
        self.peak=0;self.samples=0;self.thread=threading.Thread(target=self.run,daemon=True)
    def run(self):
        next_check=0
        while not self.stop.wait(.25):
            process=self.model.process
            if process:
                a,b=memory(os.getpid()),memory(process.pid)
                if a is not None and b is not None:self.peak=max(self.peak,a+b);self.samples+=1
            if time.monotonic()>=next_check:
                next_check=time.monotonic()+2
                try:busy=operational_active(self.root)
                except sqlite3.Error:busy=True
                if busy:self.busy.set();self.model.close();return
    def close(self):self.stop.set();self.thread.join(5)


def run():
    parser=argparse.ArgumentParser()
    parser.add_argument('--model',required=True,choices=PROFILES)
    parser.add_argument('--real-input',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--models-dir',type=Path,default=ROOT/'models/text-analysis')
    parser.add_argument('--runtime',type=Path)
    parser.add_argument('--threads',type=int,default=16)
    parser.add_argument('--timeout',type=int,default=600)
    parser.add_argument('--case',choices=('all','real','many','noisy'),default='all')
    parser.add_argument('--mode',choices=('both','synthesis','production'),default='both')
    parser.add_argument('--prompt-version',choices=('v1','v2'),default='v1')
    parser.add_argument('--protocol',choices=('paragraph','sentences'),default='paragraph')
    args=parser.parse_args()
    if args.threads<1 or args.timeout<1:parser.error('threads/timeout must be positive')
    if args.output.exists():parser.error('Use a new output path to preserve previous measurements')
    if operational_active(ROOT):raise SystemExit('운영 추론 중이므로 평가를 시작하지 않았습니다.')
    inputs={k:cases()[k] for k in ('many','noisy')}
    if args.real_input:
        data=json.loads(args.real_input.read_text(encoding='utf-8'))
        source=validate_source(data['source'],require_text=True)
        if snapshot_hash(source)!=data['source_hash']:raise ValueError('Pinned source hash differs')
        inputs={'real':(source,prepare_chapters(source,data['chapters'])),**inputs}
    spec=replace(PROFILES[args.model],temperature=.2,top_p=.8,top_k=20,presence_penalty=.2)
    settings=Settings(root=ROOT);settings.cpu_threads=args.threads
    model=LlamaTextModel(settings,spec=spec);model.model=args.models_dir/spec.filename
    if args.runtime:model.binary=args.runtime
    report=dict(experiment='whole-summary-model-comparison-v1',platform=platform.platform(),
        model=spec.identity,filename=spec.filename,expected_bytes=spec.expected_bytes,runtime=RUNTIME_TAG,
        threads=args.threads,sampling={**SAMPLING,'top_k':20,'seed':42},context_tokens=spec.context_tokens,
        output_tokens=spec.max_output_tokens,prompt_version=args.prompt_version,protocol=args.protocol,
        production_default_changed=False,semantic_quality_assessed=False,runs=[])
    observed=[];responses=[];original=model.generate;original_request=model.request
    def observe(*values,**options):
        value=original(*values,**options);observed.append(value);return value
    model.generate=observe
    def observe_request(path,*values,**options):
        value=original_request(path,*values,**options)
        if path=='/v1/chat/completions':
            responses.append(dict(choices=value.get('choices'),usage=value.get('usage')))
        return value
    model.request=observe_request
    def save():
        args.output.parent.mkdir(parents=True,exist_ok=True)
        temporary=args.output.with_suffix(args.output.suffix+'.tmp')
        temporary.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');temporary.replace(args.output)
    schedule=[('synthesis',k) for k in inputs]+[('production','real' if 'real' in inputs else 'many')]
    schedule=[(mode,name) for mode,name in schedule if (args.case=='all' or name==args.case)
              and (args.mode=='both' or mode==args.mode)]
    if not schedule:parser.error('No matching case/mode; real requires --real-input')
    try:
        for mode,name in schedule:
            if operational_active(ROOT):raise RuntimeError('운영 추론이 시작되어 평가를 중단했습니다.')
            source,chapters=inputs[name];before=dict(model.metrics);start=time.monotonic();first=len(observed);first_response=len(responses)
            monitor=Monitor(model,ROOT);model.deadline=start+args.timeout
            row=dict(mode=mode,case=name,status='running',source_hash=snapshot_hash(source),
                chapters=len(chapters),cues=len(source.segments),cold_process=model.process is None)
            report['runs'].append(row);save();monitor.thread.start()
            def check():
                if monitor.busy.is_set():raise RuntimeError('운영 추론이 시작되어 평가를 중단했습니다.')
                if time.monotonic()>model.deadline:raise TimeoutError('Evaluation deadline exceeded')
            print(f"{args.model} {mode}/{name}: start",flush=True)
            try:
                if mode=='production':
                    result=generate(source,model,check,chapters=chapters)
                    row.update(status='completed',result=result,checks=assess(dict(summary=result['summary']),source))
                else:
                    model.start(check);prompt=synthesis_prompt(source,chapters,args.prompt_version)
                    row['input_tokens']=model.token_count(prompt)
                    row['prompt_sha256']=hashlib.sha256(prompt.encode()).hexdigest()
                    save();print(f"{args.model} {mode}/{name}: input {row['input_tokens']} tokens",flush=True)
                    schema=SCHEMA if args.protocol=='paragraph' else SENTENCE_SCHEMA
                    row['schema_sha256']=hashlib.sha256(encoded(schema).encode()).hexdigest()
                    value=model.generate_summary(prompt,schema,check);checks=assess(value,source)
                    row.update(status='completed' if checks['format_pass'] else 'invalid',result=value,checks=checks)
            except Exception as exc:row.update(status='failed',error=str(exc),code=getattr(exc,'code',type(exc).__name__))
            finally:
                monitor.close();model._record_memory()
                row.update(seconds=time.monotonic()-start,model_outputs=observed[first:],raw_responses=responses[first_response:],metrics={
                    k:v-before.get(k,0) if k in ('calls','load_seconds','generation_seconds','prompt_tokens','completion_tokens') else v
                    for k,v in model.metrics.items()},sampled_parent_model_peak_bytes=monitor.peak or None,memory_samples=monitor.samples)
                save()
            print(f"{args.model} {mode}/{name}: {row['status']} {row['seconds']:.3f}s",flush=True)
            if monitor.busy.is_set():break
    finally:model.close()
    return 0 if all(r['status']=='completed' for r in report['runs']) else 1


if __name__=='__main__':raise SystemExit(run())
