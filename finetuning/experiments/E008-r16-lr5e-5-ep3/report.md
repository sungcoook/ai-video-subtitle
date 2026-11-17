# E008-r16-lr5e-5-ep3

학습률 1/4(탐색 하단), 3 epoch

## 설정

| 키 | 값 |
|---|---|
| train | `True` |
| r | `16` |
| alpha | `16` |
| dropout | `0.0` |
| rslora | `False` |
| targets | `['q_proj', 'k_proj', 'v_proj', 'o_proj', 'gate_proj', 'up_proj', 'down_proj']` |
| lr | `5e-05` |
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
| id | `E008-r16-lr5e-5-ep3` |

## 손실·토큰 정확도 (검증셋, 최적 체크포인트)

| 지표 | 이 실험 | E000 원래 모델 |
|---|---|---|
| eval_loss | 0.5338 | 0.8314 |
| eval_token_accuracy | 0.8546 | 0.7948 |
| best_step / total | 456 / 684 | — |
| 학습 시간(초) / 최대 VRAM(GB) | 4476.8 / 13.25 | — |
| 학습·검증 행 수 | 1824 / 225 | — |

| 그룹 | n | 이 실험 loss | E000 loss |
|---|---|---|---|
| school:중등 | 78 | 0.5156 | 0.8160 |
| school:초등 | 147 | 0.5438 | 0.8403 |
| subject:과학 | 66 | 0.4736 | 0.7664 |
| subject:국어 | 51 | 0.6206 | 0.9444 |
| subject:사회 | 43 | 0.5925 | 0.8911 |
| subject:수학 | 65 | 0.4878 | 0.7691 |

## 생성 평가 (앱과 같은 조건: llama-server · Q4_K_M · JSON 스키마)

| 셋 | 지표 | 이 실험 | E000 원래 모델 |
|---|---|---|---|
| val | format_ok | 1.0000 | 0.9826 |
| val | choice_match | 0.4725 | 0.2847 |
| val | kind_acc | 0.7841 | 0.7935 |
| val | evidence_iou | 0.4273 | 0.1193 |
| val | val_score | 0.5613 | 0.3922 |
| ood | format_ok | 1.0000 | 0.9794 |
| ood | kind_consistency | 0.9794 | 0.9544 |
| ood | banned_rate | 0.1512 | 0.7509 |
| ood | line_ref_rate | 0.0344 | 0.1298 |
| ood | dup_rate | 0.0206 | 0.0000 |
| ood | ood_score | 0.9433 | 0.7526 |

난이도별 보기 수 분포(2~5지) val: `{'high': [0, 0, 67, 163], 'mid': [0, 53, 120, 57], 'low': [107, 4, 67, 52]}` · ood: `{'high': [1, 0, 7, 89], 'mid': [2, 46, 37, 12], 'low': [70, 4, 11, 12]}`

## 그래프

![E008_curves](plots/E008_curves.png)
![E008_group_loss](plots/E008_group_loss.png)
![E008_loss](plots/E008_loss.png)
![E008_lr](plots/E008_lr.png)
![E008_token_acc](plots/E008_token_acc.png)
