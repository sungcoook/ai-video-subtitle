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

이 폴더의 `models`에는 `small`, `medium`, `large-v3`, `turbo` 모델 디렉터리가 있습니다. 앱은 이 폴더를 직접 사용하며 실행 중 모델을 내려받지 않도록 설정되어 있습니다. 추론은 CPU에서 동작하도록 설정됩니다. 영상 하나를 실제로 전사해 Windows 추론 호환성을 확인한 것은 아닙니다. GitHub 커밋에는 용량이 큰 모델 가중치(`model.bin`)를 포함하지 않으므로, 저장소를 새로 내려받은 경우 별도 보관한 모델 가중치를 해당 모델 디렉터리에 복원해야 자막 생성이 가능합니다. 현재 로컬 폴더의 가중치는 유지됩니다.

현재 배포 폴더에는 FFmpeg 실행 파일이 없습니다. 자막 편집과 자막 파일 다운로드는 사용할 수 있지만, 자막을 영상에 입혀 MP4로 내보내는 기능은 `subtitles/libass` 필터가 포함된 Windows FFmpeg가 준비되기 전까지 사용할 수 없습니다. 기존 Windows용 FFmpeg가 PATH에 있으면 앱이 이를 확인합니다.

사용자 작업 파일과 SQLite DB는 이 폴더의 `workspace`에 저장됩니다. 첫 실행 때 `workspace/dictionaries/korean_terms.csv`가 없으면 기존 로컬 사전이나 기본 CSV 템플릿에서 초기화하며, 이미 있는 사전은 덮어쓰지 않습니다. 앱을 업데이트하거나 다시 압축을 풀 때 이 폴더를 보존하세요.
