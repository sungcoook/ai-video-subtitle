# reference_project(water_STT) 자막 이후 처리 사양 — 코드 정독 결과

상태: **2026-11-01 코드 정독·가짜 LLM 실행 확인 완료, 제품 코드 변경 없음.** 이 문서는 `reference_project/water_STT`(다른 사람이 만든 이전 프로젝트, 읽기 전용)가 음성 인식(STT) 뒤에 목차·구간 요약·전체 요약·태그·SRT 교정을 어떻게 만드는지를 **코드만 근거로** 적은 것이다. 기존 md(USER_GUIDE, EDO 가이드)는 근거로 쓰지 않았고 그 주장의 검증은 [PORT_GAP_ANALYSIS_20261101](history/PORT_GAP_ANALYSIS_20261101.md) 5절에 있다. 줄 번호는 모두 `reference_project/water_STT/` 기준이다. 파일 수정 시각: 대부분 2026-10-22, `main.py`·`config/settings.py` 10-28, `output/formatter.py` 10-29.

목표 결과 JSON 형식은 [RESULT_JSON_FORMAT_20261101](RESULT_JSON_FORMAT_20261101.md), 방울자막 현재 구현은 [BANGUL_PIPELINE_ANALYSIS_20261101](history/BANGUL_PIPELINE_ANALYSIS_20261101.md)에 있다.

## 1. 전체 흐름

`main.py:run_pipeline`(244-507)이 유일한 진입점이다. STT 이후 부분만 적는다.

```
[1/3] STT → merge_results(results)                      main.py:317   → MergedResult(words, srt_text, full_text, duration_sec)
[2/3] SegmentPlanner(client).plan(words, duration_sec, srt_text, target_count)   main.py:374-381
        1 압축 텍스트  2 Tier 선택  3 임베딩 신호  4 청크 분할  5 ANCHOR_PLAN(LLM, 청크별 병렬)
        6 anchor → 시각(word_lookup)  7 ANCHOR_LABEL(LLM, 구간별 병렬)  8 REFINE(T3, LLM)
        8b REBALANCE  8c 구간 수 바뀌면 LABEL 전체 재호출  9 text/script 채우기
[3/3] Summarizer(client).summarize(plans, full_text, duration_sec)                 main.py:420-424  (LLM 1회 → 전체 요약·ko2en 요약·tags·ko2en_tags)
      duration ≥ 300초면 CORRECTION(LLM 1회, SRT 전체)                              main.py:431-443
저장  _plans_to_sections → PipelineResult → save_all({stem}.json, .srt, _eng.srt)   main.py:460-494, output/formatter.py:108-122
```

- `--skip-llm`이면 [2/3]·[3/3]을 건너뛰고 단일 구간 `title="전체"`만 남긴다(`main.py:358-364`).
- [2/3]의 ImportError·ConnectionError·그 밖의 예외는 모두 단일 구간 + `error=str(e)`로 대체된다(`main.py:384-408`). [3/3]의 예외는 로그만 남기고 요약·태그·교정이 빈 채로 저장된다(`main.py:447-454`).
- LLM 호출 수: T1 = PLAN 1 + LABEL N + 요약 1 (+교정 1), T2 = PLAN M + LABEL N + 요약 1, T3 = PLAN M + LABEL N + REFINE R + 요약 1 (`segment_planner.py:17-20`). REBALANCE가 구간을 나누면 LABEL이 더 붙고, 구간 수가 바뀌면 LABEL N을 한 번 더 전부 호출한다(`segment_planner.py:302-310`).

## 2. 입력 계약 (STT → 목차)

| 항목 | 정의 | 근거 |
|---|---|---|
| `WordSegment(word, start, end)` | faster-whisper `word_timestamps=True` 단어 하나. 영어 단어는 앞에 공백 포함 | `stt/whisper_types.py:18-38`, `stt/local_whisper.py:244-247` |
| `MergedResult.words` | 모든 청크 단어를 start 순 정렬, 겹침 제거(청크 경계는 뒤 청크 우선) | `stt/srt_merger.py:108-167, 210-247` |
| `MergedResult.srt_text` | 단어를 15단어·7초·문장끝(。.?!？！)마다 끊어 만든 SRT, 시각 `HH:MM:SS,mmm` | `stt/srt_merger.py:49-53, 250-304, 170-188` |
| `MergedResult.full_text` | 단어를 공백으로 이은 평문(영어는 붙여쓰기 유지) | `stt/srt_merger.py:85-105, 154` |
| `duration_sec` | 마지막 단어의 end | `stt/srt_merger.py:155` |
| `extract_text_range(words, s, e)` | `word.start < e and word.end > s`인 단어를 join. 경계에 걸친 단어는 양쪽 구간에 모두 포함 | `stt/srt_merger.py:191-203` |
| 서버 모드 입력 | SRT 블록 하나를 `WordSegment` 하나로 취급(`parse_srt`) | `stt/srt_parser.py:71-113` |

