# 방울자막: 현재 설계와 검증 상태

최종 갱신: 2026-11-03 (Asia/Seoul)

이 문서는 **현재 유효한 사양과 판단 근거**를 정리한 기준 문서다. 작업 일지가 아니다.
- 구현이나 계획이 바뀌면 해당 항목을 고쳐 현재 상태와 맞춘다.
- 과거 경위와 당시 수치는 Git 이력과 아래에 링크한 보고서에서 확인한다.

상태 표기는 다음과 같다.

| 표기 | 뜻 |
|---|---|
| **확정** | 사용자가 정한 요구사항 |
| **구현** | 코드에 반영된 동작 |
| **제안** | 아직 확정하지 않은 설계 |
| **예정** | 아직 실행하지 않은 실험·작업 |
| **관측** | 실제로 확인한 결과 |

## 1. 적용 범위

| 대상 | 상태 |
|---|---|
| Windows 실행본 `bangul-subtitle-windows/` | 유일한 공식 소스. 운영과 개발 모두 이 소스로 한다 |
| 목차·목차 제목·전체 요약 | 구현됨. 다양한 실제 영상에 대한 사람 품질 평가는 예정 |
| 텍스트 분석 모델 | Harrier 270M(경계) + 공용 Qwen3.5-4B Q4_K_M(제목·요약). Windows CPU에서 실행 확인 |
| km101 호환 JSON | reference `km101.json`과 같은 키·순서·형식으로 구현(7.1). 현재 목차(v5 anchor)·전체 요약과 지금 저장본 자막으로 만들고, 사용자가 고친 값이 그대로 나간다. v4 이하 목차는 '갱신 필요'로 표시하고 다시 생성한다 |
| 다른 운영체제(Rocky Linux, Chrome 94, 폐쇄망) | 실행 경로 구현(`start_linux.sh`, 2026-10-31). 실제 Rocky 기기 실행 검증 전 |

### 1.1 저장소와 작업 방식
- **위치:** 작업 폴더 `C:\윈도우방울자막` 자체가 Git 작업 트리다(2026-10-30부터).
  - 원격: `github.com/sungcoook/ai-video-subtitle`
  - 브랜치: `main`
  - 실행 폴더와 배포 소스 사이의 복사 단계는 없다.
- **작업 방식:** 검증한 변경은 `main`에 직접 커밋하고 푸시한다. 큰 실험만 별도 브랜치에서 진행한다.
- **Git에서 제외하는 것** (루트 `.gitignore`):
  - 런타임 상태와 사용자 데이터: `.venv`, `.state`, `workspace`, `mylab`
  - 다운로드되는 모델·실행 파일: `models/{small,medium,harrier,text-analysis}`, `tools/llama`, `tools/ffmpeg`
  - `reference_project/`
  - 에이전트 임시 폴더: `.harrier-*`, `.refactor-*`, `.work-*` 등
- **Git에 남기는 모델 파일:** `models/turbo`의 메타데이터 JSON과 `models/MODEL_MANIFEST.json`만 추적한다.
- **이전 저장소:** `Documents\윈도우방울자막\ai-video-subtitle`은 백업으로만 남긴다. 그 안의 브랜치는 모두 원격에 있다.

## 2. 확정 요구사항

| ID | 요구사항 | 상태 |
|---|---|---|
| R-01 | GPU 없이 CPU에서 실행한다. 배포한 뒤에는 로컬에서만 처리한다. | 구현 |
| R-02 | 음성 인식 모델은 Small·Medium·Large 중에서 고른다. 기본 Large는 Faster Whisper Large-v3 Turbo(`turbo`)이며, 원래 Large-v3는 새 추론에 쓰지 않는다. | 구현 |
| R-03 | 영상별 자막 텍스트로 전체 요약을 만든다. | 구현. 요약은 독립된 상태·실패·재시도·저장 버전을 가진다 |
| R-04 | 영상별 원문을 시간순 주제 구간으로 나눠 목차를 만든다. | 구현 |
| R-05 | 각 목차에 구체적이고 간단한 제목을 붙인다. | 구현 |
| R-06 | 결과 단위는 영상 한 개다. 폴더는 여러 영상을 등록·실행하는 묶음일 뿐이며, 폴더 단위의 통합 요약·목차·제목은 만들지 않는다. | 설계에 적용 |
| R-07 | 사용자가 저장한 자막 수정본과, 그 수정본을 기준으로 만든 파생 결과의 버전을 구별한다. | 구현. 목차·요약은 만들 때의 자막 구성(줄 ID·시각·빈 줄)과 지금 자막을 비교해, 구성이 다를 때만 갱신 필요를 표시한다. 문구만 고친 저장은 결과를 그대로 두고, 사용자가 목차·요약을 직접 고친다(2026-11-03, 사용자 결정, 7.1 '수정과 신선도') |
| R-08 | 변경할 때마다 이 문서의 현재 설명·판단·검증 상태를 함께 고친다. | 작업 규칙(AGENTS.md) |
| R-09 | 검토 화면 상단의 `목차/요약` 버튼으로 전체 요약과 목차(목차별 요약 포함)를 함께 열고, 목차를 누르면 그 시작 시점으로 이동한다. | 구현 |
| R-10 | 요약과 목차를 개별 다운로드와 일괄 다운로드로 받을 수 있게 한다. | 목차 TXT·JSON·VTT·ZIP은 구현. 전체 요약 파일 출력은 후속 작업 |
| R-11 | 영상 플레이어는 영상을 고르면(업로드 직후 포함) 펼친 상태로 시작한다. 접기·펼치기 버튼으로 접고 열며, 접혀 있을 때 시간 버튼을 누르면 펼쳐서 이동한다(2026-11-01 변경, 이전: 처음에 접힘). | 구현 |
| R-12 | 자막 검토 행은 시간 버튼을 왼쪽, 본문을 오른쪽에 같은 행으로 배치한다. | 구현 |
| R-13 | 검토 화면 상단의 확장자 탭·TXT 원문·모델·상태 표시 행을 없앤다. 형식은 다운로드에서 고른다. | 구현 |
| R-14 | 모든 목차 제목과 실제 자막을 바탕으로 핵심 주제를 빠짐없이 담은 한국어 3~10문장 전체 요약을 만든다. | 구현. 사람 평가는 예정 |
| R-15 | 다른 PC에서 `git pull` 후 `방울자막 실행.bat` 하나만 실행하면 환경과 모델을 자동으로 준비하고 Chrome에서 앱이 열린다. | 구현(2026-10-30). 완전히 빈 PC에서의 전체 다운로드는 미검증 |

## 3. 설치와 실행

### 3.1 시작 흐름
`방울자막 실행.bat`이 `bangul-subtitle-windows/start_windows.bat`을 실행하고, 다음 순서로 진행한다.

1. **Python 환경 확인**
   - 후보 순서: `.venv` → conda `subtitle-ai` → PATH의 python
   - 후보마다 `windows_environment.py --check`로 `requirements-windows.txt`의 고정 버전을 모두 확인한다.
   - 맞는 환경이 없으면 `setup_windows.bat /auto`로 Python 3.12 x64 `.venv`를 만들고 패키지를 설치한다.
     - 설치 과정은 화면과 `.state/setup.log`에 실시간으로 표시한다.
     - `pip check`, 버전 재확인, 주요 패키지 import를 모두 통과해야 준비 완료로 본다.
     - 통과하면 `.state/environment-verified`에 그 Python·`requirements-windows.txt`의 지문을 남긴다(2026-11-01). 지문이 없으면 버전이 맞아도 `--check`가 검사를 다시 한다. 예전에는 첫 설치가 import 검사에서 실패해도 다음 실행이 버전만 보고 준비 완료로 넘어가, 첫 작업에서야 실패했다.
     - 업데이트 직후 첫 실행은 이 검사 때문에 1분쯤 더 걸린다(이 PC 측정 51초, 대부분 torch·transformers 불러오기). 그 뒤로는 0.4초다. `requirements-windows.txt`가 바뀌어도 지문이 바뀌어 한 번 다시 검사한다.
   - `librosa`·`soynlp`는 쓰는 곳이 없어 목록에서 뺐다(2026-11-01). 새 PC에서는 이 둘 때문에만 깔리던 scipy·scikit-learn·numba·llvmlite 등 17개 배포본(약 310MB)을 받지 않는다. 이미 깔린 PC에서는 지우지 않고 그대로 둔다(버전 확인 대상에서만 빠진다).
2. **음성 모델 확인**
   - `download_models.py --check`가 Small·Medium·Large(turbo) 체크포인트의 필수 파일(`model.bin`·`config.json`·`tokenizer.json`·어휘 파일)이 있는지 확인한다.
   - 하나라도 없으면 `download_models.py`가 고정 revision에서 받아 크기와 SHA256을 검증한다. 전체 약 3.6GB다.
     - 기준은 Git에 든 `models/MODEL_MANIFEST.json`이다(2026-11-01). 이미 있는 파일과 작은 설정 파일까지 모두 그 크기·SHA256과 맞춘다. 예전에는 Hugging Face 목록 API의 해시로만, 작은 파일은 크기로만 확인했다.
     - 큰 파일은 받은 구간을 `*.part.ranges`에 적고, 끊기면 남은 구간만 이어 받는다. 구간·파일마다 5번까지 2·4·6·8초 간격으로 다시 시도한다. 다 받았는데 해시가 다르면 그 파일을 버리고 처음부터 받는다. 요약 모델(`prepare_analysis.py`)의 GGUF·런타임도 같은 함수(`fetch_verified`)를 쓴다.
3. **분석 모델 확인**
   - `prepare_analysis.py --check`가 Harrier, Qwen3.5-4B GGUF, llama.cpp b11789 CPU 실행 파일을 확인한다. 종료 코드는 0 준비됨·1 받아야 함·2 설정 오류이며, 검사 중 예외는 2라 bat가 받지 않고 멈춘다(2026-11-03).
   - 빠진 것이 있으면 `prepare_analysis.bat /auto`로 준비하고, 과정은 `.state/analysis-setup.log`에 남긴다.
4. **서버 실행** (`run_windows.py`)
   - 실행기 잠금을 잡고, 이미 떠 있는 방울자막이 있으면 그 주소를 연다. 이때 bind 할 수 있는 빈 포트는 묻지 않는다(2026-11-03). Windows는 듣는 쪽이 없는 포트 연결을 약 2초 기다려, 예전에는 서버가 없을 때 21개 포트를 묻는 데만 약 17초가 걸렸다.
   - 없으면 8000~8020 중 빈 포트를 고른다.
   - 자식 프로세스 `--serve PORT`로 Uvicorn과 FastAPI를 띄운다.
   - 서버가 준비되면 전용 Chrome 프로필(`.state/chrome-profile`)로 창을 연다.
   - 서버가 이미 떠 있으면 그 서버를 연다.

전제와 한계:
- Python 3.12 x64는 미리 설치되어 있어야 한다.
- 인터넷은 첫 준비 때만 필요하다. 준비가 끝나면 오프라인으로 실행된다.
- 실행 중에는 모델을 내려받지 않는다. 선택한 모델 파일이 없으면 생성을 시작하지 않고 준비 방법을 안내한다.
- FFmpeg는 함께 배포하지 않는다. `subtitles/libass` 필터가 있는 FFmpeg가 PATH에 없으면 자막을 입힌 MP4 내보내기만 쓸 수 없다.
- 실패한 단계만 원인과 로그 위치를 보여 주고 창을 유지한다. 성공하면 키 입력 없이 진행한다.
- `start_windows.bat /banner-only`는 ASCII 배너만 출력하고 종료한다.
- 작업 폴더(`workspace/`)를 다른 위치로 옮겨도 된다. DB의 영상·MP4 경로는 절대 경로라, 서버 시작 때 `Store.relocate_media`가 옛 위치를 가리키는 경로를 새 위치로 고친다.
  - 이어 하기 체크포인트는 원본 영상의 경로가 아니라 SHA-256·크기로 같은 파일인지 본다(2026-11-01). 체크포인트 identity 에 `source_path`는 없다(2026-11-02 옛 형식 허용 삭제).
  - 원본 SHA-256은 영상마다 인식 전에 한 번만 계산한다(2026-11-03). Worker가 연 체크포인트를 `Checkpoints.transcribe`에 넘긴다. 예전에는 transcribe가 다시 열어 수 GB 영상을 처음부터 두 번 읽었다.
  - 끝나지 않은 작업 초기화 계획은 만들 때의 작업 폴더(`root`)를 함께 기록하고, 이어 갈 때 대상 경로를 지금 작업 폴더 기준으로 바꾼다. 바꾼 경로도 소유·링크 검사를 다시 거친다. `root`가 없는 예전 계획은 그대로 둔다.
  - 기록된 파일이 없고, 앱이 만든 폴더 구조(`uploads/<묶음>/<영상>/<이름>`, 옛 평면 `uploads/<영상>.<확장자>`, `outputs/<렌더>/subtitled.mp4`)대로 새 위치에 링크가 아닌 파일이 있을 때만 바꾼다.
  - 한계: 재개 체크포인트의 신원에는 원본 절대 경로가 들어 있어, 옮기기 전에 멈춘 영상은 재시작할 때 "처음부터" 확인을 받는다.

Rocky Linux(구현, 실기 미검증): 절차는 [README_DEPLOYMENT](../bangul-subtitle-windows/README_DEPLOYMENT.md)의 Rocky Linux 절에 있다.
- 실행: `bash start_linux.sh`. Python 3.12(`dnf install python3.12`)가 필요하다. 시스템 Python(3.6/3.9)은 `av`가 지원하지 않는다.
- llama.cpp b11789 공식 Ubuntu 빌드는 glibc 2.35라 Rocky 8/9에서 쓸 수 없다. 대상 기기에서 소스 빌드해 `tools/llama/llama-server`에 둔다.
- Linux에서는 CPU 전용 torch 색인을 추가해 CUDA 패키지를 받지 않는다. 고정 휠은 모두 manylinux_2_28 이하라 Rocky 8 glibc 2.28을 충족한다. 단 `kiwipiepy_model`은 소스 배포뿐이라 폐쇄망 설치 전 휠로 만들어 둔다.
- Chrome은 `google-chrome`·`google-chrome-stable`·`chromium-browser`·`chromium` 순으로 찾는다. 서버와 Chrome은 별도 세션으로 띄워 Ctrl+C·SIGTERM·SIGHUP이 같은 정상 종료 경로를 탄다.
- 내장 FFmpeg는 OS별 실행 파일(`ffmpeg.exe`/`ffmpeg`)만 찾는다. MP4 자막 입히기 글꼴은 Windows `Malgun Gothic`, Linux `Noto Sans CJK KR`(설치 필요)이다. Linux의 llama 최대 메모리는 `/proc/<pid>/status`의 VmHWM으로 기록한다.

### 3.2 서버 종료
- 헤더의 `서버 종료` 버튼은 `POST /api/server/shutdown`을 호출한다.
  - 토큰과 same-origin 검사에 더해 loopback 클라이언트인지 확인한다.
  - 종료 요청은 한 번만 받는다.
- 종료 순서:
  1. 202를 응답한다.
  2. 새 쓰기 요청을 503으로 거절한다.
  3. SSE와 ZIP 스트림을 닫는다.
  4. 열린 연결을 최대 5초 기다린 뒤, 다운로드·분석 모델·Worker를 정리하고 잠금을 해제한다.
- 정상 종료 코드 0이면 `server.json`을 지우고, 오류 창을 띄우지 않는다.
- 실행 중인 묶음은 일시중지(`request_stop`)로 바꾼 뒤 Worker를 멈춘다(`Worker.stop`, 2026-11-01). 지금 영상은 일시중지처럼 멈추고 묶음은 `stopped`로 남아 다음 실행에서 재시작·작업 초기화할 수 있다. Ctrl+C·창 닫기로 lifespan이 끝날 때(`Worker.close`)도 같다.
  - 예전에는 멈춤 신호만 켜서 지금 영상은 실패, 묶음은 `interrupted`가 됐고, 다음 시작의 복구가 대기 영상까지 실패로 바꿨다. 재시작·작업 초기화가 모두 409라 영상마다 재시도해야 했다.
- 서버를 다시 켜면 작업 토큰이 바뀐다. 열린 화면의 `api()`는 403을 받으면 `/api/config`에서 새 토큰을 받아 한 번만 다시 보낸다(2026-11-01). 예전에는 '새로고침' 안내로 끝나, 새로고침하면 저장하지 않은 편집이 사라졌다. 토큰이 그대로인 403(다른 사이트 요청 등)은 다시 보내지 않는다.
- 한계: Worker는 네이티브 연산이 끝나야 중단 요청을 확인한다. 그래서 종료 시간의 상한은 보장하지 않는다.
- Windows에서 서버 프로세스는 시작할 때 자기를 `KILL_ON_JOB_CLOSE` Job Object에 넣는다(`run_windows.kill_children_with_server`, 2026-11-01). 서버가 어떻게 끝나든(작업 관리자 종료·충돌·15초 강제 종료) llama-server·FFmpeg·파형 디코딩 자식이 함께 끝난다. 예전에는 정상 종료 때만 정리해, 남은 llama-server(약 3GB) 때문에 다음 실행이 메모리를 두 배로 썼다.
- POSIX(Rocky)에는 Job Object가 없어, 실행기의 `stop_server`가 마지막에 서버의 프로세스 그룹 전체를 SIGKILL 한다(서버가 이미 죽었어도, 2026-11-03). 서버는 새 세션으로 떠서 자식이 모두 그 그룹에 있다. 실행기 자체가 강제 종료되면 이 정리도 일어나지 않는다.

### 3.3 모델 파일
현재 고정한 모델 목록과 revision·크기·SHA256은 [`MODEL_FILES.txt`](../bangul-subtitle-windows/MODEL_FILES.txt)와 [`models/MODEL_MANIFEST.json`](../bangul-subtitle-windows/models/MODEL_MANIFEST.json)을 기준으로 한다.

| 역할 | 모델 | 경로 |
|---|---|---|
| 음성 인식 Small | `Systran/faster-whisper-small` | `models/small` |
| 음성 인식 Medium | `Systran/faster-whisper-medium` | `models/medium` |
| 음성 인식 Large (기본) | `mobiuslabsgmbh/faster-whisper-large-v3-turbo` | `models/turbo` |
| 목차 경계 | `microsoft/harrier-oss-v1-270m`, CPU float32 | `models/harrier` |
| 제목·전체 요약 | `unsloth/Qwen3.5-4B-GGUF` Q4_K_M, llama.cpp b11789 | `models/text-analysis`, `tools/llama` |

- 지원을 끝낸 음성 인식 모델(qwen3-asr·komix-medium·large-v3)의 코드는 2026-10-31에 삭제했다. 그 모델로 만든 과거 기록은 목록·결과 보기·수정 저장이 되고 모델은 `unsupported`로 표시되며, 재시도·재시작은 409로 막힌다.

## 4. 구조

