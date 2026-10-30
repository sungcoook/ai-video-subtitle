"""다른 CDP 브라우저 검사 스크립트를 어두운 테마로 한 번 더 돌리는 감싸개.

사용법: python run_whitebox_dark_browser.py <모듈 이름>   (예: run_review_browser)
CDP.call 을 감싸 Page.enable 직후 localStorage 에 어두운 테마를 미리 넣고,
CDP.evaluate 를 감싸 검사 페이지가 실제로 data-theme="dark" 로 떴는지 한 번 확인한다.
확인하지 못하면 마지막 assert 로 실패한다.
"""
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
sys.path.insert(0, str(root / 'tests'))
from support.cdp import CDP  # noqa: E402

original_call = CDP.call
original_evaluate = CDP.evaluate
verified = False


def call(self, method, params=None, *args, **kwargs):
    result = original_call(self, method, params, *args, **kwargs)
    if method == 'Page.enable':
        original_call(self, 'Page.addScriptToEvaluateOnNewDocument', {
            'source': "try { localStorage.setItem('bangul-ui-theme','dark'); } catch (_) {}"
        })
    return result


def evaluate(self, expression, *args, **kwargs):
    global verified
    result = original_evaluate(self, expression, *args, **kwargs)
    if not verified and result:
        theme = original_evaluate(self, 'document.documentElement.dataset.theme || null')
        if theme is not None:
            assert theme == 'dark', theme
            verified = True
            print('Dark theme verified on the test page', flush=True)
    return result


CDP.call = call
CDP.evaluate = evaluate
module = __import__(sys.argv[1])
module.run()
assert verified, 'Did not observe a loaded dark-theme test page'