**이식 시 핵심**: 이 파이프라인의 경계 정밀도는 **단어 타임스탬프**에 의존한다(anchor 매칭이 6~10 "단어" 창을 쓴다, 3.4절). 자막 줄 단위만 있으면 `parse_srt`처럼 줄 하나가 단어 하나가 되어 창 크기가 맞지 않는다.

## 3. 설정 유효값

`config/settings.py`는 `settings.json` 한 파일만 읽고(`:21-28`), 없으면 코드 기본값이다(`:34-93`). 환경변수·CLI 병합은 없다(CLI `--device`·`--compute-type`은 STT에만 쓰인다). `settings.example.json`을 복사했을 때 코드 기본값과 **다른** 값만 적는다.

| 키 | 코드 기본 | example.json | 살아있는 사용처 |
|---|---|---|---|
| `vllm_model` | `gpt-oss-120b` | 같음 | `llm/vllm_client.py:118` |
| `vllm_max_tokens` | 2048 (`:42`) | **8000** | 요약·교정 외 기본 max_tokens(`vllm_client.py:120`). 교정은 이 값을 그대로 쓴다 |
| `vllm_max_concurrent` | 8 (`:40`) | 8 | PLAN/LABEL/REFINE 병렬 Semaphore(`segment_planner.py:503, 676, 798`) |
| `vllm_temperature` | 0.3 | 0.3 | 재시도 때 +0.2씩 상향(`segment_planner.py:520, 700`) |
| `vllm_timeout` | 120초 | 120 | 요청 하나 타임아웃 |
| `plan/label/refine_max_tokens` | 8000/8000/2000 (`:46-48`) | 없음 | `segment_planner.py:510, 695, 816` |
| `whisper_device` / `compute_type` | cuda / float16 | **auto / int8** | STT 전용 |
| `embed_model_path` / `embed_model_name` | `./models/embedding` / `paraphrase-multilingual-MiniLM-L12-v2` (`:74-75`) | **`./models/embedding/multilingual-e5-large` / `intfloat/multilingual-e5-large`** | `segmentation/embedder.py:98-99` |
| `chunk_max_sec` | 60 | 60 | 사용자 구간 수 상한·최소 구간 길이(`segment_planner.py:82, 1061-1064`) |
| `segment_tier` | auto | 없음 | 강제 Tier(`segment_planner.py:233`) |
| `window_size_sec`·`min_segment_sec`·`max_segments` | 60·120·25 | 같음 | **살아있는 경로에서 미사용**(7절) |

`dynamic_window_size`(`:119-122`, 주석 "검증 필요"): 영상 < 30분 → 30초, < 2시간 → 60초, 그 외 90초. `window_size_sec` 설정 대신 이것이 임베딩 창 크기다(`boundary_detector.py:114`).

## 4. 단계별 사양

### 4.1 Tier 선택 (`segmentation/strategy.py`)

| 규칙 | 값 | 근거 |
|---|---|---|
| duration 기준 | < 600초 T1, < 1800초 T2, 그 외 T3 | `:64-65, 107-112` |
| 압축 텍스트 길이 기준(보조) | < 4,000자 T1, < 12,000자 T2, 그 외 T3 (`:68` 주석은 "30초 압축 기준"이라 하지만 실제 step은 10초 — 주석이 오래됨) | `:69-70, 123-128`, `segment_planner.py:64` |
| 결합 | 둘 중 더 높은 등급 | `:131-135` |
| 강제 | `segment_tier` = T1/T2/T3 (잘못된 값은 auto) | `:96-104` |
| `needs_chunking` | T2·T3 | `:49-51` |
| `needs_refine` | T3만 | `:54-56` |
| 청크당 권장 구간 수 | T1: min=max(2, round(분/5)), max=max(min+1, min(6, round(분/3))). T2/T3: 청크 < 5분 (1,1), < 10분 (1,2), 그 외 (2,3) | `:179-209` |
| `get_chunk_count` | 정의만 있음. `segment_planner`는 호출하지 않음(청크 수는 텍스트 길이 분할로 결정) | `:149-172`, grep |

