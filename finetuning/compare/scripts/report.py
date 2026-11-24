"""비교 결과 보고서(README §3). out/ 을 읽어 RESULTS.md 와 사람 판정용 표본(samples/, Git 제외)을 쓴다.

사용: bangul-subtitle-windows/.venv/Scripts/python.exe -I -X utf8 finetuning/compare/scripts/report.py
"""
import hashlib
import json
import random
import statistics
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
BASELINE = ('qwen', 'fixed')


def choices_of(item):
    return [item[f'answer_{n}'] for n in range(1, 6) if item[f'answer_{n}']]


def key_of(item):
    return hashlib.sha256(json.dumps([item['question'], *[item[f'answer_{n}'] for n in range(1, 6)]],
                                     ensure_ascii=False).encode()).hexdigest()[:16]


def grams(text):
    text = ''.join(text.split())
    return {text[at:at + 3] for at in range(max(0, len(text) - 2))}


def overlap(text, script):
    mine = grams(text)
    return len(mine & grams(script)) / len(mine) if mine else 0.0


def item_stats(item, judges):
    choices, answer = choices_of(item), item['answer'][0]
    lengths = [len(text) for text in choices]
    others = [length for at, length in enumerate(lengths, 1) if at != answer]
    script = item['question_script']
    wrong_overlap = statistics.mean(overlap(text, script) for at, text in enumerate(choices, 1) if at != answer)
    row = dict(choices=len(choices), answer=answer, review=item['verification'] == 'review',
               reasons=item['verification_reasons'],
               longest=lengths[answer - 1] > max(others), length_ratio=lengths[answer - 1] / statistics.mean(others),
               overlap_gap=overlap(choices[answer - 1], script) - wrong_overlap)
    for name, picks in judges.items():
        picked = picks.get(key_of(item))
        row[f'blind_{name}'] = None if picked is None else int(picked == answer)
    return row


def adjusted(rows, field):
    """우연 보정 정답률 = (맞힌 비율 − 평균 1/보기 수) / (1 − 평균 1/보기 수). 판정 없는 문항은 뺀다."""
    usable = [row for row in rows if row.get(field) is not None]
    if not usable:
        return None
    chance = statistics.mean(1 / row['choices'] for row in usable)
    return (statistics.mean(row[field] for row in usable) - chance) / (1 - chance)


def blind_mean(rows, names):
    values = [adjusted(rows, f'blind_{name}') for name in names]
    values = [value for value in values if value is not None]
    return statistics.mean(values) if values else None


def bootstrap(by_clip, base_by_clip, names, rounds=10000):
    """영상(구간) 단위 짝 부트스트랩: (설정 − 기준) 강의 없이 풀림 평균 차이의 95% 구간."""
    clips = sorted(set(by_clip) & set(base_by_clip))
    if len(clips) < 3:
        return None
    rng, diffs = random.Random(7), []
    for _ in range(rounds):
        pick = [rng.choice(clips) for _ in clips]
        mine = blind_mean([row for clip in pick for row in by_clip[clip]], names)
        base = blind_mean([row for clip in pick for row in base_by_clip[clip]], names)
        if mine is not None and base is not None:
            diffs.append(mine - base)
    if not diffs:   # 판정이 아직 없는 설정
        return None
    diffs.sort()
    return diffs[int(.025 * len(diffs))], diffs[int(.975 * len(diffs)) - 1]


def pct(value):
    return '-' if value is None else f'{100 * value:.1f}%'


