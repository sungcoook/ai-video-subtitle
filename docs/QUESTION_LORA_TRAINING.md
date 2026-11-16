# 문제 생성 LoRA 어댑터 학습 계획

작성: 2026-10-30 (Asia/Seoul)

이 문서는 모두 **예정**·**제안**이다. 학습, 변환, 앱 연결 모두 아직 실행하지 않았다. 상위 설계는 [QUESTION_GENERATION_DESIGN](QUESTION_GENERATION_DESIGN.md)이다.

## 1. 목표와 전제

- **목표:** 앱의 Qwen3.5-4B 원본 가중치는 그대로 두고, 문제 출제용 LoRA 어댑터만 학습한다. 앱은 문제 요청에서만 어댑터를 켠다.
- **선행 조건:** 파인튜닝 없는 기본 Qwen + 프롬프트 + JSON 스키마로 먼저 구현하고, [§8 평가](QUESTION_GENERATION_DESIGN.md)에서 기준에 못 미칠 때만 이 계획을 실행한다.
- **기준 모델:** 앱의 GGUF(`unsloth/Qwen3.5-4B-GGUF` Q4_K_M, revision `e87f176…`)를 만든 원본 `Qwen/Qwen3.5-4B`에 학습한다. 다른 체크포인트(예: Base 모델, 2B)에 학습한 어댑터는 앱 모델에 맞지 않는다.

## 2. 확인된 사실과 미확인 사항 (관측, 2026-10-30 웹 문서 기준)

| 항목 | 내용 | 출처 |
|---|---|---|
| 구조 | Qwen3.5는 Gated DeltaNet 선형 어텐션과 Full Attention을 섞은 하이브리드 구조다. transformers v5가 필요하다 | Unsloth Qwen3.5 fine-tune 문서 |
| 4B 학습 VRAM | bf16 LoRA 약 10GB | 같은 문서 |
| QLoRA | Qwen3.5는 4bit 양자화 오차가 커서 QLoRA를 권하지 않는다 | 같은 문서 |
| 학습 속도 | 전용 Triton 커널 컴파일이 느릴 수 있다 | 같은 문서 |
| RTX 50 | CUDA 12.8 이상으로 빌드한 PyTorch가 필요하다(sm_120) | PyTorch 포럼, Unsloth Blackwell 문서 |
| llama-server 어댑터 | `--lora FILE`과 `--lora-init-without-apply`(scale 0으로 로드), `GET/POST /lora-adapters`(전역 scale), 요청별 `lora: [{"id":0,"scale":1.0}]` 필드. LoRA 설정이 다른 요청은 함께 batch되지 않는다 | llama.cpp `tools/server/README.md` |

**미확인 (§4 시험으로 먼저 확인):**
- `convert_lora_to_gguf.py`가 Qwen3.5(`qwen35`) 어댑터를 변환하는지
- 앱이 쓰는 llama.cpp **b11789**에서, 앱이 호출하는 `/v1/chat/completions`가 요청별 `lora` 필드를 받는지(README는 `/completion`에서만 설명한다)
- bf16에서 학습한 어댑터를 Q4_K_M 기반 모델에 얹었을 때 품질이 얼마나 떨어지는지
- 4B 모델 텍스트 전용 학습에 `FastLanguageModel`과 `FastVisionModel`(`finetune_vision_layers=False`) 중 무엇이 맞는지

## 3. 학습 PC

### 3.1 RTX 5060 메모리 문제
- RTX 5060 데스크톱은 VRAM이 **8GB**다. 4B bf16 LoRA 권장치(10GB)보다 작다. `nvidia-smi`로 실제 VRAM을 먼저 확인한다. 16GB라면 RTX 5060 Ti 16GB이고, 이 문제는 없다.
- 8GB일 때 시도할 순서:
  1. batch 1, gradient accumulation 8, `use_gradient_checkpointing="unsloth"`, `max_seq_length` 2048, LoRA r=16, 대상 모듈은 어텐션·MLP 선형 층만
  2. 그래도 OOM이면 `max_seq_length`를 1536으로 줄인다. 학습 입력 창(§5.2)도 그에 맞춰 줄인다
  3. 그래도 안 되면 16GB 이상 GPU(Colab, 임대 GPU)를 쓴다. 이때 AIHub 이용약관이 외부 클라우드 업로드를 허용하는지 먼저 확인한다
