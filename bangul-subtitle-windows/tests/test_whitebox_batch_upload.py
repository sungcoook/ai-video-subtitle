"""업로드·파일 안전·일괄 ZIP 다운로드·초기화의 기초 경로(basis path) 검사.

- 업로드 이름 거부(W4 이름 길이, W5 CON .mp4·첨자 포트·CONIN$), 요청 단위 정리, 용량 한도.
- 다운로드 파일명(W9 큰 중복 번호), 묶음 ZIP 계획·만들기·전송(W6 MP4 제출 실패, W7 ZIP 크기 확인 실패 시 대여 반납,
  W8 중단된 전송의 ZIP 닫고 정리), 작업 초기화.
임시 작업 폴더만 쓴다. 실제 모델·사용자 데이터·실행 중 서버는 쓰지 않는다.

대상: download_names.download_filename, batch_download(archive_names·BatchDownloads), batch_export_plan.build_plan,
    file_safety.regular_media_file, upload_storage(validate_upload_name·UploadStorage·remove_orphan_uploads),
    upload_transfer.UploadBudget, upload_guard(UploadGuard·check_space·route_path), reset_jobs.ResetJobs,
    batch_routes 의 SSE(/api/batches/{id}/events)와 일괄 다운로드·초기화 HTTP 경로.
왜: 파일 이름·경로·용량·링크·동시 요청은 사용자 데이터를 지우거나 밖으로 새게 할 수 있는 경계다.
    거절 조건과 실패 뒤 정리(대여 반납·임시 폴더 삭제·잠금 해제)를 분기마다 확인한다.
가짜 객체·fixture: TempRootCase(임시 root), AppCase(실제 create_app + TestClient, 인식 모델 없음, batch() 로 완료·
    일시중지 묶음을 만든다), FakeRequest(연결 끊김 흉내), Mp4DownloadTests 의 submit_render 대역, test_analysis.Model
    (목차 모델 대역), junction(Windows 정션 생성, 다른 OS 는 건너뜀). 실제 업로드 경로 검사(UploadRouteTests)는
    SUBTITLE_FFMPEG 가 있을 때만 FFmpeg 로 합성 영상을 만들어 돈다.
실행: bangul-subtitle-windows 에서 `.venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_whitebox_batch_upload.py"`
"""
# 표준 라이브러리
import asyncio
import errno
import io
import json
import math
import os
import queue
import sys
import tempfile
import threading
import time
import unicodedata
import unittest
import uuid
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

# tests 폴더를 import 경로에 넣어 같은 폴더의 test_analysis(목차 모델 대역)를 가져온다.
sys.path.insert(0, str(Path(__file__).resolve().parent))

# 외부 패키지
from fastapi.testclient import TestClient
from starlette.formparsers import MultiPartException

# 검사 대상(앱 백엔드)
from backend.app import batch_download as bd
from backend.app.batch_download import BatchDownloads, archive_names
from backend.app.batch_export_plan import build_plan
from backend.app.config import Settings
from backend.app.download_names import download_filename
from backend.app.errors import DomainError
from backend.app.file_safety import regular_media_file
from backend.app.main import create_app
from backend.app.reset_jobs import ResetJobs
from backend.app.store import Store
from backend.app.upload_guard import UploadGuard, UploadLimit, check_space, route_path
from backend.app.upload_storage import UploadStorage, remove_orphan_uploads, validate_upload_name
from backend.app.upload_transfer import UploadBudget
from test_analysis import Model as AnalysisModel

FFMPEG = os.getenv('SUBTITLE_FFMPEG', '')   # 합성 영상을 만들 FFmpeg 경로. 비면 UploadRouteTests 를 건너뛴다.


def junction(target, link):
    """link 에 target 을 가리키는 NTFS 정션을 만든다. Windows 가 아니면 그 검사를 건너뛴다."""
    if os.name != 'nt':
        raise unittest.SkipTest('NTFS 정션은 Windows 에서만 만든다')
    import _winapi
    _winapi.CreateJunction(str(target), str(link))


def endpoint(app, path, method='GET'):
    """앱 라우트에서 경로·메서드가 맞는 엔드포인트 함수를 찾는다(TestClient 없이 스트리밍 응답을 직접 돌리기 위해)."""
    for route in app.routes:
        if getattr(route, 'path', None) == path and method in getattr(route, 'methods', ()):
            return route.endpoint
    raise LookupError(path)


class FakeRequest:
    """Request 대역. is_disconnected() 가 disconnect_after 번 뒤부터 True 다(None 이면 끊기지 않는다)."""

    def __init__(self, disconnect_after=None):
        self.calls = 0
        self.disconnect_after = disconnect_after

    async def is_disconnected(self):
        self.calls += 1
        return self.disconnect_after is not None and self.calls > self.disconnect_after


async def collect(iterator, limit=50):
    """비동기 반복자에서 limit 개까지 모은다(끝없는 SSE 를 멈추기 위해)."""
    items = []
    async for item in iterator:
        items.append(item)
        if len(items) >= limit:
            break
    return items


async def no_sleep(_seconds):
    """asyncio.sleep 대역. SSE 의 대기 간격을 없앤다."""
    return None


# --------------------------------------------------------------------------- names
class DownloadNameTests(unittest.TestCase):
    """download_filename: 자막·MP4·ZIP 파일 이름의 구성·정리·라벨·길이 한도."""

    base = dict(name='강의.mp4', model='turbo', interval_seconds=None, segmentation_mode='auto',
                batch_created=0)

    def name(self, ext='mp4', number=1, **fields):
        """base 영상 정보에 fields 를 덮어 download_filename 을 부른다."""
        return download_filename({**self.base, **fields}, ext, number)

    def test_subtitle_files_are_title_then_ko(self):
        """자막 파일은 '<영상 제목>_ko.<확장자>' 다. 모델·분할·시각을 붙이지 않고, MP4·ZIP 은 그대로다."""
        for ext in ('txt', 'srt', 'vtt', 'smi'):
            self.assertEqual(self.name(ext), f'강의_ko.{ext}')
        self.assertEqual(self.name('srt', number=2), '강의_2_ko.srt')
        self.assertEqual(self.name('srt', name='폴더/강의 1.final.mkv'), '강의 1.final_ko.srt')
        long = self.name('srt', name='가' * 300 + '.mp4')
        self.assertLessEqual(len(long.encode('utf-8')), 240)
        self.assertTrue(long.endswith('_ko.srt'))
        self.assertEqual(self.name('mp4'), '강의_Turbo_자동_19700101-090000.mp4')
        self.assertEqual(self.name('zip'), '강의_Turbo_자동_19700101-090000.zip')

    def test_extension_whitelist(self):
        """허용한 소문자 확장자만 받고, 그 밖(exe·빈 값·대문자·경로)은 ValueError 다."""
        for ext in ('txt', 'srt', 'vtt', 'smi', 'mp4', 'zip'):
            self.assertTrue(self.name(ext).endswith('.' + ext))
        for ext in ('exe', '', 'SRT', '../x'):
            with self.assertRaises(ValueError):
                self.name(ext)

    def test_stem_sanitization_paths_and_unicode(self):
        """폴더 경로를 버리고, NFC 로 맞추고, Windows 금지 문자·제어 문자를 '_' 로 바꾸고, 예약 이름 앞에 '_' 를 붙이고, 길이를 줄인다."""
        self.assertTrue(self.name(name='C:\\a\\..\\비밀.mp4').startswith('비밀_'))
        self.assertTrue(self.name(name='../../etc/passwd.mp4').startswith('passwd_'))
        nfd = unicodedata.normalize('NFD', '한글.mp4')
        self.assertTrue(self.name(name=nfd).startswith(unicodedata.normalize('NFC', '한글') + '_'))
        self.assertTrue(self.name(name='a<b>c:"d|e?f*\x01\x7f.mp4').startswith('a_b_c__d_e_f___'))
        self.assertTrue(self.name(name=' .. .mp4').startswith('영상_'))
        self.assertTrue(self.name(name='.mp4').startswith('.mp4_') or self.name(name='.mp4').startswith('mp4_'))
        for reserved in ('CON.mp4', 'nul.mp4', 'COM1.mp4', 'lpt9.mp4', 'AUX.x.mp4'):
            self.assertTrue(self.name(name=reserved).startswith('_'), reserved)
        self.assertFalse(self.name(name='CONX.mp4').startswith('_'))
        self.assertTrue(self.name(name='x' * 200 + '.mp4').startswith('x' * 90 + '_'))

    def test_model_labels(self):
        """모델 이름·저장소에서 Cohere·Turbo(예전 작업은 Small·Medium) 라벨을 고르고, 모르거나 지원을 끝낸 모델은 '모델미상'이다."""
        # Korean Turbo·Large-v3 는 리팩토링에서 지원을 끝내 파일명 라벨도 '모델미상'이다.
        cases = {'ghost613/faster-whisper-large-v3-turbo-korean': '모델미상', 'small': 'Small',
                 'Systran/faster-whisper-medium': 'Medium', 'large-v3': '모델미상', 'turbo': 'Turbo',
                 'mobiuslabsgmbh/faster-whisper-large-v3-turbo': 'Turbo', 'other/repo': '모델미상', '': '모델미상',
                 'cohere': 'Cohere', 'CohereLabs/cohere-transcribe-2.0': 'Cohere'}
        for model, label in cases.items():
            self.assertIn('_' + label + '_', self.name(model=model), model)
        self.assertIn('_Small_', self.name(model='turbo', model_repo='small'))
        self.assertIn('_모델미상_', self.name(model=None))
        job = dict(self.base)
        del job['model']
        self.assertIn('_모델미상_', download_filename(job, 'mp4'))

    def test_split_labels_every_condition(self):
        """시간 간격(1~60초)은 'N초', 잘못된 간격은 '자동', 모드별 라벨(adaptive·time·없음)을 붙인다."""
        for seconds, label in ((5, '5초'), (2.5, '2.5초'), (1, '1초'), (60, '60초')):
            self.assertIn('_' + label + '_', self.name(interval_seconds=seconds))
        for bad in (True, False, math.nan, math.inf, 0.5, 61, '5', None):
            self.assertIn('_자동_', self.name(interval_seconds=bad), bad)
        for mode, label in (('adaptive', '가독성최적화-실험'), ('time', '분할미상'),
                            (None, '자동'), ('', '자동')):
            self.assertIn('_' + label + '_', self.name(segmentation_mode=mode), mode)

    def test_timestamp_paths(self):
        """묶음 생성 시각을 현지 시각 문자열로 붙이고, 바꿀 수 없는 값은 '날짜미상'이다."""
        self.assertIn('_19700101-090000.', self.name(batch_created=0))
        for bad in (None, 'x', 1e30, math.nan, -1e20):
            self.assertIn('_날짜미상.', self.name(batch_created=bad), bad)

    def test_duplicate_suffix_and_byte_budget(self):
        """중복 번호는 2 부터 붙이고, 전체 이름을 UTF-8 240바이트 안으로 글자 단위로 줄인다."""
        self.assertNotIn('_1_', self.name(number=1))
        self.assertTrue(self.name(number=3).startswith('강의_3_'))
        long = self.name(name='가' * 300 + '.mp4', number=7)
        self.assertLessEqual(len(long.encode('utf-8')), 240)
        long.encode('utf-8').decode('utf-8')
        self.assertIn('_7_Turbo_', long)
        # 회귀 W9: 터무니없이 큰 중복 번호 때문에 남은 길이가 음수가 되어 이름을 끝부분부터 잘라 내면 안 된다.
        absurd = self.name(name='가' * 100 + '.mp4', number=10 ** 240)
        self.assertTrue(absurd.startswith('영상_1'), absurd[:20])


class ArchiveNameTests(unittest.TestCase):
    """archive_names: ZIP 안 파일 이름의 중복 처리."""

    def jobs(self, *names):
        """이름만 다른 영상 목록."""
        return [dict(name=n, model='turbo', batch_created=0) for n in names]

    def test_collisions_after_sanitization_case_and_nfc(self):
        """정리 뒤 대소문자·NFC 기준으로 같아지는 이름에 _2·_3 번호를 붙인다."""
        nfd = unicodedata.normalize('NFD', '가.mp4')
        names = archive_names(self.jobs('A.mp4', 'a.mov', 'dir/a.mkv', '가.mp4', nfd, 'a?.mp4', 'a*.mp4'), 'srt')
        self.assertEqual(len({n.casefold() for n in names}), len(names))
        self.assertTrue(names[1].startswith('a_2_'))
        self.assertTrue(names[2].startswith('a_3_'))
        self.assertTrue(names[4].startswith('가_2_'))
        self.assertTrue(names[6].startswith('a__2_'))
        self.assertEqual(archive_names([], 'srt'), [])


