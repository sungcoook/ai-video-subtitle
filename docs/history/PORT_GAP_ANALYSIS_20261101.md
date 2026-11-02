# 이식 격차 분석 — reference(water_STT) 방식으로 목차·요약·키워드 바꾸기

상태: **2026-11-01 분석 완료 → 같은 날 1차 이식 구현 완료(실모델 검증은 8절·ENGINEERING 8.4).** 현재 사양은 [ENGINEERING](../ENGINEERING.md) 7절이 정본이고, 이 문서는 이식 근거·결정 기록이다. 7절 지시 중 1~9번을 구현·실측했고(8번 실측 결과는 ENGINEERING 7.1·7.2: anchor 매칭 100%, km101 구조 동일, 33분 영상은 REFINE 병합으로 구간 2개라 구간 수 기준 미달), 그 뒤 REFINE 에 병합 한도를 추가했다(사용자 결정, ENGINEERING 7.1). D11(구간 수 입력 UI)·화면 표시는 남았다. 근거 문서: [REFERENCE_PIPELINE_ANALYSIS_20261101](../REFERENCE_PIPELINE_ANALYSIS_20261101.md)(R), [BANGUL_PIPELINE_ANALYSIS_20261101](BANGUL_PIPELINE_ANALYSIS_20261101.md)(B), [RESULT_JSON_FORMAT_20261101](../RESULT_JSON_FORMAT_20261101.md)(J). 아래에서 "사용자 확정"은 사용자가 말한 요구, "제안"은 이 분석의 권고, "결정 필요"는 사용자가 정해야 할 항목이다.

사용자 확정 요구사항(2026-11-01):
1. 자막 생성 이후 단계(목차 나누기 → 목차별 요약 → 전체 요약 → 키워드)를 reference 방식으로 바꾼다.
2. 결과 JSON은 `요약 결과파일/km101.json`·`rs101.json`과 같은 형태로 추출한다.
3. 방울자막에 없는 항목(키워드, `tag_all_text` 등)을 추가하되, 추가 방식은 reference 코드를 이용한다.
4. 결과 단위는 영상 한 개(AGENTS.md).
5. **영어 번역(ko2en) 기능은 필요 없다.** 목표 JSON의 `ko2en_summary`·`ko2en_timestamp_script`·`ko2en_full_script` 키는 형식 일치를 위해 두되 값은 빈 문자열 `""`로 둔다(Java `VideoDto`는 이 셋을 `String`으로 받으므로 `""`가 허용된다). LABEL·SUMMARY 프롬프트의 ko2en 출력 필드는 이식하지 않는다.
6. **실행 환경은 로컬 CPU만이다.** reference는 GPU vLLM 서버·OpenAI API·로컬 중 택일(`main.py --mode auto|local|server|api`, `settings.vllm_server_url`)이었지만, 지금은 GPU 서버도 API 키도 없다. 이식은 방울자막의 CPU Qwen3.5-4B(llama.cpp, 문맥 8,192, 동시 1)만 전제로 하고 server/api 모드·vLLM 클라이언트는 옮기지 않는다. 호출 수·입력 크기는 이 모델 기준으로 맞춘다(3절).
7. **목차 경계 방식**: reference처럼 **영상 길이에 따라 정한 슬라이딩 창으로 임베딩을 비교해 주제 전환이 의심되는 구간을 먼저 고르고, 그 구간을 LLM이 판단해 목차를 나눈다.** 임베딩만으로 경계를 확정하지 않고(현재 방울자막 DP 방식), LLM에게 전문 전체를 읽혀 찾게 하지도 않는다. 창 크기는 reference `dynamic_window_size`(30분 미만 30초, 2시간 미만 60초, 그 외 90초, step 15초)를 출발점으로 한다.
   - 주의(코드 확인): reference **현 코드**는 임베딩 후보(`_top_candidates`, 청크당 상위 20개)를 계산만 하고 ANCHOR_PLAN 프롬프트에 넘기지 않는다(`segment_planner.py:371,415,531-547`). 후보를 LLM에 넘기는 것은 폐기된 `SEGMENT_PLAN_USER_TEMPLATE`의 `[임베딩 경계 후보]` 항목(`prompts.py:69-70`)에만 남아 있다. 즉 사용자가 말한 방식은 reference의 설계 의도이고, 이식에서는 ANCHOR_PLAN 프롬프트에 후보 시각 목록을 다시 넣어 구현한다(7절 2번).

