"""
analysis_topics.py - 목차 생성 파이프라인: Harrier 창 신호 → Qwen anchor 계획·제목·소제목·요약 → 자막 경계 snap.

전체 흐름에서의 위치:
  analysis_service.Analyses.execute → _generate_result → analyze(source, model, check, words, checkpoint, save, phase)
    → 결과 dict 를 analysis_compat.assemble 이 검증·조립하고 analysis_service 가 analysis_runs.result 에 저장한다.
  이 파일이 phase 콜백으로 알리는 화면 진행 단계는 chunking → embedding → loading → chapters 순서다
  (체크포인트에 창 신호가 있으면 embedding 을, 목차까지 있으면 loading·chapters 도 건너뛴다).
  save 콜백이 받는 진행률(.25·.9)은 analysis_runs.progress 로 저장된다. workflow_status 는 실패·취소한 실행의 진행률이
  SIGNAL_PROGRESS 이상인지로 "경계 계산은 끝나고 제목 단계에서 멈췄다"를 가른다.

처리 순서:
  1. 체크포인트 확인: 지문(fingerprint)·입력 해시가 다르면 CHECKPOINT_INCOMPATIBLE.
  2. 신호: 체크포인트에 없으면 Qwen 을 내리고(model.close) Harrier 로 window_signal 을 만든 뒤 Harrier 를 내린다.
     진행률 .25 로 저장한다.
  3. 목차: 체크포인트에 없으면 Qwen 을 띄워 analysis_anchor.plan_chapters → snap_to_cues → validate_new_chapters
     → 진행률 .9 로 저장.
  4. analysis_kind='anchor_chapters' 결과(목차·진단·임베딩 출처·소요 시간·지문)를 돌려준다.
  모델 해제 순서(STT → Harrier → Qwen 하나씩)는 Worker 의 메모리 한도를 지키는 계약이다.

핵심 원칙:
  1. 결과 단위는 영상 한 개다. source 는 그 영상의 고정 입력(자막 snapshot) 하나다.
  2. 체크포인트는 두 지점뿐이다: 창 신호(진행률 .25)와 완성된 목차(.9). Qwen 계획 도중(PLAN·LABEL 사이)에는
     저장하지 않으므로, 그 사이에 멈추면 다음 실행은 창 신호만 재사용하고 계획을 처음부터 다시 한다.
  3. 체크포인트에서 읽은 목차도 새로 만든 목차와 같은 검사(validate_new_chapters)를 다시 받는다.
  4. 제목 하나가 검사에 걸렸다고 목차 전체를 실패시키지 않는다(대체 제목: settle_title).
     소유권·형식이 틀린 것은 고칠 수 없으므로 실패시킨다.
  5. 이 파일은 DB 를 직접 만지지 않는다. 저장은 save 콜백, 화면 단계 표시는 phase 콜백으로 호출한 쪽이 한다.
  6. 시각 단위: 자막 줄과 목차는 정수 ms(start_ms·end_ms), analysis_anchor 에 넘기는 단어·영상 길이는 초(float)다.

주요 공개 이름:
    analyze               - 영상 하나의 목차 생성(위 처리 순서)
    fingerprint           - 목차 설정 지문(결과가 지금 설정으로 만든 것인지 가르는 값)
    validate_new_chapters - 목차 형식·소유권·제목 근거 검사
    settle_title          - 자막 경계로 옮긴 뒤 제목 재검사·대체
    PIPELINE_V2, ANALYSIS_KIND, SIGNAL_PROGRESS, CHAPTER_PROGRESS, CHAPTER_FIELDS, SETTINGS

의존:
    analysis_anchor     - words_from_cues, window_signal, plan_chapters, snap_to_cues, AnchorSettings,
                          settings_fingerprint, fallback_title
    analysis_validation - check_evidence, korean, validate_coverage, fail
    analysis_schema     - validate_source(고정 입력 검사), snapshot_hash(입력 해시)
    analysis_embedding  - Harrier 출처 상수
    errors              - DomainError (settle_title 이 제목 검사 실패만 골라 잡는다)
    json_text           - compact_json (체크포인트 깊은 복사·저장 가능 검사)
  이 파일을 쓰는 모듈: analysis_service(analyze·fingerprint·PIPELINE_V2), analysis_compat(ANALYSIS_KIND·validate_new_chapters),
    analysis_status(PIPELINE_V2), analysis_routes·analysis_overview·batch_download(fingerprint),
    workflow_status(fingerprint·SIGNAL_PROGRESS)
"""
import hashlib   # fingerprint: 설정 지문 SHA256
import json      # 체크포인트 상태를 JSON 으로 왕복해 깊은 복사한다
import time      # 단계별 소요 시간(perf_counter)

