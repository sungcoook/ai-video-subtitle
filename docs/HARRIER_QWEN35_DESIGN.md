# Harrier 목차 분할·Qwen 제목/전체 요약 설계

2026-10-24 현재 구현. 목차 파이프라인은 분할·제목을 담당하고, 독립 요약 작업이 같은 Qwen3.5-0.8B로 실제 전체 자막을 종합한다.

Whisper Turbo의 고정 자막 → Harrier 문맥 임베딩 → Python 전역 DP 경계 확정 → Qwen3.5-0.8B Q8_0 제목 → 검증·저장·화면/다운로드다. 원문·ID·시간·사용자 수정은 분석 때문에 바꾸지 않는다. 폴더의 영상을 합치지 않는다.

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

## 생성·모델·메모리

- 목차 작업은 `analysis_generation.title_chapters`만 생성한다. 장의 앞 6개 cue와 본문에 분산된 cue를 제목별 최대700 token 안에 제공한다. 말줄임표로 끊긴 이전 발화는 발췌에서 제외한다. Qwen은 원문의 핵심 용어를 쓰는 짧은 한국어 제목을 확정 chapter_id마다 반환하며 ID·숫자·언어를 검증한다. 누락·중복·잘못된 구조·토큰 초과는 제한된 제목 재시도/요청 분할로 처리한다. 경계 권한은 없다.
- 새 목차 v4는 전체/구간 요약·키워드를 생성하지 않는다. `summary_generation`/`summary_service`가 별도 snapshot·상태·저장으로 전체 요약을 생성한다. 예산 초과 시 Qwen의 원문 ID 선택과 Python의 금지/중단 문장 보존으로 압축한 뒤 최종 문장을 생성한다. 중간 선택은 사용자 목차별 요약이 아니다. [독립 요약 설계와 한계](ENGINEERING.md), [실측](audit/WHOLE_SUMMARY_20261024.md)를 따른다.
- Harrier snapshot `31de22b673913c7d658c0f03f792d77c2dcf8ebd`, weight SHA256 `90933b6826b61afd9331e0ebe3c0598b421a32eda5fb301a114fe36f306cb51a`와 모델/토크나이저 고정 해시는 그대로다. CPU float32·공식 last-token pooling/L2를 사용한다. [공식 카드](https://huggingface.co/microsoft/harrier-oss-v1-270m)의 검색 점수를 목차 정확도로 해석하지 않는다.
- Qwen은 [ggml-org 공식 Qwen3.5-0.8B Q8_0](https://huggingface.co/ggml-org/Qwen3.5-0.8B-GGUF), revision `807dfd9a6fadbf703207aac3bfb0b2b3040d077c`, 833,592,096 bytes, SHA256 `37ae482d336108d23516fa35e8e0c4126688d81018b87178a18d752a1357814f`다. 기존 llama.cpp b11789, 공식 Jinja/non-thinking, context8192/source2800/output1500/seed42 설정을 유지한다. 모델 교체나 새 가중치 다운로드는 없다.
- STT·Harrier·Qwen 순차 실행과 기존 전체 CPU 논리 수/명시 환경설정을 유지한다. 새 임베딩 전 Qwen을 해제하고 Harrier 계산 뒤 Harrier를 해제한다. 호환 경계 checkpoint는 임베딩을 재계산하지 않고, 완료된 제목까지 있으면 Qwen도 시작하지 않는다. 독립 TXT 실험의 영속 임베딩 캐시와 제품의 영상별 checkpoint는 다른 비용 범위다.

## 저장·UI·내보내기

- pipeline `harrier270m-global-dp-qwen35-chapter-titles-v4-1`, native schema_version=4, analysis_kind=chapters_only다. top-level summary/summary_evidence/keywords/fact_coverage와 목차별 summary를 생략한다. 빈 요약 값을 넣지 않는다. 목차 필드 `id,title,start_ms,end_ms,owned_segment_ids,source_segment_ids`는 유지한다.
- AI 분석 탭을 자막 검수에 통합한다. 본문의 소유 자막 앞에 목차 제목을 넣고 상단 목차 버튼에서 이동 목록·기존 생성 상태/취소를 연다. 전체 요약은 같은 스크롤 영역에 기본 접힘으로 실제 생성 결과·대기/작성/실패·재시도/취소/갱신 상태를 표시한다. 목차별 요약·키워드는 생성하지 않는다. 요약을 접으면 검수 위치로 돌아가며 초안·영상 전환·재생 상태·자막 네 형식/MP4 출력과 기존 JSON 계약을 유지한다. UI 판단 근거·실제 검증 범위는 [통합 검수](ENGINEERING.md)를 따른다.
- TXT는 `.목차.txt`, ZIP은 `.목차.zip`, native `.analysis.json`은 v4다. VTT/개별 ZIP/일괄 ZIP은 같은 결과를 사용한다. 기존 format=km101 경로의 v4 투영은 schema_version=4/analysis_kind=chapters_only/error_message/local로 구별하며, local은 기존 대본·목차·시간8필드다. summary_all_text/tag_all_text/local.summary/local.tag_text/timeline_summary는 없다. 구 v2/v3의 기존 요약/태그 투영 계약은 읽기 호환으로 유지한다.
- 기존 v1/v2/v3 저장 행·모델·자막은 삭제하거나 재작성하지 않는다. 새 fingerprint가 구 요약 결과/체크포인트와 섞이지 않도록 이전 설정은 stale/CONFIG_CHANGED로 유지하고 명시 갱신한다. 신규 생성은 v4만 저장한다. 분석 실패가 완료된 자막을 실패로 바꾸지 않는다.

## 검증·한계·후속

사전 기준은 새 생성 요청이 제목 schema만 사용하는 것, summary/reducing 단계0·요약/키워드 출력0, 원문 소유/시간 일치, 정상 UI·개별/일괄 다운로드·과거 읽기·취소/복구 보존이다. [이번 검증 보고서](audit/CHAPTERS_ONLY_20261023.md)에 결과를 기록한다.

목차와 제목은 자동 초안이며 원문과 대조해야 한다. 장 시작·분산 발췌는 전체를 다시 요약하는 입력이 아니므로 제목 대표성에 한계가 있다. 사람 주석 한국어 자료의 경계 F1/Pk/WindowDiff·제목 대표성, 긴/다량 영상·열/메모리·Rocky 운영 평가는 미완료다. 전체 요약은 조건 보존과 근거 범위를 별도 설계·평가한 뒤 구현한다. 롤백은 이 변경 커밋을 revert하되 기존 데이터·가중치를 삭제하지 않는다.

독립 전체 요약은 기존 모델/엔진 인스턴스를 공유하며 요약에만 temperature .2/top_p .8/presence_penalty .2를 사용한다. 제목의 샘플링과 목차 v4/native/km101 다운로드는 유지한다. 새 전체 요약 파일 다운로드는 후속이며 `GET/POST /api/videos/{job_id}/summary`와 `POST .../summary/cancel`로만 상태·텍스트를 제공한다.
