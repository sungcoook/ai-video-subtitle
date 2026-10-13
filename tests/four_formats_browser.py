"""Focused four-format UI tests; no Whisper inference or old data changes."""
import base64
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from backend.app.config import ROOT
from backend.app.store import Store, export_text
from scripts.cdp import CDP
from tests.browser_integration import wait_url
from tests.test_app import video_bytes
from tests.test_four_formats import parse_sami

FORMATS=['txt','srt','vtt','smi']


def run():
    root=ROOT/'test_runs'/('four-formats-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
    root.mkdir(parents=True)
    source=root/'test-only.mp4';source.write_bytes(video_bytes(2))
    store=Store(root/'data/workspace.sqlite3')
    bid=store.register([{'id':'tab-test','name':'네 탭 검증.mp4','relative_path':'네 탭 검증.mp4',
                        'path':source,'digest':'test','duration':2}])
    store.start(bid,'small')
    store.complete('tab-test',[{'start':.1,'end':.8,'text':'첫 원본 문구'},
                              {'start':1,'end':1.8,'text':'변경 없는 둘째 문구'}])
    original=store.result('tab-test')
    rows=[dict(s) for s in original['segments']]
    checks=[]
    env={**os.environ,'SUBTITLE_WORKSPACE_ROOT':str(root),'PYTHONDONTWRITEBYTECODE':'1'}
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
    server=subprocess.Popen([sys.executable,'-B','-X','utf8','-m','uvicorn','backend.app.main:app',
        '--host','127.0.0.1','--port','8765','--no-access-log'],cwd=ROOT,env=env,
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
    browser,cdp=None,None
    def wait_for(expression,seconds=20):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            if cdp.evaluate(expression):return
            time.sleep(.1)
        raise RuntimeError('Browser condition timed out')
    try:
        wait_url('http://127.0.0.1:8765/api/config')
        browser=subprocess.Popen(['C:/Program Files/Google/Chrome/Application/chrome.exe',
            '--headless=new','--disable-gpu','--no-first-run','--disable-background-networking',
            '--disable-component-update','--disable-sync','--remote-debugging-port=9233',
            f'--user-data-dir={root / "browser-profile"}','about:blank'],
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
        tabs=wait_url('http://127.0.0.1:9233/json')
        cdp=CDP(next(t for t in tabs if t['type']=='page')['webSocketDebuggerUrl'])
        cdp.call('Page.enable');cdp.call('Runtime.enable')
        downloads=root/'browser-downloads';downloads.mkdir()
        cdp.call('Browser.setDownloadBehavior',{'behavior':'allow','downloadPath':str(downloads)})
        cdp.call('Page.navigate',{'url':'http://127.0.0.1:8765/'})
        wait_for("typeof state!=='undefined' && state.result?.segments.length===2 && !state.busy")
        assert cdp.evaluate("[...document.querySelectorAll('.tabs button')].map(b=>b.textContent).join(',')==='TXT,SRT,VTT,SMI'")
        checks.append('four_tabs_present')
        for origin in FORMATS:
            print('VERIFY_EDIT_SOURCE',origin,flush=True)
            cdp.evaluate('setTab('+json.dumps(origin)+');document.getElementById("edit").click()')
            expected=origin.upper()+' 탭에서 수정한 한국어 <기호> & 문구\n둘째 줄'
            cdp.evaluate("(()=>{const input=document.querySelector('#subtitle-body textarea');input.value="+json.dumps(expected)+";input.dispatchEvent(new Event('input',{bubbles:true}));return true})()")
            rows[0]['saved_text']=expected
            for target in FORMATS:
                cdp.evaluate('setTab('+json.dumps(target)+')')
                assert cdp.evaluate("document.querySelector('#subtitle-body textarea').value==="+json.dumps(expected))
                assert cdp.evaluate('dirty()')
                encoded=export_text(rows,target).decode('utf-8-sig' if target=='txt' else 'utf-8')
                wait_for("document.getElementById('file-preview-content')?.textContent==="+json.dumps(encoded))
                assert cdp.evaluate("document.getElementById('file-preview-status').textContent.includes('미저장') && document.getElementById('download-version').textContent.includes('마지막 저장본')")
            # Confirmation policy retains draft when download is cancelled.
            cdp.evaluate("window.__confirm=window.confirm;window.confirm=message=>{window.__message=message;return false}")
            cdp.evaluate("(async()=>{await download('txt');return true})()")
            assert cdp.evaluate("dirty() && window.__message.includes('마지막 저장본')")
            cdp.evaluate('window.confirm=window.__confirm;delete window.__confirm')
            assert cdp.evaluate('(async()=>{await save();return !dirty()&&!state.editing})()')
            saved=store.result('tab-test')
            assert saved['segments'][0]['saved_text']==expected
            assert saved['recognition_original']==original['recognition_original']
            checks.append(origin+'_edit_syncs_all_four_tabs_preview_and_save')
        # Compare remains canonical segments, not format strings.
        cdp.evaluate('showCompare()')
        assert cdp.evaluate("document.querySelectorAll('.diff-row').length===2 && document.querySelectorAll('.diff-row.changed').length===1")
        cdp.evaluate("document.getElementById('compare-dialog').close()")
        checks.append('whole_original_comparison_preserved')
        for fmt in FORMATS:
            cdp.evaluate('(async()=>{await download('+json.dumps(fmt)+');return true})()')
            deadline=time.monotonic()+20
            while time.monotonic()<deadline:
                files=list(downloads.glob('*.'+fmt))
                if files:break
                time.sleep(.1)
            else:raise RuntimeError('Browser subtitle download failed')
            assert files[0].read_bytes()==export_text(rows,fmt)
        parsed=parse_sami(next(downloads.glob('*.smi')).read_bytes())
        assert parsed=={0:'',100:rows[0]['saved_text'],800:'',1000:rows[1]['saved_text'],1800:''}
        checks.append('four_real_downloads_match_saved_text_and_times')
        cdp.evaluate("document.getElementById('smi-encoding').value='cp949';document.getElementById('smi-encoding').dispatchEvent(new Event('change'))")
        cdp.evaluate("(async()=>{await download('smi');return true})()")
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            legacy=list(downloads.glob('*_cp949.smi'))
            if legacy:break
            time.sleep(.1)
        else:raise RuntimeError('CP949 browser download failed')
        assert legacy[0].read_bytes()==export_text(rows,'smi','cp949')
        cdp.evaluate("document.getElementById('smi-encoding').value='utf-8';document.getElementById('smi-encoding').dispatchEvent(new Event('change'))")
        checks.append('smi_cp949_optional_download')
        cdp.evaluate('window.__beforeReload=true');cdp.call('Page.reload')
        wait_for("!window.__beforeReload && typeof state!=='undefined' && state.result?.segments[0]?.saved_text==="+json.dumps(rows[0]['saved_text']))
        checks.append('refresh_preserves_saved_common_segments')
        for width,height in [(1440,900),(1280,768),(700,900),(480,768)]:
            cdp.call('Emulation.setDeviceMetricsOverride',{'width':width,'height':height,'deviceScaleFactor':1,'mobile':False})
            for fmt in FORMATS:
                cdp.evaluate('setTab('+json.dumps(fmt)+')')
                time.sleep(.1)
                assert cdp.evaluate('document.documentElement.scrollWidth<=innerWidth')
                assert cdp.evaluate("document.querySelector('.tabs').getBoundingClientRect().right<=document.querySelector('.results').getBoundingClientRect().right")
            shot=cdp.call('Page.captureScreenshot',{'format':'png','captureBeyondViewport':False})
            (root/f'synthetic-four-tabs-{width}x{height}.png').write_bytes(base64.b64decode(shot['data']))
        checks.append('four_tab_layout_desktop_and_mobile')
        cdp.call('Emulation.setDeviceMetricsOverride',{'width':1440,'height':900,'deviceScaleFactor':1,'mobile':False})
        assert cdp.evaluate('state.config.ffmpeg.available')
        cdp.evaluate('(async()=>{await renderMp4();return true})()')
        wait_for("state.render&&!state.render.pending&&state.render.state==='completed'",60)
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            if list(downloads.glob('*.mp4')):break
            time.sleep(.1)
        else:raise RuntimeError('MP4 browser download failed')
        render=store.render(cdp.evaluate('state.render.id'))
        captions=Path(render['path']).parent/'captions.srt'
        assert captions.read_bytes()==export_text(rows,'srt')
        checks.append('saved_common_text_applies_to_real_mp4_download')
        assert not [e for e in cdp.events if e.get('method')=='Runtime.exceptionThrown']
        checks.append('no_javascript_runtime_exceptions')
        (root/'report.json').write_text(json.dumps({'checks':checks,'whisper_inference_run':False},indent=2),encoding='utf-8')
        print('FOUR_FORMAT_BROWSER_PASS',json.dumps(checks),flush=True)
        print('REPORT',root/'report.json',flush=True)
    finally:
        if cdp:cdp.close()
        for process in [browser,server]:
            if process:
                process.terminate()
                try:process.wait(timeout=10)
                except subprocess.TimeoutExpired:process.kill()


if __name__=='__main__':run()
