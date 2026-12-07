"""실험 하나 학습·손실 평가·어댑터 저장·GGUF 변환(GPU 서버에서 queue.sh 가 부른다).

사용: python scripts/train.py configs/E001-xxx.json
설정 키와 기본값은 DEFAULTS. "train": false 면 학습하지 않고(LoRA B=0 이라 원래 모델과 같다) 원래 모델의 손실만 잰다(E000).
출력(experiments/<id>/):
  config.json        실제로 쓴 설정(기본값 포함)
  log_history.json   step 별 train loss·lr·grad_norm 과 eval_loss 등 Trainer.state.log_history, 그리고 검증 손실을 잴 때마다
                     AccuracyCallback 이 더한 {step, eval_token_accuracy, train_token_accuracy} 기록
  metrics.json       최종(최적 체크포인트) 검증 손실·토큰 정확도, 과목·학교급별 검증 손실, 시간·VRAM·버전
  adapter/, <id>.gguf  PEFT 어댑터와 llama.cpp 용 f16 GGUF(최적 체크포인트)
손실: 다음 토큰 cross-entropy 를 assistant 응답 토큰에만 평균한다(train_on_responses_only 가 프롬프트를 -100 으로 가린다).
토큰 정확도(eval_token_accuracy·train_token_accuracy, 이 파일의 token_accuracy 가 직접 잰다): 같은 응답 토큰에서
  teacher forcing 다음 토큰 argmax 가 정답과 같은 비율. TRL 의 mean_token_accuracy 는 Unsloth 에서 비어 있어 쓰지 않는다.

전체 흐름에서의 위치:
  queue.sh 가 실험마다 맨 먼저 부른다. 입력은 prepare_data.py 가 만든 data/train.jsonl·val.jsonl 이다(ood 는 쓰지 않는다).
  다음 단계 eval_generate.py 가 <id>.gguf 를 llama-server 에 얹어 생성 평가를 하고, plots.py·analyze.py 가
  metrics.json·log_history.json 을 읽어 그래프·결과표·통계 비교를 만든다.
  최종 채택한 어댑터의 <id>.gguf 가 앱의 bangul-subtitle-windows/models/text-analysis/question-lora.gguf 가 된다(README §6).

실행 환경: GPU 서버 전용(CUDA, README §5 서버 준비). 이 PC 에는 unsloth·trl 등이 없어 실행되지 않는다.
  모듈 수준에서 바로 학습을 시작하는 스크립트다(import 하면 학습이 돈다).

의존(외부 라이브러리, 서버에 설치):
  unsloth       - Hugging Face 모델 학습을 빠르고 메모리 적게 하는 패치 모음. 모델 로드·LoRA 부착(FastLanguageModel),
                  메모리 절약 gradient checkpointing, 응답 토큰만 학습하도록 label 을 가리는 train_on_responses_only 를 쓴다.
  trl           - Hugging Face 의 지도 미세조정(SFT) 도구. SFTTrainer·SFTConfig 가 채팅 글을 토큰화해 학습·평가 루프를 돌린다.
  peft          - LoRA 구현 라이브러리. get_peft_model 이 안에서 쓰고, LoRA+ 옵티마이저(create_loraplus_optimizer)를 여기서 만든다.
  transformers  - 모델·토크나이저·Trainer 의 바탕. TrainerCallback(평가 때 토큰 정확도를 더하는 훅)을 쓴다.
  datasets      - Hugging Face 데이터셋. 행 목록을 Trainer 가 받는 Dataset 으로 바꾼다.
  torch         - 텐서 연산·GPU·bf16, AdamW 옵티마이저, 최대 VRAM 측정.
  외부 실행: llama.cpp 의 convert_lora_to_gguf.py(PEFT 어댑터 → 앱 llama-server 가 읽는 GGUF).
  앱 코드(backend.app.*)는 import 하지 않는다. 앱과 같은 요청 글은 prepare_data.py 가 이미 data/ 에 넣어 두었다.
"""
import json
import random       # 데이터 양 실험의 표본 추출, 오버샘플 뒤 섞기(시드 고정)
import shutil       # 끝난 뒤 checkpoints/ 폴더 지우기
import subprocess   # GGUF 변환 스크립트 실행
import sys
import time
from pathlib import Path

