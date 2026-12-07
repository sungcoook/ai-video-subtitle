"""비교 실험의 자막 고정: 잘라 둔 구간을 앱(현재 커밋)으로 '자막'까지 한 번만 처리하고 스냅숏을 저장한다(README §2.1).

사용: bangul-subtitle-windows/.venv/Scripts/python.exe -I -X utf8 finetuning/compare/scripts/transcribe.py [--port 8790]
처리:
  1) 앱을 별도 작업 폴더(compare/app-workspace)로 127.0.0.1:<port> 에 띄운다. 평소 작업 폴더·서버와 섞이지 않는다.
  2) snapshots/ 에 없는 clips/*.mp4 를 한 묶음으로 올리고 처리 범위 subtitles, 음성 인식 turbo 로 시작한다.
  3) 묶음이 끝나면 영상마다 앱의 capture_source 로 자막 스냅숏을 만들어 snapshots/<구간>.json 에 쓴다.
     목차는 만들지 않는다(chapters=None → 문제 생성이 구간 전체를 목차 하나로 쓴다). CPU 목차 제목이 구간당 28분 걸려서다.
출력: snapshots/<구간>.json = {clip, source, chapters, seconds}. Git 제외(강의 자막 원문).
  source   - 앱 SourceSnapshot 을 JSON 으로 바꾼 값(문제 생성의 고정 입력), chapters - 늘 null(위 3)),
  seconds  - 그 영상의 처리 시간(jobs.finished − jobs.started, 초)

전체 흐름에서의 위치(compare/README §4): clips.py → transcribe.py(이 파일) → run.py → report.py·causes.py.
  run.py 와 blindgate.py 가 snapshots/ 를 읽는다. 모든 모델·기법이 같은 자막으로 문제를 만들게 하려고 자막을 한 번만 고정한다.

왜 앱을 그대로 띄우나:
  앱이 실제로 만드는 자막(음성 인식·분할·용어 사전 반영)과 같은 입력이어야 비교 결과를 앱에 옮겨 말할 수 있다.
  그래서 음성 인식을 따로 구현하지 않고 앱 서버를 HTTP 로 부린다(업로드 → 묶음 시작 → 상태 확인).

의존:
  run_windows(앱 실행기)   - 자식 프로세스에서 WORKSPACE 를 바꾸고 configure_environment()·serve(port) 로 서버를 띄운다
  backend/app/analysis_schema - capture_source(DB 의 자막 revision 을 고정 입력 SourceSnapshot 으로 읽기). dump 안에서만 불러온다
  표준 라이브러리 - urllib(앱 HTTP API), uuid(multipart 경계), sqlite3(작업 폴더 DB 읽기 전용), subprocess(앱 서버 실행)
"""
import argparse
import json
import sqlite3
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]           # finetuning/compare/
APP = HERE.parents[1] / 'bangul-subtitle-windows'    # 앱 폴더(서버 실행의 작업 디렉터리)
WORKSPACE = HERE / 'app-workspace'                   # 비교 실험 전용 앱 작업 폴더(DB·업로드). 평소 workspace/ 와 섞이지 않는다
# 묶음이 이 상태가 되면 처리가 끝난 것으로 보고 기다리기를 멈춘다.
# 주의: 일시중지 상태 'stopped' 는 들어 있지 않다. 처리 중 묶음이 일시중지되면 아래 while 이 끝나지 않는다.
DONE_STATES = ('completed', 'partial', 'failed', 'interrupted')


def call(base, path, body=None, token=None, content_type='application/json'):
    """앱 API 요청 하나 → JSON 응답. body 가 있으면 POST(dict 는 JSON 으로, bytes 는 그대로), 없으면 GET.

    앱 SecurityGuard 통과용으로 Origin(같은 주소)과, 토큰이 있으면 X-Workspace-Token 을 붙인다.
    토큰은 /api/config 응답에서 받는다. timeout 600초(큰 영상 업로드 대비). HTTP 오류는 예외로 올라간다.
    """
    data = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
    headers = {'Content-Type': content_type, 'Origin': base}
    if token:
        headers['X-Workspace-Token'] = token
    request = urllib.request.Request(base + path, data=data, headers=headers, method='POST' if data else 'GET')
    return json.loads(urllib.request.urlopen(request, timeout=600).read())


def multipart(path, batch_id):
    """파일 하나와 batch_id 를 담은 multipart 본문 → (본문, Content-Type)."""
    boundary = uuid.uuid4().hex
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="batch_id"\r\n\r\n{batch_id}\r\n'.encode(),
             f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="{path.name}"\r\n'
             f'Content-Type: video/mp4\r\n\r\n'.encode(), path.read_bytes(), f'\r\n--{boundary}--\r\n'.encode()]
    return b''.join(parts), f'multipart/form-data; boundary={boundary}'


