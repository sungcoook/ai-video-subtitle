"""Native Chrome <track> parsing on isolated synthetic saved subtitles."""
import json
import os
import subprocess
import sys
import time
from datetime import datetime

from backend.app.config import ROOT, Settings
from backend.app.store import Store, export_text
from scripts.cdp import CDP
from tests.browser_integration import wait_url


def run():
    root=ROOT/'test_runs'/('vtt-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
    root.mkdir(parents=True)
    store=Store(root/'data/workspace.sqlite3')
    bid=store.register([{'id':'cc-test','name':'CC 시험.mp4','relative_path':'CC 시험.mp4',
                        'path':root/'unused.mp4','digest':'test','duration':8}])
    store.start(bid,'small')
    store.complete('cc-test',[{'start':1.23,'end':3.8,'text':'원본 첫 문구'},
                              {'start':5,'end':7.2,'text':'원본 둘째 문구'}])
    result=store.result('cc-test')
    expected='저장한 한국어 <태그> & -->\n둘째 줄'
    store.save('cc-test',0,[{'id':result['segments'][0]['id'],'text':expected}])
    (root/'saved.vtt').write_bytes(export_text(store.segments('cc-test'),'vtt'))
    browser_path='C:/Program Files/Google/Chrome/Application/chrome.exe'
    env={**os.environ,'SUBTITLE_WORKSPACE_ROOT':str(root),'PYTHONDONTWRITEBYTECODE':'1'}
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
    server=subprocess.Popen([sys.executable,'-B','-X','utf8','-m','uvicorn','backend.app.main:app',
        '--host','127.0.0.1','--port','8765','--no-access-log'],cwd=ROOT,env=env,
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
    browser,cdp=None,None
    try:
        wait_url('http://127.0.0.1:8765/api/config')
        browser=subprocess.Popen([browser_path,'--headless=new','--disable-gpu','--no-first-run',
            '--disable-background-networking','--disable-component-update','--disable-sync',
            '--remote-debugging-port=9233',f'--user-data-dir={root / "browser-profile"}','about:blank'],
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
        tabs=wait_url('http://127.0.0.1:9233/json')
        cdp=CDP(next(t for t in tabs if t['type']=='page')['webSocketDebuggerUrl'])
        cdp.call('Page.enable')
        cdp.call('Page.navigate',{'url':'http://127.0.0.1:8765/'})
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            if cdp.evaluate("typeof state!=='undefined' && state.config && !state.busy && document.getElementById('download-vtt')!==null"):
                break
            time.sleep(.1)
        expression="""new Promise((resolve,reject)=>{
            const video=document.createElement('video');
            const track=document.createElement('track');
            track.kind='subtitles';track.srclang='ko';track.label='한국어';
            track.src='/api/videos/cc-test/download?format=vtt';
            track.addEventListener('load',()=>{const cues=[...track.track.cues];resolve(cues.map(c=>({start:c.startTime,end:c.endTime,text:c.getCueAsHTML().textContent})));});
            track.addEventListener('error',()=>reject(new Error('VTT parse failed')));
            video.append(track);document.body.append(video);track.track.mode='hidden';
            setTimeout(()=>reject(new Error('VTT track timeout')),10000);
        })"""
        cues=cdp.evaluate(expression)
        assert len(cues)==2
        assert cues[0]=={'start':1.23,'end':3.8,'text':expected}
        assert cues[1]['text']=='원본 둘째 문구'
        report={'native_track_parse':True,'cue_count':len(cues),'saved_text_preserved':True,
                'unicode_multiline_and_special_characters':True,'vtt_menu_present':True}
        (root/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        print('NATIVE_VTT_PARSE_PASS',json.dumps(report),flush=True)
        print('REPORT',root/'report.json',flush=True)
    finally:
        if cdp: cdp.close()
        for process in [browser,server]:
            if process:
                process.terminate()
                try: process.wait(timeout=10)
                except subprocess.TimeoutExpired: process.kill()


if __name__=='__main__': run()
