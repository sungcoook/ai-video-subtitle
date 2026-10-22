# water_STT 사용자 가이드

영상/오디오 파일에서 음성을 전사(STT)하고, AI가 자동으로 구간을 나누고 제목·요약·태그를 생성하는 도구.

---

## 1. 요구 사항

### 필수

- Python 3.10 이상
- ffmpeg (오디오 디코딩용)

### STT (음성 전사)

아래 3가지 중 하나를 선택:

| 방식 | 필요한 것 | 특징 |
|------|-----------|------|
| 로컬 Whisper | faster-whisper 모델 파일 + GPU(권장) | 외부 의존 없음. `models/faster-whisper/large-v2/` 에 모델 배치. GPU 없으면 CPU로 동작하나 느림 |
| STT 서버 | 별도 머신에서 STT 서버 실행 | 모델 로드를 한 번만 하고 반복 처리 시 빠름. UI의 STT 서버 탭에서 관리 |
| OpenAI Whisper API | OpenAI API 키 | GPU/모델 불필요. 비용 발생. settings.json에 API 키 설정 필요 |

### LLM (구간 분석·요약)

- vLLM 서버 (OpenAI-compatible API) — 별도 머신에 구축 필요
- 또는 OpenAI-compatible API를 제공하는 서비스 사용 가능

### 선택

- NVIDIA GPU + CUDA (Whisper 로컬 실행, 임베딩 가속)
- 임베딩 모델: `models/embedding/multilingual-e5-large/` (최초 실행 시 자동 다운로드됨)

---

## 1-1. API 키 설정

### OpenAI Whisper API 사용 시

`settings.json` 파일을 직접 편집해서 API 키를 추가:

```json
{
  "openai_api_key": "sk-..."
}
```

보안상 웹 UI에서는 키를 입력할 수 없음. 설정 모달(⚙)에서는 키 등록 여부만 확인 가능.

설정 후 실행 탭에서 STT 모드를 **OpenAI API**로 선택하면 사용됨.

### vLLM 서버

API 키 불필요. 웹 UI의 vLLM 탭 또는 설정 모달에서 서버 URL과 모델명만 설정하면 됨.

---

## 2. 설치

### Windows

```
setup.bat
```

### Linux / macOS

```bash
chmod +x setup.sh
./setup.sh
```

setup 스크립트가 수행하는 작업:
- Python 버전 확인
- venv 가상환경 생성
- requirements.txt 패키지 설치
- ffmpeg 존재 여부 확인

ffmpeg가 없으면 경고가 표시됨. 아래 방법 중 하나로 준비:
- Windows: `ffmpeg/win/` 폴더에 ffmpeg.exe, ffprobe.exe 배치
- Linux: `sudo apt install ffmpeg`
- 또는 시스템 PATH에 ffmpeg 등록

---

## 3. 서버 실행

### Windows

```
server-run.bat
```

### Linux / macOS

```bash
chmod +x server-run.sh
./server-run.sh
```

실행하면 `http://127.0.0.1:8080` 에서 웹 UI가 열림.

> venv가 없으면 "setup 먼저 실행하세요" 메시지와 함께 종료됨.

---

## 4. 화면 구성

웹 UI는 왼쪽 **사이드바**와 오른쪽 **결과 영역** 2단 구조.

### 4.1 사이드바 — 실행 탭

파이프라인을 실행하는 메인 화면.

| 항목 | 설명 |
|------|------|
| 파일 업로드 | 클릭 또는 드래그로 mp4, mp3, wav 파일 선택 |
| 콘텐츠 Key | 결과 JSON에 포함되는 식별 키 (선택) |
| 콘텐츠 이름 | 결과 JSON에 포함되는 표시 이름 (선택) |
| STT 모드 | Auto: 서버 → 로컬 자동 전환 / 로컬: 직접 Whisper 구동 / 서버: STT 서버 탭에서 시작한 서버 사용 / OpenAI API: Whisper API 사용 |
| 장치 | CUDA / CPU / Auto |
| 연산 정밀도 | float16 (기본) / int8 / float32 |
| Max Workers | STT 병렬 처리 수 (기본값: settings.json) |
| 구간 수 | 비워두면 AI가 자동 결정. 숫자 입력 시 해당 구간 수로 분할 시도 (최소 구간 길이 = STT 청크 60초) |
| LLM 스킵 | 체크하면 STT만 실행 (구간 분석·요약 건너뜀) |
| 강제 재실행 | 체크하면 기존 캐시 무시하고 처음부터 재실행 |