## 1. 단계 매핑표

| 단계 | reference 모듈·함수 | 방울자막 현재 | 판정 |
|---|---|---|---|
| 입력 단어 시각 | `MergedResult.words`(단어 타임스탬프) | `recognition_originals.content[].words`(있는 작업만, snapshot에는 없음) | **보강**: snapshot에 words 전달 경로 추가(B 2절) |
| 압축 텍스트·Tier | `_compress_text`(10초 줄), `strategy.select_tier` | 없음(문맥 단위 100자) | **신규 이식** |
| 청크 분할 | `_split_into_chunks`(텍스트 상한 5k/70k + 임베딩 경계) | 없음 | **신규 이식**(임베딩은 3절 참고) |
| 임베딩 신호 | sentence-transformers e5-large/MiniLM TextTiling depth | Harrier 270M + 다중 창 + DP | **대체 가능**: `BoundaryDetector` 인터페이스(`embed(texts)`→벡터, `cosine_sim`)에 `HarrierEmbedding.encode`를 어댑터로 연결하면 모델 추가 없이 reference 신호 계산 가능(제안) |
| 경계 결정 | ANCHOR_PLAN(LLM, 압축 텍스트만 입력) → `word_lookup` 퍼지 매칭 → snap. 임베딩 후보는 계산만 하고 LLM에 미전달 | `segment_dp` + `refine_boundaries`(LLM 없음) | **교체**(사용자 확정 7): 임베딩 창 비교로 의심 구간 후보 → ANCHOR_PLAN 프롬프트에 후보 시각 목록을 넣어 LLM이 판단 → anchor → 단어 시각. 방울 계약 "경계 = 자막 사이, 소유권 완전 분할"(`validate_coverage`) 유지 → anchor 시각을 가장 가까운 자막 시작으로 snap하는 단계 추가(제안) |
| 구간 제목·소제목·요약 | ANCHOR_LABEL 1회/구간(제목+소제목 2~4+요약 150자+ko2en) | `title_chapters`(제목만, 발췌 700토큰, 스키마 강제, 한국어 검증) | **교체 또는 결합**: LABEL 프롬프트를 Qwen JSON 스키마로 강제해 호출. 방울의 `check_evidence`·`korean` 검증은 제목에 유지 권장 |
| 이음매 REFINE | T3만, LLM `{merge, new_anchor_text}` | 없음 | 신규 이식(T3 영상에만) + 병합 한도(reference 에 없음, 실측 뒤 추가) |
| REBALANCE | 길이 비율 병합/분할 + 사용자 target_count | DP 벌점(K 1..12) | 신규 이식 |
| 전체 요약 | `Summarizer` 1회: direct(전문 전체) / cascade(제목+요약 목록) | 계층 축약(조각 NOTE → 목차 메모 → REDUCE → 최종) | **결정 필요**(3절): direct는 Qwen 문맥 초과. 제안: reference `SUMMARY_SYSTEM`의 출력 형식(summary+tags)을 방울 최종 호출에 적용하고 입력은 방울 계층 축약 또는 cascade 목록 |
| 키워드 | `SUMMARY_SYSTEM` `tags` 콤마 문자열 | 없음 | **신규**: 전체 요약 호출 응답에 `tags` 배열 추가 → `tag_text`/`tag_all_text` list |
| SRT 교정 | CORRECTION 1회(전체) | 없음(사용자 저장본이 correction 자리) | 결정 필요(6절) |
| ko2en | LABEL·SUMMARY 응답 필드(제목·소제목·요약·태그), SRT·전문은 생성 안 함 | 없음, 제목은 영어 금지 | **이식하지 않음(사용자 확정 5)** — 키만 `""`로 투영 |
| 출력 | `PipelineResult.to_output_json` → `{stem}.json`(BOM, indent 4) | `analysis_compat.km101` + `analysis_exports` | **교체**: J 6절 설계표대로 투영 함수 재작성 |
| 오케스트레이션 | 한 프로세스 순차 실행, 서버 UI는 프로세스 로그 폴링 | Worker 단일 스레드, 요청·실행 테이블, 체크포인트, 취소·일시중지, stale 판정 | **유지**(방울 쪽이 상위) — reference 알고리즘을 `analysis_topics.analyze`/`summary_generation.generate` 자리에 끼운다 |

