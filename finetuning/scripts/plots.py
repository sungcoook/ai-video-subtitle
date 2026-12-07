"""그래프·결과표 만들기(서버에서 실험마다 queue.sh 가 부르고, 이 PC 에서 다시 돌려도 된다).

사용: python scripts/plots.py
이름 규칙(README §4): 실험별 그래프는 experiments/<id>/plots/<번호>_<지표>.png (예: E003_loss.png),
실험 비교 그래프는 plots/ALL_<지표>.png. 결과표는 RESULTS.md, 실험별 보고서는 experiments/<id>/report.md.

전체 흐름에서의 위치:
  queue.sh 가 실험이 DONE 이 된 직후 부른다(reeval.sh 도 다시 잰 뒤 부른다). metrics.json 이 있는 모든 실험을 매번 다시 그린다.
  입력은 train.py 의 config.json·metrics.json·log_history.json 과 eval_generate.py 의 gen_metrics.json 이다
  (samples/ 는 읽지 않는다). ALL_ci.png 와 ANALYSIS.md 는 이 파일이 아니라 analyze.py 가 만든다.
  그림의 글(축·제목·범례)은 영어, 보고서·결과표는 한국어다.

의존:
  matplotlib - 파이썬 그래프 라이브러리. 손실·정확도 곡선, 학습률, 그룹별 손실 막대, 생성 지표 막대, 산점도를 PNG 로 쓴다.
               화면 없는 서버에서도 그림 파일을 쓰도록 Agg(파일 전용) 백엔드를 고른다.
               font_manager 로 설치된 한글 글꼴을 찾는다.
  표준 라이브러리만 그 밖에 쓴다. 앱 코드는 import 하지 않는다.
"""
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')   # pyplot 을 불러오기 전에 골라야 한다(그래서 아래 import 가 E402 예외다)
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402

# 그룹 이름(국어·초등 등) 한글 표시: 서버는 fonts-nanum, 윈도우는 맑은 고딕. 없으면 기본 글꼴(한글이 네모로 보임)
for _font in ('NanumGothic', 'Malgun Gothic'):
    if any(f.name == _font for f in font_manager.fontManager.ttflist):
        plt.rcParams['font.family'] = _font
        break
plt.rcParams['axes.unicode_minus'] = False   # 한글 글꼴에 유니코드 빼기 기호가 없어 네모로 보이는 것을 막는다

HERE = Path(__file__).resolve().parents[1]
BASELINE = 'E000'   # 기준선(회색 점선)과 표의 비교 열에 쓰는 원래 모델 실험 번호


def load(path):
    """JSON 파일 → 값. 없으면 None(아직 생성 평가가 끝나지 않은 실험 등)."""
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else None


def smooth(values, k=10):
    """뒤로 k 개 이동 평균. 앞쪽 k−1 개는 있는 값만으로 평균한다. step 마다 흔들리는 train loss 를 읽기 쉽게 한다."""
    return [sum(values[max(0, i - k + 1):i + 1]) / len(values[max(0, i - k + 1):i + 1]) for i in range(len(values))]


def experiments():
    """experiments/E* 가운데 metrics.json 이 있는 실험 목록(이름 순 = 번호 순). DONE 여부는 보지 않는다.

    각 원소: id, num(번호 부분), folder, config, metrics, gen(gen_metrics.json 또는 None), log(log_history 또는 [])
    """
    found = []
    for folder in sorted((HERE / 'experiments').glob('E*')):
        metrics = load(folder / 'metrics.json')
        if metrics:
            found.append(dict(id=folder.name, num=folder.name.split('-')[0], folder=folder, config=load(folder / 'config.json'),
                              metrics=metrics, gen=load(folder / 'gen_metrics.json'), log=load(folder / 'log_history.json') or []))
    return found


