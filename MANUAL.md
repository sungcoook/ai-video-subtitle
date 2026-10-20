# 방울자막 — 실제 소스코드를 따라 읽는 개발 교재

이 책은 프로그래밍을 처음 배우는 독자가 방울자막의 화면에서 출발해, 버튼 뒤의 서버와 AI 처리, 저장과 편집, 결과 다운로드까지 직접 코드를 따라가도록 만든 교재다. 파일 하나를 모두 읽고 다음 파일을 읽는 대신 **지금 실행되는 부분만 읽고, 그 코드가 호출하는 다음 부분으로 이동**한다. 같은 파일을 다시 열 때는 앞에서 익힌 내용을 바탕으로 더 깊이 들어간다.

**분석 기준**

| 항목 | 범위 |
|---|---|
| 분석일 | 2026-10-20, Asia/Seoul |
| 기준 Git 커밋 | `80fc75c1898f6f17d43d3948a9d0a86d78b1b017` |
| 시작 작업 트리 | `git status --short` 출력 없음. 추적 대상의 미커밋 변경 없음 |
| 실제 분석 대상 | 위 커밋의 현행 Python·HTML·CSS·JavaScript, 의존성 선언, 설정, 테스트, README/NEXTSTEP 및 검증 기록 |
| 변경 범위 | 이 책 `MANUAL.md` 하나. 소스·기존 문서·운영 파일은 변경하지 않는다 |
| 제외한 자료 | 운영 DB 내용, 사용자 영상·자막, 실제 CSV 사전 내용, 모델 가중치. `docs/history/MANUAL.md`는 읽거나 근거로 사용하지 않았다 |
| 검증의 의미 | 코드로 확인한 구현, 이 작업에서 실행한 검사, 과거 기록, 미검증을 구분한다. 목표 Rocky Linux·Chrome 94·전체 폐쇄망 운영 판정은 기존 최신 감사의 **NO-GO**를 유지한다 |

기술을 왜 선택했는지 작성자의 직접 근거가 없는 경우에는 **설계 해석**이라고 표시한다. “가능하다”는 코드 경로가 있다는 뜻이며 실제 배포 환경에서 모두 검증됐다는 뜻은 아니다. 현재 설치 환경과 과거 시험 환경도 서로 바꾸어 해석하지 않는다.

## 이 책을 읽는 방법

VS Code에서 프로젝트 폴더를 연다. 장마다 `Ctrl+P`로 안내한 경로를 입력하고, 열린 파일에서 `Ctrl+F`로 **검색어를 그대로** 찾는다. 같은 이름의 Python·JavaScript 함수가 있으면 반드시 경로부터 확인한다. 줄 번호는 수정에 따라 바뀌므로 이 책은 함수명·선언문을 탐색 기준으로 쓴다. 함수 정의를 찾은 뒤 호출 위치로 돌아오는 것을 한 번의 독서 단위로 삼는다.

발췌 코드는 현행 파일의 연속된 짧은 부분이다. 긴 JavaScript 한 줄 전체를 싣기보다 해당 줄 안의 표현을 발췌하기도 한다. “학습용 데이터”와 “설명용 호출”은 실제 사용자 자료나 원문 코드가 아니다. 코드 블록을 읽는 것만으로 실행되지는 않는다. 파일에 붙여 넣을 필요도 없다.

**실습 안전 기준:** 별도 표시가 없는 실습은 파일 검색·읽기·종이에 값 추적만 한다. 운영 화면의 시작·저장·중지·초기화 버튼을 누르지 않는다. 서버 기동은 DB 생성·마이그레이션·복구·임시 ZIP 정리를 수반한다. 실행 실습은 2장의 독립 작업 루트를 먼저 준비하고, 모델 추론·FFmpeg·사전 쓰기는 해당 장의 추가 조건을 확인한다. 이 책을 읽기 위해 실제 영상을 처리할 필요는 없다.

처음에는 `함수`, `객체` 같은 단어가 낯설어도 괜찮다. 2장에서 Python 함수와 객체를, 3장에서 HTML/CSS를, 4~5장에서 JavaScript와 비동기를 실제 사용 순간에 배운다. 아래 구조도 속 상자 이름은 앞으로 만날 장소를 알려주는 지도다.

## 목차와 학습 여정

