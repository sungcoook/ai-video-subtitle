# 문제 생성 특화 파인튜닝 모델 조사 (2026-11-25)

- **목적:** 강의 자막을 읽고 객관식 문항(질문 + 보기 2~5개 + 정답 1개)을 만드는 데 특화된 공개 파인튜닝 모델이 있는지 찾는다. 지금 앱 모델 `Qwen3.5-4B Q4_K_M`을 대신하거나 보탤 후보를 고른다.
- **조사 범위:** 웹 조사만 했다. 모델을 내려받거나 실행하지 않았다.
  - Hugging Face 모델 API를 검색했다. 검색어는 `korean mcq`, `korean quiz`, `ko question generation`, `distractor`, `mcq-generat`, `quiz-generat`, `question generator`, `aihub`, `71808`이다.
  - 모델 카드와 LICENSE 파일을 읽었다.
  - arXiv·ACL·KCI 검색 결과를 봤다.
- **배경:** `README.md` §6·§7을 보면 모든 설정에서 문항 절반 이상이 강의 없이 풀렸다. 주된 원인은 세 가지다.
  - 분야 표준 지식을 묻는 정의형 문항
  - 원문 표현인 정답과 일반적인 말인 오답
  - 오답 겉모양의 단서(극단어, 가장 긴 보기)
- **표기:** **[확인]**은 모델 카드·LICENSE·API 응답에서 직접 본 사실이다. **[추측]**은 내 판단이다.

## 1. 결론 요약

- **[확인] 강의 자막이나 AIHub「영상 교육자료 기반 문제 생성 데이터」(71808)로 학습한 공개 모델은 찾지 못했다.** HF에서 `aihub`·`71808`을 검색했지만 문항 생성 모델은 0건이었다.
- **[확인] 한국어 원문을 근거로 객관식을 만드는 공개 파인튜닝 모델은 사실상 한 개다.** `kez-lab/gemma-2-2b-quiz-korean`이다. 다만 학습 데이터가 합성 1,000건이고, 성능은 저자 자체 평가뿐이다.
- **[확인] 오답(distractor)만 전문으로 만드는 공개 LLM은 영어 모델뿐이다.** `SungJoo/DGEN-llama3.1-8B`(D-GEN, ACL 2025 Findings)가 가장 근거가 좋다.
- **[확인] 한국어 범용 지시 모델에서 문항 생성에 파인튜닝한 공개 사례는 찾지 못했다.** EXAONE·Kanana·HyperCLOVA X SEED·A.X·Mi:dm·Bllossom 모두 해당한다. 이 계열은 "기반 모델 교체 후보"로만 의미가 있다.
- **[추측] "강의 없이 풀림" 문제를 직접 겨냥해 학습한 공개 모델은 없다.** 관련 연구가 있다는 점(§4)은 확인했다. 그래도 바로 쓸 수 있는 가중치는 없어서, 결국 우리 쪽 학습(LoRA·DPO)이나 생성 단계 분리로 풀어야 할 가능성이 크다.

## 2. 후보 표

GGUF 열의 뜻:

- "공개"는 HF에 GGUF 저장소가 있다는 뜻이다. [확인] HF 검색 결과다.
- "변환 가능"은 아키텍처가 llama.cpp `convert_hf_to_gguf.py`가 지원하는 계열이라는 뜻이다. [추측] 아키텍처 이름만 보고 판단했고, 직접 변환해 보지는 않았다.
- "LoRA"는 어댑터만 공개됐다는 뜻이다. 기반 모델과 합친 뒤 변환하거나 llama.cpp LoRA GGUF로 바꿔야 한다.

### 2.1 문항·오답 생성 전용 파인튜닝 모델

