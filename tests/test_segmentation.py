import io
import json
import sqlite3
import tempfile
import time
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import av
from fastapi.testclient import TestClient

from backend.app.config import ROOT, Settings
from backend.app.main import create_app
from backend.app.segmentation import regroup
from backend.app.store import Store
from tests.test_app import video_bytes


RAW = [{'start': 0.0, 'end': 12.0, 'text': '첫째 둘째 셋째 넷째 다섯째 여섯째', 'words': [
    {'start': i*2.0, 'end': (i+1)*2.0, 'word': (' ' if i else '')+word}
    for i, word in enumerate(['첫째', '둘째', '셋째', '넷째', '다섯째', '여섯째'])]}]


class RegroupTests(unittest.TestCase):
    def test_automatic_is_exact_copy(self):
        source=deepcopy(RAW)
        result, mode=regroup(source,None)
        self.assertEqual(result,source)
        self.assertIsNot(result,source)
        self.assertEqual(mode,'original')

    def test_presets_and_custom_preserve_every_word(self):
        source=deepcopy(RAW)
        for seconds in [1,3,5,7,10,2.5,60]:
            with self.subTest(seconds=seconds):
                result, mode=regroup(source,seconds)
                self.assertEqual(' '.join(s['text'] for s in result).split(), RAW[0]['text'].split())
                self.assertEqual(mode,'word')
                self.assertTrue(all(s['end']>=s['start'] for s in result))
                self.assertTrue(all(a['end']<=b['start'] for a,b in zip(result,result[1:])))
                self.assertEqual(source,RAW)
        self.assertGreater(len(regroup(RAW,3)[0]),1)

    def test_merge_short_sources_and_skip_silence(self):
        source=[{'start':.1,'end':1,'text':'짧은 문장'},
                {'start':1,'end':2,'text':'다음 문장'},
                {'start':20,'end':21,'text':'무음 이후'}]
        result, mode=regroup(source,5)
        self.assertEqual(len(result),2)
        self.assertEqual(result[0]['text'],'짧은 문장 다음 문장')
        self.assertEqual((result[0]['start'],result[0]['end']),(.1,2))
        self.assertEqual(mode,'estimated')

    def test_mismatched_words_do_not_replace_recognition_text(self):
        source=[{'start':0,'end':9,'text':'보존할 실제 원문',
                 'words':[{'start':0,'end':9,'word':'다른 문구'}]}]
        result, mode=regroup(source,3)
        self.assertEqual(' '.join(s['text'] for s in result),'보존할 실제 원문')
        self.assertEqual(mode,'estimated')

    def test_single_long_word_is_not_cut_and_empty_is_valid(self):
        result,_=regroup([{'start':0,'end':20,'text':'띄어쓰기없는문구'}],3)
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]['text'],'띄어쓰기없는문구')
        self.assertEqual(regroup([],5)[0],[])

    def test_invalid_interval_is_rejected(self):
        for interval in [0,-1,61,float('nan'),float('inf'),True,'5']:
            with self.assertRaises(ValueError): regroup(RAW,interval)


