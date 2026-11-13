"""GPU 자동 선택(compute_device)과 세 엔진의 GPU 시도 → CPU 폴백을 검사한다(ENGINEERING 5.5).

실제 GPU·CUDA torch·llama-server 는 쓰지 않는다. 이 검사는 GPU 가 없는 PC 에서도, 있는 PC 에서도 같은 결과여야 한다.
- nvidia-smi·llama-server --list-devices 는 subprocess.run 대역으로 바꾼다.
- GPU 를 "쓸 수 있다"는 상태는 force() 로 직접 만든다(detect 를 부르지 않으면 전부 CPU 라는 것이 기본 계약이다).
- 음성 인식 모델은 FakeSpeech, 임베딩 모델은 함수, llama-server 는 MagicMock 프로세스다.
"""
from dataclasses import replace
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app import compute_device  # noqa: E402
from backend.app.analysis_embedding import HarrierEmbedding  # noqa: E402
from backend.app.analysis_model import LlamaTextModel  # noqa: E402
from backend.app.analysis_model_spec import DEFAULT_SPEC  # noqa: E402
from backend.app.config import Settings  # noqa: E402
from backend.app.errors import DomainError  # noqa: E402
from backend.app.store import Store  # noqa: E402
from backend.app.worker import Worker  # noqa: E402

GPU = {'name': 'NVIDIA GeForce RTX 5070', 'total_mib': 12227, 'free_mib': 11000, 'driver': '591.44'}


def force(*engines, runtime=None):
    """engines 를 GPU 로 쓸 수 있는 상태로 만든다(detect 가 GPU 를 찾은 뒤와 같은 모양)."""
    compute_device.reset()
    compute_device._state.update(gpu=dict(GPU), runtime=runtime)
    for engine in engines:
        compute_device._state['engines'][engine] = {'device': 'cuda', 'reason': None}


class DeviceCase(unittest.TestCase):
    def setUp(self):
        compute_device.reset()
        self.addCleanup(compute_device.reset)


