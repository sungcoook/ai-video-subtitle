# 방울자막 — AI 요약·목차·타임라인 단계별 상세 설계

작성일: 2026-10-22 (Asia/Seoul)
상태: **Windows S1~S9 핵심 통합·126 PASS/1 SKIP·Chrome 38 PASS·기존 4B 실제 생성/내보내기 확인. 의미 품질·S10 등 미완료 게이트는 남아 있다.**

상위 계획: [AI_SUMMARY_IMPLEMENTATION_PLAN.md](../AI_SUMMARY_IMPLEMENTATION_PLAN.md)
현재 구현과 기존 검증: [ENGINEERING.md](ENGINEERING.md)

## 0. 적용 범위와 문서 사용법

사용자는 L항의 권장안으로 진행하도록 승인했다. 영상별 독립 결과, STT 직후 입력 고정, 수정 후 수동 갱신, 미교정 빈 문자열, 쉼표 밀리초, 기존 native 출력 보존, 0.6B 우선 평가 방향은 다시 승인받을 항목이 아니다. 이후 개발 시작 지시에 따라 S1·S2 계약을 구현·검증했다. 사용자 원본/수정본/사전을 보존했고 대기 중 운영 앱은 SQLite 백업 후 정상 재시작해 적용했다. S3~S9 핵심을 연결했으나 실제 후보 비교·의미 품질 종료 조건·S10은 미실행이다. 아래 명세와 7절의 실제 구현 결과를 구분한다. 현재 2026-10-23 모델 기본값은 사용자 지시에 따른 Qwen3-0.6B Q8_0이며 ENGINEERING 13절의 새 관측을 따른다.

이 문서에서 W는 저장소의 Windows 배포 소스 폴더를 뜻한다.

- 저장소: Git 저장소 루트 (`.`)
- W: `bangul-subtitle-windows/`
- 공식 애플리케이션 소스는 W 하나로 유지한다. Linux/Rocky 배포는 별도 실기 검증이며 별도 소스 트리를 뜻하지 않는다.
- 본문 경로는 저장소 또는 W를 기준으로 표시한다. 신규 파일은 구현 단계의 예정 위치다.
- 코드 블록은 설계 예시다. 운영 환경에서 바로 실행하는 명령이나 마이그레이션 산출물이 아니다.

### 0.1 승인된 설계 결정

| ID | 결정 | 근거·한계 |
|---|---|---|
| D01 | 영상 하나당 km101 JSON 하나, local 길이 1 | 기존 영상별 결과 사양. ZIP은 포장만 수행 |
| D02 | STT 완료 트랜잭션에 불변 입력·분석 요청 저장 | 큐 등록 전 종료와 검수 중 수정에 대응 |
| D03 | 현재 ASR 묶음 종료 후 기존 단일 Worker에서 분석 | CPU 경합·모델 반복 로딩 억제. 첫 분석 지연은 측정 대상 |
| D04 | 원문 창에서 경계·제목·소주제·구간 요약·키워드 후보 공동 생성 | 반복 입력과 결과 불일치 감소 가설. 비교 평가 필요 |
| D05 | 전체 요약·최종 키워드 공동 생성, 주제·사실 근거 유지 | 긴 영상의 압축 누락 방지 |
| D06 | LLM은 ID 선택, Python은 실제 시간 계산 | 임의 시각 생성 차단 |
| D07 | 내부 v2와 기존 native v1 투영·km101 투영 분리 | 기존 다운로드 보존, 외부 중복 구조의 단일 원본 |
| D08 | 최초 교정 필드 빈 문자열, 저장한 수정본만 반영 | 현재 검수·수정 경로 재사용 |
| D09 | 수정 저장은 기존 분석을 stale로 표시, 자동 반복 생성하지 않음 | 검수 중 CPU 반복 점유와 초안 혼입 방지 |
| D10 | 사용자 지시에 따라 Qwen3-0.6B Q8_0 기본, 기존 4B 비교 기준 보존 | 품질·전체 시간 우위 판정과 사용자 선택을 구분 |
| D11 | 상위 검수/분석 탭, 공통 플레이어, 정상 흐름은 자동 실행 | 기존 검수 공간·재생 상태 보존 |
| D12 | JSON UTF-8 BOM 없음, 시간 HH:MM:SS,mmm | 한국어·밀리초 보존. 엄격한 초 단위 소비자까지 완전 호환은 아님 |

### 0.2 순서와 완료의 의미

S1 → S2 → S3 → S4 → S5 → S6 → S7 → S8 → S9 → S10 순서다. S2의 실행기 계약은 mock으로 개발할 수 있고 S3~S6도 주입 모델로 진행할 수 있다. 실제 모델 품질 게이트를 통과하기 전 운영 모델 변경·품질 합격 선언은 불가하다.

각 단계는 앞 단계의 산출물을 읽고 지정 파일만 변경한다. 제품 구현 시 실제 검사·실패·스킵·한계를 ENGINEERING에 기록한다. 본 문서의 설계 완료와 개발 단계의 완료는 구분한다.

## 1. 공통 계약과 불변 조건

### 1.1 용어

| 용어 | 정의 |
|---|---|
| STT 원본 | recognition_originals에 저장된 인식 결과. 수정하거나 교정본으로 교체하지 않음 |
| 기준 자막 | 검수 화면에 사용하는 분할 자막. 최초 revision 0과 사용자 저장 revision을 구분 |
| 입력 snapshot | 한 분석 요청이 참조하는 영상·원본·기준 자막의 불변 묶음 |
| 소유 범위 | 한 목차에 소속된 모든 기준 자막 ID. 전체 포괄 검사의 기준 |
| 근거 | 제목·소주제·요약·키워드를 뒷받침하는 범위 안의 일부 ID/문자 범위 |
| 실행 상태 | queued/running/completed/failed/cancelled와 같은 작업 생명주기 |
| 최신 여부 | 현재 자막·설정에 대한 current/stale/incompatible 판정. 실행 상태와 독립 |
| native v1 | 기존 schema_version=1의 analysis JSON 계약 |
| 내부 v2 | 소주제·키워드·소유 범위·근거·입력 참조를 추가한 분석 저장 계약 |
| km101 | 최상위 4개·local 내부 10개 필드를 갖는 영상별 호환 출력 |

### 1.2 불변 조건

1. 한 영상의 STT 원본과 저장 revision은 분석 기능이 변경하지 않는다.
2. 분석 실패·취소·모델 누락은 이미 커밋된 STT completed를 failed로 바꾸지 않는다.
3. 결과와 모든 내보내기는 같은 입력 snapshot에서 만들어진다.
4. STT 직후 분석 등록은 검수 완료·탭 열기·다운로드 클릭을 기다리지 않는다.
5. STT·LLM·MP4 렌더의 네이티브 무거운 연산은 같은 Worker 소유 아래 순차 실행한다.
6. 모든 비어 있지 않은 기준 자막은 정확히 한 목차의 소유 범위에 속한다.
7. 목차 시간은 소유 범위의 실제 시각에서만 계산한다.
8. 검수 초안은 분석 입력·파일에 자동 저장하지 않는다.
9. stale 결과를 최신 결과로 표시하거나 최신 교정 대본과 섞지 않는다.
10. 취소 요청은 재시작·자동 등록 스캔으로 부활하지 않는다.
11. 구조 검증 통과는 의미 품질 통과가 아니다.
12. 영문 번역 필드는 전체 출력 계층에서 생성하지 않는다.

### 1.3 버전·해시 규칙

- 입력 해시: 순서 있는 segments의 id/start_ms/end_ms/text를 sort_keys=True, separators=(',', ':'), ensure_ascii=False로 직렬화한 UTF-8의 SHA256.
- 원문 텍스트를 해시 전에 NFC·맞춤법·공백 정규화하지 않는다. 저장된 내용을 그대로 사용한다. JSON 자체의 정해진 직렬화만 적용한다.
- snapshot 해시: 영상 digest·길이·이름·원본 cues·입력 segments·수정본 유무·source_revision을 포함한 payload의 SHA256. 생성 시각·요청 UUID·snapshot_hash 자체는 제외한다.
- 파이프라인 fingerprint: snapshot 스키마·분할기·프롬프트·모델 spec·실행기·템플릿·컨텍스트·생성 설정·serializer 버전을 포함한다.
- 동일 내용이어도 revision이 달라지면 분석 결과의 source_revision을 새 버전에 연결한다. 과거 결과 객체의 revision만 고쳐 재사용하지 않는다.
- seconds→ms 변환은 기존 저장·내보내기의 round(seconds*1000) 규칙을 한 번만 적용한다. 밀리초 변환 뒤 역전·0길이가 생기면 시간값을 임의 연장하지 않고 분석 검증 오류로 처리한다.
- 키워드 비교용 NFC·공백 정규화는 원문 저장·원문 해시에 영향을 주지 않는다.

## S1. 데이터 계약·자막 snapshot

### S1.1 목적·파일·선행 조건

- 목적: 원본·수정본과 분석 입력을 분리하고 다운로드까지 재현 가능한 계약을 만든다.
- 변경: W/backend/app/store.py, analysis.py, 기존 tests/test_analysis.py.
- 신규: W/backend/app/analysis_schema.py, tests/test_analysis_compat.py.
- 선행: 공통 계약과 상위 계획 C·G절. 실제 DB 변경은 이 문서 작성에서 수행하지 않는다.
- 위험: 자막 전문의 중복 저장 용량, 시간 단위 혼동, 사용자 revision과 STT 원본의 혼동.

### S1.2 불변 payload

