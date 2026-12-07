# 테스트

앱 폴더(`bangul-subtitle-windows/`)에서 실행한다. 모델 가중치·실제 영상은 쓰지 않는다(가짜 모델·합성 영상).

| 종류 | 파일 | 실행 |
|---|---|---|
| Python unittest | `test_*.py` | `.venv\Scripts\python.exe -B -m unittest discover -s tests -p "test_*.py"` |
| JS 순수 로직 | `test_*.cjs` | `cd tests && npm test` (node:test) |
| 브라우저(Playwright) | `*.spec.cjs`, 설정 `playwright.config.cjs` | `cd tests && npx playwright test --project <design\|ui\|whitebox\|whitebox-frontend\|whitebox-batch>` |

한 번에: `scripts\test.ps1`(Windows) / `bash scripts/test.sh`(Linux) — unittest, node:test, ruff.

## Python 파일 분류

| 접두사 | 뜻 |
|---|---|
| `test_<모듈>` | 그 모듈의 단위·API 계약(예: `test_store`, `test_analysis_*`, `test_summary*`) |
| `test_whitebox_*` | 분기·경계·오류 경로를 조건별로 훑는 화이트박스 검사(`test_whitebox_core_*`는 코어 모듈 묶음) |
| `test_basis_*` | 다른 테스트가 전제하는 기본 분기(분할 방식 분기, 체크포인트 열기 등) |
| `test_*_contract`, `test_behavior_baseline` | 바이트 단위 기준 파일(`fixtures/*.json`)과 대조하는 회귀 계약. 출력 형식이 바뀌면 fixture 를 의도적으로 갱신한다 |
| `run_*.py` | 테스트가 아니라 수동 도구: 실제 모델 품질 측정(`run_analysis_quality`, `run_summary_quality`, `run_summary_cpu`, `run_analysis_smoke`), 수동 측정(`run_gpu_check` GPU 사용 확인, `run_pipeline_timing` 단계별 시간)과 Playwright 가 띄우는 합성 서버(`run_*_browser.py --serve`) |
| `summary_fixtures.py`, `support/` | 공용 fixture. `support/`: Playwright 서버 시작·종료(`server.cjs`), 브라우저 준비(`browser.cjs`), CSS 전환 끄기(`still-transitions.cjs`), 합성 서버 뼈대(`synthetic_server.py`), Store 준비(`store_fixtures.py`) |

## 브라우저 검사 조건

- `BANGUL_TEST_PYTHON`에 앱 `.venv`의 `python.exe` 경로를 지정한다(합성 서버가 그 Python 으로 뜬다).
- MP4 검사(`whitebox-batch`)는 libass 가 있는 FFmpeg 경로를 `SUBTITLE_FFMPEG`로 지정한다.
- 결과·스크린샷은 `.state/` 아래에 남고 Git 에서 제외된다. 합성 서버 작업 폴더(`.state/test-fixtures/`)는 서버를 멈출 때 지운다.
- 실제 영상 인식·목차·요약이 도는 동안에는 돌리지 않는다. CPU가 차면 `browser.close()`까지 수십 초로 늘어 시간 초과로 실패한다.
- `design` 프로젝트는 위치·크기·색을 고정하는 디자인 계약이다. 화면 코드를 바꾼 뒤에는 반드시 돌린다.
