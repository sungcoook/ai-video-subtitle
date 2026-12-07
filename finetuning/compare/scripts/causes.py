"""원인 분석: 강의 없이 풀린 문항에 어떤 단서가 있었나(README §7). out/ 을 읽어 단서별 풀림 비율을 찍는다.

사용: bangul-subtitle-windows/.venv/Scripts/python.exe -I -X utf8 finetuning/compare/scripts/causes.py [--dump N]
단서(문항 단위, 겉모양만 본다):
  longest    정답이 혼자 가장 긴 보기
  shortest   정답이 혼자 가장 짧은 보기
  q_overlap  질문과 문자 3-gram 이 가장 많이 겹치는 보기가 정답(혼자)
  odd_form   정답만 숫자/'약'/괄호/문장 끝 모양이 다르다
  hedge      오답에만 '항상·반드시·전혀·모든·오직·절대·무조건·완전히·만으로' 같은 극단어가 있다(HEDGES)
  script     정답이 자막과 가장 많이 겹치는 보기(혼자)  ← 판정자는 자막을 못 보므로 단서가 아니라 대조용
단서가 하나도 없는데 두 판정자가 모두 맞힌 문항은 '배경지식으로 풀림' 후보로 --dump 로 뽑아 사람이 읽는다.

입력: out/gen(생성 결과, best3 와 그 후보 시드는 뺀다), out/judge(판정). 판정 모델 두 개가 모두 판정한 문항만 센다.
출력: 화면에 마크다운 표(README §7.1 의 근거)와 난이도별·보기 수별 '둘 다 맞힘' 비율. --dump N 이면 samples/clean_solved.md.
전체 흐름에서의 위치: run.py·report.py 다음의 원인 분석 도구다. 결과 파일을 고치지 않는다.
의존: report.py 의 choices_of(보기 목록)·grams(문자 3-gram)·key_of(문항 키). 앱 코드는 import 하지 않는다.
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]           # finetuning/compare/
sys.path.insert(0, str(Path(__file__).parent))       # 같은 폴더의 report.py 를 모듈로 불러오려고 경로에 넣는다
from report import choices_of, grams, key_of  # noqa: E402

# 극단어. 이 말이 오답에만 있으면 '그 보기는 지나치게 단정적이라 틀렸다'는 상식으로 지울 수 있다
HEDGES = ('항상', '반드시', '전혀', '모든', '오직', '절대', '무조건', '완전히', '만으로')


def only_max(values, at):
    """values[at] 이 최댓값이고 그 최댓값이 하나뿐인가(동점이면 단서로 보지 않는다)."""
    return values[at] == max(values) and values.count(max(values)) == 1


def form(text):
    """보기 글의 겉모양 (숫자 포함, '약'으로 시작, 괄호 포함, '다'·'것'·'때문'으로 끝남). odd_form 비교용."""
    return (bool(re.search(r'\d', text)), text.strip().startswith('약'), '(' in text, text.rstrip().endswith(('다', '것', '때문')))


def cues(item):
    """문항 하나 → {단서 이름: 있음 여부}. 이름과 뜻은 모듈 머리 설명과 같다. answer 는 0부터인 위치다."""
    choices, answer = choices_of(item), item['answer'][0] - 1
    lengths = [len(text) for text in choices]
    q = grams(item['question'])
    q_hits = [len(grams(text) & q) for text in choices]
    s = grams(item['question_script'])
    # 자막 겹침은 보기 길이에 따라 커지지 않게 보기 자신의 3-gram 수로 나눈 비율로 잰다
    s_hits = [len(grams(text) & s) / max(1, len(grams(text))) for text in choices]
    forms = [form(text) for text in choices]
    others = [forms[at] for at in range(len(choices)) if at != answer]
    return dict(
        longest=only_max(lengths, answer),
        shortest=only_max([-n for n in lengths], answer),
        q_overlap=q_hits[answer] > 0 and only_max(q_hits, answer),
        # 오답들끼리는 모양이 모두 같고, 정답만 그 모양과 다를 때
        odd_form=bool(others) and all(f != forms[answer] for f in others) and len(set(others)) == 1,
        hedge=not any(h in choices[answer] for h in HEDGES) and any(h in choices[at] for at in range(len(choices))
                                                                      for h in HEDGES if at != answer),
        script=only_max(s_hits, answer))


def main(dump):
    """단서별로 '두 판정자 모두 맞힘' 비율을 단서가 있는 문항과 없는 문항으로 나눠 찍는다. dump - 뽑아 쓸 문항 수(0 이면 안 씀)."""
    # judges: {문항 키: {판정 모델: 맞힘 1/0}}. 판정 실패(고른 번호 0)는 0 이다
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
                # 판정 모델 두 개(qwen·gemma)가 모두 판정한 문항만 센다. both = 둘 다 맞힘, none = 둘 다 틀림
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
    # 겉 단서: 판정자가 볼 수 있는 것만(script 는 자막과의 겹침이라 판정자가 쓸 수 없는 대조용이다)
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
    # 겉 단서가 없는데 둘 다 맞힌 문항을 앞에서부터 dump 개 적는다(정답 보기에 * 표시). 사람이 배경지식 문항인지 읽는다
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
    # 자체 검사: 정답(2번)이 혼자 가장 길고, 오답 '항상 0도'에만 극단어가 있으며, 정답이 가장 짧지는 않다
    test = dict(question='물의 끓는점은?', question_script='물은 100도에서 끓는다', answer=[2],
                answer_1='50도', answer_2='물은 100도에서 끓는다', answer_3='항상 0도', answer_4='', answer_5='')
    assert cues(test)['longest'] and cues(test)['hedge'] and not cues(test)['shortest']
    parser = argparse.ArgumentParser()
    parser.add_argument('--dump', type=int, default=0)
    main(parser.parse_args().dump)