class BuildPlanTests(unittest.TestCase):
    """build_plan: 일괄 다운로드 계획(파일 목록·ZIP 이름·plan_key)."""

    def job(self, jid, **extra):
        """계획에 넣을 완료 영상 한 개."""
        return dict(id=jid, name=jid + '.mp4', relative_path=jid + '.mp4', revision=1,
                    model='turbo', batch_created=0, **extra)

    def test_archive_is_named_after_the_uploaded_folder(self):
        """폴더 하나로 올린 묶음만 ZIP 이 폴더 이름을 쓴다. 안의 자막 파일은 <영상 이름>_ko.<확장자> 다."""
        def archive(*paths, fmt='srt'):
            jobs = [{**self.job(str(i)), 'name': path.rsplit('/', 1)[-1], 'relative_path': path}
                    for i, path in enumerate(paths)]
            plan = build_plan('bid', fmt, 'utf-8', jobs, jobs, [], archive_namer=archive_names,
                              filename=download_filename)
            return plan['archive_filename'], [file['filename'] for file in plan['files']]

        folder = '신규 전입자 온보딩(토목_수도)'
        self.assertEqual(archive(f'{folder}/1강.mp4', f'{folder}/하위/2강.final.mkv'),
                         (f'{folder}.zip', ['1강_ko.srt', '2강.final_ko.srt']))
        # 하위 폴더에 이름이 같은 영상이 있으면 ZIP 안에서만 번호로 구분한다
        self.assertEqual(archive('수업/1강.mp4', '수업/하위/1강.mp4')[1], ['1강_ko.srt', '1강_2_ko.srt'])
        # 형식이 달라도 ZIP 이름은 폴더 이름이다. 폴더 이름의 점은 확장자로 자르지 않는다
        self.assertEqual(archive('자료 v1.2/1강.mp4', fmt='txt'), ('자료 v1.2.zip', ['1강_ko.txt']))
        # 낱개 파일만, 폴더+낱개, 폴더 둘이면 기존 이름을 유지한다
        for paths in (('1강.mp4',), ('수업/1강.mp4', '2강.mp4'), ('가/1강.mp4', '나/2강.mp4')):
            self.assertIn('일괄결과-SRT_', archive(*paths)[0], paths)
        # 위험한 폴더 이름도 Windows·Linux 에 저장되는 이름이 된다
        self.assertEqual(archive('a*b?/1강.mp4')[0], 'a_b_.zip')
        self.assertEqual(archive('CON/1강.mp4')[0], '_CON.zip')
        long = archive('가' * 300 + '/1강.mp4')[0]
        self.assertLessEqual(len(long.encode('utf-8')), 240)
        self.assertTrue(long.endswith('.zip'))

    def test_plan_paths(self):
        """목차(analysis) 형식은 영상마다 ZIP 과 analysis_id 를 담고, 제외 수를 센다. 같은 입력이면 plan_key 가 같다."""
        a, b = self.job('a', analysis_id='x', analysis_revision=2), self.job('b')
        plan = build_plan('bid', 'analysis', 'utf-8', [a, b], [a], [{'id': 'b'}],
                          archive_namer=archive_names, filename=download_filename)
        self.assertEqual(plan['files'][0]['analysis_id'], 'x')
        self.assertTrue(plan['files'][0]['filename'].endswith('.zip'))
        self.assertEqual((plan['total'], plan['available'], plan['excluded_count']), (2, 1, 1))
        self.assertTrue(plan['archive_filename'].startswith('일괄결과-ANALYSIS_'))
        srt = build_plan('bid', 'srt', 'utf-8', [a, b], [a, b], [],
                         archive_namer=archive_names, filename=download_filename)
        self.assertNotIn('analysis_id', srt['files'][0])
        self.assertNotEqual(srt['plan_key'], plan['plan_key'])
        none_available = build_plan('bid', 'srt', 'utf-8', [b], [], [{'id': 'b'}],
                                    archive_namer=archive_names, filename=download_filename)
        self.assertEqual(none_available['files'], [])
        self.assertIn('_Turbo_', none_available['archive_filename'])
        empty = build_plan('bid', 'txt', 'utf-8', [], [], [], archive_namer=archive_names, filename=download_filename)
        self.assertIn('_모델미상_분할미상_날짜미상.zip', empty['archive_filename'].replace('_자동_', '_분할미상_'))
        self.assertEqual(build_plan('bid', 'txt', 'utf-8', [], [], [], archive_namer=archive_names,
                                    filename=download_filename)['plan_key'], empty['plan_key'])


# --------------------------------------------------------------------- file safety
class TempRootCase(unittest.TestCase):
    """검사마다 새 임시 폴더를 self.root 로 준다."""

    def setUp(self):
        # 검사마다 새 임시 폴더를 root 로 쓰고 끝나면 지운다
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)


class FileSafetyTests(TempRootCase):
    """regular_media_file: 재생·렌더에 넘길 영상 파일이 링크 없는 일반 파일인지 검사."""

    def test_regular_file_paths(self):
        """일반 파일은 절대 경로를 돌려준다. 없음 404, 폴더 409, 하드 링크(링크 수 2 이상) 409."""
        video = self.root / 'v.mp4'
        video.write_bytes(b'v')
        self.assertEqual(regular_media_file(str(video)), video.absolute())
        for path, status in ((self.root / 'missing.mp4', 404), (self.root, 409)):
            with self.assertRaises(DomainError) as error:
                regular_media_file(path)
            self.assertEqual(error.exception.status, status)
        os.link(video, self.root / 'hard.mp4')
        with self.assertRaises(DomainError) as error:
            regular_media_file(video)
        self.assertEqual(error.exception.status, 409)

    def test_link_parent_and_os_errors(self):
        """상위 폴더의 정션·파일 자체의 심볼릭 링크는 409, stat 권한 오류는 503, 파일 아래 경로는 404 또는 503 이다."""
        target = self.root / 'real'
        target.mkdir()
        (target / 'v.mp4').write_bytes(b'v')
        junction(target, self.root / 'link')
        with self.assertRaises(DomainError) as error:
            regular_media_file(self.root / 'link' / 'v.mp4')
        self.assertEqual(error.exception.status, 409)
        with patch.object(Path, 'is_symlink', autospec=True, side_effect=lambda p: p.name == 'v.mp4'):
            with self.assertRaises(DomainError) as error:
                regular_media_file(target / 'v.mp4')
        self.assertEqual(error.exception.status, 409)
        with patch.object(Path, 'stat', side_effect=PermissionError()):
            with self.assertRaises(DomainError) as error:
                regular_media_file(target / 'v.mp4')
        self.assertEqual(error.exception.status, 503)
        (self.root / 'file').write_bytes(b'x')
        with self.assertRaises(DomainError) as error:
            regular_media_file(self.root / 'file' / 'child.mp4')
        self.assertIn(error.exception.status, (404, 503))


# ------------------------------------------------------------------ upload storage
class UploadNameTests(unittest.TestCase):
    """validate_upload_name: 업로드 파일 이름의 거절·허용 조건(W4·W5)."""

    def test_rejected_names_each_condition(self):
        """빈 이름·점·끝 공백/점·제어 문자·예약 장치 이름(첨자 포함, CON .mp4, CONIN$)·255자/바이트 초과·금지 문자는 거절한다."""
        bad = ['', '.', '..', 'a ', 'a.', 'a\x00.mp4', 'a\x1f.mp4', 'a\x7f.mp4',
               'CON', 'con.mp4', 'Com1.mp4', 'LPT9.mp4', 'NUL.tar.mp4', 'AUX',
               'CON .mp4', 'COM\u00b9.mp4', 'LPT\u00b3.mp4', 'CONIN$.mp4', 'conout$',
               'x' * 256 + '.mp4', '가' * 252 + '.mp4']
        bad += ['a' + c + 'b.mp4' for c in '<>:"/\\|?*']
        for name in bad:
            with self.assertRaises(DomainError, msg=repr(name)):
                validate_upload_name(name)

    def test_accepted_names(self):
        """예약 이름과 비슷하기만 한 이름·숨김 이름·한글·NFD·한도 안의 긴 이름·흔한 기호는 그대로 받는다."""
        for name in ('a.mp4', 'CONX.mp4', 'COM0x.mp4', 'xCON.mp4', '.hidden.mp4', '강의 1.mp4',
                     unicodedata.normalize('NFD', '강의.mp4'), 'a' * 251 + '.mp4', '가' * 80 + '.mp4',
                     "it's (1) [final] #2 & 50%.mp4"):
            self.assertEqual(validate_upload_name(name), name)


class UploadStorageTests(TempRootCase):
    """UploadStorage: 업로드 폴더(<uploads>/<묶음>/<영상>/<이름>) 만들기와 실패 뒤 정리."""

    def setUp(self):
        super().setUp()
        self.root = self.root / 'uploads'
        self.root.mkdir()

    def test_orphan_upload_folders_are_removed_at_startup(self):
        """받다가 죽어 DB 행 없이 남은 영상 폴더만 지운다. 등록된 영상·앱이 만들지 않은 모양은 그대로 둔다."""
        batch, known, orphan = self.root / ('a' * 32), 'b' * 32, 'c' * 32
        for name in (known, orphan, 'd' * 32, 'not-a-job'):
            (batch / name).mkdir(parents=True)
            (batch / name / 'video.mp4').write_bytes(b'x')
        (batch / ('d' * 32) / 'nested').mkdir()               # 일반 파일만 있는 폴더가 아니면 건드리지 않는다
        only_orphans = self.root / ('e' * 32)
        (only_orphans / ('f' * 32)).mkdir(parents=True)
        (self.root / 'legacy.mp4').write_bytes(b'x')          # 옛 평면 업로드
        self.assertEqual(remove_orphan_uploads(self.root, {known}), 2)
        self.assertEqual(sorted(path.name for path in batch.iterdir()), sorted([known, 'd' * 32, 'not-a-job']))
        self.assertFalse(only_orphans.exists())               # 비게 된 묶음 폴더도 지운다
        self.assertTrue((self.root / 'legacy.mp4').is_file())
        self.assertEqual(remove_orphan_uploads(self.root / 'missing', set()), 0)

    def test_new_batch_create_cleanup(self):
        """같은 이름도 영상마다 다른 폴더에 저장하고, 새 묶음의 cleanup 은 묶음 폴더까지 지운다."""
        storage = UploadStorage(self.root, 'b1')
        first = storage.create('j1', 'same.mp4')
        second = storage.create('j2', 'same.mp4')
        self.assertNotEqual(first, second)
        first.write_bytes(b'1')
        second.write_bytes(b'2')
        storage.cleanup()
        self.assertFalse((self.root / 'b1').exists())

    def test_keep_files_and_existing_batch(self):
        """keep_files=True 면 남기고, 기존 묶음에 더한 영상만 정리한다. 이미 있는 묶음 폴더에 새 묶음은 409 다."""
        storage = UploadStorage(self.root, 'b1')
        storage.create('j1', 'a.mp4').write_bytes(b'1')
        storage.cleanup(keep_files=True)
        self.assertTrue((self.root / 'b1' / 'j1' / 'a.mp4').is_file())
        added = UploadStorage(self.root, 'b1', existing_batch=True)
        added.create('j2', 'b.mp4')
        added.cleanup()
        self.assertTrue((self.root / 'b1' / 'j1' / 'a.mp4').is_file())
        self.assertFalse((self.root / 'b1' / 'j2').exists())
        with self.assertRaises(DomainError) as error:
            UploadStorage(self.root, 'b1').create('j3', 'c.mp4')
        self.assertEqual(error.exception.status, 409)
        (self.root / 'filebatch').write_bytes(b'')
        with self.assertRaises(DomainError):
            UploadStorage(self.root, 'filebatch', existing_batch=True).create('j', 'c.mp4')

    def test_invalid_ids_names_and_duplicate_job_folder(self):
        """안전하지 않은 묶음·영상 ID·파일 이름은 거절하고, 같은 영상 ID 를 두 번 만들면 409 다."""
        for bid in ('..', 'a/b', 'a' * 129, ''):
            with self.assertRaises(DomainError):
                UploadStorage(self.root, bid).create('j', 'a.mp4')
        storage = UploadStorage(self.root, 'b2')
        with self.assertRaises(DomainError):
            storage.create('j', '..')
        self.assertIsNone(storage.batch_folder)
        storage.create('j', 'a.mp4')
        with self.assertRaises(DomainError) as error:
            storage.create('j', 'a.mp4')
        self.assertEqual(error.exception.status, 409)
        with self.assertRaises(DomainError):
            storage.create('../x', 'a.mp4')
        storage.cleanup()
        self.assertFalse((self.root / 'b2').exists())

    def test_cleanup_never_removes_foreign_files_and_logs_errors(self):
        """정리는 자기가 만든 파일만 지우고 남의 파일은 남긴다. 예상하지 못한 삭제 실패는 ERROR 로그만 남긴다."""
        storage = UploadStorage(self.root, 'b3')
        path = storage.create('j', 'a.mp4')
        (path.parent / 'foreign.txt').write_bytes(b'keep')
        with self.assertLogs(level='ERROR') as logs:
            with patch.object(storage, 'discard', side_effect=PermissionError()):
                storage.cleanup()
            with patch.object(Path, 'rmdir', side_effect=OSError(errno.EACCES, 'denied')):
                storage.cleanup()
        self.assertEqual(len(logs.output), 3)
        self.assertTrue((path.parent / 'foreign.txt').is_file())
        storage.cleanup()  # ENOTEMPTY(남의 파일)·ENOENT(이미 없음)는 예상한 결과라 로그를 남기지 않는다
        storage.cleanup()
        self.assertTrue((path.parent / 'foreign.txt').is_file())


