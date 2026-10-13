"""Read-only production investigation; short offline experiments in test_runs only."""
import argparse
import dataclasses
import gc
import hashlib
import inspect
import json
import math
import os
import sqlite3
import subprocess
import time
import types
from pathlib import Path

os.environ['HF_HUB_OFFLINE']='1'
os.environ['TRANSFORMERS_OFFLINE']='1'

import av
import ctranslate2
import numpy as np
from fastapi.testclient import TestClient
from faster_whisper import WhisperModel
from faster_whisper.audio import decode_audio
from faster_whisper.vad import VadOptions,get_speech_timestamps
from backend.app.config import ROOT,Settings,MODEL_REPOS,LEGACY_MODEL_REPOS
from backend.app.main import create_app
from backend.app.segmentation import regroup

BASE={'language':'ko','task':'transcribe','beam_size':5,'vad_filter':True,'word_timestamps':False}


def clean(value):
    if dataclasses.is_dataclass(value):return clean(dataclasses.asdict(value))
    if isinstance(value,dict):return {str(k):clean(v) for k,v in value.items()}
    if isinstance(value,(tuple,list)):return [clean(v) for v in value]
    if isinstance(value,np.generic):return clean(value.item())
    if isinstance(value,float) and not math.isfinite(value):return str(value)
    if isinstance(value,Path):return str(value)
    return value


def write(path,value):path.write_text(json.dumps(clean(value),ensure_ascii=False,indent=2),encoding='utf-8')


def row(segment):
    return {k:clean(getattr(segment,k)) for k in ['id','seek','start','end','text','tokens','temperature',
        'avg_logprob','compression_ratio','no_speech_prob','words']}


def merged(intervals):
    result=[]
    for start,end in sorted(intervals):
        if end<=start:continue
        if result and start<=result[-1][1]+.05:result[-1][1]=max(end,result[-1][1])
        else:result.append([start,end])
    return result


def intersection(a,b):
    return merged([[max(x,u),min(y,v)] for x,y in a for u,v in b if max(x,u)<min(y,v)])


def subtract(a,b):
    result=[]
    for start,end in a:
        cursor=start
        for x,y in merged(b):
            if y<=cursor or x>=end:continue
            if x>cursor:result.append([cursor,min(end,x)])
            cursor=max(cursor,y)
            if cursor>=end:break
        if cursor<end:result.append([cursor,end])
    return [[round(x,3),round(y,3)] for x,y in result if y-x>=.5]


def metrics(rows,seconds,speech):
    coverage=merged([[s['start'],s['end']] for s in rows])
    return {'segments':len(rows),'characters':sum(len(s['text'].strip()) for s in rows),
        'first_start':rows[0]['start'] if rows else None,'last_end':rows[-1]['end'] if rows else None,
        'transcribe_seconds':seconds,'ranges':coverage,'vad_speech_uncovered_candidates':subtract(speech,coverage)}


