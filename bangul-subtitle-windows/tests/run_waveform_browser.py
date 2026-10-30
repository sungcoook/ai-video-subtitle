"""처리 중 파형·진행률 표시를 실제 음성 파형과 통제된 인식 진행 상태로 격리된 Chrome 에서 검사한다(CDP).

- 파형은 실제 오디오에서 뽑은 봉우리이고(가짜 봉우리 아님), 회색 바탕 위에 진행 부분만 라임색으로 덮는다.
- 진행률이 바뀌어도 파형 인스턴스를 새로 만들거나 다시 그리지 않고, 애니메이션 값은 단조 증가하며 숫자와 맞는다.
- 목차·제목·요약 단계 표시, 실패·중지·재시도, 오디오 없음·너무 긴 영상·라이브러리 없음의 대체 표시를 확인한다.
- 파일마다 파형 요청은 한 번뿐이고, 처리 중 안내 문구는 자막 영역 가운데에 오며 가로 넘침이 없다.
진행 상태는 브라우저의 state 를 직접 바꿔 흉내 내고(실제 추론 없음), 오디오는 32초 진폭 변조 AAC 를 합성한다.
사용법: `python run_waveform_browser.py` (검사, 결과는 WAVEFORM_QA_ARTIFACTS 또는 .state/waveform-qa),
`--serve <폴더> <포트>` (합성 서버만 실행 — Playwright theme·web_design spec 이 쓴다).
"""
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))


def serve(folder, port):
    """32초 실제 오디오 영상(a·b), 오디오 없는 영상(c), 3시간 초과로 등록한 영상(d)을 가진 서버를 띄운다."""
    import av
    import numpy as np
    import uvicorn
    from backend.app.config import Settings
    from backend.app.main import create_app
    from test_media_probe import media_bytes
    folder = Path(folder)
    source = folder / 'actual-audio.mp4'
    with av.open(str(source), 'w') as out:
        audio = out.add_stream('aac', rate=16000)
        audio.layout = 'mono'
        video = out.add_stream('libx264', rate=1)
        video.width = 160
        video.height = 90
        video.pix_fmt = 'yuv420p'
        for _ in range(32):
            frame = av.VideoFrame.from_ndarray(np.zeros((90, 160, 3), np.uint8), format='rgb24')
            for packet in video.encode(frame):
                out.mux(packet)
        for packet in video.encode():
            out.mux(packet)
        seconds = np.arange(16000 * 32) / 16000
        # 알려진 복잡한 진폭 변화. 실제 오디오 샘플이며 가짜 봉우리 값이 아니다. 7초마다 0.65초는 거의 무음.
        envelope = (.2 + .65 * np.sin(seconds * 1.7) ** 2) * (.2 + .8 * np.sin(seconds * 13) ** 2)
        envelope *= np.where(seconds % 7 < .65, .015, 1)
        tone = .7 * np.sin(2 * np.pi * 213 * seconds) + .25 * np.sin(2 * np.pi * 417 * seconds)
        samples = (envelope * tone).astype(np.float32)
        frame = av.AudioFrame.from_ndarray(samples.reshape(1, -1), format='fltp', layout='mono')
        frame.sample_rate = 16000
        for packet in audio.encode(frame):
            out.mux(packet)
        for packet in audio.encode():
            out.mux(packet)
    no_audio = folder / 'no-audio.mp4'
    no_audio.write_bytes(media_bytes(audio=False))
    app = create_app(Settings(root=folder), model_factory=lambda _: None)
    original = app.router.lifespan_context
    videos = [('a', '수자원 AI 전략.mp4', source, 32), ('b', '현장 안전교육.mp4', source, 32),
              ('c', '오디오 없는 파일.mp4', no_audio, 1), ('d', '3시간 초과 영상.mp4', source, 10801)]

    # 앱이 뜬 직후(lifespan 안에서) 합성 영상 네 개를 등록해 둔다.
    @asynccontextmanager
    async def bootstrap(application):
        async with original(application):
            store = application.state.store
            store.register([dict(id='wave-' + suffix, name=name, relative_path=name, path=path, digest=suffix * 64,
                                 duration=duration) for suffix, name, path, duration in videos])
            yield
    app.router.lifespan_context = bootstrap
    runner = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=int(port), log_level='warning',
                                           access_log=False))

    # 검사 스크립트가 끝날 때 서버를 정상 종료시키는 QA 전용 경로.
    @app.post('/api/qa/shutdown')
    def shutdown():
        runner.should_exit = True
        return {'stopping': True}
    runner.run()