def curves(log):
    """log_history → (train: [(epoch, loss, lr)], evals: [(epoch, eval_loss)], acc: [(epoch, eval_acc, train_acc)]).
    x 는 epoch 이다. 정확도 기록에는 step 만 있으므로 학습 기록의 epoch/step 비로 바꾼다."""
    # train loss 기록에는 epoch 과 step 이 함께 있다. 마지막 기록으로 step 하나가 몇 epoch 인지 구한다
    steps = [e for e in log if 'loss' in e and e.get('step')]
    per_step = steps[-1]['epoch'] / steps[-1]['step'] if steps else 0
    train = [(e['epoch'], e['loss'], e.get('learning_rate')) for e in log if 'loss' in e]
    # step 0 의 eval_loss(학습하지 않은 E000 의 최종 평가)는 뺀다. train.py 의 학습 뒤 최종 평가(최적 체크포인트를 되불러 잰 값)도
    # 마지막 step 으로 기록되어 있어, 곡선 맨 끝에 최적 체크포인트의 손실이 한 점 더 찍힌다
    evals = [(e['epoch'], e['eval_loss']) for e in log if 'eval_loss' in e and e['step'] > 0]
    acc = [(e['step'] * per_step, e['eval_token_accuracy'], e['train_token_accuracy']) for e in log if 'eval_token_accuracy' in e]
    return train, evals, acc


