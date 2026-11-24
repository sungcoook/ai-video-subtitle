"""비교 실험의 자막 고정: 잘라 둔 구간을 앱(현재 커밋)으로 '자막'까지 한 번만 처리하고 스냅숏을 저장한다(README §2.1).

사용: bangul-subtitle-windows/.venv/Scripts/python.exe -I -X utf8 finetuning/compare/scripts/transcribe.py [--port 8790]
처리:
  1) 앱을 별도 작업 폴더(compare/app-workspace)로 127.0.0.1:<port> 에 띄운다. 평소 작업 폴더·서버와 섞이지 않는다.
  2) snapshots/ 에 없는 clips/*.mp4 를 한 묶음으로 올리고 처리 범위 subtitles, 음성 인식 turbo 로 시작한다.
  3) 묶음이 끝나면 영상마다 앱의 capture_source 로 자막 스냅숏을 만들어 snapshots/<구간>.json 에 쓴다.
     목차는 만들지 않는다(chapters=None → 문제 생성이 구간 전체를 목차 하나로 쓴다). CPU 목차 제목이 구간당 28분 걸려서다.
출력: snapshots/<구간>.json = {clip, source, chapters, seconds}. Git 제외(강의 자막 원문).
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

HERE = Path(__file__).resolve().parents[1]
APP = HERE.parents[1] / 'bangul-subtitle-windows'
WORKSPACE = HERE / 'app-workspace'
DONE_STATES = ('completed', 'partial', 'failed', 'interrupted')


def call(base, path, body=None, token=None, content_type='application/json'):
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
    """작업 폴더 DB → snapshots/<구간>.json. 목차가 끝나지 않은 영상은 이유를 찍고 건너뛴다."""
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
    (HERE / 'snapshots').mkdir(exist_ok=True)
    clips = sorted(path for path in (HERE / 'clips').glob('*.mp4') if not (HERE / 'snapshots' / f'{path.stem}.json').exists())
    if not clips:
        print('all clips already have snapshots')
        return
    base = f'http://127.0.0.1:{port}'
    code = (f"import run_windows as r; from pathlib import Path; r.WORKSPACE = Path(r'{WORKSPACE}'); "
            f"r.configure_environment(); raise SystemExit(r.serve({port}))")
    log = open(HERE / 'transcribe-server.log', 'ab')
    server = subprocess.Popen([sys.executable, '-B', '-c', code], cwd=APP, stdout=log, stderr=log)
    try:
        for _ in range(240):
            try:
                token = call(base, '/api/config')['token']
                break
            except OSError:
                time.sleep(1)
        else:
            raise SystemExit('앱 서버가 뜨지 않았다(transcribe-server.log)')
        batch_id = ''
        for path in clips:
            body, kind = multipart(path, batch_id)
            reply = call(base, '/api/uploads', body, token, kind)
            if reply['rejected']:
                print('rejected', reply['rejected'], flush=True)
            batch_id = reply['batch']['id']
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
