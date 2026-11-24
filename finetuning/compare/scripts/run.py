"""문제 생성 모델·기법 비교 실행(README §2.2~2.4). 정해진 시각까지 우선순위대로 돌고, 다시 실행하면 이어 한다.

사용: bangul-subtitle-windows/.venv/Scripts/python.exe -I -X utf8 finetuning/compare/scripts/run.py --until 07:00
      [--models qwen,gemma] [--techniques fixed] [--clips a_1,b_1]  (리허설용으로 좁힐 때)
입력: snapshots/<구간>.json(transcribe.py), choice_prompt.txt(사용자 고정 프롬프트), models/<Gemma GGUF>
출력(Git 제외):
  out/gen/<모델>/<기법>/<구간>.json  = {result(앱 generate 형식), seconds, metrics(모델 누적 측정치)}
  out/judge/<판정 모델>.jsonl          = 문항마다 자막 없이 고른 번호(강의 없이 풀림, README §3.1)
순서: 단계(PLAN) 하나마다 생성 모델을 한 번 띄워 그 단계의 모든 구간을 만들고, 이어서 판정 모델별로 아직 안 판정한
      문항을 판정한다. 모델을 바꿔 띄우는 횟수를 줄이기 위해서다. --until 시각을 넘으면 지금 구간까지만 하고 멈춘다.
"""
import argparse
import dataclasses
import datetime
import hashlib
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
APP = HERE.parents[1] / 'bangul-subtitle-windows'
sys.path.insert(0, str(APP))
from backend.app import question_generation as qg  # noqa: E402
from backend.app.analysis_model import LlamaTextModel  # noqa: E402
from backend.app.analysis_model_spec import DEFAULT_SPEC  # noqa: E402
from backend.app.analysis_schema import validate_source  # noqa: E402
from backend.app.config import Settings  # noqa: E402
from backend.app.errors import DomainError  # noqa: E402
from backend.app.summary_context import prepare_chapters  # noqa: E402

TEXT_DIR = APP / 'models/text-analysis'
MODELS = {
    'qwen': dict(gguf=TEXT_DIR / DEFAULT_SPEC.filename, lora='off'),
    'qwen_lora': dict(gguf=TEXT_DIR / DEFAULT_SPEC.filename, lora=str(TEXT_DIR / 'question-lora.gguf')),
    'gemma': dict(gguf=HERE / 'models/gemma-4-E4B-it-Q4_K_M.gguf', lora='off'),
}
JUDGES = ('qwen', 'gemma')
# 우선순위(README §2.4). (기법, 생성 모델들)
PLAN = [('fixed', ('qwen', 'gemma')), ('twostage', ('qwen', 'gemma')), ('fixed', ('qwen_lora',)),
        ('best3', ('qwen', 'gemma'))]
OLD_DISTRACTOR = '오답 보기는 그럴듯하지만 자막 내용과 어긋나야 합니다.'
BEST_SEEDS = (0, 1000, 2000)   # spec.seed(42)에 더하는 값

# ── 두 단계 생성(twostage): 1단계 질문·정답·근거 → 2단계 문항마다 오답 4개 ──
STEM_INSTRUCTION = (
    '아래 자막은 강의 영상의 한 구간입니다. 이 구간 내용으로 난이도가 다른 객관식 문제 3개의 질문과 정답만 만드세요. '
    '오답 보기는 아직 만들지 않습니다.\n'
    '- low(하): 자막에 그대로 나온 사실·용어를 확인하는 문제\n'
    '- mid(중): 두 내용을 연결하거나 이유·순서를 묻는 문제\n'
    '- high(상): 개념을 적용·비교·추론해야 풀 수 있는 문제\n'
    '규칙: 세 문제는 서로 다른 내용을 묻습니다. 정답은 자막과 맞는 짧은 답 하나입니다. "옳지 않은 것"을 고르는 문제는 '
    '만들지 않습니다. evidence_start·evidence_end 는 근거가 되는 자막 줄 번호의 처음과 끝입니다. '
    '문제에 "영상에서", "강의에서", "강사가", "자막에 따르면" 같은 말을 쓰지 않습니다.\n\n'
    '[구간 제목]\n{title}\n\n[자막]\n{lines}')
_STEM = dict(type='object', properties=dict(question=dict(type='string', minLength=1),
                                            answer_text=dict(type='string', minLength=1),
                                            evidence_start=dict(type='integer', minimum=1),
                                            evidence_end=dict(type='integer', minimum=1)),
             required=['question', 'answer_text', 'evidence_start', 'evidence_end'], additionalProperties=False)
