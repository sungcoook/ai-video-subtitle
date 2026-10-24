# 방울자막 — Windows

## 목차·전체 요약 (2026-10-25)

목차 경계는 **Harrier OSS v1 270M + Python**, 목차 제목과 전체 요약의 원문 선택은 **Qwen3.5-0.8B Q8_0**이 담당합니다. 영상마다 자막 추론 → 목차 → 제목 → 전체 요약 후 다음 영상을 처리합니다. 목록의 완료 건수는 현재 저장 버전의 결과가 모두 준비된 영상만 포함합니다. 자막은 후속 분석 중에도 검수·다운로드할 수 있습니다.

전체 요약은 모든 목차의 제목과 실제 자막을 이용합니다. Qwen이 목차별 핵심 원문과 주제구를 선택하고 Python이 원문을 보존하며 **3~10문장의 한 문단**으로 구성합니다. 원문 밖 효과/관계의 자유 생성과 주제 누락을 줄이기 위한 방식이며 목차별 요약은 만들지 않습니다. 명사만 나열돼 사실을 확인하기 어려운 목차는 검수를 요청합니다. 문장부호 없는 정상 발화는 지원합니다.

자막 검수 상단의 전체 요약은 기본 접힘이며 실패/재시도·취소·갱신 상태를 표시합니다. 자막이나 제목이 바뀌면 이전 요약을 현재 결과로 표시하지 않습니다. 기존 목차 JSON(v4/chapters_only)·km101·TXT/VTT/ZIP·과거 결과 읽기를 유지합니다. 전체 요약은 별도 API/저장(schema_version=1)이며 새 요약 파일 다운로드는 후속 작업입니다.

Windows 최종 테스트 **223개 중 222 통과·FFmpeg1 건너뜀**, Chrome67·Node4 통과. 실제 실패 입력은6문장·약16.9초·Qwen1회로 생성됐습니다. 공개6조건 생성과 불완전 명사 입력1개 안전 거부를 구분해 기록했습니다. 다양한 영상의 사람 평가·전체 앱 RAM·Rocky Linux는 미검증입니다. **실행 중인 서버는 재시작 후 적용됩니다.**

현재 사양은 [ENGINEERING](docs/ENGINEERING.md), 변경 이유·기각한 복원 실험·원시 측정과 한계는 [복구 검증 보고서](docs/audit/WHOLE_SUMMARY_RECOVERY_20261025.md)에 기록했습니다.


이 저장소의 공식 프로젝트는 [`bangul-subtitle-windows/`](bangul-subtitle-windows/)입니다. Windows용 최신 실행·개발 소스, 테스트, 설치 명세와 정적 리소스를 이 경로에 모았습니다.

Windows에서 저장소 루트의 **`방울자막 실행.bat`**을 실행하면 필요한 Python 환경을 준비하고 방울자막을 엽니다. 설치·모델 준비와 기능 안내는 [Windows 실행 안내](bangul-subtitle-windows/README_WINDOWS.md)와 [배포 안내](bangul-subtitle-windows/README_DEPLOYMENT.md)를 확인하세요.

방울자막은 Faster Whisper Large-v3 Turbo로 음성을 인식하고, 자막 검수·편집·다운로드와 영상별 목차 분할·제목 생성을 제공합니다. 브라우저 UI는 정적 HTML/CSS/JavaScript이며 별도 프런트엔드 빌드가 없습니다.

GitHub에는 모델 가중치, Python 가상환경, SQLite 실행 데이터베이스, 영상·음성 파일, 사전의 운영본을 포함하지 않습니다. 새 PC에서는 앱 안내에 따라 Python 환경과 모델을 별도로 준비해야 합니다.

현재 기능 사양과 실제 검증 범위는 [설계·검증 문서](docs/ENGINEERING.md), 유효한 후속 계획은 [NEXTSTEP.md](NEXTSTEP.md)와 [요약 구현 계획](AI_SUMMARY_IMPLEMENTATION_PLAN.md)에 기록합니다.

## 개발 검사

공식 앱 폴더에서 `requirements-test.txt`의 의존성을 준비하고 `python -B -m unittest discover -s tests -p "test_*.py" -v`를 실행합니다. 브라우저 검사와 현재 결과·한계는 [검증 안내](TEST_VALIDATION.md)를 따릅니다.

JavaScript의 순수 상태 계산 회귀는 공식 앱 폴더에서 `node --test tests/test_frontend_values.cjs`로 실행합니다. Node.js는 이 개발 검사에 사용하며 앱 실행에는 필요하지 않습니다.
