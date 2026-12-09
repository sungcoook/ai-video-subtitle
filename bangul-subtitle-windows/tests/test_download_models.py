"""모델 다운로드(download_models)가 매니페스트 해시로 모든 파일을 확인하고, 끊긴 큰 파일을 이어 받는지 고정한다.

- 큰 파일은 받은 구간을 *.part.ranges 에 적고, 다음 시도는 남은 구간만 받는다(예전: 몇 초 끊기면 처음부터).
- 모든 파일(작은 설정 파일·이미 있는 파일 포함)을 MODEL_MANIFEST.json 의 크기·SHA256 과 맞춘다
  (예전: 작은 파일은 크기만, 큰 파일은 서버가 알려 준 해시로만 확인).
가짜 객체: Hugging Face 대신 Range 요청을 받는 로컬 HTTP 서버. 구간·크기 상수를 줄여 몇 KB 파일로 확인한다.
  네트워크는 127.0.0.1 로컬 서버만 쓰고, 실제 모델 파일은 받지 않는다.
대상: download_models.py(앱 폴더 최상위, start_windows.bat 가 STT 모델 확인·내려받기에 부른다)의 fetch_verified·download.
실행(bangul-subtitle-windows 에서 .venv 의 Python 으로):
  python -B -m unittest discover -s tests -p "test_download_models.py"   또는 전체 검사 scripts/test.ps1
"""
# 표준 라이브러리: http.server - Range 를 지원하는 가짜 허브, threading - 서버 스레드, urllib.request - 프록시 끄기,
# hashlib·json·os - 매니페스트 해시·내용과 임의 바이트
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.request
from unittest.mock import patch

import download_models   # 검사 대상: 매니페스트 기반 STT 모델 내려받기 스크립트


class Hub(BaseHTTPRequestHandler):
    """경로별 내용을 돌려주는 작은 서버. failing 에 든 구간 시작 위치는 500 으로 실패한다."""

    def log_message(self, *args):
        pass

    def body(self):
        """요청 경로(쿼리 제외)에 해당하는 내용. 없으면 None(404)."""
        return self.server.files.get(self.path.split('?')[0])

    def do_HEAD(self):
        body = self.body()
        self.send_response(200 if body is not None else 404)
        self.send_header('Content-Length', str(len(body or b'')))
        self.end_headers()

    def do_GET(self):
        body = self.body()
        if body is None:
            self.send_response(404)
            self.end_headers()
            return
        header = self.headers.get('Range')
        if not header:
            self.send_response(200)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        # 'bytes=시작-끝'(끝 포함) 형식만 받는다. 요청한 시작 위치를 기록해 이어 받기 범위를 검사한다.
        start, end = map(int, header.split('=')[1].split('-'))
        self.server.requested.append(start)
        if start in self.server.failing:
            self.send_response(500)
            self.end_headers()
            return
        chunk = body[start:end + 1]
        self.send_response(206)
        self.send_header('Content-Range', f'bytes {start}-{end}/{len(body)}')
        self.send_header('Content-Length', str(len(chunk)))
        self.end_headers()
        self.wfile.write(chunk)


