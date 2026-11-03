# 과거 기술·설계 기록

이 폴더는 개발 결과보고서의 근거와 이전 설계를 보존합니다. **현재 실행 안내는 [README](../../README.md), 현재 사양과 예정 작업은 [ENGINEERING](../ENGINEERING.md)**입니다. 개인 요청 원문은 공식 문서 트리에 공개하지 않고 로컬에 보존합니다. 나머지 과거 기록도 새 작업 지시로 실행하거나 당시 테스트 수치를 현재 검증으로 해석하지 않습니다. 날짜는 기존 파일명/문서 표기를 보존했으며 파일 이동일을 새 개발 완료일로 기록하지 않았습니다.

| 문서 | 보존 이유 / 현재와의 차이 |
|---|---|
| [HARRIER_QWEN35_DESIGN.md](HARRIER_QWEN35_DESIGN.md) | 2026-10-27~31 목차 방식(Harrier 전역 DP 경계 + Qwen 제목만)과 계층 요약 설계. 2026-11-01 reference anchor 방식으로 교체되어 현재 사양이 아님 |
| [CHAPTER_BOUNDARY_ALIGNMENT_20261027.md](CHAPTER_BOUNDARY_ALIGNMENT_20261027.md) | DP 경계의 v6 자막 시작점 보정 원인·구현·검증. 보정 모듈은 2026-11-01에 삭제됨 |
| [CHAPTER_SUMMARY_20261026.md](CHAPTER_SUMMARY_20261026.md) | 목차별 내부 요약 → 계층 축약 요약 v7 설계와 실측. 2026-11-01 reference cascade 요약으로 교체됨 |
| [SPEC.md](SPEC.md) | 초기 요구사항/안전 원칙. React/Vite는 초기 제안이며 도입하지 않았음 |
| 과거 `README_before_cleanup.md`·`NEXTSTEP_before_cleanup.md` | 정리 전 README·NEXTSTEP 전문(각 200KB·88KB). 2026-11-03 삭제, Git 이력(커밋 ee20df6 이전)에 있음 |
| [validation/](validation/) | 2026-10-28~29 화면 재설계 때의 토큰·검증 JSON 덤프와 화이트박스 버튼 후보 목록(생성 스크립트는 삭제됨) |
| [experiments/](experiments/) | 2026-10-24~25 전체 요약 품질 실험의 패치·근거 JSON |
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

### 2026-11-02 코드 다이어트 1단계로 이동한 문서

폐기된 설계·완료된 계획·대체된 UI 안의 기록이다. 현재 사양은 ENGINEERING 이며, 아래 문서의 수치·절차를 현재 검증으로 읽지 않는다.