import unsloth  # noqa: F401  다른 라이브러리보다 먼저 불러야 패치가 적용된다
from unsloth import FastLanguageModel
from unsloth.chat_templates import train_on_responses_only
import datasets       # 버전 기록용
import peft           # 버전 기록용(LoRA+ 옵티마이저는 아래에서 필요할 때만 불러온다)
import torch
import transformers   # TrainerCallback, 버전 기록
import trl            # 버전 기록용
from datasets import Dataset
from trl import SFTConfig, SFTTrainer

# 서버 경로(README §5 서버 준비). 이 PC 경로가 아니다.
HERE = Path(__file__).resolve().parents[1]   # finetuning/ (서버에서는 /workspace/finetuning)
BASE = '/workspace/q/Qwen3.5-4B'          # 앱 GGUF 를 만든 원본 Qwen/Qwen3.5-4B (bf16)
LLAMA = Path('/workspace/q/llama.cpp')    # b11789, 앱 llama-server 와 같은 버전의 변환기
# 실험 설정 기본값. configs/<id>.json 에는 이 값과 다른 키만 적는다(README §4). 모든 키가 config.json 에 함께 남는다.
#   train        - False 면 학습하지 않고 원래 모델의 손실만 잰다(E000). note - 결과표의 메모 칸
#   r·alpha      - LoRA 랭크와 배율. 어댑터 출력은 (alpha/r)·BA 다. dropout - LoRA 입력 dropout(정규화)
#   rslora       - True 면 배율을 alpha/√r 로 쓴다(rank-stabilized LoRA, 큰 r 에서 학습이 덜 불안정하다)
#   targets      - LoRA 를 붙일 층. 어텐션 q·k·v·o 와 MLP gate·up·down(선형 어텐션 층은 GGUF 변환 위험 때문에 뺀다, README §3.1)
#   lr·epochs·scheduler·warmup·weight_decay - 학습률, 학습 횟수(소수 가능), 스케줄, 워밍업 비율, 가중치 감쇠
#   batch·grad_accum - 장치당 배치와 누적 step. 실효 배치 = batch × grad_accum(기본 8). 16GB GPU 에 맞춘 값이다
#   max_seq      - 채팅 템플릿을 씌운 글의 최대 토큰 수. 넘는 행은 학습·검증에서 뺀다(load)
#   neftune      - NEFTune 임베딩 노이즈 세기(None 이면 끔). 일반화 실험용
#   train_limit  - 0 이 아니면 train 행을 이 수만큼만 무작위로 쓴다(데이터 양 실험). seed - 모든 난수의 시드
#   설정 파일에 'group' 을 적으면 analyze.py 가 시드 반복 묶음으로 쓴다(이 DEFAULTS 에는 없다. 없으면 실험 id 가 그룹이다)
DEFAULTS = dict(
    train=True, note='',
    r=16, alpha=16, dropout=0.0, rslora=False,
    targets=['q_proj', 'k_proj', 'v_proj', 'o_proj', 'gate_proj', 'up_proj', 'down_proj'],
    lr=2e-4, epochs=1.0, scheduler='cosine', warmup=0.05, weight_decay=0.0,
    batch=1, grad_accum=8, max_seq=2048, neftune=None, train_limit=0, seed=3407,
    loraplus_ratio=None,     # LoRA+ (Hayou et al. 2024): B 행렬 학습률 = lr × 이 값
    exclude_subject=None,    # 이 과목을 학습에서 뺀다(처음 보는 주제 일반화 시험). val 은 그대로
    neg_oversample=1,        # '옳지 않은 것 고르기' 문항이 있는 행을 이 배수만큼 반복(유형 불균형 보정)
    eval_every=38,   # step. 1 epoch(약 228 step)에 6번 검증 손실을 잰다
)


