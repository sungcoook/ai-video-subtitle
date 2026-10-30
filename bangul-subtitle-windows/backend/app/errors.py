"""
errors.py - 앱 전체가 함께 쓰는 예외 두 가지.

DomainError
  사용자에게 그대로 보여 줄 수 있는 "예상된 실패"다(잘못된 요청, 상태 충돌, 파일 없음 등).
  main.py 의 예외 처리기가 {'detail': 메시지} 와 status(HTTP 상태 코드)로 응답하고,
  화면(frontend/app.js 의 api())은 detail 문구를 토스트로 띄운다.
  code 는 기계가 읽는 오류 코드(예: 'CONFIG_CHANGED')로, 화면 분기·진단 로그·재시도 판단에 쓴다.

JobStopped
  사용자가 일시중지를 눌러 음성 인식을 멈출 때 Worker 안에서만 쓰는 신호다.
  실패가 아니므로 화면에 오류로 보이지 않고, 작업은 'stopped' 상태가 된다.
"""


class DomainError(Exception):
    def __init__(self, message, status=400, code=None):
        super().__init__(message)
        self.status = status
        if code is not None:
            self.code = code


class JobStopped(Exception):
    """일시중지 요청으로 STT 를 중단했다는 신호. 중간 결과는 저장하지 않는다."""
