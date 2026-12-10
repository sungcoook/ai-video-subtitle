# 방울자막

영상·음성·자막 파일을 올리면 한국어 자막을 만들거나 읽고(음성 인식 Cohere Transcribe 또는 OpenAI Whisper), 자막을 검토·편집한 뒤 영상별 목차·전체 요약·키워드와 목차별 객관식 문제를 로컬 모델(Qwen3.5-4B, llama.cpp)로 만들어 TXT·SRT·VTT·SMI·MP4·JSON(km101)으로 내려받는 Windows 데스크톱 웹앱이다. 이미 자막이 있는 강의는 자막 파일(SRT·SMI·VTT)만 올려 음성 인식 없이 목차부터 만들 수 있다. 모든 처리는 로컬에서 돌고, 인터넷은 첫 실행 때 Python·패키지·모델을 준비할 때만 쓴다. NVIDIA GPU가 있으면 GPU로, 없거나 실패하면 CPU로 실행한다(GPU 실행은 Linux RTX 4080에서 한 번 관측, Windows·RTX 50 계열은 미검증).

**올릴 수 있는 파일:** 영상(MP4·MOV·MKV·AVI·WEBM·WMV), 음성(MP3·M4A·WAV·FLAC·OGG), 자막(SRT·SMI·VTT) 모두 올릴 수 있다. 파일 하나·여러 개·폴더째 올릴 수 있고, 형식별 차이는 [README_WINDOWS](bangul-subtitle-windows/README_WINDOWS.md)에 있다.

공식 앱 폴더는 [`bangul-subtitle-windows/`](bangul-subtitle-windows/)다. 저장소 루트의 나머지는 문서와 실행 진입점, 문제 생성 LoRA 실험(`finetuning/`)이다.

## 실행

```
방울자막 실행.bat            (저장소 루트, Windows)
bash start_linux.sh         (bangul-subtitle-windows/, Rocky Linux: 구현됨, 실기 미검증)
```

### 설치

Python을 미리 설치할 필요가 없다. 다른 PC에서는 `git clone`(또는 `git pull`)한 뒤, 인터넷이 되는 상태에서 `방울자막 실행.bat`을 한 번 실행하면 아래를 자동으로 준비한다.

| 순서 | 준비하는 것 | 담당 파일 | 저장 위치 |
|---|---|---|---|
| 1 | 전용 Python 3.12(python-build-standalone, SHA-256 확인) | `setup_windows.bat`, `python-runtime.txt` | `tools/python` |
| 2 | 가상환경과 고정 버전 패키지 | `setup_windows.bat`, `windows_environment.py`, `requirements-windows.txt` | `.venv` |
| 3 | 음성 인식 모델 Cohere Transcribe·OpenAI Whisper(Turbo), 고정 revision·SHA256. 예전 Small·Medium 폴더는 지움 | `download_models.py` | `models/cohere`, `models/turbo` |
| 4 | 목차·요약 모델(Harrier 270M, Qwen3.5-4B Q4_K_M)과 llama.cpp b11789 | `prepare_analysis.bat`, `prepare_analysis.py` | `models/harrier`, `models/text-analysis`, `tools/llama` |
| 5 | NVIDIA GPU가 있으면 GPU 구성 요소(CUDA torch, llama.cpp CUDA 빌드) | `prepare_gpu.py` | `.venv`, `tools/llama-cuda` |
| 6 | 자막 입힌 MP4용 FFmpeg(실패해도 MP4만 꺼진 채 시작) | `prepare_ffmpeg.py` | `tools/ffmpeg` |

준비가 끝난 뒤에는 오프라인으로 실행한다. 실행 중에는 모델을 내려받지 않는다. 설치 기록은 `.state/setup.log`, 목차 모델 준비 기록은 `.state/analysis-setup.log`에 남는다. 자세한 설치·모델·배포는 [README_WINDOWS](bangul-subtitle-windows/README_WINDOWS.md)·[README_DEPLOYMENT](bangul-subtitle-windows/README_DEPLOYMENT.md)에 있다.

### 실행과 종료

- `run_windows.py`(실행기)가 8000~8020 중 빈 포트로 서버를 띄우고 전용 프로필 Chrome 창을 연다. 이미 떠 있는 방울자막 서버가 있으면 그 화면을 연다.
- 서버를 켠 채 `git pull`했다면 다시 실행한다. 처리 중이 아니면 예전 서버를 끄고 새 코드로 다시 띄운다(코드 지문 `code_version`으로 판단).
- 종료: 검은 창에서 `Ctrl+C`, 또는 화면 오른쪽 위 **서버 종료** 버튼.
- 로그: `.state/launcher.log`(실행기·Chrome), `.state/server.log`(서버), `.state/summary-errors.jsonl`(요약 기술 오류 진단).

