"""검사 보조 모듈 묶음: Playwright spec 의 서버·브라우저 준비(.cjs), 합성 서버 뼈대와 Store 준비(.py)."""
# Python 테스트는 `discover -s tests` 로 tests 폴더를 sys.path 에 두고 `from support.store_fixtures import ...` 로 쓴다.
# 수동 도구 run_*_browser.py 는 tests 폴더를 sys.path 에 넣은 뒤 `support.synthetic_server` 를 import 한다.
