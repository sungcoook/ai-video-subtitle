# 방울자막 "자막 생성 이후" 코드 정독 가이드 — reference(edo_stt_ai) 와 대조하며 읽기

기준: 2026-11-01 reference(water_STT) anchor 방식으로 교체한 소스(커밋 `1d64db3` 이후). 이 문서는 [EDO_STT_AI_CODE_READING_GUIDE](EDO_STT_AI_CODE_READING_GUIDE.md)(reference 정독 가이드)와 같은 짜임으로, 방울자막에서 **자막이 저장된 뒤** 목차·제목·소제목·구간 요약·전체 요약·키워드·km101 JSON 이 만들어지기까지를 파일·함수·줄 번호와 함께 따라간다. 4절에서 reference 의 각 단계가 방울자막 어디에 옮겨졌는지, 무엇이 같고 무엇이 다른지 표로 대조한다. 코드를 잘 모르는 사람이 읽을 수 있게 단계마다 "한 줄 설명"을 먼저 적었다.

줄 번호는 `bangul-subtitle-windows/backend/app/` 기준이며 바뀔 수 있다. 함수 이름으로 찾으면 된다.

## 1. 먼저 전체 구조를 잡기

reference 는 "main.py 한 번 실행 = 영상 하나 끝까지" 였다. 방울자막은 **서버 안의 작업 스레드(Worker) 하나**가 영상을 차례로 처리하고, 결과를 SQLite DB 에 저장하며, 화면이 그 DB 를 읽는다.

| 부분 | 역할 | 시작점 |
|---|---|---|
| 음성 인식 | 영상 → 자막 줄(segments) + 단어 시각이 든 인식 원본(recognition_originals) | `worker.py` `_process_job` → `store.py` `complete` |
| 목차 | 자막 → Harrier 창 신호 → Qwen 이 구간 시작 발화 인용(anchor) → 구간별 제목·소제목·구간 요약 | `analysis_service.py` `execute` → `analysis_topics.py` `analyze` → `analysis_anchor.py` |
| 전체 요약·키워드 | 목차별 제목+구간 요약 목록 → Qwen 요청 1회 → 전체 요약 + 태그 | `summary_service.py` `execute` → `summary_generation.py` `generate` |
| 내보내기 | 목차 결과(+요약) → TXT·VTT·native JSON·**km101 JSON**·ZIP | `analysis_routes.py` `download` → `analysis_compat.py` `saved_km101` → `analysis_exports.py` |
| 화면 | 목차/요약 패널(위 전체 요약, 아래 목차·목차별 요약)·처리 현황 4단계 | `frontend/analysis.js`, `whole-summary.js`, `progress-status.js` |

**중요: 모델은 두 개이고 메모리에는 한 번에 하나만 올라간다.** Harrier(임베딩, 270M)는 창 신호를 만들 때만, Qwen3.5-4B(llama.cpp CPU)는 목차 계획·LABEL·전체 요약에서만 켜진다. reference 의 vLLM GPU 서버·OpenAI API 모드는 없다(사용자 확정: 로컬 CPU 만).

실행 흐름(자막 저장 이후):

```text
Worker.batch()                                   worker.py:485
  → _process_job(): 음성 인식 → Store.complete()  worker.py:557, store.py:637
      같은 트랜잭션에서 "목차 요청"(analysis_requests pending)과 "요약 요청"(summary_runs pending)을 남긴다
  → _finish_video():                               worker.py:523
      Analyses.recover → Analyses.execute          analysis_service.py:180, 287
        → analyze()                                analysis_topics.py:104
            1 창 신호(Harrier)   window_signal      analysis_anchor.py:164
            2 목차 계획(Qwen)    plan_chapters      analysis_anchor.py:403
            3 자막 경계로 snap   snap_to_cues       analysis_anchor.py:548
            4 검증·저장         validate_new_chapters, assemble   analysis_topics.py:76, analysis_compat.py:43
      Summaries.recover → Summaries.execute        summary_service.py:259, 396
        → generate(): 제목+구간 요약 → 요약·태그    summary_generation.py:95
  → 다음 영상
화면: GET /api/videos/{id}/analysis, /summary      analysis_routes.py:42, 50
다운로드: GET …/analysis/download?format=km101     analysis_routes.py:66 → analysis_compat.py:109
```

## 2. 읽는 방법과 기록 양식

reference 가이드와 같다. 단계마다 다섯 가지를 직접 써 본다.

1. **입력:** 어떤 형식·단위로 받는가? (방울자막은 **정수 ms**, reference 는 **초 float**. anchor 모듈 안에서는 초를 쓴다.)
2. **처리:** 핵심 규칙과 부르는 함수.
3. **출력:** 누가 받아 어디에 쓰는가? (DB 테이블 / 파일 / 화면)
4. **상태:** DB·체크포인트·전역 객체를 읽거나 바꾸는가? 잠금(`lock`)·트랜잭션(`BEGIN IMMEDIATE`)을 잡는가?
5. **실패:** `DomainError`(화면 문구)로 던지는가, 실패 상태를 기록하고 다음 영상으로 가는가, 대체값으로 계속하는가?

추천 추적 예시: "자막 12번째 줄(시작 120.5초)이 목차 2의 첫 자막이 되기까지, 그리고 km101 JSON 의 `timeline_start`가 `00:02:00`이 되기까지".

