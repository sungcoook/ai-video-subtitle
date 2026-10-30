"""
analysis_requests.py - "이 자막으로 목차를 만들어 달라"는 요청 행(analysis_requests)을 SQLite 에 남긴다.

전체 흐름에서의 위치:
  Store.complete(STT 저장 트랜잭션 안, store.analysis_registration 훅)와 Analyses.request(사용자 요청)가
  register_source 를 부른다. 요청은 pending 으로 남고, Analyses.recover 가 실행 행(analysis_runs)으로 바꾼다.

원칙:
  - 순수 SQLite 작업만 한다. 모델 준비 확인·토크나이저·네이티브 호출을 하지 않는다
    (STT 저장 트랜잭션 안에서 불리므로 느리거나 실패할 수 있는 일을 하면 안 된다).
  - 같은 (영상, 자막 revision, 원문 해시, 설정 지문, 부모 요청)이면 dedupe_key 가 같아 한 행만 생긴다.

의존:
    analysis_schema - capture_source(자막 snapshot), source_hash, snapshot_hash
"""
import hashlib
import json
import time
import uuid

from .analysis_schema import capture_source, source_hash, snapshot_hash


def register_source(db, job_id, config_fingerprint, *, parent=None):
    """지금 저장된 자막으로 pending 요청을 남기고(이미 있으면 그대로) 그 행을 dict 로 돌려준다.

    입력: db - 호출자가 연 트랜잭션의 연결, config_fingerprint - analysis_topics.fingerprint 결과
          parent - 이 요청이 대체하는 이전 요청 ID(사용자 갱신 요청일 때)
    주의: dedupe_key 는 json.dumps 기본(ensure_ascii=True)으로 만든다. 바꾸면 기존 요청과 중복된다.
    """
    source = capture_source(db, job_id)
    digest = source_hash(source.segments)
    key = hashlib.sha256(json.dumps([job_id, source.source_revision, digest, config_fingerprint, parent],
                                    separators=(',', ':')).encode()).hexdigest()
    db.execute("""INSERT OR IGNORE INTO analysis_requests
        (id,job_id,source_revision,source_kind,parent_request_id,input_hash,snapshot_hash,
         snapshot_schema_version,source_snapshot,config_fingerprint,dedupe_key,state,created)
        VALUES (?,?,?,?,?,?,?,1,?,?,?,'pending',?)""",
        (uuid.uuid4().hex, job_id, source.source_revision, source.source_kind, parent, digest,
         snapshot_hash(source), source.model_dump_json(), config_fingerprint, key, time.time()))
    return dict(db.execute('SELECT * FROM analysis_requests WHERE dedupe_key=?', (key,)).fetchone())
