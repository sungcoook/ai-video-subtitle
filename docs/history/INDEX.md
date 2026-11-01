# 과거 기술·설계 기록

이 폴더는 개발 결과보고서의 근거와 이전 설계를 보존합니다. **현재 실행 안내는 [README](../../README.md), 앞으로 할 일은 [NEXTSTEP](../../NEXTSTEP.md)**입니다. 개인 요청 원문은 공식 문서 트리에 공개하지 않고 로컬에 보존합니다. 나머지 과거 기록도 새 작업 지시로 실행하거나 당시 테스트 수치를 현재 검증으로 해석하지 않습니다. 날짜는 기존 파일명/문서 표기를 보존했으며 파일 이동일을 새 개발 완료일로 기록하지 않았습니다.

| 문서 | 보존 이유 / 현재와의 차이 |
|---|---|
| [HARRIER_QWEN35_DESIGN.md](HARRIER_QWEN35_DESIGN.md) | 2026-10-27~31 목차 방식(Harrier 전역 DP 경계 + Qwen 제목만)과 계층 요약 설계. 2026-11-01 reference anchor 방식으로 교체되어 현재 사양이 아님 |
| [CHAPTER_BOUNDARY_ALIGNMENT_20261027.md](CHAPTER_BOUNDARY_ALIGNMENT_20261027.md) | DP 경계의 v6 자막 시작점 보정 원인·구현·검증. 보정 모듈은 2026-11-01에 삭제됨 |
| [CHAPTER_SUMMARY_20261026.md](CHAPTER_SUMMARY_20261026.md) | 목차별 내부 요약 → 계층 축약 요약 v7 설계와 실측. 2026-11-01 reference cascade 요약으로 교체됨 |
| [README_before_cleanup.md](README_before_cleanup.md) | 정리 전 상세 기술 설명 전체. Netflix 공식 근거, 알고리즘 상수·실험·안정성·Chrome 조사 유지. 앞부분과 후속 절이 다른 시기의 상태일 수 있음 |
| [NEXTSTEP_before_cleanup.md](NEXTSTEP_before_cleanup.md) | 구현 프롬프트·퇴근/재개 기록 전체. 이미 구현한 구간 편집·CC·체크포인트를 미구현으로 적은 과거 계획은 현재 지시가 아님 |
| [SPEC.md](SPEC.md) | 초기 요구사항/안전 원칙. React/Vite는 초기 제안이며 도입하지 않았음 |
| 과거 `MANUAL.md` | 구 저장소의 backend/frontend/tests 목록과 개발 PC 환경 인벤토리를 담아 공식 트리에서 제외. 기존 로컬 파일과 이전 Git 이력에 보존 |
| [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md) | 누적 개발 이력, 당시 결과와 중단 지점. 현재 진행표는 NEXTSTEP |
| [DEPLOYMENT.md](DEPLOYMENT.md) | 기존 모델 준비/반입 정보. Kiwi 검수와 한국어 Turbo 안내는 과거 이력이며 현재 운영 절차 아님. 최신 오프라인/Linux/Podman 조건은 README |
| [KOREAN_REVIEW.md](KOREAN_REVIEW.md) | Kiwi 검수→사전 전용→CSV 이전 과정과 오탐 원인. 현재 맞춤법 자동 교정은 비활성, 운영은 incorrect/correct CSV |
| [CHANGE_REPORT_20261013.md](CHANGE_REPORT_20261013.md) | 브랜드·시간 단위 도입 이유·초기 검증. 신규 UI는 현재 자동/적응형/5초/10초 |
| [CHANGE_REPORT_FOUR_FORMATS_20261013.md](CHANGE_REPORT_FOUR_FORMATS_20261013.md) | 공통 데이터·SMI/인코딩·파일 일치성의 기술 근거. 당시 '시간 편집 없음'은 현재와 다름 |
| [DESIGN_COMPLETION_20261013.md](DESIGN_COMPLETION_20261013.md) | 로컬 글꼴·색상 역할·UI 변경과 시험 기록 |
| [VIDEO_REVIEW_COMPLETION_20261013.md](VIDEO_REVIEW_COMPLETION_20261013.md) | 재생·시간 이동·CC·Range·따라가기 선택 근거 |
| [DEEP_AUDIT_20261013.md](DEEP_AUDIT_20261013.md) | 영상 검수 및 확장 도구 충돌 당시 조사 |
| [PROGRESS_UI_CHANGE_20261013.md](PROGRESS_UI_CHANGE_20261013.md) | 정수 진행률·실제 처리 단계 안내 배경 |
| [KOREAN_TURBO_CHANGE_20261013.md](KOREAN_TURBO_CHANGE_20261013.md) | 보관 한국어 모델의 해시·누락 조사·실험 근거. 신규 Turbo 모델 설명으로 사용 금지 |
| [BATCH_DOWNLOAD_CHANGE_20261014.md](BATCH_DOWNLOAD_CHANGE_20261014.md) | ZIP snapshot·버전·lease·임시 정리의 상세 근거 |
| [BATCH_DOWNLOAD_UI_20261014.md](BATCH_DOWNLOAD_UI_20261014.md) | 일괄 버튼 위치/표시 조건 변경 이유와 당시 화면 검증 |

이동된 문서의 클릭 가능한 로컬 파일 링크는 새 위치 기준으로 조정했습니다. 본문 코드 블록의 개인 PC 경로는 환경변수 표기로 일반화했으며 실험 산출물은 새 clone에 포함하지 않습니다. 두 `*_before_cleanup.md`의 정리 이전 미커밋 차이는 이력 사본의 미커밋 변경으로 보존하고, 이번 정리 커밋에는 당시 HEAD 내용만 반영합니다.
