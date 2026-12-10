# 방울자막: 현재 설계와 검증 상태

최종 갱신: 2026-11-12 (Asia/Seoul)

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
| 텍스트 분석 모델 | Harrier 270M(경계) + 공용 Qwen3.5-4B Q4_K_M(제목·요약). Windows CPU에서 실행 확인. NVIDIA GPU는 Linux RTX 4080에서 세 엔진이 GPU로 도는 것만 확인(5.5, 8.2) |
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
  - 다운로드되는 모델·실행 파일: `models/{cohere,harrier,text-analysis}`, `tools/llama`, `tools/ffmpeg`(지원을 끝낸 `models/{small,medium}`도 계속 제외한다. 실행 bat가 지우지 못한 PC에서 실수로 올라가지 않게)
  - `reference_project/`
  - 에이전트 임시 폴더: `.harrier-*`, `.refactor-*`, `.work-*` 등
- **Git에 남기는 모델 파일:** `models/turbo`의 메타데이터 JSON과 `models/MODEL_MANIFEST.json`만 추적한다.
- **이전 저장소:** `Documents\윈도우방울자막\ai-video-subtitle`은 백업으로만 남긴다. 그 안의 브랜치는 모두 원격에 있다.

## 2. 확정 요구사항

| ID | 요구사항 | 상태 |
|---|---|---|
| R-01 | NVIDIA GPU를 쓸 수 있으면 모든 AI 모델을 GPU로 실행하고, 없거나 실패하면 자동으로 CPU로 실행한다(2026-11-13 개정). 배포한 뒤에는 로컬에서만 처리한다. | CPU 실행 구현·확인. GPU 실행은 Linux RTX 4080에서 첫 관측(2026-11-17, 8.2). Windows·RTX 50 실행 전(5.5) |
| R-02 | 음성 인식 모델은 왼쪽 **Cohere Transcribe**(`cohere`, `CohereLabs/cohere-transcribe-2.0`, 기본)와 오른쪽 **OpenAI Whisper**(`turbo`, Faster Whisper Large-v3 Turbo) 중에서 고른다(2026-12-09 개정). 화면 버튼 이름은 `Transcribe`·`Whisper`이고 모델 설명 도움말은 두지 않는다(2026-12-10 사용자 지시). Small·Medium은 삭제했고, 원래 Large-v3는 새 추론에 쓰지 않는다. | 구현(5.2). Cohere의 앱 안 품질(CER) 비교는 미실행 |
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

1. **Python 환경 확인** (전용 Python, 2026-11-16 사용자 결정: PC에 깔린 Python 버전과 무관하게 돌게)
   - 앱 폴더의 `.venv`만 쓴다. `windows_environment.py --check`로 `requirements-windows.txt`의 고정 버전을 모두 확인한다. PC의 conda·PATH Python은 더 찾지 않는다.
   - 맞지 않으면 `setup_windows.bat /auto`가 준비한다.
     - **전용 Python:** `tools/python/python.exe`가 없으면 `python-runtime.txt`의 windows 줄(파일 이름·SHA-256·주소)대로 python-build-standalone 20261026(CPython 3.12.16, `install_only_stripped`, 22MB)을 받는다. 아직 Python이 없으므로 Windows 10 1803 이후 기본 도구 `curl.exe`·`certutil`·`tar.exe`를 쓴다. 회사·학교망처럼 인증서 폐기 목록 서버에 닿지 못해 curl(schannel)이 실패하면(오류 35, `CRYPT_E_NO_REVOCATION_CHECK`) `--ssl-no-revoke`로 한 번만 더 받는다(2026-12-10, 다른 PC에서 관측). 무결성은 다음 SHA-256 확인이 지킨다. SHA-256이 다르면 지우고 멈춘다. `tools/python-new`에 푼 뒤 옮기고 압축본은 지운다(도중에 끊겨도 반쯤 풀린 `tools/python`이 남지 않음). 같은 이름의 압축본을 `tools/`에 미리 두면 받지 않고 해시만 확인한다.
     - 도구들에는 `tools` 폴더 안의 ASCII 상대 이름만 넘긴다. 앱 경로의 한글을 넘기지 않기 위해서다. 주소의 `%2B`가 다시 풀리지 않게 주소를 쓰는 줄에서는 `call`을 쓰지 않는다.
     - **`.venv`:** 전용 Python으로 만든다. 예전 실행기가 PC의 Python 3.12로 만든 `.venv`도 실행되고 3.12면 그대로 쓴다(torch 등을 다시 받지 않기 위해). 만든 Python이 지워졌거나 앱 폴더를 옮겨 실행되지 않는 `.venv`는 지우고 전용 Python으로 다시 만든다.
     - 왜: 실행기가 정확히 3.12만 찾아, 3.12가 없는 PC(예: 3.15만 설치)에서는 시작하지 못했다. 버전 범위를 넓히는 대안은 버리고 이 방식을 골랐다(2026-11-16 PyPI 확인). `av==18.1.0`은 3.11 이상, `torch==2.8.0`은 3.13까지만 휠이 있다. 3.15는 `torch`·`ctranslate2 4.8.3`·`onnxruntime`(faster-whisper 의존) 모두 휠이 없다. 코드의 `Path.is_junction()`도 3.12부터다. 버전마다 인식·목차 결과를 다시 검증해야 하는 부담도 컸다. 컨테이너(Podman)는 Windows에서 WSL2·Podman Desktop 설치가 먼저 필요해 'bat 한 번 실행' 요구에 맞지 않아 쓰지 않았다.
     - 검증(2026-11-16, 이 PC, 저장소 밖 복사본): 한글·공백이 든 경로에 실행 파일 4개만 두고 PATH에서 Python을 뺐다(`where python`·`where py` 모두 없음). `setup_windows.bat /auto`가 전용 Python(21MB)을 받아 해시 확인 뒤 3.12.16을 풀고, `.venv`를 만들어 패키지를 설치하고 import 검사까지 통과했다(280초, 패키지는 이 PC의 pip 캐시를 씀). 다시 실행하면 1초에 끝났다. `.venv`의 `pyvenv.cfg` `home`을 없는 경로로 바꾸자 `.venv`를 지우고 전용 Python으로 다시 만들었다(263초). Linux 받기·해시·반입본 재사용은 Git Bash에서 확인했다. 풀기는 Windows에서 Linux 압축의 심볼릭 링크를 만들 수 없어 확인하지 못했다. 실제 Rocky 실행, 완전히 빈 PC(캐시 없음)에서의 전체 설치, `start_windows.bat`의 서버 시작까지는 이 변경으로 다시 돌리지 않았다.
     - 설치 과정은 화면과 `.state/setup.log`에 실시간으로 표시한다.
     - `pip check`, 버전 재확인, 주요 패키지 import를 모두 통과해야 준비 완료로 본다.
     - 통과하면 `.state/environment-verified`에 그 Python·`requirements-windows.txt`의 지문을 남긴다(2026-11-01). 지문이 없으면 버전이 맞아도 `--check`가 검사를 다시 한다. 예전에는 첫 설치가 import 검사에서 실패해도 다음 실행이 버전만 보고 준비 완료로 넘어가, 첫 작업에서야 실패했다.
     - 업데이트 직후 첫 실행은 이 검사 때문에 1분쯤 더 걸린다(이 PC 측정 51초, 대부분 torch·transformers 불러오기). 그 뒤로는 0.4초다. `requirements-windows.txt`가 바뀌어도 지문이 바뀌어 한 번 다시 검사한다.
   - `librosa`·`soynlp`는 쓰는 곳이 없어 목록에서 뺐다(2026-11-01). 새 PC에서는 이 둘 때문에만 깔리던 scipy·scikit-learn·numba·llvmlite 등 17개 배포본(약 310MB)을 받지 않는다. 이미 깔린 PC에서는 지우지 않고 그대로 둔다(버전 확인 대상에서만 빠진다).
2. **음성 모델 확인**
   - 먼저 `download_models.py --prune-retired`가 지원을 끝낸 `models/small`·`models/medium` 폴더를 지운다(2026-12-09, 사용자 결정). 대상은 앱 폴더의 그 두 이름뿐이다. 링크·정션이거나 `models`가 다른 곳을 가리키면 지우지 않고, 권한 오류·읽기 전용 마운트(Docker `:ro`)는 경고만 남기고 계속한다. 늘 종료 코드 0이다.
   - `download_models.py --check`가 두 모델의 필수 파일을 확인한다. Cohere Transcribe(`models/cohere`)는 매니페스트의 10개 파일(`alignment_tokenizer/` 하위 폴더 포함)이 모두 있고 비어 있지 않아야 하고(`config.COHERE_MODEL_FILES`), OpenAI Whisper(`models/turbo`)는 `model.bin`·`config.json`·`tokenizer.json`·어휘 파일이다.
   - 하나라도 없으면 `download_models.py`가 고정 revision에서 받아 크기와 SHA256을 검증한다. 전체 약 5.9GB다(Cohere 4.3GB + Whisper 1.6GB).
     - 기준은 Git에 든 `models/MODEL_MANIFEST.json`이다(2026-11-01). 이미 있는 파일과 작은 설정 파일까지 모두 그 크기·SHA256과 맞춘다. 예전에는 Hugging Face 목록 API의 해시로만, 작은 파일은 크기로만 확인했다.
     - 큰 파일은 받은 구간을 `*.part.ranges`에 적고, 끊기면 남은 구간만 이어 받는다. 구간·파일마다 5번까지 2·4·6·8초 간격으로 다시 시도한다. 다 받았는데 해시가 다르면 그 파일을 버리고 처음부터 받는다. 요약 모델(`prepare_analysis.py`)의 GGUF·런타임도 같은 함수(`fetch_verified`)를 쓴다.
3. **분석 모델 확인**
   - `prepare_analysis.py --check`가 Harrier, Qwen3.5-4B GGUF, llama.cpp b11789 CPU 실행 파일을 확인한다. 종료 코드는 0 준비됨·1 받아야 함·2 설정 오류이며, 검사 중 예외는 2라 bat가 받지 않고 멈춘다(2026-11-03).
   - 빠진 것이 있으면 `prepare_analysis.bat /auto`로 준비하고, 과정은 `.state/analysis-setup.log`에 남긴다.
4. **GPU 가속 확인** (`prepare_gpu.py`, 2026-11-13, 5.5)
   - `prepare_gpu.py --check`는 NVIDIA GPU가 없거나(`nvidia-smi` 응답 없음) `SUBTITLE_DEVICE=cpu`면 0으로 끝나고 아무것도 받지 않는다.
   - GPU가 있으면 두 가지를 준비한다. 처음 한 번 약 4.05GB를 받는다.
     - CUDA 빌드 torch: `pip install torch==2.8.0+cu128 torchaudio==2.8.0+cu128`(색인 `https://download.pytorch.org/whl/cu128`, Windows 휠 3.46GB). torch가 놓일 site-packages 디스크의 여유가 7GB, pip 임시 폴더 디스크의 여유가 4GB보다 적으면 받지 않는다(둘이 같은 디스크면 합쳐 11GB, `disk_shortage`). 2026-11-17 전에는 앱 폴더 디스크에 고정 12GB를 요구해, Linux에서는 받지 않는 llama 실행기 몫까지 세었고 여유 10.9GB인 GPU 서버에서 설치를 거부했다(8.2). 설치 뒤 `import torch`가 안 되면 CPU 빌드로 되돌리고 `.state/environment-verified`를 지워 다음 실행이 환경을 다시 검사하게 한다.
     - CUDA llama.cpp 실행기(Windows): b11789의 `llama-b11789-bin-win-cuda-13.4-x64.zip`(160MB)과 `cudart-llama-bin-win-cuda-13.4-x64.zip`(424MB)을 크기·SHA256 확인 뒤 `tools/llama-cuda`에 풀고 압축본은 지운다. 고정 값은 `analysis_model_spec.CUDA_RUNTIME_FILES`에 있다(2026-11-13에 직접 받아 계산, GitHub 공개 값과 같음). 가장 큰 항목(`cublasLt64_13.dll`, 470MiB)이 압축 항목 상한 500MiB 안이라 CPU 런타임과 같은 검사를 쓴다.
   - 실패해도 앱은 시작한다. 준비되지 않은 엔진만 CPU로 돌고 다음 실행 때 다시 시도한다. 과정은 `.state/gpu-setup.log`에 남는다.
   - 필수 설치 흐름(1~3단계의 판정)은 바꾸지 않았다. GPU 준비가 어떻게 실패해도 CPU 실행은 그대로 된다.
5. **FFmpeg 확인** (`prepare_ffmpeg.py`, 2026-11-11, 사용자 지시: 개발을 모르는 사람도 설치만으로 자막 삽입 MP4를 받을 수 있게, Rocky에서도)
   - `prepare_ffmpeg.py --check`가 `tools/ffmpeg/bin/ffmpeg(.exe)`와 `resource-<os>.json`(받은 압축본 SHA256·꺼낸 실행 파일 크기)을 본다. 해시는 계산하지 않아 즉시 끝난다. `SUBTITLE_FFMPEG`로 직접 지정했으면 받지 않는다.
   - 없으면 고정 빌드를 `fetch_verified`(크기·SHA256 확인, 이어 받기, 재시도)로 받아 실행 파일과 라이선스만 꺼내고 압축본은 지운다. Windows는 Gyan.dev FFmpeg 9.0.2 essentials(115MB 압축, 실행 파일 105MB), Linux x86_64는 John Van Sickle FFmpeg 6.0.1 정적 빌드(41MB 압축, 79MB)와 한국어 글꼴 Noto Sans CJK KR(notofonts/noto-cjk Sans2.004, 16MB)이다.
   - 받기에 실패해도 앱은 시작한다(MP4 내보내기만 꺼지고 다음 실행 때 이어 받는다). 화면 안내는 "자막 삽입 MP4를 만드는 FFmpeg가 아직 없습니다. 인터넷에 연결된 상태에서 방울자막을 다시 실행하면 자동으로 받습니다."이다.
   - 빌드 선택 근거: 앱에 든 PyAV 18.1의 FFmpeg에는 `subtitles`·`ass` 필터가 없어(`av.filter.filters_available`로 확인) 자막을 영상에 그릴 수 없다. 두 빌드는 모두 `--enable-libass --enable-fontconfig --enable-libx264`로 빌드되었다(실행 파일 안의 빌드 설정 문자열로 확인). Windows 빌드는 날짜 빌드 대신 버전 태그(9.0.2)를 고정했고 GitHub가 공개한 SHA256과 받은 파일이 같다. Linux는 버전별 고정 주소가 있는 old-releases의 최신(6.0.1)이며, 동적 링크가 없어 Rocky 8(glibc 2.28)·9에서 따로 설치할 라이브러리가 없다.
   - Linux 글꼴: 렌더 때 `worker.render_environment`가 렌더 폴더에 fontconfig 설정(`fonts.conf`: 시스템 `/etc/fonts/fonts.conf` 포함 + `tools/ffmpeg/fonts`)을 쓰고 `FONTCONFIG_FILE`로 넘긴다. 자막 필터의 `fontsdir`에 절대 경로를 넣으면 `:`·작은따옴표 이스케이프가 필요해 쓰지 않았다. 설정을 렌더 때 쓰므로 Windows에서 준비한 폴더를 Rocky로 옮겨도 경로가 맞다.
   - 라이선스: 두 FFmpeg 빌드는 GPL이라 함께 받은 라이선스를 `tools/ffmpeg/LICENSE-<os>.txt`로 둔다. 글꼴은 SIL OFL이다. 앱을 외부에 배포할 때는 FFmpeg 출처를 함께 밝힌다.
6. **서버 실행** (`run_windows.py`)
   - 실행기 잠금을 잡고, 이미 떠 있는 방울자막이 있으면 그 주소를 연다. 이때 bind 할 수 있는 빈 포트는 묻지 않는다(2026-11-03). Windows는 듣는 쪽이 없는 포트 연결을 약 2초 기다려, 예전에는 서버가 없을 때 21개 포트를 묻는 데만 약 17초가 걸렸다.
   - 없으면 8000~8020 중 빈 포트를 고른다.
   - 자식 프로세스 `--serve PORT`로 Uvicorn과 FastAPI를 띄운다. 띄우기 전에 GPU 사용 여부를 한 번 정한다(`compute_device.detect`, 5.5).
   - 서버가 준비되면 전용 Chrome 프로필(`.state/chrome-profile`)로 창을 연다.
   - 서버가 이미 떠 있으면 그 서버를 연다. 단 이 폴더의 서버(`.state/server.json`의 포트)인데 코드 지문이 디스크와 다르면(서버를 켠 채 `git pull` 하고 다시 실행) 처리 중이 아닐 때 그 서버를 화면의 서버 종료와 같은 요청으로 끄고 새로 띄운다(2026-11-13, `replace_stale_app`).
     - 지문: `backend/app/code_version.py`가 `backend/app`의 `.py` 경로·내용(줄바꿈 CRLF·LF는 같게 봄)으로 만든 16자리 값. 서버는 시작할 때의 값을 `/api/config`의 `code_version`으로 낸다. 지문이 없으면 이 기능 이전의 서버라 낡은 서버로 본다.
     - 처리 중 판정: `/api/config`의 `busy`(작업 기록 정리를 막는 `History.busy`와 같은 기준: 진행·대기 중 묶음·영상·렌더·목차/요약 요청, ZIP·구간 다시 인식). `busy`가 없는 예전 서버는 `/api/history`에 지울 수 없는(`can_delete=false`) 기록이 있는지로 본다. 알 수 없으면 처리 중으로 보고 끄지 않는다. 처리 중이면 그대로 열고 실행 창에 '처리가 끝난 뒤 서버 종료 후 다시 실행' 안내를 남긴다.
     - 서버를 띄운 실행기는 잠금을 쥐고 있으므로, 다시 실행한 실행기는 낡은 서버를 끈 뒤 그 실행기가 정리를 마치고 잠금을 놓을 때까지(최대 45초) 기다렸다가 잠금을 잡아 새로 띄운다. 그사이 다른 실행기가 새 서버를 먼저 띄웠으면 그것을 연다.
     - 다른 폴더의 서버는 낡았다고 보지 않는다(그 폴더의 작업을 끄지 않는다).
     - 왜: 화면 파일은 서버가 디스크에서 바로 읽어 새것인데 서버 코드는 예전 것이라, 새 화면 기능이 예전 서버와 엇갈렸다(실시간 미리보기 칸만 생기고 글이 오지 않아 커서만 깜빡임, 8.2).
   - 서버가 뜰 때 받다가 죽어 DB 행 없이 남은 업로드 폴더와 지난 실행의 ZIP 폴더를 지운다(8.6). 정리 실패는 로그만 남기고 계속 뜬다.

전제와 한계:
- Python을 미리 설치하지 않아도 된다. 첫 실행 때 전용 Python 3.12를 `tools/python`에 받는다(1단계). PC에 깔린 Python은 버전과 무관하게 쓰지 않는다.
- 앱 폴더를 옮기면 `.venv`가 옛 위치의 전용 Python을 가리켜 실행되지 않는다. 다음 실행 때 `.venv`를 다시 만들고 패키지를 다시 받는다(인터넷 필요).
- 인터넷은 첫 준비 때만 필요하다. 준비가 끝나면 오프라인으로 실행된다.
- 실행 중에는 모델을 내려받지 않는다. 선택한 모델 파일이 없으면 생성을 시작하지 않고 준비 방법을 안내한다.
- FFmpeg는 Git에 넣지 않고 첫 실행 때 받는다(위 5단계). 받지 못했으면 자막을 입힌 MP4 내보내기만 쓸 수 없다. 찾는 순서는 `SUBTITLE_FFMPEG` → `tools/ffmpeg/bin` → PATH다.
- 실패한 단계만 원인과 로그 위치를 보여 주고 창을 유지한다. 성공하면 키 입력 없이 진행한다.
- `start_windows.bat /banner-only`는 ASCII 배너만 출력하고 종료한다.
- 작업 폴더(`workspace/`)를 다른 위치로 옮겨도 된다. DB의 영상·MP4 경로는 절대 경로라, 서버 시작 때 `Store.relocate_media`가 옛 위치를 가리키는 경로를 새 위치로 고친다.
  - 이어 하기 체크포인트는 원본 영상의 경로가 아니라 SHA-256·크기로 같은 파일인지 본다(2026-11-01). 체크포인트 identity 에 `source_path`는 없다(2026-11-02 옛 형식 허용 삭제).
  - 원본 SHA-256은 영상마다 인식 전에 한 번만 계산한다(2026-11-03). Worker가 연 체크포인트를 `Checkpoints.transcribe`에 넘긴다. 예전에는 transcribe가 다시 열어 수 GB 영상을 처음부터 두 번 읽었다.
  - 끝나지 않은 작업 초기화 계획은 만들 때의 작업 폴더(`root`)를 함께 기록하고, 이어 갈 때 대상 경로를 지금 작업 폴더 기준으로 바꾼다. 바꾼 경로도 소유·링크 검사를 다시 거친다. `root`가 없는 예전 계획은 그대로 둔다.
  - 기록된 파일이 없고, 앱이 만든 폴더 구조(`uploads/<묶음>/<영상>/<이름>`, 옛 평면 `uploads/<영상>.<확장자>`, `outputs/<렌더>/subtitled.mp4`)대로 새 위치에 링크가 아닌 파일이 있을 때만 바꾼다.
  - 한계: 재개 체크포인트의 신원에는 원본 절대 경로가 들어 있어, 옮기기 전에 멈춘 영상은 재시작할 때 "처음부터" 확인을 받는다.

Rocky Linux(구현, 실기 미검증): 절차는 [README_DEPLOYMENT](../bangul-subtitle-windows/README_DEPLOYMENT.md)의 Rocky Linux 절에 있다.
- 실행: `bash start_linux.sh`. Windows와 같이 전용 Python(`python-runtime.txt`의 linux 줄, python-build-standalone x86_64 linux-gnu, glibc 2.17 이상)을 `tools/python`에 받아 `.venv`를 만든다. `dnf install python3.12`는 필요 없다. 폐쇄망(`PIP_NO_INDEX`)에서는 받지 않으므로 같은 이름의 압축본을 `tools/`에 반입한다. `BANGUL_PYTHON`으로 직접 지정한 인터프리터(3.12)는 그대로 쓴다(개발·점검용).
- llama.cpp b11789 공식 Ubuntu 빌드는 glibc 2.35라 Rocky 8/9에서 쓸 수 없다. 대상 기기에서 소스 빌드해 `tools/llama/llama-server`에 둔다.
- Linux에서는 CPU 전용 torch 색인을 추가해 CUDA 패키지를 받지 않는다. NVIDIA GPU가 있으면 `start_linux.sh`의 GPU 단계가 torch·torchaudio를 `2.8.0+cu128`로 바꾼다. CPU 색인은 torch·torchaudio 모두 `+cpu` 빌드를 준다. llama.cpp CUDA 실행기는 받지 않으므로 직접 빌드해 `SUBTITLE_ANALYSIS_GPU_RUNTIME`으로 지정한다(미검증). 고정 휠은 모두 manylinux_2_28 이하라 Rocky 8 glibc 2.28을 충족한다(2026-12-09 바꾼 transformers 5.27.0·huggingface-hub 2.6.0은 순수 Python 휠이다. 새로 들어온 torchaudio 2.8.0·kernels 0.19.1과 의존 hf-xet의 Linux 휠이 glibc 2.28을 충족하는지는 확인하지 않았다(8.4)). 폐쇄망에는 `models/cohere`(약 4.3GB)를 인터넷 PC에서 `download_models.py`로 받아 해시 확인 뒤 반입한다. 단 `kiwipiepy_model`은 소스 배포뿐이라 폐쇄망 설치 전 휠로 만들어 둔다.
- Chrome은 `google-chrome`·`google-chrome-stable`·`chromium-browser`·`chromium` 순으로 찾는다. 서버와 Chrome은 별도 세션으로 띄워 Ctrl+C·SIGTERM·SIGHUP이 같은 정상 종료 경로를 탄다.
- 내장 FFmpeg는 OS별 실행 파일(`ffmpeg.exe`/`ffmpeg`)만 찾는다. 폐쇄망 Rocky는 인터넷이 되는 PC(Windows도 됨)에서 `python prepare_ffmpeg.py --platform linux`로 받은 `tools/ffmpeg`를 반입한다. `start_linux.sh`는 없으면 받기를 시도하고, `PIP_NO_INDEX`가 있으면(폐쇄망 설치) 시도하지 않는다. MP4 자막 입히기 글꼴은 Windows `Malgun Gothic`, Linux `Noto Sans CJK KR`(함께 받은 글꼴 또는 시스템 글꼴)이다. Linux의 llama 최대 메모리는 `/proc/<pid>/status`의 VmHWM으로 기록한다.

도커 이미지(구현, Windows Docker Desktop·Rocky 가상머신에서 확인, 실제 서버 미시험): 절차는 [DOCKER_ROCKY](../bangul-subtitle-windows/DOCKER_ROCKY.md)에 있다.
- 구성: `bangul-subtitle-windows/Dockerfile`이 모델 가중치 없는 앱 이미지 `bangul-app` 하나를 만든다(Rocky 9 바탕, 전용 Python 3.12, CPU torch, 소스 빌드 llama-server b11789 `GGML_CPU_ALL_VARIANTS`, FFmpeg). `.dockerignore`가 `models`·`workspace`·`.venv`·`tools`를 뺀다.
- 왜 모델을 빼나: 모델을 넣은 이미지는 압축 7.71GB였고 코드만 고쳐도 통째로 다시 보내야 했다. 사용자 상사 요청(이미지를 나누라)에 따라 모델은 서버 폴더에 한 번 두고 `-v <폴더>:/app/models:ro,z`로 연결한다. 앱은 `<ROOT>/models/<이름>`을 찾으므로 코드 변경이 없다. 모델 이미지를 따로 만드는 안(볼륨에 복사)은 디스크를 두 배로 쓰고 단계가 늘어 고르지 않았다.
- 실행: `CMD`가 `run_windows.configure_environment()` 뒤 `serve(8000)`을 부르고 `HOST`를 `BANGUL_BIND`(기본 `0.0.0.0`, 시험용 `-p` 연결)로 바꾼다. 운영은 `--network host -e BANGUL_BIND=127.0.0.1`로 아래 nginx 구성과 같은 loopback 조건을 만든다.
- 관측: Docker Desktop 기본 메모리(16GB PC의 절반, 8GB)에서는 요약 단계가 스왑으로 15분 한도를 넘겨 실패했다(2026-12-02, 앱 최대 5.1GB + llama-server 3.2GB). WSL 메모리 12GB에서 자막~문제 생성 완료(2026-12-07, Whisper). 모델을 뺀 이미지 CONTENT SIZE 1.22GB. 2026-12-10 VirtualBox Rocky 가상머신(podman 6.1.4)에서 nginx HTTPS(SELinux 허용) 뒤 자막~문제 생성, 랜선을 뺀 폐쇄망 상태 처리, Cohere Transcribe 처리까지 사용자가 확인했다. 실제 서버와 재부팅 뒤 자동 시작(`podman-restart.service`)은 미시험.

역방향 프록시(nginx) 뒤에 두기(내부망 공개 준비, 2026-11-19 리허설):
- 구성: `외부 → nginx(HTTPS) → 앱(127.0.0.1:포트)`. 앱은 계속 127.0.0.1에만 열고, 외부에는 nginx 포트만 연다. 앱 코드는 바꾸지 않는다.
- 앱 쪽: `SUBTITLE_ALLOWED_HOSTS`에 접속 주소를 더해 띄운다(예: `localhost,127.0.0.1,[::1],10.10.10.161`). Windows 실행기는 운영자가 준 값을 덮어쓰지 않는다(`run_windows.configure_environment`, 주지 않으면 이 PC 주소만).
- nginx에서 꼭 넣을 것(이유):
  - `proxy_set_header Host $http_host` — 포트까지 넘긴다. 같은 출처 검사가 Origin의 `host:port`와 Host를 비교하므로 `$host`(포트 없음)를 쓰면 기본 포트가 아닐 때 쓰기 요청이 403이다.
  - `proxy_set_header X-Forwarded-For $remote_addr`, `X-Forwarded-Proto $scheme` — uvicorn이 127.0.0.1에서 온 이 헤더를 믿어 접속자 IP·https를 복원한다. 빠뜨리면 모든 요청이 loopback으로 보여 외부에서 '서버 종료'가 열린다. 사용자가 보낸 값을 덧붙이지 않도록 `$proxy_add_x_forwarded_for`가 아니라 `$remote_addr`를 쓴다.
  - `location = /api/server/shutdown { return 403; }` — 앱의 loopback 검사와 이중으로 막는다.
  - `client_max_body_size`를 `SUBTITLE_UPLOAD_MAX_MB`(기본 8192MB)에 맞추고 `proxy_request_buffering off`. nginx 기본 1MB면 영상 업로드가 모두 413이다.
  - `/api/batches/{id}/events`(SSE)는 `proxy_buffering off`. 긴 다운로드·렌더를 위해 `proxy_read_timeout`을 넉넉히(리허설 1시간).
  - 접속 잠금은 두지 않는다(2026-12-10 사용자 결정: 동시 사용자가 거의 없어 내부망 누구나 쓰게 함. 대안은 nginx `auth_basic` 공용 비밀번호나 `allow`/`deny` IP 제한이었다). 사용자 구분이 없어 접속한 사람은 모두 같은 작업 목록을 보고 지울 수 있다(로그인·소유자 검사 설계는 [MULTI_USER_READINESS](MULTI_USER_READINESS.md) 2.1). 11-19 Windows 리허설은 `auth_basic`을 넣고 시험했다.
- 리허설 파일(저장소 밖, 이 PC 전용): `C:\bangul-nginx\nginx-1.30.7\conf\bangul.conf`, 자체 서명 인증서(30일), 임시 비밀번호 `C:\bangul-nginx\basic-auth.txt`. 결과는 8.2.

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
- 실행기·서버 로그(`.state/launcher.log`·`server.log`)는 8MiB를 넘으면 서버를 띄울 때 `.1`로 돌린다(`run_windows.rotate_log`, 2026-11-12).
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
| 음성 인식 Cohere Transcribe (기본) | `CohereLabs/cohere-transcribe-2.0`, BF16 가중치(CPU float32·GPU bfloat16로 연다) | `models/cohere` |
| 음성 인식 OpenAI Whisper | `mobiuslabsgmbh/faster-whisper-large-v3-turbo` | `models/turbo` |
| 목차 경계 | `microsoft/harrier-oss-v1-270m`, float32 | `models/harrier` |
| 제목·전체 요약 | `unsloth/Qwen3.5-4B-GGUF` Q4_K_M, llama.cpp b11789 | `models/text-analysis`, `tools/llama`(CPU), `tools/llama-cuda`(NVIDIA GPU PC만) |

- 지원을 끝낸 음성 인식 모델(qwen3-asr·komix-medium·large-v3는 2026-10-31, Whisper Small·Medium은 2026-12-09)의 코드는 삭제했다. 그 모델로 만든 과거 기록은 목록·결과 보기·수정 저장이 되고 모델은 `unsupported`로 표시되며, 재시도·재시작은 409로 막힌다.

## 4. 구조

### 4.1 백엔드 (`backend/app/`)

| 영역 | 모듈 |
|---|---|
| 앱·보안 | `main.py`: FastAPI 조립(서비스 생성 순서, 작업 토큰, same-origin·Host 검사, CSP nonce, 정적 파일). `instance_lock.py`(같은 데이터 폴더 중복 실행 방지), `api_models.py`(요청 본문 형식), `upload_routes.py`·`video_routes.py`·`batch_routes.py`·`batch_download_routes.py`·`analysis_routes.py`(API 등록) |
| 설정·공용 | `config.py`: 설정, 모델 경로 해석, FFmpeg 위치. `errors.py`(DomainError), `states.py`(묶음·영상·렌더·목차/요약 상태 묶음의 단일 출처), `file_safety.py`(링크 검사·SHA256·원자적 쓰기), `json_text.py`(해시용 JSON), `diagnostics.py`(JSONL 진단 로그, 일반 로그용 실패 요약 `describe`: 예외 종류 + 마지막 호출 위치 `파일명:줄 함수`. 경로·예외 문구는 남기지 않는다) |
| 저장 | `store.py`: SQLite WAL, `workspace/data/workspace.sqlite3`, 상태 전이. `store_schema.py`: 테이블·트리거·추가 마이그레이션<br>테이블: batches, jobs, segments, revisions, renders, inference_checkpoints, reset_intents, recognition_originals, analysis_requests, analysis_runs, summary_runs, question_runs, job_stage_times |
| 작업 실행 | `worker.py`(단일 직렬 Worker), `derived_runs.py`(목차·요약 서비스의 공통 실행 뼈대), `checkpoints.py`(재개 체크포인트), `recognition_model.py`(Whisper 래퍼 `text-context-v2`), `cohere_asr.py`(Cohere Transcribe 엔진(자식 프로세스)·30초 창 체크포인트, 5.2) |
| 입력 | `media_probe.py`, `subtitle_import.py`(자막 파일 읽기, 5.6), `upload_guard.py`, `upload_storage.py`, `upload_transfer.py`, `file_safety.py`, `waveforms.py` |
| 자막 | `segmentation.py`, `sentence_segmentation.py`, `adaptive_segmentation.py`, `subtitle_reflow*.py`, `segment_edits.py`, `subtitle_results.py`, `subtitle_exports.py`, `clip_retry.py` |
| 사전 | `term_dictionary.py`, `korean_review.py`, `dictionary_learning.py` |
| 묶음·다운로드 | `batch_routes.py`, `batch_download*.py`, `batch_export_plan.py`, `download_names.py`, `history.py`, `reset_jobs.py`, `workflow_status.py` |
| 목차 | `analysis_embedding.py`(Harrier 창 임베딩), `analysis_anchor.py`(reference 방식 계획: 압축 텍스트·Tier·청크·anchor 매칭·LABEL·REFINE·REBALANCE·자막 snap), `analysis_topics.py`(단계·체크포인트·검증), `analysis_model*.py`(llama.cpp), `analysis_service.py`(요청·실행)·`analysis_status.py`(화면 상태 판정)·`analysis_requests.py`·`analysis_schema.py`·`analysis_validation.py`, `analysis_compat.py`(결과 조립·km101 투영), `analysis_exports.py`, `analysis_routes.py` |
| 전체 요약 | `summary_service.py`, `summary_generation.py`, `summary_context.py`, `summary_style.py` |
| 목차별 문제 | `question_service.py`(요청·실행), `question_generation.py`(생성·검증·AIHub 형식 변환) |

### 4.2 프런트엔드 (`frontend/`)
- 빌드 단계가 없는 정적 HTML·CSS·JS다.
  - 핵심 로직(classic `defer` 스크립트, 전역 공유): `app.js`(전역 state·API 도구·SSE·초기화), `queue-view.js`(처리 현황 목록), `generation-controls.js`(모델·분할 설정과 버튼 상태), `upload.js`(업로드·끌어다 놓기), `transcript.js`(자막 목록·편집·저장·비교), `live-typing.js`(처리 중 실시간 인식 미리보기), `downloads.js`(자막·MP4 다운로드, 마지막에 `init()` 호출)
  - 화면 단위: `segment-editor.js`, `video-review.js`, `analysis.js`, `whole-summary.js`, `history.js`, `batch-download.js`, `korean-review.js`, `dictionary-learning.js`, `file-waveforms.js`, `progress-status.js`, `server-control.js`, `theme.js`, `quality-analysis.js`, `subtitle-input-size.js`, `json-view.js`(결과 JSON 보기), `result-table.js`(결과 표 보기), `question-view.js`(목차별 문제 보기)
- 외부 라이브러리는 로컬에 번들한다. WaveSurfer 7.12.12는 SHA512 integrity와 라이선스를 함께 보관한다. Pretendard 글꼴도 로컬에 둔다. CDN은 쓰지 않는다.
- 그림은 `frontend/images/`에 두고 `/assets/images/`로 낸다. 정적 파일 MIME은 OS 등록과 무관하게 `main.py` `STATIC_MIME_TYPES`가 정한다(`.css`·`.js`·`.woff2`·`.png`·`.svg`·`.webp`). 처리 중 빈 화면 방울이는 `transcript.js` `emptyStateMascot`이 `<picture>`로 그린다: 타이핑 애니메이션 `bangwooli-typing.webp`이고 동작 줄이기 설정에서도 같다(2026-11-11, 사용자 결정). WebP를 못 읽으면 `error` 수신기(`{once: true}`)가 정지 PNG `bangwooli-typing-still.png`로 한 번만 바꾼다. 그림 URL은 `appURL()`을 거쳐 프록시 접두사를 따르고, 파일이 바뀌면 SHA-256 앞 12자리를 `?v=`로 붙인다. 화면 기준은 [DESIGN](../DESIGN.md)의 '빈 화면 방울이'다.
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
| 묶음 | `GET /api/batches`, `/{id}`, `/{id}/events`(SSE)<br>`POST .../start`, `/stop`, `/restart`, `/output-stage`(일시중지 중 생성 범위 변경), `.../reset-plan`, `/reset` |
| 일괄 다운로드 | `/api/batches/{id}/download-plan`, `/downloads`, `/api/batch-downloads/{id}`(`/cancel`, `/file`) |
| 영상 | `/api/videos/{id}/` 아래: `source`(GET·HEAD, 원본 재생), `retry`, `waveform`, `subtitles`(GET·PUT), `clip-retry`, `reflow`, `review`, `download`, `preview`, `render`, `dictionary-candidates`, `dictionary-register` |
| 목차·요약 | `/api/videos/{id}/analysis`(GET·POST, `/cancel`, `/download?format=txt·json·km101·vtt·csv·zip·table`, `table`은 화면 결과 표용 JSON `{columns, rows}`), `/api/videos/{id}/summary`(GET·POST, `/cancel`), `PUT /api/videos/{id}/overview`(수정 모드에서 고친 목차 제목·소제목·구간 요약과 전체 요약·태그 저장) |
| 기타 | `/api/clip-retries/{id}`, `/api/renders/{id}`, `/api/history` |

- `/api/config`의 `capabilities`는 화면이 서버 기능을 확인하는 표시다(`live_preview: 1`이면 SSE 에 미리보기 글 `heard*`를 싣는다). `code_version`(이 서버가 실행 중인 코드 지문), `restart_required`(디스크 코드가 바뀌어 다시 시작해야 함), `busy`(처리·생성·다운로드가 진행·대기 중, 3.1)를 함께 낸다.

## 5. 처리 순서와 음성 인식

