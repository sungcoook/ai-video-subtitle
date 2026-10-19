# 파일 감사 및 정리 근거 — 2026-10-19

## 범위와 판단 방법

시작 브랜치 main, HEAD `069a625`. tracked 파일 목록, 루트 문서 18개의 내용/제목/링크, backend 전체 모듈의 함수·import, frontend HTML의 리소스 참조, 테스트의 fixture·스크립트 참조, `.gitignore`, requirements, 모델/FFmpeg 설정을 확인했다. Git 제외 모델·영상·백업·참조 자료의 본문을 문서에 복사하지 않았다. 라이브 `/api/config`는 읽기 전용 HTTP 200/Worker ready였다.

현재 루트에는 서로 다른 시점의 실행 안내와 완료 보고가 섞여 있었다. 일부 문서의 Kiwi 자동 검수, 한국어 Turbo 활성화, 3/7초 신규 옵션, 시간 편집 미지원, NEXT_STEPS 경로는 현재와 달랐다. 이력 자체는 유효하므로 지우지 않고 현재 문서와 분리했다. 과거 모델/분할/코드의 존재만으로 폐기된 기능이라고 판단하지 않았다.

## 분류

| 분류 | 대상 | 근거·처리 |
|---|---|---|
| 필수 | `backend/app/*.py`, `backend/__init__.py` | main→Store/Worker→체크포인트·분할·출력·검수 호출. 파일명만으로 삭제하지 않음 |
| 필수 | HTML에서 연결한 frontend JS/CSS·로컬 Pretendard/라이선스·브랜드 PNG | FastAPI `/assets`가 제공. source 대소문자·MIME 테스트와 실제 Chrome 요청 확인. 디자인 파일은 역할별 cascade라 중복으로 간주하지 않음 |
| 필수/별도 반입 | 실제 CSV, 운영 DB/업로드/출력, 모델, FFmpeg | 서비스·사용자 데이터. Git 제외/미추적이어도 삭제 금지. CSV는 이번에도 staging 제외 |
| 보존 | `tests/` 전체와 `scripts/cdp.py` | 단위·API·브라우저·모델·누락 조사 근거. 일부는 과거 UI 대상이므로 현재 통과 보장과 구분 |
| 보존 | `scripts/prepare_resources.py` | 승인된 모델/Windows FFmpeg 준비 도구. 앱의 자동 실행 경로는 아님. Linux 배포 도구라고 기록하지 않음 |
| 보존 | requirements 2개·`backend/environment-lock.txt` | 운영/검사 설치와 환경 기록. lock은 플랫폼/로컬 경로 종속이라 Linux 설치용으로 쓰지 않음 |
| 보존 | `sentence_segmentation.py`, 한국어 Turbo 호환 코드 | 과거 저장 설정/작업 재시도와 일부 테스트가 사용. 새 UI에 없다는 이유로 삭제하지 않음 |
| 보존 | `backend/dictionaries/korean_terms.json` | CSV 이행 전 원자료. 운영은 CSV지만 사용자 사전 원본 보존 요구 때문에 유지 |
| 보존 | `quality-review.js/css`, 숨겨진 품질 패널 관련 마크업 | 단독 상단 버튼이 없어도 분석·참조/과거 검사 맥락 존재. 이번 파일 정리를 기능 제거로 확대하지 않음 |
| 보존 | `frontend/images/bangwooli_header.png` | 현재 브랜드가 다른 PNG를 써도 design_stage2/3 검사에서 직접 참조 |
| 보존 | `.vscode/settings.json`, `.gitignore` | 개발 환경 선택과 민감/대용량 자료 제외 |
| 정리 대상 → 이동 | 루트 과거 문서 15개 | 현행 안내와 혼동을 줄이고 기술 근거는 `docs/history`에 원문 보존. 클릭 가능한 로컬 링크만 조정 |
| 정리 대상 → 재구성 | README/NEXTSTEP | 이전 전체를 history에 보존. README는 현재 설명, NEXTSTEP은 남은 검증/다음 순서로 축약 |
| 정리 대상 → 삭제 | 아래 명시한 중간 문서 조각 2개 | 직전 도구가 만든 임시 section 파일이며 내용이 Git HEAD 문서에 포함됨을 바이트 단위 확인. 사용자 데이터 아님 |
| 판단 보류/보존 | `test_runs/` 나머지·`test_video.mp4`·`test_whisper.ipynb`·`test_whisper.py`·`references/`·`result/` | 직접 테스트 fixture·실험·사용자 자료 가능. 재생성 가능하다고 일괄 판단하지 않음 |
| 보호 | `models/`, `data/`, `uploads/`, `outputs/`, `tools/`, `backups/`, `.git` | 실제 데이터·외부 실행 파일·백업·기록. 정리 변경 대상에서 제외 |

