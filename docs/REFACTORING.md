# 동작 보존 리팩토링 — 현재 범위와 검증

기준일: 2026-10-23 (Asia/Seoul). 공식 소스는 `bangul-subtitle-windows/`다.
시작 기준은 `b69106b`, Git clean, Windows unittest 127개 중 126 PASS/1 SKIP다.
아래 표는 현재 완료 범위다. 실제 구현 전 특성화 테스트를 통과시킨 뒤 각 단계를 검증한다.

## 단계와 현재 상태

| 단계 | 상태 | 적용 범위 |
|---|---|---|
| 0 검증 기반 | 완료 · 133 PASS/1 SKIP | 검사 기반 정리 완료: 자체 포함 CDP, 테스트 의존성 명시, 자막 출력·파일명·API 스키마·과거 모델 특성화, FFmpeg 없이 편집·출력 검사 실행 |
| 1 공통 계층 | 완료 · 134 PASS/1 SKIP | 공통 예외와 자막 직렬화 분리 완료. store의 기존 import·pickle 경로, 예외 상태·문구, 출력 바이트를 유지하며 이동한 2개 클래스·5개 함수의 AST 일치를 확인함 |
| 2 모델 경로 | 완료 · 134 PASS/1 SKIP | Turbo 가드 뒤 비활성 Qwen 로딩 분기 정리 완료. 과거 Qwen 체크포인트·모델 이력·파일과 설치 의존성은 유지하며 모델 문서의 현재/과거 설명을 구분함 |
| 3 API 조립 | 완료 · 134 PASS/1 SKIP | 조회·SSE·ZIP의 API 8개 등록 책임 분리 완료. 각 처리 본문은 AST가 동일하며 기존 요청 DTO·등록 순서·미들웨어와 수명 주기를 유지함 |
| 4 저장 처리 | 완료 · 141 PASS/1 SKIP | 자막 완료 검증·분할 준비를 순수 보조 함수로 분리 완료. 추가한 7개 특성화로 오류 우선순위·중지·원본 불변·요청 등록 실패의 전체 롤백·audit 실패 대체 동작을 확인함 |
| 5 파일 처리 | 완료 · 148 PASS/1 SKIP | 업로드 바이트 계수와 ZIP 확인 계획을 보조 모듈로 분리 완료. 거부된 파일도 요청 누적 용량에 포함하는 기존 동작, 부분 성공·실패 정리·공간 검사 순서·계획 해시와 파일 순서를 7개 특성화로 검증함 |
| 6 분석 실행 | 완료 · 152 PASS/1 SKIP | 분석의 고정 입력 검사·생성/계측·결과 게시 단계를 보조 메서드로 분리 완료. 추가 4개 검사로 phase 순서·계측 차이·종료 재큐잉·입력 변경 시 게시 취소를 확인했으며 분석 Chrome 38개도 재통과함 |
| 7 브라우저 상태 | 특성화 유지 · 제품 분리 보류 | 변경 전 19개 UI 값을 확인하는 Node 3개 특성화만 유지한다. 최종 파형 프레임 검사 실패로 UI 계산 모듈 분리는 되돌려 제품 app.js·index.html을 시작 기준과 동일하게 유지했다. |
| 8 작업 실행 | 완료 · 157 PASS/1 SKIP | 공통 예외·출력, API 등록, 완료 저장 준비, 업로드·ZIP 계획, 분석 실행과 추론 작업 본문을 순서대로 분리했다. UI 제품 분리는 최종 파형 검증 문제로 되돌렸으며 19개 계산 특성화는 유지한다. |

## 검증 환경과 한계