def per_experiment(exp, base):
    """실험 하나의 그림(experiments/<id>/plots/<번호>_*.png)과 보고서(report.md)를 쓴다.

    입력: exp - experiments() 의 원소, base - E000 원소 또는 None(기준선을 그리지 않는다)
    출력 파일: <번호>_curves(발표용 한 장), <번호>_loss·_token_acc(같은 내용의 개별 그림), <번호>_lr(학습률),
               <번호>_group_loss(과목·학교급별 검증 손실 막대, E000 과 나란히). 학습 기록이 없으면(E000) 곡선 그림은 없다.
    """
    train, evals, acc = curves(exp['log'])
    plots = exp['folder'] / 'plots'
    plots.mkdir(exist_ok=True)
    num = exp['num']
    if train:
        epochs = [t[0] for t in train]
        best_step, total = exp['metrics'].get('best_step'), exp['metrics'].get('total_steps')
        # 선택된(검증 손실 최저) 체크포인트의 위치를 step 비율로 epoch 축에 옮긴다(녹색 점선)
        best_epoch = best_step / total * epochs[-1] if best_step and total else None
        # 발표용 한 장: 왼쪽 loss(train·val), 오른쪽 score(train·val 토큰 정확도). x 는 epoch
        fig, axes = plt.subplots(1, 2, figsize=(12, 4.5))
        # 패널마다 (축, 파일 이름에 쓸 지표 이름, 제목, [(x, y, 선 모양, 범례, 색)…], E000 기준값)
        panels = (
            (axes[0], 'loss', 'Cross-entropy loss (response tokens, lower is better)',
             [(epochs, smooth([t[1] for t in train]), '-', 'train loss (moving avg 10 steps)', '#1f6feb'),
              ([e[0] for e in evals], [e[1] for e in evals], 'o-', 'val loss', '#d1242f')],
             base and base['metrics'].get('eval_loss')),
            (axes[1], 'token_acc', 'Score: next-token accuracy (response tokens, higher is better)',
             [([a[0] for a in acc], [a[2] for a in acc], 's-', 'train score (225-row probe)', '#1f6feb'),
              ([a[0] for a in acc], [a[1] for a in acc], 'o-', 'val score', '#d1242f')],
             base and base['metrics'].get('eval_token_accuracy')))
        for ax, name, label, series, base_value, in panels:
            for xs, ys, style, legend, color in series:
                if xs:
                    ax.plot(xs, ys, style, color=color, lw=1.8, ms=4, label=legend)
            if name == 'loss':
                ax.plot(epochs, [t[1] for t in train], color='#9ab', lw=.6, alpha=.6, label='train loss (per step)')
            if base_value:
                ax.axhline(base_value, color='#666', ls='--', lw=1, label=f'{BASELINE} base model (val)')
            if best_epoch:
                ax.axvline(best_epoch, color='#2da44e', ls=':', lw=1.2, label=f'selected checkpoint (epoch {best_epoch:.2f})')
            ax.set(xlabel='epoch', ylabel=label.split(' (')[0], title=label)
            ax.grid(alpha=.3)
            ax.legend(fontsize=8)
            single, sax = plt.subplots(figsize=(7, 4))   # 실험별 개별 그림도 같은 내용으로 남긴다
            for xs, ys, style, legend, color in series:
                if xs:
                    sax.plot(xs, ys, style, color=color, lw=1.8, ms=4, label=legend)
            if base_value:
                sax.axhline(base_value, color='#666', ls='--', lw=1, label=f'{BASELINE} base model (val)')
            if best_epoch:
                sax.axvline(best_epoch, color='#2da44e', ls=':', lw=1.2, label='selected checkpoint')
            sax.set(xlabel='epoch', ylabel=label.split(' (')[0], title=f"{exp['id']} — {name}")
            sax.grid(alpha=.3)
            sax.legend(fontsize=8)
            single.tight_layout()
            single.savefig(plots / f'{num}_{name}.png', dpi=150)
            plt.close(single)
        fig.suptitle(exp['id'])
        fig.tight_layout()
        fig.savefig(plots / f'{num}_curves.png', dpi=150)
        plt.close(fig)
        fig, ax = plt.subplots(figsize=(7, 3))
        ax.plot(epochs, [t[2] for t in train], color='#8250df')
        ax.set(xlabel='epoch', ylabel='learning rate', title=f"{exp['id']} — lr schedule")
        ax.grid(alpha=.3)
        fig.tight_layout()
        fig.savefig(plots / f'{num}_lr.png', dpi=150)
        plt.close(fig)
    groups = exp['metrics'].get('groups') or {}
    if groups:
        names = sorted(groups)
        fig, ax = plt.subplots(figsize=(7, 4))
        width = .38
        xs = range(len(names))
        if base and exp['id'] != base['id']:
            ax.bar([x - width / 2 for x in xs], [base['metrics']['groups'].get(n, {}).get('loss', 0) for n in names], width,
                   color='#999', label=BASELINE)
        ax.bar([x + width / 2 for x in xs], [groups[n]['loss'] for n in names], width, color='#1f6feb', label=exp['id'])
        ax.set_xticks(list(xs), [n.split(':')[1] for n in names], fontsize=8)
        ax.set(ylabel='validation loss', title=f"{exp['id']} — validation loss by group (subject/school)")
        ax.legend(fontsize=8)
        ax.grid(alpha=.3, axis='y')
        fig.tight_layout()
        fig.savefig(plots / f'{num}_group_loss.png', dpi=150)
        plt.close(fig)
    report(exp, base)


def fmt(value, digits=4):
    """표 칸 글: None → '—', 실수 → 소수 digits 자리, 그 밖 → str."""
    return '—' if value is None else (f'{value:.{digits}f}' if isinstance(value, float) else str(value))


# 보고서·비교 그림에 싣는 생성 지표(eval_generate.score 의 키). val 은 정답 비교, ood 는 결함 지표
GEN_KEYS = ('format_ok', 'choice_match', 'kind_acc', 'evidence_iou', 'val_score')
OOD_KEYS = ('format_ok', 'kind_consistency', 'banned_rate', 'line_ref_rate', 'dup_rate', 'ood_score')