class DetectTests(DeviceCase):
    def test_everything_is_cpu_until_detect_is_called(self):
        self.assertFalse(any(compute_device.use(engine) for engine in compute_device.ENGINES))
        self.assertIsNone(compute_device.runtime())
        self.assertIsNone(compute_device.state()['gpu'])

    def test_no_gpu_and_forced_cpu(self):
        with patch.object(compute_device, 'gpu_info', return_value=None):
            state = compute_device.detect()
        self.assertEqual({item['reason'] for item in state['engines'].values()}, {compute_device.NO_GPU})
        # SUBTITLE_DEVICE=cpu 면 GPU 를 찾아보지도 않는다.
        with patch.dict(os.environ, {compute_device.DEVICE_ENV: ' CPU '}), \
                patch.object(compute_device, 'gpu_info', side_effect=AssertionError('must not query')):
            state = compute_device.detect()
        self.assertEqual({item['reason'] for item in state['engines'].values()}, {compute_device.FORCED_CPU})

    def test_engines_are_decided_separately(self):
        binary = Path('llama-server.exe')
        with patch.dict(os.environ, {compute_device.DEVICE_ENV: 'auto'}), \
                patch.object(compute_device, 'gpu_info', return_value=dict(GPU)), \
                patch.object(compute_device, 'torch_cuda_build', return_value=True), \
                patch.object(compute_device, 'preload_cublas', return_value=True), \
                patch.object(compute_device, 'llama_gpu_runtime', return_value=(binary, None)):
            state = compute_device.detect()
            self.assertEqual({item['device'] for item in state['engines'].values()}, {'cuda'})
            self.assertEqual(compute_device.runtime(), binary)
            self.assertEqual(state['gpu'], GPU)
            # CUDA torch 가 없으면 음성 인식·임베딩만 CPU 이고, llama 는 실행기가 있으니 GPU 다.
            with patch.object(compute_device, 'torch_cuda_build', return_value=False):
                state = compute_device.detect()
            self.assertEqual([state['engines'][engine]['device'] for engine in compute_device.ENGINES],
                             ['cpu', 'cpu', 'cuda'])
            self.assertEqual(state['engines']['whisper']['reason'], compute_device.NO_CUDA_TORCH)
            # cuBLAS 를 못 열면 음성 인식만 CPU 다. 실행기가 없으면 llama 도 CPU 다.
            with patch.object(compute_device, 'preload_cublas', return_value=False), \
                    patch.object(compute_device, 'llama_gpu_runtime', return_value=(None, '없음')):
                state = compute_device.detect()
            self.assertEqual([state['engines'][engine]['device'] for engine in compute_device.ENGINES],
                             ['cpu', 'cuda', 'cpu'])
            self.assertIsNone(compute_device.runtime())

    def test_disable_is_sticky_and_keeps_other_engines(self):
        force('whisper', 'embedding', 'llama', runtime=Path('server'))
        compute_device.disable('llama', 'exit 1')
        self.assertIsNone(compute_device.runtime())
        self.assertFalse(compute_device.use('llama'))
        self.assertTrue(compute_device.use('whisper'))
        self.assertIn('exit 1', compute_device.state()['engines']['llama']['reason'])

    def test_gpu_info_reads_nvidia_smi_and_never_raises(self):
        done = subprocess.CompletedProcess([], 0, 'NVIDIA GeForce RTX 5070, 12227, 11000, 591.44\n', '')
        with patch.object(compute_device.subprocess, 'run', return_value=done) as run:
            self.assertEqual(compute_device.gpu_info(), GPU)
            self.assertEqual(run.call_args.args[0][0], 'nvidia-smi')
        for result in (FileNotFoundError(), subprocess.TimeoutExpired('nvidia-smi', 1),
                       subprocess.CompletedProcess([], 9, '', 'driver error'),
                       subprocess.CompletedProcess([], 0, 'unexpected', '')):
            with self.subTest(result=result), patch.object(compute_device.subprocess, 'run', side_effect=[result]):
                self.assertIsNone(compute_device.gpu_info())

    def test_llama_runtime_needs_a_listed_device(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.assertIsNone(compute_device.llama_gpu_runtime(root)[0])   # 실행기 없음
            binary = root / 'tools/llama-cuda' / ('llama-server.exe' if os.name == 'nt' else 'llama-server')
            binary.parent.mkdir(parents=True)
            binary.write_bytes(b'fixture')
            listed = subprocess.CompletedProcess([], 0, '', 'Available devices:\n  CUDA0: RTX 5070 (12227 MiB)\n')
            empty = subprocess.CompletedProcess([], 0, 'Available devices:\n  (none)\n', '')
            with patch.dict(os.environ), patch.object(compute_device.subprocess, 'run', return_value=listed):
                os.environ.pop(compute_device.GPU_RUNTIME_ENV, None)
                self.assertEqual(compute_device.llama_gpu_runtime(root), (binary, None))
            for result in (empty, OSError('cannot run')):
                with self.subTest(result=result), patch.dict(os.environ), \
                        patch.object(compute_device.subprocess, 'run', side_effect=[result]):
                    os.environ.pop(compute_device.GPU_RUNTIME_ENV, None)
                    self.assertIsNone(compute_device.llama_gpu_runtime(root)[0])

    def test_cublas_is_found_next_to_torch_without_importing_it(self):
        with tempfile.TemporaryDirectory() as folder:
            package = Path(folder) / 'torch'
            library = package / 'lib' if os.name == 'nt' else Path(folder) / 'nvidia/cublas/lib'
            library.mkdir(parents=True)
            names = ('cublas64_12.dll', 'cublasLt64_12.dll') if os.name == 'nt' else ('libcublas.so.12', 'libcublasLt.so.12')
            for name in names:
                (library / name).write_bytes(b'')
            spec = SimpleNamespace(submodule_search_locations=[str(package)])
            with patch.object(compute_device.importlib.util, 'find_spec', return_value=spec):
                self.assertEqual([path.name for path in compute_device.cublas_libraries()], [names[1], names[0]])
                # 빈 파일은 라이브러리가 아니라서 열 수 없다 → 음성 인식만 CPU 로 남는다.
                self.assertFalse(compute_device.preload_cublas())
            with patch.object(compute_device.importlib.util, 'find_spec', return_value=None):
                self.assertEqual(compute_device.cublas_libraries(), [])


# ---------------------------------------------------------------------------
# 음성 인식
# ---------------------------------------------------------------------------

class FakeSpeech:
    """faster-whisper 모델 대역. broken 이면 transcribe 결과를 읽을 때 GPU 오류처럼 RuntimeError 를 낸다."""
    feature_extractor = object()

    def __init__(self, device, broken=False):
        self.device, self.broken = device, broken
        self.model = MagicMock()   # ctranslate2 모델 자리(unload_model 호출 확인용)

    def transcribe(self, audio, **options):
        def segments():
            if self.broken:
                raise RuntimeError('CUDA failed with error out of memory')
            yield from ()
        return segments(), None


class SpeechCase(DeviceCase):
    def setUp(self):
        super().setUp()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / 'model'
        self.folder.mkdir()
        (self.folder / 'model.bin').write_bytes(b'w')
        self.store = Store(self.root / 'data/workspace.sqlite3')
        self.settings = Settings(root=self.root)
        self.worker = Worker(self.store, self.settings)
        self.created = []
        self.broken = set()   # 이 장치로 만든 모델은 연산에서 실패한다

        def create(path, *, device, compute_type, **options):
            if device in self.fail_load:
                raise RuntimeError('Library cublas64_12.dll is not found or cannot be loaded')
            self.created.append((device, compute_type))
            return FakeSpeech(device, broken=device in self.broken)

        self.fail_load = set()
        for item in (patch.object(self.settings, 'model_path', return_value=self.folder),
                     patch('backend.app.recognition_model.create_whisper_model', side_effect=create)):
            item.start()
            self.addCleanup(item.stop)


class SpeechModelTests(SpeechCase):
    def test_cpu_path_is_unchanged_without_gpu(self):
        model = self.worker.load_model('small')
        self.assertEqual(self.created, [('cpu', 'int8')])
        self.assertEqual(self.worker.model_device, 'cpu')
        self.assertIs(self.worker.load_model('small'), model)
        self.assertEqual(self.settings.model_identity('small')['compute_type'], 'int8')

    def test_gpu_model_is_loaded_warmed_up_and_cached(self):
        force('whisper')
        model = self.worker.load_model('small')
        self.assertEqual(self.created, [('cuda', 'float16')])
        self.assertEqual(self.worker.model_device, 'cuda')
        self.assertIs(self.worker.load_model('small'), model)
        self.assertEqual(self.worker.health()['device']['engines']['whisper']['device'], 'cuda')
        identity = self.settings.model_identity('small')
        self.assertEqual((identity['device'], identity['compute_type']), ('cuda', 'float16'))
        # GPU 모델을 버릴 때는 VRAM 을 바로 돌려준다.
        self.worker._drop_speech_model()
        model.model.unload_model.assert_called_once()
        self.assertIsNone(self.worker.model_device)

    def test_gpu_load_or_warmup_failure_falls_back_to_cpu_once(self):
        for name, setup in (('load', lambda: self.fail_load.add('cuda')), ('warmup', lambda: self.broken.add('cuda'))):
            with self.subTest(failure=name):
                force('whisper')
                self.created.clear()
                self.fail_load.clear()
                self.broken.clear()
                self.worker._drop_speech_model()
                setup()
                model = self.worker.load_model('small')
                self.assertEqual(self.created[-1], ('cpu', 'int8'))
                self.assertEqual(self.worker.model_device, 'cpu')
                self.assertFalse(compute_device.use('whisper'))
                count = len(self.created)
                self.assertIs(self.worker.load_model('small'), model)   # 꺼진 뒤에는 다시 올리지 않는다
                self.assertEqual(len(self.created), count)

    def test_speech_gpu_failed_only_for_gpu_models(self):
        self.worker.load_model('small')
        self.assertFalse(self.worker.speech_gpu_failed(RuntimeError('cpu error')))
        self.assertIsNotNone(self.worker.model)
        force('whisper')
        self.worker.load_model('small')
        self.assertTrue(self.worker.speech_gpu_failed(RuntimeError('cuda error')))
        self.assertIsNone(self.worker.model)
        self.assertFalse(compute_device.use('whisper'))

    def test_job_resumes_on_cpu_from_saved_checkpoint_after_gpu_error(self):
        """인식 중 GPU 오류 → GPU 끔 → CPU 모델로 다시 올림 → 저장된 체크포인트(read)부터 이어서 완료한다."""
        force('whisper')
        source = self.root / 'synthetic.mp4'
        source.write_bytes(b'never decoded')
        batch_id = self.store.register([dict(id='job', name='영상.mp4', relative_path='영상.mp4', path=source,
                                             digest='a' * 64, duration=1)])
        self.store.start(batch_id, 'small')
        calls = []

        class Checkpoint:
            def open(self, job, options, create=False):
                return {'from': 'open'}

            def read(self, job_id):
                return {'from': 'read'}

            def transcribe(self, model, job, options, check, phase, payload=None):
                calls.append((model.device, payload['from']))
                if model.device == 'cuda':
                    raise RuntimeError('CUDA failed with error out of memory')
                return [dict(start=.1, end=.8, text='합성 자막')]

            def cleanup_completed(self, job_id):
                pass

        with patch('backend.app.checkpoints.checkpoint_manager', return_value=Checkpoint()), \
                patch('backend.app.worker.require_audio_track'):
            self.store.claim_job('job')
            self.worker._process_job(self.store.job('job'))
        self.assertEqual(calls, [('cuda', 'open'), ('cpu', 'read')])
        self.assertEqual(self.store.job('job')['state'], 'completed')
        self.assertEqual(self.worker.model_device, 'cpu')
        self.assertFalse(compute_device.use('whisper'))

    def test_cpu_error_is_not_retried(self):
        source = self.root / 'synthetic.mp4'
        source.write_bytes(b'never decoded')
        batch_id = self.store.register([dict(id='job', name='영상.mp4', relative_path='영상.mp4', path=source,
                                             digest='a' * 64, duration=1)])
        self.store.start(batch_id, 'small')
        checkpoint = MagicMock()
        checkpoint.transcribe.side_effect = RuntimeError('decode error')
        with patch('backend.app.checkpoints.checkpoint_manager', return_value=checkpoint), \
                patch('backend.app.worker.require_audio_track'):
            self.store.claim_job('job')
            self.worker._process_job(self.store.job('job'))
        self.assertEqual(checkpoint.transcribe.call_count, 1)
        self.assertEqual(self.store.job('job')['state'], 'failed')


# ---------------------------------------------------------------------------
# 임베딩
# ---------------------------------------------------------------------------

class Tokenizer:
    def __call__(self, texts, **options):
        import torch
        if isinstance(texts, str):
            return dict(input_ids=[1] * (len(texts) + 1))
        return dict(input_ids=torch.ones((len(texts), 2), dtype=torch.long),
                    attention_mask=torch.ones((len(texts), 2), dtype=torch.long))


class EmbeddingTests(DeviceCase):
    def setUp(self):
        super().setUp()
        self.embedding = HarrierEmbedding(SimpleNamespace(cpu_threads=1))
        self.embedding.tokenizer = Tokenizer()

    @staticmethod
    def working(**batch):
        import torch
        return SimpleNamespace(last_hidden_state=torch.ones((*batch['input_ids'].shape, 2)))

    def test_move_to_gpu_without_cuda_disables_and_stays_on_cpu(self):
        force('embedding')
        loaded = self.embedding.model = MagicMock()
        self.embedding._move_to_gpu(SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: False)))
        self.assertEqual(self.embedding.device, 'cpu')
        loaded.to.assert_called_once_with('cpu')   # 일부만 GPU 로 간 가중치를 CPU 로 되돌린다
        self.assertFalse(compute_device.use('embedding'))
        # CUDA 가 되면 옮기고 장치를 기록한다.
        force('embedding')
        moved = MagicMock()
        self.embedding.model = MagicMock(**{'to.return_value': moved})
        self.embedding._move_to_gpu(SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: True)))
        self.assertEqual((self.embedding.device, self.embedding.model), ('cuda', moved))

    def test_gpu_encode_failure_is_recomputed_on_cpu(self):
        force('embedding')
        self.embedding.device = 'cuda'

        def broken(**batch):
            raise RuntimeError('CUDA error: out of memory')

        def restart(check):
            # 실제 start 는 가중치를 읽으므로, GPU 가 꺼진 뒤 CPU 로 다시 올린 결과만 흉내 낸다.
            self.assertFalse(compute_device.use('embedding'))
            self.embedding.tokenizer, self.embedding.model = Tokenizer(), self.working

        self.embedding.model = broken
        # start 는 encode 첫머리(이미 열려 있어 아무것도 안 함)와 폴백 때 한 번씩 불린다.
        calls = []

        def started(check):
            calls.append(1)
            if len(calls) == 2:
                restart(check)

        with patch.object(self.embedding, 'start', side_effect=started) as start:
            vectors = self.embedding.encode(['가', '나'], lambda: None)
        self.assertEqual((len(vectors), len(vectors[0])), (2, 2))
        self.assertEqual(start.call_count, 2)   # encode 첫머리 + 폴백
        self.assertEqual(self.embedding.device, 'cpu')

    def test_cancel_wins_over_gpu_fallback_and_cpu_failure_is_final(self):
        force('embedding')
        self.embedding.device = 'cuda'
        checks = []

        def cancel_after_failure():
            checks.append(1)
            if len(checks) > 3:   # 조각 2개 + batch 1번 뒤, 폴백 직전의 check 에서 취소된다
                raise InterruptedError()

        def broken(**batch):
            raise RuntimeError('CUDA error')

        self.embedding.model = broken
        with patch.object(self.embedding, 'start'), self.assertRaises(InterruptedError):
            self.embedding.encode(['가', '나'], cancel_after_failure)
        self.assertTrue(compute_device.use('embedding'))   # 취소는 GPU 실패가 아니다
        # CPU 에서 난 오류는 다시 하지 않고 기존 문구로 실패한다.
        self.embedding.device = 'cpu'
        with patch.object(self.embedding, 'start') as start, self.assertRaises(DomainError) as caught:
            self.embedding.encode(['가'], lambda: None)
        self.assertEqual((caught.exception.status, start.call_count), (503, 1))


