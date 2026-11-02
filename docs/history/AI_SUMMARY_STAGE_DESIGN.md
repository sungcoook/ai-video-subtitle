# 영상별 분석 상세 설계

현재 유효한 명세는 [ENGINEERING](../ENGINEERING.md) 7절이다. 아래는 그 요약이며 2026-11-01 reference 방식 교체 뒤 코드 기준으로 맞췄다. 폐기한 설계(Harrier 전역 DP 경계, Qwen 제목만 생성, 계층 요약, Qwen 0.8B Q8_0)는 Git 이력과 [docs/history](INDEX.md)로 확인한다. 이식 근거는 [PORT_GAP_ANALYSIS_20261101](PORT_GAP_ANALYSIS_20261101.md)에 있다.

1. snapshot: STT 원본/사용자 저장본·revision·해시·소유 대상 ID를 요청 시점에 고정한다(`analysis_schema.capture_source`). 입력이 바뀌면 결과는 갱신 필요(stale)다.
2. model: 경계는 Harrier OSS v1 270M, 제목·전체 요약은 공용 Qwen3.5-4B Q4_K_M(llama.cpp b11789 CPU, 문맥 8,192)이다. revision·SHA256 고정, local-only. 모델 목록은 [MODELS](../MODELS.md).
3. boundaries: Harrier가 영상 길이별 슬라이딩 창(30/60/90초, 15초 간격)의 이웃 유사도로 TextTiling depth 신호를 만들고, Qwen이 10초 압축 텍스트와 경계 후보 시각을 보고 각 구간의 시작 발화를 인용(anchor)한다. 인용을 단어 목록에서 퍼지 매칭해 시각으로 바꾸고(T3는 이음매 REFINE — 합친 길이가 긴 구간 기준을 넘는 병합은 무시, 길이 REBALANCE), 가장 가까운 자막 시작으로 옮겨 Python이 소유권(누락·중복·역순)을 검증한다.
4. labels: 구간마다 요청 하나로 제목·소제목 2~4개·구간 요약을 JSON 스키마로 받는다. 제목이 숫자·한자·한국어 검증에 걸리면 원문 첫 문장으로 대체한다. 경계가 바뀐 구간만 다시 요청한다.
5. whole summary: 독립 작업(`summary_runs`)이 목차별 제목·구간 요약 목록을 한 번에 넣어 전체 요약(200~500자 한 문단)과 키워드 5~10개를 JSON 스키마로 받는다(reference cascade). 전문은 넣지 않는다. 응답은 형식만 검사하며 내용 검증기는 없다. 사람 의미 평가는 별개다.
6. schema: 목차 결과는 v5 `anchor_chapters`(제목·소제목·구간 요약, 전체 요약·키워드 없음). km101 투영은 reference 결과 파일과 같은 형식(`tag_all_text`·`summary_all_text`·`local[0]` 13필드, 초 단위 시각, BOM)이며 전체 요약·키워드는 현재 요약이 있을 때 채운다. v1~v4 읽기 호환은 없어 옛 결과는 갱신 필요로 보인다. 전체 요약은 별도 `schema_version=1` API/저장이다.
7. lifecycle: 단일 Worker, STT 저장 트랜잭션에서 자동 요청, 대기/실패/취소/일시중지/재개, 지문이 같은 목차 체크포인트(창 신호·완료 목차) 재사용, 자막 무손상.
8. UI/exports: 검토 화면의 목차 제목·탐색, 기본 접힌 전체 요약, 대기/실패·재시도/취소/갱신 표시. 목차 TXT(소제목·구간 요약 포함)·JSON·VTT·km101·ZIP과 일괄 ZIP. 소제목·구간 요약·키워드의 화면 표시는 후속이다.
9. verification: 모델 대역 단위·계약 테스트 통과, 실제 Qwen 실영상 2건(20분·33분) 실측 완료(ENGINEERING 7.1·7.2; 33분 영상은 REFINE 병합으로 구간 2개). 사람 품질·장시간·Rocky Linux(오프라인) 검증은 아직이다([ENGINEERING](../ENGINEERING.md) 8.4). 과거 DP·계층 요약 실측([audit](audit/HARRIER_QWEN35_20261023.md), [audit](audit/WHOLE_SUMMARY_20261024.md))은 현재 방식의 수치가 아니다.
