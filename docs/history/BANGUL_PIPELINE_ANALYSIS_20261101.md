# 방울자막 자막 이후 처리 현재 사양 — 코드 정독 결과

상태: **2026-11-01 코드 정독·테스트 기준선 측정 완료, 제품 코드 변경 없음.** `bangul-subtitle-windows/`가 음성 인식 뒤에 목차·전체 요약을 어떻게 만들고 저장·표시·내려받는지를 코드만 근거로 적는다. 줄 번호는 `bangul-subtitle-windows/backend/app/` 기준(프런트·테스트는 경로 명시). reference와의 대조와 이식 결정은 [PORT_GAP_ANALYSIS_20261101](PORT_GAP_ANALYSIS_20261101.md)에 있다.

## 1. 전체 흐름

```
Worker._process_job (STT) → store.complete(job_id, segments)                     worker.py:533-604, store.py:634-
    └ 같은 트랜잭션: recognition_originals 저장(words 포함) + analysis_registration → analysis_requests(pending)
                                             + summary_registration  → summary_runs(pending)      store.py:701-706
Worker._finish_video → Analyses.recover(job, enqueue=False) → Analyses.execute(run_id)         worker.py:502-527
    └ analysis_topics.analyze: Harrier 경계(detect_boundaries) → refine → Qwen 제목(title_chapters) → assemble → analysis_runs.result
  → Summaries.recover → Summaries.execute → summary_generation.generate → summary_runs.result
화면: GET /api/videos/{id}/analysis (analysis_status.current) / GET …/summary (Summaries.status)
다운로드: GET …/analysis/download?format=txt|json|vtt|km101|zip (analysis_exports + analysis_compat.km101), 묶음 ZIP(batch_download)
```

- 단일 Worker 스레드. 영상별 순서 STT → 목차 경계 → 목차 제목 → 전체 요약, 한 영상이 끝나야 다음 영상 STT(`worker.py:9-12, 464-527`). 모델은 STT → Harrier → Qwen 순으로 하나씩만 메모리에 둔다(`worker.py:13-16, 249-271`, `analysis_topics.py:124-131`).
- 자동 시작: 실제 실행(`model_factory=None`)에서 목차·요약 모두 켠다(`main.py:159-178`). 사용자 수동 요청은 POST(`analysis_routes.py:45-55`).
- 요약은 완료된 목차가 있어야 하며(`CHAPTERS_REQUIRED`, `summary_service.py:290-308`), 요청 시점 목차를 `chapter_snapshot`에 고정한다.

## 2. 입력 고정(snapshot)과 무효화

- `capture_source(db, job_id)`가 revision 0이면 `segments.original_text`, 그 외 `revisions.content`의 `saved_text`를 읽어 `SourceSnapshot`(media·segments[id,start_ms,end_ms,text]·recognition_original[sequence,start_ms,end_ms,text])으로 고정한다(`analysis_schema.py:118-158, 217-273`). 시간은 정수 ms.
- 해시: `source_hash`(자막만), `snapshot_hash`(전체). 결과·요청·실행이 모두 이 해시와 `config_fingerprint`(모델·설정 지문)를 비교해 어긋나면 `stale`(`analysis_status.py:57-76`, `summary_service.py:193-209`). 요약은 추가로 `chapter_hash`(`summary_context.chapter_digest`)가 현재 목차와 같아야 current다.
- 자막을 저장(revision 증가)하면 기존 목차·요약은 stale이 되고 다운로드는 409다(`analysis_status.py:102-103`).
- **단어 타임스탬프**: `inference_options`가 `word_timestamps=True`(`worker.py:647-648`)이고 `checkpoints.transcribe`가 `raw['words']`를 넣어(`checkpoints.py:354-362`) `store.complete`가 `recognition_originals.content`에 그대로 저장한다(`store.py` complete 58-59행). DB 실측: 28행 중 11행에 `words`가 있음(옛 작업은 없음). `SourceSnapshot`에는 words가 들어가지 않는다 → reference anchor 매칭을 쓰려면 snapshot 또는 별도 경로로 words를 전달해야 한다.

## 3. 목차 (analysis_*)

