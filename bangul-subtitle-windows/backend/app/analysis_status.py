"""
analysis_status.py - 영상 하나의 목차 상태를 읽어 "지금 화면에 보여 줄 목차가 있는가"를 판정한다.

전체 흐름에서의 위치:
  GET /api/videos/{id}/analysis (Analyses.status) → current() → 검토 화면의 목차 카드(frontend/analysis.js)
  목차 다운로드·일괄 ZIP(analysis_routes, batch_download)도 current(required=True) 로 결과를 꺼낸다.

판정 원칙 ("현재 결과"의 조건, R-07):
  저장된 completed 실행이 있고, 아래가 모두 지금 자막과 일치해야 화면에 보여 준다.
    1. 결과 형식이 schema v5(anchor 목차: 제목·소제목·구간 요약)
    2. 자막 저장 revision, 자막 내용 해시(input_hash), 고정 입력 해시(snapshot_hash)
    3. 파이프라인 이름(PIPELINE_V2)과 모델 신원·설정 지문
  하나라도 다르면 결과는 숨기고 status='stale'(갱신 필요)로 알린다.
  이전 형식(v1~v4)의 옛 결과도 여기서 stale 이 되어, 사용자가 다시 생성하면 된다.

의존:
    analysis_schema - capture_source, source_hash, snapshot_hash
    analysis_topics - PIPELINE_V2
"""
import json

from .errors import DomainError

# 화면에 보여 줄 수 있는 목차 결과 형식. v1~v3 읽기 호환은 2026-10-31에, v4(Harrier DP)는 2026-11-01에 끝났다.
CURRENT_SCHEMA = 5


def stored_json(value):
    """analysis_runs 의 identity·checkpoint·result 열에 저장하는 JSON 문자열.

    identity 는 저장된 문자열과 그대로 비교하므로, 이미 저장된 행과 바이트까지 같은 형식을 유지해야 한다.
    """
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def current(db, job_id, required=False, identity=None, config_fingerprint=None):
    """job_id 영상의 목차 상태 사전을 돌려준다.

    입력: db - 열린 SQLite 연결(호출자가 BEGIN 으로 읽기 일관성을 잡는다)
          required - True 면 현재 결과가 없을 때 409 를 던진다(다운로드용)
          identity, config_fingerprint - 지금 모델의 신원·설정 지문. None 이면 비교하지 않는다
    출력: {'status', 'available', 'result', 'freshness', 'phase', 'latest_run', ...}
          frontend/analysis.js 가 status·freshness 로 "생성 중 / 완료 / 갱신 필요" 를 표시한다.
    """
    from .analysis_schema import SourceContractError, capture_source, snapshot_hash, source_hash
    from .analysis_topics import PIPELINE_V2

    job = db.execute('SELECT revision FROM jobs WHERE id=?', (job_id,)).fetchone()
    if not job:
        raise DomainError('영상을 찾을 수 없습니다.', 404)
    latest = db.execute('SELECT * FROM analysis_runs WHERE job_id=? ORDER BY analysis_revision DESC LIMIT 1',
                        (job_id,)).fetchone()
    saved = db.execute("SELECT * FROM analysis_runs WHERE job_id=? AND state='completed' "
                       'ORDER BY analysis_revision DESC LIMIT 1', (job_id,)).fetchone()
    result = json.loads(saved['result']) if saved else None

    # ── 1. 저장된 결과가 지금 자막·모델과 맞는지 ──
    ready = False
    if result and result.get('schema_version') == CURRENT_SCHEMA:
        try:
            source = capture_source(db, job_id)
            ready = (saved['source_revision'] == job['revision']
                     and saved['input_hash'] == source_hash(source.segments)
                     and result['snapshot_hash'] == snapshot_hash(source)
                     and saved['pipeline'] == PIPELINE_V2
                     and (identity is None or saved['identity'] == stored_json(identity))
                     and (config_fingerprint is None or saved['config_fingerprint'] == config_fingerprint))
        except SourceContractError:
            ready = False

    # ── 2. 화면 표시 상태 ──
    status = latest['state'] if latest else 'unavailable'
    if saved and not ready and status not in ('queued', 'running'):
        status = 'stale'
    elif ready and status not in ('queued', 'running', 'failed', 'cancelled'):
        status = 'completed'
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
    pending = db.execute("SELECT id,blocked_reason FROM analysis_requests WHERE job_id=? AND state='pending' "
                         'ORDER BY created DESC LIMIT 1', (job_id,)).fetchone()
    if pending:
        public.update(status='queued', execution_status='pending',
                      phase='waiting_resource' if pending['blocked_reason'] else 'waiting_worker',
                      blocked_reason=pending['blocked_reason'], request_id=pending['id'])
    if required and not ready:
        raise DomainError('현재 저장 자막의 목차가 준비되지 않았습니다. 생성 또는 갱신 후 내려받아주세요.', 409)
    return public
