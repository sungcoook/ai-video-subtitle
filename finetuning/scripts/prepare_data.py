"""학습·평가 데이터 만들기(이 PC에서 실행). 앱 문제 요청과 글자 하나까지 같은 messages JSONL 을 만든다.

사용: bangul-subtitle-windows/.venv/Scripts/python.exe -I finetuning/scripts/prepare_data.py <AIHub 압축해제 폴더>
출력(finetuning/data/, Git 제외):
  train.jsonl - AIHub Training 정제본(정답 있음)
  val.jsonl   - AIHub Validation 정제본(정답 있음, 학습에 쓰지 않음)
  ood.jsonl   - 앱 DB 의 실제 강의 영상 목차(정답 없음). 주제·수준이 AIHub(초·중 교과)와 다른 일반화 평가용
각 행: {id, meta:{source, subject, school, grade}, messages:[system, user, (assistant)]}
정제 규칙과 제외 사유는 finetuning/README.md §2.
그 밖의 출력: app_prompt.json(앱의 파이프라인 이름·응답 스키마·샘플링·금지어 정규식. 서버의 eval_generate.py·analyze.py 가
  읽는다. 서버에는 앱 코드가 없어서 이 PC 에서 값을 꺼내 보낸다), stats.json(셋별 행 수·제외 사유별 수·과목·학교급·보기 수 분포).

전체 흐름에서의 위치:
  실험의 첫 단계다. 이 PC 에서 한 번 돌린 뒤 sync.sh push 로 data/ 를 GPU 서버에 올리면
  train.py(train·val 학습·손실), eval_generate.py(val·ood 생성 평가)가 이 파일들을 읽는다.

왜 앱 코드를 그대로 import 하나:
  어댑터는 앱이 실제로 보내는 요청 글에 맞춰 배워야 한다. 시스템 프롬프트·지시문(INSTRUCTION)·자막 줄 번호 형식이
  한 글자라도 다르면 학습한 입력 분포와 앱 입력이 어긋난다. 그래서 문자열을 복사하지 않고 앱 모듈에서 직접 가져온다.
  주의: 이 일치는 이 스크립트를 돌린 시점의 앱 기준이다. 앱 INSTRUCTION·PIPELINE 이 바뀌면 data/ 를 다시 만들어야 한다
  (data/app_prompt.json 의 pipeline 이 그때의 앱 PIPELINE 값이다).

의존:
  backend.app.question_generation - SYSTEM_PROMPT·INSTRUCTION(요청 글), LEVELS(상·중·하 키), CHOICES·MIN_CHOICES(보기 수 범위),
                                    BANNED(앱 금지어), strip_number(보기 앞 자리 번호 떼기), chapter_lines(목차의 자막 줄),
                                    PIPELINE·SCHEMA·SAMPLING(app_prompt.json 으로 내보낼 값)
  backend.app.analysis_schema     - validate_source(앱 DB 의 자막 스냅숏 검증)
  backend.app.summary_context     - prepare_chapters(앱 DB 의 목차 스냅숏 검증·정리)
  표준 라이브러리만 쓴다(sqlite3 로 앱 DB 를 읽기 전용으로 연다). 실행에는 앱 .venv 가 필요하다(앱 모듈이 kiwipiepy 등을 불러온다).
"""
import collections   # Counter(제외 사유·분포 집계), defaultdict(난이도별 문항 묶기)
import json
import re
import sqlite3       # 앱 DB(workspace.sqlite3)를 읽기 전용으로 연다
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]           # finetuning/
APP = HERE.parent / 'bangul-subtitle-windows'        # 앱 소스 폴더(backend.app 패키지가 이 아래에 있다)
sys.path.insert(0, str(APP))                         # 앱 모듈을 'backend.app.*' 이름으로 import 하려고 경로 맨 앞에 넣는다
from backend.app.analysis_schema import validate_source  # noqa: E402
from backend.app.question_generation import (BANNED, CHOICES, INSTRUCTION, LEVELS, MIN_CHOICES,  # noqa: E402
                                             PIPELINE, SAMPLING, SCHEMA, SYSTEM_PROMPT, chapter_lines, strip_number)
from backend.app.summary_context import prepare_chapters  # noqa: E402

# fib_info="true"(옳지 않은 것 고르기)인데 문제 문장에 부정어가 없거나 그 반대면 라벨 오류로 본다
# 앱 question_generation.NEGATIVE 와 다른 정규식이다(앱 것은 '것·설명·내용'이 뒤따라야 한다). AIHub 라벨 정제용이며,
# eval_generate.py·analyze.py 의 kind 일치 지표도 같은 글을 복사해 쓴다(세 곳을 함께 고쳐야 지표가 맞는다).
NEGATIVE = re.compile(r'(?:아닌|않은|않는|없는|틀린|잘못된|옳지\s*않|맞지\s*않|거리가\s*먼)')
GENERATED = re.compile(r'텍스트|다음과 같습니다|설명문|스크립트|위\s*내용|주어진')   # LLM 생성 흔적