### 4.2 압축 텍스트와 청크 분할 (`segmentation/segment_planner.py`)

- 압축 텍스트 `_compress_text(words, start, end, step=10초)`: 10초마다 그 범위 단어를 이어 `[HH:MM:SS] 텍스트` 한 줄(`:1121-1137`, `_COMPRESS_STEP_SEC=10` `:64`). Tier 판정과 ANCHOR_PLAN 입력에 쓰인다.
- 임베딩 신호: `len(words) > 10 and duration ≥ 60`일 때만 `BoundaryDetector.compute_signal`(`:238-241`). 신호는 **청크 분할 위치와 REBALANCE 분할 위치 후보로만** 쓰이고 최종 경계는 anchor가 정한다.
- 청크 텍스트 상한: T1 70,000자, T2/T3 5,000자(`:62-63, 244`).
- `_split_into_chunks`(`:347-418`): 전체가 상한 이하면 1청크. 아니면 상한을 넘는 청크 중 가장 큰 것을 골라 그 범위 안에서 임베딩 점수가 가장 높은 경계(양끝·기존 경계와 180초 이상, `_MIN_CHUNK_GAP_SEC` `:66`)로 둘로 나누기를 모든 청크가 상한 이하가 되거나 12청크(`MAX_CHUNKS` `:374`)가 될 때까지 반복. 신호가 없거나 후보가 없으면 중간점(`:420-468`). docstring `:364-366`에 "km101 1차 실행: 3733/8174/300자" 기록이 있어 km101 영상이 이 코드로도 실행됐음을 보여준다.
- 청크마다 `_top_candidates` 상위 20개를 `_Chunk.candidates`에 넣지만(`:371, 415`) ANCHOR_PLAN 프롬프트에 넘기지 않는다(`:531-547`). `_Chunk.prev_context`도 설정 코드가 없어 항상 "(첫 번째 청크)"다(`:534`).

### 4.3 임베딩 신호 (`segmentation/boundary_detector.py`, `embedder.py`)

- 창 크기 `dynamic_window_size`, step `window_step_sec`=15초로 `[start, start+window]` 텍스트를 만들고(`:157-203`) `Embedder.embed`로 인코딩(sentence-transformers, `normalize_embeddings=True`, e5면 `passage: ` 접두사, `embedder.py:102-123`).
- 인접 창 코사인 유사도 → positions=(창 끝+다음 창 시작)/2(`:135-139`); TextTiling식 depth score(좌우 극대값까지 깊이 합, min-max 정규화, `:210-255`). `boundary_score()`는 depth가 있으면 depth, 없으면 1-sim(`:79-86`).

### 4.4 ANCHOR_PLAN → 경계 시각 (`segment_planner.py`, `utils/word_lookup.py`)

| 단계 | 내용 | 근거 |
|---|---|---|
| 요청 | 청크별 병렬(Semaphore=`vllm_max_concurrent`), `max_tokens=settings.plan_max_tokens`. 응답 JSON 파싱 실패 시 temperature +0.2로 1회 재시도 | `segment_planner.py:497-529` |
| 프롬프트 | `ANCHOR_PLAN_SYSTEM` + `ANCHOR_PLAN_USER_TEMPLATE`(청크 범위, `target_min~target_max개 구간`, 앞 컨텍스트, 압축 텍스트). 출력 `{"segments":[{"anchor_text": "발화 첫 6~10단어 인용"}]}` | `llm/prompts.py:148-202`, `segment_planner.py:531-566` |
| 매칭 | 청크마다 `apply_anchors_to_segments(anchors, words, duration, range_start, range_end)`. **첫 anchor는 검색 없이 range_start 고정**, 두 번째부터 `find_anchor_in_words(start_idx=직전 매칭+1)` | `word_lookup.py:269-381` |
| `find_anchor_in_words` | anchor를 `[^\w가-힣]+` 제거로 정규화(4자 미만이면 실패), 단어 창 6~10개(`_ANCHOR_WORD_COUNT=8 ±2`)를 이어 정규화한 문자열과 유사도(rapidfuzz `ratio`/100, 없으면 difflib) 비교. `≥0.80` 매칭, `≥0.99` 즉시 반환. 탐색 범위는 `words[start_idx:]` **끝까지**(청크 `range_end`로 제한하지 않음; 결과는 `apply_anchors_to_segments:371`에서 range 안으로 클램프) | `word_lookup.py:186-262, 238` |
| 실패 처리 | 매칭 실패 anchor는 인접 성공 anchor 사이에서 **균등 분할**로 채움(로그만 남김). 범위 안에 단어가 없으면 전체 균등 분할 | `word_lookup.py:384-442` |
| snap | 모든 시작 시각을 `snap_to_word_boundary(prefer="next")`로 다음 단어 시작에 맞춤 | `word_lookup.py:118-178, 359-364` |
| 후처리 | 모든 청크의 start를 모아 정렬, 30초 미만 간격 제거, 끝(duration) 보장 | `segment_planner.py:572-616` |

