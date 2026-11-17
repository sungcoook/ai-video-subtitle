# E001-r16-lr2e-4-ep1

기준 설정(QUESTION_LORA_TRAINING §6), 1 epoch

## 설정

| 키 | 값 |
|---|---|
| train | `True` |
| r | `16` |
| alpha | `16` |
| dropout | `0.0` |
| rslora | `False` |
| targets | `['q_proj', 'k_proj', 'v_proj', 'o_proj', 'gate_proj', 'up_proj', 'down_proj']` |
| lr | `0.0002` |
| epochs | `1.0` |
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
| id | `E001-r16-lr2e-4-ep1` |

## 손실·토큰 정확도 (검증셋, 최적 체크포인트)

| 지표 | 이 실험 | E000 원래 모델 |
|---|---|---|
| eval_loss | 0.5361 | 0.8314 |
| eval_token_accuracy | 0.8545 | 0.7948 |
| best_step / total | 228 / 228 | — |
| 학습 시간(초) / 최대 VRAM(GB) | 1504.8 / 13.25 | — |
| 학습·검증 행 수 | 1824 / 225 | — |

| 그룹 | n | 이 실험 loss | E000 loss |
|---|---|---|---|
| school:중등 | 78 | 0.5182 | 0.8160 |
| school:초등 | 147 | 0.5458 | 0.8403 |
| subject:과학 | 66 | 0.4764 | 0.7664 |
| subject:국어 | 51 | 0.6224 | 0.9444 |
| subject:사회 | 43 | 0.5955 | 0.8911 |
| subject:수학 | 65 | 0.4895 | 0.7691 |

## 생성 평가 (앱과 같은 조건: llama-server · Q4_K_M · JSON 스키마)

| 셋 | 지표 | 이 실험 | E000 원래 모델 |
|---|---|---|---|
| val | format_ok | 0.9957 | 0.9826 |
| val | choice_match | 0.4512 | 0.2847 |
| val | kind_acc | 0.7860 | 0.7935 |
| val | evidence_iou | 0.3812 | 0.1193 |
| val | val_score | 0.5371 | 0.3922 |
| ood | format_ok | 1.0000 | 0.9794 |
| ood | kind_consistency | 0.9656 | 0.9544 |
| ood | banned_rate | 0.2199 | 0.7509 |
| ood | line_ref_rate | 0.0481 | 0.1298 |
| ood | dup_rate | 0.0103 | 0.0000 |
| ood | ood_score | 0.9218 | 0.7526 |

난이도별 보기 수 분포(2~5지) val: `{'high': [1, 0, 75, 153], 'mid': [0, 44, 114, 71], 'low': [87, 2, 73, 67]}` · ood: `{'high': [0, 1, 17, 79], 'mid': [0, 41, 44, 12], 'low': [62, 6, 18, 11]}`

## 그래프

![E001_curves](plots/E001_curves.png)
![E001_group_loss](plots/E001_group_loss.png)
![E001_loss](plots/E001_loss.png)
![E001_lr](plots/E001_lr.png)
![E001_token_acc](plots/E001_token_acc.png)
