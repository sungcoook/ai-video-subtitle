"""
diagnostics.py - 실패 원인을 남기는 작은 JSONL 진단 로그와, 일반 로그용 실패 한 줄 요약.

전체 흐름에서의 위치:
  서비스가 실패를 잡으면 (1) 화면에는 정해진 안내 문구만 보이고, (2) 서버 로그에는 describe() 한 줄을,
  (3) 원인을 더 따져야 하는 기능은 ErrorLog 로 .state/*.jsonl 에 구조화된 레코드를 남긴다.
  이 파일들은 화면에 나오지 않는다. 개발자가 직접 열어 본다.

쓰는 곳 (경로는 main.build_services 가 Settings.state_dir 아래로 정한다):
  .state/summary-errors.jsonl     전체 요약 실패 (summary_service.Summaries)
  .state/question-errors.jsonl    문제 생성 실패 (Summaries 를 물려받은 question_service.Questions)
  .state/clip-retry-errors.jsonl  구간 다시 인식 실패 (clip_retry.ClipRetries)
  describe()          main, worker, batch_download, batch_routes, reset_jobs, waveforms, upload_storage, stage_times,
                      korean_review, subtitle_reflow, analysis_embedding 의 logging 호출과 GPU 실패 사유
                      (worker·analysis_embedding 이 compute_device.disable 에 넘긴다)
  exception_frames()  summary_service, clip_retry, subtitle_reflow (레코드의 호출 위치 목록)

원칙:
  - 자막 본문·모델 응답·파일 경로는 기록하지 않는다(일반 로그의 describe() 도 같다). 단계·오류 코드·호출 위치(파일명:줄)·시간만 남긴다.
    예외 문구(str(exc))도 넣지 않는다. 문구에 자막이나 파일 이름이 섞일 수 있기 때문이다.
    무엇을 레코드에 넣을지는 호출자가 정한다. 이 모듈은 받은 dict 를 그대로 쓴다(내용을 걸러 주지 않는다).
  - 한 줄은 64KiB 이하, 파일은 4MiB 를 넘으면 회전하고 이전 파일 3개(.1 .2 .3)만 남긴다(ENGINEERING 5.4).
  - 로그 쓰기에 실패해도 본 작업은 실패시키지 않는다(경고만 남긴다).

주요 공개 이름:
  exception_frames(exc, limit)  예외가 지나온 호출 위치 [{file, line, function}]
  describe(exc, limit)          'KeyError at store.py:412 batch < worker.py:520 batch' 모양의 한 줄
  ErrorLog(path).write(record)  JSONL 한 줄 덧붙이기(회전 포함)

의존: json_text.compact_json (공백 없는 JSON, 한글 그대로, NaN·무한대 거부)
"""
# 표준 라이브러리: logging(쓰기 실패 경고), threading(파일 회전·쓰기 잠금), traceback(호출 위치 추출),
# datetime(레코드의 UTC 시각), pathlib(로그 경로·파일 이름만 떼기)
import logging
import threading
import traceback
from datetime import datetime, timezone
from pathlib import Path

# 내부 모듈: 키 순서를 지키는 공백 없는 JSON 한 줄(NaN·무한대 거부)
from .json_text import compact_json


def exception_frames(exc, limit=8):
    """예외가 지나온 호출 위치 목록(마지막 limit 개). 경로·지역 변수·예외 문구는 넣지 않는다.

    입력: exc - 잡은 예외(except 절에서 받은 것이어야 __traceback__ 이 있다), limit - 남길 프레임 수
    출력: [{'file': 파일 이름만(폴더 없음), 'line': 줄 번호, 'function': 함수 이름}, ...]
          순서는 바깥 호출 → 예외가 난 곳(마지막 항목이 예외를 던진 줄)이다.
          던져진 적 없는 예외(__traceback__ 이 None)는 빈 목록이다.
    왜 파일 이름만: 전체 경로에는 사용자 계정 이름·설치 위치가 들어간다.
    """
    # extract_tb 는 가장 바깥 프레임부터 준다. 뒤에서 limit 개가 예외에 가장 가까운 프레임이다.
    frames = traceback.extract_tb(exc.__traceback__)[-limit:]
    return [dict(file=Path(frame.filename).name, line=frame.lineno, function=frame.name)
            for frame in frames]


def describe(exc, limit=3):
    """로그 한 줄용 실패 요약: 예외 종류와 마지막 호출 위치들. 예) KeyError at store.py:412 batch < worker.py:520 batch

    왜: 예외 종류만 남기면 어디서 났는지 찾을 수 없다. 경로·예외 문구(자막·파일 이름이 섞일 수 있다)는 넣지 않는다.
    호출: 여러 모듈의 logging.error·warning('... (%s)', describe(exc)) 와 compute_device.disable 의 사유.
    입력: exc - 잡은 예외, limit - 보일 호출 위치 수(기본 3)
    출력: '<예외 클래스 이름> at <파일:줄 함수> < <파일:줄 함수> ...'. 맨 앞이 예외가 난 곳이고
          '<' 뒤로 갈수록 그 함수를 부른 바깥 쪽이다. 호출 위치가 없으면 예외 클래스 이름만 돌려준다.
    """
    # exception_frames 는 바깥 → 안 순서이므로 뒤집어 "난 곳"을 맨 앞에 둔다.
    frames = reversed(exception_frames(exc, limit))
    where = ' < '.join(f"{frame['file']}:{frame['line']} {frame['function']}" for frame in frames)
    return f'{type(exc).__name__} at {where}' if where else type(exc).__name__


