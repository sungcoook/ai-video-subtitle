"""First-screen-only offline Chrome smoke check for static delivery."""
import json, os, subprocess, sys, time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from backend.app.config import ROOT
from scripts.cdp import CDP
from tests.browser_integration import wait_url


def run():
    folder=ROOT/'test_runs'/('first-screen-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
    folder.mkdir()
    env={**os.environ,'SUBTITLE_WORKSPACE_ROOT':str(folder),'SUBTITLE_ROOT_PATH':'','PYTHONDONTWRITEBYTECODE':'1'}
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0); server=browser=cdp=None
    log=(folder/'server.log').open('wb'); chrome_log=(folder/'chrome.log').open('wb')
    report={'buttons':[],'menus':[],'resources':[],'exceptions':[],'console_errors':[]}
    try:
        server=subprocess.Popen([sys.executable,'-B','-m','tests.static_assets_browser','--serve'],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=flags)
        wait_url('http://127.0.0.1:8786/api/config',seconds=20)
        browser=subprocess.Popen(['C:/Program Files/Google/Chrome/Application/chrome.exe','--headless=new','--disable-gpu','--no-first-run','--disable-background-networking','--disable-component-update','--disable-sync','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--remote-debugging-port=9294','--user-data-dir='+str(folder/'profile'),'about:blank'],stdout=chrome_log,stderr=chrome_log,creationflags=flags)
        tabs=wait_url('http://127.0.0.1:9294/json',seconds=12)
        cdp=CDP(next(t for t in tabs if t['type']=='page')['webSocketDebuggerUrl'])
        for method in ('Page.enable','Runtime.enable','Network.enable','Log.enable'):
            cdp.call(method)
        cdp.call('Network.setCacheDisabled',{'cacheDisabled':True})
        cdp.call('Page.navigate',{'url':'http://127.0.0.1:8786/'})
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            if cdp.evaluate("document.readyState==='complete'&&typeof state!=='undefined'&&state.config"):
                break
            time.sleep(.1)
        else: raise RuntimeError('First screen did not reach ready state')
        cdp.evaluate('document.fonts.ready')
        report['title']=cdp.evaluate('document.title')
        report['heading']=cdp.evaluate("document.querySelector('h1')?.innerText")
        report['buttons']=cdp.evaluate("[...document.querySelectorAll('button')].filter(e=>e.getClientRects().length).map(e=>({text:e.innerText.trim(),disabled:e.disabled}))")
        report['menus']=cdp.evaluate("[...document.querySelectorAll('[role=menu],nav,[role=tablist]')].filter(e=>e.getClientRects().length).map(e=>({role:e.getAttribute('role'),text:e.innerText.trim()}))")
        report['initial_state']=cdp.evaluate("({selected:state.selected,busy:state.busy,loading:state.loading,editing:state.editing,bodyWidth:document.body.scrollWidth,viewport:innerWidth})")
        report['images']=cdp.evaluate("[...document.images].map(e=>({src:e.currentSrc,loaded:e.complete&&e.naturalWidth>0}))")
        report['fonts']=cdp.evaluate("[...document.fonts].map(f=>({family:f.family,status:f.status}))")
        report['resources']=[{'url':e['params']['response']['url'],'status':e['params']['response']['status'],'mime':e['params']['response']['mimeType']} for e in cdp.events if e.get('method')=='Network.responseReceived']
        report['exceptions']=[e['params']['exceptionDetails'].get('text') for e in cdp.events if e.get('method')=='Runtime.exceptionThrown']
        report['console_errors']=[e['params'].get('entry',{}).get('text') for e in cdp.events if e.get('method')=='Log.entryAdded' and e['params'].get('entry',{}).get('level')=='error']
        report['external_requests']=sorted({urlsplit(e['params']['request']['url']).netloc for e in cdp.events if e.get('method')=='Network.requestWillBeSent' and urlsplit(e['params']['request']['url']).scheme in ('http','https') and urlsplit(e['params']['request']['url']).hostname!='127.0.0.1'})
        assert report['buttons'] and all(r['status']==200 for r in report['resources'] if '/assets/' in r['url'])
        assert not report['exceptions'] and not report['console_errors'] and not report['external_requests']
        report['result']='PASS'
    except Exception as exc:
        report['result']='FAIL'; report['failure']=repr(exc); raise
    finally:
        (folder/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        if cdp: cdp.close()
        for proc in (browser,server):
            if proc and proc.poll() is None: proc.terminate(); proc.wait(timeout=10)
        log.close(); chrome_log.close()
        print(json.dumps({'folder':str(folder),'result':report['result'],'buttons':len(report['buttons']),'resources':len(report['resources'])},ensure_ascii=False))


if __name__=='__main__': run()
