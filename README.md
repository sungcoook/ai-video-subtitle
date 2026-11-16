# 방울자막

영상을 올리면 한국어 자막을 만들고(Faster Whisper), 자막을 검토·편집한 뒤 영상별 목차·전체 요약·키워드를 로컬 모델(Qwen3.5-4B, llama.cpp)로 만들어 TXT·SRT·VTT·SMI·MP4·JSON(km101)으로 내려받는 Windows 데스크톱 웹앱이다. 모든 처리는 로컬에서 돌고, 인터넷은 첫 모델 준비 때만 쓴다. NVIDIA GPU가 있으면 GPU로, 없으면 CPU로 실행한다(GPU 실행은 실제 GPU 검증 전).

공식 앱 폴더는 [`bangul-subtitle-windows/`](bangul-subtitle-windows/)다. 저장소 루트의 나머지는 문서와 실행 진입점이다.

## 실행

```
방울자막 실행.bat            (저장소 루트, Windows)
bash start_linux.sh         (bangul-subtitle-windows/, Rocky Linux: 구현됨, 실기 미검증)
```

실행 파일이 전용 Python 3.12(`tools/python`, 첫 실행 때 받음)로 만든 `.venv`와 음성·텍스트 모델을 확인하고 없으면 준비한 뒤(`setup_windows.bat`, `download_models.py`, `prepare_analysis.py`), 서버를 띄우고 전용 프로필 Chrome 창을 연다. 자세한 설치·모델·배포는 [README_WINDOWS](bangul-subtitle-windows/README_WINDOWS.md)·[README_DEPLOYMENT](bangul-subtitle-windows/README_DEPLOYMENT.md).

## 구조

```
방울자막 실행.bat → start_windows.bat → run_windows.py (실행기: 잠금·포트·Chrome)
                                              └─ run_windows.py --serve → uvicorn → backend/app/main.py create_app()
                                                                                       ├─ 라우트(업로드·영상·묶음·목차·요약·다운로드)
                                                                                       ├─ Store (SQLite, workspace/data/workspace.sqlite3)
                                                                                       ├─ Worker 스레드 1개 (STT → 목차 → 요약, 영상 단위 순서)
                                                                                       │    ├─ faster-whisper (음성 인식, 재개 체크포인트)
                                                                                       │    ├─ Harrier 임베딩 (목차 경계 신호)
                                                                                       │    └─ llama-server 자식 프로세스 (Qwen3.5-4B: 제목·구간 요약·전체 요약·키워드)
                                                                                       └─ 정적 프런트엔드 frontend/ (빌드 없음, HTML·CSS·JS)
```

| 영역 | 주요 모듈 (`backend/app/`) |
|---|---|
| 앱 조립·보안 | `main.py`(FastAPI, 작업 토큰·same-origin·CSP nonce), `instance_lock.py`, `api_models.py` |
| 저장 | `store.py`(SQLite WAL, 상태 전이), `store_schema.py`(테이블·트리거·추가 전용 마이그레이션) |
| 작업 실행 | `worker.py`(단일 직렬 Worker), `checkpoints.py`(인식 재개), `recognition_model.py` |
| 업로드·입력 | `upload_routes.py`, `upload_guard.py`, `upload_storage.py`, `media_probe.py`, `waveforms.py` |
| 자막 | `segmentation.py`, `subtitle_reflow*.py`(과분할 복구), `segment_edits.py`(편집·revision), `subtitle_exports.py`, `clip_retry.py` |
| 사전 | `term_dictionary.py`, `korean_review.py`, `dictionary_learning.py` |
| 목차 | `analysis_anchor.py`(reference 방식 계획·제목), `analysis_topics.py`(단계·체크포인트), `analysis_service.py`, `analysis_compat.py`(km101 투영) |
| 전체 요약 | `summary_service.py`, `summary_generation.py`, `summary_context.py` |
| 묶음·다운로드·기록 | `batch_routes.py`, `batch_download.py`, `history.py`, `reset_jobs.py`, `workflow_status.py` |

프런트엔드(`frontend/`)는 `app.js`(상태·API·SSE)와 화면 단위 파일(`transcript.js`, `analysis.js`, `whole-summary.js`, `history.js` 등)로 나뉜다. 외부 라이브러리는 로컬에 둔다(WaveSurfer, Pretendard).

## 테스트

```
cd bangul-subtitle-windows
scripts\test.ps1                 # Windows: unittest + node --test + ruff
bash scripts/test.sh             # Linux
cd tests && npx playwright test --project design   # 브라우저(BANGUL_TEST_PYTHON 에 .venv 의 python 지정)
```

Python 단위·계약 테스트는 `tests/test_*.py`(unittest), JS 순수 로직은 `tests/test_*.cjs`(node:test), 화면은 Playwright 프로젝트 `design`·`ui`·`whitebox`·`whitebox-frontend`·`whitebox-batch`다. 분류와 실행 조건은 [tests/README](bangul-subtitle-windows/tests/README.md).

## 문서

- [docs/ENGINEERING.md](docs/ENGINEERING.md): 현재 사양과 판단 근거(요구사항·설치·구조·처리 순서·검토 화면·목차/요약·검증 상태·예정 작업). 작업 일지가 아니다.
- [docs/MODELS.md](docs/MODELS.md): 모델 목록·revision·경로.
- [docs/BANGUL_CODE_READING_GUIDE.md](docs/BANGUL_CODE_READING_GUIDE.md), [docs/BANGUL_AFTER_SUBTITLE_READING_GUIDE.md](docs/BANGUL_AFTER_SUBTITLE_READING_GUIDE.md): 처음 읽는 사람을 위한 정독 순서.
- [docs/history](docs/history/INDEX.md): 폐기된 설계·과거 검증 기록. 현재 사양이 아니다.
- [AGENTS.md](AGENTS.md): 작업·문서 규칙.

Git에는 모델 가중치, 가상환경, 실행 DB, 영상·음성, 사전 운영본을 넣지 않는다.
