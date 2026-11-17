# E006-r16-lr2e-4-ep2-neft5

NEFTune 임베딩 노이즈 alpha 5(일반화)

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
| epochs | `2` |
| scheduler | `cosine` |
| warmup | `0.05` |
| weight_decay | `0.0` |
| batch | `1` |
| grad_accum | `8` |
| max_seq | `2048` |
| neftune | `5` |
| train_limit | `0` |
| seed | `3407` |
| loraplus_ratio | `None` |
| exclude_subject | `None` |
| neg_oversample | `1` |
| eval_every | `38` |
| id | `E006-r16-lr2e-4-ep2-neft5` |

## 손실·토큰 정확도 (검증셋, 최적 체크포인트)

| 지표 | 이 실험 | E000 원래 모델 |
|---|---|---|
| eval_loss | 0.5333 | 0.8314 |
| eval_token_accuracy | 0.8548 | 0.7948 |
| best_step / total | 228 / 456 | — |
| 학습 시간(초) / 최대 VRAM(GB) | 2997.3 / 13.25 | — |
| 학습·검증 행 수 | 1824 / 225 | — |

| 그룹 | n | 이 실험 loss | E000 loss |
|---|---|---|---|
| school:중등 | 78 | 0.5157 | 0.8160 |
| school:초등 | 147 | 0.5428 | 0.8403 |
| subject:과학 | 66 | 0.4715 | 0.7664 |
| subject:국어 | 51 | 0.6185 | 0.9444 |
| subject:사회 | 43 | 0.5951 | 0.8911 |
| subject:수학 | 65 | 0.4876 | 0.7691 |

## 생성 평가 (앱과 같은 조건: llama-server · Q4_K_M · JSON 스키마)

| 셋 | 지표 | 이 실험 | E000 원래 모델 |
|---|---|---|---|
| val | format_ok | 0.9957 | 0.9826 |
| val | choice_match | 0.4279 | 0.2847 |
| val | kind_acc | 0.7991 | 0.7935 |
| val | evidence_iou | 0.3708 | 0.1193 |
| val | val_score | 0.5303 | 0.3922 |
| ood | format_ok | 1.0000 | 0.9794 |
| ood | kind_consistency | 0.9691 | 0.9544 |
| ood | banned_rate | 0.2680 | 0.7509 |
| ood | line_ref_rate | 0.0515 | 0.1298 |
| ood | dup_rate | 0.0206 | 0.0000 |
| ood | ood_score | 0.9073 | 0.7526 |

난이도별 보기 수 분포(2~5지) val: `{'high': [2, 0, 75, 152], 'mid': [0, 57, 105, 67], 'low': [85, 0, 80, 64]}` · ood: `{'high': [0, 0, 22, 75], 'mid': [0, 31, 49, 17], 'low': [61, 0, 23, 13]}`

## 그래프

![E006_curves](plots/E006_curves.png)
![E006_group_loss](plots/E006_group_loss.png)
![E006_loss](plots/E006_loss.png)
![E006_lr](plots/E006_lr.png)
![E006_token_acc](plots/E006_token_acc.png)
