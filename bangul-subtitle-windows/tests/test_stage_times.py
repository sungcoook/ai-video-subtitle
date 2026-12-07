"""
test_stage_times.py - 처리 현황의 단계별 소요 시간 기록(stage_times, job_stage_times 테이블).

무엇을 고정하나:
  1. 단계에 들어가면 이전 단계가 닫히고, 같은 단계에 다시 들어가도 구간이 새로 열리지 않는다.
  2. 일시중지 뒤 이어 하면 이어 쌓고, 멈춰 있던 시간은 세지 않는다.
  3. 서버가 꺼졌다 켜지면(recover) 열린 구간을 버린다.
  4. 지정한 단계만 지울 수 있고, Worker.set_phase 가 화면 단계를 시간 단계로 옮긴다.
왜: 기록이 틀리면 처리 현황이 멈춘 시간까지 세거나 끝없이 늘어난다.

가짜 객체·fixture: 임시 폴더의 실제 SQLite(Store), support.store_fixtures.register_videos 로 등록한 영상 하나.
  시각은 at() 이 backend.app.stage_times.time.time 을 patch 해 정수 초로 고정한다(실제 시간을 기다리지 않음).
실행(bangul-subtitle-windows 에서): .venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_stage_times.py"
  support 패키지를 찾으려면 tests 가 sys.path 에 있어야 하므로 'unittest tests.test_stage_times' 형식은 쓰지 않는다.
  전체 검사는 scripts/test.ps1.
"""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend.app import stage_times
from backend.app.config import Settings
from backend.app.store import Store
from backend.app.worker import Worker
from support.store_fixtures import register_videos


class StageTimesTests(unittest.TestCase):
    """stage_times 의 enter·close·reset·read 와 Store.recover, Worker.set_phase 연결을 실제 SQLite 로 검사한다."""

    def setUp(self):
        """임시 작업 폴더에 실제 Store 를 만들고 영상 하나(job id 'job', 60초)를 등록·시작한다."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.settings = Settings(root=root)
        self.store = Store(self.settings.data / 'workspace.sqlite3')
        register_videos(self.store, root / 'a.mp4', {'job': 'a.mp4'}, digest='d' * 64, duration=60)

    def at(self, moment, action, *args):
        """시각을 moment 로 고정하고 stage_times 함수를 부른다."""
        with patch('backend.app.stage_times.time.time', return_value=moment), self.store.connection() as db:
            action(db, 'job', *args)

    def times(self):
        """지금 DB 에 쌓인 'job' 의 단계별 {seconds, started} 사전(stage_times.read)을 돌려준다."""
        with self.store.connection() as db:
            return stage_times.read(db, 'job')

    def test_entering_a_stage_closes_the_previous_one_once(self):
        """새 단계에 들어가면 이전 단계가 그 시각에 닫히고(100→110 = 10초), 같은 단계 재진입은 시작 시각을 바꾸지 않는다."""
        self.at(100, stage_times.enter, 'audio')
        self.at(105, stage_times.enter, 'audio')   # 같은 단계: 구간을 새로 열지 않는다
        self.at(110, stage_times.enter, 'subtitle')
        self.assertEqual(self.times(), {'audio': {'seconds': 10, 'started': None},
                                        'subtitle': {'seconds': 0, 'started': 110}})

    def test_pause_time_is_not_counted_and_work_keeps_adding(self):
        """일시중지(130~1000) 동안은 세지 않고, 이어 한 구간(1000~1020)을 앞 구간(100~130)에 더해 50초가 된다."""
        self.at(100, stage_times.enter, 'subtitle')
        self.at(130, stage_times.close)
        self.at(1000, stage_times.enter, 'subtitle')
        self.at(1020, stage_times.close)
        self.assertEqual(self.times()['subtitle'], {'seconds': 50, 'started': None})

    def test_restart_drops_the_open_span(self):
        """서버 재시작 복구(recover)는 열린 구간을 시간에 더하지 않고 버린다(꺼져 있던 시간을 세지 않게)."""
        self.at(100, stage_times.enter, 'chapter')
        self.store.recover()
        self.assertEqual(self.times()['chapter'], {'seconds': 0, 'started': None})

    def test_reset_removes_only_named_stages(self):
        """reset 에 단계 이름을 주면 그 단계만, 이름 없이 부르면 모든 단계 기록을 지운다."""
        self.at(100, stage_times.enter, 'audio')
        self.at(110, stage_times.enter, 'summary')
        self.at(120, stage_times.close)
        self.at(130, stage_times.reset, 'summary')
        self.assertEqual(list(self.times()), ['audio'])
        self.at(140, stage_times.reset)
        self.assertEqual(self.times(), {})

    def test_worker_phase_maps_to_stage(self):
        """Worker.set_phase 는 model_loading·audio_analysis 를 audio 로, transcription 을 subtitle 로 옮겨 기록한다."""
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
