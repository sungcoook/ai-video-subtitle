# E004-r32-lr2e-4-ep2

LoRA rank 2배(용량)

## 설정

| 키 | 값 |
|---|---|
| train | `True` |
| r | `32` |
| alpha | `32` |
| dropout | `0.0` |
| rslora | `False` |
| targets | `['q_proj', 'k_proj', 'v_proj', 'o_proj', 'gate_proj', 'up_proj', 'down_proj']` |
| lr | `0.0002` |
| epochs | `2` |
| scheduler | `cosine` |
| warmup | `0.05` |
| weight_decay | `0.0` |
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
| id | `E004-r32-lr2e-4-ep2` |

## 손실·토큰 정확도 (검증셋, 최적 체크포인트)

| 지표 | 이 실험 | E000 원래 모델 |
|---|---|---|
| eval_loss | 0.5313 | 0.8314 |
| eval_token_accuracy | 0.8549 | 0.7948 |
| best_step / total | 228 / 456 | — |
| 학습 시간(초) / 최대 VRAM(GB) | 3032.2 / 13.37 | — |
| 학습·검증 행 수 | 1824 / 225 | — |

| 그룹 | n | 이 실험 loss | E000 loss |
|---|---|---|---|
| school:중등 | 78 | 0.5137 | 0.8160 |
| school:초등 | 147 | 0.5407 | 0.8403 |
| subject:과학 | 66 | 0.4712 | 0.7664 |
| subject:국어 | 51 | 0.6168 | 0.9444 |
| subject:사회 | 43 | 0.5910 | 0.8911 |
| subject:수학 | 65 | 0.4851 | 0.7691 |

## 생성 평가 (앱과 같은 조건: llama-server · Q4_K_M · JSON 스키마)

| 셋 | 지표 | 이 실험 | E000 원래 모델 |
|---|---|---|---|
| val | format_ok | 1.0000 | 0.9826 |
| val | choice_match | 0.4667 | 0.2847 |
| val | kind_acc | 0.7768 | 0.7935 |
| val | evidence_iou | 0.4153 | 0.1193 |
| val | val_score | 0.5529 | 0.3922 |
| ood | format_ok | 1.0000 | 0.9794 |
| ood | kind_consistency | 0.9863 | 0.9544 |
| ood | banned_rate | 0.2062 | 0.7509 |
| ood | line_ref_rate | 0.0412 | 0.1298 |
| ood | dup_rate | 0.0412 | 0.0000 |
| ood | ood_score | 0.9244 | 0.7526 |

난이도별 보기 수 분포(2~5지) val: `{'high': [1, 0, 70, 159], 'mid': [1, 57, 115, 57], 'low': [104, 2, 70, 54]}` · ood: `{'high': [1, 0, 12, 84], 'mid': [0, 42, 40, 15], 'low': [70, 1, 13, 13]}`

## 그래프

![E004_curves](plots/E004_curves.png)
![E004_group_loss](plots/E004_group_loss.png)
![E004_loss](plots/E004_loss.png)
![E004_lr](plots/E004_lr.png)
![E004_token_acc](plots/E004_token_acc.png)
