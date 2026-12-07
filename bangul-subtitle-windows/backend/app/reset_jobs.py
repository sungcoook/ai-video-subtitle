"""
reset_jobs.py - 작업 묶음 하나를 영상·자막·체크포인트·렌더·ZIP 까지 통째로 지우는 초기화와 영구 삭제.

전체 흐름에서의 위치:
  화면 "작업 초기화"(일시중지된 묶음) → GET 계획(plan) → 삭제 대상 안내와 plan_key 표시
  → 사용자가 확인 → POST 초기화(reset, plan_key) → finish() → 묶음이 목록에서 사라진다.
  화면 기록 관리의 "영구 삭제"(휴지통의 묶음, 상태 무관) → POST /api/history {action: 'purge'} → purge()
  → 같은 manifest·상태 기계로 지운다(trashed=True: stopped 대신 '휴지통에 있음'을 확인한다).
  서버가 시작될 때 main 의 lifespan 이 recover() 로 중단된 초기화를 먼저 마무리한다.

삭제 대상(manifest 가 고른다): 앱이 소유했다고 확인된 경로만
  - uploads/<묶음 ID>/<작업 ID>/
  - data/checkpoints/<작업 ID>/, outputs/<렌더 ID>/, outputs/batch_downloads/<ZIP 작업 ID>/
  - outputs/model_metadata/<ID>.json, outputs/segmentation_metadata/<ID>.json
  - DB: 묶음의 jobs·segments·revisions·renders·inference_checkpoints·recognition_originals·job_stage_times, batches 행
        (jobs 를 참조하면서 ON DELETE CASCADE 로 선언된 표의 행은 jobs 삭제 때 SQLite 가 함께 지운다.
         Store 연결은 PRAGMA foreign_keys=ON 이다.)
  API 는 임의 경로를 받지 않는다. 경로는 모두 DB 기록과 정해진 폴더 구조에서 만든다.
  지우지 않는 것: 다른 묶음, 모델 가중치, 용어 사전, 사용자의 PC 에 있는 원본 영상(앱은 업로드 사본만 가진다).

초기화 기록(reset_intents 행)의 상태 기계 — 전원이 꺼져도 같은 자리에서 이어 간다:

  (없음) ──reset()──▶ moving ──파일 격리──▶ deleting ──DB 삭제──▶ purging ──격리 폴더 삭제·batches 삭제──▶ done
                      │  (같은 트랜잭션에서 batches.state='resetting')
                      └─ 어느 단계에서든 실패 → batches.state='reset_failed', reset_intents.error 기록(상태는 그대로)

  1. reset(): manifest(지문 포함)를 다시 만들어 plan_key 를 비교한다. 같으면 _start() 가 BEGIN IMMEDIATE 안에서
     묶음이 아직 stopped 인지·실행 중인 생성 작업이 없는지 재확인하고, 시작 전 목차·요약·문제 요청을
     취소한 뒤 intent(moving)를 기록한다.
  2. moving: 대상마다 data/reset_trash/<trash_id>/<번호> 로 rename(같은 디스크 안 이동이라 원자적).
     이미 옮겨진 항목(원본 없음)은 건너뛰므로 다시 실행해도 안전하다.
  3. deleting: 한 트랜잭션에서 DB 행을 지우고 purging 으로 바꾼다. recognition_originals 의 삭제 금지
     트리거는 reset_intents.state='deleting' 인 묶음만 예외로 둔다(store 스키마).
     'deleting' 은 그 트랜잭션 안에서만 보이는 값이라, 커밋된 행에는 moving·purging·done 만 남는다.
  4. purging: 격리 폴더가 reset_trash 바로 아래이고 링크가 없는지 확인한 뒤 재귀 삭제한다.
     그다음 batches 행을 지우고 done 으로 바꾼다. 빈 uploads/<묶음 ID> 폴더만 마지막에 지운다.
  - 실패하면 intent 와 manifest 가 남아 있으므로 같은 계획으로 reset() 을 다시 부르거나,
    서버 재시작 때 recover() 가 finish() 를 다시 부른다.
  - done 이 된 reset_intents 행은 지우지 않는다. 같은 묶음 ID 로 다시 묻는 요청에 '초기화 완료'라고 답한다.

reset_intents 열: batch_id(기본 키), state(위 상태), content(manifest 의 정규 JSON + trash_id), error(재시도 안내 문구 또는 NULL)

주요 공개 함수(모두 ResetJobs 의 메서드):
  plan(batch_id)              GET  /api/batches/{id}/reset-plan  확인 창에 보일 계획
  reset(batch_id, plan_key)   POST /api/batches/{id}/reset       초기화 시작·재시도
  purge(batch_ids, ...)       POST /api/history {action: 'purge'} 휴지통 묶음 영구 삭제
  recover()                   서버 시작 때 끝나지 않은 초기화 이어 가기
  manifest / validate_path    삭제 대상 목록, 경로 소유 확인

의존(import): diagnostics.describe(로그용 실패 요약), errors.DomainError,
      file_safety(is_link·safe_directory·SAFE_IDENTIFIER·UUID_HEX_NAME), json_text.canonical_json,
      upload_storage.validate_upload_name, history(ensure_batch_visible·validate_batch_ids·History.busy),
      output_stage(QUESTION_LEVEL·SUBTITLES_LEVEL·cancel_unstarted), states(BUSY_JOB_STATES·BUSY_RENDER_STATES),
      store_schema.table_names, media_probe.MIME_BY_SUFFIX, subtitle_import.SUBTITLE_SUFFIXES
  객체로 받아 쓰는 것(import 하지 않음): Store(DB 연결), Settings(경로), batch_download.BatchDownloads(공개 메서드),
      waveforms 의 파형 서비스(release). 뒤의 둘은 main 이 생성 뒤 속성으로 연결한다.
  이 파일을 쓰는 모듈: main(lifespan 에서 생성·recover, app.state.resetter), upload_routes(reset-plan·reset),
      history(purge 라우트). 두 라우트 모듈은 import 하지 않고 app.state.resetter 를 쓴다.
"""
# 표준 라이브러리: plan_key 해시(SHA256), reset_intents.content 읽기, 로그, 폴더 순회, 격리 폴더 재귀 삭제,
# 이동 재시도 대기, 격리 폴더 이름(uuid4 hex), 경로 처리
import hashlib
import json
import logging
import os
import shutil
import time
import uuid
from pathlib import Path