### 주요 환경 변수

| 변수 | 영향 |
|---|---|
| `SUBTITLE_DEVICE` | `auto`(기본)면 GPU를 찾아 쓰고, `cpu`면 GPU를 찾지 않고 모두 CPU로 돈다 |
| `SUBTITLE_CPU_THREADS` | CPU 추론 스레드 수(기본: 논리 프로세서 수). 서버 재시작 뒤 새로 올리는 모델부터 반영 |
| `SUBTITLE_TEXT_MODEL` | 목차·요약·문제 공용 Qwen 가중치 경로. 문제 생성 LoRA는 이 공용 모델일 때만 올라간다 |
| `SUBTITLE_FFMPEG` | 다른 FFmpeg 경로(`subtitles`/libass 필터 필요) |

## 주요 사용 흐름

1. **등록:** `+`(새 작업)로 영상(MP4·MOV·MKV·AVI·WEBM·WMV), 음성(MP3·M4A·WAV·FLAC·OGG), 자막(SRT·SMI·VTT) 파일이나 폴더를 올린다. 폴더는 여러 영상을 한 번에 등록하는 묶음일 뿐이며, 결과는 영상 한 개 단위로 만든다.
2. **설정:** 음성 인식 모델(Cohere Transcribe·OpenAI Whisper, 기본 Cohere Transcribe), 자막 분할 방식, **생성 범위**(자막 생성 · 목차 구성 · 내용 요약 · 문제 생성, 기본 내용 요약)를 고른다.
3. **처리:** **시작**을 누르면 영상마다 음성 인식 → 목차 → 전체 요약 → (문제 생성)을 끝낸 뒤 다음 영상으로 넘어간다. 처리 현황에 단계별 진행과 파형이 보인다. 일시중지·재시작·실패 재시도가 된다.
4. **검토·편집:** 자막을 고치고(찾아 바꾸기, 구간 다시 인식, 자막 자동 정리, 용어 사전 검토) 저장한다. `목차/요약` 패널에서 목차를 누르면 그 시점으로 이동하고, 수정 모드에서 목차 제목·요약을 직접 고친다. 자막 구성이 바뀌면 목차·요약이 '갱신 필요'로 표시된다.
5. **내려받기:** 자막 TXT·SRT·VTT·SMI, 자막 입힌 MP4, 목차 TXT·VTT·JSON(km101)·CSV, 묶음 전체 ZIP.

## 구조

```
방울자막 실행.bat → start_windows.bat → run_windows.py (실행기: 잠금·포트·Chrome)
                                              └─ run_windows.py --serve → uvicorn → backend/app/main.py create_app()
                                                                                       ├─ 라우트(업로드·영상·묶음·목차·요약·다운로드)
                                                                                       ├─ Store (SQLite, workspace/data/workspace.sqlite3)
                                                                                       ├─ Worker 스레드 1개 (STT → 목차 → 요약 → 문제, 영상 단위 순서)
                                                                                       │    ├─ faster-whisper (음성 인식, 재개 체크포인트)
                                                                                       │    ├─ Harrier 임베딩 (목차 경계 신호)
                                                                                       │    └─ llama-server 자식 프로세스 (Qwen3.5-4B: 목차 계획·제목·구간 요약·전체 요약·키워드·문제)
                                                                                       └─ 정적 프런트엔드 frontend/ (빌드 없음, HTML·CSS·JS)
```

### 처리 흐름

```mermaid
flowchart TD
    A[방울자막 실행.bat] --> B[start_windows.bat<br/>Python·.venv·모델·GPU·FFmpeg 확인]
    B --> C[run_windows.py 실행기<br/>잠금·포트·Chrome]
    C --> D[run_windows.py --serve<br/>uvicorn + main.create_app]
    D --> E[브라우저 frontend/index.html]
    E -->|POST /api/uploads| F[upload_routes<br/>upload_guard·upload_storage·media_probe]
    F --> G[(Store SQLite)]
    E -->|POST /api/batches/id/start| H[Worker 큐]
    H --> I{자막 파일?}
    I -->|아니오| J[음성 인식<br/>recognition_model·checkpoints]
    I -->|예| K[subtitle_import]
    J --> L[자막 분할<br/>segmentation·subtitle_reflow]
    K --> M[Store.complete<br/>생성 범위에 맞춰 요청 등록]
    L --> M
    M --> N[목차<br/>analysis_service → analysis_topics<br/>Harrier 임베딩 + Qwen anchor·LABEL]
    N --> O[전체 요약<br/>summary_service → summary_generation]
    O --> P[목차별 문제<br/>question_service → question_generation]
    N --> G
    O --> G
    P --> G
    G -->|SSE /api/batches/id/events| E
    E -->|다운로드| Q[subtitle_exports·analysis_exports<br/>batch_download ZIP·Worker.render MP4]
```