### 4.5 ANCHOR_LABEL — 구간 제목·소제목·요약

- 입력은 압축 텍스트가 아니라 구간 **원문 전체**(`extract_text_range`)와 순서/범위/길이(`:679-691`, `prompts.py:225-232`).
- 출력 JSON `{title(20자), subtitle[2~4개, 15자], summary(150자), ko2en_title, ko2en_subtitle, ko2en_summary}`(`prompts.py:205-223`). 코드는 title `[:50]`, summary `[:300]`, ko2en_title `[:100]`, ko2en_summary `[:500]`으로 자르고 subtitle은 `_to_str_list`(리스트 또는 콤마 문자열, `:1171-1176`)로 받는다(`:642-647`).
- 최대 3회 시도(temperature +0.2씩), 성공 조건 "title이 비어 있지 않음"(`:666-717`). 3회 실패 또는 placeholder(`^구간\s*\d*$`)면 `_generate_fallback_title`(첫 문장 20자 + "...", 없으면 "구간 N")과 `error` 기록(`:650-656, 1208-1240`).
- `max_tokens=settings.label_max_tokens`(8000). ko2en 필드는 **같은 호출의 응답 필드**로 받는다(별도 번역 모델 없음).

### 4.6 REFINE (T3만, `segment_planner.py:723-831`)

- 대상: 청크 시작 경계 ±60초 안에 있는 구간 이음매만(`:732-739`).
- 입력: 앞 구간 끝 300자·뒤 구간 앞 300자·두 제목·두 요약(`:804-813`, `prompts.py:235-274`). 출력 `{merge: bool, new_anchor_text}`.
- `merge=true`면 뒤 구간을 앞에 병합(`text`만 다시 채움, 제목·요약은 앞 구간 유지 `:776-782`). `new_anchor_text`가 있으면 `find_anchor_in_words`로 찾아 10초 넘게 차이날 때만 경계 이동(`:756-773`). `max_tokens=refine_max_tokens`(2000).

### 4.7 REBALANCE (`segment_planner.py:837-1096`)

| 조건 | 값 | 근거 |
|---|---|---|
| 반복 상한 | 3회(target 지정 시 max(3, \|n-target\|+2)) | `:72, 854-856` |
| 짧은 구간 병합 | duration < 평균 × 0.5. 가장 짧은 구간을 인접 중 더 짧은 쪽과 합치고 **더 긴 쪽의 제목·소제목·요약·ko2en 유지** | `:69, 922-979` |
| 긴 구간 분할 | duration > 평균 × 1.8 **그리고** > 900초. 임베딩 최강 경계(min_gap 120초)로 이분할 후 두 구간만 LABEL 재호출 | `:70-71, 981-1045` |
| target_count 지정 시 | ratio 규칙 무시. n > target → 병합(avg=∞), n < target → 가장 긴 구간 분할(최소 `chunk_max_sec`×2=120초, min_gap 60초) | `:874-899, 1047-1096` |
| target 상한 | `_calc_max_segments`: ≤300초면 max(1, dur/60), 그 외 max(2, dur/60); 청크 길이 비례 배분(`_distribute_target_to_chunks`) | `:76-123, 257-267` |
| 사후 | 구간 수가 LABEL 직후와 다르면 LABEL 전체 재호출 | `:302-310` |

### 4.8 전체 요약 + 태그 (`llm/summarizer.py`)

- 입력 모드: `len(full_text) > 70,000자`(`_CHUNK_TEXT_LIMIT_T1` 재사용, `:23, 72`)면 cascade(구간별 "제목 + 요약" 목록 + 전체 길이), 아니면 direct(목차 + **전문 전체**)(`:80-89`, `prompts.py:100-114`).
- LLM 1회, `max_tokens=4000`(`:28, 96-100`). 실패·JSON 파싱 실패 → 모든 필드 빈 `SummaryResult`(`:102-109`).
- 출력 JSON `{summary(200~500자), ko2en_summary(80~150 words), tags "태그1, 태그2, …"(5~10개), ko2en_tags}`(`prompts.py:83-98`). **`tag_text`는 콤마 문자열 그대로**(`:111-116`).

