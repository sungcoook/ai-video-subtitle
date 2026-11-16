"""학습·평가 데이터 만들기(이 PC에서 실행). 앱 문제 요청과 글자 하나까지 같은 messages JSONL 을 만든다.

사용: bangul-subtitle-windows/.venv/Scripts/python.exe -I finetuning/scripts/prepare_data.py <AIHub 압축해제 폴더>
출력(finetuning/data/, Git 제외):
  train.jsonl - AIHub Training 정제본(정답 있음)
  val.jsonl   - AIHub Validation 정제본(정답 있음, 학습에 쓰지 않음)
  ood.jsonl   - 앱 DB 의 실제 강의 영상 목차(정답 없음). 주제·수준이 AIHub(초·중 교과)와 다른 일반화 평가용
각 행: {id, meta:{source, subject, school, grade}, messages:[system, user, (assistant)]}
정제 규칙과 제외 사유는 finetuning/README.md §2.
"""
import collections
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
APP = HERE.parent / 'bangul-subtitle-windows'
sys.path.insert(0, str(APP))
from backend.app.analysis_schema import validate_source  # noqa: E402
from backend.app.question_generation import (BANNED, CHOICES, INSTRUCTION, LEVELS, MIN_CHOICES,  # noqa: E402
                                             PIPELINE, SAMPLING, SCHEMA, SYSTEM_PROMPT, chapter_lines, strip_number)
from backend.app.summary_context import prepare_chapters  # noqa: E402

# fib_info="true"(옳지 않은 것 고르기)인데 문제 문장에 부정어가 없거나 그 반대면 라벨 오류로 본다
NEGATIVE = re.compile(r'(?:아닌|않은|않는|없는|틀린|잘못된|옳지\s*않|맞지\s*않|거리가\s*먼)')
GENERATED = re.compile(r'텍스트|다음과 같습니다|설명문|스크립트|위\s*내용|주어진')   # LLM 생성 흔적


def ms(clock):
    hours, minutes, seconds = clock.split(':')
    return round((int(hours) * 3600 + int(minutes) * 60 + float(seconds)) * 1000)


def prompt_of(title, texts):
    return INSTRUCTION.format(title=title.strip(), lines='\n'.join(f'[{n}] {t.strip()}' for n, t in enumerate(texts, 1)))


def aihub_row(path):
    """AIHub 파일(영상 하나) → 학습 행. 쓸 수 없으면 제외 사유 문자열."""
    data = json.loads(path.read_text(encoding='utf-8'))
    lines = [row for row in data['script']['audio_script'] if row['subtitle'].strip()]
    spans = [(ms(row['start_time']), ms(row['end_time'])) for row in lines]
    by_level = collections.defaultdict(list)
    for item in data['question_answer']:
        by_level[item['question_level']].append(item)
    if len(data['question_answer']) != 3 or any(len(by_level[level]) != 1 for _, level in LEVELS):
        return 'levels'
    reply = {}
    for key, level in LEVELS:
        item = by_level[level][0]
        raw = [str(item.get(f'answer_{n}') or '') for n in range(1, CHOICES + 1)]
        count = len([text for text in raw if text.strip()])
        choices = [strip_number(text, n) for n, text in enumerate(raw[:count], 1)]   # 빈 보기는 뒤에만 와야 한다
        if len(item['answer']) != 1 or not 1 <= item['answer'][0] <= count:
            return 'answer'
        if count < MIN_CHOICES or not all(choices) or len(set(choices)) != count:
            return 'choices'
        if (item['fib_info'] == 'true') != bool(NEGATIVE.search(item['question'])):
            return 'fib_mismatch'
        text = ' '.join([item['question'], *choices])
        if GENERATED.search(text) or BANNED.search(text):
            return 'generated_phrase'
        start, end = ms(item['audio_start_time']), ms(item['audio_end_time'])
        hit = [n for n, (a, b) in enumerate(spans, 1) if a < end and b > start]   # 근거 시간과 겹치는 자막 줄
        if not hit:
            return 'evidence'
        reply[key] = dict(question=item['question'].strip(), choices=choices, answer=item['answer'][0],
                          kind='incorrect' if item['fib_info'] == 'true' else 'correct',
                          evidence_start=hit[0], evidence_end=hit[-1])
    video = data['video']
    return dict(id=data['id'], meta=dict(source='aihub', subject=video['domain'], school=video['school_level'],
                                         grade=video['grade']),
                messages=[dict(role='system', content=SYSTEM_PROMPT),
                          dict(role='user', content=prompt_of(video['topic'], [row['subtitle'] for row in lines])),
                          dict(role='assistant', content=json.dumps(reply, ensure_ascii=False))])