## 3. 권장 정독 순서

### 01. 결과 모양: km101 JSON 부터

한 줄 설명: 최종 산출물이 어떤 모양인지 먼저 안다. reference 의 `요약 결과파일/km101.json` 과 같은 모양이다.

읽기: `reference_project/요약 결과파일/km101.json` → [analysis_schema.py:304](../bangul-subtitle-windows/backend/app/analysis_schema.py:304) `ContentsEntry`·`TimelineEntry`·`ChapterVideoEntry`·`Km101Projection` → [analysis_compat.py:63](../bangul-subtitle-windows/backend/app/analysis_compat.py:63) `km101()`.

- 최상위 4키 `tag_all_text`(키워드 목록), `summary_all_text`(전체 요약), `error_message`(""), `local`(영상 1개).
- `local[0]` 13키: `contents_text`(제목·소제목), `timeline_text`(시작·끝·제목·소제목·구간 요약), `input_key`, `input_name`, `tag_text`, 대본 4종, `summary`, `ko2en_*` 3종(항상 "" — 영어 번역은 만들지 않기로 했다).
- `Km101Projection` 은 "이 모양이 아니면 거부"하는 검사표다(`extra='forbid'`). 키 순서는 클래스의 필드 순서 그대로다.
- 시각은 `km101_clock`(analysis_compat.py:55)이 ms 를 초로 반올림해 `HH:MM:SS` 로 만든다. 파일은 UTF-8 BOM·들여쓰기 4(analysis_exports.py `export_files`).

**확인 질문:** "전체 요약·구간 요약·시간 포함 대본·시간 없는 대본은 각각 어느 키이고, 어느 모듈이 값을 채우는가?" (힌트: 구간 요약은 목차 결과 `chapters[].summary`, 전체 요약은 `summary_runs.result.summary`)

### 02. 실행 흐름의 지도: Worker 와 두 서비스

한 줄 설명: "누가 언제 목차와 요약을 시작시키는가"를 본다. 사람이 버튼을 누르지 않아도 자막이 저장되면 자동으로 요청이 생긴다.

읽기: [worker.py:485](../bangul-subtitle-windows/backend/app/worker.py:485) `batch` → [worker.py:523](../bangul-subtitle-windows/backend/app/worker.py:523) `_finish_video` → [store.py:637](../bangul-subtitle-windows/backend/app/store.py:637) `complete`(끝부분의 `analysis_registration`·`summary_registration`) → [analysis_service.py](../bangul-subtitle-windows/backend/app/analysis_service.py) 머리 설명(상태 전이) → [summary_service.py](../bangul-subtitle-windows/backend/app/summary_service.py) 머리 설명.

- 영상 하나의 네 단계(음성 인식 → 창 신호 → 목차 계획·제목 → 전체 요약)가 끝나야 다음 영상 음성 인식을 시작한다(`_finish_video` 가 `False` 를 돌려주면 그 영상에서 기다린다).
- `_finish_video` 는 큐에 넣지 않고 그 자리에서 `execute` 한다(자기 큐를 기다리면 멈추기 때문).
- 모델 해제 규칙: `prepare_text_model`(worker.py:288)이 STT 모델을 버리고, `analyze` 안에서 Harrier 를 쓰기 전에 Qwen 을 닫는다.
- reference 와 다른 점: reference 는 실패하면 "전체" 한 구간·빈 요약을 결과로 저장했다. 방울자막은 `failed` 상태를 기록하고 결과를 게시하지 않으며, 사용자가 다시 요청할 수 있다.

**확인 질문:** "목차 생성 중 사용자가 일시중지를 누르면 Qwen 프로세스는 어떻게 되고, 재시작하면 어디부터 이어 하는가?" (힌트: `Analyses.pause` analysis_service.py:265, 체크포인트 analysis_topics.py 의 `persist`)

### 03. 고정 입력(snapshot)과 단어 시각

한 줄 설명: 목차는 "요청한 순간의 자막"을 얼려서 쓴다. 단어 하나하나의 시각은 인식 원본에만 있다.

읽기: [analysis_schema.py:118](../bangul-subtitle-windows/backend/app/analysis_schema.py:118) `SourceSnapshot` → [analysis_schema.py:217](../bangul-subtitle-windows/backend/app/analysis_schema.py:217) `capture_source` → [analysis_requests.py:24](../bangul-subtitle-windows/backend/app/analysis_requests.py:24) `register_source` → [analysis_service.py:367](../bangul-subtitle-windows/backend/app/analysis_service.py:367) `_generate_result`(여기서 `recognition_originals` 의 `words` 를 읽어 `analyze(words=…)` 로 넘긴다) → [analysis_anchor.py:74](../bangul-subtitle-windows/backend/app/analysis_anchor.py:74) `words_from_cues`.