class UploadBudgetTests(unittest.TestCase):
    """UploadBudget.copy: 파일·요청 크기 한도와 디스크 여유 검사 호출."""

    def settings(self, **kw):
        """요청 한도 10바이트, 파일 한도 6바이트, 여유 1바이트인 설정 대역."""
        return SimpleNamespace(**{**dict(upload_max_bytes=10, max_file_bytes=6, upload_reserve_bytes=1,
                                         uploads='u', data='d'), **kw})

    def test_copy_paths(self):
        """빈 입력은 검사 없이 끝나고, 쓴 만큼 업로드·데이터 폴더의 여유를 확인한다. 파일 한도 초과는 DomainError,
        요청 합계 초과는 413, 여유 검사의 UploadLimit 는 그대로 올린다."""
        import hashlib
        calls = []
        budget = UploadBudget(self.settings(), lambda *a: calls.append(a))
        out, digest = io.BytesIO(), hashlib.sha256()
        budget.copy(io.BytesIO(b''), out, digest)
        self.assertEqual((out.getvalue(), calls), (b'', []))
        budget.copy(io.BytesIO(b'abc'), out, digest)
        self.assertEqual(calls, [('u', 1, 3), ('d', 1)])
        with self.assertRaises(DomainError):
            budget.copy(io.BytesIO(b'1234567'), io.BytesIO(), digest)
        with self.assertRaises(UploadLimit) as error:
            budget.copy(io.BytesIO(b'1'), io.BytesIO(), digest)
        self.assertEqual(error.exception.status, 413)

        def full(*_):
            raise UploadLimit('full', 507)
        with self.assertRaises(UploadLimit):
            UploadBudget(self.settings(), full).copy(io.BytesIO(b'a'), io.BytesIO(), digest)


# -------------------------------------------------------------------- upload guard
class UploadGuardTests(TempRootCase):
    """UploadGuard(ASGI 미들웨어): 업로드 요청 하나만 받기·크기·여유·시간 제한과 응답 교체."""

    def setUp(self):
        super().setUp()
        self.settings = SimpleNamespace(upload_max_bytes=10, upload_reserve_bytes=0,
                                        uploads=self.root, data=self.root)

    def test_route_path(self):
        """root_path 를 뗀 앱 경로를 계산한다. 접두어가 경로 조각 단위로 맞을 때만 뗀다."""
        self.assertEqual(route_path({'path': '/api/uploads'}), '/api/uploads')
        self.assertEqual(route_path({'path': '/sub/api/uploads', 'root_path': '/sub/'}), '/api/uploads')
        self.assertEqual(route_path({'path': '/sub', 'root_path': '/sub'}), '/')
        self.assertEqual(route_path({'path': '/subx/api', 'root_path': '/sub'}), '/subx/api')
        self.assertEqual(route_path({}), '')

    def test_check_space(self):
        """여유가 reserve 보다 적으면 507, 없는 경로는 OSError 를 그대로 올린다."""
        check_space(self.temp.name, 0)
        with self.assertRaises(UploadLimit) as error:
            check_space(self.temp.name, 1 << 62)
        self.assertEqual(error.exception.status, 507)
        with self.assertRaises(OSError):
            check_space(Path(self.temp.name) / 'missing', 0)

    def run_guard(self, inner, body=(b'',), headers=None, method='POST', path='/api/uploads',
                  kind='http', guard=None):
        """ASGI 대역 receive·send 로 UploadGuard 를 한 번 돌린다. body 조각을 차례로 주고 응답 메시지를 모은다."""
        guard = guard or UploadGuard(inner, self.settings)
        messages = [{'type': 'http.request', 'body': part, 'more_body': i < len(body) - 1}
                    for i, part in enumerate(body)]
        sent = []
        scope = {'type': kind, 'method': method, 'path': path, 'headers': headers or []}

        async def receive():
            return messages.pop(0) if messages else {'type': 'http.disconnect'}

        async def send(message):
            sent.append(message)
        asyncio.run(guard(scope, receive, send))
        starts = [m for m in sent if m['type'] == 'http.response.start']
        return guard, starts, sent

    @staticmethod
    async def reading_app(scope, receive, send, after=None):
        """본문을 끝까지 읽고 200(파싱 오류면 400)을 보내는 앱 대역."""
        try:
            while True:
                message = await receive()
                if not message.get('more_body'):
                    break
            status = 200
        except MultiPartException:
            status = 400
        if after:
            await after(send)
        await send({'type': 'http.response.start', 'status': status, 'headers': []})
        await send({'type': 'http.response.body', 'body': b'ok'})

    def status(self, starts):
        """응답 시작 메시지들의 상태 코드 목록."""
        return [m['status'] for m in starts]

    def test_passthrough_paths(self):
        """HTTP 가 아닌 요청·GET·다른 경로는 검사 없이 앱으로 넘긴다."""
        for kw in (dict(kind='lifespan'), dict(method='GET'), dict(path='/api/other')):
            _, starts, _ = self.run_guard(self.reading_app, **kw)
            self.assertEqual(self.status(starts), [200])

    def test_concurrent_upload_is_rejected_and_lock_released(self):
        """다른 업로드가 잠금을 쥐면 429 이고, 끝나면 잠금이 풀린다."""
        guard = UploadGuard(self.reading_app, self.settings)
        guard.lock.acquire()
        _, starts, _ = self.run_guard(None, guard=guard)
        self.assertEqual(self.status(starts), [429])
        guard.lock.release()
        _, starts, _ = self.run_guard(None, guard=guard)
        self.assertEqual(self.status(starts), [200])
        self.assertFalse(guard.lock.locked())

    def test_stalled_upload_times_out_and_releases_lock(self):
        """조각이 UPLOAD_IDLE_SECONDS 동안 오지 않으면 408 로 끝내고 잠금을 푼다."""
        guard = UploadGuard(self.reading_app, self.settings)
        sent = []

        async def receive():   # 브라우저가 사라진 연결: 조각이 영영 오지 않는다
            await asyncio.sleep(3600)

        async def send(message):
            sent.append(message)
        scope = {'type': 'http', 'method': 'POST', 'path': '/api/uploads', 'headers': []}
        with patch('backend.app.upload_guard.UPLOAD_IDLE_SECONDS', 0.01):
            asyncio.run(guard(scope, receive, send))
        self.assertEqual([m['status'] for m in sent if m['type'] == 'http.response.start'], [408])
        self.assertFalse(guard.lock.locked())

    def test_content_length_conditions(self):
        """Content-Length 가 숫자 아님·음수면 400, 한도 초과면 413, 한도 이하·없으면 통과다."""
        for value, code in ((b'abc', 400), (b'-1', 400), (b'11', 413), (b'10', 200), (b'0', 200)):
            guard, starts, _ = self.run_guard(self.reading_app, headers=[(b'content-length', value)])
            self.assertEqual(self.status(starts), [code], value)
            self.assertFalse(guard.lock.locked())
        _, starts, _ = self.run_guard(self.reading_app)
        self.assertEqual(self.status(starts), [200])

    def test_initial_space_checks(self):
        """시작 전 여유가 부족하면 507, 업로드 폴더를 확인할 수 없으면 503 이다."""
        self.settings.upload_reserve_bytes = 1 << 62
        _, starts, _ = self.run_guard(self.reading_app)
        self.assertEqual(self.status(starts), [507])
        self.settings.upload_reserve_bytes = 0
        self.settings.uploads = Path(self.temp.name) / 'missing'
        _, starts, sent = self.run_guard(self.reading_app)
        self.assertEqual(self.status(starts), [503])

    def test_streamed_limits_replace_app_response_once(self):
        """받는 도중 한도를 넘으면 앱 응답 대신 413 을 한 번만 보낸다. 도중 여유 부족은 507, 확인 실패는 503 이다."""
        _, starts, sent = self.run_guard(self.reading_app, body=(b'123456', b'789012', b''))
        self.assertEqual(self.status(starts), [413])
        self.assertEqual(len([m for m in sent if m['type'] == 'http.response.body']), 1)
        calls = []

        def low_space(path, reserve, additional=0):
            calls.append(path)
            if len(calls) > 3:
                raise UploadLimit('space', 507)
        with patch('backend.app.upload_guard.check_space', side_effect=low_space):
            _, starts, _ = self.run_guard(self.reading_app, body=(b'1', b''))
        self.assertEqual(self.status(starts), [507])
        calls.clear()

        def broken(path, reserve, additional=0):
            calls.append(path)
            if len(calls) > 3:
                raise PermissionError()
        with patch('backend.app.upload_guard.check_space', side_effect=broken):
            _, starts, _ = self.run_guard(self.reading_app, body=(b'1', b''))
        self.assertEqual(self.status(starts), [503])

    def test_disconnect_message_passes_through(self):
        """연결 끊김 메시지는 그대로 앱에 전달한다."""
        async def app(scope, receive, send):
            self.assertEqual((await receive())['type'], 'http.disconnect')
            await send({'type': 'http.response.start', 'status': 204, 'headers': []})
        _, starts, _ = self.run_guard(app, body=())
        self.assertEqual(self.status(starts), [204])

    def test_app_errors_before_and_after_response_start(self):
        """응답 전 OSError 는 503, UploadLimit 는 그 코드다. 응답 시작 뒤 오류와 모르는 예외는 그대로 올리되 잠금은 푼다.
        한도 초과로 응답을 바꾼 뒤의 앱 오류는 삼키고 413 을 유지한다."""
        async def before(scope, receive, send):
            raise OSError('disk')
        _, starts, _ = self.run_guard(before)
        self.assertEqual(self.status(starts), [503])

        async def limit(scope, receive, send):
            raise UploadLimit('limit', 413)
        _, starts, _ = self.run_guard(limit)
        self.assertEqual(self.status(starts), [413])

        async def after(scope, receive, send):
            await send({'type': 'http.response.start', 'status': 200, 'headers': []})
            raise OSError('transport')
        guard = UploadGuard(after, self.settings)
        with self.assertRaises(OSError):
            self.run_guard(None, guard=guard)
        self.assertFalse(guard.lock.locked())

        async def fault_then_error(scope, receive, send):
            try:
                await receive()
                await receive()
            except MultiPartException:
                await send({'type': 'http.response.start', 'status': 400, 'headers': []})
                raise OSError('after replacement')
        _, starts, _ = self.run_guard(fault_then_error, body=(b'x' * 11, b''))
        self.assertEqual(self.status(starts), [413])

        async def other(scope, receive, send):
            raise RuntimeError('bug')
        guard = UploadGuard(other, self.settings)
        with self.assertRaises(RuntimeError):
            self.run_guard(None, guard=guard)
        self.assertFalse(guard.lock.locked())