class ErrorLog:
    """구조화된 레코드(dict)를 한 줄 JSON 으로 덧붙이는 진단 로그. 여러 스레드에서 써도 된다.

    호출: Summaries·Questions(diagnostic_log), ClipRetries(errors). 서비스마다 파일 하나에 객체 하나를 만든다.
    파일 형식: UTF-8, 한 줄에 JSON 객체 하나(JSONL), 줄 끝은 LF. 키 순서는 호출자가 준 순서이고
               맨 뒤에 'timestamp' 가 붙는다.
    주의: 잠금(self.lock)은 이 객체 안에서만 통한다. 같은 파일에 ErrorLog 객체를 둘 만들면 회전이 엇갈릴 수 있다.
          디스크 사용 상한은 대략 MAX_BYTES × (BACKUPS + 1) 이다(약 16MiB).
    """

    MAX_BYTES = 4 * 1024 * 1024    # 이 크기를 넘으면 회전
    BACKUPS = 3                    # 남겨 둘 이전 파일 수
    MAX_LINE_BYTES = 64 * 1024     # 레코드 하나의 최대 크기
    # 세 값 모두 바이트·개수 단위다. 크기 근거는 따로 없는 경험적 값이다(검증: tests/test_whitebox_text.py).

    def __init__(self, path):
        """path - 로그 파일 경로(str·Path). 파일과 상위 폴더는 첫 write 때 만든다."""
        self.path = Path(path)
        self.lock = threading.Lock()

    def _rotate(self):
        """log → log.1 → log.2 → log.3 순으로 밀고, 가장 오래된 것은 지운다.

        호출: write (self.lock 을 잡은 채, 새 줄을 쓰기 직전)
        조건: 현재 파일이 MAX_BYTES 이상일 때만 돈다. 검사가 쓰기 전이므로 파일은 마지막 한 줄만큼
              MAX_BYTES 를 넘을 수 있다.
        순서: .3 삭제 → .2 를 .3 으로 → .1 을 .2 로 → 현재 파일을 .1 로. 높은 번호부터 옮겨야 덮어쓰지 않는다.
        실패: OSError 는 write 가 잡아 경고만 남긴다(그 레코드는 기록되지 않는다).
        """
        if not self.path.exists() or self.path.stat().st_size < self.MAX_BYTES:
            return
        # index 는 3, 2, 1 순서. 가장 오래된 것(.3)은 지우고 나머지는 번호를 하나씩 올린다.
        for index in range(self.BACKUPS, 0, -1):
            old = self.path.with_name(self.path.name + f'.{index}')
            if not old.exists():
                continue
            if index == self.BACKUPS:
                old.unlink()
            else:
                old.replace(self.path.with_name(self.path.name + f'.{index + 1}'))
        self.path.replace(self.path.with_name(self.path.name + '.1'))

    def write(self, record):
        """record 에 UTC 시각을 붙여 기록한다. 실패해도 예외를 밖으로 내보내지 않는다.

        입력: record - JSON 으로 바꿀 수 있는 dict. 호출자의 dict 는 바꾸지 않는다(복사해서 쓴다).
              같은 이름의 'timestamp' 키가 있으면 덮어쓴다.
        출력: 없음. 부작용: 상위 폴더 생성, 필요하면 회전, 파일 끝에 한 줄 추가.
        timestamp: UTC ISO 8601, 밀리초까지(예: '2026-01-02T03:04:05.678+00:00').
        기록하지 않고 경고만 남기는 경우:
          - 한 줄이 MAX_LINE_BYTES 를 넘음(ValueError)
          - NaN·무한대가 들어 있음(ValueError), JSON 으로 바꿀 수 없는 값(TypeError), 너무 큰 수 등(OverflowError)
          - 폴더·파일을 쓸 수 없음(OSError)
        주의: 경고 이름은 어느 로그 파일이든 'summary_diagnostic_write_failed' 이고 예외 종류만 붙는다
              (테스트가 이 이름을 확인한다). 경고는 'uvicorn.error' 로거로 나간다.
        """
        item = dict(record)
        item['timestamp'] = datetime.now(timezone.utc).isoformat(timespec='milliseconds')
        try:
            # 1) 잠금 밖에서 한 줄을 만들고 크기를 잰다(바이트 기준. 한글은 글자당 3바이트다).
            line = (compact_json(item) + '\n').encode('utf-8')
            if len(line) > self.MAX_LINE_BYTES:
                raise ValueError('diagnostic record exceeds size limit')
            # 2) 잠금 안에서 폴더 확인 → 회전 → 덧붙이기. 'ab' 로 열어 줄바꿈이 CRLF 로 바뀌지 않게 한다.
            with self.lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self._rotate()
                with self.path.open('ab') as stream:
                    stream.write(line)
        except (OSError, TypeError, ValueError, OverflowError) as exc:
            logging.getLogger('uvicorn.error').warning('summary_diagnostic_write_failed %s', type(exc).__name__)