- `segments`(자막 줄: id·start_ms·end_ms·text)와 `recognition_original`(인식 직후 줄)은 다르다. 목차의 "소유 자막"은 `segments` 기준이다.
- 단어 시각(`words`)은 DB 의 인식 원본 JSON 에만 있고 snapshot 에는 없다. 그래서 실행 시점에 따로 읽는다. 인식 직후(revision 0)에만 쓰고, 사용자가 자막을 고쳐 저장한 뒤(revision ≥ 1)에는 저장 줄 문구를 시간에 비례해 어절로 나눈다(analysis_topics.py `analyze` 의 주석) — 고친 문구가 제목·요약에 반영되게 하기 위해서다.
- reference 의 `WordSegment(word, start, end)` 에 해당하는 것이 `analysis_anchor.Word`(초 단위)다. 서버 모드처럼 "줄 하나 = 단어 하나"가 되는 경우는 없다(어절로 나눈다).

**확인 질문:** "같은 영상의 자막을 한 줄 고쳐 저장하면 기존 목차는 어떻게 표시되고, 새로 만들 때 단어 시각은 어디서 오는가?"

### 04. 창 신호: Harrier 로 "주제가 바뀔 것 같은 곳" 찾기

한 줄 설명: 영상 길이에 맞는 창(30/60/90초)을 15초씩 밀며 이웃 창의 뜻이 얼마나 다른지 점수를 매긴다. reference 의 `boundary_detector.py` 를 옮긴 것이다.

읽기: [analysis_anchor.py:141](../bangul-subtitle-windows/backend/app/analysis_anchor.py:141) `window_size` → [analysis_anchor.py:164](../bangul-subtitle-windows/backend/app/analysis_anchor.py:164) `window_signal` → [analysis_anchor.py:145](../bangul-subtitle-windows/backend/app/analysis_anchor.py:145) `_depth_scores` → [analysis_embedding.py:158](../bangul-subtitle-windows/backend/app/analysis_embedding.py:158) `HarrierEmbedding.encode`.

- 창 텍스트 → Harrier 벡터(L2 정규화) → 이웃 창 내적(코사인) → TextTiling depth(골짜기 깊이) → 0..1 정규화. positions 는 두 창 사이 시각이다.
- 단어 10개 이하·60초 미만이면 신호가 없다(`None`). 그러면 청크 분할은 중간점, 경계 후보는 빈 목록이 된다.
- 이 신호는 **세 곳**에서만 쓰인다: 청크 분할 위치, PLAN 프롬프트에 넣는 후보 시각, REBALANCE 분할 위치. 최종 경계를 정하는 것은 anchor(05~06)다.
- reference 와 다른 점: 임베딩 모델이 e5-large/MiniLM(sentence-transformers) 대신 Harrier 270M 이고, 모델 로딩·해시 검증은 `analysis_embedding.py` 가 한다.

**확인 질문:** "depth 점수가 높다는 뜻은? 그 시각이 곧 목차 시작이 되는가?" (답: 아니다. 후보일 뿐이다)

### 05. 압축 텍스트·Tier·청크: Qwen 에 넣을 입력 만들기

한 줄 설명: 자막 전체를 10초마다 한 줄 `[HH:MM:SS] 텍스트` 로 압축하고, 영상 길이로 등급(T1/T2/T3)을 정하고, 5,000자 넘는 덩어리는 신호가 센 곳에서 쪼갠다.

읽기: [analysis_anchor.py:106](../bangul-subtitle-windows/backend/app/analysis_anchor.py:106) `compress_text` → [analysis_anchor.py:121](../bangul-subtitle-windows/backend/app/analysis_anchor.py:121) `select_tier`·`target_range` → [analysis_anchor.py:206](../bangul-subtitle-windows/backend/app/analysis_anchor.py:206) `split_chunks` → `_best_boundary_within`·`_candidates`.

- Tier: 10분 미만 T1, 30분 미만 T2, 그 외 T3(압축 텍스트 4,000/12,000자 기준으로 올라갈 수 있다). T3 만 REFINE(07)을 한다.
- 청크당 권장 구간 수 `target_range`: T1 은 2~6, T2/T3 는 청크 길이별 1~3.
- 청크 상한은 Tier 와 무관하게 5,000자다. reference 의 T1 70,000자 상한은 Qwen 문맥(8,192 토큰)에 들어가지 않아 쓰지 않는다.
- 숫자 상수는 전부 `AnchorSettings`(analysis_anchor.py:40)에 있고 지문(fingerprint)에 들어간다. 값을 바꾸면 기존 목차가 "갱신 필요"가 된다.

**확인 질문:** "20분 영상(압축 9,000자)은 몇 등급·몇 청크이고, 청크마다 몇 구간을 권장하는가?" (실측: T2, 4청크, 1~1/1~1/1~2/1~1 — REFERENCE_PIPELINE_ANALYSIS 8절)

### 06. PLAN 과 anchor → 시각 — 가장 중요한 부분

한 줄 설명: Qwen 에게 "각 구간이 시작되는 발화의 첫 6~10단어를 그대로 인용하라"고 시키고, 그 인용문을 단어 목록에서 찾아 시각을 얻는다. 시각을 LLM 이 직접 말하지 않게 해 분 단위 반올림을 막는다.

읽기: [analysis_anchor.py:309](../bangul-subtitle-windows/backend/app/analysis_anchor.py:309) `PLAN_PROMPT`·`plan_schema` → [analysis_anchor.py:403](../bangul-subtitle-windows/backend/app/analysis_anchor.py:403) `plan_chapters` 1단계 → [analysis_anchor.py:234](../bangul-subtitle-windows/backend/app/analysis_anchor.py:234) `normalize` → [analysis_anchor.py:238](../bangul-subtitle-windows/backend/app/analysis_anchor.py:238) `find_anchor` → [analysis_anchor.py:269](../bangul-subtitle-windows/backend/app/analysis_anchor.py:269) `apply_anchors` → [analysis_anchor.py:290](../bangul-subtitle-windows/backend/app/analysis_anchor.py:290) `resolve_boundaries`.

