"""
test_stage_times.py - 처리 현황의 단계별 소요 시간 기록(stage_times, job_stage_times 테이블).

무엇을 고정하나:
  1. 단계에 들어가면 이전 단계가 닫히고, 같은 단계에 다시 들어가도 구간이 새로 열리지 않는다.
  2. 일시중지 뒤 이어 하면 이어 쌓고, 멈춰 있던 시간은 세지 않는다.
  3. 서버가 꺼졌다 켜지면(recover) 열린 구간을 버린다.
  4. 지정한 단계만 지울 수 있고, Worker.set_phase 가 화면 단계를 시간 단계로 옮긴다.
왜: 기록이 틀리면 처리 현황이 멈춘 시간까지 세거나 끝없이 늘어난다.
"""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend.app import stage_times
from backend.app.config import Settings
from backend.app.store import Store
from backend.app.worker import Worker


class StageTimesTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.settings = Settings(root=root)
        self.store = Store(self.settings.data / 'workspace.sqlite3')
        batch = self.store.register([dict(id='job', name='a.mp4', relative_path='a.mp4', path=root / 'a.mp4',
                                          digest='d' * 64, duration=60)])
        self.store.start(batch, 'turbo')

    def at(self, moment, action, *args):
        """시각을 moment 로 고정하고 stage_times 함수를 부른다."""
        with patch('backend.app.stage_times.time.time', return_value=moment), self.store.connection() as db:
            action(db, 'job', *args)

    def times(self):
        with self.store.connection() as db:
            return stage_times.read(db, 'job')

    def test_entering_a_stage_closes_the_previous_one_once(self):
        self.at(100, stage_times.enter, 'audio')
        self.at(105, stage_times.enter, 'audio')   # 같은 단계: 구간을 새로 열지 않는다
        self.at(110, stage_times.enter, 'subtitle')
        self.assertEqual(self.times(), {'audio': {'seconds': 10, 'started': None},
                                        'subtitle': {'seconds': 0, 'started': 110}})

    def test_pause_time_is_not_counted_and_work_keeps_adding(self):
        self.at(100, stage_times.enter, 'subtitle')
        self.at(130, stage_times.close)
        self.at(1000, stage_times.enter, 'subtitle')
        self.at(1020, stage_times.close)
        self.assertEqual(self.times()['subtitle'], {'seconds': 50, 'started': None})

    def test_restart_drops_the_open_span(self):
        self.at(100, stage_times.enter, 'chapter')
        self.store.recover()
        self.assertEqual(self.times()['chapter'], {'seconds': 0, 'started': None})

    def test_reset_removes_only_named_stages(self):
        self.at(100, stage_times.enter, 'audio')
        self.at(110, stage_times.enter, 'summary')
        self.at(120, stage_times.close)
        self.at(130, stage_times.reset, 'summary')
        self.assertEqual(list(self.times()), ['audio'])
        self.at(140, stage_times.reset)
        self.assertEqual(self.times(), {})

    def test_worker_phase_maps_to_stage(self):
        worker = Worker(self.store, self.settings)
        worker.set_phase('job', 'model_loading')
        worker.set_phase('job', 'audio_analysis')
        self.assertIsNotNone(self.times()['audio']['started'])
        worker.set_phase('job', 'transcription')
        worker.set_phase('job', 'transcription', progress=True)
        times = self.times()
        self.assertIsNone(times['audio']['started'])
        self.assertIsNotNone(times['subtitle']['started'])


if __name__ == '__main__':
    unittest.main()
