"""Bounded audio retries preserve saved data and run through the worker queue."""
import math
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
import wave
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient
from backend.app.clip_retry import ClipRetries, decode_clip
from backend.app.config import Settings
from backend.app.errors import DomainError
from backend.app.main import create_app


class FakeStore:
    def __init__(self,path):
        self.path=path;self.revision=0
        self.row=dict(id='cue-1',start=20.,end=23.,saved_text='잘못된 원문')
        self.job_data=dict(id='job-1',state='completed',revision=0,duration=60.,model='turbo',model_repo='repo')
    def result(self,jid):
        return dict(job=dict(self.job_data,revision=self.revision),segments=[dict(self.row)])
    def job(self,jid):return dict(self.job_data,path=str(self.path))


class FakeWorker:
    def __init__(self):self.stop_event=threading.Event();self.requests=[];self.model=None
    def ensure_available(self):pass
    def submit_clip_retry(self,rid):self.requests.append(rid)
    def load_model(self,*args):return self.model


class ClipRetryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'sample.wav'
        with wave.open(str(self.path),'wb') as out:
            out.setnchannels(1);out.setsampwidth(2);out.setframerate(16000)
            t=np.arange(16000*5)/16000
            out.writeframes((np.sin(t*2*math.pi*440)*12000).astype('<i2').tobytes())
        self.store=FakeStore(self.path);self.worker=FakeWorker();self.service=ClipRetries(self.store,self.worker)

    def test_audio_clip_uses_actual_bounded_timeline(self):
        value=decode_clip(self.path,1.1,2.4)
        self.assertEqual(len(value),20800)
        expected=np.sin(np.arange(20800)/16000*2*math.pi*440+1.1*2*math.pi*440)*(12000/32768)
        self.assertLess(np.mean(np.abs(value-expected)),.001)

    def test_candidate_uses_selected_word_times_without_writing_source(self):
        m=SimpleNamespace(transcribe=lambda *a,**kw:([SimpleNamespace(text='앞 설명 선택 단어 뒤 설명',words=[
            SimpleNamespace(start=14.0,end=14.5,word=' 앞'),
            SimpleNamespace(start=15.3,end=16.,word=' 선택'),
            SimpleNamespace(start=16.,end=17.,word=' 단어'),
            SimpleNamespace(start=18.,end=19.,word=' 뒤')])],None))
        self.worker.model=m;before=dict(self.store.row)
        result=self.service.request('job-1',0,'cue-1');self.assertEqual(self.worker.requests,[result['id']])
        with patch('backend.app.clip_retry.decode_clip',return_value=np.zeros(16000)) as decoder:
            self.service.execute(result['id'])
        value=self.service.status(result['id']);self.assertEqual(value['status'],'completed')
        self.assertEqual(value['result']['candidate'],'선택 단어')
        self.assertEqual(value['result']['context'],'앞 설명 선택 단어 뒤 설명')
        self.assertEqual(decoder.call_args.args[1:],(5.,38.))
        self.assertEqual(self.store.row,before)

    def test_stale_revision_and_unknown_cue_fail_before_queue(self):
        for revision,cue in [(1,'cue-1'),(0,'missing')]:
            with self.assertRaises(DomainError):self.service.request('job-1',revision,cue)
        self.assertEqual(self.worker.requests,[])

    def test_source_change_during_inference_never_publishes_candidate(self):
        def transcribe(*args,**kwargs):
            self.store.revision=1
            return ([SimpleNamespace(text='후보',words=[SimpleNamespace(start=15.2,end=16.,word='후보')])],None)
        self.worker.model=SimpleNamespace(transcribe=transcribe)
        rid=self.service.request('job-1',0,'cue-1')['id']
        with patch('backend.app.clip_retry.decode_clip',return_value=np.zeros(100)):self.service.execute(rid)
        value=self.service.status(rid);self.assertEqual(value['status'],'failed');self.assertIsNone(value['result'])

    def test_cancel_and_concurrent_request_are_bounded(self):
        rid=self.service.request('job-1',0,'cue-1')['id']
        with self.assertRaises(DomainError):self.service.request('job-1',0,'cue-1')
        self.service.cancel(rid)
        with patch('backend.app.clip_retry.decode_clip',side_effect=AssertionError('cancelled job ran')):
            self.service.execute(rid)
        self.assertEqual(self.service.status(rid)['status'],'cancelled')

    def test_unaligned_words_do_not_create_a_candidate(self):
        self.worker.model=SimpleNamespace(transcribe=lambda *a,**kw:([SimpleNamespace(text='앞뒤 음성',words=[])],None))
        rid=self.service.request('job-1',0,'cue-1')['id']
        with patch('backend.app.clip_retry.decode_clip',return_value=np.zeros(100)):self.service.execute(rid)
        self.assertEqual(self.service.status(rid)['result']['candidate'],'')

    def test_failure_log_has_phase_and_type_without_subtitle_or_exception_text(self):
        log=Path(self.temp.name)/'diagnostics.jsonl'
        self.service=ClipRetries(self.store,self.worker,log)
        rid=self.service.request('job-1',0,'cue-1')['id']
        with patch('backend.app.clip_retry.decode_clip',side_effect=OSError('비공개 오류 내용')):
            self.service.execute(rid)
        value=json.loads(log.read_text(encoding='utf-8'))
        self.assertEqual((value['phase'],value['error_type']),('audio_decode','OSError'))
        self.assertNotIn('비공개',json.dumps(value,ensure_ascii=False))
        self.assertNotIn(self.store.row['saved_text'],json.dumps(value,ensure_ascii=False))

    def test_cancelled_decode_failure_does_not_write_an_error_log(self):
        log=Path(self.temp.name)/'diagnostics.jsonl'
        self.service=ClipRetries(self.store,self.worker,log)
        rid=self.service.request('job-1',0,'cue-1')['id']
        def cancelled(*args):
            self.service.cancel(rid)
            raise OSError('cancelled')
        with patch('backend.app.clip_retry.decode_clip',side_effect=cancelled):self.service.execute(rid)
        self.assertEqual(self.service.status(rid)['status'],'cancelled')
        self.assertFalse(log.exists())

    def test_api_worker_queues_candidate_without_saving_user_data(self):
        model=SimpleNamespace(transcribe=lambda *a,**kw:([SimpleNamespace(text='실제 후보',words=[
            SimpleNamespace(start=1.1,end=1.8,word=' 실제 후보')])],None))
        with TestClient(create_app(Settings(root=Path(self.temp.name)),model_factory=lambda _:model)) as client:
            store=client.app.state.store
            bid=store.register([dict(id='job-a',name='합성.mp4',relative_path='합성.mp4',path=self.path,digest='a'*64,duration=5)])
            store.start(bid,'turbo');store.complete('job-a',[dict(start=1,end=2,text='원래 자막')]);store.finish_batch(bid)
            before=store.result('job-a');cue=before['segments'][0]['id']
            url='/api/videos/job-a/clip-retry';body=dict(revision=0,segment_id=cue)
            self.assertEqual(client.post(url,json=body).status_code,403)
            token=client.get('/api/config').json()['token'];headers={'X-Workspace-Token':token}
            with patch('backend.app.clip_retry.decode_clip',return_value=np.zeros(16000)):
                response=client.post(url,json=body,headers=headers);self.assertEqual(response.status_code,200,response.text)
                client.app.state.worker.queue.join()
            value=client.get('/api/clip-retries/'+response.json()['id']).json()
            self.assertEqual(value['status'],'completed');self.assertEqual(value['result']['candidate'],'실제 후보')
            self.assertEqual(store.result('job-a'),before)

if __name__=='__main__':unittest.main()
