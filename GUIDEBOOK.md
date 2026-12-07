# 방울자막 GUIDEBOOK: 처음 받은 사람을 위한 단계별 코드 읽기 안내

이 문서는 저장소를 처음 받은 개발자가 **어디서부터 어떤 순서로 무엇을 읽으면 되는지**를 단계별로 안내한다. 각 단계는 "목표 → 읽을 파일 → 눈여겨볼 함수 → 스스로 확인할 질문"으로 되어 있다. 앞 단계를 이해해야 뒤 단계가 읽히도록 순서를 정했다.

- 모든 소스 파일 맨 위에는 **머리 주석**이 있다. 파일의 역할, 따로 있는 이유, 이 파일을 부르는 파일·이 파일이 부르는 파일, 처리 흐름에서의 위치가 적혀 있다. 파일을 열면 머리 주석부터 읽는다.
- 함수 docstring의 `호출:`(누가 부르는가), `입력:`, `출력:`, `왜:`, `주의:` 항목을 따라가면 호출 관계를 거꾸로 추적할 수 있다.
- 사양과 판단 근거의 기준 문서는 [docs/ENGINEERING.md](docs/ENGINEERING.md)다. 이 안내서는 코드를 읽는 순서만 다룬다.
- 경로는 저장소 루트 기준이다. 앱 코드는 모두 `bangul-subtitle-windows/` 아래에 있다.

---

## 0단계. 무엇을 만드는 프로그램인가

**한 문장 요약:** 강의 영상을 올리면 로컬 PC에서 한국어 자막을 만들고, 사람이 자막을 검토·수정한 뒤, 영상마다 목차·전체 요약·목차별 객관식 문제를 만들어 파일로 내려받게 하는 웹앱이다.

| 입력 | 처리 | 출력 |
|---|---|---|
| 영상(MP4 등), 음성(MP3 등), 자막 파일(SRT·SMI·VTT) | 음성 인식(faster-whisper) → 자막 분할 → 목차(Harrier 임베딩 + Qwen3.5-4B) → 전체 요약(Qwen) → 목차별 문제(Qwen + LoRA) | 자막 TXT·SRT·VTT·SMI, 자막 입힌 MP4, 목차 TXT·VTT·CSV·JSON(km101), 묶음 ZIP |

**꼭 기억할 원칙 세 가지** (코드 곳곳에서 이 원칙 때문에 생긴 구조를 만난다)

1. **모든 처리는 로컬에서 한다.** 실행 중에는 인터넷을 쓰지 않는다. 모델과 도구는 첫 실행 때 한 번 받는다.
2. **결과 단위는 영상 한 개다.** 폴더 업로드는 여러 영상을 한꺼번에 등록하는 수단일 뿐이고, 폴더 전체를 합친 요약은 만들지 않는다.
3. **무거운 일은 한 줄로 세워 하나씩 처리한다.** 음성 인식·목차·요약·문제 생성은 모두 Worker 스레드 하나에서만 돈다. 두 모델이 동시에 메모리에 올라가지 않게 하기 위해서다.

---

## 1단계. 직접 실행해 보기

코드를 읽기 전에 화면을 한 번 보면 이후 단계가 훨씬 쉽게 읽힌다.

1. 저장소 루트의 `방울자막 실행.bat`을 더블클릭한다. 처음에는 전용 Python·패키지·모델을 받느라 오래 걸린다.
2. Chrome 창이 열리면 짧은 영상 하나를 `+`로 올리고 **시작**을 누른다.
3. 처리 현황(왼쪽)에서 단계가 넘어가는 것, 검토 화면(가운데)에 자막이 생기는 것, `목차/요약` 버튼으로 목차가 열리는 것을 본다.
4. 자막 한 줄을 고쳐 저장하고, 다운로드 메뉴에서 SRT와 JSON을 받아 본다.

> 확인할 질문: 처리 현황에 보이는 단계 이름은 무엇무엇인가? 생성 범위 슬라이더를 '자막 생성'으로 두면 무엇이 달라지는가?

---

## 2단계. 큰 그림: 세 개의 층

