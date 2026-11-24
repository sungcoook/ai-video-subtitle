# 비교 결과 (자동 생성: scripts/report.py)

판정 모델: gemma, qwen. 강의 없이 풀림은 우연 보정값(0 = 찍은 것과 같음, 낮을수록 좋음).

| 모델 | 기법 | 구간 | 목차 | 문항 | 빈 목차 | 강의 없이 풀림(평균) | 기준 대비 차 [95% CI] | 풀림(gemma) | 풀림(qwen) | 정답 혼자 최장 | 정답 길이 비 | 자막 겹침 차 | 확인 필요 | 목차당 초 | 최대 메모리 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| gemma | fixed | 26 | 26 | 72 | 0.0% | 74.6% | +16.0%p [+1.8, +31.6] | 71.0% | 78.3% | 36.1% | 1.07 | +0.40 | 15.3% | 199 | 7.7GB |
| gemma | twostage | 23 | 26 | 69 | 11.5% | 55.6% | -3.0%p [-19.8, +14.9] | 56.5% | 54.7% | 15.9% | 0.93 | +0.50 | 34.8% | 143 | 7.8GB |
| qwen | fixed | 25 | 26 | 73 | 3.8% | 58.7% | - | 59.5% | 57.8% | 34.2% | 1.16 | +0.35 | 42.5% | 194 | 9.4GB |
| qwen | twostage | 20 | 26 | 60 | 23.1% | 60.4% | +1.8%p [-13.5, +25.5] | 60.4% | 60.4% | 3.3% | 0.76 | +0.27 | 40.0% | 149 | 9.9GB |
| qwen_lora | fixed | 26 | 26 | 77 | 0.0% | 55.9% | -2.7%p [-18.6, +19.4] | 54.2% | 57.7% | 36.4% | 1.19 | +0.27 | 33.8% | 326 | 9.5GB |

## 세부

- **gemma / fixed**: 보기 수 {4: 48, 5: 24}, 정답 위치 {1: 18, 2: 22, 3: 16, 4: 12, 5: 4}, 확인 필요 사유 {'multiple_answers': 4, 'evidence_mismatch': 3, 'answer_mismatch': 3, 'duplicate_question': 2}
- **gemma / twostage**: 보기 수 {5: 69}, 정답 위치 {2: 23, 4: 23, 5: 23}, 확인 필요 사유 {'multiple_answers': 22, 'evidence_mismatch': 3, 'negative_question': 2, 'answer_mismatch': 1}
- **qwen / fixed**: 보기 수 {2: 1, 4: 25, 5: 47}, 정답 위치 {1: 12, 2: 18, 3: 12, 4: 22, 5: 9}, 확인 필요 사유 {'multiple_answers': 15, 'evidence_mismatch': 14, 'answer_mismatch': 5, 'banned_phrase': 2}
- **qwen / twostage**: 보기 수 {5: 60}, 정답 위치 {2: 20, 4: 20, 5: 20}, 확인 필요 사유 {'multiple_answers': 9, 'evidence_mismatch': 6, 'answer_mismatch': 5, 'banned_phrase': 5, 'no_answer': 1}
- **qwen_lora / fixed**: 보기 수 {2: 11, 3: 9, 4: 7, 5: 50}, 정답 위치 {1: 24, 2: 11, 3: 16, 4: 12, 5: 14}, 확인 필요 사유 {'multiple_answers': 17, 'no_answer': 4, 'evidence_mismatch': 3, 'answer_mismatch': 3}
