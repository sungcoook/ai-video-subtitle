# 정수 진행률·실제 처리 단계 개선

소수점 없이 1% 단위로 표시합니다. 새 서버 진행률이 2%에서 18%로 증가하면 화면은 3,4,…,18%로 순서대로 이동합니다. 확인된 새 목표를 초과하거나 아직 모르는 진행률을 예측하지 않습니다. 서버에서 새 자막 구간이 반환되지 않으면 숫자는 마지막 확인 값에 머뭅니다.

## 안전한 적용 순서

- 작업 시작 시 긴 영상이 processing/18.55% 상태임을 확인. 운영 서버와 worker를 중단하거나 재시작하지 않았습니다.
- 먼저 서버와 호환되는 프론트엔드 작업과 별도 시험 서버 검증 진행.
- 기존 긴 작업 7e8000ad3ccf43a2b8bb5ee1bfc172f2의 completed/100% 확인 후 정확한 단계 전달을 worker/API에 추가.
- 다른 추론과 queued/rendering MP4가 없는 상태를 재확인하고 DB를 읽기 전용 백업한 뒤 서버 재시작.
- 재시작 전후 DB의 전체 논리 내용과 스키마가 동일함을 확인. 완료된 기존 영상 결과 보존.

## 표시 및 처리 단계

| 단계 | 실제 실행 경계 |
|---|---|
| 모델 로딩 · 오프라인 CPU/int8 | Worker가 선택한 모델을 준비하는 구간. 캐시된 모델은 재사용. |
| 음성 분석 · 디코딩 / VAD | transcribe 초기 호출의 오디오 준비/분석 구간. |
| 한국어 자막 인식 | 생성된 Whisper 세그먼트 generator를 순차 소비하는 구간. |
| 자막 구간 정리 · 결과 저장 | 기존 후처리와 Store.complete 저장 구간. |
| 자막 생성 · 결과 저장 완료 | 실제 완료 상태가 확인된 이후. |

모델 준비/분석/인식 단계를 시간 추정으로 배정하지 않습니다. Worker의 실행 위치에서 메모리에 processing_phase/phase_started/progress_updated를 기록하고 GET batch/SSE 응답에 추가합니다. DB 컬럼이나 기존 작업 데이터는 변경하지 않습니다. 매우 짧은 단계는 기존 1초 SSE 간격 사이에 끝나 화면에서 보이지 않을 수 있습니다. 일부 오래된 서버 응답에 단계 정보가 없을 때는 초기 처리 그룹으로 묶어 표시하며 개별 단계를 단정하지 않습니다.

현재 영상의 전체 경과 시간, 현재 단계 경과 시간, 실제 마지막 진행률 갱신 후 경과 시간을 표시합니다. 첫 세그먼트 전에는 ‘첫 구간 결과 대기’를 표시합니다. 서버 응답 유지와 연결 확인 상태를 구분하며, 서버 응답만으로 추론 스레드의 정상 진행을 보장한다고 표시하지 않습니다.

기존 추론 구간/언어/모델/타임스탬프/CPU 스레드/INT8 설정과 SSE 주기는 유지합니다. 더 자주 갱신하려고 영상을 인위적으로 분할하거나 재추론하지 않습니다. 단계 기록은 가벼운 메모리 상태 갱신이며 1% 순차 표시는 브라우저에서만 수행합니다. 활동 점의 장식 애니메이션은 reduced-motion 설정을 따릅니다. 백그라운드 탭에서는 확인된 최신 값으로 바로 맞춥니다.

시작된 작업에서는 이미 비활성화돼 있던 업로드 영역을 접어 단계·진행·영상 목록의 공간을 확보하고 선택 모델/시간 설정은 유지합니다. ‘새 작업’을 선택하면 업로드 영역이 다시 표시됩니다.

## 검증

- worker/API/기존 작업 테스트 11개 통과. 실제 코드 경계의 model_loading→audio_analysis→transcription→saving→completed 순서, 실패가 100%/완료로 표시되지 않음, phase가 DB에 저장되지 않음, 기존 업로드/순차 처리/진행/저장/복구/MP4 동작 확인. 제어된 가짜 모델을 사용했으며 새 실제 장시간 추론은 시작하지 않았습니다.
- Chrome 화면 검증 8개 그룹 통과. 2→18 사이 3~17을 모두 관찰, 확인된 18에서 유지, 실제 상태 데이터 불변, 완료 전 99%/실제 완료 후 100%, 실제 단계 매핑, 경과 시간·연결 끊김 안내, 5개 해상도, 실패/새 작업 전환/업로드 복원, JS 오류 없음.
- 결과: test_runs/progress-ui-20261013-155234/report.json 및 화면 이미지. 테스트 서버/브라우저는 별도 root·8765·9233 사용.
- 검증 중 발견한 프론트엔드 초기화 누락은 백업에서 복구했고, 최종 app.js는 renderProgress와 setConnected 연결 외 기존 함수/편집 코드를 보존했음을 백업 비교로 확인.
- 원본 영상, result, 모델 캐시, 완료 결과 보존. 패키지 설치·Git 작업 없음.

## 파일 및 확인 방법

frontend/index.html, frontend/app.js, frontend/progress-status.js, frontend/progress-status.css, backend/app/worker.py, backend/app/main.py, tests/test_progress_phases.py, tests/progress_status_browser.py, README.md, DEVELOPMENT_STATUS.md 및 본 문서.

소스/재시작 전 DB 백업: backups/before-progress-ui-20261013-152849/. 현재 서버 http://127.0.0.1:8000 실행 중. Chrome Ctrl+F5 후 새 작업에서 확인합니다. 기존 긴 영상은 완료된 결과로 보존됩니다.

```powershell
& 'C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe' -B -X utf8 -m unittest tests.test_progress_phases tests.test_app -v
& 'C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe' -B -X utf8 -m tests.progress_status_browser
```
