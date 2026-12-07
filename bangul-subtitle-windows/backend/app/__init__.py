# backend.app 패키지 표시 파일. 내용(코드)은 일부러 비워 둔다.
# 이 파일이 있어야 backend/app/ 안의 모듈끼리 `from .store import Store` 같은 상대 import 를 쓸 수 있다.
# 여기에 코드를 넣으면 `backend.app.<모듈>` 을 import 할 때마다(실행기의 code_version 비교 포함) 함께 실행되므로
# 비워 둔다. 앱 조립의 시작점은 main.py(create_app)다.
# 이 파일도 backend/app 아래 .py 이므로 code_version 지문에 들어간다(주석만 바꿔도 지문이 바뀐다).
