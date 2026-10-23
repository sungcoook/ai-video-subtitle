"""Harrier owns boundaries; Qwen generates only titles and whole-video summary."""
import hashlib
import json
import re
import time

from .analysis_schema import snapshot_hash, validate_source
from .analysis_validation import check_evidence, validate_coverage, fail
from .analysis_boundaries import BoundarySettings, boundary_fingerprint, detect_boundaries
from .analysis_generation import encoded, title_chapters, whole_summary, korean
from .analysis_embedding import HARRIER_REPO, HARRIER_REVISION, HARRIER_SHA

PIPELINE_V2 = 'harrier270m-global-dp-qwen35-titles-whole-summary-v3-2'


def fingerprint(model):
    settings = getattr(model, 'boundary_settings', None) or BoundarySettings.from_environment()
    embedding = getattr(model, 'embedding', None)
    identity = getattr(embedding, 'fingerprint', HARRIER_REVISION)
    return hashlib.sha256((PIPELINE_V2 + ':' + model.fingerprint + ':' + identity
                           + ':' + boundary_fingerprint(settings)).encode()).hexdigest()


def keyword_vocabulary(rows):
    """Extract source substrings only; Python selects representative terms."""
    generic={'작업','장비','영상','설명','내용','학습','교육','절차','상태','확인'}
    function_words={'이제','마지막으로','다음으로','전에는','후에는','전에','후에','있으면','하면','안','해야','합니다','됩니다','이','그','전','후','시'}
    per_row=[]
    for row in rows:
        words=list(re.finditer(r'[가-힣A-Za-z0-9]+',row.text))
        choices=[]
        for i,word in enumerate(words):
            text=word.group()
            stem=re.sub(r'(에서는|으로는|에게는|에게|에서|으로|에는|되어|되었는지|하고|하지|한다|합니다|이다|와|과|은|는|이|가|을|를|의)$','',text)
            if len(stem)<2:stem=text
            for width in (1,2,3):
                begin=max(0,i-width+1)
                if i-begin+1!=width:continue
                if width>1:
                    if any(not row.text[words[j].end():words[j+1].start()].isspace() for j in range(begin,i)):
                        continue
                    if any(re.search(r'(에게|에서|으로|에는|을|를|은|는|와|과|의|에)$',words[j].group()) for j in range(begin,i)):
                        continue
                phrase=' '.join((row.text[words[begin].start():word.start()]+stem).split())
                if 2<=len(phrase)<=40 and phrase not in choices:choices.append(phrase)
            if 2<=len(text)<=40 and text not in choices:choices.append(text)
        if not choices:choices=[row.text.strip()[:40]]
        preferred=[word for word in choices if word not in generic and not set(word.split())&function_words
            and not re.search(r'(습니다|합니다|됩니다|입니다|하겠습니다|있으면|해야|하면|하고|하는|하는지)$',word)]
        if preferred:
            choices=sorted(preferred,key=lambda word:(-len(word.split()),-len(word)))
        per_row.append(choices)
    result=[]
    for i in range(max(map(len,per_row),default=0)):
        for choices in per_row:
            if i<len(choices) and choices[i] not in result:result.append(choices[i])
            if len(result)==max(96,2*len(rows)):return result
    return result



def validate_new_chapters(chapters, source):
    if not isinstance(chapters, list) or not chapters:
        fail('PARTITION_INVALID', '목차 소유 범위를 확인하지 못했습니다.')
    allowed_fields = {'id', 'title', 'owned_segment_ids', 'start_ms', 'end_ms', 'source_segment_ids'}
    source_rows = {s.id: s for s in source.segments}
    for i, chapter in enumerate(chapters, 1):
        if (set(chapter) != allowed_fields or chapter['id'] != f'chapter-{i:03}'
                or not isinstance(chapter['owned_segment_ids'], list) or not chapter['owned_segment_ids']
                or chapter['source_segment_ids'] != chapter['owned_segment_ids']
                or type(chapter['start_ms']) is not int or type(chapter['end_ms']) is not int
                or not isinstance(chapter['title'], str) or not 1 <= len(chapter['title'].strip()) <= 80):
            fail('PARTITION_INVALID', '목차 제목·소유 범위 형식이 올바르지 않습니다.')
        if any(sid not in source_rows for sid in chapter['owned_segment_ids']):
            fail('PARTITION_INVALID', '목차가 원본에 없는 ID를 참조합니다.')
        rows = {sid: source_rows[sid] for sid in chapter['owned_segment_ids']}
        check_evidence(chapter['title'], list(rows), rows)
        korean(chapter['title'], list(rows.values()))
    validate_coverage(chapters, source.segments)