## 2. 출력 필드 매핑

J 3·5·6절에 필드별로 정리했다. 요약: 있음 9개(그대로), 형식만 다름 5개(시각 형식, 소제목 수, correction 의미, 최상위 추가 키, BOM), 없음 8개(태그 2, 요약 2, 구간 요약, ko2en 3).

## 3. 제약 차이와 수치

| 항목 | reference 전제 | 방울자막 | 영향 |
|---|---|---|---|
| LLM | vLLM GPU 서버, `gpt-oss-120b`(reasoning), 동시 8, 요청당 max_tokens 2,000~8,000, 응답 자유 텍스트 → `_extract_json` | llama.cpp CPU, Qwen3.5-4B Q4_K_M, `--parallel 1`, 문맥 8,192, 출력 예약 1,500, JSON 스키마 강제, 요청 900초 한도 | 병렬 호출은 전부 직렬화. 입력은 8,192 − 1,500 − 256 = **6,436토큰** 안이어야 함 |
| ANCHOR_PLAN 입력 | 청크 ≤5,000자(T2/T3) / ≤70,000자(T1) | 실측 최대 4,951자 ≈ 3,300~3,800토큰(R 8절) | T2/T3 청크는 들어감. **T1(10분 미만) 70,000자 상한은 불가** → T1도 5,000자 상한 적용 필요(제안). 제목 발췌 예산 2,800은 PLAN엔 미적용 |
| ANCHOR_LABEL 입력 | 구간 원문 전체 | 실측 최대 2,325자 ≈ 1,500~1,800토큰 | 들어감. 긴 구간(15분+)이면 초과 가능 → 방울 `split_record` 방식 조각 필요 |
| REFINE | 300자+300자 | ≈1,100~1,300토큰 | 들어감 |
| SUMMARY direct | 전문 전체 ≤70,000자 | 1,212초 영상 7,945자 ≈ 5,300~6,100 / 1,988초 11,937자 ≈ 8,000~9,200토큰 | **20분 넘으면 초과**. direct 모드 포기 또는 cascade 강제 |
| CORRECTION | SRT 전체 1회, 출력도 같은 길이 | 10,271자 / 14,640자 ≈ 6,800~11,300토큰 | **입력만으로 문맥 초과, 출력 1,500 예약도 부족**. 블록 묶음(예 20블록) 분할 필수 |
| 임베딩 | e5-large(560M) / MiniLM, GPU 가능 | Harrier 270M CPU(실측 임베딩 133개 28.8초) | 창 60초/step 15초로 30분 영상 ≈120창 → 비슷한 규모. 어댑터로 재사용 |
| 토큰 수 | 측정 안 함 | `/tokenize`·`/apply-template`로 사전 측정 | 이식 코드는 방울 `fits()` 패턴을 따라 사전 검사해야 함 |
| 재시도 | temperature +0.2 재시도 1~3회 | 오류 코드 힌트 재시도 1회, 분할 재귀 | 스키마 강제라 JSON 파싱 실패는 거의 없음. "title 비어 있음" 재시도만 남김(제안) |
| 실행 환경 | 서버에 vLLM·STT 서버 상시 기동, settings.json | `git pull` + bat 한 번으로 자동 설치, 모델 SHA 고정 | 새 패키지(rapidfuzz 등) 추가 시 `requirements-windows.txt`·bat 갱신 필요 |
| 실패 시 | 단일 "전체" 구간·빈 요약으로 저장(실패가 결과로 남음) | failed 상태 + 재시도, 결과 미게시 | 방울 정책 유지 |

