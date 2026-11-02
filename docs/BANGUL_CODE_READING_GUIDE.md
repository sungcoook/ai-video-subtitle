# 방울자막 코드 정독 가이드

기준: 2026-10-31, 리팩토링 브랜치 `refactor/readable-code`의 소스.
- 줄 번호는 이 시점의 파일 기준이다. 코드가 바뀌면 함수 이름으로 다시 찾는다.
- 이 문서는 "어디를 어떤 순서로, 왜 읽는가"를 맡는다. 각 코드가 "무엇을 받아 무엇을 내보내는가"는 파일 안의 한글 주석(모듈 머리 설명, 함수 docstring)에 적혀 있다. 둘을 같이 본다.
- 현재 사양과 판단 근거는 [ENGINEERING.md](ENGINEERING.md)가 기준이다. 이 문서는 학습 순서만 제시한다.

경로는 모두 저장소 루트 기준이다. 앱 소스는 `bangul-subtitle-windows/` 아래에 있다.

자막이 저장된 뒤(목차·전체 요약·키워드·km101 JSON)만 더 자세히, reference(water_STT) 단계와 대조하며 읽으려면 [BANGUL_AFTER_SUBTITLE_READING_GUIDE](BANGUL_AFTER_SUBTITLE_READING_GUIDE.md)를 본다(이 문서의 12~14절을 확장한 것).

## 1. 먼저 전체 구조를 잡기

| 부분 | 역할 | 시작점 |
|---|---|---|
| 런처 | 설치 확인, 모델 준비, 서버 실행, Chrome 열기 | `방울자막 실행.bat` → `bangul-subtitle-windows/start_windows.bat` → [run_windows.py](../bangul-subtitle-windows/run_windows.py) |
| 백엔드 | FastAPI 서버. 업로드, 단일 Worker(음성 인식→목차→제목→요약), SQLite 저장, 다운로드 | [backend/app/main.py](../bangul-subtitle-windows/backend/app/main.py) |
| 프런트엔드 | 빌드 없는 정적 HTML·JS. 처리 현황, 검토·편집 화면 | [frontend/index.html](../bangul-subtitle-windows/frontend/index.html), [frontend/app.js](../bangul-subtitle-windows/frontend/app.js) |
| 테스트 | unittest(백엔드 계약), Node(화면 계산), Playwright·CDP(실제 Chrome 화면) | [tests/](../bangul-subtitle-windows/tests) |

**실제 실행 흐름** (영상 하나가 결과가 되기까지):

```text
방울자막 실행.bat
  → start_windows.bat: Python 환경 확인 → download_models.py --check → prepare_analysis.py --check
  → run_windows.py main(): 실행기 잠금 → 빈 포트(8000~8020) → 자식 프로세스 "--serve PORT"
      → uvicorn → main.create_app() → lifespan: Store·Worker·Analyses·Summaries… 생성
  → Chrome 이 http://127.0.0.1:PORT 를 연다 → index.html + JS 들

화면에서 영상 등록 (upload.js uploadFiles)
  → POST /api/uploads (upload_routes.uploads) → 파일 저장·검사 → Store.register (jobs: waiting)
화면에서 "자막 생성" (generation-controls.js start)
  → POST /api/batches/{id}/start → Store.start (jobs: queued) → Worker.submit_batch
Worker 스레드 (worker.py run → batch)
  → 영상 하나: _process_job (Whisper 음성 인식, 체크포인트)
      → Store.complete: 자막 저장 + 같은 트랜잭션에서 "목차 요청"·"요약 요청" 기록
  → _finish_video: Analyses.execute (Harrier 창 신호 → Qwen anchor 목차·제목·소제목·구간 요약) → Summaries.execute (Qwen 전체 요약·키워드)
  → 다음 영상
화면은 SSE(GET /api/batches/{id}/events)로 1초마다 진행 상태를 받는다 (app.js connectEvents)
검토 화면: GET /api/videos/{id}/subtitles (자막), /analysis (목차), /summary (요약)
```

## 2. 읽는 방법과 기록 양식