### 3.1 경계 — Harrier 임베딩 + 전역 DP (`analysis_boundaries.py`, `analysis_embedding.py`, `analysis_refinement.py`)

- 문맥 단위: 자막을 목표 100자(상한 420자·30초)로 묶음(`context_units` `:227-258`, `BoundarySettings` `:124-215`, 환경변수 `SUBTITLE_BOUNDARY_*`).
- 임베딩: `microsoft/harrier-oss-v1-270m` 로컬(`models/harrier`), last-token pooling, L2, float32, batch 4, 512토큰 초과는 반 분할 가중합(`analysis_embedding.py:29-44, 158-200`).
- 경계 점수: 창 (2,4,8,16) 단위의 1−cos 평균 → robust z, TextTiling depth, 담화 단서 정규식(전환 가산/이어짐 감산), 명시 목차 힌트(`boundary_features` `:403-492`, 가중치 `:93-117`).
- 전역 DP: 가중 SSE + 벌점×(K−1) − 보상×경계점수, K 1..12, 최소 600자·30초(`segment_dp` `:597-692`). 선택 여유가 벌점의 15% 미만이면 `count_selection_is_close` 진단.
- 보정: 경계 ±30초 안의 자막 시작점 후보 ≤8개를 어휘 점수 + Harrier 좌우 180자 contrast로 평가, gain ≥ .30이면 이동(`refine_boundaries` `analysis_refinement.py:225-331`).
- 출력 `chapters[{id 'chapter-001', owned_segment_ids, start_ms, end_ms}]`, 경계는 항상 **기존 자막 사이**이며 `validate_coverage`로 전체 소유·순서를 강제(`analysis_validation.py:67-81`). 실측 진단: 1,661초 영상 85단위 임베딩 133개, 경계 56초(`analysis_runs` 결과).

### 3.2 제목 — Qwen (`analysis_generation.py`)

- 목차마다 발췌(시작 6자막 + 분산 6지점 + 도입 ≤6지점, 목차당 ≤700토큰, 말줄임 발화 제외)(`:80-139`) → `TITLE_PROMPT`(`:92-98`, "짧은 한국어 명사형 제목 하나… 번호·요약·영어 번역을 쓰지 않는다") + JSON 스키마(`chapter_id` enum, 개수 고정 `:160-165`) → `model.generate(prompt, schema, check)`.
- 전체 발췌가 `source_token_budget`(2,800)을 넘으면 반 분할 재귀(`:180-213`). 검증: ID 1:1, 원문에 없는 숫자·한자 금지(`check_evidence`), 한국어 강제(`korean` `:57-68` — 영문 약어는 원문에 있는 것만) → 실패 코드가 재시도 가능하면 힌트 붙여 1회 더(총 2회).
- `title_scope`(제목 글자 첫 출현이 max(45초, 18%)보다 늦으면 검토 표시)와 1회 상위 제목 보완(`:247-281`). **소제목·구간 요약은 만들지 않는다.**
- 결과 chapters 필드는 정확히 `{id, owned_segment_ids, start_ms, end_ms, title, source_segment_ids}`(`analysis_topics.py:40-41, 70`).

### 3.3 서비스·저장 (`analysis_service.py`, `analysis_requests.py`, `analysis_status.py`, `analysis_compat.py`)

- `analysis_requests`(pending → materialized/cancelled) → `analysis_runs`(queued → running → completed/failed/cancelled; 종료·일시중지는 queued 복귀)(`analysis_service.py:13-17`). 체크포인트: 경계 저장 진행률 .25, 제목 .9(`analysis_topics.py:38-39`); 실패한 부모 실행의 체크포인트를 이어 쓴다(`analysis_service.py:218-222`).
- 결과 = `analyze()` payload + `schema_version 4, analysis_id, analysis_revision, source_revision, input_hash, request_id, pipeline 'harrier270m-cue-refinement-qwen35-4b-chapter-titles-v6', provenance(identity), execution(metrics), media, review_status 'automatic_draft', created_at`(`analysis_compat.assemble` `:41-50`). `validate_result`(`:20-38`)는 `analysis_kind=='chapters_only'`가 아니거나 `summary/summary_evidence/keywords/fact_coverage` 키가 있으면 거부한다.
- 실측 저장 결과(DB): `chapters[]`, `diagnostics[semantic_boundaries{depths, dissimilarities_by_window, optimization{solutions…}, embedding_metrics, refinement}, title_scope{chapters[]}]`, `embedding_provenance`, `analysis_timings.title_seconds`(58.5초 예), `pipeline_fingerprint`, `snapshot_hash`.
- 화면 상태 `current()`(`analysis_status.py:36-104`): status/available/result/freshness/km101_ready/phase/latest_run 등.

