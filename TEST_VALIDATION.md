# Windows 공식 앱 검증

## 자막 분석 기본 모델 (2026-10-23)

사용자 선택에 따라 요약·목차·제목 분석은 **Qwen3-0.6B Q8_0**을 기본으로 사용한다. Whisper Turbo 음성 인식은 그대로다.
기존 4B 가중치·저장 결과는 보존하며, 이전 분석은 설정 변경으로 갱신이 필요하다.
전체 unittest 162개 중 161 PASS/1 SKIP, 실제 합성 분석·native JSON·km101·ZIP 검사를 통과했다.
정식 의미 품질·속도 우위 판정은 미검증이다. [현재 모델과 검증](docs/ENGINEERING.md#13-자막-분석-기본-모델-교체)을 따른다.


현재 기준은 `bangul-subtitle-windows/`다. 과거 루트 구현·Small 모델 검사 기록은 [원문 보존](docs/history/TEST_VALIDATION_before_refactoring.md)에서 확인한다. 해당 과거 수치를 현재 통과 수에 합산하지 않는다.

## 재현

Windows Python 3.12 x64 환경에서 공식 앱 폴더로 이동한다. 운영 환경과 분리된 테스트 환경 사용을 권장한다.

```powershell
python -m pip install -r requirements-test.txt
python -B -m unittest discover -s tests -p "test_*.py" -v
node --test tests/test_frontend_values.cjs
python -B tests/run_analysis_browser.py
python -B tests/run_review_browser.py
python -B tests/run_waveform_browser.py
```

브라우저 검사는 별도 headless Chrome 프로필과 임시 서버·합성 영상만 사용한다. Chrome 기본 설치 경로가 필요하며 CDP 클라이언트는 `tests/support/`에 포함한다. 운영 앱을 종료하지 않는다.

## 현재 확인 결과

- 전체 unittest **158개: 157 PASS/1 SKIP**, 실패 0. 시작 기준선은 127개 중 126 PASS/1 SKIP였다.
- 초기 브라우저 기준선: 분석 38·검수 69·파형 36개 통과, JS 예외 0. 후속 단계별 재검사는 [현재 범위](docs/REFACTORING.md)를 따른다.
- 변경 전 synthetic fixture로 자막 파일 바이트·BOM/줄바꿈·오류·파일명·경로 등록/요청 스키마·과거 모델 이력을 고정한다.
- Python 3.12.10, FastAPI 0.143.0, Pydantic 2.14.1, faster-whisper 1.2.1, CTranslate2 4.8.3, httpx 0.28.1 환경이다. 기존 `.venv`와 Git 제외 `.state/testdeps`를 사용했으며 운영 패키지는 변경하지 않았다.
- FFmpeg/libass 실행 파일이 없어 실제 MP4 렌더 검사는 스킵했다. 편집·자막 출력은 FFmpeg 없이 별도 실행한다.
- 실제 음성 인식/LLM 품질·장시간 자원·실제 Chrome 94·Rocky Linux·새 PC 전체 설치 합격을 의미하지 않는다.

JavaScript 순수 계산 검사는 Node 3개 테스트에서 변경 전 19개 사례를 비교한다. Node.js는 개발 검사에만 필요하다.

초기 합격 이후 UI 분리 버전의 최종 파형 브라우저 검사에서는 프레임 단조 증가 항목이 실패했다. 제품 UI 분리는 되돌렸으며, 실패 시도와 시작 기준에서도 재현되는 시각 경계 조건은 [검증 기록](docs/REFACTORING.md)에 남긴다. 최종 범위의 통과 결과와 이 미수정 기존 문제를 구분한다.

## 최종 소스 검증 (2026-10-23)

`b46a833`의 추적 파일만 새 폴더로 추출해 unittest **158개 중 157 PASS/1 SKIP**,
Node **3 PASS**, Chrome 분석 **38**·검수 **69**·파형 **36**개 PASS/JS 예외 0을 확인했다.
Python 73개·frontend JavaScript 14개 구문 검사와 소스 체크섬 134개도 통과했다.
운영 실행본의 소스 135개 해시 일치와 backend import 경로를 확인했고, 서버 수명주기는 시작하지 않았다.
원래 frontend 전체 파일은 시작 기준과 바이트가 같다. 앞서 관측한 파형 실패와 기존 시각 경계 문제는
해결 완료로 간주하지 않는다. [단계별 변경 파일·실패 기록·검증 한계](docs/REFACTORING.md)를 함께 확인한다.

분석 Chrome 검사는 두 시도 모두 화면 단언 38개 PASS·JavaScript 예외 0 이후 검사 전용 Chrome 종료 대기 시간이 초과되어 임시 서버 정리에서 종료 코드 1이었다. 이를 스크립트 전체 통과로 집계하지 않는다. 해당 격리 프로세스만 회수했으며 제품 UI·검사 기준은 바꾸지 않았다. 모델 교체의 전체 unittest와 실제 모델 분석/내보내기 검사는 별도로 통과했다.
