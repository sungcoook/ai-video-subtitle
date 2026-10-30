"""통합 검수 화면의 목차·전체 요약 표시를 격리된 Chrome 으로 검사한다(CDP).

- 목차·요약 패널은 서로 배타적으로 열리고 Esc·닫기로 원래 버튼·검수 위치로 돌아가며, 스크롤 영역은 하나뿐이다.
- 목차 제목은 자기 자막(소유 자막)으로 이어지고, 목차 이동은 재생/일시정지 상태를 바꾸지 않는다.
- 요약의 실행 중·대기·실패·취소·재시도, 단계별 진행 문구, 예전(legacy) 요약의 일반 글자 표시를 확인한다.
- 편집 중 초안·구간 재인식 후보·늦게 도착한 응답·저장 후 무효화가 영상 한 개 단위로 올바르게 동작한다.
- 화면 이동·새로 고침만으로는 모델을 부르지 않고, 명시적 요약 새로 고침은 목차 메모 2번 + 최종 합성 1번만 부른다.
서버는 결정적인 모델 대역(test_analysis.Model·test_analysis_topics.Embedding·summary_fixtures.answer)으로
목차와 전체 요약을 만든다. 예전 형식·오류 응답은 브라우저의 api 함수를 바꿔치기해 넣는다.
사용법: `python run_analysis_browser.py` (검사), `--serve <폴더> <포트>` (합성 서버만 실행 — Playwright spec 이 쓴다).
"""
import asyncio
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
    """목차 분석·전체 요약까지 끝난 합성 영상 2개(browser-a·browser-b)를 가진 서버를 띄운다."""
    import av
    import numpy as np
    import uvicorn
    from backend.app.main import create_app
    from backend.app.config import Settings
    from test_analysis import Model
    from test_analysis_topics import Embedding
    # 모델 호출 횟수. '/api/qa/model-calls' 로 검사 스크립트가 읽는다.
    model_calls = []

    class BrowserModel(Model):
        """목차 분석은 test_analysis.Model, 요약 스키마는 summary_fixtures.answer 로 답하는 모델 대역."""
        def __init__(self, settings):
            super().__init__(settings)
            self.embedding = Embedding([[1., 0.], [0., 1.]])

        def generate(self, prompt, schema, check):
            model_calls.append(1)
            summary = bool({'selected', 'summary', 'note'} & set(schema['properties']))
            result = {} if summary else super().generate(prompt, schema, check)
            if summary:
                from summary_fixtures import answer
                result = answer(prompt, schema)
            if 'titles' in result:
                for index, item in enumerate(result['titles'], 1):
                    item['title'] = '작업 준비' if index == 1 else '작업 후 정리'
            return result

    folder = Path(folder)
    source = folder / 'fixture.mp4'
    # 오디오 없는 60초 검은 화면 영상(재생·이동 검사용)
    with av.open(str(source), 'w') as output:
        stream = output.add_stream('libx264', rate=1)
        stream.width = 160
        stream.height = 90
        stream.pix_fmt = 'yuv420p'
        for _ in range(60):
            frame = av.VideoFrame.from_ndarray(np.zeros((90, 160, 3), dtype=np.uint8), format='rgb24')
            for packet in stream.encode(frame):
                output.mux(packet)
        for packet in stream.encode():
            output.mux(packet)
    app = create_app(Settings(root=folder), model_factory=lambda _: None, analysis_factory=BrowserModel,
                     summary_factory=BrowserModel, summary_auto_enabled=True)
    original = app.router.lifespan_context

    # 앱이 뜬 직후(lifespan 안에서) 자막 완료 → 목차 분석 요청 → 요약 복구 → 큐가 빌 때까지 기다린다.
    @asynccontextmanager
    async def bootstrap(application):
        async with original(application):
            store = application.state.store
            batch_id = store.register([dict(id='browser-' + suffix, name='합성 영상.mp4', relative_path='합성 영상.mp4',
                                            path=source, digest=suffix * 64, duration=60) for suffix in ('a', 'b')])
            store.start(batch_id, 'turbo')
            for suffix in ('a', 'b'):
                job_id = 'browser-' + suffix
                store.complete(job_id, [dict(start=2, end=20, text='작업 전 장비를 점검합니다.'),
                                        dict(start=25, end=50, text='작업 후 도구를 정리합니다.')])
            store.finish_batch(batch_id)
            for suffix in ('a', 'b'):
                application.state.analyses.request('browser-' + suffix)
            application.state.summaries.recover()
            await asyncio.to_thread(application.state.worker.queue.join)
            yield
    app.router.lifespan_context = bootstrap
    runner = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=int(port), log_level='warning',
                                           access_log=False, timeout_graceful_shutdown=3))

    @app.get('/api/qa/model-calls')
    def calls():
        return {'count': len(model_calls)}

    # 검사 스크립트가 끝날 때 서버를 정상 종료시키는 QA 전용 경로.
    @app.post('/api/qa/shutdown')
    def shutdown():
        runner.should_exit = True
        return {'stopping': True}
    runner.run()


