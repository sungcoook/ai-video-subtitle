"""Isolated Chrome review layout, visibility and editing regression.

Use --measure-only before a change to record the same fixture without UI assertions.
No operational DB, source videos or model calls are used.
"""
import base64
from contextlib import asynccontextmanager
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / 'tests'))


def serve(folder, port):
    import av
    import numpy as np
    import uvicorn
    from backend.app.config import Settings
    from backend.app.main import create_app
    folder = Path(folder); source = folder / 'review.mp4'
    with av.open(str(source), 'w') as output:
        stream = output.add_stream('libx264', rate=1)
        stream.width = 160; stream.height = 90; stream.pix_fmt = 'yuv420p'
        audio = output.add_stream('aac', rate=16000); audio.layout = 'mono'
        for _ in range(60):
            frame = av.VideoFrame.from_ndarray(np.zeros((90, 160, 3), dtype=np.uint8), format='rgb24')
            for packet in stream.encode(frame): output.mux(packet)
        for packet in stream.encode(): output.mux(packet)
        frame = av.AudioFrame.from_ndarray(np.zeros((1, 60 * 16000), dtype=np.float32), format='fltp', layout='mono')
        frame.sample_rate = 16000
        for packet in audio.encode(frame): output.mux(packet)
        for packet in audio.encode(): output.mux(packet)
    app = create_app(Settings(root=folder), model_factory=lambda _: None)
    original = app.router.lifespan_context
    @asynccontextmanager
    async def bootstrap(application):
        async with original(application):
            store = application.state.store
            bid = store.register([dict(id='review-' + suffix, name='검수 영상.mp4', relative_path='검수 영상.mp4',
                path=source, digest=suffix * 64, duration=60) for suffix in ('a', 'b')])
            store.start(bid, 'turbo')
            for suffix in ('a', 'b'):
                cues = [dict(start=i * 2.5, end=(i + 1) * 2.5, text='작업 전에는 장비 상태를 먼저 확인합니다.') for i in range(24)]
                cues[16]['text'] = '긴 자막에서도 시간 버튼과 문구가 겹치지 않고 원문 전체를 읽을 수 있어야 합니다. ' * 4
                cues[17]['text'] = '첫 번째 줄입니다.\n두 번째 줄입니다.'
                store.complete('review-' + suffix, cues)
            store.finish_batch(bid)
            yield
    app.router.lifespan_context = bootstrap
    runner = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=int(port), log_level='warning', access_log=False, timeout_graceful_shutdown=3))
    @app.post('/api/qa/shutdown')
    def shutdown():
        runner.should_exit = True
        return {'stopping': True}
    runner.run()


