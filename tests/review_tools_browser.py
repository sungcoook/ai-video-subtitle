"""Isolated review-tools presentation QA; never runs Whisper."""
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from backend.app.config import ROOT
from tests.quality_browser import make_app,ANALYZER_CASES
from tests.browser_integration import wait_url
from scripts.cdp import CDP


def run(baseline=False):
    folder=ROOT/'test_runs'/('review-tools-'+datetime.now().strftime('%Y%m%d-%H%M%S'));folder.mkdir()
    (folder/'terms.csv').write_text('incorrect,correct\n',encoding='utf-8-sig')
    env={**os.environ,'SUBTITLE_WORKSPACE_ROOT':str(folder),'SUBTITLE_TERM_DICTIONARY':str(folder/'terms.csv'),'PYTHONDONTWRITEBYTECODE':'1'}
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0);server=browser=cdp=None
    log=(folder/'server.log').open('wb');chrome=(folder/'chrome.log').open('wb')
    try:
        server=subprocess.Popen([sys.executable,'-B','-X','utf8','-m','tests.review_tools_browser','--serve'],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=flags)
        wait_url('http://127.0.0.1:8776/api/config',seconds=10)
        browser=subprocess.Popen(['C:/Program Files/Google/Chrome/Application/chrome.exe','--headless=new','--disable-gpu','--no-first-run',
            '--disable-background-networking','--disable-component-update','--disable-sync','--remote-debugging-port=9262',
            '--user-data-dir='+str(folder/'profile'),'about:blank'],stdout=chrome,stderr=chrome,creationflags=flags)
        tabs=wait_url('http://127.0.0.1:9262/json',seconds=8);cdp=CDP(next(t for t in tabs if t['type']=='page')['webSocketDebuggerUrl'])
        cdp.call('Page.enable');cdp.call('Page.navigate',{'url':'http://127.0.0.1:8776/'})
        def wait(expression):
            until=time.monotonic()+10
            while time.monotonic()<until:
                if cdp.evaluate(expression):return
                time.sleep(.05)
            raise AssertionError('Timeout: '+expression)
        wait("typeof state!=='undefined'&&state.result&&!state.loading&&!state.busy")
        cdp.call('Emulation.setDeviceMetricsOverride',{'width':1366,'height':1000,'deviceScaleFactor':1,'mobile':False})
        cdp.evaluate("selectJob('many')")
        cdp.evaluate("state.result.job.segmentation_mode='adaptive';state.result.segmentation_report={decisions:Array.from({length:100},(_,i)=>({source_indices:[i],action:'keep',reason:'reliable_word_times_unavailable'}))};renderResult();window.confirm=()=>true;")
        metrics=cdp.evaluate("(()=>{const body=$('subtitle-body'),row=body.querySelector('.segment'),r=body.getBoundingClientRect();return {firstRowOffset:row.getBoundingClientRect().top-r.top,bodyHeight:body.clientHeight,details:body.querySelectorAll(':scope > details').length};})()")
        report={'baseline':baseline,'metrics':metrics}
        if not baseline:
            report.update(verify(cdp,wait))
        (folder/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'folder':str(folder),**report},ensure_ascii=True))
    finally:
        if cdp:cdp.close()
        for process in (browser,server):
            if process and process.poll() is None:process.terminate();process.wait(timeout=10)
        log.close();chrome.close()


