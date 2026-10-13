"""Player layout acceptance before playback integration; no inference."""
import base64
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime

from backend.app.config import ROOT
from backend.app.store import Store
from scripts.cdp import CDP
from tests.browser_integration import wait_url


def run():
    root=ROOT/'test_runs'/('video-review-layout-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
    root.mkdir(parents=True)
    font=ROOT/'frontend/fonts/pretendard/PretendardVariable.woff2'
    original=ROOT/'references/fonts/Pretendard-1.3.9/web/variable/woff2/PretendardVariable.woff2'
    assert hashlib.sha256(font.read_bytes()).digest()==hashlib.sha256(original.read_bytes()).digest()
    assert (ROOT/'frontend/fonts/pretendard/LICENSE.txt').read_bytes()==(ROOT/'references/fonts/Pretendard-1.3.9/LICENSE.txt').read_bytes()
    store=Store(root/'data/workspace.sqlite3')
    bid=store.register([{'id':'design-sample','name':'교육영상 검수 예시.mp4','relative_path':'교육영상 검수 예시.mp4',
                        'path':root/'unused.mp4','digest':'sample','duration':12}])
    store.start(bid,'small')
    store.complete('design-sample',[
        {'start':.4,'end':4.8,'text':'교육 업무에 사용하는 자막을 읽기 쉽고 정확하게 검수합니다. 문장과 시간 정보의 시각적 위계를 확인하는 비민감 시험 문구입니다.'},
        {'start':5.1,'end':10.4,'text':'TXT, SRT, VTT, SMI는 동일한 자막 데이터를 사용합니다. 한국어와 숫자 1234567890, 괄호와 특수문자를 확인합니다.'}])
    store.finish_batch(bid)
    baseline=store.result('design-sample')
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
    env={**os.environ,'SUBTITLE_WORKSPACE_ROOT':str(root),'PYTHONDONTWRITEBYTECODE':'1'}
    server=subprocess.Popen([sys.executable,'-B','-X','utf8','-m','uvicorn','backend.app.main:app',
        '--host','127.0.0.1','--port','8765','--no-access-log'],cwd=ROOT,env=env,
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
    browser,cdp=None,None
    checks=['font_and_license_identical']
    def wait_for(expression):
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            if cdp.evaluate(expression):return
            time.sleep(.1)
        raise RuntimeError('UI did not become ready')
    try:
        wait_url('http://127.0.0.1:8765/api/config')
        browser=subprocess.Popen(['C:/Program Files/Google/Chrome/Application/chrome.exe','--headless=new',
            '--disable-gpu','--no-first-run','--disable-background-networking','--disable-component-update',
            '--disable-sync','--remote-debugging-port=9233',f'--user-data-dir={root / "browser-profile"}','about:blank'],
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
        tabs=wait_url('http://127.0.0.1:9233/json')
        cdp=CDP(next(t for t in tabs if t['type']=='page')['webSocketDebuggerUrl'])
        cdp.call('Page.enable');cdp.call('Runtime.enable')
        cdp.call('Page.navigate',{'url':'http://127.0.0.1:8765/'})
        wait_for("typeof state!=='undefined'&&state.result?.segments.length===2&&!state.busy")
        cdp.evaluate("document.getElementById('review-player').hidden=false")
        assert cdp.evaluate("(async()=>{await document.fonts.ready;return [...document.fonts].some(f=>f.family.includes('Pretendard')&&f.status==='loaded')&&document.fonts.check('600 14px \"Pretendard Variable\"','한글')})()")
        assert cdp.evaluate("getComputedStyle(document.body).fontFamily.includes('Pretendard Variable')")
        font_requests=cdp.evaluate("performance.getEntriesByType('resource').filter(e=>e.name.includes('.woff2')).map(e=>e.name)")
        assert len(font_requests)==1 and font_requests[0].startswith('http://127.0.0.1:8765/assets/fonts/pretendard/')
        checks.append('local_variable_font_loaded_without_cdn')
        assert cdp.evaluate("getComputedStyle(document.querySelector('.help')).fontSize==='12px'&&getComputedStyle(document.querySelector('.segment-text')).fontSize==='15px'")
        assert cdp.evaluate("getComputedStyle(document.body).color==='rgb(31, 41, 55)'&&getComputedStyle(document.getElementById('start')).opacity==='1'")
        checks.append('type_roles_neutral_ink_readable_disabled_state')
        for width,height in [(1440,900),(1280,768),(1024,768),(900,768),(480,768),(360,768)]:
            cdp.call('Emulation.setDeviceMetricsOverride',{'width':width,'height':height,'deviceScaleFactor':1,'mobile':False})
            for fmt in ['txt','srt','vtt','smi']:
                cdp.evaluate('setTab('+json.dumps(fmt)+')')
                time.sleep(.15)
                assert cdp.evaluate('document.documentElement.scrollWidth<=innerWidth')
                assert cdp.evaluate("document.querySelector('.tabs').getBoundingClientRect().right<=document.querySelector('.results').getBoundingClientRect().right")
            assert cdp.evaluate("document.getElementById('subtitle-body').clientHeight>=120&&document.getElementById('review-video').getBoundingClientRect().right<=document.querySelector('.results').getBoundingClientRect().right")
            cdp.evaluate("document.querySelector('.results').scrollIntoView({block:'end'})")
            assert cdp.evaluate("document.querySelector('.actions').getBoundingClientRect().right<=document.querySelector('.results').getBoundingClientRect().right")
            cdp.evaluate("document.getElementById('download-toggle').click()")
            assert cdp.evaluate("!document.getElementById('download-menu').hidden&&document.getElementById('download-menu').getBoundingClientRect().left>=0&&document.getElementById('download-menu').getBoundingClientRect().right<=innerWidth")
            cdp.evaluate("document.getElementById('download-toggle').click()")
            if width>1000:
                assert cdp.evaluate("document.querySelector('.app-header').getBoundingClientRect().height===64&&document.querySelector('.result-bottom').getBoundingClientRect().bottom<=innerHeight")
                cdp.evaluate("setTab('txt')")
                time.sleep(.1)
                screenshot=cdp.call('Page.captureScreenshot',{'format':'png','captureBeyondViewport':False})
                (root/f'readonly-{width}x{height}.png').write_bytes(base64.b64decode(screenshot['data']))
            shot=cdp.call('Page.captureScreenshot',{'format':'png','captureBeyondViewport':False})
            (root/f'review-{width}x{height}.png').write_bytes(base64.b64decode(shot['data']))
            checks.append(f'four_tabs_actions_download_layout_{width}x{height}')
        cdp.call('Emulation.setDeviceMetricsOverride',{'width':1440,'height':900,'deviceScaleFactor':1,'mobile':False})
        cdp.evaluate("setTab('srt');document.getElementById('edit').click()")
        assert cdp.evaluate("getComputedStyle(document.querySelector('#subtitle-body textarea')).fontFamily.includes('Pretendard Variable')&&getComputedStyle(document.querySelector('#subtitle-body textarea')).fontSize==='15px'")
        for fmt in ['txt','srt','vtt','smi']:
            cdp.evaluate('setTab('+json.dumps(fmt)+')')
            assert cdp.evaluate("document.querySelector('#subtitle-body textarea').value===state.result.segments[0].saved_text")
        cdp.evaluate("setTab('srt')")
        time.sleep(.2)
        screenshot=cdp.call('Page.captureScreenshot',{'format':'png','captureBeyondViewport':False})
        (root/'editing-1440x900.png').write_bytes(base64.b64decode(screenshot['data']))
        cdp.evaluate("document.getElementById('cancel').click();showCompare()")
        assert cdp.evaluate("document.querySelectorAll('.diff-row').length===2&&getComputedStyle(document.querySelector('.diff-cell')).fontFamily.includes('Pretendard Variable')")
        checks.append('editor_and_comparison_font_and_common_text_preserved')
        assert store.result('design-sample')==baseline
        assert not [e for e in cdp.events if e.get('method')=='Runtime.exceptionThrown']
        checks.append('no_saved_data_changes_or_javascript_exceptions')
        (root/'report.json').write_text(json.dumps({'checks':checks,'stage':'final'},indent=2),encoding='utf-8')
        print('VIDEO_REVIEW_LAYOUT_PASS',json.dumps(checks),flush=True)
        print('REPORT',root/'report.json',flush=True)
    finally:
        if cdp:cdp.close()
        for process in [browser,server]:
            if process:
                process.terminate()
                try:process.wait(timeout=10)
                except subprocess.TimeoutExpired:process.kill()


if __name__=='__main__':run()