from .diagnostics import describe                       # 예외 종류와 호출 위치만 남기는 로그용 요약
from .errors import DomainError                         # 화면용 오류(상태 코드 포함)
# 폴더 이름으로 안전한 ID·uuid4 hex 정규식, 링크·정션 판정, 링크를 거치지 않는 하위 폴더 경로 만들기
from .file_safety import SAFE_IDENTIFIER, UUID_HEX_NAME, is_link, safe_directory
from .history import History, ensure_batch_visible, validate_batch_ids   # 휴지통 검사, ID 목록 검사, busy 계산
from .json_text import canonical_json                   # 키 정렬된 JSON(같은 계획이면 같은 문자열 → 같은 해시)
from .media_probe import MIME_BY_SUFFIX                 # 등록 가능한 영상·음성 확장자
from .subtitle_import import SUBTITLE_SUFFIXES          # 등록 가능한 자막 파일 확장자
from .output_stage import QUESTION_LEVEL, SUBTITLES_LEVEL, cancel_unstarted   # 시작 전 목차·요약·문제 요청 취소
from .states import BUSY_JOB_STATES, BUSY_RENDER_STATES  # 초기화를 막는 영상·렌더 상태
from .store_schema import table_names                   # 목차·요약·문제 표가 있는지 확인
from .upload_storage import validate_upload_name        # 저장된 업로드 이름이 규칙을 지키는지 재확인

# 이름은 VIDEO 지만 음성 파일(.mp3 등)과 자막 파일(.srt 등)도 들어 있다.
# 미디어 확장자의 단일 출처는 media_probe.MIME_BY_SUFFIX, 자막은 subtitle_import.SUBTITLE_SUFFIXES 다.
VIDEO_SUFFIXES = (*MIME_BY_SUFFIX, *sorted(SUBTITLE_SUFFIXES))   # 등록을 받는 영상·음성·자막 확장자
# job_id 열로 영상에 딸린 표. _delete_rows 가 이 순서로 지운 뒤 jobs 를 지운다.
# 여기 있는 표는 jobs 를 참조하므로(예: inference_checkpoints, renders 는 CASCADE 없는 참조) jobs 보다 먼저 지워야 한다.
DB_TABLES_BY_JOB = ('inference_checkpoints', 'revisions', 'segments', 'renders', 'recognition_originals',
                    'job_stage_times')
# 확인 창 경고 문구. PLAN_WARNING 은 처음 초기화할 때, RETRY_WARNING 은 이미 시작된 초기화를 다시 시도할 때 보인다.
# RETRY_MESSAGE 는 실패했을 때 reset_intents.error 에 적는 안내다.
PLAN_WARNING = '현재 작업의 영상·부분/완료 자막·수정본·MP4·ZIP·체크포인트·작업 기록이 영구 삭제됩니다. 다른 작업·모델·공용 사전·백업·PC 원본은 대상이 아닙니다. 복구할 수 없습니다.'
RETRY_WARNING = '현재 작업의 영상·부분/완료 자막·수정본·MP4·ZIP·체크포인트·작업 기록이 영구 삭제됩니다. 복구할 수 없습니다.'
RETRY_MESSAGE = '작업 초기화를 완료하지 못했습니다. 디스크·권한 확인 후 같은 작업 초기화를 재시도해주세요.'
# Windows 는 다른 요청(영상 재생 스트림 등)이 파일을 연 동안 그 폴더 이동을 거부한다(PermissionError).
# 스트림이 닫히는 짧은 시간만 다시 시도한다. 경험적 값(작업 중단 재현: 파형 추출 외 거부는 1초 안에 풀림).
MOVE_ATTEMPTS = 10
MOVE_RETRY_SECONDS = .3