def analyze(source, model, check, *, checkpoint=None, save=None, phase=None):
    source = validate_source(source, require_text=True)
    settings = getattr(model, 'boundary_settings', None) or BoundarySettings.from_environment()
    embedding = model.embedding
    token, digest = fingerprint(model), snapshot_hash(source)
    state = checkpoint or {}
    if state and (state.get('fingerprint') != token or state.get('snapshot_hash') != digest):
        fail('CHECKPOINT_INCOMPATIBLE', '이전 분석과 입력·모델·분할 설정이 다릅니다.')
    state = json.loads(encoded(state))
    def persist(progress):
        if save: save(dict(state, fingerprint=token, snapshot_hash=digest), progress)
    if phase: phase('chunking')
    check()
    if 'boundaries' in state:
        boundaries, diagnostics = state['boundaries'], state['boundary_diagnostics']
        for n, c in enumerate(boundaries, 1):
            if set(c) != {'id', 'owned_segment_ids', 'start_ms', 'end_ms'} or c['id'] != f'chapter-{n:03}':
                fail('CHECKPOINT_INVALID', '목차 체크포인트의 구조가 올바르지 않습니다.')
        validate_coverage(boundaries, source.segments)
    else:
        if phase: phase('embedding')
        # Release only on a real embedding pass; title/summary calls share one LLM process.
        model.close()
        began = time.perf_counter()
        embedding_before = dict(embedding.metrics)
        try:
            boundaries, diagnostics = detect_boundaries(source, embedding, check, settings)
        finally:
            embedding.close()
        diagnostics['boundary_seconds'] = time.perf_counter()-began
        diagnostics['embedding_metrics'] = {key: value-embedding_before.get(key, 0)
                                            for key, value in embedding.metrics.items()}
        state.update(boundaries=boundaries, boundary_diagnostics=diagnostics)
        persist(.25)
    if phase: phase('loading')
    model.start(check)
    if phase: phase('chapters')
    title_began = time.perf_counter()
    if 'chapters' in state:
        chapters = state['chapters']
        validate_new_chapters(chapters, source)
        if [{k:v for k,v in c.items() if k in boundaries[0]} for c in chapters] != boundaries:
            fail('CHECKPOINT_INVALID', '저장된 제목이 확정 목차와 일치하지 않습니다.')
    else:
        chapters = title_chapters(boundaries, source, model, check)
        validate_new_chapters(chapters, source)
        state['chapters'] = chapters
        persist(.6)
    title_seconds = time.perf_counter()-title_began
    if phase: phase('summary')
    summary_began = time.perf_counter()
    claims, levels = whole_summary(source, model, check, phase)
    candidates = keyword_vocabulary([s for s in source.segments if s.text.strip()])
    keywords = []
    for text in candidates:
        evidence = [s.id for s in source.segments if text in s.text]
        if evidence:
            keywords.append(dict(text=text, evidence_ids=evidence))
        if len(keywords) == 15: break
    check()
    return dict(summary=' '.join(c['text'] for c in claims), summary_evidence=claims,
        chapters=chapters, keywords=keywords, diagnostics=[dict(code='semantic_boundaries', **diagnostics)],
        embedding_provenance=dict(model=HARRIER_REPO, revision=HARRIER_REVISION, sha256=HARRIER_SHA),
        analysis_timings=dict(title_seconds=title_seconds, summary_seconds=time.perf_counter()-summary_began),
        fact_coverage=dict(status='mechanical_mapping_only', method='source-summary',
                           reduction_levels=levels, semantic_review_required=True),
        pipeline_fingerprint=token, snapshot_hash=digest)
