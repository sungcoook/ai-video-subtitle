# 방울자막 — Windows

## 목차·전체 요약 (2026-10-24)

목차 경계는 **Harrier OSS v1 270M + Python 전역 DP**, 목차 제목과 전체 요약은 **Qwen3.5-0.8B Q8_0**이 담당합니다. 신규 영상은 자막 생성 후 같은 작업 큐에서 자동 분석합니다. 전체 요약은 목차 제목이 아닌 실제 전체 저장 자막을 읽으며, 긴 입력은 중요한 원문 문장을 선택해 압축한 뒤 종합합니다. 목차별 요약·키워드는 만들지 않습니다.

AI 분석 탭은 자막 검수에 통합했습니다. 상단 전체 요약은 기본 접힘이며 대기·작성·실패/재시도·취소·갱신 필요를 표시합니다. 요약을 접으면 이전 검수 위치로 돌아갑니다. 저장 자막이 바뀌면 이전 요약을 현재 결과로 표시하지 않습니다. 기존 영상 전체를 자동 재처리하지 않으며 아직 요약이 없는 과거 영상은 전체 요약 생성 버튼으로 요청할 수 있습니다.

기존 목차 native JSON(schema_version=4/chapters_only)·km101·TXT·ZIP 형식과 자막 편집/다운로드를 유지합니다. 새 전체 요약은 별도 API/저장으로 제공하며 파일 다운로드는 추후 작업입니다. v1/v2/v3 결과 읽기 호환도 유지합니다.

현재 설계·검증 범위는 [ENGINEERING](docs/ENGINEERING.md), 실제 CPU 관측·품질 한계는 [전체 요약 보고서](docs/audit/WHOLE_SUMMARY_20261024.md)를 따릅니다. 실제 다양한 영상의 사람 품질 평가·Rocky Linux는 미검증입니다.


이 저장소의 공식 프로젝트는 [`bangul-subtitle-windows/`](bangul-subtitle-windows/)입니다. Windows용 최신 실행·개발 소스, 테스트, 설치 명세와 정적 리소스를 이 경로에 모았습니다.

Windows에서 저장소 루트의 **`방울자막 실행.bat`**을 실행하면 필요한 Python 환경을 준비하고 방울자막을 엽니다. 설치·모델 준비와 기능 안내는 [Windows 실행 안내](bangul-subtitle-windows/README_WINDOWS.md)와 [배포 안내](bangul-subtitle-windows/README_DEPLOYMENT.md)를 확인하세요.

방울자막은 Faster Whisper Large-v3 Turbo로 음성을 인식하고, 자막 검수·편집·다운로드와 영상별 목차 분할·제목 생성을 제공합니다. 브라우저 UI는 정적 HTML/CSS/JavaScript이며 별도 프런트엔드 빌드가 없습니다.

GitHub에는 모델 가중치, Python 가상환경, SQLite 실행 데이터베이스, 영상·음성 파일, 사전의 운영본을 포함하지 않습니다. 새 PC에서는 앱 안내에 따라 Python 환경과 모델을 별도로 준비해야 합니다.

현재 기능 사양과 실제 검증 범위는 [설계·검증 문서](docs/ENGINEERING.md), 유효한 후속 계획은 [NEXTSTEP.md](NEXTSTEP.md)와 [요약 구현 계획](AI_SUMMARY_IMPLEMENTATION_PLAN.md)에 기록합니다.

## 개발 검사

공식 앱 폴더에서 `requirements-test.txt`의 의존성을 준비하고 `python -B -m unittest discover -s tests -p "test_*.py" -v`를 실행합니다. 브라우저 검사와 현재 결과·한계는 [검증 안내](TEST_VALIDATION.md)를 따릅니다.

JavaScript의 순수 상태 계산 회귀는 공식 앱 폴더에서 `node --test tests/test_frontend_values.cjs`로 실행합니다. Node.js는 이 개발 검사에 사용하며 앱 실행에는 필요하지 않습니다.
