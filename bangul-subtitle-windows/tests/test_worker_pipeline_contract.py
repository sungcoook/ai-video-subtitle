"""Per-job worker traces captured before extraction; no native inference/render."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from backend.app.config import Settings
from backend.app.store import Store, DomainError, JobStopped
from backend.app.worker import Worker

def trace_case(policy):
    trace=[]
    with tempfile.TemporaryDirectory() as directory:
        root=Path(directory);source=root/'synthetic.mp4';source.write_bytes(b'never decoded')
        store=Store(root/'data/workspace.sqlite3');settings=Settings(root=root)
        count=2 if policy in ('success','stop') else 1
        bid=store.register([dict(id=f'job-{i}',name=f'영상{i}.mp4',relative_path=f'영상{i}.mp4',path=source,digest='a'*64,duration=1) for i in range(count)])
        store.start(bid,'turbo');worker=Worker(store,settings)
        phase=worker.set_phase
        def set_phase(jid,name,progress=False):
            trace.append(['phase',jid,name,progress]);return phase(jid,name,progress)
        def load(name,repo=None):
            trace.append(['load',name,repo]);worker.model_name=name
            return model
        class Checkpoint:
            def open(self,job,options,create=False):
                trace.append(['open',job['id'],options,create])
                if policy=='invalid':raise DomainError('합성 체크포인트 오류',409)
            def transcribe(self,model,job,options,check,phase):
                trace.append(['transcribe',job['id']]);phase('transcription')
                if policy=='stop':store.request_stop(bid);raise JobStopped()
                return [dict(start=.1,end=.8,text='합성 자막')]
            def cleanup_completed(self,jid):trace.append(['cleanup',jid])
        class Iterator:
            def __init__(self):self.done=False
            def __iter__(self):return self
            def __next__(self):
                if self.done:raise StopIteration
                self.done=True;return SimpleNamespace(start=.1,end=.8,text=' 합성 자막 ',words=None)
            def close(self):trace.append(['generator_close'])
        def transcribe(path,**options):trace.append(['iterator_options',options]);return Iterator(),SimpleNamespace(duration=1)
        model=SimpleNamespace(transcribe=transcribe) if policy=='iterator' else SimpleNamespace(feature_extractor=object())
        def manager(store_arg,settings_arg,job):trace.append(['manager',job['id']]);return Checkpoint()
        complete=store.complete;acknowledge=store.acknowledge_stop;fail=store.fail_job;finish=store.finish_batch
        def completed(jid,segments):trace.append(['complete',jid,[dict(s) for s in segments]]);return complete(jid,segments)
        def stopped(jid):trace.append(['acknowledge_stop',jid]);return acknowledge(jid)
        def failed(jid,message):trace.append(['failed',jid,message]);return fail(jid,message)
        def finished(batch):trace.append(['finish_batch']);return finish(batch)
        with patch.object(worker,'set_phase',side_effect=set_phase),patch.object(worker,'load_model',side_effect=load):
            with patch('backend.app.worker.require_audio_track',side_effect=lambda path:trace.append(['require_audio'])):
                with patch('backend.app.checkpoints.checkpoint_manager',side_effect=manager):
                    with patch.object(store,'complete',side_effect=completed),patch.object(store,'acknowledge_stop',side_effect=stopped),patch.object(store,'fail_job',side_effect=failed),patch.object(store,'finish_batch',side_effect=finished):
                        worker.batch(bid)
        batch=store.batch(bid)
        jobs=[dict(id=j['id'],state=j['state'],error=j['error'],processed=j['processed'],progress=j['progress']) for j in batch['jobs']]
        originals={j['id']:store.result(j['id'])['recognition_original'] for j in batch['jobs'] if j['state']=='completed'}
        return dict(trace=trace,state=batch['state'],jobs=jobs,originals=originals)

class WorkerPipelineTests(unittest.TestCase):
    def compare(self,policy):
        fixture=json.loads((Path(__file__).parent/'fixtures/worker_pipeline_baseline.json').read_text(encoding='utf-8'))
        self.assertEqual(trace_case(policy),fixture[policy])
    def test_confirmed_checkpoint_jobs_keep_phase_save_cleanup_order(self):self.compare('success')
    def test_stop_acknowledges_before_next_job_and_finishes_batch(self):self.compare('stop')
    def test_checkpoint_error_precedes_model_load_and_keeps_message(self):self.compare('invalid')
    def test_legacy_injected_iterator_is_closed_after_save(self):self.compare('iterator')

if __name__=='__main__':unittest.main()