### 3.4 km101 투영 (`analysis_compat.km101` `:61-86`, `analysis_schema.py:304-363`)

최상위 `{schema_version: 4, analysis_kind: 'chapters_only', error_message: '', local: [1]}`; `local[0]` 8필드 = `contents_text[{main_title, subtitle:[title]}]`, `timeline_text[{timeline_title, timeline_subtitle:[title], timeline_start/end 'HH:MM:SS,mmm'}]`, `input_key`(job_id), `input_name`(파일 stem), `timestamp_script`(원본 인식 SRT), `timestamp_script_correction`(저장본 SRT 또는 ""), `full_script`, `full_script_correction`. `extra='forbid'`라 다른 키는 들어갈 수 없다. 필드별 대조는 [RESULT_JSON_FORMAT](../RESULT_JSON_FORMAT_20261101.md) 3절.

## 4. 전체 요약 (summary_*)

### 4.1 서비스 (`summary_service.py`, `summary_context.py`)

- `summary_runs` 한 테이블(pending → queued → running → completed/failed/cancelled, 영상당 활성 1행 유니크 인덱스 `:110-111`). 보류 사유 CONFIG_CHANGED / MODEL_MISSING / CHAPTERS_REQUIRED(`:284-310`); 목차 작업도 없으면 `SUMMARY_CHAPTERS_REQUIRED` 실패.
- 목차는 `capture_chapters`(최근 completed `analysis_runs.result.chapters`)를 `prepare_chapters`로 검증해 `{id, title, owned_segment_ids, start_ms, end_ms}`만 쓴다(`summary_context.py:25-82`).
- 결과 = `{schema_version 1, summary_id, summary_revision, source_revision, snapshot_hash, pipeline 'qwen35-4b-chapter-synthesis-v7', model(identity), metrics, summary, summary_evidence, diagnostics}`(`summary_service.py:470-472`).

### 4.2 생성 (`summary_generation.py`)

- 목차별 원문(`packet` `:129-134`)을 토큰 예산 cap = 8192 − 1500 − 256 = 6,436(`:386`)에 드는 조각으로 나눠(`split_record` `:287-318`) 조각마다 NOTE 요청 → 목차 안 축약(CHAPTER_INSTRUCTION) → 목차 메모 1개(`chapter_note` `:359-379`) → 모든 메모가 최종 프롬프트에 들 때까지 목차 간 축약(REDUCE) → 최종 `summary`(INSTRUCTION: 한국어 3~10문장 한 문단)(`run` `:381-415`).
- 응답은 JSON 스키마 `{summary}`/`{note}` 형식만 검사(`validate_text` `:137-144`), 내용 채점 없음. 한도 64회·압축 4단계·원문 2,000,000자(`SummaryPolicy` `:96-104`). 체크포인트 캐시 `cache[요청 키]`로 중단 뒤 재사용(`request` `:237-283`).
- 실측(DB, 1,661초 4목차 영상): 호출 5회, prompt 7,899·completion 955 토큰, 342초, peak RSS 6.1GB, 결과 3문장 문단.
- **목차별 메모(`chapter_notes`)는 체크포인트 state에만 쌓이고 결과·화면·다운로드에는 없다**(`:376-377`; `tests/test_summary_titles.py`가 결과에 chapter_notes 없음을 고정). **키워드·태그 생성은 없다**(grep `keyword|tag`: 거부 코드와 테스트에만 등장).
- 요약은 어떤 다운로드 파일에도 포함되지 않는다(`analysis_exports.export_files`는 목차 결과만, `:32-60`).

## 5. 텍스트 모델 (`analysis_model.py`, `analysis_model_spec.py`, `prepare_analysis.py`)

