"""Chrome delayed-network save QA, isolated data and synthetic captions only."""
import asyncio
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from backend.app.config import ROOT,Settings
from backend.app.main import create_app
from backend.app.store import Store
from scripts.cdp import CDP
from tests.browser_integration import wait_url


def make_app():
    settings=Settings()
    if not settings.root.is_relative_to(ROOT/'test_runs'):raise RuntimeError('Isolated workspace required')
    store=Store(settings.data/'workspace.sqlite3')
    bid=store.register([dict(id='save-qa',name='qa.mp4',relative_path='qa.mp4',
        path=settings.root/'unused.mp4',digest='fixture',duration=3)])
    store.start(bid,'small');store.complete('save-qa',[dict(start=0,end=2,text='타자마 테스트 문장')]);store.finish_batch(bid)
    app=create_app(settings,model_factory=lambda _:None)
    @app.post('/qa/worker-fault')
    def worker_fault():
        with app.state.worker.activity_lock:
            app.state.worker.fault={'message':'QA DB 장애'}
        return {'ok':True}
    @app.middleware('http')
    async def delayed_save(request,call_next):
        if request.method=='PUT' and request.url.path.endswith('/subtitles'):
            await asyncio.sleep(.7)
            mode=request.headers.get('x-qa-save-mode')
            if mode=='fail':
                from starlette.responses import JSONResponse
                return JSONResponse({'detail':'QA 저장 실패'},503)
            if mode=='conflict':
                # A real competing revision, not only a synthetic 409 response.
                result=request.app.state.store.result('save-qa')
                request.app.state.store.save('save-qa',result['job']['revision'],[])
        return await call_next(request)
    return app


