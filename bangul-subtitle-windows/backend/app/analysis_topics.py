"""
analysis_topics.py - 목차 생성 파이프라인: Harrier 창 신호 → Qwen anchor 계획·제목·소제목·요약 → 자막 경계 snap.

전체 흐름에서의 위치:
  analysis_service.Analyses.execute → analyze(source, model, check, words, checkpoint, save, phase)
    → 결과 dict 를 analysis_compat.assemble 이 검증·조립해 analysis_runs.result 에 저장한다.
  화면 진행 단계(phase)는 chunking → embedding → loading → chapters 순서로 바뀐다.

처리 순서:
  1. 체크포인트 확인: 지문(fingerprint)·입력 해시가 다르면 CHECKPOINT_INCOMPATIBLE.
  2. 신호: 체크포인트에 없으면 Qwen 을 내리고(model.close) Harrier 로 window_signal 을 만든 뒤 Harrier 를 내린다.
     진행률 .25 로 저장한다.
  3. 목차: 체크포인트에 없으면 Qwen 을 띄워 analysis_anchor.plan_chapters → snap_to_cues → validate_new_chapters
     → 진행률 .9 로 저장.
  4. analysis_kind='anchor_chapters' 결과(목차·진단·임베딩 출처·소요 시간·지문)를 돌려준다.
  모델 해제 순서(STT → Harrier → Qwen 하나씩)는 Worker 의 메모리 한도를 지키는 계약이다.

의존:
    analysis_anchor     - words_from_cues, window_signal, plan_chapters, snap_to_cues, AnchorSettings
    analysis_validation - check_evidence, korean, validate_coverage, fail
    analysis_embedding  - Harrier 출처 상수
"""
import hashlib
import json
import time

from .analysis_anchor import (AnchorSettings, fallback_title, plan_chapters, settings_fingerprint, snap_to_cues,
                              window_signal, words_from_cues)
from .analysis_embedding import HARRIER_REPO, HARRIER_REVISION, HARRIER_SHA
from .analysis_schema import snapshot_hash, validate_source
from .analysis_validation import check_evidence, fail, korean, validate_coverage
from .errors import DomainError
from .json_text import compact_json

# 결과·체크포인트·화면 상태가 "현재 파이프라인으로 만든 목차인가"를 가르는 이름.
# 바꾸면 기존 목차가 모두 "갱신 필요"로 보인다.
PIPELINE_V2 = 'harrier-window-anchor-qwen35-4b-label-v11'   # v8: REFINE 병합 한도, v9: 구간 요약 문체 보정(summary_style.tidy), v10: 강사 주어 제거,
#   v11: anchor_text 길이 상한·앞 단어 비교, 구간 요약 1~2문장·150자 문장 단위 자르기
ANALYSIS_KIND = 'anchor_chapters'

SIGNAL_PROGRESS = .25     # 창 신호 저장 시 진행률
CHAPTER_PROGRESS = .9     # 목차 저장 시 진행률
CHAPTER_FIELDS = {'id', 'owned_segment_ids', 'source_segment_ids', 'start_ms', 'end_ms', 'title', 'subtitle', 'summary'}
SETTINGS = AnchorSettings()


def fingerprint(model):
    """목차 설정 지문 = SHA256(파이프라인 : Qwen 지문 : Harrier 지문 : anchor 설정 지문).

    호출: analysis_service, analysis_status, analysis_routes, batch_download, workflow_status
    저장된 결과의 config_fingerprint 와 다르면 화면에 "현재 설정으로 갱신" 이 보인다.
    """
    settings = getattr(model, 'anchor_settings', None) or SETTINGS
    identity = getattr(getattr(model, 'embedding', None), 'fingerprint', HARRIER_REVISION)
    return hashlib.sha256((PIPELINE_V2 + ':' + model.fingerprint + ':' + identity
                           + ':' + settings_fingerprint(settings)).encode()).hexdigest()


def settle_title(chapter, by_id, number):
    """자막 경계로 옮긴 목차의 제목을 소유 자막으로 다시 검사해, 통과하는 제목을 돌려준다.

    왜: 계획 단계는 시간대에 걸친 자막 전부로 제목을 검사하지만, snap_to_cues 뒤에는 그 근거 자막이 앞 목차로 넘어갈 수 있다.
        그대로 두면 validate_new_chapters 가 분석 전체를 실패시키고, 같은 계획이라 재시도도 같은 자리에서 실패한다.
    순서: 원래 제목 → 소유 자막 첫 문장(fallback_title) → '구간'(숫자·한자 없는 한국어라 항상 통과).
    """
    owned = {segment_id: by_id[segment_id] for segment_id in chapter['owned_segment_ids']}
    for title in (chapter['title'], fallback_title(' '.join(row.text for row in owned.values()), number)):
        try:
            check_evidence(title, list(owned), owned)
            korean(title, list(owned.values()))
            return title
        except DomainError:
            pass
    return '구간'


