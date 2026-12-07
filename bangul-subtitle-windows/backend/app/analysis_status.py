"""
analysis_status.py - 영상 하나의 목차 상태를 읽어 "지금 화면에 보여 줄 목차가 있는가"를 판정한다.

전체 흐름에서의 위치:
  GET /api/videos/{id}/analysis (Analyses.status) → current() → 검토 화면의 목차 카드(frontend/analysis.js)
  목차 다운로드(analysis_routes.download)와 일괄 ZIP(batch_download)은 current(required=True) 로 결과를 꺼낸다.
  수정 모드 저장(analysis_overview.save)과 일괄 다운로드 계획도 current() 로 "지금 고쳐도·받아도 되는
  결과인가"를 본다. Analyses.request 는 새 요청이 필요 없을 때 current() 값을 그대로 응답한다.

판정 원칙 ("현재 결과"의 조건, ENGINEERING 2장 R-07·7.1 수정과 신선도):
  저장된 completed 실행이 있고, 아래가 모두 지금 자막과 일치해야 화면에 보여 준다.
    1. 결과 형식이 schema v5(anchor 목차: 제목·소제목·구간 요약)
    2. 자막 구성(영상·줄 ID·시각·빈 줄, layout_matches). 문구만 고친 저장은 결과를 낡게 하지 않는다
    3. 파이프라인 이름(PIPELINE_V2)과 모델 신원·설정 지문
  하나라도 다르면 결과는 숨기고 status='stale'(갱신 필요)로 알린다.
  schema_version 이 5 가 아닌 옛 결과도 여기서 stale 이 되어, 사용자가 다시 생성하면 된다(읽기 호환은 없다).

핵심 원칙:
  - 읽기만 한다. 어떤 행도 고치지 않는다.
  - "가장 최근 실행(latest)"과 "가장 최근 완료 실행(saved)"을 따로 본다. 새 실행이 돌거나 실패해도
    이전에 완료한 결과가 여전히 지금 자막에 맞으면 계속 보여 준다.
  - 결과 단위는 영상 한 개다.

주요 공개 함수:
  current(db, job_id, ...) - 목차 상태 사전
  stored_json(value)       - analysis_runs 에 쓰는 JSON 문자열 형식(identity 비교의 기준)

의존:
    analysis_schema - layout_matches (지연 import)
    analysis_topics - PIPELINE_V2 (지연 import)
    analysis_compat - SCHEMA_VERSION
    errors          - DomainError (404·409)
  이 파일을 쓰는 모듈: analysis_service, analysis_routes, analysis_overview, batch_download
"""
import json   # 저장된 result 열 읽기와 stored_json 형식

from .analysis_compat import SCHEMA_VERSION as CURRENT_SCHEMA   # 화면에 보여 줄 수 있는 목차 결과 형식
from .errors import DomainError   # 화면 문구를 그대로 보여 주는 오류


