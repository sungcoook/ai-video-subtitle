"""Isolated real Chrome test of reflow drafts, undo/cancel, late responses and save."""
import base64
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))


def run():
    from support.cdp import CDP
    artifacts=ROOT/'.state/fragmentation-fix-20261026/browser';artifacts.mkdir(parents=True,exist_ok=True)
    checks=[]
    with tempfile.TemporaryDirectory(prefix='bangul-reflow-browser-') as directory:
        folder=Path(directory)
        with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        base=f'http://127.0.0.1:{port}';flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
        log=(folder/'server.log').open('wb')
        server=subprocess.Popen([sys.executable,'-B',str(Path(__file__).resolve()),'--serve',str(folder),str(port)],cwd=ROOT,stdout=log,stderr=log,creationflags=flags)
        browser=cdp=None;config=None
        def request(path,body=None,method=None):
            data=json.dumps(body,ensure_ascii=False).encode() if body is not None else None
            headers={'Content-Type':'application/json',**({'X-Workspace-Token':config['token']} if config else {})}
            with urllib.request.urlopen(urllib.request.Request(base+path,data=data,headers=headers,method=method),timeout=30) as response:return json.load(response)
        try:
            for _ in range(200):
                if server.poll() is not None:raise RuntimeError((folder/'server.log').read_text(encoding='utf-8',errors='replace')[-2000:])
                try:config=request('/api/config');break
                except OSError:time.sleep(.1)
            else:raise RuntimeError('Isolated server did not start')
            original=request('/api/videos/review-a/subtitles')
            words=['오늘은','새로운','교육의','기본','내용과','필요한','절차를','차근차근','설명하고','함께','확인해','보겠습니다']*2
            seed=[dict(id=s['id'],start=i*.65+.123,end=(i+1)*.65+.123,text=words[i],source_ids=[s['id']]) for i,s in enumerate(original['segments'])]
            seeded=request('/api/videos/review-a/subtitles',dict(revision=0,changes=[],segments=seed),'PUT')
            assert seeded['job']['revision']==1
            profile=folder/'chrome'
            browser=subprocess.Popen([r'C:\Program Files\Google\Chrome\Application\chrome.exe','--headless=new','--disable-gpu','--no-first-run','--autoplay-policy=no-user-gesture-required','--remote-debugging-port=0','--user-data-dir='+str(profile),'about:blank'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
            for _ in range(100):
                if (profile/'DevToolsActivePort').exists():break
                time.sleep(.1)
            debug=int((profile/'DevToolsActivePort').read_text().splitlines()[0])
            tabs=json.load(urllib.request.urlopen(f'http://127.0.0.1:{debug}/json'))
            cdp=CDP(next(t for t in tabs if t['type']=='page')['webSocketDebuggerUrl'])
            cdp.call('Page.enable');cdp.call('Runtime.enable')
            def wait(expression):
                for _ in range(200):
                    if cdp.evaluate(expression):return
                    time.sleep(.1)
                raise AssertionError(expression)
            def check(name,expression):
                assert cdp.evaluate(expression),name
                checks.append(name)
            click=lambda label:cdp.evaluate(f"[...document.querySelectorAll('button')].find(b=>b.textContent==={json.dumps(label,ensure_ascii=False)}).click()")
            tidy=lambda:click('자막 자동 정리')
            apply=lambda:click('확인하고 초안에 적용')
            for width,height in ((1366,768),(390,844)):
                cdp.call('Emulation.setDeviceMetricsOverride',dict(width=width,height=height,deviceScaleFactor=1,mobile=False))
                cdp.call('Page.navigate',dict(url=base+'/'))
                wait("typeof state!=='undefined'&&state.result?.job.state==='completed'")
                cdp.evaluate("selectJob('review-a')");wait("state.result?.job.id==='review-a'&&state.result.segments.length===24")
                cdp.evaluate("document.getElementById('edit').click();window.qaInput=document.querySelector('#subtitle-body textarea');qaInput.value='사용자 수정 원문';qaInput.dispatchEvent(new Event('input',{bubbles:true}));window.qaJoined=SegmentEditor.serialize().map(s=>s.text.replace(/\\s/g,'')).join('')")
                tidy();wait("Boolean(document.querySelector('.segment-dialog .edit-preview button'))")
                check(f'{width}: preview does not change draft',"state.result.segments.length===24&&dirty()")
                assert request('/api/videos/review-a/subtitles')['job']['revision']==1
                checks.append(f'{width}: preview does not write database')
                check(f'{width}: dialog has no horizontal overflow',"(()=>{let d=document.querySelector('.segment-dialog');return d.scrollWidth<=d.clientWidth+1&&d.getBoundingClientRect().right<=innerWidth})()")
                data=cdp.call('Page.captureScreenshot',dict(format='png',captureBeyondViewport=False))
                (artifacts/f'preview-{width}.png').write_bytes(base64.b64decode(data['data']))
                apply()
                check(f'{width}: apply preserves edited text',"state.result.segments.length<24&&dirty()&&SegmentEditor.serialize().map(s=>s.text.replace(/\\s/g,'')).join('')===qaJoined")
                click('구간 편집 실행 취소')
                check(f'{width}: undo preserves pre-apply edits',"state.result.segments.length===24&&SegmentEditor.serialize().map(s=>s.text.replace(/\\s/g,'')).join('')===qaJoined")
                tidy();wait("Boolean(document.querySelector('.segment-dialog .edit-preview button'))");apply()
                cdp.evaluate("window.confirm=()=>true;document.getElementById('cancel').click()")
                check(f'{width}: cancel restores saved revision',"!state.editing&&!dirty()&&state.result.segments.length===24&&state.result.job.revision===1")
                cdp.evaluate("document.getElementById('edit').click();window.qaApi=api;window.qaDelayed=null;api=async(path,options)=>{if(path.endsWith('/reflow')){let result=await qaApi(path,options);return new Promise(resolve=>{qaDelayed=()=>resolve(result)});}return qaApi(path,options)}")
                tidy();wait('Boolean(window.qaDelayed)')
                cdp.evaluate("document.querySelector('.segment-dialog').close();selectJob('review-b')")
                wait("state.result?.job.id==='review-b'")
                cdp.evaluate("qaDelayed();api=qaApi")
                check(f'{width}: late response cannot alter another video',"state.result.job.id==='review-b'&&state.result.segments.length===24&&!dirty()")
            cdp.evaluate("selectJob('review-a')");wait("state.result?.job.id==='review-a'")
            cdp.evaluate("document.getElementById('edit').click()")
            tidy();wait("Boolean(document.querySelector('.segment-dialog .edit-preview button'))");apply()
            cdp.evaluate("document.getElementById('save').click()")
            wait("state.result?.job.revision===2&&!state.editing")
            saved=request('/api/videos/review-a/subtitles')
            assert len(saved['segments'])<24
            assert saved['recognition_original']==original['recognition_original']
            assert saved['original_segments']==original['original_segments']
            assert saved['structure_edited']
            checks.append('save creates new revision and preserves both originals')
            downloads=folder/'downloads';downloads.mkdir()
            cdp.call('Browser.setDownloadBehavior',dict(behavior='allow',downloadPath=str(downloads)))
            cdp.evaluate("document.getElementById('download-toggle').click();document.getElementById('download-srt').click()")
            for _ in range(100):
                files=list(downloads.glob('*.srt'))
                if files:break
                time.sleep(.1)
            else:raise AssertionError('SRT download missing')
            assert '00:00:00,123 --> ' in files[0].read_text(encoding='utf-8')
            checks.append('actual SRT download retains measured millisecond start')
            cdp.evaluate("document.querySelector('#subtitle-body .cue-jump').click()")
            wait("document.getElementById('review-video').readyState>=1&&!document.getElementById('review-video').paused")
            check('cue navigation uses measured start',"!document.getElementById('player-content').hidden&&document.getElementById('review-video').currentTime<2")
            exceptions=[e for e in cdp.events if e.get('method')=='Runtime.exceptionThrown']
            assert not exceptions,exceptions
            result=dict(checks=checks,javascript_exceptions=0)
            (artifacts/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps(result,ensure_ascii=False),flush=True)
        finally:
            if cdp:
                try:cdp.call('Browser.close')
                except (OSError,EOFError):pass
                cdp.close()
            if browser and browser.poll() is None:
                try:browser.wait(timeout=10)
                except subprocess.TimeoutExpired:browser.kill();browser.wait(timeout=10)
            if server.poll() is None:
                try:request('/api/qa/shutdown',{},'POST');server.wait(timeout=10)
                except (OSError,subprocess.TimeoutExpired):server.terminate();server.wait(timeout=5)
            log.close()


if __name__=='__main__':
    if '--serve' in sys.argv:
        from run_review_browser import serve
        serve(sys.argv[2],sys.argv[3])
    else:run()
