"""
analysis_overview.py - 수정 모드에서 사용자가 고친 목차·전체 요약을 저장한다.

전체 흐름에서의 위치:
  검토 화면의 '변경 저장'(frontend/transcript.js) → PUT /api/videos/{id}/overview(analysis_routes) → save()
  → analysis_runs.result(목차 제목·소제목·구간 요약)와 summary_runs.result(전체 요약·태그)를 그 자리에서 고친다.
  고친 값은 화면·TXT·km101 JSON 에 그대로 쓰인다.

원칙:
  1. 시각·소유 범위(owned_segment_ids)는 고치지 않는다. 경계는 목차 생성(analysis_service)의 몫이다.
  2. 고친 목차는 review_status='user_edited' 가 되고, 제목 근거 검사 대신 형식 검사만 받는다.
  3. 전체 요약은 고친 목차의 해시(chapter_hash)로 다시 묶는다. 사용자가 수정 화면에서 보고 저장한 요약이기 때문이다.
  4. 목차·요약을 생성하는 중이면 덮어쓰지 않도록 409 로 거절한다.

의존: analysis_status.current, analysis_compat.validate_result, summary_service.Summaries._saved_is_current
"""
import json
import time

from .analysis_compat import USER_EDITED, validate_result
from .analysis_schema import validate_source
from .analysis_status import current, stored_json
from .analysis_topics import fingerprint as chapter_fingerprint
from .errors import DomainError
from .history import ensure_job_visible
from .summary_context import chapter_digest
from .summary_generation import fingerprint as summary_fingerprint
from .summary_service import Summaries


def save(store, analyses, summaries, job_id, body):
    """body(OverviewBody)의 목차·전체 요약을 저장하고 {'analysis', 'summary'} 최신 상태를 돌려준다.

    실패(409): 목차가 지금 자막과 맞지 않음, 화면이 불러온 뒤 목차가 다시 생성됨, 목차 ID·순서가 다름,
               목차·요약 생성이 진행·대기 중, 현재 전체 요약이 없는데 요약을 보냄. 빈 제목·빈 요약은 400.
    """
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        ensure_job_visible(db, job_id)
        state = current(db, job_id, identity=analyses.model.identity,
                        config_fingerprint=chapter_fingerprint(analyses.model))
        result = state['result']
        if not state['available'] or result['analysis_id'] != body.analysis_run_id:
            raise DomainError('목차가 바뀌었거나 갱신이 필요합니다. 화면을 다시 불러온 뒤 수정해주세요.', 409)
        busy = db.execute("""SELECT 1 FROM analysis_runs WHERE job_id=? AND state IN ('queued','running')
            UNION ALL SELECT 1 FROM analysis_requests WHERE job_id=? AND state='pending'
            UNION ALL SELECT 1 FROM summary_runs WHERE job_id=? AND state IN ('pending','queued','running')""",
                          (job_id, job_id, job_id)).fetchone()
        if busy:
            raise DomainError('목차나 전체 요약을 만드는 중에는 수정 내용을 저장할 수 없습니다.', 409)
        if [chapter.id for chapter in body.chapters] != [chapter['id'] for chapter in result['chapters']]:
            raise DomainError('목차 구성이 바뀌었습니다. 화면을 다시 불러온 뒤 수정해주세요.', 409)
        # 요약이 현재인지는 목차를 고치기 전에 본다(고친 뒤에는 목차 해시가 달라 항상 낡아 보인다).
        job = db.execute('SELECT revision FROM jobs WHERE id=?', (job_id,)).fetchone()
        saved = db.execute("SELECT * FROM summary_runs WHERE job_id=? AND state='completed' "
                           'ORDER BY summary_revision DESC LIMIT 1', (job_id,)).fetchone()
        live = Summaries._saved_is_current(db, job_id, job, saved, summary_fingerprint(summaries.model))
        if body.summary is not None and not live:
            raise DomainError('전체 요약이 준비되지 않았거나 갱신이 필요해 저장하지 않았습니다.', 409)

        # ── 1. 목차: 제목·소제목·구간 요약만 바꾸고 형식을 다시 검사한다 ──
        chapters = []
        for old, edit in zip(result['chapters'], body.chapters):
            title = edit.title.strip()
            if not title:
                raise DomainError('목차 제목을 비울 수 없습니다.')
            chapters.append(dict(old, title=title, summary=edit.summary.strip(),
                                 subtitle=[line.strip() for line in edit.subtitle if line.strip()]))
        edited = dict(result, chapters=chapters, review_status=USER_EDITED, edited_at=time.time())
        request = db.execute('SELECT source_snapshot FROM analysis_requests WHERE id=?',
                             (result['request_id'],)).fetchone()
        validate_result(edited, validate_source(request['source_snapshot']))
        db.execute('UPDATE analysis_runs SET result=? WHERE id=?', (stored_json(edited), result['analysis_id']))

        # ── 2. 전체 요약: 현재 요약이면 고친 값과 새 목차 해시로 묶는다 ──
        if live:
            value = json.loads(saved['result'])
            if body.summary is not None:
                text = body.summary.summary.strip()
                if not text:
                    raise DomainError('전체 요약을 비울 수 없습니다.')
                # 생성 결과와 같은 정리(summary_generation.validate_output): 공백 제거, 중복 제거
                value.update(summary=text, tags=list(dict.fromkeys(tag.strip() for tag in body.summary.tags
                                                                   if tag.strip())))
            value.update(review_status=USER_EDITED, edited_at=time.time())
            value['diagnostics'] = dict(value.get('diagnostics') or {}, chapter_hash=chapter_digest(chapters))
            db.execute('UPDATE summary_runs SET result=? WHERE id=?',
                       (json.dumps(value, ensure_ascii=False), saved['id']))
    return dict(analysis=analyses.status(job_id), summary=summaries.status(job_id))