실행 버튼 클릭 후 진행 상태는 상단 배지(대기/실행 중/완료/실패)와 결과 영역 실행 로그 탭에서 확인.

### 4.2 사이드바 — STT 서버 탭

별도 프로세스로 faster-whisper 모델을 상주시키는 STT 서버 관리.

| 항목 | 설명 |
|------|------|
| 포트 | STT 서버 포트 (기본 9002) |
| 모델 경로 | faster-whisper 모델 디렉토리 |
| 장치 / 연산 정밀도 | Whisper 모델 로드 옵션 |
| 언어 | 한국어 / 영어 / 자동 감지 |
| Max Workers | 동시 처리 수 |

서버 시작/중지 버튼으로 제어. 서버 시작 후 실행 탭에서 STT 모드를 "서버"로 선택하면 사용됨.

로컬 모드 사용 시 이 탭은 무시해도 됨. 서버 모드는 모델을 미리 로드해두어 반복 실행 시 시작 시간을 줄이는 용도.

### 4.3 사이드바 — vLLM 탭

구간 분석과 요약에 사용하는 LLM 서버 설정.

| 항목 | 설명 |
|------|------|
| 서버 URL | vLLM OpenAI-compatible API 주소 |
| 모델명 | 서버에 로드된 모델 이름 |
| Temperature | 생성 다양성 (기본 0.3) |
| Max Tokens | 기본 응답 최대 토큰 |
| Timeout | 요청 타임아웃 (초) |
| Max Concurrent | 동시 요청 수 |
| PLAN / LABEL / REFINE Max Tokens | 구간 분석 단계별 토큰 한도 |

**연결 테스트** 버튼으로 서버 연결 상태 확인. **저장** 버튼으로 settings.json에 반영.

하단의 **프롬프트 관리**에서 구간 계획, 요약, SRT 교정 등 GPT에 전달되는 프롬프트를 직접 수정할 수 있음.

### 4.4 설정 모달 (⚙ 버튼)

사이드바 헤더의 톱니바퀴 버튼으로 열리는 전체 설정.

| 섹션 | 내용 |
|------|------|
| OpenAI API 키 | settings.json 파일을 직접 편집해서 설정 (보안상 UI 입력 불가) |
| vLLM 서버 | 서버 URL, 모델명, Temperature, Max Tokens, Timeout, Concurrent |
| STT 서버 기본값 | 기본 장치, 연산 정밀도, 모델 경로 |
| 파이프라인 기본값 | 기본 STT 모드, 장치, 구간 분할 등급 (Auto/T1/T2/T3) |
| 임베딩 | 임베딩 모델 장치 (Auto/CUDA/CPU) |

저장하면 settings.json에 기록되어 다음 실행부터 적용.

### 4.5 결과 영역 (메인 패널)

상단에 파일명과 실행 상태 배지, 그 아래 7개 탭.

| 탭 | 내용 |
|----|------|
| 실행 로그 | 파이프라인 stdout 실시간 스트리밍. STT 진행률, 구간 계획 결과, 에러 등 전부 표시 |
| 목차 | 구간별 시작 시각, 제목, 소제목, 요약 카드 형태 표시 |
| 요약 | 전체 요약 텍스트 (전 구간 통합) |
| SRT | 타임스탬프 자막 텍스트. 교정본이 있으면 교정본 표시. 복사 버튼 |
| 태그 | 한국어 + 영문 태그 |
| 영문 | 영문 전체 요약 + 구간별 영문 제목/요약 |
| 호출 방식 | CLI, UI, REST API 3가지 호출 방법과 파라미터 가이드 |

---

## 5. CLI 사용법 (서버 없이 직접 실행)

```bash
# venv 활성화
# Windows
venv\Scripts\activate
# Linux
source venv/bin/activate

# 실행
python main.py -i video.mp4
```

주요 옵션:

