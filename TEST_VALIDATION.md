# 테스트 결과 신뢰성 감사

기준일: 2026-10-20. 이 문서는 테스트 실행 기록, 실행 환경 증거, Mock 여부를 구분한다. PASS 문구만으로 Python 환경이나 운영 환경 전체의 안전성을 추론하지 않는다. 감사 중 제품 기능·운영 DB·업로드/출력 자료·모델 파일은 삭제하거나 수정하지 않았다.

## 현재 재검증 — 지정 Conda Python

모든 Python 테스트와 실제 모델 smoke는 다음 인터프리터로 실행했다.

`C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe`

| 검증 | 결과와 성격 |
|---|---|
| `tests.test_checkpoints`, `test_batch_control` | 20개 통과. 일시중지·체크포인트 재개·프로세스 재오픈·큐 경합. 주 추론기는 합성/mock 모델이며 운영 모델 추론이 아님. `test_real_short_audio_preparation_matches_library_vad_mapping`은 합성 무음 WAV에 설치된 오디오/VAD 전처리를 사용하지만 음성 인식은 하지 않음. |
| `tests.test_reset_jobs` | 10개 통과. 임시 격리 DB/파일에서 확인·범위·실패 복구·ZIP lease·링크 방어를 검증. 운영 작업 초기화 아님. |
| `tests.test_segment_edits` | 6개 통과. 격리 저장소에서 저장·revision 충돌·병합/분할/추가·원본 보존·출력 gap 검증. |
| `tests.test_app` | 10개 통과. 격리 API/저장·Mock 추론 경로 및 짧은 합성 MP4 FFmpeg 렌더 포함. Whisper 추론 아님. |
| `tests.test_batch_download` | 8개 통과. 격리 ZIP/snapshot/다운로드/취소·만료 및 MP4 fixture 렌더·캐시 재사용 포함. |
| `tests.test_four_formats` | 9개 통과. 격리 DB 기반 TXT/SRT/VTT/SMI/저장 revision과 MP4용 SRT 확인. |
| `tests.test_worker_recovery`, `test_worker_render_limits` | 9개 통과. worker 상태 복구와 합성 fake FFmpeg의 크기/공간 초과 종료·partial 정리를 검증. |
| `tests.test_upload_guard` | 10개 통과. 작은 multipart 합성 입력, tempfile 격리 및 디스크 부족/전송 실패 정리. |
| `tests.test_ffmpeg_platform` | 3개 통과. OS 경로 선택 모의 검사. Linux 실행은 검증하지 않음. |
| **총 85개** | 위 11개 모듈 명령 한 번에서 모두 통과. 주입된 실패 경로 때문에 ERROR 로그가 출력된 테스트가 있으나 unittest 결과는 `OK`. |

별도로 기존 `test_runs/stage3-small-smoke-20261020/clip.mp4`(2,235,418 B, 보고 길이 5.013초)를 수정하지 않고 `WhisperModel` 실제 smoke를 1회 수행했다. 같은 Conda Python에서 로컬 `models/small`, CPU, 설정된 4 thread, `local_files_only=True`로 로딩 1.841초, 추론 2.757초, 결과 구간 1개, 실제 compute type `int8_float32`였다. 음성 인식이 동작한다는 짧은 smoke일 뿐 정답 전사와의 비교·정확도 판정이 아니다. 실제 모델의 Worker API 흐름이나 Whisper 기반 체크포인트 일시중지/재개는 이번에 실행하지 않았다.

실행 명령:

```powershell
& 'C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe' -m unittest tests.test_checkpoints tests.test_batch_control tests.test_reset_jobs tests.test_segment_edits tests.test_app tests.test_batch_download tests.test_four_formats tests.test_worker_recovery tests.test_worker_render_limits tests.test_upload_guard tests.test_ffmpeg_platform -v
```

## 결과 분류

### 실행되어 통과한 것으로 확인되는 테스트

