"""문제 생성 모델·기법 비교 실행(README §2.2~2.4). 정해진 시각까지 우선순위대로 돌고, 다시 실행하면 이어 한다.

사용: bangul-subtitle-windows/.venv/Scripts/python.exe -I -X utf8 finetuning/compare/scripts/run.py --until 07:00
      [--models qwen,gemma] [--techniques fixed] [--clips a_1,b_1]  (리허설용으로 좁힐 때)
입력: snapshots/<구간>.json(transcribe.py), choice_prompt.txt(사용자 고정 프롬프트), models/<Gemma GGUF>
출력(Git 제외):
  out/gen/<모델>/<기법>/<구간>.json  = {result(앱 generate 형식), seconds, metrics(모델 누적 측정치)}
  out/judge/<판정 모델>.jsonl          = 문항마다 자막 없이 고른 번호(강의 없이 풀림, README §3.1)
순서: 단계(PLAN) 하나마다 생성 모델을 한 번 띄워 그 단계의 모든 구간을 만들고, 이어서 판정 모델별로 아직 안 판정한
      문항을 판정한다. 모델을 바꿔 띄우는 횟수를 줄이기 위해서다. --until 시각을 넘으면 지금 구간까지만 하고 멈춘다.
      (정확히는 다음 구간·다음 문항을 시작하기 전에 시각을 확인한다. 지금 만들던 구간은 끝까지 만든다.)

전체 흐름에서의 위치(compare/README §4): clips.py → transcribe.py → run.py(이 파일) → report.py·causes.py.
  blindgate.py 는 이 파일의 load_model·blind_answer·item_key·DISTRACTOR_SCHEMA·fixed_instruction 을 가져다 쓴다.

왜 앱 코드를 그대로 import 하나:
  비교 결과를 앱에 옮겨 말하려면 문제 단계가 앱과 같아야 한다. 그래서 앱의 생성 함수(question_generation.generate),
  llama-server 실행·요청(LlamaTextModel), 보기 섞기·규칙 검사·다시 풀기 검증을 그대로 쓰고, 지시문의 오답 문장 하나만 바꾼다.

의존:
  backend.app.question_generation(qg) - generate(fixed 기법), INSTRUCTION(교체 대상 지시문), SYSTEM_PROMPT·SAMPLING·LEVELS,
        twostage 가 쓰는 chapter_lines·strip_banned·shuffle_choices·rule_reasons·solve_reason·to_aihub·VERIFY_SCHEMA·VERIFY_SAMPLING
  backend.app.analysis_model      - LlamaTextModel(앱과 같은 CPU llama-server. 만들 때 SUBTITLE_TEXT_MODEL·SUBTITLE_QUESTION_LORA 를 읽는다)
  backend.app.analysis_model_spec - DEFAULT_SPEC(앱 기본 Qwen 사양: 파일 이름·크기·SHA256·문맥·시드 42)
  backend.app.analysis_schema     - validate_source(스냅숏의 자막 검증)
  backend.app.config              - Settings(CPU 스레드 수 등)
  backend.app.errors              - DomainError(앱의 모든 목차 실패 QUESTION_ALL_FAILED 를 잡는다)
  backend.app.summary_context     - prepare_chapters(chapters=None 이면 '영상 전체' 한 목차를 만든다)
  표준 라이브러리 - hashlib(문항 키, Gemma GGUF SHA256), dataclasses.replace(모델 사양 바꾸기), datetime(마감 시각)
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

HERE = Path(__file__).resolve().parents[1]           # finetuning/compare/
APP = HERE.parents[1] / 'bangul-subtitle-windows'    # 앱 소스 폴더
sys.path.insert(0, str(APP))                         # 앱 모듈을 'backend.app.*' 이름으로 import 하려고 경로 맨 앞에 넣는다
from backend.app import question_generation as qg  # noqa: E402
from backend.app.analysis_model import LlamaTextModel  # noqa: E402
from backend.app.analysis_model_spec import DEFAULT_SPEC  # noqa: E402
from backend.app.analysis_schema import validate_source  # noqa: E402
from backend.app.config import Settings  # noqa: E402
from backend.app.errors import DomainError  # noqa: E402
from backend.app.summary_context import prepare_chapters  # noqa: E402

TEXT_DIR = APP / 'models/text-analysis'   # 앱이 받아 둔 Qwen GGUF 와 문제 어댑터가 있는 폴더
# 생성·판정 모델. gguf - 가중치 경로(SUBTITLE_TEXT_MODEL 로 넘긴다), lora - 문제 어댑터 경로 또는 'off'(SUBTITLE_QUESTION_LORA)
MODELS = {
    'qwen': dict(gguf=TEXT_DIR / DEFAULT_SPEC.filename, lora='off'),
    'qwen_lora': dict(gguf=TEXT_DIR / DEFAULT_SPEC.filename, lora=str(TEXT_DIR / 'question-lora.gguf')),
    'gemma': dict(gguf=HERE / 'models/gemma-4-E4B-it-Q4_K_M.gguf', lora='off'),
}
JUDGES = ('qwen', 'gemma')   # '강의 없이 풀기' 판정 모델. 생성 모델과 상관없이 모든 문항을 둘 다로 판정한다
# 우선순위(README §2.4). (기법, 생성 모델들)
PLAN = [('fixed', ('qwen', 'gemma')), ('twostage', ('qwen', 'gemma')), ('fixed', ('qwen_lora',)),
        ('best3', ('qwen', 'gemma'))]
# 앱 INSTRUCTION 에서 choice_prompt.txt 로 바꿔 끼울 문장(README §2.3). 앱 지시문에 이 글이 없으면 fixed_instruction 이 멈춘다
OLD_DISTRACTOR = '오답 보기는 그럴듯하지만 자막 내용과 어긋나야 합니다.'
BEST_SEEDS = (0, 1000, 2000)   # spec.seed(42)에 더하는 값

# ── 두 단계 생성(twostage): 1단계 질문·정답·근거 → 2단계 문항마다 오답 4개 ──
# 1단계 지시문. 앱 INSTRUCTION 의 난이도 정의·금지어 규칙을 따르되 보기를 만들지 않고 정답 글(answer_text)만 받는다.
# 부정형('옳지 않은 것') 문제를 금지해 2단계에서 정답 하나 + 오답 4개(늘 5지)로 만들 수 있게 한다.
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
# 1단계 응답 스키마: {high, mid, low: {question, answer_text, evidence_start, evidence_end}}
_STEM = dict(type='object', properties=dict(question=dict(type='string', minLength=1),
                                            answer_text=dict(type='string', minLength=1),
                                            evidence_start=dict(type='integer', minimum=1),
                                            evidence_end=dict(type='integer', minimum=1)),
             required=['question', 'answer_text', 'evidence_start', 'evidence_end'], additionalProperties=False)
STEM_SCHEMA = dict(type='object', properties={key: _STEM for key, _ in qg.LEVELS},
                   required=[key for key, _ in qg.LEVELS], additionalProperties=False)
# 2단계 지시문. {choice_prompt} = 사용자 고정 프롬프트(choice_prompt.txt), {script} = 그 문항의 근거 자막 줄만
DISTRACTOR_INSTRUCTION = (
    '아래 [자막]을 바탕으로 만든 객관식 문제의 오답 보기 4개를 만드세요. 정답은 이미 정해져 있습니다.\n\n{choice_prompt}\n\n'
    '오답은 자막 내용과 어긋나야 하며, 정답과 같은 뜻의 다른 표현이면 안 됩니다. 보기 글 앞에 번호를 붙이지 않습니다.\n\n'
    '[자막]\n{script}\n\n[질문]\n{question}\n\n[정답]\n{answer}')
# 2단계 응답 스키마: 정확히 4개의 비지 않은 오답 글(blindgate.py 도 같은 스키마로 오답을 다시 만든다)
DISTRACTOR_SCHEMA = dict(type='object', properties=dict(distractors=dict(
    type='array', minItems=4, maxItems=4, items=dict(type='string', minLength=1))),
    required=['distractors'], additionalProperties=False)

# ── 강의 없이 풀기(판정) ──
# 자막 없이 질문·보기만 주고 번호 하나를 고르게 한다. 맞히면 '강의 없이 풀림'(주 지표, README §3.1)
BLIND_PROMPT = ('다음은 강의 내용을 확인하는 객관식 문제입니다. 강의 내용은 주어지지 않습니다. 상식과 보기만 보고 '
                '정답일 가능성이 가장 높은 보기의 번호를 하나 고르세요.\n\n[질문]\n{question}\n\n[보기]\n{choices}')
BLIND_SAMPLING = dict(temperature=0, max_tokens=16)   # 같은 문항이면 늘 같은 답(temperature 0), 출력은 {"answer": n} 뿐이라 16 토큰


def fixed_instruction():
    """고정 프롬프트를 넣은 지시문과 고정 프롬프트 원문 (지시문, choice_prompt)을 돌려준다.

    choice_prompt.txt 에 '@@' 표시가 남아 있으면(사용자 원문을 아직 다 받지 못함) 멈춘다.
    호출: Runner.__init__, blindgate.main(choice_prompt 만 쓴다)
    """
    choice_prompt = (HERE / 'choice_prompt.txt').read_text(encoding='utf-8').strip()
    if os.getenv('COMPARE_REHEARSAL'):   # 리허설 전용: 아직 받지 못한 원문 줄 표시를 빼고 돌린다(결과는 비교에 쓰지 않는다)
        choice_prompt = '\n'.join(line for line in choice_prompt.splitlines() if '@@' not in line)
    if '@@' in choice_prompt:
        raise SystemExit('choice_prompt.txt 에 사용자 원문이 다 들어가지 않았다(@@ 표시가 남음)')
    assert OLD_DISTRACTOR in qg.INSTRUCTION, '앱 지시문이 바뀌었다. README §2.3 의 교체 위치를 다시 정할 것'
    return qg.INSTRUCTION.replace(OLD_DISTRACTOR, choice_prompt + '\n'), choice_prompt


def load_model(name, seed_offset=0):
    """비교용 LlamaTextModel. 앱 기본이 아닌 GGUF 는 실제 파일의 크기·SHA256 으로 spec 을 만든다(앱의 가중치 검사 통과용).

    입력: name - MODELS 의 키, seed_offset - 사양의 seed(42)에 더할 값(best3 의 다른 시드)
    출력: 서버를 이미 띄운(start) LlamaTextModel. 다 쓰면 호출자가 close() 해야 한다.
    부작용: 이 프로세스의 환경 변수 SUBTITLE_TEXT_MODEL·SUBTITLE_QUESTION_LORA 를 바꾼다(LlamaTextModel 이 만들 때 읽는다).
            앱 기본이 아닌 GGUF 는 부를 때마다 파일 전체(수 GB)를 읽어 해시를 계산한다.
    호출: Runner.generate·judge, blindgate.main
    """
    config = MODELS[name]
    os.environ['SUBTITLE_TEXT_MODEL'] = str(config['gguf'])
    os.environ['SUBTITLE_QUESTION_LORA'] = config['lora']
    spec = DEFAULT_SPEC
    if config['gguf'].name != DEFAULT_SPEC.filename:
        # 16MB(1 << 24) 블록씩 읽어 메모리를 적게 쓰며 SHA256 을 구한다
        digest = hashlib.sha256()
        with open(config['gguf'], 'rb') as handle:
            for block in iter(lambda: handle.read(1 << 24), b''):
                digest.update(block)
        spec = dataclasses.replace(DEFAULT_SPEC, spec_id=name, filename=config['gguf'].name,
                                   expected_bytes=config['gguf'].stat().st_size, sha256=digest.hexdigest())
    model = LlamaTextModel(Settings(), spec=dataclasses.replace(spec, seed=spec.seed + seed_offset))
    model.start(lambda: None)   # 취소 확인 없이 서버를 띄운다(가중치 해시 확인 포함)
    return model


def item_key(item):
    """AIHub 형식 문항의 식별 키: 질문과 보기 5칸을 JSON 으로 이은 글의 SHA256 앞 16자.

    판정 기록(out/judge/*.jsonl)의 key 다. report.key_of 와 같은 계산이어야 판정이 문항에 이어진다.
    같은 질문·보기면 다른 설정에서 나왔어도 같은 키라 판정을 한 번만 한다.
    """
    return hashlib.sha256(json.dumps([item['question'], *[item[f'answer_{n}'] for n in range(1, 6)]],
                                     ensure_ascii=False).encode()).hexdigest()[:16]


def choices_of(item):
    """AIHub 문항의 보기 글 목록(answer_1 … answer_5 중 빈 칸 '' 은 뺀다)."""
    return [item[f'answer_{n}'] for n in range(1, 6) if item[f'answer_{n}']]


def blind_answer(model, item):
    """자막 없이 고른 번호(1부터). 읽지 못하면 0.

    호출: Runner.judge, blindgate.gate·main
    응답 스키마가 1~보기 수 정수로 묶으므로 llama-server 의 문법 제약 디코딩이 범위 밖 번호를 막는다.
    시스템 프롬프트는 문제 생성과 같은 qg.SYSTEM_PROMPT 다(lora 필드를 넘기지 않는다. 판정 모델은 load_model 에서
    lora 'off' 로 떠서 어댑터가 실려 있지 않으므로, 필드가 없어도 어댑터가 적용되지 않는다).
    """
    choices = choices_of(item)
    schema = dict(type='object', properties=dict(answer=dict(type='integer', minimum=1, maximum=len(choices))),
                  required=['answer'], additionalProperties=False)
    prompt = BLIND_PROMPT.format(question=item['question'],
                                 choices='\n'.join(f'{n}. {text}' for n, text in enumerate(choices, 1)))
    try:
        return int(model.generate(prompt, schema, lambda: None, sampling=BLIND_SAMPLING,
                                  system_prompt=qg.SYSTEM_PROMPT)['answer'])
    # 주의: report.py·causes.py 는 0 을 따로 세지 않는다. 정답 번호와 다르므로 '못 맞힘(강의 없이 안 풀림)'으로 들어간다
    except Exception as exc:   # 판정 실패는 0 으로 남기고 계속한다(보고서는 0 을 따로 세지 않는다. 위 주의 참고)
        print('blind failed', type(exc).__name__, exc, flush=True)
        return 0


def twostage(source, model, chapters, choice_prompt):
    """두 단계 생성. 결과는 앱 generate 와 같은 모양(chapters[].question_answer, diagnostics).

    입력: source - 스냅숏의 자막(dict), model - load_model 결과, chapters - None('영상 전체' 한 목차),
          choice_prompt - 사용자 고정 프롬프트 원문
    목차마다: 1단계 요청 1회 → 문항마다 2단계 요청 1회(목차당 3회) → 보기 섞기 → 앱 rule_reasons(규칙 검사)
              → 앱 solve_reason(자막 보고 다시 풀기, 문항마다 1회). 다시 만들기는 하지 않는다.
    출력 diagnostics: failed_chapters{목차 id: 오류 요약}, total_seconds. 목차 하나라도 실패하면 그 목차는 빈 목록이다.
    주의: 섞기 시드가 '목차 id:난이도' 뿐이라, 목차 id 가 늘 같은(모든 구간이 '영상 전체') 이 실험에서는 정답 위치가
          난이도마다 고정된다(README §6.5 결함). blindgate.gate 는 시드에 구간 id 를 넣어 이 문제를 피한다.
    """
    began = time.perf_counter()
    source = validate_source(source, require_text=True)
    chapters = prepare_chapters(source, chapters)
    out, failures = [], {}

    def verify(prompt):
        """앱 solve_reason 에 넘기는 다시 풀기 요청(앱 generate 안의 ask_verify 와 같은 스키마·샘플링, 시간 집계는 없음)."""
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
                # 근거 줄 번호가 범위 밖이면 그 목차 전체를 실패로 둔다(아래 except)
                if not 1 <= start <= end <= len(lines):
                    raise ValueError('evidence out of range')
                script = '\n'.join(row.text.strip() for row in lines[start - 1:end])
                wrong = model.generate(DISTRACTOR_INSTRUCTION.format(choice_prompt=choice_prompt, script=script,
                                                                     question=stem['question'], answer=stem['answer_text']),
                                       DISTRACTOR_SCHEMA, lambda: None, sampling=dict(qg.SAMPLING, seed=model.spec.seed),
                                       system_prompt=qg.SYSTEM_PROMPT)['distractors']
                # 정답을 1번에 두고 오답 4개를 붙인 뒤(앞머리 금지어는 앱처럼 뗀다) 앱 shuffle_choices 로 섞는다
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
    """best3: 목차마다 '생성 모델이 강의 없이 맞힌 수 × 2 + 확인 필요 수'가 가장 적은 시드 결과를 고른다(같으면 앞 시드).

    입력: results - 시드별 generate 결과 목록(목차 순서가 같다고 본다), solved - solved_by 의 {문항 키: 1/0}
    빈 목차는 99점으로 두어 문항이 있는 시드를 먼저 고르게 한다. 판정 기록이 없는 문항은 '못 맞힘'(0)으로 센다.
    """
    def score(items):
        return sum(2 * solved.get(item_key(item), 0) + (item['verification'] == 'review') for item in items) if items else 99
    picked = []
    for chapter_rows in zip(*[result['chapters'] for result in results]):
        picked.append(min(chapter_rows, key=lambda row: score(row['question_answer'])))
    return dict(chapters=picked, diagnostics=dict(best_of=len(results)))


class Runner:
    """PLAN 순서대로 생성·판정을 돌리는 실행기. 결과 파일이 이미 있으면 건너뛰어 다시 실행하면 이어서 한다.

    입력: until - 마감 시각(datetime), models·techniques·clips - 비어 있지 않으면 그 이름만 돈다(리허설·부분 실행용)
    """

    def __init__(self, until, models, techniques, clips):
        self.until, self.models, self.techniques = until, models, techniques
        self.snapshots = {path.stem: json.loads(path.read_text(encoding='utf-8'))
                          for path in sorted((HERE / 'snapshots').glob('*.json')) if not clips or path.stem in clips}
        self.instruction, self.choice_prompt = fixed_instruction()

    def late(self):
        """마감 시각을 넘었는가. 구간·문항 하나를 시작하기 전마다 확인한다."""
        return datetime.datetime.now() >= self.until

    def path(self, model, technique, clip, seed=0):
        """생성 결과 파일 경로 out/gen/<모델>/<기법>/<구간>[.seed<오프셋>].json. seed 오프셋 0 은 접미사가 없다."""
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
        # 앱 모듈의 전역 지시문을 고정 프롬프트판으로 바꿔 끼운다. qg.generate 는 부를 때마다 이 전역을 읽으므로
        # 앱 코드를 고치지 않고 오답 문장만 바뀐 생성을 할 수 있다(이 프로세스 안에서만 바뀐다)
        qg.INSTRUCTION = self.instruction
        try:
            for clip in todo:
                if self.late():
                    return False
                snap = self.snapshots[clip]
                # 모델 측정치(호출 수·토큰·시간·최대 메모리)는 모델 객체에 누적된다. 구간 전 값을 함께 남겨 차이를 볼 수 있게 한다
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
        """아직 이 판정 모델로 판정하지 않은 모든 문항을 자막 없이 풀게 한다.

        대상: out/gen 아래 모든 결과 파일(모든 모델·기법·시드)의 문항. 판정은 문항 키로 기록해 한 번만 한다.
        출력: out/judge/<판정 모델>.jsonl 에 한 줄씩 {key, picked(고른 번호, 실패 0), answer(정답 번호), choices(보기 수)}.
              줄마다 flush 해 중간에 멈춰도 끝난 판정은 남는다.
        """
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
        """생성 모델 name 이 자막 없이 맞힌 문항 키 → 1/0 (best3 고르기용).

        qwen_lora 는 같은 가중치의 qwen 판정 기록을 쓴다(판정 모델은 어댑터 없이 돈다).
        """
        log = HERE / 'out/judge' / f"{name.replace('_lora', '')}.jsonl"
        rows = [json.loads(line) for line in log.open(encoding='utf-8')] if log.exists() else []
        return {row['key']: int(row['picked'] == row['answer']) for row in rows}

    def best3(self, name):
        """best3 기법: 다른 시드 두 개로 fixed 결과를 더 만들고, 판정한 뒤 목차마다 가장 덜 노골적인 시드를 고른다.

        시드 0 결과는 fixed 단계의 결과 파일을 그대로 쓴다. 시간이 다 되면 False.
        출력: out/gen/<모델>/best3/<구간>.json(seconds 는 세 시드 생성 시간의 합).
        """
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
        """PLAN 단계마다 생성 모델별로 남은 구간을 만들고, 단계가 끝나면 판정 모델마다 새 문항을 판정한다."""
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
            # --models 로 좁혔으면 그 목록에 든 판정 모델만 판정한다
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
    # --until 'HH:MM'(마감), --models·--techniques·--clips 는 쉼표로 나눈 이름 목록(비우면 전부)
    parser = argparse.ArgumentParser()
    parser.add_argument('--until', default='07:00')
    parser.add_argument('--models', default='')
    parser.add_argument('--techniques', default='')
    parser.add_argument('--clips', default='')
    args = parser.parse_args()
    split = lambda text: [part for part in text.split(',') if part]   # noqa: E731
    Runner(deadline(args.until), split(args.models), split(args.techniques), split(args.clips)).run()
