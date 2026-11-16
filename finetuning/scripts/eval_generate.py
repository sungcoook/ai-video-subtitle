"""생성 평가: 앱과 같은 조건(llama.cpp b11789 llama-server · Q4_K_M · JSON 스키마 강제 · 앱 샘플링)으로
검증셋(val, 정답 있음)과 일반화셋(ood, 앱 실제 강의 목차, 정답 없음)의 문제를 만들고 채점한다.

사용: python scripts/eval_generate.py <실험 id>   (어댑터 <id>.gguf 가 없으면 원래 모델로 평가 = E000)
출력: experiments/<id>/gen_metrics.json, samples/gen_val.jsonl, samples/gen_ood.jsonl(Git 제외)
서버는 GPU(-ngl 99)로 띄운다. 앱 배포는 CPU 지만 같은 가중치·문법 제약이라 출력 분포는 같다고 보고, 시간만 다르다.

지표(문항=한 목차의 상·중·하 각 1개, 비율은 0~1):
  format_ok         앱 validate_output 과 같은 형식 검사 통과율(목차 단위)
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
"""
import collections
import json
import re
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
SERVER = '/workspace/q/llama.cpp/build-cuda/bin/llama-server'
GGUF = '/workspace/q/gguf/Qwen3.5-4B-Q4_K_M.gguf'   # 앱과 같은 파일(SHA256 00fe7986…)
PORT, PARALLEL = 18090, 4
LEVELS = ('high', 'mid', 'low')
RETRY_VERSION = 1   # 앱처럼 다시 만들기(중복·형식 오류)를 넣은 평가. 이 값이 없는 gen_metrics 는 reeval.sh 가 다시 잰다
APP = json.loads((HERE / 'data' / 'app_prompt.json').read_text(encoding='utf-8'))
BANNED = re.compile(APP['banned'])
NEGATIVE = re.compile(r'(?:아닌|않은|않는|없는|틀린|잘못된|옳지\s*않|맞지\s*않|거리가\s*먼)')
LINE_REF = re.compile(r'\[\d+\]|자막')
# 앱 LlamaTextModel 요청 본문과 같은 값(analysis_model_spec: 출력 1500, seed 42, top_k 20)
BODY = dict(max_tokens=1500, seed=42, top_k=20, chat_template_kwargs=dict(enable_thinking=False),
            response_format=dict(type='json_schema', json_schema=dict(name='analysis', strict=True, schema=APP['schema'])),
            **APP['sampling'])


def post(path, body, timeout=900):
    request = urllib.request.Request(f'http://127.0.0.1:{PORT}{path}', data=json.dumps(body).encode(),
                                     headers={'Content-Type': 'application/json'})
    return json.loads(urllib.request.urlopen(request, timeout=timeout).read())


def form(value, n):
    """앱 validate_output 과 같은 형식 검사. 통과하면 None, 아니면 사유."""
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
    inter = max(0, min(a[1], b[1]) - max(a[0], b[0]) + 1)
    return inter / (max(a[1], b[1]) - min(a[0], b[0]) + 1)


def score(rows):
    """생성 결과 목록 → 지표 dict. 정답(gold)이 있는 행만 정답 비교 지표에 들어간다."""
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
    out = HERE / 'experiments' / exp
    adapter = out / f'{exp}.gguf'
    old = out / 'gen_metrics.json'
    if not adapter.exists() and old.exists() and json.loads(old.read_text(encoding='utf-8')).get('retry_version') == RETRY_VERSION:
        print('원래 모델 생성 평가는 이미 있다(같은 가중치·시드라 결과가 같다). 건너뛴다')
        return
    command = [SERVER, '-m', GGUF, '--host', '127.0.0.1', '--port', str(PORT), '-ngl', '99', '-c', str(8192 * PARALLEL),
               '--parallel', str(PARALLEL), '--no-webui', '--reasoning', 'off', '--reasoning-budget', '0', '--jinja',
               '--chat-template-kwargs', '{"enable_thinking":false}']
    if adapter.exists():
        command += ['--lora', str(adapter), '--lora-init-without-apply']
    (out / 'samples').mkdir(parents=True, exist_ok=True)
    server = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=open(out / 'samples' / 'server.log', 'w'))
    try:
        for _ in range(300):
            try:
                urllib.request.urlopen(f'http://127.0.0.1:{PORT}/health', timeout=5)
                break
            except Exception:
                time.sleep(1)
        extra = dict(lora=[dict(id=0, scale=1.0)]) if adapter.exists() else {}
        tries = [(42, extra), (43, extra)] + ([(44, dict(lora=[dict(id=0, scale=0.0)]))] if adapter.exists() else [])
        metrics = dict(id=exp, adapter=adapter.exists(), retry_version=RETRY_VERSION,
                       body={k: v for k, v in BODY.items() if k != 'response_format'})
        for split in ('val', 'ood'):
            rows = [json.loads(line) for line in open(HERE / 'data' / f'{split}.jsonl', encoding='utf-8')]

            def one(row):
                n = len(re.findall(r'^\[\d+\] ', row['messages'][1]['content'], re.M))
                result = dict(id=row['id'], meta=row['meta'], error=None, output=None)
                if len(row['messages']) > 2:
                    result['gold'] = json.loads(row['messages'][2]['content'])
                kept = None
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
                result['attempts'] = attempt + 1
                return result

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
    assert score([dict(error=None, gold=None, output={k: dict(question=f'{k} 옳지 않은 것은?', choices=['a', 'b'], answer=1,
                                                              kind='incorrect', evidence_start=1, evidence_end=1) for k in LEVELS})])['kind_consistency'] == 1
    same = {k: dict(question=q, choices=['가', '나'], answer=1) for k, q in zip(LEVELS, ('물은 몇 도에서 끓나', '세포의 기능은', '지도의 축척은'))}
    assert duplicated(same) and not duplicated(dict(same, low=dict(same['low'], answer=2)) | {'mid': dict(same['mid'], choices=['다', '라'])})
    run(sys.argv[1])