- 프롬프트에는 처리 범위, 권장 구간 수, **임베딩 경계 후보 시각(04의 상위 8개)**, 압축 텍스트가 들어간다. 후보 시각을 넣는 것은 reference 현 코드에는 없던 것(사용자 확정)이다.
- 응답은 JSON 스키마 `{"segments":[{"anchor_text": …}]}` 로 제한된다(llama.cpp 문법 제약). reference 처럼 자유 텍스트를 파싱하거나 온도를 올려 재시도하지 않는다.
- `find_anchor`: 인용문과 단어 6~10개 창을 공백·기호를 뺀 문자열로 비교(difflib `ratio`, 0.80 이상이면 매칭, 0.99 이상이면 즉시 채택). rapidfuzz 를 설치하지 않은 이유는 오프라인 Rocky Linux 이식 때문이다.
- `apply_anchors`: 첫 anchor 는 청크 시작에 고정, 못 찾은 anchor 는 앞뒤 성공 지점 사이 균등 분할, 모든 시각을 다음 단어 시작으로 snap.
- `resolve_boundaries`: 모든 청크를 모아 30초보다 가까운 경계를 버리고 끝(영상 길이)을 보장한다.
- `_Caller.ask`(analysis_anchor.py:375)가 모든 Qwen 호출을 맡는다. 요청 전에 토큰 수를 재고(`prompt_tokens`) 문맥을 넘으면 텍스트를 3/4씩 줄인다.

**확인 질문:** "Qwen 이 원문에 없는 문장을 인용하면 어디서 알아채고 경계는 어디로 가는가?" (답: `find_anchor` 가 None → `apply_anchors` 균등 분할 → 다음 단어 시작 snap. 실패해도 멈추지 않는다)

### 07. LABEL·REFINE·REBALANCE: 제목·소제목·구간 요약과 경계 후조정

한 줄 설명: 구간마다 Qwen 에게 제목·소제목 2~4개·구간 요약을 받고, 긴 영상(T3)은 청크 이음매를 다시 묻고, 너무 짧거나 긴 구간은 합치거나 나눈다.

읽기: [analysis_anchor.py:324](../bangul-subtitle-windows/backend/app/analysis_anchor.py:324) `LABEL_PROMPT`·`LABEL_SCHEMA` → `plan_chapters` 안의 `label`(analysis_anchor.py:434) → [analysis_anchor.py:395](../bangul-subtitle-windows/backend/app/analysis_anchor.py:395) `fallback_title` → [analysis_anchor.py:488](../bangul-subtitle-windows/backend/app/analysis_anchor.py:488) `_refine` → [analysis_anchor.py:510](../bangul-subtitle-windows/backend/app/analysis_anchor.py:510) `_rebalance`.

- LABEL 입력은 압축 텍스트가 아니라 구간 **원문 전체**다(`text_range`). 출력은 `title`(20자 요청, 50자 절단)·`subtitle[]`·`summary`(150자 요청, 300자 절단).
- 제목 검사(`validate_title`: 원문에 없는 숫자·한자, 번역)에 걸리거나 "구간 N" 같은 자리표시자면 **실패시키지 않고** 원문 첫 문장 20자로 바꾼다(reference 의 `_generate_fallback_title` 과 같다).
- REFINE: T3 이고 청크가 둘 이상일 때, 청크 시작 ±60초 이음매마다 `{merge, new_anchor_text}` 를 묻는다. **병합 한도(reference 에 없음):** 합친 길이가 평균 × 1.8 과 900초 중 큰 값을 넘으면 merge 답을 무시한다(`_refine` 의 `limit`).
- REBALANCE: 평균 × .5 미만 → 인접 구간과 병합, 평균 × 1.8 초과이고 15분 넘음 → 신호가 센 곳에서 분할(최대 3회).
- 경계가 바뀐 구간만 다시 LABEL 한다(같은 시작·끝은 `labels` 캐시). reference 는 구간 수가 바뀌면 전부 다시 요청했다.

**확인 질문:** "구간 수가 바뀔 때와 경계만 바뀔 때 제목을 다시 만드는 조건이 같은가?" (답: 둘 다 "(시작, 끝)이 바뀐 구간만")

### 08. 자막 경계로 snap 하고 검증·저장

한 줄 설명: 초 단위 경계를 "가장 가까운 자막 줄 시작"으로 옮겨, 모든 자막이 정확히 한 목차에만 속하게 만든다. 그다음 형식·근거를 검사해 DB 에 저장한다.

읽기: [analysis_anchor.py:548](../bangul-subtitle-windows/backend/app/analysis_anchor.py:548) `snap_to_cues` → [analysis_topics.py:58](../bangul-subtitle-windows/backend/app/analysis_topics.py:58) `settle_title`(snap 뒤 제목 재검사) → [analysis_topics.py:76](../bangul-subtitle-windows/backend/app/analysis_topics.py:76) `validate_new_chapters` → [analysis_validation.py:68](../bangul-subtitle-windows/backend/app/analysis_validation.py:68) `validate_coverage` → [analysis_compat.py:43](../bangul-subtitle-windows/backend/app/analysis_compat.py:43) `assemble` → [analysis_service.py:387](../bangul-subtitle-windows/backend/app/analysis_service.py:387) `_publish_result`.