토큰 환산은 한국어 1.3~1.5자/토큰 가정이며 Qwen 토크나이저 실측이 아니다(R 8절). 이식 전 실제 `/tokenize`로 재측정해야 한다.

## 4. 알고리즘 차이 요약 (사용자가 바뀌는 점을 이해하기 위한 요약)

| 관점 | reference | 방울자막 |
|---|---|---|
| 경계를 누가 정하나 | LLM이 "구간 시작 발화 첫 6~10단어"를 인용 → 단어 시각으로 변환 | 임베딩 통계(DP)가 정하고 LLM은 제목만 |
| 경계 위치 단위 | 단어 시작 시각(snap) | 자막 줄 시작 시각 |
| 구간 수 | LLM이 범위(target_min~max) 안에서 선택, 사용자 지정 가능, 길이 비율로 보정 | DP 목적함수가 1..12 중 선택(아슬아슬 진단) |
| 경계 실패 시 | 균등 분할로 조용히 대체 | PARTITION_INVALID 실패 |
| 구간 메타 | 제목·소제목·요약·ko2en 한 번에 | 제목만, 근거 검증(숫자·한자·한국어) |
| 전체 요약 | 전문 또는 목차 요약을 한 번에 | 계층 축약 |
| 검증 | JSON 형식만 | 입력 해시·소유권·근거·형식 |
| 재현성 | temperature .3, seed 없음 | temperature .2, seed 42, 지문 고정 |

## 5. 기존 문서 주장 검증표

2026-11-01, 문서 12종의 목차·요약·모델·km101 관련 주장을 현재 소스와 대조했다(정적 대조만, 테스트·실행은 하지 않음). 판정: 일치 / 불일치 / 폐기(코드에 더 이상 없음) / 미검증(과거 관측 수치 등 코드로 판정 불가). 일치 항목은 수만 적고, **불일치·폐기만** 줄과 근거를 적는다. 줄 번호는 `cat -n` 기준, 약어 R=`reference_project/water_STT`, A=`backend/app`, F=`frontend`.