class ResetJobs:
    """묶음 초기화의 계획·실행·복구.

    호출: main lifespan(ResetJobs(store, settings) → recover(), 나중에 downloads·waveforms 속성 연결),
          upload_routes(plan, reset), history 라우트(purge), tests/test_summary.py(manifest)
    상태: 객체는 설정과 서비스 참조만 가진다. 진행 상태는 모두 DB(reset_intents·batches.state)와
          격리 폴더에 있어, 서버가 꺼졌다 켜져도 같은 자리에서 이어 간다.
    스레드: plan·reset·purge 는 HTTP 요청 스레드에서 라우트의 control 잠금 안에서 불린다.
            recover 는 lifespan 시작 때 Worker 가 뜨기 전에 한 번 불린다.
    주의: 초기화는 요청 안에서 끝까지 동기로 진행한다(백그라운드 스레드가 없다). 큰 폴더도 같은 디스크 안
          rename 이라 옮기는 시간은 짧고, 시간이 드는 것은 마지막 재귀 삭제다.
    """

    def __init__(self, store, settings, downloads=None):
        # store: DB, settings: 경로(root·data·uploads·outputs), downloads: BatchDownloads(없으면 ZIP 폴더는 대상에서 빠진다)
        self.store, self.settings, self.downloads = store, settings, downloads
        self.waveforms = None   # main lifespan 이 서비스를 만든 뒤 연결한다(시작 때 recover 에는 추출이 없다)
        # 격리 폴더 루트. 삭제 대상을 여기로 옮긴 뒤 지운다. uploads·outputs 와 같은 작업 폴더(root) 아래다.
        self.trash = settings.data / 'reset_trash'

    def intent(self, batch_id):
        """reset_intents 행(dict) 또는 None.

        출력: {'batch_id', 'state'(moving·purging·done), 'content'(manifest JSON 문자열), 'error'}
              행이 없으면 이 묶음은 초기화를 시작한 적이 없다.
        """
        with self.store.connection() as db:
            row = db.execute('SELECT * FROM reset_intents WHERE batch_id=?', (batch_id,)).fetchone()
            return dict(row) if row else None

    # -----------------------------------------------------------------------
    # 경로 검증과 삭제 계획
    # -----------------------------------------------------------------------

    def validate_path(self, path):
        """앱 소유 루트(uploads·outputs·data/checkpoints) 아래의 링크 없는 경로면 절대 경로로 돌려준다.

        확인: 루트 자신이 아님, resolve 결과가 같음(링크 없음), 루트까지 모든 상위가 링크 아님,
              폴더면 안의 모든 항목이 링크 아님, 파일은 하드 링크가 하나뿐.
        실패: DomainError(409). 다른 곳의 파일을 지우는 일을 막는다.

        호출: manifest(대상마다), _job_paths(영상 전용 폴더), _quarantine(옮기기 직전 재확인)
        입력: path - 문자열 또는 Path. 없는 경로도 통과한다(이미 옮겨졌거나 처음부터 없는 대상).
        왜 이렇게 여러 번 보나: 이 경로는 곧 격리 폴더로 옮겨져 재귀 삭제된다. 링크나 하드 링크가 끼어 있으면
            작업 폴더 밖의 파일(사용자의 원본 영상 등)이 함께 지워질 수 있다. 계획 때와 옮기기 직전 두 번 확인한다.
        주의: data/reset_trash 는 루트에 없다. 격리 폴더 자신은 _purge 가 따로 확인한다.
        """
        path = Path(path).absolute()
        # 1) 세 소유 루트 중 하나의 '아래'여야 한다. 루트 자신(uploads 전체 등)은 대상이 될 수 없다.
        roots = [self.settings.uploads.absolute(), self.settings.outputs.absolute(),
                 (self.settings.data / 'checkpoints').absolute()]
        root = next((candidate for candidate in roots if path.is_relative_to(candidate) and path != candidate),
                    None)
        # 2) resolve 는 링크를 따라간 실제 경로다. 달라지면 중간에 링크가 있거나 '..' 로 밖을 가리킨다.
        if root is None or path.resolve() != path:
            raise DomainError('작업 소유 경로 밖이거나 링크 경로여서 초기화하지 않았습니다.', 409)
        # 3) 대상에서 루트까지 올라가며 각 단계가 심볼릭 링크·정션이 아닌지 본다(루트 자신도 포함).
        current = path
        while True:
            if is_link(current):
                raise DomainError('심볼릭 링크·정션 경로는 초기화할 수 없습니다.', 409)
            if current == root:
                break
            current = current.parent
        # 4) 대상과 그 안의 모든 항목을 모은다. followlinks=False 라 링크 폴더 안으로는 들어가지 않고 링크 자체만 본다.
        paths = [path]
        if path.is_dir():
            for parent, dirs, files in os.walk(path, followlinks=False):
                paths.extend(Path(parent) / name for name in dirs + files)
        # 5) 안에 링크가 하나라도 있으면 거절. 파일의 st_nlink 가 1 이 아니면 다른 이름으로도 묶인 파일(하드 링크)이다.
        for item in paths:
            if is_link(item):
                raise DomainError('소유 폴더 안의 링크를 확인해주세요. 초기화하지 않았습니다.', 409)
            if item.is_file() and item.stat().st_nlink != 1:
                raise DomainError('공유 하드링크 파일은 초기화하지 않습니다.', 409)
        return path

    def manifest(self, batch_id, trashed=False):
        """삭제 대상 목록과 지문(fingerprint), 그 해시 plan_key 를 만든다.

        trashed=True(영구 삭제): 묶음이 stopped 인지 대신 휴지통에 있는지 확인한다. 완료·실패·초안 묶음도 지운다.

        출력: {batch_id, jobs: [[ID, revision, state]], entries: [{path, fingerprint}], names, plan_key}
              fingerprint 는 대상 안 모든 항목의 [상대 경로, 크기, mtime_ns]. 계획 확인 뒤 파일이
              하나라도 바뀌면 plan_key 가 달라져 reset() 이 409 로 멈춘다.
        실패: 묶음이 stopped 가 아님, 추론·렌더·목차·요약·ZIP 이 실행 중, 소유를 확인할 수 없는 경로(409).
              시작 전 대기 중인 목차·요약 요청은 실패 사유가 아니다(reset 이 취소한다).

        호출: plan(확인 창), reset(실행 직전 재계산), purge(trashed=True), tests/test_summary.py
        부작용: 없다. DB 와 파일 시스템을 읽기만 한다. 그래서 계획 조회를 여러 번 해도 된다.
        추가 필드: root - 계획을 만들 때의 작업 폴더 절대 경로(_rebased 가 작업 폴더 이동을 보정할 때 쓴다).
                   _start 가 여기에 trash_id 를 더해 reset_intents.content 로 저장한다.
        주의: plan_key 는 plan_key 를 넣기 전의 manifest 전체(경로·지문·영상 상태·이름·root)를
              canonical_json 으로 만든 문자열의 SHA256(64자리 hex)이다. 절대 경로가 들어가므로
              작업 폴더를 옮기면 같은 묶음이라도 키가 달라진다.
        """
        # 1) 묶음 상태 확인. 초기화는 일시중지(stopped)된 보이는 묶음만, 영구 삭제는 휴지통의 묶음만 받는다.
        with self.store.connection() as db:
            row = db.execute('SELECT state,history_deleted_at FROM batches WHERE id=?', (batch_id,)).fetchone()
            if trashed:
                if not row:
                    raise DomainError('작업 기록을 찾을 수 없습니다.', 404)
                if row['history_deleted_at'] is None:
                    raise DomainError('휴지통에 있는 작업만 영구 삭제할 수 있습니다.', 409)
            else:
                ensure_batch_visible(db, batch_id)
                if row['state'] != 'stopped':
                    raise DomainError('실제 일시중지 완료 상태에서만 작업을 초기화할 수 있습니다.', 409)
            # DB 행을 그대로 쓴다. Store.job 은 모델 이력 JSON 이 손상되면 409 인데, 그 파일도 이 작업이 지울 대상이다.
            jobs = [dict(job) for job in db.execute('SELECT * FROM jobs WHERE batch_id=? ORDER BY position',
                                                     (batch_id,))]
        # 2) 대기(queued)·인식 중(processing)·정지 요청 처리 중(stop_requested)인 영상이 있으면 거절한다.
        #    Worker 가 그 영상의 파일을 읽고 있거나 곧 읽을 수 있어, 옮기면 처리와 엇갈린다.
        if any(job['state'] in BUSY_JOB_STATES for job in jobs):
            raise DomainError('추론 정리가 끝난 뒤 초기화해주세요.', 409)
        # 3) 삭제 대상 경로를 모은다. 렌더·실행 중 검사와 영상 경로 확인은 한 읽기 트랜잭션에서 한다.
        paths = []
        with self.store.connection() as db:
            db.execute('BEGIN')
            renders = [dict(row) for row in db.execute(
                'SELECT r.* FROM renders r JOIN jobs j ON r.job_id=j.id WHERE j.batch_id=?', (batch_id,))]
            # 실행 중인 목차·요약·문제 생성이나 대기·진행 중인 렌더가 있으면 여기서 409.
            _reject_active_runs(db, batch_id, renders)
            for job in jobs:
                paths.extend(self._job_paths(db, batch_id, job))
            paths.extend(self._render_paths(renders))
        paths.extend(self._metadata_paths(batch_id, jobs))
        paths.extend(self._download_paths(batch_id))

        # 4) 경로마다 소유를 확인하고 지문을 뜬다. 정렬·중복 제거로 같은 대상이면 언제나 같은 순서가 되어
        #    plan_key 가 흔들리지 않는다. 이 순서가 격리 폴더 안의 <번호>(_quarantine)이기도 하다.
        entries = []
        for path in sorted(set(paths), key=str):
            path = self.validate_path(path)
            entries.append(dict(path=str(path), fingerprint=_fingerprint(path)))
        # 5) 계획 본문. jobs 에 revision·state 를 넣어, 확인 뒤 자막을 저장하거나 상태가 바뀌면 키가 달라지게 한다.
        manifest = dict(batch_id=batch_id, root=str(self.settings.root.absolute()),
                        jobs=[[job['id'], job['revision'], job['state']] for job in jobs],
                        entries=entries, names=[job['name'] for job in jobs])
        manifest['plan_key'] = hashlib.sha256(canonical_json(manifest).encode()).hexdigest()
        return manifest

    def _job_paths(self, db, batch_id, job):
        """영상 하나가 소유한 업로드 경로와 체크포인트 폴더.

        묶음 업로드(uploads/<묶음>/<작업>/<원본 이름>)만 영상 전용 폴더째 소유한다.

        호출: manifest(영상마다, 읽기 트랜잭션 안)
        입력: db - manifest 의 연결, job - jobs 행 dict(path 는 등록 때 기록한 업로드 사본의 절대 경로)
        출력: [uploads/<묶음 ID>/<작업 ID>/ 폴더, data/checkpoints/<작업 ID>/ 폴더]
        실패(모두 409): 경로가 정해진 구조와 다름, 확장자가 등록 가능한 미디어가 아님,
                        영상 폴더에 그 영상 말고 다른 파일이 있음, 다른 영상의 경로가 이 폴더 아래를 가리킴.
        왜 이렇게 엄격한가: jobs.path 는 DB 에 적힌 문자열이다. DB 가 손상되거나 손으로 고쳐져 엉뚱한 곳을
            가리켜도, 구조·이름·확장자가 모두 맞는 '앱이 만든 업로드 사본'일 때만 지우기 위해서다.
        """
        path = Path(job['path']).absolute()
        root = self.settings.uploads.absolute()
        # 1) 기록된 경로가 업로드 저장 규칙(UploadStorage)이 만드는 위치와 글자 그대로 같아야 한다.
        #    작업 ID 는 폴더 이름으로 안전한 문자여야 하고, 이름은 업로드 이름 검사를 그대로 통과해야 한다.
        expected = root / batch_id / job['id'] / job['name']
        grouped = (bool(SAFE_IDENTIFIER.fullmatch(job['id']))
                   and path == expected and validate_upload_name(job['name']) == job['name'])
        if not grouped or path.suffix.lower() not in VIDEO_SUFFIXES:
            raise DomainError('서버가 소유한 업로드 영상이 아니므로 초기화하지 않았습니다.', 409)
        # 2) 지우는 단위는 영상 파일이 아니라 그 영상 전용 폴더(uploads/<묶음>/<작업>/)다.
        owned = path.parent
        self.validate_path(owned)
        # 3) 폴더째 지우므로 그 안에 영상 하나만 있어야 한다. 누가 넣은 다른 파일이 있으면 지우지 않고 멈춘다.
        if owned.is_dir() and any(item != path for item in owned.iterdir()):
            raise DomainError('영상 폴더에 소유를 확인할 수 없는 파일이 있어 초기화하지 않았습니다.', 409)
        # 4) 다른 영상(다른 묶음 포함)의 path 가 이 폴더 아래면 지우지 않는다. 그 영상의 입력이 사라지기 때문이다.
        others = db.execute('SELECT path FROM jobs WHERE id!=?', (job['id'],)).fetchall()
        if any(Path(row['path']).absolute().is_relative_to(owned) for row in others):
            raise DomainError('다른 작업이 공유하는 입력 파일은 초기화하지 않습니다.', 409)
        return [owned, safe_directory(self.settings.data / 'checkpoints', job['id'])]

    def _render_paths(self, renders):
        """렌더 행마다 outputs/<렌더 ID> 폴더. 기록된 MP4 경로가 그 폴더의 subtitled.mp4 여야 한다.

        호출: manifest
        입력: renders - 이 묶음 영상들의 renders 행(dict) 전체. 실패한 렌더도 폴더가 남았을 수 있어 모두 본다.
        출력: 폴더 Path 목록(없는 폴더도 넣는다. 지문이 [] 가 되고 옮길 때 건너뛴다).
        실패(409): 렌더 ID 가 32자리 UUID hex 가 아님, renders.path 가 정해진 위치가 아님.
        주의: path 가 NULL 인 행(대기·실패)은 ID 만 확인한다.
        """
        paths = []
        for render in renders:
            # 렌더 ID 는 폴더 이름이 된다. uuid4().hex 모양이 아니면 outputs 아래의 다른 폴더를 가리킬 수 있다.
            if not UUID_HEX_NAME.fullmatch(render['id']):
                raise DomainError('렌더 소유 식별자를 확인할 수 없습니다.', 409)
            folder = self.settings.outputs / render['id']
            if render['path'] and Path(render['path']).absolute() != folder.absolute() / 'subtitled.mp4':
                raise DomainError('렌더 경로가 작업 소유 폴더와 다릅니다.', 409)
            paths.append(folder)
        return paths

    def _metadata_paths(self, batch_id, jobs):
        """묶음·영상 ID 마다 outputs/model_metadata·segmentation_metadata 의 JSON 파일.

        호출: manifest
        출력: (묶음 1 + 영상 수) × 2 개의 파일 Path. 실제로 없는 파일도 넣는다(없으면 옮길 때 건너뛴다).
        왜 내용을 읽지 않나: 이 JSON 이 손상돼 있어도 초기화·영구 삭제가 막히면 안 된다. 그 파일도 지울
            대상이므로 ID 로 경로만 만든다(ENGINEERING 5.1).
        실패(409): ID 가 파일 이름으로 안전한 문자(SAFE_IDENTIFIER)가 아님.
        """
        paths = []
        for name in [batch_id] + [job['id'] for job in jobs]:
            if not SAFE_IDENTIFIER.fullmatch(name):
                raise DomainError('작업 식별자가 유효하지 않습니다.', 409)
            paths.extend([self.settings.outputs / 'model_metadata' / (name + '.json'),
                          self.settings.outputs / 'segmentation_metadata' / (name + '.json')])
        return paths

    def _download_paths(self, batch_id):
        """이 묶음의 일괄 ZIP 작업 폴더. 생성·전송 중인 ZIP 이 있으면 409.

        호출: manifest
        출력: outputs/batch_downloads/<ZIP 작업 ID>/ 폴더 목록. 이미 내려받았거나 만료돼 지워진 작업의
              폴더도 목록에는 들어간다(없으면 옮길 때 건너뛴다).
        왜 메모리 표를 보나: 일괄 ZIP 작업은 DB 에 없고 BatchDownloads.tasks 에만 있다. 그래서 공개 메서드
            batch_tasks 로 묻는다. 서버를 다시 켠 뒤에는 표가 비어 있고 남은 폴더는 BatchDownloads 가 시작할 때 지운다.
        주의: ZIP 은 여러 영상의 결과를 한 파일에 담은 전달용 사본이다. 지워도 영상별 결과와 무관하다
              (어차피 같은 초기화가 그 결과도 지운다).
        """
        # recover(서버 시작) 때는 BatchDownloads 가 아직 연결되지 않았다. 그때는 대상을 새로 모으지 않으므로 문제없다.
        if not self.downloads:
            return []
        paths = []
        # 폴더 위치도 '정해진 루트 바로 아래의 UUID 이름'인지 다시 확인한다(메모리 값을 그대로 믿지 않는다).
        expected_root = self.settings.outputs / 'batch_downloads'
        for task_id, folder, busy in self.downloads.batch_tasks(batch_id):
            if busy:
                raise DomainError('ZIP 준비·전송이 끝난 뒤 초기화해주세요.', 409)
            if (not UUID_HEX_NAME.fullmatch(task_id)
                    or Path(folder).absolute() != (expected_root / task_id).absolute()):
                raise DomainError('ZIP의 소유 경로를 확인할 수 없어 초기화하지 않았습니다.', 409)
            paths.append(folder)
        return paths

    # -----------------------------------------------------------------------
    # 계획 조회와 실행
    # -----------------------------------------------------------------------

    def plan(self, batch_id):
        """화면 확인 창용 계획. 이미 시작된 초기화가 있으면 그 기록의 plan_key 로 재시도를 안내한다.

        호출: GET /api/batches/{id}/reset-plan(upload_routes, control 잠금 안)
        출력: {'batch_id', 'plan_key'(64자리 hex), 'names'(지워질 영상 이름 목록),
               'reset_complete'(이미 끝났는지), 'retry'(시작됐지만 끝나지 않았는지), 'warning'(확인 창 경고 문구)}
              삭제할 경로 목록(entries)은 화면에 내보내지 않는다.
        실패: 기록이 없을 때만 manifest 의 검사(404·410·409)가 적용된다.
        """
        intent = self.intent(batch_id)
        # 기록이 있으면 대상을 다시 모으지 않는다. 파일 일부가 이미 격리 폴더로 옮겨졌을 수 있어
        # 새로 만든 manifest 는 처음 것과 다르다. 처음 확정한 계획(content)의 키를 그대로 돌려준다.
        data = json.loads(intent['content']) if intent else self.manifest(batch_id)
        done = bool(intent) and intent['state'] == 'done'
        return dict(batch_id=batch_id, plan_key=data['plan_key'], names=data['names'],
                    reset_complete=done, retry=bool(intent) and not done,
                    warning=RETRY_WARNING if intent else PLAN_WARNING)

    def reset(self, batch_id, plan_key):
        """확인한 plan_key 로 초기화를 시작하거나(기록 없음) 이어 간다(기록 있음).

        주의: intent 기록과 batches.state='resetting' 은 _start 가 같은 BEGIN IMMEDIATE 트랜잭션에서 쓴다.
              그 사이에 묶음 재시작·생성 요청이 끼어들지 못한다.

        호출: POST /api/batches/{id}/reset(upload_routes, control 잠금 안)
        입력: plan_key - 화면이 reset-plan 에서 받아 사용자가 확인한 계획의 해시
        출력: {'reset_complete': True, 'batch_id'}. 이때는 batches 행까지 지워져 묶음이 목록에 더 나오지 않는다.
        실패: plan_key 불일치 409, manifest 의 검사 실패(404·410·409), 지우다 실패하면 503(finish).
        세 갈래:
          1. 기록이 done      이미 끝난 초기화다. 같은 요청이 두 번 와도 성공으로 답한다(plan_key 를 보지 않는다).
          2. 기록이 진행 중   처음 확정한 계획의 키와 같을 때만 기록된 단계부터 이어 간다.
          3. 기록 없음        대상을 지금 다시 모아 키를 비교한 뒤 시작한다.
        """
        intent = self.intent(batch_id)
        if intent and intent['state'] == 'done':
            return dict(reset_complete=True, batch_id=batch_id)
        if intent:
            data = json.loads(intent['content'])
            if data['plan_key'] != plan_key:
                raise DomainError('초기화 확인 정보가 다릅니다.', 409)
            return self.finish(batch_id)
        # 확인 창을 연 뒤 파일이 하나라도 생기거나 바뀌었으면(지문), 자막을 저장했으면(revision) 키가 달라진다.
        data = self.manifest(batch_id)
        if data['plan_key'] != plan_key:
            raise DomainError('초기화 대상이 변경됐습니다. 삭제 내역을 다시 확인해주세요.', 409)
        return self._start(batch_id, data)

    def purge(self, batch_ids, *, batches=(), jobs=()):
        """휴지통의 묶음들을 영구 삭제한다. 묶음마다 manifest(trashed=True) → _start → finish 를 끝까지 한다.

        호출: history 라우트(POST /api/history {action: 'purge'}), control 잠금 안
        입력: batches·jobs - history.runtime_busy 의 진행 중 묶음·영상(ZIP·구간 재인식)
        왜: 휴지통 이동은 기록만 숨긴다(batches.history_deleted_at). 업로드 사본·체크포인트·MP4 는 디스크에
            그대로 남으므로, 공간을 비우는 길로 영구 삭제를 둔다.
        실패: 휴지통에 없음·진행 중이면 409. 묶음 하나가 지우다 실패하면 503 이고, 앞에서 지운 묶음은 지워진 채다.
              실패한 묶음은 reset_failed 로 휴지통에 남고, 다시 영구 삭제하면 기록된 단계부터 이어 간다.
        출력: {'action': 'purge', 'batch_ids': 요청한 목록, 'changed': 지운 묶음 수}
        초기화(reset)와 다른 점: 확인 창의 plan_key 를 쓰지 않는다. manifest 를 만들자마자 같은 호출에서 시작하므로
            사용자가 본 계획과 실행 사이의 틈이 없다. 묶음 상태도 stopped 일 필요가 없다(완료·실패·초안도 된다).
        주의: 묶음을 차례로 하나씩 끝까지 지운다. 여러 묶음을 한 트랜잭션으로 묶지 않으므로 '전부 아니면 전무'가 아니다.
        """
        # ID 목록의 개수·중복·길이 검사(이상하면 400). 휴지통 이동·복원(History.change)과 같은 기준이다.
        validate_batch_ids(batch_ids)
        purged = 0
        for batch_id in batch_ids:
            intent = self.intent(batch_id)
            # 끝나지 않은 기록이 있으면 대상을 새로 모으지 않고 이어 간다. done 이거나 기록이 없으면 새로 시작한다
            # (done 인 묶음은 batches 행이 이미 없어 manifest 가 404 를 낸다).
            if intent and intent['state'] != 'done':
                self.finish(batch_id)   # 지난번에 끝나지 않은 영구 삭제·초기화를 이어 간다
            else:
                # 처리·렌더·목차·요약·문제·ZIP·구간 다시 인식이 진행 중이거나 대기 중인 묶음은 지우지 않는다
                # (휴지통으로 옮길 때와 같은 History.busy 기준). 그다음 manifest(trashed=True) 가 휴지통 여부와
                # 실행 중 작업·경로 소유를 확인하고, _start 가 트랜잭션 안에서 한 번 더 확인한다.
                with self.store.connection() as db:
                    if batch_id in History.busy(db, batches, jobs):
                        raise DomainError('진행 중이거나 생성·다운로드가 대기 중인 작업은 영구 삭제할 수 없습니다.', 409)
                self._start(batch_id, self.manifest(batch_id, trashed=True), trashed=True)
            purged += 1
        return dict(action='purge', batch_ids=batch_ids, changed=purged)

    def _start(self, batch_id, data, trashed=False):
        """확인한 계획으로 intent(moving)를 기록하고 finish 로 끝까지 지운다.

        주의: intent 기록과 batches.state='resetting' 은 같은 BEGIN IMMEDIATE 트랜잭션에서 쓴다.
              그 안에서 묶음이 아직 stopped(초기화) 또는 휴지통(영구 삭제)인지 다시 확인한다.

        호출: reset(plan_key 가 맞을 때), purge(trashed=True)
        입력: data - manifest() 결과 dict(여기서 trash_id 를 더해 고쳐 쓴다), trashed - 영구 삭제 여부
        출력: finish 의 결과. 실패하면 finish 가 503 을 던진다(그때도 기록은 남아 재시도할 수 있다).
        왜 한 트랜잭션인가: manifest 를 만든 뒤 이 지점까지 잠깐의 틈이 있다. 그사이 묶음이 재시작됐거나
            생성이 시작됐으면 파일을 옮기면 안 된다. 쓰기 잠금을 먼저 잡고 상태를 다시 읽은 뒤, 같은 커밋으로
            '초기화 중' 표시와 기록을 남겨야 다른 요청이 그 사이에 끼어들지 못한다.
        """
        # 격리 폴더 이름. 기록에 넣어 두어야 재시도·서버 재시작 때 같은 폴더에서 이어 간다.
        data['trash_id'] = uuid.uuid4().hex
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT state,history_deleted_at FROM batches WHERE id=?', (batch_id,)).fetchone()
            if not row:
                raise DomainError('작업 기록을 찾을 수 없습니다.', 404)
            # 영구 삭제면 '아직 휴지통인지'(그사이 복원됐으면 중단), 초기화면 '아직 stopped 인지'(그사이 재시작됐으면 중단).
            if (row['history_deleted_at'] is None) if trashed else (row['state'] != 'stopped'):
                raise DomainError('작업 상태가 바뀌어 초기화를 취소했습니다.', 409)
            # 실행 중인 목차·요약·문제 생성 재확인(렌더는 manifest 가 방금 확인했으므로 넘기지 않는다).
            _reject_active_runs(db, batch_id)
            # 시작 전 요청은 취소해 Worker 가 초기화 중인 영상을 집어 가지 않게 한다.
            _cancel_waiting_runs(db, batch_id)
            # reset_intents 열 순서: batch_id, state='moving', content(계획의 정규 JSON), error=NULL.
            # batch_id 가 기본 키라 같은 묶음의 기록이 이미 있으면 여기서 IntegrityError 로 실패한다.
            db.execute("INSERT INTO reset_intents VALUES (?,'moving',?,NULL)", (batch_id, canonical_json(data)))
            # 'resetting' 이 되면 저장·렌더·ZIP 이 이 묶음을 거절한다(states.RESETTING_BATCH_STATES).
            db.execute("UPDATE batches SET state='resetting' WHERE id=?", (batch_id,))
        return self.finish(batch_id)

    def finish(self, batch_id):
        """기록된 상태(moving·deleting·purging)부터 초기화를 끝까지 진행한다. 상태 기계는 모듈 설명 참고.

        실패: 어떤 예외든 batches.state='reset_failed' 와 재시도 안내를 기록하고 DomainError(503).

        호출: _start(처음), reset(재시도), purge(끝나지 않은 기록), recover(서버 시작)
        전제: 이 묶음의 reset_intents 행이 있다(호출자가 모두 확인하고 부른다).
        출력: {'reset_complete': True, 'batch_id'}
        다시 불러도 안전한 이유(단계별):
          moving   이미 옮긴 항목은 원본이 없어 건너뛴다. DB 삭제는 한 트랜잭션이라 반쯤 지워진 상태가 없다.
          purging  격리 폴더가 이미 지워졌어도 아래 mkdir 가 빈 폴더를 다시 만들고 _purge 가 그것을 지운다.
          done     바로 성공을 돌려준다.
        주의: 실패 처리에서 reset_intents.state 는 바꾸지 않는다. 다음 시도가 같은 단계부터 이어 가야 하기 때문이다.
              화면에는 batches.state='reset_failed' 로 보이고, 묶음은 다른 작업(저장·렌더·ZIP)을 계속 거절한다.
        """
        intent = self.intent(batch_id)
        data = json.loads(intent['content'])
        if intent['state'] == 'done':
            return dict(reset_complete=True, batch_id=batch_id)
        try:
            # 1) 격리 폴더 data/reset_trash/<trash_id>. trash_id 가 안전한 식별자인지, 상위가 링크가 아닌지도 여기서 본다.
            folder = safe_directory(self.trash, data['trash_id'])
            folder.mkdir(parents=True, exist_ok=True)
            # 2) moving: 파일을 격리 폴더로 옮기고 DB 행을 지운다. 끝나면 기록은 purging 이다.
            #    파일을 먼저 옮기고 DB 를 나중에 지우는 순서라, 중간에 죽어도 DB 에 묶음이 남아 재시도할 수 있다.
            if intent['state'] == 'moving':
                entries = self._rebased(data)
                # 파형 추출이 영상을 열어 두면 Windows 가 폴더를 옮기지 못한다. 먼저 멈추고 새 추출을 막는다.
                if self.waveforms:
                    self.waveforms.release([entry['path'] for entry in entries])
                self._quarantine(entries, folder)
                self._delete_rows(batch_id)
            # 3) purging: 격리 폴더를 재귀 삭제한다. 디스크 공간은 여기서 돌아온다.
            self._purge(folder)
            # 4) 묶음 행을 지우고 done 으로 닫는다. 두 문장이 한 커밋이라 '묶음은 남았는데 done' 인 상태가 없다.
            with self.store.connection() as db:
                db.execute('BEGIN IMMEDIATE')
                db.execute('DELETE FROM batches WHERE id=?', (batch_id,))
                db.execute("UPDATE reset_intents SET state='done',error=NULL WHERE batch_id=?", (batch_id,))
            # 비어 있는 묶음 폴더만 지우고 남은 파일은 건드리지 않는다(없거나 비어 있지 않으면 무시).
            try:
                safe_directory(self.settings.uploads, batch_id).rmdir()
            except (OSError, DomainError):
                pass
            # 5) 일괄 ZIP 작업 표에서 이 묶음의 기록을 지운다(폴더는 위에서 이미 옮겨 지웠다).
            if self.downloads:
                self.downloads.forget_batch(batch_id)
            return dict(reset_complete=True, batch_id=batch_id)
        except Exception as exc:
            # 로그에는 예외 종류와 호출 위치만 남긴다(describe). 경로가 들어간 예외 문구는 화면·로그에 내지 않는다.
            logging.error('Batch reset failed (%s)', describe(exc))
            # 묶음 행이 이미 지워진 뒤(4단계 이후)의 실패라면 batches UPDATE 는 0행이고, reset_intents 에는
            # error 만 적힌다(state 는 done 그대로라 다음 요청은 '초기화 완료'로 답한다).
            with self.store.connection() as db:
                db.execute("UPDATE batches SET state='reset_failed' WHERE id=?", (batch_id,))
                db.execute('UPDATE reset_intents SET error=? WHERE batch_id=?', (RETRY_MESSAGE, batch_id))
            raise DomainError('작업 초기화를 완료하지 못했습니다. 데이터 정리 기록은 보존됐습니다. 디스크·권한 확인 후 작업 초기화를 재시도해주세요.', 503) from None

    def recover(self):
        """서버 시작 때 done 이 아닌 초기화를 모두 이어 간다. 실패한 묶음은 reset_failed 로 화면에 남는다.

        호출: main lifespan(Store 를 연 직후, Worker·BatchDownloads 를 만들기 전)
        왜 먼저 하나: 초기화가 중간에 끊긴 묶음은 파일 일부가 격리 폴더에 있고 DB 행은 남아 있을 수 있다.
            Worker 가 그 묶음을 처리하려 들기 전에 지우기를 끝낸다.
        주의: 한 묶음이 실패(DomainError 503)해도 서버 시작을 막지 않고 다음 묶음으로 넘어간다.
              이때 downloads·waveforms 는 아직 None 이다(파형 추출도, ZIP 작업 표도 없는 시점이다).
        """
        with self.store.connection() as db:
            batch_ids = [row['batch_id'] for row in db.execute("SELECT batch_id FROM reset_intents WHERE state!='done'")]
        for batch_id in batch_ids:
            try:
                self.finish(batch_id)
            except DomainError:
                pass

    # -----------------------------------------------------------------------
    # 상태 기계의 단계
    # -----------------------------------------------------------------------

    def _rebased(self, data):
        """기록된 대상 경로를 지금 작업 폴더 기준으로 바꾼다. 바꾼 경로도 _quarantine 이 validate_path 로 다시 확인한다.

        왜: 계획은 만들 때의 절대 경로다.
        막는 결함: 끝나지 않은 초기화가 있는 채로 작업 폴더를 옮기면 옛 경로를 소유 밖으로 보고 매번 거부해,
                   그 묶음은 재시작·초기화·휴지통 이동이 모두 막힌다.
        주의: root 를 기록하기 전에 만든 계획은 그대로 둔다(옮기지 않았다면 결과가 같다).

        호출: finish(moving 단계)
        입력: data - reset_intents.content 를 읽은 dict(entries 의 path 는 문자열)
        출력: path 만 바꾼 entries 사본(순서 유지. 순서가 격리 폴더 안 번호이므로 바뀌면 안 된다).
              저장된 기록 자체는 고치지 않는다.
        예: 계획의 root 가 D:/old 이고 지금 root 가 E:/new 면 D:/old/uploads/<묶음>/<작업> → E:/new/uploads/<묶음>/<작업>
        """
        # 기록에 root 가 없으면 지금 root 를 옛 root 로 본다. 그러면 아래 치환이 경로를 바꾸지 않는다.
        old_root = Path(data.get('root', self.settings.root)).absolute()
        new_root = self.settings.root.absolute()
        entries = []
        for entry in data['entries']:
            # 옛 root 아래의 경로만 새 root 기준으로 옮긴다. 그 밖의 경로는 그대로 두어 validate_path 가 거절하게 한다.
            path = Path(entry['path'])
            if path.is_relative_to(old_root):
                path = new_root / path.relative_to(old_root)
            entries.append({**entry, 'path': str(path)})
        return entries

    def _quarantine(self, entries, folder):
        """moving 단계: 대상을 격리 폴더의 <번호> 로 옮긴다. 이미 옮긴 항목(원본 없음)은 건너뛴다.

        호출: finish
        입력: entries - _rebased 가 돌려준 목록(계획 순서), folder - data/reset_trash/<trash_id>
        왜 지우지 않고 옮기나: rename 은 같은 디스크 안에서 한 번에 끝난다. 폴더를 직접 재귀 삭제하다 중간에
            실패하면 '반쯤 지워진 영상 폴더'가 원래 자리에 남는다. 옮겨 두면 원래 자리에는 온전히 있거나
            아예 없거나 둘 중 하나다. 실제 삭제는 DB 행을 지운 뒤 격리 폴더에서 한다(_purge).
        왜 이름이 번호인가: 원래 이름을 쓰면 서로 다른 루트의 같은 이름(작업 ID 폴더 등)이 격리 폴더에서 겹친다.
        실패: 원본과 격리 번호가 둘 다 있으면 OSError(어느 쪽이 진짜인지 알 수 없어 덮어쓰지 않는다),
              소유 확인 실패는 DomainError(409). 둘 다 finish 가 받아 reset_failed 로 적는다.
        """
        for index, entry in enumerate(entries):
            # 계획 때 확인했더라도 옮기기 직전에 다시 확인한다(그사이 링크로 바뀌었을 수 있다).
            source = self.validate_path(entry['path'])
            target = folder / str(index)
            # 원본이 없으면 지난 시도에서 이미 옮겼거나 처음부터 없던 대상(없는 메타데이터 파일 등)이다.
            if source.exists():
                if target.exists() or is_link(target):
                    raise OSError('source and quarantine both exist')
                _rename_retrying(source, target)

    def _delete_rows(self, batch_id):
        """deleting 단계: 묶음의 영상별 DB 행과 jobs 를 지우고 purging 으로 넘긴다(한 트랜잭션).

        호출: finish(파일을 모두 격리한 뒤)
        부작용: DB_TABLES_BY_JOB 의 표에서 이 묶음 영상의 행, jobs 행 삭제. batches 행은 여기서 지우지 않는다
                (격리 폴더까지 지운 뒤 finish 가 지운다. 그때까지 화면에 '초기화 중' 묶음으로 남는다).
        주의: 실패하면 트랜잭션 전체가 되돌려져 기록은 moving 그대로다. 다음 시도는 moving 부터 다시 한다.
              jobs 를 참조하면서 ON DELETE CASCADE 로 선언된 표의 행은 마지막 jobs 삭제 때 함께 지워진다.
        """
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            # 'deleting' 이어야 recognition_originals 삭제 금지 트리거가 이 묶음을 허용한다.
            db.execute("UPDATE reset_intents SET state='deleting' WHERE batch_id=?", (batch_id,))
            # 표 이름은 위 상수에서만 오므로 f-string 으로 넣어도 된다(사용자 입력이 아니다). 값은 ? 로 넘긴다.
            for table in DB_TABLES_BY_JOB:
                db.execute(f'DELETE FROM {table} WHERE job_id IN (SELECT id FROM jobs WHERE batch_id=?)',
                           (batch_id,))
            db.execute('DELETE FROM jobs WHERE batch_id=?', (batch_id,))
            db.execute("UPDATE reset_intents SET state='purging',error=NULL WHERE batch_id=?", (batch_id,))

    def _purge(self, folder):
        """purging 단계: 격리 폴더가 reset_trash 바로 아래이고 안에 링크가 없을 때만 재귀 삭제한다.

        호출: finish(moving 을 끝낸 직후, 또는 purging 에서 이어 갈 때)
        입력: folder - data/reset_trash/<trash_id>(finish 가 mkdir 로 있게 만든 뒤 넘긴다)
        왜 지우기 직전에 또 보나: shutil.rmtree 는 되돌릴 수 없다. 옮길 때 확인했더라도 서버가 꺼져 있던 동안
            격리 폴더 안에 링크가 생겼을 수 있다. 정션·심볼릭 링크를 따라가 작업 폴더 밖을 지우는 일을 막는다.
        실패: OSError('unsafe quarantine' / 'quarantine link'). finish 가 받아 reset_failed 로 적는다.
              Windows 에서 다른 프로그램이 안의 파일을 열고 있어 지우지 못할 때도 OSError 로 같은 길을 탄다.
        """
        # 폴더 자신이 링크가 아니고(resolve 결과가 같음), 실제 부모가 reset_trash 여야 한다.
        if folder.resolve() != folder.absolute() or folder.parent.resolve() != self.trash.resolve():
            raise OSError('unsafe quarantine')
        # followlinks=False: 링크 폴더 안으로 들어가지 않고, 링크 항목 자체를 발견하면 멈춘다.
        for parent, dirs, files in os.walk(folder, followlinks=False):
            for name in dirs + files:
                if is_link(Path(parent) / name):
                    raise OSError('quarantine link')
        shutil.rmtree(folder)