STEM_SCHEMA = dict(type='object', properties={key: _STEM for key, _ in qg.LEVELS},
                   required=[key for key, _ in qg.LEVELS], additionalProperties=False)
DISTRACTOR_INSTRUCTION = (
    '아래 [자막]을 바탕으로 만든 객관식 문제의 오답 보기 4개를 만드세요. 정답은 이미 정해져 있습니다.\n\n{choice_prompt}\n\n'
    '오답은 자막 내용과 어긋나야 하며, 정답과 같은 뜻의 다른 표현이면 안 됩니다. 보기 글 앞에 번호를 붙이지 않습니다.\n\n'
    '[자막]\n{script}\n\n[질문]\n{question}\n\n[정답]\n{answer}')
DISTRACTOR_SCHEMA = dict(type='object', properties=dict(distractors=dict(
    type='array', minItems=4, maxItems=4, items=dict(type='string', minLength=1))),
    required=['distractors'], additionalProperties=False)

# ── 강의 없이 풀기(판정) ──
BLIND_PROMPT = ('다음은 강의 내용을 확인하는 객관식 문제입니다. 강의 내용은 주어지지 않습니다. 상식과 보기만 보고 '
                '정답일 가능성이 가장 높은 보기의 번호를 하나 고르세요.\n\n[질문]\n{question}\n\n[보기]\n{choices}')
BLIND_SAMPLING = dict(temperature=0, max_tokens=16)


def fixed_instruction():
    choice_prompt = (HERE / 'choice_prompt.txt').read_text(encoding='utf-8').strip()
    if os.getenv('COMPARE_REHEARSAL'):   # 리허설 전용: 아직 받지 못한 원문 줄 표시를 빼고 돌린다(결과는 비교에 쓰지 않는다)
        choice_prompt = '\n'.join(line for line in choice_prompt.splitlines() if '@@' not in line)
    if '@@' in choice_prompt:
        raise SystemExit('choice_prompt.txt 에 사용자 원문이 다 들어가지 않았다(@@ 표시가 남음)')
    assert OLD_DISTRACTOR in qg.INSTRUCTION, '앱 지시문이 바뀌었다. README §2.3 의 교체 위치를 다시 정할 것'
    return qg.INSTRUCTION.replace(OLD_DISTRACTOR, choice_prompt + '\n'), choice_prompt


def load_model(name, seed_offset=0):
    """비교용 LlamaTextModel. 앱 기본이 아닌 GGUF 는 실제 파일의 크기·SHA256 으로 spec 을 만든다(앱의 가중치 검사 통과용)."""
    config = MODELS[name]
    os.environ['SUBTITLE_TEXT_MODEL'] = str(config['gguf'])
    os.environ['SUBTITLE_QUESTION_LORA'] = config['lora']
    spec = DEFAULT_SPEC
    if config['gguf'].name != DEFAULT_SPEC.filename:
        digest = hashlib.sha256()
        with open(config['gguf'], 'rb') as handle:
            for block in iter(lambda: handle.read(1 << 24), b''):
                digest.update(block)
        spec = dataclasses.replace(DEFAULT_SPEC, spec_id=name, filename=config['gguf'].name,
                                   expected_bytes=config['gguf'].stat().st_size, sha256=digest.hexdigest())
    model = LlamaTextModel(Settings(), spec=dataclasses.replace(spec, seed=spec.seed + seed_offset))
    model.start(lambda: None)
    return model


def item_key(item):
    return hashlib.sha256(json.dumps([item['question'], *[item[f'answer_{n}'] for n in range(1, 6)]],
                                     ensure_ascii=False).encode()).hexdigest()[:16]


def choices_of(item):
    return [item[f'answer_{n}'] for n in range(1, 6) if item[f'answer_{n}']]


def blind_answer(model, item):
    """자막 없이 고른 번호(1부터). 읽지 못하면 0."""
    choices = choices_of(item)
    schema = dict(type='object', properties=dict(answer=dict(type='integer', minimum=1, maximum=len(choices))),
                  required=['answer'], additionalProperties=False)
    prompt = BLIND_PROMPT.format(question=item['question'],
                                 choices='\n'.join(f'{n}. {text}' for n, text in enumerate(choices, 1)))
    try:
        return int(model.generate(prompt, schema, lambda: None, sampling=BLIND_SAMPLING,
                                  system_prompt=qg.SYSTEM_PROMPT)['answer'])
    except Exception as exc:   # 판정 실패는 0 으로 남기고 계속한다(보고서가 따로 센다)
        print('blind failed', type(exc).__name__, exc, flush=True)
        return 0