| 문서 | 결과 | 불일치·폐기 항목(문서 줄 → 코드 근거) |
|---|---|---|
| `EDO_STT_AI_CODE_READING_GUIDE.md` | 흐름·줄 번호·함수명 주장 50여 건 **모두 일치** | **불일치 1**: 모든 읽기 링크의 `Documents/…/edo_stt_ai/water_STT/` 경로(L52, 62, 73, 83 등) → 실제 위치는 `reference_project/water_STT/`(줄 번호·파일명은 유효). 보강: `_top_candidates`·`prev_context` 미사용, `achat_many` 미사용, `settings.vllm_base_url`(R/main.py:396,450)은 `settings.py:38`의 `vllm_server_url`과 이름이 달라 그 분기는 AttributeError |
| `BANGUL_CODE_READING_GUIDE.md` | 목차·요약 관련 주장 전부 일치(줄 번호 현 소스와 동일) | 미검증 1: 기준 브랜치 `refactor/readable-code`(L3) — 현재 main에 병합됨 |
| `AI_SUMMARY_STAGE_DESIGN.md` | 일치 5, **불일치 2, 폐기 2** | L6 "Qwen3.5 Q8_0" → A/analysis_model_spec.py:69-73은 4B Q4_K_M; L7 "최소 구간 병합" → 전역 DP에 병합 단계 없음(A/analysis_boundaries.py:26-32); L9 "원문 ID 선택·근거/숫자/언어/조건 검사" → 폐기(A/summary_generation.py:137-144 형식만, 410 `content_validation='disabled'`); L10 "v1/v2/v3 읽기 유지" → 폐기(A/analysis_status.py:24, 2026-10-31 삭제) |
| `CHAPTER_SUMMARY_20261026.md` | 전부 일치(v7, 체크포인트만 내부 요약, 8192/1500/256, 4단계·64회·200만자) | 수치(L29-39)는 미검증 관측 |
| `CHAPTER_BOUNDARY_ALIGNMENT_20261027.md` | 5절 이후 현재 구현 주장 전부 일치 | L9 pipeline v5, L27 "정밀 보정 없음", L34 "앞 6개+분산" → 문서가 스스로 "수정 전" 기록으로 표시한 과거 서술(현재 v6·refine·6+6+도입≤6) |
| `HARRIER_QWEN35_DESIGN.md` | 설정표·알고리즘·모델 주장 전부 일치 | **폐기 1**: L44 "구 v2/v3 요약/태그 투영 읽기 호환 유지" → A/analysis_compat.py에 legacy 경로 없음(F/analysis.js:456-460 `legacySummary`만 사문으로 잔존) |
| `MODELS.md` | **불일치 6** | L3 "음성 인식은 Turbo 하나", L29 "Turbo만 허용" → A/config.py:30-35 small/medium/turbo 3종(ENGINEERING R-02와도 충돌); L18 "제목·요약 Qwen3.5-0.8B Q8_0", L20 `Qwen3.5-0.8B-Q8_0.gguf` → spec:69-73 4B Q4_K_M `Qwen3.5-4B-Q4_K_M.gguf`; L25 "이전 0.6B/4B 보존" → 4B가 현재, 0.6B·0.8B 프로필 삭제(spec:67-68). **신규 독자가 그대로 믿으면 잘못된 가중치를 준비하게 되는 문서** |
| `reference_project/README.md` | 일치 | 구문 검사 수치(L22-25) 미검증 |
| `QWEN4B_SUMMARY_INTEGRATION_20261025.md` | **폐기 다수** | L5,7 initial-synthesis v5/v6, L11 "제목 0.8B·요약만 4B", L12 "원문 전체 한 번에 종합", L14 "3~10문장·반복·숫자 검사 + 1회 보완", L17,62 "요약 전용 모델·전용 env", L18 "0.8B·4B 모두 준비", L52,81 `tests/run_summary_integration.py`(없음), L98 pipeline v5 → 현재 v7 계층 요약·공용 4B(A/summary_generation.py:61, A/main.py:158-175). L1이 "본문은 과거"라고 밝히고 있음 |
| `WHOLE_SUMMARY_RECOVERY_PLAN_20261025.md` | **불일치 1, 폐기 3** | L3 "현재 운영 사양은 4B 직접 종합" → v7 계층; L5,14 "제목 기반 원문 선택 방식 구현·검증 완료", L9 "기존 제품은 제목을 입력 안 함" → 현 코드에 없음(A/summary_generation.py:129-134는 title 포함) |
| `SUMMARY_CONDITION_FIX_20261025.md` | **폐기 전부** | L7-9,13-16 공유 검증기 오탐·수정 계획, L34 Kiwi 재사용 문장 검사, L35 `initial-synthesis-v6`·`summary_conditions`, L39-40 `test_summary_conditions.py`, L53 analysis_generation 조건 검사 → 모두 코드에 없음(심볼 grep 0건). 잔존 상수: A/analysis_generation.py:72-74 RETRYABLE의 `SUMMARY_INCOMPLETE`·`UNSUPPORTED_CONDITION`, A/summary_service.py:53 |
| `ENGINEERING.md` 목차·요약·모델·km101·다운로드 절 | 전부 일치(7.1·7.2·R-02~R-14·모델 표·API·처리 순서·phase 매핑·km101 8필드) | 수치 관측(L346, 366-390) 미검증; L37 Git 제외는 디렉터리가 아니라 가중치 확장자 기준(.gitignore:5-12); 7.1 L318 "v1~v3 읽기 호환 삭제"와 달리 프런트 `legacySummary` 경로가 사문으로 남아 있음 |

