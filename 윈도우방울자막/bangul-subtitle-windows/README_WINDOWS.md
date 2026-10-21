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

인식 모델은 **Faster Whisper Large-v3 Turbo** (`mobiuslabsgmbh/faster-whisper-large-v3-turbo`) 하나로 고정합니다. 모델 선택 UI는 없으며, CPU/CTranslate2 int8로 실행합니다.

Komix·Qwen 모델과 관련 파일은 제거했습니다. 과거 자막의 조회·편집·다운로드는 유지하며, 새 추론은 Turbo만 사용합니다.

GitHub에는 모델 가중치를 올리지 않습니다. 새 PC에서는 `setup_windows.bat`과 `download_models.bat`으로 환경과 Turbo 모델만 한 번 준비하세요. 다운로드 도구는 고정한 revision과 SHA256을 검증합니다. 실행 중에는 모델을 내려받지 않습니다.

현재 배포 폴더에는 FFmpeg 실행 파일이 없습니다. 자막 편집과 자막 파일 다운로드는 사용할 수 있지만, 자막을 영상에 입혀 MP4로 내보내는 기능은 `subtitles/libass` 필터가 포함된 Windows FFmpeg가 준비되기 전까지 사용할 수 없습니다. 기존 Windows용 FFmpeg가 PATH에 있으면 앱이 이를 확인합니다.

사용자 작업 파일과 SQLite DB는 이 폴더의 `workspace`에 저장됩니다. 첫 실행 때 `workspace/dictionaries/korean_terms.csv`가 없으면 기존 로컬 사전이나 기본 CSV 템플릿에서 초기화하며, 이미 있는 사전은 덮어쓰지 않습니다. 앱을 업데이트하거나 다시 압축을 풀 때 이 폴더를 보존하세요.

영상 목록의 완료 상태는 `처리완료(00분 00초)` 형식으로 소요 시간을 함께 표시합니다. 별도 시간 열을 만들지 않으며, 긴 파일명은 한 줄에서 말줄임 처리합니다. DB에 보관된 시작·완료 시각을 사용하므로 새로고침하거나 과거 작업을 다시 열어도 표시됩니다. 시각 기록이 없는 완료 영상은 `처리완료`로 표시합니다. 일시중지 후 재개한 영상은 마지막 재개부터 완료까지의 시간이며, 일시중지 이전의 시간은 합산하지 않습니다.
