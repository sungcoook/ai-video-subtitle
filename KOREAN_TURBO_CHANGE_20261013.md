# 한국어 특화 Turbo 교체 완료

## 적용

- 새 Turbo: ghost613/faster-whisper-large-v3-turbo-korean. 기본 경로는 프로젝트 models/whisper-large-v3-turbo-korean-ct2. 선택적으로 SUBTITLE_MODEL_TURBO에 프로젝트 기준 상대 경로 또는 절대 경로 지정 가능.
- Small/Medium/Large 저장소와 경로 유지. Large는 일반 Systran/faster-whisper-large-v3.
- 기존 일반 Turbo(mobiuslabsgmbh/faster-whisper-large-v3-turbo)의 파일/캐시 유지. 과거 결과는 기존 일반 Turbo로 표시하고 재시도도 동일한 모델을 사용.
- 버튼은 ‘Turbo’와 기존 크기 유지. 툴팁 ‘한국어 특화 파인튜닝 · Large-v3 Turbo 기반’. 결과 모델 정보는 과거/새 모델을 구분하고 정확한 repo/revision을 툴팁에 표시.
- CPU, compute_type=int8, cpu_threads=4, local_files_only=True 유지. language=ko, task=transcribe 명시. 실제 CPU 실행 형식은 CTranslate2의 int8_float32.
- 파일 누락·불완전 또는 로딩 실패를 명확하게 표시. 기존 Turbo/다른 모델로 대체하거나 다시 다운로드하지 않음. 모델 캐시는 이름뿐 아니라 repo·경로·파일 상태로 구분.
- 새 작업만 기존 model DB 필드에 정확한 repo ID 기록. API 별칭은 기존 호환 유지, model_repo/model_revision 추가. revision/실행 옵션은 outputs/model_metadata에 추가 기록. DB 컬럼 추가·기존 행 수정·과거 결과 덮어쓰기 없음.

출처: [CTranslate2 모델](https://huggingface.co/ghost613/faster-whisper-large-v3-turbo-korean), [한국어 파인튜닝 원본 카드](https://huggingface.co/ghost613/whisper-large-v3-turbo-korean). 음성 인식/전사 모델에 적합함을 카드와 실제 한국어 추론으로 확인했습니다.

## 파일 완전성

6개 파일 모두 존재·비어 있지 않음·JSON 파싱 정상. HF 로컬 다운로드 메타데이터의 해시와 각 파일 해시 일치. 모든 파일 revision 동일: 24ac9326be16e128adb4c855f5a91cf457deb856.

| 파일 | 바이트 |
|---|---:|
| model.bin | 3,235,743,489 |
| config.json | 2,464 |
| tokenizer.json | 2,710,337 |
| tokenizer_config.json | 282,843 |
| preprocessor_config.json | 340 |
| vocabulary.json | 1,068,114 |

검증 보고서: test_runs/korean-turbo-20261013-145349/integrity.json. 다시 다운로드하지 않았습니다.

## 실제 오프라인 비교

기존 test_video.mp4의 처음 20초를 새 시험 폴더에 스트림 복사했습니다. 동일 clip, CPU 4 threads/int8, ko/transcribe, beam_size=5, VAD, word_timestamps=True 조건입니다. 한국어 모델은 실제 FastAPI 업로드 → Turbo 작업 시작 → Worker 추론 → 5초 목표 후처리 → 편집/저장/네 파일 다운로드까지 검증했습니다. 기존 모델은 같은 clip을 직접 추론하여 비교했습니다.

| 모델 | 로딩 시간 | 전사 시간 | Whisper 원본 구간 수 |
|---|---:|---:|---:|
| 기존 일반 Turbo | 14.51초 | 11.02초 | 4 |
| 한국어 특화 Turbo | 21.24초 | 30.29초 | 2 |

새 모델 작업은 최종 4개 자막 구간을 생성했습니다. 5초 후처리·타임스탬프·AI 원문 보존·수정 저장·TXT/SRT/VTT/SMI 다운로드 일치 확인. 새 작업 모델 repo와 revision 기록 확인.

공백 제거 후 두 전사 결과의 문자열 유사도는 약 92.7%입니다. 정답 자막이 없어 WER/CER/정확도나 개선을 주장하지 않습니다. 한 번의 짧은 구간 비교이며 이번 환경에서 새 모델의 로딩/전사가 더 느렸습니다. 파일 캐시/현재 PC 부하에 따라 시간은 달라질 수 있습니다.

환경 변수로 HF/Transformers 오프라인을 적용하고 추론 시험에서는 외부 socket 연결도 차단했습니다. Windows 이벤트 루프의 내부 루프백만 허용했습니다. 검증 결과: test_runs/korean-turbo-comparison-20261013-150403/comparison.json. 원문/수정본·구형 모델 결과는 동일 시험 폴더에 별도 저장. 원본 영상 해시, 기존 result, 두 Turbo 모델 파일 크기/수정 시각 불변 확인.

## 집중 테스트

- 모델 경로/이력/실패/오프라인 생성 옵션/Small·Medium·Large 유지 테스트 7개 통과.
- 기존 작업·분할 회귀 16개 통과. 한국어 모델 7개+네 형식 API/출력 9개 합계 16개 추가 통과. 실패 상황의 controlled RuntimeError 로그는 예상된 테스트 오류.
- 모델 UI 집중 Chrome 5개 그룹 통과: 네 버튼 선택·정확한 저장소·Turbo 설명·Large 설명·과거/새 결과·32px 높이·레이아웃. 실제 추론 재실행 없음. test_runs/korean-turbo-ui-20261013-150922/report.json.
- 전체 브라우저 회귀와 장시간 영상 추론은 반복하지 않음. 새 패키지 설치 없음. faster-whisper 1.2.1 유지.

## 변경 파일 / Git 반영 범위

backend/app/config.py, backend/app/worker.py, backend/app/main.py, backend/app/store.py, frontend/app.js, tests/test_app.py, tests/test_korean_turbo.py, tests/korean_turbo_integration.py, tests/korean_turbo_browser.py, README.md, DEPLOYMENT.md, DEVELOPMENT_STATUS.md, 본 문서.

.gitignore 및 기존 모델/캐시는 변경하지 않았습니다. 모델·data·outputs·test_runs·result는 기존 제외 설정 유지. Git 초기화·커밋·푸시 미실행. 소스/재시작 전 DB 백업: backups/before-korean-turbo-20261013-145521/.

재시작한 실제 http://127.0.0.1:8000의 config 응답에서 새 Turbo repo와 4개 모델 준비 상태 확인. 현재 운영 DB와 재시작 직전 백업의 전체 논리 덤프가 같아 기존 행/스키마 불변 확인. 서버는 HF/Transformers 오프라인 환경으로 실행 중이며 Chrome Ctrl+F5 후 새 Tooltip/모델 연결을 확인할 수 있습니다.

권장 커밋 메시지: `feat: route Turbo to offline Korean-finetuned Whisper with model provenance`
