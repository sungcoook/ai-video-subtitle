# 영상별 분석 상세 설계

현재 유효한 명세는 [Harrier/Qwen3.5 설계](HARRIER_QWEN35_DESIGN.md)와 [ENGINEERING](ENGINEERING.md)이다. 폐기한 LLM 경계/구간 요약 공동 생성 설계는 Git 이력으로 확인한다.

1. snapshot: STT 원본/사용자 저장본·revision·해시·소유 대상 ID 고정.
2. model: Harrier/공식 Qwen3.5 Q8_0 고정 revision·해시·CPU/local-only, 기존 llama.cpp 호환 실증.
3. boundaries: 문맥 복원·인접 의미·local depth·최소 구간 병합·Python 정확 소유 검증.
4. titles: 확정 ID별 공동 요청, 초과/누락 안전 분할, LLM 경계 변경 불가.
5. whole summary(추후): 실제 전체 저장 자막·긴 영상 임시 계층 압축·근거/한국어/금지 조건을 별도 설계·검증한다. 현재는 기본 접힌 표시 영역과 유효한 과거 summary 표시만 구현한다.
6. schema: 현재 v4 chapters_only·요약/키워드 미생성, v1/v2/v3 읽기·원본/수정 대본·기존 native/km101 JSON 계약 유지.
7. lifecycle: 단일 Worker·자동 요청·대기/실패/취소/재개·호환 경계/제목 checkpoint·자막 무손상.
8. UI/exports: 검수 영역의 목차 제목·이동 목록·기본 접힌 전체 요약 표시 구조·초안 보존·개별/일괄 JSON/ZIP. 새 요약 생성과 목차별 요약은 포함하지 않는다.
9. verification: 구조/실모델 Windows 검사와 사람 품질/장시간/실제 Rocky gate를 구분. [실제 결과](audit/HARRIER_QWEN35_20261023.md).
