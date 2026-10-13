import re
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from backend.app.config import ROOT, Settings
from backend.app.main import create_app
from backend.app.store import DomainError, export_text


class WebVTTFormatTests(unittest.TestCase):
    def test_header_encoding_timestamps_and_multiline(self):
        rows=[{'start':1.23,'end':3.8,'original_text':'원본','saved_text':'저장한 한국어\n둘째 줄'},
              {'start':3601.005,'end':3603.25,'saved_text':'다음 구간'}]
        data=export_text(rows,'vtt')
        self.assertTrue(data.startswith(b'WEBVTT\n\n'))
        self.assertFalse(data.startswith(b'\xef\xbb\xbf'))
        text=data.decode('utf-8',errors='strict')
        self.assertIn('00:00:01.230 --> 00:00:03.800',text)
        self.assertIn('01:00:01.005 --> 01:00:03.250',text)
        self.assertIn('저장한 한국어\n둘째 줄',text)
        cues=text.strip().split('\n\n')[1:]
        self.assertEqual(len(cues),2)
        for i,cue in enumerate(cues,1):
            lines=cue.splitlines()
            self.assertEqual(lines[0],str(i))
            self.assertRegex(lines[1],r'^\d{2,}:\d{2}:\d{2}\.\d{3} --> \d{2,}:\d{2}:\d{2}\.\d{3}$')

    def test_plain_text_markup_arrow_and_blank_lines_are_safe(self):
        data=export_text([{'start':0,'end':1,'saved_text':'<b>문구</b> & -->\r\n\r\n다음 줄'}],'vtt').decode()
        self.assertIn('&lt;b&gt;문구&lt;/b&gt; &amp; --&gt;',data)
        self.assertIn('\n\u00a0\n다음 줄',data)
        self.assertEqual(len(data.strip().split('\n\n')),2)

    def test_rounding_boundary_positive_duration_and_empty_file(self):
        text=export_text([{'start':59.9996,'end':60.0001,'saved_text':'짧은 구간'}],'vtt').decode()
        self.assertIn('00:01:00.000 --> 00:01:00.001',text)
        self.assertEqual(export_text([],'vtt'),b'WEBVTT\n\n')

    def test_invalid_time_order_and_control_characters_are_rejected(self):
        for start,end in [(-1,2),(2,1),(float('nan'),2),(0,float('inf'))]:
            with self.assertRaises(DomainError): export_text([{'start':start,'end':end,'saved_text':'문구'}],'vtt')
        with self.assertRaises(DomainError):
            export_text([{'start':3,'end':4,'saved_text':'뒤'}, {'start':1,'end':2,'saved_text':'앞'}],'vtt')
        with self.assertRaises(DomainError): export_text([{'start':0,'end':1,'saved_text':'\x00'}],'vtt')

    def test_srt_and_txt_serialization_remain_unchanged(self):
        rows=[{'start':1.23,'end':3.8,'saved_text':'한국어 <문구> & 기호'}]
        self.assertEqual(export_text(rows,'srt'),'1\n00:00:01,230 --> 00:00:03,800\n한국어 <문구> & 기호\n\n'.encode('utf-8'))
        self.assertEqual(export_text(rows,'txt'),'한국어 <문구> & 기호\n'.encode('utf-8-sig'))


class WebVTTDownloadTests(unittest.TestCase):
    def test_saved_revision_content_type_filename_and_original_preserved(self):
        (ROOT/'data/qa').mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT/'data/qa') as directory:
            settings=Settings(root=Path(directory))
            with TestClient(create_app(settings)) as client:
                config=client.get('/api/config').json()
                store=client.app.state.store
                bid=store.register([{'id':'vtt-test','name':'한글 영상.mp4','relative_path':'한글 영상.mp4',
                    'path':Path(directory)/'unused.mp4','digest':'test','duration':4}])
                store.start(bid,'small',3)
                self.assertEqual(client.get('/api/videos/vtt-test/download?format=vtt').status_code,409)
                store.complete('vtt-test',[{'start':1.23,'end':3.8,'text':'AI 원본 문구'}])
                before=store.result('vtt-test')
                sid=before['segments'][0]['id']
                response=client.put('/api/videos/vtt-test/subtitles',headers={'X-Workspace-Token':config['token']},
                    json={'revision':0,'changes':[{'id':sid,'text':'최신 저장 자막\nCC 검수'}]})
                self.assertEqual(response.status_code,200)
                saved=store.result('vtt-test')
                vtt=client.get('/api/videos/vtt-test/download?format=vtt')
                self.assertEqual(vtt.status_code,200)
                self.assertEqual(vtt.headers['content-type'],'text/vtt; charset=utf-8')
                self.assertTrue(vtt.headers['content-disposition'].endswith('.vtt'))
                self.assertIn('최신 저장 자막\nCC 검수',vtt.content.decode('utf-8'))
                self.assertNotIn('AI 원본 문구',vtt.content.decode('utf-8'))
                srt=client.get('/api/videos/vtt-test/download?format=srt')
                self.assertEqual(srt.status_code,200)
                self.assertIn('최신 저장 자막\nCC 검수',srt.text)
                self.assertEqual(store.result('vtt-test'),saved)
                self.assertEqual(saved['recognition_original'],before['recognition_original'])
                self.assertEqual(saved['job']['interval_seconds'],3)
                self.assertIn('download-vtt',client.get('/').text)
                self.assertIn("download('vtt')",client.get('/assets/app.js').text)


if __name__=='__main__': unittest.main(verbosity=2)
