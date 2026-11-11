"""
video_routes.py - 영상 한 개의 검토 화면이 쓰는 API (파형·원본 영상·자막·검토·내보내기·MP4).

전체 흐름에서의 위치:
  검토 화면(frontend/video-review.js, segment-editor.js, korean-review.js,
  dictionary-learning.js)이 영상 하나를 열면 여기 라우트를 부른다.
    GET  /api/videos/{id}/waveform, /source   → 파형 그리기·영상 재생(바이트 범위 스트리밍)
    GET  /api/videos/{id}/subtitles           → Store.result (원본·저장본·분할 품질)
    PUT  /api/videos/{id}/subtitles           → Store.save (revision +1, 새 저장본)
    POST .../clip-retry, /api/clip-retries/*  → 자막 한 줄 구간만 다시 인식(ClipRetries)
    POST .../reflow, /preview, /review        → 저장하지 않는 미리보기·검토
    GET  .../download                         → TXT·SRT·VTT·SMI 파일 내려받기
    POST .../dictionary-*                     → 사용자 수정에서 용어 사전 후보 만들기·등록
    POST .../render, GET /api/renders/*       → 자막 입힌 MP4 만들기(Worker 큐)
  main.create_app 이 register_video_routes(app, ...) 로 등록한다.

원칙:
  1. 저장·렌더 요청은 revision 으로 "화면이 본 저장본"과 DB 의 최신 저장본이 같은지 확인한다.
  2. 미리보기·검토·재구성은 DB 에 아무것도 쓰지 않는다.
  3. 내려받는 파일 이름은 Store.download_name(download_names 규칙)으로만 만든다.

의존: store, subtitle_exports(export_text·preview_labels), history(ensure_job_visible),
      file_safety·subtitle_reflow_preview(지연 import), korean_review, dictionary_learning
"""
import re
from pathlib import Path
from urllib.parse import quote

from fastapi import Request
from fastapi.responses import FileResponse, Response

from .api_models import (ClipRetryBody, DictionaryCandidatesBody, DictionaryRegisterBody,
                         ReflowBody, RenderBody, ReviewBody, SaveBody)
from .errors import DomainError
from .history import ensure_job_visible
from .subtitle_exports import export_text, preview_labels

# 원본 영상 재생에 쓰는 MIME. 등록 확장자(upload_routes.EXTENSIONS)와 같은 목록이다.
VIDEO_MIME_TYPES = {
    '.mp4':  'video/mp4',
    '.mov':  'video/quicktime',
    '.mkv':  'video/x-matroska',
    '.avi':  'video/x-msvideo',
    '.webm': 'video/webm',
    '.wmv':  'video/x-ms-wmv',    # Chrome 은 재생하지 못한다(화면이 재생 불가 안내를 띄움)
    '.mp3':  'audio/mpeg',        # 음성 파일도 화면의 <video> 가 그대로 재생한다
    '.m4a':  'audio/mp4',
    '.wav':  'audio/wav',
    '.flac': 'audio/flac',
    '.ogg':  'audio/ogg',
}
# 한 번의 검토 요청에 담을 수 있는 전체 글자 수. ReviewBody 의 줄 수 상한 8과 함께,
# 화면(korean-review.js)이 요청을 나누는 기준(8줄·2000자)과 같다.
REVIEW_MAX_TOTAL_CHARS = 2000
# 아직 저장하지 않은 새 자막 줄의 임시 ID (segment-editor.js 가 'draft:' + 32자 16진으로 만든다).
DRAFT_SEGMENT_ID = re.compile(r'draft:[a-f0-9]{32}')


