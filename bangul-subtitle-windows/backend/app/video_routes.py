"""
video_routes.py - 영상 한 개의 검토 화면이 쓰는 API (파형·원본 영상·자막·검토·내보내기·MP4).

전체 흐름에서의 위치:
  검토 화면이 영상 하나를 열면 여기 라우트를 부른다. 괄호 안은 그 API 를 부르는 frontend 파일이다.
    GET  /api/videos/{id}/waveform            → 파형(file-waveforms.js) → waveforms.Waveforms.response
    GET·HEAD /api/videos/{id}/source          → 원본 영상 재생(video-review.js, 바이트 범위 스트리밍)
    GET  /api/videos/{id}/subtitles           → Store.result (app.js. 원본·저장본·분할 품질)
    PUT  /api/videos/{id}/subtitles           → Store.save (transcript.js. revision +1, 새 저장본)
    POST .../clip-retry                       → 자막 한 줄 구간만 다시 인식(segment-editor.js → ClipRetries)
    GET  /api/clip-retries/{id}, POST .../cancel → 그 요청의 상태 확인·취소
    POST .../reflow                           → 읽기 좋게 다시 나눈 미리보기(segment-editor.js, 저장하지 않음)
    POST .../review                           → 용어 사전 검토(korean-review.js, 저장하지 않음)
    POST .../preview                          → 저장 전 초안의 파일 문자열(video-review.js 가 VTT 자막 트랙으로 쓴다)
    GET  .../download                         → TXT·SRT·VTT·SMI 파일 내려받기(downloads.js)
    POST .../dictionary-candidates, -register → 사용자 수정에서 용어 사전 후보 만들기·등록(dictionary-learning.js)
    POST .../render, GET /api/renders/{id}, .../download → 자막 입힌 MP4 만들기·상태·내려받기(downloads.js, Worker 큐)
  main.create_app 이 register_video_routes(app, ...) 로 등록한다.
  실패한 영상의 재시도(POST /api/videos/{id}/retry)는 upload_routes 에, 목차·요약·문제 API 는 각 서비스의
  라우트 모듈에 있다. 여기 라우트의 대상은 모두 영상 한 개(또는 그 영상의 요청 한 건)다.

핵심 원칙:
  1. 저장·렌더 요청은 revision 으로 "화면이 본 저장본"과 DB 의 최신 저장본이 같은지 확인한다.
  2. 미리보기·검토·재구성은 DB 에 아무것도 쓰지 않는다.
  3. 내려받는 파일 이름은 Store.download_name(download_names 규칙)으로만 만든다.
  4. 서버 안의 파일 경로는 응답에 싣지 않는다(렌더 행의 path 는 _public_render 가 뺀다).
  5. DB 를 쓰는 라우트(저장·구간 다시 인식 요청·렌더 요청)는 control 잠금 안에서 처리한다.
     읽기와 미리보기는 잠금을 잡지 않는다.

revision 이란: 영상의 저장 버전 번호(jobs.revision, 정수)다. 화면은 불러온 revision 을 요청에 실어 보내고,
  서버는 DB 의 값과 다르면 409 로 거절한다(다른 창이 먼저 저장했다는 뜻. 화면이 결과를 다시 불러야 한다).

주요 공개 이름:
    register_video_routes(app, ...) - 아래 라우트 16개를 등록한다
    REVIEW_MAX_TOTAL_CHARS          - 검토 요청 한 번의 글자 수 상한

의존: store, subtitle_exports(export_text·preview_labels), history(ensure_job_visible),
      file_safety·subtitle_reflow_preview(지연 import), korean_review, dictionary_learning,
      media_probe(MIME_BY_SUFFIX 를 VIDEO_MIME_TYPES 라는 이름으로 가져온다. tests/test_media_probe.py 가 이 이름을 읽는다),
      download_names(attachment_header), segment_edits(DRAFT_ID), api_models(요청 본문 모델)
  이 모듈을 쓰는 곳: main.create_app
"""
from pathlib import Path

from fastapi import Request
from fastapi.responses import FileResponse, Response

from .api_models import (ClipRetryBody, DictionaryCandidatesBody, DictionaryRegisterBody,
                         ReflowBody, RenderBody, ReviewBody, SaveBody)
from .download_names import attachment_header
from .errors import DomainError
from .history import ensure_job_visible
from .media_probe import MIME_BY_SUFFIX as VIDEO_MIME_TYPES
from .subtitle_import import SUBTITLE_MEDIA_MESSAGE, is_subtitle_source
from .segment_edits import DRAFT_ID
from .subtitle_exports import export_text, preview_labels

