"""prepare_gpu.py(설치 단계의 GPU 가속 준비)를 검사한다.

진짜 pip·내려받기는 하지 않는다. nvidia-smi 는 compute_device.gpu_info 대역, pip 는 stream_command 대역이고,
CUDA 압축본은 고정 정보(CUDA_RUNTIME_FILES)를 가짜 zip 의 크기·SHA256 으로 바꿔 fetch 대신 로컬 파일을 복사한다.

왜: 시작 스크립트(start_windows.bat·start_linux.sh)가 prepare_gpu.py --check 로 GPU 가속 준비 여부를 정한다(R-01 GPU 자동 +
  CPU 폴백). GPU 없는 PC 에서 수 GB 를 받거나, 받다가 실패해 쓰던 torch 를 망가뜨리거나, 디스크를 잘못 재서
  설치를 거부하면 안 된다. 실패해도 앱은 CPU 로 뜬다.
가짜 객체·fixture: GPU(RTX 5070 정보 사전), PrepareGpuTests.setUp 의 stream 대역과 self.codes(명령별 종료 코드),
  gpu() 가 돌려주는 gpu_info·torch_cuda_build patch, shutil.disk_usage·sysconfig·tempfile·Path.stat patch(디스크 계산).
실행(bangul-subtitle-windows 에서): .venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_prepare_gpu.py"
  전체 검사는 scripts/test.ps1.
"""
import hashlib
import os
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import prepare_gpu
from backend.app import compute_device

ROOT = Path(__file__).resolve().parents[1]
GPU = {'name': 'NVIDIA GeForce RTX 5070', 'total_mib': 12227, 'free_mib': 11000, 'driver': '591.44'}