- 목차 결과 필드는 정확히 `id, owned_segment_ids, source_segment_ids, start_ms, end_ms, title, subtitle, summary`(`CHAPTER_FIELDS`). 전체 요약·태그가 섞이면 `RESULT_INVALID` 로 거부한다.
- `assemble` 이 `schema_version 5`, 입력 해시, 모델 신원, 측정치를 붙인다. `_publish_result` 는 그사이 요청이 바뀌었으면 저장하지 않는다.
- 체크포인트: 창 신호 뒤 진행률 .25, 목차 뒤 .9. 재시작하면 `analyze` 가 있는 단계를 건너뛴다.
- reference 와 다른 점: reference 경계는 단어 시각 그대로였다. 방울자막은 자막 줄 사이에만 경계를 둔다(화면이 자막 줄 단위로 목차를 끼워 보여 주기 때문).

**확인 질문:** "경계 두 개가 같은 자막 줄로 몰리면 어떻게 되는가?" (답: 남은 자막이 없으면 뒤 구간은 버려지고 앞 구간이 이어받는다)

### 09. 전체 요약과 키워드

한 줄 설명: 목차별 "제목 + 구간 요약" 목록을 한 번에 Qwen 에 넣어 전체 요약 한 문단과 키워드 5~10개를 받는다. reference `Summarizer` 의 cascade 모드다.

읽기: [summary_service.py:61](../bangul-subtitle-windows/backend/app/summary_service.py:61) `register` → [summary_service.py:396](../bangul-subtitle-windows/backend/app/summary_service.py:396) `execute` → [summary_context.py:66](../bangul-subtitle-windows/backend/app/summary_context.py:66) `capture_chapters`·`prepare_chapters` → [summary_generation.py:73](../bangul-subtitle-windows/backend/app/summary_generation.py:73) `cascade` → [summary_generation.py:95](../bangul-subtitle-windows/backend/app/summary_generation.py:95) `generate` → `validate_output`.

- 입력 한 줄 형식: `1. [00:00:00 ~ 00:04:22] 제목` + 다음 줄 구간 요약. 전문 전체는 넣지 않는다(20분 넘으면 문맥 초과).
- 응답 스키마 `{summary, tags[]}`. 태그는 공백·중복 제거. 내용 검증기는 없고 형식만 본다.
- 요약은 "현재 목차"(제목·소제목·구간 요약·소유 구간의 해시 `chapter_digest`)에 묶인다. 목차를 갱신하면 요약도 갱신 필요가 된다. 자막을 고쳐 저장했으면 **목차를 갱신해야** 요약에 반영된다.
- reference 와 다른 점: direct 모드(전문 전체)와 ko2en 요약·태그는 없다. 요청은 1회뿐이라 체크포인트 캐시도 없다.

**확인 질문:** "목차 LABEL 이 전부 대체 제목(구간 요약 없음)으로 끝난 영상의 전체 요약은 무엇이 되는가?" (답: 제목만 보고 요약하거나 "정보 부족"이 될 수 있다 — ENGINEERING 7.2 관측)

### 10. 화면 상태 판정과 "갱신 필요"

한 줄 설명: 화면은 "지금 저장된 자막·설정·목차와 맞는 결과"만 보여 준다. 하나라도 다르면 갱신 필요(stale)다.

읽기: [analysis_status.py:36](../bangul-subtitle-windows/backend/app/analysis_status.py:36) `current` → [summary_service.py:141](../bangul-subtitle-windows/backend/app/summary_service.py:141) `status`·`_saved_is_current` → [workflow_status.py:51](../bangul-subtitle-windows/backend/app/workflow_status.py:51) `snapshot`·`stage` → [frontend/progress-status.js](../bangul-subtitle-windows/frontend/progress-status.js).

- 목차 `current`: schema 5 + revision·input_hash·snapshot_hash·pipeline·모델 신원·설정 지문이 모두 맞아야 `available`.
- 요약: 위에 더해 `diagnostics.chapter_hash` 가 지금 목차의 `chapter_digest` 와 같아야 한다.
- 처리 현황 4단계: 음성 추출 / 자막 생성 / 목차 구성(= 창 신호, `chapter_boundaries`) / 내용 요약(= Qwen 목차 계획·제목 + 전체 요약, `chapter_titles*`·`summary*`).
- 화면은 아직 소제목·구간 요약·키워드를 그리지 않는다(후속). TXT·km101 JSON 으로만 나온다.

**확인 질문:** "모델 파일을 바꿔 끼우면(해시가 다르면) 기존 목차는 어떻게 보이고 자동으로 다시 만들어지는가?" (답: stale, 자동 재생성 없음 — `CONFIG_CHANGED` 면 사용자 재요청)

### 11. 내보내기: km101 JSON·TXT·ZIP

한 줄 설명: 다운로드 버튼은 DB 의 목차 결과 + 현재 요약을 합쳐 파일을 만든다.

