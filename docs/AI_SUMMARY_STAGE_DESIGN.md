# 영상별 분석 상세 설계

현재 유효한 명세는 [Harrier/Qwen3.5 설계](HARRIER_QWEN35_DESIGN.md)와 [ENGINEERING](ENGINEERING.md)이다. 폐기한 LLM 경계/구간 요약 공동 생성 설계는 Git 이력으로 확인한다.

1. snapshot: STT 원본/사용자 저장본·revision·해시·소유 대상 ID 고정.
2. model: Harrier/공식 Qwen3.5 Q8_0 고정 revision·해시·CPU/local-only, 기존 llama.cpp 호환 실증.
3. boundaries: 문맥 복원·인접 의미·local depth·최소 구간 병합·Python 정확 소유 검증.
4. titles: 확정 ID별 공동 요청, 초과/누락 안전 분할, LLM 경계 변경 불가.
5. whole summary: 실제 전체 저장 자막을 독립 저장/작업으로 처리한다. 긴 입력은 원문 ID 선택·필수 금지/중단 보존으로 압축하고 최종 한국어 문장을 생성한다. 근거/숫자/언어/조건·필수 내용·반복을 검사하며 사람 의미 평가는 별개다.
6. schema: 목차 v4 chapters_only·기존 native/km101 JSON 및 v1/v2/v3 읽기 유지. 새 전체 요약은 별도 schema_version=1 API/저장이며 목차별 요약/키워드는 미생성.
7. lifecycle: 단일 Worker·자동 요청·대기/실패/취소/재개·호환 경계/제목 checkpoint·자막 무손상.
8. UI/exports: 통합 검수의 목차 제목/탐색·기본 접힌 실제 전체 요약·대기/실패·재시도/취소/갱신·초안 보존. 기존 개별/일괄 JSON/ZIP은 유지하고 새 전체 요약 파일 출력은 후속이다.
9. verification: 구조/실모델 Windows 검사와 사람 품질/장시간/실제 Rocky gate를 구분. [실제 결과](audit/HARRIER_QWEN35_20261023.md).

전체 요약의 현재 근거·실제 검사 결과는 [독립 요약 보고서](audit/WHOLE_SUMMARY_20261024.md)를 따른다.