def register_video_routes(app, *, settings, control, korean_review, dictionary_learning):
    """영상 검토 라우트를 app 에 등록한다.

    입력: settings - config.Settings, control - 앱 전체 상태 변경 잠금,
          korean_review·dictionary_learning - create_app 이 한 번 만든 검토·사전 서비스
    주의: 아래 등록 순서는 tests/test_behavior_baseline.py 가 고정한 라우트 순서의 일부다.
    """

    # -----------------------------------------------------------------------
    # 파형·원본 영상
    # -----------------------------------------------------------------------

    @app.get('/api/videos/{job_id}/waveform')
    async def video_waveform(job_id: str, request: Request):
        job = app.state.store.job(job_id)
        return await app.state.waveforms.response(job, request)

    @app.api_route('/api/videos/{job_id}/source', methods=['GET', 'HEAD'])
    def video_source(job_id: str):
        """원본 영상 파일을 재생용으로 보낸다. 링크·특수 파일은 regular_media_file 이 막는다."""
        job = app.state.store.job(job_id)
        from .file_safety import regular_media_file
        path = regular_media_file(job['path'])
        if not path.is_file():
            raise DomainError('원본 영상 파일이 없습니다. 영상 보관 경로를 확인해주세요.', 404)
        mime = VIDEO_MIME_TYPES.get(path.suffix.lower(), 'application/octet-stream')
        # Starlette FileResponse 가 스트리밍·HEAD·HTTP 바이트 범위(Range)를 처리한다.
        return FileResponse(path, media_type=mime, headers={'Content-Disposition': 'inline'})

    # -----------------------------------------------------------------------
    # 자막 조회·저장
    # -----------------------------------------------------------------------

    @app.get('/api/videos/{job_id}/subtitles')
    def subtitles(job_id: str):
        return app.state.store.result(job_id)

    @app.put('/api/videos/{job_id}/subtitles')
    def save(job_id: str, body: SaveBody):
        with control:
            return app.state.store.save(job_id, body.revision, *_draft(body))

    # -----------------------------------------------------------------------
    # 구간 다시 인식
    # -----------------------------------------------------------------------

    @app.post('/api/videos/{job_id}/clip-retry')
    def clip_retry(job_id: str, body: ClipRetryBody):
        with control:
            with app.state.store.connection() as db:
                ensure_job_visible(db, job_id)
            return app.state.clip_retries.request(job_id, body.revision, body.segment_id)

    @app.get('/api/clip-retries/{retry_id}')
    def clip_retry_status(retry_id: str):
        return app.state.clip_retries.status(retry_id)

    @app.post('/api/clip-retries/{retry_id}/cancel')
    def clip_retry_cancel(retry_id: str):
        return app.state.clip_retries.cancel(retry_id)

    # -----------------------------------------------------------------------
    # 저장하지 않는 재구성·검토
    # -----------------------------------------------------------------------

    @app.post('/api/videos/{job_id}/reflow')
    def reflow(job_id: str, body: ReflowBody):
        from .subtitle_reflow_preview import preview_reflow
        return preview_reflow(app.state.store, job_id, body.revision,
                              [segment.model_dump() for segment in body.segments], body.mode)

    @app.post('/api/videos/{job_id}/review')
    def review(job_id: str, body: ReviewBody):
        """화면에 보이는 자막 몇 줄의 맞춤법·용어를 검토한다. 결과는 저장하지 않는다.

        주의: 요청한 줄 ID 는 지금 저장본에 있는 줄이거나 저장 전 초안 줄(draft:...)이어야 한다.
        """
        # W16: 휴지통 영상은 검토하지 않는다(없으면 404, 휴지통이면 410)
        with app.state.store.connection() as db:
            ensure_job_visible(db, job_id)
        job = app.state.store.job(job_id)
        if job['state'] != 'completed' or job['revision'] != body.revision:
            raise DomainError('최신 저장 결과를 불러온 후 검토해주세요.', 409)
        known_ids = {row['id'] for row in app.state.store.segments(job_id)}
        # 저장하지 않은 새 초안 줄은 텍스트만 있다. 검토는 그것을 저장하지 않으므로 허용한다.
        known_ids.update(segment.id for segment in body.segments
                         if DRAFT_SEGMENT_ID.fullmatch(segment.id))
        if (sum(len(segment.text) for segment in body.segments) > REVIEW_MAX_TOTAL_CHARS
                or len({segment.id for segment in body.segments}) != len(body.segments)
                or any(segment.id not in known_ids for segment in body.segments)):
            raise DomainError('검토 요청의 구간 또는 분량이 올바르지 않습니다.')
        return korean_review.review(body.segments)

    # -----------------------------------------------------------------------
    # 자막 파일 내려받기
    # -----------------------------------------------------------------------

    @app.get('/api/videos/{job_id}/download')
    def download(job_id: str, format: str, encoding: str = 'utf-8'):
        result = app.state.store.result(job_id)
        job = result['job']
        if job['state'] != 'completed':
            raise DomainError('완료된 결과가 없습니다.', 409)
        content = export_text(result['segments'], format, encoding)
        filename = app.state.store.download_name(job_id, format)
        return Response(content, media_type=_subtitle_mime(format, encoding),
                        headers={'Content-Disposition': "attachment; filename*=UTF-8''"
                                 + quote(filename, safe='')})

    # -----------------------------------------------------------------------
    # 용어 사전 학습
    # -----------------------------------------------------------------------

    @app.post('/api/videos/{job_id}/dictionary-candidates')
    def dictionary_candidates(job_id: str, body: DictionaryCandidatesBody):
        excluded = {(pair.incorrect, pair.correct) for pair in body.excluded_pairs}
        return dictionary_learning.candidates(app.state.store, job_id, body.revision, excluded)

    @app.post('/api/videos/{job_id}/dictionary-register')
    def dictionary_register(job_id: str, body: DictionaryRegisterBody):
        excluded = {(pair.incorrect, pair.correct) for pair in body.excluded_pairs}
        pairs = [(pair.incorrect, pair.correct) for pair in body.pairs]
        return dictionary_learning.register(app.state.store, job_id, body.revision,
                                            body.dictionary_version, pairs, excluded)

    # -----------------------------------------------------------------------
    # 내보내기 미리보기
    # -----------------------------------------------------------------------

    @app.post('/api/videos/{job_id}/preview')
    def preview(job_id: str, body: SaveBody, format: str, encoding: str = 'utf-8'):
        """저장하지 않은 편집 초안을 파일 형식으로 바꿔 본다(다운로드 메뉴의 미리보기)."""
        rows = app.state.store.preview(job_id, body.revision, *_draft(body))
        content = export_text(rows, format, encoding)
        return {'format': format, 'encoding': encoding, 'revision': body.revision,
                'text': content.decode('utf-8-sig' if format == 'txt' else encoding),
                'cues': preview_labels(rows, format)}

    # -----------------------------------------------------------------------
    # 자막 입힌 MP4
    # -----------------------------------------------------------------------

    @app.post('/api/videos/{job_id}/render')
    def render(job_id: str, body: RenderBody):
        """저장본으로 MP4 렌더를 요청한다. 같은 revision 의 진행 중·완료 렌더가 있으면 그것을 돌려준다."""
        if not app.state.ffmpeg['available']:
            raise DomainError(app.state.ffmpeg['reason'], 503)
        with control:
            app.state.worker.ensure_available()
            render, srt = app.state.store.create_render(job_id, body.revision)
            if srt is not None:
                try:
                    app.state.worker.submit_render(render['id'], srt,
                                                   max_bytes=settings.batch_max_bytes,
                                                   reserve_bytes=settings.batch_reserve_bytes)
                except Exception:
                    # W18: 대기열에 못 넣은 행이 queued 로 남으면 초기화·기록 정리가 막힌다
                    app.state.store.update_render(render['id'], 'failed',
                                                  error='MP4 생성 요청을 작업 대기열에 넣지 못했습니다. 다시 시도해주세요.')
                    raise
        return _public_render(render)

    @app.get('/api/renders/{render_id}')
    def render_status(render_id: str):
        return _public_render(app.state.store.render(render_id))

    @app.get('/api/renders/{render_id}/download')
    def render_download(render_id: str):
        render = app.state.store.render(render_id)
        if render['state'] != 'completed' or not render['path'] or not Path(render['path']).is_file():
            raise DomainError('완료된 MP4 파일이 없습니다.', 409)
        job = app.state.store.job(render['job_id'])
        return FileResponse(render['path'], media_type='video/mp4',
                            filename=app.state.store.download_name(job['id'], 'mp4'))


# ---------------------------------------------------------------------------
# 내부 보조 함수
# ---------------------------------------------------------------------------

def _draft(body):
    """SaveBody 를 Store.save/preview 의 (changes, segments) 인자로 바꾼다. segments 는 없으면 None."""
    changes = [change.model_dump() for change in body.changes]
    if body.segments is None:
        return changes, None
    return changes, [segment.model_dump() for segment in body.segments]


def _subtitle_mime(format, encoding):
    """자막 파일 형식별 Content-Type. SMI 만 CP949 를 고를 수 있어 encoding 을 그대로 붙인다."""
    if format == 'smi':
        return f'application/x-sami; charset={encoding}'
    if format == 'vtt':
        return 'text/vtt; charset=utf-8'
    return 'text/plain; charset=utf-8'


def _public_render(render):
    """렌더 행에서 서버 내부 파일 경로(path)를 뺀 화면용 사전."""
    return {key: value for key, value in render.items() if key != 'path'}
