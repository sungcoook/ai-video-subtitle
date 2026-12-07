# 문제 생성 LoRA 파인튜닝 실험

방울스튜디오의 문제 생성(목차마다 상·중·하 3문항, ENGINEERING 7.3)용 LoRA 어댑터를 학습한다. 실험마다 원래 모델(파인튜닝 전)과 같은 지표로 비교한다.

- 실험 결과표: [RESULTS.md](RESULTS.md). 실험마다 자동으로 갱신된다.
- 실험별 보고서: `experiments/<실험 id>/report.md`
- 상위 계획: [docs/QUESTION_LORA_TRAINING.md](../docs/QUESTION_LORA_TRAINING.md)

이 폴더는 GPU 서버(`/workspace/finetuning`)와 이 PC(`C:\윈도우방울자막\finetuning`)에 같은 구조로 있다. 실험이 하나 끝날 때마다 결과와 어댑터를 이 PC로 내려받는다(§5).

## 1. 목표와 판정

- **목표:** 어떤 주제·수준의 강의 자막이 와도 형식이 맞고, AIHub 문항처럼 출제되는 어댑터를 만든다. 원래 모델보다 검증 손실이 낮고 생성 지표가 높아야 한다.
- **비교 기준:** `E000`은 학습하지 않은 원래 Qwen3.5-4B다. 모든 실험은 같은 검증셋과 같은 생성 조건으로 E000과 비교한다.
- **최종 선택 규칙(`scripts/analyze.py`):**
  1. 후보 조건을 모두 충족한 설정만 본다.
     - E000 대비 `val_score` 차이의 95% 신뢰구간 하한이 0보다 크다.
     - `ood_score`가 E000 이상이다. 낮으면 일반화가 나빠졌다는 뜻이다.
     - 앱처럼 다시 만든 뒤에도 ood 목차의 질문 중복 비율이 5% 이하다(`DUP_LIMIT`).
  2. 후보 중 `val_score`가 가장 높은 설정을 고르고, 차이가 0.01 이내면 `eval_loss`가 낮은 쪽을 고른다.
  3. 시드 반복이 3회 미만이면 확정하지 않는다.
  - **중복 조건을 넣은 이유(2026-11-17 사용자 결정):**
    - 실측([realtest/E001](realtest/E001/JUDGEMENT.md))에서 어댑터는 같은 목차 안의 질문을 되풀이했다.
    - 그런데 ood_score에서는 금지어 감소에 이 악화가 가려졌다.
    - 원래 모델의 중복은 0%다. 상한 5%는 97목차 중 4~5개다.
- **채택(2026-11-17 사용자 지시): `E010-r8-lr2e-4-ep2`**
  - 사용자 지시로 실험을 E011에서 멈추고, 그때까지 끝난 E000~E011 가운데 규칙상 1위를 채택했다. E012는 생성 평가 도중 멈춰 `FAILED`로 남겼다. E013~E018은 돌리지 않았다.
  - **근거:** 후보 조건을 모두 충족한 11개 중 val 점수가 가장 높다.
    - val 0.5725, Δval +0.180 [95% CI +0.151, +0.210], 나아짐 165 / 나빠짐 52
    - ood 0.936(1위 E008 0.943과 0.007 차이)
    - 다시 만든 뒤 ood 중복 0%
    - 원래 모델 대체율이 val 46%, ood 24%로 가장 낮은 축이다.
  - **한계:** 시드 반복을 하지 않아 규칙 3을 채우지 못했다. 2위 E008과의 val 차이(0.011)는 시드 운 범위일 수 있다. 채택 어댑터로 앱 실측(§7)도 아직 하지 않았다.
  - 어댑터 SHA256은 `624815d4…9c19a12`(21,251,744 bytes)다.

## 2. 데이터 (`scripts/prepare_data.py`, `data/`는 Git 제외)

