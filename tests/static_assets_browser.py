"""Fresh offline-DNS Chrome; root/mounted URL, assets and existing workflows."""
import base64
import json
import os
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from datetime import datetime
from urllib.parse import urlsplit
from backend.app.config import ROOT, Settings
from backend.app.main import create_app
from backend.app.store import Store
from scripts.cdp import CDP
from tests.browser_integration import wait_url


def make_app():
    from starlette.applications import Starlette
    from starlette.routing import Mount
    settings=Settings(root_path='')
    if not settings.root.is_relative_to(ROOT/'test_runs'):raise RuntimeError('QA isolation required')
    source=settings.root/'qa.mp4'
    subprocess.run([settings.ffmpeg(),'-v','error','-nostdin','-n','-f','lavfi','-i',
        'color=c=black:s=160x90:r=1:d=4','-c:v','libx264','-pix_fmt','yuv420p',str(source)],check=True,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    store=Store(settings.data/'workspace.sqlite3')
    bid=store.register([dict(id='static-qa',name='qa.mp4',relative_path='qa.mp4',path=source,digest='qa',duration=4)])
    store.start(bid,'small');store.complete('static-qa',[dict(start=0,end=1,text='타자마 첫 문구'),dict(start=2,end=3,text='둘째 문구')]);store.finish_batch(bid)
    app=create_app(settings,model_factory=lambda _:None)
    @asynccontextmanager
    async def lifespan(parent):
        async with app.router.lifespan_context(app):yield
    return Starlette(routes=[Mount('/subtitle',app),Mount('/',app)],lifespan=lifespan)


def run():
    folder=ROOT/'test_runs'/('static-assets-'+datetime.now().strftime('%Y%m%d-%H%M%S'));folder.mkdir()
    (folder/'terms.csv').write_text('incorrect,correct\n타자마,파자마\n',encoding='utf-8-sig')
    env={**os.environ,'SUBTITLE_WORKSPACE_ROOT':str(folder),'SUBTITLE_TERM_DICTIONARY':str(folder/'terms.csv'),'SUBTITLE_ROOT_PATH':'','PYTHONDONTWRITEBYTECODE':'1'}
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0);server=browser=cdp=None;checks=[];result={'checks':checks}
    log=(folder/'server.log').open('wb');chrome=(folder/'chrome.log').open('wb')
    def wait(expression):
        deadline=time.monotonic()+12
        while time.monotonic()<deadline:
            if cdp.evaluate('Boolean('+expression+')'):return
            time.sleep(.1)
        raise AssertionError(expression)
    def check(name,expression):
        assert cdp.evaluate(expression),name
        checks.append(name)
    try:
        server=subprocess.Popen([sys.executable,'-B','-X','utf8','-m','tests.static_assets_browser','--serve'],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=flags)
        wait_url('http://127.0.0.1:8786/api/config',seconds=12)
        browser=subprocess.Popen(['C:/Program Files/Google/Chrome/Application/chrome.exe','--headless=new','--disable-gpu',
            '--no-first-run','--disable-background-networking','--disable-component-update','--disable-sync',
            '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--autoplay-policy=no-user-gesture-required',
            '--remote-debugging-port=9292','--user-data-dir='+str(folder/'profile'),'about:blank'],stdout=chrome,stderr=chrome,creationflags=flags)
        tabs=wait_url('http://127.0.0.1:9292/json',seconds=8);cdp=CDP(next(t for t in tabs if t['type']=='page')['webSocketDebuggerUrl'])
        cdp.call('Page.enable');cdp.call('Runtime.enable');cdp.call('Network.enable');cdp.call('Log.enable')
        result['browser']=cdp.call('Browser.getVersion')
        result['python']=sys.executable
        result['capability_injection']=os.environ.get('QA_NO_POPOVER')=='1'
        result['chrome94_actual']=False
        cdp.call('Network.setCacheDisabled',{'cacheDisabled':True})
        if os.environ.get('QA_NO_POPOVER') == '1':
            cdp.call('Page.addScriptToEvaluateOnNewDocument', {'source':
                "delete HTMLElement.prototype.showPopover;delete HTMLElement.prototype.hidePopover;"})
        cdp.call('Page.addScriptToEvaluateOnNewDocument',{'source':"window.qaCsp=[];document.addEventListener('securitypolicyviolation',e=>qaCsp.push({directive:e.effectiveDirective,blocked:e.blockedURI}));"})
        cdp.call('Page.setDownloadBehavior',{'behavior':'allow','downloadPath':str(folder/'downloads')})
        layouts={}
        for prefix in ('','/subtitle'):
            cdp.call('Emulation.setDeviceMetricsOverride',{'width':1440,'height':1000,'deviceScaleFactor':1,'mobile':False})
            cdp.call('Page.navigate',{'url':'http://127.0.0.1:8786'+prefix+'/'})
            wait("typeof state!=='undefined'&&state.result&&state.selected==='static-qa'&&!state.busy&&!state.loading&&$('review-video').readyState>=2&&!$('cc-toggle').disabled")
            cdp.evaluate('document.fonts.ready')
            label=prefix or 'root'
            check(label+'_base',"new URL(document.baseURI).pathname==="+json.dumps(prefix+'/'))
            check(label+'_font_loaded',"[...document.fonts].some(f=>f.family.includes('Pretendard')&&f.status==='loaded')")
            check(label+'_no_csp_errors','qaCsp.length===0')
            check(label+'_symbols_hidden',"getComputedStyle(document.body.firstElementChild).height==='0px'")
            check(label+'_video_cc',"(()=>{$('cc-toggle').click();return $('cc-toggle').textContent==='자막 끄기'&&$('review-video').textTracks[0].mode==='showing';})()")
            check(label+'_css15_loaded',"document.styleSheets.length===15")
            if os.environ.get('QA_NO_POPOVER') == '1':
                # Capability fault injection, NOT a Chrome 94 emulation.
                cdp.evaluate("""(async()=>{const replacements=[];for(const sheet of [...document.styleSheets]){
                  const source=await (await fetch(sheet.href)).text();const replacement=new CSSStyleSheet();
                  replacement.replaceSync(source.replace(/[\\w-]+\\s*:\\s*[^;{}]*dvh[^;{}]*;?/g,''));
                  sheet.disabled=true;replacements.push(replacement);
                }document.adoptedStyleSheets=replacements;})()""")
                check(label+'_fallback_workspace_height',"document.querySelector('.workspace').getBoundingClientRect().height>700")
            check(label+'_txt_tool_initial_closed',"document.querySelector('[data-review-tool=text]').getAttribute('aria-expanded')==='false'")
            cdp.evaluate("document.querySelector('[data-review-tool=text]').click()")
            wait("document.querySelector('[data-review-tool=text]').getAttribute('aria-expanded')==='true'&&document.querySelector('#file-preview-content').textContent.includes('\\n')")
            check(label+'_txt_tool_visible',"(()=>{const r=document.querySelector('#review-tool-popover').getBoundingClientRect();return r.width>100&&r.height>30&&r.right<=innerWidth;})()")
            cdp.evaluate("document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))")
            check(label+'_txt_tool_escape_close',"document.querySelector('[data-review-tool=text]').getAttribute('aria-expanded')==='false'")
            cdp.evaluate("document.querySelector('[data-review-tool=text]').click();document.querySelector('#review-tool-close').click()")
            check(label+'_txt_tool_x_close',"document.querySelector('[data-review-tool=text]').getAttribute('aria-expanded')==='false'")
            cdp.evaluate("document.querySelector('[data-review-tool=text]').click();document.body.click()")
            check(label+'_txt_tool_outside_close',"document.querySelector('[data-review-tool=text]').getAttribute('aria-expanded')==='false'")
            layouts[label]=cdp.evaluate("({font:getComputedStyle(document.body).fontFamily,grid:getComputedStyle(document.querySelector('.workspace')).gridTemplateColumns,title:document.querySelector('h1').textContent})")
            check(label+'_all_urls_scoped',"performance.getEntriesByType('resource').filter(e=>e.name.includes('/assets/')||e.name.includes('/api/')).every(e=>new URL(e.name).pathname.startsWith("+json.dumps(prefix+'/')+"))")
            cdp.evaluate("window.confirm=()=>true;$('edit').click()")
            wait("document.querySelector('.review-hint')")
            check(label+'_svg_icon_renders',"document.querySelector('.segment-action svg').getBBox().width>0")
            cdp.evaluate("document.querySelector('.review-hint').click()")
            check(label+'_dictionary_click',"dirty()&&document.querySelector('textarea').value.startsWith('파자마')")
            cdp.evaluate("void save()")
            wait('!state.busy&&!state.editing')
            check(label+'_four_downloads',"(async()=>{for(const f of FORMATS){const r=await fetch(appURL('/api/videos/static-qa/download?format='+f));if(!r.ok||!(await r.text()).includes('파자마'))return false;}return true;})()")
            if not prefix:
                # Restore a fixture through its normal API; never production data.
                cdp.evaluate("(async()=>{await api('/api/videos/static-qa/subtitles',{method:'PUT',body:JSON.stringify({revision:state.result.job.revision,changes:[{id:state.result.segments[0].id,text:'타자마 첫 문구'}]})});})()")
            for width in (1920,1366,1024,768,390):
                cdp.call('Emulation.setDeviceMetricsOverride',{'width':width,'height':900,'deviceScaleFactor':1,'mobile':False})
                check(label+'_width_'+str(width),'document.documentElement.scrollWidth<=innerWidth+1')
        result['layouts']=layouts
        assert layouts['root']==layouts['/subtitle'],layouts
        checks.append('root_prefix_identical_layout')
        check('invalid_checkpoint_retry_requires_confirmation', """(async()=>{
            const original=api, confirmation=window.confirm;let calls=[];
            try{api=async(p,o)=>{calls.push(o);if(calls.length===1)throw Error('체크포인트 오류: 처음부터 확인');return {};};
                window.confirm=()=>true;await retryJob('synthetic-retry');
                return calls.length===2&&JSON.parse(calls[1].body).allow_from_beginning===true&&!state.busy;
            }finally{api=original;window.confirm=confirmation;}
        })()""")
        check('cancelled_checkpoint_retry_does_not_submit_again', """(async()=>{
            const original=api, confirmation=window.confirm;let calls=0;
            try{api=async()=>{calls++;throw Error('체크포인트 오류: 처음부터 확인');};
                window.confirm=()=>false;await retryJob('synthetic-retry');return calls===1&&!state.busy;
            }finally{api=original;window.confirm=confirmation;}
        })()""")
        cdp.call('Emulation.setDeviceMetricsOverride',{'width':1440,'height':1000,'deviceScaleFactor':1,'mobile':False})
        cdp.evaluate("void download('srt')")
        deadline=time.monotonic()+5
        while time.monotonic()<deadline and not list((folder/'downloads').glob('*.srt')):time.sleep(.1)
        assert list((folder/'downloads').glob('*.srt')),'Actual browser download missing'
        checks.append('prefixed_native_srt_download')
        result['asset_responses']=[{'url':e['params']['response']['url'],'status':e['params']['response']['status'],
            'mime':e['params']['response']['mimeType']} for e in cdp.events if e.get('method')=='Network.responseReceived' and '/assets/' in e['params']['response']['url']]
        assert all(r['status']==200 for r in result['asset_responses'])
        checks.append('all_asset_requests_200')
        result['external_domains']=sorted({urlsplit(e['params']['request']['url']).netloc for e in cdp.events if e.get('method')=='Network.requestWillBeSent' and urlsplit(e['params']['request']['url']).scheme in ('http','https') and urlsplit(e['params']['request']['url']).hostname!='127.0.0.1'})
        result['js_errors']=[e['params']['exceptionDetails'].get('text') for e in cdp.events if e.get('method')=='Runtime.exceptionThrown']
        assert not result['external_domains'] and not result['js_errors']
        checks.extend(['no_external_page_requests','no_uncaught_js_errors'])
        (folder/'page.png').write_bytes(base64.b64decode(cdp.call('Page.captureScreenshot',{'format':'png'})['data']))
        result['passed']=True
        print(json.dumps({'folder':str(folder),'checks':len(checks),'assets':len(result['asset_responses'])},ensure_ascii=True))
    finally:
        (folder/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        if cdp:cdp.close()
        for process in (browser,server):
            if process and process.poll() is None:process.terminate();process.wait(timeout=10)
        log.close();chrome.close()


if __name__=='__main__':
    if '--serve' in sys.argv:
        import uvicorn
        uvicorn.run(make_app(),host='127.0.0.1',port=8786,access_log=False)
    else:run()