| 항목 | 값 | 근거 |
|---|---|---|
| 모델 | `Qwen/Qwen3.5-4B` GGUF `Q4_K_M`(unsloth, 2.74GB), 제목·요약 공용 1프로세스 | `analysis_model_spec.py:69-74`, `main.py:159-178` |
| 런타임 | llama.cpp `b11789` win-cpu-x64 `llama-server`, 127.0.0.1 임의 포트, `-ngl 0 -c 8192 --parallel 1 --reasoning off --jinja enable_thinking=false` | `analysis_model.py:223-227` |
| 한도 | context 8,192 / 출력 예약 1,500 / 여유 256 / 제목 발췌 예산 2,800. 입력+예약+여유 > 8192면 요청 전 409 | `analysis_model_spec.py:41-44`, `analysis_model.py:342-343` |
| 샘플링 | temperature .2, top_p .8, top_k 20, presence .2, seed 42 | `analysis_model_spec.py:45-49, 73` |
| 출력 제약 | `response_format: json_schema strict` (문법 제약 디코딩), finish_reason length → OUTPUT_TRUNCATED, 중복 키·NaN 거부 | `analysis_model.py:318-319, 377-389` |
| 토큰 측정 | `/tokenize`, `/apply-template`(실제 채팅 템플릿 적용 길이) | `:271-301` |
| 생성 타임아웃 | 900초/요청, 서버 기동 180초 | `:61-63` |
| 임베딩 | 같은 객체의 `HarrierEmbedding`(모델 close 시 함께 닫음) | `:112, 255-265` |
| 준비 | `start_windows.bat` → `prepare_analysis.py --check` → 필요 시 `prepare_analysis.bat /auto`(tools/llama, models/text-analysis, models/harrier) | `start_windows.bat:51-64` |

`--parallel 1`이라 동시 요청은 1개다. CPU 추론이며 측정 사례에서 제목 58초·요약 342초가 걸렸다.

## 6. 화면·처리 현황 (프런트, 위임 정독 후 핵심 재확인)

- 목차 카드(`frontend/analysis.js`): `result.chapters[].{id,title,start_ms,end_ms,owned_segment_ids}`를 "HH:MM:SS 제목" 버튼으로(`:147`), 자막 행 사이 삽입 위치는 `owned_segment_ids[0]`(`:169,360`); `diagnostics`의 `refinement.adjustments[].status`·`title_scope.needs_review`로 "검토 필요" 표시(`:124-146`); 버튼 `#analysis-generate`(상태별 문구 `:221-229`), `#analysis-cancel`; 다운로드 txt·km101·zip(`:425-435`, `km101_ready`일 때만).
- 요약 카드(`frontend/whole-summary.js`): `result.summary` 문자열만 표시(`:45,85-87`), 진행 문구는 `progress.chapter_index/chapter_count/chunk_index/…`(`:58-71`).
- 처리 현황 4단계(`frontend/progress-status.js:79-86`): 음성 추출 / 자막 생성 / **목차 구성 = 경계 계산**(workflow_phase `chapter_boundaries`) / **내용 요약 = 제목 생성 + 요약**(`chapter_titles*`, `summary*`). 단계명은 `workflow_status.stage`(`workflow_status.py:110-144`)가 정한다.
- **키워드·태그·evidence UI 없음.** 과거 목차 결과의 `result.summary`를 '과거 저장 요약'으로 보여 주는 legacy 경로가 남아 있다(`analysis.js:456-460` → `whole-summary.js:44-45`).
- API: `GET/POST /api/videos/{id}/analysis`, `/analysis/cancel`, `/analysis/download`, `GET/POST /api/videos/{id}/summary`, `/summary/cancel`(`analysis_routes.py:41-88`); 묶음 ZIP `format=analysis`(`batch_download.py:158-176, 290-299, 414-420`).

## 7. 다운로드 산출물 (`analysis_exports.py:32-60`, `analysis_routes.py:65-88`)

`{stem}.목차.txt`(BOM+CRLF, "N. HH:MM:SS.mmm  제목"), `{stem}.analysis.json`(결과 원본, indent 2), `{stem}.chapters.vtt`, `{stem}.km101.json`(indent 2, **BOM 없음**). ZIP은 이 4개. 묶음 ZIP은 영상별 `001_<이름>/` 폴더 + `manifest.json`. `format=json`은 서버에만 있고 화면 버튼은 없다.

