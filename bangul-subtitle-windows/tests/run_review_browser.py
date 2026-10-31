"""자막 검수 화면의 배치·보이기·편집 회귀를 격리된 실제 Chrome 으로 검사한다(CDP).

- 화면 너비 1366·1024·390 에서 자막이 충분히 보이고, 시간 버튼은 왼쪽·문구는 오른쪽, 가로 넘침이 없어야 한다.
- 영상 영역은 기본으로 접혀 있고, 자막 시간 클릭 시 펼쳐져 해당 시각으로 이동하며, 접으면 멈추되 내려받지 않는다.
- TXT·SRT·VTT·SMI(UTF-8·CP949) 실제 다운로드, 편집 중 초안·커서·IME 조합 상태 보존, 저장·업로드를 확인한다.
사용법: `python run_review_browser.py` (검사), `--measure-only` (바꾸기 전 같은 fixture 를 측정만 기록),
`--serve <폴더> <포트>` (합성 서버만 실행 — Playwright spec 과 다른 run_*_browser 가 이 서버를 쓴다).
운영 DB·실제 영상·모델 호출은 쓰지 않는다. 60초 무음 합성 영상과 합성 자막 24개를 쓴다.
"""
from contextlib import asynccontextmanager
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))


def serve(folder, port):
    """60초 합성 영상과 완료된 자막 작업 2개(review-a·review-b)를 가진 서버를 띄운다."""
    import av
    import numpy as np
    import uvicorn
    from backend.app.config import Settings
    from backend.app.main import create_app
    folder = Path(folder)
    source = folder / 'review.mp4'
    with av.open(str(source), 'w') as output:
        stream = output.add_stream('libx264', rate=1)
        stream.width = 160
        stream.height = 90
        stream.pix_fmt = 'yuv420p'
        audio = output.add_stream('aac', rate=16000)
        audio.layout = 'mono'
        for _ in range(60):
            frame = av.VideoFrame.from_ndarray(np.zeros((90, 160, 3), dtype=np.uint8), format='rgb24')
            for packet in stream.encode(frame):
                output.mux(packet)
        for packet in stream.encode():
            output.mux(packet)
        frame = av.AudioFrame.from_ndarray(np.zeros((1, 60 * 16000), dtype=np.float32), format='fltp', layout='mono')
        frame.sample_rate = 16000
        for packet in audio.encode(frame):
            output.mux(packet)
        for packet in audio.encode():
            output.mux(packet)
    app = create_app(Settings(root=folder), model_factory=lambda _: None)
    original = app.router.lifespan_context

    # 앱이 뜬 직후(lifespan 안에서) 합성 작업을 등록·완료해 둔다.
    @asynccontextmanager
    async def bootstrap(application):
        async with original(application):
            store = application.state.store
            batch_id = store.register([dict(id='review-' + suffix, name='검수 영상.mp4', relative_path='검수 영상.mp4',
                                            path=source, digest=suffix * 64, duration=60) for suffix in ('a', 'b')])
            store.start(batch_id, 'turbo')
            for suffix in ('a', 'b'):
                cues = [dict(start=index * 2.5, end=(index + 1) * 2.5, text='작업 전에는 장비 상태를 먼저 확인합니다.')
                        for index in range(24)]
                cues[16]['text'] = '긴 자막에서도 시간 버튼과 문구가 겹치지 않고 원문 전체를 읽을 수 있어야 합니다. ' * 4
                cues[17]['text'] = '첫 번째 줄입니다.\n두 번째 줄입니다.'
                store.complete('review-' + suffix, cues)
            store.finish_batch(batch_id)
            yield
    app.router.lifespan_context = bootstrap
    runner = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=int(port), log_level='warning',
                                           access_log=False, timeout_graceful_shutdown=3))

    # 검사 스크립트가 끝날 때 서버를 정상 종료시키는 QA 전용 경로.
    @app.post('/api/qa/shutdown')
    def shutdown():
        runner.should_exit = True
        return {'stopping': True}
    runner.run()