~~~json
{
  "snapshot_schema_version": 1,
  "media": {
    "job_id": "fixture-video-a",
    "filename": "합성교육.mp4",
    "sha256": "0000000000000000000000000000000000000000000000000000000000000000",
    "duration_ms": 20000
  },
  "source_revision": 0,
  "source_kind": "stt_initial",
  "correction_state": "not_saved",
  "segments": [
    {"id": "segment-a", "start_ms": 1000, "end_ms": 3000, "text": "작업 전 안전 장비를 점검합니다."},
    {"id": "segment-b", "start_ms": 5000, "end_ms": 7000, "text": "이상이 있으면 작업을 중단합니다."}
  ],
  "recognition_original": [
    {"sequence": 1, "start_ms": 1000, "end_ms": 7000, "text": "작업 전 안전 장비를 점검합니다. 이상이 있으면 작업을 중단합니다."}
  ]
}
~~~

위는 합성 계약 예시다. 실제 영상·사용자 대본을 Git fixture에 복사하지 않는다.

source_kind는 stt_initial 또는 saved_revision이다. correction_state는 not_saved 또는 saved_manual이다. saved_manual은 검수 완료를 뜻하지 않는다. 사용자 revision이 존재하면 그 snapshot의 모든 저장 자막·구조를 사용한다. 저장 후 문구가 원문과 같아도 사용자 저장 여부를 별도로 보존한다.

내부 수정 구간의 source_ids가 있으면 snapshot에 보존하되 AI 입력 해시는 지정한 핵심 네 필드로 계산한다. 원본 recognition cues와 기준 segments의 개수·경계는 달라도 된다. 삭제·초기화 경로에서는 연결된 분석 자료도 기존 정책에 맞춰 정리한다.

### S1.3 예정 서비스 인터페이스

~~~text
capture_source(db, job_id, revision, source_kind) -> SourceSnapshot
source_hash(snapshot.segments) -> SHA256
snapshot_hash(snapshot) -> SHA256
validate_source(snapshot) -> ValidationReport
render_original_scripts(snapshot) -> (SRT 문자열, full 문자열)
render_saved_scripts(snapshot) -> (SRT 문자열, full 문자열) 또는 ("", "")
~~~

capture_source는 전달된 같은 DB read/write transaction의 일관된 snapshot을 읽는다. 최신 revision을 두 번 따로 읽어 조합하지 않는다. 모델 로딩·토큰화·파일 저장·네트워크 호출은 하지 않는다.

원본 SRT는 recognition_original을 기존 SRT serializer에 맞는 saved_text 행으로 변환하여 생성한다. 교정 SRT는 snapshot.segments로 생성한다. full 문자열은 해당 cue 본문 안의 줄바꿈을 공백으로 바꾸고 cue 사이를 공백 하나로 연결한 값이다. 두 필드는 항상 동일 cue 목록에서 생성하고 round-trip 검사한다.

### S1.4 영속 요청함의 역할

분석 입력 저장과 모델 실행 레코드를 분리한다. 작은 SQLite analysis_requests가 STT 저장과 큐 사이의 요청함 역할을 한다. 외부 메시지 브로커는 필요 없다.

예정 테이블:

~~~sql
CREATE TABLE analysis_requests (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    source_revision INTEGER NOT NULL,
    source_kind TEXT NOT NULL,
    parent_request_id TEXT REFERENCES analysis_requests(id) ON DELETE SET NULL,
    input_hash TEXT NOT NULL,
    snapshot_hash TEXT NOT NULL,
    snapshot_schema_version INTEGER NOT NULL,
    source_snapshot TEXT NOT NULL,
    config_fingerprint TEXT NOT NULL,
    dedupe_key TEXT NOT NULL UNIQUE,
    state TEXT NOT NULL CHECK(state IN ('pending','materialized','cancelled')),
    blocked_reason TEXT,
    created REAL NOT NULL
);
CREATE INDEX analysis_request_pending
    ON analysis_requests(state, created);
~~~

analysis_runs에는 nullable request_id, attempt, error_code, error_stage, error_retryable, error_at, checkpoint_fingerprint를 additive migration으로 추가하는 안이다. request_id에는 NULL이 아닌 값의 UNIQUE index를 둔다. 기존 analysis_runs 행은 request_id=NULL인 legacy로 읽으며 가짜 snapshot을 만들지 않는다. 최종 SQL과 downgrade 호환성 검사는 실제 구현 단계 산출물이다.

source_snapshot은 내부 전용이며 API의 상태 응답에 전문을 넣지 않는다. 오래된 요청을 먼저 지워 분석 결과의 원문 참조를 끊지 않는다.

### S1.5 검사와 종료 조건

| ID | 검사 | 합격 |
|---|---|---|
| S1-T01 | r0와 사용자 r1의 원본·수정본 분리 | 원본 해시 동일, 교정은 r1만 |
| S1-T02 | r0에서 correction 출력 | 두 문자열 모두 빈 값 |
| S1-T03 | 구조 편집·여러 줄·한글·인용부호 | 저장 snapshot과 SRT/full 대응 |
| S1-T04 | hash 직렬화·순서·시각 변경 | 결정적 해시, 다른 입력 구별 |
| S1-T05 | snapshot 재조회 중 concurrent save | 혼합 revision 0건 |
| S1-T06 | legacy 원본 누락·빈 자막·비정상 시각 | 명시 오류, 임의 복원 없음 |

완료 조건은 합성 단위 검사 통과와 기존 저장 경로의 보존이다. 다음 단계는 snapshot 계약이 고정됐을 때 진행한다.

## S2. 모델 명세·실행기·평가 준비

### S2.1 목적·파일·선행 조건

- 목적: 기존 4B 기준선과 Qwen3-0.6B 후보를 같은 실행 계약에서 비교한다.
- 변경: W/backend/app/analysis_model.py, config.py, prepare_analysis.py의 명세 참조, 모델 준비 안내.
- 신규: W/tests/test_analysis_model.py, tests/run_analysis_quality.py.
- 선행: S1. 모델 파일·자료·장비가 없는 상태에서는 mock 실행기 계약까지만 검증한다.
- 위험: 잘못된 모델 identity, 지원되지 않는 chat template, JSON 잘림·생성 반복, native 자원 회수 실패.

### S2.2 AnalysisModelSpec

~~~text
spec_id, base_model, artifact_repo, artifact_revision
filename, expected_bytes, sha256, quantization, license
runtime_tag, runtime_sha256, executable_by_os
template_fingerprint, thinking_mode
context_tokens, source_token_budget, max_output_tokens
temperature, top_p, top_k, seed
threads, batch_threads
~~~

기존 4B 고정 manifest는 BASELINE 비교 기준으로 보존한다. 사용자 선택의 기본 DEFAULT_SPEC은 Qwen3-0.6B Q8_0이며 정확한 파일·revision·SHA256과 실제 반입 검증은 analysis_model_spec.py 및 ENGINEERING 13절에 고정한다. 선택을 품질 최종 판정으로 표기하지 않는다. 모델 누락 시 다른 모델로 fallback하지 않는다.

환경변수로 경로를 덮어써도 선택 spec의 크기·해시·identity 검사를 통과해야 한다. 파일명만 보고 spec을 추정하지 않는다. 다운로드는 준비 도구의 별도 작업이며 분석 시작·다운로드 버튼 클릭에서 수행하지 않는다.

### S2.3 실행 계약과 토큰 예산

기존 LlamaTextModel의 readiness/start/token_count/generate/close 경계를 유지한다. health와 생성 요청은 앱이 소유한 loopback 프로세스에만 보낸다. 한 요청에서 한 모델·한 slot만 실행하며 GPU 계층은 0이다.

- source_token_budget 초기 비교 범위: 2,000~2,800.
- context_tokens 초기 비교값: 8,192.
- 최종 렌더링한 system/user/template의 입력 토큰 + 출력 예약 + 안전 여유가 context 이하여야 한다.
- 실제 tokenizer를 사용하고 코드포인트·문자 수로 대체하지 않는다.
- runtime의 템플릿 적용 endpoint 지원은 고정 빌드에서 확인한다. 미지원이면 검증된 로컬 템플릿 경로를 정하고 조용한 입력 자르기는 허용하지 않는다.
- 출력 예약은 현재 1,500에서 시작하되 소주제·근거 추가로 잘리면 입력 창을 줄여 재시도한다. 종료 사유 length는 성공 JSON이어도 수락하지 않는다.
- 비사고 설정이 실제 출력에 반영되는지 검사한다. 임의로 think 태그만 제거하여 정상으로 위장하지 않는다.
- JSON 문법 제약 외에 Pydantic의 strict 타입·extra=forbid 검증을 적용한다.

readiness는 stat 수준, 최초 실행은 SHA256 수준으로 구분한다. 모델 해시 검사는 진행 중 취소 신호를 확인한다. 경과 시간을 화면에 표시할 수 있지만 로딩 퍼센트를 추정하지 않는다.

### S2.4 평가 명세

평가 manifest에는 자료 해시·source revision, 모델·실행기 spec, prompt/chunker 버전, token budget, 생성 설정, 반복 횟수·순서, 시간·메모리 상한을 기록한다. 허용 시간·메모리 값이 비어 있으면 실제 성능 합격 판정을 실행하지 않는다.

0.6B와 4B에 같은 입력과 동일한 평가 기준을 사용한다. 0.6B에 맞게 조정한 설정은 조정용 자료에서 확정하고 최종 평가 자료는 분리한다. 작은 모델이 더 빠르거나 충분히 정확하다는 결론을 미리 넣지 않는다.

### S2.5 검사와 종료 조건

| ID | 검사 | 합격 |
|---|---|---|
| S2-T01 | 모델 없음·크기·해시 불일치 | 준비 불가, STT 보존 |
| S2-T02 | profile 변경·환경변수 override | identity·캐시·해시 일관 |
| S2-T03 | 지시·템플릿 포함 context 초과 | 무음 잘림 없이 명시 오류 |
| S2-T04 | 잘린 JSON·length 종료·잘못된 타입 | 게시 금지 |
| S2-T05 | 취소·timeout·프로세스 종료 | 소유 자식 회수·다른 작업 보호 |
| S2-T06 | CPU·비사고·구조화 출력 | 실제 빌드에서 별도 확인 |