| 셋 | 출처 | 행 | 정답 | 쓰임 |
|---|---|---|---|---|
| train | AIHub「영상 교육자료 기반 문제 생성 데이터」 Training 라벨 | 1,837 (학습 시 2048 토큰 초과를 빼고 1,824) | 있음 | 학습 |
| val | 같은 데이터 Validation 라벨 | 230 (국어 51·수학 68·사회 44·과학 67 / 초등 149·중등 81) | 있음 | 검증 손실·토큰 정확도·생성 채점 |
| ood | 앱 DB의 실제 강의 영상 목차(영상 10개) | 97 | 없음 | 일반화(AIHub와 주제·수준·말투가 다름) |

- **한 행의 구성:** 영상 하나 또는 목차 하나가 한 행이다. 앱이 실제로 보내는 요청과 **글자 하나까지 같은** system/user 메시지를 쓴다(`question_generation.SYSTEM_PROMPT`·`INSTRUCTION`). 자막은 `[n] 문장` 줄로 넣는다.
- **정답:** 앱 응답 스키마의 JSON이다. 형식은 `{high, mid, low: {question, choices[2~5], answer, kind, evidence_start, evidence_end}}`다.
- **분할:** 영상 단위다. 파일 하나가 영상 하나이며 id 중복이 없다. Validation은 학습에 쓰지 않는다.
- **정제(제외 수는 `data/stats.json`):**
  - 상·중·하가 정확히 하나씩 있어야 한다(690건 제외).
  - 정답 번호가 보기 안에 있어야 한다(143건 제외).
  - `fib_info`와 문제 문장의 부정어가 서로 맞아야 한다(312건 제외).
  - "텍스트"·"다음과 같습니다" 같은 생성 문구나 앱 금지어가 없어야 한다(117건 제외).
  - 보기가 중복되거나 비어 있으면 안 된다(18건 제외).
  - 근거 시간에 겹치는 자막 줄이 있어야 한다(2건 제외).
- **근거 처리:** 근거 줄은 AIHub의 `question_script`(LLM이 다시 쓴 글)를 쓰지 않는다. 문항 시간과 겹치는 `audio_script` 줄 번호로 계산한다.
- **보기 수:** AIHub처럼 2~5개다. 하는 대부분 2지, 중은 3~4지, 상은 대부분 5지다.

## 3. 방법

### 3.1 모델과 기법
| 항목 | 값 | 이유 |
|---|---|---|
| 기반 모델 | `Qwen/Qwen3.5-4B` bf16 (앱 GGUF Q4_K_M의 원본) | 다른 체크포인트에 학습한 어댑터는 앱 모델에 맞지 않는다 |
| 기법 | **LoRA**(PEFT, Unsloth). 원본 가중치는 얼리고 저랭크 행렬 A·B만 학습한다. 출력은 W + (alpha/r)·BA | 원본 모델을 그대로 두고 문제 요청에서만 어댑터를 켤 수 있다(앱 llama-server 요청별 `lora`, 확인됨) |
| QLoRA | 쓰지 않는다 | Qwen3.5는 4bit 학습 오차가 크다(Unsloth 문서) |
| 대상 층 | q,k,v,o(어텐션) + gate,up,down(MLP) | 선형 어텐션 층을 제외해 GGUF 변환 위험을 줄인다 |
| 응답만 학습 | `train_on_responses_only`. system·user 토큰의 label을 -100으로 가린다 | 자막 원문을 외우지 않고 출제만 배우게 한다 |
| 채팅 템플릿 | `apply_chat_template(enable_thinking=False)` | 앱이 non-thinking으로 실행하기 때문이다 |
| 옵티마이저 | AdamW(Trainer 기본), bf16 혼합정밀, gradient checkpointing(unsloth) | RTX 4080 16GB에 맞춘다(최대 VRAM 약 9GB) |
| 배치 | 1 × gradient accumulation 8 = 실효 8 | |
| 스케줄 | cosine, warmup 5% | |
| 체크포인트 선택 | `eval_every` step마다 검증 손실을 재서 **검증 손실이 가장 낮은 체크포인트**를 최종 어댑터로 쓴다(`load_best_model_at_end`) | 과적합 구간을 피한다 |
| 실험 변수 | 학습률, epoch, rank·alpha, LoRA dropout·weight decay(정규화), NEFTune(임베딩 노이즈로 일반화), 데이터 양 | |