def run(root):
    root=Path(root).resolve();assert root.is_relative_to(ROOT/'test_runs')
    root.mkdir(parents=True,exist_ok=True)
    settings=Settings(root=root/'web')
    with sqlite3.connect('file:data/workspace.sqlite3?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        source_job=dict(db.execute('SELECT * FROM jobs WHERE id=?',('134dc73e6b7f451c8197847fb0391049',)).fetchone())
    source=Path(source_job['path'])
    source_hash=hashlib.sha256(source.read_bytes()).hexdigest();assert source_hash==source_job['digest']
    clip=root/'first-90-seconds.mov'
    if not clip.exists():
        subprocess.run([Settings().ffmpeg(),'-hide_banner','-loglevel','error','-nostdin','-n','-i',str(source),
            '-t','90','-map','0:v:0','-map','0:a:0','-c:v','copy','-c:a','pcm_s16le','-ar','16000','-ac','1',str(clip)],
            check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    audio=decode_audio(str(clip));duration=len(audio)/16000
    chunks=get_speech_timestamps(audio,VadOptions(),sampling_rate=16000)
    speech=[[s['start']/16000,s['end']/16000] for s in chunks]
    defaults={k:v.default for k,v in inspect.signature(WhisperModel.transcribe).parameters.items()
        if k not in ('self','audio') and v.default is not inspect.Parameter.empty}
    report={'source_job_id':source_job['id'],'source_digest':source_hash,'source_video_seconds':source_job['duration'],
        'clip_start':0,'clip_video_seconds':90,'decoded_audio_seconds':duration,'sampling_rate':16000,'audio_sha256':hashlib.sha256(audio.tobytes()).hexdigest(),
        'base_explicit_options':BASE,'library_defaults':defaults,'vad_defaults':VadOptions(),'vad_speech':speech,'cases':{},'models':{}}
    with av.open(str(source)) as container:
        stream=container.streams.audio[0]
        report['source_audio_seconds']=float(stream.duration*stream.time_base) if stream.duration else None
        report['source_audio_channels']=stream.codec_context.channels
        report['source_audio_rate']=stream.codec_context.sample_rate
    paths={'small':Settings().model_path('small'),'original_turbo':Settings().model_path('turbo',LEGACY_MODEL_REPOS['turbo']),
        'korean_turbo':Settings().model_path('turbo')}
    protected={p:(p.stat().st_size,p.stat().st_mtime_ns) for folder in paths.values() for p in folder.rglob('*') if p.is_file()}
    state={'windows':None}
    for name,path in paths.items():
        print('MODEL_LOAD',name,flush=True)
        started=time.perf_counter()
        model=WhisperModel(str(path),device='cpu',compute_type='int8',cpu_threads=4,local_files_only=True)
        report['models'][name]={'path':str(path),'load_seconds':time.perf_counter()-started,'compute_type':model.model.compute_type,
            'max_length':model.max_length,'feature_chunk_seconds':model.feature_extractor.chunk_length}
        original_generate=model.generate_with_fallback
        def traced(self,encoder,prompt,tokenizer,options):
            parent=inspect.currentframe().f_back.f_locals
            result,avg,temp,cr=original_generate(encoder,prompt,tokenizer,options)
            tokens=result.sequences_ids[0]
            skip=options.no_speech_threshold is not None and result.no_speech_prob>options.no_speech_threshold
            if options.log_prob_threshold is not None and avg>options.log_prob_threshold:skip=False
            state['windows'].append({'time_offset_after_vad':parent.get('time_offset'),'window_duration':parent.get('segment_duration'),
                'seek_frames':parent.get('seek'),'prompt_tokens':len(prompt),'previous_tokens':len(parent.get('previous_tokens',[])),
                'generated_tokens':len(tokens),'decoded_text':tokenizer.decode(tokens),'avg_logprob':avg,'temperature':temp,
                'compression_ratio':cr,'no_speech_prob':result.no_speech_prob,'skip_by_no_speech':skip,
                'timestamp_token_count':sum(t>=tokenizer.timestamp_begin for t in tokens),
                'eot':tokenizer.eot,'tokens':list(tokens)})
            return result,avg,temp,cr
        model.generate_with_fallback=types.MethodType(traced,model)

        def direct(case,changes=None,input_audio=None,offset=0):
            options={**BASE,**(changes or {})};state['windows']=[];ctranslate2.set_random_seed(1234)
            started=time.perf_counter()
            segments,info=model.transcribe(str(clip) if input_audio is None else input_audio,**options)
            rows=[row(s) for s in segments]
            seconds=time.perf_counter()-started
            for item in rows:item['start']+=offset;item['end']+=offset
            result={'rows':rows,'windows':state['windows'],'info':info,'options':options,'metrics':metrics(rows,seconds,speech)}
            write(root/(case+'.json'),result);report['cases'][case]=result['metrics'];write(root/'summary.json',report)
            print('CASE_DONE',case,json.dumps(result['metrics'],ensure_ascii=False),flush=True)
            return rows,result

        rows,baseline=direct(name+'_direct')
        # Use the same real model in an isolated app; legacy Turbo starts with its historical ID.
        class Adapter:
            def transcribe(self,path,**options):
                assert hashlib.sha256(Path(path).read_bytes()).hexdigest()==hashlib.sha256(clip.read_bytes()).hexdigest()
                assert hashlib.sha256(decode_audio(path).tobytes()).hexdigest()==report['audio_sha256']
                assert options=={'language':'ko','task':'transcribe','beam_size':5,'vad_filter':True}
                state['windows']=[];ctranslate2.set_random_seed(1234)
                return model.transcribe(path,**options)
        started=time.perf_counter()
        with TestClient(create_app(settings,model_factory=lambda _:Adapter())) as client:
            token=client.get('/api/config').json()['token'];headers={'X-Workspace-Token':token}
            with clip.open('rb') as stream:
                response=client.post('/api/uploads',headers=headers,files=[('files',(clip.name,stream,'video/quicktime'))])
            assert response.status_code==200
            batch=response.json()['batch'];bid=batch['id'];jid=batch['jobs'][0]['id']
            if name=='original_turbo':
                client.app.state.store.start(bid,'turbo');client.app.state.worker.submit_batch(bid)
            else:
                response=client.post(f'/api/batches/{bid}/start',headers=headers,json={'model':'small' if name=='small' else 'turbo'})
                assert response.status_code==200
            client.app.state.worker.queue.join()
            result=client.get(f'/api/videos/{jid}/subtitles').json()
            assert result['job']['state']=='completed',result['job']['error']
            web=result['recognition_original']
            exact=[(r['start'],r['end'],r['text'].strip()) for r in rows]==[(r['start'],r['end'],r['text']) for r in web]
            m=metrics(web,result['job']['finished']-result['job']['started'],speech)
            m['raw_direct_equals_web']=exact
            m['canonical_characters']=sum(len(s['original_text']) for s in result['segments'])
            m['repo_id']=result['job']['model_repo']
            report['cases'][name+'_web']=m
            write(root/(name+'_web.json'),{'result':result,'windows':state['windows'],'metrics':m})
            print('WEB_DONE',name,json.dumps(m,ensure_ascii=False),flush=True)
        write(root/'summary.json',report)
        if name=='korean_turbo':
            for label,changes in [('vad_off',{'vad_filter':False}),('no_speech_off',{'no_speech_threshold':None}),
                    ('no_previous',{'condition_on_previous_text':False}),('no_logprob_threshold',{'log_prob_threshold':None}),
                    ('no_compression_threshold',{'compression_ratio_threshold':None})]:
                direct('korean_'+label,changes)
            # Independent short calls preserve the same source samples; no full-video rerun.
            all_rows=[];elapsed=0
            for index,start in enumerate(range(0,len(audio),30*16000)):
                r,record=direct('korean_independent30_'+str(index),input_audio=audio[start:start+30*16000],offset=start/16000)
                all_rows.extend(r);elapsed+=record['metrics']['transcribe_seconds']
            report['cases']['korean_independent30_combined']=metrics(all_rows,elapsed,speech)
            write(root/'korean_independent30_combined.json',{'rows':all_rows,'metrics':report['cases']['korean_independent30_combined']})
            for unit in [None,3,5,7,10]:
                canonical,timing=regroup(baseline['rows'],unit)
                normalize=lambda seq:''.join(''.join(s['text'].split()) for s in seq)
                assert normalize(canonical)==normalize(baseline['rows'])
                report.setdefault('postprocessing',{})[str(unit)]={'count':len(canonical),'text_preserved':True,'timing':timing}
            direct('korean_word_timestamps',{'word_timestamps':True})
        model=None;original_generate=None;gc.collect()
    reference=intersection(intersection(report['cases']['small_direct']['ranges'],report['cases']['original_turbo_direct']['ranges']),speech)
    report['speech_reference_method']='VAD intersect Small and original Turbo coverage; not a human ground-truth transcript.'
    report['cross_model_speech_reference']=reference
    for case,result in report['cases'].items():result['cross_model_uncovered_candidates']=subtract(reference,result['ranges'])
    report['source_hash_unchanged']=hashlib.sha256(source.read_bytes()).hexdigest()==source_hash
    report['model_files_unchanged']=all((p.stat().st_size,p.stat().st_mtime_ns)==stamp for p,stamp in protected.items())
    assert report['source_hash_unchanged'] and report['model_files_unchanged']
    write(root/'summary.json',report)
    print('INVESTIGATION_COMPLETE',root/'summary.json',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('root');run(parser.parse_args().root)