어느 단계까지 도는지는 Worker가 정하지 않는다. `Store.complete`가 묶음의 생성 범위(`output_stage`)에 맞춰 남긴 요청 행만 Worker가 처리한다. 텍스트 모델은 한 번에 하나만 메모리에 올리고, 큐가 비면 모든 모델을 내린다.

### 폴더 구조

| 경로 | 역할 |
|---|---|
| `방울자막 실행.bat` | 저장소 루트의 실행 진입점. `bangul-subtitle-windows/start_windows.bat`을 부른다 |
| `bangul-subtitle-windows/` | 공식 앱 폴더(아래 표) |
| `docs/` | 설계·검증 문서. 기준은 `ENGINEERING.md`. `history/`는 폐기된 설계·과거 기록 |
| `finetuning/` | 문제 생성 LoRA 학습·평가 실험(GPU 서버용 `scripts/`, 모델 비교 `compare/`). 앱 실행과 무관 |
| `DESIGN.md`, `PRODUCT.md` | 화면 디자인 기준, 제품 설명 |
| `AGENTS.md` | 작업·문서 규칙 |
| `BUG_NOTES.md` | 코드 주석 작업 중 발견한 의심 버그 기록(고치지 않은 목록) |
| `reference_project/` | 방법론을 참고한 이전 프로젝트(읽기 전용, Git 제외) |

### 앱 폴더 (`bangul-subtitle-windows/`) 최상위 파일

| 파일 | 역할 |
|---|---|
| `start_windows.bat` | Windows 시작 순서: 배너 → `.venv` 확인 → 모델 확인 → GPU·FFmpeg 준비 → `run_windows.py` |
| `setup_windows.bat` | 전용 Python 내려받기, `.venv` 생성, 패키지 설치(`/auto`면 키 입력 없이) |
| `start_linux.sh` | Rocky Linux용 시작 스크립트(같은 역할) |
| `run_windows.py` | 실행기. 실행기 잠금, 기존 서버 재사용·교체, 자식 서버(`--serve`) 기동, Chrome 열기, 정상 종료 |
| `windows_environment.py` | `.venv`의 Python·패키지 버전 검사(`--check`)와 설치 |
| `download_models.py`, `download_models.bat` | 음성 인식 모델 내려받기와 SHA256 검증 |
| `prepare_analysis.py`, `prepare_analysis.bat` | Harrier·Qwen 가중치와 llama.cpp 준비 |
| `prepare_ffmpeg.py` | FFmpeg 내려받기·검증 |
| `prepare_gpu.py` | NVIDIA GPU 구성 요소 준비 |
| `requirements-windows.txt`, `requirements-test.txt` | 고정 버전 실행·테스트 의존성 |
| `python-runtime.txt` | 전용 Python 파일 이름·SHA-256·주소 |
| `pyproject.toml` | 프로젝트 메타데이터와 ruff 설정 |
| `MODEL_FILES.txt`, `models/MODEL_MANIFEST.json` | 모델 파일 목록·revision |
| `scripts/test.ps1`, `scripts/test.sh` | 전체 검사(unittest → node:test → ruff) |
| `backend/app/` | 서버(아래 표) |
| `frontend/` | 화면(아래 표) |
| `tests/` | 테스트([tests/README](bangul-subtitle-windows/tests/README.md)) |

### 백엔드 모듈 (`backend/app/`)