### 4.9 SRT 교정 (`main.py:431-443`, `prompts.py:121-132`)

- `duration ≥ 300초`일 때만, `CORRECTION_SYSTEM`(구조·타임스탬프 유지, 텍스트만 교정, 순수 SRT 반환) + SRT 전체를 **한 번에** 보낸다. `max_tokens`는 클라이언트 기본값(`vllm_max_tokens`). 실패하면 원본 SRT를 `srt_correction`에 그대로 둔다(`main.py:356, 440-441`).
- 길이 제한·분할이 없다. 긴 영상은 입력·출력 모두 수만 자다(8절 수치).

### 4.10 출력 파일 (`output/formatter.py`, `llm/section_analyzer.py`)

- `PipelineResult.to_output_json`(`formatter.py:54-83`): 최상위 `tag_all_text`(=tag_text 문자열), `summary_all_text`, `error_message`, `local[1]`; `local[0]`은 16키(`input_key, input_name, tag_text, timestamp_script, timestamp_script_correction, full_script, full_script_correction, summary, learning_goal(""), learning_contents(""), ko2en_tag_text, ko2en_timestamp_script, ko2en_full_script, ko2en_summary, timeline_text, contents_text`).
- `timeline_text[]` = `SectionResult.to_dict`(10키: `timeline_start/end`(초 단위 `HH:MM:SS`, round), `timeline_title`, `timeline_subtitle[]`, `timeline_summary`, `timeline_script`(구간과 겹치는 SRT 블록 재번호, `segment_planner.py:1179-1199`), `ko2en_timeline_title/subtitle/summary/script`)(`section_analyzer.py:36-68`). `contents_text[]` = `{main_title, subtitle[]}`(`:50-54`).
- 저장: `{stem}.json`(utf-8-sig, indent 4), `{stem}.srt`(원본 SRT), `{stem}_eng.srt`(`ko2en_srt_text`=항상 "" → **빈 파일**)(`formatter.py:86-122`, `main.py:466-467`). `cache/last_result.json`에 같은 JSON + `_filename`·`_saved_at`(`main.py:481-494`).
- `main.py:466-467`이 `full_text_correction`, `ko2en_srt_text`, `ko2en_full_text`를 빈 문자열로 고정한다. 따라서 **ko2en 전문·SRT는 현 코드에서 생성되지 않는다.**

## 5. 프롬프트 표 (`llm/prompts.py`)

| 이름 | 줄 | 살아있음 | 입력 변수 | 출력 |
|---|---|---|---|---|
| `SEGMENT_PLAN_SYSTEM/USER_TEMPLATE` | 14-76 | **아니오**(segment_planner 미참조; manager UI 편집 키에만 있음) | boundary_candidates 등 | start_sec/end_sec + 제목·요약 |
| `SUMMARY_SYSTEM` | 83-98 | 예 | — | summary, ko2en_summary, tags(문자열), ko2en_tags |
| `SUMMARY_WITH_TEXT_USER_TEMPLATE` | 100-106 | 예(direct) | toc, full_text | |
| `SUMMARY_CASCADE_USER_TEMPLATE` | 108-114 | 예(cascade) | cascade, duration_hhmmss | |
| `CORRECTION_SYSTEM/USER_TEMPLATE` | 121-132 | 예(≥5분) | srt_text | 순수 SRT |
| `ANCHOR_PLAN_SYSTEM/USER_TEMPLATE` | 148-202 | 예 | chunk 범위, duration, target_min/max, prev_context, compressed_text | segments[].anchor_text |
| `ANCHOR_LABEL_SYSTEM/USER_TEMPLATE` | 205-232 | 예 | section_index/count/start/end/duration_sec/section_text | title, subtitle[], summary, ko2en_* |
| `ANCHOR_REFINE_SYSTEM/USER_TEMPLATE` | 235-274 | 예(T3) | prev/next title·summary·text | merge, new_anchor_text |

`manager.py:83-91`의 편집 가능 프롬프트 7개는 SEGMENT_PLAN·SUMMARY·CORRECTION이며 ANCHOR_* 는 UI에서 고칠 수 없다. UI의 "구간 계획" 프롬프트 편집은 실제 동작에 영향이 없다.

## 6. LLM 클라이언트 (`llm/vllm_client.py`)