def run():
    from support.browser import free_port, javascript_exceptions, launch_chrome, save_screenshot, start_server
    checks = []
    artifacts = Path(os.getenv('WAVEFORM_QA_ARTIFACTS', str(ROOT / '.state/waveform-qa')))
    artifacts.mkdir(parents=True, exist_ok=True)
    full_viewport = {'width': 1440, 'height': 1000, 'deviceScaleFactor': 1, 'mobile': False}
    with tempfile.TemporaryDirectory(prefix='bangul-waveform-') as folder:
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
                raise RuntimeError('server startup failed')
            browser, cdp = launch_chrome(folder / 'profile')
            for method in ('Page.enable', 'Runtime.enable', 'Network.enable'):
                cdp.call(method)
            cdp.call('Emulation.setDeviceMetricsOverride', full_viewport)
            # 페이지 스크립트보다 먼저 실행해 WaveSurfer.create 를 감싼다. 만든 파형(__waves)·다시 그린 횟수(__redraw)·
            # object URL 생성 수(__urls)를 기록해, 진행률 갱신이 파형을 새로 만들거나 다시 그리지 않는지 셀 수 있게 한다.
            cdp.call('Page.addScriptToEvaluateOnNewDocument', {'source': """
              window.__waves=[];window.__redraw=0;window.__urls=0;
              const objectURL=URL.createObjectURL;URL.createObjectURL=function(...args){window.__urls++;return objectURL.apply(this,args)};
              let library;Object.defineProperty(window,'WaveSurfer',{configurable:true,get(){return library},set(value){
                library=value;if(!value)return;const create=value.create.bind(value);value.create=function(options){const w=create(options);w.__host=options.container;w.__gone=false;
                  w.on('redraw',()=>window.__redraw++);w.on('destroy',()=>w.__gone=true);window.__waves.push(w);return w;};
              }});
            """})
            cdp.call('Page.navigate', {'url': f'http://127.0.0.1:{port}/'})
            cdp.call('Page.bringToFront')

            def wait(expression):
                for _ in range(200):
                    if cdp.evaluate(expression):
                        return
                    time.sleep(.05)
                raise AssertionError('Not ready: ' + expression)

            def check(name, expression):
                assert cdp.evaluate(expression), name
                checks.append(name)

            def shot(name):
                save_screenshot(cdp, artifacts / name)

            wait("typeof state!=='undefined'&&state.config&&state.batch?.jobs.length===4&&!state.busy")
            check('overall_progress_removed_and_empty_completed_count',
                  "!document.getElementById('overall-progress')&&!document.getElementById('overall-count')&&"
                  "!document.querySelector('.progress-section').textContent.includes('전체 진행')&&"
                  "document.querySelector('.queue-section .section-heading #queue-completed').textContent==='0개 완료'")
            # 서버 이벤트를 끊고, wave-a 처리 중·wave-b 대기 상태로 화면 상태를 직접 만든다.
            cdp.evaluate("""
              state.source?.close();window.__original=JSON.parse(JSON.stringify(state.batch));
              state.batch.jobs=state.batch.jobs.filter(j=>['wave-a','wave-b'].includes(j.id)).map((j,i)=>({...j,position:i,state:i?'queued':'processing',progress:0,started:Date.now()/1000-12}));
              state.batch.state='running';state.batch.progress=0;state.batch.completed=0;state.selected='wave-a';
              renderQueue();renderProgress();updateControls();loadResult('wave-a');
            """)
            wait("document.getElementById('current-waveform').dataset.ready==='true'&&"
                 "__waves.filter(w=>!w.__gone).length===1")
            time.sleep(.2)
            wait("Boolean(document.querySelector('#subtitle-rows .processing-mascot')?.complete&&"
                 "document.querySelector('#subtitle-rows .processing-mascot')?.naturalWidth)")
            for width, height in ((1366, 768), (1024, 600), (390, 844), (1024, 480)):
                cdp.call('Emulation.setDeviceMetricsOverride',
                         {'width': width, 'height': height, 'deviceScaleFactor': 1, 'mobile': False})
                cdp.evaluate("document.querySelector('.results').scrollIntoView({block:'start'});"
                             "document.getElementById('subtitle-body').scrollTop=0;document.fonts.ready")
                time.sleep(.1)
                layout = cdp.evaluate(
                    "(()=>{const b=document.getElementById('subtitle-body'),r=b.getBoundingClientRect(),"
                    "s=getComputedStyle(b),"
                    "items=[...document.querySelector('.empty-state').children].map(n=>n.getBoundingClientRect());"
                    "return {width:innerWidth,top:r.top,bottom:r.bottom,height:r.height,clientHeight:b.clientHeight,"
                    "scrollHeight:b.scrollHeight,scrollTop:b.scrollTop,paddingTop:s.paddingTop,"
                    "paddingBottom:s.paddingBottom,contentTop:Math.min(...items.map(r=>r.top)),"
                    "contentBottom:Math.max(...items.map(r=>r.bottom))}})()")
                print('PROCESSING_NOTICE_LAYOUT', json.dumps(layout), flush=True)
                shot(f'processing-centered-{width}x{height}.png')
                # 안내 문구가 자막 영역보다 작으면 세로 가운데, 크면 스크롤 범위 안에 있어야 한다.
                check(f'processing_notice_centered_{width}x{height}',
                      "(()=>{const body=document.getElementById('subtitle-body'),box=body.getBoundingClientRect(),"
                      "items=[...document.querySelector('.empty-state').children].map(n=>n.getBoundingClientRect()),"
                      "top=Math.min(...items.map(r=>r.top)),bottom=Math.max(...items.map(r=>r.bottom));"
                      "const style=getComputedStyle(body),"
                      "available=body.clientHeight-parseFloat(style.paddingTop)-parseFloat(style.paddingBottom);"
                      "return bottom-top<=available?Math.abs((top+bottom)/2-(box.top+box.bottom)/2)<3&&"
                      "top>=box.top&&bottom<=box.bottom:body.scrollHeight>body.clientHeight&&"
                      "top>=box.top&&bottom<=box.top+body.scrollHeight})()")
                check(f'processing_notice_no_horizontal_overflow_{width}x{height}',
                      "document.documentElement.scrollWidth<=innerWidth+1&&"
                      "document.getElementById('subtitle-body').scrollWidth<="
                      "document.getElementById('subtitle-body').clientWidth+1")
            cdp.call('Emulation.setDeviceMetricsOverride', full_viewport)
            time.sleep(.4)  # 크기 변경에 따른 다시 그리기가 끝난 뒤에 진행률만의 다시 그리기를 센다.
            check('real_nonuniform_audio_peaks',
                  "__waves.filter(w=>!w.__gone).every(w=>new Set(w.getDecodedData().getChannelData(0)).size>100)")
            check('waiting_gray_base_vivid_lime_progress_no_cursor',
                  "__waves.filter(w=>!w.__gone).every(w=>w.options.waveColor==='#64748B'&&"
                  "w.options.progressColor==='#84CC16'&&w.options.cursorWidth===0&&"
                  "getComputedStyle(w.getWrapper().querySelector('[part=cursor]')).width==='0px')")
            check('shadow_styles_applied_and_wave_layers_overlap',
                  "__waves.filter(w=>!w.__gone).every(w=>"
                  "getComputedStyle(w.getWrapper().querySelector('[part=progress]')).position==='absolute'&&"
                  "Math.abs(w.getWrapper().querySelector('[part=progress]').getBoundingClientRect().top-"
                  "w.getWrapper().querySelector('[part=canvases]').getBoundingClientRect().top)<1&&"
                  "w.getWrapper().getBoundingClientRect().height===(w.__host.closest('#current-waveform')?52:38))")
            # 바탕(회색 #64748B)과 진행(라임 #84CC16) 캔버스가 같은 모양(알파)이고 실제 그 색 픽셀이 충분히 있는지
            check('real_canvas_pixel_colors_and_identical_alpha_shape', """__waves.filter(w=>!w.__gone).every(w=>{
              const a=w.getWrapper().querySelector('[part=canvases] canvas'),b=w.getWrapper().querySelector('[part=progress] canvas');
              const x=a.getContext('2d').getImageData(0,0,a.width,a.height).data,y=b.getContext('2d').getImageData(0,0,b.width,b.height).data;
              let gray=0,lime=0;for(let i=0;i<x.length;i+=4){if(x[i+3]!==y[i+3])return false;if(x[i]===100&&x[i+1]===116&&x[i+2]===139&&x[i+3]===255)gray++;if(y[i]===132&&y[i+1]===204&&y[i+2]===22&&y[i+3]===255)lime++;}return gray>100&&lime>100;
            })""")
            check('only_processing_status_has_waveform',
                  "document.getElementById('current-percent').textContent==='0%'&&"
                  "document.querySelectorAll('#queue .file-waveform,#queue .queue-file-progress,#queue canvas,"
                  "#queue progress').length===0&&"
                  "[...document.querySelectorAll('#queue .queue-row')].every(e=>e.getBoundingClientRect().height<=64)")
            # 진행률 갱신 전 파형 인스턴스 수·다시 그린 횟수·캔버스 그림·목록 행 노드를 기억해 둔다.
            cdp.evaluate("window.__base={created:__waves.length,redraw:__redraw};"
                         "window.__canvases=__waves.filter(w=>!w.__gone)"
                         ".flatMap(w=>[...w.getWrapper().querySelectorAll('canvas')].map(c=>c.toDataURL()));"
                         "window.__row=document.querySelector('[data-job=wave-a]')")
            for target in (25, 50, 75):
                # 진행률을 올리고 애니메이션 프레임마다 [시각, 표시값, 목표값, 표시 숫자]를 __samples 에 모은다.
                cdp.evaluate(f"state.batch.jobs[0].progress={target}/100;renderQueue();renderProgress();"
                             "window.__samples=[];window.__sampling=true;"
                             "(function sample(){const h=document.getElementById('current-waveform');"
                             "__samples.push([performance.now(),+h.dataset.value,+h.dataset.target,"
                             "parseInt(document.getElementById('current-percent').textContent)]);"
                             "if(__sampling)requestAnimationFrame(sample)})()")
                time.sleep(.22)
                check(f'{target}_intermediate_animation',
                      f"+document.getElementById('current-waveform').dataset.value>{target-25}&&"
                      f"+document.getElementById('current-waveform').dataset.value<{target}")
                wait(f"document.getElementById('current-percent').textContent==='{target}%'")
                cdp.evaluate('window.__sampling=false')
                samples = cdp.evaluate('__samples')
                # 표시값은 목표값을 넘지 않고, 표시 숫자는 표시값의 정수 부분과 같아야 한다.
                assert len(samples) > 8 and all(sample[1] <= sample[2] and int(sample[1] + 1e-6) == sample[3]
                                                for sample in samples), samples
                pairs = list(zip(samples, samples[1:]))
                assert all(first[1] <= second[1] for first, second in pairs), \
                    {'target': target, 'decreases': [(first, second) for first, second in pairs if first[1] > second[1]]}
                checks.append(f'{target}_monotonic_bounded_synchronized_frames')
                check(f'{target}_precise_mask',
                      "__waves.filter(w=>!w.__gone&&w.__host.closest('#current-waveform')).every(w=>"
                      f"Math.abs(parseFloat(w.getWrapper().querySelector('[part=progress]').style.width)-{target})<.001)")
                if target == 50:
                    shot('waveform-50.png')
            check('no_new_instances_or_redraw_during_progress',
                  "__waves.length===__base.created&&__redraw===__base.redraw&&"
                  "document.querySelector('[data-job=wave-a]')===__row")
            check('waveform_shape_pixels_unchanged',
                  "JSON.stringify(__canvases)===JSON.stringify(__waves.filter(w=>!w.__gone)"
                  ".flatMap(w=>[...w.getWrapper().querySelectorAll('canvas')].map(c=>c.toDataURL())))")
            cdp.evaluate("state.batch.jobs[0].progress=.76;renderQueue();renderProgress();"
                         "setTimeout(()=>{state.batch.jobs[0].progress=.81;renderQueue();renderProgress()},25);"
                         "setTimeout(()=>{state.batch.jobs[0].progress=.9;renderQueue();renderProgress()},50)")
            wait("document.getElementById('current-percent').textContent==='90%'")
            time.sleep(.8)
            check('frequent_updates_stop_at_confirmed_90',
                  "+document.getElementById('current-waveform').dataset.value===90&&"
                  "state.batch.jobs[0].progress===.9")
            cdp.evaluate("document.getElementById('review-video').currentTime=10;"
                         "document.getElementById('review-video').play().catch(()=>{})")
            time.sleep(.25)
            check('playback_does_not_drive_stt_progress',
                  "+document.getElementById('current-waveform').dataset.value===90&&"
                  "__waves.filter(w=>!w.__gone).every(w=>!w.isPlaying())")
            cdp.evaluate("state.batch.jobs[0].processing_phase='transcription';renderProgress()")
            check('natural_stt_phase_label',
                  "document.getElementById('processing-stage').hidden&&"
                  "document.querySelector('#workflow-stages li small').textContent==='진행 중'")
            # 인식이 끝난 뒤 목차 경계 → 목차 제목 → 전체 요약 단계로 넘어가는 표시. label 은 단계 이름(참고용).
            for phase, label, index in [('chapter_boundaries', '목차 생성 중', 1), ('chapter_titles', '목차별 제목 생성 중', 2),
                                        ('summary_generation', '전체 요약 생성 중', 3)]:
                cdp.evaluate("state.batch.jobs[0].state='completed';state.batch.jobs[0].progress=1;"
                             "state.batch.jobs[0].workflow_state='processing';"
                             f"state.batch.jobs[0].workflow_phase='{phase}';state.batch.workflow_completed=0;"
                             "renderQueue();renderProgress()")
                check('workflow_phase_' + phase,
                      "document.getElementById('processing-stage').hidden&&"
                      "document.getElementById('current-name').textContent==='오디오 파형 및 진행률'&&"
                      "document.querySelector('[data-job=wave-a] .status').textContent==='진행 중'&&"
                      "document.getElementById('queue-completed').textContent==='0개 완료'&&"
                      f"document.querySelectorAll('#workflow-stages li')[{index}].dataset.state==='active'&&"
                      f"[...document.querySelectorAll('#workflow-stages li')].slice(0,{index})"
                      ".every(n=>n.dataset.state==='done')")
            shot('workflow-summary.png')
            cdp.evaluate("state.batch.state='completed';state.batch.jobs[0].workflow_state='failed';"
                         "state.batch.jobs[0].workflow_phase='chapter_titles_failed';renderQueue();renderProgress()")
            check('title_failure_keeps_boundary_done_and_excludes_completion',
                  "document.getElementById('processing-stage-text').textContent==='목차별 제목 생성 실패'&&"
                  "document.querySelectorAll('#workflow-stages li')[1].dataset.state==='done'&&"
                  "document.querySelectorAll('#workflow-stages li')[2].dataset.state==='failed'&&"
                  "document.getElementById('queue-completed').textContent==='0개 완료'")
            cdp.evaluate("state.batch.jobs[0].state='completed';state.batch.jobs[0].workflow_state='completed';"
                         "state.batch.jobs[0].workflow_phase='completed';"
                         "state.batch.jobs[0].workflow_finished=Date.now()/1000;state.batch.jobs[0].progress=1;"
                         "state.batch.completed=1;state.batch.workflow_completed=1;state.batch.progress=.5;"
                         "state.batch.state='completed';renderQueue();renderProgress()")
            wait("document.getElementById('current-percent').textContent==='100%'")
            check('all_stages_complete_before_green_list_badge',
                  "document.querySelector('[data-job=wave-a] .status').classList.contains('completed')&&"
                  "document.querySelector('[data-job=wave-a] .status').textContent==='완료'&&"
                  "[...document.querySelectorAll('#workflow-stages li')].every(n=>n.dataset.state==='done')")
            check('completed_full_lime',
                  "__waves.filter(w=>!w.__gone&&"
                  "w.__host.closest('#current-waveform'))"
                  ".every(w=>w.getWrapper().querySelector('[part=progress]').style.width==='100%')")
            check('completed_count_uses_full_workflow_aggregation_in_list_heading',
                  "document.querySelector('.queue-section .section-heading #queue-completed').textContent==='1개 완료'&&"
                  "state.batch.progress===.5")
            cdp.evaluate("state.batch.workflow_completed=2;renderProgress()")
            check('completed_count_updates_without_total_fraction',
                  "document.getElementById('queue-completed').textContent==='2개 완료'")
            cdp.evaluate("state.batch.workflow_completed=1;renderProgress()")
            cdp.evaluate("state.batch.state='running';state.batch.jobs[1].state='processing';"
                         "state.batch.jobs[1].progress=.32;renderQueue();renderProgress()")
            wait("document.getElementById('current-percent').textContent==='32%'&&"
                 "document.getElementById('current-waveform').dataset.ready==='true'")
            check('next_file_replaces_current_waveform_without_list_waveforms',
                  "document.getElementById('current-name').textContent==='오디오 파형 및 진행률'&&"
                  "__waves.filter(w=>!w.__gone).length===1&&"
                  "document.querySelectorAll('#queue .file-waveform').length===0")
            cdp.evaluate("state.batch.state='partial';state.batch.jobs[1].state='failed';"
                         "state.batch.jobs[1].error='검사 실패';renderQueue();renderProgress()")
            check('failure_preserves_progress_and_retry',
                  "document.getElementById('current-percent').textContent==='32%'&&"
                  "!document.querySelector('[data-job=wave-b] .retry').hidden")
            cdp.evaluate("state.batch.state='stopped';state.batch.jobs[1].state='stopped';"
                         "renderQueue();renderProgress()")
            check('stopped_preserves_confirmed_progress',
                  "document.getElementById('current-percent').textContent==='32%'")
            cdp.evaluate("state.batch.state='running';state.batch.jobs[1].state='processing';"
                         "state.batch.jobs[1].started=Date.now()/1000;state.batch.jobs[1].progress=0;"
                         "renderQueue();renderProgress()")
            check('retry_resets_mask_and_number',
                  "document.getElementById('current-percent').textContent==='0%'&&"
                  "document.getElementById('current-waveform').dataset.value==='0'")
            cdp.call('Emulation.setEmulatedMedia', {'features': [{'name': 'prefers-reduced-motion', 'value': 'reduce'}]})
            cdp.evaluate("state.batch.jobs[1].progress=.45;renderQueue();renderProgress()")
            check('reduced_motion_updates_immediately',
                  "document.getElementById('current-percent').textContent==='45%'")
            for width, height in ((1366, 768), (1024, 600), (390, 844)):
                cdp.call('Emulation.setDeviceMetricsOverride',
                         {'width': width, 'height': height, 'deviceScaleFactor': 1, 'mobile': False})
                time.sleep(.2)
                check(f'layout_{width}', 'document.documentElement.scrollWidth<=innerWidth+1')
                check(f'completed_count_right_of_heading_{width}',
                      "(()=>{const h=document.querySelector('.queue-section .section-heading'),"
                      "a=h.querySelector('h2').getBoundingClientRect(),"
                      "b=document.getElementById('queue-completed').getBoundingClientRect(),c=h.getBoundingClientRect();"
                      "return b.left>=a.right&&b.right<=c.right+1&&"
                      "Math.abs((a.top+a.bottom)-(b.top+b.bottom))<2})()")
                shot(f'waveform-{width}.png')
            cdp.call('Emulation.setDeviceMetricsOverride', full_viewport)
            # 오디오 없는 영상(wave-c)과 3시간 초과 영상(wave-d)은 파형 대신 기본 진행률 막대를 쓴다.
            cdp.evaluate("state.batch.jobs=__original.jobs.filter(j=>['wave-c','wave-d'].includes(j.id))"
                         ".map((j,i)=>({...j,state:i?'queued':'processing',progress:0}));"
                         "state.batch.state='running';renderQueue();renderProgress()")
            wait("document.querySelector('#current-waveform .wave-hint').textContent==='기본 진행률 표시'")
            check('missing_audio_uses_current_native_fallback',
                  "!document.getElementById('current-progress').hidden&&"
                  "document.querySelectorAll('#queue .file-waveform').length===0")
            cdp.evaluate("state.batch.jobs[0].state='completed';state.batch.jobs[1].state='processing';"
                         "renderQueue();renderProgress()")
            wait("document.querySelector('#current-waveform .wave-hint').textContent==='기본 진행률 표시'")
            check('long_duration_uses_current_native_fallback',
                  "!document.getElementById('current-progress').hidden&&"
                  "document.getElementById('current-waveform').dataset.ready==='false'")
            cdp.evaluate("state.batch.jobs=[];renderQueue();renderProgress()")
            check('deletion_destroys_instances_and_clears_views',
                  "__waves.every(w=>w.__gone)&&document.querySelectorAll('#queue canvas').length===0&&"
                  "document.getElementById('current-waveform').hidden")
            check('no_object_urls_created', '__urls===0')
            # 파형 요청을 응답 없이 붙잡아 두고, 그 영상을 중지하면 요청이 취소(abort)되는지 본다.
            cdp.evaluate("window.__fetch=window.fetch;"
                         "window.fetch=(url,options)=>String(url).includes('pending-cancel/waveform')?"
                         "new Promise((resolve,reject)=>{window.__cancelSignal=options.signal;"
                         "options.signal.addEventListener('abort',()=>reject(new DOMException('cancelled','AbortError')))})"
                         ":__fetch(url,options);"
                         "state.batch.jobs=[{id:'pending-cancel',name:'취소 검사.mp4',state:'processing',progress:.2,"
                         "position:0,started:Date.now()/1000}];"
                         "renderQueue();renderProgress()")
            wait("Boolean(window.__cancelSignal)")
            cdp.evaluate("state.batch.state='stopped';state.batch.jobs[0].state='stopped';"
                         "renderQueue();renderProgress()")
            check('stopped_file_aborts_pending_peak_request',
                  "__cancelSignal.aborted&&document.getElementById('current-percent').textContent==='20%'")
            cdp.evaluate("window.fetch=__fetch;state.batch.jobs=[];renderQueue();renderProgress()")
            # 파형 라이브러리(WaveSurfer)가 없을 때도 숫자 진행률은 보여야 한다.
            cdp.evaluate("window.__library=window.WaveSurfer;window.WaveSurfer=null;state.batch.state='running';"
                         "state.batch.jobs=[{id:'no-library',name:'실행기 대체.mp4',state:'processing',progress:.2,position:0}];"
                         "renderQueue();renderProgress()")
            wait("document.querySelector('#current-waveform .wave-hint').textContent==='기본 진행률 표시'")
            check('library_failure_retains_numeric_native_progress',
                  "document.getElementById('current-percent').textContent==='20%'&&"
                  "!document.getElementById('current-progress').hidden")
            cdp.evaluate("window.WaveSurfer=__library;state.batch.jobs=[];renderQueue();renderProgress()")
            cdp.evaluate("ProgressStatus.render(null)")
            check('new_or_empty_batch_resets_completed_count',
                  "document.getElementById('queue-completed').textContent==='0개 완료'")
            exceptions = javascript_exceptions(cdp)
            assert not exceptions, exceptions
            checks.append('no_javascript_exceptions')
            requests = [event['params']['request']['url'] for event in cdp.events
                        if event.get('method') == 'Network.requestWillBeSent'
                        and '/waveform' in event['params']['request']['url']]
            for suffix in ('a', 'b'):
                assert requests.count(f'http://127.0.0.1:{port}/api/videos/wave-{suffix}/waveform') == 1, requests
            checks.append('one_peak_request_per_file_no_redecode_on_progress')
            report = {'checks': checks, 'javascript_exceptions': 0, 'waveform_requests': requests,
                      'audio_fixture': '32s generated amplitude-modulated AAC; real extraction, controlled UI progress'}
            (artifacts / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
            print(f'PASS: {len(checks)} waveform browser checks; {artifacts}', flush=True)
        finally:
            if cdp:
                cdp.close()
            if browser and browser.poll() is None:
                browser.terminate()
                browser.wait(timeout=10)
            if server.poll() is None:
                # QA 종료 경로로 정상 종료를 먼저 시도하고, 안 되면 강제로 끝낸다.
                try:
                    request = urllib.request.Request(f'http://127.0.0.1:{port}/api/qa/shutdown', data=b'', method='POST')
                    config = json.load(urllib.request.urlopen(f'http://127.0.0.1:{port}/api/config'))
                    request.add_header('X-Workspace-Token', config['token'])
                    urllib.request.urlopen(request, timeout=2)
                    server.wait(timeout=10)
                except Exception:
                    server.terminate()
                    server.wait(timeout=10)
            log.close()


if __name__ == '__main__':
    if '--serve' in sys.argv:
        serve(sys.argv[-2], sys.argv[-1])
    else:
        run()