각 단계에서 아래 다섯 가지를 직접 써 보고 다음으로 넘어간다.

1. **입력:** 어떤 형식으로 받는가? 단위(초 / 정수 ms), revision 번호, 상태 문자열을 확인한다.
2. **처리:** 핵심 규칙은 무엇이고, 어떤 함수를 부르는가?
3. **출력:** 누가 받아 어디에 쓰는가? DB 테이블, 파일, 화면 중 어디에 나타나는가?
4. **상태:** DB·파일·전역 객체(`state`, `app.state`)를 읽거나 바꾸는가? 잠금(`control`, `lock`)이나 트랜잭션(`BEGIN IMMEDIATE`)을 잡는가?
5. **실패:** `DomainError`(사용자에게 보이는 문구)를 던지는가, 실패 상태를 기록하고 계속하는가, 원래 값을 유지하는가?

모르는 함수가 나올 때마다 끝까지 따라가지 않는다. 이름과 입출력만 적어 두고 지금 흐름을 먼저 끝낸 뒤, 아래 순서대로 채운다.

## 3. 권장 정독 순서

### 01. 무엇을 만드는 앱이고 결과는 어떤 모양인가

읽기: [PRODUCT.md](../PRODUCT.md) → [ENGINEERING.md 2절(확정 요구사항)](ENGINEERING.md) → [subtitle_exports.py](../bangul-subtitle-windows/backend/app/subtitle_exports.py) 머리 설명 → [analysis_compat.py](../bangul-subtitle-windows/backend/app/analysis_compat.py) 머리 설명.

- 결과는 영상 한 개 단위다(R-06).
  - 자막 파일: TXT·SRT·VTT·SMI
  - 목차(schema v5: 제목·소제목·구간 요약·시작·끝·소유 자막 ID)
  - 전체 요약(한 문단)과 키워드. km101 JSON은 reference 결과 파일과 같은 형식
- `subtitle_exports.export_text`가 자막 파일 바이트를 만든다. 목차 파일은 `analysis_exports.export_files`가 만든다.
- 이 단계에서는 알고리즘을 보지 않는다.

**확인 질문:** "원본 인식 자막과 사용자가 저장한 자막은 각각 어디에 있고, 다운로드는 어느 쪽을 쓰는가?" (힌트: 저장본만 쓴다. 06에서 확인)

### 02. 설치와 실행: 한 번 클릭으로 앱이 열리기까지

읽기: `start_windows.bat`(REM 주석) → [windows_environment.py](../bangul-subtitle-windows/windows_environment.py) → [download_models.py](../bangul-subtitle-windows/download_models.py) `missing:163`, `download:181` → [run_windows.py](../bangul-subtitle-windows/run_windows.py) `main:470` → `run_locked:421` → `start_server:343` → `serve:536`(`kill_children_with_server:494`).

- 런처는 부모·자식 두 프로세스로 나뉜다.
  - 부모: 잠금(`launcher_lock:150`)을 잡고, 포트를 고르고(`find_port:212`), 준비가 끝나면 Chrome을 연다(`open_chrome:281`).
  - 자식: `--serve PORT`로 uvicorn을 띄운다.
- 실행 중에는 모델을 내려받지 않는다. 다운로드는 설치 단계에서만 한다.

**확인 질문:** "앱이 이미 떠 있을 때 다시 실행하면 무슨 일이 일어나는가?" (`find_running_app:203`, `use_existing_app:412`)

### 03. 설정과 모델 위치

읽기: [config.py](../bangul-subtitle-windows/backend/app/config.py) 전체(짧다).

- `Settings`의 필드는 환경 변수(`SUBTITLE_*`)에서 온다. 테스트는 `Settings(root=임시폴더)`로 격리한다.
- `model_path()`가 None이면 화면의 시작 버튼이 막힌다. 다른 모델로 몰래 대체하지 않는다.

**확인 질문:** "`SUBTITLE_MODEL_TURBO`를 지정하면 찾는 순서가 어떻게 바뀌는가?"

