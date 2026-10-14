# 다음 작업 — 2026-10-13 종료 인수인계

## 2026-10-14 현재 작업 업데이트

현재 작업의 TXT/SRT/VTT/SMI/MP4 ZIP 일괄 다운로드 구현·집중 API/Chrome 검증이 완료됐습니다. 저장본 고정, 부분 대상 확인, MP4 재사용/순차 렌더, 취소/임시 정리를 제공합니다. 상세는 README와 BATCH_DOWNLOAD_CHANGE_20261014.md입니다.

다음 순서는 Chrome에서 새 기능 직접 확인 → 승인 후 Rocky Linux 실행 검증 → 실제 교육포털 CC 연동 확인입니다. 긴 MP4/대용량 전송 실사용 성능은 짧은 시험으로 보장하지 않습니다. 한국어 FT 조사/장시간 추론은 자동 재개하지 않습니다.

이전 종료용 ZIP 미완료 기록과 별개로 이번 변경 전 커밋 소스 백업 backups/before-batch-source-20261014-133932/source-before.zip은 생성·CRC/SHA-256 검증했습니다. 아래 Git 목록과 '내일' 항목은 2026-10-13 당시 이력입니다.

현재 일반 Turbo가 운영 기본 모델입니다. 한국어 파인튜닝 Turbo는 음성 누락으로 복구했고 파일/로그를 보존했습니다. **원인 분석은 사용자 지시로 중단**됐습니다. 기존 NEXT_STEPS.md가 없어 이 파일을 새로 작성했으며 과거 이력은 DEVELOPMENT_STATUS와 기존 보고서에 보존합니다.

## 내일 우선순위

1. DEVELOPMENT_STATUS.md의 최종 절 → NEXT_STEPS.md → SPEC.md → README.md 순서로 읽습니다. Turbo는 일반 mobiuslabsgmbh/faster-whisper-large-v3-turbo, 별칭 turbo, CPU/int8입니다. 자동으로 한국어 모델로 되돌리지 않습니다.
2. 아래 CMD 명령으로 서버 실행 후 Chrome에서 기본 화면과 일반 Turbo 툴팁만 확인합니다. 사용자가 확인한 20분 성공 결과(237구간/7,097자)가 열리는지 확인하되 같은 영상을 다시 추론하지 않습니다.
3. 아래 미커밋 변경을 사용자가 검토합니다. Git 작업은 사용자가 수행합니다. 모델·회사 참고자료·영상·자막·DB·시험 산출물이 Git 대상에 섞이지 않도록 기존 .gitignore를 유지합니다.
4. 다음 기능 우선순위를 사용자에게 확인한 뒤 진행합니다. 후보는 실제 교육포털 VTT/CC 연동 확인, 저장/종료 경계 안정성, 검색/일괄 검수입니다. 아직 새 기능 개발을 승인받은 것으로 보지 않습니다.
5. 한국어 FT 재조사나 재적용, 장시간 비교 추론은 별도 승인 전 진행하지 않습니다. 필요하면 이미 보존된 investigation 로그를 먼저 읽고 기존 시험을 반복하지 않습니다.

## CMD 웹서버 실행

CMD를 열고 실행합니다. 가상환경 활성화 없이 정확한 Python을 직접 사용하는 권장 명령입니다.