```mermaid
flowchart LR
    subgraph L1[1층 실행기]
        A[방울자막 실행.bat] --> B[start_windows.bat]
        B --> C[run_windows.py]
    end
    subgraph L2[2층 서버 프로세스]
        D[run_windows.py --serve<br/>uvicorn] --> E[backend/app/main.py<br/>create_app]
        E --> F[Store<br/>SQLite]
        E --> G[Worker 스레드]
        G --> H[faster-whisper<br/>Harrier<br/>llama-server]
    end
    subgraph L3[3층 화면]
        I[frontend/index.html<br/>+ JS·CSS]
    end
    C -->|자식 프로세스| D
    C -->|Chrome 열기| I
    I -->|fetch /api/*, SSE| E
```

| 층 | 하는 일 | 대표 파일 |
|---|---|---|
| 1층 실행기 | 환경·모델 준비, 서버 프로세스 띄우기, Chrome 열기, 종료 처리 | `start_windows.bat`, `setup_windows.bat`, `run_windows.py` |
| 2층 서버 | HTTP API, 보안 검사, DB 저장, 작업 큐와 모델 실행 | `backend/app/*.py` |
| 3층 화면 | 업로드, 처리 현황, 자막 검토·편집, 목차·요약 보기, 다운로드 | `frontend/*.js`, `*.css`, `index.html` |

세 층은 서로 **HTTP와 프로세스 경계**로만 이어진다. 화면은 서버의 파이썬 객체를 직접 모르고 `/api/...` 주소만 안다. 그래서 각 층을 따로 읽어도 된다.

---

## 3단계. 1층: 실행기와 설치 (`bangul-subtitle-windows/`)

**목표:** 더블클릭 한 번에서 서버가 뜨기까지의 순서를 안다.

| 순서 | 파일 | 읽을 곳 |
|---|---|---|
| 1 | `방울자막 실행.bat` | 다섯 줄짜리 진입점. `start_windows.bat`을 부를 뿐이다 |
| 2 | `start_windows.bat` | 머리 `REM` 주석의 단계 목록: 배너 → `.venv` 확인 → 모델 확인 → GPU 준비 → FFmpeg 준비 → 실행기 |
| 3 | `setup_windows.bat`, `python-runtime.txt` | 전용 Python을 받아 SHA-256을 확인하고 `.venv`를 만드는 과정 |
| 4 | `windows_environment.py` | `--check`: `requirements-windows.txt`의 고정 버전과 설치된 버전 비교 |
| 5 | `download_models.py`, `prepare_analysis.py`, `prepare_gpu.py`, `prepare_ffmpeg.py` | 각각 음성 모델, 목차·요약 모델과 llama.cpp, GPU 구성 요소, FFmpeg를 받는다 |
| 6 | `run_windows.py` | `main()` → `configure_environment()` → `launcher_lock()` → 기존 서버 확인(`stale_app`, `replace_stale_app`) → `start_server()` → `open_chrome()` → `stop_server()`. 자식 쪽은 `serve()` |

> 확인할 질문
> - 이미 서버가 떠 있을 때 다시 실행하면 어떻게 되는가? (`run_windows.py` 머리 주석의 3번)
> - 서버 코드가 바뀐 것을 실행기는 어떻게 아는가? (`backend/app/code_version.py`)
> - 서버를 끄면 llama-server·FFmpeg 같은 자식 프로세스는 왜 함께 끝나는가? (`run_windows.py`의 Job Object 설명)

---

## 4단계. 2층 입구: 앱 조립과 보안 (`backend/app/main.py`)

**목표:** 요청 하나가 서버에 들어와 라우트 함수에 닿기까지 무엇을 거치는지 안다.

1. **머리 주석**을 먼저 읽는다. "담는 것"과 "핵심 원칙" 네 가지가 이 파일의 지도다.
2. `create_app()`: 앱을 만들고 미들웨어와 라우트를 등록한다. 무거운 객체(DB·Worker·모델)는 여기서 만들지 않는다.
3. `lifespan`과 `build_services()`: 서버가 실제로 시작될 때 Store, Worker, 목차(Analyses)·요약(Summaries)·문제(Questions) 서비스, 일괄 다운로드, 파형 서비스를 만드는 순서와, 끝날 때 닫는 순서.
4. `SecurityGuard`: 작업 토큰, same-origin 검사, CSP nonce. 요청 순서는 SecurityGuard → TrustedHostMiddleware → UploadGuard → 라우트다.
5. 함께 읽을 파일: `config.py`(설정과 모델 경로), `instance_lock.py`(중복 실행 방지), `upload_guard.py`(업로드 크기 제한), `errors.py`(`DomainError`: 화면에 보여 줄 오류).