### 3.2 손실 함수
- **Causal LM cross-entropy**를 쓴다. 각 위치에서 다음 토큰 분포와 정답 토큰의 음의 로그우도를 구하고, **assistant 응답 토큰에만** 평균한다. `L = −(1/|R|) Σ_{t∈R} log p(y_t | y_<t, 프롬프트)`이고, R은 응답 토큰 집합이다.
- **train loss:** 학습 step마다 기록한다. 실효 배치 8의 평균이다.
- **validation loss:** `eval_every` step마다 val 230건 중 2048 토큰 이하인 225건(metrics.json `n_val`)에서 같은 식으로 잰다.

### 3.3 지표
| 지표 | 무엇을 재는가 | 좋은 방향 |
|---|---|---|
| `eval_loss` | 위 cross-entropy(val) | ↓ |
| `eval_token_accuracy` (그래프의 val score) / `train_token_accuracy` (train score) | 응답 토큰에서 teacher forcing 다음 토큰 argmax가 정답과 같은 비율. 검증 손실을 잴 때마다 val 전체와 train 표본 225행에서 같은 방식으로 직접 잰다. Unsloth는 학습 중 로짓을 만들지 않아 TRL `mean_token_accuracy`가 비어 있기 때문이다 | ↑ |
| 그룹별 loss | 과목(국어·수학·사회·과학)·학교급(초등·중등)별 val loss. 주제·수준이 바뀌어도 고르게 낮은지 본다 | ↓, 그룹 간 차이가 작을수록 좋다 |
| 생성 지표 | 아래 §3.4 | |

### 3.4 생성 평가 (`scripts/eval_generate.py`)
- **조건:** 앱과 같다.
  - llama.cpp **b11789** `llama-server`, 앱과 같은 `Qwen3.5-4B-Q4_K_M.gguf`(SHA256 `00fe7986…`)
  - 어댑터는 f16 GGUF로 요청마다 켠다(`lora:[{id:0,scale:1}]`).
  - 앱 응답 JSON 스키마로 출력을 강제한다.
  - 앱 샘플링: temperature .2, top_p .8, presence .2, top_k 20, seed 42, 최대 1500 토큰.
  - 서버는 GPU로 돌리지만 가중치와 문법 제약이 같아 출력 분포는 같다고 본다. 시간만 다르다.
- **val 채점(정답 비교):**
  - `format_ok`: 앱 형식 검사 통과율
  - `choice_match`: 난이도별 보기 수가 정답과 같은 비율
  - `kind_acc`: 유형(옳은 것 / 옳지 않은 것 고르기)이 정답과 같은 비율
  - `evidence_iou`: 근거 줄 구간과 정답 구간의 IoU
  - `val_score = format_ok × mean(choice_match, kind_acc, evidence_iou)`
- **ood 채점(정답 없이 결함만 센다):**
  - `kind_consistency`: 유형과 문제 문장의 부정어가 맞는 비율
  - `banned_rate`: 앱 금지어("영상에서"·"강사가" 등)가 든 비율
  - `line_ref_rate`: 문제·보기가 "[6]"이나 "자막"을 가리키는 비율. 학습자에게 쓸모없는 문항이다.
  - `dup_rate`: 같은 목차 안에 거의 같은 질문(difflib ≥ 0.8)이나 같은 정답 보기 글이 있는 목차 비율. 앱 `duplicate_question`과 같은 규칙이다.
    - 앱처럼 다시 만든 뒤의 최종 결과로 잰다: 시드 42 → 중복·형식 오류면 43 → 어댑터가 있고 그래도 중복이면 어댑터를 끄고 44.
    - 시드 순서는 앱과 같지만, 다시 만드는 사유는 형식 오류·중복뿐이다. 앱의 다른 사유(정답 불일치·부정형 등)로는 다시 만들지 않는다.
    - 다시 만들기 전 첫 응답의 비율은 `first_dup_rate`(모델 자체의 중복 경향)다.
    - 원래 모델로 대신 만든 비율은 `fallback_rate`다.
    - E000~E009는 이 규칙 전에 첫 응답만으로 쟀고, 2026-11-17에 `reeval.sh`로 다시 쟀다(`gen_metrics.json`의 `retry_version`).
    - **관측(재평가, E001~E010):**
      - 첫 응답 중복: val 60~71%, ood 21~48%. E000은 val 2.2%, ood 1.1%다.
      - 다시 만든 뒤 중복: ood 0~4.1%. 모든 실험이 5% 기준을 통과한다.
      - 원래 모델 대체: val 46~63%, ood 20~36%. val 목차의 절반 안팎은 어댑터가 아니라 원래 모델의 문항이다.
      - 그래서 재평가 val 점수(0.52~0.57)는 첫 응답만 잰 이전 값(0.64~0.71)보다 낮다. 이 값은 "어댑터 + 원래 모델 대체"를 합친 앱 결과를 잰다. 어댑터 혼자의 품질이 아니다.
  - `ood_score = format_ok × (1 − 결함 평균)`