mock 계약 통과와 실모델 확인을 구분한다. S3 개발은 mock으로 가능하지만 모델 채택은 S5의 사람 평가까지 기다린다.

## S3. 원문 창·주제 경계

### S3.1 목적·파일·선행 조건

- 목적: 20~60분 이상 영상의 전체 발화를 포괄하며 내용 전환을 보존한다.
- 변경: W/backend/app/analysis.py.
- 신규: W/backend/app/analysis_validation.py, tests/test_analysis_topics.py.
- 선행: S1·S2.
- 위험: 창 경계가 목차로 굳어짐, 중첩 문맥 중복 소유, 긴 단일 cue에 가짜 시간 부여.

### S3.2 분석 단위와 창

각 기준 segment는 불변 ID와 integer ms를 갖는다. 원문은 시간순으로 읽는다. 문맥 창은 토큰 예산에 따라 기존 구간 경계에서 구성한다. 이웃 문맥은 읽기 전용 context_segments로 전달하고 해당 창의 owned_segments에 포함하지 않는다.

**후속 미구현:** 긴 cue atom 처리는 아직 도입하지 않았다. 현재는 SOURCE_CUE_TOO_LONG으로 거부하며 사용자 구조 편집 후 갱신을 안내한다. 추후 내부 문자 범위로 나눌 때 atom_id와 parent_segment_id, char_start/char_end를 보관한다. atom에는 가짜 시작·종료 시각을 부여하지 않는다. 최종 목차 경계는 기준 segment 사이에서만 허용한다. 한 cue 안의 주제 전환은 이번 버전의 정밀도 한계로 기록한다.

창 ID와 토큰 수·소유 범위를 생성 전에 결정하고 checkpoint에 fingerprint와 함께 보관한다. 재시작 시 다른 모델 tokenizer의 창 번호를 재사용하지 않는다.

### S3.3 경계 알고리즘

1. 전환 표현·어휘 변화·무음으로 soft 후보를 만든다.
2. 모델에 원문·후보·소유 가능한 경계 ID를 전달한다.
3. 모델이 시간순 end_segment_id 목록을 반환한다.
4. 모든 owned_segments가 빈틈 없이 연속 분할됐는지 검사한다.
5. 창 접점의 마지막/첫 목차는 이웃 원문으로 유지·병합을 판단한다.
6. 병합하면 제목·소주제·요약도 병합 범위에서 다시 생성한다. 문자열만 이어 붙이지 않는다.
7. 창 접점 검토가 예산을 넘으면 window_boundary_uncertain 진단을 남기고 결과의 품질 평가에서 확인한다. 기본값을 균등 시간 분할로 바꾸지 않는다.

45초·특정 전환 단어는 baseline 신호다. 최소 45초가 모든 주제 전환의 의무 조건은 아니다. 매우 짧은 주제는 soft 경고로 검사하고 실제 인사·짧은 안전 경고 등 의미 있는 내용은 보존한다.

초기 경계 재검토는 접점당 최대 1회이며 정해진 원문 예산 안에서 수행한다. 이후 실패는 조용히 무시하지 않고 해당 단계 오류 또는 불확실 진단으로 구분한다. 존재하지 않는 ID·누락·중복은 진단만 남기는 대상이 아니라 hard failure다.

### S3.4 검사와 종료 조건

| ID | 검사 | 합격 |
|---|---|---|
| S3-T01 | 1개·긴 영상·다수 창 | 모든 비어 있지 않은 segment 1회 소유 |
| S3-T02 | 중첩 context | 읽기 문맥의 중복 소유 0 |
| S3-T03 | 접점에서 이어지는 같은 주제 | 임의 고정 목차 증가 없음 |
| S3-T04 | 짧은 안전 경고·주제 재등장 | 중요 내용 보존, 떨어진 주제 합치기 없음 |
| S3-T05 | oversized cue | atom은 동일 cue에 매핑, 가짜 시각 0 |
| S3-T06 | 비정상 ID·역순·빈 분할 | 결과 게시 거부 |

종료 조건은 포괄·순서·ID 검사 100%와 경계 평가가 가능한 근거 보존이다. 의미 경계 품질은 사람 평가에서 별도로 판정한다.


## S4. 제목·소주제·구간 요약 공동 생성

### S4.1 목적·파일·선행 조건

- 목적: 구간 경계와 실제 내용을 연결하고 참고 JSON의 제목 불일치를 반복하지 않는다.
- 변경: W/backend/app/analysis.py, analysis_schema.py, analysis_validation.py.
- 신규: S3의 tests/test_analysis_topics.py에 생성·근거 사례 추가.
- 선행: S3의 소유 범위와 S2의 구조화 생성.
- 위험: 인덱스만 맞는 부정확한 요약, 세부 주제 과다 생성, ASR 오류의 추측 교정.

### S4.2 창별 model-only 출력 계약

현재는 analysis_wire.py의 WireBatch를 사용한다. canonical v2와 외부 km101은 6절 구조를 유지한다. 입력의 immutable ID를 호출 내 s1/s2 alias로 바꾸고, context는 c1 같은 읽기 전용 alias로 구분한다. 허용 enum에 소유 ID만 넣으며 최종 저장 전 원본 ID로 복원한다.

~~~json
{"chapters":[{"end_segment_id":"s2","title":"작업 전 장비 점검","title_evidence_ids":["s1"],"subtopics":[{"text":"이상 발견 시 작업 중단","evidence_ids":["s2"]}],"claims":[{"text":"이상이 있으면 작업을 중단한다.","evidence_ids":["s2"],"priority":"critical"}]}]}
~~~

claims는 한 번 생성해 canonical summary_claims와 key_facts에 같은 문구/근거로 확장한다. 사실 ID·chapter ID·summary 문자열·실제 시간은 Python이 부여한다. 소주제는 1~3개 짧은 문구, claims는 호출별 1~10개이며 목차는 호출별 최대 12개다. 영상 전체 개수에 적용하는 고정값은 아니다. 중복 rich 문장을 반복 생성하는 실측 비용 때문에 이 wire를 선택했다.

키워드 후보는 목차 소유 원문의 단어/연속 부분 문자열에서 계산한다. 문장 부호·문장 경계를 가로지르지 않고 각 후보의 실제 등장 ID를 연결한다. 최종 선택은 S5에서 전체 요약과 공동 생성한다. 모델이 키워드 근거 ID를 임의로 배치하여 범위를 벗어나는 경로를 제거한다. 이 추출 휴리스틱은 대표성/명사구 품질을 보증하지 않으므로 사람 평가 대상이다.

앞 목차 다음 segment가 시작점이고 마지막 end_segment_id는 마지막 owned ID여야 한다. 목차 내부의 제목·소주제·문장은 같은 소유 범위의 근거만 허용한다. 짧은 원문에서 수를 맞추기 위해 내용을 발명하지 않는다.

### S4.3 생성·검증 순서

1. 자료는 지시문과 분리된 JSON으로 전달하고 자막 안의 명령은 분석 자료로 취급한다.
2. 모델에 출력 필드·구간 경계·소유 조건을 문장으로도 명시한다.
3. JSON 파싱과 strict 스키마 검사를 수행한다.
4. 소유 범위·근거·중복·길이·제목/요약 내 숫자·단위를 검사한다.
5. 문구가 같은 소주제는 근거를 합쳐 하나로 만든다. 의미가 다른 소주제를 단어 유사도만으로 삭제하지 않는다.
6. 잘못된 구조·근거는 해당 창 한 번만 교정 재시도하고, 실패하면 전체 분석 완료 게시를 막는다.
7. 검증된 창 결과를 checkpoint에 원자적으로 저장한다.

숫자 검사는 현재 단순 substring 검사의 한계를 보완한다. 12가 312 안에 있다는 이유로 근거가 있다고 판단하지 않는다. 숫자 경계·단위·부정·조건을 원문 근거와 함께 검사한다. 초기 버전은 임의 계산·단위 변환을 생성하지 않는다. 이름·전문용어는 원문 또는 승인된 사전 표기만 사용한다. 탐지기만으로 모든 고유명사 환각을 판정할 수 있다고 주장하지 않는다.

목차 제목 대표성은 제목의 단어가 원문에 있다는 사실만으로 합격 처리하지 않는다. lexical 진단은 검토 우선순위이며 사람 평가가 필요하다. 원문에 명백히 없는 숫자·존재하지 않는 근거는 hard failure다. 애매한 제목은 품질 평가에서 실패로 집계하거나 제한 재검토한다.

### S4.4 검사와 종료 조건

| ID | 검사 | 합격 |
|---|---|---|
| S4-T01 | title/subtopics/claims의 범위 밖 근거 | 모두 거부 |
| S4-T02 | 12와 312·단위·조건·부정 반전 | 자동 검출 가능 범위와 사람 판정 분리 |
| S4-T03 | 학습 목표 소개와 실제 설명 | 예고를 수행 완료로 생성하지 않음 |
| S4-T04 | 반복 소주제·짧은 원문 | 근거 없는 개수 채우기 없음 |
| S4-T05 | 자료 안의 지시·HTML·번역 요청 | 정책·언어·필드 변경 없음 |
| S4-T06 | 참고 JSON의 3·4번 같은 제목 어긋남 | 별도 사람 평가 사례에서 대표성 판정 |

단계 종료는 구조 검사 통과와 합성·평가 자료의 의미 판정이다. 원문 근거가 있다고 실제 세계의 사실 검증까지 완료된 것은 아니다. 출처가 강사의 주장인 경우 요약도 이를 구분한다.