- QLoRA(4bit)는 위 권고 때문에 마지막 수단으로도 쓰지 않는다. 2B 모델로 바꾸면 앱 모델과 맞지 않으므로 쓰지 않는다.

### 3.2 환경
- **WSL2 Ubuntu를 권한다.** Qwen3.5 학습에 쓰는 Triton 커널은 네이티브 Windows에서 문제가 생기기 쉽다.
- 시스템 RAM이 16GB면 WSL 기본 할당(전체의 50%, 8GB)이 부족할 수 있다. `%UserProfile%\.wslconfig`에 다음을 넣는다.
  ```ini
  [wsl2]
  memory=12GB
  swap=16GB
  ```
- 설치 순서(실행 시점의 최신 안정판으로 고정하고, 쓴 버전을 §8에 기록한다):
  ```bash
  python3 -m venv ~/lora && source ~/lora/bin/activate
  pip install torch --index-url https://download.pytorch.org/whl/cu128
  pip install unsloth unsloth_zoo   # transformers v5를 함께 설치한다
  python -c "import torch; print(torch.cuda.get_device_name(0), torch.cuda.get_device_capability(0))"   # (12, 0)이어야 함
  ```
- 디스크: 원본 가중치 약 9GB, AIHub 표본, 체크포인트까지 30GB 이상 여유를 둔다.

## 4. 시험 실행 (가장 먼저)

데이터를 다 준비하기 전에, **어댑터가 앱 런타임까지 이어지는지**를 작은 규모로 확인한다. 실패하면 이 계획 전체를 다시 검토한다.

1. 임의의 문제 데이터 100건으로 50 step만 학습한다.
2. PEFT 어댑터를 저장한다: `model.save_pretrained("lora-smoke")`
3. llama.cpp **b11789** 소스의 변환기로 GGUF를 만든다.
   ```bash
   python convert_lora_to_gguf.py lora-smoke --base <Qwen3.5-4B 원본 폴더> --outtype f16 --outfile question-lora-smoke.gguf
   ```
4. 앱과 같은 실행 파일과 모델로 띄운다.
   ```bash
   llama-server -m Qwen3.5-4B-Q4_K_M.gguf --lora question-lora-smoke.gguf --lora-init-without-apply \
     -ngl 0 -c 8192 --jinja --chat-template-kwargs '{"enable_thinking":false}'
   ```
5. 판정:
   - `GET /lora-adapters`에 id 0, scale 0으로 보인다
   - `/v1/chat/completions` 요청에 `"lora":[{"id":0,"scale":1}]`을 넣으면 출력이 달라지고, 빼면 어댑터 없이 띄운 서버와 **같은 출력**이 나온다(`temperature 0`, 같은 seed)
   - 요청별 필드가 무시되면 대안으로 요청 직전에 `POST /lora-adapters`로 전역 scale을 바꾼다. 앱은 단일 Worker라 요청이 겹치지 않는다

## 5. 학습 데이터

### 5.1 원천
- AIHub「영상 교육자료 기반 문제 생성 데이터」 학습용 분할만 쓴다. 검증·평가용 분할은 학습에 넣지 않는다.
- 분할은 **영상 단위**로 한다. 같은 영상의 문항이 학습과 평가에 나뉘어 들어가면 안 된다.
- 받은 데이터는 `bangul-subtitle-windows/mylab/` 아래에 둔다(Git 제외).

### 5.2 샘플 구성 (제안, 실제 JSON을 본 뒤 확정)
앱의 실행 입력과 같은 모양으로 만든다. 앱은 목차 하나의 자막을 넣으므로, 학습 입력도 목차 크기의 창이어야 한다.

- **입력:** `audio_script[]`에서 연속된 자막 창을 잘라 `[s12] 자막 문장` 형식으로 한 줄씩 넣는다.
  - 창 길이는 앱 목차 범위(최소 600자)에 맞추고, `max_seq_length`에 들어가게 한다.
  - 창 안에 근거 구간(`audio_start_time`~`audio_end_time`)이 완전히 들어가는 문항만 정답으로 넣는다. 그런 문항이 없는 창은 버린다.