# ---------------------------------------------------------------------------
# 내부 보조 함수
# ---------------------------------------------------------------------------

def _reject_active_runs(db, batch_id, renders=()):
    """묶음에 실제로 실행 중인 목차·렌더·요약·문제 생성이 있으면 409. 검사 순서(목차 → 렌더 → 요약 → 문제)가 오류 문구를 정한다.

    호출: manifest(렌더 행 포함), _start(트랜잭션 안 재확인, 렌더는 manifest 가 이미 확인해 넘기지 않는다)
    입력: db - 호출자의 연결, renders - 이 묶음의 renders 행들(비어 있으면 렌더 검사를 건너뛴다)
    주의: 시작 전 대기 요청(pending·queued)은 막지 않는다. 일시중지는 남은 단계를 대기로 남기므로
          그것까지 막으면 일시중지한 작업을 초기화할 수 없다. 대기 요청은 _start 가 _cancel_waiting_runs 로 취소한다.
          목차·요약·문제 표는 각 서비스가 처음 실행될 때 만들어져 없을 수 있다. table_names 로 먼저 확인한다.
    보는 표: analysis_runs(목차), summary_runs(전체 요약), question_runs(문제). state='running' 인 행만 센다.
             렌더는 BUSY_RENDER_STATES(queued·rendering)면 진행 중으로 본다(대기 렌더도 막는다).
    """
    tables = table_names(db)

    def running(table):
        # 표 이름은 아래 세 고정값만 들어온다. 묶음 ID 는 ? 로 넘긴다.
        return table in tables and db.execute(f"SELECT 1 FROM {table} r JOIN jobs j ON j.id=r.job_id "
                                              "WHERE j.batch_id=? AND r.state='running'", (batch_id,)).fetchone()

    if running('analysis_runs'):
        raise DomainError('요약·목차 생성을 취소하고 정리가 끝난 뒤 초기화해주세요.', 409)
    if any(render['state'] in BUSY_RENDER_STATES for render in renders):
        raise DomainError('렌더링이 끝난 뒤 초기화해주세요.', 409)
    if running('summary_runs'):
        raise DomainError('전체 요약 생성을 취소하고 정리가 끝난 뒤 초기화해주세요.', 409)
    if running('question_runs'):
        raise DomainError('문제 생성을 일시중지하고 정리가 끝난 뒤 초기화해주세요.', 409)


