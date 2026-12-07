"""생성 평가: 앱과 같은 조건(llama.cpp b11789 llama-server · Q4_K_M · JSON 스키마 강제 · 앱 샘플링)으로
검증셋(val, 정답 있음)과 일반화셋(ood, 앱 실제 강의 목차, 정답 없음)의 문제를 만들고 채점한다.

사용: python scripts/eval_generate.py <실험 id>   (어댑터 <id>.gguf 가 없으면 원래 모델로 평가 = E000)
출력: experiments/<id>/gen_metrics.json, samples/gen_val.jsonl, samples/gen_ood.jsonl(Git 제외)
서버는 GPU(-ngl 99)로 띄운다. 앱 배포는 CPU 지만 같은 가중치·문법 제약이라 출력 분포는 같다고 보고, 시간만 다르다.

지표(문항=한 목차의 상·중·하 각 1개, 비율은 0~1):
  format_ok         앱 validate_output 의 형식 조건을 다시 쓴 검사(form)의 통과율(목차 단위)
  choice_match      [val] 난이도별 보기 수가 AIHub 정답과 같은 비율
  kind_acc          [val] 유형(correct/옳지 않은 것 고르기)이 정답과 같은 비율
  evidence_iou      [val] 근거 줄 구간과 정답 구간의 IoU 평균
  kind_consistency  유형과 문제 문장의 부정어(아닌·않은…)가 맞는 비율
  banned_rate       앱 금지어("영상에서", "강사가" 등)가 든 문항 비율
  line_ref_rate     문제·보기가 자막 줄 번호("[6]")나 '자막'을 가리키는 비율(학습자에게 쓸모없는 문항)
  dup_rate          같은 목차의 두 질문이 거의 같거나(difflib ≥ .8) 정답 보기 글이 같은 목차 비율(앱 duplicate_question 과 같은 규칙).
                    앱처럼 다시 만든 뒤의 최종 결과로 잰다
  first_dup_rate    다시 만들기 전 첫 응답의 dup_rate(모델 자체의 중복 경향)
  fallback_rate     어댑터가 두 번 다 중복이라 원래 모델로 만든 목차 비율(앱 question_generation 과 같은 순서:
                    시드 42 → 중복·형식 오류면 43 → 어댑터가 있고 그래도 중복이면 어댑터 끄고 44)
  val_score = format_ok × mean(choice_match, kind_acc, evidence_iou)
  ood_score = format_ok × (1 − mean(1−kind_consistency, banned_rate, line_ref_rate, dup_rate))

앱과 같은 점과 다른 점(이 스크립트는 앱 코드를 import 하지 않고 규칙을 다시 썼다. 서버에는 앱 코드가 없다):
  같다 - 응답 스키마·샘플링·금지어(data/app_prompt.json 으로 받은 앱 값), 요청 본문의 max_tokens·seed·top_k,
         시드를 바꿔 다시 만들기와 어댑터를 끄고 한 번 더 만들기의 순서, 중복 판정(difflib ≥ .8 또는 같은 정답 보기 글).
  다르다 - 이 평가가 다시 만들기·대체를 하는 사유는 '형식 오류·중복'뿐이다(RETRY_VERSION 1).
           앱은 다시 풀기 검증 사유(answer_mismatch·multiple_answers·no_answer)와 부정형(negative_question)에도
           다시 만들고, 부정형이 남아도 원래 모델로 대체한다(question_generation.RETRY_REASONS·FALLBACK_REASONS).
           이 평가는 다시 풀기 검증(모델 요청)을 하지 않는다.
         - form 은 앱 validate_output 과 달리 앞머리 금지어·보기 자리 번호를 떼지 않고 '보기가 서로 다른가'를 본다.
         - NEGATIVE 는 앱 정규식이 아니라 prepare_data.py 의 AIHub 정제용 정규식이다(kind 일치 지표용).

전체 흐름에서의 위치:
  queue.sh 가 train.py 다음에 부른다(reeval.sh 는 끝난 실험에 다시 부른다). 결과 gen_metrics.json 은 plots.py(결과표)가,
  samples/gen_*.jsonl(행별 생성 결과)은 analyze.py(짝지은 통계 비교·중복률)가 읽는다.
  성공하면 queue.sh 가 DONE 을 만든다. 실패(예외)하면 FAILED 다.

의존: 표준 라이브러리만 쓴다(urllib 로 llama-server HTTP 호출, ThreadPoolExecutor 로 동시 요청).
  외부 실행 파일: llama.cpp b11789 CUDA 빌드 llama-server(SERVER). 입력: data/app_prompt.json·val.jsonl·ood.jsonl(prepare_data.py).
"""
import collections
import json
import re
import subprocess                                  # llama-server 프로세스 실행
import sys
import time
import urllib.request                              # llama-server OpenAI 호환 HTTP API 호출
from concurrent.futures import ThreadPoolExecutor  # 행을 PARALLEL 개씩 동시에 요청한다
from difflib import SequenceMatcher                # 질문 유사도(중복 판정)
from pathlib import Path

