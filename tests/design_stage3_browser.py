"""Left panel QA using synthetic queue state; no inference or production data changes."""
import base64
import hashlib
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
    root=ROOT/'test_runs'/('design-stage3-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
    root.mkdir(parents=True)
    asset=ROOT/'frontend/images/bangwooli_header.png'
    assert hashlib.sha256(asset.read_bytes()).digest()==hashlib.sha256((ROOT/'references/bangwooli_header.png').read_bytes()).digest()
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
    env={**os.environ,'SUBTITLE_WORKSPACE_ROOT':str(root),'PYTHONDONTWRITEBYTECODE':'1'}
    server=subprocess.Popen([sys.executable,'-B','-X','utf8','-m','uvicorn','backend.app.main:app',
        '--host','127.0.0.1','--port','8765','--no-access-log'],cwd=ROOT,env=env,
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
    browser,cdp=None,None
    checks=['character_asset_unmodified']
    try:
        wait_url('http://127.0.0.1:8765/api/config')
        browser=subprocess.Popen(['C:/Program Files/Google/Chrome/Application/chrome.exe','--headless=new',
            '--disable-gpu','--no-first-run','--disable-background-networking','--disable-component-update',
            '--disable-sync','--remote-debugging-port=9233',f'--user-data-dir={root / "browser-profile"}','about:blank'],
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
        tabs=wait_url('http://127.0.0.1:9233/json')
        cdp=CDP(next(t for t in tabs if t['type']=='page')['webSocketDebuggerUrl'])
        cdp.call('Page.enable');cdp.call('Runtime.enable')
        cdp.call('Page.navigate',{'url':'http://127.0.0.1:8765/'})
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            if cdp.evaluate("typeof state!=='undefined'&&state.config&&!state.busy&&document.querySelector('.brand-character').complete&&document.querySelector('.brand-character').naturalWidth>0"):
                break
            time.sleep(.1)
        else:raise RuntimeError('Header did not load')
        assert cdp.evaluate("(async()=>{await document.fonts.ready;return [...document.fonts].some(f=>f.family.includes('Pretendard')&&f.status==='loaded')})()")
        assert cdp.evaluate("document.querySelector('.brand h1').textContent==='AI 자막 워크스페이스'&&document.querySelector('.brand .subtitle').textContent.includes('교육영상')")
        assert cdp.evaluate("document.getElementById('connection-text').textContent==='서버 연결됨'&&document.querySelector('.connection-status').getAttribute('aria-live')==='polite'")
        checks.append('brand_font_and_live_connection_loaded')
        cdp.evaluate("state.source?.close();state.batch={id:'layout-fixture',state:'draft',completed:0,failed:0,progress:0,jobs:Array.from({length:24},(_,i)=>({id:'fixture-'+i,position:i,name:'training-video-'+String(i+1).padStart(2,'0')+'.mp4',relative_path:'folder/training-video-'+String(i+1).padStart(2,'0')+'.mp4',state:i===7?'failed':'waiting',error:i===7?'Synthetic failure state':'',progress:0}))};state.selected='fixture-0';renderQueue();renderProgress();updateControls()")
        for width,height in [(1440,900),(1280,768),(1920,1080),(480,768),(360,768)]:
            cdp.call('Emulation.setDeviceMetricsOverride',{'width':width,'height':height,'deviceScaleFactor':1,'mobile':False})
            time.sleep(.15)
            assert cdp.evaluate('document.documentElement.scrollWidth<=innerWidth')
            metrics=cdp.evaluate("(()=>{const box=s=>document.querySelector(s).getBoundingClientRect(),p=box('.setup'),q=box('#queue'),g=box('.progress-section'),start=box('#start');return {panelBottom:p.bottom,queueTop:q.top,queueBottom:q.bottom,queueHeight:q.height,progressBottom:g.bottom,startBottom:start.bottom,scrollable:document.getElementById('queue').scrollHeight>q.height}})()")
            print('LAYOUT',width,metrics,flush=True)
            if width>=1280:
                assert metrics['queueBottom']<=metrics['panelBottom']+1
                assert metrics['queueHeight']>=84
                assert metrics['startBottom']<metrics['progressBottom']<metrics['queueTop']
                assert cdp.evaluate("document.getElementById('start').getBoundingClientRect().bottom<=document.querySelector('.settings-section').getBoundingClientRect().bottom")
                assert metrics['progressBottom']<height
                assert cdp.evaluate("document.getElementById('interval-select').getBoundingClientRect().bottom<=document.querySelector('.settings-body').getBoundingClientRect().bottom+1")
            assert metrics['scrollable']
            shot=cdp.call('Page.captureScreenshot',{'format':'png','captureBeyondViewport':False})
            (root/f'left-panel-{width}x{height}.png').write_bytes(base64.b64decode(shot['data']))
            checks.append(f'left_panel_layout_{width}x{height}')
        cdp.call('Emulation.setDeviceMetricsOverride',{'width':1280,'height':768,'deviceScaleFactor':1,'mobile':False})
        assert cdp.evaluate("(()=>{const q=document.getElementById('queue');q.scrollTop=180;const before=q.scrollTop;renderQueue();return before>0&&q.scrollTop===before})()")
        assert cdp.evaluate("document.querySelector('.queue-name[aria-current=true]')!==null&&document.querySelector('.status.failed')!==null&&document.querySelector('.retry')!==null")
        checks.append('queue_scroll_preserved_selected_and_failed_states')
        assert cdp.evaluate("(()=>{const buttons=[...document.querySelectorAll('#models button')];for(const b of buttons.filter(b=>!b.disabled)){b.click();if(b.getAttribute('aria-checked')!=='true')return false;}return buttons.length===4})()")
        cdp.evaluate("document.getElementById('interval-select').value='custom';document.getElementById('interval-select').dispatchEvent(new Event('change'));document.getElementById('interval-custom').value='7.5';document.getElementById('interval-custom').dispatchEvent(new Event('input'))")
        assert cdp.evaluate("!document.getElementById('interval-custom-wrap').hidden&&intervalValue()===7.5")
        cdp.evaluate("document.getElementById('interval-custom').value='0';document.getElementById('interval-custom').dispatchEvent(new Event('input'))")
        assert cdp.evaluate("document.getElementById('start').disabled")
        cdp.evaluate("document.getElementById('interval-select').value='auto';document.getElementById('interval-select').dispatchEvent(new Event('change'))")
        assert cdp.evaluate("document.getElementById('interval-custom-wrap').hidden&&intervalValue()===null")
        checks.append('four_models_and_custom_interval_validation')
        cdp.evaluate("document.querySelector('.upload-guide').open=true")
        assert cdp.evaluate("document.getElementById('limits').offsetHeight>0&&document.querySelector('.queue-section').getBoundingClientRect().bottom<=document.querySelector('.setup').getBoundingClientRect().bottom+1")
        checks.append('expanded_upload_guide_keeps_queue_visible')
        cdp.evaluate("document.querySelector('.upload-guide').open=false;state.batch.state='running';state.batch.jobs[0].state='processing';state.batch.jobs[0].progress=.42;state.batch.jobs[0].started=Date.now()/1000-20;renderQueue();renderProgress();updateControls()")
        assert cdp.evaluate("document.getElementById('current-percent').textContent==='42%'&&document.getElementById('choose-files').disabled&&document.getElementById('interval-select').disabled&&document.querySelector('.status.processing')!==null")
        checks.append('synthetic_processing_progress_and_control_lock')
        shot=cdp.call('Page.captureScreenshot',{'format':'png','captureBeyondViewport':False})
        (root/'left-panel-processing-1280x768.png').write_bytes(base64.b64decode(shot['data']))
        assert not [e for e in cdp.events if e.get('method')=='Runtime.exceptionThrown']
        checks.append('no_javascript_runtime_exceptions')
        (root/'report.json').write_text(json.dumps({'stage':3,'checks':checks,'no_business_actions':True},indent=2),encoding='utf-8')
        print('DESIGN_STAGE3_PASS',json.dumps(checks),flush=True)
        print('REPORT',root/'report.json',flush=True)
    finally:
        if cdp:cdp.close()
        for process in [browser,server]:
            if process:
                process.terminate()
                try:process.wait(timeout=10)
                except subprocess.TimeoutExpired:process.kill()


if __name__=='__main__':run()
