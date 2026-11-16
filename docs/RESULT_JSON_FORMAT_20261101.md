# 목표 결과 JSON 양식 — reference 산출물·생성 코드·Java 소비자·방울자막 대조

상태: **2026-11-01 실측·정독 완료. 사용자 확정 요구사항: 방울자막의 결과 JSON은 `reference_project/요약 결과파일/km101.json`·`rs101.json`과 같은 형태여야 한다.** 이 문서는 그 형식을 필드 단위로 확정하고, 각 필드를 reference의 어느 코드가 만들었는지, Java 데몬이 어떻게 소비하는지, 방울자막에 지금 있는지/없는지를 적는다. 수치는 `scratchpad/json_probe.py`(utf-8-sig 로드)로 세 파일을 실측한 값이다.

관련: [REFERENCE_PIPELINE_ANALYSIS_20261101](REFERENCE_PIPELINE_ANALYSIS_20261101.md), [BANGUL_PIPELINE_ANALYSIS_20261101](history/BANGUL_PIPELINE_ANALYSIS_20261101.md), [PORT_GAP_ANALYSIS_20261101](history/PORT_GAP_ANALYSIS_20261101.md).

## 1. 산출물 세 개의 정체

| 파일 | 내용 | 생성 주체(판정) |
|---|---|---|
| `요약 결과파일/km101.json` | 31분 영상, 8구간, 태그 9개, ko2en 자막·전문 채워짐 | **water_STT 현 코드로 재현 불가**(2절 변종 차이). `formatter.py:4,23,55`가 "local_whisperAI 호환 JSON"이라 부르는 이전 프로그램 또는 더 이전 세대 water_STT 산출물 |
| `요약 결과파일/rs101.json` | 4시간 영상(SRT 2,863블록, 04:00:18까지), 목차는 00:54:00까지 14구간, 경계가 4분 단위 라운드 시각(00:18:00, 00:22:00…) | 같은 변종. 라운드 시각은 "시각 직접 출력" 세대(`SEGMENT_PLAN_*` 또는 그 이전) 특징. anchor 방식(`segment_planner.py:22-25`)은 이 문제를 고치려 만든 것 |
| `water_STT/results/js105.json` | 7분 영상, 단일 구간 `0~7:12`, 제목 `안녕하세요`, subtitle `[]`, summary·tag 빈 값 | **water_STT 현 코드 산출물**. 제목이 `_generate_fallback_title`(첫 문장 20자, `segment_planner.py:1219-1240`) 결과이고 요약·태그가 비어 있어 LABEL 3회·Summarizer 모두 실패한 실행이다 |

세 파일 모두 UTF-8 **BOM**(EF BB BF)이 있고(`formatter.py:93` utf-8-sig), 들여쓰기 4다. km101과 rs101의 키 집합은 완전히 같다.

## 2. 두 변종의 키 차이 (실측)

| 위치 | km101/rs101 (목표) | js105 = formatter.py 현 코드 | Java DTO 타입 |
|---|---|---|---|
| 최상위 `tag_all_text` | **list[str] 9개** | **str ""** | `List<String>` (`CourseDto.java:18-19`) |
| `local[0].tag_text` | **list[str]** (= tag_all_text) | str | `List<String>` (`VideoDto.java:24-25`) |
| `local[0].ko2en_tag_text` | 없음 | str "" | `List<String>` (`VideoDto.java:27-28`) |
| `local[0].learning_goal` / `learning_contents` | 없음 | str "" / str "" | `String` / `List<String>` (`VideoDto.java:54-58`) |
| `timeline_text[].timeline_script` | 없음 | str(구간 SRT) | `String` (`VideoTimelineDto.java:33-34`) |
| `timeline_text[].ko2en_timeline_title/subtitle/summary/script` | 없음 | str / list / str / str | 있음 (`VideoTimelineDto.java:36-46`) |
| 그 외 공통 키 | 아래 3절 | 같음 | |

Java는 모든 DTO에 `@JsonIgnoreProperties(ignoreUnknown=true)`라 두 변종을 모두 **읽을 수는** 있지만(`*Dto.java:15`), `List<String>` 자리에 **비어 있지 않은 문자열**("태그1, 태그2")이 오면 `ACCEPT_SINGLE_VALUE_AS_ARRAY`가 꺼져 있어 `MismatchedInputException` → 저장 실패·재분석(95/90)이 된다(`SaveResultJob.java:80-95`). 빈 문자열 `""`만 `coercionConfigFor(ArrayList).setCoercion(EmptyString, AsNull)`로 null 처리된다(`SaveResultJob.java:82-83`). **따라서 js105 변종(태그가 실제로 채워진 경우)은 Java 소비자와 맞지 않고, 목표는 km101/rs101 + Java DTO 타입이다.**