> 확인할 질문
> - 상태를 바꾸는 요청이 GET이 아니라 POST·PUT으로만 등록되는 이유는? (`SAFE_METHODS` 주석)
> - 라우트 등록 순서를 바꾸면 안 되는 이유는? (머리 주석의 '주의')

---

## 5단계. 저장소: 테이블과 상태 (`store.py`, `store_schema.py`, `states.py`)

**목표:** 무엇이 DB에 저장되고, 묶음(batch)과 영상(job)의 상태가 어떻게 바뀌는지 안다.

- `store_schema.py`: 테이블 정의. 주요 테이블은 `batches`(묶음), `jobs`(영상), `segments`(자막 줄), `revisions`(저장본 번호), `renders`(MP4), `inference_checkpoints`(음성 인식 재개), `analysis_requests`·`analysis_runs`(목차), `summary_runs`(요약), `question_runs`(문제), `job_stage_times`(단계 시간).
- `states.py`: "이 상태들 중 하나면 처리 중으로 본다" 같은 상태 묶음의 단일 출처.
- `store.py`의 `Store` 클래스 docstring에 상태 전이표가 있다. 핵심 메서드:
  - `register()`: 업로드한 파일을 묶음·영상으로 등록
  - `start()`: 묶음 시작(모델·분할 방식·생성 범위 저장)
  - `complete()`: 음성 인식 결과 저장, 생성 범위에 맞춰 목차·요약·문제 요청 행 등록
  - `result()`, `save()`, `preview()`: 자막 조회, 사용자 수정 저장(revision 증가), 저장 전 미리보기
  - `request_stop()`: 일시중지 요청

> 확인할 질문: 사용자가 자막을 고쳐 저장하면 `revisions`와 목차 결과의 '갱신 필요'는 어떻게 연결되는가? (ENGINEERING 7.1 '수정과 신선도', `analysis_status.py`)

---

## 6단계. 업로드: 파일이 작업 목록에 들어가기까지

**목표:** `POST /api/uploads` 하나를 처음부터 끝까지 따라간다.

| 순서 | 파일 | 하는 일 |
|---|---|---|
| 1 | `frontend/upload.js` | 파일 선택·끌어다 놓기, 진행 막대, `fetch`로 multipart 전송 |
| 2 | `backend/app/upload_guard.py` | 요청 크기·동시 업로드 제한(미들웨어) |
| 3 | `backend/app/upload_routes.py` | 확장자 확인, 파일마다 받기·검사, 실패한 파일만 거절 |
| 4 | `upload_transfer.py`, `upload_storage.py` | 임시 파일로 받기, 남은 디스크 공간 검사, `workspace/uploads/` 아래로 옮기기 |
| 5 | `media_probe.py` / `subtitle_import.py` | 영상·음성은 PyAV로 오디오 트랙·길이를 검사하고, 자막 파일은 직접 읽어 길이를 구한다 |
| 6 | `store.py` `register()` | 묶음·영상 행 만들기 |

---

## 7단계. Worker: 한 줄로 세워 처리하는 스레드 (`worker.py`)

**목표:** 작업 큐가 어떻게 돌고, 영상 하나의 단계가 어떤 순서로 실행되는지 안다. 이 프로젝트에서 가장 중요한 파일이다.

1. 머리 주석의 "핵심 원칙" 1~6과 "큐 항목 형식"을 먼저 읽는다.
2. `start()` → `run()`: 큐에서 항목을 꺼내 `_dispatch()`로 보낸다.
3. `_dispatch()`: 항목 종류(`JOB_BATCH`, `JOB_ANALYSIS`, `JOB_SUMMARY`, `JOB_QUESTION`, `JOB_CLIP_RETRY`, `JOB_RENDER`)에 따라 갈라진다.
4. `_run_batches()` → `batch()`: DB의 `queued_at` 순서로 묶음을 고르고, 영상마다 `_process_job()`(음성 인식) 또는 `_import_subtitles()`(자막 파일)를 부른다.
5. 한 영상의 음성 인식이 끝나면 `Store.complete()`가 남긴 목차·요약·문제 요청을 같은 영상에 대해 먼저 끝낸 뒤 다음 영상으로 넘어간다.
6. 정지·일시중지(`_process_job` 안의 `checkpoint()`와 `JobStopped`), 건강 상태(`recovering`, `fault`), GPU 실패 시 CPU 폴백(`load_model()`, `compute_device.py`)을 차례로 본다.

