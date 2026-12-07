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

왜 따로 있는가: 목차(analysis_runs)와 전체 요약(summary_runs) 두 표를 한 트랜잭션에서 함께 고친다.
  목차·요약 어느 서비스의 실행 흐름에도 속하지 않는 사용자 수정 경로라 별도 모듈로 둔다.
  문제(question_runs)의 chapter_hash 는 다시 묶지 않으므로, 목차 문구를 고치면 그 목차로 만든 문제는 낡은 것이 된다.

의존: analysis_status.current·stored_json, analysis_compat.validate_result·USER_EDITED, analysis_schema.validate_source,
      analysis_topics.fingerprint, summary_generation.fingerprint, summary_context.chapter_digest,
      summary_service.Summaries.saved_is_current, history.ensure_job_visible, errors.DomainError
  이 파일을 쓰는 모듈: analysis_routes(overview_save)
"""
import json   # summary_runs.result 읽기·쓰기
import time   # edited_at(수정 시각, 초)

from .analysis_compat import USER_EDITED, validate_result   # 사용자 수정 표시값, 결과 형식·고정 입력 대응 검사
from .analysis_schema import validate_source   # 요청 행에 저장된 고정 입력 JSON → SourceSnapshot
from .analysis_status import current, stored_json   # 현재 목차 판정, analysis_runs 저장 JSON 형식
from .analysis_topics import fingerprint as chapter_fingerprint   # 목차 설정 지문
from .errors import DomainError   # 화면 문구를 그대로 보여 주는 오류
from .history import ensure_job_visible   # 없는 영상 404·휴지통 묶음의 영상 410
from .summary_context import chapter_digest   # 목차 해시(요약이 어느 목차로 만들어졌는지 묶는 값)
from .summary_generation import fingerprint as summary_fingerprint   # 요약 설정 지문
from .summary_service import Summaries   # saved_is_current(저장된 요약이 지금도 유효한가)


def save(store, analyses, summaries, job_id, body):
    """body(OverviewBody)의 목차·전체 요약을 저장하고 {'analysis', 'summary'} 최신 상태를 돌려준다.

    호출: analysis_routes.overview_save (PUT /api/videos/{id}/overview)
    입력: store - Store, analyses·summaries - 목차·요약 서비스(model 의 identity·fingerprint 와 status 를 쓴다),
          job_id - 영상 ID, body - api_models.OverviewBody(analysis_run_id, chapters[id·title·subtitle·summary],
          summary(None 이면 요약 문구는 그대로 두고 목차 해시만 다시 묶는다))
    부작용: analysis_runs.result 와(현재 요약이 있으면) summary_runs.result 를 같은 BEGIN IMMEDIATE 트랜잭션에서 고친다.
            새 실행 행을 만들지 않으므로 analysis_revision·summary_revision 은 그대로다.
    실패(409): 목차가 지금 자막과 맞지 않음, 화면이 불러온 뒤 목차가 다시 생성됨, 목차 ID·순서가 다름,
               목차·요약 생성이 진행·대기 중, 현재 전체 요약이 없는데 요약을 보냄. 빈 제목·빈 요약은 400.
               없는 영상 404, 휴지통 묶음의 영상 410(ensure_job_visible).
    주의: 검사가 실패하면 예외로 트랜잭션이 롤백되어 목차·요약 어느 쪽도 바뀌지 않는다.
          문제(question_runs)는 여기서 다시 묶지 않는다.
    """
    # BEGIN IMMEDIATE: 확인부터 두 표 수정까지 쓰기 잠금을 쥐어 그사이 생성 결과 저장이 끼지 못하게 한다.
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
        live = Summaries.saved_is_current(db, job_id, job, saved, summary_fingerprint(summaries.model))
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