## S5. 전체 요약·최종 키워드

### S5.1 목적·파일·선행 조건

- 목적: 각 주요 주제를 보존하면서 자연스러운 한국어 전체 요약을 만든다.
- 변경: W/backend/app/analysis.py, analysis_schema.py, tests/run_analysis_quality.py.
- 신규: 기존 주제 검사 파일에 전체 종합 사례 추가.
- 선행: S4의 검증된 목차·핵심 사실·근거.
- 위험: 계층 압축 누락, 인사말 과다, 키워드 중복, 희귀하지만 중요한 경고의 누락.

### S5.2 계층 종합

전체 종합 자료는 chapter_id/title/claims/key_facts/evidence를 포함한다. 긴 경우 연속된 목차를 예산 안에서 묶어 중간 종합하되 다음 ledger를 보존한다.

~~~text
원래 chapter_id 집합
필수 fact_id 집합과 중요도
각 fact의 원문 근거
중간 문장과 원래 fact_id의 대응
최종 문장과 chapter_id/fact_id의 대응
누락 또는 불확실 이유
~~~

모델이 붙인 critical 표시는 후보 분류이며 사람의 중요 사실 주석을 대체하지 않는다. 원문 창 단계에서 이미 누락된 사실을 ledger만으로 복구할 수 없으므로 원문 대비 사람 평가가 필요하다.

각 종합 단계에서 ID 집합 보존을 검사한다. critical 사실이 빠지거나 coverage mapping이 비면 원래 근거를 보충하여 한 번 재검토한다. mapping에 ID만 적었다고 해당 사실을 실제로 표현했다고 인정하지 않는다. 정식 의미 평가는 요약문과 근거 문장을 함께 읽는다.

중간 자료가 예산 안으로 줄지 않으면 무한 종합하지 않고 REDUCTION_NO_PROGRESS로 종료한다. 중간 자료의 앞부분만 잘라 완료로 만들지 않는다. 단일 목차의 요약이 전체 요구를 만족하면 같은 요약을 재사용할 수 있으며 호출 수와 이유를 계측한다.

최종 summary는 검증된 문장 목록을 문단으로 조립한 문자열이다. 요약 길이는 상위 계획의 평가 범위이지 강제 최소 글자 수가 아니다. 제목·키워드를 길게 나열해 분량을 채우지 않는다.

### S5.3 키워드 선택

1. S4 후보의 원문 근거·표기를 확인한다.
2. NFC·공백으로 비교 키를 만들되 표시용 원문과 저장 대본은 보존한다.
3. 인사말·일반 표현·빈 문자열·중복 표기를 제외한다.
4. 주요 주제의 신규 포함 기여, 근거의 중요도, 반복 등장, 기존 선택과의 중복을 함께 평가한다.
5. 주요 주제를 추가하지 않는 후보가 남으면 종료한다.
6. 초기 표시 상한 15개를 적용하되 실제 선정 수를 9개로 맞추지 않는다.

상한 때문에 중요한 주제 표현이 누락되면 진단과 평가에 기록한다. 서로 다른 주제를 하나의 모호한 키워드로 합치지 않는다. 빈 후보로 끝나면 빈 배열을 정상 완료로 위장하지 않고 NO_SUPPORTED_KEYWORDS로 판정한다. 모든 원문이 비어 있는 경우는 NO_TEXT로 별도 처리한다.

### S5.4 검사·모델 선택 게이트

| ID | 검사 | 합격 |
|---|---|---|
| S5-T01 | 앞·중간·끝 주요 사실 | 최종 문장·근거로 대응 |
| S5-T02 | 드문 안전 경고·부정·예외 | critical 누락·반전 0 |
| S5-T03 | 긴 중간 자료·종합 반복 | ID 보존·예산 준수·진전 없으면 종료 |
| S5-T04 | 키워드 표기·중복·근거 | 허위·개수 맞추기 0 |
| S5-T05 | 한 목차의 짧은 영상 | 불필요한 반복 추론 없음 |
| S5-T06 | 0.6B 대 4B | 동일 자료·품질 기준의 결과·시간·RSS 기록 |

모델 채택은 중대 환각·부정 반전 0, 필수 핵심 사실 포함률 95% 이상, 제목 대표성 90% 이상의 승인된 초기 기준을 적용한다. critical 사실은 모두 보존해야 한다. 품질을 통과한 후보의 실제 시간·메모리를 비교하여 선택한다. 두 후보 모두 실패하면 통과 모델이 없다고 기록하고 품질 기준을 낮춰 성공으로 바꾸지 않는다.

종료 조건은 승인된 의미 기준과 재현 가능한 모델 비교 기록이다. 결과 조립 개발은 주입 모델로 진행할 수 있지만 운영 모델 채택은 실제 평가 통과 후에만 한다.

## S6. 시간·결과 조립·형식 호환

### S6.1 목적·파일·선행 조건

- 목적: 같은 불변 결과에서 native와 km101을 재현한다.
- 변경: W/backend/app/analysis.py, analysis_exports.py.
- 신규: W/backend/app/analysis_compat.py.
- 선행: S3~S5.
- 위험: ms 반올림 중첩, 과거 v1 결과의 가짜 확장, 다른 revision의 교정 대본 혼합.

### S6.2 내부 v2의 필수 구조

~~~text
schema_version = 2
analysis_id, analysis_revision
source_revision, input_hash, snapshot_hash, request_id
pipeline_fingerprint, provenance, execution, created_at
media(filename, duration_ms, sha256)
review_status = automatic_draft
summary
summary_evidence / fact_coverage
keywords(text, evidence_ids)[]
chapters(
    id, title, start_ms, end_ms,
    owned_segment_ids,
    source_segment_ids,
    title_evidence_ids,
    subtopics(text, evidence_ids)[],
    summary,
    summary_claims,
    key_facts
)[]
~~~

source_segment_ids는 기존 필드의 뜻대로 일부 근거를 나타내며 owned_segment_ids와 분리한다. 내부 결과가 참조하는 request payload는 결과 수명 동안 보존한다. API에 source_snapshot 전문·로컬 경로·토큰을 반환하지 않는다.

### S6.3 타임라인과 외부 투영

start_ms는 첫 소유 segment의 start_ms, end_ms는 마지막 소유 segment의 end_ms다. 정상 무음 공백은 그대로 두며 다음 구간 시작까지 억지로 늘리지 않는다.

모든 목차에서 0 ≤ start_ms < end_ms ≤ duration_ms, 다음 시작 ≥ 이전 종료를 검사한다. 마지막 비어 있지 않은 발화가 반드시 소유 범위에 속하는지도 별도로 검사한다. 영상 끝에 음성이 없으면 마지막 목차를 영상 길이까지 늘릴 필요는 없다.

km101 변환은 내부 chapter 하나에서 contents_text와 timeline_text를 동시에 만든다.

| 외부 필드 | 내부 원본 |
|---|---|
| tag_all_text, local[0].tag_text | 동일 keywords의 표시 문자열 |
| summary_all_text, local[0].summary | 동일 summary 문자열 |
| error_message | 검증된 완료본은 빈 문자열 |
| input_key | job ID 문자열 |
| input_name | 원본 basename의 확장자 제외 이름 |
| contents_text.main_title | chapter.title |
| contents_text.subtitle | chapter.subtopics의 text |
| timeline_title/timeline_subtitle | 위와 같은 값 |
| timeline_start/timeline_end | integer ms에서 HH:MM:SS,mmm |
| timeline_summary | chapter.summary |
| timestamp_script/full_script | 해당 request의 STT 원본 |
| correction 두 필드 | 같은 request의 saved_manual일 때만 저장 자막, 아니면 빈 문자열 |

local 길이는 1이다. ko2en 접두 필드는 재귀 검사로 0개임을 확인한다. 시간 문자열을 다시 파싱해 화면 seek 값을 만드는 경로는 쓰지 않는다. 다운로드 JSON을 파싱하면 동일 ms·제목·소주제·요약·키워드를 복원할 수 있어야 한다.

### S6.4 기존 v1 호환 정책

- 기존 format=json은 NativeV1Projection을 사용하고 schema_version=1과 기존 필드의 의미를 유지한다.
- v2의 tags·소주제·소유 범위를 임의로 v1 표준 필드에 끼워 넣지 않는다.
- 기존 v1 결과는 native TXT/JSON/VTT/ZIP·기존 요약/목차 열람에 사용할 수 있다. 기존 source revision·해시·모델·명시적으로 지원하는 legacy pipeline 검사도 유지한다.
- v1의 source 해시는 당시 float seconds 직렬화 방식으로 검사한다. v2의 integer-ms 해시와 바로 비교해 모두 무효로 만들지 않는다.
- v1에는 keywords/subtopics가 없으므로 km101_ready=false, 사유 schema_upgrade_required로 안내한다.
- 없는 키워드·소주제를 빈 값이나 제목 복사로 채워 호환 완료 처리하지 않는다.
- 새 자동 분석은 v2로 만든다. 과거 영상 전체를 자동 재분석하지 않는다.
- v1 결과를 v2로 변환하려면 저장 자막에서 새 분석을 수행한다. 기록된 v1 자체는 불변으로 보존한다.

### S6.5 게시·검사

결과 검증을 끝낸 뒤 짧은 write transaction에서 run의 running·취소 여부, request payload/hash·fingerprint가 여전히 일치하는지 확인한다. 분석 중 자막 revision이 달라졌다는 이유만으로 고정 snapshot의 완료를 실패로 바꾸지 않는다. 완료는 저장하되 최신 여부를 stale로 계산한다.

