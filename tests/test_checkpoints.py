import copy
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np

from backend.app.checkpoints import Checkpoints, digest_file
from backend.app.config import Settings
from backend.app.store import Store, DomainError, JobStopped
from backend.app.worker import Worker


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); self.source = self.root / 'source.wav'
        self.source.write_bytes(b'synthetic input identity')
        self.settings = Settings(root=self.root); self.store = Store(self.root/'data/db.sqlite')
        self.bid = self.store.register([dict(id='job', name='a.wav', relative_path='a.wav', path=self.source, digest='x', duration=8)])
        self.store.start(self.bid, 'small'); self.store.claim_job('job')
        self.job = self.store.job('job'); self.options = Worker.inference_options(self.job)
        self.cp = Checkpoints(self.store, self.settings)
        self.calls = []
        owner = self
        class Model:
            feature_extractor = SimpleNamespace(time_per_frame=.01)
            max_length = 448
            def transcribe(self, audio, **options):
                # Values encode the absolute sample index: direct call-range proof.
                offset = int(audio[0]) if len(audio) else 0
                owner.calls.append((offset, len(audio), options))
                def generate():
                    for begin, text in ((0,'First.'),(2,'Second.'),(4,'Third.')):
                        if begin*16000 < offset: continue
                        local = begin - offset/16000
                        yield SimpleNamespace(seek=round(local*100), start=local, end=local+1,
                            text=text, words=None, tokens=[begin+10], temperature=0)
                return generate(), SimpleNamespace(duration=len(audio)/16000)
        self.model = Model()

    def prepared(self):
        payload = self.cp.open(self.job, self.options, create=True)
        folder = self.cp.root/'job'; folder.mkdir(parents=True, exist_ok=True)
        # source 0..2, silence 2..4, source 4..8 -> compressed 6 seconds
        np.save(folder/'audio.npy', np.arange(6*16000, dtype=np.float32), allow_pickle=False)
        payload.update(status='prepared', chunks=[{'start':0,'end':32000},{'start':64000,'end':128000}],
                       samples=96000, audio_sha256=digest_file(folder/'audio.npy'))
        self.cp.write('job',payload)
        return payload

    def run_model(self, stop_after=None):
        def check():
            saved = self.cp.read('job')
            if stop_after is not None and saved['cursor'] >= stop_after:
                raise JobStopped()
        return self.cp.transcribe(self.model,self.job,self.options,check,lambda *a,**k:None)

    def test_repeated_pause_reopen_and_resume_excludes_confirmed_audio(self):
        self.prepared()
        with self.assertRaises(JobStopped): self.run_model(32000)
        first = self.cp.read('job')
        self.assertEqual(first['cursor'],32000)
        self.assertEqual(first['original_boundary'],4)
        self.assertEqual(first['raw'],[{'start':0,'end':1,'text':'First.'}])
        self.cp = Checkpoints(Store(self.store.path), self.settings)  # new process state
        with self.assertRaises(JobStopped): self.run_model(64000)
        self.assertEqual(self.cp.read('job')['raw'][1]['start'],4)
        result = self.run_model()
        self.assertEqual([s['text'] for s in result],['First.','Second.','Third.'])
        self.assertEqual([(s['start'],s['end']) for s in result],[(0,1),(4,5),(6,7)])
        self.assertEqual([c[0] for c in self.calls],[0,32000,64000])
        self.assertEqual(self.calls[1][2]['initial_prompt'],[10])
        self.assertEqual(len(self.calls),3)

    def test_uninterrupted_and_resumed_mapping_and_text_match(self):
        self.prepared(); baseline=self.run_model()
        with self.store.connection() as db: db.execute('DELETE FROM inference_checkpoints')
        self.prepared()
        with self.assertRaises(JobStopped): self.run_model(32000)
        self.assertEqual(self.run_model(),baseline)

    def test_damage_input_settings_and_audio_are_rejected(self):
        payload=self.prepared()
        self.source.write_bytes(b'changed')
        with self.assertRaises(DomainError): self.cp.open(self.job,self.options)
        self.source.write_bytes(b'synthetic input identity')
        with self.assertRaises(DomainError): self.cp.open(self.job,{**self.options,'beam_size':1})
        (self.cp.root/'job/audio.npy').write_bytes(b'damaged')
        with self.assertRaises(DomainError): self.cp.open(self.job,self.options)
        with self.store.connection() as db: db.execute("UPDATE inference_checkpoints SET content='{}'")
        with self.assertRaises(DomainError): self.cp.read('job')

    def test_checkpoint_write_rollback_keeps_prior_snapshot(self):
        payload=self.prepared(); before=self.cp.read('job')
        with self.store.connection() as db:
            db.execute("CREATE TRIGGER reject_checkpoint BEFORE UPDATE ON inference_checkpoints BEGIN SELECT RAISE(ABORT,'injected'); END")
        payload['cursor']=32000
        with self.assertRaises(Exception): self.cp.write('job',payload)
        self.assertEqual(self.cp.read('job'),before)

    def test_eof_resume_needs_no_inference(self):
        self.prepared(); result=self.run_model(); count=len(self.calls)
        self.assertEqual(self.run_model(),result); self.assertEqual(len(self.calls),count)

    def test_real_short_audio_preparation_matches_library_vad_mapping(self):
        import wave
        with wave.open(str(self.source),'wb') as file:
            file.setnchannels(1); file.setsampwidth(2); file.setframerate(16000)
            file.writeframes(bytes(32000))
        payload=self.cp.open(self.job,self.options,create=True)
        audio=self.cp.prepare(self.model,self.job,payload)
        self.assertEqual(audio.dtype,np.float32)
        self.assertEqual(len(audio),0)  # actual installed VAD on synthetic silence
        del audio

    def test_worker_stop_restart_and_server_reopen_reuses_raw_prefix(self):
        self.prepared()
        self.store.update_job('job',state='queued')
        entered, release = threading.Event(), threading.Event()
        original = self.model.transcribe
        def transcribe(*args, **kwargs):
            generator, info = original(*args, **kwargs)
            def gated():
                try:
                    for index, segment in enumerate(generator):
                        if len(self.calls)==1 and index==1:
                            entered.set(); release.wait(5)
                        yield segment
                finally: generator.close()
            return gated(), info
        self.model.transcribe=transcribe
        worker=Worker(self.store,self.settings,lambda _:self.model)
        worker.start(); self.addCleanup(worker.close); self.addCleanup(release.set)
        worker.submit_batch(self.bid); self.assertTrue(entered.wait(2))
        self.store.request_stop(self.bid); release.set()
        def wait(state):
            end=time.monotonic()+5
            while time.monotonic()<end:
                if self.store.batch(self.bid)['state']==state: return
                time.sleep(.01)
            self.fail('worker timeout: '+state)
        wait('stopped')
        self.assertEqual(self.cp.read('job')['cursor'],32000)
        worker.close()
        self.store=Store(self.store.path); self.store.recover()
        self.cp=Checkpoints(self.store,self.settings)
        self.cp.open(self.store.job('job'),self.options)
        self.store.restart(self.bid)
        second=Worker(self.store,self.settings,lambda _:self.model)
        second.start(); self.addCleanup(second.close); second.submit_batch(self.bid)
        wait('completed')
        self.assertEqual([c[0] for c in self.calls],[0,32000])
        self.assertEqual([s['text'] for s in self.store.result('job')['recognition_original']],['First.','Second.','Third.'])
        self.assertFalse((self.cp.root/'job/audio.npy').exists())

    def test_unexpected_server_exit_preserves_checkpoint_and_waiting_batch(self):
        self.prepared()
        self.store.recover()
        self.assertEqual(self.store.job('job')['state'],'stopped')
        self.assertEqual(self.store.batch(self.bid)['state'],'stopped')
        self.cp.open(self.store.job('job'),self.options)