def app_rows():
    """앱 DB 의 완료된 목차(영상별 최신 요약 실행) → 정답 없는 평가 행. DB 는 읽기 전용으로 연다."""
    db = sqlite3.connect(f'file:{APP / "workspace/data/workspace.sqlite3"}?mode=ro', uri=True)
    runs = db.execute("SELECT job_id, source_snapshot, chapter_snapshot FROM summary_runs s WHERE state='completed' AND "
                      "chapter_snapshot IS NOT NULL AND rowid=(SELECT max(rowid) FROM summary_runs WHERE job_id=s.job_id "
                      "AND state='completed' AND chapter_snapshot IS NOT NULL)").fetchall()
    rows = []
    for job_id, snapshot, chapters in runs:
        try:
            source = validate_source(json.loads(snapshot), require_text=True)
            prepared = prepare_chapters(source, json.loads(chapters))
        except Exception:   # 예전 형식의 저장본(목차에 subtitle 등이 없음)은 건너뛴다
            print('skip old snapshot', job_id)
            continue
        for chapter in prepared:
            lines = chapter_lines(source, chapter)
            if lines:
                rows.append(dict(id=f'{job_id}:{chapter["id"]}', meta=dict(source='app', subject='app', school='app', grade=''),
                                 messages=[dict(role='system', content=SYSTEM_PROMPT),
                                           dict(role='user', content=prompt_of(chapter['title'], [r.text for r in lines]))]))
    return rows


def write(name, rows):
    (HERE / 'data').mkdir(exist_ok=True)
    (HERE / 'data' / name).write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')


if __name__ == '__main__':
    src = Path(sys.argv[1])
    stats = {}
    for split, name in (('Training', 'train.jsonl'), ('Validation', 'val.jsonl')):
        rows, dropped = [], collections.Counter()
        for path in sorted((src / split).rglob('*.json')):
            row = aihub_row(path)
            if isinstance(row, str):
                dropped[row] += 1
            else:
                rows.append(row)
        assert len({r['id'] for r in rows}) == len(rows)   # 파일 하나가 영상 하나(영상 단위 분할)
        write(name, rows)
        counts = collections.Counter((k, len(json.loads(r['messages'][2]['content'])[k]['choices'])) for r in rows for k, _ in LEVELS)
        stats[split] = dict(files=len(rows) + sum(dropped.values()), kept=len(rows), dropped=dict(dropped),
                            subjects=dict(collections.Counter(r['meta']['subject'] for r in rows)),
                            schools=dict(collections.Counter(r['meta']['school'] for r in rows)),
                            choices_by_level={k: [counts[(k, n)] for n in range(2, 6)] for k, _ in LEVELS})
    ood = app_rows()
    write('ood.jsonl', ood)
    stats['ood'] = dict(rows=len(ood), videos=len({r['id'].split(':')[0] for r in ood}))
    # 서버의 생성 평가(eval_generate.py)가 앱과 같은 스키마·샘플링·금지어로 요청하게 앱 값을 그대로 내보낸다
    (HERE / 'data' / 'app_prompt.json').write_text(json.dumps(dict(
        pipeline=PIPELINE, schema=SCHEMA, sampling=SAMPLING, banned=BANNED.pattern), ensure_ascii=False, indent=1),
        encoding='utf-8')
    (HERE / 'data' / 'stats.json').write_text(json.dumps(stats, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(stats, ensure_ascii=False, indent=1))
