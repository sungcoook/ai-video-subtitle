"""Adaptive UI and historical sentence-mode compatibility; isolated fake ASR."""
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from backend.app.config import ROOT, Settings
from backend.app.main import create_app
from backend.app.store import Store
from scripts.cdp import CDP
from tests.browser_integration import wait_url
from tests.test_sentence_segmentation import EXAMPLES


def make_app():
    settings = Settings()
    if not settings.root.is_relative_to(ROOT/'test_runs'):
        raise RuntimeError('This fixture must use an isolated test_runs workspace')
    store = Store(settings.data/'workspace.sqlite3')
    for i, seconds in enumerate((3, 7, 2.5)):
        bid = store.register([dict(id=f'legacy{i}', name=f'legacy-{seconds}.mp4',
            relative_path=f'legacy-{seconds}.mp4', path=settings.root/'unused.mp4', digest='fixture', duration=4)])
        store.start(bid, 'small', seconds)
        store.complete(f'legacy{i}', EXAMPLES['no_punctuation'])
        store.finish_batch(bid)
    bid=store.register([dict(id='legacy-sentence',name='legacy-sentence.mp4',relative_path='legacy-sentence.mp4',
                            path=settings.root/'unused.mp4',digest='fixture',duration=4)])
    store.start(bid,'small',segmentation_mode='sentence')
    store.complete('legacy-sentence',EXAMPLES['no_punctuation'])
    store.finish_batch(bid)
    class Model:
        def transcribe(self, path, **kwargs):
            source = EXAMPLES['countdown'][0]  # 1.8s, inside the existing 2s video.
            row = SimpleNamespace(start=source['start'], end=source['end'], text=source['text'],
                words=[SimpleNamespace(**w) for w in source['words']])
            return iter([row]), SimpleNamespace(duration=4)
    return create_app(settings, model_factory=lambda name: Model())


