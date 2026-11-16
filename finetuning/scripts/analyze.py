"""통계 비교와 최종 선택(서버에서 실험마다 queue.sh 가 부르고, 이 PC 에서 다시 돌려도 된다).

사용: python scripts/analyze.py
입력: experiments/<id>/samples/gen_val.jsonl·gen_ood.jsonl(행별 생성 결과), metrics.json, config.json
출력: ANALYSIS.md, plots/ALL_ci.png

방법(README §3.5):
- 행 점수: val 은 목차 하나의 (choice_match + kind_acc + evidence_iou)/3 을 상·중·하 평균한 값이다. 형식 실패면 0 이다.
  ood 는 1 − (결함 4종 평균)이다: 유형·부정어 불일치, 금지어, 줄 번호 참조(문항 비율)와 같은 목차 질문 중복(0/1).
  eval_generate.py 의 ood_score 와 같은 정의다. 형식 실패면 0 이다.
- E000(원래 모델)과 같은 행끼리 짝지어 차이를 구한다(paired). 행을 복원 추출해 평균 차이를 2,000번 다시 계산하고
  (bootstrap, Efron & Tibshirani 1993), 2.5%·97.5% 분위수를 95% 신뢰구간으로 쓴다.
- 부호 검정(sign test): 나아진 행과 나빠진 행 수로 양측 이항 p 값을 구한다. 분포 가정이 없다.
- 시드 반복: config 의 group 이 같은 실험을 묶어 평균 ± 표준편차를 낸다(Bouthillier et al. 2021: 시드 분산을 보고하라).
- 최종 선택: (1) val 차이의 95% CI 하한 > 0, (2) ood 점수가 E000 이상, (3) 앱처럼 다시 만든 뒤 ood 중복 목차 비율이
  DUP_LIMIT 이하인 후보 중 val_score 평균이 가장 높은 그룹.
  0.01 이내 동점이면 eval_loss 가 낮은 쪽을 고른다.
"""
import json
import math
import random
import re
import statistics
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).resolve().parents[1]
LEVELS = ('high', 'mid', 'low')
APP = json.loads((HERE / 'data' / 'app_prompt.json').read_text(encoding='utf-8')) if (HERE / 'data' / 'app_prompt.json').exists() else None
BANNED = re.compile(APP['banned']) if APP else re.compile(r'$^')
NEGATIVE = re.compile(r'(?:아닌|않은|않는|없는|틀린|잘못된|옳지\s*않|맞지\s*않|거리가\s*먼)')
LINE_REF = re.compile(r'\[\d+\]|자막')
# 다시 만든 뒤에도 같은 질문이 되풀이되는 목차 비율 상한. 원래 모델은 0%다. 실측(realtest/E001)에서 중복은 사람이 읽어도
# 쓸 수 없는 문항이었으므로 97목차 중 4~5개(5%)까지만 허용한다(2026-11-17 사용자 결정: 선정 기준에 중복률을 넣는다)
DUP_LIMIT = .05


def iou(a, b):
    return max(0, min(a[1], b[1]) - max(a[0], b[0]) + 1) / (max(a[1], b[1]) - min(a[0], b[0]) + 1)


def row_score(row):
    if row['error']:
        return 0.0
    out, gold = row['output'], row.get('gold')
    if gold:
        parts = [((len(out[k]['choices']) == len(gold[k]['choices'])) + (out[k]['kind'] == gold[k]['kind'])
                  + iou((out[k]['evidence_start'], out[k]['evidence_end']), (gold[k]['evidence_start'], gold[k]['evidence_end']))) / 3
                 for k in LEVELS]
        return sum(parts) / 3
    kind = banned = line = 0
    for k in LEVELS:
        text = ' '.join([out[k]['question'], *out[k]['choices']])
        kind += (out[k]['kind'] == 'incorrect') != bool(NEGATIVE.search(out[k]['question']))
        banned += bool(BANNED.search(text))
        line += bool(LINE_REF.search(text))
    return 1 - (kind / 3 + banned / 3 + line / 3 + duplicated(out)) / 4