# 목차 계획 본체(초 단위): 단어 목록, 창 신호, PLAN·LABEL·REFINE·REBALANCE, 자막 경계 snap, 설정·지문, 대체 제목.
from .analysis_anchor import (AnchorSettings, fallback_title, plan_chapters, settings_fingerprint, snap_to_cues,
                              window_signal, words_from_cues)
# Harrier 고정 snapshot 의 저장소·리비전·가중치 해시(결과의 embedding_provenance, 대역 모델의 지문 기본값).
from .analysis_embedding import HARRIER_REPO, HARRIER_REVISION, HARRIER_SHA
# 고정 입력(자막 snapshot) 검증과 입력 해시.
from .analysis_schema import snapshot_hash, validate_source
# 제목 근거(숫자·한자)·언어 검사, 전체 소유권 검사, 오류 코드가 붙은 409.
from .analysis_validation import check_evidence, fail, korean, validate_coverage
from .errors import DomainError
from .json_text import compact_json   # 키 순서 그대로·공백 없는 JSON 문자열(NaN·JSON 이 아닌 값이면 실패)

# 결과·체크포인트·화면 상태가 "현재 파이프라인으로 만든 목차인가"를 가르는 이름.
# 바꾸면 기존 목차가 모두 "갱신 필요"로 보인다.
# 쓰이는 곳: analysis_runs.pipeline 열(analysis_service), 결과 신선도 판정(analysis_status), 설정 지문(fingerprint).
# 끝의 버전은 AnchorSettings 에 없는 규칙(프롬프트 문구, 스키마, 후처리)이 바뀌어 같은 입력의 결과가 달라질 때 올린다.
# 이름이 품고 있는 현재 규칙:
PIPELINE_V2 = 'harrier-window-anchor-qwen35-4b-label-v11'   # v8: REFINE 병합 한도, v9: 구간 요약 문체 보정(summary_style.tidy), v10: 강사 주어 제거,
#   v11: anchor_text 길이 상한·앞 단어 비교, 구간 요약 1~2문장·150자 문장 단위 자르기
# 결과 dict 의 analysis_kind 값. analysis_compat.validate_result 가 이 값이 아닌 결과를 거부한다
# (ENGINEERING 7.1: schema v5 이전 결과는 읽기 호환이 없고 '갱신 필요'로 보인다).
ANALYSIS_KIND = 'anchor_chapters'

# 체크포인트를 저장할 때 함께 적는 진행률(0..1). 두 값 사이의 세밀한 진행률은 없다(Qwen 계획 중에는 저장하지 않는다).
# 경험적 값이다. SIGNAL_PROGRESS 는 workflow_status 가 '제목 단계 진입' 기준으로 가져다 쓴다.
SIGNAL_PROGRESS = .25     # 창 신호 저장 시 진행률
CHAPTER_PROGRESS = .9     # 목차 저장 시 진행률
# 목차 dict 하나가 가져야 하는 키 전부(더 많아도, 모자라도 PARTITION_INVALID). ENGINEERING 7.1 '출력과 호환'의 필드 목록과 같다.
CHAPTER_FIELDS = {'id', 'owned_segment_ids', 'source_segment_ids', 'start_ms', 'end_ms', 'title', 'subtitle', 'summary'}
# 제품이 쓰는 목차 계획 설정(기본값 그대로). 테스트 대역은 model.anchor_settings 로 다른 설정을 끼운다.
SETTINGS = AnchorSettings()


def fingerprint(model):
    """목차 설정 지문 = SHA256(파이프라인 : Qwen 지문 : Harrier 지문 : anchor 설정 지문).

    호출: analyze, analysis_service, analysis_routes, analysis_overview, batch_download, workflow_status
    입력: model - LlamaTextModel 또는 같은 속성(fingerprint, 선택으로 embedding·anchor_settings)을 가진 대역.
    출력: SHA256 16진수 64자. analysis_requests·analysis_runs 의 config_fingerprint 와 체크포인트의 fingerprint 가 된다.
    저장된 결과의 config_fingerprint 와 다르면 화면에 "현재 설정으로 갱신" 이 보인다.
    왜 넷을 묶나: 파이프라인 이름(프롬프트·규칙), Qwen 사양(가중치·샘플링·스레드), Harrier 방식, 계획 설정 중
        어느 하나만 달라도 같은 자막에서 다른 목차가 나온다.
    주의: 모델을 띄우지 않고 계산한다(상태 조회 API 가 자주 부른다). 장치(GPU·CPU)는 어느 재료에도 없다.
    """
    # 대역 모델에 없는 속성은 기본값으로 메운다: 설정은 SETTINGS, 임베딩 지문은 고정 리비전 문자열.
    settings = getattr(model, 'anchor_settings', None) or SETTINGS
    identity = getattr(getattr(model, 'embedding', None), 'fingerprint', HARRIER_REVISION)
    return hashlib.sha256((PIPELINE_V2 + ':' + model.fingerprint + ':' + identity
                           + ':' + settings_fingerprint(settings)).encode()).hexdigest()