### 04. 앱 조립과 보안 관문

읽기: [main.py](../bangul-subtitle-windows/backend/app/main.py) 머리 설명 → `create_app:274` → lifespan(생성 순서 그림) → `build_services:131` → `SecurityGuard:192`(순수 ASGI 보안 검사) → [instance_lock.py](../bangul-subtitle-windows/backend/app/instance_lock.py).

- 모든 쓰기 요청은 세 가지를 통과해야 한다: same-origin 검사, `X-Workspace-Token` 일치, 종료 중이 아님. 화면 쪽은 `app.js api:112`가 토큰을 붙인다.
- 라우트는 파일별로 등록한다. 등록 순서 자체가 테스트(`test_behavior_baseline`)로 고정되어 있다.
  - [upload_routes.py](../bangul-subtitle-windows/backend/app/upload_routes.py)
  - [video_routes.py](../bangul-subtitle-windows/backend/app/video_routes.py)
  - [batch_routes.py](../bangul-subtitle-windows/backend/app/batch_routes.py)
  - [batch_download_routes.py](../bangul-subtitle-windows/backend/app/batch_download_routes.py)
  - [analysis_routes.py](../bangul-subtitle-windows/backend/app/analysis_routes.py)
  - [history.py](../bangul-subtitle-windows/backend/app/history.py)
- 요청 본문 형식은 [api_models.py](../bangul-subtitle-windows/backend/app/api_models.py)에 있다.
- 첫 회독에서는 정적 파일 MIME, root_path 프록시 처리는 건너뛴다.

**확인 질문:** "다른 사이트에서 이 서버로 POST하면 어느 줄에서 막히고, 응답 문구는 무엇인가?"

### 05. 저장소: 테이블과 상태 전이

읽기: [store_schema.py](../bangul-subtitle-windows/backend/app/store_schema.py) → [store.py](../bangul-subtitle-windows/backend/app/store.py) `Store` 클래스 docstring(상태 전이표) → `register:244` → `start:454` → `claim_job:612` → `complete:634` → `request_stop:535` → `finish_batch:709` → `recover:172`.

- 원본 보존 장치가 두 겹이다. `segments.original_text`와 `recognition_originals`는 트리거로 수정·삭제가 막혀 있다. 예외는 초기화 의도(`reset_intents`)가 기록된 묶음뿐이다.
- 상태를 바꾸는 쓰기는 대부분 `BEGIN IMMEDIATE`로 시작한다. API 스레드와 Worker 스레드가 같은 행을 엇갈려 바꾸지 않게 하려는 것이다.
- `complete`는 자막을 저장하는 같은 트랜잭션 안에서 목차·요약 요청을 남긴다(`analysis_registration`, `summary_registration` 훅). 그래서 자막은 저장됐는데 요청이 빠지는 일이 없다.

**확인 질문:** "앱이 처리 도중 꺼졌다가 다시 켜지면 `processing` 상태의 영상은 어떻게 되는가? 체크포인트가 있을 때와 없을 때를 나눠 답한다." (`recover:169`)

### 06. 업로드: 파일이 작업 목록에 들어가기까지

읽기: [upload_routes.py](../bangul-subtitle-windows/backend/app/upload_routes.py) `uploads:60` → [upload_guard.py](../bangul-subtitle-windows/backend/app/upload_guard.py)(ASGI 미들웨어, 용량·여유 공간) → [upload_transfer.py](../bangul-subtitle-windows/backend/app/upload_transfer.py) → [upload_storage.py](../bangul-subtitle-windows/backend/app/upload_storage.py) → [media_probe.py](../bangul-subtitle-windows/backend/app/media_probe.py) → [file_safety.py](../bangul-subtitle-windows/backend/app/file_safety.py).

화면 쪽: [frontend/upload.js](../bangul-subtitle-windows/frontend/upload.js) `uploadFiles:26`(XHR 진행률), `droppedFiles:109`(폴더 끌어다 놓기).

