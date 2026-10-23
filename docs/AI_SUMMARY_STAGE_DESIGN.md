# 영상별 분석 상세 설계

현재 유효한 명세는 [Harrier/Qwen3.5 설계](HARRIER_QWEN35_DESIGN.md)와 [ENGINEERING](ENGINEERING.md)이다. 폐기한 LLM 경계/구간 요약 공동 생성 설계는 Git 이력으로 확인한다.

1. snapshot: STT 원본/사용자 저장본·revision·해시·소유 대상 ID 고정.
2. model: Harrier/공식 Qwen3.5 Q8_0 고정 revision·해시·CPU/local-only, 기존 llama.cpp 호환 실증.
3. boundaries: 문맥 복원·인접 의미·local depth·최소 구간 병합·Python 정확 소유 검증.
4. titles: 확정 ID별 공동 요청, 초과/누락 안전 분할, LLM 경계 변경 불가.
5. whole summary: 모든 실제 자막 입력·긴 영상 임시 계층 압축·근거/한국어/금지 조건 검사. 임시 텍스트를 사용자 구간 요약으로 내보내지 않음.
6. schema: 새 v3 구간 요약 제거, v1/v2 읽기·원본/수정 대본 유지·새 km101 timeline_summary 생략.
7. lifecycle: 단일 Worker·자동 요청·대기/실패/취소/재개·호환 경계/제목 checkpoint·자막 무손상.
8. UI/exports: 전체 요약·키워드·목차 제목·재생 탐색·검수 초안·개별/일괄 ZIP.
9. verification: 구조/실모델 Windows 검사와 사람 품질/장시간/실제 Rocky gate를 구분. [실제 결과](audit/HARRIER_QWEN35_20261023.md).