| 부 | 장과 이동 순서 |
|---|---|
| 제1부 · 프로그램의 입구 | [1. 프로젝트 이해](#ch01) → [2. 환경과 서버 시작](#ch02) → [3. 화면과 정적 파일](#ch03) |
| 제2부 · 브라우저에서 서버로 | [4. 이벤트와 상태](#ch04) → [5. HTTP와 FastAPI](#ch05) → [6. 업로드와 작업 등록](#ch06) |
| 제3부 · AI 처리 | [7. 시작 요청과 Worker](#ch07) → [8. 음성 처리와 FFmpeg](#ch08) → [9. Whisper 추론](#ch09) → [10. 세그먼트 가공](#ch10) |
| 제4부 · 지속성과 복구 | [11. SQLite 저장](#ch11) → [12. 상태와 SSE](#ch12) → [13. 중지·체크포인트·재개](#ch13) |
| 제5부 · 사람이 완성하는 결과 | [14. 표시·편집·사용자 사전](#ch14) → [15. 자막·MP4·ZIP 다운로드](#ch15) → [16. 초기화와 실패 복구](#ch16) |
| 제6부 · 전체 연결과 운영 | [17. 처음부터 끝까지 추적](#ch17) → [18. 오류·성능·보안](#ch18) → [19. 테스트와 배포](#ch19) → [20. 설계와 Q&A](#ch20) |
| 찾아보기 | [파일·함수 색인](#index) · [검증 기록](#validation) |

예상 시간은 코드를 처음 읽는 사람의 탐색·문제 풀이를 포함한 대략값이다. 환경 설치와 모델 준비 시간은 포함하지 않는다. 선수 학습을 지켰다면 어려운 장을 나누어 읽어도 흐름을 이어갈 수 있다.

---

<a id="ch01"></a>
## 1장. 방울자막이라는 웹 프로그램 이해하기

**학습 목표:** 사용자가 하는 일과 각 구성 요소의 책임을 구별한다. **선수 학습:** 없음. **난이도·시간:** 입문, 35~50분. **열 파일 순서:** [README.md](README.md) → [backend/requirements.txt](backend/requirements.txt) → [backend/app/main.py](backend/app/main.py). **도달점:** “화면에 보이는 파일”과 “작업을 수행하는 코드”, “저장된 자료”를 혼동하지 않는다.

### 개념부터: 한 프로그램 안의 여러 역할

방울자막은 영상을 서버로 복사하고, 한국어 음성을 글과 시각 정보로 바꾸고, 사람이 그 결과를 고쳐 내려받는 프로그램이다. 브라우저는 화면을 그리고 사용자의 입력을 받는다. 백엔드는 요청을 검증하고 처리 순서를 정한다. AI 모델은 음성에서 문구와 시각을 추정한다. DB는 작업·결과·수정 이력을 기억한다. 파일 저장소에는 영상과 임시 음성, MP4 같은 큰 파일을 둔다.

**프론트엔드**는 사용자가 조작하는 부분, **백엔드**는 요청을 받아 데이터를 처리하는 부분이다. 같은 PC에서 실행하더라도 서로 HTTP라는 통신 규칙으로 이야기한다. 브라우저가 Python 함수를 직접 호출하는 것은 아니다. **로컬 추론**은 준비된 모델을 이 PC의 CPU에서 실행한다는 뜻이다. 외부 생성형 AI API에 영상을 보내는 호출은 현재 서비스 흐름에 없다.

**실습 1-1. 기능과 구현의 입구를 구별하기**

<!-- 탐색: README.md | ## 1. 기능과 사용 흐름 -->
<!-- 탐색: backend/requirements.txt | faster-whisper== -->
<!-- 탐색: backend/app/main.py | app = create_app() -->

1. `Ctrl+P` → `README.md`, `Ctrl+F` → `## 1. 기능과 사용 흐름`. 등록·생성·검수·저장을 순서대로 읽는다. 최신 감사 상태와 기능 목록을 구별한다.
2. [requirements.txt](backend/requirements.txt)에서 `faster-whisper==`를 찾는다. 이것은 설치할 패키지의 이름과 버전을 적은 선언이다. 아직 실행 순서는 알 수 없다.
3. [main.py](backend/app/main.py) 끝의 `app = create_app()`를 찾는다. 여기서 만든 `app`이 웹 서버에 전달된다. 정의 위치 `def create_app(`로 이동해 “누가 누구를 만드는가”만 본다. 세부 내용은 다음 장에서 읽는다.
4. 관찰: README는 사용 설명, requirements는 환경 선언, main은 실행 코드다. 다음 파일은 [config.py](backend/app/config.py)다. 앱이 사용할 경로와 제한을 알아야 서버 시작을 읽을 수 있기 때문이다.

### 전체 지도

```mermaid
flowchart LR
    B[브라우저 HTML CSS JavaScript] -->|HTTP 요청| A[FastAPI main.py]
    A --> S[Store]
    S --> D[(SQLite)]
    A -->|batch 또는 render| Q[Worker Queue]
    Q --> W[단일 Worker 스레드]
    W --> C[Checkpoints 음성 디코딩 VAD]
    C --> M[faster-whisper CPU int8]
    M --> C
    C --> W
    W --> S
    A --> Z[BatchDownloads ZIP 스레드]
    Z -->|MP4 필요 시 요청| Q
    W --> F[FFmpeg MP4 렌더]
    F --> O[outputs 파일]
    A -->|상태 snapshot SSE| B
    S -->|저장본 자막| A
```

Queue는 할 일을 기다리게 하는 줄이고, 스레드는 프로세스 안에서 실행 흐름을 맡는 단위다. 지금은 “긴 AI 작업이 HTTP 응답을 기다리게 하지 않도록 별도 실행 흐름에 넘긴다” 정도로 이해한다. 자세한 동시성은 7장에서 배운다. ZIP 준비용 스레드가 따로 있지만 AI와 MP4 렌더는 같은 Worker 줄을 사용한다.

**실습 1-2. 지도에 실제 디렉터리 붙이기**

<!-- 탐색: backend/app/main.py | from .worker import Worker -->
<!-- 탐색: backend/app/config.py | def uploads(self): -->

`main.py`에서 `from .worker import Worker`, `from .store import`를 찾는다. import는 다른 파일의 이름을 가져오는 문법이다. `.worker`의 점은 현재 패키지를 기준으로 `worker.py`를 찾는다는 뜻이다. 이어 `config.py`의 `def uploads(self):`와 이웃 `data`, `outputs`를 읽고 다음 표에 대응시킨다. 탐색만으로 디렉터리 내용은 열 필요가 없다.

<!-- 발췌: backend/app/main.py -->
```python
from .worker import Worker
from .batch_download import BatchDownloads
```

두 줄은 다른 파일의 클래스 이름을 이 모듈에서 사용할 수 있게 가져온다. 아직 Worker를 만들거나 실행하는 호출은 아니다. 다음 장에서는 이름 뒤에 괄호를 붙여 객체를 생성하는 위치까지 이동한다.

| 장소 | 기본 역할 | 읽을 때 주의할 차이 |
|---|---|---|
| `frontend/` | HTML·CSS·JS·로컬 폰트·그림 | 화면 자체이며 사용자 영상 저장 장소가 아니다 |
| `backend/app/` | API·AI 제어·저장 로직 | 모델 가중치 자체가 아니다 |
| `data/workspace.sqlite3` | 작업과 자막 DB | `Settings.root`를 바꾸면 다른 위치를 쓴다 |
| `uploads/` | 서버에 복사한 입력 영상 | 사용자 PC 원본 파일과 다른 복사본 |
| `data/checkpoints/` | 재개용 음성 배열 | 최종 자막과 다른 중간 자료 |
| `outputs/` | 렌더·메타데이터·임시 ZIP | 일반 자막 다운로드는 DB에서 직렬화할 수 있다 |
| `models/`, `tools/ffmpeg/` | 별도 준비하는 모델·도구 | Git clone만으로 모두 생기지 않는다 |

### 흐름 연결과 이해도 점검

현재 위치는 전체 지도다. `main.py`를 수정하면 요청 처리에, `worker.py`를 수정하면 추론·렌더 순서에, 프론트엔드를 수정하면 표시·입력에 영향을 준다. 아직 모델을 실행하지 않았으므로 인식 정확도를 확인한 단계는 아니다.

**문제**

1. 업로드한 영상과 작업 상태를 모두 SQLite 안에 넣는가?
2. 패키지 이름이 requirements에 있으면 앱 시작 시 무조건 모델을 읽는가?

**장 정리:** 확인한 이름은 `create_app`, `Settings.uploads`, `Worker`, `Store`다. 구성 요소가 분리되어 있고 API가 연결한다는 것이 핵심이다.

**정답·해설**

1. 아니다. 영상은 파일, 작업 상태·경로·자막은 DB에 저장한다. 파일과 DB를 함께 보존해야 전체 작업을 복구할 수 있다.
2. 아니다. 의존성 선언과 실행은 다르다. 실제 모델 로딩은 생성 작업을 받은 `Worker.load_model()`에서 일어난다. 다음 장에서는 그보다 앞선 서버 초기화부터 배운다.

---

<a id="ch02"></a>
## 2장. 개발 환경과 서버가 시작되는 과정

**학습 목표:** 실행 명령을 Python 모듈과 앱 생성·초기화로 연결한다. **선수 학습:** 1장 구성 지도. **난이도·시간:** 입문~중급, 70~100분. **열 파일 순서:** [requirements.txt](backend/requirements.txt) → [config.py](backend/app/config.py) → [main.py](backend/app/main.py) → [worker.py](backend/app/worker.py). **도달점:** 서버를 띄우는 것과 AI 추론을 시작하는 것의 차이를 설명한다.

### Python 환경, 함수, 객체

Python 인터프리터는 `.py` 코드를 실행하는 프로그램이다. 가상환경은 프로젝트별 패키지를 묶어 놓는 장소다. 이 PC의 기본 `python`과 Miniforge `subtitle-ai`의 Python은 다를 수 있다. `.vscode/settings.json`은 Conda 환경 관리 방식을 지정하지만 실행 파일 하나를 고정하지 않는다. 실제 경로를 확인해야 “설치했는데 import가 안 되는” 이유를 찾을 수 있다.

함수는 이름을 붙인 작업 묶음이다. `def create_app(settings=None, model_factory=None):`가 정의이고 `create_app()`가 호출이다. 괄호 안 매개변수는 입력을 받으며 `return app`이 결과를 돌려준다. `None`은 값이 없다는 Python 값이다.

클래스는 객체를 만드는 정의다. `Settings()`로 설정 객체를 만든다. 객체의 메서드는 그 객체에 속한 함수이며 `self`는 현재 객체다. `@dataclass`는 설정값을 생성자 인수로 받는 등의 반복 코드를 만들어 준다. `@property`가 붙은 `data`는 호출자가 `settings.data`처럼 속성으로 읽는다. `Path`는 경로를 다루는 객체이고 `/`로 하위 경로를 합친다.

**실습 2-1. 실행 명령에서 설정까지 따라가기**

<!-- 탐색: backend/app/main.py | def create_app(settings=None, model_factory=None): -->
<!-- 탐색: backend/app/config.py | class Settings: -->
<!-- 탐색: backend/app/config.py | ROOT = -->

`Ctrl+P` → `backend/app/main.py`, `Ctrl+F` → `def create_app(settings=None, model_factory=None):`. 첫 줄 `settings = settings or Settings()`를 읽는다. 입력 설정이 있으면 사용하고, 없으면 기본 객체를 만든다. `model_factory`는 테스트에서 모델 대역을 주입하는 입력이다. 평상시에는 `None`이다.

다음 [config.py](backend/app/config.py)의 `ROOT =`와 `class Settings:`를 읽는다. 실제 발췌:

<!-- 발췌: backend/app/config.py -->
```python
ROOT = Path(__file__).resolve().parents[2]
```

`__file__`은 이 Python 파일의 위치, `resolve()`는 절대 경로 해석, `parents[2]`는 프로젝트 루트다. 실행한 터미널 위치와 별개로 소스 위치를 기준으로 삼는다. `Settings.root`는 `SUBTITLE_WORKSPACE_ROOT`로 바꿀 수 있지만 정적 파일 루트는 `main.py`에서 소스 기준으로 찾는다. 데이터 루트를 바꿔도 HTML이 그곳으로 이동하지 않는 이유다.

### 실행 명령을 해석하기

다음은 **준비된 환경에서만** 사용하는 명령의 구조다. 이 책의 문서 작성 과정에서는 서버를 기동하지 않는다.

```powershell
& 'C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe' -B -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

`&`는 PowerShell에서 경로의 프로그램을 실행한다. `-B`는 `.pyc` 생성을 막는다. `-m uvicorn`은 선택한 Python 환경의 Uvicorn을 실행한다. Uvicorn은 HTTP 연결을 받아 Python 웹 앱으로 넘기는 ASGI 서버다. FastAPI는 그 요청의 경로·입력 검증·응답을 구성한다. `backend.app.main:app`에서 점 앞은 패키지 경로, 콜론 뒤는 모듈 안의 객체 이름이다. `--host 127.0.0.1`은 같은 PC의 IPv4 loopback 접속, `--port 8000`은 접속 번호다. `--workers 1`은 이 프로젝트의 단일 소유 Worker·DB 잠금 구조와 맞춘다.

모듈을 import할 때 `app = create_app()`가 실행되어 라우트가 등록된다. 본격적인 디렉터리·DB·Worker 준비는 서버가 lifespan을 시작할 때 일어난다. 단순 import와 실제 서비스 시작을 구별하자.

**실습 2-2. 초기화와 종료의 짝 읽기**

<!-- 탐색: backend/app/main.py | async def lifespan(app): -->
<!-- 탐색: backend/app/worker.py | def start(self): -->
<!-- 탐색: backend/app/worker.py | def close(self): -->

`main.py`의 `async def lifespan(app):`부터 `yield`, `finally`까지 읽는다. 이어 `worker.py`의 `def start(self):`, `def close(self):`로 이동한다. 메서드 정의를 읽었으면 main의 `worker.start()` 호출로 돌아온다.

<!-- 발췌: backend/app/main.py -->
```python
store = Store(settings.data / 'workspace.sqlite3')
from .reset_jobs import ResetJobs
resetter = ResetJobs(store,settings)
resetter.recover()
store.recover()
worker = Worker(store, settings, model_factory)
```

`store`는 DB 접근 객체, `resetter`는 중간에 끝나지 못한 초기화를 복구할 객체다. 초기화 복구를 먼저 수행하고 일반 작업 복구를 수행한다. 그 뒤 Worker를 만들고 `app.state`에 연결해 요청 함수가 재사용한다. `app.state.ffmpeg`는 FFmpeg 필터 확인 결과다. `worker.start()`가 전용 스레드를 띄우지만 아직 생성할 작업이 없으므로 대기한다. `BatchDownloads`는 ZIP 준비 스레드를 별도로 시작한다.

`yield` 앞은 서비스 시작, 뒤 `finally`는 종료 처리다. `async def`는 기다리는 동안 다른 비동기 작업에 실행 기회를 줄 수 있는 함수다. `await asyncio.to_thread(...)`는 블로킹 작업을 다른 스레드에 맡기고 그 완료를 기다린다. `asynccontextmanager`는 이러한 시작·종료 쌍을 하나의 생명주기로 묶는다.

첫 번째 서버는 `data/instance.lock`에 OS 잠금을 유지한다. Windows는 `msvcrt`, 그 외는 `fcntl`을 사용한다. 같은 데이터 루트를 사용하는 두 번째 프로세스는 초기화에 실패한다. 종료할 때 ZIP 처리기를 닫고 Worker 종료를 기다린 다음 잠금을 푼다. Worker의 `thread.join()`에는 고정 제한 시간이 없어서 진행 중 네이티브 추론이 반환하지 않으면 종료가 지연될 수 있다. 모델 로딩 성공까지 보장하는 초기화는 아니다.

### 설정을 읽는 순서와 실행 준비

| 설정 | 기본값·효과 | 코드에서 확인할 곳 |
|---|---|---|
| `SUBTITLE_WORKSPACE_ROOT` | 기본 소스 루트, data/uploads/outputs 기준 | `Settings.root`, `data`, `uploads`, `outputs` |
| `SUBTITLE_CPU_THREADS` | 4, 모델 CPU 스레드 입력 | `Settings.cpu_threads`, `Worker.load_model` |
| `SUBTITLE_MAX_FILE_MB`, `SUBTITLE_MAX_FILES` | 2048MiB, 작업당 200개 | 업로드와 `Store.register` |
| `SUBTITLE_UPLOAD_MAX_MB`, `SUBTITLE_UPLOAD_RESERVE_MB` | 요청 8192MiB, 여유 512MiB | `UploadGuard`, `uploads` |
| `SUBTITLE_BATCH_MAX_MB`, `SUBTITLE_BATCH_RESERVE_MB` | MP4/ZIP 10240MiB, 여유 512MiB | `Worker.render`, `BatchDownloads` |
| `SUBTITLE_BATCH_TTL_SECONDS` | 준비 ZIP 3600초 | `BatchDownloads.cleanup` |
| `SUBTITLE_ROOT_PATH`, `SUBTITLE_ALLOWED_HOSTS` | URL prefix 없음, 로컬 Host 목록 | `create_app`, `guard` |
| `SUBTITLE_MODEL_SMALL`, `SUBTITLE_MODEL_MEDIUM`, `SUBTITLE_MODEL_LARGE_V3`, `SUBTITLE_MODEL_TURBO` | 로컬 모델 override | `Settings.model_path` |
| `HF_HUB_CACHE` | Hugging Face 캐시 탐색 위치 | `Settings.model_path` |
| `SUBTITLE_FFMPEG` | 명시 FFmpeg 실행 파일 | `Settings.ffmpeg` |
| `SUBTITLE_TERM_DICTIONARY` | 없으면 소스 아래 CSV | `create_app`, `TermDictionary` |

이름에 MB가 있지만 계산은 `1024 * 1024`이므로 MiB다. `.env` 자동 로더는 없다. 환경변수는 실행 전에 지정한다. 수치 필드의 기본값 중 다수는 클래스 정의 시 `int(os.getenv(...))`로 평가되므로 잘못된 문자열은 import 단계부터 실패할 수 있다. 실행 중 변수만 바꿔 이미 떠 있는 서버의 설정이 바뀐다고 기대하지 않는다.

선택적인 실행 실습은 **운영 서버와 다른 포트**, **존재하지 않던 별도 연습 디렉터리**를 `SUBTITLE_WORKSPACE_ROOT`로 지정하고 수행한다. 이 변수는 DB·업로드·출력만 격리한다. CSV는 별도 `SUBTITLE_TERM_DICTIONARY`로 빈 예제 복사본을 지정해야 사전 등록도 격리된다. 모델은 공유 읽기 경로를 탐색할 수 있다. 새 루트에도 SQLite 생성·instance lock·종료 복구가 발생한다. 준비가 없다면 명령을 실행하지 않고 각 인수가 어디로 전달되는지만 적는다.

Windows CMD는 `set NAME=value`, PowerShell은 `$env:NAME='value'`, Linux 셸은 `export NAME=value`를 사용한다. Linux에는 Windows용 FFmpeg `.exe`나 Conda 환경 디렉터리를 그대로 복사하지 않는다. 구체적인 이식 제한은 19장에서 다룬다.

**문제**

1. Uvicorn의 `app`은 어느 줄에서 만들어지는가? DB도 그 줄에서 즉시 복구되는가?
2. 다른 포트로 서버를 띄우면 같은 DB를 동시에 사용할 수 있는가?
3. `settings.data`와 `settings.model_path('small')`의 문법 차이는 무엇인가?

**장 정리:** `Settings`, `create_app`, `lifespan`, `Worker.start/close`를 확인했다. 현재 위치는 요청을 받을 준비까지다. 경로 설정과 객체 생성, OS 잠금, 종료 순서가 함께 서버 생명주기를 만든다.

**정답·해설**

1. main 끝 `app = create_app()`다. DB 복구는 lifespan 진입 때 수행된다.
2. 안 된다. 잠금은 포트가 아니라 데이터 루트의 `instance.lock`에 걸린다.
3. `data`는 property여서 속성처럼 읽고, `model_path`는 모델 이름을 입력하는 메서드 호출이다. 다음 장은 준비된 서버가 브라우저에 무엇을 보내는지 확인한다.

---

<a id="ch03"></a>
## 3장. HTML과 CSS가 화면이 되는 과정

**학습 목표:** 첫 페이지 응답에서 HTML·CSS·스크립트·아이콘의 연결을 찾는다. **선수 학습:** 2장 앱 초기화. **난이도·시간:** 입문, 70~90분. **열 파일 순서:** [main.py](backend/app/main.py) → [index.html](frontend/index.html) → [tokens.css](frontend/tokens.css) → [style.css](frontend/style.css) → [workspace-controls.css](frontend/workspace-controls.css) → [subtitle-workspace.css](frontend/subtitle-workspace.css). **도달점:** 화면의 요소와 그 요소를 꾸미고 동작시키는 파일을 찾는다.

### 화면을 만드는 세 가지 언어

HTML은 제목·버튼·목록 같은 문서 구조를 표현한다. `<button id="start">`에서 `button`은 요소, `id`는 그 요소의 고유한 이름이다. CSS는 요소의 색·배치·크기를 지정한다. `.workspace`는 class가 workspace인 요소를 선택하고 `#start`는 id가 start인 요소를 선택한다. JavaScript는 클릭을 처리하고 문서 내용을 바꾼다. 브라우저가 HTML을 읽어 만든 요소들의 트리가 **DOM**이다. 다음 장에서 JavaScript가 DOM을 찾고 바꾸는 코드를 읽는다.

**실습 3-1. 첫 응답에서 실제 화면 파일로 이동하기**

<!-- 탐색: backend/app/main.py | def index(request: Request): -->
<!-- 탐색: backend/app/main.py | app.mount('/assets' -->
<!-- 탐색: frontend/index.html | <base href="/"> -->
<!-- 탐색: frontend/index.html | id="start" -->

`Ctrl+P` → `backend/app/main.py`, `Ctrl+F` → `def index(request: Request):`. 데코레이터 `@app.get('/')`는 `/`의 GET 요청을 이 함수로 연결한다. 다음 발췌를 읽고 [index.html](frontend/index.html)의 `<base href="/">`로 이동한다.

<!-- 발췌: backend/app/main.py -->
```python
document = (Path(__file__).resolve().parents[2] / 'frontend/index.html').read_text(encoding='utf-8')
return HTMLResponse(document.replace('<base href="/">', f'<base href="{base}">'),
                    headers={'Cache-Control': 'no-store'})
```

`document`는 HTML 전체 문자열이다. `base`는 신뢰하는 ASGI prefix를 URL 인코딩하고 HTML escape한 값이다. `/subtitle` 아래 배포하면 상대 자산 URL이 `/subtitle/assets/...`를 가리키게 바꾼다. `HTMLResponse`는 문자열을 HTML 응답으로 만든다. 서버가 HTML을 이미지로 그려 보내는 것이 아니다.

같은 main의 `app.mount('/assets'`를 찾는다. `LocalStaticFiles`가 `frontend/` 파일을 제공한다. 따라서 `assets/style.css`는 실제 `frontend/style.css`다. HTML은 no-store, 정적 파일은 no-cache로 재검증한다. no-cache는 저장 자체를 전면 금지하는 뜻이 아니다. 파일 MIME은 CSS·JS·WOFF2·PNG·SVG 확장자에 맞춰 명시한다. 파일 접근 오류는 정상 화면 렌더와 별개로 브라우저 Network에서 관찰할 수 있다.

HTML에서 `id="start"`를 검색해 버튼과 시작 시 `disabled`를 확인한다. `<input type="file" hidden>`은 화면에서는 숨기되 파일 선택용으로 사용한다. `webkitdirectory`는 폴더 선택 결과의 상대 경로를 얻는 브라우저 기능이다. `<video>`는 원본 미디어를 재생하고 `<progress>`는 진행값을 표시한다. 같은 파일의 `role`, `aria-label`, `aria-expanded`는 보조기술에 의미·상태를 전달한다. 글자가 바뀌어도 접근성 상태를 같이 갱신해야 한다.

### 스크립트의 순서도 의존 관계다

<!-- 발췌: frontend/index.html -->
```html
<script src="assets/quality-analysis.js" defer></script>
<script src="assets/segment-editor.js" defer></script>
```

`src`는 코드 파일 주소다. `defer`가 붙은 외부 일반 스크립트는 HTML 파싱을 마친 뒤 문서에 나타난 순서로 실행된다. `quality-analysis.js`가 제공하는 `SubtitleQuality`는 뒤의 편집기가 사용한다. `video-review.js`·`progress-status.js`는 app보다 앞에서 객체를 준비하고, 실제로 `state`를 읽는 함수 호출은 app 초기화와 렌더에서 일어난다. 파일을 먼저 읽었다고 모든 내부 함수가 즉시 실행되는 것은 아니다.

HTML에는 `quality-review.js`를 로딩하는 script가 없다. 파일이 남아 있다는 이유로 현재 화면의 활성 기능이라고 설명하면 안 된다. 현재 상단 검토 도구 버튼은 `data-review-tool="text"`인 TXT 원문이다. 품질 후보 계산은 `quality-analysis.js`를 통해 편집기에서 쓰인다.

**실습 3-2. 같은 요소의 스타일이 여러 파일에서 정해지는 이유 찾기**

<!-- 탐색: frontend/tokens.css | :root -->
<!-- 탐색: frontend/style.css | .workspace -->
<!-- 탐색: frontend/workspace-controls.css | .setup -->
<!-- 탐색: frontend/subtitle-workspace.css | .segment -->
<!-- 탐색: frontend/review-tools.css | .popover-fallback -->

순서대로 파일을 열고 검색한다. `tokens.css`의 `:root`는 전역 CSS 변수의 정의 장소다. `var(--color-primary)`는 이름으로 색을 참조한다. `style.css`의 `.workspace`와 `.segment`에서 Grid를 찾고, `workspace-controls.css`와 `subtitle-workspace.css`에서 같은 선택자의 보완 규칙을 읽는다.

Grid는 행·열을 함께 나누는 배치이고 Flexbox는 주로 한 방향의 요소 정렬에 사용된다. `minmax(0,1fr)`는 남은 공간을 나누되 긴 내용이 열의 최소 너비를 밀어내지 않도록 한다. `min-width:0`, `overflow`, `min-height`는 자막 목록이 패널 안에서 스크롤되게 하는 조건이다. CSS는 여러 규칙을 선택자 우선순위와 로딩 순서 등으로 합친다. 뒤 파일이 앞 파일 모든 속성을 지우는 것은 아니다.

15개 로딩 CSS의 나머지도 역할별로 열린 탭에서 한 번씩 확인한다: [portal.css](frontend/portal.css)의 `.interval-controls`, [typography.css](frontend/typography.css)의 `button, input, textarea, select`, [header.css](frontend/header.css)의 `.brand-character`, [video-review.css](frontend/video-review.css)의 `.review-player`, [progress-status.css](frontend/progress-status.css)의 `.processing-stage`, [quality-review.css](frontend/quality-review.css)의 `.quality`, [segment-editor.css](frontend/segment-editor.css)의 `.segment-actions`, [korean-review.css](frontend/korean-review.css)의 `.review-editor`, [dictionary-learning.css](frontend/dictionary-learning.css)의 `.learning`, [batch-download.css](frontend/batch-download.css)의 `.batch`. 부분 문자열로 관련 선택자 묶음을 읽으면 된다. 역할은 각각 색·일반 보완, 글꼴, 헤더, 영상, 진행, 품질 표시 보존 규칙, 구조 편집, 사전 밑줄, 등록 패널, ZIP UI다. 실제 미사용 선택자도 있으므로 HTML·JS 사용처와 함께 판단한다.

`review-tools.css`의 `.popover-fallback`은 Popover API가 없는 환경의 표시 규칙이다. `vh` 다음 `dvh`를 쓰는 부분은 기존 높이 단위를 먼저 제공하는 방식이다. 정확한 Chrome 94 엔진 시험은 별개로 미검증이다.

### SVG와 그림을 따라가며 화면을 읽기

`index.html`의 `<symbol id="i-play"`와 `<use href="#i-play"/>`를 찾는다. symbol은 재사용 가능한 SVG 도형 정의, use는 그 정의의 사용이다. 아이콘을 위해 외부 서버에 요청하지 않는다. `frontend/images/`의 PNG와 `fonts/pretendard/`의 WOFF2는 별도 로컬 자산이며 폰트 라이선스도 함께 있다. HTML에 등장하지 않는 보존 그림을 현재 표시 그림으로 단정하지 않는다.

이 장의 입력은 GET `/`, 출력은 HTML과 정적 자산이다. DB나 영상 내용은 이 응답 자체에 삽입되지 않는다. 실제 작업 정보는 다음 장의 JavaScript 초기화가 API로 가져온다. 스타일 수정은 배치·스크롤·강조와 검사 스크립트의 기대 화면에 영향을 주고, id 변경은 JavaScript 연결까지 끊을 수 있다.

**문제**

1. `/assets/app.js`는 디스크의 어느 파일인가?
2. HTML의 시작 버튼을 보았는데 모델 버튼이 비어 있다. 무엇이 나중에 채우는가?
3. `quality-review.js`가 저장소에 있으면 현재 페이지에서 실행된다고 볼 수 있는가?

**장 정리:** `index`, `LocalStaticFiles.get_response`, HTML 요소와 CSS 선택자를 확인했다. 현재 위치는 정적 화면과 스크립트 로딩까지다. 관련 검사는 [test_static_assets.py](tests/test_static_assets.py)의 MIME·prefix·대소문자·높이 fallback 검사다.

**정답·해설**

1. `frontend/app.js`다. `/assets` mount가 frontend 디렉터리에 연결된다.
2. 다음 장의 `init()`이 config의 모델 정보를 받아 버튼을 생성한다.
3. 아니다. 현행 HTML의 script 연결과 실제 호출을 확인해야 한다. 다음 장은 정적 버튼에 동작을 연결한다.

---

<a id="ch04"></a>
## 4장. 버튼 클릭, JavaScript 함수, 브라우저 상태

**학습 목표:** DOM 요소 찾기 → 이벤트 등록 → 함수 호출 → 상태 변경 → 다시 그리기를 연결한다. **선수 학습:** 3장 요소와 id. **난이도·시간:** 입문~중급, 75~100분. **열 파일 순서:** [index.html](frontend/index.html) → [app.js](frontend/app.js) → [brand-easter-egg.js](frontend/brand-easter-egg.js). **도달점:** 버튼 하나의 실제 시작 함수를 직접 찾는다.

### 변수와 상태가 필요한 이유

변수는 값을 이름으로 다시 찾기 위한 저장 자리다. `const`는 그 변수에 다른 값을 다시 대입하지 않는 선언이고 `let`은 재대입할 수 있는 선언이다. `const state = {...}`여도 객체 내부 속성은 바꿀 수 있다. 객체는 관련 값을 이름표와 함께 묶고 배열은 순서 있는 목록을 담는다. `state.batch`는 현재 작업 묶음, `state.selected`는 선택 영상 ID, `state.result`는 조회한 자막 결과, `state.draft`는 아직 저장하지 않은 문구를 담는 Map이다. Map은 키로 값을 찾는 자료구조이며 여기서는 자막 ID가 키다.

<!-- 발췌: frontend/app.js -->
```javascript
const $ = id => document.getElementById(id);
```

`id => ...`는 매개변수 하나를 받는 화살표 함수다. `$`라는 짧은 이름으로 DOM 요소를 찾는다. `$`는 외부 라이브러리가 아니다. `$('start')`는 HTML의 `id="start"` 요소를 반환한다. 없는 id라면 `null`이고 그 상태에서 `.onclick`을 설정하면 오류가 난다. HTML과 JS 이름을 함께 변경해야 하는 이유다.

**실습 4-1. 시작 버튼의 정의와 호출을 양쪽에서 찾기**

<!-- 탐색: frontend/index.html | id="start" -->
<!-- 탐색: frontend/app.js | $('start').onclick=start; -->
<!-- 탐색: frontend/app.js | async function start() -->

1. HTML의 시작 버튼을 찾고 `app.js`의 `$('start').onclick=start;`로 이동한다. `onclick`은 클릭 때 실행할 함수를 지정하는 속성이다. 이 줄은 함수를 **등록**하며 그 순간 `start()`를 실행하지 않는다.
2. 같은 파일의 `async function start()` 정의를 찾는다. `state.busy`면 즉시 `return`한다. 중지 완료 작업이면 `restartGeneration()`으로 분기하고, 새 작업이면 선택한 분할값을 검증한다.
3. `state.busy=true` → `updateControls()` → API 요청 → `renderQueue()`·`renderProgress()` → `finally`에서 busy 해제를 순서대로 표시한다. API 세부 문법은 다음 장에서 읽는다.
4. 다음 파일은 [main.py](backend/app/main.py)의 `def start(batch_id: str, body: StartBody):`다. 지금은 서버 함수와 이름이 우연히 같지만 다른 언어·다른 실행 장소임을 확인하는 데 그친다.

`if`는 조건 분기, `return`은 함수 종료, `try/catch/finally`는 정상·오류·공통 정리 경로다. `catch(e)`에서는 `toast(e.message,true)`로 오류 안내를 표시한다. `finally`에서 버튼 상태를 복구하므로 요청 실패 후 busy 상태가 계속 남는 일을 줄인다. 다만 브라우저의 busy는 한 화면의 중복 입력만 막는다. 다른 탭·프로세스의 동시 요청은 서버가 따로 검증해야 한다.

### 화면을 바꾸는 것은 값 변경과 DOM 변경의 조합이다

`updateControls()`는 작업 상태·선택 모델·Worker 건강·편집 여부로 버튼의 `disabled`, `hidden`, 안내 문자열을 갱신한다. `renderQueue()`는 목록 요소를 다시 만들고, `renderResult()`는 자막 행을 만든다. `node(tag,className,text)`는 `document.createElement`로 요소를 만들고 `textContent`로 텍스트를 넣는다. 자막을 HTML 태그로 해석시키지 않는다는 의미가 있다.

`state.result?.job.state`에서 `?.`는 앞 값이 없으면 접근을 중단하는 선택적 연결이다. `value ?? fallback`은 null/undefined일 때 대체값을 쓴다. `===`는 자료형 변환 없이 비교하고 `!`는 논리 부정이다. 이런 표현이 버튼 조건에 자주 등장한다. 큰 한 줄을 읽을 때는 세미콜론마다 멈추어 “무슨 요소를 어떤 값으로 바꾸는가”를 적으면 된다.

**실습 4-2. 초기화와 간단한 이벤트를 실제로 구별하기**

<!-- 탐색: frontend/app.js | async function init() -->
<!-- 탐색: frontend/app.js | function selectModel(id) -->
<!-- 탐색: frontend/brand-easter-egg.js | character.addEventListener('click' -->

`app.js` 맨 끝 `init();`의 호출에서 `async function init()` 정의로 간다. config 조회 뒤 `document.createElement`를 감싼 `node()`로 모델 버튼을 만들고 `b.onclick=()=>selectModel(m.id)`를 연결한다. 버튼을 만들 때는 id가 아닌 `dataset.model`에 모델 ID를 넣는다. `selectModel(id)`는 `state.model`과 `aria-checked`를 바꾸며 여기서는 AI를 실행하지 않는다. `init()`은 이력 조회와 마지막 작업 선택, 미완료 렌더 상태 복원도 수행한다.

다음 [brand-easter-egg.js](frontend/brand-easter-egg.js)의 `character.addEventListener('click'`를 읽는다. 이 파일은 10초 안 10번 클릭을 모아 `playEasterEgg()`를 호출한다. `addEventListener`는 같은 요소에 이벤트 처리를 추가하는 또 다른 방식이다. CSS 클래스 `brand-character-dancing`을 추가하고 애니메이션 종료·취소 또는 3200ms fallback 후 제거한다. `Promise`는 나중에 끝날 작업의 완료를 표현하며 `await playEasterEgg()`가 끝나야 `playing`을 해제한다. 서버 요청과 영구 클릭 기록은 없다. 이 작은 코드로 함수·이벤트·클래스 변경을 안전하게 종이에 추적할 수 있다.

### 전체 흐름과 안전한 관찰

브라우저 로드 → `init()` → config → 모델 버튼 → 사용자 선택 → `selectModel()` → 시작 클릭 → `start()`다. 브라우저 state는 화면이 가진 임시 기억이다. `localStorage`에는 최근 batch/render/download의 식별자를 보관하지만 자막 DB 전체를 대신하지 않는다. 새로고침하면 서버 결과를 다시 읽는다.

실행 없이 “Small 클릭”을 가정해 `state.model`과 모델 버튼 `aria-checked`만 바뀌는 것을 적는다. “생성 시작” 때 변화와 비교하자. 관련 브라우저 검사는 [generation_control_browser.py](tests/generation_control_browser.py), [stability_browser.py](tests/stability_browser.py)다. 스크립트 실행은 별도 QA 환경에서만 한다.

**문제**

1. `onclick=start`와 `onclick=start()`의 차이는?
2. `state.busy`가 false이면 두 탭의 동시 저장까지 안전한가?
3. 모델 버튼을 클릭한 순간 모델 가중치를 읽는가?

**장 정리:** `init`, `$`, `node`, `selectModel`, `start`, `updateControls`, `playEasterEgg`를 확인했다. 현재 위치는 사용자 행동을 요청으로 바꾸기 직전이다.

**정답·해설**

1. 전자는 함수를 등록하고 후자는 지금 호출한 반환값을 대입한다. 이 코드에는 전자가 필요하다.
2. 아니다. busy는 화면마다 별도다. 서버의 revision과 트랜잭션은 11장에서 배운다.
3. 아니다. 선택값만 바뀐다. 다음 장에서 시작 요청의 HTTP 경계를 넘는다.

---

<a id="ch05"></a>
## 5장. HTTP 요청이 FastAPI 함수에 도착하기까지

**학습 목표:** JS의 요청 주소·메서드·본문을 Python의 경로·입력 모델·반환값과 대응시킨다. **선수 학습:** 4장 이벤트와 상태. **난이도·시간:** 중급 입구, 75~100분. **열 파일 순서:** [app.js](frontend/app.js) → [main.py](backend/app/main.py) → [store.py](backend/app/store.py). **도달점:** 한 번의 요청이 성공·입력 오류·업무 오류 중 어느 경로로 끝나는지 찾는다.

### 요청과 응답을 쉬운 말로 이해하기

HTTP는 브라우저가 주소와 작업 의도를 보내고 서버가 상태 번호와 내용을 돌려주는 규칙이다. GET은 조회에, POST는 작업 등록·명령에, PUT은 이 프로젝트에서 자막 저장에 쓰인다. HEAD는 본문 없이 미디어의 상태·헤더를 확인할 때 사용한다. 현재 제품 라우트에는 DELETE가 없다. 작업 초기화도 POST 명령이다.

JSON은 객체·배열·숫자·문자열 등을 문자열로 표현하는 교환 형식이다. JavaScript 객체를 그대로 네트워크로 넘기지 않으므로 `JSON.stringify`로 바꾸고 서버는 Python 객체로 해석한다. 응답의 `.json()`은 반대 방향이다. 동영상 바이트는 JSON에 넣지 않고 다음 장의 FormData로 전달한다.

**실습 5-1. fetch의 입력을 요청 모델과 맞추기**

<!-- 탐색: frontend/app.js | async function api(path,options={}) -->
<!-- 탐색: frontend/app.js | JSON.stringify({model:state.model -->
<!-- 탐색: backend/app/main.py | class StartBody(BaseModel): -->
<!-- 탐색: backend/app/main.py | @app.post('/api/batches/{batch_id}/start') -->

`Ctrl+P` → `frontend/app.js`, `Ctrl+F` → `async function api(path,options={})`. 다음 표현을 한 덩어리씩 읽는다.

<!-- 발췌: frontend/app.js -->
```javascript
const response=await fetch(appURL(path),{...options,headers});
```

`path`는 호출자가 전달한 API 경로, `options`는 method/body 등의 객체, `headers`는 토큰·내용 형식이다. `...options`는 속성을 펼쳐 새 객체에 복사한다. `appURL()`은 `document.baseURI` 기준으로 주소를 만들고 같은 origin인지 검사한다. prefix 배포가 가능한 이유가 3장의 base와 이어진다.

`fetch`는 Promise를 반환한다. `await`는 결과가 올 때 이어서 실행하되 브라우저 전체를 멈추지 않는다. HTTP 400/500 응답은 fetch 자체의 네트워크 예외와 다르므로 `response.ok`를 확인한다. 이 래퍼는 오류 JSON의 `detail`을 읽어 `Error`를 던지고 정상 응답은 `response.json()`으로 반환한다. HTML·파일 응답에는 이 JSON 전용 래퍼를 그대로 쓰지 않는다.

`start()`의 `JSON.stringify({model:state.model`을 찾고 Python [main.py](backend/app/main.py)의 `StartBody`로 이동한다.

<!-- 발췌: backend/app/main.py -->
```python
class StartBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    model: str
    interval_seconds: float | None = Field(default=None, ge=1, le=60, allow_inf_nan=False, strict=True)
    segmentation_mode: Literal['adaptive', 'sentence', 'auto', 'time'] | None = None
```

`BaseModel`은 Pydantic 입력 모델이다. `model: str`의 콜론은 타입 힌트로 문자열을 기대한다는 뜻이다. `float | None`은 실수 또는 없음, `Literal`은 열거한 값만 허용한다. `Field`는 범위·유한수·엄격한 형식 제약을 준다. `extra='forbid'`는 정의하지 않은 키를 거부한다. FastAPI가 이 검증을 통과시킨 뒤 `start(batch_id, body)`를 호출한다. `{batch_id}`는 URL에서, `body.model` 등은 JSON에서 온다. `segmentation_mode`와 시간의 논리적 조합은 저장 계층이 추가로 검사한다.

### 동기와 비동기는 처리 장소와 함께 읽는다

Python `def uploads(...)`, `def start(...)` 같은 동기 라우트는 FastAPI의 스레드풀에서 실행된다. `async def events(...)`는 비동기 스트림을 만든다. `async`를 붙인 것만으로 CPU 추론이 병렬화되지 않는다. 긴 추론은 별도 Worker에게 맡기고, 비동기 라우트에서 블로킹 DB·파일 작업은 `asyncio.to_thread`로 넘기는 곳이 있다. 이 책의 서로 다른 스레드들을 하나의 “비동기”라는 말로 뭉뚱그리지 말자.

**실습 5-2. 오류가 어디에서 응답으로 바뀌는지 찾기**

<!-- 탐색: backend/app/store.py | class DomainError(Exception): -->
<!-- 탐색: backend/app/main.py | async def domain_handler(request, exc): -->
<!-- 탐색: backend/app/main.py | async def guard(request, call_next): -->

먼저 `store.py`의 `DomainError`를 읽는다. 메시지와 HTTP status를 담는 프로젝트 예외다. `main.py`의 `domain_handler`는 이를 `{'detail': str(exc)}` JSON으로 바꾼다. `unexpected`는 일반 오류를 500으로 보내며 내부 경로·자막 내용을 그대로 응답하지 않는다. Pydantic 입력 검증의 422는 이 업무 예외와 다른 FastAPI 경로다. 브라우저 래퍼는 detail이 문자열이 아니면 일반 입력 안내를 표시한다.

같은 main의 `guard`는 변경 메서드에 대해 Origin과 `X-Workspace-Token`을 확인한다. `/api/config`에서 받은 실행 인스턴스 공용 토큰을 `api()`·업로드가 실어 보낸다. 다른 출처 또는 토큰 누락은 403이다. 이 토큰은 사용자별 로그인이나 작업 소유권이 아니다. `TrustedHostMiddleware`는 허용 Host를 제한하며 CSP는 브라우저가 불러올 수 있는 출처 등을 제한한다. 요청 전에 검사하는 미들웨어라는 개념을 여기서 익혀 두고 18장에서 한계를 읽는다.

### API를 읽을 때 사용할 지도

| 브라우저 행동 | 메서드·경로 | 서버 함수 → 다음 호출 |
|---|---|---|
| 첫 설정·기록 | GET `/api/config`, `/api/batches` | `config`, `batches` → 설정·`Store.batches` |
| 현재 작업 | GET `/api/batches/{batch_id}` | `batch` → `Store.batch` → `Worker.progress_snapshot` |
| 영상 등록 | POST `/api/uploads` | `uploads` → `probe`·`Store.register` |
| 생성 | POST `/api/batches/{batch_id}/start` | `start` → `Store.start`·`Worker.submit_batch` |
| 자막 조회·저장 | GET/PUT `/api/videos/{job_id}/subtitles` | `subtitles`/`save` → `Store.result`/`Store.save` |
| 초안 표시 | POST `/api/videos/{job_id}/preview` | `preview` → `Store.preview`·`export_text` |
| 저장본 받기 | GET `/api/videos/{job_id}/download` | `download` → `Store.result`·`export_text` |

나머지 경로는 관련 장에서 읽는다. `/docs`, `/redoc`, `/openapi.json`은 `FastAPI(...)`에서 꺼 두었다. 경로를 기억하지 못하면 main의 데코레이터와 입력 모델이 실제 근거다.

안전한 실습으로 `model='small', interval_seconds=null, segmentation_mode='auto'`라는 **학습용 JSON 값**을 종이에 적고 JS `state.model`부터 Python `body.model`까지 대응시킨다. 네트워크 요청은 보내지 않는다. 관련 검사는 [test_app.py](tests/test_app.py)의 시작·보안·입력 검사와 [test_security_integrity.py](tests/test_security_integrity.py)의 Origin·ID 검사다.

**문제**

1. fetch가 완료되었다면 HTTP 성공이라고 단정할 수 있는가?
2. `batch_id`와 `body.model`은 각각 어디에서 오는가?
3. 403, 409, 422는 모두 같은 오류인가?

**장 정리:** `api`, `appURL`, `StartBody`, `start`, `DomainError`, `domain_handler`, `guard`를 확인했다. 현재 위치는 브라우저 요청을 서버 함수로 연결한 지점이다.

**정답·해설**

1. 아니다. `response.ok`를 검사해야 한다. 네트워크 성공과 업무 성공은 다르다.
2. 전자는 URL 경로, 후자는 JSON 본문에서 온다.
3. 아니다. 여기서 403은 출처·토큰 거부, 409는 현재 상태·revision 등의 충돌, 422는 입력 스키마 검증 실패에 사용된다. 다음 장에서 실제 영상 데이터를 등록한다.

---

<a id="ch06"></a>
## 6장. 파일과 폴더 업로드에서 작업 등록까지

**학습 목표:** 파일 선택·전송·수신 제한·실제 미디어 검사·파일 저장·DB 등록을 구별한다. **선수 학습:** 5장 HTTP와 입력 검증. **난이도·시간:** 중급, 90~120분. **열 파일 순서:** [app.js](frontend/app.js) → [upload_guard.py](backend/app/upload_guard.py) → [main.py](backend/app/main.py) → [store.py](backend/app/store.py). **도달점:** 업로드가 추론을 자동 시작하지 않는 이유와 부분 거부·전체 실패의 차이를 설명한다.

### 파일을 보낸다는 것

파일 선택은 브라우저가 사용자가 고른 파일을 읽을 수 있도록 허용받는 단계다. 서버가 사용자 PC의 임의 폴더를 직접 여는 것이 아니다. 폴더 선택도 파일 목록과 각 상대 경로를 전달한다. FormData는 여러 파일·문자열 필드를 multipart 형식으로 묶는다. 파일명은 표시용 이름이고 서버 저장 경로로 그대로 쓰지 않는다.

**실습 6-1. 선택 이벤트에서 실제 전송 방식 확인하기**

<!-- 탐색: frontend/app.js | $('choose-files').onclick -->
<!-- 탐색: frontend/app.js | async function uploadFiles(items) -->
<!-- 탐색: frontend/app.js | async function droppedFiles(dataTransfer) -->

`Ctrl+P` → `frontend/app.js`. 파일 선택 버튼 → 숨은 input의 click → input의 onchange → `uploadFiles([...])`를 따라간다. `file.webkitRelativePath||file.name`이 폴더 경로와 단일 파일명을 구별한다. 드롭은 `droppedFiles()`의 내부 `walk(entry,parent)`가 디렉터리 entry를 재귀적으로 읽어 같은 `{file,path}` 목록을 만든다. 재귀는 하위 폴더에도 같은 함수를 적용하는 방식이다. 파일 개수 제한을 넘으면 탐색 중에도 오류를 낸다.

<!-- 발췌: frontend/app.js -->
```javascript
const form=new FormData();for(const item of items)form.append('files',item.file,item.file.name);form.append('relative_paths',JSON.stringify(items.map(i=>i.path)));
```

`files` 필드는 같은 이름으로 여러 번 추가하고 `relative_paths`는 파일과 같은 순서의 JSON 문자열이다. 기존 draft batch가 있으면 `batch_id`도 넣는다. `items.map`은 목록을 다른 값의 목록으로 바꾼다.

실제 전송은 `new XMLHttpRequest()`다. `xhr.upload.onprogress`에서 전송한 바이트 비율을 보여 주려는 구현이다. 일반 API 래퍼의 fetch와 구별하자. 전송률 100%는 서버의 컨테이너 검사·DB 등록 완료가 아니다. 코드도 그 시점에 안내를 “영상 형식 검증 및 대기열 등록 중”으로 바꾼다. Promise는 XHR의 load/error 콜백을 `await`할 수 있게 감싼다. 성공 응답은 batch·accepted·rejected이며 실패 연결은 toast 안내 뒤 이력 확인을 권한다. 자동 재업로드로 중복 등록을 만들지 않는다.

### 수신 제한은 왜 두 군데인가

서버 라우트가 실행되기 전 multipart 파서가 이미 임시 파일을 만들 수 있다. [upload_guard.py](backend/app/upload_guard.py)의 `UploadGuard.__call__`은 ASGI의 원시 수신을 감싸 **파싱 전** 요청 전체 크기와 임시·최종 저장소 여유 공간을 검사한다. ASGI scope는 요청 정보, receive는 본문 조각을 받는 함수, send는 응답을 보내는 함수다. `bounded_receive`가 조각마다 누적량을 계산하므로 Content-Length가 없거나 거짓이어도 실제 바이트 제한을 적용한다. 이 한도에는 multipart 경계 등 부가 바이트도 포함된다.

동시 업로드는 별도 Lock을 `blocking=False`로 잡고 이미 처리 중이면 429를 돌려준다. Lock은 동시에 한 작업만 통과시키는 잠금이다. 파싱 오류 때는 `MultiPartException`으로 임시 spooled file 정리를 유도하고 정해진 응답을 보낸다. 이 앞단 제한은 라우트 안 `control` 잠금과 목적·시점이 다르다.

**실습 6-2. 수신 이후 파일이 DB 항목이 되는 과정 끝까지 읽기**

<!-- 탐색: backend/app/upload_guard.py | async def __call__(self, scope, receive, send): -->
<!-- 탐색: backend/app/main.py | def uploads(files: -->
<!-- 탐색: backend/app/main.py | def probe(path): -->
<!-- 탐색: backend/app/store.py | def register(self, entries -->
<!-- 탐색: backend/app/store.py | def safe_relative(value): -->

위 순서대로 검색한다. `uploads()`에서 relative_paths의 JSON 해석·문자열 목록·파일 수 대응을 확인한다. `safe_relative()`는 역슬래시를 슬래시로 정리하고 `..`, 절대경로, 빈 경로 조각, 제어문자, 콜론 등을 거부한다. 이 상대 경로는 표시·정렬 정보다. 실제 저장은 다음과 같다.

<!-- 발췌: backend/app/main.py -->
```python
jid = uuid.uuid4().hex
path = settings.uploads / (jid + extension)
owned.append(path)
digest, size = hashlib.sha256(), 0
with path.open('xb') as output:
```

`jid`는 새 영상 작업 ID다. 확장자는 허용한 `.mp4/.mov/.mkv/.avi/.webm`만 쓴다. `owned`는 이 요청이 만든 파일을 실패 때 정리하기 위한 목록이다. `xb`는 기존 파일이 있으면 덮어쓰지 않고 실패하는 바이너리 생성 모드다. `with`는 블록을 벗어날 때 파일을 닫는다. 1MiB 조각마다 파일별·요청 합계·디스크 여유를 검사하고 SHA-256 해시를 계산하면서 저장한다. SHA-256은 내용의 식별용 요약값이며 중복 파일 자동 제거 기능은 아니다.

`probe(path)`는 PyAV로 확장자별 demuxer와 실제 컨테이너 계열을 확인하고 영상 스트림·유한한 양의 길이를 요구한다. `protocol_whitelist='file'`로 제한한다. Content-Type 문자열만 믿지 않는다. 이 검사는 영상과 길이를 확인하며 음성 스트림이 반드시 존재하는지까지 업로드 단계에서 강제하지 않는다. 음성 없는 입력의 추론 실패는 나중 경로다.

정상 파일마다 entries에 ID·이름·상대경로·실제 경로·길이·해시를 넣는다. 개별 `DomainError`는 rejected에 넣고 그 파일만 제거한 뒤 다음 파일로 간다. 전체 용량 초과 `UploadLimit`, 저장 오류, 등록 실패는 바깥 예외 경로로 넘어가 **DB 등록 전 이 요청 소유 파일**을 정리한다. 파일 시스템과 SQLite 전체를 하나의 원자 트랜잭션으로 묶은 것은 아니어서 프로세스 강제 종료까지 모든 고아 파일을 방지한다고 단정할 수 없다.

`Store.register()`는 `BEGIN IMMEDIATE`로 쓰기를 시작하고, 새 `batches`의 state를 draft로, 각 jobs를 waiting으로 저장한다. 기존 batch는 draft일 때만 추가한다. `_sort()` → `natural_key()`는 이름 속 숫자를 수로 비교해 `2`가 `10`보다 앞에 오게 정렬한다. 이름·상대경로·ID로 순서를 정해 position에 저장한다. 반환은 batch ID이고 라우트가 `store.batch(bid)`로 상태를 조회한다. 브라우저는 목록·이력·SSE를 연결한다.

### 안전하게 입력·출력을 추적하기

종이에 `수업2.mp4`, `수업10.mp4`, 잘못된 `../자료.mp4`라는 **가상 이름**을 적는다. 앞의 두 파일이 유효한 영상이라고 가정하면 waiting jobs 두 개가 생기고 마지막은 rejected다. 파일 내용이 같은 두 입력도 별도 ID로 등록될 수 있다. 모델 추론 호출은 `uploads()`와 `register()` 어디에도 없다는 것을 직접 확인한다. 다음 이동은 `start()`다.

관련 검사는 [test_app.py](tests/test_app.py)의 `test_registration_sort_and_no_autostart`, [test_upload_guard.py](tests/test_upload_guard.py), [test_security_integrity.py](tests/test_security_integrity.py)의 컨테이너·위장 미디어 검사다. 실제 악성 미디어를 열어 보는 실습은 하지 않는다.

**문제**

1. 폴더의 상대 경로가 `uploads/` 아래 실제 폴더 구조를 만드는가?
2. 전송률 100%인데 아직 응답이 오지 않을 수 있는 이유는?
3. 파일 두 개 중 하나의 확장자가 잘못된 경우 전체를 반드시 취소하는가?

**장 정리:** `uploadFiles`, `droppedFiles`, `UploadGuard.__call__`, `uploads`, `safe_relative`, `probe`, `Store.register/_sort`를 확인했다. 현재 위치는 draft batch와 waiting jobs가 생긴 지점이다.

**정답·해설**

1. 아니다. 실제 파일은 UUID+확장자로 저장하고 상대경로는 메타데이터다.
2. 서버의 실제 미디어 검사·DB 등록이 남아 있기 때문이다.
3. 개별 DomainError는 해당 파일만 거부할 수 있다. 전체 용량·저장·등록 실패는 바깥 정리 경로다. 다음 장에서는 등록된 작업을 실행 줄에 넣는다.

---

<a id="ch07"></a>
## 7장. 생성 버튼에서 단일 Worker까지

**학습 목표:** HTTP 처리와 긴 실행을 분리하고 Queue·스레드·상태 선점을 이해한다. **선수 학습:** 6장 batch/job 등록. **난이도·시간:** 중급, 90~120분. **열 파일 순서:** [app.js](frontend/app.js) → [main.py](backend/app/main.py) → [store.py](backend/app/store.py) → [worker.py](backend/app/worker.py). **도달점:** “한 번에 하나”를 실제 큐 항목과 상태 조건으로 설명한다.

### 길게 걸리는 일을 응답 안에서 기다리지 않기

영상을 인식하는 동안 브라우저가 응답 하나를 계속 기다리면 다른 상태를 보기 어렵다. 서버는 먼저 작업을 기록하고 Queue에 전달한 뒤 현재 상태를 응답한다. Queue는 스레드 사이에 안전하게 할 일을 전달하는 FIFO 자료구조다. DB는 지속적인 사실을 저장하고 Queue는 살아 있는 프로세스의 실행 예약을 담는다. 서버를 재시작하면 Queue 내용은 사라지며 DB 복구 정책이 필요하다.

**실습 7-1. 시작 요청이 설정을 고정하는 지점 찾기**

<!-- 탐색: frontend/app.js | async function start() -->
<!-- 탐색: backend/app/main.py | def start(batch_id: str, body: StartBody): -->
<!-- 탐색: backend/app/store.py | def start(self, batch_id, model -->
<!-- 탐색: backend/app/worker.py | def submit_batch(self, batch_id): -->

정의와 호출을 위 순서로 읽는다. main의 `start()`는 모델 ID를 `MODEL_REPOS`와 대조하고, 실사용에서는 `settings.model_path()`가 준비된 로컬 모델을 찾는지 확인한다. 테스트의 `model_factory`가 있으면 실제 가중치 검사를 건너뛸 수 있다. 이 때문에 Mock API 통과가 모델 준비 증거가 되지 않는다.

`with control:` 안에서 Worker 가용성 확인 → `Store.start(...)` → `Worker.submit_batch(...)`를 수행한다. `control`은 API의 관련 상태 변경들을 한 프로세스 안에서 직렬화하는 Lock이다. `Store.start()`는 별도로 DB 트랜잭션과 현재 상태를 검사한다. 다른 batch가 running/stop_requested이면 409, 현재 batch가 draft가 아니거나 비어 있어도 거부한다.

모델 repo와 분할 mode·초 값을 jobs/batches에 기록하며 jobs는 queued, batch는 running으로 바꾼다. 선택한 모델의 revision 등의 identity는 `outputs/model_metadata/<ID>.json`에 별도로 쓴다. DB의 model 필드에는 새 작업의 실제 repo를 저장하고 공개 조회 때 별칭과 repo를 해석한다. DB 컬럼에 model_revision이 있다는 뜻은 아니다. 모델 정보 파일 쓰기와 DB 트랜잭션은 완전한 하나의 파일 시스템 트랜잭션이 아니다.

<!-- 발췌: backend/app/worker.py -->
```python
def submit_batch(self, batch_id):
    self.ensure_available()
    self.queue.put(('batch', batch_id))
```

입력은 batch ID, 반환은 명시하지 않아 `None`이다. 튜플의 첫 값은 작업 종류, 두 번째는 식별자다. 영상을 큐에 통째로 복사하지 않는다. API 성공 응답은 완료 결과가 아니라 이미 queued/running이 된 작업 snapshot이다.

### 스레드의 실행 함수와 메서드 호출을 연결하기

**실습 7-2. 큐를 꺼낸 다음 실제 영상 하나를 선점하기**

<!-- 탐색: backend/app/worker.py | def run(self): -->
<!-- 탐색: backend/app/worker.py | def batch(self, batch_id): -->
<!-- 탐색: backend/app/store.py | def claim_job(self, job_id): -->
<!-- 탐색: backend/app/worker.py | def health(self): -->

`Worker.start()`의 `threading.Thread(target=self.run,...)`에서 정의 `run()`으로 이동한다. `queue.get()`은 항목이 올 때까지 기다린다. `('batch',...)`면 `self.batch(item[1])`, 렌더 항목이면 `self.render(*item[1:])`를 호출한다. `*`는 튜플 안의 값들을 위치 인수로 펼친다. `finally`의 `task_done()`은 꺼낸 항목 처리가 끝났음을 Queue에 알린다. `None`은 종료 신호다.

`batch()`는 batch가 running인지 확인하고 position 순으로 받은 jobs를 순회한다. queued인 job에 `claim_job()`을 호출한다.

<!-- 발췌: backend/app/store.py -->
```python
changed = db.execute("""UPDATE jobs SET state='processing',started=?,error=NULL
    WHERE id=? AND state='queued' AND batch_id IN (SELECT id FROM batches WHERE state='running')""",
    (time.time(), job_id)).rowcount
return bool(changed)
```

`?`는 바인딩할 값의 자리다. URL에서 온 ID를 SQL 문자열에 직접 연결하지 않는다. `rowcount`가 1이어야 현재 DB 상태에서 실행권을 얻었다. 목록을 읽고 나서 중지 요청이 들어올 수 있으므로 예전 snapshot만 믿지 않고 UPDATE 조건으로 다시 확인한다. 선점 실패는 다음 job으로 넘어간다.

Worker 객체는 모델 하나를 메모리에 재사용하고, activity_lock으로 진행 단계 사전과 건강 정보를 보호한다. `threading.Event`는 종료·취소 신호처럼 여러 실행 흐름이 확인하는 표시다. 단일 Worker여도 CTranslate2 내부 CPU 스레드와 HTTP 스레드풀은 별개다. “프로그램 전체에 스레드가 하나뿐”이라는 뜻이 아니다.

batch 하나를 큐 항목으로 넣고 그 안의 모든 job을 순회하므로, 그 뒤에 넣은 MP4 렌더는 보통 현재 batch 순회가 끝날 때까지 기다린다. ZIP 스레드가 따로 있어도 필요한 MP4는 같은 Worker에 요청한다. 여러 영상을 동시에 추론하는 병렬 영상 처리 구조가 아니다. 설계 해석상 모델 중복 메모리와 추론·인코딩 자원 경쟁을 줄이는 장점이 있고, 렌더 대기·긴 작업의 지연이라는 대가가 있다.

### 정상과 실패의 갈림길

`batch()`의 job별 try는 Checkpoints 준비·모델 로딩·추론·완료 저장을 묶는다. 실패하면 `fail_job`으로 기록하고 뒤 영상 처리를 계속할 수 있다. 상태 기록 자체가 실패하면 `run()`의 `_recover_safely()`가 **추론이 아니라 실패 상태 기록만** 최대 두 번 시도한다. 계속 실패하면 `fault`를 설정한다. `health()`는 blocked/accepting=false를 공개하고 후속 작업은 `ensure_available()`에서 503으로 거부한다. 세부 복구는 16·18장에서 배운다.

안전한 실습: queued A/B와 렌더 R이 있는 종이를 만들고 `('batch', bid)` → A claim → A 완료 → B claim → B 실패 → `finish_batch` → R 순서로 선을 긋는다. job 성공 결과는 `Store.complete()`, batch 합계는 `finish_batch()`에 따로 기록한다. 관련 검사는 [test_batch_control.py](tests/test_batch_control.py), [test_worker_recovery.py](tests/test_worker_recovery.py), [test_app.py](tests/test_app.py)의 직렬 처리 검사다.

**문제**

1. 시작 API가 200이면 자막도 완성된 것인가?
2. queued snapshot에 있던 영상을 무조건 processing으로 바꾸는가?
3. ZIP 스레드가 MP4를 직접 병렬 렌더하는가?

**장 정리:** JS `start` → API `start` → `Store.start` → `submit_batch` → `run` → `batch` → `claim_job`을 확인했다. 현재 위치는 한 영상의 processing 진입이다.

**정답·해설**

1. 아니다. 시작 상태 기록과 큐 등록이 완료됐다는 뜻이다.
2. 아니다. 현재 queued이고 소속 batch가 running인지 UPDATE 조건으로 확인한다.
3. 아니다. 같은 Worker 큐를 사용한다. 다음 장은 Worker가 처리할 음성을 어떻게 얻는지 읽는다.

---

<a id="ch08"></a>
## 8장. 영상에서 음성 배열로, 그리고 FFmpeg의 다른 역할

**학습 목표:** PyAV 음성 디코딩·VAD·음성 배열 저장과 외부 FFmpeg MP4 렌더를 구별한다. **선수 학습:** 7장 Worker와 6장 probe. **난이도·시간:** 중급, 75~100분. **열 파일 순서:** [worker.py](backend/app/worker.py) → [checkpoints.py](backend/app/checkpoints.py) → [config.py](backend/app/config.py) → [main.py](backend/app/main.py). **도달점:** 실제로 어떤 경로에 임시 음성이 생기며 FFmpeg 실행 파일이 언제 쓰이는지 찾는다.

### 디코딩과 VAD를 쉬운 말로 이해하기

영상 파일은 압축된 영상·음성과 시간 정보를 담은 컨테이너다. **디코딩**은 압축된 음성을 계산 가능한 수치로 풀어내는 과정이다. **샘플링 주파수**는 1초를 몇 개 수치로 나타내는지이며 여기서는 16000Hz를 사용한다. NumPy 배열은 이런 수치들을 연속적으로 담는 자료구조다.

**VAD**는 소리가 있는 모든 구간이 아니라 말소리로 판단한 구간을 찾는 기능이다. 조용한 부분을 줄여 추론량을 줄일 수 있지만 판단이 완벽하다는 보장은 없다. 압축한 음성의 4초가 원본 영상의 4초와 같지 않을 수 있으므로 원래 위치로 돌아갈 지도를 함께 저장한다. 이 지도는 9장 추론과 13장 재개에서 계속 사용한다.

**실습 8-1. 실제 음성 준비 함수의 호출과 결과 읽기**

<!-- 탐색: backend/app/worker.py | if hasattr(model, 'feature_extractor'): -->
<!-- 탐색: backend/app/checkpoints.py | def prepare(self, model, job, payload): -->
<!-- 탐색: backend/app/checkpoints.py | audio = decode_audio(job['path'], sampling_rate=16000) -->

`worker.py`의 `if hasattr(model, 'feature_extractor'):`에서 `checkpoints.transcribe(...)` 호출을 찾고 [checkpoints.py](backend/app/checkpoints.py)의 `transcribe()` → `prepare()`로 이동한다. 실제 WhisperModel은 feature_extractor가 있어 이 경로를 사용한다. 테스트의 옛 대역 중 속성이 없는 객체만 worker의 별도 generator 경로로 간다.

<!-- 발췌: backend/app/checkpoints.py -->
```python
audio = decode_audio(job['path'], sampling_rate=16000)
chunks = [{k:int(v) for k,v in c.items()} for c in get_speech_timestamps(audio, VadOptions())]
parts, _ = collect_chunks(audio, chunks)
compressed = np.concatenate(parts)
```

`job['path']`는 서버 업로드 복사본 경로다. `decode_audio`는 faster-whisper의 오디오 도구이며 내부 PyAV를 이용하는 경로다. 업로드의 `probe`는 컨테이너 검사였고 이 줄은 실제 음성을 푸는 작업이다. `chunks`에는 원본 말소리 구간의 샘플 인덱스 start/end를 정수로 저장한다. 내포식은 목록·사전을 한 표현으로 만드는 Python 문법이다. `parts`는 선택한 음성 조각, `_`는 여기서 쓰지 않는 두 번째 반환값이다. `np.concatenate`가 조각을 이어 붙인다. 자체 silence 임계값을 숫자로 하드코딩한 것이 아니라 설치된 faster-whisper `VadOptions()` 기본값을 사용한다.

`prepare(model,job,payload)`의 model 인수는 현재 함수 본문에서는 사용하지 않는다. 입력 payload는 체크포인트 사전이고 status가 initialized일 때만 새 음성을 만든다. `safe_directory()`가 루트·식별자·링크를 검증하고 `data/checkpoints/<job_id>/`를 만든다. 임시 UUID `.tmp`에 `np.save(...,allow_pickle=False)` → flush → fsync → `audio.npy`로 replace한다. flush는 Python 버퍼를 밀어내고 fsync는 OS에 동기화를 요청한다. 모든 정전 상황의 무손실을 보장하는 표현으로 확대하지 않는다.

파일 SHA-256, 압축 후 샘플 수, chunks, prepared 상태를 DB 체크포인트에 쓴 뒤 `np.load(...,mmap_mode='r',allow_pickle=False)`로 읽는다. mmap은 파일을 메모리 주소로 연결해 읽는 방식이다. 처음의 전체 디코딩·concatenate까지 메모리를 쓰지 않는다는 뜻은 아니다. 음성 준비는 한 번에 수행되는 구간이 있어 중지 응답도 즉각적이지 않다. 무음은 빈 결과로 끝날 수 있고 손상·음성 없음·메모리 부족은 Worker 실패 경로로 연결된다.

### 외부 FFmpeg 실행 파일은 다른 경로에서 필요하다

FFmpeg는 미디어를 디코딩·변환·인코딩하는 도구 모음이다. PyAV의 라이브러리 사용과 `ffmpeg.exe`라는 별도 프로세스 실행은 구별해야 한다. 현재 정상 추론 준비는 외부 명령으로 WAV를 추출하는 구현이 아니다. `Settings.ffmpeg()`와 `ffmpeg_status()`는 MP4 자막 삽입용 실행 파일과 subtitles/libass 필터를 확인한다.

**실습 8-2. FFmpeg 선택과 실제 명령을 나란히 읽기**

<!-- 탐색: backend/app/config.py | def ffmpeg(self): -->
<!-- 탐색: backend/app/main.py | def ffmpeg_status(settings): -->
<!-- 탐색: backend/app/worker.py | command = [ffmpeg -->

`config.py`에서 명시 `SUBTITLE_FFMPEG` → Windows에서만 `tools/ffmpeg/bin/ffmpeg.exe` → PATH 검색 순서를 읽는다. 명시 경로가 잘못되면 다른 실행 파일로 조용히 대체하지 않는다. `main.py`의 상태 검사는 `subprocess.run([executable,'-hide_banner','-filters'],...)`로 15초 제한을 둔다. 이를 매번 추론 타임아웃이라고 해석하면 안 된다.

`worker.py`의 `render()`에서 `command = [ffmpeg`를 찾는다. 주요 인수는 다음과 같다. 전체 렌더 요청·저장본 연결은 15장에서 이어 읽는다.

| 인수 | 실제 의미 |
|---|---|
| `-nostdin`, `-n` | 대화형 입력을 기다리지 않음, 기존 출력 덮어쓰기 금지 |
| `-i job['path']` | 원본 복사본을 입력으로 읽음 |
| `-map 0:v:0`, `-map 0:a:0?` | 첫 영상과 존재한다면 첫 음성을 선택 |
| `-vf subtitles=filename=captions.srt:...` | 작업 폴더의 SRT를 화면 픽셀에 구워 넣음 |
| `-c:v libx264`, `-preset veryfast`, `-crf 20` | H.264 영상 인코딩 설정 |
| `-pix_fmt yuv420p`, `-c:a aac` | 픽셀·오디오 출력 형식 |
| `-movflags +faststart` | MP4 재생 시작에 필요한 메타데이터 위치 조정 |

`Popen`은 인수 배열을 전달하며 shell 문자열을 실행하지 않는다. 작업 폴더를 cwd로 주고 ASCII 파일명 `captions.srt`를 사용해 필터 경로 이스케이프 문제를 줄인다. 결과는 `outputs/<render_id>/partial.mp4`에 만들고 성공 후 `subtitled.mp4`로 바꾼다. 반복 `wait(timeout=.25)`는 0.25초마다 취소·파일 크기·디스크 여유를 확인하기 위한 대기이며 전체 렌더 0.25초 제한이 아니다. 전체 렌더 벽시계 제한은 없다. 실패 시 프로세스를 terminate하고 5초 뒤 필요하면 kill, 해당 partial만 제거한다.

안전한 실습: “원본 0~2초, 4~8초만 말소리”를 그려 압축 후 길이 6초와 chunks를 적는다. 이어 FFmpeg 명령에서는 이 압축 배열을 사용하지 않고 원본 영상+SRT를 사용한다는 차이를 표시한다. 실행은 하지 않는다. 관련 검사는 [test_checkpoints.py](tests/test_checkpoints.py)의 짧은 합성 무음 준비, [test_ffmpeg_platform.py](tests/test_ffmpeg_platform.py)의 플랫폼 선택, [test_worker_render_limits.py](tests/test_worker_render_limits.py)의 렌더 한도다.

**문제**

1. 모든 영상은 외부 FFmpeg로 WAV를 만든 뒤 인식하는가?
2. mmap을 사용하면 음성 준비 중 RAM이 거의 들지 않는가?
3. `ffmpeg_status`의 15초 제한은 어디에 적용되는가?

**장 정리:** `Checkpoints.prepare`, `decode_audio`, `Settings.ffmpeg`, `ffmpeg_status`, `Worker.render`를 확인했다. 현재 위치는 추론할 음성 배열이 준비된 지점이다.

**정답·해설**

1. 아니다. 정상 체크포인트 경로는 decode_audio/PyAV와 NumPy 배열을 사용한다.
2. 아니다. 전체 디코딩과 배열 결합이 먼저 있고, 최종 파일을 mmap으로 읽는다.
3. `-filters` 가용성 확인 프로세스다. 다음 장은 음성 배열을 모델에 전달한다.

---

<a id="ch09"></a>
## 9장. Whisper 모델 로딩과 실제 추론 읽기

**학습 목표:** 모델 파일 선택·캐시 재사용·추론 옵션·지연 generator·시각 복원을 연결한다. **선수 학습:** 8장 음성 배열과 chunks. **난이도·시간:** 중급~심화, 100~140분. **열 파일 순서:** [config.py](backend/app/config.py) → [worker.py](backend/app/worker.py) → [checkpoints.py](backend/app/checkpoints.py). **도달점:** AI 호출 입력에서 원본 시각의 raw 목록까지 추적한다.

### AI가 하는 일과 이 저장소가 하는 일

Whisper는 음성의 특징을 분석해 토큰이라는 작은 텍스트 단위와 시간 정보를 순서대로 예측하는 음성 인식 모델 계열이다. 신경망 내부 학습을 이 프로젝트가 새로 구현한 것은 아니다. 여기서는 준비된 모델을 faster-whisper로 실행한다. faster-whisper는 CTranslate2 추론 엔진을 사용하는 라이브러리다. CTranslate2는 변환된 모델의 수치 연산을 수행한다. 방울자막 코드는 입력 준비·모델 선택·결과 검사·저장·복구를 맡는다.

`device='cpu'`는 CPU 실행, `compute_type='int8'`는 지원되는 연산에 8비트 양자화 방식을 쓰도록 요청하는 설정이다. 모든 배열이 8비트이거나 GPU 메모리를 자동 사용한다는 뜻은 아니다. 설계 해석상 GPU 없는 환경과 메모리 부담을 고려한 선택으로 볼 수 있지만, 모델별 RAM·정확도·속도의 실측값은 별도로 필요하다.

**실습 9-1. 선택한 모델이 어떤 폴더에서 로딩되는지 따라가기**

<!-- 탐색: backend/app/config.py | MODEL_REPOS = -->
<!-- 탐색: backend/app/config.py | def model_path(self, name, repo_id=None): -->
<!-- 탐색: backend/app/worker.py | def load_model(self, name, repo_id=None): -->

`Ctrl+P`로 위 순서대로 열고 검색한다. 신규 선택 모델 매핑은 다음과 같다.

| UI / ID | 실제 repo |
|---|---|
| Small / `small` | `Systran/faster-whisper-small` |
| Medium / `medium` | `Systran/faster-whisper-medium` |
| Large / `large-v3` | `Systran/faster-whisper-large-v3` |
| Turbo / `turbo` | `mobiuslabsgmbh/faster-whisper-large-v3-turbo` |

`model_path(name,repo_id)`는 허용된 repo인지 확인하고 override → 작업 루트/소스 루트의 models 폴더 → HF 캐시 snapshot 후보를 검사한다. 일반 모델은 model.bin·config.json·tokenizer.json이 비어 있지 않아야 하고 vocabulary.json 또는 vocabulary.txt도 있어야 한다. override가 명시되면 그 경로만 검사한다. override의 상대 경로 기준은 소스 ROOT다. 한국어 Turbo 이력용 repo·전용 폴더·`SUBTITLE_MODEL_TURBO_KOREAN` 분기도 있지만 신규 Turbo 버튼을 한국어 특화 모델로 바꾸지 않는다. 기존 작업 repo는 재개 시 유지한다.

`Worker.load_model()`은 `(name,repo_id,path,model.bin의 크기·mtime_ns)`를 key로 비교한다. key가 바뀌면 이전 모델 참조를 해제하고 `gc.collect()` 후 새로 읽는다. 같으면 메모리 모델을 재사용한다. 모든 모델 파일의 전체 해시를 매번 계산하는 캐시는 아니다.

<!-- 발췌: backend/app/worker.py -->
```python
self.model = WhisperModel(str(path), device='cpu', compute_type='int8',
                         local_files_only=True, cpu_threads=self.settings.cpu_threads)
```

`path`는 폴더, 반환은 WhisperModel 객체다. `local_files_only=True`로 자동 외부 모델 다운로드를 막는다. 준비가 없으면 DomainError 또는 라이브러리 로딩 오류로 job이 실패한다. `model_factory(name)`가 있으면 이 실제 생성자 대신 테스트 대역을 만든다. 테스트 파일을 읽을 때 가장 먼저 구별할 부분이다.

### 추론은 호출 한 줄이 아니라 결과를 순회할 때 진행된다

**실습 9-2. 옵션에서 원본 시각 raw 결과까지 읽기**

<!-- 탐색: backend/app/worker.py | def inference_options(job): -->
<!-- 탐색: backend/app/checkpoints.py | native_options = {**options, 'vad_filter':False} -->
<!-- 탐색: backend/app/checkpoints.py | generator, _ = model.transcribe(audio[cursor:], **native_options) -->
<!-- 탐색: backend/app/checkpoints.py | def absolute(segment, offset, chunks, restore): -->

정의 `inference_options()`와 `batch()`의 호출을 함께 읽는다.

<!-- 발췌: backend/app/worker.py -->
```python
options = {'language':'ko', 'task':'transcribe', 'beam_size':5, 'vad_filter':True}
if job['interval_seconds'] is not None or job.get('segmentation_mode') in ('sentence','adaptive'):
    options['word_timestamps'] = True
return options
```

`language='ko'`는 한국어 지정, `task='transcribe'`는 원언어 받아쓰기, beam_size는 후보 탐색 폭이다. 시간/문장/적응형 분할은 단어 시각을 추가로 요청한다. 자동 모드는 그 옵션을 명시하지 않는다. VAD True는 논리적 기본 옵션이지만 실제 체크포인트 경로에서는 8장에서 VAD를 이미 한 번 수행했으므로 `native_options`에서 False로 바꿔 중복 적용을 피한다.

`Checkpoints.transcribe()`는 payload를 열고 준비한 audio와 cursor를 읽는다. cursor는 압축 음성의 샘플 인덱스다. `audio[cursor:]`는 아직 확정하지 않은 뒤쪽 배열, `**native_options`는 사전 값을 키워드 인수로 펼친 것이다. 반환의 generator는 필요할 때 다음 결과를 계산하는 반복 객체다. 실제 추론·오류·진행 갱신은 `for segment in generator:` 동안 일어날 수 있다. 함수가 generator를 반환했다고 인식이 끝난 것이 아니다.

segment에는 start/end/text 외에 seek·tokens·temperature·선택적 words 등이 있다. `seek`는 디코더 특징 창 위치다. 새로운 seek가 나타나면 앞 창이 완전히 반환되었는지 검사해 확정 raw를 체크포인트에 쌓는다. 이 경계의 재개 의미는 13장에서 깊게 읽는다. 처리한 원본 위치를 `SpeechTimestampsMap`으로 구해 `processed`와 `.99` 이하 progress를 갱신한다. 완료 저장이 끝나야 1이 된다.

`absolute()`는 segment를 deepcopy해 cursor의 시간 offset을 더하고, chunks가 있으면 `restore_speech_timestamps`로 VAD 이전 원본 시각을 복원한다. 단어도 같은 기준으로 이동시킨다. 결과는 다음과 같은 Python 사전 목록이다. **아래는 학습용 예시이며 실제 음성을 추론한 기록이 아니다.**

```python
[{'start': 4.0, 'end': 5.0, 'text': '다음 설명입니다.'}]
```

`validate_raw()`는 공백 문구·비유한 시각·역전·겹침 순서를 검사한다. 이 단계의 “원시 인식”은 라이브러리 Segment 객체 전체를 저장한다는 뜻이 아니라 애플리케이션이 보존하는 start/end/text/선택적 words로 정리한 결과다. VAD 복원 뒤 시각이지 멜 특징 배열이나 토큰 확률 원본 덤프가 아니다.

generator는 finally에서 닫고 mmap 참조를 해제한다. 모델은 다음 작업을 위해 남을 수 있다. 네이티브 연산 호출 내부를 즉시 강제 중단하는 장치는 없으며 Whisper의 타임스탬프가 실제 발화와 정확히 일치한다는 검증은 다른 문제다. 라이브러리 내부 구조에 의존하는 seek·feature_extractor를 사용하므로 버전을 바꿀 때 체크포인트 회귀가 중요하다.

안전한 실습은 원본 0~2, 4~8초를 압축한 지도에서 압축 2~3초 결과가 원본 4~5초로 돌아가는 모습을 그리는 것이다. 관련 검사는 [test_korean_turbo.py](tests/test_korean_turbo.py), [test_checkpoints.py](tests/test_checkpoints.py), [test_progress_phases.py](tests/test_progress_phases.py)다. 실제 모델 실행 검사는 [model_smoke.py](tests/model_smoke.py)처럼 별도로 존재하며 여기서 실행하지 않는다.

**문제**

1. UI에서 Turbo를 고르면 항상 한국어 특화 repo인가?
2. 옵션의 vad_filter=True와 실제 호출 False는 충돌인가?
3. generator를 얻은 시점에 모든 자막 결과가 확정되는가?

**장 정리:** `model_path`, `load_model`, `inference_options`, `Checkpoints.transcribe/absolute/validate_raw`를 확인했다. 현재 위치는 원본 시각으로 복원한 raw 인식 목록을 Worker에 반환하는 지점이다.

**정답·해설**

1. 아니다. 신규 버튼은 일반 Turbo repo다. 과거 한국어 특화 이력은 별도 호환 경로다.
2. 아니다. 체크포인트 준비 단계에서 VAD를 완료해 중복 적용을 끈 것이다.
3. 아니다. 순회해야 계산되며 창 경계·EOF와 검증을 거친다. 다음 장은 raw를 읽기 좋은 자막으로 구성한다.

---

<a id="ch10"></a>
## 10장. 인식 세그먼트에서 생성 자막으로

**학습 목표:** 원시 결과와 분할 결과, 실제 단어 시각과 추정 시각을 구별한다. **선수 학습:** 9장 raw 구조. **난이도·시간:** 중급~심화, 90~120분. **열 파일 순서:** [store.py](backend/app/store.py) → [segmentation.py](backend/app/segmentation.py) → [adaptive_segmentation.py](backend/app/adaptive_segmentation.py) → [sentence_segmentation.py](backend/app/sentence_segmentation.py). **도달점:** 선택 모드가 어떤 변환을 수행하고 언제 원구간을 유지하는지 설명한다.

### 세그먼트는 문구와 시간의 묶음이다

세그먼트 또는 cue는 자막 문구와 시작·끝 시각을 묶은 단위다. Whisper의 구간이 사람이 읽기 가장 좋은 길이라는 보장은 없다. 분할은 같은 문구를 여러 cue로 나누거나 이웃 문구를 모으는 후처리다. 새로운 음성을 다시 인식하는 일과 다르다. 시각 근거가 없는데 문장만 잘라 정확한 시간이라고 부르면 안 된다.

**실습 10-1. Store.complete가 어떤 분할 함수로 가는지 읽기**

<!-- 탐색: backend/app/store.py | def complete(self, job_id, segments): -->
<!-- 탐색: backend/app/segmentation.py | def segment_subtitles(segments, seconds, mode=None -->
<!-- 탐색: backend/app/segmentation.py | def regroup(segments, seconds): -->
<!-- 탐색: backend/app/segmentation.py | def _atoms(segment): -->

Worker의 `self.store.complete(job['id'], segments)` 호출에서 정의로 간다. complete는 먼저 raw의 문구·수치형·유한수·0 이상·start<end·순서·영상 길이를 검사한다. 중지 요청 상태라면 `JobStopped`로 빠진다. 그 뒤 `segment_subtitles()`를 호출한다. 입력은 raw 목록, seconds, mode와 영상 duration·report 사전이다. 반환은 `(canonical,timing,note)`다. canonical은 최종 생성 자막, timing은 시간 근거, note는 사용자에게 보여 줄 진단이다. report는 인수로 받은 사전을 갱신해 적응형 감사 자료를 돌려준다.

<!-- 발췌: backend/app/segmentation.py -->
```python
if mode == 'adaptive':
    from .adaptive_segmentation import adaptive_regroup
    return adaptive_regroup(segments, duration, report)
if mode == 'sentence':
    from .sentence_segmentation import sentence_regroup
    return sentence_regroup(segments)
result, timing = regroup(segments, seconds)
return result, timing, None
```

`validate_mode()`는 auto/time/adaptive/sentence만 허용하며 time일 때만 1~60초 숫자가 있어야 한다. UI는 auto/adaptive/5/10초를 제시하지만 API의 유효 숫자 범위는 더 넓다. sentence는 과거 작업 호환용이다.

auto는 `deepcopy(segments)`와 original을 반환해 raw를 그대로 둔다. time은 `_atoms()`로 단어 단위를 얻고 `floor(start/seconds)` 절대 시간 버킷으로 묶는다. 단어를 중간에서 끊지 않으므로 5초는 목표 길이지 모든 cue가 정확히 5초가 된다는 보장이 아니다. 무음 버킷에 빈 자막을 만들지도 않는다.

`_atoms()`는 words를 붙인 문구가 raw와 일치하고 시각이 유효하면 실제 단어 시각을 사용한다. 그렇지 않으면 공백 경계의 단어를 유지한 채 글자 길이 비율로 시각을 **추정**한다. timing은 word/estimated/mixed다. 띄어쓰기 없는 긴 한 덩어리를 글자 단위로 잘라 버리지 않는다. 이 추정 정책은 문장·적응형의 보수적 정책과 같지 않다.

안전한 계산 실습: [test_segmentation.py](tests/test_segmentation.py)의 `RAW =`를 검색한다. 0~12초의 여섯 단어는 각각 2초다. seconds=5이면 start 0·2·4는 버킷0, 6·8은 버킷1, 10은 버킷2다. 첫 자막이 6초까지 갈 수 있음을 종이에 계산한다. 이 원문은 합성 테스트 자료이며 운영 자막이 아니다.

### 적응형은 제한된 후보만 바꾸며, 개선 품질은 아직 실험이다

**실습 10-2. 변경 후보의 근거와 보류 조건 확인하기**

<!-- 탐색: backend/app/adaptive_segmentation.py | def adaptive_regroup(segments -->
<!-- 탐색: backend/app/adaptive_segmentation.py | def validate_candidate(sources -->
<!-- 탐색: backend/app/adaptive_segmentation.py | def _merge(left, right, index -->
<!-- 탐색: backend/app/sentence_segmentation.py | def _analyzer(): -->
<!-- 탐색: backend/app/sentence_segmentation.py | def sentence_regroup(segments -->

`adaptive_regroup()` → `_split()`/`_merge()` → `validate_candidate()`의 호출을 따라간다. MAX_CHARS=48, LONG_DURATION=7, CPS_LIMIT=12 등은 초기에 정한 휴리스틱이다. CPS는 초당 표시 문자 수다. 기준을 넘는다고 ASR 오류가 확정되는 것은 아니다.

긴 cue 분할은 실제 단어 시각·Kiwi의 문장/형태소 경계·쉼 등 근거가 있고 표시 시간·읽기 부담이 나빠지지 않는 후보만 선택한다. 단어 근거가 없으면 원구간을 유지한다. 짧은 cue 병합은 같은 `speaker_id`가 있어야 하는데 현재 Whisper raw 생성 경로는 speaker_id를 만들지 않는다. 따라서 일반 실사용 결과에서 자동 병합이 활발히 된다고 설명하면 잘못이다. 화자 분리 모델은 구현되어 있지 않다. 수동 병합은 14장의 별도 기능이다.

`validate_candidate()`는 source_spans의 문자 범위가 원문을 순서대로 빠짐·중복 없이 덮는지, 실제 원문 slice와 결과가 같은지, 외곽 시각이 유지되는지 검사한다. `_split/_merge`나 후보 검증의 오류는 keep 이유로 기록한다. 원래 timeline 자체가 잘못된 입력이면 새 결과 저장을 거부한다. audit에는 decisions·source_digest·applied·`viewing_quality='unverified'`가 들어간다. `Store.complete()`는 `outputs/segmentation_metadata/<job_id>.json`을 새 파일로 보존하려 하고 실패하면 변환을 수용하지 않고 raw+adaptive-original로 유지한다.

`sentence_segmentation._analyzer()`는 Kiwi를 한 번 지연 생성하며 num_workers=1·load_typo_dict=False다. Kiwi는 한국어 문장·형태소 경계 분석에 쓰이며 이 앱에서 자동 맞춤법·띄어쓰기 교정기로 쓰지 않는다. sentence_regroup은 실제 단어 또는 원세그먼트 시각을 바탕으로 묶고, 검증 실패 시 deepcopy 원구간과 original-fallback을 반환한다. adaptive도 내부에서 이 모듈의 `_units/_protected/_analyzer` 등을 재사용하므로 보존 모듈 전체가 미사용은 아니다.

변환 결과도 complete의 트랜잭션 안에서 다시 시간·문구 검사를 받는다. 이후 raw는 recognition_originals에, canonical은 segments에 별도로 저장한다. 자세한 SQL은 다음 장으로 이동한다. 분할 기준을 바꾸면 신규 생성 자막·시각·audit와 테스트에 영향을 주지만 이미 저장된 원본을 자동 재분할하는 기능은 없다.

관련 검사는 [test_segmentation.py](tests/test_segmentation.py), [test_adaptive_segmentation.py](tests/test_adaptive_segmentation.py), [test_sentence_segmentation.py](tests/test_sentence_segmentation.py)다. 텍스트 보존·시간 안전 테스트와 사람이 보기에 읽기 좋아졌는지의 시청 품질 검증은 다른 근거다.

**문제**

1. 5초 분할을 골랐는데 6초 자막이 생기면 무조건 버그인가?
2. 적응형 병합 코드가 있는데 실제 raw에는 speaker_id가 없다면?
3. 원시 결과와 canonical을 왜 별도로 보존하는가?

**장 정리:** `Store.complete`, `segment_subtitles`, `regroup/_atoms`, `adaptive_regroup/validate_candidate`, `sentence_regroup/_analyzer`를 확인했다. 현재 위치는 저장할 raw와 canonical 두 결과가 준비된 지점이다.

**정답·해설**

1. 아니다. 절대 시간 버킷으로 단어 전체를 묶는 목표 간격이기 때문이다.
2. 현재 일반 결과에서는 그 병합 조건이 충족되지 않는다. 코드 존재와 실제 입력 도달 가능성을 함께 봐야 한다.
3. AI가 무엇을 인식했고 후처리가 무엇을 바꿨는지 구별하고 비교·감사를 가능하게 한다. 다음 장은 이를 DB 구조로 연결한다.

---

<a id="ch11"></a>
## 11장. SQLite에 작업·원본·저장본을 기억시키기

**학습 목표:** 실제 스키마와 연결 키, 트랜잭션, 원시·생성·수정 데이터를 구분한다. **선수 학습:** 10장 raw/canonical, 5장 API 반환. **난이도·시간:** 중급, 100~140분. **열 파일 순서:** [store.py](backend/app/store.py) → [segment_edits.py](backend/app/segment_edits.py) → [scripts/backup_workspace.py](scripts/backup_workspace.py). **도달점:** 브라우저가 읽는 “현재 자막”이 어디에서 오는지 설명한다.

### 테이블과 트랜잭션이 필요한 이유

DB는 값을 일정한 구조로 저장하고 찾아주는 장치다. SQLite는 별도 DB 서버 대신 파일을 사용하는 관계형 DB다. 테이블은 같은 형식의 행을 모으고, 컬럼은 한 값의 이름이다. PRIMARY KEY는 행을 유일하게 찾는 키, REFERENCES는 다른 테이블의 키를 참조하는 관계다. 작업 하나에 자막 여러 개가 연결되는 것을 이런 키로 표현한다.

트랜잭션은 관련 변경을 함께 성공시키거나 함께 취소하는 경계다. 자막을 저장했는데 revision만 증가하지 않는 상태를 피해야 한다. `BEGIN IMMEDIATE`는 쓰기 트랜잭션을 미리 시작해 경쟁을 직렬화하고, `with db:`는 정상 종료 시 commit, 예외 시 rollback한다. 이것이 파일·네트워크·AI 연산까지 하나의 DB 트랜잭션으로 만드는 것은 아니다.

**실습 11-1. 운영 DB를 열지 않고 스키마 읽기**

<!-- 탐색: backend/app/store.py | class Store: -->
<!-- 탐색: backend/app/store.py | CREATE TABLE IF NOT EXISTS batches -->
<!-- 탐색: backend/app/store.py | def connection(self): -->

`Ctrl+P` → `backend/app/store.py`. `Store.__init__`의 CREATE TABLE과 뒤의 additive migration 루프를 읽는다. 운영 DB에 PRAGMA를 직접 실행하지 않는다. 코드상 최종 스키마는 다음과 같다.

| 테이블 | 실제 컬럼 | 관계·쓰는 곳 |
|---|---|---|
| batches | id, created, model, state, **interval_seconds, segmentation_mode** | id PK. register/start/finish_batch |
| jobs | id, batch_id, name, relative_path, path, digest, position, state, model, duration, processed, progress, error, started, finished, revision, **interval_seconds, segmentation_timing, segmentation_mode, segmentation_note** | id PK, batch_id→batches.id. Worker와 Store |
| segments | id, job_id, sequence, start, end, original_text, saved_text | id PK, job_id→jobs.id, (job_id,sequence) UNIQUE |
| revisions | job_id, revision, created, content | (job_id,revision) 복합 PK, job_id→jobs.id. JSON snapshot |
| renders | id, job_id, revision, state, path, error, created | id PK, job_id→jobs.id. revision 번호는 있지만 revisions로의 FK는 아님 |
| inference_checkpoints | job_id, content, digest | job_id PK/FK→jobs.id, 버전 있는 JSON과 해시 |
| reset_intents | batch_id, state, content, error | batch_id PK. 삭제 후에도 남을 수 있어 batches FK가 없음 |
| recognition_originals | job_id, content | job_id PK/FK→jobs.id, raw JSON |

굵게 쓴 컬럼은 최초 CREATE 뒤 누락 시 ALTER TABLE로 추가한다. `PRAGMA table_info`로 확인해 기존 내용을 덮지 않는 additive migration이다. 모든 비즈니스 제약이 SQL CHECK로 선언된 것은 아니므로 Python 검증도 중요하다. model_repo/model_revision은 공개 객체·메타데이터에서 합성하는 값이며 별도 DB 컬럼으로 착각하지 않는다.

`connection()`은 매번 sqlite3.connect(timeout=30), Row 이름 접근, foreign_keys=ON을 설정하고 finally에서 close한다. timeout은 DB 잠금 대기 시간이지 AI 제한 시간이 아니다. Store 생성 시 WAL journal_mode를 설정해 읽기·쓰기 동시성을 돕지만 동시 쓰기가 무제한이 되는 것은 아니다. `with` 문법은 파일뿐 아니라 이런 자원 수명과 commit/rollback 경계에도 쓰인다.

### 세 종류의 원본과 수정본을 정확히 구별하기

| 이름 | 실제 근거 | 바뀌는 방식 |
|---|---|---|
| raw 인식 원본 | recognition_originals.content | complete에서 한 번 INSERT, 일반 UPDATE 금지 |
| 생성 기준 자막 | segments의 시간·original_text | 분할 이후 기준. original_text UPDATE trigger 금지 |
| 문구 저장본 | segments.saved_text 또는 구조 revision content | 텍스트 저장 또는 최신 구조 snapshot |
| 브라우저 초안 | state.draft·SegmentEditor의 live rows | 저장 요청 전에는 DB에 없음 |

`original_immutable` trigger는 original_text UPDATE를 거부한다. recognition 원본은 UPDATE 금지이고 DELETE도 기본 금지다. 다만 현재 삭제 trigger는 해당 batch의 reset_intents가 deleting인 트랜잭션에 한해서 삭제를 허용하도록 생성 시 교체한다. 원본을 어떤 상황에서도 삭제할 수 없다는 뜻은 아니다. 16장의 명시적 작업 초기화가 예외다.

**실습 11-2. 완료 INSERT에서 현재 결과 SELECT까지 이어 읽기**

<!-- 탐색: backend/app/store.py | INSERT INTO recognition_originals VALUES -->
<!-- 탐색: backend/app/store.py | def _result(self, db, job_id): -->
<!-- 탐색: backend/app/segment_edits.py | def current_segments(db, job_id): -->
<!-- 탐색: backend/app/store.py | def save(self, job_id, revision, changes, segments=None): -->

`complete()`의 트랜잭션에서 state를 재확인하고 기존 segments가 있으면 덮어쓰지 않는다. raw JSON INSERT → canonical 각 행 INSERT → job completed/progress=1 → 체크포인트 DB 행 DELETE가 함께 commit된다. 각 canonical에는 새 UUID와 1부터 sequence를 준다. 초기 original_text와 saved_text는 같은 문구다. 실패하면 완료 상태와 일부 자막만 남는 것을 DB 트랜잭션으로 막는다.

다음 `result()` → `_result()` → `current_segments()`를 따라간다. `_result()`는 공개 job, 현재 segments, recognition_original, original_segments, structure_edited를 반환한다. 오래된 DB에 raw가 없으면 기준 segments의 original_text로 fallback을 구성한다. 이것을 새 Whisper 추론으로 오해하지 않는다. 적응형 audit는 JSON을 읽고 버전·source_digest를 검사하며 실패해도 저장된 자막 대신 unavailable 진단을 반환한다.

`current_segments()`는 최신 revision content가 있고 모든 행에 source_ids가 있으면 그 구조 snapshot을 반환한다. 그렇지 않으면 segments 테이블을 읽는다. 일반 문구 저장은 saved_text를 UPDATE하고 revision snapshot을 남기고, 구조 편집은 원래 segments를 재작성하지 않고 revision에 전체 구조를 남기는 차이가 있다.

<!-- 발췌: backend/app/store.py -->
```python
if revision != job['revision']:
    raise DomainError('다른 화면에서 저장되었습니다. 최신 결과를 다시 불러와주세요.', 409)
rows = current_segments(db, job_id)
normalized = normalize_changes(rows, changes)
```

호출자는 자신이 본 revision을 제출한다. Store가 현재 값과 비교해 오래된 요청을 거부하는 방식을 낙관적 동시성 제어라고 한다. 저장은 completed job만 가능하고 초기화 중에는 막는다. `normalize_changes`는 ID 소속·중복·빈 문구·빈 줄·NUL·길이를 검사한다. 새 snapshot INSERT와 jobs.revision 증가 뒤 **같은 트랜잭션의 `_result()`**로 응답을 만든다. 응답 구성 실패도 rollback된다. 네트워크에서 성공 응답이 유실되는 경우까지 없앤다는 뜻은 아니다.

### 안전한 실습과 백업의 의미

종이에 job revision=0에서 탭 A와 B가 동시에 0을 읽었다고 적는다. A가 저장해 1이 되면 B의 0 요청은 409다. A의 새 내용과 revision이 함께 남는다. 실제 운영 DB를 여는 실습은 필요 없다.

[backup_workspace.py](scripts/backup_workspace.py)의 `backup_database` → `inspect_database`도 읽는다. 읽기 전용 source 연결과 SQLite backup API로 **새 목적지**에 snapshot을 만들고 integrity/FK/revision/시간 검사를 한다. `outside_duration/overlap/empty_original`은 business_warnings이고 모두를 실패로 처리하지는 않는다. DB 백업만으로 uploads·outputs·audio.npy·CSV·모델까지 보존되는 것은 아니다. 생성 기준 segments 검사와 최신 구조 revision의 모든 품질 검사도 동일하지 않다.

관련 검사는 [test_security_integrity.py](tests/test_security_integrity.py)의 저장 경쟁·응답 rollback·백업 보호, [test_segment_edits.py](tests/test_segment_edits.py), [test_segmentation.py](tests/test_segmentation.py)의 migration 검사다.

**문제**

1. 최신 구조 편집 내용이 segments 테이블에 없는 것이 반드시 저장 실패인가?
2. revisions.revision과 jobs.revision은 왜 함께 바뀌어야 하는가?
3. DB 파일만 복사하면 영상까지 복구되는가?

**장 정리:** `Store.__init__/connection/complete/save/result/_result`, `current_segments`, `backup_database`를 확인했다. 현재 위치는 지속 저장된 결과를 API에 돌려줄 수 있는 상태다.

**정답·해설**

1. 아니다. source_ids가 있는 최신 revision JSON이 현재 구조다.
2. 현재 저장 버전과 실제 내용 이력이 어긋나면 충돌 검사·다운로드가 잘못될 수 있다.
3. 아니다. 경로가 가리키는 별도 파일도 보존해야 한다. 다음 장은 작업 상태가 브라우저로 돌아가는 흐름을 배운다.

---

<a id="ch12"></a>
## 12장. 상태 전이와 SSE로 화면 갱신하기

**학습 목표:** job/batch 상태와 일시적인 진행 단계를 구별하고 SSE 왕복이 아닌 단방향 흐름을 이해한다. **선수 학습:** 11장 Store 조회와 4장 렌더. **난이도·시간:** 중급, 85~110분. **열 파일 순서:** [store.py](backend/app/store.py) → [worker.py](backend/app/worker.py) → [main.py](backend/app/main.py) → [app.js](frontend/app.js) → [progress-status.js](frontend/progress-status.js). **도달점:** 화면 진행률의 근거와 재연결·오류 처리의 범위를 설명한다.

### 상태는 프로그램이 다음에 해도 되는 일을 정한다

job의 waiting은 등록 후 시작 전, queued는 실행 예약, processing은 실행권을 얻은 상태다. completed와 failed는 영상별 결과다. batch는 묶음 전체의 draft/running/completed/partial 등을 가진다. 서로 같은 상태 집합이 아니다.

```mermaid
stateDiagram-v2
    [*] --> waiting: register
    waiting --> queued: Store.start
    queued --> processing: claim_job
    processing --> completed: complete
    processing --> failed: fail_job
    queued --> failed: 오류 복구 또는 서버 복구
    queued --> stopped: request_stop
    processing --> stop_requested: request_stop
    stop_requested --> stopped: 정리 후 acknowledge_stop 또는 recover
    processing --> stopped: 서버 복구 시 체크포인트 있음
    stopped --> queued: restart
    failed --> queued: retry
```

위 그림은 **job 상태**다. 상태 전이는 무조건 가능한 버튼 목록이 아니라 함수의 조건을 통과할 때만 가능한 경로다. completed job을 retry로 되돌리는 길은 없다. batch의 finish_batch는 stop_requested 우선 → stopped → 남은 queued/processing이면 interrupted → 실패 수에 따라 completed/failed/partial을 계산하며 resetting/reset_failed를 덮지 않는다. 서버 복구 시점의 별도 규칙은 13장에서 읽는다.

**실습 12-1. 진행률과 단계가 어디에서 오는지 찾기**

<!-- 탐색: backend/app/store.py | result['progress'] = -->
<!-- 탐색: backend/app/worker.py | def set_phase(self, job_id, phase, progress=False): -->
<!-- 탐색: backend/app/worker.py | def progress_snapshot(self, batch): -->
<!-- 탐색: backend/app/main.py | async def events(batch_id: str, request: Request): -->

`Store.batch()`는 완료/실패/중지 개수를 세고 job.progress의 **단순 평균**을 전체 진행률로 반환한다. 영상 길이 가중 평균이 아니다. Worker 추론 진행은 반환된 원본 시각/영상 길이에 기반하고 저장 전에는 최대 .99다. 모델 로딩·VAD·인코딩의 실제 남은 시간을 추정하는 값이 아니다.

`set_phase()`는 activity 사전에 model_loading/audio_analysis/transcription/saving과 phase_started·progress_updated를 기록한다. DB 컬럼이 아닌 메모리 telemetry다. `progress_snapshot()`이 DB snapshot과 합쳐 공개하고 processing이 아닌 영상의 단계는 상태로부터 만든다. batch 처리가 끝나면 activity를 clear해 과거 job마다 항목이 쌓이지 않게 한다.

SSE는 한 HTTP 연결에서 서버가 이벤트 문자열을 계속 보내는 방식이다. 웹소켓처럼 이 연결로 브라우저 명령을 보내지 않는다. 생성·중지는 별도 POST다. 여기서는 DB 변경 순간 push 큐를 쏘는 구현이 아니라 `events()` 안에서 약 1초마다 `Store.batch()`를 다시 읽고 전체 snapshot을 보낸다.

<!-- 발췌: backend/app/main.py -->
```python
result = app.state.worker.progress_snapshot(result)
yield 'data: ' + json.dumps(result, ensure_ascii=False) + '\n\n'
await asyncio.sleep(1)
```

`yield`는 응답 스트림에 이번 조각을 내보내고 다음 반복까지 함수를 이어갈 수 있게 한다. JSON 앞 `data:`와 빈 줄은 SSE 프레임 구분이다. StreamingResponse의 media_type은 text/event-stream이고 `X-Accel-Buffering: no`를 준다. 프록시의 실제 buffering·timeout 설정까지 자동 해결되는 것은 아니다.

**실습 12-2. EventSource에서 화면 변경까지 따라가기**

<!-- 탐색: frontend/app.js | function connectEvents() -->
<!-- 탐색: frontend/progress-status.js | function render(batch) -->
<!-- 탐색: frontend/progress-status.js | function animate(name, key, target, paint) -->

`connectEvents()`는 이전 source를 close하고 현재 batch에 `new EventSource(appURL(...))`를 연다. onmessage에서 `JSON.parse(event.data)` → state.batch 교체 → renderQueue/renderProgress/updateControls를 실행한다. 선택 job의 상태·revision이 바뀌면 편집 중이 아닐 때 `loadResult()`로 자막을 다시 읽는다. 편집 중이면 초안을 유지하고 다른 저장 알림을 띄운다. 오래된 batch 이벤트는 bid 비교로 무시한다.

onerror는 연결 표시를 바꾸고 EventSource의 기본 재연결 동작을 이용한다. 자체 지수 backoff·Last-Event-ID replay·명시 id 프레임은 없다. 서버가 살아 있는 최신 snapshot을 반복하므로 과거 이벤트 재생보다 현재 상태 동기화가 목적이다. 서버 재시작으로 인스턴스 token이 바뀌면 기존 페이지의 변경 요청은 403이 될 수 있어 새로고침이 필요하다.

`ProgressStatus.render()`는 받은 값만 표시한다. `animate()`는 확인한 target까지 1%씩 화면을 부드럽게 바꾸며 target보다 앞선 가상 진행률을 만들지 않는다. 5초 안 응답이 있어야 연결 유지로 보고 “서버 응답”과 “추론 갱신” 시각을 구별한다. SSE가 매초 와도 모델이 멈추지 않았다는 증거는 아니다.

DB 조회가 실패하면 서버는 마지막 snapshot에 storage_error를 붙인다. 연속 세 번 실패하면 그 스트림에서는 추가 DB 읽기를 중단하고 오류 snapshot을 계속 보낸다. 새로고침/새 연결로 다시 확인해야 한다. worker.health의 blocked도 같은 화면에 표시한다. 한 번의 응답만 보는 GET과 다르게 연결 수·반복 조회 부담이 생긴다.

안전한 실습: 길이 10초와 1000초의 두 job progress가 각각 1,0이면 전체 .5가 되는 것을 계산한다. “남은 실제 계산 시간이 절반”이라는 해석이 왜 틀리는지 적는다. 관련 검사는 [test_progress_phases.py](tests/test_progress_phases.py), [test_worker_recovery.py](tests/test_worker_recovery.py)의 SSE 실패·활동 해제, [progress_status_browser.py](tests/progress_status_browser.py)다.

**문제**

1. model_loading은 jobs.state에 저장되는가?
2. SSE가 1초마다 응답하면 ASR도 1초마다 진행한다고 볼 수 있는가?
3. 이 구현은 끊긴 이벤트를 id로 모두 재생하는가?

**장 정리:** `batch`, `finish_batch`, `set_phase/progress_snapshot`, API `events`, `connectEvents`, `ProgressStatus.render/animate`를 확인했다. 현재 위치는 저장·처리 상태가 브라우저까지 돌아온 지점이다.

**정답·해설**

1. 아니다. DB state는 processing이고 세부 단계는 Worker 메모리에 있다.
2. 아니다. 연결 응답과 추론 결과 반환은 서로 다른 사실이다.
3. 아니다. 최신 snapshot을 다시 읽는다. 다음 장은 중지 후 같은 상태 흐름을 어떻게 재개하는지 배운다.

---

<a id="ch13"></a>
## 13장. 일시중지·체크포인트·재시작의 정확한 의미

**학습 목표:** 협조 중지, 디코더 창 확정, 재개 식별 검증, 서버 재시작 복구를 연결한다. **선수 학습:** 8~12장의 음성 지도·generator·DB·상태. **난이도·시간:** 심화, 120~160분. **열 파일 순서:** [app.js](frontend/app.js) → [main.py](backend/app/main.py) → [store.py](backend/app/store.py) → [worker.py](backend/app/worker.py) → [checkpoints.py](backend/app/checkpoints.py). **도달점:** 자막 끝 시각을 재개 cursor로 쓸 수 없는 이유를 설명한다.

### 중지 요청과 실제 중지 완료는 다르다

협조 중지는 작업이 스스로 확인 가능한 지점에서 중단 신호를 읽고 정리하는 방식이다. 진행 중 네이티브 호출을 강제로 끊으면 파일·모델 상태가 불명확해질 수 있다. 이 앱은 먼저 stop_requested를 기록하고 안전한 함수 경계에서 `JobStopped`를 발생시킨다. 그래서 사용자가 누른 즉시 stopped가 된다고 가정하지 않는다.

**실습 13-1. 중지 버튼에서 자원 정리까지 추적하기**

<!-- 탐색: frontend/app.js | async function controlGeneration() -->
<!-- 탐색: backend/app/main.py | def stop_batch(batch_id: str): -->
<!-- 탐색: backend/app/store.py | def request_stop(self, batch_id): -->
<!-- 탐색: backend/app/worker.py | def checkpoint(): -->
<!-- 탐색: backend/app/store.py | def acknowledge_stop(self, job_id): -->

`controlGeneration()`은 running이면 `/stop`을 POST한다. `stop_batch()` → `request_stop()`은 queued jobs를 즉시 stopped로, processing을 stop_requested로 바꾼다. 현재 추론이 없으면 batch도 곧바로 stopped일 수 있다. 이미 completed/failed인 영상은 다시 미완료로 만들지 않는다.

Worker.batch 내부 `checkpoint()`는 DB에서 현재 state를 다시 읽고 stop_requested면 JobStopped, 서버 종료 Event면 InterruptedError를 던진다. 모델 로딩 전후·추론 루프·저장 전 등에서 호출한다. Checkpoints.transcribe는 finally에서 generator와 음성 참조를 정리하고, Worker는 그 반환/예외 처리가 끝난 뒤 acknowledge_stop으로 stopped를 기록한다. `Store.complete()`도 트랜잭션 안 상태 재확인으로 완료 저장과 중지의 경합을 검사한다. 그 전에 완료 commit이 끝났다면 이미 완료된 결과는 보존한다.

이 경로에서 “부분 자막이 생성 완료 화면으로 공개된다”는 의미는 없다. 체크포인트 raw는 재개용이고 result.segments는 완료 canonical이다. 네이티브 모델 로딩·VAD·추론 창 계산 중에는 다음 확인 지점까지 중지가 지연될 수 있다.

### 어떤 결과를 믿고 재사용할 수 있는가

체크포인트는 재개 가능한 중간 상태다. 이 앱의 cursor는 **VAD 압축 음성의 샘플 인덱스**다. 자막 end는 사람이 보는 구간의 끝이고 다음 디코더 창 시작을 증명하지 않는다. 다음 seek가 나타나 이전 창의 모든 결과가 반환됐다는 근거가 있어야 cursor를 전진시킨다.

**실습 13-2. payload와 창 경계의 저장 읽기**

<!-- 탐색: backend/app/checkpoints.py | def identity(self, job, options): -->
<!-- 탐색: backend/app/checkpoints.py | def open(self, job, options, create=False): -->
<!-- 탐색: backend/app/checkpoints.py | if group_seek is not None and seek != group_seek: -->
<!-- 탐색: backend/app/checkpoints.py | payload.update(cursor=seek -->

`identity()`는 원본 SHA-256·크기·해석된 경로·job/batch ID·model repo/revision·모델 파일 크기/mtime·faster-whisper/CTranslate2 버전·options·분할 설정을 묶는다. 모델 가중치 전체 해시 검증은 아니다. `open()`은 매번 현재 identity와 저장 identity가 같은지 비교한다. 입력 경로 링크도 `regular_media_file`로 확인한다. 손상된 체크포인트를 신뢰하고 이어 쓰지 않는다.

| payload 값 | 의미·검사 |
|---|---|
| version | 현재 1, read에서 버전과 content SHA-256 확인 |
| identity | 입력·모델·환경·옵션의 동일성 |
| status | initialized / prepared / eof |
| cursor | 압축 audio에서 재개할 정수 샘플 위치 |
| raw | 확정 창의 원본 시각 결과 |
| prompt | 다음 디코딩에 전달할 이전 토큰 일부 |
| original_boundary | cursor를 원본 영상 시각으로 해석한 경계 |
| chunks | 원본 음성 구간 start/end 샘플 지도 |
| audio_sha256, samples | prepared 음성 파일 무결성과 범위 |

`read()`는 JSON 모양·status·cursor 범위·prompt 정수·chunks 순서·raw 시간도 검증한다. `write()`는 processing/stop_requested에서만 UPSERT하며 content와 digest를 같은 트랜잭션에 쓴다.

<!-- 발췌: backend/app/checkpoints.py -->
```python
payload.update(cursor=seek, raw=raw, prompt=prompt,
               original_boundary=mapping.get_original_time(boundary) if mapping else boundary)
self.validate_raw(raw)
self.write(job['id'], payload)
pending = []
```

새 seek가 이전보다 커야 하고 pending의 끝이 새 경계를 넘지 않아야 한다. pending을 absolute로 복원해 raw에 추가하고, 이전 tokens를 prompt에 넣되 모델 문맥의 마지막 절반 범위만 유지한다. 높은 temperature 결과 뒤에는 prompt를 비우는 분기가 있다. 저장 후 pending을 비운다. 아직 창 확정이 안 된 pending은 재개 때 다시 추론될 수 있다. EOF까지 순회를 마치면 마지막 pending도 저장하고 eof·cursor=len(audio)를 기록한다. eof payload 재개는 추론 없이 raw를 반환할 수 있다.

안전한 실습으로 [test_checkpoints.py](tests/test_checkpoints.py)의 `test_repeated_pause_reopen_and_resume_excludes_confirmed_audio`를 읽는다. 합성 지도에서 cursor=32000은 압축 2초이지만 original_boundary=4초다. raw 첫 결과의 end=1초는 둘 중 어느 경계와도 같지 않다. 이 테스트의 입력 배열은 샘플 번호를 값으로 넣은 모델 대역이므로 실제 한국어 장시간 품질을 증명하지 않는다.

### 재시작 요청과 서버 재시작은 구별한다

**실습 13-3. 재개 거부와 서버 복구 정책 읽기**

<!-- 탐색: frontend/app.js | async function restartGeneration() -->
<!-- 탐색: backend/app/main.py | def restart_batch(batch_id: str -->
<!-- 탐색: backend/app/store.py | def restart(self, batch_id, discard_checkpoints=()): -->
<!-- 탐색: backend/app/store.py | def recover(self): -->

UI 재시작 → API restart_batch는 stopped 작업의 기존 repo 로컬 모델과 시작된 job의 checkpoint를 검사한다. 유효하지 않으면 409이며 `allow_from_beginning:true`를 명시한 요청만 해당 체크포인트 폐기를 허용한다. 아직 시작하지 않았던 stopped job은 재개할 진행분이 없으므로 처음부터 시작한다. Store.restart는 stopped만 queued로 돌리고 completed는 유지하며, 기존 원본/segments가 있는 stopped job은 덮지 않는다. running 상태에 반복 restart하면 False여서 중복 큐 등록하지 않는다. failed job은 별도 `/retry` 경로이며 역시 손상 checkpoint의 명시 확인을 받는다.

반면 서버 재기동의 `Store.recover()`는 다음 정책이다.

1. stop_requested → stopped.
2. processing 중 checkpoint 행이 있으면 stopped. 여기서는 identity/음성 파일 유효성까지 검사하지 않는다. 실제 재개 요청에서 검사한다.
3. stopped job이 있는 batch의 queued도 stopped, 관련 running batch도 stopped.
4. 나머지 processing/queued → failed, 남은 running batch → interrupted.
5. queued/rendering 렌더 → failed. 자동 렌더 재개는 하지 않는다.

재기동이 자동 추론 재개를 의미하지 않는다. `lifespan`은 resetter.recover → store.recover 후 새 빈 Worker 큐를 만든다. 사용자 재시작/재시도가 필요하다. 완료 commit 뒤 DB checkpoint 행은 제거하고 `cleanup_completed()`는 소유 audio.npy/UUID tmp만 정리한다. 정리 실패는 경고로 남기며 완료 자막을 되돌리지 않는다.

남은 한계는 실제 한국어 문맥의 경계 재추론 품질, 장시간 준비 비용, 라이브러리 seek 내부 의존, 물리 디스크 고갈·전원 차단, 파일 교체 경쟁이다. 체크포인트 해시와 mock 동일성만으로 모두 검증됐다고 말하지 않는다. 관련 검사는 [test_checkpoints.py](tests/test_checkpoints.py), [test_batch_control.py](tests/test_batch_control.py), [test_security_integrity.py](tests/test_security_integrity.py)의 손상 retry 확인이다.

**문제**

1. 마지막으로 표시된 자막의 end부터 재개하면 되는가?
2. 서버 재기동 뒤 stopped라면 checkpoint 내용까지 검증됐다는 뜻인가?
3. 체크포인트가 손상되면 앱이 아무 확인 없이 처음부터 다시 돌리는가?

**장 정리:** `controlGeneration/restartGeneration`, `request_stop/restart/recover`, Worker 내부 `checkpoint`, `Checkpoints.identity/open/read/write/transcribe`를 확인했다. 현재 위치는 중단 후 같은 입력·모델·옵션을 확인하고 작업을 안전한 확정 경계에서 다시 시작하는 지점이다.

**정답·해설**

1. 안 된다. 자막 end는 디코더의 확정 창 경계를 뜻하지 않는다.
2. 아니다. recover는 행 존재 기준이다. open이 실제 identity와 오디오 해시를 검사한다.
3. 아니다. 처음부터 처리할지 명시 확인이 필요하다. 다음 장은 완료된 자막을 사람이 편집하는 경로로 돌아간다.

---

<a id="ch14"></a>
## 14장. 자막 표시·영상 검수·구조 편집·사용자 사전

**학습 목표:** API 결과를 DOM으로 그리고, 초안을 바꾸고, revision을 확인해 저장하는 전 과정을 읽는다. **선수 학습:** 4장 DOM/state, 11장 현재 자막·revision, 12장 갱신. **난이도·시간:** 중급~심화, 150~210분. **열 파일 순서:** [app.js](frontend/app.js) → [video-review.js](frontend/video-review.js) → [segment-editor.js](frontend/segment-editor.js) → [main.py](backend/app/main.py) → [segment_edits.py](backend/app/segment_edits.py) → [korean-review.js](frontend/korean-review.js) → [korean_review.py](backend/app/korean_review.py) → [term_dictionary.py](backend/app/term_dictionary.py) → [dictionary-learning.js](frontend/dictionary-learning.js) → [dictionary_learning.py](backend/app/dictionary_learning.py). **도달점:** 현재 화면·미저장 초안·마지막 저장본·AI 원본을 따로 추적한다.

### 먼저 결과를 화면에 옮긴다

서버 JSON은 화면이 아니다. `loadResult(id)`가 GET `/subtitles` 결과를 state.result에 두고 Map에 saved_text를 복사한다. `renderResult()`가 현재 job이 completed인지 확인하고 각 segments로 자막 행을 만든다. 배열에서 구조를 꺼내는 `{id,text}`나 `[index,s]` 형태는 구조 분해 문법이다. 값의 순서나 속성 이름으로 필요한 부분만 꺼낸다.

**실습 14-1. 조회·영상·CC·문구 입력을 연결하기**

<!-- 탐색: frontend/app.js | async function loadResult(id) -->
<!-- 탐색: frontend/app.js | function renderResult() -->
<!-- 탐색: frontend/video-review.js | function highlight(forceFollow = false) -->
<!-- 탐색: frontend/video-review.js | async function syncCaptions() -->
<!-- 탐색: backend/app/main.py | def video_source(job_id: str): -->

SSE의 stale 판정 또는 selectJob에서 `loadResult()` 호출로 간다. `version=++state.version`은 요청 세대 번호다. 다른 영상으로 이동한 후 늦게 도착한 응답이 현재 화면을 덮지 않도록 version과 선택 ID를 비교한다. `finally`도 같은 세대만 loading을 해제한다.

`renderResult()`는 `ReviewPlayer.sync()`로 원본 영상 URL을 맞추고, 편집이면 textarea, 읽기면 텍스트 요소를 만든다. 핵심 입력 연결은 다음 표현이다.

<!-- 발췌: frontend/app.js -->
```javascript
input.oninput=()=>{state.draft.set(s.id,input.value);window.KoreanReview?.changed(s.id);window.SegmentEditor?.changed();updateControls();schedulePreview();ReviewPlayer.draftChanged();};
```

`s.id`는 수정하는 cue 식별자, input.value는 현재 문구다. 입력 이벤트는 Map을 바꾸고 사전 검수·품질 후보·초안 미리보기를 예약한다. 이 줄에 DB 저장 호출은 없다. 입력할 때마다 전체 자막 DOM을 다시 만들지 않으므로 커서와 한글 조합 상태를 유지하는 데 도움이 된다. schedulePreview는 짧은 지연 뒤 마지막 입력에 대해서만 preview를 요청한다. 이런 호출 수 제한을 debounce라고 한다.

`video-review.js`의 sync는 source API를 video.src에 연결한다. 서버 `video_source`는 DB 경로의 `regular_media_file` 검증 뒤 FileResponse를 반환하며 HEAD와 byte Range를 제공한다. Range는 영상의 필요한 바이트 구간만 읽어 이동을 돕는 HTTP 기능이다. 업로드 가능한 컨테이너라고 브라우저가 모든 코덱을 재생할 수 있는 것은 아니다. 영상 재생 실패 안내와 자막 편집 가능 여부는 분리되어 있다.

`highlight()`는 **start <= currentTime < end**인 cue만 강조한다. 공백에서 다음 자막을 미리 선택하지 않는다. jumpButton은 시간 이동 버튼, seek는 범위 확인 후 video.currentTime을 바꾸고 play를 시도한다. 자동 재생이 거부되면 사용자가 재생 버튼을 누르도록 안내한다.

`syncCaptions()`는 `/preview?format=vtt`로 현재 editPayload와 revision을 보내 VTT 문자열을 받는다. Blob URL과 `<track kind="subtitles">`를 만들어 CC로 붙인다. CC는 초안을 볼 수 있지만 다운로드는 저장본이라는 안내를 표시한다. AbortController와 request/generation 번호는 오래된 요청을 취소·무시한다. 트랙을 바꿀 때 이전 Blob URL을 해제하고 pagehide에도 정리한다. 이렇게 생성한 CC와 MP4에 픽셀로 삽입하는 자막은 별개다.

### 구조를 바꿔도 AI 원본은 재작성하지 않는다

구조 편집은 행의 수·시각·출처 관계를 바꾸는 것이다. 문구만 바꾸는 Map과 달리 `state.result.segments`의 live rows도 바뀐다. 편집 시작 때 baseline을 복사해 취소·비교·dirty 판정에 사용한다. IIFE인 `(()=>{...})()`는 내부 변수들을 별도 범위에 숨기고 필요한 메서드만 `window.SegmentEditor` 객체로 공개한다. 다른 파일은 공개 메서드를 호출한다.

**실습 14-2. 병합 초안에서 서버 저장까지 추적하기**

<!-- 탐색: frontend/app.js | $('edit').onclick -->
<!-- 탐색: frontend/segment-editor.js | function merge(id,direction) -->
<!-- 탐색: frontend/segment-editor.js | function preview(root,items,warning='') -->
<!-- 탐색: frontend/segment-editor.js | function payload() -->
<!-- 탐색: frontend/app.js | async function save() -->
<!-- 탐색: backend/app/segment_edits.py | def normalize_structure(db, job, items): -->

`$('edit').onclick` → SegmentEditor.begin → renderResult → attach의 메뉴를 읽는다. merge는 이웃 두 cue를 하나로 만들고 start/end의 외곽과 source_ids 합집합을 가진 새 `draft:<32hex>` ID를 만든다. uid는 crypto.getRandomValues를 사용한다. 화자 정보가 없으므로 같은 화자인지 사람이 확인하도록 안내한다.

preview는 `valid(items)`로 시간·길이·빈 줄·겹침 등을 검사하고 변경 전후를 보여 준다. 확인할 때 직전 serialize 값과 revision token을 비교해 열린 모달 이후 바뀐 초안을 덮지 않는다. 적용하면 undo용 snapshot을 남기되 30개/대략 8MiB 한도를 유지한다. 이 단계는 여전히 초안이다.

다른 수동 기능의 실제 입력·효과도 함께 찾는다.

| 함수 | 사용자 입력 → 초안 결과 | 주의 |
|---|---|---|
| `split(id)` | 문구 커서 위치와 수동 시각 → 두 새 cue | 서로게이트 문자 중간을 거부, 시간 자동 추천 없음 |
| `timeEdit(id)` | HH:MM:SS.mmm 시작·끝 → 같은 cue 시간 변경 | 이웃과 겹침·영상 길이 검사 |
| `add(start,end)` | 공백 범위 안 시각·문구 → source_ids=[] 새 cue | 실제 발화 여부는 사람 확인 |
| `undo()` | 직전 구조 snapshot → live rows 복원 | 일반 textarea 문자 Undo와 다른 이력 |
| `cancel()` | baseline 복사 → 구조 취소 | 저장 DB를 과거 revision으로 되돌리는 기능 아님 |
| `compare(root)` | original_segments와 저장 구조 전체 비교 | 구조가 다르면 행별 대응을 추정하지 않음 |

`payload()`는 structureChanged면 `{changes:[],segments:serialize()}`, 아니면 텍스트 changes만 낸다. 두 방식을 한 요청에 섞지 않는다. `app.js save()`는 한글 조합 중이면 먼저 입력 완료를 요구하고 PUT `/subtitles`에 revision+payload를 보낸다. `main.py save()` → `Store.save()` → `normalize_structure()`를 따라간다.

서버 normalize_structure는 현재 ID 또는 유효한 draft ID, 중복, 유한수, 양의 길이, 영상 범위, 시작 순서, 겹침, baseline에 있는 source_ids인지 검사한다. 각 저장 행에 sequence를 다시 주고 original_text는 source_ids가 가리키는 AI 기준 문구를 연결한다. source_ids가 빈 수동 추가는 원본 문구가 빈 문자열이다. 구조 snapshot은 revisions에 저장하고 원래 segments의 AI 문구·시간을 덮지 않는다.

서버 응답이 오는 동안 사용자가 계속 입력했을 수 있다. SegmentEditor.accepted와 app save는 저장 기준만 앞으로 옮기고 그 이후 live 문구·시각·조합 상태를 보존한다. 남은 dirty가 있으면 편집을 계속한다. “저장 완료 응답이 왔으니 현재 textarea를 응답으로 전부 덮는다”는 구현이 아니다. 서버 revision 충돌이면 초안을 지우지 않고 오류를 표시한다. 복잡한 입력·물리 IME 전체는 미검증으로 남는다.

### 사용자 사전은 받아쓰기 모델을 학습시키지 않는다

이 앱의 사전 검수는 CSV의 “오인식 표현 → 교정 표현” 매핑을 찾는 기능이다. 명시된 표현만 주황색으로 보여 주며 클릭하면 초안에 반영한다. 자동 맞춤법 검사·Whisper 가중치 재학습·모든 오타 자동 수정과 다르다. `DictionaryLearning`이라는 이름도 실제 사용자 수정에서 작은 후보를 추출해 CSV에 선택 등록한다는 뜻이다.

**실습 14-3. 사전 검수와 선택 등록을 한 번에 잇기**

<!-- 탐색: frontend/korean-review.js | async function run() -->
<!-- 탐색: backend/app/main.py | def review(job_id: str, body: ReviewBody): -->
<!-- 탐색: backend/app/korean_review.py | def analyze(self, text): -->
<!-- 탐색: backend/app/term_dictionary.py | def load(self): -->
<!-- 탐색: frontend/dictionary-learning.js | function afterSave(job,revision,excluded) -->
<!-- 탐색: backend/app/dictionary_learning.py | def saved_edits(self, store, job_id, revision, excluded): -->
<!-- 탐색: backend/app/term_dictionary.py | def append_pairs(self, pairs, expected_version): -->

`KoreanReview.attach()`는 textarea 뒤에 같은 글꼴·크기의 mark 레이어를 붙이고 compositionstart/end·scroll·ResizeObserver를 연결한다. run은 입력을 모아 POST `/review`로 보내며 한 번에 최대 8구간·합계 2000자·구간 1000자 제한에 맞춘다. 긴 구간은 수동 확인 안내다. UI의 stale text/generation 검사와 서버의 revision/ID 검사를 둘 다 읽는다. 미저장 draft ID도 정해진 형식이면 텍스트 전용 검수에 허용한다.

Python `KoreanReview.review()`는 비차단 Lock을 잡고 dictionary.load의 해시가 바뀌면 최대 128개 텍스트 캐시를 비운다. analyze → dictionary.inspect는 정규식 경계와 한국어 조사 규칙으로 등록 표현을 찾는다. 긴 다른 단어의 일부를 무조건 교정하지 않는다. Python 문자열 위치는 유니코드 코드 포인트 기준이지만 JavaScript textarea 인덱스는 UTF-16 코드 단위이므로 analyze의 `index()`가 UTF-16 길이로 바꿔 반환한다. 이모지가 앞에 있을 때 위치가 어긋나는 일을 막는 실제 연결점이다.

CSV 기본 경로는 소스 `backend/dictionaries/korean_terms.csv`이며 root와 무관하다. 현재 저장소에서는 실제 CSV가 Git ignore 대상이고 [빈 예제](backend/dictionaries/korean_terms.example.csv)만 배포 스키마다. 이 책은 실제 행을 열지 않는다. `load()`는 UTF-8/BOM, 정확한 `incorrect,correct` 헤더, 1MiB·10000행 한도, 비어 있거나 앞뒤 공백·중복 오인식·정답 충돌 등을 검사한다. 보존된 [korean_terms.json](backend/dictionaries/korean_terms.json)은 현재 자동 대체 입력이 아니다. CSV 오류이면 503 안내를 주되 자막 편집·저장 경로는 유지한다.

JS apply는 리뷰했던 문구와 현재 입력이 같은지 확인하고 지정 범위만 초안으로 교체한다. 기존 textarea Undo를 보존하려 `document.execCommand('insertText')`를 시도하고 실패하면 setRangeText fallback을 쓴다. DB 쓰기는 여전히 save 버튼이 맡는다.

저장 성공 후 `DictionaryLearning.afterSave()` → `/dictionary-candidates` → `saved_edits()`는 이전 revision과 최신 저장본을 비교한다. `extract_pairs()`는 작은 replace만 후보로 내며 긴 재작성·삽입·모호한 후보·구조 변경 등은 제외한다. 사용자가 이미 사전 제안으로 적용한 쌍도 exclusions로 제외한다. UI 체크박스는 기본 미선택이다. 선택 후 `/dictionary-register`에서 현재 저장 수정의 실제 후보인지, CSV dictionary_version이 일치하는지 다시 확인한다.

`append_pairs()`는 기존 raw를 보존해 추가 bytes를 만들고 임시 파일 전체 검증 → `backend/dictionaries/backups/`에 원본 xb 백업 → 버전 재확인 → os.replace 순서로 교체한다. CSV는 자막 DB와 별도 저장소다. CSV 쓰기 실패 때문에 이미 성공한 자막 저장을 되돌리지 않는다. 마지막 재확인과 외부 편집기의 교체 사이 TOCTOU까지 완전히 없애는 것은 아니다.

### 안전한 실습과 연결

실제 CSV를 수정하지 않고 학습용 표현 A→B가 있다고 가정한다. 리뷰 응답이 온 뒤 사용자가 A를 지웠다면 JS apply가 왜 거부되어야 하는지 적는다. 이어 병합 후 source_ids가 두 baseline ID를 가리키는지, 수동 추가가 빈 목록인지를 종이에 그린다. TXT/SRT/VTT/SMI 탭은 같은 자막을 다른 형식으로 보여 주며 탭별 독립 DB를 만들지 않는다. `ReviewTools.loadText`는 `/preview?format=txt`의 읽기 전용 문자열을 보여 준다.

관련 검사는 [test_segment_edits.py](tests/test_segment_edits.py), [test_korean_review.py](tests/test_korean_review.py), [test_dictionary_learning.py](tests/test_dictionary_learning.py), [test_dictionary_deployment.py](tests/test_dictionary_deployment.py), [test_video_review.py](tests/test_video_review.py), [segment_editor_browser.py](tests/segment_editor_browser.py), [korean_review_browser.py](tests/korean_review_browser.py), [dictionary_learning_browser.py](tests/dictionary_learning_browser.py)다. 브라우저·Mock·실제 물리 입력 시험의 범위를 따로 판단한다.

**문제**

1. textarea에 입력하면 어느 상태가 바뀌며 언제 DB가 바뀌는가?
2. 구조 편집의 source_ids는 무엇을 가리키는가?
3. CSV 등록 실패가 자막 저장 실패를 뜻하는가?
4. VTT CC에서 초안이 보이면 다운로드에도 자동 포함되는가?

**장 정리:** `loadResult/renderResult/save`, `ReviewPlayer.syncCaptions/highlight`, `SegmentEditor.begin/preview/payload/accepted`, `normalize_structure`, 사전 검수·후보·등록 전체를 확인했다. 현재 위치는 사람이 확인한 저장 revision이 만들어진 지점이다.

**정답·해설**

1. state.draft와 편집기의 live rows가 바뀐다. PUT 저장과 Store.save commit 때 DB가 바뀐다.
2. 원래 생성 기준 segments의 ID다. 이전 구조 revision의 새 draft ID를 AI 출처로 임의 지정할 수 없다.
3. 아니다. 별도 요청·별도 저장소다.
4. 아니다. preview는 초안, download는 저장 snapshot을 쓴다. 다음 장은 저장본을 실제 파일 bytes로 만든다.

---

<a id="ch15"></a>
## 15장. TXT·SRT·VTT·SMI, MP4, ZIP 다운로드

**학습 목표:** 공통 직렬화·저장 revision 고정·렌더 재사용·ZIP 전송 수명을 이해한다. **선수 학습:** 11장 current_segments와 14장 저장/초안. **난이도·시간:** 중급~심화, 120~170분. **열 파일 순서:** [app.js](frontend/app.js) → [main.py](backend/app/main.py) → [store.py](backend/app/store.py) → [download_names.py](backend/app/download_names.py) → [worker.py](backend/app/worker.py) → [batch-download.js](frontend/batch-download.js) → [batch_download.py](backend/app/batch_download.py). **도달점:** 화면·개별 파일·ZIP·MP4가 어떤 저장본을 쓰는지 판단한다.

### 직렬화란 데이터를 파일 규칙으로 바꾸는 일이다

자막 목록은 start/end/saved_text를 가진 객체다. 파일마다 정한 문자·시간 표기를 사용해 bytes로 바꿔야 한다. 이 변환을 직렬화라고 한다. JSON도 직렬화의 한 종류였지만 자막 다운로드는 파일 형식별 별도 규칙이다. `export_text(segments,fmt,encoding)` 한 함수를 개별 다운로드·미리보기·렌더·ZIP이 공유한다.

**실습 15-1. 저장본 조회에서 응답 bytes와 파일명까지 따라가기**

<!-- 탐색: frontend/app.js | async function download(fmt) -->
<!-- 탐색: backend/app/main.py | def download(job_id: str, format: str -->
<!-- 탐색: backend/app/store.py | def export_text(segments, fmt, encoding='utf-8'): -->
<!-- 탐색: backend/app/download_names.py | def download_filename(job, extension, number=1): -->

JS download는 dirty이면 마지막 저장본을 받을지 확인한다. GET `/download?format=...&encoding=...`는 body에 초안을 보내지 않는다. 서버는 Store.result로 일관된 조회 결과를 얻고 completed인지 검사한다. export_text는 result.segments의 saved_text를 사용해 bytes를 반환한다. 프론트는 response.blob → object URL → 임시 anchor의 click으로 저장을 시작하고 60초 뒤 URL을 해제한다. 서버에 모든 TXT/SRT 파일을 미리 영구 생성하는 구조는 아니다.

| 지원 형식 | 실제 생성 규칙 | 주의·예외 |
|---|---|---|
| TXT | 문구별 줄바꿈, UTF-8 BOM(`utf-8-sig`) | 시간 정보 없음. 비어 있지 않으면 마지막 개행 |
| SRT | 번호, `HH:MM:SS,mmm --> ...`, 문구, 빈 줄 | UTF-8. timestamp가 밀리초 반올림 |
| VTT | `WEBVTT` 헤더, 점 소수점 시각, cue | timed_cues의 최소 1ms, 문구 태그 escape, 빈 줄 대체 |
| SMI | SAMI/HEAD/STYLE/BODY, ms 단위 SYNC | UTF-8 또는 CP949만 지원, 종료·공백 명시 처리 |
| MP4 | 저장본 SRT를 영상 픽셀에 삽입 | FFmpeg/libass·코덱·한글 폰트 필요 |
| ZIP | 선택 형식의 완료 저장본들을 묶음 | CSV 자막 export는 없음 |

CSV는 사용자 사전 입력·선택 등록 형식이며 자막 다운로드 메뉴/serializer 형식이 아니다. ASS 다운로드도 없다. `fmt`가 다른 값이면 DomainError다. CP949는 SMI만 허용하고 표현할 수 없는 문자는 조용히 버리지 않고 오류로 안내한다.

<!-- 발췌: backend/app/store.py -->
```python
if fmt == 'txt':
    return ('\n'.join(s['saved_text'] for s in segments) + ('\n' if segments else '')).encode('utf-8-sig')
```

`join`은 여러 문구 사이에 개행을 넣어 문자열 하나로 만들고 encode는 문자에서 bytes로 바꾼다. TXT는 시간 표시를 삭제하는 것이 아니라 애초 파일에 시간을 싣지 않는 것이다. VTT/SMI는 `timed_cues()`로 유효한 시각과 순서를 검사하고 시작·끝 ms를 만든다. SMI `sami_events()`는 start/end 이벤트를 시간순으로 훑으며 현재 활성 cue 집합을 관리한다. 종료 뒤 빈 집합이면 `&nbsp;`로 지워 이전 자막이 공백 전체에 계속 표시되는 일을 방지한다. 이웃이 같은 시각에 시작하면 새 cue는 유지하고 중첩 cue도 합친다.

`download_filename()`은 저장 name의 stem, model 표기, 분할 기준, batch_created의 KST 시각으로 이름을 만든다. 금지문자·Windows 예약 이름·NFC 정규화·UTF-8 길이 예산과 중복 번호를 처리한다. 지금 다운로드한 시각으로 저장된 작업 일시를 바꾸지 않는다. Store.download_name의 JOIN에서 batch_created가 들어오는 정의/호출 관계도 확인한다. 실제 영상 파일 이름을 이 함수가 변경하지 않는다.

미리보기 `/preview`도 같은 export_text를 쓰지만 Store.preview가 초안 overlay만 적용한 읽기 결과를 반환한다. `preview_labels()`는 탭별 시각 라벨을 만든다. 프론트의 timecode만 보고 다운로드의 모든 반올림 규칙이 같다고 가정하지 않는다. TXT 문자열 preview에서는 BOM을 decode로 제거해 표시한다.

### MP4는 revision별 작업이다

**실습 15-2. 렌더 요청의 SRT snapshot과 캐시 읽기**

<!-- 탐색: frontend/app.js | async function renderMp4() -->
<!-- 탐색: backend/app/main.py | def render(job_id: str, body: RenderBody): -->
<!-- 탐색: backend/app/store.py | def create_render(self, job_id, revision): -->
<!-- 탐색: backend/app/worker.py | def render(self, render_id, srt -->
<!-- 탐색: frontend/app.js | async function pollRender() -->

renderMp4는 편집 중에는 먼저 저장·취소하도록 요구하고 현재 저장 revision을 보낸다. 서버 create_render는 completed와 최신 revision, 초기화 상태를 검사한다. 같은 job/revision의 queued·rendering은 기존 작업을 반환한다. completed 렌더도 파일이 있고 크기가 0보다 크면 재사용한다. 파일이 사라졌다면 실패로 표시하고 새 렌더를 만든다.

새 렌더일 때 `return render, export_text(rows,'srt')`가 **현재 저장본 SRT bytes**를 고정한다. main은 srt가 None이 아닐 때만 `submit_render`로 큐에 넣는다. Worker는 나중에 이 bytes를 captions.srt로 쓰므로 중간에 더 최신 revision이 저장되어도 진행 중 렌더 내용은 요청 당시 버전이다. 새로운 revision에서는 별도 렌더가 필요하다.

8장에서 읽은 FFmpeg 명령과 partial→final을 다시 본다. 가용성 검사에는 subtitles 필터가 있어도 실제 코덱·폰트·디스크 문제로 render가 실패할 수 있다. UI는 GET `/api/renders/{render_id}`를 약 1초 주기로 polling하고 completed면 `/download`를 요청한다. polling은 매번 별도 HTTP 조회를 하는 방식으로 SSE와 다르다. localStorage는 진행 중 render ID를 기억한다. 서버 재시작 시 queued/rendering은 failed이며 자동 재렌더하지 않는다.

### ZIP은 준비·사용·정리를 함께 설계한다

**실습 15-3. ZIP 계획에서 전송 종료까지 추적하기**

<!-- 탐색: frontend/batch-download.js | async function confirmPlan() -->
<!-- 탐색: backend/app/batch_download.py | def _plan(self, db, batch_id, fmt, encoding): -->
<!-- 탐색: backend/app/batch_download.py | def _snapshot(self, task): -->
<!-- 탐색: backend/app/batch_download.py | def _build(self, task): -->
<!-- 탐색: backend/app/main.py | async def batch_download_file(download_id: str, request: Request): -->
<!-- 탐색: backend/app/batch_download.py | def release(self, task, complete): -->

UI는 2개 이상이고 시작된 batch에서 일괄 메뉴를 보여 주며 완료 수와 제외 수를 표시한다. 이것은 UI 조건이고 서버 API의 필수 최소 개수와 동일하지 않다. confirmPlan → GET `/download-plan`은 completed이고 현재 자막 행이 있는 job만 포함한다. 원시 인식이 빈 완료 영상은 ZIP 대상에서 제외될 수 있다. `archive_names()`는 평평하고 대소문자 비교에도 중복 없는 파일명을 만든다.

`plan_key`는 batch/format/encoding/jobs 상태·revision 등을 해시한 확인 지문이다. POST `/downloads`는 plan_key와 필요 시 allow_partial을 받아 상태 변화가 있으면 409로 재확인을 요구한다. 암호나 사용자 권한 토큰이 아니다. BatchDownloads는 비종료 준비 작업 하나만 허용하며 task 상태는 메모리에 둔다.

호출 관계는 `start` → 자체 큐 → `_run` → `_build` → `_snapshot`이다. `_snapshot`은 DB 읽기 트랜잭션에서 plan을 다시 확인하고 각 파일의 serializer bytes를 `<job_id>.caption`으로 동결한다. 이후 편집을 같은 ZIP에 섞지 않는다. MP4 형식이면 `_render`가 해당 revision 렌더를 재사용하거나 frozen SRT로 같은 Worker 큐에 요청하고 기다린다. ZIP 자체 스레드에서 FFmpeg를 바로 실행하지 않는다.

`_build`는 합계 크기·여유 공간·취소를 확인하고 ZipFile을 디스크에 쓴다. 자막은 ZIP_DEFLATED, 이미 압축된 MP4는 ZIP_STORED다. 1MiB 조각으로 복사하고 Zip64를 허용한다. 임시 `partial.zip`을 성공 후 `download.zip`으로 바꾸고 준비 expires를 현재+TTL로 잡는다. 거대한 ZIP 전체를 RAM buffer에 만들지는 않지만 개별 serializer bytes는 메모리를 쓴다.

GET `/api/batch-downloads/{download_id}/file`은 acquire로 **lease**를 얻는다. lease는 전송 중 파일을 지우지 않게 하는 사용 표시다. 같은 ZIP의 중복 lease는 거부한다. StreamingResponse는 파일 조각을 읽다가 연결 해제·취소를 확인하고 finally의 release에서 상태를 downloaded 또는 cancelled로 바꾸고 소유 폴더를 정리한다. background release는 중복 호출에도 lease가 없으면 돌아온다. 서버 전송 완료와 사용자의 디스크에 최종 저장 성공은 동일한 보장이 아니다.

ready ZIP은 TTL 만료 시 expired가 되고 전송이 끝나거나 취소돼도 정리된다. 준비 스레드가 빈 큐를 주기적으로 확인하거나 상태 조회할 때 cleanup을 호출한다. task 식별자는 메모리에 있으므로 서버 재시작 뒤에는 다시 준비해야 한다. 시작 시 UUID와 `.batch-export` marker가 있는 자체 잔여 폴더만 정리 대상으로 삼는다. 모델·영상 원본을 일반 완료 후 자동 삭제하는 기능은 아니다.

관련 검사는 [test_four_formats.py](tests/test_four_formats.py), [test_webvtt.py](tests/test_webvtt.py), [test_batch_download.py](tests/test_batch_download.py), [test_download_names.py](tests/test_download_names.py), [test_worker_render_limits.py](tests/test_worker_render_limits.py), [batch_download_browser.py](tests/batch_download_browser.py)다. 이 작업에서 순수 출력·이름·분할 테스트 14개를 실행했으며 실제 MP4·브라우저 전수를 재실행한 것은 아니다.

안전한 실습: 저장 r2, 화면 초안 r2+편집, 기존 렌더 r1을 종이에 둔다. TXT GET은 r2, preview는 초안, 새 렌더 요청은 r2, r1 파일은 r1이라는 답을 스스로 붙인다. SMI에서 2초 종료·12초 다음 시작이면 2초에 빈 표시 이벤트가 필요함도 serializer로 확인한다.

**문제**

1. CSV 자막 다운로드가 구현되어 있는가?
2. SMI에서 빈 SYNC는 왜 필요한가?
3. 렌더 중 r3를 저장하면 이미 큐에 넣은 r2 SRT가 바뀌는가?
4. ZIP plan 조회 후 저장 revision이 달라지면 어떻게 되는가?

**장 정리:** `download/export_text/timed_cues/sami_events/download_filename`, `create_render/submit_render/pollRender`, `BatchDownloads._plan/_snapshot/_build/acquire/release`를 확인했다. 현재 위치는 저장 결과가 파일 bytes·MP4·ZIP으로 전달되는 마지막 단계다.

**정답·해설**

1. 없다. 현재 자막 형식은 TXT/SRT/VTT/SMI다. CSV는 사전이다.
2. 종료 후 긴 공백에서 이전 문구가 계속 남지 않게 지우기 위해서다.
3. 아니다. 요청 시 SRT bytes를 고정했다.
4. plan_key 재확인에서 409로 거부하고 다시 계획을 보게 한다. 다음 장은 이 파일들과 DB를 명시적으로 정리하는 기능을 읽는다.

---

<a id="ch16"></a>
## 16장. 작업 초기화와 실패에서 회복하기

**학습 목표:** 초기화 대상·계획·격리·DB 삭제·최종 제거·재시도의 단계를 구별한다. **선수 학습:** 11장 저장, 13장 stopped, 15장 렌더/ZIP. **난이도·시간:** 심화, 90~130분. **열 파일 순서:** [app.js](frontend/app.js) → [main.py](backend/app/main.py) → [reset_jobs.py](backend/app/reset_jobs.py) → [store.py](backend/app/store.py) → [worker.py](backend/app/worker.py). **도달점:** 오류 때 무엇을 남겨야 재시도가 가능한지 설명한다.

### ‘새 작업’과 ‘작업 초기화’는 다른 행동이다

새 작업은 `openBatch('')`로 화면 선택을 비우는 동작이고 기존 DB·영상을 지우지 않는다. 초기화는 해당 batch의 서버 복사 영상·부분/완료 자막·수정본·렌더·ZIP·checkpoint·이력을 영구 제거한다. batch 안에 completed 영상이 섞여 있다면 그것도 초기화 대상이다. 임의 completed 작업 하나만 삭제하거나 전체 공간을 자동 정리하는 일반 관리 기능은 없다.

**실습 16-1. 삭제 계획을 읽되 실행하지 않기**

<!-- 탐색: frontend/app.js | const plan=await api(`/api/batches/${id}/reset-plan`); -->
<!-- 탐색: backend/app/main.py | class ResetBody(BaseModel): -->
<!-- 탐색: backend/app/reset_jobs.py | def manifest(self,batch_id): -->
<!-- 탐색: backend/app/reset_jobs.py | def validate_path(self, path): -->

`controlGeneration()`의 stopped/reset_failed 분기는 GET reset-plan → confirm → POST reset이다. API ResetBody는 64자 plan_key와 `confirm: Literal[True]`를 요구한다. **실습에서는 코드를 읽기만 한다.** 운영 화면에서 이 확인을 통과하지 않는다.

`ResetJobs.manifest()`는 최초 계획을 stopped batch에서만 만든다. jobs에 queued/processing/stop_requested가 있거나 렌더가 활성 상태이거나 ZIP 준비·전송 lease가 있으면 막는다. 각 업로드 경로가 uploads 바로 아래의 `job_id+허용확장자`인지, 다른 batch가 공유하는지 확인한다. 렌더 폴더·모델/분할 metadata·checkpoint·해당 batch ZIP 소유 폴더를 목록으로 만든다. 모델 가중치·공용 CSV·백업·사용자 PC 원본은 이 소유 목록에 없다.

`validate_path()`는 허용 루트 내부이고 루트 자체가 아닌지, resolve 후 동일 경로인지, symlink/junction·하드링크가 없는지 확인한다. 디렉터리 내부도 followlinks=False로 검사한다. manifest는 크기·mtime fingerprint, job ID/revision/state와 이름을 묶고 packed JSON의 SHA-256을 plan_key로 만든다. reset 직전에 manifest를 다시 만들므로 계획 이후 편집·파일 변화가 있으면 거부한다. 같은 계정의 공격적 파일 교체를 모든 순간 막는 OS 샌드박스는 아니다.

<!-- 발췌: backend/app/reset_jobs.py -->
```python
if data['plan_key']!=plan_key: raise DomainError('초기화 대상이 변경됐습니다. 삭제 내역을 다시 확인해주세요.',409)
```

이 줄은 `reset()`의 최초 계획 재확인이다. `data`는 다시 계산한 manifest, `plan_key`는 사용자가 확인한 요청 입력이다. 다르면 아직 intent를 만들기 전에 중단한다. 비슷한 요청이라도 확인한 파일 집합이 바뀌었다면 삭제하지 않는다는 계약이다.

### 파일 시스템과 DB 사이에 journal을 둔다

DB rollback만으로 이미 이동한 영상 파일이 되돌아오지는 않는다. 그래서 먼저 “어디까지 정리했는지” 기록인 reset_intents를 영속화하고 재시작 때 마무리한다. 이것은 사용자가 취소하면 원상복구하는 휴지통 기능과 다르다. 격리는 최종 삭제 전 복구 가능한 진행 기록을 유지하기 위한 절차다.

**실습 16-2. 중간 실패 후 재개 경로와 Worker 실패 경로 비교하기**

<!-- 탐색: backend/app/reset_jobs.py | def reset(self,batch_id,plan_key): -->
<!-- 탐색: backend/app/reset_jobs.py | def finish(self,batch_id): -->
<!-- 탐색: backend/app/reset_jobs.py | def recover(self): -->
<!-- 탐색: backend/app/worker.py | def _recover_safely(self, item, original): -->

아래 순서를 실제 finish 본문과 대조한다.

```mermaid
flowchart TD
    P[stopped와 plan_key 확인] --> I[reset_intents moving 및 batch resetting]
    I --> M[소유 파일을 data/reset_trash 아래 격리]
    M --> D[트랜잭션에서 deleting 설정 후 자막과 jobs 삭제]
    D --> U[reset_intents purging]
    U --> F[격리 경로 재검증 후 제거]
    F --> E[batches 삭제 및 intent done]
    M --> X[오류면 reset_failed와 journal 유지]
    U --> X
    X --> R[동일 계획 재시도 또는 시작 시 recover]
    R --> M
```

마지막 재시도 화살표는 정책 개요다. 실제로는 intent.state가 moving이면 이동과 DB 삭제를 진행하고 purging이면 곧바로 남은 제거 단계로 간다. 이미 옮겨진 source가 없으면 다시 옮기지 않는다. 기존 target까지 있으면 모호하므로 실패시킨다. DB 삭제 트랜잭션 안 deleting 상태만 recognition_no_delete trigger의 예외를 연다. 자식 테이블들 → jobs → 마지막 batches 순서로 관계를 지킨다.

격리 폴더가 전용 trash 루트 안에 그대로 있는지와 내부 링크를 확인한 뒤 rmtree한다. 실패하면 `reset_failed`와 error를 남기고 503을 반환한다. 재시도는 같은 intent/plan_key로 마무리하고, done이면 중복 호출도 reset_complete를 반환한다. startup의 resetter.recover가 미완료 intent들을 먼저 처리한다. reset_failed에서는 저장·렌더·ZIP을 제한해 일부 삭제 상태를 정상 완료 작업처럼 사용하지 못하게 한다.

비교해서 Worker `_recover_safely()`는 오류 난 batch의 미완료 jobs를 실패 처리하고 stop_requested를 정리하거나 render를 failed로 기록한다. 두 번 기록 실패하면 fault와 blocked를 공개한다. 무한 재추론·무한 파일 정리를 하지 않는다. ZIP `_cleanup_task()`는 정리 실패를 cleanup_error로 남겨 원래 오류를 덮거나 ZIP 스레드를 죽이지 않으려 한다.

안전한 실습: rename 두 번째에서 실패한 상황과 DB 삭제 후 trash purge에서 실패한 상황을 종이에 비교한다. 어느 경우에 jobs 행이 남는지, intent가 moving/purging 중 어느 상태인지 `finish()` 분기를 통해 답한다. 실제 폴더를 만들거나 지우지 않는다. 관련 검사는 [test_reset_jobs.py](tests/test_reset_jobs.py)의 rename/DB/purge 실패 주입, [test_worker_recovery.py](tests/test_worker_recovery.py), [test_security_integrity.py](tests/test_security_integrity.py)의 ZIP 정리 실패다.

**문제**

1. 새 작업 버튼은 기존 batch를 삭제하는가?
2. 현재 batch에 완료 영상이 있어도 stopped 초기화에서 보존되는가?
3. trash 제거 실패 뒤 DB만 임의로 고치면 안전한가?

**장 정리:** `controlGeneration`, `ResetBody`, `ResetJobs.manifest/validate_path/reset/finish/recover`, `_recover_safely`를 확인했다. 현재 위치는 결과의 수명 끝과 실패 시 진행 기록의 보존이다.

**정답·해설**

1. 아니다. 화면 선택만 비운다.
2. 아니다. 확인한 batch의 완료·부분 결과 모두 대상이다. 다른 batch·모델·사전·PC 원본은 대상이 아니다.
3. 안 된다. 파일 이동·삭제와 journal을 함께 이해하고 같은 복구 절차를 따라야 한다. 다음 장에서는 지금까지의 전체 연결을 처음부터 다시 추적한다.

---

<a id="ch17"></a>
## 17장. 웹페이지 접속부터 다운로드까지 한 흐름으로 추적하기

**학습 목표:** 지금까지 배운 정의·호출·데이터·저장·화면을 한 시나리오로 연결한다. **선수 학습:** 1~16장 전체, 특히 7·9·11·14·15장. **난이도·시간:** 종합, 120~180분. **열 파일 순서:** [main.py](backend/app/main.py) → [index.html](frontend/index.html) → [app.js](frontend/app.js) → [upload_guard.py](backend/app/upload_guard.py) → [store.py](backend/app/store.py) → [worker.py](backend/app/worker.py) → [checkpoints.py](backend/app/checkpoints.py) → [segmentation.py](backend/app/segmentation.py) → main/app → [segment-editor.js](frontend/segment-editor.js) → [segment_edits.py](backend/app/segment_edits.py) → store/main/app → [batch_download.py](backend/app/batch_download.py). **도달점:** 이 장의 안내만으로 주요 파일 사이를 다시 이동한다.

### 학습 시나리오를 고정한다

준비된 별도 환경에서 가상의 `연습2.mp4` 한 개를 등록하고 Small·5초 목표 분할로 생성한 뒤 문구 하나를 저장하고 SRT를 받는 상황을 추적한다. **이 장의 본 실습은 코드와 종이에만 실행**한다. 실제 입력 영상과 모델을 사용한 시험 결과가 아니다. 아래의 bid/jid/rid는 각각 batch/job/render의 가상 식별자이며 코드에 고정된 문자열이 아니다.

5초를 고르는 이유는 실제 단어 시각 옵션과 시간 후처리까지 한 번에 복습하기 위해서다. 자동 모드를 택하면 raw를 deepcopy하는 경로로 짧아진다. 적응형은 10장에서 따로 읽은 검증·audit 분기로 대체한다.

### 전 과정을 그린 시퀀스

```mermaid
sequenceDiagram
    actor U as 사용자
    participant B as 브라우저 app.js
    participant A as FastAPI main.py
    participant S as Store SQLite
    participant W as Worker 큐와 스레드
    participant C as Checkpoints
    participant M as faster-whisper
    participant F as FFmpeg
    U->>A: GET /
    A-->>B: index.html 및 assets
    B->>A: GET /api/config 및 batches
    A-->>B: token 모델과 작업 목록
    U->>B: 영상 선택
    B->>A: XHR multipart POST /api/uploads
    A->>A: UploadGuard 후 파일 저장과 probe
    A->>S: register entries
    S-->>A: draft batch와 waiting jobs
    A-->>B: accepted rejected batch
    B->>A: EventSource GET events
    U->>B: Small 및 5초 선택 후 시작
    B->>A: POST start JSON
    A->>S: start 모델과 time 설정 고정
    A->>W: submit_batch bid
    A-->>B: running snapshot
    W->>S: claim_job jid
    W->>C: open identity
    W->>M: 로컬 WhisperModel 로딩
    W->>C: transcribe
    C->>C: decode_audio VAD audio.npy
    C->>M: transcribe audio와 word_timestamps
    loop 디코더 결과 순회
        M-->>C: segment seek words tokens
        C->>S: 확정 창 checkpoint와 진행 저장
        A->>S: 약 1초마다 batch 읽기
        A-->>B: SSE snapshot
    end
    C-->>W: 원본 시각 raw 목록
    W->>S: complete raw와 분할 결과 저장
    W->>S: finish_batch
    A-->>B: SSE completed
    B->>A: GET subtitles
    A->>S: result current_segments
    A-->>B: 원본과 저장본
    U->>B: 문구 또는 구조 초안 편집
    B->>A: POST preview revision과 초안
    A-->>B: 공통 serializer 미리보기
    U->>B: 변경 저장
    B->>A: PUT subtitles revision과 payload
    A->>S: save 검증과 revision 증가
    A-->>B: 같은 트랜잭션 결과
    U->>B: SRT 다운로드
    B->>A: GET download format=srt
    A->>S: 저장 snapshot 조회
    A-->>B: export_text bytes
    opt 저장본 MP4도 요청
        B->>A: POST render revision
        A->>S: create_render 및 SRT 고정
        A->>W: submit_render rid와 SRT
        W->>F: 원본과 captions.srt로 인코딩
        F-->>W: partial.mp4
        W->>S: 완료 path 기록
        B->>A: render 상태 polling 후 download
        A-->>B: FileResponse MP4
    end
```

위 loop는 별도 SSE 요청이 추론과 독립적으로 실행되는 관계를 한 그림에 합친 것이다. 모델이 segment를 반환할 때마다 main의 SSE 함수를 직접 호출하는 것은 아니다. FFmpeg 참가자는 선택적 MP4 단계다. 정상 ASR의 디코딩은 Checkpoints의 라이브러리 호출이다. SQLite를 읽는 FastAPI 스레드와 Worker가 같은 DB 파일에 접근하지만 같은 연결 객체 하나를 공유하는 구조는 아니다.

### 실습 17-1. 화면에서 파일 등록까지, 실제 탭 이동하기

<!-- 탐색: backend/app/main.py | def index(request: Request): -->
<!-- 탐색: frontend/index.html | assets/app.js -->
<!-- 탐색: frontend/app.js | async function uploadFiles(items) -->
<!-- 탐색: backend/app/upload_guard.py | async def __call__(self, scope, receive, send): -->

다음 표는 **읽는 순서**다. 각 행에서 Ctrl+P → 파일 경로, Ctrl+F → 검색어를 사용한다. 같은 파일 행이면 탭을 유지하고 검색어만 바꾼다. 다음 행으로 이동하는 이유가 마지막 칸에 있다.

| 단계 | 지금 열 파일·찾을 코드 | 들어오는 값 → 실제 결과 | 다음으로 이동하는 이유 |
|---|---|---|---|
| 1 | [main.py](backend/app/main.py) `def index(request: Request):` | GET / → base를 맞춘 HTMLResponse | 브라우저가 받은 문서를 보러 간다 |
| 2 | [index.html](frontend/index.html) `assets/app.js` | defer 스크립트 순서와 `id="files-input"` | 요소를 쓰는 JS의 초기화를 읽는다 |
| 3 | [app.js](frontend/app.js) `async function init()` | config.token/models → 버튼, 이력, openBatch | 사용자 파일 선택 이벤트를 찾는다 |
| 4 | 같은 파일 `$('choose-files').onclick` → `async function uploadFiles(items)` | files input → `{file,path}` 목록 → FormData | 전송은 XHR이므로 실제 수신 앞단으로 간다 |
| 5 | [upload_guard.py](backend/app/upload_guard.py) `async def __call__` → `bounded_receive` | HTTP 조각 → 크기·공간 확인 또는 413/507 등 | 파싱 뒤의 route 함수를 읽는다 |
| 6 | [main.py](backend/app/main.py) `def uploads(files:` → `probe(path)` | UploadFile·relative_paths → UUID 파일·digest·duration·entries | 메타데이터가 작업 행이 되는 곳으로 간다 |
| 7 | [store.py](backend/app/store.py) `def register` → `_sort` | entries → draft bid, waiting jid, position | 응답을 받은 브라우저 상태를 확인한다 |
| 8 | [app.js](frontend/app.js) `async function uploadFiles(items)`의 result 처리 | batch·accepted·rejected → 목록/이력/SSE 연결 | 이제 시작 버튼이 활성화될 근거를 갖췄다 |

가상 관찰 결과를 기록한다: 사용자의 원래 파일은 바뀌지 않고 서버 uploads에 복사본이 생기며, 이 시점까지 모델 추론은 0회다. API가 실패하면 전체 실패인지 rejected 한 항목인지 응답 구조를 먼저 구별한다. 길이·파일이 유효하다고 가정해야 다음 단계를 진행할 수 있다.

복습용 실제 응답 코드도 읽는다.

<!-- 발췌: backend/app/main.py -->
```python
return {'batch': store.batch(bid), 'accepted': len(entries), 'rejected': rejected}
```

`bid`는 register의 반환 ID, entries는 유효 파일 메타데이터 목록, rejected는 거부 이름·이유 목록이다. 이 사전을 브라우저 uploadFiles가 받아 8번의 화면 상태로 바꾼다. 함수의 입력과 반환을 잇는 작은 예다.

### 실습 17-2. 생성 요청에서 최종 DB commit까지

<!-- 탐색: frontend/app.js | function intervalMode() -->
<!-- 탐색: backend/app/worker.py | def batch(self, batch_id): -->
<!-- 탐색: backend/app/checkpoints.py | def transcribe(self, model, job, options, check, phase): -->
<!-- 탐색: backend/app/store.py | def complete(self, job_id, segments): -->

| 단계 | 지금 열 파일·찾을 코드 | 들어오는 값 → 실제 결과 | 다음으로 이동하는 이유 |
|---|---|---|---|
| 9 | [app.js](frontend/app.js) `selectModel` → `intervalValue` → `intervalMode` → `async function start()` | small, 5 → model/interval_seconds/segmentation_mode=time JSON | JS는 직접 Python을 호출하지 않으므로 경로의 라우트를 찾는다 |
| 10 | [main.py](backend/app/main.py) `StartBody` → `def start(batch_id:` | 검증한 body → 모델 존재/가용성 검사 | 실행 설정을 저장하는 Store로 간다 |
| 11 | [store.py](backend/app/store.py) `def start(self, batch_id, model` | repo·5·time → jobs queued, batch running, 모델 metadata | 이미 저장한 작업을 큐에 넘기는 호출로 돌아간다 |
| 12 | [worker.py](backend/app/worker.py) `submit_batch` → `run` → `batch` | `('batch',bid)` → batch 조회·queued 순회 | 실행권 조건을 확인하러 Store로 간다 |
| 13 | [store.py](backend/app/store.py) `claim_job` | queued jid + running batch → processing·started | Worker가 얻은 job으로 처리하는 다음 줄을 읽는다 |
| 14 | [worker.py](backend/app/worker.py) `inference_options` → `load_model` | job time 모드 → ko/transcribe/beam5/word_timestamps, CPU int8 모델 | Checkpoints가 모델과 음성을 묶는다 |
| 15 | [checkpoints.py](backend/app/checkpoints.py) `open` → `identity` → `prepare` | 입력·모델 지문 → VAD audio.npy와 chunks, prepared payload | 실제 인식 반복을 읽는다 |
| 16 | 같은 파일 `transcribe`의 `model.transcribe(audio[cursor:]` → `absolute` | 배열·options → lazy segments → 원본 시각 raw, checkpoint/progress | Worker에 반환한 raw가 어디에 쓰이는지 돌아간다 |
| 17 | [worker.py](backend/app/worker.py) `self.store.complete(job['id'], segments)` | raw 목록 → Store에 전달 | 출력 변환의 분기를 연다 |
| 18 | [segmentation.py](backend/app/segmentation.py) `segment_subtitles` → `regroup` → `_atoms` | raw·5초 → 단어 버킷 canonical/timing | 이 결과의 DB 쓰기로 돌아간다 |
| 19 | [store.py](backend/app/store.py) `complete`의 `BEGIN IMMEDIATE` 이후 | raw/canonical → recognition_originals/segments, completed, checkpoint 제거 | Worker의 파일 정리와 batch 합계를 읽는다 |
| 20 | [worker.py](backend/app/worker.py) `cleanup_completed` 호출 → `finish_batch` 호출 | 완료 job → 임시 음성 정리, batch completed | 최종 결과를 알리는 것은 SSE이므로 main으로 이동한다 |

9장에 나온 `Checkpoints.open()`은 Worker 진입 검사와 transcribe 안에서 반복 호출되는 실제 코드다. 둘 다 identity를 확인한다. 15번의 준비가 이미 되어 있으면 audio.npy를 검증·재사용한다. “명령 한 번이므로 모델 로딩·오디오 생성도 무조건 매번 새로”라는 추측을 피하자.

가상 job이 stop_requested가 되는 경우는 13장으로 돌아간다. source/time 검증 실패는 complete에 잘못된 새 자막을 commit하지 않고 failed 경로다. 모델을 다른 종류로 자동 대체하지 않는다. 이 표의 정상 시나리오에서 분할 시간이 추정으로 표시될 수 있는 조건은 words 불일치/부족이다.

### 실습 17-3. 상태 수신에서 편집·저장·다운로드까지

<!-- 탐색: frontend/app.js | function connectEvents() -->
<!-- 탐색: frontend/app.js | async function save() -->
<!-- 탐색: backend/app/store.py | def save(self, job_id, revision, changes, segments=None): -->
<!-- 탐색: backend/app/store.py | def export_text(segments, fmt, encoding='utf-8'): -->

| 단계 | 지금 열 파일·찾을 코드 | 들어오는 값 → 실제 결과 | 다음으로 이동하는 이유 |
|---|---|---|---|
| 21 | [main.py](backend/app/main.py) `events` → [worker.py](backend/app/worker.py) `progress_snapshot` | Store.batch → 단계/health를 합친 data: JSON | 브라우저 수신 코드를 읽는다 |
| 22 | [app.js](frontend/app.js) `connectEvents` → `loadResult` | completed snapshot → GET subtitles | 실제 결과의 출처를 확인한다 |
| 23 | [main.py](backend/app/main.py) `subtitles` → [store.py](backend/app/store.py) `result/_result` → [segment_edits.py](backend/app/segment_edits.py) `current_segments` | jid → 원시/기준/현재 자막·revision | 받은 값을 DOM으로 그리는 곳으로 돌아간다 |
| 24 | [app.js](frontend/app.js) `renderResult` → [video-review.js](frontend/video-review.js) `rendered/syncCaptions` | segments → 행·영상 시간 이동·VTT preview | 사람의 입력이 바꾸는 초안을 찾는다 |
| 25 | [app.js](frontend/app.js) `input.oninput` → [segment-editor.js](frontend/segment-editor.js) `payload` | 문구/구조 초안 → changes 또는 전체 segments | 저장 클릭의 request body를 읽는다 |
| 26 | [app.js](frontend/app.js) `async function save()` → [main.py](backend/app/main.py) `save` | revision=0과 editPayload → Store.save | 충돌과 원본 보존을 검증한다 |
| 27 | [store.py](backend/app/store.py) `save` → 필요 시 [segment_edits.py](backend/app/segment_edits.py) `normalize_structure` | 현재 revision 검사 → r1 snapshot·응답 | 응답 시 추가 입력 보존을 확인한다 |
| 28 | [app.js](frontend/app.js) `save` 응답 처리와 `SegmentEditor.accepted` | r1 저장 기준 → live 초안 유지 또는 읽기 상태 | 다운로드에는 무엇을 보내는지 비교한다 |
| 29 | 같은 파일 `async function download(fmt)` → [main.py](backend/app/main.py) `download` | GET format=srt, 초안 없음 → Store.result | 파일 bytes 생성의 정의를 찾는다 |
| 30 | [store.py](backend/app/store.py) `export_text` → `timestamp`, `download_name` → [download_names.py](backend/app/download_names.py) `download_filename` | r1 saved_text·시각 → SRT bytes·파일명 | 브라우저의 blob 저장과 URL 해제로 돌아간다 |

편집 중 사전 경로는 `KoreanReview.run` → API review → Python review/analyze → TermDictionary.inspect → JS apply → 초안이고, 선택 등록은 저장 이후 DictionaryLearning.afterSave의 별도 요청이다. 이 가지를 복습하려면 14장의 14-3 실습을 이어 읽는다. 가상의 다운로드에 미저장 문구가 섞이지 않는 이유를 25~30번으로 설명할 수 있어야 한다.

MP4 추가 복습은 `renderMp4` → API render → `Store.create_render` → `Worker.submit_render/run/render` → FFmpeg → `Store.update_render` → `pollRender` → render_download다. 입력은 jid+revision과 고정 SRT bytes이고 파일은 outputs/rid/subtitled.mp4다. ZIP 추가 복습은 [batch-download.js](frontend/batch-download.js)의 confirmPlan/begin → [batch_download.py](backend/app/batch_download.py)의 plan/start/_run/_build/_snapshot → 필요 시 _render → ZIP → acquire/release다. 15장처럼 전송 수명까지 읽는다.

### 종합 문제와 정리

**문제**

1. 7번에서 기다리는 job이 13번에서 실행되는 사이 바뀌는 핵심 값 두 개는?
2. 16번의 raw와 18번의 canonical은 어디에 각각 보존되는가?
3. 22번 SSE 메시지가 자막 전체 문구까지 모두 제공하는가?
4. 27번 저장 중 추가 입력이 있었다면 28번에서 무엇을 보존해야 하는가?
5. 가상의 SRT 파일에 오타가 남아 있다. 먼저 원시 인식을 다시 돌려야 하는가, 저장 revision부터 확인해야 하는가?

**장 정리:** 30단계로 화면·업로드·생성·AI·저장·SSE·편집·다운로드를 연결했다. 각 표의 마지막 칸은 다음 함수로 이동하는 이유다. 지금까지 익힌 함수들을 별도 목록으로 암기하기보다 **입력 → 상태/저장 변화 → 출력 → 다음 호출**로 다시 설명해 보자. 현재 위치는 전체 기능 경로를 한 바퀴 완료한 지점이다.

**정답·해설**

1. start에서 waiting→queued와 batch draft→running, claim에서 queued→processing으로 전이한다. model·분할 설정도 start에서 고정된다.
2. raw는 recognition_originals, canonical은 segments의 생성 기준이다. 이후 사용자 구조 변경은 revisions overlay다.
3. 아니다. batch/jobs 상태를 받고 stale을 판정해 별도 GET subtitles로 결과를 읽는다.
4. 응답 대기 중 생긴 live 문구·시각·IME 상태다. 성공한 snapshot만 새 baseline으로 삼는다.
5. 저장 revision과 미저장 초안 여부부터 확인한다. 모델 재실행과 편집/출력 문제는 다르다. 다음 장에서는 이 흐름에 생길 오류와 자원·보안 한계를 함께 읽는다.

---

<a id="ch18"></a>
## 18장. 오류·성능·보안을 코드의 경계로 이해하기

**학습 목표:** 실제 보호 장치와 그 장치가 보장하지 않는 범위를 구별한다. **선수 학습:** 17장 전체 호출 흐름. **난이도·시간:** 중급~심화, 90~130분. **열 파일 순서:** [main.py](backend/app/main.py) → [worker.py](backend/app/worker.py) → [file_safety.py](backend/app/file_safety.py) → [upload_guard.py](backend/app/upload_guard.py) → [tests/test_security_integrity.py](tests/test_security_integrity.py) → [NEXTSTEP.md](NEXTSTEP.md). **도달점:** 증상에 맞는 확인 순서와 현재 남은 위험을 설명한다.

### 오류를 어디서 다루는지 먼저 구분한다

사용자의 잘못된 입력, 현재 작업과 충돌하는 요청, 디스크/DB/모델 오류는 처리 방법이 다르다. 예외를 전부 잡아 성공처럼 반환하면 화면은 저장됐다고 믿지만 실제 자료가 없을 수 있다. 이 코드에서는 업무 오류를 DomainError로 알리고 저장 상태를 트랜잭션으로 보호하며, 복구 불능은 가용성을 막아 공개한다.

**실습 18-1. 오류 경계 네 군데를 짚기**

<!-- 탐색: backend/app/main.py | async def unexpected(request, exc): -->
<!-- 탐색: backend/app/worker.py | def _recover_safely(self, item, original): -->
<!-- 탐색: backend/app/file_safety.py | def regular_media_file(path): -->
<!-- 탐색: tests/test_security_integrity.py | def test_response_snapshot_error_rolls_back(self): -->

main의 unexpected → Worker job별 except → Worker.run 복구 → test의 실패 주입을 순서대로 읽는다. 예외 클래스 이름만 로그에 기록하는 곳은 영상 경로·자막 내용이 로그로 복사되는 것을 줄이기 위한 구현이다. 모든 외부 라이브러리 로그까지 완전히 통제한다고 볼 수는 없다.

<!-- 발췌: backend/app/main.py -->
```python
logging.error('API operation failed (%s)', type(exc).__name__)
return JSONResponse({'detail': '요청을 처리하지 못했습니다. 디스크 공간·파일 권한·앱 상태를 확인해주세요.'}, status_code=500)
```

`exc`는 잡힌 일반 예외다. 첫 줄은 타입 이름을 기록하고 두 번째는 사용자에게 공통 안내를 준다. 내부 예외 문자열을 그대로 공개하지 않는 대신 실제 진단은 원래 오류 유형·저장 상태와 함께 해야 한다.

| 경계 | 실제 동작 | 오류 뒤 화면·자료 |
|---|---|---|
| Pydantic/라우트 | 422 또는 DomainError의 status/detail | JS 일반 입력/오류 toast |
| 업로드 | 개별 rejected, 전체 한도/저장 실패 정리 | 등록 수·제외 목록 또는 오류, 이력 확인 |
| complete/save | 검증·revision·트랜잭션 | 잘못된 생성 거부, 실패 저장 rollback |
| Worker 복구 | 실패 상태 기록 두 번, 지속 실패 fault | blocked/503, 정상 재기동 필요 안내 |
| SSE 조회 | 마지막 상태+storage_error, 연속3회 후 읽기 중단 | 상태 조회 실패 안내, 새 연결 필요 |
| MP4 | terminate/kill 및 partial 제거, failed 기록 | 실패 이유, 원본/완료 렌더 보존 |
| ZIP | 원오류와 cleanup_error 분리 | 후속 요청 가능성 유지, 정리 실패 자료 보존 |
| reset | intent와 reset_failed 유지 | 같은 계획으로 재시도 가능 |

`test_response_snapshot_error_rolls_back`은 저장 응답 구성에 실패를 주입해 저장과 revision이 함께 rollback되는지 검사한다. 코드를 읽고 “왜 성공 응답을 만드는 것까지 transaction 안인가”를 다시 답해 보자. 네트워크 전송 성공 여부나 모든 갑작스러운 정전까지 같은 테스트로 보장하지 않는다.

### 자원 사용을 호출 횟수와 데이터 크기로 생각하기

동시 실행을 제한해도 큰 모델·긴 영상·많은 자막은 비싸다. model은 한 개를 재사용하고 바뀔 때 이전 참조를 정리한다. CTranslate2의 cpu_threads는 기본4다. 실제 네이티브 메모리 반환 시점은 Python gc만으로 확정할 수 없다. Checkpoints.prepare는 전체 음성 배열과 압축 배열을 만들며 체크포인트 raw JSON이 길어질수록 복사·직렬화·해시 비용도 커질 수 있다. identity는 원본 영상 해시를 다시 계산하는 경로가 있어 긴 파일 I/O 비용이 있다.

자막 DOM은 모든 행을 만든다. 현재 가상 스크롤 구현은 없다. 플레이어 highlight는 시각마다 segments를 훑으므로 cue 수가 커지면 비용이 증가한다. 전체 jump 버튼 상태 변경은 timeupdate와 분리되어 있고 편집 분석은 debounce/key 캐시를 사용하지만 모든 대규모 입력에서 빠르다는 보장은 아니다. 구조 Undo는 한도 내 snapshot을 보관하며 품질 분석은 음성/모델을 호출하지 않는 텍스트·시간 휴리스틱이다.

ZIP은 디스크 스트리밍, MP4는 파일 크기·여유 공간 감시를 사용한다. 검사 순간 이후 다른 프로세스가 디스크를 채울 수 있으며 디스크 공간을 예약한 것은 아니다. 전송용 spool·업로드·압축 음성·렌더·ZIP 복사본의 총량을 함께 고려해야 한다. 별도 사용자별 quota·작업별 일반 용량 표시·보존 기간 자동 정리는 없다. Queue도 영속 외부 브로커가 아니다.

기존 NEXTSTEP의 300 cue/100 이벤트 묶음 프론트 시간 개선, 500 mock job activity 정리 수치는 **해당 합성 시험 기록**이다. 실제 모델 RAM·RSS·장시간 자막 정확도를 뜻하지 않는다. 이번 집필에서는 성능 재계측이나 장시간 모델을 실행하지 않았다.

### 보안 장치의 입력과 한계를 함께 읽기

**실습 18-2. 경로 검사와 요청 보호를 테스트에 대응시키기**

<!-- 탐색: backend/app/main.py | async def guard(request, call_next): -->
<!-- 탐색: backend/app/file_safety.py | info.st_nlink != 1 -->
<!-- 탐색: tests/test_security_integrity.py | def test_cross_job_segment_id_and_stale_revision_do_not_change_data(self): -->
<!-- 탐색: tests/test_security_integrity.py | def test_media_hardlink_is_rejected(self): -->

guard의 Host·Origin·공용 token과 CSP를 5장 설명과 대응시킨다. regular_media_file은 DB 소유 미디어의 모든 상위 경로 symlink/junction 및 최종 일반 파일·link count=1을 확인한다. 소스 응답·체크포인트 identity·렌더 진입에서 호출되며 사전·모든 출력 파일에 보편적으로 적용되는 함수는 아니다. 경로 검사와 파일 열기 사이 교체 위험인 TOCTOU를 완전히 없애지는 못한다.

업로드는 확장자·demuxer·실제 컨테이너·file 프로토콜을 검사하지만 미디어 파서를 프로세스/OS 샌드박스로 격리하지 않는다. DB 쿼리는 값 바인딩과 허용 필드 목록을 쓰고, 브라우저는 대부분 textContent로 사용자 문구를 표시한다. VTT/SMI markup escape와 SRT 문자열 처리는 형식별로 다르다. 특정 검색에서 shell=True/innerHTML이 없다는 사실만으로 모든 보안 문제가 없다는 인증은 아니다.

다중 사용자에게 공개하면 모든 사용자가 같은 작업 토큰과 공유 workspace를 볼 수 있는 현재 구조가 문제다. 사용자별 로그인·권한·job 소유권·테넌트 분리는 미구현이다. 기본 loopback 실행과 TrustedHost는 이 문제를 대신 해결하지 않는다. 실제 공유 배포의 접근 범위·인증·TLS·프록시·방화벽을 별도 설계해야 한다. Chrome 94는 현행 최신 엔진과 같은 보안 수준으로 가정하지 않는다. 이 책은 조직 정책이나 허용 여부를 임의로 정하지 않는다.

안전한 실습: “SRT 내용이 예전임”, “CSS가 적용 안 됨”, “Worker accepting=false”, “review만 503”의 네 증상을 아래 진단 순서에 놓는다. 운영 자료를 열지 않고 코드상 오류 안내와 연결해 본다.

| 증상 | 먼저 볼 근거 |
|---|---|
| 저장/다운로드 내용 차이 | revision·dirty, result/preview/export_text 호출 구분 |
| 화면 스타일 누락 | 자산 상태 코드·MIME·base·CSP·파일 대소문자 |
| 모델 시작 실패 | model_path와 기존 repo·CPU/int8·파일 완전성·메모리 |
| 진행 응답은 있는데 정체 | phase/progress_updated, 네이티브 처리 반환 여부 |
| Worker blocked | DB/디스크/권한 및 복구 오류, 무작정 추가 추론 금지 |
| 사전 기능만 실패 | CSV 경로/형식/잠금, 자막 저장과 분리 |
| MP4 실패 | FFmpeg 필터·코덱·한글 폰트·공간·partial 상태 |

**문제**

1. 공용 token이 있으므로 사용자 A의 작업을 B에게 숨길 수 있는가?
2. 추론 스레드가 alive이면 accepting도 항상 true인가?
3. 짧은 합성 테스트 통과를 장시간 실제 모델 메모리 보장으로 쓸 수 있는가?

**장 정리:** 요청·파일·DB·Worker의 오류 경계와 자원 비용을 확인했다. 현재 위치는 구현이 제공하는 보호와 운영 환경에서 별도 검증할 범위를 나눈 지점이다.

**정답·해설**

1. 아니다. 사용자별 권한 관리가 없다.
2. 아니다. fault/recovering/stop_event 조건도 확인한다.
3. 안 된다. 데이터 크기·모델·네이티브 비용이 다르다. 다음 장은 테스트가 증명하는 범위와 배포 준비를 구별한다.

---

<a id="ch19"></a>
## 19장. 테스트를 읽고 환경과 배포를 준비하기

**학습 목표:** 테스트 대역과 실제 추론을 구별하고 실행 환경·배포 준비·미검증을 기록한다. **선수 학습:** 18장 오류·위험. **난이도·시간:** 중급, 100~140분. **열 파일 순서:** [requirements.txt](backend/requirements.txt) → [requirements-test.txt](backend/requirements-test.txt) → [tests/test_app.py](tests/test_app.py) → [tests/test_checkpoints.py](tests/test_checkpoints.py) → [scripts/cdp.py](scripts/cdp.py) → [scripts/prepare_resources.py](scripts/prepare_resources.py) → [README.md](README.md) → [NEXTSTEP.md](NEXTSTEP.md). **도달점:** 통과 수만 나열하지 않고 시험 대상·환경·한계를 보고한다.

### 테스트는 확인하고 싶은 약속을 실행하는 코드다

unittest.TestCase의 `test_...` 함수는 예상값과 실제값을 비교한다. `assertEqual`은 두 값이 같아야 하고 `assertRaises`는 특정 예외가 나와야 한다. 잘못된 입력이 오류를 내는 것은 테스트 실패가 아니라 기대한 보호가 작동한 성공일 수 있다. Mock은 느리거나 위험한 부분을 바꾸는 대역이다. 모델 대역을 쓰면 큐·저장·중지 경합은 검증할 수 있지만 실제 음성 인식 품질은 확인할 수 없다.

**실습 19-1. 같은 Worker 테스트에서도 실제와 대역을 구별하기**

<!-- 탐색: tests/test_app.py | def setUp(self): -->
<!-- 탐색: tests/test_checkpoints.py | class Model: -->
<!-- 탐색: tests/test_checkpoints.py | def test_real_short_audio_preparation_matches_library_vad_mapping(self): -->
<!-- 탐색: scripts/cdp.py | class CDP: -->

test_app의 setUp에서 Settings(root=임시경로), 모델 factory와 synthetic video를 확인한다. 이 파일 일부는 `data/qa` 아래 새 임시 하위 디렉터리를 만들지만 운영 workspace.sqlite3를 재사용하지 않는다. test_checkpoints의 class Model은 seek·tokens를 직접 만든다. 반면 `test_real_short_audio_preparation_matches_library_vad_mapping`은 합성 1초 무음을 실제 decode/VAD에 넣는다. 같은 파일 안에서도 대역·실제 라이브러리 범위를 나눠야 한다.

<!-- 발췌: tests/test_checkpoints.py -->
```python
self.assertEqual(first['cursor'],32000)
self.assertEqual(first['original_boundary'],4)
self.assertEqual(first['raw'],[{'start':0,'end':1,'text':'First.'}])
```

이 세 줄은 “재개 샘플 위치·원본 경계·확정 자막 끝이 서로 다르다”는 기대값을 직접 비교한다. cursor=32000이 틀리면 테스트가 실패한다. 모델 대역의 규칙 아래 성립하는 증거이고 실제 발화 시각 측정이 아니다.

브라우저 자동화는 [scripts/cdp.py](scripts/cdp.py)의 CDP 클라이언트로 로컬 Chrome DevTools WebSocket과 통신하는 스크립트들이 있다. React·Playwright 기반 제품 구조가 아니다. CDP는 브라우저 제어용 프로토콜이며 앱 사용자의 기능이 아니다. 일부 browser 스크립트는 OS 고정 Chrome 경로, 기존 합성 fixture, 제거된 과거 UI를 기대한다. 파일 이름만 보고 모두 한 번에 실행하지 않는다.

| 검사 묶음 | 코드·확인 대상 | 근거의 한계 |
|---|---|---|
| 상태·중지·복구 | [test_batch_control.py](tests/test_batch_control.py), [test_checkpoints.py](tests/test_checkpoints.py), [test_worker_recovery.py](tests/test_worker_recovery.py) | 합성 모델·실패 주입 중심 |
| 저장·출처·보호 | [test_segment_edits.py](tests/test_segment_edits.py), [test_security_integrity.py](tests/test_security_integrity.py), [test_reset_jobs.py](tests/test_reset_jobs.py) | 임시 DB/경로, 실제 전원 차단 아님 |
| 분할 | [test_segmentation.py](tests/test_segmentation.py), [test_sentence_segmentation.py](tests/test_sentence_segmentation.py), [test_adaptive_segmentation.py](tests/test_adaptive_segmentation.py) | 텍스트/시간 보존과 휴리스틱, 시청 개선과 구별 |
| 출력 | [test_four_formats.py](tests/test_four_formats.py), [test_webvtt.py](tests/test_webvtt.py), [test_batch_download.py](tests/test_batch_download.py), [test_download_names.py](tests/test_download_names.py) | 일부 실제 짧은 FFmpeg, 환경 없으면 skip 가능 |
| 입력·플랫폼·자산 | [test_upload_guard.py](tests/test_upload_guard.py), [test_ffmpeg_platform.py](tests/test_ffmpeg_platform.py), [test_static_assets.py](tests/test_static_assets.py) | Linux 선택 분기 Mock은 Linux 실기 아님 |
| 사전·영상·모델 설정 | [test_dictionary_deployment.py](tests/test_dictionary_deployment.py), [test_dictionary_learning.py](tests/test_dictionary_learning.py), [test_korean_review.py](tests/test_korean_review.py), [test_video_review.py](tests/test_video_review.py), [test_korean_turbo.py](tests/test_korean_turbo.py), [test_progress_phases.py](tests/test_progress_phases.py) | API와 설정 검증의 범위를 실제 모델 품질로 확대 금지 |
| UI 동작 | [segment_editor_browser.py](tests/segment_editor_browser.py), [generation_control_browser.py](tests/generation_control_browser.py), [static_assets_browser.py](tests/static_assets_browser.py), [stability_browser.py](tests/stability_browser.py) 등 | 실제 Chrome 버전과 테스트 DOM 기대 일치 필요 |
| 실제 추론·조사 | [model_smoke.py](tests/model_smoke.py), [real_video_integration.py](tests/real_video_integration.py), [test_whisper.py](test_whisper.py) 등 | 기존 영상·모델 참조 및 비용/쓰기 가능, 기본 실행 금지 |

### 이 작업에서 실제 실행한 것

Python `C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe` 3.12.15로 다음 명령을 실행했다.

```powershell
& 'C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe' -B -X utf8 -m unittest tests.test_download_names tests.test_segmentation.RegroupTests tests.test_four_formats.SAMIFormatTests -q
```

**14개, 0.006초, OK.** 파일명3·순수 시간 분할6·SMI/시간/인코딩5의 합계다. 모델 추론·운영 DB·실제 CSV·FFmpeg 렌더·서버 lifespan·브라우저는 이 실행 대상이 아니다. 문서만 변경하므로 제품 전체 회귀를 반복 실행하지 않았다. 문서 자체의 링크·검색어·인용·학습 구조 검증은 책 끝에 따로 기록한다.

향후 별도 QA 환경에서는 README가 안내하는 `python -B -X utf8 -m unittest discover -s tests -p "test_*.py" -q`로 넓은 검사를 할 수 있다. 이때는 temp 경로·FFmpeg·Kiwi·skip·기존 fixture·인터프리터를 확인한다. 단순 문서 읽기 실습에서 모든 tests/*.py와 루트 test_whisper.py를 실행할 필요가 없다.

과거 검증 기록은 [TEST_VALIDATION.md](TEST_VALIDATION.md), [최신 감사](docs/audit/RELEASE_6_5_20261020.md), NEXTSTEP 상단 순서로 읽는다. 핵심85+추가24 백엔드, 사전/플랫폼29, Chrome155의 교정13/등록7/fallback49 등의 수치는 **과거 각 실행 범위**이며 이번 14개와 중복 합산해 새 전수 통과 수를 만들지 않는다. 과거 Small 짧은 음성 또는 합성 무음 smoke가 네 모델 장시간 품질·완전 오프라인 증거는 아니다.

### 선언 의존성과 현재 설치 메타데이터

requirements 운영 직접 선언은 6종이며 테스트 파일은 이를 포함하고 httpx 하나를 추가한다. 이 작업은 패키지를 설치하지 않고 지정 Conda의 배포 메타데이터만 조회했다.

| 라이브러리 | 선언/조회 버전 | 실제 역할·사용 경계 |
|---|---|---|
| faster-whisper | 직접 1.2.1 | WhisperModel·audio·VAD·시간 복원 |
| av(PyAV) | 직접 18.1.0 | main.probe, 라이브러리 음성 디코딩 |
| FastAPI | 직접 0.143.0 | 라우트·요청 모델 연결·응답 |
| Uvicorn | 직접 0.54.0 | 실행 명령의 ASGI 서버 |
| python-multipart | 직접 0.0.32 | multipart 수신 파싱 |
| kiwipiepy | 직접 0.24.0 | sentence/adaptive의 지연 형태소·문장 분석 |
| CTranslate2 | 전이, 현재 metadata 4.8.2 | faster-whisper 엔진, 체크포인트 버전 식별 |
| NumPy | 전이, 현재 2.5.4 | 음성 배열·파일·mmap |
| Pydantic | 전이, 현재 2.14.1 | BaseModel·Field 검증 |
| Starlette | 전이, 현재 1.7.0 | 미들웨어·정적/파일/스트림 응답 기반 |
| ONNX Runtime | 전이, 현재 1.31.0 | faster-whisper VAD의 설치 의존 경로, 앱 직접 import 없음 |
| huggingface-hub | 전이, 현재 0.36.2 | 준비 도구 snapshot_download. 서비스 자동 다운로드 아님 |
| httpx | 테스트 직접 0.28.1 | TestClient 등 HTTP 시험 |
| torch | 현재 2.14.1 설치 | 현행 backend/app 운영 경로 직접 사용 없음 |
| transformers | 현재 4.57.6 설치 | 현행 backend/app 운영 경로 직접 사용 없음 |

`backend/environment-lock.txt`에는 Hugging Face 등 일부 버전이 현재 조회와 다르며, Windows 로컬 file:// 빌드 경로도 있다. **당시 환경 snapshot이지 현재 환경의 정확한 재현 lock이 아니다.** 설치되어 있다는 사실과 실제 사용하는 라이브러리를 위처럼 구별해야 한다. 표의 전이 버전은 이 PC 조회 결과이며 다른 머신에 고정해 준다는 뜻이 아니다. Python 표준 라이브러리 sqlite3/threading/queue/pathlib/subprocess/zipfile 등은 별도 pip 패키지가 아니다.

### 준비 도구와 배포 차이를 코드로 확인하기

**실습 19-2. 준비 PC 작업과 실제 서비스 실행을 나누기**

<!-- 탐색: scripts/prepare_resources.py | def ffmpeg(): -->
<!-- 탐색: scripts/prepare_resources.py | def small(): -->
<!-- 탐색: README.md | ### Rocky Linux·Podman·폐쇄망 -->
<!-- 탐색: NEXTSTEP.md | ## 2026-10-20 6-5 최종 판정 -->

prepare_resources의 ffmpeg는 GitHub release API와 checksum을 사용해 Windows FFmpeg를 별도 준비하고 small은 huggingface_hub.snapshot_download로 Small 파일을 받는다. 실행 인수 ffmpeg/small을 읽되 이 작업에서는 실행하지 않는다. 서비스 앱이 이 스크립트를 자동 호출하지 않는다. Linux 설치 스크립트도 아니다. `scripts/backup_workspace.py`는 준비 다운로드가 아니라 DB의 읽기 전용 백업 도구다.

Windows에서는 지정 Conda Python, 번들 FFmpeg와 로컬 폰트를 쓸 수 있다. Rocky Linux에서는 대상 버전/CPU/Python ABI에 맞는 wheel과 시스템 라이브러리, FFmpeg/libass, 한글 폰트를 준비해야 한다. Windows 가상환경·wheel·ffmpeg.exe를 그대로 옮기지 않는다. 모델은 local_files_only, HF 오프라인 환경변수와 함께 쓰지만 최초 모델·VAD/언어 분석 자원·전이 패키지 준비까지 필요하다. 외부 CDN 없는 프론트엔드만으로 모든 네이티브 통신이 차단됐다고 보장할 수는 없다.

승인된 준비 환경에서 `pip download --only-binary=:all: --dest wheelhouse -r backend/requirements.txt`, 대상에서 `pip install --no-index --find-links wheelhouse -r backend/requirements.txt`라는 절차가 README에 있다. 이 책에서 설치·다운로드를 수행하지 않는다. 대상 OS·아키텍처가 미확인이라 재현 가능한 Rocky 전용 배포 명령을 완성했다고 말할 수 없다.

Git 추적 파일에는 Dockerfile/Containerfile/compose·systemd 서비스·패키지 실행 배치 스크립트가 없다. Docker/Podman 운영 배포는 미구현/미검증이다. 현재 실행 입구는 Uvicorn 명령이다. Linux `Settings.ffmpeg()` PATH 분기는 코드와 Mock으로 확인되었어도 실제 Linux 실행·권한·SELinux·한글 렌더 검증을 대신하지 않는다. jobs.path의 Windows 절대경로도 파일/DB 복사만으로 Linux용이 되지 않는다.

Chrome94 대응은 feature detection 기반 Popover fallback, vh 선행 선언, class 기반 영상 접힘, 로컬 자산·MIME·prefix 처리다. 최신 Chrome에서 기능을 제거한 시험과 정확한 Chrome94.0.4606.81의 실제 엔진·125/200% 확대·요구 화면 조합은 다르다. 후자는 미검증이다. `quality-review.js` 미로딩이나 현재 없는 custom interval/quality/split 버튼을 기대하는 오래된 browser 시험도 그대로 구별한다.

운영 재현 순서는 대상 OS/CPU/Python 확인 → 의존성·모델·CSV·폰트 반입 → 서비스 계정의 DB/임시/출력/사전 백업 권한 → 단일 인스턴스·Host/prefix → 격리 짧은 흐름 → 종료/재시작 → 정확한 브라우저 → 외부 연결 차단 증거다. 이 순서는 **후속 검증 계획**이며 이 작업의 완료 시험 목록이 아니다.

**문제**

1. test_checkpoints에서 mock 모델이 통과하면 실제 Whisper 문맥 품질도 검증됐는가?
2. environment-lock.txt를 Linux의 현재 설치 목록으로 그대로 사용할 수 있는가?
3. Windows Chrome155의 Popover 제거 시험이 정확한 Chrome94 실행인가?

**장 정리:** 테스트 fixture·대역·실제 VAD 범위, 6개 운영/1개 테스트 직접 의존성과 설치 메타데이터, 준비 도구·Windows/Linux 차이를 확인했다. 현재 위치는 개발 환경의 근거를 배포 판정과 구별한 지점이다.

**정답·해설**

1. 아니다. 상태·cursor·매핑 계약과 실제 언어 품질은 다르다.
2. 아니다. 과거 snapshot이며 로컬 경로·OS 종속·현재 버전 차이가 있다.
3. 아니다. 구형 엔진 전체를 재현하지 못한다. 다음 장은 전체 설계와 개선 방향을 질문으로 묶는다.

---

<a id="ch20"></a>
## 20장. 설계 총정리와 코드를 근거로 답하는 Q&A

**학습 목표:** 기술의 정의·이유·장단점·대안을 실제 코드와 연결해 설명한다. **선수 학습:** 17장 종합 흐름과 18~19장 한계. **난이도·시간:** 종합, 90~120분. **열 파일 순서:** [main.py](backend/app/main.py) → [worker.py](backend/app/worker.py) → [store.py](backend/app/store.py) → [checkpoints.py](backend/app/checkpoints.py) → [frontend/app.js](frontend/app.js) → [NEXTSTEP.md](NEXTSTEP.md). **도달점:** 기능 추가 때 어느 경계를 바꾸고 무엇을 다시 검증할지 판단한다.

### 핵심 설명 → 원리 → 코드 근거 → 추가 학습

아래의 선택 이유는 별도 작성자 선언이 아닌 곳에서는 **설계 해석**이다. 기술 이름을 암기하기보다 그 경계에서 해결하는 문제를 읽는다.

| 기술·핵심 설명 | 상세 원리·장단점·설계 해석 | 실제 코드 근거 | 추가 학습·대안 |
|---|---|---|---|
| HTML/CSS/JS: 브라우저 화면 | 빌드 없이 로컬 자산을 직접 제공. 단순 배포가 가능하나 app 전역 state와 script 순서 결합이 큼 | index의 defer, main.index/mount, app.js의 state | ES modules·TypeScript·UI 프레임워크는 향후 대안, 현행 도입 아님 |
| FastAPI/Uvicorn: 요청 경계 | ASGI 서버와 라우팅·검증을 나눔. Pydantic 형식 검증 뒤 업무 상태 검사 필요 | create_app, StartBody/SaveBody, guard | 동기 스레드풀·이벤트 루프의 차이, 인증 계층 |
| 단일 Worker Queue: 긴 작업 순서 | 모델 재사용·자원 경쟁 완화. batch가 길면 렌더와 다음 명령 대기 | Worker.run/batch/render, Store.claim_job | 프로세스/외부 큐로 분리하려면 영속 예약·중복 실행·취소 설계 필요 |
| faster-whisper/CT2: 로컬 ASR | CPU/int8 모델 실행, 네트워크 API 불필요. 모델 준비·메모리·시각 품질 부담 | load_model, inference_options, transcribe | GPU/다른 ASR 대안은 배포·정확도·자원 재측정 필요 |
| PyAV/VAD/NumPy: 음성 준비 | 전체 음성 디코딩 후 speech 조각 연결·시각 복원. 초기 RAM/I/O 부담 존재 | Checkpoints.prepare/absolute | 청크 스트리밍은 문맥·VAD 경계·재개 지도를 다시 설계해야 함 |
| SQLite: 단일 파일 지속성 | WAL·FK·transaction으로 작업과 자막의 연관성 보존. 파일 시스템과는 별도 경계 | Store.connection/complete/save | PostgreSQL 같은 서버 DB가 자동으로 파일 원자성을 해결하지는 않음 |
| revision overlay: 원본과 현재값 | 원본을 남기고 구조 변경 snapshot을 쌓음. JSON 전체 snapshot 비용 존재 | current_segments, normalize_structure, revisions | 이벤트 기반 변경 이력·정규화 구조 테이블은 대안 |
| SSE: 상태 단방향 스트림 | 1초 DB snapshot을 지속 전송. 단순하지만 연결 수만큼 반복 조회 | events, connectEvents | polling·WebSocket·변경 알림 채널의 비용 비교 |
| 체크포인트: 안전 경계 재개 | 디코더 창 확정·지문·오디오 해시·토큰 문맥 보존. 내부 API 결합과 저장 비용 | Checkpoints.identity/read/write/transcribe | 모델 버전 변경·중단 반복·언어 품질 검증 |
| CSV 사전: 명시적 교정 제안 | 규칙 매핑·해시 갱신·선택 등록. 학습 모델과 다르며 외부 편집 경쟁 존재 | TermDictionary.load/inspect/append_pairs | 조직 사전 승인/권한·버전 관리, DB 저장 대안 |
| 공통 serializer: 출력 일관성 | saved snapshot을 파일별 규칙으로 변환. 미리보기 초안은 별도 overlay | export_text, preview_labels, Store.preview | 형식별 인코딩·종료·escape·반올림 테스트 |
| FFmpeg/ZIP: 공유·이식할 파일 | SRT burn-in과 디스크 ZIP. 렌더 CPU·디스크 복사·임시 수명 필요 | Worker.render, BatchDownloads | 소프트 자막 MP4는 현행 기능 아님. 만료/lease·취소 설계 |
| reset journal: 삭제 중단 복구 | 파일 이동과 DB 삭제의 진행을 영속화. 원상 취소가 아니라 완료 복구 | ResetJobs.reset/finish/recover | 충돌·파일 교체·실제 장애 모의 훈련 |

### 실습 20-1. 요구사항 하나의 영향 범위를 찾아보기

<!-- 탐색: backend/app/batch_download.py | FORMATS = -->
<!-- 탐색: backend/app/store.py | def export_text(segments, fmt, encoding='utf-8'): -->
<!-- 탐색: frontend/app.js | const FORMATS= -->

“새 자막 형식을 추가한다”는 가상의 변경을 생각한다. **코드는 수정하지 않는다.** batch_download의 FORMATS, export_text, app의 FORMATS 정의를 찾고 HTML 탭/버튼·preview_labels·MIME·download_names의 확장자 허용·ZIP 계획·관련 테스트까지 영향을 적는다. 파일명만 바꿔 확장자를 늘리면 parser 규칙·UI·API가 서로 다르게 동작할 수 있다. 현행 TXT/SRT/VTT/SMI가 공유하는 경계를 이해했는지 확인하는 실습이다.

<!-- 발췌: backend/app/batch_download.py -->
```python
FORMATS = ('txt', 'srt', 'vtt', 'smi', 'mp4')
TERMINAL = ('ready', 'failed', 'cancelled', 'downloaded', 'expired')
```

첫 상수는 ZIP에 담을 형식, 둘째는 준비 작업의 종료 상태 집합이다. 두 튜플의 문자열들은 서로 다른 판단에 쓰인다. `_plan()`은 형식을 검사하고 `start()`는 TERMINAL 밖의 진행 중 task가 있는지 검사한다. 같은 파일의 상수라도 입력 검증과 실행 수명이라는 책임이 다르다.

같은 방식으로 “여러 사용자”를 붙이면 인증/권한·토큰·job 소유권·파일 접근·quota·SSE 범위·기존 DB 이관이 필요하다. “Worker를 4개”로 바꾸는 것은 Uvicorn 옵션 하나의 변경이 아니다. 단일 instance 잠금·Store의 한 batch 제한·모델 메모리·중복 렌더·큐 수명을 다시 설계해야 한다.

### Q&A: 답변 뒤에 코드가 있어야 한다

**Q1. 완료됐는데 자막이 비어 있을 수 있는가?**

무음 등으로 raw=[]이면 complete의 반복 검증은 빈 목록을 허용하고 job은 completed가 될 수 있다. renderResult는 인식된 자막 없음 안내를 표시한다. ZIP 계획은 현재 cue가 있는 완료 작업만 포함한다. 완료는 유효 처리 종료이고 발화 인식 성공률 100%라는 뜻이 아니다.

**Q2. 저장 버튼을 눌렀는데 다운로드가 옛 내용이면?**

먼저 저장 오류/409와 현재 revision·dirty를 확인한다. app.save는 요청 이후 입력을 초안으로 유지할 수 있다. preview와 download의 입력이 다르다. MP4는 job/revision별 렌더를 재사용하므로 파일이 어느 revision으로 만들어졌는지도 확인한다. 무조건 재추론하는 방식으로 해결하지 않는다.

**Q3. 영상 시간 공백은 누락 오류인가?**

SubtitleQuality.analyze는 긴 공백을 검토 후보로 표시하지만 음성을 듣지 않는다. 무음·전환·누락을 구별할 수 없다. ReviewPlayer의 실제 구간 강조, source 재생, recognition_original과 canonical을 비교한 뒤 판단해야 한다. 자동 공백 메우기·화자 분리·ASR 시각 자동 교정은 현행 기능이 아니다.

**Q4. 자막 줄을 합치면 원본도 사라지는가?**

수동 구조 변경은 source_ids를 가진 revision이다. AI 생성 baseline과 raw를 별도로 보존한다. 구조 비교는 전체 구성 비교이며 복잡한 행 대응을 추정하지 않는다. 명시적 batch 초기화는 원본 삭제의 별도 예외다.

**Q5. 모델 이름을 바꾸면 과거 작업도 새 모델로 재개되는가?**

신규 선택은 MODEL_REPOS, 기존 job은 DB model repo와 metadata로 해석한다. model_path는 알려진 repo와 로컬 파일을 확인하고 checkpoint.identity가 모델/옵션/버전을 비교한다. 조용히 다른 모델로 바꾸어 재개하지 않는다.

**Q6. 스레드가 예외를 잡으면 무조건 안전한가?**

상태 기록도 실패할 수 있다. Worker의 두 번 복구 기록과 blocked 공개는 잘못된 다음 실행을 막는 경계다. DB·파일·메모리 문제를 해결하지 않은 무한 재시도는 구현 목적이 아니다. 오류 메시지와 서버 상태를 먼저 확인한다.

**Q7. 현재 앱은 인터넷이 없어도 완전히 동작한다고 확정할 수 있는가?**

코드는 로컬 모델/자산을 쓰고 local_files_only를 지정한다. 그러나 모든 모델·전이 자원·네이티브 네트워크·목표 OS와 브라우저를 포함한 전체 폐쇄망 검증은 미완료다. 준비된 로컬 구성이라는 설계와 실제 환경에서의 전수 동작 근거를 구별한다.

**Q8. 기술 선택을 바꿀 때 무엇부터 지킬까?**

원시 인식/생성 기준/사용자 저장본 분리, revision 충돌 거부, 시간·출처 검증, 저장본 snapshot 출력, 소유 파일 한정 정리, 실패 상태의 가시성이 핵심 계약이다. 프레임워크를 바꾸어도 이 데이터 계약을 먼저 보존하고 테스트해야 한다.

### 실습 20-2. 개선 과제를 실제 미검증 근거에 연결하기

<!-- 탐색: NEXTSTEP.md | 다음 순서대로 진행한다. -->
<!-- 탐색: backend/app/worker.py | def health(self): -->
<!-- 탐색: backend/app/checkpoints.py | def identity(self, job, options): -->

NEXTSTEP 상단의 후속 순서와 health/identity를 다시 읽는다. 목표 Rocky·정확한 Chrome94·전체 폐쇄망 gate, 공유 서비스의 인증/작업 경계, 실제 한국어 checkpoint 경계 품질, 장시간 native 자원, 운영 규모 파일 수명·용량 관리, 의존성 보안 검증을 각각 “코드 변경 필요 / 실행 검증 필요 / 운영 정책 확정 필요”로 분류한다. 하나의 과제가 여러 범주에 속할 수 있다. 코드를 고치지 않아도 환경 근거가 없어서 막힌 항목은 남아 있다.

**문제**

1. 신규 형식 추가에서 serializer 이외에 두 곳 이상 필요한 변경 지점을 말하라.
2. 현재 기능 중 구현 완료와 미검증을 동시에 말할 수 있는 예는?
3. 전체 데이터 흐름을 일곱 동사로 설명하라.

**장 정리:** 실제 설계의 이유는 각 경계가 지키는 데이터 계약에서 찾을 수 있다. 1장 지도의 상자들이 이제 함수·입력·저장·오류 경로로 연결되었다. 이후에는 아래 색인에서 필요한 장으로 돌아가면서 학습을 확장한다. 추가 학습의 출발점은 읽기 전용 코드 추적과 격리 테스트다.

**정답·해설**

1. UI 탭/다운로드 버튼·서버 허용 목록·preview_labels·MIME·파일명 확장자·ZIP·회귀 테스트 등이다. 코드마다 별도 목록이 있어서 한 군데 수정으로 끝나지 않는다.
2. 체크포인트 재개 경로는 구현되고 합성 상태/매핑 테스트가 있으나 장시간 한국어 품질·실제 장애·목표 Linux는 미검증이다. Popover fallback 구현과 정확한 Chrome94 실기 미검증도 같은 예다.
3. 예: **접속한다 → 등록한다 → 예약한다 → 인식한다 → 보존한다 → 편집·저장한다 → 내보낸다.** 각 동사를 main/index, uploads/register, start/Queue, Checkpoints/model, complete, save/revision, export/render/ZIP에 대응시킬 수 있어야 한다.

---

<a id="index"></a>
## 부록 A. 파일·함수 찾아보기

이 부록은 처음부터 파일별로 외우기 위한 목록이 아니라 학습을 마친 뒤 호출 지점을 다시 찾는 색인이다. 경로 링크를 연 뒤 표의 함수명/상수를 Ctrl+F로 찾는다. 여러 함수가 한 셀에 있으면 하나씩 검색한다. 입력·반환·예외의 자세한 해설은 해당 장에 있다. 표의 테스트는 **관련 검사 코드**이며 모두 이번에 실행했다는 뜻은 아니다.

### 백엔드: 구현 모듈 17개와 패키지 경계

| 파일·찾을 이름 | 책임·호출 관계·자료 변화 | 수정 영향·관련 검사 | 학습 장 |
|---|---|---|---|
| [config.py](backend/app/config.py): `ROOT`, `MODEL_REPOS`, `KNOWN_MODEL_REPOS`, `Settings`, `model_path`, `model_identity`, `ffmpeg` | main/Worker가 사용. 설정→경로/모델 지문/실행 파일. property data/uploads/outputs | 경로·모델 선택·이식. test_korean_turbo, test_ffmpeg_platform | [2](#ch02), [9](#ch09), [19](#ch19) |
| [main.py](backend/app/main.py): `create_app`, `lifespan`, `app`, `LocalStaticFiles.get_response`, `index` | 앱 생성·잠금·초기화/종료·정적 응답. Store/Worker/BatchDownloads/검수 객체 연결 | 모든 진입·prefix·캐시. test_app, test_static_assets | [2](#ch02), [3](#ch03) |
| 같은 main: `StartBody`, `RestartBody`, `ResetBody`, `Change`, `SegmentEdit`, `SaveBody`, `RenderBody`, `ReviewChange`, `ReviewBody`, `DictionaryPair`, `DictionaryCandidatesBody`, `DictionaryRegisterBody`, `BatchDownloadBody` | HTTP 입력 형태·범위·추가 필드 검증. 검증 후 각 서비스 메서드 호출 | API 호환·422/409. test_batch_control, test_segment_edits, test_dictionary_learning | [5](#ch05), [13](#ch13), [14](#ch14) |
| 같은 main: `guard`, `domain_handler`, `unexpected`, `probe`, `ffmpeg_status` | 요청 보호·오류 JSON·미디어/FFmpeg 검사 | 출처·파일 안전·장애 안내. test_security_integrity, test_upload_guard | [5](#ch05), [6](#ch06), [8](#ch08), [18](#ch18) |
| 같은 main: `config`, `batches`, `batch`, `events`, `uploads`, `start`, `stop_batch`, `reset_plan`, `reset_batch`, `restart_batch`, `retry` | 상태/설정 조회·등록·명령 라우트→Store/Worker/ResetJobs | 상태 전이·중복·SSE. test_app, test_batch_control, test_reset_jobs | [6](#ch06), [7](#ch07), [12](#ch12), [13](#ch13), [16](#ch16) |
| 같은 main: `video_source`, `subtitles`, `save`, `review`, `preview`, `dictionary_candidates`, `dictionary_register`, `download`, `render`, `render_status`, `render_download`, `batch_download_plan`, `start_batch_download`, `batch_download_status`, `cancel_batch_download`, `batch_download_file` | 사용자 편집/검수·출력 요청→공통 저장본 또는 초안. 파일 응답과 JSON 분리 | revision·다운로드·lease. test_four_formats, test_batch_download, test_video_review | [14](#ch14), [15](#ch15), [17](#ch17) |
| [upload_guard.py](backend/app/upload_guard.py): `UploadGuard.__call__`, `route_path`, `check_space`, `UploadLimit` | 요청 본문 파싱 전 수신량/공간 제한, 임시 upload Lock. main도 check_space 사용 | 400/413/429/507 등과 임시 파일 정리. test_upload_guard | [6](#ch06), [18](#ch18) |
| [store.py](backend/app/store.py): `DomainError`, `JobStopped`, `Store.__init__`, `connection`, `recover` | 업무 예외·협조 중지·스키마/마이그레이션·FK/WAL·재기동 정책 | 기존 DB 무결성·복구. test_app, test_segmentation, test_security_integrity | [5](#ch05), [11](#ch11), [13](#ch13) |
| 같은 store: `natural_key`, `safe_relative`, `register`, `_sort`, `batches`, `batch`, `_with_model_metadata`, `public_job`, `job` | entries→작업, 자연정렬, 현재 snapshot, 모델 이력 해석. path/digest 공개 제외 | 업로드/정렬/이력·손상 metadata. test_app, test_korean_turbo | [6](#ch06), [7](#ch07), [12](#ch12) |
| 같은 store: `start`, `retry`, `request_stop`, `restart`, `claim_job`, `acknowledge_stop`, `fail_job`, `update_job`, `complete`, `finish_batch` | 작업 설정 고정·조건부 상태 갱신·raw/canonical 원자 저장 | 생성·경합·중지·실패. test_batch_control, test_checkpoints, test_worker_recovery | [7](#ch07), [10](#ch10), [12](#ch12), [13](#ch13) |
| 같은 store: `segments`, `result`, `_result`, `save`, `preview`, `normalize_changes` | 현재 자막과 baseline/raw를 읽고 문구·구조 revision 저장 또는 읽기 overlay | 텍스트 ID·빈 줄·충돌·rollback. test_segment_edits, test_security_integrity | [11](#ch11), [14](#ch14) |
| 같은 store: `timestamp`, `timed_cues`, `sami_events`, `export_text`, `preview_labels`, `download_name`, `create_render`, `render`, `update_render` | 초/문구→형식 bytes·라벨·파일명. 저장 SRT→revision별 렌더 예약 | 출력 시각·인코딩·재사용. test_four_formats, test_webvtt, test_batch_download | [15](#ch15) |
| [worker.py](backend/app/worker.py): `Worker`, `start`, `close`, `submit_batch`, `submit_render`, `run`, `batch`, `load_model`, `inference_options`, `render` | 큐 항목→한 스레드의 추론/렌더. 모델 재사용·checkpoint 호출·DB 갱신 | 자원·실행 순서·중단 지연. test_app, test_checkpoints, test_worker_render_limits | [7](#ch07), [8](#ch08), [9](#ch09), [15](#ch15) |
| 같은 worker: `health`, `ensure_available`, `_recover_operation`, `_recover_safely`, `set_phase`, `progress_snapshot`, 내부 `checkpoint` | 가용성/실패 기록 복구·일시 telemetry·협조 중지 확인 | blocked·stale 진행·누적 메모리. test_worker_recovery, test_progress_phases | [12](#ch12), [13](#ch13), [18](#ch18) |
| [checkpoints.py](backend/app/checkpoints.py): `packed`, `digest_file`, `safe_directory`, `Checkpoints.identity/read/write/open` | 지문·content 해시·안전 폴더·payload 저장/검증 | 손상/불일치 409·재개 무결성. test_checkpoints | [8](#ch08), [13](#ch13) |
| 같은 checkpoints: `prepare`, `transcribe`, `absolute`, `validate_raw`, `cleanup_completed` | 디코딩/VAD 파일→창 확정 raw→원본 시각, 완료 후 소유 임시 음성 정리 | ASR·메모리·재개 창. test_checkpoints, test_security_integrity | [8](#ch08), [9](#ch09), [13](#ch13) |
| [segmentation.py](backend/app/segmentation.py): `validate_interval`, `validate_mode`, `segment_subtitles`, `_atoms`, `regroup` | 모드 검사·분기, 단어/추정 시각→버킷 cue와 timing | 분할 원문·시각. test_segmentation | [10](#ch10) |
| [adaptive_segmentation.py](backend/app/adaptive_segmentation.py): `source_digest`, `metrics`, `validate_timeline`, `validate_candidate`, `_span`, `_language`, `_tag`, `_dialogue_marker`, `_split`, `_merge`, `adaptive_regroup` | 기준 초과 cue 후보·언어 경계·출처 문자 검증, audit→Store | 보류 정책·출처/시간·실험 품질. test_adaptive_segmentation | [10](#ch10) |
| [sentence_segmentation.py](backend/app/sentence_segmentation.py): `_analyzer`, `_compact`, `_units`, `_protected`, `_block`, `sentence_regroup` | Kiwi 경계·단어/원구간 시각·문구 보존. adaptive도 내부 도구 재사용 | 과거 sentence 호환·Kiwi fallback. test_sentence_segmentation | [10](#ch10) |
| [segment_edits.py](backend/app/segment_edits.py): `current_segments`, `normalize_structure` | 최신 구조 snapshot 선택, 제출 cue의 ID/시간/출처 검사→저장 행 | 원본 보존·겹침·편집. test_segment_edits | [11](#ch11), [14](#ch14) |
| [korean_review.py](backend/app/korean_review.py): `comparison_text`, `KoreanReview.review/analyze` | 사전 매핑 조회·캐시·UTF-16 인덱스 변환. 자막 쓰기 없음 | 주황 표시·오류 격리. test_korean_review | [14](#ch14) |
| [term_dictionary.py](backend/app/term_dictionary.py): `DEFAULT_PATH`, `PARTICLES`, `TermDictionary.load/inspect/append_pairs` | CSV→검증 매핑/버전→표현 후보; 선택 쌍→검증·백업·교체 | 교정·배포·외부 편집 경쟁. test_korean_review, test_dictionary_deployment, test_dictionary_learning | [14](#ch14), [19](#ch19) |
| [dictionary_learning.py](backend/app/dictionary_learning.py): `extract_pairs`, `DictionaryLearning.saved_edits/candidates/register` | 저장 전후 작은 replace→후보, 실제 후보 선택만 TermDictionary에 전달 | 구조 편집 학습 제외·등록 충돌. test_dictionary_learning | [14](#ch14) |
| [download_names.py](backend/app/download_names.py): `KST`, `download_filename` | 저장 name/model/split/batch_created→안전한 파일명 | 형식 허용·예약명·길이·중복. test_download_names | [15](#ch15) |
| [batch_download.py](backend/app/batch_download.py): `FORMATS`, `TERMINAL`, `REASONS`, `archive_names`, `BatchDownloads._plan/plan/start` | 완료 자막 대상/제외·파일명·plan_key→준비 task | 제외 확인·변경 감지. test_batch_download | [15](#ch15) |
| 같은 batch_download: `_task`, `_update`, `status`, `cancel`, `_check`, `_snapshot`, `_render`, `_build`, `_run` | 메모리 task·동결 bytes·Worker 렌더·ZipFile 준비 | 용량/취소/오류 안내, 후속 task. test_batch_download, test_security_integrity | [15](#ch15), [18](#ch18) |
| 같은 batch_download: `_remove_orphans`, `_delete_folder`, `_cleanup_task`, `acquire`, `release`, `cleanup`, `close` | 소유 폴더·lease·TTL·전송/종료 정리 | 공유 출력 보호·정리 실패. test_batch_download, test_reset_jobs | [15](#ch15), [16](#ch16) |
| [reset_jobs.py](backend/app/reset_jobs.py): `ResetJobs.intent/validate_path/manifest/plan/reset/finish/recover` | 소유 목록·계획 지문→격리/DB삭제/제거 journal | 다른 작업 보호·부분 실패 재개. test_reset_jobs | [16](#ch16) |
| [file_safety.py](backend/app/file_safety.py): `regular_media_file` | DB 미디어 경로→링크·정션·하드링크 아닌 일반 파일 | source/checkpoint/render 입력 보호. test_security_integrity | [6](#ch06), [18](#ch18) |
| [backend/__init__.py](backend/__init__.py), [app/__init__.py](backend/app/__init__.py) | Python 패키지 경계. 실제 서버 진입은 main의 app | import 경로와 모듈 구조 | [2](#ch02) |

### 프론트엔드: 화면 연결과 보존 코드

| 파일·찾을 이름 | 입력·출력과 책임 | 수정 영향·관련 검사 | 장 |
|---|---|---|---|
| [index.html](frontend/index.html): `id="start"`, `id="subtitle-body"`, `defer`, `<symbol` | DOM·자산 순서·버튼/팝업/영상 구조 | id/script 순서 변경은 JS 연결 영향. test_static_assets와 browser 계열 | [3](#ch03), [4](#ch04) |
| [app.js](frontend/app.js): `state`, `$`, `api`, `appURL`, `node`, `toast`, `init`, `refreshHistory`, `openBatch`, `connectEvents`, `selectModel`, `intervalValue`, `intervalMode`, `setIntervalChoice`, `updateControls` | 설정/이력·선택·통신·상태·컨트롤 | prefix·입력·연결·버튼 조건. generation_control_browser, static_assets_browser | [4](#ch04), [5](#ch05), [12](#ch12) |
| 같은 app: `uploadFiles`, `droppedFiles`, `start`, `updateGenerationControls`, `controlGeneration`, `restartGeneration`, `retryJob` | 파일 선택→XHR, 명령→JSON, 중지·재개·초기화 UI | 진행/확인·작업 수명. generation_control_browser | [6](#ch06), [7](#ch07), [13](#ch13), [16](#ch16) |
| 같은 app: `selectJob`, `loadResult`, `renderQueue`, `renderProgress`, `renderResult`, `dirty`, `discard`, `draftChanges`, `editPayload`, `save`, `schedulePreview`, `setTab`, `formatEncoding` | 저장 결과→화면/초안/preview/명시 저장 | stale 응답·IME·dirty. stability_browser, segment_editor_browser | [14](#ch14) |
| 같은 app: `download`, `triggerDownload`, `renderMp4`, `pollRender`, `setDownloadMenu`, `updateRenderLabel`, `showCompare`, `inlineDiff`, `moveDiff`, `showRecognition`, `addFilePreview`, `timecode`, `intervalLabel`, `updateIntervalHelp`, `setConnected` | 출력/비교/라벨 도우미. addFilePreview는 보존 진단 경로이며 현재 상단 버튼 아님 | 저장본 버전·표시. four_formats_browser, batch_download_browser | [14](#ch14), [15](#ch15) |
| [segment-editor.js](frontend/segment-editor.js): `SegmentEditor`, `begin/active/dirty/structureChanged`, `serialize/payload`, `preview/valid`, `merge/split/timeEdit/add`, `undo/cancel/accepted`, `attach/toolbar/refresh/changed/compare` | baseline·live rows→수동 구조 초안/Undo/전송 | 원본 출처·시간·조합·메모리. segment_editor_browser | [14](#ch14) |
| [video-review.js](frontend/video-review.js): `ReviewPlayer`, `sync`, `rendered`, `highlight`, `jumpButton/jump/seek`, `syncCaptions`, `clearCaptions/disposeTrack`, `draftChanged`, `setExpanded` | source URL·cue·시각→재생·강조·VTT CC | 빈 시간 강조·stale 트랙·Blob 수명. video_review_browser | [14](#ch14), [18](#ch18) |
| [progress-status.js](frontend/progress-status.js): `ProgressStatus`, `connection`, `render`, `animate`, `clock` | snapshot→확인 범위의 진행 애니메이션·health 안내 | 가상 진척 금지·응답/추론 구분. progress_status_browser | [12](#ch12) |
| [quality-analysis.js](frontend/quality-analysis.js): `SubtitleQuality`, `LIMITS`, `TYPES`, `normalized`, `analyze` | 문구/시각→gap/short/long/cps/repeat/time 후보 | 휴리스틱은 오류 확정 아님. segment_editor_browser | [14](#ch14), [18](#ch18) |
| [review-tools.js](frontend/review-tools.js): `ReviewTools`, `open/close/position/isOpen`, `loadText`, `sync`, `draftChanged` | TXT preview→단일 보조 패널, native/fallback | 키보드·외부클릭·prefix·초안. static_assets_browser | [3](#ch03), [14](#ch14), [19](#ch19) |
| [batch-download.js](frontend/batch-download.js): `BatchDownloadUI`, `confirmPlan`, `begin`, `poll`, `receive`, `update` | 계획 확인→ZIP 준비/상태/다운로드/취소 | 메뉴 조건·제외 동의·재개 ID. batch_download_browser | [15](#ch15) |
| [korean-review.js](frontend/korean-review.js): `KoreanReview`, `attach`, `sync`, `changed`, `run`, `paint`, `validIssue`, `apply`, `learningExclusions` | 초안→사전 검수/밑줄/부분 치환, 조합 보호 | 오래된 제안/입력 수명. korean_review_browser, stability_browser | [14](#ch14) |
| [dictionary-learning.js](frontend/dictionary-learning.js): `DictionaryLearning`, `afterSave`, `load`, `add`, `sync`, `dismiss` | 저장 revision→미선택 후보 목록→선택 등록 | 자막 저장/CSV 실패 분리. dictionary_learning_browser | [14](#ch14) |
| [brand-easter-egg.js](frontend/brand-easter-egg.js): `resetClicks`, `playEasterEgg` | 페이지 내 10회 클릭→CSS 애니메이션과 복귀 | 서버/작업 데이터 영향 없음 | [4](#ch04) |
| [quality-review.js](frontend/quality-review.js): `QualityReview.sync/paintList/select/highlight` | 보존된 저장본 품질 패널 컨트롤러 | 현재 index.html script 미로딩, 현행 활성 기능으로 보지 않음. 오래된 quality_browser 기대와 구별 | [3](#ch03), [19](#ch19) |

### 스타일·자산·설정·도구

아래 스타일은 3장의 실습 3-2에서 연다. CSS의 호출은 Python 함수 호출이 아니라 HTML link 로딩과 DOM 선택자 적용 관계다.

| 파일 | 실제 검색 기준·역할 | 연결 장 |
|---|---|---|
| [tokens.css](frontend/tokens.css) | `@font-face`, `:root`: 로컬 글꼴·색·간격·문자 크기 변수 | [3](#ch03) |
| [style.css](frontend/style.css) | `.workspace`, `[hidden]`, `.segment`: 기본 배치·공통 요소 | [3](#ch03) |
| [portal.css](frontend/portal.css) | `.interval-controls`: 일반 UI·색·분할 표시 보완, 보존 선택자 존재 | [3](#ch03) |
| [typography.css](frontend/typography.css) | `button, input, textarea, select`: 폰트·본문·시각·focus | [3](#ch03) |
| [header.css](frontend/header.css) | `.brand-character`, `bangwooli-dance`: 헤더·캐릭터 애니메이션 | [3](#ch03), [4](#ch04) |
| [workspace-controls.css](frontend/workspace-controls.css) | `.setup`: 설정/고정 진행/대기열과 중지·재시작 | [3](#ch03), [13](#ch13) |
| [subtitle-workspace.css](frontend/subtitle-workspace.css) | `.segment`: 자막·탭·다운로드·모바일·줄바꿈 | [3](#ch03), [14](#ch14) |
| [video-review.css](frontend/video-review.css) | `.review-player`: 영상/접힘·CC·활성 cue/시간 이동 | [14](#ch14) |
| [progress-status.css](frontend/progress-status.css) | `.processing-stage`: 단계·연결·활동 표시 | [12](#ch12) |
| [segment-editor.css](frontend/segment-editor.css) | `.segment-actions`: 구조 편집 메뉴·모달·경고·공백 | [14](#ch14) |
| [korean-review.css](frontend/korean-review.css) | `.review-editor`: textarea와 사전 mark 레이어 | [14](#ch14) |
| [dictionary-learning.css](frontend/dictionary-learning.css) | `.learning`: 저장 후 선택 등록 패널 | [14](#ch14) |
| [review-tools.css](frontend/review-tools.css) | `.popover-fallback`: TXT 패널과 feature fallback | [3](#ch03), [19](#ch19) |
| [quality-review.css](frontend/quality-review.css) | `.quality`: 품질 표시용 보존 스타일, CSS 로딩과 컨트롤러 실행 구별 | [3](#ch03) |
| [batch-download.css](frontend/batch-download.css) | `.batch`: ZIP 확인·상태 패널 | [15](#ch15) |
| [index.html의 SVG](frontend/index.html), [로고](frontend/images/bangwooli_logo.png), [처리 중 그림](frontend/images/bangwooli_working.png) | symbol/use와 로컬 PNG. bangwooli_header.png는 보존 자산이며 현행 사용은 별도 확인 | [3](#ch03) |
| [Pretendard WOFF2](frontend/fonts/pretendard/PretendardVariable.woff2), [라이선스](frontend/fonts/pretendard/LICENSE.txt) | tokens의 font-face와 함께 배포 | [3](#ch03), [19](#ch19) |
| [requirements.txt](backend/requirements.txt), [requirements-test.txt](backend/requirements-test.txt), [environment-lock.txt](backend/environment-lock.txt) | 운영6·테스트추가1 선언 / 당시 환경 snapshot | [2](#ch02), [19](#ch19) |
| [.vscode/settings.json](.vscode/settings.json), [.gitignore](.gitignore) | 환경 관리자 설정 / 모델·영상·DB·실제 CSV 등의 추적 제외 | [2](#ch02), [19](#ch19) |
| [scripts/prepare_resources.py](scripts/prepare_resources.py): `ffmpeg`, `small` | 준비 PC 네트워크 다운로드·checksum/리소스 배치. 서비스 자동 실행 아님 | [19](#ch19) |
| [scripts/backup_workspace.py](scripts/backup_workspace.py): `backup_database`, `inspect_database` | 읽기 전용 source→새 DB backup과 정합성 검사. 미디어 별도 | [11](#ch11), [18](#ch18) |
| [scripts/cdp.py](scripts/cdp.py): `CDP`, `exact`, `send`, `receive` | 로컬 Chrome QA WebSocket 도구, 제품 런타임 아님 | [19](#ch19) |
| [test_whisper.py](test_whisper.py), [model_smoke.py](tests/model_smoke.py) | 수동/실제 모델 실험. 자료·비용·부작용 확인 전 실행하지 않음 | [19](#ch19) |

### 책을 읽은 뒤 다시 찾아볼 근거 문서

[README.md](README.md)는 현행 사용·실행 안내, [NEXTSTEP.md](NEXTSTEP.md)는 우선순위와 미검증, [TEST_VALIDATION.md](TEST_VALIDATION.md)는 환경·테스트 신뢰성 근거다. [INTEGRITY_AUDIT.md](INTEGRITY_AUDIT.md), [FILE_AUDIT.md](docs/FILE_AUDIT.md), [MODELS.md](docs/MODELS.md), [SECURITY_INTEGRITY.md](docs/SECURITY_INTEGRITY.md), [최신 릴리스 감사](docs/audit/RELEASE_6_5_20261020.md)는 조사·보존·모델·오류·배포 판정의 참조 위치다. 이 책의 동작 설명은 현행 소스가 우선이며 과거 문서의 오래된 상태를 현재 구현으로 복원하지 않았다.

---

<a id="validation"></a>
## 부록 B. 집필 검증 기록과 남은 검증 범위

검증기는 새 프로젝트 파일로 남기지 않고 지정 Conda Python의 표준 입력에서 실행했다. 코드 탐색 주석의 경로/검색 문자열, 발췌의 소스 포함 여부, Markdown 상대 링크·명시 anchor, 장별 필수 구성과 운영 소스 색인을 검사한다. 발췌 비교는 각 줄의 앞뒤 들여쓰기 차이만 제거하고 실제 코드의 연속 부분인지 확인한다. 단순 선언문·본문 설명의 모든 자연어 의미를 기계가 증명하는 검사는 아니므로 호출·데이터 의미는 소스와 대조해 별도로 검토했다.

**학습 연속성 점검**

| 점검 | 결과·범위 |
|---|---|
| 장 구성 | 20장 모두 목표·선수 학습·파일 순서·난이도/시간·도달점·실습·문제·정답/해설·장 정리·다음 연결 포함 |
| 실습 | 총44개. 1~12장 각2, 13~15장 각3, 16장2, 17장3, 18~20장 각2 |
| 읽기 순서 | 새 용어를 실행/화면/이벤트/HTTP/작업/AI/저장/편집의 첫 사용 때 설명하고, 뒤 장에서 앞 장 함수 재사용 |
| 탐색 방법 | Ctrl+P/해당 파일 링크 → Ctrl+F/실제 검색어 → 정의/호출 → 다음 파일/이유 제공. 17장30단계는 입력·출력·이동 이유를 전부 명시 |
| 문제/해설 분리 | 각 장에서 문제 뒤 장 정리를 거쳐 정답·해설을 배치. 답만 암기하는 문제보다 분기·데이터 변화 중심 |
| 안전 | 기본 실습은 읽기/종이 추적. 서버 시작·초기화·추론·CSV 쓰기 부작용과 격리 조건 구별 |

**정확성 점검**

| 점검 | 결과·범위 |
|---|---|
| 주요 파일 | 백엔드 구현17, JS11(미로딩 보존1 포함), CSS15, 도구3의 총46개를 본문/색인에 연결. HTML·패키지·설정·테스트·자산·근거 문서도 별도 링크 |
| 함수·클래스 조사 | backend/app의 Python 함수/async 메서드191개·클래스27개, JS 명명 함수142개를 문법/정의 목록으로 조사. 함수 합333개는 화살표·익명 콜백 제외이며 모든 줄을 같은 깊이로 해설했다는 뜻은 아님 |
| 라이브러리 | 19장에서15개 외부 배포 패키지의 선언/설치/직접 사용/전이 사용/운영 미사용을 구별. 그중 직접 운영 선언6, 테스트추가1 |
| 함수·API | 실제 정의와 호출·데코레이터를 대조. UI/API/보존 경로 차이와 route별 JSON/파일/스트림 응답 구별 |
| 스키마 | CREATE와 additive ALTER를 함께 반영. 공개 metadata를 DB 컬럼으로 오기하지 않음. FK·trigger·revision overlay·삭제 예외 대조 |
| 상태 | job/batch/메모리 phase를 구별하고 claim·complete·중지·recover·finish의 조건 대조 |
| Mermaid | 전체 구조·job 전이·초기화·전체 시퀀스4개. 노드/참가자·분기·연결과 코드 의미를 검토. 별도 Mermaid 렌더 엔진의 이미지 출력은 실행하지 않음 |
| 제품 검사 실행 | 순수 분할·파일명·SMI 등14개 unittest OK. 소스 변경 없이 기존 검사 사용 |
| 자료 보호 | 운영 DB·영상·CSV 행·모델 가중치 내용 열람/변경 없음. 패키지 설치·다운로드·서버 기동·장시간 추론·삭제 없음 |

**최종 자동 검사 결과:** 파일 내부 검색어173건(중복 제외157쌍) 모두 발견, 실제 발췌26개 모두 원문과 일치, 상대 파일 링크315건/103개 파일 모두 존재, 내부 링크146건/명시 anchor22개 모두 연결, 장별44개 실습 번호 중복 없음, 20장 모두 필수 구성과 발췌/탐색 포함. 백엔드 패키지 경계1개를 포함한 코드/스타일/도구47개는 모두 본문/색인에 존재한다. backend/__init__.py와 HTML·기타 설정/자산은 이47개 계산 밖의 추가 링크다. main의28개 제품 라우트 정의도 색인과 대조했다. Mermaid 시퀀스의8개 참가자·52개 메시지의 참가자 참조와 loop/opt/end 균형, 나머지3개 도표의 연결 및 상태/호출 의미를 확인했다. 깨진 링크·없는 검색어·불일치 발췌·누락 장 구성은0건이다.

최종 Git 결과는 집필 종료 시 별도로 보고한다. 이 책에 적힌 기준 커밋은 **분석한 소스 버전**이며 문서 커밋 자기 해시를 뜻하지 않는다.

**현재 구현된 경로:** 로컬 업로드·자연정렬, 네 모델 선택/CPU int8, 자동/시간/적응형 분할 및 과거 sentence 호환, 단일 Worker·SSE, 창 확정 checkpoint·중지/재개·확인 초기화, SQLite 원시/기준/수정본 분리, 영상·CC·수동 구조/문구 편집·CSV 교정/선택 등록, 네 자막 형식·MP4·ZIP.

**부분 구현/미검증:** 적응형은 휴리스틱 실험으로 시청 개선 미검증이고 일반 raw에는 화자 ID가 없다. 장시간 한국어 ASR/재개 경계 품질·native RAM·실제 강제 장애·모든 물리 IME·대규모 DOM/디스크·보안 의존성 전수·정확한 Chrome94·Rocky·전체 폐쇄망·Windows DB 경로 이식은 완료로 주장하지 않는다. 과거 Windows/Chrome155의 제한된 통과 근거와 구별한다.

**미구현:** 사용자별 로그인·작업 권한 분리, 일반 완료 작업 개별 삭제/용량 관리/자동 보존 정책, CSV 자막 export, 화자 분리·음성 기반 누락 자동 판정·Whisper 가중치 학습, Docker/Podman/서비스 설치 패키지. 이러한 기능을 구현된 것처럼 장에 끼워 넣지 않았다.