| 문서 | 보존 이유 / 현재와의 차이 |
|---|---|
| [NEXTSTEP.md](NEXTSTEP.md) | 2026-10-25 기준 후속 계획(0.8B 제목·4B 직접 요약 전제). 예정 작업은 ENGINEERING 9절 |
| [TEST_VALIDATION.md](TEST_VALIDATION.md) | 2026-10-23 검증 안내(전역 DP·0.8B 시절 테스트 수). 현재 검증은 ENGINEERING 8절 |
| [AI_SUMMARY_IMPLEMENTATION_PLAN.md](AI_SUMMARY_IMPLEMENTATION_PLAN.md) | 2026-10-24 요약 구현 계획(DP·0.8B·v4) |
| [AI_SUMMARY_STAGE_DESIGN.md](AI_SUMMARY_STAGE_DESIGN.md) | ENGINEERING 7절의 요약본(중복). 7절이 정본 |
| [BANGUL_PIPELINE_ANALYSIS_20261101.md](BANGUL_PIPELINE_ANALYSIS_20261101.md) | reference 이식 전 방울자막 목차·요약 구현과 테스트 기준선. 삭제된 DP·보정·제목 모듈 설명 |
| [PORT_GAP_ANALYSIS_20261101.md](PORT_GAP_ANALYSIS_20261101.md) | reference 이식 결정 목록·단계 매핑·제약 차이. 이식은 2026-11-01 완료 |
| [FILE_AUDIT.md](FILE_AUDIT.md) | 2026-10-19 파일 감사 |
| [SUBTITLE_REVIEW_LAYOUT_PLAN.md](SUBTITLE_REVIEW_LAYOUT_PLAN.md) | 검토 화면 배치 계획(링크 없던 고아 문서) |
| [SEGMENTATION_FRAGMENTATION_20261026.md](SEGMENTATION_FRAGMENTATION_20261026.md) | 과분할 원인 조사. 현행 사양은 SEGMENTATION_REPAIR_20261026 |
| [QWEN4B_SUMMARY_EXPERIMENT_20261025.md](QWEN4B_SUMMARY_EXPERIMENT_20261025.md) | 4B vs 0.8B 요약 실험 |
| [QWEN4B_SUMMARY_INTEGRATION_20261025.md](QWEN4B_SUMMARY_INTEGRATION_20261025.md) | 4B 직접 요약 통합(현재는 cascade 요약) |
| [SUMMARY_CONDITION_FIX_20261025.md](SUMMARY_CONDITION_FIX_20261025.md) | 금지 조건 오탐 수정. 해당 검증기는 삭제됨 |
| [SUMMARY_FAILURE_PLAN_20261024.md](SUMMARY_FAILURE_PLAN_20261024.md) | 요약 실패 대응 계획 |
| [WHOLE_SUMMARY_RECOVERY_PLAN_20261025.md](WHOLE_SUMMARY_RECOVERY_PLAN_20261025.md) | v4 원문 선택 요약 복구 계획 |
| [NEUTRAL_BLACK_BLUE_20261029.md](NEUTRAL_BLACK_BLUE_20261029.md) | 첫 검정·파랑 색상 안. 이후 안으로 대체됨 |
| [THEME_POLISH_20261029.md](THEME_POLISH_20261029.md) | 테마 다듬기. 현행은 CONTROL_POLISH_20261029 |
| [SIDEBAR_STATUS_20261029.md](SIDEBAR_STATUS_20261029.md) | 사이드바 상태 표시. 현행은 WORKFLOW_STATUS_20261029 |
| [UI_REFINEMENTS_20261029.md](UI_REFINEMENTS_20261029.md) | 편집·패널 세부 조정 기록 |
| [WEB_DESIGN_BLUE_WHITE_20261028.md](WEB_DESIGN_BLUE_WHITE_20261028.md) | 파랑·흰색 팔레트 안 |
| [WEB_DESIGN_HARMONY_20261028.md](WEB_DESIGN_HARMONY_20261028.md) | 배치 구조 안 |
| [WEB_DESIGN_THEMES_20261028.md](WEB_DESIGN_THEMES_20261028.md) | 테마 전환 안 |
| [WEB_DESIGN_VALIDATION_20261028.md](WEB_DESIGN_VALIDATION_20261028.md) | 재설계 검증 기록 |
| [SUBTITLE_COMPARISON_FIX_20261029.md](SUBTITLE_COMPARISON_FIX_20261029.md) | 병합 뒤 비교 화면 버그 수정 기록 |
| [TWO_VIDEO_E2E_20261026.md](TWO_VIDEO_E2E_20261026.md) | anchor 방식 이전 파이프라인의 두 영상 E2E |
| [MODELS_before_refactoring.md](MODELS_before_refactoring.md) | 리팩터링 전 모델 문서. 현행은 ../MODELS.md |
| [TEST_VALIDATION_before_refactoring.md](TEST_VALIDATION_before_refactoring.md) | 리팩터링 전 테스트 문서 |
| [audit/RELEASE_6_5_20261020.md](audit/RELEASE_6_5_20261020.md) | 릴리스 감사(증거 JSON 동봉) |
| [audit/INTEGRITY_AUDIT_before_canonical.md](audit/INTEGRITY_AUDIT_before_canonical.md) | 2026-10-19 무결성 감사 |
| [audit/CHAPTERS_ONLY_20261023.md](audit/CHAPTERS_ONLY_20261023.md) | 목차만 생성 검사 |
| [audit/HARRIER_QWEN35_20261023.md](audit/HARRIER_QWEN35_20261023.md) | DP 경계·0.8B 제목 감사(JSON 동봉) |
| [audit/WHOLE_SUMMARY_20261024.md](audit/WHOLE_SUMMARY_20261024.md) | 0.8B 전체 요약 감사(CPU JSON 동봉) |
| [audit/WHOLE_SUMMARY_RECOVERY_20261025.md](audit/WHOLE_SUMMARY_RECOVERY_20261025.md) | v4 복구 감사 |
| [audit/SUMMARY_QUALITY_CANDIDATE_20261025.md](audit/SUMMARY_QUALITY_CANDIDATE_20261025.md) | 탈락한 요약 후보 기록 |

이동된 문서의 클릭 가능한 로컬 파일 링크는 새 위치 기준으로 조정했습니다. 본문 코드 블록의 개인 PC 경로는 환경변수 표기로 일반화했으며 실험 산출물은 새 clone에 포함하지 않습니다. 두 `*_before_cleanup.md`의 정리 이전 미커밋 차이는 이력 사본의 미커밋 변경으로 보존하고, 이번 정리 커밋에는 당시 HEAD 내용만 반영합니다.