# ------------------------------------------------------------------ app fixtures
class AppCase(TempRootCase):
    """실제 앱(create_app)과 TestClient, 완료·일시중지 묶음을 만드는 도우미. analysis_factory 를 덮으면 목차 모델을 넣는다."""

    analysis_factory = None

    def setUp(self):
        super().setUp()
        self.settings = Settings(root=self.root)
        kwargs = dict(model_factory=lambda _: None)
        if self.analysis_factory:
            kwargs['analysis_factory'] = self.analysis_factory
        self.client = TestClient(create_app(self.settings, **kwargs))
        self.client.__enter__()
        self.addCleanup(lambda: self.client.__exit__(None, None, None))
        self.app = self.client.app
        self.store = self.app.state.store
        self.manager = self.app.state.batch_downloads
        self.resetter = self.app.state.resetter
        self.headers = {'X-Workspace-Token': self.client.get('/api/config').json()['token']}

    def batch(self, names=('a.mp4',), complete=(0,), stop=False, legacy=False):
        """영상 names 로 묶음을 등록한다. complete=None 이면 시작하지 않고(draft), 아니면 시작해 그 번호의 영상을 완료한다.
        stop=True 면 일시중지하고, 모두 완료면 묶음을 닫는다. legacy=True 면 옛 평면 업로드 경로를 쓴다."""
        bid = uuid.uuid4().hex
        storage = UploadStorage(self.settings.uploads, bid)
        entries = []
        for name in names:
            jid = uuid.uuid4().hex
            if legacy:
                path = self.settings.uploads / (jid + Path(name).suffix)
            else:
                path = storage.create(jid, name)
            path.write_bytes(b'synthetic video')
            entries.append(dict(id=jid, name=name, relative_path='dir/' + name, path=path,
                                digest='a' * 64, duration=60))
        self.store.register(entries, new_batch_id=bid)
        ids = [e['id'] for e in entries]
        if complete is not None:
            self.store.start(bid, 'turbo')
            for index in complete:
                self.store.complete(ids[index], [dict(start=1, end=3, text=f'자막 {index}')])
            if stop:
                self.store.request_stop(bid)
            elif len(complete) == len(ids):
                self.store.finish_batch(bid)
        return bid, ids

    def stopped(self, names=('a.mp4', 'b.mp4'), **kw):
        """첫 영상만 완료하고 일시중지한 두 영상 묶음(초기화 가능한 상태)."""
        return self.batch(names, complete=(0,), stop=True, **kw)

    def generate(self, jid):
        """목차 생성을 요청하고 Worker 큐가 빌 때까지 기다린다."""
        response = self.client.post(f'/api/videos/{jid}/analysis', headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.app.state.worker.queue.join()

    def reset(self, bid, key=None):
        """초기화 계획의 plan_key 로 POST /reset 을 보낸다."""
        key = key or self.client.get(f'/api/batches/{bid}/reset-plan').json()['plan_key']
        return self.client.post(f'/api/batches/{bid}/reset', headers=self.headers, json=dict(plan_key=key, confirm=True))

    def shrink_when_zipping(self, limit):
        # ZIP 단계에 들어서는 순간 한도를 줄여, 스트리밍 중 용량 검사를 타게 하는 patch
        original = self.manager._update

        def shrink(task, **fields):
            original(task, **fields)
            if fields.get('state') == 'zipping':
                self.settings.batch_max_bytes = limit
        return patch.object(self.manager, '_update', side_effect=shrink)

    def sql(self, statement, *args):
        """DB 에 SQL 을 직접 실행해 상태를 만든다."""
        with self.store.connection() as db:
            return db.execute(statement, args).fetchall()

    def insert_run(self, table, job_id, state, rid='w'):
        """NOT NULL 열을 기본값으로 채워 목차·요약 실행 행을 넣는다(표 구조가 바뀌어도 검사가 돌게)."""
        columns = self.sql(f'PRAGMA table_info({table})')
        values = {c['name']: (0 if any(t in (c['type'] or '').upper() for t in ('INT', 'REAL')) else 'x')
                  for c in columns if c['notnull'] and c['dflt_value'] is None}
        values.update(id=rid, job_id=job_id, state=state)
        self.sql(f"INSERT INTO {table}({','.join(values)}) VALUES ({','.join('?' * len(values))})", *values.values())

    def plan(self, bid, fmt='srt', encoding='utf-8'):
        """GET /download-plan 응답."""
        return self.client.get(f'/api/batches/{bid}/download-plan', params=dict(format=fmt, encoding=encoding))

    def start(self, bid, fmt='srt', encoding='utf-8', key=None, partial=False):
        """계획의 plan_key 로 일괄 다운로드를 시작한다."""
        key = key or self.plan(bid, fmt, encoding).json()['plan_key']
        return self.client.post(f'/api/batches/{bid}/downloads', headers=self.headers,
                                json=dict(format=fmt, encoding=encoding, plan_key=key, allow_partial=partial))

    def ready(self, bid, fmt='srt', **kw):
        """일괄 다운로드를 시작하고 작업 큐가 빌 때까지 기다린 뒤 상태를 돌려준다."""
        response = self.start(bid, fmt, **kw)
        self.assertEqual(response.status_code, 200, response.text)
        self.manager.queue.join()
        return self.manager.status(response.json()['id'])


# --------------------------------------------------------------- batch routes/SSE
class BatchRouteTests(AppCase):
    """batch_routes: 묶음 목록·조회와 SSE 진행 이벤트."""

    def events(self, bid, request=None, limit=10):
        """SSE 엔드포인트를 직접 돌려 limit 개까지 이벤트 문자열을 모은다(대기는 no_sleep 으로 없앤다)."""
        route = endpoint(self.app, '/api/batches/{batch_id}/events')

        async def run():
            response = await route(bid, request or FakeRequest())
            return await collect(response.body_iterator, limit)
        with patch('asyncio.sleep', no_sleep):
            return asyncio.run(run())

    def test_list_and_snapshot(self):
        """목록·단일 조회가 등록한 묶음을 돌려주고 없는 묶음은 404 다."""
        bid, _ = self.batch()
        self.assertEqual(self.client.get('/api/batches').json()[0]['id'], bid)
        self.assertEqual(self.client.get('/api/batches/' + bid).json()['id'], bid)
        self.assertEqual(self.client.get('/api/batches/missing').status_code, 404)

    def test_events_normal_disconnect_and_shutdown(self):
        """연결이 끊기면 이벤트를 멈추고, 서버 종료 요청이면 server-shutdown 하나만 보낸다. 없는 묶음은 DomainError."""
        bid, _ = self.batch()
        items = self.events(bid, FakeRequest(disconnect_after=2))
        self.assertEqual(len(items), 2)
        self.assertEqual(json.loads(items[0][6:])['id'], bid)
        self.assertIsNone(json.loads(items[0][6:])['storage_error'])
        self.app.state.shutdown_requested.set()
        try:
            self.assertEqual(self.events(bid), ['event: server-shutdown\ndata: {}\n\n'])
        finally:
            self.app.state.shutdown_requested.clear()
        with self.assertRaises(DomainError):
            self.events('missing')

    def test_events_history_deleted_and_read_failures(self):
        """휴지통·초기화(410·404)는 history-deleted 로 닫고, 읽기 실패는 storage_error 로 알리며 성공하면 지운다.
        연속 실패가 쌓이면 '반복 실패' 안내를 담는다."""
        bid, _ = self.batch()
        real = self.store.batch
        # 휴지통 이동(410)과 다른 화면에서 끝난 작업 초기화(404) 모두 조회 실패가 아니라 화면을 닫는 신호다.
        for status in (410, 404):
            with patch.object(self.store, 'batch', side_effect=[real(bid), DomainError('gone', status)]):
                self.assertEqual(self.events(bid), ['event: history-deleted\ndata: {}\n\n'])
        effects = [real(bid), OSError('locked'), OSError(), real(bid), RuntimeError(),
                   RuntimeError(), RuntimeError()]
        with patch.object(self.store, 'batch', side_effect=effects), self.assertLogs(level='ERROR'):
            items = [json.loads(i[6:]) for i in self.events(bid, limit=7)]
        errors = [i['storage_error'] for i in items]
        self.assertIsNotNone(errors[0])
        self.assertIsNotNone(errors[1])
        self.assertIsNone(errors[2])
        self.assertIn('반복 실패', errors[6])
        self.assertTrue(all(i['id'] == bid for i in items))


# --------------------------------------------------------------- batch downloads
class BatchDownloadTests(AppCase):
    """BatchDownloads: 자막 ZIP 계획·시작·만들기·취소·대여·만료·정리."""

    def test_plan_validation_and_exclusion_reasons(self):
        """영상 상태별 제외 사유를 보이고, 형식·인코딩 조합 오류 400, 초기화 중·실패 409, 휴지통 410 이다."""
        bid, ids = self.batch(('1.mp4', '2.mp4', '3.mp4', '4.mp4', '5.mp4', '6.mp4', '7.mp4'), complete=(0,))
        states = ['completed', 'completed', 'waiting', 'queued', 'processing', 'failed', 'stopped']
        for jid, state in zip(ids[1:], states[1:]):
            self.sql('UPDATE jobs SET state=? WHERE id=?', state, jid)
        plan = self.plan(bid).json()
        self.assertEqual(plan['available'], 1)
        reasons = [e['reason'] for e in plan['excluded']]
        self.assertEqual(reasons, ['인식된 자막 결과 없음', '추론 시작 전', '추론 대기 중', '추론 처리 중',
                                   '추론 실패', '일시중지됨'])
        for fmt, enc in (('bad', 'utf-8'), ('srt', 'euc-kr'), ('txt', 'cp949'), ('mp4', 'cp949')):
            self.assertEqual(self.plan(bid, fmt, enc).status_code, 400, (fmt, enc))
        self.assertEqual(self.plan(bid, 'smi', 'cp949').status_code, 200)
        self.assertEqual(self.plan('missing').status_code, 404)
        self.sql("UPDATE batches SET state='resetting' WHERE id=?", bid)
        self.assertEqual(self.plan(bid).status_code, 409)
        self.sql("UPDATE batches SET state='reset_failed' WHERE id=?", bid)
        self.assertEqual(self.plan(bid).status_code, 409)
        self.sql('UPDATE batches SET state=?,history_deleted_at=1 WHERE id=?', 'stopped', bid)
        self.assertEqual(self.plan(bid).status_code, 410)

    def test_start_guards(self):
        """plan_key 불일치·제외 영상·FFmpeg 없음·자막 없는 묶음·진행 중 작업·종료 중·작업 스레드 없음을 각각 거절한다."""
        bid, ids = self.stopped()
        self.assertEqual(self.start(bid, key='0' * 64).status_code, 409)
        self.assertEqual(self.start(bid).status_code, 409)  # 제외 영상이 있는데 allow_partial 이 없다
        self.app.state.ffmpeg = {'available': False}
        self.assertEqual(self.start(bid, 'mp4', partial=True).status_code, 503)
        empty, _ = self.batch(('c.mp4',), complete=None)
        self.assertEqual(self.start(empty).status_code, 409)
        with self.manager.lock:
            self.manager.tasks['busy'] = dict(state='preparing', batch_id='x', _leases=0)
        try:
            self.assertEqual(self.start(bid, partial=True).status_code, 409)
        finally:
            self.manager.tasks.pop('busy')
        self.manager.stopping.set()
        try:
            self.assertEqual(self.start(bid, partial=True).status_code, 503)
        finally:
            self.manager.stopping.clear()
        with patch.object(self.manager.thread, 'is_alive', return_value=False):
            self.assertEqual(self.start(bid, partial=True).status_code, 503)
        status = self.ready(bid, partial=True)
        self.assertEqual((status['state'], status['completed'], status['excluded_count']), ('ready', 1, 1))
        self.assertEqual(self.client.get('/api/batch-downloads/missing').status_code, 404)
        self.assertEqual(self.client.post('/api/batch-downloads/missing/cancel', headers=self.headers).status_code, 404)

    def test_concurrent_starts_admit_one_export(self):
        """동시에 8번 시작해도 하나만 queued 이고 나머지는 409 다."""
        from concurrent.futures import ThreadPoolExecutor
        bid, _ = self.batch(('a.mp4',))
        key = self.plan(bid).json()['plan_key']
        gate = threading.Event()
        with patch.object(self.manager, '_build', side_effect=lambda task: gate.wait(5)):
            def start(_):
                try:
                    return self.manager.start(bid, 'srt', 'utf-8', key, False, True)['state']
                except DomainError as error:
                    return error.status
            with ThreadPoolExecutor(8) as pool:
                results = list(pool.map(start, range(8)))
            gate.set()
            self.manager.queue.join()
        self.assertEqual(sorted(results, key=str), sorted(['queued'] + [409] * 7, key=str))

    def test_zip_contents_encodings_and_single_use_download(self):
        """형식·인코딩마다 ZIP 을 만들고, 한 번 받으면 downloaded 로 바꿔 파일을 지우며 다시 받으면 409 다."""
        bid, _ = self.batch(('A.mp4', 'a.mp4', '강의.mp4'), complete=(0, 1, 2))
        for fmt, enc in (('txt', 'utf-8'), ('srt', 'utf-8'), ('vtt', 'utf-8'), ('smi', 'cp949')):
            status = self.ready(bid, fmt, encoding=enc)
            self.assertEqual(status['state'], 'ready')
            response = self.client.get(f'/api/batch-downloads/{status["id"]}/file')
            self.assertEqual(response.status_code, 200)
            # self.batch 는 영상을 dir/ 폴더 아래로 등록한다: ZIP 은 폴더 이름, 안의 파일은 <영상 이름>_ko.<형식>
            self.assertEqual(response.headers['content-disposition'], "attachment; filename*=UTF-8''dir.zip")
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                names = archive.namelist()
                self.assertEqual(len({n.casefold() for n in names}), 3)
                self.assertIn(f'강의_ko.{fmt}', names)
                self.assertTrue(all(n.endswith('_ko.' + fmt) and '/' not in n for n in names))
                body = archive.read(names[2])
                body.decode(enc)
            self.assertEqual(self.manager.status(status['id'])['state'], 'downloaded')
            self.assertFalse((self.manager.root / status['id']).exists())
            self.assertEqual(self.client.get(f'/api/batch-downloads/{status["id"]}/file').status_code, 409)

    def test_snapshot_detects_changes_and_failures(self):
        """계획 뒤 리비전이 바뀌면 스냅숏이 409 를 낸다."""
        bid, ids = self.batch(('a.mp4',))
        status = self.ready(bid)
        task = self.manager.tasks[status['id']]
        task['_folder'] = self.manager.root / uuid.uuid4().hex
        self.sql('UPDATE jobs SET revision=revision+1 WHERE id=?', ids[0])
        with self.assertRaises(DomainError) as error:
            self.manager._snapshot(task)
        self.assertEqual(error.exception.status, 409)
        self.manager._delete_folder(task['_folder'])
        # 만드는 도중의 예외는 영상 이름을 담은 failed 작업으로 보이고 작업 폴더를 지운다.
        self.sql('UPDATE jobs SET revision=revision-1 WHERE id=?', ids[0])
        with patch.object(bd, 'export_text', side_effect=RuntimeError('bug')), self.assertLogs(level='ERROR'):
            status = self.ready(bid)
        self.assertEqual(status['state'], 'failed')
        self.assertEqual(status['failed_video'], 'a.mp4')
        self.assertIn('일괄 다운로드에 실패했습니다', status['error'])
        self.assertFalse((self.manager.root / status['id']).exists())

    def test_size_and_space_limits(self):
        """전체 크기 한도·디스크 여유·ZIP 쓰는 중·닫은 뒤 크기 확인에서 각각 실패로 끝낸다."""
        bid, _ = self.batch(('a.mp4',))
        self.settings.batch_max_bytes = 5
        with self.assertLogs(level='ERROR'):
            status = self.ready(bid)
        self.assertEqual(status['state'], 'failed')
        self.assertIn('용량 제한', status['error'])
        self.settings.batch_max_bytes = 1 << 40
        self.settings.batch_reserve_bytes = 1 << 62
        with self.assertLogs(level='ERROR'):
            status = self.ready(bid)
        self.assertIn('디스크 여유 공간', status['error'])
        self.settings.batch_reserve_bytes = 0
        with self.shrink_when_zipping(1), self.assertLogs(level='ERROR'):
            status = self.ready(bid)
        self.assertIn('ZIP 파일 용량 제한', status['error'])
        self.settings.batch_max_bytes = 1 << 40
        real_exit = zipfile.ZipFile.__exit__

        def shrink_after_close(archive, *args):
            result = real_exit(archive, *args)
            self.settings.batch_max_bytes = 1
            return result
        with patch.object(zipfile.ZipFile, '__exit__', shrink_after_close), self.assertLogs(level='ERROR'):
            status = self.ready(bid)
        self.assertIn('ZIP 파일 용량 제한', status['error'])
        self.settings.batch_max_bytes = 1 << 40

    def test_cancel_paths(self):
        """준비 중·대기 중·준비 완료(대여 있음/없음) 상태의 취소가 각각 cancelled 로 끝나고 폴더를 지운다."""
        bid, _ = self.batch(('a.mp4',))
        gate, entered = threading.Event(), threading.Event()
        original = self.manager._snapshot

        def blocked(task):
            entered.set()
            gate.wait(5)
            return original(task)
        with patch.object(self.manager, '_snapshot', side_effect=blocked):
            rid = self.start(bid).json()['id']
            entered.wait(5)
            self.assertEqual(self.manager.status(rid)['state'], 'preparing')
            self.assertEqual(self.client.post(f'/api/batch-downloads/{rid}/cancel', headers=self.headers).json()['state'], 'preparing')
            gate.set()
            self.manager.queue.join()
        self.assertEqual(self.manager.status(rid)['state'], 'cancelled')
        self.assertFalse((self.manager.root / rid).exists())
        # 대기 중 취소: 하나뿐인 작업 스레드를 다른 작업에 묶어 두고 뒤 요청을 취소한다.
        gate.clear()
        entered.clear()
        with patch.object(self.manager, '_build', side_effect=lambda task: gate.wait(5)):
            first = self.start(bid).json()['id']
            with self.manager.lock:
                self.manager.tasks[first]['state'] = 'ready'  # 진행 중 작업이 없는 것처럼 보여 두 번째 요청을 받게 한다
                self.manager.tasks[first]['expires'] = time.time() + 60
            second = self.start(bid).json()['id']
            self.assertEqual(self.manager.cancel(second)['state'], 'cancelled')
            gate.set()
            self.manager.queue.join()
        self.assertEqual(self.manager.status(second)['state'], 'cancelled')
        # 준비된(ready) 작업 취소: 전송 중(대여 있음)이면 파일을 반납 때 지우고, 아니면 바로 지운다.
        status = self.ready(bid)
        task, path = self.manager.acquire(status['id'])
        self.assertEqual(self.manager.cancel(status['id'])['state'], 'cancelled')
        self.assertTrue(path.is_file())
        self.manager.release(task, True)
        self.assertEqual(task['state'], 'cancelled')
        self.assertFalse(path.exists())
        status = self.ready(bid)
        self.manager.cancel(status['id'])
        self.assertFalse((self.manager.root / status['id']).exists())

    def test_acquire_release_and_expiry(self):
        """대여는 한 번에 하나(두 번째 409)이고, 전송 중에는 만료되지 않는다. ZIP 이 사라지면 404, 만료되면 폴더를 지운다."""
        bid, _ = self.batch(('a.mp4',))
        status = self.ready(bid)
        rid = status['id']
        task, path = self.manager.acquire(rid)
        with self.assertRaises(DomainError) as error:
            self.manager.acquire(rid)
        self.assertEqual(error.exception.status, 409)
        self.assertTrue(self.manager.status(rid)['downloading'])
        task['expires'] = 0
        self.manager.cleanup()
        self.assertEqual(task['state'], 'ready')  # 전송 중인 작업은 만료시키지 않는다
        self.manager.release(task, False)
        self.assertEqual(task['state'], 'cancelled')
        self.manager.release(task, True)  # 대여가 없으면 반납을 무시한다
        self.assertEqual(task['state'], 'cancelled')
        status = self.ready(bid)
        task = self.manager.tasks[status['id']]
        (task['_folder'] / 'download.zip').unlink()
        with self.assertRaises(DomainError) as error:
            self.manager.acquire(status['id'])
        self.assertEqual(error.exception.status, 404)
        task['expires'] = time.time() + 60
        self.manager.cleanup()
        self.assertEqual(task['state'], 'ready')
        task['expires'] = 0
        self.assertEqual(self.manager.status(status['id'])['state'], 'expired')
        self.assertFalse(task['_folder'].exists())
        with self.assertRaises(DomainError):
            self.manager.acquire(status['id'])

    def test_owned_folders_orphans_and_cleanup_errors(self):
        """표시 파일(.batch-export)이 있는 32자 16진수 폴더만 고아로 지운다. 소유 밖 경로 삭제는 ValueError, 정리 실패는 cleanup_error 로 남긴다."""
        root = self.manager.root
        keep = [root / ('a' * 32), root / 'not-ours', root / ('b' * 32 + 'x')]
        for folder in keep:
            folder.mkdir()
        (root / 'not-ours' / '.batch-export').touch()
        (root / ('b' * 32 + 'x') / '.batch-export').touch()
        orphan = root / ('c' * 32)
        orphan.mkdir()
        (orphan / '.batch-export').touch()
        (root / ('d' * 32)).write_bytes(b'file named like a task')
        self.manager._remove_orphans()
        self.assertFalse(orphan.exists())
        orphan.mkdir()
        (orphan / '.batch-export').touch()
        with patch.object(self.manager, '_delete_folder', side_effect=PermissionError), self.assertLogs(level='ERROR'):
            self.manager._remove_orphans()   # 잠긴 폴더가 있어도 서버 시작을 막지 않는다
        self.manager._remove_orphans()
        self.assertTrue(all(folder.exists() for folder in keep))
        for bad in (self.root / ('e' * 32), root / 'not-ours', root / '..' / ('f' * 32)):
            with self.assertRaises(ValueError):
                self.manager._delete_folder(bad)
        self.manager._delete_folder(root / ('9' * 32))  # 없는 폴더는 오류가 아니다
        task = {'_folder': self.root / 'outside'}
        with self.assertLogs(level='ERROR'):
            self.manager._cleanup_task(task)
        self.assertTrue(task['cleanup_error'])
        task['_folder'] = root / ('a' * 32)
        self.manager._cleanup_task(task)
        self.assertNotIn('cleanup_error', task)
        self.assertFalse((root / ('a' * 32)).exists())

    def test_run_loop_idle_stop_and_close(self):
        """작업 루프는 큐가 비면 cleanup 을 부르고 None·stopping 으로 끝난다."""
        manager = BatchDownloads(self.store, self.settings, self.app.state.worker)
        manager.close()
        self.assertFalse(manager.thread.is_alive())
        manager.stopping.clear()
        items = [queue.Empty(), None]

        class Script:
            def get(self, timeout):
                item = items.pop(0)
                if isinstance(item, Exception):
                    raise item
                return item
        manager.queue = Script()
        with patch.object(manager, 'cleanup') as cleanup:
            manager._run()
        cleanup.assert_called_once()
        manager.stopping.set()
        manager._run()  # stopping 이 켜져 있으면 큐를 읽지 않고 끝난다
        self.assertEqual(items, [])
        # close() 는 전송 중(대여 있음)인 폴더는 남기고 나머지를 지우며, 모든 작업에 취소 신호를 보낸다.
        manager = BatchDownloads(self.store, self.settings, self.app.state.worker)
        leased, free = [manager.root / uuid.uuid4().hex for _ in range(2)]
        for folder in (leased, free):
            folder.mkdir()
        manager.tasks = {'l': dict(_cancel=threading.Event(), _leases=1, _folder=leased),
                         'f': dict(_cancel=threading.Event(), _leases=0, _folder=free)}
        manager.close()
        self.assertTrue(leased.exists())
        self.assertFalse(free.exists())
        self.assertTrue(manager.tasks['l']['_cancel'].is_set())

    def test_stopping_and_leased_failure_paths_in_worker(self):
        """종료 중이거나 취소 신호가 있으면 _check 가 InterruptedError 를 낸다."""
        bid, _ = self.batch(('a.mp4',))
        task = dict(_cancel=threading.Event())
        self.manager.stopping.set()
        with self.assertRaises(InterruptedError):
            self.manager._check(task)
        self.manager.stopping.clear()
        task['_cancel'].set()
        with self.assertRaises(InterruptedError):
            self.manager._check(task)
        # 대여 중인 작업이 실패하면 전송 중인 파일을 위해 폴더를 남긴다.
        status = self.ready(bid)
        rid = status['id']
        task = self.manager.tasks[rid]
        task['_leases'] = 1
        self.manager.tasks[rid]['state'] = 'queued'
        with patch.object(self.manager, '_build', side_effect=DomainError('x')), self.assertLogs(level='ERROR'):
            self.manager.queue.put(rid)
            self.manager.queue.join()
        self.assertEqual(task['state'], 'failed')
        self.assertTrue(task['_folder'].exists())
        task['_leases'] = 0
        self.manager._cleanup_task(task)


class Mp4DownloadTests(AppCase):
    """MP4 일괄 다운로드. Worker.submit_render 를 behaviour 에 따라 완료·실패·경로 없음·큰 파일·빈 파일·예외로 흉내 낸다."""

    def setUp(self):
        super().setUp()
        self.app.state.ffmpeg = {'available': True}
        self.submitted = []
        self.behaviour = 'complete'

        def submit(rid, content, cancel, max_bytes, reserve):
            self.submitted.append((rid, content))
            if self.behaviour == 'raise':
                raise DomainError('worker unavailable', 503)
            folder = self.settings.outputs / rid
            folder.mkdir(parents=True, exist_ok=True)
            if self.behaviour == 'complete':
                (folder / 'subtitled.mp4').write_bytes(b'mp4' * 10)
                self.store.update_render(rid, 'completed', path=folder / 'subtitled.mp4')
            elif self.behaviour == 'failed':
                self.store.update_render(rid, 'failed', error='ffmpeg says no')
            elif self.behaviour == 'failed-silent':
                self.store.update_render(rid, 'failed')
            elif self.behaviour == 'no-path':
                self.store.update_render(rid, 'completed')
            elif self.behaviour == 'big':
                (folder / 'subtitled.mp4').write_bytes(os.urandom(256 * 1024))
                self.store.update_render(rid, 'completed', path=folder / 'subtitled.mp4')
            elif self.behaviour == 'empty':
                (folder / 'subtitled.mp4').write_bytes(b'')
                self.store.update_render(rid, 'completed', path=folder / 'subtitled.mp4')
        patcher = patch.object(self.app.state.worker, 'submit_render', side_effect=submit)
        patcher.start()
        self.addCleanup(patcher.stop)

    def cancel_while_rendering(self, bid):
        # 음성 인식이 길게 돌아 렌더가 아직 Worker 큐에 있을 때 일괄 MP4 를 취소하고 끝나기를 기다린다
        self.behaviour = 'pending'
        rid = self.start(bid, 'mp4').json()['id']
        deadline = time.time() + 5
        while self.manager.status(rid)['state'] != 'rendering' and time.time() < deadline:
            time.sleep(.02)
        self.manager.cancel(rid)
        self.manager.queue.join()
        return rid

    def test_render_reuse_and_zip_stored(self):
        """MP4 는 압축하지 않고(ZIP_STORED) 담고, 쓸 수 있는 완료 렌더는 재사용한다."""
        bid, ids = self.batch(('a.mp4', 'b.mp4'), complete=(0, 1))
        status = self.ready(bid, 'mp4')
        self.assertEqual((status['state'], status['render_completed'], status['reused']), ('ready', 2, 0), status)
        self.assertTrue(all(content.startswith(b'1\n') or b'-->' in content for _, content in self.submitted))
        task, path = self.manager.acquire(status['id'])
        with zipfile.ZipFile(path) as archive:
            self.assertTrue(all(i.compress_type == zipfile.ZIP_STORED for i in archive.infolist()))
        self.manager.release(task, True)
        # 완료된 결과 파일은 재사용하고, 사라진 결과는 다시 렌더한다.
        rows = self.sql("SELECT id,path FROM renders WHERE job_id=?", ids[0])
        Path(rows[0]['path']).unlink()
        status = self.ready(bid, 'mp4')
        self.assertEqual((status['state'], status['reused'], len(self.submitted)), ('ready', 1, 3), status)
        # 다른 요청이 진행 중인 렌더는 새로 만들지 않고 끝나기를 기다린다.
        self.sql("UPDATE renders SET state='rendering' WHERE job_id=? AND state='completed'", ids[1])
        threading.Timer(.4, lambda: self.sql("UPDATE renders SET state='completed' WHERE job_id=? AND state='rendering'", ids[1])).start()
        status = self.ready(bid, 'mp4')
        self.assertEqual((status['state'], status['reused']), ('ready', 2), status)

    def test_render_failures(self):
        """렌더 실패 문구·기본 문구·완료인데 파일 없음·빈 파일을 각각 실패로 보고한다."""
        bid, ids = self.batch(('a.mp4',))
        for behaviour, message in (('failed', 'ffmpeg says no'), ('failed-silent', 'MP4 생성에 실패'),
                                   ('no-path', '완료된 MP4 파일을 찾을 수 없습니다'),
                                   ('empty', '완료된 MP4 파일을 찾을 수 없습니다')):
            self.behaviour = behaviour
            self.sql("UPDATE renders SET state='failed'")
            with self.assertLogs(level='ERROR'):
                status = self.ready(bid, 'mp4')
            self.assertEqual(status['state'], 'failed', behaviour)
            self.assertIn(message, status['error'])
        self.behaviour = 'missing'
        self.sql("UPDATE renders SET state='failed'")
        real_submit = self.app.state.worker.submit_render.side_effect

        def missing(rid, *args):
            real_submit(rid, *args)
            self.store.update_render(rid, 'completed', path=self.root / 'gone.mp4')
        with patch.object(self.app.state.worker, 'submit_render', side_effect=missing), self.assertLogs(level='ERROR'):
            status = self.ready(bid, 'mp4')
        self.assertIn('완료된 MP4 파일을 찾을 수 없습니다', status['error'])
        # 경로 없음·빈 파일·없는 파일을 가리키는 완료 행은 재사용하지 않는다.
        self.sql("UPDATE renders SET state='failed'")
        empty = self.root / 'empty.mp4'
        empty.write_bytes(b'')
        for rid, path in (('1' * 32, None), ('2' * 32, str(empty)), ('3' * 32, str(self.root / 'gone.mp4'))):
            self.sql("INSERT INTO renders VALUES (?,?,0,'completed',?,NULL,?)", rid, ids[0], path, time.time())
        self.behaviour = 'complete'
        before = len(self.submitted)
        status = self.ready(bid, 'mp4')
        self.assertEqual((status['state'], status['reused'], len(self.submitted)), ('ready', 0, before + 1))

    def test_zip_growth_is_checked_while_streaming(self):
        """큰 MP4 를 ZIP 에 쓰는 도중 한도를 넘으면 그 자리에서 멈추고 폴더를 지운다."""
        bid, _ = self.batch(('a.mp4',))
        self.behaviour = 'big'
        with self.shrink_when_zipping(64 * 1024), self.assertLogs(level='ERROR'):
            status = self.ready(bid, 'mp4')
        self.assertEqual(status['state'], 'failed')
        self.assertIn('ZIP 파일 용량 제한', status['error'])
        self.assertLess(status['bytes'], 64 * 1024 + 1)
        self.assertFalse((self.manager.root / status['id']).exists())

    def test_failed_submission_never_leaves_a_queued_render(self):
        """렌더 제출이 실패하면 렌더 행을 queued 가 아니라 failed 로 남긴다(W6)."""
        bid, ids = self.batch(('a.mp4',))
        self.behaviour = 'raise'
        with self.assertLogs(level='ERROR'):
            status = self.ready(bid, 'mp4')
        self.assertEqual(status['state'], 'failed')
        states = [r['state'] for r in self.sql('SELECT state FROM renders WHERE job_id=?', ids[0])]
        self.assertEqual(states, ['failed'])
        # 제출 실패가 남긴 가짜 queued 렌더에 다음 요청이 매달리지 않는다(W6).
        self.behaviour = 'complete'
        status = self.ready(bid, 'mp4')
        self.assertEqual(status['state'], 'ready')

    def test_cancelled_mp4_zip_does_not_leave_a_reusable_render(self):
        """취소한 일괄 MP4 의 렌더가 Worker 큐에서 '대기'로 남으면 다음 일괄·단일 MP4 가 그 행을 재사용했고,
        차례가 오면 취소한 작업의 신호 때문에 사용자가 취소하지 않은 요청까지 '취소됨'으로 실패했다."""
        bid, ids = self.batch(('a.mp4',))
        self.cancel_while_rendering(bid)
        self.assertEqual([row['state'] for row in self.sql('SELECT state FROM renders WHERE job_id=?', ids[0])],
                         ['failed'])
        render, srt = self.store.create_render(ids[0], 0)
        self.assertIsNotNone(srt)   # 단일 MP4 는 새 렌더를 만든다(취소된 행을 재사용하지 않음)

    def test_render_cancel_and_size_limit(self):
        """렌더 대기 중 취소는 cancelled 로 끝나고, 결과가 크기 한도를 넘으면 실패다."""
        bid, ids = self.batch(('a.mp4',))
        rid = self.cancel_while_rendering(bid)
        self.assertEqual(self.manager.status(rid)['state'], 'cancelled')
        # 렌더 완료를 기다리는 동안에도 취소 신호를 확인한다.
        self.sql("UPDATE renders SET state='failed'")
        task = dict(_cancel=threading.Event(), _folder=self.root, reused=0, render_completed=0)
        (self.root / (ids[0] + '.caption')).write_bytes(b'1')
        file = dict(id=ids[0], revision=0)
        with patch.object(task['_cancel'], 'wait', return_value=True):
            with self.assertRaises(InterruptedError):
                self.manager._render(task, file)
        self.behaviour = 'complete'
        self.sql("UPDATE renders SET state='failed'")
        self.settings.batch_max_bytes = 31
        with self.assertLogs(level='ERROR'):
            status = self.ready(bid, 'mp4')
        self.assertIn('용량 제한', status['error'])


class AnalysisDownloadTests(AppCase):
    """목차(analysis) 일괄 다운로드: 제외 사유·manifest·스냅숏 검사. 목차 모델은 test_analysis.Model 대역이다."""

    analysis_factory = AnalysisModel

    def test_analysis_plan_reasons_snapshot_and_zip(self):
        """목차가 없거나 낡은 영상은 제외하고, ZIP 의 manifest.json 에 담긴 영상·제외 목록을 확인한다."""
        self.app.state.analyses.auto_enabled = False
        self.store.analysis_registration = None
        bid, ids = self.batch(('a.mp4', 'b.mp4', 'c.mp4'), complete=(0, 1, 2))
        self.generate(ids[0])
        self.generate(ids[1])
        # 문구만 고친 저장은 목차를 낡게 하지 않으므로, 줄 시각을 바꿔(구조 편집) 갱신 필요를 만든다.
        rows = self.store.result(ids[1])['segments']
        edits = [dict(id=row['id'], start=row['start'], end=row['end'], text=row['saved_text'], source_ids=[row['id']])
                 for row in rows]
        edits[0]['end'] = round(rows[0]['start'] + (rows[0]['end'] - rows[0]['start']) / 2, 3)
        self.store.save(ids[1], 0, [], edits)
        plan = self.plan(bid, 'analysis').json()
        self.assertEqual(plan['available'], 1)
        self.assertEqual(sorted(e['reason'] for e in plan['excluded']), ['목차 갱신 필요', '목차 준비 안 됨'])
        status = self.ready(bid, 'analysis', partial=True)
        self.assertEqual(status['state'], 'ready', status)
        task, path = self.manager.acquire(status['id'])
        with zipfile.ZipFile(path) as archive:
            manifest = json.loads(archive.read('manifest.json'))
        self.assertEqual(len(manifest['videos']), 1)
        self.assertEqual(len(manifest['excluded']), 2)
        self.manager.release(task, True)
        # 계획은 같아도 목차 결과 ID 가 바뀌면 스냅숏 단계에서 409 로 잡는다.
        status = self.ready(bid, 'analysis', partial=True)
        task = self.manager.tasks[status['id']]
        task['_folder'] = self.manager.root / uuid.uuid4().hex
        task['files'] = [dict(task['files'][0], analysis_id='other')]
        with self.assertRaises(DomainError) as error:
            self.manager._snapshot(task)
        self.assertEqual(error.exception.status, 409)
        self.manager._delete_folder(task['_folder'])


# ---------------------------------------------------------------- download routes
class DownloadRouteTests(AppCase):
    """GET /api/batch-downloads/{id}/file 스트리밍: 완료·끊김·취소·종료와 대여 반납(W7·W8)."""

    def stream(self, rid, request=None, during=None):
        """다운로드 엔드포인트를 직접 돌려 조각을 모으고 뒷정리(background)까지 실행한다. during 은 조각마다 부른다."""
        route = endpoint(self.app, '/api/batch-downloads/{download_id}/file')

        async def run():
            response = await route(rid, request or FakeRequest())
            chunks = []
            async for chunk in response.body_iterator:
                chunks.append(chunk)
                if during:
                    during()
            await response.background()
            return response, b''.join(chunks)
        return asyncio.run(run())

    def big_ready(self):
        """준비된 ZIP 에 3MiB 를 덧붙여 여러 조각으로 전송되게 한 작업을 만든다."""
        bid, _ = self.batch(('a.mp4',))
        status = self.ready(bid)
        task = self.manager.tasks[status['id']]
        path = task['_folder'] / 'download.zip'
        with path.open('ab') as handle:
            handle.write(os.urandom(3 * 1024 * 1024))  # 전송이 여러 조각으로 나뉘게 키운다
        return status['id'], task

    def test_complete_disconnect_cancel_shutdown(self):
        """끝까지 받으면 downloaded, 연결 끊김·취소 신호·서버 종료면 cancelled 이고 폴더를 지운다."""
        rid, task = self.big_ready()
        response, body = self.stream(rid)
        self.assertEqual(int(response.headers['content-length']), len(body))
        self.assertEqual(task['state'], 'downloaded')
        rid, task = self.big_ready()
        self.stream(rid, FakeRequest(disconnect_after=1))
        self.assertEqual(task['state'], 'cancelled')
        self.assertFalse(task['_folder'].exists())
        rid, task = self.big_ready()
        self.stream(rid, during=task['_cancel'].set)
        self.assertEqual(task['state'], 'cancelled')
        rid, task = self.big_ready()
        self.app.state.shutdown_requested.set()
        try:
            _, body = self.stream(rid)
        finally:
            self.app.state.shutdown_requested.clear()
        self.assertEqual((body, task['state']), (b'', 'cancelled'))

    def test_abandoned_stream_closes_file_before_cleanup(self):
        """멈춘 생성기를 닫은 뒤 정리해 대여를 반납하고 폴더를 지운다(W8)."""
        # 회귀 W8: ASGI 2.4 이전 서버는 전송을 취소한 뒤, 생성기가 ZIP 을 연 채 ``yield`` 에 멈춰 있을 때
        # 뒷정리(background)를 실행한다. 생성기를 먼저 닫아야 폴더를 지울 수 있다.
        rid, task = self.big_ready()
        route = endpoint(self.app, '/api/batch-downloads/{download_id}/file')

        async def run():
            response = await route(rid, FakeRequest())
            iterator = response.body_iterator.__aiter__()
            await iterator.__anext__()
            await response.background()
        asyncio.run(run())
        self.assertEqual((task['state'], task['_leases']), ('cancelled', 0))
        self.assertNotIn('cleanup_error', task)
        self.assertFalse(task['_folder'].exists())

    def test_lease_is_released_when_the_zip_disappears(self):
        """ZIP 크기 확인이 실패하면 대여를 반납하고 404 다(W7)."""
        rid, task = self.big_ready()
        real_stat = Path.stat

        def vanish(path, *args, **kwargs):
            if path.name == 'download.zip' and kwargs.get('follow_symlinks', True) and not args:
                raise FileNotFoundError(path)
            return real_stat(path, *args, **kwargs)
        with patch('backend.app.batch_download.Path.is_file', return_value=True), \
                patch.object(Path, 'stat', vanish):
            with self.assertRaises(DomainError) as error:
                self.stream(rid)
        self.assertEqual(error.exception.status, 404)
        self.assertEqual(task['_leases'], 0)
        self.assertNotIn(task['state'], ('ready',))

    def test_http_routes(self):
        """작업 공간 토큰 없음 403, 본문 형식 오류 422, 없는 다운로드 404, 취소는 cancelled 다."""
        bid, _ = self.batch(('a.mp4',))
        self.assertEqual(self.client.post(f'/api/batches/{bid}/downloads', json={}).status_code, 403)
        self.assertEqual(self.client.post(f'/api/batches/{bid}/downloads', headers=self.headers,
                                          json=dict(format='srt', plan_key='x')).status_code, 422)
        status = self.ready(bid)
        self.assertEqual(self.client.get('/api/batch-downloads/' + status['id']).json()['state'], 'ready')
        self.assertEqual(self.client.get('/api/batch-downloads/missing/file').status_code, 404)
        self.assertEqual(self.client.post(f'/api/batch-downloads/{status["id"]}/cancel', headers=self.headers).json()['state'], 'cancelled')


# ------------------------------------------------------------------------ reset
class ResetTests(AppCase):
    """ResetJobs: 작업 초기화 계획·거절 조건·소유 확인·격리 이동·중단 뒤 복구."""

    def assert_refused(self, bid, status=409):
        """초기화 계획(manifest)이 주어진 상태 코드로 거절되는지 확인한다."""
        with self.assertRaises(DomainError) as error:
            self.resetter.manifest(bid)
        self.assertEqual(error.exception.status, status)

    def test_reset_releases_waveform_first_and_retries_locked_move(self):
        """작업 중단: 파형 추출이 영상을 연 채면 Windows 가 폴더를 못 옮겨(WinError 5) 첫 시도가 실패했다.
        옮기기 전에 파형 추출을 멈추게 하고, 잠깐의 거부(PermissionError)는 다시 시도해 한 번에 끝난다."""
        bid, ids = self.stopped()
        order = []
        self.assertIs(self.resetter.waveforms, self.app.state.waveforms)
        self.resetter.waveforms = SimpleNamespace(release=lambda paths: order.append(('release', list(paths))))
        original = Path.rename
        locked = []

        def rename(path, target):
            order.append(('rename', path))
            if not locked and path.parent.name == bid:   # 첫 업로드 폴더 이동만 한 번 거부
                locked.append(path)
                raise PermissionError(5, '액세스가 거부되었습니다')
            return original(path, target)

        with patch.object(Path, 'rename', rename), patch('backend.app.reset_jobs.time.sleep') as sleep:
            self.assertEqual(self.reset(bid).status_code, 200)
        self.assertEqual(order[0][0], 'release')
        self.assertTrue(any(str(self.settings.uploads) in path for path in order[0][1]))
        self.assertEqual(len(locked), 1)
        self.assertEqual(sum(step == ('rename', locked[0]) for step in order), 2)   # 거부 뒤 다시 시도
        sleep.assert_called()
        self.assertEqual(self.client.get(f'/api/batches/{bid}').status_code, 404)

    def test_reset_gives_up_after_repeated_locked_moves(self):
        """계속 거부되면 MOVE_ATTEMPTS 번 시도한 뒤 기존처럼 reset_failed(503)로 남기고, 다음 재시도에서 끝낸다."""
        bid, ids = self.stopped()
        original = Path.rename

        def always_locked(path, target):
            if path.parent.name == bid:
                raise PermissionError(5, '액세스가 거부되었습니다')
            return original(path, target)

        with patch.object(Path, 'rename', always_locked), patch('backend.app.reset_jobs.time.sleep'):
            self.assertEqual(self.reset(bid).status_code, 503)
        self.assertEqual(self.store.batch(bid)['state'], 'reset_failed')
        self.assertEqual(self.reset(bid).status_code, 200)

    def test_full_reset_removes_owned_data_only(self):
        """소유한 업로드·체크포인트·DB 행만 지우고 남의 파일·다른 묶음은 남긴다. 낡은 plan_key 는 409 다."""
        bid, ids = self.stopped()
        other, other_ids = self.stopped()
        stray = self.settings.uploads / bid / 'stray.txt'
        stray.write_bytes(b'not ours')
        checkpoint = self.settings.data / 'checkpoints' / ids[0]
        checkpoint.mkdir(parents=True)
        (checkpoint / 'state.json').write_bytes(b'{}')
        plan = self.client.get(f'/api/batches/{bid}/reset-plan').json()
        self.assertEqual((plan['reset_complete'], plan['retry'], plan['names']), (False, False, ['a.mp4', 'b.mp4']))
        self.assertEqual(self.reset(bid, '0' * 64).status_code, 409)
        response = self.reset(bid, plan['plan_key'])
        self.assertEqual(response.json(), dict(reset_complete=True, batch_id=bid))
        self.assertFalse((self.settings.uploads / bid / ids[0]).exists())
        self.assertFalse(checkpoint.exists())
        self.assertTrue(stray.is_file())
        self.assertEqual(self.sql('SELECT * FROM jobs WHERE batch_id=?', bid), [])
        self.assertEqual(self.client.get('/api/batches/' + bid).status_code, 404)
        self.assertEqual(len(self.sql('SELECT * FROM jobs WHERE batch_id=?', other)), 2)
        self.assertTrue(Path(self.store.job(other_ids[0])['path']).is_file())
        # 끝난 초기화를 다시 보내도 안전하고, 계획은 완료로 보인다.
        self.assertEqual(self.reset(bid, plan['plan_key']).json()['reset_complete'], True)
        plan = self.client.get(f'/api/batches/{bid}/reset-plan').json()
        self.assertEqual((plan['reset_complete'], plan['retry']), (True, False))
        self.assertEqual(list(self.resetter.trash.iterdir()), [])

    def test_every_batch_and_job_state(self):
        """일시중지된 묶음만 초기화한다. 처리 중·대기 영상이 있으면 거절하고, 끝났거나 멈춘 영상만 있으면 허용한다."""
        done, _ = self.batch(('a.mp4',))
        self.assert_refused(done)  # 끝난(completed) 묶음
        draft, _ = self.batch(('a.mp4',), complete=None)
        self.assert_refused(draft)
        bid, ids = self.stopped()
        running, _ = self.batch(('a.mp4', 'b.mp4'), complete=(0,))
        self.assert_refused(running)
        self.sql("UPDATE batches SET state='stop_requested' WHERE id=?", running)
        self.assert_refused(running)
        for state in ('queued', 'processing', 'stop_requested'):
            self.sql('UPDATE jobs SET state=? WHERE id=?', state, ids[1])
            self.assert_refused(bid)
        for state in ('failed', 'stopped', 'waiting', 'completed'):
            self.sql('UPDATE jobs SET state=? WHERE id=?', state, ids[1])
            self.resetter.manifest(bid)
        self.assert_refused('missing', 404)

    def test_active_derived_work_blocks_reset(self):
        """진행 중 렌더·목차·요약과 소유 밖 렌더 경로·잘못된 렌더 ID 는 거절하고, 시작 전 대기 요청은 막지 않는다."""
        bid, ids = self.stopped()
        self.sql("INSERT INTO renders(id,job_id,revision,state,created) VALUES (?,?,0,'rendering',0)", 'e' * 32, ids[0])
        self.assert_refused(bid)
        self.sql("UPDATE renders SET state='failed',path=? WHERE id=?", str(self.root / 'elsewhere.mp4'), 'e' * 32)
        self.assert_refused(bid)  # 앱 출력 폴더 밖을 가리키는 렌더 경로
        self.sql("UPDATE renders SET path=NULL WHERE id=?", 'e' * 32)
        self.resetter.manifest(bid)
        self.sql("UPDATE renders SET path=? WHERE id=?", str(self.settings.outputs / ('e' * 32) / 'subtitled.mp4'), 'e' * 32)
        self.resetter.manifest(bid)
        self.sql("UPDATE renders SET id='bad-render' WHERE id=?", 'e' * 32)
        self.assert_refused(bid)
        self.sql("DELETE FROM renders")
        self.insert_run('analysis_runs', ids[0], 'running')
        self.assert_refused(bid)
        self.sql("UPDATE analysis_runs SET state='completed'")
        self.insert_run('summary_runs', ids[0], 'running')
        self.assert_refused(bid)
        # 일시중지가 남긴 시작 전 대기 요청은 초기화를 막지 않는다.
        for state in ('pending', 'queued'):
            self.sql('UPDATE summary_runs SET state=?', state)
            self.resetter.manifest(bid)
        self.sql("UPDATE analysis_runs SET state='queued'")
        self.resetter.manifest(bid)

    def test_paused_batch_with_waiting_derived_work_resets(self):
        """일시중지 뒤 대기(pending·queued) 목차·요약이 남은 묶음도 초기화되고, 커밋 때 먼저 취소된다."""
        bid, ids = self.stopped()
        self.insert_run('analysis_runs', ids[0], 'queued', rid='a')
        self.insert_run('summary_runs', ids[0], 'pending', rid='s')
        self.begin(bid)
        states = [row['state'] for row in self.sql("SELECT state FROM analysis_runs WHERE id='a' "
                                                   "UNION ALL SELECT state FROM summary_runs WHERE id='s'")]
        self.assertEqual(states, ['cancelled', 'cancelled'])
        bid, ids = self.stopped()
        self.insert_run('summary_runs', ids[0], 'pending', rid='s2')
        self.assertEqual(self.reset(bid).status_code, 200)
        self.assertEqual(self.sql("SELECT 1 FROM summary_runs WHERE id='s2'"), [])

    def test_upload_ownership_rules(self):
        """앱이 만든 업로드 폴더 구조(<묶음>/<영상>/<이름>)와 맞지 않는 경로·모르는 파일·겹친 소유·영상 아닌 확장자·
        안전하지 않은 ID 는 거절한다."""
        bid, ids = self.stopped(legacy=True)
        self.assert_refused(bid)  # 옛 평면 업로드(uploads/<작업 ID>.mp4)는 2026-11-02 부터 소유로 보지 않는다
        bid, ids = self.stopped()
        # 이미 사라진 업로드 폴더는 옮길 것이 없을 뿐 초기화는 진행한다.
        missing = Path(self.store.job(ids[1])['path']).parent
        (missing / 'b.mp4').unlink()
        missing.rmdir()
        self.assertEqual(self.reset(bid).status_code, 200)
        bid, ids = self.stopped()
        job = self.store.job(ids[0])
        self.sql('UPDATE jobs SET path=? WHERE id=?', str(self.root / 'outside.mp4'), ids[0])
        self.assert_refused(bid)
        self.sql('UPDATE jobs SET path=? WHERE id=?', job['path'], ids[0])
        extra = Path(job['path']).parent / 'extra.txt'
        extra.write_bytes(b'unknown')
        self.assert_refused(bid)
        extra.unlink()
        # 다른 영상이 이 영상 폴더 안을 가리키면 소유가 겹쳐 거절한다.
        self.sql('UPDATE jobs SET path=? WHERE id=?', job['path'], ids[1])
        self.assert_refused(bid)
        bid, ids = self.stopped(names=('a.txt', 'b.mp4'))
        self.assert_refused(bid)  # 영상 확장자가 아니다
        bid, ids = self.stopped()
        bad = self.settings.uploads / bid / 'bad id' / 'b.mp4'
        self.sql("UPDATE jobs SET id='bad id', path=? WHERE id=?", str(bad), ids[1])
        self.assert_refused(bid)
        weird = 'bad.batch'
        bid, ids = self.stopped()
        with self.store.connection() as db:
            db.execute('PRAGMA foreign_keys=OFF')
            db.execute('UPDATE batches SET id=? WHERE id=?', (weird, bid))
            db.execute('UPDATE jobs SET batch_id=? WHERE batch_id=?', (weird, bid))
        self.assert_refused(weird)

    def test_link_and_hardlink_refusals(self):
        """하드 링크·정션·심볼릭 링크와 소유 루트 밖 경로를 거절한다. 링크를 따라가지 않는다."""
        bid, ids = self.stopped()
        folder = Path(self.store.job(ids[0])['path']).parent
        os.link(folder / 'a.mp4', self.root / 'hard.mp4')
        self.assert_refused(bid)
        (self.root / 'hard.mp4').unlink()
        target = self.root / 'target'
        target.mkdir()
        junction(target, folder / 'inner')
        self.assert_refused(bid)  # 모르는 항목이 있다(직접 검사하면 링크로도 거절)
        with self.assertRaises(DomainError):
            self.resetter.validate_path(folder)
        (folder / 'inner').rmdir()
        with patch.object(Path, 'is_junction', autospec=True,
                          side_effect=lambda p: p == self.settings.uploads / bid):
            with self.assertRaises(DomainError) as error:
                self.resetter.validate_path(folder)
        self.assertIn('정션', str(error.exception))
        with patch.object(Path, 'is_symlink', autospec=True, side_effect=lambda p: p == folder):
            with self.assertRaises(DomainError) as error:
                self.resetter.validate_path(folder)
        self.assertIn('심볼릭', str(error.exception))
        with patch.object(Path, 'is_symlink', autospec=True, side_effect=lambda p: p.name == 'a.mp4'):
            with self.assertRaises(DomainError) as error:
                self.resetter.validate_path(folder)
        self.assertIn('소유 폴더 안의 링크', str(error.exception))
        for path in (self.settings.uploads, self.root / 'x', self.settings.data / 'other'):
            with self.assertRaises(DomainError):
                self.resetter.validate_path(path)
        moved = self.root / 'moved'
        moved.mkdir()
        junction(moved, self.settings.outputs / 'linked')
        with self.assertRaises(DomainError):
            self.resetter.validate_path(self.settings.outputs / 'linked' / 'x')
        self.assertEqual(self.resetter.validate_path(self.settings.outputs / 'none'),
                         (self.settings.outputs / 'none').absolute())

    def test_zip_tasks_and_without_download_manager(self):
        """같은 묶음의 전송 중·만드는 중·소유 밖 폴더·잘못된 ID 의 ZIP 작업은 거절하고, 끝난 작업은 함께 지운다.
        일괄 다운로드 관리자가 없는 ResetJobs 도 초기화한다."""
        bid, ids = self.stopped()
        rid = uuid.uuid4().hex
        folder = self.settings.outputs / 'batch_downloads' / rid
        folder.mkdir()
        (folder / 'download.zip').write_bytes(b'zip')
        task = dict(batch_id=bid, _leases=1, state='ready', _folder=folder)
        self.manager.tasks.update({rid: task, 'other': dict(batch_id='x', _leases=1, state='queued')})
        self.assert_refused(bid)
        task.update(_leases=0, state='zipping')
        self.assert_refused(bid)
        task.update(state='ready', _folder=self.root / 'elsewhere')
        self.assert_refused(bid)
        self.manager.tasks['not-hex'] = dict(batch_id=bid, _leases=0, state='failed', _folder=folder)
        self.assert_refused(bid)
        del self.manager.tasks['not-hex']
        task['_folder'] = folder
        self.assertEqual(self.reset(bid).status_code, 200)
        self.assertNotIn(rid, self.manager.tasks)
        self.assertIn('other', self.manager.tasks)
        self.assertFalse(folder.exists())
        del self.manager.tasks['other']
        plain = ResetJobs(self.store, self.settings)
        bid, ids = self.stopped()
        data = plain.manifest(bid)
        self.assertEqual(plain.reset(bid, data['plan_key'])['reset_complete'], True)

    def test_store_without_optional_tables(self):
        """목차·요약·렌더 표가 없는 DB 에서도 초기화한다."""
        store = Store(self.root / 'plain.sqlite3')
        settings = Settings(root=self.root / 'plain')
        settings.uploads.mkdir(parents=True)
        storage = UploadStorage(settings.uploads, 'b' * 32)
        path = storage.create('j1', 'a.mp4')
        path.write_bytes(b'v')
        store.register([dict(id='j1', name='a.mp4', relative_path='a.mp4', path=path, digest='a' * 64, duration=2)],
                       new_batch_id='b' * 32)
        store.start('b' * 32, 'turbo')
        store.request_stop('b' * 32)
        resetter = ResetJobs(store, settings)
        data = resetter.manifest('b' * 32)
        self.assertEqual(resetter.reset('b' * 32, data['plan_key'])['reset_complete'], True)
        self.assertFalse(path.exists())

    def test_state_changes_between_plan_and_commit(self):
        """계획 뒤 묶음 상태가 바뀌거나 진행 중 작업이 생기면 커밋에서 거절하고 초기화 의도를 남기지 않는다."""
        bid, ids = self.stopped()
        data = self.resetter.manifest(bid)
        with patch.object(self.resetter, 'manifest', return_value=dict(data)):
            self.sql("UPDATE batches SET state='running' WHERE id=?", bid)
            with self.assertRaises(DomainError):
                self.resetter.reset(bid, data['plan_key'])
            self.sql("UPDATE batches SET state='stopped' WHERE id=?", bid)
        # 계획 뒤에 생긴 진행 중 목차·요약은 커밋 트랜잭션 안에서 다시 확인해 409 로 막는다.
        for table, state in (('analysis_runs', 'running'), ('summary_runs', 'running')):
            self.insert_run(table, ids[0], state)
            with patch.object(self.resetter, 'manifest', return_value=dict(data)):
                with self.assertRaises(DomainError) as error:
                    self.resetter.reset(bid, data['plan_key'])
            self.assertEqual(error.exception.status, 409)
            self.sql(f"DELETE FROM {table} WHERE id='w'")
        self.assertIsNone(self.resetter.intent(bid))

    def begin(self, bid):
        """초기화 의도(reset_intents)만 커밋하고 파일을 옮기기 전에 멈춘다(finish 를 막는다). 중단된 초기화를 만든다."""
        data = self.resetter.manifest(bid)
        with patch.object(self.resetter, 'finish', return_value=None):
            self.resetter.reset(bid, data['plan_key'])
        intent = self.resetter.intent(bid)
        self.assertEqual((intent['state'], self.store.batch(bid)['state']), ('moving', 'resetting'))
        return data['plan_key'], json.loads(intent['content'])

    def test_interrupted_reset_retries_and_recovers(self):
        """중단된 초기화는 retry 로 보이고, 격리 위치 충돌이면 원본을 지키며 reset_failed 다. recover 가 끝까지 마친다."""
        bid, ids = self.stopped()
        key, data = self.begin(bid)
        plan = self.resetter.plan(bid)
        self.assertEqual((plan['retry'], plan['reset_complete']), (True, False))
        trash = self.resetter.trash / data['trash_id']
        index = next(i for i, e in enumerate(data['entries']) if Path(e['path']).exists())
        (trash / str(index)).mkdir(parents=True)  # 격리 위치에 이미 무언가 있다(충돌)
        with self.assertRaises(DomainError) as error:
            self.resetter.reset(bid, key)
        self.assertEqual(error.exception.status, 503)
        self.assertEqual(self.store.batch(bid)['state'], 'reset_failed')
        self.assertIsNotNone(self.resetter.intent(bid)['error'])
        self.assertTrue(Path(data['entries'][index]['path']).exists())  # 원본은 그대로다
        with self.assertRaises(DomainError):
            self.resetter.reset(bid, '0' * 64)
        (trash / str(index)).rmdir()
        # 대상이 사라진 정션이 격리 위치에 있어도 충돌로 본다(exists() 는 False 다).
        gone = self.root / 'gone'
        gone.mkdir()
        junction(gone, trash / str(index))
        gone.rmdir()
        self.assertFalse((trash / str(index)).exists())
        with self.assertRaises(DomainError):
            self.resetter.reset(bid, key)
        self.assertTrue(Path(data['entries'][index]['path']).exists())
        (trash / str(index)).rmdir()
        self.resetter.recover()
        self.assertEqual(self.resetter.intent(bid)['state'], 'done')
        self.assertFalse(trash.exists())
        self.resetter.recover()  # 남은 초기화가 없으면 아무것도 하지 않는다
        self.assertEqual(self.resetter.finish(bid), dict(reset_complete=True, batch_id=bid))

    def test_recover_keeps_failed_reset_visible(self):
        """recover 중 검증이 실패하면 묶음을 reset_failed 로 남겨 화면에 보이게 한다."""
        bid, _ = self.stopped()
        self.begin(bid)
        with patch.object(self.resetter, 'validate_path', side_effect=DomainError('link', 409)):
            self.resetter.recover()
        self.assertEqual(self.store.batch(bid)['state'], 'reset_failed')

    def test_purging_stage_resume_and_quarantine_safety(self):
        """비우기(purging) 단계에서 격리 폴더 안 정션·바꿔치기된 격리 폴더를 따라가지 않고 멈춘다. 다시 보내면 끝난다."""
        bid, ids = self.stopped()
        key, data = self.begin(bid)
        trash = self.resetter.trash / data['trash_id']
        trash.mkdir(parents=True)
        target = self.root / 'protected'
        target.mkdir()
        (target / 'keep.txt').write_bytes(b'keep')
        junction(target, trash / 'zz-link')
        with self.assertRaises(DomainError):
            self.resetter.finish(bid)
        self.assertEqual(self.resetter.intent(bid)['state'], 'purging')
        self.assertTrue((target / 'keep.txt').is_file())  # 격리 폴더 안의 정션을 따라가 지우지 않는다
        (trash / 'zz-link').rmdir()
        import backend.app.reset_jobs as reset_module
        fake = self.root / 'elsewhere' / data['trash_id']
        fake.mkdir(parents=True)
        with patch.object(reset_module, 'safe_directory', side_effect=lambda root, ident: fake if root == self.resetter.trash else root / ident):
            with self.assertRaises(DomainError):
                self.resetter.finish(bid)
        self.assertTrue(fake.exists())
        link = self.resetter.trash / 'linked'
        junction(self.root / 'elsewhere', link)
        with patch.object(reset_module, 'safe_directory', side_effect=lambda root, ident: link if root == self.resetter.trash else root / ident):
            with self.assertRaises(DomainError):
                self.resetter.finish(bid)
        link.rmdir()
        self.assertTrue((self.root / 'elsewhere').exists())
        self.assertEqual(self.resetter.reset(bid, key)['reset_complete'], True)
        self.assertFalse(trash.exists())


class ResetWithDerivedDataTests(AppCase):
    """목차 결과가 있는 묶음의 초기화."""

    analysis_factory = AnalysisModel

    def test_reset_deletes_completed_analysis_rows(self):
        """완료된 목차 실행·요청 행도 함께 지운다."""
        bid, ids = self.stopped()
        self.generate(ids[0])
        response = self.reset(bid)
        self.assertEqual(response.status_code, 200, response.text)
        for table in ('analysis_runs', 'analysis_requests'):
            self.assertEqual(self.sql(f'SELECT * FROM {table} WHERE job_id=?', ids[0]), [])


# -------------------------------------------------------------- real upload route
def synthetic_video(folder):
    """FFmpeg 로 1초짜리 64x48 시험 영상(소리 포함)을 만들고 바이트를 돌려준다."""
    import subprocess
    path = folder / 'clip.mp4'
    subprocess.run([FFMPEG, '-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i', 'testsrc=size=64x48:rate=5',
                    '-f', 'lavfi', '-i', 'sine=frequency=440', '-t', '1', '-pix_fmt', 'yuv420p', '-shortest',
                    str(path)], check=True, timeout=60)
    return path.read_bytes()


@unittest.skipUnless(FFMPEG and Path(FFMPEG).is_file(), 'SUBTITLE_FFMPEG not configured')
class UploadRouteTests(AppCase):
    """실제 POST /api/uploads 경로(SUBTITLE_FFMPEG 가 있을 때만)."""

    def post(self, files, **data):
        """files 를 multipart 로 올린다."""
        return self.client.post('/api/uploads', headers=self.headers, files=[('files', f) for f in files], data=data)

    def test_one_bad_name_never_discards_the_good_upload(self):
        """이름이 너무 긴 파일 하나만 거절하고 정상 파일은 등록한다(W4)."""
        video = synthetic_video(self.root)
        long = '가' * 300 + '.mp4'
        response = self.post([('good.mp4', video, 'video/mp4'), (long, video, 'video/mp4')],
                             relative_paths=json.dumps(['d/good.mp4', 'd/' + long]))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['accepted'], 1)
        self.assertEqual(len(response.json()['rejected']), 1)
        job = response.json()['batch']['jobs'][0]
        self.assertTrue(Path(self.store.job(job['id'])['path']).is_file())

    def test_zero_byte_traversal_and_limits(self):
        """빈 파일·상위 경로(..) 파일은 거절하고 저장 파일을 남기지 않는다. 요청 크기 한도를 넘으면 413 이다."""
        response = self.post([('empty.mp4', b'', 'video/mp4'), ('x.mp4', b'1', 'video/mp4')],
                             relative_paths=json.dumps(['empty.mp4', '../x.mp4']))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['accepted'], 0)
        self.assertEqual(len(response.json()['rejected']), 2)
        self.assertEqual([p for p in self.settings.uploads.rglob('*') if p.is_file()], [])
        self.settings.upload_max_bytes = 10
        response = self.post([('big.mp4', b'x' * 1000, 'video/mp4')])
        self.assertEqual(response.status_code, 413)
        self.settings.upload_max_bytes = 1 << 30
        guard = next(m for m in self.app.user_middleware if m.cls is UploadGuard)
        self.assertIsNotNone(guard)


if __name__ == '__main__':
    unittest.main()
