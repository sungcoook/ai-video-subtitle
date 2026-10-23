# 방울자막 — Windows

## 자막 분석 (2026-10-23)

목차 경계는 **Harrier OSS v1 270M + Python**, 목차 제목과 영상 전체 요약은 **Qwen3.5-0.8B Q8_0**이 담당합니다. 목차별 요약 생성·표시는 제거했습니다. 자막·원본 ID/시간·검수·영상별 다운로드·자동 분석 순서는 유지합니다.
새 JSON은 schema v3이며 과거 v1/v2 읽기 호환을 유지합니다. 첫 시작에 모델을 자동 준비하고 분석 중에는 로컬 파일만 사용합니다.
Windows Python 167개 중 166 PASS/FFmpeg 1 SKIP, Chrome 38 PASS/JS 예외 0, Node 3 PASS입니다. 설계·설정은 [상세 설계](docs/HARRIER_QWEN35_DESIGN.md), 실제 성능과 한계는 [검증 보고서](docs/audit/HARRIER_QWEN35_20261023.md)를 따릅니다. 사람 품질·Rocky 검증은 미완료입니다.

이 저장소의 공식 프로젝트는 [`bangul-subtitle-windows/`](bangul-subtitle-windows/)입니다. Windows용 최신 실행·개발 소스, 테스트, 설치 명세와 정적 리소스를 이 경로에 모았습니다.

Windows에서 저장소 루트의 **`방울자막 실행.bat`**을 실행하면 필요한 Python 환경을 준비하고 방울자막을 엽니다. 설치·모델 준비와 기능 안내는 [Windows 실행 안내](bangul-subtitle-windows/README_WINDOWS.md)와 [배포 안내](bangul-subtitle-windows/README_DEPLOYMENT.md)를 확인하세요.

방울자막은 Faster Whisper Large-v3 Turbo로 음성을 인식하고, 자막 검수·편집·다운로드와 영상별 요약·목차 생성을 제공합니다. 브라우저 UI는 정적 HTML/CSS/JavaScript이며 별도 프런트엔드 빌드가 없습니다.

GitHub에는 모델 가중치, Python 가상환경, SQLite 실행 데이터베이스, 영상·음성 파일, 사전의 운영본을 포함하지 않습니다. 새 PC에서는 앱 안내에 따라 Python 환경과 모델을 별도로 준비해야 합니다.

현재 기능 사양과 실제 검증 범위는 [설계·검증 문서](docs/ENGINEERING.md), 유효한 후속 계획은 [NEXTSTEP.md](NEXTSTEP.md)와 [요약 구현 계획](AI_SUMMARY_IMPLEMENTATION_PLAN.md)에 기록합니다.

## 개발 검사

공식 앱 폴더에서 `requirements-test.txt`의 의존성을 준비하고 `python -B -m unittest discover -s tests -p "test_*.py" -v`를 실행합니다. 브라우저 검사와 현재 결과·한계는 [검증 안내](TEST_VALIDATION.md)를 따릅니다.

JavaScript의 순수 상태 계산 회귀는 공식 앱 폴더에서 `node --test tests/test_frontend_values.cjs`로 실행합니다. Node.js는 이 개발 검사에 사용하며 앱 실행에는 필요하지 않습니다.
