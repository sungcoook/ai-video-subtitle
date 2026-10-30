"""Independent paths through checkpoint opening with isolated files."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch, sentinel

from backend.app.checkpoints import Checkpoints
from backend.app.file_safety import sha256_file as digest_file
from backend.app.errors import DomainError


class CheckpointOpenBasisTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.manager = Checkpoints(sentinel.store, SimpleNamespace(data=self.folder))
        self.identity = {'job_id': 'job', 'model': 'turbo'}
        self.job = {'id': 'job'}

    def execute(self, payload, create=False, link=False):
        with patch.object(self.manager, 'identity', return_value=self.identity), \
             patch.object(self.manager, 'read', return_value=payload), \
             patch.object(self.manager, 'write') as write, \
             patch('backend.app.checkpoints.safe_directory', return_value=self.folder), \
             patch.object(Path, 'is_symlink', return_value=link):
            result = self.manager.open(self.job, {'language': 'ko'}, create=create)
            return result, write.call_count

    def prepared(self, digest='wrong'):
        return {'identity': self.identity, 'status': 'prepared', 'audio_sha256': digest}

    def test_missing_without_create(self):
        with self.assertRaisesRegex(DomainError, '체크포인트가 없습니다'):
            self.execute(None)

    def test_missing_with_create(self):
        value, writes = self.execute(None, create=True)
        self.assertEqual((value['status'], value['cursor'], writes), ('initialized', 0, 1))
        self.assertEqual(value['identity'], self.identity)

    def test_identity_mismatch(self):
        with self.assertRaisesRegex(DomainError, '체크포인트와 다릅니다'):
            self.execute({'identity': {'job_id': 'other'}, 'status': 'initialized'})

    def test_initialized_resume(self):
        payload = {'identity': self.identity, 'status': 'initialized'}
        self.assertEqual(self.execute(payload), (payload, 0))

    def test_prepared_resume_with_valid_audio(self):
        audio = self.folder / 'audio.npy'; audio.write_bytes(b'fixture')
        payload = self.prepared(digest_file(audio))
        self.assertEqual(self.execute(payload), (payload, 0))

    def test_prepared_audio_symlink_is_rejected(self):
        with self.assertRaisesRegex(DomainError, '음성 파일이 손상되거나 없습니다'):
            self.execute(self.prepared(), link=True)

    def test_prepared_audio_missing_is_rejected(self):
        with self.assertRaisesRegex(DomainError, '음성 파일이 손상되거나 없습니다'):
            self.execute(self.prepared())

    def test_prepared_audio_digest_mismatch_is_rejected(self):
        (self.folder / 'audio.npy').write_bytes(b'fixture')
        with self.assertRaisesRegex(DomainError, '음성 파일이 손상되거나 없습니다'):
            self.execute(self.prepared())


if __name__ == '__main__':
    unittest.main()