# 서버 경로(README §5 서버 준비). 이 PC 경로가 아니다.
HERE = Path(__file__).resolve().parents[1]
SERVER = '/workspace/q/llama.cpp/build-cuda/bin/llama-server'
GGUF = '/workspace/q/gguf/Qwen3.5-4B-Q4_K_M.gguf'   # 앱과 같은 파일(SHA256 00fe7986…)
# PORT - 평가 전용 llama-server 포트. PARALLEL - 서버 슬롯 수이자 동시 요청 수.
# 서버 문맥은 8192 × PARALLEL 로 띄운다. -c 를 슬롯 수로 나누는 llama-server 동작을 전제로, 슬롯마다 앱과 같은 8192 토큰을 주려는 값이다.
PORT, PARALLEL = 18090, 4
LEVELS = ('high', 'mid', 'low')
RETRY_VERSION = 1   # 앱처럼 다시 만들기(중복·형식 오류)를 넣은 평가. 이 값이 없는 gen_metrics 는 reeval.sh 가 다시 잰다
APP = json.loads((HERE / 'data' / 'app_prompt.json').read_text(encoding='utf-8'))
BANNED = re.compile(APP['banned'])
NEGATIVE = re.compile(r'(?:아닌|않은|않는|없는|틀린|잘못된|옳지\s*않|맞지\s*않|거리가\s*먼)')   # prepare_data.NEGATIVE 와 같은 글
# 문제·보기가 자막 줄 번호 '[6]' 이나 '자막'이라는 말을 가리키면 학습자에게 쓸모없는 문항이다(line_ref_rate)
LINE_REF = re.compile(r'\[\d+\]|자막')
# 앱 LlamaTextModel 요청 본문과 같은 값(analysis_model_spec: 출력 1500, seed 42, top_k 20)
BODY = dict(max_tokens=1500, seed=42, top_k=20, chat_template_kwargs=dict(enable_thinking=False),
            response_format=dict(type='json_schema', json_schema=dict(name='analysis', strict=True, schema=APP['schema'])),
            **APP['sampling'])


def post(path, body, timeout=900):
    """평가 서버에 JSON POST 를 보내고 JSON 응답을 돌려준다. timeout 은 초(긴 생성과 슬롯 대기를 감안해 15분)."""
    request = urllib.request.Request(f'http://127.0.0.1:{PORT}{path}', data=json.dumps(body).encode(),
                                     headers={'Content-Type': 'application/json'})
    return json.loads(urllib.request.urlopen(request, timeout=timeout).read())


def form(value, n):
    """앱 validate_output 과 같은 형식 검사. 통과하면 None, 아니면 사유.

    입력: value - 모델 응답 JSON, n - 그 행의 자막 줄 수(근거 줄 번호의 상한)
    출력: None | 'keys'(high·mid·low 가 아님) | 'item'(보기 2~5개·서로 다름·비지 않음, 질문, 정답 번호 범위, kind,
          1 ≤ 근거 시작 ≤ 끝 ≤ n 중 하나라도 어김)
    주의: 앱은 앞머리 금지어와 보기 자리 번호를 뗀 뒤 검사한다. 여기서는 떼지 않으므로 '1. 가'·'2. 가' 같은 보기를 통과시킨다.
          문항이 dict 가 아니면 예외가 나고, 호출자(run 안의 one)가 그것도 형식 실패로 센다.
    """
    if not isinstance(value, dict) or set(value) != set(LEVELS):
        return 'keys'
    for key in LEVELS:
        item, choices = value[key], value[key].get('choices')
        if not (isinstance(choices, list) and 2 <= len(choices) <= 5 and all(isinstance(c, str) and c.strip() for c in choices)
                and len({c.strip() for c in choices}) == len(choices) and str(item.get('question', '')).strip()
                and isinstance(item.get('answer'), int) and 1 <= item['answer'] <= len(choices)
                and item.get('kind') in ('correct', 'incorrect') and isinstance(item.get('evidence_start'), int)
                and isinstance(item.get('evidence_end'), int) and 1 <= item['evidence_start'] <= item['evidence_end'] <= n):
            return 'item'
    return None


