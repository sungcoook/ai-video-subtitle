"""Focused dictionary-only Chrome regression. No Whisper or production writes."""
import base64
import json
import os
import socket
import subprocess
import sys
import time
from datetime import datetime
from backend.app.config import ROOT
from backend.app.store import Store, export_text
from scripts.cdp import CDP
from tests.browser_integration import wait_url
from tests.dictionary_fixture import write_dictionary


def run():
    root=ROOT/'test_runs'/('dictionary-review-browser-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
    root.mkdir()
    dictionary=root/'korean_terms.csv'
    fixture=write_dictionary(dictionary)
    source=ROOT/'test_runs/four-formats-20261013-142715/test-only.mp4'
    store=Store(root/'data/workspace.sqlite3')
    original='타자마를 착용하지 마세요. HR 디본관에서 교육합니다.'
    bid=store.register([{'id':f'review{i}','name':f'검수{i}.mp4','relative_path':f'검수{i}.mp4',
        'path':source,'digest':'fixture','duration':2} for i in range(2)])
    store.start(bid,'small')
    for i in range(2):
        store.complete(f'review{i}',[{'start':.1,'end':.9,'text':'주 줍 해주십시오. 업무를할수있습니다. 외 안 되나요?'},
                                   {'start':1,'end':1.8,'text':original}])
    store.finish_batch(bid)
    for port in (8767,9235):
        with socket.socket() as check:check.bind(('127.0.0.1',port))
    env={**os.environ,'SUBTITLE_WORKSPACE_ROOT':str(root),'SUBTITLE_TERM_DICTIONARY':str(dictionary),
         'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','PYTHONDONTWRITEBYTECODE':'1'}
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
    log=open(root/'server.log','w',encoding='utf-8')
    server=subprocess.Popen([sys.executable,'-B','-X','utf8','-m','uvicorn','backend.app.main:app',
        '--host','127.0.0.1','--port','8767','--no-access-log'],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=flags)
    browser=cdp=None;checks=[]
    def wait(expression):
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            if cdp.evaluate(expression):return
            time.sleep(.1)
        raise RuntimeError('Chrome condition timed out: '+expression)
    try:
        wait_url('http://127.0.0.1:8767/api/config',seconds=60)
        browser=subprocess.Popen(['C:/Program Files/Google/Chrome/Application/chrome.exe','--headless=new',
            '--disable-gpu','--no-first-run','--disable-background-networking','--disable-component-update','--disable-sync',
            '--remote-debugging-port=9235',f'--user-data-dir={root/"browser-profile"}','about:blank'],
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
        tabs=wait_url('http://127.0.0.1:9235/json')
        cdp=CDP(next(t for t in tabs if t['type']=='page')['webSocketDebuggerUrl'])
        cdp.call('Page.enable');cdp.call('Runtime.enable')
        browser_version=cdp.call('Browser.getVersion')
        cdp.call('Page.navigate',{'url':'http://127.0.0.1:8767/'})
        wait("typeof state!=='undefined' && state.result?.segments.length===2 && !state.loading")
        assert cdp.evaluate("!document.querySelector('.review-hint') && document.getElementById('korean-review-notice').hidden")
        cdp.evaluate("document.getElementById('edit').click()")
        wait("document.querySelectorAll('.review-hint').length===2 && document.getElementById('korean-review-notice').textContent.includes('검수 완료')")
        assert cdp.evaluate("!document.querySelector('.review-backdrop').querySelector('mark') && [...document.querySelectorAll('.review-hint')].map(b=>b.textContent).join('|')==='\"타자마\" → \"파자마\"|\"HR 디본관\" → \"HRD 본관\"' && document.getElementById('korean-review-notice').textContent.includes('사용자 사전에 등록된 교정 대상')")
        checks.append('normal_and_former_kiwi_cases_no_highlight_dictionary_only')
        assert cdp.evaluate("getComputedStyle(document.querySelector('.review-hint')).color==='rgb(155, 85, 21)' && !document.getElementById('korean-review-notice').textContent.includes('CSV 오류')")
        checks.append('orange_style_and_no_csv_error_when_loaded')
        for fmt in ('txt','srt','vtt','smi'):
            cdp.evaluate(f"setTab('{fmt}')")
            wait("document.querySelectorAll('.review-hint').length===2")
            assert cdp.evaluate("document.querySelectorAll('textarea')[1].value==="+json.dumps(original))
        checks.append('four_tabs_same_draft_and_two_registered_terms')
        selected=cdp.evaluate('state.selected')
        cdp.evaluate("document.querySelector('.review-hint').click()")
        assert cdp.evaluate("document.querySelectorAll('textarea')[1].value==='파자마를 착용하지 마세요. HR 디본관에서 교육합니다.' && document.querySelectorAll('.review-hint').length===1")
        assert store.result(selected)['segments'][1]['saved_text']==original
        checks.append('pajama_click_changes_only_draft_other_candidate_kept')
        cdp.call('Input.dispatchKeyEvent',{'type':'keyDown','key':'z','code':'KeyZ','modifiers':2,'windowsVirtualKeyCode':90})
        cdp.call('Input.dispatchKeyEvent',{'type':'keyUp','key':'z','code':'KeyZ','modifiers':2,'windowsVirtualKeyCode':90})
        assert cdp.evaluate("document.querySelectorAll('textarea')[1].value==="+json.dumps(original))
        wait("document.querySelectorAll('.review-hint').length===2")
        checks.append('chrome_ctrl_z_restores_draft')
        cdp.evaluate("document.querySelectorAll('.review-hint')[1].focus()")
        cdp.call('Input.dispatchKeyEvent',{'type':'keyDown','key':'Enter','code':'Enter','windowsVirtualKeyCode':13})
        cdp.call('Input.dispatchKeyEvent',{'type':'keyUp','key':'Enter','code':'Enter','windowsVirtualKeyCode':13})
        assert cdp.evaluate("document.querySelectorAll('textarea')[1].value==='타자마를 착용하지 마세요. HRD 본관에서 교육합니다.'")
        cdp.evaluate("document.querySelector('.review-hint').click()")
        assert cdp.evaluate("document.querySelectorAll('textarea')[1].value==='파자마를 착용하지 마세요. HRD 본관에서 교육합니다.' && !document.querySelector('.review-hint')")
        checks.append('hrd_enter_reverse_order_and_no_duplicate')
        cdp.evaluate("window.__confirm=window.confirm;window.confirm=()=>true;document.getElementById('cancel').click();window.confirm=window.__confirm")
        assert cdp.evaluate("!state.editing && state.draft.get(state.result.segments[1].id)==="+json.dumps(original))
        checks.append('cancel_restores_saved_and_hides_review')
        cdp.evaluate("document.getElementById('edit').click()")
        wait("document.querySelectorAll('.review-hint').length===2")
        cdp.evaluate("window.__stale=document.querySelector('.review-hint');(()=>{const t=document.querySelectorAll('textarea')[1];t.value='이미 직접 수정한 정상 문구';t.dispatchEvent(new Event('input',{bubbles:true}));})();window.__stale.click()")
        assert cdp.evaluate("document.querySelectorAll('textarea')[1].value==='이미 직접 수정한 정상 문구'")
        wait("document.getElementById('korean-review-notice').textContent.includes('검토할 후보 없음')")
        checks.append('manual_change_stale_button_rejected')
        cdp.evaluate("(()=>{const t=document.querySelectorAll('textarea')[1];t.value="+json.dumps(original)+";t.dispatchEvent(new Event('input',{bubbles:true}));})()")
        wait("document.querySelectorAll('.review-hint').length===2")
        dictionary.write_text('incorrect,correct\r\n',encoding='utf-8-sig')
        cdp.evaluate("document.querySelectorAll('textarea')[1].dispatchEvent(new Event('input',{bubbles:true}))")
        wait("document.getElementById('korean-review-notice').textContent.includes('검토할 후보 없음')")
        dictionary.write_bytes(fixture)
        cdp.evaluate("document.querySelectorAll('textarea')[1].dispatchEvent(new Event('input',{bubbles:true}))")
        wait("document.querySelectorAll('.review-hint').length===2")
        checks.append('dictionary_hot_reload_same_text_without_restart')
        dictionary.write_text('incorrect,correct\n"bad',encoding='utf-8-sig')
        cdp.evaluate("document.querySelectorAll('textarea')[1].dispatchEvent(new Event('input',{bubbles:true}))")
        wait("document.getElementById('korean-review-notice').textContent.includes('CSV 오류')")
        assert cdp.evaluate("state.editing && !document.querySelector('textarea').disabled && !document.querySelector('.review-hint')")
        dictionary.write_bytes(fixture)
        cdp.evaluate("(()=>{const t=document.querySelectorAll('textarea')[1];t.value="+json.dumps('😀\n타자마 HR 디본관')+";t.dispatchEvent(new Event('input',{bubbles:true}));})()")
        wait("document.querySelectorAll('.review-hint').length===2")
        cdp.evaluate("(()=>{const t=document.querySelectorAll('textarea')[1];t.focus();t.setSelectionRange(0,0);t.dispatchEvent(new CompositionEvent('compositionstart'));})()")
        assert cdp.evaluate("!document.querySelector('.review-hint')")
        cdp.call('Input.insertText',{'text':'검토 '})
        cdp.evaluate("document.querySelectorAll('textarea')[1].dispatchEvent(new CompositionEvent('compositionend'))")
        wait("document.querySelectorAll('.review-hint').length===2")
        assert cdp.evaluate("document.querySelectorAll('textarea')[1].selectionStart===3")
        assert cdp.evaluate("!document.getElementById('korean-review-notice').textContent.includes('CSV 오류')")
        checks.append('json_error_recovery_unicode_newline_composition_caret')
        cdp.evaluate("document.querySelector('.review-hint').click();document.querySelector('.review-hint').click()")
        expected='검토 😀\n파자마 HRD 본관'
        assert cdp.evaluate("document.querySelectorAll('textarea')[1].value==="+json.dumps(expected))
        cdp.evaluate("document.getElementById('save').click()")
        wait("!state.editing && state.result?.job.revision===1")
        saved=store.result(selected)
        reloaded=cdp.evaluate(f"fetch('/api/videos/{selected}/subtitles').then(r=>r.json())")
        assert reloaded['segments'][1]['saved_text']==expected
        assert saved['segments'][1]['saved_text']==expected and saved['segments'][1]['original_text']==original
        assert (saved['segments'][1]['start'],saved['segments'][1]['end'])==(1,1.8)
        for fmt in ('txt','srt','vtt','smi'):
            actual=cdp.evaluate(f"fetch('/api/videos/{selected}/download?format={fmt}').then(r=>r.text())")
            assert actual.lstrip('\ufeff')==export_text(saved['segments'],fmt).decode('utf-8-sig')
        checks.append('save_original_timestamps_four_downloads')
        cdp.evaluate("document.getElementById('compare').click()")
        assert cdp.evaluate("document.getElementById('compare-dialog').open && document.querySelector('.diff-cell ins')!==null")
        cdp.evaluate("document.getElementById('close-compare').click();selectJob(state.batch.jobs.find(j=>j.id!==state.selected).id)")
        wait("state.selected!=="+json.dumps(selected)+" && !state.loading")
        cdp.evaluate("document.getElementById('edit').click()")
        wait("document.querySelectorAll('.review-hint').length===2")
        checks.append('original_comparison_second_video')
        cdp.evaluate("window.__fetch=window.fetch;window.fetch=(url,opts)=>{if(!String(url).endsWith('/review'))return window.__fetch(url,opts);const b=JSON.parse(opts.body);return Promise.resolve(new Response(JSON.stringify({dictionary_version:'injected',items:b.segments.map(s=>({id:s.id,text:s.text,issues:[{start:0,end:1,original:s.text.slice(0,1),suggestion:'X',reason:'띄어쓰기 검토 필요',source:'kiwi',change:{start:0,end:1,replacement:'X'}}]}))}),{status:200}));};document.querySelectorAll('textarea')[1].dispatchEvent(new Event('input',{bubbles:true}))")
        wait("document.getElementById('korean-review-notice').textContent.includes('검토할 후보 없음')")
        assert cdp.evaluate("!document.querySelector('.review-hint') && !document.querySelector('.review-backdrop mark')")
        checks.append('frontend_blocks_kiwi_payload_even_if_received')
        (root/'screen.png').write_bytes(base64.b64decode(cdp.call('Page.captureScreenshot',{'format':'png'})['data']))
        errors=[e['params']['exceptionDetails'].get('text') for e in cdp.events if e.get('method')=='Runtime.exceptionThrown']
        assert not errors,errors
        (root/'report.json').write_text(json.dumps({'passed':len(checks),'checks':checks,'browser':browser_version,'python':sys.executable,'js_errors':errors,
            'limits':['Physical Windows IME and MP4/playback not retested; existing output logic unchanged.']},ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'passed':len(checks),'report':str(root/'report.json')},ensure_ascii=False),flush=True)
    finally:
        if cdp:cdp.close()
        if browser:browser.terminate();browser.wait(timeout=10)
        server.terminate();server.wait(timeout=10);log.close()


if __name__=='__main__':run()
