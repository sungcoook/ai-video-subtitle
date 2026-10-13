"""Explicit local integration test, using only the user-authorized test_video.mp4.

Outputs stay in a separate run directory. Never prints subtitle text.
"""
import argparse
import hashlib
import json
import time
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.config import ROOT, Settings
from backend.app.main import create_app


def run(model='small', render=True, interval_seconds=None):
    source = ROOT / 'test_video.mp4'
    original_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    originals = {str(p.relative_to(ROOT)): (p.stat().st_size, p.stat().st_mtime_ns)
                 for p in (ROOT / 'result').glob('*') if p.is_file()}
    run_root = ROOT / 'test_runs' / datetime.now().strftime('%Y%m%d-%H%M%S')
    run_root.mkdir(parents=True, exist_ok=False)
    settings = Settings(root=run_root)
    print('RUN_DIRECTORY', run_root, flush=True)
    report = {'model': model, 'interval_seconds': interval_seconds, 'steps': {}, 'run_directory': str(run_root)}
    with TestClient(create_app(settings), raise_server_exceptions=False) as client:
        config = client.get('/api/config').json()
        headers = {'X-Workspace-Token': config['token']}
        with source.open('rb') as media:
            response = client.post('/api/uploads', headers=headers,
                                   files=[('files', ('test_video.mp4', media, 'video/mp4'))],
                                   data={'relative_paths': '["test_video.mp4"]'})
        assert response.status_code == 200, 'Upload failed'
        batch = response.json()['batch']
        assert batch and response.json()['accepted'] == 1
        assert batch['jobs'][0]['state'] == 'waiting'
        report['steps']['upload_without_inference'] = True
        bid, jid = batch['id'], batch['jobs'][0]['id']
        report['batch_id'], report['job_id'] = bid, jid
        response = client.post(f'/api/batches/{bid}/start', headers=headers,
                               json={'model': model, 'interval_seconds': interval_seconds})
        assert response.status_code == 200, response.text
        print('INFERENCE_STARTED', model, flush=True)
        deadline, last, snapshots = time.monotonic() + 7200, -1, []
        while time.monotonic() < deadline:
            batch = client.get(f'/api/batches/{bid}').json()
            job = batch['jobs'][0]
            value = round(job['progress'] * 100)
            if value != last:
                print('PROGRESS', value, job['state'], flush=True)
                snapshots.append({'progress': job['progress'], 'state': job['state'], 'processed': job['processed']})
                last = value
            assert job['state'] != 'processing' or job['progress'] < 1
            if batch['state'] != 'running':
                break
            time.sleep(1)
        assert batch['state'] == 'completed', 'Inference failed or timed out; see isolated run database'
        report['steps']['real_inference'] = True
        report['steps']['progress_and_completion'] = True
        report['progress_snapshots'] = snapshots
        result = client.get(f'/api/videos/{jid}/subtitles').json()
        assert result['segments'], 'No recognized speech in test video'
        report['segment_count'] = len(result['segments'])
        report['recognition_segment_count'] = len(result['recognition_original'])
        report['segmentation_timing'] = result['job']['segmentation_timing']
        assert result['job']['interval_seconds'] == interval_seconds
        if interval_seconds is not None:
            from backend.app.segmentation import regroup
            reconstructed, _ = regroup(result['recognition_original'], interval_seconds)
            assert [(s['start'],s['end'],s['original_text']) for s in result['segments']] == [
                (s['start'],s['end'],s['text']) for s in reconstructed]
            report['steps']['interval_regroup_and_raw_preservation'] = True
        before = result['segments']
        first = before[0]
        changed = first['saved_text'] + ' [검수 테스트]'
        saved = client.put(f'/api/videos/{jid}/subtitles', headers=headers,
                           json={'revision': result['job']['revision'], 'changes': [{'id': first['id'], 'text': changed}]})
        assert saved.status_code == 200, 'Save failed'
        saved_result = saved.json()
        after = saved_result['segments']
        assert before[0]['original_text'] == after[0]['original_text']
        assert after[0]['saved_text'] == changed
        assert len(before) == len(after)
        assert all(a['id'] == b['id'] and a['start'] == b['start'] and a['end'] == b['end']
                   for a, b in zip(before, after))
        assert all(a['saved_text'] == b['saved_text'] for a, b in zip(before[1:], after[1:]))
        report['steps']['edit_save_and_original_preservation'] = True
        report['steps']['comparison_data_alignment'] = True
        for fmt in ('txt', 'srt'):
            response = client.get(f'/api/videos/{jid}/download?format={fmt}')
            assert response.status_code == 200
            assert changed in response.content.decode('utf-8-sig')
            (run_root / f'edited.{fmt}').write_bytes(response.content)
            report['steps'][fmt + '_download'] = True
        config = client.get('/api/config').json()
        if render and config['ffmpeg']['available']:
            response = client.post(f'/api/videos/{jid}/render', headers=headers,
                                   json={'revision': saved_result['job']['revision']})
            assert response.status_code == 200, 'Render request failed'
            rid = response.json()['id']
            print('RENDER_STARTED', flush=True)
            deadline = time.monotonic() + 7200
            while time.monotonic() < deadline:
                rendered = client.get(f'/api/renders/{rid}').json()
                if rendered['state'] in ('completed', 'failed'):
                    break
                time.sleep(1)
            assert rendered['state'] == 'completed', 'Render failed'
            response = client.get(f'/api/renders/{rid}/download')
            assert response.status_code == 200 and len(response.content) > 1000
            (run_root / 'edited_subtitled.mp4').write_bytes(response.content)
            report['steps']['mp4_render_and_download'] = True
            report['render_id'] = rid
        else:
            report['steps']['mp4_render_and_download'] = 'unverified: FFmpeg unavailable' if render else 'not requested'
        report['revision'] = saved_result['job']['revision']
    # Restart the app against the same isolated database.
    with TestClient(create_app(settings)) as client:
        restored = client.get(f'/api/videos/{jid}/subtitles').json()
        assert restored['segments'][0]['saved_text'] == changed
        assert restored['segments'][0]['original_text'] == before[0]['original_text']
        report['steps']['restart_persistence'] = True
    assert hashlib.sha256(source.read_bytes()).hexdigest() == original_hash
    assert originals == {str(p.relative_to(ROOT)): (p.stat().st_size, p.stat().st_mtime_ns)
                         for p in (ROOT / 'result').glob('*') if p.is_file()}
    report['steps']['original_files_preserved'] = True
    (run_root / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('INTEGRATION_COMPLETE', json.dumps(report['steps'], ensure_ascii=True), flush=True)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', choices=['small','medium','large-v3','turbo'], default='small')
    parser.add_argument('--no-render', action='store_true')
    parser.add_argument('--interval', type=float, default=None)
    args = parser.parse_args()
    run(args.model, not args.no_render, args.interval)
