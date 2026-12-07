# backend 패키지 표시 파일. 내용(코드)은 일부러 비워 둔다.
# 이 파일이 있어야 앱 폴더(bangul-subtitle-windows/)를 기준으로 `backend.app.main`, `backend.app.config` 같은
# 점 경로 import 가 된다. run_windows.py(uvicorn 으로 create_app 띄우기·code_version 비교), prepare_gpu.py,
# download_models.py, tests/ 가 모두 이 경로로 백엔드를 불러온다.
# 실제 서버 코드는 하위 패키지 backend/app/ 에 있다.