```mermaid
sequenceDiagram
    participant UI as 화면
    participant API as upload_routes
    participant S as Store
    participant W as Worker
    UI->>API: POST /api/batches/{id}/start
    API->>S: start(batch_id, model, ...)
    API->>W: submit_batch(batch_id)
    W->>W: _run_batches → batch
    W->>W: _process_job (음성 인식)
    W->>S: complete(job_id, segments)
    S-->>W: 목차·요약·문제 요청 행
    W->>W: 목차 → 요약 → 문제 (같은 영상)
    W-->>UI: SSE /api/batches/{id}/events 로 상태 전달
```

> 확인할 질문
> - 어느 단계까지 처리할지는 누가 정하는가? (`Store.complete`와 `output_stage.py`. Worker는 정하지 않는다)
> - 큐가 비면 모델은 어떻게 되는가? (`run()`의 finally)

---

## 8단계. 음성 인식과 자막 분할

**목표:** 오디오가 자막 줄이 되기까지를 안다.

| 파일 | 하는 일 |
|---|---|
| `recognition_model.py` | faster-whisper 모델을 만드는 래퍼 |
| `checkpoints.py` | 디코딩 창 단위로 결과를 저장해 끊겨도 이어서 인식(`prepare`, `transcribe`) |
| `segmentation.py` | 분할 방식(자동·문장·시간 등)에 따라 아래 모듈로 보낸다 |
| `sentence_segmentation.py` | kiwipiepy 형태소 분석으로 문장 경계 찾기 |
| `subtitle_reflow.py`, `adaptive_segmentation.py` | 너무 잘게 쪼개진 자막 합치기, 긴 자막 나누기(가독성 재배치) |
| `segment_edits.py`, `subtitle_results.py` | 사용자 편집 적용, 저장 전 검사 |
| `subtitle_exports.py` | TXT·SRT·VTT·SMI 만들기 |
| `clip_retry.py` | 구간 하나만 다시 인식 |

> 확인할 질문: 체크포인트에 장치(GPU/CPU)를 넣지 않는 이유는? (ENGINEERING 5.5 '판단 근거')

---

## 9단계. 목차 만들기 (`analysis_*.py`)

**목표:** 자막에서 목차(구간 경계·제목·소제목·구간 요약)가 나오는 과정을 안다. 파일이 많으니 아래 순서로 읽는다.

1. `analysis_service.py` `Analyses`: 요청(`request`)과 실행(`execute`). 공통 뼈대는 `derived_runs.py`의 `RunService`다.
2. `analysis_topics.py` `analyze()`: 단계 순서, 체크포인트, 결과 검증.
3. `analysis_embedding.py`: Harrier 모델로 슬라이딩 창 임베딩을 만들어 "주제가 바뀌는 지점" 신호를 계산한다.
4. `analysis_anchor.py` `plan_chapters()`: 이 프로젝트의 목차 알고리즘.
   - `compress_text` → `select_tier` → `split_chunks`: 긴 자막을 Qwen 입력 크기에 맞게 압축하고 청크로 나눈다.
   - Qwen에게 각 구간 시작 발화의 첫 단어들(anchor)을 받고 `find_anchor`·`apply_anchors`로 실제 자막 위치를 찾는다.
   - LABEL(제목·소제목·요약) → `_refine` → `_rebalance` → `snap_to_cues`(경계를 자막 줄에 맞춤).
5. `analysis_model.py` `LlamaTextModel`: llama-server 프로세스를 띄우고 HTTP로 JSON 스키마 제약 생성을 요청한다. GPU 실행기가 실패하면 CPU 실행기로 넘어간다.
6. `analysis_schema.py`(결과 형식), `analysis_validation.py`(검증), `analysis_status.py`(화면에 보일 상태와 '갱신 필요' 판정), `analysis_compat.py`(km101 JSON 조립), `analysis_exports.py`(TXT·VTT·CSV·ZIP), `analysis_routes.py`(API).

> 확인할 질문: LLM 입력이 너무 길면 자르는가, 나누는가? (ENGINEERING 7.1 'LLM 호출' 문단)

---

## 10단계. 전체 요약과 목차별 문제