- **단위:** AIHub 영상 하나를 앱 목차 하나로 보고, 그 영상의 하·중·상 문항을 한 샘플의 정답으로 쓴다. 영상이 `max_seq_length`보다 길면 위 창 방식으로 자른다. 하·중·상이 하나씩 갖춰지지 않은 영상은 학습에서 제외하고 개수를 기록한다.
- **출력:** 앱의 문제 응답 스키마(`question_generation.SCHEMA`: `{high, mid, low}` 각 질문·보기 5개·정답 번호·유형·근거 줄 번호, ENGINEERING 7.3)와 같은 JSON. 근거 줄 번호는 근거 시간과 겹치는 자막 줄로 계산한다. `question_script`는 LLM이 다시 쓴 글이라 쓰지 않는다. `fib_info`가 문제 문장과 어긋나거나 생성 문구가 남은 문항은 뺀다([샘플 관측](QUESTION_MODEL_OPTIONS_20261113.md)). `start_ms`·`end_ms`는 서버가 계산하므로 넣지 않는다.
- **지시문:** 앱이 실제로 보낼 system/user 프롬프트와 **글자 하나까지 같은 것**을 쓴다. 프롬프트를 바꾸면 다시 학습한다.
- **템플릿:** `tokenizer.apply_chat_template(..., enable_thinking=False)`로 만든다. 앱이 non-thinking으로 실행하기 때문이다. Unsloth `train_on_responses_only`로 응답 부분만 손실에 넣는다.
- **한계:** AIHub 스크립트는 사람이 정제한 자막이고, 앱 입력은 정제 전 STT다. 차이가 크면 표본 영상을 앱 STT로 다시 전사해 입력으로 쓰는 변형을 추가로 검토한다.

### 5.3 실제 변환 결과 (관측, 2026-11-16)
- 원천: AIHub 라벨만 받음(영상 제외). ZIP 안 경로가 `/파일.json`처럼 `/`로 시작해 윈도우 탐색기로는 풀리지 않았고, 앞의 `/`를 떼고 풀었다. 파일 하나가 영상 하나다(Training 3,119, Validation 389, 영상 id 중복 없음).
- AIHub 보기 수는 난이도와 함께 간다(Training 문항 기준 하 2지 2,413/3,371, 상 5지 2,623/2,814). 모두 5지만 남기면 38건이라, 앱도 보기 2~5개로 바꾸고(ENGINEERING 7.3) 원본 보기 수를 그대로 학습한다.
- 변환(임시 스크립트, 저장소 밖): 입력은 `audio_script[]` 를 `[n] 자막` 줄로, 제목은 `video.topic`, 지시문은 앱 `INSTRUCTION`·`SYSTEM_PROMPT` 그대로. 근거 줄은 문항 시간과 겹치는 자막 줄의 처음~끝. 상·중·하가 정확히 하나씩인 파일만 쓴다.
- 결과: Training 1,837건 남김. 제외 — 상·중·하 구성 690, `fib_info`와 문제 문장의 부정어(아닌·않은·없는·틀린 등) 불일치 312, 정답 번호 오류 143, 생성 문구·금지어 117, 보기 중복·빈칸 18, 근거 시간 불일치 2. Validation 230건 남김. 학습 스크립트가 2048 토큰 초과 13건을 더 빼서 1,824건으로 학습했다.
- 1차 학습(관측, 2026-11-16, vast.ai RTX 4080 16GB): §6 설정으로 1 epoch, 228 step, 932초(약 4.1초/step), 최대 VRAM 9.14GB. loss 0.80(첫 step) → 0.50~0.57(후반). b11789 `convert_lora_to_gguf.py --outtype f16`로 변환해 `question-lora-q1.gguf` 42,485,408바이트, SHA256 `89eac0a7…abd005c`. 검증 손실, 어댑터 켬·끔 품질 비교, 앱 런타임 켬·끔은 아직 하지 않았다.
- 한계: 부정어 목록은 임의로 정했으므로 정상 문항이 일부 빠졌을 수 있다. 라벨은 LLM이 생성한 것이고, 초·중 교과 3분 강의라 앱 대상 영상과 다르다.