- **한계:**
  - 정답 비교는 AIHub 라벨이 기준이다. AIHub 라벨도 LLM이 만든 것이라 "AIHub와 닮은 정도"를 재는 것이지 사실 정확성을 재는 것이 아니다.
  - 정답이 실제로 맞는지는 이 지표로 보지 않는다. 사람이나 앱의 다시 풀기 검증으로 따로 본다.

### 3.5 통계 비교와 선택 근거 (`scripts/analyze.py` → [ANALYSIS.md](ANALYSIS.md), `plots/ALL_ci.png`)

**짝지은 비교**
- 같은 검증 행(목차)마다 E000과 실험의 점수 차이를 구한다.
- val 행 점수는 그 행 상·중·하의 (choice_match + kind 일치 + evidence IoU)/3을 평균한 값이다. 형식 실패면 0이다.
- ood 행 점수는 1 − 결함 비율이다.
- 행을 고정하고 비교하므로, 목차마다 다른 난이도에서 오는 분산이 빠진다.

**검정 방법**
- **부트스트랩 95% 신뢰구간:** 행을 복원 추출해 평균 차이를 2,000번 다시 구한다(percentile 방식, Efron & Tibshirani 1993). 구간이 0을 포함하지 않으면 우연이 아닌 차이로 본다.
- **부호 검정:** 나아진 행 수와 나빠진 행 수를 양측 이항검정한다. 분포 가정이 없어 부트스트랩을 교차 확인하는 용도로 쓴다.
- **시드 반복:** 같은 설정을 시드만 바꿔 3회 돌리고 평균 ± 표준편차를 낸다. 설정 파일에서 `group`으로 묶는다. 한 번의 좋은 결과가 시드 운일 수 있기 때문이다(Bouthillier et al. 2021).

**최종 선택 규칙(코드로 고정)**
1. Δval 95% CI 하한이 0보다 크고, ood 점수가 E000 이상이고, 다시 만든 뒤 ood 중복이 5% 이하(`DUP_LIMIT`)인 그룹만 후보로 둔다.
2. 후보 가운데 val 점수 평균이 가장 높은 그룹을 고른다.
3. 0.01 이내면 동점으로 보고, eval_loss가 낮은 쪽을 고른다.
4. 시드 반복이 3회 미만이면 확정하지 않는다.

**실측(§7)**
- 위 지표는 앱 실측 결과와 함께 판단한다.
- 지표가 좋아도 실측에서 문제가 보이면 채택하지 않는다.

