"""기법 blindgate: '자막 없이 풀기' 검사로 노골적인 문항의 오답만 다시 만든다(README §8).
  (compare/README.md 에는 아직 §8 이 없다. 이 기법의 설계와 결과는 문서에 적혀 있지 않다.)

사용: bangul-subtitle-windows/.venv/Scripts/python.exe -I -X utf8 finetuning/compare/scripts/blindgate.py [--model qwen] [--clips a_1]
입력: out/gen/<model>/fixed/<구간>.json(이미 만든 문항), out/judge/<model>.jsonl(그 문항을 자막 없이 푼 결과)
처리(문항마다):
  1) 생성 모델이 자막 없이 맞혔으면 노골적이라고 본다(판정 기록을 그대로 쓴다. 같은 프롬프트·temperature 0).
  2) 질문·정답은 두고 오답 4개만 다시 만든다. 이전 오답과 '풀린 이유'를 알려 준다. 최대 RETRIES 번.
  3) 새 보기는 섞은 뒤 (가) 자막 없이 다시 풀어 틀려야 하고 (나) 앱 검증(자막 보고 정답 하나)을 통과해야 채택한다.
  4) 끝내 채택하지 못하면 원래 문항을 둔다(원래 문항은 앱 검증을 이미 거쳤다).
출력: out/gen/<model>/blindgate/<구간>.json (report.py·run.py 판정과 같은 형식). 문항에 gate 필드를 더한다.
주의: 생성 모델이 곧 검사자라, 같은 모델의 판정은 검사를 통과하도록 맞춰진다. 공정한 지표는 다른 판정 모델이다.
  새 문항은 판정 키가 바뀐다. Runner.judge 는 out/gen 아래 모든 결과를 훑으므로, run.py 를 다시 돌리면 새 문항이 판정된다.

전체 흐름에서의 위치: run.py 의 qwen·gemma fixed 결과와 판정이 끝난 뒤에 돌리는 추가 기법이다. 결과는 report.py 가
  다른 설정과 같은 방식으로 '<모델> / blindgate' 행으로 집계한다(causes.py 는 blindgate 를 빼지 않고 센다).
의존: run.py - load_model(앱 LlamaTextModel 띄우기), blind_answer(자막 없이 풀기), item_key(판정 키), DISTRACTOR_SCHEMA(오답 4개 스키마),
        fixed_instruction(고정 프롬프트 원문), HERE, qg(= 앱 backend.app.question_generation)
      qg(앱) - VERIFY_PROMPT·VERIFY_SCHEMA·VERIFY_SAMPLING(앱 다시 풀기 검증과 같은 요청), SAMPLING·SYSTEM_PROMPT, strip_banned
"""
import argparse
import datetime
import json
import random   # 새 보기 순서 섞기(시드 문자열 고정이라 재현된다)
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))   # 같은 폴더의 run.py 를 모듈로 불러오려고 경로에 넣는다
import run  # noqa: E402
from run import HERE, qg  # noqa: E402

RETRIES = 2   # 노골적인 문항 하나에 오답을 다시 만드는 최대 횟수(시도마다 생성·자막 없이 풀기·검증 요청이 나간다)
# 오답 재생성 지시문. {previous} = 직전 오답 목록(풀렸던 것), {length} = 정답 글자 수, {script} = 근거 자막 원문
REGEN = (
    '아래 객관식 문제의 오답 보기 4개를 새로 만드세요. 질문과 정답은 그대로 둡니다.\n\n{choice_prompt}\n\n'
    '이전 오답은 강의를 듣지 않은 사람도 상식이나 보기 모양만으로 정답을 고를 수 있었습니다:\n{previous}\n\n'
    '이번 오답은 다음을 지키세요.\n'
    '- 정답과 같은 범주, 같은 문장 형식, 비슷한 길이(정답 {length}자 안팎)로 씁니다.\n'
    '- "항상·반드시·모든·오직·전혀" 같은 극단어를 쓰지 않습니다.\n'
    '- 정답을 뒤집은 문장이나 정답과 같은 뜻의 다른 표현을 쓰지 않습니다.\n'
    '- [자막]의 다른 용어·수치·사례를 활용해 강의를 들은 사람만 구별할 수 있게 합니다.\n'
    '- 오답은 자막 내용과 어긋나야 합니다. 보기 글 앞에 번호를 붙이지 않습니다.\n\n'
    '[자막]\n{script}\n\n[질문]\n{question}\n\n[정답]\n{answer}')