## 8. 테스트 기준선과 이식 때 깨질 계약

### 8.1 기준선 (2026-11-01, `.venv\Scripts\python.exe -B -m unittest`)

| 대상 | 결과 |
|---|---|
| `tests/test_analysis*.py` (7파일) | Ran 110, **OK** (82.8초) |
| `tests/test_summary*.py` (3파일) | Ran 49, **OK** (19.3초; 로그의 "Text model cleanup failed (DomainError)" 1건은 의도된 오류 경로) |
| `test_whitebox_core_analysis`, `_analysis2`, `_summary`, `test_completion_contract`, `test_worker_pipeline_contract` | Ran 80, **OK** (12.4초) |

### 8.2 결과 JSON에 목표 필드를 넣을 때 깨지는 테스트(위임 정독 결과, 줄은 `bangul-subtitle-windows/tests/`)

| 변경 | 깨지는 곳 |
|---|---|
| km101 `local[0]`에 `tag_text`·`summary`·`timeline_script`·`ko2en_*` 추가 | `test_analysis_projection.py:40`, `run_analysis_smoke.py:144`(`len(local[0])==8`), `test_analysis_chapters_only.py:77-78`, `test_analysis.py:300` + `ChapterVideoEntry` extra 금지(`analysis_schema.py:331-355`) |
| km101 최상위 `tag_all_text`·`summary_all_text` 추가 | `test_analysis_chapters_only.py:76`(최상위 키 집합 고정), `test_analysis.py:299`, `test_analysis_projection.py:86` |
| 결과(analysis_runs.result) 최상위 `summary` | `test_analysis.py:209`, `test_analysis_chapters_only.py:41,88`, `test_analysis_projection.py:84,95-109`, `test_whitebox_core_analysis.py:216`(`validate_result`가 거부해야 함) |
| `chapters[i]`에 `summary`·`subtitle` 추가 | `test_analysis.py:212-213`(키 집합), `test_analysis_projection.py:87`, `test_analysis_chapters_only.py:88`, `analysis_topics.validate_new_chapters:70`(`set(chapter) != CHAPTER_FIELDS`) |
| `timeline_summary` 추가 | `test_analysis_projection.py:88-89` |
| `timeline_subtitle` 다중 | 개수 고정 테스트 없음. `contents_text[i].subtitle`와 같아야(`test_analysis_projection.py:48`) |
| `ko2en_*` | `test_analysis_projection.py:51`(km101 JSON에 'ko2en' 문자열 금지) |
| `timeline_start` `HH:MM:SS` | `test_analysis_projection.py:62-65`(`clock_ms` 12180, `'01:00:00,001'`), `test_whitebox_core_analysis2.py:70`, `Clock` 패턴(`analysis_schema.py:47`) |
| 최상위 `schema_version`/`analysis_kind` 제거 | `test_analysis.py:207,224,304,323`, `test_analysis_chapters_only.py:44,72,75-76`, `test_analysis_projection.py:83,90-93`, `test_whitebox_core_analysis.py:215-218,226-231,241`, `run_analysis_smoke.py:141`, `run_analysis_quality.py:218` |
| TXT에 `[전체 요약]`·`[키워드]` | `test_analysis_chapters_only.py:83-85` |
| 요약 결과에 `chapter_notes`·`tags` 추가 | `test_summary_titles.py`(chapter_notes 없음 고정), `summary_fixtures.py` 대역 스키마 `summary/note` |
| 경계 알고리즘 교체(Harrier→anchor) | `test_analysis_topics.py`, `test_analysis_refinement.py`, `test_whitebox_core_analysis.py:77-194`, `test_analysis.py:340`(체크포인트에 boundaries만), pipeline 이름 변경으로 모든 기존 결과 stale(`analysis_topics.py:34-36`) |

### 8.3 품질 하네스

`tests/run_analysis_quality.py`는 형식만 판정(`analysis_kind=='chapters_only'`·chapters 비어 있지 않음, `:213-222`; `required_facts`는 읽기만 함), `run_summary_quality.py`는 8사례 600초 마감·`generate(source, model, check, chapters=)` 서명 의존, 의미 품질 지표 없음. 이식 품질 측정에는 새 판정 기준 정의가 필요하다.