- Windows Python 3.12.10, FastAPI 0.143.0, Pydantic 2.14.1, faster-whisper 1.2.1, CTranslate2 4.8.3, httpx 0.28.1.
- 현재 전체 unittest 158개 중 157 PASS/1 SKIP. FFmpeg/libass 실행 파일이 없어 실제 MP4 렌더는 스킵한다. 자막 편집·네 형식 출력 검사는 별도 테스트로 실행한다.
- 초기 브라우저 기준선: 분석 38개·검수 69개·파형 36개 통과, JavaScript 예외 0. 격리 합성 영상·별도 Chrome 프로필을 사용했다. 후속 단계의 실제 재실행 결과는 관련 기술 문서와 전달 보고를 따른다.
- 운영 DB·영상·사전·가중치·서버를 변경하거나 재시작하지 않는다. 모델 교체·프롬프트 변경·처리 병렬화·UI 재설계·성능 최적화는 범위 밖이다.
- 실제 한국어 ASR·LLM 의미 품질, 장시간 부하, 새 PC 전체 다운로드, Chrome 94·Rocky Linux 검증은 이번 리팩토링의 합격으로 주장하지 않는다.

## 보존할 계약

- API 경로·요청 스키마·오류 타입/메시지·등록 순서와 토큰/Origin/Host 검사를 유지한다.
- TXT의 UTF-8 BOM, SRT/VTT/SMI의 줄바꿈·이스케이프·시각·CP949 실패와 파일명을 고정한 synthetic golden fixture를 비교한다.
- 원본 인식·revision·분석 요청의 트랜잭션, 확정 디코딩 창·재개 위치·모델 호출 인자를 유지한다.
- 과거 Qwen·Komix·Small 결과와 Qwen 체크포인트 검사를 유지한다. Qwen 전체 파일·패키지 제거는 현재 검증된 범위에 포함하지 않는다.
- 이전 v1 분석, 정수 ms 기반 v2·km101·영상별 ZIP 계약을 유지한다. 원본/저장 대본을 혼합하지 않는다.
- 동적 UUID·시각은 테스트에서 고정하고, ZIP은 항목 순서·이름·압축 해제한 파일 내용을 비교한다.

## 실행과 전달

테스트 설치·재현 명령은 [검증 안내](../TEST_VALIDATION.md)를 따른다. 각 단계는 해당 문서와 이 표를 같은 커밋에서 갱신한다.
검증한 변경 파일만 명시적으로 stage하고 원격 변경을 확인한 뒤 일반 push한다. 강제 push하지 않는다.

## 남겨 둔 변경 후보

UI 계산 제품 분리는 위 최종 검증 근거로 보류했다. 실제 FFmpeg/libass 실행 검증이 없어 렌더 프로세스·실패 정리의 추가 분리는 진행하지 않았다. 기존 렌더 함수 본문은 AST가 같다. Qwen 전체 파일 제거·설치 패키지 축소·큰 상태 머신 재작성도 포함하지 않는다.

## 최종 검증에서 제외한 UI 분리

UI 계산 모듈 분리 단계는 초기 Node 3개·브라우저 143개를 통과했으나,
최종 추적 소스 복사본의 파형 검사에서는 프레임 값의 단조 증가 검사가 세 번 실패했다.
실제 관측 예는 목표 75에서 표시 값 50 → 49.473 → 증가였다.
기존 `file-waveforms.js`의 바이트는 시작 기준 `b69106b`와 같으며,
업데이트 시각 100ms·프레임 시각 99ms를 통제하면 변경 전후 모두 50 → 49.884가 된다.
변경 전 제품 소스에 동일 검사 도구를 적용한 일반 Chrome 검사는 두 번 36개를 통과했다.
이는 기존 시각 경계 취약점을 확인한 것이며, UI 분리와 실패 빈도의 관계를 완전히 규명한 것은 아니다.

안전한 최종 범위를 위해 `frontend/app.js`·`frontend/index.html`을 시작 기준 바이트로 되돌리고
추가했던 `state-values.js`를 제거했다. Node 3개의 변경 전 19개 계산 특성화는 원래 UI 함수에 적용한다.
되돌린 제품의 전체 unittest 158개 중 157 PASS/1 SKIP, Node 3개 및 파형 Chrome 36개를 통과했다.
파형 시각 계산 자체는 수정하지 않았다. UI 제품 분리를 완료했다고 보지 않으며, 시각 경계 문제는 별도 판단 대상이다.