**정리**: 이식 판단에 쓰이는 현재 사양 문서(ENGINEERING 7절, HARRIER_QWEN35_DESIGN, CHAPTER_SUMMARY, BANGUL_CODE_READING_GUIDE)는 코드와 일치한다. **MODELS.md와 AI_SUMMARY_STAGE_DESIGN.md는 현재 모델(4B Q4_K_M, STT 3종)과 정면으로 어긋나** 수정이 필요하다(이번 작업 범위 밖, 후속). 2026-10-25 날짜의 요약 문서 3종(QWEN4B_SUMMARY_INTEGRATION·WHOLE_SUMMARY_RECOVERY_PLAN·SUMMARY_CONDITION_FIX)은 폐기된 세대의 기록이며 현재 사양으로 읽으면 안 된다(AGENTS.md "폐기된 계획을 현재 설명에 남기지 않는다" 기준으로 `docs/history/` 이동 후보). EDO 가이드는 내용이 맞고 링크 경로만 옛것이다.

## 6. 결정 목록 (사용자가 정할 것)

| # | 결정 | 선택지 | 제안 | 근거 |
|---|---|---|---|---|
| D1 | 정본 JSON 변종 | (a) km101/rs101 (b) formatter.py/js105 | **(a)** | 사용자 확정 + Java `List<String>` 타입(J 2절) |
| D2 | `tag_text`/`tag_all_text` 타입 | list / str | **list** | Java는 비어 있지 않은 문자열이면 파싱 실패 |
| D3 | 최상위 `schema_version`·`analysis_kind` | 제거 / 유지 | **제거**(파일 형식 일치). 내부 결과(analysis_runs.result)에는 유지 | Java는 무시하므로 어느 쪽도 저장은 됨 |
| D4 | `timeline_start/end` | `HH:MM:SS` / `HH:MM:SS,mmm`; 끝 = 다음 시작 −1초 적용 여부 | **`HH:MM:SS`**, −1초는 미적용(reference 현 코드는 연속 경계) | J 3.3 |
| D5 | `timestamp_script_correction` 의미 | (a) 사용자 저장본(현재) (b) LLM 교정본 (c) 둘 중 저장본 우선 | **(a)**를 기본으로 두고 (b)는 2차 | Qwen으로 SRT 전체 교정은 분할 필수, rs101처럼 블록 유실 위험(J 3.2) |
| D6 | `ko2en_*` 포함 | — | **결정됨(2026-11-01): 제외.** 키는 `""`로 유지 | 사용자 "영어로 번역하는 기능은 필요 없음" |
| D7 | 전체 요약 입력 | reference direct / cascade / 방울 계층 축약 유지 + 출력 형식만 reference | **방울 계층 축약 유지 + 최종 호출에 tags 추가** | 3절 토큰 수치 |
| D8 | 구간 요약(`timeline_summary`) 출처 | ANCHOR_LABEL summary / 방울 chapter_notes 노출 | **ANCHOR_LABEL**(사용자 확정 "reference 코드 이용") | 계층 축약 메모는 내부 요약용 문체 |
| D9 | 목차 제목 생성 | ANCHOR_LABEL title / 방울 title_chapters 유지 | ANCHOR_LABEL로 통일하되 `korean`·`check_evidence` 검증 유지 | 호출 수 절약(구간당 1회) |
| D10 | 경계 알고리즘 | — | **결정됨(2026-11-01)**: 영상 길이별 슬라이딩 창 임베딩 비교 → 의심 구간 → LLM 판단(anchor). Harrier를 그 임베딩에 쓰고, 후보 시각 목록을 ANCHOR_PLAN 프롬프트에 넣는다 | 사용자 확정 7, 1절 |
| D15 | LLM 실행 방식 | — | **결정됨(2026-11-01)**: 로컬 CPU Qwen3.5-4B만. reference의 vLLM 서버·OpenAI API 모드는 이식하지 않음 | 사용자 확정 6 |
| D11 | 사용자 구간 수 입력 UI | 추가 / 보류 | 1차 보류(`plan_chapters(target_count=)` 인자만 있고 API·화면 없음) | reference `--target-segments` |
| D12 | 단어 타임스탬프 없는 옛 작업 | 재인식 요구 / 자막 줄을 어절 균등 분배로 근사 | **어절 균등 분배 폴백**(실행 확인에서 쓴 방식) | DB 28행 중 17행이 words 없음 |
| D13 | 파일 저장 형식 | utf-8-sig indent 4 / 현재 utf-8 indent 2 | **utf-8-sig, indent 4** | 목표 파일과 바이트 수준 일치 |
| D14 | 기존 결과·테스트 호환 | 기존 v4 결과를 stale로 전환(pipeline 이름 변경) | 자연스럽게 stale(갱신 필요 표시) | `analysis_topics.py:34-36` |