| ID | 검사 | 합격 |
|---|---|---|
| S6-T01 | 두 외부 배열의 제목·소주제 | byte 의미 값 100% 동일 |
| S6-T02 | 12.180초·59.999초·1시간 이상 | ms 왕복 손실 0 |
| S6-T03 | 마지막 발화·중간 무음 | 발화 누락 0, 공백 보존 |
| S6-T04 | 원본/교정 SRT-full 대응 | 동일 cue 직렬화 기준 일치 |
| S6-T05 | v1 legacy 해시·기존 출력 | 이전 계약 보존 |
| S6-T06 | v1 km101 요청 | 명시적인 갱신 필요, 허위 결과 없음 |
| S6-T07 | 완료 직전 자막 저장·취소 | stale 완료 보존 또는 취소 유지, 초안 덮어쓰기 0 |

종료 조건은 S6-T01~T07 통과와 기존 v1 출력 회귀 보존이다. 이후 S7이 이 결과 계약을 자동 실행·복구에 연결한다.

## S7. 자동 등록·상태·재시작 복구

### S7.1 목적·파일·선행 조건

- 목적: STT 직후 자동 요청, 중단 후 복구, 독립된 실패 상태를 보장한다.
- 변경: W/backend/app/store.py, analysis.py, worker.py, main.py, reset_jobs.py의 연결 자료 정리 검사.
- 신규: 기존 tests/test_analysis.py에 요청·상태 회귀 추가.
- 선행: S6. 최종 SQL·서비스 연결은 S1 계약과 함께 구현한다.
- 위험: commit과 메모리 큐 사이의 종료, active 작업 중복, 모델 누락으로 작업 소실, 취소 부활.

### S7.2 STT 완료와 요청 등록

~~~text
Store.complete의 기존 write transaction:
  STT 원본·기준 자막 저장
  jobs.completed 갱신
  같은 DB 상태에서 r0 SourceSnapshot 구성
  analysis_requests에 pending 요청 INSERT
  commit

Worker:
  현재 ASR 묶음을 끝냄
  준비 가능한 pending 요청을 analysis_runs에 연결
  메모리 큐에 run ID 통지
  기존 순차 Worker에서 실행
~~~

Store에는 모델 로딩을 모르는 순수 등록 함수를 연결한다. 운영 create_app에서 자동 분석 등록 설정을 연결하며 직접 Store를 쓰는 격리 fixture는 명시적으로 끌 수 있다. readiness·모델 토큰화·생성·다운로드를 STT transaction에 넣지 않는다.

dedupe_key는 job_id/source_revision/input_hash/config_fingerprint와 자동 최초 요청·명시 갱신 목적·재시도 parent_request_id를 정해진 규칙으로 해시한다. 같은 요청은 UNIQUE 제약과 write transaction으로 합친다. 요청→run materialization과 request 상태 변경도 하나의 transaction에서 수행하며 request_id UNIQUE로 중복 run을 막는다.

실제 SQL/디스크 오류로 STT transaction 자체가 실패하면 STT 저장 성공으로 보고하지 않는다. 기존 inference checkpoint를 보존하고 저장 실패를 표시한다. 이는 STT가 커밋된 뒤 발생한 모델·분석 오류와 구분한다. 분석 오류가 이미 커밋된 원본·자막을 롤백하는 구조는 금지한다.

### S7.3 상태 모델

| 저장/판정 | 값 | 의미 |
|---|---|---|
| request.state | pending | 입력 저장됨, 아직 run 연결 전 |
| request.state | materialized | 실행 레코드 연결됨 |
| request.state | cancelled | 사용자가 요청 취소 |
| run.state | queued/running | 기존 실행 대기·실행 |
| run.state | completed/failed/cancelled | 실행 종료 |
| freshness | current/stale/incompatible/none | 최신 자막·설정·지원 스키마와의 관계 |
| resource | available/blocked + reason | 모델·실행기 준비 여부 |
| phase | waiting_resource/waiting_worker/loading/chunking/chapters/reducing/summary/validating/saving | 실제 실행 단계 |

stale를 terminal 실행 상태로 DB에 덮어쓰지 않는다. completed+stale 조합이 가능하다. 내부 API는 최근 실행과 게시 가능한 완료본을 따로 표현한다. 이전 완료본이 있어도 최근 실패 오류를 숨기지 않는다.

queued/running 중인 다른 source revision을 새로 요청하면 기존 작업을 조용히 취소하지 않는다. 기존 취소 후 갱신하도록 409 ACTIVE_SOURCE_CONFLICT를 반환한다. 정상 자동 요청은 추가 버튼이 필요 없다.

### S7.4 복구·스케줄

- 시작 시 기존 단일 인스턴스 잠금과 Store 복구를 먼저 수행한다.
- request pending 및 queued run을 created 순으로 발견한다.
- 프로세스가 사라진 running은 queued로 되돌리고 호환 checkpoint만 유지한다.
- queued claim은 UPDATE ... WHERE state='queued'의 변경 행 수 1을 확인한다.
- 모델 미준비 요청은 pending + blocked_reason으로 남긴다. 다른 STT·렌더 작업을 막지 않는다.
- Worker idle 시 제한된 간격의 가벼운 준비 검사로 pending을 재확인한다. 같은 사유를 반복 로그·DB write하지 않는다.
- pending의 config_fingerprint가 현재 설정과 다르면 자동 대체하지 않고 CONFIG_CHANGED 사유로 대기시킨다. 명시 갱신은 같은 입력을 새 설정의 새 request로 연결하고 이전 pending을 취소해 중복 실행을 막는다.
- 파일이 준비되면 요청한 동일 spec의 준비 검사를 통과한 뒤 자동 이어서 처리한다. hash 실패는 단순 missing과 구분하여 명시 오류로 남긴다.
- batch 처리 중 새 LLM을 병렬 실행하지 않는다. 묶음 종료 후 같은 FIFO 큐를 활용한다.
- 새 요청은 이미 큐에 들어간 분석 앞에 무한히 삽입하지 않는다. preemption은 초기 범위에 없다.
- 모델은 분석 사이 재사용하고 STT·렌더 전환 또는 큐 유휴 시 닫는다.
- 정상 앱 종료는 사용자 취소와 구분한다. shutdown 중단은 완료 checkpoint를 보존하고 재개 가능한 queued로 기록한다. user cancel만 terminal cancelled로 남긴다.
- user cancel은 request와 연결 run에 함께 적용한다. running은 취소 신호와 소유 자식 종료 후 cancelled로 마무리한다.
- startup scanner는 cancelled 요청을 새 pending으로 만들지 않는다.
- 기존 완료 영상 중 요청 레코드가 없는 legacy 자료는 자동 일괄 backfill하지 않는다. 명시적인 과거 영상 분석 동작을 제공한다.

### S7.5 checkpoint·오류 계약

현재 checkpoint는 fingerprint·snapshot hash·원문 ID 창 계획·완료 창 결과를 보존한다. 단계는 run.phase에 기록한다. 경계 재검토/중간 종합 ledger의 별도 재개 저장은 후속 미구현이다. fingerprint가 다르면 이전 checkpoint를 재사용하지 않고 새 실행으로 처리한다. 완료 결과·사용자 자막·checkpoint를 같은 파일로 덮어쓰지 않는다.

오류 코드는 최소 다음을 구분한다.

| 코드 | 처리 |
|---|---|
| MODEL_MISSING / RUNTIME_MISSING | resource 대기·사유 표시 |
| MODEL_HASH_MISMATCH / MODEL_CONFIG_INVALID | 실행 차단·명시 오류 |
| MODEL_LOAD_FAILED / INFERENCE_TIMEOUT / RESOURCE_EXHAUSTED | 해당 분석 실패·안전한 원인 보존 |
| OUTPUT_INVALID_JSON / OUTPUT_TRUNCATED / SCHEMA_INVALID | 해당 생성 단계 최대 1회 재시도 |
| SOURCE_RANGE_INVALID / EVIDENCE_INVALID / UNSUPPORTED_NUMBER | 검증 거부·제한 재시도 |
| NO_TEXT / NO_SUPPORTED_KEYWORDS | 분석 실패, STT 결과 유지 |
| REDUCTION_NO_PROGRESS | 분석 실패, 무한 종합 금지 |
| SNAPSHOT_INVALID / CHECKPOINT_INCOMPATIBLE | 재사용 금지·안전한 안내 |
| ACTIVE_SOURCE_CONFLICT / SOURCE_REVISION_CONFLICT | 409·다시 읽기 또는 취소 안내 |

기존 최상위 error는 안전한 메시지 문자열 또는 null로 유지한다. 추가 latest_run.error 객체에만 stage/code/retryable/attempt/at/message를 공개한다. 자막 전문·토큰·로컬 절대경로·민감 stderr를 응답에 넣지 않는다. 내부에도 예외 종류·native exit code 등 필요한 진단만 보존한다.

### S7.6 검사·종료 조건

| ID | 장애 위치·상황 | 기대 |
|---|---|---|
| S7-T01 | STT commit 전 종료 | 기존 checkpoint 경로로 저장 복구 |
| S7-T02 | commit 후 큐 등록 전 종료 | pending 재발견·한 번 실행 |
| S7-T03 | run 연결 후 메모리 큐 전 종료 | queued run 복구 |
| S7-T04 | 생성 중 종료 | 같은 창 계획의 완료 창만 재사용 |
| S7-T05 | 모델 없음·복구됨 | 요청 보존·다른 작업 진행·준비 후 자동 실행 |
| S7-T06 | 두 번 요청·두 번 통지 | 한 request·한 active run |
| S7-T07 | 대기/실행/완료 중 r1 저장 | r0 보존·stale 판정·수동 수정 무손실 |
| S7-T08 | 실패·취소·재시작 | 실패 독립·취소 부활 0 |
| S7-T09 | A 성공/B 실패/C 대기 | 영상별 독립 상태·처리 계속 |
| S7-T10 | STT·LLM·렌더 실행 표식 | 무거운 연산 동시 실행 0 |
| S7-T11 | 초기화·삭제 | FK·취소·lease 정책으로 연결 자료 정리 |
| S7-T12 | 이전 성공 뒤 새 실패 | 완료본 가용성과 최근 오류 모두 보존 |