## 9. 커버리지 장부

| 파일(backend/app) | 줄 | 상태 |
|---|---|---|
| worker.py | 731 | 전체 정독 |
| main.py | 425 | 서비스 조립 125-200 정독, 나머지 grep |
| store.py / store_schema.py | 917 / 113 | complete·훅·export_text grep + 634-712 정독 / 전체 |
| analysis_schema.py, analysis_requests.py, analysis_status.py, analysis_service.py | 388, 41, 104, 410 | 전체 정독 |
| analysis_topics.py, analysis_boundaries.py, analysis_embedding.py, analysis_refinement.py, analysis_generation.py, analysis_validation.py | 167, 768, 205, 370, 281, 81 | 전체 정독 |
| analysis_compat.py, analysis_exports.py, analysis_routes.py, download_names.py, batch_export_plan.py | 96, 78, 88, 84, 53 | 전체 정독 |
| batch_download.py, workflow_status.py, checkpoints.py | 556, 144, 373 | analysis·summary 관련 부분 grep+정독 |
| summary_service.py, summary_generation.py, summary_context.py | 516, 443, 82 | 전체 정독 |
| analysis_model.py, analysis_model_spec.py | 393, 77 | 전체 정독 |
| prepare_analysis.py, download_models.py, start_windows.bat | 142, 204, 88 | 머리·분석 준비 부분만 |
| frontend 10파일, tests 24파일 | — | 위임 전체 정독(8.2 표의 줄은 그 결과; 핵심 줄 재확인) |
| 범위 외(자막 생성 이전·편집·렌더·파형·사전) | — | grep 으로 analysis/summary 참조 없음 확인 |

실제 DB(`workspace/data/workspace.sqlite3`, 읽기 전용) 관측: analysis_runs 37행, summary_runs 26행, 결과 형태는 3.3·4.2절 그대로.

## 10. 함수·클래스 색인 (정의 줄)

정독 완결성 확인용 색인이다. 설명은 1~7절에 있다. 중첩 함수(`check`·`persist`·`enter`·`intern`·`legal` 등)는 바깥 함수 설명에 포함된다.

