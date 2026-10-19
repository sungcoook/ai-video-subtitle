"""Isolated Chrome: real API/SSE control, gated synthetic decoder, safe reset."""
import json
import base64
import os
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
import numpy as np

from backend.app.config import ROOT,Settings
from backend.app.main import create_app
from backend.app.store import Store
from backend.app.checkpoints import Checkpoints,digest_file
from backend.app.worker import Worker
from scripts.cdp import CDP
from tests.browser_integration import wait_url


def make_app():
    settings=Settings()
    if not settings.root.is_relative_to(ROOT/'test_runs'):raise RuntimeError('QA isolation required')
    settings.uploads.mkdir(parents=True)
    source=settings.uploads/'browser-control.mp4';source.write_bytes(b'synthetic source, not played')
    store=Store(settings.data/'workspace.sqlite3')
    bid=store.register([dict(id='browser-control',name='control.mp4',relative_path='control.mp4',path=source,digest='fixture',duration=8)])
    # Keep draft initially; provide the same prepared payload after start, so no
    # media decoder or actual ASR is involved in UI/control tests.
    release=threading.Event();calls=[]
    class Model:
        feature_extractor=SimpleNamespace(time_per_frame=.01)
        max_length=448
        def transcribe(self,audio,**options):
            offset=int(audio[0]);calls.append(offset)
            def generate():
                for begin in (0,2,4):
                    if begin*16000<offset:continue
                    if begin>offset/16000 and not release.wait(15):raise RuntimeError('QA gate timeout')
                    yield SimpleNamespace(seek=round((begin-offset/16000)*100),start=begin-offset/16000,
                        end=begin-offset/16000+1,text=f'Caption {begin}.',words=None,tokens=[begin+10],temperature=0)
            return generate(),SimpleNamespace(duration=len(audio)/16000)
    model=Model();app=create_app(settings,model_factory=lambda _:model)
    original_prepare=Checkpoints.prepare
    def prepare(service,model,job,payload):
        if job['id']!='browser-control':return original_prepare(service,model,job,payload)
        folder=service.root/job['id'];folder.mkdir(parents=True,exist_ok=True)
        if payload['status']=='initialized':
            np.save(folder/'audio.npy',np.arange(96000,dtype=np.float32),allow_pickle=False)
            payload.update(status='prepared',chunks=[dict(start=0,end=32000),dict(start=64000,end=128000)],
                samples=96000,audio_sha256=digest_file(folder/'audio.npy'))
            service.write(job['id'],payload)
        return np.load(folder/'audio.npy',mmap_mode='r',allow_pickle=False)
    # Only this isolated server process is patched, never the application files.
    Checkpoints.prepare=prepare
    @app.get('/qa/info')
    def info():return dict(batch_id=bid,calls=calls)
    @app.post('/qa/release')
    def release_gate():release.set();return dict(ok=True)
    @app.post('/qa/block')
    def block_gate():release.clear();return dict(ok=True)
    @app.middleware('http')
    async def ready_models(request,call_next):
        response=await call_next(request)
        return response
    return app


