"""Analysis endpoints share the application's existing token and origin guard."""
from urllib.parse import quote
from fastapi.responses import Response

from .analysis import current
from .analysis_exports import export_files, safe_stem, single_zip
from .analysis_compat import saved_km101
from .analysis_topics import fingerprint
from .errors import DomainError


def register_analysis_routes(app):
    @app.get('/api/videos/{job_id}/analysis')
    def status(job_id: str):
        return app.state.analyses.status(job_id)

    @app.post('/api/videos/{job_id}/analysis')
    def generate(job_id: str):
        return app.state.analyses.request(job_id)

    @app.get('/api/videos/{job_id}/summary')
    def summary_status(job_id: str):
        return app.state.summaries.status(job_id)

    @app.post('/api/videos/{job_id}/summary')
    def summary_generate(job_id: str):
        return app.state.summaries.request(job_id)

    @app.post('/api/videos/{job_id}/summary/cancel')
    def summary_cancel(job_id: str):
        return app.state.summaries.cancel(job_id)

    @app.post('/api/videos/{job_id}/analysis/cancel')
    def cancel(job_id: str):
        return app.state.analyses.cancel(job_id)

    @app.get('/api/videos/{job_id}/analysis/download')
    def download(job_id: str, format: str = 'txt'):
        if format not in ('txt', 'zip', 'json', 'vtt', 'km101'):
            raise DomainError('목차 다운로드 형식이 유효하지 않습니다.')
        with app.state.store.connection() as db:
            db.execute('BEGIN')
            result = current(db, job_id, required=True, identity=app.state.analyses.model.identity,
                config_fingerprint=fingerprint(app.state.analyses.model))['result']
            compat=saved_km101(db,result) if format=='km101' or (format=='zip' and result.get('schema_version') in (2,3,4)) else None
        files = export_files(result,compat)
        if format == 'zip':
            filename, content, mime = safe_stem(result['media']['filename']) + ('.목차.zip' if result.get('schema_version')==4 else '.요약목차.zip'), single_zip(result,compat), 'application/zip'
        else:
            suffix='.km101.json' if format=='km101' else '.analysis.json' if format=='json' else '.'+format
            filename, content = next((n, v) for n, v in files.items() if n.endswith(suffix))
            mime = {'txt': 'text/plain; charset=utf-8', 'json': 'application/json', 'km101':'application/json','vtt': 'text/vtt; charset=utf-8'}[format]
        return Response(content, media_type=mime,
                        headers={'Content-Disposition': "attachment; filename*=UTF-8''" + quote(filename, safe='')})