def duplicated(out):
    """eval_generate.duplicated 와 같다: 질문 유사도 ≥ .8 이거나 정답 보기 글이 같다."""
    items = [out[k] for k in LEVELS]
    return any(SequenceMatcher(None, a['question'], b['question']).ratio() >= .8
               or a['choices'][a['answer'] - 1] == b['choices'][b['answer'] - 1]
               for i, a in enumerate(items) for b in items[i + 1:])


def dup_rate(exp):
    """ood 생성 결과(다시 만든 뒤 최종) → (중복 목차 비율, 원래 모델로 대체한 비율). 형식 실패 행은 뺀다."""
    path = HERE / 'experiments' / exp / 'samples' / 'gen_ood.jsonl'
    ok = [r for r in map(json.loads, open(path, encoding='utf-8')) if not r['error']]
    if not ok:
        return 1.0, 0.0
    return sum(duplicated(r['output']) for r in ok) / len(ok), sum(bool(r.get('fallback')) for r in ok) / len(ok)


def rows_of(exp, split):
    path = HERE / 'experiments' / exp / 'samples' / f'gen_{split}.jsonl'
    if not path.exists():
        return None
    return {r['id']: row_score(r) for r in map(json.loads, open(path, encoding='utf-8'))}


def bootstrap(diffs, n=2000, seed=0):
    rng = random.Random(seed)
    means = sorted(sum(rng.choice(diffs) for _ in diffs) / len(diffs) for _ in range(n))
    return means[int(.025 * n)], means[int(.975 * n) - 1]


