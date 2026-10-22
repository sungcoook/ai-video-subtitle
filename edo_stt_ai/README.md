# edo_stt_ai

기존 방울자막 소스와 독립적으로 추가한 STT·영상 분석 소스 모음입니다.

- `water_STT/`: Python STT·분할·LLM 요약과 웹 인터페이스. 사용법은 `water_STT/USER_GUIDE.md`와 `water_STT.설치가이드.md`를 참고하세요.
- `stt-kwater-video-analysis-java(파이썬실행인터페이스)/`: Python 실행을 연동하는 Java 소스입니다.
- `요약 결과파일/` 및 `water_STT/results/`: 제공된 작은 JSON 결과 파일입니다.

영상·음성·자막 파일, 모델과 가중치, 가상환경, 실행 캐시·로그, ZIP 원본,
FFmpeg 실행 파일은 포함하지 않습니다. 모델·FFmpeg·Python 의존성은 실행 환경에서 별도로 준비해야 합니다.

실제 API 키·DB 접속 설정·AES 키는 업로드하지 않습니다. 기존 로컬 원본은 변경하지 않았습니다.
새로 내려받은 환경에서는 필요한 예제 파일을 복사하고 실제 값을 설정하세요.

1. `water_STT/settings.example.json` → `water_STT/settings.json`.
2. Java 연동을 쓴다면 Java 프로젝트의 `config/config.example.properties` → `config/config.properties`,
   `config/db.example.properties` → `config/db.properties`.
3. Java 프로젝트의 `src/daemon/com/util/SecurityAES256.java.example` → 같은 폴더의 `SecurityAES256.java`.
   예제 AES 키를 배포 환경의 키로 교체하세요.

이번 작업은 경량 소스 추가이며 기존 방울자막 구현·설정을 변경하지 않습니다.
Python 소스 34개의 구문과 JSON 파일 4개의 형식 검사를 통과했습니다.
업로드 파일의 크기·제외 목록·민감 설정 미포함과 로컬 원본 보존을 확인했습니다.
기존 소스의 후행 공백·혼합 들여쓰기는 유지했으며 `git diff --check`에는 해당 경고가 있습니다.
추론 모델 실행·Java 빌드·DB 접속은 이번 업로드 작업의 검증 범위에 포함하지 않습니다.
