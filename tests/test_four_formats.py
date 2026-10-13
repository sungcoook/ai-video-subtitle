import hashlib
import html
import io
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

import av
from fastapi.testclient import TestClient
from backend.app.config import ROOT, Settings
from backend.app.main import create_app
from backend.app.store import DomainError, export_text
from tests.test_app import video_bytes


class SAMIParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.events=[]; self.moment=None; self.text=[]; self.in_caption=False

    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag=='sync': self.moment=int(attrs['start']); self.text=[]
        elif tag=='p': self.in_caption=attrs.get('class')=='KRCC'
        elif tag=='br' and self.in_caption: self.text.append('\n')

    def handle_data(self,data):
        if self.in_caption: self.text.append(data)

    def handle_endtag(self,tag):
        if tag=='p': self.in_caption=False
        elif tag=='sync': self.events.append((self.moment,''.join(self.text).strip()))


def parse_sami(data,encoding='utf-8'):
    parser=SAMIParser();parser.feed(data.decode(encoding));return dict(parser.events)


class SAMIFormatTests(unittest.TestCase):
    def test_unicode_multiline_escaping_and_gap_end_clear(self):
        rows=[{'start':1.23,'end':3.8,'saved_text':'한국어 <b>기호</b> & "문구"\n다음 줄'},
              {'start':5,'end':7.2,'saved_text':'마지막 문구'}]
        data=export_text(rows,'smi');text=data.decode('utf-8')
        self.assertTrue(text.startswith('<SAMI>\n'))
        self.assertTrue(text.endswith('</SAMI>\n'))
        self.assertIn('charset=UTF-8',text);self.assertIn('lang: ko-KR',text)
        self.assertIn('&lt;b&gt;기호&lt;/b&gt; &amp;',text)
        self.assertNotIn('<b>기호</b>',text)
        self.assertEqual(parse_sami(data),{0:'',1230:rows[0]['saved_text'],3800:'',5000:rows[1]['saved_text'],7200:''})

    def test_adjacent_cues_do_not_clear_next_caption(self):
        rows=[{'start':0,'end':2,'saved_text':'첫 문구'},{'start':2,'end':3,'saved_text':'다음 문구'}]
        self.assertEqual(parse_sami(export_text(rows,'smi')),{0:'첫 문구',2000:'다음 문구',3000:''})

    def test_overlapping_cues_keep_each_active_text(self):
        rows=[{'start':0,'end':3,'saved_text':'앞 문구'},{'start':2,'end':4,'saved_text':'뒤 문구'}]
        self.assertEqual(parse_sami(export_text(rows,'smi')),{0:'앞 문구',2000:'앞 문구\n뒤 문구',3000:'뒤 문구',4000:''})

    def test_cp949_is_optional_strict_and_utf8_preserves_emoji(self):
        rows=[{'start':0,'end':1,'saved_text':'한국어 자막'}]
        encoded=export_text(rows,'smi','cp949')
        self.assertIn('charset=CP949',encoded.decode('cp949'))
        self.assertEqual(parse_sami(encoded,'cp949')[0],'한국어 자막')
        rows[0]['saved_text']='한국어 😀'
        with self.assertRaises(DomainError): export_text(rows,'smi','cp949')
        self.assertIn('😀',export_text(rows,'smi').decode('utf-8'))
        with self.assertRaises(DomainError): export_text(rows,'srt','cp949')

    def test_rounding_and_empty_captions(self):
        self.assertEqual(parse_sami(export_text([],'smi')),{0:''})
        rows=[{'start':59.9996,'end':60.0001,'saved_text':'짧은 문구'}]
        self.assertEqual(parse_sami(export_text(rows,'smi')),{0:'',60000:'짧은 문구',60001:''})


