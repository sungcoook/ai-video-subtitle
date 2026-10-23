# Harrier/Qwen3.5 검증 보고서

2026-10-23 (Asia/Seoul). 원본 commit `5cc958e`, 시작 Git clean. [설계·판정 기준](../HARRIER_QWEN35_DESIGN.md), [실제 합성 출력과 측정 JSON](HARRIER_QWEN35_20261023.json). 실행본은 `윈도우방울자막/bangul-subtitle-windows/`, 공식 배포는 저장소 루트 `bangul-subtitle-windows/`다. 운영 DB/사전/영상·현재 서버를 검사 때문에 변경/재시작하지 않았다.

## 사전 기준·실행 범위

무결성 기준: 소유 대상 비공백 원문 ID를 정확히 한 번 시간순 소유, 경계의 새 ID/가짜 시각 0, Qwen 경계 변경 권한 없음, 새 구간 summary/timeline_summary 필드 0, 모든 실제 자막 입력으로 전체 요약, 기존 검수/자동 순서/다운로드/복구 유지다. 의미 품질 기준은 별도 사람 평가이며 구조 검사로 대신하지 않는다.

Windows 11, i7-1360P·16GB, Python3.12, torch2.8.0·transformers5.20.2, llama.cpp b11789/b531e4c74. 모델 파일은 공식 고정 revision/크기/SHA와 일치했다. [Harrier 모델 카드](https://huggingface.co/microsoft/harrier-oss-v1-270m)는 MIT와 last-token/L2 사용법을, [Qwen 모델 카드](https://huggingface.co/Qwen/Qwen3.5-0.8B)와 [GGUF](https://huggingface.co/ggml-org/Qwen3.5-0.8B-GGUF)는 Apache-2.0·non-thinking·llama.cpp 사용을 확인하는 근거다. 검색/MTEB 결과를 목차 정확도로 환산하지 않았다.

## 회귀·실행 결과

| 검사 | 결과 | 범위·한계 |
|---|---|---|
| 변경 전 전체 unittest | 162 중161 PASS/1 SKIP,24.236초 | FFmpeg 실행 1개 미설치 스킵 |
| 최종 전체 unittest | **167 중166 PASS/1 SKIP,21.176초** | 합성/임시 DB·주입 임베딩/LLM. 기존 구조상 불필요해진 생성 테스트는 새 역할/스키마로 교체 |
| Chrome 분석 UI | **38 PASS·JS 예외0·프로세스 정상 정리** | 1366/1024/390px·목차 탐색/재생 유지·초안·새 구간 요약 DOM 없음·전환·다운로드 |
| Node 순수 계산/변경 JS | **3 PASS**,analysis.js 구문 PASS | 기존 계산 계약 유지 |
| 실모델 기본16 threads API smoke | **38.553초 completed**,생성2회 | Harrier→Qwen3.5·새 v3/km101/ZIP. 합성 원문5구간·가상180초. 실제 ASR 아님 |
| 오프라인 | **35.286초 completed·Python 외부 connect 시도0** | HF_HUB_OFFLINE/TRANSFORMERS_OFFLINE + Python connect guard. OS/네이티브 전체 통신 차단을 인증하지 않음 |
| 과거 계약 | v1/v2 읽기·투영 PASS | v3에서 구간 요약 제거; 새 km101 timeline_summary 생략; 원본/저장 대본 유지 |

기존 오류 `목차 경계가 소유 가능한 원문 순서와 다릅니다.`를 `expand_wire`의 역순 끝 ID로 재현하는 회귀를 추가했다. 새 경로는 원문에서 Python이 확정한 경계를 먼저 저장하고 제목을 ID로 매핑하므로 LLM 끝 ID에 의존하지 않는다. 단일/복수/유사 주제·무문장부호·짧은/긴 원문·불량 ID/시간·순서/소유권·제목 누락/중복/역순·근거/조건·모델 실패·취소·checkpoint·기존 검수/출력/큐를 검사했다. 공식 좌/우 padding last-token pooling과 긴 입력 무잘림도 검증했다.

실험 중 기존 Transformers5.20 GemmaTokenizer에 `prepare_for_model`이 없음을 발견했다. 공식 tokenizer 호출을 사용해 텍스트별 무잘림 크기 검사/분할/배치로 수정했으며 실제 임베딩·전체 회귀를 다시 통과했다. 이를 추론 엔진 교체로 우회하지 않았다.

## 성능 비교·한국어 관측

`python -B tests/run_harrier_benchmark.py --threads 4`. 경계/instruction 비교는 `python -B tests/run_harrier_boundaries.py`로 재현한다. 고정 synthetic-korean-safety-v1 원문은 스크립트에 공개된 합성 자료다. snapshot SHA는 JSON에 기록한다. 조정 자료로 사용했으며 독립 사람 평가셋이 아니다. 표는 조건 보호 보완 후 **각1회·0.6B→0.8B 고정 순서**다. 첫 모델의 import/cold cache와 뒤 모델의 warm cache·일부 회귀 테스트 부하가 통제되지 않아 향상률을 계산하지 않는다.

| 측정 항목 | 신규 구조+Qwen3-0.6B Q8_0 | 신규 구조+Qwen3.5-0.8B Q8_0 |
|---|---:|---:|
| Harrier 로딩 |13.029초|5.859초|
| Harrier 배치 임베딩 |1.920초|2.283초|
| Qwen 로딩 |2.241초|2.779초|
| 제목 생성 |2.057초|2.394초|
| 전체 요약 |9.506초|19.353초|
| 전체 분석 |29.252초|33.344초|
| LLM 생성 호출 |2회|3회(조건 보존 재시도1회)|
| 입력/출력 token |823/357|1011/597|
| llama child peak working set |1,746,501,632bytes|1,238,245,376bytes|
| Python+해당 llama child 합산RSS 표본 최대 |3,245,932,544bytes|3,472,994,304bytes|

Harrier 경계 단계의 로딩/배치 외 Python 시간은 JSON의 boundary_seconds와 embedding metrics로 구분한다. 합산RSS는 100ms 간격 현재 working set의 최대이며, child peak와 달리 표본 사이 순간 peak는 놓칠 수 있다. OS·Chrome·실제 앱 전체/시스템 최대 RAM은 **미측정**이다. 기본 제품16 threads와 위4 threads를 직접 속도 비교하지 않는다. Qwen KV cache는 context8192로 제한했지만 KV 자체 byte 사용량은 **미측정**이다.

구 pipeline+0.6B를 변경 전에 같은 원문의 격리 API smoke로 실행했을 때는 생성2회 후 EVIDENCE_OUTSIDE로 **66.14초 실패**했다. 성공 출력이 없으므로 기존과 새 구조의 품질 점수 차이를 계산할 수 없다. 과거 문서의 성공 관측을 이번 실행 성공으로 재사용하지 않았다.

한국어 개발 검토: 0.6B는 원문 거의 전체를 반복하여 압축이 부족했다. 0.8B는 더 압축했지만 첫 실험에서 `확인 전 손을 넣으면 안 된다`는 제한이 긍정 행동으로 약해진 문장이 관측됐다. 금지/선행 확인의 보수적 검사와 재시도를 추가했고 최종 결과는 해당 제한을 보존했다. 다른 표현에 대한 의미 정확성을 보증하지 않으며, 최종 결과에도 예고 문구를 요약에 포함하는 등 문장 품질 개선 여지가 있다. 한국어 생성 품질의 사람 점수는 **미측정**이고 0.8B 우수/속도 우위를 선언하지 않는다.

## 목차 관측·남은 위험

- Python/요리/축구로 구성한 합성 조정 자료의 원문 전환 offset2·4에서 Harrier가 두 경계를 찾아3개 목차를 만들었다. 이는 해당 합성 시나리오 관측이며 사람 경계 정확도가 아니다.
- 같은 안전교육의 준비/사고/정리 세부 단계5cue는 기본 설정에서1개 목차로 남았다. 관련 세부 주제의 과소 분할 위험이 남아 있다. 경계 수를 맞추기 위해 시간을 강제 분할하거나 Qwen 경계를 되살리지 않았다.
- 무지시 문서와 공식 category/STS instruction을 합성2자료에서 비교했다. 무지시는 이질 주제offset2·4, 다른 두 방식은offset4만 보존했다. 이 관측으로 대칭 document 표현을 선택했으며 다른 도메인의 instruction 최적성을 일반화하지 않는다.
- 사람이 주석한 실제 한국어 평가셋의 boundary precision/recall/F1·Pk·WindowDiff, 필수 사실 포함률·의미 사실성·제목 대표성은 **미측정**이다. 장시간 영상·대량 작업·재로딩/캐시 비용·지속 CPU/발열·16GB 시스템 peak도 **미측정**이다.
- **Rocky Linux 실기 미검증.** 코드의 POSIX 실행기 경로와 Linux에서 Windows zip 설치 방지는 반영했으나 실제 libc/의존성/권한/모델 로딩·FFmpeg/libass·정확한 Chrome94·OS 전체 폐쇄망은 검증하지 않았다.
- 새 v3 JSON과 timeline_summary 제거는 명시적인 계약 변경이다. 과거 읽기는 유지하지만 새 결과를 소비하는 외부 도구는 버전/필드 유무를 처리해야 한다. 조건 보호 정규식은 보수적이며 안전한 의역을 거부할 수 있고 복잡한 의미 반전은 놓칠 수 있다.

현재 판정: **구조 변경·Windows 실행/회귀는 확인, 실영상 의미 품질·Rocky 운영 gate는 미완료**. 원본과 기존 사용자 기능의 기계적 보존을 검증했으며 의미 품질 완료로 포장하지 않는다. 모델/캐시·영상·DB·사전·비공개 원문은 Git에 넣지 않는다.

최종 diff 검토에서 여러 영상을 처리할 때 임베딩 계측이 인스턴스 누적으로 표시되지 않도록 요청별 차이를 기록하게 보완했다. 해당 소유권/체크포인트/계측 회귀17개를 다시 실행해 전부 통과했다(0.029초). 전체167개 검사의 위 집계와 별도 실행이며 중복 합산하지 않는다. 전체43개 변경 파일 목록은 같은 보고서 JSON의 changed_files에 기록한다.