def sign_test(diffs):
    up, down = sum(d > 0 for d in diffs), sum(d < 0 for d in diffs)
    n = up + down
    if not n:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(0, min(up, down) + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def compare(base, other):
    shared = sorted(set(base) & set(other))
    diffs = [other[i] - base[i] for i in shared]
    low, high = bootstrap(diffs)
    return dict(n=len(shared), base=statistics.mean(base[i] for i in shared), mean=statistics.mean(other[i] for i in shared),
                diff=statistics.mean(diffs), ci=(low, high), p_sign=sign_test(diffs),
                better=sum(d > 0 for d in diffs), worse=sum(d < 0 for d in diffs))


def main():
    exps = []
    for folder in sorted((HERE / 'experiments').glob('E*')):
        if not (folder / 'DONE').exists() or not (folder / 'samples').exists():
            continue
        config = json.loads((folder / 'config.json').read_text(encoding='utf-8'))
        metrics = json.loads((folder / 'metrics.json').read_text(encoding='utf-8'))
        exps.append(dict(id=folder.name, num=folder.name.split('-')[0], group=config.get('group') or folder.name,
                         note=config.get('note', ''), eval_loss=metrics['eval_loss'],
                         val=rows_of(folder.name, 'val'), ood=rows_of(folder.name, 'ood')))
    base = next((e for e in exps if e['num'] == 'E000'), None)
    if not base:
        print('E000 없음')
        return
    lines = ['# 통계 비교와 최종 선택', '', '자동 생성(scripts/analyze.py). 방법은 README §3.5. 차이는 모두 **같은 행끼리 짝지은 E000 대비 차이**다.', '',
             '## 실험별 (E000 대비)', '',
             '| 실험 | 메모 | val 점수 | Δval [95% CI] | 나아짐/나빠짐 | 부호검정 p | ood 점수 | Δood [95% CI] | ood 중복 | 원래 모델 대체 | eval_loss |',
             '|---|---|---|---|---|---|---|---|---|---|---|']
    results = {}
    for exp in exps:
        val, ood = compare(base['val'], exp['val']), compare(base['ood'], exp['ood'])
        dup, fallback = dup_rate(exp['id'])
        results[exp['id']] = dict(val=val, ood=ood, dup=dup)
        lines.append(f"| {exp['id']} | {exp['note']} | {val['mean']:.4f} | {val['diff']:+.4f} [{val['ci'][0]:+.4f}, {val['ci'][1]:+.4f}] | "
                     f"{val['better']}/{val['worse']} | {val['p_sign']:.2g} | {ood['mean']:.4f} | {ood['diff']:+.4f} "
                     f"[{ood['ci'][0]:+.4f}, {ood['ci'][1]:+.4f}] | {dup:.1%} | {fallback:.1%} | {exp['eval_loss']:.4f} |")
    groups = defaultdict(list)
    for exp in exps:
        if exp['num'] != 'E000':
            groups[exp['group']].append(exp)
    lines += ['', '## 설정 그룹별 (시드 반복이 있으면 평균 ± 표준편차)', '',
              '| 그룹 | 실험 수 | val 점수 | ood 점수 | ood 중복(최대) | eval_loss | Δval CI 하한(최소) | 후보 조건 |', '|---|---|---|---|---|---|---|---|']
    candidates = []
    for name, members in groups.items():
        vals = [results[m['id']]['val']['mean'] for m in members]
        oods = [results[m['id']]['ood']['mean'] for m in members]
        losses = [m['eval_loss'] for m in members]
        low = min(results[m['id']]['val']['ci'][0] for m in members)
        dup = max(results[m['id']]['dup'] for m in members)
        ok = low > 0 and statistics.mean(oods) >= results[base['id']]['ood']['mean'] and dup <= DUP_LIMIT
        sd = lambda xs: f' ± {statistics.stdev(xs):.4f}' if len(xs) > 1 else ''  # noqa: E731
        lines.append(f'| {name} | {len(members)} | {statistics.mean(vals):.4f}{sd(vals)} | {statistics.mean(oods):.4f}{sd(oods)} | {dup:.1%} | '
                     f'{statistics.mean(losses):.4f}{sd(losses)} | {low:+.4f} | {"충족" if ok else "미충족"} |')
        if ok:
            candidates.append((statistics.mean(vals), -statistics.mean(losses), name, len(members)))
    lines += ['', '## 최종 선택', '']
    if candidates:
        candidates.sort(reverse=True)
        top = candidates[0]
        tied = [c for c in candidates if top[0] - c[0] <= .01]
        pick = max(tied, key=lambda c: c[1])
        lines.append(f'- 선택: **{pick[2]}** (val 점수 {pick[0]:.4f}, eval_loss {-pick[1]:.4f}, 실험 {pick[3]}개)')
        lines.append(f'- 규칙: 후보 조건(ood 중복 ≤ {DUP_LIMIT:.0%} 포함) 충족 그룹 {len(candidates)}개 중 val 점수 최고. 0.01 이내 동점 {len(tied)}개 중 eval_loss 최저.')
        if pick[3] < 3:
            lines.append('- 주의: 시드 반복이 3회 미만이다. 선택을 확정하기 전에 시드 반복 실험을 더 돌린다.')
    else:
        lines.append(f'- 아직 후보 조건(Δval 95% CI 하한 > 0, ood ≥ E000, 다시 만든 뒤 ood 중복 ≤ {DUP_LIMIT:.0%})을 충족한 그룹이 없다.')
    (HERE / 'ANALYSIS.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    others = [e for e in exps if e['num'] != 'E000']
    if others:
        fig, axes = plt.subplots(1, 2, figsize=(11, max(3, .35 * len(others) + 1)))
        for ax, split in zip(axes, ('val', 'ood')):
            for y, exp in enumerate(others):
                r = results[exp['id']][split]
                ax.errorbar(r['diff'], y, xerr=[[r['diff'] - r['ci'][0]], [r['ci'][1] - r['diff']]], fmt='o', capsize=3,
                            color='#1f6feb' if r['ci'][0] > 0 else '#d1242f' if r['ci'][1] < 0 else '#888')
            ax.axvline(0, color='#666', ls='--', lw=1)
            ax.set_yticks(range(len(others)), [e['num'] for e in others])
            ax.set(xlabel=f'{split} score difference vs E000 (95% bootstrap CI)', title=f'{split}: improvement over base model')
            ax.grid(alpha=.3, axis='x')
        fig.tight_layout()
        (HERE / 'plots').mkdir(exist_ok=True)
        fig.savefig(HERE / 'plots' / 'ALL_ci.png', dpi=150)
        plt.close(fig)
    print('analysis', len(exps))


if __name__ == '__main__':
    assert sign_test([1, 1, 1, 1, 1, 1, 1, -1]) < .08 and sign_test([1, -1]) == 1.0
    assert iou((1, 3), (2, 4)) == .5
    main()
