"""실험 하나 학습·손실 평가·어댑터 저장·GGUF 변환(GPU 서버에서 queue.sh 가 부른다).

사용: python scripts/train.py configs/E001-xxx.json
설정 키와 기본값은 DEFAULTS. "train": false 면 학습하지 않고(LoRA B=0 이라 원래 모델과 같다) 원래 모델의 손실만 잰다(E000).
출력(experiments/<id>/):
  config.json        실제로 쓴 설정(기본값 포함)
  log_history.json   step 별 train loss·lr·grad_norm·mean_token_accuracy 와 eval_* 기록(Trainer.state.log_history)
  metrics.json       최종(최적 체크포인트) 검증 손실·토큰 정확도, 과목·학교급별 검증 손실, 시간·VRAM·버전
  adapter/, <id>.gguf  PEFT 어댑터와 llama.cpp 용 f16 GGUF(최적 체크포인트)
손실: 다음 토큰 cross-entropy 를 assistant 응답 토큰에만 평균한다(train_on_responses_only 가 프롬프트를 -100 으로 가린다).
토큰 정확도(mean_token_accuracy, TRL): 같은 응답 토큰에서 teacher forcing 다음 토큰 argmax 가 정답과 같은 비율.
"""
import json
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

import unsloth  # noqa: F401  다른 라이브러리보다 먼저 불러야 패치가 적용된다
from unsloth import FastLanguageModel
from unsloth.chat_templates import train_on_responses_only
import datasets
import peft
import torch
import transformers
import trl
from datasets import Dataset
from trl import SFTConfig, SFTTrainer

HERE = Path(__file__).resolve().parents[1]
BASE = '/workspace/q/Qwen3.5-4B'          # 앱 GGUF 를 만든 원본 Qwen/Qwen3.5-4B (bf16)
LLAMA = Path('/workspace/q/llama.cpp')    # b11789, 앱 llama-server 와 같은 버전의 변환기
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
    rows = [json.loads(line) for line in open(HERE / 'data' / name, encoding='utf-8')]
    if limit:
        rows = random.Random(seed).sample(rows, limit)   # 데이터 양 실험용
    kept = []
    for row in rows:
        row['text'] = tokenizer.apply_chat_template(row['messages'], tokenize=False, enable_thinking=False)
        if len(tokenizer(row['text'])['input_ids']) <= CFG['max_seq']:   # 넘치면 응답이 잘려 학습을 망친다
            kept.append(row)
    return kept


CFG = dict(DEFAULTS, **json.loads(Path(sys.argv[1]).read_text(encoding='utf-8')))
CFG['id'] = Path(sys.argv[1]).stem
OUT = HERE / 'experiments' / CFG['id']
OUT.mkdir(parents=True, exist_ok=True)
(OUT / 'config.json').write_text(json.dumps(CFG, ensure_ascii=False, indent=1), encoding='utf-8')

model, tokenizer = FastLanguageModel.from_pretrained(BASE, max_seq_length=CFG['max_seq'], load_in_4bit=False,
                                                     dtype=torch.bfloat16)
tokenizer = getattr(tokenizer, 'tokenizer', tokenizer)   # 멀티모달 processor 면 텍스트 tokenizer 만 쓴다
model = FastLanguageModel.get_peft_model(
    model, r=CFG['r'], lora_alpha=CFG['alpha'], lora_dropout=CFG['dropout'], target_modules=CFG['targets'],
    use_rslora=CFG['rslora'], use_gradient_checkpointing='unsloth', random_state=CFG['seed'])
train_rows = load('train.jsonl', tokenizer, CFG['train_limit'], CFG['seed'])
if CFG['exclude_subject']:
    train_rows = [r for r in train_rows if r['meta']['subject'] != CFG['exclude_subject']]
if CFG['neg_oversample'] > 1:
    negative = [r for r in train_rows if '"kind": "incorrect"' in r['messages'][2]['content']]
    train_rows += negative * (CFG['neg_oversample'] - 1)
    random.Random(CFG['seed']).shuffle(train_rows)
val_rows = load('val.jsonl', tokenizer)
print('ROWS train', len(train_rows), 'val', len(val_rows), flush=True)

@torch.no_grad()
def token_accuracy(dataset):
    """응답 토큰(label ≠ -100)에서 teacher forcing 다음 토큰 argmax 가 정답과 같은 비율.
    왜 직접 재나: Unsloth 는 학습 중 로짓을 만들지 않아(손실을 바로 계산) TRL mean_token_accuracy 가 비어 있다."""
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
    """검증 손실을 잴 때마다 val 전체와 train 표본(같은 수)의 토큰 정확도를 log_history 에 더한다(곡선용)."""

    def on_evaluate(self, args, state, control, metrics=None, **kwargs):
        if metrics and 'eval_loss' in metrics:
            state.log_history.append(dict(step=state.global_step, eval_token_accuracy=token_accuracy(trainer.eval_dataset),
                                          train_token_accuracy=token_accuracy(TRAIN_PROBE)))


optimizers = (None, None)
if CFG['loraplus_ratio']:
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
trainer = train_on_responses_only(trainer, instruction_part='<|im_start|>user\n', response_part='<|im_start|>assistant\n')
masked = sum(label == -100 for label in trainer.eval_dataset[0]['labels'])
assert 0 < masked < len(trainer.eval_dataset[0]['labels']), 'eval 데이터에 응답 전용 마스크가 적용되지 않았다'
TRAIN_PROBE = trainer.train_dataset.shuffle(seed=0).select(range(min(len(val_rows), len(trainer.train_dataset))))
trainer.add_callback(AccuracyCallback())

began = time.time()
if CFG['train']:
    trainer.train()
seconds = time.time() - began
trainer.remove_callback(AccuracyCallback)
final = trainer.evaluate()   # load_best_model_at_end 로 최적(검증 손실 최저) 체크포인트 기준
final_accuracy = token_accuracy(trainer.eval_dataset)
groups = {}
for key in ('subject', 'school'):
    for name in sorted({r['meta'][key] for r in val_rows}):
        index = [i for i, r in enumerate(val_rows) if r['meta'][key] == name]
        subset = trainer.eval_dataset.select(index)
        result = trainer.evaluate(eval_dataset=subset, metric_key_prefix='group')
        groups[f'{key}:{name}'] = dict(n=len(index), loss=result['group_loss'], token_accuracy=token_accuracy(subset))
(OUT / 'log_history.json').write_text(json.dumps(trainer.state.log_history, indent=1), encoding='utf-8')

if CFG['train']:
    model.save_pretrained(OUT / 'adapter')
    tokenizer.save_pretrained(OUT / 'adapter')
    subprocess.run([sys.executable, str(LLAMA / 'convert_lora_to_gguf.py'), str(OUT / 'adapter'), '--base', BASE,
                    '--outtype', 'f16', '--outfile', str(OUT / f"{CFG['id']}.gguf")], check=True)
shutil.rmtree(OUT / 'checkpoints', ignore_errors=True)   # 서버 디스크 절약. 최적 가중치는 adapter/ 에 있다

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