def run():
    folder = ROOT/'test_runs'/('sentence-browser-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
    folder.mkdir()
    shutil.copyfile(ROOT/'backend/dictionaries/korean_terms.csv', folder/'terms.csv')
    env = {**os.environ, 'SUBTITLE_WORKSPACE_ROOT':str(folder),
           'SUBTITLE_TERM_DICTIONARY':str(folder/'terms.csv'), 'PYTHONDONTWRITEBYTECODE':'1'}
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    server = browser = cdp = None
    checks = []
    log = (folder/'server.log').open('wb')
    try:
        server = subprocess.Popen([sys.executable, '-B', '-X', 'utf8', '-m', 'tests.sentence_browser', '--serve'],
            cwd=ROOT, env=env, stdout=log, stderr=log, creationflags=flags)
        wait_url('http://127.0.0.1:8769/api/config')
        browser = subprocess.Popen(['C:/Program Files/Google/Chrome/Application/chrome.exe',
            '--headless=new', '--disable-gpu', '--no-first-run', '--disable-background-networking',
            '--disable-component-update', '--disable-sync', '--remote-debugging-port=9250',
            '--user-data-dir='+str(folder/'profile'), 'about:blank'],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
        tabs = wait_url('http://127.0.0.1:9250/json')
        cdp = CDP(next(t for t in tabs if t['type']=='page')['webSocketDebuggerUrl'])
        cdp.call('Page.enable')
        cdp.call('Page.navigate', {'url':'http://127.0.0.1:8769/'})
        def wait(expression, seconds=20):
            deadline=time.monotonic()+seconds
            while time.monotonic()<deadline:
                if cdp.evaluate(expression): return
                time.sleep(.1)
            raise AssertionError('Browser condition timed out: '+expression)
        wait("typeof state!=='undefined'&&state.config&&state.batches.length===4&&state.batch&&state.result&&!state.busy&&!state.loading")
        cdp.evaluate("openBatch('')")
        assert cdp.evaluate("JSON.stringify([...$('interval-select').options].map(o=>o.value))===JSON.stringify(['auto','adaptive','5','10'])&&$('interval-select').value==='auto'&&!$('interval-custom')")
        checks.append('four_choices_and_unchanged_auto_default')
        for seconds in (3, 7, 2.5):
            cdp.evaluate(f"openBatch(state.batches.find(b=>b.interval_seconds==={seconds}).id)")
            wait("state.result&&state.selected===state.result.job.id&&!state.busy&&!state.loading")
            metrics=cdp.evaluate("({value:$('interval-select').value,disabled:$('interval-select').disabled,label:$('result-model').textContent,seconds:state.result.job.interval_seconds})")
            assert metrics['value']==str(seconds) and metrics['disabled'] and str(seconds) in metrics['label'],metrics
        checks.append('legacy_three_seven_custom_read_only')
        cdp.evaluate("openBatch(state.batches.find(b=>b.segmentation_mode==='sentence').id)")
        wait("state.result&&!state.busy&&!state.loading")
        assert cdp.evaluate("$('interval-select').value==='sentence'&&$('interval-select').disabled&&state.result.job.segmentation_mode==='sentence'")
        checks.append('historical_sentence_not_reinterpreted_as_adaptive')
        cdp.call('Page.reload', {'ignoreCache':True})
        wait("typeof state!=='undefined'&&state.batch&&state.result&&!state.busy")
        assert cdp.evaluate("$('interval-select').value==='sentence'")
        cdp.evaluate("openBatch('')")
        assert cdp.evaluate("$('interval-select').options.length===4&&$('interval-select').value==='auto'")
        checks.append('history_reload_and_new_task_reset')
        # Read the existing fixture; never overwrite it or run real inference.
        fixture = ROOT/'test_runs/four-formats-20261013-142715/test-only.mp4'
        cdp.call('DOM.enable')
        dom = cdp.call('DOM.getDocument')
        node = cdp.call('DOM.querySelector', {'nodeId':dom['root']['nodeId'], 'selector':'#files-input'})['nodeId']
        cdp.call('DOM.setFileInputFiles', {'nodeId':node, 'files':[str(fixture)]})
        cdp.evaluate("$('files-input').dispatchEvent(new Event('change'))")
        wait("state.batch?.jobs.length===1&&!state.busy")
        cdp.evaluate("$('interval-select').value='adaptive';$('interval-select').dispatchEvent(new Event('change'))")
        cdp.evaluate("start()")
        wait("state.batch?.state==='completed'&&state.result?.job.state==='completed'&&!state.loading")
        assert cdp.evaluate("state.result.job.segmentation_mode==='adaptive'&&state.result.segments.length===1&&state.result.job.segmentation_timing==='adaptive-original'&&state.result.segmentation_report.applied===0")
        checks.append('adaptive_opt_in_ordinary_cue_unchanged_and_audit')
        cdp.evaluate("(()=>{$('edit').click();window.confirm=()=>true;window.firstId=state.result.segments[0].id;const el=document.querySelector('textarea');el.value='수정한 검수 문구';el.dispatchEvent(new Event('input',{bubbles:true}));})()")
        for fmt in ('txt', 'srt', 'vtt', 'smi'):
            cdp.evaluate(f"setTab('{fmt}')")
            assert cdp.evaluate("document.querySelector('textarea').value==='수정한 검수 문구'")
        cdp.evaluate("$('cancel').click()")
        assert cdp.evaluate("!dirty()&&state.draft.get(firstId)===state.result.segments[0].saved_text")
        cdp.evaluate("(()=>{$('edit').click();const el=document.querySelector('textarea');el.value='저장한 검수 문구';el.dispatchEvent(new Event('input',{bubbles:true}));})()")
        cdp.evaluate("save()")
        wait("state.result?.job.revision===1&&!state.busy")
        assert cdp.evaluate("(async()=>{for(const fmt of ['txt','srt','vtt','smi']){const r=await fetch('/api/videos/'+state.selected+'/download?format='+fmt);if(!r.ok||!(await r.text()).includes('저장한 검수 문구'))return false;}return true;})()")
        cdp.evaluate("showCompare()")
        assert cdp.evaluate("$('compare-dialog').open&&state.changed.length===1")
        cdp.evaluate("$('close-compare').click()")
        checks.append('edit_cancel_save_four_tabs_downloads_original_compare')
        cdp.call('Emulation.setDeviceMetricsOverride', {'width':1280,'height':800,'deviceScaleFactor':1,'mobile':False})
        assert cdp.evaluate("$('interval-select').getBoundingClientRect().right<=document.querySelector('.setup').getBoundingClientRect().right&&document.documentElement.scrollWidth<=innerWidth")
        checks.append('1280_layout')
        report={'checks':checks, 'passed':len(checks), 'real_whisper':False,
                'production_data_modified':False, 'workspace':folder.name}
        (folder/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(report,ensure_ascii=True),flush=True)
    finally:
        if cdp: cdp.close()
        for process in (browser, server):
            if process and process.poll() is None:
                process.terminate()
                process.wait(timeout=15)
        log.close()


if __name__=='__main__':
    if '--serve' in sys.argv:
        import uvicorn
        uvicorn.run(make_app(), host='127.0.0.1', port=8769, access_log=False)
    else:
        run()