def verify(cdp,wait):
    checks=[];sizes=[]
    analyzer=cdp.evaluate(ANALYZER_CASES)
    def check(name,expression):
        assert cdp.evaluate(expression),name
        checks.append(name)
    check('starts_with_captions',"!$('review-tool-popover').matches(':popover-open')&&$('subtitle-body').firstElementChild.classList.contains('segment')&&!$('subtitle-body').querySelector('details')")
    cdp.evaluate("window.analyzeCalls=0;window.originalAnalyze=SubtitleQuality.analyze;SubtitleQuality.analyze=(...a)=>{analyzeCalls++;return originalAnalyze(...a);};window.rowRef=document.querySelector('.segment');window.openTool=type=>document.querySelector('[data-review-tool='+type+']').click();window.scrollBefore=$('subtitle-body').scrollTop=400;window.heightBefore=$('subtitle-body').clientHeight;")
    for kind in ('quality','text','split'):
        cdp.evaluate('openTool('+json.dumps(kind)+')')
        check('open_'+kind,"$('review-tool-popover').matches(':popover-open')&&document.querySelectorAll('[data-review-tool][aria-expanded=true]').length===1&&document.querySelector('[data-review-tool="+kind+"]').getAttribute('aria-expanded')==='true'")
        check('pane_'+kind,"[...document.querySelectorAll('.review-tool-pane')].filter(e=>!e.hidden).length===1&&document.querySelector('[data-tool-pane="+kind+"]').hidden===false")
        check('no_layout_shift_'+kind,"$('subtitle-body').scrollTop===scrollBefore&&$('subtitle-body').clientHeight===heightBefore&&document.querySelector('.segment')===rowRef")
    cdp.evaluate("openTool('split')")
    check('same_button_closes',"!$('review-tool-popover').matches(':popover-open')")
    cdp.evaluate("openTool('split');$('review-tool-content').scrollTop=250")
    check('split_internal_scroll',"$('review-tool-content').scrollTop>0&&$('subtitle-body').scrollTop===scrollBefore")
    cdp.evaluate('ReviewTools.close()')
    cdp.evaluate("openTool('quality');$('review-tool-close').click()")
    check('x_closes_and_focus_returns',"!$('review-tool-popover').matches(':popover-open')&&document.activeElement.dataset.reviewTool==='quality'")
    cdp.evaluate("openTool('quality');document.body.click()")
    check('outside_closes',"!$('review-tool-popover').matches(':popover-open')")
    cdp.evaluate("openTool('quality')")
    cdp.call('Input.dispatchKeyEvent',{'type':'keyDown','key':'Escape','code':'Escape','windowsVirtualKeyCode':27})
    cdp.call('Input.dispatchKeyEvent',{'type':'keyUp','key':'Escape','code':'Escape','windowsVirtualKeyCode':27})
    check('escape_closes',"!$('review-tool-popover').matches(':popover-open')")
    check('escape_focus_returns',"document.activeElement.dataset.reviewTool==='quality'")
    cdp.evaluate("document.querySelector('[data-review-tool=quality]').focus({preventScroll:true})")
    cdp.call('Input.dispatchKeyEvent',{'type':'keyDown','key':'Enter','code':'Enter','windowsVirtualKeyCode':13,'text':'\r','unmodifiedText':'\r'})
    cdp.call('Input.dispatchKeyEvent',{'type':'keyUp','key':'Enter','code':'Enter','windowsVirtualKeyCode':13})
    check('keyboard_trigger_opens',"$('review-tool-popover').matches(':popover-open')")
    cdp.evaluate('ReviewTools.close()')
    cdp.evaluate("openTool('quality');$('review-tool-content').scrollTop=300")
    check('internal_scroll_isolated',"$('review-tool-content').scrollTop>0&&$('subtitle-body').scrollTop===scrollBefore&&analyzeCalls===0")
    cdp.evaluate("$('review-tool-close').click();openTool('text')")
    wait("$('file-preview-content').textContent.includes('확인')")
    cdp.evaluate("$('review-tool-content').scrollTop=250")
    check('txt_internal_scroll',"$('review-tool-content').scrollTop>0&&$('subtitle-body').scrollTop===scrollBefore")
    check('txt_plain_selectable',"!$('file-preview-content').textContent.startsWith('WEBVTT')&&getComputedStyle($('file-preview-content')).userSelect==='text'")
    for fmt in ('txt','srt','vtt','smi'):
        cdp.evaluate('setTab('+json.dumps(fmt)+');ReviewTools.close();openTool("text")')
        wait("$('file-preview-content').textContent.includes('확인')")
        check('txt_independent_'+fmt,"!$('file-preview-content').textContent.includes('-->')&&!$('file-preview-content').textContent.startsWith('WEBVTT')")
    check('tools_do_not_reanalyze','analyzeCalls===0')
    cdp.evaluate("ReviewTools.close();selectJob('main')")
    wait("state.selected==='main'&&!state.loading")
    check('job_change_closes',"!$('review-tool-popover').matches(':popover-open')&&$('file-preview-content').textContent===''")
    cdp.evaluate("openTool('split')")
    check('no_split_data_message',"$('tool-split-content').textContent.includes('분할 판단 내역이 없습니다')")
    cdp.evaluate("ReviewTools.close();openTool('quality');$('quality-filter').value='gap';$('quality-filter').dispatchEvent(new Event('change'))")
    wait("$('review-video').readyState>=1&&!$('review-video').error")
    cdp.evaluate("document.querySelector('.quality-item').click()")
    wait("Math.abs($('review-video').currentTime-8.5)<.8")
    cdp.evaluate("$('review-video').pause()")
    check('quality_select_closes_and_jumps',"!$('review-tool-popover').matches(':popover-open')&&document.querySelector('.quality-target')?.dataset.segment===state.result.segments[1].id")
    cdp.evaluate("$('edit').click();let e=document.querySelectorAll('textarea')[2];e.value='저장할 초안';e.dispatchEvent(new Event('input',{bubbles:true}));openTool('text')")
    wait("$('file-preview-content').textContent.includes('저장할 초안')")
    check('draft_preview_is_labeled',"$('file-preview-status').textContent.includes('미저장')")
    cdp.evaluate("ReviewTools.close();$('cancel').click()")
    check('cancel_preserved','!dirty()&&!state.editing')
    cdp.evaluate("(()=>{$('edit').click();const e=document.querySelectorAll('textarea')[2];e.value='저장한 문장';e.dispatchEvent(new Event('input',{bubbles:true}));return save();})()")
    check('save_preserved',"!dirty()&&!state.editing&&state.result.segments[2].saved_text==='저장한 문장'")
    check('four_downloads',"(async()=>{for(const fmt of FORMATS){const r=await fetch('/api/videos/main/download?format='+fmt);if(!r.ok||!(await r.text()).includes('저장한 문장'))return false;}return true;})()")
    for width,height in ((1920,1080),(1440,900),(1366,768),(1024,768),(768,768),(390,844)):
        cdp.call('Emulation.setDeviceMetricsOverride',{'width':width,'height':height,'deviceScaleFactor':1,'mobile':False})
        cdp.evaluate("ReviewTools.close();openTool('quality')")
        measure=cdp.evaluate("(()=>{const r=$('review-tool-popover').getBoundingClientRect(),a=document.querySelector('.tabs').getBoundingClientRect(),b=document.querySelector('.review-tools').getBoundingClientRect();return{width:innerWidth,height:innerHeight,left:r.left,right:r.right,top:r.top,bottom:r.bottom,sameRow:Math.abs(a.top-b.top)<50};})()")
        sizes.append(measure)
        check('viewport_'+str(width),"(()=>{const r=$('review-tool-popover').getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&r.top>=0&&r.bottom<=innerHeight&&document.documentElement.scrollWidth<=innerWidth+1;})()")
        if width>=1024:check('desktop_one_row_'+str(width),"(()=>{const a=document.querySelector('.tabs').getBoundingClientRect(),b=document.querySelector('.review-tools').getBoundingClientRect();return Math.abs((a.top+a.bottom)/2-(b.top+b.bottom)/2)<8;})()")
    return {'checks':checks,'analyzer_cases':len(analyzer['cases']),'sizes':sizes,'production_data_changed':False}


if __name__=='__main__':
    if '--serve' in sys.argv:
        import uvicorn
        uvicorn.run(make_app(),host='127.0.0.1',port=8776,access_log=False)
    else:run('--baseline' in sys.argv)