- 여러 파일 중 일부만 거부되면 나머지는 등록된다(부분 성공). 실패한 파일의 조각은 지운다.
- 오디오 트랙이 없는 영상은 등록 단계에서 거부한다.

**확인 질문:** "한 요청에 8GB를 넘게 보내면 어디서 막히는가? 파일 하나가 2GB를 넘으면?"

### 07. Worker: 한 줄로 세워 처리하는 스레드

읽기: [worker.py](../bangul-subtitle-windows/backend/app/worker.py) 머리 설명(원칙 5개, 큐 항목 형식) → `run:343` → `_dispatch:378` → `batch:485` → `_finish_video:523` → `release_text_models:270`, `prepare_text_model:288` → `health:123`.

- 무거운 일은 전부 이 스레드 하나가 한다. 두 LLM이 동시에 메모리에 있지 않게 하는 것이 핵심 규칙이다.
- `_finish_video`는 목차·요약을 큐에 넣지 않고 그 자리에서 실행한다. 자기 큐를 기다리면 교착되기 때문이다.
- 일시중지를 누르면 목차·제목·요약은 llama-server를 닫아 바로 끊고(`pause`, 재시작 때 이어 함), 음성 인식은 지금 디코딩 창이 끝나면 멈춘다. 시작하지 않은 단계는 보류한다.

**확인 질문:** "영상 A의 목차 모델 파일이 없으면 영상 B의 음성 인식은 시작되는가?" (`_finish_video`가 False를 돌려주는 경우)

### 08. 음성 인식과 체크포인트(이어 하기)

읽기: [worker.py](../bangul-subtitle-windows/backend/app/worker.py) `_process_job:557` → `inference_options:665` → [checkpoints.py](../bangul-subtitle-windows/backend/app/checkpoints.py) 머리 설명 → `open:177` → `prepare:204` → `transcribe:250` → [recognition_model.py](../bangul-subtitle-windows/backend/app/recognition_model.py).

- 재개 위치(cursor)는 VAD로 압축한 음성 위의 **디코더 seek** 위치다. 자막 끝 시각이 아니다. "다음 디코딩 창이 시작됐다"는 것이 앞 창이 다 끝났다는 증거다.
- 체크포인트의 신원(identity)에는 원본 해시, 모델 파일 크기·시각, 추론 옵션, 분할 정책이 들어 있다. 하나라도 다르면 이어 하지 않고, 처음부터 할지 사용자에게 묻는다.
- `text-context-v2`: 앞 구간 프롬프트에서 시각 토큰과 쉼표 토큰을 뺀다. 앞부분의 시각 패턴이 뒤로 번지는 것과, 쉼표 많은 문맥을 따라 해 쉼표가 계속 늘어나는 것을 줄인다.

**확인 질문:** "음성 인식 도중 일시중지하고 재시작하면, 이미 인식한 구간을 다시 인식하는가?"

### 09. 자막 나누기: 자동·가독성·문장·시간

읽기: [segmentation.py](../bangul-subtitle-windows/backend/app/segmentation.py) `segment_subtitles:57` → [subtitle_results.py](../bangul-subtitle-windows/backend/app/subtitle_results.py) → [subtitle_reflow.py](../bangul-subtitle-windows/backend/app/subtitle_reflow.py) 머리 설명 → `readable_regroup:135` → `_partition:510`, `_cue_shape_cost:484` → [sentence_segmentation.py](../bangul-subtitle-windows/backend/app/sentence_segmentation.py) → [adaptive_segmentation.py](../bangul-subtitle-windows/backend/app/adaptive_segmentation.py)(공용 계약 모듈).

- 원칙: 원문을 새로 만들거나 시각을 비례 보간하지 않는다. 실제 단어 시각으로만 다시 나누고, 안전한 후보가 없으면 원래 구간을 유지한다.
- 재구성 판단 내역(audit)을 저장하지 못하면 변환 자체를 채택하지 않는다(`store.complete`).
- 첫 회독에서는 `AnchorSettings` 의 수치를 외우지 않는다. 각 값이 어느 단계(청크·매칭·REBALANCE)에 쓰이는지만 본다.

