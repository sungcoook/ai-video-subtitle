"""Isolated analysis lifecycle, version and export contracts; no real model."""
import io
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
import wave
import zipfile
from types import SimpleNamespace

from fastapi.testclient import TestClient
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.analysis import validate_numbers,PIPELINE,snapshot
from backend.app.analysis_exports import export_files, safe_stem
from backend.app.store import DomainError
from backend.app.analysis_model_spec import BASELINE
from backend.app.analysis_compat import native_v1
from test_analysis_topics import topic,wire_topic,wire_keywords
import hashlib


from test_analysis_topics import Model as PipelineModel

class Model(PipelineModel):
    identity={'model':'synthetic-test-model','revision':'v1'}
    @property
    def fingerprint(self):
        return hashlib.sha256(json.dumps(self.identity,sort_keys=True).encode()).hexdigest()
    @fingerprint.setter
    def fingerprint(self,value):pass
    def __init__(self,settings):
        super().__init__();self.closed=False
    def readiness(self):return dict(available=True,reason=None)
    def close(self):self.closed=True


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.settings=Settings(root=Path(self.temp.name))
        self.client=TestClient(create_app(self.settings,model_factory=lambda _:None,analysis_factory=Model))
        self.client.__enter__();self.addCleanup(lambda:self.client.__exit__(None,None,None))
        self.store=self.client.app.state.store
        self.manager=self.client.app.state.analyses
        self.headers={'X-Workspace-Token':self.client.get('/api/config').json()['token']}
        self.bid=self.make('a')

    def make(self,jid,name='교육.mp4',batch=None):
        source=self.settings.root/(jid+'.mp4');source.write_bytes(b'isolated fixture')
        bid=self.store.register([dict(id=jid,name=name,relative_path=name,path=source,digest=jid*64,duration=60)],batch_id=batch)
        if batch is None:self.store.start(bid,'turbo')
        self.store.complete(jid,[dict(start=2,end=20,text='작업 전 장비를 점검합니다.'),dict(start=25,end=50,text='작업 후 도구를 정리합니다.')])
        self.store.finish_batch(bid)
        return bid

    def generate(self,jid='a'):
        response=self.client.post(f'/api/videos/{jid}/analysis',headers=self.headers)
        self.assertEqual(response.status_code,200,response.text)
        self.client.app.state.worker.queue.join()
        value=self.client.get(f'/api/videos/{jid}/analysis').json()
        self.assertTrue(value['available'],value)
        return value

    def test_auth_and_unsupported_download(self):
        self.assertEqual(self.client.post('/api/videos/a/analysis').status_code,403)
        self.assertEqual(self.client.get('/api/videos/a/analysis/download?format=bad').status_code,400)
        self.assertEqual(self.client.get('/api/videos/a/analysis/download').status_code,409)

    def test_stored_result_has_source_identity_and_valid_times(self):
        data=self.generate()['result']
        self.assertEqual(data['source_revision'],0)
        self.assertEqual(data['media']['sha256'],'a'*64)
        self.assertEqual(data['chapters'][0]['start_ms'],2000)
        self.assertEqual(data['chapters'][0]['end_ms'],50000)
        self.assertNotIn(str(self.settings.root),json.dumps(data))

    def test_completed_request_is_idempotent(self):
        a=self.generate();calls=list(self.manager.model.calls)
        b=self.generate()
        self.assertEqual(a['result']['analysis_id'],b['result']['analysis_id'])
        self.assertEqual(calls,self.manager.model.calls)

    def test_saved_edit_marks_stale_and_blocks_export(self):
        old=self.generate()['result']
        row=self.store.result('a')['segments'][0]
        self.store.save('a',0,[{'id':row['id'],'text':'작업 전 보호구를 확인합니다.'}])
        state=self.client.get('/api/videos/a/analysis').json()
        self.assertEqual(state['status'],'stale')
        self.assertIsNone(state['result'])
        self.assertEqual(self.client.get('/api/videos/a/analysis/download').status_code,409)
        new=self.generate()['result']
        self.assertEqual(new['source_revision'],1)
        self.assertGreater(new['analysis_revision'],old['analysis_revision'])
        with self.store.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM analysis_runs WHERE state='completed'").fetchone()[0],2)

    def test_model_identity_change_invalidates_result(self):
        old=self.generate()['result']
        self.manager.model.identity={'model':'synthetic-test-model','revision':'v2'}
        self.assertEqual(self.manager.status('a')['status'],'stale')
        self.assertEqual(self.client.get('/api/videos/a/analysis/download').status_code,409)
        new=self.generate()['result']
        self.assertNotEqual(old['analysis_id'],new['analysis_id'])

    def test_revision_change_during_generation_preserves_completed_stale_snapshot(self):
        original=self.manager.model.generate
        def changed(*args):
            value=original(*args)
            row=self.store.result('a')['segments'][0]
            if self.store.job('a')['revision']==0:self.store.save('a',0,[{'id':row['id'],'text':'수정된 저장 자막입니다.'}])
            return value
        self.manager.model.generate=changed
        self.client.post('/api/videos/a/analysis',headers=self.headers)
        self.client.app.state.worker.queue.join()
        status=self.manager.status('a')
        self.assertFalse(status['available']);self.assertEqual(status['freshness'],'stale')
        with self.store.connection() as db:
            run=db.execute("SELECT * FROM analysis_runs WHERE job_id='a'").fetchone()
        self.assertEqual(run['state'],'completed')
        self.assertEqual(json.loads(run['result'])['source_revision'],0)
        self.assertEqual(self.store.result('a')['segments'][0]['saved_text'],'수정된 저장 자막입니다.')

    def test_txt_json_and_vtt_share_snapshot(self):
        result=self.generate()['result']
        txt=self.client.get('/api/videos/a/analysis/download?format=txt')
        self.assertTrue(txt.content.startswith(b'\xef\xbb\xbf'))
        self.assertIn(b'\r\n',txt.content)
        json_response=self.client.get('/api/videos/a/analysis/download?format=json')
        self.assertEqual(json_response.status_code,200)
        downloaded=json_response.json()
        self.assertEqual(downloaded['schema_version'],4)
        self.assertEqual(downloaded['analysis_id'],result['analysis_id'])
        self.assertNotIn('summary',downloaded)
        self.assertNotIn('summary_evidence',downloaded)
        self.assertTrue(downloaded['chapters'])
        self.assertEqual(set(downloaded['chapters'][0]),
            {'id','title','start_ms','end_ms','owned_segment_ids','source_segment_ids'})
        body=self.client.get('/api/videos/a/analysis/download?format=zip')
        with zipfile.ZipFile(io.BytesIO(body.content)) as archive:
            self.assertEqual(len(archive.namelist()),4)
            data=json.loads(archive.read(next(n for n in archive.namelist() if n.endswith('.analysis.json'))))
            self.assertEqual(data['schema_version'],4)
            self.assertEqual(data,downloaded)
            compat=json.loads(archive.read(next(n for n in archive.namelist() if n.endswith('.km101.json'))))
            self.assertEqual(len(compat['local']),1)
            vtt=archive.read(next(n for n in archive.namelist() if n.endswith('.vtt'))).decode()
            self.assertEqual(data['analysis_id'],result['analysis_id'])
            self.assertIn('00:00:02.000 --> 00:00:50.000',vtt)

    def test_invalid_coverage_and_number_not_saved(self):
        self.manager.model.generate=lambda *a:{'chapters':[{'end_index':1,'title':'작업','summary':'원문','source_indices':[1]}]}
        self.client.post('/api/videos/a/analysis',headers=self.headers)
        self.client.app.state.worker.queue.join()
        self.assertEqual(self.manager.status('a')['status'],'failed')
        with self.assertRaises(DomainError):validate_numbers('온도는 99도입니다.','온도를 확인합니다.')

    def test_cancel_running_work(self):
        entered=threading.Event();release=threading.Event()
        def blocked(prompt,schema,check):
            entered.set()
            while not release.wait(.01):check()
            check()
        self.manager.model.generate=blocked
        self.client.post('/api/videos/a/analysis',headers=self.headers)
        self.assertTrue(entered.wait(3))
        self.client.post('/api/videos/a/analysis/cancel',headers=self.headers)
        release.set();self.client.app.state.worker.queue.join()
        self.assertEqual(self.manager.status('a')['status'],'cancelled')

    def test_missing_video_and_safe_names(self):
        self.assertEqual(self.client.get('/api/videos/missing/analysis').status_code,404)
        self.assertEqual(safe_stem('CON.mp4'),'영상')
        self.assertNotIn('/',safe_stem('../unsafe/name.mp4'))

    def test_batch_analysis_zip_uses_per_video_folders_and_manifest(self):
        self.make('b',name='교육.mp4')
        # Move the second synthetic job into the same batch to exercise collisions.
        with self.store.connection() as db:
            db.execute("UPDATE jobs SET batch_id=?,position=1 WHERE id='b'",(self.bid,))
        self.generate('a');self.generate('b')
        path=f'/api/batches/{self.bid}'
        plan=self.client.get(path+'/download-plan?format=analysis').json()
        self.assertEqual(plan['available'],2,plan)
        response=self.client.post(path+'/downloads',headers=self.headers,json={
            'format':'analysis','encoding':'utf-8','plan_key':plan['plan_key'],'allow_partial':False})
        self.assertEqual(response.status_code,200,response.text)
        rid=response.json()['id'];self.client.app.state.batch_downloads.queue.join()
        status=self.client.get('/api/batch-downloads/'+rid).json()
        self.assertEqual(status['state'],'ready',status)
        content=self.client.get('/api/batch-downloads/'+rid+'/file')
        with zipfile.ZipFile(io.BytesIO(content.content)) as z:
            manifest=json.loads(z.read('manifest.json'))
            self.assertEqual(len(manifest['videos']),2)
            self.assertEqual(len(z.namelist()),9)
            self.assertTrue(any(n.startswith('001_') for n in z.namelist()))
            self.assertTrue(any(n.startswith('002_') for n in z.namelist()))
            self.assertEqual(len([n for n in z.namelist() if n.endswith('.km101.json')]),2)

    def test_km101_download_uses_immutable_source_without_bom(self):
        result=self.generate()['result']
        response=self.client.get('/api/videos/a/analysis/download?format=km101')
        self.assertEqual(response.status_code,200)
        self.assertFalse(response.content.startswith(b'\xef\xbb\xbf'))
        value=response.json();local=value['local'][0]
        self.assertNotIn('summary_all_text',value)
        self.assertNotIn('summary',local)
        self.assertEqual(local['timestamp_script_correction'],'')
        self.assertEqual(local['contents_text'][0]['main_title'],result['chapters'][0]['title'])
        self.assertEqual(self.client.get('/api/videos/a/analysis/download?format=json').json()['schema_version'],4)

    def test_legacy_saved_result_stays_readable_and_requires_explicit_upgrade(self):
        result=self.generate()['result'];legacy={**result,'schema_version':1,'chapters':[dict(c,summary='과거 목차 요약') for c in result['chapters']]}
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE');_,_,digest=snapshot(db,'a')
            db.execute('UPDATE analysis_runs SET request_id=NULL,config_fingerprint=NULL,pipeline=?,input_hash=?,result=? WHERE id=?',
                (PIPELINE,digest,json.dumps(legacy),result['analysis_id']))
            db.execute("DELETE FROM analysis_requests WHERE job_id='a'")
        status=self.manager.status('a')
        self.assertTrue(status['available']);self.assertFalse(status['km101_ready'])
        self.assertEqual(self.client.get('/api/videos/a/analysis/download?format=json').json()['schema_version'],1)
        self.assertEqual(self.client.get('/api/videos/a/analysis/download?format=km101').status_code,409)
        self.assertEqual(self.generate()['result']['schema_version'],4)

    def test_partial_batch_reports_analysis_exclusion_and_plan_change(self):
        self.make('b')
        with self.store.connection() as db:db.execute("UPDATE jobs SET batch_id=?,position=1 WHERE id='b'",(self.bid,))
        self.manager.cancel('b')
        self.generate('a')
        path=f'/api/batches/{self.bid}'
        plan=self.client.get(path+'/download-plan?format=analysis').json()
        self.assertEqual(plan['available'],1);self.assertEqual(plan['excluded_count'],1)
        self.generate('b')
        response=self.client.post(path+'/downloads',headers=self.headers,json={
            'format':'analysis','encoding':'utf-8','plan_key':plan['plan_key'],'allow_partial':True})
        self.assertEqual(response.status_code,409)

    def test_checkpoint_reuses_boundaries_after_title_failure(self):
        self.manager.cancel('a')
        source=self.settings.root/'long.mp4';source.write_bytes(b'fixture')
        bid=self.store.register([dict(id='long',name='long.mp4',relative_path='long.mp4',path=source,digest='c'*64,duration=120)])
        self.store.start(bid,'turbo')
        self.store.complete('long',[dict(start=i*20,end=i*20+15,text='점검 내용을 확인합니다. '*150+f'고유 항목 {i} 확인.') for i in range(6)])
        self.store.finish_batch(bid)
        original=self.manager.model.generate;attempts=[]
        def fail_once(prompt,schema,check):
            attempts.append(prompt)
            if len(attempts)==1:raise DomainError('synthetic temporary failure',503)
            value=original(prompt,schema,check)
            return value
        self.manager.model.generate=fail_once
        self.client.post('/api/videos/long/analysis',headers=self.headers)
        self.client.app.state.worker.queue.join()
        self.assertEqual(self.manager.status('long')['status'],'failed')
        with self.store.connection() as db:
            saved=json.loads(db.execute("SELECT checkpoint FROM analysis_runs WHERE job_id='long'").fetchone()[0])
        self.assertNotIn('chapters',saved,self.manager.status('long'))
        self.assertIn('boundaries',saved)
        calls_before=len(attempts)
        embeddings_before=self.manager.model.embedding.calls
        result=self.generate('long')['result']
        self.assertEqual([sid for c in result['chapters'] for sid in c['owned_segment_ids']],[r['id'] for r in self.store.result('long')['segments']])
        self.assertEqual(attempts[calls_before],attempts[0])
        self.assertEqual(self.manager.model.embedding.calls,embeddings_before)

    def test_missing_resources_does_not_change_subtitle_state(self):
        self.manager.model.readiness=lambda:{'available':False,'reason':'fixture unavailable'}
        response=self.client.post('/api/videos/a/analysis',headers=self.headers)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['phase'],'waiting_resource')
        self.assertEqual(self.store.job('a')['state'],'completed')

    def test_deleted_video_cascades_analysis_records(self):
        self.generate()
        with self.store.connection() as db:
            db.execute("INSERT INTO reset_intents(batch_id,state,content) VALUES (?,'deleting','{}')",(self.bid,))
            for table in ('recognition_originals','segments','revisions'):
                db.execute(f"DELETE FROM {table} WHERE job_id='a'")
            db.execute("DELETE FROM jobs WHERE id='a'")
            self.assertEqual(db.execute('SELECT count(*) FROM analysis_runs').fetchone()[0],0)

    def test_negative_or_unbacked_chapters_not_published(self):
        self.manager.model.generate=lambda *a:{'chapters':[dict(end_index=2,title='점검',summary='점검',source_indices=[99])]}
        self.client.post('/api/videos/a/analysis',headers=self.headers)
        self.client.app.state.worker.queue.join()
        self.assertEqual(self.manager.status('a')['status'],'failed')

    def test_automatic_analysis_runs_after_all_batch_asr_on_same_thread(self):
        events=[]
        class ASR:
            def transcribe(self,*args,**kwargs):
                events.append(('asr',threading.get_ident()))
                return iter([SimpleNamespace(start=0,end=2,text='작업 내용을 확인합니다.',words=None)]),SimpleNamespace(duration=60)
        class Text(Model):
            def generate(self,*args):
                events.append(('analysis',threading.get_ident()))
                return super().generate(*args)
        with tempfile.TemporaryDirectory() as folder:
            settings=Settings(root=Path(folder))
            with TestClient(create_app(settings,model_factory=lambda _:ASR(),analysis_factory=Text)) as client:
                store=client.app.state.store;source=Path(folder)/'fixture.wav'
                with wave.open(str(source),'wb') as wav:
                    wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(16000)
                    wav.writeframes(b'\0\0'*16000)
                bid=store.register([dict(id=j,name=j+'.mp4',relative_path=j+'.mp4',path=source,digest=j*64,duration=60) for j in ('a','b')])
                headers={'X-Workspace-Token':client.get('/api/config').json()['token']}
                response=client.post(f'/api/batches/{bid}/start',headers=headers,json={})
                self.assertEqual(response.status_code,200,response.text)
                client.app.state.worker.queue.join()
                self.assertEqual([x[0] for x in events],['asr','asr','analysis','analysis'])
                self.assertEqual(len({x[1] for x in events}),1)
                self.assertTrue(client.app.state.analyses.status('a')['available'])
                self.assertTrue(client.app.state.analyses.status('b')['available'])


if __name__=='__main__':unittest.main()