def dump(names):
    """작업 폴더 DB → snapshots/<구간>.json. 자막 처리가 끝나지 않은(목차가 아니라 영상 상태 기준) 영상은 이유를 찍고 건너뛴다.

    정확히는 영상(job) 상태가 'completed' 가 아니면(자막 처리가 끝나지 않았거나 실패) 상태·오류를 찍고 건너뛴다.
    처리 범위가 subtitles 라 목차는 만들지 않으므로 목차 완료 여부는 보지 않는다.
    입력: names - 이번에 올린 구간 이름(파일 이름에서 확장자를 뺀 것) 집합. 작업 폴더의 다른 영상은 무시한다.
    """
    # 앱 서버를 이미 종료한 뒤라 이 프로세스에서 앱 모듈을 직접 불러온다. 다른 스크립트(backend.app.*)와 달리
    # APP/backend 를 경로에 넣고 'app' 패키지 이름으로 불러온다(같은 파일을 가리킨다)
    sys.path.insert(0, str(APP / 'backend'))
    from app.analysis_schema import capture_source
    db = sqlite3.connect(f'file:{WORKSPACE / "data/workspace.sqlite3"}?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    for job in db.execute('SELECT id, name, state, error, started, finished FROM jobs').fetchall():
        clip = Path(job['name']).stem
        if clip not in names:
            continue
        if job['state'] != 'completed':
            print('no subtitles', clip, job['state'], job['error'], flush=True)
            continue
        db.execute('BEGIN')   # capture_source 는 열린 트랜잭션을 요구한다
        source = capture_source(db, job['id']).model_dump(mode='json')
        db.rollback()
        (HERE / 'snapshots' / f'{clip}.json').write_text(json.dumps(dict(
            clip=clip, source=source, chapters=None,
            seconds=(job['finished'] or 0) - (job['started'] or 0)), ensure_ascii=False), encoding='utf-8')
        print('snapshot', clip, len(source['segments']), 'segments', flush=True)


def main(port):
    """스냅숏이 없는 구간만 앱으로 자막 처리한 뒤 dump 로 스냅숏을 쓴다. 모두 있으면 아무것도 하지 않는다.

    입력: port - 비교용 앱 서버 포트(평소 앱과 겹치지 않게 기본 8790)
    부작용: 앱 서버 자식 프로세스(로그 transcribe-server.log), app-workspace 의 DB·업로드 파일, snapshots/*.json
    """
    (HERE / 'snapshots').mkdir(exist_ok=True)
    clips = sorted(path for path in (HERE / 'clips').glob('*.mp4') if not (HERE / 'snapshots' / f'{path.stem}.json').exists())
    if not clips:
        print('all clips already have snapshots')
        return
    base = f'http://127.0.0.1:{port}'
    # 자식에서 실행할 코드: 실행기 모듈의 WORKSPACE 를 비교 전용 폴더로 바꾼 뒤 환경 변수를 준비하고 서버를 띄운다.
    # 실행기(브라우저 열기·잠금·기존 서버 교체)는 거치지 않고 서버 부분(serve)만 쓴다. -B: .pyc 를 만들지 않는다
    code = (f"import run_windows as r; from pathlib import Path; r.WORKSPACE = Path(r'{WORKSPACE}'); "
            f"r.configure_environment(); raise SystemExit(r.serve({port}))")
    log = open(HERE / 'transcribe-server.log', 'ab')
    server = subprocess.Popen([sys.executable, '-B', '-c', code], cwd=APP, stdout=log, stderr=log)
    try:
        # 서버가 뜰 때까지 최대 약 240번(1초 간격) /api/config 로 확인하고, 응답의 작업 토큰을 받는다
        for _ in range(240):
            try:
                token = call(base, '/api/config')['token']
                break
            except OSError:
                time.sleep(1)
        else:
            raise SystemExit('앱 서버가 뜨지 않았다(transcribe-server.log)')
        # 첫 업로드는 batch_id '' 로 새 묶음을 만들고, 이후 파일은 그 묶음에 더한다(파일마다 요청 하나)
        # 주의: 첫 파일이 거절되면 reply['batch'] 가 None 이라 다음 줄에서 TypeError 로 멈춘다
        batch_id = ''
        for path in clips:
            body, kind = multipart(path, batch_id)
            reply = call(base, '/api/uploads', body, token, kind)
            if reply['rejected']:
                print('rejected', reply['rejected'], flush=True)
            batch_id = reply['batch']['id']
        # 음성 인식 Large(turbo), 생성 범위 '자막만'으로 시작한다. 30초마다 묶음 상태를 확인한다
        call(base, f'/api/batches/{batch_id}/start', dict(model='turbo', output_stage='subtitles'), token)
        began = time.time()
        while (state := call(base, f'/api/batches/{batch_id}')['state']) not in DONE_STATES:
            print(f'{time.time() - began:.0f}s', state, flush=True)
            time.sleep(30)
        print('batch', state, flush=True)
    finally:
        server.terminate()
        server.wait(60)
    dump({path.stem for path in clips})


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8790)
    main(parser.parse_args().port)