class DownloadModelsTests(unittest.TestCase):
    """구간 이어 받기·깨진 구간 기록 복구·매니페스트 해시 검사를 로컬 허브로 본다."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.hub = ThreadingHTTPServer(('127.0.0.1', 0), Hub)
        self.hub.files, self.hub.failing, self.hub.requested = {}, set(), []
        threading.Thread(target=self.hub.serve_forever, daemon=True).start()
        self.addCleanup(self.hub.server_close)
        self.addCleanup(self.hub.shutdown)
        # 이 PC 의 프록시 설정을 거치지 않고 로컬 서버로 바로 간다.
        urllib.request.install_opener(urllib.request.build_opener(urllib.request.ProxyHandler({})))
        self.addCleanup(urllib.request.install_opener, None)
        # 1KB 이상이면 구간 내려받기, 구간 256바이트, 재시도 대기 0초·시도 2번으로 줄여 빠르게 끝낸다.
        for name, value in (('HUB', f'http://127.0.0.1:{self.hub.server_port}'), ('ROOT', self.root),
                            ('MANIFEST', self.root / 'manifest.json'), ('RANGE_DOWNLOAD_MIN_BYTES', 1024),
                            ('RANGE_BLOCK_BYTES', 256), ('RETRY_SECONDS', 0), ('ATTEMPTS', 2)):
            patcher = patch.object(download_models, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    @contextmanager
    def quiet(self):
        """내려받기 진행 출력(print)을 숨긴다."""
        with patch('builtins.print'):
            yield

    def test_interrupted_large_download_resumes_from_received_ranges(self):
        """끝 4구간이 실패해 멈춘 뒤 다시 받으면 그 4구간만 요청하고, 완성 뒤 .part·.part.ranges 를 지운다."""
        content = os.urandom(4096)   # 256바이트 구간 16개
        self.hub.files['/big.bin'] = content
        self.hub.failing = {3072, 3328, 3584, 3840}   # 끝의 4구간이 계속 끊긴다
        target = self.root / 'big.bin'
        url = download_models.HUB + '/big.bin'
        expected = hashlib.sha256(content).hexdigest()
        with self.quiet(), self.assertRaises(Exception):
            download_models.fetch_verified(url, target, len(content), expected)
        self.assertFalse(target.exists())
        self.assertTrue((self.root / 'big.bin.part.ranges').is_file())
        self.hub.failing, self.hub.requested = set(), []
        with self.quiet():
            download_models.fetch_verified(url, target, len(content), expected)
        self.assertEqual(sorted(self.hub.requested), [3072, 3328, 3584, 3840])   # 받은 12구간은 다시 받지 않는다
        self.assertEqual(target.read_bytes(), content)
        self.assertFalse((self.root / 'big.bin.part').exists())
        self.assertFalse((self.root / 'big.bin.part.ranges').exists())

    def test_corrupt_range_record_restarts_instead_of_failing_forever(self):
        """끝이 깨진 구간 기록은 버리고 처음부터 받아 완성한다(같은 기록으로 계속 실패하지 않는다)."""
        content = os.urandom(4096)
        self.hub.files['/big.bin'] = content
        target = self.root / 'big.bin'
        (self.root / 'big.bin.part').write_bytes(bytes(len(content)))
        (self.root / 'big.bin.part.ranges').write_bytes(b'0\n256\n\x00\x00')   # 정전으로 끝이 깨진 기록
        with self.quiet():
            download_models.fetch_verified(download_models.HUB + '/big.bin', target, len(content),
                                           hashlib.sha256(content).hexdigest())
        self.assertEqual(target.read_bytes(), content)

    def test_download_checks_every_file_against_the_manifest(self):
        """크기가 같아도 SHA256 이 매니페스트와 다른 파일은 받지도 남기지도 않고, 맞으면 source.json 에 리비전·목록을 남긴다."""
        files = {'model.bin': os.urandom(2048), 'config.json': b'{"real": true}'}
        manifest = {'models': {'tiny': {'repo_id': 'org/tiny', 'revision': 'r1', 'files': {
            name: {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()} for name, data in files.items()}}}}
        (self.root / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
        base = '/org/tiny/resolve/r1/'
        self.hub.files[base + 'model.bin'] = files['model.bin']
        self.hub.files[base + 'config.json'] = b'{"fake": true}'   # 같은 크기의 다른 내용(프록시·잘못된 미러)
        folder = self.root / 'models/tiny'
        with self.quiet(), self.assertRaises(RuntimeError):
            download_models.download()
        self.assertFalse((folder / 'config.json').exists())
        # 같은 크기지만 내용이 다른 기존 파일도 매니페스트와 맞지 않으면 다시 받는다.
        (folder / 'config.json').write_bytes(b'{"stale":  1}')
        self.hub.files[base + 'config.json'] = files['config.json']
        with self.quiet():
            download_models.download()
        for name, data in files.items():
            self.assertEqual((folder / name).read_bytes(), data)
        source = json.loads((folder / 'source.json').read_text(encoding='utf-8'))
        self.assertEqual((source['revision'], source['files']), ('r1', manifest['models']['tiny']['files']))

    def test_download_places_subfolder_files(self):
        """매니페스트 이름에 '/' 가 있으면(cohere 의 alignment_tokenizer/…) 하위 폴더를 만들어 그 안에 받는다."""
        data = b'{"aligner": true}'
        manifest = {'models': {'tiny': {'repo_id': 'org/tiny', 'revision': 'r1', 'files': {
            'sub/tokenizer.json': {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}}}}}
        (self.root / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
        self.hub.files['/org/tiny/resolve/r1/sub/tokenizer.json'] = data
        with self.quiet():
            download_models.download()
        self.assertEqual((self.root / 'models/tiny/sub/tokenizer.json').read_bytes(), data)

    def test_prune_retired_removes_only_small_and_medium(self):
        """옛 models/small·medium 은 지우고 다른 폴더는 남긴다. 링크 폴더는 지우지 않고, 지울 수 없어도 멈추지 않는다."""
        models = self.root / 'models'
        for name in ('small', 'medium', 'turbo', 'cohere'):
            (models / name).mkdir(parents=True)
            (models / name / 'model.bin').write_bytes(b'x')
        with self.quiet():
            self.assertEqual(download_models.prune_retired(self.root), ['small', 'medium'])
        self.assertEqual(sorted(path.name for path in models.iterdir()), ['cohere', 'turbo'])
        # 링크(정션)인 옛 폴더: 가리키는 곳을 지우지 않는다. 실제 링크는 Windows 권한이 필요해 판정만 바꾼다.
        (models / 'small').mkdir()
        with self.quiet(), patch.object(Path, 'is_junction', return_value=True):
            self.assertEqual(download_models.prune_retired(self.root), [])
        self.assertTrue((models / 'small').is_dir())
        # 읽기 전용 마운트·권한 오류: 경고만 하고 다음 폴더로 넘어간다(예외를 올리지 않는다).
        (models / 'medium').mkdir()
        with self.quiet(), patch.object(download_models.shutil, 'rmtree', side_effect=PermissionError('read-only')):
            self.assertEqual(download_models.prune_retired(self.root), [])
        self.assertTrue((models / 'medium').is_dir())


if __name__ == '__main__':
    unittest.main()
