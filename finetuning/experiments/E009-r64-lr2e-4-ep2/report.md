# E009-r64-lr2e-4-ep2

rank 64(용량 상단)

## 설정

| 키 | 값 |
|---|---|
| train | `True` |
| r | `64` |
| alpha | `64` |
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
| id | `E009-r64-lr2e-4-ep2` |

## 손실·토큰 정확도 (검증셋, 최적 체크포인트)

| 지표 | 이 실험 | E000 원래 모델 |
|---|---|---|
| eval_loss | 0.5326 | 0.8314 |
| eval_token_accuracy | 0.8553 | 0.7948 |
| best_step / total | 228 / 456 | — |
| 학습 시간(초) / 최대 VRAM(GB) | 3047.2 / 13.6 | — |
| 학습·검증 행 수 | 1824 / 225 | — |

| 그룹 | n | 이 실험 loss | E000 loss |
|---|---|---|---|
| school:중등 | 78 | 0.5145 | 0.8160 |
| school:초등 | 147 | 0.5425 | 0.8403 |
| subject:과학 | 66 | 0.4734 | 0.7664 |
| subject:국어 | 51 | 0.6218 | 0.9444 |
| subject:사회 | 43 | 0.5912 | 0.8911 |
| subject:수학 | 65 | 0.4840 | 0.7691 |

## 생성 평가 (앱과 같은 조건: llama-server · Q4_K_M · JSON 스키마)

| 셋 | 지표 | 이 실험 | E000 원래 모델 |
|---|---|---|---|
| val | format_ok | 0.9957 | 0.9826 |
| val | choice_match | 0.4512 | 0.2847 |
| val | kind_acc | 0.7787 | 0.7935 |
| val | evidence_iou | 0.3973 | 0.1193 |
| val | val_score | 0.5401 | 0.3922 |
| ood | format_ok | 1.0000 | 0.9794 |
| ood | kind_consistency | 0.9828 | 0.9544 |
| ood | banned_rate | 0.2234 | 0.7509 |
| ood | line_ref_rate | 0.0344 | 0.1298 |
| ood | dup_rate | 0.0000 | 0.0000 |
| ood | ood_score | 0.9313 | 0.7526 |

난이도별 보기 수 분포(2~5지) val: `{'high': [0, 0, 70, 159], 'mid': [0, 44, 116, 69], 'low': [93, 1, 65, 70]}` · ood: `{'high': [1, 0, 14, 82], 'mid': [1, 27, 54, 15], 'low': [68, 0, 14, 15]}`

## 그래프

![E009_curves](plots/E009_curves.png)
![E009_group_loss](plots/E009_group_loss.png)
![E009_loss](plots/E009_loss.png)
![E009_lr](plots/E009_lr.png)
![E009_token_acc](plots/E009_token_acc.png)