- 위 85개는 현재 지정 인터프리터에서 재실행한 결과이며 가장 강한 현재 회귀 근거다. 합성 DB/파일은 격리되어 있고 실제 FFmpeg 검사는 짧은 기존 fixture에 한정했다.
- 저장소의 과거 `test_runs/*/report.json`, `server.log`, `chrome.log` 및 README/NEXTSTEP의 과거 수치는 그 보고서에 적힌 assertion/결과가 기록된 사실까지만 유효하다. 실행 명령·Python 경로가 보존되지 않은 보고서는 환경을 **확인 불가**로 분류한다. 과거 112/167개 집계는 당시 기록이지 현재 Conda에서 재현한 집계가 아니다.
- `test_runs/stage3-small-smoke-20261020/report.json`은 small CPU/int8 추론 결과를 담지만 Python executable·패키지 버전·원본 stdout이 없어 당시 실행 환경은 **확인 불가**다. 이번 별도 5초 smoke에 한해 Conda 경로가 확인됐다.

### 의존성 등으로 실행하지 못했던 테스트

- 이전 기본 Python은 `C:\Users\40053511\AppData\Local\Programs\Python\Python312\python.exe`였다. 실제 수집 오류는 `ModuleNotFoundError: No module named 'fastapi'`이며 `tests.test_upload_guard`, `tests.test_batch_download`가 import 단계에서 중단됐다. 당시 `backend.app.main` import는 `ModuleNotFoundError: No module named 'av'`, 다른 실행은 NumPy/FastAPI 누락으로 중단된 기록이 있다. 이는 그 인터프리터에 대한 차단이지 프로젝트 전체의 실행 불가가 아니었다.
- 지정 Conda Python에는 `fastapi`, `starlette`, `av`, `numpy`, `faster_whisper`, `uvicorn`, `httpx`, `multipart`, `psutil`이 설치되어 있음을 import spec으로 확인했다. 임의 설치/변경 없이 위 85개 테스트를 실행했다.
- 과거 Chrome 자동화 중 API 서버가 의존성 부족으로 기동하지 못한 경우는 BLOCKED다. 다른 과거 JSON 보고서에 PASS가 기록되어 있어도 실행 환경·브라우저 버전이 남지 않았다면 현재 재검증으로 간주하지 않는다. Chrome 94 실기는 확인하지 않았다.

### Mock에서는 통과했지만 실제 환경 검증이 필요한 항목

- 체크포인트·중지/재개·재시작 테스트의 Transcribe 구현은 합성/mock 모델이다. 큐/상태/원시 prefix 경계와 저장 복구를 검증하지만 실제 faster-whisper/CTranslate2가 같은 품질·자원으로 재개되는지 증명하지 않는다.
- 모델 라우팅/CPU-int8/캐시 테스트는 constructor mock의 인자와 선택을 검사한다. 이번 small smoke에서만 실제 CPU와 `int8_float32`를 확인했다. Medium/Large/Turbo, 장시간 RAM 증가, 실제 한국어 정확도 및 음성 길이 초과 시각 문제는 미검증이다.
- 단위/API의 DB·파일 검증은 임시 격리 저장소를 사용한다. 브라우저 UI, 업무망 배포, 실제 디스크 고갈·전원 장애·대용량 스트레스, Chrome 94, Linux/Podman은 이번에 검사하지 않았다.

## 결론

현재 유효한 회귀 범위는 지정 Conda에서 재실행한 85개 격리 테스트와 별도 5초 실제 small 모델 smoke다. 과거 기록은 assertion 결과로 보존하되, 실행 환경 추적 정보가 없으면 환경 확인 불가로 둔다. Mock PASS를 실제 모델 통합·품질 PASS로 확장하지 않는다. 앞으로 Python 검사는 위 Conda executable을 명시하며 장시간/대형 모델 검사는 별도 필요가 있을 때만 한다.
