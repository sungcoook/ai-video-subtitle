"""Actual Chrome ZIP downloads using saved subtitles and an existing 2s video."""
import hashlib
import json
import os
import socket
import subprocess
import sys
import time
import uuid
import zipfile
from datetime import datetime

from backend.app.config import ROOT
from backend.app.store import Store, export_text
from scripts.cdp import CDP
from tests.browser_integration import wait_url


def run(formats=('txt','srt','vtt','smi','mp4')):
    root=ROOT/'test_runs'/('batch-download-browser-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:4])
    root.mkdir()
    source=ROOT/'test_runs/four-formats-20261013-142715/test-only.mp4'
    assert source.is_file()
    digest=hashlib.sha256(source.read_bytes()).hexdigest()
    store=Store(root/'data/workspace.sqlite3')
    names=['교육영상02.mp4','교육영상01.mp4','교육영상01.mp4','추론실패.mp4','추론대기.mp4']
    bid=store.register([{'id':f'browser{i}','name':n,'relative_path':f'folder{i}/{n}',
                        'path':source,'digest':'fixture','duration':2} for i,n in enumerate(names)])
    store.start(bid,'small')
    for i in range(3):store.complete(f'browser{i}',[{'start':.1,'end':.8,'text':f'한국어 시험 원본 {i} <기호> &'},
                                                    {'start':1,'end':1.8,'text':'그대로 유지한 둘째 문구'}])
    result=store.result('browser1')
    store.save('browser1',0,[{'id':result['segments'][0]['id'],'text':'저장한 검수 문구 <한국어> &'}])
    store.update_job('browser3',state='failed',error='시험 실패')
    store.update_job('browser4',state='waiting')
    store.finish_batch(bid)
    single=store.register([{'id':'single','name':'한 개 영상.mp4','relative_path':'한 개 영상.mp4',
                           'path':source,'digest':'fixture','duration':2}])
    store.start(single,'small');store.complete('single',[{'start':.1,'end':1.8,'text':'한 개 영상 자막'}]);store.finish_batch(single)
    draft=store.register([{'id':f'draft{i}','name':f'등록 영상{i}.mp4','relative_path':f'등록 영상{i}.mp4',
                          'path':source,'digest':'fixture','duration':2} for i in range(2)])
    for port in (8766,9234):
        with socket.socket() as check:check.bind(('127.0.0.1',port))
    env={**os.environ,'SUBTITLE_WORKSPACE_ROOT':str(root),'PYTHONDONTWRITEBYTECODE':'1',
         'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1'}
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
    server=subprocess.Popen([sys.executable,'-B','-X','utf8','-m','uvicorn','backend.app.main:app',
        '--host','127.0.0.1','--port','8766','--no-access-log'],cwd=ROOT,env=env,
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
    browser=cdp=None;checks=[]
    def wait(expression,seconds=45):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            if cdp.evaluate(expression):return
            time.sleep(.1)
        print('CHROME_STATE',cdp.evaluate("({batch:state.batch?.id,selected:state.selected,result:state.result?.job.id,count:state.result?.segments.length,busy:state.busy,loading:state.loading,toast:document.getElementById('toast').textContent})"),flush=True)
        raise RuntimeError('Chrome condition timed out: '+expression)
    try:
        wait_url('http://127.0.0.1:8766/api/config')
        browser=subprocess.Popen(['C:/Program Files/Google/Chrome/Application/chrome.exe','--headless=new',
            '--disable-gpu','--no-first-run','--disable-background-networking','--disable-component-update',
            '--disable-sync','--remote-debugging-port=9234',f'--user-data-dir={root/"browser-profile"}','about:blank'],
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
        tabs=wait_url('http://127.0.0.1:9234/json')
        cdp=CDP(next(t for t in tabs if t['type']=='page')['webSocketDebuggerUrl'])
        cdp.call('Page.enable');cdp.call('Runtime.enable')
        downloads=root/'browser-downloads';downloads.mkdir()
        cdp.call('Browser.setDownloadBehavior',{'behavior':'allow','downloadPath':str(downloads),'eventsEnabled':True})
        cdp.call('Page.navigate',{'url':'http://127.0.0.1:8766/'})
        wait("typeof state!=='undefined' && state.batch?.id==="+json.dumps(draft)+" && !state.busy && !state.loading")
        assert cdp.evaluate("!document.querySelector('.setup .batch-download-section') && !document.querySelector('.setup #batch-download-start')")
        assert cdp.evaluate("document.querySelector('.result-bottom .actions #batch-download-start')!==null")
        checks.append('left_batch_area_removed_right_fixed_toolbar_used')
        cdp.evaluate('openBatch('+json.dumps(single)+')')
        wait("state.result?.segments.length===1 && !state.loading")
        assert cdp.evaluate("document.getElementById('batch-download-wrap').hidden")
        checks.append('single_video_button_hidden')
        cdp.evaluate('openBatch('+json.dumps(draft)+')')
        wait("state.batch?.state==='draft' && !state.busy")
        assert cdp.evaluate("document.getElementById('batch-download-wrap').hidden")
        checks.append('multiple_registered_before_start_hidden')
        store.start(draft,'small')  # State fixture only, never submitted to Whisper.
        cdp.evaluate('openBatch('+json.dumps(draft)+')')
        wait("state.batch?.state==='running' && !state.busy")
        assert cdp.evaluate("!document.getElementById('batch-download-wrap').hidden && document.getElementById('batch-download-start').disabled")
        checks.append('started_multiple_zero_completed_visible_disabled')
        store.complete('draft0',[{'start':.1,'end':1.8,'text':'일부 완료 저장 결과'}])
        wait("!document.getElementById('batch-download-start').disabled")
        cdp.evaluate("document.getElementById('batch-download-start').click();document.querySelector('[data-batch-format=srt]').click()")
        wait("document.getElementById('batch-download-dialog').open")
        assert cdp.evaluate("document.getElementById('batch-confirm-summary').textContent.includes('다운로드 가능 1개 / 제외 1개')")
        cdp.evaluate("document.getElementById('batch-confirm-close').click()")
        store.update_job('draft1',state='failed',error='시험');store.finish_batch(draft)
        checks.append('partly_completed_multi_enabled_and_pending_confirmation')
        cdp.evaluate('openBatch('+json.dumps(bid)+')')
        wait("state.result?.segments.length===2 && !state.loading && !document.getElementById('batch-download-start').disabled")
        cdp.evaluate("document.getElementById('edit').click();let t=document.querySelector('.segment textarea');t.value='미저장 문구는 ZIP에 제외';t.dispatchEvent(new Event('input',{bubbles:true}));")
        for fmt in formats:
            print('CHROME_BATCH_FORMAT',fmt,flush=True)
            before=set(downloads.glob('*.zip'))
            cdp.evaluate("document.getElementById('batch-download-start').click()")
            assert cdp.evaluate("[...document.querySelectorAll('#batch-download-menu [data-batch-format]')].map(b=>b.dataset.batchFormat).join(',')==='txt,srt,vtt,smi,mp4'")
            assert cdp.evaluate("document.getElementById('download-menu').hidden && document.getElementById('batch-download-start').getAttribute('aria-expanded')==='true'")
            cdp.evaluate("document.querySelector('[data-batch-format="+fmt+"]').click()")
            wait("document.getElementById('batch-download-dialog').open")
            assert cdp.evaluate("document.getElementById('batch-confirm-summary').textContent.includes('전체 5개 / 다운로드 가능 3개 / 제외 2개')")
            assert cdp.evaluate("!document.getElementById('batch-confirm-dirty').hidden")
            assert cdp.evaluate("document.getElementById('batch-confirm-excluded').textContent.includes('추론 실패') && document.getElementById('batch-confirm-excluded').textContent.includes('추론 시작 전')")
            cdp.evaluate("document.getElementById('batch-confirm-submit').click()")
            deadline=time.monotonic()+60;created=[]
            while time.monotonic()<deadline:
                created=list(set(downloads.glob('*.zip'))-before)
                if created:
                    try:
                        with zipfile.ZipFile(created[0]) as z:
                            if z.testzip() is None:break
                    except (OSError,zipfile.BadZipFile):pass
                cdp.evaluate('true');time.sleep(.1)
            else:raise RuntimeError('Actual Chrome ZIP download failed')
            with zipfile.ZipFile(created[0]) as z:
                entries=z.namelist()
                assert len(entries)==3 and all(name.endswith('.'+fmt) for name in entries)
                assert entries[0].startswith('교육영상01_Small_자동_')
                assert entries[1].startswith('교육영상01_2_Small_자동_')
                assert entries[2].startswith('교육영상02_Small_자동_')
                if fmt!='mp4':
                    for name,jid in zip(z.namelist(),('browser1','browser2','browser0')):
                        assert z.read(name)==export_text(store.result(jid)['segments'],fmt)
            wait("document.getElementById('batch-download-status').textContent.includes('전송 완료')")
            assert cdp.evaluate('dirty()')
            checks.append(fmt+'_actual_zip_sorted_saved_content_count_dirty_exclusion_partial_confirmation')
        cdp.evaluate("window.confirm=()=>true;document.getElementById('cancel').click();document.getElementById('download-toggle').click();document.getElementById('download-srt').click()")
        deadline=time.monotonic()+10
        while not list(downloads.glob('*.srt')) and time.monotonic()<deadline:time.sleep(.1)
        assert list(downloads.glob('*.srt'));checks.append('individual_download_and_edit_cancel_preserved')
        for width,height in ((1800,900),(1440,900),(1280,768),(1280,600),(900,768),(480,768),(360,768)):
            print('CHROME_LAYOUT',width,height,flush=True)
            cdp.call('Emulation.setDeviceMetricsOverride',{'width':width,'height':height,'deviceScaleFactor':1,'mobile':False})
            cdp.evaluate('true');time.sleep(.2)
            if width<=900:
                cdp.evaluate("document.querySelector('.result-bottom').scrollIntoView({block:'end'})")
            assert cdp.evaluate('document.documentElement.scrollWidth<=innerWidth')
            assert cdp.evaluate("(()=>{const r=document.getElementById('batch-download-start').getBoundingClientRect();return r.width>0&&r.left>=0&&r.right<=innerWidth})()")
            assert cdp.evaluate("(()=>{const a=document.getElementById('download-toggle').getBoundingClientRect(),b=document.getElementById('batch-download-start').getBoundingClientRect();return a.right<=b.left || a.bottom<=b.top})()")
            if width>=1280:
                assert cdp.evaluate("(()=>{const a=document.getElementById('download-toggle').getBoundingClientRect(),b=document.getElementById('batch-download-start').getBoundingClientRect();return Math.abs(a.top-b.top)<2})()")
            cdp.evaluate("document.getElementById('batch-download-start').click()")
            assert cdp.evaluate("(()=>{const r=document.getElementById('batch-download-menu').getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&r.top>=0&&r.bottom<=innerHeight})()")
            cdp.evaluate("document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))")
            assert cdp.evaluate("document.getElementById('batch-download-menu').hidden && document.getElementById('batch-download-start').getAttribute('aria-expanded')==='false'")
            if width>900:
                assert cdp.evaluate("document.getElementById('batch-download-start').getBoundingClientRect().bottom<=innerHeight")
                assert cdp.evaluate("document.getElementById('queue').getBoundingClientRect().height>=35")
            checks.append(f'layout_{width}x{height}')
        cdp.call('Emulation.setDeviceMetricsOverride',{'width':1440,'height':900,'deviceScaleFactor':1,'mobile':False})
        # The requested four-button editing toolbar must fit too.
        cdp.evaluate("document.getElementById('edit').click()")
        for width in (1800,1440,1280):
            cdp.call('Emulation.setDeviceMetricsOverride',{'width':width,'height':768,'deviceScaleFactor':1,'mobile':False})
            assert cdp.evaluate("(()=>{const ids=['save','cancel','download-toggle','batch-download-start'];const rs=ids.map(id=>document.getElementById(id).getBoundingClientRect());return rs.every(r=>r.left>=0&&r.right<=innerWidth&&Math.abs((r.top+r.bottom)/2-(rs[0].top+rs[0].bottom)/2)<2)&&rs.slice(1).every((r,i)=>r.left>=rs[i].right)})()")
        cdp.evaluate("document.getElementById('cancel').click()")
        cdp.evaluate('window.__batchReloadMarker=true')
        cdp.call('Page.reload',{'ignoreCache':True})
        wait("!window.__batchReloadMarker && typeof state!=='undefined' && state.batch?.id==="+json.dumps(bid)+" && !state.busy && !state.loading && !document.getElementById('batch-download-wrap').hidden")
        checks.append('historical_multi_refresh_visibility_restored_four_actions_aligned')
        cdp.evaluate('openBatch('+json.dumps(single)+')')
        wait("state.result?.segments.length===1 && !state.loading && document.getElementById('batch-download-wrap').hidden")
        cdp.evaluate('window.__batchReloadMarker=true')
        cdp.call('Page.reload',{'ignoreCache':True})
        wait("!window.__batchReloadMarker && typeof state!=='undefined' && state.batch?.id==="+json.dumps(single)+" && !state.busy && !state.loading && document.getElementById('batch-download-wrap').hidden")
        checks.append('historical_single_refresh_stays_hidden')
        cdp.evaluate("openBatch('')")
        wait("!state.batch && document.getElementById('batch-download-wrap').hidden && document.getElementById('batch-download-job').hidden")
        checks.append('new_empty_batch_resets_visibility')
        # A completely successful multiple-video history also exposes the button.
        store.complete('draft1',[{'start':.1,'end':1.8,'text':'둘째 완료 저장 결과'}]);store.finish_batch(draft)
        cdp.evaluate('openBatch('+json.dumps(draft)+')')
        wait("state.batch?.state==='completed' && !state.busy && !document.getElementById('batch-download-start').disabled")
        checks.append('all_completed_multiple_enabled')
        assert not [e for e in cdp.events if e.get('method')=='Runtime.exceptionThrown']
        assert hashlib.sha256(source.read_bytes()).hexdigest()==digest
        checks.append('no_javascript_errors_no_whisper_original_video_unchanged')
        import base64
        for width in (1440,1280):
            cdp.call('Emulation.setDeviceMetricsOverride',{'width':width,'height':768,'deviceScaleFactor':1,'mobile':False})
            cdp.evaluate('window.scrollTo(0,0)');time.sleep(.2)
            cdp.evaluate("document.getElementById('edit').click()")
            image=cdp.call('Page.captureScreenshot',{'format':'png'})
            (root/f'toolbar-{width}.png').write_bytes(base64.b64decode(image['data']))
            cdp.evaluate("document.getElementById('cancel').click()")
        (root/'report.json').write_text(json.dumps({'checks':checks,'whisper_inference_run':False},ensure_ascii=False,indent=2),encoding='utf-8')
        print('BATCH_DOWNLOAD_CHROME_PASS',len(checks),'REPORT',root/'report.json',flush=True)
    finally:
        if cdp:cdp.close()
        for process in (browser,server):
            if process:
                process.terminate()
                try:process.wait(timeout=10)
                except subprocess.TimeoutExpired:process.kill();process.wait()


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--formats',nargs='+',choices=['txt','srt','vtt','smi','mp4'],default=['txt','srt','vtt','smi','mp4'])
    run(parser.parse_args().formats)