| 영역 | 파일과 역할 |
|---|---|
| 앱 조립·보안 | `main.py`: FastAPI 조립, 서비스 생성·종료 순서(lifespan), 작업 토큰·same-origin·Host 검사, CSP nonce, 정적 파일. `instance_lock.py`: 같은 데이터 폴더 중복 실행 방지. `upload_guard.py`: 업로드 요청 크기·동시성 제한 미들웨어. `api_models.py`: 요청 본문 형식(pydantic). `code_version.py`: 서버 코드 지문 |
| 설정·공용 | `config.py`: 설정·모델 경로·FFmpeg 위치. `compute_device.py`: GPU 탐지와 CPU 폴백 상태. `errors.py`: DomainError. `states.py`: 상태 묶음의 단일 출처. `file_safety.py`: 링크 검사·SHA256·원자적 쓰기. `json_text.py`: 해시용 JSON. `diagnostics.py`: JSONL 진단 로그와 실패 요약 |
| 저장 | `store.py`: SQLite WAL, 상태 전이, 자막 저장·revision. `store_schema.py`: 테이블·트리거·추가 전용 마이그레이션. `history.py`: 작업 기록 목록·이름 바꾸기·숨기기. `stage_times.py`: 단계별 소요 시간 |
| 작업 실행 | `worker.py`: 단일 직렬 Worker(STT·목차·요약·문제·구간 다시 인식·MP4 렌더). `derived_runs.py`: 목차·요약·문제 서비스의 공통 실행 뼈대. `checkpoints.py`: 음성 인식 재개 체크포인트. `recognition_model.py`: faster-whisper 래퍼. `output_stage.py`: 생성 범위 늘리기·줄이기. `workflow_status.py`: 처리 현황 단계 계산 |
| 업로드·입력 | `upload_routes.py`: 업로드 API와 묶음 시작·정지·재시작·생성 범위 변경·초기화·영상 재시도 API. `upload_storage.py`: 업로드 폴더·남은 공간 검사. `upload_transfer.py`: 파일 받기. `media_probe.py`: 영상·오디오 검사(PyAV). `subtitle_import.py`: 자막 파일(SRT·SMI·VTT) 읽기. `waveforms.py`: 파형 피크 계산 |
| 자막 | `segmentation.py`, `sentence_segmentation.py`(kiwipiepy 문장 경계), `adaptive_segmentation.py`, `subtitle_reflow.py`(과분할 복구·가독성 재배치), `subtitle_reflow_preview.py`, `segment_edits.py`(편집 적용), `subtitle_results.py`, `subtitle_exports.py`(TXT·SRT·VTT·SMI), `clip_retry.py`(구간 다시 인식) |
| 사전 | `term_dictionary.py`(용어 사전 CSV), `korean_review.py`(사전 기반 검토), `dictionary_learning.py`(고친 낱말을 사전 후보로) |
| 영상·묶음 API | `video_routes.py`(영상별 자막·재생·렌더), `batch_routes.py`(묶음 목록·상세·SSE 이벤트), `reset_jobs.py`(작업 초기화), `batch_download.py`·`batch_download_routes.py`·`batch_export_plan.py`(일괄 ZIP), `download_names.py`(내려받기 파일 이름) |
| 목차 | `analysis_service.py`(요청·실행), `analysis_topics.py`(단계·체크포인트·검증), `analysis_embedding.py`(Harrier 창 임베딩), `analysis_anchor.py`(reference 방식 계획: 청크·anchor·LABEL·REFINE·REBALANCE·snap), `analysis_model.py`(llama-server 수명·호출·GPU 폴백), `analysis_model_spec.py`(모델·실행기 파일 정의), `analysis_schema.py`(결과 스키마), `analysis_validation.py`, `analysis_requests.py`, `analysis_status.py`(화면 상태 판정), `analysis_compat.py`(결과 조립·km101 투영), `analysis_overview.py`(목차·요약 수정 저장), `analysis_exports.py`(TXT·VTT·CSV·ZIP), `analysis_routes.py` |
| 전체 요약 | `summary_service.py`(요청·실행), `summary_generation.py`(cascade 생성), `summary_context.py`(입력 조립), `summary_style.py`(문체 정리) |
| 목차별 문제 | `question_service.py`(요청·실행), `question_generation.py`(생성·형식 검사·다시 풀기 검증·AIHub 형식 변환) |

### 프런트엔드 (`frontend/`)

빌드 단계가 없는 정적 HTML·CSS·JS다. 스크립트는 classic `defer`이고 최상위 이름이 전역으로 공유된다. `index.html`의 로드 순서가 곧 의존 순서다.

