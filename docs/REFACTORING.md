# 읽기 좋은 코드 리팩토링 (2026-10-31~)

이 문서는 2026-10-31에 시작한 "사람이 읽기 좋은 코드" 리팩토링의 범위·판단·검증 기록이다.
이전 리팩토링(2026-10-23, `b69106b` 기준) 기록은 Git 이력에서 볼 수 있다.

## 목표와 사용자 확정 사항

- 현재 방울자막에 필요한 코드만 남긴다. 앞으로 필요할 것으로 보이는 측정 도구는 남긴다.
- 모든 주석을 한글로 쓴다. 중요한 코드에는 역할·이유·입력·출력·화면/파일에 나타나는 방식을 적는다.
- `reference_project/`(water_STT)처럼 사람이 쓴 것 같은 구조로 만든다.
  - 모듈 머리 설명, 구획 주석, 한 줄 한 동작, 의미 있는 이름
- 레거시(과거 결과 읽기용) 코드는 과감히 삭제한다(사용자 결정).
- 테스트 코드도 정리한다.
- `logging` 로그 문구와 화면 오류 문구는 바꾸지 않는다.
- `reference_project/`는 절대 수정하지 않는다.

## 작업 방식

- **브랜치:** 리팩토링은 브랜치 `refactor/readable-code`에서 진행한다.
  - 작업 폴더는 Git 제외 worktree `.work-refactor`다.
  - 같은 시각 `main` 작업 트리에서 다른 도구가 화이트박스 테스트 수정(미커밋)을 하고 있었다. 충돌을 피하려고 리팩토링을 분리했다.
  - 리팩토링을 마친 뒤 그 변경을 합친다.
- **원칙:**
  - 특성화 테스트로 현재 동작을 먼저 고정한다.
  - 작은 단계로 나누고, 단계마다 테스트를 녹색으로 유지한다.
  - 동작 변경(레거시 삭제)과 구조 변경 커밋을 섞지 않는다.
  - 막히면 되돌리고 원인을 아래 "보류"에 적는다.

## 기준선 (단계 0, 2026-10-31, 커밋 `c51cd98`의 깨끗한 worktree)

| 검사 | 결과 |
|---|---|
| Python unittest | 373개, 1 SKIP(실제 FFmpeg MP4 렌더), 실패 0, 130초 |
| Node 단위 | 7개 통과 |
| Playwright | 11개 설정 23건 통과(양 테마) |
| CDP | 분석 81개, 파형 56개(3회 연속), 검토·재구성 통과, 다크 테마 4종 통과. JavaScript 예외 0 |

레거시 사용 현황(이 PC의 운영 DB를 읽기 전용으로 조회):
- jobs·batches의 모델은 모두 turbo(또는 시작 전 NULL)다.
- 목차 결과 35건 중 구버전 파이프라인은 11건이다(`topics-v2-*` 6건, `*-v3-*` 5건).

## 단계와 상태

| 단계 | 내용 | 상태 |
|---|---|---|
| 0 | 기준선 측정 | 완료 |
| 1 | 서식에 깨지는 테스트를 이름 기반 추출로 변경 | 완료. `app.js`의 버튼 상태 계산을 `controlState(state)`로 추출. Node 테스트는 `frontend/*.js` 전체에서 함수 선언을 찾는다 |
| 2 | 레거시 음성 인식 경로 삭제 | 완료. `qwen_asr.py`·Qwen 정렬기 경로·komix 변환·large-v3/Korean-turbo 별칭을 삭제. 과거 모델 기록은 `unsupported`로 목록·결과·수정 가능, 새 추론은 409. unittest 368개 통과(1 SKIP) |
| 3 | 레거시 목차·요약 코드 삭제, 상속 평탄화 | 완료. `analysis.py`·`analysis_legacy.py`·`analysis_wire.py`·`summary_source.py` 삭제, `Analyses` 상속 제거, 화면 상태 판정을 `analysis_status.py`로 분리. v2 검증기·키워드 추출·요약 조건 정규식·0.6B/0.8B 프로필·비교 스크립트 삭제. 운영 DB 복사본에서 옛/새 상태 판정 결과 동일(완료 영상 26개: 갱신 필요 23, 실패 3). unittest 335개 통과(1 SKIP) |
| 4 | 공통 보조 기능 정리 | 완료. `file_safety.py`(링크 검사·안전 폴더·SHA256·원자적 쓰기), `json_text.py`(정렬/비정렬 압축 JSON), `diagnostics.py`(JSONL 진단 로그, 옛 summary_diagnostics), `DomainError(code=)` 인자 추가. pickle 저장이 없음을 확인해 `__module__='backend.app.store'` 위장과 store 재수출을 제거. `normalize_changes`를 segment_edits로 옮겨 store↔segment_edits 순환 import 해소. unittest 334개 통과 |
| 5 | 백엔드 큰 파일 분리 | 완료(단계 6과 함께). `main.py`→`api_models`·`instance_lock`·`upload_routes`·`video_routes`, `store.py`→`store_schema`. 긴 함수(경계 DP·특징, 요약 생성, 제목 생성, 자막 재구성, 초기화 manifest, ZIP 생성)를 단계 함수로 분리. 라우트 등록 순서·DTO 스키마 바이트 동일 |
| 6 | 백엔드 서식·이름·상수·한글 주석 | 완료. 백엔드 전 모듈과 루트 스크립트·bat에 한글 머리 설명·구획·docstring. 영역별로 원본과 같은 입력을 돌려 결과 비교(자막 재구성 250건, 경계 3,240건, 보정 400건, 요약 75 시나리오, 업로드 ASGI 1,152건, 초기화 4종, bat 출력) — 모두 동일 |
| 7 | 프런트엔드 정리 | 완료. `app.js`(380줄 압축)를 `app.js`·`queue-view.js`·`generation-controls.js`·`upload.js`·`transcript.js`·`downloads.js`로 분리(classic defer, 토큰 11,085개 동일 확인 후 분리). 다른 JS 15개·CSS 18개 한글 주석. 죽은 `quality-review.js`·`quality-review.css` 삭제. Node 7, Playwright 23, CDP 전부 통과(파형 3회 연속) |
| 8 | 테스트 정리 | 완료. Python 테스트·측정 스크립트·CDP 스크립트·Playwright spec 전부에 한글 머리 설명과 서식 정리. 공용 도우미 `tests/support/server.cjs`(Playwright 서버 시작), `tests/support/browser.py`(CDP 서버·Chrome 시작). 테스트 개수·이름·기대값·fixture 동일. 뮤테이션 확인: SRT 화살표·Worker 단계 이름·버튼 상태 계산을 일부러 바꾸면 각각 behavior_baseline·worker_pipeline·frontend_values가 실패함. 지운 옛 실험 도우미를 import 하던 `run_summary_integration.py`·`run_harrier_boundaries.py` 삭제. `run_analysis_smoke.py`의 km101 필드 수 기대값을 실제 v4 형식(8개)으로 수정 |
| 9 | 문서·체크섬·최종 검증 | 예정 |
| 10 | 코드 정독 가이드 | 완료. [BANGUL_CODE_READING_GUIDE](BANGUL_CODE_READING_GUIDE.md): 구조·실행 흐름, 읽기 양식, 정독 순서 19단계와 확인 질문, 추적 예시 2개, 용어표. 가이드의 `함수:줄` 참조 전부를 스크립트로 실제 코드와 대조함 |