**확인 질문:** "1~2어절짜리 짧은 자막이 연달아 나오면 어떻게 처리되고, 어떤 경우에 '분할 검토 필요'가 남는가?"

### 10. 저장·revision·원본 비교·내보내기

읽기: [segment_edits.py](../bangul-subtitle-windows/backend/app/segment_edits.py) 머리 설명 → [store.py](../bangul-subtitle-windows/backend/app/store.py) `save:757` → `preview:798` → `result:392` → [video_routes.py](../bangul-subtitle-windows/backend/app/video_routes.py) `PUT /subtitles:90`, `download:151` → [subtitle_exports.py](../bangul-subtitle-windows/backend/app/subtitle_exports.py) `export_text:101`.

- 저장할 때마다 `revisions`에 전체 사본이 쌓이고 `jobs.revision`이 1 오른다.
- 병합·분할한 저장본은 행마다 `source_ids`로 원본 행과 연결된다. 원본 비교 화면은 인덱스나 시간이 아니라 이 연결로 짝을 짓는다.
- 다른 화면에서 먼저 저장했으면 revision이 맞지 않아 409가 난다(충돌 검사).

**확인 질문:** "텍스트만 고친 저장과 구간을 합친 저장은 DB에 어떻게 다르게 남는가?"

### 11. 목차 ① 요청·실행·상태 판정

읽기: [analysis_requests.py](../bangul-subtitle-windows/backend/app/analysis_requests.py) `register_source:24` → [analysis_schema.py](../bangul-subtitle-windows/backend/app/analysis_schema.py) `capture_source:217`, `snapshot_hash:172` → [analysis_service.py](../bangul-subtitle-windows/backend/app/analysis_service.py) 머리 설명(상태 전이) → `recover:180` → `execute:287` → [analysis_status.py](../bangul-subtitle-windows/backend/app/analysis_status.py) `current:36`.

- 요청할 때 자막을 "고정 입력(snapshot)"으로 얼려 둔다. 실행 도중 사용자가 자막을 고쳐도 그 실행은 얼린 입력으로 끝나고, 결과는 "갱신 필요"로 표시된다.
- 화면에 보여 줄 수 있는 결과는 schema v5이면서 revision·해시·파이프라인·설정 지문이 모두 지금과 맞는 것뿐이다. 하나라도 다르면 `stale`이다.

**확인 질문:** "목차 생성 중에 자막을 저장하면 실행 중인 목차는 어떻게 되고, 화면에는 무엇이 보이는가?"

### 12. 목차 ② 계획: Harrier 창 신호와 Qwen anchor (reference 방식)

읽기: [analysis_topics.py](../bangul-subtitle-windows/backend/app/analysis_topics.py) `analyze` → [analysis_anchor.py](../bangul-subtitle-windows/backend/app/analysis_anchor.py) 머리 설명(흐름·reference와 다른 점) → `window_signal` → `plan_chapters` → `split_chunks` → `find_anchor`·`apply_anchors`·`resolve_boundaries` → `_refine`·`_rebalance` → `snap_to_cues` → [analysis_embedding.py](../bangul-subtitle-windows/backend/app/analysis_embedding.py).

- 경계는 "임베딩이 의심 구간을 고르고 Qwen이 구간 시작 발화를 인용(anchor)해 정한다". 인용 문장을 단어 목록에서 퍼지 매칭(difflib)해 시각을 얻고, 마지막에 가장 가까운 자막 시작으로 옮긴다.
- 상수는 `AnchorSettings` 하나에 모여 있고 전부 지문에 들어간다(reference 출처는 [REFERENCE_PIPELINE_ANALYSIS_20261101](REFERENCE_PIPELINE_ANALYSIS_20261101.md)).
- 모델 호출은 `_Caller.ask`가 하며 토큰 예산을 넘으면 입력 텍스트를 줄인다. 응답은 JSON 스키마로 제한된다.

**확인 질문:** "anchor 를 못 찾으면 경계는 어디로 가는가? 30초보다 가까운 경계는 어떻게 되는가?"