def twostage(source, model, chapters, choice_prompt):
    """두 단계 생성. 결과는 앱 generate 와 같은 모양(chapters[].question_answer, diagnostics)."""
    began = time.perf_counter()
    source = validate_source(source, require_text=True)
    chapters = prepare_chapters(source, chapters)
    out, failures = [], {}

    def verify(prompt):
        return model.generate(prompt, qg.VERIFY_SCHEMA, lambda: None, sampling=qg.VERIFY_SAMPLING,
                              system_prompt=qg.SYSTEM_PROMPT)

    for chapter in chapters:
        lines = qg.chapter_lines(source, chapter)
        prompt = STEM_INSTRUCTION.format(title=chapter['title'],
                                         lines='\n'.join(f'[{n}] {row.text.strip()}' for n, row in enumerate(lines, 1)))
        items = []
        try:
            stems = model.generate(prompt, STEM_SCHEMA, lambda: None, sampling=dict(qg.SAMPLING, seed=model.spec.seed),
                                   system_prompt=qg.SYSTEM_PROMPT)
            for key, level in qg.LEVELS:
                stem = stems[key]
                start, end = stem['evidence_start'], stem['evidence_end']
                if not 1 <= start <= end <= len(lines):
                    raise ValueError('evidence out of range')
                script = '\n'.join(row.text.strip() for row in lines[start - 1:end])
                wrong = model.generate(DISTRACTOR_INSTRUCTION.format(choice_prompt=choice_prompt, script=script,
                                                                     question=stem['question'], answer=stem['answer_text']),
                                       DISTRACTOR_SCHEMA, lambda: None, sampling=dict(qg.SAMPLING, seed=model.spec.seed),
                                       system_prompt=qg.SYSTEM_PROMPT)['distractors']
                choices = [qg.strip_banned(text) for text in [stem['answer_text'], *wrong]]
                if len(set(choices)) != len(choices) or not all(choices):
                    raise ValueError('duplicate or empty choice')
                item = dict(question=qg.strip_banned(stem['question']), choices=choices, answer=1, kind='correct',
                            evidence_start=start, evidence_end=end)
                items.append((qg.shuffle_choices(item, f"{chapter['id']}:{level}")[0], level))
        except Exception as exc:   # 앱처럼 그 목차만 비우고 다음 목차로 간다
            failures[chapter['id']] = f'{type(exc).__name__}: {exc}'[:200]
            out.append(dict(chapter_id=chapter['id'], question_answer=[]))
            continue
        reasons = qg.rule_reasons([item for item, _ in items], lines)
        for (item, _), found in zip(items, reasons):
            if reason := qg.solve_reason(item, lines, verify):
                found.append(reason)
        out.append(dict(chapter_id=chapter['id'],
                        question_answer=[qg.to_aihub(item, level, lines, found) for (item, level), found in zip(items, reasons)]))
    return dict(chapters=out, diagnostics=dict(failed_chapters=failures, total_seconds=time.perf_counter() - began))


def best_of(results, solved):
    """best3: 목차마다 '생성 모델이 강의 없이 맞힌 수 × 2 + 확인 필요 수'가 가장 적은 시드 결과를 고른다(같으면 앞 시드)."""
    def score(items):
        return sum(2 * solved.get(item_key(item), 0) + (item['verification'] == 'review') for item in items) if items else 99
    picked = []
    for chapter_rows in zip(*[result['chapters'] for result in results]):
        picked.append(min(chapter_rows, key=lambda row: score(row['question_answer'])))
    return dict(chapters=picked, diagnostics=dict(best_of=len(results)))


