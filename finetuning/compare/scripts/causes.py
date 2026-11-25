"""원인 분석: 강의 없이 풀린 문항에 어떤 단서가 있었나(README §7). out/ 을 읽어 단서별 풀림 비율을 찍는다.

사용: bangul-subtitle-windows/.venv/Scripts/python.exe -I -X utf8 finetuning/compare/scripts/causes.py [--dump N]
단서(문항 단위, 겉모양만 본다):
  longest    정답이 혼자 가장 긴 보기
  shortest   정답이 혼자 가장 짧은 보기
  q_overlap  질문과 문자 3-gram 이 가장 많이 겹치는 보기가 정답(혼자)
  odd_form   정답만 숫자/'약'/괄호/문장 끝 모양이 다르다
  hedge      오답에만 '항상·반드시·전혀·모든·오직·만' 같은 극단어가 있다
  script     정답이 자막과 가장 많이 겹치는 보기(혼자)  ← 판정자는 자막을 못 보므로 단서가 아니라 대조용
단서가 하나도 없는데 두 판정자가 모두 맞힌 문항은 '배경지식으로 풀림' 후보로 --dump 로 뽑아 사람이 읽는다.
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).parent))
from report import choices_of, grams, key_of  # noqa: E402

HEDGES = ('항상', '반드시', '전혀', '모든', '오직', '절대', '무조건', '완전히', '만으로')


def only_max(values, at):
    return values[at] == max(values) and values.count(max(values)) == 1


def form(text):
    return (bool(re.search(r'\d', text)), text.strip().startswith('약'), '(' in text, text.rstrip().endswith(('다', '것', '때문')))


def cues(item):
    choices, answer = choices_of(item), item['answer'][0] - 1
    lengths = [len(text) for text in choices]
    q = grams(item['question'])
    q_hits = [len(grams(text) & q) for text in choices]
    s = grams(item['question_script'])
    s_hits = [len(grams(text) & s) / max(1, len(grams(text))) for text in choices]
    forms = [form(text) for text in choices]
    others = [forms[at] for at in range(len(choices)) if at != answer]
    return dict(
        longest=only_max(lengths, answer),
        shortest=only_max([-n for n in lengths], answer),
        q_overlap=q_hits[answer] > 0 and only_max(q_hits, answer),
        odd_form=bool(others) and all(f != forms[answer] for f in others) and len(set(others)) == 1,
        hedge=not any(h in choices[answer] for h in HEDGES) and any(h in choices[at] for at in range(len(choices))
                                                                      for h in HEDGES if at != answer),
        script=only_max(s_hits, answer))


def main(dump):
    judges = {}
    for path in (HERE / 'out/judge').glob('*.jsonl'):
        for row in map(json.loads, path.open(encoding='utf-8')):
            judges.setdefault(row['key'], {})[path.stem] = int(row['picked'] == row['answer'])
    rows = []
    for path in sorted((HERE / 'out/gen').glob('*/*/*.json')):
        if '.seed' in path.name or path.parts[-2] == 'best3':
            continue
        config = f'{path.parts[-3]}/{path.parts[-2]}'
        for chapter in json.loads(path.read_text(encoding='utf-8'))['result']['chapters']:
            for item in chapter['question_answer']:
                got = judges.get(key_of(item), {})
                if len(got) == 2:
                    rows.append(dict(config=config, clip=path.stem, item=item, both=all(got.values()),
                                     none=not any(got.values()), n=len(choices_of(item)), **cues(item)))
    names = ['longest', 'shortest', 'q_overlap', 'odd_form', 'hedge', 'script']
    print(f'문항 {len(rows)}개. 두 판정자 모두 맞힘 {sum(r["both"] for r in rows)}, 둘 다 틀림 {sum(r["none"] for r in rows)}')
    print('| 단서 | 있는 문항 | 그중 둘 다 맞힘 | 없는 문항 | 그중 둘 다 맞힘 |')
    print('|---|---|---|---|---|')
    for name in names:
        yes = [r for r in rows if r[name]]
        no = [r for r in rows if not r[name]]
        rate = lambda rs: f'{100 * sum(r["both"] for r in rs) / len(rs):.0f}%' if rs else '-'
        print(f'| {name} | {len(yes)} | {rate(yes)} | {len(no)} | {rate(no)} |')
    surface = [n for n in names if n != 'script']
    clean = [r for r in rows if not any(r[n] for n in surface)]
    print(f'\n겉 단서 없음 {len(clean)}개 중 둘 다 맞힘 {sum(r["both"] for r in clean)}'
          f' ({100 * sum(r["both"] for r in clean) / max(1, len(clean)):.0f}%)')
    by_level = defaultdict(list)
    for r in rows:
        by_level[r['item']['question_level']].append(r['both'])
    print('난이도별 둘 다 맞힘:', {k: f'{100 * sum(v) / len(v):.0f}% (n={len(v)})' for k, v in sorted(by_level.items())})
    by_n = defaultdict(list)
    for r in rows:
        by_n[r['n']].append(r['both'])
    print('보기 수별 둘 다 맞힘:', {k: f'{100 * sum(v) / len(v):.0f}% (n={len(v)})' for k, v in sorted(by_n.items())})
    if dump:
        out = HERE / 'samples/clean_solved.md'
        picked = [r for r in clean if r['both']][:dump]
        text = []
        for number, r in enumerate(picked, 1):
            item = r['item']
            text += [f'## {number}. ({r["config"]}, {r["clip"]}) [{item["question_level"]}] {item["question"]}',
                     *[f'{"*" if at == item["answer"][0] else " "}{at}. {c}' for at, c in enumerate(choices_of(item), 1)],
                     f'- 근거 자막: {item["question_script"]}', '']
        out.write_text('\n'.join(text), encoding='utf-8')
        print('dumped', len(picked), out)


if __name__ == '__main__':
    test = dict(question='물의 끓는점은?', question_script='물은 100도에서 끓는다', answer=[2],
                answer_1='50도', answer_2='물은 100도에서 끓는다', answer_3='항상 0도', answer_4='', answer_5='')
    assert cues(test)['longest'] and cues(test)['hedge'] and not cues(test)['shortest']
    parser = argparse.ArgumentParser()
    parser.add_argument('--dump', type=int, default=0)
    main(parser.parse_args().dump)