| 파일 | 역할 |
|---|---|
| `index.html` | 화면 뼈대와 스크립트·스타일 로드 순서 |
| `theme.js` | 라이트·다크 테마와 로컬 저장소(`BangulStorage`). 가장 먼저 즉시 실행 |
| `app.js` | 전역 `state`·`api`·SSE·작업 열기·공용 도구 |
| `queue-view.js`, `progress-status.js`, `file-waveforms.js` | 처리 현황 목록·단계 표시·파형(WaveSurfer) |
| `generation-controls.js` | 모델·분할 방식·생성 범위 설정과 시작·정지 버튼 상태 |
| `upload.js` | 업로드·끌어다 놓기 |
| `transcript.js`, `segment-editor.js`, `subtitle-input-size.js`, `find-replace.js` | 자막 목록·편집·저장·비교, 시간 편집, 찾아 바꾸기 |
| `live-typing.js` | 처리 중 실시간 인식 미리보기 |
| `video-review.js` | 검토 화면 영상 플레이어 |
| `analysis.js`, `whole-summary.js` | 목차/요약 패널, 수정 모드 |
| `question-view.js`, `json-view.js`, `result-table.js` | 목차별 문제, 결과 JSON·표 보기 |
| `downloads.js` | 자막·MP4 내려받기 메뉴, 마지막에 `init()` 호출 |
| `history.js`, `batch-download.js` | 작업 기록, 일괄 다운로드 |
| `korean-review.js`, `dictionary-learning.js`, `quality-analysis.js` | 용어 사전 검토, 사전 학습, 품질 표시 |
| `server-control.js` | 서버 종료 버튼 |
| `tokens.css`, `typography.css`, `style.css`, `header.css`, `workspace-*.css`, 화면별 `*.css` | 디자인 토큰, 글꼴, 레이아웃, 화면별 스타일 |
| `vendor/wavesurfer/` | WaveSurfer 7.12.12 로컬 번들(BSD-3-Clause) |

### 사용하는 라이브러리

| 라이브러리 | 버전 | 용도 |
|---|---|---|
| fastapi (starlette, pydantic 포함) | 0.143.0 | HTTP API·라우팅·요청 검증·미들웨어·정적 파일 |
| uvicorn | 0.54.0 | ASGI 서버(`run_windows.py --serve`) |
| python-multipart | 0.0.32 | 업로드 multipart 파싱 |
| faster-whisper | 1.2.1 | Whisper 음성 인식(CTranslate2 백엔드) |
| ctranslate2 | 4.8.3 | faster-whisper 추론 엔진, CUDA 장치 확인 |
| huggingface-hub | 2.2.0 | 모델 파일 내려받기 |
| av (PyAV) | 18.1.0 | 영상·오디오 검사와 디코딩(파형, 구간 다시 인식) |
| kiwipiepy | 0.24.0 | 한국어 형태소 분석(문장·어절 경계) |
| torch | 2.8.0 | Harrier 임베딩 추론, GPU 확인 |
| transformers | 5.20.2 | Harrier 임베딩 모델 로드 |
| numpy | (의존) | 오디오 배열·파형 계산 |
| httpx | 0.28.1 | 테스트용 FastAPI TestClient |
| llama.cpp `llama-server` | b11789 | Qwen3.5-4B GGUF 텍스트 생성(외부 실행 파일, HTTP 호출) |
| FFmpeg | 9.0.2(Gyan.dev) | 자막 입힌 MP4 렌더 |
| WaveSurfer.js | 7.12.12 | 파형 그리기(로컬 번들) |
| Pretendard | - | 화면 글꼴(로컬) |
| Playwright | 1.62.1 | 브라우저 테스트(`tests/package.json`) |
| unsloth, trl, peft, datasets, matplotlib | - | `finetuning/`의 LoRA 학습·평가·그림(GPU 서버에서만, 앱 의존성 아님) |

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
- [docs/BANGUL_CODE_READING_GUIDE.md](docs/BANGUL_CODE_READING_GUIDE.md), [docs/BANGUL_AFTER_SUBTITLE_READING_GUIDE.md](docs/BANGUL_AFTER_SUBTITLE_READING_GUIDE.md): 처음 읽는 사람을 위한 정독 순서. 각 소스 파일의 머리 주석이 파일의 역할·호출 관계·흐름상 위치를 설명한다.
- [docs/history](docs/history/INDEX.md): 폐기된 설계·과거 검증 기록. 현재 사양이 아니다.
- [BUG_NOTES.md](BUG_NOTES.md): 주석 작업 중 발견한 의심 버그(미수정).
- [AGENTS.md](AGENTS.md): 작업·문서 규칙.

Git에는 모델 가중치, 가상환경, 실행 DB, 영상·음성, 사전 운영본을 넣지 않는다. 예외는 문제 생성 LoRA 어댑터 `models/text-analysis/question-lora.gguf` 한 파일이다.