제한된 실행 권한의 최종 unittest 시도는 150초 시간 초과였다. 같은 추적 소스와 의존성을 사용한
기존 검증 권한의 재실행에서는 158개 중 157 PASS/1 SKIP였다. 시간 초과 시도를 통과 수에 포함하지 않는다.

## 최종 추적 소스 재검증

제품 소스 검증 기준은 `b46a833`이다. Git 추적 파일만 새 폴더에 추출하고
`.gitattributes`의 Windows BAT CRLF 규칙을 적용했다. 사전 `.state`나 과거 상위 소스가 없는 상태에서 실행했다.
이후 전달 문서만 갱신하며 제품 소스와 테스트는 같다.

| 검사 | 실제 결과 |
|---|---|
| Windows unittest | 158개: 157 PASS, 1 SKIP, 실패 0 |
| Node UI 계산 특성화 | 3 PASS, 변경 전 19개 입력/결과 비교 |
| Chrome 분석 / 검수 / 파형 | 38 / 69 / 36개 PASS, JavaScript 예외 0 |
| Python / frontend JavaScript 구문 | 73 / 14개 PASS |
| 소스 체크섬 | 134개 항목 일치, SHA256SUMS를 포함한 소스 135개 |
| 화면 정적 파일 | 전체 frontend 파일이 시작 기준과 바이트 동일 |
| 실제 실행본 | 소스 135개 해시 일치, 올바른 경로에서 backend import와 기존 예외 import 호환 확인 |
| 실행 사용자 파일 | 소스 갱신 전후 2,483개 파일의 크기·수정 시각 동일, DB·CSV는 해시도 동일 |

이 최종 통과 결과는 앞서 기록한 파형 실패 시도와 기존 시각 경계 취약점을 삭제하거나 해결했다는 뜻이 아니다.
실제 MP4 렌더의 1 SKIP는 FFmpeg/libass 부재 때문이다. 렌더 본문은 시작 기준과 AST가 같다.
실제 ASR·LLM 품질, 장시간 부하, 새 PC 전체 설치와 다운로드는 실행하지 않았다.
운영 서버를 시작하거나 재시작하지 않았고, 실제 추론·DB migration은 수행하지 않았다.

## 단계별 주요 변경 파일

경로는 공식 앱 `bangul-subtitle-windows/` 기준이다. 공통 예외 import를 변경한 관련 모듈의 전체 목록은 각 커밋에서 확인한다.