def ms(clock):
    """AIHub 시각 문자열 'HH:MM:SS(.sss)' → 정수 밀리초. 자막 줄과 문항 근거 구간의 겹침을 비교하는 데 쓴다."""
    hours, minutes, seconds = clock.split(':')
    return round((int(hours) * 3600 + int(minutes) * 60 + float(seconds)) * 1000)


def prompt_of(title, texts):
    """앱과 같은 사용자 프롬프트. title - 영상 주제(AIHub) 또는 목차 제목(앱 DB), texts - 자막 줄 글 목록.

    줄 번호 [n] 은 1부터이고, 정답의 evidence_start·evidence_end 가 이 번호를 가리킨다(앱 question_generation 과 같은 형식).
    """
    return INSTRUCTION.format(title=title.strip(), lines='\n'.join(f'[{n}] {t.strip()}' for n, t in enumerate(texts, 1)))


def aihub_row(path):
    """AIHub 파일(영상 하나) → 학습 행. 쓸 수 없으면 제외 사유 문자열.

    호출: 아래 __main__ (Training·Validation 폴더의 *.json 마다)
    입력: path - AIHub 라벨 JSON 하나(script.audio_script = 자막 줄, question_answer = 상·중·하 문항, video = 과목·학교급 등)
    출력: 학습 행 dict 또는 제외 사유 'levels' | 'answer' | 'choices' | 'fib_mismatch' | 'generated_phrase' | 'evidence'
          (사유별 수는 stats.json 의 dropped, 뜻은 README §2 '정제')
    정답(assistant) 글은 앱 응답 스키마와 같은 {high, mid, low: {question, choices, answer, kind, evidence_start, evidence_end}}
    JSON 이다. 근거 줄은 AIHub 의 question_script(LLM 재작성 글)가 아니라 문항 시간과 겹치는 자막 줄 번호로 계산한다.
    주의: kind 'incorrect'(옳지 않은 것 고르기) 문항도 정답에 들어간다. 지금 앱 SCHEMA 는 kind 를 'correct' 로만 묶는다.
    """
    data = json.loads(path.read_text(encoding='utf-8'))
    # 글자가 없는 자막 줄은 앱처럼 번호에서 뺀다(앱 chapter_lines 도 글자 있는 줄만 번호를 매긴다)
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
        # AIHub 보기는 answer_1 … answer_5 칸에 있고 빈 칸은 ''. 앞에서부터 채워져 있다고 보고 개수만큼 잘라 쓴다
        raw = [str(item.get(f'answer_{n}') or '') for n in range(1, CHOICES + 1)]
        count = len([text for text in raw if text.strip()])
        choices = [strip_number(text, n) for n, text in enumerate(raw[:count], 1)]   # 빈 보기는 뒤에만 와야 한다
        # AIHub answer 는 정답 번호 목록이다. 정답이 정확히 하나이고 보기 범위 안이어야 한다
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
    """앱 DB 의 완료된 목차(영상별 최신 요약 실행) → 정답 없는 평가 행. DB 는 읽기 전용으로 연다.

    호출: 아래 __main__ (ood.jsonl)
    입력: 없음. 고정 경로 bangul-subtitle-windows/workspace/data/workspace.sqlite3 를 읽는다.
    출력: 목차마다 한 행(id='<job_id>:<목차 id>', messages=[system, user]). 자막 줄이 없는 목차는 뺀다.
    왜 summary_runs 인가: 요약 실행은 그때 쓴 자막(source_snapshot)과 목차(chapter_snapshot)를 함께 고정해 저장한다.
      문제 생성도 같은 두 스냅숏을 입력으로 쓰므로, 앱이 실제로 받았을 목차 단위 입력을 그대로 다시 만들 수 있다.
    """
    # mode=ro: 앱이 쓰는 DB 를 실수로 바꾸지 않게 읽기 전용 URI 로 연다
    db = sqlite3.connect(f'file:{APP / "workspace/data/workspace.sqlite3"}?mode=ro', uri=True)
    runs = db.execute("SELECT job_id, source_snapshot, chapter_snapshot FROM summary_runs s WHERE state='completed' AND "
                      "chapter_snapshot IS NOT NULL AND rowid=(SELECT max(rowid) FROM summary_runs WHERE job_id=s.job_id "
                      "AND state='completed' AND chapter_snapshot IS NOT NULL)").fetchall()
    # 위 SQL: 영상(job_id)마다 목차 스냅숏이 있는 완료 요약 실행 가운데 rowid 가 가장 큰(가장 최근) 한 행만 고른다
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
    """행 목록을 data/<name> 에 JSONL(한 줄 한 행, UTF-8, 한글 그대로)로 덮어쓴다."""
    (HERE / 'data').mkdir(exist_ok=True)
    (HERE / 'data' / name).write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')


if __name__ == '__main__':
    # 인자: AIHub 라벨 압축을 푼 폴더. 그 아래 Training/·Validation/ 폴더를 찾는다(하위 폴더까지 *.json)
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
        # 난이도별 보기 수 분포: (난이도 키, 보기 수) → 문항 수. 아래 choices_by_level 은 키마다 [2지, 3지, 4지, 5지] 개수다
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
