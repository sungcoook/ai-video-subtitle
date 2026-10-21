# 방울자막

Windows 실행본의 현재 사양, 기술 판단과 영상별 후처리 실험 계획은 [설계·검증 문서](docs/ENGINEERING.md)를 따릅니다. 해당 문서는 기능·설계 변경과 함께 갱신하며, 구현된 기능과 미실행 계획을 구분합니다. 작업 규칙은 [AGENTS.md](AGENTS.md)에 있습니다.

### Windows 실행본의 파일별 파형 진행률

`윈도우방울자막/bangul-subtitle-windows/`는 처리현황의 현재 영상에만 실제 오디오 파형을 표시합니다. 영상 목록에는 파일명·처리 상태·재시도 버튼을 표시합니다. WaveSurfer.js 7.12.12와 BSD-3-Clause 라이선스를 로컬에 포함하므로 CDN이나 프런트엔드 빌드가 필요하지 않습니다. 서버는 원본 오디오를 스트리밍하여 최소·최대 피크만 전달합니다. STT 추론·체크포인트를 변경하지 않으며 전체 진행률 막대와 집계도 유지합니다. 아래 저장소 루트 소스 설명과 적용 범위를 구별합니다.

미진행은 `#BAE6FD`, 진행은 `#2563EB`이며 세로 커서는 없습니다. 파일별 보간 상태를 공유 requestAnimationFrame 루프로 갱신해 확인된 STT 목표까지만 650ms 동안 채웁니다. 파형과 퍼센트는 같은 표시값을 사용하고 영상 재생 위치와 연결하지 않습니다. 진행률 갱신만으로 피크를 다시 추출하거나 파형을 재생성하지 않습니다.

