# E011-r16a32-lr2e-4-ep2

alpha/r = 2 (스케일 2배)

## 설정

| 키 | 값 |
|---|---|
| train | `True` |
| r | `16` |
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
| id | `E011-r16a32-lr2e-4-ep2` |

## 손실·토큰 정확도 (검증셋, 최적 체크포인트)

| 지표 | 이 실험 | E000 원래 모델 |
|---|---|---|
| eval_loss | 0.5317 | 0.8314 |
| eval_token_accuracy | 0.8552 | 0.7948 |
| best_step / total | 228 / 456 | — |
| 학습 시간(초) / 최대 VRAM(GB) | 3022.7 / 13.25 | — |
| 학습·검증 행 수 | 1824 / 225 | — |

| 그룹 | n | 이 실험 loss | E000 loss |
|---|---|---|---|
| school:중등 | 78 | 0.5139 | 0.8160 |
| school:초등 | 147 | 0.5413 | 0.8403 |
| subject:과학 | 66 | 0.4715 | 0.7664 |
| subject:국어 | 51 | 0.6170 | 0.9444 |
| subject:사회 | 43 | 0.5917 | 0.8911 |
| subject:수학 | 65 | 0.4859 | 0.7691 |

## 생성 평가 (앱과 같은 조건: llama-server · Q4_K_M · JSON 스키마)

| 셋 | 지표 | 이 실험 | E000 원래 모델 |
|---|---|---|---|
| val | format_ok | 0.9913 | 0.9826 |
| val | choice_match | 0.4313 | 0.2847 |
| val | kind_acc | 0.7705 | 0.7935 |
| val | evidence_iou | 0.3685 | 0.1193 |
| val | val_score | 0.5189 | 0.3922 |
| ood | format_ok | 1.0000 | 0.9794 |
| ood | kind_consistency | 0.9622 | 0.9544 |
| ood | banned_rate | 0.2990 | 0.7509 |
| ood | line_ref_rate | 0.0584 | 0.1298 |
| ood | dup_rate | 0.0309 | 0.0000 |
| ood | ood_score | 0.8935 | 0.7526 |

난이도별 보기 수 분포(2~5지) val: `{'high': [2, 0, 82, 144], 'mid': [0, 46, 117, 65], 'low': [82, 2, 82, 62]}` · ood: `{'high': [0, 0, 19, 78], 'mid': [0, 37, 43, 17], 'low': [55, 1, 21, 20]}`

## 그래프

![E011_curves](plots/E011_curves.png)
![E011_group_loss](plots/E011_group_loss.png)
![E011_loss](plots/E011_loss.png)
![E011_lr](plots/E011_lr.png)
![E011_token_acc](plots/E011_token_acc.png)