읽기: [analysis_routes.py:66](../bangul-subtitle-windows/backend/app/analysis_routes.py:66) `download` → [analysis_compat.py:109](../bangul-subtitle-windows/backend/app/analysis_compat.py:109) `saved_km101` → [analysis_compat.py:94](../bangul-subtitle-windows/backend/app/analysis_compat.py:94) `current_summary` → [analysis_exports.py:32](../bangul-subtitle-windows/backend/app/analysis_exports.py:32) `export_files` → 일괄 ZIP [batch_download.py](../bangul-subtitle-windows/backend/app/batch_download.py).

- `current_summary` 는 같은 영상의 최신 완료 요약 중 `chapter_hash` 가 이 목차와 같은 것만 쓴다. 없으면 `summary_all_text=""`·`tag_all_text=[]`.
- 파일 4개: `{이름}.목차.txt`(소제목·구간 요약 포함), `.analysis.json`(내부 결과 그대로), `.chapters.vtt`, `.json`(km101 형식, reference 결과 파일 `rs101.json`과 같은 이름 방식).
- reference 의 `{stem}.srt`·`{stem}_eng.srt` 는 없다(자막 다운로드는 별도 라우트, 영문 자막은 만들지 않는다).

**확인 질문:** "요약이 끝나기 전에 km101 을 받으면 어떤 값이 들어가고, 요약이 끝난 뒤 다시 받으면 무엇이 달라지는가?"

### 12. 모델 계층: llama.cpp 와 Harrier

한 줄 설명: Qwen 은 `llama-server` 를 127.0.0.1 임의 포트에 띄워 JSON 스키마 제약으로 부르고, Harrier 는 transformers 로 CPU 에서 돌린다.

읽기: [analysis_model_spec.py](../bangul-subtitle-windows/backend/app/analysis_model_spec.py) `DEFAULT_SPEC` → [analysis_model.py:206](../bangul-subtitle-windows/backend/app/analysis_model.py:206) `start` → [analysis_model.py:328](../bangul-subtitle-windows/backend/app/analysis_model.py:328) `generate` → [analysis_model.py:286](../bangul-subtitle-windows/backend/app/analysis_model.py:286) `prompt_tokens` → [analysis_embedding.py:114](../bangul-subtitle-windows/backend/app/analysis_embedding.py:114) `HarrierEmbedding.start`.

- 문맥 8,192 / 출력 예약 1,500 / 여유 256 → 입력 예산 6,436 토큰. `--parallel 1` 이라 동시 요청은 없다(reference 는 8 병렬).
- `response_format: json_schema strict` 로 출력 구조를 강제한다. `finish_reason=length` 면 `OUTPUT_TRUNCATED`.
- reference 의 `vllm_client.py`(OpenAI 호환 async 클라이언트·Semaphore 병렬·온도 재시도)에 해당하는 것이 이 파일이다. 재시도 정책은 다르다.

**확인 질문:** "PLAN 프롬프트가 입력 예산을 넘으면 어디서 무엇을 줄이는가?" (답: `_Caller.ask` 가 압축 텍스트 꼬리를 3/4씩 자른다 — `shortcut` 주석)

### 13. 테스트로 흐름 확인하기

읽기: [tests/test_analysis_topics.py](../bangul-subtitle-windows/tests/test_analysis_topics.py)(가짜 Qwen·Harrier 로 anchor 분할·대체 제목·체크포인트·퍼지 매칭) → [tests/test_analysis_projection.py](../bangul-subtitle-windows/tests/test_analysis_projection.py)(km101 13필드·초 단위 시각) → [tests/test_analysis_chapters_only.py](../bangul-subtitle-windows/tests/test_analysis_chapters_only.py)(km101 키 순서·요약 유무) → [tests/test_summary.py](../bangul-subtitle-windows/tests/test_summary.py)(cascade 요약·태그·stale) → [tests/run_analysis_smoke.py](../bangul-subtitle-windows/tests/run_analysis_smoke.py)(실제 Qwen).

- 가짜 모델 `test_analysis_topics.Model` 은 PLAN 요청이면 압축 텍스트 줄에서 anchor 를 인용하고(`split=True` 면 줄마다), LABEL 요청이면 고정 제목·소제목을 돌려준다. 실제 Qwen 품질은 검사하지 않는다.
- 실행 명령: `.venv\Scripts\python.exe -B -m unittest discover -s tests -p "test_analysis*.py"`.

## 4. reference(edo_stt_ai) 단계 ↔ 방울자막 대조표

EDO 가이드의 단계 번호를 왼쪽에 두고, 그 코드가 방울자막 어디로 갔는지와 차이를 적는다. "확인 방법"은 코드를 열어 눈으로 맞춰 볼 곳이다.