class Runner:
    def __init__(self, until, models, techniques, clips):
        self.until, self.models, self.techniques = until, models, techniques
        self.snapshots = {path.stem: json.loads(path.read_text(encoding='utf-8'))
                          for path in sorted((HERE / 'snapshots').glob('*.json')) if not clips or path.stem in clips}
        self.instruction, self.choice_prompt = fixed_instruction()

    def late(self):
        return datetime.datetime.now() >= self.until

    def path(self, model, technique, clip, seed=0):
        suffix = f'.seed{seed}' if seed else ''
        return HERE / 'out/gen' / model / technique / f'{clip}{suffix}.json'

    def generate(self, name, technique, seed_offset=0):
        """한 모델·기법의 남은 구간을 만든다. 시간이 다 되면 False."""
        todo = [clip for clip in self.snapshots if not self.path(name, technique, clip, seed_offset).exists()]
        if not todo:
            return True
        if self.late():
            return False
        model = load_model(name, seed_offset)
        qg.INSTRUCTION = self.instruction
        try:
            for clip in todo:
                if self.late():
                    return False
                snap = self.snapshots[clip]
                before = dict(model.metrics)
                began = time.perf_counter()
                try:
                    if technique == 'twostage':
                        result = twostage(snap['source'], model, snap['chapters'], self.choice_prompt)
                    else:
                        result = qg.generate(snap['source'], model, lambda: None, chapters=snap['chapters'])
                except DomainError as exc:   # 모든 목차 실패(QUESTION_ALL_FAILED): 빈 목차로 남겨 보고서가 '빈 목차'로 센다
                    print('all failed', name, technique, clip, exc, flush=True)
                    result = dict(chapters=[dict(chapter_id='all', question_answer=[])], diagnostics=dict(error=str(exc)))
                target = self.path(name, technique, clip, seed_offset)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(json.dumps(dict(result=result, seconds=time.perf_counter() - began, metrics_before=before,
                                                  metrics=dict(model.metrics)), ensure_ascii=False), encoding='utf-8')
                print(datetime.datetime.now().strftime('%H:%M'), 'gen', name, technique, clip, seed_offset,
                      f'{time.perf_counter() - began:.0f}s', flush=True)
        finally:
            model.close()
        return True

    def judge(self, judge_name):
        """아직 이 판정 모델로 판정하지 않은 모든 문항을 자막 없이 풀게 한다."""
        log = HERE / 'out/judge' / f'{judge_name}.jsonl'
        log.parent.mkdir(parents=True, exist_ok=True)
        seen = {json.loads(line)['key'] for line in log.open(encoding='utf-8')} if log.exists() else set()
        todo = {}
        for path in (HERE / 'out/gen').rglob('*.json'):
            for chapter in json.loads(path.read_text(encoding='utf-8'))['result']['chapters']:
                for item in chapter['question_answer']:
                    if item_key(item) not in seen:
                        todo[item_key(item)] = item
        if not todo or self.late():
            return
        model = load_model(judge_name)
        try:
            with log.open('a', encoding='utf-8') as out:
                for key, item in todo.items():
                    if self.late():
                        return
                    out.write(json.dumps(dict(key=key, picked=blind_answer(model, item), answer=item['answer'][0],
                                              choices=len(choices_of(item))), ensure_ascii=False) + '\n')
                    out.flush()
        finally:
            model.close()
        print(datetime.datetime.now().strftime('%H:%M'), 'judged', judge_name, len(todo), flush=True)

    def solved_by(self, name):
        """생성 모델 name 이 자막 없이 맞힌 문항 키 → 1/0 (best3 고르기용)."""
        log = HERE / 'out/judge' / f"{name.replace('_lora', '')}.jsonl"
        rows = [json.loads(line) for line in log.open(encoding='utf-8')] if log.exists() else []
        return {row['key']: int(row['picked'] == row['answer']) for row in rows}

    def best3(self, name):
        for offset in BEST_SEEDS[1:]:
            if not self.generate(name, 'fixed', offset):
                return False
        self.judge(name)
        solved = self.solved_by(name)
        for clip in self.snapshots:
            paths = [self.path(name, 'fixed', clip, offset) for offset in BEST_SEEDS]
            target = self.path(name, 'best3', clip)
            if target.exists() or not all(path.exists() for path in paths):
                continue
            runs = [json.loads(path.read_text(encoding='utf-8')) for path in paths]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(dict(result=best_of([run['result'] for run in runs], solved),
                                              seconds=sum(run['seconds'] for run in runs)), ensure_ascii=False),
                              encoding='utf-8')
        return True

    def run(self):
        for technique, names in PLAN:
            if self.techniques and technique not in self.techniques:
                continue
            for name in names:
                if self.models and name not in self.models:
                    continue
                done = self.best3(name) if technique == 'best3' else self.generate(name, technique)
                if not done:
                    print('deadline reached', flush=True)
                    return
            for judge_name in JUDGES:
                if not self.models or judge_name in self.models:
                    self.judge(judge_name)
        print('plan finished', flush=True)


def deadline(text):
    """'07:00' → 지금 이후 가장 가까운 그 시각."""
    hour, minute = map(int, text.split(':'))
    now = datetime.datetime.now()
    at = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return at if at > now else at + datetime.timedelta(days=1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--until', default='07:00')
    parser.add_argument('--models', default='')
    parser.add_argument('--techniques', default='')
    parser.add_argument('--clips', default='')
    args = parser.parse_args()
    split = lambda text: [part for part in text.split(',') if part]   # noqa: E731
    Runner(deadline(args.until), split(args.models), split(args.techniques), split(args.clips)).run()
