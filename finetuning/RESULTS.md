# 실험 결과표

자동 생성(scripts/plots.py). 지표 정의는 README §3, 생성 조건은 앱과 같다.

| 실험 | 메모 | eval_loss ↓ | token_acc ↑ | val_score ↑ | choice_match | kind_acc | evidence_iou | ood_score ↑ | ood line_ref ↓ | 학습(분) |
|---|---|---|---|---|---|---|---|---|---|---|
| [E000-base](experiments/E000-base/report.md) | 원래 모델(파인튜닝 전) 기준선. LoRA B=0 이라 출력이 원래 모델과 같다 | 0.8314 | 0.7948 | 0.3748 | 0.3063 | 0.8016 | 0.1235 | 0.6907 | 0.2418 | 0.0 |
| [E001-r16-lr2e-4-ep1](experiments/E001-r16-lr2e-4-ep1/report.md) | 기준 설정(QUESTION_LORA_TRAINING §6), 1 epoch | 0.5361 | 0.8545 | 0.6423 | 0.6799 | 0.7678 | 0.7571 | 0.8067 | 0.0000 | 25.1 |
| [E002-r16-lr2e-4-ep3](experiments/E002-r16-lr2e-4-ep3/report.md) | 학습 길이: 3 epoch, 검증 손실 최저 체크포인트 선택(과적합 시점 확인) | 0.5353 | 0.8541 | 0.6694 | 0.6810 | 0.7656 | 0.7634 | 0.7569 | 0.0000 | 74.8 |
| [E003-r16-lr1e-4-ep2](experiments/E003-r16-lr1e-4-ep2/report.md) | 학습률 절반 | 0.5347 | 0.8544 | 0.6896 | 0.6854 | 0.7539 | 0.7842 | 0.8427 | 0.0000 | 50.0 |
| [E004-r32-lr2e-4-ep2](experiments/E004-r32-lr2e-4-ep2/report.md) | LoRA rank 2배(용량) | 0.5313 | 0.8549 | 0.6748 | 0.6957 | 0.7826 | 0.7709 | 0.8196 | 0.0000 | 50.5 |
| [E005-r16-lr2e-4-ep2-reg](experiments/E005-r16-lr2e-4-ep2-reg/report.md) | 정규화: LoRA dropout .05 + weight decay .01 | 0.5333 | 0.8549 | 0.6842 | 0.6938 | 0.7783 | 0.7867 | 0.7079 | 0.0000 | 51.1 |
| [E006-r16-lr2e-4-ep2-neft5](experiments/E006-r16-lr2e-4-ep2-neft5/report.md) | NEFTune 임베딩 노이즈 alpha 5(일반화) | 0.5333 | 0.8548 | 0.7046 | 0.6929 | 0.7731 | 0.7850 | 0.7638 | 0.0000 | 50.0 |
| [E007-r16-lr4e-4-ep2](experiments/E007-r16-lr4e-4-ep2/report.md) | 학습률 2배(학습률 탐색 상단) | 0.5338 | 0.8543 | 0.6788 | 0.6889 | 0.7587 | 0.7829 | 0.7595 | 0.0000 | 50.0 |
| [E008-r16-lr5e-5-ep3](experiments/E008-r16-lr5e-5-ep3/report.md) | 학습률 1/4(탐색 하단), 3 epoch | 0.5338 | 0.8546 | 0.6855 | 0.7028 | 0.7594 | 0.7691 | 0.8676 | 0.0000 | 74.6 |
| [E009-r64-lr2e-4-ep2](experiments/E009-r64-lr2e-4-ep2/report.md) | rank 64(용량 상단) | 0.5326 | 0.8553 | 0.6720 | 0.6927 | 0.7789 | 0.7902 | 0.8264 | 0.0000 | 50.8 |

![검증 곡선](plots/ALL_eval_curves.png)

![생성 지표](plots/ALL_gen_metrics.png)

![손실 대 점수](plots/ALL_loss_vs_score.png)