| EDO 단계 | reference 함수 | 방울자막 함수 | 같은 점 | 다른 점 | 확인 방법 |
|---|---|---|---|---|---|
| 01 결과 모양 | `formatter.py` `to_output_json` | `analysis_compat.py` `km101`, `analysis_schema.py` `Km101Projection` | 최상위 4키, `local[0]` 키 이름·순서, 초 단위 시각, BOM·들여쓰기 4 | `tag_text`/`tag_all_text` 가 **목록**(reference 코드는 문자열이었고 Java 데몬은 목록을 요구), `learning_*`·`timeline_script`·`ko2en_timeline_*` 없음(km101.json 에도 없음), ko2en 3종 항상 "" | km101.json 과 다운로드 파일을 나란히 열어 키 순서 비교 |
| 02 실행 흐름 | `main.py` `run_pipeline` | `worker.py` `_finish_video` → 두 서비스 `execute` | STT → 목차 → 요약 순서 | 프로세스 한 번이 아니라 서버 안 Worker; 실패는 상태 기록·재요청(대체 결과 저장 없음); SRT 교정 단계 없음(사용자 결정: 교정 자막 = 사용자 저장본) | `_finish_video` 의 `for service in (analyses, summaries)` |
| 03 설정 | `config/settings.py` + settings.json | `analysis_anchor.py` `AnchorSettings`, `analysis_model_spec.py` `DEFAULT_SPEC` | 수치 출처가 reference 상수 | 파일이 아니라 코드 상수이며 전부 지문에 포함; vLLM·API 설정 없음 | `AnchorSettings` 주석의 reference 파일명 |
| 04 타입·시간 | `WordSegment`, `MergedResult` | `analysis_anchor.Word`, `SourceSnapshot` | 단어(word, start, end 초) | 자막은 ms 정수, anchor 모듈 안에서만 초; 서버 모드(줄=단어) 없음 | `words_from_cues` |
| 05~08 STT·병합 | `vad_splitter`, `local_whisper`, `srt_merger` | `worker.py` `_process_job`, `checkpoints.py`, `store.py` `complete` | faster-whisper, `word_timestamps=True` | 방울자막 고유(체크포인트·분할·사전). 이 가이드 범위 밖 | ENGINEERING 5장 |
| 09 목차 지도 | `segment_planner.py` `plan` | `analysis_anchor.py` `plan_chapters` + `analysis_topics.py` `analyze` | 9단계 순서(압축·Tier → 신호 → 청크 → PLAN → 시각 → LABEL → REFINE·REBALANCE → 재LABEL → 원문) | 신호는 `analyze` 가 먼저 만들어 넘김(Harrier 를 Qwen 보다 먼저 열고 닫기 위해); 원문·SRT 채우기(`text`·`script`) 없음(자막 소유로 대신) | `plan_chapters` 의 단계 주석 1~5 |
| 10 임베딩 | `embedder.py`, `boundary_detector.py` | `analysis_embedding.py`, `analysis_anchor.py` `window_signal` | 창 크기 30/60/90, step 15, depth 점수, `_find_best_boundary_within` | 모델 Harrier 270M; 후보 시각을 PLAN 프롬프트에 **넣는다** | `PLAN_PROMPT` 의 `[임베딩 경계 후보…]` 항목 |
| 11 LLM 통신 | `vllm_client.py` | `analysis_model.py` `LlamaTextModel`, `analysis_anchor._Caller` | 시스템+유저 프롬프트, JSON 응답 | JSON 스키마 강제, 토큰 사전 검사·입력 축소, 동시 1, 온도 재시도 없음 | `_Caller.ask`, `_completion_body` |
| 12 anchor → 시각 | `word_lookup.py` | `analysis_anchor.py` `normalize`·`find_anchor`·`apply_anchors`·`resolve_boundaries` | 정규화 `[^\w가-힣]+`, 창 6~10단어, 임계 .80, 첫 anchor 고정, 균등 분할 대체, snap next, 30초 간격 | difflib(rapidfuzz 없음); 목록 끝에 단어가 모자라도 남은 단어로 한 번 비교(reference 는 건너뛰어 마지막 anchor 를 놓쳤다) | `find_anchor` 의 `end = min(i + size, len(words))` 주석 |
| 13 LABEL·REFINE·REBALANCE | `_run_label`, `_run_refine`, `_rebalance_by_duration` | `label`, `_refine`, `_rebalance` | 프롬프트 내용, 절단 길이, 비율 .5/1.8/900초/3회, placeholder 대체 제목 | ko2en 출력 없음; 제목 검사 실패 → 대체 제목; 바뀐 구간만 재LABEL; REFINE 병합 한도(합친 길이 > max(평균 × 1.8, 900초)면 merge 무시) | `label` 의 `labels` 캐시 |
| 14 전체 요약·교정 | `summarizer.py`, `CORRECTION_*` | `summary_generation.py` | cascade 입력 형식 `i. [시작 ~ 끝] 제목 / 요약`, 태그 5~10개 | direct 모드·ko2en·SRT 교정 없음; 태그가 목록 스키마 | `cascade`, `SCHEMA` |
| 15 저장·완료 | `_plans_to_sections`, `save_all` | `assemble`, `_publish_result`, `analysis_exports.export_files` | km101 형식 파일 | DB 저장이 1차, 파일은 다운로드 때 생성; `last_result.json`·`_eng.srt` 없음 | `export_files` |
| 16 웹 화면 | `manager.py`, `app.js` | `analysis_routes.py`, `frontend/analysis.js`·`whole-summary.js` | 상태 폴링, 목차·목차별 요약·전체 요약 표시 | 프롬프트 편집 화면 없음; 소제목·태그 표시는 후속 | `analysis.js` `chapterButton`·`paint` |
| 17~18 Java 데몬 | `AnlsRequestJob`, `SaveResultJob` | 없음 | — | 방울자막은 Java 와 연결하지 않는다. Java 가 요구하는 JSON 규칙(error_message 문자열, 목록 타입, HH:MM:SS 시각)은 km101 투영이 지킨다 | RESULT_JSON_FORMAT 4절 |

