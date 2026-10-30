"""
analysis_topics.py - 목차 생성 파이프라인: Harrier 가 경계를 정하고 Qwen 은 제목만 붙인다.

전체 흐름에서의 위치:
  analysis_service.Analyses.execute → analyze(source, model, check, checkpoint, save, phase)
    → 결과 dict 를 analysis_compat.assemble 이 검증·조립해 analysis_runs.result 에 저장한다.
  화면 진행 단계(phase)는 chunking → embedding → loading → chapters 순서로 바뀐다.

처리 순서:
  1. 체크포인트 확인: 지문(fingerprint)·입력 해시가 다르면 CHECKPOINT_INCOMPATIBLE.
  2. 경계: 체크포인트에 없으면 Qwen 을 내리고(model.close) Harrier 로 detect_boundaries 를 한 뒤
     Harrier 를 내린다. 결과를 진행률 .25 로 저장한다.
  3. 제목: 체크포인트에 없으면 Qwen 을 띄워 title_chapters → validate_new_chapters → 진행률 .9 로 저장.
  4. analysis_kind='chapters_only' 결과(목차·진단·임베딩 출처·소요 시간·지문)를 돌려준다.
  모델 해제 순서(STT → Harrier → Qwen 하나씩)는 Worker 의 메모리 한도를 지키는 계약이다.

의존:
    analysis_boundaries - detect_boundaries, BoundarySettings, boundary_fingerprint
    analysis_generation - title_chapters, korean
    analysis_embedding  - Harrier 출처 상수
    analysis_validation - check_evidence, validate_coverage, fail
"""
import hashlib
import json
import time

from .analysis_schema import snapshot_hash, validate_source
from .analysis_validation import check_evidence, validate_coverage, fail
from .analysis_boundaries import BoundarySettings, boundary_fingerprint, detect_boundaries
from .analysis_generation import title_chapters, korean
from .analysis_embedding import HARRIER_REPO, HARRIER_REVISION, HARRIER_SHA
from .json_text import compact_json

# 결과·체크포인트·화면 상태가 "현재 파이프라인으로 만든 목차인가"를 가르는 이름.
# 바꾸면 기존 목차가 모두 "갱신 필요"로 보인다.
PIPELINE_V2 = 'harrier270m-cue-refinement-qwen35-4b-chapter-titles-v6'

BOUNDARY_PROGRESS = .25   # 경계 저장 시 진행률
TITLE_PROGRESS = .9       # 제목 저장 시 진행률
BOUNDARY_FIELDS = {'id', 'owned_segment_ids', 'start_ms', 'end_ms'}
CHAPTER_FIELDS = BOUNDARY_FIELDS | {'title', 'source_segment_ids'}


def fingerprint(model):
    """목차 설정 지문 = SHA256(파이프라인 : Qwen 지문 : Harrier 지문 : 경계 설정 지문).

    호출: analysis_service, analysis_status, analysis_routes, batch_download, workflow_status
    저장된 결과의 config_fingerprint 와 다르면 화면에 "현재 설정으로 갱신" 이 보인다.
    """
    settings = getattr(model, 'boundary_settings', None) or BoundarySettings.from_environment()
    embedding = getattr(model, 'embedding', None)
    identity = getattr(embedding, 'fingerprint', HARRIER_REVISION)
    return hashlib.sha256((PIPELINE_V2 + ':' + model.fingerprint + ':' + identity
                           + ':' + boundary_fingerprint(settings)).encode()).hexdigest()


def validate_new_chapters(chapters, source):
    """새로 만든(또는 체크포인트에서 읽은) 목차의 형식·소유권·제목 근거를 검사한다.

    호출: analyze, analysis_compat.assemble
    규칙: id 는 chapter-001 부터 연속, 필드는 정확히 CHAPTER_FIELDS, 제목 1~80자,
          제목의 숫자·한자가 소유 자막에 있고 한국어일 것, 전체 소유권이 원문과 일치할 것.
    실패: PARTITION_INVALID 등 409 DomainError.
    """
    if not isinstance(chapters, list) or not chapters:
        fail('PARTITION_INVALID', '목차 소유 범위를 확인하지 못했습니다.')
    source_rows = {segment.id: segment for segment in source.segments}
    for number, chapter in enumerate(chapters, 1):
        # W20(v4 판): 저장 결과·체크포인트의 목차 원소가 dict 가 아니면(null·숫자) TypeError 대신 PARTITION_INVALID
        if (not isinstance(chapter, dict) or set(chapter) != CHAPTER_FIELDS or chapter['id'] != f'chapter-{number:03}'
                or not isinstance(chapter['owned_segment_ids'], list) or not chapter['owned_segment_ids']
                or chapter['source_segment_ids'] != chapter['owned_segment_ids']
                or type(chapter['start_ms']) is not int or type(chapter['end_ms']) is not int
                or not isinstance(chapter['title'], str) or not 1 <= len(chapter['title'].strip()) <= 80):
            fail('PARTITION_INVALID', '목차 제목·소유 범위 형식이 올바르지 않습니다.')
        if any(segment_id not in source_rows for segment_id in chapter['owned_segment_ids']):
            fail('PARTITION_INVALID', '목차가 원본에 없는 ID를 참조합니다.')
        rows = {segment_id: source_rows[segment_id] for segment_id in chapter['owned_segment_ids']}
        check_evidence(chapter['title'], list(rows), rows)
        korean(chapter['title'], list(rows.values()))
    validate_coverage(chapters, source.segments)


