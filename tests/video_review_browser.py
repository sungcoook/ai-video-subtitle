"""Incremental review acceptance tests. Isolated data; no Whisper inference."""
import argparse
import base64
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime

import av
import numpy as np
from backend.app.config import ROOT
from backend.app.store import Store
from scripts.cdp import CDP
from tests.browser_integration import wait_url


def run(stage):
    root=ROOT/'test_runs'/('video-review-stage'+str(stage)+'-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
    root.mkdir(parents=True)
    source=root/'review-sample.mp4'
    with av.open(str(source),mode='w') as output:
        stream=output.add_stream('libx264',rate=10)
        stream.width,stream.height,stream.pix_fmt=320,180,'yuv420p'
        stream.options={'preset':'ultrafast','crf':'30'}
        for i in range(120):
            frame=av.VideoFrame.from_ndarray(np.full((180,320,3),i%255,dtype=np.uint8),format='rgb24')
            for packet in stream.encode(frame):output.mux(packet)
        for packet in stream.encode():output.mux(packet)
    original=ROOT/'test_video.mp4'
    legacy=root/'unsupported.avi'
    with av.open(str(legacy),mode='w') as output:
        stream=output.add_stream('mpeg4',rate=10)
        stream.width,stream.height,stream.pix_fmt=320,180,'yuv420p'
        for i in range(20):
            frame=av.VideoFrame.from_ndarray(np.zeros((180,320,3),dtype=np.uint8),format='rgb24')
            for packet in stream.encode(frame):output.mux(packet)
        for packet in stream.encode():output.mux(packet)
    originals={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in [source,original]}
    store=Store(root/'data/workspace.sqlite3')
    bid=store.register([{'id':jid,'name':name,'relative_path':name,'path':path,'duration':duration,'digest':'fixture'}
        for jid,name,path,duration in [('review-a','01 검수 예시.mp4',source,12),
            ('review-b','02 실제 테스트 영상.mp4',original,12),('review-missing','03 없는 영상.mp4',root/'absent.mp4',12),
            ('review-legacy','04 구형 AVI.avi',legacy,2)]])
    store.start(bid,'small')
    for jid in ['review-a','review-b','review-missing','review-legacy']:
        segments = ([{'start':.1,'end':.4,'text':'첫 자막 <기호> & 한국어'},
                     {'start':.6,'end':1,'text':'둘째 자막'}, {'start':1.2,'end':1.8,'text':'세 번째 자막'}]
                    if jid == 'review-legacy' else
                    [{'start':.5,'end':2,'text':'첫 자막 <기호> & 한국어'},
                     {'start':3,'end':5,'text':'둘째 자막'}, {'start':6,'end':9,'text':'세 번째 자막'}])
        store.complete(jid, segments)
    store.finish_batch(bid)
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
    env={**os.environ,'SUBTITLE_WORKSPACE_ROOT':str(root),'PYTHONDONTWRITEBYTECODE':'1'}
    server=subprocess.Popen([sys.executable,'-B','-X','utf8','-m','uvicorn','backend.app.main:app',
        '--host','127.0.0.1','--port','8765','--no-access-log'],cwd=ROOT,env=env,
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
    browser,cdp=None,None
    checks=[]
    def wait_for(expression):
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            if cdp.evaluate(expression):return
            time.sleep(.1)
        raise AssertionError('Acceptance condition timed out: '+expression)
    def seek(moment):
        cdp.evaluate(f"document.getElementById('review-video').currentTime={moment}")
        wait_for(f"!document.getElementById('review-video').seeking&&Math.abs(document.getElementById('review-video').currentTime-{moment})<.1")
    try:
        wait_url('http://127.0.0.1:8765/api/config')
        browser=subprocess.Popen(['C:/Program Files/Google/Chrome/Application/chrome.exe','--headless=new',
            '--disable-gpu','--no-first-run','--disable-background-networking','--disable-component-update',
            '--disable-sync','--autoplay-policy=no-user-gesture-required','--remote-debugging-port=9233',
            f'--user-data-dir={root / "browser-profile"}','about:blank'],
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
        tabs=wait_url('http://127.0.0.1:9233/json')
        cdp=CDP(next(t for t in tabs if t['type']=='page')['webSocketDebuggerUrl'])
        cdp.call('Page.enable');cdp.call('Runtime.enable')
        cdp.call('Emulation.setDeviceMetricsOverride',{'width':1440,'height':900,'deviceScaleFactor':1,'mobile':False})
        cdp.call('Page.navigate',{'url':'http://127.0.0.1:8765/'})
        wait_for("typeof state!=='undefined'&&state.selected==='review-a'&&state.result&&!state.busy&&document.getElementById('review-video').readyState>=2")
        assert cdp.evaluate("!document.getElementById('review-player').hidden&&Math.abs(document.getElementById('review-video').duration-12)<.2")
        seek(3.5)
        cdp.evaluate("(async()=>{await document.getElementById('review-video').play();return true})()")
        wait_for("document.getElementById('review-video').currentTime>3.6")
        cdp.evaluate("document.getElementById('review-video').pause()")
        assert cdp.evaluate("document.getElementById('review-video').paused")
        cdp.evaluate("document.getElementById('player-toggle').click()")
        assert cdp.evaluate("document.getElementById('player-content').hidden&&document.getElementById('player-toggle').getAttribute('aria-expanded')==='false'")
        cdp.evaluate("document.getElementById('player-toggle').click()")
        checks.append('stage3_original_play_pause_seek_and_collapse')
        if stage>=4:
            seek(3.5)
            second=store.result('review-a')['segments'][1]['id']
            for fmt in ['txt','srt','vtt','smi']:
                cdp.evaluate('setTab('+json.dumps(fmt)+')')
                assert cdp.evaluate("document.querySelector('.active-caption')?.dataset.segment==="+json.dumps(second))
                assert cdp.evaluate("document.querySelectorAll('.active-caption').length===1")
            seek(2.5)
            assert cdp.evaluate("document.querySelectorAll('.active-caption').length===0")
            seek(6.5)
            third=store.result('review-a')['segments'][2]['id']
            assert cdp.evaluate("document.querySelector('.active-caption')?.dataset.segment==="+json.dumps(third))
            checks.append('stage4_same_active_segment_four_tabs_seek_pause_and_silence')
        if stage>=5:
            cdp.evaluate("setTab('txt');document.querySelector('.cue-jump').click()")
            wait_for("!document.getElementById('review-video').paused&&document.getElementById('review-video').currentTime>=.5&&document.getElementById('review-video').currentTime<2")
            cdp.evaluate("document.getElementById('review-video').pause();document.getElementById('edit').click()")
            seek(3.5)
            cdp.evaluate("document.querySelector('#subtitle-body textarea').click();document.querySelector('#subtitle-body textarea').focus()")
            assert cdp.evaluate("state.editing&&document.getElementById('review-video').paused&&Math.abs(document.getElementById('review-video').currentTime-3.5)<.1")
            cdp.evaluate("document.getElementById('cancel').click()")
            checks.append('stage5_cue_button_seeks_and_plays_textarea_click_does_not_seek')
        if stage>=6:
            cdp.call('Emulation.setDeviceMetricsOverride',{'width':1280,'height':768,'deviceScaleFactor':1,'mobile':False})
            cdp.evaluate("setTab('srt');document.getElementById('follow-caption').checked=true;document.getElementById('subtitle-body').scrollTop=0")
            seek(.8);seek(6.5)
            assert cdp.evaluate("document.getElementById('subtitle-body').scrollTop>0")
            cdp.evaluate("document.getElementById('follow-caption').checked=false;document.getElementById('subtitle-body').scrollTop=0")
            seek(.8);seek(6.5)
            assert cdp.evaluate("document.getElementById('subtitle-body').scrollTop===0")
            cdp.evaluate("document.getElementById('follow-caption').checked=true;document.getElementById('edit').click()")
            assert cdp.evaluate("!document.getElementById('follow-caption').checked")
            cdp.evaluate("document.getElementById('subtitle-body').scrollTop=0")
            seek(.8);seek(6.5)
            assert cdp.evaluate("document.getElementById('subtitle-body').scrollTop===0")
            cdp.evaluate("document.getElementById('follow-caption').checked=true;document.getElementById('follow-caption').dispatchEvent(new Event('change'))")
            assert cdp.evaluate("document.getElementById('subtitle-body').scrollTop>0")
            cdp.evaluate("document.getElementById('cancel').click()")
            cdp.call('Emulation.setDeviceMetricsOverride',{'width':1440,'height':900,'deviceScaleFactor':1,'mobile':False})
            checks.append('stage6_follow_toggle_editing_pause_and_explicit_resume')
        if stage>=7:
            wait_for("!document.getElementById('cc-toggle').disabled&&document.getElementById('review-video').textTracks[0]?.cues?.length===3")
            cdp.evaluate("document.getElementById('cc-toggle').click()")
            assert cdp.evaluate("document.getElementById('cc-toggle').getAttribute('aria-pressed')==='true'&&document.getElementById('review-video').textTracks[0].mode==='showing'")
            seek(3.5)
            assert cdp.evaluate("document.getElementById('review-video').textTracks[0].activeCues[0].text==='둘째 자막'")
            seek(.8)
            assert cdp.evaluate("document.getElementById('review-video').textTracks[0].activeCues[0].getCueAsHTML().textContent==='첫 자막 <기호> & 한국어'")
            cdp.evaluate("document.getElementById('cc-toggle').click()")
            assert cdp.evaluate("document.getElementById('review-video').textTracks[0].mode==='hidden'&&document.getElementById('cc-toggle').getAttribute('aria-pressed')==='false'")
            checks.append('stage7_real_vtt_track_cc_toggle_timing_korean_and_escaping')
        if stage>=8:
            baseline=store.result('review-a')
            for fmt in ['txt','srt','vtt','smi']:
                expected=fmt.upper()+' 편집본 <표시> & 한국어'
                cdp.evaluate('setTab('+json.dumps(fmt)+');document.getElementById("edit").click()')
                seek(.8)
                cdp.evaluate("document.querySelector('#subtitle-body textarea').value="+json.dumps(expected)+";document.querySelector('#subtitle-body textarea').dispatchEvent(new Event('input'))")
                wait_for("document.getElementById('review-video').textTracks.length===1&&document.getElementById('review-video').textTracks[0]?.cues?.[0]?.getCueAsHTML().textContent==="+json.dumps(expected))
                assert cdp.evaluate("document.getElementById('cc-version').textContent.includes('미저장')&&document.getElementById('download-version').textContent.includes('마지막 저장본')")
                assert store.result('review-a')==baseline
                assert cdp.evaluate("Math.abs(document.getElementById('review-video').currentTime-.8)<.1")
                cdp.evaluate("window.__confirm=window.confirm;window.confirm=()=>true;document.getElementById('cancel').click();window.confirm=window.__confirm")
                wait_for("document.getElementById('review-video').textTracks.length===1&&document.getElementById('review-video').textTracks[0]?.cues?.[0]?.getCueAsHTML().textContent==='첫 자막 <기호> & 한국어'")
            cdp.evaluate("document.getElementById('edit').click();document.querySelector('#subtitle-body textarea').value='최종 저장 자막';document.querySelector('#subtitle-body textarea').dispatchEvent(new Event('input'));document.getElementById('save').click()")
            wait_for("!state.busy&&!state.editing&&state.result.job.revision===1&&document.getElementById('review-video').textTracks.length===1&&document.getElementById('review-video').textTracks[0]?.cues?.[0]?.text==='최종 저장 자막'")
            assert store.result('review-a')['segments'][0]['saved_text']=='최종 저장 자막'
            assert cdp.evaluate("document.getElementById('cc-version').textContent.includes('저장본 r1')")
            assert cdp.evaluate("(async()=>{const r=await fetch('/api/videos/review-a/download?format=vtt');return (await r.text()).includes('최종 저장 자막')})()")
            checks.append('stage8_four_tab_draft_cc_cancel_save_download_and_playhead_preserved')
        if stage>=9:
            # Delay a previous video's CC response and instrument track URLs.
            cdp.evaluate("window.__nativeFetch=window.fetch;window.__originalCreate=URL.createObjectURL;window.__originalRevoke=URL.revokeObjectURL;window.__liveURLs=new Set();URL.createObjectURL=blob=>{const url=window.__originalCreate(blob);window.__liveURLs.add(url);return url};URL.revokeObjectURL=url=>{window.__liveURLs.delete(url);window.__originalRevoke(url)};window.fetch=async(...args)=>{const response=await window.__nativeFetch(...args);if(String(args[0]).includes('/review-a/preview?format=vtt')){window.__delayed=true;await new Promise(resolve=>setTimeout(resolve,800));}return response};document.getElementById('edit').click();document.querySelector('#subtitle-body textarea').value='이전 영상의 늦은 편집본';document.querySelector('#subtitle-body textarea').dispatchEvent(new Event('input'))")
            wait_for("window.__delayed===true")
            cdp.evaluate("window.__confirm=window.confirm;window.confirm=()=>false;selectJob('review-b')")
            assert cdp.evaluate("state.selected==='review-a'&&dirty()&&document.getElementById('review-video').src.includes('/review-a/source')")
            cdp.evaluate("window.confirm=()=>true;selectJob('review-b');window.confirm=window.__confirm")
            wait_for("state.selected==='review-b'&&state.result?.job.id==='review-b'&&document.getElementById('review-video').readyState>=2&&!document.getElementById('cc-toggle').disabled")
            time.sleep(1)
            assert cdp.evaluate("document.getElementById('review-video').paused&&document.getElementById('review-video').currentTime<.2&&document.getElementById('review-video').textTracks.length===1&&document.getElementById('review-video').textTracks[0].cues[0].getCueAsHTML().textContent==='첫 자막 <기호> & 한국어'")
            assert cdp.evaluate("document.querySelectorAll('.active-caption').length===0&&!state.editing&&!dirty()&&window.__liveURLs.size===1")
            cdp.evaluate("window.fetch=window.__nativeFetch;document.getElementById('review-video').textTracks[0].mode='showing'")
            wait_for("document.getElementById('cc-toggle').getAttribute('aria-pressed')==='true'")
            # Use the existing original video for a real read-only playback check.
            cdp.evaluate("(async()=>{await document.getElementById('review-video').play();return true})()")
            wait_for("document.getElementById('review-video').currentTime>.1")
            cdp.evaluate("document.getElementById('review-video').pause()")
            cdp.evaluate("Promise.all([selectJob('review-a'),selectJob('review-b')])")
            wait_for("state.selected==='review-b'&&state.result?.job.id==='review-b'&&document.getElementById('review-video').readyState>=2&&!document.getElementById('cc-toggle').disabled")
            assert cdp.evaluate("document.getElementById('review-video').src.includes('/review-b/source')&&document.getElementById('review-video').textTracks.length===1")
            cdp.evaluate("selectJob('review-missing')")
            wait_for("state.result?.job.id==='review-missing'&&document.getElementById('player-status').classList.contains('error')&&document.getElementById('player-status').textContent.includes('찾을 수 없습니다')")
            assert cdp.evaluate("!document.getElementById('edit').disabled&&!document.getElementById('download-toggle').disabled&&document.querySelector('.cue-jump').disabled")
            cdp.evaluate("selectJob('review-legacy')")
            wait_for("state.result?.job.id==='review-legacy'&&document.getElementById('player-status').classList.contains('error')")
            assert cdp.evaluate("!document.getElementById('edit').disabled&&!document.getElementById('download-toggle').disabled&&document.getElementById('player-status').textContent.includes('Chrome')")
            cdp.evaluate("(async()=>{await openBatch('');return true})()")
            assert cdp.evaluate("document.getElementById('review-player').hidden&&document.getElementById('review-video').textTracks.length===0&&window.__liveURLs.size===0")
            cdp.evaluate("URL.createObjectURL=window.__originalCreate;URL.revokeObjectURL=window.__originalRevoke")
            cdp.evaluate('(async()=>{await openBatch('+json.dumps(bid)+');return true})()')
            wait_for("document.getElementById('review-video').readyState>=2&&!document.getElementById('cc-toggle').disabled")
            checks.append('stage9_dirty_warning_stale_cc_fast_switch_original_playback_missing_source_cleanup')
        if stage in (10,11):
            # Rapid input keeps playback moving; only the newest caption wins.
            cdp.evaluate("document.getElementById('edit').click();document.getElementById('review-video').currentTime=.6")
            cdp.evaluate("(async()=>{await document.getElementById('review-video').play();return true})()")
            cdp.evaluate("(()=>{const input=document.querySelector('#subtitle-body textarea');for(let i=0;i<12;i++){input.value='빠른 수정 '+i;input.dispatchEvent(new Event('input'));}})()")
            wait_for("document.getElementById('review-video').textTracks.length===1&&document.getElementById('review-video').textTracks[0]?.cues?.[0]?.text==='빠른 수정 11'")
            assert cdp.evaluate("!document.getElementById('review-video').paused&&document.getElementById('review-video').currentTime>.6")
            cdp.evaluate("document.getElementById('review-video').pause();window.__confirm=window.confirm;window.confirm=()=>true;document.getElementById('cancel').click();window.confirm=window.__confirm")
            wait_for("document.getElementById('review-video').textTracks.length===1&&document.getElementById('review-video').textTracks[0]?.cues?.[0]?.text==='최종 저장 자막'")
            for width,height in [(1440,900),(1280,768),(1024,768),(900,768),(480,768),(360,768)]:
                cdp.call('Emulation.setDeviceMetricsOverride',{'width':width,'height':height,'deviceScaleFactor':1,'mobile':False})
                cdp.evaluate("document.querySelector('.results').scrollIntoView({block:'end'})")
                for fmt in ['txt','srt','vtt','smi']:
                    cdp.evaluate('setTab('+json.dumps(fmt)+')')
                    assert cdp.evaluate("document.documentElement.scrollWidth<=innerWidth&&document.getElementById('subtitle-body').clientHeight>=120&&document.querySelector('.actions').getBoundingClientRect().right<=document.querySelector('.results').getBoundingClientRect().right")
                shot=cdp.call('Page.captureScreenshot',{'format':'png','captureBeyondViewport':False})
                (root/f'review-{width}x{height}.png').write_bytes(base64.b64decode(shot['data']))
                cdp.evaluate("document.getElementById('player-toggle').click()")
                assert cdp.evaluate("document.getElementById('player-content').hidden&&document.getElementById('review-video').paused")
                cdp.evaluate("document.getElementById('player-toggle').click()")
            cdp.call('Emulation.setDeviceMetricsOverride',{'width':1440,'height':900,'deviceScaleFactor':1,'mobile':False})
            cdp.evaluate("setTab('srt');document.getElementById('cc-toggle').click()")
            seek(.8)
            checks.append('stage10_rapid_edits_playback_preserved_six_viewports_four_tabs_collapsed_player')
        if stage==11:
            # Reproduce the installed extension's actual shadow host and older class host.
            cdp.evaluate("(()=>{for(const tag of ['vsc-controller','div']){const host=document.createElement(tag);host.className='vsc-controller';host.style.cssText='position:fixed;top:0;left:0;z-index:999999';const shadow=host.attachShadow({mode:'open'});for(const label of ['1.00','←','−','+','→']){const b=document.createElement('button');b.textContent=label;shadow.append(b)}document.body.prepend(host);}})()")
            assert cdp.evaluate("[...document.querySelectorAll('vsc-controller,.vsc-controller')].every(e=>getComputedStyle(e).display==='none'&&e.getBoundingClientRect().width===0)")
            assert cdp.evaluate("document.getElementById('review-video').controls&&document.querySelector('.cue-jump').getBoundingClientRect().width>0")
            checks.append('audit_extension_current_and_legacy_shadow_controls_hidden_native_controls_retained')
            # Closing a download always synchronizes the menu and accessibility state.
            cdp.evaluate("document.getElementById('download-toggle').click()")
            assert cdp.evaluate("!document.getElementById('download-menu').hidden&&document.getElementById('download-toggle').getAttribute('aria-expanded')==='true'")
            cdp.evaluate("(async()=>{await download('txt');return true})()")
            assert cdp.evaluate("document.getElementById('download-menu').hidden&&document.getElementById('download-toggle').getAttribute('aria-expanded')==='false'")
            cdp.evaluate("document.getElementById('download-toggle').click();document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))")
            assert cdp.evaluate("document.getElementById('download-menu').hidden&&document.getElementById('download-toggle').getAttribute('aria-expanded')==='false'")
            cdp.evaluate("document.getElementById('download-toggle').click();document.getElementById('player-status').click()")
            assert cdp.evaluate("document.getElementById('download-menu').hidden&&document.getElementById('download-toggle').getAttribute('aria-expanded')==='false'")
            checks.append('audit_download_menu_close_download_escape_outside_aria_state')
            cdp.evaluate("document.getElementById('player-toggle').click();document.querySelector('.cue-jump').click()")
            wait_for("!document.getElementById('player-content').hidden&&!document.getElementById('review-video').paused")
            cdp.evaluate("document.getElementById('review-video').pause();document.getElementById('follow-caption').checked=true;document.getElementById('subtitle-body').dispatchEvent(new KeyboardEvent('keydown',{key:'PageDown',bubbles:true}))")
            assert cdp.evaluate("!document.getElementById('follow-caption').checked")
            checks.append('audit_hidden_player_expands_on_explicit_cue_play_keyboard_follow_pause')
            cdp.evaluate("window.__saveFetch=window.fetch;window.fetch=(url,opts)=>String(url).includes('/subtitles')&&opts?.method==='PUT'?Promise.resolve(new Response(JSON.stringify({detail:'시험 저장 충돌'}),{status:409,headers:{'Content-Type':'application/json'}})):window.__saveFetch(url,opts);document.getElementById('edit').click();document.querySelector('#subtitle-body textarea').value='실패 후 보존할 수정';document.querySelector('#subtitle-body textarea').dispatchEvent(new Event('input'));document.getElementById('save').click()")
            wait_for("!state.busy&&document.getElementById('toast').textContent.includes('시험 저장 충돌')")
            assert cdp.evaluate("state.editing&&dirty()&&document.querySelector('#subtitle-body textarea').value==='실패 후 보존할 수정'")
            cdp.evaluate("window.fetch=window.__saveFetch;window.__ccFetch=window.fetch;window.fetch=(url,opts)=>String(url).includes('/preview?format=vtt')?Promise.resolve(new Response(JSON.stringify({detail:'시험 CC 연결 오류'}),{status:503,headers:{'Content-Type':'application/json'}})):window.__ccFetch(url,opts);document.querySelector('#subtitle-body textarea').value='CC 실패 시험 수정';document.querySelector('#subtitle-body textarea').dispatchEvent(new Event('input'))")
            wait_for("document.getElementById('cc-version').textContent.includes('미리보기 실패')")
            assert cdp.evaluate("document.getElementById('review-video').textTracks.length===0&&document.getElementById('cc-toggle').disabled&&state.editing&&dirty()")
            cdp.evaluate("window.fetch=window.__ccFetch;setTab('txt')")
            wait_for("document.getElementById('review-video').textTracks.length===1&&document.getElementById('review-video').textTracks[0]?.cues?.[0]?.text==='CC 실패 시험 수정'")
            cdp.evaluate("window.__confirm=window.confirm;window.confirm=()=>true;document.getElementById('cancel').click();window.confirm=window.__confirm")
            wait_for("document.getElementById('review-video').textTracks.length===1&&!document.getElementById('cc-toggle').disabled")
            checks.append('audit_save_failure_preserves_draft_cc_failure_hides_stale_track_retry_recovers')
            for width,height in [(1280,600),(1024,600),(900,600),(360,640)]:
                cdp.call('Emulation.setDeviceMetricsOverride',{'width':width,'height':height,'deviceScaleFactor':1,'mobile':False})
                cdp.evaluate("document.querySelector('.results').scrollIntoView({block:'end'});toast('상태 알림 확인')")
                print('SHORT_LAYOUT',width,height,cdp.evaluate("(()=>{const out={width:document.documentElement.scrollWidth};for(const s of ['.results','.review-player','.result-top','#subtitle-body','.result-bottom'])out[s]=document.querySelector(s).getBoundingClientRect().height;return out})()"),flush=True)
                shot=cdp.call('Page.captureScreenshot',{'format':'png','captureBeyondViewport':False})
                (root/f'pre-audit-{width}x{height}.png').write_bytes(base64.b64decode(shot['data']))
                assert cdp.evaluate("document.documentElement.scrollWidth<=innerWidth&&document.getElementById('subtitle-body').clientHeight>=90")
                assert cdp.evaluate("(()=>{const b=document.getElementById('download-toggle'),r=b.getBoundingClientRect(),hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return hit===b||b.contains(hit)})()")
                cdp.evaluate("document.getElementById('download-toggle').click()")
                assert cdp.evaluate("(()=>{const b=document.getElementById('download-smi'),r=b.getBoundingClientRect(),hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return hit===b||b.contains(hit)})()")
                cdp.evaluate("setDownloadMenu(false)")
                shot=cdp.call('Page.captureScreenshot',{'format':'png','captureBeyondViewport':False})
                (root/f'audit-{width}x{height}.png').write_bytes(base64.b64decode(shot['data']))
            checks.append('audit_short_viewports_toast_does_not_block_actions_download_menu_hit_testing')
            cdp.call('Emulation.setDeviceMetricsOverride',{'width':1440,'height':900,'deviceScaleFactor':1,'mobile':False})
            # Exercise real upload widgets without starting inference.
            cdp.evaluate("(async()=>{await openBatch('');return true})()")
            assert cdp.evaluate("document.getElementById('limits').textContent===`MP4 · MOV · MKV · AVI · WEBM / 파일당 ${state.config.max_file_bytes/1024/1024}MiB · 1회 합계 ${state.config.upload_max_bytes/1024/1024}MiB · 작업당 ${state.config.max_files}개`")
            checks.append('upload_limits_match_server_config')
            cdp.call('DOM.enable')
            document=cdp.call('DOM.getDocument')['root']['nodeId']
            file_node=cdp.call('DOM.querySelector',{'nodeId':document,'selector':'#files-input'})['nodeId']
            cdp.call('DOM.setFileInputFiles',{'nodeId':file_node,'files':[str(source)]})
            wait_for("state.batch?.state==='draft'&&state.batch.jobs.length===1&&!state.busy")
            assert cdp.evaluate("state.batch.jobs[0].state==='waiting'&&!document.getElementById('choose-folder').disabled")
            cdp.evaluate("document.getElementById('interval-select').value='custom';document.getElementById('interval-select').dispatchEvent(new Event('change'));document.getElementById('interval-custom').value='0';document.getElementById('interval-custom').dispatchEvent(new Event('input'))")
            assert cdp.evaluate("document.getElementById('start').disabled")
            cdp.evaluate("document.getElementById('interval-custom').value='7.5';document.getElementById('interval-custom').dispatchEvent(new Event('input'))")
            assert cdp.evaluate("intervalValue()===7.5&&!document.getElementById('start').disabled")
            folder=root/'folder-fixture';(folder/'nested').mkdir(parents=True)
            (folder/'video10.mp4').write_bytes(source.read_bytes());(folder/'nested/video2.mp4').write_bytes(source.read_bytes())
            cdp.evaluate("(async()=>{await openBatch('');return true})()")
            folder_node=cdp.call('DOM.querySelector',{'nodeId':document,'selector':'#folder-input'})['nodeId']
            cdp.call('DOM.setFileInputFiles',{'nodeId':folder_node,'files':[str(folder.resolve())]})
            wait_for("state.batch?.jobs.length===2&&!state.busy")
            assert cdp.evaluate("state.batch.jobs.map(j=>j.name).join(',')==='video2.mp4,video10.mp4'&&state.batch.jobs.every(j=>j.state==='waiting')")
            cdp.evaluate("(async()=>{await openBatch('');const bytes=await (await fetch('/api/videos/review-a/source')).arrayBuffer();const f=new File([bytes],'드롭.mp4',{type:'video/mp4'}),dt=new DataTransfer();dt.items.add(f);document.getElementById('drop-zone').dispatchEvent(new DragEvent('drop',{dataTransfer:dt,bubbles:true,cancelable:true}));return true})()")
            wait_for("state.batch?.jobs.length===1&&!state.busy")
            assert cdp.evaluate("state.batch.jobs[0].state==='waiting'")
            checks.append('audit_file_folder_nested_natural_sort_drop_upload_custom_interval_no_autostart')
            cdp.evaluate('(async()=>{await openBatch('+json.dumps(bid)+');return true})()')
            wait_for("document.getElementById('review-video').readyState>=2&&!document.getElementById('cc-toggle').disabled")
        if stage>=12:
            # A save made by another client must refresh the read-only result,
            # but it must never replace an unsaved local draft.
            current=store.result('review-a')
            first=current['segments'][0]
            store.save('review-a',current['job']['revision'],[{'id':first['id'],'text':'외부 저장 최신본'}])
            remote_revision=current['job']['revision']+1
            wait_for(f"state.result?.job.revision==={remote_revision}&&state.result.segments[0].saved_text==='외부 저장 최신본'")
            wait_for("document.getElementById('review-video').textTracks[0]?.cues?.[0]?.text==='외부 저장 최신본'")
            cdp.evaluate("document.getElementById('edit').click();const input=document.querySelector('#subtitle-body textarea');input.value='저장하지 않은 로컬 초안';input.dispatchEvent(new Event('input'))")
            current=store.result('review-a')
            first=current['segments'][0]
            store.save('review-a',current['job']['revision'],[{'id':first['id'],'text':'두 번째 외부 저장본'}])
            next_revision=current['job']['revision']+1
            wait_for(f"state.batch.jobs.find(j=>j.id==='review-a').revision==={next_revision}")
            time.sleep(1.2)
            assert cdp.evaluate("state.editing&&dirty()&&document.querySelector('#subtitle-body textarea').value==='저장하지 않은 로컬 초안'")
            assert cdp.evaluate(f"state.result.job.revision==={remote_revision}")
            cdp.evaluate("window.__confirm=window.confirm;window.confirm=()=>true;document.getElementById('cancel').click();window.confirm=window.__confirm")
            wait_for(f"!state.editing&&state.result?.job.revision==={next_revision}&&state.result.segments[0].saved_text==='두 번째 외부 저장본'")
            checks.append('stage12_sse_revision_refresh_and_local_draft_preserved')
        # Later acceptance checks are added only after the preceding gate passes.
        shot=cdp.call('Page.captureScreenshot',{'format':'png','captureBeyondViewport':False})
        (root/'review-desktop.png').write_bytes(base64.b64decode(shot['data']))
        assert not [e for e in cdp.events if e.get('method')=='Runtime.exceptionThrown']
        for path,digest in originals.items():assert hashlib.sha256(path.read_bytes()).hexdigest()==digest
        checks.append('no_runtime_errors_and_original_media_unchanged')
        (root/'report.json').write_text(json.dumps({'stage':stage,'checks':checks,'whisper_inference_run':False},indent=2),encoding='utf-8')
        print('VIDEO_REVIEW_PASS',json.dumps(checks),flush=True)
        print('REPORT',root/'report.json',flush=True)
    finally:
        if cdp:cdp.close()
        for process in [browser,server]:
            if process:
                process.terminate()
                try:process.wait(timeout=10)
                except subprocess.TimeoutExpired:process.kill()


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--stage',type=int,default=10,choices=range(3,13))
    run(parser.parse_args().stage)
