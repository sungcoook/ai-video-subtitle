"""Browser QA against a previously completed, isolated real-video run.

Screenshots cover the empty UI only; subtitle contents are not captured or logged.
"""
import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from backend.app.config import ROOT
from scripts.cdp import CDP


def wait_url(url, seconds=30):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        try:
            with urllib.request.urlopen(url,timeout=2) as response:
                return json.load(response)
        except Exception:
            time.sleep(.2)
    raise RuntimeError('Local service not ready')


def run(run_root):
    report=json.loads((run_root/'report.json').read_text(encoding='utf-8'))
    browser_path=Path('C:/Program Files/Google/Chrome/Application/chrome.exe')
    if not browser_path.is_file():
        browser_path=Path('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')
    profile=run_root/'browser-profile'
    screenshots=run_root/'ui-qa'
    screenshots.mkdir(exist_ok=True)
    env={**os.environ,'SUBTITLE_WORKSPACE_ROOT':str(run_root),'PYTHONDONTWRITEBYTECODE':'1'}
    hidden=getattr(subprocess,'CREATE_NO_WINDOW',0)
    server=subprocess.Popen([sys.executable,'-B','-m','uvicorn','backend.app.main:app','--host','127.0.0.1','--port','8765','--no-access-log'],cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=hidden)
    browser=None
    cdp=None
    checks=[]
    try:
        wait_url('http://127.0.0.1:8765/api/config')
        browser=subprocess.Popen([str(browser_path),'--headless=new','--disable-gpu','--no-first-run',
            '--no-default-browser-check','--disable-background-networking','--disable-component-update',
            '--disable-sync','--remote-debugging-port=9233',f'--user-data-dir={profile}','about:blank'],
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=hidden)
        tabs=wait_url('http://127.0.0.1:9233/json')
        tab=next(t for t in tabs if t['type']=='page')
        cdp=CDP(tab['webSocketDebuggerUrl'])
        cdp.call('Page.enable')
        cdp.call('Runtime.enable')
        cdp.call('Log.enable')
        cdp.call('Browser.setDownloadBehavior',{'behavior':'allow','downloadPath':str(run_root/'browser-downloads')})
        cdp.call('Page.navigate',{'url':'http://127.0.0.1:8765/'})
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            if cdp.evaluate("typeof state !== 'undefined' && Boolean(state.config) && state.batches.length>0"):
                break
            time.sleep(.2)
        else:
            raise RuntimeError('UI failed to load actual subtitle results')
        cdp.evaluate('(async()=>{await openBatch('+json.dumps(report['batch_id'])+');return true;})()')
        assert cdp.evaluate('Boolean(state.result?.segments.length)')
        checks.append('real_results_loaded')
        if report.get('interval_seconds') is not None:
            assert cdp.evaluate("document.querySelector('.brand-character').complete && document.querySelector('.brand-character').naturalWidth>0 && document.querySelector('.brand-character').getBoundingClientRect().height<=60")
            assert cdp.evaluate('state.result.job.interval_seconds==='+json.dumps(report['interval_seconds'])+' && document.getElementById("interval-select").disabled')
            checks.append('brand_image_and_frozen_interval_loaded')
            cdp.evaluate('showCompare();showRecognition()')
            assert cdp.evaluate("document.getElementById('recognition-dialog').open && document.querySelectorAll('#recognition-body .segment').length===state.result.recognition_original.length")
            cdp.evaluate("document.getElementById('recognition-dialog').close();document.getElementById('compare-dialog').close()")
            checks.append('original_recognition_view_preserved')
        assert cdp.evaluate("document.querySelectorAll('#models button').length === 4 && !document.querySelector('#subtitle-body textarea')")
        checks.append('four_models_and_read_only_default')
        # Change text via the real textarea, retaining the draft across tabs.
        cdp.evaluate("document.getElementById('edit').click(); const input=document.querySelector('#subtitle-body textarea'); input.value = input.value.slice(1) + ' [브라우저 검수 테스트]'; input.dispatchEvent(new Event('input',{bubbles:true}));")
        assert cdp.evaluate("dirty() && !document.getElementById('save').disabled")
        cdp.evaluate("document.getElementById('tab-srt').click()")
        assert cdp.evaluate("document.querySelector('#subtitle-body textarea').value.endsWith('[브라우저 검수 테스트]') && document.querySelector('.segment-time') !== null")
        cdp.evaluate("document.getElementById('tab-txt').click()")
        assert cdp.evaluate("document.querySelector('#subtitle-body textarea').value.endsWith('[브라우저 검수 테스트]')")
        checks.append('draft_preserved_across_txt_srt')
        assert cdp.evaluate("(async()=>{ await save(); return !dirty() && !state.editing && state.result.job.revision > 1; })()")
        checks.append('browser_save_persisted')
        cdp.evaluate("document.getElementById('compare').click()")
        assert cdp.evaluate("document.querySelectorAll('.diff-row').length===state.result.segments.length && document.querySelectorAll('.diff-row.changed').length===1 && document.querySelectorAll('.diff-cell ins').length>0 && document.querySelectorAll('.diff-cell del').length>0")
        assert cdp.evaluate("Array.from(document.querySelectorAll('.diff-row')).every(row=>Math.abs(row.children[0].getBoundingClientRect().top-row.children[1].getBoundingClientRect().top)<1)")
        checks.append('full_comparison_and_row_alignment')
        cdp.evaluate("document.getElementById('close-compare').click()")
        previous_downloads={p.name:(p.stat().st_mtime_ns,p.stat().st_size) for p in (run_root/'browser-downloads').glob('*')}
        cdp.evaluate("download('txt'); download('srt')")
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            downloads=[p for p in (run_root/'browser-downloads').glob('*')
                       if (p.stat().st_mtime_ns,p.stat().st_size)!=previous_downloads.get(p.name)]
            if any(p.suffix=='.txt' for p in downloads) and any(p.suffix=='.srt' for p in downloads):
                break
            time.sleep(.2)
        else:
            raise RuntimeError('Browser downloads did not complete')
        expected_saved_text=cdp.evaluate('state.result.segments[0].saved_text')
        for file in downloads:
            if file.suffix in ('.txt','.srt'):
                assert expected_saved_text in file.read_text(encoding='utf-8-sig'), 'Browser download contains stale text'
        checks.append('browser_txt_srt_downloads')
        cdp.evaluate('window.__qa_before_reload=true')
        cdp.call('Page.reload')
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            if cdp.evaluate("!window.__qa_before_reload && typeof state!=='undefined' && document.querySelectorAll('#models button').length===4 && state.result?.segments[0]?.saved_text.endsWith('[브라우저 검수 테스트]')"):
                break
            time.sleep(.2)
        else:
            raise RuntimeError('Browser save not restored after refresh')
        checks.append('browser_refresh_persistence')
        # Stress only the browser rendering layer with clearly synthetic text.
        # The actual database and recognition result are untouched.
        cdp.evaluate("window.__qaRealResult=state.result; state.result={job:state.result.job,segments:Array.from({length:1200},(_,i)=>({id:'qa-'+i,sequence:i+1,start:i,end:i+0.8,original_text:'긴 자막 검수 테스트 '.repeat(12),saved_text:'긴 자막 검수 테스트 '.repeat(12)+(i%20===0?' 수정':'' )}))}; state.draft=new Map(state.result.segments.map(s=>[s.id,s.saved_text])); renderResult();")
        assert cdp.evaluate("document.querySelectorAll('.segment').length===1200 && document.getElementById('subtitle-body').scrollHeight>document.getElementById('subtitle-body').clientHeight")
        cdp.evaluate("showCompare()")
        assert cdp.evaluate("document.querySelectorAll('.diff-row').length===1200 && document.querySelectorAll('.diff-row.changed').length===60 && Array.from(document.querySelectorAll('.diff-row')).every(row=>Math.abs(row.children[0].getBoundingClientRect().top-row.children[1].getBoundingClientRect().top)<1)")
        cdp.evaluate("document.getElementById('compare-dialog').close();state.result=window.__qaRealResult;state.draft=new Map(state.result.segments.map(s=>[s.id,s.saved_text]));renderResult();delete window.__qaRealResult;")
        checks.append('long_subtitles_1200_segments_and_comparison')
        if cdp.evaluate('state.config.ffmpeg.available'):
            previous_mp4={p.name for p in (run_root/'browser-downloads').glob('*.mp4')}
            cdp.evaluate("(async()=>{await renderMp4();return true;})()")
            print('BROWSER_MP4_RENDER_STARTED',flush=True)
            deadline=time.monotonic()+600
            while time.monotonic()<deadline:
                if cdp.evaluate("state.render && !state.render.pending && document.getElementById('render-state').textContent.includes('준비 완료')"):
                    break
                time.sleep(.5)
            else:
                raise RuntimeError('Browser MP4 rendering failed or timed out')
            rendered_id=cdp.evaluate('state.render.id')
            deadline=time.monotonic()+30
            while time.monotonic()<deadline:
                if any(p.name not in previous_mp4 for p in (run_root/'browser-downloads').glob('*.mp4')):
                    break
                time.sleep(.2)
            else:
                raise RuntimeError('Browser MP4 download failed')
            checks.append('browser_edited_mp4_render_and_download')
        # Empty state contains no actual transcript and is safe to capture.
        cdp.evaluate("(async()=>{await openBatch('');document.getElementById('toast').hidden=true;return true;})()")
        assert cdp.evaluate("document.getElementById('render-state').textContent==='' && document.querySelectorAll('#models button').length===4")
        for width,height in [(1440,900),(1280,768),(1440,768),(1280,900),(700,900)]:
            cdp.call('Emulation.setDeviceMetricsOverride',{'width':width,'height':height,'deviceScaleFactor':1,'mobile':False})
            time.sleep(.15)
            assert cdp.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), f'Horizontal overflow at {width}x{height}'
            if width>=1000:
                assert cdp.evaluate("document.querySelector('.result-bottom').getBoundingClientRect().bottom <= innerHeight && document.querySelector('.setup').getBoundingClientRect().bottom <= innerHeight")
            shot=cdp.call('Page.captureScreenshot',{'format':'png','captureBeyondViewport':False})
            (screenshots/f'empty-{width}x{height}.png').write_bytes(base64.b64decode(shot['data']))
            checks.append(f'layout_{width}x{height}')
        # Exercise browser input handlers with actual files, without starting new inference.
        cdp.call('Emulation.setDeviceMetricsOverride',{'width':1440,'height':900,'deviceScaleFactor':1,'mobile':False})
        document=cdp.call('DOM.getDocument')['root']['nodeId']
        file_node=cdp.call('DOM.querySelector',{'nodeId':document,'selector':'#files-input'})['nodeId']
        cdp.call('DOM.setFileInputFiles',{'nodeId':file_node,'files':[str(ROOT/'test_video.mp4')]})
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            if cdp.evaluate("state.batch?.jobs.length===1 && state.batch.state==='draft' && !state.busy"):
                break
            time.sleep(.2)
        else:
            raise RuntimeError('Browser file upload failed')
        assert cdp.evaluate("state.batch.jobs[0].state==='waiting' && !document.getElementById('start').disabled")
        checks.append('browser_file_upload_without_inference')
        if report.get('interval_seconds') is not None:
            for value in ['3','5','7','10']:
                cdp.evaluate("document.getElementById('interval-select').value="+json.dumps(value)+";document.getElementById('interval-select').dispatchEvent(new Event('change'))")
                assert cdp.evaluate('intervalValue()==='+value+' && !document.getElementById("start").disabled')
            cdp.evaluate("document.getElementById('interval-select').value='custom';document.getElementById('interval-select').dispatchEvent(new Event('change'));document.getElementById('interval-custom').value='0';document.getElementById('interval-custom').dispatchEvent(new Event('input'))")
            assert cdp.evaluate("!document.getElementById('interval-custom-wrap').hidden && document.getElementById('start').disabled && Number.isNaN(intervalValue())")
            cdp.evaluate("document.getElementById('interval-custom').value='2.5';document.getElementById('interval-custom').dispatchEvent(new Event('input'))")
            assert cdp.evaluate("intervalValue()===2.5 && !document.getElementById('start').disabled")
            cdp.evaluate("document.getElementById('interval-select').value='auto';document.getElementById('interval-select').dispatchEvent(new Event('change'))")
            assert cdp.evaluate('intervalValue()===null')
            checks.append('interval_presets_custom_validation_and_auto_default')
        cdp.evaluate("(async()=>{await openBatch('');return true;})()")
        folder=run_root/'browser-upload-fixtures'
        (folder/'nested').mkdir(parents=True,exist_ok=True)
        for dest in [folder/'video10.mp4',folder/'nested/video2.mp4']:
            if not dest.exists():
                shutil.copyfile(ROOT/'test_video.mp4',dest)
        folder_node=cdp.call('DOM.querySelector',{'nodeId':document,'selector':'#folder-input'})['nodeId']
        cdp.call('DOM.setFileInputFiles',{'nodeId':folder_node,'files':[str(folder)]})
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            if cdp.evaluate("state.batch?.jobs.length===2 && !state.busy"):
                break
            time.sleep(.2)
        else:
            raise RuntimeError('Browser folder upload failed')
        assert cdp.evaluate("state.batch.jobs.map(j=>j.name).join(',')==='video2.mp4,video10.mp4' && state.batch.jobs[0].relative_path.includes('nested/') && state.batch.jobs.every(j=>j.state==='waiting')")
        checks.append('browser_folder_upload_nested_and_natural_sort')
        if 'rendered_id' in locals():
            cdp.evaluate("(async()=>{await openBatch('');return true;})()")
            expression="(async()=>{const bytes=await (await fetch('/api/renders/"+rendered_id+"/download')).arrayBuffer();const file=new File([bytes],'드롭 테스트.mp4',{type:'video/mp4'});const transfer=new DataTransfer();transfer.items.add(file);document.getElementById('drop-zone').dispatchEvent(new DragEvent('drop',{dataTransfer:transfer,bubbles:true,cancelable:true}));return true;})()"
            cdp.evaluate(expression)
            deadline=time.monotonic()+30
            while time.monotonic()<deadline:
                if cdp.evaluate("state.batch?.jobs.length===1 && !state.busy"):
                    break
                time.sleep(.2)
            else:
                raise RuntimeError('Browser drag-drop upload failed')
            assert cdp.evaluate("state.batch.jobs[0].name==='드롭 테스트.mp4' && state.batch.jobs[0].state==='waiting'")
            checks.append('browser_drag_drop_upload')
        exceptions=[e for e in cdp.events if e.get('method')=='Runtime.exceptionThrown']
        assert not exceptions, 'Browser JavaScript runtime errors detected'
        checks.append('no_javascript_runtime_errors')
        (screenshots/'report.json').write_text(json.dumps({'checks':checks},indent=2),encoding='utf-8')
        print('BROWSER_QA_COMPLETE',json.dumps(checks),flush=True)
    finally:
        if cdp:
            cdp.close()
        if browser:
            browser.terminate()
            try: browser.wait(timeout=10)
            except subprocess.TimeoutExpired: browser.kill()
        server.terminate()
        try: server.wait(timeout=10)
        except subprocess.TimeoutExpired: server.kill()


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('run_directory',type=Path)
    run(parser.parse_args().run_directory.resolve())