## 3. 목표 형식 필드 표

생성 주체 열은 reference에서 그 값을 만드는 코드다. 방울자막 열의 분류: **있음**(그대로 투영 가능) / **형식만 다름** / **없음**(새 생성 단계 필요). 방울자막 근거는 `bangul-subtitle-windows/backend/app/analysis_compat.py:61-86`(km101 투영)과 `analysis_schema.py:304-363`(ChapterOnlyProjection)이다.

### 3.1 최상위

| 키 | 타입 | km101/rs101 실측 | 생성 주체(reference) | Java 소비 | 방울자막 |
|---|---|---|---|---|---|
| `tag_all_text` | list[str] | 9개, 2~8자 명사구 | `Summarizer`가 `tags` 문자열로 받음(`summarizer.py:111-116`) → formatter가 문자열 그대로(`formatter.py:79`). **list 분리 코드는 reference에 없음** | `distinct()` → 각 항목 `replaceAll("[^가-힣a-zA-Z-]","")` → `TD_EU24102.KWRD_TAG_NM`(`SaveResultJob.java:313-330`) | **없음** |
| `summary_all_text` | str | 369~397자, 6~7문장 | `Summarizer` `summary`(`summarizer.py:112`) → `formatter.py:80` | `error_message`가 비어 있을 때 `TM_EU24101.SBJECT_SMY_CTNT`(`SaveResultJob.java:305-308`) | **없음**(요약은 `summary_runs`에 따로 있고 km101에 넣지 않음) |
| `error_message` | str | "" | `PipelineResult.error or ""`(`formatter.py:81`) | **필수**: null·누락이면 `.length()` NPE → 91(`SaveResultJob.java:305,346`). 길이>0이면 요약·대본 6컬럼에 오류 문구 저장 | 있음(`Literal['']`) |
| `local` | list[1] | 1개 | `[local_entry]`(`formatter.py:82`) | 비어 있으면 91; `local.get(0)`만 실질 사용 | 있음(max_length 1) |
| (방울 추가) `schema_version`, `analysis_kind` | int, str | 목표 파일에 **없음** | — | ignoreUnknown으로 무시됨 | 방울만 있음(`analysis_schema.py:360-361`) — 형식 일치를 위해 제거 여부 결정 필요 |

### 3.2 `local[0]`

| 키 | 타입 | km101/rs101 실측 | 생성 주체(reference) | Java 소비(`SaveResultJob.java`) | 방울자막 |
|---|---|---|---|---|---|
| `input_key` | str | "1" | `--input-key`(`main.py:234`; Java는 CNTNTS_ID) | 미사용 | 있음(job_id) |
| `input_name` | str | "km101" | `--input-name`(Java는 정제된 CNTNTS_NM) | 미사용 | 있음(파일 stem) |
| `tag_text` | list[str] | = tag_all_text | 위와 같음 | `distinct`+정제 → `TD_EU24104.KWRD_TAG_NM`(:374-400); `ko2en_tag_text` 같은 인덱스 → `KWRD_ENGL_TAG_NM` | **없음** |
| `timestamp_script` | str | SRT 원문, 403/2,863/70블록, `HH:MM:SS,mmm` | `MergedResult.srt_text`(`srt_merger.py:250-304`) | `CNTNTS_KOREAN_CAPT_CTNT`(:357) | 있음(원본 인식 SRT, `analysis_schema.py:291-293`) |
| `timestamp_script_correction` | str | km101: 같은 403블록·타임스탬프 동일·텍스트만 교정. rs101: 2,861블록(LLM이 2블록 유실) | CORRECTION LLM(`main.py:431-441`), 실패 시 원본 | `CNTNTS_KOREAN_CAPT_CRRC_CTNT`(:358) | **형식만 다름**: 방울은 "사용자 저장 수정본"이며 저장 안 했으면 ""(`analysis_schema.py:296-301`). 의미(LLM 교정 vs 사람 수정)가 다르다 |
| `full_script` | str | SRT 텍스트를 공백으로 이은 전문 | `MergedResult.full_text` | `CNTNTS_KOREAN_SCRIPT_CTNT`(:354) | 있음 |
| `full_script_correction` | str | 교정 전문(원문과 다름) | **reference 현 코드는 "" 고정**(`main.py:466`) | `CNTNTS_KOREAN_SCRIPT_CRRC_CTNT`(:355) | 형식만 다름(저장본 전문 또는 "") |
| `summary` | str | = summary_all_text | `Summarizer` | `CNTNTS_KOREAN_SMY_CTNT`(:356) | **없음** |
| `ko2en_timestamp_script` | str | 369/654블록 영문 SRT(한글과 블록 수 불일치 → 줄 정렬 아님) | **reference 현 코드는 "" 고정**(`main.py:467`) | `CNTNTS_ENGL_CAPT_CTNT`(:359) | **없음**(생성 수단 없음) |
| `ko2en_full_script` | str | 영문 전문 21,670/46,027자 | "" 고정 | `CNTNTS_ENGL_SCRIPT_CTNT`(:361) | **없음** |
| `ko2en_summary` | str | 893/1,061자 | `Summarizer` `ko2en_summary`(같은 호출 응답) | `CNTNTS_ENGL_SMY_CTNT`(:360) | **없음** |
| `timeline_text` | list | 8/14개 | `_plans_to_sections` → `SectionResult.to_dict` | 3.3절 | 있음(필드 4개만) |
| `contents_text` | list | = timeline의 (title, subtitle) | `SectionResult.to_contents_dict` | **"사용하지 않는 데이터"**(:369-370) | 있음 |
| `learning_goal`, `learning_contents`, `ko2en_tag_text`, `ko2en_learning_*` | — | **목표 파일에 없음** | formatter는 "" | Java DTO에 있음(없어도 됨) | 없음 — 넣지 않는 것이 목표 형식과 일치 |