### 실제 이동 목록

다음 15개는 루트에서 **동명 `docs/history/` 파일로 이동**했다. 내용 중복만을 이유로 실험/설계 근거를 영구 삭제하지 않았다.

- BATCH_DOWNLOAD_CHANGE_20261014.md
- BATCH_DOWNLOAD_UI_20261014.md
- CHANGE_REPORT_20261013.md
- CHANGE_REPORT_FOUR_FORMATS_20261013.md
- DEEP_AUDIT_20261013.md
- DEPLOYMENT.md
- DESIGN_COMPLETION_20261013.md
- DEVELOPMENT_STATUS.md
- KOREAN_REVIEW.md
- KOREAN_TURBO_CHANGE_20261013.md
- MANUAL.md
- PROGRESS_UI_CHANGE_20261013.md
- SPEC.md
- VIDEO_REVIEW_COMPLETION_20261013.md
- prompt.md

이전 README/NEXTSTEP의 전체 기술 기록은 각각 `docs/history/README_before_cleanup.md`, `NEXTSTEP_before_cleanup.md`로 보존하고 문서별 용도·현재와의 차이를 INDEX에 기록했다. 구문서의 `NEXT_STEPS.md` 링크는 현재 NEXTSTEP으로 연결한다. 역사적 코드 블록의 당시 경로·커밋·시험 수치는 고쳐서 현재 사실처럼 만들지 않는다.

### 실제 삭제 목록과 안전 검사

- `test_runs/chrome94-readme-section.md`
- `test_runs/chrome94-next-section.md`

삭제 직전 resolved 경로가 현재 workspace/test_runs 아래인지, symlink가 아닌지, 전체 내용이 `git show HEAD:README.md/NEXTSTEP.md`에 그대로 있는지 확인했다. 두 파일만 `unlink()`했으며 재귀 삭제·다른 셸로 계산 경로 전달·운영 파일 정리를 하지 않았다. 그 외 산출물은 삭제하지 않았다.

### 자동 산출물과 향후 정리

`.gitignore`는 이미 test_runs/data/uploads/outputs/models/references/backups/캐시/대용량 미디어·모델 파일을 제외한다. 현재 감사에서 새로운 ignore 결함은 확인하지 않아 불필요한 변경을 하지 않았다. ignore됐다는 이유만으로 삭제할 수는 없다.

특히 다음 검사들은 과거 합성 영상을 직접 사용하므로 test_runs 전체 삭제는 안전하지 않다:

- test_batch_download.py, test_sentence_segmentation.py
- batch_download_browser.py, dictionary_learning_browser.py, korean_review_browser.py
- sentence_browser.py, subtitle_wrap_browser.py

재생성 가능한 fixture를 소스 기반 임시 생성으로 바꾸는 일은 별도 테스트 개선 작업이다. 모델/영상 정리나 retention 기능을 이번에 구현하지 않았다.

## 미커밋 변경 보호

