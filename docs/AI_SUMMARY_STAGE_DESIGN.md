# 영상별 분석 상세 설계

현재 유효한 명세는 [Harrier/Qwen3.5 설계](HARRIER_QWEN35_DESIGN.md)와 [ENGINEERING](ENGINEERING.md) 7절이다. 아래는 그 요약이며 2026-11-01 현재 코드 기준으로 맞췄다. 폐기한 설계(LLM 경계/구간 요약 공동 생성, Qwen 0.8B Q8_0, 원문 ID 선택식 요약, 내용 검증기)는 Git 이력과 `docs/history/`로 확인한다. reference 방식으로 바꾸는 이식 계획은 [PORT_GAP_ANALYSIS_20261101](PORT_GAP_ANALYSIS_20261101.md)에 있다.

1. snapshot: STT 원본/사용자 저장본·revision·해시·소유 대상 ID를 요청 시점에 고정한다(`analysis_schema.capture_source`). 입력이 바뀌면 결과는 갱신 필요(stale)다.
2. model: 경계는 Harrier OSS v1 270M, 제목·전체 요약은 공용 Qwen3.5-4B Q4_K_M(llama.cpp b11789 CPU, 문맥 8,192)이다. revision·SHA256 고정, local-only. 모델 목록은 [MODELS](MODELS.md).
3. boundaries: 자막을 약 100자 문맥 단위로 묶고 다중 창(2·4·8·16) 의미 차이·TextTiling depth·담화 단서로 경계 점수를 만든 뒤, 전역 DP가 목차 수(1..12)와 경계를 함께 고른다(최소 600자·30초, 병합 단계 없음). 경계는 ±30초 안의 자막 시작점으로 보정하고, Python이 소유권(누락·중복·역순)을 검증한다.
4. titles: 확정 ID별 공동 요청(JSON 스키마로 ID·개수 고정), 예산 초과·누락 시 안전 분할, 숫자·한자·한국어 검증, 대표성 검사 뒤 1회 보완. LLM은 경계·ID를 바꾸지 못한다.
5. whole summary: 실제 전체 저장 자막을 독립 작업(`summary_runs`)으로 처리한다. 목차별 원문을 문맥 예산(8,192 − 1,500 − 256) 안의 조각으로 나눠 내부 요약하고, 목차 안·목차 간 축약을 거쳐 한국어 3~10문장 한 문단을 만든다. 응답은 JSON 형식만 검사하며 내용 검증기는 없다(`content_validation='disabled'`). 사람 의미 평가는 별개다.
6. schema: 목차 결과는 v4 `chapters_only`(요약·키워드 없음), km101 투영은 8필드. v1~v3 읽기 호환은 2026-10-31에 삭제해 옛 결과는 갱신 필요로 보인다. 전체 요약은 별도 `schema_version=1` API/저장이며 목차별 요약은 체크포인트에만 있고 키워드는 생성하지 않는다.
7. lifecycle: 단일 Worker, STT 저장 트랜잭션에서 자동 요청, 대기/실패/취소/일시중지/재개, 지문이 같은 체크포인트(경계·제목·요약 캐시) 재사용, 자막 무손상.
8. UI/exports: 검토 화면의 목차 제목·탐색, 기본 접힌 전체 요약, 대기/실패·재시도/취소/갱신 표시. 목차 TXT·JSON·VTT·km101·ZIP과 일괄 ZIP은 있고 전체 요약 파일 출력은 후속이다.
9. verification: 구조·실모델 Windows 검사와 사람 품질·장시간·실제 Rocky 검증을 구분한다. 당시 실측은 [Harrier/Qwen 결과](audit/HARRIER_QWEN35_20261023.md)·[독립 요약 보고서](audit/WHOLE_SUMMARY_20261024.md)에 있으며 그 뒤 모델이 4B Q4_K_M·요약 v7로 바뀌었으므로 현재 수치는 [ENGINEERING](ENGINEERING.md) 8절을 따른다.
