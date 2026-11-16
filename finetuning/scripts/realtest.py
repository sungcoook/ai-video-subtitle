"""앱 실측 정리(이 PC 에서 실행). 앱이 실제로 만든 문제(어댑터 켬)와, 같은 자막·목차로 어댑터를 끄고 만든 문제를
목차마다 나란히 적어 사람이 전부 읽고 판정할 수 있게 한다.

사용: bangul-subtitle-windows/.venv/Scripts/python.exe -I -X utf8 finetuning/scripts/realtest.py <작업 폴더 DB> <실험 id>
  예) ... realtest.py bangul-subtitle-windows/workspace/lora-run/data/workspace.sqlite3 E001
처리:
  1) DB 의 완료된 question_runs(앱이 어댑터를 켜고 만든 결과)를 읽는다.
  2) 같은 run 의 source_snapshot·chapter_snapshot 으로 앱 코드(question_generation.generate, LlamaTextModel)를
     어댑터를 끈 채(SUBTITLE_QUESTION_LORA=off) 다시 돌린다. 이미 만든 결과(base.json)가 있으면 다시 만들지 않는다.
  3) finetuning/realtest/<실험 id>/compare.md(목차별 근거 자막·끔·켬 문항)와 lora.json·base.json 을 쓴다. Git 제외.
"""
import json
import os
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
APP = HERE.parent / 'bangul-subtitle-windows'
sys.path.insert(0, str(APP))
os.environ['SUBTITLE_QUESTION_LORA'] = 'off'   # 다시 만드는 쪽은 원래 모델이다(앱 쪽 결과는 DB 에 이미 있다)
from backend.app.analysis_model import LlamaTextModel  # noqa: E402
from backend.app.config import Settings  # noqa: E402
from backend.app.question_generation import chapter_lines, generate  # noqa: E402
from backend.app.analysis_schema import validate_source  # noqa: E402
from backend.app.summary_context import prepare_chapters  # noqa: E402


def item_lines(item):
    choices = [item[f'answer_{n}'] for n in range(1, 6) if item[f'answer_{n}']]
    out = [f"- **[{item['question_level']}] {item['question']}**"
           + (' (옳지 않은 것)' if item['fib_info'] == 'true' else '')
           + (f" — 확인 필요: {', '.join(item.get('verification_reasons') or [])}" if item.get('verification') == 'review' else '')]
    out += [f"  {n}. {text}{'  ✅' if n in item['answer'] else ''}" for n, text in enumerate(choices, 1)]
    out.append(f"  - 근거 {item['audio_start_time']}~{item['audio_end_time']}: {item['question_script'][:300]}")
    return out


def main(db_path, exp):
    out = HERE / 'realtest' / exp
    out.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(f'file:{Path(db_path).resolve()}?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    runs = db.execute("SELECT q.*, j.name FROM question_runs q JOIN jobs j ON j.id=q.job_id WHERE q.state='completed' "
                      "ORDER BY j.position").fetchall()
    lora = {r['job_id']: dict(name=r['name'], result=json.loads(r['result'])) for r in runs}
    (out / 'lora.json').write_text(json.dumps(lora, ensure_ascii=False, indent=1), encoding='utf-8')
    base_path = out / 'base.json'
    base = json.loads(base_path.read_text(encoding='utf-8')) if base_path.exists() else {}
    model = LlamaTextModel(Settings())
    try:
        for run in runs:
            if run['job_id'] in base:
                continue
            source = validate_source(json.loads(run['source_snapshot']), require_text=True)
            chapters = json.loads(run['chapter_snapshot'])
            base[run['job_id']] = dict(name=run['name'], result=generate(source, model, lambda: None, chapters=chapters))
            base_path.write_text(json.dumps(base, ensure_ascii=False, indent=1), encoding='utf-8')
            print('base done', run['name'], flush=True)
    finally:
        model.close()
    lines = [f'# 실측 비교 — {exp}', '', '앱이 실제 영상으로 만든 문제(어댑터 켬)와 같은 자막·목차로 어댑터를 끄고 만든 문제. ✅ 는 기록된 정답.', '']
    for run in runs:
        source = validate_source(json.loads(run['source_snapshot']), require_text=True)
        chapters = prepare_chapters(source, json.loads(run['chapter_snapshot']))
        on = {c['chapter_id']: c['question_answer'] for c in lora[run['job_id']]['result']['chapters']}
        off = {c['chapter_id']: c['question_answer'] for c in base[run['job_id']]['result']['chapters']}
        lines += [f"## {run['name']}", '']
        for number, chapter in enumerate(chapters, 1):
            script = ' '.join(row.text.strip() for row in chapter_lines(source, chapter))
            lines += [f"### {number}. {chapter['title']}", '', f'<details><summary>자막 ({len(script)}자)</summary>', '', script, '',
                      '</details>', '', '#### 어댑터 끔(원래 모델)', ''] + [l for item in off.get(chapter['id'], []) for l in item_lines(item)]
            lines += ['', '#### 어댑터 켬(파인튜닝)', ''] + [l for item in on.get(chapter['id'], []) for l in item_lines(item)] + ['']
    (out / 'compare.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print('wrote', out / 'compare.md')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
