"""
errors.py - 앱 전체가 함께 쓰는 예외 두 가지.

전체 흐름에서의 위치:
  거의 모든 백엔드 모듈(store, worker, 각 *_routes, 목차·요약·문제 서비스, file_safety, media_probe 등)이
  import 한다. 이 파일은 아무 내부 모듈도 import 하지 않으므로 순환 import 의 끝점이다.

DomainError
  사용자에게 그대로 보여 줄 수 있는 "예상된 실패"다(잘못된 요청, 상태 충돌, 파일 없음 등).
  main.py 의 예외 처리기(create_app 안의 domain_handler)가 {'detail': 메시지} 와 status(HTTP 상태 코드)로
  응답하고, 화면(frontend/app.js 의 api())은 detail 문구를 토스트로 띄운다.
  code 는 기계가 읽는 오류 코드(예: 'CONFIG_CHANGED')로, 화면 분기·진단 로그·재시도 판단에 쓴다.
  code 를 주었을 때만 속성이 생긴다. 그래서 읽는 쪽은 getattr(exc, 'code', 기본값) 으로 읽는다.

JobStopped
  사용자가 일시중지를 눌러 처리를 멈출 때 쓰는 신호다. Worker 처리 경로 안에서만 오간다:
  store.Store.complete 가 일시중지 요청을 보면 던지고, clip_retry(구간 다시 인식)도 정지 확인에서 던지며,
  worker 가 받아 acknowledge_stop 으로 정리한다.
  실패가 아니므로 화면에 오류로 보이지 않고, 작업은 'stopped' 상태가 된다.

의존: 없음(표준 Exception 만 상속)
"""


class DomainError(Exception):
    """화면에 문구 그대로 보여 줄 예상된 실패. HTTP 상태 코드와 선택적 오류 코드를 함께 싣는다.

    호출: 백엔드 전역에서 raise 한다. main.create_app 의 domain_handler 가 JSON 응답으로 바꾼다.
    입력: message - 화면에 보일 한국어 문구(str(exc) 가 이 값이다)
          status  - HTTP 상태 코드(정수, 기본 400. 404·409·410·422·503 등을 쓴다)
          code    - 기계가 읽는 오류 코드 문자열 또는 None. None 이면 code 속성 자체를 만들지 않는다.
    주의: code 속성이 없을 수 있으므로 exc.code 로 바로 읽지 않는다(AttributeError). 응답 본문의 'code' 키도
          code 가 있을 때만 붙는다.
    """

    def __init__(self, message, status=400, code=None):
        super().__init__(message)
        self.status = status
        if code is not None:
            self.code = code


class JobStopped(Exception):
    """일시중지 요청으로 STT 를 중단했다는 신호. 중간 결과는 저장하지 않는다."""