- `openai.AsyncOpenAI(base_url=vllm_server_url, api_key="EMPTY")`로 `/v1/chat/completions`에 `model, messages, temperature, max_tokens`만 보낸다(`:174-178, 292-299`). `response_format`·seed·top_p 없음. 응답 JSON은 `_extract_json`(``` 제거 후 첫 `{`~마지막 `}`)으로 호출자가 파싱한다(`segment_planner.py:1159-1168`).
- 빈 응답은 `error="빈 응답(finish_reason=…)"`, 타임아웃·API 오류는 예외 없이 `error`에 담는다(`:206-238`). 재시도는 `segment_planner`가 한다. `achat_many`(`:247-286`)는 정의만 있고 파이프라인은 자체 Semaphore+`achat`를 쓴다.
- 전제: vLLM GPU 서버, 모델 `gpt-oss-120b`(reasoning 모델이라 max_tokens 8000이 필요하다는 주석 `settings.py:45`), 동시 8요청.

## 7. 죽은 코드·미사용 판정 (grep 근거)

| 대상 | 판정 | 근거 |
|---|---|---|
| `segmentation/segment_adjuster.py` (prominence 이분 탐색) | 어디서도 import 안 함. `settings.target_segment_count`가 존재하지 않아 호출하면 AttributeError | `segment_adjuster.py:121`, `settings.py` 전체 |
| `SEGMENT_PLAN_*` 프롬프트 | 파이프라인 미사용 | 5절 |
| `VllmClient.achat_many` | 미사용 | 6절 |
| `settings.window_size_sec/min_segment_sec/max_segments` | 살아있는 경로 미사용 | 3절 |
| `strategy.get_chunk_count` | 미호출 | 4.1 |
| `_Chunk.candidates`, `_Chunk.prev_context` | 계산·정의만 | 4.2 |
| `llm/section_analyzer.py` | `SectionResult`만 `main._plans_to_sections`가 사용(투영 메서드가 실제 JSON을 만든다) | `main.py:510-525` |
| `requirements.txt`의 pydantic-settings·python-dotenv | `settings.py`가 쓰지 않음 | `settings.py:5` |

## 8. 실행 확인 (가짜 LLM, 2026-11-01)

방법: `scratchpad/fake_run.py`(이 저장소 밖)가 `utils.logger`·`pydub`을 스텁으로 바꿔 끼우고(`logs/` 생성 방지), 가짜 임베더(문자 바이그램 해시)와 규격 응답을 돌려주는 가짜 `VllmClient`로 `SegmentPlanner.plan` → `Summarizer.summarize` → CORRECTION 메시지 → `PipelineResult.to_output_json`을 실행했다. 입력은 방울자막 DB의 실제 인식 원본(단어 타임스탬프 포함)이다. settings.json이 없어 코드 기본값, rapidfuzz가 없어 difflib로 돌았다. 실행 후 생긴 `__pycache__`는 지우고 `-B`로 다시 돌렸다. **경계 위치는 가짜 anchor라 의미가 없고, 호출 횟수·청크 수·입력 크기만 유효하다.**

| 영상 | Tier | 청크 | 호출(종류별) | 입력 크기(시스템+유저, 자) |
|---|---|---|---|---|
| 1,212초(words 1,763, SRT 10,060자, 전문 7,247자) | T2(압축 8,983자) | 4(1,465~3,728자) | 11 = PLAN 4 + LABEL 5 + SUMMARY 1 + CORRECTION 1 | PLAN 2,688~4,951 · LABEL 1,837~2,325 · SUMMARY(direct) 7,945 · CORRECTION 10,271 |
| 같은 영상, `target_count=6` | T2 | 4(청크 2에 3구간 배분) | 12 (LABEL 6), "사용자 지정 구간 수 6개 달성" | LABEL 1,602~2,251 |
| 1,988초(words 2,795, SRT 14,429자, 전문 11,037자) | T3(압축 13,976자) | 6(954~3,712자) | 23 = PLAN 6 + LABEL 10 + REFINE 5 + SUMMARY 1 + CORRECTION 1 | PLAN 2,177~4,935 · LABEL 1,352~2,217 · REFINE ≈1,646 · SUMMARY 11,937 · CORRECTION 14,640 |

- anchor 매칭은 세 실행 모두 전부 성공(가짜 anchor가 원문 인용이므로 당연). REBALANCE는 비율 .70~1.43으로 변경 없음, REFINE 5건 모두 merge=false(가짜 응답).
- 토큰 환산(한국어 1.3~1.5자/토큰 **가정**, Qwen 토크나이저로 실측하지 않음): PLAN 최대 ≈3,300~3,800, LABEL ≈1,500~1,800, REFINE ≈1,100~1,300, SUMMARY direct ≈5,300~9,200, CORRECTION ≈6,800~11,300. 방울자막 Qwen(문맥 8,192, 요약 입력 예산 6,436, 제목 발췌 예산 2,800)과의 대조는 [PORT_GAP_ANALYSIS](history/PORT_GAP_ANALYSIS_20261101.md) 3절.
- 출력 키 집합은 `results/js105.json`과 정확히 같다(`tag_all_text:str`, `learning_*`, `timeline_script`, `ko2en_timeline_*`). `요약 결과파일/km101.json` 변종(list 태그 등)은 현 코드로 만들어지지 않는다.

## 9. 커버리지 장부

| 파일 | 줄 | 상태 |
|---|---|---|
| main.py | 561 | 전체 정독 |
| segmentation/strategy.py | 209 | 전체 정독 |
| segmentation/segment_planner.py | 1248 | 전체 정독 |
| segmentation/boundary_detector.py | 255 | 전체 정독 |
| segmentation/embedder.py | 130 | 전체 정독 |
| segmentation/segment_adjuster.py | 364 | 전체 정독(죽은 코드) |
| utils/word_lookup.py | 442 | 전체 정독 |
| llm/vllm_client.py | 299 | 전체 정독 |
| llm/prompts.py | 275 | 전체 정독 |
| llm/summarizer.py | 128 | 전체 정독 |
| llm/section_analyzer.py | 68 | 전체 정독 |
| output/formatter.py | 122 | 전체 정독 |
| config/settings.py, settings.example.json | 129, 34 | 전체 정독 |
| stt/whisper_types.py, srt_merger.py, srt_parser.py | 88, 304, 143 | 전체 정독(입력 계약) |
| manager.py, app.js, index.html, USER_GUIDE.md(=설치가이드.md), README.md, server-run/setup 스크립트, requirements.txt, utils/logger.py, segmentation/test.ipynb | 450, 233, 595, 318, 25, … , 78, 718 | 전체 정독(위임 후 핵심은 원본 줄로 재확인) |
| Java 데몬 `stt-kwater-video-analysis-master` 48파일 | 총 약 4,400 | 전체 정독(위임) — 결과 소비 규칙은 RESULT_JSON_FORMAT 문서 |
| 결과 파일 km101.json, rs101.json, js105.json | — | 키·분량 스크립트 실측 |
| 범위 외: stt/vad_splitter, local_whisper, api_whisper, server_whisper, audio_utils, stt_server/*, style.css | 1,738 + 174 | grep(llm·summar·tag·ko2en·translat) 0건 확인 후 정독 생략 |

## 10. Java 데몬과의 인터페이스 (요약)

`stt-kwater-video-analysis-master`는 `TM_EU24111`을 폴링해 `python main.py -i "경로|키|이름" -o … -k -l -w -g -c -f -n <mediaId> -p 1 1 1 1 1 [-a 이전JSON]`을 실행하고(`AnlsRequestJob.java:231-308`), `<-o>/<-n>.json`을 읽어 DB에 저장한다(`SaveResultJob.java`). `-p` 5자리는 "자막 추출·오탈자 교정·타임라인 요약·전체요약·영문번역"의 기능 분할이다(`AnlsRequestJob.java:246-259`). **water_STT `main.py`의 argparse(`:221-237`)는 `-k -l -w -g -c -f -n -p`를 받지 않으므로 이 데몬이 water_STT를 그대로 호출하면 argparse 오류로 끝난다.** 즉 Java 데몬은 water_STT보다 앞선 프로그램(`formatter.py:4`가 말하는 "local_whisperAI")의 인터페이스이며, km101·rs101의 ko2en 자막·전문은 그 프로그램의 5번째 단계 산출물로 추정된다(코드로는 확인 불가).

## 11. 함수·클래스 색인 (정의 줄)

정독 완결성 확인용 색인이다. 설명은 4~7절에 있고, `main.py`의 `_check_dependencies`·`_all_chunks_cached`·`_load_cached_results`·`_count_missing`·`_check_stt_server`·`_make_*_whisper`·`_resolve_whisper`는 STT 단계(범위 외)다. `_sec_to_hhmmss`는 세 파일에 같은 내용(int 내림)이 있고 `_sec_to_srt_ts`(round)와 다르다.

- **main.py**: `_check_dependencies`(31), `_rel`(105), `_sec_to_hhmmss`(112), `_all_chunks_cached`(123), `_load_cached_results`(136), `_count_missing`(157), `_check_stt_server`(169), `_make_local_whisper`(181), `_make_api_whisper`(187), `_resolve_whisper`(193), `build_parser`(220), `run_pipeline`(243), `_plans_to_sections`(508), `main`(526)
- **segmentation/strategy.py**: `Tier`(41), `needs_chunking`(49), `needs_refine`(54), `select_tier`(76), `get_chunk_count`(148), `get_target_segments_per_chunk`(178)
- **segmentation/segment_planner.py**: `_calc_max_segments`(74), `_distribute_target_to_chunks`(86), `SegmentPlan`(131), `duration_sec`(148), `is_ok`(152), `segment_index`(156), `start_hhmmss`(158), `end_hhmmss`(161), `to_dict`(164), `_Chunk`(181), `SegmentPlanner`(196), `plan`(210), `_split_into_chunks`(346), `_find_best_boundary_within`(419), `_run_anchor_plan_gpt`(473), `_anchor_plan_async`(496), `_call`(504), `_build_anchor_plan_messages`(530), `_parse_anchor_plan`(548), `_resolve_anchors`(571), `_run_label`(621), `_label_async`(665), `_call`(678), `_run_refine`(722), `_refine_async`(789), `_call`(799), `_rebalance_by_duration`(836), `_rebalance_try_merge_short`(921), `_rebalance_try_split_long_async`(980), `_rebalance_try_split_for_target`(1046), `_run_async`(1102), `_compress_text`(1120), `_top_candidates`(1138), `_extract_json`(1158), `_to_str_list`(1169), `_extract_segment_srt`(1177), `_sec_to_hhmmss`(1200), `_is_placeholder_title`(1206), `_generate_fallback_title`(1217), `_sec_to_srt_ts`(1241)
- **segmentation/boundary_detector.py**: `WindowPoint`(51), `SimilaritySignal`(60), `is_empty`(76), `boundary_score`(78), `BoundaryDetector`(92), `compute_signal`(104), `_build_windows`(156), `_compute_depth_scores`(209)
- **segmentation/embedder.py**: `_is_e5`(28), `_resolve_device`(33), `_get_model`(59), `Embedder`(88), `embed`(101), `embed_single`(124), `cosine_sim`(129)
- **utils/word_lookup.py**: `_ratio`(55), `normalize_text`(73), `WordLookupResult`(92), `snap_to_word_boundary`(117), `find_anchor_in_words`(190), `apply_anchors_to_segments`(268), `_fill_failed_matches`(382), `_equal_split_fallback`(420)
- **llm/vllm_client.py**: `run`(25), `LLMMessage`(53), `to_dict`(63), `LLMResponse`(69), `is_ok`(87), `VllmClient`(94), `chat`(133), `achat`(156), `achat_many`(246), `_guarded`(271), `_build_payload`(291)
- **llm/prompts.py**: 
- **llm/summarizer.py**: `SummaryResult`(32), `Summarizer`(37), `summarize`(43), `_extract_json`(118)
- **llm/section_analyzer.py**: `SectionResult`(15), `is_ok`(33), `to_dict`(35), `to_contents_dict`(49), `_sec_to_srt_ts`(55)
- **output/formatter.py**: `PipelineResult`(22), `is_ok`(51), `to_output_json`(53), `save_json`(84), `save_srt`(97), `save_all`(106)
- **config/settings.py**: `_load`(19), `Settings`(29), `abs_path`(94), `abs_model_path`(100), `abs_output_dir`(104), `abs_cache_dir`(108), `abs_embed_model_path`(112), `abs_log_dir`(116), `dynamic_window_size`(118), `ensure_dirs`(123)
- **stt/srt_merger.py**: `MergedResult`(61), `text_in_range`(75), `_join_words`(84), `merge_results`(106), `sec_to_srt_time`(168), `extract_text_range`(189), `_remove_overlaps`(209), `_build_srt`(248), `flush_segment`(267)
- **stt/whisper_types.py**: `WordSegment`(19), `to_dict`(32), `from_dict`(37), `TranscribeResult`(42), `is_ok`(64), `to_dict`(66), `from_dict`(79)
- **stt/srt_parser.py**: `srt_time_to_sec`(41), `parse_srt`(69), `result_from_srt`(114)