### 3.6 적용한 방법과 근거 문헌
| 방법 | 실험 | 근거 |
|---|---|---|
| LoRA | 전체 | Hu et al., *LoRA: Low-Rank Adaptation of Large Language Models*, ICLR 2022 |
| 응답 토큰만 손실(instruction masking) | 전체 | Ouyang et al., *Training language models to follow instructions with human feedback*(InstructGPT), 2022. SFT 관행이다 |
| rank·alpha 탐색 | E004, E009, E010, E011 | Hu et al. 2022의 rank 실험. Biderman et al., *LoRA Learns Less and Forgets Less*, TMLR 2024(rank·학습률 민감도) |
| rsLoRA(스케일 alpha/√r) | E012 | Kalajdzievski, *A Rank Stabilization Scaling Factor for Fine-Tuning with LoRA*, 2023 |
| LoRA+(B 행렬 학습률 ↑) | E013 | Hayou, Ghosh & Yu, *LoRA+: Efficient Low Rank Adaptation of Large Models*, ICML 2024 |
| NEFTune(임베딩 잡음) | E006 | Jain et al., *NEFTune: Noisy Embeddings Improve Instruction Finetuning*, ICLR 2024 |
| 어텐션만 vs 어텐션+MLP | E014 | Hu et al. 2022(어텐션만). Dettmers et al., *QLoRA*, NeurIPS 2023(모든 선형층이 낫다는 보고) |
| 정규화(dropout·weight decay) | E005 | Srivastava et al. 2014(dropout), Loshchilov & Hutter, *Decoupled Weight Decay*(AdamW), ICLR 2019 |
| 학습률·epoch 탐색, 검증 손실 조기 선택 | E002, E003, E007, E008 | Prechelt, *Early Stopping — But When?*, 1998 |
| 데이터 양 학습 곡선 | E015, E016 | Kaplan et al., *Scaling Laws for Neural Language Models*, 2020(데이터 양-손실 관계) |
| 과목 제외 일반화 | E017 | 영역 밖(out-of-domain) 평가. Gururangan et al., *Don't Stop Pretraining*, ACL 2020(도메인 차이 영향) |
| 유형 불균형 보정(오버샘플링) | E018 | 클래스 불균형 오버샘플링 관행(Buda et al. 2018) |
| 쓰지 않은 것: DoRA | — | Liu et al., *DoRA*, ICML 2024. magnitude 벡터가 있어 llama.cpp b11789 LoRA GGUF로 앱에 올릴 수 없다 |
| 쓰지 않은 것: QLoRA | — | Qwen3.5는 4bit 학습 오차가 크다(Unsloth 문서). 학습 정밀도는 bf16이다 |
| 쓰지 않은 것: PiSSA 초기화 | — | Meng et al. 2024. 원본 가중치를 바꿔 앱의 원래 GGUF와 함께 쓸 수 없다 |

## 4. 이름 규칙

| 대상 | 규칙 | 예 |
|---|---|---|
| 실험 id | `E<3자리 번호>-<핵심 변수>`. 번호는 실행 순서이고 다시 쓰지 않는다. 변수 표기는 `r<rank>-lr<학습률>-ep<epoch>[-추가]` | `E004-r32-lr2e-4-ep2` |
| 설정 파일 | `configs/<실험 id>.json`. 기본값과 다른 키만 적는다(기본값은 `scripts/train.py` DEFAULTS) | `configs/E003-r16-lr1e-4-ep2.json` |
| 결과 폴더 | `experiments/<실험 id>/` | |
| 실험별 그래프 | `experiments/<id>/plots/<번호>_<지표>.png`. **x축은 epoch**이다. `curves`는 발표용 한 장이다(왼쪽 train·val loss, 오른쪽 train·val score). 개별 그림은 `loss`, `token_acc`, `lr`, `group_loss`다. 모든 그림에 E000 기준선(회색 점선)과 선택된 체크포인트(녹색 점선)를 표시한다 | `E002_curves.png` |
| 비교 그래프(모든 실험을 한 장에) | `plots/ALL_<지표>.png`. 실험이 끝날 때마다 다시 그린다. `eval_curves`(실험별 val loss·val score 곡선), `gen_metrics`(생성 지표 막대), `loss_vs_score`(val loss 대 생성 점수 산점도), `ci`(E000 대비 개선과 95% 신뢰구간) | `ALL_eval_curves.png` |
| 어댑터 | `experiments/<id>/<id>.gguf`(앱용)와 `adapter/`(PEFT). Git 제외 | `E002-r16-lr2e-4-ep3.gguf` |

