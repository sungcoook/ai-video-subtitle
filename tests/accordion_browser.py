"""Presentation-only accordion alignment/scroll checks with isolated QA data."""
import json
import os
import subprocess
import sys
import time
from datetime import datetime

from backend.app.config import ROOT
from scripts.cdp import CDP
from tests.browser_integration import wait_url
from tests.quality_browser import make_app


def run(baseline=False):
    folder=ROOT/'test_runs'/('accordion-'+datetime.now().strftime('%Y%m%d-%H%M%S'));folder.mkdir()
    (folder/'terms.csv').write_text('incorrect,correct\n',encoding='utf-8-sig')
    env={**os.environ,'SUBTITLE_WORKSPACE_ROOT':str(folder),'SUBTITLE_TERM_DICTIONARY':str(folder/'terms.csv'),'PYTHONDONTWRITEBYTECODE':'1'}
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0);server=browser=cdp=None;checks=[];measurements=[]
    log=(folder/'server.log').open('wb');chrome=(folder/'chrome.log').open('wb')
    try:
        server=subprocess.Popen([sys.executable,'-B','-X','utf8','-m','tests.accordion_browser','--serve'],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=flags)
        wait_url('http://127.0.0.1:8775/api/config',seconds=10)
        browser=subprocess.Popen(['C:/Program Files/Google/Chrome/Application/chrome.exe','--headless=new','--disable-gpu','--no-first-run',
            '--disable-background-networking','--disable-component-update','--disable-sync','--remote-debugging-port=9260',
            '--user-data-dir='+str(folder/'profile'),'about:blank'],stdout=chrome,stderr=chrome,creationflags=flags)
        tabs=wait_url('http://127.0.0.1:9260/json',seconds=8);cdp=CDP(next(t for t in tabs if t['type']=='page')['webSocketDebuggerUrl'])
        cdp.call('Page.enable');cdp.call('Page.navigate',{'url':'http://127.0.0.1:8775/'})
        def wait(expression):
            until=time.monotonic()+10
            while time.monotonic()<until:
                if cdp.evaluate(expression):return
                time.sleep(.05)
            raise AssertionError('Timeout: '+expression)
        def check(name,value):
            if not baseline:assert value,name
            checks.append({'name':name,'passed':bool(value)})
        wait("typeof state!=='undefined'&&state.result&&!state.loading&&!state.busy")
        cdp.evaluate("selectJob('many')")
        cdp.evaluate("state.result.job.segmentation_mode='adaptive';state.result.segmentation_report={decisions:[]};renderResult();window.confirm=()=>true;")
        for width,height in ((1920,1080),(1366,900),(1024,768),(768,768),(390,844)):
            cdp.call('Emulation.setDeviceMetricsOverride',{'width':width,'height':height,'deviceScaleFactor':1,'mobile':False})
            cdp.evaluate("$('subtitle-body').scrollTop=0;for(const e of $('subtitle-body').querySelectorAll('details'))e.open=false;")
            m=cdp.evaluate("[...$('subtitle-body').querySelectorAll(':scope > details')].map(e=>{const r=e.getBoundingClientRect(),h=e.querySelector('summary'),b=h.getBoundingClientRect(),s=getComputedStyle(e),t=getComputedStyle(h);return {left:r.left,right:r.right,height:b.height,padding:t.padding,margin:s.margin,border:s.border,radius:s.borderRadius,position:s.position,headerPosition:t.position};})")
            measurements.append({'width':width,'closed':m})
            check('three_panels_'+str(width),len(m)==3)
            check('alignment_'+str(width),all(abs(row['left']-m[0]['left'])<.5 and abs(row['right']-m[0]['right'])<.5 for row in m))
            check('header_style_'+str(width),all(all(row[k]==m[0][k] for k in ('height','padding','margin','border','radius')) for row in m))
            check('normal_flow_'+str(width),all(row['position']=='static' and row['headerPosition']=='static' for row in m))
            cdp.evaluate("for(const e of $('subtitle-body').querySelectorAll(':scope > details'))e.open=true")
            check('expanded_headers_'+str(width),cdp.evaluate("(()=>{const a=[...$('subtitle-body').querySelectorAll(':scope > details > summary')].map(e=>e.getBoundingClientRect().height);return a.every(n=>n===a[0]);})()"))
            check('no_horizontal_overflow_'+str(width),cdp.evaluate("$('subtitle-body').scrollWidth<=$('subtitle-body').clientWidth+1&&document.documentElement.scrollWidth<=innerWidth+1"))
        cdp.call('Emulation.setDeviceMetricsOverride',{'width':1366,'height':1000,'deviceScaleFactor':1,'mobile':False})
        cdp.evaluate("$('subtitle-body').scrollTop=0;$('subtitle-body').scrollIntoView({block:'center'});$('follow-caption').checked=false;")
        point=cdp.evaluate("(()=>{const r=$('quality-list').getBoundingClientRect(),b=$('subtitle-body').getBoundingClientRect();return {x:r.left+20,y:Math.min(r.top+30,b.bottom-10)};})()")
        cdp.call('Input.dispatchMouseEvent',{'type':'mouseWheel',**point,'deltaX':0,'deltaY':350})
        time.sleep(.35)
        scroll=cdp.evaluate("({outer:$('subtitle-body').scrollTop,inner:$('quality-list').scrollTop,qualityBottom:$('quality-check').querySelector('summary').getBoundingClientRect().bottom,bodyTop:$('subtitle-body').getBoundingClientRect().top})")
        check('wheel_moves_main_scroll',scroll['outer']>50)
        check('quality_header_scrolls_away',scroll['qualityBottom']<scroll['bodyTop'])
        cdp.evaluate("for(const e of $('subtitle-body').querySelectorAll(':scope > details'))e.open=false;$('subtitle-body').scrollTop=500;")
        check('subtitle_rows_accessible',cdp.evaluate("[...document.querySelectorAll('.segment')].some(e=>{let r=e.getBoundingClientRect(),b=$('subtitle-body').getBoundingClientRect();return r.top<b.bottom&&r.bottom>b.top})"))
        cdp.evaluate("$('edit').click();let e=document.querySelector('textarea');e.value='취소할 초안';e.dispatchEvent(new Event('input',{bubbles:true}));$('cancel').click();")
        check('edit_cancel_preserved',cdp.evaluate("!dirty()&&!state.editing&&state.result.segments[0].saved_text==='확인'"))
        report={'baseline':baseline,'checks':checks,'measurements':measurements,'wheel':scroll,'production_data_changed':False}
        (folder/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'folder':str(folder),'checks':checks,'first':measurements[0],'wheel':scroll},ensure_ascii=True))
    finally:
        if cdp:cdp.close()
        for process in (browser,server):
            if process and process.poll() is None:process.terminate();process.wait(timeout=10)
        log.close();chrome.close()


if __name__=='__main__':
    if '--serve' in sys.argv:
        import uvicorn
        uvicorn.run(make_app(),host='127.0.0.1',port=8775,access_log=False)
    else:run('--baseline' in sys.argv)