### 4.1 백엔드 (`backend/app/`)

| 영역 | 모듈 |
|---|---|
| 앱·보안 | `main.py`: FastAPI 조립(서비스 생성 순서, 작업 토큰, same-origin·Host 검사, CSP nonce, 정적 파일). `instance_lock.py`(같은 데이터 폴더 중복 실행 방지), `api_models.py`(요청 본문 형식), `upload_routes.py`·`video_routes.py`·`batch_routes.py`·`batch_download_routes.py`·`analysis_routes.py`(API 등록) |
| 설정·공용 | `config.py`: 설정, 모델 경로 해석, FFmpeg 위치. `errors.py`(DomainError), `file_safety.py`(링크 검사·SHA256·원자적 쓰기), `json_text.py`(해시용 JSON), `diagnostics.py`(JSONL 진단 로그) |
| 저장 | `store.py`: SQLite WAL, `workspace/data/workspace.sqlite3`, 상태 전이. `store_schema.py`: 테이블·트리거·추가 마이그레이션<br>테이블: batches, jobs, segments, revisions, renders, inference_checkpoints, reset_intents, recognition_originals, analysis_requests, analysis_runs, summary_runs |
| 작업 실행 | `worker.py`(단일 직렬 Worker), `checkpoints.py`(재개 체크포인트), `recognition_model.py`(Whisper 래퍼 `text-context-v2`) |
| 입력 | `media_probe.py`, `upload_guard.py`, `upload_storage.py`, `upload_transfer.py`, `file_safety.py`, `waveforms.py` |
| 자막 | `segmentation.py`, `sentence_segmentation.py`, `adaptive_segmentation.py`, `subtitle_reflow*.py`, `segment_edits.py`, `subtitle_results.py`, `subtitle_exports.py`, `clip_retry.py` |
| 사전 | `term_dictionary.py`, `korean_review.py`, `dictionary_learning.py` |
| 묶음·다운로드 | `batch_routes.py`, `batch_download*.py`, `batch_export_plan.py`, `download_names.py`, `history.py`, `reset_jobs.py`, `workflow_status.py` |
| 목차 | `analysis_embedding.py`(Harrier 창 임베딩), `analysis_anchor.py`(reference 방식 계획: 압축 텍스트·Tier·청크·anchor 매칭·LABEL·REFINE·REBALANCE·자막 snap), `analysis_topics.py`(단계·체크포인트·검증), `analysis_model*.py`(llama.cpp), `analysis_service.py`(요청·실행)·`analysis_status.py`(화면 상태 판정)·`analysis_requests.py`·`analysis_schema.py`·`analysis_validation.py`, `analysis_compat.py`(결과 조립·km101 투영), `analysis_exports.py`, `analysis_routes.py` |
| 전체 요약 | `summary_service.py`, `summary_generation.py`, `summary_context.py` |

### 4.2 프런트엔드 (`frontend/`)
- 빌드 단계가 없는 정적 HTML·CSS·JS다.
  - 핵심 로직(classic `defer` 스크립트, 전역 공유): `app.js`(전역 state·API 도구·SSE·초기화), `queue-view.js`(처리 현황 목록), `generation-controls.js`(모델·분할 설정과 버튼 상태), `upload.js`(업로드·끌어다 놓기), `transcript.js`(자막 목록·편집·저장·비교), `downloads.js`(자막·MP4 다운로드, 마지막에 `init()` 호출)
  - 화면 단위: `segment-editor.js`, `video-review.js`, `analysis.js`, `whole-summary.js`, `history.js`, `batch-download.js`, `korean-review.js`, `dictionary-learning.js`, `file-waveforms.js`, `progress-status.js`, `server-control.js`, `theme.js`, `quality-analysis.js`, `subtitle-input-size.js`, `json-view.js`(결과 JSON 보기)
- 외부 라이브러리는 로컬에 번들한다. WaveSurfer 7.12.12는 SHA512 integrity와 라이선스를 함께 보관한다. Pretendard 글꼴도 로컬에 둔다. CDN은 쓰지 않는다.
- 디자인 기준은 [DESIGN.md](../DESIGN.md)와 [토큰](UI_THEME_TOKENS_20261029.json)이다.
  - 라이트(2026-10-31, 토스 디자인 시스템 TDS 팔레트): 바탕 grey-100 `#F2F4F6`, 흰 카드(그림자 없음, 8% 헤어라인), 글자 grey-900·grey-700·fg-tertiary, 선택 면 blue-50 `#E8F3FF`, 주요 버튼 blue-600 `#1065CC`, 초점·선택 테두리·진행 blue-500 `#3182F6`. 자간은 TDS 타입 램프(양 테마 공통). 상세는 [DESIGN](../DESIGN.md) 2절
  - 구성(양 테마 공통, 2026-10-31): TDS 앱 바(흰 상단 바·하단 경계), 처리 단계 progress-stepper(노드·연결선), 영상 상태 배지·개수 배지, 모서리 사다리(카드 20·조작 12·작은 조작 10·칩 999). 다크 파형 진행색은 `#3485FA`
  - 선택상자는 양 테마 공통의 안쪽 선 화살표를 쓴다. 라이트 색 변경은 다크 색과 기하를 바꾸지 않으며, 같은 페이지 테마 전환 시 약 1,800개 요소의 위치·크기·글꼴 차이 0건(1440·1024·375px)으로 확인했다.
  - 다크: 바탕 `#0F0F0F`, 헤더 `#141414`, 패널 `#202020`, 경계 `#363636`
  - 세부 결정과 측정은 [SIDEBAR_STATUS](history/SIDEBAR_STATUS_20261029.md), [THEME_POLISH](history/THEME_POLISH_20261029.md), [CONTROL_POLISH](CONTROL_POLISH_20261029.md), [BUTTON_STATES](BUTTON_STATES_20261029.md), [ROW_LAYOUT](ROW_LAYOUT_20261029.md)에 있다.

### 4.3 코드 스타일과 주석 기준 (2026-10-31부터)
새로 쓰거나 고치는 코드는 다음을 따른다. 본보기는 `backend/app/worker.py`, `analysis_service.py`, `frontend/transcript.js`다.
- **언어:** 주석·docstring은 한글로 쓴다. `logging` 로그 문구와 기존 화면 오류 문구는 바꾸지 않는다.
- **모듈 머리 설명:** `파일명 - 한 줄 역할`, 전체 흐름에서의 위치(누가 부르고 결과가 화면·파일·DB 어디에 나타나는지), 핵심 원칙, `의존:`.
- **중요한 함수:** 역할·호출·입력(단위: 초 / 정수 ms, revision)·출력·왜 필요한가·주의(불변 조건, 트랜잭션·스레드, 실패 시 동작, 막는 과거 결함, 테스트가 의존하는 이름)를 적는다. 뻔한 줄에는 달지 않는다.
- **서식:** 한 줄 한 동작이다. 세미콜론 연결, 한 줄 `if` 블록, 3단 이상 중첩 삼항은 쓰지 않는다. 축약 이름 대신 의미 있는 이름을 쓴다.
- **상수:** 매직 넘버는 이름 붙은 상수로 둔다. 근거 문서를 적고, 근거가 없으면 "경험적 값(검증 테스트)"이라고 밝힌다.
- **프런트엔드:** classic `defer` 스크립트다(ES module 아님). 테스트가 덮어쓰는 전역 `api`·`state`와 DOM id를 유지한다. DOM은 `node()`/`textContent`로만 만든다.

### 4.4 API

| 범주 | 엔드포인트 |
|---|---|
| 설정·서버 | `GET /api/config`, `POST /api/server/shutdown` |
| 업로드 | `POST /api/uploads` |
| 묶음 | `GET /api/batches`, `/{id}`, `/{id}/events`(SSE)<br>`POST .../start`, `/stop`, `/restart`, `.../reset-plan`, `/reset` |
| 일괄 다운로드 | `/api/batches/{id}/download-plan`, `/downloads`, `/api/batch-downloads/{id}`(`/cancel`, `/file`) |
| 영상 | `/api/videos/{id}/` 아래: `retry`, `waveform`, `subtitles`(GET·PUT), `clip-retry`, `reflow`, `review`, `download`, `preview`, `render`, `dictionary-candidates`, `dictionary-register` |
| 목차·요약 | `/api/videos/{id}/analysis`(GET·POST, `/cancel`, `/download`), `/api/videos/{id}/summary`(GET·POST, `/cancel`), `PUT /api/videos/{id}/overview`(수정 모드에서 고친 목차 제목·소제목·구간 요약과 전체 요약·태그 저장) |
| 기타 | `/api/clip-retries/{id}`, `/api/renders/{id}`, `/api/history` |

## 5. 처리 순서와 음성 인식

### 5.1 영상별 처리 순서 (구현)
단일 Worker가 영상 하나를 끝까지 처리한 뒤 다음 영상을 시작한다.

1. 음성 인식
2. 목차 창 신호(Harrier)
3. 목차 계획·제목·소제목·구간 요약(Qwen anchor)
4. 전체 요약·키워드(Qwen)

모델 자원 관리:
- STT 모델은 목차 단계 전에 해제한다. 큐가 비어 쉴 때도 텍스트 모델과 함께 해제한다(2026-11-03). 예전에는 마지막 영상이 음성 인식에서 실패하는 등 목차 단계를 거치지 않으면 다음 작업까지 메모리에 남았다.
- Qwen은 한 영상의 제목과 요약에서 같은 프로세스를 함께 쓰고, 다음 STT 전에 종료한다.
- MP4 렌더와 구간 다시 인식도 같은 큐를 쓴다.

화면 표시와 상태:
- 처리 단계 4개의 이름(2026-11-01 개편, 사용자 지시): 음성 추출 / 자막 생성 / 목차 구성 / 내용 요약. 서버 처리 순서는 그대로이고 화면 판정만 바뀌었다(`progress-status.js`).
  - 음성 추출: 인식 모델 준비와 오디오 디코딩·음성 구간 검출(`processing_phase` `model_loading`·`audio_analysis`). 모델 준비를 여기에 넣어야 단계가 거꾸로 움직이지 않는다.
  - 자막 생성: 인식 창 진행과 저장(`transcription`·`saving`). 멈추거나 실패한 영상은 `progress>0`이면 이 단계로 본다.
  - 목차 구성: 창 신호 계산(`chapter_*`, Qwen 단계 제외).
  - 내용 요약: Qwen 목차 계획·제목·소제목·구간 요약과 영상 전체 요약(`chapter_titles*`, `summary_*`). 이전의 '목차별 제목 생성'·'영상 전체 요약 생성' 두 단계를 합쳤다.
- 상태 표시는 대기·진행 중·완료 세 가지뿐이다.
- **기준 영상(2026-11-02, 사용자 지시):** 처리 현황(단계 4개·오류 띠·`#elapsed`)은 영상 목록에서 고른 영상, 곧 검토 영역에 띄운 영상 기준이다. 영상을 고르면 검토 영역과 함께 바로 바뀐다(`selectJob` → `renderProgress` → `ProgressStatus.render(batch, selectedId)`). 고른 영상이 없을 때만 처리 중 → 대기 → 마지막 완료 영상 순으로 스스로 고른다. 진행 중 빛은 고른 영상이 처리 중일 때만 켜진다. `N개 완료`는 묶음 전체 수다.
- 처리 현황 제목 오른쪽에는 `#elapsed`만 표시한다(확정, 2026-10-30).
  - 고른 영상이 처리 중이면 `경과 mm:ss`, 다른 영상을 처리 중이면 '다른 영상 처리 중', 그 밖에는 작업 시작 전·일시중지됨·다음 영상 준비 중·처리 종료·분석 미완료를 표시한다.
  - 별도 묶음 상태 문구와 하단의 '실패 N개' 행은 두지 않는다. 실패는 영상 목록 상태와 오류 안내로 확인한다.
- 헤더 설명 문구는 'AI 기반 영상 분석 프로그램 | 디지털러닝센터 제작'이다.
- `jobs.state=completed`는 자막 저장 완료를 뜻한다.
- 영상의 `완료` 표시와 완료 건수는 현재 저장 버전의 목차·제목·전체 요약이 모두 성공했을 때만 센다.
  - GET과 SSE 응답에 `workflow_state/phase/error/finished`를 제공한다.

일시중지와 실패:
- 일시중지 요청 시점의 단계별 동작 (2026-10-31부터, 사용자 결정):
  - **목차·제목·요약:** 바로 멈춘다. `Analyses.pause`·`Summaries.pause`가 llama-server를 닫아 생성 중인 요청을 끊고, 실행을 `cancelled`가 아니라 `queued`로 되돌린다. 재시작하면 체크포인트(창 신호·완료한 목차)부터 이어 한다.
  - **음성 인식:** 지금 디코딩 중인 30초 창이 끝나면 멈춘다(보통 수 초). 처음 오디오 디코딩·모델 로딩 중이면 그 단계가 끝날 때까지 기다린다.
  - 실행이 실제로 멈출 때까지 묶음은 `stop_requested`(일시중지 처리 중)다. Worker가 멈춘 뒤 `finish_batch`로 `stopped`를 확정한다(묶음 처리 중이든, 큐로 들어온 단독 목차·요약 실행이든).
  - 일시중지·초기화 중인 묶음과 휴지통에 있는 묶음의 대기 실행은 Worker가 시작하지 않는다. claim할 때 묶음 상태를 확인한다.
- 초기화 중이거나 초기화가 실패한(`resetting`·`reset_failed`) 묶음의 영상은 재시도할 수 없다(409, 2026-11-03). 예전에는 재시도가 묶음을 `running`으로 돌려 옮기던 파일이 다시 생기고, 그 묶음은 다시 초기화할 수 없었다.
- 일시중지된 작업은 처리 단계(음성 추출·자막 생성·목차 구성·내용 요약)와 관계없이 재시작하거나 작업 초기화할 수 있다.
  - 초기화는 시작 전 대기 중인 목차·요약 요청(pending·queued)을 같은 트랜잭션에서 취소하고 진행한다(`reset_jobs._cancel_waiting_runs`).
  - 실제 실행 중인 목차·요약·MP4 렌더·ZIP이 있을 때만 끝난 뒤 초기화하라고 409로 안내한다.
  - 기록 관리에서 휴지통으로 옮길 수도 있다. 일시중지 작업의 대기 목차·요약은 삭제를 막지 않고 그대로 두며, 복원 후 재시작하면 이어서 처리된다(`history.History.busy`).
  - 모델 없음·설정 바뀜으로 보류된(`blocked_reason`이 있는) 대기 목차·요약도 휴지통 이동을 막지 않는다(2026-11-03). 예전에는 완료된 묶음이 이 요청 때문에 영원히 휴지통으로 가지 못했다. 휴지통의 묶음은 Worker가 가져가지 않고, 복원하면 요청이 그대로 남아 있다.
  - 영구 삭제·초기화는 모델 이력 JSON(`model_metadata/<ID>.json`)이 손상돼도 막히지 않는다(2026-11-03). 그 파일도 지울 대상이라 DB 행만 보고 진행한다(`ResetJobs.manifest`).
  - 휴지통에서 '선택 영구 삭제'를 하면 앱이 보관한 업로드 사본·자막·목차·요약·MP4·체크포인트를 디스크와 DB에서 지운다(2026-11-01, `POST /api/history {action: 'purge'}` → `ResetJobs.purge`). 작업 초기화와 같은 소유 확인·격리·삭제 단계를 쓰고, 상태 대신 '휴지통에 있음'과 진행 중 아님을 확인한다. 되돌릴 수 없어 확인 창에 그렇게 알린다. PC의 원본 영상 파일은 지우지 않는다. 묶음 하나가 지우다 실패하면 그 묶음은 휴지통에 남고, 다시 영구 삭제하면 기록된 단계부터 이어 간다.
- 목차·요약의 일반 실패는 원문을 보존하고 다음 영상으로 넘어간다.
- 로컬 모델이 없어 요청이 pending이면 현재 영상에서 기다린다(5초 간격으로 재확인). 재확인할 때 남은 목차·요약 요청 행(pending·queued·running)이 없는 앞 영상은 다시 검사하지 않는다(`Worker._derived_done`, 2026-11-03). 다시 요청한 영상은 요청 행이 생겨 그대로 이어서 처리된다.
- 요청 뒤 설정이 바뀌어(CONFIG_CHANGED, 업데이트 뒤 재시작 등) 막힌 목차·요약 요청은 기다리지 않고 다음 영상으로 넘어간다(2026-11-01). 사용자가 다시 요청해야 풀리는 상태라, 기다리면 묶음이 영원히 '실행 중'이고 다른 시작·재시도도 409였다.
- 세부 규칙: [WORKFLOW_STATUS](WORKFLOW_STATUS_20261029.md)

### 5.2 음성 인식 (구현)
- **설정:** faster-whisper/CTranslate2, int8, 한국어, beam 5, VAD, 단어 시각.
- **모델 선택:** 생성을 시작하기 전에 고르고, 시작한 작업에서는 잠근다. 재개와 재시도는 그 작업에 저장된 모델을 그대로 쓴다.
- **어댑터 `text-context-v2`:** 앞 창에서 넘겨받는 prompt에서 timestamp token과 쉼표가 들어간 token(어휘 30개)을 뺀다. 마침표·낱말 문맥은 그대로 넘긴다.
  - timestamp 제거(v1, 2026-10-26)는 앞 구간의 시각 패턴이 뒤로 번지는 것을 줄인다.
  - 쉼표 제거(v2, 2026-11-02)는 쉼표 많은 문맥을 모델이 따라 해 쉼표가 늘고, 그 출력이 다시 문맥이 되는 고리를 끊는다. 4시간 rs101에서 3시간 10분 뒤로 거의 어절마다 쉼표가 붙었다(8.2).
  - 대안: 문맥을 통째로 끄면(`condition_on_previous_text=False`) 2026-10-26 조사에서 18초 긴 자막이 생겼다. 일정 간격마다 문맥을 비우는 안은 간격을 따로 정해야 하고 비우기 전까지 고리가 다시 자랄 수 있다. 쉼표만 빼는 쪽이 원인 토큰만 끊고 나머지 문맥은 지킨다.
  - 정책 이름은 체크포인트 identity에 들어간다. v1로 중단된 작업은 이어 하지 않고 처음부터 재시작을 확인받는다. 완료된 결과는 바뀌지 않는다.
  - 한계: 잘못 들은 낱말(예: rs101 후반의 '재엄소')이 문맥으로 이어지는 것은 그대로다. 물음표 등 다른 문장부호가 같은 식으로 번지는지, 4시간 전체를 다시 인식했을 때의 결과는 확인하지 않았다.