def duplicated(value):
    """앱 rule_reasons 의 duplicate_question 과 같은 판정: 질문 유사도 ≥ .8 이거나 정답 보기 글이 같다."""
    items = [value[k] for k in LEVELS]
    return any(SequenceMatcher(None, a['question'], b['question']).ratio() >= .8
               or a['choices'][a['answer'] - 1] == b['choices'][b['answer'] - 1]
               for i, a in enumerate(items) for b in items[i + 1:])


def iou(a, b):
    """근거 줄 구간 두 개((시작, 끝), 양 끝 포함 줄 번호)의 IoU = 겹치는 줄 수 / 합친 범위의 줄 수. 0~1."""
    inter = max(0, min(a[1], b[1]) - max(a[0], b[0]) + 1)
    return inter / (max(a[1], b[1]) - min(a[0], b[0]) + 1)


def score(rows):
    """생성 결과 목록 → 지표 dict. 정답(gold)이 있는 행만 정답 비교 지표에 들어간다.

    호출: run(셋 전체, 과목·학교급별), 아래 __main__ 자체 검사
    입력: rows - run 안의 one 이 만든 결과 dict 목록(error, output, gold?, first_dup?, fallback?)
    출력: format_ok·kind_consistency·banned_rate·line_ref_rate·dup_rate·first_dup_rate·fallback_rate,
          choices_by_level(난이도별 [2지, 3지, 4지, 5지] 문항 수), answer_positions(정답 번호별 문항 수),
          정답이 있으면 choice_match·kind_acc·evidence_iou·val_score, 그리고 ood_score. 분모가 0 인 비율은 None.
    분모: format_ok 는 행 수, 문항 지표는 형식 통과 문항 수(items), 중복·대체율은 형식 통과 행 수다.
    주의: ood_score 는 정답이 있는 val 에도 계산되어 들어간다(plots.py 는 ood 셋의 값만 쓴다. analyze.py 는 gen_metrics.json 을 읽지 않는다).
    """
    counts = collections.Counter()
    sums = collections.defaultdict(float)
    by_level = collections.Counter()
    for row in rows:
        counts['rows'] += 1
        if row['error']:
            continue
        counts['format_ok'] += 1
        value, gold = row['output'], row.get('gold')
        counts['dup'] += duplicated(value)
        counts['first_dup'] += row.get('first_dup', duplicated(value))
        counts['fallback'] += row.get('fallback', False)
        for key in LEVELS:
            item = value[key]
            text = ' '.join([item['question'], *item['choices']])
            counts['items'] += 1
            by_level[(key, len(item['choices']))] += 1
            counts['kind_consistent'] += (item['kind'] == 'incorrect') == bool(NEGATIVE.search(item['question']))
            counts['banned'] += bool(BANNED.search(text))
            counts['line_ref'] += bool(LINE_REF.search(text))
            counts['answer_pos_' + str(item['answer'])] += 1
            if gold:
                truth = gold[key]
                counts['gold_items'] += 1
                counts['choice_match'] += len(item['choices']) == len(truth['choices'])
                counts['kind_match'] += item['kind'] == truth['kind']
                sums['iou'] += iou((item['evidence_start'], item['evidence_end']), (truth['evidence_start'], truth['evidence_end']))
    # rate(a, b) = counts[a] / counts[b] 를 소수 넷째 자리로. 분모가 0 이면 None
    rate = lambda a, b: round(counts[a] / counts[b], 4) if counts[b] else None  # noqa: E731
    result = dict(rows=counts['rows'], format_ok=rate('format_ok', 'rows'), kind_consistency=rate('kind_consistent', 'items'),
                  banned_rate=rate('banned', 'items'), line_ref_rate=rate('line_ref', 'items'), dup_rate=rate('dup', 'format_ok'),
                  first_dup_rate=rate('first_dup', 'format_ok'), fallback_rate=rate('fallback', 'format_ok'),
                  choices_by_level={k: [by_level[(k, n)] for n in range(2, 6)] for k in LEVELS},
                  answer_positions={str(n): counts[f'answer_pos_{n}'] for n in range(1, 6)})
    if counts['gold_items']:
        result.update(choice_match=rate('choice_match', 'gold_items'), kind_acc=rate('kind_match', 'gold_items'),
                      evidence_iou=round(sums['iou'] / counts['gold_items'], 4))
        result['val_score'] = round(result['format_ok'] * (result['choice_match'] + result['kind_acc'] + result['evidence_iou']) / 3, 4)
    if result['format_ok'] is not None and result['kind_consistency'] is not None:
        bad = ((1 - result['kind_consistency']) + result['banned_rate'] + result['line_ref_rate'] + (result['dup_rate'] or 0)) / 4
        result['ood_score'] = round(result['format_ok'] * (1 - bad), 4)
    return result