## 7. 이식 작업 지시 초안 (Fable 5.1 세션용)

전제: AGENTS.md 준수(문서 같은 커밋, 실험 전 판정 기준 정의, 사용자 데이터 미커밋), `reference_project/`는 읽기만, 코드 스타일은 ENGINEERING 4.3. 아래 순서는 각 단계가 테스트 가능하게 끊은 것이다.

1. **입력 보강**: `SourceSnapshot`에 선택 필드 `words`(자막별 단어 시각) 추가 또는 `capture_source`가 `recognition_originals`의 words를 함께 돌려주는 경로. words 없는 작업은 어절 균등 분배(D12). 테스트: snapshot 해시 변화가 기존 결과를 stale로 만드는지 확인.
2. **reference 모듈 이식**(`backend/app/` 새 파일, 한글 주석·모듈 머리 설명): `word_lookup`(normalize/find_anchor/apply_anchors/snap), `strategy`(Tier·target 범위), `segment_planner`의 압축 텍스트·청크 분할·anchor 해석·REFINE·REBALANCE·fallback 제목, `prompts`의 ANCHOR_*·SUMMARY_* 문자열. LLM 호출은 `LlamaTextModel.generate(prompt, schema)`로 바꾸고(스키마: segments[].anchor_text / title·subtitle·summary / merge·new_anchor_text / summary·tags — ko2en 필드는 프롬프트와 스키마에서 제거), 토큰 사전 검사(`prompt_tokens`)와 T1 청크 상한 5,000자를 적용. **ANCHOR_PLAN 프롬프트에 `[임베딩 경계 후보 — 이 근처에서 주제 전환을 확인]` 항목을 추가**해 `_Chunk.candidates`(`_top_candidates`, 상위 20개 `HH:MM:SS`)를 넘긴다(사용자 확정 7; 문구는 폐기된 `SEGMENT_PLAN_USER_TEMPLATE:69-70`을 재사용). 후보가 많으면 토큰이 늘어나므로 청크당 후보 수(예 8개)를 실측 뒤 정한다. rapidfuzz는 추가하지 않고 difflib 사용(의존성 최소).
3. **경계 → 자막 소유권**: anchor 시각을 가장 가까운 자막 시작으로 snap해 `owned_segment_ids`를 만들고 `validate_coverage`를 통과시킨다. 임베딩 신호는 `BoundaryDetector`(영상 길이별 창 30/60/90초, step 15초, TextTiling depth)를 `HarrierEmbedding.encode` 어댑터로 돌려 만들고, 청크 분할·후보 시각·REBALANCE 분할에 모두 쓴다.
4. **구간 메타**: `chapters[]`에 `subtitle: list`, `summary: str` 추가(ko2en 없음) → `CHAPTER_FIELDS`·`validate_new_chapters`·`ChapterOnlyProjection` 갱신, 새 pipeline 이름.
5. **키워드**: 전체 요약 최종 호출 스키마에 `tags: array(string, 5~10)` 추가, 결과 `summary_runs.result.tags`.
6. **투영**: `analysis_compat.km101`을 J 7절 골격으로 재작성(목차 결과 + 요약 결과 결합; 요약이 없으면 `summary_all_text`·`tag_all_text`를 ""·[]로; `ko2en_summary`·`ko2en_timestamp_script`·`ko2en_full_script`는 항상 ""), `_sec_to_srt_ts` 시각, `error_message` 문자열 보장, 파일 utf-8-sig indent 4(D13). 다운로드·묶음 ZIP·`km101_ready`(요약 완료까지 요구할지 결정) 갱신.
7. **테스트**: B 8.2 표의 계약 테스트를 새 형식으로 갱신, km101.json과 구조 diff 테스트(키 집합·타입 동일), Java 규칙 테스트(`error_message` str, 리스트 타입, `timeline_start` 형식, 마지막 끝 ≥ 85%).
8. **실측**: 실제 Qwen으로 20분·30분 영상 각 1건 실행, 호출 수·토큰·시간·구간 수·anchor 매칭률(로그) 기록. 판정 기준(사전 정의): anchor 매칭률 ≥ 80%, 구간 수가 target 범위 안, km101 구조 diff 0, 소요 시간 상한(제목 단계 기준선 58초 대비 배수) — 수치는 실행 전에 확정.
9. **문서**: ENGINEERING 목차·요약 절, MODELS, 이 세 문서 갱신을 같은 커밋에.

