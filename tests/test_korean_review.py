import builtins
import hashlib
import json
import csv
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
from tests.dictionary_fixture import write_dictionary


class KoreanReviewTests(unittest.TestCase):
    def setUp(self):
        (ROOT/'test_runs').mkdir(exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=ROOT/'test_runs')
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name)/'terms.csv'
        write_dictionary(self.path)
        self.review = KoreanReview(self.path)
        environment = patch.dict('os.environ', {'SUBTITLE_TERM_DICTIONARY':str(self.path)})
        environment.start()
        self.addCleanup(environment.stop)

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

    def test_reload_csv_errors_and_recovery(self):
        (ROOT/'test_runs').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT/'test_runs') as directory:
            path=Path(directory)/'terms.csv';path.write_text('incorrect,correct\r\n',encoding='utf-8-sig')
            service=KoreanReview(path);item=SimpleNamespace(id='s',text='타자마')
            self.assertEqual(service.review([item])['items'][0]['issues'],[])
            path.write_text('incorrect,correct\r\n타자마,파자마\r\n',encoding='utf-8-sig')
            self.assertEqual(service.review([item])['items'][0]['issues'][0]['suggestion'],'파자마')
            path.write_text('incorrect,correct\n"bad',encoding='utf-8-sig')
            with self.assertRaises(DomainError) as error:service.review([item])
            self.assertIn('CSV 오류',str(error.exception))
            path.write_text('incorrect,correct\r\n',encoding='utf-8-sig')
            self.assertEqual(service.review([item])['items'][0]['issues'],[])

    def test_noop_mapping_rejected(self):
        (ROOT/'test_runs').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT/'test_runs') as directory:
            path=Path(directory)/'terms.csv'
            path.write_text('incorrect,correct\n주,주\n',encoding='utf-8-sig')
            with self.assertRaises(DomainError):KoreanReview(path).review([SimpleNamespace(id='s',text='주')])

    def test_legacy_json_variants_can_be_loaded_without_changing_source(self):
        source=ROOT/'backend/dictionaries/korean_terms.json'
        raw=source.read_bytes();data=json.loads(raw.decode('utf-8-sig'))
        if isinstance(data,dict):data=data['terms']
        expected=[{'incorrect':wrong,'correct':item['correct']} for item in data for wrong in item['incorrect']]
        # Exercise the historical schema conversion in a temporary CSV only.
        target=self.path
        with target.open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=['incorrect','correct'])
            writer.writeheader();writer.writerows(expected)
        with target.open(encoding='utf-8-sig',newline='') as f:
            actual=list(csv.DictReader(f))
        for mapping in expected:self.assertIn(mapping,actual)
        self.assertTrue(target.read_bytes().startswith(b'\xef\xbb\xbf'))
        self.assertEqual(source.read_bytes(),raw)
        service=KoreanReview(target)
        for mapping in expected:
            issues=service.review([SimpleNamespace(id='s',text=mapping['incorrect'])])['items'][0]['issues']
            self.assertTrue(any(issue['suggestion']==mapping['correct'] for issue in issues))

    def test_csv_quoted_commas_quotes_newlines_and_multiple_variants(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'test_runs') as directory:
            path=Path(directory)/'terms.csv'
            with path.open('w',encoding='utf-8-sig',newline='') as f:
                writer=csv.writer(f);writer.writerow(['incorrect','correct'])
                writer.writerows([['HR 디본관','HRD 본관'],['HR디 본관','HRD 본관'],['오,류','정,답 "표현"']])
            service=KoreanReview(path)
            result=service.review([SimpleNamespace(id='s',text='HR 디본관 HR디 본관 오,류')])
            self.assertEqual(len(result['items'][0]['issues']),3)
            self.assertEqual(result['items'][0]['issues'][2]['suggestion'],'정,답 "표현"')

    def test_csv_wrong_headers_columns_encoding_and_locked_file(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'test_runs') as directory:
            path=Path(directory)/'terms.csv'
            for text in ('correct,incorrect\n','incorrect,correct\n타자마\n','incorrect,correct\n타자마,파자마,extra\n','incorrect,correct\n"타\n자마",파자마\n'):
                path.write_text(text,encoding='utf-8-sig')
                with self.assertRaises(DomainError):KoreanReview(path).review([SimpleNamespace(id='s',text='타자마')])
            path.write_bytes(b'\xff\xff')
            with self.assertRaises(DomainError):KoreanReview(path).review([SimpleNamespace(id='s',text='타자마')])
            with patch.object(Path,'open',side_effect=PermissionError('Excel lock')):
                with self.assertRaises(DomainError) as error:KoreanReview(path).review([SimpleNamespace(id='s',text='타자마')])
                self.assertIn('편집·저장',str(error.exception))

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
