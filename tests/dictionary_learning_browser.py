"""Chrome checks for opt-in dictionary learning, using isolated CSV/data only."""
import base64
import csv
import hashlib
import json
import os
import socket
import subprocess
import sys
import time
from datetime import datetime
from backend.app.config import ROOT
from backend.app.store import Store,export_text
from scripts.cdp import CDP
from tests.browser_integration import wait_url
from tests.dictionary_fixture import write_dictionary


def run():
    root=ROOT/'test_runs'/('dictionary-learning-browser-'+datetime.now().strftime('%Y%m%d-%H%M%S'));root.mkdir()
    dictionary=root/'terms.csv';initial=write_dictionary(dictionary)
    production=ROOT/'backend/dictionaries/korean_terms.csv'
    production_hash=hashlib.sha256(production.read_bytes()).hexdigest() if production.exists() else None
    source=ROOT/'test_runs/four-formats-20261013-142715/test-only.mp4'
    store=Store(root/'data/workspace.sqlite3')
    bid=store.register([{'id':f'learn{i}','name':f'사전검증{i}.mp4','relative_path':f'사전검증{i}.mp4','path':source,'digest':'fixture','duration':2} for i in range(3)])
    store.start(bid,'small')
    for i in range(3):
        store.complete(f'learn{i}',[{'start':.1,'end':.5,'text':'교유자료를 확인합니다.'},
           {'start':.6,'end':1.1,'text':'안전교유관에서 교육합니다.'},{'start':1.2,'end':1.8,'text':'타자마를 입었습니다.'}])
    store.finish_batch(bid)
    for port in (8768,9236):
        with socket.socket() as check:check.bind(('127.0.0.1',port))
    env={**os.environ,'SUBTITLE_WORKSPACE_ROOT':str(root),'SUBTITLE_TERM_DICTIONARY':str(dictionary),
         'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','PYTHONDONTWRITEBYTECODE':'1'}
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
    log=open(root/'server.log','w',encoding='utf-8')
    server=subprocess.Popen([sys.executable,'-B','-X','utf8','-m','uvicorn','backend.app.main:app','--host','127.0.0.1','--port','8768','--no-access-log'],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=flags)
    browser=cdp=None;checks=[]
    def wait(expression):
        deadline=time.monotonic()+40
        while time.monotonic()<deadline:
            if cdp.evaluate(expression):return
            time.sleep(.1)
        raise RuntimeError('Chrome condition timed out: '+expression)
    def edit_save():
        cdp.evaluate("document.getElementById('edit').click()")
        wait("document.querySelector('.review-hint')!==null")
        cdp.evaluate("document.querySelector('.review-hint').click();(()=>{const inputs=document.querySelectorAll('.segment textarea');for(const [i,text] of ['교육자료를 확인합니다.','안전교육관에서 교육합니다.'].entries()){inputs[i].value=text;inputs[i].dispatchEvent(new Event('input',{bubbles:true}));}})();document.getElementById('save').click()")
        wait("!state.editing && state.result?.job.revision===1 && document.querySelectorAll('.learning-item').length===2")
    try:
        wait_url('http://127.0.0.1:8768/api/config',seconds=60)
        browser=subprocess.Popen(['C:/Program Files/Google/Chrome/Application/chrome.exe','--headless=new','--disable-gpu','--no-first-run','--disable-background-networking','--disable-component-update','--disable-sync','--remote-debugging-port=9236',f'--user-data-dir={root/"browser-profile"}','about:blank'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
        cdp=CDP(next(tab for tab in wait_url('http://127.0.0.1:9236/json') if tab['type']=='page')['webSocketDebuggerUrl'])
        cdp.call('Page.enable');cdp.call('Runtime.enable');cdp.call('Page.navigate',{'url':'http://127.0.0.1:8768/'})
        browser_version=cdp.call('Browser.getVersion')
        wait("typeof state!=='undefined' && state.selected==='learn0' && state.result?.segments.length===3 && !state.loading")
        assert cdp.evaluate("!document.getElementById('dictionary-learning') || document.getElementById('dictionary-learning').hidden")
        edit_save()
        assert dictionary.read_bytes()==initial
        assert cdp.evaluate("document.querySelectorAll('.learning-item input:checked').length===0 && document.querySelector('.learning-actions .primary').disabled && !document.getElementById('dictionary-learning').textContent.includes('타자마')")
        assert cdp.evaluate("[...document.querySelectorAll('.learning-item span')].map(n=>n.textContent).join('|')==='교유자료 → 교육자료|안전교유관 → 안전교육관'")
        checks.append('saved_edits_only_two_candidates_unchecked_no_write_existing_click_excluded')
        for width in (1280,1440,1800):
            cdp.call('Emulation.setDeviceMetricsOverride',{'width':width,'height':1000,'deviceScaleFactor':1,'mobile':False})
            assert cdp.evaluate("(()=>{const r=document.getElementById('dictionary-learning').getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&document.documentElement.scrollWidth<=innerWidth;})()")
        (root/'confirmation.png').write_bytes(base64.b64decode(cdp.call('Page.captureScreenshot',{'format':'png'})['data']))
        checks.append('inline_panel_responsive_no_large_popup')
        cdp.evaluate("document.querySelector('.learning-heading button').click()")
        assert cdp.evaluate("document.getElementById('dictionary-learning').hidden")
        assert dictionary.read_bytes()==initial
        checks.append('skip_keeps_csv_unchanged')
        cdp.evaluate("selectJob('learn1')");wait("state.selected==='learn1' && !state.loading")
        edit_save()
        cdp.evaluate("window.__fetch=window.fetch;window.fetch=(url,opts)=>String(url).endsWith('/dictionary-register')?Promise.resolve(new Response(JSON.stringify({detail:'시험용 파일 잠금 오류'}),{status:503})):window.__fetch(url,opts);document.querySelector('.learning-item input').click();document.querySelector('.learning-actions .primary').click()")
        wait("document.querySelector('.learning-status').textContent.includes('자막 저장은 유지')")
        assert store.result('learn1')['job']['revision']==1 and dictionary.read_bytes()==initial
        checks.append('registration_failure_keeps_saved_subtitles_and_csv')
        cdp.evaluate("window.fetch=window.__fetch;document.querySelector('.learning-actions:last-child button').click()")
        wait("document.querySelectorAll('.learning-item input').length===2 && !document.querySelector('.learning-item input').disabled")
        cdp.evaluate("document.querySelector('.learning-item input').click();document.querySelector('.learning-actions .primary').click()")
        wait("document.querySelector('.learning-heading strong').textContent.includes('1개 추가')")
        with dictionary.open(encoding='utf-8-sig',newline='') as file:rows=list(csv.DictReader(file))
        assert {'incorrect':'교유자료','correct':'교육자료'} in rows
        assert not any(row['incorrect']=='안전교유관' for row in rows)
        assert next((root/'backups').glob('*.csv')).read_bytes()==initial
        checks.append('selected_pair_only_added_utf8_bom_backup_preserved')
        saved=store.result('learn1')
        for fmt in ('txt','srt','vtt','smi'):
            actual=cdp.evaluate(f"fetch('/api/videos/learn1/download?format={fmt}').then(r=>r.text())")
            assert actual.lstrip('\ufeff')==export_text(saved['segments'],fmt).decode('utf-8-sig')
        assert saved['segments'][0]['original_text']=='교유자료를 확인합니다.'
        assert (saved['segments'][0]['start'],saved['segments'][0]['end'])==(.1,.5)
        checks.append('four_saved_downloads_original_and_timestamps_unchanged_by_registration')
        cdp.evaluate("selectJob('learn2')");wait("state.selected==='learn2' && !state.loading")
        assert cdp.evaluate("document.getElementById('dictionary-learning').hidden")
        cdp.evaluate("document.getElementById('edit').click()")
        wait("[...document.querySelectorAll('.review-hint')].some(b=>b.textContent.includes('교유자료'))")
        cdp.evaluate("[...document.querySelectorAll('.review-hint')].find(b=>b.textContent.includes('교유자료')).click()")
        assert cdp.evaluate("document.querySelector('.segment textarea').value==='교육자료를 확인합니다.'")
        cdp.evaluate("window.__confirm=window.confirm;window.confirm=()=>true;document.getElementById('cancel').click();window.confirm=window.__confirm")
        assert store.result('learn2')['job']['revision']==0
        checks.append('new_term_next_review_without_restart_cancel_never_learns')
        assert (hashlib.sha256(production.read_bytes()).hexdigest() if production.exists() else None)==production_hash
        errors=[e['params']['exceptionDetails'].get('text') for e in cdp.events if e.get('method')=='Runtime.exceptionThrown']
        assert not errors,errors
        report={'passed':len(checks),'checks':checks,'production_csv_hash_unchanged':True,'browser':browser_version,'python':sys.executable,'js_errors':errors,
                'limits':['Physical Windows IME and long Whisper/MP4 not rerun.']}
        (root/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'passed':len(checks),'report':str(root/'report.json')},ensure_ascii=False),flush=True)
    finally:
        if cdp:cdp.close()
        if browser:browser.terminate();browser.wait(timeout=10)
        server.terminate();server.wait(timeout=10);log.close()


if __name__=='__main__':run()