### 5.1 영상별 처리 순서 (구현)
단일 Worker가 영상 하나를 끝까지 처리한 뒤 다음 영상을 시작한다. 자막 파일로 등록한 작업은 1을 건너뛰고 올린 자막을 그대로 저장한 뒤 2부터 한다(5.6).

1. 음성 인식
2. 목차 창 신호(Harrier)
3. 목차 계획·제목·소제목·구간 요약(Qwen anchor)
4. 전체 요약·키워드(Qwen)
5. 목차별 객관식 문제(Qwen, 생성 범위가 `문제 생성`인 묶음만. 7.3)

모델 자원 관리:
- STT 모델은 목차 단계 전에 해제한다. 큐가 비어 쉴 때도 텍스트 모델과 함께 해제한다(2026-11-03). 예전에는 마지막 영상이 음성 인식에서 실패하는 등 목차 단계를 거치지 않으면 다음 작업까지 메모리에 남았다.
- Qwen은 한 영상의 제목·요약·문제에서 같은 프로세스를 함께 쓰고, 다음 STT 전에 종료한다.
- MP4 렌더와 구간 다시 인식도 같은 큐를 쓴다.

작업 대기열(2026-11-09, 사용자 지시):
- 다른 작업이 처리 중이어도 새 작업(`+` → 업로드 → 시작)과 일시중지된 작업의 재시작을 거절하지 않는다. 묶음은 바로 `running`이 되고 영상은 `queued`로 그 뒤에 줄을 선다. 한 작업 안에서 처리 중일 때 영상을 더 넣지 못하는 것은 그대로다(시작한 묶음은 draft가 아니다).
- 순서: 단일 Worker가 시작 순서대로 묶음을 끝까지 처리한다. 시작·재시작 시각을 `batches.queued_at`에 남기고, 큐의 묶음 항목과 큐가 빌 때의 재개(`_resume_idle_work`)가 같은 `Worker._run_batches`로 `running` 묶음을 `queued_at`(같으면 만든 시각) 순서로 돈다. 큐 항목은 '처리할 묶음이 생겼다'는 신호로만 쓴다. 항목 순서를 따르면 일시중지했다 재시작한 묶음의 옛 항목이 먼저 시작한 묶음을 앞질렀고, 그동안 앞 묶음은 '대기 중'으로도 보이지 않았다. 남은 옛 항목은 할 일이 없어 지나간다.
- 휴지통: 차례를 기다리다 일시중지한 묶음은 휴지통에 넣을 수 있다. 그 옛 항목을 꺼내면 `Worker.batch`가 410을 조용히 넘기고, 실패 기록(`_recover_operation`)도 `store.batch()` 대신 영상 상태를 직접 읽는다. 예전에는 같은 410으로 복구까지 실패해 Worker가 `fault`로 멈추고 뒤 묶음이 처리되지 않았다.
- 재시작 검사: 재시작은 `started`를 지우므로 '재시작 → 차례 전에 다시 일시중지'한 영상은 `started`가 비어 있다. 재시작 라우트는 `started`가 있거나 체크포인트 행이 있으면 체크포인트를 열어 보고, 열 수 없으면 '처음부터 재시작' 확인을 묻는다.
- 표시: 묶음 응답·작업 목록·기록 관리 목록의 `waiting_turn`이 참이면 '대기 중'이다. 기준은 처리 중 영상이 없고 먼저 시작한 `running`·`stop_requested` 묶음이 있는 것이다(`store.waiting_batch_ids(db)`). 영상 목록은 그동안 모두 '대기', 처리 현황은 '앞 작업이 끝나면 시작'이고 진행 단계는 켜지지 않는다. 시작 안내는 '앞 작업이 끝나면 자동으로 시작합니다.'다.
- 서버 비정상 종료: 처리 중 영상이 없는 `running` 묶음(차례를 기다리던 묶음)의 대기 영상은 실패가 아니라 `stopped`로 남겨 재시작만 누르면 된다(`Store.recover`). 정상 종료는 기존처럼 모든 `running` 묶음을 일시중지한다.
- 실패 영상 재시도(2026-11-09, 사용자 지시): 다른 작업이 처리 중이어도 받는다(`Store.retry`).
  - 끝난 묶음(`partial`·`failed` 등)의 영상이면 묶음이 `running`이 되고 `queued_at`을 지금으로 해 맨 뒤에 줄을 선다. 영상 목록 '대기', 기록 '대기 중', 알림 '앞 작업이 끝나면 이 영상을 다시 처리합니다.'다.
  - 처리 중이거나 차례를 기다리는 같은 묶음의 영상이면 묶음 순서(`queued_at`)는 그대로 두고, Worker가 그 묶음의 남은 영상을 끝낸 뒤 이 영상을 처리한다. Worker가 영상을 끝까지 돈 뒤 `finish_batch(keep_queued=True)`를 부르고, 그사이 되돌린 `queued` 영상이 있으면 묶음을 닫지 않고 한 번 더 돈다. 같은 쓰기 잠금 안에서 확인하므로 재시도와 엇갈려도 그 영상이 `interrupted`로 남지 않는다. 예전에는 Worker가 지나간 자리라 처리되지 않아 재시도를 409로 막았다.
  - 막는 경우(409): 일시중지 정리 중(`stop_requested`), 작업 초기화 중, 실패 상태가 아님, 인식 원본이 이미 있음. 화면은 앞의 두 상태에서 재시도 버튼을 끈다(`queue-view.js`).
- 한계: 구간 다시 인식·MP4 만들기는 같은 큐라 대기 중인 묶음까지 끝난 뒤 돈다. 앞 묶음이 목차 모델 대기 등으로 멈추면 Worker는 다음 묶음으로 넘어간다(기존 유휴 재개 동작). 대기 중인 묶음도 처리 중으로 보아 휴지통으로 옮길 수 없으니 먼저 일시중지한다. 같은 시각(해상도 안)에 둘을 시작하면 둘 다 '대기 중'으로 보이지 않을 수 있다.

화면 표시와 상태:
- 처리 단계 4개의 이름(2026-11-01 개편, 사용자 지시): 음성 추출 / 자막 생성 / 목차 구성 / 내용 요약. 서버 처리 순서는 그대로이고 화면 판정만 바뀌었다(`progress-status.js`).
  - 음성 추출: 인식 모델 준비와 오디오 디코딩·음성 구간 검출(`processing_phase` `model_loading`·`audio_analysis`). 모델 준비를 여기에 넣어야 단계가 거꾸로 움직이지 않는다.
  - 자막 생성: 인식 창 진행과 저장(`transcription`·`saving`). 멈추거나 실패한 영상은 `progress>0`이면 이 단계로 본다.
  - 목차 구성: 창 신호 계산(`chapter_*`, Qwen 단계 제외). 목차 작업을 집어 든 직후의 단계값도 `chunking`이라 여기에 든다(`loading`으로 시작하면 자막 완료 직후 '내용 요약'으로 잠깐 튀었다가 돌아왔다).
  - 내용 요약: Qwen 목차 계획·제목·소제목·구간 요약과 영상 전체 요약(`chapter_titles*`, `summary_*`). 이전의 '목차별 제목 생성'·'영상 전체 요약 생성' 두 단계를 합쳤다.
  - 문제 생성(2026-11-13, 사용자 지시): 목차별 문제 생성(`question_*`). 생성 범위가 `문제 생성`인 묶음에서만 다섯 번째 줄로 보이고, 그 밖에는 숨긴다. 단계 시간 키는 `questions`다.
- **생성 범위(2026-11-11, 사용자 지시. 2026-11-04의 '자막만 생성' 체크박스를 바꿈):** 작업 설정의 `자막 분할 방식` 아래 행에서, 다른 설정처럼 왼쪽 이름 `생성 범위` 오른쪽의 4단계 슬라이더 `#output-stage`로 고른다. 왼쪽부터 **자막 생성 · 목차 구성 · 내용 요약 · 문제 생성**이고(처리 현황 단계 이름과 같다. 4단계는 2026-11-13 사용자 지시로 더함), 새 작업(시작 전 draft 포함)의 기본은 문제 생성이다(2026-11-16 사용자 지시. 그 전 기본은 내용 요약). 기본값은 화면(`batchOutputLevel`·`index.html` 초기값)에만 있고 마지막 선택을 저장하지 않는다(localStorage 없음). 서버 `StartBody`는 `output_stage`가 없는 옛 호출을 그대로 `summary`로 받는다(화면은 늘 값을 보낸다). 작업 시작 전과 일시중지된 작업에서 바꿀 수 있다(아래 '일시중지 후 변경').
  - 저장: `POST /api/batches/{id}/start`의 `output_stage`(`subtitles`·`chapters`·`summary`·`questions`)를 묶음의 세 열로 남긴다. `subtitles` → `batches.subtitles_only=1`, `chapters` → `batches.skip_summary=1`, `summary` → 모두 0, `questions` → `batches.make_questions=1`(2026-11-13 추가 열, 기본 0). 기존 작업은 열 기본값 0이라 바뀌지 않는다. 옛 호출의 `subtitles_only`(불리언)도 계속 받으며, `output_stage`가 없으면 그 값으로 정하고 둘이 어긋나면(`subtitles_only=true`인데 `output_stage`가 `subtitles`가 아님) 422다. 두 열은 묶음 응답에 그대로 실린다. 자막 결과와 무관하므로 체크포인트 지문에는 넣지 않는다.
    - 판단: 세 상태를 열 하나(`output_stage TEXT`)로 두는 안은 옛 DB의 `subtitles_only`를 옮겨 적는 마이그레이션과 이 열을 읽는 화면 6곳의 변경이 필요했다. 추가 전용 열 `skip_summary` 하나로 기존 열·화면을 그대로 두었다.
  - 처리: `Store.complete`는 `subtitles_only` 묶음이면 목차·요약 요청을, `skip_summary` 묶음이면 요약 요청만 등록하지 않는다. `make_questions` 묶음이면 요약 요청과 함께 문제 요청(`question_runs`)도 등록한다. Worker는 요청 행만 보고 움직이므로 `subtitles_only`는 영상마다 STT만, `skip_summary`는 STT·목차 창 신호·목차 계획·제목·소제목·구간 요약까지 돌고 다음 영상으로 넘어간다. 일시중지 후 재시작·재시도·체크포인트 복구도 모두 `complete()`를 거치므로 같은 범위를 따른다. `workflow_status.snapshot`은 `subtitles_only`면 자막 완료를, `skip_summary`면 목차 단계 완료를, `make_questions`면 문제 단계 완료까지를 영상 완료로 본다(`len(stages)`가 범위가 요구하는 단계 수와 같을 때. `skip_summary` 영상의 `workflow_finished`는 목차 실행 행에 끝난 시각이 없어 비어 있다. 화면은 이 값을 쓰지 않는다). `POST /api/videos/{id}/analysis`는 `subtitles_only`에서, `/summary`는 두 범위 모두에서 409로 거부한다.
  - 화면: 처리 현황은 `subtitles_only`면 음성 추출·자막 생성 2단계, `skip_summary`면 목차 구성까지 3단계만 보인다(시작 전 새 작업·draft는 슬라이더 값을 따라 2~5단계, 2026-11-13: 4단계면 문제 생성까지 보인다). `skip_summary`에서는 목차별 제목 진행(`chapter_titles*`)과 그 시간(`titles`)을 '목차 구성'에 넣고, 목차/요약 패널의 전체 요약 칸(`#whole-summary`)을 숨기며 요약 상태를 폴링하지 않는다. `subtitles_only`에서는 `목차/요약`·`CSV`·`JSON` 칩이 꺼지고, 영상별 다운로드는 TXT·SRT·VTT·SMI·MP4만, 일괄 다운로드는 목차 항목만 빠진다(MP4는 사용자 확정으로 유지, 기존처럼 FFmpeg가 있을 때만 켜진다). `skip_summary`의 목차 다운로드는 전체 요약·태그가 빈 값으로 나간다(`analysis_compat.km101`의 기존 동작).
  - 조작(`generation-controls.js`): 트랙·단계 이름을 누르면 그 단계로 옮겨 가고, 손잡이를 끌면 따라오다가 놓으면 가장 가까운 단계에 맞춰진다(3px 미만으로 움직인 누름은 클릭). 키보드는 왼쪽·아래 화살표(한 단계 낮춤), 오른쪽·위 화살표(높임), Home·End. 접근성은 `role="slider"`, `aria-valuemin/max/now`, `aria-valuetext`(예: `목차 구성까지`), 잠금은 `aria-disabled="true"`와 `tabindex=-1`이다. 포커스 링은 키보드 포커스에만 그린다: 누를 때 `data-pointer-focus`를 붙이고 키 입력·포커스 잃음에 지우며, CSS는 `:focus-visible:not([data-pointer-focus])`에만 트랙 링을 그린다(2026-11-16 관측). 시작 전(draft)과 일시중지된 묶음(`stopped`)에서만 풀리고, 처리 중·일시중지 요청 중(`running`·`stop_requested`)에는 잠긴 채 `일시중지하면 생성 범위를 바꿀 수 있습니다.` 툴팁을 단다. 모양은 `DESIGN.md`의 생성 범위 슬라이더 항목을 따른다.
  - 일시중지 후 변경(2026-11-11, 사용자 지시 '모든 단계에 대해 바꿀 수 있는 시점이면 바꿀 수 있게'): 일시중지된 묶음에서 슬라이더를 놓거나 키를 누르면 `commitOutputStage`가 `POST /api/batches/{id}/output-stage` `{output_stage}`로 바로 저장한다(값이 그대로면 보내지 않는다). 서버(`Store.change_output_stage`, `output_stage.py`)는 한 `BEGIN IMMEDIATE` 트랜잭션에서 다음을 한다.
    - 조건: 묶음이 `stopped`일 때만 된다. 그 밖은 409, 없는 묶음 404, 휴지통 410. Worker와 목차·요약 서비스는 `stopped` 묶음을 실행하지 않으므로 변경과 경합하지 않는다.
    - 늘리기(1→2, 1→3, 2→3, ○→4)는 언제나 된다. 자막이 끝난 영상 중 더해진 단계의 요청·실행·결과가 하나도 없는 영상에 `Store.complete`와 같은 목차·요약 요청을 영상 순서대로 남긴다. 취소됐던 목차 요청과 입력이 같으면 dedupe 키가 겹치므로 직전 요청을 부모로 새 요청을 만든다. 자막이 아직 없는 영상은 재시작 뒤 `complete()`가 새 범위로 등록한다. 재시작하면 `Worker.batch`가 영상 순서대로 남은 요청을 처리하므로 앞 영상의 더해진 단계가 먼저 돈다.
    - 줄이기(3→2, 3→1, 2→1)는 빠지는 단계를 아직 어느 영상도 시작하지 않았을 때만 된다. 그 단계 실행이 완료·실행 중이거나, 대기 상태라도 체크포인트·진행률이 남아 있으면(일시중지로 중간에 멈춤) 409 `이미 {단계} 단계를 시작했거나 마친 영상이 있어 범위를 줄일 수 없습니다. 범위를 늘리는 것은 가능합니다.`다. 만든 결과나 일부 진행을 숨기거나 버리지 않기 위해서다. 실패한 실행은 보여 줄 결과가 없어 막지 않는다. 통과하면 빠지는 단계의 시작 전 요청·실행(목차 pending·queued, 요약·문제 pending·queued)을 `cancelled`로 바꾼다(행은 지우지 않는다). 4단계에서 줄일 때 빠지는 단계 이름은 `문제 생성`이다.
    - 줄인 결과 멈춘 영상도 남은 목차·요약 요청도 없으면 묶음을 그 자리에서 끝난 상태(`completed` 등)로 확정한다. 그대로 `stopped`로 두면 재시작할 영상이 없어 묶음이 멈춘 채 남기 때문이다. 화면은 이때 `남은 단계가 없어 작업을 마쳤습니다` 알림을 띄운다.
    - 화면: 성공하면 응답 묶음으로 영상 목록·처리 현황·검토 화면·목차/요약 패널을 다시 그린다(처리 현황 단계 수가 곧바로 바뀐다). 실패하면 오류 알림을 띄우고 슬라이더를 묶음 값으로 되돌린다.
  - 한계: 처리 중에는 바꿀 수 없다(먼저 일시중지). 이미 시작한 단계는 뺄 수 없다. 자막만 생성한 묶음이 끝나면 Whisper가 다음 작업이나 서버 종료 때까지 메모리에 남는다(다음 일반 작업은 기존 `prepare_text_model`이 내린다).
- 상태 표시는 대기·진행 중·완료 세 가지뿐이다.
- **기준 영상(2026-11-02, 사용자 지시):** 처리 현황(단계 4개·오류 띠·`#elapsed`)은 영상 목록에서 고른 영상, 곧 검토 영역에 띄운 영상 기준이다. 영상을 고르면 검토 영역과 함께 바로 바뀐다(`selectJob` → `renderProgress` → `ProgressStatus.render(batch, selectedId)`). 고른 영상이 없을 때만 처리 중 → 대기 → 마지막 완료 영상 순으로 스스로 고른다. 진행 중 빛은 고른 영상이 처리 중일 때만 켜진다. `N개 완료`는 묶음 전체 수다.
- 처리 현황 제목 오른쪽에는 `#elapsed`만 표시한다(확정, 2026-10-30).
- **단계별 소요 시간(2026-11-04, 사용자 지시):** `job_stage_times`(영상·단계별 `seconds`·`started`)에 쌓고 `jobs[*].stage_times`로 내보낸다(`stage_times.py`). 화면(`progress-status.js`)은 `seconds + 지금 - started`로 그린다.
  - 단계: `audio`(모델 준비·음성 구간 검출), `subtitle`(인식·저장), `chapter`(경계 계산), `titles`+`summary`(화면의 내용 요약). 단계 구분은 처리 현황 표시 기준과 같다.
  - 메모리가 아니라 DB에 두는 이유: 서버를 다시 켜거나 작업 기록을 열어도 시간이 남아야 한다.
  - 일시중지 뒤 이어 하면 이어 쌓고 멈춘 시간은 세지 않는다. 서버가 꺼져 있던 구간은 버린다(`Store.recover`). 체크포인트를 버린 재시작은 전 단계, 새 목차 실행은 목차·제목·요약, 새 요약 실행은 요약 기록을 지운다.
  - 검증(2026-11-04): Python 전체 714개 중 새 `test_stage_times` 5개는 설정 오류로 첫 실행에서 실패해 고친 뒤 `test_stage_times`·`test_video_workflow` 17개를 다시 돌려 통과했고, 나머지 709개는 통과(skipped 3). Playwright `whitebox-frontend`·`light-sidebar`·`theme-polish` 54개 통과. 화면은 모의 데이터로 라이트·다크, 1440·1024·800·390px에서 확인했다(`12시간 34분 56초`도 한 줄). 실제 영상을 처음부터 끝까지 돌려 시간을 재 보지는 않았다.
  - 한계: 체크포인트에서 이어 할 때 모델 준비 시간은 음성 추출에 더해지지만 화면은 이미 자막 생성을 진행 중으로 보여, 그동안 음성 추출 시간이 늘어난다. 이 기능 이전에 처리한 영상은 기록이 없어 시간을 비운다. 기록 실패는 로그만 남기고 영상 처리를 멈추지 않는다.
  - 고른 영상이 처리 중이면 `경과 mm:ss`, 다른 영상을 처리 중이면 '다른 영상 처리 중', 그 밖에는 작업 시작 전·일시중지됨·앞 작업이 끝나면 시작·다음 영상 준비 중·처리 종료·분석 미완료를 표시한다.
  - 별도 묶음 상태 문구와 하단의 '실패 N개' 행은 두지 않는다. 실패는 영상 목록 상태와 오류 안내로 확인한다.
- 헤더 설명 문구는 'AI 기반 영상 분석 프로그램 | 디지털러닝센터 제작'이다.
- `jobs.state=completed`는 자막 저장 완료를 뜻한다.
- 영상의 `완료` 표시와 완료 건수는 현재 저장 버전의 목차·제목·전체 요약이 모두 성공했을 때만 센다.
  - GET과 SSE 응답에 `workflow_state/phase/error/finished`를 제공한다.
  - 처리 중(`processing`)인 영상에만 실시간 미리보기 글 `heard`(최근 60줄)·`heard_count`(이번 실행 전체 줄 수)·`heard_epoch`(실행 시작 시각)를 싣는다. worker 메모리(`Worker.activity`)에만 있고 DB·체크포인트 형식은 그대로다. 6장 '처리 중 실시간 미리보기'.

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
- **두 엔진 (2026-12-09, 사용자 확정):** 화면 왼쪽 **Cohere Transcribe**(`cohere`, 기본, 버튼 `Transcribe`)와 오른쪽 **OpenAI Whisper**(`turbo`, 버튼 `Whisper`) 중 고른다. `/api/config`의 모델 `label`과 지원하지 않는 모델 오류 문구도 버튼 이름을 쓴다. 엔진은 작업에 저장된 모델 id로 고른다(`checkpoints.checkpoint_manager`, `worker.load_model`). 두 엔진 모두 같은 원본 결과 형식(`{start, end, text, words}`)을 내므로 저장·세 분할 방식·편집·실시간 미리보기는 같은 경로다.
  - turbo 작업의 모델 id·저장소·추론 옵션·체크포인트 identity는 Cohere 도입 전과 같다(`tests/test_turbo_frozen.py`가 도입 전 값을 고정). 멈춰 둔 turbo 작업은 그대로 이어 한다. 바뀐 것은 화면 이름(Large → OpenAI Whisper)뿐이다.
  - Small·Medium으로 만들다 멈춘 작업은 모델이 `unsupported`로 보이고 결과 보기·수정·다운로드만 된다. 재시작·재시도는 409다(DB는 고치지 않는다).
- **OpenAI Whisper(`turbo`) 설정:** faster-whisper/CTranslate2, 한국어, beam 5, VAD, 단어 시각. CPU는 int8, NVIDIA GPU는 float16이다(5.5). VAD는 장치와 무관하게 CPU로 돈다(faster-whisper가 onnxruntime CPU로 고정). 아래 '어댑터'·'창 경계' 항목은 turbo에만 해당한다.
- **모델 선택:** 생성을 시작하기 전에 고르고, 시작한 작업에서는 잠근다. 재개와 재시도는 그 작업에 저장된 모델을 그대로 쓴다.
- **어댑터 `text-context-v2`:** 앞 창에서 넘겨받는 prompt에서 timestamp token과 쉼표가 들어간 token(어휘 30개)을 뺀다. 마침표·낱말 문맥은 그대로 넘긴다.
  - timestamp 제거(v1, 2026-10-26)는 앞 구간의 시각 패턴이 뒤로 번지는 것을 줄인다.
  - 쉼표 제거(v2, 2026-11-02)는 쉼표 많은 문맥을 모델이 따라 해 쉼표가 늘고, 그 출력이 다시 문맥이 되는 고리를 끊는다. 4시간 rs101에서 3시간 10분 뒤로 거의 어절마다 쉼표가 붙었다(8.2).
  - 대안: 문맥을 통째로 끄면(`condition_on_previous_text=False`) 2026-10-26 조사에서 18초 긴 자막이 생겼다. 일정 간격마다 문맥을 비우는 안은 간격을 따로 정해야 하고 비우기 전까지 고리가 다시 자랄 수 있다. 쉼표만 빼는 쪽이 원인 토큰만 끊고 나머지 문맥은 지킨다.
  - 정책 이름은 체크포인트 identity에 들어간다. v1로 중단된 작업은 이어 하지 않고 처음부터 재시작을 확인받는다. 완료된 결과는 바뀌지 않는다.
  - 한계: 잘못 들은 낱말(예: rs101 후반의 '재엄소')이 문맥으로 이어지는 것은 그대로다. 물음표 등 다른 문장부호가 같은 식으로 번지는지, 4시간 전체를 다시 인식했을 때의 결과는 확인하지 않았다.
- **창 경계를 넘는 단어 없는 조각 (2026-11-09):** 이어 하기 위치는 창마다 '다음 창 시작(seek)'으로 저장한다(`checkpoints.py` `_save_window`). 단어 시각을 켜면 faster-whisper는 다음 창을 마지막 **단어** 끝에서 시작하므로(`get_end`), 창 끝에 단어 시각이 없는 조각(문장부호만 남은 조각 등)이 있으면 그 조각이 경계를 넘는다.
  - 예전에는 이 경우 '안전한 디코딩 창 경계를 확인할 수 없어 재개 위치를 저장하지 않았습니다.'(409)로 영상이 실패했다. 인식이 결정적이라 재시도해도 같은 자리에서 다시 실패했다.
  - 지금은 그 조각을 원본 결과(raw)에서만 빼고 경고 로그를 남긴 뒤 계속 인식한다. 그 음성은 다음 창이 경계부터 다시 인식한다. 조각의 토큰은 prompt에 남겨, 끊김 없이 인식할 때 라이브러리가 쓰는 문맥과 같게 한다.
  - 계속 거부(409)하는 경우: seek가 뒤로 가거나, 단어 시각이 **있는** 조각이 경계를 넘을 때. 라이브러리 코드상 생기지 않는 경우라 원인을 모른 채 저장하지 않는다.
  - 한계: 뺀 조각의 글자를 다음 창이 다시 내놓는다는 보장은 없다. 문장부호가 아닌 글자였다면 그 글자가 자막에서 빠질 수 있다. 실제 영상으로 이 경우를 재현해 확인하지는 않았다(합성 테스트만).
- **Cohere Transcribe(`cohere`, `cohere_asr.py`, 2026-12-09):**
  - 모델: `CohereLabs/cohere-transcribe-2.0`(2B Conformer 인코더-디코더, Apache-2.0) revision `48365bd792a8542f8a833ee468c261106a9dc80d`, transformers 5.27.0의 `cohere_asr_v2`. CPU는 float32, NVIDIA GPU는 bfloat16(5.5). 로컬 파일만 연다(`local_files_only=True`).
    - CPU에서 bfloat16을 쓰지 않는 근거: 0단계 실측에서 float32보다 약 10배 느렸다.
  - 별도 프로세스: 모델은 서버가 아닌 자식 프로세스(`multiprocessing` spawn, `cohere_asr._serve`)에 올린다. 서버 쪽 `CohereASR`는 창 음성(30초 이하 배열)을 보내고 자막 줄을 받는 대리자다. 자막 단계가 끝나 모델을 놓으면(`Worker._drop_speech_model`, 장치와 무관) 자식을 닫아 메모리·VRAM이 OS에 바로 돌아간다.
    - 근거: 서버 안에서 올리면 Windows PyTorch 할당기(mimalloc)가 해제한 메모리를 돌려주지 않아 약 14GB 커밋이 서버 재시작 때까지 남았다(8.2 2026-12-09). 할당기 설정으로 돌려받는 방법은 인식이 65~75% 느려져 버렸다.
    - 오류: 자식의 예외는 종류·문구·상태 코드로 넘어와 다시 만든다(`DomainError`는 상태 그대로, `MemoryError`는 그대로, 나머지는 `RuntimeError`). 자식이 죽으면(메모리 부족으로 OS가 끝낸 경우 등) `RuntimeError`로 그 영상이 실패하고, 다음 작업은 새 자식을 띄운다(`alive`). 서버가 죽으면 자식은 연결이 끊긴 것(EOF)을 보고 스스로 끝난다.
    - 비용: spawn 자식이 torch·transformers를 새로 import하므로 모델을 올릴 때마다 몇 초 더 든다(로드 약 20~32초 측정). 인식 속도는 같은 PC에서 번갈아 잰 결과 일관된 차이가 없었다.
  - 호출: `language='ko'`(고정, 사용자 결정), `transcript_mode='verbatim'`(말한 그대로, 사용자 확정), greedy(`do_sample=False`), `return_alignment_logits=True` → `processor.align_word_timestamps`로 낱말 시각을 얻는다. 낱말 정렬(`forced_align`)에 torchaudio가 필요해 `torchaudio==2.8.0`을 함께 고정한다(2.9부터 이 함수가 빠짐).
  - 프롬프트·사용자 어휘는 모델이 지원하지 않아 쓰지 않는다. turbo의 앞 창 문맥(`text-context-v2`)에 해당하는 것이 없다.
  - 창: Silero VAD(turbo와 같은 `faster_whisper.vad`) 음성 구간을 30초 이하 창으로 묶는다. 30초 넘는 구간은 시작+10초~30초 사이에서 가장 조용한 20ms 프레임(200ms 이동 평균)에서 자른다(`plan_windows`, 정책 이름 `vad-quiet-30s-v1`). 모델은 35초 넘는 입력을 안에서 다시 나누므로 앱이 먼저 자른다. 창 목록은 처음 준비할 때 체크포인트(`payload['chunks']`)에 저장하고 일시중지·재개는 창 단위다(재개 위치는 0이거나 창 끝이어야 하고, 아니면 409).
  - 원문 보존: 정렬 낱말을 원문 위치에 맞춰 이어 붙여 '낱말을 이은 글 = 자막 줄 글'을 지킨다(`word_cues`). 정렬 못 한 낱말·길이 0 낱말의 글자는 이웃 낱말에 붙인다. 낱말을 원문에서 찾지 못하거나 정렬이 오류를 내면 그 창을 단어 시각 없이 한 줄로 낸다(글을 버리지 않고 경고 로그만 남김). 자막 줄은 쉼 0.6초 초과, 6초, 52자, 문장 끝 부호에서 나눈다.
  - 출력이 max_length(512 토큰)에 닿아 끝나지 않았거나 한 창에서 시퀀스가 둘 이상 나오면 잘린 자막을 저장하지 않고 409로 멈춘다.
  - 체크포인트 identity: 공통 항목(원본·모델 저장소·옵션·분할 정책)에 Cohere 파일 목록, transformers 버전, torch 기본 버전(`+cu128`·`+cpu` 표시 제외), 창 정책을 더한다. 장치와 별도 프로세스 여부는 넣지 않는다(5.5, 같은 창에서 같은 글).
  - 메모리 (0단계 실측, i7-1360P·RAM 15.7GB·16스레드, CPU float32): 로드 뒤 작업 집합 약 8.5GB, 최대 커밋 메모리 14.2GB(BF16 가중치를 float32로 바꾸는 순간). 계획의 기준(12GB 미만)을 넘었고 사용자가 그대로 진행하기로 했다. 이 메모리는 자식 프로세스가 쓰며, 자막 단계 뒤 자식을 닫아 돌려준다(위 '별도 프로세스'). int8 동적 양자화는 이 PC에서 MemoryError로 실패해 쓰지 않는다. 서버·VM은 RAM 16GB 이상을 권장한다(README_DEPLOYMENT).
  - 속도 (같은 0단계): 5분 강의 구간 인식 136.4초(RTF 0.455, 창 13개, 가장 긴 창 29.8초), 60초 구간 RTF 0.29~0.41. 로드 7~12초.
  - 한계: 한국어 낱말 시각 정확도는 제작사가 평가하지 않았다. 0단계에서 같은 5분을 turbo 단어 시각과 비교하면 시작 차이 중앙값 0.08초, 90% 0.30초, 1초 초과 0.23%(대응 낱말 429/450)였다. 사람이 고친 자막이 없어 CER(글자 오류율) 비교는 하지 않았다. 품질 우위는 사용자 시험 관측이며 앱 경로 측정이 아니다.