def run():
    from support.browser import free_port, javascript_exceptions, launch_chrome, save_screenshot, start_server
    checks = []
    (ROOT / '.state').mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='bangul-analysis-browser-') as folder:
        folder = Path(folder)
        port = free_port()
        log = (folder / 'server.log').open('wb')
        server = start_server(__file__, folder, port, log, ROOT)
        browser = cdp = None
        try:
            for _ in range(150):
                try:
                    urllib.request.urlopen(f'http://127.0.0.1:{port}/api/config', timeout=1)
                    break
                except OSError:
                    time.sleep(.1)
            else:
                raise RuntimeError(log.name + ' server startup failed')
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

            def model_call_count():
                return cdp.evaluate("(async()=>await api('/api/qa/model-calls'))()")['count']

            for width, height in ((1366, 768), (1024, 600), (390, 844)):
                cdp.call('Emulation.setDeviceMetricsOverride',
                         {'width': width, 'height': height, 'deviceScaleFactor': 1, 'mobile': False})
                cdp.call('Page.navigate', {'url': f'http://127.0.0.1:{port}/'})
                wait("Boolean(window.AnalysisUI&&window.WholeSummaryUI&&state.result?.job.state==='completed'&&"
                     "document.querySelectorAll('#chapter-list button').length===2&&"
                     "document.getElementById('whole-summary-version').textContent.includes('자동 생성 초안')&&"
                     "document.getElementById('review-video').readyState>=1)")
                if width == 1366:
                    # 첫 화면까지의 모델 호출 수. 이후 화면 이동·새로 고침만으로는 늘지 않아야 한다.
                    initial_calls = model_call_count()
                cdp.evaluate("document.querySelector('.results').scrollIntoView({block:'start'})")
                save_screenshot(cdp, ROOT / f'.state/unified-review-{width}.png')
                cdp.evaluate("document.getElementById('chapters-toggle').click()")
                check(f'{width}: overview panels are exclusive and accessible',
                      "document.getElementById('whole-summary').hidden&&"
                      "!document.getElementById('chapter-navigation').hidden&&"
                      "document.getElementById('chapters-toggle').getAttribute('aria-expanded')==='true'&&"
                      "!document.querySelector('#analysis-panel details')")
                cdp.evaluate("document.querySelector('#chapter-navigation .overview-close').focus();"
                             "document.querySelector('#chapter-navigation .overview-close')"
                             ".dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))")
                check(f'{width}: Escape closes panel and restores button focus',
                      "document.getElementById('chapter-navigation').hidden&&"
                      "document.activeElement.id==='chapters-toggle'&&"
                      "document.activeElement.getAttribute('aria-expanded')==='false'")
                cdp.evaluate("document.getElementById('chapters-toggle').click()")
                check(f'{width}: chapters open beside subtitles',
                      "!document.getElementById('chapter-navigation').hidden&&"
                      "!document.getElementById('subtitle-body').hidden&&"
                      "document.querySelectorAll('#subtitle-rows .segment').length===2")
                check(f'{width}: no page horizontal overflow', "document.documentElement.scrollWidth<=innerWidth+1")
                # 패널마다 따로 스크롤하지 않고 자막 영역 하나만 스크롤한다.
                check(f'{width}: one scroll area',
                      "['analysis-panel','whole-summary','chapter-navigation','chapter-list','whole-summary-content',"
                      "'subtitle-rows'].every(id=>!['auto','scroll'].includes("
                      "getComputedStyle(document.getElementById(id)).overflowY))")
                check(f'{width}: summary collapsed by default',
                      "document.getElementById('whole-summary').hidden&&"
                      "document.getElementById('summary-toggle').getAttribute('aria-expanded')==='false'")
                check(f'{width}: no analysis tab',
                      "!document.getElementById('view-analysis')&&"
                      "!document.querySelector('.analysis-view-tabs')&&"
                      "document.querySelector('.result-top h2').textContent==='자막 검토'")
                check(f'{width}: chapter headings map to owned cues',
                      "(()=>{let headings=[...document.querySelectorAll('.transcript-chapter')];"
                      "return headings.length===2&&"
                      "headings.every(h=>h.nextElementSibling.dataset.segment===h.dataset.firstCue)&&"
                      "headings[0].textContent.includes('작업 준비')&&headings[1].textContent.includes('작업 후 정리')})()")
                cdp.evaluate("document.getElementById('review-video').pause();"
                             "document.querySelectorAll('#chapter-list button')[1].click()")
                wait("!document.getElementById('review-video').seeking&&"
                     "Math.abs(document.getElementById('review-video').currentTime-25)<.2")
                check(f'{width}: pause preserved', "document.getElementById('review-video').paused")
                check(f'{width}: active chapter',
                      "document.querySelectorAll('#chapter-list button')[1].getAttribute('aria-current')==='true'")
                cdp.evaluate("(async()=>{await document.getElementById('review-video').play();"
                             "document.querySelector('#chapter-list button').click()})()")
                wait("!document.getElementById('review-video').seeking&&"
                     "document.getElementById('review-video').currentTime<5")
                check(f'{width}: playback preserved', "!document.getElementById('review-video').paused")
                cdp.evaluate("document.getElementById('review-video').pause();"
                             "document.getElementById('download-toggle').click()")
                check(f'{width}: analysis downloads ready',
                      "!document.getElementById('download-analysis-txt').disabled&&"
                      "!document.getElementById('download-analysis-zip').disabled")
                check(f'{width}: batch analysis action',
                      "Boolean(document.querySelector('[data-batch-format=analysis]'))")
                check(f'{width}: titles without chapter summaries',
                      "!document.getElementById('analysis-summary')&&"
                      "!document.getElementById('analysis-keywords')&&"
                      "document.querySelectorAll('#chapter-list button').length===2&&"
                      "document.querySelectorAll('.chapter-summary,.chapter-subtopics').length===0")
                check(f'{width}: km101 ready', "!document.getElementById('download-analysis-km101').disabled")
                check(f'{width}: review actions stay available',
                      "!document.getElementById('edit').disabled&&!document.getElementById('compare').disabled")
                cdp.evaluate("setDownloadMenu(false);document.querySelector('.results').scrollIntoView({block:'start'})")
                if width < 480:
                    cdp.evaluate("document.getElementById('player-toggle').click()")
                    check('mobile player collapses without unloading media',
                          "document.getElementById('player-content').hidden&&"
                          "document.getElementById('review-video').readyState>=1")
                save_screenshot(cdp, ROOT / f'.state/analysis-ui-{width}.png')
            # 편집 중 초안을 만들어 두고, 이후 요약·목차 상태가 바뀌어도 이 textarea 가 유지되는지 계속 본다.
            cdp.evaluate("document.getElementById('edit').click();"
                         "window.qaTextarea=document.querySelector('#subtitle-body textarea');"
                         "window.qaOriginal=qaTextarea.value;qaTextarea.value='초안 유지 검사';"
                         "qaTextarea.dispatchEvent(new Event('input',{bubbles:true}));"
                         "document.getElementById('summary-toggle').click()")
            check('draft stays connected while summary is open',
                  "qaTextarea.isConnected&&qaTextarea.value==='초안 유지 검사'&&"
                  "dirty()&&!document.getElementById('subtitle-body').hidden")
            check('whole summary uses actual transcript and saved version',
                  "document.getElementById('whole-summary-content').textContent.includes('작업 후 도구를 정리합니다')&&"
                  "document.getElementById('whole-summary-version').textContent.includes('자동 생성 초안')&&"
                  "document.getElementById('summary-generate').disabled")
            save_screenshot(cdp, ROOT / '.state/whole-summary-completed.png')
            # 진짜 api 를 qaApi 로 보관하고, 이후 api 를 바꿔치기해 요약·분석의 여러 응답 상태를 흉내 낸다.
            cdp.evaluate("(async()=>{window.qaApi=api;"
                         "window.qaStatus=await qaApi('/api/videos/'+state.selected+'/analysis');"
                         "window.qaSummary=await qaApi('/api/videos/'+state.selected+'/summary');"
                         "api=async(path,options)=>path.endsWith('/summary')&&"
                         "!options?{...qaSummary,status:'running',phase:'reducing',available:false,result:null}"
                         ":qaApi(path,options);"
                         "await WholeSummaryUI.refresh()})()")
            check('summary running status leaves chapters and draft usable',
                  "document.getElementById('whole-summary-state').textContent==='작성 중'&&"
                  "document.getElementById('whole-summary-status').textContent.includes('목차별 요약')&&"
                  "!document.getElementById('summary-cancel').hidden&&qaTextarea.isConnected&&"
                  "document.querySelectorAll('.transcript-chapter').length===2&&"
                  "!document.getElementById('download-analysis-km101').disabled")
            cdp.evaluate("(async()=>{api=async(path,options)=>path.endsWith('/analysis')&&"
                         "!options?{...qaStatus,result:{...qaStatus.result,analysis_id:'qa-review-warning',"
                         "diagnostics:[{code:'semantic_boundaries',"
                         "refinement:{adjustments:[{boundary:1,status:'needs_review'}]}},"
                         "{code:'title_scope',chapters:[{chapter_id:'chapter-002',needs_review:true}]}]}}"
                         ":qaApi(path,options);"
                         "await AnalysisUI.refresh()})()")
            check('chapter review warning is visible and accessible',
                  "document.getElementById('analysis-version').textContent.includes('1개 목차 시작·제목 검토 필요')&&"
                  "document.querySelectorAll('#chapter-list button')[1].title.includes('시작 지점')&&"
                  "document.querySelectorAll('#chapter-list button')[1].getAttribute('aria-label').includes('대표')")
            check('quality warning preserves successful analysis and downloads',
                  "!document.getElementById('analysis-status').classList.contains('error')&&"
                  "!document.getElementById('download-analysis-txt').disabled&&"
                  "document.querySelectorAll('.transcript-chapter').length===2&&qaTextarea.isConnected")
            cdp.evaluate("(async()=>{api=qaApi;await AnalysisUI.refresh()})()")
            # 계층 요약 단계(목차 구간 요약 → 목차 요약 합치기 → 최종 요약)마다 진행 문구가 바뀌는지
            for phase, progress, label in (
                    ('chapter_summary', dict(chapter_index=2, chapter_count=3, chunk_index=1, chunk_count=2),
                     '2/3번째 목차'),
                    ('chapter_reducing', dict(chapter_index=2, chapter_count=3, group_index=1, group_count=2),
                     '구간 요약을 합치'),
                    ('summary', {}, '모든 목차의 내용')):
                payload = json.dumps(dict(status='running', phase=phase, progress=progress, available=False,
                                          result=None), ensure_ascii=False)
                cdp.evaluate("(async()=>{api=async(path,options)=>path.endsWith('/summary')&&"
                             "!options?{...qaSummary,..." + payload + "}:qaApi(path,options);"
                             "await WholeSummaryUI.refresh()})()")
                check('hierarchy progress ' + phase,
                      "document.getElementById('whole-summary-status').textContent.includes("
                      + json.dumps(label) + ")&&qaTextarea.isConnected")
            cdp.evaluate("(async()=>{api=async(path,options)=>path.endsWith('/summary')&&"
                         "!options?{...qaSummary,status:'failed',phase:'failed',available:false,result:null,"
                         "error:'격리 요약 실패'}:qaApi(path,options);"
                         "await WholeSummaryUI.refresh()})()")
            check('summary failure offers retry without blocking review',
                  "document.getElementById('whole-summary-state').textContent==='작성 실패'&&"
                  "!document.getElementById('summary-generate').disabled&&"
                  "document.getElementById('summary-generate').textContent.includes('다시 시도')&&"
                  "qaTextarea.isConnected&&document.querySelectorAll('#chapter-list button').length===2")
            cdp.evaluate("window.qaRetry=0;api=async(path,options)=>path.endsWith('/summary')&&"
                         "options?.method==='POST'?(qaRetry++,qaSummary):qaApi(path,options);"
                         "document.getElementById('summary-generate').click()")
            wait("qaRetry===1&&document.getElementById('summary-generate').disabled")
            check('retry button requests only the selected whole summary',
                  "qaRetry===1&&document.getElementById('whole-summary-version').textContent.includes('자동 생성 초안')&&"
                  "qaTextarea.isConnected")
            cdp.evaluate("(async()=>{api=async(path,options)=>path.endsWith('/summary')&&"
                         "!options?{...qaSummary,status:'queued',phase:'waiting_worker',available:false,result:null}"
                         ":qaApi(path,options);"
                         "await WholeSummaryUI.refresh()})()")
            check('queued summary displays waiting without hiding captions',
                  "document.getElementById('whole-summary-state').textContent==='대기 중'&&"
                  "!document.getElementById('summary-cancel').hidden&&qaTextarea.isConnected")
            cdp.evaluate("window.qaCancel=0;api=async(path,options)=>path.endsWith('/summary/cancel')&&"
                         "options?.method==='POST'?(qaCancel++,{...qaSummary,status:'cancelled',available:false,"
                         "result:null}):qaApi(path,options);"
                         "document.getElementById('summary-cancel').click()")
            wait("qaCancel===1&&document.getElementById('whole-summary-state').textContent==='취소됨'")
            check('summary cancel preserves chapter download and draft',
                  "qaTextarea.isConnected&&!document.getElementById('download-analysis-km101').disabled&&"
                  "!document.getElementById('summary-generate').disabled")
            # 새 요약이 없고 예전(legacy) 분석 결과의 요약 글자만 있는 경우. HTML 이 섞여도 글자로만 보여야 한다.
            cdp.evaluate("(async()=>{api=async(path,options)=>path.endsWith('/summary')&&"
                         "!options?{...qaSummary,status:'unavailable',available:false,result:null,freshness:'none'}"
                         ":path.endsWith('/analysis')&&"
                         "!options?{...qaStatus,result:{...qaStatus.result,"
                         "summary:('저장된 전체 자막에 근거한 요약입니다.\\n\\n').repeat(80)+'<img src=x onerror=alert(1)>'}}"
                         ":qaApi(path,options);"
                         "await AnalysisUI.refresh();await WholeSummaryUI.refresh()})()")
            check('legacy summary is plain text and preserves paragraphs',
                  "document.getElementById('whole-summary-content').textContent.includes('<img')&&"
                  "!document.querySelector('#whole-summary img')&&"
                  "getComputedStyle(document.getElementById('whole-summary-content')).whiteSpace==='pre-wrap'")
            check('legacy summary warns about unsaved edits',
                  "document.getElementById('whole-summary-state').textContent.includes('미저장')&&"
                  "qaTextarea.isConnected")
            save_screenshot(cdp, ROOT / '.state/unified-summary-long.png')
            # 초안 textarea 위에 900px 공간을 넣어 스크롤한 뒤, 요약을 열고 닫아도 검수 위치가 돌아오는지 본다.
            cdp.evaluate("document.getElementById('summary-toggle').click();"
                         "window.qaSpacer=document.createElement('div');qaSpacer.style.height='900px';"
                         "document.getElementById('subtitle-rows').prepend(qaSpacer);"
                         "let body=document.getElementById('subtitle-body');"
                         "body.scrollTop+=qaTextarea.getBoundingClientRect().top-body.getBoundingClientRect().top;"
                         "window.qaOffset=qaTextarea.getBoundingClientRect().top-body.getBoundingClientRect().top;"
                         "document.getElementById('summary-toggle').click()")
            check('summary shortcut opens at summary',
                  "!document.getElementById('whole-summary').hidden&&"
                  "document.getElementById('whole-summary').getBoundingClientRect().top>="
                  "document.getElementById('subtitle-body').getBoundingClientRect().top-2")
            cdp.evaluate("document.getElementById('summary-toggle').click()")
            check('closing summary restores review position and draft node',
                  "Math.abs(qaTextarea.getBoundingClientRect().top-"
                  "document.getElementById('subtitle-body').getBoundingClientRect().top-qaOffset)<2&&"
                  "document.querySelector('#subtitle-body textarea')===qaTextarea")
            cdp.evaluate("document.getElementById('summary-toggle').click();"
                         "document.querySelector('#whole-summary .overview-close').click()")
            wait("document.getElementById('whole-summary').hidden&&"
                 "document.getElementById('summary-toggle').getAttribute('aria-expanded')==='false'")
            check('summary close button also restores review position',
                  "Math.abs(qaTextarea.getBoundingClientRect().top-"
                  "document.getElementById('subtitle-body').getBoundingClientRect().top-qaOffset)<2")
            cdp.evaluate("(async()=>{api=async(path,options)=>path.endsWith('/analysis')&&"
                         "!options?{...qaStatus,status:'failed',available:false,result:null,error:'격리 검사 실패'}"
                         ":qaApi(path,options);"
                         "await AnalysisUI.refresh()})()")
            check('analysis failure leaves review and summary scaffold usable',
                  "qaTextarea.isConnected&&!document.getElementById('subtitle-body').hidden&&"
                  "!document.getElementById('summary-toggle').disabled&&"
                  "document.querySelectorAll('.transcript-chapter').length===0&&"
                  "document.getElementById('chapter-count').textContent.includes('실패')")
            # 원래 api·초안으로 되돌린 뒤 첫 자막 시작 시각을 3초로 바꾸는 구조 편집을 적용한다.
            cdp.evaluate("(async()=>{api=qaApi;await AnalysisUI.refresh();await WholeSummaryUI.refresh();"
                         "qaSpacer.remove();qaTextarea.value=qaOriginal;"
                         "qaTextarea.dispatchEvent(new Event('input',{bubbles:true}));"
                         "SegmentEditor.timeEdit(state.result.segments[0].id);"
                         "let dialog=document.querySelector('.segment-dialog');"
                         "dialog.querySelector('[aria-label=\"시작 시각\"]').value='00:00:03.000';"
                         "dialog.querySelector('[aria-label=\"시간 수정 미리보기\"]').click();"
                         "dialog.querySelector('.edit-preview button').click()})()")
            check('time edit suppresses outdated ownership headings and navigation',
                  "SegmentEditor.structureChanged()&&"
                  "document.querySelectorAll('.transcript-chapter').length===0&&"
                  "[...document.querySelectorAll('#chapter-list button')].every(b=>b.disabled)&&"
                  "document.getElementById('analysis-status').textContent.includes('저장 후')")
            check('editor gaps remain inside cue container',
                  "[...document.querySelectorAll('.segment-gap')].every(row=>row.parentElement.id==='subtitle-rows')")
            cdp.evaluate("SegmentEditor.undo()")
            check('undo restores chapter headings',
                  "!SegmentEditor.structureChanged()&&"
                  "document.querySelectorAll('.transcript-chapter').length===2")
            # 구간 재인식 요청에 바로 완료된 후보를 돌려주게 한다.
            cdp.evaluate("api=async(path,options)=>path.endsWith('/clip-retry')&&"
                         "options?.method==='POST'?{id:'qa-clip',status:'completed',"
                         "result:{candidate:'다시 인식한 후보',context:'앞뒤 음성 인식 내용'}}:qaApi(path,options);"
                         "document.querySelector('[aria-label=\"구간 다시 인식\"]').click()")
            wait("document.querySelector('[aria-label=\"다시 인식한 후보\"]')?.value==='다시 인식한 후보'")
            check('clip candidate is shown without changing draft',
                  "qaTextarea.value===qaOriginal&&"
                  "document.querySelector('.segment-dialog').textContent.includes('앞뒤 음성 인식 내용')")
            cdp.evaluate("document.querySelector('[aria-label=\"후보 미리보기\"]').click();"
                         "document.querySelector('[aria-label=\"확인하고 초안에 적용\"]').click()")
            check('clip candidate applies only after confirmation',
                  "document.querySelector('#subtitle-body textarea').value==='다시 인식한 후보'&&dirty()")
            cdp.evaluate("SegmentEditor.undo();api=qaApi")
            check('clip candidate remains undoable',
                  "document.querySelector('#subtitle-body textarea').value===qaOriginal")
            cdp.evaluate("document.getElementById('cancel').click()")
            # browser-a 의 요약·분석 응답을 붙잡아 둔 채 browser-b 로 옮긴 뒤 풀어 준다(늦은 응답 검사).
            cdp.evaluate("api=async(path,options)=>path==='/api/videos/browser-a/summary'&&"
                         "!options?new Promise(resolve=>window.qaSummaryRelease=()=>resolve({...qaSummary,"
                         "result:{...qaSummary.result,summary:'이전 영상 응답'}}))"
                         ":path==='/api/videos/browser-a/analysis'&&"
                         "!options?new Promise(resolve=>window.qaRelease=()=>resolve({...qaStatus,"
                         "result:{...qaStatus.result,summary:'이전 영상 응답',"
                         "chapters:qaStatus.result.chapters.map(c=>({...c,title:'이전 영상 응답'}))}}))"
                         ":qaApi(path,options);"
                         "AnalysisUI.refresh();WholeSummaryUI.refresh();selectJob('browser-b')")
            wait("state.result?.job.id==='browser-b'&&"
                 "document.querySelectorAll('#chapter-list button').length===2")
            cdp.evaluate("(async()=>{qaRelease();qaSummaryRelease();api=qaApi;"
                         "await new Promise(resolve=>setTimeout(resolve,50))})()")
            check('late response cannot overwrite selected video',
                  "!document.getElementById('subtitle-body').textContent.includes('이전 영상 응답')")
            wait("state.result?.job.id==='browser-b'&&"
                 "document.querySelectorAll('#chapter-list button').length===2")
            check('video switch retains independent analysis',
                  "document.getElementById('analysis-version').textContent.includes('자동 생성 초안')")
            check('video switch collapses overview',
                  "document.getElementById('whole-summary').hidden&&"
                  "document.getElementById('chapter-navigation').hidden")
            # browser-b 자막을 실제로 고쳐 저장하면 목차·다운로드·요약이 '갱신 필요'로 바뀌어야 한다.
            cdp.evaluate("(async()=>{let r=state.result;"
                         "await api('/api/videos/browser-b/subtitles',{method:'PUT',body:JSON.stringify("
                         "{revision:r.job.revision,changes:[{id:r.segments[0].id,text:'수정된 점검 내용입니다.'}]})});"
                         "await loadResult('browser-b');await AnalysisUI.refresh();"
                         "await WholeSummaryUI.refresh()})()")
            check('saved edit invalidates downloads and chapter headings',
                  "document.getElementById('download-analysis-txt').disabled&&"
                  "document.querySelectorAll('#chapter-list button,.transcript-chapter').length===0")
            check('saved edit marks summary as needing refresh',
                  "document.getElementById('whole-summary-state').textContent==='갱신 필요'&&"
                  "!document.getElementById('whole-summary-content').textContent.includes('저장된 전체 자막에 근거한')")
            assert model_call_count() == initial_calls
            checks.append('overview navigation and refresh never invoke inference')
            cdp.evaluate("document.getElementById('summary-generate').click()")
            wait("document.getElementById('whole-summary-version').textContent.includes('자동 생성 초안')&&"
                 "document.getElementById('whole-summary-content').textContent.includes('수정된 점검 내용입니다')")
            check('summary refresh uses saved text and leaves stale chapters independent',
                  "document.getElementById('whole-summary-version').textContent.includes('자동 생성 초안')&&"
                  "document.getElementById('download-analysis-km101').disabled&&"
                  "document.querySelectorAll('.transcript-chapter').length===0")
            assert model_call_count() == initial_calls + 3
            checks.append('explicit summary refresh invokes two chapter notes and one final synthesis')
            exceptions = javascript_exceptions(cdp)
            assert not exceptions, exceptions
            output = ROOT / '.state/analysis-browser.json'
            output.parent.mkdir(exist_ok=True)
            output.write_text(json.dumps({'checks': checks, 'javascript_exceptions': len(exceptions)},
                                         ensure_ascii=False, indent=2), encoding='utf-8')
            print(f'PASS: {len(checks)} browser checks; no JavaScript exceptions', flush=True)
        finally:
            if cdp:
                try:
                    cdp.call('Browser.close')
                except (OSError, EOFError, RuntimeError):
                    pass
                finally:
                    cdp.close()
            try:
                if browser and browser.poll() is None:
                    try:
                        browser.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        browser.kill()
                        browser.wait(timeout=10)
            finally:
                try:
                    if server.poll() is None:
                        # QA 종료 경로로 정상 종료를 먼저 시도하고, 안 되면 강제로 끝낸다.
                        try:
                            config = json.load(urllib.request.urlopen(f'http://127.0.0.1:{port}/api/config',
                                                                      timeout=2))
                            request = urllib.request.Request(f'http://127.0.0.1:{port}/api/qa/shutdown', data=b'',
                                                             headers={'X-Workspace-Token': config['token']})
                            urllib.request.urlopen(request, timeout=2).close()
                            server.wait(timeout=10)
                        except (OSError, subprocess.TimeoutExpired):
                            server.terminate()
                            server.wait(timeout=5)
                finally:
                    log.close()


if __name__ == '__main__':
    if '--serve' in sys.argv:
        serve(sys.argv[2], sys.argv[3])
    else:
        run()
