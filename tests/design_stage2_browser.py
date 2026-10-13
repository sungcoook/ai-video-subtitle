"""Header-only QA with an empty isolated workspace; no business actions."""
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
    root=ROOT/'test_runs'/('design-stage2-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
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
        for width,height in [(1440,900),(1280,768),(1920,1080),(480,768),(360,768)]:
            cdp.call('Emulation.setDeviceMetricsOverride',{'width':width,'height':height,'deviceScaleFactor':1,'mobile':False})
            time.sleep(.15)
            assert cdp.evaluate('document.documentElement.scrollWidth<=innerWidth')
            metrics=cdp.evaluate("(()=>{const header=document.querySelector('.app-header').getBoundingClientRect(),brand=document.querySelector('.brand').getBoundingClientRect(),status=document.querySelector('.connection').getBoundingClientRect(),panel=document.querySelector('.setup').getBoundingClientRect(),image=document.querySelector('.brand-character').getBoundingClientRect();return {headerHeight:header.height,brandLeft:brand.left,panelLeft:panel.left,brandRight:brand.right,statusLeft:status.left,imageWidth:image.width,imageTop:image.top,imageBottom:image.bottom,statusTop:status.top,statusBottom:status.bottom}})()")
            assert metrics['headerHeight']==64
            assert abs(metrics['brandLeft']-metrics['panelLeft'])<=1
            assert metrics['brandRight']<metrics['statusLeft']
            assert 0<=metrics['imageTop']<metrics['imageBottom']<=64
            assert 0<=metrics['statusTop']<metrics['statusBottom']<=64
            assert metrics['imageWidth']<=52
            if width>=1280:assert cdp.evaluate("getComputedStyle(document.querySelector('.local-tag')).display!=='none'")
            if width<=760:assert cdp.evaluate("getComputedStyle(document.querySelector('.local-tag')).display==='none'")
            shot=cdp.call('Page.captureScreenshot',{'format':'png','captureBeyondViewport':False})
            (root/f'header-{width}x{height}.png').write_bytes(base64.b64decode(shot['data']))
            checks.append(f'header_alignment_bounds_{width}x{height}')
        cdp.evaluate('setConnected(false)')
        assert cdp.evaluate("document.getElementById('connection-text').textContent==='연결 재시도 중'&&!document.getElementById('connection-dot').classList.contains('connected')")
        cdp.evaluate('setConnected(true)')
        assert cdp.evaluate("document.getElementById('connection-text').textContent==='서버 연결됨'&&document.getElementById('connection-dot').classList.contains('connected')")
        checks.append('connected_and_reconnect_visual_states')
        assert not [e for e in cdp.events if e.get('method')=='Runtime.exceptionThrown']
        checks.append('no_javascript_runtime_exceptions')
        (root/'report.json').write_text(json.dumps({'stage':2,'checks':checks,'no_business_actions':True},indent=2),encoding='utf-8')
        print('DESIGN_STAGE2_PASS',json.dumps(checks),flush=True)
        print('REPORT',root/'report.json',flush=True)
    finally:
        if cdp:cdp.close()
        for process in [browser,server]:
            if process:
                process.terminate()
                try:process.wait(timeout=10)
                except subprocess.TimeoutExpired:process.kill()


if __name__=='__main__':run()