class IntervalPipelineTests(unittest.TestCase):
    def test_fixed_units_flow_through_save_exports_and_real_mp4(self):
        (ROOT/'data/qa').mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT/'data/qa') as folder:
            settings=Settings(root=Path(folder))
            settings.ffmpeg=Settings().ffmpeg
            options=[]
            class Model:
                def transcribe(self,path,**kwargs):
                    options.append(kwargs)
                    s=RAW[0]
                    segment=SimpleNamespace(start=s['start'],end=s['end'],text=s['text'],
                        words=[SimpleNamespace(start=w['start'],end=w['end'],word=w['word']) for w in s['words']])
                    return iter([segment]),SimpleNamespace(duration=12)
            with TestClient(create_app(settings,model_factory=lambda name:Model()),raise_server_exceptions=False) as client:
                cfg=client.get('/api/config').json()
                headers={'X-Workspace-Token':cfg['token']}
                uploaded=client.post('/api/uploads',headers=headers,files=[('files',('구간 시험.mp4',video_bytes(12),'video/mp4'))])
                self.assertEqual(uploaded.status_code,200)
                batch=uploaded.json()['batch']
                bid,jid=batch['id'],batch['jobs'][0]['id']
                for invalid in [0,61,'5',True]:
                    self.assertEqual(client.post(f'/api/batches/{bid}/start',headers=headers,
                        json={'model':'small','interval_seconds':invalid}).status_code,422)
                response=client.post(f'/api/batches/{bid}/start',headers=headers,
                    json={'model':'small','interval_seconds':5})
                self.assertEqual(response.status_code,200,response.text)
                client.app.state.worker.queue.join()
                result=client.get(f'/api/videos/{jid}/subtitles').json()
                self.assertEqual(result['job']['state'],'completed')
                self.assertEqual(result['job']['interval_seconds'],5)
                self.assertEqual(result['job']['segmentation_timing'],'word')
                self.assertEqual(result['recognition_original'],RAW)
                self.assertEqual(len(result['segments']),3)
                self.assertTrue(options[0]['word_timestamps'])
                segments=result['segments']
                changed='수정한 첫 구간입니다.'
                saved=client.put(f'/api/videos/{jid}/subtitles',headers=headers,
                    json={'revision':0,'changes':[{'id':segments[0]['id'],'text':changed}]})
                self.assertEqual(saved.status_code,200)
                self.assertEqual(saved.json()['recognition_original'],RAW)
                self.assertEqual(saved.json()['segments'][0]['original_text'],segments[0]['original_text'])
                for fmt in ['txt','srt']:
                    response=client.get(f'/api/videos/{jid}/download?format={fmt}')
                    self.assertEqual(response.status_code,200)
                    self.assertIn(changed,response.content.decode('utf-8-sig'))
                    if fmt=='srt': self.assertIn('00:00:00,000 --> 00:00:06,000',response.text)
                if cfg['ffmpeg']['available']:
                    render=client.post(f'/api/videos/{jid}/render',headers=headers,json={'revision':1})
                    self.assertEqual(render.status_code,200)
                    rid=render.json()['id']
                    client.app.state.worker.queue.join()
                    self.assertEqual(client.get(f'/api/renders/{rid}').json()['state'],'completed')
                    response=client.get(f'/api/renders/{rid}/download')
                    self.assertEqual(response.status_code,200)
                    with av.open(io.BytesIO(response.content)) as movie:
                        frame=next(movie.decode(video=0)).to_ndarray(format='rgb24')
                        self.assertGreater(int(frame.max()),80)
                    report=client.app.state.store.render(rid)
                    captions=Path(report['path']).parent/'captions.srt'
                    self.assertIn(changed,captions.read_text(encoding='utf-8'))
                else:
                    self.fail('FFmpeg is required to verify the new interval render pipeline')
            store=Store(settings.data/'workspace.sqlite3')
            self.assertEqual(store.result(jid)['recognition_original'],RAW)
            self.assertEqual(store.result(jid)['job']['interval_seconds'],5)
            with store.connection() as db:
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute('UPDATE recognition_originals SET content=? WHERE job_id=?',('[]',jid))

    def test_legacy_database_migration_preserves_saved_subtitles(self):
        (ROOT/'data/qa').mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT/'data/qa') as folder:
            path=Path(folder)/'legacy.sqlite3'
            store=Store(path)
            bid=store.register([{'id':'legacy','name':'old.mp4','relative_path':'old.mp4',
                                'path':Path(folder)/'old.mp4','digest':'test','duration':12}])
            store.start(bid,'small')
            store.complete('legacy',RAW)
            row=store.result('legacy')['segments'][0]
            store.save('legacy',0,[{'id':row['id'],'text':'기존에 저장한 수정본'}])
            with store.connection() as db:
                db.execute('DROP TABLE recognition_originals')
                db.execute('ALTER TABLE batches DROP COLUMN interval_seconds')
                db.execute('ALTER TABLE jobs DROP COLUMN interval_seconds')
                db.execute('ALTER TABLE jobs DROP COLUMN segmentation_timing')
            migrated=Store(path)
            result=migrated.result('legacy')
            self.assertIsNone(result['job']['interval_seconds'])
            self.assertEqual(result['segments'][0]['id'],row['id'])
            self.assertEqual(result['segments'][0]['original_text'],RAW[0]['text'])
            self.assertEqual(result['segments'][0]['saved_text'],'기존에 저장한 수정본')
            self.assertEqual(result['job']['revision'],1)
            self.assertEqual(result['recognition_original'][0]['text'],RAW[0]['text'])
            self.assertEqual(Store(path).result('legacy'),result)


if __name__=='__main__': unittest.main(verbosity=2)