def run(measure_only=False):
    from support.cdp import CDP
    checks = []; measurements = []
    artifacts = ROOT / '.state/review-layout'; artifacts.mkdir(parents=True, exist_ok=True)
    label = 'before' if measure_only else 'after'
    with tempfile.TemporaryDirectory(prefix='bangul-review-browser-') as folder:
        folder = Path(folder)
        with socket.socket() as sock: sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
        log = (folder / 'server.log').open('wb')
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        server = subprocess.Popen([sys.executable, '-B', str(Path(__file__).resolve()), '--serve', str(folder), str(port)],
            cwd=ROOT, stdout=log, stderr=log, creationflags=flags)
        browser = cdp = None
        try:
            for _ in range(150):
                if server.poll() is not None:
                    raise RuntimeError((folder / 'server.log').read_text(encoding='utf-8', errors='replace')[-3000:])
                try: urllib.request.urlopen(f'http://127.0.0.1:{port}/api/config', timeout=1).close(); break
                except OSError: time.sleep(.1)
            else: raise RuntimeError((folder / 'server.log').read_text(encoding='utf-8', errors='replace')[-3000:])
            profile = folder / 'profile'
            browser = subprocess.Popen([r'C:\Program Files\Google\Chrome\Application\chrome.exe', '--headless=new',
                '--disable-gpu', '--no-first-run', '--autoplay-policy=no-user-gesture-required', '--remote-debugging-port=0',
                '--user-data-dir=' + str(profile), 'about:blank'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
            for _ in range(100):
                if (profile / 'DevToolsActivePort').exists(): break
                time.sleep(.1)
            debug = int((profile / 'DevToolsActivePort').read_text().splitlines()[0])
            tabs = json.load(urllib.request.urlopen(f'http://127.0.0.1:{debug}/json'))
            cdp = CDP(next(t for t in tabs if t['type'] == 'page')['webSocketDebuggerUrl'])
            cdp.call('Page.enable'); cdp.call('Runtime.enable')
            def wait(expression):
                for _ in range(150):
                    if cdp.evaluate(expression): return
                    time.sleep(.1)
                raise AssertionError(expression)
            def check(name, expression):
                assert cdp.evaluate(expression), name
                checks.append(name)
            def shot(name):
                data = cdp.call('Page.captureScreenshot', {'format': 'png', 'captureBeyondViewport': False})
                (artifacts / name).write_bytes(base64.b64decode(data['data']))
            aligned = """(()=>{let row=document.querySelector('#subtitle-body .segment'),b=row.querySelector('.cue-jump').getBoundingClientRect(),t=row.querySelector('textarea,.segment-text').getBoundingClientRect();return b.right<=t.left&&Math.abs(b.top-t.top)<=4&&b.width>=100})()"""
            no_overflow = "document.documentElement.scrollWidth<=innerWidth+1&&document.getElementById('subtitle-body').scrollWidth<=document.getElementById('subtitle-body').clientWidth+1"
            for width, height in ((1366, 768), (1024, 600), (390, 844)):
                cdp.call('Emulation.setDeviceMetricsOverride', {'width': width, 'height': height, 'deviceScaleFactor': 1, 'mobile': False})
                cdp.call('Page.navigate', {'url': f'http://127.0.0.1:{port}/'})
                wait("Boolean(window.AnalysisUI&&state.result?.job.state==='completed'&&document.querySelectorAll('#subtitle-body .segment').length===24&&document.getElementById('review-video').readyState>=1)")
                cdp.evaluate("document.fonts.ready")
                cdp.evaluate("document.querySelector('.results').scrollIntoView({block:'start'});document.getElementById('subtitle-body').scrollTop=0")
                measurements.append(cdp.evaluate("""(()=>{let body=document.getElementById('subtitle-body'),r=body.getBoundingClientRect();return {width:innerWidth,height:innerHeight,body_height:r.height,fully_visible:[...body.querySelectorAll('.segment')].filter(el=>{let b=el.getBoundingClientRect();return b.top>=r.top&&b.bottom<=r.bottom}).length,player_collapsed:document.getElementById('player-content').hidden}})()"""))
                shot(f'{label}-{width}.png')
                if measure_only: continue
                minimum = {1366: 7, 1024: 3, 390: 6}[width]
                assert measurements[-1]['fully_visible'] >= minimum, measurements[-1]
                checks.append(f'{width}: at least {minimum} full cues visible')
                check(f'{width}: format and text tool controls removed', "!document.querySelector('#tab-txt,#tab-srt,#tab-vtt,#tab-smi,[data-review-tool],#review-tool-popover')")
                check(f'{width}: entire toolbar and metadata rows removed', "!document.querySelector('.result-toolbar,.result-meta,#result-model,#edit-state')&&document.querySelector('.result-top .view-controls')?.children.length===3&&document.querySelector('.result-top .file-navigation')!==null")
                check(f'{width}: default collapsed and accessible', "document.getElementById('player-content').hidden&&getComputedStyle(document.getElementById('player-content')).display==='none'&&document.getElementById('player-toggle').getAttribute('aria-expanded')==='false'&&document.getElementById('player-toggle').textContent==='영상 펼치기'")
                check(f'{width}: time left, text right', aligned)
                check(f'{width}: no horizontal overflow', no_overflow)
                check(f'{width}: explicit newlines preserved', "document.querySelectorAll('#subtitle-body .segment-text')[17].textContent===state.result.segments[17].saved_text&&getComputedStyle(document.querySelector('.segment-text')).whiteSpace==='pre-wrap'")
                check(f'{width}: long text preserved and wraps', "(()=>{let text=document.querySelectorAll('#subtitle-body .segment-text')[16];return text.textContent===state.result.segments[16].saved_text&&text.scrollWidth<=text.clientWidth+1})()")
                cdp.evaluate("document.querySelectorAll('#subtitle-body .segment')[16].scrollIntoView({block:'start'})")
                shot(f'long-{width}.png')
                cdp.evaluate("document.getElementById('subtitle-body').scrollTop=0")
                cdp.evaluate("renderResult()")
                check(f'{width}: same video refresh stays collapsed', "document.getElementById('player-content').hidden")
                cdp.evaluate("document.querySelectorAll('#subtitle-body .cue-jump')[4].click()")
                wait("!document.getElementById('review-video').paused&&Math.abs(document.getElementById('review-video').currentTime-10)<1")
                check(f'{width}: cue click reveals and seeks', "!document.getElementById('player-content').hidden&&document.getElementById('player-toggle').getAttribute('aria-expanded')==='true'")
                cdp.evaluate("document.getElementById('player-toggle').click()")
                check(f'{width}: collapse pauses without unloading', "document.getElementById('player-content').hidden&&document.getElementById('review-video').paused&&document.getElementById('review-video').readyState>=1")
                cdp.evaluate("document.getElementById('player-toggle').click();renderResult()")
                check(f'{width}: explicit expand survives refresh', "!document.getElementById('player-content').hidden")
                cdp.evaluate("document.getElementById('player-toggle').click()")
                for fmt, encoding in (('txt', 'utf-8'), ('srt', 'utf-8'), ('vtt', 'utf-8'), ('smi', 'utf-8'), ('smi', 'cp949')):
                    downloads = folder / f'downloads-{width}-{fmt}-{encoding}'; downloads.mkdir()
                    cdp.call('Browser.setDownloadBehavior', {'behavior': 'allow', 'downloadPath': str(downloads)})
                    cdp.evaluate(f"document.getElementById('smi-encoding').value='{encoding}';document.getElementById('download-toggle').click();document.getElementById('download-{fmt}').click()")
                    for _ in range(100):
                        files = list(downloads.glob('*.' + fmt))
                        if files: break
                        time.sleep(.1)
                    else: raise AssertionError(f'{width}: {fmt} download missing')
                    text = files[0].read_text(encoding=encoding)
                    assert '작업 전에는 장비 상태를 먼저 확인합니다.' in text, fmt
                    if fmt == 'srt': assert '00:00:00,000 --> 00:00:02,500' in text
                    if fmt == 'vtt': assert text.startswith('WEBVTT')
                    if fmt == 'smi': assert '<sami>' in text.lower()
                    checks.append(f'{width}: {fmt} {encoding} actual download')
                cdp.evaluate("document.getElementById('edit').click();window.qaInput=document.querySelector('#subtitle-body textarea');window.qaOriginal=qaInput.value;qaInput.value='편집 중인 한글 초안';qaInput.dispatchEvent(new Event('input',{bubbles:true}));qaInput.focus();qaInput.setSelectionRange(3,6);qaInput.dispatchEvent(new CompositionEvent('compositionstart',{data:'한'}))")
                check(f'{width}: edit text starts beside time', aligned)
                cdp.evaluate("document.getElementById('player-toggle').click();document.getElementById('player-toggle').click()")
                check(f'{width}: toggle keeps draft, cursor and IME node', "document.querySelector('#subtitle-body textarea')===qaInput&&qaInput.value==='편집 중인 한글 초안'&&qaInput.selectionStart===3&&qaInput.selectionEnd===6&&qaInput.dataset.composing==='true'&&dirty()")
                cdp.evaluate("window.qaScroll=document.getElementById('subtitle-body').scrollTop;document.getElementById('summary-toggle').click();document.getElementById('summary-toggle').click();document.getElementById('chapters-toggle').click();document.getElementById('chapters-toggle').click()")
                check(f'{width}: overview keeps draft, cursor, IME and review position', "qaInput.isConnected&&qaInput.value==='편집 중인 한글 초안'&&qaInput.selectionStart===3&&qaInput.selectionEnd===6&&qaInput.dataset.composing==='true'&&Math.abs(document.getElementById('subtitle-body').scrollTop-qaScroll)<2&&document.getElementById('player-content').hidden")
                check(f'{width}: edit no overflow', no_overflow)
                shot(f'edit-{width}.png')
                cdp.evaluate("qaInput.dispatchEvent(new CompositionEvent('compositionend'));qaInput.value=qaOriginal;qaInput.dispatchEvent(new Event('input',{bubbles:true}));document.getElementById('cancel').click();document.getElementById('player-toggle').click();selectJob(state.result.job.id==='review-a'?'review-b':'review-a')")
                wait("state.result?.job.id===state.selected&&document.getElementById('review-video').readyState>=1")
                check(f'{width}: video switch resets collapse', "document.getElementById('player-content').hidden&&document.getElementById('review-video').paused")
            if not measure_only:
                cdp.evaluate("document.getElementById('edit').click();let input=document.querySelector('#subtitle-body textarea');input.value='저장 동작 회귀 검사입니다.';input.dispatchEvent(new Event('input',{bubbles:true}));document.getElementById('save').click()")
                wait("!state.editing&&state.result?.segments[0].saved_text==='저장 동작 회귀 검사입니다.'")
                check('edit and save work without metadata row', "!dirty()&&document.querySelector('#subtitle-body .segment-text').textContent==='저장 동작 회귀 검사입니다.'")
                check('saved text is used by downloads', "(async()=>{let response=await fetch(appURL('/api/videos/'+state.selected+'/download?format=txt'));return (await response.text()).includes('저장 동작 회귀 검사입니다.')})()")
                # Exercise the actual upload handler with a real audio+video file in the isolated workspace.
                cdp.evaluate("(async()=>{let source=await fetch(appURL('/api/videos/review-a/source'));let file=new File([await source.blob()],'새로 등록한 영상.mp4',{type:'video/mp4'});await openBatch('');await uploadFiles([{file,path:file.name}]);})()")
                wait("state.batch?.jobs.length===1&&state.result?.job.name==='새로 등록한 영상.mp4'&&document.getElementById('review-video').readyState>=1")
                check('new upload starts collapsed', "document.getElementById('player-content').hidden&&document.getElementById('player-toggle').textContent==='영상 펼치기'")
            exceptions = [event for event in cdp.events if event.get('method') == 'Runtime.exceptionThrown']
            assert not exceptions, exceptions
            output = {'checks': checks, 'measurements': measurements, 'javascript_exceptions': len(exceptions)}
            (artifacts / f'{label}.json').write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding='utf-8')
            print(json.dumps(output, ensure_ascii=False), flush=True)
        finally:
            if cdp: cdp.close()
            if browser and browser.poll() is None: browser.terminate(); browser.wait(timeout=10)
            if server.poll() is None:
                try:
                    config = json.load(urllib.request.urlopen(f'http://127.0.0.1:{port}/api/config', timeout=2))
                    request = urllib.request.Request(f'http://127.0.0.1:{port}/api/qa/shutdown', data=b'', headers={'X-Workspace-Token': config['token']})
                    urllib.request.urlopen(request, timeout=2).close(); server.wait(timeout=10)
                except (OSError, subprocess.TimeoutExpired): server.terminate(); server.wait(timeout=5)
            log.close()


if __name__ == '__main__':
    if '--serve' in sys.argv: serve(sys.argv[2], sys.argv[3])
    else: run('--measure-only' in sys.argv)
