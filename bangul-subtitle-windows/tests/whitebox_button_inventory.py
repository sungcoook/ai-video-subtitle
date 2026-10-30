"""화이트박스 검사의 출발점이 되는 버튼 목록을 정적으로 뽑아 JSON 으로 출력한다.

index.html 의 버튼·role=button/menuitem/radio 요소와, frontend/*.js 에서 button(...) 도우미나
createElement('button') 으로 동적으로 만드는 위치를 모은다. 정적 후보일 뿐이므로 동적 컨트롤과
상태별 경로는 사람이 따로 검토해야 한다(출력의 scope 필드가 이를 밝힌다).
"""
from html.parser import HTMLParser
from pathlib import Path
import json
import re

ROOT = Path(__file__).resolve().parents[1]


class Buttons(HTMLParser):
    def __init__(self):
        super().__init__()
        self.items = []
        # 지금 읽고 있는 <button> — 안쪽 글자를 text 로 모은다.
        self.active = None
        # index.html 이 불러오는 스크립트 파일 이름(동적 생성 위치가 실제로 쓰이는지 표시용).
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
