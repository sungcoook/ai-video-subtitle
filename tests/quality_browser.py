"""Pure analyzer cases and Chrome UI QA with isolated synthetic captions/video."""
import json
import os
import subprocess
import sys
import time
from datetime import datetime

from backend.app.config import ROOT,Settings
from backend.app.main import create_app
from backend.app.store import Store
from scripts.cdp import CDP
from tests.browser_integration import wait_url


def make_app():
    settings=Settings()
    if not settings.root.is_relative_to(ROOT/'test_runs'):raise RuntimeError('QA isolation required')
    video=settings.root/'qa-only.mp4'
    ffmpeg=settings.ffmpeg()
    if not ffmpeg:raise RuntimeError('QA video requires existing FFmpeg; nothing is installed')
    subprocess.run([ffmpeg,'-v','error','-nostdin','-n','-f','lavfi','-i','color=c=white:s=160x90:r=1:d=32',
        '-c:v','libx264','-pix_fmt','yuv420p',str(video)],check=True,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    store=Store(settings.data/'workspace.sqlite3')
    fixture={
        'main':[(0,.5,'짧게'),(1,9,'타자마를 착용합니다.'),(20,21,'이 문장은 짧은 시간에 읽기에는 글자 수가 상당히 많은 예시입니다.'),
                (21,23,'오늘 교육 내용을 함께 확인합니다.'),(23,25,'오늘 교육 내용을 함께 확인합니다.'),(25,27,'끝입니다.')],
        'normal':[(0,2,'안녕하세요.')],'empty':[],
        'many':[(i*.05,(i+1)*.05,'확인') for i in range(300)]}
    bid=store.register([dict(id=key,name=f'{i}-qa.mp4',relative_path=f'{i}-qa.mp4',path=video,
        digest='synthetic',duration=32) for i,key in enumerate(fixture)])
    store.start(bid,'small')
    for key,segments in fixture.items():
        store.complete(key,[dict(start=a,end=b,text=text) for a,b,text in segments])
    store.finish_batch(bid)
    return create_app(settings,model_factory=lambda _:None)


ANALYZER_CASES=r"""(()=>{
const A=SubtitleQuality.analyze,m=(start,end,saved_text='정상 문장입니다.',id='s')=>({id,start,end,saved_text});
const cases=[],ok=(name,condition)=>{if(!condition)throw new Error(name);cases.push(name);};
const has=(r,type)=>r.counts[type]>0;
ok('gap_10',has(A([m(0,2),m(12,14)]),'gap'));
ok('gap_under_10',!has(A([m(0,2),m(11.99,14)]),'gap'));
ok('short_under_1',has(A([m(0,.99)]),'short'));
ok('one_second_not_short',!has(A([m(0,1)]),'short'));
ok('long_over_7',has(A([m(0,7.01)]),'long'));
ok('seven_seconds_not_long',!has(A([m(0,7)]),'long'));
ok('cps_over_18',has(A([m(0,1,'가'.repeat(19))]),'cps'));
ok('cps_exact_18',!has(A([m(0,1,'가'.repeat(18))]),'cps'));
ok('short_exclamation_not_cps',!has(A([m(0,.05,'네!')]),'cps'));
ok('phrase_repeat',has(A([m(0,2,'오늘 교육을 시작합니다.'),m(2,4,'오늘 교육을 시작합니다.')]),'repeat'));
ok('single_word_not_repeat',!has(A([m(0,1,'시작'),m(1,2,'시작')]),'repeat'));
ok('repeat_after_pause_not_flagged',!has(A([m(0,2,'오늘 교육을 시작합니다.'),m(12,14,'오늘 교육을 시작합니다.')]),'repeat'));
ok('zero_time',has(A([m(1,1)]),'time'));
ok('reversed_time',has(A([m(3,2)]),'time'));
ok('negative_time',has(A([m(-1,2)]),'time'));
ok('nonfinite_time',has(A([m(NaN,2)]),'time'));
ok('start_order',has(A([m(3,4),m(1,2)]),'time'));
ok('overlap',has(A([m(0,2),m(1.8,3)]),'time'));
ok('micro_overlap_tolerance',!has(A([m(0,2),m(1.95,3)]),'time'));
ok('video_bounds',has(A([m(0,4)],3),'time'));
ok('normal',A([m(0,2),m(2.2,4,'다음 안내입니다.')]).candidates.length===0);
ok('empty',A([]).candidates.length===0);
ok('very_short_video',A([m(0,.4,'네')],.4).counts.short===1);
const merged=A([m(0,.5,'가'.repeat(20))]);ok('one_card_multiple_reasons',merged.candidates.length===1&&merged.counts.short===1&&merged.counts.cps===1);
ok('nested_overlap_not_false_gap',!has(A([m(0,20),m(2,3),m(15,16)]),'gap'));
const input=[m(0,2,'<b>한글</b> & 특수문자\n그대로')],before=JSON.stringify(input);A(input);ok('immutable',JSON.stringify(input)===before);
const spaced=A([m(0,1,'가'.repeat(9)+' '+'나'.repeat(9))]);ok('spaces_included',spaced.counts.cps===1);
const large=Array.from({length:50000},(_,i)=>m(i*2,i*2+2,'안내',String(i))),begin=performance.now();
const largeResult=A(large);ok('large_50000',largeResult.total===50000&&largeResult.candidates.length===0);
return {cases,largeMilliseconds:performance.now()-begin};
})()"""


def run():
    folder=ROOT/'test_runs'/('quality-'+datetime.now().strftime('%Y%m%d-%H%M%S'));folder.mkdir()
    (folder/'terms.csv').write_text('incorrect,correct\n타자마,파자마\n',encoding='utf-8-sig')
    env={**os.environ,'SUBTITLE_WORKSPACE_ROOT':str(folder),'SUBTITLE_TERM_DICTIONARY':str(folder/'terms.csv'),'PYTHONDONTWRITEBYTECODE':'1'}
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0);server=browser=cdp=None;checks=[]
    log=(folder/'server.log').open('wb');chrome_log=(folder/'chrome.log').open('wb')
    try:
        server=subprocess.Popen([sys.executable,'-B','-X','utf8','-m','tests.quality_browser','--serve'],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=flags)
        wait_url('http://127.0.0.1:8774/api/config',seconds=10)
        browser=subprocess.Popen(['C:/Program Files/Google/Chrome/Application/chrome.exe','--headless=new','--disable-gpu',
            '--no-first-run','--disable-background-networking','--disable-component-update','--disable-sync',
            '--remote-debugging-port=9258','--user-data-dir='+str(folder/'profile'),'about:blank'],stdout=chrome_log,stderr=chrome_log,creationflags=flags)
        tabs=wait_url('http://127.0.0.1:9258/json',seconds=8);cdp=CDP(next(t for t in tabs if t['type']=='page')['webSocketDebuggerUrl'])
        cdp.call('Page.enable');cdp.call('Page.navigate',{'url':'http://127.0.0.1:8774/'})
        def wait(expression):
            end=time.monotonic()+10
            while time.monotonic()<end:
                if cdp.evaluate(expression):return
                time.sleep(.05)
            raise AssertionError('Condition timeout: '+expression)
        def check(name,expression):
            assert cdp.evaluate(expression),name
            checks.append(name)
        wait("typeof state!=='undefined'&&state.result&&!state.loading&&!state.busy&&state.selected==='main'")
        analyzer=cdp.evaluate('(()=>{try{return '+ANALYZER_CASES+';}catch(e){return {error:e.message};}})()')
        assert 'error' not in analyzer,analyzer
        cdp.evaluate("window.confirm=()=>true;window.analyzeCalls=0;window.originalAnalyze=SubtitleQuality.analyze;SubtitleQuality.analyze=(...args)=>{analyzeCalls++;return originalAnalyze(...args);};window.originalData=JSON.stringify(state.result.segments);window.qualityDOM=$('quality-list').firstChild;window.originalCSV=null;window.downloadTexts=async()=>{let out={};for(const fmt of FORMATS)out[fmt]=await(await fetch('/api/videos/main/download?format='+fmt)).text();return out;};")
        csv_before=(folder/'terms.csv').read_bytes()
        cdp.evaluate("(async()=>{window.downloadBefore=await downloadTexts();})()")
        cdp.evaluate("$('quality-check').open=true;for(const fmt of FORMATS)setTab(fmt);renderProgress();updateControls();")
        check('tabs_no_reanalysis_or_list_rebuild',"analyzeCalls===0&&$('quality-list').firstChild===qualityDOM")
        check('type_counts',"[...$('quality-filter').options].some(o=>o.value==='gap'&&o.text.includes('(1)'))")
        wait("$('review-video').readyState>=1&&!$('review-video').error")
        cdp.evaluate("document.querySelectorAll('.cue-jump')[1].click()")
        wait("Math.abs($('review-video').currentTime-1)<.8")
        cdp.evaluate("$('review-video').pause()")
        check('existing_cue_jump','analyzeCalls===0')
        cdp.evaluate("$('quality-filter').value='gap';$('quality-filter').dispatchEvent(new Event('change'));document.querySelector('.quality-item').click();")
        wait("Math.abs($('review-video').currentTime-8.5)<.8")
        cdp.evaluate("$('review-video').pause()")
        check('gap_seek_and_previous_row_highlight',"document.querySelector('.quality-target')?.dataset.segment===state.result.segments[1].id")
        cdp.evaluate("$('quality-filter').value='cps';$('quality-filter').dispatchEvent(new Event('change'));document.querySelector('.quality-item').click();")
        wait("Math.abs($('review-video').currentTime-20)<.8")
        cdp.evaluate("$('review-video').pause()")
        check('cue_seek_scroll_highlight',"(()=>{const r=document.querySelector('.quality-target').getBoundingClientRect(),b=$('subtitle-body').getBoundingClientRect();return r.top<b.bottom&&r.bottom>b.top&&document.querySelector('.quality-target').dataset.segment===state.result.segments[2].id;})()")
        check('inspection_does_not_modify_data',"JSON.stringify(state.result.segments)===originalData&&!dirty()&&analyzeCalls===0")
        check('downloads_unchanged_by_inspection',"(async()=>JSON.stringify(await downloadTexts())===JSON.stringify(downloadBefore))()")
        cdp.evaluate("$('edit').click();window.e=document.querySelectorAll('textarea')[2];e.value='짧은 문장';e.dispatchEvent(new Event('input',{bubbles:true}));")
        check('draft_does_not_reanalyze','analyzeCalls===0')
        cdp.evaluate('save()')
        check('save_reanalyzes_once',"analyzeCalls===1&&!dirty()&&$('quality-filter').querySelector('option[value=cps]').text.includes('(0)')")
        check('all_saved_formats',"(async()=>{for(const text of Object.values(await downloadTexts()))if(!text.includes('짧은 문장'))return false;return true;})()")
        cdp.evaluate("$('edit').click();let x=document.querySelector('textarea');x.value='취소할 수정';x.dispatchEvent(new Event('input',{bubbles:true}));$('cancel').click()")
        check('cancel_does_not_reanalyze','analyzeCalls===1&&!dirty()')
        cdp.evaluate("selectJob('normal')");wait("state.selected==='normal'&&!state.loading")
        check('job_switch_clears_old_candidates',"!document.querySelector('.quality-item')&&$('quality-list').textContent.includes('발견되지 않았습니다')&&analyzeCalls===2")
        cdp.evaluate("selectJob('empty')");wait("state.selected==='empty'&&!state.loading")
        check('empty_result',"$('quality-summary').textContent.includes('전체 자막 0개')&&!document.querySelector('.quality-item')")
        cdp.evaluate("selectJob('many')");wait("state.selected==='many'&&!state.loading")
        check('large_list_bounded',"document.querySelectorAll('.quality-item').length===40&&!$('quality-more').hidden")
        cdp.evaluate("$('quality-more').click()")
        check('explicit_more','document.querySelectorAll(\'.quality-item\').length===80')
        sizes=[]
        for width,height in ((1920,1080),(1366,900),(1024,768),(768,768),(390,844)):
            cdp.call('Emulation.setDeviceMetricsOverride',{'width':width,'height':height,'deviceScaleFactor':1,'mobile':False})
            measure=cdp.evaluate("({width:innerWidth,height:innerHeight,bodyHeight:$('subtitle-body').clientHeight,qualityHeight:$('quality-check').clientHeight,qualityWidth:$('quality-check').clientWidth,qualityScroll:$('quality-check').scrollWidth,documentWidth:document.documentElement.scrollWidth})")
            sizes.append(measure)
            print(json.dumps({'layout':measure}),flush=True)
            check('responsive_'+str(width),"$('quality-check').scrollWidth<=$('quality-check').clientWidth+1&&document.documentElement.scrollWidth<=innerWidth+1&&$('subtitle-body').clientHeight>=32")
        cdp.evaluate("openBatch('')")
        check('new_job_hides_quality',"$('quality-check').hidden&&!document.querySelector('.quality-item')")
        cdp.evaluate("SubtitleQuality.analyze=()=>{throw new Error('QA only');};")
        # New work has no selected batch; load the old batch explicitly.
        cdp.evaluate("openBatch(state.batches[0].id)")
        wait("state.result&&!state.loading&&!state.busy")
        check('analysis_failure_does_not_break_editor',"$('quality-summary').textContent.includes('완료하지 못했습니다')&&!$('edit').disabled")
        assert (folder/'terms.csv').read_bytes()==csv_before
        checks.append('csv_unchanged')
        report={'analyzer':analyzer,'ui_checks':checks,'sizes':sizes,'production_data_changed':False,'speech_analyzed':False}
        (folder/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'folder':str(folder),'analyzer_cases':len(analyzer['cases']),'ui_checks':len(checks),
            'largeMilliseconds':analyzer['largeMilliseconds']},ensure_ascii=True))
    finally:
        if cdp:cdp.close()
        for process in (browser,server):
            if process and process.poll() is None:process.terminate();process.wait(timeout=10)
        log.close();chrome_log.close()


if __name__=='__main__':
    if '--serve' in sys.argv:
        import uvicorn
        uvicorn.run(make_app(),host='127.0.0.1',port=8774,access_log=False)
    else:run()
