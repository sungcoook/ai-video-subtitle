"""자막 자동 정리(재배치) 초안을 격리된 실제 Chrome 으로 검사한다(CDP).

- 자동 정리 미리보기는 초안을 바꾸지 않고 DB 에도 쓰지 않는다. 적용·실행 취소·편집 취소가 사용자 수정 글자를 보존한다.
- 늦게 도착한 재배치 응답이 그 사이 고른 다른 영상의 자막을 바꾸지 못한다.
- 저장하면 새 revision 이 생기고 인식 원본·원래 자막을 모두 보존하며, SRT 다운로드와 자막 이동이 측정된 시작 시각(밀리초)을 쓴다.
run_review_browser 의 합성 서버를 `--serve <폴더> <포트>` 로 띄워 쓴다. 영상 review-a 의 자막 24개를
0.65초 낱말 조각(시작 .123초 어긋남)으로 미리 바꿔 저장해 둔 뒤 검사한다.
"""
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


def run():
    from support.browser import (free_port, javascript_exceptions, launch_chrome, save_screenshot, start_server,
                                 wait_for_file)
    artifacts = ROOT / '.state/fragmentation-fix-20261026/browser'
    artifacts.mkdir(parents=True, exist_ok=True)
    checks = []
    with tempfile.TemporaryDirectory(prefix='bangul-reflow-browser-') as directory:
        folder = Path(directory)
        port = free_port()
        base = f'http://127.0.0.1:{port}'
        log = (folder / 'server.log').open('wb')
        server = start_server(__file__, folder, port, log, ROOT)
        browser = cdp = None
        config = None

        def request(path, body=None, method=None):
            """격리 서버 API 를 부른다. 설정을 받은 뒤에는 작업 공간 토큰을 붙인다."""
            data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
            headers = {'Content-Type': 'application/json',
                       **({'X-Workspace-Token': config['token']} if config else {})}
            http_request = urllib.request.Request(base + path, data=data, headers=headers, method=method)
            with urllib.request.urlopen(http_request, timeout=30) as response:
                return json.load(response)

        try:
            for _ in range(200):
                if server.poll() is not None:
                    raise RuntimeError((folder / 'server.log').read_text(encoding='utf-8', errors='replace')[-2000:])
                try:
                    config = request('/api/config')
                    break
                except OSError:
                    time.sleep(.1)
            else:
                raise RuntimeError('Isolated server did not start')
            original = request('/api/videos/review-a/subtitles')
            # 자막 24개를 낱말 하나씩의 조각으로 바꿔 '잘게 쪼개진 인식 결과'를 만든다.
            words = ['오늘은', '새로운', '교육의', '기본', '내용과', '필요한', '절차를', '차근차근', '설명하고', '함께',
                     '확인해', '보겠습니다'] * 2
            seed = [dict(id=segment['id'], start=index * .65 + .123, end=(index + 1) * .65 + .123, text=words[index],
                         source_ids=[segment['id']]) for index, segment in enumerate(original['segments'])]
            seeded = request('/api/videos/review-a/subtitles', dict(revision=0, changes=[], segments=seed), 'PUT')
            assert seeded['job']['revision'] == 1
            browser, cdp = launch_chrome(folder / 'chrome')
            cdp.call('Page.enable')
            cdp.call('Runtime.enable')

            def wait(expression):
                for _ in range(200):
                    if cdp.evaluate(expression):
                        return
                    time.sleep(.1)
                raise AssertionError(expression)

            def check(name, expression):
                assert cdp.evaluate(expression), name
                checks.append(name)

            def click(label):
                """글자가 label 인 버튼을 누른다."""
                cdp.evaluate(f"[...document.querySelectorAll('button')]"
                             f".find(b=>b.textContent==={json.dumps(label, ensure_ascii=False)}).click()")

            def tidy():
                click('자막 자동 정리')

            def apply():
                click('확인하고 초안에 적용')

            for width, height in ((1366, 768), (390, 844)):
                cdp.call('Emulation.setDeviceMetricsOverride',
                         dict(width=width, height=height, deviceScaleFactor=1, mobile=False))
                cdp.call('Page.navigate', dict(url=base + '/'))
                wait("typeof state!=='undefined'&&state.result?.job.state==='completed'")
                cdp.evaluate("selectJob('review-a')")
                wait("state.result?.job.id==='review-a'&&state.result.segments.length===24")
                # 편집을 시작해 첫 자막을 고치고, 고친 뒤의 전체 글자(공백 제외)를 qaJoined 로 기억한다.
                cdp.evaluate("document.getElementById('edit').click();"
                             "window.qaInput=document.querySelector('#subtitle-body textarea');"
                             "qaInput.value='사용자 수정 원문';qaInput.dispatchEvent(new Event('input',{bubbles:true}));"
                             "window.qaJoined=SegmentEditor.serialize().map(s=>s.text.replace(/\\s/g,'')).join('')")
                tidy()
                wait("Boolean(document.querySelector('.segment-dialog .edit-preview button'))")
                check(f'{width}: preview does not change draft', "state.result.segments.length===24&&dirty()")
                assert request('/api/videos/review-a/subtitles')['job']['revision'] == 1
                checks.append(f'{width}: preview does not write database')
                check(f'{width}: dialog has no horizontal overflow',
                      "(()=>{let d=document.querySelector('.segment-dialog');"
                      "return d.scrollWidth<=d.clientWidth+1&&d.getBoundingClientRect().right<=innerWidth})()")
                save_screenshot(cdp, artifacts / f'preview-{width}.png')
                apply()
                check(f'{width}: apply preserves edited text',
                      "state.result.segments.length<24&&"
                      "dirty()&&SegmentEditor.serialize().map(s=>s.text.replace(/\\s/g,'')).join('')===qaJoined")
                click('구간 편집 실행 취소')
                check(f'{width}: undo preserves pre-apply edits',
                      "state.result.segments.length===24&&"
                      "SegmentEditor.serialize().map(s=>s.text.replace(/\\s/g,'')).join('')===qaJoined")
                tidy()
                wait("Boolean(document.querySelector('.segment-dialog .edit-preview button'))")
                apply()
                cdp.evaluate("window.confirm=()=>true;document.getElementById('cancel').click()")
                check(f'{width}: cancel restores saved revision',
                      "!state.editing&&!dirty()&&state.result.segments.length===24&&state.result.job.revision===1")
                # 재배치 응답을 붙잡아 두었다가(qaDelayed) 다른 영상으로 옮긴 뒤에 풀어 준다.
                cdp.evaluate("document.getElementById('edit').click();window.qaApi=api;window.qaDelayed=null;"
                             "api=async(path,options)=>{if(path.endsWith('/reflow')){let result=await qaApi(path,options);"
                             "return new Promise(resolve=>{qaDelayed=()=>resolve(result)});}return qaApi(path,options)}")
                tidy()
                wait('Boolean(window.qaDelayed)')
                cdp.evaluate("document.querySelector('.segment-dialog').close();selectJob('review-b')")
                wait("state.result?.job.id==='review-b'")
                cdp.evaluate("qaDelayed();api=qaApi")
                check(f'{width}: late response cannot alter another video',
                      "state.result.job.id==='review-b'&&state.result.segments.length===24&&!dirty()")
            cdp.evaluate("selectJob('review-a')")
            wait("state.result?.job.id==='review-a'")
            cdp.evaluate("document.getElementById('edit').click()")
            tidy()
            wait("Boolean(document.querySelector('.segment-dialog .edit-preview button'))")
            apply()
            cdp.evaluate("document.getElementById('save').click()")
            wait("state.result?.job.revision===2&&!state.editing")
            saved = request('/api/videos/review-a/subtitles')
            assert len(saved['segments']) < 24
            assert saved['recognition_original'] == original['recognition_original']
            assert saved['original_segments'] == original['original_segments']
            assert saved['structure_edited']
            checks.append('save creates new revision and preserves both originals')
            downloads = folder / 'downloads'
            downloads.mkdir()
            cdp.call('Browser.setDownloadBehavior', dict(behavior='allow', downloadPath=str(downloads)))
            cdp.evaluate("document.getElementById('download-toggle').click();"
                         "document.getElementById('download-srt').click()")
            files = wait_for_file(downloads, '*.srt', 'SRT download missing')
            assert '00:00:00,123 --> ' in files[0].read_text(encoding='utf-8')
            checks.append('actual SRT download retains measured millisecond start')
            cdp.evaluate("document.querySelector('#subtitle-body .cue-jump').click()")
            wait("document.getElementById('review-video').readyState>=1&&"
                 "!document.getElementById('review-video').paused")
            check('cue navigation uses measured start',
                  "!document.getElementById('player-content').hidden&&"
                  "document.getElementById('review-video').currentTime<2")
            exceptions = javascript_exceptions(cdp)
            assert not exceptions, exceptions
            result = dict(checks=checks, javascript_exceptions=0)
            (artifacts / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
            print(json.dumps(result, ensure_ascii=False), flush=True)
        finally:
            if cdp:
                try:
                    cdp.call('Browser.close')
                except (OSError, EOFError):
                    pass
                cdp.close()
            if browser and browser.poll() is None:
                try:
                    browser.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    browser.kill()
                    browser.wait(timeout=10)
            if server.poll() is None:
                try:
                    request('/api/qa/shutdown', {}, 'POST')
                    server.wait(timeout=10)
                except (OSError, subprocess.TimeoutExpired):
                    server.terminate()
                    server.wait(timeout=5)
            log.close()


if __name__ == '__main__':
    if '--serve' in sys.argv:
        from run_review_browser import serve
        serve(sys.argv[2], sys.argv[3])
    else:
        run()
