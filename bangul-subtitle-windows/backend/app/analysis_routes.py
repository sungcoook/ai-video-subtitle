"""
analysis_routes.py - 영상 한 개의 목차·전체 요약 API.

전체 흐름에서의 위치:
  검토 화면의 목차 카드(frontend/analysis.js)·요약 카드(whole-summary.js)가 부른다.
    GET/POST /api/videos/{id}/analysis (+ /cancel, /download) → Analyses (analysis_service)
    GET/POST /api/videos/{id}/summary  (+ /cancel)            → Summaries (summary_service)
    PUT      /api/videos/{id}/overview                         → analysis_overview.save (수동 수정)
  결과 단위는 영상 한 개다. 폴더(묶음) 전체를 합친 목차·요약은 만들지 않는다(AGENTS.md).
  토큰·Origin 검사는 main.SecurityGuard 가 모든 요청에 똑같이 건다.

주의:
  - 등록 순서(목차 GET·POST → 요약 3개 → 목차 cancel·download)는 tests/test_behavior_baseline.py
    가 고정했다. 요약 라우트를 다른 모듈로 옮기면 이 순서를 지키려고 등록을 중간에서 쪼개야 해서
    한 모듈에 둔다.
  - main.create_app 은 이 함수를 미들웨어 등록보다 먼저, 지연 import 로 부른다.

의존: analysis_status.current, analysis_exports, analysis_compat.saved_km101, analysis_topics.fingerprint,
      analysis_overview.save, api_models.OverviewBody, download_names.attachment_header, errors.DomainError
  서비스 객체(app.state.analyses·summaries·store)는 import 하지 않고 요청 때 app.state 에서 꺼낸다.
"""

# fastapi: HTTP API 프레임워크. Response 는 파일 내용을 그대로 내려주는 응답(다운로드)에 쓴다.
from fastapi.responses import Response

from .analysis_compat import saved_km101   # 저장된 목차·요약·문제로 만든 KM101 호환 투영
from .analysis_exports import export_files, result_table, safe_stem, single_zip   # 내려받을 파일 내용 만들기
from .analysis_overview import save as save_overview   # 수정 모드 저장
from .api_models import OverviewBody   # PUT overview 본문 스키마(pydantic, 모르는 키 거부)
from .download_names import attachment_header   # 한글 파일 이름을 담은 Content-Disposition 머리말
from .analysis_status import current   # 현재 목차 판정(낡은 결과는 내려주지 않는다)
from .analysis_topics import fingerprint   # 목차 설정 지문
from .errors import DomainError   # 화면 문구를 그대로 보여 주는 오류(main 이 JSON 응답으로 바꾼다)

# 목차 다운로드 형식 → (영상 이름 뒤에 붙는 export_files 파일 이름의 끝, Content-Type). zip 은 따로 만든다.
# table 은 파일이 아니라 화면 결과 표에 쓰는 JSON 이다.
# km101 은 reference 결과 파일(rs101.json)처럼 '<영상 이름>.json' 이다.
DOWNLOAD_FORMATS = {
    'txt':   ('.목차.txt',       'text/plain; charset=utf-8'),
    'json':  ('.analysis.json', 'application/json'),
    'km101': ('.json',          'application/json'),
    'vtt':   ('.chapters.vtt',  'text/vtt; charset=utf-8'),
    'csv':   ('.csv',           'text/csv; charset=utf-8'),
}