def _cancel_waiting_runs(db, batch_id):
    """묶음의 시작 전 목차·요약·문제 요청(pending·queued)을 cancelled 로 바꾼다.

    호출: _start(intent 를 쓰는 같은 BEGIN IMMEDIATE 트랜잭션 안)
    왜: Worker 큐에는 실행 ID 가 이미 들어가 있을 수 있다. 파일을 옮기는 동안 초기화 중인 영상을
        실행하지 않도록, 실행 조건(state='queued')에서 먼저 빼 둔다.
        실행을 집어 가는 쪽(derived_runs)도 초기화 중인 묶음(states.UNRUNNABLE_BATCH_STATES)을 건너뛰므로 이중 방어다.
    방법: 생성 범위를 '자막만'으로 줄일 때와 같은 취소다(output_stage.cancel_unstarted 하나로 한다).
          현재 단계를 QUESTION_LEVEL(4, 문제까지), 목표를 SUBTITLES_LEVEL(1, 자막만)로 넘겨
          목차·요약·문제 세 단계의 시작 전 요청을 모두 취소한다.
    주의: 같은 트랜잭션이 실패해 되돌려지면 취소도 함께 되돌려진다.
    """
    cancel_unstarted(db, batch_id, QUESTION_LEVEL, SUBTITLES_LEVEL, table_names(db))