reference 에서 **옮기지 않은 것**(의도): vLLM/OpenAI 모드, SRT LLM 교정, ko2en 전부, T1 70,000자 단일 청크, direct 요약, `achat_many`·`segment_adjuster`·`SEGMENT_PLAN_*`(reference 에서도 죽은 코드).

## 5. 결과 필드 대응표 (km101.json 기준)

| km101 키 | reference 생성 위치 | 방울자막 생성 위치 | 비고 |
|---|---|---|---|
| `tag_all_text`, `local[0].tag_text` | `Summarizer` `tags` 문자열 | `summary_generation.generate` → `tags` 목록 → `km101` | 요약 완료 전이면 `[]` |
| `summary_all_text`, `local[0].summary` | `Summarizer` `summary` | `summary_generation.generate` → `summary` | 완료 전이면 `""` |
| `timeline_text[].timeline_title` | `_run_label` `title` | `plan_chapters.label` → `chapters[].title` | 검사 실패 시 원문 첫 문장 |
| `timeline_subtitle`, `contents_text[].subtitle` | `_run_label` `subtitle` | `chapters[].subtitle` | 비어 있으면 `[title]` 로 대체 |
| `timeline_summary` | `_run_label` `summary` | `chapters[].summary` | |
| `timeline_start/end` | `_sec_to_srt_ts` | `km101_clock(start_ms)` | 자막 줄 시작·끝을 초로 반올림 |
| `timestamp_script`, `full_script` | `MergedResult.srt_text/full_text` | `render_original_scripts`(인식 원본) | |
| `timestamp_script_correction`, `full_script_correction` | LLM 교정 SRT | `render_saved_scripts`(사용자 저장본, 없으면 "") | 의미가 다르다(사용자 결정) |
| `ko2en_*` | 생성 코드 없음("") | 항상 "" | |
| `input_key`, `input_name` | CLI 인자 | job_id, 파일 이름 줄기 | Java 는 미사용 |

## 6. 정독 중 특히 주의할 해석

1. **경계를 정하는 것은 anchor, 신호는 힌트:** `window_signal` 점수가 높아도 Qwen 이 그 근처에서 전환을 인용하지 않으면 경계가 되지 않는다. 반대로 신호가 없어도(짧은 영상) anchor 로 경계가 생긴다.
2. **세 가지 분할 단위:** 음성 인식 체크포인트 창, LLM 입력 청크(5,000자), 최종 목차. reference 와 같다.
3. **두 가지 요약:** `chapters[].summary`(구간 요약, 목차 결과)와 `summary_runs.result.summary`(전체 요약). km101 에서 각각 `timeline_summary` 와 `summary_all_text` 다.
4. **실패는 멈추지 않는 것이 많다:** anchor 미매칭 → 균등 분할, 제목 검사 실패 → 대체 제목. 멈추는 것은 모델·통신·문맥 초과·형식 오류·소유권 검증 실패뿐이다.
5. **저장본과 단어 시각:** 사용자가 자막을 고치면 단어 시각 정밀도를 잃고(어절 균등 분배) 문구 반영을 택한다.
6. **지문(fingerprint)이 곧 호환성:** 프롬프트 한 글자, `AnchorSettings` 한 값, 모델 파일 해시가 바뀌면 모든 기존 결과가 갱신 필요가 된다. 바꾸기 전에 그 영향을 안다.
7. **CPU 시간:** 실영상 실측(ENGINEERING 7.1)에서 LABEL 은 구간 원문 길이에 비례해 24~105초, PLAN 은 청크당 24~97초였다(16스레드). 20분 영상 목차 450초, 33분 영상 896초.
8. **REFINE 은 병합 쪽으로 기운다:** 33분 영상(T3)에서 이음매 4곳이 모두 merge 로 답해 구간 6개가 2개가 됐다. 그래서 reference 에 없는 병합 한도를 `_refine` 에 넣었다(07번). 07번을 읽을 때 "한도가 없었다면 어떻게 됐을까"를 같이 본다(실측 수치는 ENGINEERING 7.1).

## 7. 정독 완료 기준과 다음 질문

다음을 직접 만들 수 있으면 자막 이후 흐름을 이해한 것이다.

- 자막 저장 → km101 JSON 까지의 함수 호출 그림(1절 그림을 보지 않고).
- `SourceSnapshot` → `Word` → anchor 경계(초) → `chapters`(ms, 자막 ID) → `Km101Projection` 필드 대응표.
- reference 9단계(EDO 09 표)와 `plan_chapters` 단계의 1:1 대응과 "넣지 않은 것" 목록.
- PLAN·LABEL·REFINE·요약·저장별 실패 전달 표(멈춤 / 대체 / 상태 기록).

질문할 때는 "06번 `find_anchor` 에서 ○○ 조건이 왜 필요한지"처럼 **단계 번호 + 파일/함수 + 막힌 조건**을 알려 주면 그 입력 예시로 같이 추적할 수 있다. 첫 시작은 **01 → 02 → 03** 까지만 하고, 그다음 06(anchor)을 읽는 것을 권한다.
