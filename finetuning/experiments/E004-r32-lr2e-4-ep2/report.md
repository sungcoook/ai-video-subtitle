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
| val | format_ok | 0.9000 | 0.9130 |
| val | choice_match | 0.6957 | 0.3063 |
| val | kind_acc | 0.7826 | 0.8016 |
| val | evidence_iou | 0.7709 | 0.1235 |
| val | val_score | 0.6748 | 0.3748 |
| ood | format_ok | 0.9072 | 0.9381 |
| ood | kind_consistency | 0.9848 | 0.9341 |
| ood | banned_rate | 0.0076 | 0.7473 |
| ood | line_ref_rate | 0.0000 | 0.2418 |
| ood | dup_rate | 0.3636 | 0.0000 |
| ood | ood_score | 0.8196 | 0.6907 |

난이도별 보기 수 분포(2~5지) val: `{'high': [0, 0, 0, 207], 'mid': [0, 110, 86, 11], 'low': [185, 1, 10, 11]}` · ood: `{'high': [0, 0, 0, 88], 'mid': [0, 48, 38, 2], 'low': [83, 1, 2, 2]}`

## 그래프

![E004_curves](plots/E004_curves.png)
![E004_group_loss](plots/E004_group_loss.png)
![E004_loss](plots/E004_loss.png)
![E004_lr](plots/E004_lr.png)
![E004_token_acc](plots/E004_token_acc.png)