시작 시 INTEGRITY_AUDIT, README, NEXTSTEP, config, segment-editor, stability_browser 변경과 미추적 CSV/test_ffmpeg_platform을 확인했다. 애플리케이션/테스트의 기존 변경은 손대지 않았다. 기존 README/NEXTSTEP은 전체 원문과 HEAD snapshot·patch를 로컬 test_runs/cleanup-20261019에 확보한 뒤 이력 사본으로 이동했다. 이력 사본의 index에는 정리 전 HEAD 내용만 넣고 기존 문서 차이는 작업 트리에 남겨, 무관한 안정성 설명이 이번 커밋으로 섞이지 않도록 한다.

정리 전 보호 디렉터리의 파일 수·크기·수정시각을 로컬 JSON으로 기록했다. 로그·회사 영상/자막·CSV·DB·모델·이 로컬 manifest는 커밋하지 않는다. 민감 데이터의 이름·내용은 이 보고서에 추가하지 않는다.

## 검증 결과

운영 서버 재시작·DB 변경·Whisper 재추론 없이 격리 저장소에서 확인했다.

| 검사 | 정리 전/후 실제 결과 |
|---|---|
| unittest discover (`tests/test_*.py`) | 정리 전 154개/89.524초, 정리 후 154개/110.498초. 모두 **147 통과·7 skip**, `OK (skipped=7)` |
| 정적 리소스·편집·다운로드 Chrome | 정리 후 **45개 검사 통과**, 정적 요청 54건 HTTP 200. 외부 페이지 요청/미처리 JS 오류 없음 |
| 생성 제어 Chrome | 정리 후 **18개 검사 통과**. 중지·재개·초기화와 1920/1366/1024/768/390px 좌우 버튼 포함 |
| 문서 로컬 파일 링크 | README/NEXTSTEP/감사/history의 모든 Markdown 로컬 파일 링크 대상 존재. 역사적 코드 블록의 출력 경로까지 새 clone에 제공한다는 의미는 아님 |
| 보호 파일 manifest | data/uploads/outputs/models/backups/result/references/tools의 파일명 집합·크기·mtime 비교에서 변경 없음 |
| 기존 미커밋 코드/감사 변경 | 정리 전 patch와 동일. CSV/test_ffmpeg_platform 미추적 파일 보존 |
| 라이브 서버 읽기 전용 확인 | 정리 전후 `/api/config` HTTP 200, Worker ready. 실행 중 서버 종료/재시작 없음 |
| 실행 환경·리소스 탐색 | Python 3.12.15, FFmpeg 발견, Small/Medium/Large/Turbo 로컬 경로 발견. 모델 로딩/장시간 정확도를 새 검증한 것은 아님 |

단위 검사에는 합성 Worker·별도 DB/파일에서 업로드/편집/원본/형식/ZIP/MP4·체크포인트·초기화·장애 복구 경로가 포함된다. 실패 주입 시험의 ERROR 로그는 예상된 로그이며 테스트 assertion 실패가 아니다. 7개 skip을 통과 수에 넣지 않았다. 정리 전후 걸린 시간은 동일 부하에서 반복 측정한 성능 비교가 아니므로 속도 변화로 해석하지 않는다.

로컬 증거: `test_runs/cleanup-20261019/unit-tests.log`, `unit-tests-after.log`, `protected-before.json`, `actions.json`; Chrome 보고서 `test_runs/static-assets-20261019-150424/report.json`, `test_runs/generation-control-20261019-150445/report.json`. 이 증거 파일과 합성/운영 데이터는 staging 제외다.

Windows Chrome 155에서 실행한 검사는 Linux/Podman/Chrome 94 실기 검증으로 간주하지 않는다. 실제 음성 체크포인트 품질·물리 IME·대용량·실제 프로세스 강제 종료 실험은 이번 정리에서 수행하지 않았다.

## 다음 단계

보존한 테스트/실험 자료의 사용 여부가 모호한 경우 그대로 유지한다. 일반 용량 관리·원본만 삭제·완료 작업 삭제·대용량 테스트 산출물 정리는 별도 보존 정책과 명시 승인 후 진행한다. 이번 정리에서 사용자 데이터 확보를 목적으로 디스크 공간을 대량 회수했다는 주장은 하지 않는다.
