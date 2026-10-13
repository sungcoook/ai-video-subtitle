"""Follow-up timestamp/prompt diagnostics; experimental kwargs only."""
import argparse
import gc
import inspect
import json
import time
import types
from pathlib import Path

from tests.investigate_omission import BASE,write,row,metrics
import ctranslate2
from faster_whisper import WhisperModel
from backend.app.config import ROOT,Settings


def run(root):
    root=Path(root).resolve();assert root.is_relative_to(ROOT/'test_runs')
    report=json.loads((root/'summary.json').read_text(encoding='utf-8'))
    model=WhisperModel(str(Settings().model_path('turbo')),device='cpu',compute_type='int8',cpu_threads=4,local_files_only=True)
    original=model.generate_with_fallback;windows=[]
    def traced(self,encoder,prompt,tokenizer,options):
        caller=inspect.currentframe().f_back.f_locals
        result,avg,temp,compression=original(encoder,prompt,tokenizer,options)
        tokens=list(result.sequences_ids[0]);skip=options.no_speech_threshold is not None and result.no_speech_prob>options.no_speech_threshold
        if options.log_prob_threshold is not None and avg>options.log_prob_threshold:skip=False
        windows.append({'offset':caller.get('time_offset'),'prompt_tokens':len(prompt),'previous_tokens':len(caller.get('previous_tokens',[])),
            'tokens':tokens,'text':tokenizer.decode(tokens),'avg_logprob':avg,'no_speech_prob':result.no_speech_prob,
            'temperature':temp,'compression_ratio':compression,'skip_by_no_speech':skip})
        return result,avg,temp,compression
    model.generate_with_fallback=types.MethodType(traced,model)
    variants=[('korean_without_timestamps',{'without_timestamps':True}),
        ('korean_no_previous_without_timestamps',{'without_timestamps':True,'condition_on_previous_text':False}),
        ('korean_no_previous_without_timestamps_words',{'without_timestamps':True,'condition_on_previous_text':False,'word_timestamps':True})]
    for name,delta in variants:
        windows=[];ctranslate2.set_random_seed(1234);start=time.perf_counter()
        segments,info=model.transcribe(str(root/'first-90-seconds.mov'),**{**BASE,**delta})
        rows=[row(s) for s in segments];seconds=time.perf_counter()-start
        result={'rows':rows,'windows':windows,'info':info,'changed_options':delta,'metrics':metrics(rows,seconds,report['vad_speech'])}
        write(root/(name+'.json'),result)
        report['cases'][name]=result['metrics'];write(root/'summary.json',report)
        print('TIMESTAMP_EXPERIMENT',name,json.dumps(result['metrics'],ensure_ascii=False),flush=True)
    model=None;original=None;gc.collect()


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root');run(p.parse_args().root)
