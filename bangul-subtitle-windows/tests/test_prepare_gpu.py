"""prepare_gpu.py(설치 단계의 GPU 가속 준비)를 검사한다.

진짜 pip·내려받기는 하지 않는다. nvidia-smi 는 compute_device.gpu_info 대역, pip 는 stream_command 대역이고,
CUDA 압축본은 고정 정보(CUDA_RUNTIME_FILES)를 가짜 zip 의 크기·SHA256 으로 바꿔 fetch 대신 로컬 파일을 복사한다.
"""
import hashlib
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import prepare_gpu  # noqa: E402
from backend.app import compute_device  # noqa: E402

GPU = {'name': 'NVIDIA GeForce RTX 5070', 'total_mib': 12227, 'free_mib': 11000, 'driver': '591.44'}


class PrepareGpuTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.commands = []
        self.codes = {}   # 명령에 이 문자열이 있으면 그 종료 코드를 돌려준다

        def stream(command, log, label):
            self.commands.append(command)
            return next((code for text, code in self.codes.items() if text in ' '.join(command)), 0)

        self.verified = self.tmp / '.state/environment-verified'
        self.verified.parent.mkdir()
        self.verified.write_text('fingerprint', encoding='utf-8')
        for item in (patch.object(prepare_gpu, 'ROOT', self.tmp), patch.object(prepare_gpu, 'stream_command', stream),
                     patch.object(prepare_gpu, 'VERIFIED_FILE', self.verified),
                     patch.dict(os.environ, {compute_device.DEVICE_ENV: 'auto'})):
            item.start()
            self.addCleanup(item.stop)

    def gpu(self, present=True, cuda_torch=False):
        return (patch.object(compute_device, 'gpu_info', return_value=dict(GPU) if present else None),
                patch.object(compute_device, 'torch_cuda_build', return_value=cuda_torch))

    def test_nothing_is_needed_without_gpu_or_when_forced_to_cpu(self):
        info, build = self.gpu(present=False)
        with info, build:
            self.assertEqual(prepare_gpu.needed(), [])
            self.assertEqual(prepare_gpu.main(['--check']), 0)
            self.assertEqual(prepare_gpu.main([]), 0)
        self.assertEqual(self.commands, [])
        with patch.dict(os.environ, {compute_device.DEVICE_ENV: 'cpu'}), \
                patch.object(compute_device, 'gpu_info', side_effect=AssertionError('must not query')):
            self.assertEqual(prepare_gpu.main(['--check']), 0)

    def test_gpu_pc_needs_torch_and_windows_runtime_until_ready(self):
        info, build = self.gpu()
        with info, build:
            expected = ['llama', 'torch'] if os.name == 'nt' else ['torch']
            self.assertEqual(prepare_gpu.needed(), expected)
            self.assertEqual(prepare_gpu.main(['--check']), 1)
        info, build = self.gpu(cuda_torch=True)
        with info, build, patch.object(prepare_gpu, 'runtime_ready', return_value=True):
            self.assertEqual(prepare_gpu.main(['--check']), 0)

    def test_torch_is_replaced_with_the_pinned_cuda_build(self):
        with patch.object(prepare_gpu.shutil, 'disk_usage', return_value=shutil._ntuple_diskusage(0, 0, 2 ** 40)):
            self.assertTrue(prepare_gpu.install_torch(self.tmp / 'log'))
        install, check = self.commands
        self.assertIn('torch==2.8.0+cu128', install)
        self.assertEqual(install[install.index('--extra-index-url') + 1], 'https://download.pytorch.org/whl/cu128')
        self.assertIn('--no-cache-dir', install)
        self.assertIn('import torch', check[-1])
        self.assertTrue(self.verified.is_file())

    def test_low_disk_space_downloads_nothing(self):
        with patch.object(prepare_gpu.shutil, 'disk_usage', return_value=shutil._ntuple_diskusage(0, 0, 2 ** 30)):
            self.assertFalse(prepare_gpu.install_torch(self.tmp / 'log'))
        self.assertEqual(self.commands, [])

    def test_disk_need_is_summed_only_when_site_packages_and_temp_share_a_disk(self):
        # 10.9GB: 같은 디스크면 휠 4GB + 풀린 torch 7GB 에 모자라고, 임시 폴더가 다른 디스크면 충분하다(GPU 서버 사례).
        free = shutil._ntuple_diskusage(0, 0, int(10.9 * 1024 ** 3))
        site, temp = self.tmp / 'site', self.tmp / 'temp'
        site.mkdir(), temp.mkdir()
        with patch.object(prepare_gpu.shutil, 'disk_usage', return_value=free), \
                patch.object(prepare_gpu.sysconfig, 'get_paths', return_value={'purelib': str(site)}), \
                patch.object(prepare_gpu.tempfile, 'gettempdir', return_value=str(temp)):
            self.assertEqual([need for _, _, need in prepare_gpu.disk_shortage()], [11 * 1024 ** 3])
            real_stat = Path.stat
            with patch.object(Path, 'stat', lambda path, *a, **k: os.stat_result(
                    (0, 0, 2 if path == temp else 1, *real_stat(path)[3:]))):
                self.assertEqual(prepare_gpu.disk_shortage(), [])

    def test_failed_download_keeps_the_working_torch(self):
        self.codes = {'+cu128': 1}   # pip 가 받다가 실패. 예전 torch 는 그대로라 import 검사는 통과한다
        with patch.object(prepare_gpu.shutil, 'disk_usage', return_value=shutil._ntuple_diskusage(0, 0, 2 ** 40)):
            self.assertFalse(prepare_gpu.install_torch(self.tmp / 'log'))
        self.assertEqual(len(self.commands), 2)
        self.assertTrue(self.verified.is_file())

    def test_broken_install_is_rolled_back_to_cpu_torch(self):
        self.codes = {'import torch': 1}   # 설치 뒤 torch 를 읽을 수 없다
        with patch.object(prepare_gpu.shutil, 'disk_usage', return_value=shutil._ntuple_diskusage(0, 0, 2 ** 40)):
            self.assertFalse(prepare_gpu.install_torch(self.tmp / 'log'))
        rollback = self.commands[-1]
        self.assertIn('--force-reinstall', rollback)
        self.assertTrue(any(item.startswith('torch==2.8.0') and '+cu' not in item for item in rollback))
        self.assertFalse(self.verified.exists())   # 다음 실행이 환경을 다시 검사한다

    def test_cpu_torch_pin_matches_requirements(self):
        pinned = next(line.strip() for line in (ROOT / 'requirements-windows.txt').read_text(encoding='utf-8').splitlines()
                      if line.startswith('torch=='))
        self.assertEqual(prepare_gpu.CUDA_TORCH, pinned + '+cu128')
        self.assertTrue(prepare_gpu.CPU_TORCH[-1].startswith(pinned))

    def test_runtime_archives_are_verified_extracted_and_removed(self):
        source = self.tmp / 'source'
        source.mkdir()
        files = []
        for name, member in (('llama-cuda.zip', 'llama-server.exe'), ('cudart.zip', 'cublas64_13.dll')):
            with zipfile.ZipFile(source / name, 'w') as bundle:
                bundle.writestr(member, member.encode() * 10)
            data = (source / name).read_bytes()
            files.append((name, len(data), hashlib.sha256(data).hexdigest()))

        def fetch(url, target, size, digest):
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / target.name, target)
            self.assertEqual((target.stat().st_size, hashlib.sha256(target.read_bytes()).hexdigest()), (size, digest))

        with patch.object(prepare_gpu, 'CUDA_RUNTIME_FILES', tuple(files)), patch.object(prepare_gpu, 'fetch', fetch):
            self.assertFalse(prepare_gpu.runtime_ready())
            prepare_gpu.install_runtime()
            self.assertTrue(prepare_gpu.runtime_ready())
            folder = prepare_gpu.runtime_folder()
            self.assertEqual({path.name for path in folder.iterdir()},
                             {'llama-server.exe', 'cublas64_13.dll', 'resource.json'})
            self.assertEqual(list((self.tmp / 'tools').glob('*.zip')), [])   # 다 풀면 압축본을 지운다
        self.assertFalse(prepare_gpu.runtime_ready())   # 고정 해시가 바뀌면(릴리스 교체) 다시 받는다

    def test_one_failure_does_not_stop_the_other_step(self):
        info, build = self.gpu()
        with info, build, patch.object(prepare_gpu, 'needed', return_value=['llama', 'torch']), \
                patch.object(prepare_gpu, 'install_runtime', side_effect=RuntimeError('network')), \
                patch.object(prepare_gpu, 'install_torch', return_value=True) as torch_step:
            self.assertEqual(prepare_gpu.main([]), 1)
        torch_step.assert_called_once()

    def test_launchers_run_the_optional_gpu_step(self):
        for name in ('start_windows.bat', 'start_linux.sh'):
            self.assertIn('prepare_gpu.py --check', (ROOT / name).read_text(encoding='utf-8'))
        self.assertIn('compute_device.detect()', (ROOT / 'run_windows.py').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