def load(name, tokenizer, limit=0, seed=0):
    """data/<name> JSONL → 학습에 쓸 행 목록. 행마다 채팅 템플릿을 씌운 글을 row['text'] 에 넣는다.

    입력: name - 'train.jsonl' | 'val.jsonl', tokenizer - 모델 토크나이저, limit·seed - 데이터 양 실험의 표본 수·시드
    출력: max_seq 토큰 이하인 행만 남긴 목록(넘는 행은 조용히 뺀다. 실제 학습 행 수는 metrics.json n_train·n_val)
    왜 enable_thinking=False: 앱이 Qwen3.5 를 생각 모드 없이 부르므로(llama-server --reasoning off) 같은 템플릿으로 배운다.
    주의: 모듈 전역 CFG(아래에서 정의)를 읽는다. CFG 를 만든 뒤에만 부를 수 있다.
    """
    rows = [json.loads(line) for line in open(HERE / 'data' / name, encoding='utf-8')]
    if limit:
        rows = random.Random(seed).sample(rows, limit)   # 데이터 양 실험용
    kept = []
    for row in rows:
        row['text'] = tokenizer.apply_chat_template(row['messages'], tokenize=False, enable_thinking=False)
        if len(tokenizer(row['text'])['input_ids']) <= CFG['max_seq']:   # 넘치면 응답이 잘려 학습을 망친다
            kept.append(row)
    return kept


# ── 1) 설정: 기본값 위에 설정 파일 값을 덮는다. 실험 id 는 설정 파일 이름(확장자 제외)이다 ──
CFG = dict(DEFAULTS, **json.loads(Path(sys.argv[1]).read_text(encoding='utf-8')))
CFG['id'] = Path(sys.argv[1]).stem
OUT = HERE / 'experiments' / CFG['id']
OUT.mkdir(parents=True, exist_ok=True)
(OUT / 'config.json').write_text(json.dumps(CFG, ensure_ascii=False, indent=1), encoding='utf-8')

# ── 2) 모델: bf16 원본을 그대로 올린다(QLoRA 4bit 는 쓰지 않는다, README §3.1). LoRA 행렬만 학습 대상이다 ──
model, tokenizer = FastLanguageModel.from_pretrained(BASE, max_seq_length=CFG['max_seq'], load_in_4bit=False,
                                                     dtype=torch.bfloat16)
tokenizer = getattr(tokenizer, 'tokenizer', tokenizer)   # 멀티모달 processor 면 텍스트 tokenizer 만 쓴다
model = FastLanguageModel.get_peft_model(
    model, r=CFG['r'], lora_alpha=CFG['alpha'], lora_dropout=CFG['dropout'], target_modules=CFG['targets'],
    use_rslora=CFG['rslora'], use_gradient_checkpointing='unsloth', random_state=CFG['seed'])
# ── 3) 데이터: train 은 실험 변수(과목 제외·부정형 오버샘플)를 적용하고, val 은 언제나 전체를 쓴다 ──
train_rows = load('train.jsonl', tokenizer, CFG['train_limit'], CFG['seed'])
if CFG['exclude_subject']:
    train_rows = [r for r in train_rows if r['meta']['subject'] != CFG['exclude_subject']]
if CFG['neg_oversample'] > 1:
    # 정답 JSON 글에서 '옳지 않은 것' 문항을 찾는다. prepare_data.py 가 json.dumps 기본 구분자(': ')로 썼으므로 이 글로 맞는다
    negative = [r for r in train_rows if '"kind": "incorrect"' in r['messages'][2]['content']]
    train_rows += negative * (CFG['neg_oversample'] - 1)
    random.Random(CFG['seed']).shuffle(train_rows)
val_rows = load('val.jsonl', tokenizer)
print('ROWS train', len(train_rows), 'val', len(val_rows), flush=True)