## main 과 합치기 (2026-10-31)

리팩토링 중에 다른 세션이 `main`에 커밋 3개를 올렸다: 백엔드 화이트박스 W1~W21, 프런트 F1~F11, 문제 생성 설계 문서.
- 충돌 파일은 리팩토링 버전을 기준으로 두고, main의 수정 의미를 새 구조에 다시 적용했다.
- 수정마다 `# W번호:` / `// F번호:` 한글 주석을 남겼다.
- 리팩토링으로 삭제한 기능만 고치거나 검사하던 수정·테스트는 옮기지 않았다(목록은 WHITE_BOX_TEST_PLAN 첫 절).
- 수정 전 코드로 되돌리면 결함 회귀 테스트가 실패하는 것을 다시 확인했다.
- 합친 뒤 결과: unittest 737, Node 7, Playwright 12개 설정 71건, CDP 전부 통과.

## 보류

- 계획의 단계 4~6을 파일마다 한 번에 처리했다(서식·이름·상수·주석·분리). 같은 파일을 여러 번 고치지 않기 위해서다. 커밋은 영역별(앱 골격·음성 인식·목차/요약·입력/설치·프런트)로 나눴다.
- 같은 시간대에 6명의 helper가 서로 겹치지 않는 파일을 나눠 작업했고, 통합 뒤 전체 검사를 한 번에 돌렸다.
- `request_stop`과 `finish_batch`의 묶음 상태 계산은 의미가 달라 합치지 않았다(공통 마지막 단계만 `_finished_state`로 추출).
- term_dictionary 백업 쓰기, 모델 이력 JSON 쓰기는 `atomic_write_bytes`로 바꾸지 않았다(임시 파일 재검증·줄바꿈 바이트가 달라짐).
- setup/start bat의 Python 후보 목록은 두 파일의 후보와 검사가 달라 합치지 않았다.
- `app.js`의 다른 문자 체계 정규식은 `SubtitleQuality.suspicious`와 판정이 달라 대체하지 않았다.
- 텍스트 모델·Harrier 가중치의 SHA256 계산은 블록마다 취소 검사(check())를 하므로 `sha256_file`로 합치지 않았다.

## 발견한 결함 (리팩토링 중 기록, 아직 고치지 않음)

- (수정함) `worker._recover_operation`: 목차 상태 저장 실패 때 화면 문구가 "요약 상태 저장에 실패했습니다"였다 → "목차 상태 저장에 실패했습니다"로 고쳤다(별도 fix 커밋).
- (2026-11-01 reference 요약으로 교체되어 캐시 자체가 없어짐) 예전 요약 캐시 키(`summary_generation._SummaryRun.request`)에 진행 표시 dict가 들어 있었다. 같은 입력이면 재현되어 재개는 정상이지만, 진행 필드를 바꾸면 지문은 그대로인데 기존 캐시가 조용히 무효가 된다.
- `summary_service.cancel`은 `BEGIN IMMEDIATE` 없이 잠금만 잡는다(목차 cancel과 다름).
- 제목 생성의 분할 재시도가 오류 문구 `'문맥 한도'` 포함 여부에 의존한다(전용 오류 코드가 없다).
- `clip_retry.execute`의 전사 옵션이 `Worker.inference_options`와 같은 값을 따로 들고 있다.
- `subtitle_reflow.fragmented_indices`의 `mode` 인자는 판정에 쓰이지 않는다.
- `analysis.js`의 `legacySummary`는 현재 백엔드에서 항상 null이다. `tests/run_analysis_browser.py`가 그 경로를 검사하므로 남겨 두었다.