def choices_of(item):
    """AIHub 문항의 보기 글 목록(빈 칸 '' 은 뺀다). run.choices_of 와 같다."""
    return [item[f'answer_{n}'] for n in range(1, 6) if item[f'answer_{n}']]


def with_choices(item, choices, answer):
    """AIHub 항목의 보기·정답만 바꾼 새 항목. answer_level 은 앱처럼 보기 수 − 1."""
    new = dict(item)
    for n in range(1, 6):
        new[f'answer_{n}'] = choices[n - 1] if n <= len(choices) else ''
    new.update(answer=[answer], answer_level=len(choices) - 1)
    return new


def verify(model, item):
    """앱 검증 2단(자막 보고 보기별 참·거짓)과 같은 판정. 통과면 None, 아니면 사유.

    앱 question_generation.solve_reason 과 같은 프롬프트·스키마·샘플링을 쓰되 다음이 다르다.
      - 근거 자막으로 question_script(근거 줄을 공백으로 이은 글)를 쓴다. 앱은 근거 줄을 줄바꿈으로 잇는다.
      - 모든 예외를 'verify_failed' 로 삼킨다. 앱은 잘림·JSON 오류만 그렇게 하고 나머지는 실행 실패로 올린다.
      - 원소가 bool 인지 보지 않는다(True 만 참으로 센다). kind 는 늘 'correct' 로 본다(참인 보기 하나가 정답).
    출력: None | 'verify_failed' | 'no_answer' | 'multiple_answers' | 'answer_mismatch'
    """
    choices = choices_of(item)
    try:
        value = model.generate(qg.VERIFY_PROMPT.format(
            script=item['question_script'], question=item['question'],
            choices='\n'.join(f'{n}. {text}' for n, text in enumerate(choices, 1))),
            qg.VERIFY_SCHEMA, lambda: None, sampling=qg.VERIFY_SAMPLING, system_prompt=qg.SYSTEM_PROMPT)
    except Exception:   # 앱처럼 판정 실패는 사유로만 남긴다
        return 'verify_failed'
    fits = value.get('fits')
    if not isinstance(fits, list) or len(fits) != len(choices):
        return 'verify_failed'
    picked = [n for n, fit in enumerate(fits, 1) if fit is True]
    if len(picked) != 1:
        return 'no_answer' if not picked else 'multiple_answers'
    return None if picked[0] == item['answer'][0] else 'answer_mismatch'


def gate(model, item, solved, choice_prompt, seed):
    """(최종 문항, 기록). solved = 생성 모델이 이 문항을 자막 없이 맞혔는가.

    입력: model - run.load_model 결과, item - AIHub 형식 문항, choice_prompt - 사용자 고정 프롬프트,
          seed - 보기 섞기 시드 접두사('<구간>:<목차 안 문항 번호>')
    출력: gate 필드를 더한 문항('clean' 안 풀림 / 'regenerated' 새 오답 채택 / 'kept' 끝내 못 바꿔 원래 문항)과
          기록 {tries, log[시도별 결과: regen_failed·duplicate_choice·still_solved·검증 사유·accepted]}
    시도마다 시드를 spec.seed + 시도 번호로 바꿔 같은 응답이 되풀이되지 않게 한다.
    """
    if not solved:
        return dict(item, gate='clean'), dict(tries=0)
    answer_text = choices_of(item)[item['answer'][0] - 1]
    previous = [text for at, text in enumerate(choices_of(item), 1) if at != item['answer'][0]]
    log = []
    for attempt in range(RETRIES):
        try:
            wrong = model.generate(REGEN.format(
                choice_prompt=choice_prompt, previous='\n'.join(f'- {text}' for text in previous),
                length=len(answer_text), script=item['question_script'], question=item['question'], answer=answer_text),
                run.DISTRACTOR_SCHEMA, lambda: None, sampling=dict(qg.SAMPLING, seed=model.spec.seed + attempt),
                system_prompt=qg.SYSTEM_PROMPT)['distractors']
        except Exception as exc:
            log.append(f'regen_failed {type(exc).__name__}')
            continue
        choices = [qg.strip_banned(text) for text in [answer_text, *wrong]]
        if len(set(choices)) != len(choices) or not all(choices):
            log.append('duplicate_choice')
            continue
        order = list(range(len(choices)))
        random.Random(f'{seed}:{attempt}').shuffle(order)   # 구간 id 를 넣어 정답 위치가 구간마다 달라지게 한다
        new = with_choices(item, [choices[at] for at in order], order.index(0) + 1)
        # (가) 자막 없이 다시 풀어 또 맞히면 실패. 다음 시도에는 이번 오답을 '풀렸던 오답'으로 알려 준다
        if run.blind_answer(model, new) == new['answer'][0]:
            log.append('still_solved')
            previous = wrong
            continue
        # (나) 자막을 보고 풀었을 때 정답이 정확히 하나이고 기록된 정답과 같아야 한다
        if reason := verify(model, new):
            log.append(reason)
            continue
        log.append('accepted')
        # 앱 규칙 검사(rule_reasons: 중복·근거 대조 등)는 다시 하지 않고 '통과'로 적는다
        return dict(new, verification='passed', verification_reasons=[], gate='regenerated'), dict(tries=attempt + 1, log=log)
    return dict(item, gate='kept'), dict(tries=RETRIES, log=log)


