"""Review-only wrapping QA: isolated DB/CSV, no inference or media changes."""
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from backend.app.config import ROOT, Settings
from backend.app.main import create_app
from backend.app.store import Store
from scripts.cdp import CDP
from tests.browser_integration import wait_url

EXAMPLE='세 번째로 공공장소 에티켓을 지켜주세요. 슬리퍼, 타자마, 잠옷 차림으로 식당, 편의시설 등의 이용을 자제해 주시기 바랍니다.'
TEXTS=[EXAMPLE,'짧은 문장입니다.','첫 줄입니다.\n둘째 줄입니다.','가'*180]


def make_app():
    settings=Settings()
    if not settings.root.is_relative_to(ROOT/'test_runs'):
        raise RuntimeError('QA requires an isolated workspace')
    store=Store(settings.data/'workspace.sqlite3')
    fixture=ROOT/'test_runs/four-formats-20261013-142715/test-only.mp4'
    bid=store.register([dict(id='wrap-qa',name='wrap-qa.mp4',relative_path='wrap-qa.mp4',path=fixture,digest='fixture',duration=2)])
    store.start(bid,'small')
    store.complete('wrap-qa',[dict(start=i*.4,end=(i+1)*.4,text=text) for i,text in enumerate(TEXTS)])
    store.finish_batch(bid)
    return create_app(settings,model_factory=lambda _:None)


