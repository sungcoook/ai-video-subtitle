# 방울스튜디오 리팩토링 사전 점검 결과

2026-11-17~18 점검. 대상은 [files.md](files.md)의 247개 파일 전부이고, 모두 처음부터 끝까지 읽었다.
목표는 **기능과 화면은 그대로 두고, 코드 양을 줄이면서 사람이 파악하기 쉽게 만드는 것**이다(사용자 지시 2026-11-18).
점검 중에는 소스 코드를 고치지 않았다. 점검은 묶음 16개로 나눠 서브에이전트가 읽었고, 분류 1(안 쓰는 코드) 중 고칠 목록 항목은 조정자가 다시 검색해 확인했다(5절 끝 "재검증 기록").

## 1. 요약

### 분류별 개수

| 분류 | 고칠 목록 | 판단 필요 | 합 |
|---|---|---|---|
| 1. 안 쓰는 코드 | 35 | 17 | 52 |
| 2. 중복 코드 | 64 | 29 | 93 |
| 3. CSS로 충분한데 JS | 3 | 1 | 4 |
| 4. 문제 가능 코드 | 29 | 36 | 65 |
| 5. 읽기 어려운 코드 | 71 | 10 | 81 |
| 6. 구조 문제 | 15 | 23 | 38 |
| 합계 | 217 | 116 | 333 |

### 효과가 가장 큰 10개 (줄 수가 줄어드는 순서)

| 순위 | 항목 | 내용 | 위험 |
|---|---|---|---|
| 1 | F-006, F-002, F-003, F-004 | CSS 덧칠 332건과 죽은 선택자·미디어 쿼리. `style.css`(한 줄 11,230자)의 규칙 대부분이 뒤 파일에 덮여 있다 | 중간(계산값 비교 필요) |
| 2 | I2-007, I1-003, I1-004 | Playwright spec 20개에 복사된 서버·브라우저·페이지 준비 코드를 `tests/support/`로 모은다 | 낮음 |
| 3 | H1b-004, H2a-010 | "임시 Store + 가짜 영상 등록 + start" 준비 코드가 Python 테스트 15~16개 파일에 복사돼 있다 | 낮음~중간 |
| 4 | E-005 | `json-view.js`·`result-table.js`·`question-view.js`의 같은 뼈대를 하나로 | 중간 |
| 5 | E-006 | `analysis.js`·`whole-summary.js`의 2.5초 폴링 두 벌을 하나로 | 중간 |
| 6 | E-002 | `file-waveforms.js`에 남은 '목록 파형'용 일반화(칸 하나뿐인데 여러 칸 전제) 제거 | 중간 |
| 7 | C2-003 | `Summaries`·`Analyses`에 남은 복사본을 `derived_runs.RunService`로 | 중간 |
| 8 | G-002, G-003 | 모델·FFmpeg 받기의 "있고 해시 맞으면 건너뜀" 4벌과 SHA256 함수 사본 | 낮음 |
| 9 | H2b-001, H2b-004, I2-005 | 합성 서버 3개의 같은 뼈대와 쓰이지 않는 `/api/qa/shutdown` 3벌 | 낮음 |
| 10 | A2-002, A2-001 | `store.py`의 반복 SQL·"행 없으면 404" 뼈대와 도달 불가 분기 7곳 | 낮음 |

줄 수는 줄지 않지만 읽기가 크게 나아지는 것: D-009(`progress-status.js` 7단 중첩 삼항), B1-001(Worker의 작업 종류↔서비스 대응 6곳), C2-012(`question_generation.generate` 139줄), B2-006(자막 재구성 비용 계수 약 20개에 이름 붙이기).

### 점검 중 찾은 실제 결함 (리팩토링과 분리한 fix 커밋으로)

| 항목 | 내용 | 확인 수준 |
|---|---|---|
| C1-001 | llama-server가 스스로 죽으면 `start()`가 다시 띄우지 않아 같은 503이 반복된다 | 코드 경로(미재현) |
| D-002 | 설정을 못 받은 화면에 파일을 끌어다 놓으면 영어 TypeError 문구가 뜬다 | 코드 경로 |
| C2-001 | `summary_service.cancel`이 `BEGIN IMMEDIATE` 없이 읽고 쓴다(취소가 반영 안 될 수 있음) | 코드 경로 |
| C2-010 | `summary_style.plain_endings`가 공용 Kiwi를 `kiwi_lock` 없이 쓴다 | 코드 경로(Kiwi 실제 손상 미확인) |
| B2-016 | `korean_review.py:29`에 폭 없는 문자 3개가 글자 그대로 있다(편집기가 지우면 import 오류) | 읽어서 확인 |
| I2-001 | 합성 서버 작업 폴더를 아무도 지우지 않는다(`.state/`에 2,124개) | 폴더 수 확인 |
| H2a-003 | 테스트 헬퍼가 Windows 전용 `_winapi`를 써서 Linux에서는 SKIP이 아니라 ERROR | 코드 경로(Linux 미실행) |
| G-001 | ruff·node 검사 목록이 다섯 곳에서 서로 다르다(`prepare_gpu.py`·`prepare_ffmpeg.py` 누락) | 파일 대조 |
| G-009 | 종료 정리 중 Ctrl+C가 또 오면 서버 강제 종료·`server.json` 삭제가 건너뛰어진다 | 코드 경로(판단 필요) |

## 2. 기준선 (2026-11-17~18, 커밋 `ebac066`, 이 PC)

실제로 돌린 결과다. 리팩토링 묶음마다 이 수치와 비교한다.

| 검사 | 명령 (`bangul-subtitle-windows/`에서) | 결과 |
|---|---|---|
| Python unittest | `.venv\Scripts\python.exe -B -m unittest discover -s tests -p "test_*.py"` | 842건 통과, 2건 건너뜀, 413초 |
| Node 단위 | `node --test` 4개 파일 | 12건 통과 |
| ruff 0.17.3 | CI와 같은 대상 7개 | 통과. 목록에 없는 `prepare_ffmpeg.py`도 따로 돌려 통과 |
| Playwright design | `npx playwright test --project design` | 22건 통과, 192초 |
| Playwright ui | `--project ui` | 3건 통과, 29초 |
| Playwright whitebox | `--project whitebox` | 17건 통과, 106초 |
| Playwright whitebox-frontend | `--project whitebox-frontend` | 66건 통과, 268초 |
| Playwright whitebox-batch | `--project whitebox-batch` (`SUBTITLE_FFMPEG=tools/ffmpeg/bin/ffmpeg.exe`) | 4건 통과, 28초 |
| 실제 진입점 실행 | `SUBTITLE_WORKSPACE_ROOT=<저장소 밖 임시 폴더>`로 `run_windows.py --serve 8791` | `/`·`/api/config`·`/api/batches` 200, 화면이 참조하는 정적 파일 64개 모두 200, `/api/server/shutdown` 202 뒤 정상 종료, 서버 로그 오류 0건 |

실행 조건: Python 3.12.10, Node 26.13, Playwright는 `tests/node_modules`의 것. 사용자의 앱이 8000번 포트에서 켜져 있었고(`busy:false`) 건드리지 않았다. 점검 에이전트가 같은 시간에 파일을 읽고 있었다.

**돌리지 않은 것:** 실제 모델 통합(`tests/integration_real.cjs`, 15~20분·원본 영상 필요), GPU 경로, Rocky Linux, Chrome 94 실기. 화면을 브라우저로 열어 눈으로 본 것은 아니다(응답 코드만 확인).

**문서와 다른 점:** `tests/playwright.config.cjs:5`와 `docs/WHITE_BOX_TEST_PLAN.md:120`은 whitebox-frontend를 "52건"이라고 적지만 실제는 66건이다(I1 메모).

## 3. 리팩토링 전에 만들 최소 스모크 테스트 (제안)

기존 검사가 넓다(unittest 842, Playwright 112, 특성화 fixture 3개가 라우트 순서·Worker 호출 순서·버튼 상태를 고정). 새로 필요한 것은 아래 둘뿐이다.

1. **CSS 계산값 비교 (CSS 정리 묶음 전에 필수).** 합성 서버 화면에서 모든 요소의 `getComputedStyle` 중 배치·색·글꼴 속성과 `getBoundingClientRect`를 폭 1440·1024·900·760·375px × 라이트·다크로 떠서 JSON으로 저장하고, 정리 전후를 비교해 차이 0건을 확인한다. F-002~F-006의 "덮였다/죽었다"는 명시도 계산으로 낸 결론이라 이 검사 없이는 지우면 안 된다. `tests/theme.spec.cjs`의 요소 기하 비교 방식을 재사용한다.
2. **실제 진입점 켜기 검사.** 2절 마지막 줄을 그대로 자동화한다(모델 없이 `run_windows.py --serve`를 격리 폴더로 띄워 `/`·정적 파일·`/api/config`·종료 확인). 지금은 합성 서버만 자동 검사되고 실제 진입점은 15~20분짜리 수동 통합에서만 뜬다. `tests/integration_real.cjs:112-129`의 `startServer`를 재사용한다.

만들지 않는 것: 프런트 콘솔 오류 검사(whitebox-frontend 66건이 이미 화면 전부를 연다), 백엔드 동작 고정(`behavior_baseline.json`·`worker_pipeline_baseline.json`이 이미 한다).

## 4. 리팩토링에서 건드리지 않는 계약

테스트와 저장 데이터가 묶여 있어, 바꾸면 "동작이 바뀜"이다. 상세 목록은 8절의 I1·I2·H1a·H1b·H2a·H2b 메모에 있다.

- `logging` 문구와 화면 문구, API 응답 모양, DB 열(추가만), 다운로드 파일 이름
- LLM 프롬프트와 지문·버전 상수(바뀌면 저장된 목차·요약·문제가 모두 '갱신 필요'). C2 메모의 "건드리면 동작이 바뀌는 상수" 절
- 프런트 전역 이름 35개와 `window.*` 모듈 14개, DOM id 약 126개, 구조 클래스 59개(I1 메모). 이름뿐 아니라 구현 방식도 묶여 있다: `toast`는 함수 선언, `droppedFiles`는 재대입 가능한 전역, 버튼 처리기는 `onclick` 속성, EventSource는 `state.source.onmessage`
- 테스트가 문자열로 patch 하는 제품 이름(H1b-018): `worker.py:736`의 `checkpoint_manager` 지연 import, `upload_routes`의 `probe`·`check_space` 전역 조회, `run_windows.<이름>` 20여 개
- `finetuning/scripts`가 `question_generation`의 상수·함수 11개를 import 한다(G 메모)
- 새 의존성 금지(폐쇄망 Rocky Linux), Chrome 94에서 안 되는 CSS 금지

## 5. 수정 순서

위험이 낮은 것부터, 묶음 하나가 커밋 하나다. 묶음마다 끝에 적힌 검사를 돌려 2절 수치와 같아야 한다. 결함 수정(R4)은 리팩토링 커밋과 섞지 않는다.

| 묶음 | 내용 | 항목 | 돌릴 검사 |
|---|---|---|---|
| R1 | 백엔드·스크립트의 참조 0건 삭제, 도달 불가 분기, 낡은 주석 | A2-001, A2-016, B1-011, B2-023, C1-018, C1-021, C2-007, G-006, G-007(+H1a-007), G-020, B1-010, A1-005 | unittest, ruff |
| R2 | 프런트 죽은 코드와 참조 0건 CSS | D-007, D-008, E-001, F-002, F-003, F-005(앞 7개), F-016 | Node, Playwright 전부 |
| R3 | 테스트 죽은 코드와 낡은 머리말 | H1a-005, H1a-006, H1b-001~003, H2a-001, H2a-005, H2b-003, H2b-004+I2-005, H2b-008, I1-006, I2-006 | unittest, Playwright 전부 |
| R4 | 결함 수정(fix 커밋, 건마다 하나) | D-002, C2-001, C2-010, B2-016, C1-001(검사 1개 추가), H2a-003 | unittest, 해당 Playwright |
| R5 | 검사 명령 한 곳으로, 임시 폴더 정리 | G-001, I2-001 | 전부 |
| R6 | 백엔드 중복 병합 | A2-002, A2-004, B2-021(1단계), G-002, G-003, C2-003, C2-011, C2-014, B1-001, B1-015 등 분류 2 | unittest, ruff |
| R7 | 프런트 중복 병합 | E-005, E-006, E-002, E-007~E-012, D의 분류 2 | Node, Playwright 전부 |
| R8 | CSS 덧칠 정리(3절 스모크 1을 먼저 만든다) | F-004, F-006, F-009, F-011~F-013, F-015, F-017, F-018 | 계산값 비교, Playwright design·ui |
| R9 | 테스트 준비 코드 공용화 | I2-007, I1-003, I1-004, H1b-004, H2b-001, H2a의 분류 2 | unittest, Playwright 전부 |
| R10 | 긴 함수·깊은 중첩 풀기(줄 수는 늘 수 있다) | D-009, B1-003, B1-004, C1-004, C2-012, A2-007, A1-011, A1-012, B2-006 | 전부 |
| R11 | 파일 나누기(가장 나중, 문서 갱신 동반) | A1-014, I1-002 | 전부 |

R1~R3는 서로 독립이라 순서를 바꿔도 된다. R8은 R2 뒤, R9는 R3 뒤에 한다. 7절(판단 필요)은 사용자 결정 전에는 손대지 않는다.

### 재검증 기록 (조정자가 직접 검색)

분류 1 가운데 고칠 목록 항목의 이름을 `backend`·`frontend`·`tests`·앱 루트·`finetuning/scripts`에서 다시 검색했다.

| 항목 | 검색 | 결과 |
|---|---|---|
| A2-001, B2-023 | `def ensure_batch_visible` | 행이 없으면 404, 휴지통이면 410을 이미 던진다. 뒤의 `if not batch` 는 도달 불가 |
| B1-011 | `\.prepare\(` | `Checkpoints.prepare` 호출은 `checkpoints.py:266` 하나 |
| C1-021 | `register_source\(` | 호출 5곳 모두 반환값을 받지 않는다 |
| C2-007 | `UNSUPPORTED_CONDITION\|SUMMARY_CHAPTER_OMITTED` | 정의 한 줄과 검사 한 줄뿐 |
| D-007 | `dataset\.active\|data-active` | `'true'`를 적는 곳 없음(`history.js`의 것은 다른 요소) |
| D-008 | `renderProgress\|updateIntervalHelp\(` | 항목 설명과 같다 |
| E-001 | `SegmentEditor\.(serialize\|parse)\|FindReplace\.(show\|close)\|\.TYPES` | 파일 밖 참조 0건 |
| E-003 | `spacing_edits` | **`tests/whitebox-frontend.spec.cjs:3678`이 가짜 응답에 넣는다 → 판단 필요로 내림** |
| F-002 | `progress-label\|queue-header\|result-meta\|result-toolbar\|upload-buttons\|tabs\|edit-state` | `style.css`에만 있다 |
| F-005 | 토큰 7개 이름 | `tokens.css`의 정의뿐 |
| G-007 | `MODEL_FILE\b\|embedding=` | 정의와 테스트 한 줄, `embedding=`으로 부르는 곳 없음 |
| G-020 | `default_model\|directory\|version` | 매니페스트의 세 키를 읽는 코드 없음 |
| H2b-003, H2b-004 | `qa/model-calls\|model_calls\|qa/shutdown` | `model-calls` 호출자 0, `shutdown` 호출자는 `web_design.spec.cjs:411` 하나 |
| C1-018 | `\bIDENTITY\b\|\.identity\b` | 클래스 속성은 항상 덮인다. 테스트가 `LlamaTextModel.identity`를 인스턴스 없이 읽는지는 고칠 때 unittest로 확인 |

분류 2~6 항목은 에이전트가 적은 "확인" 줄에 의존한다. 효과 큰 10개와 결함 표의 항목은 고치기 직전에 해당 코드를 직접 읽고 확정한다.


## 6. 고칠 목록

번호를 누르면 상세로 간다. 분류 번호는 1절 표와 같다.

| 번호 | 분류 | 위치 | 현재 코드 | 위험도 | 동작 변경 |
|---|---|---|---|---|---|
| [A1-005](#a1-005) | 5 |  | 과거 정리(8.5 3단계에서 `main.__all__` 재export 제거 등) 뒤에 남은 설명이 코드와 다르다. | 낮음 | 없음(api_models 는 클래스 doc… |
| [A1-006](#a1-006) | 4 | bangul-subtitle-windows/backend/app/batch_routes.py:51, bangul-subtit… | 두 라우트는 `async def`인데 SQLite 조회를 이벤트 루프에서 바로 한다. `events`는 첫 `store.batch()`(묶음+영상 전체 조회, … | 낮음 | 없음 |
| [A1-009](#a1-009) | 6 | bangul-subtitle-windows/backend/app/batch_download_routes.py:86 | 라우트가 `task['_cancel'].is_set()`으로 `BatchDownloads` 내부 필드를 직접 읽는다. batch_download.py:87-88… | 낮음 | 없음 |
| [A1-010](#a1-010) | 6 | bangul-subtitle-windows/backend/app/upload_routes.py:251-254, 281-283 | 재시작·재시도 라우트가 `store.connection()`을 열어 `inference_checkpoints`를 직접 조회한다. A1 의 라우트 파일 4개 중 … | 중간(test_check… | 없음 |
| [A1-011](#a1-011) | 2 | bangul-subtitle-windows/backend/app/upload_routes.py:228-269 (`restar… | 두 라우트가 같은 일을 각자 한다. (1) 모델 파일 확인(239-244, 277-278), (2) 체크포인트 열어 보기와 `allow_from_beginnin… | 중간 | 없음(문구·상태 코드·`RESTART_RE… |
| [A1-012](#a1-012) | 5 | bangul-subtitle-windows/backend/app/upload_routes.py:62-158 (`uploads… | 요청 모양 검사, 사전 검사, 파일별 수신 루프(try 안의 try), 등록, 정리가 한 함수다. 148-152줄은 `except Exception`으로 잡은 … | 중간 | 없음. 조건: `probe`·`check_… |
| [A1-013](#a1-013) | 5 | bangul-subtitle-windows/backend/app/upload_routes.py:206-207 | 일시중지 때 `analyses`·`summaries`는 바로 부르고 `questions`만 `getattr(app.state, 'questions', None)… | 낮음 | 없음 |
| [A1-014](#a1-014) | 6 | bangul-subtitle-windows/backend/app/main.py 전체. 65-75·201-276(보안), 79… | main.py 가 다섯 가지를 한다. `SecurityGuard` 하나도 네 가지를 한다: nonce 생성, 프록시 접두사 경로 고치기(227-235), 쓰기 … | 중간 | 없음(라우트 순서·미들웨어 순서 유지가 조… |
| [A1-015](#a1-015) | 5 | bangul-subtitle-windows/backend/app/main.py:150, 153, 157-159, 175, 1… | 모듈 14개를 함수 안에서 import 한다. 순환 의존 때문은 아니다(`main`을 import 하는 backend 모듈이 없다). | 중간(import 시점이… | 없음 |
| [A1-016](#a1-016) | 2 |  | 같은 값·같은 한 줄이 파일마다 따로 있다. | 낮음 | 없음(`compact_json`은 `ens… |
| [A1-017](#a1-017) | 2 | bangul-subtitle-windows/backend/app/video_routes.py:150-151, bangul-s… | 내려받기 헤더 `"attachment; filename*=UTF-8''" + quote(filename, safe='')`를 세 곳에서 각자 만든다. | 낮음 | 없음 |
| [A1-019](#a1-019) | 5 | bangul-subtitle-windows/backend/app/main.py:151, 172, 186, 192 (연쇄 대입… | `build_services`가 "한 줄 한 동작" 기준과 다르게 쓰여 있다. 194줄은 문제 로그 경로를 `settings.summary_error_log.w… | 낮음 | 없음 |
| [A2-001](#a2-001) | 1 | bangul-subtitle-windows/backend/app/store.py:259-260, 317-318, 490-49… | `ensure_batch_visible(db, batch_id)` 바로 다음에 `batch = SELECT * FROM batches ...` 를 읽고 `if … | 낮음 | 없음(지금도 사용자에게 나가는 문구는 hi… |
| [A2-002](#a2-002) | 2 | bangul-subtitle-windows/backend/app/store.py — 영상 404 조회 379-381, 399… | 같은 SQL과 "행 없으면 404" 뼈대가 메서드마다 복사돼 있다. 예: `SET state='queued',processed=0,progress=0,error… | 낮음 | 없음 |
| [A2-003](#a2-003) | 2 | bangul-subtitle-windows/backend/app/store.py:627, 830 / history.py:10… | "목차·요약 표가 아직 없을 수 있다"를 확인하려고 `{row['name'] for row in db.execute("SELECT name FROM sqlite… | 낮음 | 없음 |
| [A2-004](#a2-004) | 2 | bangul-subtitle-windows/backend/app/store.py:188, 706 (`('processing'… | 8.6 단계 5에서 상태 묶음을 `states.py`로 모았지만, 값이 같은 리터럴이 SQL과 조건문에 남아 있다. history.py의 별칭은 이름만 하나 더… | 낮음 | 없음(SQL 안 원소 순서만 달라진다) |
| [A2-005](#a2-005) | 5 | bangul-subtitle-windows/backend/app/output_stage.py:44 (`return 1`) /… | 생성 범위는 "단계 1~4"와 "세 열(subtitles_only·skip_summary·make_questions)" 두 가지 표현이 있다. 열→단계는 `ou… | 낮음(store·outp… | 없음 |
| [A2-006](#a2-006) | 2 | bangul-subtitle-windows/backend/app/output_stage.py:35-37, 52-57, 105… | 요약과 문제는 표 이름만 다르고 규칙이 같다. `cancel_unstarted`(71줄)는 `(단계, 표)` 목록을 도는데, `refuse_started`와 `… | 낮음 | 없음 |
| [A2-007](#a2-007) | 5 | bangul-subtitle-windows/backend/app/store.py:708-785 (`complete`, 78줄… | `complete`는 검증·분할·잠금 뒤 재확인·분할 기록 파일 쓰기(try/except/finally 3단 중첩, 745-762)·행 저장·목차/요약/문제 요… | 중간(인식 결과 첫 저장… | 없음 |
| [A2-009](#a2-009) | 6 | bangul-subtitle-windows/backend/app/store.py:333-367 (특히 342-345), 730 | `_with_model_metadata`는 이름과 달리 맨 앞에서 분할 방식 열을 고쳐 읽는다(`interval_seconds`가 있으면 `'time'`, 옛 … | 낮음 | 없음 |
| [A2-013](#a2-013) | 5 | bangul-subtitle-windows/backend/app/store.py:764, 767, 878, 946 / res… | `INSERT INTO segments VALUES (?,?,?,?,?,?,?)` 처럼 열 이름 없이 값 개수와 순서로 넣는다(recognition_origin… | 낮음 | 없음 |
| [A2-014](#a2-014) | 2 | bangul-subtitle-windows/backend/app/store.py:178-179 와 185-186 (`reco… | `UPDATE batches SET state='stopped' WHERE state='running' AND id IN (stopped 영상이 있는 묶음)` … | 중간(비정상 종료 복구 … | 없음(위 추론이 맞다면). `finishe… |
| [A2-015](#a2-015) | 5 | bangul-subtitle-windows/backend/app/workflow_status.py:55-126 (`snaps… | `snapshot`은 영상 반복 안에서 목차 질의, 요약·문제 질의(표 이름을 f-string으로 끼움), 목차 해시 비교, 영상 전체 상태 판정을 모두 한다(… | 낮음 | 없음 |
| [A2-016](#a2-016) | 1 | bangul-subtitle-windows/backend/app/reset_jobs.py:187 (`if grouped an… | `_job_paths`는 183줄에서 `not grouped`면 이미 409로 끝나므로 187줄의 `grouped and`는 항상 참이다(옛 평면 업로드를 지원… | 낮음 | 없음 |
| [A2-017](#a2-017) | 2 | bangul-subtitle-windows/backend/app/reset_jobs.py:426-442 (`_reject_a… | `_reject_active_runs`는 "표가 있으면 running 실행을 찾고 있으면 409"를 표 세 개에 복사했다(문구만 다르다). `plan`은 반환 … | 낮음((1)(2)), 중… | 없음(문구와 검사 순서를 유지할 때) |
| [A2-019](#a2-019) | 5 | bangul-subtitle-windows/backend/app/store_schema.py:6-7, 19-27 / stag… |  | 낮음 | 없음 |
| [B1-001](#b1-001) | 2 | bangul-subtitle-windows/backend/app/worker.py:280-285, 330, 483-484, … | "작업 종류(JOB_ANALYSIS·JOB_SUMMARY·JOB_QUESTION) ↔ 서비스 객체(analyses·summaries·questions)" 대응을… | 중간 | 없음(호출 순서를 그대로 지킬 때). 테스… |
| [B1-002](#b1-002) | 5 | bangul-subtitle-windows/backend/app/worker.py:611-653 (`Worker.batch`) | `while True:` 안에 `for ... else:`가 있고, for 안에서 `break` 두 번·`return` 한 번, else 안에서 `break`·… | 중간 | 없음(호출 순서 유지 시). `tests/… |
| [B1-003](#b1-003) | 5 | bangul-subtitle-windows/backend/app/worker.py:711-798 (`Worker._proce… | 한 메서드가 정지 검사·오디오 재검사·체크포인트 열기·모델 로딩·인식(실제 모델/가짜 모델 두 갈래, GPU 실패 시 CPU 재시도 포함)·저장·정리·정지 확정… | 중간 | 없음(순서 유지 시). 이 순서는 docs… |
| [B1-004](#b1-004) | 2 | bangul-subtitle-windows/backend/app/clip_retry.py:220-232, bangul-sub… | "인식 시도 → 정지·검증 오류는 그대로 올림 → 그 밖의 예외면 취소 확인 → `speech_gpu_failed`가 True 면 `load_model` 다시 … | 낮음((1)), 중간((… | 없음 |
| [B1-007](#b1-007) | 5 | bangul-subtitle-windows/backend/app/worker.py:117 (규칙), 336-338, 602-… | 클래스 docstring 은 "activity·fault·recovering 은 activity_lock 으로만 읽고 쓴다"고 하지만 `run`(455)·`_r… | 낮음 | 없음((3)에서 로그가 recovering… |
| [B1-010](#b1-010) | 5 |  | (1) 업로드·재시작 라우트가 `main.py`에서 `upload_routes.py`로 옮겨졌는데 주석은 아직 "main 업로드 라우트", "main 의 체크포… | 낮음 | 없음(주석만) |
| [B1-011](#b1-011) | 1 | bangul-subtitle-windows/backend/app/checkpoints.py:207 (`Checkpoints.… | `prepare`는 `model` 인자를 받지만 본문(213-229)에서 한 번도 쓰지 않는다. | 낮음 | 없음 |
| [B1-013](#b1-013) | 5 | bangul-subtitle-windows/backend/app/checkpoints.py:253-322 (`transcri… | `_save_window(self, model, job, payload, pending, raw, prompt, offset, seek, group_seek, … | 중간(재개 정확성 코드.… | 없음 |
| [B1-014](#b1-014) | 5 | bangul-subtitle-windows/backend/app/checkpoints.py:280 (`raw[-60:]`),… | 재개할 때 실시간 미리보기를 채우는 줄 수 60이 숫자로 박혀 있고, 주석으로만 `worker.HEARD_TAIL`과 같은 값이라고 적혀 있다. 한쪽만 바꾸면 … | 낮음 | 없음 |
| [B1-015](#b1-015) | 2 | bangul-subtitle-windows/backend/app/upload_storage.py:32 (`UPLOAD_FOL… | `uuid4().hex` 이름 정규식 `[a-f0-9]{32}`가 backend 에 네 벌 있다: upload_storage.py:32, batch_downlo… | 낮음 | 없음 |
| [B1-016](#b1-016) | 2 | bangul-subtitle-windows/backend/app/checkpoints.py:55 (`SAMPLE_RATE =… | Whisper 입력 샘플레이트 16kHz 가 세 파일에 따로 있다. worker 의 값은 "16kHz 1초"라는 뜻의 파생값인데 숫자로만 적혀 있다. | 낮음 | 없음 |
| [B1-018](#b1-018) | 5 | bangul-subtitle-windows/backend/app/clip_retry.py:155, 163, 173, 184 … | (1) 요청 ID 인자가 `request` 안에서는 `retry_id`, 나머지 네 메서드에서는 축약 `rid`다(4.3 "축약 이름 대신 의미 있는 이름").… | 낮음 | 없음 |
| [B1-019](#b1-019) | 2 | bangul-subtitle-windows/backend/app/waveforms.py:111 (`options={'prot… | "로컬 파일만 연다"는 PyAV 옵션 사전을 waveforms 가 글자 그대로 다시 적는다. waveforms 는 이미 `media_probe`에서 `NO_AU… | 낮음 | 없음 |
| [B1-021](#b1-021) | 5 | bangul-subtitle-windows/backend/app/waveforms.py:250-318 (`Waveforms.… | 한 메서드가 입력 검사·메모리 캐시·디스크 저장본·추출 자리 잡기(바로 획득 / 같은 영상이면 기다림 / 미리 만들기 밀어내기)·추출·저장·정리를 모두 한다. … | 높음(잠금·취소·작업 초… | 없음(순서 유지 시) |
| [B2-001](#b2-001) | 6 | bangul-subtitle-windows/backend/app/subtitle_reflow.py:41-42, bangul-… | `subtitle_reflow`가 `adaptive_segmentation`의 비공개 함수 `_language`(Kiwi 문장 끝·토큰)와 `_dialogue_… | 중간 (테스트 6줄이 내… | 없음 |
| [B2-003](#b2-003) | 2 | bangul-subtitle-windows/backend/app/adaptive_segmentation.py:30, bang… | `TIME_EPSILON = 1e-6`이 두 파일(adaptive_segmentation, segment_edits의 `.000001`)에, `TIME_TOLE… | 낮음 | 없음 |
| [B2-004](#b2-004) | 2 | bangul-subtitle-windows/backend/app/segmentation.py:33-39, bangul-sub… | 시간 분할 간격이 유효한지(bool 제외, int/float, 유한, MIN~MAX)를 `segmentation.validate_interval`(어기면 Val… | 낮음 (test_whit… | 없음 |
| [B2-005](#b2-005) | 5 | bangul-subtitle-windows/backend/app/segmentation.py:77-125 | 시간 분할 `regroup`이 49줄이고 `for → for → if/else → if → if` 4~5단 중첩이다. "현재 자막을 strip 하고 비어 있지 … | 낮음 (test_whit… | 없음 |
| [B2-006](#b2-006) | 5 | bangul-subtitle-windows/backend/app/subtitle_reflow.py:104-105, 128, … | 파일 머리(49-77줄)에 한도 상수가 잘 정리돼 있는데, 정작 비용 함수의 계수는 숫자 그대로다. `_boundaries`: −5.0, −2.0, +4, +4… | 낮음 (값·순서 불변이면… | 없음. 단 값이나 덧셈 순서를 하나라도 바… |
| [B2-008](#b2-008) | 5 | bangul-subtitle-windows/backend/app/subtitle_reflow.py:141-229, 319-3… | `readable_regroup`이 89줄로 "묶음별 후보 결정 → 전체 재검증·audit 조립 → timing·안내 문구" 세 가지를 한 함수에서 한다. 작은… | 낮음~중간 (audit … | 없음. (4)는 `words`가 `None… |
| [B2-011](#b2-011) | 2 | bangul-subtitle-windows/backend/app/subtitle_exports.py:103, bangul-s… | "인코딩은 utf-8·cp949 뿐이고 cp949 는 SMI 에서만"이라는 규칙이 같은 식(`encoding not in ('utf-8', 'cp949') or… | 낮음 (test_whit… | 없음 |
| [B2-012](#b2-012) | 5 | bangul-subtitle-windows/backend/app/subtitle_exports.py:101-113, 153-… | `export_text`는 `txt → vtt → smi → (srt 가 아니면 오류) → srt` 순서의 if 사슬이라 "지원하지 않는 형식" 검사가 맨 끝에… | 낮음 (출력 바이트와 미… | 없음 (오류 우선순위를 위 설명대로 지킬 … |
| [B2-013](#b2-013) | 2 | bangul-subtitle-windows/backend/app/segment_edits.py:51, 90-91, 103, … | (1) 줄바꿈 통일 `.replace('\r\n', '\n').replace('\r', '\n')`이 segment_edits.py:51 과 subtitle_e… | 낮음 (test_whit… | 없음 |
| [B2-014](#b2-014) | 1 | bangul-subtitle-windows/backend/app/term_dictionary.py:45-48, 85, 91-… | `entries`의 한 항목이 `(올바른 표현, 사유, [정규식])` 3원소인데 사유는 CSV 에 열이 없어 항상 `''`이고(94줄, 클래스 주석 47줄이 스… | 중간 (test_whit… | 없음 (API 응답 `issues` 모양 … |
| [B2-016](#b2-016) | 5 | bangul-subtitle-windows/backend/app/korean_review.py:29 | `INVISIBLE_CHARACTERS = {ord('​'): None, ord('⁠'): None, ord('﻿'): None}`의 따옴표 안에 ZERO WI… | 낮음 (test_whit… | 없음 |
| [B2-018](#b2-018) | 5 | bangul-subtitle-windows/backend/app/term_dictionary.py:132-198 | `append_pairs`가 67줄(docstring 포함)이고 "다시 읽기·버전 비교 → 이미 있음 판정 → 충돌 확인 → 새 바이트 조립 → 임시 파일 쓰기… | 중간 (사용자 사전 파일… | 없음 |
| [B2-019](#b2-019) | 5 | bangul-subtitle-windows/backend/app/dictionary_learning.py:82-129 | `saved_edits`가 48줄로 (가) 읽기 트랜잭션에서 영상 상태 확인·현재 저장본·이전 revision·AI 원본을 읽는 부분(91-106줄)과 (나) … | 낮음~중간 (test_w… | 없음 |
| [B2-020](#b2-020) | 5 | bangul-subtitle-windows/backend/app/batch_download.py:154, 286, bangu… | `from .segment_edits import current_segments`가 batch_download.py 의 `for job in jobs:` 루프 … | 낮음 | 없음 |
| [B2-021](#b2-021) | 2 | bangul-subtitle-windows/backend/app/batch_download.py:312-323, 355-35… | "같은 revision 의 진행 중 렌더나 파일이 남은 완료 렌더가 있으면 재사용, 없으면 `renders`에 queued 행을 INSERT"하는 로직이 `St… | 낮음 (1단계) / 중간… | 1단계 없음. 2단계는 있음(일괄 MP4 … |
| [B2-022](#b2-022) | 5 | bangul-subtitle-windows/backend/app/batch_download.py:292, 326, 370, … | 고정 자막 파일 경로 `task['_folder'] / (file['id'] + '.caption')`가 네 번(292·326·370·386줄), `'downl… | 낮음 | 없음 |
| [B2-023](#b2-023) | 1 | bangul-subtitle-windows/backend/app/batch_download.py:143-146 | `_plan`이 143줄 `ensure_batch_visible(db, batch_id)`로 묶음이 없으면 이미 404(`'작업 기록을 찾을 수 없습니다.'`,… | 낮음 | 없음 |
| [B2-024](#b2-024) | 6 | bangul-subtitle-windows/backend/app/batch_export_plan.py:16, 24, 28, … | `build_plan(..., *, archive_namer, filename)`이 이름 짓기 함수 두 개를 인자로 받는다. 그런데 제품 호출자는 batch_d… | 중간 (테스트 10곳이 … | 없음 |
| [C1-001](#c1-001) | 4 | bangul-subtitle-windows/backend/app/analysis_model.py:238-254 | `start()`는 "살아 있는 프로세스가 있으면 그대로"(238) 다음에 GPU 실행기를 시도하고, 마지막에 `if self.process is None:`(… | 낮음 | 있음(결함 수정. 죽은 서버 뒤의 다음 실… |
| [C1-004](#c1-004) | 5 | bangul-subtitle-windows/backend/app/analysis_anchor.py:452-552 | `plan_chapters`가 101줄이고 안에 클로저 5개(`plan_fields`, `plan_fits`, `label`, `label_in_parts`, … | 중간(테스트와 측정 스크… | 없음(호출 순서와 프롬프트를 유지할 때).… |
| [C1-005](#c1-005) | 5 | bangul-subtitle-windows/backend/app/analysis_anchor.py:92, 142, 166, … | (a) 이름 없는 숫자: 창 크기 기준 1800·7200(142), 신호 생략 기준 단어 10개·60초(166), anchor 최소 4자(265), 조기 종료 … | 낮음 | 없음(값과 저장 키를 그대로 둘 때) |
| [C1-006](#c1-006) | 2 | bangul-subtitle-windows/backend/app/analysis_anchor.py:409, 413-416 /… | "프롬프트에 쓸 수 있는 토큰 수 = 문맥 − 출력 예약 − 여유" 계산과 "실제 모델이면 `prompt_tokens`, 대역 모델이면 `token_count … | 낮음 | 없음(property 추가와 치환만 할 때) |
| [C1-007](#c1-007) | 2 | bangul-subtitle-windows/backend/app/analysis_topics.py:69-70, 102-103… | "제목의 숫자·한자가 소유 자막에 있는가 + 한국어인가" 두 줄 쌍(`check_evidence(title, list(rows), rows)` + `korean… | 낮음 | 없음 |
| [C1-010](#c1-010) | 6 | bangul-subtitle-windows/backend/app/analysis_schema.py:307 / analysis… | 함수 안 지연 import 6줄이 순환 참조 없이 남아 있다. analysis_schema.py:20 과 307 은 이유를 "순환 참조 방지"라고 적었지만 `s… | 낮음 | 없음 |
| [C1-011](#c1-011) | 6 | bangul-subtitle-windows/backend/app/analysis_schema.py:444-466 | `analysis_requests` 표를 만드는 `ensure_request_schema(db)`가 계약 모듈에 있다. 이 모듈 머리 원칙 5는 "이 모듈은 D… | 낮음 | 없음 |
| [C1-016](#c1-016) | 5 | bangul-subtitle-windows/backend/app/analysis_embedding.py:180-232 | `encode`가 53줄이고 가장 깊은 곳이 6단이다(`for attempt` → `try` → `with` → `for at` → `for offset` → … | 낮음 | 없음 |
| [C1-017](#c1-017) | 5 | bangul-subtitle-windows/backend/app/analysis_model.py:151-187 | `_record_memory`가 37줄이고, Windows 분기는 호출할 때마다 메서드 안에서 ctypes 구조체 클래스를 정의하고 함수 인자 형을 다시 설정한… | 낮음 | 없음 |
| [C1-018](#c1-018) | 1 | bangul-subtitle-windows/backend/app/analysis_model.py:60, 109 | 클래스 속성 `identity = IDENTITY`(109)는 `__init__`이 항상 `self.identity = spec.identity`(114)로 덮… | 낮음 | 없음 |
| [C1-021](#c1-021) | 1 | bangul-subtitle-windows/backend/app/analysis_requests.py:25, 41 | `register_source`가 INSERT 뒤 `SELECT *`로 행을 다시 읽어 dict 로 돌려주지만 반환값을 쓰는 호출자가 없다. STT 저장 트랜잭… | 낮음 | 없음 |
| [C2-001](#c2-001) | 4 | bangul-subtitle-windows/backend/app/summary_service.py:326-339 (`Summ… | `self.lock` 만 잡고 `BEGIN IMMEDIATE` 없이 `SELECT id …`(330-331) → `UPDATE … cancelled`(335-3… | 높음(동시성). 변경은 … | 있음(위 경쟁 순간에만: "완료됐는데 모델… |
| [C2-003](#c2-003) | 2 | summary_service.py:397-400 ↔ analysis_service.py:265-268 (`check` 클로저… | `RunService` 로 옮긴 뒤에도 두 서비스에 같은 코드가 남아 있다. `check` 는 글자까지 같다. `_interrupted` 는 "`_resumab… | 중간(두 파일 + der… | 없음(열·문구 그대로일 때) |
| [C2-005](#c2-005) | 5 | summary_service.py:378-465 (`Summaries.execute`, 88줄) | 한 함수에 claim, 클로저 4개(`check`·`set_phase`·`set_progress`·`write_diagnostic`), 입력 검증, 목차 고정,… | 중간(test_summa… | 없음(진단 레코드 키·순서와 오류 문구 유… |
| [C2-006](#c2-006) | 5 | summary_service.py:284-313 (`recover` 의 for 본문), 294-297 | for → `if reason is None` → try/except → `if not chapter_work` 로 4단 중첩이다. except 안에서 목차 테… | 중간((2)는 C1·A2… | 없음 |
| [C2-007](#c2-007) | 1 | summary_service.py:52-53, 470 | `UNLOGGED_MESSAGE_CODES = ('UNSUPPORTED_CONDITION', 'SUMMARY_CHAPTER_OMITTED')` 에 든 코드를 던… | 낮음 | 없음 |
| [C2-008](#c2-008) | 5 | summary_service.py:51, 250, 331, 336 (참고: 116 은 인덱스 DDL) | `ACTIVE_STATES = DERIVED_PENDING_STATES` 별칭을 만들어 250줄 한 곳에서만 쓰고, 같은 묶음 `('pending','queue… | 낮음 | 없음 |
| [C2-010](#c2-010) | 4 | summary_style.py:43-67 (`plain_endings`) | `kiwi_analyzer()` 로 받은 공용 Kiwi 로 `tokenize`·`join` 을 하면서 `kiwi_lock` 을 잡지 않는다. `sentence_… | 낮음(test_summa… | 없음(동시 호출 때 직렬화될 뿐) |
| [C2-011](#c2-011) | 2 | summary_generation.py:43, 73 (같은 값: analysis_model.py:58 `SUMMARY_SAM… | `summary_generation.SAMPLING` 은 지문(73줄)에만 들어가고, 실제 요약 요청은 `analysis_model.generate_summar… | 높음(지문). 단 `co… | 없음(바꾸기 전후 `fingerprint(… |
| [C2-012](#c2-012) | 5 | question_generation.py:270-408 (`generate`, 139줄), 358-379, 259-261 | 한 함수에 클로저 6개(`notify`·`measure`·`ask`·`ask_verify`·`reviewed` + 본문 루프)와 `for 목차 → else → … | 중간(test_quest… | 없음(시드 문자열 `f"{snapshot_… |
| [C2-013](#c2-013) | 2 | question_generation.py:146·216·229 (근거 줄 자르기 `lines[item['evidence_st… | 같은 식이 2~3번씩 반복된다. 1부터 세는 번호를 0부터로 바꾸는 `- 1` 이 여러 곳에 흩어져 있다. | 낮음 | 없음 |
| [C2-014](#c2-014) | 5 | question_generation.py:309-317 (특히 314-315) | 문제 어댑터를 켜는 요청 조각 `dict(lora=[dict(id=0, scale=1.0)])` 을 문제 모듈이 직접 만들어 `sampling` 사전에 섞어 넣… | 중간(C1 파일과 겹침.… | 없음(`lora` 는 지문 `SAMPLIN… |
| [C2-016](#c2-016) | 2 | summary_generation.py:129-134 ↔ question_generation.py:293-298 (`noti… | 생성 함수 둘(목차 `_Caller` 까지 셋)이 같은 준비 코드를 따로 갖고 있다. `256` 은 이름도 근거 주석도 없는 값이 세 곳에 있다(대역 모델용 시… | 중간(C1 의 analy… | 없음(체크포인트 키 `fingerprint… |
| [C2-017](#c2-017) | 2 | question_generation.py:127-132 (`aihub_clock`) | 정수 ms → `'HH:MM:SS.mmm'`. analysis_exports.py:22-27 `clock(ms)` 과 출력이 같다(차이는 `int(ms)` 한 … | 낮음(test_quest… | 없음 |
| [C2-018](#c2-018) | 5 | summary_generation.py:109-194 (`generate`), 153-182, 82-84 | 2단계 요약(159-182)이 else 안에 while 속 while 로 들어 있고 `INSTRUCTION.format(cascade=cascade(…), du… | 낮음~중간(test_su… | 없음(프롬프트 글자·호출 순서·진단 키 유… |
| [C2-021](#c2-021) | 5 |  |  | 낮음 | 없음(`MERGE_INSTRUCTION` … |
| [D-001](#d-001) | 4 | bangul-subtitle-windows/frontend/app.js:269-271 | 작업 기록 선택칸의 '편집' 항목 아이콘을 `edit.innerHTML = '<svg aria-hidden="true"><use href="#i-pencil"/… | 낮음 | 없음(만들어지는 DOM이 같다) |
| [D-002](#d-002) | 4 | bangul-subtitle-windows/frontend/upload.js:211-221, 124 | 끌어다 놓기 처리(`ondrop`)는 `state.busy`와 묶음 상태만 보고 `droppedFiles()`를 부른다. `droppedFiles`의 `walk… | 낮음 | 있음(설정 없는 화면에서 끌어다 놓으면 영… |
| [D-003](#d-003) | 4 | bangul-subtitle-windows/frontend/app.js:419-443 (435줄) | `openBatch(id)`는 `try` 안에서 `GET /api/batches/{id}`가 성공한 뒤에만 `#batch-select` 값을 연 작업에 맞춘다(… | 낮음 | 있음(실패했을 때 선택칸이 '새 작업'으로… |
| [D-004](#d-004) | 4 | bangul-subtitle-windows/frontend/app.js:303, 317-330, 407; generation… | 실시간 연결을 닫는 곳이 네 군데인데 `server-control.js`만 `state.source = null`까지 한다. `connectEvents`의 `q… | 낮음 | 없음(화면에 보이는 것은 같다) |
| [D-005](#d-005) | 3 | bangul-subtitle-windows/frontend/generation-controls.js:549-567, 585-… | 모델 도움말 카드(`#model-help`)의 위치를 옮기려고 nonce가 붙은 `<style>`을 새로 만들어 `<head>`에 붙이고, 그 시트 첫 규칙의 … | 낮음 | 없음(같은 좌표, 같은 `.is-visib… |
| [D-006](#d-006) | 3 | bangul-subtitle-windows/frontend/transcript.js:32; queue-view.js:76 | (1) 자막 줄 앞 공백을 감싼 span마다 `space.hidden = true`를 넣는다. (2) 영상 목록 행의 상대 경로 `small`을 `hidden`… | 낮음 | 없음(보이는 모양 같음). 단 테스트 한 … |
| [D-007](#d-007) | 1 | bangul-subtitle-windows/frontend/progress-status.js:88 | `stage.dataset.active = 'false'`를 매번 적는다. `'true'`를 적는 코드는 없다. | 낮음 | 없음 |
| [D-008](#d-008) | 1 | bangul-subtitle-windows/frontend/generation-controls.js:63, 519 | (1) 63줄의 `typeof renderProgress === 'function'` 검사. `renderProgress`는 먼저 로드되는 `queue-view… | 낮음 | 없음 |
| [D-009](#d-009) | 5 | bangul-subtitle-windows/frontend/progress-status.js:68-156 (특히 78, 85… | `render()` 하나가 89줄이고, 현재 영상 고르기(78줄, 한 줄 약 400자), 경과 문구(85줄, 7단 중첩 삼항), 숨길 단계(113줄, 4단), … | 중간(조건 순서가 곧 동… | 없음(문구는 계약이므로 바꾸지 않는다) |
| [D-010](#d-010) | 5 | bangul-subtitle-windows/frontend/generation-controls.js:274-286, 316-… | 시작 버튼의 `disabled`와 안내 문구(`#start-reason`)를 `updateControls`가 한 번 정하고(320-321줄), 바로 뒤 `upd… | 중간 | 없음(문구·조건 그대로). 참고: `res… |
| [D-011](#d-011) | 2 | bangul-subtitle-windows/frontend/queue-view.js:100-121; generation-co… | (1) "이미 요청 중이면 무시 → `state.busy = true; updateControls()` → `try` → `catch`에서 `toast(erro… | 중간 | 없음 |
| [D-012](#d-012) | 2 | bangul-subtitle-windows/frontend/app.js:240-243, 531-538; generation-… | (1) 초안 비우기 네 줄(`SegmentEditor?.cancel()`, `editing = false`, `overviewDraft = null`, `dra… | 낮음 | 없음 |
| [D-013](#d-013) | 5 | bangul-subtitle-windows/frontend/app.js:15-17, 141, 316, 318, 330, 34… |  | 낮음 | 없음 |
| [D-014](#d-014) | 5 | bangul-subtitle-windows/frontend/upload.js:26-107 (50-72) | `uploadFiles`가 82줄이고, 그 안에 XHR을 Promise로 감싼 `send`(23줄)가 중첩 함수로 들어 있다(콜백 3단). | 낮음 | 없음 |
| [D-015](#d-015) | 5 | bangul-subtitle-windows/frontend/theme.js:26-33 | `getItem`은 첫 줄에서 메모리에 값이 있으면 바로 돌려준다. 그런데 `catch` 안에서 같은 검사를 다시 한다. 그 자리에 오면 메모리에는 값이 없으므… | 낮음 | 없음 |
| [E-001](#e-001) | 1 | frontend/segment-editor.js:20, 699, 706 / frontend/find-replace.js:35… | `window.SegmentEditor`가 `serialize`·`parse`를, `window.FindReplace`가 `show`·`close`를, `win… | 낮음 | 없음 |
| [E-002](#e-002) | 1 | frontend/file-waveforms.js:15, 22, 28, 41-50, 84-85, 87, 185, 211, 21… | 파형 칸은 검토 영역 `#review-waveform` 하나뿐인데, 코드는 "영상마다 여러 칸"을 전제로 한다. `attach(host, fallback, la… | 중간 (`tests/wh… | 있음(일시중지 영상의 파형이 한 박자 빨리… |
| [E-005](#e-005) | 2 | frontend/json-view.js:16-26, 29-51, 53-55 / frontend/result-table.js:… | 세 파일의 뼈대가 같다. `active`·`shown`·`request` 세 변수, `setActive(on)`(버튼 `aria-pressed`, 칸 `hidd… | 중간 (`tests/wh… | 없음(문구·키 구성을 설정으로 그대로 넘길… |
| [E-006](#e-006) | 2 | frontend/analysis.js:32, 35-41, 106, 291-321, 328-348, 461-470 / fron… | 두 파일이 같은 폴링을 따로 갖고 있다(머리말도 "같은 순서·방식"이라 적는다). 같은 것: `POLL_MS = 2500`, 변수 `selected`·`revi… | 중간 (`tests/wh… | 없음 |
| [E-007](#e-007) | 2 | frontend/analysis.js:461-470 | `pagehide`와 `server-shutdown`에 글자 하나 다르지 않은 처리기를 두 번 단다. | 낮음 | 없음 |
| [E-008](#e-008) | 2 | frontend/question-view.js:44-49 / frontend/dictionary-learning.js:24,… | question-view.js의 `element(tag, className, text)`는 `app.js:161-166`의 `node(tag, className… | 낮음 | 없음 |
| [E-009](#e-009) | 2 | (가) frontend/video-review.js:218 / analysis.js:168 / segment-editor.j… | (가) "구간 ID → 자막 행" 표 `new Map([...querySelectorAll('.segment')].map(row => [row.dataset.s… | 중간 (여러 파일에 걸친… | 없음 |
| [E-010](#e-010) | 2 | frontend/analysis.js:106, 217 / whole-summary.js:31, 81 / segment-edi… | 상태 이름 목록이 파일마다 글자로 박혀 있다. `['queued', 'running']`(진행 중) 세 번, `['stopped', 'stop_requested… | 낮음(한 파일 안) / … | 없음 |
| [E-012](#e-012) | 2 | frontend/segment-editor.js:228, 305-307 / 162, 169, 370 / 252-255, 45… | (가) `describe`(228줄)가 `timecode(x).replace(',', '.')`를 직접 쓰는데 같은 파일에 그 일을 하는 `stamp()`(30… | 낮음 | 없음 (오류 문구는 글자 그대로 둔다) |
| [E-014](#e-014) | 3 | frontend/analysis.js:47-50 | 목차/요약 버튼에 `aria-expanded`를 적고, 같은 값으로 `overview-active` 클래스도 켜고 끈다. CSS에는 이미 `aria-expand… | 낮음 | 없음 |
| [E-017](#e-017) | 5 | frontend/segment-editor.js:81, 148-174, 238-278, 284-301, 335-362, 36… | "한 줄 한 동작" 기준과 거리가 멀다. 쉼표로 이은 선언(149, 157, 159, 252, 284, 286, 336, 338, 366, 368, 371, 3… | 낮음 (`tests/co… | 없음 (화면 문구는 글자 그대로) |
| [E-018](#e-018) | 5 | frontend/analysis.js:198-268(특히 202, 215, 223-230, 265) / frontend/wh… | 4.3이 금지한 3단 이상 중첩 삼항이 있다: analysis.js:265(5단), whole-summary.js:78(6단), :105(3단), file-wa… | 낮음~중간 (문구·버튼 … | 없음 |
| [E-019](#e-019) | 5 | frontend/history.js:71-72, 90, 116, 169-170, 176-177, 182, 190, 223-2… | (가) "영구 삭제 / 복원 / 삭제" 세 갈래를 `purge ? … : trash ? … : …`로 네 번 따로 고른다(169-170, 177, 182, 19… | 낮음 (`tests/hi… | 없음 |
| [E-020](#e-020) | 5 | frontend/korean-review.js:20, 26, 129, 188 / frontend/find-replace.js… | korean-review.js:129는 조건 14개를 `&&`로 이은 한 줄(약 450자)이다. :188은 `a // b && c`를 괄호 없이 쓴다. `RES… | 낮음 | 없음 |
| [F-002](#f-002) | 1 | style.css:6 의 `.progress-label`(3규칙: `.progress-label`, `.progress-la… | 예전 화면 구조(탭, 진행 라벨, 업로드 버튼 줄, 검토 제목 줄)의 선택자다. 지금 HTML·JS 어디에도 이 클래스·id 를 붙이는 곳이 없다. `.stat… | 낮음 | 없음 |
| [F-003](#f-003) | 1 | style.css:6 (`.results .section-heading` 계열은 아래 다른 파일), subtitle-work… | 오른쪽 패널(`.results`)에는 이제 `.section-heading` 이 없다(index.html:119-183: `.result-top` 안은 `h2.… | 낮음 | 없음 |
| [F-004](#f-004) | 1 | subtitle-workspace.css:123(`.workspace`), 127(`.results`); video-revi… | 앞 파일의 미디어 쿼리 안 규칙을, 맨 뒤 workspace-shell.css 의 **조건 없는** 같은 선택자가 덮는다(미디어 쿼리는 명시도를 올리지 않는다)… | 중간(같은 블록 안의 산… | 없음(계산상) |
| [F-005](#f-005) | 1 | tokens.css:107·255(`--color-sidebar-progress-fill`), 193·324(`--color… | 앞의 7개는 어떤 CSS 의 `var()` 에도, JS·HTML 에도 없다. 뒤의 6개는 쓰는 곳이 한 곳뿐인데 그 선언이 뒤 규칙에 덮여 있다: `--over… | 낮음(앞 7개) / 중간… | 없음. 단 `--shadow-toast` … |
| [F-008](#f-008) | 6 | style.css(8줄, 실제 규칙 150개가 두 줄에 압축), segment-editor.css(5줄, 규칙 17개가 한 … |  | 낮음((1)) / 중간(… | 없음(순서 유지 시) |
| [F-009](#f-009) | 2 | header.css:72-81 ↔ 141-142 ↔ 161-162, header.css:102-107 ↔ 124-130 ↔ … | `.connection .server-shutdown` 을 세 번 다시 그린다. 72줄의 padding·border-radius·background·font-s… | 중간(`tests/hea… | 없음 |
| [F-011](#f-011) | 2 | tokens.css:201-202, 334-335; workspace-controls.css:28 | `--select-chevron` 과 `--select-chevron-sidebar` 는 라이트에서도 다크에서도 값(약 250자 data URL)이 글자 하나까… | 낮음 | 없음 |
| [F-012](#f-012) | 5 | workspace-shell.css:219, 223; header.css:82, 86, 87; tokens.css:8, 65… | tokens.css 머리말은 "다른 CSS 파일은 값을 직접 쓰지 않는다"고 하지만, | 낮음 | 없음(값을 옮기기만 함) |
| [F-013](#f-013) | 5 | dictionary-learning.css:4(`var(--color-surface-subtle, #f6f9fc)`), se… | 대체값이 붙은 토큰은 모두 `:root` 에 늘 정의되어 있어 대체값이 쓰일 일이 없다. `#f6f9fc`·`#ccd6df` 는 지금 팔레트에 없는 옛 색이다.… | 낮음 | 없음 |
| [F-015](#f-015) | 2 | korean-review.css:7 ↔ 9-13, 17 ↔ 19 | `.review-backdrop` 이 `white-space: pre-wrap; overflow-wrap: anywhere` 를 정한 뒤 `#subtitle-b… | 낮음(`tests/whi… | 없음(대화상자 `#recognition-b… |
| [F-016](#f-016) | 1 | style.css:8 `.workflow-stages[hidden]{display:none}`; segment-editor.… | `[hidden]{display:none!important}`(style.css:6)가 이미 모든 `hidden` 을 처리하므로 `.workflow-stages… | 낮음 | 없음(`!important` 가 있는 한)… |
| [F-017](#f-017) | 5 | workspace-shell.css:341-342, 495-502, 216-218, 523, 533-534 | 341-342줄 주석이 "줄바꿈(" 다음에 실제 줄바꿈 문자가 들어가 두 줄로 끊겼다(`\n` 을 글자로 쓰려던 것). 슬라이더 블록은 한 줄 400~530자 … | 낮음 | 없음 |
| [F-018](#f-018) | 2 | workspace-shell.css:398-402 ↔ 406-410 ↔ 441-445; 400 ↔ 408 ↔ 443; 418… | 곁 패널 세 종류가 같은 틀을 따로 적는다. `.json-view`·`.question-view`·`.result-table` 은 `flex:1; min-hei… | 낮음 | 없음 |
| [G-001](#g-001) | 4 | bangul-subtitle-windows/scripts/test.ps1:13, 23, 26 · scripts/test.sh… | ruff 대상과 node 검사 파일 목록이 다섯 곳에 따로 적혀 있고 서로 다르다. | 낮음 | 있음(검사 범위가 넓어진다. `prepar… |
| [G-002](#g-002) | 2 | bangul-subtitle-windows/prepare_analysis.py:49-56 (`fetch`) · downloa… | "대상이 링크면 거부 → 이미 있고 크기·SHA256 이 맞으면 건너뜀 → 'Downloading …' 출력 → `fetch_verified`" 가 네 군데에 … | 중간(테스트가 내부 이름… | 없음(문구를 그대로 넘길 때). `prep… |
| [G-003](#g-003) | 2 | bangul-subtitle-windows/download_models.py:51-57 (`sha256`) ↔ backend… | 파일을 나눠 읽어 SHA256 을 내는 같은 함수가 둘이다(블록 크기만 8MiB / 1MiB). `download_models.sha256` 은 `prepare… | 낮음 | 없음(3GB 해시 시간은 블록 크기 차이만… |
| [G-004](#g-004) | 2 | bangul-subtitle-windows/prepare_gpu.py:46-47, 53-54 ↔ windows_environ… | pip 설치 명령 앞부분(`[sys.executable, '-u', '-m', 'pip', 'install', '--disable-pip-version-chec… | 낮음 | 없음 |
| [G-005](#g-005) | 5 | bangul-subtitle-windows/download_models.py:60-127 (`transfer`), 96-11… | `transfer` 가 68줄이고 안에 `fetch_range` 클로저가 있다(작은 파일 받기, HEAD 로 최종 주소 얻기, 이어받기 기록 읽기, 구간 받기,… | 중간(이어받기·부분 파일… | 없음 |
| [G-006](#g-006) | 1 | bangul-subtitle-windows/start_windows.bat:23, 27, 73-82 (`:use_ready_… | 2026-11-16 결정으로 Python 후보는 `.venv` 하나뿐인데 "Python 후보마다 --check", "맞지 않아도 다음 후보로 넘어가도록 항상 0… | 낮음 | 없음(`BANGUL_PYTHON` 이 상대… |
| [G-007](#g-007) | 1 | bangul-subtitle-windows/prepare_analysis.py:34 (`MODEL_FILE`), 90, 12… | `MODEL_FILE = DEFAULT_SPEC.filename` 은 테스트 한 줄(`assertEqual(prepare_analysis.MODEL_FILE, … | 낮음 | 없음 |
| [G-010](#g-010) | 4 | bangul-subtitle-windows/run_windows.py:582-617 (`main`), 588 | `main` 의 docstring 은 "오류는 launcher.log 에 남기고 1을 돌려준다"인데 `configure_environment()` 는 `try`… | 낮음 | 있음(그 실패 때 traceback 대신 … |
| [G-011](#g-011) | 5 | bangul-subtitle-windows/run_windows.py:265-315 (`chrome_path`), 291-3… | `chrome_path` 가 51줄이고 레지스트리 부분이 `if → try → for → for → try → with` 6단 중첩이다. `start_serve… | 낮음 | 없음 |
| [G-017](#g-017) | 4 | setup_windows.bat:20, 49, 83, 137 · start_linux.sh:27, 33, 48, 70-71,… |  | 낮음(`RUNTIME_T… | 없음(`RUNTIME_TAG`) / 있음(… |
| [G-020](#g-020) | 1 | bangul-subtitle-windows/models/MODEL_MANIFEST.json:2-3, 8, 19, 30 | `version`·`default_model`·모델마다의 `directory` 를 읽는 코드가 없다. `download_models.models()` 는 `['… | 낮음 | 없음 |
| [G-021](#g-021) | 1 | .gitignore:21, 25, 27, 29-33 |  | 낮음(21·25·27줄 … | 없음 |
| [G-022](#g-022) | 5 | .editorconfig:9-12 · .gitattributes:7-8 | `.editorconfig` 는 기본 들여쓰기 4칸이고 2칸 묶음에 `sh`·`bat` 가 없다. 실제로는 `start_linux.sh`·`setup_windo… | 낮음 | 없음 |
| [H1a-002](#h1a-002) | 6 | bangul-subtitle-windows/tests/test_summary_roles.py:78-82, test_summa… | `SummaryUpgradeTests.setUp` 이 `summary_fixture.SummaryServiceTests('test_status_and_navig… | 낮음 | 없음 |
| [H1a-003](#h1a-003) | 2 | bangul-subtitle-windows/tests/test_analysis_execution.py:31-48, test_… | `Analyses` 단위 시험 준비가 세 벌이다. 셋 다 "임시 폴더 `Store(.../workspace.sqlite3)` → `Worker()` 대역 → `… | 낮음 | 없음 |
| [H1a-004](#h1a-004) | 2 | (가) test_questions.py:80-84 와 test_summary.py:73-77, (나) test_analysi… | (가) "자막 하나씩 소유하는 목차 목록" 도우미 `chapters` 가 두 벌이다. 차이는 `summary` 값을 받는지뿐이다. (나) "입력 → `Model… | 낮음 | 없음 |
| [H1a-005](#h1a-005) | 1 | bangul-subtitle-windows/tests/test_analysis_topics.py:105 (인자 `merge`… | `Model.__init__(self, budget=2800, split=False, merge=True, compact=False)` 에서 `merge`·`c… | 낮음 | 없음 |
| [H1a-006](#h1a-006) | 1 | test_analysis_chapters_only.py:6·8, test_analysis_embedding.py:8·79-8… | 머리말·테스트 이름이 지금 없는 검사를 설명한다. | 낮음 | 없음 |
| [H1a-007](#h1a-007) | 1 | bangul-subtitle-windows/tests/test_analysis_default.py:55 (상대: bangul… | `self.assertEqual(prepare_analysis.MODEL_FILE, DEFAULT_SPEC.filename)`. 그런데 `prepare_anal… | 낮음 | 없음 |
| [H1a-008](#h1a-008) | 4 | bangul-subtitle-windows/tests/test_analysis_compat.py:145, 150, 152 | `test_s1_t04_hashes_preserve_unicode_order_and_time` 이 "분해형(NFD) `가` 와 조합형(NFC) `가` 의 해시가… | 낮음 | 없음 |
| [H1a-009](#h1a-009) | 4 | bangul-subtitle-windows/tests/test_analysis_default.py:60-62, test_an… | 실제 `LlamaTextModel(...)` 을 환경 변수 격리 없이 만들고 `model.model.name == DEFAULT_SPEC.filename`(또는… | 낮음 | 없음 |
| [H1a-010](#h1a-010) | 5 | test_analysis_default.py:66, 80, 86 / test_questions.py:91, 225 / tes… |  | 낮음 | 없음 |
| [H1a-011](#h1a-011) | 2 | bangul-subtitle-windows/tests/test_questions.py:104, 131, 147, 160, 1… | `generate(self.sample, self.model, lambda: None, chapters=chapters(self.sample))` 가 `Ques… | 낮음 | 없음 |
| [H1a-012](#h1a-012) | 2 | bangul-subtitle-windows/tests/test_analysis.py:248, 348-349 | 248줄 `assertEqual(data['analysis_id'], result['analysis_id'])` 는 같은 메서드 225줄(`downloaded[… | 낮음 | 없음 |
| [H1b-001](#h1b-001) | 1 | test_basis_worker_errors.py:40-47 (`process(self, audio=None, load=No… | `process` 의 `audio` 인자는 어떤 테스트도 넘기지 않는다(호출은 `process(load=...)` 54줄, `process()` 62·68줄뿐)… | 낮음 | 없음 |
| [H1b-002](#h1b-002) | 1 | test_basis_dispatch.py:1-7, test_basis_worker_errors.py:3-5, test_wor… | 8.5 5단계가 테스트 메서드는 지웠지만 모듈 머리말은 그대로다. basis_dispatch 는 "Worker 추론 옵션·오디오 트랙 검사(NO_AUDIO_ME… | 낮음 | 없음 |
| [H1b-003](#h1b-003) | 1 | test_server_shutdown.py:106; test_compute_device.py:19-29, test_prepa… | (가) `batch_id = batch['id'] if isinstance(batch, dict) else batch`: `Store.register` 는 문자… | 낮음 | 없음. 단 `python tests/tes… |
| [H1b-004](#h1b-004) | 2 | "임시 폴더 + Store + 가짜 영상 1개 등록 + start(+claim)" 준비 코드. test_basis_worke… | `dict(id=..., name=..., relative_path=..., path=source, digest='a' * 64, duration=...)` 를… | 중간 (16개 파일에 걸… | 없음 |
| [H1b-005](#h1b-005) | 2 | `client.__enter__()` + `addCleanup(lambda: client.__exit__(None, None… | 컨텍스트 관리자를 손으로 열고 닫는 2~3줄이 13곳에 있다. | 낮음 | 없음 (정리 순서는 둘 다 등록 역순) |
| [H1b-006](#h1b-006) | 2 | test_video_workflow.py:347-350 ↔ 364-370(`later_batch`), 490-494 ↔ 17… | 이미 있는 헬퍼와 같은 코드를 테스트 본문에 다시 쓴 곳들이다. | 낮음 | 없음 |
| [H1b-007](#h1b-007) | 2 | (가) 합성 WAV: test_clip_retry.py:74-80 ↔ test_waveforms.py:38-53(`signa… | 같은 준비 코드가 파일마다 있다. (나)는 테스트 모듈끼리 import 한다. | 낮음 | 없음 |
| [H1b-009](#h1b-009) | 2 | test_checkpoint_transcribe_paths.py:309-316 `test_invalid_raw_is_reje… | `Checkpoints.validate_raw` 에 빈 글·NaN 끝 시각·시작=끝·겹침 4건을 넣어 DomainError 를 본다. 클래스는 transcrib… | 낮음 | 없음 (검사하는 동작은 줄지 않는다) |
| [H1b-015](#h1b-015) | 4 | test_completion_contract.py:42·55·95, test_readable_cues.py:344 | SQL 문자열 값을 큰따옴표로 쓴다(`WHERE id="job"`, `SET state="stop_requested"`, `segmentation_mode="a… | 낮음 | 없음 |
| [H1b-020](#h1b-020) | 5 | test_launcher_ports.py:29·37·44-45, test_waveforms.py:213, test_prepa… | `with patch.object(...), patch.object(...)` 처럼 줄 이음이 사라져 한 줄에 공백 17칸으로 이어진 `with` 가 3줄 있다… | 낮음 | 없음 |
| [H1b-023](#h1b-023) | 6 | test_video_workflow.py:37 `from test_summary import Model`, test_wave… | 가짜 모델·합성 영상이 테스트 파일 안에 있어 다른 테스트가 그 파일을 import 한다. `Model` 은 test_summary → test_analysis… | 낮음 | 없음 |
| [H1b-024](#h1b-024) | 4 | test_waveforms.py:137-155 `test_same_video_request_waits_for_the_runn… | 자식 프로세스가 1초 자는 동안 (1) `service.active` 가 설 때까지 기다리고 (2) 다른 WAV 를 만들고(147-148) (3) 다른 영상 요… | 낮음 | 없음 |
| [H2a-001](#h2a-001) | 1 | bangul-subtitle-windows/tests/test_whitebox_batch_upload.py:1138-1146… | 파일 중간에서 `from test_analysis import Model as AnalysisModel`을 `try/except Exception`으로 감싸고,… | 낮음 | 없음(검사 2개는 지금도 항상 실행된다) |
| [H2a-002](#h2a-002) | 4 | bangul-subtitle-windows/tests/test_whitebox_batch_upload.py:46, 1646-… | `UploadRouteTests`는 환경 변수 `SUBTITLE_FFMPEG`가 가리키는 FFmpeg 실행 파일이 없으면 클래스째 SKIP 된다. `synthe… | 낮음 | 있음(테스트 실행 결과만): FFmpeg … |
| [H2a-003](#h2a-003) | 4 | bangul-subtitle-windows/tests/test_whitebox_batch_upload.py:49-51 (사용… | `junction()` 헬퍼가 `_winapi.CreateJunction`을 부른다. 이 모듈은 Windows 에만 있다. 헬퍼를 쓰는 검사 4개(`FileSa… | 낮음 | 없음(Windows). Linux 에서는 … |
| [H2a-004](#h2a-004) | 4 | bangul-subtitle-windows/tests/test_whitebox_batch_upload.py:1061 | `INSERT INTO renders VALUES (?,?,0,'completed',?,NULL,?)`로 열 이름 없이 7개 값을 넣는다. `renders` 표… | 낮음 | 없음 |
| [H2a-005](#h2a-005) | 1 |  |  | 낮음 | 없음 |
| [H2a-006](#h2a-006) | 4 |  |  | 낮음 | 없음(제품). 테스트는 실패 시 문구가 분… |
| [H2a-007](#h2a-007) | 2 | bangul-subtitle-windows/tests/test_whitebox_batch_upload.py | 같은 준비 코드가 클래스마다 복사돼 있다. | 낮음 | 없음(assert 는 그대로 둔다) |
| [H2a-008](#h2a-008) | 2 | bangul-subtitle-windows/tests/test_whitebox_text.py | 같은 입력 데이터를 검사마다 다시 만든다. | 낮음 | 없음 |
| [H2a-009](#h2a-009) | 5 | bangul-subtitle-windows/tests/test_whitebox_text.py:547-549 | 자막 행 수 상한 초과를 검사하려고 `patch('backend.app.segment_edits.len', create=True, side_effect=lamb… | 낮음 | 없음 |
| [H2a-011](#h2a-011) | 5 |  | 소스에 눈에 보이지 않는 문자가 그대로 들어 있다. text 308 은 `'<U+FEFF>'.encode('utf-8')`(빈 따옴표로 보인다), diction… | 낮음 | 없음(문자열 값이 같다) |
| [H2a-012](#h2a-012) | 5 |  | 사전 파일의 주석은 결함을 `Regression D1`~`D6`으로 부르는데, 파일 머리 설명(5-6줄)과 WHITE_BOX_TEST_PLAN.md(53-58줄… | 낮음 | 없음 |
| [H2a-013](#h2a-013) | 5 |  |  | 낮음 | 없음(테스트 개수만 늘어난다) |
| [H2a-014](#h2a-014) | 5 |  | text 파일은 검사 메서드마다 `from backend.app.xxx import ...`를 다시 쓴다(약 55곳). 같은 묶음의 batch_upload·di… | 낮음 | 없음. 단, 모듈 하나가 import 에 … |
| [H2a-017](#h2a-017) | 5 |  | 왜 그 값인지 읽어서는 알 수 없는 숫자가 있다. batch_upload: `len(logs.output) == 3`(368), `len(calls) > 3`(… | 낮음 | 없음(값이 같다). 다만 제품 상수에서 계… |
| [H2b-001](#h2b-001) | 2 | run_review_browser.py:23-77, run_analysis_browser.py:45-99, run_wavef… | 합성 서버 세 개가 같은 뼈대를 각자 들고 있다. (1) PyAV 로 160x90 검은 화면 영상 만들기(프레임 반복·flush), (2) `create_app… | 중간 (Playwrigh… | 없음(waveform 서버에 `timeou… |
| [H2b-002](#h2b-002) | 6 | run_generation_browser.py:18-51, run_history_browser.py:22-63, run_wh… | 파생 서버가 기능을 덧붙이려고 다른 모듈의 전역을 바꿔치기한다. generation·history 는 `main.create_app = factory` 로 제품… | 중간 (generatio… | 없음 |
| [H2b-003](#h2b-003) | 1 | run_analysis_browser.py:25-26, 36, 85-87 | 모델 호출 횟수를 세는 `model_calls` 목록과 그것을 돌려주는 `/api/qa/model-calls` 라우트. 주석은 "검사 스크립트가 읽는다"이지만 … | 낮음 | 없음 |
| [H2b-004](#h2b-004) | 1 | run_review_browser.py:67-71, run_analysis_browser.py:89-93, run_wavef… | 서버를 정상 종료시키는 `/api/qa/shutdown` 라우트가 세 파일에 같은 모양으로 있다. 부르는 곳은 `web_design.spec.cjs:411` 하… | 낮음 (web_desig… | 없음 |
| [H2b-006](#h2b-006) | 5 | run_summary_quality.py:6 / run_analysis_smoke.py:12 / support/__init_… | 지금 코드와 맞지 않는 설명이 남아 있다. | 낮음 | 없음(테스트 메서드 이름 하나가 바뀐다) |
| [H2b-008](#h2b-008) | 1 | test_whitebox_core_summary.py:25-32, 46 / test_whitebox_core_store.py… |  | 낮음 | 없음(검사하는 조건은 그대로) |
| [H2b-010](#h2b-010) | 2 | run_analysis_quality.py:103-137 ↔ backend/app/instance_lock.py:28-59 | `own_workspace` 가 앱의 인스턴스 잠금(`data/instance.lock`, Windows 는 `msvcrt.locking` 1바이트와 빈 파일에… | 낮음 (`test_ana… | 있음(수동 도구가 이중 실행 때 내는 예외… |
| [H2b-011](#h2b-011) | 4 | run_summary_quality.py:133-134 / run_pipeline_timing.py:174, 196, 200… |  | 낮음 (수동 도구만 바뀐… | 있음(환경 변수로 옮긴 작업 폴더를 따르게… |
| [H2b-013](#h2b-013) | 2 | test_whitebox_core_main.py:213-222, 233-235 / test_whitebox_core_work… | 단언 단위로 대조해 다른 파일이 이미 같은 동작을 검사하는 것 네 곳. | 낮음 | 없음(테스트 3개와 단언 2줄이 줄고 1줄… |
| [H2b-015](#h2b-015) | 6 | 열 이름 없는 INSERT: test_whitebox_core_checkpoints.py:49, 108 / test_whit… |  | 낮음(열 이름) / 중간… | 없음 |
| [H2b-019](#h2b-019) | 5 | test_whitebox_core_main.py:117, 125, 275 / test_whitebox_core_worker.… |  | 낮음 | 없음 |
| [I1-001](#i1-001) | 6 | bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:1-5283 (대표 흔… | 파일 대부분이 "번들/축약본을 포매터로 다시 편" 모양이다. 쉼표로 이은 선언(`const fs = require(...),\n path = ...` 11-12… | 낮음 | 없음 |
| [I1-002](#i1-002) | 6 | bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:138-5283, ba… | 화면 전 영역의 분기 검사가 한 파일·한 `for` 루프에 있다. 서버 종류(review·generation·history)도 섞여 있다. | 중간 (테스트 순서·서버… | 없음(제품 코드 불변). 테스트 실행 시간… |
| [I1-003](#i1-003) | 2 | bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs (아래 줄 번호) | 같은 준비·조작 코드가 테스트마다 복사돼 있다. | 낮음 (테스트 자신이 검… | 없음 |
| [I1-004](#i1-004) | 2 | bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:25, 52-63, 1… | (a) `fakeReview`(용어 검토 응답 `issues: []` 흉내)와 같은 코드가 다른 spec 9곳에 있다: editor-density:64, row… | 중간 (여러 spec 파… | 없음 |
| [I1-005](#i1-005) | 2 | bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:4503-4515·45… | 세 테스트가 `open()`을 쓰지 않고 `server()`·`browser.newContext`·`pageerror`·`fakeReview` route·테마 … | 낮음 | 없음(세 테스트에 dialog 기본 dis… |
| [I1-006](#i1-006) | 1 | bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:114-116, 362… | (a) `open()`이 돌려주는 `dialog: fn => { page.__dialog = fn; }`(114-116)를 받는 테스트가 없다. 모든 테스트가 … | 낮음 | 없음 |
| [I1-007](#i1-007) | 4 | bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:1517-1541(특히… | 합성 서버 SSE 는 약 1초마다 저장된 묶음을 보낸다(파일 주석 1076·2128). 테스트는 `page.evaluate`로 `state.batch`·`sta… | 중간 (1408 테스트는… | 없음(제품 코드 불변) |
| [I1-008](#i1-008) | 4 | bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:508, 701, 18… | `waitForTimeout`/`setTimeout` 고정 대기 20곳(Grep `waitForTimeout/setTimeout\(`) 중 위 16곳은 "늦은 … | 낮음 | 없음 |
| [I1-009](#i1-009) | 4 | bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:4534·4578, 4… |  | 낮음 | 없음 |
| [I1-010](#i1-010) | 4 | bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:27-41(서버 캐시)… | 같은 테마의 테스트들이 합성 서버 하나(kind:theme)를 이어 쓴다. generation 서버는 "다음 검사가 '앞 작업 대기'에 걸리지 않도록" 테스트 … | 중간 | 없음 |
| [I1-012](#i1-012) | 5 | bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs: 2989-3391(4… | 테스트 하나가 한 페이지에서 5~8개 주제를 차례로 검사한다(제목에 쉼표로 나열). 앞에서 실패하면 뒤 검사가 가려지고, 실패 줄만으로 어느 주제인지 알기 어렵… | 낮음 | 없음 |
| [I1-013](#i1-013) | 5 | bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:2304, 2736, … |  | 낮음 | 없음 |
| [I1-014](#i1-014) | 5 | bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs 전반. 대표: 32, … | 한 줄 `if`/`for` 본문, 쉼표 선언, 한 글자 이름(route 콜백 `r`, 응답 `d`/`c`/`b`, 요소 `e`/`t`, `f = window.f… | 낮음 | 없음 |
| [I2-001](#i2-001) | 4 | 합성 서버 작업 폴더를 만드는 20곳 전부. `stage-slider-geometry.spec.cjs:38`(`.state/… | spec 마다 `fs.mkdtempSync(...)` 또는 `'fixture-' + Date.now()` 로 서버 작업 폴더(합성 `review.mp4`, SQ… | 낮음(테스트 준비 코드만… | 없음(검사 내용 불변. 디스크에 남는 것만… |
| [I2-002](#i2-002) | 4 | stage-slider-geometry.spec.cjs:191-209 | `setOutputStage(...)` 뒤 `requestAnimationFrame` 두 번을 기다린 다음 `element.getAnimations()` 에 `… | 낮음 | 없음(같은 사실을 시점과 무관하게 확인한다) |
| [I2-003](#i2-003) | 4 | (가) theme.spec.cjs:225, 253, 384 / theme-polish.spec.cjs:155 (나) them… | (가) 테마 버튼을 누른 뒤 `sleep(200)`·`sleep(210)`·`waitForTimeout(210)` 으로 기다린다. 기다리는 대상은 `fronte… | 낮음 | 없음(검사 조건은 같고 기다리는 방법만 바… |
| [I2-005](#i2-005) | 1 | web_design.spec.cjs:409-417 | `finally` 에서 서버마다 `fetch(url + '/api/qa/shutdown', {method: 'POST'})` 를 보내고 400ms 를 기다린 뒤… | 낮음 | 없음 |
| [I2-006](#i2-006) | 1 | whitebox-status.spec.cjs:64 / theme.spec.cjs:267-268 / theme-polish.s… | (가) `geometry.color` 를 계산하지만 67-68줄은 `sameRow`·`rightAligned` 만 쓴다. (나) "비동기 대체 확인도 수락한다"… | 낮음 | 없음 |
| [I2-007](#i2-007) | 2 | 준비 코드가 spec 마다 복사돼 있다. | 서버·브라우저·페이지를 여는 20~30줄이 spec(일부는 test)마다 반복된다. I1 의 `whitebox-frontend.spec.cjs` 는 같은 일을 … | 중간(spec 18개에 … | 없음 |
| [I2-008](#i2-008) | 2 | editor-density:23-31, 236-250 / history:25-32, 192-204 / light-sideba… | 여섯 spec 이 같은 "실패를 모았다가 끝에 한 번 던지기"를 각자 갖고 있다: `checks`·`failures`·`errors` 배열, `check(nam… | 낮음 | 없음(실패 문구가 spec 마다 조금 다른… |
| [I2-009](#i2-009) | 2 | light-sidebar:72-77 / theme:54-93, 504-509 / web_design:153-194 | WCAG 명암비 계산(`rgb`·`lum`·`ratio`)이 네 번 적혀 있다. 화면의 모든 글자를 훑는 검사는 `theme.spec.cjs:54-93`(`au… | 낮음 | 없음(제외 선택자를 인자로 유지할 때) |
| [I2-011](#i2-011) | 2 | whitebox-editor.spec.cjs 안: 행 메뉴를 열고 항목 누르기 10회(141-145, 168-172, 180… | 버튼 한 번 누르는 동작이 4~5줄(역할·이름·exact)로 풀려 반복되어, 515줄짜리 test 에서 실제 시나리오가 잘 보이지 않는다. | 낮음 | 없음 |
| [I2-012](#i2-012) | 2 | test_frontend_values.cjs:29-43 ↔ test_waveform_timing.cjs:17-27 / int… | (가) 프런트 소스에서 `function 이름(` 선언을 중괄호 수로 잘라 내는 `declaration` 이 두 Node 검사에 따로 있다(인자 모양만 다르다)… | 낮음 | 없음 |
| [I2-013](#i2-013) | 5 | whitebox-editor.spec.cjs:90-604(515줄, test 하나) / theme.spec.cjs:94-54… | spec 하나가 test 하나이고 그 안에 열 가지 안팎의 시나리오가 이어진다. `expect` 를 쓰는 whitebox-editor·generation-sta… | 낮음(`test.step… | 없음 |
| [I2-015](#i2-015) | 5 | test_quality_garbled.cjs:1-17 | 파일 머리 설명이 없고 공백 없이 붙여 쓴 서식이다(`const assert=require(...)`, 한 줄 `for(...)assert.equal(...)`… | 낮음 | 없음 |
| [I2-017](#i2-017) | 5 | stage-slider-geometry.spec.cjs:2, 6 / test_frontend_values.cjs:1-6, 2… | (가) 머리 설명은 "단계 1~3", "0·50·100%" 라고 하지만 코드는 4단계를 3등분 자리에서 잰다(121줄 `[1, 2, 3, 4]`, 158줄 `(… | 낮음 | 없음 |
| [I2-018](#i2-018) | 5 | spec 17개의 `require('playwright/test')` + `require('playwright')`(예: c… | `tests/package.json:9` 가 선언한 의존성은 `@playwright/test` 하나인데, 17개 spec 은 그 패키지가 끌어오는 `playwr… | 낮음 | 없음 |
| [I2-020](#i2-020) | 5 | whitebox-batch.spec.cjs:67-68 / whitebox-editor.spec.cjs:314 | 받은 ZIP 을 검증하는 Python 코드가 한 줄 문자열이다. whitebox-batch 쪽은 약 480자에 조건식이 세 겹으로 들어 있어(`... if f=… | 낮음 | 없음 |
| [I2-021](#i2-021) | 4 | whitebox-shutdown.spec.cjs:104-107 | `page.once('dialog', d => { expect(d.message()).toContain('저장되지 않은'); return d.dismiss();… | 낮음 | 없음 |
| [I2-022](#i2-022) | 4 | integration_real.cjs:34-38, 114 | (가) 작업 폴더가 저장소 안인지 `work.startsWith(path.resolve(app, '..') + path.sep)` 로 본다. Windows 에서… | 낮음(수동 실행 스크립트) | 없음 |

### 묶음 A1: 백엔드 앱 골격·설정·공용

#### A1-005
- 분류: 5 읽기 어려운 코드(사실과 다른 주석)
- 위치:
  - bangul-subtitle-windows/backend/app/api_models.py:19 ("StartBody·SaveBody 는 main.py 에서도 다시 내보낸다")
  - bangul-subtitle-windows/backend/app/api_models.py:5-6 (쓰는 라우트 파일에 `analysis_routes` 누락, `OverviewBody`는 거기서만 쓴다)
  - bangul-subtitle-windows/backend/app/upload_routes.py:45 (A1-002)
  - bangul-subtitle-windows/backend/app/main.py:379 ("── 미들웨어" 머리말 바로 아래 380-381줄이 목차 라우트 등록이다)
  - bangul-subtitle-windows/backend/app/diagnostics.py:4-6 ("쓰는 곳"에 `question-errors.jsonl` 누락, main.py:194 가 만든다)
  - bangul-subtitle-windows/backend/app/config.py:15 ("표준 라이브러리만" → 183줄에서 `compute_device`를 쓴다)
- 현재: 과거 정리(8.5 3단계에서 `main.__all__` 재export 제거 등) 뒤에 남은 설명이 코드와 다르다.
- 고칠 방법: 주석·docstring 문장만 고친다. main.py:379 는 머리말을 "목차 라우트(가장 먼저 등록)"와 "미들웨어"로 나눈다. 등록 순서는 `tests/test_behavior_baseline.py`가 고정하므로 코드 줄은 옮기지 않는다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(api_models 는 클래스 docstring 이 아니라 모듈 docstring 이라 스키마에 영향 없음)
- 확인: `from backend\.app\.main import .*` → `SaveBody`·`StartBody`를 main 에서 가져오는 곳 0건(test_behavior_baseline.py:23, test_turbo_only.py:14 는 api_models 에서 직접). `OverviewBody` → analysis_routes.py:27·115. `question-errors` → main.py:194
- 판정: 고칠 목록

#### A1-006
- 분류: 4 문제를 일으킬 수 있는 코드(이벤트 루프 안의 동기 DB 호출)
- 위치: bangul-subtitle-windows/backend/app/batch_routes.py:51, bangul-subtitle-windows/backend/app/video_routes.py:56-59
- 현재: 두 라우트는 `async def`인데 SQLite 조회를 이벤트 루프에서 바로 한다. `events`는 첫 `store.batch()`(묶음+영상 전체 조회, `timeout=30` 연결)를 루프에서 하고, 같은 함수 63·77줄은 "업로드 수신·ZIP 전송을 막지 않게" 스레드로 돌린다. `video_waveform`은 `store.job()`(조회 + 모델 이력 확인)을 루프에서 한다.
- 지금 일어나는 경로: 묶음을 열 때마다 SSE 연결 1회, 파형은 목록의 영상마다 1회(`file-waveforms.js:361`). 쓰기 잠금 대기가 걸리면 그동안 업로드 수신·ZIP 전송·다른 SSE 가 함께 멈춘다. 평소에는 수 ms 다.
- 고칠 방법: `initial = await asyncio.to_thread(app.state.store.batch, batch_id)`, `job = await asyncio.to_thread(app.state.store.job, job_id)`. `DomainError`는 그대로 올라와 404·410 응답이 같다. video_routes 에 `import asyncio` 추가.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `async def` 를 A1 파일에서 검색 → 라우트는 `video_waveform`, `events`, `batch_download_file` 세 개와 main 의 예외 처리기 2개(입출력 없음), lifespan(시작·종료 때만 실행되어 차단해도 받는 요청이 없다)
- 판정: 고칠 목록

#### A1-009
- 분류: 6 구조 문제(다른 모듈의 비공개 필드 직접 사용)
- 위치: bangul-subtitle-windows/backend/app/batch_download_routes.py:86
- 현재: 라우트가 `task['_cancel'].is_set()`으로 `BatchDownloads` 내부 필드를 직접 읽는다. batch_download.py:87-88 은 "`_` 로 시작하는 필드"를 내부용이라고 설명한다.
- 고칠 방법: `BatchDownloads`에 공개 메서드(예: `cancelled(task)`)를 두고 라우트가 그것을 부른다. 8.6 단계 5 가 같은 종류(`ClipRetries.busy_job_ids` 등)를 공개 이름으로 바꿨는데 이곳이 남았다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `_cancel` 을 batch_download.py 밖 `*.py` 에서 검색 → batch_download_routes.py:86 한 곳(나머지 결과는 다른 이름의 부분 일치)
- 판정: 고칠 목록

#### A1-010
- 분류: 6 구조 문제(라우트 파일 안의 SQL)
- 위치: bangul-subtitle-windows/backend/app/upload_routes.py:251-254, 281-283
- 현재: 재시작·재시도 라우트가 `store.connection()`을 열어 `inference_checkpoints`를 직접 조회한다. A1 의 라우트 파일 4개 중 SQL 문이 있는 곳은 여기뿐이다. 이 표를 읽고 쓰는 곳은 checkpoints.py:135·177 과 store.py 다.
- 고칠 방법: `checkpoints.py`에 `saved_job_ids(store, batch_id)`와 `has_checkpoint(store, job_id)`(이름은 예시)를 두고 라우트는 그것을 부른다. SQL 문은 그대로 옮긴다.
- 위험도: 중간(test_checkpoint_routes.py 가 이 경로를 검사한다)
- 동작 변경 가능성: 없음
- 확인: `inference_checkpoints` 를 backend/app 에서 검색 → 라우트 파일로는 upload_routes.py:253·282 뿐
- 판정: 고칠 목록

#### A1-011
- 분류: 2 중복 코드 (+ 5 깊은 중첩)
- 위치: bangul-subtitle-windows/backend/app/upload_routes.py:228-269 (`restart_batch`), 271-295 (`retry`)
- 현재: 두 라우트가 같은 일을 각자 한다. (1) 모델 파일 확인(239-244, 277-278), (2) 체크포인트 열어 보기와 `allow_from_beginning` 처리(258-265, 284-292), (3) `from .checkpoints import ...` 지연 import(248, 279). `restart_batch`는 `with → if → for → if → raise`로 5단 중첩이다.
- 고칠 방법: 모듈 함수 `_checkpoint_opens(store, settings, job)`(열리면 True, `DomainError`면 False 와 그 예외를 돌려줌)를 뽑아 두 곳에서 쓴다. 오류 문구는 서로 다르므로 그대로 둔다: 재시작은 원래 예외를 다시 던지고(263-264), 재시도는 문구를 바꿔 던진다(290-291). `restart_batch`의 1·2단계는 각각 작은 함수로 뺀다.
- 위험도: 중간
- 동작 변경 가능성: 없음(문구·상태 코드·`RESTART_REQUIRED` 코드 유지가 조건)
- 확인: `checkpoint_manager` 를 backend/app·tests 에서 검색 → 라우트 사용은 upload_routes.py:260·286. 테스트는 `patch.object(Checkpoints, 'open')`(test_checkpoint_routes.py:107)과 `patch('backend.app.checkpoints.checkpoint_manager')`를 쓴다. 뒤쪽 때문에 `checkpoint_manager`는 호출 시점에 `checkpoints` 모듈에서 찾아야 한다(A1-015)
- 판정: 고칠 목록

#### A1-012
- 분류: 5 읽기 어려운 코드(긴 함수)
- 위치: bangul-subtitle-windows/backend/app/upload_routes.py:62-158 (`uploads`, 97줄), 특히 104-135, 148-152
- 현재: 요청 모양 검사, 사전 검사, 파일별 수신 루프(try 안의 try), 등록, 정리가 한 함수다. 148-152줄은 `except Exception`으로 잡은 뒤 `isinstance(exc, UploadLimit)`로 다시 가린다. 109줄 `name = display`는 같은 값의 별칭이다.
- 고칠 방법: (1) 148-152줄을 `except UploadLimit as exc: raise DomainError(str(exc), exc.status) from None`으로 바꾼다. (2) 104-135줄의 파일 하나 받기를 모듈 함수 `_receive(upload, relative_path, storage, budget)`로 뺀다(성공하면 entry, 실패하면 `DomainError`·`OSError`를 올리고 호출 쪽이 rejected 에 넣는다). (3) `name` 별칭을 없앤다.
- 위험도: 중간
- 동작 변경 가능성: 없음. 조건: `probe`·`check_space`는 지금처럼 `upload_routes` 모듈 전역 이름을 호출 시점에 찾아야 한다
- 확인: `patch.object\(upload_routes\w*, '(probe|check_space)'` 를 tests 에서 검색 → test_file_contracts.py:76·89·97·107·108·115, test_whitebox_core_main.py:264·275. `UploadLimit`는 `Exception` 직계(upload_guard.py:63)라 `except UploadLimit`로 좁혀도 같은 예외만 잡는다
- 판정: 고칠 목록

#### A1-013
- 분류: 5 읽기 어려운 코드(일관되지 않은 방어)
- 위치: bangul-subtitle-windows/backend/app/upload_routes.py:206-207
- 현재: 일시중지 때 `analyses`·`summaries`는 바로 부르고 `questions`만 `getattr(app.state, 'questions', None)`로 있는지 확인한다. `questions`는 `build_services`(main.py:192)가 항상 만들고, lifespan 도 358줄에서 확인 없이 쓴다.
- 고칠 방법: `app.state.questions.pause(batch_id)` 한 줄로 바꾼다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `state\.questions|'questions'` 를 `*.py` 에서 검색 → `app.state.questions`를 비우거나 지우는 곳 0건(main.py:192 대입, test_questions.py:391·405 사용)
- 판정: 고칠 목록

#### A1-014
- 분류: 6 구조 문제(한 파일이 너무 많은 일을 함)
- 위치: bangul-subtitle-windows/backend/app/main.py 전체. 65-75·201-276(보안), 79-103(정적 파일), 106-125(FFmpeg 확인), 132-194(서비스 조립), 283-478(앱 생성·lifespan·공통 라우트 3개)
- 현재: main.py 가 다섯 가지를 한다. `SecurityGuard` 하나도 네 가지를 한다: nonce 생성, 프록시 접두사 경로 고치기(227-235), 쓰기 요청 검사, 응답 헤더. `create_app`은 196줄이고 lifespan·예외 처리기·라우트 3개가 안에 중첩돼 있다.
- 고칠 방법: 동작은 그대로 두고 파일만 나눈다.
  - `security.py`: `CONTENT_SECURITY_POLICY`, `SAFE_METHODS`, `SecurityGuard`, `_same_origin`. 미들웨어를 따로 둔 선례는 `upload_guard.py`다.
  - `ffmpeg_status`: `Settings.ffmpeg()` 옆(config.py) 또는 `static_files.py`와 별도. main 에서 다시 import 해 이름을 유지한다.
  - `LocalStaticFiles`·`STATIC_MIME_TYPES`: 작은 모듈로.
  - `/api/config`·`/api/server/shutdown`·`/`: `register_app_routes(app, ...)` 형태로 빼되 등록 순서(380-381 목차 → config → shutdown → 458-463 → `/` → `/assets`)를 지킨다.
- 위험도: 중간
- 동작 변경 가능성: 없음(라우트 순서·미들웨어 순서 유지가 조건)
- 확인: main 내부 이름에 묶인 테스트 → `from backend.app.main import create_app, ffmpeg_status`(test_whitebox_core_main.py:24), `patch.object(main_module.subprocess, 'run')`(:85, `subprocess` 모듈 자체를 고치므로 옮겨도 듣는다), `patch.object(main_module, 'Store')`(:127), `patch('backend.app.main.code_version')`(test_stale_server.py:55). `SecurityGuard`·`LocalStaticFiles`·`build_services`를 이름으로 잡는 테스트는 0건(주석 언급만)
- 판정: 고칠 목록(ENGINEERING 4.1 의 main.py 설명과 docs/SECURITY_INTEGRITY.md 의 위치 언급을 같은 커밋에서 고쳐야 한다)

#### A1-015
- 분류: 5 읽기 어려운 코드(함수 안 지연 import)
- 위치: bangul-subtitle-windows/backend/app/main.py:150, 153, 157-159, 175, 191, 341, 345, 380 / upload_routes.py:248, 279 / video_routes.py:65, 111 / config.py:183
- 현재: 모듈 14개를 함수 안에서 import 한다. 순환 의존 때문은 아니다(`main`을 import 하는 backend 모듈이 없다).
- 고칠 방법: 아래 셋을 뺀 나머지를 파일 머리로 올린다. 올리면 "의존" docstring 과 실제 import 가 일치한다.
  - 남길 것 1: main.py:158 `LlamaTextModel` → `patch('backend.app.analysis_model.LlamaTextModel')`(test_analysis_default.py:66)가 호출 시점 조회에 기댄다.
  - 남길 것 2: video_routes.py:65 `regular_media_file` → `patch('backend.app.file_safety.regular_media_file')`(test_whitebox_core_main.py:359).
  - 남길 것 3: upload_routes.py:248·279 `checkpoint_manager` → `patch('backend.app.checkpoints.checkpoint_manager')`(test_compute_device.py:266·283 등). 라우트를 거치는지 확인하지 못했다.
  - 남기는 곳에는 "테스트가 원래 모듈의 이름을 바꿔 끼운다"는 한 줄 주석을 단다.
- 위험도: 중간(import 시점이 앞당겨져 순환이 새로 생기는지 전체 테스트로 확인해야 한다)
- 동작 변경 가능성: 없음
- 확인: `from \.main|from \. import main|import backend\.app\.main` 를 backend/app 에서 검색 → 0건. `patch\(\s*['"]backend\.app\.[\w.]+` 를 tests 에서 검색 → 위 세 이름이 지연 import 에 기댄다
- 판정: 고칠 목록(위 세 곳은 그대로 둔다)

#### A1-016
- 분류: 2 중복 코드(작은 상수·한 줄 로직)
- 위치:
  - 앱 루트 경로: config.py:25 `ROOT`, compute_device.py:32 `ROOT`, main.py:63 `FRONTEND = Path(__file__).resolve().parents[2] / 'frontend'`
  - `MIB = 1024 * 1024`: config.py:49, file_safety.py:27. 같은 값 직접 쓰기: batch_download_routes.py:31, diagnostics.py:41
  - 창 없는 프로세스 플래그: main.py:120 `getattr(subprocess, 'CREATE_NO_WINDOW', 0)`, compute_device.py:38 `NO_WINDOW`
  - 공백 없는 JSON: diagnostics.py:68 이 json_text.py:19 `compact_json`과 같은 인자의 `json.dumps`
- 현재: 같은 값·같은 한 줄이 파일마다 따로 있다.
- 고칠 방법: main.py:63 은 `from .config import ROOT` 후 `ROOT / 'frontend'`. `MIB`는 config.py 것을 지우고 `from .file_safety import MIB`(다른 모듈 3개가 이미 그렇게 쓴다), batch_download_routes.py:31 은 `STREAM_CHUNK_BYTES = MIB`. main.py:120 은 `compute_device.NO_WINDOW`. diagnostics.py:68 은 `compact_json(item)`. compute_device.py:32 `ROOT`는 그대로 둔다(설치 스크립트가 가볍게 import 하는 표준 라이브러리 전용 모듈이고 `detect(root=ROOT)` 기본값이다).
- 위험도: 낮음
- 동작 변경 가능성: 없음(`compact_json`은 `ensure_ascii=False, separators=(',', ':'), allow_nan=False`로 68줄과 인자가 같다)
- 확인: `parents\[2\]|1024 \* 1024|MIB\b` , `CREATE_NO_WINDOW` , `separators=\(',', ':'\)` 를 backend/app 에서 검색 → 위 목록. 테스트는 `patch.object(config, 'ROOT')`(test_prepare_ffmpeg.py:180·185, test_whitebox_core_config.py:48)를 쓰므로 `config.ROOT` 이름은 유지한다
- 판정: 고칠 목록

#### A1-017
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/backend/app/video_routes.py:150-151, bangul-subtitle-windows/backend/app/batch_download_routes.py:104 (묶음 밖: analysis_routes.py:111)
- 현재: 내려받기 헤더 `"attachment; filename*=UTF-8''" + quote(filename, safe='')`를 세 곳에서 각자 만든다.
- 고칠 방법: `download_names.py`에 `attachment_header(filename)`(`{'Content-Disposition': ...}` 반환)을 두고 세 곳에서 쓴다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `filename\*=UTF-8` 를 backend/app 에서 검색 → 위 3곳
- 판정: 고칠 목록

#### A1-019
- 분류: 5 읽기 어려운 코드(4.3 서식)
- 위치: bangul-subtitle-windows/backend/app/main.py:151, 172, 186, 192 (연쇄 대입 `app.state.x = worker.x = ...`), 220, 349 (한 줄 여러 대입), 161-169 (같은 이름을 `def`로 다시 정의, 168-169 들여쓰기 어긋남), 194
- 현재: `build_services`가 "한 줄 한 동작" 기준과 다르게 쓰여 있다. 194줄은 문제 로그 경로를 `settings.summary_error_log.with_name('question-errors.jsonl')`로 요약 로그 경로에서 파생시키는데, 152줄은 같은 폴더를 `settings.state_dir / 'clip-retry-errors.jsonl'`로 쓴다.
- 고칠 방법: 서비스 객체를 지역 변수에 만든 뒤 `app.state`와 `worker`에 한 줄씩 대입한다. 161-169줄은 `shared_text_model`이 있으면 그것을, 없으면 새 모델을 돌려주는 작은 함수 하나로 정리한다. 194줄은 `settings.state_dir / 'question-errors.jsonl'`(같은 경로).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `summary_error_log|state_dir\b` 를 `*.py` 에서 검색 → config.py:114·124-125, main.py:152·188·194, test_whitebox_core_config.py:158-160. `summary_error_log`는 `state_dir / 'summary-errors.jsonl'`이라 `with_name` 결과와 `state_dir / 'question-errors.jsonl'`이 같다
- 판정: 고칠 목록


### 묶음 A2: 백엔드 저장·상태·초기화

#### A2-001
- 분류: 1 안 쓰는 코드(도달할 수 없는 분기)
- 위치: bangul-subtitle-windows/backend/app/store.py:259-260, 317-318, 490-491, 656-657 (묶음), 536, 857, 924 (영상의 `not job or`)
- 현재: `ensure_batch_visible(db, batch_id)` 바로 다음에 `batch = SELECT * FROM batches ...` 를 읽고 `if not batch: raise DomainError('작업 묶음을 찾을 수 없습니다.', 404)` 를 둔다. `ensure_batch_visible`(history.py:42-48)이 같은 트랜잭션에서 행이 없으면 이미 404('작업 기록을 찾을 수 없습니다.')를 던지므로 이 분기는 실행되지 않는다. `retry`·`save`·`create_render`의 `if not job or ...`도 `ensure_job_visible` 뒤라 `not job` 쪽이 죽어 있다.
- 고칠 방법: 네 곳의 `if not batch: raise ...` 두 줄을 지운다. `request_stop`(575-577)은 `ensure_batch_visible`을 부르지 않으므로 그대로 둔다. 영상 쪽은 `if job['state'] != 'failed'` 처럼 `not job or`만 뺀다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(지금도 사용자에게 나가는 문구는 history.py의 것이다)
- 확인: `작업 묶음을 찾을 수 없습니다` 검색 → store.py 5곳과 `batch_download.py:146`뿐, 테스트·프런트 0건. 트랜잭션 확인: register 255·start 487·restart 653은 `BEGIN IMMEDIATE`, batch 314는 `BEGIN`(WAL 읽기 스냅숏)이라 두 SELECT 사이에 행이 사라지지 않는다.
- 판정: 고칠 목록

#### A2-002
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/backend/app/store.py — 영상 404 조회 379-381, 399-402, 419-421, 891-893 / 대기로 되돌리는 UPDATE 550-551, 677-678 / 체크포인트 버리기 548-549, 675-676 / 묶음의 영상 상태 목록 595, 639, 805-806 / 원본 자막 줄 조회 423-424, 875-876
- 현재: 같은 SQL과 "행 없으면 404" 뼈대가 메서드마다 복사돼 있다. 예: `SET state='queued',processed=0,progress=0,error=NULL,started=NULL,finished=NULL` 이 `retry`와 `restart`에 글자까지 같게 있고, `DELETE FROM inference_checkpoints` + `stage_times.reset` 쌍도 두 번 나온다.
- 고칠 방법: store.py 아래 '내부 보조 함수' 절에 작은 함수 네 개를 둔다. `_job_row(db, job_id)`(없으면 '영상을 찾을 수 없습니다.' 404), `_job_states(db, batch_id)`(상태 문자열 목록), `_requeue(db, where, params)`(공통 SET 절), `_discard_checkpoint(db, job_id)`. 오류 문구와 SQL 내용은 그대로 옮긴다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 위 줄을 직접 대조했다. `test_whitebox_core_store.py`가 `retry`·`restart`·`finish_batch`·`request_stop`을 73회 호출해 덮는다(`\.(…|finish_batch|request_stop|…)\(` count 검색).
- 판정: 고칠 목록

#### A2-003
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/backend/app/store.py:627, 830 / history.py:102 / reset_jobs.py:453, 469-470(쓰는 곳 426, 433, 438)
- 현재: "목차·요약 표가 아직 없을 수 있다"를 확인하려고 `{row['name'] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}` 한 줄을 네 번 복사했고, reset_jobs에는 같은 일을 표 하나씩 묻는 `_table_exists`가 따로 있다. `change_output_stage`는 한 트랜잭션에서 이 질의를 두 번 한다(627, 그리고 641의 `_derived_pending` 안 830).
- 고칠 방법: 의존이 없는 `store_schema.py`에 `table_names(db)` 하나를 두고 다섯 곳이 쓴다. reset_jobs의 `_table_exists`는 지우고 `_reject_active_runs` 첫 줄에서 `tables = table_names(db)` 를 한 번 구한다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `sqlite_master` 를 `backend/`에서 검색 → 위 5곳 + `worker.py:701`, `analysis_compat.py:107`(다른 묶음), `store_schema.py:108`(트리거 조회, 대상 아님).
- 판정: 고칠 목록

#### A2-004
- 분류: 2 중복 코드(states.py와 같은 값의 사본)
- 위치: bangul-subtitle-windows/backend/app/store.py:188, 706 (`('processing','queued')` = `UNFINISHED_JOB_STATES`), 191, 934 (`('queued','rendering')` = `BUSY_RENDER_STATES`) / reset_jobs.py:431 (`BUSY_RENDER_STATES`) / history.py:35 (`BUSY_DERIVED_STATES = DERIVED_PENDING_STATES`, 113에서 한 번 쓰는 별칭)
- 현재: 8.6 단계 5에서 상태 묶음을 `states.py`로 모았지만, 값이 같은 리터럴이 SQL과 조건문에 남아 있다. history.py의 별칭은 이름만 하나 더 만든다.
- 고칠 방법: 위 다섯 곳을 `states.py` 이름으로 바꾼다(SQL은 이미 쓰는 `f'... IN {묶음}'` 방식). history.py 35줄 별칭을 지우고 113줄에서 `DERIVED_PENDING_STATES`를 쓴다. `states.py`에 없는 묶음(store.py:984 `('processing','stop_requested')`, output_stage.py:34·36·74·99·106-107·111-112의 `('pending','queued')`·`('pending','queued','running','completed')`)은 새 이름을 만들지 말지 A1 담당과 정한다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(SQL 안 원소 순서만 달라진다)
- 확인: `'processing', ?'queued'|'queued', ?'processing'|'queued', ?'rendering'|'processing', ?'stop_requested'` 를 `backend/app`에서 검색 → 위 위치 + `worker.py:574`, `checkpoints.py:175`, `batch_download.py:315`(`('queued','rendering','completed')` = `REUSABLE_RENDER_STATES`). `BUSY_DERIVED_STATES` 검색 → history.py 35, 113뿐.
- 판정: 고칠 목록

#### A2-005
- 분류: 5 읽기 어려운 코드(매직 넘버, 흩어진 변환)
- 위치: bangul-subtitle-windows/backend/app/output_stage.py:44 (`return 1`) / store.py:637-638 (`int(target == 1), int(target == 2), int(target == 4)`) / workflow_status.py:66 (`expected = 1 if ... else 3 if ... else 2`), 86, 88, 104
- 현재: 생성 범위는 "단계 1~4"와 "세 열(subtitles_only·skip_summary·make_questions)" 두 가지 표현이 있다. 열→단계는 `output_stage.level_of` 하나인데, 단계→열은 store.py 638줄이 숫자 1·2·4로 직접 하고, `level_of`도 `SUBTITLES_LEVEL` 대신 `1`을 돌려준다. workflow_status는 세 열을 다시 읽어 "필요한 단계 수"를 따로 계산한다.
- 고칠 방법: output_stage.py에 `level_of`의 짝 `flags_of(level)`(세 열 값 dict)을 두고 store.py 637-638이 쓴다. `level_of`의 `1`은 `SUBTITLES_LEVEL`로 바꾼다. workflow_status 66줄은 `level_of(batch) - 1` 로 대체할 수 있으나, `snapshot`에 열이 없는 합성 dict를 넘기는 테스트가 있는지 먼저 확인한다(지금 코드는 `.get`이라 없는 키를 허용한다).
- 위험도: 낮음(store·output_stage), 중간(workflow_status 66줄)
- 동작 변경 가능성: 없음
- 확인: `subtitles_only|skip_summary|make_questions` 를 `backend/`에서 검색 → 변환이 있는 곳은 위 위치와 `upload_routes.py:179-181`(문자열→세 불리언), `api_models.py:53-58`, `analysis_routes.py:47-57`.
- 판정: 고칠 목록

#### A2-006
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/backend/app/output_stage.py:35-37, 52-57, 105-114
- 현재: 요약과 문제는 표 이름만 다르고 규칙이 같다. `cancel_unstarted`(71줄)는 `(단계, 표)` 목록을 도는데, `refuse_started`와 `register_added`는 같은 블록을 두 번 쓰고, 문제용 SQL은 `_SUMMARY_STARTED.replace('summary_runs', 'question_runs')` 문자열 치환으로 만든다.
- 고칠 방법: `_RUN_STARTED = "... FROM {table} s ..."` 틀 하나와 `((QUESTION_LEVEL, 'question_runs', '문제 생성'), (SUMMARY_LEVEL, 'summary_runs', '내용 요약'))` 표를 두고, `refuse_started`·`cancel_unstarted`·`register_added`가 같은 표를 돈다. 검사 순서(문제 → 요약 → 목차)는 오류 문구를 정하므로 유지한다. `register_added`는 영상 순서 안에서 목차 → 요약 → 문제 순으로 등록하는 것도 유지한다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `refuse_started|cancel_unstarted|register_added|_SUMMARY_STARTED|_QUESTION_STARTED` 검색 → output_stage.py 안과 store.py:613-636, reset_jobs.py:55·454뿐. 테스트는 이 이름들을 직접 import하지 않는다(`from backend\.app\.output_stage import` 0건).
- 판정: 고칠 목록

#### A2-007
- 분류: 5 읽기 어려운 코드(긴 함수, 깊은 중첩)
- 위치: bangul-subtitle-windows/backend/app/store.py:708-785 (`complete`, 78줄), 411-461 (`_result`, 51줄), 196-238 (`relocate_media`, 43줄)
- 현재: `complete`는 검증·분할·잠금 뒤 재확인·분할 기록 파일 쓰기(try/except/finally 3단 중첩, 745-762)·행 저장·목차/요약/문제 요청 등록(774-784)을 한 함수에서 한다. `_result`는 원본·저장본 조립 뒤에 분할 품질 계산과 분할 기록 파일 읽기(438-460)를 이어 한다. `relocate_media`의 215-223은 옛 평면 업로드 분기를 지운 뒤 `if ...: (try/except) target=... else: continue` 모양이 남았다.
- 고칠 방법: (1) `complete`의 3단계를 `_write_segmentation_audit(self, job_id, audit)`(성공 여부 반환)로, 5단계를 `_register_derived(self, db, job)`로 뺀다. (2) `_result`의 2·3단계를 `_segmentation_review(self, row, segments, recognition)`(붙일 키 dict 반환)로 뺀다. (3) `relocate_media` 215-223을 `if old.parts[-3:] != grouped or not SAFE_IDENTIFIER.fullmatch(...): continue` 가드 절로 편다. 테스트가 patch하는 전역 이름(`segment_subtitles`, `prepare_generated_segments`, `is_link`, `time.time`)은 store 모듈에 그대로 둔다.
- 위험도: 중간(인식 결과 첫 저장 경로)
- 동작 변경 가능성: 없음
- 확인: `backend\.app\.store\.` 를 `tests/`에서 검색 → patch 대상은 `prepare_generated_segments`(test_whitebox_core_store.py:417), `is_link`(618), `segment_subtitles`(test_readable_cues.py:217, test_completion_contract.py:80·87·97), `time.time`(test_file_contracts.py:39). 새로 만드는 내부 메서드 이름은 테스트와 겹치지 않는다.
- 판정: 고칠 목록

#### A2-009
- 분류: 6 구조 문제(이름과 다른 일을 하는 함수) + 2 중복
- 위치: bangul-subtitle-windows/backend/app/store.py:333-367 (특히 342-345), 730
- 현재: `_with_model_metadata`는 이름과 달리 맨 앞에서 분할 방식 열을 고쳐 읽는다(`interval_seconds`가 있으면 `'time'`, 옛 `'sentence'`는 `'auto'`). 그 뒤에야 모델 별칭·이력 파일을 다룬다. `complete` 730줄은 `self.job()`(이미 이 함수를 거친 값)을 받아 놓고 `'time' if job['interval_seconds'] is not None else job.get('segmentation_mode', 'auto')` 로 같은 변환을 한 번 더 한다.
- 고칠 방법: 342-345를 `_normalize_segmentation_mode(item)`로 떼어 `_with_model_metadata`를 부르는 다섯 곳(302, 319, 374, 382, 554)이 함께 부르거나, 두 함수를 감싸는 `_public_row(item)` 하나를 둔다. 730줄은 `mode = job['segmentation_mode']` 로 줄인다(열은 `NOT NULL DEFAULT 'auto'`라 항상 있다).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `_with_model_metadata` 검색 → store.py 안 6곳뿐(테스트·다른 모듈 0건). 730줄의 동등성: `job()`(376-382)이 `_with_model_metadata(dict(row))`를 돌려주므로 `interval_seconds`가 있으면 이미 `'time'`이다. `tests/test_db_safety.py:105-107`이 옛 DB의 `job['segmentation_mode'] == 'auto'`를 고정한다.
- 판정: 고칠 목록

#### A2-013
- 분류: 5 읽기 어려운 코드(열 순서에 기대는 INSERT)
- 위치: bangul-subtitle-windows/backend/app/store.py:764, 767, 878, 946 / reset_jobs.py:307
- 현재: `INSERT INTO segments VALUES (?,?,?,?,?,?,?)` 처럼 열 이름 없이 값 개수와 순서로 넣는다(recognition_originals, segments, revisions, renders, reset_intents). 스키마는 "열 추가만" 규칙이라, 이 표들에 열을 하나 붙이면(`ADDED_COLUMNS`) 이 문장들이 "값 개수가 다르다"로 실패한다. 무엇이 어느 열에 들어가는지도 store_schema.py를 옆에 펴야 읽힌다.
- 고칠 방법: `INSERT INTO segments (id,job_id,sequence,start,end,original_text,saved_text) VALUES (...)` 처럼 열 이름을 적는다. `register`(265, 271-273)가 이미 그 방식이다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `INSERT INTO` 문을 7개 파일에서 직접 읽어 열 이름 유무를 대조했다. 열 순서는 store_schema.py:46-63.
- 판정: 고칠 목록

#### A2-014
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/backend/app/store.py:178-179 와 185-186 (`recover`), 173·175·177·184·189의 `time.time()` 다섯 번
- 현재: `UPDATE batches SET state='stopped' WHERE state='running' AND id IN (stopped 영상이 있는 묶음)` 이 글자까지 같게 두 번 실행된다. 사이의 182-184(처리 중 영상 없는 running 묶음의 대기 영상을 stopped로)가 대상을 늘리기 때문에 두 번째는 필요하다. 첫 번째는 없어도 결과가 같다: 176-177이 "stopped 영상이 있는 묶음"의 대기 영상을 이미 모두 stopped로 바꿨으므로, 그 묶음이 running으로 남아 있어도 182-184가 추가로 건드릴 대기 영상이 없다.
- 고칠 방법: 178-179를 지우고 185-186 위에 "위 두 단계에서 멈춘 영상이 생긴 묶음을 한 번에 stopped로" 주석을 단다. `now = time.time()` 을 한 번 구해 다섯 곳에 쓴다(`request_stop` 582가 이미 그렇게 한다).
- 위험도: 중간(비정상 종료 복구 경로)
- 동작 변경 가능성: 없음(위 추론이 맞다면). `finished` 시각이 문장마다 마이크로초 단위로 다르던 것이 같은 값이 된다.
- 확인: `\.recover\(\)` 를 `tests/test_whitebox_core_store.py`에서 검색 → 241, 585, 596줄(`test_recover_keeps_a_waiting_batch_restartable`, `test_restart_recovery_state_machine`, `test_stop_requested_recovery`)이 결과 상태를 고정한다. `store\.time\.time` patch는 `test_file_contracts.py:39`의 `return_value=0` 하나라 호출 횟수에 묶이지 않는다. 실행해 확인하지는 않았다.
- 판정: 고칠 목록

#### A2-015
- 분류: 5 읽기 어려운 코드(긴 함수, 이름 가림)
- 위치: bangul-subtitle-windows/backend/app/workflow_status.py:55-126 (`snapshot`, 72줄), 129 와 134 (`fresh`), 145·148·157-166 (`stage`)
- 현재: `snapshot`은 영상 반복 안에서 목차 질의, 요약·문제 질의(표 이름을 f-string으로 끼움), 목차 해시 비교, 영상 전체 상태 판정을 모두 한다(for → for → if 3단). `stage(run, pending, fresh, token, kind)`의 인자 `fresh`가 같은 모듈의 함수 `fresh()`를 가린다. `stage`는 목차 행과 요약 행을 `kind != 'chapter'`와 `'blocked_reason' in run.keys()`(열이 있는지)로 구분한다.
- 고칠 방법: `snapshot`을 `_job_stages(db, job, batch, tokens)`(단계 상태 목록)와 `_overall(job, batch, stages, expected)`(state·phase·error·finished)로 나눈다. `stage`의 인자를 `is_fresh`로 바꾼다. 공개 이름 `snapshot`과 반환 키는 그대로 둔다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `workflow_status import|workflow_status\.(stage|fresh)` 를 `tests/`에서 검색 → 0건. `workflow_status` 검색 → 제품 코드는 `worker.py:235`의 `snapshot` 지연 import뿐이고, 테스트는 `test_video_workflow.py:552`가 `'backend.app.workflow_status.snapshot'` 문자열을 patch한다.
- 판정: 고칠 목록

#### A2-016
- 분류: 1 안 쓰는 코드(옛 분기의 잔재)
- 위치: bangul-subtitle-windows/backend/app/reset_jobs.py:187 (`if grouped and ...`), 276 (함수 안 `from .history import History, validate_batch_ids`)
- 현재: `_job_paths`는 183줄에서 `not grouped`면 이미 409로 끝나므로 187줄의 `grouped and`는 항상 참이다(옛 평면 업로드를 지원하던 때의 조건). `purge` 안의 지연 import는 같은 모듈을 52줄에서 이미 최상위로 import하고 있고 `history.py`는 `reset_jobs`를 import하지 않으므로 순환이 없다.
- 고칠 방법: 187줄에서 `grouped and`를 뺀다. 276줄을 지우고 52줄을 `from .history import History, ensure_batch_visible, validate_batch_ids` 로 바꾼다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `reset_jobs` 를 `backend/app/history.py`에서 검색 → 주석 1건(72줄)뿐, import 0건. `history.py`는 `app.state.resetter.purge(...)`(196줄)로만 부른다.
- 판정: 고칠 목록

#### A2-017
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/backend/app/reset_jobs.py:426-442 (`_reject_active_runs`), 238-246 (`plan`), 135-159 (`manifest`의 연결 두 번)
- 현재: `_reject_active_runs`는 "표가 있으면 running 실행을 찾고 있으면 409"를 표 세 개에 복사했다(문구만 다르다). `plan`은 반환 dict를 두 번 조립하고 80자 넘는 경고 문구가 한 문장만 다른 채 두 번 적혀 있다. `manifest`는 연결을 닫았다가(135-148) 바로 다시 열어(152-159) 같은 묶음을 읽는다.
- 고칠 방법: (1) `(('analysis_runs', '요약·목차 생성을 취소하고 ...'), ...)` 표를 돌되, 렌더 검사가 목차와 요약 사이에 오는 지금 순서(오류 문구 우선순위)를 그대로 둔다. 표 존재 확인은 A2-003의 `table_names`를 쓴다. (2) 경고 문구 두 개를 모듈 상수(`PLAN_WARNING`, `RETRY_WARNING`)로 올리고 dict는 한 번만 만든다. (3) `manifest`는 한 `with self.store.connection()` + `BEGIN` 안에서 읽는다(검사 순서 유지: 묶음 상태 → 영상 상태 → 실행 중 생성 → 경로).
- 위험도: 낮음((1)(2)), 중간((3). 오류가 나는 순서가 테스트에 묶여 있다)
- 동작 변경 가능성: 없음(문구와 검사 순서를 유지할 때)
- 확인: `_reject_active_runs|_table_exists` 검색 → reset_jobs.py 안뿐. `resetter\.|\.manifest\(` 검색 → `tests/test_whitebox_batch_upload.py` 30여 곳, `test_summary.py:463·468`, `test_workspace_move.py:67`이 `manifest`·`plan`·`reset`의 409 조건을 검사한다.
- 판정: 고칠 목록

#### A2-019
- 분류: 5 읽기 어려운 코드(코드와 어긋난 주석)
- 위치: bangul-subtitle-windows/backend/app/store_schema.py:6-7, 19-27 / stage_times.py:9 / store.py:25, 607 / reset_jobs.py:421, 448
- 현재:
  - store_schema.py 6-7: 서비스가 만드는 표로 `analysis_requests, analysis_runs, summary_runs`만 적었다(`question_runs` 빠짐). 19-27의 표 요약에 `job_stage_times`(43-45에서 만든다)가 없다.
  - stage_times.py 9: 단계 이름에 `questions`가 없다(`question_service.py:35` `STAGE = 'questions'`, `frontend/progress-status.js:25`가 읽는다).
  - store.py 25: "`natural_key`, `safe_relative` 는 다른 모듈·테스트가 여기서 import" → `natural_key`는 테스트만 import한다. 607: `_RUNNABLE_JOB` 이라는 이름은 없다(지금은 `derived_runs.RUNNABLE_JOB`).
  - reset_jobs.py 421, 448: `_reject_active_runs`·`_cancel_waiting_runs`의 "호출: reset" → 실제 호출자는 `_start`(305-306)다.
- 고칠 방법: 위 주석을 코드에 맞춘다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `_?RUNNABLE_JOB` 검색 → 정의는 `derived_runs.py:33`, `_RUNNABLE_JOB`은 store.py:607 주석뿐. `\bSTAGE\b\s*=` 검색 → `summary_service.py:97`, `question_service.py:35`. `natural_key` 검색 → store.py와 `tests/test_whitebox_core_store.py`뿐.
- 판정: 고칠 목록


### 묶음 B1: 백엔드 작업 실행·입력

#### B1-001
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/backend/app/worker.py:280-285, 330, 483-484, 517-521, 558-563, 671, 677
- 현재: "작업 종류(JOB_ANALYSIS·JOB_SUMMARY·JOB_QUESTION) ↔ 서비스 객체(analyses·summaries·questions)" 대응을 여섯 군데가 각자 적는다. `_dispatch`는 사전(484), `_recover_operation`은 if 사슬(558-563), `_finish_video`는 `id()`를 키로 쓴 사전(677: `{id(self.analyses): JOB_ANALYSIS, id(self.summaries): JOB_SUMMARY}.get(id(service), JOB_QUESTION)`), `close`·`release_text_models`·`_resume_idle_work`는 세 이름을 나열한다. 서비스를 하나 더하면 여섯 곳을 고쳐야 하고, 677줄은 뜻을 읽기 어렵다.
- 고칠 방법: `Worker`에 `_text_services()` 하나를 둔다(서비스는 생성 뒤에 붙으므로 호출 시점에 만든다): `((JOB_ANALYSIS, self.analyses), (JOB_SUMMARY, self.summaries), (JOB_QUESTION, self.questions))`. `_finish_video`는 `for kind, service in self._text_services()`로 돌아 `id()` 사전을 없앤다. `_dispatch`는 `dict(self._text_services())[kind]`, `release_text_models`·`_resume_idle_work`는 이 목록을 돈다. `close`는 지금 순서(questions → summaries → analyses)가 반대이므로 `reversed()`로 같은 순서를 지킨다. `_recover_operation`은 `analyses.storage_failed(run_id)`만 인자가 다르므로(analysis_service.py:354 vs summary_service.py:351) 그 분기는 남긴다.
- 위험도: 중간
- 동작 변경 가능성: 없음(호출 순서를 그대로 지킬 때). 테스트가 analyses·summaries에 같은 가짜 객체를 넣는 경우 677줄의 `id()` 사전은 JOB_SUMMARY만 돌려주므로, 그런 테스트가 있으면 인라인 실패 기록의 종류가 달라질 수 있다.
- 확인: `JOB_QUESTION|questions` 를 worker.py 에서 검색 → 위 줄들. `def (storage_failed|recover|execute|status|close)\(` 를 analysis_service·summary_service·question_service·derived_runs 에서 검색 → storage_failed 서명이 목차만 다름. `worker\._\w+` 를 tests 에서 검색 → `_dispatch`·`_finish_video`·`_recover_operation`·`_resume_idle_work`는 테스트가 직접 부르지만 이 변경은 이름·서명을 바꾸지 않는다.
- 판정: 고칠 목록

#### B1-002
- 분류: 5 읽기 어려운 코드
- 위치: bangul-subtitle-windows/backend/app/worker.py:611-653 (`Worker.batch`)
- 현재: `while True:` 안에 `for ... else:`가 있고, for 안에서 `break` 두 번·`return` 한 번, else 안에서 `break`·`continue`, 그 아래에 다시 `finish_batch`·`break`가 있다. "끝까지 돌았다 / 일시중지로 끊겼다 / 파생 단계 대기로 돌아간다" 세 결과를 제어 흐름 위치로만 구분해 읽는 데 시간이 걸린다.
- 고칠 방법: for 본문을 `_run_pass(batch) -> bool | None` 같은 비공개 메서드로 뺀다(끝까지 돎 / 중단됨 / 대기 중을 값으로 돌려준다). `batch()`는 "대기면 `release_text_models` 후 return, 중단이면 `finish_batch` 후 끝, 끝까지 돌았으면 `finish_batch(keep_queued=True)`가 False일 때만 묶음을 다시 읽어 한 번 더"를 평평한 if 로 쓴다. `store.batch`·`claim_job`·`finish_batch` 호출 순서와 횟수는 그대로 둔다.
- 위험도: 중간
- 동작 변경 가능성: 없음(호출 순서 유지 시). `tests/fixtures/worker_pipeline_baseline.json`이 `finish_batch` 호출을 포함한 순서를 고정한다(tests/test_worker_pipeline_contract.py:118-131).
- 확인: `worker_pipeline_baseline|set_phase|update_job` 를 tests/test_worker_pipeline_contract.py 에서 검색 → 기준 fixture 가 `worker.batch(batch_id)` 전체 추적을 비교함.
- 판정: 고칠 목록

#### B1-003
- 분류: 5 읽기 어려운 코드
- 위치: bangul-subtitle-windows/backend/app/worker.py:711-798 (`Worker._process_job`, 88줄), 반복은 741-744 와 760-762
- 현재: 한 메서드가 정지 검사·오디오 재검사·체크포인트 열기·모델 로딩·인식(실제 모델/가짜 모델 두 갈래, GPU 실패 시 CPU 재시도 포함)·저장·정리·정지 확정을 모두 한다. try 가 3단으로 겹친다(732 → 750 → 776, finally 안에 또 try). `set_phase('model_loading')` → `load_model` → `set_phase('audio_analysis')` 세 줄이 처음 로딩(741-744)과 CPU 재시도(760-762)에 반복된다.
- 고칠 방법: "3. 인식" 블록(747-769)을 `_recognize(job, model, options, checkpoints, payload, checkpoint, report_phase)`로 빼고, 모델 로딩 세 줄을 `_load_for(job)`(phase 두 번 포함)로 묶는다. 바깥 메서드에는 1·2·4 단계와 예외 처리만 남는다. `set_phase`·`load_model`·`require_audio_track`·`checkpoint_manager` 호출 순서는 그대로 둔다.
- 위험도: 중간
- 동작 변경 가능성: 없음(순서 유지 시). 이 순서는 docstring(717줄)이 말하듯 기준 fixture 에 호출 단위로 고정되어 있고, `set_phase` 는 테스트가 `(job_id, name, progress=False, heard=None)` 서명으로 감싼다(tests/test_worker_pipeline_contract.py:42).
- 확인: `worker\._\w+` 를 tests·backend 에서 검색 → `_process_job` 은 test_video_workflow·test_whitebox_core_worker·test_compute_device·test_basis_worker_errors 가 직접 부르거나 patch 한다(이름·서명 유지 필요). 새로 빼는 메서드 이름은 참조 0건.
- 판정: 고칠 목록

#### B1-004
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/backend/app/clip_retry.py:220-232, bangul-subtitle-windows/backend/app/worker.py:750-764
- 현재: "인식 시도 → 정지·검증 오류는 그대로 올림 → 그 밖의 예외면 취소 확인 → `speech_gpu_failed`가 True 면 `load_model` 다시 → 한 번 더 인식" 뼈대가 두 파일에 있다. clip_retry 안에서는 인식 두 줄(`model.transcribe(audio, **Worker.inference_options(job))` + `_collect_words(...)`)이 221-222 와 231-232 에 글자 그대로 두 번 나온다.
- 고칠 방법: (1) clip_retry: `execute` 안에 지역 함수 `recognize(model)`(두 줄)을 두고 두 곳에서 부른다. 이것만으로 파일 안 중복은 사라진다. (2) 파일 사이 뼈대는 `Worker`에 `retry_on_cpu(check, attempt, reload)` 같은 메서드 하나로 모을 수 있으나, worker 쪽은 재시도 사이에 `set_phase` 두 번과 `checkpoints.read`가 끼어 있어 B1-003 과 함께 할 때만 권한다.
- 위험도: 낮음((1)), 중간((2))
- 동작 변경 가능성: 없음
- 확인: `inference_options|speech_gpu_failed` 를 backend 에서 검색 → worker.py:415·721·757·835, clip_retry.py:221·228·231, upload_routes.py:261·287. `ClipRetries|speech_gpu_failed|load_model` 를 tests/test_clip_retry.py 에서 검색 → 가짜 worker 가 `load_model` 을 갖고 있고 `decode_clip` 만 patch 한다(지역 함수 추가와 무관).
- 판정: 고칠 목록((1)) / (2)는 B1-003 과 묶어 판단

#### B1-007
- 분류: 5 읽기 어려운 코드(일관되지 않은 규칙)
- 위치: bangul-subtitle-windows/backend/app/worker.py:117 (규칙), 336-338, 602-604 (쓰기), 455, 515, 535 (잠금 없는 읽기), 185-187 (`ensure_available`), 459-463 과 541-543 (실패 로그 + 복구 두 줄 반복)
- 현재: 클래스 docstring 은 "activity·fault·recovering 은 activity_lock 으로만 읽고 쓴다"고 하지만 `run`(455)·`_resume_idle_work`(515)·`_run_batches`(535)는 `self.fault`를 잠금 없이 읽고, 338줄은 잠금을 푼 뒤 `self.fault['message']`를 다시 읽는다. fault 를 세우는 "잠금 → `self.fault = {'message': ...}`" 모양이 두 곳에 있다. `ensure_available`은 `health()`를 두 번 불러(185, 186) 두 호출 사이에 상태가 바뀌면 `error`가 None 이 되어 일반 문구로 떨어진다. `logging.error('Worker operation failed (%s)', describe(exc))` + `_recover_safely(...)` 두 줄이 `run`과 `_run_batches`에 반복된다.
- 고칠 방법: (1) `_set_fault(message)`(잠금 안에서 대입하고 message 를 돌려줌)와 `_faulted()`(잠금 안에서 읽음) 두 줄짜리 메서드를 두고 위 다섯 곳을 바꾼다. 또는 docstring 을 실제와 맞게 "쓰기는 잠금 안에서, Worker 스레드 자신의 읽기는 잠금 없이"로 고친다(코드 변경 0). (2) `ensure_available`은 `health = self.health()`를 한 번만 부른다. (3) 실패 로그 한 줄을 `_recover_safely` 첫 줄로 옮긴다(로그 문구는 그대로).
- 위험도: 낮음
- 동작 변경 가능성: 없음((3)에서 로그가 recovering 표시보다 먼저 찍히도록 순서를 지킬 것)
- 확인: `\.fault\b|\.recovering\b|inline_operation` 를 앱 전체 `*.py` 에서 검색 → 제품 코드는 worker.py 뿐. 테스트는 `self.worker.fault = {...}`를 직접 대입하고 읽는다(test_whitebox_core_worker.py:59·98·101·102·239·269, test_video_workflow.py:394·582·599, test_summary_roles.py:51). 속성 이름 `fault`·`recovering`은 유지해야 한다. `_recover_safely`는 test_summary_roles.py:47, test_whitebox_core_worker.py:241·277 이 patch 한다(서명 유지).
- 판정: 고칠 목록

#### B1-010
- 분류: 5 읽기 어려운 코드(낡은 머리 설명·주석)
- 위치:
  - bangul-subtitle-windows/backend/app/worker.py:2, 11-12, 30-31, 118, 839
  - bangul-subtitle-windows/backend/app/checkpoints.py:6, 76
  - bangul-subtitle-windows/backend/app/media_probe.py:5, 109
  - bangul-subtitle-windows/backend/app/upload_guard.py:6, 54, 57
  - bangul-subtitle-windows/backend/app/upload_storage.py:5, 142
  - bangul-subtitle-windows/backend/app/upload_transfer.py:5, 23-25
- 현재: (1) 업로드·재시작 라우트가 `main.py`에서 `upload_routes.py`로 옮겨졌는데 주석은 아직 "main 업로드 라우트", "main 의 체크포인트 검사 라우트", "worker·main 이 이 이름으로 호출"이라고 한다. 특히 "테스트가 main.probe / main.check_space 를 patch 하므로 main 은 이 이름을 그대로 import 해야 한다"(media_probe.py:109, upload_guard.py:57, upload_transfer.py:24-25)는 사실과 다르다. (2) worker.py 머리 설명은 문제 생성(JOB_QUESTION·questions)을 빠뜨렸다: 2줄 역할, 11줄 단계 순서, 30-31줄 큐 항목 형식, 118줄 "analyses·summaries·clip_retries 는 생성 뒤 main 이 붙여 준다".
- 고칠 방법: 주석의 "main"을 "upload_routes"로, patch 대상 설명을 `patch.object(upload_routes, 'probe'/'check_space')`로 고친다. worker.py 머리 설명에 `(JOB_QUESTION, run_id)`와 questions 를 더한다. 코드는 바꾸지 않는다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(주석만)
- 확인: `SecurityGuard|probe|check_space|UploadBudget|UploadStorage` 를 main.py 에서 검색 → `probe`·`check_space`·`UploadBudget`·`UploadStorage` 0건(SecurityGuard 만 있음). `main\.(probe|check_space)|'backend\.app\.main\.\w+'` 를 tests 에서 검색 → `backend.app.main.code_version` 1건뿐. 실제 patch 는 tests/test_file_contracts.py:107 `patch.object(upload_routes, 'check_space')`, tests/test_whitebox_batch_upload.py:502·511 `backend.app.upload_guard.check_space`. upload_routes.py:21-22 가 올바른 설명을 이미 갖고 있다. `checkpoint_manager` 호출부는 worker.py:737, upload_routes.py:260·286.
- 판정: 고칠 목록

#### B1-011
- 분류: 1 안 쓰는 코드(안 쓰는 인자)
- 위치: bangul-subtitle-windows/backend/app/checkpoints.py:207 (`Checkpoints.prepare(self, model, job, payload)`), 호출 266
- 현재: `prepare`는 `model` 인자를 받지만 본문(213-229)에서 한 번도 쓰지 않는다.
- 고칠 방법: 인자를 지우고 266줄 호출을 `self.prepare(job, payload)`로 고친다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `checkpoint_manager|\.prepare\(|_save_window|Checkpoints\(` 를 앱 전체 `*.py` 에서 검색 → `Checkpoints.prepare` 호출은 checkpoints.py:266 한 곳. `'prepare'|\.prepare\b|prepare=` 를 tests 에서 검색 → tests/test_checkpoint_transcribe_paths.py:100·290 이 `patch.object(self.manager, 'prepare', return_value=self.audio)`로 바꿔 끼운다(return_value 라 인자 수와 무관).
- 판정: 고칠 목록

#### B1-013
- 분류: 5 읽기 어려운 코드
- 위치: bangul-subtitle-windows/backend/app/checkpoints.py:253-322 (`transcribe`, 70줄), 296-297 과 324-358 (`_save_window`, 인자 11개)
- 현재: `_save_window(self, model, job, payload, pending, raw, prompt, offset, seek, group_seek, mapping, restore)`는 인자가 11개다. 그중 `payload`·`raw`·`offset`·`mapping`·`restore`·`model`·`job`은 `transcribe` 한 번 실행 동안 바뀌지 않는 값이고, 지연 import 한 함수 `restore`까지 인자로 끌고 다닌다. `raw`는 안에서 제자리 수정하고 `prompt`는 새 목록을 돌려주어 두 방식이 섞여 있다.
- 고칠 방법: `transcribe` 안에서 실행 동안 고정인 값들을 작은 묶음(예: 지역 `dataclass` 또는 `SimpleNamespace` 하나)으로 만들어 `_save_window(run, pending, prompt, seek, group_seek)`처럼 넘긴다. `absolute(segment, offset, chunks, restore)`(365)도 같은 묶음을 받게 하면 인자가 줄어든다. payload 필드·쓰기 순서(`validate_raw` → `write`)는 그대로 둔다.
- 위험도: 중간(재개 정확성 코드. 저장 형식은 바뀌지 않음)
- 동작 변경 가능성: 없음
- 확인: `_save_window` 를 앱 전체 `*.py` 에서 검색 → checkpoints.py:296·324 와 recognition_model.py:45 docstring 언급뿐, 테스트 직접 호출 0건. `absolute`·`validate_raw`는 staticmethod 로 테스트가 부를 수 있으므로 서명을 바꾸기 전에 `Checkpoints\.absolute|\.absolute\(` 를 tests 에서 다시 확인해야 한다(이번 점검에서는 `Path.absolute`와 섞여 가려내지 못함).
- 판정: 고칠 목록(단, `absolute` 서명 변경은 테스트 참조 확인 뒤)

#### B1-014
- 분류: 5 읽기 어려운 코드(매직 넘버)
- 위치: bangul-subtitle-windows/backend/app/checkpoints.py:280 (`raw[-60:]`), 짝은 bangul-subtitle-windows/backend/app/worker.py:78 (`HEARD_TAIL = 60`)
- 현재: 재개할 때 실시간 미리보기를 채우는 줄 수 60이 숫자로 박혀 있고, 주석으로만 `worker.HEARD_TAIL`과 같은 값이라고 적혀 있다. 한쪽만 바꾸면 조용히 어긋난다.
- 고칠 방법: `checkpoints.py`가 `from .worker import HEARD_TAIL`을 `transcribe` 안에서 지연 import 해 쓴다(worker.py 는 checkpoints 를 지연 import 하므로 순환하지 않는다. clip_retry.py:29 가 이미 worker 를 모듈 수준에서 import 한다). 상수를 숫자만 맞춘 사본으로 두 번 정의하지 않는다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `raw\[-60|heard_count|HEARD_TAIL|heard_epoch` 를 앱 전체 `*.py,*.js,*.cjs` 에서 검색 → checkpoints.py 1건, worker.py 8건, frontend/live-typing.js 9건(heard_count·heard_epoch 사용), 테스트 12건. 화면은 `heard_count`로 새 줄을 세므로 "전부 보내고 deque 가 자르게" 바꾸면 안 된다(동작 변경).
- 판정: 고칠 목록

#### B1-015
- 분류: 2 중복 코드(중복 상수)
- 위치: bangul-subtitle-windows/backend/app/upload_storage.py:32 (`UPLOAD_FOLDER_NAME`), bangul-subtitle-windows/backend/app/checkpoints.py:62 (`TEMP_FILE`)
- 현재: `uuid4().hex` 이름 정규식 `[a-f0-9]{32}`가 backend 에 네 벌 있다: upload_storage.py:32, batch_download.py:53 `OWNED_FOLDER_NAME`, reset_jobs.py:60 `RENDER_ID`, store.py:252 인라인. `checkpoints.TEMP_FILE`(`[a-f0-9]{32}\.tmp`)은 `file_safety.atomic_write_bytes`가 만드는 임시 파일 이름 규칙(file_safety.py:95 `uuid.uuid4().hex + '.tmp'`)을 다른 파일에서 따로 적은 것이다. 임시 이름 규칙을 바꾸면 체크포인트 정리(`cleanup_completed`)가 조용히 임시 파일을 못 지운다.
- 고칠 방법: `file_safety.py`에 `UUID_HEX_NAME = re.compile(r'[a-f0-9]{32}')`와 `ATOMIC_TEMP_NAME = re.compile(r'[a-f0-9]{32}\.tmp')`를 `atomic_write_bytes` 옆에 두고, 다섯 곳이 import 해 쓴다. 8.6 1단계의 "중복 상수 단일화"와 같은 종류다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `a-f0-9\]\{32\}` 를 backend/app 에서 검색 → 위 다섯 곳 + segment_edits.py:25 `DRAFT_ID`(접두사가 달라 대상 아님). `UPLOAD_FOLDER_NAME|OWNED_FOLDER_NAME|RENDER_ID\b|TEMP_FILE` 를 앱 전체 `*.py` 에서 검색 → 테스트 참조 0건.
- 판정: 고칠 목록

#### B1-016
- 분류: 2 중복 코드(중복 상수)
- 위치: bangul-subtitle-windows/backend/app/checkpoints.py:55 (`SAMPLE_RATE = 16000`), bangul-subtitle-windows/backend/app/clip_retry.py:33 (`SAMPLE_RATE = 16000`), bangul-subtitle-windows/backend/app/worker.py:75 (`GPU_WARMUP_SAMPLES = 16000`)
- 현재: Whisper 입력 샘플레이트 16kHz 가 세 파일에 따로 있다. worker 의 값은 "16kHz 1초"라는 뜻의 파생값인데 숫자로만 적혀 있다.
- 고칠 방법: Whisper 래퍼 모듈 `recognition_model.py`에 `WHISPER_SAMPLE_RATE = 16000` 하나를 두고 checkpoints·clip_retry 가 import 한다(recognition_model 은 faster_whisper 를 지연 import 하므로 import 비용이 없다). worker 는 `GPU_WARMUP_SAMPLES = WHISPER_SAMPLE_RATE`(1초)로 쓴다. `waveforms.RATE = 8000`은 일부러 다른 값이므로(waveforms.py:10, 55) 대상이 아니다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `\b16000\b|SAMPLE_RATE` 를 backend 에서 검색 → 위 세 정의와 checkpoints.py 사용 6곳, clip_retry.py:48 기본 인자. 테스트가 `clip_retry.SAMPLE_RATE`·`checkpoints.SAMPLE_RATE`를 이름으로 읽는지는 확인하지 않았다(각 모듈에 같은 이름을 import 로 남기면 영향 없음).
- 판정: 고칠 목록

#### B1-018
- 분류: 5 읽기 어려운 코드
- 위치: bangul-subtitle-windows/backend/app/clip_retry.py:155, 163, 173, 184 (`rid`), 130, 153, 169 (`('queued', 'running')`), 247-258 (except 두 갈래)
- 현재: (1) 요청 ID 인자가 `request` 안에서는 `retry_id`, 나머지 네 메서드에서는 축약 `rid`다(4.3 "축약 이름 대신 의미 있는 이름"). (2) "대기·실행 중" 상태 묶음 `('queued', 'running')`이 세 번 나온다. (3) `except DomainError`와 `except Exception` 갈래가 "신호로 취소됐으면 return → `log_failure` → 취소가 아니면 failed 기록"으로 같고 오류 문구만 다르다(`str(exc)` / `RETRY_FAILED`).
- 고칠 방법: (1) `rid` → `retry_id`. (2) 모듈 상수 `ACTIVE_STATUSES = ('queued', 'running')`. (3) `except Exception as exc:` 하나로 합치고 문구만 `str(exc) if isinstance(exc, DomainError) else RETRY_FAILED`로 고른다. `failed(retry_id, error=RETRY_FAILED)`처럼 문구 인자를 받게 하면 252-253 의 잠금 블록도 `failed` 하나로 모인다. 화면 문구(160줄과 `NOT_FOUND`가 서로 다른 것 포함)는 바꾸지 않는다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `rid=|clip_retries\.(status|cancel|failed|execute|request|busy_job_ids)\(` 를 앱 전체 `*.py` 에서 검색 → 호출은 모두 위치 인자(worker.py:496·557, video_routes.py:95·99·103, history.py:181). `rid=` 키워드 호출 0건(tests/test_whitebox_batch_upload.py 의 `rid=`는 다른 헬퍼). `Worker._recover_operation`이 `clip_retries.failed(target)`을 인자 하나로 부르므로 문구 인자는 기본값이 있어야 한다.
- 판정: 고칠 목록

#### B1-019
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/backend/app/waveforms.py:111 (`options={'protocol_whitelist': 'file'}`), 원본 bangul-subtitle-windows/backend/app/media_probe.py:32 (`LOCAL_FILE_ONLY`)
- 현재: "로컬 파일만 연다"는 PyAV 옵션 사전을 waveforms 가 글자 그대로 다시 적는다. waveforms 는 이미 `media_probe`에서 `NO_AUDIO_MESSAGE`를 import 한다(53줄).
- 고칠 방법: `from .media_probe import LOCAL_FILE_ONLY, NO_AUDIO_MESSAGE`로 바꾸고 111줄에서 `options=LOCAL_FILE_ONLY`를 쓴다. 오디오 없음 검사(112-113)는 상태 코드가 422 로 달라 `_require_audio`(400)와 합치지 않는다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `subprocess\.(Popen|run|check_output|call)|av\.open\(|protocol_whitelist|decode_audio\(` 를 backend 에서 검색 → `av.open`은 media_probe.py:98·119, waveforms.py:111, clip_retry.py:58 네 곳. FFmpeg 실행 파일을 부르는 곳은 worker.py:883(렌더)과 main.py:117(필터 목록)뿐이고 media_probe·waveforms 에는 없다.
- 판정: 고칠 목록

#### B1-021
- 분류: 5 읽기 어려운 코드
- 위치: bangul-subtitle-windows/backend/app/waveforms.py:250-318 (`Waveforms.get`, 69줄), 특히 274-289 와 318
- 현재: 한 메서드가 입력 검사·메모리 캐시·디스크 저장본·추출 자리 잡기(바로 획득 / 같은 영상이면 기다림 / 미리 만들기 밀어내기)·추출·저장·정리를 모두 한다. `self.lock`을 `acquire(blocking=False)` → 실패 시 `acquire(timeout=...)` 루프로 잡고, 놓는 곳이 288줄(캐시 적중 시 조기 반환)과 318줄(finally) 두 군데로 갈라져 있다. 291-298 은 try 밖에서 잠금을 쥔 채 도는 구간이다(지금은 예외가 날 수 없는 대입뿐이라 문제는 없다). 296-297 은 역슬래시 줄 잇기를 쓴다.
- 고칠 방법: 274-289 를 `_claim_slot(path, key, cancelled, background)`로 뺀다(잠금을 쥐었으면 None, 기다리는 동안 다른 요청이 만든 결과가 캐시에 있으면 잠금을 놓고 그 결과를 돌려줌, 못 쥐면 429/499). `get`은 "캐시 → 저장본 → 자리 잡기 → `try: 추출·저장 finally: 정리·release`" 네 단계가 한눈에 보이게 된다. `check()` 조건식은 괄호로 묶어 역슬래시를 없앤다. `active`·`background_active`·`preempt`를 쓰는 순서(잠금 획득 직후, 첫 `check()` 전)는 그대로 둔다(290줄 주석의 이유).
- 위험도: 높음(잠금·취소·작업 초기화와의 경합에 닿음)
- 동작 변경 가능성: 없음(순서 유지 시)
- 확인: `waveforms\.|Waveforms\b|_extract|_backfill|_is_saved|child_command|decode_levels|saved_levels|save_levels` 를 tests 에서 검색 → tests/test_waveforms.py 32건 등 60건. 테스트는 `subprocess.Popen`·`child_command`를 patch 하고 `get`·`response`·`release`를 부른다(새 비공개 메서드 이름은 참조 0건). `\.released\b|\.release\(|is_released` 를 backend 에서 검색 → 외부 호출은 reset_jobs.py:327 한 곳.
- 판정: 고칠 목록(우선순위 낮음. 동시성 테스트 `tests/test_waveforms.py` 전체 통과를 조건으로)


### 묶음 B2: 백엔드 자막·사전·다운로드

#### B2-001
- 분류: 6 구조 문제 (다른 모듈의 비공개 이름 직접 사용)
- 위치: bangul-subtitle-windows/backend/app/subtitle_reflow.py:41-42, bangul-subtitle-windows/backend/app/adaptive_segmentation.py:34, 114-125
- 현재: `subtitle_reflow`가 `adaptive_segmentation`의 비공개 함수 `_language`(Kiwi 문장 끝·토큰)와 `_dialogue_marker`(대화·효과음 표시 판정)를 import 해 쓴다. 두 함수의 제품 코드 호출자는 `subtitle_reflow` 하나뿐이다(244줄, 517줄).
- 고칠 방법: `_language`, `_dialogue_marker`, `_DIALOGUE_MARKER` 정규식을 `subtitle_reflow.py`로 옮긴다(`sentence_segmentation`은 이미 `language` 이름으로 import 되어 있어 본문 수정 없이 옮겨진다). `adaptive_segmentation`에는 공개 계약(`metrics`·`source_digest`·`validate_*`·`adaptive_regroup`)만 남는다. `tests/test_readable_cues.py:78,184`의 `patch('backend.app.subtitle_reflow._language')`는 그대로 동작한다. `tests/test_whitebox_text.py:666-676`은 `ad._language`·`ad._dialogue_marker`·`ad.language.kiwi_analyzer`를 직접 부르므로 `subtitle_reflow` 쪽 이름으로 바꾼다.
- 위험도: 중간 (테스트 6줄이 내부 이름에 묶임)
- 동작 변경 가능성: 없음
- 확인: `\b(_language|_dialogue_marker)\b` → 제품 코드는 adaptive_segmentation.py:114,124 정의와 subtitle_reflow.py:41,244,517 사용뿐. 테스트는 test_readable_cues.py:78,184(patch), test_whitebox_text.py:666,669,671,676(직접 호출). 8.6 단계 5가 같은 유형(`ClipRetries.busy_job_ids` 등)을 공개 이름으로 바꾼 전례가 있다.
- 판정: 고칠 목록

#### B2-003
- 분류: 2 중복 코드 (같은 값의 시각 허용 오차 상수 사본)
- 위치: bangul-subtitle-windows/backend/app/adaptive_segmentation.py:30, bangul-subtitle-windows/backend/app/segment_edits.py:24, bangul-subtitle-windows/backend/app/subtitle_reflow.py:61, bangul-subtitle-windows/backend/app/subtitle_results.py:15
- 현재: `TIME_EPSILON = 1e-6`이 두 파일(adaptive_segmentation, segment_edits의 `.000001`)에, `TIME_TOLERANCE = .001`이 두 파일(subtitle_reflow, subtitle_results)에 각각 따로 정의돼 있다. 뜻도 같다(시각 비교 허용 오차, 초). 묶음 밖 `checkpoints.py:58`에도 `TIME_TOLERANCE = .001` 사본이 있다.
- 고칠 방법: 재구성 계약 모듈 `adaptive_segmentation.py`에 두 상수를 한 번씩 두고(주석에 두 값의 쓰임 차이: 1e-6 = 부동소수 오차, 0.001 = 밀리초 반올림 오차) `subtitle_reflow`·`subtitle_results`·`segment_edits`가 import 한다. 값은 그대로다. `segmentation.WINDOW_EPSILON = 1e-8`은 뜻이 다르므로(창 경계 밀어 넣기) 건드리지 않는다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `\b(TIME_EPSILON|TIME_TOLERANCE|WINDOW_EPSILON)\b` → adaptive_segmentation.py:30,70,71 / segment_edits.py:24,84,89 / subtitle_reflow.py:61,106,336,401,607 / subtitle_results.py:15,30,31 / checkpoints.py:58,339,391 / segmentation.py:26,93. 테스트에서 이 이름을 직접 쓰는 곳 0건.
- 판정: 고칠 목록 (8.6 단계 1 "중복 상수 단일화"와 같은 유형)

#### B2-004
- 분류: 2 중복 코드 ("bool 이 아닌 유한한 수, 1~60초" 검사 두 벌)
- 위치: bangul-subtitle-windows/backend/app/segmentation.py:33-39, bangul-subtitle-windows/backend/app/download_names.py:28, 44, 105-112
- 현재: 시간 분할 간격이 유효한지(bool 제외, int/float, 유한, MIN~MAX)를 `segmentation.validate_interval`(어기면 ValueError)과 `download_names._split_label`(참/거짓)이 같은 조건식으로 따로 판정한다. `download_names`는 이를 위해 `MIN_INTERVAL`·`MAX_INTERVAL`을 import 해 `INTERVAL_RANGE_SECONDS` 튜플로 다시 묶고 함수 안에서 `low, high`로 다시 푼다.
- 고칠 방법: `segmentation.py`에 `is_valid_interval(seconds)`(None 은 False) 술어를 두고, `validate_interval`은 `seconds is not None and not is_valid_interval(seconds)`일 때 ValueError, `_split_label`은 `is_valid_interval(seconds)` 한 줄로 쓴다. `download_names`의 `INTERVAL_RANGE_SECONDS`·`math` import·`MIN/MAX_INTERVAL` import 가 사라진다. 오류 문구(`'interval_seconds must be between 1 and 60, or null'`)는 그대로 둔다.
- 위험도: 낮음 (test_whitebox_text.py:375-381 `validate_interval` 조건별 검사, test_whitebox_batch_upload.py:137 `test_split_labels_every_condition`이 덮는다)
- 동작 변경 가능성: 없음
- 확인: `isinstance\([^)]*bool\)` (backend/app) → segmentation.py:37, download_names.py:109, subtitle_results.py:27, segment_edits.py:81, analysis_schema.py:236. `INTERVAL_RANGE_SECONDS` → download_names.py:44,108뿐. subtitle_results·segment_edits의 시작·끝 검사는 B2-010에서 따로 다룬다.
- 판정: 고칠 목록

#### B2-005
- 분류: 5 읽기 어려운 코드 (긴 함수·깊은 중첩·같은 블록 반복)
- 위치: bangul-subtitle-windows/backend/app/segmentation.py:77-125
- 현재: 시간 분할 `regroup`이 49줄이고 `for → for → if/else → if → if` 4~5단 중첩이다. "현재 자막을 strip 하고 비어 있지 않으면 결과에 넣기" 블록이 98-101줄과 115-118줄에 똑같이 두 번 있다. 끝의 timing 판정(119-125줄)은 `if not segments`와 `if modes == {'word'}`가 둘 다 `'word'`를 돌려주는 등 분기 4개로 풀어 써 있다.
- 고칠 방법: (1) 닫기 블록을 모듈 수준 `_close_cue(current, result)`로 뽑아 두 곳에서 부른다. (2) else 가지(105-114줄, "이웃 원본 구간 사이에만 공백 넣고 이어 붙이기")를 `_append_atom(current, atom, source_index)`로 뽑는다. (3) timing 은 `'word' if modes <= {'word'} else 'estimated' if modes == {'estimated'} else 'mixed'` 대신 4.3(3단 중첩 삼항 금지)에 맞게 `if modes <= {'word'}: return result, 'word'` / `if modes == {'estimated'}: ...` / `return result, 'mixed'` 3분기로 줄인다(빈 입력은 `modes`가 빈 집합이라 첫 분기에 든다).
- 위험도: 낮음 (test_whitebox_text.py:425-462, tests/fixtures/behavior_baseline.json 이 출력을 고정)
- 동작 변경 가능성: 없음
- 확인: `\bregroup\(` → 제품 호출은 segmentation.py:69 하나, 테스트는 test_whitebox_text.py:425-462, `patch('backend.app.segmentation.regroup` test_basis_segmentation.py:33(이름 유지 필요).
- 판정: 고칠 목록

#### B2-006
- 분류: 5 읽기 어려운 코드 (매직 넘버, ENGINEERING 4.3 "매직 넘버는 이름 붙은 상수")
- 위치: bangul-subtitle-windows/backend/app/subtitle_reflow.py:104-105, 128, 529-544, 567-578, 622
- 현재: 파일 머리(49-77줄)에 한도 상수가 잘 정리돼 있는데, 정작 비용 함수의 계수는 숫자 그대로다. `_boundaries`: −5.0, −2.0, +4, +4, −2, −.5, −1. `_cue_shape_cost`: 1.5, .1, 12, 8, 2, 5, 12(글자), .2, 36, 12, 4, 3, 20 과 임계 1초·2초. `_partition` 622줄: 종결 경계 포함 벌점 4. `quality` 104-105줄과 `fragmented_indices` 128줄: "1초 미만", "2어절 이하". 특히 572·574줄의 `12`는 글자 수인데 바로 아래 575줄의 `PREFERRED_CPS = 12`와 값이 같아 헷갈린다. 값의 뜻은 docstring(503-508, 557-565줄)에만 있다.
- 고칠 방법: 머리 상수 절에 묶음 두 개를 더한다. 경계 비용(`COST_TERMINAL = -5.0`, `COST_CONNECTIVE = -2.0`, `COST_MODIFIER = 4`, `COST_DEPENDENT = 4`, `COST_STRONG_PAUSE = -2`, `COST_LIGHT_PAUSE = -.5`, `COST_SENTENCE_END = -1`, `COST_INNER_TERMINAL = 4`)과 모양 비용(`SHAPE_BASE = 1.5`, `MIN_COMFORT_CHARS = 12`, `MAX_COMFORT_CHARS = 36`, `OVER_LIMIT_PENALTY = 20` 등), 그리고 `SHORT_SECONDS = 1`·`FEW_WORDS = 2`. 주석은 지금 docstring 표현("경험적 계수, 검증: tests/test_readable_cues.py")을 옮긴다. **연산 순서와 리터럴 형(int/float)은 바꾸지 않는다**(565줄 주석: 부동소수 결과 유지).
- 위험도: 낮음 (값·순서 불변이면 test_readable_cues.py, test_whitebox_text.py:792-1066 이 덮는다)
- 동작 변경 가능성: 없음. 단 값이나 덧셈 순서를 하나라도 바꾸면 분할 결과가 달라지고 `POLICY = 'readable-cues-v3'`(체크포인트 identity)을 올려야 하므로 이름 붙이기만 한다.
- 확인: 해당 줄 직접 읽음. `_cue_shape_cost` 테스트 직접 참조 0건(`_cue_shape_cost` 를 tests 에서 검색 → 0건), `_boundaries`·`_partition`은 test_whitebox_text.py:792,822,1053 이 직접 import.
- 판정: 고칠 목록

#### B2-008
- 분류: 5 읽기 어려운 코드 (긴 함수, 같은 계산 반복)
- 위치: bangul-subtitle-windows/backend/app/subtitle_reflow.py:141-229, 319-350
- 현재: `readable_regroup`이 89줄로 "묶음별 후보 결정 → 전체 재검증·audit 조립 → timing·안내 문구" 세 가지를 한 함수에서 한다. 작은 반복도 있다: 175-176줄 `(start, end, text)` 튜플 목록을 양쪽에 같은 컴프리헨션으로 두 번, 178줄 `quality(original)` 두 번, `_repair_run`의 329줄과 333-334줄에서 `quality(original)`과 `max(READING_CPS, ...peak_cps + CPS_SLACK)`를 각각 두 번 계산. 211줄만 `source.get('words', [])`이고 같은 파일 450줄·다른 두 모듈(segmentation.py:136, sentence_segmentation.py:68)은 `source.get('words') or []`다.
- 고칠 방법: (1) 197-215줄을 `_audit(sources, outputs, decisions, fragments, mode, duration)` → `(audit, applied, needs_review)`로, 220-229줄을 `_timing_and_note(mode, applied, needs_review, source_count, output_count)`로 뽑는다. audit dict 의 키·순서·값은 그대로 둔다(파일로 저장되는 형식). (2) `_repair_run`은 `before = quality(original)`을 한 번만 구해 `reading_limit`과 334줄 비교에 같이 쓴다. (3) 175-176줄은 `_shape(cues)` 같은 한 줄 헬퍼나 지역 변수로. (4) 211줄을 `source.get('words') or []`로 맞춘다.
- 위험도: 낮음~중간 (audit 는 `outputs/segmentation_metadata/<작업 ID>.json`에 저장되고 store.py:452-458 이 다시 읽는다. 키를 건드리지 않으면 test_readable_cues·test_whitebox_text:878-1066 이 덮는다)
- 동작 변경 가능성: 없음. (4)는 `words`가 `None`인 원본에서 TypeError 대신 0으로 세게 되지만, 지금 `words`를 만드는 두 곳(worker.py:819, checkpoints.py:382)은 리스트만 넣고 `subtitle_reflow_preview.py:48`은 참일 때만 넣어 실제 경로에서는 `None`이 오지 않는다.
- 확인: `get\('words'|\['words'\]` (backend/app) → 위 줄 번호. `readable_regroup` 호출: segmentation.py:68, adaptive_segmentation.py:135, subtitle_reflow_preview.py:56, 테스트 patch 문자열 `backend.app.subtitle_reflow.readable_regroup`(이름 유지).
- 판정: 고칠 목록

#### B2-011
- 분류: 2 중복 코드 (인코딩 허용 규칙 두 벌)
- 위치: bangul-subtitle-windows/backend/app/subtitle_exports.py:103, bangul-subtitle-windows/backend/app/batch_download.py:141
- 현재: "인코딩은 utf-8·cp949 뿐이고 cp949 는 SMI 에서만"이라는 규칙이 같은 식(`encoding not in ('utf-8', 'cp949') or (fmt != 'smi' and encoding != 'utf-8')`)으로 두 파일에 있다. 오류 문구만 다르다.
- 고칠 방법: `subtitle_exports.py`에 `ENCODINGS = ('utf-8', 'cp949')`와 `encoding_allowed(fmt, encoding)` 술어를 두고 두 곳이 `if not encoding_allowed(...)`로 쓴다. 각자의 문구('CP949 인코딩은 SMI에서만 선택할 수 있습니다.' / '파일 형식 또는 인코딩이 유효하지 않습니다.')는 그대로 둔다.
- 위험도: 낮음 (test_whitebox_text.py:296-302, test_behavior_baseline.py:55 가 덮는다)
- 동작 변경 가능성: 없음
- 확인: `cp949` (backend, *.py) → batch_download.py:141, subtitle_exports.py:103 두 곳뿐.
- 판정: 고칠 목록 (8.6 단계 1에서 "내보내기 형식" 상수를 단일화했는데 이 규칙만 남았다)

#### B2-012
- 분류: 5 읽기 어려운 코드 (형식별 분기 반복)
- 위치: bangul-subtitle-windows/backend/app/subtitle_exports.py:101-113, 153-174, 18
- 현재: `export_text`는 `txt → vtt → smi → (srt 가 아니면 오류) → srt` 순서의 if 사슬이라 "지원하지 않는 형식" 검사가 맨 끝에서 두 번째에 숨어 있다. `preview_labels`는 형식 검사를 `EXPORT_FORMATS`로 따로 하고, 자막 줄마다 형식을 4갈래로 다시 비교하며 vtt·smi 가지에 `_, start, end, _ = bounds[index]`가 두 번 나온다. 머리 주석 18줄 "의존: 없음(순수 함수, html·math 만)"은 23줄 `from .errors import DomainError`와 맞지 않는다.
- 고칠 방법: (1) 모듈 끝에 `_EXPORTERS = {'txt': _export_txt, 'srt': _export_srt, 'vtt': _export_vtt, 'smi': _export_smi}`를 두고 `export_text`는 "형식 검사(`fmt not in EXPORT_FORMATS`) → 인코딩 검사 → 호출" 순서로 쓴다(`_export_smi`만 encoding 인자를 받으므로 그 한 가지만 분기하거나 나머지도 `encoding` 을 받아 무시하게 맞춘다). 지금은 인코딩 오류가 형식 오류보다 먼저 나므로(`export_text([], 'ass', 'cp949')` → 인코딩 문구) 그 순서를 지키려면 인코딩 검사를 먼저 둔다. (2) `preview_labels`는 루프 앞에서 형식별 라벨 함수를 하나 고른 뒤 줄마다 그것만 부른다. (3) 18줄 주석을 "의존: errors.DomainError"로 고친다.
- 위험도: 낮음 (출력 바이트와 미리보기 문구가 tests/fixtures/behavior_baseline.json, test_whitebox_text.py:296-331 에 고정)
- 동작 변경 가능성: 없음 (오류 우선순위를 위 설명대로 지킬 때)
- 확인: `export_text\(|preview_labels|timed_cues|sami_events` → 호출처 video_routes.py:147,177,180, store.py:950, batch_download.py:289, analysis_schema.py:310. 8.5 "남긴 것"의 "단일 파일 json·vtt 형식"은 건드리지 않는다(VTT 는 `frontend/downloads.js:16` `DOWNLOAD_FORMATS`에도 있어 화면이 쓰는 형식이다).
- 판정: 고칠 목록

#### B2-013
- 분류: 2 중복 코드 / 5 읽기 어려운 코드 (문구 정리·시각 표기 조각 반복)
- 위치: bangul-subtitle-windows/backend/app/segment_edits.py:51, 90-91, 103, bangul-subtitle-windows/backend/app/subtitle_exports.py:49-50, 69
- 현재: (1) 줄바꿈 통일 `.replace('\r\n', '\n').replace('\r', '\n')`이 segment_edits.py:51 과 subtitle_exports.py:69 에 있다(묶음 밖 analysis_schema.py:311 에도). (2) "SRT 시각의 쉼표를 점으로" `timestamp(x).replace(',', '.')`이 subtitle_exports.py:50 `_vtt_time`(ms 입력)과 segment_edits.py:90-91 의 `stamp`(초 입력)에 있고, `stamp`는 `for` 루프 안 `if` 안에서 `def`로 매번 새로 정의된다. (3) `normalize_structure` 103줄은 문구 한 개를 검증하려고 `normalize_changes([{'id': segment_id}], [{'id': ..., 'text': ...}])[segment_id]`처럼 가짜 행 목록을 만들어 부른다.
- 고칠 방법: (1) `subtitle_exports.py`에 `unix_newlines(text)`를 두고 세 곳에서 쓴다. (2) `subtitle_exports.py`에 초를 받는 `dotted_timestamp(seconds)`를 두고 `_vtt_time`은 `dotted_timestamp(ms / 1000)`, segment_edits 는 이를 import 해 중첩 `def stamp`를 없앤다. (3) `segment_edits.py`에 `_clean_text(text)`(줄바꿈 통일 + 빈 문구·빈 줄·NUL·길이 검사, 어기면 같은 DomainError)를 뽑아 `normalize_changes`의 루프(51-54줄)와 103줄이 함께 쓴다.
- 위험도: 낮음 (test_whitebox_text.py:273-285, 491-560 과 behavior_baseline 이 덮는다. test_whitebox_text.py:547 이 `patch('backend.app.segment_edits.len` 으로 모듈의 `len`을 바꾸므로 길이 검사는 `segment_edits` 모듈 안에 남겨야 한다)
- 동작 변경 가능성: 없음
- 확인: `replace\('\\r\\n', '\\n'\)` (backend) → analysis_schema.py:311, segment_edits.py:51, subtitle_exports.py:69. `_vtt_time` → subtitle_exports.py:49,134,169 뿐.
- 판정: 고칠 목록

#### B2-014
- 분류: 1 안 쓰는 코드 (옛 사전 형식의 흔적, 테스트 전용 반환값)
- 위치: bangul-subtitle-windows/backend/app/term_dictionary.py:45-48, 85, 91-94, 97, 113, 115-130
- 현재: `entries`의 한 항목이 `(올바른 표현, 사유, [정규식])` 3원소인데 사유는 CSV 에 열이 없어 항상 `''`이고(94줄, 클래스 주석 47줄이 스스로 밝힘) 정규식 목록은 항상 1개다. 그래서 `inspect`가 `for entry → for pattern → for match` 3중 루프를 돈다. `inspect`가 돌려주는 두 번째 값 `protected`(보호 구간 목록)는 제품 코드 어디서도 쓰지 않는다: korean_review.py:98 은 `issues, _ =`로 버리고 dictionary_learning.py:142,144 는 `[0]`만 쓴다. `seen` 사전(85·93줄)은 값을 쓰지 않고 키 집합으로만 쓴다.
- 고칠 방법: `entries`를 `(correct, pattern)` 2원소로, `inspect`를 2중 루프로 줄인다. 응답의 `'detail': ''`은 화면(`frontend/korean-review.js:97`이 `issue.detail`을 읽음)과 API 모양 때문에 그대로 내보낸다. `protected` 반환을 없애려면 호출 3곳(korean_review.py:98, dictionary_learning.py:142,144)과 테스트(test_whitebox_dictionary.py:165,175-176,183-184,187,248)를 함께 고친다. `protected`는 **테스트 전용**(test_whitebox_dictionary.py:175-176 이 값 `[(1, 4)]`을 단언)이다. `seen`은 set 으로.
- 위험도: 중간 (test_whitebox_dictionary.py:65,231 이 `entry[0]`, 154-157 이 `entries` 동일성, 175-187 이 `inspect`의 2원소 반환에 묶여 있다. `entry[0]`은 2원소로 줄여도 그대로 통과한다)
- 동작 변경 가능성: 없음 (API 응답 `issues` 모양 유지 시)
- 확인: `\.inspect\(|\.entries\b|correct_terms\(|'detail'|\.detail\b` → 제품: term_dictionary.py:53,100,113,122,126, korean_review.py:98, dictionary_learning.py:140,142,144, frontend/korean-review.js:97. 테스트: test_whitebox_dictionary.py:65,93,97,124,149,154,157,165,175,178,183,184,187,231,248.
- 판정: 고칠 목록 (`entries` 단순화) / `protected` 반환 제거는 테스트 수정이 따르므로 같은 커밋에서 테스트와 함께

#### B2-016
- 분류: 5 읽기 어려운 코드 (소스에 보이지 않는 문자 리터럴)
- 위치: bangul-subtitle-windows/backend/app/korean_review.py:29
- 현재: `INVISIBLE_CHARACTERS = {ord('​'): None, ord('⁠'): None, ord('﻿'): None}`의 따옴표 안에 ZERO WIDTH SPACE(U+200B), WORD JOINER(U+2060), BOM(U+FEFF)이 **글자 그대로** 들어 있다. 편집기에서는 `ord('')`처럼 빈 따옴표로 보이고, 줄 중간의 BOM 은 편집기·포매터·복사 과정에서 조용히 지워질 수 있다(지워지면 `ord('')`가 되어 import 때 TypeError).
- 고칠 방법: `{0x200B: None, 0x2060: None, 0xFEFF: None}` 또는 `str.maketrans('', '', '\u200b\u2060\ufeff')`로 쓴다. 28줄 주석(문자 이름)은 그대로 둔다.
- 위험도: 낮음 (test_whitebox_dictionary.py:318-320 `comparison_text` 검사가 덮는다)
- 동작 변경 가능성: 없음
- 확인: `[\x{200B}\x{2060}\x{FEFF}]` (backend/app) → korean_review.py:29 한 줄(1건). `\\u200b|\\u2060|\\ufeff` (같은 파일) → 0건, 즉 이스케이프가 아니라 실제 문자다.
- 판정: 고칠 목록

#### B2-018
- 분류: 5 읽기 어려운 코드 (긴 함수)
- 위치: bangul-subtitle-windows/backend/app/term_dictionary.py:132-198
- 현재: `append_pairs`가 67줄(docstring 포함)이고 "다시 읽기·버전 비교 → 이미 있음 판정 → 충돌 확인 → 새 바이트 조립 → 임시 파일 쓰기·재검증 → 백업 → 재확인·바꿔치기"를 한 함수에서 한다. 같은 409 문구 `'CSV가 변경되었습니다. 최신 후보를 다시 확인해주세요.'`가 152·158·187줄에 세 번 나온다.
- 고칠 방법: 순서는 절대 바꾸지 않고(쓰기 → 임시 파일 검증 → 백업 → 재확인 → replace) 두 조각만 뽑는다: `_appended_bytes(raw, additions)`(163-169줄, BOM·CRLF 처리)와 `_backup(raw)`(181-185줄). 409 문구는 모듈 상수 `CHANGED_MESSAGE`로. `atomic_write_bytes`로 바꾸지는 않는다(141-142줄 주석과 REFACTORING.md 72줄 보류 사유 그대로).
- 위험도: 중간 (사용자 사전 파일 쓰기. 순서를 건드리지 않으면 test_whitebox_dictionary.py:190-310 이 덮는다)
- 동작 변경 가능성: 없음
- 확인: 해당 줄 직접 읽음. `_write_synced` → term_dictionary.py:175,185,219 뿐. `fsync` (backend/app) → file_safety.py:100, term_dictionary.py:222.
- 판정: 고칠 목록 (함수 조각 추출과 문구 상수만. `atomic_write_bytes` 전환은 REFACTORING.md 72줄 보류 항목이라 하지 않는다)

#### B2-019
- 분류: 5 읽기 어려운 코드 (DB 읽기와 비교 로직이 한 함수에 섞임)
- 위치: bangul-subtitle-windows/backend/app/dictionary_learning.py:82-129
- 현재: `saved_edits`가 48줄로 (가) 읽기 트랜잭션에서 영상 상태 확인·현재 저장본·이전 revision·AI 원본을 읽는 부분(91-106줄)과 (나) 행마다 구조 변경을 거르고 `extract_pairs`로 후보를 모으는 순수 로직(107-129줄)이 붙어 있다. `baseline`·`old`·`previous_rows`·`previous` 네 이름이 비슷한 뜻으로 이어져 흐름을 따라가기 어렵다.
- 고칠 방법: (가)를 `_load_rows(store, job_id, revision)` → `(rows, previous_rows)`로 뽑고(오류 문구·상태 코드 그대로), (나)를 순수 함수 `_candidates(rows, previous_rows, excluded)`로 뽑는다. `previous`(108줄)는 `previous_rows[id]['saved_text']`로 바로 읽으면 없어진다.
- 위험도: 낮음~중간 (test_whitebox_dictionary.py:461-560 이 `saved_edits`를 직접 부른다. 메서드 이름·시그니처는 유지)
- 동작 변경 가능성: 없음
- 확인: `saved_edits` → dictionary_learning.py:82,139,152, test_whitebox_dictionary.py:531,536.
- 판정: 고칠 목록

#### B2-020
- 분류: 5 읽기 어려운 코드 (필요 없는 지연 import)
- 위치: bangul-subtitle-windows/backend/app/batch_download.py:154, 286, bangul-subtitle-windows/backend/app/dictionary_learning.py:93, 98
- 현재: `from .segment_edits import current_segments`가 batch_download.py 의 `for job in jobs:` 루프 안(154줄)과 `_snapshot`의 `for file` 루프 안 else 가지(286줄), dictionary_learning.py:98 에 함수 안 import 로 있고, dictionary_learning.py:93 은 `from .history import ensure_job_visible`를 트랜잭션 한가운데서 import 한다. 순환 의존이 없어 지연할 이유가 없다: `segment_edits`는 `errors`·`subtitle_exports`만, `history`는 `errors`·`states`만 import 하고, batch_download.py:43 은 이미 `history`를 모듈 수준에서 import 한다.
- 고칠 방법: 네 줄을 각 파일 머리의 import 절로 올린다. dictionary_learning.py 머리 주석 17줄의 "(지연 import)" 표기를 지운다. batch_download.py 의 목차 쪽 지연 import(174-175, 297-298, 431줄: `analysis_status`·`analysis_topics`·`analysis_compat`·`analysis_exports`)는 이 묶음 밖 모듈의 의존 사슬을 끝까지 확인하지 못했으므로 그대로 둔다(머리 주석 25줄이 "지연 import"로 명시).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `^from |^import ` (history.py) → `time`, `typing`, `pydantic`, `.errors`, `.states` 뿐. segment_edits.py:15-20 직접 읽음. 테스트 patch: `ensure_job_visible|ensure_batch_visible|segment_edits\.current_segments` (tests) → test_whitebox_core_config.py 의 직접 호출뿐이고 `patch('backend.app.segment_edits.current_segments'` 같은 문자열 0건(지연 import 에 기대는 테스트 없음).
- 판정: 고칠 목록

#### B2-021
- 분류: 2 중복 코드 (렌더 재사용 판단이 store 와 두 벌)
- 위치: bangul-subtitle-windows/backend/app/batch_download.py:312-323, 355-357, 575-582 (상대: bangul-subtitle-windows/backend/app/store.py:930-947)
- 현재: "같은 revision 의 진행 중 렌더나 파일이 남은 완료 렌더가 있으면 재사용, 없으면 `renders`에 queued 행을 INSERT"하는 로직이 `Store.create_render`(store.py:930-947)와 `BatchDownloads._render`(312-323줄) + `_reusable`(575-582줄)에 각각 있다. 차이: (a) store 는 상태 목록을 `states.REUSABLE_RENDER_STATES`에서 가져오는데 batch_download.py:315 는 `('queued','rendering','completed')`를 SQL 문자열에 직접 적었다. (b) store 는 파일이 사라진 완료 행을 `failed`로 고치고 batch_download 는 건너뛰기만 한다. (c) batch_download 는 `renders` 표에 직접 INSERT(322줄)·UPDATE(356줄)를 한다.
- 고칠 방법: 1단계(확실): 315줄을 `f'... AND state IN {REUSABLE_RENDER_STATES} ...'`로 바꾸고 `from .states import REUSABLE_RENDER_STATES`를 더한다. 2단계: store 에 `claim_render(db, job_id, revision)` → `(행 dict, 새로 만들었는지)`를 두고 `create_render`와 `_render`가 함께 쓴다. `_reusable`은 store 쪽 판정과 하나로 합친다. 이때 (b) 차이(사라진 완료 행을 failed 로 고칠지)를 한쪽으로 맞춰야 한다.
- 위험도: 낮음 (1단계) / 중간 (2단계: DB 쓰기와 `BEGIN IMMEDIATE` 범위, test_whitebox_batch_upload.py:1096-1260 이 `_render`·`Path.is_file` patch 에 묶임)
- 동작 변경 가능성: 1단계 없음. 2단계는 있음(일괄 MP4 경로에서도 파일 없는 완료 렌더 행이 `failed`로 바뀌게 됨)
- 확인: `REUSABLE_RENDER_STATES|BUSY_RENDER_STATES` → states.py:53,55, store.py:47,931, history.py:27,101. `INSERT INTO renders|UPDATE renders` → batch_download.py:322,356, store.py:191,234,943,946,963.
- 판정: 고칠 목록 (1단계) / 2단계는 판단 필요 (8.6 단계 5 "상태 묶음 단일 출처 `states.py`"의 누락분이라 1단계는 문서 방향과 같다. 2단계는 DB 상태 변화가 따른다)

#### B2-022
- 분류: 5 읽기 어려운 코드 (같은 경로·문구 리터럴 반복)
- 위치: bangul-subtitle-windows/backend/app/batch_download.py:292, 326, 370, 386, 376, 383, 492, 380, 423
- 현재: 고정 자막 파일 경로 `task['_folder'] / (file['id'] + '.caption')`가 네 번(292·326·370·386줄), `'download.zip'`이 두 번(383·492줄), `'partial.zip'` 한 번(376줄), 문구 `'ZIP 파일 용량 제한을 초과했습니다.'`가 두 번(380·423줄) 나온다. 파일 이름 규칙이 머리 주석(15-16줄)과 코드 여러 곳에 흩어져 있다.
- 고칠 방법: 모듈 상수 `ARCHIVE_NAME = 'download.zip'`, `PARTIAL_NAME = 'partial.zip'`, `CAPTION_SUFFIX = '.caption'`, `ARCHIVE_TOO_LARGE = 'ZIP 파일 용량 제한을 초과했습니다.'`와 보조 함수 `_caption_path(task, file)`를 두고 바꿔 쓴다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `\.caption|partial\.zip|download\.zip` (backend/app) → batch_download.py 뿐(reset_jobs.py:221 은 폴더 이름 `'batch_downloads'`만 쓴다).
- 판정: 고칠 목록

#### B2-023
- 분류: 1 안 쓰는 코드 (도달할 수 없는 분기)
- 위치: bangul-subtitle-windows/backend/app/batch_download.py:143-146
- 현재: `_plan`이 143줄 `ensure_batch_visible(db, batch_id)`로 묶음이 없으면 이미 404(`'작업 기록을 찾을 수 없습니다.'`, history.py:44-46)를 던진 뒤, 144-146줄에서 같은 표·같은 ID 를 다시 읽고 `if not batch: raise DomainError('작업 묶음을 찾을 수 없습니다.', 404)`를 둔다. 두 조회는 한 읽기 트랜잭션(133줄·275줄 `BEGIN`) 안이라 둘째 조회만 빈 결과가 나올 수 없다.
- 고칠 방법: 145-146줄을 지운다(144줄 `batch['state']` 조회는 남긴다). 더 줄이려면 `ensure_batch_visible`이 행을 돌려주게 하는 방법이 있지만 `history.py`(다른 묶음) 시그니처가 바뀌므로 하지 않는다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `작업 묶음을 찾을 수 없습니다` → batch_download.py:146, store.py:260,318,491,577,657. 테스트에서 이 문구를 batch_download 경로로 단언하는 곳 0건(tests 검색 결과 없음). `ensure_batch_visible` 본문은 history.py:42-48 을 읽어 확인. test_file_contracts.py:46-51 은 `BatchDownloads.__new__`로 `plan`만 부르며 이 분기와 무관.
- 판정: 고칠 목록

#### B2-024
- 분류: 6 구조 문제 (필요 없는 함수 주입)
- 위치: bangul-subtitle-windows/backend/app/batch_export_plan.py:16, 24, 28, 35, 53, bangul-subtitle-windows/backend/app/batch_download.py:63-74, 169-170
- 현재: `build_plan(..., *, archive_namer, filename)`이 이름 짓기 함수 두 개를 인자로 받는다. 그런데 제품 호출자는 batch_download.py:169-170 하나이고 늘 `archive_namer=archive_names, filename=download_filename`을 넘긴다. `batch_export_plan`은 이미 `download_names`(folder_archive_name)를 직접 import 하므로 `download_filename`을 주입받을 이유가 없고, `archive_names`는 `download_filename`만 쓰는 순수 함수인데 `batch_download.py`에 있어서 주입이 필요해진 것이다.
- 고칠 방법: `archive_names`를 `download_names.py`로 옮기고(이름 규칙과 한 파일에), `build_plan`이 `download_names`에서 두 함수를 직접 import 해 키워드 인자 두 개를 없앤다. 테스트 수정: `from backend.app.batch_download import archive_names`(test_behavior_baseline.py:22, test_whitebox_batch_upload.py:33)의 import 경로, `build_plan(... archive_namer=archive_names, filename=download_filename)` 호출 8곳(test_whitebox_batch_upload.py:188-228).
- 위험도: 중간 (테스트 10곳이 지금 시그니처·위치에 묶임. `plan_key` 해시 입력은 건드리지 않는다)
- 동작 변경 가능성: 없음
- 확인: `build_plan\(|archive_names|archive_namer` → 제품: batch_download.py:63,169-170, batch_export_plan.py:24,35. 테스트: test_behavior_baseline.py:22,44, test_whitebox_batch_upload.py:33,169,175,188-228. 테스트도 다른 함수를 주입하는 경우는 0건(전부 같은 두 함수).
- 판정: 고칠 목록


### 묶음 C1: 백엔드 목차

#### C1-001
- 분류: 4 문제를 일으킬 수 있는 코드
- 위치: bangul-subtitle-windows/backend/app/analysis_model.py:238-254
- 현재: `start()`는 "살아 있는 프로세스가 있으면 그대로"(238) 다음에 GPU 실행기를 시도하고, 마지막에 `if self.process is None:`(253)일 때만 CPU 실행기를 띄운다. llama-server 가 스스로 죽은 경우(`poll()`이 None 아님) `self.process`는 죽은 Popen 객체로 남아 있어 None 이 아니다. GPU 를 쓰지 않는 PC(`compute_device.runtime()`이 None)에서는 아무것도 띄우지 않고 정상 반환한다.
- 지금 실제로 일어나는 경로: CPU PC 에서 목차 LABEL 도중 llama-server 가 죽는다(메모리 부족, 작업 관리자 종료) → `_generate_once` 가 503 을 던지고 `generate()`는 `device != 'cuda'`라 그대로 올린다(395-397). `close()`는 불리지 않는다 → 사용자가 "목차 생성"을 다시 누른다 → `Worker._dispatch`의 `prepare_text_model(service)`는 공용 모델(main.py:160-179)을 `keep`으로 남긴다(worker.py:340-343) → `Analyses.request`가 parent 를 남겨 실패한 실행의 체크포인트를 잇는다(analysis_service.py:139-141, 198-201). 신호 단계 체크포인트가 이미 있으므로 `analyze`는 `model.close()`(analysis_topics.py:149)를 건너뛴다 → `model.start(check)`가 아무것도 하지 않는다 → `_Caller.fits` → `prompt_tokens` 가 연결 거부로 503 `'텍스트 분석 실행기의 템플릿·입력 크기를 확인하지 못했습니다.'`. 다른 종류의 작업(STT 묶음·렌더·부분 재인식의 `release_text_models()`)이나 서버 재시작 전까지 재시도가 계속 같은 자리에서 실패한다. 요약·문제도 같은 모델이라 같다.
- 고칠 방법: 238-239 의 살아 있음 검사 바로 뒤에, 프로세스 객체가 남아 있으면(죽은 것이므로) `self.process = None`으로 비운다. 253 의 조건은 그대로 둔다(= "GPU 로 띄우지 못했다"). 테스트 하나를 더한다: `poll()`이 종료 코드를 돌려주는 가짜 프로세스를 넣고 `start()`가 `Popen`을 한 번 부르는지(`tests/test_whitebox_core_analysis.py` `test_start_reuses_running_and_verified_process` 옆).
- 위험도: 낮음
- 동작 변경 가능성: 있음(결함 수정. 죽은 서버 뒤의 다음 실행이 실패 대신 서버를 다시 띄운다. 정상 경로는 같다)
- 확인: `poll|returncode` 를 tests 의 test_analysis_model·test_compute_device·test_whitebox_core_analysis·test_summary_roles 에서 검색 → CPU 에서 죽은 프로세스 뒤 `start()`를 검사하는 테스트 없음(GPU 종료는 test_compute_device.py:413, 451). `release_text_models|prepare_text_model` 을 worker.py 에서 검색 → 322-343, 485, 494-504, 638-653.
- 판정: 고칠 목록

#### C1-004
- 분류: 5 읽기 어려운 코드
- 위치: bangul-subtitle-windows/backend/app/analysis_anchor.py:452-552
- 현재: `plan_chapters`가 101줄이고 안에 클로저 5개(`plan_fields`, `plan_fits`, `label`, `label_in_parts`, `labelled`)가 있다. `label`은 캐시 조회·프롬프트 조립·크기 판단·제목 검사와 대체·요약 정리를 한 함수에서 하고(486-510), `label_in_parts`는 조각 수 탐색 루프 뒤에 루프 변수 `asks`를 밖에서 쓴다(518-526). PLAN → LABEL → REFINE → REBALANCE → 다시 LABEL 의 다섯 단계가 클로저 정의 사이에 흩어져 순서가 한눈에 안 보인다.
- 고칠 방법: 같은 파일 안에서 (1) LABEL 묶음을 모듈 수준 클래스 하나로 뺀다(예: `_Labeller(caller, words, settings, validate_title)`에 `label`·`_in_parts`·`all(bounds)`와 캐시 dict). (2) PLAN 단계(476-481)를 `_plan_boundaries(caller, chunks, targets, …)`로 뺀다. `plan_chapters`에는 다섯 단계 호출과 `report` 채우기만 남긴다. 프롬프트 문자열·필드 dict·호출 순서·`caller.ask` 인자는 한 글자도 바꾸지 않는다.
- 위험도: 중간(테스트와 측정 스크립트가 내부 이름에 묶여 있다)
- 동작 변경 가능성: 없음(호출 순서와 프롬프트를 유지할 때). 프롬프트·필드가 바뀌면 `PIPELINE_V2`를 올리지 않는 한 옛 결과가 최신으로 남으므로(8.6 알려진 한계) 건드리지 않는다.
- 확인: `_Caller|_refine|_rebalance|analysis_anchor\.` 를 앱 전체 `*.py` 에서 검색 → `tests/test_analysis_topics.py:331`(`_refine` import), `:397`(`_Caller` import), `tests/run_pipeline_timing.py:117, 153`(`analysis_anchor._Caller.ask`를 바꿔 끼움), `:131, 136`(`template is analysis_anchor.PLAN_PROMPT`/`LABEL_PROMPT` 비교). 따라서 `_Caller.ask(template, fields, variable, schema)` 서명, `_refine(plans, chunks, words, caller, settings)` 서명, 프롬프트 상수 객체는 유지해야 한다.
- 판정: 고칠 목록

#### C1-005
- 분류: 5 읽기 어려운 코드
- 위치: bangul-subtitle-windows/backend/app/analysis_anchor.py:92, 142, 166, 213-242, 265, 281, 415, 428-430, 449, 548, 567-569, 578
- 현재: (a) 이름 없는 숫자: 창 크기 기준 1800·7200(142), 신호 생략 기준 단어 10개·60초(166), anchor 최소 4자(265), 조기 종료 .99(281), 토큰 수 대체 여유 256(415), 자르기 하한 50자·3/4(428-430), 대체 제목 20자(449), REFINE 발췌 300자(567-569), 경계 이동 최소 10초(578). (b) `split_chunks`에 `points = [0.0] + sorted(bounds) + [duration]`가 세 번, "가장 큰 청크를 신호가 센 곳에서 나눈다"가 두 루프에 반복된다(213-242). (c) 한 줄에 조건이 뭉친 곳: `join_words` 92, `_refine` 578(120자 초과). (d) 축약 이름 `s`, `e`, `t`, `lo`, `hi`, `nxt`, `lst`(4.3 기준). (e) 548 의 `matched = sum(1 for lst in anchor_lists for _ in lst)`는 매칭된 수가 아니라 모델이 낸 anchor 수이고 `sum(len(…))`와 같다.
- 고칠 방법: (a)는 모듈 수준 상수로 이름 붙이고 근거가 없으면 "경험적 값"이라 적는다. **`AnchorSettings` 필드로 넣지 않는다**(`asdict`가 지문에 들어가 저장된 목차가 모두 '갱신 필요'가 된다, analysis_anchor.py:66-67). (b)는 `split_chunks` 안에 `spans()`와 `split_largest(over)` 지역 함수를 둔다. (c)(d)(e)는 지역 정리. `report`의 키 `anchors`는 저장 결과 진단에 들어가므로 그대로 둔다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(값과 저장 키를 그대로 둘 때)
- 확인: `anchor_settings|AnchorSettings` 를 앱 전체에서 검색 → analysis_topics.py:44, 53, 118 과 tests/test_analysis_topics.py:112, 266, 268(필드 이름으로 `replace`). 필드를 더하거나 빼지 않으면 영향 없음.
- 판정: 고칠 목록

#### C1-006
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/backend/app/analysis_anchor.py:409, 413-416 / analysis_model.py:409 (받는 쪽: analysis_model_spec.py:36-76)
- 현재: "프롬프트에 쓸 수 있는 토큰 수 = 문맥 − 출력 예약 − 여유" 계산과 "실제 모델이면 `prompt_tokens`, 대역 모델이면 `token_count + 256`" 분기가 여러 곳에 있다. C1 안: `_Caller.__init__`(409), `_Caller.fits`(414-416), `_generate_once`(409, 같은 부등식). C1 밖: summary_generation.py:141-145, question_generation.py:303-307.
- 고칠 방법: `AnalysisModelSpec`에 `@property prompt_budget`(= `context_tokens - max_output_tokens - safety_tokens`)을 더해 세 곳이 쓴다. property 는 dataclass 필드가 아니라 `asdict`·지문에 들어가지 않는다(analysis_model_spec.py:70-76). 대체 여유 256 은 `spec.safety_tokens`와 같은 값이므로 그 이름을 쓴다.
- 덧붙임(판단 필요): 같은 프롬프트의 토큰 수를 최대 세 번 잰다. `label`의 `caller.fits`(493) → `caller.ask` 안의 `fits`(428) → `generate`의 `prompt_tokens`(analysis_model.py:408). 한 번에 HTTP 2회(/apply-template, /tokenize)다. 줄이면 요청 횟수가 바뀌어 `request` 호출 순서를 고정한 테스트(tests/test_whitebox_core_analysis.py:216)를 봐야 한다. 측정하지 않았다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(property 추가와 치환만 할 때)
- 확인: `context_tokens|safety_tokens|\+ 256` 을 backend/app 에서 검색 → 위 위치.
- 판정: 고칠 목록(property). 측정 횟수 줄이기는 판단 필요

#### C1-007
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/backend/app/analysis_topics.py:69-70, 102-103, 176-177 / analysis_validation.py:53-65
- 현재: "제목의 숫자·한자가 소유 자막에 있는가 + 한국어인가" 두 줄 쌍(`check_evidence(title, list(rows), rows)` + `korean(title, list(rows.values()))`)이 `settle_title`, `validate_new_chapters`, `analyze` 안 `validate_title` 세 곳에 있다.
- 고칠 방법: analysis_topics.py 에 `check_title(title, rows_by_id)` 하나를 두고 세 곳이 부른다. `check_evidence`·`korean` 서명은 테스트가 직접 부르므로 그대로 둔다.
- 덧붙임(판단 필요): 모든 호출이 `ids = list(allowed)`라 `check_evidence` 첫 검사(59-60, `EVIDENCE_OUTSIDE`)는 걸릴 수 없다. `ids` 인자를 없애려면 테스트 호출 2곳을 고쳐야 한다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `check_evidence\(|\bkorean\(` 를 앱 전체 `*.py` 에서 검색 → 제품 코드는 analysis_topics 6줄뿐, 테스트는 tests/test_analysis_topics.py:153, 155, tests/test_whitebox_core_analysis2.py:136, 138. `EVIDENCE_OUTSIDE` 검색 → analysis_validation.py:60 한 곳(테스트·프런트 참조 0건).
- 판정: 고칠 목록

#### C1-010
- 분류: 6 구조 문제
- 위치: bangul-subtitle-windows/backend/app/analysis_schema.py:307 / analysis_service.py:158 / analysis_status.py:43-44 / analysis_compat.py:29, 106
- 현재: 함수 안 지연 import 6줄이 순환 참조 없이 남아 있다. analysis_schema.py:20 과 307 은 이유를 "순환 참조 방지"라고 적었지만 `subtitle_exports`는 `.errors`만 import 한다(예전에 `store`에서 재export 받던 때의 흔적, ENGINEERING 8.5 3단계). analysis_service.py:158 은 같은 모듈을 파일 머리(37)에서 이미 import 하고 있다.
- 고칠 방법: 6줄을 각 파일 머리 import 로 올리고 analysis_schema.py:20 의 "(…지연 import: 순환 참조 방지)" 설명을 지운다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `^\s*from \.(analysis_\w+|summary_\w+|…) import` 를 backend/app 에서 검색해 import 그래프를 확인 → analysis_topics(→ analysis_anchor, analysis_embedding, analysis_schema, analysis_validation), summary_context(→ analysis_validation, json_text), subtitle_exports(→ errors), summary_style(→ sentence_segmentation → 표준 라이브러리만) 어느 것도 analysis_compat·analysis_status·analysis_service 를 import 하지 않는다. 테스트가 원본 모듈 이름을 patch 해 지연 import 에 기대는지: `analysis_schema\.capture_source|analysis_topics\.PIPELINE_V2|analysis_schema\.layout_matches|analysis_topics\.(ANALYSIS_KIND|validate_new_chapters)|summary_context\.chapter_digest|subtitle_exports\.export_text` 를 앱 전체 `*.py` 에서 검색 → 테스트 0건(문서 주석 2건뿐). `patch('backend.app.analysis_compat.capture_source')`(tests/test_whitebox_core_analysis.py:84)는 머리 import 이름이라 영향 없음.
- 판정: 고칠 목록

#### C1-011
- 분류: 6 구조 문제
- 위치: bangul-subtitle-windows/backend/app/analysis_schema.py:444-466
- 현재: `analysis_requests` 표를 만드는 `ensure_request_schema(db)`가 계약 모듈에 있다. 이 모듈 머리 원칙 5는 "이 모듈은 DB 를 읽기만 한다"(15)인데 DDL 을 실행한다. 표 이름과 같은 모듈 `analysis_requests.py`에는 INSERT 만 있다.
- 고칠 방법: 함수를 `analysis_requests.py`로 옮기고 `analysis_service.py:37`과 테스트 import 를 고친다. SQL 문은 그대로.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `ensure_request_schema` 를 앱 전체 `*.py` 에서 검색 → analysis_schema.py:448, analysis_service.py:37, 70, tests/test_analysis_compat.py:27, 254, 267, 268.
- 판정: 고칠 목록

#### C1-016
- 분류: 5 읽기 어려운 코드
- 위치: bangul-subtitle-windows/backend/app/analysis_embedding.py:180-232
- 현재: `encode`가 53줄이고 가장 깊은 곳이 6단이다(`for attempt` → `try` → `with` → `for at` → `for offset` → `if`). "배치 인코딩 + 토큰 수 가중 합"과 "GPU 실패 시 CPU 로 한 번 다시"가 한 덩어리다.
- 고칠 방법: 198-219 의 안쪽(배치를 돌아 문맥별 가중 합을 만들고 정규화한 목록을 돌려주는 부분)을 `_encode_chunks(chunks, owners, count, check)`로 뺀다. `encode`에는 조각 나누기, 시도 루프, 실패 처리만 남긴다. 예외 처리 순서(`InterruptedError` 먼저, 그다음 `Exception`)와 `metrics` 증가 위치는 그대로.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `embedding\.(_\w+|encode|start|close|device)` 를 tests 에서 검색 → 테스트는 `encode`·`start`·`close`·`_move_to_gpu`와 속성 `model`·`tokenizer`·`max_tokens`·`device`만 쓴다(tests/test_compute_device.py:307-376, tests/test_whitebox_core_analysis.py:113-189, tests/test_analysis_embedding.py:67-100). 새 비공개 메서드 추가는 걸리지 않는다.
- 판정: 고칠 목록

#### C1-017
- 분류: 5 읽기 어려운 코드
- 위치: bangul-subtitle-windows/backend/app/analysis_model.py:151-187
- 현재: `_record_memory`가 37줄이고, Windows 분기는 호출할 때마다 메서드 안에서 ctypes 구조체 클래스를 정의하고 함수 인자 형을 다시 설정한다. 모델 수명 관리와 무관한 플랫폼 코드가 클래스 한가운데 있다.
- 고칠 방법: 모듈 수준 함수 `_peak_rss_bytes(pid)`(POSIX `/proc` 읽기와 Windows `GetProcessMemoryInfo`를 각각 작은 함수로)로 빼고, `_record_memory`는 `self.process` 확인과 `max` 갱신 3~4줄만 남긴다. `os`·`ctypes`는 지금처럼 호출 시점에 이름으로 찾는다(테스트가 `analysis_model.os`를 바꾼다).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `_record_memory` 를 tests 에서 검색 → tests/test_whitebox_core_analysis.py:245, 295-313(메서드를 직접 부르고 `am.os`를 patch), tests/test_compute_device.py:405(`patch.object(model, '_record_memory')`). 메서드 이름을 유지하면 그대로 통과할 구조다(실행하지 않음).
- 판정: 고칠 목록

#### C1-018
- 분류: 1 안 쓰는 코드
- 위치: bangul-subtitle-windows/backend/app/analysis_model.py:60, 109
- 현재: 클래스 속성 `identity = IDENTITY`(109)는 `__init__`이 항상 `self.identity = spec.identity`(114)로 덮어써 읽히지 않는다. 모듈 상수 `IDENTITY`(60)는 그 한 줄과 테스트만 쓴다(테스트 전용).
- 고칠 방법: 109 줄을 지운다. `IDENTITY`는 테스트가 import 하므로 남기거나, 테스트를 `DEFAULT_SPEC.identity`로 바꾸고 함께 지운다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `\bIDENTITY\b` 를 앱 전체에서 검색 → analysis_model.py:60, 109, tests/test_analysis_model.py:35, 90. `LlamaTextModel\.identity`(클래스로 직접 읽기) 검색 → 0건.
- 판정: 고칠 목록

#### C1-021
- 분류: 1 안 쓰는 코드
- 위치: bangul-subtitle-windows/backend/app/analysis_requests.py:25, 41
- 현재: `register_source`가 INSERT 뒤 `SELECT *`로 행을 다시 읽어 dict 로 돌려주지만 반환값을 쓰는 호출자가 없다. STT 저장 트랜잭션 안에서 매번 도는 질의다(source_snapshot 전체를 다시 읽는다).
- 고칠 방법: 41 줄의 SELECT 와 반환을 지우고 docstring 25 줄의 "그 행을 dict 로 돌려준다"를 고친다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `register_source` 를 앱 전체 `*.py` 에서 검색 → 호출 analysis_service.py:146, output_stage.py:104, store.py:778, tests/test_whitebox_core_analysis2.py:279, 286 모두 반환값을 버린다. `= register_source\(` 검색 → 0건. tests/test_whitebox_core_store.py:486 은 `side_effect`로 바꿔 끼우며 반환값을 쓰지 않는다.
- 판정: 고칠 목록


### 묶음 C2: 백엔드 요약·문제·공통 실행 뼈대

#### C2-001
- 분류: 4 문제를 일으킬 수 있는 코드 (경쟁 상태)
- 위치: bangul-subtitle-windows/backend/app/summary_service.py:326-339 (`Summaries.cancel`, `Questions` 도 상속)
- 현재: `self.lock` 만 잡고 `BEGIN IMMEDIATE` 없이 `SELECT id …`(330-331) → `UPDATE … cancelled`(335-336)를 한다. `store.connection()`(store.py:154-163)은 Python 기본 격리(SELECT 는 트랜잭션 밖, UPDATE 때 암묵 BEGIN)라 두 문장이 서로 다른 트랜잭션이다. REFACTORING 81줄의 "발견한 결함"이 지금도 그대로다. `Analyses.cancel`(analysis_service.py:225-226)은 `BEGIN IMMEDIATE` 로 묶는다.
- 실제 경쟁 경로: Worker 스레드의 `update()`(345-349)는 `self.lock` 을 잡지 않는다. (1) cancel 의 SELECT 가 running 행을 본다 → `active=True`, 취소 신호 set(334) → (2) 그 사이 Worker 가 `update(state='completed')`(452-454)를 커밋 → (3) cancel 의 UPDATE 는 0행 → (4) `self.model.close()`(338) 실행, `status()` 는 completed. 결과: 취소가 반영되지 않았는데 모델 프로세스만 닫힌다(다음 단계가 모델을 다시 띄움). 데이터 손상은 없다(UPDATE 가 `state IN (…)` 조건으로 자기 방어를 한다). `execute` 의 claim, `request`, `recover` 는 `self.lock` 을 잡으므로 cancel 과 엇갈리지 않는다.
- 고칠 방법: 329줄 `with` 바로 아래에 `db.execute('BEGIN IMMEDIATE')` 한 줄. 그러면 SELECT 가 본 상태와 UPDATE 대상이 항상 같다(Worker 의 완료 저장이 먼저면 ids 가 비어 `model.close()` 를 부르지 않고, 나중이면 0행으로 끝나 cancelled 가 남는다).
- 위험도: 높음(동시성). 변경은 한 줄
- 동작 변경 가능성: 있음(위 경쟁 순간에만: "완료됐는데 모델이 닫힘"이 "완료 또는 취소 중 하나로 일관"이 된다)
- 확인: `cancel\(` 을 tests 에서 검색 → test_summary.py:420·567·625 가 `summaries.cancel` 을 부른다(통과 유지 대상). `summary_runs|question_runs` 를 backend 에서 검색 → `self.lock` 없이 쓰는 곳은 `Summaries.update`, `Store.complete→register`, `output_stage`, `reset_jobs`, `analysis_overview.py:87`
- 판정: 고칠 목록(결함 수정이므로 리팩토링 커밋과 분리한 fix 커밋 권장)

#### C2-003
- 분류: 2 중복 코드
- 위치: summary_service.py:397-400 ↔ analysis_service.py:265-268 (`check` 클로저), summary_service.py:367-372 ↔ analysis_service.py:290-296 (`_interrupted`), summary_service.py:345-349 ↔ analysis_service.py:344-349 (`update`/`_update`), summary_service.py:124 ↔ analysis_service.py:81 (서버 재시작 때 running→queued), summary_service.py:364-365 ↔ analysis_service.py:364-365
- 현재: `RunService` 로 옮긴 뒤에도 두 서비스에 같은 코드가 남아 있다. `check` 는 글자까지 같다. `_interrupted` 는 "`_resumable` 이면 queued/waiting_worker, 아니면 cancelled" 로 같고 요약만 `finished` 를, 목차만 `error=None` 을 더 적는다. "running 행만 바꾸는 UPDATE"는 이름만 다르다(`update` 공개 이름 / `_update`).
- 고칠 방법: `derived_runs.RunService` 에 (1) `_checker(event)`(InterruptedError 를 던지는 함수 반환), (2) `_requeue_running(db)`(`UPDATE {RUN_TABLE} SET state='queued',phase='waiting_worker' WHERE state='running'`), (3) `_interrupted(run_id)` 를 두고 서비스별 차이는 훅 한 개(`_interrupt_values(resumable)` 가 열 사전을 돌려줌)로 남긴다. `Summaries.update` 는 `_update` 로 이름을 맞춘다(목차의 `_update` 는 `stage_times.enter` 가 붙어 있어 본문은 합치지 않는다). `storage_failed` 는 서명을 그대로 둔다(아래 확인).
- 위험도: 중간(두 파일 + derived_runs, 동시성 코드 이동)
- 동작 변경 가능성: 없음(열·문구 그대로일 때)
- 확인: `_interrupted|\._update\(|_claim|_release\(|_halted|_resumable` 을 tests·scripts 에서 검색 → 참조 0건. 테스트가 묶인 이름은 `.active`·`.notified`·`.paused`(test_analysis_execution.py:108-109, test_analysis_requests.py:202, test_summary.py:511, test_whitebox_core_summary.py:152, test_whitebox_core_analysis2.py:290)와 `storage_failed` 호출 서명(test_whitebox_core_worker.py:68-70: 목차 `('a')`, 요약 `('s', cause='x', recovery_attempt=1)`). `summaries\.update\(` tests 검색 → 0건
- 판정: 고칠 목록(ENGINEERING 1099줄의 "각 서비스에 남는 것" 목록에 없는 잔여 복사본)

#### C2-005
- 분류: 5 읽기 어려운 코드
- 위치: summary_service.py:378-465 (`Summaries.execute`, 88줄)
- 현재: 한 함수에 claim, 클로저 4개(`check`·`set_phase`·`set_progress`·`write_diagnostic`), 입력 검증, 목차 고정, 생성, 결과 조립, 저장, 실패 분기가 다 들어 있다. `current_phase`·`current_progress` 는 실패 진단에만 쓰려고 `nonlocal` 로 들고 다닌다. 431-436줄은 `chapter_snapshot` 이 있을 때도 DB 연결을 열고, 435줄 UPDATE 는 `self.update(run_id, chapter_snapshot=…)` 와 같은 문장이다.
- 고칠 방법: 본보기인 `Analyses.execute`(analysis_service.py:246-338)처럼 `_validated_source(run)`, `_pinned_chapters(run_id, run, source)`, `_generate_result(run_id, run, source, chapters, check, track)`, `_save_result(run_id, result)` 로 나눈다. 진행 위치는 `track = dict(phase='loading', progress={})` 하나로 넘긴다. 435줄은 `self.update` 재사용.
- 위험도: 중간(test_summary·test_whitebox_core_summary·test_questions 가 execute 흐름을 덮는다)
- 동작 변경 가능성: 없음(진단 레코드 키·순서와 오류 문구 유지)
- 확인: `_record_failure|write_diagnostic` tests 검색 → 0건(내부 이름에 묶인 테스트 없음)
- 판정: 고칠 목록

#### C2-006
- 분류: 5 읽기 어려운 코드 / 6 구조
- 위치: summary_service.py:284-313 (`recover` 의 for 본문), 294-297
- 현재: for → `if reason is None` → try/except → `if not chapter_work` 로 4단 중첩이다. except 안에서 목차 테이블(`analysis_runs`·`analysis_requests`)의 상태를 직접 SQL 로 묻는다. 같은 질의가 analysis_overview.py:45-46 에 그대로 있고 output_stage.py:98 에도 비슷한 것이 있다. 또 276줄은 `None` 을, 316줄은 목록을 돌려준다(worker.py:678 이 `or []` 로 받는다).
- 고칠 방법: (1) `_chapter_block(db, row)` 로 try/except 를 빼 `None`(진행) / `'CHAPTERS_REQUIRED'`(보류) / `'FAILED'`(실패 처리함)를 돌려주게 한다. (2) "이 영상의 목차 작업이 대기·진행 중인가"를 `analysis_requests.py` 에 함수 하나로 두고 세 곳이 쓴다. (3) 276줄은 `return []`.
- 위험도: 중간((2)는 C1·A2 파일과 겹친다)
- 동작 변경 가능성: 없음
- 확인: `analysis_requests WHERE job_id=\? AND state='pending'` backend 검색 → summary_service.py:296, analysis_overview.py:46, output_stage.py:98, analysis_status.py:91. `\.recover\(` 검색 → 반환값을 쓰는 곳은 worker.py:678 뿐
- 판정: 고칠 목록

#### C2-007
- 분류: 1 안 쓰는 코드
- 위치: summary_service.py:52-53, 470
- 현재: `UNLOGGED_MESSAGE_CODES = ('UNSUPPORTED_CONDITION', 'SUMMARY_CHAPTER_OMITTED')` 에 든 코드를 던지는 곳이 없다. 470줄의 `code not in UNLOGGED_MESSAGE_CODES` 는 항상 참이다.
- 고칠 방법: 상수와 주석(52줄)을 지우고 470줄을 `log_message = isinstance(exc, DomainError)` 로 줄인다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `UNSUPPORTED_CONDITION|SUMMARY_CHAPTER_OMITTED` 를 저장소 전체(reference_project 제외)에서 검색 → 코드 참조는 summary_service.py:53 한 곳. 나머지는 docs/history 기록뿐이며 docs/history/PORT_GAP_ANALYSIS_20261101.md:85 가 이미 "잔존 상수"로 적어 두었다
- 판정: 고칠 목록

#### C2-008
- 분류: 5 읽기 어려운 코드 (일관되지 않은 스타일)
- 위치: summary_service.py:51, 250, 331, 336 (참고: 116 은 인덱스 DDL)
- 현재: `ACTIVE_STATES = DERIVED_PENDING_STATES` 별칭을 만들어 250줄 한 곳에서만 쓰고, 같은 묶음 `('pending','queued','running')` 을 331·336줄 SQL 에는 글자로 박았다. `states.py` 를 단일 출처로 삼은 8.6 단계 5와 어긋난다.
- 고칠 방법: 별칭을 지우고 `DERIVED_PENDING_STATES` 를 직접 쓴다. 331·336줄은 `RUNNABLE_JOB` 처럼 f-string `IN {DERIVED_PENDING_STATES}`. 116줄 DDL 은 그대로 둔다(저장된 인덱스 정의).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `ACTIVE_STATES` 검색 → summary_service.py:51·250 뿐(tests/run_summary_quality.py:50 은 같은 이름의 별개 지역 상수)
- 판정: 고칠 목록

#### C2-010
- 분류: 4 문제를 일으킬 수 있는 코드 (잠금 누락)
- 위치: summary_style.py:43-67 (`plain_endings`)
- 현재: `kiwi_analyzer()` 로 받은 공용 Kiwi 로 `tokenize`·`join` 을 하면서 `kiwi_lock` 을 잡지 않는다. `sentence_segmentation.py:23·31` 의 계약은 "Kiwi 인스턴스는 한 번에 한 호출만 쓴다, 호출자는 kiwi_lock 을 잡고 써야 한다"이고 다른 두 호출자(adaptive_segmentation.py:117, question_generation.py:188)는 잡는다.
- 실제 경로: Worker 스레드가 목차 LABEL(analysis_anchor.py:505) 또는 전체 요약(summary_generation.py:183)의 `tidy` 를 도는 동안, API 스레드에서 '자막 자동 정리' 미리보기(video_routes.py:111 → subtitle_reflow_preview.py:56 → `readable_regroup` → adaptive_segmentation.py:117)가 잠금을 잡고 같은 Kiwi 를 쓴다. 두 호출이 겹친다. kiwipiepy 가 실제로 깨지는지는 확인하지 않았다(프로젝트 자체 규칙 위반까지만 확인).
- 고칠 방법: `from .sentence_segmentation import kiwi_analyzer, kiwi_lock` 후 45-64줄(`tokenize` 부터 `kiwi.join` 까지)을 `with kiwi_lock:` 안에 둔다.
- 위험도: 낮음(test_summary_style 이 덮는다)
- 동작 변경 가능성: 없음(동시 호출 때 직렬화될 뿐)
- 확인: `kiwi_lock|kiwi_analyzer\(\)` backend/app 검색 → 사용처 3곳 중 summary_style.py:45 만 잠금 없음
- 판정: 고칠 목록

#### C2-011
- 분류: 2 중복 코드 (지문에 닿음)
- 위치: summary_generation.py:43, 73 (같은 값: analysis_model.py:58 `SUMMARY_SAMPLING`, question_generation.py:56 `SAMPLING`)
- 현재: `summary_generation.SAMPLING` 은 지문(73줄)에만 들어가고, 실제 요약 요청은 `analysis_model.generate_summary`(354-357)가 `SUMMARY_SAMPLING` 을 쓴다. 값이 같은 사전이 두 곳에 따로 있어 한쪽만 바꾸면 "요청은 바뀌었는데 지문은 그대로"가 된다.
- 고칠 방법: summary_generation.py:43 을 `from .analysis_model import SUMMARY_SAMPLING as SAMPLING` 으로 바꾼다(이름 `SAMPLING` 은 tests/run_summary_cpu.py:38 이 import 하므로 유지). 문제 쪽 `SAMPLING` 은 값은 같지만 역할이 달라(요청과 지문에 모두 쓰임, finetuning/scripts/prepare_data.py:22-23 이 import) 그대로 둔다.
- 위험도: 높음(지문). 단 `compact_json`(json_text.py:18-19)은 키 정렬 없이 삽입 순서대로 쓰고 두 사전의 키 순서·값이 같아 해시는 같다
- 동작 변경 가능성: 없음(바꾸기 전후 `fingerprint(model)` 값이 같은지 한 번 대조해 확인할 것)
- 확인: `SAMPLING` 검색 → summary_generation.py:43·73, analysis_model.py:58·356, question_generation.py:56·121·315, tests/run_summary_cpu.py:38, finetuning/scripts/prepare_data.py:23
- 판정: 고칠 목록

#### C2-012
- 분류: 5 읽기 어려운 코드
- 위치: question_generation.py:270-408 (`generate`, 139줄), 358-379, 259-261
- 현재: 한 함수에 클로저 6개(`notify`·`measure`·`ask`·`ask_verify`·`reviewed` + 본문 루프)와 `for 목차 → else → for attempt → if attempt == 2 → if …` 5단 중첩이 있다. 시도 번호가 숫자로 흩어져 있다: `range(3 if adapter else 2)`(358), `attempt == 2`(359, 374), `attempt < 2`(364), `attempt == 0`(378). 260줄은 조건 9개가 한 줄(약 190자)이다.
- 고칠 방법: (1) 목차 하나를 처리하는 `chapter_questions(prompt, lines, seed, ask, reviewed, adapter, review)` → `(items, code)` 로 342-390 의 안쪽을 뺀다. (2) 모델 호출 묶음은 analysis_anchor.py:403 `_Caller` 처럼 작은 클래스 하나(`ask`·`ask_verify`·`measure`)로. (3) `ADAPTER_ATTEMPTS = 2`, `FALLBACK_ATTEMPT = 2` 같은 이름 상수. (4) 259-261 은 조건마다 줄을 나눈다.
- 위험도: 중간(test_questions.py 가 재시도·대체·부정형 제외 흐름을 호출 횟수까지 고정한다: 292·315·322줄 등)
- 동작 변경 가능성: 없음(시드 문자열 `f"{snapshot_hash}:{chapter_id}:{attempt}"`·`seed=spec.seed + attempt`·체크포인트 키 유지가 조건)
- 확인: `question_generation` 을 저장소에서 검색 → 외부가 이름으로 쓰는 것: tests/test_questions.py:30(`SCHEMA, generate, rule_reasons, shuffle_choices, solve_reason`), :300(`NEGATIVE`), :410-411(`to_aihub` patch), finetuning/scripts/prepare_data.py:22-23(`BANNED, CHOICES, INSTRUCTION, LEVELS, MIN_CHOICES, PIPELINE, SAMPLING, SCHEMA, SYSTEM_PROMPT, chapter_lines, strip_number`), realtest.py:24(`chapter_lines, generate`). 이 이름들은 유지
- 판정: 고칠 목록

#### C2-013
- 분류: 2 중복 코드 (파일 안 반복)
- 위치: question_generation.py:146·216·229 (근거 줄 자르기 `lines[item['evidence_start'] - 1:item['evidence_end']]`), 208·213 (정답 보기 글 `item['choices'][item['answer'] - 1]` 3회), 360·372·376 (`any(사유묶음 & set(found) for found in …)`), 179·203 (`' '.join([item['question'], *item['choices']])`)
- 현재: 같은 식이 2~3번씩 반복된다. 1부터 세는 번호를 0부터로 바꾸는 `- 1` 이 여러 곳에 흩어져 있다.
- 고칠 방법: 모듈 함수 `evidence_rows(item, lines)`, `answer_text(item)`, `has_reason(reasons, wanted)`, `item_text(item)` 로 모은다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 새 이름과 겹치는 기존 이름 없음(`def evidence_rows|def has_reason|def item_text` backend 검색 0건. `answer_text` 는 tests/test_questions.py:65 에 테스트 지역 함수로만 있다)
- 판정: 고칠 목록

#### C2-014
- 분류: 5 읽기 어려운 코드 (매직 값) / 6 구조
- 위치: question_generation.py:309-317 (특히 314-315)
- 현재: 문제 어댑터를 켜는 요청 조각 `dict(lora=[dict(id=0, scale=1.0)])` 을 문제 모듈이 직접 만들어 `sampling` 사전에 섞어 넣는다. 끄는 쪽 `[{'id': 0, 'scale': 0.0}]` 은 analysis_model.py:377 에 있다. 어댑터 id 0 과 llama-server 요청 형식을 두 모듈이 따로 안다. `lora` 는 샘플링 값이 아닌데 `sampling` 인자로 실려 간다.
- 고칠 방법: analysis_model 에 `QUESTION_LORA_ID = 0` 과 `lora_field(scale)`(또는 상수 `LORA_ON`/`LORA_OFF`)를 두고 양쪽이 쓴다. 전달 경로(`sampling` 에 실어 `_completion_body` 가 `setdefault`)는 test_analysis_model.py:239-246 이 고정하므로 그대로 둔다.
- 위험도: 중간(C1 파일과 겹침. 요청 본문이 한 글자도 달라지면 안 된다)
- 동작 변경 가능성: 없음(`lora` 는 지문 `SAMPLING` 에 들어가지 않는다: 121-124줄)
- 확인: `lora` 검색 → analysis_model.py:84-145·274-275·373-377, question_generation.py:291·314, tests/test_analysis_model.py:225-249, tests/test_questions.py:290·313·320(모델 대역에 `question_lora` 속성만 세움)
- 판정: 고칠 목록

#### C2-016
- 분류: 2 중복 코드 (파일 사이)
- 위치: summary_generation.py:129-134 ↔ question_generation.py:293-298 (`notify` 클로저, 글자까지 같음), summary_generation.py:142 ↔ question_generation.py:303 ↔ analysis_anchor.py:409 (`cap = spec.context_tokens - spec.max_output_tokens - spec.safety_tokens`), summary_generation.py:141·144-145 ↔ question_generation.py:304·306-307 ↔ analysis_anchor.py:414-415 (`prompt_tokens` 가 없으면 `token_count(text) + 256`), summary_generation.py:124-126·186 ↔ question_generation.py:282 (지문·자막 해시·목차 해시 3종 묶음)
- 현재: 생성 함수 둘(목차 `_Caller` 까지 셋)이 같은 준비 코드를 따로 갖고 있다. `256` 은 이름도 근거 주석도 없는 값이 세 곳에 있다(대역 모델용 시스템 프롬프트 여유분으로 보인다).
- 고칠 방법: `analysis_model.py`(또는 `analysis_model_spec.py`)에 `prompt_cap(spec)` 과 `STUB_PROMPT_ALLOWANCE = 256`, `summary_context.py` 에 `stage_notifier(check, phase, progress, chapter_count)` 와 `input_binding(token, source, chapters)` 를 둔다. 각 모듈의 `measure` 는 시스템 프롬프트가 달라 남긴다.
- 위험도: 중간(C1 의 analysis_anchor 와 겹친다. 대역 모델 테스트가 `+256` 경로에 의존: test_summary.py, test_questions.py, test_whitebox_core_summary.py:47)
- 동작 변경 가능성: 없음(체크포인트 키 `fingerprint`·`snapshot_hash`·`chapter_hash` 이름 유지가 조건)
- 확인: `context_tokens - |token_count\(.*\) \+ 256` backend/app 검색 → 위 세 파일 6곳
- 판정: 고칠 목록

#### C2-017
- 분류: 2 중복 코드 (파일 사이)
- 위치: question_generation.py:127-132 (`aihub_clock`)
- 현재: 정수 ms → `'HH:MM:SS.mmm'`. analysis_exports.py:22-27 `clock(ms)` 과 출력이 같다(차이는 `int(ms)` 한 번).
- 고칠 방법: `from .analysis_exports import clock` 으로 바꾸고 150줄 두 호출을 `clock(...)` 으로. analysis_exports 는 맨 위에서 표준 라이브러리만 import 하므로(10-15줄) 순환이 없다. 근거 줄의 `start_ms`·`end_ms` 는 검증된 정수라 `int()` 는 필요 없다.
- 위험도: 낮음(test_questions 가 `audio_start_time` 값을 고정)
- 동작 변경 가능성: 없음
- 확인: `aihub_clock` 저장소 검색 → question_generation.py:127·150 뿐(테스트·스크립트 참조 0건)
- 판정: 고칠 목록

#### C2-018
- 분류: 5 읽기 어려운 코드
- 위치: summary_generation.py:109-194 (`generate`), 153-182, 82-84
- 현재: 2단계 요약(159-182)이 else 안에 while 속 while 로 들어 있고 `INSTRUCTION.format(cascade=cascade(…), duration=duration)` 이 139·162·164-165·172-173 에 네 번 나온다. `hhmmss`(82-84)는 설명이 없고 변수 이름이 `t` 다(4.3 축약 이름).
- 고칠 방법: 지역 함수 `chapter_prompt(group, first)` 하나로 네 곳을 줄이고, 묶음 나누기(159-168)를 `split_groups(chapters, fits)` 모듈 함수로 뺀다. `hhmmss` 에 한 줄 docstring 과 `seconds` 이름.
- 위험도: 낮음~중간(test_summary.py:113-114 가 2단계 경로와 `mode`, test_whitebox_core_summary.py:47 이 SUMMARY_INPUT_TOO_LONG 을 덮는다)
- 동작 변경 가능성: 없음(프롬프트 글자·호출 순서·진단 키 유지)
- 확인: `reference_cascade_two_stage` 검색 → summary_generation.py:188, tests/test_summary.py:114, docs/ENGINEERING.md:586
- 판정: 고칠 목록

#### C2-021
- 분류: 5 읽기 어려운 코드 (낡거나 틀린 주석)
- 위치와 내용:
  - summary_service.py:27 "storage_failed … 복구 경로가 있다"를 목차와의 차이로 적었지만 지금은 목차에도 있다(analysis_service.py:354-365). 30-34 의존 목록에 `derived_runs`·`states`·`stage_times`·`history` 가 없다. 95 `KIND` 설명의 "단계 시간"은 `STAGE`(97) 몫이다.
  - derived_runs.py:2-8·66 "두 서비스"라고만 한다. `Questions`(question_service.py:28, `Summaries` 경유)도 같은 뼈대를 쓰고 `RUN_TABLE` 예시에 `question_runs` 가 없다. 18 의존에 `BUSY_JOB_STATES` 누락.
  - summary_generation.py:38-40 "지문에 들어가는 고정 문자열" 묶음 아래에 `MERGE_INSTRUCTION`(53-60)이 있지만 지문(73-74)에는 들어가지 않는다.
  - summary_style.py:87 "길이는 응답 스키마의 maxLength 가 막는다": 구간 요약 스키마(analysis_anchor.py:384)에만 맞고 전체 요약 스키마(summary_generation.py:61-64)에는 maxLength 가 없다.
  - question_generation.py:2 "5지선다"(v5 부터 보기 2~5개), 12 "유형(correct…, incorrect…)"(v6 부터 correct 만), 225 "불리언 5개"(보기 수만큼).
  - summary_context.py:2-7·69 요약만 호출자로 적었다. question_generation.py:52, finetuning/scripts/prepare_data.py:24·realtest.py:26 도 `prepare_chapters` 를 쓴다.
- 고칠 방법: 주석만 현재 코드에 맞춘다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(`MERGE_INSTRUCTION` 을 지문에 넣는 것은 동작 변경이라 하지 않는다. ENGINEERING 1076줄 보류 결정)
- 확인: 각 줄을 위 코드 위치와 대조
- 판정: 고칠 목록


### 묶음 D: 프런트 핵심 JS와 HTML

#### D-001
- 분류: 4 문제를 일으킬 수 있는 코드 (4.3 기준 위반: `innerHTML`)
- 위치: bangul-subtitle-windows/frontend/app.js:269-271
- 현재: 작업 기록 선택칸의 '편집' 항목 아이콘을 `edit.innerHTML = '<svg aria-hidden="true"><use href="#i-pencil"/></svg>'`로 만든다. 문자열이 고정이라 주입 위험은 없지만 4.3("DOM은 `node()`/`textContent`로만")을 어기는 유일한 곳이다.
- 고칠 방법: `segment-editor.js:194-198`이 이미 `createElementNS`로 같은 모양(`svg[aria-hidden] > use[href]`)을 만든다. app.js의 `node()` 옆에 `icon(href)` 헬퍼 하나를 두고 두 곳이 함께 쓴다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(만들어지는 DOM이 같다)
- 확인: `innerHTML|insertAdjacentHTML|outerHTML|document\.write` 를 `frontend/*.js`에서 검색 → app.js:270 한 건(vendor 제외). `createElementNS` → segment-editor.js:194,196
- 판정: 고칠 목록

#### D-002
- 분류: 4 문제를 일으킬 수 있는 코드 (null 검사 누락)
- 위치: bangul-subtitle-windows/frontend/upload.js:211-221, 124
- 현재: 끌어다 놓기 처리(`ondrop`)는 `state.busy`와 묶음 상태만 보고 `droppedFiles()`를 부른다. `droppedFiles`의 `walk`는 124줄에서 `state.config.max_files`를 읽는다.
- 지금 일어나는 경로: 서버에 닿지 못해 `init()`이 실패하면 `state.config`가 null이다. 이때 묶음이 없으므로 `controlState`의 `draft`가 참이라 `#drop-zone`은 잠기지 않는다. 파일을 끌어다 놓으면 124줄에서 TypeError가 나고 220줄이 영어 문구(`Cannot read properties of null (reading 'max_files')`)를 알림으로 띄운다. 파일 선택 경로는 `uploadFiles` 28줄이 `!state.config`로 조용히 막는다(ENGINEERING 8.6 단계 4).
- 고칠 방법: 215줄의 조건에 `!state.config`를 더한다(28줄과 같은 조건이 되므로 한 함수 `canUpload()`로 묶어도 된다).
- 위험도: 낮음
- 동작 변경 가능성: 있음(설정 없는 화면에서 끌어다 놓으면 영어 오류 알림 대신 아무 일도 없다. 파일 선택 경로와 같아진다)
- 확인: `state\.config\.max_files` → upload.js:29(검사 뒤), 124(검사 없음). `whitebox-frontend.spec.cjs:643-703`이 `droppedFiles`를 직접 부르지만 config가 있는 상태다
- 판정: 고칠 목록

#### D-003
- 분류: 4 문제를 일으킬 수 있는 코드
- 위치: bangul-subtitle-windows/frontend/app.js:419-443 (435줄)
- 현재: `openBatch(id)`는 `try` 안에서 `GET /api/batches/{id}`가 성공한 뒤에만 `#batch-select` 값을 연 작업에 맞춘다(435줄).
- 지금 일어나는 경로: 다른 창에서 휴지통으로 보낸 작업이 이 창의 목록에는 남아 있다(목록은 이 창의 동작 때만 새로 받는다). 그 항목을 고르면 421줄이 404/410으로 실패하고 `finally`만 돈다. 화면은 새 작업(빈 화면)인데 선택칸은 없는 작업을 가리킨 채 남는다.
- 고칠 방법: 435줄을 `finally`로 옮긴다(`state.batch`가 null이면 '새 작업'이 선택된다).
- 위험도: 낮음
- 동작 변경 가능성: 있음(실패했을 때 선택칸이 '새 작업'으로 돌아간다)
- 확인: `openBatch` 호출처 → app.js:312,347,506,528,530, generation-controls.js:501, history.js, `tests/integration_real.cjs:313`. 실패 뒤 선택칸 값을 읽는 테스트는 찾지 못했다
- 판정: 고칠 목록

#### D-004
- 분류: 4 문제를 일으킬 수 있는 코드 (타이머 정리)
- 위치: bangul-subtitle-windows/frontend/app.js:303, 317-330, 407; generation-controls.js:494; server-control.js:72-73
- 현재: 실시간 연결을 닫는 곳이 네 군데인데 `server-control.js`만 `state.source = null`까지 한다. `connectEvents`의 `quietPoll`(1초 주기)은 `state.source !== source`일 때만 스스로 멈춘다.
- 지금 일어나는 경로: '새 작업' 버튼이나 작업 초기화 완료로 `openBatch('')`가 돌면 연결은 닫히지만 `state.source`는 닫힌 객체 그대로다. `quietPoll`은 318줄 조건에 걸리지 않고 319줄(`CLOSED`)에서 매초 빠져나가기만 하며, 다른 작업을 열 때까지 남는다(한 번에 최대 1개, 요청은 보내지 않는다).
- 고칠 방법: app.js에 `closeEvents()`(닫고 `state.source = null`)를 두고 네 곳이 부른다. 그러면 타이머가 다음 틱에 스스로 멈춘다. 330줄의 `1000`은 이름 붙은 상수로 둔다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(화면에 보이는 것은 같다)
- 확인: `state\.source` 를 `tests/*.cjs`에서 검색 → 테스트는 `state.source?.close()`·`state.source.onmessage(...)`만 쓰고(예: whitebox-frontend.spec.cjs:1078, 2101, 5141), 닫은 뒤 객체가 남아 있기를 기대하는 곳은 없다. `web_design.spec.cjs:367-368`은 스스로 null을 넣는다
- 판정: 고칠 목록

#### D-005
- 분류: 3 CSS로 충분한데 JS로 처리한 것 (정확히는 필요 없는 우회)
- 위치: bangul-subtitle-windows/frontend/generation-controls.js:549-567, 585-586
- 현재: 모델 도움말 카드(`#model-help`)의 위치를 옮기려고 nonce가 붙은 `<style>`을 새로 만들어 `<head>`에 붙이고, 그 시트 첫 규칙의 `left`·`top`을 고친다. 주석은 CSP 때문이라고 설명한다.
- 고칠 방법: CSP(`main.py:68` `style-src 'self' 'nonce-…'`)가 막는 것은 마크업의 style 속성이고, 스크립트의 CSSOM 대입은 막지 않는다. 같은 파일 59줄(`slider.style.setProperty('--stage-ratio', …)`)과 `video-review.js:367`, `subtitle-input-size.js:22-23`, `korean-review.js:109-112`가 이미 그렇게 쓴다. `tooltip.style.setProperty('--tip-left', …)`·`'--tip-top'` 두 줄로 바꾸고, 받는 쪽은 `workspace-controls.css:76`의 `.model-tooltip` 규칙에 `left: var(--tip-left, 12px); top: var(--tip-top, 12px);`를 더한다. `<style>` 생성 5줄과 "시트를 얻지 못하면 중단" 분기(567줄), 주석 553-555줄이 사라진다.
- 남기는 것: 보이기/숨기기(`mouseenter`·`focus`·`mouseleave`·`blur`, 595-600줄)와 위치 계산(578-584줄)은 JS로 둔다. 카드는 스크롤 상자에 잘리지 않게 `<body>` 끝에 따로 있어(index.html:186) `#model-hint`의 형제·자손이 아니므로 `:has()` 없이는 CSS 선택자가 닿지 않고, Chrome 94에는 anchor positioning이 없다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(같은 좌표, 같은 `.is-visible` 클래스)
- 확인: `\.style\.|\.nonce|wave-style-nonce` 를 `frontend/*.js`에서 검색 → 위 목록. 테스트는 `#model-help`의 `is-visible` 클래스와 `getBoundingClientRect()`만 본다(`whitebox-frontend.spec.cjs:499-529`, `web_design.spec.cjs:310-313`). `tests/test_waveforms.py:365`는 meta 태그의 nonce만 읽는다(파형용이라 남는다)
- 한계: Chrome 94 실기는 확인하지 못했다. 다만 같은 방식이 이미 다른 네 파일에서 쓰이고 있다
- 판정: 고칠 목록

#### D-006
- 분류: 3 CSS로 충분한데 JS로 처리한 것
- 위치: bangul-subtitle-windows/frontend/transcript.js:32; queue-view.js:76
- 현재: (1) 자막 줄 앞 공백을 감싼 span마다 `space.hidden = true`를 넣는다. (2) 영상 목록 행의 상대 경로 `small`을 `hidden`으로 켜고 끈다(바로 윗줄에서 글자를 빈 문자열로도 만든다).
- 고칠 방법: (1) `video-review.css:41`에 이미 `#subtitle-body .review-leading-space { display: none; }`가 있어 `hidden` 대입은 중복이다. `reviewCaptionText`는 `#subtitle-body` 안(`transcript.js:195`)에서만 쓰이므로 32줄을 지운다. (2) `workspace-controls.css:97`(`.queue-row .queue-name small`) 옆에 `.queue-row .queue-name small:empty { display: none; }`를 더하고 76줄을 지운다(`:empty`는 Chrome 94에서 된다).
- 위험도: 낮음
- 동작 변경 가능성: 없음(보이는 모양 같음). 단 테스트 한 줄을 함께 고쳐야 한다
- 확인: `review-leading-space` 를 tests에서 검색 → `whitebox-frontend.spec.cjs:1454`가 `.review-leading-space[hidden]` 개수(2)를 센다(선택자를 `.review-leading-space`로 바꿔야 한다). `small.*hidden` → 관련 검사 없음. `reviewCaptionText` → transcript.js:26,195뿐
- 판정: 고칠 목록

#### D-007
- 분류: 1 안 쓰는 코드
- 위치: bangul-subtitle-windows/frontend/progress-status.js:88
- 현재: `stage.dataset.active = 'false'`를 매번 적는다. `'true'`를 적는 코드는 없다.
- 고칠 방법: 88줄을 지운다. 이 값만 고르는 CSS 규칙 `progress-status.css:5`, `workspace-controls.css:107`, `workspace-controls.css:173`(`.processing-stage[data-active=true]`)도 함께 지운다(묶음 F).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `dataset\.active|data-active` 를 `frontend/*.js`에서 검색 → progress-status.js:88뿐(history.js:71,228은 `#history-dialog`의 다른 값). tests에서 검색 → 0건
- 판정: 고칠 목록

#### D-008
- 분류: 1 안 쓰는 코드
- 위치: bangul-subtitle-windows/frontend/generation-controls.js:63, 519
- 현재: (1) 63줄의 `typeof renderProgress === 'function'` 검사. `renderProgress`는 먼저 로드되는 `queue-view.js:90`의 전역이고 `setOutputStage`는 실행 시점에만 불리므로 늘 참이다. (2) 519줄의 `updateIntervalHelp()`. 바로 다음 줄 `updateControls()`가 314줄에서 같은 함수를 다시 부른다.
- 고칠 방법: 63줄에서 `typeof` 조건을 빼고, 519줄을 지운다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `setOutputStage` 호출처 → app.js:426,432, generation-controls.js:112,146,153,159,173, `stage-slider-geometry.spec.cjs:127,199`, `whitebox-frontend.spec.cjs:1117,1119`(모두 페이지가 다 로드된 뒤). `updateIntervalHelp` → generation-controls.js:227,238,314,519
- 판정: 고칠 목록

#### D-009
- 분류: 5 읽기 어려운 코드
- 위치: bangul-subtitle-windows/frontend/progress-status.js:68-156 (특히 78, 85, 109, 113, 120, 149, 154)
- 현재: `render()` 하나가 89줄이고, 현재 영상 고르기(78줄, 한 줄 약 400자), 경과 문구(85줄, 7단 중첩 삼항), 숨길 단계(113줄, 4단), 단계 상태(120줄, 7단), 오류 문구(149줄)를 한 식씩으로 쓴다. 4.3의 "3단 이상 중첩 삼항 금지"를 다섯 곳에서 어긴다. 154줄은 `if` 블록과 중괄호 없는 `else`가 섞여 있다.
- 고칠 방법: 같은 IIFE 안에서 순수 함수로 나눈다: `pickCurrent(batch, selectedId)`, `elapsedText(batch, current, …)`, `stageStatus(i, …)`, `errorText(batch, current)`. 삼항은 먼저 맞는 조건에서 `return`하는 `if` 줄로 푼다. 문구·`data-*` 값·판단 순서는 그대로 둔다. 95줄 `if (el('workflow-stages'))`는 요소가 index.html:112에 늘 있으므로 뺄 수 있다.
- 위험도: 중간(조건 순서가 곧 동작이다)
- 동작 변경 가능성: 없음(문구는 계약이므로 바꾸지 않는다)
- 확인: 이 함수의 출력은 `whitebox-frontend.spec.cjs:4539-4840`(단계 시간·오류 띠 문구), `light-sidebar.spec.cjs:191-330`이 고정한다
- 판정: 고칠 목록

#### D-010
- 분류: 5 읽기 어려운 코드
- 위치: bangul-subtitle-windows/frontend/generation-controls.js:274-286, 316-322, 373-392
- 현재: 시작 버튼의 `disabled`와 안내 문구(`#start-reason`)를 `updateControls`가 한 번 정하고(320-321줄), 바로 뒤 `updateGenerationControls`가 일시중지·초기화 상태에서 다시 덮어쓴다(385-389줄, 한 줄 `if` 다섯 개). 최종 값을 알려면 세 함수를 차례로 읽어야 한다.
- 고칠 방법: 상태별 문구 세 개(387-389줄)를 `startReason`의 앞쪽 분기로 옮기고, 시작 버튼 사용 가능 여부를 `controlState`처럼 한 식으로 계산해 DOM에는 한 번만 쓴다. `updateGenerationControls`에는 `#generation-control` 버튼 일만 남는다.
- 위험도: 중간
- 동작 변경 가능성: 없음(문구·조건 그대로). 참고: `resetting` 상태에서는 지금도 278줄의 "처리 중입니다. 새 작업을 만들어…" 문구가 그대로 보인다. 바꾸지 않는다
- 확인: `generation-state.spec.cjs:168-226`, `whitebox-frontend.spec.cjs:1278-1348`이 버튼 상태·문구를 검사한다. `tests/test_frontend_values.cjs:45`는 `controlState`·`intervalLabel`만 잘라 실행한다(함수 이름과 "본문에 문자열·주석 중괄호 금지" 규칙 유지)
- 판정: 고칠 목록

#### D-011
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/frontend/queue-view.js:100-121; generation-controls.js:90-114, 400-423, 433-456, 475-511; transcript.js:253-288; upload.js:42-106
- 현재: (1) "이미 요청 중이면 무시 → `state.busy = true; updateControls()` → `try` → `catch`에서 `toast(error.message, true)` → `finally`에서 `state.busy = false; updateControls()`" 뼈대가 일곱 함수에 복사돼 있다. (2) "서버가 `CHECKPOINT_RESTART_REQUIRED`로 답하면 `confirm` 뒤 `allow_from_beginning: true`로 다시 보낸다"가 `queue-view.js:105-111`과 `generation-controls.js:437-443`에 같은 모양으로 있다(확인 문구만 다르다).
- 고칠 방법: (2)는 app.js에 `postAllowingRestart(path, question)` 하나로 합친다. (1)은 `runBusy(task)`를 두되 뼈대가 그대로인 `retryJob`·`start`·`restartGeneration`에만 쓴다. `controlGeneration`(500줄에서 도중에 busy를 푼다), `commitOutputStage`(`finally`에서 슬라이더를 되돌린다), `uploadFiles`·`save`(앞뒤에 다른 정리가 있다)는 억지로 맞추지 않는다. 줄어드는 양은 약 25줄이다.
- 위험도: 중간
- 동작 변경 가능성: 없음
- 확인: 테스트가 `retryJob`·`restartGeneration`·`controlGeneration`을 직접 부르고(`whitebox-frontend.spec.cjs:1189-1191, 1374, 1399`) 전역 `api`·`confirm`을 바꿔 끼운다. 헬퍼는 호출할 때마다 전역 `api`·`confirm`을 불러야 한다. 묶음 E `history.js:173`에도 같은 뼈대가 있다
- 판정: 고칠 목록

#### D-012
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/frontend/app.js:240-243, 531-538; generation-controls.js:325, 496-499; transcript.js:439-442; downloads.js:52-57, 66-71
- 현재: (1) 초안 비우기 네 줄(`SegmentEditor?.cancel()`, `editing = false`, `overviewDraft = null`, `draft.clear()`)이 `discard`와 `controlGeneration`에 똑같이 있고, 취소 버튼(transcript.js:439-442)은 초안을 저장본으로 되돌리는 것만 다르다. (2) 선택 영상의 순번 `state.batch.jobs.findIndex(job => job.id === state.selected)`가 세 곳에 있고 이전·다음 버튼 핸들러는 방향만 다르다. (3) 임시 `<a>`를 붙여 누르고 지우는 다섯 줄이 `download`와 `triggerDownload`에 따로 있다.
- 고칠 방법: (1) app.js에 `clearDraft()`를 두고 두 곳이 부른다. (2) `selectedJob()` 옆에 `selectedIndex()`를 두고, 이전·다음은 `stepJob(-1)`·`stepJob(1)` 하나로 한다. (3) `saveLink(href, name)` 하나로 합치고 `triggerDownload`는 이름 없이 부른다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `triggerDownload` → analysis.js·batch-download.js·downloads.js:137과 테스트. `#previous`·`#next`는 `whitebox-navigation.spec.cjs`가 눌러 검사한다
- 판정: 고칠 목록

#### D-013
- 분류: 5 읽기 어려운 코드 (4.3 서식 위반과 낡은 주석)
- 위치: bangul-subtitle-windows/frontend/app.js:15-17, 141, 316, 318, 330, 345, 360; live-typing.js:44-45, 169; transcript.js:393
- 현재:
  - app.js:316, 360 한 `let`/`const`에 변수 두 개(쉼표 연결)
  - app.js:318 `return clearInterval(quietPoll)`, 345 `return source.onerror()`: 값이 필요 없는 `return 호출` 한 줄
  - app.js:330 매직 넘버 `1000`(82-85줄에 다른 주기는 상수로 있다)
  - app.js:141 이유 주석 없는 빈 `catch {}`(JSON이 아닌 오류 본문을 넘기려는 것)
  - app.js:15-17 로드 순서 주석에 `live-typing.js`(app.js 앞)와 `find-replace.js`(transcript.js 뒤)가 빠져 있다(index.html:33, 39)
  - live-typing.js:169 `{ stickToBottom(); schedule(); }` 세미콜론 연결, 44-45 `Object.assign` 한 줄에 필드 7개
  - transcript.js:393 `$('diff-prev').disabled = $('diff-next').disabled = …` 연쇄 대입(묶음 E `segment-editor.js:686`도 같다)
- 고칠 방법: 한 줄 한 동작으로 푼다. 330줄은 `SSE_QUIET_CHECK_MS`. 주석은 index.html 순서에 맞춘다.
- 주의: `live-typing.js:18-22` `typingRate`의 숫자(1.2, 0.5, 4)는 상수로 빼지 않는다. `tests/test_frontend_values.cjs:74`가 이 함수 선언만 잘라 Node에서 실행하므로 함수 밖 이름을 쓰면 테스트가 깨진다
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 위 줄을 직접 읽었다. `function typingRate(` 추출은 `tests/test_frontend_values.cjs:29-43, 74`
- 판정: 고칠 목록

#### D-014
- 분류: 5 읽기 어려운 코드
- 위치: bangul-subtitle-windows/frontend/upload.js:26-107 (50-72)
- 현재: `uploadFiles`가 82줄이고, 그 안에 XHR을 Promise로 감싼 `send`(23줄)가 중첩 함수로 들어 있다(콜백 3단).
- 고칠 방법: `send`를 최상위 `postUpload(form, onProgress)`로 꺼낸다(진행 막대 갱신은 `onProgress(loaded, total)` 콜백). `uploadFiles`에는 검사 → 전송(403이면 한 번 재시도) → 결과 반영 순서만 남는다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `uploadFiles`는 테스트가 직접 부른다(`whitebox-frontend.spec.cjs:570, 703`). 이름과 인자 모양(`[{file, path}]`)을 유지한다
- 판정: 고칠 목록

#### D-015
- 분류: 5 읽기 어려운 코드 (닿지 않는 분기)
- 위치: bangul-subtitle-windows/frontend/theme.js:26-33
- 현재: `getItem`은 첫 줄에서 메모리에 값이 있으면 바로 돌려준다. 그런데 `catch` 안에서 같은 검사를 다시 한다. 그 자리에 오면 메모리에는 값이 없으므로 늘 `null`이다.
- 고칠 방법: `catch` 본문을 `return null;`로 줄인다. `memory`는 `Object.create(null)`이라 `Object.prototype.hasOwnProperty.call(memory, name)`은 `name in memory`로 써도 같다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `BangulStorage` 사용처 → app.js:424,429,504,508,510, downloads.js:104,135,147, batch-download.js. 지운 값은 `memory[name] = null`로 남아 첫 줄에서 `null`이 나간다(그대로 둔다)
- 판정: 고칠 목록


### 묶음 E: 프런트 화면 단위 JS

#### E-001
- 분류: 1 안 쓰는 코드 (밖에서 안 쓰는 공개 이름과 틀린 머리말)
- 위치: frontend/segment-editor.js:20, 699, 706 / frontend/find-replace.js:351 / frontend/quality-analysis.js:10, 124
- 현재: `window.SegmentEditor`가 `serialize`·`parse`를, `window.FindReplace`가 `show`·`close`를, `window.SubtitleQuality`가 `TYPES`를 내보내지만 파일 밖에서는 아무도 쓰지 않는다(파일 안에서는 모두 쓴다). 머리말도 틀렸다: segment-editor.js:20은 "parse - 브라우저 테스트가 직접 부름"이라 하지만 부르는 테스트가 없고, quality-analysis.js:10은 "suspicious 호출처는 analyze뿐"이라 하지만 `transcript.js:107`이 부른다.
- 고칠 방법: 반환 객체에서 `serialize`, `parse`(segment-editor.js:699, 706), `show`, `close`(find-replace.js:351), `TYPES`(quality-analysis.js:124)를 뺀다. 함수 자체는 남긴다. 머리말 두 줄을 사실에 맞게 고친다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `SegmentEditor\??\.(\w+)` → 밖에서 쓰는 이름은 active·dirty·structureChanged·payload·cancel·changed·attach·toolbar·refresh·accepted·compare·begin(프런트), merge·split·timeEdit·add·undo·payload(테스트)뿐. `\bserialize\b` → segment-editor.js 안에서만. `\bparse\(` → `JSON.parse`와 segment-editor.js 내부 호출뿐. `FindReplace` → `generation-controls.js:336`(sync), `transcript.js:131, 214`(refresh), `tests/test_find_replace.cjs:14`(matches·replaceAt·allowed). `\.TYPES` → 0건. `suspicious` → `transcript.js:107`, `tests/test_quality_garbled.cjs:10-16`.
- 판정: 고칠 목록

#### E-002
- 분류: 1 안 쓰는 코드 (없어진 '목록 파형'용 일반화가 남음)
- 위치: frontend/file-waveforms.js:15, 22, 28, 41-50, 84-85, 87, 185, 211, 219, 224, 253-257, 272, 291, 322, 355, 423-427, 488
- 현재: 파형 칸은 검토 영역 `#review-waveform` 하나뿐인데, 코드는 "영상마다 여러 칸"을 전제로 한다. `attach(host, fallback, label, job)`를 부르는 곳은 `showReview`(423줄) 하나이고 늘 `fallback=null, label=null`이다. 그래서 `view.label`·`view.fallback` 분기(84-85, 211, 322), 검토 칸이 아닐 때 분기(87줄 `else if`, 291줄 높이 `38`, 272줄·185줄·355줄의 `view.review` 검사), 동시 인스턴스 상한 `MAX_WAVE_INSTANCES`(22, 282), 칸 여러 개를 보는 `IntersectionObserver`(41-50), `item.views` 집합은 실제로 한 가지 경우만 탄다. 부작용도 있다: `attach`가 `pump()`를 부른 뒤에야 `view.review = true`가 붙어서(423-424), 일시중지된 영상의 첫 파형 요청은 다음 `sync()` 때까지 미뤄진다.
- 고칠 방법: `attach`를 공개 이름에서 빼고 `showReview` 전용으로 줄인다. `label`·`fallback` 인자와 그 분기를 지우고, 뷰를 만들 때 `review: true, video, status`를 함께 넣어 `view.review` 검사를 없앤다. 높이는 상수 `112` 하나. `views`/`item.views`/관찰자를 한 칸 기준으로 줄일지는 2단계로 나눠도 된다(1단계만으로 약 25줄).
- 위험도: 중간 (`tests/whitebox-frontend.spec.cjs:4886, 5219-5244`가 `FileWaveforms.sync`·`review`를 직접 부르고, `tests/integration_real.cjs:401`이 `.wave-hint` 글 '오디오 추출 중'을, `tests/web_design.spec.cjs:101`이 `.wave-canvas:not([hidden])`를 읽는다. `function tick(now)`는 `tests/test_waveform_timing.cjs`가 잘라 실행하므로 건드리지 않는다)
- 동작 변경 가능성: 있음(일시중지 영상의 파형이 한 박자 빨리 요청된다. 그 밖은 없음)
- 확인: `FileWaveforms\??\.(\w+)` → `queue-view.js:44`(sync), `video-review.js:340`(review), 테스트는 sync·review만. `\.attach\(` → `transcript.js`의 `KoreanReview.attach`·`SegmentEditor.attach`뿐. 목록에 파형이 없다는 근거: `tests/whitebox-frontend.spec.cjs:4838`이 처리 현황에 `.file-waveform`이 없음을 검사한다.
- 판정: 고칠 목록

#### E-005
- 분류: 2 중복 코드 (ENGINEERING 8.6 "다음 구조 작업 후보": json-view·result-table 통합)
- 위치: frontend/json-view.js:16-26, 29-51, 53-55 / frontend/result-table.js:18-30, 58-80, 82-84 / frontend/question-view.js:29-41, 135-162, 164-166 / frontend/analysis.js:67-78, 94-99, 477-487
- 현재: 세 파일의 뼈대가 같다. `active`·`shown`·`request` 세 변수, `setActive(on)`(버튼 `aria-pressed`, 칸 `hidden`, 다른 패널 닫기, `shown = ''`, `sync()`), `sync()`(영상 고르기 → 버튼 끄기 → 상태 키 비교 → 요청 번호 → '불러오는 중' → `api()` → 늦은 응답 버리기 → 오류 문구), `window.X = { sync, close }`. 다른 것은 요소 id, 주소의 `format`, 영상 조건(`subtitles_only` / `make_questions`), 그리는 함수, 문구뿐이다. JSON 보기와 문제 보기는 같은 주소(`format=km101`)를 따로 받는다. "곁 패널에는 하나만" 규칙도 네 곳에 흩어져 있다: 세 파일이 `$('overview').querySelector('.overview-close').click()`으로 남의 버튼을 눌러 닫고(json-view.js:21, result-table.js:24, question-view.js:34), 서로의 `close()`를 부르며(json-view.js:22-23, result-table.js:25-26, question-view.js:36-37, analysis.js:73-75, 96-98), 결과는 `MutationObserver`가 `hidden`을 지켜보고 `data-side`로 옮긴다(analysis.js:477-487).
- 고칠 방법: 공통 함수 하나(예: `sidePanel({toggle, panel, eligible, key, load, paint, messages})`)가 `{sync, close}`를 돌려주게 하고 세 파일은 설정과 그리기 함수만 남긴다. 전역 이름 `window.JsonView`·`ResultTable`·`QuestionView`와 `sync`/`close`, DOM id는 그대로 둔다. 배타 처리는 패널을 여는 쪽이 `closeOthers(이름)` 한 번만 부르게 하고, `AnalysisUI`에 `closeOverview`를 내보내 `.click()` 우회를 없앤다. `markSide`의 관찰자는 8.6 단계 4가 일부러 고른 방식이므로 그대로 둔다.
- 위험도: 중간 (`tests/whitebox-frontend.spec.cjs:866`이 `JsonView.sync`, `:2132`가 `QuestionView.sync`를 직접 부르고, `tests/whitebox-chapters.spec.cjs`·`integration_real.cjs`가 `#json-code` 등을 읽는다. 세 파일의 상태 키가 조금 다르다: 문제 보기만 `workflow_phase`를 넣는다. result-table.js:19, 29의 자막 스크롤 위치 복원은 표 전용이다)
- 동작 변경 가능성: 없음(문구·키 구성을 설정으로 그대로 넘길 때)
- 확인: `JsonView|ResultTable|QuestionView|json-toggle|table-toggle|question-toggle|data-side` 를 `tests/`에서 → 4개 파일 18건. 호출처: `transcript.js:206-208`, `app.js:387-389`.
- 판정: 고칠 목록

#### E-006
- 분류: 2 중복 코드 (ENGINEERING 8.6 "다음 구조 작업 후보": 목차·요약 폴링 공통화)
- 위치: frontend/analysis.js:32, 35-41, 106, 291-321, 328-348, 461-470 / frontend/whole-summary.js:22-31, 113-144, 147-162, 198-201
- 현재: 두 파일이 같은 폴링을 따로 갖고 있다(머리말도 "같은 순서·방식"이라 적는다). 같은 것: `POLL_MS = 2500`, 변수 `selected`·`revision`·`data`·`error`·요청 번호·`timer`·`loading`, `busy()`, `schedule()`(다시 물을 조건), `refresh()`(종료 중 건너뛰기 → 번호 → `api()` → 늦은 응답 버리기 → `paint()` → `schedule()`), `sync()`(영상·revision이 바뀌면 비우고 다시 받기), 페이지 이탈·서버 종료 때 멈추기. 다른 것: 주소(`/analysis`·`/summary`), 다시 물을 조건 한 줄(요약만 `skip_summary`·`resource.available === false`), `sync()`에서 함께 비우는 것(목차는 `pending`·목록·패널 닫기, 요약은 `selectionVersion`·`loading`).
- 고칠 방법: `statusPoller({path, shouldPoll, onReset, paint})`가 `{sync, refresh, data(), error(), selected(), revision(), set(value)}`를 돌려주게 하고 두 파일은 그리기와 생성·취소만 남긴다. `window.AnalysisUI.sync/refresh/rendered/beginEdit`, `window.WholeSummaryUI.sync/refresh/current`는 그대로 둔다. 문제 보기(question-view.js)는 폴링이 아니라 상태 키가 바뀔 때만 받으므로 여기에 넣지 않는다(E-005).
- 위험도: 중간 (`tests/whitebox-frontend.spec.cjs:2520, 2629, 2720-2723, 2946, 5061`이 `AnalysisUI.refresh`·`sync`를, `:854, 2787, 2970-2980`이 `WholeSummaryUI.sync`·`refresh`를 직접 부르고 전역 `api`를 바꿔 끼운다. 응답을 버리는 조건이 한 글자라도 달라지면 경쟁 검사가 깨진다)
- 동작 변경 가능성: 없음
- 확인: `POLL_MS` → analysis.js:32, 294 / whole-summary.js:22, 117 / batch-download.js:18, 250(간격·방식이 달라 대상 아님). 호출처: `generation-controls.js:102-103, 353`, `transcript.js:205, 266-267`, `analysis.js:266`.
- 판정: 고칠 목록

#### E-007
- 분류: 2 중복 코드
- 위치: frontend/analysis.js:461-470
- 현재: `pagehide`와 `server-shutdown`에 글자 하나 다르지 않은 처리기를 두 번 단다.
- 고칠 방법: whole-summary.js:198-201처럼 `for (const eventName of ['pagehide', 'server-shutdown'])` 한 번으로 묶는다. E-006을 하면 그 안으로 들어간다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `server-shutdown|pagehide` → analysis.js:461, 466 / whole-summary.js:198 / korean-review.js:402 / video-review.js:405 / file-waveforms.js:480.
- 판정: 고칠 목록

#### E-008
- 분류: 2 중복 코드 (이미 있는 `node()`를 다시 구현)
- 위치: frontend/question-view.js:44-49 / frontend/dictionary-learning.js:24, 56-58, 62-67, 74-86, 112-124 / frontend/korean-review.js:85-87, 93-95, 224-233 / frontend/history.js:82
- 현재: question-view.js의 `element(tag, className, text)`는 `app.js:161-166`의 `node(tag, className, text)`와 본문이 같다. dictionary-learning.js·korean-review.js·history.js도 app.js 뒤에 로드되는데 `document.createElement` + `className` + `textContent`를 줄마다 따로 쓴다(ENGINEERING 4.3: "DOM은 node()/textContent로만 만든다").
- 고칠 방법: question-view.js의 `element` 선언을 지우고 호출을 `node`로 바꾼다. 나머지 세 파일은 만들고 곧바로 클래스·글을 넣는 자리만 `node('div', 'learning-actions')`처럼 한 줄로 줄인다. korean-review.js:44-51의 안내 줄은 `id`·`role`을 따로 넣으므로 그대로 둬도 된다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 로드 순서 `index.html:34`(app.js) → `:47`(question-view) → `:49`(history) → `:52`(korean-review) → `:54`(dictionary-learning). `function node` → `app.js:161` 하나.
- 판정: 고칠 목록

#### E-009
- 분류: 2 중복 코드 (자막 행·초안 문구를 찾는 같은 식)
- 위치: (가) frontend/video-review.js:218 / analysis.js:168 / segment-editor.js:576 / find-replace.js:67, 그리고 하나만 찾는 segment-editor.js:271-272, analysis.js:383 (나) frontend/segment-editor.js:55 / find-replace.js:66 / korean-review.js:316 (다) frontend/video-review.js:191-197 / analysis.js:384-389 / find-replace.js:103
- 현재: (가) "구간 ID → 자막 행" 표 `new Map([...querySelectorAll('.segment')].map(row => [row.dataset.segment, row]))`가 네 번, 같은 일을 배열 `find`로 하는 것이 두 번 있다. (나) "지금 문구 = 초안이 있으면 초안, 없으면 저장본" `state.draft.get(segment.id) ?? segment.saved_text`가 세 번 있다(묶음 D의 `transcript.js:122`에도 있다). (다) 자막 행을 보이게 스크롤하는 방법이 세 가지다: 위에 붙이기(여백 8px 직접 계산), 위에 붙이기(여백 없이 직접 계산), `scrollIntoView({block: 'center'})`.
- 고칠 방법: (가) `transcript.js`(자막 행을 만드는 파일)에 전역 `segmentRows()`(Map)를 하나 두고 여섯 곳이 쓴다. video-review.js·segment-editor.js는 app.js보다 먼저 로드되지만 이 식들은 모두 함수 안이라 부를 때는 이미 정의돼 있다. (나) `app.js`의 `draftChanges()` 옆에 `draftText(segment)`를 두고 네 곳이 쓴다. find-replace.js는 단위 테스트가 DOM 없이 불러오지만 `text`는 함수 안에서만 불려 문제없다. (다) 위에 붙이는 두 곳만 `scrollRowToTop(row, margin = 0)` 하나로 합친다. 찾아 바꾸기의 가운데 정렬은 뜻이 달라 그대로 둔다.
- 위험도: 중간 (여러 파일에 걸친다. 검사는 화면 결과만 본다)
- 동작 변경 가능성: 없음
- 확인: `querySelectorAll\('\.segment'\)` → 위 여섯 줄. `state\.draft\.get\([^)]*\) \?\? ` → segment-editor.js:55, find-replace.js:66, korean-review.js:316, transcript.js:122.
- 판정: 고칠 목록

#### E-010
- 분류: 2 중복 코드 (ENGINEERING 8.6 "다음 구조 작업 후보": 상태 문자열 단일화)
- 위치: frontend/analysis.js:106, 217 / whole-summary.js:31, 81 / segment-editor.js:474 / file-waveforms.js:31, 136 / batch-download.js:19, 44, 195
- 현재: 상태 이름 목록이 파일마다 글자로 박혀 있다. `['queued', 'running']`(진행 중) 세 번, `['stopped', 'stop_requested']`(일시중지) 세 번, 일시중지·초기화 계열 목록은 `app.js:75`·`progress-status.js:22`의 `PAUSED_STATES`와 file-waveforms.js:31(여기에 'failed'를 더한 사본), ZIP 준비의 끝난 상태 목록은 batch-download.js:19와 195에 두 번(195줄은 19줄에서 'ready'만 뺀 것), "시작한 묶음" 목록은 batch-download.js:44. 일시중지 안내 문구도 analysis.js:217과 whole-summary.js:81에 거의 같은 글로 두 번 있다.
- 고칠 방법: 한 파일 안에서 끝나는 것부터 한다. batch-download.js는 `const FINISHED = [...]` 하나를 두고 19줄은 `[...FINISHED, 'ready']`, 195줄은 `FINISHED`를 쓴다. analysis.js·whole-summary.js의 `['stopped', 'stop_requested'].includes(state.batch?.state)`는 E-006의 공통 함수 안 `paused()` 하나로 모은다. 파일 사이 통합(`PAUSED_STATES` 사본 3개)은 로드 순서 문제라 E-021에 달려 있다.
- 위험도: 낮음(한 파일 안) / 중간(파일 사이)
- 동작 변경 가능성: 없음
- 확인: `'stale'|'unavailable'|'cancelled'|'stop_requested'|'interrupted'` 와 `\['queued', 'running'\]` 을 `frontend/*.js`에서 검색한 결과가 위 목록이다(묶음 D 쪽: generation-controls.js:259, 312, 379, 386-387, 461 / queue-view.js:17 / progress-status.js:22, 77, 85, 120, 149 / transcript.js:63, 92).
- 판정: 고칠 목록(한 파일 안) / 판단 필요(파일 사이: 8.6이 "전역 이름이 Playwright 검사에 묶여 있다"고 적은 대상이고 E-021이 먼저다)

#### E-012
- 분류: 2 중복 코드 (한 파일 안)
- 위치: frontend/segment-editor.js:228, 305-307 / 162, 169, 370 / 252-255, 450, 483, 494, 511, 521 / 263, 409 / 290
- 현재: (가) `describe`(228줄)가 `timecode(x).replace(',', '.')`를 직접 쓰는데 같은 파일에 그 일을 하는 `stamp()`(305-307)가 있다. (나) `String(n).padStart(3, '0')`으로 자막 번호를 만드는 식이 다섯 번 나온다. (다) "미리보기를 만든 뒤 초안이 바뀌었는가" 검사(`before = JSON.stringify(serialize())`, `token = revision`을 기억했다가 다시 비교)가 세 함수에 여섯 줄로 흩어져 있고 줄마다 조건 순서가 다르다. (라) `state.draft = new Map(rows().map(segment => [segment.id, segment.saved_text]))`가 두 번. (마) 290줄 `first.saved_text.endsWith(' ') || /\s$/.test(first.saved_text)`는 앞 조건이 뒤 조건에 포함된다.
- 고칠 방법: (가) 228줄을 `stamp()`로. (나) `const cueNumber = index => String(index + 1).padStart(3, '0')`. (다) `function draftSnapshot()`이 `() => 그대로인가`를 돌려주게 하고 세 함수가 쓴다(영상 ID·`active()` 검사는 함수마다 달라 각자 남긴다). (라) `resetDraft()` 하나. (마) `endsWith(' ') ||`를 지운다.
- 위험도: 낮음
- 동작 변경 가능성: 없음 (오류 문구는 글자 그대로 둔다)
- 확인: `replace\(',',\s*'\.'\)` → segment-editor.js:228, 306, transcript.js:134(묶음 D). `padStart\(3,\s*'0'\)` → segment-editor.js:162(두 번), 169, 370(두 번), transcript.js:189.
- 판정: 고칠 목록

#### E-014
- 분류: 3 CSS로 충분한데 JS로 처리한 것
- 위치: frontend/analysis.js:47-50
- 현재: 목차/요약 버튼에 `aria-expanded`를 적고, 같은 값으로 `overview-active` 클래스도 켜고 끈다. CSS에는 이미 `aria-expanded`로 고르는 규칙이 있고 그쪽이 이긴다: `workspace-shell.css:37` `.view-controls button[aria-expanded=true]`(특이도 0,2,1)가 `analysis.css:15` `.result-top .overview-active`(0,2,0)의 색·배경·테두리를 모두 덮는다. 라이트 테마 글자색도 `workspace-shell.css:216` 한 규칙에 두 선택자가 나란히 있다. 클래스가 실제로 주는 것은 초점 테두리(`analysis.css:14`)뿐이다.
- 고칠 방법: analysis.js:49줄을 지운다. `analysis.css:14`의 `.result-top .overview-active:focus-visible`을 `.result-top #overview-toggle[aria-expanded=true]:focus-visible`로 바꾸고, `analysis.css:15`와 `workspace-shell.css:216`의 `.overview-active` 선택자를 지운다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `overview-active` → analysis.js:49, analysis.css:14-15, workspace-shell.css:216 뿐(테스트 0건). `#overview-toggle`은 `index.html:123`에서 `.result-top` 안 `.view-controls`의 `button`이다.
- 판정: 고칠 목록

#### E-017
- 분류: 5 읽기 어려운 코드 (ENGINEERING 4.3 서식 위반이 가장 많은 파일)
- 위치: frontend/segment-editor.js:81, 148-174, 238-278, 284-301, 335-362, 365-377, 422-437, 447-504, 550-584, 607-629, 667-689
- 현재: "한 줄 한 동작" 기준과 거리가 멀다. 쉼표로 이은 선언(149, 157, 159, 252, 284, 286, 336, 338, 366, 368, 371, 381, 383, 424, 450, 511, 553, 560, 572, 608, 676), 한 줄에 겹친 `for`·`if`(164줄은 `for … if … for … if … compare()`가 한 줄), 템플릿 안 삼항이 겹친 문구(301, 370), 버튼 여섯 개를 한 줄에 만드는 427줄, 조건 여덟 개짜리 152줄. 긴 함수: `valid` 27줄(검사 다섯 가지), `preview` 41줄(적용 버튼 처리기 24줄 포함), `retryClip` 58줄, `refresh` 35줄(경고 갱신과 공백 행이 한 함수).
- 고칠 방법: 동작을 바꾸지 않고 줄만 나눈다. `valid`는 `checkRow`(152-154) / `findConflicts`(157-164) / 순서 검사로 나눈다. `preview`의 적용 처리기는 `applyPreview(items, before, token)`으로 뺀다. `refresh`는 `refreshWarnings`와 `refreshGaps`로 나눈다. 301·370줄의 문구는 변수에 먼저 담는다. 427줄은 `[['이전과 병합', 'merge', () => …], …]` 표를 돌린다. E-012를 먼저 하면 줄이 더 줄어든다.
- 위험도: 낮음 (`tests/compare-structure.spec.cjs`, `whitebox-editor.spec.cjs`, `whitebox-frontend.spec.cjs:3052, 3309, 3383`이 병합·분할·시간 수정·추가·취소·저장 본문을 덮는다)
- 동작 변경 가능성: 없음 (화면 문구는 글자 그대로)
- 확인: 줄 번호는 1-712를 읽으며 적었다.
- 판정: 고칠 목록

#### E-018
- 분류: 5 읽기 어려운 코드 (3단 이상 중첩 삼항, 순서에 기대는 덮어쓰기)
- 위치: frontend/analysis.js:198-268(특히 202, 215, 223-230, 265) / frontend/whole-summary.js:47-108(특히 78, 79-87, 104-105) / frontend/file-waveforms.js:134-137, 355, 371, 381-382 / frontend/batch-download.js:71-72, 75
- 현재: 4.3이 금지한 3단 이상 중첩 삼항이 있다: analysis.js:265(5단), whole-summary.js:78(6단), :105(3단), file-waveforms.js:134-137(4단). analysis.js:223-230은 생성 버튼의 `disabled`·글자를 한 번 정한 뒤 `if` 세 개가 차례로 덮어써 마지막 값이 줄 순서에 달려 있다. whole-summary.js:79-87의 상태 문구도 같은 방식(덮어쓰기 5번 + 덧붙이기 2번)이다. `paint()`가 analysis.js에서 70줄, whole-summary.js에서 61줄이다. batch-download.js:72는 삼항 다섯 개가 든 템플릿 한 줄이다.
- 고칠 방법: 문구를 고르는 부분을 값만 돌려주는 작은 함수로 뺀다: `chapterCountLabel()`(analysis.js:265), `generateButton()` → `{disabled, text}`(223-230, 앞에서부터 `return`하는 `if` 사슬), `summaryStateLabel()`(whole-summary.js:78), `summaryStatusText()`(79-87), `waveStatusText(job, value)`(file-waveforms.js:134-137), `taskStatusText(task)`(batch-download.js:71-72). 상태 → 문구는 이미 있는 `labels`·`phases` 표 방식을 쓴다.
- 위험도: 낮음~중간 (문구·버튼 상태는 `whitebox-frontend.spec.cjs`, `generation-state.spec.cjs`가 넓게 고정한다. 덮어쓰기 순서를 `if` 사슬로 바꿀 때 우선순위를 그대로 옮겨야 한다)
- 동작 변경 가능성: 없음
- 확인: 줄 번호는 각 파일을 끝까지 읽으며 적었다.
- 판정: 고칠 목록

#### E-019
- 분류: 5 읽기 어려운 코드
- 위치: frontend/history.js:71-72, 90, 116, 169-170, 176-177, 182, 190, 223-230
- 현재: (가) "영구 삭제 / 복원 / 삭제" 세 갈래를 `purge ? … : trash ? … : …`로 네 번 따로 고른다(169-170, 177, 182, 190). (나) 목록 조작 잠그기 한 줄이 116과 176에 똑같이 있다. (다) 전체 선택을 바꾸면 목록을 다시 그리려고, 받은 개수를 `dialog.dataset.active`·`trash`에 적어 두었다가 `Number()`로 다시 읽는다(71-72, 226-230). (라) 90줄은 삼항을 문장으로 쓴다(`input.checked ? selected.add(…) : selected.delete(…)`).
- 고칠 방법: (가) `const action = purge ? 'purge' : trash ? 'restore' : 'delete'`를 한 번 정하고 `{purge: {...}, restore: {...}, delete: {...}}` 표에서 확인 문구·진행 문구·완료 문구를 꺼낸다. (나) `lockList()` 하나. (다) 마지막 응답을 변수 `counts = {active, trash}`에 두고 `render({items: records, ...})`에 넘긴다. (라) `if`/`else`로.
- 위험도: 낮음 (`tests/history.spec.cjs`가 문구·초점·선택을 덮는다)
- 동작 변경 가능성: 없음
- 확인: `dataset\.(active|trash)\b|data-(active|trash)\b` → history.js:71-72, 228-229 뿐(CSS·테스트의 `data-active`는 `progress-status`의 단계 표시로 다른 요소다).
- 판정: 고칠 목록

#### E-020
- 분류: 5 읽기 어려운 코드
- 위치: frontend/korean-review.js:20, 26, 129, 188 / frontend/find-replace.js:136, 169-259 / frontend/dictionary-learning.js:137-140, 153, 177-180
- 현재: korean-review.js:129는 조건 14개를 `&&`로 이은 한 줄(약 450자)이다. :188은 `a || b && c`를 괄호 없이 쓴다. `RESYNC_DELAY_MS`(20줄)·`RETRY_MS`(26줄)만 설명 주석이 없다. find-replace.js `showAll`은 90줄이고, 닫기·적용 처리기(214-239)가 34줄 아래에서 선언하는 `own`(248줄)을 쓴다. :136은 값이 없는 `go(1)`을 `return`한다. dictionary-learning.js:153은 후보마다 `querySelectorAll('input')`을 다시 부르고, '다시 확인' 버튼 줄 만들기(137-140, 177-180)가 두 번 있다.
- 고칠 방법: korean-review.js:129를 범위 검사 / 원문 일치 / `change` 일치 세 문장으로 나눈다. :188에 괄호를 넣는다. find-replace.js는 `const own = dialog`를 `dialog`를 만든 바로 다음(175줄)으로 올리고, 목록 만들기(`buildList`)와 적용(`applyChecked`)을 함수로 뺀다. dictionary-learning.js는 후보를 그릴 때 `{item, check}` 배열을 `current.items`에 담아 153줄을 `current.items.filter(entry => entry.check.checked)`로 바꾸고, `retryRow()` 하나를 둔다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 줄 번호는 각 파일을 끝까지 읽으며 적었다.
- 판정: 고칠 목록


### 묶음 F: 프런트 CSS

#### F-002
- 분류: 1 안 쓰는 코드
- 위치: style.css:6 의 `.progress-label`(3규칙: `.progress-label`, `.progress-label strong`, `.progress-label #current-name`), `.queue-header`, `.result-meta`, `.result-toolbar`, `.tabs`(3규칙), `.upload-buttons`(2규칙), `#edit-state.dirty`, `.status.queued`(`.status.processing,.status.queued` 중 뒤쪽), `.status.failed` / video-review.css:7-9, 31(`.review-heading` 4규칙) / analysis.css:44 의 `.review-heading{flex-wrap:wrap}` / portal.css:10(`.section-heading .small-label` 은 쓰임: 제외)
- 현재: 예전 화면 구조(탭, 진행 라벨, 업로드 버튼 줄, 검토 제목 줄)의 선택자다. 지금 HTML·JS 어디에도 이 클래스·id 를 붙이는 곳이 없다. `.status` 에 붙는 상태 클래스는 `queue-view.js:80` 의 `completed`·`processing`·`waiting` 세 가지뿐이라 `queued`·`failed` 는 오지 않는다.
- 고칠 방법: 해당 규칙을 지운다. `.status.processing,.status.queued` 는 `.status.processing` 만 남긴다(그 선언도 F-006 에서 덮여 있음).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `current-name|edit-state|progress-label|queue-header|result-meta|result-toolbar|upload-buttons|review-heading[^-]|'tabs'|"tabs"|class="tabs` 를 frontend/*.js, index.html, tests/*.cjs, tests/*.py, backend/app/*.py 에서 검색 → 0건. `className|classList` + `failed|queued` 검색 → `queue-view.js:80` 과 `batch-download.js:73`(`error` 토글) 뿐.
- 판정: 고칠 목록

#### F-003
- 분류: 1 안 쓰는 코드
- 위치: style.css:6 (`.results .section-heading` 계열은 아래 다른 파일), subtitle-workspace.css:5-6(`.results .section-heading`, `.results .section-heading h2`), style.css:6 의 `@media(max-width:1000px){… .result-top .section-heading .small-label{display:none}}`, analysis.css:44 의 `.result-top .section-heading{gap:6px}`, video-review.css:54(`.results .section-heading`)
- 현재: 오른쪽 패널(`.results`)에는 이제 `.section-heading` 이 없다(index.html:119-183: `.result-top` 안은 `h2.sr-only`·`.file-navigation`·`.view-controls`). `.section-heading` 은 `.setup` 안 3곳뿐이다(index.html:92, 108, 110). JS 도 만들지 않는다.
- 고칠 방법: 위 5개 규칙을 지운다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `section-heading` 을 frontend/*.js 에서 검색 → 0건. index.html 에서 `class="section-heading"` → 92·108·110줄(모두 `aside.panel.setup` 안).
- 판정: 고칠 목록

#### F-004
- 분류: 1 안 쓰는 코드(죽은 미디어 쿼리)
- 위치: subtitle-workspace.css:123(`.workspace`), 127(`.results`); video-review.css:46, 47 의 `.results { min-height: 760px; }`; style.css:6 의 `@media(max-width:760px)` 안 `.workspace`·`.results`, `@media(min-width:1600px){.workspace{…}}`, `@media(max-width:1000px){.workspace{…}}`; analysis.css:43(`.download-menu` max-height·overflow)
- 현재: 앞 파일의 미디어 쿼리 안 규칙을, 맨 뒤 workspace-shell.css 의 **조건 없는** 같은 선택자가 덮는다(미디어 쿼리는 명시도를 올리지 않는다). `.workspace` 는 workspace-shell.css:14-17 이 display·grid-template-columns·height·padding·gap 을 모두 다시 정하고, `.results` 는 workspace-shell.css:19 가 `height:auto; min-height:0` 을 정한다. 그래서 900px 이하 `.results{height:80dvh;min-height:540px}`, `{height:100dvh;min-height:650px}`, 1600px 이상·1000px 이하의 `.workspace` 열 폭은 한 번도 적용되지 않는다. `.download-menu` 의 analysis.css:43 도 workspace-shell.css:86 이 같은 속성을 다 덮는다.
- 고칠 방법: 위 규칙을 지운다. 단 같은 `@media` 블록의 다른 줄은 살아 있을 수 있으니 블록째 지우지 않는다(F-007 참고).
- 위험도: 중간(같은 블록 안의 산 규칙과 섞여 있다. 지운 뒤 1440·1024·900·800·760·480·375px 폭에서 `.workspace`·`.results` 계산값 비교 필요)
- 동작 변경 가능성: 없음(계산상)
- 확인: 선택자·속성별 재선언을 링크 순서로 뽑은 표에서 `.workspace|height|display|grid-template-columns|padding|gap`, `.results|height|min-height|display|overflow` 가 모두 workspace-shell.css:14·19 로 끝남. 760px 이하는 workspace-shell.css:129-131 이 다시 정함.
- 판정: 고칠 목록

#### F-005
- 분류: 1 안 쓰는 코드(토큰)
- 위치: tokens.css:107·255(`--color-sidebar-progress-fill`), 193·324(`--color-badge-fail-bg`), 151(`--primary-height`), 139(`--space-1`), 143(`--space-5`), 153(`--text-title`), 161(`--weight-medium`) / 덮인 선언에서만 쓰이는 토큰: 137(`--overlay-dialog`), 103·252(`--color-tab-track`), 136·299(`--shadow-toast`), 62·176·215(`--color-accent`·`--sky`), 170(`--paper`), 59·212(`--color-primary-hover`)
- 현재: 앞의 7개는 어떤 CSS 의 `var()` 에도, JS·HTML 에도 없다. 뒤의 6개는 쓰는 곳이 한 곳뿐인데 그 선언이 뒤 규칙에 덮여 있다: `--overlay-dialog`(style.css `dialog::backdrop` ← workspace-shell.css:94), `--color-tab-track`(workspace-shell.css:33 ← 185), `--shadow-toast`(style.css `#toast` ← subtitle-workspace.css:117 의 하드코딩 그림자), `--sky`(portal.css:9 `.section-heading h2` 왼쪽 선 ← workspace-controls.css:47 `border:0`; 모든 `.section-heading` 이 `.setup` 안), `--paper`(`.panel` 배경 ← `.setup`·`.results` 가 각자 배경 지정), `--color-primary-hover`(portal.css:25 ← typography.css:46 과 workspace-controls.css:74).
- 고칠 방법: 앞의 7개 정의를 지운다. 뒤의 6개는 덮인 선언(F-006)을 지울 때 함께 지운다. `docs/UI_THEME_TOKENS_20261029.json` 에 같은 이름이 있으므로 같은 커밋에서 맞춘다.
- 위험도: 낮음(앞 7개) / 중간(뒤 6개: 덮였다는 계산이 맞는지 계산값 비교 필요)
- 동작 변경 가능성: 없음. 단 `--shadow-toast` 는 토큰이 테마별로 다른데(라이트 `0 8px 24px…16%`, 다크 `0 3px 14px…24%`) 실제로는 하드코딩 값 하나가 두 테마에 쓰인다. 토큰 쪽이 의도였다면 화면이 바뀐다.
- 확인: CSS 전체에서 정의 181개·`var()` 사용 173개를 뽑아 대조 → 정의만 있고 쓰임 없는 것 8개(그중 `--color-wave` 는 `file-waveforms.js:336` 이 `getPropertyValue` 로 읽으므로 제외). 각 이름을 frontend/*.js·index.html·tests/*.cjs·tests/*.py 에서 검색 → 0건. docs 에서는 `UI_THEME_TOKENS_20261029.json` 에만 있음(이 JSON 을 읽는 테스트·코드는 검색 0건).
- 판정: 고칠 목록(앞 7개) / 판단 필요(`--shadow-toast`: 토큰 값과 실제 값 중 어느 쪽이 의도인지)

#### F-008
- 분류: 6 구조 문제(거의 비어 있는 파일·파일 경계)
- 위치: style.css(8줄, 실제 규칙 150개가 두 줄에 압축), segment-editor.css(5줄, 규칙 17개가 한 줄), progress-status.css(8줄, 규칙 4개), portal.css·typography.css 와 style.css 의 역할 겹침, workspace-shell.css:393-460·487-551
- 현재:
  - style.css·segment-editor.css 는 "한 줄로 압축된 상태"(머리말에 명시)라 Grep 줄 번호가 쓸모없고 diff 가 한 줄 통째로 바뀐다. style.css:6 한 줄이 11,230자다.
  - style.css 규칙의 대부분은 뒤 파일이 덮거나(F-006) 죽었다(F-002~004).
  - progress-status.css 는 `.processing-stage` 3규칙 + 업로드 영역 규칙 1개(`.setup[data-upload-locked=true] .drop-zone`: 진행 표시와 무관)뿐이고, `.processing-stage` 의 사이드바 색은 workspace-controls.css:106-108·172-174 에, 단계 목록 모양은 workspace-shell.css:245-262·347-391 에 있다. 머리말이 말하는 "#workflow-stages 모양"은 이 파일에 없다.
  - workspace-shell.css(551줄)는 "전체 틀" 파일인데 문제 보기(403-439), 결과 표(440-459), JSON 보기(398-402), 생성 범위 슬라이더(487-545), 선택상자 펼침 목록(305-329), 단계 표시(245-262)까지 들어 있다. 각각에 대응하는 JS 파일(question-view.js, result-table.js, json-view.js, generation-controls.js, progress-status.js)이 따로 있다.
- 고칠 방법: (1) style.css·segment-editor.css 를 규칙당 한 줄로 푼다(값·순서 그대로. 공백만 바뀌므로 화면 영향 없음). (2) F-002~006 정리 뒤 style.css 에 남는 것을 "전역 기본(reset·button·svg·dialog)"만으로 줄이고 portal.css 를 흡수할지 정한다. (3) progress-status.css 로 단계 표시 규칙을 모으거나, 반대로 4규칙을 workspace-controls.css 로 옮기고 파일을 없앤다. (4) workspace-shell.css 의 화면 단위 블록을 `question-view.css`·`result-table.css` 등으로 나누려면 **`<link>` 는 workspace-shell.css 뒤에 같은 순서로** 두어야 한다. index.html 의 `<link>` 추가·`?v=` 갱신이 따른다(묶음 D 와 함께).
- 위험도: 낮음((1)) / 중간((2)~(4): 파일 순서가 바뀌면 같은 명시도 규칙의 승패가 바뀐다)
- 동작 변경 가능성: 없음(순서 유지 시)
- 확인: 줄 길이 측정 → style.css 최대 11,230자, segment-editor.css 1,697자. 나머지 16개 파일은 최대 547자.
- 판정: 고칠 목록((1)) / 판단 필요((2)~(4): 파일을 합치고 나누는 범위는 사용자 결정)

#### F-009
- 분류: 2 중복(한 파일 안 덧칠)
- 위치: header.css:72-81 ↔ 141-142 ↔ 161-162, header.css:102-107 ↔ 124-130 ↔ 144-149 ↔ 151-157 ↔ 165, header.css:5-11 ↔ 88-90 ↔ 169-171, header.css:69 ↔ 71; workspace-shell.css:230-231(헤더 규칙이 다른 파일에)
- 현재: `.connection .server-shutdown` 을 세 번 다시 그린다. 72줄의 padding·border-radius·background·font-size 와 141-142줄(테두리 투명 + 세로 구분선 `::before`)은 161-162줄이 모두 뒤집는다(`::before` 는 만들었다가 `display:none`). `@media(max-width:420px)` 블록이 3개인데 `.connection` 의 display 가 grid(125) → flex(145)로, max-width 가 110px(103) → none(125) → none(145)으로 바뀐다. `.app-header` padding-inline 은 5줄(24px)·89줄(1000px 이하 12px)·169-171줄(24/16/12px)에서 세 번 정한다. 헤더 아래 경계선과 연결 표시 배경은 workspace-shell.css:230-231 에 있다.
- 고칠 방법: `.server-shutdown` 은 161줄 값으로 한 규칙에 합치고 141-142·162줄과 `::before` 관련 줄(148, 156)을 지운다. 420px·360px 블록은 각각 하나로 합쳐 마지막에 이기는 값만 남긴다. `.app-header` padding 은 169-171줄만 남기고 7줄·89줄·133줄 중 덮이는 것을 지운다(133줄 `360px 이하 8px` 은 171줄보다 앞이라 지금도 12px 에 덮인다). workspace-shell.css:230-231 을 header.css 로 옮긴다(header.css:140 의 `background: var(--color-surface)` 는 덮이므로 지운다).
- 위험도: 중간(`tests/header-brand.spec.cjs`·`theme*.spec.cjs` 가 헤더 위치·색을 읽는다. 320·360·375·420·760px 폭 비교 필요)
- 동작 변경 가능성: 없음
- 확인: 재선언 표의 `.connection .server-shutdown|*`(header:72→161), `@media(max-width:420px)|.connection|display`(125→145), `.app-header|padding-inline`(5→169), `@media(min-width:761px)|.connection-status|background`(header:140→workspace-shell:231).
- 판정: 고칠 목록

#### F-011
- 분류: 2 중복
- 위치: tokens.css:201-202, 334-335; workspace-controls.css:28
- 현재: `--select-chevron` 과 `--select-chevron-sidebar` 는 라이트에서도 다크에서도 값(약 250자 data URL)이 글자 하나까지 같다. `.setup { --select-chevron: var(--select-chevron-sidebar) }` 는 같은 값을 다시 넣는다. 같은 URL 이 4번 적혀 있다.
- 고칠 방법: `--select-chevron-sidebar` 정의 2곳과 workspace-controls.css:28 을 지운다. 라이트·다크의 차이는 `stroke` 색 6자리뿐이지만 data URL 안에서는 `var()` 를 쓸 수 없으므로 2벌은 남긴다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 두 테마 블록에서 두 토큰 값을 문자열 비교 → 라이트 동일, 다크 동일. `select-chevron-sidebar` 를 frontend·tests 에서 검색 → tokens.css 2곳, workspace-controls.css:28, docs 의 토큰 JSON.
- 판정: 고칠 목록

#### F-012
- 분류: 5 읽기 어려운 코드(토큰이 있는데 쓰지 않은 하드코딩)
- 위치: workspace-shell.css:219, 223; header.css:82, 86, 87; tokens.css:8, 65, 168, 183, 206(영문 주석)
- 현재: tokens.css 머리말은 "다른 CSS 파일은 값을 직접 쓰지 않는다"고 하지만,
  - workspace-shell.css:219 는 라이트 헤더 스위치 색을 16진수 5개로 직접 넣는다(`#d1d6db`·`#8b95a1`·`#c4cad1`·`#ffffff`·`#4e5968`. 모두 tokens.css 에 이미 있는 회색 단계 값).
  - workspace-shell.css:223 은 라이트 도움말 말풍선에 `#191f28`·`#ffffff` 와 `--shadow-menu` 라이트 값과 똑같은 그림자를 직접 쓴다.
  - header.css:82·86·87 은 서버 종료 hover·종료 중 테두리와 점에 `#ff0000` 을 세 번 쓴다(`--color-danger` 와 다른 값).
  - tokens.css 에 영문 주석 5곳이 한글 머리 주석과 같은 내용으로 남아 있다(4.3 "주석은 한글").
- 고칠 방법: 219·223줄 값을 tokens.css 의 라이트 블록에 역할 이름으로 옮기고(예: `--color-switch-track` 등) 여기서는 `var()` 로 쓴다. 223줄 그림자는 `var(--shadow-menu)` 로 바꾼다(라이트 전용 규칙이라 값 동일). `#ff0000` 은 `--color-shutdown-alert` 같은 토큰 하나로 묶는다(값은 그대로). 영문 주석은 한글 주석과 겹치는 것을 지운다. 영상 위 자막(video-review.css:15-19)과 슬라이더 손잡이(workspace-shell.css:513-544)의 흰색·그림자는 테마와 무관하게 고정한 값이므로 그대로 둔다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(값을 옮기기만 함)
- 확인: tokens.css 밖의 `#16진수`·`rgb()` 를 뽑아 선택자 id 를 뺀 목록으로 확인. tokens.css:135 `--shadow-menu` 라이트 값과 workspace-shell.css:223 그림자 문자열 대조 → 동일.
- 판정: 고칠 목록

#### F-013
- 분류: 5 읽기 어려운 코드(쓰이지 않는 `var()` 대체값)
- 위치: dictionary-learning.css:4(`var(--color-surface-subtle, #f6f9fc)`), segment-editor.css:5(`var(--color-border,#ccd6df)` 2곳), find-replace.css:18·24(`var(--radius-control, 12px)`), 19(`var(--ease-interface, ease)`), 11-12(`var(--subtitle-gutter, 20px)`)
- 현재: 대체값이 붙은 토큰은 모두 `:root` 에 늘 정의되어 있어 대체값이 쓰일 일이 없다. `#f6f9fc`·`#ccd6df` 는 지금 팔레트에 없는 옛 색이다. `--subtitle-gutter` 만은 `.subtitle-body` 에서 정의하는 지역 변수라 대체값이 뜻이 있다(막대가 `#subtitle-body` 밖으로 나가면 쓰인다).
- 고칠 방법: `--subtitle-gutter` 를 뺀 5곳의 대체값을 지운다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: tokens.css:68, 72, 134, 146 에 네 토큰 정의. `:root[data-theme="dark"]` 에도 색 두 개 정의(218, 222).
- 판정: 고칠 목록

#### F-015
- 분류: 2 중복
- 위치: korean-review.css:7 ↔ 9-13, 17 ↔ 19
- 현재: `.review-backdrop` 이 `white-space: pre-wrap; overflow-wrap: anywhere` 를 정한 뒤 `#subtitle-body .review-backdrop` 이 `white-space: pre-wrap`(같은 값)과 `overflow-wrap: break-word`·`word-break: keep-all` 을 다시 정한다. `.review-backdrop` 은 자막 입력칸 뒤 층이라 `#subtitle-body` 안에서만 만들어진다. `.review-hints .review-hint` 는 17줄과 19줄(`cursor: pointer` 하나)로 나뉘어 있고, `cursor:pointer` 는 `button` 기본 규칙(style.css)에 이미 있다.
- 고칠 방법: 7줄의 `overflow-wrap:anywhere` 를 `break-word` 로, `word-break:keep-all` 을 더해 한 규칙으로 합치고 9-13줄을 지운다. 19줄을 지운다. `.review-backdrop` 의 줄바꿈 값은 subtitle-workspace.css:19-27(입력칸)과 반드시 같아야 강조 위치가 맞으므로, 그 사실을 주석으로 남긴다.
- 위험도: 낮음(`tests/whitebox-frontend.spec.cjs` 가 `.review-backdrop` 을 본다)
- 동작 변경 가능성: 없음(대화상자 `#recognition-body` 에는 입력칸이 없다)
- 확인: `review-backdrop` 을 frontend/*.js 에서 검색 → `korean-review.js:229`(자막 입력칸을 감쌀 때만 생성).
- 판정: 고칠 목록

#### F-016
- 분류: 1 안 쓰는 코드(덮여서 닿지 않는 규칙)
- 위치: style.css:8 `.workflow-stages[hidden]{display:none}`; segment-editor.css:5 의 `.segment-action svg{…fill:none;stroke:currentColor;stroke-width:1.7}`; progress-status.css:6 의 `border: 1px solid var(--color-divider)`; style.css:6 `.model-grid{grid-template-columns:repeat(4,…)}`
- 현재: `[hidden]{display:none!important}`(style.css:6)가 이미 모든 `hidden` 을 처리하므로 `.workflow-stages[hidden]` 은 필요 없다. 같은 이유로 `.inline-captions[hidden]`(video-review.css:16), `.analysis-panel[hidden], .review-overview[hidden]`(analysis.css:8), `.json-view[hidden]`·`.question-view[hidden]`·`.result-table[hidden]`(workspace-shell.css:399·407·442), `.setup .workflow-stages li[hidden]`(workspace-shell.css:550)도 겹친다. 550줄 주석은 "style.css 의 li{display:flex}가 hidden 을 덮는다"고 하지만 `!important` 규칙이 있어 덮이지 않는다. `.model-grid` 4열은 `.setup .model-grid` 3열에 덮인다(모델 버튼은 `.setup` 안에만 있다). progress-status.css:6 의 테두리는 workspace-controls.css:108 `border:0` 에 덮인다.
- 고칠 방법: 위 `[hidden]` 규칙 8개와 덮인 선언을 지우고 550줄 주석을 고친다. `.segment-action svg` 는 수정 모드에서 버튼에 svg 를 넣는지 묶음 E(segment-editor.js:191 부근)와 확인한 뒤 지운다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(`!important` 가 있는 한). 단 `[hidden]` 전역 규칙을 나중에 고치면 모두 다시 필요해지므로, 지울 때 전역 규칙에 "화면 전체가 이 한 줄에 기댄다"는 주석을 단다
- 확인: style.css:6 `[hidden]{display:none!important}`. `hidden` 속성을 쓰는 요소는 index.html·JS 모두 표준 `hidden` 속성(`element.hidden = …`).
- 판정: 고칠 목록

#### F-017
- 분류: 5 읽기 어려운 코드
- 위치: workspace-shell.css:341-342, 495-502, 216-218, 523, 533-534
- 현재: 341-342줄 주석이 "줄바꿈(" 다음에 실제 줄바꿈 문자가 들어가 두 줄로 끊겼다(`\n` 을 글자로 쓰려던 것). 슬라이더 블록은 한 줄 400~530자 규칙이 여럿이고(516, 523, 526, 533, 534, 539줄), 216-218줄은 선택자 6개를 세 줄에 이어 붙였다.
- 고칠 방법: 341-342줄 주석을 한 줄로 고친다("줄바꿈 문자로 나눈다"). 긴 규칙은 선택자당 한 줄·선언당 한 줄로 푼다(F-008 (1)과 같은 작업).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 줄 길이 측정 → workspace-shell.css 최대 528자.
- 판정: 고칠 목록

#### F-018
- 분류: 2 중복(같은 선언 묶음의 반복)
- 위치: workspace-shell.css:398-402 ↔ 406-410 ↔ 441-445; 400 ↔ 408 ↔ 443; 418 ↔ 438; 82·144·178(`.actions #download-toggle,.actions #batch-download-start`)
- 현재: 곁 패널 세 종류가 같은 틀을 따로 적는다. `.json-view`·`.question-view`·`.result-table` 은 `flex:1; min-height:0; display:flex; flex-direction:column`(gap 만 8/12/8px), 상태 줄 `.json-status`·`.question-status`·`.result-table-status` 는 선언 5개가 글자까지 같다. 배지 `.question-level, .question-kind` 와 `.question-review` 는 색 3개를 뺀 7개 선언이 같다. `.review-wave-status`(378)와 `.player-tools #player-status`(373)도 글자 크기·줄 높이·색이 같다.
- 고칠 방법: 상태 줄 세 선택자를 한 규칙의 선택자 목록으로 합친다(같은 파일·같은 명시도라 순서 영향 없음). 패널 틀도 공통 선언을 선택자 목록 하나로 묶고 gap 만 따로 둔다. 배지는 `.question-level, .question-kind, .question-review` 공통 규칙 + `.question-review` 색 규칙으로 나눈다. HTML 에 공용 클래스를 새로 붙이는 방법은 index.html·JS 를 건드리므로 하지 않는다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 세 규칙의 선언 문자열 대조(위 줄 번호).
- 판정: 고칠 목록


### 묶음 G: 실행·설치 스크립트, 설정, CI, 학습 스크립트

#### G-001
- 분류: 4 문제를 일으킬 수 있는 코드 (검사 명령 불일치) / 2 중복
- 위치: bangul-subtitle-windows/scripts/test.ps1:13, 23, 26 · scripts/test.sh:10, 12, 14 · .github/workflows/test.yml:16-17, 21 · tests/package.json:6 · pyproject.toml:11 · requirements-test.txt:1-2 · (문서) docs/ENGINEERING.md:657-658
- 현재: ruff 대상과 node 검사 파일 목록이 다섯 곳에 따로 적혀 있고 서로 다르다.
  - ruff 대상: test.ps1·test.sh 는 `backend tests run_windows.py prepare_analysis.py download_models.py windows_environment.py`. test.yml 과 ENGINEERING:658 은 여기에 `prepare_gpu.py` 가 더 있다. **로컬 스크립트는 prepare_gpu.py 를 검사하지 않는다.**
  - `prepare_ffmpeg.py` 는 네 곳 어디에도 없다. `tests/test_prepare_ffmpeg.py` 는 `tests` 로 검사되지만 본체는 한 번도 정적 검사를 받지 않는다. `finetuning/scripts/*.py` 도 대상이 아니다(파일 안에 `# noqa: E402`·`E731` 이 있어 손으로만 돌린 것으로 보인다).
  - node 목록: 네 파일(`test_find_replace`·`test_frontend_values`·`test_quality_garbled`·`test_waveform_timing`)은 다섯 곳 모두 같다(순서만 다름). 지금은 일치하지만 8.6 단계 0에서 이미 한 번 로컬 스크립트에만 `test_find_replace.cjs` 가 빠졌었다(ENGINEERING:1053).
  - `ruff==0.17.3` 이 test.yml:16, test.ps1:26, test.sh:14 세 곳에 문자열로 있고 `requirements-test.txt` 에는 없다.
- 고칠 방법:
  1. ruff 는 세 곳 모두 `ruff check .` 로 바꾼다. `pyproject.toml` 의 `extend-exclude`(`.venv`·`tools`·`models`·`workspace`·`.state`·`tests/node_modules`)가 이미 이 용도다. Git 제외 폴더 `mylab`·`test_runs` 를 exclude 에 더한다. 새 스크립트가 생겨도 목록을 고칠 일이 없다.
  2. node 는 세 곳 모두 `tests` 에서 `npm test` 를 부른다(`package.json` 의 `test` 가 유일한 목록. 의존성 설치 없이 돈다).
  3. `requirements-test.txt` 에 `ruff==0.17.3` 을 더하고 안내 문구·CI 는 `pip install -r` 대신 그 한 줄만 참조하게 한다(CI 는 torch 를 받지 않아야 하므로 CI 줄은 `pip install ruff==0.17.3` 그대로 두고 주석으로 출처만 적어도 된다).
  4. ENGINEERING:657-658 을 같은 커밋에서 맞춘다.
- 위험도: 낮음
- 동작 변경 가능성: 있음(검사 범위가 넓어진다. `prepare_ffmpeg.py` 와 앱 루트의 다른 `.py` 가 처음 ruff 를 받는다. 눈으로 읽은 범위에서 `prepare_ffmpeg.py` 에 안 쓰는 import 는 없었지만 실행해 확인하지 않았다)
- 확인: `ruff check|ruff==|node --test` 를 저장소 전체(reference_project·node_modules·docs/history 제외)에서 검색 → 위 위치가 전부. `prepare_ffmpeg` 가 든 ruff 줄 0건. `tests/test_*.cjs` Glob → 4개(목록과 같음)
- 판정: 고칠 목록

#### G-002
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/prepare_analysis.py:49-56 (`fetch`) · download_models.py:201-209 · prepare_ffmpeg.py:119-123, 133-135
- 현재: "대상이 링크면 거부 → 이미 있고 크기·SHA256 이 맞으면 건너뜀 → 'Downloading …' 출력 → `fetch_verified`" 가 네 군데에 같은 모양으로 있다. `prepare_analysis.fetch` 가 이미 이 일을 하는 함수인데, `download_models.py` 와 `prepare_ffmpeg.py` 는 같은 줄을 다시 썼다(`prepare_ffmpeg.py` 는 의존을 `download_models` 로만 두려고 `prepare_analysis` 를 import 하지 않는다).
- 고칠 방법: `prepare_analysis.fetch` 의 본문을 `download_models.py` 로 옮겨(예: `ensure_verified(url, target, size, expected, label=None)`) 네 곳이 부르게 한다. `prepare_analysis.fetch` 는 이름을 유지한 채 그 함수를 부르는 한 줄로 남긴다(테스트가 `prepare_analysis.fetch`·`prepare_gpu.fetch` 를 patch 한다). 출력 문구는 지금 세 가지(`Downloading {name} (… MB)`, `Downloading {repo}/{name} …`, `Downloading FFmpeg {version} …`)라 `label` 인자로 그대로 넘긴다.
- 위험도: 중간(테스트가 내부 이름에 묶임: `tests/test_analysis_default.py:44` `prepare_analysis.fetch`, `tests/test_prepare_gpu.py:136` `prepare_gpu.fetch`, `tests/test_prepare_ffmpeg.py:73` `prepare_ffmpeg.fetch_verified`, `tests/test_download_models.py:81`)
- 동작 변경 가능성: 없음(문구를 그대로 넘길 때). `prepare_ffmpeg` 는 `fetch_verified` 를 patch 하는 테스트가 있어, 그 모듈에서 `download_models.fetch_verified` 를 모듈 속성으로 다시 조회하지 않으면 patch 가 듣지 않는다. 이 점 때문에 `prepare_ffmpeg` 만은 그대로 두는 선택도 있다.
- 확인: `fetch_verified\(` 호출을 앱 루트 `*.py` 에서 Read 로 대조(위 4곳). `patch.object(...)` 를 tests 에서 검색 → 위 테스트 위치
- 판정: 고칠 목록

#### G-003
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/download_models.py:51-57 (`sha256`) ↔ backend/app/file_safety.py:78-84 (`sha256_file`)
- 현재: 파일을 나눠 읽어 SHA256 을 내는 같은 함수가 둘이다(블록 크기만 8MiB / 1MiB). `download_models.sha256` 은 `prepare_analysis.py:31`·`prepare_ffmpeg.py:40` 이 가져다 쓴다.
- 고칠 방법: `download_models.py` 에서 `from backend.app.file_safety import sha256_file as sha256` 으로 바꾸고 `HASH_BLOCK_BYTES` 와 함수 본문을 지운다. `file_safety.py` 의 import 는 표준 라이브러리와 `.errors` 뿐이라(18-25줄) "가상환경 전에도 실행" 조건을 깨지 않는다(`download_models.py` 는 이미 `backend.app.config` 를 import 한다).
- 위험도: 낮음
- 동작 변경 가능성: 없음(3GB 해시 시간은 블록 크기 차이만큼 달라질 수 있다. 측정하지 않았다)
- 확인: `def sha256` 을 앱 폴더 `*.py` 에서 검색 → 위 2곳. `(download_models|prepare_analysis|prepare_ffmpeg)\.sha256` 을 tests 에서 검색 → 0건(patch 대상 아님). REFACTORING.md:75 의 보류는 "블록마다 취소 검사를 하는" 앱 쪽 해시(텍스트 모델·Harrier 검증)이고 이 함수는 취소 검사가 없다
- 판정: 고칠 목록

#### G-004
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/prepare_gpu.py:46-47, 53-54 ↔ windows_environment.py:162-164
- 현재: pip 설치 명령 앞부분(`[sys.executable, '-u', '-m', 'pip', 'install', '--disable-pip-version-check', '--progress-bar', 'on']`)과 CPU torch 색인 주소 `https://download.pytorch.org/whl/cpu` 가 두 파일에 따로 있다. `prepare_gpu.py` 는 이미 `windows_environment` 에서 `VERIFIED_FILE`·`stream_command` 를 가져온다.
- 고칠 방법: `windows_environment.py` 에 `PIP_INSTALL`·`CPU_TORCH_INDEX` 상수를 두고 `install()` 과 `prepare_gpu.py` 가 함께 쓴다(`prepare_gpu.PIP_INSTALL` 은 `[*PIP_INSTALL, '--no-cache-dir']`).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `whl/cpu` 를 앱 폴더에서 검색 → 위 2곳과 `tests/test_windows_environment.py:60`(명령에 주소가 들었는지 문자열로 확인. 상수로 바꿔도 통과). torch 버전 `2.8.0` 은 `tests/test_prepare_gpu.py:115-119` 가 `requirements-windows.txt` 와 맞는지 고정하고 있어 따로 손대지 않는다
- 판정: 고칠 목록

#### G-005
- 분류: 5 읽기 어려운 코드 / 2 중복
- 위치: bangul-subtitle-windows/download_models.py:60-127 (`transfer`), 96-118, 144-157
- 현재: `transfer` 가 68줄이고 안에 `fetch_range` 클로저가 있다(작은 파일 받기, HEAD 로 최종 주소 얻기, 이어받기 기록 읽기, 구간 받기, 진행 출력이 한 함수). "`ATTEMPTS` 번 시도, 마지막이면 다시 올리고 아니면 `RETRY_SECONDS × n` 초 쉼" 재시도 뼈대가 `fetch_range`(98-118)와 `fetch_verified`(144-157)에 두 번 있다.
- 고칠 방법: (1) 재시도 뼈대를 `retrying(action)` 한 함수로 뽑아 두 곳이 쓴다. (2) 이어받기 기록 읽기(80-91줄)를 `resume_state(partial, size) -> set` 으로 뽑는다. 테스트가 바꾸는 상수 이름(`HUB`·`RANGE_*`·`RETRY_SECONDS`·`ROOT`·`MANIFEST`)과 `transfer`·`fetch_verified`·`ranges_file` 이름은 유지한다.
- 위험도: 중간(이어받기·부분 파일. `tests/test_download_models.py` 가 로컬 서버로 끊김·이어받기를 검사한다)
- 동작 변경 가능성: 없음
- 확인: Read 로 대조. `pool.map` 은 한 구간이 실패하면 제너레이터의 `finally` 가 시작 전 구간을 취소하므로 남은 구간이 계속 도는 문제는 없다고 판단했다(실행 확인 아님)
- 판정: 고칠 목록

#### G-006
- 분류: 1 안 쓰는 코드(낡은 주석과 한 번만 쓰는 서브루틴)
- 위치: bangul-subtitle-windows/start_windows.bat:23, 27, 73-82 (`:use_ready_python`) · windows_environment.py:5 · (참고) tests/test_windows_environment.py:78 주석, docs/REFACTORING.md:73
- 현재: 2026-11-16 결정으로 Python 후보는 `.venv` 하나뿐인데 "Python 후보마다 --check", "맞지 않아도 다음 후보로 넘어가도록 항상 0을 돌려준다"는 설명이 남아 있다. `:use_ready_python` 은 27줄에서 한 번만 불린다. 27줄은 상대 경로(`.venv\Scripts\python.exe`), 33줄은 절대 경로(`%CD%\...`)를 `BANGUL_PYTHON` 에 넣어 값 모양도 다르다.
- 고칠 방법: `:use_ready_python` 을 없애고 27줄을 인라인으로 쓴다(`.venv` 가 있고 `--check` 가 0이면 `set "BANGUL_PYTHON=%CD%\.venv\Scripts\python.exe"`). 주석의 "후보" 표현을 지우고 `windows_environment.py:5` 를 "start_windows.bat 이 .venv 의 Python 으로 --check 를 돌린다"로 고친다. REFACTORING.md:73 의 보류 항목(후보 목록)은 대상이 사라졌으므로 문서에서도 정리한다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(`BANGUL_PYTHON` 이 상대→절대 경로로 바뀌지만 `cd /d "%~dp0"` 뒤라 같은 파일이다. `prepare_analysis.bat:15` 가 이 값을 물려받는다)
- 확인: `후보` 를 앱 폴더 bat·sh·py 에서 검색 → 위 3곳. `use_ready_python` 호출은 start_windows.bat:27 한 곳. tests 가 start_windows.bat 에서 찾는 문자열은 `prepare_analysis.py --check`(test_analysis_default.py:59), `prepare_gpu.py --check`(test_prepare_gpu.py:156), `prepare_ffmpeg.py --check` 와 `run_windows.py` 순서(test_prepare_ffmpeg.py:155), `CONDA_PREFIX` 없음(test_python_runtime.py:33)뿐
- 판정: 고칠 목록(REFACTORING.md "보류"에 적힌 대상이지만, 그 사유였던 '두 파일의 후보 목록'이 지금 코드에 없다)

#### G-007
- 분류: 1 안 쓰는 코드
- 위치: bangul-subtitle-windows/prepare_analysis.py:34 (`MODEL_FILE`), 90, 123-124 (`embedding` 인자)
- 현재: `MODEL_FILE = DEFAULT_SPEC.filename` 은 테스트 한 줄(`assertEqual(prepare_analysis.MODEL_FILE, DEFAULT_SPEC.filename)`)만 읽는 **테스트 전용** 상수이고 그 단언은 정의를 그대로 되읽는다. `prepare(..., embedding=True)` 의 `embedding` 은 False 로 부르는 곳이 없다(테스트는 `prepare_embedding` 을 patch 한다).
- 고칠 방법: `MODEL_FILE` 과 `tests/test_analysis_default.py:55` 한 줄을 지운다. `embedding` 인자와 `if embedding:` 을 지우고 `prepare_embedding()` 을 바로 부른다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `MODEL_FILE\b` 를 저장소(제외 폴더 빼고)에서 검색 → prepare_analysis.py:34, test_analysis_default.py:55. `embedding=(True|False)` → 정의 한 곳뿐, `prepare_analysis\.prepare\(` → test_analysis_default.py:47(인자 없음)
- 판정: 고칠 목록

#### G-010
- 분류: 4 문제를 일으킬 수 있는 코드
- 위치: bangul-subtitle-windows/run_windows.py:582-617 (`main`), 588
- 현재: `main` 의 docstring 은 "오류는 launcher.log 에 남기고 1을 돌려준다"인데 `configure_environment()` 는 `try` 밖(588줄)에서 불린다. `prepare_term_dictionary` 가 사전 파일을 못 만들면(133줄 `RuntimeError`), 또는 `.state`·`workspace` 를 못 만들면(`OSError`) "실행 오류" 한 줄 대신 Python traceback 이 창에 찍힌다. 종료 코드는 그래도 1이라 bat 의 실패 안내는 나온다.
- 고칠 방법: `configure_environment()` 를 `try` 안 첫 줄로 옮긴다.
- 위험도: 낮음
- 동작 변경 가능성: 있음(그 실패 때 traceback 대신 `실행 오류: …` 로그 두 줄. `.state` 자체를 못 만든 경우는 `write_log` 도 실패하므로 traceback 그대로다)
- 확인: Read. `tests/test_stale_server.py:114` 가 `configure_environment` 를 patch 한 채 `main()` 을 부르므로 위치를 옮겨도 통과한다
- 판정: 고칠 목록

#### G-011
- 분류: 5 읽기 어려운 코드
- 위치: bangul-subtitle-windows/run_windows.py:265-315 (`chrome_path`), 291-308, 380-394
- 현재: `chrome_path` 가 51줄이고 레지스트리 부분이 `if → try → for → for → try → with` 6단 중첩이다. `start_server` 의 `env = os.environ.copy()` 와 `env=env`(380, 394줄)는 기본 동작(부모 환경 상속)과 같아 하는 일이 없다.
- 고칠 방법: 레지스트리 조회를 `_registry_chrome_paths() -> list[str]` 로 뽑고(Windows 가 아니면 빈 목록) `chrome_path` 는 후보를 모아 첫 파일을 고르는 일만 한다. `env` 두 줄을 지운다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `chrome_path|open_chrome|start_server` 를 tests 에서 검색 → patch·직접 호출 0건(`test_launcher_job.py:43` 은 주석)
- 판정: 고칠 목록

#### G-017
- 분류: 4 하드코딩된 값이 여러 파일에 흩어짐 / OS별 차이
- 위치: setup_windows.bat:20, 49, 83, 137 · start_linux.sh:27, 33, 48, 70-71, 85, 112 · start_windows.bat:40, 57, 64, 87 · windows_environment.py:54-55 · prepare_analysis.py:107
- 현재:
  - Python 버전 규칙이 세 곳에 있고 엄격함이 다르다. `setup_windows.bat:49`·`start_linux.sh:33` 은 "정확히 3.12", `windows_environment.py:54` 는 "3.12 이상"(문구도 '3.12 이상'). `start_windows.bat:27` 은 뒤쪽만 거치므로 3.13 으로 만든 `.venv` 가 있으면 통과한다(그런 `.venv` 가 생기는 경로는 찾지 못했다).
  - 내려받기 크기가 안내 문구에 숫자로 박혀 있다: 3.6GB(start_windows.bat:40, start_linux.sh:85), 4GB(:57), 115MB(:64)/57MB(start_linux.sh:112), 22MB(setup_windows.bat:83)/35MB(start_linux.sh:48). 원천 값은 `MODEL_MANIFEST.json`·`prepare_ffmpeg.BUILDS`·`python-runtime.txt` 의 파일에 있고 Python 스크립트는 받을 때 실제 크기를 출력한다.
  - `prepare_analysis.py:107` 의 오류 문구에 `b11789` 가 글자로 있다. 같은 파일이 `RUNTIME_TAG` 를 import 한다(29-30줄).
  - OS 차이(문서에 없는 것): Windows 는 쓸 수 있는 옛 `.venv` 가 있어도 `tools\python\python.exe` 가 없으면 전용 Python 을 먼저 받는다(setup_windows.bat:20 이 무조건). Linux 는 `.venv` 를 새로 만들 때만 받는다(start_linux.sh:70-71). 실패 안내의 로그 목록도 다르다: Windows 는 `setup.log`·`launcher.log`(start_windows.bat:87), Linux 는 `analysis-setup.log` 까지(start_linux.sh:27). `gpu-setup.log` 는 어느 쪽에도 없다.
- 고칠 방법: `prepare_analysis.py:107` 은 f-string 으로 `RUNTIME_TAG` 를 쓴다(문구 결과는 같다). 나머지(버전 규칙 통일, 크기 문구, Windows 의 전용 Python 받기 조건, 실패 안내 로그 목록)는 동작·문구가 바뀌므로 G-014 를 할 때 함께 정한다.
- 위험도: 낮음(`RUNTIME_TAG`) / 중간(나머지)
- 동작 변경 가능성: 없음(`RUNTIME_TAG`) / 있음(나머지)
- 확인: `b11789|2\.8\.0|cu128` 를 앱 폴더 py·bat·sh·txt 에서 검색. `build llama\.cpp` 를 tests 에서 검색 → 0건. ENGINEERING:71 은 "tools/python/python.exe가 없으면 받는다"로 Windows 동작을 그대로 적고 있다
- 판정: 고칠 목록(`prepare_analysis.py:107` 한 줄) / 판단 필요(나머지: 문서화된 현재 동작이거나 화면 문구)

#### G-020
- 분류: 1 안 쓰는 코드(읽지 않는 키)
- 위치: bangul-subtitle-windows/models/MODEL_MANIFEST.json:2-3, 8, 19, 30
- 현재: `version`·`default_model`·모델마다의 `directory` 를 읽는 코드가 없다. `download_models.models()` 는 `['models']` 의 키를 폴더 이름으로 쓰고 `repo_id`·`revision`·`files` 만 읽는다. 기본 모델은 `backend/app/main.py:428` 이 `DEFAULT_MODEL` 상수로 낸다. turbo 만 여러 줄, small·medium 은 한 줄로 서식도 다르다.
- 고칠 방법: 세 키를 지우거나, 문서 값으로 남길 거면 `download_models.py:165` docstring 에 "읽지 않는다"고 적는다. 서식을 한 가지로 맞춘다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `default_model|\['directory'\]|"directory"|\['version'\]|MANIFEST` 를 backend·tests·앱 루트 py·frontend js 에서 검색 → 매니페스트의 세 키를 읽는 곳 0건(`default_model` 은 API 응답 키, `['version']` 은 체크포인트·분할 기록). `tests/test_download_models.py:79` 는 자기 매니페스트를 만든다
- 판정: 고칠 목록

#### G-021
- 분류: 1 안 쓰는 규칙
- 위치: .gitignore:21, 25, 27, 29-33
- 현재:
  - `/bangul-subtitle-windows/models/download-cache/`(21), `/bangul-subtitle-windows/models/*.partial/`(25), `/bangul-subtitle-windows/test_runs/`(27)를 만들거나 가리키는 코드·문서가 없다. 지금 받기는 `*.part`·`*.part.ranges` 파일을 쓴다(22줄과 65줄 `*.part` 가 덮는다. `*.part.ranges` 는 `models/small/`·`medium/` 폴더 제외와 `tools/ffmpeg/` 제외로 가려지지만 `models/turbo/` 와 `models/text-analysis/*` 아래에서는 `*.ranges` 규칙이 따로 없다).
  - 29줄 주석 "only turbo metadata is tracked": small·medium 은 폴더째 제외하고 turbo 는 가중치만 제외한다. 세 모델 모두 `download_models.py` 가 설정 파일까지 받아 매니페스트와 맞추므로 turbo 설정 파일을 Git 에 둘 이유가 코드에는 없다.
  - 삭제된 모델 폴더 `bangul-subtitle-windows/models/qwen3-aligner/`(설정·토크나이저·`source.json`·`.cache`)가 디스크에 남아 있고 제외 규칙에 없어 `git status` 에 미추적으로 나온다.
- 고칠 방법: 21·25·27줄을 지운다. `models/**/*.ranges` 를 더한다. turbo 설정 파일 추적 여부와 `qwen3-aligner` 폴더(사용자 디스크, 리팩토링이 지우지 않는다)는 사용자가 정한다.
- 위험도: 낮음(21·25·27줄 삭제)
- 동작 변경 가능성: 없음
- 확인: `download-cache|\.partial|test_runs` 를 저장소(제외 폴더 빼고)에서 검색 → `.gitignore` 자신뿐. `mylab`·`.harrier-*`·`.refactor-*`·`.work-*` 는 ENGINEERING:36-39 와 QUESTION_LORA_TRAINING.md:82 가 설명하므로 그대로 둔다. `models/turbo/*` Glob → config·tokenizer·vocabulary·preprocessor_config·model.bin·source.json. 추적 여부는 `git ls-files` 를 돌리지 않아 확인하지 못했다
- 판정: 고칠 목록(21·25·27줄, `*.ranges`) / 판단 필요(turbo 설정 파일 추적, `qwen3-aligner` 폴더)

#### G-022
- 분류: 5 설정과 실제 파일의 불일치
- 위치: .editorconfig:9-12 · .gitattributes:7-8
- 현재: `.editorconfig` 는 기본 들여쓰기 4칸이고 2칸 묶음에 `sh`·`bat` 가 없다. 실제로는 `start_linux.sh`·`setup_windows.bat`·`start_windows.bat`·`prepare_analysis.bat`·`download_models.bat`·`finetuning/scripts/queue.sh` 가 2칸이고 `scripts/test.sh` 만 4칸이다. `.gitattributes` 의 `*.jpg binary`·`*.woff binary` 에 해당하는 파일이 앱에 없고, 실제로 있는 `frontend/images/bangwooli-typing.webp` 는 목록에 없다(`text=auto` 가 바이너리로 판별하므로 지금 문제는 없다).
- 고칠 방법: `.editorconfig` 2칸 묶음에 `sh,bat` 를 더하고 `test.sh` 를 2칸으로 맞춘다. `.gitattributes` 에 `*.webp binary` 를 더한다(안 쓰는 두 줄은 해가 없어 그대로 둬도 된다).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: frontend·backend·tests 아래 `*.{woff,jpg,jpeg,webp,otf,ttf,gif,ico}` Glob → `bangwooli-typing.webp` 하나(node_modules 제외)
- 판정: 고칠 목록


### 묶음 H1a: Python 테스트: 목차·요약·문제

#### H1a-002
- 분류: 6 구조 문제 (+2 중복)
- 위치: bangul-subtitle-windows/tests/test_summary_roles.py:78-82, test_summary.py:189-218, test_questions.py:364-392
- 현재: `SummaryUpgradeTests.setUp` 이 `summary_fixture.SummaryServiceTests('test_status_and_navigation_never_generate')` 로 **다른 TestCase 인스턴스를 만들어 `setUp()`·`doCleanups()` 를 직접 부른다**. 빌려 쓰는 메서드 이름이 문자열이라 그 테스트 이름을 바꾸거나 지우면 `ValueError` 로 4개 테스트가 모두 깨진다. 한편 `QuestionServiceTests.setUp`(364-377)은 `SummaryServiceTests.setUp` 앞부분(189-204: 임시 폴더 → `Settings` → `TestClient(create_app(...summary_auto_enabled=True))` → `__enter__`/cleanup → store·worker·headers → `synthetic.mp4`)을 모델 팩토리만 바꿔 복사했고, `process`(379-392)는 205-215줄(등록 → start → complete → finish_batch → `analyses.recover(enqueue=False)` 실행)을 복사했다.
- 고칠 방법: `test_summary.py` 에 테스트 메서드 없는 기반 클래스 하나(예: `SummaryAppCase(unittest.TestCase)`, 클래스 속성 `model_factory = Model`)를 두고 지금의 `setUp` 앱 준비와 도우미(`finish`·`run_and_wait`·`save_first_row`·영상 등록)를 옮긴다. `SummaryServiceTests`·`SummaryUpgradeTests`(`self.fixture.x` → `self.x`)·`QuestionServiceTests`(`model_factory = QuestionModel`)가 상속한다. test_summary.py:290-294·306-310 의 영상 등록도 같은 도우미로 줄어든다. 검사하는 동작은 그대로다(준비 코드만 이동).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `SummaryServiceTests\(` 를 `bangul-subtitle-windows/**/*.py` 에서 검색 → 정의 1(test_summary.py:188) + 사용 1(test_summary_roles.py:80)뿐.
- 판정: 고칠 목록

#### H1a-003
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/tests/test_analysis_execution.py:31-48, test_analysis_requests.py:64-82, test_analysis_default.py:97-128
- 현재: `Analyses` 단위 시험 준비가 세 벌이다. 셋 다 "임시 폴더 `Store(.../workspace.sqlite3)` → `Worker()` 대역 → `Analyses(store, SimpleNamespace(cpu_threads=2), worker, factory)` → 영상 하나 `register` → `start('turbo')` → 자막 두 줄 `complete` → `finish_batch`" 순서이고 영상 id(`analysis`/`a`), 자막 문구, 모델 팩토리만 다르다.
- 고칠 방법: 이미 `TextModel`·`Worker` 를 내주는 `test_analysis_requests.py`(또는 H1a-001 의 fixture 모듈)에 `completed_store(test, job_id='a', texts=(...))` 처럼 Store 와 완료 영상을 만드는 함수 하나를 두고 세 곳이 부른다. `Analyses` 생성은 팩토리가 달라 각 파일에 남긴다. `test_analysis_requests.RequestTests` 는 매니저를 닫지 않는데(execution 은 `addCleanup(self.manager.close)`), 합칠 때 같이 맞춘다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `Analyses\(|Summaries\(` 를 `tests/*.py` 에서 검색 → test_analysis_default.py:115, test_analysis_execution.py:36, test_analysis_requests.py:82 (그 밖은 run_pipeline_timing.py:248, test_video_workflow.py:60 로 다른 묶음).
- 판정: 고칠 목록

#### H1a-004
- 분류: 2 중복 코드
- 위치: (가) test_questions.py:80-84 와 test_summary.py:73-77, (나) test_analysis_chapters_only.py:26-32 와 test_analysis_projection.py:22-28, (다) test_analysis_model.py:261-270 과 test_analysis_topics.py:42-61
- 현재: (가) "자막 하나씩 소유하는 목차 목록" 도우미 `chapters` 가 두 벌이다. 차이는 `summary` 값을 받는지뿐이다. (나) "입력 → `Model(split=...)` → `assemble(sample, analyze(...), run, {}, {})`" 로 조립된 결과를 만드는 도우미가 두 벌이다(`run` 의 request_id 문자열만 다르다). `ProjectionTests.fixture` 는 `test_whitebox_core_analysis.py:39-40` 도 가져다 쓴다(머리말에 그 사실이 없다). (다) `EvaluationContractTests.source` 는 `source(['점검한다.'])` 와 같은 한 문장 입력을 손으로 다시 쓴다(job_id·길이·자막 id `s1`/`s0` 만 다르다).
- 고칠 방법: `test_analysis_topics.py` 의 "공용 도우미" 절(이미 `source` 가 있는 곳)에 `chapters_for(sample, summaries=None)` 와 `assembled(sample=None)` 를 두고 네 곳이 부른다. `ProjectionTests.fixture` 는 한 줄 위임으로 남겨 묶음 밖 사용처를 지킨다. (다)는 `source(['점검한다.'])` 로 바꾸고 test_analysis_model.py:361 의 기대값 `['s1']` 을 `['s0']` 으로 맞춘다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `def chapters\(` → test_summary.py:73, test_questions.py:80 두 곳. `ProjectionTests` → 정의 1 + test_whitebox_core_analysis.py:39-40.
- 판정: 고칠 목록

#### H1a-005
- 분류: 1 안 쓰는 코드
- 위치: bangul-subtitle-windows/tests/test_analysis_topics.py:105 (인자 `merge`·`compact`, 기본값뿐인 `budget`), test_analysis_topics.py:73·84 (`Embedding.closed`), test_analysis.py:64·70 (`Model.closed`), test_analysis_chapters_only.py:32 (`result()` 가 돌려주는 `model`)
- 현재: `Model.__init__(self, budget=2800, split=False, merge=True, compact=False)` 에서 `merge`·`compact` 는 받기만 하고 쓰지 않으며(docstring 도 "예전 호출자와의 호환"이라고 적음), `budget` 은 넘기는 호출자가 없다. 두 대역의 `closed` 플래그는 쓰기만 하고 읽는 곳이 없다. `ChaptersOnlyTests.result()` 의 두 번째 반환값은 두 호출처 모두 `_` 로 버린다.
- 고칠 방법: `merge`·`compact` 인자 삭제, `budget` 은 이름 붙은 상수(2800)로 내리거나 그대로 둔다. `closed` 대입 두 쌍 삭제(`close()` 메서드는 제품이 부르므로 남긴다). `result()` 는 `(sample, value)` 만 돌려준다(H1a-004 (나)와 함께).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `Model\([^)]*(merge|compact|budget)\s*=` 와 `Model\(\d` 를 `bangul-subtitle-windows/**/*.py` 에서 검색 → 0건(`TopicModel(`·`PipelineModel(` 같은 별칭 호출도 이 패턴에 걸린다). `\.closed\b` 검색 → test_analysis.py·test_analysis_topics.py 에서는 대입 4줄뿐이고 읽는 곳 0건(읽는 `created[0].closed` 는 `FakeModel` 것, test_analysis_model.py:313).
- 판정: 고칠 목록

#### H1a-006
- 분류: 1 안 쓰는 코드 (지워진 검사를 아직 설명하는 머리말·이름)
- 위치: test_analysis_chapters_only.py:6·8, test_analysis_embedding.py:8·79-80, test_summary_roles.py:7, test_summary_roles.py:67, test_questions.py:9-13
- 현재: 머리말·테스트 이름이 지금 없는 검사를 설명한다.
  - chapters_only 머리말 2번 "완료 체크포인트에서는 임베딩도 모델 start 도 필요 없다": 그 테스트는 8.5 5단계에서 지워졌다(`test_analysis_topics.test_checkpoint_revalidates_ownership_and_skips_embedding_and_model` 로 대체). 4번 "내보내기 파일 4개"는 실제 검사(77줄)가 5개다.
  - embedding `test_missing_resources_and_bad_thresholds_fail_explicitly` 와 docstring "NaN·0·범위 밖 임계값은 ValueError 다", 머리말 3번 "경계 임계값이 잘못되면": 본문(81-86)은 빈 자원 폴더만 검사한다. 제품 `analysis_embedding.py` 에도 임계값 검증이 없다.
  - summary_roles 머리말 3번 "예전 환경 변수(...)는 같은 파일을 가리킬 때만 받아들인다": 해당 테스트가 없다(8.5 4단계에서 별칭과 함께 삭제). 67줄 테스트 이름의 `korean_summary_paths` 도 본문에 한글 경로 검사가 없다.
  - test_questions 머리말 번호가 1·2·3·5·4 순서다.
- 고칠 방법: 머리말에서 없는 항목을 지우고 숫자를 고친다. embedding 테스트는 `test_missing_resources_fail_explicitly` 로, summary_roles 는 `test_linux_runtime_paths` 로 이름을 바꾼다(다른 파일이 이 이름을 참조하지 않는다).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `threshold|isnan|ValueError` 를 `backend/app/analysis_embedding.py` 에서 검색 → `ValueError` 4건(78·103·115·117줄: 배치/토큰 한도, revision, 해시, 가중치)뿐이고 임계값 검증 없음. `invalid Harrier` 를 tests 에서 검색 → 0건(78줄 경로는 검사가 없다. 아래 메모 참고).
- 판정: 고칠 목록

#### H1a-007
- 분류: 1 안 쓰는 코드 (테스트 전용 상수 + 항상 참인 단언)
- 위치: bangul-subtitle-windows/tests/test_analysis_default.py:55 (상대: bangul-subtitle-windows/prepare_analysis.py:34)
- 현재: `self.assertEqual(prepare_analysis.MODEL_FILE, DEFAULT_SPEC.filename)`. 그런데 `prepare_analysis.py:34` 가 `MODEL_FILE = DEFAULT_SPEC.filename  # tests/test_analysis_default.py 가 확인한다` 이므로 정의 그대로를 비교하는 항상 참인 단언이고, 상수는 이 테스트만 읽는다. 실제 일치 검사는 바로 위 49-50줄(`resource['model_file']`·`resource['model_sha256']`)이 한다.
- 고칠 방법: 55줄 단언과 `prepare_analysis.MODEL_FILE` 상수를 함께 지운다(같은 동작을 검사하는 곳: 같은 테스트 49-50줄).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `MODEL_FILE\b` 를 `bangul-subtitle-windows/**/*.{py,bat,sh}` 에서 검색 → prepare_analysis.py:34(정의), test_analysis_default.py:55(사용) 두 건뿐.
- 판정: 고칠 목록 (`prepare_analysis.py` 는 다른 묶음 파일이다. 테스트 전용 상수임을 밝힌다)

#### H1a-008
- 분류: 4 문제를 일으킬 수 있는 코드 (눈에 보이지 않는 문자에 기대는 검사)
- 위치: bangul-subtitle-windows/tests/test_analysis_compat.py:145, 150, 152
- 현재: `test_s1_t04_hashes_preserve_unicode_order_and_time` 이 "분해형(NFD) `가` 와 조합형(NFC) `가` 의 해시가 다르다"를 검사하는데, 두 리터럴이 화면에서는 똑같은 `'가'` 로 보인다. 145·150줄은 한글 자모(U+1100 대)로 저장돼 있고 152줄은 완성형이다.
- 지금 실제로 일어나는 경로: 편집기·포매터·복사 붙여넣기가 파일을 NFC 로 정규화하면 150줄과 152줄이 같은 문자열이 되어 153-154줄 `assertNotEqual` 이 실패한다. 반대로 152줄까지 NFD 로 바뀌어도 실패한다. 실패 원인을 소스에서 눈으로 찾을 수 없다.
- 고칠 방법: 리터럴 대신 `unicodedata.normalize('NFD', '가')` 와 `'가'`(또는 `'가'`·`'가'`)로 써서 의도를 코드에 드러낸다. 145줄의 `'가'` 도 "다른 글자면 해시가 달라진다"는 뜻이므로 평범한 다른 문구로 바꾼다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `[\x{1100}-\x{11FF}]` 를 test_analysis_compat.py 에서 검색 → 145·150줄 2건(152줄은 걸리지 않음 = 완성형).
- 판정: 고칠 목록

#### H1a-009
- 분류: 4 문제를 일으킬 수 있는 코드 (실행 환경에 기대는 검사)
- 위치: bangul-subtitle-windows/tests/test_analysis_default.py:60-62, test_analysis_model.py:89-95
- 현재: 실제 `LlamaTextModel(...)` 을 환경 변수 격리 없이 만들고 `model.model.name == DEFAULT_SPEC.filename`(또는 `resource['model_file']`)을 단언한다. 생성자는 `configured_model_path` 에서 `os.getenv('SUBTITLE_TEXT_MODEL')` 을 읽는다(`analysis_model.py:51·77-78·118`).
- 지금 실제로 일어나는 경로: 테스트를 돌리는 셸에 `SUBTITLE_TEXT_MODEL` 이 다른 파일 이름으로 설정돼 있으면(다른 GGUF 를 가리켜 앱을 돌린 뒤 같은 창에서 테스트) 두 테스트가 제품 결함 없이 실패한다. 설치 bat 는 이 변수를 설정하지 않으므로 수동 설정한 PC 에서만 일어난다.
- 고칠 방법: 두 곳을 `with patch.dict('os.environ'):` 안에서 `os.environ.pop('SUBTITLE_TEXT_MODEL', None)` 한 뒤 만든다(같은 파일 231줄이 이미 `patch.dict('os.environ', ...)` 을 쓴다).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `SUBTITLE_TEXT_MODEL|TEXT_MODEL_ENV\s*=` 를 `bangul-subtitle-windows/**/*.{py,bat,sh}` 에서 검색 → analysis_model.py:51 정의 1건뿐(bat·sh 가 설정하지 않음).
- 판정: 고칠 목록

#### H1a-010
- 분류: 5 읽기 어려운 코드 (ENGINEERING 4.3 서식 위반)
- 위치: test_analysis_default.py:66, 80, 86 / test_questions.py:91, 225 / test_analysis_topics.py:251 / test_summary.py:99, 699-700, 759-761
- 현재:
  - test_analysis_default.py:66·80: `with a, b, c:` 의 줄 잇기가 풀려 한 줄에 공백 십여 칸으로 이어 붙어 있다(80줄은 200자 이상, patch 세 개가 한 줄).
  - test_analysis_default.py:86: `for spec in (DEFAULT_SPEC,):` + `subTest` 로 항목 하나짜리 반복(비교 프로필이 여럿이던 때의 흔적).
  - test_questions.py:91·225: `(check(), reply(...))[1]`, `(prompts.append(prompt), dict(fits=flags))[1]` 처럼 튜플 색인으로 한 줄에 두 동작.
  - test_analysis_topics.py:251: `lambda texts, check: (_ for _ in ()).throw(DomainError(...))` 로 람다에서 예외를 던지는 요령.
  - test_summary.py:99: 테스트 함수 안 `import re`. 699-700줄 빈 줄 두 개, 759-761줄 클래스 뒤 빈 줄 하나.
- 고칠 방법: 66·80줄은 같은 파일 43-46줄처럼 역슬래시 줄 잇기로 나눈다. 86줄은 반복·subTest 를 벗긴다. 91·225·251줄은 두세 줄짜리 지역 `def` 로 바꾼다(같은 파일 `answer_with`·`cancel` 이 이미 그 모양). `import re` 는 파일 머리로 올린다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 해당 줄을 직접 읽음(위 줄 번호).
- 판정: 고칠 목록

#### H1a-011
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/tests/test_questions.py:104, 131, 147, 160, 169, 197, 245, 265, 278, 291, 314, 321, 337, 343, 350, 354, 358
- 현재: `generate(self.sample, self.model, lambda: None, chapters=chapters(self.sample))` 가 `QuestionGenerationTests` 안에서 17번 반복된다(350·354·358줄은 `save=`·`checkpoint=` 가 더 붙는다).
- 고칠 방법: `def make(self, **options): return generate(self.sample, self.model, lambda: None, chapters=chapters(self.sample), **options)` 한 메서드로 묶는다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `generate\(self\.sample, self\.model, lambda: None, chapters=chapters\(self\.sample\)` 를 test_questions.py 에서 count → 17.
- 판정: 고칠 목록

#### H1a-012
- 분류: 2 중복 코드 (같은 클래스 안의 겹친 단언)
- 위치: bangul-subtitle-windows/tests/test_analysis.py:248, 348-349
- 현재: 248줄 `assertEqual(data['analysis_id'], result['analysis_id'])` 는 같은 메서드 225줄(`downloaded['analysis_id'] == result['analysis_id']`)과 243줄(`data == downloaded`)이 이미 보장한다. 348-349줄은 km101 테스트 끝에서 `format=json` 을 다시 받아 `schema_version == 5` 를 보는데, km101 과 무관하고 `test_txt_json_and_vtt_share_snapshot` 221-224줄이 같은 요청·같은 단언을 한다.
- 고칠 방법: 세 줄 삭제. 검사하는 동작은 줄지 않는다(대체: `test_txt_json_and_vtt_share_snapshot` 221-225·243줄).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 해당 메서드를 단언 단위로 대조(위 줄 번호).
- 판정: 고칠 목록


### 묶음 H1b: Python 테스트: 그 밖의 단위 검사

#### H1b-001
- 분류: 1 안 쓰는 코드
- 위치: test_basis_worker_errors.py:40-47 (`process(self, audio=None, load=None)`, `side_effect=audio`), test_readable_cues.py:57-58 (`joined_text(rows, key='text')`)
- 현재: `process` 의 `audio` 인자는 어떤 테스트도 넘기지 않는다(호출은 `process(load=...)` 54줄, `process()` 62·68줄뿐). 이 인자를 쓰던 `test_audio_domain_error_preserved` 는 8.5 5단계에서 지웠다. `joined_text` 의 `key` 인자도 기본값으로만 불린다(147·158줄).
- 고칠 방법: `audio` 인자와 `side_effect=audio` 를 지우고 `patch('backend.app.worker.require_audio_track')` 만 남긴다. `joined_text` 는 `key` 인자를 없앤다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `process\(` 를 test_basis_worker_errors.py 에서 → 54·62·68줄 3건, `audio=` 인자 0건. `joined_text\(` 를 tests 에서 → test_readable_cues.py 147·158줄 2건, `key=` 0건
- 판정: 고칠 목록

#### H1b-002
- 분류: 1 안 쓰는 코드 (지운 테스트를 아직 설명하는 머리말)
- 위치: test_basis_dispatch.py:1-7, test_basis_worker_errors.py:3-5, test_workspace_move.py:3
- 현재: 8.5 5단계가 테스트 메서드는 지웠지만 모듈 머리말은 그대로다. basis_dispatch 는 "Worker 추론 옵션·오디오 트랙 검사(NO_AUDIO_MESSAGE)·PyAV streams.audio 대역"을 말하지만 남은 테스트는 2개(관리자 선택, 구조적 id 재인식)다. basis_worker_errors 는 "오디오 검사 DomainError 는 그대로", "정리가 실패해도 자막을 잃지 않는지"를 말하지만 그 테스트는 없다. workspace_move 는 "예전 체크포인트에 남은 source_path 도 무시한다"고 하나 그 검사는 없다.
- 고칠 방법: 머리말을 남은 테스트에 맞게 줄인다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `source_path` 를 backend/app/checkpoints.py 에서 → 0건(8.5 4단계에서 허용 삭제). `NO_AUDIO_MESSAGE|inference_options` 를 test_basis_dispatch.py 에서 → 0건
- 판정: 고칠 목록

#### H1b-003
- 분류: 1 안 쓰는 코드
- 위치: test_server_shutdown.py:106; test_compute_device.py:19-29, test_prepare_ffmpeg.py:20-25, test_prepare_gpu.py:16-20
- 현재: (가) `batch_id = batch['id'] if isinstance(batch, dict) else batch`: `Store.register` 는 문자열 ID 만 돌려주므로 dict 분기는 실행되지 않는다. (나) 세 파일만 `sys.path.insert(0, str(ROOT))` 뒤에 import 하고 줄마다 `# noqa: E402` 를 단다(13줄). 나머지 30개 파일은 이것 없이 `backend.app`·`run_windows`·`download_models` 를 import 한다. 공식 실행은 앱 폴더에서 `-m unittest discover -s tests` 다.
- 고칠 방법: (가) `batch` 를 그대로 쓴다. (나) `sys.path.insert` 와 `noqa` 를 지우고 import 를 위로 올린다. `ROOT` 를 다른 줄에서 쓰는 파일(prepare_ffmpeg·prepare_gpu)은 `ROOT` 정의만 남긴다.
- 위험도: 낮음
- 동작 변경 가능성: 없음. 단 `python tests/test_compute_device.py` 처럼 파일을 직접 실행하는 방식은 안 된다(다른 30개 파일은 지금도 안 된다)
- 확인: `return batch_id` 를 backend/app/store.py 에서 → 278줄. `tests[\\/](test_compute_device|test_prepare_gpu|test_prepare_ffmpeg)\.py` 를 저장소 전체에서 → 문서의 파일 언급뿐, 직접 실행 명령 0건. 실행 명령은 tests/README.md:7, scripts/test.sh:9, scripts/test.ps1:8
- 판정: 고칠 목록

#### H1b-004
- 분류: 2 중복 코드
- 위치: "임시 폴더 + Store + 가짜 영상 1개 등록 + start(+claim)" 준비 코드. test_basis_worker_errors.py:22-34, test_behavior_baseline.py:91-101, test_completion_contract.py:25-34, test_compute_device.py:243-247·276-280, test_db_safety.py:26-36, test_file_contracts.py:29-44, test_history.py:40-53, test_readable_cues.py:202-212, test_stage_times.py:24-31, test_stale_server.py:59-63, test_server_shutdown.py:77-81, test_clip_retry.py:180-184, test_waveforms.py:374-383, test_video_workflow.py:68-75·347-350·366-369, test_worker_pipeline_contract.py:29-38, test_workspace_move.py:25-38
- 현재: `dict(id=..., name=..., relative_path=..., path=source, digest='a' * 64, duration=...)` 를 `store.register` 에 넘기고 `store.start(batch_id, 'turbo')` 하는 4~8줄이 16개 파일 약 20곳에 복사돼 있다. 값은 id·digest·duration 만 다르다.
- 고칠 방법: `tests/summary_fixtures.py` 처럼(README.md:22 가 공용 fixture 자리로 적어 둔 방식) 공용 모듈 하나에 `register_videos(store, source, ids, *, duration=1, model='turbo', start=True)` 를 둔다. 이미 같은 일을 하는 `WorkerFixture.batch`(test_whitebox_core_worker.py:36-40)·`StoreFixture.claimed`(test_whitebox_core_checkpoints.py:39-44)도 이 함수를 부르게 한다.
- 위험도: 중간 (16개 파일에 걸친다. 검사 내용은 안 바뀐다)
- 동작 변경 가능성: 없음
- 확인: `store\.register\(|\.register\(\[` 위치는 위 목록(파일을 읽으며 확인). tests 에 Python 공용 Store 헬퍼 없음: `tests/support/` 는 `__init__.py` 한 줄과 `.cjs` 뿐
- 판정: 고칠 목록

#### H1b-005
- 분류: 2 중복 코드 (표준 기능으로 대체)
- 위치: `client.__enter__()` + `addCleanup(lambda: client.__exit__(None, None, None))`: test_checkpoint_routes.py:33-34, test_file_contracts.py:61-62, test_history.py:34-35, test_media_probe.py:93-94, test_server_shutdown.py:37-38, test_stale_server.py:45-46. `patcher.start()` + `addCleanup(patcher.stop)` 반복: test_checkpoint_routes.py:37-39, test_compute_device.py:185-188, test_download_models.py:81-83, test_prepare_ffmpeg.py:70-75, test_prepare_gpu.py:39-43, test_stale_server.py:70-77, test_windows_environment.py:25-27
- 현재: 컨텍스트 관리자를 손으로 열고 닫는 2~3줄이 13곳에 있다.
- 고칠 방법: `unittest.TestCase.enterContext`(Python 3.11+, 이 프로젝트는 3.12 고정)로 바꾼다. 예: `self.client = self.enterContext(TestClient(create_app(...)))`, `self.submit = self.enterContext(patch.object(...))`. 새 헬퍼는 필요 없다. test_video_workflow.py:113-115 의 `self.stub` 은 470줄에서 중간에 `stop()` 하므로 그대로 둔다.
- 위험도: 낮음
- 동작 변경 가능성: 없음 (정리 순서는 둘 다 등록 역순)
- 확인: `enterContext` 를 tests 에서 → 0건. `requires-python = ">=3.12"` pyproject.toml:5
- 판정: 고칠 목록

#### H1b-006
- 분류: 2 중복 코드 (같은 파일 안 반복)
- 위치: test_video_workflow.py:347-350 ↔ 364-370(`later_batch`), 490-494 ↔ 179-184(`pause_at`), 472-477 ↔ 103-110(두 줄 자막 목록), 205·246·268·500(`self.hook = lambda phase: None`); test_compute_device.py:243-247 ↔ 276-280(영상 등록), 31 ↔ test_prepare_gpu.py:22(`GPU` dict); test_prepare_gpu.py:71·81·87·101·108(`shutil._ntuple_diskusage(0, 0, N)` patch 5회); test_readable_cues.py:256-257 ↔ 221-224(`items`)
- 현재: 이미 있는 헬퍼와 같은 코드를 테스트 본문에 다시 쓴 곳들이다.
- 고칠 방법: video_workflow 490-494 → `self.pause_at('b', 'titles')`. 자막 두 줄은 모듈 상수 하나로. compute_device 두 테스트의 등록은 `SpeechCase` 메서드 하나로. prepare_gpu 는 `free_space(bytes)` 헬퍼 하나와 `from test_compute_device import GPU`. readable_cues 256-257 → `items = self.items(preview)`. video_workflow 347-350 은 `relative_path` 가 `'폴더/…'` 로 `later_batch` 와 달라, 같은 값으로 바꿔도 되는지 확인이 필요하다(단언은 경로를 보지 않는다).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 위 줄을 읽어 대조. `_ntuple_diskusage` 를 tests 에서 → test_prepare_gpu.py 5건뿐
- 판정: 고칠 목록

#### H1b-007
- 분류: 2 중복 코드 (파일 사이 준비 코드)
- 위치: (가) 합성 WAV: test_clip_retry.py:74-80 ↔ test_waveforms.py:38-53(`signal_file`·`write_wav`). (나) 합성 영상: test_media_probe.py:37-62 `media_bytes` 를 test_waveforms.py:35 가 테스트 모듈에서 import. (다) 빈 포트 얻기 3줄: test_security_guard.py:43-45, test_server_shutdown.py:83-85, test_launcher_ports.py:25-27. (라) 프록시 없는 opener + `/api/config` 가 뜰 때까지 기다리기: test_security_guard.py:54-63, test_server_shutdown.py:92-105
- 현재: 같은 준비 코드가 파일마다 있다. (나)는 테스트 모듈끼리 import 한다.
- 고칠 방법: H1b-004 의 공용 모듈에 `media_bytes`·`write_wav`·`free_port()`·`wait_for_server(opener, base)` 를 옮기고 각 파일이 거기서 import 한다. clip_retry 는 `write_wav` 로 5초 사인파를 만든다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `from test_media_probe import` → test_waveforms.py:35 1건. `media_bytes` 정의는 test_media_probe.py:37 1곳
- 판정: 고칠 목록

#### H1b-009
- 분류: 2 중복 코드 (같은 동작을 검사하는 테스트)
- 위치: test_checkpoint_transcribe_paths.py:309-316 `test_invalid_raw_is_rejected`
- 현재: `Checkpoints.validate_raw` 에 빈 글·NaN 끝 시각·시작=끝·겹침 4건을 넣어 DomainError 를 본다. 클래스는 transcribe 경로 검사인데 이것만 validate_raw 직접 호출이다.
- 고칠 방법: 이 메서드를 지운다. 같은 동작을 검사하는 테스트: test_whitebox_core_checkpoints.py `test_raw_validation`(134-139: 빈 글 `' '`, 겹침 `0-2/1-3`, 시작=끝 `1/1` 이 같은 입력이고 NaN 은 시작 시각)과 `test_validate_raw_rejects_overlap`(296-298). NaN 끝 시각은 NaN 시작과 같은 조건식 한 줄(checkpoints.py:390 `all(math.isfinite(item[key]) for key in ('start', 'end'))`)이지만, 입력까지 그대로 지키려면 whitebox 139줄 옆에 `end=float('nan')` 한 건을 더한다.
- 위험도: 낮음
- 동작 변경 가능성: 없음 (검사하는 동작은 줄지 않는다)
- 확인: `validate_raw\(` 를 backend/app 에서 → checkpoints.py:159(read 경로)·314·356·386. whitebox `test_raw_validation` 은 `read()` 를 거쳐 159줄에 닿는다
- 판정: 고칠 목록

#### H1b-015
- 분류: 4 문제를 일으킬 수 있는 코드 / 5 일관되지 않은 스타일
- 위치: test_completion_contract.py:42·55·95, test_readable_cues.py:344
- 현재: SQL 문자열 값을 큰따옴표로 쓴다(`WHERE id="job"`, `SET state="stop_requested"`, `segmentation_mode="adaptive"`). SQLite 는 큰따옴표를 식별자로 먼저 보고, 같은 이름의 열이 없을 때만 문자열로 받아 준다(옛 호환 동작). 이 동작을 끈 SQLite 빌드에서는 `no such column` 으로 실패한다. 다른 파일은 작은따옴표나 `?` 인자를 쓴다(예: test_checkpoint_routes.py:198).
- 고칠 방법: `?` 인자로 바꾼다. 예: `db.execute('UPDATE jobs SET state=? WHERE id=?', ('stop_requested', 'job'))`.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `="[a-z_]+"` 를 읽은 33개 파일에서 → 위 4곳. 대상 Rocky Linux 의 SQLite 빌드 옵션은 확인하지 못했다(지금 Windows 에서는 통과하는 것으로 문서에 기록돼 있다)
- 판정: 고칠 목록 (실패 경로는 미확인, 표기 통일로 고친다)

#### H1b-020
- 분류: 5 읽기 어려운 코드 (4.3 서식)
- 위치: test_launcher_ports.py:29·37·44-45, test_waveforms.py:213, test_prepare_gpu.py:89
- 현재: `with patch.object(...),                 patch.object(...)` 처럼 줄 이음이 사라져 한 줄에 공백 17칸으로 이어진 `with` 가 3줄 있다(launcher_ports 37줄은 patch 3개가 한 줄). launcher_ports 44-45줄은 함수 안 `import tempfile`·`from pathlib import Path`. prepare_gpu 89줄은 `site.mkdir(), temp.mkdir()` 를 튜플 한 줄로 쓴다.
- 고칠 방법: `with (a, b):` 괄호 형식이나 `\` 줄 이음으로 patch 하나에 한 줄. import 는 파일 머리로. `mkdir` 는 두 줄로.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `\),\s{6,}patch` 를 tests `test_*.py` 에서 → 이 묶음은 test_launcher_ports.py:29·37, test_waveforms.py:213(다른 묶음: test_analysis_default.py:66·80, test_whitebox_core_main.py:275, test_whitebox_core_worker.py:335)
- 판정: 고칠 목록

#### H1b-023
- 분류: 6 구조 문제 (테스트 모듈이 테스트 모듈을 import)
- 위치: test_video_workflow.py:37 `from test_summary import Model`, test_waveforms.py:35 `from test_media_probe import media_bytes`
- 현재: 가짜 모델·합성 영상이 테스트 파일 안에 있어 다른 테스트가 그 파일을 import 한다. `Model` 은 test_summary → test_analysis → test_analysis_topics 로 세 단계 상속이다(test_summary.py:45-52). `tests/` 가 sys.path 에 있어야 하므로 `discover -s tests` 로만 돈다(`python -m unittest tests.test_video_workflow` 는 import 에서 실패한다).
- 고칠 방법: `media_bytes` 는 H1b-007 의 공용 모듈로 옮긴다. `Model` 은 H1a 묶음 소관이다(`summary_fixtures.py` 가 이미 있다).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `^from test_|^import test_` 를 tests `*.py` 에서 → 이 묶음 2건, 그 밖에 H1a·H2 파일 다수
- 판정: 고칠 목록(`media_bytes`) / 판단 필요(`Model`, H1a 와 함께)

#### H1b-024
- 분류: 4 문제를 일으킬 수 있는 코드 (시점 의존)
- 위치: test_waveforms.py:137-155 `test_same_video_request_waits_for_the_running_extraction`
- 현재: 자식 프로세스가 1초 자는 동안 (1) `service.active` 가 설 때까지 기다리고 (2) 다른 WAV 를 만들고(147-148) (3) 다른 영상 요청이 429 인지 본 뒤 (4) 같은 영상을 다시 요청해야 한다. CPU 가 차서 (2)~(3)이 1초를 넘기면 자식이 먼저 끝나 429 가 나지 않고 실패한다. tests/README.md:29 가 "인식이 도는 동안에는 돌리지 않는다"고 적은 것과 같은 종류다.
- 고칠 방법: `other` WAV 만들기(147-148)를 스레드 시작 전으로 옮겨 1초 창 안의 일을 줄인다. 검사 내용은 같다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 해당 줄을 읽어 확인. 실패는 관측하지 않았다(부하가 있을 때만 일어나는 경로)
- 판정: 고칠 목록


### 묶음 H2a: Python 테스트: 화이트박스(업로드·텍스트·사전)

#### H2a-001
- 분류: 1 안 쓰는 코드 (+4 조용히 건너뛰는 검사)
- 위치: bangul-subtitle-windows/tests/test_whitebox_batch_upload.py:1138-1146, 1629-1631
- 현재: 파일 중간에서 `from test_analysis import Model as AnalysisModel`을 `try/except Exception`으로 감싸고, 실패하면 `AnalysisModel = None`으로 두어 `AnalysisDownloadTests`·`ResetWithDerivedDataTests` 두 클래스를 `skipIf`로 건너뛴다. 이 저장소에서는 import가 실패할 경로가 없다(27줄이 tests 폴더를 `sys.path`에 넣는다). 실패한다면 다른 테스트 파일도 함께 깨지는 상황인데, 여기서만 조용히 SKIP이 되어 깨진 것을 숨긴다.
- 고칠 방법: `from test_analysis import Model as AnalysisModel`을 파일 위 import 구역(29-44줄 근처)으로 옮기고 `try/except`와 `@unittest.skipIf(AnalysisModel is None, ...)` 두 곳을 지운다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(검사 2개는 지금도 항상 실행된다)
- 확인: `from test_analysis import` 를 tests/*.py 에서 검색 → `test_summary.py:45`, `test_whitebox_core_analysis2.py:30`, `run_analysis_browser.py:23` 이 보호 없이 그대로 import 한다. `test_analysis.py:49` 에 `class Model(PipelineModel)` 존재.
- 판정: 고칠 목록

#### H2a-002
- 분류: 4 문제를 일으킬 수 있는 코드 (실제 FFmpeg 실행 파일 의존, 불필요한 SKIP)
- 위치: bangul-subtitle-windows/tests/test_whitebox_batch_upload.py:46, 1646-1683
- 현재: `UploadRouteTests`는 환경 변수 `SUBTITLE_FFMPEG`가 가리키는 FFmpeg 실행 파일이 없으면 클래스째 SKIP 된다. `synthetic_video`(1646-1652)가 `subprocess.run([FFMPEG, ...])`으로 1초 영상을 만들기 때문이다. 그런데 (1) 업로드 경로의 `probe`는 FFmpeg 실행 파일이 아니라 PyAV(`av.open`)를 쓰고, (2) `test_zero_byte_traversal_and_limits`(1671-1683)는 영상을 전혀 만들지 않는데도 같이 건너뛴다. WHITE_BOX_TEST_PLAN.md:12 의 "3 SKIP: 테스트 FFmpeg 미지정 2" 가 이 두 검사다.
- 고칠 방법: `synthetic_video`·`FFMPEG` 상수·`skipUnless`를 지우고, `test_one_bad_name_never_discards_the_good_upload`의 영상 바이트를 이미 있는 `tests/test_media_probe.py:37` `media_bytes()`(PyAV 로 메모리에서 1초 MP4 생성, `test_waveforms.py:35`·`run_waveform_browser.py:22` 가 같은 방식으로 가져다 쓴다)로 바꾼다. 실제 `probe`를 그대로 거치므로 검사하는 동작이 줄지 않는다. 함수 안의 `import subprocess`(1647)도 함께 사라진다.
- 위험도: 낮음
- 동작 변경 가능성: 있음(테스트 실행 결과만): FFmpeg 미지정 환경에서 SKIP 2건이 실행 2건으로 바뀐다. 제품 동작은 그대로.
- 확인: `ffprobe|ffmpeg_path|def probe` 를 backend/app/media_probe.py 에서 검색 → `probe`(106-137줄)는 `av.open(...)`만 쓴다. `SUBTITLE_FFMPEG` 를 tests/*.py 에서 검색 → 이 파일 46줄과 `test_prepare_ffmpeg.py`·`test_whitebox_core_config.py`(환경 변수 해석 검사)뿐.
- 판정: 고칠 목록

#### H2a-003
- 분류: 4 문제를 일으킬 수 있는 코드 (Windows 전용 가정)
- 위치: bangul-subtitle-windows/tests/test_whitebox_batch_upload.py:49-51 (사용처 255, 1457, 1480, 1577, 1605, 1619)
- 현재: `junction()` 헬퍼가 `_winapi.CreateJunction`을 부른다. 이 모듈은 Windows 에만 있다. 헬퍼를 쓰는 검사 4개(`FileSafetyTests.test_link_parent_and_os_errors`, `ResetTests.test_link_and_hardlink_refusals`·`test_interrupted_reset_retries_and_recovers`·`test_purging_stage_resume_and_quarantine_safety`)에 OS 조건이 없다.
- 지금 실제로 일어나는 경로: 최종 대상인 Rocky Linux 에서 `python -m unittest`를 돌리면 이 4개가 `ModuleNotFoundError: _winapi`로 SKIP 이 아니라 ERROR 가 된다. (Linux 실행은 아직 한 적이 없다: WHITE_BOX_TEST_PLAN.md:67.)
- 고칠 방법: 정션을 만드는 부분만 따로 떼어 `@unittest.skipUnless(os.name == 'nt', 'NTFS 정션')`을 단다(`test_launcher_job.py:30` 과 같은 방식). 4개 검사 안의 정션과 무관한 부분(hardlink 거부, `Path.is_symlink` patch, 격리 폴더 충돌, 경로 범위 거부)은 원래 메서드에 남겨 Linux 에서도 돌게 한다. Windows 에서 실행되는 assert 는 하나도 줄지 않는다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(Windows). Linux 에서는 ERROR 4건이 SKIP 으로 바뀐다.
- 확인: `CreateJunction|_winapi|os\.name|sys\.platform` 을 tests/*.py 에서 검색 → `_winapi`는 이 파일 50-51줄뿐, OS 조건을 다는 선례는 `test_launcher_job.py:30`.
- 판정: 고칠 목록

#### H2a-004
- 분류: 4 문제를 일으킬 수 있는 코드 (스키마 열 순서에 묶인 검사)
- 위치: bangul-subtitle-windows/tests/test_whitebox_batch_upload.py:1061
- 현재: `INSERT INTO renders VALUES (?,?,0,'completed',?,NULL,?)`로 열 이름 없이 7개 값을 넣는다. `renders` 표의 현재 열 개수·순서(`store_schema.py:53-55`: id, job_id, revision, state, path, error, created)에 묶여 있다.
- 지금 실제로 일어나는 경로: DB 규칙이 "열은 추가만"이므로, `renders`에 열을 하나 더하는 순간 이 검사가 `table renders has 8 columns but 7 values were supplied`로 깨진다(제품은 정상인데 테스트만 실패).
- 고칠 방법: 같은 파일 1376줄처럼 열 이름을 적는다: `INSERT INTO renders(id,job_id,revision,state,path,created) VALUES (?,?,0,'completed',?,?)`.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `CREATE TABLE IF NOT EXISTS renders` 를 backend/app 에서 검색 → `store_schema.py:53-55` 7열. 같은 파일의 다른 renders INSERT(1376줄)는 열 이름을 쓴다.
- 판정: 고칠 목록

#### H2a-005
- 분류: 1 안 쓰는 코드 (아무 일도 하지 않는 줄)
- 위치:
  - bangul-subtitle-windows/tests/test_whitebox_batch_upload.py:1442
  - bangul-subtitle-windows/tests/test_whitebox_batch_upload.py:1537
  - bangul-subtitle-windows/tests/test_whitebox_batch_upload.py:1612
  - bangul-subtitle-windows/tests/test_whitebox_text.py:1084
  - bangul-subtitle-windows/tests/test_whitebox_text.py:763
- 현재:
  - 1442: `self.sql('PRAGMA foreign_keys=OFF')`. `AppCase.sql`은 호출마다 새 연결을 열고 닫으므로(`store.py:154-158`, 연결마다 `foreign_keys=ON`) 효과가 없다. 실제로 끄는 것은 바로 아래 1444줄(같은 연결 안)이다.
  - 1537: `INSERT INTO analysis_runs(...) SELECT 'r1',?, 'queued' WHERE 0`. `WHERE 0`이라 한 행도 넣지 않는다.
  - 1612: `for fake in (self.root / 'elsewhere' / data['trash_id'], ):` 원소 하나짜리 반복문.
  - text 1084: `PreviewStore.preview`가 `self.args`에 인자를 적어 두지만 읽는 곳이 없다.
  - text 763: `whole = [... for t in ('가 나',)]` 원소 하나짜리 컴프리헨션.
- 고칠 방법: 1442·1537 줄 삭제, 1612 는 `fake = ...` 대입으로, text 1084 삭제, text 763 은 `whole = [dict(start=0, end=3, text='가 나', source=0, lo=0, hi=3)]`.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `\.args\b` 를 test_whitebox_text.py 에서 검색 → 1084줄 대입 1건뿐(읽는 곳 0건). `def connection` 을 backend/app/store.py 에서 검색 → 154-160줄, 호출마다 `sqlite3.connect` + `PRAGMA foreign_keys=ON`.
- 판정: 고칠 목록

#### H2a-006
- 분류: 4 문제를 일으킬 수 있는 코드 (항상 통과하는 단언, 확인 없는 대기, 정리하지 않는 타이머)
- 위치:
  - bangul-subtitle-windows/tests/test_whitebox_text.py:900
  - bangul-subtitle-windows/tests/test_whitebox_dictionary.py:396
  - bangul-subtitle-windows/tests/test_whitebox_batch_upload.py:1102-1104, 1116-1118, 831
  - bangul-subtitle-windows/tests/test_whitebox_batch_upload.py:1031
  - bangul-subtitle-windows/tests/test_whitebox_batch_upload.py:1682-1683
- 현재:
  - text 900: `self.assertIsNone(self.regroup(...)[2] and None)`. `x and None`은 x 가 문자열이든 None 이든 None 이라 사실상 항상 통과한다(주석은 "report None path"). 호출이 예외 없이 끝나는지만 본다.
  - dictionary 396: `self.assertEqual(review.analyze('가나 다라'), review.analyze('가나 다라'))`. 같은 호출을 자기 자신과 비교한다. 이름(`..._skips_visually_identical_...`)이 말하는 동작은 398줄이 실제로 검사한다.
  - batch_upload 1102-1104·1116-1118: 5초 안에 `'rendering'`이 될 때까지 0.02초 간격으로 기다리지만, 시간 초과로 빠져나와도 확인이 없어 뒤의 단언이 엉뚱한 문구로 실패한다. 831줄 `entered.wait(5)`도 반환값을 보지 않는다.
  - batch_upload 1031: `threading.Timer(.4, ...).start()`를 변수에 담지 않아 취소·join 이 없다. 앞 단계가 0.4초 안에 실패하면 타이머가 tearDown(임시 폴더 삭제) 뒤에 `self.sql`을 실행한다.
  - batch_upload 1682-1683: `next(...)` 뒤의 `assertIsNotNone(guard)`는 항상 참이다(없으면 `next`가 먼저 StopIteration).
- 고칠 방법:
  - text 900: 899줄과 같은 내용으로 `self.assertIn('재구성', self.regroup(sources, 20, None, mode='auto')[2])`(입력이 895줄과 같다. 실행 확인은 하지 않았다) 또는 단언 없이 호출만 남기고 주석을 한글로.
  - dictionary 396: 줄 삭제(398줄이 같은 입력의 결과를 정확히 검사하므로 검사하는 동작이 줄지 않는다).
  - 대기 두 곳: `AppCase`에 `wait_state(rid, state)` 헬퍼 하나로 모으고 끝에 `self.assertEqual(self.manager.status(rid)['state'], state)`. 831줄은 `self.assertTrue(entered.wait(5))`.
  - 1031: `timer = threading.Timer(...)`, `self.addCleanup(timer.cancel)`, `timer.start()`.
  - 1682-1683: `self.assertTrue(any(m.cls is UploadGuard for m in self.app.user_middleware))`.
- 위험도: 낮음
- 동작 변경 가능성: 없음(제품). 테스트는 실패 시 문구가 분명해지고 text 900 은 검사가 강해진다.
- 확인: 해당 줄을 직접 읽어 식을 따졌다. `RENDER_POLL_SECONDS` 를 backend/app/batch_download.py 에서 검색 → 59줄 0.25초(1031줄 타이머 0.4초가 기대는 폴링 간격).
- 지금 실제로 일어나는 경로: 정상 통과 시에는 문제가 드러나지 않는다. 타이머·대기 건은 "앞 단언이 실패했을 때 2차 오류가 섞이는" 경로뿐이라 흔들림 실례는 대지 못한다.
- 판정: 고칠 목록 (타이머·대기는 실패 경로 한정이라는 점을 감안해 우선순위는 낮게)

#### H2a-007
- 분류: 2 중복 코드 (파일 안)
- 위치: bangul-subtitle-windows/tests/test_whitebox_batch_upload.py
  - 취소 준비 8줄: 1099-1106 과 1113-1120 (글자까지 같다)
  - ZIP 중 한도 줄이기: 801-804 `shrink` 와 1072-1075 `shrink` (한도 값만 다르다)
  - 목차 생성 요청: 1148-1151 `AnalysisDownloadTests.generate` 와 1635-1637
  - 초기화 요청: 1280-1282 `ResetTests.reset` 와 1638-1639
  - 일시중지 묶음: 1277-1278 `stopped()` 와 1634 `self.batch(('a.mp4', 'b.mp4'), complete=(0,), stop=True)`
  - 임시 폴더 setUp 3줄: 233-236, 293-297, 403-406, 564-566
- 현재: 같은 준비 코드가 클래스마다 복사돼 있다.
- 고칠 방법: `generate`·`reset`·`stopped`를 `AppCase`(560-628)로 올리고 `ResetWithDerivedDataTests`는 그 셋을 쓴다. `AppCase`에 `shrink_when_zipping(limit)`(`_update` patch 를 돌려주는 컨텍스트)와 H2a-006 의 `wait_state`를 둔다. `test_cancelled_mp4_zip_does_not_leave_a_reusable_render`(ENGINEERING.md:934 가 이름으로 가리키는 회귀 테스트라 이름은 유지)와 `test_render_cancel_and_size_limit` 앞부분은 공통 헬퍼 `cancel_while_rendering(bid)`로 줄인다. 임시 폴더는 `TempRootCase(unittest.TestCase)` 기반 클래스 하나로 모은다(FileSafety·UploadStorage·UploadGuard·AppCase 가 상속).
- 위험도: 낮음
- 동작 변경 가능성: 없음(assert 는 그대로 둔다)
- 확인: 위 줄 범위를 직접 대조했다. `test_cancelled_mp4_zip_does_not_leave_a_reusable_render` 를 저장소에서 검색 → docs/ENGINEERING.md:934 가 참조.
- 판정: 고칠 목록

#### H2a-008
- 분류: 2 중복 코드 (파일 안)
- 위치: bangul-subtitle-windows/tests/test_whitebox_text.py
  - 긴 문장 + 낱말 시각 만들기 6줄: 832-838, 903-908, 1108-1113 (문장·0.6초 간격까지 같다)
  - "원본 한 줄 = atom 하나" 목록: 847, 851, 858-859, 864-865, 872, 1055-1056
  - 과분할 낱말 4개 `['오늘은', '새로운', '내용을', '배웁니다']`: 738, 747, 1000, 1034, 1047
  - 낱말 6개 0.65초 간격: 892-893, 1124-1126
  - `source_spans` dict 만들기: 615, 646, 938, 950, 977-978
- 현재: 같은 입력 데이터를 검사마다 다시 만든다.
- 고칠 방법: 모듈 함수 3개로 모은다. `long_timed_source()`(문장·끝 시각·words 를 돌려준다), `whole_atoms(sources)`, `fragment_sources(words=FRAGMENT_WORDS, step=.5)`. `spans`는 이미 있는 `cue(start, end, text, spans)`(612-616)를 그대로 쓴다. assert 는 건드리지 않는다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 해당 범위를 직접 대조했다. 같은 목적의 헬퍼가 `tests/test_readable_cues.py:39-54`(`fragments()`·`timed(text)`)에도 있으나 낱말·시각 규칙이 달라 합치면 기대값이 바뀐다 → 파일 안에서만 모은다.
- 판정: 고칠 목록

#### H2a-009
- 분류: 5 읽기 어려운 코드 (builtin 을 덮어쓰는 patch) / 6 내부 구현에 묶인 검사
- 위치: bangul-subtitle-windows/tests/test_whitebox_text.py:547-549
- 현재: 자막 행 수 상한 초과를 검사하려고 `patch('backend.app.segment_edits.len', create=True, side_effect=lambda v: 100001 if isinstance(v, list) else len(v))`로 모듈 전역에 가짜 `len`을 심는다. 제품이 `len(items)`라는 표현을 쓰는 데 묶여 있고, 같은 모듈의 다른 `len()` 호출(47·99줄)까지 바뀐다.
- 고칠 방법: 제품에 이미 있는 이름 붙은 상수를 patch 한다: `with patch.object(segment_edits, 'MAX_SEGMENTS', 0): self.normalize([self.item('a', 0, 1)])` → `segment_edits.py:72` `len(items) > MAX_SEGMENTS`의 같은 분기를 탄다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `MAX_SEGMENTS|len\(` 를 backend/app/segment_edits.py 에서 검색 → 22줄 `MAX_SEGMENTS = 100000`, 72줄 `if not items or len(items) > MAX_SEGMENTS:`.
- 판정: 고칠 목록

#### H2a-011
- 분류: 5 읽기 어려운 코드 (보이지 않는 문자 리터럴)
- 위치:
  - bangul-subtitle-windows/tests/test_whitebox_text.py:308
  - bangul-subtitle-windows/tests/test_whitebox_dictionary.py:319
- 현재: 소스에 눈에 보이지 않는 문자가 그대로 들어 있다. text 308 은 `'<U+FEFF>'.encode('utf-8')`(빈 따옴표로 보인다), dictionary 319 는 `comparison_text('<U+FEFF> 가<U+200B>나<U+2060> \t\n다 ')`. 편집기·diff 에서 무엇을 검사하는지 알 수 없고, 저장 과정에서 사라져도 눈치채기 어렵다.
- 고칠 방법: 이스케이프로 적는다. `'﻿'.encode('utf-8')`, `comparison_text('﻿ 가​나⁠ \t\n다 ')`.
- 위험도: 낮음
- 동작 변경 가능성: 없음(문자열 값이 같다)
- 확인: `[\x{FEFF}\x{200B}\x{2060}]` 를 세 파일에서 검색 → 위 2줄뿐.
- 판정: 고칠 목록

#### H2a-012
- 분류: 5 읽기 어려운 코드 (회귀 번호 체계 불일치)
- 위치:
  - bangul-subtitle-windows/tests/test_whitebox_dictionary.py:100, 251, 269, 540, 580, 606
  - bangul-subtitle-windows/tests/test_whitebox_text.py:204, 248-249, 448-449
  - bangul-subtitle-windows/tests/test_whitebox_batch_upload.py:158, 276-279, 1083, 1232-1234, 1248
- 현재: 사전 파일의 주석은 결함을 `Regression D1`~`D6`으로 부르는데, 파일 머리 설명(5-6줄)과 WHITE_BOX_TEST_PLAN.md(53-58줄)는 같은 결함을 W10~W15 로 부른다. D 번호는 어느 문서에도 없다. text·batch_upload 는 머리 설명에만 W 번호가 있고 해당 검사에는 번호가 없다(`# Regression:` 만 있거나 아무 표시 없음).
- 고칠 방법: 주석만 고친다. 대응: D1→W10(580), D2→W11(606), D3→W12(251), D4→W13(269), D5→W14(540), D6→W15(100). text: 204→W2, 248→W3, 448→W1. batch_upload: 158→W9, 276-279→W4·W5, 1083→W6, 1232→W8, 1248→W7. REFACTORING.md:62 의 `# W번호:` 한글 주석 규칙과 맞춘다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `W4|W5|W6|W7|W8|W9|D1|D2|D3|D4|D5|D6` 를 세 파일에서 검색 → D 번호는 사전 파일 6곳, W 번호는 batch_upload 머리 설명 3-5줄뿐. WHITE_BOX_TEST_PLAN.md:44-64 결함 표와 내용을 대조했다.
- 판정: 고칠 목록

#### H2a-013
- 분류: 5 읽기 어려운 코드 (이름이 내용과 다르거나 뜻이 없는 검사)
- 위치:
  - bangul-subtitle-windows/tests/test_whitebox_dictionary.py:668
  - bangul-subtitle-windows/tests/test_whitebox_text.py:1018-1057
- 현재:
  - dictionary 668 `test_review_route_and_concurrent_lock`: 동시 잠금은 검사하지 않는다. 실제 내용은 "검토 경로 정상 응답 + 사전 파일이 깨지면 503 과 안내 문구"다. 잠금 검사는 344-352·616-629 에 따로 있다.
  - text 1018 `test_condition_coverage_extras`: 서로 무관한 상황 7개(카운트다운 제외, 이웃 휴지 0.35초, 과분할 이어 붙이기, 큰 이웃에서 멈춤, 읽기 속도만으로 검토 필요, 고칠 수 없는 과분할, 글자 수만으로 초과 비용)를 40줄 한 메서드에 넣었고 이름으로는 무엇을 보는지 알 수 없다.
- 고칠 방법: 668 은 `test_review_route_and_broken_dictionary_is_503`으로 이름만 바꾼다. 1018 은 주석 경계대로 나눠 이미 있는 관련 검사 옆으로 옮긴다(카운트다운 2건 → 985 `test_adaptive_fast_short_cue_selection_and_countdown_exclusion` 옆, 묶음 성장 2건 → 998 `test_block_growth_stops` 옆, 마지막 `_partition` 직접 호출 → `ReflowPartitionTests`). assert 는 그대로 옮기므로 검사하는 동작이 줄지 않는다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(테스트 개수만 늘어난다)
- 확인: `test_review_route_and_concurrent_lock|test_condition_coverage_extras` 를 저장소(문서 포함)에서 검색 → 정의 2곳뿐, 문서·스크립트 참조 0건.
- 판정: 고칠 목록

#### H2a-014
- 분류: 5 읽기 어려운 코드 (메서드 안 import, 파일 사이 불일치)
- 위치:
  - bangul-subtitle-windows/tests/test_whitebox_text.py: 38, 101, 119, 128, 143, 154, 191, 197, 205, 210, 232, 243, 267, 274, 288, 297, 305, 323, 340, 355, 376, 384, 392, 400, 424, 450-451, 491, 505, 566, 576, 599, 621, 629, 643, 665, 691, 698, 717, 737, 753, 781, 792, 822, 826, 879, 921, 935, 947, 975, 999, 1020, 1053, 1090, 1115, 1129
  - bangul-subtitle-windows/tests/test_whitebox_batch_upload.py: 381(`hashlib`), 731(`ThreadPoolExecutor`), 1611(`backend.app.reset_jobs`), 1647(`subprocess`)
- 현재: text 파일은 검사 메서드마다 `from backend.app.xxx import ...`를 다시 쓴다(약 55곳). 같은 묶음의 batch_upload·dictionary 는 파일 위에서 한 번 import 한다. `subtitle_reflow`만 해도 이름 방식(`from ... import _atoms`)과 별칭 방식(`as rf`)이 섞여 있고 1020·1053 은 한 메서드 안에서 둘 다 쓴다.
- 고칠 방법: 파일 위로 올린다. 모듈 단위 별칭 하나씩(`from backend.app import subtitle_reflow, segmentation, ...`)으로 통일하면 patch 대상(`patch.object(subtitle_reflow, '_partition', ...)`)과 호출이 같은 이름을 쓴다. batch_upload 4곳도 위로(50줄 `import _winapi`는 Windows 전용이라 함수 안에 둔다).
- 위험도: 낮음
- 동작 변경 가능성: 없음. 단, 모듈 하나가 import 에 실패하면 지금은 그 모듈을 쓰는 검사만 ERROR 인데, 위로 올리면 파일 전체가 import 오류가 된다.
- 확인: 위 줄 번호는 파일을 읽으며 적은 것이다. 지연 import 가 필요한 이유(순환·무거운 초기화)를 찾으려고 파일 머리 설명(1-8줄)을 봤으나 언급이 없다.
- 판정: 고칠 목록

#### H2a-017
- 분류: 5 읽기 어려운 코드 (설명 없는 숫자)
- 위치:
  - bangul-subtitle-windows/tests/test_whitebox_batch_upload.py:368, 500, 509, 788, 1006, 1075, 1080, 1132, 1209
  - bangul-subtitle-windows/tests/test_whitebox_text.py:112, 156, 1096
  - bangul-subtitle-windows/tests/test_whitebox_dictionary.py:121-126, 376-379, 414-416, 610-614
- 현재: 왜 그 값인지 읽어서는 알 수 없는 숫자가 있다. batch_upload: `len(logs.output) == 3`(368), `len(calls) > 3`(500·509, 처음 세 번의 공간 확인은 통과시키려는 값), `batch_max_bytes = 5`(788), `= 31`(1132, 997줄 가짜 MP4 가 30바이트라 1바이트 여유), `256 * 1024` 대 `64 * 1024`(1006·1075·1080), `3 * 1024 * 1024`(1209). 제품 상수의 경계값을 리터럴로 다시 적은 곳: text `70 * 1024`(156, `ErrorLog.MAX_LINE_BYTES` 64KiB 초과), `8`(112, `exception_frames` 기본 limit), `1_000_001`(1096, `MAX_PREVIEW_CHARS` + 1); dictionary `10000`(121-126, `td.MAX_ROWS`), `128`(376-379, `korean_review.CACHE_SIZE`), `1996/1997`(414-416, `MAX_TEXT_CHARACTERS` 2000 − '타자마 ' 4자), `55`→`(50, 5)`(610-614, `MAX_CANDIDATES`).
- 고칠 방법: batch_upload 의 값들은 이름 붙은 지역 상수나 한 줄 주석으로 근거를 적는다(예: `FAKE_MP4 = b'mp4' * 10`, `limit = len(FAKE_MP4) + 1`). 제품 상수 경계값은 `td.MAX_ROWS + 1`, `korean_review.CACHE_SIZE`, `ErrorLog.MAX_LINE_BYTES + 1`, `MAX_PREVIEW_CHARS + 1`처럼 상수에서 계산한다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(값이 같다). 다만 제품 상수에서 계산하게 바꾸면, 누가 상수를 실수로 바꿔도 테스트가 따라가 통과한다(리터럴은 값을 고정하는 역할도 한다).
- 확인: `^[A-Z][A-Z0-9_]+\s*=` 를 backend/app 의 해당 모듈에서 검색 → `diagnostics.py:41-43`, `korean_review.py:27`, `term_dictionary.py:38-40`, `dictionary_learning.py:31-36`, `subtitle_reflow_preview.py:25`, `segment_edits.py:22`.
- 판정: 고칠 목록(주석·지역 이름 붙이기) / 제품 상수에서 계산하는 부분만 판단 필요(값 고정 역할을 포기할지)


### 묶음 H2b: Python 테스트: 화이트박스 core, 합성 서버·측정 스크립트

#### H2b-001
- 분류: 2 중복 코드
- 위치: run_review_browser.py:23-77, run_analysis_browser.py:45-99, run_waveform_browser.py:23-79 (파생 서버 run_generation_browser.py:54-55, run_history_browser.py:66-67, run_whitebox_chapters_browser.py:32-33 의 인자 처리 포함)
- 현재: 합성 서버 세 개가 같은 뼈대를 각자 들고 있다. (1) PyAV 로 160x90 검은 화면 영상 만들기(프레임 반복·flush), (2) `create_app(Settings(root=folder), model_factory=lambda _: None, ...)`, (3) `original = app.router.lifespan_context` 를 `asynccontextmanager bootstrap` 으로 감싸 Store 채우기, (4) `uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=int(port), log_level='warning', access_log=False, ...))`, (5) `/api/qa/shutdown`, (6) `--serve` 인자 확인. 작은 차이가 사본마다 어긋나 있다: waveform 만 `timeout_graceful_shutdown=3` 이 없고(66-67), 세 파일은 `assert sys.argv[1:2] == ['--serve']`(`python -O` 면 사라진다) 뒤 `argv[2]`·`argv[3]` 을, 파생 세 파일은 확인 없이 `argv[-2]`·`argv[-1]` 을 쓴다.
- 고칠 방법: 이미 Python 패키지이지만 모듈이 하나도 없는 `tests/support/` 에 `synthetic_server.py` 를 두고 `black_video(path, seconds, audio=None)`, `serve_app(app, port, seed)`(lifespan 감싸기 + uvicorn 실행), `main(serve)`(인자 확인)를 한 번만 구현한다. 세 스크립트에는 자기 데이터 채우기(등록할 영상·자막)만 남긴다. 약 50줄이 줄고 서버 옵션이 한곳에서 정해진다.
- 위험도: 중간 (Playwright 다섯 프로젝트 전부가 이 서버로 뜬다. 검증은 Playwright 실행)
- 동작 변경 가능성: 없음(waveform 서버에 `timeout_graceful_shutdown` 이 생기는 것은 검사 서버의 종료 시간뿐)
- 확인: `run_\w+_browser` 를 저장소 전체에서 검색 → spec 20개가 `support/server.cjs` `startServer({script})` 로 `python -B tests/<script> --serve <dir> <port>` 를 띄운다(server.cjs:37). `from support|import support|tests\.support` 를 앱 전체에서 검색 → Python 참조 0건(지금 `support/__init__.py` 는 빈 패키지).
- 판정: 고칠 목록

#### H2b-002
- 분류: 6 구조 문제
- 위치: run_generation_browser.py:18-51, run_history_browser.py:22-63, run_whitebox_chapters_browser.py:14-30
- 현재: 파생 서버가 기능을 덧붙이려고 다른 모듈의 전역을 바꿔치기한다. generation·history 는 `main.create_app = factory` 로 제품 모듈의 함수를 갈아 끼운 뒤 `from run_review_browser import serve` 를 부르고, chapters 는 `test_analysis_topics.Embedding = FlexibleEmbedding` 으로 테스트 모듈의 클래스를 갈아 끼운 뒤 `run_analysis_browser` 를 import 한다. 둘 다 "기반 서버가 `serve()` 안에서 늦게 import 한다"(run_review_browser.py:21-22, run_analysis_browser.py:21-24)는 사실에 기대고, 기반 스크립트에는 그 의존을 알리는 표시가 없다.
- 고칠 방법: 기반 `serve` 에 인자를 준다. `run_review_browser.serve(folder, port, extend=None)` 은 `create_app` 직후 `extend(app)` 을 부르고, generation·history 는 QA 라우트를 등록하는 함수만 넘긴다. `run_analysis_browser.serve(folder, port, embedding=Embedding)` 로 chapters 는 `FlexibleEmbedding` 을 넘긴다. generation 의 `Settings.model_path`·`Worker.submit_batch`·`Worker.batch` 대역(22-25)은 그 서버의 목적이므로 그대로 둔다. H2b-001 과 같은 커밋에서 하면 고칠 곳이 겹치지 않는다.
- 위험도: 중간 (generation-state·whitebox-status·whitebox-upload·history·whitebox-chapters·whitebox-frontend spec 이 의존)
- 동작 변경 가능성: 없음
- 확인: `create_app = |Embedding = ` 을 tests 에서 검색 → 위 세 곳뿐. `qa/(generation-step|history-seed|history-busy)` 검색 → whitebox-frontend.spec.cjs:124, 4218 등 spec 이 쓰므로 라우트 자체는 유지.
- 판정: 고칠 목록

#### H2b-003
- 분류: 1 안 쓰는 코드
- 위치: run_analysis_browser.py:25-26, 36, 85-87
- 현재: 모델 호출 횟수를 세는 `model_calls` 목록과 그것을 돌려주는 `/api/qa/model-calls` 라우트. 주석은 "검사 스크립트가 읽는다"이지만 읽던 CDP 검사 모드는 8.5 2단계에서 삭제됐다.
- 고칠 방법: 세 곳을 지운다(`BrowserModel.generate` 의 `model_calls.append(1)` 포함).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `qa/model-calls|model_calls` 를 `bangul-subtitle-windows` 전체(node_modules·.venv·.state 제외)에서 검색 → run_analysis_browser.py 안의 정의·주석 5줄뿐, `*.cjs` 참조 0건.
- 판정: 고칠 목록

#### H2b-004
- 분류: 1 안 쓰는 코드 (거의 안 쓰는 경로의 3벌 사본)
- 위치: run_review_browser.py:67-71, run_analysis_browser.py:89-93, run_waveform_browser.py:69-73
- 현재: 서버를 정상 종료시키는 `/api/qa/shutdown` 라우트가 세 파일에 같은 모양으로 있다. 부르는 곳은 `web_design.spec.cjs:411` 하나이고, 그 spec 도 400ms 뒤에 `stopServer` 로 프로세스를 죽인다. 나머지 spec 19개는 `proc.kill()` 만 쓴다.
- 고칠 방법: 둘 중 하나로 통일한다. (가) 라우트 세 벌과 `web_design.spec.cjs:409-415` 의 fetch·대기를 지우고 모두 `stopServer` 만 쓴다(가장 적은 코드). (나) H2b-001 의 공용 `serve_app` 에 라우트를 한 번만 두고 `support/server.cjs` `stopServer` 가 먼저 그것을 부른다. 검사 폴더는 다시 쓰지 않고 합성 서버는 자식 프로세스를 띄우지 않으므로 (가)로 충분하다.
- 위험도: 낮음 (web_design.spec.cjs 는 묶음 I2 파일이라 함께 고쳐야 한다)
- 동작 변경 가능성: 없음
- 확인: `qa/shutdown` 을 앱 전체에서 검색 → 정의 3곳, 호출 web_design.spec.cjs:411 1곳.
- 판정: 고칠 목록

#### H2b-006
- 분류: 5 읽기 어려운 코드 (틀린 머리 설명·이름)
- 위치: run_summary_quality.py:6 / run_analysis_smoke.py:12 / support/__init__.py:1 / test_whitebox_core_analysis.py:1, 4, 35-40, 60 / test_whitebox_core_analysis2.py:1
- 현재: 지금 코드와 맞지 않는 설명이 남아 있다.
  - run_summary_quality.py:6 "dataset·cases 는 test_summary_titles·run_summary_integration 이 import 하므로 이름과 사례 내용을 바꾸면 안 된다" → 두 파일 모두 없다(`run_summary_integration.py` 삭제는 REFACTORING.md:54).
  - run_analysis_smoke.py:12 "JSON(schema v4)·km101(항목 1개, 필드 10개)" → 코드는 141줄 `schema_version == 5`, 144줄 필드 13개.
  - support/__init__.py:1 "브라우저 회귀 검사 전용 보조 모듈 묶음(외부 자동화 패키지 없이 스스로 동작한다)" → 그 모듈(`cdp.py`·`browser.py`)은 8.5 2단계에서 삭제됐고 지금은 `server.cjs`·`still-transitions.cjs` 만 있다.
  - test_whitebox_core_analysis.py:1 `analysis_boundaries` 모듈은 없다. 4줄 "목차 전용 v4 만 검사"와 달리 35줄 클래스 설명과 54줄 단언은 v5 이고, v5 fixture 를 `cls.v4`(40줄)라 부르며 60줄 테스트 이름도 `test_corrupt_v4_chapters_...` 다.
  - test_whitebox_core_analysis2.py:1 머리말의 `refinement·generation` 모듈은 없다.
- 고칠 방법: 설명을 현재 사실로 고친다. `cls.v4` → `cls.result`, 테스트 이름의 `v4` 를 뺀다. `support/__init__.py` 는 H2b-001 을 하면 새 모듈 설명으로 바꾸고, 하지 않으면 파일을 지운다(Python import 0건).
- 위험도: 낮음
- 동작 변경 가능성: 없음(테스트 메서드 이름 하나가 바뀐다)
- 확인: `from run_summary_quality|import run_summary_quality` 를 tests 에서 검색 → 0건. Glob `tests/*.py` 에 `test_summary_titles.py`·`run_summary_integration.py` 없음. Glob `backend/app/analysis_*.py` 에 `analysis_boundaries`·`analysis_refinement`·`analysis_generation` 없음. `from support|import support` 검색 → 0건.
- 판정: 고칠 목록

#### H2b-008
- 분류: 1 안 쓰는 코드 (죽은 인자·문장)
- 위치: test_whitebox_core_summary.py:25-32, 46 / test_whitebox_core_store.py:41-46 / test_whitebox_core_checkpoints.py:120-121, 139, 427 / run_analysis_smoke.py:79, 130
- 현재:
  - `counting(model, limit=10, huge=10 ** 9, when=None)` 은 46줄에서 `counting(model, limit=0)` 한 번만 불린다. `when`·`huge` 인자와 돌려주는 `calls` 는 쓰이지 않고, `limit=0` 이면 항상 `huge` 를 돌려준다.
  - `StoreBase.completed(self, jid='job', interval=1, segments=None)`: `segments` 를 넘기는 곳이 없고 `interval` 은 기본값과 같은 `interval=1`(474줄)만 넘긴다. 42줄의 `else self.batch(jid)` 갈래는 실행되지 않는다.
  - test_whitebox_core_checkpoints.py:427 은 바로 아래 428-429줄 반복문이 모든 항목에 같은 값을 써서 효과가 없다. 120-121줄의 `if 'inf' not in repr(changes) else json.dumps(...)` 와 139줄의 `json.dumps(...)` 는 `put`(46-47줄)이 dict 를 같은 `json.dumps` 로 바꾸므로 필요 없다.
  - `run_analysis_smoke.run(profile, seconds, output=None)` 의 `output` 은 넘기는 곳이 없다(154줄은 두 인자, `--output` 옵션 없음).
- 고칠 방법: `counting` 을 지우고 46줄을 `model.summary_prompt_tokens = lambda _prompt: 10 ** 9` 로 바꾼다. `completed(self, jid='job')` 로 줄이고 474줄은 `self.completed()`. 427줄 삭제, 120-121줄은 `self.assertCorrupt(valid_payload(**changes))`, 139줄은 dict 를 그대로 넘긴다. `run` 의 `output` 인자와 130줄의 `output or` 를 뺀다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(검사하는 조건은 그대로)
- 확인: `counting\(` 를 tests 에서 검색 → 정의와 46줄뿐. `self\.completed\(` 를 test_whitebox_core_store.py 에서 확인 → 423, 474, 488, 495, 539, 573, 613, 630줄 모두 인자가 없거나 `'e'`/`interval=1`. `run_analysis_smoke` import 검색 → 0건.
- 판정: 고칠 목록

#### H2b-010
- 분류: 2 중복 코드
- 위치: run_analysis_quality.py:103-137 ↔ backend/app/instance_lock.py:28-59
- 현재: `own_workspace` 가 앱의 인스턴스 잠금(`data/instance.lock`, Windows 는 `msvcrt.locking` 1바이트와 빈 파일에 `b'0'` 쓰기, 그 밖은 `fcntl.flock`)을 처음부터 다시 구현한다. 제품의 `instance_lock(folder)` 와 다른 것은 `data` 폴더를 만들어 주는 것과 실패 예외(`OSError` 대 `RuntimeError`)뿐이다.
- 고칠 방법: 본문을 `folder.mkdir(parents=True, exist_ok=True)` 뒤 `with instance_lock(folder): yield` 로 바꾼다(약 28줄 감소). 이중 잠금 예외가 `RuntimeError` 가 되므로 `test_analysis_model.py:339` 의 `assertRaises(OSError)` 를 같은 커밋에서 맞춘다.
- 위험도: 낮음 (`test_analysis_model.py:335-343` 이 잠금·이중 잠금·해제 뒤 재잠금을 검사한다)
- 동작 변경 가능성: 있음(수동 도구가 이중 실행 때 내는 예외 종류. 앱 동작은 그대로)
- 확인: `own_workspace` 를 앱 전체에서 검색 → 정의, run_analysis_quality.py:243, test_analysis_model.py:39·338·340·342.
- 판정: 고칠 목록

#### H2b-011
- 분류: 4 문제를 일으킬 수 있는 코드 (하드코딩된 경로, None 검사 누락)
- 위치: run_summary_quality.py:133-134 / run_pipeline_timing.py:174, 196, 200-201
- 현재:
  - 두 스크립트가 운영 DB 를 `ROOT / 'workspace/data/workspace.sqlite3'` 로 고정해 연다. 앱은 `SUBTITLE_WORKSPACE_ROOT` 로 작업 폴더를 옮길 수 있다(`Settings()` 가 읽는다. test_whitebox_core_config.py:165-169 가 그 동작을 검사). 작업 폴더를 옮긴 환경에서는 run_summary_quality 의 "운영 추론 중이면 시작하지 않는다" 확인이 없는 파일을 보고 그대로 통과하고(120-121줄 `if not database.exists(): return`), run_pipeline_timing 은 DB 를 열지 못한다. 133줄의 `Settings(root=ROOT)` 도 작업 폴더가 아니라 앱 폴더를 root 로 준다(스레드 수만 읽어 지금은 영향 없음).
  - run_pipeline_timing.py:174 는 경로를 `f'file:{source}?mode=ro'` 로 그대로 URI 에 넣는다. 경로에 `?`·`#`·`%` 가 있으면 다른 파일을 가리킨다. run_summary_quality.py:122 는 `database.as_uri()` 를 쓴다.
  - run_pipeline_timing.py:200-201: `--job` 이 없는 ID 면 `dict(None)` 에서 원인을 알 수 없는 `TypeError` 로 끝난다.
- 고칠 방법: 두 곳 모두 `Settings().data / 'workspace.sqlite3'` 를 쓴다(run_gpu_check.py:117 이 이미 `Settings()` 를 쓴다). 174줄은 `Path(source).as_uri() + '?mode=ro'`. 200줄은 행이 없으면 `parser.error('작업 ID 를 찾을 수 없습니다.')`.
- 위험도: 낮음 (수동 도구만 바뀐다. 자동 검사는 없다)
- 동작 변경 가능성: 있음(환경 변수로 옮긴 작업 폴더를 따르게 된다. 기본 위치에서는 같다)
- 확인: `workspace/data/workspace.sqlite3` 를 tests 에서 검색 → run_summary_quality.py:134, run_pipeline_timing.py:196 과 머리말.
- 판정: 고칠 목록

#### H2b-013
- 분류: 2 중복 코드 (다른 테스트 파일과 같은 검사)
- 위치: test_whitebox_core_main.py:213-222, 233-235 / test_whitebox_core_worker.py:173-175 / test_whitebox_core_config.py:56-57
- 현재: 단언 단위로 대조해 다른 파일이 이미 같은 동작을 검사하는 것 네 곳.
  - core_main `NoCallbackShutdownTests.test_launcher_without_callback`(종료 콜백 없는 서버의 종료 요청 503) ⊂ `test_server_shutdown.py:67-71`(같은 503 + capabilities 0 + shutdown_requested 미설정).
  - core_main `ShutdownTests.test_shutdown_once_then_block_writes`(첫 요청 202·콜백 1회, 두 번째 요청, 이후 쓰기 503, shutdown_requested) ≈ `test_server_shutdown.py:56-65`. core_main 에만 있는 단언은 두 번째 응답 본문 `{'stopping': True}` 하나다(저쪽은 상태 200 만 본다).
  - core_worker `LoadModelTests.test_inactive_model_rejected`(`load_model('qwen3-asr')` → DomainError) ⊂ `test_turbo_only.py:33-38`(지원 끝난 모델 세 개에 같은 단언). 거절은 `worker.py:353-354` 의 같은 분기이고 model_factory 유무와 무관하다.
  - core_config 56-57줄(`model_path('qwen3-asr')`·`('large-v3')` 가 None) ⊂ `test_turbo_only.py:27-28`. 같은 테스트의 58-60줄(보관된 Korean Turbo 저장소, 다른 모델의 저장소)은 다른 곳에 없다.
- 고칠 방법: `test_server_shutdown.py:63` 을 `self.assertEqual(response.json(), {'stopping': True})` 까지 보게 한 줄 보탠 뒤 core_main 의 `ShutdownTests`·`NoCallbackShutdownTests` 를 지운다(`ApiBase.callbacks`·`shutdown_callback` 훅은 쓰는 곳이 없어지므로 함께 정리). core_worker 173-175줄과 core_config 56-57줄을 지운다. 검사하는 동작이 줄지 않는 근거는 위 대응이다. `RemoteShutdownTests`(225-230, IP 가 아닌 주소 `'testclient'` → `main.py:441` 의 ValueError 분기)는 저쪽(`192.0.2.8`, 원격 IP 분기)과 다른 분기라 남긴다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(테스트 3개와 단언 2줄이 줄고 1줄이 는다)
- 확인: `server/shutdown` 을 main.py 에서 읽음(436-455줄: 두 번째 요청은 `{'stopping': True}` 200). `def load_model` 을 worker.py 에서 읽음(345-354줄). test_server_shutdown.py·test_turbo_only.py 전체를 읽고 대조.
- 판정: 고칠 목록

#### H2b-015
- 분류: 6 구조 문제 (스키마 열 순서와 손으로 만든 표에 묶인 테스트)
- 위치: 열 이름 없는 INSERT: test_whitebox_core_checkpoints.py:49, 108 / test_whitebox_core_store.py:304, 313, 385, 394, 578 / test_whitebox_core_worker.py:303 / test_whitebox_core_analysis2.py:116. 손으로 만든 표: test_whitebox_core_config.py:248, 257 / test_whitebox_core_store.py:344 / test_whitebox_core_worker.py:372-373, 391 / test_whitebox_core_analysis.py:77-78
- 현재:
  - `INSERT INTO inference_checkpoints VALUES (?,?,?)`, `recognition_originals VALUES ('a','[]')`, `reset_intents VALUES ('gone','deleting','{}',NULL)`, `revisions VALUES ('j',1,0,'not json')` 처럼 열 이름 없이 값을 넣는다. 제품 규칙은 "열은 추가만"인데, 열을 하나 더하면 동작과 상관없이 이 테스트들이 "N columns but M values" 로 깨진다.
  - `Store` 만 띄운 테스트가 서비스가 만드는 표를 `CREATE TABLE summary_runs (job_id TEXT, state TEXT)` 처럼 최소 열로 직접 만든다(같은 문장이 네 파일에 다섯 번). 제품 SQL 이 그 표의 다른 열을 읽기 시작하면 역시 동작과 무관하게 깨진다.
- 고칠 방법: INSERT 에 열 이름을 적는다. 최소 표 만들기는 공용 함수 하나(예: `tests/support` 의 `derived_tables(db, *names)`)로 모은다. 실제 스키마를 만드는 제품 함수로 바꿀 수 있는지는 summary_service·analysis_service·question_service 를 맡은 묶음과 확인한다.
- 위험도: 낮음(열 이름) / 중간(표 만들기 공용화)
- 동작 변경 가능성: 없음
- 확인: `INSERT (OR REPLACE )?INTO (inference_checkpoints|recognition_originals|reset_intents|revisions|...) ` 를 `tests/*.py` 에서 검색 → 12개 파일 30건, 그중 이 묶음 위 위치. `CREATE TABLE (summary_runs|analysis_runs|analysis_requests|question_runs)` 검색 → 위 위치와 test_whitebox_text.py:228.
- 판정: 고칠 목록

#### H2b-019
- 분류: 5 읽기 어려운 코드 (4.3 서식 위반)
- 위치: test_whitebox_core_main.py:117, 125, 275 / test_whitebox_core_worker.py:335 / 한 줄 def: test_whitebox_core_analysis.py:181, 186 · test_whitebox_core_checkpoints.py:310-311, 369, 374, 504 · test_whitebox_core_config.py:316-317 · test_whitebox_core_main.py:147 · test_whitebox_core_worker.py:206-208, 439-440, 442, 480-481 / test_whitebox_core_analysis.py:147-158 / test_whitebox_core_analysis2.py:309-312
- 현재:
  - `with A,              B:` 처럼 줄 이음이 사라지고 공백만 남은 한 줄짜리 with 문이 네 곳 있다(가장 긴 worker 335줄은 patch 세 개가 한 줄).
  - `def close(self): Gen.closed = True`, `def broken(**batch): raise RuntimeError('native')` 같은 한 줄 함수 본문이 약 20곳 있다(4.3 "한 줄 한 동작").
  - 영어 인라인 주석이 다섯 파일에 많이 남아 있다(예: `# Regression: ...`, `# already loaded`). 4.3 은 주석을 한글로 쓰게 하고, REFACTORING.md:54 의 8단계는 머리 설명만 한글로 바꿨다. 축약 이름 `bid`·`jid`·`rid`·`q`·`s`·`am`·`ae` 가 파일 전체에 쓰인다.
  - `test_snapshot_mismatches_fail_closed`(analysis 147-158)는 반복문 안에서 `self.setUp()` 을 다시 불러 임시 폴더와 patch 를 겹겹이 쌓는다. `test_changed_request_is_not_published`(analysis2 309-312)는 인자 두 개를 조건식 두 개로 엇갈려 만들어 어느 경우에 무엇이 바뀌는지 읽기 어렵다.
- 고칠 방법: with 문은 괄호 여러 줄 형태로, 한 줄 def 는 두 줄로 편다. `setUp` 재호출은 준비를 `fresh()` 로 빼거나 사례별 테스트 셋으로 나눈다. 309-312줄은 `(run, request)` 쌍 두 개를 명시한 목록으로 쓴다. 영어 주석·축약 이름은 파일을 고칠 때 함께 바꾼다(4.3 의 적용 범위는 "새로 쓰거나 고치는 코드").
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 해당 줄을 직접 읽음.
- 판정: 고칠 목록


### 묶음 I1: Playwright: 화면 전체 화이트박스

#### I1-001
- 분류: 6 구조 문제 (생성물 흔적, 원본 없음)
- 위치: bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:1-5283 (대표 흔적: 11-27, 65-74, 97, 164, 573-587)
- 현재: 파일 대부분이 "번들/축약본을 포매터로 다시 편" 모양이다. 쉼표로 이은 선언(`const fs = require(...),\n path = ...` 11-12, 25-26, 75-83), 객체 속성 한 줄씩 강제 줄바꿈, 한 글자 이름(`s`,`r`,`d`,`t`,`c`,`b`,`f`), `for (...) try {`(164), 문장으로 쓴 삼항(97). 예전에 끝에 417KB 인라인 소스맵이 붙어 있었고 "어떤 원본도 가리키지 않음"으로 지웠다(ENGINEERING 1028). 반면 한글 주석은 살아 있고, 나중에 더한 부분(756-772, 2114-2177, 4623-4671)은 사람이 쓴 압축 서식이라 한 파일에 서식이 둘이다.
- 고칠 방법: 이 파일을 원본으로 확정한다(다른 원본 없음). 통째 재서식은 하지 않고, I1-002 로 파일을 나눌 때 옮기는 테스트를 4.3 서식(한 줄 한 동작, 선언 하나씩, 의미 있는 이름)으로 맞춘다. 문서(ENGINEERING 4.2 또는 tests/README)에 "whitebox-frontend spec 은 손으로 관리하는 원본"이라고 한 줄 남긴다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: Glob `**/whitebox-frontend*` (저장소 루트) → 이 파일과 `.claude/worktrees/*/…/whitebox-frontend.spec.cjs` 사본 2개뿐. Glob `bangul-subtitle-windows/tests/*.{ts,mjs,js,map,cjs}` → `.ts`·`.mjs`·`.map` 없음. Grep `whitebox-frontend` 저장소 전체(node_modules 제외) → 빌드 스크립트·원본 경로 언급 없음.
- 판정: 고칠 목록(분할과 함께)

#### I1-002
- 분류: 6 구조 문제 (한 파일 5,283줄·테스트 33개)
- 위치: bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:138-5283, bangul-subtitle-windows/tests/playwright.config.cjs:5,20
- 현재: 화면 전 영역의 분기 검사가 한 파일·한 `for` 루프에 있다. 서버 종류(review·generation·history)도 섞여 있다.
- 고칠 방법: 화면 영역별 6개 파일로 나눈다(테스트 본문은 그대로 옮김, 파일 안 순서 유지 — I1-010 참고). 공용 부분(11-137)은 `tests/support/whitebox-page.cjs`(가칭)로 옮긴다.
  1. `whitebox-frontend-app.spec.cjs` (앱 골격: api·토큰·저장소·SSE·시작/종료): 139, 294, 1825, 2035, 2078, 2178, 4899, 5021, 5169
  2. `whitebox-frontend-generation.spec.cjs` (설정·업로드·생성 범위·제어, 서버 generation 전용): 358, 537, 716, 875, 961, 1131 (358-1407 연속 구간)
  3. `whitebox-frontend-review.spec.cjs` (자막 표시·플레이어·MP4·진행·파형·미리보기·테마·목록): 1408, 1596, 1908, 2217, 2304, 4366, 4502, 4856
  4. `whitebox-frontend-analysis.spec.cjs` (목차·전체 요약·문제): 263, 2114, 2390, 2736
  5. `whitebox-frontend-editor.spec.cjs` (구조 편집·재인식·용어 검토·사전 학습): 2989, 3392, 3625, 3828
  6. `whitebox-frontend-library.spec.cjs` (일괄 ZIP·기록 관리): 3942, 4209
  - 프로젝트 유지: `{name: 'whitebox-frontend', testMatch: /whitebox-frontend-[a-z]+\.spec\.cjs$/, timeout: 300000}`. 기존 `whitebox` 프로젝트 정규식 `/whitebox-(chapters|editor|navigation|shutdown|status|upload)\.spec\.cjs$/`은 `whitebox-frontend-editor.spec.cjs`에 맞지 않는다(`whitebox-` 바로 뒤가 `frontend-`). `--project whitebox-frontend` 명령과 문서의 프로젝트 이름은 그대로다.
  - 서버 캐시 `servers`를 support 모듈로 올리면 같은 worker 에서 파일 사이에 공유되므로, 각 파일 `afterAll`이 멈춘 서버를 캐시에서도 지워야 한다(또는 캐시를 파일마다 만드는 팩토리 `createHarness()`로 둔다 — 권장). 파일이 나뉘면 합성 서버 시작이 6회(3종×2테마)에서 14회 안팎으로 는다.
  - `.state/whitebox-frontend` 출력 폴더 이름은 그대로 둔다.
- 위험도: 중간 (테스트 순서·서버 공유가 바뀜, 문서의 건수·파일 이름 갱신 필요)
- 동작 변경 가능성: 없음(제품 코드 불변). 테스트 실행 시간이 서버 시작만큼 늘 수 있음.
- 확인: Grep `^  test\(\`` → 33건. Grep `whitebox-frontend` in `tests/playwright.config.cjs` → 5·20줄. ENGINEERING 1028·1044 는 "분할 spec 의 겹치는 단언 정리"를 하지 않기로 했을 뿐 이 파일의 분할은 다루지 않는다.
- 판정: 고칠 목록

#### I1-003
- 분류: 2 중복 코드 (파일 안에서 복사된 준비 코드)
- 위치: bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs (아래 줄 번호)
- 현재: 같은 준비·조작 코드가 테스트마다 복사돼 있다.
  1. `/api/config` 응답 고쳐 쓰기 4곳: 318-326(token), 1600-1611(ffmpeg), 2087-2096(필드 삭제), 4035-4046(ffmpeg, 1600 과 글자까지 같음)
  2. "GET 만 가로채 `r.fetch()` → json 수정 → fulfill" 4곳: 1416-1448, 3012-3031(둘 다 `review-b/subtitles`), 2307-2330, 5263-5270(둘 다 `/api/batches/<id>`)
  3. 가짜 SSE 응답 route 3곳: 1833-1840, 1916-1923, 5130-5136. SSE 를 204 로 끄는 route 4곳: 2331-2333, 4529-4531, 4880-4882, 5271-5273
  4. `page.__dialog = d => d.accept(); await page.locator('#cancel').click();` 13곳: 256, 1883, 2283, 2563, 2911, 3322, 3372, 3562, 3917, 4079, 4447, 4976, 5107
  5. textarea 값 대입 + `input` 이벤트 5곳: 3164-3170, 3205-3211, 3470-3476, 3504-3510, 4961-4967
  6. "`#start` 클릭 → `state.batch?.state === 'running' && !state.busy` 대기" 9곳: 698-699, 808-809, 849-850, 950-951, 994-995, 1109-1110, 1148-1149, 1198-1199, 1219-1220. "`#new-batch` 클릭 → 빈 상태 대기" 4곳: 133-134, 374-375, 554-555, 2288-2289
  7. "`#next`/`#previous` 클릭 → `state.selected === … && !state.loading` 대기" 7곳: 1449-1450, 2210-2211, 3325-3326, 3932-3933, 5064-5065, 5071-5072, 5089-5090
  8. 응답을 붙잡는 "gate" Promise 11곳: 2397+2449-2452, 2990-2998(둘은 `review-a/source` 로 같음), 3148-3150, 3523-3525, 3920-3922, 4148-4149, 4248-4251, 4339-4341, 4953-4956, 5022-5025, 5076-5078
  9. `window.fetch` 바꿔치기·복원 8곳: 213-223 과 4328-4335(요청 수 세기, 같은 코드), 1353-1376 과 1378-1401(상태 값과 부르는 함수만 다른 쌍둥이 블록), 2966-2977, 4176-4189, 5111-5120, 5149-5161
  10. 슬라이더: `level` 헬퍼 2벌(732-735, 977-980), 단계 이름 정규식 목록 4곳(780, 982, 4627, 부분 817·852), `.stage-slider-labels li` + hasText 클릭 12곳(805, 847, 913, 926, 941, 990, 1036, 1038, 1051, 1052, 1105 등)
  11. 구조 편집: `getByRole('button', {name: '구간 편집 실행 취소', exact: true})` 5곳(3047, 3086, 3090, 3190 + 3314-3315 은 aria-label 선택자), `.segment-menu` 안 버튼 클릭 10곳(3178, 3201, 3219, 3230, 3239, 3268, 3282, 3362, 3437, 3552), `.segment-dialog[open]` 선택자 문자열 약 40곳, `close`(3443-3446)는 `dialogButton('닫기')`(3041-3044)와 같은 일
- 고칠 방법: support 모듈(I1-002 의 `whitebox-page.cjs`)에 작은 함수로 둔다: `patchJson(page, pattern, mutate)`(1·2), `fakeEvents(page)`/`quietEvents(page)`(3), `discardDraft(page)`(4), `typeDraft(page, index, text)`(5), `startBatch(page)`·`newBatch(page)`(6, `freshUpload`가 `newBatch`를 씀), `selectJob(page, buttonId, jobId)`(7), `gate()`(8, `{wait, open}` 반환), 슬라이더·편집기 헬퍼는 해당 분할 파일 맨 위 지역 함수로(10·11). 9번은 "요청 수 세기" 한 벌만 헬퍼로 빼고 나머지는 그대로 둔다(각자 응답 조작이 다름).
- 위험도: 낮음 (테스트 자신이 검증)
- 동작 변경 가능성: 없음
- 확인: 위 줄 번호는 모두 읽으며 적은 것. Grep `page\.__dialog = d => d\.accept\(\);` -A1 → 17건 중 다음 줄이 `#cancel` 클릭인 것 13건.
- 판정: 고칠 목록

#### I1-004
- 분류: 2 중복 코드 (다른 spec 과 겹치는 헬퍼)
- 위치: bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:25, 52-63, 119, 121-131, 42-47
- 현재: (a) `fakeReview`(용어 검토 응답 `issues: []` 흉내)와 같은 코드가 다른 spec 9곳에 있다: editor-density:64, row-layout:55, whitebox-chapters:56, whitebox-editor:55·123·636, compare-structure:55, whitebox-navigation:54, whitebox-shutdown:82. (b) `step`(`/api/qa/generation-step` 호출)이 4벌: 이 파일 121-131·whitebox-status:82-83(둘 다 `page.request.post` + 토큰 헤더), generation-state:55-57·whitebox-upload:169(페이지 안 `api()` 한 줄). (c) 토스트 대기 `document.querySelector('#toast').textContent.includes(...)`가 generation-state:110·190·251, history:144 에 인라인. (d) `root` 계산(25)은 `support/server.cjs`가 이미 내보내는 `root`와 같은 값. (e) "mkdtemp → startServer → chromium.launch(channel chrome) → newContext → 테마 initScript → pageerror 수집" 뼈대가 spec 17개에 반복(Grep `chromium\.launch` 18곳).
- 고칠 방법: `tests/support/`에 `fakeReview`, `toast(page, text)`, `generationStep(page, mode)`(페이지 안 `api()` 한 줄 방식으로 통일 — 토큰·Origin 을 화면이 붙이므로 헤더 조립이 사라진다)를 두고 각 spec 이 require 한다. `root`는 `require('./support/server.cjs').root`를 쓴다. (e)는 다른 묶음(I 계열 spec 담당)과 함께 결정.
- 위험도: 중간 (여러 spec 파일에 걸침)
- 동작 변경 가능성: 없음
- 확인: Grep `issues: \[\]|generation-step|querySelector\('#toast'\)\.textContent\.includes` in `tests/*.spec.cjs` → 위 위치. `support/server.cjs:11,77` 이 `root`를 export.
- 판정: 고칠 목록(다른 spec 묶음과 조율). ENGINEERING 1044 가 미룬 것은 "겹치는 단언"이지 헬퍼가 아니다.

#### I1-005
- 분류: 2 중복 코드 (`open()`을 우회하는 세 테스트)
- 위치: bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:4503-4515·4532-4533, 4857-4869·4883-4884, 5170-5181·5191-5196
- 현재: 세 테스트가 `open()`을 쓰지 않고 `server()`·`browser.newContext`·`pageerror`·`fakeReview` route·테마 initScript·`goto`·준비 대기를 직접 반복한다. 이유는 (4502·4856) 움직임 허용 문맥(`reducedMotion: 'reduce'`와 `stillTransitions` 없이)이 필요해서, (5169) 첫 `goto` 전에 config 실패를 심고 준비 대기 없이 봐야 해서다. 이 세 테스트에는 `page.__dialog` 처리와 `setDefaultTimeout(15000)`이 없다.
- 고칠 방법: `open()`을 두 단계로 나눈다: `newPage(theme, {motion, viewport, deviceScaleFactor, storage})`(문맥·페이지·errors·dialog 처리·fakeReview)와 그 위의 `open()`(setup → goto → 준비 대기). 4502·4856 은 `open('review', theme, {motion: true, setup})`, 5169 는 `newPage`만 쓴다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(세 테스트에 dialog 기본 dismiss·기본 타임아웃 15초가 생기지만 dialog 가 뜨는 경로가 없다. 4577·4811·4820 의 `waitForFunction`이 기본 30초에서 15초로 줄어드는 점은 확인 필요 — 파형 디코딩을 기다리는 대기다)
- 확인: 위 구간과 65-118 을 대조해 읽음.
- 판정: 고칠 목록

#### I1-006
- 분류: 1 안 쓰는 코드
- 위치: bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:114-116, 3628·3649, 1773, 97
- 현재: (a) `open()`이 돌려주는 `dialog: fn => { page.__dialog = fn; }`(114-116)를 받는 테스트가 없다. 모든 테스트가 `page.__dialog = …`(31회, `page.__answer` 포함)을 직접 대입한다. (b) dictionary review 테스트의 `calls`(3628 선언, 3649 `calls++`)는 읽는 곳이 없다. (c) 1773 `renderState = ['down']`은 바로 다음 1774 route 가 같은 URL 을 덮어써 쓰이지 않는다. (d) 97 의 `v === null ? localStorage.removeItem(k)` 분기: `storage`에 null 을 넘기는 호출이 없다(1650-1652, 4054-4056 둘 다 문자열).
- 고칠 방법: (a) 반환 속성 `dialog`를 지우거나, 반대로 `page.__dialog` 직접 대입을 `dialog(fn)`으로 통일한다(Playwright Page 객체에 임의 속성을 붙이지 않는 쪽이 낫다 — I1-005 의 `newPage`가 `{onDialog}`를 돌려주게). (b)(c) 삭제. (d) 삼항을 `localStorage.setItem(k, v)` 한 줄로.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: Grep `^\s*dialog,?\s*$|\.dialog\(|\bdialog\(` → 0건, `\bdialog\s*[,}(:]|dialog: fn` → 114줄(정의)과 4209줄(제목)뿐. Grep `\bcalls\b` → 2745·2753·2983(다른 테스트의 배열, 쓰임)과 3628·3649(읽기 없음). Grep `__dialog|__answer` in `tests/*.cjs` → 이 파일 31건뿐. `storage:` 사용은 1650·4054.
- 판정: 고칠 목록

#### I1-007
- 분류: 4 문제를 일으킬 수 있는 코드 (실서버 SSE 가 살아 있는 채 `state`를 주입 — 경쟁)
- 위치: bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:1517-1541(특히 1524-1529), 1556-1563, 1570-1590, 2373-2384; 우회 흔적 1076-1078, 2100-2101, 2128-2130, 2331-2333, 4529-4531
- 현재: 합성 서버 SSE 는 약 1초마다 저장된 묶음을 보낸다(파일 주석 1076·2128). 테스트는 `page.evaluate`로 `state.batch`·`state.result`를 바꾸고 다시 그린 뒤 화면을 단언한다. 그 사이 SSE 메시지가 오면 `applyBatch`가 `state.batch`를 통째로 바꾸고(app.js:361), 선택 영상이 완료인데 `state.result`가 없으면 `loadResult`를 부른다(app.js:369·381-382).
  - 실제 경로: 1524-1528 에서 `state.result = null; renderResult()` 직후 1529 의 `'자막을 불러오고 있습니다'` 단언 전에 SSE 가 오면 결과를 다시 불러와 자막 행이 그려지고, 단언은 5초 뒤 실패한다(되돌아가지 않음). 1570-1574·1577-1582 의 `state.batch.jobs[1].state = …` 주입도 다음 SSE 에 덮인다. ENGINEERING 725·775·826·856·869 에 'review rendering' 테스트의 간헐 실패가 반복 기록돼 있다(원인 미확정으로 적혀 있음 — 이 경쟁이 그 원인이라고 확인한 것은 아니다).
  - 같은 문제를 막는 방식이 세 가지로 흩어져 있다: `toPass` 재시도(1556-1563), `state.source.close()`(1078, 2101, 2130), events route 를 204 로(2331, 4529, 4880, 5271).
- 고칠 방법: `open()`에 `events: false` 옵션(goto 전에 `**/api/batches/*/events` → 204)을 두고, `state`를 주입하는 테스트(1408, 2304, 2114, 1131 의 1272-1402 구간 등)가 그것을 쓴다. 204 면 `onerror` 재시도가 `api()` 확인 뒤 `connectEvents()`만 다시 부르고 `applyBatch`는 부르지 않는다(app.js:335-349). 그러면 1556-1563 의 `toPass` 감싸기와 1078·2101·2130 의 수동 `close()`를 지울 수 있다.
- 위험도: 중간 (1408 테스트는 1449 `#next` 뒤 실제 응답 흐름도 쓰므로, SSE 를 끈 뒤에도 앞부분이 통과하는지 실행해 봐야 함)
- 동작 변경 가능성: 없음(제품 코드 불변)
- 확인: `frontend/app.js` 302-390 을 읽어 `applyBatch` 동작 확인. Grep `state\.source` 사용 줄 1078·2101·2130·5141·5157.
- 판정: 고칠 목록

#### I1-008
- 분류: 4 문제를 일으킬 수 있는 코드 (고정 대기 뒤 "안 바뀜" 단언 — 느리면 헛통과)
- 위치: bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:508, 701, 1867, 2978, 3172, 3520, 3535, 3935, 4159, 4188, 4353, 4733, 5067, 5074, 5092, 5160
- 현재: `waitForTimeout`/`setTimeout` 고정 대기 20곳(Grep `waitForTimeout|setTimeout\(`) 중 위 16곳은 "늦은 응답이 도착했을 시간"을 어림한 것이다.
  - 대기 뒤 "그대로다"를 단언: 508(툴팁 유지), 701(작업 수 4), 1867(토스트 빈칸), 3172(상태 문구 유지), 3935(패널 숨김), 4159(회귀 F8 '취소됨' 유지), 4188(대화상자 안 열림), 4353(초점). 붙잡았던 응답이 그 시간 안에 처리되지 않으면 고쳐야 할 결함이 있어도 통과한다.
  - 대기만 하고 단언 없음: 4733(1.8초·0.4초 ×3), 5067, 5074, 5092, 2978, 5160. 끝의 `errors` 빈 배열만 본다.
  - 요청이 나갔기를 기다림: 3520, 3535.
  - 남기는 것: 1974(0.3초 간격으로 묶음을 보내는 것 자체가 검사 조건), 2246·2251(스냅숏이 같아질 때까지 도는 안정화 루프), 5144(I1-009).
- 고칠 방법: 붙잡은 응답이 실제로 끝난 것을 신호로 기다린다. 예: 4149-4160 은 `open()` 전에 `const settled = page.waitForResponse(/\/api\/batch-downloads\/T1$/)`를 걸고 `await settled` 뒤 한 번 더 `expect(...).toContainText('취소됨')`. 3172 는 `releaseReflow()` 전에 `page.waitForResponse('**/reflow')`. 3935 는 `hold()` 전에 `waitForResponse('**/dictionary-candidates')`. 3520·3535 는 `page.waitForRequest`로. 5067·5074·5092 도 같은 방식. 4733 은 `page.waitForResponse('**/waveform')`로 바꾸면 2.6초×2테마가 준다. 508 은 제품의 숨김 지연 값에 묶여 있어 그대로 둔다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: Grep `waitForTimeout|setTimeout\(` → 20건(줄 번호 위와 같음 + 1974, 2246, 2251, 5144).
- 판정: 고칠 목록

#### I1-009
- 분류: 4 문제를 일으킬 수 있는 코드 (시계·시점 의존 단언)
- 위치: bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:4534·4578, 4634-4635, 5137-5146
- 현재:
  - 4534 `t0 = Date.now()/1000 - 3700`(경과 01:01:40) → 4578 `/^경과 01:01:\d\d$/`. 그 사이 4577 이 파형 값 60 을 기다린다(파형은 자식 프로세스 디코딩이라 몇 초 걸린다고 2225 주석이 적음). 20초를 넘기면 01:02 가 되어 실패한다.
  - 4634 `started: Date.now()/1000 - 10`(+누적 2초) → 4635 `/^1[23]초$/`. Node 에서 시각을 잰 뒤 화면이 그릴 때까지 2초 안이어야 한다.
  - 5141-5145: 메시지를 넣고 500ms 뒤 `Boolean(state.result)`를 본다. 실제 서버에서 자막을 받아 오는 시간이 500ms 를 넘으면 false 로 실패한다.
- 고칠 방법: 4534 는 `- 3665`(01:01:05, 여유 55초)로. 4635 는 `/^1[2-9]초$/`. 5137-5146 은 `evaluate`에서 메시지만 넣고 `await page.waitForFunction(() => Boolean(state.result))`.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 해당 줄을 읽음. 부하에서 시점 검사가 흔들린다는 기록은 ENGINEERING 1058.
- 판정: 고칠 목록

#### I1-010
- 분류: 4 문제를 일으킬 수 있는 코드 (테스트 사이 서버 상태 공유 — 순서 의존)
- 위치: bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:27-41(서버 캐시), 708-710, 953-955, 1123-1125(뒷정리 주석), 3810, 3861-3866(3880·3904·3913·3931), 4959, 4984
- 현재: 같은 테마의 테스트들이 합성 서버 하나(kind:theme)를 이어 쓴다. generation 서버는 "다음 검사가 '앞 작업 대기'에 걸리지 않도록" 테스트 끝에서 묶음을 끝내야 한다(주석 708, 953, 1123). review 서버는 3810(용어 교정 저장), 3880~3931(`saveEdit` 4회), 4959·4984 가 `review-a` 자막을 실제로 저장한다. 3625 테스트는 첫 자막들에 '작업'·'장비'가 있다고 가정하므로(3701-3704, 3708), 3828(첫 자막을 '학습 … 저장'으로 덮음)이나 4899 가 먼저 돌면 실패한다. 중간에 실패한 테스트가 뒷정리를 못 하면 뒤 테스트가 연쇄로 실패한다.
- 고칠 방법: I1-002 분할 때 (a) 저장하는 테스트(3625, 3828, 4899)는 `server(kind, theme, 'own')`처럼 전용 서버를 쓰게 하거나, (b) 최소한 "같은 파일 안 순서를 바꾸지 말 것"과 이유를 support 모듈 주석에 적는다. generation 테스트의 뒷정리(`step(page, url, 'fail'|'complete')`)는 `try` 본문 끝이 아니라 `finally`로 옮겨 실패해도 서버를 비우게 한다.
- 위험도: 중간
- 동작 변경 가능성: 없음
- 확인: 30-41 의 캐시 키가 `kind + ':' + theme`뿐임을 확인. 저장 경로는 `#save` 클릭 줄(Grep 으로 본 `#save` 5곳: 3810, 3864, 4940, 4959, 4984 — 4940 은 조합 중이라 저장되지 않음).
- 판정: 고칠 목록(분할과 함께)

#### I1-012
- 분류: 5 읽기 어려운 코드 (너무 긴 테스트)
- 위치: bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs: 2989-3391(403줄), 4502-4855(354), 2390-2735(346), 1131-1407(277), 3942-4208(267), 2736-2988(253), 3392-3624(233), 1596-1824(229), 3625-3827(203) 외
- 현재: 테스트 하나가 한 페이지에서 5~8개 주제를 차례로 검사한다(제목에 쉼표로 나열). 앞에서 실패하면 뒤 검사가 가려지고, 실패 줄만으로 어느 주제인지 알기 어렵다(ENGINEERING 856: "보고된 줄 번호가 다른 검사를 가리켜 어느 단계인지 확정하지 못했다"). 줄 수의 상당 부분은 I1-001 의 속성 한 줄씩 서식 탓이다.
- 고칠 방법: 테스트를 쪼개지 않고(서버·페이지 준비 비용, I1-010 의 순서 의존) 본문의 주제 주석 단위를 `await test.step('주제', async () => { … })`로 감싼다. Playwright 내장 기능이라 의존성 추가가 없고 리포터에 실패한 단계 이름이 찍힌다. 이미 주제마다 한글 주석이 있어(예: 3055, 3175, 3198, 3215, 3238, 3265, 3306, 3324, 3360, 3374) 그대로 단계 이름으로 쓴다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 줄 범위는 Grep `^  test\(\`` 의 시작 줄 차이로 계산.
- 판정: 고칠 목록

#### I1-013
- 분류: 5 읽기 어려운 코드 (낡은 제목·주석, 꼬인 단언)
- 위치: bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:2304, 2736, 2828·2835, 4194-4203, 5093-5097, 4626-4627, 751·756
- 현재:
  - 2304 제목의 "brand easter egg": 본문(2304-2389)에 브랜드 관련 동작이 없다.
  - 2736 제목의 "legacy text": legacy 요약 경로는 2026-11-02 에 지웠고(2925 주석) 지금은 "보이지 않는다"만 본다.
  - 2828 의 기대 문구 `'전체 요약 작성하고 있습니다.'`(조사 빠짐)를 2835 가 삼항으로 `'전체 요약을 작성하고 있습니다.'`로 되돌린다. 표의 값을 처음부터 올바로 적으면 삼항이 필요 없다.
  - 4194 주석 "다른 묶음 작업의 상태 줄과 영상 이름이 있는 실패 작업의 상태 줄"과 달리 4195-4203 은 `BatchDownloadUI.update()`를 부르고 `#batch-download-wrap`이 보이는지만 본다.
  - 5093 주석 "이동 보호: 잘못된 id, 없는 목차"와 달리 5094-5097 은 `#analysis-cancel`의 `onclick()`을 부르고 `true`를 돌려줄 뿐이다.
  - 4626 주석 "4단계 판정 … 내용 요약"인데 4627 은 문제 생성까지 5줄을 단언한다.
  - 751 주석("채움은 TDS blue-500")은 756 주석(그라데이션)으로 대체됐는데 남아 있다.
- 고칠 방법: 제목에서 "and brand easter egg"·"legacy text"를 빼거나 현재 내용에 맞춘다(제목은 문서 ENGINEERING 여러 곳이 인용하므로 앞부분 낱말은 유지: 'review rendering', 'MP4 render polling', 'output stage slider', 'chapters panel', 'batch ZIP', 'theme switch' 등). 2828 문구를 고치고 2835 삼항 삭제. 나머지 주석은 실제 코드에 맞게 고친다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: Grep `easter|brand` (-i) in `frontend/*.{js,html}` → index.html 77-79 의 정적 로고 마크업뿐, JS 0건. 나머지는 해당 줄을 읽음.
- 판정: 고칠 목록

#### I1-014
- 분류: 5 읽기 어려운 코드 (4.3 서식 위반, 이름 가림)
- 위치: bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs 전반. 대표: 32, 49-50, 97, 164, 252, 270, 562, 824-829, 1853, 1873, 1972, 2236, 2253, 2265, 2402, 2426, 3660-3666, 4148, 3433
- 현재: 한 줄 `if`/`for` 본문, 쉼표 선언, 한 글자 이름(route 콜백 `r`, 응답 `d`/`c`/`b`, 요소 `e`/`t`, `f = window.fetch` 등)이 파일 전체에 있다. 4148 `let open;`은 같은 파일의 `open()`(65)을 테스트 안에서 가린다(그 뒤 그 테스트에서 `open()`을 쓰면 오류). 3433 `open1`은 "구간 다시 인식 대화상자 열기"인데 이름으로 알 수 없다. 2265 는 한 줄에 `for`+`if`+`push`+`map`+`filter`+`join`.
- 고칠 방법: I1-002 로 옮길 때 파일 단위로 맞춘다. 최소한 4148 `open` → `releasePoll`, 3433 `open1` → `openClipRetry`, route 콜백 `r` → `route`, `f` → `realFetch`. 통째 재서식만을 위한 커밋은 만들지 않는다(diff 5천 줄).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 해당 줄을 읽음. 기준은 ENGINEERING 199-206.
- 판정: 고칠 목록(분할과 함께)


### 묶음 I2: Playwright·Node: 나머지 spec과 단위 검사

#### I2-001
- 분류: 4 문제를 일으킬 수 있는 코드(정리하지 않는 임시 폴더)
- 위치: 합성 서버 작업 폴더를 만드는 20곳 전부. `stage-slider-geometry.spec.cjs:38`(`.state/stage-geometry-XXXXXX`), `compare-structure:22-26`, `editor-density:37-38`, `generation-state:23-27`, `history:38-39`, `light-sidebar:36-37`, `row-layout:24-28`, `theme-polish:36-37`, `theme:38-42`(`serve`), `web_design:36-40`(`serve`), `whitebox-batch:24-28`, `whitebox-chapters:23-27`, `whitebox-editor:27-33, 91-95, 608-614`, `whitebox-navigation:22-26`, `whitebox-shutdown:22-26`, `whitebox-status:22-26`, `whitebox-upload:24-28, 154-156`. 지우지 않는 쪽: `support/server.cjs:64-75`(`stopServer`)
- 현재: spec 마다 `fs.mkdtempSync(...)` 또는 `'fixture-' + Date.now()` 로 서버 작업 폴더(합성 `review.mp4`, SQLite, `server.log`)를 만들고 `startServer` 에 넘긴다. `stopServer` 는 프로세스를 죽이고 로그 파일만 닫으며, `server.cjs:28` 주석대로 폴더는 "호출자가 만든" 것이라 손대지 않는다. 호출자도 `finally` 에서 `browser.close()`·`stopServer()` 만 부른다. 그래서 실행할 때마다 폴더가 하나씩 남는다. `stage-geometry-*` 만 `.state/` 바로 아래에 생겨 눈에 띄었을 뿐 모든 spec 이 같다. 덧붙여 `stage-slider-geometry:38` 은 `.state/` 가 없으면(`mkdirSync` 없음) `ENOENT` 로 죽고 `BANGUL_APP_ROOT` 도 따르지 않는다(다른 spec 은 `mkdirSync(out, {recursive: true})` 를 먼저 한다).
- 고칠 방법: (1) `support/server.cjs` 에 `startFixture(script, {polls})` 를 더해 `path.join(root, '.state/test-fixtures')` 를 `mkdirSync(recursive)` 한 뒤 그 아래 `mkdtempSync(script + '-')` 로 폴더를 만들고 `startServer` 를 부르게 한다(스크린숏·`report.json` 을 쓰는 `out` 폴더는 지금 자리 그대로). (2) `playwright.config.cjs` 에 `globalSetup` 하나를 두어 실행을 시작할 때 `.state/test-fixtures` 를 `fs.rmSync(..., {recursive: true, force: true})` 로 비운다. 끝날 때가 아니라 시작할 때 지우면 `proc.kill()` 직후 Windows 가 파일을 잡고 있는 문제를 피하고, 실패한 실행의 `server.log` 도 다음 실행 전까지 남는다. (3) 20곳의 `mkdirSync`+`mkdtempSync`+`startServer` 를 `startFixture` 한 줄로 바꾸고 `dir` 대신 `server.dir` 을 쓴다(이미 `stage-slider-geometry:113` 이 그렇게 쓴다). 이미 쌓인 폴더는 Git 밖이므로 8.5 7단계처럼 따로 한 번 지운다(사용자 결정).
- 위험도: 낮음(테스트 준비 코드만 바뀐다. 한계: Playwright 를 두 터미널에서 동시에 돌리면 나중 실행의 `globalSetup` 이 먼저 실행의 폴더를 지운다. 지금은 `workers: 1` 이고 동시 실행 안내가 없다)
- 동작 변경 가능성: 없음(검사 내용 불변. 디스크에 남는 것만 달라진다)
- 확인: Glob `.state/stage-geometry-*/server.log` → 91개. Glob `.state/**/server.log` → 2,124개(spec 별 `fixture-*`·`run_*_browser-*`·`undo-*`·`find-*`·`queue-*`, I1 의 `whitebox-frontend/*` 포함). `rmSync|rmdirSync|fs\.rm\(|unlinkSync` 을 `tests/*.cjs` 에서 검색 → `integration_real.cjs:386` 1건(파형 파일)뿐. `.gitignore:3` 이 `.state/` 를 제외한다.
- 판정: 고칠 목록

#### I2-002
- 분류: 4 문제를 일으킬 수 있는 코드(시점 의존 단언)
- 위치: stage-slider-geometry.spec.cjs:191-209
- 현재: `setOutputStage(...)` 뒤 `requestAnimationFrame` 두 번을 기다린 다음 `element.getAnimations()` 에 `cx`·`width` 전환이 "아직 돌고 있는지"를 읽는다. 전환 길이는 `frontend/workspace-shell.css:503` 의 `--stage-move: 360ms` 다. CPU 가 차서 두 프레임이 360ms 를 넘기면 전환이 이미 끝나 배열이 비고 `toContain('cx')` 가 실패한다. 8.6 단계 5 표가 기록한 "부하에 따라 흔들린다"가 이 경로다.
- 고칠 방법: 순간 상태를 읽지 말고 전환이 "시작된 사실"을 기록한다. `page.evaluate` 안에서 `setOutputStage` 를 부르기 전에 손잡이·채움에 `transitionrun` 수신기를 달아 `event.propertyName` 을 모으고, 두 프레임 뒤 그 목록에 `cx`·`width` 가 있는지 본다. `transitionrun` 은 전환이 만들어질 때 한 번 발생하므로 프레임이 늦어도 결과가 같다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(같은 사실을 시점과 무관하게 확인한다)
- 확인: `--stage-move:[^;]*;` 을 `frontend/*.css` 에서 검색 → `workspace-shell.css:503` `360ms var(--stage-spring)`. `docs/ENGINEERING.md:1058` 이 단독 재실행 3회 통과·전체 실행 1회 실패를 기록.
- 판정: 고칠 목록

#### I2-003
- 분류: 4 문제를 일으킬 수 있는 코드(고정 대기)
- 위치: (가) theme.spec.cjs:225, 253, 384 / theme-polish.spec.cjs:155 (나) theme.spec.cjs:299 (다) theme-polish.spec.cjs:126 (라) light-sidebar.spec.cjs:163, 166
- 현재: (가) 테마 버튼을 누른 뒤 `sleep(200)`·`sleep(210)`·`waitForTimeout(210)` 으로 기다린다. 기다리는 대상은 `frontend/theme.js:18` 의 `THEME_SWITCH_MS = 180`(`.theme-changing` 을 떼는 타이머)인데 값이 숫자로만 맞춰져 있고 여유가 20~30ms 다. 브라우저 타이머가 그만큼 밀리면 `theme.spec.cjs:226` 의 `!classList.contains('theme-changing')` 단언이 실패한다. theme-polish 에서는 3개 화면 폭 × 7개 상태 × 2개 테마 = 42번 × 210ms 가 고정으로 든다. (나) 재생 시간이 늘었는지 보려고 250ms 를 잔다. (다) 화면 상태를 만든 뒤 hover 전환이 끝나길 220ms 기다린다(21번). (라) `stillTransitions(c)`(`light-sidebar:55`)로 전환을 꺼 둔 문맥인데 hover·press 뒤 180ms 를 기다린다. 같은 조건의 `generation-state:128-133`·`theme.spec.cjs:486-490` 은 기다리지 않고 바로 색을 읽는다.
- 고칠 방법: (가) `await page.waitForFunction(() => !document.documentElement.classList.contains('theme-changing'))` 로 바꾼다(theme-polish 는 `ready`/테마 전환 뒤 공용 한 줄). (나) `await page.waitForFunction(before => document.querySelector('#review-video').currentTime > before, 저장한 시각)`. (다) `stage-slider-geometry:119` 가 이미 쓰는 "끝이 있는 애니메이션이 모두 끝났는가"(`document.getAnimations()`) 대기를 `support/` 로 옮겨 같이 쓴다. (라) 두 줄을 지운다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(검사 조건은 같고 기다리는 방법만 바뀐다)
- 확인: `waitForTimeout|sleep\(|setTimeout\(` 을 I2 파일에서 검색 → theme 8곳, theme-polish 2곳, light-sidebar 4곳, web_design 1곳, server.cjs 1곳(폴링), integration_real(수동 폴링). `theme-changing|setTimeout` 을 `frontend/theme.js` 에서 검색 → 84·87줄.
- 판정: 고칠 목록

#### I2-005
- 분류: 1 안 쓰는 코드
- 위치: web_design.spec.cjs:409-417
- 현재: `finally` 에서 서버마다 `fetch(url + '/api/qa/shutdown', {method: 'POST'})` 를 보내고 400ms 를 기다린 뒤 `stopServer` 를 부른다. 이 요청에는 `X-Workspace-Token` 이 없어 `backend/app/main.py:253-261`(`SecurityGuard._rejection`: 쓰기 요청은 토큰이 다르면 403)에서 항상 거절된다. `fetch` 는 403 에 예외를 던지지 않으므로 조용히 지나가고, 서버는 결국 `stopServer` 의 `proc.kill()` 로 끝난다. 남는 효과는 0.8초 대기뿐이다. 다른 spec 17개는 `stopServer` 만 부른다.
- 고칠 방법: 409-417줄을 `for (const server of servers) stopServer(server);` 로 줄인다(`theme.spec.cjs:534` 와 같은 모양).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `qa/shutdown` 을 앱 폴더 `*.{py,cjs,js}` 에서 검색 → 부르는 곳은 `web_design.spec.cjs:411` 하나, 정의는 `run_review_browser.py:68`·`run_analysis_browser.py:90`·`run_waveform_browser.py:70`. `main.py:253-264` 를 읽어 토큰 검사가 모든 쓰기 요청에 걸리는 것을 확인.
- 판정: 고칠 목록

#### I2-006
- 분류: 1 안 쓰는 코드
- 위치: whitebox-status.spec.cjs:64 / theme.spec.cjs:267-268 / theme-polish.spec.cjs:227-229 / support/server.cjs:29, 32, 34, 42
- 현재: (가) `geometry.color` 를 계산하지만 67-68줄은 `sameRow`·`rightAligned` 만 쓴다. (나) "비동기 대체 확인도 수락한다"며 `#cancel` 이 보이면 한 번 더 누르는데, 취소 처리기(`frontend/transcript.js:437-444`)는 내장 `confirm` 뒤 같은 호출 안에서 `state.editing = false` 와 `renderResult()` 까지 끝내므로 두 번째 클릭은 일어나지 않는다. (다) 문맥을 이미 `reducedMotion: 'reduce'`(54줄)로 만들었는데 `emulateMedia({reducedMotion: 'reduce'})` 를 다시 부른다. (라) `startServer` 의 `port` 인자와 돌려주는 `server.port` 를 쓰는 곳이 없다.
- 고칠 방법: (가) `color` 줄 삭제. (나) 267-268줄 삭제. (다) 227-229줄 삭제. (라) `port` 인자·필드와 29줄 설명을 지우고 `const serverPort = await freePort()` 로 둔다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `server\.(port|dir|log|proc)\b|\.port\b` 을 `tests/*.cjs` 에서 검색 → `server.port` 참조 0건(`probe.address().port` 만). `freePort|port:` 검색 → `startServer` 에 `port` 를 넘기는 호출 0건. `confirm\(` 을 `frontend/*.js` 에서 검색 → `transcript.js:438` 내장 confirm.
- 판정: 고칠 목록

#### I2-007
- 분류: 2 중복 코드
- 위치: 준비 코드가 spec 마다 복사돼 있다.
  - 앱 루트 상수 `root`(16곳): compare-structure:20, editor-density:20, generation-state:21, history:21, light-sidebar:19, row-layout:21, theme-polish:20, theme:21, web_design:21, whitebox-batch:22, -chapters:21, -editor:23, -navigation:20, -shutdown:20, -status:20, -upload:22. 같은 값을 `support/server.cjs:11, 77` 이 이미 내보낸다.
  - 작업 폴더 만들기 + `startServer`(20곳, I2-001 의 위치). `theme:38-48` 과 `web_design:36-46` 의 `serve(name)` 은 글자까지 같다.
  - `chromium.launch({channel: 'chrome', headless: true})` + 1440×900 페이지 + `page.on('pageerror', ...)` + `finally { browser.close(); stopServer() }`(20곳)
  - 용어 검토 대체 응답 `**/api/videos/*/review`(9곳): compare-structure:48-59, editor-density:57-68, row-layout:48-59, whitebox-chapters:49-60, -editor:50-58, 116-127, 631-639, -navigation:47-58, -shutdown:75-86
  - 모델을 모두 준비됨으로 바꾸는 `**/api/config` 대체(3곳): light-sidebar:56-64, theme:150-158, web_design:66-74
  - 테마 지정 3가지 방식: `localStorage 'bangul-ui-theme'` 초기 스크립트 + `data-theme` 확인(10곳: whitebox-batch:50·53, -chapters:61·64, -editor:59, 128·131, 647, -navigation:59·62, -shutdown:87·90, -status:47·50, -upload:58·61, history:71-80), "다르면 `#theme-toggle` 클릭"(7곳: editor-density:96, generation-state:94, light-sidebar:111, 214, theme-polish:154, theme:308, 466), `documentElement.dataset.theme` 직접 대입(3곳: stage-slider-geometry:117, compare-structure:175-177, row-layout:67-71)
  - `/api/qa/generation-step` 호출(3곳, 방식 2가지): generation-state:55-61, whitebox-upload:169(`api()`), whitebox-status:82-90(`page.request` + 토큰)
- 현재: 서버·브라우저·페이지를 여는 20~30줄이 spec(일부는 test)마다 반복된다. I1 의 `whitebox-frontend.spec.cjs` 는 같은 일을 파일 안 헬퍼로 이미 정리해 두었다: `server(kind, theme)`(30-41), `fakeReview`(52-63), `open(kind, theme, {setup, ready, viewport, storage})`(65-118), `step`(121-131), `freshUpload`(132~).
- 고칠 방법: `whitebox-frontend.spec.cjs` 의 `fakeReview`·`open`·`step` 을 `tests/support/app.cjs` 로 옮기고(I1 파일도 거기서 가져온다) I2 의 spec 이 그것을 쓴다. `root` 는 `require('./support/server.cjs')` 에서 받는다. 최소 묶음은 ① `root` 가져오기 ② `startFixture`(I2-001) ③ `stubReview(target)` ④ `allModelsAvailable(context)` ⑤ `useTheme(target, theme)`(초기 스크립트 방식) 다섯 개다. 화면 버튼으로 테마를 바꾸는 것 자체를 검사하는 theme·theme-polish·generation-state 의 토글 클릭은 그대로 둔다. `reducedMotion: 'reduce'` 는 프런트에 `prefers-reduced-motion` 규칙이 없어(아래 확인) 지금은 아무 효과가 없으므로, 공용 헬퍼에는 넣지 말고 "동작 줄이기에서도 움직인다"를 단언하는 곳(theme-polish:227-230, light-sidebar:305-320, stage-slider-geometry:192)에만 남긴다.
- 위험도: 중간(spec 18개에 걸친다. 단언은 건드리지 않고 Playwright 실행으로 덮인다)
- 동작 변경 가능성: 없음
- 확인: `BANGUL_APP_ROOT` 검색 → 위 16곳 + `server.cjs:11` + `whitebox-frontend.spec.cjs:25`. `dictionary_version: 'qa'` 검색 → I2 12곳(빈 응답 9 + 사전 제안용 3) + whitebox-frontend 3곳. `require\('\./support` 검색 → 19개 spec 모두 `{startServer, stopServer}` 만 꺼내 쓰고 `root`·`freePort` 를 가져오는 곳은 없다. `prefers-reduced-motion` 을 `frontend/*.{css,js,html}` 에서 검색 → 0건.
- 판정: 고칠 목록

#### I2-008
- 분류: 2 중복 코드
- 위치: editor-density:23-31, 236-250 / history:25-32, 192-204 / light-sidebar:22-31, 338-352 / theme-polish:23-31, 245-258 / theme:25-37, 524-540 / web_design:27-35, 394-406
- 현재: 여섯 spec 이 같은 "실패를 모았다가 끝에 한 번 던지기"를 각자 갖고 있다: `checks`·`failures`·`errors` 배열, `check(name, ok, detail)`, `finally` 에서 `report.json` 쓰기, `console.log({checks, failures})`, `failures.length` 면 `throw`. theme·web_design 은 이 배열이 모듈 최상위에 있어 test 를 하나 더 두거나 재시도를 켜면 앞 결과가 섞인다. web_design 만 보고서 전체(측정값 포함)를 표준 출력에 찍는다(405줄).
- 고칠 방법: `tests/support/report.cjs` 에 `collector(out)` 하나를 둔다. 돌려주는 값은 `{check, errors, extra, finish()}` 이고 `finish()` 가 `report.json` 을 쓰고 개수를 찍고 실패면 던진다. 배열은 test 안에서 만든다. spec 마다 다른 보고서 항목(`measurements`·`contrast`·`metrics`·`assets`)은 `extra` 로 넘긴다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(실패 문구가 spec 마다 조금 다른 것은 하나로 맞춰진다. 실패 문구를 읽는 코드는 없다)
- 확인: `failures.length` 를 I2 파일에서 눈으로 대조(여섯 곳의 끝 블록). `report.json` 을 읽는 코드를 `tests/`·`docs/` 에서 찾지 못했다(사람이 보는 산출물).
- 판정: 고칠 목록

#### I2-009
- 분류: 2 중복 코드
- 위치: light-sidebar:72-77 / theme:54-93, 504-509 / web_design:153-194
- 현재: WCAG 명암비 계산(`rgb`·`lum`·`ratio`)이 네 번 적혀 있다. 화면의 모든 글자를 훑는 검사는 `theme.spec.cjs:54-93`(`audit`)과 `web_design.spec.cjs:153-194` 가 거의 같은 40줄이다. 차이는 제외 선택자뿐이다(theme 는 `:disabled`·`.review-backdrop`·`opacity 0` 도 제외, web_design 은 `button:disabled`).
- 고칠 방법: `tests/support/contrast.cjs` 에 `page.evaluate` 로 넘길 수 있는 자립 함수 `auditContrast(excludeSelector)` 와 `contrastRatio` 를 두고 세 spec 이 가져다 쓴다. 제외 선택자는 인자로 받아 두 검사의 대상 집합을 지금과 같게 둔다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(제외 선택자를 인자로 유지할 때)
- 확인: `lum = c =>` 를 I2 파일에서 눈으로 대조 → 위 네 곳.
- 판정: 고칠 목록

#### I2-011
- 분류: 2 중복 코드
- 위치: whitebox-editor.spec.cjs 안: 행 메뉴를 열고 항목 누르기 10회(141-145, 168-172, 180-184, 192-196, 207-211, 223-227, 318-322, 345-349, 416-420, 472-476), `'확인하고 초안에 적용'` 누르기 9회(66, 161, 174, 203, 213, 249, 341, 366, 463), 분할 대화상자 채우기 3회(146-163, 233-251, 477-490). 같은 분할 절차가 whitebox-chapters:88-113, compare-structure:76-94 에도 있다.
- 현재: 버튼 한 번 누르는 동작이 4~5줄(역할·이름·exact)로 풀려 반복되어, 515줄짜리 test 에서 실제 시나리오가 잘 보이지 않는다.
- 고칠 방법: 파일 위쪽에 지역 헬퍼 셋을 둔다: `menuAction(row, name)`(요약 클릭 + 이름으로 버튼 클릭), `applyDraft(page)`, `splitAt(page, offset, stamp)`(선택 위치 지정 + 시각 입력 + 미리보기). I2-007 의 `support/app.cjs` 를 만들면 거기에 두고 whitebox-chapters·compare-structure 도 쓴다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `확인하고 초안에 적용|\.segment-menu summary` 을 I2 파일에서 개수 검색 → whitebox-editor 19, whitebox-chapters 2, compare-structure 1.
- 판정: 고칠 목록

#### I2-012
- 분류: 2 중복 코드
- 위치: test_frontend_values.cjs:29-43 ↔ test_waveform_timing.cjs:17-27 / integration_real.cjs:100-109 ↔ support/server.cjs:14-23
- 현재: (가) 프런트 소스에서 `function 이름(` 선언을 중괄호 수로 잘라 내는 `declaration` 이 두 Node 검사에 따로 있다(인자 모양만 다르다). (나) 빈 포트를 받는 `freePort` 가 `integration_real.cjs` 에 한 번 더 있다. `server.cjs` 는 이것을 내보내지만 가져다 쓰는 곳이 없다.
- 고칠 방법: (가) `tests/support/extract-function.cjs` 에 `declaration(source, name)` 하나를 두고 두 검사가 쓴다(`test_frontend_values` 는 `sources.find(...)` 로 소스를 고른 뒤 넘긴다). 주의 문구(문자열 안의 중괄호에 약함)는 한 곳에만 남긴다. (나) `integration_real.cjs` 에서 `const { freePort } = require('./support/server.cjs')` 로 바꾸고 100-109줄을 지운다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `freePort` 를 `tests/*.cjs` 에서 검색 → 정의 2곳(server.cjs:14, integration_real.cjs:100), 호출 2곳(server.cjs:34, integration_real.cjs:113).
- 판정: 고칠 목록

#### I2-013
- 분류: 5 읽기 어려운 코드(너무 긴 test)
- 위치: whitebox-editor.spec.cjs:90-604(515줄, test 하나) / theme.spec.cjs:94-541(448줄) / web_design.spec.cjs:47-419(373줄) / light-sidebar.spec.cjs:21-353(333줄) / generation-state.spec.cjs:22-264(243줄) / theme-polish.spec.cjs:22-259(238줄) / editor-density.spec.cjs:22-251(230줄) / compare-structure.spec.cjs:21-222(202줄) / history.spec.cjs:24-205(182줄)
- 현재: spec 하나가 test 하나이고 그 안에 열 가지 안팎의 시나리오가 이어진다. `expect` 를 쓰는 whitebox-editor·generation-state·compare-structure 는 첫 실패에서 멈춰 뒤 시나리오 결과를 알 수 없고, 실패 줄 번호만으로 어느 시나리오인지 찾아야 한다. whitebox-editor 의 긴 test 는 분할·병합 → 저장 실패 → 대조 → CC → 다운로드 5종 → 일괄 ZIP → 시간 수정·추가 → 구간 다시 인식 → 이모지 분할 → 사전 학습이 한 줄기다.
- 고칠 방법: 상태를 바꾸지 않는 가장 작은 방법은 시나리오 묶음을 `await test.step('이름', async () => { ... })` 로 감싸는 것이다(보고서에 단계 이름이 나오고 순서·공유 상태는 그대로). 자연스러운 경계는 이미 코드에 있다: whitebox-editor 는 새로고침 지점(267, 376줄)과 주석 줄(137, 315, 378, 411, 507), theme 는 `ready(page, servers[n].url)` 지점(203, 269, 283, 306, 429, 465), web_design 은 233·260·338·364줄. 그다음 단계로 `test.describe.serial` 분리를 할 수 있지만 앞 시나리오가 만든 저장 상태에 기대는 구간이 있어 따로 판단한다.
- 위험도: 낮음(`test.step` 감싸기) / 중간(test 분리)
- 동작 변경 가능성: 없음
- 확인: 줄 범위는 읽은 줄 번호 그대로다.
- 판정: 고칠 목록(`test.step` 감싸기까지. test 분리는 8.6 "단계 5에서 하지 않은 것" `docs/ENGINEERING.md:1104` 의 테스트 정리 후보에 해당)

#### I2-015
- 분류: 5 읽기 어려운 코드(4.3 서식)
- 위치: test_quality_garbled.cjs:1-17
- 현재: 파일 머리 설명이 없고 공백 없이 붙여 쓴 서식이다(`const assert=require(...)`, 한 줄 `for(...)assert.equal(...)`, 한 글자 이름 `c`·`r`). 나머지 Node 검사 3개(`test_find_replace`·`test_frontend_values`·`test_waveform_timing`)는 머리 설명과 한 줄 한 동작을 지킨다.
- 고칠 방법: 다른 세 파일과 같은 모양으로 고친다: `// test_quality_garbled.cjs - 깨진 글자·다른 문자 체계를 검토 후보로 잡는지(frontend/quality-analysis.js)` 머리 설명, 띄어쓰기, `for` 본문 줄바꿈, `candidate`·`reason` 이름.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `docs/ENGINEERING.md:204`(4.3 서식 기준)와 대조.
- 판정: 고칠 목록

#### I2-017
- 분류: 5 읽기 어려운 코드(사실과 다른 주석)
- 위치: stage-slider-geometry.spec.cjs:2, 6 / test_frontend_values.cjs:1-6, 27 / web_design.spec.cjs:1, 15
- 현재: (가) 머리 설명은 "단계 1~3", "0·50·100%" 라고 하지만 코드는 4단계를 3등분 자리에서 잰다(121줄 `[1, 2, 3, 4]`, 158줄 `(level - 1) / 3`). (나) "화면 계산 함수 3개 … 경과 시간 표시, 자막 분할 방식 이름, 버튼 활성화 여부"라고 하지만 경과 시간 함수는 검사하지 않는다(8.5 2단계에서 `processingTimeLabel` 을 지웠다). 지금 대상은 `intervalLabel`·`controlState`·`typingRate` 이고, 27줄의 "지금 대상" 목록에도 `typingRate` 가 빠져 있다. (다) "내장 Playwright 패키지로 실행"과 `process.env.PLAYWRIGHT_MODULE || 'playwright'` 는 `tests/node_modules` 를 쓰기 전의 흔적이다(I2-019).
- 고칠 방법: 주석을 현재 코드에 맞춘다: (가) "단계 1~4, 0·33·67·100% 자리", (나) 대상 함수 세 이름을 그대로 적는다, (다) 1줄의 괄호 설명을 지운다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `frontend/generation-controls.js:55` `setOutputStage(level, ratio = (level - 1) / (OUTPUT_STAGES.length - 1))`. `tests/fixtures/frontend_values_baseline.json` 에는 `intervals`·`states` 만 있다. `docs/ENGINEERING.md:1020` 이 `processingTimeLabel` 삭제를 기록.
- 판정: 고칠 목록

#### I2-018
- 분류: 5 읽기 어려운 코드(일관되지 않은 가져오기)
- 위치: spec 17개의 `require('playwright/test')` + `require('playwright')`(예: compare-structure.spec.cjs:9-15) ↔ stage-slider-geometry.spec.cjs:11 `require('@playwright/test')` / stage-slider-geometry.spec.cjs:40 `chromium.launch()`
- 현재: `tests/package.json:9` 가 선언한 의존성은 `@playwright/test` 하나인데, 17개 spec 은 그 패키지가 끌어오는 `playwright` 를 직접 두 번 가져온다(`test`·`expect` 와 `chromium` 을 따로). stage-slider-geometry 만 선언된 패키지에서 셋을 한 번에 가져온다. 또 이 spec 만 `channel: 'chrome'` 없이 띄워 Playwright 번들 Chromium 을 쓴다(다른 19곳은 설치된 Chrome).
- 고칠 방법: 17개 spec 의 두 require 를 `const {test, expect, chromium} = require('@playwright/test');` 한 줄로 맞춘다(같은 객체를 내보낸다). I2-007 의 공용 `open` 헬퍼를 쓰면 `chromium` 은 헬퍼 한 곳에서만 가져온다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `channel: 'chrome'|chromium\.launch\(` 개수 검색 → I2 spec 의 실행 20곳 중 `channel` 없는 곳은 stage-slider-geometry 1곳. `docs/WHITE_BOX_TEST_PLAN.md:163` 은 "브라우저는 설치된 Chrome 채널을 쓴다"고 적는다.
- 판정: 고칠 목록(가져오기 통일). stage-slider-geometry 의 브라우저를 Chrome 채널로 맞출지는 판단 필요: 픽셀 측정값이 브라우저 빌드에 따라 달라질 수 있고, 번들 Chromium 을 고른 이유가 문서에 없다.

#### I2-020
- 분류: 5 읽기 어려운 코드
- 위치: whitebox-batch.spec.cjs:67-68 / whitebox-editor.spec.cjs:314
- 현재: 받은 ZIP 을 검증하는 Python 코드가 한 줄 문자열이다. whitebox-batch 쪽은 약 480자에 조건식이 세 겹으로 들어 있어(`... if f=='analysis' else ...`, `all((... if f=='mp4' else (... if f in ('srt','vtt') else ...)) ...)`) 무엇을 확인하는지 읽기 어렵다.
- 고칠 방법: `integration_real.cjs:55-75`(`cut`)처럼 여러 줄 템플릿 문자열로 풀고 형식별 `if` 문으로 쓴다. 두 spec 이 같은 일을 하므로 `support/` 에 `verifyZip(file, format)` 하나를 두고 같이 쓴다(Node 표준 라이브러리에는 ZIP 읽기가 없어 Python 호출은 유지).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 두 줄을 읽어 대조. 새 의존성은 추가하지 않는다.
- 판정: 고칠 목록

#### I2-021
- 분류: 4 문제를 일으킬 수 있는 코드(처리되지 않는 예외)
- 위치: whitebox-shutdown.spec.cjs:104-107
- 현재: `page.once('dialog', d => { expect(d.message()).toContain('저장되지 않은'); return d.dismiss(); })` 처럼 이벤트 수신기 안에서 단언한다. 확인 창 문구가 바뀌어 단언이 실패하면 예외가 수신기 안에서 나므로 `d.dismiss()` 가 실행되지 않아 창이 열린 채 남고, 108줄 `shutdown.click()` 이 끝나지 않아 test 는 문구 불일치가 아니라 시간 초과로 실패한다.
- 고칠 방법: `history.spec.cjs:136-143` 방식으로 바꾼다: 수신기에서는 문구를 변수에 담고 `dismiss()` 만 하고, 클릭 뒤에 `expect(warning).toContain('저장되지 않은')` 을 둔다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 두 spec 의 해당 줄을 읽어 대조.
- 판정: 고칠 목록

#### I2-022
- 분류: 4 문제를 일으킬 수 있는 코드
- 위치: integration_real.cjs:34-38, 114
- 현재: (가) 작업 폴더가 저장소 안인지 `work.startsWith(path.resolve(app, '..') + path.sep)` 로 본다. Windows 에서 드라이브 문자나 폴더 이름의 대소문자를 다르게 주면(예: `c:\윈도우방울자막\tmp`) 문자열 비교가 빗나가 저장소 안 폴더가 통과하고, 잘라 낸 영상 조각이 저장소 안에 생긴다. (나) `startServer` 가 부를 때마다 `server.log` 를 `fs.openSync` 로 열고 닫지 않는다(시나리오 3·6 에서 서버를 세 번 더 띄운다. 프로세스가 끝나면 풀리므로 실제 피해는 없다).
- 고칠 방법: (가) `const inside = path.relative(path.resolve(app, '..'), work); if (!inside.startsWith('..') && !path.isAbsolute(inside)) { 거절 }` 로 바꾼다(`path.relative` 는 Windows 에서 대소문자를 구분하지 않는다). (나) `spawn` 뒤 `fs.closeSync(log)` 한 줄을 더한다(자식은 넘겨받은 핸들을 따로 쥔다).
- 위험도: 낮음(수동 실행 스크립트)
- 동작 변경 가능성: 없음
- 확인: 해당 줄을 읽어 확인. 실제로 잘못 통과한 기록은 없다.
- 판정: 고칠 목록


## 7. 판단 필요

동작이 바뀔 수 있거나 원래 의도를 확신할 수 없는 항목이다. 사용자 결정 전에는 고치지 않는다.

| 번호 | 분류 | 위치 | 현재 코드 | 위험도 | 동작 변경 |
|---|---|---|---|---|---|
| [A1-001](#a1-001) | 1 | bangul-subtitle-windows/backend/app/main.py:481 (`app = create_app()`… | 모듈을 import 하는 순간 환경 변수 설정으로 앱 하나를 만들어 전역 `app`에 둔다. 실제 서버는 `run_windows.py:676`이 `create_… | 낮음 | 있음(`uvicorn backend.app… |
| [A1-002](#a1-002) | 1 | bangul-subtitle-windows/backend/app/main.py:424-434 (`/api/config` 응답… | `/api/config` 응답의 `max_file_bytes`, `extensions`, `upload_max_bytes`, `upload_reserve_byt… | 낮음(주석) / 중간(필… | 주석만 고치면 없음. 필드를 지우면 있음(… |
| [A1-003](#a1-003) | 1 | bangul-subtitle-windows/backend/app/main.py:407-411 | `capabilities` 9개 중 `server_shutdown`만 실행 방식에 따라 달라지고 나머지 8개는 항상 `1`이다. 화면은 7곳에서 `=== 1`로… | 중간 | 있음(응답 모양, 예전 서버에 새 화면이 … |
| [A1-004](#a1-004) | 1 | bangul-subtitle-windows/backend/app/api_models.py:49, 52-59 | `StartBody.subtitles_only`는 옛 화면용 필드다. 지금 화면은 `output_stage`만 보낸다. `_settle_output_stage`… | 중간 | 있음(옛 형식 요청이 422 가 된다. 기… |
| [A1-007](#a1-007) | 4 | bangul-subtitle-windows/backend/app/batch_download_routes.py:76-80, 9… | ZIP 전송 라우트가 `manager.release()`를 이벤트 루프에서 부른다. `release`는 `BatchDownloads.lock`을 잡고 `_cle… | 높음(임대 반납이 빠지면… | 있음(반납·삭제 시점) |
| [A1-008](#a1-008) | 4 | bangul-subtitle-windows/backend/app/main.py:399-434 (402 FFmpeg, 403-… | `/api/config`를 부를 때마다 `ffmpeg -filters` 프로세스 실행(제한 15초), backend/app 전체 `.py` 다시 해시, 모델 3… | 중간 | 있음(FFmpeg 를 실행 중에 설치·제거… |
| [A1-018](#a1-018) | 5 | bangul-subtitle-windows/backend/app/config.py:80-94 / 메서드 안 146, 151,… | `Settings` 필드 11개 중 7개(81-84, 87-89)는 모듈 import 순간에 환경 변수를 읽고 4개(80, 85-86, 90, 91-94)는 `… | 중간 | 있음((a) 오류 시점, import 뒤에… |
| [A1-020](#a1-020) | 5 | bangul-subtitle-windows/backend/app/errors.py:17-21, 사용처 main.py:389 | `DomainError`는 `code`를 넘겼을 때만 `self.code`를 만든다. 그래서 읽는 쪽이 모두 `getattr(exc, 'code', 기본값)`을… | 중간(DB 에 저장되는 … | 있음(두 곳을 함께 고치지 않으면) |
| [A2-008](#a2-008) | 2 | bangul-subtitle-windows/backend/app/store.py:746-762 | 분할 기록 JSON을 "임시 파일에 쓰고 바꿔치기, 실패하면 임시 파일 삭제"로 직접 구현한다. 같은 일을 하는 `file_safety.atomic_write_… | 높음(저장 파일 형식) | 있음(새로 만드는 `outputs/segm… |
| [A2-010](#a2-010) | 4 | bangul-subtitle-windows/backend/app/store.py:435, 453 (A2-009의 342-34… | `_result`는 화면에 보낼 `job`은 정규화된 분할 방식으로 만들면서(432 `public_job`), 품질·분할 기록을 붙일지는 DB 원래 값 `row… | 중간 | 있음(옛 DB 행의 결과 응답에 품질 키가… |
| [A2-011](#a2-011) | 6 | bangul-subtitle-windows/backend/app/store.py 전체(1,014줄. 그중 docstring·… | `Store` 한 클래스가 다음을 모두 맡는다. 떼어 낼 수 있는 응집 단위는 넷이다. | 중간(테스트 39개 파일… | 없음(위임을 남기는 경우) |
| [A2-012](#a2-012) | 1 | bangul-subtitle-windows/backend/app/store.py:325-326 (`restart_policy… | `batch()`가 묶음 상세에 상수 두 개(`'confirmed_decoder_windows'`, `True`)를 항상 넣는다. `_result()`는 aut… | 중간 | 있음(API 응답 모양. `GET /api… |
| [A2-018](#a2-018) | 5 | bangul-subtitle-windows/backend/app/store_schema.py:66-67, 107-113 | `SCHEMA`는 무조건 삭제를 막는 옛 `recognition_no_delete` 트리거를 만들고, `migrate` 2단계가 곧바로 지운 뒤 초기화 예외가 … | 높음(인식 원본 보호 트… | 없음(최종 스키마는 같다). 단 `test… |
| [B1-005](#b1-005) | 4 | bangul-subtitle-windows/backend/app/worker.py:752-758, 415-425; bangu… | 인식 중 난 예외가 `JobStopped`·`InterruptedError`·`DomainError`가 아니면 모두 "GPU 연산 오류일 수 있다"로 본다. 모… | 높음(장치 폴백 동작이 … | 있음(GPU PC 에서 DB·디스크 오류 … |
| [B1-006](#b1-006) | 1 | bangul-subtitle-windows/backend/app/worker.py:765-769, 800-821, 787-7… | `_process_job`의 `else` 갈래와 `_collect_iterator_segments`는 주석(766줄)대로 "테스트가 주입한 가짜 모델용 경로"다… | 높음(지울 경우. 테스트… | 없음(제품 경로), 지우면 테스트 기반이 … |
| [B1-008](#b1-008) | 6 | bangul-subtitle-windows/backend/app/worker.py:72-73, 82-106, 844-926 | 큐·스레드·모델 적재·묶음 순서·음성 인식을 맡는 `worker.py`(926줄) 안에 MP4 렌더(FFmpeg 명령 조립, fontconfig 설정 파일, 감… | 중간 | 없음(옮기기만 할 때). 테스트가 모듈 경… |
| [B1-009](#b1-009) | 4 | bangul-subtitle-windows/backend/app/worker.py:871 (`captions.srt`), 1… | 렌더마다 `outputs/<render_id>/captions.srt`(자막 전문)와, Linux 에서 글꼴 폴더가 있으면 `fonts.conf`를 쓴다. 렌더… | 낮음 | 있음(디스크에 남는 파일이 달라짐. API… |
| [B1-012](#b1-012) | 1 | bangul-subtitle-windows/backend/app/checkpoints.py:73-79 (`checkpoint… | `job` 인자를 받지만 `Checkpoints(store, settings)`만 만든다. docstring 은 이 함수를 "patch 이음새"라고 설명한다. | 중간 | 없음 |
| [B1-017](#b1-017) | 4 | bangul-subtitle-windows/backend/app/checkpoints.py:98-126 (`identity`… | `open()`은 매번 `identity()`를 만들고, `identity()`는 원본 영상 전체의 SHA-256 을 계산한다(수 GB 면 수 초~수십 초). … | 높음(동시성·체크포인트 … | 있음(잠금 범위) |
| [B1-020](#b1-020) | 4 | bangul-subtitle-windows/backend/app/clip_retry.py:58 (`av.open(str(pa… | media_probe 머리 설명의 원칙은 "확장자로 고른 demuxer 로만 연다", "protocol_whitelist='file' 로 로컬 파일 외 프로토콜… | 중간 | 있음(외부 참조를 가진 컨테이너에서 여는 … |
| [B2-002](#b2-002) | 6 | bangul-subtitle-windows/backend/app/sentence_segmentation.py:1-15, ba… | (1) `sentence_segmentation.py`는 문장 분할이 아니라 "Kiwi 공용 인스턴스 + 시각 단위 + 보호 쌍" 도구 모음이고, 지금은 자막과… | 중간 | 없음 (이름만) |
| [B2-007](#b2-007) | 2 | bangul-subtitle-windows/backend/app/subtitle_reflow.py:106-107, 273, … | "자막이 너무 긴가"를 6곳이 따로 쓴다. 106(`quality`)·401(`_joined_cue`)·607(`_partition`)은 `MAX_SECONDS… | 높음 (통일할 경우. 분… | 있음 (오차를 통일하면 8.000~8.00… |
| [B2-009](#b2-009) | 2 | bangul-subtitle-windows/backend/app/sentence_segmentation.py:21, bang… | "하나, 둘, 셋" 숫자 세기를 알아보는 정규식이 두 개다. `sentence_segmentation._COUNT`는 `하나~여섯/일/이/삼/시작` + 구두점 … | 높음 (합칠 경우 분할 … | 있음 |
| [B2-010](#b2-010) | 2 | bangul-subtitle-windows/backend/app/adaptive_segmentation.py:61-73, b… | "문구가 비어 있지 않고, 시각이 유한하고, 시작 < 끝, 앞 자막 끝 이후, 영상 길이 이내"를 다섯 곳이 따로 검사한다. 특히 `validate_timeli… | 중간 (술어만 뽑을 때)… | 있음 (통합 시 오차·문구) / 없음 (술… |
| [B2-015](#b2-015) | 5 | bangul-subtitle-windows/backend/app/term_dictionary.py:88, bangul-sub… | (1) term_dictionary.py:88 은 올바른 표현이 잘못됐을 때 `'{index}번 항목의 표현·사유·오인식 배열을 확인해주세요.'`라고 안내하는데… | 낮음 | 있음 (화면에 보이는 오류 문구가 바뀐다) |
| [B2-017](#b2-017) | 2 | bangul-subtitle-windows/backend/app/term_dictionary.py:36, bangul-sub… | 한국어 조사·어미 목록이 두 개다. `term_dictionary.PARTICLES`(용어 뒤에 붙어도 같은 용어로 보는 조사, 정규식 조각)에는 `이라·라고·… | 높음 (합칠 경우 사전 … | 있음 |
| [B2-025](#b2-025) | 4 | bangul-subtitle-windows/backend/app/batch_download.py:500-507, 530-53… | `release()`는 잠금(`self.lock`)을 잡고 `_cleanup_task` → `shutil.rmtree(작업 폴더)`를 한다. 이 `release… | 높음 (동시성, Wind… | 있음 (폴더가 지워지는 시점) |
| [B2-026](#b2-026) | 4 | bangul-subtitle-windows/backend/app/batch_download.py:97, 119-123, 23… | `self.tasks`에 넣은 작업 dict 는 묶음 초기화(`forget_batch`) 때만 지워진다. 내려받았거나 취소·실패·만료된 작업도 프로세스가 끝날 … | 중간 | 있음 (오래된 작업 ID 조회가 404 로… |
| [B2-027](#b2-027) | 2 | bangul-subtitle-windows/backend/app/download_names.py:34, 79-83 (상대: … | 다운로드 이름 줄기를 안전하게 만드는 함수가 둘이다. `download_names._safe_stem`: NFC 정규화, 금지 문자 `[<>:"/\\/?*\x0… | 높음 (다운로드 파일 이… | 있음 (목차 파일·ZIP 폴더 이름) |
| [C1-002](#c1-002) | 4 | bangul-subtitle-windows/backend/app/analysis_model.py:297, 343, 392-4… | llama-server 요청 실패를 `(OSError, ValueError, urllib.error.URLError)`로 잡는다(`URLError`는 `OSEr… | 낮음 | 있음((a) 경우의 화면 문구가 일반 문구… |
| [C1-003](#c1-003) | 4 | bangul-subtitle-windows/backend/app/analysis_model.py:264-267, 276-28… | llama-server 수명 관리의 남은 틈 네 가지. | 높음(프로세스 수명·동시… | 있음(3을 고치면 시간 초과 뒤 서버를 다… |
| [C1-008](#c1-008) | 6 | bangul-subtitle-windows/backend/app/analysis_schema.py:50-59 (영향: ana… | `SourceContractError(ValueError)`와 `DomainError`가 둘 다 "화면에 보여도 되는 문구 + code + status"를 가진… | 중간(기존 `except… | 있음(손상된 고정 입력 등 오류 경로의 응… |
| [C1-009](#c1-009) | 2 | bangul-subtitle-windows/backend/app/analysis_validation.py:26-35 / an… | analysis_schema·analysis_validation·analysis_compat 사이에 겹치는 검증 세 가지. | 낮음(1) / 중간(3) | 없음(1, 문구를 유지할 때) / 3은 손… |
| [C1-012](#c1-012) | 1 | bangul-subtitle-windows/backend/app/analysis_status.py:72-88 | `current()`가 돌려주는 응답에 읽는 곳이 없거나 다른 키와 늘 같은 값이 있다. `km101_ready`는 항상 `available`과 같고(74, 8… | 중간 | 있음(`GET /api/videos/{id… |
| [C1-013](#c1-013) | 6 | bangul-subtitle-windows/backend/app/analysis_compat.py:104-118, 132-1… | "요약(문제)이 지금 목차의 결과인가"를 내보내기는 `current_summary`(목차 해시만 비교)로, 화면은 `Summaries.saved_is_curre… | 높음(다운로드 내용이 바… | 있음(화면 기준으로 맞추면 요약 설정이 바… |
| [C1-014](#c1-014) | 4 | bangul-subtitle-windows/backend/app/analysis_overview.py:45-50, 75-88 | 수정 모드 저장은 목차를 고친 뒤 전체 요약의 `chapter_hash`를 새 목차 해시로 다시 묶는다(86). 문제 결과(`question_runs`)는 다시… | 높음(저장 결과·다운로드… | 있음 |
| [C1-015](#c1-015) | 4 | bangul-subtitle-windows/backend/app/analysis_model.py:386, 409-410 | REFACTORING.md 82줄의 결함 "제목 생성의 분할 재시도가 오류 문구 `'문맥 한도'` 포함 여부에 의존한다"는 **제품 코드에 남아 있지 않다.**… | 낮음 | 있음(전용 코드를 붙이면 응답 `code`… |
| [C1-019](#c1-019) | 6 | bangul-subtitle-windows/backend/app/analysis_model_spec.py:41, 54 | `source_token_budget`(2800)은 계산에 쓰이지 않고 지문에만 들어간다(docstring 41 이 그렇게 적었다). | 높음(지문) | 있음(모든 저장 결과가 '갱신 필요') |
| [C1-020](#c1-020) | 2 | bangul-subtitle-windows/backend/app/analysis_embedding.py:108-115 / a… | "8MiB 씩 읽으며 블록마다 `check()`를 부르는 SHA256" 루프가 두 곳에 같은 모양으로 있다(`HASH_BLOCK_BYTES`는 이미 공유). | 낮음 | 없음(블록 크기와 `check()` 호출 … |
| [C2-002](#c2-002) | 4 | bangul-subtitle-windows/backend/app/summary_service.py:337-338 (같은 꼴:… | 취소·일시중지는 `self.lock` 을 놓은 뒤 `self.model.close()` 로 llama-server 를 닫는다. 목차·요약·문제는 같은 모델 객체… | 높음(동시성, 세 서비스… | 있음(취소 반영 시점) |
| [C2-004](#c2-004) | 2 | summary_service.py:386-395·457-465 ↔ analysis_service.py:251-263·275-… | 두 `execute` 의 앞(잠금 + `BEGIN IMMEDIATE` + `_claim` + running UPDATE + `stage_times.enter` … | 높음(Worker 스레드… | 없음을 목표로 하나 예외 순서·잠금 범위가… |
| [C2-009](#c2-009) | 4 | summary_service.py:252, 301, 479 (+ `question_service.py:34` `LABEL =… | `Questions` 가 `Summaries` 의 문구를 `LABEL` 만 바꿔 쓰는데 조사가 '을'로 고정이라 문제 실행에서는 "문제을 작성하지 못했습니다. … | 낮음(조사) / 중간(오… | 있음(화면에 보이는 오류 문구. 공통 지시… |
| [C2-015](#c2-015) | 1 | question_generation.py:152 (`fib_info`), 215 (`kind == 'incorrect'`),… | v6 부터 스키마가 `kind` 를 `enum=['correct']`(80줄)로 묶어 실제 llama-server 응답에는 `incorrect` 가 올 수 없다… | 중간 | 없음(제품) / 테스트 수정 필요 |
| [C2-019](#c2-019) | 1 | summary_generation.py:124-127, 185-186 (+ 호출부 summary_service.py:440-… | 요약 체크포인트는 입력 해시 3개만 담고 생성이 끝난 직후(185줄)에만 저장된다. 다음 실행은 그 해시를 확인만 하고(124-127) 처음부터 다시 만든다. … | 중간 | 있음(`CHECKPOINT_INCOMPAT… |
| [C2-020](#c2-020) | 1 | summary_context.py:34·40-45 (`prepare_chapters` 의 `chapters is None` … | 목차를 안 넘기면 "영상 전체" 한 목차를 합성한다. 41줄 주석대로 제품 서비스는 항상 목차를 넘긴다(summary_service.py:432-434, que… | 중간(테스트 여러 개 수… | 없음(제품) |
| [D-016](#d-016) | 2 | bangul-subtitle-windows/frontend/app.js:75; progress-status.js:18, 21… | "app.js보다 먼저 로드된다"는 이유로 같은 것을 따로 갖고 있다. | 중간 | 있음(`hiddenFrom`을 `batch… |
| [D-017](#d-017) | 2 | bangul-subtitle-windows/frontend/generation-controls.js:529-545, 601-… | 방향키·Home·End로 항목을 도는 계산이 모델 버튼(generation-controls.js:532-545)과 업로드 메뉴(upload.js:182-194)… | 중간 | 없음을 목표로 하나, 메뉴마다 다른 점이 … |
| [D-018](#d-018) | 1 | bangul-subtitle-windows/frontend/app.js:50-66 | `statusLabels`는 `batchStatusLabel`(70줄)에서 묶음 상태로만 찾는다. 그런데 표에는 영상·렌더 상태로 보이는 키(`waiting`,… | 낮음 | 없음(묶음 상태에 그 값이 정말 없다면) |
| [D-019](#d-019) | 5 | bangul-subtitle-windows/frontend/index.html:5, 10, 13-17, 19-55, 78 | 스크립트·스타일 태그 약 40개에 손으로 올리는 `?v=20261117-…` 문자열이 붙어 있다. `dictionary-learning.js`(54줄)와 wav… | 낮음 | 없음(서버 헤더가 그대로라면). 프록시·터… |
| [D-020](#d-020) | 5 | bangul-subtitle-windows/frontend/index.html:13, 59-60, 105, 123, 146,… | 한 줄이 1,000자를 넘는 줄이 여럿이다(123줄 보기 버튼 5개, 146줄 찾아 바꾸기 막대, 180줄 다운로드 메뉴, 189-192줄 대화상자 4개). 아… | 중간 | 있음. 줄을 나누면 인라인 요소 사이에 공… |
| [D-021](#d-021) | 6 | bangul-subtitle-windows/frontend/generation-controls.js:1-607 (294-35… | 607줄 한 파일에 모델 선택, 생성 범위 슬라이더(44-176), 분할 방식, 화면 전체 버튼 상태(`updateControls`), 시작·일시중지·재시작·초… | 중간 | 없음(classic 전역이라 이름만 유지하… |
| [D-022](#d-022) | 4 | bangul-subtitle-windows/frontend/server-control.js:32 | `state.config?.capabilities.server_shutdown`으로 읽는다. 다른 곳은 `state.config?.capabilities?.…`… | 낮음 | 없음(지금 서버는 `capabilities… |
| [E-003](#e-003) | 1 | frontend/korean-review.js:199-201, 97 | 제안을 적용한 뒤 남은 제안의 `spacing_edits` 위치를 옮기지만(199-201), 이 값을 읽는 코드가 없고 서버도 보내지 않는다(맞춤법 검사 시절 … | 낮음 | 없음 |
| [E-004](#e-004) | 1 | frontend/quality-analysis.js:25, 58-59, 65, 86-101, 109-116, 121 / fr… | `analyze()`가 돌려주는 것 중 화면이 쓰는 것은 `candidates[].segmentId`와 `reasons[].type`·`detail`뿐이다. `… | 중간 | (가) 없음. (나) 화면은 없음, 테스트… |
| [E-011](#e-011) | 2 | frontend/batch-download.js:30-33, 210-226 / frontend/file-waveforms.j… | 메뉴 여닫기(`hidden` + `aria-expanded`, 바깥 클릭과 Esc로 닫기)가 batch-download.js:30-33, 221-226과 묶음 … | 중간 (`setDownl… | 없음 |
| [E-013](#e-013) | 3 | frontend/subtitle-input-size.js:18-24, 26-37, 41-58 (파일 전체 62줄) / fro… | 수정 모드 입력칸 높이를 JS가 맞춘다. 입력·목록 너비 변화·글꼴 로드 때마다 `style.height = '0px'` → `scrollHeight` 읽기 →… | 높음에 가까운 중간 (`… | 있음(픽셀 단위 높이가 1px 안팎 달라질… |
| [E-015](#e-015) | 4 | frontend/analysis.js:353-371, 414-426 / frontend/whole-summary.js:170… | 생성·취소 요청(POST)은 응답을 받으면 `data`를 바꾸지만 상태 요청 번호(`requestVersion` / `version`)를 올리지 않는다. 그래서… | 중간 (`tests/wh… | 있음(위 깜빡임이 없어진다) |
| [E-016](#e-016) | 4 | frontend/batch-download.js:246-250 | `setInterval`이 페이지가 살아 있는 내내 1초마다 `update()`를 부른다. ZIP 준비 작업이 없어도 요약 문구·버튼 9개를 매초 다시 쓴다. … | 낮음 | 없음으로 보이나 확인 필요(1초 타이머의 … |
| [E-021](#e-021) | 6 | frontend/video-review.js:12-13, 26 / frontend/file-waveforms.js:11, 3… | `index.html:19-30`이 quality-analysis·segment-editor·file-waveforms·progress-status·video-… | 중간 (전역 이름이 늘거… | 없음 |
| [F-001](#f-001) | 2 | analysis.css:6, analysis.css:44(`.result-top .review-heading-actions … | 보기 칩 묶음은 `<div class="review-heading-actions view-controls">`(index.html:123)이고 `.result-… | 중간 | (가) 없음 / (나) 있음(보기 칩 높이… |
| [F-006](#f-006) | 2 | style.css:6·8 전체, portal.css:5-53, subtitle-workspace.css:7-44·107-11… | **같은 선택자가 같은 속성을 두 번 이상 선언한 경우가 332건**이다(미디어 조건이 같은 것끼리만 셈. 띄어쓰기만 다른 `@media(max-width:76… | 중간(값이 같은 재선언만… | 없음(계산값 비교를 통과했을 때) |
| [F-007](#f-007) | 6 | subtitle-workspace.css:122-128, video-review.css:49·53·55·57, video-r… | 파일 머리말의 역할과 맞지 않는 규칙이 섞여 있다. | 중간 | 없음(순서를 지켜 옮길 때) / 240px… |
| [F-010](#f-010) | 2 | workspace-controls.css:156, 160-162, 164(일부), 167(`border-left:0`), 1… | `:root[data-theme=light] .setup …` 블록(150-176) 가운데 테마 구분 없는 앞 규칙과 **선언이 같은** 것이 있다. | 중간(`tests/lig… | 없음(비교 통과 시). 160-162줄은 … |
| [F-014](#f-014) | 4 | workspace-shell.css:9-13, 308-329, 366-370, 434-436; video-review.css… | `:has()`·컨테이너 쿼리·`@layer`·중첩·`color-mix()`·`:where()`·개별 transform 속성은 **쓰지 않는다**(주석에만 `:… | 중간((가): `test… | (가) 최신 Chrome 없음, Chrom… |
| [G-008](#g-008) | 4 | bangul-subtitle-windows/prepare_analysis.py:27-31, 134-141 (`check`) | `check` 는 "검사 중 예외는 2(설정 오류)"를 지키려고 `try` 안에서 `backend.app.analysis_model.LlamaTextModel`… | 중간 | 있음(import 실패 때 종료 코드 1 … |
| [G-009](#g-009) | 4 | bangul-subtitle-windows/run_windows.py:533-562 (`run_locked`), 408-44… | Ctrl+C 한 번이면 557줄이 받아 `finally` 의 `stop_server` 가 서버를 정상 종료시키고(최대 15초+5초) `remove_own_ser… | 높음(프로세스 수명·신호) | 있음(정리 중 두 번째 Ctrl+C 가 정… |
| [G-012](#g-012) | 6 | bangul-subtitle-windows/run_windows.py:1-686 전체 | 한 파일에 (가) 실행기(잠금·포트·기존 서버 재사용·낡은 서버 교체·종료), (나) 자식 서버 진입점(`serve`, `kill_children_with_se… | 중간(루프 정리) / 높… | 없음(루프 정리만 할 때) |
| [G-013](#g-013) | 2 | bangul-subtitle-windows/prepare_analysis.py:59-70, 98-104 · prepare_g… | 세 스크립트의 "받기 → 풀기 → 기록 → 압축본 처리"가 서로 다르다. | 높음(설치 흐름·오프라인… | 있음(압축본이 남지 않음, `.cache`… |
| [G-014](#g-014) | 2 | bangul-subtitle-windows/start_windows.bat:36-70 ↔ start_linux.sh:83-1… | "확인(`--check`) → 없으면 받기 → 실패 처리" 네 쌍(음성 모델·분석 모델·GPU·FFmpeg)이 bat 와 sh 에 한 번씩, 일부는 `downl… | 높음(배포 요구 "bat… | 있음(창에 보이는 안내 문구의 출처와 순서… |
| [G-015](#g-015) | 4 | bangul-subtitle-windows/download_models.bat:10-29 | 수동 실행용이고 화면 안내(`frontend/generation-controls.js:282` "download_models.bat으로 준비해주세요")와 MOD… | 낮음 | 있음(`.state\model-downlo… |
| [G-016](#g-016) | 4 | bangul-subtitle-windows/prepare_analysis.bat:23 | 안내가 "목차 제목 0.8B·전체 요약 4B·임베딩 CPU 모델을 준비합니다 … 약 8GB의 여유 공간"이다. 0.8B 프로필은 2026-10-31 에 삭제됐고… | 낮음 | 있음(창에 보이는 안내 문구) |
| [G-018](#g-018) | 4 | bangul-subtitle-windows/scripts/test.ps1:1, 6, 9, 14, 17, 24, 26, 28 … | `test.ps1` 은 BOM 없는 UTF-8 이고 한글 문자열(`throw 'unittest 실패'`, `Write-Host '모든 검사 통과'` 등)이 있다… | 낮음 | 있음(검사 스크립트의 출력 문구가 바르게 … |
| [G-019](#g-019) | 4 | bangul-subtitle-windows/requirements-windows.txt:1-10 | `backend/app` 이 직접 import 하지만 고정 목록에 없는 패키지: `numpy`(clip_retry.py:55, checkpoints.py:213… | - | - |
| [G-023](#g-023) | 2 | finetuning/scripts/analyze.py:33, 36-37, 43-44, 65-70 ↔ eval_generate… | `LEVELS`, 부정어 정규식 `NEGATIVE`, `LINE_REF`, `iou`, `duplicated` 가 `analyze.py` 와 `eval_gene… | 낮음 | 없음 |
| [G-024](#g-024) | 4 | finetuning/scripts/sync.sh:7-9 · eval_generate.py:36-38 · train.py:33… | 빌린 GPU 서버의 주소와 포트 기본값(`root@172.218.118.138`, `55476`)이 Git 에 든 `sync.sh` 에 있다(`FT_HOST`·… | 낮음 | 있음(`sync.sh` 를 인자 없이 쓰던… |
| [H1a-001](#h1a-001) | 6 | bangul-subtitle-windows/tests/test_analysis_topics.py:42-137 (`source… | 공용 대역·도우미가 테스트 모듈 안에 있고, 테스트 모듈끼리 서로 import 한다(`test_questions` → `test_summary` → `test_… | 중간 (묶음 밖 9개 파… | 없음 |
| [H1a-013](#h1a-013) | 2 | bangul-subtitle-windows/tests/test_analysis_requests.py:212-220 (`tes… | 둘 다 "설정 지문이 다른 pending 요청 → `recover()` → `blocked_reason == 'CONFIG_CHANGED'` → `request… | 낮음 | 없음 |
| [H1a-014](#h1a-014) | 6 | 아래 "묶음 경계를 넘는 메모"의 목록 전체. 비공개 이름 직접 사용만 추리면 test_analysis_execution.p… | 위 테스트들은 공개 동작이 아니라 비공개 메서드·호출 형태를 직접 부르거나 바꿔 끼운다. 특히 묶임이 강한 곳: | 중간 | 없음 |
| [H1a-015](#h1a-015) | 6 | bangul-subtitle-windows/tests/test_summary.py:288-347, 705-759 / test… | `test_summary.py`(762줄) 의 `SummaryServiceTests` 안에 요약이 아닌 것이 섞여 있다. 288-347줄은 생성 범위(자막만·목… | 낮음 | 없음 |
| [H1a-016](#h1a-016) | 1 | bangul-subtitle-windows/tests/test_analysis_compat.py:35-44, 186-206 | 테스트 전용 `analysis_source()` 가 `SourceContractError` 를 잡아 `DomainError(str(exc), exc.status… | 낮음 | 없음 |
| [H1b-008](#h1b-008) | 2 | 가짜 체크포인트 관리자 + `load_model` 대역: test_basis_worker_errors.py:35-51, te… | `open`·`transcribe`·`cleanup_completed` 를 가진 가짜 관리자가 세 파일에 각각 있고, H2b 의 test_whitebox_cor… | 중간 | 없음 |
| [H1b-010](#h1b-010) | 2 | test_basis_checkpoint_open.py(7개), test_basis_dispatch.py(2개), test_b… | 5단계가 9개를 지운 뒤 21개가 남았다. assert 단위로 다시 대조한 결과: | 낮음 (옮기기·지우기뿐) | 없음 |
| [H1b-011](#h1b-011) | 2 | test_readable_cues.py:279-300 `PromptPolicyTests`, 324-401 `PromptChe… | `PromptPolicyTests.test_adapter_preserves_current_timestamps_prefix_and_hotwords` 는 `fast… | 낮음 | 없음 |
| [H1b-012](#h1b-012) | 2 | test_turbo_only.py:33-38, test_behavior_baseline.py:86-122 `RetiredMo… | 지원을 끝낸 모델의 새 추론 거부를 두 파일이 각각 본다. turbo_only 는 이름 3개(`komix-medium`·`qwen3-asr`·`large-v3`… | 낮음 | 없음 |
| [H1b-013](#h1b-013) | 4 | test_security_guard.py:43-48·56-63, test_server_shutdown.py:83-90, te… | (가) 세 곳 모두 소켓을 bind 해 번호를 얻고 닫은 뒤 그 번호를 다시 쓴다. 닫고 다시 여는 사이에 다른 프로세스(동시에 도는 Playwright 합성 … | 낮음 | 없음 |
| [H1b-014](#h1b-014) | 4 | test_download_models.py:97 | 끊긴 내려받기를 `self.assertRaises(Exception)` 으로 받는다. 리팩토링으로 `fetch_verified` 안에서 `NameError`·`… | 낮음 | 없음 |
| [H1b-016](#h1b-016) | 4 | test_prepare_ffmpeg.py:34-35, test_prepare_gpu.py:27-28, test_launche… | (가) 두 파일만 `tempfile.mkdtemp()` + `shutil.rmtree(..., ignore_errors=True)` 를 쓴다. 지우기에 실패해도… | 낮음 | 없음. (가)는 Windows 에서 파일이… |
| [H1b-017](#h1b-017) | 6 | `patch.object(Path, 'write_text', side_effect=OSError)` test_completi… | 제품 코드가 어떤 표준 함수를 쓰는지에 묶여 있다. 예: 감사 파일 쓰기 실패 검사 2건은 store.py:750 이 `Path.write_text` 를 쓴다는… | 중간 | 없음 |
| [H1b-018](#h1b-018) | 6 | test_basis_worker_errors.py:47-49, test_compute_device.py:266-267·283… | 테스트가 `'backend.app.모듈.이름'` 문자열로 patch 하므로 제품 코드가 그 이름을 "호출 시점에 모듈에서 찾도록" 짜여 있다. 제품 주석이 직접… | 중간 | 없음 |
| [H1b-019](#h1b-019) | 6 | test_video_workflow.py:113·217·222·230·358·378·380·392·393·400·410·43… | `Worker._process_job`(3개 파일 11곳)·`_dispatch`·`_resume_idle_work`·`_recover_operation`·`_r… | 중간 | 없음 |
| [H1b-021](#h1b-021) | 6 | test_waveforms.py:362-368(CSP nonce)·370-410(자막 내려받기·MP4 렌더), test_pr… | 검사 내용은 고유하지만 파일 이름으로는 찾기 어렵다. | 낮음 | 없음 |
| [H1b-022](#h1b-022) | 6 | test_media_probe.py:174-180, test_prepare_ffmpeg.py:152-155, test_pre… | 파일을 문자열로 읽어 검사한다. | 중간 (bat·sh·ht… | 없음 |
| [H2a-010](#h2a-010) | 2 |  | "임시 폴더 → `Settings(root=...)` → `TestClient(create_app(..., model_factory=lambda _: None)… | 중간(15개 파일, 여러… | 없음 |
| [H2a-015](#h2a-015) | 5 | 세 파일 전반. 예) batch_upload 158, 370, 707, 777, 838, 851, 968, 1024-1029… | 주석·docstring 대부분이 영어다(같은 파일의 나중에 더한 검사는 한글). 이름도 `bid`·`jid`·`rid`·`sid`·`bd`·`td`·`rf`·`… | 낮음(주석), 중간(이름… | 없음 |
| [H2a-016](#h2a-016) | 2 | bangul-subtitle-windows/tests/test_whitebox_text.py:391-397 (`Segment… | `segment_subtitles`가 mode 에 따라 `adaptive_regroup`·`readable_regroup`·시간 분할로 넘기는지 본다. asse… | 낮음 | 없음(unittest 개수 1 감소) |
| [H2a-018](#h2a-018) | 6 | bangul-subtitle-windows/tests/test_whitebox_batch_upload.py:1-1687 | 1,687줄 한 파일이 서로 다른 제품 모듈 9개(download_names, batch_export_plan, file_safety, upload_storag… | 중간(파일 이름이 문서에… | 없음 |
| [H2a-019](#h2a-019) | 6 | bangul-subtitle-windows/tests/test_whitebox_text.py:1-1140 | 진단 로그, 요약 문맥, 자막 내보내기, 생성 결과 검증, 시간 분할, 자막 편집, 문장 단위, 가독 재배치(adaptive·reflow·미리보기)를 한 파일이… | 중간 | 없음 |
| [H2a-020](#h2a-020) | 6 | 세 파일 전반(이름 목록은 아래 "묶음 경계를 넘는 메모") | 공개 동작이 아니라 구현 세부를 직접 부르거나 바꿔치기한다. 대표: | 중간 | 없음(테스트만) |
| [H2a-021](#h2a-021) | 5 |  | 25~42줄짜리 메서드 하나가 독립된 상황 4~8개를 차례로 검사한다(예: `test_cancel_paths` 42줄 = 준비 중 취소·대기 중 취소·준비 완료… | 낮음 | 없음. 단, `AppCase.setUp`이… |
| [H2b-005](#h2b-005) | 4 | run_review_browser.py:72, run_analysis_browser.py:94, run_waveform_br… | 합성 서버는 누가 `should_exit` 를 세우거나 프로세스를 죽일 때까지 끝나지 않는다. 부모가 사라졌는지 보는 장치와 유휴 종료가 없다. 정상 경로에서는… | 중간 | 없음(검사 서버만) |
| [H2b-007](#h2b-007) | 1 | run_analysis_quality.py, run_analysis_smoke.py, run_summary_cpu.py, r… | 여섯 개 모두 자동 검사가 실행하지 않는 수동 도구다. "아무도 부르지 않고 문서에도 없는" 파일은 없다. | 낮음 | 없음 |
| [H2b-009](#h2b-009) | 2 | run_summary_cpu.py:41-42, 99-108, 113-150 ↔ run_summary_quality.py:47… | 두 측정 스크립트가 같은 실행 틀을 복사해 들고 있다. `CASE_SECONDS = 600`·`DELTA_METRICS` 상수(글자까지 같다), `model.g… | 중간 (자동 검사가 없다… | 없음(보고서 키를 그대로 두는 경우) |
| [H2b-012](#h2b-012) | 4 | run_pipeline_timing.py:194-196, 251 | 실행할 때마다 `tempfile.mkdtemp(prefix='bangul-timing-')` 폴더에 운영 DB 전체 사본(사용자 자막 포함)을 만들고 지우지 않… | 낮음 | 있음(보고서의 `temp` 경로가 실행 뒤… |
| [H2b-014](#h2b-014) | 2 | test_whitebox_core_analysis2.py:209-233 ↔ test_whitebox_core_summary.… |  | 낮음((가)) / 중간(… | 없음 |
| [H2b-016](#h2b-016) | 2 | test_whitebox_core_checkpoints.py:196-298, 355-374 ↔ test_checkpoint_… |  | 낮음(대역 공유) / 중… | 없음 |
| [H2b-017](#h2b-017) | 4 | test_whitebox_core_checkpoints.py:290-294 | `test_cursor_at_end_skips_decoding` 이 빈 음성을 만들려고 `patch('numpy.concatenate', return_value… | 낮음 | 없음 |
| [H2b-018](#h2b-018) | 6 | test_whitebox_core_analysis.py:37-40, 22, 31 / test_whitebox_core_ana… |  | 중간 (여러 묶음의 파일… | 없음 |
| [H2b-020](#h2b-020) | 4 | test_whitebox_core_main.py:194, 299-301, 398-401 | 상태 코드를 여러 값 중 하나로만 확인한다. 194줄 `status_code in (200, 404)` 는 favicon 이 있든 없든 통과하고, 299-301… | 낮음 | 없음(검사가 엄격해진다) |
| [H2b-021](#h2b-021) | 4 | test_whitebox_core_worker.py:123-144 (특히 129, 140-144줄) | `test_live_preview_tail_is_sent_only_while_processing` 이 `time.sleep(.01)` 뒤 다시 시작한 실행의 `… | 낮음 | 없음(검사하는 동작은 그대로: 다시 시작하… |
| [I1-011](#i1-011) | 4 | bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:33-39, 48-51… | 실행마다 `.state/whitebox-frontend/` 아래에 서버 폴더 6개(`review-`·`generation-`·`history-` × 2테마, 합… | 낮음~중간 (Window… | 없음 |
| [I1-015](#i1-015) | 5 | bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:1187-1195, 1… | `expect(await page.evaluate(async () => { …; return true; })).toBe(true)` 또는 단언 없는 호출이다. … | 낮음 | 없음 |
| [I2-004](#i2-004) | 4 | theme.spec.cjs:228(`sleep(500)`), 250(`sleep(1100)`), 314(`sleep(200)… | 250줄은 주석대로 사전 검토의 650ms 지연이 끝나길 기다린 뒤 `beforeRequests` 를 찍고, 테마 전환 뒤 `/review` 등 요청이 0건인지… | 중간 | 없음 |
| [I2-010](#i2-010) | 2 | 같은 화면 사실을 여러 spec 이 다시 단언한다. | 디자인 spec 들이 서로의 단언을 겹쳐 갖고 있다. | 중간 | 있음(검사 건수와 조합이 줄어든다) |
| [I2-014](#i2-014) | 6 | light-sidebar.spec.cjs:213-333 / editor-density.spec.cjs:97-122 / whi… | `light-sidebar`(라이트 사이드바 검사)가 다크 팔레트·다크 대조 삽입 색·상단 문구·단계 깜빡임을 두 테마로 검사한다(213-333). `edito… | 중간 | 있음(옮기면 검사가 도는 서버·테마 조합이… |
| [I2-016](#i2-016) | 5 | `stage-slider-geometry` 와 `whitebox-upload:151-212` 를 뺀 spec 16개 전반. … | 압축된 코드를 자동 서식기로 푼 모양이다. `const fs = require(...),\n path = require(...)` 처럼 선언을 쉼표로 잇고, `… | 낮음(다만 고치는 줄이 … | 없음 |
| [I2-019](#i2-019) | 1 | `BANGUL_DESIGN_CAPTURE`(web_design.spec.cjs:22, `'before'` 분기 200-209… | 환경 변수로 산출물 폴더·앱 루트·Playwright 모듈·"변경 전 측정" 모드를 바꿀 수 있게 돼 있다. 현행 문서와 실행 스크립트 어디에도 이 다섯 이름을… | 낮음 | 있음(손으로 이 변수를 주고 돌리던 사람이… |

### 묶음 A1: 백엔드 앱 골격·설정·공용

#### A1-001
- 분류: 1 안 쓰는 코드
- 위치: bangul-subtitle-windows/backend/app/main.py:481 (`app = create_app()`), :61 (`__all__ = ['app', 'create_app']`)
- 현재: 모듈을 import 하는 순간 환경 변수 설정으로 앱 하나를 만들어 전역 `app`에 둔다. 실제 서버는 `run_windows.py:676`이 `create_app(shutdown_callback=..., waveform_backfill=True)`로 따로 만든 객체를 uvicorn 에 직접 넘기고, 테스트는 모두 `create_app`만 가져다 쓴다. 그래서 `main`을 import 할 때마다(서버 자식 프로세스, 테스트 30여 개 파일) 쓰지 않는 앱이 하나 더 만들어진다: `Settings()` 환경 변수 해석, `code_version()`의 backend/app 전체 `.py` 해시, `KoreanReview`·`DictionaryLearning` 생성, 라우트 전체 등록.
- 고칠 방법: 481줄과 `__all__`의 `'app'`을 지운다. 수동 실행이 필요하면 `uvicorn --factory backend.app.main:create_app`으로 같은 일을 할 수 있다.
- 위험도: 낮음
- 동작 변경 가능성: 있음(`uvicorn backend.app.main:app` 형태의 수동 실행이 안 된다. import 시점의 잘못된 `SUBTITLE_ROOT_PATH` 오류가 `create_app()` 호출 시점으로 옮겨진다)
- 확인: `main:app|main import app|main\.app\b|import app\b` 를 저장소 전체(md·bat·sh·yml·json·toml·cjs·py)에서 검색 → `docs/history/DEPLOYMENT.md:95` 한 곳(보관 문서)뿐. `from backend\.app\.main import .*` → 전부 `create_app`(test_whitebox_core_main.py:24 만 `ffmpeg_status` 추가). `\bmain(_module)?\.\w+` → `create_app`·`subprocess`·`Store`·`DomainError`·`code_version`만 참조
- 판정: 판단 필요(현행 참조는 0건이지만 개발자가 손으로 띄우는 진입점일 수 있다. 문자열 진입점이라 사용 여부를 코드 검색만으로 확정할 수 없다)

#### A1-002
- 분류: 1 안 쓰는 코드
- 위치: bangul-subtitle-windows/backend/app/main.py:424-434 (`/api/config` 응답), bangul-subtitle-windows/backend/app/upload_routes.py:45
- 현재: `/api/config` 응답의 `max_file_bytes`, `extensions`, `upload_max_bytes`, `upload_reserve_bytes`, `batch_download`(`max_bytes`·`ttl_seconds`)를 화면이 읽지 않는다. `shutdown_requested`는 테스트 2곳만 읽는다. `upload_routes.py:45` 주석은 "`/api/config` 로 화면에도 알려 파일 선택 창을 거른다"라고 하지만 화면은 `frontend/index.html:98`의 고정 `accept` 목록을 쓴다.
- 고칠 방법: 응답 필드는 그대로 두고(API 응답 모양은 계약) 45줄 주석만 사실대로 고친다(A1-005에 포함). 필드를 지울지는 사용자 결정.
- 위험도: 낮음(주석) / 중간(필드 삭제 시)
- 동작 변경 가능성: 주석만 고치면 없음. 필드를 지우면 있음(응답 모양)
- 확인: `extensions|max_file_bytes|upload_max_bytes|upload_reserve_bytes|config\??\.batch_download` 를 `frontend/*.js`·`*.html` 에서 검색 → 0건. `tests/` 에서 `\['(extensions|max_file_bytes|upload_max_bytes|upload_reserve_bytes|batch_download)'\]` 등 → 0건. `shutdown_requested'\]` → test_server_shutdown.py:62, test_whitebox_core_main.py:222. 화면이 읽는 키: `token`·`capabilities`·`models`·`default_model`·`worker`·`ffmpeg`·`max_files`·`restart_required`·`code_version`, 실행기가 읽는 키: `code_version`·`busy`·`token`(run_windows.py:482-513)
- 판정: 판단 필요(API 응답 모양은 "동작이 바뀜" 계약. ENGINEERING 8.6 단계 4 "하지 않은 것: 폴더 업로드 전 확장자 거르기"와도 닿는다)

#### A1-003
- 분류: 1 안 쓰는 코드
- 위치: bangul-subtitle-windows/backend/app/main.py:407-411
- 현재: `capabilities` 9개 중 `server_shutdown`만 실행 방식에 따라 달라지고 나머지 8개는 항상 `1`이다. 화면은 7곳에서 `=== 1`로 분기한다(이전 버전 서버 대비). 지금은 서버와 화면이 한 저장소에서 함께 배포되고, 낡은 서버는 `code_version`으로 가려내 교체한다(run_windows.py:472-484).
- 고칠 방법: 고치려면 상수 플래그 8개와 화면 분기 7곳(`history.js:30`, `generation-controls.js:375·384`, `transcript.js:167`, `segment-editor.js:70·428·535`)을 함께 지운다. 그 전에 사용자 결정이 필요하다.
- 위험도: 중간
- 동작 변경 가능성: 있음(응답 모양, 예전 서버에 새 화면이 붙었을 때의 버튼 상태)
- 확인: `capabilities|structural_editing|subtitle_reflow|clip_retry\b|batch_stop_restart|checkpoint_control|batch_reset|batch_history|server_shutdown|live_preview` 를 frontend·tests·run_windows.py 에서 검색 → 화면 7곳, 테스트 고정 4곳(test_readable_cues.py:308, test_stale_server.py:50, test_server_shutdown.py:58·69, generation-state.spec.cjs:193·198), `batch_stop_restart`는 서버 밖 참조 0건, run_windows.py:223 은 키 존재만 확인
- 판정: 판단 필요(옛 호환 코드 제거는 8.5 4단계처럼 사용자 승인으로 해 왔다. 테스트가 값을 고정한다)

#### A1-004
- 분류: 1 안 쓰는 코드
- 위치: bangul-subtitle-windows/backend/app/api_models.py:49, 52-59
- 현재: `StartBody.subtitles_only`는 옛 화면용 필드다. 지금 화면은 `output_stage`만 보낸다. `_settle_output_stage`가 두 필드를 맞춘다.
- 고칠 방법: 지우려면 필드·검증기의 옛 분기, `tests/test_media_probe.py:256-264`의 충돌 검사, `tests/fixtures/behavior_baseline.json`의 start 스키마를 같은 커밋에서 고친다.
- 위험도: 중간
- 동작 변경 가능성: 있음(옛 형식 요청이 422 가 된다. 기준 스키마 fixture 가 바뀐다)
- 확인: `subtitles_only` 를 저장소에서 검색 → 화면이 보내는 본문은 `generation-controls.js:410`(`model, interval_seconds, segmentation_mode, output_stage`)이고 `whitebox-frontend.spec.cjs:811`이 `not.toHaveProperty('subtitles_only')`로 고정. 요청 필드로 쓰는 곳은 `test_media_probe.py:258`뿐(나머지는 DB 열·응답 필드 `batch.subtitles_only`)
- 판정: 판단 필요(요청 스키마가 fixture 에 바이트 단위로 고정돼 있고, 옛 호환 제거는 사용자 승인 사항)

#### A1-007
- 분류: 4 문제를 일으킬 수 있는 코드(이벤트 루프 안의 동기 파일 삭제)
- 위치: bangul-subtitle-windows/backend/app/batch_download_routes.py:76-80, 94-95, 99-102
- 현재: ZIP 전송 라우트가 `manager.release()`를 이벤트 루프에서 부른다. `release`는 `BatchDownloads.lock`을 잡고 `_cleanup_task`로 작업 폴더(최대 `batch_max_bytes` 10GiB ZIP)를 지운다(batch_download.py:500-507). `path.stat()`·`path.open()`도 루프에서 한다.
- 지금 일어나는 경로: ZIP 을 끝까지 받거나 중간에 끊을 때마다 한 번. 삭제가 느리거나(백신·탐색기) ZIP 생성 스레드가 같은 잠금을 잡고 있으면 그동안 SSE·업로드가 멈춘다. 실제 지연 크기는 측정하지 않았다.
- 고칠 방법: `finish()`의 release 는 `await asyncio.to_thread(manager.release, task, False)`로 바꿀 수 있다. `stream_zip`의 `finally` 안 release 는 취소(CancelledError)·`aclose` 도중에 `await`가 끊기면 반납이 빠질 수 있어 단순 치환하면 안 된다. 바꾸려면 "반납은 `finish()` 한 곳에서만, complete 여부는 변수로 전달" 구조로 다시 짜고 W7·W8 회귀 테스트를 확인한다.
- 위험도: 높음(임대 반납이 빠지면 만료 정리·작업 초기화가 막힌다)
- 동작 변경 가능성: 있음(반납·삭제 시점)
- 확인: `def release|def acquire|_cleanup_task` 를 batch_download.py 에서 검색 → release 가 잠금 안에서 폴더 삭제까지 한다(500-507, 530-537)
- 판정: 판단 필요(실제 차단 시간을 재지 않았다. 동시성에 닿는다)

#### A1-008
- 분류: 4 문제를 일으킬 수 있는 코드(호출마다 무거운 일)
- 위치: bangul-subtitle-windows/backend/app/main.py:399-434 (402 FFmpeg, 403-406 모델 경로, 414 `code_version()`)
- 현재: `/api/config`를 부를 때마다 `ffmpeg -filters` 프로세스 실행(제한 15초), backend/app 전체 `.py` 다시 해시, 모델 3개 폴더와 HF 캐시 확인을 한다. 동기 라우트라 이벤트 루프는 막지 않는다.
- 지금 일어나는 경로: 화면 시작(app.js:496), 토큰 갱신(app.js:150), 그리고 서버 종료 대기 중 0.5초마다(server-control.js:19·48). 종료 대기 동안 FFmpeg 프로세스가 0.5초 간격으로 뜬다.
- 고칠 방법: 후보는 (a) 종료 확인용 요청을 더 가벼운 경로로 바꾸기, (b) `ffmpeg_status`를 실행 파일 경로·mtime 기준으로 캐시. 둘 다 동작이 달라진다.
- 위험도: 중간
- 동작 변경 가능성: 있음(FFmpeg 를 실행 중에 설치·제거했을 때 반영 시점)
- 확인: `api/config` 를 `frontend/*.js` 에서 검색 → app.js:150·496, server-control.js:48
- 판정: 판단 필요(ENGINEERING 8.6 "이번에 하지 않은 것": "`/api/config`가 호출마다 FFmpeg 필터 목록을 확인하는 것 … 고치지 않았다", docs/ENGINEERING.md:1078)

#### A1-018
- 분류: 5 읽기 어려운 코드(환경 변수를 읽는 시점과 위치가 제각각)
- 위치: bangul-subtitle-windows/backend/app/config.py:80-94 / 메서드 안 146, 151, 194 / bangul-subtitle-windows/backend/app/main.py:304
- 현재: `Settings` 필드 11개 중 7개(81-84, 87-89)는 모듈 import 순간에 환경 변수를 읽고 4개(80, 85-86, 90, 91-94)는 `Settings()`를 만들 때 읽는다(docstring 65줄이 주의로 적어 둠). 모델·FFmpeg 경로는 메서드를 부를 때마다 읽는다. `SUBTITLE_TERM_DICTIONARY`는 config 를 거치지 않고 main.py:304 가 직접 읽어, 테스트가 `Settings(root=임시폴더)`를 넘겨도 사전 경로는 환경 변수를 따로 덮어써야 한다.
- 고칠 방법: 후보는 (a) 필드 전부를 `default_factory`로 통일, (b) `Settings`에 `term_dictionary` 필드 추가 후 main.py:304 가 그것을 사용. (a)는 잘못된 값의 오류 시점이 import 에서 `Settings()` 생성으로 옮겨진다.
- 위험도: 중간
- 동작 변경 가능성: 있음((a) 오류 시점, import 뒤에 바꾼 환경 변수가 반영됨)
- 확인: `os\.getenv|os\.environ` 를 backend/app 에서 검색 → config.py 10곳, main.py:304, compute_device.py:144·170, 묶음 밖 analysis_model.py:77·90·123, analysis_embedding.py:73·75·76. `test_invalid_numeric_env_fails_fast_at_import`(test_whitebox_core_config.py:173-179)가 import 시점 실패를 고정한다. `SUBTITLE_TERM_DICTIONARY`를 `patch.dict(os.environ, ...)`로 덮는 테스트 6곳(test_whitebox_core_main.py:34·109·117·125·141, test_whitebox_dictionary.py:461)
- 판정: 판단 필요(테스트가 지금 시점을 계약으로 고정하고 있다)

#### A1-020
- 분류: 5 읽기 어려운 코드(있을 때만 생기는 속성)
- 위치: bangul-subtitle-windows/backend/app/errors.py:17-21, 사용처 main.py:389
- 현재: `DomainError`는 `code`를 넘겼을 때만 `self.code`를 만든다. 그래서 읽는 쪽이 모두 `getattr(exc, 'code', 기본값)`을 쓴다. 이 "속성 없음"에 기대는 곳이 있다: analysis_service.py:286 `getattr(exc, 'code', 'ANALYSIS_FAILED')`, summary_service.py:469 `getattr(exc, 'code', f'{KIND}_FAILED')`.
- 고칠 방법: 항상 `self.code = code`로 두려면 위 두 곳을 `getattr(exc, 'code', None) or 기본값`으로 같은 커밋에서 바꿔야 한다. 그러지 않으면 코드 없는 `DomainError`의 저장 오류 코드가 `None`이 된다.
- 위험도: 중간(DB 에 저장되는 error_code 값에 닿는다)
- 동작 변경 가능성: 있음(두 곳을 함께 고치지 않으면)
- 확인: `getattr\([^)]*'code'|hasattr\([^)]*'code'|\.code\b` 를 backend/app 에서 검색 → main.py:389-390, analysis_service.py:162·286, clip_retry.py:106, question_generation.py:234·366, summary_service.py:357·469, analysis_schema.py:59(다른 예외 클래스)
- 판정: 판단 필요(얻는 것이 작고 세 파일을 함께 고쳐야 한다. 그대로 두면 errors.py 에 "속성이 없을 수 있다, 읽을 때 getattr" 한 줄 주석을 다는 것으로 충분하다)


### 묶음 A2: 백엔드 저장·상태·초기화

#### A2-008
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/backend/app/store.py:746-762
- 현재: 분할 기록 JSON을 "임시 파일에 쓰고 바꿔치기, 실패하면 임시 파일 삭제"로 직접 구현한다. 같은 일을 하는 `file_safety.atomic_write_bytes`가 있고 같은 파일의 `_write_model_metadata`(521)는 그것을 쓴다.
- 고칠 방법: `atomic_write_bytes(target, lambda file: file.write(json.dumps(audit, ...).encode('utf-8')))` 로 바꾸면 17줄이 약 6줄이 된다. 단 지금 코드는 `write_text`라 Windows에서 줄바꿈이 CRLF로 저장되고 fsync를 하지 않는다. 바꾸면 파일 바이트(LF)와 쓰기 비용(fsync)이 달라진다. 읽는 쪽(`_result` 452)은 `json.loads`라 둘 다 읽는다.
- 위험도: 높음(저장 파일 형식)
- 동작 변경 가능성: 있음(새로 만드는 `outputs/segmentation_metadata/<ID>.json`의 줄바꿈 바이트, fsync 추가. 임시 파일 이름도 `<ID>.<hex>.tmp` → `<hex>.tmp`)
- 확인: `def atomic_write_bytes` → `file_safety.py:87-99`(`'xb'`로 열고 flush·fsync 뒤 교체). 과거 결정: docs/REFACTORING.md:72 "모델 이력 JSON 쓰기는 `atomic_write_bytes`로 바꾸지 않았다(임시 파일 재검증·줄바꿈 바이트가 달라짐)".
- 판정: 판단 필요(같은 이유로 한 번 보류한 종류의 변경이다. 모델 이력 쪽은 그 뒤 바뀌었으므로 분할 기록도 맞출지 사용자 결정이 필요하다)

#### A2-010
- 분류: 4 문제를 일으킬 수 있는 코드(옛 행에서 값이 어긋남)
- 위치: bangul-subtitle-windows/backend/app/store.py:435, 453 (A2-009의 342-345와 짝)
- 현재: `_result`는 화면에 보낼 `job`은 정규화된 분할 방식으로 만들면서(432 `public_job`), 품질·분할 기록을 붙일지는 DB 원래 값 `row['segmentation_mode']`로 정한다. 분할 방식 열이 생기기 전의 행(`interval_seconds` 있음, 방식은 기본값 `'auto'`)이면 응답의 `job.segmentation_mode`는 `'time'`인데 `segmentation_quality`·`segmentation_report`가 함께 붙는다. 옛 `'sentence'` 행은 반대로 `job`은 `'auto'`인데 품질이 붙지 않는다.
- 고칠 방법: 435줄을 정규화된 값(`result['job']['segmentation_mode']`)으로 판단하게 바꾸면 응답이 한 가지 기준이 된다. 다만 옛 행의 화면 표시(자막 수 옆 '분할 검토 필요', `frontend/transcript.js:161-163`)가 달라진다. 344-345의 `'sentence'` 매핑(주석 `shortcut: ... 옛 DB 가 사라지면 지운다`)을 언제 지울지도 같은 결정이다.
- 위험도: 중간
- 동작 변경 가능성: 있음(옛 DB 행의 결과 응답에 품질 키가 생기거나 없어진다)
- 확인: 지금 일어나는 경로는 "분할 방식 열 추가 전에 만든 시간 간격 영상"과 "문장 분할로 만든 영상"이 든 옛 DB뿐이다. 새 행은 `start()`(483, 503)가 `validate_mode` 결과를 저장하므로 어긋나지 않는다(`tests/test_whitebox_core_store.py:473-476`이 새 시간 간격 행에 `segmentation_report`가 없음을 고정). 이 PC의 실제 DB에 그런 행이 있는지는 확인하지 않았다.
- 판정: 판단 필요(실제 옛 행이 있는지 확인이 필요하고, 옛 데이터 호환 제거는 ENGINEERING 8.5 4단계처럼 사용자 승인 사항이다)

#### A2-011
- 분류: 6 구조 문제(한 파일이 많은 일을 함)
- 위치: bangul-subtitle-windows/backend/app/store.py 전체(1,014줄. 그중 docstring·주석이 약 40%)
- 현재: `Store` 한 클래스가 다음을 모두 맡는다. 떼어 낼 수 있는 응집 단위는 넷이다.
  1. 모델 이력: `MODEL_ALIASES`(57), `model_metadata_dir`(143-146), `_with_model_metadata`의 346-367, `_write_model_metadata`(510-521). 약 60줄. DB가 아니라 `outputs/model_metadata/*.json` 파일을 읽고 쓴다. 묶음·영상을 조회할 때마다 파일을 다시 읽는다(`batch()`는 영상 수 + 1번).
  2. 작업 폴더 이동 보정: `relocate_media`(196-238) + `_moved_file`(1012-1014). 서버 시작 때 한 번. 업로드·렌더 폴더 구조 지식(`<묶음>/<작업>/<이름>`, `<렌더 ID>/subtitled.mp4`)이 `reset_jobs._job_paths`(180)·`_render_paths`(200-201), `upload_storage`, `worker.render`(872)와 겹친다.
  3. 렌더 행: `create_render`·`render`·`update_render`(913-964). 약 52줄.
  4. 업로드 입력 검사: `safe_relative`·`MAX_RELATIVE_PATH_LENGTH`(66, 84-96). DB와 무관하고 제품 코드에서는 `upload_routes.py:39,108`만 쓴다. 성격은 `upload_storage.validate_upload_name` 옆이다.
  남는 핵심(등록·조회·상태 전이·저장)은 한 트랜잭션 규칙을 공유하므로 한 클래스로 두는 편이 맞다.
  부수 사항: 순환 의존을 피하려는 메서드 안 지연 import가 7곳이다(397, 439, 451, 613, 777, 780, 783). `store`↔`history`도 서로 import한다(store.py:42, history.py:129 지연). `model_metadata_dir`·`segmentation_metadata_dir`는 `settings.outputs`를 받지 않고 DB 경로에서 `path.parent.parent / 'outputs/...'`로 추측한다(같은 경로를 reset_jobs.py:212-213은 `settings.outputs`로 만든다. `config.py:99-111`에서 둘 다 `root` 아래 고정이라 지금은 같다).
- 고칠 방법: 나눈다면 1·2를 모듈 함수(`model_history.py`, `upload_storage` 또는 새 모듈)로 옮기고 `Store`에는 한 줄 위임 메서드를 남겨 테스트가 쓰는 `store.이름(...)` 호출을 유지한다. 4는 `upload_storage.py`로 옮기고 `upload_routes`·테스트의 import를 고친다. 3은 옮겨도 줄 수가 줄지 않아 권하지 않는다.
- 위험도: 중간(테스트 39개 파일이 `Store(`·`.complete(`·`store.job` 등을 167회 쓴다. `tests/test_workspace_move.py`가 `relocate_media`를, `test_whitebox_core_store.py:16`이 `from backend.app.store import Store, safe_relative, normalize_changes, natural_key`를 쓴다)
- 동작 변경 가능성: 없음(위임을 남기는 경우)
- 확인: `Store\(|\.complete\(|store\.job\b` count 검색 → tests 167회/39파일. `safe_relative` 검색 → store.py, upload_routes.py, test_whitebox_core_store.py. `relocate_media` 검색 → main.py:340, checkpoints.py 주석, test_workspace_move.py.
- 판정: 판단 필요(ENGINEERING 8.6 단계 5는 Store를 나누지 않았고 "내부 이름·호출 순서에 묶인 테스트의 정리"를 다음 후보로 남겼다(1104줄). 8.5 3단계는 `store.__all__`의 재export를 일부러 줄였으므로(1022줄) 4를 옮기면서 재export를 남기는 방식은 그 결정과 어긋난다)

#### A2-012
- 분류: 1 안 쓰는 코드(읽는 곳이 없는 응답 키)
- 위치: bangul-subtitle-windows/backend/app/store.py:325-326 (`restart_policy`, `resume_from_checkpoint`), 448-460 (`segmentation_report`)
- 현재: `batch()`가 묶음 상세에 상수 두 개(`'confirmed_decoder_windows'`, `True`)를 항상 넣는다. `_result()`는 auto·adaptive 영상의 결과를 줄 때마다 분할 기록 JSON을 읽고 원본 해시(`source_digest`)를 계산해 `segmentation_report`를 붙인다(자막 열기 GET과 저장 PUT마다).
- 고칠 방법: 두 상수 키는 지운다. `segmentation_report`는 화면이 쓰지 않으면 조립(448-460)과 `SEGMENTATION_AUDIT_VERSIONS`(68)를 지우고 이를 검사하는 테스트를 함께 정리한다.
- 위험도: 중간
- 동작 변경 가능성: 있음(API 응답 모양. `GET /api/batches/{id}`·SSE에서 키 2개, `GET/PUT /api/videos/{id}/subtitles`에서 키 1개가 사라진다)
- 확인: `restart_policy|resume_from_checkpoint` 를 저장소 전체(reference_project·node_modules·.git·refactor 제외)에서 검색 → store.py 한 파일뿐(프런트·테스트·문서 0건). `segmentation_report` 검색 → store.py, `tests/test_readable_cues.py:233-241`, `tests/test_whitebox_core_store.py:451-476`, `docs/SEGMENTATION_REPAIR_20261026.md:17`. 프런트 JS는 0건이고 `segmentation_quality`만 `frontend/transcript.js:161`이 읽는다. 같은 응답의 `restart_notice`·`stop_notice`는 `generation-controls.js:387-388`이 읽으므로 대상이 아니다.
- 판정: 판단 필요(API 응답 모양은 리팩토링에서 건드리지 않는 계약이다. `segmentation_report`는 테스트 전용 상태이고 문서에 사양으로 적혀 있다)

#### A2-018
- 분류: 5 읽기 어려운 코드(의미가 줄어든 마이그레이션 경로)
- 위치: bangul-subtitle-windows/backend/app/store_schema.py:66-67, 107-113
- 현재: `SCHEMA`는 무조건 삭제를 막는 옛 `recognition_no_delete` 트리거를 만들고, `migrate` 2단계가 곧바로 지운 뒤 초기화 예외가 있는 새 트리거로 다시 만든다. 새 DB(테스트의 `Store(path)` 포함)는 매번 "옛 트리거 생성 → DROP → 새 트리거 생성"을 거친다. `SCHEMA`에 새 트리거를 바로 넣으면 2단계는 옛 DB에서만 돈다.
- 고칠 방법: `SCHEMA`의 66-67을 `RESET_AWARE_NO_DELETE_TRIGGER` 내용(`IF NOT EXISTS` 포함)으로 바꾸고 2단계는 그대로 둔다.
- 위험도: 높음(인식 원본 보호 트리거)
- 동작 변경 가능성: 없음(최종 스키마는 같다). 단 `tests/test_db_safety.py:94`가 `SCHEMA`로 "처음 배포 때의 DB"를 만든다. `SCHEMA`를 바꾸면 그 테스트가 옛 트리거 교체 경로를 더는 거치지 않는다.
- 확인: `recognition_no_delete|SCHEMA\b|ADDED_COLUMNS` 검색 → store_schema.py, `tests/test_db_safety.py:16·94·102`, 테스트가 트리거를 직접 DROP하는 `test_whitebox_core_store.py:478`·`test_whitebox_core_summary.py:124`. 그 밖의 마이그레이션(`ADDED_COLUMNS` 11개 열)은 모두 지금 코드가 읽고 쓴다(`history_deleted_at`·`interval_seconds`·`segmentation_mode`·`subtitles_only`·`queued_at`·`skip_summary`·`make_questions`·`segmentation_timing`·`segmentation_note` 를 store.py에서 확인). **의미가 없어진 추가 열은 없다.**
- 판정: 판단 필요(스키마는 add-only 계약이고 이득이 "새 DB에서 DDL 2문장 절약"뿐이다. 옛 DB 올리기 검사가 약해지는 대가가 있다)


### 묶음 B1: 백엔드 작업 실행·입력

#### B1-005
- 분류: 4 문제를 일으킬 수 있는 코드
- 위치: bangul-subtitle-windows/backend/app/worker.py:752-758, 415-425; bangul-subtitle-windows/backend/app/clip_retry.py:223-229
- 현재: 인식 중 난 예외가 `JobStopped`·`InterruptedError`·`DomainError`가 아니면 모두 "GPU 연산 오류일 수 있다"로 본다. 모델이 GPU 에 올라가 있으면(`model_device == 'cuda'`) 예외 종류를 보지 않고 `compute_device.disable('whisper', ...)`를 부른다. `disable`은 프로세스가 끝날 때까지 CPU 로 고정한다(compute_device.py:206-213).
- 지금 일어나는 경로: GPU PC 에서 인식 도중 GPU 와 무관한 예외가 나는 경우. 예: `checkpoints.write`(checkpoints.py:172-179)나 `store.update_job`이 던지는 `sqlite3.OperationalError`(디스크 가득·DB 잠금)는 `DomainError`가 아니므로 이 분기로 들어와 음성 인식 GPU 가 서버 재시작 전까지 꺼지고 CPU 로 한 번 더 시도한다. GPU 가 없는 PC(개발 PC 포함)에서는 `speech_gpu_failed`가 False 라 영향이 없다.
- 고칠 방법: 리팩토링 범위에서는 손대지 않는다. 고친다면 `sqlite3.Error`·`OSError`를 GPU 판정 전에 그대로 올리는 한 줄을 두 곳(또는 B1-004 의 공통 메서드 한 곳)에 넣는다.
- 위험도: 높음(장치 폴백 동작이 바뀜, GPU 실기 검증 수단 없음)
- 동작 변경 가능성: 있음(GPU PC 에서 DB·디스크 오류 때 GPU 가 꺼지지 않고 바로 실패 처리됨)
- 확인: `def (disable|use|state)\b` 를 compute_device.py 에서 검색 → disable 이 프로세스 수명 동안 고정. `GPU|speech_gpu_failed` 를 docs/ENGINEERING.md 에서 검색 → 5.5(366-397줄) "폴백 직전에 항상 정지·취소를 먼저 확인한다"만 규정하고 예외 종류 구분은 규정하지 않음.
- 판정: 판단 필요(ENGINEERING 5.5 의 폴백 설계 범위. CTranslate2 오류는 전용 예외 형식이 없어 일부러 넓게 잡았을 수 있고, "실패 시 CPU 전환의 실제 동작은 미확인"(ENGINEERING.md:397)이다)

#### B1-006
- 분류: 1 안 쓰는 코드(테스트 전용)
- 위치: bangul-subtitle-windows/backend/app/worker.py:765-769, 800-821, 787-794 (가짜 모델용 경로), 124, 363, 370-371 (`model_factory`); bangul-subtitle-windows/backend/app/checkpoints.py:253, 264-265 (`transcribe(payload=None)` 기본값)
- 현재: `_process_job`의 `else` 갈래와 `_collect_iterator_segments`는 주석(766줄)대로 "테스트가 주입한 가짜 모델용 경로"다. 실제 `create_whisper_model` 결과는 항상 `feature_extractor`가 있어 이 갈래로 오지 않는다. finally 의 `generator.close()`도 이 갈래 전용이다. 같은 성격으로 `Checkpoints.transcribe`의 `payload=None` 기본값(없으면 다시 `open`)은 제품 코드(worker.py:751, 763)가 항상 payload 를 넘기므로 테스트만 쓴다.
- 고칠 방법: 지우려면 가짜 모델을 쓰는 테스트·합성 서버가 `feature_extractor`를 가진 가짜로 바뀌어야 한다. 범위가 넓어 이번 리팩토링에서는 그대로 두고 "테스트 전용 경로"라고 메서드 docstring 첫 줄에 밝히는 정도를 권한다(지금은 766줄 주석과 801줄 docstring 에만 있다).
- 위험도: 높음(지울 경우. 테스트 30여 파일과 Playwright 합성 서버에 닿음)
- 동작 변경 가능성: 없음(제품 경로), 지우면 테스트 기반이 바뀜
- 확인: `model_factory` 를 앱 전체 `*.py,*.bat,*.sh,*.cjs` 에서 검색 → 제품 코드는 main.py(9)·upload_routes.py(5)·analysis_service.py(2)·worker.py(5)가 전달만 하고, 값을 넣는 곳은 tests 의 test_*.py 25개 파일과 합성 서버 run_analysis_browser.py·run_review_browser.py·run_waveform_browser.py·run_analysis_smoke.py·run_analysis_quality.py 뿐(실행 bat·sh 0건). `feature_extractor` 검색 → 제품 코드는 worker.py:747, checkpoints.py:294 두 곳. `\.transcribe\(` 에 payload 없이 부르는 곳 검색 → tests/test_checkpoint_transcribe_paths.py:102·293, test_readable_cues.py:393·398, test_whitebox_core_checkpoints.py:237 (전부 테스트).
- 판정: 판단 필요(테스트 전용 코드. 지우지 않는 쪽을 권함)

#### B1-008
- 분류: 6 구조 문제
- 위치: bangul-subtitle-windows/backend/app/worker.py:72-73, 82-106, 844-926
- 현재: 큐·스레드·모델 적재·묶음 순서·음성 인식을 맡는 `worker.py`(926줄) 안에 MP4 렌더(FFmpeg 명령 조립, fontconfig 설정 파일, 감시 루프, 종료 처리 약 120줄)가 함께 있다. 847줄 주석이 이유를 적어 두었다: "FFmpeg 실행 검증 수단이 이 환경에 없어 별도 모듈로 분리하지 않았다(리팩토링 계획 단계 5)".
- 고칠 방법: `render.py`(가칭)로 `SUBTITLE_FILTER`·`subtitle_filter`·`render_environment`·렌더 본체·종료 처리를 옮기고 `Worker.render`는 위임만 한다. `self.process`는 `close()`가 다른 스레드에서 읽으므로(286-288) Worker 에 남기거나 렌더 객체가 `terminate()`를 제공해야 한다.
- 위험도: 중간
- 동작 변경 가능성: 없음(옮기기만 할 때). 테스트가 모듈 경로에 묶여 있어 함께 고쳐야 한다.
- 확인: `render_environment|subtitle_filter|worker\.subprocess|_stop_ffmpeg` 를 앱 전체 `*.py` 에서 검색 → tests/test_prepare_ffmpeg.py:25 가 `from backend.app.worker import render_environment`, prepare_ffmpeg.py:57 주석이 `worker.subtitle_filter`를 가리킴. tests/test_whitebox_core_worker.py:493-495·511 이 `worker_module.subprocess.Popen`·`worker_module.os.name`을 patch 한다.
- 판정: 판단 필요(worker.py:847 주석이 분리하지 않은 이유를 적어 둠. 지금은 `prepare_ffmpeg.py`로 FFmpeg 를 받을 수 있어 그 이유가 아직 유효한지 사용자·주 담당이 정해야 한다)

#### B1-009
- 분류: 4 문제를 일으킬 수 있는 코드(임시 파일 정리)
- 위치: bangul-subtitle-windows/backend/app/worker.py:871 (`captions.srt`), 102-105 (`fonts.conf`), 905-916
- 현재: 렌더마다 `outputs/<render_id>/captions.srt`(자막 전문)와, Linux 에서 글꼴 폴더가 있으면 `fonts.conf`를 쓴다. 렌더가 성공해도 실패해도 지우지 않는다(지우는 것은 `partial.mp4`뿐). 묶음을 초기화할 때 폴더째 옮겨질 때까지 남는다.
- 지금 일어나는 경로: MP4 를 한 번이라도 만들면 그 렌더 폴더에 두 파일이 남는다. 크기는 수 KB~수백 KB 라 디스크 문제는 아니고, FFmpeg 실패 원인을 재현할 때는 오히려 쓸모가 있다.
- 고칠 방법: 지운다면 `render`의 `finally`에서 두 파일을 `unlink(missing_ok=True)` 한다.
- 위험도: 낮음
- 동작 변경 가능성: 있음(디스크에 남는 파일이 달라짐. API·화면에는 영향 없음)
- 확인: `captions\.srt|fonts\.conf|partial\.mp4|subtitled\.mp4` 를 앱 전체 `*.py,*.cjs,*.js` 에서 검색 → `captions.srt`를 읽거나 지우는 코드는 worker.py 밖에 0건. reset_jobs.py:194-204 는 렌더 폴더를 통째로 격리하므로 초기화 때는 함께 사라진다. 테스트는 `partial.mp4`·`subtitled.mp4`만 본다(test_whitebox_core_worker.py:490·515).
- 판정: 판단 필요(남겨 둔 이유가 문서에 없고 이득이 작다. 실패 재현용으로 남길지 사용자가 정할 일)

#### B1-012
- 분류: 1 안 쓰는 코드(안 쓰는 인자, 테스트 이음새)
- 위치: bangul-subtitle-windows/backend/app/checkpoints.py:73-79 (`checkpoint_manager(store, settings, job)`)
- 현재: `job` 인자를 받지만 `Checkpoints(store, settings)`만 만든다. docstring 은 이 함수를 "patch 이음새"라고 설명한다.
- 고칠 방법: 지운다면 호출 3곳(worker.py:737, upload_routes.py:260, 286)과 테스트 가짜 3곳을 함께 고친다.
- 위험도: 중간
- 동작 변경 가능성: 없음
- 확인: 위와 같은 검색 → tests/test_worker_pipeline_contract.py:97-99 의 가짜 `manager(store_arg, settings_arg, job)`가 `job['id']`를 추적 기록에 쓴다. tests/test_basis_dispatch.py:20, test_whitebox_core_checkpoints.py:81 은 인자 3개로 직접 부른다.
- 판정: 판단 필요(제품 코드는 안 쓰지만 기준선 테스트의 가짜가 이 인자에 의존한다. 8.5 3단계는 "테스트를 고칠 가치가 없으면 남긴다"는 기준을 썼다. ENGINEERING.md:1022)

#### B1-017
- 분류: 4 문제를 일으킬 수 있는 코드(잠금 안의 무거운 파일 I/O)
- 위치: bangul-subtitle-windows/backend/app/checkpoints.py:98-126 (`identity` → 120줄 `sha256_file(source)`), 181-201 (`open`); 부르는 쪽 bangul-subtitle-windows/backend/app/upload_routes.py:235-268, 274-294
- 현재: `open()`은 매번 `identity()`를 만들고, `identity()`는 원본 영상 전체의 SHA-256 을 계산한다(수 GB 면 수 초~수십 초). 재시작·재시도 라우트는 이 `open()`을 앱 전체 잠금 `with control:` 안에서 부른다. 재시작은 멈춘 영상마다 한 번씩 부른다. 그 뒤 Worker 가 `_process_job`에서 같은 파일을 또 한 번 해시한다(worker.py:738).
- 지금 일어나는 경로: 인식이 시작된 큰 영상이 여러 개 든 묶음을 일시중지했다가 '재시작'을 누른다 → 라우트가 `control`을 쥔 채 영상마다 전체 해시 + `audio.npy` 해시를 한다 → 그동안 다른 묶음의 저장·일시중지·업로드 등록이 기다린다. 8.6 3단계는 업로드에서 같은 문제를 잠금 밖으로 뺐다(ENGINEERING.md:1065). 재시작·재시도는 그대로다.
- 고칠 방법: 리팩토링(동작 유지) 범위 밖이다. 고친다면 해시 검사를 잠금 밖에서 하고 잠금 안에서는 상태만 재확인하는 업로드와 같은 방식이 후보다. `identity`의 `source_sha256` 자체는 "같은 파일인가"의 근거이므로 없애면 안 된다(checkpoints.py:103-104).
- 위험도: 높음(동시성·체크포인트 신원)
- 동작 변경 가능성: 있음(잠금 범위)
- 확인: upload_routes.py:225-295 를 읽어 `with control:` 안에서 `checkpoint_manager(...).open(...)`을 부르는 것을 확인. `regular_media_file` 를 앱 전체에서 검색 → `identity`의 지연 import 는 tests/test_whitebox_core_checkpoints.py:160·389 가 `backend.app.file_safety.regular_media_file`을 patch 하기 위한 이음새다(모듈 수준 import 로 옮기면 그 테스트가 깨진다).
- 판정: 판단 필요(실제 지연 시간을 재지 않았고, 호출부는 다른 묶음 파일이다. 8.6 "하지 않은 것"에는 없다)

#### B1-020
- 분류: 4 문제를 일으킬 수 있는 코드(원칙 불일치)
- 위치: bangul-subtitle-windows/backend/app/clip_retry.py:58 (`av.open(str(path), mode='r', metadata_errors='ignore')`), bangul-subtitle-windows/backend/app/media_probe.py:98
- 현재: media_probe 머리 설명의 원칙은 "확장자로 고른 demuxer 로만 연다", "protocol_whitelist='file' 로 로컬 파일 외 프로토콜을 막는다"(media_probe.py:10-12)다. 그런데 `decode_clip`은 프로토콜 제한 없이, 형식도 자동 판별로 연다. `require_audio_track`(98)도 프로토콜은 막지만 demuxer 는 지정하지 않는다. 체크포인트 준비(checkpoints.py:219)는 faster-whisper 의 `decode_audio`를 써서 앱이 옵션을 줄 수 없다.
- 지금 일어나는 경로: 댈 수 없다. 이 경로의 파일은 업로드 때 `probe`가 demuxer·컨테이너를 이미 확인했고 `regular_media_file`로 링크도 거른다. 업로드 뒤 디스크에서 파일을 바꿔치기하는 경우만 남는다.
- 고칠 방법: 맞춘다면 `decode_clip`에 `options=LOCAL_FILE_ONLY`를 더한다(B1-019 와 같은 상수).
- 위험도: 중간
- 동작 변경 가능성: 있음(외부 참조를 가진 컨테이너에서 여는 동작이 달라질 수 있음)
- 확인: 위 B1-019 와 같은 검색 결과. tests/test_clip_retry.py 는 `decode_clip`을 대부분 patch 하고 한 곳(:23 import)에서 직접 쓴다.
- 판정: 판단 필요(일어나는 경로를 대지 못함. 보안 원칙을 어디까지 맞출지는 결정 사항)


### 묶음 B2: 백엔드 자막·사전·다운로드

#### B2-002
- 분류: 6 구조 문제 (모듈 이름과 역할 불일치)
- 위치: bangul-subtitle-windows/backend/app/sentence_segmentation.py:1-15, bangul-subtitle-windows/backend/app/adaptive_segmentation.py:1-22, bangul-subtitle-windows/backend/app/segmentation.py:128, bangul-subtitle-windows/backend/app/subtitle_reflow.py:442
- 현재: (1) `sentence_segmentation.py`는 문장 분할이 아니라 "Kiwi 공용 인스턴스 + 시각 단위 + 보호 쌍" 도구 모음이고, 지금은 자막과 무관한 `question_generation.py:53`, `summary_style.py:23`도 Kiwi를 여기서 가져간다. 머리 주석 5줄은 사용자를 "adaptive_segmentation, 테스트 픽스처"로만 적어 실제와 다르다. (2) `adaptive_segmentation.py`는 가독성 분할이 아니라 공용 검증 계약이며, 머리 주석 4-7줄이 "이름과 다르다, 테스트 patch 대상이라 유지한다"고 스스로 밝힌다. (3) `segmentation._atoms`(글자 비례 추정 허용)와 `subtitle_reflow._atoms`(추정 금지)가 같은 이름의 다른 함수다.
- 고칠 방법: 확실한 부분은 `sentence_segmentation.py` 머리 주석 5줄의 사용자 목록을 실제(`adaptive_segmentation`/`subtitle_reflow`, `question_generation`, `summary_style`, 테스트 픽스처)로 고치는 것뿐이다. 파일 이름 변경(예: `sentence_segmentation` → Kiwi 도구 모듈, `adaptive_segmentation` → 재구성 계약 모듈)과 두 `_atoms`의 이름 구분은 import 11개 파일과 테스트 patch 문자열(`backend.app.adaptive_segmentation.adaptive_regroup`, test_basis_segmentation.py·test_whitebox_text.py:395)을 함께 고쳐야 한다.
- 위험도: 중간
- 동작 변경 가능성: 없음 (이름만)
- 확인: `sentence_segmentation|adaptive_segmentation` 파일 목록 검색 → backend 7개(question_generation, summary_style, store, subtitle_reflow, segmentation, 자기 자신 2개), tests 4개(summary_fixtures, test_whitebox_text, test_readable_cues, test_basis_segmentation).
- 판정: 판단 필요 (ENGINEERING 8.5 4단계가 `sentence_segmentation.py`를 "공용 도구만 남김"으로 정리하면서 이름을 유지했고, adaptive_segmentation.py:7이 이름 유지 사유를 명시한다. 주석 수정만은 고칠 목록으로 봐도 된다)

#### B2-007
- 분류: 2 중복 코드 ("8초·48자 초과" 판정 6벌, 허용 오차가 서로 다름)
- 위치: bangul-subtitle-windows/backend/app/subtitle_reflow.py:106-107, 273, 290-291, 401, 577, 607
- 현재: "자막이 너무 긴가"를 6곳이 따로 쓴다. 106(`quality`)·401(`_joined_cue`)·607(`_partition`)은 `MAX_SECONDS + TIME_TOLERANCE`와 비교하고, 273(`_select_sources`)·291(`_oversized`)·577(`_cue_shape_cost`)은 오차 없이 `MAX_SECONDS`와 비교한다. 그래서 길이 8.0005초 자막은 "재구성 대상으로는 뽑히지만(273) 품질 지표로는 길지 않다(106)".
- 고칠 방법: 안전한 부분만: 273줄 조건(`measure['characters'] > MAX_CHARS or measure['duration'] > MAX_SECONDS`)은 291줄 `_oversized(source)`와 식이 같으므로 `_oversized(source)` 호출로 바꾼다. 오차 유무를 하나로 통일하는 것은 경계값에서 대상 선택·비용이 달라진다.
- 위험도: 높음 (통일할 경우. 분할 결과와 정책 이름에 닿음) / 낮음 (273줄만 `_oversized`로 바꿀 경우)
- 동작 변경 가능성: 있음 (오차를 통일하면 8.000~8.001초 구간의 선택·벌점이 바뀐다)
- 확인: `MAX_SECONDS|MAX_CHARS` → subtitle_reflow.py 106,107,273,291,336,337,401,577,607. 테스트는 `rf.MAX_BLOCK_CHARS`만 patch(test_whitebox_text.py:1009).
- 판정: 판단 필요 (ENGINEERING 5.3·SEGMENTATION_REPAIR 정책 값이고, subtitle_reflow.py:49 주석이 "규칙을 바꾸면 이름도 바꾼다"고 요구한다. 273줄 한 곳의 `_oversized` 재사용은 고칠 목록으로 봐도 된다)

#### B2-009
- 분류: 2 중복 코드 (숫자 세기 정규식 두 벌, 내용이 다름)
- 위치: bangul-subtitle-windows/backend/app/sentence_segmentation.py:21, bangul-subtitle-windows/backend/app/subtitle_reflow.py:80
- 현재: "하나, 둘, 셋" 숫자 세기를 알아보는 정규식이 두 개다. `sentence_segmentation._COUNT`는 `하나~여섯|일|이|삼|시작` + 구두점 `[,~!?.…]`, `subtitle_reflow.COUNT`는 `하나~여섯|일~십|\d+` + 구두점 `[.!?,…]`. 앞의 것은 `is_protected_pair`(경계 보호), 뒤의 것은 `_countdown_indices`(재구성 제외)에 쓰여 같은 발화를 서로 다르게 본다(예: "사", "5"는 뒤쪽만, "시작", "하나~"는 앞쪽만 맞는다).
- 고칠 방법: 하나로 합치려면 두 집합의 합집합이나 한쪽 기준을 골라야 하는데 어느 쪽이든 경계 보호나 재구성 제외 결과가 달라진다. 합치지 않는다면 두 상수 주석에 서로의 위치와 "일부러 다르다/우연히 다르다"를 적는다.
- 위험도: 높음 (합칠 경우 분할 결과가 바뀜)
- 동작 변경 가능성: 있음
- 확인: `_COUNT\b` → sentence_segmentation.py:21,104 뿐. `\bCOUNT\b` → subtitle_reflow.py:80,254 뿐(테스트 결과는 SQL `COUNT(*)`).
- 판정: 판단 필요 (분할 정책 `readable-cues-v3`의 일부. 차이가 의도인지 문서에 근거가 없다. subtitle_reflow.py:49)

#### B2-010
- 분류: 2 중복 코드 (자막 시간표 검증 여러 벌)
- 위치: bangul-subtitle-windows/backend/app/adaptive_segmentation.py:61-73, bangul-subtitle-windows/backend/app/subtitle_results.py:18-34, bangul-subtitle-windows/backend/app/segment_edits.py:81-85, bangul-subtitle-windows/backend/app/subtitle_exports.py:62-66, bangul-subtitle-windows/backend/app/sentence_segmentation.py:58-60
- 현재: "문구가 비어 있지 않고, 시각이 유한하고, 시작 < 끝, 앞 자막 끝 이후, 영상 길이 이내"를 다섯 곳이 따로 검사한다. 특히 `validate_timeline`(ValueError, 오차 1e-6, bool 검사 없음)과 `validate_generated_segments`(DomainError 한글 문구, 오차 0.001, bool 검사·`start < 0` 검사 있음)는 구조가 거의 같다. 나머지는 예외 종류·문구·허용 조건(`timed_cues`는 `start <= end` 허용, `segment_edits`는 겹침을 따로 계산)이 다르다. 묶음 밖 checkpoints.py:391 에도 한 벌 있다.
- 고칠 방법: 한 함수로 합치면 허용 오차(1e-6 ↔ 0.001)나 화면 오류 문구 중 하나가 바뀐다. 합치지 않고 줄이려면 "bool 이 아닌 유한한 수" 한 조각만 공용 술어(예: `adaptive_segmentation.is_finite_number(value)`)로 뽑아 subtitle_results.py:27-29, segment_edits.py:81-82 에서 쓰는 정도다(B2-004 의 `is_valid_interval`도 이 술어를 쓸 수 있다).
- 위험도: 중간 (술어만 뽑을 때) / 높음 (검증 통합 시 저장 거부 조건이 달라짐)
- 동작 변경 가능성: 있음 (통합 시 오차·문구) / 없음 (술어만)
- 확인: 각 위치를 직접 읽어 조건을 대조했다. `validate_timeline` 호출: adaptive_segmentation.py:81, subtitle_reflow.py:155,193,332. `validate_generated_segments` 호출: store.py:51 import.
- 판정: 판단 필요 (화면 오류 문구와 저장 거부 조건은 계약. 공용 술어 추출만은 고칠 목록으로 봐도 된다)

#### B2-015
- 분류: 5 읽기 어려운 코드 (실제와 맞지 않는 화면 문구)
- 위치: bangul-subtitle-windows/backend/app/term_dictionary.py:88, bangul-subtitle-windows/backend/app/batch_download.py:302
- 현재: (1) term_dictionary.py:88 은 올바른 표현이 잘못됐을 때 `'{index}번 항목의 표현·사유·오인식 배열을 확인해주세요.'`라고 안내하는데, 지금 CSV 에는 '사유' 열도 '오인식 배열'도 없다(옛 형식의 낱말). (2) batch_download.py:302 는 **목차**(analysis) ZIP 을 만드는 중 목차 저장본이 바뀌었을 때 `'요약 저장본이 변경되었습니다. …'`라고 안내한다. 같은 함수 docstring(296줄)은 "계획 뒤 목차가 바뀌었으면 409"라고 적는다.
- 고칠 방법: 문구를 실제에 맞게 바꾼다면 (1) "…번 항목의 correct 표현을 확인해주세요(앞뒤 공백 없는 1~100자 한 줄)", (2) "목차 저장본이 변경되었습니다. …". 테스트가 두 문구를 직접 단언하는 곳은 없다.
- 위험도: 낮음
- 동작 변경 가능성: 있음 (화면에 보이는 오류 문구가 바뀐다)
- 확인: `표현·사유·오인식|요약 저장본이 변경` (`*.py,*.js,*.cjs,*.json`) → 정의 두 줄뿐, 테스트·fixture·프런트 참조 0건.
- 판정: 판단 필요 (화면 오류 문구는 계약. ENGINEERING 8.6 단계 4 "하지 않은 것: 낡은 화면 문구(사용자 확인 필요)". 같은 유형의 "요약 → 목차" 오기는 REFACTORING.md 79줄에서 별도 fix 커밋으로 고친 전례가 있다)

#### B2-017
- 분류: 2 중복 코드 (조사 목록 두 벌, 내용이 다름)
- 위치: bangul-subtitle-windows/backend/app/term_dictionary.py:36, bangul-subtitle-windows/backend/app/dictionary_learning.py:27-28
- 현재: 한국어 조사·어미 목록이 두 개다. `term_dictionary.PARTICLES`(용어 뒤에 붙어도 같은 용어로 보는 조사, 정규식 조각)에는 `이라·라고·이다`가 있고, `dictionary_learning.SUFFIXES`(양쪽에서 떼어 낼 조사)에는 `이었다·에서는·에게서·으로는`이 있다. 나머지 22개는 같다. 한쪽에만 조사를 더하면 "검토 화면은 알아보는데 사전 후보는 조사를 못 떼는" 식으로 어긋난다.
- 고칠 방법: 한 튜플(예: `term_dictionary.PARTICLE_WORDS`)에서 `PARTICLES` 정규식 조각과 `SUFFIXES`를 둘 다 만들 수 있지만, 그러면 두 목록이 합집합이 되어 매칭·후보 결과가 달라진다. 합치지 않는다면 두 상수 주석에 서로의 위치와 차이를 적는다.
- 위험도: 높음 (합칠 경우 사전 매칭·사전 후보가 달라짐)
- 동작 변경 가능성: 있음
- 확인: `PARTICLES|SUFFIXES` → term_dictionary.py:36,216 / dictionary_learning.py:27,59 뿐(다른 결과는 `VIDEO_SUFFIXES`·`AUDIO_SUFFIXES`).
- 판정: 판단 필요 (목록 차이가 의도인지 문서 근거 없음. test_whitebox_dictionary.py:161-174, 431-436 이 지금 동작을 고정)

#### B2-025
- 분류: 4 문제를 일으킬 수 있는 코드 (이벤트 루프에서 동기 폴더 삭제)
- 위치: bangul-subtitle-windows/backend/app/batch_download.py:500-507, 530-537 (호출: bangul-subtitle-windows/backend/app/batch_download_routes.py:79, 95, 102)
- 현재: `release()`는 잠금(`self.lock`)을 잡고 `_cleanup_task` → `shutil.rmtree(작업 폴더)`를 한다. 이 `release`를 `async def batch_download_file`이 스레드로 넘기지 않고 직접 부른다. 실제 경로: ZIP 전송이 끝나면 `stream_zip`의 `finally`(routes 95줄)가 이벤트 루프 스레드에서 `manager.release(task, True)`를 불러 `download.zip`(최대 `batch_max_bytes`)이 든 폴더를 그 자리에서 지운다. 같은 순간 다른 요청 스레드의 `status()` → `cleanup()`이 잠금을 잡고 만료 폴더를 지우는 중이면 이벤트 루프가 그 삭제가 끝날 때까지 잠금을 기다린다. 그동안 SSE·다른 async 응답이 멈춘다.
- 고칠 방법: 라우트에서 `await asyncio.to_thread(manager.release, task, complete)`로 넘기는 방법이 있으나, 호출 자리가 async 생성기의 `finally`(연결 끊김·취소 중에도 실행)와 W7·W8 수정 지점이라 순서(생성기 닫기 → 반납 → 삭제)를 깨지 않는지 확인이 필요하다. 다른 방법: `release`는 상태만 바꾸고 폴더 삭제는 생성 스레드의 유휴 정리(`_run`의 `queue.Empty` → `cleanup()`)에 맡긴다.
- 위험도: 높음 (동시성, Windows 에서 열린 ZIP 삭제 순서 W8)
- 동작 변경 가능성: 있음 (폴더가 지워지는 시점)
- 확인: batch_download_routes.py:60-108 을 직접 읽음(`acquire`만 `asyncio.to_thread`, `release` 세 곳은 직접 호출). 삭제 시간이 실제로 문제 될 만큼 긴지는 측정하지 않았다.
- 판정: 판단 필요 (운영 전제가 "한 PC 한 사람"(ENGINEERING 8.6 목적 절)이라 영향이 작을 수 있고, 고치려면 W7·W8 회귀 지점을 건드린다. 실측 근거 없음)

#### B2-026
- 분류: 4 문제를 일으킬 수 있는 코드 (작업 기록이 메모리에 남음)
- 위치: bangul-subtitle-windows/backend/app/batch_download.py:97, 119-123, 230-236, 509-515
- 현재: `self.tasks`에 넣은 작업 dict 는 묶음 초기화(`forget_batch`) 때만 지워진다. 내려받았거나 취소·실패·만료된 작업도 프로세스가 끝날 때까지 남고, 화면이 진행률을 물을 때마다(`status` → `cleanup`) 표 전체를 훑는다. 작업 하나는 `files`·`excluded` 목록을 통째로 들고 있다.
- 고칠 방법: 끝난 상태(`downloaded`·`cancelled`·`failed`·`expired`)이고 임대가 없으며 폴더 정리가 끝난 작업을 일정 시간 뒤 표에서 지우는 방법이 있다. 다만 화면이 끝난 작업의 상태를 다시 물으면 404("서버가 재시작됐다면 다시 요청해주세요", 223줄)가 되므로 화면 흐름 확인이 필요하다.
- 위험도: 중간
- 동작 변경 가능성: 있음 (오래된 작업 ID 조회가 404 로 바뀜)
- 확인: `self.tasks`에서 `del`·`pop` 하는 곳 → batch_download.py:123(`forget_batch`) 한 곳뿐(파일 전체를 읽어 확인).
- 판정: 판단 필요 (ENGINEERING 8.6 "이번에 하지 않은 것": "ZIP 작업 기록이 메모리에 남는 것(프로세스 수명 동안) … 고치지 않았다". 다시 발견한 것이므로 고칠 목록에 넣지 않는다)

#### B2-027
- 분류: 2 중복 코드 (파일 이름 안전 처리 두 벌, 규칙이 다름)
- 위치: bangul-subtitle-windows/backend/app/download_names.py:34, 79-83 (상대: bangul-subtitle-windows/backend/app/analysis_exports.py:30-35), 사용: bangul-subtitle-windows/backend/app/batch_download.py:431-434
- 현재: 다운로드 이름 줄기를 안전하게 만드는 함수가 둘이다. `download_names._safe_stem`: NFC 정규화, 금지 문자 `[<>:"/\\|?*\x00-\x1f\x7f]` → `_`, 앞뒤 공백·점 제거, 90자, 예약 이름(`CON` 등, `file_safety.WINDOWS_RESERVED_NAME`)이면 앞에 `_`. `analysis_exports.safe_stem`: NFC 없음, `\x7f` 미포함, 70자, 예약 이름이면 `'영상'`으로 통째 교체, 확장자는 `rsplit('.', 1)`로 뗌(앞쪽은 `PurePosixPath.stem`). 일괄 ZIP 한 흐름 안에서 항목 이름은 앞의 것(`download_filename`), 목차 ZIP 의 폴더 이름은 뒤의 것(batch_download.py:434)을 써서, macOS 에서 올린 NFD 한글 이름이 한쪽만 NFC 로 바뀐다.
- 고칠 방법: `analysis_exports.safe_stem`이 `download_names._safe_stem`(공개 이름으로 바꿔서)을 쓰게 하면 한 벌이 되지만 목차 다운로드 파일·폴더 이름이 달라진다(70자 → 90자, 예약 이름 처리, NFC).
- 위험도: 높음 (다운로드 파일 이름은 계약)
- 동작 변경 가능성: 있음 (목차 파일·ZIP 폴더 이름)
- 확인: `def safe_stem|def _safe_stem|UNSAFE_CHARACTERS|WINDOWS_RESERVED_NAME` → analysis_exports.py:30, download_names.py:27,34,79,82,83, file_safety.py:31, upload_storage.py:30(주석). 한글·Windows 금지 문자 처리 자체(`_safe_stem`·`_fit`)는 읽어 본 범위에서 결함을 찾지 못했다(바이트 상한은 꼬리를 지키고 줄기를 UTF-8 글자 경계에서 자름, 음수 예산 W9 방어 있음).
- 판정: 판단 필요 (공통 지시 "다운로드 파일 이름 = 동작이 바뀜". 상대 파일은 묶음 C1 소관)


### 묶음 C1: 백엔드 목차

#### C1-002
- 분류: 4 문제를 일으킬 수 있는 코드
- 위치: bangul-subtitle-windows/backend/app/analysis_model.py:297, 343, 392-401, 417
- 현재: llama-server 요청 실패를 `(OSError, ValueError, urllib.error.URLError)`로 잡는다(`URLError`는 `OSError`의 하위라 중복 표기). `http.client.HTTPException` 계열(`IncompleteRead`, `InvalidURL`)은 여기에 들지 않는다. 또 GPU→CPU 다시 하기(392-401)는 `_generate_once`가 던진 `DomainError`에만 듣는다.
- 걸리는 경우: (a) 응답 본문을 받는 도중 서버가 죽으면 `json.load(response)`가 `IncompleteRead`를 낼 수 있다 → 일반 예외로 올라가 화면 문구가 "목차 생성에 실패했습니다…"(analysis_service.py:285)가 되고 GPU 였다면 CPU 다시 하기도 건너뛴다. (b) `start()` 전에 `token_count`/`prompt_tokens`를 부르면 `self.port`가 None 이라 `InvalidURL`. 지금 호출자는 모두 `start()`를 먼저 부른다(analysis_topics.py:171, summary_generation.py:137, question_generation.py:301). (c) GPU 서버가 생성과 생성 사이에 죽으면 `_Caller.fits`의 `prompt_tokens`(343)가 503 을 던지는데 이 경로에는 CPU 다시 하기가 없다.
- 고칠 방법: 세 except 에 `http.client.HTTPException`을 더하고 중복인 `urllib.error.URLError`를 뺀다. (c)는 C1-001 을 고치면 다음 `generate` 의 `start()`가 다시 띄우므로 따로 손대지 않는다.
- 위험도: 낮음
- 동작 변경 가능성: 있음((a) 경우의 화면 문구가 일반 문구에서 '…생성에 실패했습니다…'(421)로, error_code 가 ANALYSIS_FAILED 에서 없음으로 바뀐다)
- 확인: 실제 발생은 재현하지 않았다. (a)는 비스트리밍 응답이라 창이 좁고, (b)는 호출 순서상 지금은 안 일어난다.
- 판정: 판단 필요(일어나는 경로를 실행으로 보이지 못했다. 예외 계층에서 읽은 것)

#### C1-003
- 분류: 4 문제를 일으킬 수 있는 코드
- 위치: bangul-subtitle-windows/backend/app/analysis_model.py:264-267, 276-284, 287-300, 302-312, 416
- 현재: llama-server 수명 관리의 남은 틈 네 가지.
  1. 고아 프로세스: 이 모듈 자체에는 부모가 죽을 때 자식을 끝내는 장치가 없다. 실행기(`run_windows.py:621-658` Job Object, 416-419 `killpg`)가 맡는다. 실행기를 거치지 않고 서버를 띄우면(직접 uvicorn, 측정 스크립트 강제 종료) llama-server(약 3GB)가 남는다.
  2. 포트: 빈 포트를 받아 닫은 뒤 llama-server 가 그 포트를 쓴다(264-267). 그 사이 다른 프로세스가 가져가면 시작 실패 503 이 되고 GPU 실행기였다면 GPU 가 꺼진다(248-252).
  3. 생성 한도 900초(416)를 넘겨도 서버를 닫지 않는다. `--parallel 1`이라 서버가 그 생성을 계속하면 다음 요청이 뒤에 선다(llama-server b11789 가 연결 끊김에 생성을 멈추는지는 확인하지 못했다).
  4. `_await_server`가 한도 초과 때 `self.close()`를 부르고(299) 바로 `_launch`의 `except BaseException`이 또 부른다(282-284). 해는 없고 `tests/test_whitebox_core_analysis.py:263-266`이 한 번 불림을 고정한다.
- 고칠 방법: 1은 지금 설계(실행기 의존)를 유지. 2는 발생 빈도가 낮아 유지. 3은 시간 초과(`TimeoutError`)일 때만 `self.close()`를 부르는 안이 있으나 확인 뒤 결정. 4는 손대지 않는다.
- 위험도: 높음(프로세스 수명·동시성)
- 동작 변경 가능성: 있음(3을 고치면 시간 초과 뒤 서버를 다시 띄운다)
- 확인: `Job ?Object|killpg|start_new_session|CREATE_NEW_PROCESS_GROUP` 을 앱 전체 `*.py·*.bat·*.sh` 에서 검색 → run_windows.py 에만 있음. analysis_model.py 에는 없음.
- 판정: 판단 필요(ENGINEERING 8.6 "이번에 하지 않은 것": Linux `PR_SET_PDEATHSIG`는 교착 위험으로 하지 않고 실행기의 프로세스 그룹 종료에 의존한다고 적혀 있다)

#### C1-008
- 분류: 6 구조 문제
- 위치: bangul-subtitle-windows/backend/app/analysis_schema.py:50-59 (영향: analysis_service.py:156-162, 283 / analysis_compat.py:131-132 / analysis_overview.py:72 / analysis_routes.py:94-98)
- 현재: `SourceContractError(ValueError)`와 `DomainError`가 둘 다 "화면에 보여도 되는 문구 + code + status"를 가진다. 그래서 (a) `except (DomainError, SourceContractError)` 쌍이 analysis_service.py:283, summary_service.py:72, 213, 239, 293, 476 에 반복되고, (b) 바꿔 던지는 곳이 서로 다르다: analysis_service.py:162 는 code 를 넘기고 summary_service.py:235 는 code 를 버린다. (c) main.py 의 처리기는 `DomainError`만 안다(main.py:386-396). 다운로드 경로에서 `saved_km101`의 `validate_source`·`capture_source`(analysis_compat.py:131-132)나 `analysis_overview.save`의 `validate_source`(72)가 `SourceContractError`를 던지면 준비된 409 문구 대신 500 "요청을 처리하지 못했습니다…"가 나간다.
- 고칠 방법(안): `SourceContractError`를 `DomainError`도 상속하게 한다(`class SourceContractError(DomainError, ValueError)`, 생성자 인자 순서 `(code, message, status)`는 유지). 그러면 (a)의 쌍과 (b)의 변환을 지울 수 있고 (c)가 409 + code 로 나간다.
- 위험도: 중간(기존 `except DomainError`가 이 예외도 잡게 된다. analysis_model.py:248, 394, analysis_topics.py:72, question_generation.py:365 등은 그 안에서 `SourceContractError`가 나지 않는 것으로 읽었지만 전부 확인하지는 않았다)
- 동작 변경 가능성: 있음(손상된 고정 입력 등 오류 경로의 응답이 500 에서 409 + 전용 문구로 바뀐다)
- 확인: `SourceContractError` 를 backend/app 에서 검색 → analysis_schema, analysis_service, summary_service 뿐(main.py 0건). `exception_handler` 를 main.py 에서 검색 → DomainError, Exception 둘.
- 판정: 판단 필요(500 이 되는 경로는 DB 의 source_snapshot 이 손상됐거나 영상 상태가 completed 가 아닐 때뿐이라 실제 발생을 보이지 못했다. 응답 모양이 바뀐다)

#### C1-009
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/backend/app/analysis_validation.py:26-35 / analysis_schema.py:197-200, 213-231, 316-326 / analysis_compat.py:23-41, 46-52, 76-80, 126-127
- 현재: analysis_schema·analysis_validation·analysis_compat 사이에 겹치는 검증 세 가지.
  1. "dict → JSON 문자열 → `model_validate_json(strict=True)`" 왕복 검증이 `closed()`(analysis_validation.py:33)와 `validate_source`(analysis_schema.py:226)에 같은 예외 묶음으로 따로 있다. `closed()`의 제품 호출은 `km101` 한 곳(analysis_compat.py:101)인데 문구는 "모델의 분석 구조·타입을 검증하지 못했습니다"(모델 출력이 아니라 km101 투영 검증이다).
  2. 결과 형식 버전 검사가 `validate_result`(31), `km101`(76-77), `saved_km101`(126-127), `analysis_status.current`(57) 네 곳에 있다. 76-77 과 126-127 은 문구까지 같다.
  3. 이미 검증된 `SourceSnapshot`을 다시 검증한다(`revalidate_instances='always'`). km101 다운로드 한 번에 `validate_source`가 같은 입력에 5회(saved_km101:131 → validate_result:30 → snapshot_hash:199 → render_original_scripts:318 → render_saved_scripts:323) 돈다. `media.model_dump(mode='json', exclude={'job_id'})`도 35·50 두 번.
- 고칠 방법: 1은 `closed()`를 analysis_compat 안의 km101 전용 검증으로 옮기는 안(이름·설명을 용도에 맞춤). 2는 그대로 둔다(아래 확인). 3은 `snapshot_hash`·`render_*`가 `SourceSnapshot` 인스턴스면 재검증을 건너뛰게 하는 안이 있으나 "모든 계약은 strict"(analysis_schema.py 머리 원칙 1)와 부딪친다.
- 위험도: 낮음(1) / 중간(3)
- 동작 변경 가능성: 없음(1, 문구를 유지할 때) / 3은 손상된 인스턴스를 거르는 시점이 바뀜
- 확인: `\bclosed\(` 를 앱 전체 `*.py` 에서 검색 → 제품 analysis_compat.py:101 한 곳, 테스트 0건. 2의 두 검사는 테스트가 고정: tests/test_whitebox_core_analysis.py:68(`km101`과 `saved_km101(None, r)`을 같은 기대값으로 돌린다. db 가 None 이라 DB 접근 전에 걸려야 한다), tests/test_analysis_projection.py:88.
- 판정: 판단 필요(1은 호출 한 곳짜리 이동이라 이득이 작고, 2는 테스트가 고정, 3은 설계 원칙과 충돌. 측정 없이 고칠 근거가 약하다)

#### C1-012
- 분류: 1 안 쓰는 코드
- 위치: bangul-subtitle-windows/backend/app/analysis_status.py:72-88
- 현재: `current()`가 돌려주는 응답에 읽는 곳이 없거나 다른 키와 늘 같은 값이 있다. `km101_ready`는 항상 `available`과 같고(74, 83), `km101_reason`은 None 또는 `'analysis_unavailable'`뿐이다(84). `completed_source_revision`(80)과 `latest_run`(86-87)은 프런트·테스트에서 읽지 않는다. `execution_status`(82, 94)는 테스트만 읽는다(테스트 전용).
- 고칠 방법: 다섯 키를 응답에서 빼고, 프런트의 `km101_ready`·`km101_reason` 분기를 `available`로 바꾼다(프런트는 다른 묶음).
- 위험도: 중간
- 동작 변경 가능성: 있음(`GET /api/videos/{id}/analysis` 응답 모양)
- 확인: `km101_ready|km101_reason|completed_source_revision|execution_status|latest_run` 를 앱 전체 `*.py·*.js·*.cjs·*.html` 에서 검색 → `km101_ready`: frontend/analysis.js:12, 202, 225, 226, 240, tests/whitebox-frontend.spec.cjs:2490, 2690, 2929. `km101_reason`: frontend/analysis.js:241(`=== 'schema_upgrade_required'`, 서버가 내지 않는 값), tests/whitebox-frontend.spec.cjs:2691. `completed_source_revision`: analysis_status.py:80 뿐. `latest_run`: analysis_status.py:40, 86 뿐. `execution_status`: tests/test_analysis_requests.py:157.
- 판정: 판단 필요(API 응답 모양은 공통 지시의 "동작이 바뀜" 계약이다. Playwright 가 `km101_ready: false`·`schema_upgrade_required`를 가짜 응답으로 넣어 화면 분기를 검사한다)

#### C1-013
- 분류: 6 구조 문제
- 위치: bangul-subtitle-windows/backend/app/analysis_compat.py:104-118, 132-133
- 현재: "요약(문제)이 지금 목차의 결과인가"를 내보내기는 `current_summary`(목차 해시만 비교)로, 화면은 `Summaries.saved_is_current`(summary_service.py:202-214: 설정 지문 + 자막 구성 + 목차 해시)로 판정한다. 같은 `diagnostics.chapter_hash` 비교가 summary_service.py:255 와 workflow_status.py:97 에도 있다. 요약 설정이 바뀐 뒤에는 화면은 '갱신 필요'인데 km101·CSV 에는 요약이 그대로 들어간다. 이름도 `current_summary`인데 `question_runs`에도 쓴다(133).
- 고칠 방법: 기준을 하나로 정한 뒤 `saved_is_current` 하나를 내보내기도 쓰게 한다(표 이름·지문 함수는 인자로). 어느 기준으로 맞출지는 사용자 결정.
- 위험도: 높음(다운로드 내용이 바뀐다)
- 동작 변경 가능성: 있음(화면 기준으로 맞추면 요약 설정이 바뀐 뒤 km101·CSV 에서 요약·태그·문항이 빠진다)
- 확인: `chapter_hash|saved_is_current|current_summary` 를 backend/app 에서 검색 → 위 위치. tests/test_whitebox_core_analysis.py:86-94 가 "목차 해시가 다르면 빈 값, 같으면 포함"을 고정한다.
- 판정: 판단 필요(ENGINEERING 8.6 "단계 5에서 하지 않은 것" 첫 항목: 사용자 결정이 필요하다고 남겼다. 지금도 그대로 갈려 있다)

#### C1-014
- 분류: 4 문제를 일으킬 수 있는 코드
- 위치: bangul-subtitle-windows/backend/app/analysis_overview.py:45-50, 75-88
- 현재: 수정 모드 저장은 목차를 고친 뒤 전체 요약의 `chapter_hash`를 새 목차 해시로 다시 묶는다(86). 문제 결과(`question_runs`)는 다시 묶지 않고, 진행 중 검사(45-48)에도 `question_runs`가 없다.
- 지금 실제로 일어나는 경로: 문제까지 만든 영상에서 목차 제목 한 글자를 고쳐 "변경 저장" → 목차 해시가 바뀐다 → `Questions`는 `Summaries.saved_is_current`를 그대로 쓰므로(question_service.py:28) 문제 상태가 '갱신 필요'가 되고, `current_summary(db, result, 'question_runs', …)`가 None 을 돌려줘 km101 JSON 의 `question_answer`가 빈 목록이 된다(analysis_compat.py:84-94, 116). 또 문제 생성이 도는 중에 저장하면 그 실행은 옛 목차 해시로 끝나 완료 즉시 낡은 결과가 된다.
- 고칠 방법: 의도를 먼저 정한다. (가) 문제도 요약처럼 새 목차 해시로 다시 묶는다, (나) 지금처럼 다시 만들게 두되 문서에 적는다. 어느 쪽이든 진행 중 검사에 `question_runs`를 넣을지 함께 정한다.
- 위험도: 높음(저장 결과·다운로드 내용)
- 동작 변경 가능성: 있음
- 확인: `question_runs` 를 analysis_overview.py 에서 검색 → 0건. ENGINEERING.md 551줄(수동 수정)은 요약을 다시 묶는 이유만 적고 문제는 말하지 않는다. 614줄은 "지문·자막·목차 해시가 다르면 처음부터 만든다". 실행해 재현하지는 않았다(코드 경로로 읽음).
- 판정: 판단 필요(의도된 동작인지 문서에 근거가 없다)

#### C1-015
- 분류: 4 문제를 일으킬 수 있는 코드
- 위치: bangul-subtitle-windows/backend/app/analysis_model.py:386, 409-410
- 현재: REFACTORING.md 82줄의 결함 "제목 생성의 분할 재시도가 오류 문구 `'문맥 한도'` 포함 여부에 의존한다"는 **제품 코드에 남아 있지 않다.** 지금 목차는 요청 전에 토큰 수를 재고(`_Caller.fits`), 넘치면 청크를 더 나누거나(`split_chunks(fits=)`) 조각으로 읽고(`label_in_parts`), 마지막에 잘라 보낸다(`_Caller.ask`). 오류 문구를 읽는 분기는 없다. 남은 것은 문맥 초과 409 에 전용 코드가 없다는 점뿐이다(386 주석 "(code 없음)"). 그래서 실행 행의 `error_code`가 `ANALYSIS_FAILED`로 뭉뚱그려진다(analysis_service.py:286).
- 고칠 방법: 코드에서 고칠 것은 없다. REFACTORING.md 82줄을 "해소됨"으로 고친다(문서 묶음). 전용 코드(예: `CONTEXT_EXCEEDED`)를 붙일지는 선택.
- 위험도: 낮음
- 동작 변경 가능성: 있음(전용 코드를 붙이면 응답 `code`와 `error_code` 열 값이 바뀐다) / 문서 정정만이면 없음
- 확인: `문맥 한도` 를 앱 전체 `*.py·*.js·*.cjs·*.md` 에서 검색 → 던지는 곳 analysis_model.py:410, analysis_embedding.py:172, summary_generation.py:148 과 주석뿐. 문구를 읽어 분기하는 코드 0건. `in str\((exc|error|e)\)` 등 문구 분기 패턴 검색 → backend 0건. tests/test_whitebox_core_analysis.py:175 의 `assertRaisesRegex(DomainError, '문맥 한도')`는 임베딩 문구(analysis_embedding.py:172) 검사다.
- 판정: 판단 필요(결함 자체는 해소. 전용 코드 추가는 응답 계약 변경이라 결정 필요)

#### C1-019
- 분류: 6 구조 문제
- 위치: bangul-subtitle-windows/backend/app/analysis_model_spec.py:41, 54
- 현재: `source_token_budget`(2800)은 계산에 쓰이지 않고 지문에만 들어간다(docstring 41 이 그렇게 적었다).
- 고칠 방법: 필드를 지우면 `asdict`가 바뀌어 저장된 목차·요약·문제가 모두 '갱신 필요'가 된다. 다음에 지문을 올릴 일이 있을 때 함께 지운다.
- 위험도: 높음(지문)
- 동작 변경 가능성: 있음(모든 저장 결과가 '갱신 필요')
- 확인: `source_token_budget` 를 앱 전체에서 검색 → analysis_model_spec.py:41, 54, tests/test_analysis_topics.py:106(`replace(DEFAULT_SPEC, source_token_budget=budget)`).
- 판정: 판단 필요(일부러 남긴 것. analysis_model_spec.py:41 주석, ENGINEERING 8.6 "결과 지문 … 사용자 결정으로 보류")

#### C1-020
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/backend/app/analysis_embedding.py:108-115 / analysis_model.py:222-227
- 현재: "8MiB 씩 읽으며 블록마다 `check()`를 부르는 SHA256" 루프가 두 곳에 같은 모양으로 있다(`HASH_BLOCK_BYTES`는 이미 공유).
- 고칠 방법: 두 루프끼리만 합치는 안: `file_safety`에 `sha256_file(path, check=None, block=…)`처럼 선택 인자를 더하거나 analysis_embedding 에 `sha256_checked(path, check)`를 둔다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(블록 크기와 `check()` 호출 횟수를 유지할 때)
- 확인: `def sha256_file` 을 file_safety.py 에서 검색 → 78-84, 1MiB 블록이고 취소 검사 인자가 없다. tests/test_whitebox_core_analysis.py:249 가 `am.hashlib.sha256`을 patch 해 재검증 여부를 본다(해시 호출이 analysis_model 모듈 밖으로 나가면 이 검사가 의미를 잃는다).
- 판정: 판단 필요(REFACTORING.md "보류" 75줄: 블록마다 취소 검사를 하므로 `sha256_file`로 합치지 않았다고 적혀 있다)


### 묶음 C2: 백엔드 요약·문제·공통 실행 뼈대

#### C2-002
- 분류: 4 문제를 일으킬 수 있는 코드 (경쟁 상태)
- 위치: bangul-subtitle-windows/backend/app/summary_service.py:337-338 (같은 꼴: derived_runs.py:122, analysis_service.py:238-239)
- 현재: 취소·일시중지는 `self.lock` 을 놓은 뒤 `self.model.close()` 로 llama-server 를 닫는다. 목차·요약·문제는 같은 모델 객체를 공유한다(main.py:165-194 `shared_text_model`·`summary_model`).
- 일어날 수 있는 경로: 취소를 누른 순간 실행이 막 끝나는 중이면, 잠금을 놓은 뒤 `close()` 전까지 Worker 가 `_release` → 다음 단계(`worker.py:671-682`, 같은 영상의 문제 또는 다음 영상의 목차) `execute` → `model.start` 까지 갈 수 있다. 그 뒤 도착한 `close()` 가 다음 실행의 요청을 끊고, 그 실행은 `_halted(event)` 가 거짓이라 `failed` 로 기록된다. 보통은 Worker 가 생성 요청에 막혀 있어 `close()` 가 먼저다. 재현하지 않았다(창이 매우 좁다).
- 고칠 방법: 후보만 적는다. (a) `close()` 직전에 잠금을 다시 잡아 `self.active` 가 아직 그 실행인지 확인, (b) 잠금 안에서 닫기(닫는 동안 다른 API 가 잠금을 기다린다).
- 위험도: 높음(동시성, 세 서비스 공통)
- 동작 변경 가능성: 있음(취소 반영 시점)
- 확인: 정적 추적만 했다. `\.pause\(|model\.close\(\)` 호출부는 upload_routes.py:204-207, worker.py:281-285
- 판정: 판단 필요(실제 발생을 확인하지 못했고 리팩토링 범위를 넘는 동작 변경이다)

#### C2-004
- 분류: 2 중복 코드 / 6 구조
- 위치: summary_service.py:386-395·457-465 ↔ analysis_service.py:251-263·275-288
- 현재: 두 `execute` 의 앞(잠금 + `BEGIN IMMEDIATE` + `_claim` + running UPDATE + `stage_times.enter` + `self.active` + `events.setdefault`)과 뒤(`except InterruptedError` / `except Exception: if _halted → _interrupted else 실패 기록` / `finally: _release`)가 같은 틀이다. 다른 점: 시작 phase(`loading`/`chunking`), 목차의 `AND state='queued'` 가드와 요청 행 읽기, 실패 기록 방식.
- 고칠 방법: `RunService.execute` 를 템플릿으로 두고 하위 클래스가 `_start_values`·`_run(run, check)`·`_failed(run_id, exc)` 만 구현.
- 위험도: 높음(Worker 스레드 실행 경로 전체, C1 파일 동시 수정)
- 동작 변경 가능성: 없음을 목표로 하나 예외 순서·잠금 범위가 조금만 달라져도 바뀐다
- 확인: `execute\(` 호출부는 worker.py:681 과 큐 처리. 테스트는 `service.execute(run_id)` 를 직접 부른다(test_summary.py, test_analysis_execution.py)
- 판정: 판단 필요(C2-003 까지만 해도 복사본 대부분이 사라진다. 틀 통합은 얻는 줄 수에 비해 위험이 크다)

#### C2-009
- 분류: 4 문제를 일으킬 수 있는 코드 (화면 문구 결함)
- 위치: summary_service.py:252, 301, 479 (+ `question_service.py:34` `LABEL = '문제'`), summary_service.py:300, summary_context.py:47·59·61·75·83
- 현재: `Questions` 가 `Summaries` 의 문구를 `LABEL` 만 바꿔 쓰는데 조사가 '을'로 고정이라 문제 실행에서는 "문제을 작성하지 못했습니다. 다시 시도해주세요."(479), "…준비한 뒤 문제을 다시 요청해주세요."(301), "진행 중인 문제을 취소한 뒤…"(252)가 된다. 또 문제 실행인데 오류 코드가 `SUMMARY_CHAPTERS_REQUIRED`(300줄 고정, summary_context 5곳)이고 summary_context 문구가 "전체 요약에 사용할 목차…"다.
- 실제 경로: 문제 생성 실패 → `_record_failure`(479) → `question_runs.error` → workflow_status.py:113-122 `workflow_error` → frontend/progress-status.js:127·149, queue-view.js:82 가 화면·툴팁에 그대로 쓴다. 252줄은 `Questions.request` 를 부르는 API 가 없어 도달하지 않는다.
- 고칠 방법: 클래스 속성에 조사까지 든 값을 둔다(예: `LABEL_OBJECT = '전체 요약을'` / `'문제를'`). 코드·summary_context 문구는 건드리지 않거나 사용자 결정 뒤에 바꾼다.
- 위험도: 낮음(조사) / 중간(오류 코드)
- 동작 변경 가능성: 있음(화면에 보이는 오류 문구. 공통 지시의 "동작이 바뀜" 대상)
- 확인: `문제을` 을 py·js·cjs·html 에서 검색 → 0건(조립된 문자열이라 테스트가 고정하지 않는다). `questions\.(request|cancel|status)` 검색 → 제품 코드 호출은 worker 의 `service.status` 뿐, 라우트 없음(`*routes.py` 에서 `questions` 는 upload_routes.py:206-207 pause 뿐). `SUMMARY_CHAPTERS_REQUIRED` frontend 검색 → 0건
- 판정: 판단 필요(화면 문구 변경은 사용자 확인이 필요하다)

#### C2-015
- 분류: 1 안 쓰는 코드 (제품에서 도달 불가, 테스트는 사용)
- 위치: question_generation.py:152 (`fib_info`), 215 (`kind == 'incorrect'`), 240, 260 (`in ('correct', 'incorrect')`), 12·198-199·226 (설명)
- 현재: v6 부터 스키마가 `kind` 를 `enum=['correct']`(80줄)로 묶어 실제 llama-server 응답에는 `incorrect` 가 올 수 없다. 그런데 형식 검사·규칙 검사·다시 풀기·AIHub 변환에 `incorrect` 분기가 남아 있다.
- 고칠 방법: 지우려면 네 곳의 분기와 테스트 대역(아래)을 함께 고친다. `VERIFY_PROMPT`(90-94)의 "옳지 않은 것" 문장은 지문에 들어가므로 건드리지 않는다.
- 위험도: 중간
- 동작 변경 가능성: 없음(제품) / 테스트 수정 필요
- 확인: `incorrect` tests 검색 → test_questions.py:47(대역이 mid 를 `incorrect` 로 답함), :210-211, :233-234 가 이 분기를 검사한다. 스키마를 강제하지 않는 대역 모델에서만 도달한다
- 판정: 판단 필요(79줄 주석이 "키는 문제 어댑터가 배운 출력 형식이라 남긴다"고 일부러 남긴 흔적이고, 부정형을 다시 허용할 때 되살릴 코드일 수 있다)

#### C2-019
- 분류: 1 안 쓰는 코드 (하는 일이 없는 경로)
- 위치: summary_generation.py:124-127, 185-186 (+ 호출부 summary_service.py:440-441)
- 현재: 요약 체크포인트는 입력 해시 3개만 담고 생성이 끝난 직후(185줄)에만 저장된다. 다음 실행은 그 해시를 확인만 하고(124-127) 처음부터 다시 만든다. 요약에는 이어 하기 효과가 없다.
- 고칠 방법: (지운다면) 요약 `generate` 의 `checkpoint`·`save` 인자와 확인을 없앤다. 단 `Summaries.execute` 는 `Questions` 와 공유하므로 서비스 쪽 인자는 남아야 한다.
- 위험도: 중간
- 동작 변경 가능성: 있음(`CHECKPOINT_INCOMPATIBLE` 실패가 사라진다)
- 확인: tests/test_summary.py:128-132 가 `save`·`checkpoint`·입력 변경 거부를 검사한다
- 판정: 판단 필요(ENGINEERING 1077줄 "요약 체크포인트는 입력 해시만 담는다. 2단계 요약 도중 멈추면 처음부터 다시 만든다"로 알고 남긴 것)

#### C2-020
- 분류: 1 안 쓰는 코드 (테스트·측정 스크립트 전용)
- 위치: summary_context.py:34·40-45 (`prepare_chapters` 의 `chapters is None` 분기), summary_generation.py:109-110 (`chapters=None` 기본값)
- 현재: 목차를 안 넘기면 "영상 전체" 한 목차를 합성한다. 41줄 주석대로 제품 서비스는 항상 목차를 넘긴다(summary_service.py:432-434, question_generation 은 `chapters` 필수 인자).
- 고칠 방법: (지운다면) 분기를 테스트 헬퍼로 옮기고 아래 호출부가 목차를 직접 만들어 넘기게 한다.
- 위험도: 중간(테스트 여러 개 수정)
- 동작 변경 가능성: 없음(제품)
- 확인: `\bgenerate\(|prepare_chapters\(` tests 검색 → 목차 없이 부르는 곳: test_summary.py:84·128·129·132·151·165·175·184, test_whitebox_core_summary.py:47·56·61, test_whitebox_text.py:198·206, run_summary_cpu.py:134. 제품 코드에서 `None` 으로 부르는 곳 0건
- 판정: 판단 필요(테스트 전용 분기. 8.5 단계 5의 "테스트 정리는 검증 가치가 더 크면 하지 않는다"와 같은 종류의 결정)


### 묶음 D: 프런트 핵심 JS와 HTML

#### D-016
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/frontend/app.js:75; progress-status.js:18, 21-22, 112-113, 132; live-typing.js:32-37; generation-controls.js:75-80, 317-319
- 현재: "app.js보다 먼저 로드된다"는 이유로 같은 것을 따로 갖고 있다.
  - `PAUSED_STATES` 목록: app.js:75, progress-status.js:22, (묶음 E) file-waveforms.js:31
  - `$` ↔ progress-status.js:18 `el`, `node()` ↔ live-typing.js:32-37 `element()`
  - 작업 스레드 오류 계산과 문구 '작업 스레드가 중단되었습니다. 서버 상태를 확인해주세요.': generation-controls.js:317-319, progress-status.js:132
  - 묶음 값 → 보일 단계 수: generation-controls.js:75-80 `batchOutputLevel`, progress-status.js:112-113 `hiddenFrom`(같은 표인데 `skip_summary`와 `make_questions`를 보는 순서가 다르고, 문제 생성까지인 묶음은 `Infinity`라 마지막 줄에 `data-last-visible`이 붙지 않는다)
- 고칠 방법(제안): 이 함수들은 모두 실행 시점(`init()` 뒤)에만 불리므로 전역 `$`·`node`·`PAUSED_STATES`·`batchOutputLevel`을 그대로 쓸 수 있다. 실제 순서 제약은 "app.js보다 먼저"가 아니라 "`downloads.js` 끝의 `init()`보다 먼저"다(app.js는 `ProgressStatus`·`ReviewPlayer`를 함수 안에서만 쓴다).
- 위험도: 중간
- 동작 변경 가능성: 있음(`hiddenFrom`을 `batchOutputLevel`로 바꾸면 두 값이 함께 참인 묶음의 표시가 달라질 수 있다. 그런 묶음이 생기는지는 백엔드 확인 필요)
- 확인: `PAUSED_STATES` → 위 세 곳과 queue-view.js:79, progress-status.js:119. `작업 스레드가 중단` → 위 두 곳. 테스트는 파일을 따로 싣지 않고 페이지 전체를 연다
- 판정: 판단 필요. ENGINEERING 8.6 "단계 5에서 하지 않은 것"에 "상태 문자열 단일화(전역 이름이 Playwright 검사에 묶여 있다)"가 보류로 적혀 있다. 주석(index.html:18, 31-32, progress-status.js:10-11, app.js:74)이 지금 순서를 계약처럼 설명한다

#### D-017
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/frontend/generation-controls.js:529-545, 601-603; upload.js:145-154, 166, 182-203; downloads.js:19-22, 159-171
- 현재: 방향키·Home·End로 항목을 도는 계산이 모델 버튼(generation-controls.js:532-545)과 업로드 메뉴(upload.js:182-194)에 같은 식으로 있고 키 목록 상수도 둘이다(`MODEL_KEYS`, `MENU_KEYS`). "메뉴 열기/닫기 + 바깥 클릭 + Esc로 닫기"는 업로드 메뉴, 다운로드 메뉴, (묶음 E) `batch-download.js:30-33, 210-226`에 각각 있고 문서 수준 `click`·`keydown` 리스너가 파일마다 따로 걸린다.
- 고칠 방법(제안): app.js에 `rovingIndex(key, index, count)`와 `bindMenu(toggle, menu, wrapSelector)`를 둔다.
- 위험도: 중간
- 동작 변경 가능성: 없음을 목표로 하나, 메뉴마다 다른 점이 있다(업로드 메뉴는 Esc 뒤 포커스를 되돌리고 Tab으로 닫힌다. 모델 버튼은 옮기면 바로 선택된다)
- 확인: `'ArrowDown'|'Escape'|_KEYS` 를 `frontend/*.js`에서 검색 → 위 위치와 analysis.js:407, find-replace.js:326, batch-download.js:225
- 판정: 판단 필요. ENGINEERING 8.6 "단계 5에서 하지 않은 것"에 "메뉴·방향키 처리 통합"이 보류로 적혀 있다

#### D-018
- 분류: 1 안 쓰는 코드
- 위치: bangul-subtitle-windows/frontend/app.js:50-66
- 현재: `statusLabels`는 `batchStatusLabel`(70줄)에서 묶음 상태로만 찾는다. 그런데 표에는 영상·렌더 상태로 보이는 키(`waiting`, `queued`, `processing`, `rendering`)가 들어 있다. 50줄 주석 "history.js도 쓴다"는 맞지 않는다(history.js는 `batchStatusLabel`만 쓴다).
- 고칠 방법: 묶음 상태가 될 수 없는 키를 지우고 주석을 고친다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(묶음 상태에 그 값이 정말 없다면)
- 확인: `statusLabels` 를 `frontend/*.js`에서 검색 → app.js:51, 70뿐. tests → 0건. `backend/app/states.py:25-35`의 묶음 상태 묶음에는 네 값이 없다. 다만 묶음 상태 전체를 한곳에 적은 목록(스키마 CHECK 등)을 찾지 못해 "절대 오지 않는다"까지는 확인하지 못했다
- 판정: 판단 필요(백엔드 묶음 A2에서 묶음 상태 전체 목록 확인 뒤 결정)

#### D-019
- 분류: 5 읽기 어려운 코드
- 위치: bangul-subtitle-windows/frontend/index.html:5, 10, 13-17, 19-55, 78
- 현재: 스크립트·스타일 태그 약 40개에 손으로 올리는 `?v=20261117-…` 문자열이 붙어 있다. `dictionary-learning.js`(54줄)와 wavesurfer(26줄)에는 없다.
- 고칠 방법(제안): `/assets`는 `Cache-Control: no-cache`로 나가(`main.py:94-99`) 브라우저가 매번 바뀌었는지 묻는다. `?v=`는 새 파일을 받게 하는 데 필요하지 않으므로 모두 지울 수 있다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(서버 헤더가 그대로라면). 프록시·터널이 헤더를 바꾸는 경우는 확인하지 못했다
- 확인: `\?v=` 를 tests에서 검색 → 0건. ENGINEERING 772줄이 "캐시 섞임은 아니다 … 그래도 `?v=`는 올렸다"고 적고, 723줄은 문제 확인 절차에서 `?v=` 값을 본다. 4.2는 그림 URL에 SHA 앞 12자리를 `?v=`로 붙인다고 정한다(`transcript.js:80, 86, 94`)
- 판정: 판단 필요(문서가 `?v=`를 관례·진단 수단으로 쓰고 있다. 없애려면 ENGINEERING 4.2·6장 문구도 함께 고쳐야 한다)

#### D-020
- 분류: 5 읽기 어려운 코드
- 위치: bangul-subtitle-windows/frontend/index.html:13, 59-60, 105, 123, 146, 167-182, 189-192
- 현재: 한 줄이 1,000자를 넘는 줄이 여럿이다(123줄 보기 버튼 5개, 146줄 찾아 바꾸기 막대, 180줄 다운로드 메뉴, 189-192줄 대화상자 4개). 아이콘 심볼이 `<svg class="symbols">` 두 덩어리로 나뉘어 있고(59줄은 `<defs>` 없음, 60-73줄은 있음), 167-182줄은 들여쓰기가 어긋나며 181줄은 빈 줄이다. 167줄 `aria-label="ZIP progress"`만 영어다.
- 고칠 방법(제안): 요소마다 줄을 나누고 심볼 덩어리를 하나로 합친다.
- 위험도: 중간
- 동작 변경 가능성: 있음. 줄을 나누면 인라인 요소 사이에 공백 텍스트 노드가 생겨 flex/grid가 아닌 자리의 간격이 달라질 수 있다. `aria-label` 문구는 화면 읽기기에 들리는 문구라 바꾸면 동작 변경이다
- 확인: 위치·크기를 재는 검사가 많다(`row-layout.spec.cjs`, `editor-density.spec.cjs`, `stage-slider-geometry.spec.cjs`, `web_design.spec.cjs`). 어느 컨테이너가 공백에 민감한지는 CSS(묶음 F)와 함께 봐야 한다
- 판정: 판단 필요(이득은 읽기 편함뿐이고 배치 검사가 깨질 수 있다. 한다면 컨테이너 하나씩 Playwright로 확인하며 한다)

#### D-021
- 분류: 6 구조 문제
- 위치: bangul-subtitle-windows/frontend/generation-controls.js:1-607 (294-354)
- 현재: 607줄 한 파일에 모델 선택, 생성 범위 슬라이더(44-176), 분할 방식, 화면 전체 버튼 상태(`updateControls`), 시작·일시중지·재시작·초기화 요청, 모델 도움말 카드(547-607)가 함께 있다. `updateControls`는 이 파일의 주제가 아닌 편집·다운로드·MP4·찾아 바꾸기 버튼까지 한곳에서 정한다.
- 고칠 방법(제안): 슬라이더를 `output-stage.js`로, 도움말 카드를 작은 파일로 떼면 이 파일은 약 400줄이 된다. `updateControls`의 다운로드 부분(338-351줄)은 `downloads.js`의 `updateDownloadControls(ready, blocked)`로 옮기고 여기서는 부르기만 한다.
- 위험도: 중간
- 동작 변경 가능성: 없음(classic 전역이라 이름만 유지하면 된다)
- 확인: `tests/test_frontend_values.cjs:20-22`는 `frontend/*.js` 전체에서 함수 선언을 찾으므로 파일을 옮겨도 된다. 단 `sources.find`는 `function 이름(` 글자가 처음 나오는 파일을 고르므로 주석에 같은 글자를 쓰지 않는다. index.html 스크립트 순서와 ENGINEERING 4.2 파일 목록을 같은 커밋에서 고쳐야 한다
- 판정: 판단 필요. 지금 나눔은 `docs/REFACTORING.md:53`(7단계, app.js를 여섯 파일로 분리)에서 정한 것이다

#### D-022
- 분류: 4 문제를 일으킬 수 있는 코드 (null 검사 불일치)
- 위치: bangul-subtitle-windows/frontend/server-control.js:32
- 현재: `state.config?.capabilities.server_shutdown`으로 읽는다. 다른 곳은 `state.config?.capabilities?.…`로 읽는다(generation-controls.js:375, 384, transcript.js:167).
- 고칠 방법: `capabilities?.`로 맞춘다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(지금 서버는 `capabilities`를 늘 준다)
- 확인: `capabilities` 를 `frontend/*.js`에서 검색 → 위 위치와 segment-editor.js:428. `capabilities`가 없는 `/api/config` 응답이 나오는 경로는 찾지 못했다(app.js:500은 `code_version` 없는 옛 서버를 따로 알린다)
- 판정: 판단 필요(실제로 일어나는 경로를 대지 못했다. 한 글자 수정이라 다른 항목과 함께 맞추면 된다)


### 묶음 E: 프런트 화면 단위 JS

#### E-003
- 분류: 1 안 쓰는 코드
- 위치: frontend/korean-review.js:199-201, 97
- 현재: 제안을 적용한 뒤 남은 제안의 `spacing_edits` 위치를 옮기지만(199-201), 이 값을 읽는 코드가 없고 서버도 보내지 않는다(맞춤법 검사 시절 잔재). 97줄은 상수 문자열을 `'… 적용 · ' + '용어 사전' + ' 제안: '`로 이어 붙인다(출처가 여러 개이던 때의 흔적).
- 고칠 방법: 199-201줄의 `...(candidate.spacing_edits ? {…} : {})`를 지운다. 97줄은 한 문자열 `'클릭 또는 Enter로 초안에 적용 · 용어 사전 제안: '`로 합친다(보이는 글은 같다).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `spacing_edits` → `korean-review.js:199-200`과 `tests/whitebox-frontend.spec.cjs:3678`(가짜 응답에 넣기만 하고 뒤에서 검사하지 않음, 3696-3724 확인). `spacing` 을 `backend/app`에서 검색 → 0건. 서버가 내는 제안은 `backend/app/term_dictionary.py:126`의 `source: 'dictionary'`뿐.
- 판정: 판단 필요(재검증: `tests/whitebox-frontend.spec.cjs:3678` 의 가짜 응답이 `spacing_edits` 를 넣는다. 97줄 문자열 합치기만 고칠 목록)

#### E-004
- 분류: 1 안 쓰는 코드 (일부는 테스트 전용)
- 위치: frontend/quality-analysis.js:25, 58-59, 65, 86-101, 109-116, 121 / frontend/segment-editor.js:558, 577-582
- 현재: `analyze()`가 돌려주는 것 중 화면이 쓰는 것은 `candidates[].segmentId`와 `reasons[].type`·`detail`뿐이다. `total`, `counts`, `reasons[].label`, `candidates[].start`·`end`는 아무도 읽지 않는다. `targetTime`과 공백 후보(`id: 'gap:n'`, `LIMITS.gapLeadSeconds`)는 테스트만 읽는다. 화면은 공백 후보를 버리고(segment-editor.js:558) 공백 행을 따로 다시 계산한다(577-582, 이쪽은 영상 처음·끝 공백도 본다).
- 고칠 방법: (가) 아무도 안 읽는 `total`·`counts`·`label`·후보의 `start`/`end`를 지운다. (나) 공백 후보와 `targetTime`·`gapLeadSeconds`를 지우고 테스트 두 곳을 고치거나, 반대로 segment-editor.js가 `analyze`의 공백 후보를 쓰도록 맞춘다(처음·끝 공백 규칙을 `analyze`로 옮겨야 한다).
- 위험도: 중간
- 동작 변경 가능성: (가) 없음. (나) 화면은 없음, 테스트 기대값은 바뀜
- 확인: `analysis\.(total|counts|candidates)|reason\.(label|detail|type)|candidate\.` → 프런트에서 읽는 것은 위 세 가지뿐. `result\.total|\.label\b` 를 `tests/*.cjs`에서 → 0건. `targetTime` → `tests/whitebox-frontend.spec.cjs:4923, 5261`. 공백 후보 → `tests/whitebox-frontend.spec.cjs:4922`.
- 판정: 판단 필요 (테스트가 `targetTime`·공백 후보 개수를 고정한다. 지운 화면의 잔재인지 남겨 둔 계약인지 문서에서 찾지 못했다. (가)만 하면 고칠 목록·위험도 낮음)

#### E-011
- 분류: 2 중복 코드 (ENGINEERING 8.6 "다음 구조 작업 후보": 메뉴·방향키 처리 통합)
- 위치: frontend/batch-download.js:30-33, 210-226 / frontend/file-waveforms.js:446-459 / frontend/analysis.js:406-412 / frontend/find-replace.js:325-330
- 현재: 메뉴 여닫기(`hidden` + `aria-expanded`, 바깥 클릭과 Esc로 닫기)가 batch-download.js:30-33, 221-226과 묶음 D의 `downloads.js:19-22, 162-171`에 같은 모양으로 있다. 방향키·Home·End는 file-waveforms.js:451-455(재생 위치 5초 이동)와 묶음 D의 `generation-controls.js:166-170`(단계 슬라이더), `:529-541`(모델 고르기), `upload.js:166-190`(업로드 메뉴)에 있다. Esc로 패널 닫기는 analysis.js:406-412, find-replace.js:325-330에 따로 있다.
- 고칠 방법: 실제로 같은 것은 "메뉴 버튼 + 바깥 클릭·Esc 닫기" 두 벌(batch-download.js, downloads.js)뿐이다. `menuToggle(button, menu, wrapSelector)` 하나로 묶을 수 있다. 방향키 네 곳은 대상(시간·단계·버튼 묶음·메뉴 항목)과 끝에서 도는 규칙이 서로 달라, 공통으로 뽑을 수 있는 것은 "키 → 방향" 표 정도다.
- 위험도: 중간 (`setDownloadMenu`는 전역이고 analysis.js:455, batch-download.js:211이 부른다. 키보드 동작은 `tests/web_design.spec.cjs:214-322`, `tests/whitebox-frontend.spec.cjs:420-469`가 고정한다)
- 동작 변경 가능성: 없음
- 확인: `Arrow(Up|Down|Left|Right)|key === 'Escape'|closest\('\.[a-z-]+wrap'\)|addEventListener\('keydown'` 을 `frontend/*.js`에서 검색한 결과가 위 목록이다.
- 판정: 판단 필요 (메뉴 두 벌 합치기는 약 10줄 이득이고 묶음 D 파일을 함께 고쳐야 한다. 방향키 통합은 줄어드는 것보다 읽기 어려워질 가능성이 크다. 근거: ENGINEERING.md 1103줄이 후보로만 남김)

#### E-013
- 분류: 3 CSS로 충분한데 JS로 처리한 것
- 위치: frontend/subtitle-input-size.js:18-24, 26-37, 41-58 (파일 전체 62줄) / frontend/korean-review.js:108-112, 239-242
- 현재: 수정 모드 입력칸 높이를 JS가 맞춘다. 입력·목록 너비 변화·글꼴 로드 때마다 `style.height = '0px'` → `scrollHeight` 읽기 → `style.height` 쓰기를 입력칸마다 한다(강제 레이아웃 2번씩). 그 위에 korean-review.js가 강조 층(`.review-backdrop`)을 입력칸에 겹치려고 `getComputedStyle`로 글꼴·여백 10가지를 읽어 `layer.style`에 복사하고 `width`·`height`·`transform`을 넣는다. `sync()`가 자막을 다시 그릴 때마다 모든 입력칸에 대해 이것을 한다(입력칸 N개면 읽기·쓰기 N번 교대).
- 고칠 방법: 강조 층은 이미 입력칸과 같은 글을 담고 있으므로(korean-review.js:84-91, 끝에 폭 없는 공백까지) 이 층이 높이를 정하게 하면 JS가 필요 없다. Chrome 94에는 `field-sizing`이 없지만 격자 겹치기는 된다. `korean-review.css`에:
  `.review-input { display: grid; }`
  `.review-input > .review-backdrop, .review-input > textarea { grid-area: 1 / 1; }`
  `.review-backdrop { position: static 대신 margin: 1px(테두리 몫); font: inherit; letter-spacing: inherit; tab-size: inherit; }` 그리고 입력칸과 같은 `padding`·`line-height`.
  글꼴·줄 간격·여백은 지금 `typography.css:24-30, 57`, `workspace-shell.css:55-56`, `subtitle-workspace.css:20-28`의 `.segment textarea` 규칙에 있으므로, 그 선택자에 `.segment .review-backdrop`을 나란히 넣는다. 줄바꿈 규칙은 `korean-review.css:9-13`에 이미 같게 있다. 최소 높이 44px(`workspace-shell.css:56`)은 `.review-input`으로 옮긴다. 그러면 subtitle-input-size.js 전체, korean-review.js:108-112와 `ResizeObserver`(239-241), `transcript.js:215`의 호출, `index.html:30`의 `<script>`가 없어진다.
- 위험도: 높음에 가까운 중간 (`tests/editor-density.spec.cjs:79, 136, 200-230`이 두 테마·세 너비에서 입력칸 넘침 없음, 강조 층 높이 = 입력칸 `clientHeight`, 층 위치가 입력칸에서 1px 안쪽임을 잰다. `tests/whitebox-frontend.spec.cjs:4926-4934`는 전역 `SubtitleInputSize.fitAll()`을 직접 불러 숨은 입력칸의 `style.height`가 그대로인지 본다. 이 검사는 고쳐야 한다)
- 동작 변경 가능성: 있음(픽셀 단위 높이가 1px 안팎 달라질 수 있다. `window.KoreanReview`가 없을 때의 맨 입력칸(`transcript.js:133`의 대비 경로)은 높이가 자라지 않게 된다. 입력칸 여백 규칙이 여러 CSS 파일에 겹쳐 있어 하나라도 빠뜨리면 강조가 글자와 어긋난다)
- 확인: `field-sizing` 을 `frontend/*.css`에서 → 0건. `\.segment textarea|review-input|review-backdrop` → `korean-review.css:5-14`, `subtitle-workspace.css:20-30`, `typography.css:24, 57`, `workspace-shell.css:55-56, 234`, `portal.css:37`. `SubtitleInputSize` → `transcript.js:215`, `tests/whitebox-frontend.spec.cjs:4930`. 입력칸은 수정 모드에서만 만들어지고 늘 `KoreanReview.attach`로 감싼다(`transcript.js:119-136`).
- 판정: 판단 필요 (이 묶음에서 줄이는 양이 가장 크지만 검사가 전역 이름과 픽셀 계약에 묶여 있고, Chrome 94 실기 확인이 없다. ENGINEERING 8.6 단계 4가 "긴 영상 수정 모드의 타이핑·그리기 성능(측정하지 않았다)"으로 남긴 자리이기도 하다)

#### E-015
- 분류: 4 문제를 일으킬 수 있는 코드 (늦게 온 응답)
- 위치: frontend/analysis.js:353-371, 414-426 / frontend/whole-summary.js:170-193
- 현재: 생성·취소 요청(POST)은 응답을 받으면 `data`를 바꾸지만 상태 요청 번호(`requestVersion` / `version`)를 올리지 않는다. 그래서 POST보다 먼저 나간 상태 확인(GET) 응답이 POST 응답보다 늦게 오면 `data`를 예전 상태로 되돌린다. 일어나는 경로: 목차가 아직 없는 완료 영상(`status: 'unavailable'`, 2.5초마다 확인 중)에서 GET이 나간 직후 '목차 생성'을 누른다 → POST 응답으로 '대기 중'이 됐다가 → 늦은 GET 응답으로 다시 '목차 생성' 버튼이 켜진 상태로 돌아간다 → 다음 확인(2.5초 뒤)에 바로잡힌다. 그사이 버튼을 다시 누르면 서버가 같은 요청을 또 만들지는 않는다(8.6 단계 3).
- 고칠 방법: POST를 보내기 직전에 `requestVersion++`(analysis.js:356, 416 근처)와 `version++`(whole-summary.js:173 근처)를 넣어 진행 중인 GET 응답을 버리게 한다. E-006의 공통 함수에 `set(value)`를 두면 한 곳에서 된다.
- 위험도: 중간 (`tests/whitebox-frontend.spec.cjs`의 경쟁 검사가 응답 순서를 꾸민다)
- 동작 변경 가능성: 있음(위 깜빡임이 없어진다)
- 확인: analysis.js에서 `requestVersion`을 올리는 곳은 305(refresh), 341(sync), 463, 468뿐이다. whole-summary.js에서 `version`을 올리는 곳은 128, 155, 200뿐이다.
- 판정: 판단 필요 (최대 2.5초 깜빡이고 스스로 바로잡힌다. 실제 화면에서 재현해 보지는 않았다)

#### E-016
- 분류: 4 문제를 일으킬 수 있는 코드 (정리하지 않는 타이머)
- 위치: frontend/batch-download.js:246-250
- 현재: `setInterval`이 페이지가 살아 있는 내내 1초마다 `update()`를 부른다. ZIP 준비 작업이 없어도 요약 문구·버튼 9개를 매초 다시 쓴다. `update()`는 `updateControls()`도 진행 상황이 올 때마다 부르므로(generation-controls.js:352) 겹친다. 타이머를 멈추는 곳은 없다(서버 종료 중에는 요청만 건너뛴다).
- 고칠 방법: 타이머 안의 `update()`를 지우고 `poll()`만 남긴다(`poll()`이 응답을 받으면 `update()`를 부른다, 193줄). 더 줄이려면 analysis.js처럼 작업이 살아 있을 때만 `setTimeout`을 다시 건다.
- 위험도: 낮음
- 동작 변경 가능성: 없음으로 보이나 확인 필요(1초 타이머의 `update()`에 기대는 화면 갱신이 있는지: `state.busy`·`state.loading`만 바뀌고 `updateControls()`가 안 불리는 경로)
- 확인: `BatchDownloadUI\??\.update` → generation-controls.js:352, tests/whitebox-frontend.spec.cjs:834, 4196. `setInterval` 은 묶음 E에서 이 한 곳.
- 판정: 판단 필요 (버그가 아니라 낭비다. 위 "기대는 경로"를 끝까지 확인하지 못했다)

#### E-021
- 분류: 6 구조 문제 (로드 순서 때문에 생긴 사본)
- 위치: frontend/video-review.js:12-13, 26 / frontend/file-waveforms.js:11, 30-31, 91-97 / frontend/subtitle-input-size.js:7 / frontend/segment-editor.js:15-16 / frontend/find-replace.js:61
- 현재: `index.html:19-30`이 quality-analysis·segment-editor·file-waveforms·progress-status·video-review·subtitle-input-size를 app.js(`:34`)보다 먼저 싣는다. 그래서 이 파일들은 app.js의 `$`·`node`·`PAUSED_STATES`를 최상위에서 못 쓰고 사본을 둔다: `el = id => document.getElementById(id)`(video-review.js:26, 묶음 D의 `progress-status.js:18`), 일시중지 상태 목록(file-waveforms.js:31, `progress-status.js:22`, 원본 `app.js:75`), 초 → 'MM:SS' `clock`(file-waveforms.js:91-97과 `progress-status.js:31-37`, 시간 자리만 다르다). 머리말마다 "app.js보다 먼저 로드되므로 …"라는 설명이 붙어 있다. find-replace.js:61의 `el`은 사정이 다르다: app.js 뒤에 로드되지만 단위 테스트가 DOM 없이 파일을 통째로 실행해서 둔 것이다.
- 고칠 방법: 모두 `defer`라 실행 순서는 태그 순서와 같다. (가) `$`·`node`·상태 목록·`clock`만 담은 작은 파일(예: `base.js`)을 맨 앞에 두거나, (나) app.js를 이 여섯 파일 앞으로 올린다. (나)는 app.js 최상위가 `window.ReviewPlayer` 등을 바로 쓰는지 먼저 봐야 한다(묶음 D 확인 사항. `downloads.js:177-179`는 `init()`을 일부러 여섯 번째 뒤에서 부른다).
- 위험도: 중간 (전역 이름이 늘거나 옮겨진다. `tests/test_frontend_values.cjs:20-43`은 `frontend/*.js` 전체에서 `function 이름(`을 찾아 첫 번째 것을 잘라 쓰므로, 새 파일에 `intervalLabel`·`controlState`·`typingRate`와 같은 이름을 만들면 안 된다. `tests/test_waveform_timing.cjs`는 file-waveforms.js의 `tick`이 쓰는 이름 목록을 고정한다)
- 동작 변경 가능성: 없음
- 확인: 로드 순서는 `index.html:10-55`의 `<script`·`<link` 줄을 모두 읽어 확인했다. `const \$ =` → `app.js:24`. `PAUSED_STATES` → `app.js:75`, `progress-status.js:22`. `function clock` → file-waveforms.js:92, question-view.js:52(입력이 'HH:MM:SS' 글자라 다른 함수), `progress-status.js:31`.
- 판정: 판단 필요 (지금 순서의 이유를 문서에서 찾지 못했다. 묶음 D가 app.js 최상위 의존을 확인한 뒤 정할 일이다)


### 묶음 F: 프런트 CSS

#### F-001
- 분류: 2 중복(덧칠) / 4 문제를 일으킬 수 있는 코드
- 위치: analysis.css:6, analysis.css:44(`.result-top .review-heading-actions button{padding:0 8px}`), workspace-shell.css:34, workspace-shell.css:186, workspace-shell.css:135
- 현재: 보기 칩 묶음은 `<div class="review-heading-actions view-controls">`(index.html:123)이고 `.result-top` 안에 있다. analysis.css:6 `.result-top .review-heading-actions button {height:30px;padding:0 10px;font-size:12px}` 의 명시도는 (0,2,1), workspace-shell.css:186 `.view-controls button { height:36px; padding:0 12px }` 는 (0,1,1)이다. 명시도가 높은 앞 파일 규칙이 이기므로 계산상 보기 칩은 **30px 높이·좌우 10px**이고, workspace-shell.css 34·186·135줄의 height·padding 은 적용되지 않는다. DESIGN.md:82 는 "보기 버튼은 36px 칩"이라고 적는다.
- 고칠 방법: 먼저 실제 높이를 잰다(Playwright `getBoundingClientRect`). 30px 이면 둘 중 하나를 사용자가 정한다. (가) 화면 유지: workspace-shell.css 의 죽은 height·padding 선언을 지우고 30px 을 `.view-controls button` 한 곳에 적은 뒤 analysis.css:6·44 의 해당 부분을 지우고 DESIGN.md:82 를 30px 로 고친다. (나) 설계대로: analysis.css:6·44 를 지워 36px 로 만든다(화면이 바뀐다).
- 위험도: 중간
- 동작 변경 가능성: (가) 없음 / (나) 있음(보기 칩 높이 30→36px, 좌우 여백 10→12px, 760px 이하 7px)
- 확인: `review-heading-actions` 를 frontend·tests·docs·DESIGN.md 에서 검색 → analysis.css 3곳과 index.html:123 뿐. tests 에서 `toggle` + `height|36|30` 검색 → 칩 높이를 재는 검사 0건. 높이를 정하는 더 높은 명시도의 규칙은 없음(`.results .view-controls button:disabled` 는 색만).
- 판정: 판단 필요(설계 문서와 실제 계산값이 다르다. 어느 쪽이 맞는지 사용자 결정. 실측 전이라 "30px"은 정적 계산값)

#### F-006
- 분류: 2 중복(덧칠) — ENGINEERING 8.6 "CSS 덧칠 정리"
- 위치: style.css:6·8 전체, portal.css:5-53, subtitle-workspace.css:7-44·107-118, video-review.css:6-12·37-44, analysis.css:9-43, workspace-controls.css:46-197, workspace-shell.css:33-107 ↔ 184-242
- 현재: **같은 선택자가 같은 속성을 두 번 이상 선언한 경우가 332건**이다(미디어 조건이 같은 것끼리만 셈. 띄어쓰기만 다른 `@media(max-width:760px)`·`@media (max-width: 760px)` 는 따로 세어 실제는 더 많다). 대부분 "style.css 기본값 → portal/typography → subtitle-workspace → workspace-shell" 순으로 3~4번 칠한다. 대표:
  - `.segment textarea` background: style → portal:37 → subtitle-workspace:28 → workspace-shell:56 (4번), min-height 76→84→44px, border-radius 6→8→var(--radius-control)
  - `.download-menu` width 245px→min(288px,…)→280px, border-radius 7→6→12→16px, max-height 4번
  - `.result-bottom` padding·background 각 3~4번, `.result-top` padding·background 3번, `.dialog-header` padding·background 3번
  - `#toast` border-radius 7→6→10→14px, `dialog` border-radius 8→16→20px
  - 값까지 같은 재선언: `button.primary` 색 3속성(style=portal:16), `.workspace` padding·gap·max-width·display(style=workspace-shell:14), `.panel` 3속성, `.file-navigation` display·align-items·gap, `.actions` gap 3번 모두 8px, `.review-overview` padding(analysis:9=workspace-shell:59), `.overview-close` height·padding(analysis:12=workspace-shell:189), `.interval-controls :disabled`(portal:47=typography:48 규칙 통째), `:focus-visible` outline-offset
  - 한 파일 안 덧칠: workspace-controls.css 46-145 ↔ 184-197(`.setup .section-heading` margin-bottom 10→8→12px, `.setup .batch-row` margin-bottom 12→8→12px, `.setup .settings-section` padding 2번, `.setup .workflow-stages li` font-size 11→12→13px·color 2번), workspace-shell.css 33-66 ↔ 185-192·234-242(`.view-controls` gap·padding·background, `.view-controls button` border-radius 7→8→pill, `#subtitle-body .cue-jump` background)
  - 지금 구조에서 통째로 덮인 규칙: style.css:8 `.workflow-stages li{color:#64748b}`·`[data-state=failed]{color:#b45309}`(← workspace-controls.css:131-133·180·195), workspace-controls.css:75 `.model-hint` 의 color `#ff0000`·font-size·display·margin(← workspace-shell.css:291; `cursor:help` 만 살아 있음), video-review.css:12 `#review-video` background `#111827`, progress-status.css:5 의 background(← workspace-controls.css:107)
- 고칠 방법: 한 번에 하지 않고 구성 요소 단위로 한다. (1) 값이 같은 재선언과 통째로 덮인 규칙부터 지운다. (2) 선택자별로 마지막에 이기는 값만 남겨 그 요소의 "주인 파일" 한 곳에 모은다(예: `.download-menu`·`.result-bottom`·`.actions` 는 workspace-shell.css, `.setup …` 은 workspace-controls.css). (3) 요소마다 지우기 전후의 `getComputedStyle` 전체를 1440·1024·760·375px × 라이트·다크 × 기본/hover/disabled 에서 비교해 차이 0건을 확인한다(ENGINEERING 4.2 가 테마 전환에 쓴 방법과 같다).
- 위험도: 중간(값이 같은 재선언만 지우면 낮음. 값이 다른 덧칠은 명시도가 다른 규칙이 사이에 끼어 있어 손으로 판단하면 틀리기 쉽다. F-001 이 그 예)
- 동작 변경 가능성: 없음(계산값 비교를 통과했을 때)
- 확인: 주석을 지우고 규칙을 파싱해 (미디어 조건, 선택자, 속성)별 선언 위치를 링크 순서로 나열 → 2번 이상 332키. 전체 표는 이 점검 세션의 도구 출력에만 있고 파일로 남기지 않았다(같은 한 줄 스크립트로 다시 뽑을 수 있다).
- 판정: 판단 필요(ENGINEERING.md:1103 이 "CSS 덧칠 정리"를 다음 구조 작업 후보로 남겨 둠. 범위와 검증 방법을 정한 뒤 진행)

#### F-007
- 분류: 6 구조 문제(엉뚱한 위치의 규칙) / 4
- 위치: subtitle-workspace.css:122-128, video-review.css:49·53·55·57, video-review.css:37-44, batch-download.css:24, subtitle-workspace.css:115-118
- 현재: 파일 머리말의 역할과 맞지 않는 규칙이 섞여 있다.
  - subtitle-workspace.css:124-126: 왼쪽 사이드바 규칙(`.settings-section`, `.settings-body`, `.setup .queue-section { flex:none; height:240px }`)이 자막 검토 파일에 있다. 이 블록은 원래 "900px 이하 세로 쌓기"용인데 `.workspace`·`.results` 줄은 죽었고(F-004) **`.setup .queue-section` 240px 고정만 761~900px 폭에서 살아 있다**(workspace-controls.css:84·123 보다 뒤 파일이고 명시도가 같다). 2단 격자가 유지되는 폭에서 영상 목록만 240px 로 고정되는 것이 의도인지 알 수 없다.
  - video-review.css:57 `#toast` 위치(900px 이하), :49 `.workspace` padding, :53 `.result-top`, :55 `.file-navigation`: 플레이어 파일에 전역 배치 규칙.
  - video-review.css:37-44: 자막 행 격자(`#subtitle-body .segment`, `.cue-jump`, `--review-time-width`)가 플레이어 파일에 있고 workspace-shell.css:48-54 가 다시 칠한다.
  - batch-download.css:24 `.actions` 간격·버튼 여백(1280px 이하), subtitle-workspace.css:115-116 `#upload-rejections`(사이드바 요소).
- 고칠 방법: F-006 정리 때 각 규칙을 주인 파일로 옮긴다(사이드바 → workspace-controls.css, 전체 틀·`#toast` → workspace-shell.css, 자막 행 → subtitle-workspace.css). 같은 명시도의 규칙은 파일을 옮기면 순서가 바뀌므로, 옮길 때마다 계산값 비교를 한다. 761~900px 의 240px 고정은 사용자에게 의도를 확인한다.
- 위험도: 중간
- 동작 변경 가능성: 없음(순서를 지켜 옮길 때) / 240px 규칙을 지우면 있음(761~900px 에서 영상 목록 높이)
- 확인: `.setup .queue-section` 의 height 선언을 모두 나열 → workspace-controls.css:123(높이 760 이하), :127(폭 760 이하), subtitle-workspace.css:126(폭 900 이하), workspace-shell.css:210(폭 760 이하 `auto`). 761~900px 에서는 subtitle-workspace.css:126 이 마지막.
- 판정: 판단 필요(240px 고정의 의도) / 나머지 이동은 고칠 목록

#### F-010
- 분류: 2 중복(라이트 전용 블록의 재선언)
- 위치: workspace-controls.css:156, 160-162, 164(일부), 167(`border-left:0`), 171, 172, 174, 175
- 현재: `:root[data-theme=light] .setup …` 블록(150-176) 가운데 테마 구분 없는 앞 규칙과 **선언이 같은** 것이 있다.
  - 160-162줄 = 114-116줄(`.setup .settings-action button.primary` 기본·hover·active, 값 동일)
  - 156줄 = 52줄(`.setup button:disabled`: `--color-disabled-text`·`-bg` 는 `.setup` 에서 사이드바 값으로 다시 매핑되므로 결과가 같다)
  - 174줄 = 108줄(`data-error` 배경·글자색), 171줄 ≒ 89줄(border 0 + 아래 선), 167줄의 `border-left:0` = 91줄
  - 172줄 `background:transparent`: 토큰 `--color-sidebar-stage` 의 라이트 값이 이미 `transparent`(tokens.css:116)
  - 175줄 `.workflow-stages [data-state=active] { background:transparent; box-shadow:none }`: 그 요소에 배경·그림자를 주는 규칙이 없다
- 고칠 방법: 위 줄을 지운다. 단 라이트 블록은 명시도가 한 단계 높아 **다른 규칙을 누르는 역할**을 겸할 수 있다(예: 152줄 `…​.setup button` 배경이 160줄 없이는 `.primary` 를 회색으로 덮는다 → 160-162줄은 값은 같아도 152줄 때문에 필요할 수 있다). 줄마다 지운 뒤 라이트 테마 계산값을 비교하고, 필요한 줄은 이유를 주석으로 남긴다.
- 위험도: 중간(`tests/light-sidebar.spec.cjs`·`theme-polish.spec.cjs` 가 사이드바 색을 읽는다)
- 동작 변경 가능성: 없음(비교 통과 시). 160-162줄은 지우면 바뀔 가능성이 높으므로 남기는 쪽이 기본
- 확인: 각 줄의 선언을 앞 규칙과 대조(위 줄 번호). tokens.css:116 `--color-sidebar-stage: transparent`.
- 판정: 판단 필요(줄마다 계산값 확인이 필요하다. 정적으로 확실한 것은 172·174·175줄)

#### F-014
- 분류: 4 문제를 일으킬 수 있는 코드(Chrome 94 호환)
- 위치: workspace-shell.css:9-13, 308-329, 366-370, 434-436; video-review.css:5
- 현재: `:has()`·컨테이너 쿼리·`@layer`·중첩·`color-mix()`·`:where()`·개별 transform 속성은 **쓰지 않는다**(주석에만 `:has()` 언급). `inset`(header.css:114)·`aspect-ratio`·`:is()`·`gap`(flex)·`accent-color`·`scrollbar-gutter`·`clamp()`·`min()` 은 Chrome 94 에서 된다. `dvh` 는 모두 `vh` 선언 뒤에 두거나 `@supports` 로 나눴다. 남는 차이는 다음 셋이다.
  - (가) 선택상자 펼침 목록(308-329): `appearance: base-select`, `::picker(select)`, `::picker-icon`, `::checkmark` 는 Chrome 135 이상이다. Chrome 94 는 이 규칙들을 버리므로 기본 목록으로 보인다(주석에 의도로 적혀 있음). 다만 **버려지지 않는 줄**이 있다: 312줄 `.setup select:not([multiple]) { display:flex; align-items:center }`, 317줄 `.setup select option { display:flex; min-height:36px; padding:0 10px; border-radius:8px; font-size:13px … }`, 318-319·321줄. Chrome 94 의 기본 `<select>`·팝업 목록에 이 값이 어떻게 듣는지는 확인된 적이 없다.
  - (나) 스크롤바(9-13): `scrollbar-width`·`scrollbar-color` 는 Chrome 121 이상이고, 그 버전부터는 이 속성이 있으면 `::-webkit-scrollbar*` 규칙이 무시된다. 따라서 최신 Chrome 은 9줄(모든 곳 `--color-scrollbar`), Chrome 94 는 10-13줄(사이드바만 `--color-sidebar-scrollbar`)로 그린다. 다크에서 두 토큰 값이 다르다(`#767676` / `#737373`).
  - (다) 근거 자막 3줄 자르기(434-436): `-webkit-line-clamp` + `display:-webkit-box` 는 94 에서 된다. `line-clamp`(접두사 없음)는 무시된다. 문제없음.
  - video-review.css:5 의 `!important` 3개는 브라우저 확장(Video Speed Controller)의 인라인 스타일을 이기려는 것이라 필요하다. `!important` 는 이 줄과 style.css `[hidden]{display:none!important}` 뿐이다(남용 없음).
- 고칠 방법: (가) 312·317-321줄을 `@supports (appearance: base-select) { … }` 로 감싸 Chrome 94 에는 아예 닿지 않게 한다(최신 Chrome 의 모양은 그대로). (나) 는 두 버전의 스크롤바 색을 같게 하려면 9줄의 색을 사이드바에서도 `--color-sidebar-scrollbar` 로 주는 규칙 하나를 더한다(다크 사이드바 스크롤바가 `#767676`→`#737373`).
- 위험도: 중간((가): `tests/select-chevron.spec.cjs`·`history.spec.cjs` 가 선택상자를 본다) / 낮음((나))
- 동작 변경 가능성: (가) 최신 Chrome 없음, Chrome 94 는 바뀔 수 있음(지금 상태를 모름) / (나) 있음(다크 사이드바 스크롤바 색 3단계)
- 확인: `:has\(|@container|@layer|color-mix|:where\(|@property|text-wrap|subgrid|^\s*&|translate:|scale:|rotate:` 를 frontend/*.css 에서 검색 → 주석 1건(workspace-shell.css:490)뿐. ENGINEERING.md:1092 "미검증: Chrome 94 실기".
- 판정: 판단 필요(Chrome 94 에서 지금 어떻게 보이는지 실기 확인이 없다. 일어나는 경로를 정적으로는 못 댄다)


### 묶음 G: 실행·설치 스크립트, 설정, CI, 학습 스크립트

#### G-008
- 분류: 4 문제를 일으킬 수 있는 코드
- 위치: bangul-subtitle-windows/prepare_analysis.py:27-31, 134-141 (`check`)
- 현재: `check` 는 "검사 중 예외는 2(설정 오류)"를 지키려고 `try` 안에서 `backend.app.analysis_model.LlamaTextModel` 을 import 한다. 그런데 같은 모듈을 28줄에서 이미 최상위로 import 하고(`TEXT_MODEL_ENV`), 27·29줄도 `backend.app` 을 최상위로 import 한다. import 단계 예외는 `check` 에 닿기 전에 traceback 과 종료 코드 1로 끝나고, bat 는 1을 "받아야 함"으로 읽는다(docstring 131-132줄이 막으려던 바로 그 경로).
- 고칠 방법: `check` 안의 중복 import 를 지우고, `--check` 일 때 최상위 import 실패도 2가 되게 `__main__` 블록에서 감싼다. 가장 작게는 `backend.app` import 를 `prepare`·`check` 가 쓰는 곳으로 내리지 말고, `if __name__ == '__main__'` 의 `--check` 분기를 `try/except Exception → 2` 로 감싸는 것만으로는 최상위 import 를 못 잡으므로, 인자 해석을 먼저 하고 그 뒤에 import 하는 구조가 필요하다. 테스트가 `prepare_analysis.HARRIER_HASHES`·`ROOT`·`fetch`·`zipfile` 을 모듈 속성으로 patch 하므로 이름은 모듈에 남아야 한다.
- 위험도: 중간
- 동작 변경 가능성: 있음(import 실패 때 종료 코드 1 → 2. bat 가 3GB 를 다시 확인하지 않고 멈춘다)
- 확인: Read 로 확인. `tests/test_analysis_default.py:64-67` 은 `LlamaTextModel` 생성 예외만 검사한다. import 실패가 실제로 나는 조건(패키지 손상 등)은 재현하지 않았다
- 판정: 판단 필요(일어나는 경로를 실행으로 확인하지 못했고 종료 코드가 바뀐다. 환경 검사(1단계)를 통과한 뒤라 드문 경우다)

#### G-009
- 분류: 4 문제를 일으킬 수 있는 코드
- 위치: bangul-subtitle-windows/run_windows.py:533-562 (`run_locked`), 408-442 (`stop_server`·`_stop_running_server`), 576-579
- 현재: Ctrl+C 한 번이면 557줄이 받아 `finally` 의 `stop_server` 가 서버를 정상 종료시키고(최대 15초+5초) `remove_own_server_info` 로 `server.json` 을 지운다. 이 정리 도중 Ctrl+C 가 **한 번 더** 오면 `KeyboardInterrupt` 가 `finally` 안에서 다시 나고, 그 뒤의 terminate·kill 단계와 POSIX 의 `os.killpg`, `remove_own_server_info` 가 모두 건너뛰어진다. `main` 의 `except Exception` 은 `KeyboardInterrupt` 를 잡지 않는다. SIGTERM·SIGHUP 은 `_interrupt_once` 가 두 번째부터 무시로 바꾸지만 SIGINT 에는 같은 처리가 없다.
  - 결과: 서버가 제때 끝나지 않는 경우(Worker 의 네이티브 연산, ENGINEERING 3.2 "종료 시간의 상한은 보장하지 않는다") 서버가 포트와 잠금을 쥔 채 남고, Rocky 에서는 llama-server 그룹 정리도 빠진다. 낡은 `server.json` 도 남는다.
- 고칠 방법: `run_locked` 의 `finally` 첫 줄에서 SIGINT 를 무시로 바꾼 뒤 `stop_server` 를 부른다(`_interrupt_once` 와 같은 생각). `stop_server` 자체에 20초 상한이 있어 창이 무한히 잡히지 않는다.
- 위험도: 높음(프로세스 수명·신호)
- 동작 변경 가능성: 있음(정리 중 두 번째 Ctrl+C 가 정리를 끊지 못한다)
- 확인: Read 로 경로를 따라갔다. `stop_server|_interrupt_once|SIGINT` 를 tests 에서 검색 → `test_launcher_ports.py:34-41` 은 POSIX 그룹 종료만 검사하고 두 번째 Ctrl+C 는 검사하지 않는다. 실제 Windows·Rocky 에서 재현하지 않았다(Windows 는 `wait` 가 끝난 뒤에야 예외가 나므로 시점이 다를 수 있다)
- 판정: 판단 필요(리팩토링 범위를 넘는 동작 수정이고 실행으로 확인하지 못했다)

#### G-012
- 분류: 6 구조 문제
- 위치: bangul-subtitle-windows/run_windows.py:1-686 전체
- 현재: 한 파일에 (가) 실행기(잠금·포트·기존 서버 재사용·낡은 서버 교체·종료), (나) 자식 서버 진입점(`serve`, `kill_children_with_server` 의 ctypes 40줄), (다) 용어 사전 시드 준비(85-135), (라) Chrome 찾기가 있다. 686줄 중 주석·docstring 이 170줄쯤이고 구획 주석으로 나뉘어 있다. `main` 의 `while True`(591-613)는 `replaced_until` 이 None/시각 두 상태를 겸해 한 번에 읽히지 않는다.
- 고칠 방법(후보): `main` 의 "잠금을 못 잡았을 때" 부분만 `wait_for_lock_after_replace(deadline)` 같은 함수로 뽑아 루프를 두 단계로 나눈다. 파일 분리는 권하지 않는다. 이유: bat·sh 가 `run_windows.py` 한 파일을 부르고, 테스트가 `run_windows.<이름>` 20여 개를 patch 하며(`PORTS`·`app_config`·`app_json`·`own_server_port`·`port_free`·`write_log`·`launcher_lock`·`wait_for_existing_app`·`find_running_app`·`replace_stale_app`·`run_locked`·`use_existing_app`·`configure_environment`·`prepare_term_dictionary`·`LOG_MAX_BYTES`·`ROOT`·`STATE`·`WORKSPACE`), `test_launcher_job.py:36-37` 은 자식 프로세스에서 `run_windows.kill_children_with_server` 를 직접 부르고, `test_prepare_gpu.py:157` 은 `run_windows.py` 글 안에 `compute_device.detect()` 가 있는지 본다. `tests/integration_real.cjs` 는 `run_windows.py --serve` 를 진입점으로 쓴다. 문서(ENGINEERING 3.2)도 `run_windows.rotate_log`·`run_windows.kill_children_with_server` 로 가리킨다.
- 위험도: 중간(루프 정리) / 높음(파일 분리: 실행기 동시 실행·잠금)
- 동작 변경 가능성: 없음(루프 정리만 할 때)
- 확인: `patch(\.object)?\(` 와 `run_windows` 를 tests 에서 검색 → test_cpu_configuration.py:28-30, test_launcher_ports.py:29-50, test_stale_server.py:70-121, test_launcher_job.py:36-37, test_prepare_gpu.py:157, integration_real.cjs(2건)
- 판정: 판단 필요(분리 이득이 테스트·문서 이동 비용보다 작아 보인다. 루프 정리만 할지 결정 필요)

#### G-013
- 분류: 2 중복 코드 / 5 일관되지 않은 방식
- 위치: bangul-subtitle-windows/prepare_analysis.py:59-70, 98-104 · prepare_gpu.py:61-67, 87-98 · prepare_ffmpeg.py:76-88, 110-140 · prepare_analysis.py:73-87
- 현재: 세 스크립트의 "받기 → 풀기 → 기록 → 압축본 처리"가 서로 다르다.
  - CPU llama 런타임(`prepare_analysis.prepare`): 압축본(24MB)을 `tools/` 에 **남기고**, `prepare()` 가 돌 때마다 해시를 다시 계산하고 **다시 푼다**(Harrier 만 빠졌어도). 풀림 여부 기록이 없다.
  - CUDA 런타임(`prepare_gpu`)·FFmpeg(`prepare_ffmpeg`): 풀고 나서 압축본을 지우고 `resource.json`/`resource-<os>.json` 으로 "이미 준비됨"을 판단한다.
  - Harrier(`prepare_embedding`): 혼자 `huggingface_hub.hf_hub_download(force_download=True)` 를 쓴다. `fetch_verified` 의 이어받기·재시도를 쓰지 않고, `models/harrier/.cache/` 가 생긴다. 536MB 가중치가 끊기면 처음부터다.
  - `__main__` 의 "예외를 한 줄로 찍고 1" 블록이 `prepare_ffmpeg.py:157-162` 와 `prepare_gpu.py:159-164` 에 같은 모양으로 있다(문구만 다름).
- 고칠 방법(후보): CPU 런타임도 CUDA 와 같은 수명주기(풀린 뒤 기록, 준비됐으면 건너뜀)로 맞춘다. Harrier 는 `HARRIER_HASHES` 에 크기가 없어(`analysis_embedding.py:37-44` 는 `model.safetensors` 크기만 있다) `fetch_verified` 로 바꾸려면 파일별 크기 상수를 더해야 한다.
- 위험도: 높음(설치 흐름·오프라인 반입. 앱의 준비 판정 `LlamaTextModel.readiness` 와 맞물린다)
- 동작 변경 가능성: 있음(압축본이 남지 않음, `.cache` 폴더가 안 생김, 다시 풀지 않음)
- 확인: Read 로 대조. `tests/test_analysis_default.py:69-82` 가 `huggingface_hub` 를 가짜로 바꿔 `force_download` 동작을 고정한다. `.gitignore:6` 이 `tools/llama-*.zip` 을 제외하고 ENGINEERING 8.5 7단계가 이 압축본을 손으로 지운 기록이 있다
- 판정: 판단 필요(동작이 바뀌고 Rocky 폐쇄망 반입 절차에 닿는다. 리팩토링이 아니라 설치 설계 변경이다)

#### G-014
- 분류: 2 중복 코드 / 6 구조 문제
- 위치: bangul-subtitle-windows/start_windows.bat:36-70 ↔ start_linux.sh:83-122 · setup_windows.bat:19-38, 63-110 ↔ start_linux.sh:32-81 · download_models.bat:12-20
- 현재: "확인(`--check`) → 없으면 받기 → 실패 처리" 네 쌍(음성 모델·분석 모델·GPU·FFmpeg)이 bat 와 sh 에 한 번씩, 일부는 `download_models.bat` 에 또 있다. 안내 문구와 종료 코드 해석(`prepare_analysis.py --check` 의 0/1/2, GPU·FFmpeg 는 실패해도 계속)도 두 언어로 따로 적혀 있다. 한 번 시작할 때 Python 을 확인용으로만 5번 띄운다.
- 고칠 방법(후보): 3~6단계를 Python 한 곳(예: `windows_environment.py --prepare-all` 또는 `run_windows.py` 앞 단계)으로 모으고 bat·sh 는 "전용 Python → .venv → 패키지 → 그 진입점 → run_windows.py" 만 남긴다. 전용 Python 받기(curl·certutil·tar / curl·sha256sum·tar)는 Python 이 없을 때 하는 일이라 셸에 남아야 한다.
- 위험도: 높음(배포 요구 "bat 한 번 실행으로 설치 완료"의 본체)
- 동작 변경 가능성: 있음(창에 보이는 안내 문구의 출처와 순서가 바뀐다)
- 확인: 테스트가 bat·sh 글에 묶여 있다: `prepare_analysis.py --check` 가 start_windows.bat 에(test_analysis_default.py:58-59), `prepare_gpu.py --check` 가 두 파일에(test_prepare_gpu.py:155-156), `prepare_ffmpeg.py --check` 가 `run_windows.py` 보다 앞에(test_prepare_ffmpeg.py:153-155), venv 생성 줄 원문(test_python_runtime.py:26-33)
- 판정: 판단 필요(테스트 4곳이 지금 구조를 고정하고 실기 검증(Rocky 미검증)이 필요하다)

#### G-015
- 분류: 4 문제를 일으킬 수 있는 코드
- 위치: bangul-subtitle-windows/download_models.bat:10-29
- 현재: 수동 실행용이고 화면 안내(`frontend/generation-controls.js:282` "download_models.bat으로 준비해주세요")와 MODELS.md:17 이 가리킨다. 다른 bat 와 달리
  - `PYTHONIOENCODING`·`PYTHONUNBUFFERED` 를 정하지 않고 출력을 전부 `.state\model-download.log` 로만 보낸다(17줄). 3.6GB 를 받는 동안 창에 진행이 보이지 않는다. 리디렉션된 Python 출력은 PC 기본 코드페이지라 한글 줄(`download_models.py:122` "이어 받기 …")이 `chcp 65001` 창의 `type` 에서 깨질 수 있다.
  - `:failed` 가 항상 `type ".state\model-download.log"` 를 한다(26줄). `setup_windows.bat` 이 실패해 이 로그가 아직 없으면 "파일을 찾을 수 없습니다"가 먼저 나오고, 예전 실행의 로그가 있으면 그것이 나온다. `prepare_analysis.bat` 실패 때도 무관한 이 로그를 보여 준다.
- 고칠 방법: `start_windows.bat:41` 처럼 `-u -B download_models.py` 를 창에 그대로 보이게 하고(다른 bat 와 같은 `set` 두 줄 추가) `type` 줄을 지운다. 로그 파일을 꼭 남겨야 하면 `windows_environment.stream_command` 를 거치는 인자를 하나 더한다(`--prepare-analysis` 와 같은 방식).
- 위험도: 낮음
- 동작 변경 가능성: 있음(`.state\model-download.log` 가 더는 생기지 않거나 만드는 방식이 바뀐다. 실패 안내 문구 27줄이 이 파일을 가리킨다)
- 확인: `model-download\.log` 를 저장소에서 검색 → download_models.bat:7, 17, 26, 27 뿐(문서·테스트 참조 0건)
- 판정: 판단 필요(로그 파일과 안내 문구가 바뀐다)

#### G-016
- 분류: 4 문제를 일으킬 수 있는 코드(낡은 화면 문구)
- 위치: bangul-subtitle-windows/prepare_analysis.bat:23
- 현재: 안내가 "목차 제목 0.8B·전체 요약 4B·임베딩 CPU 모델을 준비합니다 … 약 8GB의 여유 공간"이다. 0.8B 프로필은 2026-10-31 에 삭제됐고(MODELS.md:36) 지금은 Qwen3.5-4B 하나를 제목·요약이 함께 쓴다(MODEL_FILES.txt:14, `prepare_analysis.py` 는 GGUF 하나만 받는다). 8GB 근거도 지금 받는 양(GGUF 2.74GB + Harrier 0.54GB + 런타임 24MB)과 맞지 않는다.
- 고칠 방법: `start_linux.sh:95` 와 같은 뜻으로 고친다(예: "목차·제목·요약 모델(Qwen3.5-4B)과 임베딩 모델을 준비합니다 …"). 여유 공간 수치는 근거를 확인해 정한다.
- 위험도: 낮음
- 동작 변경 가능성: 있음(창에 보이는 안내 문구)
- 확인: `0\.8B` 를 저장소에서 검색 → 실행 파일 중에서는 이 한 줄뿐. 나머지는 과거 측정·삭제 기록 문서
- 판정: 판단 필요(화면 문구는 계약. 사용자 확인 뒤 수정)

#### G-018
- 분류: 4 문제를 일으킬 수 있는 코드
- 위치: bangul-subtitle-windows/scripts/test.ps1:1, 6, 9, 14, 17, 24, 26, 28 · .editorconfig:4
- 현재: `test.ps1` 은 BOM 없는 UTF-8 이고 한글 문자열(`throw 'unittest 실패'`, `Write-Host '모든 검사 통과'` 등)이 있다. 17줄 주석이 말하듯 Windows PowerShell 5.1 에서 돌리는데, 5.1 은 BOM 없는 스크립트를 시스템 코드페이지(CP949)로 읽어 한글 문구가 깨져 보인다. 구문은 깨지지 않는 것으로 보인다(바이트 수준으로 따져 봤고 실행은 하지 않았다).
- 고칠 방법: `.editorconfig` 에 `[*.ps1] charset = utf-8-bom` 을 두고 파일에 BOM 을 붙이거나, 문구를 ASCII 로 바꾼다.
- 위험도: 낮음
- 동작 변경 가능성: 있음(검사 스크립트의 출력 문구가 바르게 보인다)
- 확인: `\A\x{FEFF}` 를 scripts·bat·sh·txt 에서 multiline 검색 → 0건(BOM 없음). ENGINEERING:828, 911 이 PowerShell 5.1 사용을 적고 있다. 깨져 보이는지는 실행하지 않아 확인하지 못했다
- 판정: 판단 필요(실행 확인 필요)

#### G-019
- 분류: 4 requirements 와 실제 import 의 불일치
- 위치: bangul-subtitle-windows/requirements-windows.txt:1-10
- 현재: `backend/app` 이 직접 import 하지만 고정 목록에 없는 패키지: `numpy`(clip_retry.py:55, checkpoints.py:213, waveforms.py:48, worker.py:405), `pydantic`(analysis_schema.py:29, api_models.py:25, history.py:24), `starlette`(main.py:40-42, batch_download_routes.py:25, upload_guard.py:22-23). 다른 패키지의 의존으로 들어온다. 목록에 있지만 직접 import 가 없는 것은 `ctranslate2`(faster-whisper 의 엔진, 버전 고정용)와 `python-multipart`(FastAPI 의 `Form`·`File` 이 요구)로 둘 다 필요한 고정이다. 쓰지 않는 패키지는 없다.
- 고칠 방법: 없음(지금은 그대로).
- 위험도: -
- 동작 변경 가능성: -
- 확인: `^\s*(import|from)\s+(numpy|pydantic|starlette|…)` 를 backend 와 앱 루트 `*.py` 에서 검색 → 위 위치. `ctranslate2` 는 compute_device.py·checkpoints.py 에 문자열·주석으로만 나온다
- 판정: 판단 필요(ENGINEERING 8.6 "이번에 하지 않은 것": numpy·pydantic·starlette 고정 추가는 설치된 PC 가 오프라인이면 앱이 뜨지 않아 폐쇄망 반입 묶음을 만들 때 하기로 보류)

#### G-023
- 분류: 2 중복 코드 (finetuning, 가볍게)
- 위치: finetuning/scripts/analyze.py:33, 36-37, 43-44, 65-70 ↔ eval_generate.py:39, 43-44, 72-82 · prepare_data.py:27
- 현재: `LEVELS`, 부정어 정규식 `NEGATIVE`, `LINE_REF`, `iou`, `duplicated` 가 `analyze.py` 와 `eval_generate.py` 에 같은 내용으로 있고 `NEGATIVE` 는 `prepare_data.py` 에도 있다. `analyze.py` 는 `app_prompt.json` 이 없어도 돌게 되어 있어(34-35줄) 그 파일을 최상위에서 읽는 `eval_generate.py`(41줄)를 그대로 import 할 수 없다.
- 고칠 방법: 고친다면 공용 값 다섯 개를 `scripts/metrics.py` 로 옮긴다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: Read 로 대조. 죽은 함수는 찾지 못했다(`plots.py` 의 `smooth`·`fmt`·`GEN_KEYS`·`OOD_KEYS`, `analyze.py` 의 `dup_rate`·`rows_of`·`sign_test` 모두 같은 파일에서 쓰인다)
- 판정: 판단 필요(실험은 중단 상태다(커밋 b2b4f85 "E010 어댑터 채택, 실험 중단"). 결과 재현용 기록이라 손대지 않는 편이 낫다)

#### G-024
- 분류: 4 하드코딩된 경로·주소 (finetuning, 가볍게)
- 위치: finetuning/scripts/sync.sh:7-9 · eval_generate.py:36-38 · train.py:33-34 · queue.sh:5-6 · reeval.sh:5-6
- 현재: 빌린 GPU 서버의 주소와 포트 기본값(`root@172.218.118.138`, `55476`)이 Git 에 든 `sync.sh` 에 있다(`FT_HOST`·`FT_PORT` 로 바꿀 수 있다). 서버 경로 `/workspace/q/...`, `/workspace/finetuning`, `/venv/main/bin/activate`, 포트 18090 이 네 파일에 글자로 있다. `eval_generate.py:143` 은 서버 로그 파일을 열고 닫지 않으며 199줄은 `terminate` 뒤에 `wait` 하지 않는다.
- 고칠 방법: `sync.sh` 의 기본 주소를 지우고 `FT_HOST` 가 없으면 사용법을 출력하고 끝낸다. 나머지 경로는 서버 한 대 전용 스크립트라 그대로 둔다.
- 위험도: 낮음
- 동작 변경 가능성: 있음(`sync.sh` 를 인자 없이 쓰던 사용법)
- 확인: `workspace/q|/venv/main|172\.218|/workspace/finetuning` 를 finetuning 에서 검색 → 위 위치와 README.md:9, 184, 191, 193
- 판정: 판단 필요(실험 중단 상태. 공개 저장소라면 서버 주소만은 지우기를 권한다)


### 묶음 H1a: Python 테스트: 목차·요약·문제

#### H1a-001
- 분류: 6 구조 문제
- 위치: bangul-subtitle-windows/tests/test_analysis_topics.py:42-137 (`source`·`Embedding`·`Model`), test_analysis.py:49-70 (`Model`), test_analysis_requests.py:32-60 (`TextModel`·`Worker`), test_analysis_model.py:42-75 (`SCHEMA`·`FakeModel`), test_summary.py:52-69 (`Model`·`PipelineModel`)
- 현재: 공용 대역·도우미가 테스트 모듈 안에 있고, 테스트 모듈끼리 서로 import 한다(`test_questions` → `test_summary` → `test_analysis` → `test_analysis_topics` 4단 상속). 묶음 밖에서도 가져다 쓴다: `run_analysis_browser.py:23-24`, `run_whitebox_chapters_browser.py:14`, `run_summary_quality.py:45`, `run_summary_cpu.py:39`, `test_whitebox_batch_upload.py:1139`, `test_whitebox_core_summary.py:21-22`, `test_whitebox_core_analysis2.py:30-31`, `test_whitebox_core_analysis.py:31·39`, `test_video_workflow.py:37`. 그래서 파일마다 "다른 테스트가 import 하는 이름이라 바꾸면 안 된다"는 머리말을 달고 있다.
- 고칠 방법: 대역·도우미만 테스트 없는 모듈 하나로 옮기고(이미 있는 `tests/summary_fixtures.py` 를 넓히거나 같은 성격의 `analysis_fixtures.py`), 기존 테스트 모듈은 그 이름을 다시 내보내(`from analysis_fixtures import Model, source, Embedding`) 바깥 9개 파일을 건드리지 않는다. `test_analysis.Model` 과 `test_analysis_requests.TextModel` 은 "identity + readiness + close 를 더한 앱용 대역"으로 같은 역할이므로 하나로 합칠 수 있다(차이: 전자는 identity 로 지문 계산, 후자는 `available` 토글).
- 위험도: 중간 (묶음 밖 9개 파일이 이 이름에 묶여 있다)
- 동작 변경 가능성: 없음
- 확인: `^\s*(from|import) (test_\w+|summary_fixtures)` 를 `bangul-subtitle-windows/**/*.py` 에서 검색 → 위 목록(30줄). `finetuning/**/*.py` 에서 `test_analysis|test_summary|summary_fixtures|test_questions` → 0건.
- 판정: 판단 필요. ENGINEERING 8.5 5단계·"하지 않은 것"이 "unittest 파일 병합·이동은 하지 않음"으로 정했고, 8.6 단계 5 "하지 않은 것"은 "내부 이름·호출 순서에 묶인 테스트의 정리"를 다음 후보로 남겼다. 옮길지 말지는 본 리팩토링 범위 결정이 필요하다.

#### H1a-013
- 분류: 2 중복 코드
- 위치: bangul-subtitle-windows/tests/test_analysis_requests.py:212-220 (`test_configuration_change_is_blocked_until_explicit_refresh`), test_analysis_default.py:156-171 (`test_old_pending_request_requires_explicit_refresh`)
- 현재: 둘 다 "설정 지문이 다른 pending 요청 → `recover()` → `blocked_reason == 'CONFIG_CHANGED'` → `request('a')` → 옛 요청 `cancelled`"를 검사한다. 단언 대조:
  - 공통: `blocked_reason == 'CONFIG_CHANGED'`, 다시 요청 뒤 옛 요청 state `cancelled`.
  - requests 쪽만: 다시 요청한 뒤 실행해 `status['available']` 이 참.
  - default 쪽만: 복구 뒤 `worker.ids == []`, 다시 요청 뒤 `len(worker.ids) == 1`, 영상 상태 `completed`.
  - 입력 차이: requests 는 `model.fingerprint = 'different'` 로 지문 문자열을 직접 바꾸고, default 는 샘플링만 다른 실제 사양(`replace(DEFAULT_SPEC, top_k=None, presence_penalty=None)`)으로 지문이 달라지는 것까지 거친다.
- 고칠 방법: 합친다면 default 쪽에 "실행 → available" 두 줄을 더하고 requests 쪽 메서드를 지운다(공통 단언은 default 쪽이 모두 가진다).
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 두 메서드를 단언 단위로 대조(위 목록).
- 판정: 판단 필요. 지문이 달라지는 원인이 서로 달라(문자열 직접 변조 / 실제 사양 차이) "실패 경로가 다르면 중복이 아니다"(ENGINEERING 8.5 5단계)에 걸릴 수 있다. 진짜 중복으로 확정하지 않는다.

#### H1a-014
- 분류: 6 구조 문제 (내부 이름·호출 순서·비공개 속성에 묶인 테스트)
- 위치: 아래 "묶음 경계를 넘는 메모"의 목록 전체. 비공개 이름 직접 사용만 추리면 test_analysis_execution.py:85·94 (`Analyses._update`), test_summary_roles.py:47 (`Worker._recover_safely`), test_analysis_topics.py:331 (`analysis_anchor._refine`)·397 (`analysis_anchor._Caller`), test_analysis_model.py:234-239 (`LlamaTextModel._await_server`·`_launch`·`_completion_body`)
- 현재: 위 테스트들은 공개 동작이 아니라 비공개 메서드·호출 형태를 직접 부르거나 바꿔 끼운다. 특히 묶임이 강한 곳:
  - test_analysis_execution.py:92-94: `backend.app.analysis_service.analyze`·`assemble` 를 **import 한 쪽 이름**으로 patch 하고, `_update(phase=...)` 호출을 가로채 단계 순서 `['loading','chunking','chapters','chapters','summary','validating']`(102줄)를 정확히 고정한다. `analysis_service` 가 `analyze`·`assemble` 를 다른 방식으로 부르거나(모듈 경유) 단계 기록 방법을 바꾸면 4개 테스트가 깨진다.
  - test_summary_roles.py:69-70: `backend.app.analysis_model.os` 를 통째로 `SimpleNamespace(name, getenv)` 로 바꾼다. `LlamaTextModel.__init__` 경로가 `os.name`·`os.getenv` 말고 다른 `os.` 기능(`os.environ`·`os.path` 등)을 하나라도 쓰면 `AttributeError` 다.
  - test_summary.py:530-538: `Summaries.update` 를 감싸 `values.get('state') == 'completed'` 로 게시 호출을 고른다. 게시가 `self.update(run_id, state='completed', ...)` 한 번이라는 내부 형태(`summary_service.py:452`)에 묶인다.
  - test_summary_roles.py:41-52: `Worker(None, settings)` 를 직접 만들어 `worker.analyses`·`worker.summaries` 를 갈아 끼우고 큐에 `('summary', 'isolated')`·`None` 을 넣는다. 큐 항목 모양과 종료 신호 값에 묶인다.
  - test_analysis_default.py:57-59: `start_windows.bat` 소스 글자를 읽어 `'prepare_analysis.py --check'` 문자열이 있는지 본다.
- 고칠 방법: 본 리팩토링에서 위 이름·호출 형태를 바꿀 때 해당 테스트를 같은 커밋에서 고친다. 따로 정리한다면 `_refine`·`_Caller` 검사는 이미 공개 진입점 `plan_chapters(..., report=report)` 로 같은 값을 보는 test_analysis_topics.py:367-394 방식으로 옮길 수 있다(`report['truncated_calls']`).
- 위험도: 중간
- 동작 변경 가능성: 없음
- 확인: `(\._[a-z]\w*|import _\w+|'_[a-z]\w*')` 와 `patch(\.object|\.dict)?\(` 를 14개 파일에서 검색 → 비공개 이름 9줄, patch 43줄. 각 이름의 정의 위치는 `backend/app` 에서 `def (_update|_recover_safely|_launch|_completion_body|_await_server|_refine)\(|^class _Caller` 로 확인(analysis_service.py:344, worker.py:582, analysis_model.py:258·287·359, analysis_anchor.py:403·555).
- 판정: 판단 필요. ENGINEERING 8.6 단계 5 "하지 않은 것"이 "내부 이름·호출 순서에 묶인 테스트의 정리"를 다음 구조 작업 후보로 남겼다. 지금은 위험도 판단용 목록으로 쓴다.

#### H1a-015
- 분류: 6 구조 문제 (한 파일이 여러 대상을 검사)
- 위치: bangul-subtitle-windows/tests/test_summary.py:288-347, 705-759 / test_analysis_model.py:260-362
- 현재: `test_summary.py`(762줄) 의 `SummaryServiceTests` 안에 요약이 아닌 것이 섞여 있다. 288-347줄은 생성 범위(자막만·목차까지·`output-stage` 라우트) 검사이고, 705-759줄은 목차·요약 수동 수정(`PUT /overview`) 검사다. 같은 앱 준비가 필요해 이 클래스에 붙었다. `test_analysis_model.py` 의 `EvaluationContractTests`(260-362)는 제품 모델이 아니라 측정 스크립트 `tests/run_analysis_quality.py` 를 검사한다.
- 고칠 방법: H1a-002 의 기반 클래스를 만든 뒤 범위·overview 검사를 각각 작은 클래스(같은 파일 안)로 나누면 파일 이동 없이 구획이 생긴다. `EvaluationContractTests` 는 그대로 둬도 된다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 해당 구간을 직접 읽음.
- 판정: 판단 필요. ENGINEERING 8.5 "하지 않은 것: unittest 파일 병합·이동(5단계 사유)". 클래스만 나누는 것은 그 결정과 충돌하지 않지만 가치가 작아 결정에 맡긴다.

#### H1a-016
- 분류: 1 안 쓰는 코드 (테스트가 테스트 자신의 변환을 검사)
- 위치: bangul-subtitle-windows/tests/test_analysis_compat.py:35-44, 186-206
- 현재: 테스트 전용 `analysis_source()` 가 `SourceContractError` 를 잡아 `DomainError(str(exc), exc.status)` + `error.code = exc.code` 로 바꿔 던진다. 186-206줄의 `assertRaises(DomainError)`·`error.exception.code`·`.status` 단언은 제품이 아니라 이 헬퍼의 변환을 통과한 값을 본다(제품 계약은 `capture_source` 가 내는 `SourceContractError.code`·`.status`).
- 고칠 방법: 헬퍼의 try/except 를 지우고 `with store.connection() as db: db.execute('BEGIN'); return capture_source(db, job_id, revision)` 만 남긴다. 세 테스트는 `assertRaises(SourceContractError)` 로 바꾼다(같은 속성 `code`·`status` 를 그대로 단언). `DomainError` import 가 필요 없어진다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 헬퍼가 `exc.status`·`exc.code` 를 그대로 옮기는 것을 35-44줄에서 확인. 197·231·244줄은 이미 `SourceContractError` 를 직접 단언한다.
- 판정: 판단 필요. ENGINEERING 8.5 3단계가 "테스트만 쓰던 `Store.analysis_source` 를 `tests/test_analysis_compat.py` 헬퍼로 옮김"으로 일부러 이 모양을 남겼다.


### 묶음 H1b: Python 테스트: 그 밖의 단위 검사

#### H1b-008
- 분류: 2 중복 코드 (가짜 Worker 주변 객체)
- 위치: 가짜 체크포인트 관리자 + `load_model` 대역: test_basis_worker_errors.py:35-51, test_compute_device.py:250-264, test_worker_pipeline_contract.py:46-69. 가짜 Whisper 세그먼트·모델: test_checkpoint_transcribe_paths.py:25-57
- 현재: `open`·`transcribe`·`cleanup_completed` 를 가진 가짜 관리자가 세 파일에 각각 있고, H2b 의 test_whitebox_core_worker.py:329-335·424-431 에도 있다. `segment()`·가짜 디코더는 test_whitebox_core_checkpoints.py:196-222 에 거의 같은 것이 있다.
- 고칠 방법: 공용 모듈에 `fake_checkpoints(transcribe=...)` 와 `segment()` 를 하나씩 두는 방법이 있다. 다만 파일마다 기록하는 내용(trace·장치·payload)이 달라 인자가 늘어난다.
- 위험도: 중간
- 동작 변경 가능성: 없음
- 확인: `checkpoint_manager', (return_value|side_effect)` 를 tests 에서 → 6곳(basis_worker_errors:48, compute_device:266·283, worker_pipeline_contract:126, whitebox_core_worker:335·429)
- 판정: 판단 필요 (H2b 파일과 함께 정해야 하고, 합친 헬퍼가 지금보다 읽기 쉬울지 불확실하다. 8.6 단계 5 "하지 않은 것"의 '중복 테스트 통합' 후보에 해당)

#### H1b-010
- 분류: 2 중복 코드 / 6 구조 (`test_basis_*` 5개 파일을 따로 둘 이유)
- 위치: test_basis_checkpoint_open.py(7개), test_basis_dispatch.py(2개), test_basis_media_probe.py(7개), test_basis_segmentation.py(2개), test_basis_worker_errors.py(3개)
- 현재: 5단계가 9개를 지운 뒤 21개가 남았다. assert 단위로 다시 대조한 결과:
  - 다른 파일에 없는 검사(남길 것) 17개: checkpoint_open 7개(문구 `체크포인트가 없습니다`·`체크포인트와 다릅니다`·`음성 파일이 손상되거나 없습니다` 는 이 파일에만 있다), media_probe 7개(`일치하지 않습니다`·`영상 길이` 는 이 파일에만), worker_errors 3개(`로컬 모델을 불러올 수 없습니다`·`영상 처리에 실패했습니다`·`앱 종료로 작업이 중단` 은 이 파일에만).
  - 겹치는 것 3개: `test_checkpoint_whisper_dispatch`(basis_dispatch:18-22) ↔ test_whitebox_core_checkpoints.py:79-81 `test_manager_selection`(둘 다 `checkpoint_manager` 가 `Checkpoints` 를 만든다는 것. basis 쪽은 인자 전달도 본다). `test_each_independent_dispatch_path`·`test_invalid_mode_exits_before_dispatch`(basis_segmentation) ↔ test_whitebox_text.py:383-397 `test_validate_mode_defaults_and_mismatch`·`test_segment_subtitles_dispatch`(같은 patch 대상으로 adaptive·auto 위임과 `(None, 'time')` ValueError 를 본다. basis 쪽은 넘기는 인자와 time 분기의 `regroup` 호출까지 본다).
  - 자리만 다른 것 1개: `test_saved_structural_id_is_accepted_for_retry_by_backend`(basis_dispatch:24-32)는 `ClipRetries.request` 검사라 test_clip_retry.py 에 있을 내용이다.
- 고칠 방법: 선택지 (가) 그대로 둔다. (나) 겹치는 3개에서 basis 쪽에만 있는 단언(인자 전달·time 분기)을 whitebox 쪽 테스트에 옮기고 basis_dispatch·basis_segmentation 두 파일을 없앤다. 구조적 id 테스트는 test_clip_retry.py 로 옮긴다. checkpoint_open·media_probe·worker_errors 는 내용이 고유하므로 파일을 남기거나 각각 test_checkpoint_routes·test_media_probe·test_whitebox_core_worker 의 클래스로 옮긴다.
- 위험도: 낮음 (옮기기·지우기뿐)
- 동작 변경 가능성: 없음
- 확인: 위 문구 6개를 tests 에서 검색 → basis 파일에만(예외: `영상 처리에 실패했습니다` 는 whitebox-frontend.spec.cjs:1546 화면 문구). `segment_subtitles\(` 를 test_whitebox_text.py 에서 → 393·397줄
- 판정: 판단 필요 (ENGINEERING 8.5 5단계가 같은 5개 파일을 대조해 9개만 지우고 "파일 삭제·이동은 하지 않는다"고 정했고, '하지 않은 것'에도 unittest 파일 병합·이동이 있다. tests/README.md:19 는 `test_basis_*` 를 "다른 테스트가 전제하는 기본 분기"로 문서화한다)

#### H1b-011
- 분류: 2 중복 코드 / 6 엉뚱한 위치
- 위치: test_readable_cues.py:279-300 `PromptPolicyTests`, 324-401 `PromptCheckpointTests`
- 현재: `PromptPolicyTests.test_adapter_preserves_current_timestamps_prefix_and_hotwords` 는 `faster_whisper.WhisperModel` 을 바꿔 끼우고 `get_prompt` 가 시각·쉼표 토큰을 빼고 `prefix`·`without_timestamps=False` 를 지키는지 본다. test_whitebox_core_config.py:192-209 `test_text_context_model_paths` 가 같은 방식으로 같은 세 가지를 본다. readable_cues 쪽에만 있는 단언은 `hotwords` 전달 하나다. `PromptCheckpointTests` 2개는 체크포인트·인식 모델 검사인데 자막 재배치 파일에 있다(다른 파일에 없는 종단 검사라 내용은 고유하다).
- 고칠 방법: `hotwords` 단언을 whitebox_core_config 209줄에 더하고 `PromptPolicyTests` 를 지운다. `PromptCheckpointTests` 는 체크포인트 테스트 파일로 옮긴다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `text-context-v2|get_prompt` 를 tests 에서 → test_readable_cues.py, test_whitebox_core_config.py 두 파일
- 판정: 판단 필요 (8.5 5단계가 readable_cues ↔ whitebox_core_config 를 이미 대조해 3건만 지웠다. 이 테스트는 그때 남긴 것이다)

#### H1b-012
- 분류: 2 중복 코드 (부분 겹침)
- 위치: test_turbo_only.py:33-38, test_behavior_baseline.py:86-122 `RetiredModelTests`
- 현재: 지원을 끝낸 모델의 새 추론 거부를 두 파일이 각각 본다. turbo_only 는 이름 3개(`komix-medium`·`qwen3-asr`·`large-v3`)에 대해 `load_model` 이 DomainError 인지만 보고, behavior_baseline 은 DB 에 남은 옛 모델 값(별칭 `unsupported`)으로 문구와 409 를 본다. 입력이 달라 완전한 중복은 아니다.
- 고칠 방법: `RetiredModelTests` 를 test_turbo_only.py 로 옮기면 R-02 검사가 한 파일에 모인다(behavior_baseline 은 fixture 대조만 남는다). 지우는 테스트는 없다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `Small·Medium·Large\(Turbo\)만` 을 tests 에서 → test_behavior_baseline.py:122 1건
- 판정: 판단 필요 (파일 이동은 8.5 '하지 않은 것')

#### H1b-013
- 분류: 4 문제를 일으킬 수 있는 코드 (포트·시작 대기)
- 위치: test_security_guard.py:43-48·56-63, test_server_shutdown.py:83-90, test_launcher_ports.py:25-28
- 현재: (가) 세 곳 모두 소켓을 bind 해 번호를 얻고 닫은 뒤 그 번호를 다시 쓴다. 닫고 다시 여는 사이에 다른 프로세스(동시에 도는 Playwright 합성 서버 등)가 그 포트를 잡으면 서버가 뜨지 못하거나 `find_port()` 결과가 달라진다. (나) security_guard 의 시작 대기 루프(56-63)에는 `else` 가 없다. 서버가 5초 안에 안 뜨면 헤더 단언 두 줄을 건너뛴 채 진행하고, 뒤에서 "the endpoint never saw the client leave" 라는 엉뚱한 문구로 실패한다. server_shutdown.py:104-105 는 같은 루프에 `else: self.fail('Server startup timed out')` 가 있다.
- 고칠 방법: (나) security_guard 루프에 server_shutdown 과 같은 `else: self.fail(...)` 를 더한다. (가) security_guard 는 bind 한 소켓을 닫지 않고 `server.run(sockets=[sock])` 로 넘기면 경쟁이 없다. 포트 번호를 명령줄로 넘겨야 하는 server_shutdown 과 포트 목록을 검사하는 launcher_ports 는 그대로 둔다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 해당 줄을 읽어 확인. 실제 실패는 관측하지 않았다((가)는 다른 프로세스가 같은 순간 그 포트를 잡아야 일어난다)
- 판정: (나) 고칠 목록 / (가) 판단 필요 (일어나는 경로는 있으나 드물고 관측 기록이 없다)

#### H1b-014
- 분류: 4 문제를 일으킬 수 있는 코드 (너무 넓은 예외 단언)
- 위치: test_download_models.py:97
- 현재: 끊긴 내려받기를 `self.assertRaises(Exception)` 으로 받는다. 리팩토링으로 `fetch_verified` 안에서 `NameError`·`AttributeError` 가 나도 이 줄은 통과한다(뒤의 `.part.ranges` 존재 단언이 일부만 걸러 준다).
- 고칠 방법: 서버 500 이 올리는 실제 종류로 좁힌다(`urllib.error.HTTPError` 는 `OSError` 하위이므로 `OSError`). download_models.py 가 마지막 시도 예외를 그대로 올리는지는 G 묶음 코드에서 확인하고 정한다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `^\s+raise ` 를 download_models.py 에서 → 직접 올리는 것은 RuntimeError 6곳·SystemExit 1곳. HTTP 오류의 전달 방식은 읽지 않았다
- 판정: 판단 필요 (예외 종류 미확인)

#### H1b-016
- 분류: 4 문제를 일으킬 수 있는 코드 (정리)
- 위치: test_prepare_ffmpeg.py:34-35, test_prepare_gpu.py:27-28, test_launcher_job.py:42-51
- 현재: (가) 두 파일만 `tempfile.mkdtemp()` + `shutil.rmtree(..., ignore_errors=True)` 를 쓴다. 지우기에 실패해도 조용히 지나가 임시 폴더가 남는다. 다른 파일은 `TemporaryDirectory` 다. (나) launcher_job 은 `server.stdout` 파이프를 닫지 않는다(ResourceWarning).
- 고칠 방법: (가) `self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))`. (나) `self.addCleanup(server.stdout.close)`.
- 위험도: 낮음
- 동작 변경 가능성: 없음. (가)는 Windows 에서 파일이 잡혀 있으면 지금은 조용히 넘어가던 것이 오류로 드러날 수 있다
- 확인: `mkdtemp` 를 읽은 33개 파일에서 → 위 2곳
- 판정: 판단 필요 (실패 사례 없음, 이득이 작다)

#### H1b-017
- 분류: 6 구조 문제 (표준 라이브러리를 전역으로 바꿔 실패를 끼워 넣는 테스트)
- 위치: `patch.object(Path, 'write_text', side_effect=OSError)` test_completion_contract.py:98·test_readable_cues.py:244; `patch.object(Path, 'is_symlink')` test_basis_checkpoint_open.py:33; `patch.object(Path, 'stat', ...)` test_prepare_gpu.py:95; `patch('backend.app.reset_jobs.Path.rename')` test_workspace_move.py:68; `patch.object(run_windows.os, 'name', 'posix')` test_launcher_ports.py:37
- 현재: 제품 코드가 어떤 표준 함수를 쓰는지에 묶여 있다. 예: 감사 파일 쓰기 실패 검사 2건은 store.py:750 이 `Path.write_text` 를 쓴다는 사실에 기대고, 그 사이 다른 모든 `Path.write_text` 도 실패한다. store 가 이미 import 하는 `atomic_write_bytes`(store.py:41)로 바꾸면 두 테스트가 실패한다(조용히 통과하지는 않는다). `os.name` patch 는 with 블록 안에서 프로세스 전체의 `os.name` 을 바꾼다.
- 고칠 방법: 리팩토링에서 해당 제품 줄(store.py:750, checkpoints.py 의 `is_symlink`, reset_jobs.py 의 `Path.rename`, prepare_gpu.py 의 `Path.stat`, run_windows.py `stop_server` 의 `os.name`)을 바꿀 때 이 테스트를 같은 커밋에서 맞춘다. 테스트만 먼저 고칠 방법은 없다(제품 쪽 이음새가 필요하다).
- 위험도: 중간
- 동작 변경 가능성: 없음
- 확인: `patch\.object\(Path|Path\.rename|os, 'name'` 을 읽은 33개 파일에서 → 위 6곳과 test_windows_environment.py:55(`environment.os.name`)
- 판정: 판단 필요 (지금 틀린 결과를 내는 경로는 없다. 리팩토링 위험 정보)

#### H1b-018
- 분류: 6 구조 문제 (제품 코드가 테스트 patch 에 맞춰 굽은 곳)
- 위치: test_basis_worker_errors.py:47-49, test_compute_device.py:266-267·283-284, test_worker_pipeline_contract.py:122-130, test_basis_segmentation.py:18-33, test_checkpoint_routes.py:107-108, test_clip_retry.py:109·131·142·149·156·171·192, test_stale_server.py:55·75
- 현재: 테스트가 `'backend.app.모듈.이름'` 문자열로 patch 하므로 제품 코드가 그 이름을 "호출 시점에 모듈에서 찾도록" 짜여 있다. 제품 주석이 직접 밝힌 곳: worker.py:736(함수 안 지연 import `from .checkpoints import checkpoint_manager`), worker.py:235(`workflow_status.snapshot` 지연 import), worker.py:54(`require_audio_track` 모듈 수준 import), checkpoints.py:47(`safe_directory`·`sha256_file` 모듈 이름 조회)·76-77, segmentation.py:14(재구성 함수 지연 import), store.py:21-23·subtitle_results.py:40(`segment_subtitles` 를 store 가 인자로 넘김), clip_retry.py:22, analysis_model.py:24, waveforms.py:31·73, media_probe.py:16.
- 고칠 방법: 리팩토링에서 이 import 를 파일 머리로 올리거나 이름을 바꾸면 patch 가 듣지 않아 테스트가 실패한다(대부분 실제 모델·체크포인트 경로로 들어가 오류가 난다). 바꿀 때는 patch 대상을 "쓰는 쪽 이름"(`backend.app.worker.checkpoint_manager`)으로 함께 바꾼다. 묶인 이름 전체는 아래 메모에 있다.
- 위험도: 중간
- 동작 변경 가능성: 없음
- 확인: `테스트가 .*(patch|의존|바꿔)|patch 이음새` 를 backend/app 과 앱 루트 `*.py` 에서 → 25줄(위 목록 포함). `checkpoint_manager` 사용처: worker.py:736-737, upload_routes.py:248·260·279·286
- 판정: 판단 필요 (8.6 단계 5 '하지 않은 것'의 "내부 이름·호출 순서에 묶인 테스트의 정리"가 다음 후보로 적혀 있다)

#### H1b-019
- 분류: 6 구조 문제 (비공개 메서드·속성을 직접 쓰는 테스트)
- 위치: test_video_workflow.py:113·217·222·230·358·378·380·392·393·400·410·432·440·446·481·594-595, test_compute_device.py:37-39·209·220·269·286·318·326·405·462·471, test_db_safety.py:82, test_file_contracts.py:46-47, test_history.py:157-163
- 현재: `Worker._process_job`(3개 파일 11곳)·`_dispatch`·`_resume_idle_work`·`_recover_operation`·`_recover_safely`·`_drop_speech_model`, `compute_device._state`, `HarrierEmbedding._move_to_gpu`, `LlamaTextModel._generate_once`·`_record_memory`, `Analyses._validated_source`, `Store._result`, `BatchDownloads.__new__`(`__init__` 건너뛰기)와 `tasks[...]` 의 `_leases` 키를 테스트가 직접 부르거나 바꾼다.
- 고칠 방법: 이 이름들은 리팩토링에서 이름·시그니처를 그대로 두거나, 바꿀 때 테스트를 같은 커밋에서 고친다. `compute_device._state` 직접 쓰기(`force()`)는 `compute_device` 에 테스트용 공개 함수가 없어서이므로, 손댈 때 공개 함수 하나로 바꿀 수 있다.
- 위험도: 중간
- 동작 변경 가능성: 없음
- 확인: `\._[a-z_]+\(|\._state|__new__|_leases` 를 읽은 33개 파일에서 → 위 위치
- 판정: 판단 필요 (H1b-018 과 같은 근거. 리팩토링 위험 정보)

#### H1b-021
- 분류: 6 구조 문제 (파일 이름과 다른 모듈을 검사하는 테스트)
- 위치: test_waveforms.py:362-368(CSP nonce)·370-410(자막 내려받기·MP4 렌더), test_prepare_ffmpeg.py:158-187 `RenderFontTests`(`worker.render_environment`·`Settings.ffmpeg_fonts`), test_media_probe.py:227-237(폴더 업로드 상대 경로)·255-265(시작 API `output_stage`), test_file_contracts.py:54-121(업로드)와 124-133(일괄 ZIP 계획)이 한 파일, test_launcher_ports.py:43-53(로그 회전)
- 현재: 검사 내용은 고유하지만 파일 이름으로는 찾기 어렵다.
- 고칠 방법: 옮길 곳 후보만 적는다. nonce → test_security_guard.py, 내려받기·렌더 → 렌더 검사 파일, `RenderFontTests` → Worker 렌더 검사 쪽, `output_stage` → test_video_workflow.py 또는 묶음 시작 검사.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 해당 줄을 읽어 확인
- 판정: 판단 필요 (파일 이동은 8.5 '하지 않은 것')

#### H1b-022
- 분류: 6 구조 문제 (소스 텍스트를 읽어 문자열을 검사하는 테스트)
- 위치: test_media_probe.py:174-180, test_prepare_ffmpeg.py:152-155, test_prepare_gpu.py:74·112·115-119·154-157, test_python_runtime.py:14-33, test_turbo_only.py:39, test_waveforms.py:365
- 현재: 파일을 문자열로 읽어 검사한다.
  - `frontend/index.html`: 정규식 `id="files-input" type="file" accept="([^"]+)"`(속성 순서까지 고정, index.html:98), 응답 HTML 의 `id="models"`(index.html:102), `name="wave-style-nonce" content="..."`(index.html:8)
  - `start_windows.bat`·`start_linux.sh`: `prepare_ffmpeg.py --check` 가 마지막 `run_windows.py` 보다 앞, `prepare_gpu.py --check` 포함
  - `setup_windows.bat`: `python-runtime.txt`, `"tools\python\python.exe" -m venv .venv` 포함. `setup_windows.bat`·`start_windows.bat` 에 `CONDA_PREFIX` 없음
  - `start_linux.sh`: `python-runtime.txt`, `tools/python/bin/python3.12 -m venv .venv` 포함
  - `run_windows.py`: 소스에 `compute_device.detect()` 문자열 포함(지금은 671줄 print 안)
  - `requirements-windows.txt`: `torch==` 로 시작하는 줄. `python-runtime.txt`: 줄 형식(플랫폼·파일이름·SHA·주소)
  - test_prepare_gpu.py:74·112 는 `torch==2.8.0+cu128`·`torch==2.8.0` 을 글자로 박아 두었다(115-119줄은 requirements 에서 읽는다)
- 고칠 방법: 설치 스크립트 줄을 고칠 때 위 문자열을 그대로 두거나 테스트를 함께 고친다. test_prepare_gpu.py:74·112 는 `prepare_gpu.CUDA_TORCH` 와 `prepare_gpu.CPU_TORCH` 로 바꾸면 torch 를 올릴 때 고칠 곳이 준다(이 한 가지는 바로 고칠 수 있다).
- 위험도: 중간 (bat·sh·html 서식만 바꿔도 실패한다)
- 동작 변경 가능성: 없음
- 확인: 위 문자열을 start_windows.bat·setup_windows.bat·start_linux.sh·run_windows.py·index.html 에서 검색 → 모두 현재 존재(start_windows.bat:55·62·69, setup_windows.bat:30, start_linux.sh:73·101·107·122, run_windows.py:671)
- 판정: 판단 필요 (배포 계약을 일부러 고정한 검사다. test_prepare_gpu.py:74·112 만 고칠 목록)


### 묶음 H2a: Python 테스트: 화이트박스(업로드·텍스트·사전)

#### H2a-010
- 분류: 2 중복 코드 (파일 사이: 앱 띄우기 준비)
- 위치:
  - bangul-subtitle-windows/tests/test_whitebox_batch_upload.py:560-578 (`AppCase.setUp`), 580-603 (`batch`)
  - bangul-subtitle-windows/tests/test_whitebox_dictionary.py:457-468 (`AppTestCase.setUp`), 470-480 (`completed`)
- 현재: "임시 폴더 → `Settings(root=...)` → `TestClient(create_app(..., model_factory=lambda _: None))` → `__enter__` + `addCleanup(__exit__)` → `app.state.store` → `/api/config` 토큰으로 헤더" 6줄이 두 파일에 같고, 묶음 밖 13개 파일에도 같은 줄이 있다. 완료된 영상을 등록하는 `batch()`/`completed()`도 파일마다 따로 있다.
- 고칠 방법: 공용 기반 클래스 하나(예: `tests/support/app_case.py`의 `AppCase`: temp root·settings·client·store·headers, `create_app` 추가 인자는 클래스 속성으로)를 두고 각 파일은 상속만 한다. `tests/support/__init__.py`는 이미 있는 빈 패키지다(Python 에서 import 하는 곳 0건). `batch()`/`completed()`는 인자 모양이 파일마다 달라 합치지 않는다.
- 위험도: 중간(15개 파일, 여러 묶음에 걸친다)
- 동작 변경 가능성: 없음
- 확인: `client\.__enter__\(\)` 를 tests 에서 검색 → 15개 파일(test_analysis:79, test_checkpoint_routes:33, test_file_contracts:61, test_history:34, test_media_probe:93, test_questions:371, test_server_shutdown:37, test_summary:197, test_stale_server:45, test_whitebox_batch_upload:572, test_whitebox_core_main:42, test_whitebox_dictionary:465, test_whitebox_core_analysis2:215, test_whitebox_core_summary:82). `from support|import support` 를 tests/*.py 에서 검색 → 0건.
- 판정: 판단 필요(다른 묶음 H1a·H1b·H2b 파일과 함께 정해야 한다. ENGINEERING 8.5 "하지 않은 것: unittest 파일 병합·이동", 8.6 단계 5 "하지 않은 것: …중복 테스트 통합"이 다음 구조 작업 후보로 남겨 둔 범위다)

#### H2a-015
- 분류: 5 읽기 어려운 코드 (4.3 기준: 영어 주석·축약 이름)
- 위치: 세 파일 전반. 예) batch_upload 158, 370, 707, 777, 838, 851, 968, 1024-1029, 1056, 1091, 1122, 1350, 1417, 1431, 1538, 1549, 1574; text 28-31, 121-122, 133, 204, 248-249, 282, 438, 448-449, 519, 550, 558, 756, 845-869, 1002-1052; dictionary 67, 74, 100-101, 147, 167, 172, 251-252, 269-270, 310, 380, 384, 419-421, 433, 440, 524, 528, 531, 540, 562-577, 580-581, 595-598, 605-606, 650
- 현재: 주석·docstring 대부분이 영어다(같은 파일의 나중에 더한 검사는 한글). 이름도 `bid`·`jid`·`rid`·`sid`·`bd`·`td`·`rf`·`ad`·`ss`·`ws`·`kw`·`tok`·`src`·`b`·`q`·`m`·`w`·`t` 같은 축약이 많다. ENGINEERING 4.3 은 "주석·docstring 은 한글", "축약 이름 대신 의미 있는 이름"이다.
- 고칠 방법: 이 파일들을 고칠 때 손대는 메서드의 주석을 한글로 옮기고, 모듈 별칭(`bd`·`td`·`rf`·`ad`·`ss`)은 모듈 이름 그대로 쓴다(H2a-014 와 함께). `bid`·`jid`·`rid`는 tests 전체의 관례라 이 묶음만 바꾸지 않는다.
- 위험도: 낮음(주석), 중간(이름을 전부 바꿀 때: 변경 줄이 수백 줄)
- 동작 변경 가능성: 없음
- 확인: 4.3 문구는 docs/ENGINEERING.md:199-205. "새로 쓰거나 고치는 코드"에 적용되는 기준이라 기존 영어 주석은 위반이 아니라 미적용 상태다.
- 판정: 판단 필요(4.3 은 새로 쓰거나 고치는 코드 기준이다. 3,500줄의 주석·이름을 한 번에 옮길지, 손대는 메서드만 옮길지는 범위 결정이 필요)

#### H2a-016
- 분류: 2 중복 코드 (다른 테스트 파일과 같은 검사)
- 위치: bangul-subtitle-windows/tests/test_whitebox_text.py:391-397 (`SegmentationTests.test_segment_subtitles_dispatch`)
- 현재: `segment_subtitles`가 mode 에 따라 `adaptive_regroup`·`readable_regroup`·시간 분할로 넘기는지 본다. assert 3개를 대조하면 모두 다른 곳이 더 엄격하게 검사한다:
  - adaptive·auto 위임과 반환값 전달(394-397) → `tests/test_basis_segmentation.py:14-30` `test_each_independent_dispatch_path`(반환값 + 넘긴 인자까지 `assert_called_once_with`)
  - 시간 분할의 `(…, 'estimated', None)`(393) → 같은 basis 검사의 time 분기(세 번째 값 None) + 같은 파일 437줄 `regroup(segments[1:2], 5)[1] == 'estimated'`
- 고칠 방법: 메서드 삭제(7줄). 위 두 곳이 같은 분기·같은 반환 계약을 검사하므로 검사하는 동작이 줄지 않는다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(unittest 개수 1 감소)
- 확인: `segment_subtitles` 를 tests 에서 검색하고 `test_basis_segmentation.py` 전체(40줄)를 읽어 assert 단위로 대조했다.
- 판정: 판단 필요(ENGINEERING 8.5 5단계가 `test_basis_*` 5파일을 이미 assert 단위로 대조하고 이 쌍은 남겼다. 다시 지울지 결정 필요)

#### H2a-018
- 분류: 6 구조 문제 (한 파일이 너무 많은 영역을 검사)
- 위치: bangul-subtitle-windows/tests/test_whitebox_batch_upload.py:1-1687
- 현재: 1,687줄 한 파일이 서로 다른 제품 모듈 9개(download_names, batch_export_plan, file_safety, upload_storage, upload_transfer, upload_guard, batch_routes·batch_download·batch_download_routes, reset_jobs, upload_routes)를 검사한다. 앱을 띄우지 않는 순수 함수 검사(85-556줄)와 앱 fixture 검사(560줄 이후)가 섞여 있다.
- 고칠 방법: 응집 단위 4개로 나눈다(메서드·assert 는 옮기기만 한다).
  1. 이름·계획(순수 함수): `DownloadNameTests`·`ArchiveNameTests`·`BuildPlanTests` (85-228, 약 145줄)
  2. 업로드·파일 안전: `FileSafetyTests`·`UploadNameTests`·`UploadStorageTests`·`UploadBudgetTests`·`UploadGuardTests` (231-556) + `UploadRouteTests` (1645-1683), 약 370줄
  3. 일괄 다운로드: `BatchRouteTests`(SSE)·`BatchDownloadTests`·`Mp4DownloadTests`·`AnalysisDownloadTests`·`DownloadRouteTests` (631-1272, 약 640줄)
  4. 작업 초기화: `ResetTests`·`ResetWithDerivedDataTests` (1275-1642, 약 370줄)
  공용: `AppCase`(560-628)와 `endpoint`·`FakeRequest`·`collect`·`no_sleep`·`junction`(49-81)은 3·4 가 함께 쓰므로 한 곳(H2a-010 의 공용 모듈)에 둔다.
- 위험도: 중간(파일 이름이 문서에 묶여 있다)
- 동작 변경 가능성: 없음
- 확인: `test_whitebox_batch_upload` 를 저장소 전체에서 검색 → 파일 이름을 가리키는 곳: docs/ENGINEERING.md:792, 812, 865, 934, 950, 954, docs/SECURITY_INTEGRITY.md:34, docs/WHITE_BOX_TEST_PLAN.md:30, backend/app/download_names.py:17(주석). `*.bat`·`*.sh`·`*.cjs`·`*.json` 에는 0건(테스트는 이름 패턴으로 찾는다). 나누면 이 문서·주석을 같은 커밋에서 고쳐야 한다.
- 판정: 판단 필요(ENGINEERING 8.5 "하지 않은 것: unittest 파일 병합·이동(5단계 사유)". 당시 사유는 "중복이 적어 옮길 필요가 없다"였고 가독성 목적의 분할은 따로 결정된 적이 없다)

#### H2a-019
- 분류: 6 구조 문제 (한 파일이 너무 많은 영역을 검사)
- 위치: bangul-subtitle-windows/tests/test_whitebox_text.py:1-1140
- 현재: 진단 로그, 요약 문맥, 자막 내보내기, 생성 결과 검증, 시간 분할, 자막 편집, 문장 단위, 가독 재배치(adaptive·reflow·미리보기)를 한 파일이 검사한다. 재배치 쪽(612-1136, 약 525줄)이 절반이고 `FakeKiwi`(27-66)는 그쪽만 쓴다.
- 고칠 방법: 둘로 나눈다. (가) 지금 파일에 진단·요약 문맥·내보내기·결과 검증·시간 분할·자막 편집·문장 단위(94-606, 약 610줄), (나) 새 파일에 `FakeKiwi`·`cue`·`src`와 `AdaptiveContractTests`·`ReflowHelperTests`·`ReflowPartitionTests`·`ReadableRegroupTests`·`ReflowPreviewTests`(612-1136). 주의: 148줄 `assertRegex(text, r'^KeyError at test_whitebox_text\.py:\d+ test_describe')`가 **자기 파일 이름과 메서드 이름**에 묶여 있으므로 `DiagnosticsTests`는 지금 파일에 남기거나 정규식을 `__file__` 기준으로 바꾼다.
- 위험도: 중간
- 동작 변경 가능성: 없음
- 확인: `test_whitebox_text` 를 저장소에서 검색 → docs/WHITE_BOX_TEST_PLAN.md:31, 자기 자신 148줄. ENGINEERING 8.5 5단계가 `test_readable_cues` 중복 3건의 대조 대상으로 이 파일을 적어 두었다(ENGINEERING.md:1026).
- 판정: 판단 필요(H2a-018 과 같은 사유)

#### H2a-020
- 분류: 6 구조 문제 (내부 이름·비공개 속성에 묶인 검사)
- 위치: 세 파일 전반(이름 목록은 아래 "묶음 경계를 넘는 메모")
- 현재: 공개 동작이 아니라 구현 세부를 직접 부르거나 바꿔치기한다. 대표:
  - batch_upload: `BatchDownloads`의 비공개 메서드 9개를 직접 호출·patch(735, 774, 776, 799-805, 823-829, 841, 905-923, 941-944, 963-980, 1070-1076, 1129, 1182-1184), 작업 dict 의 `_leases`·`_folder`·`_cancel`·`expires`를 직접 고침(713, 771, 844-845, 872, 881, 885, 888, 951-952, 972, 979, 1179-1180, 1492-1502)
  - text: `_atoms`·`_cue`·`_boundaries`·`_partition`·`_hard_boundary`·`_speaker_boundary`·`_countdown_indices`·`_language`·`_dialogue_marker`를 직접 호출(400, 666-676, 698-778, 781-817, 822-874, 1053-1057), 경계 비용 숫자(-8.0, -2.0+4-.5, 4.0, 0.0, -6.0, -5.0)를 그대로 단언(798-817)
  - dictionary: 제품 모듈이 import 한 표준 라이브러리 이름을 patch(`td.csv.DictReader` 66, `td.uuid.uuid4` 284, `td.tempfile.NamedTemporaryFile` 292, `td.os.replace` 300·306), `review.cache`·`review.lock` 직접 조작(342, 346, 379-390, 621)
- 고칠 방법: 리팩토링에서 이 이름들을 바꾸면 제품이 멀쩡해도 테스트가 깨진다. 선택지: (a) 제품 이름을 건드리지 않는 범위에서만 리팩토링하고 목록을 "바꾸면 안 되는 이름"으로 쓴다(가장 싸다), (b) 이름을 바꾸는 커밋에서 테스트의 patch 대상도 함께 바꾼다, (c) 공개 경로(`readable_regroup`·HTTP 경로·`status()`)로 다시 쓴다. (c)는 실패 경로 주입(디스크 부족, 중간 취소)을 잃을 수 있어 전부는 불가능하다.
- 위험도: 중간
- 동작 변경 가능성: 없음(테스트만)
- 확인: 아래 메모의 이름마다 해당 줄을 읽어 적었다. 저 비공개 이름들이 제품 안에서 실제 쓰이는지는 이 묶음 범위 밖(B2)이라 확인하지 않았다.
- 판정: 판단 필요(ENGINEERING 8.6 단계 5 "하지 않은 것: 내부 이름·호출 순서에 묶인 테스트의 정리"가 다음 구조 작업 후보로 남겨 둔 항목)

#### H2a-021
- 분류: 5 읽기 어려운 코드 (한 메서드에 여러 상황, 문자열로 고르는 가짜 동작)
- 위치:
  - bangul-subtitle-windows/tests/test_whitebox_batch_upload.py:704-728, 786-818, 820-861, 894-924, 926-956, 1035-1065, 1374-1397, 1413-1447, 1449-1484, 1486-1511, 1557-1588, 1597-1626
  - bangul-subtitle-windows/tests/test_whitebox_batch_upload.py:984-1013 (`Mp4DownloadTests.setUp`의 `submit`)
  - bangul-subtitle-windows/tests/test_whitebox_text.py:795-817
- 현재: 25~42줄짜리 메서드 하나가 독립된 상황 4~8개를 차례로 검사한다(예: `test_cancel_paths` 42줄 = 준비 중 취소·대기 중 취소·준비 완료 취소 두 가지, `test_upload_ownership_rules` 35줄 = 8가지). 앞 상황이 실패하면 뒤는 실행되지 않고, 상태를 되돌리는 줄(`self.settings.batch_max_bytes = 1 << 40` 등)이 사이사이 끼어 있다. `submit`은 `self.behaviour` 문자열을 6단 `if/elif`로 가르는데, 검사가 쓰는 `'pending'`(1100, 1114)·`'missing'`(1046)은 어느 가지에도 없어 "폴더만 만들고 아무것도 안 함"이 암묵적 기본값이다.
- 고칠 방법: 상황 사이에 상태를 공유하지 않는 메서드(`test_cancel_paths`, `test_size_and_space_limits`, `test_upload_ownership_rules`, `test_render_failures`)는 주석 경계대로 메서드를 나눈다. `submit`은 `{'complete': ..., 'failed': ...}` 표와 명시적 `'pending'` 항목으로 바꾼다.
- 위험도: 낮음
- 동작 변경 가능성: 없음. 단, `AppCase.setUp`이 검사마다 앱(TestClient + Worker·ZIP 스레드)을 새로 띄우므로 메서드를 나눈 만큼 실행 시간이 늘어난다(측정하지 않았다).
- 확인: 줄 범위는 직접 읽은 것이다. `'pending'|'missing'` 을 984-1013 에서 대조 → 해당 가지 없음.
- 판정: 판단 필요(실행 시간과 맞바꾸는 일이라 측정 후 결정. `submit` 표 정리만은 고칠 목록으로 봐도 된다)


### 묶음 H2b: Python 테스트: 화이트박스 core, 합성 서버·측정 스크립트

#### H2b-005
- 분류: 4 문제를 일으킬 수 있는 코드
- 위치: run_review_browser.py:72, run_analysis_browser.py:94, run_waveform_browser.py:74 (`runner.run()`), 관련 support/server.cjs:64-75
- 현재: 합성 서버는 누가 `should_exit` 를 세우거나 프로세스를 죽일 때까지 끝나지 않는다. 부모가 사라졌는지 보는 장치와 유휴 종료가 없다. 정상 경로에서는 spec 의 `finally`/`afterAll` 이 `stopServer` 를 불러 죽인다. 남는 경로: Playwright(node) 프로세스가 `finally` 에 닿기 전에 강제로 끝나면(터미널 닫기, 작업 관리자 종료, 두 번째 Ctrl+C) `python run_*_browser.py --serve` 가 포트와 검사 폴더의 `instance.lock` 을 잡은 채 남는다. 실제로 남은 프로세스를 관측한 것은 아니고 코드로 본 경로다.
- 고칠 방법: 고친다면 공용 `serve_app`(H2b-001)에 부모 PID 를 받아 주기적으로 확인하는 스레드나 최대 수명을 넣고 `server.cjs` 가 PID 를 넘기게 한다. 검사 서버에 기능을 더하는 일이므로 필요 여부부터 정해야 한다.
- 위험도: 중간
- 동작 변경 가능성: 없음(검사 서버만)
- 확인: `stopServer|proc\.kill` 을 `tests/*.cjs` 에서 검색 → spec 마다 정리 호출이 있다(정상 경로는 막혀 있다). 서버 스크립트 6개에서 종료 조건을 검색 → `runner.should_exit`(QA 라우트) 외에 없음.
- 판정: 판단 필요(사유: 강제 종료 때만 생기고 실제 발생을 확인하지 못했다. 고치려면 새 장치가 필요하고 묶음 I2 의 server.cjs 와 함께 바꿔야 한다)

#### H2b-007
- 분류: 1 안 쓰는 코드 (수동 스크립트의 호출자 조사)
- 위치: run_analysis_quality.py, run_analysis_smoke.py, run_summary_cpu.py, run_summary_quality.py, run_pipeline_timing.py, run_gpu_check.py (파일 전체)
- 현재: 여섯 개 모두 자동 검사가 실행하지 않는 수동 도구다. "아무도 부르지 않고 문서에도 없는" 파일은 없다.
  - run_analysis_quality: `test_analysis_model.py:39` 가 `EvaluationManifest·evaluate·load_manifest·own_workspace` 를 import 해 검사한다. 지울 수 없다.
  - run_analysis_smoke: 코드 참조 0건. 문서 ENGINEERING.md:881, tests/README.md:21.
  - run_summary_quality: 코드 참조 0건(H2b-006). 문서 tests/README.md:21.
  - run_summary_cpu: 코드 참조 0건. ENGINEERING.md:592 는 이 스크립트처럼 구간 요약이 빈 합성 목차만 주면 모델이 "정보 부족"이라고 답한다고 적는다. 지금 요약 방식(목차 LABEL 결과가 입력)에서는 측정 도구로서 뜻이 줄었다.
  - run_pipeline_timing: 코드 참조 0건. 문서 SPEED_ROADMAP_20261103.md:91, SPEED_LLM_EXPERIMENTS_20261103.md:10, SPEED_LLM_RESULTS_20261104.md:9. tests/README.md:21 목록에는 없다.
  - run_gpu_check: 코드 참조는 compute_device.py:73 주석. 문서 README_DEPLOYMENT.md:56, ENGINEERING.md:395·697·988(GPU 실측의 확인 방법). tests/README.md:21 목록에는 없다.
- 고칠 방법: 삭제하지 않는다. 정할 것은 run_summary_cpu 를 계속 둘지 하나다. tests/README.md:21 에 run_pipeline_timing·run_gpu_check 를 더하는 것은 문서 수정이다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 파일 이름 12개를 저장소 전체(reference_project·node_modules·.git·refactor 제외)에서 검색 → 위 참조. `scripts/test.ps1`·`scripts/test.sh`·`.github/workflows/test.yml` 은 ruff 대상 `tests` 로만 닿고 스크립트를 실행하지 않는다. 제품 이름(`model.identity`, `SAMPLING`, `_Caller.ask`, `PLAN_PROMPT`, `LABEL_PROMPT`, `compute_device.gpu_info/state/reset/detect`, `Worker.model_device`, `_drop_speech_model`)을 backend/app 에서 검색 → 모두 있다(이름 때문에 깨진 스크립트는 없다. 실행으로 확인한 것은 아니다).
- 판정: 판단 필요(사유: ENGINEERING 8.5 999-1000줄의 사용자 결정 "모델 품질 측정용 `run_*_quality`·`run_summary_cpu`·`run_analysis_smoke` 는 유지")

#### H2b-009
- 분류: 2 중복 코드
- 위치: run_summary_cpu.py:41-42, 99-108, 113-150 ↔ run_summary_quality.py:47-48, 136-145, 147-180
- 현재: 두 측정 스크립트가 같은 실행 틀을 복사해 들고 있다. `CASE_SECONDS = 600`·`DELTA_METRICS` 상수(글자까지 같다), `model.generate` 를 감싸 출력을 모으는 `observe`, 사례마다 "지표 사본 → 마감 설정 → `check` → `generate` → 지표 증가분 dict → `model_outputs` → 보고서 다시 쓰기 → 한 줄 출력", `finally: model.close()`, 종료 코드 계산. 다른 것은 사례 데이터, `chapters=` 를 넘기는지, noisy 사례의 '예상된 거부' 처리뿐이다.
- 고칠 방법: 한쪽에 `run_cases(model, cases, output, call)` 을 두고 다른 쪽이 import 하면 약 35줄이 준다. H2b-007 에서 run_summary_cpu 를 없애기로 하면 이 중복도 함께 사라진다.
- 위험도: 중간 (자동 검사가 없다. 확인하려면 실제 Qwen 가중치로 한 번 돌려야 한다)
- 동작 변경 가능성: 없음(보고서 키를 그대로 두는 경우)
- 확인: 두 파일을 줄 단위로 대조했다. 두 스크립트를 import 하는 코드는 0건.
- 판정: 판단 필요(사유: 8.5 의 유지 결정 대상이고 테스트가 없다. H2b-007 의 결정에 달려 있다)

#### H2b-012
- 분류: 4 문제를 일으킬 수 있는 코드 (정리하지 않는 임시 폴더)
- 위치: run_pipeline_timing.py:194-196, 251
- 현재: 실행할 때마다 `tempfile.mkdtemp(prefix='bangul-timing-')` 폴더에 운영 DB 전체 사본(사용자 자막 포함)을 만들고 지우지 않는다. 경로는 보고서의 `temp` 키에 남긴다. 측정을 되풀이하면 `%TEMP%` 에 DB 사본이 쌓인다.
- 고칠 방법: `with tempfile.TemporaryDirectory(prefix='bangul-timing-') as temp:` 로 감싸 끝날 때 지운다. 측정 뒤 사본을 들여다보려고 일부러 남긴 것이면 그대로 두고 머리말에 "사본은 직접 지운다"를 적는다.
- 위험도: 낮음
- 동작 변경 가능성: 있음(보고서의 `temp` 경로가 실행 뒤 없어진다)
- 확인: `tempfile\.mkdtemp|shutil\.rmtree|TemporaryDirectory` 를 `tests/run_*.py` 에서 검색 → run_pipeline_timing.py:194(mkdtemp, 정리 없음)와 run_analysis_smoke.py:80(TemporaryDirectory, 정리됨)뿐.
- 판정: 판단 필요(사유: 보고서에 경로를 적는 것으로 보아 사후 확인용으로 남겼을 수 있다. 의도를 적은 문서가 없다)

#### H2b-014
- 분류: 2 중복 코드 (복사된 준비 코드)
- 위치: test_whitebox_core_analysis2.py:209-233 ↔ test_whitebox_core_summary.py:75-103 / test_whitebox_core_main.py:99-151 / test_whitebox_core_store.py:21-46, test_whitebox_core_worker.py:25-47, test_whitebox_core_checkpoints.py:29-44, test_whitebox_core_main.py:65-79
- 현재:
  - `AnalysisServiceTests`(analysis2)와 `SummaryServiceBasisTests`(summary)의 `setUp`·`make(jid, complete=True)` 가 거의 같다(임시 폴더 → `TestClient(create_app(...))` → submit patch → 영상 등록 → start → complete → finish_batch. 다른 것은 자막 문구와 넘기는 factory).
  - core_main `CreateAppGuardTests` 의 다섯 테스트가 `with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {'SUBTITLE_TERM_DICTIONARY': ...})` 와 `Settings(root=Path(temp))`, `TestClient(create_app(settings, model_factory=lambda _: None))` 를 각자 되풀이한다(101-103, 108-111, 117-120, 125-131, 140-144줄).
  - "임시 폴더 + 가짜 원본 + `store.register([dict(id, name, relative_path, path, digest, duration)])` + `start`(+ `claim_job`·`complete`·`finish_batch`)" 준비가 `StoreBase`·`WorkerFixture`·`StoreFixture`·`ApiBase` 에 따로 있다. 같은 모양의 `register([dict(` 는 tests 전체 35개 파일에 45번 나온다.
- 고칠 방법: (가) 이 묶음 안에서 바로 되는 것: `CreateAppGuardTests` 에 `setUp` 을 만들어 임시 폴더·환경 변수·settings 를 한 번만 준비한다(약 12줄 감소). (나) 파일을 넘는 것: `tests/support/` 에 `register_video(store, path, job_id, duration=10)`·`complete_video(store, batch_id, job_id, segments)` 같은 작은 함수를 두고 fixture 들이 부른다.
- 위험도: 낮음((가)) / 중간((나): 여러 파일)
- 동작 변경 가능성: 없음
- 확인: `def (make|job|completed|batch|claimed)\(self` 와 `\.register\(\[dict\(` 를 `tests/*.py` 에서 검색.
- 판정: (가)는 고칠 목록. (나)는 판단 필요(사유: ENGINEERING 8.5 1026·1044줄 "unittest 파일 병합·이동은 하지 않았다", 8.6 1104줄이 중복 테스트 통합을 다음 구조 작업 후보로 남겼다)

#### H2b-016
- 분류: 2 중복 코드 (같은 대상을 두 층에서 검사 / 복사된 대역)
- 위치: test_whitebox_core_checkpoints.py:196-298, 355-374 ↔ test_checkpoint_transcribe_paths.py:25-57, 114-119, 133-145, 221-231 / test_clip_retry.py:29-57. 겹치는 단언: test_whitebox_core_store.py:572-590, 312-314 ↔ test_checkpoint_routes.py:240-267
- 현재:
  - `CheckpointTranscribeTests` 여섯 개 중 세 개가 `test_checkpoint_transcribe_paths.py` 와 같은 조건을 본다: `test_invalid_audio_shape_or_cursor`(285-288) ↔ 저쪽 133-145(float64 포함 네 가지), `test_cursor_at_end_skips_decoding`(290-294) ↔ 114-119, `test_unsafe_window_boundary_is_not_persisted`(274-283) ↔ 221-231(같은 두 사례, 같은 '디코딩 창 경계' 문구). 다른 점은 층이다. 이쪽은 실제 SQLite 와 실제 `open`·`prepare`·`write` 를 거치고(저장된 cursor 가 0 인지 DB 로 확인), 저쪽은 Store 가 MagicMock 이고 open·prepare·write 를 patch 한다.
  - 대역이 복사돼 있다: `segment()`·`FakeWhisper`(200-222) ≈ 저쪽 `segment()`·`Decoder`·`ClosingIterator`(25-57), `ClipStore`·`ClipWorker`(355-374) ≈ test_clip_retry.py `FakeStore`·`FakeWorker`(29-57, 이쪽은 `fail_submit` 만 더 있다).
  - `RecoverTests.test_restart_recovery_state_machine` 의 영상·묶음 상태 단언은 test_checkpoint_routes.py:249-267 과 겹치지만 렌더가 failed 로 바뀌는 단언(590줄)은 이쪽에만 있다. `test_retry_guards` 312-314줄(보존된 원본이 있으면 409)은 test_checkpoint_routes.py:240-247 과 겹친다.
- 고칠 방법: 층이 다른 세 테스트는 지우지 않는다. 대역은 `from test_checkpoint_transcribe_paths import segment, Decoder` 식으로 하나를 쓰면 약 35줄이 주는데(이 저장소는 이미 `from test_analysis_topics import source` 같은 테스트 간 import 를 쓴다), 두 파일의 `segment` 기본값(text·tokens)이 달라 호출부를 함께 고쳐야 한다.
- 위험도: 낮음(대역 공유) / 중간(테스트 삭제)
- 동작 변경 가능성: 없음
- 확인: test_checkpoint_transcribe_paths.py(320줄)·test_clip_retry.py(203줄) 전체를 읽고 메서드 단위로 대조. ClipRetry·DecodeClip 테스트는 조건이 서로 달라(단계 model_loading 대 audio_decode, 취소 대 revision 변경, 가짜 프레임 대 실제 WAV) 중복이 아니다. `test_validate_raw_rejects_overlap`(296-298, 시작 시각이 거꾸로)도 저쪽 309-316(겹침)과 사례가 다르다.
- 판정: 판단 필요(사유: ENGINEERING 8.5 1028줄 "겹치는 단언은 각각 다른 서버·실제 저장 경로를 거치는 종단 검사라 지우지 않았다"와 같은 종류다. 1026줄은 `test_windows_persist_prompt_and_boundaries` 를 지운 중복의 기준 검사로 삼았다)

#### H2b-017
- 분류: 4 문제를 일으킬 수 있는 코드 (전역 함수 patch)
- 위치: test_whitebox_core_checkpoints.py:290-294
- 현재: `test_cursor_at_end_skips_decoding` 이 빈 음성을 만들려고 `patch('numpy.concatenate', return_value=self.audio)` 로 NumPy 전역 함수를 바꾼다. with 블록 동안 프로세스의 모든 `numpy.concatenate` 호출(제품 코드의 다른 사용처, NumPy 내부)이 길이 0 배열을 받는다. 지금 통과한다면 그 경로에 다른 호출이 없기 때문이고, `Checkpoints.prepare` 가 concatenate 를 한 번 더 쓰게 되면 원인을 찾기 어려운 실패가 난다.
- 고칠 방법: 같은 조건(커서가 음성 끝)을 전역 patch 없이 만든다. 예: `run_transcribe` 가 patch 하는 `faster_whisper.vad.collect_chunks` 의 반환값을 빈 배열로 준다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: `numpy\.concatenate` patch 를 tests 에서 검색 → 이 한 곳. `backend/app/checkpoints.py` 는 이 묶음 대상이 아니어서 concatenate 사용처 수는 세지 않았다.
- 판정: 판단 필요(사유: 지금 일어나는 실패 경로는 대지 못했다. 깨지기 쉬운 준비 방식이라는 지적이다)

#### H2b-018
- 분류: 6 구조 문제 (테스트끼리, 테스트와 서버 스크립트 사이의 의존)
- 위치: test_whitebox_core_analysis.py:37-40, 22, 31 / test_whitebox_core_analysis2.py:30-31 / test_whitebox_core_summary.py:21-22 / run_analysis_browser.py:23-24, 38 / run_waveform_browser.py:22 / run_summary_cpu.py:39 / run_summary_quality.py:45 / test_whitebox_core_config.py:38-325, test_whitebox_core_main.py:1
- 현재:
  - 공용 대역과 fixture 가 `test_*.py` 안에 살고 다른 테스트·서버 스크립트가 그것을 import 한다: `test_analysis.Model`, `test_analysis_topics.Model/Embedding/source`, `test_summary.Model/PipelineModel`, `test_media_probe.media_bytes`. `CompatTests.setUpClass` 는 `ProjectionTests().fixture(...)` 처럼 다른 파일의 TestCase 를 인스턴스로 만들어 메서드를 빌려 쓰고, 모듈 위에서 import 하면 unittest 가 그 TestCase 를 이 파일에서도 한 번 더 수집하므로 함수 안에서 import 한다(39줄).
  - 파일 이름과 내용이 어긋난다: `core_config` 에 config·recognition_model·errors·history·media_probe, `core_checkpoints` 에 checkpoints·clip_retry, `core_main` 에 main·upload·video·batch 라우트·instance_lock, `core_analysis` 에 compat·embedding·llama 모델. history 는 `test_history.py` 와 core_config 에, clip_retry 는 `test_clip_retry.py` 와 core_checkpoints 에 나뉘어 있다. 클래스 이름도 겹친다: `MediaProbeBasisTests`(core_config ↔ test_basis_media_probe.py), `UploadRouteTests`·`BatchRouteTests`(core_main ↔ test_whitebox_batch_upload.py), `ShutdownTests`(core_main ↔ test_server_shutdown.py).
- 고칠 방법: 공용 대역·fixture(`Model`·`PipelineModel`·`Embedding`·`source`·`media_bytes`·`ProjectionTests.fixture`)를 테스트가 아닌 모듈(`summary_fixtures.py` 옆이나 `tests/support/`)로 옮기고 원래 파일은 거기서 import 한다. 파일 재배치는 모듈별로 클래스를 옮기는 일이다.
- 위험도: 중간 (여러 묶음의 파일. "다른 파일이 import 하는 이름이라 바꾸면 안 된다"는 머리말이 여러 곳에 있다)
- 동작 변경 가능성: 없음
- 확인: `from test_|import test_` 를 이 묶음 22개 파일에서 확인 → 위 위치. `class (MediaProbeBasisTests|UploadRouteTests|BatchRouteTests|ShutdownTests)` 는 tests 의 `def test_|^class` 목록에서 확인.
- 판정: 판단 필요(사유: ENGINEERING 8.5 1044줄 "unittest 파일 병합·이동(5단계 사유)"은 하지 않기로 했고, 8.6 1104줄이 다음 구조 작업 후보로 남겼다)

#### H2b-020
- 분류: 4 문제를 일으킬 수 있는 코드 (결과를 고정하지 않는 단언)
- 위치: test_whitebox_core_main.py:194, 299-301, 398-401
- 현재: 상태 코드를 여러 값 중 하나로만 확인한다. 194줄 `status_code in (200, 404)` 는 favicon 이 있든 없든 통과하고, 299-301줄은 reset-plan `(200, 409)`·reset `(409, 400)`, 398-401줄은 사전 후보·등록 `(200, 409, 503)` 이다. 500 이 아닌지만 보는 셈이라, 리팩토링으로 409 가 200 으로 바뀌어도 잡지 못한다.
- 고칠 방법: 한 번 실행해 실제 값을 확인한 뒤 그 값 하나로 고정한다. 환경에 따라 달라지는 것(favicon 파일 유무, 사전 서비스 준비 여부)은 조건을 테스트에서 만들어 고정한다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(검사가 엄격해진다)
- 확인: 해당 줄을 직접 읽음. 실제 응답 값은 실행하지 않아 모른다.
- 판정: 판단 필요(사유: 고정할 값을 정하려면 테스트를 실행해야 한다. 이 점검은 실행하지 않는다)

#### H2b-021
- 분류: 4 문제를 일으킬 수 있는 코드 (시점 의존 검사)
- 위치: test_whitebox_core_worker.py:123-144 (특히 129, 140-144줄)
- 현재: `test_live_preview_tail_is_sent_only_while_processing` 이 `time.sleep(.01)` 뒤 다시 시작한 실행의 `heard_epoch` 가 처음 값과 다른지 확인한다. `heard_epoch` 는 `worker.py:197, 205` 의 `time.time()` 이다. 앱의 Python 3.12 는 Windows 에서 `time.time()` 눈금이 최대 약 15.6ms 일 수 있어 10ms 대기만으로는 두 값이 다르다고 보장되지 않는다. 지금은 그 사이의 DB 읽기·쓰기 시간이 더해져 통과하는 것으로 보인다. 같은 문제를 `test_whitebox_core_store.py:217-219` 는 `queued_at` 을 직접 못 박아 피했다("같은 시각 해상도에 걸리지 않게").
- 고칠 방법: `time.sleep` 을 지우고 `patch.object(worker_module.time, 'time', side_effect=...)` 로 시각을 정해 주거나, 두 번째 `set_phase('a', 'model_loading')` 앞에서 `self.worker.activity['a']['heard_epoch']` 를 과거 값으로 바꿔 둔다.
- 위험도: 낮음
- 동작 변경 가능성: 없음(검사하는 동작은 그대로: 다시 시작하면 미리보기를 비우고 epoch 를 바꾼다)
- 확인: `heard_epoch` 를 worker.py 에서 검색 → 205줄 `heard_epoch=now`, 197줄 `now = time.time()`.
- 판정: 판단 필요(사유: 실패가 실제로 난 기록은 찾지 못했다. ENGINEERING 8.6 표와 8.2 의 간헐 실패 기록은 Playwright 것이다)


### 묶음 I1: Playwright: 화면 전체 화이트박스

#### I1-011
- 분류: 4 문제를 일으킬 수 있는 코드 (정리하지 않는 임시 폴더)
- 위치: bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:33-39, 48-51, 548-553
- 현재: 실행마다 `.state/whitebox-frontend/` 아래에 서버 폴더 6개(`review-`·`generation-`·`history-` × 2테마, 합성 영상·DB·server.log)와 `upload-` 폴더 2개(mp4 사본 2개씩)를 만들고 지우지 않는다. `afterAll`은 프로세스만 끝낸다. 실행할수록 쌓인다(ENGINEERING 1042 에서 이런 검사 산출물을 손으로 지워 약 1GB 를 비웠다).
- 고칠 방법: 후보 둘. (a) `afterAll`에서 `stopServer` 뒤 `fs.rmSync(dir, {recursive: true, force: true, maxRetries: 5})` — 실패 원인을 볼 server.log 가 사라지므로 실패가 없을 때만. (b) `support/server.cjs`에 공통 정리 함수를 두고 모든 spec 이 쓰게 한다(다른 spec 도 같은 모양: Grep `mkdtempSync` 16곳).
- 위험도: 낮음~중간 (Windows 에서 방금 죽인 프로세스가 파일을 잡고 있을 수 있음. 다른 세션이 같은 `.state` 아래에서 동시에 검사를 돌리는 일이 있어 폴더 통째 삭제는 안 됨)
- 동작 변경 가능성: 없음
- 확인: `.gitignore:3` `/bangul-subtitle-windows/.state/` → Git 에는 안 들어감. `stopServer`(server.cjs:64-75)는 폴더를 지우지 않음.
- 판정: 판단 필요 (ENGINEERING 1042 는 "검사 산출물 폴더는 다음 Playwright 실행 때 다시 생긴다"고만 적어 쌓이는 것을 문제로 다루지 않았다. server.log 보존과 동시 실행을 고려해 사용자·통합 담당이 정할 일. 모든 spec 공통 사안)

#### I1-015
- 분류: 5 읽기 어려운 코드 (단언 없이 지나가기만 하는 블록)
- 위치: bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs:1187-1195, 1809-1819, 2717-2725, 2728-2730, 2963-2982, 3822, 4423, 4459-4463, 4496, 4579, 4749-4793(4783 제외), 4850, 5060-5062, 5094-5097, 5234-5249
- 현재: `expect(await page.evaluate(async () => { …; return true; })).toBe(true)` 또는 단언 없는 호출이다. 파일 머리(3-5줄)가 밝힌 대로 V8 블록 커버리지에서 빠진 분기를 "지나가게" 하려는 것이고, 실제로 지키는 것은 "예외가 나지 않는다"(끝의 `expect(errors).toEqual([])`)뿐이다. 리팩토링 관점에서는 프런트 내부 함수 이름(`retryJob`, `restartGeneration`, `controlGeneration`, `pollRender`, `FileWaveforms.sync` 등)을 계약으로 묶으면서 동작은 거의 검증하지 않는다.
- 고칠 방법: 지우지 않는다. `return true`/`toBe(true)` 꾸밈을 없애고 `await page.evaluate(...)`만 두되, 블록 위 주석을 "분기 통과만 확인(예외 없음)"으로 통일해 의도를 드러낸다. 커버리지 수치(ENGINEERING 886: 함수 551 중 542 실행)를 다시 재지 않는 한 삭제 여부는 정하지 않는다.
- 위험도: 낮음
- 동작 변경 가능성: 없음
- 확인: 해당 줄을 읽음. 커버리지 목적은 파일 3-5줄과 ENGINEERING 886.
- 판정: 판단 필요 (커버리지 근거로 일부러 넣은 검사. 프런트 리팩토링에서 이 블록이 묶는 전역 이름을 유지할지, 이 블록을 고쳐 이름 변경을 허용할지는 통합 담당이 정할 일. ENGINEERING 1103·1104 "전역 이름이 Playwright 검사에 묶여 있다", "내부 이름·호출 순서에 묶인 테스트의 정리"가 미룬 범위와 같다)


### 묶음 I2: Playwright·Node: 나머지 spec과 단위 검사

#### I2-004
- 분류: 4 문제를 일으킬 수 있는 코드(고정 대기)
- 위치: theme.spec.cjs:228(`sleep(500)`), 250(`sleep(1100)`), 314(`sleep(200)` × 18), 413(`sleep(200)` × 14)
- 현재: 250줄은 주석대로 사전 검토의 650ms 지연이 끝나길 기다린 뒤 `beforeRequests` 를 찍고, 테마 전환 뒤 `/review` 등 요청이 0건인지 본다(259-260줄). 부하로 검토 요청이 1.1초보다 늦게 나가면 테마와 무관한 요청이 "전환이 보낸 요청"으로 잡혀 실패한다. 228줄(SSE 를 닫은 뒤 500ms), 314줄(화면 크기 변경 뒤), 413줄(편집·메뉴·대조·툴팁·알림 상태를 만든 뒤)은 무엇을 기다리는지 적혀 있지 않다.
- 고칠 방법: 250줄은 `fill()`(230줄) 전에 `page.waitForResponse(r => r.url().includes('/review'))` 를 걸어 두고 그 응답을 기다리는 방식이 맞지만, 이 시나리오에서 검토 요청이 실제로 나가는지는 실행해 봐야 안다(안 나가면 그 대기가 시간 초과된다). 나머지 세 곳은 기다리는 대상(크기 관찰자·알림 표시 등)을 확인한 뒤 조건 대기로 바꾸거나 이유를 주석으로 남긴다.
- 위험도: 중간
- 동작 변경 가능성: 없음
- 확인: 위 검색 결과와 같음. 대상 확인은 프런트 실행이 필요해 이번 읽기 전용 점검에서는 하지 못했다.
- 판정: 판단 필요(기다리는 대상을 실행으로 확인해야 한다. 실패가 관측된 기록은 없다)

#### I2-010
- 분류: 2 중복 코드
- 위치: 같은 화면 사실을 여러 spec 이 다시 단언한다.
  - 곁 패널을 여닫아도 자막 읽기 위치 유지: theme:346-368 ↔ web_design:265-288(둘 다 `run_analysis_browser.py`, 같은 `design` 프로젝트. theme 가 라이트·다크 모두 하므로 web_design 쪽은 부분집합)
  - 상단 문구 `'AI 기반 영상 분석 프로그램 | 디지털러닝센터 제작'` + `.brand-credit` 없음 + 64px 안: editor-density:117-122, row-layout:143-147, light-sidebar:215-222, theme-polish:216-220, whitebox-status:51
  - 모델 선택 방향키: light-sidebar:174-176 ↔ web_design:323-327 / 업로드 메뉴 Enter·Escape: web_design:318-322 ↔ whitebox-upload:110-115 / hover·press 색 구분: light-sidebar:161-170, generation-state:128-135, theme:486-493 / 보이는 자막 행 수 측정: editor-density:128-138, theme:319-331, web_design:106-125 / 좁은 화면 폭 목록 `[759,600],[761,600],[1200,768],[1201,768],[1024,480]`: theme:309, web_design:238
- 현재: 디자인 spec 들이 서로의 단언을 겹쳐 갖고 있다.
- 고칠 방법: 겹치는 쪽을 지우거나 한 spec 으로 모은다(예: 상단 문구는 whitebox-status 하나, 읽기 위치는 theme 하나).
- 위험도: 중간
- 동작 변경 가능성: 있음(검사 건수와 조합이 줄어든다)
- 확인: 위 줄을 눈으로 대조.
- 판정: 판단 필요(`docs/ENGINEERING.md:1028` 8.5 6단계와 1044줄 "하지 않은 것"이 분할 spec·테마 spec 의 겹치는 단언을 종단 검사로 보고 남기기로 했다. 다만 첫 줄의 읽기 위치 검사는 그 근거인 "다른 서버·저장 경로"에 해당하지 않는다)

#### I2-014
- 분류: 6 구조 문제(spec 이름과 검사 범위가 다름)
- 위치: light-sidebar.spec.cjs:213-333 / editor-density.spec.cjs:97-122 / whitebox-editor.spec.cjs:281-314, 507-598 / whitebox-chapters.spec.cjs:65-85
- 현재: `light-sidebar`(라이트 사이드바 검사)가 다크 팔레트·다크 대조 삽입 색·상단 문구·단계 깜빡임을 두 테마로 검사한다(213-333). `editor-density`(편집 칸 크기)가 다크 패널 표면과 상단 문구를 본다(97-122). `whitebox-editor` 가 CC 토글·단일 다운로드 5종·일괄 ZIP(281-314, `whitebox-batch`·`whitebox-navigation` 과 영역이 겹침)과 사전 학습(507-598)을 품는다. `whitebox-chapters` 가 JSON·CSV 보기(65-85)를 품는다.
- 고칠 방법: 이름에 맞는 spec 으로 옮기거나 파일 머리 설명을 실제 범위에 맞춘다(예: light-sidebar → 사이드바·처리 단계 색 계약).
- 위험도: 중간
- 동작 변경 가능성: 있음(옮기면 검사가 도는 서버·테마 조합이 달라진다)
- 확인: 위 줄을 읽어 확인.
- 판정: 판단 필요(`docs/ENGINEERING.md:1044` 가 분할 spec 의 단언 정리를 하지 않기로 했고, 1104줄이 테스트 정리를 다음 구조 작업 후보로 남겼다)

#### I2-016
- 분류: 5 읽기 어려운 코드(4.3 서식)
- 위치: `stage-slider-geometry` 와 `whitebox-upload:151-212` 를 뺀 spec 16개 전반. 대표: compare-structure.spec.cjs:7-19, 111-115, 125-128, 170 / light-sidebar.spec.cjs:72-88, 134-142 / theme-polish.spec.cjs:196 / editor-density.spec.cjs:81, 116
- 현재: 압축된 코드를 자동 서식기로 푼 모양이다. `const fs = require(...),\n  path = require(...)` 처럼 선언을 쉼표로 잇고, `for (...) for (...) {`·`if (...) ...; else ...` 를 한 줄에 쓰며, 이름이 `e`·`r`·`d`·`s`·`c`·`m`·`q`·`es` 다. 한 식이 300자를 넘는 줄도 있다(compare-structure:111, 125, light-sidebar:134, 136). 4.3 의 "한 줄 한 동작·축약 이름 금지"와 어긋난다.
- 고칠 방법: I2-007·008·011 로 고치는 줄은 4.3 서식으로 쓴다. 나머지를 일괄로 다시 쓰는 것은 따로 정한다.
- 위험도: 낮음(다만 고치는 줄이 수천 줄이다)
- 동작 변경 가능성: 없음
- 확인: 해당 줄을 읽어 확인.
- 판정: 판단 필요(4.3 은 "새로 쓰거나 고치는 코드"가 대상이다(`docs/ENGINEERING.md:200`). 동작 이득 없이 spec 5천 줄을 다시 쓸지는 사용자 결정)

#### I2-019
- 분류: 1 안 쓰는 코드(쓰는 곳이 확인되지 않는 실행 스위치)
- 위치: `BANGUL_DESIGN_CAPTURE`(web_design.spec.cjs:22, `'before'` 분기 200-209) / `BANGUL_DESIGN_ARTIFACTS`(editor-density:21, history:22, light-sidebar:20, theme-polish:21, theme:22, web_design:23) / `PLAYWRIGHT_MODULE`(web_design:15, integration_real:25) / `BANGUL_GEOMETRY_SHOTS`(stage-slider-geometry:166) / `BANGUL_APP_ROOT`(server.cjs:11 과 spec 16곳)
- 현재: 환경 변수로 산출물 폴더·앱 루트·Playwright 모듈·"변경 전 측정" 모드를 바꿀 수 있게 돼 있다. 현행 문서와 실행 스크립트 어디에도 이 다섯 이름을 지정하는 곳이 없다. `BANGUL_APP_ROOT` 는 `docs/history/` 의 2026-10-29 재현 절차 2건에만 나온다(공식 소스와 실행 폴더가 따로였던 때). 같은 종류인 `BANGUL_MEASURE_ONLY`(row-layout:22)는 `docs/ROW_LAYOUT_20261029.md:22` 가 설명하므로 대상이 아니다.
- 고칠 방법: 쓰지 않기로 하면 변수를 읽는 식을 기본값으로 바꾸고 `label !== 'before'` 분기(web_design:200)를 푼다. 쓰기로 하면 `docs/ENGINEERING.md` 8.1 '브라우저 검사 실행 조건'에 한 줄씩 적는다.
- 위험도: 낮음
- 동작 변경 가능성: 있음(손으로 이 변수를 주고 돌리던 사람이 있으면 그 사용법이 사라진다)
- 확인: `BANGUL_APP_ROOT|BANGUL_DESIGN_ARTIFACTS|BANGUL_DESIGN_CAPTURE|BANGUL_MEASURE_ONLY|BANGUL_GEOMETRY_SHOTS|PLAYWRIGHT_MODULE` 을 저장소 전체(reference_project·node_modules·.state·refactor 제외)에서 검색 → spec 안의 읽는 곳, `docs/ROW_LAYOUT_20261029.md:22`, `docs/history/NEUTRAL_BLACK_BLUE_20261029.md:76`, `docs/history/UI_REFINEMENTS_20261029.md:53` 뿐. `.github/` 에서 `BANGUL_|PLAYWRIGHT_MODULE|playwright` 검색 → 0건.
- 판정: 판단 필요(사람이 손으로 쓰는 스위치일 수 있어 참조 0건만으로 지울 수 없다)


## 8. 묶음 경계를 넘는 메모와 리팩토링 계약 목록

점검 에이전트가 묶음 밖 파일과 겹치는 것, 테스트가 묶여 있는 제품 이름을 적은 것이다.

### 묶음 A1: 백엔드 앱 골격·설정·공용

#### 묶음 경계를 넘는 메모

- 낡은 "main" 언급(라우트가 upload_routes 로 옮겨진 뒤 남음): media_probe.py:109 ("테스트가 main.probe 를 patch 한다"), upload_guard.py:54·57 ("main 은 이 이름을 그대로 import 해야 한다"), upload_transfer.py:5·23·24, upload_storage.py:5·142. 실제 patch 대상은 `upload_routes.probe`·`upload_routes.check_space`다(test_file_contracts.py:76-115).
- `getattr(subprocess, 'CREATE_NO_WINDOW', 0)`가 묶음 밖에도 있다: analysis_model.py:280, waveforms.py:335, worker.py:886. `compute_device.NO_WINDOW`(compute_device.py:38)로 모을 수 있다(A1-016).
- 앱 루트 경로 상수: waveforms.py:66 `PACKAGE_ROOT = Path(__file__).resolve().parents[2]`도 `config.ROOT`와 같은 값이다.
- 공백 없는 JSON 을 `json_text`를 거치지 않고 직접 만드는 곳: analysis_model_spec.py:76, adaptive_segmentation.py:44, analysis_requests.py:34, analysis_status.py:31. `ensure_ascii`·`allow_nan` 인자가 달라 해시 값이 바뀔 수 있으니 합치기 전에 인자를 대조해야 한다(batch_export_plan 은 json_text.py:9 가 예외로 명시).
- 업로드 허용 확장자가 두 곳에 있다: 서버 `media_probe.MIME_BY_SUFFIX`(upload_routes.py:46 `EXTENSIONS`)와 `frontend/index.html:98`의 `accept` 고정 목록. 서버는 `/api/config`의 `extensions`로 내보내지만 화면이 쓰지 않는다(A1-002).
- `store.waveform_jobs()`를 main.py:346 이 "모든 영상 ID 목록"으로도 쓴다(`remove_orphan_uploads` 인자). 지금은 조건 없는 전체 조회라 맞지만, 이름이 파형 전용이라 나중에 조건이 붙으면 살아 있는 업로드가 고아로 지워진다. store.py:384-388 에 그 사실을 주석으로 남기거나 `job_ids()`를 따로 두는 것을 A2 에서 검토.
- 휴지통 확인 위치가 섞여 있다: video_routes.py:93-94·122-123 은 라우트가 `store.connection()`을 열어 `ensure_job_visible`을 부르고, dictionary_learning.py:93-94·analysis_service.py:118·summary_service.py:231 은 서비스 안에서 한다.
- 라우트 등록 위치: `register_history_routes`만 `*_routes.py`가 아닌 history.py 에 있다(main.py:52·460).
- video_routes.py:179 `content.decode('utf-8-sig' if format == 'txt' else encoding)`: "TXT 는 BOM 이 붙는다"는 `subtitle_exports.export_text`의 내부 사정을 라우트가 알고 있다.
- `build_services`의 분기 2개(main.py:166-169, 180-181)는 테스트가 생성기를 하나만 넘길 때만 탄다. 실제 실행은 162-165·178-179 경로뿐이다. `model_env='SUBTITLE_ANALYSIS_MODEL'`·`'SUBTITLE_SUMMARY_MODEL'`은 8.5 4단계에서 "테스트가 명시적으로 넘기는 model_env 는 그대로"로 남긴 것과 같은 계열이라 건드리지 않았다.

### 묶음 A2: 백엔드 저장·상태·초기화

#### 손대지 않기를 권하는 것 (항목 아님)

- `request_stop`(565-598)과 `finish_batch`(787-822)의 묶음 상태 계산은 비슷해 보이지만 합치지 않는다. docs/REFACTORING.md:71에서 "의미가 달라 합치지 않았다(공통 마지막 단계만 `_finished_state`)"로 정했고, 두 docstring에도 차이가 적혀 있다.
- `jobs.processed` 쓰기(store.py:550, 677, 770과 `update_job`)는 읽는 화면이 없지만 ENGINEERING 8.5 3단계(1022줄)에서 남기기로 했다.
- `reset_jobs.py`(482줄)는 docstring이 약 40%이고 상태 기계 단계별로 메서드가 나뉘어 있다. 파일을 더 나눌 이유를 찾지 못했다. 가장 긴 `manifest`가 48줄, `finish`가 38줄이다.
- `stage_times.py`의 `enter_safely`·`close_safely`(63-78)는 뼈대가 같지만 6줄짜리 두 개라 합쳐도 얻는 것이 없다.
- `history.py`는 A2-003·A2-004 말고는 고칠 것이 없다. `History.busy`(87-118)의 SQL 조립은 주석으로 이유가 설명돼 있다.

#### 묶음 경계를 넘는 메모

- **B2 `batch_download.py:143-146`**: A2-001과 같은 도달 불가 분기다(`ensure_batch_visible` 바로 뒤 `if not batch: raise ... '작업 묶음을 찾을 수 없습니다.'`).
- **B1 `worker.py:700-705` `_derived_done`**: `Store._derived_pending`(store.py:824-837)과 같은 "표 존재 확인 + `DERIVED_TABLES`를 돌며 `DERIVED_PENDING_STATES` 검색"을 영상 단위로 따로 구현한다. `sqlite_master` 관용구도 여기 한 번 더 있다(A2-003). `analysis_compat.py:107`도 같다.
- **A1·B1·B2 상태 리터럴(A2-004)**: `worker.py:574` `('processing', 'queued')`, `checkpoints.py:175` `('processing', 'stop_requested')`(store.py:984와 같은 값, `states.py`에 이름 없음), `batch_download.py:315` `('queued','rendering','completed')` = `REUSABLE_RENDER_STATES`.
- **32자 16진 ID 정규식**이 다섯 곳에 따로 있다: `reset_jobs.py:60` `RENDER_ID`, `store.py:252`(인라인), `batch_download.py:53` `OWNED_FOLDER_NAME`, `upload_storage.py:32` `UPLOAD_FOLDER_NAME`, `checkpoints.py:62`(`.tmp` 붙은 변형). `file_safety.SAFE_IDENTIFIER`와 한곳으로 모을 수 있는지 A1 담당이 본다.
- **B1 `upload_routes.py:179-181`**: `output_stage` 문자열을 세 불리언으로 바꾸는 변환이 A2-005의 `flags_of`와 같은 일이다. `Store.start`가 `output_stage` 하나를 받게 하면 사라지지만 `start(subtitles_only=...)`를 쓰는 테스트가 많아 시그니처는 그대로 두는 편이 안전하다.
- **C2 `summary_service.py:202-214` `Summaries.saved_is_current`**: `workflow_status.py:94-99`(요약·문제 실행이 완료여도 목차 해시가 다르면 stale)와 `stage()` 146줄(자막 구성·설정 지문)이 같은 "요약이 최신인가" 판정의 또 다른 구현이다. ENGINEERING 8.6 단계 5 "하지 않은 것"(1102줄)의 통일 대상에 workflow_status도 들어간다.
- **C1 `analysis_service.py:208`**: 목차를 새로 만들 때 `stage_times.reset(db, job_id, 'chapter', 'titles', 'summary')`로 지우는데 `'questions'` 단계는 지우지 않는다. 의도인지 누락인지 C1·C2 담당이 확인한다(이 묶음에서는 경로를 확인하지 못했다).
- **A1 `main.py:346`**: 고아 업로드 정리가 "모든 작업 ID"를 얻으려고 `store.waveform_jobs()`(파형 미리 만들기용, path·digest·duration까지 읽음)를 빌려 쓴다. 이름과 용도가 다르다.
- **H 테스트 `tests/test_whitebox_core_store.py:16`**: `normalize_changes`를 `backend.app.store`에서 import한다. store.py가 `segment_edits`에서 가져온 이름에 기대는 것이라, store.py의 import를 정리하면 깨진다.
- **문서 `docs/ENGINEERING.md:177`**: 저장 표 목록에 `job_stage_times`가 없다(store_schema.py:43-45).

### 묶음 B1: 백엔드 작업 실행·입력

#### 묶음 경계를 넘는 메모

- **문서(코드 아님): `docs/REFACTORING.md:83`** "`clip_retry.execute`의 전사 옵션이 `Worker.inference_options`와 같은 값을 따로 들고 있다"는 이미 고쳐졌다(clip_retry.py:221, 231 이 `Worker.inference_options(job)` 호출). "발견한 결함" 목록에서 지우거나 (수정함)으로 표시해야 한다. 같은 목록 84줄 `fragmented_indices`의 `mode` 인자도 8.5 3단계에서 지웠다고 ENGINEERING.md:1022 에 적혀 있다(B2 담당 확인).
- **문서: `docs/BANGUL_CODE_READING_GUIDE.md:140`** 의 `함수:줄` 참조(`_process_job:557`, `inference_options:665`, `open:177`, `prepare:204`, `transcribe:250`)가 지금 줄 번호와 다르다(실제 711, 835, 181, 207, 253). 리팩토링으로 또 밀리므로 끝난 뒤 한 번에 맞춰야 한다.
- **B1-015 의 상대 파일:** `batch_download.py:53`(`OWNED_FOLDER_NAME`), `reset_jobs.py:60`(`RENDER_ID`), `store.py:252`(인라인 `re.fullmatch(r'[a-f0-9]{32}', ...)`), 받을 곳 `file_safety.py:95` 옆.
- **B1-017 의 호출부:** `upload_routes.py:235-268`(restart_batch), `:274-294`(retry)가 `with control:` 안에서 `checkpoint_manager(...).open(...)`을 부른다. A 묶음 담당과 같은 문제를 보고 있는지 맞춰 볼 것.
- **B1-008·B1-009 의 상대 파일:** `prepare_ffmpeg.py:57` 주석이 `worker.subtitle_filter`의 글꼴 이름을 가리킨다. 렌더를 옮기면 이 주석도 고쳐야 한다. `tests/test_prepare_ffmpeg.py:25`, `tests/test_whitebox_core_worker.py:484-529`.
- **worker.py 의 직접 SQL(구조 메모, 항목 아님):** `Worker`가 `store.connection()`으로 SQL 을 직접 쓰는 곳이 여섯 군데다: 269(`SELECT id FROM batches WHERE state='running'`), 490(`... state='stop_requested'`), 572, 622, 658, 701-705. 269·490·658 은 "묶음 상태 조회"라는 같은 일이다. 다른 서비스(analysis_service 등)도 같은 방식이라 이 저장소의 관례로 보고 항목으로 올리지 않았다. Store(A2)에 `batch_ids_in_state(state)` 같은 메서드를 만들 계획이 있으면 worker 세 곳이 쓸 수 있다.
- **이름만 같은 상수:** `worker.py:72`와 `batch_download.py:59`에 `RENDER_POLL_SECONDS = .25`가 각각 있다. 뜻이 다르다(FFmpeg 감시 간격 / 렌더 완료 확인 간격). 합치지 말 것.
- **서브프로세스 뼈대:** `worker.render`(883-897, 918-926: Popen → poll 루프 → terminate·유예·kill)와 `waveforms._extract`(340-352: Popen → communicate 루프 → kill)는 모양이 비슷하지만 종료 방식(유예 유무)·출력 처리(DEVNULL / PIPE)·테스트 patch 대상이 달라 합치지 않는 쪽을 권한다. `analysis_model.py:277`(llama-server)도 별개다.
- **정리 누락 점검 결과(문제 없음으로 본 것):** FFmpeg 는 예외 시 `_stop_ffmpeg`로 끝내고 `finally`에서 `self.process = None`(worker.py:905-916), `close()`는 지역 변수로 한 번만 읽는다(286). 파형 자식 프로세스는 `finally`에서 kill 후 `communicate()`(waveforms.py:349-352). 체크포인트의 `audio` 메모리 매핑은 `finally`의 `del audio`로 놓는다(checkpoints.py:322, 그 뒤 `cleanup_completed`가 파일을 지울 수 있다). 업로드는 `UploadStorage.cleanup`과 시작 시 `remove_orphan_uploads`가 맡는다. `UploadGuard`의 잠금은 `finally`에서 놓는다(upload_guard.py:144-145).
- **깨끗한 파일:** `recognition_model.py`, `upload_transfer.py`, `upload_guard.py`, `upload_storage.py`, `media_probe.py`는 낡은 주석(B1-010)과 상수 사본(B1-015, B1-019) 말고는 고칠 것이 없다.

### 묶음 B2: 백엔드 자막·사전·다운로드

#### 묶음 경계를 넘는 메모

- **Kiwi 잠금 계약 위반 후보 (C2)**: `sentence_segmentation.kiwi_analyzer` docstring(sentence_segmentation.py:31)은 "호출자는 kiwi_lock 을 잡고 써야 한다"인데 `summary_style.py:45-46` `plain_endings`는 `kiwi_lock` 없이 `kiwi_analyzer().tokenize(...)`·`kiwi.join(...)`을 부른다. `question_generation.py:188`과 `adaptive_segmentation.py:117`은 잠금을 잡는다. 요약(Worker 스레드)과 '자막 자동 정리' 미리보기(HTTP 스레드, `subtitle_reflow._language`)가 겹치면 같은 Kiwi 인스턴스를 동시에 쓴다. Kiwi 가 스레드 안전한지는 확인하지 못했다.
- **해시용 JSON 직렬화 사본 (A1·C1)**: `adaptive_segmentation.source_digest`(adaptive_segmentation.py:43-44)의 `json.dumps(..., ensure_ascii=False, sort_keys=True, separators=(',', ':'))`는 `json_text.canonical_json`(json_text.py:14-15)과 `allow_nan=False`만 다르다. `analysis_status.py:31`에도 같은 식이 있다. `canonical_json`으로 바꾸면 단어 시각에 NaN 이 있을 때 해시 대신 ValueError 가 나므로(분할 경로에서는 DomainError 로 바뀜) 동작이 달라질 수 있어 항목으로 올리지 않았다. `batch_export_plan.py:33-34`의 기본 구분자는 머리 주석 12-14줄이 일부러 유지한다고 밝혔다(baseline 고정).
- **'분할 검토 필요' 판정 두 벌 (A2)**: `store.py:444-445`의 `needs_review = fragmented_cues or long_over_8s or long_over_48chars or high_reading_speed`는 `subtitle_reflow.py:199-200`과 같은 식이다(뒤쪽은 `kept_` 사유 조건이 하나 더 있다). `subtitle_reflow`에 공용 술어를 두면 한 곳에서 관리된다.
- **화면의 읽기 속도 상한 사본 (E)**: `frontend/quality-analysis.js:19` `cps: 18`은 `subtitle_reflow.READING_CPS = 18`(55줄, "검토 화면이 '읽기 속도 높음'으로 보는 값")과 같은 값을 따로 들고 있다. `minCpsCharacters`도 `MIN_CPS_CHECK_CHARS = 10`(63줄)과 짝이다.
- **ms → 'HH:MM:SS.mmm' 두 벌 (C1)**: `analysis_exports.clock(ms)`(analysis_exports.py:22-27)과 `subtitle_exports._vtt_time(ms)`(subtitle_exports.py:49-50)은 음수가 아닌 정수 ms 에 대해 같은 문자열을 만든다.
- **시각 허용 오차 사본 (B1)**: `checkpoints.py:58` `TIME_TOLERANCE = .001`은 B2-003 과 같은 값·같은 뜻이다. `checkpoints.py:391`의 시간표 검사는 B2-010 과 같은 유형이다.
- **줄바꿈 통일 사본 (C1)**: `analysis_schema.py:311`의 `.replace('\r\n', '\n').replace('\r', '\n')`은 B2-013 의 공용 함수로 대체할 수 있다.
- **테스트 파일의 보이지 않는 문자 (H2a)**: `tests/test_whitebox_dictionary.py:319`도 폭 없는 문자를 글자 그대로 담고 있다(B2-016 과 같은 유형, `'\ufeff \u200b...'` 이스케이프로 바꿀 수 있다). `tests/test_whitebox_text.py:308`의 `'﻿'.encode('utf-8')`(BOM 리터럴)도 같다.
- **렌더 재사용 로직 (A2)**: B2-021 의 상대는 `store.py:930-947` `create_render`다. 합칠 경우 store 쪽 담당과 함께 정해야 한다.
- **전송 반납의 동기 삭제 (A1)**: B2-025 의 호출 자리는 `batch_download_routes.py:79,95,102`다.
- **파일 이름 안전 처리 (C1)**: B2-027 의 상대는 `analysis_exports.py:30-35` `safe_stem`이다.
- **테스트 결합도 참고 (H1b·H2a)**: `test_whitebox_text.py`는 `subtitle_reflow`의 비공개 함수 `_atoms`·`_cue`·`_boundaries`·`_partition`·`_hard_boundary`·`_speaker_boundary`·`_countdown_indices`(698-1053줄)를, `test_whitebox_batch_upload.py`는 `BatchDownloads`의 `_build`·`_snapshot`·`_render`·`_check`·`_run`·`_update`·`_cleanup_task`·`_remove_orphans`·`_delete_folder`(735-1184줄)를 직접 부른다. 이 이름들은 리팩토링에서 유지해야 한다.

### 묶음 C1: 백엔드 목차

#### 묶음 경계를 넘는 메모

- **C2, 실행 뼈대 잔여 중복:** `Analyses`와 `Summaries`에 거의 같은 코드가 남아 있다. `_interrupted`(analysis_service.py:290-296 / summary_service.py:367-372), running 행만 고치는 `_update`/`update`(344-352 / 345-349, 이름과 공개 여부가 다르다), `execute`의 `check()` 클로저와 `try/except InterruptedError/except Exception/finally _release` 골격(265-288 / 397-465), `storage_failed`(354-365 / 351-365). ENGINEERING 8.6 단계 5 는 "결과 조립·저장, 실패 문구와 진단 로그"를 각 서비스에 남긴다고 했으므로 `derived_runs.RunService`로 올릴지는 판단 필요.
- **C2, `recover()` 반환:** 종료 중이면 None 을 돌려준다(analysis_service.py:175-176, summary_service.py:275-276). docstring 은 목록이라 하고 worker.py:678 이 `or []`로 받는다. 빈 목록으로 맞추면 `or []`를 지울 수 있다.
- **C2, 토큰 예산·측정 분기:** C1-006 의 받는 쪽. summary_generation.py:141-145, question_generation.py:303-307 이 같은 계산과 `token_count + 256` 대체를 갖고 있다.
- **C2, 샘플링 값 두 벌:** `analysis_model.SUMMARY_SAMPLING`(58)이 실제로 쓰이고 `summary_generation.SAMPLING`(43)은 지문에만 들어간다. 값은 같다. 한쪽만 바꾸면 지문이 실제 설정을 가리키지 않는다. summary_generation 이 analysis_model 의 것을 import 하면 지문 값은 그대로다(키·값·순서 동일). 또 이 값은 `DEFAULT_SPEC`의 기본 샘플링(.2/.8/.2)과도 같아 지금은 `generate_summary`의 덮어쓰기가 시스템 프롬프트 말고는 효과가 없다.
- **C2, 목차 필드 목록 두 벌:** `analysis_topics.CHAPTER_FIELDS`(43, 집합, `source_segment_ids` 포함)와 `summary_context.CHAPTER_KEYS`(25, 순서 있는 튜플). `CHAPTER_KEYS`의 순서는 목차 해시에 들어가므로 합치더라도 순서를 바꾸면 안 된다. 목차 형식 검사도 `validate_new_chapters`(엄격)와 `prepare_chapters`(느슨) 두 곳이며 둘 다 `validate_coverage`로 끝난다.
- **C2, 시각 문자열 함수:** `analysis_exports.clock(ms)`(22-27)와 `question_generation.aihub_clock(ms)`(127-132)는 출력이 같다. `analysis_anchor.hhmmss(sec)`(101-103)와 `summary_generation.hhmmss(ms)`(82-84)는 이름이 같고 단위가 다르다(둘 다 내림). `analysis_compat.km101_clock(ms)`(56-61)만 반올림이다. anchor·summary 의 것은 프롬프트에 들어가므로 합치더라도 출력이 한 글자도 달라지면 안 된다.
- **C2, 요약 최신 판정:** C1-013 의 상대 위치는 summary_service.py:202-214, 254-255 와 workflow_status.py:97.
- **B2, 파일명 줄기 두 벌:** `analysis_exports.safe_stem`(30-35: 70자, 예약 이름이면 '영상')과 `download_names._safe_stem`(79-83: NFC 정규화, 예약 이름이면 앞에 `_`). 규칙이 달라 합치면 다운로드 파일 이름이 바뀐다. tests/test_behavior_baseline.py:42 와 tests/test_analysis.py:283-284 가 `safe_stem` 결과를 고정한다.
- **E(프런트), 죽은 분기:** frontend/analysis.js:226(`available && !km101_ready`)과 241(`km101_reason === 'schema_upgrade_required'`)은 실제 서버 응답으로는 참이 될 수 없다(C1-012). tests/whitebox-frontend.spec.cjs:2690-2691 의 가짜 응답만 이 분기를 탄다.
- **H1(테스트):** C1-001 을 고칠 때 "CPU 에서 죽은 프로세스 뒤 `start()`가 다시 띄운다" 검사가 없다. tests/test_whitebox_core_analysis.py:240-251 옆이 자리다.
- **문서:** `docs/REFACTORING.md` 82줄("제목 생성의 분할 재시도가 오류 문구 '문맥 한도'…")은 지금 코드와 맞지 않는다(C1-015). analysis_schema.py:20 의 "지연 import: 순환 참조 방지"도 낡았다(C1-010).
- **A1(main.py):** `SourceContractError` 처리기가 없어 500 이 되는 경로가 있다(C1-008). main.py:386-396.
- **실행기(G):** llama-server 고아 방지는 `run_windows.py:621-658`(Job Object)과 416-419(`killpg`)에만 있다(C1-003).

### 묶음 C2: 백엔드 요약·문제·공통 실행 뼈대

#### 건드리면 동작이 바뀌는 상수 (리팩토링에서 값·글자를 유지할 것)

- 요약 지문(summary_generation.py:73-74): `PIPELINE`(42), `SAMPLING`(43), `analysis_model.SUMMARY_SYSTEM_PROMPT`, `INSTRUCTION`(44-50), `SCHEMA`(61-64), `SUMMARY_CHARS`(68), `model.fingerprint`. 지문 밖이지만 결과를 바꾸는 것: `MERGE_INSTRUCTION`(53-60), summary_style 의 `POLITE`·`VERB_TAGS`·`PLAIN_TAGS`·`EXISTENCE`·`LEAD`·`PERSON`·`SENTENCE_END`(26-40).
- 문제 지문(question_generation.py:121-124): `PIPELINE`(55), `SAMPLING`(56), `SYSTEM_PROMPT`(57-58), `INSTRUCTION`(59-71), `SCHEMA`/`_ITEM`/`LEVELS`/`CHOICES`/`MIN_CHOICES`(72-86), `VERIFY_PROMPT`(90-94), `VERIFY_SCHEMA`(96-98), `VERIFY_SAMPLING`(99), `DUPLICATE_RATIO`(105), `EVIDENCE_COVERAGE`(106), `model.question_lora_sha`. 지문 밖이지만 결과를 바꾸는 것: `BANNED_LEAD`·`BANNED`·`NUMBER_REFERENCE`·`NOUN_TAGS`·`NEGATIVE`·`RETRY_REASONS`·`FALLBACK_REASONS`(101-116), 섞기 시드 문자열(332·370), 요청 시드(315).
- `INSTRUCTION`(65-66)에는 문장 사이 공백이 빠진 곳("…정확히 1개입니다.오답 보기는…")이 있다. 고치면 지문이 바뀌고, 이 문구로 학습한 어댑터(finetuning/scripts/prepare_data.py 가 같은 상수를 import)와도 어긋나므로 그대로 둔다.
- 목차 해시 `CHAPTER_KEYS`(summary_context.py:25)의 원소·순서: 바뀌면 저장된 요약·문제가 모두 '갱신 필요'가 된다.
- 표·열·인덱스 이름(summary_service.py:107-116의 `{KIND}_pending`·`{KIND}_active_video`), 진단 이벤트 이름 `{KIND}_failed`, 결과 키 `{KIND}_id`.

#### 묶음 경계를 넘는 메모

- **문제 생성은 뼈대를 따로 구현하지 않았다.** `Questions(Summaries)`(question_service.py:28-45)가 표 이름·생성 함수·지문·라벨 8개 속성과 `_submit`·`_install_registration` 만 바꿔 `RunService` → `Summaries` 를 그대로 쓴다. `Questions.request`·`cancel` 은 상속돼 있지만 부르는 라우트가 없다(C2-009 확인).
- C1 `analysis_service.py`: `recover` 는 `self.stopping` 만 보고(175줄) 요약은 `worker.stop_event` 도 본다(summary_service.py:275). `store_source`(156-162)는 `SourceContractError` 를 `code` 까지 실어 바꾸는데 요약 `request`(summary_service.py:232-235)는 `code` 없이 바꾼다(합치면 API 응답에 `code` 가 생긴다). 158줄은 함수 안 지연 import 다(같은 모듈에서 37줄이 이미 import).
- C1 `analysis_model.py:347` 주석 "summary_generation 의 fits() 가 이 이름을 찾아 쓴다": `fits()` 는 없고 `generate` 안 `measure`(summary_generation.py:141·144)다.
- C1 시각 문자열 함수가 넷이다: `analysis_exports.clock`(22-27, HH:MM:SS.mmm), `analysis_compat.km101_clock`(56-61, 초로 **반올림**), `analysis_anchor.hhmmss`(101-103, 초 입력·버림), `summary_generation.hhmmss`(82-84, ms 입력·버림). 반올림/버림이 달라 그냥 합치면 km101 출력과 프롬프트 글자가 바뀐다. `aihub_clock` 만 안전하게 합칠 수 있다(C2-017).
- C1·A2: 'question_runs'·'question_revision' 문자열이 question_service.py:19-20 말고도 analysis_compat.py:133, workflow_status.py:89, output_stage.py:37 에 따로 있다. 진행 중 상태 묶음 `('pending','queued','running')` SQL 글자는 analysis_overview.py:47, output_stage.py:106·111, reset_jobs.py:434·439 에도 있다(`states.DERIVED_PENDING_STATES` 미사용).
- B1 `worker.py:559-563`: `storage_failed` 서명이 목차(`target`)와 요약·문제(`target, cause=, recovery_attempt=`)에서 다르고 test_whitebox_core_worker.py:68-70 이 그 서명을 고정한다. 677줄은 서비스 종류를 `id()` 사전으로 가린다.
- A1 `diagnostics.py:5` 주석이 summary-errors.jsonl 작성자로 summary_generation 을 들지만 쓰는 곳은 summary_service 뿐이다. 문제는 `question-errors.jsonl`(main.py:194)이다.
- 문서: ENGINEERING 4.1 표(169-184줄)에 `question_generation.py`·`question_service.py`·`summary_style.py` 가 없고 178줄은 `derived_runs.py` 를 "목차·요약 서비스의 공통 실행 뼈대"로만 적는다(문제 포함).

### 묶음 D: 프런트 핵심 JS와 HTML

#### 묶음 경계를 넘는 메모

### 받아 줄 CSS (묶음 F)
- D-005: `workspace-controls.css:76` `.model-tooltip`에 `left: var(--tip-left, 12px); top: var(--tip-top, 12px);` 추가. 같은 방식의 선례는 `workspace-shell.css:489, 503, 516, 526`(`--stage-ratio`).
- D-006: `video-review.css:41`이 이미 받는다. `workspace-controls.css:97` 옆에 `.queue-row .queue-name small:empty { display: none; }` 추가.
- D-007: `progress-status.css:5`, `workspace-controls.css:107`, `workspace-controls.css:173`의 `.processing-stage[data-active=true]` 규칙은 값을 `true`로 적는 JS가 없어 죽은 규칙이다.
- `style.css:6`(한 줄 압축)에 지금 DOM에 없는 선택자가 보인다: `.upload-buttons`, `.progress-label`, `#current-name`, `.queue-header`, `.result-toolbar`, `.tabs`, `.result-meta`, `#edit-state`. `frontend/*.js`와 index.html에서 검색해 0건이었다(CSS 다른 파일과 테스트는 묶음 F에서 확인 필요).

### 분류 3으로 살펴봤지만 옮기지 않는 편이 낫다고 본 것
- `generation-controls.js:328-331` 편집·비교·저장·취소 버튼의 `hidden` 4줄: 컨테이너에 `data-editing`을 두면 CSS로 되지만 JS 4줄이 JS 1줄 + CSS 2규칙이 될 뿐이고 `hidden` 속성으로 읽는 검사가 있다.
- `progress-status.js:117-118` 단계 줄 `hidden`과 `data-last-visible`: `nth-child` 규칙 8개로 바꿀 수 있지만 줄지 않는다. `data-last-visible`은 `:has()`를 없애며 일부러 둔 표시다(ENGINEERING 8.6 단계 4).
- `generation-controls.js:59` `--stage-ratio`, 142·165·167 `data-pointer-focus`, 151·158 `data-dragging`: 값이 포인터 위치에서 오고 이미 CSS 변수·속성으로만 넘긴다. 131줄 `getBoundingClientRect`는 포인터 좌표 → 비율 계산이라 JS가 맞다.
- `theme.js:83-87` `.theme-changing` + 180ms 타이머: 테마를 바꾸는 순간에만 색 전환을 켜는 장치다(`workspace-shell.css:171-174`). CSS만으로는 hover 등 다른 변화에도 전환이 걸린다.
- `app.js:93-101` 알림 `hidden` + 타이머, `upload.js:204-210` 끌어다 놓기 `.over`, `live-typing.js` `requestAnimationFrame` 타이핑: 시간·데이터·드래그 상태에 따른 것이라 CSS로 대신할 수 없다.

### 묶음 E와 겹치는 헬퍼
- 시간 포맷: `app.js:169-178 timecode`(HH:MM:SS,mmm). `transcript.js:134`의 `timecode(…).replace(',', '.')` 두 번은 `segment-editor.js:305-307 stamp`와 같은 식이다(`stamp`를 app.js로 올리면 한 곳). `progress-status.js:31-37 clock`(MM:SS / HH:MM:SS)과 `file-waveforms.js:92-97 clock`(MM:SS / H:MM:SS)은 시(時) 자릿수만 다르다. `question-view.js:52-55 clock`은 문자열을 자르는 다른 구현이다.
- 요소 만들기: `app.js:161-166 node` = `live-typing.js:32-37 element` = `question-view.js:44-49 element`.
- 일시중지 상태 목록: `app.js:75`, `progress-status.js:22`, `file-waveforms.js:31`(+ 'failed') → D-016.
- 메뉴·Esc·바깥 클릭: `downloads.js:19-22, 159-171`, `upload.js:145-154, 195-203` ↔ `batch-download.js:30-33, 210-226`. `batch-download.js:211`은 `setDownloadMenu(false)`를 직접 부른다 → D-017.
- 토큰 헤더 + 403이면 새 토큰으로 한 번 재시도: `app.js:122-145 api`, `upload.js:53, 73-80`(XHR), `korean-review.js:337-351`(fetch 직접). 세 군데가 같은 규칙을 따로 구현한다.
- 요청 중 뼈대(`state.busy` … `finally`): 묶음 D 일곱 곳과 `history.js:173` → D-011.
- SVG 아이콘 만들기: `segment-editor.js:194-198` → D-001이 함께 쓸 헬퍼.
- 연쇄 대입 `$('diff-prev').disabled = $('diff-next').disabled`: `transcript.js:393`, `segment-editor.js:686`.
- SMI 인코딩 고르기: `downloads.js:25-27 formatEncoding` ↔ `batch-download.js:28 encoding`(같은 규칙, 읽는 select만 다르다).

### 그 밖
- 단계 이름 '자막 생성·목차 구성·내용 요약·문제 생성'이 세 곳에 있다: `index.html:105`(슬라이더 이름), `index.html:112`(처리 현황), `generation-controls.js:47 OUTPUT_STAGE_NAMES`.
- `index.html:93, 104`의 `<select>` 안 `<button class="select-trigger"><selectedcontent>`와 `app.js:267-275`의 option 안 `<span>`·`<hr>`는 최신 Chrome의 꾸밀 수 있는 선택상자 기능이다. Chrome 94에서 어떻게 보이는지는 이번 점검에서 확인하지 못했다(코드는 `trigger`가 없을 때를 처리한다, app.js:274-275).
- `tests/test_frontend_values.cjs:29-43`의 함수 추출은 `function 이름(` 글자가 처음 나오는 파일에서 중괄호 수만 센다. `intervalLabel`·`controlState`·`typingRate`의 본문에 문자열·주석 중괄호를 넣거나, 다른 파일 주석에 같은 선언 글자를 쓰면 깨진다.

### 묶음 E: 프런트 화면 단위 JS

#### 묶음 경계를 넘는 메모

묶음 D(프런트 핵심 JS)와 겹치는 것:
- 초안 문구 식 `state.draft.get(id) ?? saved_text`: segment-editor.js:55, find-replace.js:66, korean-review.js:316 ↔ `transcript.js:122`. `app.js:225-227`의 `draftChanges()` 옆이 둘 자리다(E-009).
- 최대 글자 수 10000: segment-editor.js:27, find-replace.js:20 ↔ `transcript.js:20`(`MAX_CAPTION_LENGTH`). find-replace.js는 단위 테스트가 혼자 실행하므로(`tests/test_find_replace.cjs:12-13`) 전역 상수를 최상위에서 읽게 바꾸면 깨진다.
- 시각 표기 `timecode(x).replace(',', '.')`: segment-editor.js:228, 306 ↔ `transcript.js:134`. 자막 번호 `padStart(3, '0')`: segment-editor.js:162, 169, 370 ↔ `transcript.js:189`.
- 원본 비교 대화상자의 끝부분(빈 목록 문구, 이전/다음 버튼 끄기, `showModal`): segment-editor.js:684-687 ↔ `transcript.js:391-394`.
- 기록 삭제 뒤 화면 비우기 history.js:142-155 ↔ `app.js:238-245`(`discard`)와 `app.js:407-412`(`openBatch` 앞부분). history.js는 확인 창 없이 초안을 버려야 하고 목록 새로고침을 기다리는 동안 SSE를 먼저 닫아야 해서 따로 갖고 있다. app.js에 "묻지 않고 버리기" 함수를 내보내면 여섯 줄쯤 줄지만 이득이 작다.
- 메뉴 여닫기 batch-download.js:30-33, 221-226 ↔ `downloads.js:19-22, 162-171`(E-011). 방향키 file-waveforms.js:451-455 ↔ `generation-controls.js:166-170, 529-541`, `upload.js:166-190`.
- 사본 `el`·`PAUSED_STATES`·`clock`: video-review.js:26, file-waveforms.js:31, 91-97 ↔ `progress-status.js:18, 22, 31-37`, `app.js:24, 75`(E-021).
- `state.batch?.jobs.find(job => job.id === selected)`가 analysis.js:108, 199, 293과 whole-summary.js:33, 48, 116에 여섯 번 있다. `app.js:250`의 `selectedJob()`과 닮았지만 여기서는 패널이 기억한 `selected`(전역 `state.selected`보다 한 박자 늦을 수 있다)를 쓰므로 그대로 바꾸면 안 된다. E-006의 공통 함수 안 `job()` 하나로 모으는 것이 맞다.
- REFACTORING.md 74줄이 "`app.js`의 다른 문자 체계 정규식은 `SubtitleQuality.suspicious`와 판정이 달라 대체하지 않았다"고 남긴 것은 지금 `transcript.js:16-19`에 주석과 함께 있다. quality-analysis.js:47-52와 합치지 않는다(다시 발견했으나 항목으로 올리지 않음).

묶음 F(CSS)에 넘기는 것:
- `workspace-shell.css:108` `.setup .wave-hint`: 처리 현황 목록에는 이제 파형이 없다(E-002의 근거와 같다). 참조 없는 규칙으로 보인다.
- `video-review.css:30-31` `#review-player.player-collapsed { padding-bottom … }`와 `.player-collapsed .review-heading`: `workspace-shell.css:41`이 같은 상태를 `display: none`으로 만들어 닿지 않는 규칙으로 보인다. `.review-heading`도 지금 `index.html`의 플레이어 안에 없다(118-140줄 확인).
- `analysis.css:15`·`workspace-shell.css:216`의 `.overview-active`(E-014).
- `video-review.css:10, 12`의 `.player-content` 격자와 `#review-video { object-fit: contain }`은 `workspace-shell.css:366-370`이 다시 정한다(덧칠).
- E-013을 하게 되면 `.segment textarea`의 글꼴·여백·줄 간격 규칙이 다섯 파일(`typography.css:24, 57`, `subtitle-workspace.css:20-30`, `workspace-shell.css:55-56, 234`, `portal.css:37`, `korean-review.css:14`)에 흩어져 있다는 점이 가장 큰 걸림돌이다.

분류 3으로 살폈으나 CSS로 옮길 수 없어 항목에서 뺀 것:
- video-review.js:365-369 `--video-ratio`: 영상의 실제 가로세로 비를 CSS 변수로 넘기는 한 줄이다. 칸 폭 계산(`workspace-shell.css:366-367`)이 이 값을 쓰므로 `aspect-ratio: auto`만으로는 대신할 수 없다. JS는 값만 주고 배치는 CSS가 하는 지금 모양이 맞다.
- question-view.js:128-130 근거 자막 '전체 보기' 버튼: 3줄을 넘는지 `scrollHeight`로 재야 한다. Chrome 94의 CSS로는 넘침을 알 수 없다. 창 너비가 바뀌면 다시 재지 않는 한계는 코드 주석(127줄 `shortcut:`)에 이미 적혀 있다.
- video-review.js:101 `native-captions` 클래스: 전체 화면은 `:fullscreen`으로 되지만 PiP용 `:picture-in-picture`는 Chrome 94에 없다.
- find-replace.js:301 `.with-find` 클래스: 숨은 버튼에 따라 부모 격자 열을 바꾸는 것이라 `:has()` 없이는 CSS만으로 안 된다.
- file-waveforms.js:153-167 진행률 보간(`requestAnimationFrame`): WaveSurfer의 칠하기 위치를 `setTime`으로 옮기는 것이라 CSS 전환으로 못 한다. 사용자 결정(2026-11-11)과 `tests/test_waveform_timing.cjs` 계약도 있다.
- 그 밖의 `hidden` 대입(analysis.js:203, 219, 232, whole-summary.js:52, 102, 106, batch-download.js:47, 58, 76-77, history.js:55-56 등)은 서버 상태에 따른 표시라 CSS 대상이 아니다. hover·focus 모양을 JS로 바꾸는 코드는 이 묶음에 없다.

분류 4로 살폈으나 문제가 없던 것:
- `innerHTML`·`outerHTML`·`insertAdjacentHTML`·`console.log`·`debugger`: 묶음 E 파일 0건(`frontend/*.js` 전체에서는 `app.js:270` 한 곳, 묶음 D).
- 다시 그릴 때 쌓이는 리스너: 자막 입력칸은 `renderResult`가 매번 새로 만들어(`transcript.js:120`) korean-review.js:242-251의 리스너가 쌓이지 않는다. `ResizeObserver`는 korean-review.js:238, 283에서 끊는다. CC `<track>`은 `disposeTrack`이 지운다(video-review.js:46-51). 편집·확인 대화상자는 새로 열 때 앞의 것을 지운다(segment-editor.js:213, find-replace.js:249-250).
- 늦게 온 응답: 요청 번호나 세대 번호로 버린다(video-review.js:132, 141, 156, 166 / analysis.js:309, 314 / whole-summary.js:132, 178 / history.js:120 / batch-download.js:96, 165, 191 / korean-review.js:364 / dictionary-learning.js:105, 169 / json-view.js:43 / result-table.js:72 / question-view.js:148 / segment-editor.js:483, 521). 예외는 E-015.
- `.catch` 없는 Promise: 비동기 함수는 모두 안에서 `try/catch`를 하고, 밖에서 기다리지 않고 부르는 곳(analysis.js:431 `jump`, batch-download.js:194 `receive`, file-waveforms.js:375 `prepare`)도 던지지 않게 돼 있다.

확인하지 못한 것:
- analysis.js:406-412: Esc로 패널을 닫으면 `closeOverview()`가 쓰던 자막 입력칸으로 초점을 돌려준 뒤 410줄이 다시 열기 버튼으로 옮긴다(닫기 버튼과 결과가 다르다). `tests/whitebox-frontend.spec.cjs:2534-2561`이 이 초점 동작을 검사하는데 그 부분을 읽지 않아 의도인지 가리지 못했다.
- E-016의 "1초 타이머에 기대는 화면 갱신" 여부, E-015의 실제 화면 재현.

### 묶음 F: 프런트 CSS

#### 묶음 경계를 넘는 메모

JS 가 하는 일을 받아 줄 CSS 자리(`.style.` 대입 8곳, hover/focus 수신기 8곳을 `frontend/*.js` 전체에서 검색한 결과 전부):

- `generation-controls.js:595-600`(도움말 말풍선: `mouseenter`·`focus`·`mouseleave`·`blur` 로 `.is-visible` 토글, 574·587줄): 보이기·숨기기 자체는 `.model-hint:hover + …` 같은 CSS 로 받을 수 없다. 말풍선 `#model-help` 가 `body` 바로 아래에 있어(index.html:186) 트리거의 형제·자손이 아니고, 위치도 JS 가 정한다(`position:fixed`). 받을 자리는 이미 workspace-controls.css:76-77(`.model-tooltip`·`.is-visible` 의 opacity·transform 전환)에 있다. 옮길 것 없음. 말풍선을 `.model-field` 안으로 옮기면 CSS 만으로 가능하지만 HTML 구조와 `tests/` 의 `is-visible` 검사 10건이 바뀐다 → 묶음 D 판단.
- `generation-controls.js:165`(`blur` 에서 `data-pointer-focus` 제거)와 `:59`(`--stage-ratio` 설정): CSS 로 대체 불가(값 전달). 받는 쪽은 workspace-shell.css:503-507, 516, 526. 그대로 둔다.
- `video-review.js:367-368`(`--video-ratio` 설정·해제): 실제 영상 비율 전달이라 CSS 로 대체 불가. 받는 쪽 workspace-shell.css:366-370.
- `subtitle-input-size.js:22-23`(입력칸 높이를 `scrollHeight` 로 맞춤): CSS `field-sizing: content` 는 Chrome 123 이상이라 Chrome 94 에서 쓸 수 없다. 그대로 둔다. 받는 쪽 workspace-shell.css:56(`resize:none; overflow-y:hidden; min-height:44px`).
- `korean-review.js:110-112`(강조 층의 width·height·transform 을 입력칸 크기·스크롤에 맞춤): width·height 는 CSS 로 받을 수 있다. korean-review.css:7 `.review-backdrop` 을 `top:1px; left:1px; right:1px; bottom:1px`(또는 `inset:1px`)로 바꾸면 `.review-input`(`position:relative`) 안에서 입력칸 안쪽 크기를 따라간다. 단 입력칸에 세로 스크롤바가 생기면 `clientWidth` 가 줄어 줄바꿈 위치가 달라지므로, 스크롤바가 생기지 않는다는 전제(`overflow-y:hidden`, workspace-shell.css:56)가 수정 모드 전체에서 성립하는지 묶음 E 가 확인해야 한다. transform(스크롤 따라가기)은 JS 에 남는다.
- hover·focus 효과를 JS 로 색칠하는 곳은 없다. 색·배경을 `.style.` 로 바꾸는 곳도 없다(CSP 가 인라인 style 을 막는다: workspace-shell.css:344 주석).

다른 묶음이 알아야 할 것:

- (묶음 D, index.html) F-008 로 CSS 파일을 합치거나 나누면 `<link>` 순서가 곧 우선순위다. 지금 순서는 `<script>` 사이에 흩어져 있고(index.html:13-55), workspace-shell.css 가 맨 뒤여야 한다. `?v=` 값도 파일마다 따로다.
- (묶음 D, index.html:123) `class="review-heading-actions view-controls"` 의 `review-heading-actions` 가 F-001 의 원인이다. 클래스를 지우면 보기 칩이 30→36px 로 바뀐다.
- (묶음 D, index.html:93·104) `<select>` 안의 `<button class="select-trigger"><selectedcontent>` 는 Chrome 135 이상의 base-select 용이다. Chrome 94 의 파서가 이 자식을 어떻게 처리하는지는 F-014 (가)와 함께 실기 확인이 필요하다.
- (묶음 D·E) index.html:169 의 `batch-download-wrap` 클래스는 CSS 에 규칙이 없다. JS·테스트가 선택자로 쓰는지는 해당 묶음이 확인한다(이 묶음에서는 CSS 쪽 참조 0건만 확인).
- (묶음 D·E) `queue-view.js:80` 이 `.status` 에 붙이는 클래스는 `completed`·`processing`·`waiting` 뿐이다. 실패한 영상에 상태 배지 색이 따로 없다(`.status.failed` 규칙은 F-002 로 죽어 있고 workspace-shell.css:268-270 에도 failed 가 없다). 의도인지 JS 묶음에서 확인.
- (묶음 I, 테스트) `tests/light-sidebar.spec.cjs:227-235` 가 `--color-success`·`--color-connection`·`--color-workflow-done`·`--color-diff-insert-*`·`--color-progress`·`--color-warning`·`--color-danger` 를 `getPropertyValue` 로 읽고, `theme-polish.spec.cjs:187` 이 `--color-stage-pulse`, `whitebox-frontend.spec.cjs:2298` 이 `::backdrop` 규칙의 `--backdrop-dialog`·`--backdrop-segment` 를 읽는다. 이 토큰은 CSS 에서 덮여 있더라도(`--color-workflow-done` 은 style.css:8 한 곳에서만 쓰이고 그 선언은 덮여 있다) 이름을 지우면 테스트가 깨진다.
- (문서) `docs/UI_THEME_TOKENS_20261029.json` 은 tokens.css 의 사본이다. F-005·F-011·F-012 로 토큰이 바뀌면 같은 커밋에서 맞춘다. DESIGN.md:82 는 F-001 결정에 따라 고친다.

### 묶음 G: 실행·설치 스크립트, 설정, CI, 학습 스크립트

#### 묶음 경계를 넘는 메모

- **앱 내부 이름을 저장소 안 다른 곳이 쓴다(테스트 아님).** `finetuning/scripts/prepare_data.py:21-24` 가 `backend.app.question_generation` 의 `BANNED`·`CHOICES`·`INSTRUCTION`·`LEVELS`·`MIN_CHOICES`·`PIPELINE`·`SAMPLING`·`SCHEMA`·`SYSTEM_PROMPT`·`chapter_lines`·`strip_number`, `analysis_schema.validate_source`, `summary_context.prepare_chapters` 를 import 한다. `realtest.py:22-26` 은 `analysis_model.LlamaTextModel`, `config.Settings`, `question_generation.generate`·`chapter_lines` 를 쓰고 환경 변수 `SUBTITLE_QUESTION_LORA=off` 에 기댄다. C2 묶음에서 이 이름을 바꾸거나 "참조 0건"으로 판단하기 전에 `finetuning/scripts` 를 검색해야 한다(이름은 모두 지금 존재함: question_generation.py:55-102, 135, 158, 270).
- **설치 스크립트가 쓰는 앱 상수.** `prepare_analysis.py:27-30` → `analysis_embedding.HARRIER_HASHES·HARRIER_REPO·HARRIER_REVISION`, `analysis_model.TEXT_MODEL_ENV·LlamaTextModel`, `analysis_model_spec.DEFAULT_SPEC·MODEL_SPECS·RUNTIME_BYTES·RUNTIME_FILE·RUNTIME_SHA·RUNTIME_TAG`. `prepare_gpu.py:36-37` → `compute_device.gpu_info·torch_cuda_build·DEVICE_ENV`, `analysis_model_spec.CUDA_RUNTIME_FILES`. `download_models.py:31` → `config.REQUIRED_MODEL_FILES·VOCABULARY_FILES`. `run_windows.py:477, 666-667` → `code_version.code_version`, `compute_device.detect`, `main.create_app(shutdown_callback=, waveform_backfill=)`.
- **경로 글자가 설치 쪽과 앱 쪽에 따로 있다.** `tools/llama`: prepare_analysis.py:99 ↔ backend/app/analysis_model.py:123. `tools/llama-cuda`: prepare_gpu.py:58 ↔ backend/app/compute_device.py:144. `tools/ffmpeg`: prepare_ffmpeg.py:64 ↔ `config.Settings.ffmpeg`. 한쪽만 바꾸면 "받았는데 못 찾음"이 된다. 상수 하나로 묶을지는 A1·C1 묶음과 함께 본다.
- **허용 Host 목록 중복.** run_windows.py:153 `"localhost,127.0.0.1,[::1]"` ↔ backend/app/config.py:93 기본값(여기에 `testserver` 추가).
- **`download_models.sha256` ↔ `file_safety.sha256_file`** (G-003): 상대 파일 backend/app/file_safety.py:78-84.
- **이름과 실제 역할.** `run_windows.py`·`windows_environment.py`·`requirements-windows.txt`·폴더 `bangul-subtitle-windows` 는 Rocky 에서도 그대로 쓰인다(start_linux.sh:78-80, 122). 이름을 바꾸면 bat·sh·테스트·문서 수십 곳이 따라 바뀌므로 권하지 않는다. 기록만 남긴다.
- **프런트 문구가 가리키는 bat.** frontend/generation-controls.js:282 "download_models.bat으로 준비해주세요", backend/app/analysis_model.py:196, 228 "prepare_analysis.bat(Linux: start_linux.sh)". G-014·G-015 로 bat 를 없애거나 이름을 바꾸면 이 문구와 `tests/test_whitebox_core_analysis.py:225-227` 이 함께 바뀐다.
- **`tests/playwright.config.cjs:5` 주석 "화면 전체 화이트박스(52건)".** 18개 spec 은 모두 어느 project 에 든다(design 7, ui 3, whitebox 6, frontend 1, batch 1). 건수 주석이 지금도 맞는지는 I1 묶음이 확인한다(`whitebox-frontend.spec.cjs` 에서 줄 첫머리 `test(` 는 33건이지만 양 테마 반복 여부는 보지 않았다).
- **문서 불일치(코드 아님).** docs/REFACTORING.md:73 의 보류 항목 "setup/start bat의 Python 후보 목록"은 2026-11-16 변경으로 대상이 없어졌다(G-006). ENGINEERING:657-658 의 검사 명령은 G-001 과 함께 고친다.

### 묶음 H1a: Python 테스트: 목차·요약·문제

#### 묶음 경계를 넘는 메모

### 테스트에 묶여 있는 백엔드 이름 목록 (리팩토링 위험도 판단용)

이름을 바꾸거나 호출 형태를 바꾸면 이 묶음의 테스트가 깨지는 것들이다. **굵은 것**은 비공개 이름·내부 호출 형태·문자열 patch 다.

- `backend/app/analysis_service.py` (`Analyses`)
  - **`_update`** (test_analysis_execution.py:85·94), **모듈 전역 `analyze`·`assemble`**(문자열 patch `'backend.app.analysis_service.analyze'`·`'...assemble'`, test_analysis_execution.py:92-93), **`analyze(source, model, check, phase=, save=)` 와 `assemble(source, payload, run, identity, metrics)` 의 인자 모양**(59·71줄 대역 서명), **단계 기록 순서**(102줄)
  - 생성자 `Analyses(store, settings, worker, factory)` 의 위치 인자 순서(test_analysis_default.py:115, test_analysis_execution.py:36, test_analysis_requests.py:82)
  - 메서드 `recover(job_id=None, enqueue=)`·`execute`·`request`·`cancel`·`pause`·`status`·`close`, 속성 `model`
  - 오류 문구 `'고정 입력 또는 분석 설정이 변경되었습니다. 다시 요청해주세요.'`(test_analysis_execution.py:133)
- `backend/app/derived_runs.py` (`RunService`): 속성 `active`·`notified`(test_analysis_execution.py:108-109), `paused`(test_analysis_requests.py:202, test_summary.py:511), `stopping`(test_analysis_requests.py:177, test_summary.py:488)
- `backend/app/analysis_model.py` (`LlamaTextModel`)
  - **`_launch(binary, gpu_layers, check)`**, **`_completion_body(prompt, schema, sampling, system_prompt)`**, **`_await_server`**(test_analysis_model.py:234-239)
  - **import 자리 patch**: `backend.app.analysis_model.subprocess.Popen`, `backend.app.analysis_model.socket.socket`(test_analysis_model.py:188·214-215·233-234·325), **`backend.app.analysis_model.os` 통째 교체**(test_summary_roles.py:70), `backend.app.analysis_model.LlamaTextModel`(test_analysis_default.py:66, `prepare_analysis.check` 가 호출 시점에 가져온다는 가정)
  - `request(path, payload=None, timeout=30)` 를 `FakeModel` 이 덮어쓰고 요청 경로 순서 `/apply-template` → `/tokenize` → `/v1/chat/completions` 를 고정(test_analysis_model.py:65-71·111-112)
  - 속성 `model`·`binary`·`process`·`deadline`·`spec`·`identity`·`metrics`·`embedding`·`question_lora`·`question_lora_sha`, 메서드 `start`·`readiness`·`close`·`generate`·`generate_summary`·`token_count`·`summary_prompt_tokens`
  - 실행 인자 `--reasoning`·`--reasoning-budget`·`--lora`·`--lora-init-without-apply`, 환경 변수 `SUBTITLE_QUESTION_LORA`, 상수 `IDENTITY`, 인자 `spec=`·`model_env=`
- `backend/app/analysis_model_spec.py`: `DEFAULT_SPEC`·`SUMMARY_SPEC`·`MODEL_SPECS`, 필드 `filename`·`sha256`·`revision`·`base_model`·`spec_id`·`identity`·`expected_bytes`·`seed`·`temperature`·`top_p`·`top_k`·`presence_penalty`·`context_tokens`·`max_output_tokens`·`source_token_budget`, `fingerprint(threads)`
- `backend/app/analysis_anchor.py`
  - **`_refine(plans, chunks, words, caller, settings)`**(test_analysis_topics.py:331·342), **`_Caller(model, check)`·`.ask(template, fields, variable, schema)`·`.truncated`**(397-404줄, 대역 `Caller.ask` 서명은 337줄)
  - `compress_text`·`split_chunks(..., fits=)`·`join_words`·`plan_chapters(words, duration, model, check, signal=, settings=, report=)`·`report['truncated_calls']`·`words_from_cues`·`find_anchor`·`apply_anchors`·`snap_to_cues`·`plan_schema`·`REFINE_SCHEMA`·`ANCHOR_CHARS`·`AnchorSettings` 필드(`min_boundary_gap_sec`·`min_chunk_gap_sec`·`rebalance_*`·`fuzzy_threshold`·`chunk_chars`·`max_chunks`·`compress_step_sec`)·`Word`
  - 모델 대역이 갖춰야 하는 속성 `anchor_settings`·`embedding.encode(texts, check)`·`embedding.metrics`·`embedding.fingerprint`
  - 프롬프트 표지(지문 계약과 겹침): `[전사 텍스트]\n`·`[구간 텍스트]\n`·`[임베딩 경계 후보`·`[조각별 분석 결과]`·`anchor_text`, 스키마 키 `segments`·`title`·`merge`
- `backend/app/analysis_embedding.py` (`HarrierEmbedding`): 속성 `max_tokens`·`batch_size`·`tokenizer`·`model`·`path`, `readiness`·`start`·`encode`, `HARRIER_FILES`·`HARRIER_REVISION`·`last_token_pool`, **로딩이 `transformers.AutoModel.from_pretrained` 라는 것**(test_analysis_embedding.py:98)
- `backend/app/worker.py` (`Worker`): **`_recover_safely`**(test_summary_roles.py:47), `Worker(None, settings)` 2인자 생성, 속성 `analyses`·`summaries`·`fault`·`queue`·`stop_event`, **큐 항목 `('summary', id)` 와 종료 신호 `None`**(45-46줄), `run`·`submit_summary`(test_summary.py:626)·`submit_analysis`·`ensure_available`(대역 서명, test_analysis_requests.py:56-60)
- `backend/app/summary_service.py` (`Summaries`): 생성자 `Summaries(store, worker, model, auto_enabled=)` 와 **생성 시점에 옛 설정 pending 요청을 바꾸는 부수 효과**(test_summary_roles.py:94-103), **`update(run_id, state='completed', ...)` 게시 호출 형태**(test_summary.py:530-538), `recover(enqueue=)`·`execute`·`request`·`cancel`·`pause`·`close`·`status`·`storage_failed`
- `backend/app/summary_generation.py`: `generate(sample, model, check, phase=, chapters=, save=, checkpoint=)`·`sentence_count`·`fingerprint`·`PIPELINE`, diagnostics 키(`generation_calls`·`mode`·`group_count`·`chapter_hash`), 프롬프트 표지 `[구간별 분석 결과 (제목 + 요약)]\n`·`\n\n전체 영상 길이`(summary_fixtures.py:27)·`[부분 요약 (시간 순서)]`, "한도 약 6,400 토큰" 가정(test_summary.py:103)
- `backend/app/question_generation.py`: **`to_aihub`**(mock.patch.object, test_questions.py:410-412), **`NEGATIVE`**(300·302줄), `SCHEMA`·`generate`·`rule_reasons`·`shuffle_choices`·`solve_reason`, diagnostics 키, 프롬프트 표지 `[n] ` 줄·`[보기]`·`[자막]\n`
- `backend/app/main.py`: `create_app(settings, model_factory=, analysis_factory=, summary_factory=, summary_auto_enabled=)`, `app.state.store`·`analyses`·`summaries`·`questions`·`worker`·`resetter`(`.manifest`)·`batch_downloads`(`.queue`)
- `backend/app/analysis_compat.py`·`analysis_topics.py`·`analysis_schema.py`·`analysis_exports.py`·`analysis_validation.py`·`summary_style.py`: 공개 함수 이름만(`assemble`·`km101`·`validate_result`·`analyze`·`fingerprint`·`ANALYSIS_KIND`·`PIPELINE_V2`·`capture_source`·`validate_source`·`snapshot_hash`·`source_hash`·`render_*_scripts`·`ensure_request_schema`·`clock_ms`·`QuestionAnswerEntry`·`SourceContractError`·`export_files`·`safe_stem`·`numbers`·`check_evidence`·`tidy`·`clip_sentences`)
- `backend/app/store.py`: `register`·`start(batch, 'turbo', subtitles_only=/skip_summary=/make_questions=)`·`complete`·`finish_batch`·`save`·`result`·`job`·`batch`·`update_job`·`request_stop`·`connection`. 테스트가 SQL 로 직접 읽고 고치는 열: `jobs(batch_id, position, state, revision)`, `batches(state)`, `segments(end, sequence)`, `analysis_runs(state, phase, progress, result, checkpoint, pipeline, config_fingerprint, identity, analysis_revision, error, error_code)`, `analysis_requests(state, blocked_reason, snapshot_hash, source_snapshot, config_fingerprint)`, `summary_runs(state, config_fingerprint, checkpoint, source_snapshot, snapshot_hash, summary_revision, source_revision, error)`, `question_runs`, `reset_intents(batch_id, state, content)`
- 앱 루트 `prepare_analysis.py`: `ROOT`·`fetch`·**모듈 속성 `zipfile`**(`prepare_analysis.zipfile.ZipFile`)·`prepare_embedding`·`HARRIER_HASHES`·`MODEL_FILE`(테스트 전용, H1a-007)·`prepare`·`check`, **`huggingface_hub` 를 함수 안에서 import 한다는 것**(`sys.modules` 교체, test_analysis_default.py:80)
- 소스 글자를 읽는 검사: `start_windows.bat` 에 `prepare_analysis.py --check` 문자열(test_analysis_default.py:57-59)
- `tests/run_analysis_quality.py`: `EvaluationManifest`·`evaluate(manifest, sources, model_factory=)`·`load_manifest`·`own_workspace`

### 그 밖의 메모

- 영상 등록 준비(`store.register([dict(...)])` → `start` → `complete` → `finish_batch`)는 이 묶음만이 아니라 tests 전체에 퍼져 있다. `\.finish_batch\(` 가 25개 파일 37곳, `\.register\(\[` 가 36개 파일 53곳, `TestClient\(create_app\(` 가 19개 파일 28곳이다(H1b·whitebox 묶음 포함). 공용 도우미를 만든다면 묶음을 넘어 한 번에 정해야 한다. 이 묶음 안 위치: test_analysis.py:90-104·388-397, test_analysis_compat.py:53-60, test_analysis_default.py:119-127, test_analysis_execution.py:38-46, test_analysis_requests.py:69-77, test_questions.py:381-386, test_summary.py:205-212·290-294·306-310.
- `tests/test_whitebox_core_analysis.py:39-40` 이 `test_analysis_projection.ProjectionTests().fixture(...)` 를 인스턴스로 만들어 부른다. `test_analysis_projection.py` 머리말에는 "다른 테스트가 import 하는 이름" 안내가 없다(H1a-004 를 할 때 깨지기 쉽다).
- 검사 빈틈(제품 쪽, 고칠 목록 아님): `backend/app/analysis_embedding.py:78` `ValueError('invalid Harrier batch/token limit')` 경로를 부르는 테스트가 없다(`invalid Harrier` 를 tests 에서 검색 → 0건). test_analysis_embedding.py 의 이름·docstring 이 말하는 "잘못된 값이면 ValueError" 검사가 실제로는 없다는 뜻이다.
- `backend/app/main.py:169·181` 은 아직 `model_env='SUBTITLE_ANALYSIS_MODEL'`·`'SUBTITLE_SUMMARY_MODEL'` 을 넘긴다(test_summary_roles.py:71-72 도 같은 값). ENGINEERING 8.5 4단계는 "별칭 기본값 제거, 테스트가 명시적으로 넘기는 model_env 는 그대로"라고만 적어, 제품 쪽 호출이 의도인지는 `main.py` 담당 묶음에서 확인이 필요하다. `analysis_model.py:120` 때문에 `model_env` 가 `SUBTITLE_TEXT_MODEL` 이 아니면 문제 생성 LoRA 가 붙지 않는다.
- `tests/summary_fixtures.py` 는 요약 응답 대역 `answer` 하나만 가진 59줄 파일이다. H1a-001·002 의 공용 대역·기반 클래스를 받을 자리로 쓸 수 있지만 이름이 요약 전용이라, 목차 대역까지 넣으려면 이름을 정해야 한다.

### 묶음 H1b: Python 테스트: 그 밖의 단위 검사

#### 묶음 경계를 넘는 메모

### 특성화 fixture 가 고정하는 것
- `tests/fixtures/behavior_baseline.json`(test_behavior_baseline.py): 커밋 b69106b 기준. 자막 내보내기 바이트(형식 × 인코딩, base64)와 미리보기 라벨, 다운로드 파일 이름·`safe_stem`·ZIP 안 이름 충돌 번호, **API 라우트 목록과 등록 순서**, `StartBody`·`SaveBody` JSON 스키마. 라우트 등록을 `*_routes.py` 사이에서 옮기면 순서가 달라져 실패한다(test_behavior_baseline.py:62-81 은 뒤에 더한 경로의 끼워 넣는 위치까지 고정한다).
- `tests/fixtures/worker_pipeline_baseline.json`(test_worker_pipeline_contract.py): Worker 가 영상 하나를 처리하는 **호출 순서**(`require_audio` → `manager` → `open`(추론 옵션 포함) → `phase model_loading` → `load`(모델 이름·repo) → `phase audio_analysis` → `transcribe` → `phase saving` → `complete` → `cleanup` → `finish_batch`), 중지·체크포인트 오류·옛 반복자 경로의 순서, 최종 `state`·`error`·`processed`·`progress`·인식 원본. `Worker._process_job`·`batch` 의 단계 순서를 바꾸면 실패한다.
- `tests/fixtures/batch_plan_baseline.json`(test_file_contracts.py): 일괄 TXT ZIP 계획의 `plan_key`(해시), `archive_filename`, 파일 순서·이름(`영상2_ko.txt`·`영상2_2_ko.txt`), 제외 목록과 사유 문구, 저장 뒤 `revision`·`plan_key` 변화.

### 테스트에 묶인 제품 코드 이름 (리팩토링 위험도 판단용)
문자열 patch 대상(이름·위치가 바뀌면 patch 가 듣지 않는다):
- `backend.app.checkpoints.checkpoint_manager`, `backend.app.checkpoints.Checkpoints`, `backend.app.checkpoints.safe_directory`, `backend.app.checkpoints.sha256_file`
- `backend.app.worker.require_audio_track`
- `backend.app.store.segment_subtitles`, `backend.app.store.time.time`
- `backend.app.segmentation.regroup`, `backend.app.adaptive_segmentation.adaptive_regroup`, `backend.app.subtitle_reflow.readable_regroup`, `backend.app.subtitle_reflow._language`
- `backend.app.clip_retry.decode_clip`
- `backend.app.recognition_model.create_whisper_model`, `faster_whisper.WhisperModel`, `faster_whisper.vad.get_speech_timestamps`
- `backend.app.media_probe.av.open`
- `backend.app.waveforms.child_command`, `backend.app.waveforms.subprocess.Popen`, `backend.app.waveforms.BACKFILL_SCAN_SECONDS`, `BACKFILL_RETRY_SECONDS`
- `backend.app.analysis_model.subprocess.Popen`, `backend.app.analysis_model.socket.socket`
- `backend.app.workflow_status.snapshot`, `backend.app.stage_times.time.time`
- `backend.app.main.code_version`, `backend.app.code_version.code_version`, `code_version.PACKAGE`
- `backend.app.reset_jobs.Path.rename`, `backend.app.reset_jobs.time.sleep`
- `upload_routes.probe`, `upload_routes.check_space`(`patch.object`), `analysis_service.fingerprint`, `config.ROOT`, `config.sys.platform`

비공개·내부 속성 직접 사용:
- Worker: `_process_job`, `_dispatch`, `_resume_idle_work`, `_recover_operation`, `_recover_safely`, `_drop_speech_model`, `inline_operation`, `fault`, `queue`(`join`·`empty`·`get`·`put`), `stop_event`, `model`, `model_name`, `model_device`, `analyses`·`summaries` 대입, `set_phase(job_id, name, progress, heard)` 시그니처, `load_model(name, repo)`, `inference_options`(정적), `speech_gpu_failed`, `health`, `progress_snapshot`, `batch`, `run`, `submit_batch`, `submit_clip_retry`, `ensure_available`, 모듈 상수 `JOB_BATCH`
- Checkpoints: `open(job, options, create=)`, `read`, `write`, `prepare`, `identity`, `transcribe(model, job, options, check, phase, payload=)`, `validate_raw`, `cleanup_completed`, `root`, payload 키(`status`·`cursor`·`raw`·`prompt`·`chunks`·`original_boundary`·`audio_sha256`·`samples`·`identity.prompt_policy`)
- Store: `_result`, `analysis_registration`, `model_metadata_dir`, 그리고 SQL 로 직접 읽고 쓰는 표·열: `jobs`(state·started·segmentation_mode·duration), `batches`(subtitles_only·skip_summary·created·queued_at·history_deleted_at·state), `inference_checkpoints`(job_id·content·digest, 열 순서 3개), `recognition_originals`(열 순서 2개), `analysis_requests`(state·blocked_reason), `analysis_runs`(INSERT 열 목록), `summary_runs`(state·checkpoint), `renders`, `revisions`, `segments`. `store_schema.SCHEMA`·`ADDED_COLUMNS`
- compute_device: `_state`, `reset`, `gpu_info`, `torch_cuda_build`, `preload_cublas`, `llama_gpu_runtime`, `cublas_libraries`, 상수 `DEVICE_ENV`·`GPU_RUNTIME_ENV`·`NO_GPU`·`FORCED_CPU`·`NO_CUDA_TORCH`·`ENGINES`
- HarrierEmbedding: `_move_to_gpu`, `tokenizer`, `model`, `device`, `start`, `encode`. LlamaTextModel: `_generate_once`, `_record_memory`, `request`, `close`, `process`, `binary`, `model`, `device`, `metrics`, 명령줄 `-ngl`·`-c`
- Analyses: `_validated_source`, `model.readiness`·`generate`·`start`·`close`. Summaries: `execute`, `model`
- Waveforms: `active`, `lock`, `cache`, `thread`, `background_active`, `closing`. BatchDownloads: `__new__` 로 `__init__` 건너뛰기, `store`, `tasks`(`_leases` 키), `lock`
- `app.state`: `store`, `worker`, `analyses`, `summaries`, `batch_downloads`, `waveforms`, `ffmpeg`, `shutdown_requested`. `/api/uploads` 엔드포인트 함수의 인자 이름 `files`·`relative_paths`·`batch_id`(test_file_contracts.py:64-71 이 직접 부른다)
- run_windows(G 묶음): `ROOT`·`STATE`·`WORKSPACE`·`HOST`·`PORTS`·`LOG_MAX_BYTES`, `prepare_term_dictionary`, `configure_environment`, `find_running_app`, `find_port`, `app_config`, `app_json`, `stop_server`, `rotate_log`, `kill_children_with_server`, `own_server_port`, `port_free`, `write_log`, `replace_stale_app`, `launcher_lock`, `wait_for_existing_app`, `run_locked`, `use_existing_app`, `main`, 명령줄 `--serve <포트>`
- download_models(G): `HUB`·`ROOT`·`MANIFEST`·`RANGE_DOWNLOAD_MIN_BYTES`·`RANGE_BLOCK_BYTES`·`RETRY_SECONDS`·`ATTEMPTS`, `fetch_verified`, `download`, 파일 이름 `*.part`·`*.part.ranges`·`source.json`
- prepare_ffmpeg(G): `ROOT`·`BUILDS`·`FONT`, `fetch_verified`, `ready`, `prepare`, `main`, `current_platform`. prepare_gpu(G): `ROOT`, `stream_command`, `VERIFIED_FILE`, `needed`, `main`, `install_torch`, `disk_shortage`, `runtime_ready`, `install_runtime`, `runtime_folder`, `CUDA_RUNTIME_FILES`, `fetch`, `CUDA_TORCH`, `CPU_TORCH`. windows_environment(G): `VERIFIED_FILE`, `environment_issues`, `install`, `stream_command`, `fingerprint`, `verified`, `main`

### 다른 묶음 파일에 대한 메모
- H2b `test_whitebox_core_checkpoints.py:285-288 test_invalid_audio_shape_or_cursor` 는 H1b `test_checkpoint_transcribe_paths.py:133-145`(float64·2차원·음수 커서·초과 커서 + 모델 호출 0·쓰기 0)의 부분집합이다. 같은 파일 `296-298 test_validate_raw_rejects_overlap` 도 자기 파일 136줄과 H1b 313줄이 덮는다. `274-283 test_unsafe_window_boundary_is_not_persisted` 는 H1b 221-231 과 입력 두 건이 같지만 한쪽은 실제 DB, 한쪽은 generator close 를 봐서 서로 보완한다.
- H2b `test_whitebox_core_worker.py:173-175 test_inactive_model_rejected` 는 H1b `test_turbo_only.py:37-38`(같은 호출, 이름 3개)의 부분집합이다.
- H2b `test_whitebox_core_worker.py:25-47 WorkerFixture`, `test_whitebox_core_checkpoints.py:29-50 StoreFixture` 가 H1b-004 의 공용 헬퍼 후보다.
- 제품 주석이 낡았다(A1·B1 묶음): `backend/app/media_probe.py:109` "테스트가 main.probe 를 patch 한다", `backend/app/upload_guard.py:57` "테스트가 main.check_space 를 patch 하므로". tests 에서 `main\.probe|main\.check_space` 검색 0건이고 지금은 `upload_routes.probe`·`upload_routes.check_space` 를 patch 한다(test_file_contracts.py:76·107).
- H1b-020 의 줄 이음이 사라진 `with` 는 다른 묶음에도 있다: test_analysis_default.py:66·80(H1a), test_whitebox_core_main.py:275, test_whitebox_core_worker.py:335(H2b).
- ruff 설정(pyproject.toml:19)은 `tests/run_*.py` 에만 E402 를 풀어 준다. H1b-003 을 고치면 test 파일의 `# noqa: E402` 13줄이 없어진다.

### 묶음 H2a: Python 테스트: 화이트박스(업로드·텍스트·사전)

#### 묶음 경계를 넘는 메모

### 다른 묶음 파일과 겹치는 것
- **앱 fixture 복사(H2a-010):** `tests/test_history.py:28-38`, `test_checkpoint_routes.py:28-36`, `test_stale_server.py:40-46`, `test_whitebox_core_main.py:34-45`, `test_whitebox_core_summary.py:76-83`, `test_file_contracts.py:55-62` 등 15개 파일에 같은 6줄. `X-Workspace-Token` 헤더 만들기는 9개 파일.
- **빈 Python 패키지:** `tests/support/__init__.py`(H2b)는 docstring 한 줄뿐이고 Python import 0건(`from support|import support` 검색). 같은 폴더의 `server.cjs`·`still-transitions.cjs`만 쓰인다. 지우거나 공용 `AppCase`의 자리로 쓴다.
- **같은 이름의 테스트 클래스:** `UploadRouteTests`·`BatchRouteTests`가 `test_whitebox_batch_upload.py`(1656, 632)와 `test_whitebox_core_main.py`(238, 293)에 각각 있다. 내용은 다르다(중복 아님). 업로드 경로 검사가 두 파일에 나뉘어 있으므로 H2a-018 분할 때 한쪽으로 모을 후보다.
- **부분 겹침(지울 만큼은 아님):** 요청 전체 용량 초과 413 한 줄이 batch_upload:1678-1680 과 `test_whitebox_core_main.py:253-254`에 있다. `export_text` 오류 3건(text:296-302, 319-320)은 `test_behavior_baseline.py:46-59`가 문구·상태 코드까지 더 엄격하게 본다. 둘 다 메서드의 일부라 그대로 둔다.
- **느슨한 단언(H2b 쪽):** `test_whitebox_core_main.py:398-401`은 사전 후보·등록 경로를 `assertIn(status, (200, 409, 503))`로만 본다. 같은 경로의 정확한 검사는 `test_whitebox_dictionary.py:515-664`에 있다.
- **재배치 입력 헬퍼:** `test_readable_cues.py:39-54`(H1b) `fragments()`·`timed()`와 text 파일의 낱말 목록(H2a-008)은 목적이 같지만 값이 달라 합치지 않는다.
- **보이지 않는 문자(B2 쪽):** `backend/app/korean_review.py:29` `INVISIBLE_CHARACTERS = {ord('<U+200B>'): None, ord('<U+2060>'): None, ord('<U+FEFF>'): None}`도 소스에 보이지 않는 문자가 그대로 있다(H2a-011 과 같은 문제, 제품 코드).
- **문서(묶음 밖):** docs/WHITE_BOX_TEST_PLAN.md:31 의 text 파일 대상 설명에 지워진 모듈 `summary_source`·`analysis_legacy`가 남아 있다(문서 스스로 "리팩토링 전 구조"라고 밝힌 절이다).

### 테스트가 묶여 있는 제품 코드 이름 (바꾸면 이 묶음의 테스트가 깨진다)

**test_whitebox_batch_upload.py**
- `backend/app/batch_download.py`
  - 모듈 이름: `export_text`(`patch.object(bd, 'export_text')` 779), `Path`(`patch('backend.app.batch_download.Path.is_file')` 1256)
  - `BatchDownloads` 속성: `tasks`, `queue`, `lock`, `stopping`, `thread`, `root`
  - 비공개 메서드: `_build`, `_snapshot`, `_update`, `_check`, `_render`, `_run`, `_remove_orphans`, `_delete_folder`, `_cleanup_task`
  - 작업 dict 키: `_leases`, `_folder`, `_cancel`, `expires`, `state`, `files`, `reused`, `render_completed`, `cleanup_error`, `batch_id`
  - 파일 이름: `download.zip`, `.batch-export`, `<작업 ID>.caption`, `subtitled.mp4`
  - 상태 문자열: `queued`·`preparing`·`rendering`·`zipping`·`ready`·`downloaded`·`cancelled`·`failed`·`expired`
- `backend/app/upload_guard.py`: `UploadGuard.lock`, 모듈 전역 `check_space(path, reserve, additional=0)`(`patch('backend.app.upload_guard.check_space')` 502·511: 호출 횟수 "네 번째부터 실패"에도 묶임)
- `backend/app/upload_storage.py`: `UploadStorage.discard`, `.batch_folder`, `.cleanup(keep_files=)`, 생성자 `existing_batch=`
- `backend/app/reset_jobs.py`: `ResetJobs.trash`·`.waveforms`·`.manifest`·`.plan`·`.reset`·`.finish`·`.recover`·`.intent`·`.validate_path`, 모듈 전역 `safe_directory`(1614·1620), `time`(`patch('backend.app.reset_jobs.time.sleep')` 1306·1325), intent JSON 키 `trash_id`·`entries[].path`, intent 상태 `moving`·`purging`·`done`, `Path.rename`으로 옮긴다는 사실(1306·1325)
- `backend/app/file_safety.py`: `Path.is_symlink`·`Path.is_junction`·`Path.stat`을 부른다는 사실(259-266, 1462-1474)
- `app.state`: `store`, `batch_downloads`, `resetter`, `worker`, `ffmpeg`, `shutdown_requested`, `waveforms`, `analyses`(`.auto_enabled`), `store.analysis_registration`, `worker.submit_render(rid, content, cancel, max_bytes, reserve)`, `worker.queue`, `app.user_middleware`
- 라우트 함수를 경로로 찾아 직접 호출: `/api/batches/{batch_id}/events`, `/api/batch-downloads/{download_id}/file`(인자 순서 `(id, request)`), 응답의 `body_iterator`·`background`
- `Store`: `connection()`, `register(entries, new_batch_id=)`, `start`, `complete`, `request_stop`, `finish_batch`, `update_render`, `create_render`, `result`, `save`, `job`, `batch`
- SQL: `jobs`(id, state, revision, path, batch_id), `batches`(id, state, history_deleted_at), `renders`(열 순서 7개: H2a-004), `analysis_runs`·`summary_runs`·`analysis_requests`(id, job_id, state)
- `Settings`: `uploads`, `outputs`, `data`, `batch_max_bytes`, `batch_reserve_bytes`, `upload_max_bytes`, `upload_reserve_bytes`, `max_file_bytes`

**test_whitebox_text.py**
- `backend/app/segmentation.py`: `_atoms`; patch 문자열 `'backend.app.adaptive_segmentation.adaptive_regroup'`·`'backend.app.subtitle_reflow.readable_regroup'`(394-395: `segment_subtitles`가 호출 시점에 그 모듈에서 이름을 찾는다는 사실)
- `backend/app/adaptive_segmentation.py`: `_language`, `_dialogue_marker`, 모듈 속성 `language`(= sentence_segmentation, `ad.language.kiwi_analyzer` 670)
- `backend/app/sentence_segmentation.py`: `kiwi_analyzer`(1116·1130)
- `backend/app/subtitle_reflow.py`: `_hard_boundary`, `_speaker_boundary`, `_countdown_indices`, `_atoms`, `_cue`, `_boundaries`, `_partition`, 모듈 전역 `MAX_BLOCK_CHARS`·`quality`·`validate_candidate`·`validate_timeline`(patch 대상), atom dict 키 `lo`·`hi`·`source`, 경계 dict 키 `cost`·`terminal`·`protected`·`hard`와 비용 숫자, report 키(`status`·`decisions[].action/reason/error/source_indices`·`fragmented_output_count`·`point_word_times`·`duration_checked`·`after`), 오류 문구 `'Reading speed would worsen'`·`'Long subtitle limits would worsen'`
- `backend/app/diagnostics.py`: `ErrorLog.MAX_BYTES`, 백업 이름 `.1`~`.3`, 로거 이름 `'uvicorn.error'`, 로그 문구 `summary_diagnostic_write_failed`, `exception_frames` 기본 limit 8
- `backend/app/segment_edits.py`: 모듈 전역 `len`(H2a-009), `current_segments`·`normalize_structure` 시그니처, 표 `jobs(id, revision, state, duration)`·`segments`·`revisions(job_id, revision, content)`
- `backend/app/summary_context.py`: 표 `analysis_runs(job_id, state, analysis_revision, result, source_revision)`, 결과 키 `_source_revision`
- `backend/app/subtitle_reflow_preview.py`: store 가 `connection()`·`preview(job_id, revision, changes, segments=None)`만 있으면 된다는 사실, 표 `jobs(id, duration)`·`recognition_originals(job_id, content)`, 결과 키 `_changed`
- 자기 파일·메서드 이름: 148줄 정규식 `test_whitebox_text\.py:\d+ test_describe`

**test_whitebox_dictionary.py**
- `backend/app/term_dictionary.py`: 모듈이 import 한 이름 `csv`·`uuid`·`tempfile`·`os`(`td.csv.DictReader` 66, `td.uuid.uuid4` 284, `td.tempfile.NamedTemporaryFile` 292, `td.os.replace` 300·306), `DEFAULT_PATH`, `TermDictionary.path`·`.entries`(튜플 0번이 교정어)·`.digest`(추가 뒤 None)·`.load()`·`.inspect()`·`.append_pairs()`, 임시 파일 이름 `.terms-*.tmp`, 백업 폴더 `backups/`, `Path.read_bytes`·`Path.unlink`를 부른다는 사실(262, 274, 307)
- `backend/app/korean_review.py`: `KoreanReview.lock`·`.cache`(문장을 키로 하는 순서 있는 dict)·`.dictionary`·`.analyze`·`.review`
- `backend/app/dictionary_learning.py`: `DictionaryLearning.review`·`.saved_edits(store, job_id, revision, excluded)`·`.candidates`·`.register`
- 환경 변수 `SUBTITLE_TERM_DICTIONARY`(461)
- `Store`: `register`, `start(bid, 'turbo', interval_seconds=10)`, `complete`, `finish_batch`, `segments`, `connection`; SQL `jobs.state`, `revisions(job_id, revision)`

### 묶음 H2b: Python 테스트: 화이트박스 core, 합성 서버·측정 스크립트

#### 묶음 경계를 넘는 메모

### 다른 묶음 파일과 함께 고쳐야 하는 것
- H2b-004: `tests/web_design.spec.cjs:409-417`(I2)이 `/api/qa/shutdown` 의 유일한 호출자다.
- H2b-005·H2b-001: `tests/support/server.cjs:32-75`(I2)의 `startServer`·`stopServer` 가 합성 서버의 인자 순서(`--serve <dir> <port>`)와 종료 방식(`proc.kill()`)을 정한다. `stopServer` 는 python 프로세스만 죽이므로, whitebox-batch 에서 서버가 띄운 FFmpeg 자식은 렌더가 끝날 때까지 남을 수 있다(합성 영상이 60초·160x90 이라 짧다).
- H2b-010: `backend/app/instance_lock.py:28-59` 와 `tests/test_analysis_model.py:335-343`.
- H2b-013: `tests/test_server_shutdown.py:63`(단언 한 줄 추가), `tests/test_turbo_only.py:27-38`(남는 쪽).
- H2b-016: `tests/test_checkpoint_transcribe_paths.py:25-57`, `tests/test_clip_retry.py:29-57`, `tests/test_checkpoint_routes.py:240-267`.
- 다른 묶음 파일의 낡은 설명: `tests/test_summary.py:27` "PipelineModel (run_summary_quality)" → run_summary_quality 는 test_summary 를 import 하지 않는다. `tests/test_analysis_topics.py:20` 의 import 목록은 맞다. `tests/README.md:21` 의 수동 도구 목록에 run_pipeline_timing·run_gpu_check 가 없다.
- `backend/app/main.py:143-144, 169, 181` 이 `SUBTITLE_ANALYSIS_MODEL`·`SUBTITLE_SUMMARY_MODEL` 을 `model_env` 로 쓰고 run_summary_cpu.py:97·run_summary_quality.py:133 도 같은 이름을 넘긴다. 8.5 4단계가 없앤 것은 이 별칭의 기본값이므로 이름 자체는 살아 있다.

### 이 묶음의 테스트·스크립트가 묶여 있는 제품 코드 이름 (리팩토링에서 바꾸면 함께 고쳐야 한다)
- **worker.py `Worker`**
  - 비공개 메서드: `_recover_operation`, `_recover_safely`, `_finish_video`, `_process_job`, `_dispatch`, `_drop_speech_model`(run_gpu_check.py:62)
  - 속성: `recovering`, `fault`, `inline_operation`, `activity[job_id]['heard'|'heard_epoch'|'processing_phase']`, `process`, `model`, `model_name`, `model_device`, `model_factory`, `queue`(get/empty/task_done/put 만 가진 대역으로 교체), `stop_event`, `analyses`, `summaries`, `clip_retries`
  - 큐 항목 모양: `('analysis', id)`, `('summary', id)`, `('clip_retry', id)`, `('batch', id)`, `('render', id, srt, None, None, 0)`
  - 모듈 이름: `worker_module.JOB_SUMMARY`, `HEARD_TAIL`, `worker_module.subprocess.Popen`, `worker_module.os.name`
  - patch 문자열: `'backend.app.worker.require_audio_track'`, `'backend.app.checkpoints.checkpoint_manager'`, `'backend.app.recognition_model.create_whisper_model'`, `'backend.app.file_safety.regular_media_file'`
  - 문구: 로그 `'cleanup failed'`, 오류 `'저장하지 못해'`·`'FFmpeg 실행 파일이 없습니다.'`·`'취소'`·`'용량 제한'`·`'디스크 여유 공간'`·`'MP4 생성에 실패했습니다'`·`'로컬 모델 파일이 없습니다'`, ffmpeg 인자 `FontName=Malgun Gothic|Noto Sans CJK KR`, 파일 이름 `partial.mp4`·`subtitled.mp4`
  - run_generation_browser.py 가 클래스째 바꾸는 것: `Worker.submit_batch`, `Worker.batch`, `Settings.model_path(self, name, repo_id=None)`
- **analysis_model.py `LlamaTextModel`**
  - 비공개 메서드: `_await_server`, `_record_memory`
  - 속성: `model`, `binary`, `process`, `port`, `deadline`, `opener`, `spec`, `identity`, `device`, `metrics['peak_rss_bytes'|'completion_tokens'|...]`
  - 메서드: `request(path, payload, timeout)`(run_pipeline_timing 이 감싼다. `/v1/chat/completions` 와 `payload['response_format']['json_schema']['schema']` 모양에 의존), `messages(prompt, *, system_prompt=None)`(run_pipeline_timing 이 교체)
  - 모듈 속성 patch: `am.subprocess`(run_pipeline_timing 은 모듈 속성을 통째로 교체), `am.hashlib`, `am.time`, `am.os`, `am.Path`
  - 상수·문구: `SUMMARY_SYSTEM_PROMPT`, `TITLE_SYSTEM_PROMPT`, `'준비해주세요'`, `'start_linux.sh'`, `'시간이 초과'`, 코드 `INFERENCE_TIMEOUT`
- **analysis_anchor.py** (run_pipeline_timing.py): `_Caller.ask(self, template, fields, variable, schema)`, `PLAN_PROMPT`, `LABEL_PROMPT`, 프롬프트 안의 문자열 `'[전사 텍스트]\n{text}'`·`'[구간 텍스트]\n{text}'`(바뀌면 `--layout` 변형이 오류 없이 무효가 된다), `fields['start'|'end'|'text']`
- **analysis_embedding.py**: `HARRIER_FILES`, `HARRIER_REVISION`, `HARRIER_HASHES`, `HARRIER_SHA`, `HARRIER_BYTES`, `ae.hashlib`, 속성 `path`·`model`·`tokenizer`·`max_tokens`·`metrics['load_seconds']`, `resource.json` 의 `revision`·`sha256` 키, 환경 변수 `SUBTITLE_EMBEDDING_BATCH_SIZE`·`SUBTITLE_EMBEDDING_MAX_TOKENS`
- **analysis_schema.py·analysis_service.py·analysis_compat.py**: `_milliseconds`, `Analyses._publish_result(run_id, run, request, result)`, `Analyses.stopping`·`notified`·`model`, `recover(job_id, enqueue=False)`, patch `'backend.app.analysis_compat.capture_source'`, `saved_km101(db, result)` 가 읽는 표·열(`analysis_requests.id/source_snapshot/job_id`, `summary_runs.job_id/state/summary_revision/result`)
- **summary_service.py·store.py**
  - `Summaries.stopping`·`notified`, patch `'backend.app.summary_service.register'`·`'backend.app.analysis_requests.register_source'`
  - `Store.analysis_registration`·`summary_registration` 훅, patch `'backend.app.store.prepare_generated_segments'`·`'backend.app.store.is_link'`, 트리거 이름 `recognition_no_delete`
  - 저장 위치 `outputs/model_metadata/<id>.json`·`outputs/segmentation_metadata/<id>.json`
  - 직접 SQL 로 바꾸는 열: `batches.state/history_deleted_at/queued_at/model`, `jobs.state/model/path/revision`, 표 `renders`·`inference_checkpoints`·`recognition_originals`·`reset_intents`·`revisions`(H2b-015)
- **checkpoints.py·clip_retry.py·batch_download.py**
  - `Checkpoints.root`, `validate_raw`, 체크포인트 payload 키(version·identity·status·cursor·raw·prompt·original_boundary·chunks·samples·audio_sha256), 파일 이름 `audio.npy`·`<32자>.tmp`
  - patch `'faster_whisper.audio.decode_audio'`·`'faster_whisper.vad.get_speech_timestamps'`·`'faster_whisper.vad.collect_chunks'`
  - `ClipRetries.items`(항목의 `status`·`created`·`cancel`), `_source`, `log_failure`, `busy_job_ids`, `lock`, patch `'backend.app.clip_retry.decode_clip'`
  - `BatchDownloads.tasks` 항목의 `_leases` 키, `busy_batch_ids`
- **config.py·main.py·instance_lock.py·upload_routes.py·media_probe.py·errors.py**
  - `config_module.ROOT`, `config_module.sys.platform`, `config_module.shutil.which`
  - `main_module.subprocess.run`, `main_module.Store`, `main_module.DomainError`(main 이 import 한 이름을 빌려 쓴다. `backend.app.errors` 에서 직접 가져오면 풀린다), `app.state.ffmpeg`, 자리표시 `__WAVE_STYLE_NONCE__`
  - `instance_lock_module.os`, 잠금 파일 내용 `b'0'`
  - `upload_routes_module.probe`, `UploadBudget.copy`, `UploadStorage.discard`
  - `media_probe.regular_media_file`, `media_probe.av.open`
  - `DomainError.__module__ == 'backend.app.errors'`(test_whitebox_core_config.py:217-218, 클래스가 사는 모듈 이름을 고정한다)

### 묶음 I1: Playwright: 화면 전체 화이트박스

#### 묶음 경계를 넘는 메모

### 다른 파일의 낡은 숫자
- `tests/playwright.config.cjs:5` 주석 "화면 전체 화이트박스(52건)"과 `docs/WHITE_BOX_TEST_PLAN.md:120` "26개 × 양 테마 = 52건"은 지금 33개 × 2 = 66건과 다르다(Grep `^  test\(\`` → 33).
- `tests/support/still-transitions.cjs`는 이 spec 의 `open()`(84)이 쓴다. 4502·4856·5169 는 일부러 안 쓴다.

### 프런트 리팩토링 계약 목록 (이 spec 이 깨지지 않으려면 유지해야 하는 것)

**1. 페이지 안에서 이름으로 부르는 전역 (전부, 35개 이름 + `window.*` 모듈 14개의 메서드 24개)**
추출 패턴: `\b(api|appURL|download|…)\(` 와 `\b[A-Z][A-Za-z]+\.\w+` 를 spec 에 Grep(-o). 선언 위치는 `frontend/*.js` 에 `^(async )?function 이름|^(let|const) 이름|window\.이름 =` 로 확인.
- `app.js`: `state`(const, 29), `$`(const, 24), `toast`(93), `appURL`(107), `api`(122), `dirty`(191), `selectedJob`(250), `setConnected`(255), `refreshHistory`(263), `connectEvents`(302), `applyBatch`(357)
- `downloads.js`: `download`(34), `updateRenderLabel`(86), `renderMp4`(95), `renderPollError`(let, 117 — spec 1806 이 값을 읽음), `pollRender`(124)
- `generation-controls.js`: `setModelChoice`(19), `setOutputStage`(55), `batchOutputLevel`(75), `commitOutputStage`(88), `setIntervalChoice`(213), `updateControls`(294), `start`(399), `restartGeneration`(431), `controlGeneration`(472)
- `queue-view.js`: `renderQueue`(33), `renderProgress`(90), `retryJob`(99)
- `upload.js`: `uploadFiles`(26), `droppedFiles`(118), `chooseUpload`(157)
- `transcript.js`: `renderResult`(147), `inlineDiff`(308), `showCompare`(367), `moveDiff`(415)
- `window.*` 모듈과 쓰는 메서드: `AnalysisUI.{refresh, sync}`, `WholeSummaryUI.{refresh, sync}`, `BatchDownloadUI.update`, `HistoryUI.update`, `JsonView.sync`, `QuestionView.sync`, `ReviewPlayer.{sync, seek}`, `SegmentEditor.{undo, timeEdit, payload}`, `BangulStorage.{getItem, setItem, removeItem}`, `ServerControl.{stoppingRequested, accepted, connection}`, `ProgressStatus.connection`, `SubtitleQuality.analyze`, `SubtitleInputSize.fitAll`, `FileWaveforms.{sync, review}`
- `state` 1단계 필드(전부): `config`, `busy`, `batch`, `result`, `selected`, `loading`, `editing`, `render`, `source`, `changed`. 그 아래로 쓰는 것: `config.{token, models[].{id, available}, max_files, capabilities.{batch_reset, structural_editing, clip_retry, subtitle_reflow, batch_history, live_preview}, ffmpeg, code_version}`, `batch.{id, state, jobs[], subtitles_only, skip_summary, make_questions, workflow_completed, waiting_turn, stop_notice, restart_notice, storage_error, worker.{accepting, error}}`, `result.{segments[], job.{state, revision, interval_seconds, segmentation_mode, segmentation_timing}, recognition_original, structure_edited, original_segments}`, `render.{id, job, pending, state}`.
- 반환 모양에 묶인 것: `inlineDiff` → `[[{text, changed}], [{text, changed}]]`(1488-1515), `SubtitleQuality.analyze(segments, duration).candidates[].{segmentId, id('cue:…'|'gap:…'), reasons[].type, targetTime}`(4914-4923, 5251-5261), `SegmentEditor.payload()` → `{changes: []}`(3383), `ReviewPlayer.seek()` → `Promise<boolean>`(2605, 4471-4479, 4494), `ServerControl.connection(true)` → `true`(5013), `moveDiff(1)` → `undefined`(1486), `droppedFiles(dataTransfer)` → `[{path, file}]`(670-680).

**2. 이름뿐 아니라 "구현 방식"에 묶인 것 (가장 깨지기 쉬움)**
- `toast`는 **함수 선언**(전역 객체 속성)이어야 한다: 1782-1793 이 `window.toast`를 바꿔치기해 호출 수를 센다. `const`/모듈 스코프로 바꾸면 0 이 되어 실패.
- `droppedFiles`는 **재대입 가능한 전역**이고 drop 처리기가 호출 시점에 전역 이름으로 찾아야 한다: 688-697.
- `api()`·다운로드·기록 삭제는 호출 시점의 **전역 `fetch`**를 써야 한다(참조를 미리 잡아 두면 안 됨): 213-223, 1359-1400, 2966-2977, 4176-4189, 4328-4335, 5111-5120, 5149-5161.
- `FileWaveforms`는 `window` 속성이고 쓰는 쪽이 없을 때를 견뎌야 한다: 4759-4798(`delete window.FileWaveforms`).
- EventSource 는 `state.source`에 두고 처리기를 **`onmessage` 속성**으로 단다: 5141, 5157(직접 호출). `state.source.close()`: 1078, 2101, 2130.
- 버튼 처리기를 **`onclick` 속성**으로 단다: `#download-analysis-km101`(2627), `#download-analysis-txt`(5087), `#analysis-cancel`(5095). `addEventListener`로 바꾸면 `onclick()` 호출이 TypeError.
- 한글 조합 중 표시는 textarea 의 `data-composing="true"`: 3228, 3236, 4938, 4951. 그리고 `compositionstart`/`compositionend` 이벤트(3769-3771).
- `window` 이벤트 이름: `server-shutdown`(2729, 3822), `pagehide`(4496, 4850, 5248), `beforeunload`(4943-4947), `resize`·`blur`(516, 519). SSE 이벤트 이름 `history-deleted`, `server-shutdown`(1880-1893).
- `HTMLElement.prototype.inert` 없는 브라우저 분기(5000-5005), `document.execCommand` 실패 분기(3732-3753), `HTMLMediaElement.prototype.play` 거부 분기(4450-4458).
- 값에 묶인 것: 실행 취소 기록 30개(3321), 자막 길이 1000자 초과 건너뜀(3765), 파형 429 재시도 간격 ≥1400ms·6번째에 성공(4892-4893), 목차 상태 재질의가 10초 안(285-287), SSE 가 조용할 때 GET 대체가 8초 안(2062), 툴팁 숨김 지연이 150ms 초과(508-509), 영상 칸 크기 식 `clamp(300px,36%,520px)`·`clamp(150px,24vh,220px)`(1682), 처리 현황 `row-gap: 10px`·높이 40vh(4845-4848), 슬라이더 손잡이 반지름 10px·그라데이션 stop 4개의 offset·색(757-763).
- 저장소 키: `bangul-ui-theme`(96, 2206), `subtitle-render`(1651, 1656, 1765), `subtitle-batch-download`(4055, 4061). 기록 선택 값 `__manage_history__`(4232). CSS 변수 `--color-focus`(896), `--backdrop-dialog`·`--backdrop-segment`와 선택자 `::backdrop`, `:root[data-theme="dark"] ::backdrop`(2298).

**3. DOM id — 126개 + "없어야 하는 id" 3개** (추출 패턴: `#[a-z][a-z0-9-]+` -o, 그리고 `\$\('…'\)`·`activeElement.id` 비교)
- 상단·설정·업로드: `toast`, `new-batch`, `batch-select`, `manage-history`, `theme-toggle`, `connection-text`, `server-shutdown`, `drop-zone`, `upload-choice-menu`, `pick-video`, `pick-folder`, `files-input`, `folder-input`, `upload-status`, `upload-rejections`, `models`, `model-hint`, `model-help`, `interval-select`, `interval-help`, `output-stage`, `output-stage-label`, `stage-slider-gradient`, `start`, `start-label`, `start-reason`, `generation-control`, `generation-control-label`
- 목록·진행: `queue`, `queue-count`, `workflow-stages`, `elapsed`, `processing-stage`, `processing-stage-text`
- 검토·편집: `file-name`, `file-position`, `previous`, `next`, `segment-count`, `subtitle-body`, `subtitle-rows`, `edit`, `save`, `cancel`, `compare`, `compare-dialog`, `close-compare`, `diff-basis`, `diff-count`, `diff-body`, `diff-prev`, `diff-next`, `view-recognition`, `recognition-body`, `close-recognition`, `korean-review-notice`, `dictionary-learning`
- 플레이어·파형: `review-video`, `player-content`, `player-status`, `cc-toggle`, `cc-version`, `follow-caption`, `review-waveform`, `review-wave-status`
- 다운로드: `download-toggle`, `download-menu`, `download-txt`, `download-srt`, `download-vtt`, `download-smi`, `download-mp4`, `smi-encoding`, `ffmpeg-help`, `render-state`, `download-analysis-txt`, `download-analysis-km101`, `download-analysis-csv`, `download-analysis-zip`(828-829 는 템플릿 `#download-${id}`·`#download-analysis-${id}`로 조립)
- 목차·요약·문제·보기 칩: `overview-toggle`, `overview`, `analysis-panel`, `analysis-status`, `analysis-version`, `analysis-resource`, `analysis-progress`, `analysis-generate`, `analysis-cancel`, `chapter-navigation`, `chapter-list`, `chapter-count`, `whole-summary`, `whole-summary-status`, `whole-summary-state`, `whole-summary-content`, `summary-generate`, `summary-cancel`, `table-toggle`, `result-table`, `json-toggle`, `json-view`, `question-toggle`, `question-status`
- 일괄 ZIP: `batch-download-wrap`, `batch-download-start`, `batch-download-encoding`, `batch-download-status`, `batch-download-file`, `batch-download-cancel`, `batch-download-dialog`, `batch-confirm-dirty`, `batch-confirm-mp4`, `batch-confirm-excluded`, `batch-confirm-submit`, `batch-confirm-close`
- 기록 관리: `history-dialog`, `history-list`, `history-message`, `history-refresh`, `history-close`, `history-apply`, `history-purge`, `history-delete-all`, `history-select-all`, `history-select-label`, `history-selected`
- 없어야 하는 id(4783, 4838): `current-percent`, `current-progress`, `current-waveform`

**4. CSS 클래스 — 구조 59개 + 상태 8개 + 없어야 하는 1개** (추출 패턴: `\.[a-z]+(-[a-z0-9]+)+` -o, `toHaveClass\(`, `classList\.contains\(`, 그리고 `className` 비교 803·2144-2147)
- 구조: `brand-copy`, `setup-scroll`, `interval-field`, `results`, `progress-section`, `queue-row`, `queue-name`, `queue-empty`, `retry`, `stage-slider-track`, `stage-slider-thumb`, `stage-slider-dot`, `stage-slider-fill`, `stage-slider-rail`, `stage-slider-shape`, `stage-slider-labels`, `stage-time`, `segment`, `segment-text`, `segment-warning`, `segment-menu`, `segment-actions`, `segment-action`, `segment-dialog`, `segment-gap`, `segment-suggested`, `edit-preview`, `edit-field`, `cue-jump`, `review-leading-space`, `review-media`, `review-hint`, `diff-row`, `diff-empty`, `empty-state`, `processing-mascot`, `processing-live`, `live-transcript`, `live-lines`, `live-line`, `live-waiting`, `transcript-chapter`, `chapter-item`, `chapter-summary`, `chapter-edit`, `overview-close`, `question-card`, `question-meta`, `question-text`, `question-choices`, `question-evidence`, `question-evidence-label`, `question-evidence-text`, `question-evidence-more`, `question-review`, `question-review-note`, `history-row`, `history-blocked`, `history-empty`
- 상태: `is-visible`(model-help), `over`(drop-zone), `audio-only`(review-media), `error`(whole-summary-status), `active`(chapter 버튼), `changed`·`target`(diff-row), `theme-changing`(html)
- 없어야 하는 클래스: `file-waveform`(4838, 처리 현황 칸 안)
- 자식 순서에 묶인 것: `.question-card` 자식 클래스 순서(2144-2147), `.chapter-item` 자식 수 2/1(2533), `#whole-summary`가 `#chapter-navigation`보다 앞(2540), `.processing-live > .empty-state`와 `.live-transcript`의 좌우·상하(1948, 2017).

**5. data-·aria- 속성** (추출 패턴: `\[data-[a-z-]+|dataset\.\w+|\[aria-[a-z]+|\[role=\w+`, `toHaveAttribute\('`)
- `data-model`(`turbo`/`small`/`medium`), `data-legacy`(interval option), `data-stage`(1~4), `data-dragging`, `data-pointer-focus`, `data-state`(`done`/`active`/`waiting`/`queued`/`failed`), `data-pulsing`, `data-batch-format`(`txt`/`srt`/`vtt`/`smi`/`mp4`/`analysis`), `data-history-view`(`active`/`trash`), `data-theme`(html), `data-ready`·`data-mode`(`playback`)·`data-value`(review-waveform), `data-segment`, `data-chapter`, `data-cue`, `data-original-ids`·`data-saved-ids`(JSON 배열), `data-composing`
- `role=slider`, `aria-valuenow`, `aria-valuetext`(`'<단계 이름>까지'`), `aria-disabled`, `aria-checked`, `aria-expanded`, `tabindex`, `title`; `.segment-dialog[open] [role=status]`·`[role=alert]`; `aria-label`: `구간 편집 실행 취소`, `시간 수정 미리보기`
- 접근성 이름으로 찾는 버튼·입력(33곳, 패턴 `name: '[^']*[가-힣]`): `자막 자동 정리`, `구간 편집 실행 취소`, `확인하고 초안에 적용`, `닫기`, `다음과 병합`, `이전과 병합`, `시간 수정`, `시간 수정 미리보기`, `현재 영상 시각 사용`, `앞에 추가`, `추가 미리보기`, `자막 분할`, `분할 미리보기`, `자막 추가`, `구간 다시 인식`, `후보 미리보기`, `다시 확인`, `선택 항목 추가`; 입력 `시작 시각`, `추가할 자막 문구`, `텍스트 분할 위치`, `분할 시각`

**6. 화면 문구** (개수와 추출 패턴만)
- `await toast\(page, ` → 47곳(토스트 문구의 부분 문자열).
- `(toHaveText|toContainText|toContain|toBe|toMatch|toEqual)\([^)]*[가-힣]` → 188줄(상태 줄·배지·버튼 글자·title·confirm 문구). 여러 줄에 걸친 표(2635-2667 목차 상태 6종, 2796-2828 요약 진행 8종, 1543-1554 빈 화면 5종, 4674-4699 오류 4종)는 이 패턴에 다 잡히지 않으므로 그 구간은 직접 읽어야 한다.
- 대표: `'요청에 실패했습니다.'`, `'요청 형식을 확인해주세요.'`, `서버에 연결하지 못했습니다`, `'다운로드에 실패했습니다.'`, `'모델을 선택해주세요.'`, `'일시중지하면 생성 범위를 바꿀 수 있습니다.'`, `'MP4 준비 완료 · 마지막 저장본'`, `'서버 종료됨'`, `'연결 재시도 중'`, `'인식된 자막이 없습니다'`, `'자막을 불러오고 있습니다'`, `'원본 4개 · 저장본 4개 · 비교 4개 묶음 · 변경 4개'`, `'이 파일의 파형을 표시할 수 없습니다.'`, `'작업 시작 전'`, 단계 이름 `음성 추출`/`자막 생성`/`목차 구성`/`내용 요약`/`문제 생성`.
- 서버가 준 `detail`을 그대로 보여 주는지 보는 문구는 `'합성 …'`으로 시작한다(테스트가 지어낸 값, 프런트 문구 아님).

**7. 이 spec 이 가로채는 API 경로** (백엔드 라우트 이름을 바꾸면 route 가 헛돌아 테스트가 엉뚱하게 통과·실패한다)
- `/api/config`, `/api/uploads`, `/api/batches`, `/api/batches/<id>`, `…/events`, `…/start`, `…/restart`, `…/reset-plan`, `…/reset`, `…/output-stage`, `…/download-plan?…`, `…/downloads`, `/api/batch-downloads/<id>`, `…/cancel`, `…/file`, `/api/history`, `/api/history?…`
- `/api/videos/<id>/subtitles`, `…/review`, `…/download?…`, `…/source`(GET·HEAD), `…/preview?…`, `…/waveform`, `…/render`, `…/retry`, `…/reflow`, `…/clip-retry`, `…/dictionary-candidates`, `…/dictionary-register`, `…/analysis`, `…/analysis/cancel`, `…/analysis/download?…`, `…/summary`, `…/summary/cancel`, `/api/renders/<id>`, `…/download`, `/api/clip-retries/<id>`, `…/cancel`
- 합성 서버 전용: `/api/qa/generation-step`(124), `/api/qa/history-seed`(4218). 영상 id `review-a`·`review-b`, 파일 `review.mp4`, 첫 자막 24개(67), 헤더 `X-Workspace-Token`(126, 305).
- 요청 본문 키: `output_stage`(`subtitles`/`chapters`/`summary`/`questions`), `allow_from_beginning`, `excluded_pairs[].{incorrect, correct}`, `action: 'purge'`·`batch_ids`; 오류 코드 `CHECKPOINT_RESTART_REQUIRED`.

### 묶음 I2: Playwright·Node: 나머지 spec과 단위 검사

#### 묶음 경계를 넘는 메모

### integration_real.cjs 가 실제 진입점을 띄우는 방법(스모크 검사 설계용)
- 명령·작업 폴더: `python -B run_windows.py --serve <포트>`, `cwd` 는 앱 루트(`integration_real.cjs:119`). `--serve` 경로(`run_windows.py:662-685`)는 `configure_environment` 를 거치지 않으므로 환경 변수는 띄우는 쪽이 직접 준다.
- 환경 변수(115-118): `SUBTITLE_WORKSPACE_ROOT=<저장소 밖 작업 폴더>/workspace`, `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `HF_HUB_DISABLE_TELEMETRY=1`, `PYTHONUTF8=1`, `PYTHONIOENCODING=utf-8`. 모델 경로·용어 사전·허용 Host·스레드 수는 주지 않아 `config.py` 기본값이다(모델은 격리되지 않고 앱의 `models/` 를 쓴다).
- 포트·준비 판정: `net` 으로 127.0.0.1 빈 포트를 받고(100-109), `GET /api/config` 가 200 을 줄 때까지 100ms 간격 최대 120초를 기다리며 응답의 `token` 을 보관한다(121-127). 출력은 `<작업 폴더>/server.log` 에 이어 쓴다.
- 종료: `POST /api/server/shutdown` 에 `X-Workspace-Token`·`Origin` 헤더를 붙이고 30초 기다린 뒤 안 끝나면 `kill`(132-142). DB 는 `<workspace>/data/workspace.sqlite3` 를 `mode=ro` 로만 읽는다(81-88).
- 모델 없이 띄우는 본보기는 합성 서버 쪽이다: `run_review_browser.py:44` `create_app(Settings(root=folder), model_factory=lambda _: None)`. 실제 진입점 `serve()` 는 `create_app(shutdown_callback=..., waveform_backfill=True)` 를 인자 없이 부르므로, 스모크 검사는 위 환경 변수로 띄우고 `/api/config` 응답과 `/` 화면 로딩까지만 보면 모델이 올라가지 않는다(모델은 작업 시작 때 올린다는 것은 B1 묶음에서 확인할 것).

### 프런트 리팩토링 계약 목록(I2 의 spec 18개 + integration_real + Node 검사 4개 기준. whitebox-frontend.spec.cjs 는 I1 이 따로 낸다)
- **`page.evaluate`·`waitForFunction` 안에서 이름으로 쓰는 전역(전부, 정의 위치 확인함)**
  - `state`(app.js:29): 읽고 쓰는 필드 `config`(`models[].available`, `capabilities.checkpoint_control`, `token`, `max_files`), `busy`, `loading`, `editing`, `batch`(`id`, `state`, `jobs[]`, `worker`, `completed`, `workflow_completed`, `failed`, `workflow_failed`, `stop_notice`, `waiting_turn`), `selected`, `result`(`segments[]`, `original_segments[]`, `recognition_original`, `job.{id,state,revision}`, `structure_edited`), `draft`(Map), `source`(`.close()`), `reviewedJob`, `overviewDraft`
  - `api`(app.js:122), `toast`(app.js:93), `timecode`(app.js:169), `dirty`(app.js:191), `openBatch`(app.js:401)
  - `renderQueue`(queue-view.js:33), `renderProgress`(queue-view.js:90), `updateQueueControls`(queue-view.js:20)
  - `setOutputStage`(generation-controls.js:55), `updateControls`(generation-controls.js:294), `renderResult`(transcript.js:147)
  - `SegmentEditor.merge / split / timeEdit / add`(segment-editor.js:25, 691-709), `ProgressStatus.connection`(progress-status.js:158), `ReviewPlayer.sync`(video-review.js:410)
- **Node 검사가 소스에서 이름으로 잘라 실행하는 것(선언 모양까지 계약)**
  - `test_frontend_values.cjs`: `frontend/` 바로 아래 `*.js`(하위 폴더는 읽지 않는다)에서 `function intervalLabel(`, `function controlState(`, `function typingRate(` 문자열을 찾는다. `function` 선언이어야 하고(화살표·`const` 불가), 빈 vm 문맥에서 돌므로 함수 본문이 다른 모듈 수준 이름을 참조하면 안 된다. `controlState(state)` 가 돌려주는 `resetting, active, draft, available, ready, blocked` 6개 키와 `state.model`·`state.config.models[].{id,available}` 입력 모양, 기대값 `fixtures/frontend_values_baseline.json`
  - `test_waveform_timing.cjs`: `frontend/file-waveforms.js` 의 `function tick(now)`. 본문이 참조할 수 있는 이름은 `entries`(Map), `document.hidden`, `frame`, `EASE_MS`, `paint`, `requestAnimationFrame` 뿐이고 item 필드는 `moving, since, from, target, value`
  - `test_find_replace.cjs`: `frontend/find-replace.js` 가 `window.FindReplace` 에 `matches`, `replaceAt`, `allowed` 를 싣는다. 로드 때 `document.getElementById`·`document.addEventListener` 만 불러야 한다
  - `test_quality_garbled.cjs`: `frontend/quality-analysis.js` 가 `window.SubtitleQuality` 에 `suspicious`, `analyze` 를 싣는다(`window` 만 있는 문맥에서 로드)
  - `theme.spec.cjs:143` 이 `**/assets/theme.js*` 응답을 가로채므로 파일 이름 `theme.js` 와, `document.documentElement.dataset.theme` 을 첫 프레임 전에 정하는 순서도 계약이다
- **DOM id**: 약 110개. 추출 패턴 `#[a-z][a-z0-9-]*`(Grep `-o`, glob `{[!w]*,web_design*,whitebox-[!f]*}.cjs`, 색 값 `#efd091`·`#ffb4b0` 와 검사가 만든 `#qa-insert` 제외) → 고유 103개. 여기에 문자열로 조립하는 `#download-{txt,srt,vtt,smi}`, `#download-analysis-{txt,km101,csv,zip}` 와 `id` 값으로만 비교하는 `question-toggle`(web_design:216)을 더한다. 대표: `#edit #save #cancel #compare #start #generation-control #new-batch #files-input #folder-input #drop-zone #pick-video #pick-folder #upload-choice-menu #theme-toggle #toast #queue #batch-select #interval-select #output-stage #subtitle-body #subtitle-rows #review-video #review-waveform #player-toggle #overview-toggle #json-toggle #table-toggle #diff-body #diff-prev #diff-next #history-list #batch-download-start #batch-confirm-submit #find-replace #server-shutdown #connection-text #elapsed #workflow-stages`. "없어야 한다"로 단언하는 id: `#batch-state`, `#failed-count`(whitebox-status:55). 순서 계약: `.view-controls` 버튼 id 순서 `player-toggle,overview-toggle,question-toggle,table-toggle,json-toggle`. `#batch-select` 의 관리 항목 값 `__manage_history__` 와 옵션 id `manage-history`
- **CSS 클래스**: 72개 + 없어야 하는 2개(`.brand-credit`, `.progress-foot`). 추출 패턴 `['"\x60,(>+~ ]\.[a-z][a-z0-9-]*(\.[a-z][a-z0-9-]*)*|classList\.\w+\('[^']+'|className = '[^']+'`(같은 glob, 파일 확장자·`.state`·메서드 줄바꿈 제외). 대표: `.segment .segment-text .segment-number .segment-menu .segment-dialog .cue-jump .review-input .review-backdrop .review-hint .diff-row(.target) .diff-cell .setup .setup-scroll .results .result-top .result-bottom .result-info .workspace .app-header .brand .subtitle .brand-copy .connection .dot.connected .queue-row .queue-name .queue-completed .status .retry .primary .selected .select-trigger .model-grid .workflow-stages .progress-section .section-heading .stage-slider-{track,thumb,art,rail,fill,dot,labels} .theme-thumb .theme-sun .theme-moon .transcript-chapter .chapter-jump .history-row .find-match .find-current .find-item .find-replace-dialog .wave-canvas .wave-hint .processing-mascot .view-controls .overview-close .active-caption .is-visible .sr-only .settings-action .whole-summary-content`, `<html>` 의 `.theme-changing`
- **CSS 변수**: 19개. 패턴 `--[a-z][a-z0-9-]+`. `--color-sidebar`, `-ink`, `-selected`, `-selected-border`, `-hover`, `-disabled-text`, `-disabled-bg`, `-border`, `-focus`, `-success`(이상 `--color-sidebar-*`, `.setup` 에서 읽음), `--color-success`, `--color-connection`, `--color-workflow-done`, `--color-diff-insert-text`, `--color-diff-insert-bg`, `--color-progress`, `--color-warning`, `--color-danger`, `--color-stage-pulse`. 값도 단언한다(예: 다크 `#78afff`, `#1b2f47`, 라이트 `#1065cc`, 진행색 `#3182f6`/`#3485fa`). 키프레임 이름 `stage-glow`(1.5s, ease-in-out)도 이름으로 확인한다(light-sidebar:289, 294)
- **data·aria 속성과 저장 키**: 패턴 `\[data-[a-z-]+|dataset\.[A-Za-z]+|data-[a-z-]+|\[aria-[a-z]+`. `data-theme`(html), `data-model`, `data-batch-format`, `data-history-view`, `data-segment`, `data-original-ids`·`data-saved-ids`(JSON 배열), `data-state`(단계 `active`/`done`), `data-pulsing`, `data-error`, `data-ready`, `data-dragging`, `data-value`, `data-composing`; `aria-checked`, `aria-expanded`, `aria-pressed`, `aria-disabled`, `aria-valuenow`, `aria-label`('다크 모드', '다음 영상'), `role=switch`, `main[inert]`. localStorage 키 `bangul-ui-theme`, `subtitle-batch`
- **그 밖에 묶여 있는 것**: 버튼·입력칸의 접근성 이름(한글 문구 `getByRole` 약 150곳: '확인하고 초안에 적용', '분할 미리보기', '텍스트 분할 위치', '구간 편집 실행 취소', '구간 다시 인식' 등)과 알림 문구, 계산된 색·치수(예: 선택 행 `rgb(232, 243, 255)`, 테마 스위치 56×36, 슬라이더 트랙 26px, 손잡이 20/26, 끄는 중 `matrix(1.2, ...)`), 타이밍 상수 `THEME_SWITCH_MS = 180`(theme.js:18)과 `--stage-move: 360ms`(workspace-shell.css:503). 프런트에 `prefers-reduced-motion` 규칙이 0건인 것도 계약이다(theme-polish:230, light-sidebar:309-320, stage-slider-geometry:191-209 가 "동작 줄이기에서도 움직인다"를 단언)

### 다른 묶음에 넘기는 것
- I1(`whitebox-frontend.spec.cjs`): I2-007 의 공용화 대상 원본이 이 파일 30-131줄(`server`, `fakeReview`, `open`, `toast`, `token`, `step`, `freshUpload`)이다. 25줄의 `root` 도 server.cjs 것과 같다. `.state/whitebox-frontend/` 아래 폴더도 I2-001 과 같은 이유로 쌓인다.
- H2b(합성 서버 `run_*_browser.py`): `/api/qa/shutdown` 경로 3곳(`run_review_browser.py:67-71`, `run_analysis_browser.py:90`, `run_waveform_browser.py:70`)은 부르는 곳이 `web_design.spec.cjs:411` 하나이고 그 호출은 항상 403 이다(I2-005). I2-005 를 고치면 참조 0건이 된다. spec 이 기대는 합성 데이터 계약: 파일 `<dir>/review.mp4`, 작업 id `review-a`·`review-b`·`wave-a`·`wave-b`, 자막 24줄과 문구 `'작업 전에는 장비 상태를 먼저 확인합니다.'`, 17·18번째 줄의 긴 문구·두 줄 문구, 영상 이름 `검수 영상.mp4`·`정리 연습.mp4`·`처리 중 합성 영상.mp4`, 목차 서버의 자막 2줄·목차 2개, 파형 서버의 작업 4개.
- G(설정·문서): I2-001 을 하면 `playwright.config.cjs` 에 `globalSetup` 한 줄과 `docs/ENGINEERING.md:665` 설명이 함께 바뀐다. `tests/package.json:9` 의 선언 의존성은 `@playwright/test` 하나다(I2-018).
- 관찰만(항목 아님): `stage-slider-geometry.spec.cjs:48-101` 의 `measure` 가 스크린숏마다 분석용 새 페이지를 열고 닫는다(test 하나에 16번, 파일 전체 240번). 한 test 에서 한 페이지를 다시 쓰면 I2-002 가 민감해하는 CPU 부하가 줄어든다.
