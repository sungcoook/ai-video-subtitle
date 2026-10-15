# AI 자막 워크스페이스

교육 동영상의 한국어 자막을 생성하고, 영상과 함께 검수·수정한 뒤 교육포털에 사용할 파일로 내보내는 로컬 웹 애플리케이션입니다. Python FastAPI, 순수 HTML/CSS/JavaScript, faster-whisper, SQLite를 사용합니다.

> **기준일: 2026-10-15.** 현재 작업 트리의 실제 구현을 기준으로 작성했습니다. 한국어 검수는 **CSV 사용자 사전에 등록된 오인식 표현의 탐지와 사용자 선택 교정**입니다. Kiwi 자동 맞춤법·띄어쓰기 검수, ET5 등 별도 교정 모델, 외부 AI API는 사용하지 않습니다. Rocky Linux 운영 배포는 아직 검증되지 않았습니다.

## 목차

1. [프로젝트 개요와 주요 기능](#1-프로젝트-개요와-주요-기능)
2. [기술 스택과 의존성](#2-기술-스택과-의존성)
3. [시스템 아키텍처](#3-시스템-아키텍처)
4. [디렉터리와 코드 역할](#4-디렉터리와-코드-역할)
5. [전체 처리 흐름](#5-전체-처리-흐름)
6. [개발 환경 구축](#6-개발-환경-구축)
7. [서버 실행·접속·종료](#7-서버-실행접속종료)
8. [Whisper 모델 관리](#8-whisper-모델-관리)
9. [사용자 사전과 선택적 교정](#9-사용자-사전과-선택적-교정)
10. [공통 자막 데이터와 파일 변환](#10-공통-자막-데이터와-파일-변환)
11. [저장소·복구·정리](#11-저장소복구정리)
12. [설정과 환경변수](#12-설정과-환경변수)
13. [주요 API](#13-주요-api)
14. [Rocky Linux·업무망 오프라인 배포](#14-rocky-linux업무망-오프라인-배포)
15. [테스트와 문제 해결](#15-테스트와-문제-해결)
16. [개발 상태와 다음 검증 과제](#16-개발-상태와-다음-검증-과제)

## 1. 프로젝트 개요와 주요 기능

### 목적과 사용 시나리오

주 사용자는 한국수자원공사 교육영상의 자막을 제작·검수하는 업무 담당자입니다. 여러 영상을 등록해 순서대로 음성인식한 다음, 문구를 수정하고 필요한 결과물을 내려받습니다.

- 교육포털에서 CC로 켜고 끄는 자막이 필요하면 **원본 MP4와 VTT 등 포털이 지원하는 자막 파일**을 따로 연결합니다.
- 자막이 항상 보이는 영상이 필요하면 **자막을 입힌 MP4**를 생성합니다.
- 여러 영상의 같은 형식 결과가 필요하면 현재 작업의 완료 결과를 ZIP으로 받습니다.

교육포털 연동 API나 자동 업로드 기능은 없습니다. 파일을 연결하는 실제 절차와 지원 형식은 사용하는 교육포털에서 확인해야 합니다.

### 현재 구현된 기능

| 기능 | 실제 동작 |
|---|---|
| 영상 등록 | 파일 선택·폴더 선택·드래그 앤 드롭. MP4/MOV/MKV/AVI/WEBM을 검증하고 서버에 복사 |
| 다중 처리 | 파일명 자연 오름차순 정렬. 등록만으로 추론하지 않고 시작 버튼으로 실행 |
| STT | Small/Medium/Large/Turbo 중 선택. 로컬 CTranslate2 모델로 한국어 전사 |
| 자막 구간 | 자동 또는 1~60초 목표 구간. 단어 경계를 유지하는 후처리 |
| 진행 상태 | 모델 로딩·음성 분석·인식·저장 단계 및 서버가 확인한 진행률 |
| 영상 검수 | 원본 영상 재생, 현재 자막 강조, 시간 버튼으로 이동·재생, VTT 기반 CC ON/OFF |
| 공통 편집 | TXT/SRT/VTT/SMI 탭에서 같은 세그먼트 문구 수정. 저장·취소·미저장 경고 |
| 원본 비교 | 재구성된 AI 원본과 마지막 저장본을 전체 세그먼트 기준으로 비교. Whisper 인식 원본도 별도 조회 |
| 사전 검수 | CSV에 등록된 잘못된 표현만 주황색 강조. 제안 클릭으로 초안의 해당 부분만 교정 |
| 사전 등록 | 자막 저장 후 짧고 명확한 수정 후보를 확인하고, 선택한 항목만 CSV에 추가 |
| 개별 내보내기 | 마지막 저장본에서 TXT/SRT/VTT/SMI 생성. SMI는 UTF-8 또는 CP949 |
| MP4 | FFmpeg로 저장된 자막을 영상 픽셀에 입혀 H.264/AAC MP4 생성 |
| 일괄 ZIP | 현재 작업의 완료 결과를 형식 하나로 묶음. MP4는 기존 렌더 재사용 또는 필요한 것만 순차 생성 |
| 이력 보존 | SQLite에 작업·자막·수정 이력·렌더 상태 저장. 업로드 파일과 렌더 결과는 디스크 보존 |

### 오프라인 운영 조건

소스만 복사해서는 실행할 수 없습니다. 대상 OS·Python·CPU에 맞는 패키지, 로컬 STT 모델, MP4 생성용 FFmpeg와 한글 글꼴을 미리 준비해야 합니다. 준비된 환경에서는 외부 AI API, 폰트 CDN, 런타임 모델 다운로드 없이 동작합니다.

웹서버는 누락된 모델을 자동 다운로드하지 않습니다. CSV 검수는 Python 표준 라이브러리만 사용합니다.

## 2. 기술 스택과 의존성

### 운영에 필요한 구성

버전은 직접 의존성 파일과 현재 Conda 환경의 배포 메타데이터를 대조했습니다. 다음 값은 **현재 Windows 개발 환경에서 확인한 버전**이며 모든 OS에서 동일하게 검증됐다는 뜻은 아닙니다.

| 구분 | 구성 | 확인 버전·근거 |
|---|---|---|
| 실행 환경 | Windows AMD64 / Miniforge / Python | Python 3.12.15, 환경명 `subtitle-ai` |
| 웹 API | FastAPI | 0.143.0, `backend/requirements.txt` |
| ASGI 서버 | Uvicorn | 0.54.0, 동일 파일 |
| 업로드 파싱 | python-multipart | 0.0.32, 동일 파일 |
| STT | faster-whisper | 1.2.1, 동일 파일 |
| 오디오·컨테이너 처리 | PyAV (`av`) | 18.1.0, 동일 파일 |
| STT 실행 엔진 | CTranslate2 | 설치 버전 4.8.2, faster-whisper의 전이 의존성 |
| VAD 등 | ONNX Runtime | 설치 버전 1.31.0, 전이 의존성 |
| 모델 리소스·토크나이저 | huggingface-hub / tokenizers | 설치 버전 0.36.2 / 0.22.2, 전이 의존성 |
| 배열 처리 | NumPy | 설치 버전 2.5.4, 전이 의존성·일부 테스트 사용 |
| 데이터베이스 | SQLite / `sqlite3` | Python 표준 라이브러리 |
| 사전·ZIP·작업 큐 | `csv`, `re`, `zipfile`, `queue`, `threading` 등 | Python 표준 라이브러리 |
| 프론트엔드 | HTML/CSS/JavaScript | 프레임워크·Node.js 빌드 과정 없음 |
| UI 글꼴 | Pretendard Variable | 프로젝트 내부 WOFF2, 라이선스 동봉 |
| MP4 렌더링 | FFmpeg | 현재 Windows 실행 파일 9.0.2 essentials, libass/subtitles 및 libx264 사용 |
| API 테스트 | httpx / unittest / TestClient | httpx 0.28.1, `backend/requirements-test.txt` |

직접 운영 의존성은 `backend/requirements.txt`의 다섯 패키지입니다. 전이 의존성까지 함께 설치되어야 하며, 해당 파일이 모든 전이 버전을 고정하는 잠금 파일은 아닙니다.

### 운영 필수 의존성과 실험 환경의 구분

현재 환경에는 PyTorch 2.14.1, Transformers 4.57.6, kiwipiepy 0.24.0도 설치되어 있습니다. **현재 웹 애플리케이션은 이 세 패키지를 직접 사용하지 않으며 운영 requirements에도 포함하지 않습니다.** 기존 설치를 삭제해야 한다는 뜻은 아닙니다.

- 서비스는 이미 변환된 CTranslate2 모델을 사용합니다. 서비스 안에서 PyTorch 모델을 학습하거나 변환하지 않습니다.
- Kiwi 검수 코드는 제거됐으며, 이름이 남은 `korean_review.py`도 CSV 사전만 검색합니다.
- ET5나 별도 문법 교정 AI의 서비스 통합은 구현되어 있지 않습니다.
- `backend/environment-lock.txt`는 과거 Windows 환경 기록입니다. Windows의 `file:///` 로컬 빌드 경로와 개발 도구가 포함되어 있어 다른 PC·Linux의 설치 파일로 그대로 사용하면 안 됩니다.

## 3. 시스템 아키텍처

```mermaid
flowchart TD
    U["사용자 브라우저"] --> F["HTML/CSS/JavaScript"]
    F -->|"HTTP API / 업로드"| A["FastAPI create_app"]
    A --> S["Store / SQLite"]
    A -->|"배치·렌더 요청"| Q["Worker FIFO 큐"]
    Q --> W["단일 작업 스레드"]
    W -->|"영상 경로 전달"| P["faster-whisper / PyAV / VAD"]
    P --> C["CTranslate2 CPU int8"]
    C --> G["인식 결과 / regroup 후처리"]
    G --> S
    W -->|"별도 렌더 작업"| R["외부 FFmpeg / 자막 삽입"]
    R --> O["디스크 MP4"]
    A --> D["CSV 사전 검색 / 선택 등록"]
    D --> CSV["incorrect,correct CSV"]
    A --> B["BatchDownloads 별도 스레드"]
    B -->|"MP4가 필요할 때만"| Q
    B --> Z["디스크 ZIP"]
    S --> E["공통 saved_text / export_text"]
    E -->|"파일 미리보기·다운로드"| F
    A -->|"SSE / 약 1초 간격"| F
    A -->|"원본 영상 / Range 응답"| U
    O --> A
    Z --> A
```

### 동시성과 순차 처리

- FastAPI는 요청을 처리하고, 실제 추론·외부 FFmpeg 렌더는 `Worker`의 **한 스레드·한 FIFO 큐**에서 실행합니다. 동시에 여러 Whisper 모델로 추론하지 않습니다.
- 배치 하나의 추론은 큐 항목 하나이며, `Worker.batch()`가 그 안의 영상을 끝까지 순서대로 처리합니다. 대기 중인 렌더는 현재 배치 처리가 끝난 뒤 실행됩니다.
- `Store.start()`는 다른 배치가 `running`이면 새 배치 시작을 거절합니다.
- ZIP 준비는 `BatchDownloads`의 별도 스레드입니다. 자막 ZIP 준비는 추론과 겹칠 수 있지만, MP4를 새로 만들어야 하면 기존 Worker 큐를 기다립니다.
- ZIP 준비 작업은 서버 전체에서 한 번에 하나만 허용합니다.
- 사전 검색과 등록은 별도 가벼운 요청이며 서로 공유하는 lock으로 직렬화합니다. 추론 Worker와는 분리됩니다.
- 진행 상태는 SSE로 전달합니다. 브라우저의 연결 응답이 유지된다는 사실만으로 추론 스레드가 진전 중임을 보장하지는 않습니다.

## 4. 디렉터리와 코드 역할

아래는 핵심 소스와 운영 데이터 위치입니다. 대용량 모델 내부와 실행별 시험 산출물은 생략했습니다.

```text
subtitle-ai-project/
├─ backend/
│  ├─ app/
│  │  ├─ main.py                 # 앱 생성·수명주기·HTTP API·보호 정책
│  │  ├─ config.py               # 환경변수·로컬 모델/FFmpeg 경로 해석
│  │  ├─ worker.py               # 순차 추론·진행 단계·FFmpeg 렌더
│  │  ├─ store.py                # SQLite·revision·원본 보존·자막 형식 변환
│  │  ├─ segmentation.py         # 단어 경계를 보존한 시간 구간 재구성
│  │  ├─ korean_review.py        # CSV 사전 검색 결과·UTF-16 위치·캐시
│  │  ├─ term_dictionary.py      # CSV 읽기·검증·hot reload·안전한 추가
│  │  ├─ dictionary_learning.py  # 저장 전후 수정 후보 추출·등록 검증
│  │  └─ batch_download.py       # 저장본 고정·MP4 재사용·ZIP·정리
│  ├─ dictionaries/
│  │  ├─ korean_terms.csv        # 현재 운영 사전
│  │  ├─ korean_terms.json       # 이전 형식 보관 자료
│  │  └─ backups/               # 사이트에서 사전에 추가하기 전 원본 백업
│  ├─ requirements.txt          # 직접 운영 의존성
│  ├─ requirements-test.txt     # 운영 의존성 + httpx
│  └─ environment-lock.txt      # 과거 개발 환경 기록
├─ frontend/
│  ├─ index.html                # 화면 구조와 로컬 리소스 연결
│  ├─ app.js                    # 작업·초안·저장·탭·개별 다운로드·비교
│  ├─ video-review.js           # 원본 플레이어·VTT CC·구간 이동/강조
│  ├─ progress-status.js        # 확인된 진행률 표시·단계/연결 상태
│  ├─ korean-review.js          # 편집 중 강조·클릭 교정·IME/위치 방어
│  ├─ dictionary-learning.js    # 저장 후 선택적 사전 등록 UI
│  ├─ batch-download.js         # 대상 확인·ZIP 상태·취소·다운로드
│  ├─ tokens.css / typography.css
│  ├─ style.css / portal.css / 기타 영역별 CSS
│  ├─ fonts/pretendard/          # WOFF2 및 LICENSE.txt
│  └─ images/                   # 방울이 헤더 이미지
├─ scripts/
│  ├─ prepare_resources.py      # 명시적으로 실행하는 외부 리소스 준비 도구
│  └─ cdp.py                    # 테스트용 Chrome DevTools 통신
├─ tests/                      # 단위·API·Chrome·명시적 실제 추론 검증
├─ data/                       # workspace.sqlite3 및 instance.lock
├─ uploads/                    # 서버가 복사한 원본 영상
├─ outputs/                    # 모델 이력·MP4·일시적 ZIP
├─ models/                     # 선택적 프로젝트 로컬 STT 모델
├─ tools/ffmpeg/                # 현재 Windows용 FFmpeg·출처/라이선스
├─ result/                     # 기존 독립 Whisper 실험 결과
├─ test_runs/                  # 격리된 시험 데이터·보고서
├─ backups/                    # 기존 소스·자료 백업
├─ references/                 # 디자인·회사 참고자료
├─ test_whisper.py / test_whisper.ipynb
├─ SPEC.md
├─ DEVELOPMENT_STATUS.md / NEXT_STEPS.md
├─ DEPLOYMENT.md / KOREAN_REVIEW.md / 기타 변경 보고서
└─ README.md
```

웹 앱의 저장 기준은 `data/`, `uploads/`, `outputs/`입니다. `test_whisper.py`는 별도 콘솔 실험 코드이며 웹서버 진입점이 아닙니다. 이 파일은 개발 PC 경로와 `result/` 출력 이름이 고정되어 있으므로 웹 실행 안내 대신 사용하지 않습니다.

CSS는 공통 토큰과 영역별 파일을 함께 적용합니다. Pretendard와 헤더 이미지는 같은 서버의 `/assets`에서 제공하며 외부 CDN을 사용하지 않습니다. 웹 UI 글꼴과 FFmpeg 영상 자막 글꼴은 서로 다른 설정입니다.

## 5. 전체 처리 흐름

### 5.1 등록과 작업 생성

1. `app.js:init()`가 `GET /api/config`로 모델 준비 여부·제한·요청 토큰을 받고 작업 이력을 불러옵니다.
2. `uploadFiles()`가 파일과 상대 경로 목록을 multipart로 `POST /api/uploads`에 보냅니다. 폴더 선택은 브라우저의 상대 경로 정보를 사용합니다.
3. 서버는 `safe_relative()`로 경로를 검사하고 확장자·용량을 검증합니다. 파일을 `uploads/<UUID>.<확장자>`에 1MiB 단위로 기록하며 SHA-256을 계산합니다.
4. `probe()`가 PyAV로 영상 스트림과 길이를 확인합니다. 모든 파일이 반드시 Chrome에서 재생 가능하거나 음성 스트림이 있다는 보장은 아닙니다.
5. `Store.register()`가 batch와 job을 만들거나 시작 전 batch에 추가합니다. `_sort()`가 숫자를 고려한 파일명 자연 정렬을 적용합니다. 같은 이름·같은 내용의 파일도 별도 UUID 항목으로 등록됩니다.
6. 지원하지 않는 파일은 제외 사유를 반환합니다. 등록 실패로 생긴 해당 요청의 불완전 업로드만 정리합니다.

### 5.2 모델 선택과 순차 추론

1. 사용자가 모델·자막 목표 시간을 선택하고 시작합니다.
2. `POST /api/batches/{batch_id}/start`가 모델 파일과 시작 조건을 검사합니다. `Store.start()`가 선택을 고정하고 job을 `queued`로 바꿉니다.
3. 정확한 모델 저장소·알 수 있는 revision·실행 식별 정보를 `outputs/model_metadata/<ID>.json`에 남깁니다. DB의 model 값에도 저장소 식별자를 기록합니다.
4. `Worker.submit_batch()` → `Worker.batch()` → `load_model()` 순으로 호출됩니다.
5. `load_model()`은 선택한 로컬 경로를 CPU/int8·오프라인 모드로 로딩합니다. 같은 모델 식별자·경로·가중치 파일 크기/수정 시간이 유지되면 메모리의 모델을 재사용합니다. 모델 변경 시 이전 참조를 해제합니다.
6. `model.transcribe(job['path'], ...)`에 영상 경로를 직접 전달합니다. 설치된 faster-whisper의 오디오 디코더는 PyAV로 읽고 기본 16kHz 모노 오디오로 재표본화합니다. 웹 코드가 별도의 WAV를 먼저 만드는 구조가 아닙니다.
7. 한국어 전사, beam size 5, VAD를 사용합니다. 목표 구간을 설정한 작업만 단어 타임스탬프를 추가 요청합니다.
8. 반환 generator를 끝까지 순회합니다. 유효 문구·시작/종료·가능한 단어 시간을 메모리에 모으고 진행률을 갱신합니다.

### 5.3 진행률과 결과 저장

- 진행률은 반환된 세그먼트의 종료 시각을 영상 길이로 나눈 값이며 저장 완료 전 최대 99%입니다. 전체 batch 진행률은 job 진행률의 평균입니다.
- `Worker.set_phase()`의 단계와 갱신 시각은 메모리 정보입니다. `GET .../events`가 약 1초마다 SSE로 작업 snapshot을 전달합니다.
- 브라우저는 새로 확인된 값까지 1%씩 표시를 보간합니다. 인식 결과가 없는 동안 가상의 진척을 만들거나 남은 시간을 정확히 예측하지 않습니다.
- `Store.complete()`가 인식 원본을 보존하고 `regroup()` 결과를 공통 세그먼트로 저장합니다. 정상 저장 후 100%·완료가 됩니다.
- 한 영상이 실패해도 해당 상태·사유를 남기고 이후 영상을 계속 처리합니다. 실패 영상은 별도 재시도할 수 있습니다.

### 5.4 편집부터 다운로드까지

1. 완료 영상을 선택하면 `loadResult()`가 공통 세그먼트를 받아 브라우저의 `state.draft` Map을 만듭니다.
2. `수정`은 textarea 편집을 열고 CSV 사전 검색을 요청합니다. 제안 클릭도 `state.draft`의 해당 텍스트만 변경합니다.
3. 파일 미리보기와 플레이어 CC는 `POST .../preview`에 draft 변경을 전달해 갱신합니다. DB에는 쓰지 않습니다.
4. `변경 저장`은 `PUT .../subtitles`로 현재 revision과 변경 문구를 보냅니다. `Store.save()`가 검증·트랜잭션 저장·새 revision snapshot을 수행합니다.
5. 저장 후 명확한 수정이 있으면 선택적 사전 등록 목록을 비동기로 표시합니다. 사전 등록 실패가 완료된 자막 저장을 취소하지 않습니다.
6. TXT/SRT/VTT/SMI 다운로드는 `export_text()`가 **마지막 저장본**을 변환합니다.
7. MP4는 저장 revision에 대응하는 렌더 작업을 요청합니다. ZIP은 확인한 각 영상의 저장 revision을 고정해 준비합니다.

## 6. 개발 환경 구축

### 6.1 기본 조건

현재 검증 환경은 Windows AMD64, Python 3.12.15, Miniforge의 `subtitle-ai` 환경입니다. VS Code는 편집 도구이며 서버 실행에 필수는 아닙니다. Node.js/npm이나 프론트엔드 빌드 명령은 필요하지 않습니다.

명령은 프로젝트 루트에서 실행합니다. 아래 새 환경 생성·설치는 **인터넷과 패키지 설치를 사용할 수 있는 준비 환경의 절차**이며, 이미 준비된 개발 PC에서 매번 반복할 필요는 없습니다.

```cmd
conda create -n subtitle-ai python=3.12
conda activate subtitle-ai
python -m pip install -r backend\requirements.txt
python -m pip check
```

테스트를 실행할 환경에는 다음 파일을 사용합니다.

```cmd
python -m pip install -r backend\requirements-test.txt
```

`requirements-test.txt`는 운영 requirements를 포함합니다. 새 환경의 모든 전이 버전이 기존 PC와 같다고 가정하지 말고 설치 후 버전·기능을 확인해야 합니다. Python 3.12 다른 패치 버전도 실제 실행 검증이 필요합니다.

### 6.2 기존 Conda 환경 확인

```cmd
conda activate subtitle-ai
python -c "import sys; print(sys.executable)"
python -m pip check
```

현재 개발 PC의 Python은 `C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe`입니다. 이 실행 파일을 직접 지정하면 환경 활성화 없이도 해당 Python으로 서버를 실행할 수 있습니다.

소스만 준비된 상태에서는 모델·FFmpeg가 별도 필요합니다. 모델 없이 서버 화면은 열 수 있지만 해당 모델 선택·추론 시작은 제한됩니다. FFmpeg 없이도 기본 STT·자막 편집·파일 내보내기는 가능하며 MP4 기능은 제한됩니다.

## 7. 서버 실행·접속·종료

### 7.1 Windows CMD

일반적인 Conda 활성화 방식입니다. 프로젝트를 복사한 위치가 다르면 첫 경로를 바꿉니다.

```cmd
cd /d "%USERPROFILE%\subtitle-ai-project"
conda activate subtitle-ai
set HF_HUB_OFFLINE=1
set TRANSFORMERS_OFFLINE=1
python -B -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

CMD에서 conda 명령을 찾지 못하지만 현재 Miniforge 경로가 맞는 경우:

```cmd
cd /d "%USERPROFILE%\subtitle-ai-project"
call "C:\ProgramData\miniforge3\condabin\conda.bat" activate "C:\ProgramData\miniforge3\envs\subtitle-ai"
set HF_HUB_OFFLINE=1
set TRANSFORMERS_OFFLINE=1
python -B -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

### 7.2 Windows PowerShell

Conda가 PowerShell에 구성되어 있다면 같은 `conda activate subtitle-ai` 방식을 사용할 수 있습니다. 현재 환경의 실행 파일을 직접 지정하는 방법은 다음과 같습니다.

```powershell
Set-Location "$env:USERPROFILE\subtitle-ai-project"
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
& 'C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe' -B -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

오프라인 변수는 해당 터미널에서 실행하는 프로세스에 적용됩니다. 앱의 모델 생성 자체도 `local_files_only=True`를 사용합니다. 모델을 인터넷에서 준비하는 작업과 오프라인 앱 실행은 구분해야 합니다.

### 7.3 접속·정상 기동·종료

- Chrome에서 **http://127.0.0.1:8000**에 접속합니다. 코드 변경 뒤 이전 화면이 남으면 편집 내용을 먼저 저장하고 **Ctrl+F5**로 새로고침합니다.
- `127.0.0.1`은 현재 PC의 IPv4 loopback 주소입니다. `localhost`도 로컬 PC 이름이지만 주소 해석에 따라 IPv6를 선택할 수 있어, 위 IPv4 실행 명령과 함께 사용할 때는 `127.0.0.1`을 기준으로 확인합니다.
- 서버 터미널에 `Application startup complete`와 `Uvicorn running`이 나오는지 확인합니다.
- 별도 CMD/PowerShell에서 다음 읽기 전용 확인을 할 수 있습니다.

```cmd
curl.exe -s -o NUL -w "%{http_code}\n" http://127.0.0.1:8000/api/config
```

정상 응답은 200입니다. `/api/config`는 FFmpeg 준비 검사도 수행합니다. 반환 토큰을 공개 문서나 로그에 복사하지 않습니다.

서버를 실행한 터미널에서 **Ctrl+C**로 종료합니다. 브라우저를 닫아도 서버는 종료되지 않습니다. 추론 중 종료는 현재 인식 구간이 반환될 때까지 지연될 수 있습니다. 렌더 프로세스와 서버 소유 작업을 정리한 뒤 종료하므로 불필요하게 강제 종료를 반복하지 않습니다.

**항상 worker 1개로 실행합니다.** 같은 데이터 디렉터리에 대한 OS lock이 있어 다중 Uvicorn worker·중복 서버는 시작이 차단됩니다. 운영 작업 중 `--reload`도 사용하지 않는 편이 안전합니다.

## 8. Whisper 모델 관리

### 8.1 현재 버튼과 실제 저장소

`config.py:MODEL_REPOS`가 신규 작업의 기준입니다.

| UI 버튼 | API 모델 ID | 실제 CTranslate2 저장소 | 구분 |
|---|---|---|---|
| Small | `small` | `Systran/faster-whisper-small` | Whisper Small |
| Medium | `medium` | `Systran/faster-whisper-medium` | Whisper Medium |
| Large | `large-v3` | `Systran/faster-whisper-large-v3` | 일반 Whisper Large-v3 |
| Turbo | `turbo` | `mobiuslabsgmbh/faster-whisper-large-v3-turbo` | 일반 Large-v3 Turbo 계열 |

모델은 규모·구조가 다르며 CPU 처리 시간과 메모리도 달라질 수 있습니다. 이 README는 비교 정확도·속도·필요 RAM을 임의의 수치로 제시하지 않습니다. 현재 PC에서는 네 모델의 필수 파일이 발견됐지만, 이는 모든 영상의 로딩·정확도·성능을 새로 검증했다는 뜻은 아닙니다.

`ghost613/faster-whisper-large-v3-turbo-korean`은 음성 누락 문제로 신규 Turbo 연결에서 제외한 **보관 실험 모델**입니다. 기존 파일·캐시와 과거 결과의 저장소 이력은 보존합니다. 과거 작업 재시도에서 그 작업의 저장소를 해석하는 호환 코드가 있으므로, 과거 한국어 모델 작업을 재시도하면 신규 일반 Turbo 작업과 동일하지 않을 수 있습니다. 원인 비교 실험을 자동 재개하지 않습니다.

### 8.2 경로 탐색과 오프라인 로딩

일반 모델은 다음 순서로 찾습니다.

1. `SUBTITLE_MODEL_SMALL/MEDIUM/LARGE_V3/TURBO` 환경변수가 있으면 해당 경로만 사용합니다. 상대 경로는 **소스 프로젝트 루트** 기준입니다. 잘못 지정하면 다른 캐시로 몰래 대체하지 않습니다.
2. 변수가 없으면 작업 루트의 `models/<모델 ID>`, 소스 루트의 같은 폴더를 확인합니다.
3. 이후 Hugging Face 캐시의 해당 저장소 `refs/main`과 snapshot 폴더를 확인합니다.

```text
models/
├─ small/
├─ medium/
├─ large-v3/
├─ turbo/
└─ whisper-large-v3-turbo-korean-ct2/  # 보관된 실험 모델
```

`model.bin`, `config.json`, `tokenizer.json`은 파일 존재와 0바이트가 아닌지 확인합니다. 추가로 `vocabulary.json` 또는 `vocabulary.txt`의 존재를 확인합니다. 단순 파일 검사는 가중치 무결성이나 CPU 호환성을 완전히 보장하지 않습니다.

기본 캐시는 사용자 홈의 `.cache/huggingface/hub`이며 이 앱의 탐색에서는 `HF_HUB_CACHE`로 변경합니다. `HF_HOME`만 바꿨다고 앱의 자체 경로 탐색도 자동으로 같은 위치를 사용한다고 가정하지 않습니다.

### 8.3 실제 추론 설정

```python
WhisperModel(
    local_model_path,
    device="cpu",
    compute_type="int8",
    local_files_only=True,
    cpu_threads=settings.cpu_threads,
)
```

전사는 `language="ko"`, `task="transcribe"`, `beam_size=5`, `vad_filter=True`입니다. 목표 초 단위를 설정할 때만 `word_timestamps=True`를 추가합니다. 별도로 지정하지 않은 VAD 세부 임계값·temperature 등은 설치된 faster-whisper의 기본값을 사용합니다.

파일이 없거나 로딩이 실패하면 오류를 표시합니다. 자동 다운로드·다른 모델로의 대체·GPU 사용은 구현하지 않았습니다.

### 8.4 최초 모델 준비

다운로드는 인터넷을 사용할 수 있는 준비 환경에서 별도로 수행합니다. 앱의 첫 시작이 자동 다운로드 단계는 아닙니다. 아래는 **일반 Turbo를 새로 준비하는 예시**이며 이미 준비된 모델에 반복 실행할 필요가 없습니다. 준비 터미널은 오프라인 변수가 꺼진 상태여야 합니다.

```cmd
python -c "from huggingface_hub import snapshot_download; snapshot_download(repo_id='mobiuslabsgmbh/faster-whisper-large-v3-turbo', local_dir='models/turbo', allow_patterns=['model.bin','config.json','tokenizer.json','vocabulary.*','preprocessor_config.json','tokenizer_config.json'])"
```

다른 모델도 위 표의 정확한 저장소와 대상 폴더를 사용합니다. `scripts/prepare_resources.py small`은 Small 모델 준비, `... ffmpeg`는 Windows FFmpeg 준비 기능을 가진 별도 도구입니다. 앱에서 자동 실행하지 않으며 네트워크·디스크 쓰기를 수행합니다. FFmpeg 준비 도구는 외부 배포 SHA-256을 검사하고 기존 실행 파일 덮어쓰기를 거절합니다.

오프라인 대상 PC에는 완성된 모델 파일을 복사한 후 실제 CPU/int8 로딩을 별도로 검증해야 합니다.

## 9. 사용자 사전과 선택적 교정

### 9.1 운영 CSV

운영 파일은 **`backend/dictionaries/korean_terms.csv`**입니다. 이전 `korean_terms.json`은 보관 자료이며 기본 검색에는 사용하지 않습니다.

```csv
incorrect,correct
타자마,파자마
HR 디본관,HRD 본관
```

- 첫 열 `incorrect`는 알려진 오인식 표현, 둘째 열 `correct`는 권장 표현입니다. `reason` 열은 없습니다.
- 한 오인식 표현당 한 행입니다. 같은 교정어에 여러 오인식 표현을 연결하려면 행을 나눕니다.
- UTF-8 BOM으로 보관하고 Python은 `utf-8-sig`로 읽습니다. Excel에서는 **CSV UTF-8(쉼표로 분리)**로 저장합니다. XLSX·CP949 파일로 바꾸지 않습니다.
- 쉼표가 있는 셀은 따옴표로 감싸고 셀 안 따옴표는 두 번 씁니다. Excel은 일반적으로 저장 시 이 인용 규칙을 처리합니다.
- 최대 1MiB·10,000행, 표현당 최대 100자입니다. 빈 표현·앞뒤 공백·개행·중복 오인식·동일한 교정 전후·연쇄 충돌 매핑은 검증 오류입니다.
- 파일 변경은 **다음 검수 요청**부터 반영됩니다. 이미 표시된 제안이 파일 저장 순간 자동 갱신되지는 않습니다. 미저장 자막을 먼저 저장한 뒤 편집 모드를 닫고 다시 `수정`을 누르면 새 요청이 발생합니다.

`SUBTITLE_TERM_DICTIONARY`로 별도 CSV 경로를 지정할 수 있습니다. 기본 사전 위치는 작업 데이터 루트가 아니라 소스의 `backend/dictionaries/`입니다.

### 9.2 탐지·주황색 강조·클릭

`TermDictionary.load()`가 CSV를 검증하고 내용 해시 변경을 감지합니다. `inspect()`는 등록된 오인식 표현을 escape한 정규식으로 검색하며, 일부 조사 뒤붙임과 단어 경계를 처리합니다. 임의의 유사어를 추측하거나 사전에 없는 단어를 오류로 판정하지 않습니다. 띄어쓰기·문맥 변형 전체를 포괄하는 검색은 아닙니다.

`수정`을 누르면 `KoreanReview.review()`를 요청합니다. 한 요청은 최대 8구간·합계 2,000자, 구간당 1,000자입니다. 더 긴 구간은 수동 확인 대상으로 안내하며 편집은 가능합니다. 객체·캐시는 재사용하고 한 번에 한 요청만 검색/등록 lock을 사용합니다.

주황색 표시는 편집 모드에서만 나타납니다.

> 주황색 표시는 사용자 사전에 등록된 교정 대상입니다. 클릭하면 수정됩니다.

버튼은 **`"기존단어" → "추천단어"`**만 표시합니다. 클릭 또는 키보드 Enter/Space로 초안의 해당 범위만 바꾸고, 나머지 후보의 위치를 보정한 뒤 재검색합니다. 원문·위치·현재 초안·IME 상태를 확인하여 오래된 후보를 잘못 적용하지 않도록 방어합니다.

textarea 뒤의 강조 레이어를 사용하므로 저장 데이터에 HTML 강조 태그를 넣지 않습니다. Python 위치는 브라우저와 맞게 UTF-16 인덱스로 변환합니다. 입력 중에는 이전 강조를 지우고 약 650ms 후 재검색합니다. Chrome에서 적용 직후 Ctrl+Z를 검증했지만, 탭 전환으로 textarea가 다시 생성되면 입력 이력이 유지되지 않을 수 있습니다.

**클릭은 저장이 아닙니다.** `변경 저장` 전에는 DB·다운로드에 반영하지 않습니다. `취소`는 마지막 저장본으로 돌아갑니다. CSV 오류·파일 잠금으로 검수를 못해도 자막 편집·저장은 계속 사용할 수 있습니다.

### 9.3 저장한 수정을 사전에 추가

직접 문구를 수정하고 저장하면, 짧고 명확한 수정에 한해 **‘수정한 표현을 사전에 추가할까요?’** 목록이 나타납니다.

1. 저장 전후 문구를 확인합니다. 항목에 마우스를 올리면 문맥을 볼 수 있습니다.
2. 필요한 항목만 체크합니다. 처음에는 모두 미선택입니다.
3. **선택 항목 추가**로 CSV에 기록하거나 **넘어가기**로 종료합니다.

서버는 직전 저장 snapshot과 현재 저장본을 비교합니다. 숫자·한 글자·공백만 변경, 문장 삽입/삭제, 긴 재작성, 기존 사전 제안 적용, 중복·모호한 매핑은 제외하거나 보수적으로 생략합니다. 간단한 조사 제거도 문자열 기반이어서 모든 수정을 정확한 어휘로 분리하지는 못합니다. 후보는 최대 50개를 표시하며 복잡한 표현은 CSV에서 직접 관리합니다.

등록은 자막 저장과 별도입니다. 사용자가 선택한 저장 이력의 매핑만 허용하고 CSV 버전 충돌을 확인합니다. 임시 파일 검증 → 원본 백업 → 해시 재확인 → 파일 교체 순서로 기록합니다. 백업은 **CSV가 있는 폴더의 `backups/`**에 생성합니다. 등록 실패가 이미 저장된 자막을 되돌리지는 않습니다.

Excel/VS Code와 사이트에서 CSV를 동시에 저장하지 않는 편이 좋습니다. 앱 내부 lock·해시 검사·원본 백업이 외부 편집기의 모든 경합을 완전히 통제하는 것은 아닙니다.

## 10. 공통 자막 데이터와 파일 변환

### 10.1 데이터의 기준

네 파일 형식은 별도 편집 문서가 아닙니다. **저장 결과의 단일 기준(source of truth)은 SQLite `segments.saved_text`와 동일 행의 시각·ID**입니다.

```json
{
  "id": "영상 작업 ID와 구간 순서로 생성한 식별자",
  "job_id": "영상 작업 UUID",
  "sequence": 1,
  "start": 1.25,
  "end": 3.8,
  "original_text": "AI가 생성한 재구성 원문",
  "saved_text": "마지막으로 저장한 문구"
}
```

시각은 초 단위 실수입니다. 편집 UI와 저장 API는 문구만 수정하며 시작·종료 시각을 바꾸지 않습니다.

| 계층 | 역할 |
|---|---|
| `recognition_originals` | 구간 재구성 전 Whisper 문구·시각·가능한 단어 정보 |
| `segments.original_text` | 선택한 구간 설정으로 구성된 AI 원본. DB trigger로 변경 방지 |
| `segments.saved_text` | 마지막 저장 문구. 모든 다운로드의 텍스트 기준 |
| `revisions` | 저장할 때마다 남기는 전체 세그먼트 snapshot |
| 브라우저 `state.draft` | 저장 전 편집본. 탭 전환에도 유지되지만 새로고침 후 복원되는 영구 초안은 아님 |

`Store.save()`는 현재 revision을 확인하고 저장하므로 다른 화면에서 먼저 저장했다면 충돌을 알립니다. 빈 문구·빈 줄·NUL·10,000자 초과 문구와 잘못된 구간 ID를 거절합니다. 취소는 브라우저 초안을 저장본으로 되돌리며 AI 원본·과거 revision을 지우지 않습니다. 과거 revision으로 되돌리는 전용 UI/API는 없습니다.

### 10.2 구간 재구성

자동은 Whisper 원구간을 유지합니다. 목표 시간은 3/5/7/10초 프리셋 또는 직접 입력한 1~60초입니다. `regroup()`는 절대 시간 창에 단어를 묶되 단어를 중간에서 자르지 않습니다.

정확한 단어 시각을 사용할 수 없거나 최종 문구와 단어 정보가 불일치하면 기존 공백 단위로 나누고 시각을 비례 추정합니다. `segmentation_timing`은 `original/word/estimated/mixed`로 이 상태를 기록합니다. 따라서 5초 설정이 모든 자막을 정확히 5.000초 길이로 만든다는 의미는 아닙니다. 무음에 빈 자막을 만들지 않습니다.

### 10.3 형식별 출력

모든 변환은 `store.py:export_text()`를 재사용합니다.

| 형식 | 인코딩 | 구조·주의점 |
|---|---|---|
| TXT | UTF-8 BOM | 저장 문구를 순서대로 연결. 시각 없음 |
| SRT | UTF-8 | 번호·쉼표 밀리초 타임스탬프·문구 |
| VTT | UTF-8 | `WEBVTT` 헤더·점 밀리초 타임스탬프. cue 텍스트의 HTML 특수문자 escape |
| SMI | 기본 UTF-8, 선택 CP949 | SAMI/KRCC, `SYNC Start` 밀리초. 종료/공백/겹침을 이벤트로 처리하고 HTML escape |

시각은 밀리초로 반올림합니다. VTT/SMI는 종료가 시작보다 최소 1ms 뒤가 되도록 보호하므로 극단적인 짧은 구간에서는 SRT와 경계 표시가 다를 수 있습니다. CP949로 표현할 수 없는 글자가 있으면 오류를 내고 UTF-8 사용을 안내합니다.

형식별 실제 파일 미리보기는 읽기 전용입니다. SRT/VTT/SMI 마크업을 자유롭게 직접 수정하는 편집기는 아니며 각 탭의 공통 문구 textarea를 편집합니다.

### 10.4 영상 미리보기·비교·MP4

- 플레이어는 원본 `source` 응답을 사용합니다. 서버는 Range 요청을 지원하지만 브라우저가 해당 영상 코덱을 지원해야 재생됩니다. 미지원 코덱을 미리보기용으로 자동 변환하지 않습니다.
- CC는 preview API의 VTT를 Blob URL과 `track`으로 연결합니다. 저장 전 초안도 약 300ms 후 반영하지만 다운로드는 저장본입니다.
- 현재 구간 강조·자동 따라가기·구간 점프는 공통 start/end를 사용합니다. 편집 시작 시 자동 따라가기를 끕니다.
- 비교 화면은 `original_text`와 `saved_text`의 전체 목록을 비교합니다. 미저장 초안 비교가 아닙니다. 별도 버튼으로 재구성 전 Whisper 원본을 볼 수 있습니다.
- MP4는 원본 영상과 해당 저장 revision의 SRT를 FFmpeg에 전달합니다. 자막은 픽셀에 입혀져 **MP4 안에서 CC로 끌 수 없습니다**.
- 렌더는 libx264/veryfast/CRF 20/yuv420p, AAC, faststart를 사용합니다. 자막 스타일은 현재 코드에서 `Malgun Gothic`, 크기 20 등으로 고정되어 있습니다.
- 같은 영상·revision의 기존 렌더를 재사용할 수 있습니다. 수정 저장 후에는 새 revision으로 렌더해야 새 문구가 들어갑니다.

## 11. 저장소·복구·정리

### 11.1 SQLite와 파일 위치

기본 SQLite 파일은 `data/workspace.sqlite3`입니다. `Store.connection()`은 foreign key를 켜고 DB 초기화 시 WAL 모드를 사용합니다.

| 저장 대상 | 위치·테이블 |
|---|---|
| 작업 묶음 | `batches`: 생성 시각·모델·구간 설정·상태 |
| 영상 작업 | `jobs`: 파일 정보·서버 경로·hash·정렬 위치·진행률·revision·오류 |
| 공통 자막 | `segments` |
| 인식 원본 | `recognition_originals` |
| 저장 이력 | `revisions` |
| MP4 작업 | `renders`: 영상 ID·revision·상태·파일 경로 |
| 복사한 입력 영상 | `uploads/<job_id>.<확장자>` |
| 모델 이력 부가 정보 | `outputs/model_metadata/<batch 또는 job ID>.json` |
| 렌더 중간/완료 파일 | `outputs/<render_id>/captions.srt`, `partial.mp4`, `subtitled.mp4` |
| 일시적 ZIP | `outputs/batch_downloads/<UUID>/` |
| 사용자 용어 사전 | `backend/dictionaries/korean_terms.csv` 또는 지정 경로 |

작업 DB의 `model`은 신규 작업에서 실제 저장소 ID를 보존하고 API는 호환용 모델 별칭과 `model_repo/model_revision`을 제공합니다. 부가 이력 파일에 저장소 불일치나 손상이 있으면 오류로 처리합니다.

### 11.2 재시작 이후

완료된 자막·revision·작업 이력과 디스크 파일은 유지합니다. 단, 작업 큐를 그대로 이어서 실행하지는 않습니다.

- 시작 시 `Store.recover()`가 남은 queued/processing job과 queued/rendering 렌더를 실패로 표시하고 실행 중 batch를 중단 상태로 바꿉니다. 사용자가 재시도하거나 새 렌더를 요청해야 합니다.
- Worker 모델 객체·단계별 갱신 시각은 메모리 정보여서 재시작 후 다시 준비합니다.
- 브라우저 localStorage는 선택한 batch·진행 중 렌더/ZIP ID를 기억합니다. 서버 메모리의 ZIP 작업 자체를 복원하지는 못합니다.
- 저장하지 않은 초안은 페이지 이동·새로고침에서 사라질 수 있습니다. 경고가 나오더라도 필요한 내용은 먼저 저장해야 합니다.
- SQLite만 복사하면 영상·렌더 파일까지 이동되는 것은 아닙니다. DB와 관련 파일·모델 이력·사전을 함께 관리해야 합니다. WAL DB를 실행 중 파일 하나만 단순 복사한 백업의 완전성을 보장하지 않습니다.

### 11.3 자동 정리 범위

정상 업로드·원본 영상·완료 자막을 일괄 삭제하는 정리 기능이나 삭제 API는 없습니다.

- 업로드 실패 시 해당 요청이 생성한 파일을 정리합니다.
- FFmpeg 실패 시 해당 렌더의 불완전 `partial.mp4`만 제거합니다.
- 일괄 다운로드는 완료 후 전송 종료·취소·오류·TTL 만료 시 소유 ZIP 폴더를 정리합니다. 서버 시작 시에도 marker가 있는 소유 UUID ZIP 폴더를 정리합니다.
- ZIP 상태는 메모리만 유지합니다. 서버를 재시작하거나 다운로드를 끝낸 ZIP을 다시 받고 싶으면 다시 준비합니다. 서버 전송 완료는 사용자의 브라우저 디스크 저장 성공까지 보장하는 뜻은 아닙니다.
- 완료 렌더와 업로드의 자동 보관기한·용량 회수는 없습니다. 사전 백업도 자동 보관기한이 없습니다.

### 11.4 ZIP 대상과 버전 고정

대상은 **현재 batch에서 추론 완료되고 세그먼트가 있는 영상**입니다. 대기·처리 중·실패·자막 없음은 수와 사유를 보여주고 부분 다운로드를 확인합니다.

확인한 계획의 `plan_key`와 각 revision을 검사하고 자막 snapshot을 디스크에 고정합니다. 준비 중 추가로 저장한 변경은 다음 ZIP 요청에 반영됩니다. MP4는 해당 revision의 유효한 렌더를 재사용하고 없는 것만 순차 생성합니다.

ZIP 내부 이름은 원본 영상 stem을 정리해 만들고, 한국어·중복·Windows 예약어·경로 문자를 처리합니다. 충돌에는 `_2` 같은 접미사를 붙입니다. 서버는 파일 전체를 한 번에 메모리에 모으지 않고 디스크와 1MiB chunk 스트리밍을 사용합니다.

UI의 일괄 버튼은 **현재 batch가 2영상 이상이고 추론을 시작한 상태**에서 나타납니다. 완료가 없으면 비활성화합니다. API는 한 개의 유효 결과도 묶을 수 있습니다.

### 11.5 Git 제외 대상

`.gitignore`는 `data/`, `uploads/`, `outputs/`, `result/`, `test_runs/`, `models/`, `backups/`, `references/`, `tools/ffmpeg/`, 영상·음성·자막·모델 바이너리 등을 제외합니다.

소스·CSV 사전·로컬 글꼴과 라이선스 등 필요한 리소스는 배포 묶음에 포함해야 합니다. **운영 CSV는 Git 제외 대상이 아니므로** 실제 회사 용어가 들어 있는 경우 저장소 공유 범위는 별도로 확인합니다. 모델 캐시는 작업 DB와 별개의 자원이며 Git에 저장하지 않습니다.

## 12. 설정과 환경변수

`config.py:Settings`와 `create_app()`가 환경변수를 읽습니다. `.env` 파일을 자동으로 로딩하는 코드는 없습니다. 프로세스 시작 전 터미널이나 서비스 실행 환경에 값을 설정합니다.

| 변수 | 기본값 | 적용 범위 |
|---|---|---|
| `SUBTITLE_WORKSPACE_ROOT` | 소스 프로젝트 루트 | data/uploads/outputs의 기준. 모델 탐색 첫 위치에도 사용 |
| `SUBTITLE_MAX_FILE_MB` | 2048 | 파일당 업로드 상한, 1024² bytes 기준 |
| `SUBTITLE_MAX_FILES` | 200 | batch 등록 상한 |
| `SUBTITLE_CPU_THREADS` | 4 | CTranslate2 CPU 스레드 |
| `SUBTITLE_MODEL_SMALL` | 미지정 | Small 로컬 폴더 |
| `SUBTITLE_MODEL_MEDIUM` | 미지정 | Medium 로컬 폴더 |
| `SUBTITLE_MODEL_LARGE_V3` | 미지정 | Large 로컬 폴더 |
| `SUBTITLE_MODEL_TURBO` | 미지정 | 일반 Turbo 로컬 폴더 |
| `SUBTITLE_MODEL_TURBO_KOREAN` | 미지정 | 보관된 한국어 모델의 과거 작업 해석용 |
| `HF_HUB_CACHE` | 사용자 홈의 .cache/huggingface/hub | 모델 캐시 탐색 |
| `HF_HUB_OFFLINE` | 앱에서 자동 설정하지 않음 | 실행 터미널에서 1 설정 권장. HF의 오프라인 동작 |
| `TRANSFORMERS_OFFLINE` | 앱에서 자동 설정하지 않음 | 보조 도구용 오프라인 설정. Transformers가 운영 필수라는 뜻은 아님 |
| `SUBTITLE_FFMPEG` | 미지정 | 존재하는 FFmpeg 실행 파일 경로 |
| `SUBTITLE_TERM_DICTIONARY` | 소스의 backend/dictionaries/korean_terms.csv | 사전 CSV 경로 |
| `SUBTITLE_BATCH_MAX_MB` | 10240 | 일괄 생성 용량 상한, 약 10GiB |
| `SUBTITLE_BATCH_RESERVE_MB` | 512 | ZIP/일괄 MP4 생성 시 남겨둘 공간 |
| `SUBTITLE_BATCH_TTL_SECONDS` | 3600 | 준비된 ZIP의 보관 시간 |

`SUBTITLE_WORKSPACE_ROOT`가 프론트엔드·기본 CSV·기본 FFmpeg까지 전부 옮기는 설정은 아닙니다. CSV와 FFmpeg의 상대 경로 override는 현재 작업 디렉터리에 영향을 받으므로 프로젝트 루트 실행 또는 명확한 절대 경로를 권장합니다.

FFmpeg 탐색은 **유효한 override → 소스의 tools/ffmpeg/bin/ffmpeg.exe → PATH의 ffmpeg**입니다. override를 지정했지만 파일이 없으면 준비 실패로 처리합니다. 포트·listen 주소는 환경변수가 아니라 Uvicorn 실행 인수입니다.

## 13. 주요 API

실제 등록은 `backend/app/main.py:create_app()`에 있습니다. `/docs`, `/redoc`, `/openapi.json`은 비활성화되어 있습니다.

`/api/config`의 프로세스별 토큰을 변경 요청의 `X-Workspace-Token` 헤더로 보냅니다. Origin과 Host도 검사합니다. 이는 사용자 로그인이나 사용자별 접근 제어가 아닙니다.

| 메서드 | 경로 | 주요 입력 | 결과·용도 |
|---|---|---|---|
| GET | `/` | 없음 | index.html |
| GET | `/assets/...` | 정적 경로 | JS/CSS/글꼴/이미지 |
| GET | `/api/config` | 없음 | 토큰·모델 준비·FFmpeg·제한 |
| GET | `/api/batches` | 없음 | 작업 이력 |
| POST | `/api/uploads` | multipart files, JSON 문자열 relative_paths, 선택 batch_id | 등록 batch·성공 수·제외 사유 |
| GET | `/api/batches/{batch_id}` | batch ID | job 목록·진행 snapshot |
| POST | `/api/batches/{batch_id}/start` | model, interval_seconds(null 또는 숫자) | 추론 등록 |
| GET | `/api/batches/{batch_id}/events` | batch ID | text/event-stream |
| POST | `/api/videos/{job_id}/retry` | job ID | 실패 영상 재시도 |
| GET/HEAD | `/api/videos/{job_id}/source` | 선택 Range 헤더 | 원본 영상 응답 |
| GET | `/api/videos/{job_id}/subtitles` | job ID | job·segments·recognition_original |
| PUT | `/api/videos/{job_id}/subtitles` | revision, changes[{id,text}] | 저장된 공통 데이터·새 revision |
| POST | `/api/videos/{job_id}/preview` | query format/encoding, body revision/changes | 저장본+초안의 형식 문자열·시각 라벨 |
| POST | `/api/videos/{job_id}/review` | revision, segments[{id,text}] | CSV 후보·사전 해시 |
| POST | `/api/videos/{job_id}/dictionary-candidates` | revision, excluded_pairs | 이번 저장의 사전 등록 후보 |
| POST | `/api/videos/{job_id}/dictionary-register` | revision, dictionary_version, pairs, excluded_pairs | 명시적으로 선택한 CSV 추가 수 |
| GET | `/api/videos/{job_id}/download` | query format, 선택 encoding | TXT/SRT/VTT/SMI 저장본 |
| POST | `/api/videos/{job_id}/render` | revision | 렌더 ID·상태 |
| GET | `/api/renders/{render_id}` | render ID | 렌더 상태·오류 |
| GET | `/api/renders/{render_id}/download` | render ID | 완료 MP4 |
| GET | `/api/batches/{batch_id}/download-plan` | format, encoding | 완료/제외·파일명·revision·plan_key |
| POST | `/api/batches/{batch_id}/downloads` | format, encoding, plan_key, allow_partial | ZIP 준비 작업 |
| GET | `/api/batch-downloads/{download_id}` | download ID | ZIP 단계·수량·오류 |
| POST | `/api/batch-downloads/{download_id}/cancel` | download ID | ZIP 준비/전송 취소 |
| GET | `/api/batch-downloads/{download_id}/file` | download ID | 준비된 ZIP 스트리밍 |

자막 `format`은 txt/srt/vtt/smi, 일괄은 여기에 mp4를 더합니다. CP949는 SMI만 허용합니다. 사전 pairs는 `{incorrect,correct}` 구조입니다. 대표 오류는 입력 검증 400/422, 토큰·출처 403, 없음 404, revision/작업 충돌 409, 사전 처리 중 429, 리소스 준비·사전 파일 오류 503이며 본문에 `detail`을 반환합니다.

API에 원격 로그인, 작업 삭제, 범용 파일 업로드/다운로드, 자막 시간 직접 수정, 배포 실행 기능은 없습니다.

## 14. Rocky Linux·업무망 오프라인 배포

### 14.1 검증 수준

**현재 검증 기준은 Windows 개발 환경입니다. Rocky Linux VM 실행·실제 내부망 배포·systemd 서비스 운영은 완료됐다고 확인할 자료가 없습니다.** Dockerfile·컨테이너 배포·서비스 설치 파일도 현재 프로젝트의 제공 기능으로 안내하지 않습니다.

Path 사용, Linux용 fcntl instance lock, Windows 프로세스 옵션의 조건부 처리 등 이식 고려 코드는 있습니다. 그러나 다음 차이를 검증해야 합니다.

| 항목 | Windows와 다른 점·남은 확인 |
|---|---|
| 패키지 | Windows wheel/Conda 환경을 복사해 Linux에서 실행할 수 없음. Linux용 Python 3.12와 전체 전이 의존성 필요 |
| CPU | CTranslate2의 대상 CPU·명령어·int8 지원과 실제 모델 로딩 확인. 현재 AMD64 결과를 ARM64 검증으로 대체할 수 없음 |
| FFmpeg | Windows exe 대신 Linux 실행 파일 필요. 복사된 tools/ffmpeg/bin/ffmpeg.exe가 남으면 코드가 먼저 선택할 수 있어 Linux용 override를 명시 |
| 글꼴 | 웹 Pretendard는 로컬 제공. 영상 렌더는 Malgun Gothic 지정이므로 Linux의 한글 글꼴·fontconfig·실제 fallback/출력을 별도 확인 |
| 파일 권한 | 작업 data/uploads/outputs 및 CSV·사전 백업 폴더에 서비스 계정의 필요한 읽기/쓰기 권한 필요 |
| 경로 | DB의 jobs.path/renders.path는 실제 경로 문자열. Windows DB를 복사하면 Linux에서 원본/렌더 경로가 유효하지 않을 수 있음 |
| 브라우저 테스트 | 여러 스크립트의 Chrome 경로가 Windows용. Linux용 경로·포트·실행 방식 조정과 검증 필요 |
| 네트워크 | 현재 TrustedHost가 localhost/127.0.0.1/[::1]/testserver만 허용. LAN 주소 listen만 바꾸면 원격 Host 요청이 차단될 수 있음 |

기존 DB의 절대 경로를 자동 이식하는 도구는 없습니다. Linux에서는 격리된 새 작업으로 먼저 검증하고, 과거 작업 이식은 별도 백업·경로 변환·무결성 검증 절차를 설계해야 합니다.

Rocky 9/10 또는 ARM64에 대한 실제 설치·실행 결과가 없으므로 지원 버전을 확정하지 않습니다. 우선 현재 개발 환경과 같은 x86_64에서 대상 Python·wheel·FFmpeg·모델 조합을 검증한 뒤 운영 버전을 선정합니다.

### 14.2 오프라인 반입 준비

인터넷을 사용할 수 있는 **대상과 같은 OS·Python·아키텍처의 준비 환경**에서 다음을 확보합니다.

1. 소스·정적 글꼴·라이선스·CSV 사전.
2. 운영 requirements와 **전이 의존성을 모두 포함한** 패키지 묶음.
3. 선택할 CTranslate2 모델 파일과 관련 라이선스·출처.
4. 대상 OS용 FFmpeg와 필요한 코덱/libass, 한글 글꼴.
5. 이전할 경우 DB·업로드·출력·모델 이력·사전 백업과 경로 이식 계획.

다음은 준비된 wheel 묶음으로 설치하는 명령 예시입니다. Windows에서 받은 wheel만으로 Linux를 준비할 수는 없습니다.

```text
python -m pip download --only-binary=:all: --dest wheelhouse -r backend/requirements.txt
python -m pip install --no-index --find-links wheelhouse -r backend/requirements.txt
python -m pip check
```

첫 명령은 네트워크를 사용하는 준비 환경용, 둘째는 대상 오프라인 환경용입니다. 맞는 바이너리 wheel이 없으면 준비 단계에서 실패하므로 해당 조합을 재검토해야 합니다. wheelhouse의 버전·해시를 기록하고 실제 오프라인 설치로 재현성을 확인합니다. 과거 `environment-lock.txt`의 로컬 file URL을 이 명령의 requirements로 사용하지 않습니다.

회사 반입·보안·라이선스 절차는 조직에서 정하는 실제 정책을 따르며 이 문서가 임의로 승인 절차를 정의하지 않습니다.

### 14.3 Linux에서의 검증용 실행

호환 패키지·모델·실행 파일·권한을 준비한 뒤 사용할 **검증용 예시**입니다. 현재 완료된 배포 결과나 서비스 설치 명령은 아닙니다.

```bash
cd /path/to/subtitle-ai-project
conda activate subtitle-ai
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
export SUBTITLE_FFMPEG=/usr/bin/ffmpeg
python -B -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

FFmpeg 경로는 대상에서 실제 확인한 위치로 바꿉니다. 먼저 loopback에서 업로드→짧은 추론→편집/저장→네 형식→CSV 등록→MP4→ZIP→재시작 복구를 검증합니다.

내부망에서 다른 PC가 접근하게 하려면 별도 설계가 필요합니다. 허용 Host, listen 주소, reverse proxy, TLS, SSE buffering/timeouts, 업로드 제한, 인증·권한, 서비스 계정, 방화벽·필요 시 SELinux 정책을 검토해야 합니다. 현재 토큰은 로그인 대체가 아니며 모든 사용자가 같은 작업/사전을 공유하는 구조입니다. 방화벽 비활성화나 인증서 검증 해제로 문제를 우회하지 않습니다.

## 15. 테스트와 문제 해결

### 15.1 테스트 구분과 실행

아래 명령은 파일이 실제 존재하는 테스트 모듈을 기준으로 합니다. 실행 시 테스트 전용 DB·출력 디렉터리를 만들 수 있으므로 문서 수정 작업에서 자동 실행하는 목록은 아닙니다.

| 구분 | 모듈 | 범위·조건 |
|---|---|---|
| 순차 처리·API | tests.test_app | 가짜 모델 주입으로 등록/정렬/Worker/저장/보호 정책. 일부 실제 FFmpeg 검사 |
| 구간 후처리 | tests.test_segmentation | 단어·시간·원본 보존·형식 연계 |
| 자막 형식 | tests.test_webvtt, tests.test_four_formats | VTT/SMI·인코딩·escaping·공통 편집/저장/렌더 |
| 플레이어 API | tests.test_video_review | 원본 응답·관련 데이터 |
| 진행 단계 | tests.test_progress_phases | 단계 정보·기존 API와의 호환 |
| CSV 검수 | tests.test_korean_review | 두 열·후보·오류/hot reload·Kiwi 미호출 |
| 선택 등록 | tests.test_dictionary_learning | 저장 이력·선택 쓰기·중복/충돌·백업·쓰기 실패 |
| ZIP | tests.test_batch_download | snapshot·이름·부분 대상·취소·MP4 재사용 |
| 브라우저 | tests.korean_review_browser, tests.dictionary_learning_browser, tests.batch_download_browser 등 | 실제 Chrome·격리 profile/CSV/DB. 기존 짧은 영상 fixture 필요 |
| 실제 추론 | tests.real_video_integration, tests.model_smoke | 실제 모델·영상·시간/메모리 필요. 기본 회귀와 분리 |
| 과거 실험 | tests.korean_turbo_* / investigate_omission* 등 | 과거 한국어 FT 실험. 현재 운영 회귀로 자동 재개하지 않음 |

빠른 변경 범위 검증 예시:

```cmd
python -B -X utf8 -m unittest tests.test_korean_review tests.test_dictionary_learning -v
python -B -X utf8 -m unittest tests.test_webvtt tests.test_four_formats tests.test_segmentation -v
python -B -X utf8 -m unittest tests.test_batch_download -v
```

단위/API 전체를 확인하려면 다음처럼 **tests 디렉터리를 지정**합니다. 루트의 독립 실행 `test_whisper.py`를 일반 테스트 탐색에 섞지 않습니다.

```cmd
python -B -X utf8 -m unittest discover -s tests -p "test_*.py" -v
```

가짜 모델 테스트는 Whisper 정확도·실제 CPU 로딩을 검증하지 않습니다. FFmpeg 미준비 시 관련 테스트가 skip될 수 있으며 skip은 성공 검증과 구분합니다. `test_korean_turbo.py`의 과거 한국어 기본 프로필 테스트도 현재 일반 Turbo 구성에서는 skip 처리됩니다.

Chrome 집중 검증:

```cmd
python -B -X utf8 -m tests.korean_review_browser
python -B -X utf8 -m tests.dictionary_learning_browser
python -B -X utf8 -m tests.batch_download_browser
```

이 스크립트들은 Windows Chrome 설치 경로와 테스트 포트를 사용합니다. 예를 들어 사전 검수는 8767/9235, 선택 등록은 8768/9236입니다. `test_runs/four-formats-20261013-142715/test-only.mp4` 등 일부 fixture는 Git 제외 시험 자료이므로 새 PC에는 없을 수 있습니다. 없으면 기존 시험 리소스를 준비하거나 별도 fixture 구성을 해야 합니다. 다른 프로그램의 포트·프로세스를 임의로 종료하지 않습니다.

실제 추론이 필요한 경우에만 사용합니다.

```cmd
python -B -X utf8 -m tests.real_video_integration --model small --no-render
python -B -X utf8 -m tests.real_video_integration --model turbo --interval 5
```

두 번째 명령은 기본적으로 MP4 단계까지 요청합니다. 루트 시험 영상과 로컬 모델을 사용하며 실행별 결과를 `test_runs/`에 보존합니다. `tests.model_smoke`는 기존 영상 15초 구간을 추출해 Large/Turbo를 순차 추론하는 별도 검증입니다. 짧은 영상도 CPU에서 오래 걸릴 수 있어 일반 UI 수정 때 반복하지 않습니다.

### 15.2 확인된 검증 기록과 이번 문서 작업

기존 보고서에서 확인한 최근 기록:

- CSV 검수·선택 등록의 단위/API 합계 **16개 통과**: 이전 기능 개발 때의 기록.
- `test_runs/dictionary-learning-browser-20261015-101636/report.json`: 새 선택 등록 Chrome **7그룹 통과**.
- `test_runs/dictionary-review-browser-20261015-101837/report.json`: 기존 검수 Chrome **12그룹 통과**.

이는 Rocky Linux, 모든 영상 코덱, 실제 교육포털, 물리 Windows IME, 대용량 전송 전체를 보장하지 않습니다. 일부 짧은 QA 영상은 Chrome 미지원 코덱이므로 그 시험만으로 원본 재생을 새로 검증했다고 판단하지 않습니다.

**이번 README 작업에서는 실행 테스트를 재수행하지 않았습니다.** 소스·AST의 라우트·설정·설치 메타데이터·Uvicorn 도움말을 확인했고 `pip check`는 의존성 이상 없음으로 응답했습니다. 실행 중인 서버를 종료하거나 재시작하지 않았습니다.

### 15.3 문제 해결

| 증상 | 확인 순서 |
|---|---|
| 모델 버튼 비활성/모델 없음 | 정확한 모델 ID·repo·필수 파일·override·HF_HUB_CACHE 확인. 앱은 자동 다운로드하지 않음 |
| 한국어 모델이 다시 선택되는 것 같음 | 신규 Turbo는 일반 repo가 기준. 과거 한국어 작업 이력/재시도와 새 작업을 구분 |
| Turbo 오류에 예전 한국어 경로가 보임 | 시작 실패 메시지 일부에 이전 경로 안내가 남아 있음. 실제 탐색은 config.py의 models/turbo·일반 repo·override 기준 |
| HF 다운로드 SSL 오류 | 준비 PC의 인증서 체인·시각·프록시·조직 CA 신뢰 설정 확인. TLS 검증을 끄지 않음. 오프라인 앱에서 다운로드 재시도로 해결하지 않음 |
| 모델 로딩 실패 | 파일 존재 검사와 실제 로딩은 다름. 누락/손상·CTranslate2 버전·CPU int8 지원·메모리 확인. 다른 모델로 자동 대체하지 않음 |
| CPU 진행률 정체 | 초기 로딩/오디오 분석·세그먼트 반환 간격 확인. 단계·경과·서버 연결 표시 참고. 1% 보간은 실제 계산 진척을 만들어내지 않음 |
| 메모리·처리 시간 부담 | 작은 모델·짧은 검증 영상부터 측정, CPU threads와 동시 프로그램 확인. int8도 고정 메모리 상한을 보장하지 않음 |
| FFmpeg 준비 실패 | SUBTITLE_FFMPEG의 실제 파일·실행 권한, bundled exe/PATH 탐색, subtitles/libass·libx264 확인 |
| MP4 한글 깨짐/누락 | 웹 Pretendard와 영상 자막 폰트는 별개. Malgun Gothic 또는 실제 한글 fallback과 libass 출력 확인 |
| 원본 영상 재생 실패 | 파일 존재·브라우저 코덱·Range 응답 확인. STT가 가능해도 Chrome 재생이 불가능할 수 있음 |
| 8000 포트 사용 중 | 이미 켜진 서버인지 확인. 같은 DB 두 번째 인스턴스는 금지. 소유자 확인 없이 프로세스를 종료하지 않음 |
| 같은 데이터 폴더 사용 중 | 기존 서버 종료 여부와 worker=1 확인. instance.lock 파일을 지워 실행 중 lock을 우회하지 않음 |
| 저장 충돌 409 | 다른 화면의 새 revision 확인. 최신 데이터를 다시 불러오기 전 미저장 문구를 별도로 보존 |
| CSV 오류/Excel 잠금 | incorrect,correct 두 열·UTF-8·따옴표·중복 검사. Excel 저장 후 닫고 재검수. 자막 저장 성공과 사전 추가 실패를 구분 |
| CSV를 바꿨는데 이전 제안 | 다음 요청에서 반영됨. 편집 내용을 먼저 저장하고 수정 모드를 다시 열거나 문구를 편집 |
| ZIP 오류/404/만료 | 현재 batch의 완료 결과·용량·여유 공간 확인. 재시작/전송/만료로 정리된 ZIP은 다시 준비 |
| 브라우저 시험 연결 오류 | 테스트 서버 로그·기동 완료·Chrome 경로·테스트 포트·profile 확인. 기동 실패와 기능 단언 실패를 구분하고 기존 사용자 브라우저는 보존 |
| API 403 또는 이전 버튼 문구 | 서버 재시작으로 토큰이 바뀌었거나 JS 캐시가 남았는지 확인. 저장 후 Ctrl+F5 |

## 16. 개발 상태와 다음 검증 과제

### 구현·Windows 검증 기록이 있는 범위

파일/폴더 등록, 자연 정렬, 순차 STT, 진행 상태, 구간 재구성, 네 형식 공통 편집·저장·원본 비교, 영상/CC 검수, CSV 후보·클릭 교정·선택 등록, 개별 내보내기, FFmpeg MP4, 현재 batch ZIP, 저장 이력·재시작 중단 처리까지 코드가 있습니다.

최신 기능의 상세 기록은 [KOREAN_REVIEW.md](KOREAN_REVIEW.md), 전체 인수인계는 [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md), 다음 과제는 [NEXT_STEPS.md](NEXT_STEPS.md)에 있습니다. 이 문서들도 과거 단계의 기록을 포함하므로 현재 코드와 날짜를 구분해 읽습니다.

### 별도 검증·설계가 필요한 범위

- Rocky Linux 9/10 및 ARM64 실제 설치·실행, Linux 한글 렌더, 서비스 운영.
- 대상 업무망의 완전한 오프라인 패키지 묶음·모델 배치 재현성.
- Windows 작업 DB의 Linux 경로 이식·전체 복구 훈련.
- 실제 교육포털 CC 연결과 구형 플레이어 CP949 호환.
- 긴 MP4·10GiB급 ZIP 전송·대량 DOM·메모리와 디스크 운영 한계.
- 물리 Windows IME 및 대상 Chrome 버전별 입력·Undo 동작.
- CSV와 외부 편집기의 동시 변경 운영 방식·백업 보관 정책.
- 내부망 공개에 필요한 인증·권한·허용 Host·TLS·서비스/방화벽 구성.

### 현재 제공하지 않는 기능

새 문법 교정 AI/ET5, Kiwi 자동 맞춤법 검사, 사전에 없는 오인식의 자동 판단, 무확인 자동 사전 등록, 타임코드 직접 편집, 영상 미리보기 자동 트랜스코딩, 로그인·사용자별 데이터 분리, 자동 배포·Docker·systemd 설치는 현재 제공 기능이 아닙니다.

[DEPLOYMENT.md](DEPLOYMENT.md)는 Windows 모델 배치와 과거 준비 기록을 포함합니다. [MANUAL.md](MANUAL.md) 및 개별 변경 보고서는 상세 참고 자료이지만 작성 이후 코드가 바뀐 내용은 현재 소스를 우선합니다. 이 README의 Linux 부분은 검증 계획과 제약을 정리한 것이며 완료된 운영 배포 문서가 아닙니다.