def validate_new_chapters(chapters, source, edited=False):
    """새로 만든(또는 체크포인트에서 읽은) 목차의 형식·소유권·제목 근거를 검사한다.

    호출: analyze, analysis_compat.assemble·validate_result
    규칙: id 는 chapter-001 부터 연속, 필드는 정확히 CHAPTER_FIELDS, 제목 1~80자 한국어, 소제목은 문자열 목록,
          요약은 문자열, 제목의 숫자·한자가 소유 자막에 있을 것, 전체 소유권이 원문과 일치할 것.
          edited=True(사용자가 고친 목차)면 제목 근거·한국어 검사는 하지 않는다. 사람이 쓴 숫자·한자는 허용한다.
    실패: PARTITION_INVALID 등 409 DomainError.
    """
    if not isinstance(chapters, list) or not chapters:
        fail('PARTITION_INVALID', '목차 소유 범위를 확인하지 못했습니다.')
    source_rows = {segment.id: segment for segment in source.segments}
    for number, chapter in enumerate(chapters, 1):
        if (not isinstance(chapter, dict) or set(chapter) != CHAPTER_FIELDS or chapter['id'] != f'chapter-{number:03}'
                or not isinstance(chapter['owned_segment_ids'], list) or not chapter['owned_segment_ids']
                or chapter['source_segment_ids'] != chapter['owned_segment_ids']
                or type(chapter['start_ms']) is not int or type(chapter['end_ms']) is not int
                or not isinstance(chapter['title'], str) or not 1 <= len(chapter['title'].strip()) <= 80
                or not isinstance(chapter['subtitle'], list) or not all(isinstance(s, str) and s.strip() for s in chapter['subtitle'])
                or not isinstance(chapter['summary'], str)):
            fail('PARTITION_INVALID', '목차 제목·소유 범위 형식이 올바르지 않습니다.')
        if any(segment_id not in source_rows for segment_id in chapter['owned_segment_ids']):
            fail('PARTITION_INVALID', '목차가 원본에 없는 ID를 참조합니다.')
        if not edited:
            rows = {segment_id: source_rows[segment_id] for segment_id in chapter['owned_segment_ids']}
            check_evidence(chapter['title'], list(rows), rows)
            korean(chapter['title'], list(rows.values()))
    validate_coverage(chapters, source.segments)


def analyze(source, model, check, *, words=None, checkpoint=None, save=None, phase=None):
    """영상 하나의 목차를 만든다(체크포인트가 있으면 끝난 단계는 건너뛴다).

    입력: source     - 고정 입력(자막 snapshot), model - LlamaTextModel(embedding 포함)
          words      - 인식 원본 [{start, end, text, words?}] (revision 0 일 때만 쓴다. 그 외·None 이면 저장 자막 줄을 어절로 나눈다)
          check      - 취소 확인, checkpoint - 이전 실행이 저장한 상태 dict
          save(state, progress) - 체크포인트 저장 콜백, phase(name) - 화면 단계 표시 콜백
    출력: {'analysis_kind', 'chapters', 'diagnostics', 'embedding_provenance', 'analysis_timings',
           'pipeline_fingerprint', 'snapshot_hash'}
    """
    source = validate_source(source, require_text=True)
    settings = getattr(model, 'anchor_settings', None) or SETTINGS
    embedding = model.embedding
    token, digest = fingerprint(model), snapshot_hash(source)
    rows = tuple(segment for segment in source.segments if segment.text.strip())
    # 단어 시각은 인식 직후(revision 0)에만 원본과 일치한다. 사용자가 저장한 자막은 문구가 바뀌었으므로
    # 저장 자막 줄을 어절로 나눠 쓴다(제목·요약이 고친 문구를 따르게 한다).
    if words is None or source.source_revision != 0:
        words = [dict(start=row.start_ms / 1000, end=row.end_ms / 1000, text=row.text) for row in rows]
    word_list = words_from_cues(words)
    duration = source.media.duration_ms / 1000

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

    # ── 2. 창 신호 (Harrier) ──
    if 'signal' not in state:
        enter('embedding')
        model.close()   # 임베딩 동안 Qwen 을 내린다
        began = time.perf_counter()
        before = dict(embedding.metrics)
        try:
            state['signal'] = window_signal(word_list, duration, embedding, check, settings)
        finally:
            embedding.close()
        state['signal_diagnostics'] = dict(seconds=time.perf_counter() - began,
                                           embedding_metrics={key: value - before.get(key, 0)
                                                              for key, value in embedding.metrics.items()})
        persist(SIGNAL_PROGRESS)
    signal = state['signal']
    if signal is not None and (not isinstance(signal, dict) or set(signal) != {'positions', 'scores'}):
        fail('CHECKPOINT_INVALID', '목차 체크포인트의 구조가 올바르지 않습니다.')

    # ── 3. 목차 (Qwen) ──
    began = time.perf_counter()
    if 'chapters' in state:
        chapters = state['chapters']
        validate_new_chapters(chapters, source)
    else:
        enter('loading')
        model.start(check)
        enter('chapters')

        def validate_title(title, start, end):
            owned = {row.id: row for row in rows if row.start_ms < end * 1000 and row.end_ms > start * 1000}
            check_evidence(title, list(owned), owned)
            korean(title, list(owned.values()))

        report = {}
        plans = plan_chapters(word_list, duration, model, check, signal=signal, settings=settings,
                              validate_title=validate_title, report=report)
        chapters = snap_to_cues(plans, rows)
        by_id = {row.id: row for row in rows}
        for number, chapter in enumerate(chapters, 1):
            chapter['title'] = settle_title(chapter, by_id, number)
        validate_new_chapters(chapters, source)
        state['chapters'] = chapters
        state['plan_diagnostics'] = report
        persist(CHAPTER_PROGRESS)
    check()

    # ── 4. 결과 ──
    return dict(analysis_kind=ANALYSIS_KIND, chapters=chapters,
                diagnostics=[dict(code='window_signal', **state.get('signal_diagnostics', {}),
                                  points=len(signal['positions']) if signal else 0),
                             dict(code='anchor_plan', **state.get('plan_diagnostics', {}))],
                embedding_provenance=dict(model=HARRIER_REPO, revision=HARRIER_REVISION, sha256=HARRIER_SHA),
                analysis_timings=dict(chapter_seconds=time.perf_counter() - began),
                pipeline_fingerprint=token, snapshot_hash=digest)
