# Windows 업무망 배포 및 한국어 Turbo 모델 배치

## 현재 사전 전용 검수의 오프라인 구성 (2026-10-14 안정화)

웹사이트에서 Kiwi 자동 검수는 제거했습니다. Python 표준 라이브러리 csv/정규식으로 backend/dictionaries/korean_terms.csv를 읽습니다. **UTF-8 BOM, incorrect,correct 두 열**을 유지하여 반입합니다(reason 제거). 기존 JSON은 보관 자료이며 운영 기본 사전은 CSV입니다. Kiwi 패키지는 실행에 필요하지 않습니다. 사전 읽기/수정 권한·클릭 초안 교정·다음 요청 hot reload는 유지합니다. Excel에서는 CSV UTF-8(쉼표로 분리)로 저장하고 파일 잠금 오류 시 닫고 재검수하세요. 추가 패키지가 필요하지 않습니다.

## 이전 Kiwi 검수 의존성 안내 (이력, 현재 실행에는 불필요)

아래 Kiwi 설치·진단 명령은 과거 개발 기록입니다. 현재 사이트 준비 절차로 실행하지 마세요.

용어 사전 `backend/dictionaries/korean_terms.json`도 함께 반입합니다. UTF-8의 로컬 오인식 검토 매핑이며 Kiwi 모델 데이터나 형태소 사용자 사전과 다릅니다. 읽기 권한이 필요하고 담당자가 VS Code로 수정하려면 파일 쓰기 권한이 필요합니다. 다음 검수 요청에서 내용 변경을 감지하므로 서버 재시작이 필요 없습니다. 외부 API·추가 모델·유사도 라이브러리는 사용하지 않습니다. 구조와 예시는 README를 참조합니다.

기존 환경에 설치된 `kiwipiepy==0.24.0`, `kiwipiepy_model==0.24.0`을 사용합니다. 이번 개발에서는 패키지 설치나 새로운 모델 다운로드를 하지 않았습니다. `backend/requirements.txt`에 두 버전을 명시했습니다. Kiwi가 제공하는 CoNg 데이터는 `kiwipiepy_model` 패키지에 포함되며 Whisper 모델 폴더와 별개입니다. `num_workers=1`로 재사용하고 웹 앱 프로세스당 한 검수만 실행합니다. 첫 검수 때 초기화되므로 첫 요청이 조금 더 느릴 수 있습니다.

업무망 반입 시 Python 버전·운영체제·CPU 아키텍처에 맞는 kiwipiepy wheel, kiwipiepy_model 및 관련 의존성(numpy, tqdm)을 기존 오프라인 wheel 묶음에 포함해야 합니다. Windows 바이너리를 Linux로 복사해서 사용하는 방식은 지원하지 않습니다. 모델 패키지 파일과 패키지의 라이선스·저작권 고지를 함께 보존합니다. 현재 환경에 데이터가 이미 있으므로 실행 중 외부 인터넷이나 AI API에 접속하지 않습니다.

승인된 패키지 묶음을 준비한 후 설치할 PC에서 사용하는 명령 예시(이번 작업에서 실행하지 않음):

```cmd
"C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe" -m pip install --no-index --find-links wheelhouse -r backend\requirements.txt
"C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe" -c "from importlib.metadata import version; from kiwipiepy import Kiwi; print(version('kiwipiepy')); print(Kiwi(num_workers=1).space('한국어 자막 검수'))"
```

기존 KNLM 파일은 이 설치 환경에 포함되지 않으므로 `model_type='knlm'`로 바꾸지 않습니다. 검수 기능 오류가 발생해도 Whisper 추론·자막 편집·저장에는 영향을 주지 않도록 분리했습니다. 일반 서버 명령과 포트는 기존과 같습니다.

현재 Python/FastAPI/faster-whisper 구성을 유지합니다. Node.js 및 외부 폰트 CDN은 필요하지 않습니다. 실행 명령과 Conda 사용법은 README를 참조합니다. faster-whisper 1.2.1과 기존 CPU/int8 설정은 변경하지 않았습니다.

현재 운영 Turbo는 기존 일반 `mobiuslabsgmbh/faster-whisper-large-v3-turbo`로 복구했습니다. 기존 캐시를 재사용하며 새 다운로드는 필요하지 않습니다. 아래 한국어 모델 준비 절차는 보관된 실험 모델에 대한 이전 안내이고 운영 버튼에는 연결하지 않습니다.

## 모델 구성

| 버튼 | 저장소 | 기본 로컬 위치 |
|---|---|---|
| Small | Systran/faster-whisper-small | models/small 또는 기존 HF 캐시 |
| Medium | Systran/faster-whisper-medium | models/medium 또는 기존 HF 캐시 |
| Large | Systran/faster-whisper-large-v3 | models/large-v3 또는 기존 HF 캐시 |
| Turbo | mobiuslabsgmbh/faster-whisper-large-v3-turbo | models/turbo 또는 기존 HF 캐시 |
| 보관된 한국어 모델 | ghost613/faster-whisper-large-v3-turbo-korean | models/whisper-large-v3-turbo-korean-ct2 |

