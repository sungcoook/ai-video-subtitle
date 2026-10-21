# 방울자막 Windows 실행 안내

## 실행

대상 폴더 최상위의 `방울자막 실행.bat` 또는 이 폴더의 `start_windows.bat`을 더블클릭하세요. Windows CMD 창에서 Python 환경을 확인한 뒤 서버가 준비되면 Chrome으로 방울자막을 엽니다. 이미 실행 중인 서버가 있으면 새 서버를 만들지 않고 해당 화면을 엽니다.

필수 패키지가 들어 있는 기존 Python 환경을 우선 사용합니다. 적합한 환경을 찾지 못하면 Python 3.12 x64로 이 폴더의 `.venv`를 만들고 `requirements-windows.txt`에 고정된 패키지를 설치합니다. 첫 설치에는 인터넷 연결이 필요합니다. 설치가 끝난 뒤에는 포함된 모델을 사용해 서버를 오프라인으로 실행할 수 있습니다.

검은 실행 창을 닫으려면 창에서 `Ctrl+C`를 누르세요. 실행 실패 시 창에 안내가 남으며 다음 로그를 확인할 수 있습니다.

- `.state\setup.log`: Python 패키지 설치 기록
- `.state\launcher.log`: 실행기와 Chrome 기록
- `.state\server.log`: FastAPI/Uvicorn 서버 기록

Python이 없다면 Python 3.12 x64를 설치하세요. Chrome을 찾지 못한 경우 Chrome을 설치한 뒤 다시 실행하거나 로그에 표시된 localhost 주소를 브라우저에서 여세요.

## 모델과 기능

인식 모델 버튼은 아래 순서이며, 새 작업의 기본 선택은 **Large-v3 Turbo**입니다.

1. **Komix v2**: `seastar105/whisper-medium-komixv2`를 CTranslate2 int8로 변환한 한국어 특화 모델 (`models/komix-medium`).
2. **Large-v3 Turbo**: 기존 `mobiuslabsgmbh/faster-whisper-large-v3-turbo` 모델 (`models/turbo`).
3. **Qwen3-ASR 0.6B**: 공식 `Qwen/Qwen3-ASR-0.6B-hf` Transformers 체크포인트 (`models/qwen3-asr`). 정확한 자막 시각을 위해 `Qwen/Qwen3-ForcedAligner-0.6B-hf`도 사용합니다 (`models/qwen3-aligner`).

일반 Small·Medium·Large-v3 모델은 선택 항목과 로컬 가중치에서 제거했습니다. 과거 자막 이력과 편집·다운로드는 유지되지만 제거한 모델로 다시 추론하려면 해당 모델을 별도로 복원해야 합니다.

Whisper 모델은 CPU/CTranslate2 int8로, Qwen은 CPU/PyTorch 동적 int8로 실행합니다. Qwen은 최대 20초의 음성 창마다 인식·단어 정렬을 마친 후 체크포인트를 저장합니다. 중단 후 재개하면 확정된 창을 재사용하며, 정렬 시각을 얻지 못하면 임의의 시각을 만들지 않고 오류를 표시합니다.

현재 PC에서는 앱 폴더의 `.venv`와 준비된 모델을 사용해 오프라인으로 실행합니다. GitHub에는 가중치(`model.bin`, `model.safetensors`)를 올리지 않습니다. 새 PC에서는 `setup_windows.bat`과 `download_models.bat`을 실행해 환경과 모델을 한 번 준비하세요. 다운로드는 `download_models.py`에 고정한 Hugging Face 버전과 SHA256으로 확인하며, Komix는 로컬 변환 후 중복 원본 가중치를 삭제합니다. 실행 중에는 모델을 내려받지 않습니다.

현재 배포 폴더에는 FFmpeg 실행 파일이 없습니다. 자막 편집과 자막 파일 다운로드는 사용할 수 있지만, 자막을 영상에 입혀 MP4로 내보내는 기능은 `subtitles/libass` 필터가 포함된 Windows FFmpeg가 준비되기 전까지 사용할 수 없습니다. 기존 Windows용 FFmpeg가 PATH에 있으면 앱이 이를 확인합니다.

사용자 작업 파일과 SQLite DB는 이 폴더의 `workspace`에 저장됩니다. 첫 실행 때 `workspace/dictionaries/korean_terms.csv`가 없으면 기존 로컬 사전이나 기본 CSV 템플릿에서 초기화하며, 이미 있는 사전은 덮어쓰지 않습니다. 앱을 업데이트하거나 다시 압축을 풀 때 이 폴더를 보존하세요.

영상 목록의 완료 상태는 `처리완료(00분 00초)` 형식으로 소요 시간을 함께 표시합니다. 별도 시간 열을 만들지 않으며, 긴 파일명은 한 줄에서 말줄임 처리합니다. DB에 보관된 시작·완료 시각을 사용하므로 새로고침하거나 과거 작업을 다시 열어도 표시됩니다. 시각 기록이 없는 완료 영상은 `처리완료`로 표시합니다. 일시중지 후 재개한 영상은 마지막 재개부터 완료까지의 시간이며, 일시중지 이전의 시간은 합산하지 않습니다.
