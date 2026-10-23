# Harrier 목차 분할·Qwen3.5 생성 설계

2026-10-23 / 공식 앱 `bangul-subtitle-windows/`. 확정 요구사항과 구현을 설명한다. 의미 품질 합격이나 Rocky 운영 승인을 의미하지 않는다. 실측은 [검증 보고서](audit/HARRIER_QWEN35_20261023.md)를 따른다.

## 책임과 변경 영향

| 파일 | 변경 이유 |
|---|---|
| `backend/app/analysis_boundaries.py` (신규) | 문맥 단위·코사인 변화·local depth·짧은 구간 병합 및 Python 소유권 확정 |
| `backend/app/analysis_embedding.py` (신규) | Harrier 고정 snapshot, CPU 배치·last-token pooling·L2, 오프라인 로더 |
| `backend/app/analysis_generation.py` (신규) | 확정 목차 제목 배치 생성·실제 원문 전체 요약·한국어/근거 검증 |
| `analysis_topics.py`, `analysis_service.py` | 신규 실행 순서·체크포인트·fingerprint·단계별 계측·모델 준비 상태 |
| `analysis_model_spec.py`, `analysis_model.py` | Qwen3.5-0.8B Q8_0 기본값·기존 llama.cpp 재사용·로딩 계측 |
| `analysis_schema.py`, `analysis_compat.py`, `analysis_legacy.py` | v3 저장/내보내기, v1/v2 읽기 호환, 구 생성 경로 폐기 |
| `analysis_exports.py`, `analysis_routes.py`, `batch_download.py` | TXT/JSON/km101/ZIP에서 새 계약 적용 |
| `frontend/analysis.js`, `analysis.css` | 목차별 요약 표시 제거·Harrier 단계 표시·기존 재생/검수 유지 |
| `prepare_analysis.py/.bat`, `start_windows.bat` | 첫 실행 자동 준비·빠른 로컬 검사·고정 해시 설치 |
| 분석 tests·smoke·browser·benchmark | 경계 오류 재현·소유권·스키마·기존 기능·실모델 검증 |

Whisper Large-v3 Turbo → 고정 자막 snapshot → 문맥 복원 → Harrier → Python 경계 확정 → Qwen 제목 → 실제 원문 전체 요약 → 검증·저장·다운로드다. 한 영상이 결과 단위이며 폴더의 여러 영상을 합치지 않는다. 원문 ID·문자열·시간을 분석 때문에 수정하거나 새 시간/ID를 발명하지 않는다.

## 의미 분할 알고리즘과 근거

1. 비어 있지 않은 자막 cue를 원래 순서대로 읽고, 문장부호·문자 수·자막 끝 시각을 이용해 분석용 문맥 단위로 묶는다. 줄바꿈이나 시간 간격만으로 목차 경계를 만들지 않는다. 원문 cue·ID·시간은 건드리지 않는다.
2. 각 문맥 단위와 초반에 발견한 명시적 순서 목차 후보를 한 번씩 Harrier로 임베딩한다. 기존 경계기는 경계마다 양쪽 문맥 문자열을 다시 임베딩했지만, 새 방식은 단위 벡터를 재사용해 모델 입력 수를 약 `2(N-1)`에서 `N+목차 후보 수`로 줄인다. CPU batch 기본 4, 입력 기본 512 token이다. 긴 cue는 모든 문자를 모델 한도에 맞춰 임시 조각으로 인코딩한 뒤 길이 가중 풀링하므로 자르지 않는다.
3. 각 단위 경계에서 2·4·8·16 단위 창의 길이 가중 중심 벡터를 만들고 양쪽 코사인 유사도를 비교한다. 유사도 급락의 상대 점수, 주변 local peak의 depth, 중앙값·MAD 보정을 함께 쓴다. depth·상대 하락·최대 유사도 기준을 모두 만족하는 peak는 설정 가능한 보상으로 강화한다. 전환·이어말하기 표현과 명시 목차 순서 신호도 보조 점수다. 정규식이 최종 구간을 결정하지는 않는다.
4. 보호된 목차 소개 구간을 제외한 모든 단위 경계를 전역 DP 후보로 남긴다. 경계 점수는 후보를 하드하게 제거하지 않고 최적화의 보상에 반영한다. 적격 후보 사이의 모든 구간 비용을 임베딩 prefix sum으로 계산하고, 구간 내 가중 embedding SSE·추가 목차 복잡도 벌점·경계 점수로 목차 수와 경계를 함께 고른다. `K=1..12` 중에서 선택하며 최대 1,500 문맥 단위로 계산을 제한한다. 최소 600자·30초·1단위 조건으로 짧은 구간을 만들지 않는다. 짧은 전체 입력은 예외로 한 목차를 허용한다.
5. Python이 선택된 경계에서 `chapter-001`부터 ID, 원문 소유 ID, 첫 cue 시작·마지막 cue 종료 시각을 부여한다. 평탄화한 소유 ID가 원래 비공백 cue 목록과 정확히 일치하는지 검사하며 중복·누락·역순·새 ID/시각을 거부한다.

