"""Progress UI acceptance with synthetic states. No inference/server restart."""
import base64
import json
import os
import subprocess
import sys
import time
from datetime import datetime

from backend.app.config import ROOT
from scripts.cdp import CDP
from tests.browser_integration import wait_url


def run():
    root=ROOT/'test_runs'/('progress-ui-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
    root.mkdir()
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
    env={**os.environ,'SUBTITLE_WORKSPACE_ROOT':str(root),'PYTHONDONTWRITEBYTECODE':'1'}
    server=subprocess.Popen([sys.executable,'-B','-X','utf8','-m','uvicorn','backend.app.main:app','--host','127.0.0.1','--port','8765','--no-access-log'],
        cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
    browser,cdp=None,None;checks=[]
    def wait_for(expression):
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            if cdp.evaluate(expression):return
            time.sleep(.05)
        raise AssertionError('UI did not meet condition: '+expression)
    try:
        wait_url('http://127.0.0.1:8765/api/config')
        browser=subprocess.Popen(['C:/Program Files/Google/Chrome/Application/chrome.exe','--headless=new','--disable-gpu','--no-first-run',
            '--disable-background-networking','--disable-component-update','--disable-sync','--remote-debugging-port=9233',f'--user-data-dir={root/"browser-profile"}','about:blank'],
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
        tabs=wait_url('http://127.0.0.1:9233/json');cdp=CDP(next(t for t in tabs if t['type']=='page')['webSocketDebuggerUrl'])
        cdp.call('Page.enable');cdp.call('Runtime.enable')
        cdp.call('Emulation.setDeviceMetricsOverride',{'width':1280,'height':768,'deviceScaleFactor':1,'mobile':False})
        cdp.call('Page.navigate',{'url':'http://127.0.0.1:8765/'})
        cdp.call('Page.bringToFront')
        wait_for("typeof state!=='undefined'&&state.config&&!state.busy")
        cdp.evaluate("state.source?.close();state.batch={id:'demo',state:'running',completed:0,failed:0,progress:.02,jobs:[{id:'one',position:0,state:'processing',name:'긴 영상 시험.mp4',relative_path:'긴 영상 시험.mp4',progress:.02,started:Date.now()/1000-123}]};setConnected(true);renderQueue();renderProgress();updateControls();window.__percentages=[2];window.__observer=new MutationObserver(()=>window.__percentages.push(parseInt(document.getElementById('current-percent').textContent)));window.__observer.observe(document.getElementById('current-percent'),{childList:true});state.batch.progress=.18;state.batch.jobs[0].progress=.18;renderProgress()")
        wait_for("document.getElementById('current-percent').textContent==='18%'")
        values=cdp.evaluate("window.__percentages")
        assert values==list(range(2,19)),values
        assert cdp.evaluate("document.getElementById('current-progress').value===.18&&document.getElementById('overall-progress').value<=.18")
        time.sleep(1.1)
        assert cdp.evaluate("document.getElementById('current-percent').textContent==='18%'&&state.batch.jobs[0].progress===.18")
        checks.append('confirmed_2_to_18_every_integer_no_prediction_or_backend_progress_mutation')
        assert cdp.evaluate("document.getElementById('processing-stage-text').textContent==='한국어 자막 인식'&&document.getElementById('elapsed').textContent.includes('02:')&&document.getElementById('progress-health').textContent.includes('서버 응답 유지')")
        cdp.evaluate("ProgressStatus.connection(false);renderProgress()")
        assert cdp.evaluate("document.getElementById('progress-health').textContent.includes('단정할 수 없습니다')&&document.getElementById('processing-stage').dataset.active==='false'")
        checks.append('stage_elapsed_last_progress_received_and_disconnection_are_honest')
        cdp.evaluate("window.__observer.disconnect();state.batch.jobs[0].started=Date.now()/1000;state.batch.jobs[0].progress=0;state.batch.progress=0;setConnected(true);renderProgress()")
        assert cdp.evaluate("document.getElementById('current-percent').textContent==='0%'&&document.getElementById('processing-stage-text').textContent.includes('모델 준비')&&document.getElementById('processing-stage').title.includes('개별 공개하지 않아')")
        for phase,label in [('model_loading','모델 로딩'),('audio_analysis','음성 분석'),('transcription','자막 인식'),('saving','결과 저장')]:
            cdp.evaluate('state.batch.jobs[0].processing_phase='+json.dumps(phase)+";state.batch.jobs[0].phase_started=Date.now()/1000-10;setConnected(true);renderProgress()")
            assert cdp.evaluate('document.getElementById("processing-stage-text").textContent.includes('+json.dumps(label)+')&&document.getElementById("progress-health").textContent.includes("단계")')
        cdp.evaluate("delete state.batch.jobs[0].processing_phase;delete state.batch.jobs[0].phase_started")
        checks.append('server_reported_model_audio_recognition_saving_phases_and_stage_elapsed')
        cdp.evaluate("state.batch.jobs[0].progress=.99;state.batch.progress=.99;renderProgress()")
        wait_for("document.getElementById('current-percent').textContent==='99%'")
        assert cdp.evaluate("document.getElementById('processing-stage-text').textContent.includes('결과 정리')")
        cdp.evaluate("state.batch.jobs[0].state='completed';state.batch.jobs[0].progress=1;state.batch.progress=1;state.batch.state='completed';state.batch.completed=1;renderProgress()")
        wait_for("document.getElementById('current-percent').textContent==='100%'")
        assert cdp.evaluate("document.getElementById('processing-stage-text').textContent.includes('저장 완료')&&document.getElementById('processing-stage').dataset.active==='false'")
        checks.append('initial_processing_group_99_finalizing_100_only_when_completed')
        cdp.evaluate("state.batch.jobs[0].state='processing';state.batch.jobs[0].progress=.18;state.batch.jobs[0].started=Date.now()/1000-240;state.batch.jobs[0].processing_phase='transcription';state.batch.jobs[0].phase_started=Date.now()/1000-240;state.batch.jobs[0].progress_updated=Date.now()/1000-30;state.batch.state='running';state.batch.progress=.18;state.batch.completed=0;setConnected(true);renderProgress()")
        for width,height in [(1440,900),(1280,768),(1024,600),(480,768),(360,640)]:
            cdp.call('Emulation.setDeviceMetricsOverride',{'width':width,'height':height,'deviceScaleFactor':1,'mobile':False})
            assert cdp.evaluate("document.documentElement.scrollWidth<=innerWidth")
            if width>=1024:
                assert cdp.evaluate("document.getElementById('progress-health').getBoundingClientRect().bottom<=document.querySelector('.setup').getBoundingClientRect().bottom&&document.getElementById('queue').clientHeight>=80")
            shot=cdp.call('Page.captureScreenshot',{'format':'png','captureBeyondViewport':False});(root/f'progress-{width}x{height}.png').write_bytes(base64.b64decode(shot['data']))
        checks.append('five_viewports_status_queue_and_parameters_visible')
        cdp.evaluate("state.batch.state='partial';state.batch.jobs[0].state='failed';state.batch.jobs[0].progress=.18;state.batch.failed=1;renderProgress()")
        assert cdp.evaluate("document.getElementById('processing-stage-text').textContent.includes('영상 처리 실패')&&!document.getElementById('processing-stage-text').textContent.includes('저장 완료')")
        cdp.evaluate("state.batch={id:'next',state:'draft',jobs:[],progress:0,completed:0,failed:0};renderProgress();updateControls()")
        assert cdp.evaluate("document.getElementById('processing-stage').hidden&&document.getElementById('progress-health').hidden&&document.getElementById('current-percent').textContent==='—'&&getComputedStyle(document.getElementById('drop-zone')).display!=='none'")
        checks.append('failure_not_completion_and_new_batch_clears_animation_and_restores_upload')
        assert not [e for e in cdp.events if e.get('method')=='Runtime.exceptionThrown']
        checks.append('no_javascript_exceptions_no_actual_inference')
        (root/'report.json').write_text(json.dumps({'checks':checks,'integer_sequence':values,'server_restarted':False,'inference_run':False},indent=2),encoding='utf-8')
        print('PROGRESS_UI_PASS',root/'report.json',flush=True)
    finally:
        if cdp:cdp.close()
        for p in [browser,server]:
            if p:
                p.terminate()
                try:p.wait(timeout=10)
                except subprocess.TimeoutExpired:p.kill()


if __name__=='__main__':run()