def register_analysis_routes(app):
    """목차·요약 라우트를 등록한다. 서비스는 app.state.analyses·summaries 다.

    호출: main.create_app (모든 라우트 중 가장 먼저).
    입력: app - FastAPI 앱. 라우트 함수는 요청 때 app.state 의 store·analyses·summaries 를 읽는다
          (lifespan 이 만든 뒤라야 하므로 등록 시점에는 꺼내지 않는다).
    """

    def refuse_subtitles_only(job_id, summary=False):
        """자막만 생성하는 묶음(요약이면 목차까지만 만드는 묶음도)의 영상이면 409.

        화면은 버튼을 숨기지만 직접 온 요청도 막는다.
        호출: generate(목차 요청), summary_generate(요약 요청, summary=True).
        주의: 영상 행이 없으면 통과시킨다. 없는 영상의 404 는 뒤의 서비스 호출이 낸다.
        """
        with app.state.store.connection() as db:
            row = db.execute('SELECT b.subtitles_only,b.skip_summary FROM jobs j JOIN batches b ON b.id=j.batch_id '
                             'WHERE j.id=?', (job_id,)).fetchone()
        if row and row['subtitles_only']:
            raise DomainError('자막만 생성한 작업에는 목차·요약을 만들 수 없습니다.', 409)
        if row and summary and row['skip_summary']:
            raise DomainError('목차까지만 생성한 작업에는 전체 요약을 만들 수 없습니다.', 409)

    # 목차 상태(검토 화면이 주기적으로 읽는다). 응답은 Analyses.status: current() 사전 + resource(모델 준비 상태).
    @app.get('/api/videos/{job_id}/analysis')
    def status(job_id: str):
        return app.state.analyses.status(job_id)

    # 목차 생성·갱신 요청. 같은 자막·설정의 결과가 이미 있으면 새로 만들지 않는다(Analyses.request).
    @app.post('/api/videos/{job_id}/analysis')
    def generate(job_id: str):
        refuse_subtitles_only(job_id)
        return app.state.analyses.request(job_id)

    # 전체 요약 상태(Summaries.status).
    @app.get('/api/videos/{job_id}/summary')
    def summary_status(job_id: str):
        return app.state.summaries.status(job_id)

    # 전체 요약 생성·갱신 요청(Summaries.request). 목차까지만 만드는 묶음은 refuse_subtitles_only 가 막는다.
    @app.post('/api/videos/{job_id}/summary')
    def summary_generate(job_id: str):
        refuse_subtitles_only(job_id, summary=True)
        return app.state.summaries.request(job_id)

    # 요약 취소. 실행 중이면 llama-server 를 닫아 바로 멈춘다(Summaries.cancel).
    @app.post('/api/videos/{job_id}/summary/cancel')
    def summary_cancel(job_id: str):
        return app.state.summaries.cancel(job_id)

    # 목차 취소. 대기 요청·실행을 cancelled 로 바꾸고, 완료된 이전 결과는 그대로 둔다(Analyses.cancel).
    @app.post('/api/videos/{job_id}/analysis/cancel')
    def cancel(job_id: str):
        return app.state.analyses.cancel(job_id)

    @app.get('/api/videos/{job_id}/analysis/download')
    def download(job_id: str, format: str = 'txt'):
        """현재 목차 결과를 파일로 내려준다. 현재 결과가 없거나 낡았으면 409(current required=True).

        km101·csv·table·zip 은 저장된 호환 투영(saved_km101)을 함께 쓴다.
        """
        if format not in DOWNLOAD_FORMATS and format not in ('zip', 'table'):
            raise DomainError('목차 다운로드 형식이 유효하지 않습니다.')
        with app.state.store.connection() as db:
            db.execute('BEGIN')
            result = current(db, job_id, required=True, identity=app.state.analyses.model.identity,
                             config_fingerprint=fingerprint(app.state.analyses.model))['result']
            compat = saved_km101(db, result) if format in ('km101', 'csv', 'table', 'zip') else None
        if format == 'table':
            return result_table(compat)
        stem = safe_stem(result['media']['filename'])
        if format == 'zip':
            filename = stem + '.목차.zip'
            content, mime = single_zip(result, compat), 'application/zip'
        else:
            # 끝부분 비교로 찾으면 '.json' 이 '.analysis.json' 에도 맞으므로 이름 전체로 찾는다.
            suffix, mime = DOWNLOAD_FORMATS[format]
            filename = stem + suffix
            content = export_files(result, compat)[filename]
        return Response(content, media_type=mime, headers=attachment_header(filename))

    @app.put('/api/videos/{job_id}/overview')
    def overview_save(job_id: str, body: OverviewBody):
        """수정 모드에서 고친 목차 제목·소제목·구간 요약과 전체 요약·태그를 저장한다(analysis_overview.save)."""
        return save_overview(app.state.store, app.state.analyses, app.state.summaries, job_id, body)
