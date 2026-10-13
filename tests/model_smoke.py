"""Real Large/Turbo inference on a short clip of the authorized test video."""
import json
import subprocess
import time
from datetime import datetime

from fastapi.testclient import TestClient
from backend.app.config import ROOT, Settings
from backend.app.main import create_app


def run():
    settings=Settings()
    root=ROOT/'test_runs'/('models-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
    root.mkdir(parents=True,exist_ok=False)
    clip=root/'sample-clip.mp4'
    subprocess.run([settings.ffmpeg(),'-hide_banner','-loglevel','error','-nostdin','-n',
        '-i',str(ROOT/'test_video.mp4'),'-t','15','-map','0:v:0','-map','0:a:0?',
        '-c','copy',str(clip)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    report={}
    with TestClient(create_app(Settings(root=root)),raise_server_exceptions=False) as client:
        config=client.get('/api/config').json()
        headers={'X-Workspace-Token':config['token']}
        for model in ['large-v3','turbo']:
            with clip.open('rb') as media:
                response=client.post('/api/uploads',headers=headers,files=[('files',('sample-clip.mp4',media,'video/mp4'))])
            assert response.status_code==200
            batch=response.json()['batch']
            started=client.post(f"/api/batches/{batch['id']}/start",headers=headers,json={'model':model})
            assert started.status_code==200, 'Model start failed'
            print('MODEL_SMOKE_STARTED',model,flush=True)
            deadline=time.monotonic()+1800
            while time.monotonic()<deadline:
                batch=client.get(f"/api/batches/{batch['id']}").json()
                if batch['state']!='running':
                    break
                time.sleep(1)
            assert batch['state']=='completed', 'Model inference failed'
            result=client.get(f"/api/videos/{batch['jobs'][0]['id']}/subtitles").json()
            assert len(result['segments'])>0, 'No segments recognized'
            report[model]={'completed':True,'segment_count':len(result['segments']),'job_id':batch['jobs'][0]['id']}
            print('MODEL_SMOKE_COMPLETE',model,'segments',len(result['segments']),flush=True)
    (root/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print('MODEL_SMOKE_REPORT',root/'report.json',flush=True)


if __name__=='__main__':
    run()