def run(measure_only=False):
    from support.browser import (free_port, javascript_exceptions, launch_chrome, save_screenshot, start_server,
                                 wait_for_file)
    checks = []
    measurements = []
    artifacts = ROOT / '.state/review-layout'
    artifacts.mkdir(parents=True, exist_ok=True)
    label = 'before' if measure_only else 'after'
    with tempfile.TemporaryDirectory(prefix='bangul-review-browser-') as folder:
        folder = Path(folder)
        port = free_port()
        log = (folder / 'server.log').open('wb')
        server = start_server(__file__, folder, port, log, ROOT)
        browser = cdp = None

        def server_log():
            return (folder / 'server.log').read_text(encoding='utf-8', errors='replace')[-3000:]

        try:
            for _ in range(150):
                if server.poll() is not None:
                    raise RuntimeError(server_log())
                try:
                    urllib.request.urlopen(f'http://127.0.0.1:{port}/api/config', timeout=1).close()
                    break
                except OSError:
                    time.sleep(.1)
            else:
                raise RuntimeError(server_log())
            browser, cdp = launch_chrome(folder / 'profile')
            cdp.call('Page.enable')
            cdp.call('Runtime.enable')

            def wait(expression):
                for _ in range(150):
                    if cdp.evaluate(expression):
                        return
                    time.sleep(.1)
                raise AssertionError(expression)

            def check(name, expression):
                assert cdp.evaluate(expression), name
                checks.append(name)

            def shot(name):
                save_screenshot(cdp, artifacts / name)

            # 첫 자막 행의 시간 버튼이 문구 왼쪽에 같은 높이로 붙어 있는지
            aligned = ("(()=>{let row=document.querySelector('#subtitle-body .segment'),"
                       "b=row.querySelector('.cue-jump').getBoundingClientRect(),"
                       "t=row.querySelector('textarea,.segment-text').getBoundingClientRect();"
                       "return b.right<=t.left&&Math.abs(b.top-t.top)<=4&&b.width>=100})()")
            no_overflow = ("document.documentElement.scrollWidth<=innerWidth+1&&"
                           "document.getElementById('subtitle-body').scrollWidth<="
                           "document.getElementById('subtitle-body').clientWidth+1")
            for width, height in ((1366, 768), (1024, 600), (390, 844)):
                cdp.call('Emulation.setDeviceMetricsOverride',
                         {'width': width, 'height': height, 'deviceScaleFactor': 1, 'mobile': False})
                cdp.call('Page.navigate', {'url': f'http://127.0.0.1:{port}/'})
                wait("Boolean(window.AnalysisUI&&state.result?.job.state==='completed'&&"
                     "document.querySelectorAll('#subtitle-body .segment').length===24&&"
                     "document.getElementById('review-video').readyState>=1)")
                cdp.evaluate("document.fonts.ready")
                cdp.evaluate("document.querySelector('.results').scrollIntoView({block:'start'});"
                             "document.getElementById('subtitle-body').scrollTop=0")
                # 영상은 기본으로 펼쳐져 있다(2026-11-01 사용자 결정). 자막 밀도 기준은 접은 배치로 잰다.
                check(f'{width}: default expanded and accessible',
                      "!document.getElementById('player-content').hidden&&"
                      "document.getElementById('player-toggle').getAttribute('aria-expanded')==='true'&&"
                      "document.getElementById('player-toggle').textContent==='영상 접기'")
                cdp.evaluate("document.getElementById('player-toggle').click()")
                # 자막 영역 안에 위아래가 다 보이는 자막 수 등 화면 측정값
                measurements.append(cdp.evaluate(
                    "(()=>{let body=document.getElementById('subtitle-body'),r=body.getBoundingClientRect();"
                    "return {width:innerWidth,height:innerHeight,body_height:r.height,"
                    "fully_visible:[...body.querySelectorAll('.segment')].filter(el=>{let b=el.getBoundingClientRect();"
                    "return b.top>=r.top&&b.bottom<=r.bottom}).length,"
                    "player_collapsed:document.getElementById('player-content').hidden}})()"))
                shot(f'{label}-{width}.png')
                if measure_only:
                    continue
                minimum = {1366: 7, 1024: 3, 390: 6}[width]
                assert measurements[-1]['fully_visible'] >= minimum, measurements[-1]
                checks.append(f'{width}: at least {minimum} full cues visible')
                check(f'{width}: format and text tool controls removed',
                      "!document.querySelector('#tab-txt,#tab-srt,#tab-vtt,#tab-smi,[data-review-tool],"
                      "#review-tool-popover')")
                check(f'{width}: entire toolbar and metadata rows removed',
                      "!document.querySelector('.result-toolbar,.result-meta,#result-model,#edit-state')&&"
                      "document.querySelector('.result-top .view-controls')?.children.length===3&&"
                      "document.querySelector('.result-top .file-navigation')!==null")
                check(f'{width}: collapsed by toggle and accessible',
                      "document.getElementById('player-content').hidden&&"
                      "getComputedStyle(document.getElementById('player-content')).display==='none'&&"
                      "document.getElementById('player-toggle').getAttribute('aria-expanded')==='false'&&"
                      "document.getElementById('player-toggle').textContent==='영상 펼치기'")
                check(f'{width}: time left, text right', aligned)
                check(f'{width}: no horizontal overflow', no_overflow)
                check(f'{width}: explicit newlines preserved',
                      "document.querySelectorAll('#subtitle-body .segment-text')[17].textContent===state.result.segments[17].saved_text&&"
                      "getComputedStyle(document.querySelector('.segment-text')).whiteSpace==='pre-wrap'")
                check(f'{width}: long text preserved and wraps',
                      "(()=>{let text=document.querySelectorAll('#subtitle-body .segment-text')[16];"
                      "return text.textContent===state.result.segments[16].saved_text&&"
                      "text.scrollWidth<=text.clientWidth+1})()")
                cdp.evaluate("document.querySelectorAll('#subtitle-body .segment')[16].scrollIntoView({block:'start'})")
                shot(f'long-{width}.png')
                cdp.evaluate("document.getElementById('subtitle-body').scrollTop=0")
                cdp.evaluate("renderResult()")
                check(f'{width}: same video refresh stays collapsed', "document.getElementById('player-content').hidden")
                cdp.evaluate("document.querySelectorAll('#subtitle-body .cue-jump')[4].click()")
                wait("!document.getElementById('review-video').paused&&"
                     "Math.abs(document.getElementById('review-video').currentTime-10)<1")
                check(f'{width}: cue click reveals and seeks',
                      "!document.getElementById('player-content').hidden&&"
                      "document.getElementById('player-toggle').getAttribute('aria-expanded')==='true'")
                cdp.evaluate("document.getElementById('player-toggle').click()")
                check(f'{width}: collapse pauses without unloading',
                      "document.getElementById('player-content').hidden&&"
                      "document.getElementById('review-video').paused&&"
                      "document.getElementById('review-video').readyState>=1")
                cdp.evaluate("document.getElementById('player-toggle').click();renderResult()")
                check(f'{width}: explicit expand survives refresh', "!document.getElementById('player-content').hidden")
                cdp.evaluate("document.getElementById('player-toggle').click()")
                # 실제 다운로드 버튼으로 받은 파일 내용을 확인한다.
                for fmt, encoding in (('txt', 'utf-8'), ('srt', 'utf-8'), ('vtt', 'utf-8'), ('smi', 'utf-8'),
                                      ('smi', 'cp949')):
                    downloads = folder / f'downloads-{width}-{fmt}-{encoding}'
                    downloads.mkdir()
                    cdp.call('Browser.setDownloadBehavior', {'behavior': 'allow', 'downloadPath': str(downloads)})
                    cdp.evaluate(f"document.getElementById('smi-encoding').value='{encoding}';"
                                 "document.getElementById('download-toggle').click();"
                                 f"document.getElementById('download-{fmt}').click()")
                    files = wait_for_file(downloads, '*.' + fmt, f'{width}: {fmt} download missing')
                    text = files[0].read_text(encoding=encoding)
                    assert '작업 전에는 장비 상태를 먼저 확인합니다.' in text, fmt
                    if fmt == 'srt':
                        assert '00:00:00,000 --> 00:00:02,500' in text
                    if fmt == 'vtt':
                        assert text.startswith('WEBVTT')
                    if fmt == 'smi':
                        assert '<sami>' in text.lower()
                    checks.append(f'{width}: {fmt} {encoding} actual download')
                cdp.evaluate("document.getElementById('edit').click();"
                             "window.qaInput=document.querySelector('#subtitle-body textarea');"
                             "window.qaOriginal=qaInput.value;qaInput.value='편집 중인 한글 초안';"
                             "qaInput.dispatchEvent(new Event('input',{bubbles:true}));"
                             "qaInput.focus();qaInput.setSelectionRange(3,6);"
                             "qaInput.dispatchEvent(new CompositionEvent('compositionstart',{data:'한'}))")
                check(f'{width}: edit text starts beside time', aligned)
                cdp.evaluate("document.getElementById('player-toggle').click();"
                             "document.getElementById('player-toggle').click()")
                check(f'{width}: toggle keeps draft, cursor and IME node',
                      "document.querySelector('#subtitle-body textarea')===qaInput&&"
                      "qaInput.value==='편집 중인 한글 초안'&&qaInput.selectionStart===3&&qaInput.selectionEnd===6&&"
                      "qaInput.dataset.composing==='true'&&dirty()")
                cdp.evaluate("window.qaScroll=document.getElementById('subtitle-body').scrollTop;"
                             "document.getElementById('summary-toggle').click();"
                             "document.getElementById('summary-toggle').click();"
                             "document.getElementById('chapters-toggle').click();"
                             "document.getElementById('chapters-toggle').click()")
                check(f'{width}: overview keeps draft, cursor, IME and review position',
                      "qaInput.isConnected&&qaInput.value==='편집 중인 한글 초안'&&qaInput.selectionStart===3&&"
                      "qaInput.selectionEnd===6&&qaInput.dataset.composing==='true'&&"
                      "Math.abs(document.getElementById('subtitle-body').scrollTop-qaScroll)<2&&"
                      "document.getElementById('player-content').hidden")
                check(f'{width}: edit no overflow', no_overflow)
                shot(f'edit-{width}.png')
                cdp.evaluate("qaInput.dispatchEvent(new CompositionEvent('compositionend'));qaInput.value=qaOriginal;"
                             "qaInput.dispatchEvent(new Event('input',{bubbles:true}));"
                             "document.getElementById('cancel').click();"
                             "document.getElementById('player-toggle').click();"
                             "selectJob(state.result.job.id==='review-a'?'review-b':'review-a')")
                wait("state.result?.job.id===state.selected&&"
                     "document.getElementById('review-video').readyState>=1")
                check(f'{width}: video switch resets to expanded',
                      "!document.getElementById('player-content').hidden&&"
                      "document.getElementById('review-video').paused")
            if not measure_only:
                cdp.evaluate("document.getElementById('edit').click();"
                             "let input=document.querySelector('#subtitle-body textarea');input.value='저장 동작 회귀 검사입니다.';"
                             "input.dispatchEvent(new Event('input',{bubbles:true}));"
                             "document.getElementById('save').click()")
                wait("!state.editing&&state.result?.segments[0].saved_text==='저장 동작 회귀 검사입니다.'")
                check('edit and save work without metadata row',
                      "!dirty()&&document.querySelector('#subtitle-body .segment-text').textContent==="
                      "'저장 동작 회귀 검사입니다.'")
                check('saved text is used by downloads',
                      "(async()=>{let response=await fetch(appURL('/api/videos/'+state.selected+'/download?format=txt'));"
                      "return (await response.text()).includes('저장 동작 회귀 검사입니다.')})()")
                # 격리된 작업 공간에서 실제 오디오·영상 파일로 진짜 업로드 처리를 거친다.
                cdp.evaluate("(async()=>{let source=await fetch(appURL('/api/videos/review-a/source'));"
                             "let file=new File([await source.blob()],'새로 등록한 영상.mp4',{type:'video/mp4'});"
                             "await openBatch('');await uploadFiles([{file,path:file.name}]);})()")
                wait("state.batch?.jobs.length===1&&state.result?.job.name==='새로 등록한 영상.mp4'&&"
                     "document.getElementById('review-video').readyState>=1")
                check('new upload starts expanded',
                      "!document.getElementById('player-content').hidden&&"
                      "document.getElementById('player-toggle').textContent==='영상 접기'")
            exceptions = javascript_exceptions(cdp)
            assert not exceptions, exceptions
            output = {'checks': checks, 'measurements': measurements, 'javascript_exceptions': len(exceptions)}
            (artifacts / f'{label}.json').write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding='utf-8')
            print(json.dumps(output, ensure_ascii=False), flush=True)
        finally:
            if cdp:
                cdp.close()
            if browser and browser.poll() is None:
                browser.terminate()
                browser.wait(timeout=10)
            if server.poll() is None:
                # QA 종료 경로로 정상 종료를 먼저 시도하고, 안 되면 강제로 끝낸다.
                try:
                    config = json.load(urllib.request.urlopen(f'http://127.0.0.1:{port}/api/config', timeout=2))
                    request = urllib.request.Request(f'http://127.0.0.1:{port}/api/qa/shutdown', data=b'',
                                                     headers={'X-Workspace-Token': config['token']})
                    urllib.request.urlopen(request, timeout=2).close()
                    server.wait(timeout=10)
                except (OSError, subprocess.TimeoutExpired):
                    server.terminate()
                    server.wait(timeout=5)
            log.close()


if __name__ == '__main__':
    if '--serve' in sys.argv:
        serve(sys.argv[2], sys.argv[3])
    else:
        run('--measure-only' in sys.argv)
