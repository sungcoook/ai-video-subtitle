# E000-base

원래 모델(파인튜닝 전) 기준선. LoRA B=0 이라 출력이 원래 모델과 같다

## 설정

| 키 | 값 |
|---|---|
| train | `False` |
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
| id | `E000-base` |

## 손실·토큰 정확도 (검증셋, 최적 체크포인트)

| 지표 | 이 실험 | E000 원래 모델 |
|---|---|---|
| eval_loss | 0.8314 | 0.8314 |
| eval_token_accuracy | 0.7948 | 0.7948 |
| best_step / total | 0 / 0 | — |
| 학습 시간(초) / 최대 VRAM(GB) | 0.0 / 13.18 | — |
| 학습·검증 행 수 | 1824 / 225 | — |

| 그룹 | n | 이 실험 loss | E000 loss |
|---|---|---|---|
| school:중등 | 78 | 0.8160 | 0.8160 |
| school:초등 | 147 | 0.8403 | 0.8403 |
| subject:과학 | 66 | 0.7664 | 0.7664 |
| subject:국어 | 51 | 0.9444 | 0.9444 |
| subject:사회 | 43 | 0.8911 | 0.8911 |
| subject:수학 | 65 | 0.7691 | 0.7691 |

## 생성 평가 (앱과 같은 조건: llama-server · Q4_K_M · JSON 스키마)

| 셋 | 지표 | 이 실험 | E000 원래 모델 |
|---|---|---|---|
| val | format_ok | 0.9130 | 0.9130 |
| val | choice_match | 0.3063 | 0.3063 |
| val | kind_acc | 0.8016 | 0.8016 |
| val | evidence_iou | 0.1235 | 0.1235 |
| val | val_score | 0.3748 | 0.3748 |
| ood | format_ok | 0.9381 | 0.9381 |
| ood | kind_consistency | 0.9341 | 0.9341 |
| ood | banned_rate | 0.7473 | 0.7473 |
| ood | line_ref_rate | 0.2418 | 0.2418 |
| ood | dup_rate | 0.0000 | 0.0000 |
| ood | ood_score | 0.6907 | 0.6907 |

난이도별 보기 수 분포(2~5지) val: `{'high': [0, 1, 96, 113], 'mid': [0, 1, 97, 112], 'low': [10, 0, 92, 108]}` · ood: `{'high': [0, 0, 37, 54], 'mid': [0, 0, 37, 54], 'low': [1, 0, 38, 52]}`

## 그래프

![E000_group_loss](plots/E000_group_loss.png)