결과 폴더 내용:
- Git 포함: `config.json`, `metrics.json`(손실·정확도·그룹별), `gen_metrics.json`(생성 지표), `log_history.json`(step별 기록), `report.md`, `plots/`, `run.log`
- Git 제외: `samples/`(생성 문항 원문), `adapter/`, `*.gguf`

## 5. 실행

```bash
# 1) 이 PC: 데이터 만들기(AIHub 라벨 압축해제 폴더)
bangul-subtitle-windows/.venv/Scripts/python.exe -I finetuning/scripts/prepare_data.py "<압축해제 폴더>"
# 2) 이 PC → 서버: 스크립트·설정·데이터 올리기
bash finetuning/scripts/sync.sh push
# 3) 서버: 큐 시작(한 번). configs/ 에 새 설정을 올리면 다음 차례에 잡힌다
tmux new -d -s queue "bash /workspace/finetuning/scripts/queue.sh"
# 4) 서버 → 이 PC: 결과 내려받기(끝난 실험은 다시 받지 않음)
bash finetuning/scripts/sync.sh pull
```

- **서버 준비(1회):**
  - Unsloth 설치
  - 원본 가중치 `/workspace/q/Qwen3.5-4B`
  - llama.cpp b11789 소스와 CUDA 빌드 `build-cuda/bin/llama-server`(`-DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=89`)
  - 앱 GGUF `/workspace/q/gguf/`
  - `matplotlib`, `fonts-nanum`
- **실험 한 개의 순서:** `train.py`(학습·손실 평가·어댑터·GGUF) → `eval_generate.py`(생성 평가) → `DONE` 표시 → `plots.py`(그래프·보고서·결과표) → `analyze.py`(통계 비교, ANALYSIS.md)(`scripts/queue.sh` 순서). 실패하면 `FAILED`와 `run.log`가 남는다.
- **다시 재기(`reeval.sh`, 서버 tmux `reeval`):**
  - 평가 규칙이 바뀌면(`eval_generate.RETRY_VERSION`) 끝난 실험의 생성 평가만 다시 잰다. 학습은 다시 하지 않는다.
  - GPU를 학습과 나눠 쓸 수 없다. 그래서 시작 전 아직 시작하지 않은 설정을 `configs/hold/`로 옮겨 큐를 비운다. 지금 실험이 끝나면 다시 재고, 설정을 되돌린다.
  - 도는 동안 `sync.sh push`를 하면 옮겨 둔 설정이 되살아나므로 하지 않는다.
- **인스턴스를 바꿀 때:** `FT_HOST`·`FT_PORT` 환경 변수만 바꾸면 된다.

## 6. 앱 연결 (구현)
- **배포(Git, 2026-11-17 사용자 결정):**
  - 채택한 어댑터 E010(SHA256 `624815d4…9c19a12`, 21MB)을 `bangul-subtitle-windows/models/text-analysis/question-lora.gguf`로 **Git에 넣는다**. `git pull`만 하면 문제 생성에 쓰인다.
  - `.gitignore`와 AGENTS.md에서 이 파일 하나만 예외다. 원래 모델 GGUF와 Whisper 가중치는 계속 Git에서 제외한다.
  - **고른 이유:** 파일이 작아 GitHub 파일 한도(100MB) 안에 든다. 다른 PC에 토큰이 필요 없다. 코드와 어댑터 버전이 한 커밋에 묶인다. 폐쇄망 Rocky에도 저장소째 들어간다.
  - **대안과 기각 이유:** HF 비공개 저장소는 PC마다 토큰이 필요하다. 공개 호스팅은 AIHub 학습 가중치를 공개하게 된다.
  - **한계:**
    - 어댑터를 바꿀 때마다 Git 기록에 약 21MB가 영구히 쌓인다.
    - 저장소는 비공개로 보인다(비로그인 API 조회 404). 공개로 바꾸면 어댑터도 공개되므로 그 전에 AIHub 약관을 확인해야 한다.
    - 무결성은 Git 해시에 맡기고, 앱이 따로 SHA를 검사하지 않는다.
  - **교체 방법:** 새 어댑터 파일로 덮어쓰고 이 절과 §1 채택 기록을 같은 커밋에서 고친다.
  - **이전 시험본:** 1차 시험본(E001 설정, SHA `89eac0a7…`)은 이 PC에만 `question-lora.q1-trial.gguf`로 남겼고 Git 제외다.
  - **로드 확인:** llama-server b11789(앱 `tools/llama`)가 `--lora-init-without-apply`로 이 파일을 읽고 생성하는 것을 2026-11-17에 확인했다.