## 변경 이력

### 2026-12-09 음성 인식 모델 교체: Cohere Transcribe 도입, Whisper Small·Medium 삭제
- 모델 선택이 두 개가 됐다: 왼쪽 **Cohere Transcribe**(`CohereLabs/cohere-transcribe-2.0`, 기본), 오른쪽 **OpenAI Whisper**(기존 Large = Turbo). Small·Medium 버튼·코드를 지웠다.
- 새 엔진 `backend/app/cohere_asr.py`: 한국어·verbatim, VAD 음성 구간을 30초 이하 창으로 나눠 인식하고 창마다 체크포인트를 남긴다. 낱말 시각을 원문과 맞춰 세 분할 방식·편집·구간 다시 인식이 Whisper와 같은 경로로 돈다.
- 의존성: transformers 5.27.0, huggingface-hub 2.6.0, torchaudio 2.8.0, kernels 0.19.1. GPU PC는 torch·torchaudio를 함께 `+cu128`로 바꾼다.
- 실행 bat가 옛 `models/small`·`models/medium`을 지우고 `models/cohere`(약 4.3GB)를 받는다. 멈춰 둔 Turbo 작업은 그대로 이어 하고, Small·Medium 작업은 보기만 된다.
- 한계·실측: [ENGINEERING](docs/ENGINEERING.md) 5.2·8.2·8.4(CPU 최대 커밋 메모리 약 14GB, 앱 안 CER 비교는 미실행).
- 2026-12-10: Cohere 모델을 별도 프로세스에서 돌린다. 서버 안에서 올리면 Windows에서 놓은 뒤에도 약 14GB가 재시작 때까지 남았다. 이제 자막 단계가 끝나면 프로세스째 닫아 돌려준다.
- 2026-12-10: 전용 Python 받기가 인증서 폐기 확인 실패(curl 오류 35)로 멈추면 폐기 확인 없이 한 번 더 받는다(받은 파일은 SHA-256 확인).

### 2026-12-07 코드 주석 보강과 설명서 갱신 (`docs/add-comments` 브랜치)
- 앱·실행기·설치 스크립트·설정 파일·테스트·`finetuning/` 스크립트 전체에 한국어 주석을 보강했다. 코드 동작은 바꾸지 않았다(주석·docstring만 변경, 파일마다 AST·코드 줄 비교로 확인).
  - 파일 머리: 역할, 따로 있는 이유, 부르는 파일·불리는 파일, 처리 흐름에서의 위치.
  - import마다 용도, 함수마다 호출처·입력·출력·부수효과, 상수·정규식·계산식의 의미.
  - 지금 코드와 어긋난 기존 주석(의존 목록, 호출처, 상수 설명 등)을 바로잡았다.
- 주석 작업 중 발견한 의심 버그를 고치지 않고 [BUG_NOTES.md](BUG_NOTES.md)에 기록했다.
- 코드를 처음 읽을 때 따라갈 단계별 안내서 [GUIDEBOOK.md](GUIDEBOOK.md)를 추가했다.
- 코드와 어긋나 있던 문서 내용을 고쳤다: `docs/ENGINEERING.md`(테이블·API 표·함수 이름·요약 파이프라인 이름), `docs/WHITE_BOX_TEST_PLAN.md`(whitebox-frontend 66건, 대상 모듈), `DESIGN.md`(파형 안내 위치, 근거 자막 글자), `bangul-subtitle-windows/README_WINDOWS.md`, `bangul-subtitle-windows/tests/README.md`, `finetuning/README.md`(실험 순서, 검증 건수).
- 이 README를 지금 코드 기준으로 갱신했다.
  - 목차별 객관식 문제 생성, 자막 파일(SRT·SMI·VTT) 등록, 생성 범위 4단계, GPU 자동 사용과 CPU 폴백의 현재 검증 상태를 반영했다.
  - 설치 단계 표, 주요 환경 변수, 주요 사용 흐름, Mermaid 처리 흐름도, 폴더·파일 역할 표, 라이브러리 표를 추가했다.
- 참고: `backend/app`의 `.py`가 바뀌어 코드 지문(`code_version`)이 달라졌으므로, 이 버전으로 바꾼 뒤 처음 실행하면 떠 있던 예전 서버를 교체한다. `requirements-windows.txt`에 주석이 더해져 첫 실행 때 패키지 버전 검사가 한 번 다시 돈다(설치는 다시 하지 않음).
