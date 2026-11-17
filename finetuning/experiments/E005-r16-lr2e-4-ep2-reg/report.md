# E005-r16-lr2e-4-ep2-reg

정규화: LoRA dropout .05 + weight decay .01

## 설정

| 키 | 값 |
|---|---|
| train | `True` |
| r | `16` |
| alpha | `16` |
| dropout | `0.05` |
| rslora | `False` |
| targets | `['q_proj', 'k_proj', 'v_proj', 'o_proj', 'gate_proj', 'up_proj', 'down_proj']` |
| lr | `0.0002` |
| epochs | `2` |
| scheduler | `cosine` |
| warmup | `0.05` |
| weight_decay | `0.01` |
| batch | `1` |
| grad_accum | `8` |
| max_seq | `2048` |
| neftune | `None` |
| train_limit | `0` |
| seed | `3407` |
| loraplus_ratio | `None` |
| exclude_subject | `None` |
| neg_oversample | `1` |
| eval_every | `38` |
| id | `E005-r16-lr2e-4-ep2-reg` |

## 손실·토큰 정확도 (검증셋, 최적 체크포인트)

| 지표 | 이 실험 | E000 원래 모델 |
|---|---|---|
| eval_loss | 0.5333 | 0.8314 |
| eval_token_accuracy | 0.8549 | 0.7948 |
| best_step / total | 228 / 456 | — |
| 학습 시간(초) / 최대 VRAM(GB) | 3068.4 / 13.25 | — |
| 학습·검증 행 수 | 1824 / 225 | — |

| 그룹 | n | 이 실험 loss | E000 loss |
|---|---|---|---|
| school:중등 | 78 | 0.5159 | 0.8160 |
| school:초등 | 147 | 0.5427 | 0.8403 |
| subject:과학 | 66 | 0.4727 | 0.7664 |
| subject:국어 | 51 | 0.6194 | 0.9444 |
| subject:사회 | 43 | 0.5929 | 0.8911 |
| subject:수학 | 65 | 0.4874 | 0.7691 |

## 생성 평가 (앱과 같은 조건: llama-server · Q4_K_M · JSON 스키마)

| 셋 | 지표 | 이 실험 | E000 원래 모델 |
|---|---|---|---|
| val | format_ok | 0.9913 | 0.9826 |
| val | choice_match | 0.4459 | 0.2847 |
| val | kind_acc | 0.7749 | 0.7935 |
| val | evidence_iou | 0.3606 | 0.1193 |
| val | val_score | 0.5225 | 0.3922 |
| ood | format_ok | 0.9897 | 0.9794 |
| ood | kind_consistency | 0.9653 | 0.9544 |
| ood | banned_rate | 0.2222 | 0.7509 |
| ood | line_ref_rate | 0.0486 | 0.1298 |
| ood | dup_rate | 0.0208 | 0.0000 |
| ood | ood_score | 0.9090 | 0.7526 |

난이도별 보기 수 분포(2~5지) val: `{'high': [1, 0, 86, 141], 'mid': [1, 40, 129, 58], 'low': [85, 1, 84, 58]}` · ood: `{'high': [0, 1, 14, 81], 'mid': [0, 41, 43, 12], 'low': [68, 3, 15, 10]}`

## 그래프

![E005_curves](plots/E005_curves.png)
![E005_group_loss](plots/E005_group_loss.png)
![E005_loss](plots/E005_loss.png)
![E005_lr](plots/E005_lr.png)
![E005_token_acc](plots/E005_token_acc.png)