# ---------------------------------------------------------------------------
# Qwen (llama-server)
# ---------------------------------------------------------------------------

class LlamaTests(DeviceCase):
    def setUp(self):
        super().setUp()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        weights = folder / 'model.gguf'
        weights.write_bytes(b'valid')
        self.cpu_binary = folder / 'cpu/llama-server.exe'
        self.gpu_binary = folder / 'cuda/llama-server.exe'
        for binary in (self.cpu_binary, self.gpu_binary):
            binary.parent.mkdir()
            binary.write_bytes(b'fixture')
        spec = replace(DEFAULT_SPEC, expected_bytes=5, sha256=hashlib.sha256(b'valid').hexdigest())
        self.model = LlamaTextModel(SimpleNamespace(cpu_threads=2), spec=spec)
        self.model.model, self.model.binary = weights, self.cpu_binary

    def start(self, processes, check=lambda: None):
        """processes 를 차례로 띄우는 Popen 대역으로 start 하고, 띄운 명령 목록을 돌려준다."""
        with patch('backend.app.analysis_model.subprocess.Popen', side_effect=processes) as spawn, \
                patch('backend.app.analysis_model.socket.socket'), \
                patch.object(self.model, 'request'), patch.object(self.model, '_record_memory'):
            try:
                self.model.start(check)
            finally:
                self.commands = [call.args[0] for call in spawn.call_args_list]

    @staticmethod
    def process(code=None):
        return MagicMock(**{'poll.return_value': code, 'returncode': code})

    def layers(self, command):
        return command[command.index('-ngl') + 1]

    def test_cpu_command_is_unchanged_without_gpu(self):
        self.start([self.process()])
        self.assertEqual((self.commands[0][0], self.layers(self.commands[0])), (str(self.cpu_binary), '0'))
        self.assertEqual((self.model.device, self.model.metrics['device']), ('cpu', 'cpu'))

    def test_gpu_runtime_is_used_with_automatic_offload(self):
        force('llama', runtime=self.gpu_binary)
        self.start([self.process()])
        command = self.commands[0]
        self.assertEqual((command[0], self.layers(command)), (str(self.gpu_binary), 'auto'))
        self.assertEqual(command[command.index('-c') + 1], str(DEFAULT_SPEC.context_tokens))   # 문맥은 항상 명시
        self.assertEqual((self.model.device, self.model.metrics['device']), ('cuda', 'cuda'))

    def test_gpu_start_failure_restarts_on_cpu(self):
        force('llama', runtime=self.gpu_binary)
        self.start([self.process(code=1), self.process()])   # GPU 서버는 바로 죽고 CPU 서버는 뜬다
        self.assertEqual([(command[0], self.layers(command)) for command in self.commands],
                         [(str(self.gpu_binary), 'auto'), (str(self.cpu_binary), '0')])
        self.assertEqual(self.model.device, 'cpu')
        self.assertFalse(compute_device.use('llama'))

    def test_cancel_during_gpu_start_does_not_disable_gpu(self):
        force('llama', runtime=self.gpu_binary)
        halted = []

        def check():
            if halted:
                raise InterruptedError()

        def dead_after_cancel():
            halted.append(1)   # 취소가 이벤트를 세우고 서버를 닫은 직후처럼: 프로세스는 죽었고 check 는 멈춤을 알린다
            return 1

        process = MagicMock(**{'poll.side_effect': dead_after_cancel})
        with self.assertRaises(InterruptedError):
            self.start([process], check)
        self.assertEqual(len(self.commands), 1)
        self.assertTrue(compute_device.use('llama'))

    def test_generation_retries_on_cpu_only_when_gpu_server_died_by_itself(self):
        force('llama', runtime=self.gpu_binary)
        failure = DomainError('CPU 텍스트 분석 생성에 실패했습니다.', 503)
        self.model.device = 'cuda'
        self.model.process = self.process(code=-9)
        with patch.object(self.model, '_generate_once', side_effect=[failure, {'ok': True}]) as once, \
                patch.object(self.model, 'close') as close:
            self.assertEqual(self.model.generate('자료', {}, lambda: None), {'ok': True})
        self.assertEqual((once.call_count, close.call_count), (2, 1))
        self.assertFalse(compute_device.use('llama'))
        # 서버가 살아 있거나(문맥 초과 같은 일반 오류), 취소로 닫혀 process 가 None 이면 다시 하지 않는다.
        for process in (self.process(), None):
            force('llama', runtime=self.gpu_binary)
            self.model.process = process
            with self.subTest(process=process), patch.object(self.model, '_generate_once', side_effect=[failure]), \
                    self.assertRaises(DomainError):
                self.model.generate('자료', {}, lambda: None)
            self.assertTrue(compute_device.use('llama'))


if __name__ == '__main__':
    unittest.main()
