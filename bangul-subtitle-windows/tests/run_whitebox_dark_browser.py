import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
sys.path.insert(0, str(root / 'tests'))
from support.cdp import CDP

original_call, original_evaluate = CDP.call, CDP.evaluate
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

CDP.call, CDP.evaluate = call, evaluate
module = __import__(sys.argv[1])
module.run()
assert verified, 'Did not observe a loaded dark-theme test page'
