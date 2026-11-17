# E002-r16-lr2e-4-ep3

학습 길이: 3 epoch, 검증 손실 최저 체크포인트 선택(과적합 시점 확인)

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
| epochs | `3` |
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
| id | `E002-r16-lr2e-4-ep3` |

## 손실·토큰 정확도 (검증셋, 최적 체크포인트)

| 지표 | 이 실험 | E000 원래 모델 |
|---|---|---|
| eval_loss | 0.5353 | 0.8314 |
| eval_token_accuracy | 0.8541 | 0.7948 |
| best_step / total | 228 / 684 | — |
| 학습 시간(초) / 최대 VRAM(GB) | 4486.6 / 13.25 | — |
| 학습·검증 행 수 | 1824 / 225 | — |

| 그룹 | n | 이 실험 loss | E000 loss |
|---|---|---|---|
| school:중등 | 78 | 0.5170 | 0.8160 |
| school:초등 | 147 | 0.5452 | 0.8403 |
| subject:과학 | 66 | 0.4735 | 0.7664 |
| subject:국어 | 51 | 0.6224 | 0.9444 |
| subject:사회 | 43 | 0.5954 | 0.8911 |
| subject:수학 | 65 | 0.4892 | 0.7691 |

## 생성 평가 (앱과 같은 조건: llama-server · Q4_K_M · JSON 스키마)

| 셋 | 지표 | 이 실험 | E000 원래 모델 |
|---|---|---|---|
| val | format_ok | 0.9957 | 0.9826 |
| val | choice_match | 0.4396 | 0.2847 |
| val | kind_acc | 0.7802 | 0.7935 |
| val | evidence_iou | 0.3691 | 0.1193 |
| val | val_score | 0.5274 | 0.3922 |
| ood | format_ok | 1.0000 | 0.9794 |
| ood | kind_consistency | 0.9725 | 0.9544 |
| ood | banned_rate | 0.2852 | 0.7509 |
| ood | line_ref_rate | 0.0481 | 0.1298 |
| ood | dup_rate | 0.0000 | 0.0000 |
| ood | ood_score | 0.9098 | 0.7526 |

난이도별 보기 수 분포(2~5지) val: `{'high': [3, 0, 73, 153], 'mid': [1, 60, 103, 65], 'low': [91, 3, 76, 59]}` · ood: `{'high': [1, 0, 19, 77], 'mid': [2, 35, 42, 18], 'low': [64, 0, 18, 15]}`

## 그래프

![E002_curves](plots/E002_curves.png)
![E002_group_loss](plots/E002_group_loss.png)
![E002_loss](plots/E002_loss.png)
![E002_lr](plots/E002_lr.png)
![E002_token_acc](plots/E002_token_acc.png)
