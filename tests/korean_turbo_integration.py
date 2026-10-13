"""Short offline comparison on the existing Korean video, isolated API data."""
import argparse
import gc
import hashlib
import json
import os
import ipaddress
import re
import socket
import subprocess
import time
from difflib import SequenceMatcher
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend.app.config import ROOT, Settings, MODEL_REPOS, LEGACY_MODEL_REPOS
from backend.app.main import create_app
from backend.app.segmentation import regroup
from backend.app.store import export_text
from backend.app.worker import Worker


def run(root,seconds):
    root=Path(root).resolve()
    assert root.is_relative_to(ROOT/'test_runs')
    root.mkdir(parents=True,exist_ok=True)
    source=ROOT/'test_video.mp4'
    original_hash=hashlib.sha256(source.read_bytes()).hexdigest()
    settings=Settings(root=root)
    paths={'korean':settings.model_path('turbo'),'original':settings.model_path('turbo',LEGACY_MODEL_REPOS['turbo'])}
    assert all(paths.values())
    protected={p:(p.stat().st_size,p.stat().st_mtime_ns) for folder in paths.values() for p in folder.iterdir() if p.is_file()}
    protected.update({p:(p.stat().st_size,p.stat().st_mtime_ns) for p in (ROOT/'result').rglob('*') if p.is_file()})
    clip=root/'korean-test-clip.mp4'
    subprocess.run([settings.ffmpeg(),'-hide_banner','-loglevel','error','-nostdin','-n','-i',str(source),
        '-t',str(seconds),'-map','0:v:0','-map','0:a:0','-c','copy',str(clip)],check=True,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    os.environ['HF_HUB_OFFLINE']='1';os.environ['TRANSFORMERS_OFFLINE']='1'
    from faster_whisper import WhisperModel
    timing={}
    original_load=Worker.load_model
    original_transcribe=WhisperModel.transcribe
    def loaded(worker,*args,**kwargs):
        started=time.perf_counter();model=original_load(worker,*args,**kwargs)
        timing['load_seconds']=time.perf_counter()-started
        timing['device']=model.model.device
        timing['actual_compute_type']=model.model.compute_type
        return model
    def transcribed(model,*args,**kwargs):
        assert kwargs['language']=='ko' and kwargs['task']=='transcribe'
        timing['transcribe_options']=kwargs
        started=time.perf_counter()
        segments,info=original_transcribe(model,*args,**kwargs)
        def measured():
            try:yield from segments
            finally:timing['transcribe_seconds']=time.perf_counter()-started
        return measured(),info
    report={'clip_seconds':seconds,'offline':True,'cpu_threads':settings.cpu_threads,'reference_transcript_available':False}
    # Windows asyncio uses loopback sockets internally; external connections fail.
    original_connect=socket.socket.connect
    def offline_connect(sock,address):
        if isinstance(address,tuple) and ipaddress.ip_address(address[0]).is_loopback:
            return original_connect(sock,address)
        raise AssertionError('Inference attempted external network access')
    with patch('socket.socket.connect',new=offline_connect):
        with patch.object(Worker,'load_model',loaded),patch.object(WhisperModel,'transcribe',transcribed):
            app=create_app(settings)
            with TestClient(app,raise_server_exceptions=False) as client:
                config=client.get('/api/config').json();headers={'X-Workspace-Token':config['token']}
                with clip.open('rb') as stream:
                    response=client.post('/api/uploads',headers=headers,files=[('files',('korean-test-clip.mp4',stream,'video/mp4'))])
                assert response.status_code==200
                batch=response.json()['batch'];bid=batch['id'];jid=batch['jobs'][0]['id']
                response=client.post(f'/api/batches/{bid}/start',headers=headers,json={'model':'turbo','interval_seconds':5})
                assert response.status_code==200,response.text
                print('KOREAN_TURBO_INFERENCE_STARTED',flush=True)
                deadline=time.monotonic()+600
                progress=[]
                while time.monotonic()<deadline:
                    batch=client.get(f'/api/batches/{bid}').json()
                    if not progress or progress[-1]['progress']!=batch['progress']:
                        progress.append({'state':batch['state'],'progress':batch['progress']})
                    if batch['state']!='running':break
                    time.sleep(.25)
                assert batch['state']=='completed',batch['jobs'][0].get('error')
                result=client.get(f'/api/videos/{jid}/subtitles').json()
                assert result['job']['model_repo']==MODEL_REPOS['turbo']
                assert result['segments'] and any(re.search('[\uac00-\ud7a3]',s['saved_text']) for s in result['segments'])
                assert all(0<=s['start']<=s['end'] for s in result['segments'])
                expected,_=regroup(result['recognition_original'],5)
                assert [(s['start'],s['end'],s['original_text']) for s in result['segments']]==[(s['start'],s['end'],s['text']) for s in expected]
                report['korean']={**timing,'repo_id':MODEL_REPOS['turbo'],'revision':result['job']['model_revision'],
                    'segment_count':len(result['segments']),'recognition_segment_count':len(result['recognition_original']),
                    'job_seconds':result['job']['finished']-result['job']['started'],'progress':progress,'job_id':jid,'batch_id':bid}
                assert timing['device']=='cpu' and timing['actual_compute_type'].startswith('int8')
                (root/'korean-original-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
                first=result['segments'][0]
                changed=first['saved_text']+' [검수 시험]'
                response=client.put(f'/api/videos/{jid}/subtitles',headers=headers,json={'revision':0,'changes':[{'id':first['id'],'text':changed}]})
                assert response.status_code==200
                saved=response.json()
                assert saved['segments'][0]['original_text']==first['original_text']
                assert [(s['start'],s['end']) for s in saved['segments']]==[(s['start'],s['end']) for s in result['segments']]
                for fmt in ['txt','srt','vtt','smi']:
                    response=client.get(f'/api/videos/{jid}/download?format={fmt}')
                    assert response.status_code==200
                    assert response.content==export_text(saved['segments'],fmt)
                    (root/f'korean-saved.{fmt}').write_bytes(response.content)
                report['save_timestamps_four_downloads_preserved']=True
            app.state.worker.model=None;gc.collect()
        print('KOREAN_TURBO_PASSED',json.dumps(timing),flush=True)
        print('ORIGINAL_TURBO_COMPARISON_STARTED',flush=True)
        started=time.perf_counter()
        model=WhisperModel(str(paths['original']),device='cpu',compute_type='int8',local_files_only=True,cpu_threads=settings.cpu_threads)
        load_seconds=time.perf_counter()-started
        started=time.perf_counter()
        segments,info=model.transcribe(str(clip),language='ko',task='transcribe',beam_size=5,vad_filter=True,word_timestamps=True)
        rows=[]
        for segment in segments:
            item={'start':segment.start,'end':segment.end,'text':segment.text.strip()}
            if segment.words:item['words']=[{'start':w.start,'end':w.end,'word':w.word} for w in segment.words]
            if item['text']:rows.append(item)
        transcribe_seconds=time.perf_counter()-started
        assert rows
        report['original']={'repo_id':LEGACY_MODEL_REPOS['turbo'],'load_seconds':load_seconds,
            'transcribe_seconds':transcribe_seconds,'recognition_segment_count':len(rows),'actual_compute_type':model.model.compute_type}
        (root/'original-turbo-result.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
        canonical,_=regroup(rows,5)
        for fmt in ['txt','srt']:
            (root/f'original-turbo.{fmt}').write_bytes(export_text([dict(s,saved_text=s['text']) for s in canonical],fmt))
        model=None;gc.collect()
    a=''.join(s['text'] for s in result['recognition_original']);b=''.join(s['text'] for s in rows)
    report['output_text_similarity']=SequenceMatcher(None,re.sub(r'\s+','',a),re.sub(r'\s+','',b)).ratio()
    report['accuracy_claim']='No ground truth; output agreement and timing are not accuracy measurements.'
    assert hashlib.sha256(source.read_bytes()).hexdigest()==original_hash
    assert all(p.exists() and (p.stat().st_size,p.stat().st_mtime_ns)==state for p,state in protected.items())
    report['original_video_result_and_model_files_preserved']=True
    (root/'comparison.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print('KOREAN_TURBO_COMPARISON_PASS',root/'comparison.json',flush=True)
    print('TIMINGS',json.dumps({'korean':report['korean'],'original':report['original'],'similarity':report['output_text_similarity']}),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('run_dir');parser.add_argument('--seconds',type=int,default=20)
    args=parser.parse_args();run(args.run_dir,args.seconds)