### 3.3 `timeline_text[]` 항목

| 키 | 타입 | km101/rs101 실측 | 생성 주체(reference) | Java 소비 | 방울자막 |
|---|---|---|---|---|---|
| `timeline_start` / `timeline_end` | str | `HH:MM:SS`(초 단위). 첫 시작 00:00:12(첫 발화), **끝 = 다음 시작 − 1초**(00:02:09 → 00:02:10) | `_sec_to_srt_ts`: `int(round(sec))` → `HH:MM:SS`(`section_analyzer.py:57-68`). reference 현 코드는 끝 = 다음 시작(연속, `word_lookup.py:370`)이라 −1초 규칙은 이전 세대 특징 | `getTimeToSeconds`: `HH:MM:SS` 또는 `HH:MM:SS,mmm`만 허용, ms 버림, `.`소수·공백이면 NumberFormatException → 91(`SaveResultJob.java:654-687`) | **형식만 다름**: `HH:MM:SS,mmm`(`analysis_compat.py:53-58`) — Java는 읽지만 파일 형식이 다름 |
| `timeline_title` | str | 8~17자 | ANCHOR_LABEL `title`(`segment_planner.py:642`, 20자 요청·50자 절단) | `TIME_LINE_TIT`(:413) | 있음(1~80자 한국어, `analysis_topics.py:74`) |
| `timeline_subtitle` | list[str] | **4~12개**, 7~22자(중앙 13) | ANCHOR_LABEL `subtitle`(프롬프트는 2~4개 요구 → km101의 8개는 다른 프롬프트 세대) | `joinListWithNewlineLimited(…,166)`: 누적 165자를 넘기는 줄부터 전부 버림 → `TIME_LINE_SB_TIT`(:414) | **형식만 다름**: `[title]` 1개 복제(`analysis_compat.py:76`) |
| `timeline_summary` | str | 53~100자 | ANCHOR_LABEL `summary`(150자 요청·300자 절단) | `TIME_LINE_SMY_CTNT`(:415) | **없음**(방울 요약의 목차별 메모는 체크포인트에만 있음, BANGUL 문서 4.3) |
| `timeline_script` | str | **목표 파일에 없음** | `_extract_segment_srt`(js105 변종에만) | `TIME_LINE_SCRIPT`(:416), 없으면 null | 없음 |
| `ko2en_timeline_*` | — | **목표 파일에 없음** | ANCHOR_LABEL ko2en 필드(js105 변종에만) | 있음, 없으면 null | 없음 |
| `question_answer` | list[dict] | **목표 파일에 없음**(방울 추가, 2026-11-13) | — | 모르는 키라 무시(4절, timeline DTO 실코드 미확인) | 생성 범위 `문제 생성`이면 상·중·하 3문항, 아니면 `[]`. 항목은 AIHub `question_answer[]`와 같은 필드·순서: `question_script`(근거 자막 원문), `image_description`(""), `audio_start_time`·`audio_end_time`(`HH:MM:SS.mmm`), `question`, `answer_1`~`answer_5`(보기 2~5개, 없는 보기는 `""`), `answer`(1부터 세는 정수 배열), `fib_info`("true"/"false"), `answer_level`(보기 수-1, 2지=1 … 5지=4), `question_level`(상/중/하), 그리고 AIHub 에 없는 방울 추가 필드 `verification`(`""`·`"passed"`·`"review"`)·`verification_reasons`(사유 코드 배열)를 맨 뒤에 둔다. 모델 해설은 없다(근거는 `question_script`). ENGINEERING 7.3 |