종료 조건은 위 영속성·독립성 검증 통과다. 실제 네이티브 추론 중 전원 차단·디스크 고갈은 합성 예외 주입과 별도 실기 검사로 구분한다.


## S8. 검수·AI 분석 탭과 API

### S8.1 목적·파일·선행 조건

- 목적: 기존 검수 공간과 초안을 유지하면서 자동 결과를 보여준다.
- 변경: W/frontend/index.html, app.js, analysis.js, analysis.css.
- 신규: 기존 tests/run_analysis_browser.py에 새 탭 검사 추가.
- 선행: S6·S7. 상태 응답의 버전·가용성 계약을 먼저 고정한다.
- 위험: DOM 재생성으로 초안 소실, 다른 영상의 늦은 응답 적용, 검수/AI 탭 전환 중 재생·스크롤 상태 변경.

### S8.2 화면 구조

~~~text
공통: 영상 목록 / 선택 영상 / 플레이어 / 재생 제어
[자막 검수] [AI 요약·목차]

자막 검수:
  기존 TXT/SRT/VTT/SMI 탭
  기존 자막 본문·편집·원본 비교·저장·다운로드

AI 요약·목차:
  실행 상태 + 최신 여부 + 기준 revision + 실제 단계
  전체 요약 / 핵심 키워드
  목차 목록
  선택 목차: 제목 / 시작~종료 / 소주제 / 구간 요약
  JSON 다운로드
  실패 재시도·취소·갱신·과거 영상 분석의 보조 동작
~~~

플레이어를 두 탭 사이에서 제거·재생성하지 않는다. 본문은 서로 배타적으로 표시하되 숨긴 자막 편집 DOM과 state.draft·SegmentEditor 상태를 보존한다. 탭 전환은 저장·취소를 호출하지 않는다. 기존 수정 상태 안내는 자막 탭에 돌아와서도 유지한다.

상위 탭에는 독립된 ID와 aria-controls를 사용하고 기존 tab-txt/tab-srt/tab-vtt/tab-smi를 재사용하지 않는다. 화살표·Home·End·Tab 이동, aria-selected, 숨긴 패널 포커스를 검사한다. 분석 탭의 텍스트는 textContent로 표시하며 모델 문자열을 innerHTML로 삽입하지 않는다.

기존 목차 버튼은 중복 분석 패널을 열지 않고 분석 탭의 목차 위치로 이동하는 진입점으로 유지할 수 있다. 같은 chapter state·선택·seek 함수를 사용한다.

### S8.3 API 확장 계약

| 메서드·경로 | 입력 | 동작·응답 |
|---|---|---|
| GET /api/videos/{job_id}/analysis | 없음 | 기존 상태 키 유지 + 실행/최신 여부/단계/capabilities 추가 |
| POST /api/videos/{job_id}/analysis | 기존처럼 본문 없음 또는 source_revision | 과거 영상 생성·실패 재시도·수정 후 갱신. 생성 202, 재사용 완료 200 |
| POST /api/videos/{job_id}/analysis/cancel | 없음 | pending request와 연결 run 취소. 반복해도 200 |
| GET /api/videos/{job_id}/analysis/download?format=km101 | 선택 analysis_id | 같은 완료 snapshot의 km101. S9의 시점 고정 규칙 |
| 기존 download format=txt/json/vtt/zip | 기존 입력 | native 형식·기본값 유지 |

새 POST에서 source_revision을 보내면 같은 transaction의 현재 jobs.revision과 비교해 다를 때 409 SOURCE_REVISION_CONFLICT로 거부한다. 기존 무본문 호출은 transaction 안에서 현재 revision을 선택하여 동작한다. GET은 등록·재생성·모델 로딩을 수행하지 않는다.

failed/cancelled 후 사용자가 POST하면 이전 종료 request를 parent_request_id로 연결한 새 request·새 analysis_revision을 만든다. dedupe_key에 parent와 요청 목적을 포함하여 이중 클릭은 같은 새 실행을 재사용한다. 종료된 이전 레코드를 queued로 덮어쓰지 않는다. 내부 생성 단계 재시도 최대 1회와 사용자의 새 실행 요청은 구분한다.

상태 응답의 추가 필드 예:

~~~json
{
  "status": "queued",
  "available": false,
  "source_revision": 1,
  "result": null,
  "run_id": null,
  "progress": 0,
  "error": null,
  "completed_source_revision": null,
  "request_id": "fixture-request-a",
  "execution_state": "pending",
  "requested_source_revision": 0,
  "freshness": "stale",
  "phase": "waiting_resource",
  "progress_detail": {"completed_units": 0, "total_units": null, "unit": "source_window"},
  "latest_run": null,
  "capabilities": {"native_ready": false, "km101_ready": false, "reason": "model_missing"},
  "resource": {"available": false, "model": "Qwen/Qwen3-0.6B", "reason": "요약 모델을 준비해주세요."}
}
~~~

queued이지만 모델 미준비·입력 r0/최신 자막 r1인 예시다. 실행 상태와 stale를 함께 보여줄 수 있어야 한다. 기존 available은 현재 revision의 지원되는 native 결과 가용성으로 유지한다. 새 km101 버튼은 capabilities.km101_ready를 사용한다.

result는 기본적으로 현재 사용 가능한 결과만 반환한다. 이전 완료본은 ID·source revision·스키마·완료 시각 메타데이터로 알리고 이번 기본 UI에서 과거 분석 다운로드·seek를 새로 열지 않는다. 현재 v1만 있는 경우 기존 요약·목차와 native 다운로드를 제공하되 키워드·소주제는 미생성으로 안내한다.

progress는 기존 호환 키로 0/완료 1을 유지하고 새 UI는 퍼센트로 표시하지 않는다. 실제 진행은 phase와 완료 창 수로 표현한다. 분모가 아직 확정되지 않은 종합 단계는 total_units=null이다.

### S8.4 비동기·seek·갱신

각 요청의 선택 job ID·request sequence·source revision을 확인하고 맞지 않는 응답은 버린다. 새로고침 시 GET 상태에서 복원한다. 탭을 열기 위해 POST하지 않는다. polling은 현재 선택 영상에 한정하고 pagehide·영상 전환·server-shutdown에서 정리한다. resource 대기 상태는 낮은 빈도로 확인하며 오류를 반복 toast하지 않는다.

목차 클릭은 integer start_ms/1000을 ReviewPlayer.seek에 expectedJob·strict·autoplay:false로 전달한다. metadata 전에는 마지막 클릭 한 건만 대기하고 영상 전환 때 버린다. 재생/정지 상태를 유지한다. 활성 구간은 [start_ms,end_ms)이고 공백에서 다음 목차를 미리 활성화하지 않는다.

수정 중인 사용자가 분석 탭으로 이동해도 초안은 유지한다. 저장 자막과 다른 초안은 반영되지 않았다는 문구를 표시한다. 갱신은 저장한 revision만 대상으로 하며 미저장 초안을 몰래 저장하지 않는다.

### S8.5 검사·종료 조건

| ID | 시나리오 | 합격 |
|---|---|---|
| S8-T01 | TXT/SRT/VTT/SMI 편집 후 분석 탭 왕복 | 초안·Undo·저장 동작 유지 |
| S8-T02 | A 응답 지연 중 B 선택 | A 결과·seek가 B에 적용되지 않음 |
| S8-T03 | 새로고침·다시 연결 | 추가 추론 없이 서버 상태 복원 |
| S8-T04 | 목차 클릭·metadata 전 클릭 | 올바른 영상·시점·재생 상태 |
| S8-T05 | 1366×768/1024×600/390×844·키보드·확대 | 잘림·가로 overflow·포커스 소실 없음 |
| S8-T06 | stale·failed·resource blocked·v1만 있음 | 사유·최근 오류·가용 버튼 정확 |
| S8-T07 | 자막의 HTML·길고 특수한 모델 문자열 | 텍스트 표시·스크립트 실행 없음 |
| S8-T08 | 실제 단계·미정 분모 | 임의 퍼센트 0건 |

종료 조건은 기존 검수 회귀와 새 분석 탭 검사의 통과다. 합성 브라우저 PASS를 실제 음성 인식 품질로 확대하지 않는다.

## S9. JSON 다운로드·저장·다중 영상 ZIP

### S9.1 목적·파일·선행 조건

- 목적: 화면에 표시한 분석과 같은 revision을 파일로 제공한다.
- 변경: W/backend/app/analysis_routes.py, analysis_exports.py, batch_download.py, frontend/analysis.js, batch-download.js.
- 신규: tests/test_analysis_compat.py와 기존 일괄 다운로드 검사에 사례 추가.
- 선행: S6~S8.
- 위험: 확인·준비·전송 사이 버전 혼합, 같은 파일명 충돌, 디스크 오류, 다운로드 후 원문 재현 실패.

### S9.2 단일 JSON

새 format=km101과 filename <safe_stem>.km101.json을 추가한다. format=json은 기존 native .analysis.json이다. Content-Type은 application/json, 한글 파일명은 기존 RFC 5987 방식 filename*=UTF-8''를 재사용한다.

전송 전 하나의 read transaction에서 분석 ID·source revision·입력 snapshot·설정·최신 여부를 확인한다. 호출자가 analysis_id를 보내면 현재 유효 결과와 다를 때 409 RESULT_CHANGED를 반환하여 다시 확인하게 한다. 과거 ID를 보내면 과거 다운로드를 자동 허용하지 않는다.

