"""Isolated FFmpeg output guard tests; never launch a real renderer."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from backend.app.worker import Worker


class FakeProcess:
    def __init__(self, command, cwd, **_kwargs):
        self.returncode = None
        self.partial = Path(cwd) / Path(command[-1]).name
        self.partial.write_bytes(b'x' * 11)
        self.terminated = False

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        self.returncode = 0 if not self.terminated else -15
        return self.returncode

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.terminated = True


class WorkerRenderLimitTests(unittest.TestCase):
    def test_oversized_single_render_stops_and_removes_only_partial_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'source.mp4'
            source.write_bytes(b'synthetic source')
            settings = SimpleNamespace(outputs=root / 'outputs', ffmpeg=lambda: 'mock-ffmpeg')
            settings.outputs.mkdir()
            store = Mock()
            store.render.return_value = {'job_id': 'job'}
            store.job.return_value = {'path': source}
            worker = Worker(store, settings)
            created = []
            def spawn(*args, **kwargs):
                process = FakeProcess(*args, **kwargs)
                created.append(process)
                return process

            with patch('backend.app.worker.subprocess.Popen', side_effect=spawn):
                worker.render('render', b'synthetic srt', max_bytes=10, reserve_bytes=0)

            instance = created[0]
            self.assertTrue(instance.terminated)
            self.assertFalse(instance.partial.exists())
            self.assertFalse((settings.outputs / 'render' / 'subtitled.mp4').exists())
            store.update_render.assert_called_with('render', 'failed', error='MP4 파일 용량 제한을 초과했습니다. 영상을 나눠주세요.')

    def test_low_disk_space_stops_single_render_and_cleans_partial(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'source.mp4'
            source.write_bytes(b'synthetic source')
            settings = SimpleNamespace(outputs=root / 'outputs', ffmpeg=lambda: 'mock-ffmpeg')
            settings.outputs.mkdir()
            store = Mock()
            store.render.return_value = {'job_id': 'job'}
            store.job.return_value = {'path': source}
            worker = Worker(store, settings)
            created = []
            def spawn(*args, **kwargs):
                process = FakeProcess(*args, **kwargs)
                created.append(process)
                return process

            with patch('backend.app.worker.subprocess.Popen', side_effect=spawn), \
                    patch('backend.app.worker.shutil.disk_usage', return_value=SimpleNamespace(free=9)):
                worker.render('render', b'synthetic srt', max_bytes=100, reserve_bytes=10)

            self.assertTrue(created[0].terminated)
            self.assertFalse(created[0].partial.exists())
            store.update_render.assert_called_with('render', 'failed', error='MP4 생성 중 디스크 여유 공간이 부족합니다.')


if __name__ == '__main__':
    unittest.main()
