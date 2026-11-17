# E007-r16-lr4e-4-ep2

학습률 2배(학습률 탐색 상단)

## 설정

| 키 | 값 |
|---|---|
| train | `True` |
| r | `16` |
| alpha | `16` |
| dropout | `0.0` |
| rslora | `False` |
| targets | `['q_proj', 'k_proj', 'v_proj', 'o_proj', 'gate_proj', 'up_proj', 'down_proj']` |
| lr | `0.0004` |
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
| id | `E007-r16-lr4e-4-ep2` |

## 손실·토큰 정확도 (검증셋, 최적 체크포인트)

| 지표 | 이 실험 | E000 원래 모델 |
|---|---|---|
| eval_loss | 0.5338 | 0.8314 |
| eval_token_accuracy | 0.8543 | 0.7948 |
| best_step / total | 228 / 456 | — |
| 학습 시간(초) / 최대 VRAM(GB) | 2999.8 / 13.25 | — |
| 학습·검증 행 수 | 1824 / 225 | — |

| 그룹 | n | 이 실험 loss | E000 loss |
|---|---|---|---|
| school:중등 | 78 | 0.5163 | 0.8160 |
| school:초등 | 147 | 0.5432 | 0.8403 |
| subject:과학 | 66 | 0.4745 | 0.7664 |
| subject:국어 | 51 | 0.6211 | 0.9444 |
| subject:사회 | 43 | 0.5930 | 0.8911 |
| subject:수학 | 65 | 0.4859 | 0.7691 |

## 생성 평가 (앱과 같은 조건: llama-server · Q4_K_M · JSON 스키마)

| 셋 | 지표 | 이 실험 | E000 원래 모델 |
|---|---|---|---|
| val | format_ok | 1.0000 | 0.9826 |
| val | choice_match | 0.4667 | 0.2847 |
| val | kind_acc | 0.7971 | 0.7935 |
| val | evidence_iou | 0.3928 | 0.1193 |
| val | val_score | 0.5522 | 0.3922 |
| ood | format_ok | 1.0000 | 0.9794 |
| ood | kind_consistency | 0.9759 | 0.9544 |
| ood | banned_rate | 0.2543 | 0.7509 |
| ood | line_ref_rate | 0.0550 | 0.1298 |
| ood | dup_rate | 0.0309 | 0.0000 |
| ood | ood_score | 0.9089 | 0.7526 |

난이도별 보기 수 분포(2~5지) val: `{'high': [1, 1, 66, 162], 'mid': [0, 51, 118, 61], 'low': [96, 3, 67, 64]}` · ood: `{'high': [0, 1, 12, 84], 'mid': [0, 39, 39, 19], 'low': [64, 1, 13, 19]}`

## 그래프

![E007_curves](plots/E007_curves.png)
![E007_group_loss](plots/E007_group_loss.png)
![E007_loss](plots/E007_loss.png)
![E007_lr](plots/E007_lr.png)
![E007_token_acc](plots/E007_token_acc.png)