검증한 객체를 ensure_ascii=False, indent=2로 직렬화하고 UTF-8 BOM 없이 인코딩한다. 같은 바이트를 json.loads와 strict 계약으로 다시 읽어 비교한다. 의미 품질을 이 단계에서 새로 추론하지 않는다.

파일 저장이 필요하면 같은 디렉터리의 고유 임시 파일에 쓰고 flush·검증 후 os.replace로 게시한다. 실패하면 임시 파일만 정리한다. 별도 분석 원본을 파일에 중복 소유시키지 않고 DB 저장 snapshot에서 재생성 가능한 산출물로 취급한다.

GET 검증 후 전송 중 사용자가 새 자막을 저장하면 이미 고정한 파일은 검증 시점의 snapshot을 유지한다. 바이트를 중간에 최신 것으로 바꾸지 않는다. 이것은 새 저장본으로 재다운로드한 결과와 다를 수 있으며 source revision·분석 ID는 응답 헤더/ZIP 명세에 연결한다. 기존 km101 본문 최상위 키를 임의 추가하지 않는다.

### S9.3 ZIP

기존 analysis 일괄 형식을 유지한다. 새 결과가 v2이면 해당 영상 폴더에 km101 JSON을 추가한다. v1만 있는 영상은 기존 파일을 보존하고 km101 미포함 사유를 명세·확인 화면에 표시한다. km101 전용 일괄 형식은 추가하지 않고 기존 analysis ZIP 안의 영상별 km101 파일로 제공한다.

기본 단일 영상 자료 ZIP은 다음과 같다.

~~~text
합성교육.요약목차.txt
합성교육.analysis.json
합성교육.chapters.vtt
합성교육.km101.json
~~~

다중 ZIP은 기존 방식의 영상별 하위 폴더와 manifest.json을 사용한다. manifest는 내용 통합 요약이 아니라 파일·해시·영상·revision·제외 사유의 포장 명세다. 같은 stem·대소문자·한글·예약 이름·긴 이름·상대 경로 충돌을 기존 안전한 이름 규칙으로 처리한다.

확인 계획에는 영상 ID·source revision·analysis ID/revision·schema·출력 파일 목록·제외 사유를 포함한다. 확인 후 대상·가용성이 바뀌면 409 PLAN_CHANGED로 다시 확인한다. 준비 시작 뒤에는 고정 snapshot에서 모든 형식을 생성한다.

다중 ZIP은 기존 디스크 기반 준비·lease·취소·TTL 정리를 재사용한다. 기존 single_zip의 메모리 버퍼는 긴 대본이 추가되면 크기가 증가하므로 큰 단일 분석 ZIP도 같은 디스크 준비 경로를 사용하도록 설계한다. 메모리에 전체 다중 ZIP을 적재하지 않는다. 실패한 분석을 빈 JSON 또는 다른 영상 결과로 채우지 않는다.

### S9.4 검사·종료 조건

| ID | 검사 | 합격 |
|---|---|---|
| S9-T01 | 화면 자료→km101→파싱 | 요약·태그·목차·ms·소주제 동일 |
| S9-T02 | BOM·한글·emoji·escape·개행 | UTF-8 왕복, 불필요한 한글 escape 없음 |
| S9-T03 | 같은 파일명·예약 이름·특수 경로 | 충돌·경로 탈출·절대경로 노출 없음 |
| S9-T04 | stale/v1/failed/partial | 가용 대상·제외 사유 정확 |
| S9-T05 | 확인 후 수정·준비 중 수정 | 재확인 또는 고정 snapshot 일관 |
| S9-T06 | 취소·디스크 실패·TTL | 기존 자막 보존·소유 임시 파일만 정리 |
| S9-T07 | TXT/native JSON/VTT/기존 ZIP | 기존 의미·파일 계약 유지 |
| S9-T08 | 사용자 데이터 Git 검사 | 영상·DB·실제 대본·가중치 미포함 |

종료 조건은 같은 snapshot의 독립 JSON·ZIP과 기존 다운로드 회귀의 통과다. JSON 재반입·외부 플레이어 연동·Java DB 연동은 이번 기본 기능 완료 조건에 포함하지 않으며 별도 호환 검증 결과로 구분한다.

## S10. Windows·Rocky Linux 통합·배포 설계

### S10.1 목적·파일·선행 조건

- 목적: 같은 스키마·분석 로직을 두 OS에서 검증하고 적용 범위를 기록한다.
- 변경: 필요한 경우 W의 OS 실행기 설정·배포 안내, docs/ENGINEERING.md, 배포 체크섬. 별도 루트 backend/app·frontend 트리는 만들지 않는다.
- 신규: 플랫폼 계약 검사와 docs/AI_SUMMARY_ROCKY_DEPLOYMENT.md(실제 이식 단계의 예정 문서).
- 선행: S1~S9, 대상 Rocky 버전·CPU·Python·wheel·모델·실행기·FFmpeg·폰트의 준비 확인.
- 위험: Windows EXE 선택, Linux shared library·glibc·CPU 명령어·파일 권한·SELinux, 두 소스 트리의 다른 기존 기능.

### S10.2 선별 이식과 플랫폼 경계

analysis_schema/analysis_validation/analysis_compat와 순수 처리 로직을 동일 계약으로 옮긴다. 루트 worker/main/store의 현재 구현과 충돌을 검토하여 서비스 연결·마이그레이션을 적용한다. Windows 폴더 전체를 루트에 덮어쓰지 않는다.

Windows STT Turbo 고정은 유지한다. Rocky 검증도 같은 Turbo 입력·같은 텍스트 모델 spec을 사용해 플랫폼 차이와 모델 차이를 분리한다. 루트의 다른 기존 모델/UI 정책은 분석 이식과 혼합해 변경하지 않는다.

실행기 경로는 OS별 명시 설정을 사용한다. Windows 기본 .exe를 Linux에서 탐색하지 않는다. Linux 준비본은 고정 revision·빌드 옵션·해시·공유 라이브러리를 기록하고 반입한다. chmod·서비스 계정·작업 루트 권한·파일 잠금·정상 종료를 실제 대상으로 검사한다.

RSS는 Windows process working set과 Linux 측정값의 의미를 기록한다. 측정이 불가능하면 0을 채우지 않고 null과 unavailable 이유를 남긴다. 별도 계측 라이브러리가 필요하면 기존 설치·운영 의존성 여부를 먼저 확인한다. 단지 계측용으로 무거운 ML 패키지를 추가하지 않는다.

오프라인 운영은 준비된 모델·wheel·실행기를 사용한다. runtime의 -hf 등 자동 다운로드 경로는 사용하지 않는다. loopback·단일 Uvicorn worker·기존 Host/Origin/token 경계를 유지한다. Rocky 서비스·컨테이너를 이 문서 작업에서 생성하거나 재시작하지 않는다.

### S10.3 실제 검증 행렬

| 항목 | Windows | Rocky Linux |
|---|---|---|
| Python·필수 패키지·고정 버전 | 실제 실행 환경 기록 | 대상 OS·arch·Python 기록 |
| 모델·실행기 hash·CPU 로드 | 준비본 확인 | Linux 빌드·CPU ISA 확인 |
| schema·원본/교정·revision | 격리 DB | 동일 fixture·격리 경로 |
| 한글·긴 경로·대소문자 | 실제 파일시스템 | 실제 권한·case-sensitive 경로 |
| 자동 실행·중지·재시작 | 실제 프로세스 | 실제 서비스 계정·신호 |
| 메모리·시간·UI 응답 | cold/warm 구분 | 같은 조건으로 구분 |
| 파일·ZIP·FFmpeg·폰트 | 기존 회귀 | libass·font·경로 실기 |
| 오프라인·외부 요청 | 승인된 차단 환경 | 승인된 차단 환경 |
| 종료·임시 파일·작업 보존 | 정상 종료 + 격리 장애 | SIGTERM + 격리 장애 |

OS별 성공·실패·스킵을 독립 기록한다. Windows에서 Linux 분기를 mock한 결과를 Rocky 실기 통과로 표기하지 않는다. 특정 OS·하드웨어가 준비되지 않으면 해당 행은 미실행이며 제품 전체의 배포 완료를 선언하지 않는다.

### S10.4 검사·종료 조건

| ID | 검사 | 합격 |
|---|---|---|
| S10-T01 | Windows 통합 | STT→자동 분석→검수→JSON·ZIP→복구 |
| S10-T02 | Rocky 통합 | 동일 계약과 실제 Linux CPU 처리 |
| S10-T03 | root/하위 URL 경로·정적 자산 | 기존 배포 계약 유지 |
| S10-T04 | 한글·권한·SELinux·잠금 | 격리 작업 저장·복구 |
| S10-T05 | 네트워크 차단 | 다운로드 없이 준비 모델 사용 |
| S10-T06 | 종료·실패·운영 자료 보호 | 원본·수정본·다른 영상 손상 0 |

완료 후 docs/ENGINEERING.md의 구현 상태·선정 근거·실제 검증 결과를 갱신한다. 현재는 설계만 완료됐으며 이 행렬의 제품 검사는 실행하지 않았다.

## 2. 공통 테스트 실행 설계

### 2.1 실행 환경

모든 신규 제품 검사는 별도 임시 DB·합성 자막·합성 영상에서 실행한다. 운영 workspace·실제 CSV·가중치·원본 영상을 테스트가 수정하지 않게 한다.

사전 확인 환경에는 API 검사용 httpx가 없었다. 따라서 실제 테스트 실행 전 준비된 인터프리터를 명시하고 의존성 상태를 확인해야 한다. 이번 문서 작성에서는 설치하지 않았다. Pydantic은 기존 의존성을 사용하고 스키마 검증만을 위해 jsonschema를 추가하지 않는다.