def main(name, clips):
    """모델 name 의 fixed 결과 가운데 아직 blindgate 결과가 없는 구간을 처리한다(다시 실행하면 이어서 한다).

    입력: name - run.MODELS 의 키(판정 기록 out/judge/<name>.jsonl 이 있어야 한다. 없으면 파일을 못 열어 멈춘다),
          clips - 비어 있지 않으면 그 구간만
    출력: out/gen/<name>/blindgate/<구간>.json. seconds 는 원래 생성 시간 + 게이트 시간이라 report.py 의 목차당 초가 둘의 합이다.
    """
    # 판정 기록: {문항 키: 생성 모델이 자막 없이 맞혔는가}
    judged = {row['key']: row['picked'] == row['answer'] for row in
              map(json.loads, (HERE / f'out/judge/{name}.jsonl').open(encoding='utf-8'))}
    choice_prompt = run.fixed_instruction()[1]
    sources = sorted((HERE / f'out/gen/{name}/fixed').glob('*.json'))
    sources = [path for path in sources if '.seed' not in path.name and (not clips or path.stem in clips)]
    todo = [path for path in sources if not (HERE / f'out/gen/{name}/blindgate' / path.name).exists()]
    if not todo:
        return
    model = run.load_model(name)
    try:
        for path in todo:
            began = time.perf_counter()
            data = json.loads(path.read_text(encoding='utf-8'))
            chapters, logs = [], []
            for chapter in data['result']['chapters']:
                items = []
                for number, item in enumerate(chapter['question_answer']):
                    solved = judged.get(run.item_key(item))
                    if solved is None:   # 판정 기록이 없으면 지금 푼다
                        solved = run.blind_answer(model, item) == item['answer'][0]
                    new, log = gate(model, item, solved, choice_prompt, f'{path.stem}:{number}')
                    items.append(new)
                    logs.append(log)
                chapters.append(dict(chapter, question_answer=items))
            target = HERE / f'out/gen/{name}/blindgate' / path.name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(dict(
                result=dict(chapters=chapters, diagnostics=dict(gate=logs)),
                seconds=data['seconds'] + time.perf_counter() - began, gate_seconds=time.perf_counter() - began,
                metrics=dict(model.metrics)), ensure_ascii=False), encoding='utf-8')
            counts = {kind: sum(item.get('gate') == kind for c in chapters for item in c['question_answer'])
                      for kind in ('clean', 'regenerated', 'kept')}
            print(datetime.datetime.now().strftime('%H:%M'), 'gate', name, path.stem, counts,
                  f'{time.perf_counter() - began:.0f}s', flush=True)
    finally:
        model.close()


if __name__ == '__main__':
    # 자체 검사: 보기 5개 문항을 3개로 바꾸면 남는 칸은 '', 정답 번호와 answer_level(보기 수 − 1)도 바뀐다
    base = dict(question='q', question_script='s', answer=[2], answer_level=4, answer_1='a', answer_2='b', answer_3='c',
                answer_4='d', answer_5='e')
    moved = with_choices(base, ['x', 'y', 'z'], 3)
    assert choices_of(moved) == ['x', 'y', 'z'] and moved['answer'] == [3] and moved['answer_level'] == 2
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', default='qwen')
    parser.add_argument('--clips', default='')
    args = parser.parse_args()
    main(args.model, {clip for clip in args.clips.split(',') if clip})