def main():
    judges = {}
    for path in (HERE / 'out/judge').glob('*.jsonl'):
        judges[path.stem] = {row['key']: row['picked'] for row in map(json.loads, path.open(encoding='utf-8'))}
    names = sorted(judges)
    configs = defaultdict(lambda: dict(by_clip=defaultdict(list), chapters=0, empty=0, seconds=[], peak=0, items=[]))
    for path in sorted((HERE / 'out/gen').glob('*/*/*.json')):
        if '.seed' in path.name:
            continue   # best3 후보 시드는 best3 결과로만 본다
        model, technique, clip = path.parts[-3], path.parts[-2], path.stem
        data = json.loads(path.read_text(encoding='utf-8'))
        config = configs[(model, technique)]
        for chapter in data['result']['chapters']:
            config['chapters'] += 1
            config['empty'] += not chapter['question_answer']
            for item in chapter['question_answer']:
                config['by_clip'][clip].append(item_stats(item, judges))
                config['items'].append((clip, item))
        config['seconds'].append(data['seconds'] / max(1, len(data['result']['chapters'])))
        config['peak'] = max(config['peak'], (data.get('metrics') or {}).get('peak_rss_bytes', 0))
    base = configs.get(BASELINE)
    lines = ['# 비교 결과 (자동 생성: scripts/report.py)', '',
             f'판정 모델: {", ".join(names) or "없음"}. 강의 없이 풀림은 우연 보정값(0 = 찍은 것과 같음, 낮을수록 좋음).', '',
             '| 모델 | 기법 | 구간 | 목차 | 문항 | 빈 목차 | 강의 없이 풀림(평균) | 기준 대비 차 [95% CI] | '
             + ' | '.join(f'풀림({name})' for name in names)
             + ' | 정답 혼자 최장 | 정답 길이 비 | 자막 겹침 차 | 확인 필요 | 목차당 초 | 최대 메모리 |',
             '|' + '---|' * (16 + len(names))]
    for (model, technique), config in sorted(configs.items()):
        rows = [row for clip_rows in config['by_clip'].values() for row in clip_rows]
        if not rows:
            continue
        ci = bootstrap(config['by_clip'], base['by_clip'], names) if base and (model, technique) != BASELINE else None
        diff = (blind_mean(rows, names) or 0) - (blind_mean([r for v in base['by_clip'].values() for r in v], names) or 0) \
            if base else None
        lines.append(' | '.join([
            f'| {model}', technique, str(len(config['by_clip'])), str(config['chapters']), str(len(rows)),
            pct(config['empty'] / config['chapters']), pct(blind_mean(rows, names)),
            '-' if ci is None else f'{100 * diff:+.1f}%p [{100 * ci[0]:+.1f}, {100 * ci[1]:+.1f}]',
            *[pct(adjusted(rows, f'blind_{name}')) for name in names],
            pct(statistics.mean(row['longest'] for row in rows)),
            f"{statistics.mean(row['length_ratio'] for row in rows):.2f}",
            f"{statistics.mean(row['overlap_gap'] for row in rows):+.2f}",
            pct(statistics.mean(row['review'] for row in rows)),
            f"{statistics.mean(config['seconds']):.0f}", f"{config['peak'] / 2**30:.1f}GB"]) + ' |')
    lines += ['', '## 세부', '']
    for (model, technique), config in sorted(configs.items()):
        rows = [row for clip_rows in config['by_clip'].values() for row in clip_rows]
        if rows:
            lines.append(f"- **{model} / {technique}**: 보기 수 {dict(sorted(Counter(r['choices'] for r in rows).items()))}, "
                         f"정답 위치 {dict(sorted(Counter(r['answer'] for r in rows).items()))}, "
                         f"확인 필요 사유 {dict(Counter(reason for r in rows for reason in r['reasons']).most_common())}")
    (HERE / 'RESULTS.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    # 사람 판정용 표본: 설정을 가린 채 설정마다 40문항(무작위). 정답표는 따로 둔다.
    rng, sample, keys = random.Random(11), [], []
    for (model, technique), config in sorted(configs.items()):
        for clip, item in rng.sample(config['items'], min(40, len(config['items']))):
            sample.append((clip, item, f'{model}/{technique}'))
    rng.shuffle(sample)
    out = HERE / 'samples'
    out.mkdir(exist_ok=True)
    text = []
    for number, (clip, item, config) in enumerate(sample, 1):
        keys.append(dict(number=number, config=config, clip=clip, answer=item['answer'][0]))
        text += [f'## {number}. [{item["question_level"]}] {item["question"]}',
                 *[f'{n}. {choice}' for n, choice in enumerate(choices_of(item), 1)],
                 f'- 근거 자막: {item["question_script"]}', '']
    (out / 'blind_sample.md').write_text('\n'.join(text), encoding='utf-8')
    (out / 'blind_key.json').write_text(json.dumps(keys, ensure_ascii=False, indent=1), encoding='utf-8')
    print('\n'.join(lines))


if __name__ == '__main__':
    assert abs(overlap('가나다라', '가나다라마') - 1) < 1e-9 and overlap('가나다', '라마바') == 0
    assert adjusted([dict(choices=4, b=1), dict(choices=4, b=0)], 'b') == (0.5 - 0.25) / 0.75
    main()