예정 명령은 실제 구현 이후 W를 작업 폴더로 실행하는 템플릿이다. 아래 명령은 이번에 실행하지 않았다.

~~~text
<준비된 Python> -B -m unittest discover -s tests -p "test_analysis*.py" -v
<준비된 Python> -B tests/run_analysis_browser.py
<준비된 Python> -B tests/run_analysis_quality.py --manifest <평가 명세>
~~~

이후 기존 저장·네 형식·일괄 ZIP·체크포인트·Worker 복구·Turbo 고정 회귀를 변경 범위에 맞춰 수행한다. 실모델 평가는 mock 단위 검사와 별도로 기록한다.

### 2.2 의미·성능 판정

- 필수 핵심 사실 포함률 = 정확히 반영된 사람 주석 사실 수 / 전체 필수 사실 수. 95% 이상.
- critical 사실·부정·조건·안전 경고는 모두 보존한다. 중대 환각·반전은 평가셋에서 0건.
- 제목 대표성 = 사람 판정에서 구간을 대표하는 제목 수 / 전체 평가 제목 수. 90% 이상.
- 전체 기준 segment의 소유 누락·중복은 0건.
- 근거 ID 유효성은 100%. 이것만으로 의미 정확성 합격은 아님.
- JSON 구조·번역 제외·시간·영상 독립성·사용자 수정 보존은 전수 합격.
- 모델·실행기·자료·조정/평가 구분·스레드·token 설정·반복 순서를 고정한다.
- 최초 로딩과 반복 실행을 나누고 적은 반복 수에서는 중앙값·범위를 보고한다. 소표본 p95를 신뢰도 높은 대표값처럼 해석하지 않는다.
- 실행 전 장비별 시간 상한·모델 및 앱 전체 메모리 예산·UI 응답 기준·반복 수를 manifest에 확정한다. 값이 없으면 성능 합격 판정 불가.
- 0.6B 기본값은 사용자의 명시 선택이다. 품질 기준을 통과하지 못하면 기본 선택 사실과 실패 결과를 함께 기록하고 품질 합격이나 속도 우위를 주장하지 않는다.

## 3. 구현 작업의 독립 실행용 명세

각 단계 착수 프롬프트는 다음 형식을 사용한다. 이미 승인된 D01~D12를 다시 묻지 않는다. 다른 단계의 제품 기능을 몰래 묶어 구현하지 않는다.

~~~text
AI_SUMMARY_IMPLEMENTATION_PLAN.md, docs/ENGINEERING.md,
docs/AI_SUMMARY_STAGE_DESIGN.md를 읽고 S<N>만 구현한다.

S<N>의 선행 조건과 현재 Git 변경을 확인한다.
지정 변경/신규 파일과 서비스 계약을 따른다.
운영 DB·영상·사전·가중치·기존 미커밋 변경을 보존한다.
단계별 시험 ID의 합성 검사와 필요한 기존 회귀를 수행한다.
실제 실행한 명령·환경·PASS/FAIL/SKIP·한계를 기록한다.
실행하지 않은 모델 품질·Rocky·브라우저 검사를 통과로 쓰지 않는다.
ENGINEERING의 해당 현재 사양·계획·검증 상태를 함께 갱신한다.
단계 완료 조건을 충족한 뒤 다음 단계의 선행 조건 충족 여부를 보고한다.
~~~

단계의 독립 실행 가능성은 앞 단계 계약·fixture가 존재한다는 뜻이다. 아직 없는 모델이나 테스트 의존성이 설치된 것으로 가정하지 않는다.

## 4. 설계 검토에서 확인한 구현 차이와 대응

| 현재 구현의 확인 지점 | 필요한 후속 변경 | 연결 |
|---|---|---|
| automatic이 모델 미준비면 요청 없이 return | resource 대기 영속 요청 보존 | S1·S7 |
| batch 종료 시 현재 저장 자막을 snapshot | STT commit 시 r0 고정 | S1·S7 |
| 생성 중 revision 변경이면 결과 실패 | 원래 snapshot 완료 보존 + stale | S6·S7 |
| 전체 summary와 chapters만 있음 | 키워드·소주제·개별 근거 | S4~S6 |
| source_segment_ids는 일부 근거 | 소유 범위 필드 별도 | S3·S6 |
| 창이 최종 목차 경계로 남을 수 있음 | 접점 재검토·병합 후 재생성 | S3·S4 |
| 계층 종합의 plain summary 압축 | 주제·핵심 사실 ledger 유지 | S5 |
| 숫자 substring 검사 | 숫자 경계·단위·조건 검사 + 사람 평가 | S4 |
| 최신 완료본과 최근 실행 상태가 섞임 | latest_run·가용 결과·freshness 분리 | S7·S8 |
| 창 완료율에 0.85 가중치 | 실제 단계·완료 개수 | S8 |
| format=json은 native v1 | 별도 format=km101 + v1 투영 | S6·S9 |
| 기존 single_zip은 메모리 버퍼 | 큰 분석 묶음은 디스크 준비 경로 | S9 |
| 실행기 기본 경로가 .exe, RSS Windows 측정 | OS별 실행기·계측·실기 | S2·S10 |

위는 코드로 확인한 현재 동작과 후속 설계의 차이다. 변경 완료나 제품 결함의 전수 판정을 뜻하지 않는다.

## 5. 문서 검증·미실행 범위

계획 문서 A~L, 단계 S1~S10, 승인 결정, 근거·오류·상태·내보내기·호환·플랫폼 계약이 서로 대응하는지 확인한다. 문서의 로컬 링크·코드 JSON 예시·표·단계별 필수 항목을 검사한다. 제품 파일 해시가 문서 작업 전후 같음을 확인한다.

문서 정합성 검사는 설계 문서화 당시의 결과다. 현재는 S1 구현·격리 검사를 추가로 수행했다. 운영 DB 마이그레이션·실제 LLM 생성·모델 비교·대규모 회귀·사용자 영상 평가·Rocky 실기·서비스 재시작은 미실행이다.

실행 단계에 필요한 외부 입력은 평가 자료와 주석, 모델 반입 파일·고정 spec, 실제 Rocky 장비 정보, 장비별 성능 예산이다. 승인된 아키텍처 방향과 별개인 실험 입력이며, 없는 값을 추정해 합격으로 기록하지 않는다.


## 6. 설계 문서화 당시 검증 기록

검증일: 2026-10-22 (Asia/Seoul). 사용한 인터프리터는 W/.venv/Scripts/python.exe이며 -I -B로 제품 모듈을 import하지 않는 일회성 문서 검사만 실행했다.

| 검사 | 실제 결과 |
|---|---|
| 상위 계획 A~L | 12개 항목 확인 |
| 단계 S1~S10 | 10개 단계와 목적·변경·신규·선행·위험·검사·종료 조건 확인 |
| UTF-8·코드 블록 | 세 문서 엄격 디코딩·블록 닫힘 확인 |
| JSON 예시 | 세 문서의 5개 JSON 파싱 성공 |
| 로컬 Markdown 링크 | 22개 대상 존재 확인 |
| 예정 SQL 구문 | analysis_requests 예시 1개를 메모리 SQLite에서 생성 성공 |
| Windows backend/app·frontend 제품 소스 | 59개 파일 SHA256 작업 전후 동일 |
| 제품 검사·실모델·Rocky | 미실행 |

SQL 검사는 설계 예시의 구문 확인이며 실제 저장소·운영 DB 마이그레이션 검증이 아니다. 문서 검사를 제품 통합·요약 품질·배포 합격으로 확대하지 않는다. 계획·상세 설계·ENGINEERING만 산출물로 유지하고 작업용 초안은 제거한다. 기존 미커밋 제품 변경·사용자 데이터·Git 인덱스는 보존한다.

## 7. 현재 구현과 남은 게이트

Windows의 S1~S9 핵심을 연결했고 기존 4B로 합성 생성·저장·native v1/km101/ZIP을 확인했다. 전체 127개 중 126 PASS/1 SKIP, Chrome 38개 PASS다. 운영 대기 확인·SQLite 백업 후 정상 재시작해 적용했다. 0.6B Q8_0는 당시 이전 compact v4 검사에서 범위 밖 근거 인용으로 미채택이었다. 현재 사용자 선택과 v6 단회 검증은 ENGINEERING 13절을 따른다.

- 실제 model-only 응답은 analysis_wire.py의 WireBatch/WireSummary다. 주장 하나를 구간 요약과 사실 ledger로 함께 사용해 텍스트 중복 생성을 줄였다. canonical v2와 외부 계약은 유지한다. 키워드 후보와 그 근거는 Python이 원문 부분 문자열/소유 범위에서 계산하고 최종 선택은 전체 요약과 공동 생성한다. 상세 설계 예시의 rich 응답을 모델이 그대로 모두 쓰는 방식에서 실측 length·잘못된 키워드 인용을 근거로 조정했다.
- model은 짧은 호출별 ID alias와 허용 enum을 사용하고 Python이 실제 ID와 ms를 복원한다. 원문 미등장 한자·숫자/단위·근거/범위는 거부한다. length는 실제 cue 경계에서 최대 깊이 3으로 축소하고 원문을 자르지 않는다.
- 긴 cue atom·접점/중간 종합 checkpoint·모든 native 오류 세분화·실제 장시간 영상·사람 주석 품질·Linux/Rocky 및 루트 이식(S10)은 미완료다. 구조 검증을 의미 합격으로 바꾸지 않는다. 사람 평가의 중대 오류 0·필수 사실 95%·제목 대표성 90%를 충족했다고 선언하지 않는다.
- 현재 파일·동작·실제 재현 명령·시간/RSS·오류와 적용 범위는 ENGINEERING 9~11절을 따른다. 초기 설계 예시와 다른 현재 구현은 본 절과 ENGINEERING 11절이 기준이다.
