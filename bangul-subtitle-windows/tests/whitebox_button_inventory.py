"""Static starting inventory; dynamic controls and state paths require review."""
from html.parser import HTMLParser
from pathlib import Path
import json
import re

ROOT = Path(__file__).resolve().parents[1]


class Buttons(HTMLParser):
    def __init__(self):
        super().__init__()
        self.items = []
        self.active = None
        self.scripts = set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'script' and attrs.get('src'):
            self.scripts.add(attrs['src'].split('?', 1)[0].rsplit('/', 1)[-1])
        if tag == 'button' or attrs.get('role') in ('button', 'menuitem', 'radio'):
            item = {'line': self.getpos()[0], 'tag': tag, 'id': attrs.get('id'),
                    'label': attrs.get('aria-label'), 'role': attrs.get('role'),
                    'initial_disabled': 'disabled' in attrs, 'initial_hidden': 'hidden' in attrs,
                    'text': ''}
            self.items.append(item)
            if tag == 'button':
                self.active = item

    def handle_endtag(self, tag):
        if tag == 'button':
            self.active = None

    def handle_data(self, data):
        if self.active is not None:
            self.active['text'] += data.strip()


def main():
    parser = Buttons()
    parser.feed((ROOT / 'frontend/index.html').read_text(encoding='utf-8'))
    dynamic = []
    creation_sites = []
    for file in sorted((ROOT / 'frontend').glob('*.js')):
        for number, line in enumerate(file.read_text(encoding='utf-8').splitlines(), 1):
            for label in re.findall(r"\bbutton\(\s*['\"]([^'\"]+)['\"]", line):
                dynamic.append({'file': file.name, 'line': number, 'label': label})
            if re.search(r"(?:\bnode|document\.createElement)\(\s*['\"]button['\"]", line):
                creation_sites.append({'file': file.name, 'line': number,
                                       'loaded_by_index': file.name in parser.scripts})
    print(json.dumps({'scope': 'static candidates; not a complete button or path inventory',
                      'html_controls': parser.items, 'dynamic_button_candidates': dynamic,
                      'dynamic_creation_sites': creation_sites},
                     ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