class FourFormatAPITests(unittest.TestCase):
    def setUp(self):
        (ROOT/'data/qa').mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=ROOT/'data/qa')
        self.settings=Settings(root=Path(self.temp.name))
        self.settings.ffmpeg=Settings().ffmpeg
        self.client=TestClient(create_app(self.settings),raise_server_exceptions=False);self.client.__enter__()
        self.cfg=self.client.get('/api/config').json();self.headers={'X-Workspace-Token':self.cfg['token']}
        self.store=self.client.app.state.store
        self.source=Path(self.temp.name)/'test-only.mp4';self.source.write_bytes(video_bytes(2))
        bid=self.store.register([{'id':'formats','name':'네 형식 시험.mp4','relative_path':'네 형식 시험.mp4',
            'path':self.source,'digest':'test','duration':2}])
        self.store.start(bid,'small')
        self.store.complete('formats',[{'start':0,'end':.8,'text':'첫 원본'},{'start':1,'end':1.8,'text':'다음 원본'}])
        self.baseline=self.store.result('formats')
        self.sid=self.baseline['segments'][0]['id']

    def tearDown(self):
        self.client.__exit__(None,None,None);self.temp.cleanup()

    def test_preview_draft_uses_download_serializer_without_saving(self):
        draft='미저장 한국어 <기호> & 문구\n둘째 줄'
        body={'revision':0,'changes':[{'id':self.sid,'text':draft}]}
        for fmt in ('txt','srt','vtt','smi'):
            response=self.client.post(f'/api/videos/formats/preview?format={fmt}',headers=self.headers,json=body)
            self.assertEqual(response.status_code,200,response.text)
            rows=[dict(s) for s in self.baseline['segments']];rows[0]['saved_text']=draft
            expected=export_text(rows,fmt).decode('utf-8-sig' if fmt=='txt' else 'utf-8')
            self.assertEqual(response.json()['text'],expected)
            self.assertEqual([c['id'] for c in response.json()['cues']],[s['id'] for s in rows])
            self.assertEqual(self.store.result('formats'),self.baseline)
            saved=self.client.get(f'/api/videos/formats/download?format={fmt}')
            self.assertEqual(saved.content,export_text(self.baseline['segments'],fmt))

    def test_save_all_downloads_and_preview_content_match(self):
        changed='저장한 한국어 문구\n다음 줄'
        response=self.client.put('/api/videos/formats/subtitles',headers=self.headers,
            json={'revision':0,'changes':[{'id':self.sid,'text':changed}]})
        self.assertEqual(response.status_code,200)
        saved=self.store.result('formats')
        for fmt in ('txt','srt','vtt','smi'):
            response=self.client.get(f'/api/videos/formats/download?format={fmt}')
            self.assertEqual(response.status_code,200)
            self.assertTrue(response.headers['content-disposition'].endswith('.'+fmt))
            preview=self.client.post(f'/api/videos/formats/preview?format={fmt}',headers=self.headers,
                                    json={'revision':1,'changes':[]})
            self.assertEqual(preview.status_code,200)
            self.assertEqual(preview.json()['text'],response.content.decode('utf-8-sig' if fmt=='txt' else 'utf-8'))
        self.assertEqual(parse_sami(self.client.get('/api/videos/formats/download?format=smi').content),
                         {0:changed,800:'',1000:'다음 원본',1800:''})
        self.assertEqual(saved['recognition_original'],self.baseline['recognition_original'])
        self.assertEqual(saved['segments'][0]['original_text'],'첫 원본')

    def test_preview_revision_id_and_encoding_guards(self):
        url='/api/videos/formats/preview?format=smi'
        self.assertEqual(self.client.post(url,json={'revision':0,'changes':[]}).status_code,403)
        self.assertEqual(self.client.post(url,headers=self.headers,json={'revision':4,'changes':[]}).status_code,409)
        self.assertEqual(self.client.post(url,headers=self.headers,json={'revision':0,'changes':[{'id':'wrong','text':'bad'}]}).status_code,400)
        self.assertEqual(self.client.get('/api/videos/formats/download?format=smi&encoding=cp949').status_code,200)
        self.store.save('formats',0,[{'id':self.sid,'text':'이모지 😀'}])
        self.assertEqual(self.client.get('/api/videos/formats/download?format=smi&encoding=cp949').status_code,400)
        self.assertEqual(self.client.get('/api/videos/formats/download?format=smi').status_code,200)

    def test_four_tab_edits_do_not_change_mp4_saved_srt_or_original(self):
        if not self.cfg['ffmpeg']['available']: self.skipTest('FFmpeg unavailable')
        digest=hashlib.sha256(self.source.read_bytes()).hexdigest()
        self.store.save('formats',0,[{'id':self.sid,'text':'네 형식에서 저장한 문구'}])
        rendered=self.client.post('/api/videos/formats/render',headers=self.headers,json={'revision':1})
        self.assertEqual(rendered.status_code,200)
        self.client.app.state.worker.queue.join();rid=rendered.json()['id']
        self.assertEqual(self.store.render(rid)['state'],'completed')
        captions=Path(self.store.render(rid)['path']).parent/'captions.srt'
        self.assertEqual(captions.read_bytes(),self.client.get('/api/videos/formats/download?format=srt').content)
        movie=self.client.get(f'/api/renders/{rid}/download')
        self.assertEqual(movie.status_code,200)
        with av.open(io.BytesIO(movie.content)) as container:
            self.assertGreater(int(next(container.decode(video=0)).to_ndarray(format='rgb24').max()),80)
        self.assertEqual(hashlib.sha256(self.source.read_bytes()).hexdigest(),digest)


if __name__=='__main__':unittest.main(verbosity=2)
