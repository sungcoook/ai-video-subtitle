"""Pure SQLite request registration. No readiness, tokenizer or native calls."""
import hashlib
import json
import time
import uuid

from .analysis_schema import capture_source, source_hash, snapshot_hash


def register_source(db,job_id,config_fingerprint,*,parent=None):
    source=capture_source(db,job_id)
    digest=source_hash(source.segments)
    key=hashlib.sha256(json.dumps([job_id,source.source_revision,digest,config_fingerprint,parent],
        separators=(',',':')).encode()).hexdigest()
    db.execute("""INSERT OR IGNORE INTO analysis_requests
        (id,job_id,source_revision,source_kind,parent_request_id,input_hash,snapshot_hash,
         snapshot_schema_version,source_snapshot,config_fingerprint,dedupe_key,state,created)
        VALUES (?,?,?,?,?,?,?,1,?,?,?,'pending',?)""",
        (uuid.uuid4().hex,job_id,source.source_revision,source.source_kind,parent,digest,
         snapshot_hash(source),source.model_dump_json(),config_fingerprint,key,time.time()))
    return dict(db.execute('SELECT * FROM analysis_requests WHERE dedupe_key=?',(key,)).fetchone())