- **worker.py**: `subtitle_filter`(75), `Worker`(85), `health`(120), `ensure_available`(151), `set_phase`(157), `progress_snapshot`(173), `start`(206), `close`(210), `submit_batch`(224), `submit_analysis`(228), `submit_summary`(232), `submit_clip_retry`(236), `submit_render`(240), `release_text_models`(248), `prepare_text_model`(266), `load_model`(272), `_drop_speech_model`(312), `run`(321), `_dispatch`(356), `_resume_idle_work`(382), `_recover_operation`(407), `_recover_safely`(434), `batch`(463), `_batch_running`(495), `_finish_video`(501), `_process_job`(532), `checkpoint`(544), `report_phase`(550), `_collect_iterator_segments`(605), `_failure_message`(628), `inference_options`(641), `render`(654), `_stop_ffmpeg`(722)
- **analysis_schema.py**: `_nonblank`(37), `SourceContractError`(48), `FrozenContract`(60), `MediaSource`(71), `basename_only`(80), `SourceSegment`(85), `valid_range`(96), `RecognitionCue`(102), `valid_range`(112), `SourceSnapshot`(116), `strict_version`(134), `consistent_source`(140), `source_hash`(164), `snapshot_hash`(170), `unique_object`(176), `validate_source`(186), `_milliseconds`(207), `capture_source`(215), `_render_scripts`(279), `render_original_scripts`(289), `render_saved_scripts`(294), `ContentsEntry`(302), `clock_ms`(308), `TimelineEntry`(315), `positive_range`(325), `ChapterVideoEntry`(329), `consistent_chapters`(343), `ChapterOnlyProjection`(356), `ensure_request_schema`(369)
- **analysis_requests.py**: `register_source`(22)
- **analysis_status.py**: `stored_json`(26), `current`(34)
- **analysis_service.py**: `Analyses`(55), `readiness`(109), `status`(116), `request`(127), `conflict`(167), `store_source`(172), `recover`(179), `cancel`(245), `pause`(264), `execute`(286), `check`(316), `_interrupted`(345), `_validated_source`(353), `_generate_result`(366), `_publish_result`(382), `_update`(398), `close`(407)
- **analysis_topics.py**: `fingerprint`(42), `validate_new_chapters`(55), `analyze`(82), `persist`(103), `enter`(107)
- **analysis_boundaries.py**: `BoundarySettings`(125), `from_environment`(201), `boundary_fingerprint`(216), `context_units`(226), `_unit_text`(259), `agenda_hints`(263), `_normalize`(296), `_neighbours`(299), `_multiscale_dissimilarity`(307), `_robust_center`(318), `_valley_depths`(325), `_depth_threshold`(344), `_transition_cue`(351), `_continuation_cue`(365), `_agenda_change`(386), `boundary_features`(401), `_weighted_prefixes`(498), `_complexity_penalty`(511), `_segment_costs`(519), `_solve`(548), `_backtrack`(582), `segment_dp`(595), `_unit_vectors`(698), `detect_boundaries`(713)
- **analysis_embedding.py**: `last_token_pool`(46), `HarrierEmbedding`(59), `fingerprint`(79), `readiness`(85), `_verify_snapshot`(92), `start`(113), `_token_count`(138), `_pieces`(141), `encode`(157), `close`(201)
- **analysis_refinement.py**: `discourse`(89), `_context`(111), `_signals`(134), `_candidate_groups`(162), `_context_vectors`(183), `_supported`(200), `refine_boundaries`(223), `intern`(256), `legal`(273), `_compact`(337), `title_scope`(340)
- **analysis_generation.py**: `Title`(42), `Titles`(46), `korean`(55), `_excerpt_positions`(107), `_chapter_excerpts`(123), `_title_inputs`(140), `_title_schema`(159), `_validate_titles`(166), `_request_titles`(178), `_split_request`(208), `_repair_scope`(219), `title_chapters`(245)
- **analysis_validation.py**: `fail`(15), `closed`(23), `numbers`(45), `check_evidence`(50), `validate_coverage`(65)
- **analysis_compat.py**: `validate_result`(18), `assemble`(39), `km101_clock`(51), `km101`(59), `saved_km101`(87)
- **analysis_exports.py**: `clock`(14), `safe_stem`(22), `export_files`(30), `single_zip`(61), `file_manifest`(70)
- **analysis_routes.py**: `register_analysis_routes`(36), `status`(42), `generate`(46), `summary_status`(50), `summary_generate`(54), `summary_cancel`(58), `cancel`(62), `download`(66)
- **summary_service.py**: `register`(59), `Summaries`(80), `status`(140), `_saved_is_current`(194), `request`(214), `recover`(258), `cancel`(325), `pause`(340), `update`(362), `storage_failed`(368), `_interrupted`(384), `execute`(395), `check`(418), `set_phase`(426), `set_progress`(431), `write_diagnostic`(436), `_record_failure`(496), `close`(513)
- **summary_generation.py**: `SummaryPolicy`(97), `fingerprint`(115), `sentence_count`(122), `packet`(127), `validate_text`(135), `_load_state`(145), `_SummaryRun`(164), `notify`(182), `emit`(191), `persist`(200), `prompt`(223), `fits`(225), `request`(236), `split_record`(286), `reduce_round`(319), `chapter_note`(358), `run`(380), `generate`(421)
- **summary_context.py**: `chapter_digest`(26), `prepare_chapters`(32), `capture_chapters`(62)
- **analysis_model.py**: `configured_model_path`(69), `LlamaTextModel`(82), `fingerprint`(118), `_record_memory`(125), `Counters`(141), `readiness`(163), `request`(176), `_verify_weights`(190), `start`(205), `_await_server`(239), `close`(254), `token_count`(270), `messages`(280), `prompt_tokens`(285), `summary_prompt_tokens`(298), `generate_summary`(306), `_completion_body`(311), `generate`(327), `_reject_constant`(390)
- **analysis_model_spec.py**: `AnalysisModelSpec`(25), `identity`(52), `fingerprint`(57)
- **workflow_status.py**: `snapshot`(50), `stage`(108)
