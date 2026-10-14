import builtins
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend.app.korean_review import KoreanReview
from backend.app.config import ROOT, Settings
from backend.app.main import create_app
from backend.app.store import Store, DomainError, export_text


class KoreanReviewTests(unittest.TestCase):
    def setUp(self):
        self.review = KoreanReview()

    def analyze(self,text):
        return self.review.review([SimpleNamespace(id='s',text=text)])['items'][0]['issues']

    def test_kiwi_is_never_imported_and_normal_text_has_no_candidates(self):
        original_import=builtins.__import__
        def guarded(name,*args,**kwargs):
            if name.startswith('kiwipiepy'): raise AssertionError('Kiwi must not be imported')
            return original_import(name,*args,**kwargs)
        with patch('builtins.__import__',side_effect=guarded):
            for text in ('주','줍','해주십시오.','도와줍니다.','업무를할수있습니다.',
                         '외 안 되나요?','오늘 교육 내용을 확인합니다.','파자마 HRD 본관','한국수자원공사 K-water AI'):
                self.assertEqual(self.analyze(text),[])
            self.assertEqual(len(self.analyze('타자마 HR 디본관')),2)
        self.assertFalse(hasattr(self.review,'kiwi'))

    def test_exact_terms_and_boundaries(self):
        for text,wrong,correct in [('타자마를 착용하지 마세요.','타자마','파자마'),
                                   ('HR 디본관에서 교육합니다.','HR 디본관','HRD 본관')]:
            issues=self.analyze(text)
            self.assertEqual(len(issues),1)
            self.assertEqual((issues[0]['original'],issues[0]['suggestion'],issues[0]['source']),(wrong,correct,'dictionary'))
        self.assertEqual(self.analyze('타자마켓'),[])

    def test_unicode_multiline_offsets(self):
        text='😀\n타자마 HR 디본관 <기호> &'
        encoded=text.encode('utf-16-le')
        issues=self.analyze(text);self.assertEqual(len(issues),2)
        for issue in issues:
            self.assertEqual(encoded[issue['start']*2:issue['end']*2].decode('utf-16-le'),issue['original'])

    def test_serial_busy(self):
        with self.review.lock:
            with self.assertRaises(DomainError) as error:self.analyze('타자마')
            self.assertEqual(error.exception.status,429)

    def test_reload_errors_and_terms_envelope(self):
        (ROOT/'test_runs').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT/'test_runs') as directory:
            path=Path(directory)/'terms.json';path.write_text('[]',encoding='utf-8')
            service=KoreanReview(path);item=SimpleNamespace(id='s',text='타자마')
            self.assertEqual(service.review([item])['items'][0]['issues'],[])
            mapping={'terms':[{'correct':'파자마','incorrect':['타자마'],'reason':'시험'}]}
            path.write_text(json.dumps(mapping,ensure_ascii=False),encoding='utf-8')
            self.assertEqual(service.review([item])['items'][0]['issues'][0]['suggestion'],'파자마')
            path.write_text('{bad}',encoding='utf-8')
            with self.assertRaises(DomainError) as error:service.review([item])
            self.assertIn('JSON 오류',str(error.exception))
            path.write_text('[]',encoding='utf-8')
            self.assertEqual(service.review([item])['items'][0]['issues'],[])

    def test_noop_mapping_rejected(self):
        (ROOT/'test_runs').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT/'test_runs') as directory:
            path=Path(directory)/'terms.json'
            path.write_text(json.dumps([{'correct':'주','incorrect':['주'],'reason':'동일'}]),encoding='utf-8')
            with self.assertRaises(DomainError):KoreanReview(path).review([SimpleNamespace(id='s',text='주')])

    def test_api_is_read_only_and_bounded_and_four_saved_downloads(self):
        (ROOT/'test_runs').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT/'test_runs') as directory:
            settings=Settings(root=Path(directory));store=Store(settings.data/'workspace.sqlite3')
            bid=store.register([{'id':'review','name':'검수.mp4','relative_path':'검수.mp4',
                'path':ROOT/'test_video.mp4','digest':'fixture','duration':2}])
            store.start(bid,'small');store.complete('review',[{'start':0,'end':1,'text':'타자마를 착용하지 마세요.'}]);store.finish_batch(bid)
            before=store.result('review');sid=before['segments'][0]['id']
            with TestClient(create_app(settings)) as client:
                headers={'X-Workspace-Token':client.get('/api/config').json()['token']}
                body={'revision':0,'segments':[{'id':sid,'text':'타자마 HR 디본관'}]}
                response=client.post('/api/videos/review/review',json=body,headers=headers)
                self.assertEqual(response.status_code,200,response.text)
                self.assertEqual(response.json()['engine'],'term_dictionary')
                self.assertEqual(len(response.json()['items'][0]['issues']),2)
                self.assertEqual(store.result('review'),before)
                body['segments'][0]['id']='foreign'
                self.assertEqual(client.post('/api/videos/review/review',json=body,headers=headers).status_code,400)
                body['segments']=[{'id':sid,'text':'가'*1001}]
                self.assertEqual(client.post('/api/videos/review/review',json=body,headers=headers).status_code,422)
                saved=store.save('review',0,[{'id':sid,'text':'파자마를 착용하지 마세요.'}])
                self.assertEqual(saved['segments'][0]['original_text'],before['segments'][0]['original_text'])
                for fmt in ('txt','srt','vtt','smi'):
                    self.assertEqual(client.get('/api/videos/review/download?format='+fmt).content,export_text(saved['segments'],fmt))


if __name__=='__main__':unittest.main()