def run():
    folder=ROOT/'test_runs'/('subtitle-wrap-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
    folder.mkdir()
    (folder/'terms.csv').write_text('incorrect,correct\n타자마,파자마\n',encoding='utf-8-sig')
    env={**os.environ,'SUBTITLE_WORKSPACE_ROOT':str(folder),'SUBTITLE_TERM_DICTIONARY':str(folder/'terms.csv'),'PYTHONDONTWRITEBYTECODE':'1'}
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
    server=browser=cdp=None
    log=(folder/'server.log').open('wb')
    try:
        server=subprocess.Popen([sys.executable,'-B','-X','utf8','-m','tests.subtitle_wrap_browser','--serve'],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=flags)
        wait_url('http://127.0.0.1:8771/api/config')
        browser=subprocess.Popen(['C:/Program Files/Google/Chrome/Application/chrome.exe','--headless=new','--disable-gpu','--no-first-run','--disable-background-networking','--disable-component-update','--disable-sync','--remote-debugging-port=9254','--user-data-dir='+str(folder/'profile'),'about:blank'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
        tabs=wait_url('http://127.0.0.1:9254/json')
        cdp=CDP(next(t for t in tabs if t['type']=='page')['webSocketDebuggerUrl'])
        cdp.call('Page.enable');cdp.call('DOM.enable');cdp.call('CSS.enable')
        cdp.call('Page.navigate',{'url':'http://127.0.0.1:8771/'})
        def wait(expression):
            deadline=time.monotonic()+15
            while time.monotonic()<deadline:
                if cdp.evaluate(expression):return
                time.sleep(.1)
            raise AssertionError('Browser condition timeout: '+expression)
        wait("typeof state!=='undefined'&&state.result&&!state.loading&&!state.busy&&Boolean(document.querySelector('.segment-text'))")
        cdp.evaluate("document.fonts.ready")
        cdp.evaluate("window.beforeTexts=state.result.segments.map(s=>s.saved_text);window.beforeTimes=JSON.stringify(state.result.segments.map(s=>[s.start,s.end]));window.confirm=()=>true;window.downloadTexts=async()=>{const r={};for(const f of FORMATS)r[f]=await (await fetch('/api/videos/'+state.selected+'/download?format='+f)).text();return r;};")
        cdp.evaluate("(async()=>{window.beforeDownloads=await downloadTexts();})()")
        cdp.call('Emulation.setDeviceMetricsOverride',{'width':1920,'height':1080,'deviceScaleFactor':1,'mobile':False})
        sheet=cdp.call('CSS.createStyleSheet',{'frameId':cdp.call('Page.getFrameTree')['frameTree']['frame']['id']})['styleSheetId']
        cdp.call('CSS.setStyleSheetText',{'styleSheetId':sheet,'text':'#subtitle-body .segment-text{max-width:80ch !important;width:auto !important;word-break:normal !important;overflow-wrap:anywhere !important;}'})
        baseline=cdp.evaluate("(()=>{const e=document.querySelector('.segment-text');return {textWidth:e.getBoundingClientRect().width,parentWidth:e.parentElement.getBoundingClientRect().width,wordBreak:getComputedStyle(e).wordBreak}})()")
        cdp.call('CSS.setStyleSheetText',{'styleSheetId':sheet,'text':''})
        measurements=[]
        for width in (1920,1366,1024,768,390,360):
            cdp.call('Emulation.setDeviceMetricsOverride',{'width':width,'height':1080,'deviceScaleFactor':1,'mobile':False})
            for fmt in ('txt','srt','vtt','smi'):
                cdp.evaluate('setTab('+json.dumps(fmt)+')')
                m=cdp.evaluate("(()=>{const e=document.querySelector('.segment-text'),n=e.firstChild,t=e.textContent,p=e.parentElement,r=document.createRange(),k=t.lastIndexOf('바랍니다.');const tops=[];for(let i=0;i<5;i++){r.setStart(n,k+i);r.setEnd(n,k+i+1);tops.push(Math.round(r.getBoundingClientRect().top));}const short=document.querySelectorAll('.segment-text')[1],q=document.createRange();q.selectNodeContents(short);return {width:innerWidth,textWidth:e.getBoundingClientRect().width,parentWidth:p.clientWidth-parseFloat(getComputedStyle(p).paddingLeft)-parseFloat(getComputedStyle(p).paddingRight),wordIntact:new Set(tops).size===1,shortLines:q.getClientRects().length,noOverflow:[...document.querySelectorAll('.segment-text')].every(x=>x.scrollWidth<=x.clientWidth+1),textExact:[...document.querySelectorAll('.segment-text')].every((x,i)=>x.textContent===beforeTexts[i]),wordBreak:getComputedStyle(e).wordBreak};})()")
                assert m['wordIntact'] and m['shortLines']==1 and m['noOverflow'] and m['textExact'],m
                assert abs(m['textWidth']-m['parentWidth'])<1,m
                measurements.append({'format':fmt,**m})
        cdp.evaluate("$('edit').click()")
        wait("Boolean(document.querySelector('.review-backdrop')&&document.querySelector('.review-hint'))")
        assert cdp.evaluate("(()=>{const a=getComputedStyle(document.querySelector('textarea')),b=getComputedStyle(document.querySelector('.review-backdrop'));return a.wordBreak==='keep-all'&&a.wordBreak===b.wordBreak&&a.overflowWrap===b.overflowWrap;})()")
        cdp.evaluate("(()=>{let e=document.querySelector('textarea');e.value=beforeTexts[0]+'\\n검수 중 추가한 줄';e.dispatchEvent(new Event('input',{bubbles:true}));})()")
        for fmt in ('txt','srt','vtt','smi'):
            cdp.evaluate('setTab('+json.dumps(fmt)+')')
            assert cdp.evaluate("document.querySelector('textarea').value===beforeTexts[0]+'\\n검수 중 추가한 줄'")
        assert cdp.evaluate("(async()=>JSON.stringify(await downloadTexts())===JSON.stringify(beforeDownloads))()")
        cdp.evaluate("$('cancel').click()")
        assert cdp.evaluate("!dirty()&&state.result.segments.every((s,i)=>s.saved_text===beforeTexts[i])")
        cdp.evaluate("(()=>{$('edit').click();let e=document.querySelector('textarea');e.value=beforeTexts[0]+'\\n사용자가 저장한 줄';e.dispatchEvent(new Event('input',{bubbles:true}));})()")
        cdp.evaluate('save()');wait('state.result.job.revision===1&&!state.busy')
        assert cdp.evaluate("state.result.segments[0].saved_text===beforeTexts[0]+'\\n사용자가 저장한 줄'&&state.result.segments[0].original_text===beforeTexts[0]&&JSON.stringify(state.result.segments.map(s=>[s.start,s.end]))===beforeTimes")
        cdp.evaluate('showCompare()');assert cdp.evaluate("$('compare-dialog').open&&state.changed.length===1")
        cdp.evaluate("$('close-compare').click()")
        report={'old_css_simulation':baseline,'responsive':measurements,'checks':['all_four_tabs','live_resize_six_widths','whole_korean_word','short_sentence_one_line','long_unspaced_emergency_wrap','exact_source_text','explicit_newlines_preserved','editor_overlay_same_wrap','draft_not_downloaded','cancel','explicit_save_and_unchanged_original_times','original_compare'],'production_data_changed':False}
        (folder/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'folder':folder.name,'baseline':baseline,'widths':[1920,1366,1024,768,390,360],'measurements':len(measurements),'checks':report['checks']},ensure_ascii=True),flush=True)
    finally:
        if cdp:cdp.close()
        for process in (browser,server):
            if process and process.poll() is None:process.terminate();process.wait(timeout=15)
        log.close()


if __name__=='__main__':
    if '--serve' in sys.argv:
        import uvicorn
        uvicorn.run(make_app(),host='127.0.0.1',port=8771,access_log=False)
    else:run()