보관된 한국어 모델은 [한국어 Whisper Large-v3 Turbo의 CTranslate2 변환 모델](https://huggingface.co/ghost613/faster-whisper-large-v3-turbo-korean)이며 현재 Turbo 버튼에는 연결하지 않습니다. 일반 Turbo의 한국어 전사는 language="ko", task="transcribe"를 유지합니다.

## 인터넷 사용이 승인된 준비 PC에서 다운로드

이 작업에서는 이미 다운로드된 파일을 검증하여 사용했으며 다시 다운로드하지 않았습니다. 아래 명령은 새 PC 준비용 안내이며 필요한 경우에만 실행합니다. Python은 기존 환경 `C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe`를 사용합니다. huggingface_hub는 현재 환경에 설치되어 있으며 이번 작업에서 패키지 설치/업데이트는 하지 않았습니다.

프로젝트 루트에서 Python에 다음 코드를 전달하거나 실행합니다. 개발 PC의 절대 모델 경로를 소스에 넣지 않습니다.

```python
from pathlib import Path
from huggingface_hub import snapshot_download

snapshot_download(
    repo_id="ghost613/faster-whisper-large-v3-turbo-korean",
    revision="24ac9326be16e128adb4c855f5a91cf457deb856",
    local_dir=Path.cwd() / "models" / "whisper-large-v3-turbo-korean-ct2",
    allow_patterns=[
        "model.bin", "config.json", "tokenizer.json", "tokenizer_config.json",
        "preprocessor_config.json", "vocabulary.json",
    ],
)
```

revision은 현재 검증한 다운로드의 커밋입니다. 다른 revision을 사용하려면 별도 검증 후 배치합니다. 다운로드가 불완전하면 앱은 자동으로 다시 다운로드하지 않습니다.

검증한 model.bin은 3,235,743,489바이트이며 SHA-256은 다음과 같습니다.

```text
25f31e48d39d63bf750d6e5ac477f95d29e91b0c8e95bf364da7e17caf631a05
```

PowerShell 확인 예:

```powershell
Get-FileHash -Algorithm SHA256 '.\models\whisper-large-v3-turbo-korean-ct2\model.bin'
```

6개 파일이 모두 비어 있지 않아야 합니다. JSON 파일은 유효한 JSON이어야 하며 실제 CTranslate2 CPU/int8 로딩도 확인합니다. 이번 검증은 각 파일을 기존 Hugging Face 다운로드 메타데이터의 SHA-256/LFS 또는 Git blob 해시와 비교했습니다.

## 업무망 PC로 반입

1. 소스, 승인된 Python 환경 또는 오프라인 wheel 묶음, 기존 FFmpeg·라이선스, 로컬 폰트를 준비합니다. 패키지 설치가 필요한 새 PC에서는 승인된 묶음으로 `pip install --no-index --find-links <wheel폴더> -r backend/environment-lock.txt`를 사용합니다.
2. 위 6개 모델 파일을 프로젝트 `models/whisper-large-v3-turbo-korean-ct2/`에 복사합니다. 가능하면 `.cache/huggingface/download/*.metadata`도 함께 복사하여 다운로드 revision 이력을 유지합니다. 메타데이터 없이 6개 파일만 있어도 추론은 가능하고 정확한 repo ID는 기록되지만 revision은 미상으로 표시됩니다.
3. Small/Medium/Large는 기존 모델을 각각 models/small, models/medium, models/large-v3에 배치하거나 기존 SUBTITLE_MODEL_* 환경 변수로 경로를 지정합니다. 기존 파일을 한국어 Turbo로 덮어쓰지 않습니다.
4. 과거 일반 Turbo 작업을 재시도할 필요가 있으면 기존 모델/캐시도 보존합니다. models/turbo, 기존 mobiuslabsgmbh 캐시 또는 SUBTITLE_MODEL_TURBO_LEGACY 경로를 사용합니다. 이 모델은 새 Turbo 작업의 대체 모델로 사용되지 않습니다.
5. 기존 작업 이력을 이식할 때는 data·uploads·outputs와 outputs/model_metadata도 함께 보존합니다. 새 작업 repo ID는 기존 DB model 필드에 저장되므로 선택적 revision 파일이 없어져도 일반 Turbo로 잘못 바뀌지 않습니다. 이번 변경은 DB 스키마나 기존 행을 수정하지 않습니다.

선택적 상대 경로 설정 및 실행:

```powershell
# 먼저 이식한 프로젝트 루트로 이동합니다.
# 기존 HF 캐시 사용 시 SUBTITLE_MODEL_TURBO를 설정하지 않습니다.
# 다른 PC에 일반 모델을 복사한 경우에만 사용: $env:SUBTITLE_MODEL_TURBO = 'models\turbo'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
& 'C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe' -B -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

다른 Conda 설치 위치라면 실행 Python 경로만 해당 환경으로 바꿉니다. SUBTITLE_MODEL_TURBO는 생략하면 프로젝트 기준 기본 폴더를 사용합니다. 상대 경로는 현재 셸 위치가 아니라 소스 프로젝트 루트 기준으로 해석됩니다. 모든 실제 모델 생성은 로컬 폴더와 local_files_only=True를 사용하며 추론 중 외부 다운로드를 하지 않습니다.

Chrome 접속: http://127.0.0.1:8000. 종료: 실행 터미널 Ctrl+C. 모델 파일 미준비 시 Turbo는 사용 불가이며 툴팁과 시작 API 오류에 이유를 표시합니다. 로딩 실패 작업은 실패 상태와 정확한 모델 ID를 표시하며 다른 모델로 대체하지 않습니다.

models/와 outputs/는 기존 .gitignore로 제외됩니다. 모델/캐시/실제 영상/자막/작업 DB를 GitHub에 올리지 않습니다.