def _rename_retrying(source, target):
    """source 를 target 으로 옮긴다. 다른 요청이 파일을 잠깐 연 동안의 거부(PermissionError)는 잠시 뒤 다시 한다.

    호출: _quarantine(대상마다)
    입력: source·target - Path. 같은 작업 폴더(root) 아래라 같은 디스크 안 이동이다.
    기다리는 시간: MOVE_ATTEMPTS(10)번 시도하고 사이마다 MOVE_RETRY_SECONDS(0.3초) 쉰다. 최대 약 2.7초다.
    실패: 마지막 시도까지 거부되면 그 PermissionError 를 그대로 올린다(finish 가 reset_failed 로 적는다).
          PermissionError 가 아닌 오류(경로 없음 등)는 다시 하지 않고 바로 올린다.
    """
    for attempt in range(MOVE_ATTEMPTS):
        try:
            source.rename(target)
            return
        except PermissionError:
            if attempt == MOVE_ATTEMPTS - 1:
                raise
            time.sleep(MOVE_RETRY_SECONDS)


def _fingerprint(path):
    """대상 경로 안 모든 항목의 [상대 경로('.'=자신), 크기, mtime_ns] 목록(경로순). 없으면 [].

    호출: manifest(검증을 통과한 대상마다)
    입력: path - 파일 또는 폴더 Path
    출력: [[상대 경로 문자열, 바이트 크기, 수정 시각(나노초 정수)], ...]. 폴더 자신과 하위 폴더도 한 항목이다.
          예: 영상 폴더 → [['.', 0, …], ['강의.mp4', 12345678, …]]
    왜: 이 목록이 plan_key 해시에 들어간다. 확인 창을 연 뒤 대상 안에 파일이 생기거나, 지워지거나,
        크기·수정 시각이 바뀌면 키가 달라져 reset() 이 '초기화 대상이 변경됐습니다' 409 로 멈춘다.
    주의: 파일 내용은 읽지 않는다. 크기와 수정 시각만 본다.
          상대 경로 구분자는 실행 중인 OS 것을 그대로 쓴다. 계획과 실행이 같은 서버에서 일어나므로 문제없다.
    """
    fingerprint = []
    if path.exists():
        items = [path] + (list(path.rglob('*')) if path.is_dir() else [])
        for item in sorted(items, key=str):
            info = item.stat()
            relative = str(item.relative_to(path)) if item != path else '.'
            fingerprint.append([relative, info.st_size, info.st_mtime_ns])
    return fingerprint