- **CPU 스레드:**
  - 기본값은 논리 프로세서 전체(`os.cpu_count()`)이고, `SUBTITLE_CPU_THREADS`를 지정하면 그 값을 쓴다.
  - `/api/config`의 `worker.cpu`는 논리 수, 설정값, 로드된 모델에 실제로 적용된 값을 따로 보여 준다.
  - 전체 스레드 사용은 코어 제한을 없애 달라는 사용자 요청을 반영한 것이다. 가장 빠른 값이라는 실험 결론은 아니다. 근거: [CTranslate2 병렬 처리](https://opennmt.net/CTranslate2/parallel.html)
- **오디오 트랙 검사:**
  - 등록할 때 오디오 트랙이 없으면 거부하고, 여러 파일을 함께 올렸으면 해당 파일만 제외한다.
  - 추론을 시작하거나 재시도할 때 모델을 로딩하기 전에 다시 검사한다.
  - 트랙이 있다고 해서 실제 음성이 있거나 디코딩이 정상이라는 보증은 아니다.
- **미측정:** 세 모델의 같은 영상 기준 속도·메모리·품질 비교는 하지 않았다.

### 5.3 자막 분할과 과분할 복구 (구현)
- **분할 방식:** 자동, 가독성(실험), 시간. 문장 방식은 화면에서 뺀 뒤 2026-11-02 코드에서도 삭제했고, 옛 작업의 `sentence` 값은 읽을 때 `auto`로 본다.
- **원본 분리:** 자동·가독성은 불변 인식 원본(`recognition_originals`)과 표시·편집용 자막을 따로 둔다.
- **재구성 대상:** 반복되는 짧은 1~2어절 구간과 8초 또는 48자를 넘는 구간.
  - 원문 span과 실제 단어 시각, Kiwi를 써서 재구성한다.
  - 원문을 새로 생성하거나 시각을 비례 보간하지 않는다.
  - 안전한 후보가 없으면 원래 구간을 유지하고 `분할 검토 필요`로 표시한다.
- **audit:** v2 JSON audit에 원본 해시, 정책, 변환 span, 거부 이유를 저장한다. audit 저장이 실패하면 변환을 채택하지 않는다.
- **시간 분할:** 길이 0인 단어(시점만 있는 단어)나 1ms 이내 겹침 단어로 새 구간을 열지 않는다. 길이 0 자막이 생겨 영상 전체 생성이 실패하던 결함을 2026-10-31에 고쳤다.
- **기존 결과 복구:** 자막 수정 → 자막 자동 정리 → 확인하고 초안에 적용 → 변경 저장. 결과는 새 revision으로 저장되며 실행 취소를 지원한다.
- **상세:** [SEGMENTATION_REPAIR](SEGMENTATION_REPAIR_20261026.md)

### 5.4 구간 다시 인식 (구현)
- **대상:** 저장된 30초 이하의 자막 구간.
- **처리:** 앞뒤 15초를 포함한 최대 60초를 16kHz로 읽어, 그 영상에 저장된 모델로 다시 인식한다.
- **반영:** 결과는 후보로만 보여 준다. 사용자가 확인해야 초안에 반영되고, 저장은 기존 변경 저장과 revision 충돌 검사를 거친다.
- **제한:** 한 번에 하나만 실행한다. 완료 항목은 30분 뒤 정리하고 최대 10개만 둔다. 서버를 재시작하면 대기·결과가 사라진다.
- **오류 기록:** `.state/clip-retry-errors.jsonl`에 단계·예외 종류·코드만 남긴다. 자막과 모델 응답 본문은 기록하지 않으며, 4MiB에서 회전하고 이전 3개를 보존한다.
- **의심 문자 표시:** `�`, 히브리·아랍·키릴 문자가 연이어 나오면 검토 단서로 표시한다. 오류로 단정하거나 삭제하지는 않는다.

## 6. 검토 화면 (구현)

- **영상 플레이어:**
  - 영상을 고르면(업로드 직후 포함) 펼친 상태로 시작한다. 자동 재생은 하지 않는다. 자막 시간 버튼을 누르면 그 시점으로 이동해 재생하고, 접혀 있었으면 펼친다.
  - 접으면 재생을 멈춘다. 다른 영상을 고르면 다시 펼친 상태로 돌아간다.
- **플레이어 자막:**
  - 영상을 고르면 CC와 `현재 자막 따라가기`가 켜진 상태로 시작한다. 같은 영상 안에서 사용자가 끈 상태는 유지한다.
  - 일반 화면에서는 영상 하단에 별도 레이어로 자막을 표시한다. 전체화면과 PiP에서는 브라우저 기본 CC를 쓴다.
- **자막 행:**
  - 번호·시간 버튼·본문의 3열 grid이고, 시간 열 너비는 112px로 고정한다.
  - 시간 버튼은 시작 시각을 가장 가까운 초로 반올림해 표시하지만, 클릭하면 원래 밀리초 시각으로 이동한다.
  - 줄 앞 공백은 화면에서만 숨기고, 원문·편집·출력에는 그대로 둔다.
- **목차/요약 패널(2026-11-02, 사용자 지시로 전체 요약·목차 버튼을 하나로 합침):**
  - 검토 머리의 `목차/요약` 버튼(`#overview-toggle`)으로 자막 오른쪽 곁 패널의 `#overview`를 연다. 처음에는 숨겨져 있고, 결과 JSON 보기와 번갈아 하나만 보인다.
  - 위 칸은 전체 요약(`#whole-summary`, `whole-summary.js`), 아래 칸은 목차(`#chapter-navigation`, `analysis.js`)다. 목차마다 시각·제목 이동 버튼 아래에 목차별 요약(목차 결과의 `summary`, 서버가 이미 내려 주는 값)을 글로 붙인다. 요약이 빈 목차는 글이 없다. 보기 모드에서는 소제목(`subtitle`)과 태그가 보이지 않는다.
  - 각 칸의 생성·갱신·취소 버튼과 상태 문구는 그 칸 안에 있고, 준비가 끝나면 숨는다.
  - 닫는 방법은 닫기 버튼, 버튼 다시 누르기, Escape다. 닫으면 편집 중이던 자막 입력칸, 없으면 버튼으로 초점이 돌아간다. 패널을 열고 닫아도 자막 스크롤 위치는 바뀌지 않는다. 다른 영상을 고르면 닫히고, 같은 영상의 저장(revision 변경)으로는 닫히지 않는다.
  - **수정 모드(2026-11-03, 사용자 지시):** 따로 버튼을 두지 않는다. 기존 `수정` 버튼을 누르면 패널이 함께 열려 `목차/요약` 버튼이 눌린 상태(`aria-expanded=true`)가 되고, 목차마다 제목(80자)·소제목(한 줄에 하나)·구간 요약 입력칸, 위 칸에 전체 요약·태그(쉼표 구분) 입력칸이 생긴다(`analysis.js beginEdit`, `whole-summary.js`). 초안은 `state.overviewDraft`이며 `변경 저장`의 대상에 들어간다(`dirty()`).
  - 목차가 준비되지 않았거나 갱신 필요면 입력칸 없이 상태만 보인다. 전체 요약이 준비되지 않았으면 요약 입력칸만 없다. 구간 나누기·합치기·시간 수정을 하면 목차가 낡으므로 입력칸을 숨기고 목차·요약 초안은 보내지 않는다.
  - `변경 저장`은 ① 자막이 바뀌었으면 `PUT …/subtitles` ② 목차·요약이 바뀌었으면 `PUT …/overview` 순서로 보낸다. ②가 실패하면 ①은 저장된 채로 수정 모드와 목차·요약 초안을 남기고 오류를 알린다. `취소`는 두 초안을 모두 버린다.
  - 문구만 고친 자막 초안이 있어도 목차·요약 칸에 '미저장 수정은 반영되지 않습니다' 안내나 '저장본 기준' 배지를 띄우지 않는다(저장해도 결과가 낡지 않기 때문).
- **목차 제목 배치:**
  - 목차의 `owned_segment_ids` 첫 ID에 해당하는 자막 앞에 제목을 넣는다.
  - 저장하지 않은 구간·시간 변경이 있으면 목차 이동을 잠근다.
- **원본 비교:**
  - 병합·분할한 저장본은 `source_ids`로 불변 원본에 연결해, 연결 묶음 단위로 비교한다.
  - 인덱스나 시간 근접도로 대응을 추정하지 않는다. 상세는 [SUBTITLE_COMPARISON_FIX](history/SUBTITLE_COMPARISON_FIX_20261029.md)에 있다.
- **처리 현황 진행 중 빛:**
  - 켜지는 조건(`progress-status.js`): 단계가 진행 중이고, 묶음이 실행 중이며, 마지막 SSE 수신이 5초 이내일 때만 `data-pulsing=true`다. SSE는 1초 간격이다.
  - 동작 줄이기(`prefers-reduced-motion: reduce`)에서도 같은 빛(`stage-glow`)을 낸다(2026-11-02, 사용자 결정: Windows 설정과 상관없이 빛이 보여야 한다). 예전에는 애니메이션을 끄고 정지된 노드만 남겼다.
  - 근거: 다른 Windows PC에서 새로 설치한 뒤 4시간 영상의 음성 추출·자막 생성 단계가 깜빡이지 않았다는 보고가 있었다. 단계 이동은 정상이었으므로 상태 계산이 아니라 표시 조건 문제로 좁혔다. 코드상 Windows '애니메이션 효과'가 꺼진 PC에서는 Chrome이 동작 줄이기로 보고해 빛이 꺼진다. 빛은 box-shadow라 노드의 위치·크기는 바뀌지 않는다. 대안(동작 줄이기에서는 밝기만 오르내리기)은 원래 빛과 달라 보여 쓰지 않았다. 한계: 동작 줄이기를 켠 사용자에게도 번지는 빛이 보인다.
  - 측정(2026-11-02, 이 PC: CPU 16스레드·GPU 없음·turbo): 26분 강의를 이어 붙인 4시간 영상으로 격리 서버를 띄우고 Chrome에서 1초마다 표본을 기록했다. 5분(306표본, 모델 준비→음성 추출→자막 생성 2%) 동안 SSE 최대 간격은 2.05초였고, 진행 중 단계는 모든 표본에서 `data-pulsing=true`·애니메이션 실행 중이었다. 즉 이 PC에서 SSE 지연(5초 초과)으로 빛이 꺼지는 경우는 재현되지 않았다.
  - 한계: 보고한 PC의 실제 설정은 확인하지 못했다. 그 PC에서 고친 뒤에도 깜빡이지 않으면 Console에서 `matchMedia('(prefers-reduced-motion: reduce)').matches`, 단계의 `data-pulsing`, SSE 간격을 확인한다. 더 느린 PC에서 SSE가 5초 넘게 끊기는 경우는 측정하지 않았다.
- **파형:**
  - 검토 영역의 선택 영상에 실제 오디오 파형을 표시한다(2026-11-01, 사이드바 처리 현황에서 옮김).
    - 위치: 영상 오른쪽 도구 칸의 파형 카드(`#review-waveform`, 높이 112px, 2026-11-02에 머리 줄을 없애고 64px에서 키움). 사이드바 처리 현황에는 진행 막대·%·파형을 두지 않고 단계 목록만 둔다(사용자 지시).
    - 처리 중인 영상: 서버가 확인한 음성 인식 진행률을 칠하고 상태 줄에 `자막 생성 N%`를 보인다(`role=progressbar`).
    - 처리가 끝난 영상: 영상 재생 위치를 칠하고 1px 위치선을 보인다. 파형을 누르면 그 시각으로, ←/→는 5초, Home/End는 처음·끝으로 이동한다(`role=slider`, 사용자 결정). 이전 원칙('재생 위치가 파형을 움직이지 않는다')은 처리 중 영상에만 남는다.
    - 대기·일시중지·실패 영상도 회색 파형을 받아 보인다. 파형을 못 그리면 상태 줄에 '파형을 표시할 수 없습니다'를 붙인다(처리 중이면 진행률 글자는 남김).
    - 근거: 영상 오른쪽 빈 공간을 쓰므로 검토 목록 높이가 줄지 않고, 끝난 영상에서는 말소리·무음 구간을 보고 바로 이동하는 탐색 도구가 된다. 한계: 처리 중인 영상과 다른 영상을 보고 있으면 퍼센트는 보이지 않는다(단계 목록의 진행 중 빛과 영상 목록 배지로 확인).
    - `tests/run_waveform_browser.py`는 theme.spec 이 쓰는 합성 서버(`--serve`)만 남겼다(옛 사이드바 파형 기준의 CDP 검사 모드는 2026-11-02 삭제).
    - 서버가 8kHz mono로 스트리밍 디코딩해 8,192개 버킷마다 RMS(평균 음량)를 구하고, 가장 큰 버킷 RMS를 1로 맞춰 `[-v, v]` 쌍으로 보낸다(응답 `version` 2). 무음이면 모두 0이다.
    - 근거(2026-10-31 측정): 예전 방식(버킷별 최소·최대 봉우리)에서는 크게 녹음돼 샘플의 4.6%가 잘린(클리핑) 강의 영상(서양철학, 31분, 버킷 0.225초)의 말소리 버킷마다 봉우리가 최대치에 닿았다. 그래서 높이 중앙값 1.0, 최대의 80% 이상 버킷 61%로 사각형처럼 보였다.
    - 새 방식에서 그 영상은 버킷 중앙값 0.23·80% 이상 2.1%다. 다른 평가 영상 3개(클리핑 0%)는 0.13~0.24·0~0.4%다.
    - 화면처럼 300픽셀로 모아 그린(픽셀마다 최대) 높이 중앙값: 서양철학 0.72, 마케팅 0.63, 회귀분석 0.44, 기술창업 0.38. 예전 방식은 서양철학 1.00, 마케팅 0.89, 회귀분석 0.34였다.
    - 사용자 선택(2026-10-31): 처음 적용한 'RMS 99.5 백분위 기준 + 제곱근' 방식은 다른 영상까지 뚱뚱해 보였다(같은 기준 0.83~0.91). 그래서 네 방식을 실제 영상으로 비교한 뒤 사용자가 이 방식을 골랐다.
    - 동시 추출은 1개, 메모리 LRU 캐시는 16개, 길이는 5시간 이하만 지원한다(2026-11-02 3시간 → 5시간, 사용자 지시: 4시간 강의 대비).
    - 저장(2026-11-03, 사용자 지시 "파형을 다시 추론하지 말고 저장해 두었다가 바로 보이게"): 만든 칸별 음량을 `data/checkpoints/<작업 ID>/waveform-<원본 SHA-256>.npy`(float64 8,192개, 약 64KB. 응답이 새로 추출한 것과 똑같도록 정밀도를 줄이지 않는다)에 원자적으로 저장한다. 요청은 메모리 캐시 → 저장 파일 → 디코딩 순으로 찾고, 디코딩한 결과는 저장한다.
      - 저장하는 것은 화면과 같은 8kHz 추출 결과뿐이라, 저장본을 써도 파형 모양은 그대로다(사용자 요구: 모양이 바뀌면 안 된다).
      - 기각한 대안: 음성 인식이 이미 디코딩한 16kHz 오디오로 미리 만들기. 8kHz 리샘플이 없애는 4kHz 위 성분까지 들어가 모양이 달라졌다. 실제 영상 3개를 256칸으로 모아 비교(2026-11-03): 회귀분석 최대차 0.010, 인공지능 동향 0.205(상관 0.9866, 눈에 띄게 다름), 법정공통교육_3 0.050. 합성 사인파 테스트로는 이 차이가 드러나지 않았다.
      - 파일 이름의 원본 해시가 다르거나, 모양(8,192)·값 범위(0~1)가 어긋나거나, 링크면 쓰지 않고 다시 만든다. 저장에 실패해도 그 응답은 보낸다.
      - 체크포인트 폴더에 두므로 완료 정리(`cleanup_completed`)는 지우지 않고, 작업 초기화·영구 삭제가 폴더째 옮기고 지운다.
      - 원인(고치기 전): 결과를 서버 메모리에만 두어 서버를 다시 켜거나 다른 영상 16개를 열면 다시 디코딩했다. 그동안 '오디오 추출 중'이 떴고, 동시 추출 1개라 다른 영상을 열어 두면 429로 1.5초씩 더 기다렸다.
      - 한계: 한 번도 열지 않은 영상(이 변경 전에 처리한 영상 포함)은 처음 열 때 한 번 디코딩한 뒤부터 바로 뜬다.
    - 다른 파형을 만드는 중이면 서버는 429를 준다. 화면은 1.5초 간격으로 포기하지 않고 다시 묻는다(2026-11-01). 예전에는 진행 상황이 올 때마다 바로 다시 물어 3번을 2초 안에 쓰고 '파형을 표시할 수 없습니다'로 굳었다. 다른 탭이 같은 때 파형을 만들면 이 경우가 생긴다.
    - 같은 영상 요청은 429 대신 돌고 있는 추출을 기다려 그 결과를 받는다(2026-11-01). 다른 영상 요청만 429다.
    - 브라우저가 요청을 버리면(새로고침·영상 전환·탭 닫기) 서버가 알아채고 디코딩 자식 프로세스를 끝낸다. 측정: 끊은 뒤 0.23초에 자식이 사라졌다.
    - 2026-11-01 전까지는 알아채지 못했다. 보안 검사가 `@app.middleware('http')`(Starlette BaseHTTPMiddleware)였고, 그 아래에서는 엔드포인트의 `request.is_disconnected()`가 끊김을 보지 못한다(미들웨어 없는 앱 1.0초, 이 앱 8초 동안 못 봄). 그래서 버려진 추출이 끝까지 돌았다. 보안 검사를 순수 ASGI 미들웨어(`main.SecurityGuard`)로 바꿔 고쳤다(같은 측정에서 1.08초에 감지). 진행 상황 SSE 같은 스트리밍 응답은 원래 영향이 없었다.
    - 디코딩은 요청마다 자식 프로세스(`python -m backend.app.waveforms <경로> <길이>`)가 하고 칸별 음량만 돌려준다(2026-11-01). 서버 스레드에서 돌리면 같은 프로세스의 음성 인식 스레드와 GIL을 다퉈, 인식 중인 영상의 파형이 몇 분씩 늦었다(8.3). 자식 시작에 약 1.5초가 더 든다(numpy·PyAV 불러오기). 취소·release·서버 종료는 자식을 끝내 파일을 놓게 한다.
    - 작업 초기화(작업 중단)는 파일을 옮기기 전에 `Waveforms.release`로 그 묶음 영상의 추출을 멈추고 새 추출을 막는다(422, 화면은 기본 진행 표시). 추출이 영상을 연 동안 Windows는 그 폴더를 옮기지 못한다.
  - 색은 테마 토큰(`--color-wave`, `--color-progress`)이다: 라이트 미진행 `#B0B8C1`·진행 `#3182F6`, 다크 미진행 `#64748B`·진행 `#3485FA`. 테마를 바꾸면 불러온 파형은 다시 받지 않고 색만 다시 칠한다. 진행률은 확인된 서버 값까지만 650ms 동안 보간한다.
  - 지원하지 않는 경우에는 임의 파형을 만들지 않고 '파형을 표시할 수 없습니다'를 보인다.
  - WaveSurfer의 Shadow DOM 스타일에는 응답마다 만든 CSP nonce만 허용한다.
- **테마:**
  - 라이트·다크를 전환하는 `role=switch` 버튼이 있다.
  - 선택은 origin별 `bangul-ui-theme`에 저장한다. 테마를 바꿔도 크기·위치·간격은 바뀌지 않는다.
- **작업 기록:** 작업 기록을 숨기거나 복구할 수 있다(`history.py`, `history.js`).

## 7. 목차와 전체 요약

### 7.1 목차 (구현, schema v5 / `anchor_chapters`, 2026-11-01 reference 방식으로 교체)
reference(water_STT)의 anchor 방식을 로컬 CPU Qwen에 맞게 옮긴 것이다(사용자 확정: 슬라이딩 창 임베딩 비교로 의심 구간을 고르고 LLM이 판단해 나눈다). 모듈은 `analysis_anchor.py`(계획)·`analysis_topics.py`(단계·체크포인트·검증)다. 처리 순서:
1. 자막 snapshot을 만든다. 단어 시각은 인식 직후(revision 0)에만 인식 원본(`recognition_originals`)의 것을 쓰고, 사용자가 저장한 자막은 줄 문구를 시간에 비례해 어절로 나눈다(고친 문구가 제목·요약에 반영되게).
2. **창 신호(Harrier):** 영상 길이별 창(30분 미만 30초, 2시간 미만 60초, 그 외 90초)을 15초 간격으로 임베딩해 이웃 창 유사도의 TextTiling depth 점수를 만든다. 단어 10개 이하·60초 미만이면 없음. 진행률 .25 체크포인트.
3. **압축 텍스트·Tier·청크(Qwen 입력):** 10초마다 `[HH:MM:SS] 텍스트` 줄로 압축하고, 영상 길이(10/30분)와 압축 길이(4,000/12,000자)로 T1~T3를 정한다. 압축 텍스트가 5,000자를 넘는 청크는 신호가 센 곳(간격 180초 이상)에서 둘로 나눈다(최대 12청크). **12청크에 닿아도 PLAN 프롬프트가 문맥에 안 드는 청크는 같은 방법으로 더 나눈다**(2026-11-02, `split_chunks(fits=…)`). 예전에는 4시간 영상의 청크(약 9,400자)가 넘쳐 뒤가 잘렸다. 문맥에 드는 영상은 청크가 예전과 같다. reference의 T1 70,000자 상한은 Qwen 문맥(8,192)에 들어가지 않아 쓰지 않는다.
4. **PLAN:** 청크마다 Qwen에 압축 텍스트·권장 구간 수(T1 2~6, T2/T3 청크 길이별 1~3)·**임베딩 경계 후보 시각(상위 8개)**을 주고 "각 구간 시작 발화의 첫 6~10단어"(anchor_text)를 JSON 스키마로 받는다. 후보를 프롬프트에 넣는 것은 reference 현 코드에 없던 부분이다.
5. **anchor → 시각:** anchor를 그 청크 안의 단어 목록에서만(REFINE의 새 anchor는 두 구간 안에서만, 2026-11-03) 6~10단어 창 퍼지 매칭(difflib, 유사도 .80 이상)으로 찾아 그 단어의 시작 시각을 경계로 쓴다. 첫 anchor는 청크 시작에 고정, 못 찾은 anchor는 이웃 사이 균등 분할, 모든 경계는 다음 단어 시작으로 snap, 30초보다 가까운 경계는 버린다.
6. **LABEL:** 구간마다 원문 전체를 주고 제목(20자)·소제목 3~10개·구간 요약(150자)을 JSON 스키마로 받는다.
   - **소제목 개수(2026-11-03, 사용자 지시):** reference 원문은 "2~4개"이고 스키마도 `maxItems=4`라, 문법 제약 디코딩 때문에 열거형 구간(예: 예방 수칙 10가지)도 4개에서 끊겼다(실영상 결과 40개 목차 모두 3~4개). 지금은 스키마 `minItems=3, maxItems=10`, 프롬프트는 "실제로 다룬 수만큼 3~10개, 열거된 항목은 항목마다 하나씩(예: 수칙 10가지면 10개)"이다. `LABEL_MERGE_PROMPT`도 같다.
   - 파이프라인 이름(v8)은 올리지 않았다(사용자 결정). 기존 목차는 3~4개인 채로 '준비됨'이며, 새로 만드는 목차부터 적용된다. 그래서 같은 v8 결과라도 이 변경 전후로 소제목 규칙이 다르다.
   - 검증: 단위 테스트는 모델 대역이라 개수 변화를 보지 못한다. 4B 모델이 열거형 구간에서 실제로 10개를 다 내는지, 최소 3개 쪽으로 쏠리는지, LABEL 시간이 얼마나 늘어나는지는 실제 모델 실행으로 확인해야 하며 아직 하지 않았다. 판정 기준: 수칙·단계를 열거하는 구간에서 소제목 수가 열거 항목 수(최대 10)에 맞고, 열거가 없는 구간은 3~5개. 제목이 비었거나 원문에 없는 숫자·한자·번역이면 실패 대신 원문 첫 문장 20자로 대체한다(reference와 같은 대체 규칙).
7. **REFINE(T3만)·REBALANCE:** 청크 경계 ±60초의 이음매는 병합/경계 이동을 Qwen에 묻는다. **병합 한도(2026-11-01 추가, 사용자 결정):** 합친 길이가 REBALANCE 의 긴 구간 기준(REFINE 시작 시점 평균 × 1.8 과 900초 중 큰 값)을 넘으면 merge 답을 무시하고 경계를 둔다(reference 에는 없는 규칙. 실측에서 4B 모델이 이음매를 전부 합친 것을 막는다, 아래 실측). 평균 × .5 미만 구간은 인접 구간과 합치고, 평균 × 1.8 초과이면서 15분 넘는 구간은 신호가 센 곳에서 나눈다(최대 3회). 경계가 바뀐 구간만 다시 LABEL 한다(reference는 전부 다시 요청).
8. **자막 경계로 snap:** 구간 시각을 가장 가까운 자막 시작으로 옮겨 `owned_segment_ids`를 만든다. 경계는 항상 자막 사이이고 소유권은 빠짐·중복 없이 검증된다(`validate_coverage`). 진행률 .9 체크포인트.
   - snap 뒤 제목을 소유 자막만으로 다시 검사한다(`analysis_topics.settle_title`, 2026-11-03). 제목 근거(숫자·한자)가 경계 이동으로 이웃 구간에 넘어가면 LABEL 때와 같은 대체 규칙으로 소유 자막 첫 문장 20자를 쓰고, 그것도 통과하지 못하면 '구간'을 쓴다. 예전에는 이 경우 저장 검증이 실패해 같은 입력으로 다시 해도 계속 실패했다.

LLM 호출은 모두 `LlamaTextModel.generate`(JSON 스키마 제약)이며 요청 전에 토큰 수를 잰다. 입력은 자르지 않는다(2026-11-02, 사용자 확정: 시간이 늘어도 품질 유지): PLAN 은 청크를 더 나누고, LABEL 은 구간 원문이 넘치면 원문을 빠짐없이 연속 조각으로 나눠 조각마다 LABEL 을 받은 뒤 `LABEL_MERGE_PROMPT` 로 구간 하나의 제목·소제목·요약으로 합친다. 그래도 넘칠 때(180초 미만이라 더 못 나누는 청크 등)만 마지막 안전장치로 뒤를 3/4씩 잘라 보내고 진단 `truncated_calls` 에 센다(정상이면 0). 동시 요청은 1개다(CPU). 영어(ko2en) 필드는 만들지 않는다(사용자 확정).

설정은 `AnchorSettings`(`analysis_anchor.py`)에 있고 모두 지문에 들어간다. 환경변수로 바꾸지 않는다.

출력과 호환:
- 목차 결과 필드: `id, owned_segment_ids, source_segment_ids, start_ms, end_ms, title, subtitle[], summary`. 전체 요약·키워드는 요약 작업(7.2)의 몫이라 여기 없다.
- v4(Harrier DP) 이하 결과의 읽기 호환은 없다. 그런 결과는 화면에 '갱신 필요'로 보이고, 다시 생성하면 v5로 저장된다. 옛 행은 DB에 그대로 남는다.
- 설정이 달라진 결과는 갱신 필요로 표시한다.
- **수정과 신선도(2026-11-03, 사용자 결정: 문구 수정마다 목차 재생성은 20분 영상 약 7.5분·33분 영상 약 16분이라 비효율):**
  - 신선도는 결과를 만든 고정 입력(`analysis_requests.source_snapshot`, 요약은 `summary_runs.source_snapshot`)과 지금 저장본의 **구성 해시**(`analysis_schema.layout_hash`: 줄 ID·시작·끝 ms·빈 줄 여부)와 영상 정보가 같은지로 판정한다(`layout_matches`). 목차 상태(`analysis_status.current`)·요약 상태(`Summaries._saved_is_current`)·처리 현황(`workflow_status.fresh`)이 같은 함수를 쓴다. 같은 revision이면 읽지 않고 맞다고 본다.
  - 근거: 문구만 고친 저장(`Store.save`의 텍스트 경로)은 줄 ID·시각·순서를 바꾸지 않고, 목차 경계는 `owned_segment_ids`라 그대로 유효하다. 구조 편집(나누기·합치기·시간 수정)은 지금처럼 갱신 필요다.
  - 한계: 문구를 크게 바꿔도 목차 제목·구간 요약·전체 요약은 자동으로 바뀌지 않는다. 사용자가 수정 모드에서 직접 고친다(6장). 필요하면 사용자가 목차·요약 생성을 다시 요청할 수 있지만, 지금은 결과가 '준비됨'이라 생성 버튼이 꺼져 있다.
  - 수동 수정(`PUT /api/videos/{id}/overview`, `analysis_overview.save`): `analysis_runs.result`의 제목·소제목·구간 요약만 그 자리에서 고치고 `review_status='user_edited'`·`edited_at`을 남긴다. 시각·소유 범위는 고치지 않는다. 고친 목차는 형식 검사만 받는다(제목 1~80자, 제목 근거·한국어 검사는 건너뜀: 사람이 쓴 숫자·한자 허용). 현재 전체 요약이 있으면 `summary`·`tags`를 고치고 `diagnostics.chapter_hash`를 고친 목차의 해시로 다시 묶는다(사용자가 수정 화면에서 보고 저장한 요약이므로). 목차·요약 생성이 진행·대기 중이거나, 화면이 불러온 뒤 목차가 다시 생성됐거나(`analysis_run_id`), 목차 ID·순서가 다르면 409다. 편집 이력·되돌리기는 없다.
- 내보내기: TXT(소제목·구간 요약 포함), native JSON, 목차 VTT, km101 JSON, ZIP. 파일 이름은 `<영상 이름>.목차.txt`·`.analysis.json`·`.chapters.vtt`·`.json`(km101)·`.목차.zip`이다.
  - km101 JSON(화면의 'AI 분석 JSON')은 reference 결과 파일(`rs101.json`)처럼 `<영상 이름>.json`이다(2026-11-03, 사용자 지시). 예전 이름 `<영상 이름>.km101.json`은 형식 이름 km101이 영상 이름처럼 보여 다른 영상(km101)의 결과로 오해됐다.
  - 단일 다운로드는 형식별 이름 끝을 붙인 이름 전체로 파일을 찾는다. 끝부분만 비교하면 `.json`이 `.analysis.json`에도 맞기 때문이다.
- `format=km101`은 reference 결과 파일(`reference_project/요약 결과파일/km101.json`)과 같은 키·순서·형식이다: 최상위 `tag_all_text[]`·`summary_all_text`·`error_message`·`local[1]`, `local[0]` 13필드(목차·시간표·`tag_text[]`·대본 4종·`summary`·ko2en 3종은 항상 ""), 시각은 초 단위 `HH:MM:SS`, 파일은 UTF-8 BOM·들여쓰기 4. 전체 요약·태그는 현재 목차 해시와 같은 완료 요약이 있을 때 채우고 없으면 ""·[]다. 필드 근거는 [RESULT_JSON_FORMAT_20261101](RESULT_JSON_FORMAT_20261101.md).
  - 목차·시간표·전체 요약·태그는 사용자가 고친 값이 그대로 나간다. 수정 대본(`timestamp_script_correction`·`full_script_correction`)은 목차를 만든 뒤 문구만 고친 저장도 반영되도록 **지금 저장본**으로 만든다(`saved_km101` → `capture_source`). 원본 대본 2종은 바뀌지 않는 인식 원본이다.
- 화면은 구간 요약을 그리고, 소제목은 수정 모드에서만 보인다. 검토 안내(diagnostics `title_scope`·`semantic_boundaries`)는 이 파이프라인이 만들지 않으므로 보이지 않는다.

검증(2026-11-01): 모델 대역 단위·계약 테스트(`test_analysis_topics`·`test_analysis_projection`·`test_analysis_chapters_only`·`test_analysis` 등) 통과. 실제 Qwen3.5-4B 스모크(`tests/run_analysis_smoke.py`, 합성 안전교육 자막 5줄·170초, 이 PC 16스레드): 완료 106초, 호출 4회(PLAN 1 + LABEL 3, 28·21·23·21초), prompt 1,698·completion 415 토큰, peak RSS 5.25GB. PLAN이 인용한 anchor 3개("작업 전에는 안전모와…", "이제 사고 발생 시 대응 절차를", "마지막으로 작업 후 정리입니다.")가 모두 실제 주제 전환 줄과 일치해 목차 3개(0~50초·70~125초·130~170초)가 자막 시작에 놓였고, 제목·소제목 3개·구간 요약이 모두 한국어로 채워졌다(결과는 `.state/analysis-smoke.json`, 호출 기록 `.state/analysis-smoke-qwen35-4b-q4-calls.jsonl`). 실영상 판정 기준(실행 전 정의): anchor 매칭률(로그) 80% 이상, 구간 수가 권장 범위 안, km101 구조가 reference 파일과 동일, 호출 수·소요 시간 기록.

실영상 실측(2026-11-01, 실제 Qwen3.5-4B·Harrier, 이 PC 16스레드, 운영 DB 를 임시 폴더에 복사해 그 사본에서 목차 → 전체 요약 → km101 실행):

| 영상 | 길이·자막 | Tier·청크 | anchor 요청/매칭 | 구간(계획 → 최종) | 호출 | 목차 소요 | 메모리 |
|---|---|---|---|---|---|---|---|
| 법정공통교육_3 (STT 원본, revision 0) | 1,212초·269줄 | T2·4청크 | 5 / 5 | 5 → 5 | PLAN 4 + LABEL 5 = 9 | 창 신호 14초 + 생성 431초 = 450초 | peak RSS 6.26GB |
| KOCW 회귀분석 행렬이론1 (사용자 저장본, revision 1), 병합 한도 전(v7) | 1,988초·434줄 | T3·4청크 | 8 / 8 | 6 → **2** | PLAN 4 + LABEL 6 + REFINE 4 + 재LABEL 2 = 16 | 창 신호 44초 + 생성 845초 = 896초 | peak RSS 6.9GB |
| 같은 영상, **병합 한도 적용 후(v8)** | 같음 | T3·4청크 | 8 / 8 | 6 → **4** (4.5·13.1·4.6·10.7분) | 16 (같은 구성) | 창 신호 27초 + 생성 939초 = 974초 | peak RSS 6.84GB |

- 판정: anchor 매칭률은 두 영상 모두 100%(기준 80% 충족). km101 은 두 파일 모두 reference `km101.json` 과 최상위·`local[0]`·`timeline_text`·`contents_text` 키 집합과 순서가 같고 BOM 이 있다(기준 충족). 20분 영상은 구간 5개(청크별 권장 1~1/1~1/1~2/1~1 의 합 4~5 안, 충족)이며 경계 5개 모두 실제 자막 전환 줄에 놓였다(예: 00:03:24 "자살예방교육…", 00:16:27 "10가지 수칙"). 제목·소제목 3~4개·구간 요약(159~300자)이 모두 한국어로 채워졌고 대체 제목은 없었다.
- **33분 영상은 기준 미달:** PLAN 이 anchor 8개를 모두 매칭해 경계 6개를 만들었으나, T3 REFINE 이 이음매 4곳에서 모두 `merge=true` 를 답해 최종 구간이 2개(17.6분·15.3분)가 됐다. REBALANCE 는 평균 × 1.8(1,782초)을 넘는 구간이 없어 나누지 않았다. 권장 범위(T3 청크 4개 → 4~12)보다 적다. 원인 후보: REFINE 프롬프트의 "제목이 비슷하면 적극적으로 merge" 문구(reference 원문)를 Qwen 4B 가 과하게 따름. 조치(사용자 결정 "병합 한도 추가"): `_refine` 에 병합 한도를 넣고 파이프라인 이름을 v8 로 올렸다(기존 v7 목차는 갱신 필요). 같은 영상 재실측(v8, 위 표 마지막 행): PLAN·anchor 는 전과 같고(8/8, 경계 6), REFINE 은 이음매 4곳에서 여전히 모두 `merge=true` 를 답했지만 한도(평균 330초 × 1.8 = 594초와 900초 중 큰 900초)를 넘는 병합 2건을 무시해 최종 4구간(4.5·13.1·4.6·10.7분)이 됐다. 권장 범위(4~12) 안이다(충족). 제목은 '행렬의 기본 연산과 성분 표기' / '행렬의 기본 연산과 전치, 항등행렬' / '행렬식과 여인수 정의' / '행렬식 성질, 전개, 응용' 으로 모두 채워졌다. 한도 때문에 13분 구간이 남는 것은 REBALANCE 가 평균 × 1.8(≈894초)과 900초를 둘 다 넘어야 나누기 때문이며, 더 잘게 나누려면 사용자 구간 수 지정(D11)이 필요하다. 4B 모델이 merge 를 과하게 답하는 경향 자체는 그대로다(프롬프트는 reference 원문 유지). 이 영상은 사용자 저장본(revision 1)이라 단어 시각을 어절 균등 분배로 만들었는데도 anchor 8/8 이 매칭되고 경계가 자막 줄에 놓였다.
- 시간: 영상 길이 대비 목차 0.37×(20분)·0.45×(33분). LABEL 한 번에 24~105초(구간 원문 길이에 비례, 17분 구간은 98~105초), PLAN 청크당 24~97초, REFINE 12~16초. 실측 보고서·km101·호출 원문은 세션 스크래치 폴더(`real_20min.json`·`real_33min.json`·`.km101.json`)에 있고 영상 전사가 들어 있어 Git 에 넣지 않는다.

### 7.2 전체 요약 (구현, v8 reference cascade, 외부 schema_version=1)
- **생성 방식:** 목차별 "제목 + 구간 요약" 목록과 영상 길이를 한 번에 넣어 전체 요약(200~500자 한 문단)과 태그 5~10개를 JSON 스키마로 받는다(reference `Summarizer` cascade 모드, 사용자 확정 2026-11-01). 요청은 1회다. 전문 전체를 넣는 direct 모드는 20분 넘는 영상에서 문맥을 넘어 쓰지 않는다.
- **목차가 많아 한 번에 안 들어갈 때(2026-11-02):** 실패하거나 구간 요약을 자르지 않고 2단계로 한다. 목차를 시간 순서 묶음(한도에 드는 만큼)으로 나눠 같은 지시문으로 부분 요약·태그를 받고, `MERGE_INSTRUCTION` 으로 부분 요약(시각 범위 포함)과 부분 태그 후보를 넣어 최종 요약·태그를 받는다. 진단 `mode='reference_cascade_two_stage'`, `group_count`, `generation_calls`(묶음 수 + 1). 목차 하나도 안 들어갈 때만 `SUMMARY_INPUT_TOO_LONG`. 한 번에 들어가는 영상은 예전과 같은 1회 호출이라 요약 지문이 바뀌지 않는다.
- **결과:** `summary`(문단), `tags`(키워드 목록, 중복·공백 제거), `diagnostics`(chapter_hash·문장 수·토큰 수 등). km101의 `summary_all_text`/`summary`와 `tag_all_text`/`tag_text`가 된다.
- **한계:** 요약은 구간 요약에서만 만들어진다. 문구만 고친 자막 저장은 요약을 낡게 하지 않으므로(7.1 '수정과 신선도'), 고친 내용을 요약에 넣으려면 수정 모드에서 요약을 직접 고친다. 내용 검증기는 없다(형식만 검사). 영어 요약·영어 태그는 만들지 않는다.
- **체크포인트:** 요청이 하나뿐이라 캐시가 없다. 지문·자막·목차 해시가 다른 체크포인트는 거부한다.
- 이전(v7) 목차별 내부 요약 → 계층 축약 방식은 2026-11-01에 삭제했다(Git 이력, [docs/history](history/INDEX.md)).
- **검증(2026-11-01, 실제 Qwen3.5-4B, 이 PC 16스레드):** 위 7.1 스모크의 목차 3개(제목·구간 요약 포함)를 넣어 요청 1회, 33~38초(생성 28초), prompt 477·completion 230 토큰, peak RSS 4.72GB. 결과는 4문장 한 문단(세 단계를 순서대로 서술)과 태그 10개('안전 장비', '보호구', '비상 정지', '사고 대응', …). `tests/run_summary_cpu.py --case short`처럼 구간 요약이 비어 있는 합성 목차("영상 전체" 하나)만 주면 모델이 "정보 부족"이라고 답하므로, 이 요약은 목차 LABEL 결과가 있어야 의미가 있다.
- **실영상 실측(2026-11-01, 7.1 의 두 영상 목차를 입력):** 20분 영상 — 요청 1회 50.6초(모델 로드 4.6초 별도), prompt 945·completion 298 토큰, peak RSS 4.66GB, 요약 443자 4문장 + 태그 10개('자살 예방', '인식 개선', '정신 건강', '사고 대응', …). 33분 영상 — 1회 53.7초, prompt 550·completion 324 토큰, 요약 379자 6문장 + 태그 10개('행렬', '행렬식', '전치행렬', '대각행렬', …). 두 요약 모두 목차 순서대로 내용을 서술했고 "정보 부족" 응답은 없었다. 병합 한도 적용 뒤(v8) 33분 영상 4구간 입력으로 다시 돌리자 1회 98.7초(다른 실행과 CPU 를 나눠 써 느렸다), 요약 497자 6문장 + 태그 10개('행렬', '행렬식', '전치행렬', '트레이스', '여인수', …)였다. 사람 품질 평가는 하지 않았다. 첫 실행에서 요약이 0.2초 만에 실패한 것은 측정 스크립트가 `generate` 를 세 인자 함수로 바꿔 끼워 `generate_summary` 의 키워드 인자를 받지 못한 것이며 제품 코드 문제가 아니다(수정 뒤 재실행).
- **4B 공용 채택 근거:** 제목과 요약 사이의 재로딩을 줄이고, 0.8B 제목 품질의 한계를 줄이기 위한 사용자 결정이다. 모델 크기만으로 요약 대표성이 개선된다고 입증하지는 못했다([실험](history/QWEN4B_SUMMARY_EXPERIMENT_20261025.md), [통합](history/QWEN4B_SUMMARY_INTEGRATION_20261025.md)).

## 8. 검증 상태

### 8.1 테스트 명령 (`bangul-subtitle-windows/`에서 실행)

| 종류 | 명령 |
|---|---|
| Python unittest | `.venv\Scripts\python.exe -B -m unittest discover -s tests -p "test_*.py"` |
| Node 단위 | `node --test tests/test_frontend_values.cjs tests/test_quality_garbled.cjs tests/test_waveform_timing.cjs` |
| 정적 검사 | `.venv\Scripts\python.exe -m ruff check backend tests run_windows.py prepare_analysis.py download_models.py windows_environment.py`. GitHub CI(`.github/workflows/test.yml`)는 ruff 0.17.3으로 고정해 이것과 Node 단위만 돈다(2026-11-03 고정) |
| 브라우저 | `tests/*.spec.cjs`: Playwright 1.62.1. `tests`에서 `npm install` 후 `npx playwright test --project <design|ui|whitebox|whitebox-frontend|whitebox-batch>`(설정은 `tests/playwright.config.cjs` 하나, 파일 이름으로 하나만 돌릴 수도 있다). spec 이 `tests/support/server.cjs`로 `tests/run_*_browser.py --serve`(합성 데이터 서버)를 띄운다 |

브라우저 검사 실행 조건:
- `BANGUL_TEST_PYTHON`을 앱 `.venv`의 python으로 지정한다.
- MP4 검사에는 libass가 있는 FFmpeg 경로를 `SUBTITLE_FFMPEG`로 지정한다.
- 검사 결과는 `.state/` 아래에 저장되며 Git에서 제외된다.

### 8.2 최근 결과
- **관측 (2026-11-03, 파형 저장 뒤, 16kHz 미리 만들기를 뺀 최종본):** Python unittest 705개 통과(skipped 3), ruff 통과. 저장 형식을 float64 로 바꾼 뒤 `test_waveforms` 16개를 다시 돌려 통과했다(저장본 응답이 새 추출과 완전히 같음을 단언). 화면 코드는 바꾸지 않아 Playwright 는 돌리지 않았다. 실행 중인 사용자 서버(8000)는 옛 코드라, 실제 앱에서 서버를 다시 켠 뒤 바로 뜨는지는 확인하지 않았다.
- **관측 (2026-11-03, 전체 감사 15~18번 수정 뒤):** 이 변경만 HEAD 에 얹은 깨끗한 사본에서 Python unittest 701개 통과(skipped 3), ruff 0.17.3 통과. 같은 폴더에 다른 세션의 목차·요약 수정이 진행 중이라 임시 worktree 에서 돌렸다. 실제 4시간 영상으로 인식 시작 시간이 줄었는지는 재지 않았고, GitHub CI 결과는 푸시 뒤 확인해야 한다.
- **관측 (2026-11-03, 문구 수정 후 목차·요약 유지 + 수정 모드의 목차·요약 수동 편집 뒤):**
  - 판정 기준(실행 전 정의): ① 문구만 고친 저장 뒤 목차·요약이 current이고 다운로드가 200 ② 시각을 바꾼 구조 저장은 stale·409 ③ 수정 저장 뒤 km101에 고친 제목·전체 요약·태그와 지금 저장본 대본이 들어감 ④ 결과 ID 불일치·목차 ID 불일치·생성 중 저장은 409, 빈 제목은 400 ⑤ 화면에서 `수정`을 누르면 패널이 열리고 `aria-expanded=true`, 저장 뒤 '갱신 필요'가 없음.
  - Python unittest 703개 중 702개 통과(skipped 3). ①~④는 `test_analysis.py`의 `test_text_only_save_keeps_result_and_exports_saved_text`·`test_timing_edit_marks_stale_and_blocks_export`, `test_summary.py`의 `test_text_only_save_keeps_summary_current`·`test_overview_edit_*`, `test_video_workflow.py`의 `test_text_only_save_keeps_completion`이 고정한다. 실패 1건 `test_whitebox_core_config.test_invalid_numeric_env_fails_fast_at_import`는 PowerShell에서 띄운 하위 프로세스의 한글 stderr를 cp949로 못 읽는 문제로, Git Bash에서는 통과했다(이번 변경과 무관). Node 단위 6개, ruff 통과.
  - Playwright `whitebox`·`whitebox-frontend` 66개 중 63개 통과. ⑤는 `whitebox-chapters.spec.cjs`(실제 서버: 자막 한 줄·목차 제목·전체 요약·태그를 고쳐 저장 → '준비 완료' 유지)와 `whitebox-frontend.spec.cjs` 목차 패널 검사가 고정한다. 실패한 `theme switch mid-action`(라이트·다크)은 이번 화면 변경을 빼고 돌려도 같은 자리(파형 그림 로딩 시점)에서 실패했고, `review rendering`·`whitebox-editor` 1건은 다시 돌리면 통과하는 시간 의존 실패다.
  - 실제 앱·실제 모델로 만든 목차에서의 수동 확인은 하지 않았다.
- **관측 (2026-11-03, 전체 감사 7~14번 수정 뒤):** 이 변경만 올린 깨끗한 사본에서 Python unittest 699개 통과(skipped 3), ruff 통과. 같은 폴더의 다른 작업(목차·요약 갱신 필요 판정 수정 중)이 섞인 상태에서는 그쪽 테스트 10개가 실패해, HEAD 에 이 변경만 얹은 임시 worktree 에서 다시 돌렸다. 이 PC에서 서버가 없을 때 기존 서버 찾기는 0.0초(전에는 포트당 약 0.8초 × 21). PowerShell 5.1 에서 ruff 없는 경우 건너뜀을 재현·확인했다. Rocky 실제 실행(프로세스 그룹 정리)과 실제 모델·영상의 목차 비교는 하지 않았다.
- **관측 (2026-11-03, 전체 감사 1~6번 수정 뒤):** Python unittest 694개 통과(skipped 3, `discover -s tests -p "test_*.py"`). 고친 6건마다 회귀 테스트를 더했다(8.3). snap 뒤 제목 재검사와 Harrier 재다운로드 테스트는 고치기 전 코드에서 실패함을 확인했다. 실제 모델·실제 영상으로는 다시 돌려 보지 않았다.
- **관측 (2026-11-03, AI 분석 JSON 파일 이름을 `<영상 이름>.json`으로 바꾼 뒤):** Python 목차·요약 관련 unittest 131개 통과(`discover -p "test_*analysis*.py"`). 단일 다운로드가 `.analysis.json`이 아니라 km101 파일(BOM 포함)을 내주고 이름에 `km101`이 없는지 단언을 더했다(`test_km101_download_uses_immutable_source_in_reference_format`). Playwright whitebox-batch 의 목차 묶음 ZIP 검사(영상마다 '<이름>.json' 2개 확인)는 라이트·다크 통과. 같은 프로젝트의 review 묶음 검사 2건은 MP4 버튼이 꺼져 실패했다. 이 PC에 libass FFmpeg(SUBTITLE_FFMPEG)가 없어서이며 JSON 이름 변경과 상관없다. 이미 내려받은 옛 이름 파일은 그대로다.
- **관측 (2026-11-02, 처리 현황을 고른 영상 기준으로 바꾼 뒤):** 프런트엔드만 바뀌었다(서버·저장 형식 불변). Playwright design·ui·whitebox-frontend 61건 중 59 통과, whitebox-frontend progress 검사 2건(라이트·다크)이 실패해 고친 뒤 2 통과. 실패는 reset_failed 묶음의 멈춘 영상(progress 1) 단언이었다. 예전에는 started 가 없어 자동 선택이 영상을 못 골라 단계가 모두 대기였고, 이제 고른 영상 기준이라 음성 추출 완료·나머지 대기(진행 중 없음)로 바뀌어 단언을 고쳤다. 고른 영상 전환 단언(다른 영상 처리 중이면 고른 완료 영상은 4단계 완료·'다른 영상 처리 중'·빛 없음, 처리 중 영상을 고르면 자막 생성 진행 중·경과)을 더했다. whitebox 14(실제 서버의 경과 표시 포함) 통과, Node 단위 3파일 6건 통과. Python 변경이 없어 unittest 는 돌리지 않았다. 실제 영상 여러 개로 처리 중인 앱 화면은 보지 않았다.
- **관측 (2026-11-02, rs101 후반 쉼표 남발 원인과 text-context-v2):**
  - 증상: 다른 PC에서 rs101(4시간)을 Turbo·자동 분할로 만든 SRT(3,684구간)에서 100자당 쉼표가 0~3시간 10분은 0.1~0.9였는데, 두 번째 강사가 시작한 3시간 10분부터 3.3 → 6.8 → 10.7 → 12.4(10분 단위)로 늘고 끝까지 줄지 않았다. 같은 위치의 reference 결과(water_STT)는 0.3~0.6이다. 후처리(`subtitle_reflow`·readable cue)는 글자를 만들지 않으므로 쉼표는 Whisper 출력이다.
  - 재현(이 PC, 제품 래퍼·옵션 그대로, Turbo int8 CPU 4스레드, faster-whisper 1.2.1): rs101의 2분 조각 세 개를 문맥 조건만 바꿔 인식했다. 문맥은 받은 SRT 또는 reference 결과에서 조각 직전 1,500자다. 표의 값은 100자당 쉼표다. 결과는 `.state/comma-loop-20261102/`(Git 제외).

    | 조각 | 문맥 없음 | 받은 SRT(쉼표 많음) | 그 문맥에서 쉼표만 지움 | reference 문맥 | 받은 SRT 문맥 + v2 래퍼 |
    |---|---|---|---|---|---|
    | 3:35~3:37(심한 구간) | 0.25 | 9.35 | 0.0 | 0.12 | 0.0 |
    | 3:10~3:12(시작 구간) | 0.15 | 2.16 | 0.42 | 0.15 | 0.28 |
    | 0:30~0:32(대조) | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |

  - 판정: 같은 음성에서 쉼표 많은 문맥만 쉼표를 크게 늘렸고(3:35에서 37배), 문맥에서 쉼표만 지우면 사라졌다. 3시간 10분부터 깨끗한 문맥으로 10분을 이어 인식하면 2분 단위 0.0~0.25로 쌓이지 않았다. 고리는 한 번 들어가면 문맥을 비우는 조건(창 temperature > 0.5)에 걸리지 않아 끝까지 간다.
  - 한계: 4시간 전체를 다시 인식하지 않았다(이 PC CPU로 수 시간). 구간 수·길이 지표는 조건 사이에 뚜렷한 차이가 없었다. 사람 정확도 평가는 하지 않았다. Python unittest 692개 통과, 3 SKIP.
- **관측 (2026-11-02, 목차/요약 패널 합친 뒤):** 화면만 바뀌었다(서버·저장 형식 불변). Playwright `playwright.config.cjs` 로 design 6, ui 3, whitebox 14, whitebox-frontend 52 모두 통과(목차별 요약 표시·재생 중 목차 줄 강조·한 버튼 열고 닫기 단언을 더하고 바꿈). Node `test_frontend_values` 통과. Python unittest 는 Python 변경이 없어 돌리지 않았다. 확인용 캡처(라이트·다크 1440px, 20자 안팎 목차 제목·150자 목차별 요약 4개)로 요약이 어절 단위로 줄바꿈되고 재생 중 목차는 제목·요약 줄 전체가 선택 면임을 봤다. 보기 칩 3개는 320·360·375px 에서 한 줄에 든다. 실제 Qwen 결과로 본 화면 확인은 하지 않았다.
- **관측 (2026-11-02, 긴 영상 대비 수정 뒤):** 실제 Qwen 실행 없이 코드 경로만 점검했다(사용자 요청). rs101(4시간, 자막 2,855줄, 압축 116,922자)을 가짜 모델로 `plan_chapters` 에 넣고 토큰을 보수적으로 1자=1토큰으로 셌다: 청크 12 → 32, PLAN 프롬프트 최대 4,636자로 모두 문맥 안, `truncated_calls` 0, 목차가 0초부터 14,421초(끝)까지 이어졌다. 실제 Qwen 토크나이저는 한 토큰에 한국어를 더 많이 담으므로 청크는 이보다 적다. 처리 시간과 사람 품질 평가는 측정하지 않았다. 단위 테스트 결과는 커밋 메시지.
- **관측 (2026-11-02, 코드 다이어트 6단계 뒤):** 통합 `playwright.config.cjs`(프로젝트 design·ui·whitebox·whitebox-frontend·whitebox-batch, 총 79건)로 design 6, ui 3, whitebox 14 통과. whitebox-frontend 52 는 4단계 뒤 통과한 것과 같은 spec(소스맵 주석 한 줄만 삭제). whitebox-batch 4 는 SUBTITLE_FFMPEG 가 필요해 돌리지 않았다.
- **관측 (2026-11-02, 코드 다이어트 5단계 뒤):** Python unittest 687개 통과, 3 SKIP(중복 메서드 15건·죽은 헬퍼 삭제, 검사 동작은 유지).
- **관측 (2026-11-02, 코드 다이어트 4단계 뒤):** Python unittest 703개 통과, 3 SKIP(문장 분할·별칭·옛 호환 검사 10건 삭제). Playwright `whitebox-frontend` 52, 설계 스펙 6 통과. Node 단위 3 통과.
- **관측 (2026-11-02, 코드 다이어트 2단계 뒤):** Playwright `playwright.config.cjs` 6 통과(0단계에서 실패한 3건은 다른 세션의 미커밋 화면 변경이 원인이었고 그 커밋 99451f7 뒤 통과), `whitebox-chapters` 2, `whitebox-frontend` 52 통과. Node 단위 `test_frontend_values` 3 통과(processingTimeLabel 검사 1건 삭제). 전체 unittest 는 Python 변경이 테스트 보조 파일뿐이라 `test_summary*` 39건만 돌렸다.
- **관측 (2026-11-02, 코드 다이어트 0단계 기준선):** Python unittest 713개 통과, 3 SKIP(655초). Playwright `playwright.config.cjs` 6개 중 3 통과·3 실패(`editor-density`·`theme`·`web_design`, 8.5 참고). 코드는 바꾸지 않았다. 서버 헬퍼(`tests/support/server.cjs`)는 `BANGUL_TEST_PYTHON` 이 없으면 시스템 `python` 을 쓰므로 venv 경로를 넘겨야 한다.
- **관측 (2026-11-01, reference 방식 실영상 실측):** 실제 Qwen3.5-4B 로 20분·33분 영상 각 1건, 목차 450·896초 + 전체 요약 55·59초. anchor 매칭 5/5·8/8, km101 구조 reference 와 동일. 33분 영상은 REFINE 병합으로 구간 2개(7.1 참고, 기준 미달). 제품 코드는 바꾸지 않았다.
- **관측 (2026-11-01, REFINE 병합 한도 추가 뒤):** Python unittest 713개 통과, 3 SKIP(새 `test_refine_merge_stops_at_the_long_chapter_limit` 포함). 콘솔을 UTF-8 로 강제한 환경에서 돌리면 `test_invalid_numeric_env_fails_fast_at_import` 1건이 자식 프로세스 stderr 디코딩(cp949) 오류로 실패하는데, 보통 환경에서 다시 돌려 통과했다(제품 코드와 무관). 실제 Qwen 33분 영상 재실측은 7.1·7.2 참고(구간 2 → 4).
- **관측 (2026-11-01, reference 방식 목차·요약 교체 뒤):** Python unittest 712개 통과, 3 SKIP(삭제한 DP·계층 요약 테스트 제외, anchor 매칭·투영 테스트 추가). Node 단위 7 통과. Playwright와 실제 Qwen 실행은 돌리지 않았다.
- **관측 (2026-11-01, 보안 검사를 순수 ASGI 미들웨어로 바꾼 뒤):** Python unittest 763개 통과, 3 SKIP. Playwright `playwright.config.cjs` 6, `whitebox-frontend` 52, `whitebox-shutdown` 2, `whitebox-upload` 2 통과. 격리 서버에서 파형 요청을 3초 뒤 끊자 디코딩 자식 프로세스가 0.23초 만에 끝났다.
- **관측 (2026-11-01, 전체 감사 17~20번 수정 뒤):** Python unittest 762개 통과, 3 SKIP. Playwright `playwright.config.cjs` 6(실제 기록 관리 검사 포함), `whitebox-frontend` 52 통과.
  - `whitebox-frontend` 첫 실행에서 'review rendering'(라이트) 1건이 실패했다(`toBe(true)`가 false). 보고된 줄 번호가 다른 검사를 가리켜 어느 단계인지 확정하지 못했다. 그 검사만 다시 돌려 2/2, 전체를 다시 돌려 52/52 통과했다.
- **관측 (2026-11-01, 전체 감사 13~16번 수정 뒤):** Python unittest 761개 통과, 3 SKIP(실제 `run_windows.py --serve` 서버를 띄우는 종료 검사 포함). Playwright `playwright.config.cjs` 6 통과. 화면 코드는 바꾸지 않았다. 이 PC에서 `download_models.py --check`·`prepare_analysis.py --check` 모두 0. 실제 Hugging Face에서 다시 받는 경로와 새 PC 설치는 돌리지 않았다(로컬 Range 서버로만 확인).
- **관측 (2026-11-01, 전체 감사 9~12번 수정 뒤):** Python unittest 757개 통과, 3 SKIP. Playwright `whitebox-frontend` 52(새 1건·바꾼 1건 포함), `whitebox-batch` 4(테스트 FFmpeg 지정), `whitebox-chapters` 2, `playwright.config.cjs` 6 통과.
- **관측 (2026-11-01, 전체 감사 다음 항목 4개 수정 뒤):** Python unittest 755개 통과, 3 SKIP. Playwright `whitebox-editor` 4(새 2건 포함), `whitebox-frontend` 50, `playwright.config.cjs` 6 통과.
  - `theme.spec`은 첫 실행에서 1건 실패했다('테마 전환 중 결과 요청 없음' 검사에 목차·요약 상태 조회 GET 2건이 걸림). 다시 돌린 3번은 모두 통과했다. 목차·요약 칸이 자기 주기로 상태를 다시 묻는 시점이 전환 창에 겹친 것으로 보며, 이번 수정과 관계없는 시간 의존 검사다(원인은 확정하지 않음).
- **관측 (2026-11-01, 전체 감사 우선 항목 4개 수정 뒤):** Python unittest 752개 통과, 3 SKIP. Playwright `whitebox-frontend` 50(새 4건 포함), `whitebox-shutdown` 2, `playwright.config.cjs` 6 통과.
  - 종료·파형 회귀 테스트는 고치기 전 코드에서 실패하는 것을 확인했다. 토큰 수정은 실제 서버를 같은 DB로 다시 켜서 확인했다(고치기 전: 새로고침 안내). 설치 검사 테스트는 고치기 전 코드로 돌려 보지 않았다.
  - 이 PC의 `.venv`에서 `windows_environment.py --check`: 첫 실행 51초(검사 후 표시를 남김), 두 번째 0.4초.
  - 실제 모델로 인식 중에 '서버 종료'를 누르는 확인은 하지 않았다(Worker·Store는 실제 SQLite로 단위 테스트).
- **관측 (2026-11-01, 작업 중단 첫 시도 실패 수정 뒤):** `test_whitebox_batch_upload` 67·`test_waveforms` 14 통과(전체 결과는 커밋 메시지). 격리 서버와 실제 브라우저로 재현했다(25분 강의 영상, 일시중지 묶음, 파형 추출 중 클릭).
  - 수정 전: 첫 클릭이 `_quarantine`의 업로드 폴더 이동에서 `PermissionError [WinError 5]`로 실패했다. 영상 스트림만 허용하면 성공하고, 파형 요청만 허용하면 실패했다.
  - 수정 후: 클릭 시점 0.5·1.5·3초 세 번 모두 첫 클릭에 약 0.2초 만에 끝났다.
- **관측 (2026-11-01, 영상 기본 펼침 변경 뒤):**
  - Playwright 통과: `whitebox-editor` 2, `whitebox-navigation` 2, `editor-density`·`web_design`(다시 돌림) 2. `whitebox-frontend`는 45/46 통과했고, 실패 1건(다크 'review rendering')은 다시 돌려 양 테마 모두 통과했다. 다른 작업이 그 spec을 고치던 중이다.
  - CDP `run_review_browser.py` 통과: 기본 펼침, 영상 바꾸면 다시 펼침, 실제 업로드 직후 펼침, JavaScript 예외 0.
  - 자막 밀도 검사(`editor-density`, `web_design`, `run_review_browser.py`)는 영상을 접은 배치로 잰다. 영상을 펼친 기본 상태에서는 편집 중 한 화면에 보이는 자막 행이 1440×900 기준 2행으로 줄어든다(접으면 4행 이상).
- **관측 (2026-10-31, 파형 음량 방식 변경 뒤):** Python unittest 747개 통과, 3 SKIP. 평가 영상 4개를 재측정했다(6절 근거 수치). 화면 코드는 바꾸지 않았고, CDP 파형 브라우저 검사는 다시 하지 않았다.
- **관측 (2026-10-31, 일시중지 즉시 반영 수정 뒤):** Python unittest 745개 통과, 3 SKIP. 실제 llama-server를 끊는 동작은 단위 테스트의 대역(연결 오류)으로만 확인했고, 실제 앱에서의 1~2초 반영은 사용자 확인 전이다.
- **관측 (2026-10-31, 일시중지 묶음 초기화·기록 삭제·작업 폴더 이동 경로 수정 뒤):** Python unittest 740개 통과, 3 SKIP(위와 같은 MP4 검사). 화면 코드는 바꾸지 않아 브라우저 검사는 다시 하지 않았다.
  - 실제 DB 복사본(scratchpad, 실제 DB는 읽기만 함) 확인: 옛 위치를 가리키던 영상 경로 34개 → 0개, 일시중지 묶음 `0da49947…`의 초기화 계획 통과, 재시작 대상 영상 3개 파일 확인, 기록 관리 삭제 가능.
- **관측 (2026-10-31, 읽기 좋은 코드 리팩토링과 main 화이트박스 수정을 합친 뒤):**
  - Python unittest 737개 통과, 3 SKIP(테스트 FFmpeg를 지정하지 않은 MP4 검사 2, 실제 MP4 렌더 1)
  - Node 7개 통과
  - Playwright 12개 설정 71건 통과(양 테마, whitebox-batch는 `SUBTITLE_FFMPEG`에 테스트 FFmpeg 지정)
  - CDP: 분석 81, 파형 56(3회 연속), 검토·재구성, 다크 테마 4종 통과. JavaScript 예외 0
  - 실제 모델 스모크(`tests/run_analysis_smoke.py`, Harrier + Qwen3.5-4B): 목차 1개 생성, 28초
  - 격리 workspace에서 서버 시작과 `/api/config`·화면·분리된 JS 응답 확인
  - 상세: [WHITE_BOX_TEST_PLAN](WHITE_BOX_TEST_PLAN.md), [REFACTORING](REFACTORING.md)
- **커버리지 (관측):**
  - 백엔드 분기 포함 79%(리팩토링 전 측정. 합친 뒤 다시 재지 않음)
  - 화면 JS(2026-10-31, V8 block coverage): 함수 551개 중 542개 실행, 최상위 미실행 블록 268→77개. 남은 것은 늦은 응답 무시 등 방어 분기다. 신규 `tests/whitebox-frontend.spec.cjs`(설정 `whitebox-frontend.playwright.config.cjs`, 양 테마 46건)
  - 모든 독립 경로를 검사한 것은 아니며, 남은 범위는 검사 기록 문서에 있다.
- **이전 기록:** 브라우저 화면·버튼 검사 범위와 수치는 [WHITE_BOX_TEST_PLAN](WHITE_BOX_TEST_PLAN.md)과 위 디자인 보고서에 있다.

### 8.3 알려진 결함
- 2026-11-03 수정: 처리한 영상을 다시 열면 파형 칸이 '오디오 추출 중'에 한참 머물던 문제(6절 파형 저장).
  - 원인: 파형을 서버 메모리(LRU 16개)에만 두어, 서버를 다시 켜거나 다른 영상을 많이 열면 원본을 다시 디코딩했다. 동시 추출이 1개라 앞선 추출이 끝날 때까지 429로 더 기다렸다.
  - 수정: 화면과 같은 8kHz 추출 결과를 작업 체크포인트 폴더에 저장해 다시 쓴다. 처음 커밋(c5f928e)은 음성 인식의 16kHz 오디오로도 미리 만들었으나 모양이 달라져 뺐다(6절).
  - 회귀 테스트: `test_waveforms.py`의 `test_saved_waveform_is_reused_after_restart_without_decoding`(새 `Waveforms`가 디코딩 없이 저장본을 씀, 다른 해시·손상본은 버림).
- 2026-11-03 수정(전체 감사 15~18번):
  - 인식 전에 원본 영상 전체를 두 번 해시하던 문제(3.2 체크포인트). 회귀 테스트: `test_worker_pipeline_contract.py`(연 체크포인트를 transcribe 가 그대로 받는지. 고치기 전 코드에서 실패 확인).
  - 목차 단계를 거치지 않고 끝나면 쉬는 동안에도 STT 모델이 메모리에 남던 문제(4절 모델 자원 관리). 회귀 테스트: `test_whitebox_core_worker.py`의 `test_speech_model_is_dropped_when_queue_empties`.
  - 실행기가 사용자가 정한 `SUBTITLE_MODEL_*`를 덮어쓰던 문제(모델 없음 오류는 그 변수를 확인하라고 안내함). 회귀 테스트: `test_cpu_configuration.py`의 `test_explicit_model_path_survives_launcher`.
  - CI가 늘 최신 ruff를 받아 코드가 그대로여도 실패할 수 있던 문제. `ruff==0.17.3`(이 PC의 `.venv`와 같은 버전)으로 고정했다. CI 실행 결과는 푸시 뒤 GitHub에서 확인해야 한다.
- 2026-11-03 수정(전체 감사 7~14번):
  - 실행할 때마다 서버를 찾느라 약 17초를 기다리던 문제(3.2). 회귀 테스트: `test_launcher_ports.py`의 `test_free_ports_are_not_probed`.
  - Rocky에서 서버가 강제 종료되면 llama-server·FFmpeg가 남던 문제(3.2). 회귀 테스트: `test_launcher_ports.py`의 `test_posix_stop_kills_the_server_group_even_after_a_crash`(os.killpg 대역. 실제 Linux에서는 돌려 보지 않음).
  - 반복이 많은 강의에서 anchor가 뒤 청크에서 맞아 경계가 청크 끝으로 몰리고 목차가 줄던 문제(7절 5단계). 회귀 테스트: `test_analysis_topics.py`의 `test_anchor_is_searched_only_inside_its_chunk`(고치기 전 코드에서 실패 확인). 파이프라인 이름은 올리지 않았다. 이미 만든 목차는 그대로 유효하고, 같은 입력의 결과는 이 경우에만 달라진다.
  - 모델이 없어 기다리는 동안 5초마다 끝난 영상 전부를 다시 검사하던 문제(5.1). 회귀 테스트: `test_whitebox_core_worker.py`의 `test_finished_video_is_skipped_without_waiting_requests`.
  - `prepare_analysis.py --check`가 설정 오류를 '받아야 함'(1)으로 알리던 문제(3.1). 회귀 테스트: `test_analysis_default.py`의 `test_check_reports_configuration_errors_as_exit_code_2`.
  - `SECURITY_INTEGRITY.md`가 없는 테스트 파일·백업 도구와 옛 함수 이름을 적던 문제. 실제 테스트 파일과 함수 이름으로 고치고 백업 도구 설명을 지웠다.
  - 낯선 Host(DNS 리바인딩)와 토큰 없는 요청을 막는 장치에 테스트가 없던 문제. 회귀 테스트: `test_whitebox_core_main.py`의 `test_origin_and_token_checks`(낯선 Host 400, 토큰 없음 403).
  - `scripts/test.ps1`이 ruff 없는 PC의 Windows PowerShell 5.1에서 건너뛰지 못하고 멈추던 문제. 같은 줄을 PowerShell 5.1로 재현해 고친 뒤 '건너뜀'으로 끝나는 것을 확인했다.
- 2026-11-03 수정(전체 감사 1~6번):
  - 자막 경계로 snap 한 뒤 제목 근거가 이웃 구간으로 넘어가면 목차 저장 검증이 실패하고 다시 해도 계속 실패하던 문제(7절 8단계). 회귀 테스트: `test_analysis_topics.py`의 `test_title_whose_evidence_moves_to_the_previous_chapter_falls_back`.
  - 초기화 중·초기화 실패 묶음의 영상을 재시도하면 묶음이 `running`이 되어 다시 초기화할 수 없던 문제(5.1). 회귀 테스트: `test_whitebox_core_store.py`의 `test_retry_guards`(reset_failed 묶음 재시도 409, 상태 유지).
  - 이름에 '①'·'²' 같은 숫자 문자가 있으면 업로드 등록이 500으로 끝나던 문제(`store.natural_key`가 `isdigit` 대신 `isdecimal`). 회귀 테스트: `test_whitebox_core_store.py`의 `test_natural_key`.
  - 모델 이력 JSON이 손상되면 영구 삭제·초기화가 409로 막히던 문제(5.1). 회귀 테스트: `test_history.py`의 `test_purge_from_trash_frees_disk_and_keeps_other_batches`(손상 파일을 두고 영구 삭제, 파일도 지워짐).
  - 모델 없음·설정 바뀜으로 보류된 목차·요약 요청이 있는 완료 묶음을 휴지통으로 옮기지 못하던 문제(5.1). 함께 휴지통 묶음의 대기 요청을 Worker가 가져가지 않게 했다. 회귀 테스트: `test_history.py`의 `test_active_derived_requests_and_renders_block_cleanup`(보류 요청은 200, 보류 사유를 지운 대기 요청은 409).
  - 해시가 틀린 Harrier 파일을 다시 받지 않고 같은 파일로 계속 실패하던 문제(`prepare_analysis.prepare_embedding`이 `force_download=True`). 회귀 테스트: `test_analysis_default.py`의 `test_corrupted_harrier_file_is_downloaded_again`.
- 2026-11-02 수정: 긴 영상 후반에 쉼표가 어절마다 붙던 문제(5.2 `text-context-v2`). 회귀 테스트: `test_whitebox_core_config.py` 의 `test_comma_tokens_are_found_in_the_byte_bpe_vocabulary`·`test_text_context_drops_timestamp_tokens`, `test_readable_cues.py` 의 `PromptPolicyTests`·재개 prompt 검사(저장·디코딩 prompt 양쪽에서 쉼표 토큰이 빠지는지).
- 2026-11-02 수정: 4시간 영상에서 목차 입력 뒤가 잘리던 문제(PLAN·LABEL)와 목차가 많으면 전체 요약이 `SUMMARY_INPUT_TOO_LONG` 으로 실패하던 문제(7.1·7.2). 회귀 테스트: `test_analysis_topics.py` 의 `test_overflowing_chunks_are_split_beyond_max_chunks_without_losing_text`·`test_long_section_is_labelled_in_parts_and_merged_without_cutting`·`test_truncation_is_only_a_counted_last_resort`, `test_summary.py` 의 `test_too_many_chapters_are_summarized_in_two_stages_without_cutting`(세 목차 테스트는 고치기 전 코드에서 실패함을 확인).
- 현재 미해결 결함은 없다(2026-11-01 전체 감사 20개 항목과 그 뒤 남은 연결 끊김 문제까지 처리). 감사에서 목록에 넣지 않은 작은 항목 16개(고장 난 `.venv` 재생성, 패키지 전체 고정, Python 3.10·3.11 허용 등)는 고치지 않았다.
- 2026-11-01 수정: 브라우저가 버린 요청을 서버가 알아채지 못하던 문제(6절 파형). 보안 검사를 BaseHTTPMiddleware 에서 순수 ASGI 미들웨어(`main.SecurityGuard`)로 바꿨다. 검사 내용(nonce·root_path·Origin·토큰·종료 중 503·보안 헤더)은 같고, 거절 응답에도 보안 헤더가 붙는다. 회귀 테스트: `test_security_guard.py`(실제 Uvicorn 서버에서 0.5초 만에 끊은 요청을 엔드포인트가 3초 안에 감지. 고치기 전 코드에서는 감지하지 못해 실패함을 확인).
- 2026-11-01 수정(전체 감사의 17~20번):
  - 쓰지 않는 `librosa`·`soynlp`를 설치 목록에서 뺐다(3.1). 확인: 이 PC의 `.venv`에서 둘과 그 둘 때문에만 깔린 17개 배포본(41개 항목)을 잠시 옮겨 둔 채 `pip check`·불러오기 검사·Python unittest 761개·실제 목차 모델 스모크(Harrier+Qwen, 31초)·실제 음성 인식(small, 30초 구간)이 모두 통과했다. 확인 뒤 되돌려 놓았다.
  - 휴지통 작업의 파일을 지울 방법이 없던 문제(5.1 '선택 영구 삭제'). 회귀 테스트: `test_history.py`의 `test_purge_from_trash_frees_disk_and_keeps_other_batches`, `whitebox-frontend.spec.cjs`의 history dialog 검사(휴지통에서만 버튼이 보이고 확인 문구에 '되돌릴 수 없습니다').
  - 완료 영상의 자막을 불러오는 동안 '인식된 자막이 없습니다·무음일 수 있습니다'가 보이던 문제. 결과를 받기 전에는 '자막을 불러오고 있습니다'를 보인다(`transcript.js` emptyStateText). 회귀 테스트: `whitebox-frontend.spec.cjs`의 빈 결과 검사.
  - 실제 파일과 48개가 어긋나고 아무도 읽지 않던 `SHA256SUMS.txt`를 지웠다(무결성은 Git이 보장한다). 2026-10-28 디자인 보고서 두 개에 남은 언급은 당시 기록이라 그대로 둔다.
- 2026-11-01 수정(전체 감사의 13~16번):
  - 서버가 비정상 종료되면 llama-server·FFmpeg가 남던 문제(3.2 Job Object). 회귀 테스트: `test_launcher_job.py`(서버 대역을 강제 종료한 뒤 자식이 5초 안에 끝나는지. Job 없이는 자식이 살아남는 것을 확인).
  - 같은 영상의 파형 요청이 버려진 추출 때문에 429를 받던 문제(6절). 회귀 테스트: `test_waveforms.py`의 `test_same_video_request_waits_for_the_running_extraction`(고치기 전 코드에서 429로 실패 확인).
  - Whisper 모델 파일을 매니페스트 해시와 비교하지 않던 문제, 몇 초 끊기면 처음부터 다시 받던 문제(3.1). 회귀 테스트: `test_download_models.py`(로컬 Range 서버). 고치기 전 `transfer`는 같은 상황의 재시도에서 16구간을 모두 다시 받았다(새 코드는 남은 4구간만).
- 2026-11-01 수정(전체 감사의 9~12번):
  - 모델 이력 JSON 하나가 깨지면 작업 기록 목록 전체가 409이고 Worker의 유휴 재개도 멈추던 문제. 목록은 그 묶음도 보여 주고(revision 없이), 그 묶음을 열 때만 409로 알린다. 이력 파일은 `atomic_write_bytes`(fsync 뒤 바꿔치기)로 쓴다. 회귀 테스트: `test_whitebox_core_store.py`의 `test_damaged_batch_metadata_does_not_hide_other_batches`.
  - MP4 일괄 다운로드를 취소하면 그 렌더가 Worker 큐에서 '대기'로 남아, 다음 일괄·단일 MP4가 그 행을 재사용했다가 '취소됨'으로 실패하던 문제. 취소할 때 아직 대기 중인 자기 렌더를 실패로 적는다(렌더 중이면 Worker가 FFmpeg를 멈추고 적는다). 회귀 테스트: `test_whitebox_batch_upload.py`의 `test_cancelled_mp4_zip_does_not_leave_a_reusable_render`.
  - 일괄 다운로드 상태 확인이 한 번 끊기면 영구 실패로 기억을 지우던 문제. 서버가 작업이 없다고 할 때(404·410)만 실패로 끝내고, 그 밖에는 문구만 보이고 다음 주기에 다시 묻는다. `api()` 오류에 HTTP 상태(`status`)를 붙였다. 회귀 테스트: `whitebox-frontend.spec.cjs`의 `batch ZIP` 검사(중간 끊김 'blip').
  - 목차 칸이 첫 상태 요청 실패 뒤 다시 묻지 않아 '목차 상태를 확인하고 있습니다'에 멈추던 문제. 요약 칸처럼 실패 문구를 보이고 2.5초마다 다시 묻는다. 회귀 테스트: `whitebox-frontend.spec.cjs`의 `chapters panel asks again after a failed status request`.
  - 위 회귀 테스트는 모두 고치기 전 코드에서 실패함을 확인했다.
- 2026-11-01 수정(전체 감사의 다음 항목 4개):
  - 구간 편집을 실행 취소한 뒤 저장하면 고친 문구가 빠진 빈 수정이 저장되던 문제. 구조 편집은 행의 저장 문구를 그때의 초안으로 바꿔 두므로, 저장 본문은 마지막 저장본(baseline)과 비교해 만든다(`segment-editor.js` payload). 회귀 테스트: `whitebox-editor.spec.cjs`의 `undoing every structure edit still saves the text edits`.
  - 설정이 바뀐(CONFIG_CHANGED) 목차 요청 하나 때문에 묶음이 멈추던 문제(5.1). 회귀 테스트: `test_video_workflow.py`의 `test_config_changed_chapter_request_does_not_hold_the_batch`.
  - 작업 폴더를 옮기면 이어 하기(409)와 끝나지 않은 작업 초기화(503)가 막히던 문제(3.1). 회귀 테스트: `test_workspace_move.py`.
  - 자막 저장 트랜잭션이 실패하면 분할 판단 기록 파일만 남아, 그 영상은 다시 해도 원구간으로 저장되던 문제. 자막이 없음을 쓰기 잠금 안에서 확인한 뒤이므로 남은 기록은 덮어쓴다(`store.complete`). 회귀 테스트: `test_whitebox_core_store.py`의 `test_leftover_audit_from_failed_save_is_replaced`.
  - 위 회귀 테스트는 모두 고치기 전 코드에서 실패함을 확인했다.
- 2026-11-01 교체(reference 방식 목차·요약): `test_summary_titles.py`·`test_analysis_refinement.py`와 DP·보정·제목 모듈 테스트를 삭제하고, anchor 매칭·투영·cascade 요약 테스트를 넣었다. Python unittest 712 통과·3 SKIP, Node 7, Playwright `whitebox-chapters` 2·`whitebox-frontend` 52 통과. 실제 Qwen 스모크는 7.1·7.2에 기록.
- 2026-11-01 수정(전체 감사의 우선 항목 4개):
  - '서버 종료'가 실행 중인 묶음을 재시작·초기화할 수 없게 남기던 문제(3.2). 회귀 테스트: `test_whitebox_core_worker.py`의 `test_shutdown_mid_video_leaves_batch_restartable`(고치기 전 코드에서는 `interrupted`·전부 `failed`로 실패함을 확인).
  - 서버를 다시 켠 뒤 열린 화면의 저장이 모두 403으로 실패하던 문제(3.2). 회귀 테스트: `whitebox-frontend.spec.cjs`의 `api refreshes a stale token once after a server restart`. 실제 서버를 같은 DB로 다시 켠 뒤 저장해 '변경사항을 저장했습니다'를 확인했다(고치기 전: '앱 화면을 새로고침한 후 다시 시도해주세요').
  - 처리 중 새로고침·두 번째 탭에서 파형이 작업 끝까지 안 뜨던 문제(6절). 회귀 테스트: `whitebox-frontend.spec.cjs`의 `waveform: a busy server (429) is asked again at a steady pace until the waveform arrives`(고치기 전 코드에서는 파형이 뜨지 않아 실패함을 확인).
  - 첫 설치가 import 검사에서 실패해도 다음 실행이 준비 완료로 넘어가던 문제(3.1 Python 환경 확인). 회귀 테스트: `test_windows_environment.py`의 `test_unverified_environment_is_checked_again_before_use`.
- 2026-10-31 수정: 일시중지가 남긴 대기 전체 요약(pending) 때문에 작업 초기화가 '전체 요약 생성을 취소하고 정리가 끝난 뒤 초기화해주세요.'로 막히던 결함. 초기화는 이제 대기 요청을 취소하고 진행한다. 회귀 테스트: `tests/test_whitebox_batch_upload.py`의 `test_paused_batch_with_waiting_derived_work_resets`.
- 2026-11-01 수정: '작업 중단'(작업 초기화)이 첫 클릭에 '작업 초기화를 완료하지 못했습니다…'로 실패하고 다시 누르면 되던 문제.
  - 원인: 검토 영역 파형 추출(PyAV 디코딩)이 원본 영상을 수십 초 열어 두는데, Windows는 파일이 열린 폴더를 옮기지 못한다(WinError 5). 영상을 여는 화면마다 추출을 새로 시작해 재시도도 실패할 수 있었다.
  - 수정: 파일을 옮기기 전에 파형 추출을 멈추고 막는다(6절 파형). 잠깐의 거부(재생 스트림이 닫히는 중)는 0.3초 간격으로 최대 10번 다시 시도한다. 다른 화면에서 초기화가 끝나 묶음이 지워진 경우(404)는 '상태 조회 반복 실패' 대신 그 화면을 닫는다(`history-deleted`).
  - 회귀 테스트: `test_waveforms.py`의 `test_release_stops_running_extraction_and_blocks_new_ones`, `test_whitebox_batch_upload.py`의 `test_reset_releases_waveform_first_and_retries_locked_move`·`test_reset_gives_up_after_repeated_locked_moves`·`test_events_history_deleted_and_read_failures`.
- 2026-11-01 수정: 음성 인식 중인 영상의 파형이 '오디오 추출 중'에서 몇 분씩 뜨지 않던 문제.
  - 원인: 파형 추출(PyAV 디코딩)이 서버 프로세스의 스레드에서 돌아 같은 프로세스의 음성 인식 스레드와 GIL을 다퉜다. 추출은 프레임(27분 영상에 약 7.8만 개)마다 GIL을 놓았다 다시 잡는데, 인식 스레드가 GIL을 쥐고 있으면 매번 기다린다.
  - 측정(27분 강의 영상): 실행 중인 앱에서 인식 중 파형이 약 4분 걸렸다. 같은 시각 별도 프로세스로는 16초였다. 파이썬 계산 스레드 하나를 같이 돌리면 혼자 15초인 추출이 10분 넘게 끝나지 않았다.
  - 수정: 디코딩을 자식 프로세스로 옮겼다(6절 파형). 같은 계산 스레드를 같이 돌려도 9초. 격리 서버에서 실제 turbo 인식이 도는 동안 파형 요청은 26초에 끝났고(다른 서버의 인식 작업도 동시에 CPU를 쓰던 중), 인식은 계속 진행됐다.
  - 회귀 테스트: `test_waveforms.py`의 `test_release_stops_running_extraction_and_blocks_new_ones`가 자식이 연 파일을 release 뒤 이름을 바꿀 수 있는지 확인한다. 같은 프로세스의 GIL 다툼 자체는 단위 테스트로 고정하지 않았다(시간 측정이라 불안정).
- 2026-11-01 수정: 작업 기록 펼침 목록이 펼친 직후 오른쪽이 약 15px 줄어들던 문제.
  - 원인(Chrome 156 측정): Chrome이 꾸밀 수 있는 선택칸 목록(`::picker(select)`, `overflow: auto`)을 처음 배치할 때 세로 스크롤바 폭을 너비에 넣었다가, 약 0.25초 뒤 다시 배치하면서 뺀다(212→197px). 스크롤을 끄거나 스크롤바 자리를 고정하면 처음부터 고정 너비로 열렸다.
  - 수정: 스크롤바 자리를 늘 비워 둔다([DESIGN](../DESIGN.md) 펼침 목록). 목록 짧음·40개 이상 긺 모두 열린 동안 너비 변화 0건, 편집 버튼은 잘리지 않는다.
  - 같이 고친 것: 진행 상황이 올 때마다(1초) '작업 기록·편집' 줄의 속성을 같은 값으로 다시 쓰던 것을, 바뀔 때만 쓰게 했다. 또 첫 실행 때 열린 작업 대신 '새 작업'에 체크가 남던 문제는 `openBatch`가 선택칸을 연 작업에 맞추도록 고쳤다.
  - 검증: Playwright `playwright.config.cjs` 6건 통과, `whitebox-frontend` 46건 중 44건 통과. 실패한 2건(다크)은 다시 돌려 양 테마 모두 통과했다. 같은 시각 다른 작업이 그 spec과 화면 파일을 고치던 중이었다. Chrome 156에서 측정했다.
- 2026-10-31 수정: 크게 녹음돼 잘린(클리핑) 영상의 파형이 거의 사각형으로 보이던 문제. 버킷별 최소·최대 봉우리 대신 가장 큰 값에 맞춘 음량(RMS)을 쓴다(6절). 회귀 테스트: `tests/test_waveforms.py`의 `test_brief_full_scale_peaks_do_not_fill_the_height`(예전 방식이면 전부 1.0), `test_silent_audio_is_flat_and_finite`.
- 2026-10-31 수정: 요약 생성 중 일시중지하면 그 요약이 끝날 때까지 약 144초 동안 '일시중지 처리 중'이던 문제. 목차·제목·요약은 이제 바로 멈추고 재시작 때 이어 한다(5.1). 같이 고친 것: 큐로 들어온 단독 목차·요약 실행 중에 일시중지하면 서버를 재시작할 때까지 '일시중지 처리 중'에 머물던 결함, llama-server 종료로 생긴 목차 연결 오류를 실패로 기록하던 결함. 회귀 테스트: `test_summary.py`의 `test_pause_interrupts_running_summary_and_restart_resumes`·`test_stop_route_pauses_running_text_work`, `test_analysis_requests.py`의 `test_pause_interrupts_running_titles_and_resumes`, `test_whitebox_core_worker.py`의 `test_pause_during_*_settles_stopped`.
- 2026-10-31 수정: 작업 폴더를 옛 Codex 폴더에서 옮긴 뒤, 옛 작업 35개 중 34개의 영상 경로가 옛 위치를 가리켜 재시작('재시작할 원본 영상 파일이 없습니다')·작업 초기화(소유 경로 아님)·재생이 막히던 결함. 서버 시작 때 경로를 새 위치로 고친다(3.1). 같은 날 일시중지 작업이 대기 요약 때문에 기록 관리에서 삭제되지 않던 결함도 고쳤다(5.1). 회귀 테스트: `tests/test_whitebox_core_store.py`의 `test_relocate_media_after_workspace_move`, `tests/test_whitebox_core_config.py`의 `test_paused_batch_with_waiting_derived_work_can_be_trashed`.
- 2026-10-31 수정: 처리 현황의 진행 중 단계 원이 깜빡이지도, 빛나지도 않던 문제. 등록 안내를 지우며 `progress-status.css`의 두 줄짜리 선택자 끝줄만 지워 앞줄이 쉼표로 끝났고, 브라우저가 뒤따르는 `@keyframes processing-pulse`까지 잘못된 규칙으로 버렸다(같은 규칙이 맡던 '시작한 작업의 등록 칸 숨김'도 함께 꺼짐). 선택자를 닫아 복구했다. `light-sidebar.spec`은 이제 애니메이션 이름뿐 아니라 실제 실행(`getAnimations`)과 밝기 변화(0.4↔1)를 확인한다. 깨진 CSS로 되돌려 이 검사가 6개 폭·테마 모두에서 실패하는 것도 확인했다.
- 2026-10-31 화이트박스 검사로 수정한 주요 동작 변경(상세·회귀 테스트는 [WHITE_BOX_TEST_PLAN](WHITE_BOX_TEST_PLAN.md) 첫 절):
  - 업로드 파일명: Windows 예약 이름 변형(`CON .mp4`, 첨자 COM/LPT, CONIN$/CONOUT$)과 255 UTF-16 단위 초과(Linux는 255바이트 초과)는 거부한다. 한 파일의 저장 오류는 그 파일만 거부하고 나머지는 유지한다.
  - MP4 렌더 요청이 큐 제출 단계에서 실패하면 대기 상태로 남기지 않고 `failed`로 기록한다(단일·일괄 모두).
  - 일괄 ZIP: 파일이 사라지면 대여를 즉시 반환하고 404, 중단된 다운로드는 파일을 닫은 뒤 정리한다.
  - 휴지통 영상은 용어 검토·사전 후보·사전 등록에서 410, 없는 영상은 404다.
  - 사전 후보는 이미 등록된 오인식 표현으로 바꾸는 쌍을 제외하고, 첫 저장이 구조 변경이어도 AI 원본과 비교해 후보를 만든다. 병합 CSV 충돌은 409다.
  - 손상된 체크포인트·이전 목차 결과의 형식 오류는 500 대신 정해진 오류 코드로 응답한다.
- 2026-10-31 화면 JS 화이트박스 검사로 수정(F1~F8, C1~C2):
  - 연결 끊김·JSON이 아닌 오류 응답이 `Failed to fetch`·해석 오류 원문 대신 한국어 안내로 표시된다(요청·다운로드·용어 검토·파형).
  - 구조 편집 적용·실행 취소 후 키보드 초점이 편집한 자막 입력칸에 남는다.
  - 일괄 ZIP 취소 직후 늦게 온 상태 조회가 '취소됨'을 덮어쓰지 않는다.
  - 겹침 검증 안내는 모든 구조 편집에 맞는 문구다. 요약 상태 조회 오류에는 이전 자원 사유를 붙이지 않는다. MP4 상태 조회가 계속 실패해도 같은 오류 토스트는 한 번만 표시한다(F9~F11).
  - Chrome 94: `inert` 미지원 시 서버 종료 후 작업 영역 조작 요소를 비활성화하고, `::backdrop`에 배경 흐림 값을 직접 선언한다.
- 2026-10-30에 수정한 결함:
  - D1: 저장한 구조 자막의 구간 재인식 차단
  - D2: 이전 리비전 대기 요청의 요약 상태 표시
- 원인, 수정 내용, 검증은 [WHITE_BOX_TEST_PLAN](WHITE_BOX_TEST_PLAN.md) 첫 절에 있다.

### 8.4 미검증 항목
- reference 방식 목차·요약(7.1·7.2)의 실제 Qwen 실행은 20분·33분 영상 각 1건만 돌렸다. 다른 주제·10분 미만(T1)·60분 이상 영상, REFINE 병합 한도의 다른 영상 검증은 아직이다.
- 다양한 실제 한국어 영상에서 목차 경계·제목·요약을 사람이 평가하는 작업
- 세 Whisper 모델의 속도·메모리·품질 비교
- 시스템 전체 최대 RAM, 대량 큐와 장시간 사용, 발열
- 완전히 빈 PC에서 `방울자막 실행.bat`으로 모든 모델을 처음부터 받는 과정
- Rocky Linux 실기 실행(실행 경로는 구현, 정적 검토만 함), Chrome 94 실기 실행(화면 코드 정적 호환 검토는 완료, [WHITE_BOX_TEST_PLAN](WHITE_BOX_TEST_PLAN.md)), OS 전체 폐쇄망 환경, 실제 FFmpeg/libass로 MP4 출력
- 실제 IME 연속 입력, 보조기기, 폰트 확대
- 전체 화이트박스 버튼 검사(진행 중)

### 8.5 코드 다이어트 (2026-11-02 시작)
목적: 폐기 설계 문서와 중복·사장 코드를 **단계마다 커밋 1개**로 줄인다. 단계마다 "지우기 전 증거(참조 0건 grep 또는 테스트) → 지움 → 전체 테스트 → 커밋" 순서이며, 되돌리기는 해당 커밋 `git revert` 한 번이다. 사용자 결정: 옛 md는 삭제 대신 `docs/history/` 이동, 옛 데이터 호환 코드('sentence' 분할 모드·옛 평면 업로드 경로·옛 UI interval 처리)는 제거, 손으로 돌리는 CDP 브라우저 스크립트는 제거(모델 품질 측정용 `run_*_quality`·`run_summary_cpu`·`run_analysis_smoke` 는 유지).

사전 조사 결과(2026-11-02, ast 도달성·grep): 백엔드 최상위 이름 519개 중 미사용 0, 테스트 전용 1(`Store.analysis_source`), 모듈·설정·라우트 미사용 0. 줄일 수 있는 곳은 문서(md 75개 중 약 50개가 폐기 설계 기록), 테스트 중복, 옛 데이터 호환 분기다.

기준선(0단계, 주석·빈 줄 포함 줄 수):

| 항목 | 기준선 |
|---|---|
| `backend/app/*.py` | 12,118줄 / 44파일 |
| `frontend/*.js` + `index.html` | 5,846줄 / 20 JS |
| `tests/test_*.py` 등 Python | 15,775줄 / 62파일 |
| `tests/*.cjs` Playwright | 8,707줄 / 32파일(설정 12개 포함) |
| Git 추적 md (reference_project 제외) | 75개 |
| unittest | 713 통과, 3 SKIP |
| Playwright `playwright.config.cjs` | 3 통과, 3 실패 |

Playwright 3건 실패는 코드 변경 전 상태다. `editor-density`(1440 라이트에서 편집기 높이 계약 5건), `theme`(테마 토글이 `/analysis`·`/summary` GET 2건을 보냄), `web_design`(영상·요약·목차 보기 묶음 순서 1건). 측정 시점의 작업 트리에는 다른 세션이 작업 중인 미커밋 화면 변경(`index.html`·`transcript.js`·`workspace-shell.css`·`json-view.js`·`whitebox-chapters.spec.cjs`)이 있었으므로 실패 원인이 커밋된 코드인지 그 변경인지는 가리지 않았다. 다이어트 범위가 아니므로 고치지 않았고, 각 단계의 판정은 "3 통과 유지"로 둔다. 별도 수정 대상.

1단계 결과(2026-11-02): 폐기 설계·완료 계획·대체된 UI 안 md 31개와 감사 증거 JSON 3개를 `docs/history/`(audit 포함)로 `git mv`. 현행 md 23개, history 52개. 링크 80곳을 새 경로로 고치고 이전부터 깨져 있던 링크 9곳(README 의 CHAPTER_SUMMARY, history 안 상대 경로, 정독 가이드의 개인 PC 절대 경로 → `../reference_project/`)도 함께 고쳐 추적 md 75개의 상대 링크 깨짐 0. 코드 변경은 `analysis_model_spec.py` 주석의 문서 경로 한 줄뿐이며 unittest `test_analysis_model` 14 통과.

2단계 결과(2026-11-02): 참조 0건인 `frontend/images/bangwooli_header.png`(715KB), 격리 Chrome CDP 검사 스크립트(`run_reflow_browser`·`run_whitebox_dark_browser`·`whitebox_button_inventory`, `support/cdp.py`·`browser.py`)를 삭제하고, Playwright spec 이 합성 서버로 쓰는 `run_review_browser`·`run_analysis_browser`·`run_waveform_browser`는 `--serve` 부분만 남겼다(495→98, 435→78, 311→77줄). 처음 조사에서 "손으로만 돌린다"고 본 세 스크립트는 spec 이 서버로 쓰고 있었으므로 통째로 지우지 않았다. 화면에서는 늘 null 이던 `legacySummary`(analysis.js·whole-summary.js, 과거 저장 요약 문구 `#whole-summary-version` 포함)와 그리지 않는 `processingTimeLabel`(queue-view.js)을 그 검사와 함께 제거. 첫 정리에서 whole-summary.js 아래쪽의 `legacy` 참조 한 곳을 놓쳐 화면 초기화가 멈췄고(Playwright 전부 실패), 합성 서버를 브라우저로 열어 ReferenceError 를 찾아 고쳤다. `tools/llama-*.zip`은 Git 미추적이라 그대로 둔다. 검증: Node 단위 3 통과, unittest `test_summary*` 39 통과, Playwright 설계 스펙 6/6·whitebox-chapters 2/2·whitebox-frontend 52/52 통과(합성 서버 3종이 --serve 전용으로도 뜬다는 증거).

3단계 결과(2026-11-02): 동작 변화 없는 정리. 테스트만 쓰던 `Store.analysis_source`를 `tests/test_analysis_compat.py` 헬퍼로 옮기고, `subtitle_reflow.fragmented_indices(mode)`의 안 쓰는 인자, `summary_generation.generate(diagnostic=)`의 안 쓰는 인자(docstring 의 "checkpoint·save 는 호환용"도 틀린 설명이라 고침), `summary_service._record_failure`의 아무도 세우지 않는 `summary_diagnostic_logged` 검사, `main.__all__`의 SaveBody·StartBody 재export(테스트는 api_models 에서 직접 import), `store.__all__`의 export_text·DomainError·JobStopped 재export(analysis_schema·batch_download 는 subtitle_exports 에서 직접 import)를 제거. **남긴 것과 이유:** 단일 파일 `json`·`vtt` 다운로드 형식은 UI 는 안 쓰지만 `test_analysis` 3곳이 검사하고 zip 에도 같은 함수가 쓰여 2줄 줄이려고 테스트를 고칠 가치가 없음. `jobs.processed` 쓰기는 읽는 화면이 없지만 `worker_pipeline_contract` 기준 fixture 와 `test_media_probe`가 값을 고정하고 있어 그대로 둠(컬럼은 add-only 규칙). 검증: 전체 unittest 713 통과, 3 SKIP(백엔드 −38 +21줄).

4단계 결과(2026-11-02): 옛 데이터 호환 분기 제거(사용자 승인). (1) 문장 분할 모드 `sentence_regroup` 과 전용 상수·`segmentation.py` 분기·StartBody Literal·파일명 라벨·화면 분기를 삭제하고 옛 행은 `Store` 가 읽을 때 `auto` 로 매핑(한 줄, shortcut 주석). `sentence_segmentation.py` 는 공용 도구(Kiwi·timed_units·is_protected_pair·한도)만 남아 305→128줄. (2) 옛 화면의 interval 추정 `_segmentation_mode` 를 한 줄로. (3) 옛 평면 업로드(`uploads/<작업 ID>.<확장자>`)는 작업 폴더 이동 때 옮기지 않고 초기화 소유로도 보지 않는다. (4) 환경변수 별칭 `SUBTITLE_ANALYSIS_MODEL`·`SUBTITLE_SUMMARY_MODEL` 기본값 제거(`SUBTITLE_TEXT_MODEL` 만; 테스트가 명시적으로 넘기는 model_env 는 그대로). (5) 요청 기록 없는 옛 대기 실행 정리, 분할 기록 버전 1, 체크포인트 `source_path` 허용 삭제. 테스트·fixture 는 같은 커밋에서 맞췄다. 검증 수치는 8.2 관측.

5단계 결과(2026-11-02): 계획은 "중복 600~900줄 병합"이었으나 메서드 단위(assert 단위)로 대조한 결과 `test_whitebox_core_analysis*`·`_summary`(46개)는 진짜 중복 2개, `test_basis_*`(5파일)는 9개, `test_readable_cues` 3개뿐이고 나머지는 다른 파일에 없는 실패 경로 검사였다. 따라서 파일 삭제·이동은 하지 않고 **확인된 중복 메서드 15개와 죽은 헬퍼(`row`·`loose`)·안 쓰는 import 만** 지웠다(테스트 −약 120줄). 남은 검사 수는 줄지만 검사하는 동작은 줄지 않는다. 지운 중복마다 같은 동작을 검사하는 대상: whitebox_core_analysis2 `test_missing_original`→compat `test_s1_t06_missing_original_is_never_fabricated`, whitebox_core_summary `test_checkpoint_incompatible`→test_summary `test_checkpoint_rejects_changed_input`, chapters_only `test_complete_checkpoint_needs_no_embedding_or_model_start`→topics `test_checkpoint_revalidates_ownership_and_skips_embedding_and_model`, basis_checkpoint_open `test_prepared_resume_with_valid_audio`→whitebox_core_checkpoints `test_windows_persist_prompt_and_boundaries`, basis_dispatch `test_worker_whisper_options`→worker_pipeline_contract 기준 fixture·`test_audio_gate_*`→test_media_probe, basis_worker_errors `test_audio_domain_error_preserved`·`test_cleanup_error_keeps_completed_subtitles`→test_media_probe·whitebox_core_worker, basis_media_probe 4건→test_media_probe, readable_cues 3건→whitebox_text·whitebox_core_config.

6단계 결과(2026-11-02): Playwright 설정 12개를 `tests/playwright.config.cjs` 하나의 `projects`(design·ui·whitebox·whitebox-frontend·whitebox-batch)로 합쳤다. 설정끼리 다른 것은 testMatch·timeout·outputDir 뿐이었다. `whitebox-frontend.spec.cjs` 끝의 417KB 인라인 소스맵 주석(어떤 원본도 가리키지 않음)을 지워 598KB→181KB. 분할 spec 7개와 테마 spec 3개의 "겹치는" 단언은 각각 다른 서버·실제 저장 경로를 거치는 종단 검사라 지우지 않았다(조사 추정 약 155줄, 검증 가치가 더 큼).

최종 결과(2026-11-02, 커밋 eebb1f1→379fe78, 단계별 커밋 b5294ad·5817b74·0c34ff7·64e6b8f·6e5b4f5·379fe78):

| 항목 | 기준선 | 뒤 | 비고 |
|---|---|---|---|
| 현행 md / history md | 54 / 21 | 23 / 52 | 이동만, 삭제 없음 |
| `backend/app` 줄 | 12,118 | 12,010 | 다이어트 −278 +53 (같은 기간 다른 세션의 기능 커밋 포함) |
| `frontend` 줄 | 5,846 | 5,847 | 다이어트 −약 40, 같은 기간 다른 세션의 곁 패널·JSON 보기 기능 +약 150 |
| `tests` Python 줄 | 15,775 | 14,319 | −1,915 +139 (CDP 스크립트·중복 메서드) |
| `tests` Playwright 파일 | 32 | 21 | 설정 12→1, spec 598KB→181KB |
| unittest | 713 | 687 | 삭제한 26건은 삭제 코드의 검사 10건 + 중복 15건 + 환경변수 별칭 1건 |
| Playwright | 설계 3/6 | 79건 중 75 통과 확인(whitebox-batch 4 는 FFmpeg 필요로 미실행) | 기준선 실패 3건은 다른 세션 변경 탓 |

7단계(2026-11-02, Git 밖 디스크 정리, 커밋 없음): 저장소 루트의 옛 세션 작업 사본 `.harrier-*`·`.model-switch-*`·`.refactor-*`·`.work-*`·`.workflow-docs`·`.state`, 앱 `.state/` 안의 검사 산출물(whitebox-*·web-redesign·light-* 등 QA 폴더와 스모크 로그·스크립트), `__pycache__`, 압축 해제본 옆의 `tools/llama-*.zip` 을 지웠다(약 1GB). 남긴 것: 앱 실행 상태 `.state/chrome-profile`·`launcher.*`·`server.*`·`summary-errors.jsonl`, `mylab/`, `.vscode`·`.impeccable`·`.playwright-mcp`, 남의 미추적 파일. 검사 산출물 폴더는 다음 Playwright 실행 때 다시 생긴다.

하지 않은 것: 분할 spec 의 겹치는 단언 정리(6단계 사유), unittest 파일 병합·이동(5단계 사유), 단일 파일 json·vtt 형식과 `jobs.processed`(3단계 사유).

단계: 0 기준선(이 소절) → 1 문서 이동·링크 수정 → 2 미사용 파일 삭제(이미지 1, CDP 스크립트) → 3 백엔드 소량(미사용 인자·재export·단일 파일 json/vtt 형식) → 4 옛 호환 코드 제거 → 5 unittest 중복 병합 → 6 Playwright 설정 통합·중복 스펙 병합. 각 단계의 실제 수치는 끝날 때 이 표 아래에 더한다.

## 9. 예정 작업

- **전체 요약 파일 다운로드 (R-10 후속):** 아직 설계하지 않았다.
- **처리 시간 단축 (계획, 실험 전, 2026-11-03):** 영상 등록부터 km101 JSON까지 전체 시간을 단계(S0 계측 → S1 음성 추출 → S2 STT → S3 분할 → S4 Harrier → S5 목차 Qwen → S6 요약 → S7 JSON → S8 단계 간 일정)별로 줄인다. 운영 DB 기록상 STT가 영상 길이의 0.76~1.12배, 목차가 0.37~0.45배로 전체(약 1.3~1.4배)의 대부분이다. 단계별 근거·실험·판정 기준·공통 규칙은 [SPEED_ROADMAP_20261103](SPEED_ROADMAP_20261103.md).
  - 목차·요약(LLM) 단계 연구(2026-11-03, 예비 측정, 코드 변경 없음): [SPEED_LLM_RESEARCH_20261103](SPEED_LLM_RESEARCH_20261103.md).
    - 확인한 것: 16스레드 출력 생성이 P코어 8스레드보다 느리고 불안정하다. 입력 처리는 전력 한도로 30~35 tok/s다.
    - 기각: n-gram·0.8B draft 추측 디코딩과 병렬 슬롯은 이 CPU에서 이득이 없다.
  - 본 실험(2026-11-03~04, A·B·C 실제 파이프라인): [SPEED_LLM_RESULTS_20261104](SPEED_LLM_RESULTS_20261104.md). 세 방법 모두 기각했고, 현재 설정(`-t/-tb` = `cpu_threads`, 메시지 한 턴)을 유지한다.
    - P코어 8스레드: 약 5% 단축(기준 15%)에 그쳤고, 품질 지표 일부가 기존 범위를 벗어났다.
    - 전사문 공유 멀티턴: 20분 영상에서 PLAN 출력이 길이 제한에 닿아 실패했고, 31분 영상에서 이웃 구간 섞임이 늘었다.
    - EcoQoS 해제: 효과가 없었다.
    - 같은 설정끼리의 시간 차이가 최대 1.7배로, PC 전력 상태가 방법 효과보다 크다.
- **영상별 객관식 문제 생성 (제안, 구현 전):**
  - 저장된 자막과 목차로 목차마다 난이도 하·중·상 문항을 하나씩 만들고(확정, 2026-10-30), 문항마다 근거 자막 구간을 붙인다. 결과 단위는 영상 한 개다.
  - 모델은 기존 Qwen3.5-4B를 재사용한다. AIHub「영상 교육자료 기반 문제 생성 데이터」의 KoBART는 가중치가 없고 입력이 512 토큰으로 제한되어 쓰지 않는다. 이 데이터는 평가셋으로 쓴다. 기본 Qwen이 기준에 못 미칠 때만 문제 요청 전용 LoRA 어댑터 학습에 쓴다([QUESTION_LORA_TRAINING](QUESTION_LORA_TRAINING.md), 예정).
  - 시작 방식, 문항 수, 유형 등 사용자 확정이 필요한 결정과 평가 기준은 [QUESTION_GENERATION_DESIGN](QUESTION_GENERATION_DESIGN.md)에 있다.
- **reference 방법론 이식 (1차 구현 2026-11-01):** 목차(7.1)·전체 요약·키워드(7.2)·km101 형식을 교체했다. 실영상 2건 실측과 REFINE 병합 한도 적용은 끝났다(7.1·7.2). 남은 것: 보기 모드의 소제목·태그 표시, 사용자 구간 수 지정 UI, Rocky Linux 확인.
  - `reference_project/`(water_STT)는 다른 사람이 만든 이전 프로젝트다. Git에서 제외했고 방법론 참고용으로만 쓴다(읽기 전용).
  - 사용자 확정(2026-11-01): 자막 이후 단계(목차 → 목차별 요약 → 전체 요약 → 키워드)를 reference 방식으로 바꾸고, 결과 JSON은 `reference_project/요약 결과파일/km101.json`·`rs101.json`과 같은 형태로 내려받는다. 방울자막에 없는 항목(키워드 `tag_text`/`tag_all_text`, 구간 요약 등)은 reference 코드를 이용해 추가한다. **영어 번역(ko2en)은 필요 없다**(키만 빈 문자열로 유지).
  - 코드 정독 결과와 결정 목록: [REFERENCE_PIPELINE_ANALYSIS_20261101](REFERENCE_PIPELINE_ANALYSIS_20261101.md)(reference 사양), [BANGUL_PIPELINE_ANALYSIS_20261101](history/BANGUL_PIPELINE_ANALYSIS_20261101.md)(현재 구현·테스트 기준선), [RESULT_JSON_FORMAT_20261101](RESULT_JSON_FORMAT_20261101.md)(목표 JSON 필드 표), [PORT_GAP_ANALYSIS_20261101](history/PORT_GAP_ANALYSIS_20261101.md)(단계 매핑·제약 차이·결정 목록·이식 지시 초안).
  - 핵심 제약: reference는 vLLM GPU `gpt-oss-120b`·동시 8요청·전문 전체 입력을 전제로 하고, 방울자막은 CPU Qwen3.5-4B(문맥 8,192, `--parallel 1`)다. 전체 요약 direct 모드와 SRT 전체 교정은 문맥을 넘으므로 그대로 옮길 수 없다(PORT_GAP 3절 수치).
  - 이식 전에 측정 항목과 판정 기준을 이 문서에 먼저 정의한다(PORT_GAP 7절 8번에 초안).

## 10. 관련 문서
- **제품과 디자인:** [PRODUCT](../PRODUCT.md), [DESIGN](../DESIGN.md)
- **실행 안내:** [README_WINDOWS](../bangul-subtitle-windows/README_WINDOWS.md), [README_DEPLOYMENT](../bangul-subtitle-windows/README_DEPLOYMENT.md)
- **리팩터링 구조:** [REFACTORING](REFACTORING.md)
- **코드 정독 순서:** [BANGUL_CODE_READING_GUIDE](BANGUL_CODE_READING_GUIDE.md). 처음 읽는 사람을 위한 파일·함수 순서와 확인 질문
- **자막 이후 단계 정독·reference 대조:** [BANGUL_AFTER_SUBTITLE_READING_GUIDE](BANGUL_AFTER_SUBTITLE_READING_GUIDE.md). 목차·요약·km101 흐름을 [EDO_STT_AI_CODE_READING_GUIDE](EDO_STT_AI_CODE_READING_GUIDE.md)(reference 정독 가이드)와 단계별로 맞춰 본다
- **reference 사양·결과 형식:** [REFERENCE_PIPELINE_ANALYSIS_20261101](REFERENCE_PIPELINE_ANALYSIS_20261101.md), [RESULT_JSON_FORMAT_20261101](RESULT_JSON_FORMAT_20261101.md). 이식 전 구현 분석과 결정 목록(BANGUL_PIPELINE_ANALYSIS, PORT_GAP_ANALYSIS)은 history 에 있다
- **보안·무결성:** [SECURITY_INTEGRITY](SECURITY_INTEGRITY.md)
- **과거 문서:** [docs/history](history/INDEX.md)(릴리스 감사, 두 영상 E2E, 폐기 설계·UI 안 포함). 당시 상태의 기록이며 현재 사양이 아니다.
