"""Real Chrome, synthetic 16-second video and isolated DB/CSV; no ASR."""
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from backend.app.config import ROOT, Settings
from backend.app.store import Store
from scripts.cdp import CDP
from tests.browser_integration import wait_url


def make_app():
    from backend.app.main import create_app
    settings=Settings()
    if not settings.root.is_relative_to(ROOT/'test_runs'):raise RuntimeError('Isolation required')
    video=settings.root/'only-test.mp4'
    subprocess.run([settings.ffmpeg(),'-v','error','-nostdin','-n','-f','lavfi','-i',
        'color=c=white:s=160x90:r=2:d=16','-c:v','libx264','-pix_fmt','yuv420p',str(video)],check=True,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    store=Store(settings.data/'workspace.sqlite3')
    bid=store.register([dict(id=key,name=key+'.mp4',relative_path=key+'.mp4',path=video,duration=16,digest='fixture') for key in ('gap','other','quality','overlap')])
    store.start(bid,'small')
    for key in ('gap','other'):
        store.complete(key,[dict(start=0,end=2,text='타자마 첫 문구'),dict(start=12,end=14,text='둘째 문구입니다.')])
    store.complete('quality',[dict(start=0,end=.8,text='타자마 첫 문구'),dict(start=1,end=10,text='긴 자막에서 구간 편집 검토가 필요합니다.')])
    store.complete('overlap',[dict(start=0,end=2,text='앞 자막'),dict(start=4,end=6,text='수정할 자막'),dict(start=8,end=10,text='뒤 자막')])
    store.finish_batch(bid)
    return create_app(settings,model_factory=lambda _:None)


def run(overlap_only=False):
    folder=ROOT/'test_runs'/('segment-editor-'+datetime.now().strftime('%Y%m%d-%H%M%S'));folder.mkdir()
    (folder/'terms.csv').write_text('incorrect,correct\n타자마,파자마\n',encoding='utf-8-sig')
    env={**os.environ,'SUBTITLE_WORKSPACE_ROOT':str(folder),'SUBTITLE_TERM_DICTIONARY':str(folder/'terms.csv'),'PYTHONDONTWRITEBYTECODE':'1'}
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0);server=browser=cdp=None;checks=[]
    log=(folder/'server.log').open('wb');chrome=(folder/'chrome.log').open('wb')
    def wait(expression):
        deadline=time.monotonic()+12
        while time.monotonic()<deadline:
            if cdp.evaluate('Boolean('+expression+')'):return
            time.sleep(.1)
        print(json.dumps({'timeout':expression,'ui':cdp.evaluate("({toast:$('toast').textContent,notice:document.getElementById('korean-review-notice')?.textContent,editing:state.editing,body:$('subtitle-body').textContent.slice(0,500)})"),'errors':[e for e in cdp.events if e.get('method')=='Runtime.exceptionThrown']},ensure_ascii=True))
        raise AssertionError('Timeout: '+expression)
    def check(name,expression):
        assert cdp.evaluate(expression),name
        checks.append(name)
    def seek(t):
        cdp.evaluate(f"$('review-video').currentTime={t}")
        wait(f"!$('review-video').seeking&&Math.abs($('review-video').currentTime-{t})<.1")
    try:
        server=subprocess.Popen([sys.executable,'-B','-X','utf8','-m','tests.segment_editor_browser','--serve'],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=flags)
        wait_url('http://127.0.0.1:8778/api/config',seconds=10)
        browser=subprocess.Popen(['C:/Program Files/Google/Chrome/Application/chrome.exe','--headless=new',
            '--disable-gpu','--no-first-run','--disable-background-networking','--disable-component-update','--disable-sync',
            '--autoplay-policy=no-user-gesture-required','--remote-debugging-port=9264','--user-data-dir='+str(folder/'profile'),'about:blank'],stdout=chrome,stderr=chrome,creationflags=flags)
        tabs=wait_url('http://127.0.0.1:9264/json',seconds=8);cdp=CDP(next(t for t in tabs if t['type']=='page')['webSocketDebuggerUrl'])
        cdp.call('Runtime.enable');cdp.call('Page.enable');cdp.call('Page.navigate',{'url':'http://127.0.0.1:8778/'})
        wait("typeof state!=='undefined'&&state.selected==='gap'&&state.result&&!state.busy&&$('review-video').readyState>=2&&!$('cc-toggle').disabled")
        cdp.evaluate('window.confirm=()=>true;window.ids=state.result.segments.map(s=>s.id);')
        if overlap_only:
            cdp.evaluate("selectJob('overlap')")
            wait("state.selected==='overlap'&&!state.loading&&state.result?.job.id==='overlap'")
            cdp.evaluate("$('edit').click();window.overlapBefore=JSON.stringify(SegmentEditor.serialize());SegmentEditor.timeEdit(state.result.segments[1].id)")
            def set_times(start,end):
                cdp.evaluate("(()=>{const d=document.querySelector('dialog[open]'),f=d.querySelectorAll('input');f[0].value="+json.dumps(start)+";f[1].value="+json.dumps(end)+";f[0].dispatchEvent(new Event('input',{bubbles:true}));[...d.querySelectorAll('button')].find(b=>b.textContent==='시간 수정 미리보기').click();})()")
            set_times('00:00:01.500','00:00:06.000')
            check('previous_overlap_detail',"(()=>{const d=document.querySelector('dialog[open]'),t=d.querySelector('[role=alert]').textContent;return t.includes('001번')&&t.includes('002번')&&t.includes('00:00:01.500 ~ 00:00:02.000')&&t.includes('0.500초')&&!d.querySelector('.edit-preview button');})()")
            set_times('00:00:04.000','00:00:09.000')
            check('next_overlap_detail',"(()=>{const d=document.querySelector('dialog[open]'),t=d.querySelector('[role=alert]').textContent;return t.includes('002번')&&t.includes('003번')&&t.includes('00:00:08.000 ~ 00:00:09.000')&&t.includes('1.000초')&&!d.querySelector('.edit-preview button');})()")
            set_times('00:00:01.000','00:00:09.000')
            check('both_neighbors_reported',"(()=>{const t=document.querySelector('dialog[open] [role=alert]').textContent;return t.includes('001번')&&t.includes('002번')&&t.includes('003번');})()")
            check('blocked_draft_unchanged',"JSON.stringify(SegmentEditor.serialize())===overlapBefore&&!dirty()&&state.result.job.revision===0")
            set_times('00:00:02.000','00:00:08.000')
            check('touching_boundaries_allowed',"!!document.querySelector('dialog[open] .edit-preview button')")
            cdp.evaluate("const f=document.querySelector('dialog[open] input');f.value='00:00:01.000';f.dispatchEvent(new Event('input',{bubbles:true}));")
            check('changed_input_invalidates_old_preview',"!document.querySelector('dialog[open] .edit-preview')&&!dirty()")
            set_times('00:00:02.000','00:00:08.000')
            cdp.evaluate("document.querySelector('dialog[open] .edit-field button').click()")
            check('current_video_time_invalidates_old_preview',"!document.querySelector('dialog[open] .edit-preview')&&!dirty()")
            print(json.dumps({'folder':str(folder),'checks':checks},ensure_ascii=True))
            return
        check('read_only_no_actions',"!document.querySelector('.segment-action')&&!document.querySelector('[data-review-tool=quality]')&&!document.querySelector('[data-review-tool=split]')&&!!document.querySelector('[data-review-tool=text]')")
        check('cc_off_action',"$('cc-toggle').textContent==='자막 켜기'")
        cdp.evaluate("$('cc-toggle').click()")
        check('cc_on_action',"$('cc-toggle').textContent==='자막 끄기'&&$('review-video').textTracks[0].mode==='showing'")
        for t,expected in [(1,1),(2.05,0),(6,0),(11.9,0),(12.05,1),(14.05,0)]:
            seek(t)
            wait(f"Array.from($('review-video').textTracks).filter(t=>t.mode==='showing').every(t=>t.activeCues.length==={expected})")
            check('gap_'+str(t),f"document.querySelectorAll('.active-caption').length==={expected}&&Array.from($('review-video').textTracks).filter(t=>t.mode==='showing').every(t=>t.activeCues.length==={expected})")
        cdp.evaluate("$('review-video').playbackRate=2;$('review-video').pause();$('cc-toggle').click()")
        check('cc_off_again',"$('cc-toggle').textContent==='자막 켜기'&&$('review-video').textTracks[0].mode==='hidden'")
        seek(6);check('gap_paused_rate2',"!document.querySelector('.active-caption')&&$('review-video').paused")
        seek(2);check('row_end_is_exclusive',"!document.querySelector('.active-caption')")
        cdp.evaluate("$('cc-toggle').click();$('review-video').currentTime=11.7;void $('review-video').play()")
        wait("$('review-video').currentTime>12.1")
        cdp.evaluate("$('review-video').pause()")
        check('rate2_playback_enters_next_cue',"$('review-video').playbackRate===2&&document.querySelectorAll('.active-caption').length===1&&Array.from($('review-video').textTracks).some(t=>t.mode==='showing'&&t.activeCues.length===1)")
        cdp.evaluate("$('edit').click()")
        wait("document.querySelector('.review-hint')")
        check('inline_gap_and_dictionary',"!!document.querySelector('.segment-gap')&&!!document.querySelector('.segment-actions')&&!!document.querySelector('.review-hint')")
        check('svg_local',"[...document.querySelectorAll('.segment-action use')].every(e=>e.getAttribute('href').startsWith('#i-edit-'))")
        cdp.evaluate('SegmentEditor.merge(ids[0],1)')
        check('merge_preview_only',"document.querySelector('dialog[open] .edit-preview')&&!dirty()&&state.result.segments.length===2")
        cdp.evaluate("document.querySelector('dialog[open] .edit-preview button').click()")
        check('merge_draft',"dirty()&&state.result.segments.length===1&&state.result.segments[0].end===14")
        cdp.evaluate('SegmentEditor.undo()')
        check('merge_undo',"!dirty()&&state.result.segments.length===2")
        cdp.evaluate("SegmentEditor.merge(ids[1],-1);document.querySelector('dialog[open] .edit-preview button').click();save()")
        wait("!state.busy&&!state.editing&&state.result.job.revision===1")
        check('merge_saved_all_formats',"(async()=>{for(const f of FORMATS){const r=await fetch('/api/videos/gap/download?format='+f),t=await r.text();if(!r.ok||!t.includes('타자마 첫 문구 둘째 문구입니다.'))return false;}return true;})()")
        check('original_preserved',"state.result.original_segments.length===2&&state.result.recognition_original.length===2")
        cdp.evaluate("$('edit').click()")
        wait("Boolean(document.querySelector('.review-hint'))")
        cdp.evaluate("document.querySelector('.review-hint').click()")
        check('dictionary_click_on_new_structure_id',"dirty()&&document.querySelector('textarea').value.startsWith('파자마')")
        cdp.evaluate("$('cancel').click()")
        check('dictionary_cancel_on_structure',"!dirty()&&state.result.segments[0].saved_text.startsWith('타자마')")
        cdp.evaluate("showCompare()")
        check('structure_compare',"$('diff-body').textContent.includes('타자마')&&$('diff-basis').textContent.includes('전체')")
        cdp.evaluate("$('compare-dialog').close();$('edit').click();SegmentEditor.split(state.result.segments[0].id)")
        cdp.evaluate("(()=>{const d=document.querySelector('dialog[open]'),t=d.querySelector('textarea');t.setSelectionRange(8,8);t.dispatchEvent(new Event('select'));d.querySelector('input').value='00:00:06.000';[...d.querySelectorAll('button')].find(b=>b.textContent==='분할 미리보기').click();})()")
        check('split_preview',"!!document.querySelector('dialog[open] .edit-preview button')")
        cdp.evaluate("document.querySelector('dialog[open] .edit-preview button').click()")
        check('split_preserves_text',"state.result.segments.length===2&&state.result.segments.map(s=>s.saved_text).join('')==='타자마 첫 문구 둘째 문구입니다.'&&state.result.segments[0].end===6")
        cdp.evaluate("$('cancel').click()")
        check('cancel_structure',"!state.editing&&state.result.segments.length===1&&state.result.job.revision===1")
        # Return to the unmodified fixture for add/time operations.
        cdp.evaluate("selectJob('other')")
        wait("state.selected==='other'&&!state.loading&&state.result?.job.id==='other'")
        cdp.evaluate("$('edit').click();SegmentEditor.add(2,12)")
        cdp.evaluate("document.querySelector('dialog[open] .edit-field button').click()")
        check('current_video_time_input',"document.querySelector('dialog[open] input').value===timecode($('review-video').currentTime).replace(',','.')")
        cdp.evaluate("(()=>{const d=document.querySelector('dialog[open]');d.querySelector('textarea').value='사용자 추가';d.querySelectorAll('input')[0].value='00:00:04.000';d.querySelectorAll('input')[1].value='00:00:05.000';[...d.querySelectorAll('button')].find(b=>b.textContent==='추가 미리보기').click();d.querySelector('.edit-preview button').click();})()")
        check('manual_add_sorted',"state.result.segments.length===3&&state.result.segments[1].start===4&&state.result.segments[1].source_ids.length===0")
        cdp.evaluate('SegmentEditor.timeEdit(state.result.segments[1].id)')
        cdp.evaluate("(()=>{const d=document.querySelector('dialog[open]');d.querySelectorAll('input')[1].value='00:00:06.000';[...d.querySelectorAll('button')].find(b=>b.textContent==='시간 수정 미리보기').click();d.querySelector('.edit-preview button').click();})()")
        check('time_draft',"state.result.segments[1].end===6")
        cdp.evaluate('save()');wait("!state.busy&&!state.editing&&state.result.job.revision===1")
        check('added_saved',"state.result.segments.length===3&&state.result.segments[1].saved_text==='사용자 추가'")
        cdp.evaluate("$('edit').click();SegmentEditor.split(state.result.segments[1].id)")
        cdp.evaluate("(()=>{const d=document.querySelector('dialog[open]'),t=d.querySelector('textarea');t.setSelectionRange(3,3);t.dispatchEvent(new Event('select'));d.querySelector('input').value='00:00:05.000';[...d.querySelectorAll('button')].find(b=>b.textContent==='분할 미리보기').click();d.querySelector('.edit-preview button').click();save();})()")
        wait("!state.busy&&!state.editing&&state.result.job.revision===2")
        check('split_saved',"state.result.segments.length===4&&state.result.segments[1].end===5&&state.result.segments[2].start===5")
        check('structure_dictionary_not_learned',"(async()=>{const r=await api('/api/videos/other/dictionary-candidates',{method:'POST',body:JSON.stringify({revision:2,excluded_pairs:[]})});return r.candidates.length===0;})()")
        cdp.evaluate("$('edit').click();window.originalFetch=window.fetch;window.fetch=(url,opt)=>String(url).endsWith('/subtitles')&&opt?.method==='PUT'?new Promise(resolve=>{window.releaseSave=()=>resolve(originalFetch(url,opt));}):originalFetch(url,opt);const e=document.querySelector('textarea');e.value+=' 첫수정';e.dispatchEvent(new Event('input',{bubbles:true}));void save();")
        wait("state.busy&&typeof releaseSave==='function'")
        cdp.evaluate("(()=>{const e=document.querySelector('textarea');e.value+=' 추가입력';e.dispatchEvent(new Event('input',{bubbles:true}));releaseSave();})()")
        wait('!state.busy')
        check('delayed_structure_save_keeps_new_input',"state.editing&&dirty()&&document.querySelector('textarea').value.endsWith('추가입력')&&state.result.job.revision===3")
        cdp.evaluate("window.fetch=originalFetch;window.fetch=(url,opt)=>String(url).endsWith('/subtitles')&&opt?.method==='PUT'?Promise.reject(new Error('QA failure')):originalFetch(url,opt);void save();")
        wait('!state.busy')
        check('save_failure_keeps_draft',"dirty()&&document.querySelector('textarea').value.endsWith('추가입력')")
        cdp.evaluate("window.fetch=originalFetch;document.querySelector('textarea').dispatchEvent(new CompositionEvent('compositionstart'));void save();")
        check('ime_save_guard',"!state.busy&&dirty()&&document.querySelector('textarea').dataset.composing==='true'")
        cdp.evaluate("document.querySelector('textarea').dispatchEvent(new CompositionEvent('compositionend'));$('cancel').click()")
        check('cancel_to_latest_saved',"!dirty()&&!state.editing&&state.result.segments[0].saved_text.endsWith('첫수정')&&!state.result.segments[0].saved_text.endsWith('추가입력')")
        cdp.evaluate("(()=>{$('edit').click();const e=document.querySelector('textarea');e.value+=' 초안';e.dispatchEvent(new Event('input',{bubbles:true}));})()")
        cdp.evaluate("(async()=>{await api('/api/videos/other/subtitles',{method:'PUT',body:JSON.stringify({revision:state.result.job.revision,changes:[]})});await save();})()")
        check('revision_conflict_keeps_draft',"dirty()&&state.editing&&document.querySelector('textarea').value.endsWith('초안')")
        cdp.evaluate("document.querySelector('[data-review-tool=text]').click()")
        wait("$('review-tool-popover').matches(':popover-open')")
        check('txt_tool_retained',"$('file-preview-content').tagName==='PRE'")
        cdp.evaluate('ReviewTools.close()')
        cdp.evaluate("$('cancel').click();selectJob('quality')")
        wait("state.selected==='quality'&&!state.loading&&state.result?.job.id==='quality'")
        wait("!$('cc-toggle').disabled")
        check('cc_after_video_switch',"$('cc-toggle').textContent==='자막 끄기'&&Array.from($('review-video').textTracks).some(t=>t.mode==='showing')")
        cdp.evaluate("$('edit').click()")
        wait("Boolean(document.querySelector('.review-hint'))")
        check('red_purple_orange_order',"(()=>{const e=document.querySelector('.review-editor'),a=e.querySelector('.segment-actions'),w=a.querySelector('.segment-warning'),h=e.querySelector('.review-hints');return !w.hidden&&!!a.querySelector('.segment-suggested button')&&Boolean(a.compareDocumentPosition(h)&Node.DOCUMENT_POSITION_FOLLOWING);})()")
        check('invalid_first_merge',"(()=>{try{SegmentEditor.merge(state.result.segments[0].id,-1);return false;}catch{return !dirty();}})()")
        cdp.evaluate('SegmentEditor.split(state.result.segments[1].id)')
        cdp.evaluate("(()=>{const d=document.querySelector('dialog[open]'),t=d.querySelector('textarea');t.setSelectionRange(3,3);t.dispatchEvent(new Event('select'));d.querySelector('input').value='00:00:00.000';[...d.querySelectorAll('button')].find(b=>b.textContent==='분할 미리보기').click();})()")
        check('invalid_split_rejected',"!dirty()&&!document.querySelector('dialog[open] .edit-preview button')")
        cdp.evaluate("document.querySelector('dialog[open]').close();SegmentEditor.merge(state.result.segments[0].id,1);state.draft.set(state.result.segments[0].id,'미리보기 이후 변경');document.querySelector('dialog[open] .edit-preview button').click()")
        check('stale_preview_rejected',"state.result.segments.length===2&&document.querySelector('dialog[open]')!==null")
        cdp.evaluate("document.querySelector('dialog[open]').close();$('cancel').click();$('edit').click()")
        from tests.quality_browser import ANALYZER_CASES
        analysis=cdp.evaluate(ANALYZER_CASES)
        check('quality_analyzer_28_cases',str(len(analysis['cases']))+'===28')
        check('structured_mp4_short_render',"(async()=>{const r=await api('/api/videos/gap/render',{method:'POST',body:JSON.stringify({revision:1})});for(let i=0;i<150;i++){const job=await api('/api/renders/'+r.id);if(job.state==='failed')throw new Error(job.error);if(job.state==='completed'){const file=await fetch('/api/renders/'+r.id+'/download');return file.ok&&Number(file.headers.get('content-length'))>0;}await new Promise(resolve=>setTimeout(resolve,100));}return false;})()")
        cdp.call('Emulation.setDeviceMetricsOverride',{'width':1440,'height':1000,'deviceScaleFactor':1,'mobile':False})
        cdp.evaluate("if(!$('player-content').hidden)$('player-toggle').click();$('subtitle-body').scrollTop=0;")
        import base64
        (folder/'editor.png').write_bytes(base64.b64decode(cdp.call('Page.captureScreenshot',{'format':'png'})['data']))
        for width in (1920,1366,1024,768,390):
            cdp.call('Emulation.setDeviceMetricsOverride',{'width':width,'height':900,'deviceScaleFactor':1,'mobile':False})
            check('width_'+str(width),"document.documentElement.scrollWidth<=innerWidth+1")
        print(json.dumps({'folder':str(folder),'checks':checks,'analysis':analysis},ensure_ascii=True))
    finally:
        (folder/'report.json').write_text(json.dumps({'checks':checks,'count':len(checks),'analysis':locals().get('analysis')},ensure_ascii=False,indent=2),encoding='utf-8')
        if cdp:cdp.close()
        for process in (browser,server):
            if process and process.poll() is None:process.terminate();process.wait(timeout=10)
        log.close();chrome.close()


if __name__=='__main__':
    if '--serve' in sys.argv:
        import uvicorn
        uvicorn.run(make_app(),host='127.0.0.1',port=8778,access_log=False)
    else:run('--overlap' in sys.argv)