- **켜고 끄기:**
  - 환경 변수 `SUBTITLE_QUESTION_LORA=off`면 끈다. 다른 경로를 주면 그 파일을 쓴다(`analysis_model.question_lora_path`).
  - llama-server를 `--lora … --lora-init-without-apply`로 띄우고, **문제 생성 요청에서만** `lora:[{id:0,scale:1}]`로 켠다.
  - 그 밖의 요청에는 `scale:0`을 **명시**한다. b11789는 필드가 없는 요청에 어댑터를 적용하기 때문이다(실측으로 확인. 첫 실측에서 목차가 깨진 원인이었다).
  - 제목·요약과 문제 다시 풀기 검증은 원래 모델 그대로다.
- **중복 대체:**
  - 어댑터로 만든 목차가 다시 만든 뒤에도 같은 질문을 되풀이하거나(`duplicate_question`) 부정형 질문이 남으면(`negative_question`, 2026-11-17), 그 목차만 어댑터를 끄고 원래 모델로 한 번 더 만든다(`question_generation.FALLBACK_REASONS`).
  - 그 결과에 그 사유가 없으면 그것을 쓴다.
  - 진단의 `fallback_chapters`에 남는다. 그런 목차는 목차당 생성이 1회 늘어난다.
- **지문:** 문제 결과 지문에 어댑터 SHA256을 넣는다. 어댑터가 바뀌면 문제를 다시 만든다.

## 7. 실측 (앱에 실제 영상을 넣어 생성된 문제를 전부 읽는다)
- **목적:** 지표가 놓치는 문제를 찾는다. 예를 들면 사실 오류, 보기 품질, 정답이 실제로 맞는지 같은 것이다.
- **절차:**
  1. 기존 작업과 섞이지 않게 별도 작업 폴더로 앱을 하나 더 띄운다(`SUBTITLE_WORKSPACE_ROOT=workspace/lora-run`, 포트 8010, CPU).
  2. 실제 강의(KOCW 마케팅 25분·서양철학 31분)를 생성 범위 `문제 생성`으로 처음부터 처리한다.
  3. 같은 자막·목차로 어댑터를 끈 문제도 만든다.
  4. 두 결과를 문항마다 읽고 판정한다. 판정 항목은 정답이 자막으로 맞는지, 보기가 그럴듯한지, 질문이 자막만으로 풀리는지, 금지어·줄 번호 참조가 있는지다.
- **결과:** `realtest/`에 실험 id별로 기록한다.

## 8. 실험 기록
- 2026-11-16 1차 시험 학습(이 폴더 전): `lora-q1`. 설정은 E001과 같다. 학습만 하고 검증 손실은 재지 않았다. 앱 llama-server에서 요청별 켬·끔이 되는 것은 확인했다(켬≠끔, 끔 두 번은 같음). QUESTION_LORA_TRAINING §5.3에 기록했다.
- E000부터는 [RESULTS.md](RESULTS.md)에 기록한다.
- 2026-11-17 실측 1회(E001 어댑터, KOCW 2편 13목차 39문항): [realtest/E001/JUDGEMENT.md](realtest/E001/JUDGEMENT.md).
  - 줄 번호·금지 표현은 사라졌다.
  - 대신 같은 목차 안의 질문 중복이 0개에서 13개로, 정답 여러 개 의심이 4개에서 9개로 늘었다.
  - 사람 판정으로 쓸 만한 문항은 원래 모델 약 28/39, 어댑터 약 21/39다.
  - 오프라인 ood_score는 중복 증가를 금지 표현 감소가 덮어 이 악화를 드러내지 못했다(E001 중복률 34.9%). 최종 선택에는 중복률을 따로 보고, 최종 후보로 실측을 다시 한다.