브라우저는 처리현황의 현재 영상 피크만 요청합니다. 피크 캐시 16개를 유지하고 화면 파형은 1개만 표시합니다. 서버는 동시 추출 1개·메모리 캐시 16개이며 3시간 초과·25초 추출 예산 초과·디코딩 실패 시 실제 진행률의 기본 막대로 대체합니다. 브라우저의 전체 MP4 디코딩이나 Object URL을 사용하지 않습니다. 구현·검증 범위는 [설계 문서](docs/ENGINEERING.md#34-파일별-실제-오디오-파형-진행률)에 기록합니다.

**2026-10-20 최종 릴리스 판정: NO-GO.** 사용자 사전은 Git 원본 5개 항목으로 로컬 복구했고 Windows 회귀는 통과했습니다. 실제 Rocky Linux·Chrome 94.0.4606.81·OS 수준 폐쇄망 검증은 BLOCKED입니다. 최신 판정과 과거 기록의 구분은 [6-5 최종 감사](docs/audit/RELEASE_6_5_20261020.md)를 우선합니다.

교육영상의 한국어 음성을 로컬에서 인식하고, 사람이 영상과 대조하여 자막 내용·시간 구간을 검수하는 웹 프로그램입니다. FastAPI + HTML/CSS/JavaScript + faster-whisper 구조이며 프론트엔드 빌드 서버나 외부 AI API를 사용하지 않습니다.

이 문서는 **2026-10-20 실제 소스와 검사 결과를 기준으로 한 현재 안내서**입니다. 상세 개발 이유·이전 실험·보고서 근거는 [기술 기록](docs/history/README_before_cleanup.md)과 [과거 문서 목록](docs/history/INDEX.md)에 보존했습니다. 과거 문서의 UI·모델·API 설명이 현재와 다르면 이 문서와 현재 코드를 우선합니다. 남은 작업은 [NEXTSTEP.md](NEXTSTEP.md), 파일별 보존 근거는 [파일 감사](docs/FILE_AUDIT.md)를 참조합니다.

## 목차

1. [기능과 사용 흐름](#1-기능과-사용-흐름)
2. [구조와 핵심 코드](#2-구조와-핵심-코드)
3. [Windows 설치와 실행](#3-windows-설치와-실행)
4. [모델·FFmpeg·사전 준비](#4-모델ffmpeg사전-준비)
5. [자막 생성과 분할](#5-자막-생성과-분할)
6. [검수·구간 편집·저장](#6-검수구간-편집저장)
7. [일시중지·체크포인트·초기화](#7-일시중지체크포인트초기화)
8. [출력과 데이터 보존](#8-출력과-데이터-보존)
9. [API와 설정](#9-api와-설정)
10. [브라우저·업무망·Linux 배포](#10-브라우저업무망linux-배포)
11. [테스트와 제한사항](#11-테스트와-제한사항)
12. [문서와 파일 정리 정책](#12-문서와-파일-정리-정책)

## 1. 기능과 사용 흐름

1. 파일·폴더 선택 또는 드래그로 영상을 업로드합니다. 브라우저에서 고른 파일은 서버 `uploads/`로 **복사**되며, 사용자 PC 원본은 바꾸지 않습니다. 업로드만으로 추론을 시작하지 않습니다.
2. Small/Medium/Large/Turbo와 분할 옵션을 선택해 시작합니다. 여러 영상은 자연 정렬 순서로 단일 Worker에서 처리합니다. 먼저 끝난 영상부터 검수할 수 있습니다.
3. 원본 영상과 CC, 자막 시간 이동·강조를 이용해 확인합니다. `자막 켜기`/`자막 끄기`는 클릭할 동작을 나타냅니다. 정상 공백에서는 다음 자막을 미리 선택하지 않습니다. 과거 신고 영상의 실제 인식 시각 오류까지 자동 교정한다는 의미는 아닙니다.
4. `수정`에서 텍스트, 병합·분할·수동 추가·시간 변경을 **초안**에 적용하고, 미리보기·실행 취소·취소로 확인합니다. 저장해야 영구 반영됩니다.
5. 수정 모드의 빨간 안내는 품질 검토 후보, 보라색 버튼은 구간 조치, 주황색 버튼은 CSV에 등록된 표현의 교정입니다. 정상 구간도 `구간 편집` 메뉴로 조작할 수 있습니다.
6. TXT/SRT/VTT/SMI 탭은 동일 자막 데이터를 보여줍니다. 읽기 전용 `TXT 원문` 도구는 유지합니다. 별도의 상단 품질 점검·분할 내역 버튼은 없으며 내부 분석·진단 데이터는 보존합니다.
7. 저장본에서 자막·자막 삽입 MP4·다중 결과 ZIP을 받습니다. 미저장 초안은 다운로드에 자동 저장하지 않습니다.

일시중지와 체크포인트 재시작, 일시중지 완료 작업의 확인 후 초기화를 지원합니다. 일반 작업별 용량 표시·완료 작업의 임의 삭제·자동 보존기간 정리는 아직 제공하지 않습니다.

## 2. 구조와 핵심 코드

```mermaid
flowchart LR
    B[브라우저 HTML/CSS/JS] -->|업로드·편집 API| A[FastAPI]
    A --> D[(SQLite)]
    A --> Q[단일 Worker 큐]
    Q --> W[faster-whisper CPU int8]
    W --> C[원시 인식·체크포인트]
    C --> S[선택한 자막 분할]
    S --> D
    D -->|SSE·결과| B
    B -->|revision 저장| D
    D --> E[TXT/SRT/VTT/SMI 공통 변환]
    E --> F[FFmpeg MP4]
    E --> Z[ZIP 준비 스레드]
    F --> Z
```

```text
subtitle-ai-project/
├─ README.md / NEXTSTEP.md      현재 안내 / 미해결 작업
├─ INTEGRITY_AUDIT.md           감사 당시 근거와 후속 보완 기록
├─ docs/
│  ├─ FILE_AUDIT.md             분류·이동·삭제·보존 근거
│  └─ history/                 이전 설명·결과보고서·인수인계
├─ backend/
│  ├─ app/                     API·저장·추론·구간 편집·검수
│  ├─ dictionaries/            운영 CSV / 보존 JSON
│  ├─ requirements.txt         운영 직접 의존성
│  ├─ requirements-test.txt    테스트 추가 의존성
│  └─ environment-lock.txt     당시 환경 기록, 이식용 lock 아님
├─ frontend/                   HTML·CSS·JS·로컬 글꼴·SVG·PNG
├─ scripts/                    준비 도구 / 로컬 Chrome CDP
├─ tests/                      단위·API·브라우저·실험 검사
├─ test_whisper.py             초기 수동 추론 실험, 자동 실행 금지
└─ data/ uploads/ outputs/ models/ tools/ result/ references/ backups/
                               Git 제외 운영·모델·원본·도구·보관 자료
```

| 파일·모듈 | 역할과 호출 관계 |
|---|---|
| `backend/app/main.py:create_app()` | FastAPI lifespan, 정적 파일, API, 토큰·Host·CSP, Worker 및 ZIP 관리자 연결 |
| `config.py:Settings` | 저장 루트, 모델 탐색, CPU·용량·배포 경로·FFmpeg 설정 |
| `store.py:Store` | 작업/원본/구간/revision 저장, 상태 전이, `complete()`·`save()`·`recover()` |
| `worker.py:Worker.run()/batch()` | 추론과 MP4 렌더를 하나의 소유 스레드에서 순차 실행, 복구 실패 시 처리 차단/상태 안내 |
| `checkpoints.py:Checkpoints` | 오디오·VAD 시간 매핑·확정 원시 결과와 디코더 커서 영속 저장/재개 |
| `reset_jobs.py:ResetJobs` | 초기화 계획·경로 검증·격리 이동·DB 삭제·실패 재개 journal |
| `segmentation.py:segment_subtitles()` | 자동/시간/적응형/과거 sentence 모드 분기 |
| `adaptive_segmentation.py` | 제한적 후보 평가·출처·원문·시간 검증, 불확실하면 원구간 유지 |
| `sentence_segmentation.py` | Kiwi 보조 분석과 과거 sentence 설정 호환 |
| `segment_edits.py:current_segments()/normalize_structure()` | 최신 구조 revision 선택, ID/시간/출처/겹침 검증 |
| `term_dictionary.py`·`korean_review.py`·`dictionary_learning.py` | CSV 읽기·등록 표현 탐지·저장한 텍스트 수정의 선택 등록 |
| `upload_guard.py` | multipart 수신 단계 총량·임시/최종 공간 보호 |
| `batch_download.py`·`download_names.py` | 저장본 snapshot ZIP·lease·정리 / 안전한 결과 파일명 |
| `frontend/app.js` | 공통 화면 상태, SSE·API·탭·초안·저장 경쟁 처리 |
| `segment-editor.js`·`quality-analysis.js` | 구조 편집/Undo, 텍스트·시간 기반 읽기 전용 품질 분석 |
| `video-review.js`·`review-tools.js` | 영상·CC·시간 이동 / TXT 도구와 구형 브라우저 대체 오버레이 |

CSS는 여러 역할별 파일을 HTML에서 직접 읽으며 빌드 과정이 없습니다. 별도 Node/Vite/Express/React를 설치하지 않습니다. ZIP 준비는 별도 스레드지만 MP4 인코딩은 같은 Worker 큐를 이용하므로 추론 중 렌더가 대기할 수 있습니다. 동시에 여러 서버 프로세스로 같은 저장소를 열지 않습니다.

## 3. Windows 설치와 실행

현재 확인 환경: Windows, Miniforge `subtitle-ai`, Python **3.12.15**. 아래 설치는 준비 PC에서 새 환경이 필요할 때만 수행합니다. 이 문서 정리 작업에서 패키지를 설치하지 않았습니다.

```cmd
conda create -n subtitle-ai python=3.12
conda activate subtitle-ai
python -m pip install -r backend\requirements.txt
python -m pip check
```

직접 의존성은 파일에 고정된 faster-whisper 1.2.1, av 18.1.0, FastAPI 0.143.0, Uvicorn 0.54.0, python-multipart 0.0.32, kiwipiepy 0.24.0입니다. 테스트 requirements는 운영 의존성과 httpx 0.28.1을 포함합니다. 실제 설치 CTranslate2는 4.8.2이며 직접 requirements의 고정 항목은 아닙니다. PyTorch/Transformers는 현재 서비스의 직접 필수 의존성이 아닙니다. Kiwi는 문장 분석용이며 자동 맞춤법·띄어쓰기 검수용이 아닙니다.

프로젝트 루트에서 CMD:

```cmd
conda activate subtitle-ai
set HF_HUB_OFFLINE=1
set TRANSFORMERS_OFFLINE=1
python -B -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

현재 개발 PC의 PowerShell 직접 실행:

```powershell
Set-Location "$env:USERPROFILE\subtitle-ai-project"
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
& 'C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe' -B -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

다른 PC에서는 해당 위치 또는 활성화한 환경의 `python`을 사용합니다. `http://127.0.0.1:8000`에 접속하고 `/api/config` HTTP 200과 서버의 `Application startup complete`를 확인합니다. `localhost`는 로컬 이름이며 IPv6로 해석될 수 있으므로 위 명령에는 IPv4 loopback을 기준으로 접속합니다. 토큰이 포함된 config 응답을 공개 로그에 복사하지 않습니다.

종료는 서버 터미널의 Ctrl+C입니다. 네이티브 추론 반환을 기다려 종료가 지연될 수 있습니다. 운영 중 `--reload`와 다중 worker를 사용하지 않습니다. 모델이 없으면 화면은 열려도 해당 추론은 시작할 수 없습니다. FFmpeg가 없으면 MP4 관련 기능이 제한됩니다.

## 4. 모델·FFmpeg·사전 준비

### 모델

| 버튼 / ID | 신규 작업의 실제 저장소 |
|---|---|
| Small / `small` | `Systran/faster-whisper-small` |
| Medium / `medium` | `Systran/faster-whisper-medium` |
| Large / `large-v3` | `Systran/faster-whisper-large-v3` |
| Turbo / `turbo` | `mobiuslabsgmbh/faster-whisper-large-v3-turbo` |

2026-10-19에 네 운영 모델을 프로젝트의 `models/small`, `models/medium`, `models/large-v3`, `models/turbo`로 모았습니다. Small은 원래 파일을 유지했고 나머지는 Hugging Face 캐시의 링크를 따라 실제 파일로 복사했습니다. 기존 캐시와 보관 한국어 Turbo는 삭제하지 않았습니다. 모델별 출처·revision·파일 해시는 Git 제외된 `models/MODEL_MANIFEST.json`에 기록했습니다. 이동·반입 방법과 검증 범위는 [모델 관리](docs/MODELS.md)를 참조합니다.

`Settings.model_path()`는 명시한 `SUBTITLE_MODEL_*` 경로 → 작업/소스 루트의 `models/<ID>` → 해당 Hugging Face 캐시를 확인합니다. 현재 네 모델에는 override가 없으며 모두 프로젝트 `models/<ID>`가 선택됩니다. `Worker.load_model()`은 이 **로컬 폴더의 절대 경로**를 `WhisperModel(str(path), ...)`에 전달하므로 이름만으로 캐시를 다시 찾는 방식이 아닙니다. 명시 경로가 잘못되면 다른 모델로 대체하지 않습니다. 기본 캐시는 `~/.cache/huggingface/hub`, 앱의 탐색 변경 변수는 `HF_HUB_CACHE`입니다. `model.bin`, `config.json`, `tokenizer.json`과 vocabulary 파일이 필요합니다. 모델 파일은 Git에 없습니다. 앱은 `local_files_only=True`로 로딩하며 자동 다운로드하지 않습니다.

한국어 특화 Turbo `ghost613/...`는 보관된 실험 모델로 신규 Turbo 버튼에 연결하지 않습니다. 과거 저장소 이력·호환 코드·모델은 보존합니다. 모델 규모별 정확도·RAM·속도 수치를 이번에 측정하지 않았습니다.

`scripts/prepare_resources.py`는 별도 승인된 준비 PC에서 Small/Windows FFmpeg를 받는 도구입니다. 앱이 실행하지 않으며 Linux 설치 스크립트도 아닙니다. 오프라인 모델·패키지·라이선스는 사전에 준비해야 합니다.

### FFmpeg와 글꼴

`Settings.ffmpeg()`는 `SUBTITLE_FFMPEG` 명시 경로를 우선하고, 없으면 Windows에서만 `tools/ffmpeg/bin/ffmpeg.exe` 번들을 선택한 뒤 시스템 PATH를 확인합니다. Linux에서 Windows 실행 파일을 자동 선택하지 않습니다. 해당 OS 분기는 모의 테스트로 검증했으며 실제 Linux/Podman 실행은 별도 미검증입니다. FFmpeg의 `subtitles` 필터·libass·한글 글꼴이 MP4 렌더에 필요합니다. 프론트엔드 Pretendard WOFF2와 라이선스는 Git에 있지만 FFmpeg가 같은 글꼴을 자동 사용하는 것은 아닙니다.

### 사용자 사전

기본은 `backend/dictionaries/korean_terms.csv`, UTF-8 BOM이며 헤더는 정확히 다음 두 열입니다.

```csv
incorrect,correct
```

한 오인식 표현당 한 행이며 실제 용어는 이 README에 복사하지 않습니다. Excel에서는 CSV UTF-8로 저장하고 잠금이 있으면 닫은 뒤 재검수합니다. `TermDictionary.load()`가 요청마다 파일을 읽고 해시가 바뀌면 재구성하므로 **다음 검수 요청**에 반영됩니다. 이미 표시된 버튼을 실시간 자동 갱신한다는 뜻은 아닙니다. 읽기 실패는 안내하고 편집·저장은 유지합니다.

2026-10-20 조사에서 `41853b5`에 4개 항목 추가, `7e7f75c`에 5개로 변경, `9614252`에 파일 삭제된 이력을 확인했습니다. **`7e7f75c`의 109바이트 원본을 그대로 복구했습니다(5개 항목).** 재생성이나 JSON 대체가 아닙니다. 이후 미커밋 추가 내용까지 복원됐다는 뜻은 아닙니다. 조직 용어일 수 있어 실제 CSV는 `.gitignore`로 보호하고 이번 커밋·push에 포함하지 않습니다. [복구 근거와 해시](docs/audit/RELEASE_6_5_20261020.md#csv-복구)는 별도로 기록했습니다.

실제 기본 절대경로는 현재 PC의 `C:\Users\40053511\subtitle-ai-project\backend\dictionaries\korean_terms.csv`입니다. `Path(__file__).resolve()`에서 소스 위치를 찾으므로 실행 작업 디렉터리·운영 DB 루트와 무관합니다. Linux도 배포한 소스의 `backend/dictionaries/korean_terms.csv`를 사용합니다(소스 분석, Linux 실기 미검증). `SUBTITLE_TERM_DICTIONARY`를 설정하면 그 경로를 사용하므로 **override는 절대경로**로 지정하세요. 실행 중인 별도 프로세스의 환경변수까지 확인한 것은 아닙니다.

새 clone에는 실제 사전이 없습니다. 승인된 사전을 별도로 반입하세요. 원본이 없는 신규 배포만 [빈 예제 CSV](backend/dictionaries/korean_terms.example.csv)를 복사해 준비할 수 있습니다. 기존 파일은 덮어쓰지 않습니다. 다음 명령은 프로젝트 루트에서 파일이 없을 때만 생성하며, 빈 예제는 기존 데이터 복원이 아닙니다.

```sh
python -c "from pathlib import Path; p=Path('backend/dictionaries'); f=(p/'korean_terms.csv').open('xb'); f.write((p/'korean_terms.example.csv').read_bytes()); f.close()"
```

일반 UTF-8/BOM UTF-8 및 LF/CRLF/CR을 읽고 완전히 빈 줄은 건너뜁니다. `,`처럼 비어 있는 셀의 행, 앞뒤 공백, 셀 내 줄바꿈, 중복 오인식(같은 교정어여도), 다른 항목의 정답과 충돌하는 오인식은 거부합니다. 헤더 순서·열 수는 엄격하며 1MiB/10,000행 제한입니다. 쉼표·따옴표는 CSV 인용 규칙을 사용합니다. 등록된 표현만 주황색으로 제시하고 클릭은 초안만 변경합니다. 명시 저장 후 유지되며, 저장한 짧은 교정의 후보도 사용자가 선택해야 CSV에 추가됩니다. 추가 시 `backups/` 원본 보존·전체 검증·원자 교체를 유지합니다. 이번 격리 검사에서 오류 후 정상 CSV를 다시 읽으면 오류 안내가 사라짐을 확인했습니다. CSV 읽기와 사전 폴더의 쓰기·백업 생성 권한은 별도로 필요합니다.

## 5. 자막 생성과 분할

`main.uploads()`가 용량/형식/컨테이너를 검증하고 파일과 Batch/Job을 등록합니다. `Store.start()`에 모델·분할 설정을 고정한 뒤 `Worker.submit_batch()`가 큐에 넣습니다. `Worker.load_model()`은 CPU/int8 모델 하나를 재사용하며 모델 ID·저장소·경로·파일 크기/수정 시각이 바뀌면 이전 참조를 정리하고 다시 로딩합니다. 단일 전용 Worker 스레드가 추론과 렌더 작업을 순차 처리합니다.

2026-10-20 자원 점검에서는 Worker 진행 단계 딕셔너리가 완료된 작업에도 남아 작업 수에 따라 누적되는 것을 500개 mock 작업에서 재현했습니다. 완료 작업의 단계는 저장소 상태에서 표시되므로 배치 종료 후 메모리 telemetry 항목을 비우도록 했습니다. mock 기준 항목 500개(얕은 크기 약 249.5KB)에서 0개로 줄었으며, 이는 실제 Whisper/native 메모리나 시스템 RSS 개선 측정이 아닙니다. 실제 모델의 cold-load 시간·반복 추론 RAM은 이번 환경에서 측정하지 않았습니다. 자세한 환경·전후 계측 및 회귀 범위는 [NEXTSTEP](NEXTSTEP.md)을 참조하세요.

실제 추론 옵션은 한국어 `language='ko'`, `task='transcribe'`, `beam_size=5`입니다. 실제 체크포인트 경로에서는 faster-whisper 기본 VAD 도구로 음성을 먼저 준비하고, VAD를 중복 적용하지 않도록 내부 transcribe의 VAD는 끈 뒤 저장한 원본 시간 매핑을 복원합니다. 자동 원구간은 추가 단어 정렬을 요청하지 않고 적응형·시간·과거 sentence 모드는 `word_timestamps=True`를 요청합니다.

| 신규 UI 옵션 | 목적·처리 | 한계 |
|---|---|---|
| 자동 (Whisper 기준), 기본값 | 인식 세그먼트를 그대로 사용 | 완전한 문장 경계라고 보장하지 않음 |
| 가독성 최적화 (실험) | 문제가 의심되는 일부 구간만 병합·분할 후보 평가 | 화자 분리·화면 전환 분석 없음, 사람의 시청 개선 검증 전 |
| 5초 | 시간창에 단어/구절을 묶는 목표 길이 | 정확히 5초를 강제하지 않음 |
| 10초 | 더 긴 시간창 목표 | 긴 문장이 생길 수 있음 |

과거 3초·7초·직접 입력·`sentence` 설정은 서버에서 읽지만 신규 UI에서 제시하지 않습니다. 과거 값을 새 적응형으로 재해석하지 않고 기존 결과를 자동 재분할하지 않습니다.

`adaptive_regroup()`은 Kiwi 경계를 보조로 사용하고 문자 출처·전체 순서·시간을 검증한 후보만 채택합니다. 대표 초기 상수는 5/6초, 7초, 최대 48자, CPS 12, 병합 공백 .15초이며 이는 품질 점검 UI의 경고 상수와 다릅니다. 신뢰할 단어 시각이 없으면 임의 비례 시각으로 적응형 내부 분할을 하지 않습니다. 기존 시간 모드는 단어 정보가 부족할 때 추정 경로가 있어 적응형과 동일한 시간 정확성을 보장하지 않습니다.

Netflix 공식 [General Requirements](https://partnerhelp.netflixstudios.com/hc/en-us/articles/215758617-Timed-Text-Style-Guide-General-Requirements), [Subtitle Timing Guidelines](https://partnerhelp.netflixstudios.com/hc/en-us/articles/360051554394-Timed-Text-Style-Guide-Subtitle-Timing-Guidelines), [Korean Guide](https://partnerhelp.netflixstudios.com/hc/en-us/articles/216001127-Korean-Timed-Text-Style-Guide)는 기존 설계 참고자료입니다. 일반 문서의 5/6초·7초·최대 2줄, 타이밍 문서의 20프레임/4/5초 표현, 번역/SDH 읽기 속도는 서로 적용 조건이 다릅니다. 방울자막은 인증·납품 규격 준수를 주장하지 않으며 수치를 맞추기 위해 원문을 삭제하지 않습니다. 당시 조사·임계값·실험 입력/출력·비용·한계의 상세 근거는 [기술 기록](docs/history/README_before_cleanup.md)에 그대로 보존했습니다.

## 6. 검수·구간 편집·저장

### 읽기 전용 품질 분석과 사전 교정

`SubtitleQuality.analyze()`는 텍스트/시간을 O(n)으로 훑고 음성 재추론 없이 검토 후보를 만듭니다. 초기 기준은 공백 10초 이상, 표시 1초 미만/7초 초과, 공백 포함 CPS 18 초과입니다. CPS는 비공백 10자 이상만 검사하고, 전체 동일 문구 반복·시간 역전/겹침도 보수적으로 확인합니다. 긴 무자막 구간은 무음일 수 있어 인식 누락으로 확정하지 않습니다. 저장 revision/구조 변경 시 갱신하고 재생·탭 전환마다 전체 분석하지 않습니다.

주황색 교정은 CSV 등록 표현만 탐지하며 클릭은 초안의 해당 범위만 바꿉니다. Kiwi 맞춤법·띄어쓰기·유사어 추측 기능은 사용하지 않습니다. 저장 후 실제 텍스트 수정 후보는 사용자가 보고 선택한 것만 사전에 등록합니다. `DictionaryLearning.saved_edits()`가 출처/시간이 바뀐 구조 연산을 제외하므로 병합·분할·시간 변경 자체를 오인식 사전으로 학습하지 않습니다.

### 구조 편집

- 병합: 선택 방향의 인접 자막만, 순서대로 문구를 연결하고 외곽 시작/종료 시각을 유지합니다. 화자 정보가 없어 같은 화자라고 확정하지 않으며 긴 공백·긴 표시 시간 등을 미리 경고합니다.
- 분할: 텍스트 위치와 시간 경계를 별도로 입력합니다. 현재 재생 시각을 사용할 수 있지만 글자 비율로 시간을 자동 배분하지 않습니다. 두 텍스트 조각과 시간 범위를 미리 확인합니다.
- 수동 추가/시간 수정: `HH:MM:SS.mmm`와 현재 영상 시각을 사용합니다. 자동 대본을 만들지 않습니다.
- 겹침: 프론트 미리보기와 서버 `normalize_structure()`가 이전/이후 자막과의 중첩을 검사합니다. 번호·각 시각·겹친 범위와 길이를 안내하고 차단합니다. 끝과 다음 시작이 정확히 맞닿는 것은 중첩이 아닙니다.
- Undo와 취소: 구조 변경은 초안의 이력으로 되돌리며 textarea 기본 Ctrl+Z를 전역 가로채지 않습니다. 취소하면 마지막 저장본으로 복귀합니다.

### 데이터 무결성

`recognition_originals`는 원시 Whisper 결과, `segments`는 AI 분할 기준, 구조 수정은 `revisions.content`의 최신 overlay입니다. `source_ids`는 AI 기준 출처를 유지하며 `current_segments()`가 최신 저장본을 선택합니다. TXT/SRT/VTT/SMI와 MP4는 이 공통 데이터에서 파생됩니다. 파일 형식마다 독립 편집본을 만들지 않습니다.

`Store.save()`는 revision 일치·ID·텍스트·순서·시간·출처를 검증한 뒤 SQLite 트랜잭션에서 전체 저장합니다. 충돌은 409이며 실패하면 저장본을 일부 바꾸지 않습니다. 요청 후 추가 입력은 응답으로 덮지 않고 초안에 남기며 중복 저장을 차단합니다. 한글 조합 중 응답 경합의 추가 보완은 **현재 별도 미커밋 작업**으로 남아 있어 물리 Windows IME 확인과 별도 변경 검토가 필요합니다. 원본 비교는 유지하지만 복잡한 구조 편집의 정밀 정렬에는 한계가 있습니다.

## 7. 일시중지·체크포인트·초기화

### 협조적 중지와 이어하기

중지 대상은 선택 Batch의 미완료 영상입니다. `/stop`에서 대기는 `stopped`, 실행 중은 `stop_requested`로 바꾸고 Worker가 안전 지점에서 멈춘 후 `stopped`로 확정합니다. 네이티브 스레드를 강제 종료하지 않아 버튼 클릭 즉시 멈추는 것은 아닙니다. 다른 Batch와 이미 완료된 영상은 보존합니다. SSE는 실제 상태를 전달합니다.

`Checkpoints.prepare()/transcribe()/write()`는 16kHz VAD 준비 오디오, 원본 시간 매핑, 입력 해시·모델/설정 식별, 확정 원시 세그먼트·토큰 문맥·디코더 커서·버전/체크섬을 저장합니다. 단순 `segment.end`나 진행률을 재개 위치로 사용하지 않습니다. 다음 seek가 반환되어 이전 디코더 창이 확정된 시점에 커서와 결과를 SQLite에서 원자 저장합니다. 오디오는 원자 교체와 해시 검사를 사용합니다.

재시작은 입력/모델/설정과 체크포인트를 검증한 뒤 완료된 영상·확정 창을 재사용하고 마지막 미확정 창부터 처리합니다. 확정 구간 전체를 재추론하지 않지만 미확정 일부는 다시 처리할 수 있습니다. 절대 시각은 VAD 매핑으로 복원합니다. 손상/불일치 시 409와 처음부터 실행 확인을 요구하며 임의로 전체 재추론하지 않습니다. 서버 재시작 후 `Store.recover()`가 체크포인트가 있는 실행 작업을 중지 상태로 복구합니다.

모의 디코더의 호출 범위·반복 중지·복구 검사는 통과했지만 실제 한국어 음성 경계의 문맥 손실·누락·중복 여부와 처리 시간/RSS 비교는 미검증입니다. 연속 전체 추론과 100% 같은 결과나 클릭 시각부터 정확히 이어하기를 보장하지 않습니다.

### 작업 초기화

`ResetJobs.plan()/reset()/finish()/recover()`는 실제 일시중지 완료 상태에서만 해당 Batch 초기화를 허용합니다. 삭제 계획과 복구 불가능성을 확인하고 `plan_key`로 상태·파일 변경을 다시 검증합니다. 추론/렌더/저장/ZIP lease/재시작과의 경합을 차단합니다.

대상은 해당 작업의 업로드·체크포인트/부분 결과·생성 자막/MP4/ZIP·수정본·DB 기록입니다. 소유 경로·공유 참조·심볼릭 링크/정션/하드링크를 검사하고 먼저 `reset_trash`로 격리 이동합니다. `reset_intents` journal과 트랜잭션으로 DB 삭제 및 purge를 추적하며 부분 실패는 `reset_failed`로 남겨 재시도/복구합니다. 파일시스템과 SQLite를 하나의 원자 트랜잭션으로 만들 수 있다는 의미는 아닙니다.

다른 작업·모델·공용 CSV·원본 PC 파일·백업·소스는 대상이 아닙니다. 원본 보호 트리거는 승인된 해당 초기화 intent에만 예외를 두며 전역 해제하지 않습니다. UI는 완전 성공 후에만 새 작업으로 돌아갑니다. 두 제어 버튼은 같은 Grid 행의 동일 너비이며 실제 상태에 따라 시작/생성 중/중지 처리 중/재시작/작업 초기화를 표시합니다.

## 8. 출력과 데이터 보존

| 형식 | 실제 출력 |
|---|---|
| TXT | 최신 문구, UTF-8 BOM |
| SRT | 번호·시작/종료·문구, UTF-8 |
| VTT | WEBVTT cue, UTF-8, 영상 CC에도 사용 |
| SMI | SAMI/KRCC·밀리초 SYNC·빈 구간 해제, 기본 UTF-8 / 선택 CP949 |
| MP4 | 최신 저장 revision의 SRT를 FFmpeg로 하드 자막 삽입 |
| ZIP | 선택 Batch의 저장 snapshot 결과 묶음, 자막 또는 MP4 |

SMI CP949 변환 불가 문자는 조용히 버리지 않고 오류를 냅니다. `export_text()`와 `timed_cues()`/`sami_events()`가 다운로드와 미리보기의 공통 변환 경로입니다. 파일명은 `download_filename()`에서 영상명·사용 모델·분할 기준·작업 일시를 조합하고 안전한 문자와 충돌 처리를 적용합니다.

`BatchDownloads`는 plan_key/revision을 확인한 뒤 DB 읽기 snapshot을 고정하여 ZIP을 생성합니다. 이후 편집을 기존 ZIP에 섞지 않습니다. 준비 상태는 메모리이므로 서버 재시작 뒤 다시 요청해야 합니다. 자체 marker가 있는 임시 폴더만 전송 종료/취소/TTL 등에 정리합니다. 정상 작업의 업로드 원본은 자막 생성 완료만으로 자동 삭제하지 않습니다.

개별 및 ZIP MP4 렌더는 `SUBTITLE_BATCH_MAX_MB`와 `SUBTITLE_BATCH_RESERVE_MB` 한도를 감시합니다. 취소·한도 초과·공간 부족 시 해당 렌더의 미완성 `partial.mp4`만 제거하며, 기존 완료 렌더나 업로드 원본은 건드리지 않습니다.

SQLite는 `data/workspace.sqlite3`, 원본은 `uploads/`, 결과와 렌더는 `outputs/`, 체크포인트는 `data/checkpoints/`, 초기화 격리는 `data/reset_trash/`입니다. 단일 앱 소유 lock을 사용합니다. 배포 이관 전 저장 경로 이식·백업·복구를 별도 검증해야 하며 DB/영상/모델/CSV를 Git으로 옮기지 않습니다.

## 9. API와 설정

현재 FastAPI 설정은 `/docs`, `/redoc`, `/openapi.json`을 비활성화합니다. 요청 스키마는 `backend/app/main.py`의 Pydantic 모델과 라우트를 확인합니다. 변경 요청에는 `/api/config`에서 받은 `X-Workspace-Token`이 필요합니다. 이 토큰은 사용자 인증·권한 관리의 대체물이 아닙니다.

| 메서드 | 경로 | 용도 |
|---|---|---|
| GET | `/api/config`, `/api/batches`, `/api/batches/{id}` | 환경·작업 목록·작업 상태 |
| POST | `/api/uploads` | 파일과 relative_paths multipart 등록 |
| POST | `/api/batches/{id}/start`, `/stop`, `/restart` | 모델/분할 시작·협조 중지·체크포인트 재개 |
| GET | `/api/batches/{id}/events` | SSE 진행 및 Worker 상태 |
| GET / POST | `/api/batches/{id}/reset-plan`, `/api/batches/{id}/reset` | 삭제 계획 / confirm와 plan_key 확인 초기화 |
| POST | `/api/videos/{id}/retry` | 실패 영상 재시도 |
| GET / HEAD | `/api/videos/{id}/source` | 원본 영상 및 Range |
| GET / PUT | `/api/videos/{id}/subtitles` | 공통 자막 조회 / revision과 변경 저장 |
| POST | `/api/videos/{id}/review`, `/preview` | CSV 검수 / 형식별 초안 미리보기 |
| POST | `/api/videos/{id}/dictionary-candidates`, `/dictionary-register` | 실제 저장 수정 후보 / 선택 등록 |
| GET | `/api/videos/{id}/download` | format·encoding으로 저장본 다운로드 |
| POST | `/api/videos/{id}/render` | 저장 revision MP4 준비 |
| GET | `/api/renders/{id}`, `/api/renders/{id}/download` | 렌더 상태·MP4 다운로드 |
| GET / POST | `/api/batches/{id}/download-plan`, `/api/batches/{id}/downloads` | ZIP 계획 / 준비 |
| GET / POST | `/api/batch-downloads/{id}`, `/{id}/cancel`, `/{id}/file` | ZIP 상태 / 취소 / 전송 (file은 GET) |

`.env`를 자동 로딩하지 않습니다. 서버 실행 전 환경변수를 설정합니다.

| 변수 | 기본 또는 의미 |
|---|---|
| `SUBTITLE_WORKSPACE_ROOT` | 운영 data/uploads/outputs 기준 루트, 기본 소스 루트 |
| `SUBTITLE_CPU_THREADS` | 4 |
| `SUBTITLE_MAX_FILE_MB`, `SUBTITLE_MAX_FILES` | 개별 2048MiB, 200개 |
| `SUBTITLE_UPLOAD_MAX_MB`, `SUBTITLE_UPLOAD_RESERVE_MB` | 요청 총 8192MiB, 최소 여유 512MiB |
| `SUBTITLE_BATCH_MAX_MB`, `SUBTITLE_BATCH_RESERVE_MB`, `SUBTITLE_BATCH_TTL_SECONDS` | 개별 MP4/ZIP 최대 10240MiB, 최소 여유 512MiB, ZIP 임시 결과 보존 3600초 |
| `SUBTITLE_MODEL_SMALL/MEDIUM/LARGE_V3/TURBO` | 로컬 모델 경로 override |
| `HF_HUB_CACHE`, `HF_HUB_OFFLINE` | 모델 캐시 탐색 / 외부 접속 방지 |
| `SUBTITLE_FFMPEG` | FFmpeg 실행 파일 경로 |
| `SUBTITLE_TERM_DICTIONARY` | CSV 경로 |
| `SUBTITLE_ROOT_PATH` | 기본 빈 문자열, 프록시 하위 경로 예 `/subtitle` |
| `SUBTITLE_ALLOWED_HOSTS` | 기본 localhost·127.0.0.1·[::1]·testserver |

용량 제한은 임시·최종 공간을 모두 고려하지만 모든 동시 외부 디스크 사용과 추론/렌더 팽창을 예약하는 것은 아닙니다. reverse proxy의 요청 크기·임시 공간 제한도 필요합니다.

## 10. 브라우저·업무망·Linux 배포

### Chrome 94 사전 호환성

2026-10-20 실제 브라우저는 Windows Chrome **155.0.8059.85**였습니다. 사전 교정 13항목·선택 등록 7항목, Popover API 제거 및 `dvh` 선언 제외를 주입한 대체 경로 49항목이 통과했습니다. 루트/하위 경로·한글 로컬 글꼴·영상/CC·SVG·TXT 도구 열기/X/ESC/외부 클릭·저장·네 형식·실제 SRT 다운로드와 외부 페이지 요청 0건을 확인했습니다. **기능 결손 주입은 Chrome 94 실행이 아닙니다.** 요구한 1920×1080/1366×768/1280×720/768px 및 실제 브라우저 확대 125%/200%의 Chrome 94 검증은 모두 BLOCKED입니다. 새 CSS/JS 호환성 결함이 확인되지 않아 제품 코드는 추가 변경하지 않았습니다.

방울자막의 실제 업무망 CSS 장애가 확인된 것은 아닙니다. 예방 검사에서 `dvh` 높이 단독 사용, 미지원 `:popover-open`/Popover API 호출을 확인해 `vh` 대체 선언과 기능 검사 기반 고정 오버레이를 추가했습니다. 영상 접힘은 클래스로, 업로드 설명 헤더는 기본 flex-wrap으로 처리합니다. 현재 없는 과거 직접 입력 UI의 `:has()` 안내 선택자는 비핵심 점진적 향상으로 남아 있습니다.

Chrome 94는 Grid/Flexbox/변수/WOFF2/선택적 연결/Array.at을 지원합니다. Nesting/@layer/@container/color-mix는 코드에서 사용하지 않습니다. 지원 기준과 공식 링크, 변경 파일별 근거는 [이전 README의 Chrome 94 절](docs/history/README_before_cleanup.md#17-chrome-94-사전-호환성-점검--2026-10-19)에 보존했습니다. 최신 브라우저의 기능 결손 검사는 구형 엔진 에뮬레이션이 아닙니다. **실제 Chrome 94 실기 미검증**입니다.

`LocalStaticFiles`는 CSS/JS/폰트 MIME을 지정하고 no-cache/ETag 재검증, HTML은 no-store를 사용합니다. root_path·base와 API URL을 일관되게 처리하고 외부 CDN·Google Fonts가 필요하지 않습니다. 정적 리소스 전체를 함께 배포하고 파일명 대소문자·프록시 CSP/캐시/MIME을 확인합니다.

### Rocky Linux·Podman·폐쇄망

대상 Rocky 버전·CPU 아키텍처는 **미확인**입니다. 이 PC에는 사용할 수 있는 WSL 배포판/Podman/Docker가 없었으며 임의 설치하지 않았습니다. Windows에서 Small 모델 로딩 1.827초 및 합성 1초 무음 VAD 처리 0.389초, 외부 Python 연결 시도 0건을 확인했습니다(HF 오프라인 플래그·Python audit hook). 네이티브 연결 전체나 OS 방화벽, 한국어 정확도, 다른 세 모델의 실행을 검증한 결과는 아닙니다.

오프라인 반입에는 소스와 로컬 WOFF2/SVG/이미지, 승인된 CSV, 모델 전체 파일과 manifest, 대상 Python 런타임·전이 의존성을 포함한 wheelhouse, Linux FFmpeg/libass·시스템 라이브러리, 한글 렌더용 폰트와 라이선스가 필요합니다. 준비 PC도 대상과 같은 OS/아키텍처/Python ABI로 맞추고 아래 명령을 수행합니다. Windows wheel/가상환경·FFmpeg exe는 Linux로 이식하지 않습니다. `backend/environment-lock.txt`는 Windows 환경 기록입니다. 이번 감사에서는 다운로드·설치·배포를 수행하지 않았습니다.

```sh
# 승인된 준비 환경에서만 다운로드하고 사내 반입 검사·해시/라이선스 확인
python -m pip download --only-binary=:all: --dest wheelhouse -r backend/requirements.txt
# 대상에 미리 준비된 Python 환경에서만 설치
python -m pip install --no-index --find-links wheelhouse -r backend/requirements.txt
python -m pip check
```

대상에서 `cat /etc/rocky-release`, `uname -m`, Python 버전과 CPU 명령어를 먼저 기록하고 Linux FFmpeg의 `subtitles` 필터·한글 폰트·서비스 계정의 SQLite/임시/출력/CSV 백업 권한을 확인하세요. 기존 Windows DB의 절대 영상 경로는 파일 복사만으로 이식되지 않습니다. `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, 필요한 `SUBTITLE_MODEL_*`/`SUBTITLE_FFMPEG`/`SUBTITLE_TERM_DICTIONARY` 절대경로를 지정하고 단일 worker로 실행합니다. 서버의 외부 DNS/연결 차단 상태에서 로딩·짧은 추론·업로드·편집·다운로드·재시작 복구를 별도 격리 저장소로 확인해야 합니다. 사내 접근은 실제 Host allowlist·proxy prefix·방화벽·인증/권한 경계를 갖춘 뒤 확인하세요.

Chrome 94 고정 정책은 유지하더라도 최신 보안 수준을 가정할 수 없습니다. [Chrome 95 보안 공지](https://chromereleases.googleblog.com/2021/10/stable-channel-update-for-desktop_28.html)는 V8 결함과 악용 사례를 기록합니다. 내부 앱 주소 allowlist, 외부 사이트·미승인 파일 접근 제한, 서비스 접근 통제·TLS·망 분리, 브라우저 sandbox/CSP 유지와 조직의 잔여 위험 승인이 필요합니다. 호환성 검증 중 보안 검사를 해제하지 않았습니다.

**Rocky Linux 실기, Podman 이미지·Containerfile·compose·서비스 설치는 미구현/미검증**입니다. Windows에서 돌아간다는 사실만으로 Linux 배포 완료로 보지 않습니다.

- 대상 OS/Python/CPU 아키텍처와 맞는 wheel 및 전이 의존성, CTranslate2 CPU 호환성을 준비합니다. Windows 환경과 `backend/environment-lock.txt`를 Linux 설치 목록으로 복사하지 않습니다. lock에는 환경 종속 항목이 있습니다.
- 승인된 준비 환경에서 `pip download --only-binary=:all: --dest wheelhouse -r backend/requirements.txt`, 대상에서 `pip install --no-index --find-links wheelhouse -r backend/requirements.txt`와 `pip check`로 확인합니다. 이 작업에서는 다운로드·설치를 실행하지 않았습니다.
- 완성된 로컬 모델·VAD/kiwipiepy 데이터·Linux FFmpeg/libass·한글 폰트·라이선스를 준비합니다. 경로 대소문자, 서비스 계정 권한, 볼륨의 DB/업로드/출력/사전 영속성을 확인합니다.
- Podman 도입 시 단일 앱 프로세스, CPU/RAM·디스크 한도, uid/gid·SELinux 볼륨 권한, 종료 대기 시간, 네트워크 차단, 모델 read-only 마운트 정책을 검증해야 합니다. 아직 검증된 운영 명령은 없습니다.
- 인증/권한·TLS·내부 방화벽·정확한 allowed hosts·SSE buffering/timeouts·업로드 제한을 결정합니다. 회사 반입 절차나 정책을 임의로 가정하지 않습니다.
- 폐쇄망에서 최초 실행할 때 모델/패키지가 없으면 자동 다운로드로 해결되지 않습니다. SSL 문제를 인증서 검증 해제로 우회하지 않습니다.

## 11. 테스트와 제한사항

자동 단위/API 검사는 별도 임시 DB와 합성 데이터에서 수행합니다. 현재 검사는 운영 DB에 데이터를 쓰거나 긴 교육영상을 재추론하지 않습니다.

```cmd
python -B -X utf8 -m unittest discover -s tests -p "test_*.py" -q
python -B -X utf8 -m unittest tests.test_checkpoints tests.test_reset_jobs tests.test_batch_control tests.test_worker_recovery -q
python -B -X utf8 -m tests.static_assets_browser
python -B -X utf8 -m tests.generation_control_browser
```

Chrome 대체 경로 시험은 CMD에서 `set QA_NO_POPOVER=1` 후 static_assets_browser를 실행합니다. PowerShell은 `$env:QA_NO_POPOVER='1'`을 사용하고 일반 검사로 돌아가기 전에 변수를 제거합니다. 브라우저 스크립트는 현재 Windows의 Chrome 경로를 사용하며 Linux 실행은 별도 이식 확인이 필요합니다.

**주의:** 모든 `tests/*.py`가 재생성 가능한 단위 검사인 것은 아닙니다. 일부는 기존 `test_runs/four-formats-20261013-142715/test-only.mp4`, references, 원본 또는 과거 모델을 필요로 합니다. `test_runs`를 일괄 삭제하거나 모든 실험 스크립트를 실행하지 않습니다. 루트 `test_whisper.py`도 수동 실험이며 기본 unittest 탐색에 넣지 않습니다. 누락 조사/실제 모델 검사는 별도 승인·짧은 샘플을 전제로 합니다.

최근 검증 근거(과거 기록과 이번 재현은 구분합니다):

| 시점/환경 | 실제 결과 |
|---|---|
| 체크포인트 개발 당시(과거 기록) | 전체 153개 실행: 146 통과·7 skip으로 기록됨. 사용한 Python 실행 파일 경로는 보존 기록에서 확인 불가하며, 모의 작업/체크포인트/초기화 포함 |
| 브라우저 과거 기록 | Windows Chrome 155에서 일부 browser assertion 통과 기록. Chrome 94 실기 검증이 아니며, Python 실행 파일 경로는 확인 불가 |
| 2026-10-20 테스트 신뢰성 재검증 | 지정 Conda Python `C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe`에서 핵심 85개 테스트 통과; 기존 5.013초 fixture에 대한 실제 small CPU/int8 smoke 1회 성공. 범위·Mock 여부는 [테스트 검증](TEST_VALIDATION.md) |
| 2026-10-20 프론트엔드 성능 검사 | Chrome 155, 합성 자막 300개에서 timeupdate 100회 묶음 p50/p95 9.6/11.2ms → 1.1/1.3ms. 이벤트별 seek 버튼 전체 재설정을 제거; 플레이어 stage 12 회귀 9개 통과. 장시간 메모리와 50,000행 DOM은 미측정 |
| 이번 파일 정리 | 최종 결과는 [파일 감사의 검증 절](docs/FILE_AUDIT.md#검증-결과) 참조. 미실행 검사를 완료로 기록하지 않음 |

과거 README/NEXTSTEP의 “현재 Python 환경에 의존성이 없어 BLOCKED”라는 표현은 당시 사용한 시스템 Python에 한정된 설명입니다. 프로젝트에 준비된 Conda `subtitle-ai` 환경 전체가 의존성 부족이었다는 뜻은 아니며, 이전 실행 기록에 인터프리터 경로가 없으면 환경을 소급 추정하지 않습니다. 과거 집계와 이번 재실행 결과의 차이는 [테스트 신뢰성 감사](TEST_VALIDATION.md)를 기준으로 해석하세요.

알려진 한계는 실제 한국어 체크포인트 경계 품질/메모리 비용, 복잡한 구조 원본 비교, 실제 신고 영상의 원시 ASR 시각, 물리 IME, 구형 Chrome·Linux·오프라인 반입 실기, 대용량·강제 종료/디스크 장애 시험입니다. 시간 공백·장시간 표시·반복은 검토 후보이지 오류 확정이 아닙니다. 2026-10-19 제한 검증에서는 `00:00~00:02`, `00:12~00:14` 합성 구간의 10초 공백이 SRT/VTT에 그대로 유지되고 SMI는 2초에 명시적으로 화면을 비웠으며, 브라우저 행 강조도 실제 `start <= currentTime < end` 구간에서만 활성화됐다. TXT/SRT/VTT/SMI와 ZIP은 최신 저장 revision을 사용했다. 실제 신고 영상의 Whisper 원본 시각이 올바른지는 별도 확인 대상이다.

포트 충돌은 기존 서버와 포트를 먼저 확인하고 중복 기동하지 않습니다. CSS 문제는 Network의 상태/MIME/base/CSP와 콘솔부터 확인합니다. 모델 없음은 model_path/캐시/설정, MP4 실패는 FFmpeg/libass/폰트/공간을 확인합니다. Worker가 DB 상태 기록을 복구하지 못하면 무한 추론 재시도 대신 blocked를 알립니다. 원인을 해결한 후 백업·정상 재기동을 검토합니다.

## 12. 문서와 파일 정리 정책

- 루트에는 현재 안내 README, 다음 작업 NEXTSTEP, 감사 근거 INTEGRITY_AUDIT를 유지합니다.
- 과거 사양·프롬프트·디자인·모델 실험·완료 보고서·구 매뉴얼은 `docs/history/`로 이동했습니다. 기술 선택 이유와 테스트 당시 근거는 삭제하지 않았습니다. 구문서를 현재 운영 명령으로 실행하지 않습니다.
- 이전 README/NEXTSTEP 전체 내용도 보존했습니다. 정리 전부터 있던 두 문서의 미커밋 차이는 이력 사본의 **미커밋 변경**으로 남겨 무관한 작업을 이번 커밋에 섞지 않습니다.
- 소스·테스트·배포 준비 도구·로컬 글꼴 라이선스·실험 호환 코드·JSON 보존본은 유지합니다. 사용 여부를 확정하기 어려운 이미지와 개인 자료도 보존합니다.
- 안전성이 확인된 이번 작업의 중간 문서 조각만 삭제합니다. `test_runs` 전체·운영 파일·백업·모델은 정리 대상이 아닙니다. 필요 공간을 확보하려면 별도 보존 정책과 승인부터 정합니다.

## 13. 보안·데이터 무결성 보완 (2026-10-19)

개발 목적은 저장 여부의 오표시와 잘못된 생성 결과 저장을 막고, 오류 복구가 추가 오류로 중단되지 않도록 하는 것이다. [보안·무결성 기술 기록](docs/SECURITY_INTEGRITY.md)에 결함별 발생 조건·원인·심각도·파일/함수·최소 해결 방법·시험과 한계를 정리했다.

- `Store.save()`는 별도 커밋 후 재조회 대신 같은 트랜잭션의 `_result()`로 응답을 만든다. 응답 구성 실패도 롤백하며 revision 경쟁 검사는 유지한다. 네트워크에서 성공 응답이 유실되는 경우까지 없애는 기능은 아니다.
- `Store.complete()`는 원시·최종 자막의 텍스트와 시간 범위를 검증한다. 잘못된 시간을 임의 조정하지 않고 저장을 거부하며 기존 원본·수정본은 건드리지 않는다.
- 실패 작업의 체크포인트가 손상됐다면 재시도를 409로 차단하고, 사용자 확인 후에만 해당 영상의 체크포인트를 제거하고 처음부터 다시 처리한다. 완료 영상과 원본 영상은 유지한다.
- ZIP 생성의 최초 오류와 파일 정리 오류를 분리해 스레드가 계속 후속 요청을 처리하도록 했다. 정리 실패는 상태의 `cleanup_error`로 알리고 파일을 보존한다.
- DB 등록 영상 경로의 symlink/junction/hardlink를 영상 응답·체크포인트·렌더 진입에서 거부한다. 업로드는 확장자별 demuxer·실제 컨테이너 계열과 file 프로토콜 제한을 함께 적용하며 Content-Type만 신뢰하지 않는다. 악성 미디어 전체를 격리하는 샌드박스는 아니다.
- Origin 파싱 오류·출처 불일치는 403으로 처리한다. 기본 loopback/허용 Host·작업 토큰·CSP는 유지하지만 사용자 인증과 작업별 접근 제어는 여전히 없다. **사내망 다중 사용자 공개 전 별도 인증 설계가 필요하다.**

SQLite 온라인 백업과 복원 시험은 다음처럼 **존재하지 않는 새 목적지**에만 수행한다. 영상·출력·체크포인트 오디오는 별도 보존해야 한다.

```powershell
python -B -X utf8 scripts/backup_workspace.py data/workspace.sqlite3 backups/manual-YYYYMMDD-HHMMSS.sqlite3
python -B -X utf8 scripts/backup_workspace.py backups/manual-YYYYMMDD-HHMMSS.sqlite3 test_runs/restore-YYYYMMDD-HHMMSS.sqlite3
```

과거 보안·무결성 기록은 전체 단위 검사 **167개 실행: 160 통과·7 skip**, 이후 관련 **50개 통과** 및 Chrome 검사 결과를 기록한다. 당시 Python 실행 파일 경로가 남지 않아 이 기록의 환경은 **확인 불가**이며 현재 지정 Conda 환경에서 재현한 수치가 아니다. 초기 전체 검사 실패 1개를 합성 fixture 수정 후 재검증했다는 내용도 과거 근거다. 운영 DB 백업/복원 및 확장 검사 역시 당시 기록에 한정하며, 상세 판정은 [TEST_VALIDATION.md](TEST_VALIDATION.md)를 참조한다.

운영 DB 쓰기·마이그레이션·기존 파일 삭제·장시간 재추론은 하지 않았다. OSV 온라인 취약점 일괄 조회는 연결 실패로 **검증 불가**이며 의존성을 임의 업그레이드하지 않았다. 실제 Chrome 94·Rocky Linux·Podman, 전원 장애, 8GB 장시간 처리와 동일 OS 계정의 파일 교체 경쟁은 추가 검증 대상이다.

## 14. 자막 파이프라인 3단계 후속 검증 (2026-10-20)

과거 단계 기록은 업로드부터 순차 Worker, SQLite 원본·AI 분할/revision, 검수와 TXT/SRT/VTT/SMI·ZIP·MP4까지의 합성 데이터·격리 저장소 검사를 보고한다. 운영 DB·사용자 데이터·모델 파일을 수정하지 않았다는 당시 기록은 보존한다. 다만 당시 Python executable 경로는 남지 않아 실행 환경은 확인 불가이며 이번 재검증과 별도다. 자동/적응형/고정 시간/sentence 모드와 CPU/int8 모델 재사용 설명은 현재 코드 기준이다.

두 결함을 실제로 재현해 최소 수정했다.

- `frontend/app.js:connectEvents()`가 선택 작업의 `state`만 비교해 다른 브라우저가 `completed` 작업을 다시 저장한 revision 변경을 놓쳤다. 읽기 모드에서는 상태 또는 revision이 달라지면 결과와 VTT CC를 다시 읽는다. 편집 모드에서는 서버 결과로 textarea를 교체하지 않고 로컬 초안을 유지하며 외부 저장 사실을 한 번 알린다. 저장 시 기존 revision 충돌 검사가 최종 보호선으로 남는다.
- `backend/app/store.py:Store.create_render()`가 `completed` DB 행만 보고 MP4 캐시를 재사용해 파일이 삭제되었거나 0바이트인 경우 재생성할 수 없었다. 이제 완료 경로가 실제 일반 파일이고 크기가 0보다 큰 경우만 재사용한다. 유효하지 않은 완료 행은 같은 SQLite 트랜잭션에서 `failed`로 표시하고 새 렌더 작업과 해당 revision의 SRT snapshot을 만든다. 정상 완료 파일과 현재 실행 중 렌더의 중복 방지는 유지한다.

Windows `subtitle-ai` 환경의 격리 검사에서 관련 파이프라인 단위/API 검사 112개가 통과했다. 여기에는 다중 큐·자연 정렬, 모델/분할 옵션, 체크포인트 중지·복구, 원본 불변, revision 경쟁, 구조 편집, 네 출력 형식과 한국어·특수문자·이모지·여러 줄, ZIP snapshot, 실제 2초 MP4 렌더·디코딩·자막 픽셀 확인이 포함된다. 최신 Chrome 격리 검사 stage 12도 외부 revision 자동 갱신, CC 교체, 편집 초안 보존, 10초 무음 구간에서 활성 자막 없음과 콘솔 런타임 오류 없음을 통과했다.

로컬 `models/small`을 `device='cpu'`, `compute_type='int8'`, `local_files_only=True`로 직접 로딩해 5초 시험 클립 추론이 7.843초에 완료되는 것도 확인했다. 이 제한 표본에서 Whisper 원시 구간 종료가 6.98초로 입력 보고 길이 5.013초를 넘었다. 애플리케이션의 `Store.complete()`는 이런 비정상 시각을 임의 보정하거나 저장하지 않고 거부하도록 기존 검사가 유지된다. 이 단일 표본은 인식 품질·성능 대표값이 아니며, 네 모델 전체 실제 추론, 실제 신고 영상의 원시 시각, 장시간 8GB 환경, 실제 Chrome 94와 Rocky Linux는 여전히 미검증이다.

### 2026-10-20 Windows 호환성 확인 범위

Windows 11 / Python 3.12.15 AMD64에서 FFmpeg 플랫폼·정적 자산·업로드·4개 자막 형식 테스트 28개, `pip check`, 번들 FFmpeg의 libass 필터, 격리된 한글/공백/특수문자 SQLite 경로 쓰기를 확인했습니다. Rocky Linux 9/10, Linux 권한·잠금·코덱/글꼴, 오프라인 실제 모델 로딩, ARM64/x86_64 간 호환 및 Podman은 실행하지 않았으며 PASS가 아닙니다. 오프라인 Chrome 브라우저 실행은 GPU 프로세스 종료로 검사 불가였습니다. 상세한 미검증 목록과 Rocky 재현 명령은 [NEXTSTEP.md](NEXTSTEP.md)를 확인하세요.

### 2026-10-20 자막 출력 정합성

저장 revision 기준 TXT/SRT/VTT/SMI·ZIP과 짧은 합성 MP4 snapshot/캐시 재생성, 10초 무자막 공백을 검증했습니다(기존 테스트 6개 및 한글·영문·특수문자 serializer probe 통과). 실제 Whisper 시각 정확도는 범위 밖입니다. 상세 결과는 [NEXTSTEP.md](NEXTSTEP.md)를 확인하세요.

### 2026-10-20 브라우저 E2E

Chrome 155의 격리 E2E에서 주요 재생·편집·IME·작업 제어·다운로드 흐름을 재검증했습니다. 360px에서 자막 목록 높이가 부족한 문제를 최소 높이 120px로 보정했습니다. 일부 과거 브라우저 스크립트는 현재 UI에 없는 custom interval/quality/split 컨트롤을 기대해 중단되며 PASS로 집계하지 않았습니다. Chrome 94 실기와 물리 IME는 미검증입니다. 상세 결과는 [NEXTSTEP.md](NEXTSTEP.md)를 확인하세요.

### 2026-10-20 백엔드·SQLite 회귀

지정 Conda Python에서 기존 핵심 백엔드 85개와 SQLite 무결성/레거시 호환성 추가 24개 테스트가 통과했습니다. 합성·격리 DB 기준이며 운영 DB 마이그레이션과 실제 Whisper 추론 검증을 의미하지 않습니다. 모듈별 결과와 한계는 [NEXTSTEP.md](NEXTSTEP.md)를 확인하세요.

### 2026-10-20 보안·운영 안정성 회귀

지정 Conda 환경에서 기존 보안·업로드·렌더 한도·정적 리소스 테스트 32개와 CSV 원자 갱신 테스트 6개가 격리 fixture에서 통과했습니다. **당시** 기본 CSV 누락으로 검수/후보 503이 재현됐습니다. 6-5 작업에서는 삭제 전 Git 원본 5개 항목을 복구하고 기본 CSV를 읽는 격리 API 두 경로의 200을 확인했습니다. 사전 관련 20개, 정적/FFmpeg 플랫폼 9개와 위 Chrome 155 검사를 새로 통과했습니다. 운영 접근 범위, OSV 조회, Rocky Linux/Podman, Chrome 94, 실제 디스크 고갈 및 동일 계정 파일 교체는 여전히 미검증입니다. 상세 근거와 범위는 [최종 감사](docs/audit/RELEASE_6_5_20261020.md)를 확인하세요.