| 모델명 | 크기 | 기반 모델 | 학습 데이터·목적 | 한국어 근거 | GGUF | 라이선스 | 우리 용도 적합도와 근거 |
|---|---|---|---|---|---|---|---|
| [kez-lab/gemma-2-2b-quiz-korean](https://huggingface.co/kez-lab/gemma-2-2b-quiz-korean) | 2.6B | gemma-2-2b-it, LoRA r16를 합친 전체 가중치 | 글을 근거로 4지선다 JSON을 만든다. 출력 필드는 `question`·`options`·`answer_index`·`explanation`·`evidence`이고, 앞에 `<thought>` CoT가 붙는다. 학습 데이터는 "Critic 필터를 거친 다분야 CoT 1,000건"이다. 학습 스크립트는 [GitHub](https://github.com/kez-lab/ondevice-blog-quiz-generator)에 있다. [확인] | 카드 제목은 "Source-Grounded Korean MCQ Generator"이고 예시도 한국어다. 저자 자체 QuizScore는 0.985이고 그중 오답 그럴듯함은 1.000이다. 평가 방식과 판정자는 카드에 없다. [확인] | 없음. `Gemma2ForCausalLM`이라 변환 가능 | Gemma Terms of Use. 상업 사용 가능, 사용 정책을 따라야 함 [확인: 카드 표기] / 조항 원문은 읽지 않음 | **중.** 우리 과제와 가장 가깝다. 근거 인용(`evidence`), 정답 위치를 고르게 맞춘 학습, "같은 범주 오답" 학습을 내세운다. 한계: 2.6B로 작다. 입력이 블로그·기사이고 강의 자막이 아니다. 4지만 낸다(앱은 2~5지). 합성 데이터라 겉 단서 편향이 남았을 수 있다 [추측]. Gemma 계열이 §6에서 더 노골적이었으므로 직접 재야 한다 |
| [kez-lab/quiz-korean](https://huggingface.co/kez-lab/quiz-korean) | 0.5B | Qwen2.5-0.5B-Instruct LoRA | 블로그를 4지선다 JSON으로 바꾼다. 예시는 영어다 [확인] | 카드 언어 표기만 `ko`. 한국어 예시는 없다 [확인] | LoRA | Apache-2.0 [확인] | **낮음.** 너무 작고, 위 모델의 이전 판으로 보인다 [추측] |
| [chris40461/qwen-finetuned-korean-exam-mcq](https://huggingface.co/chris40461/qwen-finetuned-korean-exam-mcq) | 7B | Qwen2.5-7B-Instruct LoRA(TRL SFT) | 카드에 데이터·목적·예시가 없다. 예시는 TRL 기본 문구다 [확인] | 이름뿐 [확인] | LoRA | 표기 없음 [확인] | **낮음.** 무엇을 학습했는지 알 수 없다. 2024-11 공개, 내려받기 0회 |
| [huggingface-KREW/Qwen3-8B-Korean-Highschool-English-Exam](https://huggingface.co/huggingface-KREW/Qwen3-8B-Korean-Highschool-English-Exam) | 8B | Qwen3-8B LoRA | 영어 지문을 고2 내신형 문제로 만든다. 유형은 제목·주제·불일치·빈칸·어법이고 약 400건으로 학습했다 [확인] | 지시문은 한국어, 지문은 영어 [확인] | LoRA. Qwen3라 변환 가능 | Apache-2.0 [확인] | **낮음.** 영어 독해 문항 전용이다. 내용 이해 문항 유형 설계는 참고할 만하다 |
| [kikikara/Korean-Civil-Service-Examination-3B-Preview](https://huggingface.co/kikikara/Korean-Civil-Service-Examination-3B-Preview) | 3B | SmallThinker-3B-Preview | 데이터셋 이름은 `Korean-Civil-Service-Examination-Train`이다. 카드는 비어 있다 [확인] | 한국어 공무원 시험 [확인] | GGUF 있음([mradermacher](https://huggingface.co/mradermacher/Korean-Civil-Service-Examination-3B-Preview-GGUF)) | 표기 없음 [확인] | **낮음.** 이름으로 보아 문제를 *푸는* 모델이다 [추측]. 출제용이 아니다 |
| [SungJoo/DGEN-llama3.1-8B](https://huggingface.co/SungJoo/DGEN-llama3.1-8B) ([논문](https://aclanthology.org/2025.findings-acl.174), [arXiv](https://arxiv.org/abs/2504.13439)) | 8B | Llama-3.1-8B-Instruct, 전체 파인튜닝 [확인: 논문] | MMLU auxiliary train으로 학습했다. 질문과 정답을 받아 오답만 만든다. 논문 결과: 원래 오답으로 잰 모델 순위와 D-GEN 오답으로 잰 순위의 Spearman ρ는 0.99다. 오답 엔트로피 분포도 원래 오답과 비슷하다 [확인: 검색 요약, 본문 일부] | 없음. 영어 전용 [확인] | 없음. `LlamaForCausalLM`이라 변환 가능 | 카드·GitHub에 표기 없음 [확인]. Llama 3.1 Community License를 따를 것으로 본다 [추측] | **중(오답 단계 전용).** 정답과 질문이 주어지면 오답을 만드는 구조라 원인 2·3(일반적 오답·겉 단서)을 직접 겨냥한다. 한국어 품질은 모른다. MMLU식 지식 문항으로 학습해 "분야 표준 지식" 쪽으로 기울 위험이 있다 [추측]. 70B판도 있지만 배포 범위 밖이다 |
| [MasterControlAIML/Qwen2.5-7b-Answer-Distractor-MCQ-Generation-GGUF](https://huggingface.co/MasterControlAIML/Qwen2.5-7b-Answer-Distractor-MCQ-Generation-GGUF) | 7B | qwen2.5-7b(Unsloth) | MedMCQA에 문맥을 덧붙인 데이터로 학습했다. 문맥과 질문을 받아 정답 1개와 오답 3개를 만든다. 프롬프트는 Alpaca 형식이다 [확인] | 없음(`en`) [확인] | **공개.** 다만 F16만 있어 4비트로 다시 양자화해야 한다. 같은 작성자의 `-Quantized` 저장소도 있다 [확인] | Apache-2.0 [확인] | **낮음.** 의학 영어 전용이다. 오답을 "문맥에서" 뽑게 학습한 점만 참고할 만하다 |
| [j2ampn/qwen3-8b-distractor-lora-v8](https://huggingface.co/j2ampn/qwen3-8b-distractor-lora-v8) | 8B | Qwen3-8B LoRA | 초·중등 수(Number) 영역에서 오개념별 오답 3개를 계산식과 함께 만든다 [확인] | 없음 [확인] | LoRA | Apache-2.0 [확인] | **낮음.** 수학 계산 오답 전용이다 |
| [sandywong/distractor-lora-*](https://huggingface.co/sandywong/distractor-lora-clean-only-qwen3.5-9b) (qwen3.5-9b·llama8b·qwen2.5-1.5b 등) | 1~9B | Qwen3.5-9B-Base 등 LoRA | 카드가 비어 있다 [확인] | 알 수 없음 | LoRA | 표기 없음 | **판단 불가.** 기반이 우리와 같은 Qwen3.5 계열이라 이름만 눈에 띈다 |
| [WooYoungSeok/distractor-…student_likeness…](https://huggingface.co/WooYoungSeok/distractor-distractor_student_likeness_seed42_20261003_011448-epoch-2.0) | 7B | Qwen2.5-7B-Instruct GRPO | Eedi 수학 데이터로 학습했다. 오개념을 받아 그 오개념대로 *틀리게 푸는 학생*을 흉내 낸다. 문항 생성 모델이 아니다 [확인] | 없음 | 없음 | 표기 없음 | **낮음.** 출제 모델이 아니다 |
| 영어 T5·BART 계열: [potsawee/t5-large-generation-race-Distractor](https://huggingface.co/potsawee/t5-large-generation-race-Distractor), [voidful/bart-distractor-generation](https://huggingface.co/voidful/bart-distractor-generation), [fares7elsadek/t5-large-distractor-generation](https://huggingface.co/fares7elsadek/t5-large-distractor-generation) | 0.1~0.8B | T5·BART | RACE 등으로 학습한 영어 오답 생성 모델이다 [확인] | 없음 | llama.cpp는 T5를 일부만 지원한다 [추측] | 저장소마다 다름 | **낮음.** 한국어가 안 되고, 앱의 llama-server 구조에 맞지 않는다 |
| 한국어 T5·BART QG: [junseokkim00/KoBART_Question_Generation](https://huggingface.co/junseokkim00/KoBART_Question_Generation), [Hyeoni/t5-e2e-questions-generation-KorQuAD](https://huggingface.co/Hyeoni/t5-e2e-questions-generation-KorQuAD) | 0.1~0.3B | KoBART·T5 | KorQuAD로 학습했다. 문맥과 정답을 받아 *주관식* 질문 1개를 만든다 [확인] | 한국어 [확인] | 해당 없음 | MIT 등 | **낮음.** 객관식·오답 생성이 없다 |

### 2.2 한국어 범용 지시 모델(문항 생성 파인튜닝 사례 없음, 기반 교체 후보)

| 모델명 | 크기 | 아키텍처 | 한국어 근거 | GGUF | 라이선스(사내 배포 관점) | 비고 |
|---|---|---|---|---|---|---|
| [kakaocorp/kanana-1.5-8b-instruct-2505](https://huggingface.co/kakaocorp/kanana-1.5-8b-instruct-2505) | 8B | Llama | 카카오 한·영 모델 [확인] | 공개(제3자 여러 곳) [확인] | **Apache-2.0** [확인] | 라이선스가 가장 깔끔한 8B 후보다 |
| [kakaocorp/kanana-2-3b-instruct](https://huggingface.co/kakaocorp/kanana-2-3b-instruct) | 3B | Qwen3 | 카카오 [확인] | 공개([mradermacher](https://huggingface.co/mradermacher/kanana-2-3b-instruct-GGUF)) [확인] | Kanana Open License. 자체 서비스 운영은 별도 허가가 필요 없다. 다만 **제3자에게 SI·온프레미스로 넘기거나 기기에 넣어 제공하면 별도 상업 라이선스가 필요하다**(§4.1) [확인] | 오프라인 Rocky에 *납품*하는 형태라면 걸릴 수 있다. 법무 확인이 필요하다 |
| [skt/A.X-4.0-Light](https://huggingface.co/skt/A.X-4.0-Light) | 7B | Qwen2 | SKT 한국어 강화 모델 [확인] | 공개(제3자) [확인] | **Apache-2.0** [확인] | Qwen2.5 계열을 한국어로 강화했다 |
| [K-intelligence/Midm-2.0-Mini-Instruct](https://huggingface.co/K-intelligence/Midm-2.0-Mini-Instruct) / [Base-Instruct](https://huggingface.co/K-intelligence/Midm-2.0-Base-Instruct) | 2.3B / 11.5B | Llama | KT [확인] | 공개(제3자) [확인] | **MIT** [확인] | Base는 9B를 넘는다 |
| [naver-hyperclovax/HyperCLOVAX-SEED-Text-Instruct-1.5B](https://huggingface.co/naver-hyperclovax/HyperCLOVAX-SEED-Text-Instruct-1.5B) | 1.5B | Llama | 네이버 [확인] | 공개(제3자) [확인] | HyperCLOVA X SEED 라이선스. 상업 사용은 무료이고, 월간 사용자 1천만 명을 넘으면 별도 계약이 필요하다 [확인: [NAVER 블로그](https://clova.ai/en/tech-blog/sowing-the-seeds-in-the-ai-ecosystem-introducing-hyperclova-x-seed-a-commercial-open-source-ai)·[라이선스 사본](https://scancode-licensedb.aboutcode.org/hyperclova-x-seed-2025.html)] / HF 원문은 게이트라 읽지 못함 | 3~9B 텍스트 모델이 없다(Omni-8B는 멀티모달) |
| [LGAI-EXAONE/EXAONE-3.5-7.8B-Instruct](https://huggingface.co/LGAI-EXAONE/EXAONE-3.5-7.8B-Instruct) (4.0-1.2B도 같음) | 7.8B / 1.2B | Exaone | LG [확인] | 공식 GGUF [확인] | **연구 전용. 출력물을 포함한 상업 사용 금지**(LICENSE §3.1) [확인] | 사내 배포에서 빼야 한다. 비교 기준선으로만 쓸 수 있다 |
| [MLP-KTLim/llama-3-Korean-Bllossom-8B](https://huggingface.co/MLP-KTLim/llama-3-Korean-Bllossom-8B) | 8B | Llama 3 | 서울과기대 [확인] | 공식 Q4_K_M [확인] | Llama 3 Community License [확인] | 세대가 오래됐다(2024) |

## 3. 데이터셋

- **[확인] AIHub「영상 교육자료 기반 문제 생성 데이터」(dataSetSn=71808)**
  - 영상 3,900건, 스크립트 3,900건, 문제-정답 12,078건이다([AIHub](https://www.aihub.or.kr/aihubdata/data/view.do?currMenu=115&topMenu=100&dataSetSn=71808)).
  - 이 저장소는 이미 이 데이터로 Qwen LoRA를 학습했다(`finetuning/README.md`, E010).
  - 이 데이터로 학습한 공개 모델은 HF에서 찾지 못했다.
- **[확인] 공개 가중치 없이 데이터만 있는 것**
  - [holi-lab/distractor-generator](https://github.com/holi-lab/distractor-generator) (ACL 2025, 엘리스 데이터). 공개분은 52문항, GPT-4o 합성 CS 문항, 수능 영어 선지 선택률이다. 학습 코드(SFT·DPO)는 있지만 **가중치는 공개하지 않았다.**
  - HF 데이터셋에서 `korean mcq`·`korean question generation`·`korean quiz`·`korean distractor`를 검색한 결과는 0건이다. KMMLU 계열(풀이 벤치마크)만 나온다.

## 4. 관련 연구 (우리 문제와 맞닿는 부분)

| 연구 | 요점 | 우리에게 주는 시사점 |
|---|---|---|
| Lee·Kim·Jo, *Generating Plausible Distractors … via Student Choice Prediction*, ACL 2025 ([ACL](https://aclanthology.org/2025.acl-long.1154), [arXiv](https://arxiv.org/abs/2501.13125), [코드](https://github.com/holi-lab/distractor-generator)) | 먼저 두 오답 중 어느 쪽을 학생이 더 고를지 판단하는 pairwise ranker를 학습한다. 그 순위로 선호 쌍을 만들어 오답 생성기를 DPO로 학습한다. GPT-4o보다 더 그럴듯한 오답을 냈다고 보고했다 [확인: 초록·검색 요약] | 선택률 대신 **"자막 없이 판정 모델이 고른 보기"**를 선호 신호로 쓸 수 있다. 판정자가 고르지 *못한* 오답 세트를 선호로 둔다. 이미 재고 있는 지표가 그대로 DPO 데이터가 된다 [추측] |
| Byun 외, *D-GEN*, ACL 2025 Findings ([ACL](https://aclanthology.org/2025.findings-acl.174)) | 질문과 정답을 받아 오답을 만드는 공개 8B·70B 모델이다. 오답 평가에 순위 일관성과 엔트로피를 쓴다 [확인] | 생성을 두 단계로 나누는 근거다(질문·정답 → 오답) |
| Balepur 외, choices-only shortcut 계열 / [ACL 2025 position](https://aclanthology.org/2025.acl-long.169.pdf) | 정답과 오답의 분포 차이(문체·길이)만으로 지문 없이 풀린다. 사람이 쓴 정답과 모델이 쓴 오답이 섞이면 특히 심하다(HellaSwag) [확인: 검색 요약] | §7.1에서 본 "정답만 원문 표현" 현상과 같은 원리다 |
| [Reducing Text Bias in Synthetic MCQAs](https://arxiv.org/html/2602.17677) (2026) | LLM이 만든 오답을 *실제 원문에서 뽑은 다른 설명*으로 바꾸자, 보지 않고 맞힌 정확도가 무작위 대비 +66.9%p에서 +2.9%p로 내려갔다 [확인: 검색 요약] | **오답을 같은 강의의 다른 구간 자막 표현에서 뽑는 방식**을 시험할 근거다. 정답과 오답이 같은 원문 문체가 된다 [추측] |
| [*Can LLMs Model Incorrect Student Reasoning?*](https://arxiv.org/html/2603.15547v2) (2026) | LLM이 학생의 오개념을 흉내 내 오답을 만드는 능력을 분석했다 [확인: 제목·요약] | 참고 |
| 국내: 박고운·최숙기, 국어 읽기 선다형 AIG([KCI](https://www.kci.go.kr/kciportal/ci/sereArticleSearch/ciSereArtiView.kci?sereArticleSearchBean.artiId=ART003174083)), [GAI-HITL 독해 문항 타당성](https://www.ejce.org/archive/view_article?doi=10.29221%2Fjce.2025.28.3.319) (교육과정평가연구 28-3) | 생성형 AI가 만든 오답이 "단순히 틀린 내용"이라 매력도가 낮았다고 보고했다 [확인: 검색 요약] | 한국어에서도 같은 현상이 보고됐다. 공개 모델은 없다 |

## 5. 추천 상위 3개와 검증 방법

1. **D-GEN 8B를 오답 단계에만 쓴다(2단계 분리).**
   - Qwen3.5-4B가 질문과 정답을 만들고, D-GEN이 오답을 다시 만든다.
   - 원인 2·3(일반적 오답·겉 단서)만 따로 고칠 수 있는지 재는 가장 깔끔한 실험이다.
   - 위험: 한국어 출력 품질을 모른다. 8B라 CPU 시간이 목차당 약 2배 늘 수 있다 [추측]. 라이선스 표기가 없어 Llama 3.1 조건을 확인해야 한다.
2. **kez-lab/gemma-2-2b-quiz-korean을 통째로 교체해 비교한다.**
   - 한국어 원문 근거 MCQ 전용으로는 유일한 공개 후보다. 2.6B라 CPU 부담이 가장 작다.
   - 4지 고정과 `<thought>` 출력이 앱 형식(2~5지, AIHub 필드)과 맞지 않아 후처리가 필요하다.
   - Gemma 계열이 §6에서 더 노골적이었으므로 기대치는 낮게 잡는다 [추측].
3. **(모델이 아닌 대안) 우리 판정 지표로 DPO를 학습한다.**
   - 공개 가중치 중에 문제를 직접 푸는 것은 없다(§1).
   - holi-lab 방식을 따르되, 학생 선택률 대신 "자막 없이 두 판정자가 맞혔는가"를 선호 신호로 쓴다.
   - Qwen3.5-4B LoRA를 DPO로 학습한다. AIHub 학습 분할의 원래 오답을 선호(chosen)로, Qwen 생성 오답 중 판정자에게 지워진 것을 비선호(rejected)로 둔다.
   - 기반 교체가 필요하면 라이선스가 깔끔한 Kanana-1.5-8B(Apache)·A.X-4.0-Light(Apache)·Mi:dm-2.0-Mini(MIT)를 고른다. EXAONE은 상업 사용 금지라 제외한다.

**검증 방법:** 기존 `README.md` §3 측정을 그대로 쓴다.

- **입력:** 같은 26구간·19분야의 고정 자막과 `fixed` 프롬프트를 쓴다.
- **주 지표:** 강의 없이 풀림(우연 보정, `qwen`·`gemma` 두 판정자 평균)이다.
- **보조 지표:** 두 판정자 모두 맞힘, 정답이 혼자 가장 긺, 정답 길이 비, 자막 겹침 차, 형식 통과, 목차당 시간을 본다.
- **판정 규칙:** §3.3을 그대로 쓴다. 형식 통과 ≥ 95%, 정답 맞음이 기준보다 5%p 넘게 낮지 않을 것, 영상 단위 부트스트랩 95% 신뢰구간이다.
- **1안(D-GEN):** 기준 `qwen`·`fixed` 실행의 질문과 정답을 그대로 두고 오답만 D-GEN 출력으로 바꾼다. 그래서 **같은 문항에서 오답만 바뀐 차이**를 잰다(짝지은 비교). 질문이 같으니 "정의형 문항" 효과가 섞이지 않는다.
- **2안(kez-lab):** `scripts/run.py` `MODELS`에 새 항목을 추가해 기존 설정과 같은 방식으로 돌린다. 4지 출력은 그대로 재고, 우연 보정이 보기 수를 반영하는지 확인한다.
- **사전 선별:** 5구간만 먼저 돌려 한국어 형식 통과율을 본다. 50% 미만이면 중단한다. CPU 시간을 아끼기 위해서다.
- **준비:** 실행에는 HF→GGUF 변환과 Q4_K_M 양자화가 필요하다(두 모델 모두 공개 GGUF가 없다). 원래 세션의 '자막 없이 풀기' 실험이 끝난 뒤 CPU가 빌 때 한다.

## 6. 한계

- HF 검색은 이름·태그 기반이다. 카드가 비어 있거나 이름에 키워드가 없는 모델은 놓쳤을 수 있다.
- kez-lab과 D-GEN 모두 성능 수치는 자체 보고뿐이다. 우리 데이터(한국어 강의 자막)에서는 아무것도 재지 않았다.
- 라이선스는 카드 표기와 LICENSE 일부 조항만 읽었다. Gemma Terms·Llama 3.1·HyperCLOVA X SEED 원문 전체는 읽지 않았다. 배포 전에 법무 확인이 필요하다.
- GGUF "변환 가능"은 아키텍처 이름으로만 판단했다. 실제 변환과 llama.cpp b11789에서 읽히는지는 확인하지 않았다.