### 3.4 `contents_text[]` 항목

`{main_title: str, subtitle: list[str]}` — 세 파일 모두 `timeline_text[i]`의 (`timeline_title`, `timeline_subtitle`)와 동일(실측 True). Java는 쓰지 않는다. 방울은 있음(subtitle 1개).

## 4. Java 소비자가 강제하는 규칙 (목표 파일에 맞출 때 지켜야 할 것)

1. `error_message`는 항상 문자열로 존재(정상 ""). `local`은 비어 있지 않은 배열.
2. 리스트 필드(`tag_all_text, tag_text, timeline_subtitle, subtitle`)는 배열이어야 한다. 비어 있지 않은 문자열은 파싱 실패.
3. 태그는 저장 전 `[^가-힣a-zA-Z-]`가 지워진다 → 숫자·공백·특수문자가 든 태그는 변형된다(예 "K-water 캠프" → "K-water캠프"). 태그 수는 중복 제거 후 저장.
4. `timeline_subtitle`은 줄바꿈 결합 165자 안에 드는 앞쪽 항목만 저장된다.
5. `timeline_start/end`는 `HH:MM:SS`(또는 `,mmm`)만. ms는 버려진다.
6. **타임라인 범위 검사**(`SaveResultJob.java:440-466`): 영상 길이 > 600초이고 재변환 횟수 < `MAX_RECONVERSION_ATTEMPTS`(2)이면 `마지막 timeline_end(초) + floor(0.15 × 영상길이) ≥ 영상길이`여야 저장된다. 즉 마지막 구간 끝이 영상 길이의 85% 이상이어야 한다(rs101처럼 4시간 영상에 54분 목차면 거부되어 재분석된다).
7. 결과 파일 위치·이름은 `<-o 디렉터리>/<-n mediaId>.json`(`AnlsRequestJob.java:311-314`).

## 5. 방울자막 대조 요약 (3분류)

| 분류 | 필드 |
|---|---|
| 있음 | `error_message`, `local[1]`, `input_key`, `input_name`, `timestamp_script`, `full_script`, `timeline_title`, `contents_text.main_title`, 구간 수·순서 |
| 형식만 다름 | `timeline_start/end`(ms 포함 → 초 단위), `timeline_subtitle`·`contents_text.subtitle`(1개 복제 → 여러 소제목), `timestamp_script_correction`·`full_script_correction`(사람 저장본 → LLM 교정본; 의미 결정 필요), 최상위 추가 키 `schema_version`·`analysis_kind`(목표에 없음), 파일 BOM(방울 없음 → 목표 있음, `analysis_exports.py:59`) |
| 없음 | `tag_all_text`, `tag_text`, `summary_all_text`, `summary`, `timeline_summary`; `ko2en_summary`·`ko2en_timestamp_script`·`ko2en_full_script`는 사용자 결정(영어 번역 불필요)으로 키만 `""`로 둔다 |

방울자막은 지금 요약·키워드가 km101에 섞이는 것을 **명시적으로 거부**한다: `analysis_compat.validate_result:35-37`(`summary`·`keywords` 키가 있으면 RESULT_INVALID), `ChapterOnlyProjection`(`extra='forbid'`, `analysis_schema.py:62-65, 358-363`), 테스트 `test_analysis_chapters_only.py:76-78`, `test_analysis_projection.py:40,51,84-89`, `test_analysis.py:299-300`. 이식은 이 계약과 테스트를 바꾸는 작업이다(목록은 BANGUL 문서 8절).

## 6. 필드별 이식 설계표 (사용자 결정 전 초안)

"채우는 방법"은 사용자 요구(reference 코드를 이용해 추가)를 전제로 한다. ★는 사용자 결정이 필요한 항목이다(결정 목록은 PORT_GAP 문서 6절).