def stored_json(value):
    """analysis_runs 의 identity·checkpoint·result 열에 저장하는 JSON 문자열.

    identity 는 저장된 문자열과 그대로 비교하므로, 이미 저장된 행과 바이트까지 같은 형식을 유지해야 한다.

    형식: 한글을 \\uXXXX 로 바꾸지 않고(ensure_ascii=False), 키를 정렬하고, 구분자 뒤 공백을 두지 않는다.
          예: {'b': 1, 'a': '가'} → '{"a":"가","b":1}'
    호출: Analyses(identity·checkpoint·result 쓰기), current(identity 비교), analysis_overview.save(고친 result 쓰기).
    주의: 인자를 하나라도 바꾸면 그 전에 저장된 모든 완료 결과의 identity 가 맞지 않아 '갱신 필요'가 된다.
    """
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def current(db, job_id, required=False, identity=None, config_fingerprint=None):
    """job_id 영상의 목차 상태 사전을 돌려준다.

    호출: Analyses.status·request(화면 상태), analysis_routes.download(required=True),
          analysis_overview.save(수정 저장 전 확인), batch_download(일괄 계획·ZIP 의 목차 포함 여부).
    입력: db - 열린 SQLite 연결(호출자가 BEGIN 으로 읽기 일관성을 잡는다)
          required - True 면 현재 결과가 없을 때 409 를 던진다(다운로드용)
          identity, config_fingerprint - 지금 모델의 신원·설정 지문. None 이면 비교하지 않는다
    출력: {'status', 'available', 'result', 'freshness', 'phase', 'latest_run', ...}
          frontend/analysis.js 가 status·freshness 로 "생성 중 / 완료 / 갱신 필요" 를 표시한다.
      status            - 화면 대표 상태: unavailable(실행 없음) / queued / running / completed / failed /
                          cancelled / stale(완료 결과는 있으나 지금 자막·모델과 맞지 않음)
      available         - 지금 보여 줄 결과가 있는가(아래 ready)
      result            - available 일 때만 결과 사전(schema v5), 아니면 None
      source_revision   - 지금 저장된 자막 revision(jobs.revision)
      completed_source_revision - 가장 최근 완료 결과가 쓴 자막 revision(없으면 None)
      run_id / progress / error / phase - 가장 최근 실행의 값(실행이 없으면 None·0·None·None)
      freshness         - 'current'(맞는 결과 있음) / 'stale'(완료 결과는 있으나 낡음) / 'none'(완료 결과 없음)
      execution_status  - 가장 최근 실행의 state 그대로. 실행이 없으면 'none', 대기 요청이 있으면 'pending'
      km101_ready / km101_reason - 내보내기 가능 여부와 불가 사유. 지금 코드에서는 available 과 늘 같고,
                          사유는 None 또는 'analysis_unavailable' 뿐이다
      latest_run        - 가장 최근 실행의 {id, state, phase, error_code, error}(없으면 None)
      blocked_reason / request_id - 대기 요청(pending)이 있을 때만 들어간다
    실패: 영상이 없으면 404, required=True 인데 현재 결과가 없으면 409 DomainError.
    주의: db 가 트랜잭션 밖이면 revision 이 달라진 결과가 모두 stale 로 보인다(layout_matches 주의 참고).
          identity·config_fingerprint 를 넘기지 않으면 모델·설정이 바뀐 결과도 현재 결과로 본다.
    """
    from .analysis_schema import layout_matches
    from .analysis_topics import PIPELINE_V2

    job = db.execute('SELECT revision FROM jobs WHERE id=?', (job_id,)).fetchone()
    if not job:
        raise DomainError('영상을 찾을 수 없습니다.', 404)
    # latest: 상태와 무관하게 가장 최근 실행(진행·실패 표시용). saved: 가장 최근 완료 실행(보여 줄 결과 후보).
    # 둘은 같은 행일 수도, 다른 행일 수도 있다(완료 뒤 새 실행이 실패·취소된 경우).
    latest = db.execute('SELECT * FROM analysis_runs WHERE job_id=? ORDER BY analysis_revision DESC LIMIT 1',
                        (job_id,)).fetchone()
    saved = db.execute("SELECT * FROM analysis_runs WHERE job_id=? AND state='completed' "
                       'ORDER BY analysis_revision DESC LIMIT 1', (job_id,)).fetchone()
    result = json.loads(saved['result']) if saved else None

    # ── 1. 저장된 결과가 지금 자막·모델과 맞는지 ──
    # 순서대로: 결과 형식(schema v5) → 그 결과를 만든 요청 행이 남아 있음 → 자막 구성이 같음(layout_matches,
    # 고정 입력은 요청 행의 source_snapshot) → 파이프라인 이름 → 모델 신원(저장 문자열 그대로 비교) → 설정 지문.
    ready = False
    if result and result.get('schema_version') == CURRENT_SCHEMA:
        request = db.execute('SELECT source_snapshot FROM analysis_requests WHERE id=?',
                             (saved['request_id'],)).fetchone()
        ready = (request is not None
                 and layout_matches(db, job_id, saved['source_revision'], request['source_snapshot'])
                 and saved['pipeline'] == PIPELINE_V2
                 and (identity is None or saved['identity'] == stored_json(identity))
                 and (config_fingerprint is None or saved['config_fingerprint'] == config_fingerprint))

    # ── 2. 화면 표시 상태 ──
    # 기본은 가장 최근 실행의 state 다. 그 위에 두 가지를 덮는다.
    #   낡은 완료 결과만 있고 진행 중 실행이 없다 → 'stale'. 가장 최근 실행이 failed·cancelled 여도 stale 이 된다
    #     (그 실행의 오류는 error·latest_run 으로 따로 나간다).
    #   맞는 결과가 있고 가장 최근 실행이 진행·실패·취소가 아니다 → 'completed'.
    #     맞는 결과가 있는데 최근 실행이 failed·cancelled 면 status 는 그대로 두고 available·result 로 결과를 준다.
    status = latest['state'] if latest else 'unavailable'
    if saved and not ready and status not in ('queued', 'running'):
        status = 'stale'
    elif ready and status not in ('queued', 'running', 'failed', 'cancelled'):
        status = 'completed'
    # 화면으로 나가는 사전. 실행 행의 내부 열(checkpoint·identity·input_hash 등)은 싣지 않는다.
    public = {
        'status': status,
        'available': ready,
        'source_revision': job['revision'],
        'result': result if ready else None,
        'run_id': latest['id'] if latest else None,
        'progress': latest['progress'] if latest else 0,
        'error': latest['error'] if latest else None,
        'completed_source_revision': saved['source_revision'] if saved else None,
        'freshness': 'current' if ready else 'stale' if saved else 'none',
        'execution_status': latest['state'] if latest else 'none',
        'km101_ready': ready,
        'km101_reason': None if ready else 'analysis_unavailable',
        'phase': latest['phase'] if latest else None,
        'latest_run': dict(id=latest['id'], state=latest['state'], phase=latest['phase'],
                           error_code=latest['error_code'], error=latest['error']) if latest else None,
    }

    # ── 3. 아직 실행으로 바뀌지 않은 요청(analysis_requests.pending)이 있으면 "대기 중" ──
    # 대기 요청이 위에서 정한 status 를 덮는다(이전 결과가 completed·failed 여도 queued 로 보인다).
    # phase: 보류 사유(blocked_reason: CONFIG_CHANGED·MODEL_MISSING)가 있으면 'waiting_resource',
    #        없으면 'waiting_worker'(Worker 차례를 기다리는 중). available·result 는 덮지 않으므로
    #        맞는 이전 결과가 있으면 대기 중에도 계속 보인다.
    pending = db.execute("SELECT id,blocked_reason FROM analysis_requests WHERE job_id=? AND state='pending' "
                         'ORDER BY created DESC LIMIT 1', (job_id,)).fetchone()
    if pending:
        public.update(status='queued', execution_status='pending',
                      phase='waiting_resource' if pending['blocked_reason'] else 'waiting_worker',
                      blocked_reason=pending['blocked_reason'], request_id=pending['id'])
    # 다운로드 경로(required=True)는 낡은 결과를 내보내지 않는다. 문구는 화면에 그대로 보인다.
    if required and not ready:
        raise DomainError('현재 저장 자막의 목차가 준비되지 않았습니다. 생성 또는 갱신 후 내려받아주세요.', 409)
    return public