[TextTiling](https://aclanthology.org/J97-1003/)의 문맥 유사도 급락과 전역 구간 응집도 개념을 적용했다. 임베딩 단위를 한 번만 인코딩하고 DP는 Python에서 계산하므로 LLM에 경계를 맡기는 방식보다 생성 호출과 ID 오류 가능성을 줄이면서, 국소 임계값 하나로 경계를 미리 버리지 않는다. 비용은 문맥 단위 수에 대해 대략 `O(N²D + K·N²)`이며 가중 SSE 비용 표는 최대 약 18MB(1,500단위, float64)다. 한도 초과 시 더 거칠게 추정해 결과를 내지 않고 안전하게 실패한다. Harrier 검색/MTEB 점수는 목차 정확도로 사용하지 않는다. 사람 지정 경계와 다양한 장르 영상으로 품질을 확인하기 전까지 높은 정확도가 입증된 것으로 보지 않는다.

| 설정 | 기본값 | 환경변수 |
|---|---:|---|
| 문맥 단위 목표 문자 / 상한 / 최대 시간 | 100 / 420 / 30,000ms | `SUBTITLE_BOUNDARY_UNIT_CHARS`, `UNIT_MAX_CHARS`, `UNIT_MAX_MS` |
| 다중 문맥 창 / 추가 호환 창 | 2, 4, 8, 16 / 2단위 | `SUBTITLE_BOUNDARY_CONTEXT_WINDOWS` (쉼표 구분), `CONTEXT_UNITS` |
| local depth 반경 / 최소 depth / 상대 하락 / MAD 배율 / peak 보상 | 16 / .06 / .04 / .5 / .5 | `DEPTH_RADIUS`, `MIN_DEPTH`, `RELATIVE_DROP`, `DEPTH_MAD_SCALE`, `SALIENCE_REWARD` |
| 최대 cosine / 한 경계 cosine | .92 / .55 | `MAX_SIMILARITY`, `SINGLE_GAP_SIMILARITY` |
| 구간 최소 문자 / 시간 / 단위 | 600 / 30,000ms / 1 | `MIN_CHAPTER_CHARS`, `MIN_CHAPTER_MS`, `MIN_CHAPTER_UNITS` |
| 목차 수 / 계산 단위 한도 | 12 / 1,500 | `MAX_CHAPTERS`, `MAX_UNITS` |
| 동적 복잡도 배율 / 사용자 벌점 | 2.5 / 자동 계산 | `COMPLEXITY_SCALE`, `COMPLEXITY_PENALTY` |
| 임베딩 batch / 최대 token | 4 / 512 | `SUBTITLE_EMBEDDING_BATCH_SIZE`, `SUBTITLE_EMBEDDING_MAX_TOKENS` |

축약 환경변수 이름 앞에도 `SUBTITLE_BOUNDARY_`가 붙는다. 모든 설정은 모델·경계 fingerprint에 포함되어 이전 checkpoint와 섞이지 않는다. 값은 조정 가능한 출발점이며 만능 임계값이나 사람 경계 정확도 합격선이 아니다. `COMPLEXITY_PENALTY`를 지정하지 않으면 전체 분산과 단위 수로 계산한다.

## 모델·프롬프트·메모리

- [Harrier 공식 모델 카드](https://huggingface.co/microsoft/harrier-oss-v1-270m): MIT, 270M, 640차원, 공식 최대 32,768 token. snapshot `31de22b673913c7d658c0f03f792d77c2dcf8ebd`, weight 536,221,640 bytes, SHA256 `90933b6826b61afd9331e0ebe3c0598b421a32eda5fb301a114fe36f306cb51a`. 공식 Transformers last-token pooling(좌/우 padding 지원)과 L2를 사용한다. CPU float32·eval/inference_mode, KV cache 없음. 모델과 토크나이저 파일을 고정 해시로 검사한다.
- 좌우 입력은 모두 자막 문서이므로 검색 query instruction을 붙이지 않는 대칭 document 표현을 선택했다. 공식 카드는 retrieval query에는 instruction, document에는 무지시를 사용한다. 공식 STS/분류 instruction을 양쪽에 붙이는 대안도 합성 조정 자료에서 비교했다. 현재 무지시 문서 표현이 이질 주제 2개 경계를 보존했고, 다른 두 방식은 1개만 찾았다. 이는 작은 조정 자료의 관측이며 독립 품질 입증이 아니다.
- [Qwen3.5-0.8B](https://huggingface.co/Qwen/Qwen3.5-0.8B)와 [공식 GGUF](https://huggingface.co/ggml-org/Qwen3.5-0.8B-GGUF): Apache-2.0. `Qwen3.5-0.8B-Q8_0.gguf`, revision `807dfd9a6fadbf703207aac3bfb0b2b3040d077c`, 833,592,096 bytes, SHA256 `37ae482d336108d23516fa35e8e0c4126688d81018b87178a18d752a1357814f`. 해당 공식 저장소의 Q8_0/BF16 계열 중 작은 모델의 양자화 손실을 줄이려 Q8_0을 선택했다. Q4/Q5 한국어 비교를 수행했다고 주장하지 않는다.
- 기존 llama.cpp **b11789 / b531e4c74**에서 실제 로딩·구조화 JSON을 확인했으므로 실행기를 교체하지 않았다. GGUF에 내장된 Qwen3.5 공식 Jinja template을 사용하고 `enable_thinking=false`, `reasoning=off`, reasoning budget 0을 지정한다. `/think`·`/nothink`를 프롬프트에 넣지 않는다. 실제 template 결과를 토큰화하여 입력+출력 예약을 검사한다.
- context 8,192, 원문 예산 2,800, 생성 최대 1,500, 여유 256, seed 42, temperature 1.0, top_p 1.0, top_k 20, presence penalty 1.5다. 공식 text 권장값의 penalty 2.0보다 낮게 시작하여 언어 혼합 위험을 줄였다. 이것이 최적값이라는 측정 결과는 아니다. 길이 제한·형식 오류·언어/근거 오류는 제한 재시도 후 안전하게 실패한다.
- 제품 모델 선택 UI는 이미 제거되어 있었다. 기본 spec·첫 설치·smoke·상태를 한 명세에 연결한다. 과거 0.6B/4B profile은 명시적 개발 비교/복구와 과거 identity용으로 유지한다. 다른 모델로 조용히 대체하지 않는다.
- 단일 Worker에서 묶음 STT를 먼저 완료하고 ASR 메모리 해제 후 영상별 분석을 실행한다. 새 임베딩 계산 때 기존 Qwen 프로세스를 닫고 Harrier 배치 계산 후 Harrier 참조를 해제한다. 제목/요약/재시도는 같은 Qwen 프로세스를 재사용하며, 동일 입력의 checkpoint는 임베딩과 완료된 제목을 재계산하지 않는다. 큐 idle·STT·render 전에는 기존 Worker 정책대로 분석 모델을 해제한다. 서로 다른 영상은 메모리 동시 상주를 피하는 대신 모델 재로딩 비용을 지불한다. Windows 조합 RSS 약 3.24GiB 관측만으로 전체 16GB PC의 여유를 단정하지 않아 기본 동시 캐시는 도입하지 않았다. 대량 영상 재로딩 비용/OS 캐시·발열을 추가 측정한 뒤 캐시 정책을 변경한다. ONNX·새 추론 엔진은 추가하지 않았다.

## 생성·저장 계약

- 제목 요청은 가능한 전체 목차를 한 번에 처리한다. 입력은 확정 ID와 해당 범위의 실제 자막 발췌다. 긴 범위의 앞·중간·끝을 토큰 예산 내에서 사용하므로 제목 대표성은 별도 품질 확인 대상이다. 유효한 ID를 enum으로 제한하되, 응답 순서와 무관하게 ID로 매핑한다. 누락·중복·초과·잘못된 구조 또는 문맥/출력 초과 시 이분하여 안전하게 요청한다. 어떤 출력도 경계를 수정할 수 없다.
- 전체 요약은 제목과 독립적으로 **모든 비공백 실제 자막 내용**을 읽는다. 긴 영상은 token 창 단위의 임시 근거 문장으로 압축하고 다시 종합한다. 임시 텍스트는 목차 단위가 아니며 사용자 결과·JSON·UI·다운로드에 남기지 않는다. 각 최종 문장의 근거를 실제 원본 ID로 복원하고 숫자·언어·일부 한국어 금지/선행 확인 조건을 검사한다. 이는 의미적 entailment나 모든 핵심 사실 보존의 증명이 아니다. 줄지 않는 압축은 최대 8단계 이내 안전하게 중단한다.
- 키워드 UI는 유지하되 LLM의 새 역할에 추가 생성 책임을 주지 않도록 Python이 원문 부분 문자열을 골라 근거와 함께 제공한다. 후보 순서로 최대 15개를 선택하며 기존 LLM 선정과 다른 순서가 될 수 있다.
- 새 저장 및 `format=json`은 **schema_version=3**다. 새 목차에는 `id,title,start_ms,end_ms,owned_segment_ids,source_segment_ids`만 있고 `summary`, `summary_claims`, `key_facts`, 새 소주제는 생성하지 않는다. 최상위 `summary`와 `summary_evidence`는 영상 전체 요약이다. 필드 삭제를 v1로 위장하지 않는다.
- 새 km101은 기존 영상별 10개 필드·원본/수정 대본·밀리초 표기·local 1개를 유지한다. `timeline_summary`를 생략하며 subtitle/timeline_subtitle은 같은 목차 제목을 단일 항목으로 투영한다. 기존 외부 소비자가 `timeline_summary`를 필수로 요구한다면 v3 계약에 맞춰야 한다.
- 과거 v1/v2 결과와 JSON의 읽기·투영 함수는 유지한다. v2의 `timeline_summary` 타입은 **읽기 호환성 전용** optional이다. 기존 데이터/가중치/원본/수정본을 삭제·재작성하지 않는다. 설정이 바뀐 과거 결과는 stale로 남기며 명시 갱신한다. 과거 pending은 CONFIG_CHANGED, 구 v1 queued 실행은 새 방식으로 갱신하도록 실패시킨다. 폐기한 구간 요약 생성 프롬프트는 실행 코드에서 제거했다.
- TXT는 전체 요약·키워드·목차 시간/제목, JSON은 v3, chapter VTT는 원래 시간/제목이다. ZIP과 일괄 ZIP은 같은 snapshot을 내보내고 영상별 폴더/manifest·제외/취소 정책을 유지한다. 자막 TXT/SRT/VTT/SMI·검수·MP4 경로는 변경하지 않는다.
- 신규 요청/결과는 분석 DB에만 기록하며 완료된 자막이 분석 실패 때문에 손상되거나 실패 상태로 바뀌지 않는다. 원본 ID 중복·불량 시간은 생성 전에 snapshot 검사에서 거부한다.

## 검증·롤백·후속

사전 기준은 소유 ID 일치, 가짜 시간 0, 새 결과의 구간 요약 필드 0, 올바른 제목 매핑, 원문 근거/한국어 생성, 기존 검수·큐·내보내기 회귀 통과다. `test_analysis_topics.py`에서 구 LLM 역순 끝 ID의 정확한 오류 문구를 재현하고, 새 경로에서는 제목 응답 역순·누락·새 ID·중복에 관계없이 경계가 변경되지 않음을 검사한다. 공식 pooling·무잘림·취소·모델 실패·과거 v1/v2·긴 원문·조건 약화 회귀도 포함한다. 실측과 미측정 항목은 별도 검증 보고서에 기록한다.

롤백은 이 변경 커밋을 revert하고 남겨 둔 이전 모델로 재생성한다. 이전 DB/가중치를 삭제하거나 hard reset·force push하지 않는다. v3 결과 행도 보존하며 구 코드의 새 형식 지원을 가정하지 않는다. 이전 checkpoint를 새 fingerprint에서 재사용하지 않는다.

남은 검증은 사람이 주석한 한국어 tuning/evaluation 분리 자료의 경계 F1/Pk/WindowDiff·필수 사실/부정 보존·제목 대표성, 긴 실제 영상·다수 영상 캐시 비용·최적 CPU threads/batch, Rocky Linux/libc/권한/FFmpeg/Chrome94와 OS 전체 폐쇄망이다. 모델 검색 점수나 구조 테스트 통과를 이 판정으로 대체하지 않는다.
