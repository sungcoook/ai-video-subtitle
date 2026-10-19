"""Adaptive-only regression; synthetic utterances, no real Whisper inference."""
import hashlib
import io
import json
import re
import tempfile
import unittest
import time
import zipfile
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from fastapi.testclient import TestClient

from backend.app import adaptive_segmentation as adaptive
from backend.app.segmentation import segment_subtitles
from backend.app.store import Store, DomainError
from backend.app.korean_review import KoreanReview
from backend.app.dictionary_learning import DictionaryLearning
from backend.app.config import ROOT, Settings
from backend.app.main import create_app
from backend.app.store import export_text
from tests.test_app import video_bytes

LONG_TEXT = '오늘은 안전 교육의 기본 수칙을 설명합니다. 다음은 시설 이용의 기본 수칙을 설명합니다.'


def timed(text, start=0, cps=6):
    cursor = start
    words = []
    for part in re.findall(r'\s*\S+', text):
        end = cursor + len(part)/cps
        words.append(dict(word=part, start=cursor, end=end))
        cursor = end
    return dict(start=start, end=cursor, text=text, words=words)


FIXTURES = {
    'ordinary_lecture':[timed('오늘 교육 내용을 확인합니다.')],
    'possible_interview':[dict(start=0,end=.5,text='네.'),dict(start=.55,end=1.1,text='그렇군요.')],
    'screen_instructions':[timed('설정에서 저장을 누르고 다음 화면으로 이동합니다')],
    'long_explanation':[timed(LONG_TEXT)],
    'no_punctuation':[timed('오늘은 교육을 진행합니다 다음 안내를 확인하세요')],
    'countdown':[dict(start=0,end=.4,text='하나'),dict(start=.4,end=.8,text='둘'),dict(start=.8,end=1.2,text='셋 시작!')],
    'numbers':[timed('18시 30분부터 첫 번째 두 번째 순서로 시작합니다')],
    'silence':[dict(start=0,end=.4,text='확인하고'),dict(start=4,end=6,text='이동해 주세요')],
}


