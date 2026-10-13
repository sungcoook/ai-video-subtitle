"""Read-only source streaming checks; isolated data and no model inference."""
import hashlib
import unittest
from datetime import datetime

from fastapi.testclient import TestClient
from backend.app.config import ROOT, Settings
from backend.app.main import create_app
from tests.test_app import video_bytes


class VideoSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = ROOT/'test_runs'/('video-source-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
        cls.root.mkdir(parents=True)
        cls.source = cls.root/'read-only.mp4'
        cls.content = video_bytes(2)
        cls.source.write_bytes(cls.content)
        cls.original_hash = hashlib.sha256(cls.content).digest()
        cls.client = TestClient(create_app(Settings(root=cls.root)))
        cls.client.__enter__()
        cls.client.app.state.store.register([{'id':'source-test', 'name':cls.source.name,
            'relative_path':cls.source.name, 'path':cls.source, 'duration':2, 'digest':'sample'}])
        cls.client.app.state.store.register([{'id':'missing-test', 'name':'missing.mp4',
            'relative_path':'missing.mp4', 'path':cls.root/'absent.mp4', 'duration':2, 'digest':'sample'}])

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None,None,None)
        assert hashlib.sha256(cls.source.read_bytes()).digest()==cls.original_hash

    def test_full_source_and_policy(self):
        r=self.client.get('/api/videos/source-test/source')
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.content,self.content)
        self.assertEqual(r.headers['content-type'],'video/mp4')
        self.assertEqual(r.headers['content-disposition'],'inline')
        self.assertEqual(r.headers['accept-ranges'],'bytes')
        self.assertIn("media-src 'self' blob:",r.headers['content-security-policy'])

    def test_partial_and_suffix(self):
        r=self.client.get('/api/videos/source-test/source',headers={'Range':'bytes=10-39'})
        self.assertEqual(r.status_code,206)
        self.assertEqual(r.content,self.content[10:40])
        self.assertEqual(r.headers['content-range'],f'bytes 10-39/{len(self.content)}')
        r=self.client.get('/api/videos/source-test/source',headers={'Range':'bytes=-16'})
        self.assertEqual(r.status_code,206)
        self.assertEqual(r.content,self.content[-16:])

    def test_head_invalid_range_and_missing(self):
        r=self.client.head('/api/videos/source-test/source')
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.content,b'')
        self.assertEqual(int(r.headers['content-length']),len(self.content))
        self.assertEqual(self.client.get('/api/videos/source-test/source',headers={'Range':'bytes=999999999-'}).status_code,416)
        self.assertEqual(self.client.get('/api/videos/unknown/source').status_code,404)
        self.assertEqual(self.client.get('/api/videos/missing-test/source').status_code,404)


if __name__=='__main__':unittest.main()