def report(exp, base):
    """experiments/<id>/report.md: 설정 표, 손실·토큰 정확도(E000 과 비교), 그룹별 손실, 생성 지표, 그 실험의 그림 목록.

    호출: per_experiment 끝(그림을 다 쓴 뒤라 plots/*.png 목록에 이번 그림이 들어간다)
    """
    cfg, m, gen = exp['config'], exp['metrics'], exp['gen'] or {}
    lines = [f"# {exp['id']}", '', cfg.get('note') or '', '', '## 설정', '',
             '| 키 | 값 |', '|---|---|'] + [f'| {k} | `{v}` |' for k, v in cfg.items() if k != 'note']
    lines += ['', '## 손실·토큰 정확도 (검증셋, 최적 체크포인트)', '', '| 지표 | 이 실험 | E000 원래 모델 |', '|---|---|---|',
              f"| eval_loss | {fmt(m['eval_loss'])} | {fmt(base and base['metrics']['eval_loss'])} |",
              f"| eval_token_accuracy | {fmt(m.get('eval_token_accuracy'))} | {fmt(base and base['metrics'].get('eval_token_accuracy'))} |",
              f"| best_step / total | {m.get('best_step')} / {m.get('total_steps')} | — |",
              f"| 학습 시간(초) / 최대 VRAM(GB) | {m['train_seconds']} / {m['peak_vram_gb']} | — |",
              f"| 학습·검증 행 수 | {m['n_train']} / {m['n_val']} | — |", '',
              '| 그룹 | n | 이 실험 loss | E000 loss |', '|---|---|---|---|']
    for name, value in sorted((m.get('groups') or {}).items()):
        lines.append(f"| {name} | {value['n']} | {fmt(value['loss'])} | {fmt(base and base['metrics']['groups'].get(name, {}).get('loss'))} |")
    if gen:
        base_gen = (base and base['gen']) or {}
        lines += ['', '## 생성 평가 (앱과 같은 조건: llama-server · Q4_K_M · JSON 스키마)', '',
                  '| 셋 | 지표 | 이 실험 | E000 원래 모델 |', '|---|---|---|---|']
        for split, keys in (('val', GEN_KEYS), ('ood', OOD_KEYS)):
            for key in keys:
                lines.append(f"| {split} | {key} | {fmt(gen.get(split, {}).get(key))} | {fmt(base_gen.get(split, {}).get(key))} |")
        lines += ['', f"난이도별 보기 수 분포(2~5지) val: `{gen.get('val', {}).get('choices_by_level')}` · ood: `{gen.get('ood', {}).get('choices_by_level')}`"]
    lines += ['', '## 그래프', ''] + [f'![{p.stem}](plots/{p.name})' for p in sorted((exp['folder'] / 'plots').glob('*.png'))]
    (exp['folder'] / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')


def compare(found, base):
    """모든 실험을 한 장에 모은 그림(plots/ALL_eval_curves·ALL_gen_metrics·ALL_loss_vs_score.png)과 RESULTS.md 결과표를 쓴다.

    RESULTS.md 는 README 첫머리가 가리키는 실험 결과표다. 실험이 끝날 때마다 통째로 다시 쓴다.
    """
    out = HERE / 'plots'
    out.mkdir(exist_ok=True)
    fig, axes = plt.subplots(1, 2, figsize=(11, 4))
    for exp in found:
        _, evals, acc = curves(exp['log'])
        if evals:
            axes[0].plot([e[0] for e in evals], [e[1] for e in evals], 'o-', ms=3, label=exp['num'])
        if acc:
            axes[1].plot([a[0] for a in acc], [a[1] for a in acc], 'o-', ms=3, label=exp['num'])
    if base:
        axes[0].axhline(base['metrics']['eval_loss'], color='#666', ls='--', label=f'{BASELINE} base')
        axes[1].axhline(base['metrics'].get('eval_token_accuracy') or 0, color='#666', ls='--', label=f'{BASELINE} base')
    axes[0].set(xlabel='epoch', ylabel='validation loss', title='Validation loss by experiment')
    axes[1].set(xlabel='epoch', ylabel='validation score (token accuracy)', title='Validation score by experiment')
    for ax in axes:
        ax.grid(alpha=.3)
        ax.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(out / 'ALL_eval_curves.png', dpi=150)
    plt.close(fig)
    # 생성 평가까지 끝난 실험만 생성 지표 막대와 손실 대 점수 산점도에 넣는다
    with_gen = [e for e in found if e['gen']]
    if with_gen:
        metrics = [('val', k) for k in GEN_KEYS[1:]] + [('ood', 'ood_score'), ('ood', 'line_ref_rate'), ('ood', 'banned_rate')]
        fig, ax = plt.subplots(figsize=(max(8, 1.3 * len(metrics) * len(with_gen) / 3), 4.5))
        width = .8 / len(with_gen)
        for i, exp in enumerate(with_gen):
            ax.bar([x + i * width for x in range(len(metrics))], [exp['gen'][s].get(k) or 0 for s, k in metrics], width, label=exp['num'])
        ax.set_xticks([x + .4 - width / 2 for x in range(len(metrics))], [f'{s}\n{k}' for s, k in metrics], fontsize=8)
        ax.set(ylim=(0, 1), title='Generation metrics (app conditions: Q4_K_M + JSON schema)')
        ax.grid(alpha=.3, axis='y')
        ax.legend(fontsize=7, ncol=4)
        fig.tight_layout()
        fig.savefig(out / 'ALL_gen_metrics.png', dpi=150)
        plt.close(fig)
        fig, ax = plt.subplots(figsize=(7, 4))
        for exp in with_gen:
            ax.scatter(exp['metrics']['eval_loss'], exp['gen']['val'].get('val_score') or 0, s=40)
            ax.annotate(exp['num'], (exp['metrics']['eval_loss'], exp['gen']['val'].get('val_score') or 0), fontsize=8)
        ax.set(xlabel='validation loss (lower is better)', ylabel='val_score (higher is better)', title='Loss vs generation score')
        ax.grid(alpha=.3)
        fig.tight_layout()
        fig.savefig(out / 'ALL_loss_vs_score.png', dpi=150)
        plt.close(fig)
    rows = ['# 실험 결과표', '', '자동 생성(scripts/plots.py). 지표 정의는 README §3, 생성 조건은 앱과 같다.', '',
            '| 실험 | 메모 | eval_loss ↓ | token_acc ↑ | val_score ↑ | choice_match | kind_acc | evidence_iou | ood_score ↑ | ood line_ref ↓ | 학습(분) |',
            '|---|---|---|---|---|---|---|---|---|---|---|']
    for exp in found:
        gen = exp['gen'] or {}
        val, ood = gen.get('val', {}), gen.get('ood', {})
        rows.append(f"| [{exp['id']}](experiments/{exp['id']}/report.md) | {exp['config'].get('note', '')} | {fmt(exp['metrics']['eval_loss'])} | "
                    f"{fmt(exp['metrics'].get('eval_token_accuracy'))} | {fmt(val.get('val_score'))} | {fmt(val.get('choice_match'))} | "
                    f"{fmt(val.get('kind_acc'))} | {fmt(val.get('evidence_iou'))} | {fmt(ood.get('ood_score'))} | {fmt(ood.get('line_ref_rate'))} | "
                    f"{exp['metrics']['train_seconds'] / 60:.1f} |")
    rows += ['', '![검증 곡선](plots/ALL_eval_curves.png)', '', '![생성 지표](plots/ALL_gen_metrics.png)', '',
             '![손실 대 점수](plots/ALL_loss_vs_score.png)']
    (HERE / 'RESULTS.md').write_text('\n'.join(rows) + '\n', encoding='utf-8')


if __name__ == '__main__':
    # 순서: 실험별 그림·보고서 → 비교 그림·RESULTS.md. 마지막 줄 'plots <수>' 는 run.log 확인용
    found = experiments()
    base = next((e for e in found if e['num'] == BASELINE), None)
    for exp in found:
        per_experiment(exp, base)
    compare(found, base)
    print('plots', len(found))