class PrepareGpuTests(unittest.TestCase):
    """GPU 준비 판정(needed·runtime_ready)·torch 교체·되돌리기·CUDA llama.cpp 실행기 설치를 대역으로 검사한다."""

    def setUp(self):
        """ROOT·VERIFIED_FILE 를 임시 폴더로, stream_command(pip·import 검사 실행)를 기록만 하는 대역으로 바꾼다.

        self.codes 에 '명령 일부 → 종료 코드'를 넣으면 그 명령만 실패시킬 수 있다. SUBTITLE_DEVICE 는 auto 로 고정한다.
        """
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
        """nvidia-smi 결과(gpu_info)와 지금 torch 가 CUDA 빌드인지(torch_cuda_build)를 바꾸는 patch 두 개를 돌려준다."""
        return (patch.object(compute_device, 'gpu_info', return_value=dict(GPU) if present else None),
                patch.object(compute_device, 'torch_cuda_build', return_value=cuda_torch))

    def test_nothing_is_needed_without_gpu_or_when_forced_to_cpu(self):
        """GPU 가 없거나 SUBTITLE_DEVICE=cpu 면 할 일이 없고(0), cpu 강제 때는 nvidia-smi 조회조차 하지 않는다."""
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
        """GPU PC 는 CUDA torch(와 Windows 의 CUDA llama.cpp 실행기)가 준비될 때까지 --check 가 1 을 돌려준다."""
        info, build = self.gpu()
        with info, build:
            expected = ['llama', 'torch'] if os.name == 'nt' else ['torch']
            self.assertEqual(prepare_gpu.needed(), expected)
            self.assertEqual(prepare_gpu.main(['--check']), 1)
        info, build = self.gpu(cuda_torch=True)
        with info, build, patch.object(prepare_gpu, 'runtime_ready', return_value=True),                 patch.object(prepare_gpu, 'torchaudio_cuda_build', return_value=True):
            self.assertEqual(prepare_gpu.main(['--check']), 0)
        # torch 만 CUDA 이고 torchaudio 가 CPU 빌드면(예전에 torch 만 바꾼 PC) torch 단계를 다시 한다.
        info, build = self.gpu(cuda_torch=True)
        with info, build, patch.object(prepare_gpu, 'runtime_ready', return_value=True),                 patch.object(prepare_gpu, 'torchaudio_cuda_build', return_value=False):
            self.assertEqual(prepare_gpu.needed(), ['torch'])

    def test_torch_is_replaced_with_the_pinned_cuda_build(self):
        """torch 교체는 고정 CUDA 빌드(cu128 색인, 캐시 없이)를 설치한 뒤 import 검사를 하고, 성공하면 환경 검사 표시를 둔다."""
        with patch.object(prepare_gpu.shutil, 'disk_usage', return_value=shutil._ntuple_diskusage(0, 0, 2 ** 40)):
            self.assertTrue(prepare_gpu.install_torch(self.tmp / 'log'))
        install, check = self.commands
        self.assertIn('torch==2.8.0+cu128', install)
        self.assertIn('torchaudio==2.8.0+cu128', install)   # torch 와 같은 빌드로 함께 바꾼다
        self.assertEqual(install[install.index('--extra-index-url') + 1], 'https://download.pytorch.org/whl/cu128')
        self.assertIn('--no-cache-dir', install)
        self.assertIn('import torch, torchaudio', check[-1])
        self.assertTrue(self.verified.is_file())

    def test_low_disk_space_downloads_nothing(self):
        """디스크 여유(1GB)가 모자라면 pip 를 아예 부르지 않는다(받다가 디스크를 채우지 않게)."""
        with patch.object(prepare_gpu.shutil, 'disk_usage', return_value=shutil._ntuple_diskusage(0, 0, 2 ** 30)):
            self.assertFalse(prepare_gpu.install_torch(self.tmp / 'log'))
        self.assertEqual(self.commands, [])

    def test_disk_need_is_summed_only_when_site_packages_and_temp_share_a_disk(self):
        """site-packages 와 pip 임시 폴더가 같은 디스크일 때만 필요량을 더한다(ENGINEERING 8.2 의 GPU 서버 설치 거부 사례)."""
        # 10.9GB: 같은 디스크면 휠 4GB + 풀린 torch 7GB 에 모자라고, 임시 폴더가 다른 디스크면 충분하다(GPU 서버 사례).
        free = shutil._ntuple_diskusage(0, 0, int(10.9 * 1024 ** 3))
        site, temp = self.tmp / 'site', self.tmp / 'temp'
        site.mkdir(), temp.mkdir()
        with patch.object(prepare_gpu.shutil, 'disk_usage', return_value=free), \
                patch.object(prepare_gpu.sysconfig, 'get_paths', return_value={'purelib': str(site)}), \
                patch.object(prepare_gpu.tempfile, 'gettempdir', return_value=str(temp)):
            self.assertEqual([need for _, _, need in prepare_gpu.disk_shortage()], [11 * 1024 ** 3])
            real_stat = Path.stat
            # stat 결과의 st_dev(세 번째 칸)만 바꿔 임시 폴더를 다른 디스크(장치 2)로 보이게 한다.
            with patch.object(Path, 'stat', lambda path, *a, **k: os.stat_result(
                    (0, 0, 2 if path == temp else 1, *real_stat(path)[3:]))):
                self.assertEqual(prepare_gpu.disk_shortage(), [])

    def test_failed_download_keeps_the_working_torch(self):
        """pip 받기가 실패해도 예전 torch 를 읽을 수 있으면 되돌리지 않고 환경 검사 표시도 지우지 않는다."""
        self.codes = {'+cu128': 1}   # pip 가 받다가 실패. 예전 torch 는 그대로라 import 검사는 통과한다
        with patch.object(prepare_gpu.shutil, 'disk_usage', return_value=shutil._ntuple_diskusage(0, 0, 2 ** 40)):
            self.assertFalse(prepare_gpu.install_torch(self.tmp / 'log'))
        self.assertEqual(len(self.commands), 2)
        self.assertTrue(self.verified.is_file())

    def test_broken_install_is_rolled_back_to_cpu_torch(self):
        """설치 뒤 torch 를 읽을 수 없으면 CPU 빌드로 강제 재설치하고 환경 검사 표시를 지운다."""
        self.codes = {'import torch': 1}   # 설치 뒤 torch 를 읽을 수 없다
        with patch.object(prepare_gpu.shutil, 'disk_usage', return_value=shutil._ntuple_diskusage(0, 0, 2 ** 40)):
            self.assertFalse(prepare_gpu.install_torch(self.tmp / 'log'))
        rollback = self.commands[-1]
        self.assertIn('--force-reinstall', rollback)
        self.assertTrue(any(item.startswith('torch==2.8.0') and '+cu' not in item for item in rollback))
        self.assertTrue(any(item.startswith('torchaudio==2.8.0') and '+cu' not in item for item in rollback))
        self.assertFalse(self.verified.exists())   # 다음 실행이 환경을 다시 검사한다

    def test_cpu_torch_pin_matches_requirements(self):
        """CUDA·CPU torch·torchaudio 고정 버전이 requirements-windows.txt 와 같다(버전을 올릴 때 한쪽만 바꾸지 않게)."""
        lines = (ROOT / 'requirements-windows.txt').read_text(encoding='utf-8').splitlines()
        pinned = [next(line.strip() for line in lines if line.startswith(name + '==')) for name in ('torch', 'torchaudio')]
        self.assertEqual(prepare_gpu.CUDA_TORCH, [pin + '+cu128' for pin in pinned])
        for pin, item in zip(pinned, prepare_gpu.CPU_TORCH[-2:]):
            self.assertTrue(item.startswith(pin))

    def test_runtime_archives_are_verified_extracted_and_removed(self):
        """CUDA 실행기 압축본은 크기·해시 확인 뒤 tools/llama-cuda 에 풀고 지우며, 고정 해시가 바뀌면 다시 받는다."""
        source = self.tmp / 'source'
        source.mkdir()
        files = []
        for name, member in (('llama-cuda.zip', 'llama-server.exe'), ('cudart.zip', 'cublas64_13.dll')):
            with zipfile.ZipFile(source / name, 'w') as bundle:
                bundle.writestr(member, member.encode() * 10)
            data = (source / name).read_bytes()
            files.append((name, len(data), hashlib.sha256(data).hexdigest()))

        def fetch(url, target, size, digest):
            """prepare_analysis.fetch 대역. 로컬 압축본을 복사하고 넘겨받은 크기·해시와 같은지 확인한다."""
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
        """실행기 받기가 실패해도 torch 단계는 계속하고, 하나라도 실패했으므로 종료 코드는 1 이다."""
        info, build = self.gpu()
        with info, build, patch.object(prepare_gpu, 'needed', return_value=['llama', 'torch']), \
                patch.object(prepare_gpu, 'install_runtime', side_effect=RuntimeError('network')), \
                patch.object(prepare_gpu, 'install_torch', return_value=True) as torch_step:
            self.assertEqual(prepare_gpu.main([]), 1)
        torch_step.assert_called_once()

    def test_launchers_run_the_optional_gpu_step(self):
        """두 시작 스크립트가 GPU 준비 검사를 부르고, 실행기는 서버 시작 때 compute_device.detect() 로 장치를 정한다."""
        for name in ('start_windows.bat', 'start_linux.sh'):
            self.assertIn('prepare_gpu.py --check', (ROOT / name).read_text(encoding='utf-8'))
        self.assertIn('compute_device.detect()', (ROOT / 'run_windows.py').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
