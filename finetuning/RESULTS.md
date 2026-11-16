# 실험 결과표

자동 생성(scripts/plots.py). 지표 정의는 README §3, 생성 조건은 앱과 같다.

| 실험 | 메모 | eval_loss ↓ | token_acc ↑ | val_score ↑ | choice_match | kind_acc | evidence_iou | ood_score ↑ | ood line_ref ↓ | 학습(분) |
|---|---|---|---|---|---|---|---|---|---|---|
| [E000-base](experiments/E000-base/report.md) | 원래 모델(파인튜닝 전) 기준선. LoRA B=0 이라 출력이 원래 모델과 같다 | 0.8315 | — | 0.3748 | 0.3063 | 0.8016 | 0.1235 | 0.6907 | 0.2418 | 0.0 |

![검증 곡선](plots/ALL_eval_curves.png)

![생성 지표](plots/ALL_gen_metrics.png)

![손실 대 점수](plots/ALL_loss_vs_score.png)
