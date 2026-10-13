"""Model controls and historical labels only; no browser-driven inference."""
import base64
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
import argparse

from backend.app.config import ROOT, Settings, MODEL_REPOS, LEGACY_MODEL_REPOS
from backend.app.store import Store
from scripts.cdp import CDP
from tests.browser_integration import wait_url


def run(comparison_root):
    comparison_root=Path(comparison_root).resolve()
    root=ROOT/'test_runs'/('korean-turbo-ui-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
    root.mkdir()
    store=Store(root/'data/workspace.sqlite3')
    raw_new=json.loads((comparison_root/'korean-original-result.json').read_text(encoding='utf-8'))['recognition_original']
    raw_old=json.loads((comparison_root/'original-turbo-result.json').read_text(encoding='utf-8'))
    bids={}
    for name,raw in [('korean',raw_new),('legacy',raw_old)]:
        bid=store.register([{'id':name,'name':name+'.mp4','relative_path':name+'.mp4',
            'path':comparison_root/'korean-test-clip.mp4','duration':20,'digest':'fixture'}])
        store.start(bid,'turbo',5,Settings().model_identity('turbo') if name=='korean' else None)
        store.complete(name,raw);store.finish_batch(bid);bids[name]=bid
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
    env={**os.environ,'SUBTITLE_WORKSPACE_ROOT':str(root),'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','PYTHONDONTWRITEBYTECODE':'1'}
    server=subprocess.Popen([sys.executable,'-B','-X','utf8','-m','uvicorn','backend.app.main:app','--host','127.0.0.1','--port','8765','--no-access-log'],
        cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
    browser,cdp=None,None
    checks=[]
    try:
        wait_url('http://127.0.0.1:8765/api/config')
        browser=subprocess.Popen(['C:/Program Files/Google/Chrome/Application/chrome.exe','--headless=new','--disable-gpu','--no-first-run',
            '--disable-background-networking','--disable-component-update','--disable-sync','--remote-debugging-port=9233',f'--user-data-dir={root/"browser-profile"}','about:blank'],
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
        tabs=wait_url('http://127.0.0.1:9233/json');cdp=CDP(next(t for t in tabs if t['type']=='page')['webSocketDebuggerUrl'])
        cdp.call('Page.enable');cdp.call('Runtime.enable');cdp.call('Page.navigate',{'url':'http://127.0.0.1:8765/'})
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            if cdp.evaluate("typeof state!=='undefined'&&state.result&&!state.busy"):break
            time.sleep(.1)
        else:raise AssertionError('UI not ready')
        assert cdp.evaluate("document.querySelector('[data-model=turbo]').textContent==='Turbo'&&document.querySelector('[data-model=turbo]').title.includes('한국어 특화 파인튜닝 · Large-v3 Turbo 기반')")
        assert cdp.evaluate("document.querySelector('[data-model=large-v3]').title.includes('일반 Whisper Large-v3')")
        checks.append('turbo_label_unchanged_korean_tooltip_large_standard_tooltip')
        for name,repo in MODEL_REPOS.items():
            cdp.evaluate('document.querySelector('+json.dumps('[data-model="'+name+'"]')+').click()')
            assert cdp.evaluate('state.model==='+json.dumps(name))
            assert cdp.evaluate('state.config.models.find(m=>m.id==='+json.dumps(name)+').repo_id==='+json.dumps(repo))
        checks.append('four_buttons_select_expected_repo_without_inference')
        for name in ['korean','legacy']:
            cdp.evaluate('(async()=>{await openBatch('+json.dumps(bids[name])+');return true})()')
            repo=MODEL_REPOS['turbo'] if name=='korean' else LEGACY_MODEL_REPOS['turbo']
            assert cdp.evaluate('state.result.job.model_repo==='+json.dumps(repo))
            assert cdp.evaluate('document.getElementById("result-model").title.includes('+json.dumps(repo)+')')
            assert cdp.evaluate('document.getElementById("result-model").textContent.includes('+json.dumps('한국어 특화' if name=='korean' else '기존 일반')+')')
        checks.append('historical_and_new_results_display_actual_repo_identity')
        for width,height in [(1440,900),(1024,768)]:
            cdp.call('Emulation.setDeviceMetricsOverride',{'width':width,'height':height,'deviceScaleFactor':1,'mobile':False})
            assert cdp.evaluate("document.documentElement.scrollWidth<=innerWidth&&[...document.querySelectorAll('#models button')].every(b=>b.getBoundingClientRect().height===32)")
            shot=cdp.call('Page.captureScreenshot',{'format':'png','captureBeyondViewport':False});(root/f'model-controls-{width}.png').write_bytes(base64.b64decode(shot['data']))
        checks.append('model_button_dimensions_and_layout_preserved')
        assert not [e for e in cdp.events if e.get('method')=='Runtime.exceptionThrown']
        checks.append('no_runtime_exceptions')
        (root/'report.json').write_text(json.dumps({'checks':checks,'inference_run':False},indent=2),encoding='utf-8')
        print('KOREAN_TURBO_UI_PASS',root/'report.json',flush=True)
    finally:
        if cdp:cdp.close()
        for p in [browser,server]:
            if p:
                p.terminate()
                try:p.wait(timeout=10)
                except subprocess.TimeoutExpired:p.kill()


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('comparison_root');run(parser.parse_args().comparison_root)