def analyze(source, model, check, *, checkpoint=None, save=None, phase=None):
    """영상 하나의 목차를 만든다(체크포인트가 있으면 끝난 단계는 건너뛴다).

    입력: source     - 고정 입력(자막 snapshot), model - LlamaTextModel(embedding 포함)
          check      - 취소 확인, checkpoint - 이전 실행이 저장한 상태 dict
          save(state, progress) - 체크포인트 저장 콜백, phase(name) - 화면 단계 표시 콜백
    출력: {'analysis_kind': 'chapters_only', 'chapters', 'diagnostics', 'embedding_provenance',
           'analysis_timings', 'pipeline_fingerprint', 'snapshot_hash'}
    """
    source = validate_source(source, require_text=True)
    settings = getattr(model, 'boundary_settings', None) or BoundarySettings.from_environment()
    embedding = model.embedding
    token, digest = fingerprint(model), snapshot_hash(source)

    # ── 1. 체크포인트 확인 ──
    state = checkpoint or {}
    if state and (state.get('fingerprint') != token or state.get('snapshot_hash') != digest):
        fail('CHECKPOINT_INCOMPATIBLE', '이전 분석과 입력·모델·분할 설정이 다릅니다.')
    state = json.loads(compact_json(state))  # 깊은 복사이자 JSON 으로 저장 가능한지 검사

    def persist(progress):
        if save:
            save(dict(state, fingerprint=token, snapshot_hash=digest), progress)

    def enter(name):
        if phase:
            phase(name)

    enter('chunking')
    check()

    # ── 2. 경계 (Harrier) ──
    if 'boundaries' in state:
        boundaries, diagnostics = state['boundaries'], state['boundary_diagnostics']
        for number, chapter in enumerate(boundaries, 1):
            if set(chapter) != BOUNDARY_FIELDS or chapter['id'] != f'chapter-{number:03}':
                fail('CHECKPOINT_INVALID', '목차 체크포인트의 구조가 올바르지 않습니다.')
        validate_coverage(boundaries, source.segments)
    else:
        enter('embedding')
        # 실제로 임베딩할 때만, 제목 모델을 올리기 전에 Qwen 을 내린다.
        model.close()
        began = time.perf_counter()
        embedding_before = dict(embedding.metrics)
        try:
            boundaries, diagnostics = detect_boundaries(source, embedding, check, settings)
        finally:
            embedding.close()
        diagnostics['boundary_seconds'] = time.perf_counter() - began
        diagnostics['embedding_metrics'] = {key: value - embedding_before.get(key, 0)
                                            for key, value in embedding.metrics.items()}
        state.update(boundaries=boundaries, boundary_diagnostics=diagnostics)
        persist(BOUNDARY_PROGRESS)

    # ── 3. 제목 (Qwen) ──
    title_began = time.perf_counter()
    if 'chapters' in state:
        chapters = state['chapters']
        validate_new_chapters(chapters, source)
        stored_boundaries = [{key: value for key, value in chapter.items() if key in boundaries[0]}
                             for chapter in chapters]
        if stored_boundaries != boundaries:
            fail('CHECKPOINT_INVALID', '저장된 제목이 확정 목차와 일치하지 않습니다.')
    else:
        enter('loading')
        model.start(check)
        enter('chapters')
        title_diagnostics = []
        chapters = title_chapters(boundaries, source, model, check, report=title_diagnostics)
        validate_new_chapters(chapters, source)
        state['chapters'] = chapters
        state['title_diagnostics'] = title_diagnostics
        persist(TITLE_PROGRESS)
    title_seconds = time.perf_counter() - title_began
    check()

    # ── 4. 결과 ──
    return dict(analysis_kind='chapters_only',
                chapters=chapters,
                diagnostics=[dict(code='semantic_boundaries', **diagnostics),
                             dict(code='title_scope', chapters=state.get('title_diagnostics', []))],
                embedding_provenance=dict(model=HARRIER_REPO, revision=HARRIER_REVISION, sha256=HARRIER_SHA),
                analysis_timings=dict(title_seconds=title_seconds),
                pipeline_fingerprint=token, snapshot_hash=digest)
