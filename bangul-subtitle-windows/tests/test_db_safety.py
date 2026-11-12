"""DB 안전성 계약을 고정한다: 동시 쓰기, 중간 실패 시 되돌리기, 옛 스키마 올리기.

- Worker 의 진행률 쓰기와 요청 스레드의 저장·일시중지가 겹쳐도 'database is locked' 없이 모두 끝난다.
- 저장(텍스트·구조 편집)이 중간에 실패하면 revision·저장본·자막 행이 하나도 바뀌지 않는다.
- 추가 열이 없는 옛 DB 를 열면 열이 붙고 기존 행은 그대로 읽힌다.
가짜 객체: Store._result 를 patch 로 실패시킨다. 영상 파일은 디코딩하지 않는다.
"""
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.app.store import Store
from backend.app.store_schema import ADDED_COLUMNS, SCHEMA


class StoreSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = Store(self.root / 'data/workspace.sqlite3')

    def batch(self, *names):
        """영상들을 등록·시작하고 묶음 ID 를 돌려준다. 영상 ID 는 이름의 확장자를 뗀 값이다."""
        entries = []
        for name in names:
            source = self.root / name
            source.write_bytes(b'never decoded')
            entries.append(dict(id=Path(name).stem, name=name, relative_path=name, path=source,
                                digest='f' * 64, duration=10))
        batch_id = self.store.register(entries)
        self.store.start(batch_id, 'turbo')
        return batch_id

    def completed(self, job_id):
        self.store.claim_job(job_id)
        self.store.complete(job_id, [dict(start=0, end=4, text='첫 문장은 충분히 긴 자막입니다.'),
                                     dict(start=6, end=10, text='둘째 문장도 충분히 긴 자막입니다.')])
        return self.store.result(job_id)

    def test_worker_progress_and_request_writes_do_not_collide(self):
        batch_id = self.batch('done.mp4', 'busy.mp4')
        result = self.completed('done')
        self.store.claim_job('busy')
        segment_id = result['segments'][0]['id']
        errors, rounds = [], 60

        def worker_progress():
            try:
                for step in range(rounds):
                    self.store.update_job('busy', processed=step / 10, progress=step / rounds)
            except Exception as exc:   # 스레드 안의 실패를 본 스레드에서 단언한다
                errors.append(exc)

        def user_saves():
            try:
                for revision in range(rounds):
                    self.store.save('done', revision, [dict(id=segment_id, text=f'수정 {revision}')])
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker_progress), threading.Thread(target=user_saves)]
        for thread in threads:
            thread.start()
        self.assertTrue(self.store.request_stop(batch_id))   # 쓰기가 겹치는 동안의 일시중지
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(self.store.job('done')['revision'], rounds)
        self.assertEqual(self.store.job('busy')['state'], 'stop_requested')

    def test_failed_save_leaves_no_partial_write(self):
        self.batch('done.mp4')
        result = self.completed('done')
        first, second = result['segments']
        merged = [dict(id=first['id'], start=0, end=10, text='합친 줄', source_ids=[first['id'], second['id']])]
        for changes, structure in (([dict(id=first['id'], text='바뀐 줄')], None), ([], merged)):
            with self.subTest(structure=bool(structure)):
                with patch.object(self.store, '_result', side_effect=OSError('disk full')), self.assertRaises(OSError):
                    self.store.save('done', 0, changes, structure)
                with self.store.connection() as db:
                    self.assertEqual(db.execute('SELECT count(*) FROM revisions').fetchone()[0], 0)
                after = self.store.result('done')
                self.assertEqual(after['job']['revision'], 0)
                self.assertEqual([row['saved_text'] for row in after['segments']], ['첫 문장은 충분히 긴 자막입니다.', '둘째 문장도 충분히 긴 자막입니다.'])

    def test_old_database_without_added_columns_is_upgraded(self):
        path = self.root / 'old/workspace.sqlite3'
        path.parent.mkdir()
        db = sqlite3.connect(path)
        db.executescript(SCHEMA)   # 처음 배포 때의 표만 있다(추가 열 없음)
        db.execute("INSERT INTO batches (id,created,model,state) VALUES ('b',1,'turbo','completed')")
        db.execute("INSERT INTO jobs (id,batch_id,name,relative_path,path,digest,position,state,duration,model) "
                   "VALUES ('j','b','a.mp4','a.mp4','a.mp4','f',0,'completed',3,'turbo')")
        db.commit()
        db.close()
        store = Store(path)
        with store.connection() as upgraded:
            for table, additions in ADDED_COLUMNS.items():
                columns = {row['name'] for row in upgraded.execute(f'PRAGMA table_info({table})')}
                self.assertLessEqual(set(additions), columns)
        job = store.job('j')
        self.assertEqual((job['segmentation_mode'], job['segmentation_timing'], job['model']),
                         ('auto', 'original', 'turbo'))
        self.assertEqual(store.batches()[0]['subtitles_only'], 0)


if __name__ == '__main__':
    unittest.main()