# 한 번의 검토 요청에 담을 수 있는 전체 글자 수. ReviewBody 의 줄 수 상한 8과 함께,
# 화면(korean-review.js)이 요청을 나누는 기준(8줄·2000자)과 같다.
REVIEW_MAX_TOTAL_CHARS = 2000


def register_video_routes(app, *, settings, control, korean_review, dictionary_learning):
    """영상 검토 라우트를 app 에 등록한다.

    호출: main.create_app (upload_routes 등록 바로 뒤)
    입력: settings - config.Settings(렌더 용량 한도 batch_max_bytes·batch_reserve_bytes 를 읽는다),
          control - 앱 전체 상태 변경 잠금(threading.Lock, upload_routes 와 같은 객체),
          korean_review·dictionary_learning - create_app 이 한 번 만든 검토·사전 서비스
    출력: 없음. app 에 라우트를 붙인다. 라우트 함수는 app.state 의 store·worker·waveforms·clip_retries·ffmpeg 를
          요청 시점에 읽는다.
    주의: 아래 등록 순서는 tests/test_behavior_baseline.py 가 고정한 라우트 순서의 일부다.
          파형 라우트만 async 다(연결 끊김을 감시해야 한다). 나머지는 동기 함수라 FastAPI 가 스레드 풀에서 돌린다.
          경로의 {job_id} 는 영상 ID(jobs.id)다. 없는 영상은 Store 가 404 를 낸다.
    """

    # -----------------------------------------------------------------------
    # 파형·원본 영상
    # -----------------------------------------------------------------------

    @app.get('/api/videos/{job_id}/waveform')
    async def video_waveform(job_id: str, request: Request):
        """영상 한 개의 오디오 파형을 돌려준다(waveforms.Waveforms.response).

        출력: {'version': 2, 'duration': 초, 'sample_rate': 8000, 'peaks': [-v, v, ...]} (칸 8,192개 → 숫자 16,384개)
        실패: 없는 영상 404, 파형을 만들 수 없음 422, 다른 영상의 파형을 만드는 중 429(화면이 다시 묻는다),
              브라우저가 연결을 끊음 499.
        주의: 영상 상태와 무관하게 받는다(처리 중인 영상도 파형 위에 진행률을 칠한다). 디코딩은 자식 프로세스가
              하고 이 코루틴은 끊김만 감시한다. 아래 store.job 만 이벤트 루프에서 도는 짧은 동기 DB 읽기다.
        """
        job = app.state.store.job(job_id)
        _require_media(job)
        return await app.state.waveforms.response(job, request)

    @app.api_route('/api/videos/{job_id}/source', methods=['GET', 'HEAD'])
    def video_source(job_id: str):
        """원본 영상 파일을 재생용으로 보낸다. 링크·특수 파일은 regular_media_file 이 막는다.

        호출: 화면 video-review.js 가 <video> 의 src 로 건다(브라우저가 Range 요청으로 필요한 부분만 받는다).
        출력: 파일 본문. Content-Type 은 확장자로 정하고(media_probe.MIME_BY_SUFFIX), Content-Disposition 은 inline 이라
              내려받기가 아니라 재생으로 열린다. 음성 파일(.mp3 등)도 같은 경로로 보낸다.
        실패: 없는 영상 404, 파일 없음 404, 경로에 링크가 있거나 일반 파일이 아님 409, 권한 문제 503.
        주의: 경로는 요청에서 받지 않는다. DB 의 jobs.path 만 쓴다(임의 파일을 읽게 하는 요청을 만들 수 없다).
        """
        job = app.state.store.job(job_id)
        _require_media(job)
        from .file_safety import regular_media_file
        path = regular_media_file(job['path'])
        if not path.is_file():
            raise DomainError('원본 영상 파일이 없습니다. 영상 보관 경로를 확인해주세요.', 404)
        # 등록 때 확장자를 걸렀으므로 보통 표에 있다. 표에 없으면 브라우저가 형식을 추측하지 않게 일반 바이너리로 보낸다.
        mime = VIDEO_MIME_TYPES.get(path.suffix.lower(), 'application/octet-stream')
        # Starlette FileResponse 가 스트리밍·HEAD·HTTP 바이트 범위(Range)를 처리한다.
        return FileResponse(path, media_type=mime, headers={'Content-Disposition': 'inline'})

    # -----------------------------------------------------------------------
    # 자막 조회·저장
    # -----------------------------------------------------------------------

    @app.get('/api/videos/{job_id}/subtitles')
    def subtitles(job_id: str):
        """검토 화면이 여는 영상 결과 전체(Store.result). 화면 app.js 가 영상을 고를 때 부른다.

        출력: {'job': 영상 정보(revision 포함), 'segments': 자막 줄 목록, ...}. 자막이 아직 없으면 빈 목록이다.
        실패: 없는 영상 404. 영상 상태와 휴지통 여부는 보지 않는다(Store.result 의 계약).
        """
        return app.state.store.result(job_id)

    @app.put('/api/videos/{job_id}/subtitles')
    def save(job_id: str, body: SaveBody):
        """검토 화면의 저장. 새 저장본(revision +1)을 쌓고 갱신된 결과 전체를 돌려준다(Store.save).

        입력: body(SaveBody) - revision(화면이 불러온 저장 버전), changes(문구만 바꾼 줄 [{id, text}]),
              segments(나누기·합치기·시각 조정을 한 구조 초안 전체 또는 None). 둘을 함께 보내면 거절된다.
        출력: GET .../subtitles 와 같은 모양. 화면은 이 응답으로 초안을 저장본으로 바꾼다.
        실패: revision 이 DB 와 다름 409, 초안 검사 실패 400.
        주의: 인식 원본(original_text·recognition_originals)은 저장으로 바뀌지 않는다.
        """
        with control:
            return app.state.store.save(job_id, body.revision, *_draft(body))

    # -----------------------------------------------------------------------
    # 구간 다시 인식
    # -----------------------------------------------------------------------

    @app.post('/api/videos/{job_id}/clip-retry')
    def clip_retry(job_id: str, body: ClipRetryBody):
        """자막 한 줄의 구간만 다시 인식해 달라고 요청한다(ClipRetries.request). 결과는 저장하지 않는다.

        호출: 화면 segment-editor.js. 응답의 id 로 아래 상태 라우트를 주기적으로 묻는다.
        입력: body(ClipRetryBody) - revision(화면이 본 저장 버전), segment_id(다시 인식할 자막 줄 ID)
        출력: 요청 상태 {'id', 'job_id', 'segment_id', 'status', 'result', 'error'}
        실패: 없는 영상 404, 휴지통 영상 410, 다른 구간을 다시 인식하는 중 409, Worker 가 작업을 받을 수 없음 503.
        주의: 요청과 결과는 서버 메모리에만 있다(DB 에 쓰지 않는다). 후보를 자막에 반영하려면 화면이 저장을 따로 보낸다.
        """
        with control:
            # 휴지통으로 옮긴 영상은 새 인식을 시작하지 않는다(없으면 404, 휴지통이면 410).
            with app.state.store.connection() as db:
                ensure_job_visible(db, job_id)
            return app.state.clip_retries.request(job_id, body.revision, body.segment_id)

    @app.get('/api/clip-retries/{retry_id}')
    def clip_retry_status(retry_id: str):
        """구간 다시 인식 요청 한 건의 상태(ClipRetries.status). 없는(만료된) 요청은 404."""
        return app.state.clip_retries.status(retry_id)

    @app.post('/api/clip-retries/{retry_id}/cancel')
    def clip_retry_cancel(retry_id: str):
        """구간 다시 인식 요청을 취소하고 그 상태를 돌려준다(ClipRetries.cancel).

        대기·실행 중이면 cancelled 로 바뀐다. 이미 끝난 요청은 상태가 그대로다. 없는 요청은 404.
        """
        return app.state.clip_retries.cancel(retry_id)

    # -----------------------------------------------------------------------
    # 저장하지 않는 재구성·검토
    # -----------------------------------------------------------------------

    @app.post('/api/videos/{job_id}/reflow')
    def reflow(job_id: str, body: ReflowBody):
        """화면 초안 자막을 읽기 좋게 다시 묶은 미리보기를 만든다(subtitle_reflow_preview.preview_reflow).

        호출: 화면 segment-editor.js 의 '다시 나누기'
        입력: body(ReflowBody) - revision, mode('adaptive' 기본 또는 'auto'), segments(화면 초안 전체)
        출력: {'revision', 'segments', 'report', 'note'}. 화면이 받아들이면 초안으로 삼고, 저장은 PUT .../subtitles 로 따로 한다.
        실패: revision 불일치 409, 초안 검사 실패·분량 초과 400.
        주의: DB 에 쓰지 않으므로 control 잠금을 잡지 않는다.
        """
        # 지연 import: 다시 나누기를 쓸 때만 그 모듈과 의존 모듈을 불러온다.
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
                         if DRAFT_ID.fullmatch(segment.id))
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
        return Response(content, media_type=_subtitle_mime(format, encoding), headers=attachment_header(filename))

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


def _require_media(job):
    """자막 파일로 만든 작업은 재생·파형에 쓸 영상·음성이 없어 409 로 거절한다."""
    if is_subtitle_source(job['name']):
        raise DomainError(SUBTITLE_MEDIA_MESSAGE, 409)