def settle_title(chapter, by_id, number):
    """자막 경계로 옮긴 목차의 제목을 소유 자막으로 다시 검사해, 통과하는 제목을 돌려준다.

    왜: 계획 단계는 시간대에 걸친 자막 전부로 제목을 검사하지만, snap_to_cues 뒤에는 그 근거 자막이 앞 목차로 넘어갈 수 있다.
        그대로 두면 validate_new_chapters 가 분석 전체를 실패시키고, 같은 계획이라 재시도도 같은 자리에서 실패한다.
    순서: 원래 제목 → 소유 자막 첫 문장(fallback_title) → '구간'(숫자·한자 없는 한국어라 항상 통과).

    호출: analyze (snap_to_cues 직후, 목차마다 한 번)
    입력: chapter - snap_to_cues 가 만든 목차 dict(고치지 않는다), by_id - {자막 ID: 자막 줄}, number - 목차 번호(1부터).
    출력: 검사를 통과한 제목 문자열. 호출한 쪽이 chapter['title'] 에 넣는다.
    검사: check_evidence(제목의 숫자·한자가 소유 자막에 있는가)와 korean(원문이 한국어면 제목도 한국어, 원문에 없는 영문 금지).
    막는 결함: 제목 근거가 경계 이동으로 이웃 목차에 넘어가면 저장 검증이 실패했고, 같은 입력으로 다시 해도 계속 실패했다.
    """
    owned = {segment_id: by_id[segment_id] for segment_id in chapter['owned_segment_ids']}
    # 두 후보를 차례로 검사해 처음 통과하는 것을 쓴다. 검사 실패(DomainError)만 넘기고 다른 예외는 그대로 올린다.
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

    호출: analyze, analysis_compat.validate_result(그 안에서 assemble·km101·analysis_overview.save 경로가 모두 거친다)
    규칙: id 는 chapter-001 부터 연속, 필드는 정확히 CHAPTER_FIELDS, 제목 1~80자 한국어, 소제목은 문자열 목록,
          요약은 문자열, 제목의 숫자·한자가 소유 자막에 있을 것, 전체 소유권이 원문과 일치할 것.
          edited=True(사용자가 고친 목차)면 제목 근거·한국어 검사는 하지 않는다. 사람이 쓴 숫자·한자는 허용한다.
    실패: PARTITION_INVALID 등 409 DomainError.
    입력: chapters - 목차 dict 목록(체크포인트·저장 결과에서 읽은 것일 수 있어 형태를 믿지 않는다),
          source - 고정 입력(segments: id·start_ms·end_ms·text 를 가진 자막 줄 목록).
    출력: 없음(통과하면 그냥 돌아온다).
    오류 코드: PARTITION_INVALID(형식·없는 ID), UNSUPPORTED_NUMBER·UNSUPPORTED_SCRIPT·EVIDENCE_OUTSIDE(제목 근거),
               LANGUAGE_INVALID(제목 언어), PARTITION_INCOMPLETE·TIME_MISMATCH(validate_coverage: 빠짐·중복·시각 불일치).
    주의: start_ms·end_ms 는 type() 으로 정확히 int 인지 본다(bool 과 float 를 받지 않는다).
          소제목은 빈 목록이어도 되지만 항목은 내용 있는 문자열이어야 하고, 요약은 빈 문자열이어도 된다.
    """
    # 1) 목차가 하나도 없으면 소유권을 따질 수 없다.
    if not isinstance(chapters, list) or not chapters:
        fail('PARTITION_INVALID', '목차 소유 범위를 확인하지 못했습니다.')
    source_rows = {segment.id: segment for segment in source.segments}
    # 2) 목차마다: 형식 → 원본에 있는 ID 인가 → (사용자가 고친 목차가 아니면) 제목 근거·언어.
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
    # 3) 전체 소유권: 모든 목차의 소유 ID 를 이으면 내용 있는 자막 ID 전체와 순서까지 같아야 하고,
    #    목차 시각은 소유한 첫 줄의 시작·마지막 줄의 끝이어야 한다.
    validate_coverage(chapters, source.segments)


def analyze(source, model, check, *, words=None, checkpoint=None, save=None, phase=None):
    """영상 하나의 목차를 만든다(체크포인트가 있으면 끝난 단계는 건너뛴다).

    입력: source     - 고정 입력(자막 snapshot), model - LlamaTextModel(embedding 포함)
          words      - 인식 원본 [{start, end, text, words?}] (revision 0 일 때만 쓴다. 그 외·None 이면 저장 자막 줄을 어절로 나눈다)
          check      - 취소 확인, checkpoint - 이전 실행이 저장한 상태 dict
          save(state, progress) - 체크포인트 저장 콜백, phase(name) - 화면 단계 표시 콜백
    출력: {'analysis_kind', 'chapters', 'diagnostics', 'embedding_provenance', 'analysis_timings',
           'pipeline_fingerprint', 'snapshot_hash'}
          diagnostics 는 두 항목이다: code='window_signal'(소요 초·임베딩 측정치·지점 수),
          code='anchor_plan'(Tier·청크 수·모델 호출 수·anchor 수·찾아본·찾은 anchor 수·잘린 호출 수. plan_chapters 의 report).
    호출: analysis_service.Analyses._generate_result (Worker 스레드), tests/run_analysis_quality.py
    부작용: model.close()·model.start()·embedding.close() 로 모델을 내리고 올린다. save·phase 콜백을 부른다.
            목차를 새로 계획했으면 Qwen 은 떠 있는 채로 돌아온다(닫는 것은 호출한 쪽·Worker 의 몫이다).
    실패: 고정 입력이 잘못됐거나 내용 있는 자막이 없으면 validate_source 의 오류,
          CHECKPOINT_INCOMPATIBLE·CHECKPOINT_INVALID(409), 임베딩·모델 오류(DomainError 409·503),
          목차 검사 실패(validate_new_chapters). 취소는 check 가 던진 예외가 그대로 올라간다.
    주의: 체크포인트 상태(state)의 키는 signal·signal_diagnostics·chapters·plan_diagnostics 이고,
          저장할 때 fingerprint·snapshot_hash 를 덧붙인다. 키 이름을 바꾸면 저장돼 있던 체크포인트를 읽지 못한다.
    """
    source = validate_source(source, require_text=True)
    settings = getattr(model, 'anchor_settings', None) or SETTINGS
    embedding = model.embedding
    # token 은 설정 지문, digest 는 입력(자막 snapshot) 해시다. 체크포인트와 결과에 함께 적어 다른 입력·설정과 섞이지 않게 한다.
    token, digest = fingerprint(model), snapshot_hash(source)
    # 빈 줄은 목차가 소유하지 않는다(validate_coverage 도 내용 있는 줄만 센다).
    rows = tuple(segment for segment in source.segments if segment.text.strip())
    # 단어 시각은 인식 직후(revision 0)에만 원본과 일치한다. 사용자가 저장한 자막은 문구가 바뀌었으므로
    # 저장 자막 줄을 어절로 나눠 쓴다(제목·요약이 고친 문구를 따르게 한다).
    if words is None or source.source_revision != 0:
        words = [dict(start=row.start_ms / 1000, end=row.end_ms / 1000, text=row.text) for row in rows]
    # 여기서부터 analysis_anchor 의 단위(초)다: 자막 줄의 정수 ms 를 1000 으로 나눠 넘긴다.
    word_list = words_from_cues(words)
    duration = source.media.duration_ms / 1000

    # ── 1. 체크포인트 확인 ──
    # 빈 체크포인트({})는 처음 하는 실행이다. 내용이 있으면 지문·입력 해시가 지금과 같아야만 이어 쓴다
    # (다른 자막·다른 설정으로 만든 창 신호나 목차를 섞어 쓰지 않는다).
    state = checkpoint or {}
    if state and (state.get('fingerprint') != token or state.get('snapshot_hash') != digest):
        fail('CHECKPOINT_INCOMPATIBLE', '이전 분석과 입력·모델·분할 설정이 다릅니다.')
    state = json.loads(compact_json(state))  # 깊은 복사이자 JSON 으로 저장 가능한지 검사

    def persist(progress):
        """지금 state 에 지문·입력 해시를 붙여 save 콜백으로 넘긴다(save 가 없으면 아무것도 하지 않는다)."""
        if save:
            save(dict(state, fingerprint=token, snapshot_hash=digest), progress)

    def enter(name):
        """화면 단계 이름을 phase 콜백으로 알린다(phase 가 없으면 아무것도 하지 않는다)."""
        if phase:
            phase(name)

    enter('chunking')
    check()

    # ── 2. 창 신호 (Harrier) ──
    # 체크포인트에 signal 키가 있으면(값이 None 이어도: 짧은 영상의 '신호 없음') 이 단계를 건너뛴다.
    if 'signal' not in state:
        enter('embedding')
        model.close()   # 임베딩 동안 Qwen 을 내린다
        began = time.perf_counter()
        # 임베딩기의 측정치는 누적값이라, 이번 실행 몫은 전후 차이로 구한다.
        before = dict(embedding.metrics)
        try:
            state['signal'] = window_signal(word_list, duration, embedding, check, settings)
        finally:
            # 성공·실패·취소 어느 쪽이든 Harrier 를 내린다(다음 단계가 Qwen 을 올릴 메모리를 비운다).
            embedding.close()
        state['signal_diagnostics'] = dict(seconds=time.perf_counter() - began,
                                           embedding_metrics={key: value - before.get(key, 0)
                                                              for key, value in embedding.metrics.items()})
        persist(SIGNAL_PROGRESS)
    # 체크포인트에서 읽은 신호는 구조만 본다: None 이거나 키가 정확히 positions·scores 인 dict.
    # (방금 만든 신호도 같은 검사를 지난다. 목록 길이·값 범위는 보지 않는다.)
    signal = state['signal']
    if signal is not None and (not isinstance(signal, dict) or set(signal) != {'positions', 'scores'}):
        fail('CHECKPOINT_INVALID', '목차 체크포인트의 구조가 올바르지 않습니다.')

    # ── 3. 목차 (Qwen) ──
    began = time.perf_counter()
    if 'chapters' in state:
        # 이전 실행이 목차까지 만들고 멈춘 경우(결과 저장 전 실패 등): 모델을 띄우지 않고 검사만 다시 한다.
        chapters = state['chapters']
        validate_new_chapters(chapters, source)
    else:
        enter('loading')
        model.start(check)
        enter('chapters')

        def validate_title(title, start, end):
            """계획 단계의 제목 검사(plan_chapters 가 LABEL 마다 부른다). start·end 는 초.

            그 시간대와 겹치는 자막 줄 전부를 근거로 본다. 걸리면 DomainError 를 던지고 plan_chapters 가 대체 제목을 쓴다.
            """
            owned = {row.id: row for row in rows if row.start_ms < end * 1000 and row.end_ms > start * 1000}
            check_evidence(title, list(owned), owned)
            korean(title, list(owned.values()))

        report = {}
        # 1) 초 단위 구간 계획(모델 호출은 모두 이 안에서 일어난다).
        plans = plan_chapters(word_list, duration, model, check, signal=signal, settings=settings,
                              validate_title=validate_title, report=report)
        # 2) 구간 경계를 자막 줄 사이로 옮겨 소유 자막 목록을 만든다.
        chapters = snap_to_cues(plans, rows)
        # 3) 경계가 옮겨졌으므로 제목을 소유 자막만으로 다시 검사하고, 걸리면 대체한다.
        by_id = {row.id: row for row in rows}
        for number, chapter in enumerate(chapters, 1):
            chapter['title'] = settle_title(chapter, by_id, number)
        # 4) 저장하기 전에 전체 검사. 여기서 실패하면 체크포인트에 목차를 남기지 않는다.
        validate_new_chapters(chapters, source)
        state['chapters'] = chapters
        state['plan_diagnostics'] = report
        persist(CHAPTER_PROGRESS)
    check()

    # ── 4. 결과 ──
    # chapter_seconds 는 이번 호출의 3단계 소요 시간이다(체크포인트에서 읽었으면 검사 시간뿐이라 거의 0).
    # 진단의 소요 초·측정치는 그 단계를 실제로 돌린 실행의 값이 체크포인트에 실려 온다.
    return dict(analysis_kind=ANALYSIS_KIND, chapters=chapters,
                diagnostics=[dict(code='window_signal', **state.get('signal_diagnostics', {}),
                                  points=len(signal['positions']) if signal else 0),
                             dict(code='anchor_plan', **state.get('plan_diagnostics', {}))],
                embedding_provenance=dict(model=HARRIER_REPO, revision=HARRIER_REVISION, sha256=HARRIER_SHA),
                analysis_timings=dict(chapter_seconds=time.perf_counter() - began),
                pipeline_fingerprint=token, snapshot_hash=digest)
