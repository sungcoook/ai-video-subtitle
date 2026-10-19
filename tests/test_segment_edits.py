"""Revision overlays in a private temporary DB, never the workspace DB."""
import json
import tempfile
import unittest
import time
import io
import zipfile
from unittest.mock import patch
from pathlib import Path
from backend.app.store import Store, DomainError, export_text


class SegmentEditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = Store(self.root/'data/workspace.sqlite3')
        bid = self.store.register([dict(id='j', name='test.mp4', relative_path='test.mp4',
            path=Path(self.tmp.name)/'video.mp4', digest='test', duration=20)])
        self.store.start(bid, 'small')
        self.store.complete('j', [dict(start=0, end=2, text='First.'), dict(start=12, end=14, text='Second.')])
        self.store.finish_batch(bid)
        self.bid = bid
        self.original = self.store.result('j')
        self.ids = [s['id'] for s in self.original['segments']]

    def merged(self):
        return [dict(id='draft:'+'a'*32, start=0., end=14., text='First. Second.', source_ids=self.ids)]

    def test_merge_atomic_revision_original_and_four_outputs(self):
        saved = self.store.save('j', 0, [], self.merged())
        self.assertEqual(saved['job']['revision'], 1)
        self.assertEqual(len(saved['segments']), 1)
        self.assertEqual(saved['original_segments'], self.original['segments'])
        self.assertEqual(saved['recognition_original'], self.original['recognition_original'])
        for fmt in ('txt','srt','vtt','smi'):
            self.assertIn(b'First. Second.', export_text(saved['segments'], fmt))
        self.assertEqual(len(self.store.segments('j')), 1)
        _, srt = self.store.create_render('j', 1)
        self.assertIn(b'First. Second.', srt)
        with self.assertRaises(DomainError): self.store.save('j', 0, [], self.merged())

    def test_reject_bad_structure_and_preview_is_read_only(self):
        for start,end in [(2.,1.),(-1.,2.),(0.,21.),(0.,float('nan'))]:
            items=self.merged();items[0].update(start=start,end=end)
            with self.assertRaises(DomainError): self.store.save('j',0,[],items)
            self.assertEqual(self.store.result('j')['job']['revision'],0)
        self.store.preview('j',0,[],self.merged())
        self.assertEqual(self.store.result('j'),self.original)
        with self.store.connection() as db:
            db.execute("CREATE TRIGGER qa_failure BEFORE INSERT ON revisions BEGIN SELECT RAISE(ABORT, 'injected'); END")
        with self.assertRaises(Exception): self.store.save('j',0,[],self.merged())
        self.assertEqual(self.store.result('j'),self.original)

    def test_split_add_and_legacy_text_save_after_structure(self):
        items=[dict(id='draft:'+'b'*32,start=0.,end=1.,text='First',source_ids=[self.ids[0]]),
               dict(id='draft:'+'c'*32,start=1.,end=2.,text='.',source_ids=[self.ids[0]]),
               dict(id='draft:'+'d'*32,start=5.,end=6.,text='Manual.',source_ids=[]),
               dict(id=self.ids[1],start=12.,end=14.,text='Second.',source_ids=[self.ids[1]])]
        saved=self.store.save('j',0,[],items)
        self.assertEqual([s['sequence'] for s in saved['segments']],[1,2,3,4])
        saved=self.store.save('j',1,[dict(id=items[2]['id'],text='Edited.')])
        self.assertEqual(saved['segments'][2]['saved_text'],'Edited.')
        self.assertEqual(saved['original_segments'],self.original['segments'])
        items[2]['start']=1.5
        with self.assertRaises(DomainError):self.store.save('j',2,[],items)

    def test_gap_is_preserved_in_vtt_srt_and_smi(self):
        rows=self.original['segments']
        for fmt in ('srt','vtt'):
            text=export_text(rows,fmt).decode()
            self.assertIn('00:00:12',text)
            self.assertNotIn('00:00:02,000 --> 00:00:14',text)
        smi=export_text(rows,'smi').decode()
        self.assertIn('<SYNC Start="2000"><P Class="KRCC">&nbsp;',smi)

    def test_overlap_reports_exact_pair_range_duration_and_preserves_saved_data(self):
        def rows():
            return [dict(id=s['id'],start=s['start'],end=s['end'],text=s['saved_text'],source_ids=[s['id']]) for s in self.original['segments']]
        for field,value,expected_range,duration in [('start',1.5,'00:00:01.500 ~ 00:00:02.000','0.500'),
                                                    ('end',13.,'00:00:12.000 ~ 00:00:13.000','1.000')]:
            items=rows();items[1 if field=='start' else 0][field]=value
            with self.assertRaises(DomainError) as error:self.store.save('j',0,[],items)
            message=str(error.exception)
            for part in ('001번','002번',expected_range,duration+'초'):
                self.assertIn(part,message)
            self.assertEqual(self.store.result('j'),self.original)
        # Full containment uses the actual intersection, not end-start of a gap.
        items=rows();items[0]['end']=16.
        with self.assertRaises(DomainError) as error:self.store.preview('j',0,[],items)
        self.assertIn('2.000초',str(error.exception))
        self.assertEqual(self.store.result('j'),self.original)
        items=rows();items[0]['end']=12.
        self.assertEqual(self.store.save('j',0,[],items)['job']['revision'],1)

    def test_api_structure_preview_review_and_zip_use_same_revision(self):
        from fastapi.testclient import TestClient
        from backend.app.main import create_app
        from backend.app.config import Settings
        terms=self.root/'terms.csv';terms.write_text('incorrect,correct\nFirst,Third\n',encoding='utf-8-sig')
        before=terms.read_bytes()
        with patch.dict('os.environ',{'SUBTITLE_TERM_DICTIONARY':str(terms)}), TestClient(create_app(Settings(root=self.root),model_factory=lambda _:None)) as client:
            headers={'X-Workspace-Token':client.get('/api/config').json()['token']}
            payload=dict(revision=0,changes=[],segments=self.merged())
            preview=client.post('/api/videos/j/preview?format=srt',headers=headers,json=payload)
            self.assertEqual(preview.status_code,200,preview.text)
            self.assertEqual(self.store.result('j')['job']['revision'],0)
            response=client.put('/api/videos/j/subtitles',headers=headers,json=payload)
            self.assertEqual(response.status_code,200,response.text)
            sid=response.json()['segments'][0]['id']
            review=client.post('/api/videos/j/review',headers=headers,json=dict(revision=1,segments=[dict(id=sid,text='First. Second.')]))
            self.assertEqual(review.status_code,200,review.text)
            self.assertTrue(review.json()['items'][0]['issues'])
            candidate=client.post('/api/videos/j/dictionary-candidates',headers=headers,json=dict(revision=1,excluded_pairs=[]))
            self.assertEqual(candidate.json()['candidates'],[])
            for fmt in ('txt','srt','vtt','smi'):
                plan=client.get(f'/api/batches/{self.bid}/download-plan?format={fmt}').json()
                self.assertEqual(plan['available'],1)
                task=client.post(f'/api/batches/{self.bid}/downloads',headers=headers,json=dict(format=fmt,encoding='utf-8',plan_key=plan['plan_key'],allow_partial=True)).json()
                deadline=time.monotonic()+8
                while time.monotonic()<deadline:
                    state=client.get('/api/batch-downloads/'+task['id']).json()
                    if state['state'] in ('ready','failed'):break
                    time.sleep(.02)
                self.assertEqual(state['state'],'ready',state)
                data=client.get('/api/batch-downloads/'+task['id']+'/file')
                with zipfile.ZipFile(io.BytesIO(data.content)) as archive:
                    self.assertEqual(len(archive.namelist()),1)
                    self.assertIn(b'First. Second.',archive.read(archive.namelist()[0]))
            self.assertEqual(client.put('/api/videos/j/subtitles',headers=headers,json=payload).status_code,409)
            bad=self.merged();bad[0]['end']=30.
            self.assertEqual(client.put('/api/videos/j/subtitles',headers=headers,json=dict(revision=1,changes=[],segments=bad)).status_code,400)
        self.assertEqual(terms.read_bytes(),before)


if __name__=='__main__':unittest.main()