### 13. 목차 ③ 제목·소제목·구간 요약: LABEL

읽기: [analysis_anchor.py](../bangul-subtitle-windows/backend/app/analysis_anchor.py) `plan_chapters` 안의 `label`(넘치면 `label_in_parts` → `LABEL_MERGE_PROMPT`) → `LABEL_PROMPT`·`LABEL_SCHEMA` → `fallback_title` → [analysis_model.py](../bangul-subtitle-windows/backend/app/analysis_model.py)(llama-server 수명, JSON 스키마 제약 생성) → [analysis_validation.py](../bangul-subtitle-windows/backend/app/analysis_validation.py) `check_evidence`·`korean`.

- 구간마다 요청 하나로 제목·소제목 2~4개·구간 요약을 받는다. 제목이 원문에 없는 숫자·한자·번역이면 실패시키지 않고 원문 첫 문장 20자로 바꾼다.
- 같은 (시작, 끝) 구간은 한 번만 요청한다(REFINE·REBALANCE 뒤 경계가 바뀐 구간만 다시).

**확인 질문:** "LABEL 응답의 title 이 '구간 3' 처럼 자리표시자면 어떻게 되는가?"

### 14. 전체 요약과 키워드

읽기: [summary_service.py](../bangul-subtitle-windows/backend/app/summary_service.py) 머리 설명(analysis와 다른 점) → `register:61` → `status:141` → `execute:396` → [summary_generation.py](../bangul-subtitle-windows/backend/app/summary_generation.py) 머리 설명 → `cascade` → `generate` → [summary_context.py](../bangul-subtitle-windows/backend/app/summary_context.py) → [diagnostics.py](../bangul-subtitle-windows/backend/app/diagnostics.py).

- 흐름: 목차별 "제목 + 구간 요약" 목록 → Qwen 요청 1회 → `summary`(한 문단)와 `tags`(키워드 목록). reference `Summarizer` cascade 모드다.
- 전문은 넣지 않는다. 그래서 자막을 고쳐 저장하면 목차를 갱신해야 요약에 반영된다.
- 내용 검증기로 결과를 거부하지 않는다. 확인하는 것은 응답 구조, 문맥 초과, 출력 잘림뿐이다(ENGINEERING 7.2).
- 요약은 "현재 목차"(제목·소제목·구간 요약·소유 구간의 해시)에 묶인다. 목차가 갱신되면 요약도 갱신 필요가 된다.

**확인 질문:** "km101 JSON 의 tag_all_text 는 어디서 오고, 요약이 아직 없으면 무엇이 들어가는가?" (힌트: `analysis_compat.current_summary`)

### 15. 묶음 다운로드·초기화·작업 기록

읽기: [batch_export_plan.py](../bangul-subtitle-windows/backend/app/batch_export_plan.py) → [batch_download.py](../bangul-subtitle-windows/backend/app/batch_download.py) `plan:126`과 머리 설명(계획→확인→생성→임대/TTL) → [reset_jobs.py](../bangul-subtitle-windows/backend/app/reset_jobs.py) 머리 설명(초기화 일지 상태 기계) → `plan:234` → `reset:247` → `purge:266`(휴지통 영구 삭제) → `finish:308` → `recover:347` → [history.py](../bangul-subtitle-windows/backend/app/history.py) → [workflow_status.py](../bangul-subtitle-windows/backend/app/workflow_status.py) `snapshot:51`.

- 계획 확인값(`plan_key`)은 사용자가 확인한 계획과 실제 실행할 계획이 같다는 증거다. 그사이 무언가 바뀌면 409가 난다.
- 초기화는 "격리 폴더로 이동 → DB 삭제 → 영구 삭제" 순서다. 각 단계를 `reset_intents`에 기록하므로, 중간에 꺼져도 다음 시작 때 이어서 끝낸다.

**확인 질문:** "일괄 ZIP을 받는 중에 그 묶음을 초기화하면 어떻게 되는가?"

### 16. 프런트엔드 ① 전역 상태와 서버 연결