def run():
    folder=ROOT/'test_runs'/('generation-control-'+datetime.now().strftime('%Y%m%d-%H%M%S'));folder.mkdir()
    (folder/'terms.csv').write_text('incorrect,correct\n',encoding='utf-8-sig')
    env={**os.environ,'SUBTITLE_WORKSPACE_ROOT':str(folder),'SUBTITLE_TERM_DICTIONARY':str(folder/'terms.csv'),'PYTHONDONTWRITEBYTECODE':'1'}
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0);server=browser=cdp=None;checks=[]
    log=(folder/'server.log').open('wb');chrome=(folder/'chrome.log').open('wb');layouts={}
    def wait(expression):
        end=time.monotonic()+12
        while time.monotonic()<end:
            if cdp.evaluate('Boolean('+expression+')'):return
            time.sleep(.05)
        raise AssertionError(expression)
    def check(name,expression):
        assert cdp.evaluate(expression),name
        checks.append(name)
    try:
        server=subprocess.Popen([sys.executable,'-B','-X','utf8','-m','tests.generation_control_browser','--serve'],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=flags)
        info=wait_url('http://127.0.0.1:8788/qa/info',seconds=12)
        browser=subprocess.Popen(['C:/Program Files/Google/Chrome/Application/chrome.exe','--headless=new','--disable-gpu','--no-first-run',
            '--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--remote-debugging-port=9294',
            '--user-data-dir='+str(folder/'profile'),'about:blank'],stdout=chrome,stderr=chrome,creationflags=flags)
        tabs=wait_url('http://127.0.0.1:9294/json',seconds=8);cdp=CDP(next(t for t in tabs if t['type']=='page')['webSocketDebuggerUrl'])
        cdp.call('Page.enable');cdp.call('Runtime.enable');cdp.call('Network.enable');cdp.call('Network.setCacheDisabled',{'cacheDisabled':True})
        cdp.call('Page.navigate',{'url':'http://127.0.0.1:8788/'})
        wait("typeof state!=='undefined'&&state.config&&!state.busy")
        cdp.evaluate("window.confirm=()=>true;state.config.models.forEach(m=>m.available=true);openBatch("+json.dumps(info['batch_id'])+")")
        wait('state.batch&&!state.busy&&!state.loading')
        cdp.evaluate('state.config.models.forEach(m=>m.available=true);updateControls()')
        check('draft_buttons',"$('start-label').textContent==='자막 생성 시작'&&!$('start').disabled&&$('generation-control').disabled")
        cdp.evaluate("$('start').click()")
        wait("state.batch?.jobs[0].state==='processing'&&!state.busy")
        wait("state.batch?.jobs[0].processed===1")
        check('running_buttons',"$('start-label').textContent==='자막 생성 중'&&$('start').disabled&&!$('generation-control').disabled")
        cdp.evaluate("$('generation-control').click()")
        wait("state.batch?.state==='stop_requested'&&!state.busy")
        check('pending_buttons',"$('start-label').textContent==='일시중지 처리 중'&&$('start').disabled&&$('generation-control').disabled")
        cdp.evaluate("api('/qa/release',{method:'POST'})")
        wait("state.batch?.state==='stopped'")
        wait("state.result?.job.state==='stopped'&&!state.loading")
        check('paused_status_not_waiting',"$('subtitle-body').textContent.includes('일시중지했습니다')&&$('elapsed').textContent==='일시중지됨'")
        check('stopped_buttons',"$('start-label').textContent==='재시작'&&!$('start').disabled&&$('generation-control-label').textContent==='작업 초기화'&&!$('generation-control').disabled")
        cdp.evaluate("window.beforeReconnect=state.batch;state.source.close();connectEvents()")
        wait("state.batch!==beforeReconnect&&state.batch?.state==='stopped'")
        check('sse_reconnect_preserves_buttons',"$('start-label').textContent==='재시작'&&!$('generation-control').disabled")
        cdp.call('Page.reload',{'ignoreCache':True})
        wait("typeof state!=='undefined'&&state.batch?.state==='stopped'&&!state.busy&&!state.loading")
        check('reload_preserves_stopped',"$('start-label').textContent==='재시작'&&!$('start').disabled")
        cdp.evaluate("window.confirm=()=>true;api('/qa/block',{method:'POST'})")
        cdp.evaluate("$('start').click()")
        wait("state.batch?.state==='running'&&!state.busy")
        wait("state.batch?.jobs[0].state==='processing'")
        wait("(async()=>{const r=await api('/qa/info');return r.calls.length===2;})()")
        check('resume_range',"(async()=>{const r=await api('/qa/info');return JSON.stringify(r.calls)==='[0,32000]';})()")
        cdp.evaluate("$('generation-control').click()")
        wait("state.batch?.state==='stop_requested'&&!state.busy")
        cdp.evaluate("api('/qa/release',{method:'POST'})")
        wait("state.batch?.state==='stopped'")
        # Reproduce a stale sheet lacking the new wrapper rules, then restore.
        before=cdp.evaluate("(()=>{window.qaRules=[];for(const sheet of document.styleSheets)for(const rule of sheet.cssRules)if(rule.selectorText?.includes('generation-controls')){qaRules.push([rule,rule.style.cssText]);rule.style.cssText='';}const a=$('start').getBoundingClientRect(),b=$('generation-control').getBoundingClientRect();return {topA:a.top,topB:b.top,display:getComputedStyle(document.querySelector('.generation-controls')).display};})()")
        assert before['topB']>before['topA'],before
        checks.append('missing_grid_rules_reproduces_vertical_stack')
        cdp.evaluate('qaRules.forEach(([rule,text])=>rule.style.cssText=text)')
        layouts['without_grid_rules']=before
        for width in (1920,1366,1024,768,390):
            cdp.call('Emulation.setDeviceMetricsOverride',{'width':width,'height':900,'deviceScaleFactor':1,'mobile':False})
            check('layout_'+str(width),"(()=>{const a=$('start').getBoundingClientRect(),b=$('generation-control').getBoundingClientRect();return Math.abs(a.width-b.width)<1&&Math.abs(a.height-b.height)<1&&Math.abs(a.top-b.top)<1&&a.right<=b.left&&document.documentElement.scrollWidth<=innerWidth+1;})()")
            layouts[str(width)]=cdp.evaluate("(()=>{const p=document.querySelector('.generation-controls'),s=getComputedStyle(p),a=$('start').getBoundingClientRect(),b=$('generation-control').getBoundingClientRect();return {display:s.display,columns:s.gridTemplateColumns,gap:s.gap,left:{x:a.x,y:a.y,width:a.width,height:a.height},right:{x:b.x,y:b.y,width:b.width,height:b.height}};})()")
        cdp.call('Emulation.setDeviceMetricsOverride',{'width':1366,'height':900,'deviceScaleFactor':1,'mobile':False})
        (folder/'buttons.png').write_bytes(base64.b64decode(cdp.call('Page.captureScreenshot',{'format':'png'})['data']))
        cdp.evaluate("window.confirm=()=>false;$('generation-control').click()")
        wait('!state.busy')
        check('reset_cancel_keeps_batch',"state.batch?.state==='stopped'")
        cdp.evaluate("window.confirm=()=>true;$('generation-control').click()")
        wait('!state.batch&&!state.busy')
        check('reset_success_returns_draft',"$('start-label').textContent==='자막 생성 시작'&&$('generation-control').disabled&&!localStorage.getItem('subtitle-batch')")
        check('server_history_empty',"(async()=>{return (await api('/api/batches')).length===0;})()")
        exceptions=[e for e in cdp.events if e.get('method')=='Runtime.exceptionThrown']
        assert not exceptions, 'Unhandled JavaScript exceptions'
        checks.append('no_unhandled_js_exceptions')
        report=dict(checks=checks,layouts=layouts,call_ranges='0 -> 32000; synthetic decoder',actual_whisper=False,production_data_changed=False)
        (folder/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(dict(folder=str(folder),passed=len(checks)),ensure_ascii=True))
    finally:
        if cdp:cdp.close()
        for process in (browser,server):
            if process and process.poll() is None:process.terminate();process.wait(timeout=10)
        log.close();chrome.close()


if __name__=='__main__':
    if '--serve' in sys.argv:
        import uvicorn
        uvicorn.run(make_app(),host='127.0.0.1',port=8788,access_log=False)
    else:run()