```bat
cd /d "C:\Users\40053511\subtitle-ai-project"
set HF_HUB_OFFLINE=1
set TRANSFORMERS_OFFLINE=1
"C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe" -B -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

Chrome: http://127.0.0.1:8000. 새 코드가 안 보이면 Ctrl+F5. 실행 터미널에서 Uvicorn running 및 Application startup complete 확인. 종료는 작업/편집 저장이 끝난 뒤 해당 터미널 Ctrl+C입니다. 창을 닫거나 다른 Python 프로세스를 임의 종료하지 않습니다.

환경 활성화가 필요하면:

```bat
call "C:\ProgramData\miniforge3\condabin\conda.bat" activate "C:\ProgramData\miniforge3\envs\subtitle-ai"
python -c "import sys; print(sys.executable)"
```

출력이 위 환경의 python.exe인지 확인합니다. 활성화 실패 시 권장 절대경로 명령을 사용하고 환경을 재설치하지 않습니다.

## Codex CLI 복원

별도 CMD에서 프로젝트로 이동한 뒤:

```bat
cd /d "C:\Users\40053511\subtitle-ai-project"
"C:\Users\40053511\Tools\codex\codex-x86_64-pc-windows-msvc.exe\codex-x86_64-pc-windows-msvc.exe" resume --last
```

현재 설치 CLI 도움말에서 --last 지원을 확인했습니다. 세션이 선택되지 않으면 같은 실행 파일에 `resume`만 전달해 목록을 확인합니다. 마지막 CLI 기록이 오늘 대화와 일치한다고 보장하지는 않습니다. 홈/인증 경고가 나면 일반 사용자 CMD의 `echo %USERPROFILE%`와 실행 경로를 확인하고 `.codex`를 초기화하거나 삭제하지 않습니다.

복원 실패 시 새 세션:

```bat
"C:\Users\40053511\Tools\codex\codex-x86_64-pc-windows-msvc.exe\codex-x86_64-pc-windows-msvc.exe"
```

전달할 시작 요청: “DEVELOPMENT_STATUS.md, NEXT_STEPS.md, SPEC.md, README.md를 읽고 현황부터 보고해주세요. 일반 Turbo 복구 및 사용자 확인 20분 성공 결과를 유지하고, 기존 데이터/모델/로그를 보존해주세요. 한국어 FT 조사·재적용·전체 긴 영상 반복은 승인 전 하지 마세요.”

## 2026-10-14 재개 확인

세 인수인계 문서와 실행 안내는 저장 완료 상태입니다. 문서 정리 전 Git은 main, 최신 커밋 `3e6897d` (`chore: save work in progress`), 미커밋 변경 없음으로 확인했습니다. 아래 목록은 2026-10-13 커밋 전 기록이며 현재 미커밋 목록이 아닙니다.

어제 종료용 신규 ZIP과 git-status.txt는 확인되지 않았습니다. 백업 생성 및 무결성 검증은 미완료로 남깁니다. 기존 단계별 백업은 보존되어 있습니다. 오늘은 문서만 정리하며 새 기능 개발·추론·서버 실행은 하지 않습니다. 다음 개발 재개 시 위 우선순위대로 문서를 읽고 기존 결과를 확인합니다.

## Git 상태 — main (2026-10-13 커밋 전 이력)

종료 문서 작성 전 확인된 수정 파일:

```text
DEVELOPMENT_STATUS.md
README.md
backend/app/config.py
backend/app/main.py
backend/app/store.py
backend/app/worker.py
frontend/app.js
frontend/index.html
frontend/video-review.css
frontend/video-review.js
tests/test_app.py
tests/video_review_browser.py
```

미추적 파일(이 NEXT_STEPS 포함):

```text
NEXT_STEPS.md
DEEP_AUDIT_20261013.md
DEPLOYMENT.md
KOREAN_TURBO_CHANGE_20261013.md
PROGRESS_UI_CHANGE_20261013.md
frontend/progress-status.css
frontend/progress-status.js
tests/investigate_omission.py
tests/investigate_omission_later.py
tests/investigate_omission_timestamp.py
tests/korean_turbo_browser.py
tests/korean_turbo_integration.py
tests/progress_status_browser.py
tests/summarize_omission.py
tests/test_korean_turbo.py
tests/test_progress_phases.py
```

종료 백업의 git-status.txt는 생성 완료되지 않았습니다. 현재 변경 목록은 읽기 전용 `git status --short`로 확인합니다. Git 실행 파일은 `C:\Program Files\Git\cmd\git.exe`이며 PATH 등록/설치 변경은 하지 않았습니다.
