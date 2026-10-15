import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend.app.config import ROOT, Settings
from backend.app.dictionary_learning import extract_pairs
from backend.app.main import create_app
from backend.app.store import Store


class LearningTests(unittest.TestCase):
    def test_conservative_extraction(self):
        self.assertEqual(extract_pairs('타자마를 입었습니다.','파자마를 입었습니다.'),[('타자마','파자마')])
        self.assertEqual(extract_pairs('HR 디본관에서 교육합니다.','HRD 본관에서 교육합니다.'),[('HR 디본관','HRD 본관')])
        for before,after in [('같은 문장','같은 문장'),('교육자료','교육 자료'),('123','124'),('외','왜'),
                             ('기존 문장','기존 문장 추가'),('일부 문장 삭제','일부 문장'),
                             ('오늘 내용을 전부 다르게 바꿉니다','완전히 새로운 설명을 길게 작성합니다')]:
            self.assertEqual(extract_pairs(before,after),[],(before,after))

    def setUp(self):
        (ROOT/'test_runs').mkdir(exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=ROOT/'test_runs');self.root=Path(self.temp.name)
        self.path=self.root/'terms.csv';self.path.write_text('incorrect,correct\r\n',encoding='utf-8-sig')
        self.settings=Settings(root=self.root)
        self.store=Store(self.settings.data/'workspace.sqlite3')
        bid=self.store.register([{'id':'learn','name':'시험.mp4','relative_path':'시험.mp4',
                'path':ROOT/'test_video.mp4','digest':'fixture','duration':5}])
        self.store.start(bid,'small');self.store.complete('learn',[{'start':0,'end':1,'text':'타자마를 입었습니다.'},
              {'start':2,'end':3,'text':'HR 디본관에서 교육합니다.'}]);self.store.finish_batch(bid)
        self.env=patch.dict('os.environ',{'SUBTITLE_TERM_DICTIONARY':str(self.path)});self.env.start()
        self.client=TestClient(create_app(self.settings));self.client.__enter__()
        self.headers={'X-Workspace-Token':self.client.get('/api/config').json()['token']}

    def tearDown(self):
        self.client.__exit__(None,None,None);self.env.stop();self.temp.cleanup()

    def save(self):
        original=self.store.result('learn')
        return self.client.put('/api/videos/learn/subtitles',headers=self.headers,json={'revision':0,'changes':[
            {'id':original['segments'][0]['id'],'text':'파자마를 입었습니다.'},
            {'id':original['segments'][1]['id'],'text':'HRD 본관에서 교육합니다.'}]}).json()

    def candidates(self,revision=1,excluded=None):
        return self.client.post('/api/videos/learn/dictionary-candidates',headers=self.headers,
            json={'revision':revision,'excluded_pairs':excluded or []})

    def register(self,data,pairs):
        return self.client.post('/api/videos/learn/dictionary-register',headers=self.headers,
            json={'revision':data['revision'],'dictionary_version':data['dictionary_version'],'pairs':pairs})

    def test_explicit_selection_only_atomic_backup_idempotency_and_next_review(self):
        raw=self.path.read_bytes();saved=self.save()
        response=self.candidates();self.assertEqual(response.status_code,200,response.text);data=response.json()
        self.assertEqual(len(data['candidates']),2);self.assertEqual(self.path.read_bytes(),raw)
        pair={'incorrect':'타자마','correct':'파자마'}
        response=self.register(data,[pair]);self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['added'],1)
        with self.path.open(encoding='utf-8-sig',newline='') as f:self.assertEqual(list(csv.DictReader(f)),[pair])
        self.assertEqual(next((self.root/'backups').glob('*.csv')).read_bytes(),raw)
        self.assertEqual(self.register(data,[pair]).json()['added'],0)
        self.assertEqual(self.store.result('learn'),saved)
        sid=saved['segments'][0]['id']
        review=self.client.post('/api/videos/learn/review',headers=self.headers,
            json={'revision':1,'segments':[{'id':sid,'text':'타자마'}]}).json()
        self.assertEqual(review['items'][0]['issues'][0]['suggestion'],'파자마')

    def test_exclusions_existing_mapping_and_conflicting_targets(self):
        self.save();excluded=[{'incorrect':'타자마','correct':'파자마'}]
        self.assertEqual(len(self.candidates(excluded=excluded).json()['candidates']),1)
        self.assertEqual(len(self.candidates(excluded=[{'incorrect':'타자마를','correct':'파자마를'}]).json()['candidates']),1)
        self.path.write_text('incorrect,correct\n타자마,파자마\n',encoding='utf-8-sig')
        self.assertEqual(len(self.candidates().json()['candidates']),1)
        result=self.store.result('learn');rows=result['segments']
        self.store.save('learn',1,[{'id':rows[0]['id'],'text':'고유명칭'}, {'id':rows[1]['id'],'text':'고유명칭'}])
        self.store.save('learn',2,[{'id':rows[0]['id'],'text':'첫명칭'}, {'id':rows[1]['id'],'text':'둘명칭'}])
        self.assertEqual(self.candidates(3).json()['candidates'],[])

    def test_reject_stale_or_forged_or_conflicting_registration(self):
        self.save();data=self.candidates().json()
        self.assertEqual(self.register(data,[{'incorrect':'없는단어','correct':'새단어'}]).status_code,400)
        self.path.write_text('incorrect,correct\n다른말,바른말\n',encoding='utf-8-sig')
        raw=self.path.read_bytes()
        self.assertEqual(self.register(data,[{'incorrect':'타자마','correct':'파자마'}]).status_code,409)
        self.assertEqual(self.path.read_bytes(),raw)
        self.assertEqual(self.candidates(2).status_code,409)
        self.assertEqual(self.client.post('/api/videos/learn/dictionary-candidates',json={'revision':1}).status_code,403)

    def test_write_failure_keeps_subtitles_and_csv(self):
        saved=self.save();data=self.candidates().json();raw=self.path.read_bytes()
        with patch('backend.app.term_dictionary.os.replace',side_effect=PermissionError('Excel lock')):
            response=self.register(data,[{'incorrect':'타자마','correct':'파자마'}])
        self.assertEqual(response.status_code,503)
        self.assertEqual(self.path.read_bytes(),raw);self.assertEqual(self.store.result('learn'),saved)
        self.assertFalse(list(self.root.glob('.terms-*.tmp')))

    def test_external_csv_edit_during_registration_is_preserved(self):
        self.save();data=self.candidates().json()
        external='incorrect,correct\n다른말,바른말\n'.encode('utf-8-sig')
        def edit_during_flush(_):
            self.path.write_bytes(external)
        with patch('backend.app.term_dictionary.os.fsync',side_effect=edit_during_flush):
            response=self.register(data,[{'incorrect':'타자마','correct':'파자마'}])
        self.assertEqual(response.status_code,409)
        self.assertEqual(self.path.read_bytes(),external)
        self.assertFalse(list(self.root.glob('.terms-*.tmp')))


if __name__=='__main__':unittest.main()