| 필드 | 방울 현재 | 채우는 방법 | 검증 |
|---|---|---|---|
| `timeline_title` | Qwen 제목(`analysis_generation`) | ★ ANCHOR_LABEL `title`로 교체하거나 현 제목 유지. 둘 다 "번역 없는 한국어" 규칙(`analysis_generation.korean`) 유지 | 1~80자, 한국어 |
| `timeline_subtitle`, `contents_text.subtitle` | `[title]` | ANCHOR_LABEL `subtitle` 리스트(2~4개; km101 수준 4~12개를 원하면 프롬프트 수치 조정) | list[str], 각 ≤22자 권장(Java 165자 결합 한도) |
| `timeline_summary` | 없음 | ANCHOR_LABEL `summary`(150자 요청) **또는** 방울 요약 체크포인트의 `chapter_notes`(`summary_generation.py:376`)를 결과에 노출 ★ | 50~100자 수준 |
| `summary` / `summary_all_text` | `summary_runs.result.summary` (3~10문장) | 기존 방울 전체 요약을 그대로 투영(Summarizer direct 모드는 Qwen 문맥 초과, PORT_GAP 3절) ★ 또는 Summarizer cascade 모드를 Qwen으로 실행 | 200~500자 |
| `tag_all_text` / `tag_text` | 없음 | `SUMMARY_SYSTEM`의 `tags`(콤마 문자열)를 **`_to_str_list`(`segment_planner.py:1171-1176`)로 분리해 list로** 저장. 방울 요약 최종 호출의 JSON 스키마에 `tags` 배열을 추가하는 방식이 Qwen(JSON 스키마 강제)에 맞음 ★ | 5~10개, Java 정제 규칙 고려(한글·영문·`-`만 남음) |
| `ko2en_summary`, `ko2en_timestamp_script`, `ko2en_full_script` | 없음 | **사용자 결정(2026-11-01): 영어 번역 기능 불필요.** 키는 형식 일치를 위해 두고 값은 항상 `""`(Java `String` 필드라 허용). LABEL·SUMMARY의 ko2en 출력 필드는 이식하지 않음 | 세 키 존재·값 "" |
| `timestamp_script_correction`, `full_script_correction` | 사용자 저장본 또는 "" | ★ (a) 현 의미 유지, (b) reference CORRECTION 이식 — Qwen 8192에선 SRT 전체 1회 불가, 블록 묶음 분할 필요, rs101처럼 블록 유실 위험 | 블록 수·타임스탬프 동일 검사 추가 권장 |
| `timeline_start/end` | `HH:MM:SS,mmm` | `_sec_to_srt_ts`(round → `HH:MM:SS`)로 교체 ★(끝=다음 시작−1초 규칙 적용 여부) | Java `getTimeToSeconds` 통과 |
| 최상위 `schema_version`, `analysis_kind` | 있음 | ★ 제거(목표 형식 일치) 또는 유지(Java는 무시) | |
| `error_message` | "" | 유지 | 문자열 필수 |
| 파일 저장 | `.km101.json` BOM 없음 indent 2 | 목표 파일처럼 utf-8-sig, indent 4 로 맞출지 ★ | |
| `input_key` | job_id | 유지(Java 미사용) | |

## 7. 재현용 목표 JSON 골격 (km101/rs101 변종)

```json
{
  "tag_all_text": ["태그1", "태그2"],
  "summary_all_text": "전체 요약 문단",
  "error_message": "",
  "local": [{
    "contents_text": [{"main_title": "구간 제목", "subtitle": ["소제목1", "소제목2"]}],
    "timeline_text": [{
      "timeline_start": "00:00:12", "timeline_end": "00:02:09",
      "timeline_title": "구간 제목", "timeline_subtitle": ["소제목1", "소제목2"],
      "timeline_summary": "구간 요약"
    }],
    "input_key": "1", "input_name": "km101",
    "tag_text": ["태그1", "태그2"],
    "timestamp_script": "1\n00:00:12,180 --> 00:00:15,180\n…",
    "timestamp_script_correction": "…",
    "full_script": "…", "full_script_correction": "…",
    "summary": "전체 요약 문단",
    "ko2en_timestamp_script": "", "ko2en_full_script": "", "ko2en_summary": ""
  }]
}
```

키 순서는 km101.json 그대로다(Java는 순서를 보지 않는다). `ko2en_*` 세 키는 사용자 결정(2026-11-01, 영어 번역 불필요)으로 항상 빈 문자열이다.