| 옵션 | 기본값 | 설명 |
|------|--------|------|
| `-i FILE` | (필수) | 입력 파일 경로 |
| `-o DIR` | results/ | 출력 디렉토리 |
| `--mode` | auto | STT 모드 (auto/local/server/api) |
| `--device` | auto | 장치 (cuda/cpu/auto) |
| `--compute-type` | float16 | 연산 정밀도 |
| `--target-segments N` | 자동 | 구간 수 지정 |
| `--skip-llm` | - | GPT 요약 스킵 |
| `--force` | - | 캐시 무시 재실행 |

출력 파일:
- `results/{파일명}.json` — 전체 결과 (SRT + 요약 + 목차 + 태그)
- `results/{파일명}.srt` — 한국어 자막
- `results/{파일명}_eng.srt` — 영문 자막

---

## 6. 처리 흐름 요약

```
[1/3] STT
  오디오 → 60초 단위 분할 (무음 스냅) → Whisper 전사 → 단어별 타임스탬프

[2/3] 구간 계획
  전사 텍스트 → 임베딩 유사도 경계 탐지 → GPT 청크 분할
  → GPT PLAN (구간 경계 결정) → GPT LABEL (제목/요약)
  → REFINE (이음매 교정) → REBALANCE (길이 균형)

[3/3] 전체 요약
  확정된 구간 기반 → 전체 요약 + 태그 생성 → SRT 교정
```

전사 결과는 `cache/chunks/` 에 캐시됨. 같은 파일을 다시 실행하면 STT를 건너뛰고 바로 구간 분석으로 진행.

---

## 7. 문제 해결

### 실행 시 "환경 검사 실패" 메시지

누락된 패키지 목록과 설치 명령이 함께 표시됨. 안내에 따라 설치 후 재실행.

```
pip install -r requirements.txt
```

### ffmpeg 관련 에러

```
STT 실패: ffmpeg를 찾을 수 없습니다.
```

- Windows: `ffmpeg/win/` 폴더에 ffmpeg.exe 배치 또는 시스템 PATH에 등록
- Linux: `sudo apt install ffmpeg`

### vLLM 서버 연결 실패

```
구간 계획 실패: vLLM 서버 연결 불가
```

- vLLM 탭에서 서버 URL 확인
- vLLM 서버가 실행 중인지 확인
- 연결 테스트 버튼으로 확인

### SRT 교정 실패 (finish_reason=length)

긴 영상의 SRT 텍스트가 max_tokens를 초과한 경우. vLLM 탭에서 Max Tokens를 높이거나 LLM 스킵으로 우회 가능.

### 구간 수가 지정한 값과 다름

로그에서 확인:
- `✔ 사용자 지정 구간 수 N개 달성` — 성공
- `⚠ 사용자 지정=N개 → 실제=M개 (구간 최소 60초 제약)` — 영상 길이 대비 구간 수가 너무 많아 물리적 한계

### GPU 메모리 부족

- 설정 모달에서 임베딩 장치를 CPU로 변경
- STT 연산 정밀도를 int8로 변경
- Whisper 모델을 smaller 모델로 변경

---

## 8. 디렉토리 구조

```
water_STT/
├── setup.bat / setup.sh           # 환경 설치
├── server-run.bat / server-run.sh # 서버 실행
├── main.py                        # CLI 진입점
├── manager.py                     # 웹 UI 서버
├── index.html / app.js / style.css # 웹 UI
├── settings.json                  # 전체 설정 (자동 생성)
├── requirements.txt               # Python 패키지 목록
├── ffmpeg/                        # ffmpeg 바이너리
│   ├── win/                       # Windows용
│   └── linux/                     # Linux용
├── models/                        # 로컬 모델 파일
│   ├── faster-whisper/large-v2/   # Whisper 모델
│   └── embedding/                 # 임베딩 모델
├── cache/                         # STT 캐시 (자동 생성)
│   ├── chunks/{파일명}/           # 청크별 전사 JSON+SRT
│   └── uploads/                   # 업로드된 파일 임시 저장
├── results/                       # 출력 결과
│   ├── {파일명}.json              # 전체 결과
│   ├── {파일명}.srt               # 한국어 자막
│   └── {파일명}_eng.srt           # 영문 자막
└── logs/                          # 실행 로그
```