@torch.no_grad()
def token_accuracy(dataset):
    """응답 토큰(label ≠ -100)에서 teacher forcing 다음 토큰 argmax 가 정답과 같은 비율.
    왜 직접 재나: Unsloth 는 학습 중 로짓을 만들지 않아(손실을 바로 계산) TRL mean_token_accuracy 가 비어 있다.

    호출: AccuracyCallback.on_evaluate(검증 손실을 잴 때마다), 학습 뒤 최종·그룹별 정확도, metrics.json 의 train 정확도
    입력: dataset - train_on_responses_only 를 거친 Dataset(행마다 input_ids·labels)
    출력: 0~1 실수. 행을 하나씩(배치 1) GPU 로 돌린다.
    계산: 위치 t 의 로짓은 t+1 번째 토큰을 맞힌다. 그래서 로짓은 마지막 하나를 버리고([:-1]) label 은 첫 하나를 버려([1:]) 맞춘다.
    부작용: 잠시 eval 모드로 바꿨다가 학습 중이었으면 train 모드로 되돌린다.
    """
    was_training = model.training
    model.eval()
    hit = total = 0
    for row in dataset:
        ids = torch.tensor([row['input_ids']], device='cuda')
        labels = torch.tensor(row['labels'][1:], device='cuda')
        logits = model(input_ids=ids).logits[0, :-1]
        mask = labels != -100
        hit += (logits.argmax(-1)[mask] == labels[mask]).sum().item()
        total += mask.sum().item()
    if was_training:
        model.train()
    return hit / total


class AccuracyCallback(transformers.TrainerCallback):
    """검증 손실을 잴 때마다 val 전체와 train 표본(같은 수)의 토큰 정확도를 log_history 에 더한다(곡선용).

    plots.py 의 오른쪽 그래프(score)와 ALL_eval_curves 가 이 기록을 읽는다. 기록에는 epoch 이 없고 step 만 있다.
    주의: 모듈 전역 trainer·TRAIN_PROBE 를 읽는다(둘 다 콜백을 붙이기 전에 만들어진다).
    """

    def on_evaluate(self, args, state, control, metrics=None, **kwargs):
        if metrics and 'eval_loss' in metrics:
            state.log_history.append(dict(step=state.global_step, eval_token_accuracy=token_accuracy(trainer.eval_dataset),
                                          train_token_accuracy=token_accuracy(TRAIN_PROBE)))


# ── 4) 옵티마이저와 Trainer. (None, None) 이면 Trainer 기본 AdamW·스케줄러를 쓴다 ──
optimizers = (None, None)
if CFG['loraplus_ratio']:
    # LoRA+: B 행렬에만 학습률을 loraplus_ratio 배로 준다. 스케줄러는 Trainer 기본(lr_scheduler_type)을 그대로 쓴다
    from peft.optimizers import create_loraplus_optimizer
    optimizers = (create_loraplus_optimizer(model=model, optimizer_cls=torch.optim.AdamW, lr=CFG['lr'],
                                            loraplus_lr_ratio=CFG['loraplus_ratio'],
                                            weight_decay=CFG['weight_decay']), None)
trainer = SFTTrainer(
    model=model, tokenizer=tokenizer, optimizers=optimizers,
    train_dataset=Dataset.from_list([dict(text=r['text']) for r in train_rows]),
    eval_dataset=Dataset.from_list([dict(text=r['text']) for r in val_rows]),
    args=SFTConfig(
        dataset_text_field='text', max_seq_length=CFG['max_seq'], output_dir=str(OUT / 'checkpoints'),
        per_device_train_batch_size=CFG['batch'], gradient_accumulation_steps=CFG['grad_accum'],
        per_device_eval_batch_size=4, learning_rate=CFG['lr'], lr_scheduler_type=CFG['scheduler'],
        warmup_ratio=CFG['warmup'], weight_decay=CFG['weight_decay'], num_train_epochs=CFG['epochs'],
        neftune_noise_alpha=CFG['neftune'], bf16=True, logging_steps=1, seed=CFG['seed'], report_to='none',
        eval_strategy='steps', eval_steps=CFG['eval_every'], save_strategy='steps', save_steps=CFG['eval_every'],
        save_total_limit=2, load_best_model_at_end=True, metric_for_best_model='eval_loss', greater_is_better=False))