def run():
    folder=ROOT/'test_runs'/('stability-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
    folder.mkdir();(folder/'terms.csv').write_text('incorrect,correct\n타자마,파자마\n',encoding='utf-8-sig')
    env={**os.environ,'SUBTITLE_WORKSPACE_ROOT':str(folder),'SUBTITLE_TERM_DICTIONARY':str(folder/'terms.csv'),'PYTHONDONTWRITEBYTECODE':'1'}
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0);server=browser=cdp=None;checks=[]
    log=(folder/'server.log').open('wb');browserlog=(folder/'chrome.log').open('wb')
    try:
        server=subprocess.Popen([sys.executable,'-B','-X','utf8','-m','tests.stability_browser','--serve'],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=flags)
        wait_url('http://127.0.0.1:8773/api/config',seconds=10)
        browser=subprocess.Popen(['C:/Program Files/Google/Chrome/Application/chrome.exe',
            '--headless=new','--disable-gpu','--no-first-run','--disable-background-networking',
            '--disable-component-update','--disable-sync','--remote-debugging-port=9256',
            '--user-data-dir='+str(folder/'profile'),'about:blank'],stdout=browserlog,stderr=browserlog,creationflags=flags)
        tabs=wait_url('http://127.0.0.1:9256/json',seconds=8)
        cdp=CDP(next(t for t in tabs if t['type']=='page')['webSocketDebuggerUrl'])
        cdp.call('Page.enable');cdp.call('Page.navigate',{'url':'http://127.0.0.1:8773/'})
        def wait(expression):
            end=time.monotonic()+10
            while time.monotonic()<end:
                if cdp.evaluate(expression):return
                time.sleep(.05)
            raise AssertionError('Condition timeout: '+expression)
        def check(name,expression):
            assert cdp.evaluate(expression),name
            checks.append(name)
        wait("typeof state!=='undefined'&&state.result&&!state.loading&&!state.busy")
        cdp.evaluate("window.confirm=()=>true;window.qaMode='ok';window.putCount=0;window.realFetch=window.fetch;window.fetch=(url,options={})=>{if(options.method==='PUT'){putCount++;options.headers={...options.headers,'X-QA-Save-Mode':qaMode};}return realFetch(url,options);};window.typeText=text=>{const e=document.querySelector('textarea');e.value=text;e.dispatchEvent(new Event('input',{bubbles:true}));};")
        cdp.evaluate("$('edit').click();typeText('요청 당시 문장');void save();")
        wait('state.busy')
        cdp.evaluate("typeText('응답 대기 중 추가 문장');save();save();")
        wait('!state.busy')
        check('delayed_save_preserves_newer_input',"state.editing&&dirty()&&state.draft.values().next().value==='응답 대기 중 추가 문장'&&state.result.segments[0].saved_text==='요청 당시 문장'&&document.querySelector('textarea').value==='응답 대기 중 추가 문장'")
        check('duplicate_save_blocked','putCount===1')
        cdp.evaluate("qaMode='fail';void save();");wait('state.busy');wait('!state.busy')
        check('failed_save_keeps_draft',"state.editing&&dirty()&&document.querySelector('textarea').value==='응답 대기 중 추가 문장'")
        cdp.evaluate("qaMode='ok';window.countBefore=putCount;document.querySelector('textarea').dispatchEvent(new CompositionEvent('compositionstart',{bubbles:true}));save();")
        check('composition_start_defers_save',"putCount===countBefore&&!state.busy&&document.querySelector('textarea').dataset.composing==='true'")
        cdp.evaluate("document.querySelector('textarea').dispatchEvent(new CompositionEvent('compositionend',{bubbles:true}));void save();")
        wait('state.busy')
        cdp.evaluate("window.composingInput=document.querySelector('textarea');composingInput.dispatchEvent(new CompositionEvent('compositionstart',{bubbles:true}));typeText('응답 중 한글 조합');")
        wait('!state.busy')
        check('response_does_not_replace_composing_input',"document.querySelector('textarea')===composingInput&&composingInput.dataset.composing==='true'&&composingInput.value==='응답 중 한글 조합'&&dirty()")
        cdp.evaluate("composingInput.dispatchEvent(new CompositionEvent('compositionend',{bubbles:true}));qaMode='conflict';void save();")
        wait('state.busy');wait('!state.busy')
        check('real_revision_conflict_keeps_draft',"state.editing&&dirty()&&document.querySelector('textarea').value==='응답 중 한글 조합'")
        cdp.evaluate("$('cancel').click()")
        check('cancel_restores_last_known_saved_baseline','!state.editing&&!dirty()')
        cdp.evaluate("loadResult(state.selected)");wait('!state.loading')
        cdp.evaluate("$('edit').click();typeText('조합 시작 전 저장');qaMode='ok';void save();")
        wait('state.busy')
        cdp.evaluate("window.pendingIME=document.querySelector('textarea');pendingIME.dispatchEvent(new CompositionEvent('compositionstart',{bubbles:true}));")
        wait('!state.busy')
        check('composition_without_input_preserves_structural_draft',"state.editing&&SegmentEditor.active()&&document.querySelector('textarea')===pendingIME")
        cdp.evaluate("pendingIME.dispatchEvent(new CompositionEvent('compositionend',{bubbles:true}));SegmentEditor.timeEdit(state.result.segments[0].id)")
        check('structural_actions_available_after_composition',"Boolean(document.querySelector('dialog[open]'))&&SegmentEditor.active()")
        cdp.evaluate("document.querySelector('dialog[open]').close();$('cancel').click();$('edit').click();typeText('최종 저장 문장');qaMode='ok';void save();")
        wait('state.busy');wait('!state.busy')
        check('normal_save',"!state.editing&&!dirty()&&state.result.segments[0].saved_text==='최종 저장 문장'")
        for fmt in ('txt','srt','vtt','smi'):
            check('saved_'+fmt,"(async()=>{const r=await fetch('/api/videos/save-qa/download?format="+fmt+"');return r.ok&&(await r.text()).includes('최종 저장 문장');})()")
        cdp.evaluate("$('edit').click();typeText('타자마 문장');")
        wait("Boolean(document.querySelector('.review-hint'))")
        cdp.evaluate("document.querySelector('.review-hint').click()")
        check('dictionary_click_keeps_draft',"document.querySelector('textarea').value==='파자마 문장'&&dirty()")
        cdp.evaluate("$('cancel').click();showCompare()")
        check('original_compare','$(\'compare-dialog\').open&&state.changed.length===1')
        cdp.evaluate("$('close-compare').click();api('/qa/worker-fault',{method:'POST'})")
        wait("state.batch?.worker?.accepting===false")
        check('worker_fault_visible',"!$('progress-health').hidden&&$('progress-health').textContent==='QA DB 장애'&&$('start').disabled")
        report={'checks':checks,'physical_ime_tested':False,'network_delay_seconds':.7,'production_data_changed':False}
        (folder/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'folder':str(folder),'passed':len(checks),'checks':checks},ensure_ascii=True))
    finally:
        if cdp:cdp.close()
        for process in (browser,server):
            if process and process.poll() is None:process.terminate();process.wait(timeout=10)
        log.close();browserlog.close()


if __name__=='__main__':
    if '--serve' in sys.argv:
        import uvicorn
        uvicorn.run(make_app(),host='127.0.0.1',port=8773,access_log=False)
    else:run()