def run(exp):
    """실험 하나의 생성 평가. 평가 전용 llama-server 를 띄워 val·ood 모든 행에 문제를 만들고 채점해 저장한다.

    호출: 아래 __main__ (queue.sh·reeval.sh 가 `python scripts/eval_generate.py <id>` 로 부른다)
    입력: exp - 실험 id. experiments/<id>/<id>.gguf 가 있으면 어댑터를 얹고, 없으면 원래 모델로 평가한다(E000·train=false).
    출력(파일): samples/gen_val.jsonl·gen_ood.jsonl(행별 결과), samples/server.log, gen_metrics.json
    부작용: GPU 에 서버 프로세스를 띄우고 끝나면 terminate 한다. 예외는 그대로 올라가 queue.sh 가 FAILED 로 적는다.
    """
    out = HERE / 'experiments' / exp
    adapter = out / f'{exp}.gguf'
    old = out / 'gen_metrics.json'
    # 어댑터가 없는 실험(E000)은 몇 번을 돌려도 같은 결과다. 같은 평가 규칙으로 이미 잰 값이 있으면 다시 돌리지 않는다
    if not adapter.exists() and old.exists() and json.loads(old.read_text(encoding='utf-8')).get('retry_version') == RETRY_VERSION:
        print('원래 모델 생성 평가는 이미 있다(같은 가중치·시드라 결과가 같다). 건너뛴다')
        return
    # 서버 옵션: -ngl 99 = 모든 층을 GPU 에, 생각 모드는 끈다(앱과 같다), --jinja = GGUF 안의 채팅 템플릿 사용.
    # 어댑터는 --lora-init-without-apply 로 '실어만 두고' 요청마다 lora 필드로 켠다(앱 analysis_model 과 같은 방식)
    command = [SERVER, '-m', GGUF, '--host', '127.0.0.1', '--port', str(PORT), '-ngl', '99', '-c', str(8192 * PARALLEL),
               '--parallel', str(PARALLEL), '--no-webui', '--reasoning', 'off', '--reasoning-budget', '0', '--jinja',
               '--chat-template-kwargs', '{"enable_thinking":false}']
    if adapter.exists():
        command += ['--lora', str(adapter), '--lora-init-without-apply']
    (out / 'samples').mkdir(parents=True, exist_ok=True)
    server = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=open(out / 'samples' / 'server.log', 'w'))
    try:
        # 서버가 뜰 때까지 최대 약 300번(1초 간격) /health 를 확인한다.
        # 주의: 끝내 뜨지 않아도 멈추지 않고 진행한다. 그러면 모든 요청이 실패해 형식 실패(format_ok 0)로 기록된다
        for _ in range(300):
            try:
                urllib.request.urlopen(f'http://127.0.0.1:{PORT}/health', timeout=5)
                break
            except Exception:
                time.sleep(1)
        # 시도 목록 (seed, 요청에 더할 필드): 42·43 은 어댑터를 켜고(있을 때), 44 는 어댑터를 scale 0 으로 명시해 끈다.
        # 어댑터가 없으면 42·43 두 번뿐이다(앱 question_generation 의 attempt 0·1·2 와 같은 시드 순서)
        extra = dict(lora=[dict(id=0, scale=1.0)]) if adapter.exists() else {}
        tries = [(42, extra), (43, extra)] + ([(44, dict(lora=[dict(id=0, scale=0.0)]))] if adapter.exists() else [])
        metrics = dict(id=exp, adapter=adapter.exists(), retry_version=RETRY_VERSION,
                       body={k: v for k, v in BODY.items() if k != 'response_format'})
        for split in ('val', 'ood'):
            rows = [json.loads(line) for line in open(HERE / 'data' / f'{split}.jsonl', encoding='utf-8')]

            def one(row):
                """행 하나 → 결과 dict(id, meta, error, output, gold?, first_dup, fallback?, attempts). 스레드 풀에서 돈다.

                첫 시도의 결과는 first_dup(모델 자체의 중복 경향)으로 남기고, 최종 output 은 '형식 통과 + 중복 없음'을
                우선해 고른 시도다(kept). 어떤 시도도 형식을 통과하지 못하면 첫 시도의 error 가 남는다.
                """
                # 자막 줄 수 = 사용자 프롬프트에서 줄 머리가 '[n] ' 인 줄의 수(근거 줄 번호 상한)
                n = len(re.findall(r'^\[\d+\] ', row['messages'][1]['content'], re.M))
                result = dict(id=row['id'], meta=row['meta'], error=None, output=None)
                if len(row['messages']) > 2:
                    result['gold'] = json.loads(row['messages'][2]['content'])
                kept = None   # 지금까지 남긴 시도(형식 통과한 것 중 중복이 없는 쪽을 우선)
                for attempt, (seed, lora) in enumerate(tries):
                    if attempt == 2 and kept and not kept['dup']:
                        break   # 앱도 중복이 남았거나 결과가 없을 때만 원래 모델로 만든다
                    try:
                        text = post('/v1/chat/completions', dict(BODY, seed=seed, messages=row['messages'][:2], **lora))['choices'][0]['message']['content']
                        output = json.loads(text)
                        error = form(output, n)
                    except Exception as exc:   # 잘림·JSON 오류도 형식 실패로 센다
                        output, error = None, type(exc).__name__
                    made = dict(output=output, error=error, dup=not error and duplicated(output), attempt=attempt)
                    if attempt == 0:
                        result['output'], result['error'] = output, error
                        result['first_dup'] = made['dup']
                    if not error and (kept is None or (kept['dup'] and not made['dup'])):
                        kept = made
                    if not error and not made['dup']:
                        break
                if kept:
                    result.update(output=kept['output'], error=None, fallback=kept['attempt'] == 2)
                # attempt 는 마지막으로 요청한 시도 번호다. 형식 통과·중복 없음이면 그 자리에서 break 하므로,
                # attempt 2 에 왔을 때 kept 는 늘 None 이거나 중복이다(위의 'attempt == 2 and kept and not dup' 검사는 실제로는 걸리지 않는다)
                result['attempts'] = attempt + 1
                return result

            # pool.map 은 입력 순서대로 결과를 돌려준다. 그래서 gen_*.jsonl 의 행 순서는 data/*.jsonl 과 같다
            began = time.time()
            with ThreadPoolExecutor(PARALLEL) as pool:
                results = list(pool.map(one, rows))
            (out / 'samples' / f'gen_{split}.jsonl').write_text(
                ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in results), encoding='utf-8')
            metrics[split] = dict(score(results), seconds=round(time.time() - began, 1))
            if split == 'val':   # 과목·학교급별(주제·수준 일반화)
                for key in ('subject', 'school'):
                    for name in sorted({r['meta'][key] for r in results}):
                        metrics[split][f'{key}:{name}'] = score([r for r in results if r['meta'][key] == name])
            print(split, json.dumps(metrics[split], ensure_ascii=False)[:400], flush=True)
        (out / 'gen_metrics.json').write_text(json.dumps(metrics, ensure_ascii=False, indent=1), encoding='utf-8')
    finally:
        server.terminate()


if __name__ == '__main__':
    # 자체 검사(서버를 띄우기 전): 부정어가 있는 'incorrect' 문항은 kind 일치로 세고,
    # 정답 보기 글이 같으면 중복, 정답·질문이 모두 다르면 중복이 아니다
    assert score([dict(error=None, gold=None, output={k: dict(question=f'{k} 옳지 않은 것은?', choices=['a', 'b'], answer=1,
                                                              kind='incorrect', evidence_start=1, evidence_end=1) for k in LEVELS})])['kind_consistency'] == 1
    same = {k: dict(question=q, choices=['가', '나'], answer=1) for k, q in zip(LEVELS, ('물은 몇 도에서 끓나', '세포의 기능은', '지도의 축척은'))}
    assert duplicated(same) and not duplicated(dict(same, low=dict(same['low'], answer=2)) | {'mid': dict(same['mid'], choices=['다', '라'])})
    run(sys.argv[1])
