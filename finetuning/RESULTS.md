# 실험 결과표

자동 생성(scripts/plots.py). 지표 정의는 README §3, 생성 조건은 앱과 같다.

| 실험 | 메모 | eval_loss ↓ | token_acc ↑ | val_score ↑ | choice_match | kind_acc | evidence_iou | ood_score ↑ | ood line_ref ↓ | 학습(분) |
|---|---|---|---|---|---|---|---|---|---|---|
| [E000-base](experiments/E000-base/report.md) | 원래 모델(파인튜닝 전) 기준선. LoRA B=0 이라 출력이 원래 모델과 같다 | 0.8314 | 0.7948 | 0.3922 | 0.2847 | 0.7935 | 0.1193 | 0.7526 | 0.1298 | 0.0 |
| [E001-r16-lr2e-4-ep1](experiments/E001-r16-lr2e-4-ep1/report.md) | 기준 설정(QUESTION_LORA_TRAINING §6), 1 epoch | 0.5361 | 0.8545 | 0.5371 | 0.4512 | 0.7860 | 0.3812 | 0.9218 | 0.0481 | 25.1 |
| [E002-r16-lr2e-4-ep3](experiments/E002-r16-lr2e-4-ep3/report.md) | 학습 길이: 3 epoch, 검증 손실 최저 체크포인트 선택(과적합 시점 확인) | 0.5353 | 0.8541 | 0.5274 | 0.4396 | 0.7802 | 0.3691 | 0.9098 | 0.0481 | 74.8 |
| [E003-r16-lr1e-4-ep2](experiments/E003-r16-lr1e-4-ep2/report.md) | 학습률 절반 | 0.5347 | 0.8544 | 0.5394 | 0.4643 | 0.7525 | 0.4085 | 0.9364 | 0.0447 | 50.0 |
| [E004-r32-lr2e-4-ep2](experiments/E004-r32-lr2e-4-ep2/report.md) | LoRA rank 2배(용량) | 0.5313 | 0.8549 | 0.5529 | 0.4667 | 0.7768 | 0.4153 | 0.9244 | 0.0412 | 50.5 |
| [E005-r16-lr2e-4-ep2-reg](experiments/E005-r16-lr2e-4-ep2-reg/report.md) | 정규화: LoRA dropout .05 + weight decay .01 | 0.5333 | 0.8549 | 0.5225 | 0.4459 | 0.7749 | 0.3606 | 0.9090 | 0.0486 | 51.1 |
| [E006-r16-lr2e-4-ep2-neft5](experiments/E006-r16-lr2e-4-ep2-neft5/report.md) | NEFTune 임베딩 노이즈 alpha 5(일반화) | 0.5333 | 0.8548 | 0.5303 | 0.4279 | 0.7991 | 0.3708 | 0.9073 | 0.0515 | 50.0 |
| [E007-r16-lr4e-4-ep2](experiments/E007-r16-lr4e-4-ep2/report.md) | 학습률 2배(학습률 탐색 상단) | 0.5338 | 0.8543 | 0.5522 | 0.4667 | 0.7971 | 0.3928 | 0.9089 | 0.0550 | 50.0 |
| [E008-r16-lr5e-5-ep3](experiments/E008-r16-lr5e-5-ep3/report.md) | 학습률 1/4(탐색 하단), 3 epoch | 0.5338 | 0.8546 | 0.5613 | 0.4725 | 0.7841 | 0.4273 | 0.9433 | 0.0344 | 74.6 |
| [E009-r64-lr2e-4-ep2](experiments/E009-r64-lr2e-4-ep2/report.md) | rank 64(용량 상단) | 0.5326 | 0.8553 | 0.5401 | 0.4512 | 0.7787 | 0.3973 | 0.9313 | 0.0344 | 50.8 |
| [E010-r8-lr2e-4-ep2](experiments/E010-r8-lr2e-4-ep2/report.md) | rank 8(용량 하단) | 0.5346 | 0.8553 | 0.5725 | 0.5029 | 0.7588 | 0.4709 | 0.9364 | 0.0344 | 50.4 |
| [E011-r16a32-lr2e-4-ep2](experiments/E011-r16a32-lr2e-4-ep2/report.md) | alpha/r = 2 (스케일 2배) | 0.5317 | 0.8552 | 0.5189 | 0.4313 | 0.7705 | 0.3685 | 0.8935 | 0.0584 | 50.4 |

![검증 곡선](plots/ALL_eval_curves.png)

![생성 지표](plots/ALL_gen_metrics.png)

![손실 대 점수](plots/ALL_loss_vs_score.png)
