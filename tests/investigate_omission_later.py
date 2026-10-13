"""Independent 45-second missing-region check; no production changes."""
import argparse
import gc
import inspect
import json
import sqlite3
import subprocess
import time
import types
from pathlib import Path

from tests.investigate_omission import BASE,write,row,metrics,intersection,subtract
import ctranslate2
from faster_whisper import WhisperModel
from faster_whisper.audio import decode_audio
from faster_whisper.vad import VadOptions,get_speech_timestamps
from backend.app.config import ROOT,Settings,LEGACY_MODEL_REPOS


def run(root):
    root=Path(root).resolve();assert root.is_relative_to(ROOT/'test_runs')
    with sqlite3.connect('file:data/workspace.sqlite3?mode=ro',uri=True) as db:
        source=db.execute('SELECT path FROM jobs WHERE id=?',('134dc73e6b7f451c8197847fb0391049',)).fetchone()[0]
    clip=root/'later-135-to180.mov'
    subprocess.run([Settings().ffmpeg(),'-hide_banner','-loglevel','error','-nostdin','-n','-ss','135','-i',source,'-t','45',
        '-map','0:v:0','-map','0:a:0','-c:v','copy','-c:a','pcm_s16le','-ar','16000','-ac','1',str(clip)],check=True,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    audio=decode_audio(str(clip));speech=[[135+s['start']/16000,135+s['end']/16000] for s in get_speech_timestamps(audio,VadOptions())]
    report={'source_start':135,'source_end':180,'decoded_audio_seconds':len(audio)/16000,'vad_speech':speech,'cases':{}}
    variants=[('small',Settings().model_path('small'),{}),('original_turbo',Settings().model_path('turbo',LEGACY_MODEL_REPOS['turbo']),{}),
        ('korean_turbo',Settings().model_path('turbo'),{})]
    for label,path,_ in variants:
        model=WhisperModel(str(path),device='cpu',compute_type='int8',cpu_threads=4,local_files_only=True)
        original=model.generate_with_fallback;windows=[]
        def traced(self,encoder,prompt,tokenizer,options):
            parent=inspect.currentframe().f_back.f_locals
            result,avg,temp,compression=original(encoder,prompt,tokenizer,options)
            windows.append({'offset':parent.get('time_offset'),'prompt_tokens':len(prompt),'generated_tokens':len(result.sequences_ids[0]),
                'text':tokenizer.decode(result.sequences_ids[0]),'avg_logprob':avg,'no_speech_prob':result.no_speech_prob,'temperature':temp})
            return result,avg,temp,compression
        model.generate_with_fallback=types.MethodType(traced,model)
        experiments=[(label,{})]
        if label=='korean_turbo':experiments.append(('korean_combined',{'condition_on_previous_text':False,'without_timestamps':True,'word_timestamps':True}))
        for name,changes in experiments:
            windows=[];ctranslate2.set_random_seed(1234);started=time.perf_counter()
            segments,info=model.transcribe(str(clip),**{**BASE,**changes});rows=[row(s) for s in segments]
            seconds=time.perf_counter()-started
            for r in rows:r['start']+=135;r['end']+=135
            record={'rows':rows,'windows':windows,'info':info,'changes':changes,'metrics':metrics(rows,seconds,speech)}
            write(root/('later_'+name+'.json'),record);report['cases'][name]=record['metrics'];write(root/'later-summary.json',report)
            print('LATER_TEST',name,json.dumps(record['metrics'],ensure_ascii=False),flush=True)
        model=None;original=None;gc.collect()
    reference=intersection(intersection(report['cases']['small']['ranges'],report['cases']['original_turbo']['ranges']),speech)
    report['cross_model_speech_reference']=reference
    for case in report['cases'].values():case['cross_model_uncovered_candidates']=subtract(reference,case['ranges'])
    write(root/'later-summary.json',report)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root');run(p.parse_args().root)