| 파일 | 하는 일 |
|---|---|
| `summary_service.py` `Summaries` | 요약 요청·실행·상태. 목차가 있어야 시작한다 |
| `summary_context.py` | 목차 제목과 구간 요약으로 요약 입력 만들기 |
| `summary_generation.py` | Qwen으로 요약·키워드 생성 |
| `summary_style.py` | 문체 정리(높임말 → 평서문 등) |
| `question_service.py` `Questions` | `Summaries`를 상속한 문제 생성 서비스 |
| `question_generation.py` | 목차마다 난이도 상·중·하 문제 3개 생성, 형식 검사, 다시 풀기 검증, AIHub 형식 변환 |

문제 생성은 공용 텍스트 모델일 때 LoRA 어댑터 `models/text-analysis/question-lora.gguf`를 함께 올린다. 학습 과정은 `finetuning/README.md`에 있다.

---

## 11단계. 3층: 화면 (`frontend/`)

**목표:** 빌드 없는 정적 JS가 어떻게 서로를 부르는지 안다.

1. `index.html`: 아래쪽 `<script>` 목록의 **순서가 의존 순서**다. 모든 스크립트는 classic `defer`라 최상위 함수·변수가 전역으로 공유된다.
2. `app.js`: 전역 `state`(지금 열린 묶음·선택 영상·편집 초안 등), `api()`(fetch 래퍼: 토큰 첨부, 403이면 토큰을 다시 받아 한 번 더 보냄), `connectEvents()`(SSE 연결), `openBatch()`, `init()`.
3. `downloads.js` 맨 끝에서 `init()`을 부른다. 화면은 여기서 시작한다.
4. 화면 조각별로 읽는다.
   - 처리 현황: `queue-view.js`, `progress-status.js`, `file-waveforms.js`(WaveSurfer)
   - 생성 설정·시작: `generation-controls.js` `start()`
   - 업로드: `upload.js`
   - 자막 검토·편집: `transcript.js`(`renderResult()`, `save()`), `segment-editor.js`, `find-replace.js`, `video-review.js`
   - 목차·요약·문제: `analysis.js`, `whole-summary.js`, `question-view.js`, `json-view.js`, `result-table.js`
   - 기록·일괄 다운로드: `history.js`, `batch-download.js`
5. CSS는 `tokens.css`(디자인 토큰)를 먼저 보고, 화면별 CSS를 본다. 디자인 기준은 [DESIGN.md](DESIGN.md).

> 확인할 질문: 테스트가 전역 `api`를 바꿔 끼울 수 있는 이유는? (`app.js` 머리 주석)

---

## 12단계. 끝까지 따라가기 실습

아래 두 가지를 직접 따라가 보면 지금까지의 단계가 하나로 이어진다. 각 화살표에서 해당 파일을 열어 함수를 찾는다.

**실습 A. 업로드한 영상이 목차 제목으로 화면에 나타나기까지**

`upload.js` → `POST /api/uploads`(`upload_routes.py`) → `Store.register` → `generation-controls.js start()` → `POST /api/batches/{id}/start`(`upload_routes.py`) → `Store.start` + `Worker.submit_batch` → `Worker._run_batches` → `batch` → `_process_job` → `Store.complete`(목차 요청 등록) → `Analyses.execute` → `analysis_topics.analyze` → `analysis_anchor.plan_chapters` → `analysis_runs`에 저장 → SSE → `app.js connectEvents` → `analysis.js`가 목차를 그린다.

**실습 B. 자막 한 줄을 고쳐 저장하면 목차가 왜 '갱신 필요'가 되는가**

`transcript.js save()` → `PUT /api/videos/{id}/subtitles`(`video_routes.py`) → `Store.save`(revision 증가) → `GET /api/videos/{id}/analysis` → `analysis_status.py`가 목차를 만들 때의 자막 구성(줄 ID·시각·빈 줄)과 지금 구성을 비교한다. 문구만 바뀌었으면 그대로 두고, 구성이 바뀌었으면 '갱신 필요'로 표시한다.

---

## 13단계. 테스트로 계약 확인하기 (`bangul-subtitle-windows/tests/`)

코드를 읽다가 "이 동작이 정말 이런가?" 싶으면 해당 테스트를 찾아 읽는다. 테스트 이름이 곧 계약이다.

| 종류 | 파일 | 실행(앱 폴더에서) |
|---|---|---|
| Python 단위·계약 | `test_*.py` | `.venv\Scripts\python.exe -B -m unittest discover -s tests -p "test_*.py"` |
| JS 순수 로직 | `test_*.cjs` | `cd tests && npm test` |
| 브라우저 | `*.spec.cjs` | `cd tests && npx playwright test --project <이름>` |
| 전체 | | `scripts\test.ps1` |