- **CPU 스레드:**
  - 기본값은 논리 프로세서 전체(`os.cpu_count()`)이고, `SUBTITLE_CPU_THREADS`를 지정하면 그 값을 쓴다.
  - `/api/config`의 `worker.cpu`는 논리 수, 설정값, 로드된 모델에 실제로 적용된 값을 따로 보여 준다.
  - 전체 스레드 사용은 코어 제한을 없애 달라는 사용자 요청을 반영한 것이다. 가장 빠른 값이라는 실험 결론은 아니다. 근거: [CTranslate2 병렬 처리](https://opennmt.net/CTranslate2/parallel.html)
- **등록 형식:** 영상 `.mp4`·`.mov`·`.mkv`·`.avi`·`.webm`·`.wmv`, 음성 `.mp3`·`.m4a`·`.wav`·`.flac`·`.ogg`, 자막 `.srt`·`.smi`·`.vtt`(음성 인식을 건너뜀, 5.6). 확장자로 고른 demuxer로만 열고, 실제 컨테이너 이름이 확장자 계열과 다르면 거부한다(`media_probe.py`, WMV는 `asf`, M4A는 `mov` 계열).
  - WMV(2026-11-10, 사용자 지시): 번들 PyAV 18.1의 FFmpeg에 ASF 형식과 WMV1·2·3·VC-1·WMA 디코더가 있어 추가 설치 없이 길이 확인·음성 인식·파형·구간 다시 인식이 같은 경로로 돈다.
  - 음성 파일(2026-11-11, 사용자 지시, 형식은 사용자 선택): 음성 확장자(`media_probe.AUDIO_SUFFIXES`)는 영상 스트림 없이 오디오만 있으면 받는다. 길이는 첫 오디오 스트림의 마지막 패킷 끝 시각으로 잰다(디코딩 없이 패킷 머리만 읽음, 10분 MP3 약 40ms). 패킷 시각이 없으면 컨테이너 길이, 그다음 오디오 스트림 길이를 쓴다.
    - 근거: Xing 헤더 없는 VBR MP3는 파일 머리 길이가 첫 프레임 비트레이트로 계산한 추정이다. 실제 강의 음성 60초가 54.45초로 등록되어, 그 뒤 자막이 길이 검사(`subtitle_results.validate_generated_segments`)에 걸려 처리 실패했다(2026-11-11 관측). 패킷 끝으로 잰 뒤 60.03초로 등록되어 완료했다. 영상 확장자는 지금처럼 컨테이너 길이를 쓴다. 음성 인식·파형·구간 다시 인식·편집·자막 다운로드·목차·요약은 영상과 같은 경로다. 검토 화면은 같은 `<video>`로 재생하고 빈 화면에 '음성 파일 · 화면 없음'을 표시한다.
  - 음성 파일 구분은 등록 이름의 확장자로 한다. `store.public_job`이 `audio_only`를 응답에 싣고(DB 칸 없음), 자막 입힌 MP4는 화면 버튼을 끄고 서버(`store.create_render`)가 409로 막는다. 일괄 MP4 ZIP 계획에서는 이유와 함께 제외해, 렌더 실패로 ZIP 전체가 깨지지 않게 한다.
  - 소리만 든 `.mp4`·`.mov` 등 영상 확장자는 지금처럼 "영상 스트림이 없는 파일입니다."로 거절하고 음성 확장자로 올리도록 안내한다. 같은 확장자로 영상·음성을 함께 받으면 확장자 기준 구분이 깨지기 때문이다. 원시 `.aac`(ADTS)는 받지 않는다.
  - 음성 파일 한계(2026-11-11 실제 Chrome 156 관측): ALAC(Apple 무손실) M4A는 Chrome이 재생하지 못해 재생 불가 안내가 뜬다. 자막 생성·편집·다운로드는 된다. Xing 헤더 없는 VBR MP3는 Chrome도 길이를 짧게 추정해, 재생해 실제 길이를 알기 전에는 추정 길이 뒤 자막으로 바로 이동하지 못한다(57초 이동이 54.45초에 멈춤). 재생용 변환은 하지 않는다. 이 변경 전에 등록된 음성 작업의 길이는 다시 재지 않는다.
  - 확장자 목록의 출처는 `media_probe.MIME_BY_SUFFIX` 하나다(2026-11-12). 등록(`upload_routes.EXTENSIONS`), 재생 MIME(`video_routes.VIDEO_MIME_TYPES`), 초기화 소유 확인(`reset_jobs.VIDEO_SUFFIXES`)이 거기서 온다. 따로 적는 곳은 `media_probe`의 demuxer·컨테이너 표와 파일 선택 창(`index.html` `accept`)뿐이며, `test_media_probe`의 `test_supported_extension_lists_agree`가 이들이 같은지 검사한다.
  - 한계: Chrome은 WMV(그리고 대부분의 AVI)를 재생하지 못해 검토 화면 영상 칸에 재생 불가 안내가 뜬다. 자막 생성·편집·파형·다운로드는 된다. 브라우저 재생용 변환은 하지 않는다. 자막 입힌 MP4 만들기는 FFmpeg가 WMV를 읽으므로 같은 경로를 쓰지만, 이 PC에 FFmpeg가 없어 WMV로는 확인하지 않았다.
- **오디오 트랙 검사:**
  - 등록할 때 오디오 트랙이 없으면 거부하고, 여러 파일을 함께 올렸으면 해당 파일만 제외한다.
  - 추론을 시작하거나 재시도할 때 모델을 로딩하기 전에 다시 검사한다.
  - 트랙이 있다고 해서 실제 음성이 있거나 디코딩이 정상이라는 보증은 아니다.
- **미측정:** 두 모델의 같은 영상 기준 품질(CER) 비교는 하지 않았다(사람이 고친 자막 없음). Cohere의 속도·메모리는 위 0단계 실측만 있다.

### 5.3 자막 분할과 과분할 복구 (구현)
- **분할 방식:** 자동, 가독성(실험), 시간. 문장 방식은 화면에서 뺀 뒤 2026-11-02 코드에서도 삭제했고, 옛 작업의 `sentence` 값은 읽을 때 `auto`로 본다.
- **원본 분리:** 자동·가독성은 불변 인식 원본(`recognition_originals`)과 표시·편집용 자막을 따로 둔다.
- **재구성 대상:** 반복되는 짧은 1~2어절 구간과 8초 또는 48자를 넘는 구간.
  - 원문 span과 실제 단어 시각, Kiwi를 써서 재구성한다.
  - 원문을 새로 생성하거나 시각을 비례 보간하지 않는다.
  - 안전한 후보가 없으면 원래 구간을 유지하고 `분할 검토 필요`로 표시한다.
- **홀로 남은 짧은 자막 붙이기(2026-11-05, 사용자 지시, 자동·가독성 공통, 정책 `readable-cues-v3`):** 재구성 뒤에도 공백을 뺀 10자 이하이거나 1초 미만인 자막을 앞뒤 자막에 붙인다(`_absorb_short_cues`).
  - 방향: 문장 끝을 넘지 않는 쪽을 먼저 고르고, 같으면 더 가까운 쪽이다. 문장 끝을 넘는 쪽밖에 없어도 휴지 0.35초 미만이면 붙인다.
  - 붙이지 않는 경우: 휴지 0.35초 이상, 강한 경계(화자 전환·대화 표시·단독 응답), 숫자 세기, 분석에 실패해 원본을 유지한 묶음, 합치면 8초·48자를 넘거나 읽기 속도가 나빠지는 경우. 그래서 앞뒤로 쉬는 `네.`·`TCP.` 같은 단독 발화는 남는다.
  - 원문 문자·시각 계약과 전체 재검증은 재구성과 같고, audit에는 이유 `isolated_short_cue`로 남는다.
  - 근거와 한계: 글자 기준 5·8·10자를 실제 인식 원본으로 비교해 정했다(8.2). 휴지 기준은 0.35~1.2초 사이에서 결과가 거의 같아 기존 `STRONG_PAUSE`를 썼다. 한 자막에 두 문장이 들어가는 경우가 조금 늘고, 사람이 영상과 함께 본 시청 평가는 하지 않았다.
  - 기존 영상의 자막은 바뀌지 않는다(자막 수정 → 자막 자동 정리로 적용). 정책 이름이 바뀌어 이 변경 전에 멈춘 작업을 이어 하면 체크포인트 불일치로 처음부터 다시 시작할지 확인을 받는다.
- **audit:** v2 JSON audit에 원본 해시, 정책, 변환 span, 거부 이유를 저장한다. audit 저장이 실패하면 변환을 채택하지 않는다.
- **시간 분할:** 길이 0인 단어(시점만 있는 단어)나 1ms 이내 겹침 단어로 새 구간을 열지 않는다. 길이 0 자막이 생겨 영상 전체 생성이 실패하던 결함을 2026-10-31에 고쳤다.
- **기존 결과 복구:** 자막 수정 → 자막 자동 정리 → 확인하고 초안에 적용 → 변경 저장. 결과는 새 revision으로 저장되며 실행 취소를 지원한다.
- **상세:** [SEGMENTATION_REPAIR](SEGMENTATION_REPAIR_20261026.md)

### 5.4 구간 다시 인식 (구현)
- **대상:** 저장된 30초 이하의 자막 구간.
- **처리:** 앞뒤 15초를 포함한 최대 60초를 16kHz로 읽어, 그 영상에 저장된 모델로 다시 인식한다. Cohere Transcribe는 같은 창 나누기(30초 이하)로 나눠 인식한 낱말을 합친다(`CohereASR.transcribe`가 faster-whisper의 `transcribe`와 같은 모양을 돌려줘 `clip_retry.py`는 그대로다).
- **반영:** 결과는 후보로만 보여 준다. 사용자가 확인해야 초안에 반영되고, 저장은 기존 변경 저장과 revision 충돌 검사를 거친다.
- **제한:** 한 번에 하나만 실행한다. 완료 항목은 30분 뒤 정리하고 최대 10개만 둔다. 서버를 재시작하면 대기·결과가 사라진다.
- **오류 기록:** `.state/clip-retry-errors.jsonl`에 단계·예외 종류·코드만 남긴다. 자막과 모델 응답 본문은 기록하지 않으며, 4MiB에서 회전하고 이전 3개를 보존한다.
- **의심 문자 표시:** `�`, 히브리·아랍·키릴 문자가 연이어 나오면 검토 단서로 표시한다. 오류로 단정하거나 삭제하지는 않는다.

### 5.5 연산 장치 선택: GPU 자동 사용과 CPU 폴백 (구현, 2026-11-13. Linux RTX 4080 첫 관측 2026-11-17)
사용자 확정(2026-11-13): NVIDIA GPU를 쓸 수 있으면 모든 AI 모델을 GPU로 돌리고, 없거나 실패하면 자동으로 CPU로 돌린다. 대상 GPU는 RTX 50 계열이다.

- **탐지 (`backend/app/compute_device.py`):** 서버 프로세스가 뜰 때 `run_windows.serve`가 `detect()`를 한 번 부른다. 엔진마다 필요한 것이 달라 따로 정한다.
  - 공통: `nvidia-smi`가 GPU를 보여야 한다. 없으면 전부 CPU다. `SUBTITLE_DEVICE=cpu`면 찾아보지 않고 전부 CPU다(기본 `auto`).
  - 음성 인식 OpenAI Whisper(`whisper` 엔진): 설치된 torch가 CUDA 빌드이고, 그 안의 cuBLAS 12 라이브러리를 열 수 있어야 한다.
  - 음성 인식 Cohere Transcribe(`cohere` 엔진, 2026-12-09): 임베딩과 같이 설치된 torch가 CUDA 빌드여야 한다(torch로 돌므로 cuBLAS 미리 열기와 무관하다).
  - 임베딩: 설치된 torch가 CUDA 빌드여야 한다. `torch.cuda.is_available()`은 모델을 올릴 때 확인한다.
  - 목차·요약: `tools/llama-cuda`(또는 `SUBTITLE_ANALYSIS_GPU_RUNTIME`)의 llama-server가 `--list-devices`로 장치를 보여야 한다.
  - `detect()`를 부르지 않은 실행(단위 테스트, 측정 스크립트)은 전부 CPU다. 그래서 테스트 결과가 실행 PC의 GPU 유무에 좌우되지 않는다.
  - 결과와 CPU로 도는 이유는 `/api/config`의 `worker.device`와 `server.log`에 남는다. 화면에는 표시하지 않는다.
- **엔진별 실행과 폴백:** GPU가 없는 PC의 명령·인자는 이전과 같다(`device='cpu'`·`int8`, `-ngl 0`).
  - 음성 인식(`worker.py`): Whisper는 `device='cuda'`, `compute_type='float16'`, Cohere는 bfloat16으로 올리고 무음 1초를 시험 인식한다. 올리기나 시험 인식이 실패하면 그 엔진만 끄고 CPU(Whisper int8, Cohere float32)로 올린다. 인식 도중 오류가 나면 모델을 버리고 CPU로 다시 올려, 저장된 체크포인트의 마지막 창부터 이어 한다. 구간 다시 인식도 CPU로 한 번 다시 한다.
  - 임베딩(`analysis_embedding.py`): CPU에 올린 뒤 GPU로 옮긴다(float32 유지). 옮기기에 실패하면 CPU에 둔다. 계산 도중 오류가 나면 CPU로 다시 올려 처음부터 다시 계산한다.
  - 목차·요약(`analysis_model.py`): GPU 실행기를 `-ngl auto`로 띄운다. 뜨지 못하면 CPU 실행기(`-ngl 0`)로 띄운다. 생성 도중 GPU 서버가 스스로 종료되면 CPU 서버로 한 번 다시 요청한다. 문맥 크기(`-c 8192`)는 항상 명시한다.
  - 한 번 실패한 엔진은 서버를 다시 시작할 때까지 CPU로 고정한다. 같은 오류를 영상마다 되풀이하지 않기 위해서다.
  - 폴백 직전에 항상 정지·취소를 먼저 확인한다. 취소는 이벤트를 세운 뒤 서버를 닫으므로, 사용자가 멈춘 것을 GPU 실패로 잘못 알아 GPU를 끄는 일이 없다.
  - 모델을 바꿀 때 VRAM을 바로 돌려준다: 음성 인식 Whisper `unload_model()`·Cohere `CohereASR.unload()`(자식 프로세스 닫기, 5.2), 임베딩 `torch.cuda.empty_cache()`, llama-server는 프로세스 종료.
- **판단 근거:**
  - `torch.cuda.is_available()` 하나로 정하지 않는다. 음성 인식은 CTranslate2, 목차·요약은 llama.cpp라 torch의 결과가 그 엔진을 보장하지 않는다. 설치된 CPU 빌드 torch에서는 이 함수가 항상 False이기도 하다.
  - 설치된 `ctranslate2.dll`(4.8.3)이 참조하는 GPU 라이브러리는 `cublas64_12.dll`과 드라이버(`nvcuda.dll`)뿐이다(DLL 안의 문자열로 확인, cuDNN 참조 없음). cuBLAS 12는 CUDA torch 휠(`torch/lib`)에 들어 있어 따로 받지 않는다. CTranslate2는 이 파일을 이름만으로 열므로, 서버 시작 때 전체 경로로 미리 열어 둔다(`preload_cublas`).
  - 장치는 결과 지문·신원에 넣지 않는다. 목차 신원(`identity`), 요약·임베딩 지문, 체크포인트 지문 모두 그대로다. 넣으면 기존 결과가 전부 '갱신 필요'가 되고, 폴백이 날 때마다 결과가 낡은 것으로 뒤집힌다. 체크포인트 지문에 장치가 없어야 GPU 실패 뒤 CPU로 이어 할 수 있다. 실제 장치는 결과의 `execution`·`metrics`의 `device`(목차·요약)와 로그에 남긴다.
  - torch는 `2.8.0+cu128`이다. RTX 50 계열은 CUDA 12.8 이상 빌드가 필요하다(PyTorch 2.8.0 릴리스 노트). `requirements-windows.txt`의 `torch==2.8.0` 고정은 그대로 두며 `+cu128`은 이 고정을 만족한다. torchaudio도 같은 빌드(`2.8.0+cu128`)로 함께 바꾼다(2026-12-09). torch만 바꾸면 CPU 빌드 torchaudio가 맞지 않아 낱말 정렬이 실패한다. `prepare_gpu.py`는 둘 중 하나라도 CUDA 빌드가 아니면 다시 설치한다.
  - llama.cpp는 같은 b11789 릴리스의 CUDA 13.4 빌드다(RTX 50 계열 지원이 분명함). CPU 실행기(`tools/llama`)는 그대로 두고 `tools/llama-cuda`에 따로 둔다. NVIDIA 드라이버 580 이상이 필요하다(CUDA 13.x 앱의 최소 드라이버, NVIDIA CUDA 호환 문서).
- **대안:**
  - 별도 프로세스에서 GPU를 먼저 시험하는 방식: cuDNN이 없을 때 프로세스가 통째로 죽는 것을 막으려던 안이다. 이 빌드는 cuDNN을 쓰지 않아 넣지 않았다. GPU PC에서 프로세스가 죽는 일이 관측되면 넣는다.
  - `nvidia-cublas-cu12`·`nvidia-cudnn-cu12` 패키지 추가: 새 패키지가 늘고 torch와 같은 라이브러리를 두 벌 갖게 된다.
  - torch 전체를 먼저 import 해 DLL을 올리는 방식: 음성 인식만 하는 작업에도 수 GB의 torch를 올린다.
  - llama.cpp CUDA 12.4 빌드: 구형 카드·구형 드라이버에 유리하나 RTX 50 계열 지원이 불확실하다. `analysis_model_spec.CUDA_RUNTIME_FILES`만 바꾸면 교체된다.
  - 여유 VRAM을 미리 재서 장치를 고르는 방식: 기준값을 정할 측정이 없다. 부족하면 오류로 드러나 CPU로 넘어가고, llama-server는 `-ngl auto`로 들어가는 만큼만 올린다.
- **검증:** `tests/test_compute_device.py`(탐지 분기, 세 엔진의 GPU 인자·실패 뒤 CPU·취소 우선·체크포인트에서 이어 하기), `tests/test_prepare_gpu.py`(설치 단계). GPU PC에서는 `tests/run_gpu_check.py`가 세 엔진을 앱과 같은 코드로 GPU·CPU에서 한 번씩 돌려 실제 장치, 시간, 여유 VRAM, 결과 차이를 `.state/gpu-check.json`에 남긴다. 결과는 8.2에 있다.
- **한계:**
  - 실제 NVIDIA GPU 실행은 Linux RTX 4080(vast.ai, 드라이버 610) 한 번뿐이다(8.2). 세 엔진이 GPU로 잡히고 STT·목차 경계·제목 단계가 GPU에서 돌았다. Windows, RTX 50 계열, `방울자막 실행.bat` 전체 흐름, 실패 시 CPU 전환의 실제 동작, CPU 대비 결과 차이는 미확인이다(8.4). 개발 PC에는 NVIDIA GPU가 없다.
  - GPU와 CPU는 계산 정밀도(float16·int8)와 반올림이 달라 자막·경계·문장이 조금 다를 수 있다. 같은 지문으로 보므로 장치가 달라도 '갱신 필요'가 되지 않는다. 폴백이 난 영상은 창마다 장치가 섞인다.
  - 작업을 등록할 때 적는 모델 메타데이터의 `device`·`compute_type`은 그 시점에 쓰려던 장치다. 인식 도중 CPU로 넘어가면 실제와 다르다.
  - 프로세스가 통째로 죽는 오류는 막지 못한다. 그런 PC에서는 `SUBTITLE_DEVICE=cpu`로 끈다.
  - VRAM이 부족할 때 Windows 드라이버가 오류 대신 공유 메모리로 넘기면 조용히 느려질 수 있다.
  - GPU는 첫 번째 것(0번)만 쓴다. `nvidia-smi`가 없는 NVIDIA PC, AMD·Intel GPU는 CPU로 돈다.
  - Linux는 같은 코드가 돌지만 llama.cpp CUDA 실행기를 직접 빌드해야 하고 검증하지 않았다(3.1 Rocky Linux).

### 5.6 자막 파일 등록 (구현, 2026-12-01, 사용자 지시)
이미 자막이 있는 강의는 자막 파일만 올려 음성 인식 없이 목차 구성부터 처리한다.
- **사용자 확정(2026-12-01):** 자막 파일 단독 업로드(영상과 짝짓지 않음). 형식은 SRT·SMI·VTT. 같은 폴더에 확장자만 다른 영상·음성이 있으면 자막 파일은 등록하지 않는다. 작업 길이는 마지막 자막 끝 + 10초다.
- **판정:** 등록 이름의 확장자로 가른다(`subtitle_import.is_subtitle_source`, 음성 파일의 `audio_only`와 같은 방식, DB 칸 없음). 묶음·영상 응답에 `subtitle_source`를 싣는다. 확장자 목록은 `subtitle_import.SUBTITLE_SUFFIXES`이고 등록(`upload_routes.EXTENSIONS`)·초기화 소유 확인(`reset_jobs.VIDEO_SUFFIXES`)·파일 선택 창이 미디어 목록과 합쳐 쓴다. 재생 MIME(`media_probe.MIME_BY_SUFFIX`)에는 넣지 않는다(`test_supported_extension_lists_agree`).
- **읽기(`subtitle_import.parse_subtitle`, 표준 라이브러리만):**
  - 인코딩: BOM(UTF-8·UTF-16) → UTF-8 → CP949 순. 10MB 넘는 파일은 거부한다. 읽지 못하는 파일(BOM 뒤가 깨진 파일 포함)은 그 파일만 사유와 함께 거절하고 같이 올린 파일은 받는다(`test_subtitle_upload`).
  - 서버 시작 때의 고아 업로드 정리는 DB의 모든 영상 ID(`Store.job_ids`)를 남긴다. 파형 목록(`waveform_jobs`)은 자막 파일 작업을 빼므로 쓰지 않는다(`test_subtitle_upload`).
  - SRT·VTT: 빈 줄로 나눈 블록의 `-->` 줄 시각(`,`·`.` 모두, `MM:SS.mmm`·cue 설정 허용)과 그 아래 줄. 번호 줄·cue 이름·`WEBVTT` 머리·`NOTE`·`STYLE`·`REGION` 블록은 건너뛴다.
  - SMI: `<SYNC Start=ms>`마다 문구, 끝은 다음 SYNC 시작. `&nbsp;`만 있는 SYNC는 끝 표시다. 여러 언어 `Class`가 있으면 처음 나온 Class만 쓴다. 끝이 없는 마지막 자막은 3초(`SMI_LAST_CUE_SECONDS`, 경험적 값)다.
  - 정리: 태그 제거·HTML 문자 풀기·여러 줄은 공백으로 잇기, 빈 자막·길이 0 이하·완전히 같은 자막 빼기, 시작순 정렬, 겹치면 앞 자막 끝을 뒤 자막 시작으로 자르고 그래서 길이가 0이 되면(같은 시각 시작) 앞 문구를 뒤 자막 앞에 붙인다. 결과는 저장 검사(`validate_generated_segments`)를 늘 통과한다. 1만 자 넘는 자막이나 자막이 하나도 없으면 그 파일만 거부한다.
  - 길이: 마지막 자막 끝 + 10초(`SUBTITLE_TAIL_SECONDS`). 시간 편집의 상한이 작업 길이라, 마지막 자막 뒤 추가·끝 늘리기를 이 범위 안에서 할 수 있게 둔 여유다.
- **등록(`POST /api/uploads`):** 자막 파일은 `probe` 대신 `parse_subtitle`로 검사하고 길이를 받는다. 이번 요청의 파일과 이 묶음에 이미 등록된 영상 중 같은 폴더·같은 이름(확장자 제외, 대소문자 무시)의 영상·음성이 있으면 '같은 폴더에 같은 이름의 영상·음성 파일이 있어 자막 파일은 등록하지 않았습니다.'로 제외한다. 같은 강의를 두 번 처리하고 다운로드 이름이 겹치는 것을 막는다.
- **처리:** `Worker.batch`가 자막 작업이면 `_process_job` 대신 `_import_subtitles`로 파일을 다시 읽어 `Store.complete`에 넘긴다. 인식 모델·체크포인트·오디오 검사를 쓰지 않고, `set_phase`도 부르지 않아 '자막 생성' 단계 시간이 생기지 않는다. `Store.complete`는 자막 작업이면 다시 나누지 않고 그대로 저장한다(`segmentation_timing='imported'`, 분할 판단 기록 없음). 그 뒤 생성 범위에 맞는 목차·요약·문제 요청 등록, 일시중지·재시작·생성 범위 변경·초기화·영구 삭제는 영상과 같은 경로다. 인식 원본(`recognition_originals`)에는 올린 자막이 `words: []`로 들어가고, 목차 분석은 어절을 자막 시간에 고르게 나눠 쓴다(`analysis_anchor.words_from_cues`).
- **시작·재시작·재시도:** 묶음의 영상이 모두 자막이면 인식 모델 파일이 없어도 시작한다. 재시작은 자막 작업의 모델·체크포인트를 검사하지 않고, 실패한 자막 작업의 재시도는 모델 없이 다시 읽는다.
- **막는 것:** 원본 재생(`/source`)·파형(`/waveform`)·구간 다시 인식은 409, 자막 입힌 MP4는 409(일괄 MP4는 '자막 파일은 영상이 없어…'로 제외), 파형 미리 만들기 대상에서 뺀다.
- **화면:** 6장 '자막 파일 작업'.
- **한계:** 영상과 짝지어 재생·파형을 함께 쓰지 못한다. 단어 시각이 없어 '자막 자동 정리'는 짧은 자막 합치기만 하고 8초·48자 넘는 자막은 나누지 못한다(쪼갤 수 없는 원본으로 다룸, `subtitle_reflow`). 그런 줄은 직접 나눈다. ASS·SSA 등 다른 형식은 받지 않는다. 스타일·위치·화자 표시는 버린다. 자막 작업에도 시작할 때 고른 모델 이름이 기록되지만 쓰이지 않는다.

## 6. 검토 화면 (구현)

- **자막 파일 작업(2026-12-01, 5.6):** 고른 영상이 `subtitle_source`면 플레이어·파형 칸(`#review-player`)을 숨기고 `영상 펼치기`를 끈다(원본을 요청하지 않음). 자막 행의 시각 버튼은 꺼진 채 시각만 보이고, 목차를 누르면 자막 목록만 그 자리로 옮긴다. 편집 창의 '현재 영상 시각 사용'과 구간 메뉴의 '구간 다시 인식'이 없다. 원본 비교·원본 보기는 '업로드한 자막 원본'이다. MP4 버튼은 꺼지고 '자막 파일은 영상이 없어 자막 입힌 MP4를 만들 수 없습니다.'를 보인다. 처리 현황은 음성 추출·자막 생성 줄을 숨기고 목차 구성부터 보이며, 완료 전 상태(대기·처리 중·실패·일시중지)도 목차 구성 줄에 표시한다. 묶음의 영상이 모두 자막이면 모델·자막 분할 방식이 꺼지고, 생성 범위는 목차 구성부터 고른다. 업로드 메뉴는 '영상·자막/폴더 선택'이다.

- **영상 플레이어:**
  - 영상을 고르면(업로드 직후 포함) 펼친 상태로 시작한다. 자동 재생은 하지 않는다. 자막 시간 버튼을 누르면 그 시점으로 이동해 재생하고, 접혀 있었으면 펼친다.
  - 접으면 재생을 멈춘다. 다른 영상을 고르면 다시 펼친 상태로 돌아간다.
  - 영상 칸 크기(2026-11-11, 사용자 지시: 칸을 영상에 딱 맞게, 영상 크기는 줄이지 않음):
    - 동작: `video-review.js`가 `loadedmetadata`·`resize`·`emptied`에서 `videoWidth / videoHeight`를 `#player-content`의 `--video-ratio`로 넣는다. 화면이 없거나(음성 파일) 영상을 내리면 지워서 기본 16:9가 된다. CSS(`workspace-shell.css`)는 칸 폭을 min(예전 칸 폭 `clamp(300px,36%,520px)`, 높이 `clamp(150px,24vh,220px)` × 비율)로, 높이를 `aspect-ratio`로 정한다.
    - 근거: 예전에는 고정 칸에 영상을 `contain`으로 넣어서, 16:9 영상이 1920px 화면에서 칸 520×220에 영상 391×220으로 좌우 64px씩 검은 여백이 생겼다. 새 폭은 예전에 영상이 실제로 보이던 폭과 같아서 영상 크기는 그대로이고, 남는 폭은 파형 칸이 쓴다.
    - 대안: 칸을 16:9로 고정하고 `cover`로 채우는 방법은 4:3 영상의 위아래 25%를 잘라서 쓰지 않았다. 비율을 영상마다 재므로 세로 영상(9:16)·회전 메타데이터가 있는 휴대폰 영상·비정사각 화소 영상도 칸이 맞는다(브라우저가 회전·화소 비율을 반영한 `videoWidth`를 준다).
    - `cover`는 칸과 영상의 반올림 차이(1px 안팎)에 검은 줄 대신 가장자리를 살짝 자르려고 쓴다. 전체 화면은 브라우저가 원본 비율로 그린다.
    - 한계: 아주 좁은 세로 영상(9:16)은 칸 폭이 약 124px라 브라우저 기본 재생 버튼 일부가 접힌다. `dvh`가 없는 브라우저(Chrome 107 이하)는 `vh`로 높이를 잰다(`@supports`로 나눔. 사용자 정의 속성은 뒤 선언이 늘 이겨서 겹쳐 쓰는 대체가 안 된다).
- **플레이어 자막:**
  - 영상을 고르면 CC와 `현재 자막 따라가기`가 켜진 상태로 시작한다. 같은 영상 안에서 사용자가 끈 상태는 유지한다.
  - 일반 화면에서는 영상 하단에 별도 레이어로 자막을 표시한다. 전체화면과 PiP에서는 브라우저 기본 CC를 쓴다.
- **자막 행:**
  - 번호·시간 버튼·본문의 3열 grid이고, 시간 열 너비는 112px로 고정한다.
  - 시간 버튼은 시작 시각을 가장 가까운 초로 반올림해 표시하지만, 클릭하면 원래 밀리초 시각으로 이동한다.
  - 줄 앞 공백은 화면에서만 숨기고, 원문·편집·출력에는 그대로 둔다.
- **목차/요약 패널(2026-11-02, 사용자 지시로 전체 요약·목차 버튼을 하나로 합침):**
  - 검토 머리의 `목차/요약` 버튼(`#overview-toggle`)으로 자막 오른쪽 곁 패널의 `#overview`를 연다. 처음에는 숨겨져 있고, 결과 표·결과 JSON 보기와 번갈아 하나만 보인다.
  - 위 칸은 전체 요약(`#whole-summary`, `whole-summary.js`), 아래 칸은 목차(`#chapter-navigation`, `analysis.js`)다. 목차마다 시각·제목 이동 버튼 아래에 목차별 요약(목차 결과의 `summary`, 서버가 이미 내려 주는 값)을 글로 붙인다. 요약이 빈 목차는 글이 없다. 보기 모드에서는 소제목(`subtitle`)과 태그가 보이지 않는다.
  - 각 칸의 생성·갱신·취소 버튼과 상태 문구는 그 칸 안에 있고, 준비가 끝나면 숨는다.
  - 닫는 방법은 닫기 버튼, 버튼 다시 누르기, Escape다. 닫으면 편집 중이던 자막 입력칸, 없으면 버튼으로 초점이 돌아간다. 패널을 열고 닫아도 자막 스크롤 위치는 바뀌지 않는다. 다른 영상을 고르면 닫히고, 같은 영상의 저장(revision 변경)으로는 닫히지 않는다.
  - **수정 모드(2026-11-03, 사용자 지시):** 따로 버튼을 두지 않는다. 기존 `수정` 버튼을 누르면 패널이 함께 열려 `목차/요약` 버튼이 눌린 상태(`aria-expanded=true`)가 되고, 목차마다 제목(80자)·소제목(한 줄에 하나)·구간 요약 입력칸, 위 칸에 전체 요약·태그(쉼표 구분) 입력칸이 생긴다(`analysis.js beginEdit`, `whole-summary.js`). 초안은 `state.overviewDraft`이며 `변경 저장`의 대상에 들어간다(`dirty()`).
  - 1100px 이하(2026-11-04): 곁 패널이 자막 자리를 모두 쓰는 폭이라, `수정`을 눌러도 패널을 열지 않고 열려 있던 곁 패널(목차/요약·표·JSON)도 닫는다. 자막 입력칸이 먼저 보이고, 목차·요약 입력칸은 `목차/요약` 버튼으로 연다(초안은 같이 만들어진다). 근거: 이 처리 전에는 1100px 이하에서 `수정`을 누르면 자막 칸이 숨어(8.3) 고칠 자막이 보이지 않았다. 대안(좁은 폭에서 자막과 패널을 위아래로 나누기)은 펼친 영상 아래 높이가 70~130px뿐이라 쓰지 않았다. 한계: 수정 중에 창을 1100px 이하로 줄이면 열려 있던 패널이 그대로 자막을 가린다(닫으면 돌아옴).
  - 목차가 준비되지 않았거나 갱신 필요면 입력칸 없이 상태만 보인다. 전체 요약이 준비되지 않았으면 요약 입력칸만 없다. 구간 나누기·합치기·시간 수정을 하면 목차가 낡으므로 입력칸을 숨기고 목차·요약 초안은 보내지 않는다.
  - `변경 저장`은 ① 자막이 바뀌었으면 `PUT …/subtitles` ② 목차·요약이 바뀌었으면 `PUT …/overview` 순서로 보낸다. ②가 실패하면 ①은 저장된 채로 수정 모드와 목차·요약 초안을 남기고 오류를 알린다. `취소`는 두 초안을 모두 버린다.
  - 문구만 고친 자막 초안이 있어도 목차·요약 칸에 '미저장 수정은 반영되지 않습니다' 안내나 '저장본 기준' 배지를 띄우지 않는다(저장해도 결과가 낡지 않기 때문).
- **찾아 바꾸기(2026-11-11, 사용자 지시, `find-replace.js`):** 강의에 자주 나오는 낱말을 인식이 계속 틀리게 적을 때(예: '댐'→'땜') 영상 한 개의 자막을 VS Code처럼 한 번에 고친다.
  - 열기: 수정 모드에서만 아래 막대에 `찾아 바꾸기` 버튼이 보이고, Ctrl+F·Ctrl+H로도 연다. 수정 모드가 아니면 브라우저 기본 찾기를 가로채지 않는다. 한글 자판에서도 같도록 `event.code`로 본다.
  - 막대: 자막 목록 위에 고정(sticky)된다. 구성은 찾을 말·바꿀 말·`N/M` 개수·이전·다음·`바꾸기`·`모두 바꾸기`·`실행 취소`·닫기다. 찾은 말이 있는 행은 왼쪽 주황 선이고, 지금 위치의 행은 선택 면과 파란 선이며 화면 가운데로 옮긴다. 찾을 말 칸의 Enter는 다음, Shift+Enter는 이전, 바꿀 말 칸의 Enter는 바꾸기, Esc는 닫기다. 한글 조합 중의 Enter는 무시한다.
  - 찾기: 지금 초안(`state.draft`, 없으면 저장본)을 글자 그대로 찾는다. 정규식으로 해석하지 않고, 겹치지 않게 왼쪽부터 찾는다(`replaceAll`과 같은 규칙).
  - `바꾸기`: 지금 위치 한 곳을 입력칸의 글자 입력 명령(`execCommand('insertText')`)으로 바꾼다. 맞춤법 제안 적용과 같은 방식이라 입력칸의 Ctrl+Z가 살아 있다.
  - `모두 바꾸기`(사용자 확정: 바로 바꾸지 않고 목록 확인): 찾은 곳마다 체크박스(기본 체크)·시각·앞뒤 18자 문맥을 보인다. '땜질'처럼 바꾸면 안 되는 곳은 체크를 풀고 `선택한 N곳 바꾸기`를 누른다. 창을 연 뒤 대상 문구나 구간 구조가 바뀌었으면 적용하지 않고 다시 확인하게 한다.
  - 결과는 초안에만 들어간다. 저장은 기존 `변경 저장`(`PUT …/subtitles`의 `changes`)이 하고, 서버 API는 바꾸지 않았다. 바꾼 뒤 빈 자막이 되거나 1만 자를 넘는 자막은 서버가 거부하므로 바꾸지 않고 개수를 알린다.
  - `실행 취소`: 마지막 '모두 바꾸기'만 되돌린다. 그 사이 병합·분할 등으로 구간 목록이 바뀌었으면 꺼진다. 수정 모드를 끝내면 막대를 닫고 기록을 버린다.
  - 저장 뒤 사전 학습 후보는 기존 규칙 그대로다. 예를 들어 2글자 이상인 '용수땜→용수댐'은 후보가 되고, 한 글자 '땜→댐'은 되지 않는다.
  - 한계: 정규식·대소문자·낱말 단위 옵션이 없다. 바꾸는 범위는 지금 열린 영상 한 개다. 인식 단계는 고치지 않아서 다음 영상도 같은 오류가 나온다(인식 단계 보정은 별도 검증이 필요한 후속 과제).
- **목차 제목 배치:**
  - 목차의 `owned_segment_ids` 첫 ID에 해당하는 자막 앞에 제목을 넣는다.
  - 저장하지 않은 구간·시간 변경이 있으면 목차 이동을 잠근다.
- **원본 비교:**
  - 병합·분할한 저장본은 `source_ids`로 불변 원본에 연결해, 연결 묶음 단위로 비교한다.
  - 인덱스나 시간 근접도로 대응을 추정하지 않는다. 상세는 [SUBTITLE_COMPARISON_FIX](history/SUBTITLE_COMPARISON_FIX_20261029.md)에 있다.
- **처리 현황 진행 중 빛:**
  - 켜지는 조건(`progress-status.js`): 단계가 진행 중이고, 묶음이 실행 중이며, 마지막 서버 응답이 5초 이내일 때만 `data-pulsing=true`다. SSE는 1초 간격이다.
  - SSE가 조용할 때(2026-11-17, 사용자 보고): SSE 메시지가 2.5초(`SSE_QUIET_MS`) 넘게 오지 않으면 `app.js`가 1초마다 `GET /api/batches/{id}`(SSE와 같은 `progress_snapshot`)로 상태를 받아 같은 함수(`applyBatch`)로 반영한다. 연결을 바꾸면 스스로 멈추고, 요청을 겹쳐 보내지 않으며, 기다리는 사이 SSE가 오면 그 응답은 버린다. 로컬(bat 실행)에서는 SSE가 1초마다 와서 이 요청이 나가지 않는다.
    - 원인: GPU 서버를 cloudflared quick tunnel(trycloudflare)로 공개하자 '시작하면 음성 추출 빛이 처음에 멈췄다가 나중에 반짝인다'는 보고가 있었다. 서버 안에서는 SSE가 1초마다 왔다(최대 2.46초, 저장 단계). 터널을 거치면 첫 이벤트가 57초 뒤에 그동안 쌓인 57개와 함께 한꺼번에 오고, 그 뒤로는 1초마다 왔다. `Content-Type`에서 `charset` 빼기, `Cache-Control: no-transform`, 연결 첫머리 130KB 주석, cloudflared `--protocol http2`를 각각 시험해도 같아서, Cloudflare 앞단이 SSE 첫머리를 붙잡는 것으로 보고 서버 쪽 변경은 넣지 않았다.
    - 늦게 온 옛 SSE: 붙잡혔던 이벤트가 GET 뒤에 한꺼번에 오면 상태가 잠깐 뒤로 갔다가 마지막 이벤트로 돌아온다. 미리보기(`live-typing.js`)는 같은 실행에서 줄 수(`heard_count`)가 줄어든 응답을 버린다. 받으면 이미 적은 줄을 다시 적었다.
    - 대안: 화면을 SSE 대신 폴링만 쓰기(로컬에서도 요청이 늘어난다), named tunnel·다른 프록시(계정·설정이 필요하고 같은 버퍼링이 없다는 보장이 없다).
    - 검증: Playwright `a held SSE stream (tunnel) falls back to GET…` 양 테마(SSE가 아무것도 보내지 않아도 GET으로 첫 단계 빛이 켜짐, 옛 응답 뒤에도 줄이 두 번 적히지 않음). 실제 터널(Chrome, 2026-11-17, 26분 영상, Large, GPU): 시작 요청 뒤 3초째부터 음성 추출 빛이 켜져 자막 생성으로 넘어갈 때까지 0.5초 표본 모두 `data-pulsing=true`였고, 자막 생성도 완료까지 모두 켜져 있었다. 처음 2.5초는 아직 상태를 받기 전이라 '대기'로 보인다.
  - 동작 줄이기(`prefers-reduced-motion: reduce`)에서도 같은 빛(`stage-glow`)을 낸다(2026-11-02, 사용자 결정: Windows 설정과 상관없이 빛이 보여야 한다). 예전에는 애니메이션을 끄고 정지된 노드만 남겼다.
  - 근거: 다른 Windows PC에서 새로 설치한 뒤 4시간 영상의 음성 추출·자막 생성 단계가 깜빡이지 않았다는 보고가 있었다. 단계 이동은 정상이었으므로 상태 계산이 아니라 표시 조건 문제로 좁혔다. 코드상 Windows '애니메이션 효과'가 꺼진 PC에서는 Chrome이 동작 줄이기로 보고해 빛이 꺼진다. 빛은 box-shadow라 노드의 위치·크기는 바뀌지 않는다. 대안(동작 줄이기에서는 밝기만 오르내리기)은 원래 빛과 달라 보여 쓰지 않았다. 한계: 동작 줄이기를 켠 사용자에게도 번지는 빛이 보인다.
  - 측정(2026-11-02, 이 PC: CPU 16스레드·GPU 없음·turbo): 26분 강의를 이어 붙인 4시간 영상으로 격리 서버를 띄우고 Chrome에서 1초마다 표본을 기록했다. 5분(306표본, 모델 준비→음성 추출→자막 생성 2%) 동안 SSE 최대 간격은 2.05초였고, 진행 중 단계는 모든 표본에서 `data-pulsing=true`·애니메이션 실행 중이었다. 즉 이 PC에서 SSE 지연(5초 초과)으로 빛이 꺼지는 경우는 재현되지 않았다.
  - 한계: 보고한 PC의 실제 설정은 확인하지 못했다. 그 PC에서 고친 뒤에도 깜빡이지 않으면 Console에서 `matchMedia('(prefers-reduced-motion: reduce)').matches`, 단계의 `data-pulsing`, SSE 간격을 확인한다. SSE가 프록시에서 붙잡히는 경우는 위 GET 보완으로 다룬다(2026-11-17).
- **UI 모션과 동작 줄이기(2026-11-11, 사용자 결정):**
  - 현재 구현: CSS·JS에 `prefers-reduced-motion: reduce` 예외가 없다. 테마 전환 색(140ms)·해달 손잡이 이동, 생성 범위 손잡이·채움 이동과 hover 확대, 버튼 누름, 모델 말풍선, 단계 점 깜빡임, 파형 진행률 보간(`file-waveforms.js`, 650ms), 처리 중 방울이 WebP가 동작 줄이기 설정에서도 똑같이 움직인다. 방울이는 처음엔 정지 PNG로 대체했으나 사용자가 같은 날 움직이게 하라고 했다.
  - 근거: 클라우드 PC에서 테마가 '딱' 바뀌고 생성 범위 손잡이가 미끄러지지 않는다는 보고가 있었다. 처리 현황 빛은 그 PC에서도 깜빡였는데, 이 빛만 2026-11-02에 reduce 예외를 지웠기 때문이다. Playwright `reducedMotion: 'reduce'`로 재현하니 테마 전환 transition 0개, 손잡이 `cx`가 바로 끝 값이 되었다. Windows '애니메이션 효과' 끔은 Chrome에서 `prefers-reduced-motion: reduce`가 되므로 같은 원인으로 본다. 사용자가 처리 현황 빛처럼 어떤 환경에서도 같은 모션을 원해 예외 규칙 10곳(CSS 9블록·`file-waveforms.js` 1곳)을 지웠다.
  - 대안: 동작 줄이기에서는 위치 이동만 빼고 색 전환만 남기기(테마는 부드러워지나 슬라이더는 여전히 뛴다), 앱 안에 '모션 켜기' 설정 두기(설정이 늘어남). 사용자 요청이 '어떤 환경에서도'라 쓰지 않았다.
  - 한계: Windows에서 동작 줄이기를 켠 사용자도 이동·확대 모션을 본다. 전환은 모두 0.36초 이하이고, 반복하는 것은 단계 빛·점과 처리 중 방울이(2초 주기, 동작이 큼)다. GPU 없는 원격 데스크톱의 낮은 화면 갱신률은 CSS로 고칠 수 없어 끊겨 보일 수 있다.
- **처리 중 실시간 미리보기(2026-11-12, 사용자 요청):**
  - 화면: 처리 중 빈 화면을 2단(`.processing-live`)으로 나눈다. 왼쪽은 인식된 글이 한 글자씩 적히는 칸(`live-typing.js`), 오른쪽은 지금의 방울이 WebP와 문구다. 왼쪽 칸만 스크롤하고, 바닥에서 24px 안이면 새 글을 따라 내려가며, 위로 올려 읽는 중이면 따라가지 않는다. 640px 미만에서는 방울이(88px)를 위에, 미리보기를 아래에 쌓는다. 같은 영상이면 SSE로 화면을 다시 그려도 같은 칸을 다시 붙여 이미 적힌 글이 남는다. 완료되면 지금처럼 최종 자막 행으로 바뀐다.
  - 서버: `checkpoints.transcribe`가 segment 를 받을 때마다 단어가 있는 segment 의 글을 `phase(..., heard=)`로 `Worker.set_phase`에 넘긴다. 단어 없는 segment 는 창 경계에서 버려지고 다음 창이 다시 인식할 수 있어 미리보기에 넣지 않는다(같은 글이 두 번 나오지 않게). 재개하면 체크포인트 `raw`의 마지막 60줄을 먼저 넣는다. `model_loading`에 들어가면 비우고 `heard_epoch`를 새로 정한다.
  - 글자 단위인 척(사용자 지시): CTranslate2 4.8.3 `Whisper.generate`에는 토큰 콜백이 없고 faster-whisper 1.2.1은 디코딩 창(최대 30초 음성) 하나를 다 푼 뒤 그 창의 segment 를 한꺼번에 낸다. 토큰 단위로 받으려면 `beam_size=5`를 낮추고 디코딩 경로를 바꿔야 해서 인식 품질을 건드리지 않았다. 대신 브라우저가 받은 묶음을 글자로 쪼개 적는다. 속도 `typingRate(pending, interval, sinceArrival)`는 대기 글자를 다음 묶음 예상 도착(묶음 간격 이동평균 × 1.2, 첫 묶음은 칸을 연 뒤 첫 글까지 걸린 시간을 1~30초로 자른 값) 때까지 다 쓰는 값이라 보통은 다음 묶음이 먼저 와서 글이 멈추지 않는다. 묶음이 늦으면 남은 시간을 간격 × 0.5 아래로 줄이지 않아 대기 글자에 비례해 점점 느려지고, 초당 4자 아래로는 내려가지 않는다. 글자마다 ±30% 흔들고 띄어쓰기·문장부호 뒤에는 1.8배 쉰다. 대기 글자가 2,000자를 넘으면 넘친 만큼 바로 붙이고, 한 프레임에 0.25초 넘게 진행하지 않는다(가려졌던 탭). 그래서 GPU가 빠르면 묶음 간격이 짧아 빨리 적히고 CPU면 천천히 적힌다.
  - 한계: 미리보기 글은 최종 자막과 다를 수 있다(완료 때 `readable_regroup`이 큐를 합치고 나누며, 창 경계의 단어 없는 조각이 빠진다). 그래서 칸 위에 '인식 중 미리보기 · 완료되면 정리된 자막으로 바뀝니다'를 둔다. 타이핑 글은 `aria-hidden`이라 화면 낭독기가 글자마다 읽지 않으며, 칸 이름은 '실시간 인식 미리보기'다. 1초 사이에 60줄 넘게 인식되면 빠진 줄은 건너뛴다. 처음 여는 화면은 그때까지 온 꼬리를 바로 보이고 그 뒤 글만 타이핑한다.
  - 서버 확인과 첫 글 전 안내(2026-11-13): 칸은 `/api/config`의 `capabilities.live_preview`가 1인 서버에서만 연다. 예전 서버(미리보기 글을 보내지 않음)는 지금까지의 방울이 화면을 보이고, `code_version`이 없거나 `restart_required`면 '서버가 이전 버전으로 실행 중입니다…' 알림을 띄운다. 첫 글이 오기 전(모델 준비·음성 분석·첫 디코딩 창, 실제 25분 강의 CPU 실행에서 약 58초)에는 '음성을 인식하는 대로 여기에 한 글자씩 적힙니다'를 흐린 글씨로 보이고 첫 글이 적히면 숨긴다. 말소리가 없는 영상도 이 문구가 남아 고장 난 칸처럼 보이지 않는다.
  - 자동 스크롤은 사용자가 위로 올렸을 때만 멈춘다. 자동 스크롤의 scroll 이벤트는 다음 프레임에 오므로, 그사이 글이 늘면(느린 CPU에서 밀린 글을 한 번에 붙일 때, 칸을 다시 붙여 scrollTop 이 0이 될 때) 바닥에서 멀어 보여도 따라가기를 끄지 않는다(마지막 자동 스크롤 위치보다 위로 올라갔을 때만 끈다).
  - 그 밖에 검토한 환경 차이(문제 없음 확인): SSE 는 프록시 없이 루프백으로 받는다(실행기·Chrome 모두 시스템 프록시를 거치지 않음). 재개(`eof`)는 체크포인트 `raw` 꼬리를 먼저 싣는다. 단어 없는 segment 는 싣지 않지만 `word_timestamps`는 항상 켜져 있다. 숨긴 탭은 한 프레임 0.25초 상한으로 돌아와도 쏟아내지 않는다. 쓰는 브라우저 API(`replaceChildren`·`requestAnimationFrame`·`EventSource`)는 Chrome 94에도 있다.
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
      - 미리 만들기(2026-11-04, 사용자 지시 "다시 들어가면 바로 뜨게"): `run_windows.py`로 켠 서버는 스레드 `waveform-backfill`이 30초마다 저장본 없는 영상을 찾아, 최근에 끝난 영상부터 하나씩 같은 8kHz 추출로 만들어 저장한다(`Waveforms.start_backfill`, `Store.waveform_jobs`). 테스트 서버는 `create_app(waveform_backfill=False)` 기본값으로 끈다.
        - 판단 근거(실측, 실제 영상): 저장본이 없으면 디코딩에 20분 영상 4.8초·1시간 13.2초·4시간 44.5초가 걸리고, 저장본을 읽어 응답을 만들면 1~10ms다. 저장을 넣은 뒤에도 영상 41개 중 저장본은 3개뿐이었다. 저장이 화면에서 영상을 끝까지 기다린 경우에만 일어나서다. 기다리다 다른 영상으로 옮기면 추출이 취소되어 다음에 처음부터 다시 했다.
        - 음성 인식과의 관계: 자식은 낮은 우선순위(Windows `BELOW_NORMAL_PRIORITY_CLASS`, 그 밖 `nice -n 10`) 프로세스 하나다. 인식이 CPU를 다 쓰는 동안에는 느리게 돌 뿐이다. 이 영향을 인식 시간으로 측정하지는 않았다.
        - 화면 요청이 항상 앞선다: 요청이 오면 미리 만들기를 곧바로 멈추고(499, 영상이 같아도) 그 요청을 처리한다. 멈춘 영상은 다음 검사에서 처음부터 다시 만든다. 미리 만들기는 응답을 메모리 캐시에 넣지 않는다.
        - 다시 시도하지 않는 경우: 오디오 없음·파일 없음·길이 초과·디코딩 오류와 저장 실패는 이번 서버 실행에서 다시 하지 않는다. 작업 초기화·서버 종료는 기존처럼 자식을 끝내 파일을 놓게 한다.
        - 대안: 처리 완료 시점에만 만들기는 이미 처리한 영상을 해결하지 못한다. 음성 인식의 16kHz 오디오 재사용은 위처럼 모양이 달라 기각했다. 원본이 같은 영상끼리 저장본을 나눠 쓰는 방법은 작업 초기화와 얽혀 넣지 않았다(작업별로 약 64KB).
        - 한계: 저장본이 생기기 전에 열면 지금처럼 한 번 기다린다. 서버를 처음 켠 직후 30초 동안과, 앞선 영상들을 만드는 동안이 그렇다.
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
4. **PLAN:** 청크마다 Qwen에 압축 텍스트·권장 구간 수(T1은 기본 설정에서 10분 미만 영상에만 나와 2~3, T2/T3 청크 길이별 1~3)·**임베딩 경계 후보 시각(상위 8개)**을 주고 "각 구간 시작 발화의 첫 6~10단어"(anchor_text)를 JSON 스키마로 받는다. 후보를 프롬프트에 넣는 것은 reference 현 코드에 없던 부분이다. `anchor_text`(REFINE 의 `new_anchor_text`도)는 스키마 `maxLength` 100자다(2026-11-17, `ANCHOR_CHARS`): 상한이 없을 때 모델이 자막 원문을 끝없이 베껴 출력 한도 1,500토큰에 닿았고 목차 전체가 `OUTPUT_TRUNCATED`로 실패했다(8.2 2026-11-17 '목차 실패 원인'). 100자는 지시 최대 15단어(한국어 약 60~75자)에 여유를 둔 값이다.
5. **anchor → 시각:** anchor를 그 청크 안의 단어 목록에서만(REFINE의 새 anchor는 두 구간 안에서만, 2026-11-03) 6~10단어 창 퍼지 매칭(difflib, 유사도 .80 이상)으로 찾아 그 단어의 시작 시각을 경계로 쓴다. 인용이 10단어보다 길면 앞 10단어만 비교한다(2026-11-17: 통째로 비교하면 창보다 긴 인용은 유사도가 기준에 못 미쳐 놓쳤다). 첫 anchor는 청크 시작에 고정, 못 찾은 anchor는 이웃 사이 균등 분할, 모든 경계는 다음 단어 시작으로 snap, 30초보다 가까운 경계는 버린다.
6. **LABEL:** 구간마다 원문 전체를 주고 제목(20자)·소제목 3~10개·구간 요약(1~2문장, 100자 안팎, 최대 150자)을 JSON 스키마로 받는다.
   - **구간 요약 길이(2026-11-17, 사용자 보고 '목차별 요약이 너무 길고 생성되다 잘렸다'):** 지시가 '150자 이내'였지만 4B 모델은 자주 넘겼고(이 PC CPU 결과 구간 요약 104개 중 85개가 150자 초과, 중앙값 200자, 9개가 300자에서 잘림. GPU 실행도 4개 중 3개가 300자에서 잘림), 서버가 300자에서 글자로 잘라(`summary[:300]`) 낱말 중간에서 끊겼다. 지금은 지시를 '1~2문장, 100자 안팎(최대 150자)'으로 줄이고, 150자(`AnchorSettings.summary_chars`)를 넘으면 그 안에 드는 앞 문장까지만 남긴다(`summary_style.clip_sentences`). 첫 문장부터 150자를 넘으면 첫 문장은 남긴다(끊긴 글보다 긴 한 문장이 낫다). 파이프라인은 v11 이 되어 기존 목차는 '갱신 필요'로 보인다. 검증: 단위 테스트(문장 경계·소수점·첫 문장)만 했고, 새 지시로 실제 모델이 내는 길이는 아직 재지 않았다.
   - **소제목 개수(2026-11-03, 사용자 지시):** reference 원문은 "2~4개"이고 스키마도 `maxItems=4`라, 문법 제약 디코딩 때문에 열거형 구간(예: 예방 수칙 10가지)도 4개에서 끊겼다(실영상 결과 40개 목차 모두 3~4개). 지금은 스키마 `minItems=3, maxItems=10`, 프롬프트는 "실제로 다룬 수만큼 3~10개, 열거된 항목은 항목마다 하나씩(예: 수칙 10가지면 10개)"이다. `LABEL_MERGE_PROMPT`도 같다.
   - 파이프라인 이름(v8)은 올리지 않았다(사용자 결정). 기존 목차는 3~4개인 채로 '준비됨'이며, 새로 만드는 목차부터 적용된다. 그래서 같은 v8 결과라도 이 변경 전후로 소제목 규칙이 다르다.
   - 검증: 단위 테스트는 모델 대역이라 개수 변화를 보지 못한다. 4B 모델이 열거형 구간에서 실제로 10개를 다 내는지, 최소 3개 쪽으로 쏠리는지, LABEL 시간이 얼마나 늘어나는지는 실제 모델 실행으로 확인해야 하며 아직 하지 않았다. 판정 기준: 수칙·단계를 열거하는 구간에서 소제목 수가 열거 항목 수(최대 10)에 맞고, 열거가 없는 구간은 3~5개. 제목이 비었거나 원문에 없는 숫자·한자·번역이면 실패 대신 원문 첫 문장 20자로 대체한다(reference와 같은 대체 규칙).
   - **요약 문체(2026-11-13, 사용자 지시: '~한다'로 통일, '본 영상은~' 시작은 아예 빼고 어려우면 '이 목차는~'):** 사용자 DB의 구간 요약(내용 있는 85개)은 36개가 '본 구간은'(21)·'본 영상은'(8)·'이 구간은'(7) 같은 지칭어로 시작했고, 문장 끝은 '~합니다·습니다·입니다'류가 '~한다'류만큼 많았다. 전체 요약도 같이 섞였다.
     - 생성 프롬프트는 바꾸지 않았다(결과를 보정한다). 전체 요약 지시문에 문체 규칙('해라체로 끝내고 지칭어로 시작하지 않는다')을 넣어 실제 Qwen3.5-4B(CPU)로 돌리자, 마케팅 강의(25분) 목차 5개로 만든 요약이 890자가 되고 목차 요약 문장 14개 중 6개를 그대로 이어 붙였다. 같은 목차에 지금 지시문을 쓰면 428자, 그대로 옮긴 문장 0개였다(각 1회, 저장소 밖 스크립트). 그래서 구간 요약·전체 요약 프롬프트 모두 원래대로 두었다.
     - 보정(`summary_style.tidy`, 모델 호출 없음): 문장 끝 존댓말 어미(ㅂ니다·습니다·어요 등)를 Kiwi 형태소 분석으로 바꾼다. 앞 형태소가 동사(VV·XSV·VX)면 'ㄴ다/는다', 형용사·지정사(VA·XSA·VCP·VCN)·과거(었)·있다/없다 뒤면 '다'를 붙이고 Kiwi `join`으로 활용형을 만든다('설명합니다→설명한다', '중요합니다→중요하다', '만듭니다→만든다', '과정입니다→과정이다'). 명령('~하세요')·의문은 바꾸지 않는다. 그다음 문장마다 첫머리 지칭어('본/이/해당/이번' + 영상·구간·목차·강의·교육·자료·교재 등 + 은·는·에서·에서는, 또는 '영상은·영상에서는')를 뗀다. 문장 첫머리는 글 맨 앞, 반각 문장 부호(. ! ? …) 뒤 공백(한 칸 이상), 전각 부호(。！？) 바로 뒤다(소수점은 제외). 규칙만 쓰면 '중요합니다→중요한다'처럼 품사에 따라 틀려 형태소 분석을 썼다.
     - 강사 주어(2026-11-13 추가 지시: '홍길동 교수는'처럼 사람이 주어인 시작도 뺀다): 문장 첫머리의 '(이름 두 낱말까지) + 교수·강사·강의자·강연자·발표자·연사·화자·진행자·교사·선생(님) + 은·는·이·가·께서(는)'를 뗀다. 지시어 없는 '강의는·강좌는'도 지칭어로 뗀다. '본 영상은 김보혜 강사가 …'처럼 이어 나오면 둘 다 뗀다. 두는 것: 이름만 있는 주어('최석용이')는 내용 속 인물('칸트가 딜레마를 제시한다')과 글자로 구별할 수 없어 둔다. 바로 뒤 낱말이 꾸미는 말('이도상 차장이 진행한 과정을…', '강사는 중요한 점을…')이면 떼면 문장이 깨져 둔다. 직함(차장·대표 등)은 내용 속 인물('당근마켓 대표는')과 겹쳐 넣지 않았다.
     - 처음 구현(모델에게 문체만 고쳐 쓰게 다시 묻기)은 버렸다: 실제 4B 실행(아래 8.2)에서 구간 9개 모두 다시 묻느라 약 7분이 늘었고, '서비스를 개선한다. 고객 신뢰를 얻는다.'처럼 문장이 잘게 쪼개졌으며, 한 구간은 고친 뒤에도 '~합니다'가 남았다.
     - 지문: 목차 `PIPELINE_V2`와 요약 `PIPELINE`을 v9(문체), v10(강사 주어)으로 올렸다. 그래서 기존 목차·요약은 모두 '갱신 필요'가 되고 다시 생성해야 새 문체가 된다. 저장된 옛 결과는 바꾸지 않는다(사용자가 고친 요약일 수 있다).
     - 검증: 사용자 DB(읽기 전용)의 구간·전체 요약 116개에 적용하니 95개가 바뀌었고, 남은 존댓말은 요약 안에 인용된 수칙의 명령형('~하세요')뿐이었다. 어색한 활용형(자모 남음, '있는다' 등)과 남은 지칭어 시작은 0개였다. 실제 4B 로 마케팅 강의 목차를 다시 만들자(PLAN·LABEL·REFINE 1,531초, 이전 구현보다 18분 짧음) 구간 요약 5개 모두 해라체이고 지칭어로 시작하지 않았다. 강사 주어를 더한 뒤 같은 116개의 문장 첫머리 105곳이 떼어졌고, 모두 확인해 내용이 떼어진 곳은 없었다. 강사 주어는 '홍일성 교수는'·'김보혜 강사가/는'·'교수님은'·'강사는'·'강의자는'·'강의는'이 모두 떼어졌다. 남은 사람 주어는 꾸미는 말이 뒤따르는 '이도상 차장이 진행한…'과 이름만 있는 '최석용이'다. 한계: Kiwi 가 품사를 잘못 나누면 어미가 어색할 수 있다. 문장 중간의 연결 어미(~하며, ~하고)는 그대로다.
7. **REFINE(T3만)·REBALANCE:** 청크 경계 ±60초의 이음매는 병합/경계 이동을 Qwen에 묻는다. **병합 한도(2026-11-01 추가, 사용자 결정):** 합친 길이가 REBALANCE 의 긴 구간 기준(REFINE 시작 시점 평균 × 1.8 과 900초 중 큰 값)을 넘으면 merge 답을 무시하고 경계를 둔다(reference 에는 없는 규칙. 실측에서 4B 모델이 이음매를 전부 합친 것을 막는다, 아래 실측). 평균 × .5 미만 구간은 인접 구간과 합치고, 평균 × 1.8 초과이면서 15분 넘는 구간은 신호가 센 곳에서 나눈다(최대 3회). 경계가 바뀐 구간만 다시 LABEL 한다(reference는 전부 다시 요청).
8. **자막 경계로 snap:** 구간 시각을 가장 가까운 자막 시작으로 옮겨 `owned_segment_ids`를 만든다. 경계는 항상 자막 사이이고 소유권은 빠짐·중복 없이 검증된다(`validate_coverage`). 진행률 .9 체크포인트.
   - snap 뒤 제목을 소유 자막만으로 다시 검사한다(`analysis_topics.settle_title`, 2026-11-03). 제목 근거(숫자·한자)가 경계 이동으로 이웃 구간에 넘어가면 LABEL 때와 같은 대체 규칙으로 소유 자막 첫 문장 20자(넘으면 앞 20자 뒤에 `...`, `analysis_anchor.fallback_title`)를 쓰고, 그것도 통과하지 못하면 '구간'을 쓴다. 예전에는 이 경우 저장 검증이 실패해 같은 입력으로 다시 해도 계속 실패했다.

LLM 호출은 모두 `LlamaTextModel.generate`(JSON 스키마 제약)이며 요청 전에 토큰 수를 잰다. 입력은 자르지 않는다(2026-11-02, 사용자 확정: 시간이 늘어도 품질 유지): PLAN 은 청크를 더 나누고, LABEL 은 구간 원문이 넘치면 원문을 빠짐없이 연속 조각으로 나눠 조각마다 LABEL 을 받은 뒤 `LABEL_MERGE_PROMPT` 로 구간 하나의 제목·소제목·요약으로 합친다. 그래도 넘칠 때(360초(`min_chunk_gap_sec` × 2) 미만이거나 남은 자리가 기존 경계와 180초 안쪽뿐이라 더 못 나누는 청크 등)만 마지막 안전장치로 뒤를 3/4씩 잘라 보내고 진단 `truncated_calls` 에 센다(정상이면 0). anchor 매칭률은 진단 `anchor_plan`의 `anchors_found / anchors_searched`다(청크 첫 anchor 제외, 못 찾은 anchor 는 균등 분할로 메운다). 동시 요청은 1개다(CPU). 영어(ko2en) 필드는 만들지 않는다(사용자 확정).

설정은 `AnchorSettings`(`analysis_anchor.py`)에 있고 모두 지문에 들어간다. 환경변수로 바꾸지 않는다.

출력과 호환:
- 목차 결과 필드: `id, owned_segment_ids, source_segment_ids, start_ms, end_ms, title, subtitle[], summary`. 전체 요약·키워드는 요약 작업(7.2)의 몫이라 여기 없다.
- v4(Harrier DP) 이하 결과의 읽기 호환은 없다. 그런 결과는 화면에 '갱신 필요'로 보이고, 다시 생성하면 v5로 저장된다. 옛 행은 DB에 그대로 남는다.
- 설정이 달라진 결과는 갱신 필요로 표시한다.
- **수정과 신선도(2026-11-03, 사용자 결정: 문구 수정마다 목차 재생성은 20분 영상 약 7.5분·33분 영상 약 16분이라 비효율):**
  - 신선도는 결과를 만든 고정 입력(`analysis_requests.source_snapshot`, 요약은 `summary_runs.source_snapshot`)과 지금 저장본의 **구성 해시**(`analysis_schema.layout_hash`: 줄 ID·시작·끝 ms·빈 줄 여부)와 영상 정보가 같은지로 판정한다(`layout_matches`). 목차 상태(`analysis_status.current`)·요약 상태(`Summaries.saved_is_current`)·처리 현황(`workflow_status.fresh`)이 같은 함수를 쓴다. 같은 revision이면 읽지 않고 맞다고 본다.
  - 근거: 문구만 고친 저장(`Store.save`의 텍스트 경로)은 줄 ID·시각·순서를 바꾸지 않고, 목차 경계는 `owned_segment_ids`라 그대로 유효하다. 구조 편집(나누기·합치기·시간 수정)은 지금처럼 갱신 필요다.
  - 한계: 문구를 크게 바꿔도 목차 제목·구간 요약·전체 요약은 자동으로 바뀌지 않는다. 사용자가 수정 모드에서 직접 고친다(6장). 필요하면 사용자가 목차·요약 생성을 다시 요청할 수 있지만, 지금은 결과가 '준비됨'이라 생성 버튼이 꺼져 있다.
  - 수동 수정(`PUT /api/videos/{id}/overview`, `analysis_overview.save`): `analysis_runs.result`의 제목·소제목·구간 요약만 그 자리에서 고치고 `review_status='user_edited'`·`edited_at`을 남긴다. 시각·소유 범위는 고치지 않는다. 고친 목차는 형식 검사만 받는다(제목 1~80자, 제목 근거·한국어 검사는 건너뜀: 사람이 쓴 숫자·한자 허용). 현재 전체 요약이 있으면 `summary`·`tags`를 고치고 `diagnostics.chapter_hash`를 고친 목차의 해시로 다시 묶는다(사용자가 수정 화면에서 보고 저장한 요약이므로). 목차·요약 생성이 진행·대기 중이거나, 화면이 불러온 뒤 목차가 다시 생성됐거나(`analysis_run_id`), 목차 ID·순서가 다르면 409다. 편집 이력·되돌리기는 없다.
- 내보내기: TXT(소제목·구간 요약 포함), native JSON, 목차 VTT, km101 JSON, CSV, ZIP. 파일 이름은 `<영상 이름>.목차.txt`·`.analysis.json`·`.chapters.vtt`·`.json`(km101)·`.csv`·`.목차.zip`이다.
- 자막 파일(TXT·SRT·VTT·SMI)의 내려받기 이름은 `<영상 제목>_ko.<확장자>`다(2026-11-04, 사용자 지시, `download_names.py`). 단일 다운로드와 일괄 ZIP 안 항목에 같이 적용하며, ZIP 안에서 제목이 겹치면 `<영상 제목>_2_ko.srt`처럼 번호를 넣는다. 자막 삽입 MP4는 모델·분할·묶음 시각이 붙는 기존 이름을 유지하고, 위 목차 파일 이름도 그대로다.
- 일괄 ZIP 파일 이름(2026-11-06, 사용자 지시, `folder_archive_name`): 묶음의 모든 영상이 같은 맨 위 폴더 아래 있으면 형식과 상관없이 `<폴더 이름>.zip`이다. 예: `신규 전입자 온보딩(토목_수도).zip`. 낱개 파일만 올렸거나, 낱개와 폴더가 섞였거나, 폴더가 여럿이면 기존 이름(`일괄결과-SRT_<모델>_<분할>_<시각>.zip`)을 쓴다. 판단은 저장된 `relative_path`로 하므로 이미 폴더로 올린 작업에도 적용된다. 결과 단위는 그대로 영상 한 개이며 폴더 전체를 합치지 않는다. 한계: 같은 폴더에서 형식을 달리 받으면 ZIP 이름이 같아 브라우저가 `(1)`을 붙인다.
- 결과 표·CSV(2026-11-04, 사용자 지시: "화면에서는 표, 저장은 CSV", JSON 버튼·보기·다운로드는 유지, 대본은 넣지 않음):
  - 보기 칩에 `CSV`(2026-11-04 `표`에서 이름 변경, 눌러도 전체 폭 표로 보인다. `result-table.js`, `format=table`)를, 다운로드 메뉴에 `CSV 다운로드`(`format=csv`)를 더했다. JSON 보기와 km101 JSON 다운로드는 그대로다. 표가 켜 있는 동안은 자막 칸 자리까지 쓴다(7열이 곁 패널 폭에 들지 않는다). 목차/요약·JSON은 자막과 1:1(각 50%)이다(2026-11-04, 사용자 지시).
  - 화면 표와 CSV는 `analysis_exports.result_table`(km101 → 행) 하나로 만들어 내용이 어긋나지 않는다. 열: 번호·시작·끝·제목·소제목·요약·태그. 첫 행은 번호가 '전체'이고 영상 이름·전체 요약·태그가 들어가며, 다음 행부터 목차 하나씩이다. 전체 요약·태그는 km101과 같이 현재 요약이 없으면 비어 있다.
  - 근거: CSV 한 파일은 표 하나만 담으므로 영상 단위 값을 "전체" 행 하나에 둔다. 목차마다 반복하면 전체 요약이 구간 수만큼 들어가고, 파일을 나누면 영상 하나에 CSV가 여러 개 생긴다. 소제목(3~10개)·태그는 수가 달라 열로 나누면 대부분 빈칸이므로 한 칸에 ` | `로 잇는다.
  - 빼는 항목: 값이 같은 `contents_text`·`tag_text`·`summary`(결과 파일 3개에서 일치 확인), 항상 빈 `ko2en_*`·`error_message`, 내부 ID `input_key`, 대본 4종.
  - 대본을 뺀 근거(사용자 결정): `rs101.km101.json`의 `full_script` 98,657자·`timestamp_script` 125,430자는 Excel 한 칸 한도 32,767자를 넘는다. 목차별로 나누면 칸에는 들지만(최대 7,118자) 목차 경계 39곳 중 34곳에서 자막 줄이 넘어가고 어느 목차에도 속하지 않는 줄이 1개 있다. 대본은 자막 칸과 TXT·SRT 다운로드로 본다.
  - CSV 형식: UTF-8 BOM·CRLF(Excel에서 한글이 깨지지 않게), 표준 라이브러리 `csv`. `=`·`+`·`-`·`@`·탭·CR로 시작하는 칸은 Excel이 수식으로 실행하지 않도록 앞에 `'`를 붙인다(화면 표에는 붙이지 않는다).
  - 일괄 다운로드의 목차 ZIP과 단일 목차 ZIP에도 영상마다 `<영상 이름>.csv`가 들어간다. 폴더 전체를 합친 CSV는 만들지 않는다(AGENTS.md).
  - km101 JSON(화면 이름은 그냥 'JSON', 2026-11-04 사용자 지시로 'AI 분석'·'km101' 표기 삭제)은 reference 결과 파일(`rs101.json`)처럼 `<영상 이름>.json`이다(2026-11-03, 사용자 지시). 예전 이름 `<영상 이름>.km101.json`은 형식 이름 km101이 영상 이름처럼 보여 다른 영상(km101)의 결과로 오해됐다.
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

### 7.2 전체 요약 (구현, v11 reference cascade, 외부 schema_version=1)
- **생성 방식:** 목차별 "제목 + 구간 요약" 목록과 영상 길이를 한 번에 넣어 전체 요약(3~4문장·300자 이내 한 문단)과 태그 5~10개를 JSON 스키마로 받는다(reference `Summarizer` cascade 모드, 사용자 확정 2026-11-01).
- **길이(2026-11-17, 사용자 보고 '전체 요약이 너무 길다'):** 예전 지시는 200~500자였는데, 이 PC CPU 결과 31건 중 26건이 350자를 넘었고(최대 1,075자) GPU 실행은 890자였다. 지시를 '3~4문장, 300자 이내'로 줄이고, 350자(`SUMMARY_CHARS`)를 넘으면 그 안에 드는 앞 문장까지만 남긴다(`summary_style.clip_sentences`, 지시를 조금 넘는 마지막 문장은 남기려고 50자 여유). 파이프라인 `qwen35-4b-reference-cascade-v11`. 새 지시로 실제 모델이 내는 길이는 아직 재지 않았다. 요청은 1회다. 전문 전체를 넣는 direct 모드는 20분 넘는 영상에서 문맥을 넘어 쓰지 않는다.
- **목차가 많아 한 번에 안 들어갈 때(2026-11-02):** 실패하거나 구간 요약을 자르지 않고 2단계로 한다. 목차를 시간 순서 묶음(한도에 드는 만큼)으로 나눠 같은 지시문으로 부분 요약·태그를 받고, `MERGE_INSTRUCTION` 으로 부분 요약(시각 범위 포함)과 부분 태그 후보를 넣어 최종 요약·태그를 받는다. 진단 `mode='reference_cascade_two_stage'`, `group_count`, `generation_calls`(묶음 수 + 1). 목차 하나도 안 들어갈 때만 `SUMMARY_INPUT_TOO_LONG`. 한 번에 들어가는 영상은 예전과 같은 1회 호출이라 요약 지문이 바뀌지 않는다.
- **문체(2026-11-13):** 구간 요약과 같은 보정(`summary_style.tidy`)을 쓴다(7.1 6번 '요약 문체'). 부분 요약은 보정하지 않고 최종 요약만 보정한다.
- **결과:** `summary`(문단), `tags`(키워드 목록, 중복·공백 제거), `diagnostics`(chapter_hash·문장 수·토큰 수 등). km101의 `summary_all_text`/`summary`와 `tag_all_text`/`tag_text`가 된다.
- **한계:** 요약은 구간 요약에서만 만들어진다. 문구만 고친 자막 저장은 요약을 낡게 하지 않으므로(7.1 '수정과 신선도'), 고친 내용을 요약에 넣으려면 수정 모드에서 요약을 직접 고친다. 내용 검증기는 없다(형식만 검사). 영어 요약·영어 태그는 만들지 않는다.
- **체크포인트:** 요청이 하나뿐이라 캐시가 없다. 지문·자막·목차 해시가 다른 체크포인트는 거부한다.
- 이전(v7) 목차별 내부 요약 → 계층 축약 방식은 2026-11-01에 삭제했다(Git 이력, [docs/history](history/INDEX.md)).
- **검증(2026-11-01, 실제 Qwen3.5-4B, 이 PC 16스레드):** 위 7.1 스모크의 목차 3개(제목·구간 요약 포함)를 넣어 요청 1회, 33~38초(생성 28초), prompt 477·completion 230 토큰, peak RSS 4.72GB. 결과는 4문장 한 문단(세 단계를 순서대로 서술)과 태그 10개('안전 장비', '보호구', '비상 정지', '사고 대응', …). `tests/run_summary_cpu.py --case short`처럼 구간 요약이 비어 있는 합성 목차("영상 전체" 하나)만 주면 모델이 "정보 부족"이라고 답하므로, 이 요약은 목차 LABEL 결과가 있어야 의미가 있다.
- **실영상 실측(2026-11-01, 7.1 의 두 영상 목차를 입력):** 20분 영상 — 요청 1회 50.6초(모델 로드 4.6초 별도), prompt 945·completion 298 토큰, peak RSS 4.66GB, 요약 443자 4문장 + 태그 10개('자살 예방', '인식 개선', '정신 건강', '사고 대응', …). 33분 영상 — 1회 53.7초, prompt 550·completion 324 토큰, 요약 379자 6문장 + 태그 10개('행렬', '행렬식', '전치행렬', '대각행렬', …). 두 요약 모두 목차 순서대로 내용을 서술했고 "정보 부족" 응답은 없었다. 병합 한도 적용 뒤(v8) 33분 영상 4구간 입력으로 다시 돌리자 1회 98.7초(다른 실행과 CPU 를 나눠 써 느렸다), 요약 497자 6문장 + 태그 10개('행렬', '행렬식', '전치행렬', '트레이스', '여인수', …)였다. 사람 품질 평가는 하지 않았다. 첫 실행에서 요약이 0.2초 만에 실패한 것은 측정 스크립트가 `generate` 를 세 인자 함수로 바꿔 끼워 `generate_summary` 의 키워드 인자를 받지 못한 것이며 제품 코드 문제가 아니다(수정 뒤 재실행).
- **4B 공용 채택 근거:** 제목과 요약 사이의 재로딩을 줄이고, 0.8B 제목 품질의 한계를 줄이기 위한 사용자 결정이다. 모델 크기만으로 요약 대표성이 개선된다고 입증하지는 못했다([실험](history/QWEN4B_SUMMARY_EXPERIMENT_20261025.md), [통합](history/QWEN4B_SUMMARY_INTEGRATION_20261025.md)).

### 7.3 목차별 객관식 문제 (구현 2026-11-13, 내용 검증 2026-11-16, 사람 채점 전. 문제 어댑터가 있으면 문제 요청에만 켠다: 9절 '문제 생성 LoRA')
- **사용자 확정(2026-11-13):** 생성 범위 4번째 칸 `문제 생성`에서만 만든다(2026-11-16 사용자 지시로 새 작업의 기본 범위). 목차마다 난이도 상·중·하 한 문항씩 3문항이다. 보기 수는 2026-11-16 사용자 지시로 AIHub 처럼 2~5개다(처음 확정은 모두 5지선다였다. AIHub 학습 데이터는 하 대부분 2지·중 3~4지·상 대부분 5지라 5지만 남기면 3,119건 중 38건이어서 바꿨다). 문항은 km101 JSON 의 목차(`timeline_text[i].question_answer`) 안에 AIHub「영상 교육자료 기반 문제 생성 데이터」 `question_answer[]` 항목과 같은 필드 이름·순서·값 형식으로 넣는다. 결과 단위는 영상 한 개다. 품질은 사용자가 직접 보고, 부족하면 LoRA 로 간다(9절).
- **처리(`question_generation.py`, `question_service.py`):** 요약 다음에 같은 Qwen 프로세스로 목차마다 요청 1회. 프롬프트는 목차 제목과 그 목차가 소유한 자막을 `[n] 문장`으로 번호 붙여 넣고, JSON 스키마로 `{high, mid, low}` 각 `{question, choices[2~5], answer, kind, evidence_start, evidence_end}`를 강제한다(파이프라인 `qwen35-4b-chapter-questions-v6`. v3 = 아래 '내용 검증', v4 = 모델 해설 제거, v5 = 보기 2~5개, v6 = 부정형 제외). `kind`는 `correct`만 받는다(아래 '부정형 문제 제외'). 요약 결과는 입력에 쓰지 않으므로 요약이 실패해도 문제는 만든다. 샘플링은 요약과 같다(temperature 0.2).
  - **부정형 문제 제외(2026-11-17, 사용자 지시):** '옳지 않은 것'·'아닌 것'·'포함되지 않는 것'처럼 틀린 보기를 고르는 문제는 만들지 않는다. 계기: GPU 서버 결과에서 스크립트가 '배출수란 정수장에서 수돗물을 생산하는 과정 중 발생하는 폐수'인데 '배출수에 포함되지 않는 것은?'의 정답이 '정수장에서 생산된 수돗물'이라, 사용자가 반대로 읽었다(논리상 수돗물은 배출수가 아니어서 틀린 답은 아니지만, 소형 모델의 부정형은 오해를 부르기 쉽다는 판단). 이 PC CPU 결과(21문항)에도 부정형이 2개 있었고, 그중 하나('전문 분야가 아닌 것' → '경영학')는 자막만으로 판단하기 애매했다. GPU 전용 문제가 아니다.
    - 방법: 지시문에서 부정형 유형을 빼고 '모든 문제는 자막과 맞는 보기 하나를 고른다'고 쓰며, 스키마 `kind`를 `correct` 하나로 묶는다(키는 문제 어댑터가 배운 출력 형식이라 남긴다). 그래도 질문 글이 부정형이면(`NEGATIVE`: '않은/않는·아닌·틀린·잘못된·거리가 먼·어긋나는' + '것·설명·내용·보기·항목') 1단 사유 `negative_question`으로 다시 만들고, 문제 어댑터를 쓰면 원래 모델로 한 번 더 만든 뒤(아래 3단), 그래도 남으면 그 문항만 결과에서 뺀다(표시가 아니라 제외. 세 문항 모두 빠진 목차는 `QUESTION_NEGATIVE_ONLY`). 진단 `negative_dropped`가 뺀 수다.
    - 한계: 문구 규칙이라 '틀린 내용을 바로잡는 방법은?'처럼 부정형이 아닌 질문도 걸릴 수 있다(다시 만들고, 남으면 빠진다). 문제 어댑터(E010)는 부정형이 섞인 AIHub 데이터로 학습해 지시를 어기고 부정형을 낸다. GPU 실측 1편(8.2 2026-11-17)에서 원래 모델로 한 번 더 만들어도 12문항 중 2개가 남아 빠졌고(목차당 2~3문항), 문제 생성 시간이 35초에서 47초로 늘었다. CPU 시간은 재지 않았다.
  - 해설 대신 근거 자막(2026-11-16, 사용자 지시): 모델 해설은 만들지 않는다. 사용자 판단은 '해설까지 만들면 너무 오래 걸리고, 소형 모델이라 해설에서 또 잘못 지어낼 수 있으니 근거 자막을 그대로 보여 주는 쪽이 더 빠르고 정확하다'였다. 2026-11-14 실측(20분 강의 15문항)에서도 해설은 출력 토큰을 약 6% 늘렸고, 대부분 근거 문장을 다시 쓴 수준이었으며, 금지어로 시작하거나 '옳지 않은 것' 문항에서 근거만 옮긴 해설이 있었다. 문제 패널은 문항마다 `question_script`(근거 줄 원문 자막)를 보기 아래에 보인다. 한계: 원문은 STT 그대로라 인식 오류가 있으면 그대로 보이고, 정답이 왜 맞는지는 사람이 근거를 읽고 판단한다.
  - 서버 변환: `kind=incorrect` → `fib_info:"true"`(v6 부터는 만들지 않아 새 문항은 늘 `"false"`), 근거 줄 번호 → `audio_start_time`·`audio_end_time`(`HH:MM:SS.mmm`)과 `question_script`(근거 줄 **원문 자막**, AIHub 값은 LLM 재작성문이라 따르지 않음), `answer=[정답 번호]`, `answer_level=보기 수-1`(2지=1 … 5지=4, AIHub 와 같은 계산), 보기가 5개보다 적으면 남는 `answer_n`은 AIHub 처럼 `""`, `image_description=""`(화면 분석 없음). 배열 순서는 AIHub 샘플처럼 상 → 중 → 하다. AIHub 에 없는 `verification`·`verification_reasons`(내용 검증)만 항목 맨 뒤에 덧붙인다.
  - 형식 검사: 질문·보기 비어 있지 않음, 보기 2~5개가 서로 다름(앞의 자기 번호를 뗀 뒤), 정답이 보기 번호 안, 근거 줄 1 ≤ 시작 ≤ 끝 ≤ 줄 수. 틀리면 그 목차만 1회 다시 요청하고, 그래도 틀리면 그 목차는 `[]`·`OUTPUT_INVALID`로 남긴다. 모든 목차가 비면 `QUESTION_ALL_FAILED` 실패다. 프롬프트가 문맥 한도를 넘는 목차는 요청하지 않고 `QUESTION_INPUT_TOO_LONG`으로 비운다(shortcut, 실측에서 생기면 창 분할).
  - **내용 검증(2026-11-16, 구현. 사람 채점 전):** 사람 검수가 전제라 걸린 문항을 지우지 않고 `verification:"review"`(확인 필요)와 사유 코드로 표시만 한다. 외부 API·새 모델·pip 추가·실행 중 다운로드 없이, 이미 있는 `kiwipiepy`·표준 라이브러리와 같은 Qwen 프로세스만 쓴다. 형식 검사를 통과한 목차마다 아래 순서로 돈다.
    - 1단, 모델 없는 규칙(`shuffle_choices`·`strip_banned`·`rule_reasons`):
      - 보기 섞기: `자막 해시:목차 id:시도:난이도`를 시드로 보기를 섞고 정답 번호를 옮긴다(같은 입력이면 같은 순서). 근거: 모델이 정답을 1~3번에만 뒀다(2026-11-13 관측). 질문·보기에 보기 번호를 가리키는 글(`2번`, `①`, `보기 3`)이 있으면 그 문항은 섞지 않는다. 대안인 번호 고쳐 쓰기는 "3번 반복한다" 같은 본문 숫자를 깨뜨릴 수 있어 택하지 않았다. 섞지 않은 문항 수는 진단 `unshuffled_count`다.
      - 금지어: 질문·보기 맨 앞의 "(이·본·해당) 영상/강의/자막에서(는)·에 따르면", "강사가/는"·"강의자가/는"은 서버가 뗀다. 그 뒤에도 글 안에 남거나 "강의 자막"이 있으면 `banned_phrase`다("강의자"·"강의 자막"은 2026-11-16 실측에서 본 꼴이다). 근거: 프롬프트 지시만으로는 15문항 중 8개가 금지어로 시작해(2026-11-13), 표시만 하면 배지가 절반에 붙는다. 한계: 앞머리를 떼면 "설명한 …은?"처럼 어색한 질문이 될 수 있다.
      - 중복: 같은 목차 두 문항의 질문 `difflib` 유사도가 0.8 이상이거나 정답 보기 글이 같으면 두 문항 모두 `duplicate_question`이다. 근거 줄 범위가 겹치는 것만으로는 표시하지 않는다(짧은 목차는 겹칠 수밖에 없다). 0.8은 경험적 값이다.
      - 근거 대조: Kiwi 명사·외국어·숫자 형태소로, 정답 보기의 명사 중 근거 자막(`question_script`)에 있는 비율이 0.5 미만이면 `evidence_mismatch`다. `옳지 않은 것 고르기`는 정답이 틀린 보기이므로 반대로 나머지 네 보기를 합쳐 본다. 0.5는 경험적 값이고 채점 표본으로 보정할 대상이다. 한계: 바꿔 말한 정답과 추론형 문항에 오경보가 난다.
    - 2단, 같은 Qwen 으로 다시 풀기(`solve_reason`): 문항마다 근거 자막 줄·질문·섞은 보기만 주고(기록된 정답은 주지 않는다) JSON 스키마 `{fits: [불리언 2~5개]}`로 보기별 '자막 내용과 맞는가'를 받는다. 배열 길이가 보기 수와 다르면 `verify_failed`다(보기별 키 대신 배열 하나인 것은 CPU 출력 토큰을 줄이기 위해서다). 생성과 별도 요청이고 temperature 0, `max_tokens` 64다. 유형에 맞는 보기(`correct`=true, `incorrect`=false)가 정확히 하나이고 기록된 정답과 같으면 통과, 아니면 `answer_mismatch`(다른 보기)·`multiple_answers`(여럿)·`no_answer`(없음)다. 응답을 읽지 못하면 `verify_failed`로 표시하고 문항은 남긴다. 대안: 정답 번호 하나만 다시 고르게 하는 방식은 복수 정답을 잡지 못해 택하지 않았다.
    - 3단, 처리: `answer_mismatch`·`multiple_answers`·`no_answer`·`duplicate_question`·`negative_question`이 있는 목차만 1회 다시 생성하고, 두 시도 중 표시 문항이 적은 쪽을 남긴다. `evidence_mismatch`·`banned_phrase`만 걸린 목차는 다시 만들지 않는다(오경보가 예상되는 검사로 목차당 수 분의 재생성을 하지 않기 위해서다). 형식 오류 재요청과 합쳐 목차당 생성은 최대 2회다. 두 번째 생성은 시드를 1 올린다(`seed + 시도`): 같은 시드·같은 프롬프트면 같은 응답이 되풀이돼, 형식 오류 목차가 재요청에서도 그대로 비었다(2026-11-16 실측). 진단에 `review_count`·`review_reasons`·`answer_positions`·`regenerated_chapters`·`verify_seconds`를 남긴다. 문제 어댑터를 켰을 때만, 다시 만든 뒤에도 `duplicate_question`·`negative_question`이 남은 목차(또는 두 시도가 모두 형식 오류인 목차)를 어댑터를 끈 원래 모델로 한 번 더 만들고(시드 +2), 중복·부정형이 없으면 그 결과를 쓴다(`fallback_chapters`, 목차당 최대 3회, `FALLBACK_REASONS`). 어댑터는 다시 만들어도 같은 질문을 되풀이하는 경향이 있어서다(실측 2026-11-17 `finetuning/realtest/E001`: 39문항 중 13개 중복).
    - **한계:** 같은 모델이 자기 문제를 다시 풀므로 모델이 자막을 같은 방식으로 잘못 읽은 문항은 통과한다(통과가 정답 보증이 아니다). 2단은 근거 줄만 보여 주므로 근거 범위를 좁게 고른 문항은 맞는 문항도 걸릴 수 있다. 질문 문구와 `fib_info`가 어긋나는지는 따로 보지 않는다.
  - 실행 관리는 `Summaries`를 그대로 물려받은 `Questions`(표 `question_runs`, revision `question_revision`)다. 신선도·취소·일시중지·재시작 복구·진단 로그(`question-errors.jsonl`)가 요약과 같다. 목차별 결과를 체크포인트에 남겨 일시중지 뒤 끝난 목차는 다시 만들지 않고, 지문·자막·목차 해시가 다르면 처음부터 만든다.
- **km101:** `timeline_text[i]`에 `question_answer` 키를 늘 둔다. 문제를 만들지 않았거나 목차가 바뀌어 낡았거나 그 목차가 실패하면 `[]`다. 영상 전체 문항은 모든 목차의 배열을 이어 붙이면 AIHub 와 같은 모양이다. 스키마는 `analysis_schema.QuestionAnswerEntry`(extra 금지)다. 새 지문 때문에 옛 완료 결과를 숨기거나 다시 만들지 않는다(대기 중이던 옛 요청은 서버 시작 때 새 지문 요청으로 바뀐다, 요약과 같은 규칙). 그래서 v2·v3 로 완료된 문항에 저장된 `explanation`(폐기한 모델 해설)은 `analysis_compat.km101`이 빼고 내보낸다. 내용 검증 필드는 `verification`이 `""`(검증 도입 전 문항)·`"passed"`·`"review"`, `verification_reasons`가 사유 코드 배열(기본 `[]`)이며, v2 로 완료된 문제는 그대로 내려가고 검증 표시가 없다(다시 만들어야 검증된다). CSV·일괄 ZIP 은 km101 을 그대로 쓰며 CSV 에 문항 열은 없다.
- **화면:** 검토 머리 `목차/요약` 옆 `문제` 버튼(`#question-toggle`)이 자막 오른쪽 곁 패널 `#question-view`를 연다(목차/요약·표·JSON 과 번갈아 하나만). 생성 범위가 `문제 생성`인 작업에서만 켜진다. 목차마다 번호·시각·제목 아래 상·중·하 카드를 두고, 카드에는 난이도 배지(`옳지 않은 것 고르기`면 배지 하나 더), `Q1` 질문, 번호 원이 붙은 보기 2~5개(빈 보기는 그리지 않는다, 정답 줄은 선택색 배경과 `정답` 배지), 근거 자막(2026-11-16: 보기 바로 아래, 헤어라인 위 회색 `근거 자막 · MM:SS ~ MM:SS` 라벨과 원문 `question_script`)을 둔다. 근거 원문은 13px 회색 글로 3줄까지만 보이고, 넘치면 라벨 오른쪽 파란 글자 버튼 `전체 보기`/`접기`(`aria-expanded`)로 펼친다(2026-11-17, 사용자 보고 '해설 영역이 너무 넓다': GPU 결과 근거가 최대 1,289자, 이 PC 결과 최대 1,012자였다). 버튼은 그린 직후 글이 3줄을 넘는지 재서 넘을 때만 보인다. shortcut: 창 너비가 바뀌어도 다시 재지 않는다. 내용 검증에 걸린 문항(2026-11-16)은 난이도 배지 옆에 경고색 `확인 필요` 배지(`.question-review`)를, 근거 자막 아래에 사유 줄(`.question-review-note`, `확인 필요 · 사유 · 사유`)을 두고, 패널 머리 상태 줄에 `문제 N개 · 확인 필요 M개`를 적는다. 사유 코드는 화면에서 해요체 문구로 바꾸고 모르는 코드는 그대로 보인다. 디자인은 toss.md 토큰(카드 16px 둥근 모서리·1px 테두리, 본문 15px, 파랑 강조 하나, 해요체)을 따른다. 데이터는 `JSON 다운로드`와 같은 km101 응답이다.
- **관측 (2026-11-13, 실제 Qwen3.5-4B, 이 PC CPU 16스레드, 다른 작업 없음):** 운영 DB 의 20분 강의(1,212초, 목차 5개)의 완료된 요약 행에 고정된 자막·목차를 읽기 전용으로 꺼내 `question_generation.generate`를 직접 불렀다(일회성 스크립트, 저장소에 넣지 않음). 요청 5회 모두 형식 검사를 통과해 15문항(실패 목차 0)이 나왔다. 전체 849초(모델 로드 12초), 목차당 147~216초, prompt 6,004·completion 3,010 토큰, peak RSS 5.44GB. 같은 영상의 요약 1회(약 50초)보다 훨씬 길어, 문제 생성은 영상 길이의 약 0.7배를 더한다(1건 기준).
  - 눈으로 본 문제점과 조치: (1) 모델이 보기 앞에 `1. `·`1번: ` 번호를 붙였다. (2) 한 목차의 '중' 문항은 번호만 다르고 내용이 같은 보기 5개였는데, 번호 때문에 '보기 5개가 서로 다름' 검사를 통과했다. → 서버가 자리 번호와 같은 접두 번호를 뗀 뒤 중복을 검사하고(`strip_number`), 프롬프트에 '보기 앞에 번호를 붙이지 않는다'를 더했다. (3) 금지어 '자막에 따르면'과 '강의에서…'로 시작하는 문항이 여러 개 있었다 → 금지 목록에 '강의에서'를 더했다(프롬프트 지시라 보장은 없다). (4) `fib_info:"true"`(옳지 않은 것 고르기)는 15문항 중 1개였다. 정답이 맞는지는 사람이 판정하지 않았다.
  - 조치 뒤 같은 입력 재실행(2026-11-13, 그동안 Playwright 를 함께 돌려 시간은 비교용이 아님): 15문항, 실패 목차 0, 940초, peak RSS 5.37GB. 보기 앞 번호는 0개가 됐다. 금지어('강의에서'·'자막에 따르면')로 시작하는 문항은 여전히 15개 중 8개다(프롬프트로는 막지 못함). 정답 위치는 1~3번에만 있었고(4·5번 0개), `fib_info:"true"`는 0개였다. 이 두 치우침과 금지어는 사용자 품질 판단 대상이며, LoRA 를 할 때 학습 데이터로 바로잡을 후보다.
- **관측 (2026-11-14, 해설 실험 v2, 폐기됨):** 같은 20분 강의(목차 5개)에서 해설을 같은 요청에 붙이면 prompt 6,434·completion 3,193 토큰으로 v1(6,004·3,010) 대비 +7%·+6%였고, 15문항 모두 형식은 통과했다. 해설은 대부분 근거 자막을 다시 쓴 정답 서술이었고, 1개는 금지어로 시작했으며, '옳지 않은 것' 문항 1개는 근거 문장만 옮겼다. 이 결과와 사용자 판단으로 v4 에서 해설을 뺐다(위 '해설 대신 근거 자막').
- **검사 (2026-11-16, 해설 제거·근거 자막 표시):** `test_questions` 16개 통과(스키마·프롬프트에 해설 없음, 보기 번호를 가리키는 질문은 섞지 않음, AIHub 키 목록에 `explanation` 없음, `explanation`이 저장된 옛 결과도 km101 에는 빠져 나감). Playwright `questions panel shows the evidence subtitle…` 양 테마 통과(보기 → 근거 자막 → 사유 줄 순서, 라벨 `근거 자막 · 00:05 ~ 01:09`, 긴 원문, 옛 `explanation` 글이 화면에 없음, 1440·375px 에서 카드 가로 넘침 없음). 전체 unittest 833개 통과(건너뜀 2), ruff 통과. Playwright `design`·`whitebox-frontend` 84개 중 83개 통과, 실패 1개 `themes preserve workspace state…`(문제 패널과 무관)는 따로 4회 돌려 3회 통과해 간헐로 본다. **미실행:** 실제 모델로 v4 생성, `whitebox`·`ui`·`whitebox-batch` 프로젝트.
- **검사 (2026-11-13):** 새 `test_questions` 8개(AIHub 변환·필드 순서, 형식 오류 1회 재시도 뒤 빈 목차, 번호만 다른 보기 거부, 문맥 초과, 체크포인트 이어 하기, 전부 실패, 4단계 묶음 km101 상·중·하 3문항, 낮은 범위는 `[]`) 통과. 전체 unittest 는 이 작업 도중 815개 중 3개 실패(기준 fixture enum·km101 키 목록·Worker 표 목록)였고 고친 뒤 해당 묶음(worker·chapters_only·baseline·summary·questions 88개)만 다시 돌려 통과했다. ruff·Node 단위 4개 통과. Playwright design·whitebox-frontend 82개 중 78 통과, 실패 4개(보기 그룹 순서, 처리 현황 단계 수 2, 넘침 검사용 복제 줄)를 고친 뒤 그 테스트를 다시 돌려 통과했고 MP4 렌더 폴링 1개는 재실행에서 통과했다(간헐). 합성 서버로 문제 패널을 1440px 라이트·다크에서 눈으로 확인했다. **미실행:** 수정 뒤 전체 unittest·전체 Playwright 재실행, whitebox·ui·whitebox-batch 프로젝트, `integration_real.cjs`, 앱을 통한 실제 모델 4단계 처리(스모크는 생성 함수를 직접 부름), 좁은 화면에서 문제 패널 보기.
- **내용 검증 측정 항목과 판정 기준 (2026-11-16, 실측 전에 정함):** (1) 정답 위치: 섞은 뒤 4·5번이 나온다. (2) 2단 적중률(사람이 '정답 틀림·복수 정답'으로 채점한 문항 중 2단이 표시한 비율) 60% 이상, 오경보율(사람이 '맞음'으로 채점한 문항 중 2단이 표시한 비율) 20% 이하. (3) 근거 대조(`evidence_mismatch`) 오경보율이 15%를 넘으면 배지 사유에서 뺀다. (4) 2단 추가 시간이 생성 시간(전체 − 2단)의 25% 이하. (2)·(3)은 사용자가 검증 결과를 가린 채점표(영상·목차·문항·보기·기록된 정답·근거 자막, 판정 칸 `맞음/정답 틀림/복수 정답/근거 부적절`)로 30~50문항을 채점해야 나온다.
- **관측 (2026-11-16, 내용 검증 v3, 실제 Qwen3.5-4B, 이 PC CPU 16스레드):** 운영 DB 의 완료 요약 행 자막·목차를 읽기 전용으로 꺼내 `generate`를 직접 불렀다(일회성 스크립트, 저장소에 넣지 않음). 영상은 철학(1,844초, 목차 5개)·인공지능(1,756초, 4개)·마케팅(1,504초, 3개) 강의다.
  - 1차(2단 스키마가 `{c1..c5}`, 재생성 시드 고정이던 때, 다른 작업 없음):

    | 영상 | 문항 | 형식 오류로 빈 목차 | 확인 필요 | 전체(초) | 2단(초) | 2단/생성 | 정답 위치 1~5번 |
    |---|---|---|---|---|---|---|---|
    | 철학 | 6 | 3 | 1 | 1,366 | 126 | 10% | 3·0·1·0·2 |
    | 인공지능 | 9 | 1 | 2 | 1,016 | 177 | 21% | 3·0·2·1·3 |
    | 마케팅 | 9 | 0 | 1 | 667 | 181 | 37% | 4·2·1·1·1 |

    확인 필요 4문항의 사유는 `multiple_answers` 3·`evidence_mismatch` 2(한 문항은 둘 다)였고, `multiple_answers` 3문항은 눈으로 보니 두 보기가 모두 근거 자막과 맞는 실제 복수 정답이었다. peak RSS 6.3~6.8GB. 문제점 둘: (가) 12목차 중 4목차가 `OUTPUT_INVALID`로 비었다. 원 응답을 보니 같은 보기가 4개인 실제 모델 출력이었고(검증 코드 때문이 아니다), 같은 시드라 재요청도 같은 응답이었다. (나) 2단이 문항당 약 15초여서 마케팅 영상은 기준 (4)의 25%를 넘었다(37%). 표시되지 않은 금지어 꼴 "강의자가…", "강의 자막에 직접적으로…"도 있었다.
  - 조치: 재생성 때 시드 +1, 2단 응답을 `{fits:[…]}` 배열로, 금지어에 "강의자"·"강의 자막" 추가.
  - 2차(조치 뒤) 철학 영상: 15문항, 빈 목차 0(1차 3), 확인 필요 6(`multiple_answers` 3·`evidence_mismatch` 3·`banned_phrase` 1·`no_answer` 1·`answer_mismatch` 1, 한 문항에 여러 사유 포함), 통과 9. 정답 위치 1~5번 5·1·4·2·3, 섞지 않은 문항 0. 3목차를 다시 생성했다. 전체 1,786초(영상 길이의 0.97배), 그중 2단 294초(생성 1,492초의 20%, 기준 (4) 통과), 모델 호출 30회, prompt 35,268·completion 7,135 토큰, peak RSS 7.76GB. 2단은 호출당 약 13초로 1차(약 15초)에서 조금만 줄었다: 시간 대부분이 출력이 아니라 근거·보기 프롬프트를 읽는 데 든다. 눈으로 본 표시 문항: `answer_mismatch` 1개는 기록된 정답("동물은 본성을 가지고 있지만…")이 실제로 틀렸고 다른 보기가 정답이었다. `multiple_answers` 1개는 두 보기가 같은 뜻이었다. `evidence_mismatch`만 걸린 1개(통시적·공시적 구분)는 정답이 맞아 보여 오경보로 보인다. 사람 채점은 아니다.
  - 2차 인공지능·마케팅 영상은 **측정 실패**: 실행 도중 같은 PC 의 다른 작업(다른 프로젝트의 VLM·OCR 실행, 6.4GB)이 시작돼 CPU 100%·여유 메모리 0.15GB 가 됐고 생성 요청 하나가 900초 한도를 넘겨 중단됐다. 조치 뒤 수치는 철학 영상 1건뿐이다.
  - 판정: 기준 (1) 통과(두 차례 모두 4·5번이 나옴). 기준 (4)는 2차 1건 통과, 1차에서 넘은 마케팅 영상은 조치 뒤 재실측하지 못해 미확정이다. 다시 생성이 잦아(2차 5목차 중 3목차) 문제 생성 시간이 영상 길이와 비슷해졌다.
  - 채점(2026-11-16, 사용자 지시로 사람 대신 Claude Fable 5.2 가 채점. **사람 채점이 아니다**): 33문항(철학 2차 15, 인공지능·마케팅 1차 각 9)을 채점표의 질문·보기·기록된 정답·해설·근거 자막만 보고 판정했다. 맞음 23, 정답 틀림 5, 복수 정답 3, 근거 부적절 2.

    | 기준 | 결과 | 판정 |
    |---|---|---|
    | (2) 2단 적중률 60% 이상 | 정답 틀림·복수 정답 8문항 중 5문항 표시(63%) | 통과(표본 8, 한 문항 차이로 갈린다) |
    | (2) 2단 오경보율 20% 이하 | 맞음 23문항 중 1문항 표시(4%) | 통과 |
    | (3) 근거 대조 오경보율 15% 이하 | 맞음 23문항 중 1문항 표시(4%) | 통과, 배지 사유로 유지 |

    2단이 놓친 3문항: 같은 근거 문장의 다른 예시도 정답이 되는 복수 정답 1개, 정답 보기 일부가 자막과 다른 문항 1개("욕구는 본능적", 자막은 필요가 본능적), 자막이 부정한 내용을 정답으로 삼은 문항 1개. 뒤 둘은 '같은 모델이 같은 방식으로 잘못 읽으면 통과한다'는 한계 그대로다. 근거 부적절 2문항은 둘 다 표시됐다(`evidence_mismatch` 1, `multiple_answers` 1). 확인 필요로 표시된 9문항 중 7문항이 실제 결함이었다. 한계: 표본이 33문항·영상 3건이고, 채점자가 철학 영상의 표시 문항 6개를 채점 전에 이미 보았으며(가린 채점이 아님), 근거 줄만 보고 판정해 목차 전체 자막과는 대조하지 않았다. 인공지능·마케팅은 조치 전 코드의 결과다. 채점표는 Git 에 넣지 않는다(`.state/question-grading/`).
- **검사 (2026-11-16, 내용 검증):** `test_questions` 15개(시드 섞기와 다섯 자리 모두 나옴, 앞머리 금지어 제거와 글 안 금지어 표시, 중복·근거 대조, 다시 풀기 사유 코드 4종, 다시 풀기에 걸리면 1회 재생성 뒤 표시한 채 남김, 검증 필드 없는 옛 문항 계약 통과) 통과. 전체 unittest 832개 통과(건너뜀 2, 최종 코드), ruff 통과, Node 단위 12개 통과. Playwright `design`·`whitebox-frontend` 84개 중 83개 통과(조치 전 코드 기준. 실패 1개 `output stage change after pause…(dark)`는 재실행에서 통과, 간헐), 문제 패널 검사(`questions panel shows each explanation…` 양 테마: 상태 줄 `문제 N개 · 확인 필요 M개`, 배지, 사유 줄 글과 위치)는 최종 코드로 다시 돌려 통과. 라이트·다크 1440px 스크린샷을 눈으로 확인했다. **미실행:** 사람 채점(기준 (2)·(3)은 Claude 채점으로만 판정), 조치 뒤 인공지능·마케팅 영상 재실측, 조치(시드·배열 스키마·금지어) 뒤 Playwright `design`·`whitebox-frontend` 전체 재실행(화면 파일은 그 뒤 바뀌지 않았다), `whitebox`·`ui`·`whitebox-batch` 프로젝트, 앱을 통한 실제 모델 4단계 처리, GPU, 375px 에서 확인 필요 사유 줄 보기.
- **한계:** 내용 검증은 표시만 하며 통과가 정답 보증이 아니다(위 '내용 검증'의 한계). 임계값 0.8·0.5 와 2단 판정은 Claude 채점 33문항으로만 확인했고 사람 채점으로 보정하지 않았다. 문제만 다시 만드는 버튼·API 는 없다(범위를 다시 늘리거나 작업을 재시작). 검증 도입 전(v2)에 완료된 문제는 검증 표시 없이 그대로 보인다.

## 8. 검증 상태

### 8.1 테스트 명령 (`bangul-subtitle-windows/`에서 실행)

| 종류 | 명령 |
|---|---|
| Python unittest | `.venv\Scripts\python.exe -B -m unittest discover -s tests -p "test_*.py"` |
| Node 단위 | `tests`에서 `npm test`(검사 파일 목록은 `tests/package.json` 한 곳) |
| 정적 검사 | `.venv\Scripts\python.exe -m ruff check .`(제외 폴더는 `pyproject.toml`. 2026-11-18부터 앱 루트의 모든 `.py`가 대상이다. 그 전에는 로컬 스크립트가 `prepare_gpu.py`를, 모든 곳이 `prepare_ffmpeg.py`를 빠뜨렸다). GitHub CI(`.github/workflows/test.yml`)는 ruff 0.17.3으로 고정해 이것과 Node 단위만 돈다(2026-11-03 고정) |
| 브라우저 | `tests/*.spec.cjs`: Playwright 1.62.1. `tests`에서 `npm install` 후 `npx playwright test --project <design|ui|whitebox|whitebox-frontend|whitebox-batch>`(설정은 `tests/playwright.config.cjs` 하나, 파일 이름으로 하나만 돌릴 수도 있다). spec 이 `tests/support/server.cjs`로 `tests/run_*_browser.py --serve`(합성 데이터 서버)를 띄운다. 서버 작업 폴더는 `.state/test-fixtures/` 아래 새로 만들고 `stopServer`가 지운다(시간 초과로 끝난 검사는 남는다). 브라우저 쪽 공용 준비는 `tests/support/browser.cjs`, 합성 서버 뼈대는 `tests/support/synthetic_server.py`, Python 테스트의 가짜 영상 등록은 `tests/support/store_fixtures.py` |
| 실제 모델 통합(수동) | `tests`에서 `BANGUL_TEST_PYTHON=../.venv/Scripts/python.exe node integration_real.cjs <원본 영상> <저장소 밖 작업 폴더>`. 실제 진입점(`run_windows.py --serve`)과 Whisper·Harrier·Qwen으로 전체 처리, 자막만 생성, 일시중지·재시작, 구간 다시 인식, Small·Medium, 파형 미리 만들기, 작업 중단을 확인한다. 약 15~20분이고, 도는 동안 덮개를 닫거나 대기 모드에 들어가면 시간 초과로 실패한다 |

브라우저 검사 실행 조건:
- `BANGUL_TEST_PYTHON`을 앱 `.venv`의 python으로 지정한다.
- MP4 검사에는 libass가 있는 FFmpeg 경로를 `SUBTITLE_FFMPEG`로 지정한다.
- 검사 결과는 `.state/` 아래에 저장되며 Git에서 제외된다.
- 클릭 직후 색·위치를 읽는 spec은 `tests/support/still-transitions.cjs`로 CSS transition만 끈다(animation은 그대로). 앱이 동작 줄이기에서도 전환을 끄지 않게 되어(6장 'UI 모션과 동작 줄이기') `reducedMotion: 'reduce'`만으로는 끝 값을 읽을 수 없기 때문이다. 전환 자체는 `theme-polish`(해달 손잡이)와 `stage-slider-geometry`의 'still glides under reduced motion'이 동작 줄이기 조건에서 확인한다.
- 실제 영상 인식·목차·요약이 도는 동안에는 돌리지 않는다. CPU가 차면 `browser.close()`가 수십 초로 늘고 검사 전체가 느려져 시간 초과로 실패한다(8.2 2026-11-04 측정).

### 8.2 최근 결과
- **관측 (2026-12-10, Cohere 별도 프로세스, 5.2, 이 PC):** 아래 2026-12-09 항목의 '해제 뒤 메모리가 남는다'를 고친 뒤 다시 쟀다.
  - 메모리: Worker로 Cohere를 올려 120초 인식 → `_drop_speech_model` 후 부모 커밋 0.60GB, 자식 프로세스 0개(올린 동안 자식 13.6~14.0GB). 실제 서버 기본 생성 범위(문제 생성까지) 3분 영상에서 자막 단계가 끝나는 순간 시스템 커밋이 31.2GB → 18.4GB로 떨어졌고, 목차·제목·요약·문제 단계는 약 23GB에서 돌았다(고치기 전 같은 단계 32~33GB). 이어 돈 turbo 작업도 최대 24.5GB(전 32.7GB).
  - 속도: 같은 120초를 같은 프로세스(`CohereEngine` 직접)와 자식 프로세스로 번갈아 두 쌍: 49.5 / 74.2초, 70.2 / 67.5초. 이 노트북은 실행마다 50~106초로 흔들려 일관된 차이를 보지 못했다. 로드는 약 20~32초(spawn 자식의 torch·transformers import 포함).
  - 검사: Python 880건 통과(건너뜀 2, 새 검사: 자식과 주고받는 규칙·오류 종류와 상태 코드 보존·두 번 unload·죽은 자식·로드 실패·실제 spawn 1회, Worker가 CPU Cohere도 unload하고 죽은 자식은 다시 올림), ruff 통과, 실제 영상 통합 검사 75/75 통과(코드 변경 뒤 다시 실행), 기본 생성 범위 Cohere·turbo 둘 다 완료·서버 기록 예외 없음. 이번 실행은 다른 앱이 커밋 16.5GB를 쓰는 중이라 단계 시간이 앞 실행보다 길었다(Cohere 자막 170초).
  - 미확인: Linux에서 spawn 자식·메모리 반환, GPU 자식 프로세스.
- **관측 (2026-12-10, 다른 Windows PC 실행 실패):** `git pull` 뒤 실행 bat가 `'ment.py'`, `'를'` 같은 주석 조각을 명령으로 실행하고, 전용 Python 받기가 curl 오류 35(`CRYPT_E_NO_REVOCATION_CHECK`)로 실패했다.
  - 조각 실행: 원인 미확인. 그 PC의 bat는 CRLF였고(`git ls-files --eol` → `w/crlf`) 시스템 코드 페이지도 이 PC와 같은 949라 줄바꿈·코드 페이지 차이는 아니다. 같은 PC에서 다시 실행하자 설치가 정상으로 진행됐다(사용자 관측). 이 PC에서 `.venv`·`tools/python`이 없는 새 복사본으로 `방울자막 실행.bat` → `start_windows.bat` → `setup_windows.bat` 전체를 돌려도 조각 오류는 나지 않았다(LF로 바꾸면 같은 종류의 오류가 난다). 가설: cmd는 bat를 실행하며 디스크에서 줄을 이어 읽으므로, 실행 중에 `git pull` 등으로 bat가 바뀌면 바뀐 파일의 엉뚱한 위치를 읽는다. 확인하지 않았다.
  - 같이 고친 것: bat가 다른 bat를 `call setup_windows.bat`처럼 이름만으로 부르면, 현재 폴더에서 프로그램을 찾지 않게 한 환경(`NoDefaultCurrentDirectoryInExePath`, 이 개발 세션에서 관측)에서는 '인식할 수 없는 명령'으로 실패한다. `call "%~dp0setup_windows.bat"`처럼 자기 폴더 경로로 부르게 바꿨다(start_windows·download_models·prepare_analysis).
  - curl: 위 3.1 '전용 Python'의 `--ssl-no-revoke` 재시도를 넣었다. 이 PC에서 받을 수 없는 주소로 두 시도와 실패 안내가 차례로 나오는 것만 확인했고, 실제 폐기 확인 실패 환경에서는 돌려 보지 않았다.
- **관측 (2026-12-09, Cohere Transcribe 도입·Whisper Small·Medium 삭제, 5.2, 이 PC i7-1360P·RAM 15.7GB·CPU):**
  - 0단계 실측(구현 전, 같은 KOCW 마케팅 강의, 저장소 밖 측정 스크립트): 위 5.2의 속도·메모리·낱말 시각 비교. 판정 기준 중 단어 계약(엄격, 미정렬 낱말 0·정렬 오류 0)·출력 잘림 없음(창 최대 126토큰)·시각(중앙값 ≤ 0.2초, 1초 초과 ≤ 2%)·RTF·Harrier 불변(transformers 5.20.2 → 5.27.0, 100문장 코사인 최솟값 1.0, 목차 창 신호 동일)·깨끗한 venv 설치는 통과, 메모리(최대 커밋 14.2GB > 기준 12GB)는 미달이며 사용자가 진행을 결정했다. CER은 사람이 고친 자막이 없어 실행하지 않았다.
  - 실제 모델·앱 코드 경로: `models/cohere`를 `HF_HUB_OFFLINE=1`로 `Worker.load_model('cohere')`가 열었다(CPU float32, 로드 28.6초). 강의 앞 120초를 임시 작업 폴더의 `CohereCheckpoints`로 인식하며 2번째 창 뒤에 정지 → 다시 열어 재개했다: 창 6개(13.7~19.3초), 정지 위치 34.6초(창 끝), 재개 뒤 앞서 저장한 3줄은 그대로, 상태 `eof`, 자막 23줄 모두 단어 시각 있음, '낱말을 이은 글 = 줄 글' 계약과 시작 시각 순서 유지, 인식 71.5초. 구간 다시 인식 모양(`CohereASR.transcribe`)으로 60초도 9줄·66낱말로 인식했다.
    - 이 실행이 찾은 결함(수정): `align_word_timestamps`에 넘기는 `alignment_logits`는 텐서 묶음(`CohereAsrV2AlignmentLogits`)인데 코드가 `.float()`를 불러 실제 모델에서는 첫 창부터 AttributeError가 났다. 가짜 모델 단위 테스트로는 드러나지 않았다. processor가 이미 float32·CPU로 바꾸므로 변환을 뺐다.
    - 첫 앱 경로 실행은 사용자의 다른 Cohere 실험 커널과 메모리를 나눠 느렸다(로드 28.6초). 다른 큰 프로세스가 없을 때 다시 재면 같은 120초가 로드 17~20초, 인식 44~50초(RTF 약 0.37~0.42, 4회)였다.
  - 자동 검사: Python 876건 통과(건너뜀 2), Node 단위 12건, Playwright whitebox-frontend 66·whitebox 17·design 22·ui·whitebox-batch 7건 통과. whitebox의 장 목차 검사 1건이 한 번 합성 서버 시작 실패(빈 로그)로 떨어졌고 다시 돌려 통과했다.
    - 새 검사: `test_cohere_asr.py`(원문 보존·미정렬·길이 0 낱말, 창 나누기·조용한 지점, 창 단위 정지·재개, 재개 위치 검증, 매니페스트·필수 파일, 구간 다시 인식 모양), `test_turbo_frozen.py`(turbo 체크포인트 재료가 도입 전과 같음), 다운로드 하위 폴더·옛 폴더 정리, Cohere GPU 예열 실패 → CPU 폴백·unload.
    - 화면: `web_design.spec.cjs`가 7개 창 크기 × 라이트·다크에서 모델 칩 42개 항목을 검사했다. 마지막 실행(여백 수정 뒤) 측정: 1440·720·390은 두 칩 모두 한 줄 36px, 1366·1024(768·600)·800은 두 칩 모두 두 줄 43px이고, 모든 크기에서 두 칩의 높이·윗선·폭이 같고 글자 넘침·가로 스크롤이 없다. 1920은 검사 밖의 임시 측정(한 줄 36px)이다. 한 줄 여부는 이 PC 글꼴(Pretendard) 기준이며 1440에서 여유가 약 1.4px라, 다른 글꼴로 대체되면 두 줄이 될 수 있다(그때도 두 칩이 같이 늘어난다). 처음에는 1440에서도 굵게 선택된 `Cohere Transcribe`(104.6px)가 칩 안쪽 102px를 넘어 두 줄이었고, 좌우 여백을 5px → 3px로 줄였다. `whitebox-upload`가 시작 요청 본문의 `model`이 마지막으로 고른 버튼과 같은지 본다.
  - 실행 bat 순서(이 PC, bat 대신 같은 명령을 차례로): `windows_environment.py --check` 0, `download_models.py --prune-retired`로 실제 `models/small`·`models/medium` 삭제 0, `--check` 0, `prepare_analysis.py --check` 0, `prepare_gpu.py --check` 0, `bash -n start_linux.sh` 0.
  - 실제 영상 통합 검사(`tests/integration_real.cjs`, 같은 강의 0~12분을 조각으로): 75/75 통과. 기본 모델 Cohere로 3분 영상 전체 처리(자막 → 목차 → 제목 → 요약, 308.7초), 자막만 생성, 묶음 일시중지 → 서버 재시작 → 이어 하기, Cohere·turbo 구간 다시 인식, OpenAI Whisper(turbo) 처리, 파형, 작업 중단, 서버 기록 예외 없음.
  - 기본 생성 범위(문제 생성까지) 3분 영상(저장소 밖 임시 스크립트, 같은 서버에서 Cohere → turbo 순서): 둘 다 끝까지 완료, 서버 기록 예외 없음. 단계 초(Cohere / turbo): 음성 준비 24.9 / 7.6, 자막 84.2 / 78.9, 목차 6.0 / 6.3, 제목 122 / 157, 요약 27 / 48, 문제 618 / 602. turbo 실행 때도 앞선 Cohere가 남긴 메모리(아래)가 그대로 있어 깨끗한 비교는 아니다.
  - **메모리가 해제 뒤에도 프로세스에 남는다(Windows CPU, 측정):** `_drop_speech_model`(Cohere는 `unload()`까지) 뒤 살아 있는 텐서는 0개인데 서버 프로세스의 커밋(private) 13.5~14GB·작업 집합 약 8.4GB가 그대로였다. PyTorch Windows 빌드의 할당기(mimalloc)가 해제한 메모리를 OS에 돌려주지 않기 때문이다(작은 `torch.empty` 4GB도 해제 뒤 그대로). 그래서 Cohere 작업 뒤의 목차·요약·문제(llama-server)와 그 뒤 turbo 작업도 이 메모리를 안은 채 돈다. 위 기본 범위 실행 중 시스템 커밋 최대 33.3GB / 한도 33.7~34.7GB(실행 전 다른 앱으로 13.8GB), 사용 가능 물리 메모리 최소 0.17GB였다. 서버를 다시 시작해야 돌아온다.
    - 버린 우회: `MIMALLOC_PURGE_DELAY=0` + `HF_DEACTIVATE_ASYNC_LOAD=1`이면 해제 뒤 1.5GB로 돌아오지만 인식이 65~75% 느려졌다(120초 인식 49초 → 82~86초). 지연 100·1000ms는 속도는 같고 돌려주지 않았다. `mi_collect`는 `c10.dll`이 내보내지 않는다. 그래서 Cohere를 별도 프로세스에서 돌리도록 바꿨다(아래 '관측 (2026-12-09, Cohere 별도 프로세스)').
    - Linux(glibc)에서의 동작은 재지 않았다(미확인).
  - 미실행: `방울자막 실행.bat` 자체를 새 PC에서 처음부터, GPU, Rocky, CER 비교.
- **관측 (2026-12-01, 자막 파일 등록, 5.6):**
  - 검사: 새 `tests/test_subtitle_import.py` 7건(SRT 태그·여러 줄·빈 자막, VTT 머리·NOTE·짧은 시각, SMI CP949·첫 Class·`&nbsp;`·마지막 3초, BOM·UTF-16, 겹침 자르기·같은 시각 합치기·중복, 자막 없음·인코딩 오류 거부)과 `tests/test_subtitle_upload.py` 4건(인식 모델 파일 없이 시작해 모델을 올리지 않고 자막을 다시 나누지 않고 저장, 목차 구성 범위면 목차 요청 등록, 같은 이름 영상·음성이 있으면 자막 제외(이미 등록된 영상 포함), 재생·파형 409, 일괄 MP4 제외, 작업 초기화로 자막 파일 삭제). `test_supported_extension_lists_agree`는 미디어 목록과 '미디어 + 자막' 목록을 나눠 검사한다. Python unittest 856건 통과(건너뜀 3), ruff 통과(바꾼 파일), Node 단위 12건 통과. Playwright `whitebox-frontend`·`ui` 69건 중 68건 통과, 실패한 `history dialog`(라이트) 1건은 Python 전체 검사와 동시에 돌던 때였고 따로 다시 돌리자 양 테마 통과했다. `MP4 render polling…` 검사에 자막 작업(MP4 끔·안내 문구·플레이어 칸 숨김·처리 현황 앞 두 줄 숨김)을 더했다.
  - 실제 실행(이 PC, CPU, Qwen3.5-4B·Harrier, 저장소 밖 격리 작업 폴더): 기존 작업 DB의 강의 자막을 읽기 전용으로 뽑아 마케팅 강의 SRT(UTF-8, 350줄)와 서양철학 강의 SMI(CP949, 416줄)를 만들어 한 묶음으로 올렸다. 줄 수가 그대로 등록됐고(길이 1,498.6초·1,850.56초), 화면은 모델·분할 방식이 꺼진 채 '2개 · 자막 파일 · 음성 인식 없이 목차 구성부터 처리합니다.'로 시작할 수 있었다. 생성 범위 내용 요약으로 시작하자 처리 현황이 목차 구성부터 보였고, 두 영상 모두 목차·전체 요약까지 완료했다(1,895초). 목차는 5개·6개, 단계 시간은 목차 구성 58·60초, 제목·구간 요약 633·1,027초, 전체 요약 55·69초. 문구만 고친 저장 뒤 목차는 '준비됨' 그대로였고, 마지막 자막 뒤(여유 10초 안)에 자막을 더한 구조 저장은 받아들여져 목차가 '갱신 필요'가 됐다(영상과 같은 규칙). SRT 다운로드 이름은 `마케팅의_정의_ko.srt`, 화면은 원본·파형을 요청하지 않았다. 목차 내용의 사람 평가와 문제 생성 범위는 실행하지 않았다.
- **관측 (2026-11-19, 이 PC에서 nginx 앞단 리허설, 3.1):** 임대 GPU 서버는 반납했고 작업은 개발 PC(CPU)로 돌아왔다. 내부망 공개 전 구성을 확인하려고 nginx 1.30.7 Windows판(nginx.org, 공식 키 서명 확인)을 저장소 밖 `C:\bangul-nginx`에 두고 `nginx(8443 HTTPS, auth_basic) → 실제 실행기 run_windows.py로 띄운 앱(127.0.0.1:8000)`으로 시험했다.
  - 코드 변경: Windows 실행기가 `SUBTITLE_ALLOWED_HOSTS`를 항상 이 PC 주소로 덮어써 프록시 뒤에서는 모든 요청이 400이었다. 모델 경로처럼 운영자 값을 남기도록(`setdefault`) 바꾸고 `tests/test_cpu_configuration.py`에 기본값·운영자 값 테스트를 더했다.
  - 통과(`https://127.0.0.1:8443` 경유): 비밀번호 없음·틀림 401, http 8080 → https 301, 화면 200·정적 JS `text/javascript`, `/api/config` 토큰, 다른 사이트 Origin 403, 토큰 없는 쓰기 403, 정상 쓰기는 앱까지 닿음(없는 묶음 404), `/api/server/shutdown` nginx 403, 위조 Host 400, 앱 보안 헤더(CSP·nosniff·no-referrer·no-store) 유지, SSE가 약 1초 간격으로 바로 도착, 원본 영상 Range 206, 30MB 업로드 본문이 앱까지 도달(확장자 거부, 묶음 생성 없음). 앱에 직접 `X-Forwarded-For: 10.10.10.161`로 종료를 보내면 앱이 403(nginx 차단이 뚫려도 막힌다).
  - 검사: Python unittest 844건 통과(건너뜀 2), ruff 통과(바꾼 두 파일).
  - 미실행: 다른 기기에서 LAN 주소(`10.10.10.161:8443`) 접속 — Windows 방화벽이 nginx 수신을 막아 연결 시간 초과(방화벽 허용은 사용자가 한다). 실제 영상 업로드·처리 전체, 큰 파일(GB) 업로드·ZIP 다운로드, 브라우저 화면 조작, Rocky Linux nginx.
- **관측 (2026-11-17, GPU 서버 터널에서 영상 3개 동시 업로드가 끊김):** 사용자가 공개 터널 화면에서 영상 3개를 한 번에 올리자 '전송 연결이 끊겼습니다'가 떴다. 화면은 고른 영상을 모두 한 multipart 요청(`POST /api/uploads`)에 담아 보낸다(앱 한도: 파일당 2GB, 요청당 8GB).
  - 원인: cloudflared quick tunnel(trycloudflare) 앞단의 요청 본문 한도. 서버에서 같은 터널로 크기별 요청을 보냈다: 90·120·450MB는 앱까지 닿았고(토큰 없는 요청이라 앱의 403), 520·700MB는 약 0.85MB를 보낸 뒤 Cloudflare가 413 `Payload Too Large`로 끊었다. 한도는 약 500MB다. 앞서 터널로 성공한 업로드는 384MB(2개)·224MB(1개)였다. 강의 영상 3개(각 약 200MB)는 한도를 넘는다. 앱·GPU와는 상관없다.
  - 조치(사용자 선택, 코드 변경 없음): 터널 대신 vast 공개 포트로 앱을 직접 연다. 앱을 `0.0.0.0:10100`(vast 외부 포트 55253)에 띄우고 `SUBTITLE_ALLOWED_HOSTS`에 서버 공인 IP를 더했다. 주소는 `http://<공인 IP>:55253`이며 HTTPS가 아니다. 외부 접속은 앱에 실제 공인 IP로 보여 '서버 종료'는 계속 막히고, 앱에 로그인이 없어 주소를 아는 누구나 쓸 수 있다. 같은 서버의 Jupyter는 토큰 없이 403이다. 인스턴스를 다시 켜면 외부 포트가 바뀔 수 있고, 앱이 `/dev/shm`(메모리)에 있어 앱·DB·작업 파일이 사라진다.
  - 검증: 같은 공개 포트로 약 261MB 영상 3개(합계 782MB)를 한 요청으로 보내 200, 3개 모두 초안 작업에 등록됐다(서버에서 공인 주소로 보낸 요청, 7.8초). 시험 작업은 영구 삭제했다. 미실행: 사용자 PC 브라우저에서의 3개 업로드, 영상 하나가 500MB를 넘을 때 터널용 조각 전송(필요하면 별도 작업).
- **관측 (2026-11-17, GPU 서버 사용자 결과의 요약·문제 문제 분석과 수정):** 사용자가 공개 터널로 영상 2개(정수장 슬러지 1·2차시)를 올려 보고했다: 전체 요약이 길다, 목차별 요약이 길고 생성되다 잘렸다, 문제 해설 영역이 넓다, '배출수에 포함되지 않는 것' 문제의 정답이 반대로 보인다, 여러 영상을 올리자 '분석 출력이 길이 제한에 도달' 오류로 멈췄다. 사용자 지시는 'GPU에서만 생기는지 코드 문제인지부터 가르고 모두 고치기'였다.
  - 판단 방법: 서버 DB를 읽기 전용으로 읽고, 이 PC(CPU)의 작업 DB 사본과 같은 지표를 비교했다. 목차 실패는 같은 요청 본문을 GPU·CPU에 그대로 다시 보냈다.
  - 결과(모두 코드·프롬프트 문제, GPU 전용 아님):
    - 목차별 요약: 서버 151/300/300/300자. 서버가 300자에서 글자로 잘랐다(`summary[:300]`). 이 PC CPU 결과도 104개 중 85개가 지시(150자)를 넘었고 9개가 300자에서 잘렸다. → 7.1 6번 '구간 요약 길이'.
    - 전체 요약: 서버 890자. 이 PC CPU 31건 중 26건이 350자 초과(최대 1,075자). → 7.2 '길이'.
    - 부정형 문제: 서버 12문항 중 2개, 이 PC 21문항 중 2개. → 7.3 '부정형 문제 제외'.
    - 근거 자막 영역: 서버 최대 1,289자, 이 PC 최대 1,012자. → 7.3 '화면'.
    - **목차 실패 원인:** 2차시 영상(`OUTPUT_TRUNCATED`, 목차 계획 단계)과 앞의 관절1 영상이 같은 원인이다. 관절1의 기록된 PLAN 요청(프롬프트 2,982토큰, seed 42, temperature 0.2)을 서버의 같은 llama.cpp b11789·Qwen3.5-4B Q4_K_M에 앱과 따로 띄운 포트로 다시 보냈다: GPU(`-ngl 99`) 1,500토큰 `finish_reason=length`(10.5초), CPU(`-ngl 0`, 16스레드) 1,500토큰 `length`(173.9초). `anchor_text`에 `maxLength` 100을 걸자 GPU·CPU 모두 137토큰에서 `stop`(1.4초·17.7초)이고 인용 2개(100·97자)도 같았다. → 7.1 4번, 5번. 이 PC의 지난 실행에 이 실패가 없던 것은 영상이 달라서로 본다(같은 요청이면 장치와 상관없이 같은 폭주).
  - 검사: Python unittest 842건 통과(건너뜀 2. 새 검사: 긴 인용 매칭·스키마 상한, 문장 단위 자르기, 부정형 재생성·제외·원래 모델 재생성·문구 판별), ruff 통과, Playwright `whitebox-frontend` 문제 패널(3줄 접기·펼치기·키보드·짧은 근거는 버튼 없음, 라이트·다크). 같은 실행에서 '출력 단계 변경' 검사가 다크에서 실패했는데, 실제 서버 SSE가 1초마다 'stopped'를 보내 흉내 낸 완료 응답을 약 50ms 만에 덮는 검사 쪽 경합이었다(상태 기록으로 확인). 검사가 흉내 내는 동안 SSE를 닫게 고쳐 라이트·다크 통과. 문제 패널 검사도 전체 실행에서만 다크로 실패했는데(앞 검사들과 묶어 재현), 화면에만 켠 `make_questions`를 실제 SSE가 덮어 `문제` 버튼이 다시 꺼진 같은 종류의 경합이라 같은 방법으로 고쳤다. `whitebox-frontend` 전체 66건은 이 수정 전 실행에서 65건 통과·이 1건 실패였고, 수정 뒤에는 재현 묶음(8건)만 다시 돌려 통과했다.
  - 고친 코드로 서버 재실행(GPU, 문제 어댑터 E010 켬): 사용자 영상 2개는 사용자가 휴지통으로 옮겨 다시 돌리지 않았다. 대신 같은 폭주가 재현됐던 관절1(약 26분)을 새 묶음으로 문제 생성까지 처리했다(서버 안 API, 앱 그대로).
    - 1차(부정형은 다시 만들고 남으면 제외): 전체 123초, 목차 실패 없음(구간 4개), 구간 요약 140·98·149·104자(모두 문장 끝), 전체 요약 322자 4문장, 문항 12개 중 부정형 4개가 다시 만들어도 남아 빠져 8개, 문제 생성 35.1초.
    - 2차(어댑터에서 부정형이 남으면 원래 모델로 한 번 더, 7.3 3단): 전체 121초, 요약은 1차와 같음(같은 시드), 문항 10개(목차별 2·2·3·3), 남은 부정형 0, 뺀 부정형 2, 원래 모델로 다시 만든 목차 3개, 문제 생성 47.2초(+12초), 확인 필요 3개(`multiple_answers` 2·`evidence_mismatch` 1), 근거 자막 최대 1,870자(화면은 3줄로 접힘). GPU 메모리 최대 3,689MiB.
    - 판단: 요약 길이와 목차 폭주는 해결됐다. 부정형은 화면에 남지 않지만 목차에 따라 3문항을 못 채울 수 있다(한계로 둔다. 문항 하나만 다시 만드는 방식은 아직 없다).
  - 미실행: 사람 품질 판정, 이 PC(CPU)에서 새 지시문으로 돌린 요약 길이·문제 생성 시간(CPU에서는 원래 모델 재생성 1회가 목차당 수 분을 더할 수 있다), 사용자 영상 2개 재처리.
- **관측 (2026-11-17, 첫 실제 GPU 실행, Linux RTX 4080, 5.5):** 사용자 지시로 vast.ai 서버(Ubuntu 24.04, RTX 4080 16GB, 드라이버 610.43.02, CPU 96코어)에 `ab1d0d8` 앱을 올려 GPU로 띄웠다. 앱·모델·작업 폴더는 `/dev/shm`(실행 금지 마운트라 Python·`.venv`는 디스크), 원래 모델 GGUF와 llama.cpp b11789 CUDA 빌드는 서버에 있던 것을 `SUBTITLE_TEXT_MODEL`·`SUBTITLE_ANALYSIS_RUNTIME`·`SUBTITLE_ANALYSIS_GPU_RUNTIME`으로 지정했다. 문제 LoRA는 Git의 `question-lora.gguf`(E010)다.
  - 설치: 처음에는 `prepare_gpu.py`가 '여유 10.9GB, 필요 12GB'로 GPU용 torch를 거부했다. 원인은 고정 12GB에 Linux에서 받지 않는 llama 실행기 몫이 들어 있고, 앱 폴더 디스크를 잰 것이다. 설치 위치 기준 검사로 고친 뒤(3.1 4단계) `torch 2.8.0+cu128`이 175초 만에 설치되고 `cuda True`였다. CPU torch를 바꾼 뒤 `.venv`가 1.56GB → 7.53GB(+5.97GB, torch 1.73GB·nvidia 패키지 4.39GB)로 늘었다.
  - 탐지: `/api/config`의 `worker.device`가 음성 인식·임베딩·llama 모두 `cuda`(이유 없음)였다. Linux에서 `preload_cublas`가 `nvidia-cublas-cu12`를 열었고 `GPU inference: model=turbo compute_type=float16`이 로그에 남았다.
  - 실제 처리(서버 안 API, `KOCW_인제대학교_인체구조와기능_관절1`, 약 26분, Large·문제 생성 범위): 음성 추출 5.8초, 자막 생성 31.2초(실시간의 약 50배), 목차 경계(Harrier) 5.8초, 제목 단계 16.6초. 처리 중 GPU 메모리 최대 3,629MiB(nvidia-smi 0.5초 표본, 다른 프로세스 없음). 오류로 넘어간 CPU 전환은 없었다.
  - 실패: 목차가 '텍스트 분석 출력이 길이 제한에 도달했습니다'(409 `OUTPUT_TRUNCATED`)로 끝나 요약·문제 생성·km101 JSON까지 가지 못했다. 같은 영상으로 세 번(LoRA 끔 포함) 모두 같은 자리에서 실패했다. 서버 사본에만 임시로 넣은 호출 기록으로 보니, 목차 계획(PLAN) 네 번째 청크(약 2,980 프롬프트 토큰)에서 모델이 `anchor_text`에 짧은 기준 문장 대신 자막 원문을 길게 이어 베껴 출력 한도 1,500토큰을 채웠다(`finish_reason=length`). 앞 세 청크는 44~86토큰으로 정상이었다. 같은 요청 본문을 같은 실행 파일 `-ngl 99`로 다시 보내도 같은 출력(10.5초)이었다. CPU(`-ngl 0`)로도 같은 폭주였고 GPU 전용 문제가 아니었다. 원인과 수정은 아래 '목차 실패 원인' 항목에 있다.
  - 공개: 사용자 지시와 승인으로 앱은 `127.0.0.1:8030`에만 열고 cloudflared quick tunnel(trycloudflare)로만 들어오게 했다. 이때 `SUBTITLE_ALLOWED_HOSTS`에 `*.trycloudflare.com`을 더한다. 코드 변경은 필요 없다. uvicorn이 127.0.0.1(cloudflared)에서 온 `X-Forwarded-Proto`·`X-Forwarded-For`를 믿으므로 같은 출처 검사가 https로 맞고, 외부 사용자는 loopback이 아니어서 '서버 종료'가 막힌다. 앱에 로그인이 없어 URL을 아는 누구나 올리고 지우고 받을 수 있다.
  - 검사: `tests/test_prepare_gpu.py` 11건 통과(같은 디스크면 필요량을 합치고 다른 디스크면 따로 보는 새 검사 포함), ruff 통과. 미실행: 전체 unittest, Windows·RTX 50, `start_linux.sh` 전체 흐름(단계를 손으로 따라 함), 요약·문제 생성 단계의 GPU 실행, 브라우저 화면, 100MB 넘는 영상의 터널 업로드.
- **관측 (2026-11-13, NVIDIA GPU 자동 사용·CPU 폴백 추가, 5.5):** 사용자 지시로 R-01을 바꿨다. 개발 PC에는 NVIDIA GPU가 없어(Intel Iris Xe, `nvidia-smi` 없음) CPU 경로와 분기만 확인했다.
  - 확인한 사실: 설치된 `ctranslate2.dll`의 GPU 라이브러리 참조는 `cublas64_12.dll`·`nvcuda.dll`뿐이다. llama.cpp b11789 CPU 빌드의 `--list-devices`는 `(none)`을 찍고 `-ngl`은 `auto`를 받는다. CUDA 압축본 2개의 크기·SHA256은 직접 받아 계산한 값이 GitHub 공개 값과 같다. `torch-2.8.0+cu128` Windows 휠은 3,461,384,651바이트다.
  - 실제 실행(이 PC, CPU): `tests/run_gpu_check.py`가 Small 음성 인식·Harrier 임베딩·Qwen 생성을 앱과 같은 코드로 끝까지 돌렸다(세 엔진 모두 `device=cpu`, 종료 코드 0). `prepare_gpu.py --check`는 0이고 아무것도 받지 않았다.
  - 검사: Python unittest 815건 통과(건너뜀 2. 새 `tests/test_compute_device.py` 21건·`tests/test_prepare_gpu.py` 10건 포함), ruff 통과. `start_windows.bat`을 서버 실행만 뺀 사본으로 돌려, GPU 단계가 GPU 없는 PC에서 아무 출력 없이 지나가는 것과 준비 실패(모의)에도 안내만 하고 서버 실행까지 가는 것을 확인했다. 실제 진입점(`run_windows.py --serve`)으로 띄운 서버의 `/api/config`에 `worker.device`가 세 엔진 모두 CPU와 이유(NVIDIA GPU 없음)로 나왔다.
  - 미실행: NVIDIA GPU에서의 모든 동작(8.4). GPU 설치 단계의 실제 내려받기·pip 설치, 빈 PC에서의 `방울자막 실행.bat` 전체 흐름, 브라우저 검사.
- **관측 (2026-11-13, '자막 생성 타이핑이 안 되고 커서만 깜빡임' 수정):** 사용자 보고: 클라우드 PC에서 `git pull` 뒤 `KOCW_대구가톨릭대학교_마케팅의_정의` 영상을 돌리니 타이핑 칸에 커서만 깜빡였다.
  - 원인: 이 PC의 8000 서버(2026-11-11 시작)의 `/api/batches/{id}` 응답에 `heard_count`·`heard_epoch`가 없었다. 실행기가 떠 있는 서버를 다시 쓰므로 `git pull` 뒤 다시 실행해도 예전 서버가 그대로였고, 화면 파일만 디스크의 새것이라 미리보기 칸만 열렸다. 같은 순서(서버를 켠 채 업데이트 → 다시 실행)면 어느 PC에서나 생긴다.
  - 수정: 실행기의 낡은 서버 교체(3.1), `/api/config`의 `code_version`·`restart_required`·`busy`와 `capabilities.live_preview`(4.4), 화면의 기능 확인·다시 실행 알림·첫 글 전 안내·자동 스크롤 보강(6장).
  - 재현 실행(저장소에 넣지 않은 스크립트, 포트 8790, 복사한 앱 폴더): ① 지금 커밋(HEAD)의 실행기·서버로 띄운 뒤 새 코드로 덮어쓰고(`git pull` 흉내) 다시 실행 → 예전 서버(`code_version` 없음)가 종료되고(그 실행기 종료 코드 0) 새 서버가 다시 실행 10.9초 뒤 응답, 새 서버 `restart_required=false`. ② 새 코드 서버를 띄운 뒤 `backend/app/states.py`를 바꾸면 `restart_required=true`, 다시 실행하면 10.7초 뒤 새 지문의 서버로 바뀜.
  - 실제 영상: 같은 25분 강의 전체를 격리 서버(8772)에 올려 Large(turbo, CPU)로 인식시키며 Chrome headless 로 봤다. 칸은 1초에 열렸고 첫 글이 오기까지 58초 동안 안내 문구가 보였다(단계: 대기 → 모델 준비 → 음성 분석 → 자막 생성). 첫 묶음(5줄 164자) 뒤 한 글자씩 적혀 105초에 400자를 넘었고, 첫 글이 적히자 안내 문구가 숨었다. 콘솔 오류 없음.
  - 자동 스크롤: 실제 인식과 Playwright 를 함께 돌렸을 때 다크 테마 검사 한 번이 '바닥을 따라감'에서 실패했다(바닥과 795px). 부하 없이 8회 반복은 모두 통과했고, CPU 4배 감속에서도 그 검사는 통과해 같은 실패를 다시 만들지는 못했다. 코드에서 찾은 경로(자동 스크롤 뒤 글이 늘어난 다음 scroll 이벤트가 오면 따라가기가 꺼짐)를 막고, 그 상황을 만드는 검사를 넣었다.
  - 검사: Python `test_stale_server`(지문이 내용으로 바뀌고 줄바꿈으로는 안 바뀜, config 의 지문·다시 시작 필요·처리 중, 이 폴더의 한가한 낡은 서버만 토큰으로 종료, 같은 버전·처리 중·다른 폴더·알 수 없음은 유지, 잠금을 기다려 새로 띄움). Playwright: 미리보기 검사에 첫 글 전 안내 표시·숨김과 늦은 scroll 이벤트를 더하고, `server older than the screen files…`(기능 표시 없는 서버면 칸 대신 방울이, 다시 실행 알림)를 양 테마로 추가했다. 늦은 scroll 이벤트 검사는 예전 따라가기 판정(바닥과 24px 안인지 만 봄)으로 되돌리면 양 테마 모두 '바닥과 822px'로 실패한다(실제로 되돌려 확인 후 원복).
  - 전체 검사: 다른 세션이 같은 폴더에서 목차·요약 작업 중이라, `1cdcb35`에 이 변경 파일만 얹은 별도 작업 폴더(git worktree)에서 돌렸다. ruff 통과, Python unittest 779개 통과(건너뜀 3), Node 단위 12개 통과. Playwright 전체 106개 중 96개 통과·10개 실패였는데, 그때 다른 작업(llama-server 등)으로 CPU 사용률이 100%였고 실패는 대부분 시간 초과였다. 실패한 7개 파일을 이 변경과 깨끗한 `1cdcb35` 작업 폴더에서 차례로 다시 돌리니 이 변경 8개 통과·3개 실패, 깨끗한 쪽 9개 통과·2개 실패였다. 둘 다 실패한 `batch downloads review`(양 테마)는 별도 작업 폴더에 FFmpeg(`tools/ffmpeg`, Git 에 없음)가 없어 MP4 버튼이 꺼진 탓이다. 이 변경 쪽만 실패한 `theme.spec`(테마 전환 중 목차·요약 상태 GET 이 잡힘)은 3회 반복 모두 통과했다. 미리보기·예전 서버 검사(`live preview types…`, `server older than the screen files…`)는 전체 실행에서 양 테마 통과했다.
- **관측 (2026-11-12, 처리 중 실시간 미리보기를 넣은 뒤):** 사용자 요청은 '인식되는 대로 한 글자씩 와다다 적히고, 아래로 넘치면 화면도 따라 내려가게, 글자 단위가 불가능하면 글자 단위인 척'이었다.
  - 실제 실행: 이 PC(CPU, GPU 없음)에서 격리 서버(8769)를 띄우고 강의 영상(`KOCW_대구가톨릭대학교_마케팅의_정의`) 60초부터 4분 구간을 Large(turbo)로 인식했다. Chrome headless 관측 스크립트(저장소에 넣지 않음)가 100ms마다 적힌 글자 수를 쟀다. 묶음은 약 11~15초 간격으로 10번 왔고(첫 묶음 15초, 묶음당 약 150자), 완료까지 124~131초였다.
  - 첫 버전(첫 간격 3초 가정): 평균 초당 13.0자로 적혔고, 0.5초 넘게 멈춘 구간은 첫 묶음 직후 한 번(2.2초)이었다. 첫 간격을 '칸을 연 뒤 첫 글까지 걸린 시간'으로 바꾼 뒤 다시 돌리니 평균 초당 13.3자, 첫 글(15.4초)부터 완료까지 0.5초 넘게 멈춘 구간이 없었다. 완료 때 적힌 글자는 받은 1,567자 중 약 1,456자로, 화면은 약 한 묶음 뒤를 따라간다(완료되면 최종 자막 행으로 바뀐다). 콘솔 오류 없음.
  - 검사: Python `test_checkpoint_transcribe_paths`(단어 있는 글만 미리보기, 재개 시 raw 꼬리), `test_whitebox_core_worker`(최근 60줄·전체 줄 수·새 실행 초기화·처리 중일 때만 전송, 가짜 모델 경로). Node `test_frontend_values.cjs`(인식이 빠르면 빨리 적음, 최소 속도, 0.8·2·12초 간격 묶음 20개를 흉내 내도 묶음 사이에 바닥나지 않음). Playwright `live preview types recognized text…` 양 테마(한 글자씩 늘어나 보낸 글과 같아짐, 오른쪽 WebP, 다시 그려도 같은 칸·글 유지, 넘치면 바닥 따라감, 위로 올리면 멈춤, 375px에서 위아래 쌓기, 완료 시 자막 행), 3회 반복 6/6 통과.
  - 전체 검사: ruff 통과, Python unittest 774개 통과(건너뜀 2), Node 단위 12개 통과, Playwright 전체 104개 통과.
  - 한계: GPU PC에서의 속도는 측정하지 않았다(묶음 간격이 짧아 더 빨리 적히는 것은 Node 흉내 검사로만 확인). 미리보기는 최종 자막과 문장 나눔이 다를 수 있다.
- **관측 (2026-11-11, FFmpeg 자동 설치를 넣은 뒤):** 사용자 지시는 '개발을 모르는 사람도 설치만으로 자막 삽입 MP4를 받을 수 있게, Rocky Linux에서도'였다.
  - 고정 빌드 확인: Windows 압축본 SHA256이 GitHub 공개값과 같다(`60f46726…`). Linux 압축본(`28268bf4…`)과 글꼴(`6bcb2a07…`)은 받은 파일로 고정했다. 두 실행 파일의 빌드 설정 문자열에 `--enable-libass --enable-fontconfig --enable-libx264`가 있고, Linux 실행 파일은 동적 링커 경로가 없는 정적 빌드다. OTF 안의 글꼴 이름은 `Noto Sans CJK KR`이다. 받은 Windows `ffmpeg.exe -filters`에 `subtitles`·`ass`(libass)가 있다(사용자 승인 후 실행).
  - 실제 받기: 이 PC의 `tools/ffmpeg`에 Windows용을 받는 데 13초(115MB)가 걸렸고, 다시 `--check`하면 0이다. 임시 폴더에서 `--platform linux`로 받은 결과는 `bin/ffmpeg` 78,714,496바이트와 글꼴 16,433,112바이트, `--check --platform linux`는 0이다.
  - 실행 경로: 진짜 `방울자막 실행.bat` → `start_windows.bat`(모델 확인·서버 실행만 대역)으로 세 경우를 돌렸다. 인터넷 차단(닫힌 프록시)은 5번 재시도 뒤 안내 문구를 보이고 앱 실행으로 넘어간다(31초). 인터넷 연결 상태는 받고 실행(26초), 이미 준비된 상태는 0.8초다. Git Bash에서 bat 일부만 잘라 cmd로 돌리면 기존 단계도 같이 줄이 어긋나 깨져서, 이 방식은 판정에 쓰지 않았다.
  - 실제 렌더: 격리 서버(번들 FFmpeg 자동 인식, `ffmpeg.available=True`)에서 강의 영상 30초를 Large로 처리(34초, 구간 5개)한 뒤 자막 삽입 MP4를 만들었다(2초, H.264 1280×720 + AAC, 30.01초). 13초 화면에 맑은 고딕 한글 자막이 그려졌다.
  - 저장소 검사: 새 `tests/test_prepare_ffmpeg.py` 10개(가짜 압축본으로 Windows·Linux 꺼내기, 압축본 삭제, 손상·버전 변경 시 다시 받기, 해시 불일치 때 실행 파일 없음, `--check` 종료 코드·`SUBTITLE_FFMPEG`, 고정값 형식, 두 실행기의 단계 순서, Linux 글꼴 설정 파일·XML 이스케이프, `ffmpeg_fonts`의 OS 구분). ruff 통과, Python unittest 765개 통과(건너뜀 2), Playwright 전체 102개 통과. FFmpeg가 생기면서 그동안 실패하던 `whitebox-batch` review 양 테마도 통과했다.
  - **미실행:** Rocky Linux 실기(Linux 실행 파일·fontconfig 설정·글꼴로 실제 렌더, `start_linux.sh`의 받기 단계). 이 PC에는 WSL·Linux가 없다.
- **관측 (2026-11-11, 동작 줄이기에서도 UI 모션을 켠 뒤):** 사용자 보고는 '클라우드 PC에서 테마 전환이 딱딱하게 바뀌고 생성 범위 손잡이가 미끄러지지 않는다, 처리 현황 빛은 잘 깜빡인다'였다.
  - 재현: 합성 서버(`run_review_browser.py`)와 Chrome(Playwright `reducedMotion`)으로 테마 스위치를 누르고 40ms 뒤, `setOutputStage(1)` 뒤 90ms에 계산 스타일과 `getAnimations()`를 읽었다. 수정 전 `no-preference`는 테마 전환 transition 178개·해달 손잡이 0.18s·손잡이 `cx` 전환 실행 중이었고, `reduce`는 transition 0개·손잡이 0s·`cx`가 바로 끝 값(`calc(0% + 13px)`)이었다. 수정 뒤 `reduce`도 transition 175개·0.18s·`cx` 전환 실행 중(중간값 `calc(40.8466% + 2.37988px)`)으로 `no-preference`와 같다. 처리 현황 빛은 2026-11-02부터 reduce 예외가 없어 그 PC에서도 깜빡였다. 그래서 원인을 동작 줄이기 예외 규칙으로 보았다.
  - 구분: GPU 없는 원격 데스크톱의 낮은 화면 갱신률이라면 전환이 끊겨 보일 뿐 '딱' 바뀌지는 않는다. 보고처럼 전환이 아예 없던 증상은 reduce 재현과 같다. 그 PC의 실제 Windows 설정과 고친 뒤 화면은 확인하지 못했다. 고친 뒤에도 딱 바뀌면 Console에서 `getComputedStyle(document.querySelector('.theme-thumb')).transitionDuration`(0.18s여야 함)과 캐시(`?v=20261111-motion`)를 확인한다.
  - 저장소 검사: 기존 spec 8개가 `reducedMotion: 'reduce'`로 전환이 꺼진다는 데 기대어 클릭 직후 색·위치를 읽다가 전환 중간 값을 읽어 실패했다(예: 버튼 배경 `rgb(156, 189, 230)`, 손잡이가 점에서 208px). 검사 전용 `support/still-transitions.cjs`로 transition만 꺼 예전 조건을 되돌렸다. `theme-polish`는 동작 줄이기에서 해달 손잡이 전환이 남는지로 바꾸었고, `stage-slider-geometry`에 동작 줄이기 손잡이·채움 전환 검사를 더했다(수정 전 코드에서는 실행 중 전환이 없어 실패하는 조건). ruff 통과, Node 단위 10 통과, Python unittest 755(건너뜀 3) 통과, Playwright 전체 102개 중 100 통과. 실패 2개는 FFmpeg가 없어 MP4 버튼이 비활성인 기존 `whitebox-batch` review 양 테마다.
  - 이어서(같은 날) 사용자가 처리 중 방울이도 움직이게 하라고 해 `<picture>`의 동작 줄이기 `<source>`를 지웠다. Chrome에서 `reduce`·`no-preference` 모두 `currentSrc`가 `bangwooli-typing.webp`이고 요청도 WebP 하나였다. `whitebox-frontend` 'review rendering…'에 동작 줄이기 컨텍스트에서 WebP를 쓰는지 검사를 더했다(4회 중 첫 회 light 1건 실패, 원인 출력은 못 얻었고 이후 3회 연속 양 테마 통과). Node 단위 10 통과, Playwright 전체 102/102 통과(작업 트리에 다른 세션의 FFmpeg 준비 변경이 함께 있던 상태라 `whitebox-batch`도 통과했다).
- **관측 (2026-11-11, 영상 칸을 영상 비율에 맞춘 뒤):** 사용자 지시는 '영상 크기는 그대로, 칸만 영상에 딱 맞게, 화면 크기·실행 환경을 모두 고려해 철저히 검증'이었다.
  - 방법: 격리 서버(별도 작업 폴더·8767 포트, 모델 없음)에 H.264 테스트 영상 9개(16:9 1920·1280, 4:3, 21:9, 1:1, 9:16, 16:10, 비정사각 화소 720×480 SAR 32:27, 회전 메타데이터 1280×720 → 세로)와 실제 강의 영상(1280×720)·MP3를 올렸다. 테스트 영상은 테두리 4%를 빨강, 안쪽을 초록으로 칠했다. 일회성 Playwright 스크립트(저장소에 넣지 않음)로 창 19개(2560×1440~360×640, 1100·761·760 경계, 1024×480 낮은 창) × 배율 1·1.25·1.5·2에서 영상마다 쟀다.
  - 기준: ① 칸 폭이 예전에 영상이 보이던 폭 min(clamp(300px,36%,520px), clamp(150px,24vh,220px) × 비율)과 1px 안 ② 칸 높이 = 폭 ÷ 영상 비율(1px 안) ③ `.review-media` = `<video>` 상자 ④ 플레이어 밖으로 넘치지 않음 ⑤ 스크린숏에서 칸 가장자리 띠에 검은 픽셀이 없고 빨강 테두리 두께가 기대값(폭·높이의 4%)과 같음(소수 배율의 섞인 경계 1픽셀 허용) ⑥ 페이지 오류 없음.
  - 결과: Chrome 156(설치본) 836회, Playwright Chromium 151(배율 1·1.5) 418회에서 ①~④·⑥은 모두 통과했다. ⑤는 각각 2회(360×640·150%의 16:9 두 영상, 오른쪽 테두리 0)가 걸렸는데, 같은 화면의 픽셀 행을 직접 보니 빨강 16장치 픽셀(기대 16.4) 뒤에 배경과 섞인 회색 1픽셀이었다. 즉 캡처 영역을 정수 CSS 픽셀로 깎을 때 소수 배율에서 생긴 측정 오차이고 검은 여백은 아니다. 회전 영상은 `videoWidth` 720×1280, 비정사각 화소 영상은 853×480으로 브라우저가 화면 크기를 주어 칸이 맞았다. MP3는 16:9 칸(1920 창에서 391×220)이다. 1024×480처럼 낮은 창은 플레이어 칸이 약 100px 스크롤 영역이라(기존 설계) 영상 위아래가 가려져 보이며, 그 36회(Chromium 18회)는 위아래 테두리 검사를 뺐다.
  - 눈으로 본 것: 1920 창에서 강의 영상 칸이 391×220으로 좌우 여백 없이 맞고, 파형 칸이 그만큼 넓어졌다. 4:3·9:16·375px 한 칸 배치도 칸이 영상에 붙는다. 9:16 칸(약 124px 폭)에서는 Chrome 기본 컨트롤이 전체 화면 버튼을 ⋮ 메뉴 안으로 접는다.
  - 저장소 검사: `whitebox-frontend` 'MP4 render polling…'에 칸 비율 검사(16:9·4:3·9:16·모름, 예전 표시 폭과 같음)를 더했다. 수정 전 코드(HEAD 임시 워크트리)에서는 칸 비율 1.60 ≠ 1.78로 실패하고, 수정 후 양 테마 통과했다. Python unittest 755개 통과(건너뜀 3), Node 단위 10 통과, Playwright 전체 101개 중 99 통과. 실패 2개는 FFmpeg가 없어 MP4 일괄 버튼이 꺼지는 기존 `whitebox-batch` review 양 테마다.
  - **미실행:** Chrome 94 실기(`aspect-ratio`는 88+, `min()`은 79+, `dvh`는 108+라 `@supports`로 `vh`를 쓴다), Edge, 실제 휴대폰 촬영 영상, 사용자 서버(8000)에서의 확인.
- **관측 (2026-11-11, 처리 중 방울이를 '벌 날갯짓' v3로 바꾼 뒤):** 사용자가 v2는 팔만 빨라서 멀리서 보면 빠른 게 보이지 않는다며 화면의 방울이가 아주 바쁘게, 팔은 벌의 날갯짓처럼 움직이게 하라고 했다. 판단 근거: 애니메이션을 40·120px로 줄였을 때 0.1초 사이에 밝기 차가 24를 넘게 바뀌는 화소 비율(멀리서 보기 지표)을 쟀다. 40px에서 첫 버전 1.4%, v2 0.1%, v3 13.6%이고, 120px에서 3.3%, 0.2%, 15.9%다. v2는 손이 더 빨랐지만 바뀌는 영역이 손 주변에 머물러 작게 보면 첫 버전보다도 덜 움직였다. 그래서 v3는 손 속도 대신 실루엣을 바꾼다: 한 프레임에 손 5개를 날갯짓 길 위에 함께 그리고 가장 진한 손을 매 프레임 옮긴다(초당 25번 퍼덕임), 몸 4Hz 통통 튀기, 0.75·1.75초 '엔터 쾅'(손을 들었다 내려침, 몸 눌림, 노트북 튐, 충격선·키캡), 자막 카드·땀방울·김. 레이어는 v2와 같은 원본이고 새 이미지 생성은 쓰지 않았다. 얼굴·안경·로고는 모양을 바꾸지 않는다. 사양: 360×360, 100프레임, 2000ms, loop 0, 알파 있음, 가장자리 6px 안 알파 최댓값 0, 반복 경계(2초와 0초 프레임) 평균 차 0.26/255. 알파를 무손실로 두면 약 1.86MB여서 색 품질 72·알파 품질 60으로 1,387,812바이트(v2의 약 5배)로 줄이고 라이트·다크 바탕에서 가장자리를 눈으로 확인했다. 정지 PNG는 101,629바이트, 버전은 `64d87014b127`·`aedbd20ff838`이다. 같은 일회성 Playwright 검사 48개를 v3로 돌려 Chrome·Edge 모두 48/48 통과했다(200과 `image/webp`·`image/png`, 1440px 180px·700/375px 120px, 동작 줄이기 전환, WebP 실패 시 PNG 1회, 프록시 접두사). 1440px 라이트·375px 다크 화면에서 자막 카드와 손이 얼굴·안경을 가리지 않았다. 실제 모델 확인: 임시 작업 폴더·8765 포트로 강의 음성 60초(WAV)를 기본 Large로 처리했다. 대기 → 처리 중(v3 WebP, 프레임 변화 확인) → 일시중지 요청·일시중지됨(쉬는 PNG) → 재시작 후 처리 중(v3 WebP) → 완료(구간 14개, 그림 없음)였고, 그림 높이 180과 제목 위치(y=667)는 전환 내내 같았으며 콘솔 오류는 없었다. 저장소 검사(v3): Node 단위 6 통과, Playwright design 21 통과, whitebox-frontend 'review rendering…' 양 테마 통과. 한계: 파일이 커서 첫 표시까지 조금 늦을 수 있다(`?v=`가 같으면 캐시를 쓴다). 동작이 커서 산만할 수 있으며, 동작 줄이기 설정이면 정지 PNG를 쓴다. 제작 스크립트·레이어·검수 자료는 저장소에 넣지 않고 작업 자료 폴더 `bangwooli-busy-v3`에 두었다.
- **관측 (2026-11-11, 처리 중 방울이를 초고속 타이핑 v2로 바꾼 뒤):** 같은 날 넣은 첫 애니메이션(2초·60프레임)을 사용자 요청으로 초고속 v2(2초·120프레임 60fps, 각 손 평균 19Hz, 손 주변 모션 블러)로 덮어쓰고 버전을 `978d45fd5376`·`0727a7ad0c77`로 올렸다. 코드 구조는 그대로다. 아래 일회성 Playwright 검사 48개를 v2로 다시 돌려 Chrome·Edge 모두 48/48 통과했다. 자산은 200과 `image/webp`·`image/png`(271,882·132,876바이트, SHA-256이 자료 manifest와 같음)다. 180px로 찍은 프레임 6장을 눈으로 보니 얼굴·안경·K water 로고는 모든 프레임에서 같고 손 주변만 바뀌었다. 120px(라이트·다크·375px)에서도 가장자리 번짐이 없었다. 실제 모델 확인: 임시 작업 폴더·8765 포트로 앱을 띄워 강의 음성 60초(WAV)를 기본 Large로 처리했다. 대기 → 처리 중(v2 WebP, 프레임 변화 확인) → 일시중지 요청·일시중지됨(쉬는 PNG) → 재시작 후 처리 중(v2 WebP) → 완료(구간 14개, 그림 없음)였다. 그림 높이 180과 제목 위치(y=673)는 전환 내내 같았고 콘솔 오류는 없었다. 저장소 검사(v2): Node 단위 6 통과, Playwright design 21 통과, whitebox-frontend 'review rendering…' 양 테마 통과.
- **관측 (2026-11-11, 처리 중 방울이를 타이핑 애니메이션으로 바꾼 뒤, 첫 버전):** 합성 서버(`run_review_browser.py`)와 Chrome으로 일회성 Playwright 스크립트(저장소에 넣지 않음)를 돌려 48개 확인이 모두 통과했다. 자산 두 개는 200과 `image/webp`·`image/png`(980,670·129,001바이트, SHA-256이 자료 manifest와 같음). 라이트·다크 1440px에서 180px, 700·375px에서 120px 정사각이고 가운데 정렬이며 제목은 그림 아래다. 그림 스크린샷이 170ms 간격으로 바뀌고 한 주기(2초)를 지난 뒤에도 계속 바뀐다. 처리 중 → 일시중지 요청 → 일시중지됨 → 처리 중 → 완료에서 WebP·쉬는 PNG·쉬는 PNG·WebP·그림 없음 순이고, 그림 높이(180)와 제목 위치가 변하지 않는다. 동작 줄이기를 켜고 열면 `currentSrc`가 정지 PNG이고 WebP 요청이 없으며, 표시 중에 끄면 WebP, 다시 켜면 PNG로 바뀐다. WebP 요청을 끊으면 PNG(자연 폭 360)로 바뀌고 요청은 WebP·PNG 각 1회, PNG까지 끊어도 각 1회에서 멈춘다. `SUBTITLE_ROOT_PATH=/proxy` 서버를 접두사를 떼는 프록시(page.route) 뒤에서 열면 `img`·`source` URL이 `/proxy/assets/images/…`이고 그 경로로 받아진다. 콘솔 오류 없음(재그리기를 막으려 일부러 끊은 SSE 요청 제외). 저장소 검사: Node 단위 6 통과, `test_whitebox_core_main`·`test_security_guard` 30 통과, ruff 통과, Playwright design·ui·whitebox-frontend 65개 중 63 통과. 실패 2개는 `generation controls: retry and restart…` 양 테마의 재시작 토스트 대기 시간 초과였고, 그 테스트만 다시 돌리면 2개 모두 통과했다(같은 작업 트리에서 다른 세션이 생성 범위 변경을 진행 중이었다). 뒤이어 이 커밋만 있는 깨끗한 HEAD 워크트리에서 전체 Playwright를 돌리니 84개 중 82 통과였다. 실패 2개는 FFmpeg가 없어 생기는 기존 `whitebox-batch` review 양 테마였고, 작업 트리에서 실패한 'generation controls…'도 통과했다. 같은 첫 버전으로 Edge 48/48과 실제 모델 처리 흐름도 통과했다.
- **관측 (2026-11-11, 생성 범위 손잡이를 SVG로 그려 모든 환경에서 트랙 가운데에 맞춘 뒤):** 사용자 지시는 '손잡이 원이 바 안 정확히 가운데인지 다른 환경·창 크기에서도 검사'였다. 새 Playwright `stage-slider-geometry.spec.cjs`(design 프로젝트)로 쟀다.
  - 방법: 손잡이를 자홍, 트랙을 초록, 둘레를 검정으로 칠하고 스크린숏의 색 비율 무게중심으로 실제 그려진 중심을 장치 픽셀 단위로 잰다. 기준은 손잡이 중심이 트랙 세로 가운데이고, 가로로 트랙 양 끝에서 높이 절반 안쪽 구간의 0·50·100% 자리인지다. 그 밖의 색이 섞이면(다른 요소가 덮음) 실패한다. 허용 오차는 0.35 장치 픽셀이다.
  - 환경 15개: 390@3, 768@2, 1280·1366·1440·1920·2560@1, Windows 배율 125·150·175%, 브라우저 확대 75·90·110·133·200%(CSS 폭 = 창 폭/배율). 각 환경에서 라이트·다크 × 단계 1~3 × 평소·끄는 중(1.2배)을 재므로 모두 180회다.
  - 바꾸기 전(HTML 상자, `left` 계산): 가운데 단계에서 1280@1 0.49, 1366@1 0.51, 150% 0.73 장치 픽셀이 어긋났다. 같은 계산을 독립 페이지로 재면 200%에서 1.0이었다. 원인은 Chrome이 트랙과 손잡이 상자를 각자 장치 픽셀에 맞춰 반올림하는 것이다. 트랙 폭이 소수점이면 진짜 가운데가 x.5인데, 20px 손잡이 중심은 정수 자리에만 온다. `left`를 `transform`이나 `will-change`로 바꿔도 트랙 끝의 반올림이 남았다(실험).
  - 바꾼 뒤(트랙·채움·점·손잡이를 SVG 하나에): 180회 모두 통과했고, 최대 가로 0.10, 세로 0.052 장치 픽셀이다. 두 번 돌려 같은 값이었다. 이 측정은 전역 아이콘 규칙 `svg { stroke: currentColor }`이 트랙·점에 1.6px 테두리를 그리던 것도 잡았다(슬라이더 SVG에서 `stroke: none`으로 끊음). `<base href="/">` 아래 접두사 경로(`/prefix/sub/`)에서도 `url(#stage-slider-gradient)` 참조가 그려지는 것을 따로 확인했다. hover 채움 밝기·끄는 중 고리·그림자가 실제 픽셀에서 바뀌는 것도 확인했다.
  - 함께 고친 검사: `whitebox-frontend` 'output stage slider…'의 채움 그라데이션 검사(`backgroundImage` → 그라데이션 stop 색과 채움 참조), 손잡이 검사(흰색·반지름 10px), 단계 점 선택자(`data-stage`), 회색 영역 검사(요소 class).
  - **미실행:** Chrome 94 실기(SVG 도형 속성 `cx`·`r`·`rx`·`width`를 CSS로 쓰고 `filter: drop-shadow`를 SVG에 쓴다. 검사 브라우저는 Playwright Chromium 151), 실제 모니터 배율 전환 중(창을 다른 배율 모니터로 옮김)의 확인.
- **관측 (2026-11-11, 일시중지 후 생성 범위 변경을 더한 뒤):** 사용자 지시는 '모든 단계에 대해 바꿀 수 있는 시점이면 일시중지 후 바꿀 수 있게, 모든 경로를 철저히 검증'이었다.
  - Python 새 검사 11개는 구현 전 모두 실패(AttributeError·404)했고 구현 후 통과한다.
    - `test_whitebox_core_store`(2개): draft·처리 중·없는 묶음·휴지통 410·그 밖 상태 409·모르는 값, 서비스 없는 묶음의 변경.
    - `test_summary`(1개): 라우트의 묶음 응답과 본문 검증(422).
    - `test_video_workflow`(8개):
      - 끝난 영상에 늘린 단계가 먼저 돈다.
      - 1→3에서 목차·요약이 한 번씩만 등록된다.
      - 줄이기는 시작 전 요청만 취소한다.
      - 시작했거나 끝난 단계, 또는 중간에 멈춘 단계는 줄이기를 거절한다.
      - 1로 줄였다가 다시 늘리면 취소된 요청을 다시 등록한다.
      - 남은 일이 없어지면 묶음을 끝낸다.
      - 실패한 단계는 줄이기를 막지 않는다.
  - 라우트 목록 기준 검사(`test_behavior_baseline`)에는 새 라우트를 범위 밖으로 더했다.
  - Playwright `whitebox-frontend` 'output stage change after pause…'(라이트·다크)가 확인하는 것:
    - 처리 중·일시중지 요청 중 잠금과 툴팁. 이때 클릭·키 조작은 무시된다.
    - 일시중지 확정 뒤 풀림.
    - 2→3(트랙 클릭), 3→1(Home), 1→2(화살표), 2→1·1→3(단계 이름), 3→2(끌기)가 저장되고, 처리 현황 단계 수가 범위와 같다(2·3·4개).
    - 값이 그대로인 조작은 요청하지 않는다.
    - 409 거절 시 알림과 되돌림, 완료 응답 시 알림과 잠금.
    - 새로고침 뒤 서버 값이 복원된다.
    - 늘린 뒤 재시작하면 새 범위로 처리하고 다시 잠긴다.
    - 처리 중 `commitOutputStage`는 요청하지 않는다.
  - 이 검사가 묶음을 처리 중으로 남기면 같은 서버의 다음 검사('generation controls…')가 '앞 작업 대기'에 걸려 전체 실행에서만 실패했다. 끝에 묶음을 완료시키도록 고쳤다.
  - ruff 통과, Python unittest 755개 통과(skipped 3), Node 단위 10개 통과.
  - Playwright 전체 101개 중 97 통과, 실패 4개였다. `whitebox-batch` review 양 테마 2개는 FFmpeg가 없어 MP4 버튼이 꺼진 기존 지점이다. 나머지 2개는 위 순서 문제였다. 고친 뒤 `whitebox-frontend` 전체 56개를 다시 돌려 모두 통과했다. 손잡이를 SVG로 바꾼 뒤에는 design·ui 24개와 새 기하 검사 15개도 통과했다.
  - **미실행:** 실제 모델로 범위를 바꾼 뒤 재시작해 목차·요약까지 처리하는 끝-끝 실행(합성 서버와 단위 검사로만 확인).
- **관측 (2026-11-16, 생성 범위 슬라이더 흰 테두리 수정과 기본 범위 '문제 생성'):** 사용자 보고: 노트북에서는 괜찮은데, 클라우드 PC에서 `git pull` 뒤 생성 범위를 고를 때 바 주변에 흰 테두리가 생겼다. 다시 보니 나오지 않았다. 같은 요청에서 새 작업의 기본 범위를 내용 요약에서 문제 생성으로 바꾸라고 했다.
  - 원인: 키보드용 포커스 링이다. 슬라이더는 `pointerdown`에서 `preventDefault()`를 부르고 직접 `slider.focus()`를 한다. 그래서 마우스로 받은 포커스가 아니라 스크립트 포커스가 된다. Chrome은 스크립트 포커스에 `:focus-visible`을 켤지를 직전 입력 이력으로 정한다. 새로 연 문서에서 아직 아무것도 마우스로 누르지 않았거나 직전 입력이 키보드였으면 켠다. 트랙 링 색 `--color-focus`가 다크 테마에서 #f1f1f1이라 흰 2px 테두리로 보였다. 노트북에서는 그 전에 다른 버튼을 마우스로 눌러 꺼진 상태였고, 클라우드 PC에서는 다시 연 직후 첫 클릭이 슬라이더였던 것으로 본다(사용자 PC에서 직접 재현하지는 않았다). 라이트 테마에서는 파란 링으로 보인다.
  - 재현: Playwright Chromium에서 시작 전 작업을 새로고침하고 첫 클릭으로 단계 이름을 누르면 `#output-stage`가 `:focus-visible`이고, 옛 CSS에서는 트랙 `outline`이 `solid`이며 색이 `--color-focus`였다(라이트·다크 모두). 화면 배율·창 폭과는 무관하다.
  - 배제한 후보: 캐시 섞임은 아니다. `/assets`는 `Cache-Control: no-cache`(매번 서버에 확인), `index.html`은 `no-store`라서 `git pull` 뒤 옛 CSS·새 JS가 섞이지 않는다. 그래도 이번에 바꾼 세 파일의 `?v=`는 올렸다. 다크 테마의 토큰 없는 흰 border·box-shadow, 브라우저 기본 range·radio 스타일도 아니다(슬라이더는 SVG이고 fieldset 테두리는 0).
  - 수정: 마우스로 누를 때 `data-pointer-focus`를 붙이고, 키 입력과 포커스 잃음에서 지운다. CSS는 `.setup .stage-slider:focus-visible:not([data-pointer-focus])`에만 트랙 링을 그린다. 키보드 사용자는 Tab으로 들어오거나 키를 누르면 링을 그대로 본다. `:has()`나 `focus({focusVisible})`(Chrome 94에 없음)는 쓰지 않았다. 기본 범위는 `batchOutputLevel`이 묶음이 없거나 draft면 4를 돌려주게 하고, `index.html` 초기값(`data-value`·`aria-valuenow` 4)과 CSS 초기 `--stage-ratio: 1`, 처리 현황의 기본(`|| 4`)을 맞췄다.
  - 검사: Playwright `whitebox-frontend`에 'output stage slider: a mouse press never draws the focus ring…'를 양 테마로 더했다. 라이트는 125%·1440px, 다크는 150%·700px(한 열 배치)에서 돈다. 새로고침 뒤 첫 클릭(재현 조건 `:focus-visible` 성립을 먼저 확인), 끌기, 키 입력 뒤 포커스를 잃고 다시 누르기에서 링이 없어야 한다. 화살표 키와 키보드 포커스에서는 `--color-focus` 색의 `solid` 링이어야 하고, 시작 요청 `output_stage`는 `questions`여야 한다. CSS 한 줄을 옛 규칙으로 되돌리면 다크에서 `track: solid`로 실패함을 확인한 뒤 원복했다. 기존 'output stage slider…'는 새 작업 기본 4단계·처리 현황 5줄로 고쳤다. `integration_real.cjs` 전체 처리 시나리오는 기본 5단계를 확인한 뒤 '내용 요약'을 골라 예전처럼 요약까지 잰다(실행하지 않음, 문법 검사만).
  - 결과: Playwright `design`·`ui`·`whitebox`·`whitebox-frontend` 106개 중 104개가 통과했다. 실패 2개는 `theme.spec`(테마 전환 중 목차·요약 GET이 잡힘, 위에 기록된 간헐 실패)과 'review rendering…' 라이트(방울이 WebP 대기 5초 초과)였고, 각각 다시 돌리니 통과했다. Python unittest는 Playwright와 동시에 돌린 첫 실행에서 833개 중 1개가 실패했다(이름은 출력에 남지 않음). 단독 재실행에서는 833개 모두 통과했다(건너뜀 2). ruff 통과, Node 단위 12개 통과.
  - **미실행:** 사용자 클라우드 PC·실제 Chrome 94·실제 Windows 125·150% 배율에서 눈으로 보는 확인(Playwright Chromium 배율 흉내만 함). `whitebox-batch`(이번 변경과 무관해 돌리지 않음).
- **관측 (2026-11-11, 생성 범위를 이름 오른쪽 한 줄 배치·파란 그라데이션으로 바꾼 뒤):** 화면(CSS)만 바뀌었다. Playwright 'output stage slider…' 라이트·다크에 세 가지 검사를 더했다. 채움이 `linear-gradient(90deg, #64A8FF, --color-progress, --color-action)`인지, `생성 범위` 이름이 자막 분할 방식 이름과 같은 글꼴·크기·굵기·색이고 트랙 왼쪽 같은 줄(세로 중심 2px 안)에 있으며 트랙이 선택칸과 같은 세로선에서 시작하는지, 2단계에서 트랙 25% 지점은 채움이고 80% 지점은 회색 트랙인지(`elementFromPoint`)다. 바꾸기 전 디자인(HEAD)에서는 그라데이션 검사에서 실패했다. Playwright 전체 84개 중 82 통과, `whitebox-batch` review 양 테마 2 실패는 FFmpeg가 없어 MP4 버튼이 꺼진 기존 지점이다. Python·JS 동작은 바뀌지 않아 unittest·Node 단위·ruff는 다시 돌리지 않았다. 합성 서버 화면을 1440px 라이트·다크로 찍어 두 단계·세 단계 모양을 눈으로 확인했다. **미실행:** 좁은 화면(390px)에서 눈으로 보는 확인(자동 넘침 검사만 함).
- **관측 (2026-11-11, '자막만 생성' 체크박스를 3단계 생성 범위 슬라이더로 바꾼 뒤):** 새 검사는 수정 전 코드에서 모두 실패함을 확인했다. Python 4개는 `test_whitebox_core_store` `skip_summary` 저장, `test_summary` 목차까지만 생성한 영상에 목차 요청만 생기고 요약 POST 409, `test_video_workflow` 영상마다 STT·목차·제목만 돌고 목차 완료로 묶음 완료, `test_media_probe` `output_stage='chapters'` 저장과 `subtitles_only`와 어긋나면 422다. Playwright `whitebox-frontend` 'output stage slider…' 라이트·다크 2개는 트랙 클릭, 키보드(End·Home·화살표, 범위 밖 무시), 손잡이 끌기 중 `data-dragging`과 놓은 뒤 가장 가까운 단계 맞춤(손잡이 중심이 단계 점과 1.5px 안), 단계 이름 클릭, 요청 본문 `output_stage`, 시작 뒤 잠금, 새로고침 복원, 2단계에서 처리 현황 3단계와 `#whole-summary` 숨김을 확인한다. 수정 전 코드에서는 `#output-stage`가 없어 실패했다. `StartBody` 스키마 기준값(`fixtures/behavior_baseline.json`)에는 `output_stage`를 더했다. `web_design`의 체크박스 크기 검사는 슬라이더 트랙 26px·단계 이름 한 줄·사이드바 안쪽 검사로 바꿨다. ruff 통과, Python unittest 744개 통과(skipped 3), Node 단위 10개 통과. Playwright 전체 84개 중 82 통과, `whitebox-batch` review 양 테마 2 실패는 FFmpeg가 없어 MP4 버튼이 꺼진 기존 지점이다. 이 실행 도중 트랙 색과 잠금 모양을 고쳐서 `design`·`ui`·`whitebox`·`whitebox-frontend` 80개를 다시 돌렸고 모두 통과했다. 합성 서버 화면을 1440px 라이트로 찍어 세 단계, 끄는 중, 잠금 모양을 눈으로 확인했다. **미실행:** `integration_real.cjs`(선택자만 슬라이더로 바꿨고 문법 검사만 함), 실제 모델로 목차까지만 생성하는 처리, 다크 테마와 좁은 화면에서 눈으로 보는 확인(자동 검사만 함).
- **관측 (2026-11-11, 실제 강의 음성으로 음성 파일 형식 검증):** 사용자 지시로 저장소의 평가 영상 두 개(`법정공통교육_3_5분.mp4` 30~90초, `KOCW_한양대학교_컴퓨터네트워크_기본1` 앞 10분·120~180초)의 음성을 PyAV로 바꾼 16개 파일을 만들었다. 형식은 MP3(CBR 128k·ID3 태그, ID3 표지 이미지, VBR 22kHz 모노, Xing 헤더 없는 VBR), M4A(AAC 스테레오, 음성 메모형 AAC 48kHz 모노, ALAC), WAV(16비트 44.1kHz, 24비트 48kHz, 8kHz 모노), FLAC(16비트, 24비트), OGG(Vorbis, Opus 2개), 10분 MP3다. 원본 MP4와 함께 사용자 서버와 분리한 검증 서버(포트 8766, 임시 작업 폴더)에 올려 실제 Large(`turbo`, CPU 16스레드, 자막만 생성)로 처리했다. 인터넷에서 받은 파일은 없다.
  - 등록: 17개 모두 등록, 음성 16개 `audio_only` 참. 처리: 처음에는 Xing 헤더 없는 VBR MP3 하나만 길이 추정(54.45초) 때문에 실패했고, 길이를 패킷 끝으로 재도록 고친 뒤 60.03초로 등록되어 완료했다. 나머지는 모두 완료(17개 약 30분 음성에 1145초).
  - 인식 결과: 16비트 WAV를 기준으로 한 글자 오류율은 MP3 3종(CBR·표지·VBR)·M4A 2종(음성 메모형 AAC·ALAC)·WAV 24비트·FLAC 2종·OGG 2종이 0.000, 8kHz WAV가 0.005였다. AAC 스테레오만 0.15였는데, 잘린 첫 문장(원본 29.23초에 시작, 자른 지점 30초)을 다른 파일들은 건너뛰고 AAC만 인식한 차이였다. 28초부터 자른 WAV·MP3·AAC 3개를 다시 처리하자 셋 다 "첫 번째…"부터 인식해, 형식 문제가 아니라 문장 중간에서 자른 시작에 대한 모델 반응으로 판단했다. 10분 MP3는 124행, 마지막 자막 599.84초.
  - 서버 응답: 16개 모두 원본 재생 범위 요청 206과 형식별 MIME(`audio/mpeg`·`audio/mp4`·`audio/wav`·`audio/flac`·`audio/ogg`), 파형 200, SRT 200. MP4 만들기는 이 PC에 FFmpeg가 없어 음성 검사보다 먼저 503이었다(음성 409는 단위 검사로만 확인).
  - 실제 Chrome 156(Playwright `channel: 'chrome'`): ALAC를 뺀 음성 파일 모두 재생(20초 위치에서 1.5초 재생), '음성 파일 · 화면 없음' 표시, MP4 버튼 꺼짐과 이유 문구, 자막 행 표시를 확인했다. ALAC는 재생 불가 안내가 떴다. 새 작업에서 파일 선택 입력칸으로 MP3·M4A·WAV·FLAC·OGG를 하나씩 올려 5개 모두 등록되었고 화면 오류는 없었다.
  - 회귀 검사: `test_media_probe`의 `test_vbr_mp3_without_xing_header_uses_real_length`(무음 1초 뒤 잡음 3초인 Xing 없는 VBR MP3의 머리 길이가 0.5초 넘게 틀린 것을 전제로, 등록 길이가 실제 4초 ±0.2초)와 `test_basis_media_probe`의 패킷 길이 검사는 수정 전 코드에서 실패하고 수정 뒤 통과했다. ruff 통과, Python unittest 740개 통과(skipped 3). 화면 코드는 바뀌지 않아 Playwright는 다시 돌리지 않았다.
  - **미실행:** 휴대폰·녹음기로 직접 녹음한 파일, 인터넷에서 받은 실제 Vorbis OGG, Small·Medium 모델, FFmpeg가 있는 PC에서의 음성 MP4 409 확인, 사용자 서버(8000)에서 손으로 써 보는 확인.
- **관측 (2026-11-11, 음성 파일 등록을 더한 뒤):** `test_media_probe`의 `test_audio_files_are_accepted_without_video_and_never_rendered`는 PyAV로 합성한 1초 무음 MP3(LAME)·M4A(AAC)·WAV(PCM)·FLAC·OGG(Opus)를 한 번에 올려 5개 모두 등록(`audio_only` 참, 길이 0.9~1.2초)·실제 디코더로 음성 인식 후 `completed`, MP3 재생 MIME `audio/mpeg`, `POST /render` 409, 일괄 MP4 ZIP 계획 제외, MP4 내용에 `.mp3` 이름을 붙이면 거부를 확인한다. `test_basis_media_probe`는 음성 확장자의 오디오 스트림 길이 대체와 영상 확장자의 영상 스트림 요구를 고정한다. Playwright `MP4 render polling…` 라이트·다크에 음성 파일이면 MP4 버튼이 꺼지고 이유가 보이며 플레이어에 '음성 파일' 표시가 붙는 확인을 더했다. 새 검사는 수정 전 코드에서 실패함을 확인했다. ruff 통과, Python unittest 739개 통과(skipped 3), Node 단위 10개 통과. Playwright 84개 중 82 통과, `whitebox-batch` review 양 테마 2 실패는 FFmpeg가 없어 MP4 버튼이 꺼진 기존 지점이다. **미실행:** 실제 녹음 파일(VBR MP3·ID3 태그·Vorbis OGG 등)과 실제 모델로의 처리, Chrome 화면에서 음성 파일을 골라 올리고 재생하는 확인.
- **관측 (2026-11-11, 수정 모드 찾아 바꾸기를 더한 뒤):** 새 Node 단위 `test_find_replace.cjs` 4개(글자 그대로·겹치지 않는 찾기, 고른 위치만 바꾸기, 서버가 거부할 문구 거르기)와 Playwright `whitebox-editor`의 "find and replace…" 라이트·다크 2개(Ctrl+H로 열기, 개수·현재 행, 한 곳 바꾸기, 모두 바꾸기에서 '땜질' 체크 해제, 실행 취소, Esc 닫기, 390px 넘침 없음, `변경 저장` PUT `changes`, 수정 모드 밖 Ctrl+F 미가로채기)를 더했다. Playwright 검사는 기능 마크업을 뺀 화면에서 실패함을 확인했다. 첫 전체 실행에서 `editor-density` 390px가 실패했다(새 버튼 때문에 아래 막대 2열 격자가 한 줄 늘어 자막 행 3→2). 수정 모드에서 아이콘 열을 더하는 `.actions.with-find`로 고친 뒤 통과했다. ruff 통과, Python unittest 737개 통과(skipped 3, 백엔드 변경 없음), Node 단위 10개 통과. Playwright 84개 중 82 통과, `whitebox-batch` review 양 테마 2 실패는 FFmpeg가 없어 MP4 버튼이 꺼진 기존 지점이다. **미실행:** 실제 강의 영상(수천 행)에서의 반응 속도, 사용자 서버에서 손으로 써 보는 확인.
- **관측 (2026-11-10, WMV 등록을 더한 뒤):** `test_media_probe`의 `test_wmv_upload_is_accepted_and_transcribed`(PyAV로 합성한 1초 WMV(ASF·WMV2·WMA2)를 올려 등록·길이 확인·실제 디코더로 음성 인식·자막 저장까지 `completed`, MP4 내용에 `.wmv` 이름을 붙이면 거부)는 수정 전 코드에서 실패하고 수정 뒤 통과했다. `test_supported_extension_lists_agree`는 다섯 확장자 목록의 일치를 고정한다. ruff 통과, Python unittest 737개 통과(skipped 3), Node 단위 6개 통과. Playwright 82개 중 80 통과, `whitebox-batch` review 양 테마 2 실패는 FFmpeg가 없어 MP4 버튼이 꺼진 기존 지점이다. **미실행:** 실제 WMV 파일(VC-1·WMA Pro 등 다른 코덱)과 실제 모델로의 처리, Chrome 화면에서 WMV를 골라 올리는 확인, WMV로 자막 입힌 MP4 만들기(FFmpeg 없음).
- **관측 (2026-11-09, 실패 영상 재시도를 대기열에 넣은 뒤):** 새 검사 4개(`test_whitebox_core_store` 끝난 묶음은 맨 뒤·같은 묶음은 자리 유지, `finish_batch(keep_queued=True)`, `test_video_workflow` 같은 묶음 처리 중 재시도가 남은 영상 뒤에 처리되고 `completed`, 끝난 묶음 재시도가 앞 묶음 뒤에 처리)는 수정 전 코드에서 모두 실패(409)하고 수정 뒤 통과했다. `test_retry_guards`의 '처리 중이면 409'는 '일시중지 정리 중이면 409'로 바꿨다. `test_worker_pipeline_contract`의 `finish_batch` 대역이 새 인자를 받지 못해 첫 전체 실행에서 3개가 오류였고, 인자를 넘기게 고친 뒤(기록 순서는 그대로) 통과했다. ruff 통과, Python unittest 734개 통과(skipped 3), Node 단위 6개 통과. Playwright 82개 중 80 통과(`generation-state`에 처리 중 버튼 켜짐·일시중지 정리 중·초기화 중 꺼짐 검사), `whitebox-batch` review 양 테마 2 실패는 FFmpeg가 없어 MP4 버튼이 꺼진 기존 지점이다. **미실행:** 실제 모델로 실패 영상을 다른 작업 처리 중에 재시도하는 통합 테스트, 실제 서버에서 손으로 눌러 보는 확인.
- **관측 (2026-11-09, 대기열 결함 네 가지를 고친 뒤):** 전체 점검에서 찾은 대기열 결함(휴지통의 대기 묶음이 Worker를 `fault`로 멈춤, 큐 항목 순서가 시작 순서를 앞지름, 재시작 체크포인트 검사 누락, 다른 작업 처리 중 켜진 재시도 버튼)을 고쳤다. 재시도 버튼은 같은 날 다음 관측의 재시도 대기열로 바뀌었다. 새 검사 4개(`test_video_workflow` 시작 순서·휴지통, `test_checkpoint_routes` started가 지워진 재시작, `test_whitebox_core_store` `retry_blocked`)는 수정 전 코드에서 모두 실패하고 수정 뒤 통과함을 확인했다. 기존 `test_whitebox_core_worker` 2개는 '항목 ID의 묶음을 처리'를 고정하고 있어 '시작 순서로 처리·실패한 묶음만 복구'로 바꿨다. ruff 통과, Python unittest 730개 통과(skipped 3), Node 단위 6개 통과. Playwright 82개 중 80 통과(`generation-state`에 `retry_blocked` 버튼 검사 추가), `whitebox-batch` review 양 테마 2 실패는 FFmpeg가 없어 MP4 버튼이 꺼진 기존 지점이다. **미실행:** 실제 모델로 두 작업을 이어 처리하는 통합 테스트, 실제 서버에서 휴지통·재시작 순서를 손으로 밟아 보는 확인.
- **관측 (2026-11-09, 작업 대기열을 넣은 뒤):** ruff 통과, Python unittest 727개 통과(skipped 3), Node 단위 6개 통과. Playwright 82개 중 80 통과, `whitebox-batch` review 양 테마 2 실패(TXT·SRT·VTT·SMI 검증 뒤 FFmpeg가 없어 꺼진 MP4 버튼에서 멈추는 기존 지점). 새 검사: 시작 순서·`waiting_turn`·기록 목록(`test_whitebox_core_store`), 비정상 종료 뒤 대기 묶음이 `stopped`로 남음, 처리 중에 시작한 두 번째 묶음이 앞 묶음의 네 단계가 모두 끝난 뒤 처리됨(`test_video_workflow`, 가짜 STT·텍스트 모델), 실제 서버·브라우저에서 처리 중에 `+`로 올린 작업을 시작하면 거절 없이 영상 '대기'·처리 현황 '앞 작업이 끝나면 시작'·기록 '대기 중'이고 앞 작업이 끝나면 대기가 풀림(`whitebox-upload`, 처리는 가짜 단계 API로 진행). 브라우저 검사에서 시작 직후 작업 기록 선택칸이 갱신되지 않아 '등록됨'으로 남던 문제를 찾아 시작·재시작 뒤 기록을 다시 읽게 했다. **미실행:** 실제 모델로 두 작업을 이어서 처리하는 통합 테스트.
- **관측 (2026-11-06, 일괄 ZIP을 폴더 이름으로 바꾼 뒤):** ruff 통과. unittest `test_whitebox_batch_upload`·`test_behavior_baseline` 76개 통과(skipped 2), `test_file_contracts` 7개 통과. Playwright `whitebox-upload` 라이트·다크 통과(브라우저 폴더 선택의 실제 경로로 계획의 ZIP 이름 `folder-fixture.zip` 확인). `whitebox-batch`는 4 통과, review 양 테마 2 실패로, TXT·SRT·VTT·SMI는 검증된 뒤 FFmpeg가 없어 꺼진 MP4 버튼에서 멈추는 기존 지점이다. ZIP 안의 자막 파일 이름은 이미 `<영상 제목>_ko.<형식>`이었고 실제 ZIP과 응답 헤더 검사를 더했다. **미실행:** 전체 unittest, 나머지 Playwright, 실제 모델 통합 테스트, 브라우저가 받은 ZIP의 저장 이름 확인(서버 응답 헤더까지만 확인).
- **관측 (2026-11-06, 전체 검사·실제 모델 통합 테스트, Small·Medium 수정과 짧은 자막 붙이기 뒤):**
  - 전체 검사(같은 코드, 통합 스크립트 예외 필터만 이후 수정): ruff 통과, Python unittest 723개 통과(skipped 3), Node 단위 6개 통과, Playwright `design` 6, `ui` 3, `whitebox` 14, `whitebox-frontend` 54 통과. `whitebox-batch`는 2 통과, review 양 테마 2 실패(FFmpeg가 없어 MP4 버튼이 꺼지는 기존 지점). 커버리지는 unittest 기준 백엔드 97%(분기 포함, 저장소 밖 임시 설치로 측정해 제품 의존성은 아니다). 프런트엔드 JS 커버리지는 재지 않았다.
  - 통합(`integration_real.cjs`, 20분 길이 교육 영상에서 자른 조각, 16스레드 CPU 추론): **79/79 통과.** 전체 처리(3분 조각) 473초, 자막만 생성(2분 조각) 121초, Small(1분) 24초, Medium(1분) 68초, 구간 다시 인식 15·11·104초(Large·Small·Medium), 서버 재시작 뒤 화면 없이 저장본 재생성 40초, 그 뒤 '오디오 추출 중' 노출 141ms. 전체 처리는 앞선 실행 5번에서 319~532초로 편차가 컸고 원인은 찾지 않았다. 따라서 이 시간들은 성능 기준값으로 쓰지 않는다. 이 실행 구간에는 대기 모드 기록(Kernel-Power 506/507)이 없다.
  - 통합이 찾은 제품 결함(수정): **Small·Medium을 고르면 영상이 첫 인식 창을 저장할 때 무조건 실패했다.** 두 모델의 `tokenizer.json`에는 시각 토큰이 없어 `<|0.00|>` 조회가 `None`이 되고 `prompt_context`가 ValueError를 냈다. faster-whisper의 `timestamp_begin`과 같은 `<|notimestamps|>`+1로 바꿨고, Large의 경계값은 50365로 같다. 단위 테스트는 가짜 토크나이저라 잡지 못했다. 사용자 작업 DB에 두 모델로 처리한 영상은 없다.
  - 실행 실패 기록: 다른 실행들의 시간 초과는 시스템 전원 기록(Kernel-Power 506/507)상 덮개·전원 버튼으로 들어간 대기 모드 시간과 겹쳤다. 파일 끝의 `asyncio` `_attach` 단언은 서버가 닫히는 순간 들어온 연결로 앱 코드가 아니어서 예외 검사에서 뺐다. 종료 때 `Cancel 0 running task(s)` 로그가 남는 것은 5초 종료 제한에 걸린 빈 연결이며 하던 작업은 없다.
  - 간헐 실패: `review rendering`의 그림 로딩 대기(`expect.poll`)와 상태 주입(`toPass`)을 고쳤다. 상태 주입 실패 원인은 화면의 주기적 갱신이 덮어쓴 것으로 **추정**하며 재현으로 확인하지는 않았다. `themes share geometry`·`chapter and summary refresh`는 16개 프로세스로 CPU를 채운 상태에서도 재현되지 않아 원인 미확인이다. `folder registration and reset`(light) 180초 시간 초과는 한 번만 나왔고 다음 전체 실행에서 통과했다. 원인 미확인이다.
  - 짧은 자막 붙이기(5.3) 전후. 저장된 실제 인식 원본에 `자동`을 적용한 수치이고, 전→후 순이다. 인식을 다시 돌리지 않았고 시청 평가는 하지 않았다. 붙이기 전에는 `자동`과 `가독성 최적화`의 분할 수치가 영상 5개 모두 같았다.

    | 영상 | 전체 자막 | 10자 이하 | 5자 이하 | 2초 미만 | 1초 미만 | 8초 초과 |
    |---|---|---|---|---|---|---|
    | 부산대 회귀분석(33분) | 427→401 | 50→22 | 4→1 | 32→18 | 1→0 | 0→0 |
    | 한양대 네트워크(62분) | 938→853 | 175→84 | 33→16 | 249→179 | 17→12 | 2→2 |
    | 대구가톨릭대 마케팅(25분) | 359→350 | 11→2 | 0→0 | 11→4 | 0→0 | 0→0 |
    | 법정공통교육_3(20분) | 262→252 | 15→5 | 2→0 | 17→11 | 1→0 | 0→0 |
    | rs101(4시간) | 3759→3585 | 287→101 | 25→12 | 605→460 | 22→14 | 1→1 |

    글자 기준 5자는 10자 이하가 한양대 175→157, rs101 287→268에 그쳐 10자로 정했다. 대신 마침표 뒤에 말이 이어지는 자막(두 문장 대리 지표)이 한양대 185→227, rs101 413→464로 늘었다. **미실행:** MP4 내보내기(FFmpeg 없음), 수정 코드를 실제 사용자 서버로 돌린 확인.
- **관측 (2026-11-04, 파형 미리 만들기 뒤):** Python unittest 720개 통과(skipped 3, 앞선 실패였던 `batch_plan_baseline.json`도 통과), ruff 통과. Playwright `whitebox-frontend`의 파형·진행 표시 6개와 `whitebox` 14개 통과. 화면 코드는 바꾸지 않아 나머지 Playwright는 다시 돌리지 않았다. 격리 폴더에서 요청 없이 저장본이 만들어지고, 서버를 다시 켠 뒤 디코딩 없이 22ms에 응답함을 확인했다. 합성 서버 브라우저에서 메모리 캐시로 응답을 받을 때 '오디오 추출 중' 노출은 34~62ms였다(서버 첫 추출을 포함한 첫 접속은 601ms). 실제 영상의 디코딩·저장본 시간은 6절 수치다. **미실행:** 실제 서버(`run_windows.py`)로 사용자 작업을 돌린 확인, 인식 중 미리 만들기가 인식 시간에 주는 영향 측정.
- **관측 (2026-11-04, '자막만 생성' 추가 뒤):** Python unittest 718개 실행, 실패 1(skipped 3). 실패는 이번 변경이 아니라 `0e4c3a1`이 `_ko` 이름으로 바꾸며 고치지 않은 `fixtures/batch_plan_baseline.json`이었고, 파일 이름 4줄만 고친 뒤 실제 응답과 값 비교에서 차이가 없고 `test_file_contracts` 7개가 통과했다(전체 unittest는 이 뒤에 다시 돌리지 않았다). ruff 통과, Node 단위 6개 통과. Playwright `design` 6, `ui` 3, `whitebox` 14, `whitebox-frontend` 54 통과. `whitebox-frontend`는 첫 전체 실행에서 `review rendering`(light) 1건이 실패했으나 단독 재실행과 두 번째 전체 실행에서 통과했다. 이후 다크에서도 같은 검사가 간헐적으로 실패해 설명 줄 삭제 때문은 아니다(다음 관측 참고). `whitebox-batch`는 review 양 테마가 FFmpeg가 없어 MP4 버튼이 꺼진 지점에서 실패하며 이번 변경과 무관하다. 워커 흐름은 대역 STT로 영상마다 `stt` 한 번, 텍스트 모델 미로드, 목차·요약 요청 행 0개, 완료 2개를 확인했다. 합성 서버 화면을 라이트·다크 1440px, 라이트 390px, 다크 1024×480으로 찍어 넘침 없음을 확인했다. **미실행:** 실제 모델로 영상을 돌리는 확인.
- **관측 (2026-11-04, 자막 파일 이름을 `<영상 제목>_ko.<확장자>`로 바꾼 뒤):** `test_behavior_baseline` 6개, `test_whitebox_batch_upload` 69개(skipped 2), `test_whitebox_core_main` 29개, `test_whitebox_core_worker` 33개, 바꾼 파일의 ruff 통과. Playwright `whitebox-editor` 4개 통과. 합성 서버의 실제 응답에서 `합성 영상_ko.txt`·`.srt`·`.vtt`·`.smi`와 일괄 항목 `합성 영상_ko.srt`·`합성 영상_2_ko.srt`를 확인했다. `whitebox-batch`(review, dark)는 FFmpeg가 없어 MP4 버튼이 비활성인 지점에서 실패하며, 이름 변경을 뺀 `download_names.py`로도 같은 지점에서 실패한다. 전체 unittest와 나머지 Playwright는 다시 돌리지 않았다. 동작 기준값(`behavior_baseline.json`)의 파일 이름은 기존 규칙이 남은 MP4 기준으로 바꿨다.
- **관측 (2026-11-04, Playwright 실패 4건 원인 조사와 수정 뒤):** 우회 스크립트 없이 `whitebox-frontend` 52, `design` 6, `ui` 3, `whitebox` 14 모두 통과(`4ee3d4d`의 곁 패널 50%를 합치기 전과 합친 뒤 각각 한 번). `theme switch` 양 테마 5회씩 10/10 통과(합치기 전, 고치기 전 라이트 3/3 실패). Node 단위 6개 통과. Python은 바꾸지 않아 unittest·ruff를 돌리지 않았고, **미실행:** `whitebox-batch`, 실제 앱 화면에서의 확인.
  - `editor-density`·`history`·`row-layout`(제품 회귀, 수정): 테스트가 낡은 것이 아니었다. `60ec401`부터 `수정`이 곁 패널을 함께 여는데, 1100px 이하에서는 패널이 자막 자리를 모두 쓰므로 `#subtitle-body`가 `display:none`이 되어 입력칸을 못 찾고(`editor-density`·`history`) 행 좌표가 모두 0이 됐다(`row-layout`). `analysis.js beginEdit`을 고쳤다(6절 수정 모드). 세 spec은 고치기 전 실패·고친 뒤 통과. `whitebox-frontend`의 chapters panel 검사에 1024px 단언을 더했고, 이 분기를 끄면 실패함을 확인했다.
  - `theme switch`(테스트 시작 시점, 수정): 테마 때문에 달라진 것이 아니다. 진단 출력에서 첫 두 스냅샷은 파형 도착 전(`오디오 추출 중` 14px 줄), 왕복 뒤 세 번째는 파형이 그려진 뒤(`.wave-canvas` 안에 WaveSurfer `div` 1개 추가)였고, 이 한 개 때문에 뒤 요소가 한 칸씩 밀렸다. 파형은 자식 프로세스 디코딩이라 몇 초 뒤에 오는데 `settled()`는 250ms 동안 변화가 없으면 멈춘 것으로 본다. `data-ready=true`를 기다린 뒤 비교하게 했다. 비교 항목은 줄이지 않았고, 파형이 그려진 화면도 비교 대상에 들어간다.
  - `browser.close()` 멈춤(이 PC의 Chrome 문제가 아니라 CPU 포화로 판단, 코드 변경 없음): 부하가 없을 때는 Chrome 156.0.8078.76에서 빈 페이지 닫기 40회가 멈춤 없이 끝났다(대부분 0.2초 안팎, 최대 1.3초). 전체 Playwright도 우회 없이 통과했다. 16스레드를 모두 채운 합성 부하에서는 시작이 0.7~0.9초인데 닫기가 6.9·21.4·11.1초로 늘고(3회), 부하가 끝나자 0.18~0.2초로 돌아왔다. 앞선 관측의 '시작 0.7초, 닫기 20초 초과'와 같은 모습이다. 그 관측 시각(09:39~10:02)은 작업 DB 기록상 실제 영상 인식(09:29:50~10:20:05, 뒤이어 목차·요약이 11:11:37까지) 안에 있고, 그 작업 전(09:21) 같은 spec은 2건 51.8초로 통과했다.
    - 한계: 실제 작업을 다시 돌려 재현하지는 않았고(합성 부하로만 재현, 표본 3회), 부하 아래에서 왜 시작보다 닫기가 유독 느린지는 찾지 않았다. 같은 증상이 부하 없이 다시 나면 이 판단은 틀린 것이니 `DEBUG=pw:browser*`로 어느 단계에서 멈추는지 본다.
- **관측 (2026-11-04, 처리 현황 단계 튐 수정 뒤):** 새 테스트 `test_chapter_run_starts_as_boundaries_not_titles`는 수정 전 `chapter_titles`로 실패했고 수정 뒤 통과한다. 관련 unittest `test_video_workflow` 12개, `test_analysis*` 100개, `test_summary*` 41개, `test_whitebox_core_analysis*` 39개와 ruff(바꾼 두 파일) 통과. 전체 unittest와 Playwright는 다시 돌리지 않았고, 실제 영상 처리 화면에서 튐이 사라졌는지도 **미확인**이다.
- **관측 (2026-11-04, 'AI 분석'·'km101' 표기 삭제, `표`→`CSV`, 목차/요약·JSON 1:1 뒤):** 폭 실측: 1920·1440·1200px에서 자막 칸과 곁 패널이 소수점까지 같다(681·501·419px), CSV는 전체 폭, 1024px는 기존처럼 패널이 전체 폭, 가로 넘침 없음. Python `test_*analysis*` 139개 통과. Playwright는 design 4/6, ui 2/3, whitebox 14/14, whitebox-frontend는 목차·다운로드·JSON 관련 4개만 실행해 4/4다. 실패 3건(`editor-density`, `history`, `row-layout`)은 이번 수정 전 커밋에서도 같은 테스트가 실패하므로 이번 변경의 영향이 아니며 원인은 아직 고치지 않았다. 실제 km101 데이터가 있는 JSON·CSV 화면은 모의 응답 테스트로만 봤다.
- **관측 (2026-11-04, 결과 표·CSV 추가 뒤):** Python unittest 708개 통과(skipped 3), ruff 통과, Node 단위 6개 통과. 이 PC의 Chrome 156.0.8078.76은 빈 페이지에서도 `browser.close()`가 20초 안에 끝나지 않아, Playwright는 저장소 밖 임시 스크립트로 닫기만 3초 뒤 넘기고 돌렸다. 결과는 design 4/6, ui 2/3, whitebox 13/14, whitebox-frontend 50/52다. `whitebox-chapters`(표·JSON 칩 전환 포함)와 player 건은 혼자 다시 돌리면 통과해 묶어 돌릴 때의 시간 초과로 본다. 남은 4건은 이 변경 없는 깨끗한 HEAD 사본에서도 똑같이 실패해 이 변경과 무관하며 **고치지 않았다**: `editor-density`·`history`(수정 모드에서 `.segment textarea`를 못 찾음), `row-layout`(`number.left - row.left`가 0), `theme switch`(작업본·HEAD 모두 3회 중 2회 실패). 실제 결과 `rs101.km101.json`(목차 40개)으로 만든 표를 합성 화면에 넣어 1440px(다크·라이트)·390px(다크)에서 찍어 봤고, 1440px은 가로 스크롤 없이 들어가고 390px은 칸 안에서만 스크롤한다. **미실행:** `whitebox-batch`, 실제 Excel에서 CSV 열기, 실제 앱 서버를 재시작한 뒤의 화면 확인.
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
- 2026-11-09 수정: 음성 인식 중 '안전한 디코딩 창 경계를 확인할 수 없어 재개 위치를 저장하지 않았습니다.'로 영상이 실패하던 문제(5.2 창 경계를 넘는 단어 없는 조각). 회귀 테스트: `test_checkpoint_transcribe_paths.py`의 `test_wordless_tail_past_boundary_is_dropped_but_kept_in_prompt`(고치기 전 코드에서 실패 확인). 단어 시각이 있는 조각이 넘는 경우는 기존 두 검사가 계속 409를 확인한다.
- 2026-11-04 수정: 1100px 이하에서 `수정`을 누르면 자막 입력칸이 보이지 않던 회귀(`60ec401`, 6절 수정 모드). 패널을 닫으면 입력칸이 돌아왔으므로 데이터 손실은 없었다.
- 2026-11-04 수정: 저장을 넣은 뒤에도 예전 작업을 다시 열면 파형이 바로 뜨지 않던 문제(6절 미리 만들기). 저장본이 끝까지 기다려 연 영상에만 생겨, 실제 작업 폴더에서 41개 중 3개뿐이었다. 서버가 저장본 없는 영상을 낮은 우선순위로 미리 만든다.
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
- **Cohere Transcribe(5.2, 2026-12-09 도입):**
  - 품질: 사람이 고친 자막이 없어 turbo와의 CER 비교를 하지 않았다. 앱 안 품질 우위는 확인 전이다(사용자 시험 관측만).
  - 메모리: CPU 최대 커밋 14.2GB는 RAM 16GB 미만 PC·VM에서 로드 실패·페이지 파일 사용이 날 수 있다. 12GB VM에서는 돌려 보지 않았다. 놓은 뒤 메모리가 남던 문제는 별도 프로세스로 고쳤다(5.2, Windows 측정). Linux에서 자식 프로세스 방식(spawn)과 메모리 반환은 실행해 보지 않았다.
  - GPU: NVIDIA GPU에서 bfloat16 로드·예열·폴백·VRAM 반환은 단위 테스트(가짜 모델)만 했다. 실제 GPU 실행과 Qwen·Harrier와 VRAM을 나누는 순서는 미확인이다.
  - Rocky: torchaudio 2.8.0+cpu·kernels·hf-xet Linux 휠의 폐쇄망 설치와 실제 인식은 미확인이다.
  - 긴 강의: 0단계는 5분까지 쟀다. 1시간 이상 영상의 전체 처리·일시중지 재개는 실제 영상으로 돌리지 않았다(합성 체크포인트 테스트만).
- **NVIDIA GPU 실행 전체(5.5):** Linux RTX 4080에서 세 엔진의 GPU 탐지, cuBLAS 미리 열기, STT·목차 경계·제목 단계의 GPU 실행은 관측했다(8.2, 2026-11-17). 남은 것: 같은 영상 목차 계획이 GPU에서 출력 한도에 걸린 것이 CPU에서도 생기는지, 요약·문제 생성의 GPU 실행, Windows GPU PC에서 `방울자막 실행.bat`이 GPU 구성 요소를 받아 설치하는지, RTX 50 계열에서 CTranslate2 4.8.3이 동작하는지, 속도와 CPU 대비 결과 차이, 실패 시 CPU 전환의 실제 동작. 확인 방법: `tests/run_gpu_check.py --audio <한국어 영상>`과 영상 1개 전체 처리.
- reference 방식 목차·요약(7.1·7.2)의 실제 Qwen 실행은 20분·33분 영상 각 1건만 돌렸다. 다른 주제·10분 미만(T1)·60분 이상 영상, REFINE 병합 한도의 다른 영상 검증은 아직이다.
- 문제 내용 검증(7.3)의 사람 채점: 2단 적중률·오경보율, 근거 대조 오경보율(Claude 채점 33문항만 있다). 조치 뒤 실측은 영상 1건뿐이다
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

### 8.6 안정화·재구조화 (2026-11-12 시작)
목적: 전체 코드 감사에서 나온 중복 규칙·추적 불가 로그·비정상 종료 뒤 정리 누락을 단계마다 커밋 1개로 고친다. 단계마다 전체 테스트를 돌린다. 운영 전제는 한 PC 한 사람이며(사용자 결정), 여러 명 접속은 구현하지 않는다.

| 단계 | 내용 | 결과(파이썬 unittest) |
|---|---|---|
| 0 | 로컬 검사 스크립트에 빠진 `test_find_replace.cjs` 추가, 기준선 측정 | 765 통과·2 건너뜀, Node 10, ruff 통과 |
| 1 | 중복 상수 단일화(확장자·내보내기 형식·모델 필수 파일 등), 죽은 코드·참조 없는 CSS 삭제, 틀린 주석 수정 | 765 통과(기준선과 같음) |
| 2 | 로그에 발생 위치 기록(`diagnostics.describe`), 삼키던 예외 4곳 기록, 실행기·서버 로그 8MiB 상한 | 767 통과 |
| 3 | 백엔드 운영 안전성(아래) | 772 통과 |
| 4 | 프런트엔드 안전성(아래) | Playwright design·ui·whitebox·whitebox-frontend 98건 통과(수정 전에도 98건) |
| 5 | 구조 개선(아래) | 772 통과. Playwright 98건 중 97 통과, `stage-slider-geometry`의 '동작 줄이기에서도 미끄러진다' 1건 실패 → 단독 3회 재실행은 모두 통과(실행 중 애니메이션을 시점으로 읽는 검사라 부하에 따라 흔들린다. 이번 변경과 무관) |
| 6 | 여러 명 접속 대비 문서 [MULTI_USER_READINESS](MULTI_USER_READINESS.md)(구현 없음) | - |

단계 3에서 바꾼 동작(구현):
- 서버 시작 때 `uploads/<묶음>/<작업 ID>/` 중 `jobs`에 없는 폴더를 지운다(`upload_storage.remove_orphan_uploads`). 받는 도중 프로세스가 죽으면 DB 행 없는 영상이 남던 것을 막는다. 앱이 만든 모양(32자 16진 폴더, 링크 아님, 일반 파일만)일 때만 지운다.
- 지난 실행의 ZIP 폴더 정리가 실패해도(탐색기·백신이 파일을 잡음) 서버는 뜬다. 남은 폴더는 다음 시작 때 다시 지운다.
- 모델 이어받기 기록(`*.part.ranges`)이 깨졌으면 그 파일만 처음부터 다시 받는다. 예전에는 같은 줄에서 매번 실패했다.
- 업로드의 파일 복사·해시·길이 확인을 앱 전체 잠금(`control`) 밖에서 한다. 큰 업로드 동안 다른 묶음의 저장·일시중지가 기다리지 않는다. 등록은 다시 잠금을 잡고 `Store.register`가 묶음 상태를 재확인한다. 동시 업로드는 그대로 `UploadGuard`가 하나로 제한한다.
- 업로드 본문 조각이 120초(`UPLOAD_IDLE_SECONDS`) 동안 오지 않으면 `UploadGuard`가 408로 끊고 잠금을 푼다(2026-11-26). 원인(관측): 원격 GPU 인스턴스에서 한 브라우저가 56MB를 보낸 뒤 연결을 닫지 않고 사라졌다(TCP ESTABLISHED, 마지막 수신 약 2.6시간 전). 서버가 본문을 끝없이 기다리며 잠금을 쥐어, 모든 사용자의 업로드가 '다른 영상 업로드를 처리 중입니다'(429)로 막혔다. 회귀 테스트: `test_whitebox_batch_upload.py`의 `test_stalled_upload_times_out_and_releases_lock`. 한계: 정말 느린 회선이 120초 넘게 한 조각도 못 보내면 그 업로드도 끊긴다.
- 처리 현황 SSE의 진행 상태 계산(`Worker.progress_snapshot`)을 스레드에서 한다(이벤트 루프를 막지 않는다).
- 목차 실행: 서버 재시작 복구 때 phase도 `waiting_worker`로 되돌린다. 상태 저장 실패 복구가 시작 전(queued) 실행에도 듣는다(`Analyses.storage_failed`). 같은 입력의 대기 요청이 있으면 요청을 또 만들지 않는다.
- 요약 실행: 취소·저장 실패에도 `finished`를 기록한다. 유휴 스캔(5초)은 보류 사유가 바뀔 때만 행을 고친다.
- ZIP 생성 스레드가 지워진 작업 ID를 만나도 죽지 않는다. 렌더 재사용 판단의 `stat` 실패를 재사용 불가로 본다.

새 검증: `tests/test_db_safety.py`(Worker 진행률 쓰기와 저장·일시중지 동시 실행에서 잠금 오류 없음, 저장 중간 실패 시 revision·저장본·자막 행 변화 없음, 추가 열 없는 옛 DB 올리기).

이번에 하지 않은 것(판단 근거):
- `requirements-windows.txt`에 numpy·pydantic·starlette 고정 추가: 이미 설치된 PC의 버전이 다르면 다음 실행이 재설치를 요구하고, 그 PC가 오프라인이면 앱이 뜨지 않는다. 폐쇄망 반입용 패키지 묶음을 만들 때 그 시점 버전으로 함께 고정한다(예정).
- Linux에서 llama-server 고아 방지(`PR_SET_PDEATHSIG`): 다중 스레드 프로세스의 `preexec_fn`은 교착 위험이 있고 이 PC에서 검증할 수 없다. 지금은 실행기의 프로세스 그룹 종료(3.2)에 의존한다.
- 결과 지문에 프롬프트 포함·CPU 스레드 수 제외: 기존 목차·요약이 모두 '갱신 필요'가 된다(사용자 결정으로 보류). 알려진 한계: 프롬프트만 고치고 `PIPELINE_V2`·요약 지문을 올리지 않으면 옛 결과가 최신으로 남고, CPU 스레드 수가 다른 기기로 DB를 옮기면 결과가 모두 '갱신 필요'가 된다.
- 요약 체크포인트는 입력 해시만 담는다. 2단계 요약 도중 멈추면 처음부터 다시 만든다.
- `/api/config`가 호출마다 FFmpeg 필터 목록을 확인하는 것, ZIP 작업 기록이 메모리에 남는 것(프로세스 수명 동안), 1초 미만 목차의 km101 내보내기 실패 가능성(재현하지 못함): 고치지 않았다.

단계 4에서 바꾼 동작(구현):
- CSS `:has()` 6곳을 없앴다. Chrome 94는 `:has()`가 든 규칙을 통째로 버려, 곁 패널을 닫아도 자막 칸이 절반 폭으로 남고 결과 표·좁은 화면 배치·재생 중 목차 강조·마지막 단계 연결선이 어긋났다(정적 검토로 확인, 실기 미확인). 곁 패널 상태는 `.review-main[data-side]`(`analysis.js` `markSide`가 `hidden` 변화를 지켜보고 적는다), 목차 줄 강조는 `.chapter-item.active`, 마지막 단계는 `li[data-last-visible]`로 고른다.
- 좁은 화면·낮은 창에서 CC 미리보기 오류 문구(`#cc-version`)를 숨기던 규칙을 지웠다.
- 열어 둔 JSON·표 패널이 목차·요약 완료를 따라간다(SSE 수신 때 `sync`).
- 실시간 연결(EventSource)이 닫힌 채 끝나면(재연결 응답이 404·5xx) 3초마다 묶음을 확인해 다시 연결하고, 묶음이 없어졌으면 화면을 닫는다.
- 화면이 서버 문구 일부(`'처음부터'`·`'찾을 수'`)로 분기하던 것을 오류 코드와 상태 코드로 바꿨다. 서버는 `DomainError.code`가 있으면 응답에 `code`를 싣고, 이어 할 수 없는 체크포인트는 `CHECKPOINT_RESTART_REQUIRED`다. 없는 렌더는 404로 판단한다.
- 서버를 다시 켠 뒤의 업로드·용어 검토도 `api()`처럼 새 토큰을 받아 한 번 다시 보낸다.
- 작업 중단(초기화)은 지우기 전에 저장 안 한 변경도 함께 묻는다. 예전에는 초기화가 끝난 뒤에 물어, 취소해도 되돌릴 수 없었다.
- 설정을 받지 못한 화면에서 파일을 고르면 조용히 무시한다(TypeError 방지). 기록 삭제 뒤 목록 새로고침이 실패해도 지운 작업의 화면은 닫는다.

단계 4에서 하지 않은 것: 파형의 일시적 네트워크 실패 재시도(기존 계약 F4가 실패 문구 표시를 요구한다), 폴더 업로드 전 확장자 거르기(제외 목록 표시가 서버 응답에 묶여 있다), 긴 영상 수정 모드의 타이핑·그리기 성능(측정하지 않았다), 낡은 화면 문구("자막 탭을 다시 선택" 등, 사용자 확인 필요).

미검증: Chrome 94 실기. `:has()` 대체는 Playwright의 최신 Chromium에서만 확인했다.

단계 5에서 바꾼 구조(동작은 같다):
- 상태 묶음 단일 출처 `states.py`. `store`·`history`·`reset_jobs`·`worker`·`batch_download`의 사본과, 목차·요약 서비스 SQL 4곳에 박혀 있던 "실행하면 안 되는 묶음 상태" 목록이 여기서 온다. 상태 하나를 더할 때 고칠 곳이 한 파일이다.
- 시작 전 목차·요약 요청 취소는 `output_stage.cancel_unstarted` 하나다. 작업 초기화(`reset_jobs`)가 따로 갖고 있던 구현을 없앴다(초기화는 '자막만'으로 줄일 때와 같은 취소를 쓴다. 취소 행에 phase·finished도 함께 적힌다).
- 다른 모듈의 비공개 이름을 직접 쓰던 곳을 공개 이름으로 바꿨다: `ClipRetries.busy_job_ids`, `store.waiting_batch_ids`, `Summaries.saved_is_current`, `Analyses.storage_failed`.
- 화면: 선택 영상 찾기를 `app.js`의 `selectedJob()` 하나로 모았다.
- 목차·요약 서비스의 공통 뼈대 `derived_runs.py`(사용자 지시 2026-11-12). `Analyses`·`Summaries`가 `RunService`를 상속한다. 한 번만 구현하는 것: 잠금·취소 신호·큐 알림 상태, 실행 가능 영상 조건(`RUNNABLE_JOB`), 공통 보류 사유(`blocked_reason`: CONFIG_CHANGED·MODEL_MISSING), 큐에 넣기와 실패 시 되돌리기(`_enqueue`), 일시중지(`pause`), 실행 claim(`_claim`), 끊김 판정(`_halted`·`_resumable`), 실행 뒤 정리(`_release`), 측정치 차이(`metric_delta`). 각 서비스에 남는 것: 표 스키마·마이그레이션, 요청 등록과 대체 규칙, 요약의 목차 의존(CHAPTERS_REQUIRED), 결과 조립·저장, 실패 문구와 진단 로그. 두 서비스에서 복사본 약 100줄이 사라졌다.

단계 5에서 하지 않은 것(다음 구조 작업 후보):
- "요약이 최신인가" 판정 통일. 화면(`Summaries.saved_is_current`: 설정 지문·자막 구성·목차 해시)과 내보내기(`analysis_compat.current_summary`: 목차 해시만)의 기준이 다르다. 내보내기를 화면 기준에 맞추면 요약 설정이 바뀐 뒤 km101·CSV에서 요약이 빠지므로 사용자 결정이 필요하다.
- 화면의 `json-view.js`·`result-table.js` 통합, 목차·요약 폴링 공통화, 메뉴·방향키 처리 통합, 상태 문자열 단일화(전역 이름이 Playwright 검사에 묶여 있다), CSS 덧칠 정리.
- 내부 이름·호출 순서에 묶인 테스트의 정리와 중복 테스트 통합.

### 8.7 전체 점검과 리팩토링 (2026-11-17 시작)
목적: 기능과 화면은 그대로 두고 코드 양을 줄이면서 읽기 쉽게 만든다(사용자 지시). 사전 점검 결과·기준선·수정 순서는 [refactor/audit.md](../refactor/audit.md), 점검한 파일 목록은 [refactor/files.md](../refactor/files.md)에 있다. 묶음마다 커밋 1개이고, "판단 필요"로 분류한 116건은 사용자 결정 전에는 고치지 않는다.

기준선(2026-11-17~18): unittest 842 통과·2 건너뜀, Node 12, ruff 통과, Playwright design 22·ui 3·whitebox 17·whitebox-frontend 66·whitebox-batch 4 통과.

| 묶음 | 내용 | 결과 |
|---|---|---|
| R1 | 백엔드 도달 불가 분기·안 쓰는 인자·상수 삭제 | unittest 842 통과 |
| R2 | 프런트 죽은 코드, 참조 없는 CSS 규칙 25개 삭제 | Node 12, Playwright 112 통과(`stage-slider-geometry`의 '동작 줄이기' 1건은 unittest와 함께 돌 때 한 번 실패, 단독 3회 통과) |
| R3 | 테스트의 안 쓰는 인자·효과 없는 줄, 합성 서버의 쓰이지 않는 `/api/qa/shutdown` 3벌 삭제 | unittest 842, Playwright design·ui·whitebox·whitebox-frontend 통과 |
| R4 | 점검에서 찾은 결함 수정(아래) | unittest 843 통과, Playwright whitebox-upload·whitebox-frontend 69 통과 |
| R5 | 검사 명령의 대상 목록을 한 곳으로(`ruff check .`, `npm test`) | ruff 통과, Node 12 |
| R6 | 백엔드 중복 병합(상태 묶음·정규식·시간 허용 오차·표 이름 조회·SHA256 사본, Worker의 작업 종류↔서비스 대응, 목차·요약 서비스의 끊김 처리). 순 −43줄 | unittest 843, ruff, Playwright 112 통과 |
| R7 | 프런트 중복 병합과 죽은 일반화 제거(아래). 순 −112줄 | Node 12, Playwright 112 통과 |
| R8 | CSS 덧칠 정리: 뒤 규칙에 덮인 선언·쓰이지 않는 토큰 20개 삭제, 한 줄로 압축된 `style.css`·`segment-editor.css`를 규칙마다 한 줄로 풀기, 하드코딩 `#ff0000`을 `--color-shutdown-alert`로. 선언 3,341→2,870개, CSS 149KB→132KB(줄 수는 풀어 쓴 탓에 +47) | `tests/css-snapshot.cjs`(아래)로 정리 전후 620개 화면 상태 비교: CSS 때문인 차이 0건(차이 486건은 모두 다크 실행 한 번에서 `#analysis-status`·`#whole-summary-status`에 JS가 붙인 `.error` 유무와 그 글 높이). Node 12, Playwright 112 통과 |
| R9 | 테스트 준비 코드 공용화: spec 18개의 Chrome 띄우기·가짜 응답·테마 지정, 합성 서버 3개의 뼈대, Python 테스트 11개의 가짜 영상 등록·시작을 `tests/support/`로. 합성 서버 작업 폴더를 검사가 끝나면 지운다(예전에는 `.state/`에 쌓였다). `_winapi` 쓰는 헬퍼는 Windows가 아니면 SKIP. 테스트 코드만 순 약 −600줄 | unittest 843(건너뜀 2), ruff, Node 12, Playwright 112 통과. `whitebox-upload`의 'folder registration and reset'은 첫 실행에서 2건 시간 초과, 재실행 통과(수정 전 spec으로도 8번 중 3번 같은 실패라 기존 흔들림) |
| R10 | 긴 함수·깊은 중첩 풀기: `progress-status.js`의 400자 한 줄 식과 5단 삼항을 `pickCurrent`·`hiddenFromIndex`로, `analysis_anchor.plan_chapters`의 클로저를 모듈 함수로(101→약 78줄), `question_generation.generate`의 목차 하나 처리를 지역 함수로, `store.complete`의 3단 try를 `_write_segmentation_audit`로, `upload_routes`의 넓은 `except`를 `except UploadLimit`로. 순 +15줄(읽기 위한 함수 머리·주석). 하지 않은 것: Worker의 GPU 실패 뒤 CPU 재시도 분리(분리하면 실패한 GPU 모델을 CPU 인식 동안 붙잡아 `_drop_speech_model`의 '겹쳐 올리지 않음'이 깨진다), 자막 분할 비용 계수 이름 붙이기(`readable-cues-v3` 캐시 결과를 정하는 값), 라우트 공용 오류 처리(줄이 는다) | unittest 843(건너뜀 2, worker.py 되돌린 뒤 다시 실행), ruff, Node 12, Playwright 112 통과(design의 `editor-density` 1건은 Chrome 실행 실패로 한 번 떨어졌고 단독 재실행 통과) |

R4에서 바꾼 동작(구현):
- llama-server가 스스로 죽은 뒤에도 `LlamaTextModel.start`가 다시 띄운다. 예전에는 죽은 프로세스 객체가 남아 GPU 없는 PC에서 다른 작업이나 서버 재시작 전까지 같은 503이 반복됐다(코드 경로로 찾았고 실기 재현은 하지 않았다). 검사: `test_analysis_model.test_start_relaunches_a_server_that_died_on_its_own`(수정 전 코드에서 실패 확인).
- 요약·문제 취소(`Summaries.cancel`)가 목차 취소처럼 `BEGIN IMMEDIATE`로 읽고 고친다. 취소와 Worker의 완료 기록이 겹칠 때 취소가 반영되지 않던 틈을 막는다(재현하지 않았다).
- 요약 문체 보정(`summary_style.plain_endings`)이 공용 Kiwi를 `kiwi_lock`을 잡고 쓴다(`kiwi_analyzer`의 계약).
- 설정을 받지 못한 화면에 파일을 끌어다 놓으면 조용히 무시한다(파일 선택과 같은 동작, 예전에는 영어 TypeError 문구가 떴다).
- `korean_review.INVISIBLE_CHARACTERS`의 폭 없는 문자 3개를 글자 대신 코드 값으로 적었다(편집기가 지우면 import가 실패하던 줄).

R7에서 바꾼 구조(화면·요청은 같다):
- `analysis.js` 맨 위의 전역 `statusPoller`(목차·전체 요약의 2.5초 상태 확인 한 벌)와 `sidePanel`(JSON·표·문제 보기의 켜기·받기·닫기 한 벌, 곁 패널에는 하나만 연다). 8.6 단계 5가 후보로 남긴 `json-view.js`·`result-table.js` 통합과 폴링 공통화가 이것이다.
- `file-waveforms.js`는 검토 영역 파형 하나만 다룬다(없어진 목록 파형용 인자·분기 삭제, 공개 이름 `attach` 제거).
- `app.js`의 공용 도우미: `closeEvents`(실시간 연결을 닫고 `state.source`를 비운다), `runBusy`, `postAllowingRestart`, `clearDraft`, `draftText`, `icon`. `transcript.js`의 `segmentRows`.
- 동작 변경 1건: 작업 열기에 실패하면 작업 선택칸이 '새 작업'으로 돌아간다(예전에는 열리지 않은 작업을 가리킨 채 남았다). 직접 단언하는 검사는 없고 코드로만 확인했다.
- 브라우저에서 눈으로 보지는 않았다. Playwright(Chromium 157) 결과다.

R8의 CSS 계산값 비교 도구 `tests/css-snapshot.cjs`(수동 실행, Playwright 프로젝트 아님):
- 쓰는 법(`tests/`에서, `BANGUL_TEST_PYTHON` 지정): `node css-snapshot.cjs save before` → CSS 수정 → `node css-snapshot.cjs save after` → `node css-snapshot.cjs diff before after`. 저장 위치는 `.state/css-snapshot/`(Git 제외), 한 번 뜨는 데 이 PC에서 약 22분 걸렸다.
- 보는 것: 합성 서버 5개 시나리오(검토·생성·이력·문제·목차)의 화면 상태 31개 × 라이트·다크 × 화면 크기 10개(340~1700px), 모든 요소와 `::before`·`::after`·`::backdrop`·`::placeholder`의 계산값 전체와 위치·크기, 조작 요소 종류별 hover·focus·active(CDP 강제).
- 보지 못하는 것: 열지 않은 상태(예: 서버 종료 중 화면), 파형 그림, 스크롤바, `@keyframes`, 사용자 정의 속성 값. 그래서 지운 토큰은 따로 저장소 검색으로 참조 0건을 확인했다.
- 실행마다 다를 수 있는 것: 합성 서버의 상태 확인 응답 시점에 따라 상태 줄의 `.error` 유무가 갈린다(R8 비교의 차이 486건 전부). 차이가 나오면 요소 존재 차이인지 속성 차이인지부터 본다.
- 브라우저에서 눈으로 보지는 않았다.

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
- **문제 생성 LoRA (채택 2026-11-17):** AIHub 데이터로 학습한 문제 요청 전용 LoRA 어댑터 중 `E010-r8-lr2e-4-ep2`를 채택했다. 사용자 지시로 실험은 E011에서 멈췄고, 시드 반복과 채택 어댑터의 앱 실측은 하지 않았다. 실험·지표·선택 근거는 [finetuning/README](../finetuning/README.md)와 [QUESTION_LORA_TRAINING](QUESTION_LORA_TRAINING.md)에 있다.
  - **앱 연결 (구현 2026-11-16):** `models/text-analysis/question-lora.gguf`가 있고 공용 텍스트 모델(`SUBTITLE_TEXT_MODEL`, 기본 경로)로 띄울 때 `analysis_model.LlamaTextModel`이 llama-server를 `--lora … --lora-init-without-apply`(꺼진 채)로 띄운다. `question_generation`의 문제 생성 요청에만 `lora:[{id:0,scale:1}]`을 넣는다. 제목·요약·문제 다시 풀기 검증은 원래 모델로 한다.
  - **끄기:** 환경 변수 `SUBTITLE_QUESTION_LORA=off`면 끈다. 경로를 주면 그 파일을 쓴다.
  - **지문:** 문제 결과 지문에 어댑터 SHA256이 들어가, 어댑터가 바뀌면 문제를 다시 만든다.
  - **주의(관측, 2026-11-16):** b11789는 `--lora-init-without-apply`여도 `lora` 필드가 **없는** 요청에 어댑터를 적용한다. `/lora-adapters`가 scale 1.0으로 보이고, temperature 0 출력이 어댑터 없는 서버와 달랐다. `scale:0`을 명시한 요청은 어댑터 없는 서버와 같았다.
    - 그래서 어댑터를 올린 서버로 가는 모든 요청에 scale을 적는다. 문제 생성은 1, 그 밖(제목·목차·요약·다시 풀기)은 0이다(`_completion_body`).
    - 이 처리가 없던 첫 실측에서는 목차 요청까지 어댑터로 생성됐다. 영상 2편 모두 목차가 실패했고(생성 실패·`OUTPUT_TRUNCATED`), 그 결과 요약·문제도 실패했다.
    - 단위 테스트: `test_analysis_model.test_question_lora_is_loaded_switched_off_and_can_be_disabled`.
  - **배포(2026-11-17 사용자 결정):** 어댑터 파일(21MB)은 Git으로 배포한다. `git pull`만 하면 쓰인다. 가중치를 Git에 넣지 않는 규칙에서 이 파일 하나만 예외다(AGENTS.md, `.gitignore`). 근거와 한계는 [finetuning/README §6](../finetuning/README.md)에 있다.
  - **미구현:** 화면에서 켜고 끄기. AIHub 학습 가중치를 외부에 공개해도 되는지는 아직 확인하지 않았다(저장소 비공개 전제).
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
- **여러 명 접속 대비(제안):** [MULTI_USER_READINESS](MULTI_USER_READINESS.md). 지금 구조에서 막히는 지점과 권장 순서
- **과거 문서:** [docs/history](history/INDEX.md)(릴리스 감사, 두 영상 E2E, 폐기 설계·UI 안 포함). 당시 상태의 기록이며 현재 사양이 아니다.