| 단계 | 주요 파일 | 결과 |
|---|---|---|
| 검증 기반 | `requirements-test.txt`, `tests/support/*`, `tests/run_*_browser.py`, `tests/test_behavior_baseline.py`, `tests/test_waveforms.py`, `tests/fixtures/behavior_baseline.json` | 독립 실행 도구와 바이트·스키마·과거 결과 특성화. FFmpeg 의존 렌더와 자막 편집/출력 검사를 분리 |
| 공통 계층 | `backend/app/errors.py`, `subtitle_exports.py`, `store.py`, 관련 예외 import 모듈 | 오류 클래스·자막 직렬화 분리, 기존 store import·pickle 경로 보존 |
| 모델 경로 | `backend/app/config.py`, `worker.py`, 루트 `docs/MODELS.md` | Turbo 가드 이후 도달 불가능한 새 Qwen 로딩 분기만 정리. Qwen 파일·체크포인트와 runtime 의존성 유지 |
| API 조립 | `backend/app/batch_routes.py`, `batch_download_routes.py`, `main.py` | 조회·SSE·ZIP의 8개 등록 책임 분리. 처리 본문·경로·요청 DTO·등록 순서 보존 |
| 자막 저장 준비 | `backend/app/subtitle_results.py`, `store.py`, `tests/test_completion_contract.py` | 검증/준비를 분리하되 원본·revision·분석 요청 트랜잭션과 ValueError 변환 범위 보존 |
| 업로드 / ZIP 계획 | `backend/app/upload_transfer.py`, `batch_export_plan.py`, `main.py`, `batch_download.py`, `tests/test_file_contracts.py` | 요청 전체 바이트 계수·순수 확인 계획 분리. 공간 검사·실패 정리·파일 순서·계획 해시 보존 |
| 분석 실행 | `backend/app/analysis_service.py`, `tests/test_analysis_execution.py` | 고정 입력 검사·생성/계측·게시 분리. 기존 v1/v2 처리·종료·재큐잉·입력 변경 시 취소 보존 |
| UI 특성화 | `tests/test_frontend_values.cjs`, `tests/fixtures/frontend_values_baseline.json` | 제품 UI 분리는 보류. 원래 함수의 19개 계산 결과 검사만 유지 |
| 추론 작업 | `backend/app/worker.py`, `tests/test_worker_pipeline_contract.py`, `tests/fixtures/worker_pipeline_baseline.json` | 선점한 작업 한 개의 실행 책임 분리. 큐·모델 인자·확정 체크포인트·stop·iterator 정리 순서 보존 |

각 단계의 루트 `docs/ENGINEERING.md`·`docs/REFACTORING.md`·`NEXTSTEP.md`·`TEST_VALIDATION.md`와 소스 체크섬도 함께 갱신했다.
과거 모델/검증 문서 원문은 `docs/history/`에 보존하며 현재 사양과 구분한다.

## 추가 후보의 동작 보존 검토 (2026-10-26)

현재 공식 추적 소스에서 세 후보를 하나씩 검토·검증했다. 제품 코드를 바꾸는 이득이 입증되지 않은 후보를 억지로 공통화하지 않았다. 상세 계약·재현 범위·실행 제약은 [현재 설계 문서 7.1절](ENGINEERING.md#71-동작-보존-리팩터링-검토검증-2026-10-26)을 따른다.

| 후보 | 현재 판단 | 이번 검증 |
|---|---|---|
| 시간 문자열 | 안전한 단순화 근거 없음, 두 입력 의미와 기존 함수 유지 | 지정 3개 PASS + 경계값 직접 확인 10개 PASS. 파일 바이트 fixture 유지 |
| 업로드 라우트 | 기존 보조 모듈과 책임 중복 없음, 순서 조정 본문 유지 | 기존 8개 PASS. 용량·부분 성공·공간 확인 순서·등록 실패 정리와 실제 multipart 합성 미디어 확인 |
| retry/restart 체크포인트 | 대상/누락/오류/응답 정책이 달라 제품 공통화 보류 | 기존 6개 PASS → 새 직접 검사 12개 PASS → 최종 관련 18개 PASS. DB·파일 보존과 삭제 범위, 읽기 순서/횟수, Store 롤백·복구 확인 |

추가한 제품 변경 없는 검사 파일은 `tests/test_checkpoint_routes.py` 하나다. 위 검사는 합성 입력·임시 DB로 실행했으며 실제 모델·운영 서버·사용자 데이터는 사용하지 않았다. 전체 unittest, 브라우저, 실모델 품질 및 성능 비교는 이번 작업에서 실행하지 않았다. 실제 Git 루트의 설계 문서 로컬 링크 22개는 모두 존재하므로 실행 복사본에서의 누락 관찰과 구별한다.

추가 검사 재현: 공식 앱 폴더에서 `python -B -m unittest discover -s tests -p "test_checkpoint_routes.py" -v`를 실행한다. 새 검사 파일의 SHA256 항목만 배포 소스 명세에 추가했으며 기존 항목은 유지했다.