## 6. 학습 설정 (출발값, 실측으로 조정)

```python
from unsloth import FastLanguageModel
model, tokenizer = FastLanguageModel.from_pretrained(
    "Qwen/Qwen3.5-4B", max_seq_length=2048, load_in_4bit=False)
model = FastLanguageModel.get_peft_model(
    model, r=16, lora_alpha=16, lora_dropout=0,
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    use_gradient_checkpointing="unsloth")
# TRL SFTTrainer: per_device_train_batch_size=1, gradient_accumulation_steps=8,
# learning_rate=2e-4, num_train_epochs=1, lr_scheduler_type="cosine", warmup_ratio=0.05, bf16=True
```

- 대상 모듈은 어텐션·MLP 층으로 시작한다. `all-linear`는 선형 어텐션 층까지 넣어 변환 위험이 커지므로, §4 시험에서 변환이 되는지 확인한 뒤에만 고려한다.
- 1 epoch 뒤 검증 손실과 §7 지표를 보고 2 epoch을 결정한다. 과적합하면 AIHub 문체만 따라 하고 근거성이 떨어질 수 있다.
- 학습 시간은 미측정이다. 첫 100 step의 속도로 전체 시간을 추정해 기록한다.

## 7. 평가

- 평가용 분할에서 [설계 문서 §8](QUESTION_GENERATION_DESIGN.md)의 표본을 골라, **CPU llama-server + Q4_K_M + 어댑터**로 생성한다. 학습 PC의 GPU 추론 결과로 판정하지 않는다. 실제 배포 조건이 아니기 때문이다.
- 같은 표본으로 어댑터 끔(기본 Qwen)과 어댑터 켬을 비교한다. 어댑터 켬이 §8 기준을 통과하고 기본보다 나아야 채택한다.
- **회귀 확인:** 어댑터를 로드한 서버에서 기존 제목·요약을 생성해, 어댑터 없는 서버와 결과가 같은지 확인한다(§4 판정과 같은 방식).
- CPU 생성 시간과 최대 RSS를 어댑터 끔·켬으로 기록한다.

## 8. 앱 연결

- **구현 (2026-11-16):**
  - 실행: `models/text-analysis/question-lora.gguf`가 있으면 llama-server 인자에 `--lora … --lora-init-without-apply`를 더한다. 문제 요청만 `lora` scale 1로 보낸다. 제목·요약 요청은 지금과 같다(ENGINEERING 9절).
  - 결과 fingerprint에 어댑터 SHA256을 넣어, 어댑터가 바뀌면 문제를 다시 만든다.
  - 끄기: 환경 변수 `SUBTITLE_QUESTION_LORA=off`.
- **예정:** 고른 어댑터를 배포할 때 `MODEL_FILES.txt`와 `MODEL_MANIFEST.json`에 크기·SHA256을 고정하고, `prepare_analysis.py`가 받아 검증한다(R-15).
- **실험 체계:** 실험은 [finetuning/README](../finetuning/README.md)에서 관리한다. 내용은 데이터, 손실, 지표, 이름 규칙, 통계 비교, 근거 문헌, 앱 실측이다.
- **배포 전 확인 (예정):** AIHub 데이터로 학습한 가중치를 배포하거나 호스팅해도 되는지 이용약관으로 확인한다. 허용되지 않으면 어댑터는 학습한 PC에서만 쓴다.

## 9. 기록할 재현 정보
학습을 실행하면 다음을 별도 보고서에 남기고 이 문서에 링크한다.
- GPU·드라이버·CUDA·PyTorch·transformers·unsloth·TRL 버전, llama.cpp 변환기 커밋
- 기준 모델 revision, 데이터 분할 목록(영상 ID)과 샘플 수, 프롬프트 버전
- 학습 설정, 학습 시간, 최대 VRAM, 손실 곡선
- 어댑터 SHA256, §7 결과
