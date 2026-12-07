"""
analysis_requests.py - "이 자막으로 목차를 만들어 달라"는 요청 행(analysis_requests)을 SQLite 에 남긴다.

전체 흐름에서의 위치:
  Store.complete(STT 저장 트랜잭션 안, store.analysis_registration 훅), Analyses.request(사용자 요청),
  output_stage(일시중지 중 생성 범위를 목차 이상으로 올릴 때)가 register_source 를 부른다.
  요청은 pending 으로 남고, Analyses.recover 가 실행 행(analysis_runs)으로 바꾼다.
  테이블 정의와 열의 뜻은 analysis_schema.ensure_request_schema 에 있다.

원칙:
  - 순수 SQLite 작업만 한다. 모델 준비 확인·토크나이저·네이티브 호출을 하지 않는다
    (STT 저장 트랜잭션 안에서 불리므로 느리거나 실패할 수 있는 일을 하면 안 된다).
  - 같은 (영상, 자막 revision, 원문 해시, 설정 지문, 부모 요청)이면 dedupe_key 가 같아 한 행만 생긴다.

의존:
    analysis_schema - capture_source(자막 snapshot), source_hash, snapshot_hash
  이 파일을 쓰는 모듈: store(Store.complete), analysis_service(Analyses.request), output_stage
"""
# 표준 라이브러리: hashlib(dedupe_key SHA256), json(키 재료 직렬화), time(created 시각), uuid(요청 ID)
import hashlib
import json
import time
import uuid

from .analysis_schema import capture_source, source_hash, snapshot_hash   # 자막 고정 입력과 그 해시들


def register_source(db, job_id, config_fingerprint, *, parent=None):
    """지금 저장된 자막으로 pending 요청을 남긴다(이미 있으면 그대로 둔다).

    호출: Store.complete(STT 저장 트랜잭션, 생성 범위가 자막만이 아닐 때), Analyses.request(사용자 요청),
          output_stage(일시중지 중 생성 범위를 목차 이상으로 올릴 때). 셋 다 BEGIN 한 트랜잭션 안에서 부른다.
    입력: db - 호출자가 연 트랜잭션의 연결, config_fingerprint - analysis_topics.fingerprint 결과
          parent - 이 요청이 잇는 직전 요청 ID(사용자 갱신 요청·생성 범위 변경일 때). 자동 등록은 None
    출력: 없음. 부작용: analysis_requests 에 pending 행 하나(커밋은 호출자의 트랜잭션이 한다).
    실패: capture_source 의 SourceContractError(영상이 completed 가 아님, 인식 원본 없음 등)가 그대로 올라간다.
    주의: dedupe_key 는 json.dumps 기본(ensure_ascii=True)으로 만든다. 바꾸면 기존 요청과 중복된다.
          INSERT OR IGNORE 라 같은 키의 행이 이미 있으면 상태가 cancelled·materialized 여도 조용히 무시된다.
          같은 입력으로 다시 만들려면 parent 를 달리 넘겨 키를 바꿔야 한다(Analyses.request 가 그렇게 한다).
    """
    source = capture_source(db, job_id)
    # digest: 자막 ID·시각·문구의 해시. input_hash 열에 저장되고 dedupe_key 의 재료가 된다.
    digest = source_hash(source.segments)
    # dedupe_key: [영상, 자막 revision, input_hash, 설정 지문, 부모] 를 공백 없는 JSON 으로 만든 뒤 SHA256.
    # 예: '["job-1",0,"ab12…","cfg…",null]' → 16진수 64자
    key = hashlib.sha256(json.dumps([job_id, source.source_revision, digest, config_fingerprint, parent],
                                    separators=(',', ':')).encode()).hexdigest()
    # 값 순서: id(새 uuid4), job_id, source_revision, source_kind, parent_request_id, input_hash, snapshot_hash,
    # snapshot_schema_version(SQL 에 1 로 고정), source_snapshot(JSON), config_fingerprint, dedupe_key,
    # state('pending' 고정), created(지금 시각, 초). blocked_reason 은 넣지 않아 NULL 이다.
    db.execute("""INSERT OR IGNORE INTO analysis_requests
        (id,job_id,source_revision,source_kind,parent_request_id,input_hash,snapshot_hash,
         snapshot_schema_version,source_snapshot,config_fingerprint,dedupe_key,state,created)
        VALUES (?,?,?,?,?,?,?,1,?,?,?,'pending',?)""",
        (uuid.uuid4().hex, job_id, source.source_revision, source.source_kind, parent, digest,
         snapshot_hash(source), source.model_dump_json(), config_fingerprint, key, time.time()))
