# 방울자막 — Windows

## 목차·전체 요약·키워드

목차 경계 신호는 Harrier OSS v1 270M, 목차 계획(구간 시작 발화 인용)·제목·소제목·구간 요약·전체 요약·키워드는 공용 Qwen3.5-4B Q4_K_M(llama.cpp CPU)이 만듭니다. 영상 한 개 단위로 자막 → 목차 → 전체 요약을 처리하며, 결과 JSON은 reference 결과 파일(km101)과 같은 형식으로 내려받습니다. 영어 번역 항목은 빈 값입니다. 생성문은 형식만 검사하므로 원문 대조가 필요합니다.

현재 설계와 검증 결과는 [ENGINEERING](docs/ENGINEERING.md) 7절·8절을 확인하세요. 이전 방식(Harrier 전역 DP 경계, 계층 요약)의 기록은 [docs/history](docs/history/INDEX.md)에 있습니다.

이 저장소의 공식 프로젝트는 [`bangul-subtitle-windows/`](bangul-subtitle-windows/)입니다. Windows용 최신 실행·개발 소스, 테스트, 설치 명세와 정적 리소스를 이 경로에 모았습니다.

Windows에서 저장소 루트의 **`방울자막 실행.bat`**을 실행하면 필요한 Python 환경을 준비하고 방울자막을 엽니다. 설치·모델 준비와 기능 안내는 [Windows 실행 안내](bangul-subtitle-windows/README_WINDOWS.md)와 [배포 안내](bangul-subtitle-windows/README_DEPLOYMENT.md)를 확인하세요.

방울자막은 Faster Whisper Small·Medium·Large 중 선택한 모델로 음성을 인식하고, 자막 검토·편집·다운로드와 영상별 목차 분할·제목 생성을 제공합니다. 기본 Large는 현재 사용 중인 Large-v3 Turbo이며 원래 Large-v3는 선택하지 않습니다. 브라우저 UI는 정적 HTML/CSS/JavaScript이며 별도 프런트엔드 빌드가 없습니다.

GitHub에는 모델 가중치, Python 가상환경, SQLite 실행 데이터베이스, 영상·음성 파일, 사전의 운영본을 포함하지 않습니다. 새 PC에서는 앱 안내에 따라 Python 환경과 모델을 별도로 준비해야 합니다.

현재 기능 사양과 실제 검증 범위, 예정 작업은 [설계·검증 문서](docs/ENGINEERING.md)에 기록합니다. 과거 계획서(NEXTSTEP, 요약 구현 계획)는 [docs/history](docs/history/INDEX.md)에 있습니다.

## 개발 검사

공식 앱 폴더에서 `requirements-test.txt`의 의존성을 준비하고 `python -B -m unittest discover -s tests -p "test_*.py" -v`를 실행합니다. 브라우저 검사와 현재 결과·한계는 [ENGINEERING 8절](docs/ENGINEERING.md)을 따릅니다.

JavaScript의 순수 상태 계산 회귀는 공식 앱 폴더에서 `node --test tests/test_frontend_values.cjs`로 실행합니다. Node.js는 이 개발 검사에 사용하며 앱 실행에는 필요하지 않습니다.