# Qwen 채팅 템플릿(ChatML)의 user·assistant 시작 표시로 구간을 나눠, assistant 응답 토큰 밖은 모두 label -100 으로 가린다
trainer = train_on_responses_only(trainer, instruction_part='<|im_start|>user\n', response_part='<|im_start|>assistant\n')
# 마스크가 하나도 없거나(프롬프트까지 학습) 전부(학습할 토큰 없음)면 표시 글이 템플릿과 안 맞는 것이다. 학습 전에 멈춘다
masked = sum(label == -100 for label in trainer.eval_dataset[0]['labels'])
assert 0 < masked < len(trainer.eval_dataset[0]['labels']), 'eval 데이터에 응답 전용 마스크가 적용되지 않았다'
# train 정확도 표본: val 과 같은 행 수(225)를 고정 시드로 뽑는다. 두 곡선을 같은 크기의 표본으로 비교하기 위해서다
TRAIN_PROBE = trainer.train_dataset.shuffle(seed=0).select(range(min(len(val_rows), len(trainer.train_dataset))))
trainer.add_callback(AccuracyCallback())

# ── 5) 학습과 최종 평가 ──
began = time.time()
if CFG['train']:
    trainer.train()
seconds = time.time() - began
trainer.remove_callback(AccuracyCallback)   # 아래 최종·그룹별 평가가 곡선 기록에 섞이지 않게 뗀다
final = trainer.evaluate()   # load_best_model_at_end 로 최적(검증 손실 최저) 체크포인트 기준
final_accuracy = token_accuracy(trainer.eval_dataset)
# 과목(국어·수학·사회·과학)·학교급(초등·중등)별 검증 손실과 토큰 정확도. 주제·수준이 바뀌어도 고르게 낮은지 본다
# eval_dataset 은 val_rows 와 같은 순서라 val_rows 의 위치로 부분집합을 고를 수 있다
groups = {}
for key in ('subject', 'school'):
    for name in sorted({r['meta'][key] for r in val_rows}):
        index = [i for i, r in enumerate(val_rows) if r['meta'][key] == name]
        subset = trainer.eval_dataset.select(index)
        result = trainer.evaluate(eval_dataset=subset, metric_key_prefix='group')
        groups[f'{key}:{name}'] = dict(n=len(index), loss=result['group_loss'], token_accuracy=token_accuracy(subset))
(OUT / 'log_history.json').write_text(json.dumps(trainer.state.log_history, indent=1), encoding='utf-8')

# ── 6) 저장: PEFT 어댑터(adapter/)와 앱 llama-server 용 f16 GGUF. --base 는 어댑터가 붙을 원본 모델 설정을 읽는 데 쓴다 ──
if CFG['train']:
    model.save_pretrained(OUT / 'adapter')
    tokenizer.save_pretrained(OUT / 'adapter')
    subprocess.run([sys.executable, str(LLAMA / 'convert_lora_to_gguf.py'), str(OUT / 'adapter'), '--base', BASE,
                    '--outtype', 'f16', '--outfile', str(OUT / f"{CFG['id']}.gguf")], check=True)
shutil.rmtree(OUT / 'checkpoints', ignore_errors=True)   # 서버 디스크 절약. 최적 가중치는 adapter/ 에 있다

# ── 7) metrics.json: plots.py(결과표·보고서)와 analyze.py(eval_loss 동점 판정)가 읽는다. 마지막 줄 METRICS 는 run.log 용 ──
metrics = dict(
    id=CFG['id'], n_train=len(train_rows), n_val=len(val_rows), train_seconds=round(seconds, 1),
    peak_vram_gb=round(torch.cuda.max_memory_allocated() / 2 ** 30, 2),
    best_step=trainer.state.best_global_step if CFG['train'] else 0, total_steps=trainer.state.global_step,
    eval_loss=final['eval_loss'], eval_token_accuracy=final_accuracy,
    train_token_accuracy=token_accuracy(TRAIN_PROBE), groups=groups,
    versions=dict(torch=torch.__version__, transformers=transformers.__version__, trl=trl.__version__,
                  peft=peft.__version__, datasets=datasets.__version__, unsloth=unsloth.__version__,
                  gpu=torch.cuda.get_device_name(0)))
(OUT / 'metrics.json').write_text(json.dumps(metrics, ensure_ascii=False, indent=1), encoding='utf-8')
print('METRICS', json.dumps(metrics, ensure_ascii=False), flush=True)