읽기: [index.html](../bangul-subtitle-windows/frontend/index.html)(스크립트 로드 순서와 구획 주석) → [app.js](../bangul-subtitle-windows/frontend/app.js) `state:29` → `api:112` → `connectEvents:250`(SSE와 늦은 응답 규칙) → `openBatch:303` → `selectJob:347` → `loadResult:364` → `init:392`.

- classic `defer` 스크립트끼리는 전역 이름(`state`, `api`, `renderResult`…)을 함께 쓴다.
- `init()`은 마지막 조각인 [downloads.js](../bangul-subtitle-windows/frontend/downloads.js) 끝에서 부른다. 모든 함수가 정의된 뒤에 시작하게 하려는 것이다.
- `state.version`은 늦게 도착한 옛 응답이 새 화면을 덮어쓰지 않게 하는 번호표다.

**확인 질문:** "다른 창에서 같은 영상의 자막을 저장하면, 내가 편집 중일 때와 아닐 때 화면이 각각 어떻게 반응하는가?"

### 17. 프런트엔드 ② 생성 제어·처리 현황

읽기: [generation-controls.js](../bangul-subtitle-windows/frontend/generation-controls.js) `controlState:125` → `startReason:142` → `updateControls:160` → `controlGeneration:323` → [queue-view.js](../bangul-subtitle-windows/frontend/queue-view.js) `renderQueue:41` → [progress-status.js](../bangul-subtitle-windows/frontend/progress-status.js) `render:83` → [file-waveforms.js](../bangul-subtitle-windows/frontend/file-waveforms.js) `tick:99`(과거 결함 주석).

- 처리 현황(`progress-status.js`)은 영상 목록에서 고른 영상(`state.selected`) 기준으로 그린다. 고른 영상이 없을 때만 처리 중인 영상을 스스로 고른다.
- `controlState`는 DOM 없이 계산하는 순수 함수다. 그래서 Node 테스트(`test_frontend_values.cjs`)가 이 함수를 잘라 실행해 값을 고정한다.

**확인 질문:** "시작 버튼이 비활성일 때 그 아래 안내 문구는 어떤 우선순위로 정해지는가?"

### 18. 프런트엔드 ③ 검토·편집 화면

읽기: [transcript.js](../bangul-subtitle-windows/frontend/transcript.js) `renderResult:136` → `save:212` → `inlineDiff:267` → [segment-editor.js](../bangul-subtitle-windows/frontend/segment-editor.js)(병합·분할·시간 수정·구간 다시 인식) → [video-review.js](../bangul-subtitle-windows/frontend/video-review.js)(플레이어·자막 따라가기) → [analysis.js](../bangul-subtitle-windows/frontend/analysis.js)·[whole-summary.js](../bangul-subtitle-windows/frontend/whole-summary.js)(목차/요약 패널: 위 전체 요약, 아래 목차와 목차별 요약) → [korean-review.js](../bangul-subtitle-windows/frontend/korean-review.js)·[dictionary-learning.js](../bangul-subtitle-windows/frontend/dictionary-learning.js)(용어 사전).

- 화면 DOM은 `node()`/`textContent`로만 만든다. innerHTML을 쓰지 않는다(자막 안의 `<script>` 같은 문자열이 실행되지 않게).
- 저장 요청 중에 계속 입력한 글자, IME 조합 중인 글자를 잃지 않는 처리가 `save`에 있다.

**확인 질문:** "저장하지 않은 구간 병합이 있을 때 목차 항목을 누르면 왜 이동하지 않는가?"

### 19. 테스트로 계약 확인하기

읽기:
- [tests/test_behavior_baseline.py](../bangul-subtitle-windows/tests/test_behavior_baseline.py)와 `tests/fixtures/behavior_baseline.json`: 출력 바이트·파일명·라우트 순서
- `test_worker_pipeline_contract.py`: Worker 호출 순서
- `test_file_contracts.py`: 업로드·ZIP 계획
- `test_frontend_values.cjs`: 화면 계산
- `*.spec.cjs`, `run_*_browser.py`: 실제 Chrome

