# 방울자막 — Windows

## 목차 전용 AI 분석 (2026-10-23)

목차 경계는 **Harrier OSS v1 270M + Python 전역 DP**, 각 목차 제목은 **Qwen3.5-0.8B Q8_0**이 담당합니다. 현재는 목차 분할·제목·원문 시간 탐색만 제공합니다. 새 전체 요약·구간 요약·키워드는 생성하지 않으며 전체 요약 생성은 추후 별도 구현합니다. AI 분석 탭은 자막 검수에 통합했습니다. 목차 제목을 해당 자막 앞에 표시하고, 상단 목차 버튼으로 이동 목록을 엽니다. 전체 요약은 기본 접힌 표시 영역만 마련했으며 유효한 과거 저장 요약이 있을 때만 보여줍니다. 요약·목차·자막은 같은 영역에서 스크롤하고, 요약을 접으면 검수 위치로 돌아갑니다. 기존 JSON 다운로드 형식과 편집 기능을 유지합니다.
새 native JSON은 schema_version=4, analysis_kind=chapters_only입니다. summary·summary_evidence·keywords·fact_coverage를 생략하며 빈 요약으로 위장하지 않습니다. 기존 v1/v2/v3 저장 결과는 읽기 호환으로 보존하고, 이전 설정 결과는 명시적으로 갱신합니다.
목차 파이프라인 검사 당시 전체 Windows unittest 171개 중 170 PASS/FFmpeg 1 SKIP(50.964초)를 확인했습니다. 이번 화면 통합은 분석 계약 106 PASS, Chrome 분석 60 PASS·검수 69 PASS/JS 예외 0, Node 3 PASS입니다. 이후 잘린 발화의 제목 발췌 제외를 포함한 목차 전용 회귀 5개를 별도로 통과했습니다. 다양한 영상의 제목·경계 품질과 Rocky 운영 검증은 미완료입니다.
설계는 [상세 설계](docs/HARRIER_QWEN35_DESIGN.md), 통합 검수의 판단 근거·검증은 [설계·검증 문서](docs/ENGINEERING.md), 파이프라인 검증은 [목차 전용 보고서](docs/audit/CHAPTERS_ONLY_20261023.md)를 따릅니다.


이 저장소의 공식 프로젝트는 [`bangul-subtitle-windows/`](bangul-subtitle-windows/)입니다. Windows용 최신 실행·개발 소스, 테스트, 설치 명세와 정적 리소스를 이 경로에 모았습니다.

Windows에서 저장소 루트의 **`방울자막 실행.bat`**을 실행하면 필요한 Python 환경을 준비하고 방울자막을 엽니다. 설치·모델 준비와 기능 안내는 [Windows 실행 안내](bangul-subtitle-windows/README_WINDOWS.md)와 [배포 안내](bangul-subtitle-windows/README_DEPLOYMENT.md)를 확인하세요.

방울자막은 Faster Whisper Large-v3 Turbo로 음성을 인식하고, 자막 검수·편집·다운로드와 영상별 목차 분할·제목 생성을 제공합니다. 브라우저 UI는 정적 HTML/CSS/JavaScript이며 별도 프런트엔드 빌드가 없습니다.

GitHub에는 모델 가중치, Python 가상환경, SQLite 실행 데이터베이스, 영상·음성 파일, 사전의 운영본을 포함하지 않습니다. 새 PC에서는 앱 안내에 따라 Python 환경과 모델을 별도로 준비해야 합니다.

현재 기능 사양과 실제 검증 범위는 [설계·검증 문서](docs/ENGINEERING.md), 유효한 후속 계획은 [NEXTSTEP.md](NEXTSTEP.md)와 [요약 구현 계획](AI_SUMMARY_IMPLEMENTATION_PLAN.md)에 기록합니다.

## 개발 검사

공식 앱 폴더에서 `requirements-test.txt`의 의존성을 준비하고 `python -B -m unittest discover -s tests -p "test_*.py" -v`를 실행합니다. 브라우저 검사와 현재 결과·한계는 [검증 안내](TEST_VALIDATION.md)를 따릅니다.

JavaScript의 순수 상태 계산 회귀는 공식 앱 폴더에서 `node --test tests/test_frontend_values.cjs`로 실행합니다. Node.js는 이 개발 검사에 사용하며 앱 실행에는 필요하지 않습니다.