- `test_whitebox_*`: 분기 하나하나를 조건별로 확인한다. 함수의 if 문을 이해할 때 가장 도움이 된다.
- `test_behavior_baseline`, `*_contract`: `fixtures/*.json` 기준 파일과 바이트 단위로 비교한다. 출력 형식을 바꾸면 여기서 먼저 깨진다.
- 테스트는 가짜 모델과 합성 영상을 쓰므로 모델 가중치 없이 돈다.

---

## 14단계. 자주 헷갈리는 점

| 헷갈리는 점 | 설명 |
|---|---|
| batch와 job | batch는 한 번에 올린 묶음(작업), job은 그 안의 영상 한 개다. 결과는 job 단위다 |
| 상태를 정하는 곳 | 상태 문자열은 DB에 있고, 묶음은 `states.py`, 전이표는 `Store` docstring에 있다 |
| 목차·요약·문제 서비스의 공통점 | 모두 `derived_runs.RunService`를 바탕으로 요청 행 → 실행 행 → Worker 큐 → `execute` 순서로 돈다 |
| `DomainError` | 화면에 그대로 보여 줄 오류다. 그 밖의 예외는 `main.py`의 일반 처리기가 500과 일반 안내로 바꾼다 |
| 코드 지문 `code_version` | `backend/app`의 `.py` 내용으로 만든다. 주석만 바꿔도 달라지고, 실행기는 이 값이 다르면 떠 있던 서버를 교체한다 |
| GPU와 CPU | GPU가 있으면 쓰고, 실패하면 그 엔진만 CPU로 넘어간다. 한 번 실패하면 서버를 다시 켤 때까지 CPU로 고정한다 |
| 화면 파일 수정 | 화면 파일은 요청 때마다 디스크에서 읽으므로 서버를 다시 켜지 않아도 바뀐다. `index.html`의 `?v=`는 브라우저 캐시를 피하려고 손으로 바꾸는 표시다 |

---

## 15단계. 용어표

| 용어 | 뜻 |
|---|---|
| 묶음(batch) | 한 번에 등록한 영상들. 시작·정지·생성 범위의 단위 |
| 영상(job) | 처리 결과의 단위 |
| 생성 범위(output stage) | 자막 생성 · 목차 구성 · 내용 요약 · 문제 생성 중 어디까지 만들지 |
| revision | 사용자가 자막을 저장할 때마다 오르는 저장본 번호 |
| 체크포인트 | 음성 인식·목차·요약을 중간부터 이어 하기 위해 저장한 중간 결과 |
| anchor | Qwen이 돌려준 "구간 시작 발화의 첫 단어들". 실제 자막에서 위치를 찾아 경계로 쓴다 |
| Tier(T1~T3) | 영상 길이와 압축 텍스트 길이로 정하는 목차 계획 방식의 단계 |
| km101 | 결과 JSON 형식 이름(reference 결과 파일과 같은 키·순서) |
| SSE | 서버가 화면에 상태 변화를 밀어 보내는 연결(`/api/batches/{id}/events`) |
| 작업 토큰 | 화면이 상태를 바꾸는 요청에 붙이는 값. 서버를 다시 켜면 바뀐다 |
| LoRA | 문제 생성을 위해 Qwen 위에 덧붙인 작은 학습 가중치 |

---

## 다음에 읽을 문서

- [README.md](README.md): 설치·실행·폴더 구조·라이브러리 표
- [docs/ENGINEERING.md](docs/ENGINEERING.md): 요구사항, 처리 순서, 판단 근거, 검증 상태
- [docs/BANGUL_CODE_READING_GUIDE.md](docs/BANGUL_CODE_READING_GUIDE.md), [docs/BANGUL_AFTER_SUBTITLE_READING_GUIDE.md](docs/BANGUL_AFTER_SUBTITLE_READING_GUIDE.md): 더 자세한 정독 순서와 추적 예시
- [docs/SECURITY_INTEGRITY.md](docs/SECURITY_INTEGRITY.md): 보안 경계
- [bangul-subtitle-windows/tests/README.md](bangul-subtitle-windows/tests/README.md): 테스트 분류와 실행 조건
- [BUG_NOTES.md](BUG_NOTES.md): 코드를 읽다 발견한 의심 버그 목록(미수정)