- "바꾸면 안 되는 것"은 이 특성화 테스트들이 지킨다. 리팩토링 기록은 [REFACTORING.md](REFACTORING.md)에 있다.

**확인 질문:** "SRT 줄바꿈 하나를 바꾸면 어느 테스트가 깨지는가?"

## 4. 끝까지 따라가 볼 추적 예시

### 예시 A: 업로드한 영상이 검토 화면에 목차 제목으로 나타나기까지

1. `upload.js uploadFiles` → POST /api/uploads → `upload_routes.uploads` → `Store.register` (jobs.state = waiting)
2. `generation-controls.js start` → POST /start → `Store.start`(queued, 모델 이력 기록) → `Worker.submit_batch`
3. `Worker.run` → `_dispatch` → `batch` → `Store.claim_job`(processing) → `_process_job` → `Checkpoints.transcribe`
4. `Store.complete` → segments·recognition_originals 저장 + `register_source`(analysis_requests: pending) + 요약 `register`
5. `_finish_video` → `Analyses.recover(job_id, enqueue=False)` (pending → materialized, analysis_runs queued) → `Analyses.execute`
6. `analyze` → `window_signal`(Harrier) → `plan_chapters`(Qwen PLAN·LABEL·REFINE·REBALANCE) → `snap_to_cues` → `assemble` → analysis_runs.result (schema v5)
7. 화면: `analysis.js refresh` → GET /api/videos/{id}/analysis → `Analyses.status` → `analysis_status.current` → 목차/요약 패널의 목차 목록(제목 아래 목차별 요약)과 자막 앞의 제목(`owned_segment_ids`의 첫 ID)

### 예시 B: 자막 한 줄을 고쳐 저장하면 요약이 왜 "갱신 필요"가 되는가

1. `transcript.js save` → PUT /subtitles → `Store.save` → revisions에 새 사본, jobs.revision + 1
2. `analysis_status.current`: 저장된 목차의 `source_revision`이 지금 revision과 다르다 → `stale` → `available=False`
3. 요약(`Summaries.status`)도 자막 revision·해시와 목차가 같아야 현재 결과로 본다 → 갱신 필요
4. 사용자가 "갱신"을 누르면 새 요청이 생긴다. 이전 리비전 기준의 대기 요청은 cancelled가 되고, 실행 중인 요청은 먼저 취소해야 한다(409).

## 5. 용어표

| 용어 | 뜻 | 주로 보는 곳 |
|---|---|---|
| batch(묶음) | 한 번에 등록·실행하는 영상 모음. 결과 단위는 아니다 | `store.py` |
| job | 영상 하나의 처리 기록 | `store.py` |
| revision | 사용자가 자막을 저장한 횟수. 0은 인식 직후 | `segment_edits.py`, `store.save` |
| recognition original | 음성 인식 원본(수정·삭제 금지) | `store_schema.py` 트리거 |
| source_ids | 구조 편집본 행이 어느 원본 행에서 왔는지 | `segment_edits.normalize_structure` |
| checkpoint | 음성 인식 이어 하기 기록(확정 디코딩 창 단위) | `checkpoints.py` |
| snapshot(고정 입력) | 목차·요약 요청 시점에 얼려 둔 자막 | `analysis_schema.capture_source` |
| fingerprint(지문) | 파이프라인·모델·설정을 묶은 해시. 바뀌면 옛 결과는 갱신 필요 | `analysis_topics.fingerprint`, `summary_generation.fingerprint` |
| stale(갱신 필요) | 결과가 지금 자막·설정과 맞지 않음 | `analysis_status.current` |
| chapter_id / owned_segment_ids | 목차 ID와 그 목차가 소유한 자막 ID들 | `analysis_topics.validate_new_chapters` |
| plan_key | 일괄 다운로드·초기화 계획 확인값 | `batch_export_plan.py`, `reset_jobs.py` |
| DomainError | 사용자에게 그대로 보여 줄 수 있는 예상된 실패 | `errors.py` |
