"""앱 실측 정리(이 PC 에서 실행). 앱이 실제로 만든 문제(어댑터 켬)와, 같은 자막·목차로 어댑터를 끄고 만든 문제를
목차마다 나란히 적어 사람이 전부 읽고 판정할 수 있게 한다.

사용: bangul-subtitle-windows/.venv/Scripts/python.exe -I -X utf8 finetuning/scripts/realtest.py <작업 폴더 DB> <실험 id>
  예) ... realtest.py bangul-subtitle-windows/workspace/lora-run/data/workspace.sqlite3 E001
처리:
  1) DB 의 완료된 question_runs(앱이 어댑터를 켜고 만든 결과)를 읽는다.
  2) 같은 run 의 source_snapshot·chapter_snapshot 으로 앱 코드(question_generation.generate, LlamaTextModel)를
     어댑터를 끈 채(SUBTITLE_QUESTION_LORA=off) 다시 돌린다. 이미 만든 결과(base.json)가 있으면 다시 만들지 않는다.
  3) finetuning/realtest/<실험 id>/compare.md(목차별 근거 자막·끔·켬 문항)와 lora.json·base.json 을 쓴다. Git 제외.

전체 흐름에서의 위치:
  README §7 실측 절차의 3단계(같은 자막·목차로 어댑터를 끈 문제 만들기)와 4단계(나란히 읽기)용 도구다. GPU 학습 큐와 무관하다.
  사람이 compare.md 를 읽고 판정한 결과는 realtest/<실험 id>/JUDGEMENT.md 로 따로 쓴다(Git 포함).

왜 앱 코드를 그대로 import 하나:
  '어댑터만 끈 앱'과 비교해야 차이가 어댑터 때문이라고 말할 수 있다. 프롬프트·샘플링·보기 섞기·검증·다시 만들기를
  다시 구현하면 그 차이가 섞인다. 그래서 앱의 generate 와 LlamaTextModel(CPU llama-server)을 그대로 부른다.

의존:
  backend.app.analysis_model      - LlamaTextModel(앱과 같은 llama-server 실행·요청. 만들 때 SUBTITLE_QUESTION_LORA 를 읽는다)
  backend.app.config              - Settings(앱 설정. 작업 폴더·CPU 스레드 수 등을 환경 변수에서 읽는다. LlamaTextModel 이 받는다)
  backend.app.question_generation - generate(목차별 문제 생성 전체), chapter_lines(목차의 자막 줄)
  backend.app.analysis_schema     - validate_source(DB 의 자막 스냅숏 검증)
  backend.app.summary_context     - prepare_chapters(목차 스냅숏 검증·정리)
  실행에는 앱 .venv 와 앱의 텍스트 모델(models/text-analysis)·llama-server(tools/llama)가 있어야 한다.
"""
import json
import os
import sqlite3   # 실측용 작업 폴더 DB 를 읽기 전용으로 연다
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]           # finetuning/
APP = HERE.parent / 'bangul-subtitle-windows'        # 앱 소스 폴더
sys.path.insert(0, str(APP))                         # 앱 모듈을 'backend.app.*' 이름으로 import 하려고 경로 맨 앞에 넣는다
# LlamaTextModel 이 만들어질 때 이 환경 변수를 읽으므로, 모델을 만들기 전(여기서는 import 전)에 정한다
os.environ['SUBTITLE_QUESTION_LORA'] = 'off'   # 다시 만드는 쪽은 원래 모델이다(앱 쪽 결과는 DB 에 이미 있다)
from backend.app.analysis_model import LlamaTextModel  # noqa: E402
from backend.app.config import Settings  # noqa: E402
from backend.app.question_generation import chapter_lines, generate  # noqa: E402
from backend.app.analysis_schema import validate_source  # noqa: E402
from backend.app.summary_context import prepare_chapters  # noqa: E402


def item_lines(item):
    """AIHub 형식 문항 하나 → compare.md 의 마크다운 줄 목록.

    첫 줄: [난이도] 질문, '옳지 않은 것' 유형 표시, 앱 검증에서 '확인 필요'면 그 사유. 이어서 보기(정답에 ✅),
    마지막 줄: 근거 시각과 근거 자막(question_script, 앞 300자).
    """
    choices = [item[f'answer_{n}'] for n in range(1, 6) if item[f'answer_{n}']]
    out = [f"- **[{item['question_level']}] {item['question']}**"
           + (' (옳지 않은 것)' if item['fib_info'] == 'true' else '')
           + (f" — 확인 필요: {', '.join(item.get('verification_reasons') or [])}" if item.get('verification') == 'review' else '')]
    out += [f"  {n}. {text}{'  ✅' if n in item['answer'] else ''}" for n, text in enumerate(choices, 1)]
    out.append(f"  - 근거 {item['audio_start_time']}~{item['audio_end_time']}: {item['question_script'][:300]}")
    return out


def main(db_path, exp):
    """실측 작업 폴더 DB 의 완료된 문제 실행을 읽고, 어댑터를 끈 결과를 만들어 compare.md 로 나란히 쓴다.

    입력: db_path - 실측용으로 띄운 앱의 workspace.sqlite3 경로, exp - 실험 id(출력 폴더 이름. 결과 내용에는 영향 없음)
    출력 파일: realtest/<exp>/lora.json(DB 의 켬 결과), base.json(끔 결과, 영상 하나 끝날 때마다 저장), compare.md
    부작용: llama-server 를 띄운다(CPU, 목차당 수 분). 중간에 멈춰도 base.json 에 끝난 영상이 남아 다시 돌리면 이어서 한다.
    """
    out = HERE / 'realtest' / exp
    out.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(f'file:{Path(db_path).resolve()}?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    # 완료된 문제 실행 전부(영상 화면 순서). 같은 영상에 완료 실행이 여럿이면 아래 dict 에서 뒤 행이 앞 행을 덮는다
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
            # check 인자는 취소 확인 함수다. 이 도구는 취소하지 않으므로 아무것도 하지 않는 함수를 준다
            base[run['job_id']] = dict(name=run['name'], result=generate(source, model, lambda: None, chapters=chapters))
            base_path.write_text(json.dumps(base, ensure_ascii=False, indent=1), encoding='utf-8')
            print('base done', run['name'], flush=True)
    finally:
        model.close()
    # compare.md: 영상 → 목차 순서로 접힌 자막 원문, 어댑터 끔 문항, 어댑터 켬 문항을 차례로 적는다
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