class AdaptiveTests(unittest.TestCase):
    def test_auto_exact_and_time_modes_never_run_kiwi(self):
        source = FIXTURES['long_explanation']
        with patch('backend.app.sentence_segmentation._analyzer', side_effect=AssertionError('Kiwi called')):
            self.assertEqual(segment_subtitles(source,None,'auto')[0],source)
            for seconds in (3,5,7,10,2.5):
                result,mode,note=segment_subtitles(source,seconds,'time')
                self.assertEqual(re.sub(r'\s+','',''.join(c['text'] for c in result)),re.sub(r'\s+','',source[0]['text']))

    def test_ordinary_and_short_without_speakers_do_not_initialize_kiwi(self):
        with patch('backend.app.sentence_segmentation._analyzer', side_effect=AssertionError('Kiwi called')):
            for name in ('ordinary_lecture','possible_interview','countdown','silence'):
                audit={}; result,_,_=adaptive.adaptive_regroup(FIXTURES[name],report=audit)
                self.assertEqual(result,FIXTURES[name])
                self.assertEqual(audit['applied'],0)

    def test_long_candidate_exact_whitespace_punctuation_bounds_and_spans(self):
        source=FIXTURES['long_explanation']; before=deepcopy(source);audit={}
        result,mode,note=adaptive.adaptive_regroup(source,duration=source[-1]['end'],report=audit)
        self.assertEqual(mode,'adaptive-word')
        self.assertEqual(len(result),2)
        self.assertEqual(''.join(c['text'] for c in result),source[0]['text'])
        self.assertTrue(result[1]['text'].startswith(' '))  # Source space is not deleted.
        adaptive.validate_candidate(source,[0],result,source[-1]['end'])
        self.assertEqual(source,before)
        self.assertEqual(audit['decisions'][0]['action'],'split')

    def test_long_duration_alone_missing_words_and_mismatch_keep_original(self):
        for source in ([dict(start=0,end=20,text='잠깐 기다리세요.')],
                       [dict(start=0,end=20,text=LONG_TEXT)],
                       [dict(start=0,end=20,text=LONG_TEXT,words=[dict(start=0,end=20,word='다른 문구')])]):
            audit={};result,_,_=adaptive.adaptive_regroup(source,report=audit)
            self.assertEqual(result,source)
            self.assertEqual(audit['applied'],0)

    def test_known_speaker_connective_only_merge_and_no_guessing(self):
        source=[dict(start=0,end=.65,text='확인하고',speaker_id='known-A'),
                dict(start=.7,end=2.2,text='이동해 주세요.',speaker_id='known-A')]
        audit={};result,_,_=adaptive.adaptive_regroup(source,report=audit)
        self.assertEqual(len(result),1)
        adaptive.validate_candidate(source,[0,1],result)
        self.assertEqual(audit['decisions'][0]['action'],'merge')
        source[1]['speaker_id']='known-B'
        self.assertEqual(adaptive.adaptive_regroup(source)[0],source)
        source[1]['speaker_id']='known-A';source[1]['start']=2;source[1]['end']=3
        self.assertEqual(adaptive.adaptive_regroup(source)[0],source)

    def test_analysis_failure_is_local_and_other_safe_candidates_survive(self):
        first=timed(LONG_TEXT);second=timed(LONG_TEXT,first['end']+2)
        real=adaptive._language;count=0
        def fail_once(*args,**kwargs):
            nonlocal count
            count+=1
            if count==1:raise RuntimeError('analysis error')
            return real(*args,**kwargs)
        audit={}
        with patch.object(adaptive,'_language',side_effect=fail_once):
            result,_,_=adaptive.adaptive_regroup([first,second],report=audit)
        self.assertEqual(result[0],first)
        self.assertEqual([d['action'] for d in audit['decisions']],['keep','split'])
        adaptive.validate_timeline(result)

    def test_invalid_candidates_revert_only_affected_original(self):
        source=FIXTURES['long_explanation']
        bad=[dict(start=0,end=1,text='누락',source_spans=[dict(source_index=0,char_start=0,char_end=2)])]
        with patch.object(adaptive,'_split',return_value=(bad,'fake')):
            audit={};result,_,_=adaptive.adaptive_regroup(source,report=audit)
        self.assertEqual(result,source)
        self.assertEqual(audit['decisions'][0]['action'],'keep')

    def test_invalid_original_times_are_rejected_not_saved(self):
        for source,duration in [([dict(start=2,end=1,text='역전')],None),
                               ([dict(start=0,end=2,text='범위')],1),
                               ([dict(start=0,end=2,text='앞'),dict(start=1,end=3,text='겹침')],None)]:
            with self.assertRaises(ValueError): adaptive.adaptive_regroup(source,duration)

    def test_kiwi_failure_completes_with_original_and_invalid_source_does_not_save(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'data/workspace.sqlite3')
            bid=store.register([dict(id='failure',name='qa.mp4',relative_path='qa.mp4',path=Path(folder)/'qa.mp4',digest='fixture',duration=30)])
            store.start(bid,'small',segmentation_mode='adaptive')
            with patch('backend.app.sentence_segmentation._analyzer',side_effect=RuntimeError('Kiwi failed')):
                store.complete('failure',FIXTURES['long_explanation'])
            result=store.result('failure')
            self.assertEqual(result['job']['state'],'completed')
            self.assertEqual(len(result['segments']),1)
            self.assertEqual(result['segmentation_report']['applied'],0)
            with self.assertRaises(DomainError):
                store.complete('failure',[dict(start=0,end=31,text='영상보다 긴 새 구간')])
            self.assertEqual(store.result('failure'),result)

    def test_split_does_not_touch_csv_or_create_saved_edit_candidates(self):
        with tempfile.TemporaryDirectory() as folder:
            csv=Path(folder)/'terms.csv'
            csv.write_text('incorrect,correct\n',encoding='utf-8-sig')
            digest=hashlib.sha256(csv.read_bytes()).hexdigest()
            store=Store(Path(folder)/'data/workspace.sqlite3')
            bid=store.register([dict(id='adaptive',name='qa.mp4',relative_path='qa.mp4',path=Path(folder)/'qa.mp4',digest='fixture',duration=30)])
            store.start(bid,'small',segmentation_mode='adaptive')
            store.complete('adaptive',FIXTURES['long_explanation'])
            initial=store.result('adaptive')
            self.assertEqual(initial['job']['revision'],0)
            self.assertEqual(initial['recognition_original'],FIXTURES['long_explanation'])
            self.assertEqual(initial['segmentation_report']['applied'],1)
            self.assertTrue(all(s['original_text']==s['saved_text'] for s in initial['segments']))
            store.save('adaptive',0,[])
            learning=DictionaryLearning(KoreanReview(dictionary_path=csv))
            self.assertEqual(learning.saved_edits(store,'adaptive',1,set()),[])
            self.assertEqual(Store(store.path).result('adaptive')['segments'],store.result('adaptive')['segments'])
            self.assertEqual(hashlib.sha256(csv.read_bytes()).hexdigest(),digest)

    def test_diagnostic_write_failure_discards_transformation_only(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'data/workspace.sqlite3')
            bid=store.register([dict(id='audit-failure',name='qa.mp4',relative_path='qa.mp4',path=Path(folder)/'qa.mp4',digest='fixture',duration=30)])
            store.start(bid,'small',segmentation_mode='adaptive')
            target=Path(folder)/'outputs/segmentation_metadata/audit-failure.json'
            target.parent.mkdir(parents=True);target.write_text('{"existing":true}',encoding='utf-8')
            store.complete('audit-failure',FIXTURES['long_explanation'])
            result=store.result('audit-failure')
            self.assertEqual(len(result['segments']),1)
            self.assertEqual(result['job']['segmentation_timing'],'adaptive-original')
            self.assertEqual(target.read_text(encoding='utf-8'),'{"existing":true}')

    def test_multi_video_edit_four_formats_real_mp4_and_zip(self):
        if not Settings().ffmpeg():self.skipTest('FFmpeg not prepared')
        with tempfile.TemporaryDirectory() as folder:
            options=[]
            class Model:
                count=0
                def transcribe(self,path,**kwargs):
                    options.append(kwargs)
                    source=timed(LONG_TEXT if self.count==0 else '변경하지 않을 정상 자막입니다.')
                    self.count+=1
                    row=SimpleNamespace(start=source['start'],end=source['end'],text=source['text'],
                                        words=[SimpleNamespace(**w) for w in source['words']])
                    return iter([row]),SimpleNamespace(duration=12)
            settings=Settings(root=Path(folder))
            with TestClient(create_app(settings,model_factory=lambda name:Model())) as client:
                headers={'X-Workspace-Token':client.get('/api/config').json()['token']}
                payload=video_bytes(12)
                uploaded=client.post('/api/uploads',headers=headers,files=[('files',(name,payload,'video/mp4')) for name in ('01.mp4','02.mp4')])
                self.assertEqual(uploaded.status_code,200,uploaded.text)
                batch=uploaded.json()['batch'];bid=batch['id'];jid=batch['jobs'][0]['id']
                started=client.post(f'/api/batches/{bid}/start',headers=headers,json={'model':'small','segmentation_mode':'adaptive'})
                self.assertEqual(started.status_code,200,started.text)
                client.app.state.worker.queue.join()
                results=[client.get('/api/videos/'+j['id']+'/subtitles').json() for j in batch['jobs']]
                self.assertEqual([r['job']['state'] for r in results],['completed','completed'])
                self.assertEqual([r['segmentation_report']['applied'] for r in results],[1,0])
                self.assertTrue(all(o['word_timestamps'] for o in options))
                self.assertEqual(results[0]['recognition_original'],[timed(LONG_TEXT)])
                first=results[0]['segments'][0]
                saved=client.put('/api/videos/'+jid+'/subtitles',headers=headers,json={'revision':0,'changes':[{'id':first['id'],'text':'검수 후 저장한 문구'}]})
                self.assertEqual(saved.status_code,200,saved.text)
                for fmt in ('txt','srt','vtt','smi'):
                    response=client.get('/api/videos/'+jid+'/download?format='+fmt)
                    self.assertEqual(response.status_code,200)
                    self.assertIn('검수 후 저장한 문구',response.content.decode('utf-8-sig'))
                render=client.post('/api/videos/'+jid+'/render',headers=headers,json={'revision':1})
                self.assertEqual(render.status_code,200,render.text)
                rid=render.json()['id'];client.app.state.worker.queue.join()
                self.assertEqual(client.get('/api/renders/'+rid).json()['state'],'completed')
                self.assertGreater(len(client.get('/api/renders/'+rid+'/download').content),100)
                store=client.app.state.store
                self.assertEqual((Path(store.render(rid)['path']).parent/'captions.srt').read_bytes(),export_text(store.result(jid)['segments'],'srt'))
                plan=client.get(f'/api/batches/{bid}/download-plan?format=srt').json()
                task=client.post(f'/api/batches/{bid}/downloads',headers=headers,json={'format':'srt','plan_key':plan['plan_key']})
                self.assertEqual(task.status_code,200,task.text)
                did=task.json()['id'];deadline=time.monotonic()+10
                while time.monotonic()<deadline:
                    status=client.get('/api/batch-downloads/'+did).json()
                    if status['state'] in ('ready','failed'):break
                    time.sleep(.02)
                self.assertEqual(status['state'],'ready',status)
                zipped=client.get('/api/batch-downloads/'+did+'/file')
                with zipfile.ZipFile(io.BytesIO(zipped.content)) as archive:
                    self.assertEqual(len(archive.namelist()),2)
                    self.assertIsNone(archive.testzip())
                    self.assertIn('검수 후 저장한 문구',archive.read(next(n for n in archive.namelist() if n.startswith('01_Small_'))).decode('utf-8'))
                self.assertEqual(store.result(jid)['recognition_original'],results[0]['recognition_original'])


if __name__=='__main__': unittest.main(verbosity=2)