완료 판정: (1) 결과 JSON 키 집합·타입이 km101.json과 동일(스크립트 diff), (2) Java DTO 타입·필수 규칙(J 4절) 통과, (3) B 8.1 기준선 테스트가 새 계약으로 전부 통과, (4) 실측 보고가 문서에 기록.

## 8. 이 분석의 검증 기록

- **독립 대조**(2026-11-01): 문서를 보지 않은 별도 에이전트에게 코드만으로 12개 질문(처리 순서·호출 수 공식, Tier 임계값, anchor 매칭 규칙, REBALANCE 조건, 요약 모드 임계·`tag_text` 타입, 출력 키·인코딩·시각 형식, 교정 조건·빈 필드, 살아있는 프롬프트·`segment_adjuster` 도달성, km101 필드·거부 규칙·키워드 유무, 요약 결과 키·chapter_notes 위치·토큰 예산·최소 호출 수, llama-server 인자·문맥 초과 처리, 요청 등록 위치·words 저장)에 답하게 해 R·B·J 문서와 대조했다. **12개 모두 일치**. 대조에서 보강한 세부 2건: `find_anchor_in_words`의 탐색 범위가 청크 끝으로 제한되지 않음(R 4.4), `strategy.py:68` 주석이 오래됨(R 4.1).
- **함수 색인 대조**: 두 사양 문서 끝에 대상 파일의 모든 `def`/`class`를 정의 줄과 함께 실었다(R 11절, B 10절).
- **테스트 기준선**: B 8.1(모두 OK). **실행 확인**: R 8절(가짜 LLM, 호출 수·입력 크기만 유효).
- 하지 않은 것: Qwen 토크나이저로 토큰 실측, 실제 LLM으로 anchor 매칭률·구간 수 측정, Java 데몬 빌드·DB 실행, rapidfuzz 설치 비교. 이들은 이식 단계의 실측 항목(7절 8번)이다.
