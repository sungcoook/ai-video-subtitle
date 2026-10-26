# 방울자막 — Windows

## 목차·전체 요약 (2026-10-26)

목차 경계는 Harrier OSS v1 270M + Python, 목차 제목과 전체 요약은 공용 Qwen3.5-4B Q4_K_M을 사용합니다. 영상별로 자막→목차→제목→전체 요약을 처리하며 같은 Qwen 프로세스로 모든 목차의 내부 요약을 만든 뒤 영상 전체 요약으로 종합합니다. 긴 입력은 원문과 목차 순서를 보존해 단계적으로 합칩니다.

최종 결과는 한국어3~10문장 한 문단을 목표로 합니다. 숫자·조건·문장수·어휘 일치 등의 내용 검증으로 생성문을 거부하거나 자동 보완하지 않습니다. 응답 구조·빈 결과·모델/통신·문맥·저장·취소 상태는 확인합니다. 내부 압축의 누락과 원문 밖 생성 가능성은 남아 원문 대조가 필요합니다.

기존 전체 요약 UI와 API/저장(schema_version=1), 목차 JSON(v4/chapters_only)·km101·TXT/VTT/ZIP과 취소·재시도를 유지합니다. 내부 목차 요약은 checkpoint에만 보관하며 자막·목차·설정이 달라지면 재사용하지 않습니다. 코드 변경은 서버 재시작 후 적용됩니다.

현재 설계와 실제 검사·적용 결과는 [ENGINEERING](docs/ENGINEERING.md)과 [목차별 요약 v7 보고서](docs/CHAPTER_SUMMARY_20261026.md)를 확인하세요. 다양한 영상의 의미 품질과 Rocky Linux 실제 실행은 별도 검증 대상입니다.

이 저장소의 공식 프로젝트는 [`bangul-subtitle-windows/`](bangul-subtitle-windows/)입니다. Windows용 최신 실행·개발 소스, 테스트, 설치 명세와 정적 리소스를 이 경로에 모았습니다.

Windows에서 저장소 루트의 **`방울자막 실행.bat`**을 실행하면 필요한 Python 환경을 준비하고 방울자막을 엽니다. 설치·모델 준비와 기능 안내는 [Windows 실행 안내](bangul-subtitle-windows/README_WINDOWS.md)와 [배포 안내](bangul-subtitle-windows/README_DEPLOYMENT.md)를 확인하세요.

방울자막은 Faster Whisper Small·Medium·Large 중 선택한 모델로 음성을 인식하고, 자막 검토·편집·다운로드와 영상별 목차 분할·제목 생성을 제공합니다. 기본 Large는 현재 사용 중인 Large-v3 Turbo이며 원래 Large-v3는 선택하지 않습니다. 브라우저 UI는 정적 HTML/CSS/JavaScript이며 별도 프런트엔드 빌드가 없습니다.

GitHub에는 모델 가중치, Python 가상환경, SQLite 실행 데이터베이스, 영상·음성 파일, 사전의 운영본을 포함하지 않습니다. 새 PC에서는 앱 안내에 따라 Python 환경과 모델을 별도로 준비해야 합니다.

현재 기능 사양과 실제 검증 범위는 [설계·검증 문서](docs/ENGINEERING.md), 유효한 후속 계획은 [NEXTSTEP.md](NEXTSTEP.md)와 [요약 구현 계획](AI_SUMMARY_IMPLEMENTATION_PLAN.md)에 기록합니다.

## 개발 검사

공식 앱 폴더에서 `requirements-test.txt`의 의존성을 준비하고 `python -B -m unittest discover -s tests -p "test_*.py" -v`를 실행합니다. 브라우저 검사와 현재 결과·한계는 [검증 안내](TEST_VALIDATION.md)를 따릅니다.

JavaScript의 순수 상태 계산 회귀는 공식 앱 폴더에서 `node --test tests/test_frontend_values.cjs`로 실행합니다. Node.js는 이 개발 검사에 사용하며 앱 실행에는 필요하지 않습니다.
